"""Restoring a backup made with another server's key: told apart, opened, or left behind on purpose."""

import io
import json
import tempfile
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from dlux import sealing
from dlux.backup import run_system_backup, run_system_restore
from dlux.backup.crypto import DLB_MAGIC, read_dlb_metadata
from dlux.models import SystemBackup, SystemRestore, SystemSettings
from dlux.models.updater import DluxUpdateState
from dlux.tests.test_deployment_key import environment
from dlux.utils import decrypt_email_secret, encrypt_email_secret, get_profile_totp_secret, set_profile_totp_state

THERE = {"secret": "their-secret-key-" + "t" * 40, "key": "their-deployment-key-" + "t" * 40}
HERE = {"secret": "our-secret-key-" + "o" * 40, "key": "our-deployment-key-" + "o" * 40}


class server:
    """Run the block as a deployment with these keys; ``locked``: its secrets use ``DLUX_KEY``."""

    def __init__(self, keys, *, locked=False):
        self.patches = [environment(DLUX_KEY=keys["key"]), override_settings(SECRET_KEY=keys["secret"])]
        self.recorded = sealing.fingerprint(keys["key"]) if locked else ""

    def __enter__(self):
        for patch in self.patches:
            patch.__enter__()
        DluxUpdateState.load()
        self.before = sealing.recorded_key()
        DluxUpdateState.objects.update(sealing_key=self.recorded)

    def __exit__(self, *exc):
        DluxUpdateState.objects.update(sealing_key=self.before)
        for patch in reversed(self.patches):
            patch.__exit__(*exc)


class RestoreCase(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        patch = override_settings(MEDIA_ROOT=media.name)
        patch.enable()
        self.addCleanup(patch.disable)
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        self.user = get_user_model().objects.create_user("ali", password="pw-123456-x")
        self.boss = get_user_model().objects.create_superuser("boss", password="bosspass123")

    def make(self, encryption="server_key", *, locked=False, passphrase=None, **fields):
        """A backup made there, with one secret of each kind; its storage path."""
        with server(THERE, locked=locked):
            row = SystemSettings.objects.get(pk=1)
            row.email_config = {**(row.email_config or {}), "encrypted_password": encrypt_email_secret("mail-pw")}
            row.save()
            set_profile_totp_state(self.user.profile, raw_secret="TOTPSECRET", enabled=True)
            backup = SystemBackup.objects.create(
                requested_by_username="boss", encryption=encryption, passphrase_required=bool(passphrase), **fields)
            run_system_backup(backup.pk, passphrase=passphrase)
            backup.refresh_from_db()
            self.assertEqual(backup.status, "completed", backup.error)
        self.backup = backup
        return backup.file_path

    def without_header_keys(self, path):
        """The same file as a release before 1.19 wrote it: no ``keys`` in the header."""
        with default_storage.open(path, "rb") as stream:
            metadata = read_dlb_metadata(stream)
            rest = stream.read()
        metadata.pop("keys")
        header = json.dumps(metadata).encode()
        return default_storage.save("dlux_backups/older.dlb", ContentFile(
            DLB_MAGIC + len(header).to_bytes(4, "big") + header + rest))

    def restore(self, path, *, locked=False, **options):
        with server(HERE, locked=locked):
            row = SystemRestore.objects.create(requested_by_username="boss", backup_file_path=path)
            run_system_restore(row.pk, **options)
            row.refresh_from_db()
        return row

    def secrets(self, locked=False):
        with server(HERE, locked=locked):
            profile = type(self.user.profile).objects.get(user__username="ali")
            mail = SystemSettings.objects.get(pk=1).email_config["encrypted_password"]
            return decrypt_email_secret(mail), get_profile_totp_secret(profile), profile.is_totp_2fa_enabled

    def mark(self):
        """Something a restore would wipe, to see that a refused one changed nothing."""
        get_user_model().objects.create_user("made-after-the-backup")

    def marked(self):
        return get_user_model().objects.filter(username="made-after-the-backup").exists()


class OtherKeyTests(RestoreCase):
    def test_the_typed_key_opens_the_backup_and_its_secrets_move_to_ours(self):
        for encryption, there_locked, here_locked, passphrase in (
            ("server_key", False, False, None), ("server_key", True, True, None), ("server_key", True, False, None),
            ("passphrase", False, True, "vault-pass"), ("none", True, True, None),
        ):
            with self.subTest(encryption=encryption, there=there_locked, here=here_locked):
                path = self.make(encryption, locked=there_locked, passphrase=passphrase)
                typed = THERE["key"] if there_locked else THERE["secret"]
                row = self.restore(path, locked=here_locked, passphrase=passphrase, old_key=f" {typed} ")
                self.assertEqual(row.status, "completed", row.error)
                self.assertEqual(self.secrets(here_locked), ("mail-pw", "TOTPSECRET", True))
                self.assertEqual(row.report["secrets"]["cleared"], {})
                with server(HERE, locked=here_locked):
                    mail = SystemSettings.objects.get(pk=1).email_config["encrypted_password"]
                    self.assertEqual(sealing.opens_with_deployment_key(sealing.EMAIL, mail), here_locked)
                self.assertNotIn(typed, json.dumps(row.report) + row.error + row.progress_message)

    def test_without_the_key_it_is_refused_by_name_and_nothing_changes(self):
        for encryption, locked, text in (
            ("server_key", False, "another DJANGO_SECRET_KEY"), ("server_key", True, "another DLUX_KEY"),
            ("none", True, "locked with another DLUX_KEY"),
        ):
            with self.subTest(encryption=encryption, locked=locked):
                path = self.make(encryption, locked=locked)
                self.mark()
                row = self.restore(path)
                self.assertEqual(row.status, "failed")
                self.assertIn(text, row.error)
                self.assertNotIn("damaged", row.error)
                self.assertTrue(self.marked())
                get_user_model().objects.filter(username="made-after-the-backup").delete()

    def test_a_wrong_key_is_called_that(self):
        path = self.make(locked=True)
        row = self.restore(path, old_key="not-the-key-" + "n" * 40)
        self.assertIn("is not the DLUX_KEY of the server", row.error)

    def test_a_damaged_file_is_called_that_with_either_key(self):
        path = self.make()
        with default_storage.open(path, "rb") as stream:
            data = bytearray(stream.read())
        data[-40] ^= 1
        damaged = default_storage.save("dlux_backups/damaged.dlb", ContentFile(bytes(data)))
        row = self.restore(damaged, old_key=THERE["secret"])
        self.assertIn("damaged", row.error)
        with server(THERE):
            row = SystemRestore.objects.create(requested_by_username="boss", backup_file_path=damaged)
            run_system_restore(row.pk)
            row.refresh_from_db()
        self.assertIn("damaged", row.error)

    def test_a_lost_key_costs_its_secrets_only_when_that_was_chosen(self):
        path = self.make("none", locked=True)
        row = self.restore(path, clear_secrets=True)
        self.assertEqual(row.status, "completed", row.error)
        self.assertEqual(self.secrets(), ("", "", False))
        self.assertEqual(row.report["secrets"]["cleared"], {"mail password": 1, "dlux.Profile.totp_secret": 1})
        with server(HERE):
            client = Client()
            client.login(username="boss", password="bosspass123")
            page = client.get(reverse("system_backup_page"))
        self.assertContains(page, "the mail password")
        self.assertContains(page, "app two-factor of 1 user(s)")

    def test_the_other_servers_mail_test_never_counts_here(self):
        from dlux.utils import email_features_unlocked
        from dlux.views.options import _record_email_verification

        with server(THERE, locked=True):
            row = SystemSettings.objects.get(pk=1)
            row.email_config = {**(row.email_config or {}), "enabled": True, "transport": "direct",
                                "secret_storage": "encrypted_db", "host": "smtp.there.example", "port": 587,
                                "encryption": "tls", "username": "", "from_email": "noreply@there.example"}
            row.save()
            _record_email_verification(True)
            self.assertTrue(email_features_unlocked())
            backup = SystemBackup.objects.create(requested_by_username="boss", encryption="none")
            run_system_backup(backup.pk)
            backup.refresh_from_db()
        for options in ({"clear_secrets": True}, {"old_key": THERE["key"]}):
            with self.subTest(options=list(options)):
                row = self.restore(backup.file_path, **options)
                self.assertEqual(row.status, "completed", row.error)
                config = SystemSettings.objects.get(pk=1).email_config
                self.assertEqual((config["host"], config["verified"]), ("smtp.there.example", False))

    def test_a_server_key_backup_cannot_be_opened_by_that_choice(self):
        row = self.restore(self.make(), clear_secrets=True)
        self.assertIn("another DJANGO_SECRET_KEY", row.error)


class OlderBackupTests(RestoreCase):
    """Backups from before 1.19 name no keys, so the restore finds out inside its own transaction."""

    def test_the_typed_secret_key_opens_one(self):
        row = self.restore(self.without_header_keys(self.make()), old_key=THERE["secret"])
        self.assertEqual(row.status, "completed", row.error)
        self.assertEqual(self.secrets(), ("mail-pw", "TOTPSECRET", True))

    def test_unreadable_secrets_stop_it_and_the_data_is_rolled_back(self):
        path = self.without_header_keys(self.make("none"))
        self.mark()
        row = self.restore(path)
        self.assertEqual(row.status, "failed")
        self.assertIn("Nothing was restored", row.error)
        self.assertIn("the mail password", row.error)
        self.assertTrue(self.marked())
        row = self.restore(path, clear_secrets=True)
        self.assertEqual(row.status, "completed", row.error)
        self.assertFalse(self.marked())


class SameServerTests(RestoreCase):
    def test_a_restore_after_the_relock_moves_the_old_secrets_along(self):
        path = self.make(locked=False)
        with server(THERE, locked=True):
            row = SystemRestore.objects.create(requested_by_username="boss", backup_file_path=path)
            run_system_restore(row.pk)
            row.refresh_from_db()
            self.assertEqual(row.status, "completed", row.error)
            mail = SystemSettings.objects.get(pk=1).email_config["encrypted_password"]
            self.assertTrue(sealing.opens_with_deployment_key(sealing.EMAIL, mail))

    def test_a_chain_does_not_cross_the_relock(self):
        from dlux.backup import open_chain_head

        self.make(locked=False)
        with server(THERE, locked=False):
            self.assertEqual(open_chain_head()[1], "")
        with server(THERE, locked=True):
            self.assertEqual(open_chain_head(), (None, "key_changed"))

    def test_a_portable_restore_leaves_this_systems_secrets_alone(self):
        path = self.make("none", system_data_included=False)
        with server(HERE):
            row = SystemSettings.objects.get(pk=1)
            row.email_config = {**row.email_config, "encrypted_password": encrypt_email_secret("ours")}
            row.save()
        result = self.restore(path)
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual(self.secrets()[0], "ours")


class PageTests(RestoreCase):
    def post(self, path, **fields):
        with server(HERE), mock.patch("dlux.views.backup.dispatch_system_restore", return_value=True) as queued:
            client = Client()
            client.login(username="boss", password="bosspass123")
            client.post(reverse("system_restore_start"), {
                "backup_token": self.backup.token, "current_password": "bosspass123", "confirm_replace": "yes", **fields})
            page = client.get(reverse("system_backup_page"))
        return queued, page.content.decode()

    def test_the_page_asks_before_a_restore_is_queued(self):
        path = self.make(locked=True)
        queued, page = self.post(path)
        queued.assert_not_called()
        self.assertFalse(SystemRestore.objects.exists())
        self.assertIn("This backup was made with another DLUX_KEY", page)
        queued, page = self.post(path, other_server_key="wrong-" + "w" * 40)
        queued.assert_not_called()
        self.assertNotIn("wrong-", page)
        queued, page = self.post(path, other_server_key=THERE["key"])
        self.assertEqual(queued.call_args.kwargs["old_key"], THERE["key"])
        self.assertNotIn(THERE["key"], page)

    def test_the_key_waits_for_the_worker_locked(self):
        from dlux.backup.dispatch import dispatch_system_restore
        from dlux.models import DluxTaskRun
        from dlux.taskrunner.queue import unseal_arguments

        row = SystemRestore.objects.create(requested_by_username="boss", backup_file_path="x.dlb")
        with mock.patch("dlux.backup.dispatch.system_backup_worker_available", return_value=True):
            self.assertTrue(dispatch_system_restore(row, old_key=THERE["key"], clear_secrets=True))
        run = DluxTaskRun.objects.latest("pk")
        self.assertNotIn(THERE["key"], json.dumps([run.args, run.kwargs]) + run.sealed_arguments)
        self.assertEqual(unseal_arguments(run.sealed_arguments)[1], {"old_key": THERE["key"], "clear_secrets": True})


class CommandTests(RestoreCase):
    def test_adopt_takes_over_a_database_moved_by_hand(self):
        self.make(locked=True)
        out = io.StringIO()
        with server(HERE):
            with self.assertRaises(CommandError):
                call_command("dlux_key", "adopt", stdout=out)
            with mock.patch("sys.stdin", io.StringIO(THERE["key"] + "\n")):
                call_command("dlux_key", "adopt", "--old-key", stdout=out)
        self.assertEqual(self.secrets(), ("mail-pw", "TOTPSECRET", True))
        self.assertNotIn(THERE["key"], out.getvalue())
