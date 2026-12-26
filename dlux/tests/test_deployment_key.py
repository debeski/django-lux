"""DLUX_KEY: what locks stored secrets, moving them, and a rollback that could not open them."""

import io
import json
import os
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, TestCase, override_settings

from dlux import doctor, sealing
from dlux.models import SystemSettings
from dlux.models.updater import DluxUpdateRun, DluxUpdateState
from dlux.updater.runtime import RuntimeStore
from dlux.updater.service import reconcile_secrets_key

KEY = "deployment-key-" + "k" * 40
OTHER = "another-deployment-key-" + "o" * 40
CLEAN = {name: "" for name in (sealing.ENV_KEY, *sealing.REMOVED_KEY_NAMES)}


def environment(**values):
    return mock.patch.dict(os.environ, {**CLEAN, **values})


def earlier(purpose, text, secret_key=None):
    """What a release before DLUX_KEY stored."""
    return sealing._earlier_locks(purpose, secret_key)[0].encrypt(text.encode()).decode()


class KeyCase(TestCase):
    def setUp(self):
        patched = environment(DLUX_KEY=KEY)
        patched.start()
        self.addCleanup(patched.stop)
        command = "dlux.management.commands.dlux_key."
        for around in (mock.patch(command + "get_baked_version", return_value="1.19.0"),
                       mock.patch(command + "worker_alive", return_value=True),
                       mock.patch(command + "PUBLISH_WAIT", 0)):
            around.start()
            self.addCleanup(around.stop)

    def run_command(self, *args, **options):
        out = io.StringIO()
        call_command("dlux_key", *args, stdout=out, no_color=True, **options)
        return out.getvalue()


class LockTests(KeyCase):
    def test_new_secrets_keep_the_earlier_key_until_the_relock(self):
        for purpose in sealing.PURPOSES:
            with self.subTest(purpose=purpose):
                DluxUpdateState.objects.all().update(sealing_key="")
                token = sealing.seal(purpose, "value")
                self.assertFalse(sealing.opens_with_deployment_key(purpose, token))
                with environment():
                    self.assertEqual(sealing.unseal(purpose, token), "value")
                self.run_command("relock")
                token = sealing.seal(purpose, "value")
                self.assertTrue(sealing.opens_with_deployment_key(purpose, token))
                self.assertEqual(sealing.unseal(purpose, token), "value")
                with environment(), self.assertRaises(sealing.Unreadable):
                    sealing.unseal(purpose, token)

    def test_a_changed_secret_key_loses_nothing_after_the_relock(self):
        self.run_command("relock")
        token = sealing.seal(sealing.EMAIL, "value")
        with override_settings(SECRET_KEY="rotated-" + "r" * 50):
            self.assertEqual(sealing.unseal(sealing.EMAIL, token), "value")

    def test_one_purposes_lock_does_not_open_anothers(self):
        self.run_command("relock")
        token = sealing.seal(sealing.EMAIL, "value")
        with self.assertRaises(sealing.Unreadable):
            sealing.unseal(sealing.TOTP, token)

    def test_the_removed_names_neither_lock_nor_open(self):
        with environment(DLUX_SECRET_KEY="shared", DLUX_TOTP_SECRET_KEY="totp-own"):
            self.assertEqual(sealing.unseal(sealing.TOTP, earlier(sealing.TOTP, "a", settings.SECRET_KEY)), "a")
            with self.assertRaises(sealing.Unreadable):
                sealing.unseal(sealing.TOTP, earlier(sealing.TOTP, "a", "totp-own"))

    def test_a_typed_key_opens_another_deployments_secrets(self):
        token = earlier(sealing.WEATHER, "value", secret_key="their-secret-key")
        with self.assertRaises(sealing.Unreadable):
            sealing.unseal(sealing.WEATHER, token)
        self.assertEqual(sealing.unseal(sealing.WEATHER, token, old_keys=("their-secret-key",)), "value")
        newer = sealing._new_lock(sealing.WEATHER, OTHER).encrypt(b"value").decode()
        self.assertEqual(sealing.unseal(sealing.WEATHER, newer, old_keys=(OTHER,)), "value")


class MoveTests(KeyCase):
    def setUp(self):
        super().setUp()
        from dlux.auth.social import encrypt_secret
        from dlux.taskrunner.queue import insert_run
        from dlux.utils import encrypt_email_secret, set_profile_totp_state
        from dlux.weather import encrypt_api_key

        row = SystemSettings.load()
        row.email_config = {**(row.email_config or {}), "transport": "relay", "secret_storage": "encrypted_db",
                            "encrypted_password": encrypt_email_secret("mail-pw")}
        row.extra_config = {
            **(row.extra_config or {}),
            "weather": {"encrypted_api_key": encrypt_api_key("weather-key")},
            "signin": {"google": {"encrypted_client_secret": encrypt_secret("g-secret")},
                       "apple": {"encrypted_private_key": encrypt_secret("a-key")}},
            "app": {"project": {"kept": 1}},
        }
        row.save()
        self.user = get_user_model().objects.create_user("ali", password="x")
        set_profile_totp_state(self.user.profile, raw_secret="TOTPSECRET", enabled=True)
        self.task = insert_run("dlux.tasks.send_mail", ("secret-arg",), sensitive=True)

    def values(self):
        from dlux.auth.social import decrypt_secret
        from dlux.taskrunner.queue import unseal_arguments
        from dlux.utils import decrypt_email_secret, get_profile_totp_secret
        from dlux.weather import decrypt_api_key

        row = SystemSettings.objects.get(pk=1)
        self.user.profile.refresh_from_db()
        self.task.refresh_from_db()
        signin = row.extra_config["signin"]
        return [
            decrypt_email_secret(row.email_config["encrypted_password"]),
            decrypt_api_key(row.extra_config["weather"]["encrypted_api_key"]),
            decrypt_secret(signin["google"]["encrypted_client_secret"]),
            decrypt_secret(signin["apple"]["encrypted_private_key"]),
            get_profile_totp_secret(self.user.profile),
            unseal_arguments(self.task.sealed_arguments)[0],
        ]

    EXPECTED = ["mail-pw", "weather-key", "g-secret", "a-key", "TOTPSECRET", ["secret-arg"]]

    def test_relock_moves_everything_and_revert_brings_it_back(self):
        found = sealing.inventory()
        self.assertEqual((len(found["earlier"]), found["deployment_key"], found["unreadable"]), (6, [], []))
        self.assertIn("6 stored secrets now locked with DLUX_KEY", self.run_command("relock"))
        self.assertEqual(self.values(), self.EXPECTED)
        self.assertEqual(len(sealing.inventory()["deployment_key"]), 6)
        with override_settings(SECRET_KEY="rotated-" + "r" * 50):
            self.assertEqual(self.values(), self.EXPECTED)
        self.assertEqual(SystemSettings.objects.get(pk=1).extra_config["app"], {"project": {"kept": 1}})

        self.run_command("revert")
        self.assertEqual(sealing.recorded_key(), "")
        with environment():
            self.assertEqual(self.values(), self.EXPECTED)

    def test_the_cached_settings_follow(self):
        def cached():
            return SystemSettings.load().email_config["encrypted_password"]

        self.assertFalse(sealing.opens_with_deployment_key(sealing.EMAIL, cached()))
        self.run_command("relock")
        self.assertTrue(sealing.opens_with_deployment_key(sealing.EMAIL, cached()))
        self.run_command("revert")
        self.assertFalse(sealing.opens_with_deployment_key(sealing.EMAIL, cached()))

    def test_running_it_twice_changes_nothing_that_matters(self):
        self.run_command("relock")
        self.run_command("relock")
        self.assertEqual(self.values(), self.EXPECTED)

    def test_an_unreadable_secret_is_named_left_alone_and_rescued_by_the_old_key(self):
        with override_settings(SECRET_KEY="rotated-" + "r" * 50):
            lost = SystemSettings.objects.get(pk=1).email_config["encrypted_password"]
            output = self.run_command("relock")
            self.assertIn("No key opens:", output)
            self.assertIn("mail password", output)
            self.assertEqual(SystemSettings.objects.get(pk=1).email_config["encrypted_password"], lost)
            from django.conf import settings

            old = settings._wrapped.default_settings.SECRET_KEY
            with mock.patch("sys.stdin", io.StringIO(old + "\n")):
                output = self.run_command("relock", "--old-key")
            self.assertNotIn("No key opens", output)
            self.assertNotIn(old, output)
            self.assertEqual(self.values(), self.EXPECTED)

    def test_nothing_moves_while_the_key_that_locks_them_is_missing(self):
        self.run_command("relock")
        for action, env in (("revert", {}), ("revert", {"DLUX_KEY": OTHER}), ("relock", {"DLUX_KEY": OTHER})):
            with self.subTest(action=action, env=env), environment(**env):
                with self.assertRaisesRegex(CommandError, "No key here opens: .*mail password.*Nothing was changed"):
                    self.run_command(action)
                self.assertTrue(sealing.rollback_blocked("1.18.10"))
            self.assertEqual(sealing.recorded_key(), sealing.fingerprint(KEY))
            self.assertEqual(self.values(), self.EXPECTED)
        with environment(DLUX_KEY=OTHER):
            with mock.patch("sys.stdin", io.StringIO(KEY + "\n")):
                self.run_command("relock", "--old-key")
            self.assertEqual(self.values(), self.EXPECTED)

    def test_the_secrets_can_be_left_behind_on_purpose(self):
        self.run_command("relock")
        with environment():
            self.assertIn("No key opens", self.run_command("revert", "--leave-unreadable"))
        self.assertEqual(sealing.recorded_key(), "")

    def test_the_doctor_counts_secrets_no_key_opens(self):
        self.run_command("relock")
        with environment(DLUX_KEY=OTHER):
            self.run_command("relock", "--leave-unreadable")
            finding = doctor._check_dlux_key(mock.Mock(db_available=True))
        self.assertEqual(finding.status, doctor.ERROR)
        self.assertIn("6 stored secret(s)", finding.detail)

    def test_a_failure_half_way_changes_nothing(self):
        before = SystemSettings.objects.get(pk=1).email_config["encrypted_password"]
        with mock.patch("dlux.sealing._column_secrets", side_effect=RuntimeError("stop")), self.assertRaises(RuntimeError):
            self.run_command("relock")
        self.assertEqual(sealing.recorded_key(), "")
        self.assertEqual(SystemSettings.objects.get(pk=1).email_config["encrypted_password"], before)

    def test_a_registered_project_column_moves_too(self):
        # UserKnownDevice.device_label stands in for a project's own column.
        from dlux.models import UserKnownDevice

        device = UserKnownDevice.objects.create(
            user=self.user, device_hash="h", device_label=earlier(sealing.EMAIL, "box-pw"))
        with mock.patch.dict(sealing._SEALED_FIELDS, clear=True), \
                mock.patch.object(UserKnownDevice._meta.get_field("device_label"), "max_length", 500):
            sealing.register_sealed_field("dlux.UserKnownDevice", "device_label")
            self.assertIn("dlux.UserKnownDevice.device_label", sealing.inventory()["earlier"])
            self.run_command("relock")
            device.refresh_from_db()
            self.assertTrue(sealing.opens_with_deployment_key(sealing.EMAIL, device.device_label))
        with self.assertRaises(ValueError):
            sealing.register_sealed_field("a.B", "c", purpose="nonsense")

    def test_the_status_names_no_value(self):
        for output in (self.run_command(), self.run_command("relock"), self.run_command("status")):
            for secret in ("mail-pw", "TOTPSECRET", "g-secret", KEY):
                self.assertNotIn(secret, output)


class RefusalTests(KeyCase):
    def refused(self, text, baked="1.19.0", action="relock", **env):
        with environment(**env), mock.patch("dlux.management.commands.dlux_key.get_baked_version", return_value=baked):
            with self.assertRaisesRegex(CommandError, text):
                self.run_command(action)
        self.assertEqual(sealing.recorded_key(), "")

    def test_a_relock_needs_a_good_key_and_an_image_that_reads_it(self):
        from django.conf import settings

        self.refused("is not set")
        self.refused("at least 32", DLUX_KEY="short")
        with override_settings(SECRET_KEY=KEY):
            self.refused("same as DJANGO_SECRET_KEY", DLUX_KEY=KEY)
        self.refused("mail relay runs the image's DjangoLux", baked="1.18.10", DLUX_KEY=KEY)
        self.refused("not locked with DLUX_KEY", action="revert", DLUX_KEY=KEY)

    def test_the_first_beta_image_is_enough(self):
        with mock.patch("dlux.management.commands.dlux_key.get_baked_version", return_value="1.19.0b1"):
            self.run_command("relock")
        self.assertEqual(sealing.recorded_key(), sealing.fingerprint(KEY))
        self.assertNotIn(KEY, sealing.recorded_key())


class PublishTests(KeyCase):
    """Composer refuses a rollback by a file only the worker writes."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = RuntimeStore(folder.name).ensure()
        settings = override_settings(DLUX_UPDATE_RUNTIME_ROOT=folder.name)
        settings.enable()
        self.addCleanup(settings.disable)

    def with_worker(self, alive, publish=lambda _seconds: None):
        return (mock.patch("dlux.management.commands.dlux_key.worker_alive", return_value=alive),
                mock.patch("dlux.management.commands.dlux_key.time.sleep", side_effect=publish))

    def test_a_relock_needs_the_worker(self):
        alive, sleep = self.with_worker(False)
        with alive, sleep, self.assertRaisesRegex(CommandError, "worker is not running.*Nothing was changed"):
            self.run_command("relock")
        self.assertEqual(sealing.recorded_key(), "")

    def test_the_command_waits_until_composer_knows(self):
        from types import SimpleNamespace

        def publish(_seconds):
            reconcile_secrets_key(SimpleNamespace(store=self.store))

        alive, sleep = self.with_worker(True, publish)
        with alive, sleep as slept, mock.patch("dlux.management.commands.dlux_key.PUBLISH_WAIT", 30):
            self.assertNotIn("has not noted", self.run_command("relock"))
            self.assertEqual(slept.call_count, 1)
            self.assertIn("A rollback is allowed again.", self.run_command("revert"))

    def test_a_worker_that_does_not_answer_is_said(self):
        alive, sleep = self.with_worker(True)
        with alive, sleep:
            self.assertIn("has not noted this yet", self.run_command("relock"))
            self.assertIn("when the worker is running", self.run_command("revert"))


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class RollbackTests(KeyCase):
    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        from django.utils import timezone

        state = DluxUpdateState.load()
        state.worker_seen_at = timezone.now()
        state.active_version, state.previous_version = "1.19.0", "1.18.10"
        state.save()

    def queue(self):
        from dlux.updater.service import queue_run

        with override_settings(DLUX_UPDATE_RUNTIME_ROOT=self._tmp.name):
            return queue_run(DluxUpdateRun.ACTION_ROLLBACK, "root")

    def test_a_rollback_below_1_19_waits_for_the_revert(self):
        from dlux.updater import UpdaterError
        from dlux.updater.service import serialize_state

        self.run_command("relock")
        with self.assertRaisesRegex(UpdaterError, "dlux_key revert"):
            self.queue()
        self.assertTrue(serialize_state(DluxUpdateState.load())["rollback_needs_key_revert"])
        self.run_command("revert")
        self.assertFalse(serialize_state(DluxUpdateState.load())["rollback_needs_key_revert"])
        self.assertEqual(self.queue().target_version, "1.18.10")

    def test_a_rollback_within_1_19_is_free(self):
        DluxUpdateState.objects.update(active_version="1.19.1", previous_version="1.19.0")
        self.run_command("relock")
        self.assertEqual(self.queue().target_version, "1.19.0")

    def test_the_worker_tells_composer(self):

        service = mock.Mock(store=RuntimeStore(self._tmp.name).ensure())
        path = Path(self._tmp.name) / "state" / "secrets-key.json"
        reconcile_secrets_key(service)
        self.assertEqual(json.loads(path.read_text())["locked_with_dlux_key"], False)
        self.run_command("relock")
        reconcile_secrets_key(service)
        self.assertEqual(json.loads(path.read_text()), {
            "schema_version": 1, "locked_with_dlux_key": True,
            "fingerprint": sealing.fingerprint(KEY), "first_release": "1.19.0b1",
        })


class BackupTests(KeyCase):
    def container(self):
        from dlux.backup.crypto import write_dlb_container

        out = io.BytesIO()
        metadata = write_dlb_container(io.BytesIO(b"payload" * 100), out, {})
        return out, metadata["encryption"]["key_source"]

    def opened(self, out):
        from dlux.backup.crypto import decrypt_dlb_to_tempfile

        with decrypt_dlb_to_tempfile(out)[1] as payload:
            return payload.read()

    def test_a_server_key_backup_follows_the_relock(self):
        from dlux.backup.errors import BackupError

        before, source = self.container()
        self.assertEqual(source, "django-secret-key")
        self.run_command("relock")
        after, source = self.container()
        self.assertEqual(source, "dlux-key")
        self.assertEqual((self.opened(before), self.opened(after)), (b"payload" * 100,) * 2)
        with override_settings(SECRET_KEY="rotated-" + "r" * 50):
            self.assertEqual(self.opened(after), b"payload" * 100)
        with environment(), self.assertRaises(BackupError) as caught:
            self.opened(after)
        self.assertEqual(caught.exception.key, "sysrestore_error_dlux_key_missing")
        with environment(DLUX_KEY=OTHER), self.assertRaises(BackupError) as caught:
            self.opened(after)
        self.assertEqual(caught.exception.key, "sysrestore_error_wrong_key")


    def test_the_command_counts_the_backups_each_key_opens(self):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage

        from dlux.models import SystemBackup

        for _ in range(2):
            path = default_storage.save("backups/key-test.dlb", ContentFile(self.container()[0].getvalue()))
            self.addCleanup(default_storage.delete, path)
            SystemBackup.objects.create(status="completed", file_path=path)
            output = self.run_command("relock")
        self.assertIn("1 server-key backup(s) still open only with DJANGO_SECRET_KEY", output)
        self.assertIn("Server-key backups: 1 with DLUX_KEY, 1 with DJANGO_SECRET_KEY", self.run_command())
        self.assertIn("1 server-key backup(s) made since the re-lock", self.run_command("revert"))


class RemovedNameTests(KeyCase):
    """The first start without the old names locks what they opened with the current key."""
    OLD = {"DLUX_SECRET_KEY": "shared-old", "DLUX_TOTP_SECRET_KEY": "totp-old"}

    def setUp(self):
        super().setUp()
        from dlux.utils import set_profile_totp_state

        self.user = get_user_model().objects.create_user("ali", password="x")
        set_profile_totp_state(self.user.profile, raw_secret="TOTPSECRET", enabled=True)
        self.store(earlier(sealing.TOTP, "TOTPSECRET", "totp-old"), earlier(sealing.EMAIL, "mail-pw", "shared-old"))

    def store(self, totp, mail):
        type(self.user.profile).objects.filter(user=self.user).update(totp_secret=f"fernet${totp}")
        row = SystemSettings.load()
        row.email_config = {**(row.email_config or {}), "encrypted_password": mail}
        row.save()

    def stored(self):
        self.user.profile.refresh_from_db()
        return (self.user.profile.totp_secret.partition("$")[2],
                SystemSettings.objects.get(pk=1).email_config["encrypted_password"])

    def migrate(self, **env):
        out = io.StringIO()
        with environment(DLUX_KEY=KEY, **env):
            call_command("migrate", "dlux", verbosity=1, stdout=out)
        return out.getvalue()

    def opened(self):
        totp, mail = self.stored()
        return sealing.unseal(sealing.TOTP, totp), sealing.unseal(sealing.EMAIL, mail)

    def test_migrate_locks_them_with_the_current_key(self):
        with self.assertRaises(sealing.Unreadable):
            self.opened()
        said = self.migrate(**self.OLD)
        self.assertIn("Locked 2 stored secret(s)", said)
        self.assertNotIn("totp-old", said)
        # Without any of the names, and on the release before, which reads SECRET_KEY last.
        self.assertEqual(self.opened(), ("TOTPSECRET", "mail-pw"))
        totp, _mail = self.stored()
        self.assertEqual(sealing._earlier_locks(sealing.TOTP, settings.SECRET_KEY)[0].decrypt(totp.encode()), b"TOTPSECRET")

    def test_after_a_relock_they_go_to_the_deployment_key(self):
        sealing._set_recorded_key(sealing.fingerprint(KEY))
        self.migrate(**self.OLD)
        totp, mail = self.stored()
        self.assertTrue(sealing.opens_with_deployment_key(sealing.TOTP, totp))
        self.assertTrue(sealing.opens_with_deployment_key(sealing.EMAIL, mail))

    def test_a_name_in_the_settings_counts(self):
        with override_settings(DLUX_TOTP_SECRET_KEY="totp-old"):
            self.migrate(DLUX_SECRET_KEY="shared-old")
        self.assertEqual(self.opened(), ("TOTPSECRET", "mail-pw"))

    def test_nothing_is_written_when_nothing_needs_them(self):
        for lock in (lambda purpose, text: earlier(purpose, text, settings.SECRET_KEY),
                     lambda purpose, text: sealing._new_lock(purpose, KEY).encrypt(text.encode()).decode(),
                     lambda purpose, text: earlier(purpose, text, "lost")):
            self.store(lock(sealing.TOTP, "TOTPSECRET"), lock(sealing.EMAIL, "mail-pw"))
            before = self.stored()
            self.assertNotIn("Locked", self.migrate(**self.OLD))
            self.assertEqual(self.stored(), before)

    def test_what_nobody_opens_does_not_keep_the_rest(self):
        self.store(earlier(sealing.TOTP, "TOTPSECRET", "totp-old"), earlier(sealing.EMAIL, "b", "lost"))
        self.migrate(**self.OLD)
        totp, mail = self.stored()
        self.assertEqual(sealing.unseal(sealing.TOTP, totp), "TOTPSECRET")
        with self.assertRaises(sealing.Unreadable):
            sealing.unseal(sealing.EMAIL, mail)

    def test_nothing_is_read_while_no_old_name_is_set(self):
        with mock.patch("dlux.sealing.inventory", side_effect=AssertionError("read")):
            self.migrate()

    def test_typing_the_old_key_still_brings_them_back(self):
        with environment(DLUX_KEY=KEY):
            self.assertEqual(sealing.unseal(sealing.TOTP, earlier(sealing.TOTP, "a", "totp-old"), old_keys=("totp-old",)), "a")


class DoctorTests(KeyCase):
    def finding(self, **env):
        with environment(**env):
            return doctor._check_dlux_key(mock.Mock(db_available=True))

    def test_what_the_doctor_says(self):
        self.assertEqual(self.finding().status, doctor.WARNING)
        self.assertEqual(self.finding(DLUX_KEY="short").status, doctor.WARNING)
        finding = self.finding(DLUX_KEY=KEY)
        self.assertEqual(finding.status, doctor.OK)
        self.assertIn("dlux_key relock", finding.detail)
        self.run_command("relock")
        self.assertEqual(self.finding(DLUX_KEY=KEY).status, doctor.OK)
        self.assertEqual(self.finding(DLUX_KEY=KEY, DLUX_SECRET_KEY="x").status, doctor.WARNING)
        for env in ({}, {"DLUX_KEY": OTHER}):
            finding = self.finding(**env)
            self.assertEqual(finding.status, doctor.ERROR)
            self.assertIn("A new key does not open them", finding.remedy)


    def test_a_database_that_is_down_is_the_databases_finding(self):
        with mock.patch("dlux.sealing.recorded_key", side_effect=AssertionError("queried")):
            self.assertEqual(doctor._check_dlux_key(mock.Mock(db_available=False)).status, doctor.SKIPPED)


class SourceTests(SimpleTestCase):
    def test_nothing_else_locks_on_its_own(self):
        """A seventh place would be missed by the relock, so every lock lives in two files."""
        root = Path(sealing.__file__).resolve().parent
        found = {
            str(path.relative_to(root)) for path in root.rglob("*.py")
            if "tests" not in path.parts and "import Fernet" in path.read_text(encoding="utf-8")
        }
        self.assertEqual(found, {"sealing.py", "backup/crypto.py"})

    def test_a_log_line_never_keeps_the_key(self):
        from dlux.updater.service import _sanitize

        self.assertNotIn("abc123", _sanitize("DLUX_KEY=abc123 and more"))


class ScaffoldTests(SimpleTestCase):
    def test_a_new_project_gets_its_own_key_and_shows_it_once_at_a_terminal(self):
        from dlux.cli import show_deployment_key
        from dlux.scaffold.project import create_project

        with tempfile.TemporaryDirectory() as tmp:
            roots = [create_project(project_name=name, destination=str(Path(tmp) / name), interactive=False)
                     for name in ("one", "two")]
            keys = []
            for root in roots:
                secrets = dict(line.split("=", 1) for line in (root / ".secrets/.env").read_text().splitlines() if "=" in line and not line.startswith("#"))
                self.assertGreaterEqual(len(secrets["DLUX_KEY"]), 50)
                self.assertNotEqual(secrets["DLUX_KEY"], secrets["DJANGO_SECRET_KEY"])
                self.assertEqual((root / "compose.yml").read_text().count("DLUX_KEY: ${DLUX_KEY:-}"), 3)
                keys.append(secrets["DLUX_KEY"])
            self.assertNotEqual(*keys)
            piped, terminal = io.StringIO(), io.StringIO()
            show_deployment_key(roots[0], piped)
            terminal.isatty = lambda: True
            show_deployment_key(roots[0], terminal)
            self.assertEqual(piped.getvalue(), "")
            self.assertEqual(terminal.getvalue().count(keys[0]), 1)
