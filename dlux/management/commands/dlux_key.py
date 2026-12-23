"""Show which key locks the stored secrets, and move them to ``DLUX_KEY`` or back.

Nothing moves by itself: a release before 1.19 cannot open what ``DLUX_KEY``
locks, so the operator decides when a rollback to one is no longer needed. Keys
are read from the environment or typed, never taken from the command line, and
never printed.
"""

import json
import sys
import time
from collections import Counter
from getpass import getpass

from django.apps import apps
from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from dlux import sealing
from dlux.taskrunner import worker_alive
from dlux.updater import get_baked_version
from dlux.updater.runtime import RuntimeStore

#: Seconds to wait until the worker has told Composer which key locks the secrets.
PUBLISH_WAIT = 30


def _listed(labels):
    return ", ".join(f"{label} ({count})" if count > 1 else label for label, count in sorted(Counter(labels).items()))


def _published_key_file():
    """Where the worker names the locking key for Composer, or None without a runtime volume."""
    from dlux.updater.service import SECRETS_KEY_FILENAME

    folder = RuntimeStore(getattr(settings, "DLUX_UPDATE_RUNTIME_ROOT", "/opt/dlux-runtime")).state_dir
    return folder / SECRETS_KEY_FILENAME if folder.is_dir() else None


def _published(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("fingerprint")
    except (OSError, ValueError, AttributeError):
        return None


def backups_by_key():
    """``{key source: count}`` of the stored backups a server key locks."""
    from dlux.backup.crypto import read_dlb_metadata

    SystemBackup = apps.get_model("dlux", "SystemBackup")
    counts = Counter()
    for backup in SystemBackup.objects.filter(encryption=SystemBackup.ENCRYPTION_SERVER_KEY).exclude(file_path=""):
        try:
            with default_storage.open(backup.file_path, "rb") as stream:
                counts[(read_dlb_metadata(stream).get("encryption") or {}).get("key_source")] += 1
        except Exception:
            continue
    return counts


class Command(BaseCommand):
    help = "Show, or change, which key locks the secrets DjangoLux stores"

    def add_arguments(self, parser):
        parser.add_argument(
            "action", nargs="?", choices=("status", "relock", "revert", "adopt"), default="status",
            help="status (default): list them; relock: lock them with DLUX_KEY; revert: lock them with the earlier keys "
                 "again, before a rollback to a release older than 1.19; adopt: after moving a database here from "
                 "another server, lock its secrets with the key this server uses (with --old-key)",
        )
        parser.add_argument(
            "--old-key", action="store_true",
            help="Ask for a key this deployment had before (DLUX_KEY or SECRET_KEY), to open secrets it still locks",
        )
        parser.add_argument(
            "--leave-unreadable", action="store_true",
            help="Go on with relock or revert although some secrets open with no key here; they have to be entered again",
        )

    def _old_keys(self, asked):
        if not asked:
            return ()
        value = (getpass("The earlier key (not shown): ") if sys.stdin.isatty() else sys.stdin.readline()).strip()
        if not value:
            raise CommandError("No key was given; nothing was changed.")
        return (value,)

    def handle(self, *args, action, old_key, leave_unreadable=False, **options):
        old_keys = self._old_keys(old_key)
        if action == "status":
            return self.status(old_keys)
        if action == "adopt":
            return self.adopt(old_keys)
        if action == "relock":
            problem = sealing.relock_problem(get_baked_version())
        else:
            problem = "" if sealing.recorded_key() else "The stored secrets are not locked with DLUX_KEY."
        key_file = _published_key_file()
        if not problem and action == "relock" and key_file and not worker_alive():
            problem = (
                "The worker is not running, and only it can tell Composer to refuse a rollback to a release that "
                "cannot open these secrets. Start the stack first."
            )
        if problem:
            raise CommandError(f"{problem} Nothing was changed.")
        try:
            result = sealing.move_secrets(
                to_deployment_key=action == "relock", old_keys=old_keys, leave_unreadable=leave_unreadable,
            )
        except sealing.LeftBehind as exc:
            raise CommandError(
                f"No key here opens: {_listed(exc.labels)}. They were locked with another DLUX_KEY: put it back in "
                ".secrets/.env, or run this with --old-key and type it. To go on without them and enter them again "
                "later, add --leave-unreadable. Nothing was changed."
            ) from None
        where = "DLUX_KEY" if action == "relock" else "the earlier key"
        count = len(result["moved"])
        self.stdout.write(self.style.SUCCESS(
            f"{count} stored secret{'' if count == 1 else 's'} now locked with {where}."
        ))
        self._warn_unreadable(result["unreadable"])
        published = self._wait_until_published(key_file)
        backups = backups_by_key()
        if action == "relock":
            if not published:
                self.stdout.write(self.style.WARNING(
                    "The worker has not noted this yet. Until './start.sh check' runs clean, do not go back to a "
                    "release older than 1.19: Composer would not refuse it."
                ))
            if backups["django-secret-key"]:
                self.stdout.write(
                    f"{backups['django-secret-key']} server-key backup(s) still open only with DJANGO_SECRET_KEY. "
                    "Take a new backup before you change that key."
                )
            self.stdout.write(
                "Keep a copy of DLUX_KEY somewhere safe: without it these secrets and new server-key backups cannot "
                "be opened. Before a rollback to a release older than 1.19, run 'dlux_key revert'."
            )
        else:
            if backups["dlux-key"]:
                self.stdout.write(self.style.WARNING(
                    f"{backups['dlux-key']} server-key backup(s) made since the re-lock open only in DjangoLux 1.19 "
                    "or later, with DLUX_KEY."
                ))
            self.stdout.write(
                "A rollback is allowed again." if published
                else "A rollback is allowed again when the worker is running and has noted it."
            )

    def _wait_until_published(self, key_file):
        if key_file is None:
            return True
        wanted, deadline = sealing.recorded_key(), time.monotonic() + PUBLISH_WAIT
        while _published(key_file) != wanted:
            if time.monotonic() >= deadline:
                return False
            time.sleep(1)
        return True

    def adopt(self, old_keys):
        if not old_keys:
            raise CommandError("adopt needs --old-key, the key of the server the database came from. Nothing was changed.")
        result = sealing.adopt_secrets(old_keys=old_keys)
        self.stdout.write(self.style.SUCCESS(f"{len(result['moved'])} stored secret(s) now locked with this server's key."))
        self._warn_unreadable(result["unreadable"])

    def _warn_unreadable(self, labels):
        if labels:
            self.stdout.write(self.style.WARNING(
                f"No key opens: {_listed(labels)}. Enter them again, or run this with --old-key and the key they "
                "were saved with."
            ))

    def status(self, old_keys):
        key = sealing.deployment_key()
        self.stdout.write(f"DLUX_KEY: {'set' if key else 'not set'}")
        recorded = sealing.recorded_key()
        if recorded:
            same = recorded == sealing.fingerprint(key)
            self.stdout.write("New secrets are locked with: " + ("DLUX_KEY" if same else "DLUX_KEY (a different one)"))
            if not same:
                self.stdout.write(self.style.ERROR("This is not the DLUX_KEY the secrets were locked with."))
        else:
            self.stdout.write("New secrets are locked with: the earlier key, until 'dlux_key relock' runs")
        found = sealing.inventory(old_keys)
        self.stdout.write(f"Locked with DLUX_KEY: {_listed(found['deployment_key']) or 'none'}")
        self.stdout.write(f"Locked with an earlier key: {_listed(found['earlier']) or 'none'}")
        self._warn_unreadable(found["unreadable"])
        backups = backups_by_key()
        self.stdout.write(
            f"Server-key backups: {backups['dlux-key']} with DLUX_KEY, {backups['django-secret-key']} with "
            "DJANGO_SECRET_KEY"
        )
