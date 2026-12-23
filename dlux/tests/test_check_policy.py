"""The update check interval, and a manual check that asks Composer first."""

import json
import tempfile
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux.models.settings import SystemSettings
from dlux.models.updater import DluxUpdateRun, DluxUpdateState
from dlux.updater import UpdaterError, check_policy
from dlux.updater.package_request import availability_path
from dlux.updater.runtime import RuntimeStore
from dlux.updater.service import (
    UpdateService, get_ui_state, queue_run, reconcile_check_policy, set_check_interval,
)
from dlux.tests.harness import expect_logs


class IntervalValidationTests(SimpleTestCase):
    def test_every_offered_choice_is_accepted(self):
        for minutes in check_policy.INTERVAL_CHOICES_MINUTES:
            self.assertEqual(check_policy.normalize_interval(str(minutes)), minutes)

    def test_anything_else_is_refused(self):
        for value in ("0", "7", "-15", "abc", "", None, "15.5"):
            with self.subTest(value=value), self.assertRaises(UpdaterError):
                check_policy.normalize_interval(value)

    def test_the_default_is_an_offered_choice(self):
        self.assertIn(check_policy.DEFAULT_INTERVAL_MINUTES, check_policy.INTERVAL_CHOICES_MINUTES)


class CheckPolicyPublicationTests(TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = RuntimeStore(self._tmp.name).ensure()
        self.service = mock.Mock(store=self.store)
        DluxUpdateState.load()

    def _published(self):
        return json.loads(check_policy.policy_path(self.store).read_text(encoding="utf-8"))

    def test_the_worker_publishes_the_default_in_seconds(self):
        self.assertEqual(reconcile_check_policy(self.service), 15)
        self.assertEqual(self._published()["interval_seconds"], 900)
        self.assertEqual(self._published()["schema_version"], 1)

    def test_a_changed_column_is_republished(self):
        reconcile_check_policy(self.service)
        set_check_interval(5, username="admin")
        reconcile_check_policy(self.service)
        self.assertEqual(self._published()["interval_seconds"], 300)

    def test_an_unchanged_policy_is_not_rewritten(self):
        reconcile_check_policy(self.service)
        first = self._published()["published_at"]
        reconcile_check_policy(self.service)
        self.assertEqual(self._published()["published_at"], first)

    def test_the_ui_state_carries_the_interval_and_its_choices(self):
        set_check_interval(60)
        state = get_ui_state()
        self.assertEqual(state["check_interval_minutes"], 60)
        self.assertEqual(state["check_interval_choices"], list(check_policy.INTERVAL_CHOICES_MINUTES))


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class IntervalViewTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.superuser = User.objects.create_superuser(
            username="root", email="root@example.com", password="pw-root-1234",
        )
        self.staff = User.objects.create_user(
            username="staff", email="staff@example.com", password="pw-staff-1234", is_staff=True,
        )
        settings_row = SystemSettings.load()
        settings_row.is_configured = True
        settings_row.save()
        DluxUpdateState.load()
        self.url = reverse("dlux_update_interval")

    def test_a_superuser_sets_the_interval_on_a_read_only_mount(self):
        client = Client()
        client.force_login(self.superuser)
        erofs = OSError(30, "Read-only file system")
        with mock.patch("dlux.updater.channel._atomic_json", side_effect=erofs):
            response = client.post(self.url, {"minutes": "30"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["state"]["check_interval_minutes"], 30)
        self.assertEqual(DluxUpdateState.load().check_interval_minutes, 30)

    def test_an_unsupported_interval_is_rejected(self):
        client = Client()
        client.force_login(self.superuser)
        response = client.post(self.url, {"minutes": "7"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(DluxUpdateState.load().check_interval_minutes, 15)

    def test_the_channel_and_interval_are_hidden_behind_the_panels_one_arrow(self):
        # Both are set once and then left alone, and a slider beside the update
        # rows is easy to nudge by accident. They start folded away — the
        # stylesheet keeps a closed panel out of the tab order — and the panel's
        # single unlabelled arrow, the only one on either card, opens them
        # together with System info's details table.
        client = Client()
        client.force_login(self.superuser)
        html = client.get(reverse("options_view")).content.decode()
        panel = html.index("data-dlux-update-settings")
        for control in ("data-dlux-channel-toggle", "data-dlux-interval-range", "data-dlux-skipped-wrap"):
            self.assertGreater(html.index(control), panel, f"{control} is outside the hidden panel")
        self.assertIn("data-dlux-update-settings data-dlux-more", html,
                      "the settings must be in the half the arrow folds away")
        self.assertEqual(html.count("data-dlux-expand"), 1, "one arrow for both cards, not one each")
        self.assertEqual(html.count("data-dlux-more"), 2)
        self.assertNotIn("dlux-upd-ribbon", html,
                         "the shared last-check line answered for three components and so for none")

    def test_the_response_carries_everything_the_card_renders(self):
        # The card renders from whatever response it last received. When this one
        # answered with the bare updater state, moving the interval slider blanked
        # the application version and digest until the next full poll.
        client = Client()
        client.force_login(self.superuser)
        state = client.post(self.url, {"minutes": "30"}).json()["state"]
        full = client.get(reverse("dlux_update_state")).json()["state"]
        for key in ("image", "image_update_available", "image_update_target", "latest_version_failure"):
            self.assertIn(key, state, f"{key} is missing, so the card would blank what it fills")
        self.assertEqual(state["image"], full["image"])

    def test_a_non_superuser_cannot_change_it(self):
        client = Client()
        client.force_login(self.staff)
        response = client.post(self.url, {"minutes": "5"})
        self.assertIn(response.status_code, (302, 403, 404))
        self.assertEqual(DluxUpdateState.load().check_interval_minutes, 15)


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class ManualCheckRequestTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="checker", email="c@example.com", password="pw-1234-abcd",
        )
        DluxUpdateState.objects.filter(pk=1).delete()
        DluxUpdateState.load()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = RuntimeStore(self._tmp.name).ensure()
        self.service = UpdateService(store=self.store)
        availability_path(self.store).write_text(json.dumps({
            "available": True, "version": "99.0.0", "inline_safe": True, "reason": "",
        }), encoding="utf-8")

    def _queue(self):
        with override_settings(DLUX_UPDATE_RUNTIME_ROOT=self._tmp.name):
            run = queue_run(DluxUpdateRun.ACTION_CHECK, self.user.username)
            self.service.process_next()
        run.refresh_from_db()
        return run

    def test_a_check_asks_composer_and_waits(self):
        run = self._queue()
        request = json.loads(check_policy.request_path(self.store).read_text(encoding="utf-8"))
        self.assertEqual(request["token"], run.token)
        self.assertEqual(run.status, DluxUpdateRun.STATUS_CHECKING)
        self.assertTrue(run.is_active)
        self.assertIsNone(self.service.tick_check_request())
        self.assertEqual(DluxUpdateState.load().latest_version, "")

    def test_the_acknowledged_report_finishes_the_run(self):
        run = self._queue()
        check_policy.ack_path(self.store).write_text(json.dumps({"token": run.token}), encoding="utf-8")
        self.service.tick_check_request()
        run.refresh_from_db()
        self.assertEqual(run.status, DluxUpdateRun.STATUS_COMPLETED)
        state = DluxUpdateState.load()
        self.assertEqual(state.latest_version, "99.0.0")
        self.assertTrue(state.latest_compatible)

    def test_an_ack_for_another_check_is_not_this_ones(self):
        run = self._queue()
        check_policy.ack_path(self.store).write_text(json.dumps({"token": "older"}), encoding="utf-8")
        self.assertIsNone(self.service.tick_check_request())
        run.refresh_from_db()
        self.assertEqual(run.status, DluxUpdateRun.STATUS_CHECKING)

    def _report(self, *, checked_at=None, **fields):
        report = {"available": True, "version": "1.0.0", "inline_safe": True, "reason": "", "channel": "stable"}
        report.update(fields, checked_at=(checked_at or timezone.now()).isoformat())
        availability_path(self.store).write_text(json.dumps(report), encoding="utf-8")

    def _time_out(self, run):
        expired = timezone.now() - timedelta(seconds=check_policy.REQUEST_TIMEOUT_SECONDS + 1)
        DluxUpdateRun.objects.filter(pk=run.pk).update(report={"check_requested_at": expired.isoformat()})
        self.service.tick_check_request()
        run.refresh_from_db()
        return get_ui_state()

    def test_a_missing_report_is_told_by_code(self):
        availability_path(self.store).unlink(missing_ok=True)
        self.assertEqual(self._time_out(self._queue())["last_check_error_code"], "no_report")

    def test_a_release_composer_holds_back_is_named_with_its_reason(self):
        record = self.store.failed / "99.0.0"
        record.mkdir(parents=True)
        (record / "quarantine-reason.txt").write_text("the migration step\nstopped\n", encoding="utf-8")
        self._report(quarantined=["0.0.1", "98.0.0", "99.0.0", "not a version", "9" * 5000, None])
        with override_settings(DLUX_UPDATE_RUNTIME_ROOT=self._tmp.name):
            self.assertEqual(get_ui_state()["held_releases"], [
                {"version": "99.0.0", "reason": "the migration step stopped"}, {"version": "98.0.0", "reason": ""},
            ])
            self._report()
            self.assertEqual(get_ui_state()["held_releases"], [])

    def test_only_a_version_can_be_skipped(self):
        from dlux.updater.service import set_version_skipped

        for text in ("9" * 5000, "soon", "<b>1</b>"):
            with self.assertRaises(UpdaterError):
                set_version_skipped(text)
        self.assertEqual(DluxUpdateState.load().skipped_versions, [])
        self.assertEqual(set_version_skipped("99.0.0")["skipped_versions"], ["99.0.0"])
        # What an earlier release let in can still be taken out.
        DluxUpdateState.objects.update(skipped_versions=["soon"])
        self.assertEqual(set_version_skipped("soon", skipped=False)["skipped_versions"], [])

    def test_an_offer_in_the_last_report_stands_when_composer_does_not_answer(self):
        run = self._queue()
        ui = self._time_out(run)
        self.assertEqual(run.status, DluxUpdateRun.STATUS_COMPLETED)
        self.assertIn("did not finish the check in time", run.progress_log)
        self.assertEqual(ui["latest_version"], "99.0.0")
        self.assertEqual(ui["last_check_error"], "")

    def test_no_answer_is_never_up_to_date(self):
        self._report(checked_at=timezone.now() - timedelta(minutes=10))
        run = self._queue()
        ui = self._time_out(run)
        self.assertEqual(run.status, DluxUpdateRun.STATUS_COMPLETED)
        self.assertEqual(run.report, {"update_available": False, "unanswered": True})
        self.assertNotIn("up to date", run.progress_log)
        self.assertEqual(ui["last_check_error_code"], "no_answer")
        self.assertNotIn("up to date", ui["latest_reason"])

    def test_no_answer_keeps_the_offer_already_on_the_card(self):
        DluxUpdateState.objects.filter(pk=1).update(latest_version="99.0.0", latest_compatible=True)
        self._report(checked_at=timezone.now() - timedelta(minutes=10), available=False, version="", error="no route")
        ui = self._time_out(self._queue())
        self.assertEqual((ui["latest_version"], ui["latest_compatible"]), ("99.0.0", True))
        self.assertEqual(ui["last_check_error_code"], "no_answer")

    def test_a_report_written_after_the_request_is_the_answer(self):
        run = self._queue()
        self._report()
        ui = self._time_out(run)
        self.assertEqual(ui["last_check_error"], "")
        self.assertIn("up to date", ui["latest_reason"])

    def test_a_late_answer_reaches_the_card_by_itself(self):
        self._report(checked_at=timezone.now() - timedelta(minutes=10))
        self._time_out(self._queue())
        self.assertFalse(self.service.follow_composer_report(), "the old report is not an answer")
        self._report(version="99.0.0")
        self.assertTrue(self.service.follow_composer_report())
        ui = get_ui_state()
        self.assertEqual((ui["latest_version"], ui["latest_compatible"]), ("99.0.0", True))
        self.assertEqual(ui["last_check_error"], "")
        self.assertFalse(self.service.follow_composer_report(), "one report is taken over once")

    def test_a_late_failure_is_told(self):
        self._report(checked_at=timezone.now() - timedelta(minutes=10))
        self._time_out(self._queue())
        self._report(available=False, version="", error="PyPI could not be reached")
        self.assertTrue(self.service.follow_composer_report())
        self.assertEqual(get_ui_state()["last_check_error"], "PyPI could not be reached")

    def test_the_card_follows_composers_own_schedule(self):
        checked = timezone.now() - timedelta(minutes=30)
        state = {"latest_version": "99.0.0", "latest_compatible": True, "last_checked_at": checked}
        cases = {
            "newer release": (dict(version="99.1.0"), True, "99.1.0"),
            "failed check": (dict(available=False, version="", error="offline"), False, "99.0.0"),
            "report for the other channel": (dict(version="99.1.0b1", channel="beta"), False, "99.0.0"),
            "older report": (dict(version="99.1.0", checked_at=checked - timedelta(minutes=1)), False, "99.0.0"),
        }
        for name, (report, followed, version) in cases.items():
            with self.subTest(name):
                DluxUpdateState.objects.filter(pk=1).update(**state, last_check_error="", active_run_token="")
                self._report(**report)
                self.assertEqual(self.service.follow_composer_report(), followed)
                ui = get_ui_state()
                self.assertEqual((ui["latest_version"], ui["latest_compatible"]), (version, True))
        for name, change in {"a running update": {"active_run_token": "t"}, "a channel switch": {"last_checked_at": None}}.items():
            with self.subTest(name):
                DluxUpdateState.objects.filter(pk=1).update(**{**state, "active_run_token": "", **change})
                self._report(version="99.1.0")
                self.assertFalse(self.service.follow_composer_report())

    @expect_logs(('dlux', 'WARNING'))
    def test_an_unwritable_request_reads_the_last_report_at_once(self):
        with mock.patch("dlux.updater.check_policy.write_request", side_effect=OSError("ro")):
            run = self._queue()
        self.assertEqual(run.status, DluxUpdateRun.STATUS_COMPLETED)
