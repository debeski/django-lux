"""DjangoLux states intent; Composer executes.

Since 1.8.0 an inline package update is handed to Composer instead of being
performed in-container. These tests pin the hand-off contract — the file
Composer's executor watches — and the escape hatch that restores the legacy path
for a deployment whose Composer predates the `dlux.package_update` action.

The in-container executor is not removed here. A deployed `compose.yml` is
project-owned and names `dlux_update_worker`, `dlux_reconcile` and the supervisor
in a `restart: always`, `org.dlux.restart: protected` service; deleting any of
them in the release a box upgrades *into* would produce a protected crash loop.
Removal is 1.10.0 — see docs/deprecation-countdown.md#in-container-update-executor.
"""
from dlux.tests.harness import setup_test_environment, expect_logs

setup_test_environment()

import json
import os
from datetime import timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from dlux.updater import get_baked_version, package_request
from dlux.updater.runtime import RuntimeStore


class ExecutorRemovedTests(SimpleTestCase):
    """The in-container executor and its `DLUX_UPDATE_EXECUTOR` switch were removed in 1.10.0."""

    def test_the_predicate_is_gone(self):
        import dlux.updater.service as service

        self.assertFalse(hasattr(service, "composer_executes_updates"))

    @override_settings(DLUX_UPDATE_EXECUTOR="inline")
    def test_the_old_setting_no_longer_selects_anything(self):
        import dlux.updater.service as service

        source = open(service.__file__, encoding="utf-8").read()
        self.assertNotIn("DLUX_UPDATE_EXECUTOR", source)


class RequestFileTests(SimpleTestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.store = RuntimeStore(Path(self._tmp.name) / "runtime").ensure()
        self.addCleanup(self._tmp.cleanup)

    def _payload(self):
        return json.loads(package_request.trigger_path(self.store).read_text(encoding="utf-8"))

    def test_the_request_carries_the_agent_action_fields(self):
        """Local file and control-panel command must carry identical fields."""
        package_request.write_request(
            self.store, mode="apply", target_version="1.8.0", backup_mode="full", token="tok-1"
        )

        payload = self._payload()
        self.assertEqual(payload["token"], "tok-1")
        self.assertEqual(
            payload["payload"],
            {"mode": "apply", "target_version": "1.8.0", "backup_mode": "full"},
        )
        self.assertIn("requested_at", payload)

    def test_a_rollback_request_names_no_version(self):
        package_request.write_request(self.store, mode="rollback", token="tok-2")

        self.assertEqual(self._payload()["payload"]["mode"], "rollback")
        self.assertEqual(self._payload()["payload"]["target_version"], "")

    def test_an_unknown_mode_is_refused(self):
        from dlux.updater import UpdaterError

        with self.assertRaises(UpdaterError):
            package_request.write_request(self.store, mode="destroy")
        self.assertFalse(package_request.trigger_path(self.store).exists())

    def test_the_request_is_written_atomically(self):
        package_request.write_request(self.store, mode="apply", token="tok-3")

        leftovers = [p.name for p in self.store.state_dir.iterdir() if p.name.startswith(".")]
        self.assertEqual(leftovers, [])

    def test_an_operation_id_is_carried_through_when_present(self):
        package_request.write_request(self.store, mode="apply", token="t", operation_id="op-9")
        self.assertEqual(self._payload()["operation_id"], "op-9")

    def test_no_operation_id_key_for_a_local_request(self):
        package_request.write_request(self.store, mode="apply", token="t")
        self.assertNotIn("operation_id", self._payload())


def apps_backups_exist():
    from django.apps import apps

    return apps.get_model("dlux", "SystemBackup").objects.exists()


class HandoffTests(TestCase):
    """The run itself, not just `write_request`.

    Every field of the request file was pinned below, and the hand-off still
    could not write one: it read `control_operation_id` off the run — a field
    that lives on DluxImageUpdate — so an apply died with AttributeError after
    "Started apply request." and before Composer was told anything. Drive the
    real path, from a queued run to the file on the volume.
    """

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.store = RuntimeStore(Path(self._tmp.name) / "runtime").ensure()
        self.addCleanup(self._tmp.cleanup)

    def _run_model(self):
        from django.apps import apps

        return apps.get_model("dlux", "DluxUpdateRun")

    def _state(self):
        from django.apps import apps

        return apps.get_model("dlux", "DluxUpdateState").load()

    def _queue(self, action, *, target_version="1.8.8", backup_mode="data"):
        Run = self._run_model()
        run = Run.objects.create(
            action=action,
            status=Run.STATUS_QUEUED,
            is_active=True,
            target_version=target_version,
            backup_mode=backup_mode,
        )
        state = self._state()
        state.active_run_token = run.token
        state.save(update_fields=["active_run_token"])
        return run

    def _ack(self, token, exit_code=0):
        package_request.ack_path(self.store).write_text(
            json.dumps({"token": token, "exit_code": exit_code}), encoding="utf-8"
        )

    def _composer_status(self, payload):
        from dlux.updater.image_update import status_path

        status_path(self.store).write_text(json.dumps(payload), encoding="utf-8")

    def _service(self):
        from dlux.updater.service import UpdateService

        return UpdateService(store=self.store)

    def _payload(self):
        return json.loads(package_request.trigger_path(self.store).read_text(encoding="utf-8"))

    def test_an_apply_run_reaches_composer(self):
        Run = self._run_model()
        queued = self._queue(Run.ACTION_APPLY)

        run = self._service().process_next()

        self.assertEqual(run.pk, queued.pk)
        self.assertEqual(run.status, Run.STATUS_APPLYING, run.error)
        payload = self._payload()
        self.assertEqual(payload["token"], run.token)
        self.assertEqual(payload["payload"]["mode"], package_request.APPLY)
        self.assertEqual(payload["payload"]["target_version"], "1.8.8")
        self.assertEqual(payload["payload"]["backup_mode"], "data")
        self.assertNotIn("operation_id", payload, "a package run is local; it has no control operation")

    def test_an_apply_is_refused_before_the_backup_on_a_nearly_full_volume(self):
        # R2-014: a 12 MB runtime volume filled during the apply and the run hung.
        from collections import namedtuple
        from unittest import mock

        Run = self._run_model()
        queued = self._queue(Run.ACTION_APPLY)
        usage = namedtuple("usage", "total used free")(12 << 20, 11 << 20, 1 << 20)
        with mock.patch("dlux.updater.service.shutil.disk_usage", return_value=usage):
            self._service().process_next()
        queued.refresh_from_db()
        self.assertEqual(queued.status, Run.STATUS_FAILED)
        self.assertIn("1 MB free", queued.error)
        self.assertFalse(package_request.trigger_path(self.store).exists())
        self.assertFalse(apps_backups_exist())

    def test_a_rollback_run_reaches_composer_without_a_version(self):
        Run = self._run_model()
        self._queue(Run.ACTION_ROLLBACK, target_version="1.8.7")

        run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_APPLYING, run.error)
        self.assertEqual(self._payload()["payload"]["mode"], package_request.ROLLBACK)
        self.assertEqual(self._payload()["payload"]["target_version"], "")

    def test_the_run_log_is_written_in_the_site_language(self):
        """The log read English inside the Arabic dialog; dlux's own lines follow the site."""
        from unittest.mock import patch

        from dlux.translations.strings.ar import STRINGS as AR

        Run = self._run_model()
        self._queue(Run.ACTION_ROLLBACK, target_version="1.8.7", backup_mode="skip")
        with patch("dlux.translations.get_strings", return_value=AR):
            run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_APPLYING, run.error)
        lines = run.progress_log.splitlines()
        for key in (
            "dlux_update_log_started_rollback",
            "dlux_update_log_backup_skip_rollback",
            "dlux_update_log_handoff_rollback",
        ):
            self.assertIn(AR[key], lines)
        self.assertNotIn("Started rollback request.", run.progress_log)

    def test_composers_progress_is_not_overwritten_while_it_executes(self):
        """That file is the only progress the modal has once web restarts.

        Before the hand-off DjangoLux owns it (it shows the pre-update backup);
        once Composer is executing, nothing DjangoLux does may write over it.
        """
        Run = self._run_model()
        self._queue(Run.ACTION_APPLY)
        service = self._service()
        service.process_next()
        self._composer_status({"status": "running", "kind": "package", "message": "staging"})

        service.process_next()
        service.tick_package_update()

        self.assertEqual(package_request.composer_progress(self.store)["message"], "staging")

    def test_the_backup_is_not_what_the_page_reads_once_composer_works(self):
        """The file kept saying "backing up" until Composer's end, so the bar jumped back to it."""
        from dlux.updater.image_update import read_deploy_status

        Run = self._run_model()
        self._queue(Run.ACTION_APPLY)
        asked = []
        write = package_request.write_request

        def watched(*args, **kwargs):
            asked.append(read_deploy_status(self.store))
            return write(*args, **kwargs)

        with patch.object(package_request, "write_request", watched):
            run = self._service().process_next()

        self.assertEqual((asked[0]["status"], asked[0]["kind"], asked[0]["run_token"]), ("applying", "inline", run.token))
        self.assertEqual(read_deploy_status(self.store), asked[0], "from here the file is Composer's")

    def test_a_composer_without_steps_gets_a_word_its_page_knows(self):
        from dlux.updater import ops
        from dlux.updater.image_update import read_deploy_status

        Run = self._run_model()
        for version, word in (("1.13.0", "restarting"), ("1.13.1b1", "applying"), ("1.13.1", "applying"), ("", "applying")):
            with self.subTest(composer=version):
                Run.objects.all().delete()
                self._queue(Run.ACTION_APPLY)
                with patch.object(ops, "resident_composer_version", lambda store=None: version), \
                        patch.object(package_request, "pending_token", lambda store: ""):
                    self._service().process_next()
                self.assertEqual(read_deploy_status(self.store)["status"], word)

    def test_a_run_shows_the_step_composer_is_at(self):
        from dlux.updater.service import serialize_run

        Run = self._run_model()
        self._queue(Run.ACTION_APPLY)
        run = self._service().process_next()
        step = {"kind": "package", "status": "restarting", "request_token": run.token, "log": ["Staging it", "Restarting it"]}
        with patch("dlux.updater.image_update._state_dir", return_value=self.store.root / "state"):
            self.assertEqual(serialize_run(run)["stage"], "", "Composer has not begun")
            self._composer_status(step)
            shown = serialize_run(run, include_log=True)
            self.assertEqual(shown["stage"], "restarting")
            self.assertEqual(shown["stage_log"], ["Staging it", "Restarting it"])
            self.assertEqual(shown["progress_log"], run.progress_log)
            self.assertNotIn("stage_log", serialize_run(run))
            self._composer_status({**step, "log": {"odd": 1}})
            self.assertEqual(serialize_run(run, include_log=True)["stage_log"], [])
            self._composer_status({**step, "request_token": "another"})
            self.assertEqual(serialize_run(run)["stage"], "")
            run.is_active = False
            self.assertNotIn("stage", serialize_run(run))

    def test_the_run_fails_cleanly_while_composer_still_holds_one(self):
        Run = self._run_model()
        package_request.write_request(self.store, mode=package_request.APPLY, token="tok-held")
        self._queue(Run.ACTION_APPLY)

        run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_FAILED)
        self.assertIn("already performing", run.error)
        self.assertEqual(self._payload()["token"], "tok-held", "the held request is untouched")

    def _update_backups(self):
        from django.apps import apps

        SystemBackup = apps.get_model("dlux", "SystemBackup")
        return list(SystemBackup.objects.filter(trigger=SystemBackup.TRIGGER_UPDATE))

    def test_an_apply_backs_up_before_composer_is_told(self):
        """Lost with the in-container executor in 1.10.0; the settings promise it."""
        Run = self._run_model()
        self._queue(Run.ACTION_APPLY, backup_mode="data")

        run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_APPLYING, run.error)
        backups = self._update_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].status, "completed")
        self.assertFalse(backups[0].media_included)
        self.assertEqual(run.backup_token, backups[0].token)
        self.assertIn("data-only pre-update", run.progress_log)
        self.assertEqual(self._payload()["token"], run.token)

    def test_a_rollback_backs_up_too(self):
        Run = self._run_model()
        self._queue(Run.ACTION_ROLLBACK, target_version="1.8.7", backup_mode="full")

        run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_APPLYING, run.error)
        backups = self._update_backups()
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].media_included)
        self.assertIn("pre-rollback", run.progress_log)

    def test_skip_hands_off_without_a_backup(self):
        Run = self._run_model()
        self._queue(Run.ACTION_APPLY, backup_mode="skip")

        run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_APPLYING, run.error)
        self.assertEqual(self._update_backups(), [])
        self.assertEqual(run.backup_token, "")

    @expect_logs(('dlux', 'ERROR'))
    def test_a_failed_backup_stops_the_update_before_the_request(self):
        from unittest import mock

        Run = self._run_model()
        self._queue(Run.ACTION_APPLY)

        with mock.patch("dlux.backup.create.write_system_backup", side_effect=RuntimeError("disk full")):
            run = self._service().process_next()

        self.assertEqual(run.status, Run.STATUS_FAILED)
        self.assertIn("backup failed", run.error)
        self.assertFalse(package_request.trigger_path(self.store).exists(), "Composer must never hear of it")


class HandoffCompletionTests(TestCase):
    """Somebody has to end the run Composer executed.

    The hand-off ends at the request file; nothing in the web/worker process can
    see what Composer did next. Until the ack was read back, a handed-off run
    stayed `is_active` for ever — and `queue_run` refuses to queue anything while
    one is active, so a single update wedged the deployment permanently.
    """

    def setUp(self):
        self._tmp = TemporaryDirectory()
        root = Path(self._tmp.name)
        self.store = RuntimeStore(root / "runtime").ensure()
        # Completing a hand-off collects the now-active release's static files,
        # which shells out through the project's manage.py.
        self.base_dir = root / "project"
        self.base_dir.mkdir()
        (self.base_dir / "manage.py").write_text("# generated\n", encoding="utf-8")
        self.addCleanup(self._tmp.cleanup)

    def _models(self):
        from django.apps import apps

        return apps.get_model("dlux", "DluxUpdateRun"), apps.get_model("dlux", "DluxUpdateState")

    def _service(self):
        from dlux.updater.service import UpdateService

        class _Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        return UpdateService(store=self.store, command_runner=lambda *a, **k: _Completed())

    def _tick(self):
        with override_settings(BASE_DIR=self.base_dir):
            return self._service().tick_package_update()

    def _applying_run(self, *, started_at=None):
        Run, State = self._models()
        run = Run.objects.create(
            action=Run.ACTION_APPLY,
            status=Run.STATUS_APPLYING,
            is_active=True,
            # What Composer leaves on an empty volume: the baked release active,
            # and this process running it.
            target_version=get_baked_version(),
            started_at=started_at or timezone.now(),
        )
        state = State.load()
        state.active_run_token = run.token
        state.save(update_fields=["active_run_token"])
        return run

    def _ack(self, token, exit_code=0):
        package_request.ack_path(self.store).write_text(
            json.dumps({"token": token, "exit_code": exit_code}), encoding="utf-8"
        )

    def _composer_status(self, payload):
        from dlux.updater.image_update import status_path

        status_path(self.store).write_text(json.dumps(payload), encoding="utf-8")

    def test_an_applied_release_completes_the_run(self):
        Run, State = self._models()
        run = self._applying_run()
        self._ack(run.token, 0)

        finished = self._tick()

        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_COMPLETED)
        self.assertFalse(finished.is_active)
        self.assertEqual(State.load().active_run_token, "", "the next update must be queueable")

    def test_a_run_stays_open_until_composer_acknowledges_it(self):
        Run, _State = self._models()
        run = self._applying_run()

        self.assertIsNone(self._tick())

        run.refresh_from_db()
        self.assertEqual(run.status, Run.STATUS_APPLYING)
        self.assertTrue(run.is_active)

    def test_an_ack_for_another_token_is_not_this_run(self):
        Run, _State = self._models()
        run = self._applying_run()
        self._ack("some-older-token", 0)

        self.assertIsNone(self._tick())
        run.refresh_from_db()
        self.assertEqual(run.status, Run.STATUS_APPLYING)

    def test_a_rolled_back_update_is_reported_as_rolled_back(self):
        Run, _State = self._models()
        run = self._applying_run()
        self._ack(run.token, 1)
        self._composer_status({
            "kind": "package", "ok": False, "rolled_back": True,
            "message": "Health check failed. Rolled back to 1.8.6.",
        })

        finished = self._tick()

        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_ROLLED_BACK)
        self.assertIn("Rolled back", finished.error)

    def test_the_whole_outcome_comes_from_composers_result(self):
        """Its own file names the request; the shared one is served to anyone and holds one line."""
        from dlux.updater.service import serialize_run

        Run, _State = self._models()
        run = self._applying_run()
        self._ack(run.token, 1)
        message = "worker did not start: dlux.W201: no. Rolled back to 1.19.4."
        outcome = {
            "kind": "package", "request_token": run.token, "ok": False, "rolled_back": True, "message": message,
            "log": ["Staging DjangoLux 1.20.0", "Rolling back to 1.19.4", message], "detail": "worker logs:\nTraceback password=hunter2",
        }
        path = package_request.ack_path(self.store).with_name(package_request.RESULT_FILENAME)
        path.write_text(json.dumps({**outcome, "request_token": "another", "message": "not this one"}))
        self._composer_status({"kind": "package", "status": "failed", "rolled_back": True, "message": "the shared line"})
        self.assertEqual(package_request.read_result(run.token, self.store), {})
        path.write_text(json.dumps(outcome))

        finished = self._tick()

        finished.refresh_from_db()
        self.assertEqual((finished.status, finished.error), (Run.STATUS_ROLLED_BACK, message))
        self.assertEqual(finished.progress_log.splitlines()[:2], ["Staging DjangoLux 1.20.0", "Rolling back to 1.19.4"])
        self.assertEqual(finished.progress_log.count(message), 1)
        self.assertIn("worker logs:", finished.report["composer_detail"])
        self.assertNotIn("hunter2", finished.report["composer_detail"])
        self.assertNotIn("worker logs:", finished.progress_log, "the log is mirrored to a file anyone can read")
        self.assertIn("composer_detail", serialize_run(finished, include_log=True)["report"])
        self.assertNotIn("composer_detail", serialize_run(finished)["report"])

    def _result(self, run, **over):
        path = package_request.ack_path(self.store).with_name(package_request.RESULT_FILENAME)
        path.write_text(json.dumps({"kind": "package", "request_token": run.token, "ok": False, **over}), encoding="utf-8")

    def test_an_update_that_could_not_be_undone_is_a_failure(self):
        """Exit 3: the earlier release is active, but the site does not run on it either."""
        Run, _State = self._models()
        for source in ("result", "status"):
            with self.subTest(source):
                run = self._applying_run()
                self._ack(run.token, 3)
                outcome = {"rolled_back": True, "critical": True, "message": "It did not become healthy either."}
                if source == "result":
                    self._result(run, **outcome)
                else:
                    self._result(run, request_token="another")
                    self._composer_status({"kind": "package", **outcome})
                finished = self._tick()
                finished.refresh_from_db()
                self.assertEqual((finished.status, finished.error), (Run.STATUS_FAILED, "It did not become healthy either."))

    def test_the_steps_are_logged_once_however_long_the_check_takes(self):
        run = self._applying_run()
        self._ack(run.token, 0)
        self._result(run, ok=True, message="It is active.", log=["Staging it", "Restarting it", "It is active."])
        from dlux.updater.service import UpdateService

        with patch.object(UpdateService, "_verify_handoff", side_effect=[None, None, ""]):
            self.assertIsNone(self._tick())
            self.assertIsNone(self._tick())
            finished = self._tick()
        finished.refresh_from_db()
        lines = finished.progress_log.splitlines()
        self.assertEqual([lines.count(line) for line in ("Staging it", "Restarting it", "It is active.")], [1, 1, 1])

    def test_an_odd_or_a_large_result_cannot_hold_the_worker(self):
        Run, _State = self._models()
        for log in ({"a": 1}, 7, "text", None):
            run = self._applying_run()
            self._ack(run.token, 1)
            self._result(run, message="No.", log=log, detail="خطأ في الخدمة " * 2000)
            finished = self._tick()
            finished.refresh_from_db()
            self.assertEqual((finished.status, finished.error), (Run.STATUS_FAILED, "No."))
            self.assertIn("خطأ", finished.report["composer_detail"])

    def test_an_older_composers_logs_stay_out_of_the_public_files(self):
        """Before 1.13.1 its message held the services' last lines."""
        from dlux.updater.image_update import log_path, status_path

        Run, _State = self._models()
        run = self._applying_run()
        self._ack(run.token, 1)
        self._composer_status({"kind": "package", "rolled_back": True, "message": (
            "Containers failed to become healthy: web (failed)\n\nweb logs:\nTraceback\nhost db.internal refused\n\n"
            "Next steps:\n- read more Rolled back to 1.19.4.")})
        finished = self._tick()
        finished.refresh_from_db()
        self.assertEqual((finished.status, finished.error), (
            Run.STATUS_ROLLED_BACK, "Containers failed to become healthy: web (failed). Rolled back to 1.19.4."))
        self.assertIn("db.internal", finished.report["composer_detail"])
        for path in (status_path(self.store), log_path(self.store)):
            self.assertNotIn("db.internal", path.read_text(encoding="utf-8") if path.exists() else "")

    def test_the_public_files_name_no_address_and_no_value(self):
        from dlux.updater.image_update import log_path, status_path

        run = self._applying_run()
        self._ack(run.token, 1)
        said = 'worker did not start: django.db.utils.OperationalError: server at "172.20.0.2" refused user "shop_admin"'
        self._result(run, message=said, log=["Staging it", said])
        finished = self._tick()
        finished.refresh_from_db()
        self.assertEqual(finished.error, said)
        for path in (status_path(self.store), log_path(self.store)):
            text = path.read_text(encoding="utf-8")
            self.assertIn("OperationalError", text)
            self.assertNotIn("172.20.0.2", text)
            self.assertNotIn("shop_admin", text)

    def test_every_line_of_a_database_error_is_shortened(self):
        from dlux.updater.service import _public_text

        said = _public_text(
            'django.db.utils.IntegrityError: duplicate key value violates unique constraint "shop_email"\n'
            "DETAIL:  Key (email)=(a@example.org) already exists.\n"
            "LINE 1: SELECT 'secret'\n"
            'django.db.utils.DataError: invalid input: "Test Per')
        for value in ("shop_email", "example.org", "secret", "Test Per"):
            self.assertNotIn(value, said)
        self.assertIn("duplicate key value violates unique constraint", said)
        for line, shown in (
            ("DETAIL:  Failing row contains (1, Test Person, 0912345678).", "DETAIL: […]"),
            ("CONTEXT:  COPY shop, line 3: Test Person", "CONTEXT: […]"),
            ("STATEMENT:  SELECT 1 FROM shop", "STATEMENT: […]"),
            ('MIGRATE FAILED: invalid input syntax for type integer: "Test Person"',
             "MIGRATE FAILED: invalid input syntax for type integer: […]"),
            ('CommandError: insert or update violates foreign key constraint "shop_fk"',
             "CommandError: insert or update violates foreign key constraint […]"),
            ("\x1b[31;1mDETAIL:  Key (email)=(someone@example.com) is duplicated.\x1b[0m", "DETAIL: […]"),
            ("\x1b[1m172.18.0.3 refused", "[address] refused"),
            ('connection to server at "db" (172.18.0.3) failed: FATAL:  no role "shop"',
             "connection to server at […] ([address]) failed: FATAL:  no role […]"),
            ("\tHINT: Set it to [SELF, NONCE].", "\tHINT: Set it to [SELF, NONCE]."),
            ("django.db.utils.DataError: it isn't a number: 'Test Person'", "django.db.utils.DataError: it isn't a number: […]"),
        ):
            self.assertEqual(_public_text(line), shown)
        self.assertEqual(_public_text("web's log: it's \"fine\""), "web's log: it's \"fine\"")

    def test_needs_a_human_is_carried_through(self):
        """Composer's exit 3: the rollback was not healthy either."""
        Run, _State = self._models()
        run = self._applying_run()
        self._ack(run.token, 3)

        finished = self._tick()

        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_FAILED)
        self.assertIn("needs an operator", finished.error)

    def test_a_hand_off_composer_never_acknowledged_is_eventually_failed(self):
        from dlux.updater.service import PACKAGE_HANDOFF_TIMEOUT

        Run, State = self._models()
        run = self._applying_run(
            started_at=timezone.now() - PACKAGE_HANDOFF_TIMEOUT - timedelta(minutes=1)
        )

        finished = self._tick()

        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_FAILED)
        self.assertIn("did not acknowledge", finished.error)
        self.assertEqual(State.load().active_run_token, "")

    def test_a_hand_off_on_a_full_volume_fails_without_the_30_minute_wait(self):
        from collections import namedtuple
        from unittest import mock

        from dlux.updater.service import RUNTIME_FULL_GRACE, previous_apply_failure

        Run, State = self._models()
        run = self._applying_run(started_at=timezone.now() - RUNTIME_FULL_GRACE - timedelta(seconds=5))
        full = namedtuple("usage", "total used free")(12 << 20, 12 << 20, 0)
        with mock.patch("dlux.updater.service.shutil.disk_usage", return_value=full):
            finished = self._tick()
        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_FAILED)
        self.assertIn("volume is full", finished.error)
        self.assertEqual(State.load().active_run_token, "")
        self.assertIsNone(previous_apply_failure(run.target_version), "the release was never tried")

    def test_nothing_happens_without_an_active_run(self):
        self.assertIsNone(self._tick())


class RunLogCatalogTests(SimpleTestCase):
    """Every run-log line the updater writes has both catalogs, and English matches the code."""

    def test_literal_keys_match_their_english_and_have_arabic(self):
        import re

        from dlux.translations.strings.ar import STRINGS as AR
        from dlux.translations.strings.en import STRINGS as EN

        source = (Path(__file__).resolve().parents[1] / "updater" / "service.py").read_text(encoding="utf-8")
        pairs = re.findall(r'_log_line\(\s*"(dlux_update_log_[a-z_]+)",\s*((?:"[^"]*"\s*)+)', source)
        self.assertGreaterEqual(len(pairs), 14)
        for key, literals in pairs:
            with self.subTest(key=key):
                english = "".join(re.findall(r'"([^"]*)"', literals))
                self.assertEqual(EN[key], english)
                self.assertTrue(AR[key].strip())

    def test_slots_are_filled_once(self):
        from dlux.updater.service import _log_line

        line = _log_line("dlux_update_log_missing_key", "{error} at {version}", error="bad {version}", version="1.2")
        self.assertEqual(line, "bad {version} at 1.2")

    def test_composed_keys_exist_for_every_action(self):
        from dlux.translations.strings.ar import STRINGS as AR
        from dlux.translations.strings.en import STRINGS as EN

        keys = [f"dlux_update_log_started_{action}" for action in ("check", "apply", "rollback")]
        keys += [f"dlux_update_log_handoff_{mode}" for mode in (package_request.APPLY, package_request.ROLLBACK)]
        keys += [
            f"dlux_update_log_backup_{scope}_{action}"
            for scope in ("data", "full", "skip") for action in ("update", "rollback")
        ]
        for key in keys:
            with self.subTest(key=key):
                self.assertIn(key, EN)
                self.assertIn(key, AR)


class PendingTokenTests(SimpleTestCase):
    """A second swap must not start while Composer is mid-flight on the first."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.store = RuntimeStore(Path(self._tmp.name) / "runtime").ensure()
        self.addCleanup(self._tmp.cleanup)

    def test_no_request_means_nothing_pending(self):
        self.assertEqual(package_request.pending_token(self.store), "")

    def test_an_unacknowledged_request_is_pending(self):
        package_request.write_request(self.store, mode="apply", token="tok-1")
        self.assertEqual(package_request.pending_token(self.store), "tok-1")

    def test_an_acknowledged_request_is_not_pending(self):
        package_request.write_request(self.store, mode="apply", token="tok-1")
        package_request.ack_path(self.store).write_text(
            json.dumps({"token": "tok-1", "exit_code": 0}), encoding="utf-8")

        self.assertEqual(package_request.pending_token(self.store), "")

    def test_an_ack_for_an_older_token_leaves_the_new_one_pending(self):
        package_request.ack_path(self.store).write_text(
            json.dumps({"token": "old", "exit_code": 0}), encoding="utf-8")
        package_request.write_request(self.store, mode="apply", token="new")

        self.assertEqual(package_request.pending_token(self.store), "new")

    def test_an_unreadable_request_is_not_treated_as_pending(self):
        """A corrupt file must not wedge every future update."""
        package_request.trigger_path(self.store).write_text("{not json", encoding="utf-8")
        self.assertEqual(package_request.pending_token(self.store), "")

    def test_a_failed_ack_still_clears_pending(self):
        """Composer failing is not the same as Composer still working."""
        package_request.write_request(self.store, mode="apply", token="tok-1")
        package_request.ack_path(self.store).write_text(
            json.dumps({"token": "tok-1", "exit_code": 3}), encoding="utf-8")

        self.assertEqual(package_request.pending_token(self.store), "")
        self.assertEqual(package_request.read_ack(self.store)["exit_code"], 3)


class AvailabilityTests(SimpleTestCase):
    """DjangoLux reads what Composer published; it never reaches PyPI itself."""

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.store = RuntimeStore(Path(self._tmp.name) / "runtime").ensure()
        self.addCleanup(self._tmp.cleanup)

    def _publish(self, payload):
        package_request.availability_path(self.store).write_text(
            json.dumps(payload), encoding="utf-8")

    def test_nothing_published_reads_as_unknown_not_up_to_date(self):
        """The distinction the UI must not blur: unknown != up to date."""
        self.assertEqual(package_request.read_availability(self.store), {})

    def test_a_published_report_is_returned(self):
        self._publish({"available": True, "version": "1.9.0", "inline_safe": True})
        report = package_request.read_availability(self.store)

        self.assertTrue(report["available"])
        self.assertEqual(report["version"], "1.9.0")

    def test_an_error_report_is_surfaced_not_swallowed(self):
        """A failed check must not look like 'no update available'."""
        self._publish({"available": False, "version": "", "error": "attestation invalid"})

        self.assertEqual(
            package_request.read_availability(self.store)["error"], "attestation invalid")

    def test_a_corrupt_report_reads_as_unknown(self):
        package_request.availability_path(self.store).write_text("{not json", encoding="utf-8")
        self.assertEqual(package_request.read_availability(self.store), {})

    def test_a_release_requiring_an_image_rebuild_is_reported_as_such(self):
        self._publish({
            "available": True, "version": "2.0.0", "inline_safe": False,
            "reason": "DjangoLux 2.0.0 requires a project image rebuild.",
        })
        report = package_request.read_availability(self.store)

        self.assertFalse(report["inline_safe"])
        self.assertIn("image rebuild", report["reason"])


class WithoutComposerTests(SimpleTestCase):
    """DjangoLux runs fine without Composer; it only loses inline updates.

    Composer is required *for updates* from 1.8.0, not for DjangoLux to work. A
    laptop checkout, a bare `runserver`, or any deployment that never enabled
    inline updates must be unaffected — no crash, no volume, no network.
    """

    def test_inline_updates_are_off_unless_explicitly_enabled(self):
        """The default: nothing about the updater engages at all."""
        from dlux.updater.service import updates_enabled

        with override_settings():
            del settings.DLUX_INLINE_UPDATES_ENABLED
            self.assertFalse(updates_enabled())

    @override_settings(DLUX_UPDATE_RUNTIME_ROOT="/nonexistent/dlux-runtime")
    def test_reading_an_absent_runtime_volume_never_raises(self):
        """The panel reads these on a stack that has no volume at all."""
        self.assertEqual(package_request.read_availability(), {})
        self.assertEqual(package_request.read_ack(), {})
        self.assertEqual(package_request.pending_token(), "")
        self.assertEqual(package_request.composer_progress(), {})

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=False)
    def test_queueing_is_refused_with_a_message_not_a_crash(self):
        from dlux.updater import UpdaterError
        from dlux.updater.service import queue_daily_check_if_due, queue_run

        with self.assertRaises(UpdaterError):
            queue_run("check")
        self.assertIsNone(queue_daily_check_if_due())

    @override_settings(DLUX_UPDATE_RUNTIME_ROOT="/nonexistent/dlux-runtime")
    def test_an_unusable_runtime_volume_is_a_named_error(self):
        """Not a raw OSError from inside mkdir — this is a configuration problem."""
        from dlux.updater import UpdaterError
        from dlux.updater.service import runtime_store

        with self.assertRaises(UpdaterError) as caught:
            runtime_store()
        self.assertIn("DLUX_INLINE_UPDATES_ENABLED", str(caught.exception))


class UnusableRuntimeVolumeTests(SimpleTestCase):
    """Updates on, but the volume backing them is not writable.

    The worst available outcome is the one to prevent: offering the button,
    accepting the click, and leaving the run at "queued" forever because nothing
    can drain it. The failure must be visible before anyone clicks.
    """

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        # Build an unwritable parent rather than assuming /opt is one: as root
        # (CI containers) it is writable, and the test would silently invert.
        self.locked = Path(self._tmp.name) / "locked"
        self.locked.mkdir()
        os.chmod(self.locked, 0o500)
        self.addCleanup(os.chmod, self.locked, 0o700)
        self.unwritable = str(self.locked / "runtime")

    def _problem(self, root):
        from dlux.updater.service import local_runtime_volume_problem

        with override_settings(DLUX_UPDATE_RUNTIME_ROOT=root):
            return local_runtime_volume_problem()

    def test_a_writable_path_reports_no_problem(self):
        self.assertEqual(self._problem(f"{self._tmp.name}/runtime"), "")

    def test_an_unwritable_root_is_reported(self):
        """The laptop case: the default /opt path is not writable without root."""
        if os.geteuid() == 0:
            self.skipTest("root can write anywhere; the probe cannot be exercised")
        self.assertIn("not writable", self._problem(self.unwritable))

    def test_the_probe_creates_nothing(self):
        """It runs on every panel render; it must not have side effects."""
        from pathlib import Path

        root = Path(self._tmp.name) / "runtime"
        self._problem(str(root))
        self.assertFalse(root.exists())

    def test_the_panel_reports_updates_unavailable_with_the_reason(self):
        from dlux.updater.service import inline_updates_available

        if os.geteuid() == 0:
            self.skipTest("root can write anywhere; the probe cannot be exercised")
        with override_settings(DLUX_INLINE_UPDATES_ENABLED=True,
                               DLUX_UPDATE_RUNTIME_ROOT=self.unwritable):
            self.assertFalse(inline_updates_available())

    def test_a_disabled_deployment_is_unavailable_without_blaming_the_volume(self):
        """Nothing is wrong there — updates are simply off, so say only that."""
        import inspect

        from dlux.updater import service

        with override_settings(DLUX_INLINE_UPDATES_ENABLED=False,
                               DLUX_UPDATE_RUNTIME_ROOT=self.unwritable):
            self.assertFalse(service.updates_enabled())
            self.assertFalse(service.inline_updates_available())
        # The reason is computed only when updates are switched on, so a disabled
        # deployment never shows a volume complaint it cannot act on.
        self.assertIn(
            "runtime_volume_problem(state) if updates_enabled() else",
            inspect.getsource(service.serialize_state),
        )


class RuntimeVolumeAuthorityTests(TestCase):
    """Whoever writes the runtime volume decides whether updates can run.

    Celery owns the write loop since 1.8.0 and web mounts the same volume
    read-only, so web probing its own mount answered a question nobody asked and
    disabled the panel — and refused a manual check — on a healthy deployment.
    Web reads the writer's recorded verdict instead.
    """

    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.locked = Path(self._tmp.name) / "locked"
        self.locked.mkdir()
        os.chmod(self.locked, 0o500)
        self.addCleanup(os.chmod, self.locked, 0o700)
        self.unwritable = str(self.locked / "runtime")
        self.writable = f"{self._tmp.name}/runtime"

    def _read_only_web(self):
        return override_settings(
            DLUX_INLINE_UPDATES_ENABLED=True, DLUX_UPDATE_RUNTIME_ROOT=self.unwritable
        )

    def test_the_workers_verdict_beats_this_process_mount(self):
        from dlux.updater.service import get_ui_state, record_worker_volume_report

        if os.geteuid() == 0:
            self.skipTest("root can write anywhere; the probe cannot be exercised")
        record_worker_volume_report()
        with self._read_only_web():
            state = get_ui_state()
        self.assertEqual(state["unavailable_reason"], "")
        self.assertTrue(state["enabled"])

    def test_a_read_only_web_mount_no_longer_refuses_queueing(self):
        from dlux.updater.service import queue_run, record_worker_volume_report

        if os.geteuid() == 0:
            self.skipTest("root can write anywhere; the probe cannot be exercised")
        record_worker_volume_report()
        with self._read_only_web():
            run = queue_run("check", username="tester")
        self.assertEqual(run.action, "check")
        self.assertEqual(run.status, "queued")

    def test_the_workers_problem_is_what_the_panel_reports(self):
        from dlux.updater.service import get_ui_state, record_worker_volume_report

        record_worker_volume_report("The runtime volume at /opt/dlux-runtime is not writable.")
        with override_settings(DLUX_INLINE_UPDATES_ENABLED=True,
                               DLUX_UPDATE_RUNTIME_ROOT=self.writable):
            state = get_ui_state()
        self.assertIn("not writable", state["unavailable_reason"])
        self.assertFalse(state["enabled"])

    def test_without_a_report_the_local_probe_still_stands_in(self):
        """A laptop, a fresh install, a single-process deployment."""
        from dlux.updater.service import runtime_volume_problem

        if os.geteuid() == 0:
            self.skipTest("root can write anywhere; the probe cannot be exercised")
        with self._read_only_web():
            self.assertIn("not writable", runtime_volume_problem())

    def test_a_worker_that_went_quiet_refuses_the_queue(self):
        """Nothing would drain the run — the original guard's real concern."""
        from datetime import timedelta

        from django.utils import timezone

        from dlux.models import DluxUpdateState
        from dlux.updater import UpdaterError
        from dlux.updater.service import get_ui_state, queue_run, record_worker_volume_report

        record_worker_volume_report()
        DluxUpdateState.objects.filter(pk=1).update(
            worker_seen_at=timezone.now() - timedelta(hours=1)
        )
        with override_settings(DLUX_INLINE_UPDATES_ENABLED=True,
                               DLUX_UPDATE_RUNTIME_ROOT=self.writable):
            self.assertTrue(get_ui_state()["worker_stale"])
            with self.assertRaises(UpdaterError) as caught:
                queue_run("check")
        self.assertIn("has not reported", str(caught.exception))

    def test_the_report_is_not_rewritten_on_every_tick(self):
        """The state tick fires every few seconds; this is one row."""
        from dlux.updater.service import record_worker_volume_report

        first = record_worker_volume_report()
        stamp = first.worker_seen_at
        second = record_worker_volume_report()
        self.assertEqual(second.worker_seen_at, stamp)

    def test_a_changed_verdict_is_written_immediately(self):
        from dlux.updater.service import record_worker_volume_report, worker_volume_report

        record_worker_volume_report()
        record_worker_volume_report("volume gone")
        self.assertEqual(worker_volume_report()["problem"], "volume gone")


class ProgressTests(SimpleTestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.store = RuntimeStore(Path(self._tmp.name) / "runtime").ensure()
        self.addCleanup(self._tmp.cleanup)

    def _status(self, payload):
        from dlux.updater.image_update import status_path

        status_path(self.store).write_text(json.dumps(payload), encoding="utf-8")

    def test_package_progress_is_returned(self):
        self._status({"status": "running", "kind": "package", "message": "staging"})
        self.assertEqual(package_request.composer_progress(self.store)["message"], "staging")

    def test_an_image_deploys_progress_is_not_mistaken_for_a_package_update(self):
        self._status({"status": "running", "kind": "image"})
        self.assertEqual(package_request.composer_progress(self.store), {})

    def test_composers_failure_reason_is_read_for_its_own_request(self):
        """Composer marks the requesting run's own record failed, with the reason
        under ``error``; the card showed only "exit 1" (C2)."""
        reason = "Could not stage the DjangoLux release: the verifier timed out."
        self._status({"status": "failed", "kind": "inline", "run_token": "tok", "error": reason,
                      "request_token": "tok", "exit_code": 1})
        self.assertEqual(package_request.composer_failure("tok", self.store), reason)
        self.assertEqual(package_request.composer_failure("other", self.store), "")

    def test_a_failure_reason_needs_a_failed_record(self):
        self._status({"status": "applying", "kind": "inline", "run_token": "tok", "error": "old"})
        self.assertEqual(package_request.composer_failure("tok", self.store), "")

    def test_an_untagged_status_is_accepted(self):
        """Older Composer builds do not stamp a kind."""
        self._status({"status": "running"})
        self.assertEqual(package_request.composer_progress(self.store)["status"], "running")


class HandoffCollectsStaticTests(TestCase):
    """Nothing collected the new release's static files on a Composer stack.

    The inline path collects them as one of its own steps; `_process_apply`
    returns at the hand-off long before reaching it. So every Composer-executed
    deployment — the default since 1.8.0 — kept serving the previous release's
    CSS and JS against the new release's templates, with no error to explain it.
    """

    def setUp(self):
        self._tmp = TemporaryDirectory()
        root = Path(self._tmp.name)
        self.store = RuntimeStore(root / "runtime").ensure()
        # `_run_manage` shells out through the project's manage.py.
        self.base_dir = root / "project"
        self.base_dir.mkdir()
        (self.base_dir / "manage.py").write_text("# generated\n", encoding="utf-8")
        # These tests are about static files; HandoffVerificationTests checks
        # what a success ack claims.
        from unittest.mock import patch

        verify = patch("dlux.updater.service.UpdateService._verify_handoff", return_value="")
        verify.start()
        self.addCleanup(verify.stop)
        self.commands = []
        self.addCleanup(self._tmp.cleanup)

    def _models(self):
        from django.apps import apps

        return apps.get_model("dlux", "DluxUpdateRun"), apps.get_model("dlux", "DluxUpdateState")

    def _target_version(self):
        """A release newer than the baked one.

        `reconcile()` resets any volume release below the baked floor, so a
        version pinned here would stop being staged the moment the package is
        bumped past it.
        """
        from dlux.updater import get_baked_version

        from .version_helpers import newer_version

        return newer_version(get_baked_version())

    def _runner(self, returncode=0, stderr=""):
        class _Completed:
            def __init__(self):
                self.returncode = returncode
                self.stdout = "42 static files copied."
                self.stderr = stderr

        def run(command, **kwargs):
            self.commands.append((list(command), kwargs.get("env") or {}))
            return _Completed()

        return run

    def _service(self, returncode=0, stderr=""):
        from dlux.updater.service import UpdateService

        return UpdateService(store=self.store, command_runner=self._runner(returncode, stderr))

    def _applying_run(self):
        Run, State = self._models()
        run = Run.objects.create(
            action=Run.ACTION_APPLY,
            status=Run.STATUS_APPLYING,
            is_active=True,
            target_version=self._target_version(),
            started_at=timezone.now(),
        )
        state = State.load()
        state.active_run_token = run.token
        state.save(update_fields=["active_run_token"])
        return run

    def _ack(self, token, exit_code=0):
        package_request.ack_path(self.store).write_text(
            json.dumps({"token": token, "exit_code": exit_code}), encoding="utf-8"
        )

    def _collectstatic_calls(self):
        return [
            (command, env) for command, env in self.commands
            if "collectstatic" in command
        ]

    def test_an_applied_release_has_its_static_collected(self):
        run = self._applying_run()
        self._ack(run.token, 0)

        with override_settings(BASE_DIR=self.base_dir):
            finished = self._service().tick_package_update()

        calls = self._collectstatic_calls()
        self.assertEqual(len(calls), 1, "the release Composer applied was never collected")
        command, _env = calls[0]
        self.assertIn("--noinput", command)
        self.assertIn("--clear", command)
        finished.refresh_from_db()
        self.assertTrue(finished.report.get("static_collected"))

    def test_debug_log_records_stay_out_of_the_progress_log(self):
        """A project that calls `logging.basicConfig(level=DEBUG)`
        while DEBUG is on makes collectstatic print every debug record on stderr,
        and the update dialog showed them as progress."""
        run = self._applying_run()
        self._ack(run.token, 0)
        stderr = (
            "DEBUG:dlux:dlux: Scope auto-injection patches applied.\n"
            "DEBUG:dlux:dlux: Global translation patches applied.\n"
            "DEBUG 2026-10-30 08:15:40 patches 7 1 verbose-format record\n"
            "WARNING:dlux:a warning is still worth showing"
        )

        with override_settings(BASE_DIR=self.base_dir):
            finished = self._service(stderr=stderr).tick_package_update()

        finished.refresh_from_db()
        self.assertIn("42 static files copied.", finished.progress_log)
        self.assertIn("a warning is still worth showing", finished.progress_log)
        self.assertNotIn("DEBUG", finished.progress_log)

    def test_the_collected_release_is_the_one_on_the_volume(self):
        """Collecting from the baked image would write a *different* version's
        CSS and JS into the shared volume than the templates being served."""
        run = self._applying_run()
        self._ack(run.token, 0)
        version = self._target_version()
        release = Path(self.store.release_path(version))
        release.mkdir(parents=True, exist_ok=True)
        self.store.write_active(version, source="volume", generation=self.store.read_generation() + 1)

        with override_settings(BASE_DIR=self.base_dir):
            self._service().tick_package_update()

        _command, env = self._collectstatic_calls()[0]
        self.assertIn(str(release), env.get("PYTHONPATH", ""))

    def test_a_rollback_collects_the_release_it_returned_to(self):
        Run, _State = self._models()
        run = self._applying_run()
        run.action = Run.ACTION_ROLLBACK
        run.save(update_fields=["action"])
        self._ack(run.token, 0)

        with override_settings(BASE_DIR=self.base_dir):
            self._service().tick_package_update()

        self.assertEqual(len(self._collectstatic_calls()), 1)

    def test_a_failed_apply_still_collects_what_composer_left_active(self):
        """Composer rolls a bad release back itself; the volume then holds the
        previous release's code and the new release's static."""
        run = self._applying_run()
        self._ack(run.token, 1)

        with override_settings(BASE_DIR=self.base_dir):
            self._service().tick_package_update()

        self.assertEqual(len(self._collectstatic_calls()), 1)

    def test_a_failed_apply_reports_composers_reason(self):
        from dlux.updater.image_update import read_deploy_status, write_deploy_status

        Run, _State = self._models()
        run = self._applying_run()
        reason = "Could not stage the DjangoLux release: The wheel's PyPI Trusted Publisher attestation is invalid."
        write_deploy_status(self.store, "failed", kind="inline", run_token=run.token,
                            error=reason, request_token=run.token, exit_code=1)
        self._ack(run.token, 1)

        with override_settings(BASE_DIR=self.base_dir):
            finished = self._service().tick_package_update()

        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_FAILED)
        self.assertIn(reason, finished.error)
        self.assertNotIn("exit 1", finished.error)
        self.assertIn(reason, read_deploy_status(self.store).get("error", ""))

    def test_a_failed_collect_is_named_and_never_hidden(self):
        run = self._applying_run()
        self._ack(run.token, 0)

        Run, _State = self._models()
        with override_settings(BASE_DIR=self.base_dir):
            with self.assertLogs("dlux", level="WARNING") as captured:
                finished = self._service(returncode=1).tick_package_update()
        self.assertIn("collect static files", "\n".join(captured.output))

        finished.refresh_from_db()
        # The release really is active — Composer swapped and health-checked it —
        # so the run completes, but the mismatch is recorded rather than swallowed.
        self.assertEqual(finished.status, Run.STATUS_COMPLETED)
        self.assertFalse(finished.report.get("static_collected"))
        self.assertIn("collectstatic", finished.progress_log)

    def test_an_unreadable_runtime_volume_cannot_wedge_the_run(self):
        """An exception out of the tick would leave the run active for ever, and
        `queue_run()` refuses to queue while one is active — so a deployment that
        cannot collect its static files could never take the update fixing that."""
        from unittest.mock import patch

        Run, State = self._models()
        run = self._applying_run()
        self._ack(run.token, 0)

        with override_settings(BASE_DIR=self.base_dir):
            with patch.object(
                type(self.store), "read_active", side_effect=OSError("read-only volume")
            ):
                with self.assertLogs("dlux", level="WARNING"):
                    finished = self._service().tick_package_update()

        finished.refresh_from_db()
        self.assertEqual(finished.status, Run.STATUS_COMPLETED)
        self.assertFalse(finished.is_active)
        self.assertFalse(finished.report.get("static_collected"))
        self.assertEqual(
            State.load().active_run_token, "", "a later update must still be queueable"
        )

    def test_nothing_is_collected_without_an_acknowledgement(self):
        self._applying_run()

        with override_settings(BASE_DIR=self.base_dir):
            self.assertIsNone(self._service().tick_package_update())

        self.assertEqual(self._collectstatic_calls(), [])


class InterruptedPreparationTests(TestCase):
    """The worker died while an update was still being prepared."""

    def setUp(self):
        from dlux.updater.service import UpdateService

        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = RuntimeStore(Path(self._tmp.name) / "runtime").ensure()
        self.service = UpdateService(store=self.store)

    def package_run(self, status):
        from dlux.models import DluxUpdateRun, DluxUpdateState

        run = DluxUpdateRun.objects.create(action="apply", status=status, target_version="1.99.0")
        DluxUpdateState.load()
        DluxUpdateState.objects.update(active_run_token=run.token)
        return run

    def test_a_run_lost_during_its_backup_ends_and_frees_the_card(self):
        from dlux.models import DluxUpdateState
        from dlux.updater.service import INTERRUPTED_BACKUP

        for status in ("backing_up", "downloading"):
            run = self.package_run(status)
            self.service.recover_lost_operation()
            run.refresh_from_db()
            self.assertEqual((run.status, run.is_active, run.error), ("failed", False, INTERRUPTED_BACKUP))
            self.assertEqual(DluxUpdateState.load().active_run_token, "")

    def test_a_queued_or_handed_off_run_is_left_alone(self):
        for status in ("queued", "applying"):
            run = self.package_run(status)
            self.service.recover_lost_operation()
            run.refresh_from_db()
            self.assertEqual((run.status, run.is_active), (status, True))

    def test_a_run_composer_already_has_goes_on(self):
        run = self.package_run("backing_up")
        package_request.write_request(self.store, mode="apply", target_version="1.99.0", token=run.token)
        self.service.recover_lost_operation()
        run.refresh_from_db()
        self.assertEqual((run.status, run.is_active), ("applying", True))

    def test_an_image_update_lost_during_its_backup_ends(self):
        from dlux.models import DluxImageUpdate
        from dlux.updater.image_update import write_composer_trigger

        row = DluxImageUpdate.objects.create(status="backing_up", target_version="2.0.0")
        self.service.recover_lost_operation()
        row.refresh_from_db()
        self.assertEqual((row.status, row.is_active), ("failed", False))
        row = DluxImageUpdate.objects.create(status="backing_up", target_version="2.0.0")
        write_composer_trigger(self.store, row)
        self.service.recover_lost_operation()
        row.refresh_from_db()
        self.assertEqual((row.status, row.is_active), ("awaiting_recreate", True))

    def killed_in_its_backup(self, build, row):
        """``build`` starts the backup of ``row`` and dies in it, as a killed worker does."""
        from unittest import mock

        from django.apps import apps

        with mock.patch("dlux.backup.create.write_system_backup", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            build(row)
        row.refresh_from_db()
        backup = apps.get_model("dlux", "SystemBackup").objects.get(trigger="update")
        self.assertEqual((backup.status, row.backup_token), ("running", backup.token))
        return backup

    @expect_logs(("dlux", "WARNING"))
    def test_the_unfinished_backup_ends_with_its_update_and_is_not_tried_again(self):
        from unittest import mock

        from dlux.models import DluxImageUpdate

        for build, start in (
            (self.service._create_backup, lambda: self.package_run("backing_up")),
            (self.service._begin_image_update, lambda: DluxImageUpdate.objects.create(target_version="2.0.0")),
        ):
            with self.subTest(build.__name__):
                backup = self.killed_in_its_backup(build, start())
                with mock.patch("dlux.backup.retry.system_backup_worker_available", return_value=True):
                    self.service.recover_lost_operation()
                backup.refresh_from_db()
                self.assertEqual((backup.status, backup.next_attempt_at), ("failed", None))
                self.assertIn("task worker stopped", backup.error)
                backup.delete()

    @expect_logs(("dlux", "WARNING"))
    def test_a_backup_that_a_living_process_still_builds_is_never_ended(self):
        import subprocess
        import sys

        run = self.package_run("backing_up")
        backup = self.killed_in_its_backup(self.service._create_backup, run)
        builder = subprocess.Popen(
            [sys.executable, "-c",
             "import fcntl, sys, time\n"
             "held = open(sys.argv[1], 'r+')\n"
             "fcntl.flock(held, fcntl.LOCK_SH)\n"
             "print('held', flush=True)\n"
             "time.sleep(60)\n", str(self.store.backup_lock_file)],
            stdout=subprocess.PIPE,
        )
        self.addCleanup(builder.stdout.close)
        self.addCleanup(builder.wait)
        self.addCleanup(builder.kill)
        self.assertEqual(builder.stdout.readline().strip(), b"held")
        self.service.recover_lost_operation()
        run.refresh_from_db()
        backup.refresh_from_db()
        self.assertEqual((run.status, backup.status), ("failed", "running"))

        builder.kill()
        builder.wait()
        self.service._fail_orphaned_backup(run)
        backup.refresh_from_db()
        self.assertEqual(backup.status, "failed")

    def test_a_finished_backup_or_a_retry_at_work_stays_as_it_is(self):
        from django.apps import apps

        for status, attempts in (("completed", 1), ("running", 2)):
            run = self.package_run("backing_up")
            backup = apps.get_model("dlux", "SystemBackup").objects.create(
                status=status, trigger="update", attempt_count=attempts)
            type(run).objects.filter(pk=run.pk).update(backup_token=backup.token)
            self.service.recover_lost_operation()
            backup.refresh_from_db()
            self.assertEqual(backup.status, status)

    def test_every_tick_looks_for_one(self):
        from unittest import mock

        from dlux import jobs

        with mock.patch("dlux.updater.service.runtime_store", return_value=self.store):
            run = self.package_run("backing_up")
            jobs.dlux_state_tick.func()
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
