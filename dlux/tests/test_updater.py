import json
import os
from datetime import timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest import mock
import zipfile

from dlux.tests.harness import options_page_source, setup_test_environment, expect_logs

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.db import close_old_connections, connection
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from dlux import __version__
from dlux.models import (
    ActivityLog,
    DluxImageUpdate,
    DluxUpdateRun,
    DluxUpdateState,
    SystemBackup,
    SystemSettings,
)
from dlux.updater import UpdaterError, check_policy
from dlux.updater.manifest import (
    ReleaseCandidate,
    assess_wheel,
    package_release_notes,
    validate_local_release_manifest,
    validate_release_manifest,
)
from dlux.updater.runtime import RuntimeStore
from dlux.updater.image_update import (
    ack_path,
    app_version,
    image_update_metadata,
    queue_image_update,
    read_composer_ack,
    read_deploy_status,
    status_path,
)
from dlux.updater.health import runtime_probe_token
from dlux.updater.release_check import (
    _changed_migrations,
    _previous_release_tag,
    validate_inline_migrations,
)
from dlux.updater.service import (
    UpdateService,
    _sanitize,
    get_ui_state,
    queue_daily_check_if_due,
    queue_run,
)


from .version_helpers import newer_version


def _newer_version(base=__version__):
    """Return a version string strictly greater than ``base``.

    Lets version-sensitive updater tests model a volume release that is newer
    than the baked ``__version__`` without hardcoding a literal that collides
    with the package version on each release bump. Delegated to the parser: the
    string surgery this replaced produced `1.8.14b1.1` on a prerelease, which
    `Version` refuses outright.
    """
    return newer_version(base)


NEWER_VERSION = _newer_version()


def release_manifest(version="1.2.3", **overrides):
    manifest = {
        "schema_version": 1,
        "version": version,
        "inline_safe": True,
        "minimum_updater_schema": 1,
        "migration_policy": "backward_compatible",
        "summary": "Safe updater test release",
        "release_url": f"https://github.com/debeski/django-lux/releases/tag/v{version}",
    }
    manifest.update(overrides)
    return manifest


def release_display(version, summary="Staged test release"):
    return {
        "summary": summary,
        "highlights": [f"What {version} changes"],
        "release_url": f"https://github.com/debeski/django-lux/releases/tag/v{version}",
    }


def stage_release(store, version, manifest=None):
    """A volume release carrying its own ``dlux/release-manifest.json``, as Composer stages it."""
    package = store.release_path(version) / "dlux"
    package.mkdir(parents=True)
    if manifest is None:
        manifest = {"schema_version": 2, "version": version, "display": release_display(version)}
    (package / "release-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return package


def make_wheel(path, version="1.2.3", *, manifest=None, requires=(), requires_python=">=3.11"):
    manifest = manifest or release_manifest(version)
    metadata = [
        "Metadata-Version: 2.1",
        "Name: django-lux",
        f"Version: {version}",
        f"Requires-Python: {requires_python}",
    ]
    metadata.extend(f"Requires-Dist: {requirement}" for requirement in requires)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("dlux/release-manifest.json", json.dumps(manifest))
        archive.writestr(
            f"django_lux-{version}.dist-info/METADATA",
            "\n".join(metadata) + "\n",
        )
    return path


class StateOnlyMigrationGateTests(SimpleTestCase):
    """The `SeparateDatabaseAndState` allowance in the inline-safety gate.

    No shipped migration uses it right now — 0018 did until it was folded into
    0016, where the choice became part of CreateModel and the field alteration
    disappeared. RELEASING.md still documents the pattern for the next genuinely
    column-free field change, so it is tested directly rather than left as
    untested capability waiting for its first user.
    """

    @staticmethod
    def _op(source):
        import ast
        return ast.parse(source, mode='eval').body

    def test_an_empty_database_operations_list_is_safe(self):
        from dlux.updater.release_check import _separate_state_is_safe
        self.assertTrue(_separate_state_is_safe(self._op(
            "migrations.SeparateDatabaseAndState("
            "database_operations=[], state_operations=[migrations.AlterField()])"
        )))

    def test_a_populated_database_operations_list_is_not_safe(self):
        from dlux.updater.release_check import _separate_state_is_safe
        self.assertFalse(_separate_state_is_safe(self._op(
            "migrations.SeparateDatabaseAndState("
            "database_operations=[migrations.RunSQL('SELECT 1')], state_operations=[])"
        )))

    def test_omitting_database_operations_is_not_safe(self):
        """Absent is not empty: Django would then run the state ops for real."""
        from dlux.updater.release_check import _separate_state_is_safe
        self.assertFalse(_separate_state_is_safe(self._op(
            "migrations.SeparateDatabaseAndState(state_operations=[migrations.AlterField()])"
        )))

    def test_the_positional_form_is_read_too(self):
        from dlux.updater.release_check import _separate_state_is_safe
        self.assertTrue(_separate_state_is_safe(self._op(
            "migrations.SeparateDatabaseAndState([], [migrations.AlterField()])"
        )))
        self.assertFalse(_separate_state_is_safe(self._op(
            "migrations.SeparateDatabaseAndState([migrations.RunSQL('SELECT 1')], [])"
        )))


class ManifestTests(TestCase):
    def test_manifest_schema_and_version_are_enforced(self):
        self.assertEqual(validate_release_manifest(release_manifest(), "1.2.3")["version"], "1.2.3")
        with self.assertRaises(UpdaterError):
            validate_release_manifest(release_manifest(schema_version=2), "1.2.3")
        with self.assertRaises(UpdaterError):
            validate_release_manifest(release_manifest(version="1.2.4"), "1.2.3")

    def test_an_installed_packages_notes_are_bounded_and_must_name_its_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            package = Path(temp_dir)
            manifest_file = package / "release-manifest.json"
            self.assertEqual(package_release_notes(package, "1.2.3"), {}, "no manifest, no notes")

            display = {**release_display("1.2.3"), "release_url": "https://example.com/v1.2.3"}
            manifest_file.write_text(json.dumps({
                "schema_version": 2, "version": "1.2.3",
                "requires": {"something_newer": ">=1"}, "display": display,
            }), encoding="utf-8")
            notes = package_release_notes(package, "1.2.3")
            self.assertEqual(notes["summary"], "Staged test release",
                             "requirements are for installing; they do not hide the notes")
            self.assertEqual(notes["release_url"], "", "only the release's own page is linked")
            self.assertEqual(package_release_notes(package, "1.2.4"), {})

            manifest_file.write_text(json.dumps(release_manifest("1.2.3")), encoding="utf-8")
            self.assertEqual(package_release_notes(package, "1.2.3")["summary"], "Safe updater test release")

            manifest_file.write_text("{", encoding="utf-8")
            self.assertEqual(package_release_notes(package, "1.2.3"), {})

    def test_assessment_rejects_dependency_python_and_manifest_changes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            wheel = make_wheel(
                Path(temp_dir) / "candidate.whl",
                requires=("definitely-not-installed-dlux-test>=1",),
                requires_python=">=99",
            )
            candidate = ReleaseCandidate("1.2.3", wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)
            assessment = assess_wheel(candidate, wheel)
            self.assertFalse(assessment["compatible"])
            self.assertTrue(assessment["reason"].startswith("Project image rebuild required."))
            self.assertIn("Required dependency", assessment["reason"])
            self.assertIn("requires Python", assessment["reason"])

            unsafe = make_wheel(
                Path(temp_dir) / "unsafe.whl",
                manifest=release_manifest(inline_safe=False, migration_policy="image_rebuild"),
            )
            self.assertFalse(assess_wheel(candidate, unsafe)["compatible"])

    def test_sanitized_logs_redact_secrets_and_are_bounded(self):
        raw = (
            "password=plain token: abc "
            '"secret": "quoted value" Authorization: Bearer bearer-value '
            "--password cli-value DJANGO_SECRET_KEY=env-value\n"
        )
        sanitized_values = _sanitize(raw, limit=1000)
        for secret in ("plain", "abc", "quoted value", "bearer-value", "cli-value", "env-value"):
            self.assertNotIn(secret, sanitized_values)
        sanitized = _sanitize(raw + ("x" * 5000), limit=100)
        self.assertLessEqual(len(sanitized), 100)

    def test_release_gate_allows_only_compatible_migration_operations(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            safe = Path(temp_dir) / "0004_safe.py"
            safe.write_text(
                "from django.db import migrations, models\n"
                "class Migration(migrations.Migration):\n"
                "    operations = [\n"
                "        migrations.CreateModel(name='Safe', fields=[]),\n"
                "        migrations.AddField(model_name='safe', name='note', field=models.TextField(null=True)),\n"
                "        migrations.AddIndex(model_name='safe', index=models.Index(fields=['note'], name='safe_note_idx')),\n"
                "    ]\n",
                encoding="utf-8",
            )
            with mock.patch("dlux.updater.release_check._changed_migrations", return_value=[safe]):
                self.assertTrue(validate_inline_migrations("v1.2.2"))
            unsafe = Path(temp_dir) / "0005_unsafe.py"
            unsafe.write_text(
                "from django.db import migrations\n"
                "class Migration(migrations.Migration):\n"
                "    operations = [migrations.RemoveField(model_name='safe', name='note')]\n",
                encoding="utf-8",
            )
            with mock.patch("dlux.updater.release_check._changed_migrations", return_value=[unsafe]):
                with self.assertRaises(RuntimeError):
                    validate_inline_migrations("v1.2.2")

    def test_release_gate_requires_database_default_for_not_null_add_field(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            python_default = Path(temp_dir) / "0004_python_default.py"
            python_default.write_text(
                "from django.db import migrations, models\n"
                "class Migration(migrations.Migration):\n"
                "    operations = [migrations.AddField("
                "model_name='thing', name='kind', field=models.CharField(default='manual', max_length=12))]\n",
                encoding="utf-8",
            )
            with mock.patch("dlux.updater.release_check._changed_migrations", return_value=[python_default]):
                with self.assertRaisesRegex(RuntimeError, "db_default"):
                    validate_inline_migrations("v1.2.6")

            database_default = Path(temp_dir) / "0004_database_default.py"
            database_default.write_text(
                "from django.db import migrations, models\n"
                "class Migration(migrations.Migration):\n"
                "    operations = [migrations.AddField("
                "model_name='thing', name='kind', field=models.CharField("
                "default='manual', db_default='manual', max_length=12))]\n",
                encoding="utf-8",
            )
            with mock.patch("dlux.updater.release_check._changed_migrations", return_value=[database_default]):
                self.assertTrue(validate_inline_migrations("v1.2.6"))

    def test_release_gate_includes_worktree_and_untracked_migrations(self):
        results = [
            SimpleNamespace(stdout="dlux/migrations/0004_tracked.py\n"),
            SimpleNamespace(stdout="dlux/migrations/0005_untracked.py\n"),
        ]
        with mock.patch("dlux.updater.release_check.subprocess.run", side_effect=results) as run:
            paths = _changed_migrations("v1.2.1")
        self.assertEqual(paths, [
            Path("dlux/migrations/0004_tracked.py"),
            Path("dlux/migrations/0005_untracked.py"),
        ])
        self.assertEqual(run.call_args_list[0].args[0][3], "v1.2.1")
        self.assertIn("--others", run.call_args_list[1].args[0])

    def test_local_migrations_honor_manifest_inline_safe_claim(self):
        """Guard the SHIPPING release, not just the validator's mechanics.

        If ``dlux/release-manifest.json`` advertises ``inline_safe: true`` then
        the migrations this release actually adds (tracked-since-the-previous-tag
        plus any untracked worktree migration) must pass the inline-migration
        validator. This catches the exact class of mistake where a new migration
        introduces an operation outside the ``CreateModel``/``AddField``/
        ``AddIndex`` allowlist — e.g. an ``AlterModelOptions`` emitted by adding a
        permission to an *existing* model — while the manifest still claims the
        update is inline-safe. It mirrors what the CI release gate
        (``release_check.main``) enforces at tag time, but runs on every suite so
        the flag can never silently drift from the code.

        Skips gracefully where git history is unavailable (e.g. an installed
        wheel with no repository or previous tag), since there is nothing to diff.
        """
        manifest = validate_local_release_manifest()
        if not manifest["inline_safe"]:
            self.skipTest("Release declares inline_safe=False; no inline guarantee to verify.")
        try:
            base_tag = _previous_release_tag(f"v{manifest['version']}")
        except (RuntimeError, subprocess.SubprocessError, FileNotFoundError) as exc:
            self.skipTest(f"No previous release tag available for comparison: {exc}")
        try:
            self.assertTrue(validate_inline_migrations(base_tag))
        except RuntimeError as exc:
            self.fail(
                "release-manifest.json declares inline_safe=True but the migrations "
                f"added since {base_tag} are NOT inline-safe:\n{exc}"
            )


class RuntimeStoreTests(TestCase):
    def test_baked_fallback_atomic_switch_corrupt_state_and_rollback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            self.assertEqual(store.read_active("1.2.2")["source"], "image")
            release = store.release_path("1.2.3")
            release.mkdir()
            generation = store.bump_generation()
            store.write_active("1.2.3", source="volume", generation=generation)
            self.assertEqual(store.read_active("1.2.2")["path"], str(release))
            store.write_active("1.2.2", source="image", generation=store.bump_generation())
            self.assertEqual(store.read_active("1.2.2")["version"], "1.2.2")
            store.active_file.write_text("{broken", encoding="utf-8")
            with self.assertRaises(UpdaterError):
                store.read_active("1.2.2")
            store.write_heartbeat()
            store.invalidate_heartbeat()
            self.assertEqual(store.heartbeat_file.read_text(encoding="utf-8"), "0\n")

    def test_supervisor_uses_release_and_restarts_on_generation(self):
        from dlux.scaffold import _render_template

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            runtime = root / "runtime"
            release = runtime / "releases" / "1.2.3"
            state = runtime / "state"
            release.mkdir(parents=True)
            state.mkdir()
            (state / "active.json").write_text(json.dumps({
                "version": "1.2.3", "source": "volume", "generation": 0,
            }), encoding="utf-8")
            (state / "generation").write_text("0\n", encoding="utf-8")
            supervisor = root / "supervisor.py"
            from dlux.updater import supervisor as _supervisor_module
            supervisor.write_text(
                Path(_supervisor_module.__file__).read_text(encoding="utf-8"), encoding="utf-8"
            )
            child = root / "child.py"
            log = root / "launches.txt"
            child.write_text(
                "import json,os,signal,time,pathlib\n"
                "payload={'pythonpath':os.environ.get('PYTHONPATH',''),"
                "'baked':os.environ.get('DLUX_BAKED_VERSION','')}\n"
                f"pathlib.Path({str(log)!r}).open('a').write(json.dumps(payload)+'\\n')\n"
                "def stop(*args):\n    raise SystemExit(0)\n"
                "signal.signal(signal.SIGTERM, stop)\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            # Pin DLUX_BAKED_VERSION explicitly so the assertion is deterministic
            # and independent of the installed-package metadata (importlib.metadata),
            # which can lag the source/manifest version on a source checkout. The
            # supervisor's runtime_environment() keeps an already-set value, so this
            # is exactly what the child should report back as "baked". Kept below the
            # 1.2.3 volume release so the version gate activates it.
            expected_baked = "1.0.0"
            supervisor_env = {**os.environ, "DLUX_BAKED_VERSION": expected_baked}
            process = subprocess.Popen([
                sys.executable, str(supervisor), "--runtime-root", str(runtime),
                "--poll-seconds", "0.1", "--grace-seconds", "2", "--",
                sys.executable, str(child),
            ], env=supervisor_env)
            deadline = time.monotonic() + 5
            while (not log.exists() or len(log.read_text().splitlines()) < 1) and time.monotonic() < deadline:
                time.sleep(0.05)
            (state / "generation").write_text("1\n", encoding="utf-8")
            deadline = time.monotonic() + 5
            while (not log.exists() or len(log.read_text().splitlines()) < 2) and time.monotonic() < deadline:
                time.sleep(0.05)
            process.terminate()
            process.wait(timeout=5)
            launches = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertGreaterEqual(len(launches), 2)
            self.assertTrue(all(str(release) in item["pythonpath"] for item in launches[:2]))
            self.assertTrue(all(item["baked"] == expected_baked for item in launches[:2]))

    def test_reconcile_preserves_image_baked_version_while_volume_release_is_active(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.2.3").mkdir()
            store.write_active("1.2.3", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.2.2"
            state.active_version = "1.2.3"
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.__version__", "1.2.3"), mock.patch(
                "dlux.updater.service.get_baked_version", return_value="1.2.2"
            ):
                reconciled = service.reconcile()
            self.assertEqual(reconciled.baked_version, "1.2.2")
            self.assertEqual(reconciled.active_version, "1.2.3")

    def test_reconcile_rewrites_a_stale_image_version_after_a_backward_image_move(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.write_active("1.11.0b1", source="image", generation=9)
            state = DluxUpdateState.load()
            state.baked_version = "1.9.4"
            state.active_version = "1.9.4"
            state.generation = 9
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.9.4"):
                reconciled = service.reconcile()
            payload = json.loads(store.active_file.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], "1.9.4")
            self.assertEqual(payload["source"], "image")
            self.assertEqual(payload["generation"], 9, "a label correction is not a new runtime generation")
            self.assertEqual(reconciled.active_version, "1.9.4")

    def test_reconcile_leaves_a_matching_image_activation_untouched(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.write_active("1.9.4", source="image", generation=3)
            before = store.active_file.stat().st_mtime_ns
            state = DluxUpdateState.load()
            state.baked_version = "1.9.4"
            state.active_version = "1.9.4"
            state.generation = 3
            state.save()
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.9.4"):
                UpdateService(store=store).reconcile()
            self.assertEqual(store.active_file.stat().st_mtime_ns, before)

    def test_an_installed_release_stops_being_an_offer(self):
        """The card kept offering the version it had just installed.

        `latest_*` is recomputed only by a check run, so after an update applied
        through the panel — or through `composer dlux-update apply` on the host,
        which never touches this row — the Options card went on advertising the
        release that was already active until somebody checked again.
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.8.9").mkdir()
            store.write_active("1.8.9", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.6"
            state.latest_version = "1.8.9"
            state.latest_compatible = True
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = service.reconcile()

            self.assertEqual(reconciled.active_version, "1.8.9")
            self.assertFalse(reconciled.latest_compatible)
            self.assertEqual(reconciled.latest_reason, "DjangoLux is up to date.")
            self.assertEqual(reconciled.latest_version, "1.8.9", "the known latest is still reported")

    def test_a_release_installed_outside_a_check_raises_the_recorded_latest(self):
        """`./start.sh dlux update` left the recorded latest behind the install.

        The last check had recorded 1.17.0b1; the host then installed 1.17.0b2
        without a check run, and `latest_version` stayed 1.17.0b1 until somebody
        pressed "Check updates".
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.17.0b2").mkdir()
            store.write_active("1.17.0b2", source="volume", generation=3)
            state = DluxUpdateState.load()
            state.baked_version = "1.16.3"
            state.active_version = "1.17.0b1"
            state.latest_version = "1.17.0b1"
            state.latest_wheel_url = "https://example.invalid/django_lux-1.17.0b1.whl"
            state.latest_compatible = False
            state.latest_reason = "DjangoLux is up to date."
            state.save()
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.16.3"):
                reconciled = UpdateService(store=store).reconcile()

            self.assertEqual(reconciled.active_version, "1.17.0b2")
            self.assertEqual(reconciled.latest_version, "1.17.0b2")
            self.assertEqual(reconciled.latest_wheel_url, "")
            self.assertFalse(reconciled.latest_compatible)
            self.assertEqual(reconciled.latest_reason, "DjangoLux is up to date.")

    def test_a_newer_recorded_latest_is_left_alone(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.17.0b1").mkdir()
            store.write_active("1.17.0b1", source="volume", generation=4)
            state = DluxUpdateState.load()
            state.baked_version = "1.16.3"
            state.active_version = "1.17.0b1"
            state.latest_version = "1.17.0b2"
            state.latest_compatible = True
            state.save()
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.16.3"):
                reconciled = UpdateService(store=store).reconcile()

            self.assertEqual(reconciled.latest_version, "1.17.0b2")
            self.assertTrue(reconciled.latest_compatible)

    def test_the_rollback_target_is_derived_from_the_volume(self):
        """The Rollback button never appeared on a Composer-executed stack.

        `previous_version` gates both the button and `queue_run`, and only the
        retired in-container swap ever wrote it — so every deployment since
        1.8.0 had a staged previous release it could not be offered.
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            for version in ("1.8.9", "1.8.10"):
                store.release_path(version).mkdir(parents=True)
            store.write_active("1.8.10", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.10"
            state.previous_version = ""
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = service.reconcile()

            self.assertEqual(reconciled.previous_version, "1.8.9",
                             "by version: 1.8.10 rolls back to 1.8.9, not the other way round")

    def test_the_rollback_target_falls_back_to_the_baked_image(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.8.9").mkdir(parents=True)
            store.write_active("1.8.9", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.9"
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = service.reconcile()

            self.assertEqual(reconciled.previous_version, "1.8.6")

    def test_no_rollback_is_offered_on_the_baked_image(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.write_active("1.8.6", source="image", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.6"
            state.previous_version = "1.8.5"
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = service.reconcile()

            self.assertEqual(reconciled.previous_version, "")

    def test_a_target_under_the_baked_floor_is_not_offered(self):
        """Reconcile resets anything below the image; offering it would undo itself."""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            for version in ("1.7.0", "1.9.0"):
                store.release_path(version).mkdir(parents=True)
            store.write_active("1.9.0", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.9.0"
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = service.reconcile()

            self.assertEqual(reconciled.previous_version, "")

    def test_a_genuinely_newer_release_stays_on_offer(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.8.9").mkdir()
            store.write_active("1.8.9", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.9"
            state.latest_version = "1.9.0"
            state.latest_compatible = True
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = service.reconcile()

            self.assertTrue(reconciled.latest_compatible)

    def test_reconcile_records_each_releases_own_notes(self):
        """The installed-release notes button never appeared on a Composer stack.

        `active_manifest` and `previous_manifest` were written only by the
        retired in-container swap, so the row had nothing to offer and a
        rollback review had no notes. Each staged release carries its own.
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            for version in ("1.8.9", "1.8.10"):
                stage_release(store, version)
            store.write_active("1.8.10", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.10"
            state.save()
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = UpdateService(store=store).reconcile()

            self.assertEqual(reconciled.active_manifest, {"version": "1.8.10", **release_display("1.8.10")})
            self.assertEqual(reconciled.previous_manifest, {"version": "1.8.9", **release_display("1.8.9")})
            self.assertEqual(get_ui_state()["previous_manifest"]["version"], "1.8.9")

    def test_a_baked_rollback_target_has_the_images_notes_from_a_volume_worker(self):
        # The worker runs the volume release, which is first on its path; the
        # baked target's notes are the image's package, not that one.
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            package = stage_release(store, NEWER_VERSION)
            store.write_active(NEWER_VERSION, source="volume", generation=1)
            store.set_generation(1)
            state = DluxUpdateState.load()
            state.baked_version = __version__
            state.active_version = NEWER_VERSION
            state.generation = 1
            state.save()
            with mock.patch("dlux.updater.service.get_baked_version", return_value=__version__), \
                    mock.patch("dlux.__file__", str(package / "__init__.py")), \
                    mock.patch.object(sys, "path", [str(package.parent), *sys.path]):
                reconciled = UpdateService(store=store).reconcile()

            image = validate_local_release_manifest()
            self.assertEqual(reconciled.previous_version, __version__)
            self.assertEqual(reconciled.previous_manifest["version"], __version__)
            self.assertEqual(reconciled.previous_manifest["summary"], image["summary"])
            self.assertEqual(reconciled.previous_manifest["release_url"], image["release_url"])
            self.assertEqual(reconciled.active_manifest["version"], NEWER_VERSION)

    def test_notes_that_do_not_belong_to_the_release_are_not_kept(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            stage_release(store, "1.8.9", manifest={
                "schema_version": 2, "version": "1.9.0", "display": release_display("1.9.0"),
            })
            store.write_active("1.8.9", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.8.6"
            state.active_version = "1.8.9"
            state.active_manifest = release_manifest("1.8.9")
            state.previous_manifest = release_manifest("1.8.6")
            state.save()
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.8.6"):
                reconciled = UpdateService(store=store).reconcile()

            self.assertEqual(reconciled.active_manifest, {}, "a manifest naming 1.9.0 is not 1.8.9's")
            self.assertEqual(reconciled.previous_version, "1.8.6")
            self.assertEqual(reconciled.previous_manifest, {},
                             "this process does not carry 1.8.6, so it cannot say what it was")

    def test_a_composer_apply_then_rollback_moves_the_notes_with_the_release(self):
        from dlux.updater import package_request

        class _Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = RuntimeStore(root / "runtime").ensure()
            (root / "manage.py").write_text("# generated\n", encoding="utf-8")
            state = DluxUpdateState.load()
            state.baked_version = __version__
            state.active_version = __version__
            state.save()
            run = DluxUpdateRun.objects.create(
                action=DluxUpdateRun.ACTION_APPLY,
                status=DluxUpdateRun.STATUS_APPLYING,
                is_active=True,
                source_version=__version__,
                target_version=NEWER_VERSION,
                started_at=timezone.now(),
            )
            state.active_run_token = run.token
            state.save(update_fields=["active_run_token"])
            # What Composer leaves behind: the release staged and activated,
            # then its ack.
            stage_release(store, NEWER_VERSION)
            store.write_active(NEWER_VERSION, source="volume", generation=1)
            store.set_generation(1)
            package_request.ack_path(store).write_text(
                json.dumps({"token": run.token, "exit_code": 0}), encoding="utf-8",
            )
            service = UpdateService(store=store, command_runner=lambda *a, **k: _Completed())
            image = validate_local_release_manifest()
            with override_settings(BASE_DIR=root), mock.patch(
                "dlux.updater.service.get_baked_version", return_value=__version__,
            ), mock.patch(
                # Composer restarted this worker onto the release it activated.
                "dlux.updater.service.running_version", return_value=NEWER_VERSION,
            ):
                finished = service.tick_package_update()
                finished.refresh_from_db()
                self.assertEqual(finished.status, DluxUpdateRun.STATUS_COMPLETED)
                ui = get_ui_state()
                self.assertEqual(ui["active_manifest"], {"version": NEWER_VERSION, **release_display(NEWER_VERSION)})
                self.assertEqual(ui["previous_version"], __version__)
                self.assertEqual(ui["previous_manifest"]["summary"], image["summary"],
                                 "the rollback review describes the release it brings back")

                # Composer's rollback: the baked image is active again.
                store.write_active(__version__, source="image", generation=2)
                store.set_generation(2)
                reconciled = service.reconcile()

            self.assertEqual(reconciled.active_manifest["summary"], image["summary"])
            self.assertEqual(reconciled.previous_version, "")
            self.assertEqual(reconciled.previous_manifest, {})

    def test_the_state_tick_reconciles_a_row_left_behind_by_an_upgrade(self):
        """The 1.8.0 regression: nothing called reconcile() any more.

        `dlux-updater` reconciled at startup; the Celery tick that replaced it
        did not, so a row written before an image upgrade kept naming the old
        versions — and kept offering a rollback to a release that is gone.
        """
        from dlux.updater import service as service_module

        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.7.0").mkdir()
            store.write_active("1.7.0", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.5.10"
            state.active_version = "1.7.0"
            state.previous_version = "1.6.1"
            state.latest_version = "1.7.0"
            state.latest_compatible = True
            state.save()
            service = UpdateService(store=store)
            with mock.patch.object(service_module, "_PROCESS_RECONCILED", False), mock.patch(
                "dlux.updater.service.get_baked_version", return_value="1.8.4"
            ):
                reconciled = service_module.reconcile_state_if_due(service)
            self.assertEqual(reconciled.baked_version, "1.8.4")
            self.assertEqual(reconciled.active_version, "1.8.4")
            self.assertEqual(reconciled.previous_version, "")
            self.assertEqual(reconciled.latest_version, "")
            self.assertFalse(reconciled.latest_compatible)

    def test_reconcile_does_not_run_on_every_tick(self):
        """It reads the volume and writes the row; the tick fires every few seconds."""
        from dlux.updater import service as service_module

        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            state = DluxUpdateState.load()
            state.baked_version = "1.8.4"
            state.active_version = "1.8.4"
            state.save()
            service = UpdateService(store=store)
            with mock.patch.object(service_module, "_PROCESS_RECONCILED", True), mock.patch(
                "dlux.updater.service.get_baked_version", return_value="1.8.4"
            ), mock.patch.object(service, "reconcile") as reconcile:
                self.assertIsNone(service_module.reconcile_state_if_due(service))
            reconcile.assert_not_called()

    def test_a_swapped_image_reconciles_without_a_worker_restart(self):
        from dlux.updater import service as service_module

        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            state = DluxUpdateState.load()
            state.baked_version = "1.8.4"
            state.active_version = "1.8.4"
            state.save()
            service = UpdateService(store=store)
            with mock.patch.object(service_module, "_PROCESS_RECONCILED", True), mock.patch(
                "dlux.updater.service.get_baked_version", return_value="1.8.6"
            ):
                reconciled = service_module.reconcile_state_if_due(service)
            self.assertEqual(reconciled.baked_version, "1.8.6")

    @expect_logs(('dlux', 'WARNING'))
    def test_a_failing_reconcile_never_takes_the_tick_down(self):
        from dlux.updater import service as service_module

        with tempfile.TemporaryDirectory() as temp_dir:
            service = UpdateService(store=RuntimeStore(temp_dir).ensure())
            with mock.patch.object(service_module, "_PROCESS_RECONCILED", False), mock.patch.object(
                service, "reconcile", side_effect=OSError("volume gone")
            ):
                self.assertIsNone(service_module.reconcile_state_if_due(service))

    def test_newer_rebuilt_image_supersedes_older_volume_pointer(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path("1.2.3").mkdir()
            store.write_active("1.2.3", source="volume", generation=0)
            state = DluxUpdateState.load()
            state.baked_version = "1.2.2"
            state.active_version = "1.2.3"
            state.active_wheel_url = "https://files.pythonhosted.org/old.whl"
            state.active_wheel_sha256 = "a" * 64
            state.active_manifest = release_manifest()
            state.previous_version = "1.2.2"
            state.latest_version = "1.2.4"
            state.latest_compatible = True
            state.save()
            service = UpdateService(store=store)
            with mock.patch("dlux.__version__", "1.2.3"), mock.patch(
                "dlux.updater.service.get_baked_version", return_value="1.3.0"
            ):
                reconciled = service.reconcile()
            active = store.read_active("1.3.0")
            self.assertEqual(active["source"], "image")
            self.assertEqual(active["version"], "1.3.0")
            self.assertEqual(reconciled.baked_version, "1.3.0")
            self.assertEqual(reconciled.active_version, "1.3.0")
            self.assertEqual(reconciled.previous_version, "")
            self.assertEqual(reconciled.latest_version, "")
            self.assertTrue(service.restart_worker)

    def test_newer_rebuilt_image_supersedes_stale_baked_database_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            state = DluxUpdateState.load()
            state.baked_version = "1.2.2"
            state.active_version = "1.2.2"
            state.latest_version = "1.2.3"
            state.latest_wheel_url = "https://files.pythonhosted.org/old.whl"
            state.latest_wheel_sha256 = "a" * 64
            state.latest_manifest = release_manifest()
            state.latest_compatible = True
            state.save()
            store.set_maintenance(True, token="failed-update")
            store.set_degraded("failed health check")
            state.degraded = True
            state.degraded_reason = "failed health check"
            state.save(update_fields=["degraded", "degraded_reason"])
            service = UpdateService(store=store)
            with mock.patch(
                "dlux.updater.service.get_baked_version",
                return_value="1.2.4",
            ):
                reconciled = service.reconcile()
            active = store.read_active("1.2.4")
            self.assertEqual(active["source"], "image")
            self.assertEqual(active["version"], "1.2.4")
            self.assertEqual(reconciled.baked_version, "1.2.4")
            self.assertEqual(reconciled.active_version, "1.2.4")
            self.assertEqual(reconciled.previous_version, "")
            self.assertEqual(reconciled.latest_version, "")
            self.assertFalse(reconciled.degraded)
            self.assertFalse(store.maintenance_file.exists())
            self.assertFalse(store.degraded_file.exists())

    def test_unreconstructable_active_reverts_to_baked_instead_of_degrading(self):
        # active_version is newer than baked but was never a downloadable wheel
        # (image/mount activation) and no volume release exists on disk — e.g. a
        # backward image move, or a wiped runtime volume. reconcile must revert to
        # the baked image and clear degraded instead of chasing a wheel that never
        # existed and wedging the runtime permanently.
        state = DluxUpdateState.load()
        state.active_version = NEWER_VERSION
        state.active_wheel_url = ""
        state.active_wheel_sha256 = ""
        state.degraded = True
        state.degraded_reason = "previous reconcile failed"
        state.save()
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.set_degraded("previous reconcile failed")
            reconciled = UpdateService(store=store).reconcile()
            active = store.read_active(__version__)
            self.assertEqual(active["source"], "image")
            self.assertEqual(active["version"], __version__)
            self.assertEqual(reconciled.active_version, __version__)
            self.assertEqual(reconciled.active_wheel_url, "")
            self.assertFalse(reconciled.degraded)
            self.assertEqual(reconciled.degraded_reason, "")
            self.assertFalse(store.degraded_file.exists())
            self.assertTrue(UpdateService(store=store).restart_worker is False)

    def test_reconcile_clears_stuck_degraded_once_back_on_baked(self):
        # A transient degrade (e.g. a one-off health-probe failure) must not wedge
        # the runtime once it is healthily serving the baked image (active == baked).
        state = DluxUpdateState.load()
        state.active_version = __version__
        state.degraded = True
        state.degraded_reason = "transient health probe failure"
        state.save()
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.set_degraded("transient health probe failure")
            reconciled = UpdateService(store=store).reconcile()
            self.assertEqual(reconciled.active_version, __version__)
            self.assertFalse(reconciled.degraded)
            self.assertEqual(reconciled.degraded_reason, "")
            self.assertFalse(store.degraded_file.exists())

    def test_reconcile_lowers_orphaned_maintenance_flag_when_healthy_on_baked(self):
        # The production outage: a failed/interrupted update converged the app back
        # onto the healthy baked image but left state/maintenance raised, so the site
        # stayed 503'd behind the update screen with nothing running (and compose
        # down/up couldn't clear it — the flag lives in the runtime volume). reconcile
        # must lower the orphaned flag once the runtime is demonstrably healthy on
        # baked and no run/image update still owns it.
        state = DluxUpdateState.load()
        state.active_version = __version__
        state.active_run_token = ""
        state.save()
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.set_maintenance(True, token="failed-update")
            self.assertTrue(store.maintenance_file.exists())
            reconciled = UpdateService(store=store).reconcile()
            self.assertEqual(reconciled.active_version, __version__)
            self.assertFalse(
                store.maintenance_file.exists(),
                "reconcile must lower an orphaned maintenance flag on a healthy baked runtime",
            )

    def test_reconcile_keeps_maintenance_flag_while_a_run_owns_it(self):
        # The safety net must never race an update that is legitimately mid-flight:
        # while a run still owns the flag (active_run_token set), reconcile leaves it.
        state = DluxUpdateState.load()
        state.active_version = __version__
        state.active_run_token = "in-flight-token"
        state.save()
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.set_maintenance(True, token="in-flight-token")
            UpdateService(store=store).reconcile()
            self.assertTrue(
                store.maintenance_file.exists(),
                "reconcile must not lower a maintenance flag a run still owns",
            )

    def test_supervisor_bakes_version_from_running_code_manifest(self):
        # The supervisor must derive DLUX_BAKED_VERSION from dlux.__version__ (the
        # running code's manifest) so bind-mounted source checkouts — where the
        # installed-package metadata is absent or stale — bake the correct version.
        # importlib.metadata remains only as a fallback.
        from dlux.updater import supervisor as _supervisor_module

        source = Path(_supervisor_module.__file__).read_text(encoding="utf-8")
        self.assertIn("def baked_version", source)
        self.assertIn("from dlux import __version__", source)
        self.assertLess(
            source.index("from dlux import __version__"),
            source.index('importlib.metadata.version("django-lux")'),
        )


def _stage_release(store, version, *, manifest_version=None):
    package = store.release_path(version) / "dlux"
    package.mkdir(parents=True)
    (package / "release-manifest.json").write_text(
        json.dumps(release_manifest(manifest_version or version)), encoding="utf-8",
    )
    return package.parent


class ReconcileRecoveryTests(TestCase):
    """A lost or unreadable ``active.json`` is rebuilt from the runtime volume alone.

    ``worker`` has no internet and Composer stages every release, so reconcile
    either re-points to the recorded release still staged on the volume or
    reverts to the baked image. It never downloads, attests or pip-installs.
    """

    def setUp(self):
        self.attempts = []

        def refuse_connection(*args, **kwargs):
            self.attempts.append(("network", args))
            raise OSError("reconcile must not open a network connection")

        patcher = mock.patch("socket.create_connection", side_effect=refuse_connection)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _runner(self, *args, **kwargs):
        self.attempts.append(("subprocess", args))
        raise AssertionError("reconcile must not run a subprocess")

    def _service(self, store):
        return UpdateService(store=store, command_runner=self._runner)

    def _record(self, version, **fields):
        state = DluxUpdateState.load()
        state.active_version = version
        state.generation = 4
        for name, value in fields.items():
            setattr(state, name, value)
        state.save()
        return state

    def _store(self, temp_dir):
        store = RuntimeStore(temp_dir).ensure()
        store.set_generation(4)
        return store

    def _assert_repointed(self, store, service, reconciled, version):
        from dlux.updater.supervisor import resolve_release

        self.assertEqual(self.attempts, [])
        self.assertFalse(reconciled.degraded, reconciled.degraded_reason)
        self.assertFalse(store.degraded_file.exists())
        active = store.read_active(__version__)
        self.assertEqual((active["source"], active["version"]), ("volume", version))
        self.assertEqual(reconciled.active_version, version)
        self.assertEqual(
            resolve_release(store.root, __version__), store.release_path(version).resolve(),
            "the supervisor serves the re-pointed release",
        )
        # Processes that booted without a readable pointer run the baked image;
        # a new generation restarts them onto the release that is active again.
        self.assertEqual(store.read_generation(), 5)
        self.assertEqual(active["generation"], 5)
        self.assertEqual(reconciled.generation, 5)
        self.assertTrue(service.restart_worker)

    def _assert_reverted_to_baked(self, store, service, reconciled, recorded, baked=__version__):
        self.assertEqual(self.attempts, [])
        self.assertFalse(reconciled.degraded, reconciled.degraded_reason)
        self.assertFalse(store.degraded_file.exists())
        active = store.read_active(baked)
        self.assertEqual((active["source"], active["version"]), ("image", baked))
        self.assertEqual(reconciled.active_version, baked)
        self.assertEqual(reconciled.active_wheel_url, "")
        self.assertEqual(reconciled.active_wheel_sha256, "")
        self.assertIn(recorded, reconciled.latest_reason)
        self.assertIn("baked image", reconciled.latest_reason)
        self.assertEqual(store.read_generation(), 5)
        self.assertTrue(service.restart_worker)

    def test_lost_pointer_repoints_to_the_staged_recorded_release(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = self._store(temp_dir)
            _stage_release(store, NEWER_VERSION)
            self._record(NEWER_VERSION)
            service = self._service(store)
            reconciled = service.reconcile()
            self._assert_repointed(store, service, reconciled, NEWER_VERSION)

    def test_a_rollback_to_the_image_is_not_undone(self):
        """Composer's rollback to the baked package removes active.json and
        advances the generation. Found on testbed-dlux: reconcile read that as a
        lost pointer and re-activated the release the operator rolled back from."""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = self._store(temp_dir)
            _stage_release(store, NEWER_VERSION)
            self._record(NEWER_VERSION)
            store.set_generation(5)
            service = self._service(store)
            reconciled = service.reconcile()
            self.assertEqual(self.attempts, [])
            self.assertFalse(store.active_file.exists(), "the image activation stays pointer-less")
            active = store.read_active(__version__)
            self.assertEqual((active["source"], active["version"]), ("image", __version__))
            self.assertEqual(reconciled.active_version, __version__)
            self.assertEqual(store.read_generation(), 5)
            self.assertFalse(service.restart_worker)

    def test_unreadable_pointer_repoints_to_the_staged_recorded_release(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = self._store(temp_dir)
            _stage_release(store, NEWER_VERSION)
            store.active_file.write_text("{not json", encoding="utf-8")
            self._record(NEWER_VERSION)
            service = self._service(store)
            reconciled = service.reconcile()
            self._assert_repointed(store, service, reconciled, NEWER_VERSION)

    def test_a_non_object_pointer_repoints_to_the_staged_recorded_release(self):
        for content in ("null", "[]"):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as temp_dir:
                store = self._store(temp_dir)
                _stage_release(store, NEWER_VERSION)
                store.active_file.write_text(content, encoding="utf-8")
                self._record(NEWER_VERSION)
                service = self._service(store)
                reconciled = service.reconcile()
                self._assert_repointed(store, service, reconciled, NEWER_VERSION)

    def test_a_recorded_wheel_url_is_never_fetched_when_the_release_is_staged(self):
        # A state row written before 1.10.0 still names the wheel it came from.
        with tempfile.TemporaryDirectory() as temp_dir:
            store = self._store(temp_dir)
            _stage_release(store, NEWER_VERSION)
            self._record(
                NEWER_VERSION,
                active_wheel_url=f"https://files.pythonhosted.org/django_lux-{NEWER_VERSION}-py3-none-any.whl",
                active_wheel_sha256="a" * 64,
            )
            service = self._service(store)
            reconciled = service.reconcile()
            self._assert_repointed(store, service, reconciled, NEWER_VERSION)

    def test_a_recorded_wheel_url_is_never_fetched_when_the_volume_is_empty(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = self._store(temp_dir)
            self._record(
                NEWER_VERSION,
                active_wheel_url=f"https://files.pythonhosted.org/django_lux-{NEWER_VERSION}-py3-none-any.whl",
                active_wheel_sha256="a" * 64,
            )
            service = self._service(store)
            reconciled = service.reconcile()
            self._assert_reverted_to_baked(store, service, reconciled, NEWER_VERSION)
            self.assertIn("not staged", reconciled.latest_reason)
            with mock.patch.dict(os.environ, {"DLUX_UPDATE_RUNTIME_ROOT": temp_dir}):
                from dlux.updater.health import main as updater_health

                store.write_heartbeat()
                self.assertEqual(updater_health(), 0)

    def test_a_staged_release_that_fails_verification_reverts_to_baked(self):
        def wrong_version(store):
            _stage_release(store, NEWER_VERSION, manifest_version="1.0.0")

        def no_manifest(store):
            (store.release_path(NEWER_VERSION) / "dlux").mkdir(parents=True)

        def unreadable_manifest(store):
            package = store.release_path(NEWER_VERSION) / "dlux"
            package.mkdir(parents=True)
            (package / "release-manifest.json").write_text("{", encoding="utf-8")

        def outside_the_volume(store):
            outside = store.root.parent / f"{store.root.name}-outside" / NEWER_VERSION
            package = outside / "dlux"
            package.mkdir(parents=True)
            (package / "release-manifest.json").write_text(
                json.dumps(release_manifest(NEWER_VERSION)), encoding="utf-8",
            )
            store.release_path(NEWER_VERSION).symlink_to(outside, target_is_directory=True)

        cases = {
            "the manifest names another version": (wrong_version, "1.0.0"),
            "no manifest": (no_manifest, "manifest"),
            "an unreadable manifest": (unreadable_manifest, "manifest"),
            "a directory outside the volume": (outside_the_volume, "outside"),
        }
        for label, (stage, detail) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as temp_dir:
                self.attempts.clear()
                store = self._store(f"{temp_dir}/runtime")
                stage(store)
                self._record(NEWER_VERSION, latest_reason="")
                service = self._service(store)
                reconciled = service.reconcile()
                self._assert_reverted_to_baked(store, service, reconciled, NEWER_VERSION)
                self.assertIn(detail, reconciled.latest_reason)
                self.assertTrue(
                    os.path.lexists(store.release_path(NEWER_VERSION)),
                    "reconcile never removes a staged release",
                )

    def test_unreadable_pointer_never_repoints_to_a_release_the_image_supersedes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = self._store(temp_dir)
            _stage_release(store, "1.2.3")
            store.active_file.write_text("{not json", encoding="utf-8")
            self._record("1.2.3", baked_version="1.2.4")
            service = self._service(store)
            with mock.patch("dlux.updater.service.get_baked_version", return_value="1.2.4"):
                reconciled = service.reconcile()
            self._assert_reverted_to_baked(store, service, reconciled, "1.2.3", baked="1.2.4")

    def test_the_app_side_updater_has_no_fetch_or_install_helpers(self):
        from dlux.updater import manifest as manifest_module

        for name in ("download_wheel", "verify_pypi_attestation"):
            self.assertFalse(hasattr(manifest_module, name), name)
        self.assertFalse(hasattr(RuntimeStore, "install_wheel"))


class ManageRuntimeReleaseTests(TestCase):
    """Every management command — collectstatic above all — must import the same
    runtime-active DjangoLux release the web process serves templates from, no
    matter how manage.py is launched. Otherwise collectstatic writes one
    version's static against another version's templates (unstyled pages, dead
    JS). manage.py resolves the release itself, before Django loads."""

    def _project(self, temp_dir, *, source, version="9.9.9"):
        """Render manage.py + supervisor into a temp project with a fake release
        whose only content is a sentinel package, so an import proves which path
        was activated without needing Django installed into the release."""
        from dlux.scaffold import _render_template

        root = Path(temp_dir)
        # manage.py imports the supervisor from the installed dlux package
        # (dlux.updater.supervisor), so no project-local supervisor file is needed.
        (root / "manage.py").write_text(
            _render_template(
                "project/manage.py.tmpl",
                {"dlux_version": "0.0.0", "project_name": "demo", "generated_date": "2026-01-01",
                 "config_package": "config"},
            ),
            encoding="utf-8",
        )
        runtime = root / "runtime"
        release = runtime / "releases" / version
        (release / "sentinel_release_pkg").mkdir(parents=True)
        (release / "sentinel_release_pkg" / "__init__.py").write_text("MARKER = 'release'\n", encoding="utf-8")
        (runtime / "state").mkdir(parents=True)
        (runtime / "state" / "active.json").write_text(
            json.dumps({"version": version, "source": source, "generation": 0}), encoding="utf-8"
        )
        return root, runtime, release

    def _run(self, root, runtime):
        script = (
            "import manage; manage._activate_runtime_release()\n"
            "try:\n"
            "    import sentinel_release_pkg as p; print('RELEASE:' + p.__file__)\n"
            "except ImportError:\n"
            "    print('BAKED')\n"
        )
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(root),
            capture_output=True,
            text=True,
            env={**os.environ, "DLUX_UPDATE_RUNTIME_ROOT": str(runtime),
                 "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", "")]).rstrip(os.pathsep)},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return completed.stdout.strip()

    def test_volume_release_is_activated(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root, runtime, release = self._project(temp_dir, source="volume")
            output = self._run(root, runtime)
            self.assertTrue(output.startswith("RELEASE:"), output)
            self.assertIn(str(release), output)

    def test_image_source_uses_the_baked_package(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root, runtime, _ = self._project(temp_dir, source="image")
            self.assertEqual(self._run(root, runtime), "BAKED")

    def test_missing_runtime_state_falls_back_to_baked(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root, runtime, _ = self._project(temp_dir, source="volume")
            (runtime / "state" / "active.json").unlink()
            self.assertEqual(self._run(root, runtime), "BAKED")

    def test_manage_template_activates_before_importing_django(self):
        from dlux.scaffold import _render_template

        rendered = _render_template(
            "project/manage.py.tmpl",
            {"dlux_version": "1.0.0", "project_name": "demo", "generated_date": "2026-01-01",
             "config_package": "config"},
        )
        self.assertIn("_activate_runtime_release()", rendered)
        self.assertIn("from dlux.updater.supervisor import baked_version, resolve_release", rendered)
        # Resolution must precede the Django import, or the baked package is
        # already bound by the time the release is added to the path.
        self.assertLess(
            rendered.index("_activate_runtime_release()"),
            rendered.index("execute_from_command_line"),
        )


class AppVersionSourceTests(TestCase):
    """The Updates card must still report a version for a project that keeps its
    version only in release-manifest.json (no root VERSION file)."""

    def test_manifest_is_used_when_no_setting_or_version_file_exists(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "release-manifest.json").write_text(
                json.dumps({"schema_version": 1, "version": "0.1.3"}), encoding="utf-8"
            )
            with override_settings(BASE_DIR=root, DLUX_APP_VERSION=""):
                self.assertEqual(app_version(), "0.1.3")

    def test_version_file_still_wins_over_the_manifest(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            (root / "release-manifest.json").write_text(
                json.dumps({"schema_version": 1, "version": "0.1.3"}), encoding="utf-8"
            )
            with override_settings(BASE_DIR=root, DLUX_APP_VERSION=""):
                self.assertEqual(app_version(), "2.0.0")

    def test_explicit_setting_wins_over_both(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "VERSION").write_text("2.0.0\n", encoding="utf-8")
            with override_settings(BASE_DIR=root, DLUX_APP_VERSION="9.9.9"):
                self.assertEqual(app_version(), "9.9.9")

    def test_missing_everything_returns_empty(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with override_settings(BASE_DIR=Path(temp_dir), DLUX_APP_VERSION=""):
                self.assertEqual(app_version(), "")


class ImageAvailabilityMetadataTests(TestCase):
    @staticmethod
    def _write_availability(store, image):
        payload = {
            "available": True,
            "images": [{
                "image": "example/app:latest",
                "local_digest": "sha256:old",
                "remote_digest": "sha256:1234567890abcdef",
                "update_available": True,
                **image,
            }],
        }
        (store.state_dir / "image-available.json").write_text(
            json.dumps(payload), encoding="utf-8"
        )

    def test_manifest_version_and_notes_are_optional_display_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            self._write_availability(store, {
                "version": "1.4.12",
                "manifest": {
                    "schema_version": 1,
                    "version": "2026.7",
                    "summary": "Project release",
                    "highlights": ["New report", "Faster imports"],
                },
            })

            metadata = image_update_metadata(store)

        self.assertTrue(metadata["available"])
        self.assertEqual(metadata["target"], "v2026.7")
        self.assertEqual(metadata["runtime_target"], "v1.4.12")
        self.assertEqual(metadata["manifest"]["highlights"], ["New report", "Faster imports"])

    def test_manifest_baked_dlux_version_is_display_metadata(self):
        """The candidate image's baked DjangoLux version reaches the review dialog
        without disturbing the target the completion check compares against."""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            self._write_availability(store, {
                "version": "1.4.12",
                "manifest": {
                    "schema_version": 1,
                    "version": "0.1.2",
                    "baked_dlux_version": "1.5.3",
                },
            })

            metadata = image_update_metadata(store)

        self.assertEqual(metadata["manifest"]["baked_dlux_version"], "1.5.3")
        self.assertEqual(metadata["target"], "v0.1.2")
        self.assertEqual(metadata["runtime_target"], "v1.4.12")

    def test_manifest_without_baked_dlux_version_omits_it(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            self._write_availability(store, {
                "version": "1.4.12",
                "manifest": {"schema_version": 1, "version": "0.1.2"},
            })

            metadata = image_update_metadata(store)

        self.assertNotIn("baked_dlux_version", metadata["manifest"])

    def test_the_summary_says_why_the_registry_could_not_be_read(self):
        from dlux.updater import image_update

        class _NoHistory:
            class objects:
                @staticmethod
                def order_by(*_args):
                    return type("Rows", (), {"first": staticmethod(lambda: None)})()

        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            with mock.patch.object(image_update, "_image_model", return_value=_NoHistory), \
                    mock.patch.object(image_update, "app_version", return_value="1.0.0"):
                self._write_availability(store, {"remote_digest": None, "reason": "login-required"})
                unread = image_update.image_status_summary(store)
                self._write_availability(store, {"reason": "login-required"})
                read = image_update.image_status_summary(store)

        self.assertEqual(unread["remote_reason"], "login-required")
        self.assertEqual(read["remote_reason"], "", "a readable registry has no reason")

    def test_an_image_without_a_registry_digest_was_built_locally(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            self._write_availability(store, {"local_digest": None})
            local = image_update_metadata(store)
            self._write_availability(store, {})
            pulled = image_update_metadata(store)

        self.assertTrue(local["local_build"])
        self.assertFalse(pulled["local_build"])

    def test_invalid_manifest_falls_back_to_digest_and_labels_the_baked_dlux(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            self._write_availability(store, {
                "version": "1.4.12",
                "manifest": {"schema_version": 2, "version": "ignored"},
            })
            version_metadata = image_update_metadata(store)
            self._write_availability(store, {})
            digest_metadata = image_update_metadata(store)

        # The image `version` label is the baked DjangoLux version, never the target.
        self.assertEqual(version_metadata["target"], "sha256:1234567890ab")
        self.assertEqual(version_metadata["runtime_target"], "v1.4.12")
        self.assertEqual(version_metadata["baked_dlux"], "1.4.12")
        self.assertEqual(version_metadata["manifest"], {})
        self.assertEqual(digest_metadata["target"], "sha256:1234567890ab")
        self.assertEqual(digest_metadata["runtime_target"], "sha256:1234567890ab")


class ImageCandidateGateTests(SimpleTestCase):
    """An image that bakes an older DjangoLux than the active release.

    The active release lives on the runtime volume and is what the supervisor
    puts on PYTHONPATH, so an older image does not by itself force a downgrade.
    What decides it is the active release's own `image_baseline`.
    """

    def _state(self, active="1.8.11", baseline="1.2.7"):
        return SimpleNamespace(
            active_version=active,
            baked_version="1.8.6",
            active_manifest={"image_baseline": baseline} if baseline else {},
        )

    def _assess(self, baked, state):
        from dlux.updater.image_update import assess_image_candidate

        # active_runtime_version() reads the runtime volume; pin it to the state
        # row so these cases test the gate, not the volume.
        with mock.patch(
            "dlux.updater.image_update.active_runtime_version",
            return_value=state.active_version,
        ):
            return assess_image_candidate(baked, state)

    def test_an_older_image_keeps_the_active_release(self):
        verdict = self._assess("1.8.6", self._state())
        self.assertEqual(verdict["verdict"], "keep")
        self.assertIn("1.8.11", verdict["reason"])

    def test_an_image_below_the_baseline_is_refused(self):
        verdict = self._assess("1.2.6", self._state(baseline="1.2.7"))
        self.assertEqual(verdict["verdict"], "abort")
        self.assertIn("1.2.7", verdict["reason"])

    def test_a_newer_image_is_adopted(self):
        self.assertEqual(self._assess("1.9.0", self._state())["verdict"], "adopt")

    def test_an_equal_image_is_adopted(self):
        self.assertEqual(self._assess("1.8.11", self._state())["verdict"], "adopt")

    def test_no_baseline_means_only_the_versions_decide(self):
        self.assertEqual(self._assess("1.8.6", self._state(baseline=""))["verdict"], "keep")

    def test_an_unusable_label_falls_back_to_the_baked_release(self):
        # A gate that cannot read the label must not invent a verdict.
        self.assertEqual(self._assess("", self._state())["verdict"], "adopt")
        self.assertEqual(self._assess("not-a-version", self._state())["verdict"], "adopt")


class PlaceholderSecretKeyTests(SimpleTestCase):
    """A placeholder SECRET_KEY must not boot a non-DEBUG deployment.

    Both scaffold layers fall back silently, so a restart that loses the secrets
    file signs with a different key and logs every user out with nothing logged.
    """

    def _scope(self, **overrides):
        scope = {"DEBUG": False, "SECRET_KEY": "local_secret"}
        scope.update(overrides)
        return scope

    def _reject(self, scope):
        from dlux.utils.settings import _reject_placeholder_secret_key

        return _reject_placeholder_secret_key(scope)

    def test_a_placeholder_key_is_refused(self):
        from django.core.exceptions import ImproperlyConfigured

        for key in ("local_secret", "insecure-temporary-dev-only-key-change-me-now", "", "   "):
            with self.subTest(key=key), self.assertRaises(ImproperlyConfigured):
                self._reject(self._scope(SECRET_KEY=key))

    def test_a_real_key_passes(self):
        self.assertIsNone(self._reject(self._scope(SECRET_KEY="x" * 50)))

    def test_debug_is_never_blocked(self):
        self.assertIsNone(self._reject(self._scope(DEBUG=True)))

    def test_the_opt_out_is_honoured(self):
        self.assertIsNone(
            self._reject(self._scope(DLUX_ALLOW_INSECURE_SECRET_KEY=True))
        )


class ReconcileTriggerTests(SimpleTestCase):
    """`active_version` went stale after a runtime update.

    The re-reconcile trigger watched `baked_version`, but an inline or Composer
    update moves the active release and leaves the image alone — so the one
    event that changes what is running never refreshed the row.
    """

    def setUp(self):
        from dlux.updater import service

        self.service_module = service
        self._saved = (service._PROCESS_RECONCILED, service._RECONCILED_GENERATION)
        self.addCleanup(self._restore)

    def _restore(self):
        self.service_module._PROCESS_RECONCILED = self._saved[0]
        self.service_module._RECONCILED_GENERATION = self._saved[1]

    def _service(self, generation, pointer="1.8.6", exists=True):
        def read_active(baked):
            if pointer is None:
                raise UpdaterError("The active DjangoLux runtime state is invalid.")
            return {"version": pointer}

        return SimpleNamespace(
            store=SimpleNamespace(
                read_generation=lambda: generation,
                read_active=read_active,
                active_file=SimpleNamespace(exists=lambda: exists),
            ),
            reconcile=mock.Mock(return_value="state"),
            restart_worker=False,
        )

    def _run(self, generation, *, baked="1.8.6", recorded=None, pointer="1.8.6", exists=True, active=None):
        """`recorded` is the baked version in the state row; `baked` is the
        package actually installed. They differ only on a project-image swap.
        `pointer` is what active.json names (None when unreadable), `exists`
        whether the file is there, `active` the row's active version."""
        module = self.service_module
        service = self._service(generation, pointer, exists)
        with mock.patch.object(module, "get_baked_version", return_value=baked), \
                mock.patch.object(module, "_state_model") as state_model:
            state_model.return_value.objects.filter.return_value.values_list \
                .return_value.first.return_value = (baked if recorded is None else recorded, active or baked)
            module.reconcile_state_if_due(service)
        return service.reconcile.call_count

    def test_a_new_generation_reconciles_again(self):
        self.assertEqual(self._run(4), 1, "the first call must reconcile")
        # An update activated a new release: same image, new generation.
        self.assertEqual(self._run(5), 1, "a new generation must reconcile")

    def test_an_unchanged_generation_does_not_reconcile(self):
        self.assertEqual(self._run(4), 1)
        self.assertEqual(self._run(4), 0, "nothing changed; reconcile must be skipped")

    def test_a_new_baked_version_still_reconciles(self):
        self.assertEqual(self._run(4), 1)
        self.assertEqual(
            self._run(4, baked="1.9.0", recorded="1.8.6"), 1, "an image swap must reconcile"
        )

    def test_a_lost_pointer_reconciles_without_a_restart(self):
        """Found on testbed-dlux: an emptied active.json, or one naming a release
        that is not staged, changed neither the generation nor the baked version,
        so the running worker never rebuilt it."""
        self.assertEqual(self._run(4), 1)
        self.assertEqual(self._run(4, pointer=None), 1, "an unusable pointer must reconcile")
        self.assertEqual(self._run(4), 0, "once rebuilt, nothing is due")
        self.assertEqual(
            self._run(4, pointer=None, exists=False, active="1.9.0"), 1,
            "a missing pointer while a volume release is recorded must reconcile",
        )

    def test_no_pointer_on_an_image_stack_is_not_a_loss(self):
        """A stack that runs its baked package may never write active.json."""
        self.assertEqual(self._run(4), 1)
        self.assertEqual(self._run(4, pointer=None, exists=False), 0)
        self.assertEqual(self._run(4, pointer=None, exists=False, active=""), 0)

    def test_an_unreadable_generation_reconciles(self):
        # None must never compare equal to a recorded generation.
        self.assertEqual(self._run(4), 1)
        module = self.service_module
        service = self._service(4)
        service.store.read_generation = mock.Mock(side_effect=OSError("volume gone"))
        with mock.patch.object(module, "get_baked_version", return_value="1.8.6"), \
                mock.patch.object(module, "_state_model") as state_model:
            state_model.return_value.objects.filter.return_value.values_list \
                .return_value.first.return_value = ("1.8.6", "1.8.6")
            module.reconcile_state_if_due(service)
        self.assertEqual(service.reconcile.call_count, 1)


class ActiveRuntimeVersionTests(SimpleTestCase):
    """Anything reporting a version to an operator must read the runtime.

    Reporting `state.active_version` is what let one image-update run open
    claiming 1.7.0 and then correctly abort against 1.8.11.
    """

    def _state(self, active="1.7.0"):
        return SimpleNamespace(active_version=active, baked_version="1.8.6")

    def test_the_runtime_volume_wins_over_a_stale_row(self):
        from dlux.updater.service import active_runtime_version

        store = SimpleNamespace(read_active=lambda baked: {"version": "1.8.11"})
        self.assertEqual(active_runtime_version(self._state(), store=store), "1.8.11")

    def test_an_unreadable_volume_falls_back_to_the_running_release(self):
        from dlux.updater.service import active_runtime_version

        store = SimpleNamespace(read_active=mock.Mock(side_effect=OSError("no volume")))
        self.assertEqual(active_runtime_version(self._state(), store=store), __version__)

    def test_a_queued_image_update_records_the_live_version(self):
        # The regression itself: the run must not open on the cached column.
        from dlux.updater import image_update

        state = self._state()
        with mock.patch.object(image_update, "active_runtime_version", return_value="1.8.11") as live:
            self.assertEqual(live(state), "1.8.11")
        self.assertNotEqual(state.active_version, "1.8.11")


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class StackLayoutGateTests(TestCase):
    """A card image update across a stack-layout change.

    A 1.15 app on a schema-4 stack took the 1.16 image; the 1.16 updater lives
    only in `worker`, which that stack lacked, so the maintenance flag stayed up.
    """

    def setUp(self):
        DluxUpdateState.load()

    @staticmethod
    def _metadata(root, **image):
        ImageAvailabilityMetadataTests._write_availability(RuntimeStore(root).ensure(), image)
        return image_update_metadata(RuntimeStore(root))

    def test_an_image_needing_newer_stack_files_is_blocked(self):
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": "4"}):
            metadata = self._metadata(temp_dir, version="1.16.0")
        self.assertTrue(metadata["available"])
        self.assertEqual(metadata["blocked_code"], "stack_schema")
        self.assertEqual(metadata["blocked_params"], {"required": 5, "deployed": 4})

    def test_newer_project_files_do_not_hold_back_an_image_that_runs_here(self):
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": "5"}):
            metadata = self._metadata(temp_dir, version="1.18.0", stack_schema=6)
        self.assertEqual((metadata["blocked_code"], metadata["stack_schema_required"]), ("", 5))

    def test_the_label_counts_while_the_release_is_unknown(self):
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": "5"}):
            metadata = self._metadata(temp_dir, version="", stack_schema=6)
        self.assertEqual(metadata["blocked_params"], {"required": 6, "deployed": 5})

    def test_a_current_stack_is_not_blocked(self):
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": "5"}):
            metadata = self._metadata(temp_dir, version="1.17.1", stack_schema=5)
        self.assertEqual(metadata["blocked_code"], "")
        self.assertEqual(metadata["stack_schema_required"], 5)
        self.assertEqual(metadata["stack_schema_deployed"], 5)

    def test_an_older_image_on_an_old_stack_is_not_blocked(self):
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": "4"}):
            self.assertEqual(self._metadata(temp_dir, version="1.15.5")["blocked_code"], "")

    def test_an_unstamped_stack_is_unknown_not_old(self):
        environ = {key: value for key, value in os.environ.items() if key != "DLUX_STACK_SCHEMA"}
        with tempfile.TemporaryDirectory() as temp_dir, mock.patch.dict(os.environ, environ, clear=True):
            metadata = self._metadata(temp_dir, version="1.16.0")
        self.assertEqual(metadata["blocked_code"], "")
        self.assertIsNone(metadata["stack_schema_deployed"])

    def test_queueing_a_blocked_image_is_refused_with_composers_sentence(self):
        with tempfile.TemporaryDirectory() as temp_dir, override_settings(
            DLUX_UPDATE_RUNTIME_ROOT=temp_dir,
        ), mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": "4"}):
            UpdateAdmissionTests._write_availability(temp_dir)
            with self.assertRaises(UpdaterError) as caught:
                queue_image_update("image-admin")
        self.assertEqual(
            str(caught.exception),
            "This image needs stack schema 5; this deployment's stack files are schema 4. "
            "Run ./start.sh check --fix on the server first, then update.",
        )
        self.assertFalse(DluxImageUpdate.objects.exists())

    def test_the_card_words_the_block(self):
        root = Path(__file__).resolve().parents[1]
        template = options_page_source()
        script = (root / "static/dlux/system/js/updater.js").read_text(encoding="utf-8")
        self.assertIn("dlux_update_image_stack_schema", template)
        for name in ("labelImageStackSchema", "image_update_blocked_code", "stackBlockText(state)"):
            self.assertIn(name, script)

    def test_the_floor_table_knows_the_current_releases_floor(self):
        from dlux.contracts.stack import STACK_SCHEMA_FLOORS, required_stack_schema

        manifest = json.loads((Path(__file__).resolve().parents[1] / "release-manifest.json").read_text())
        floor = int(str(manifest["requires"]["stack_schema"]).lstrip(">="))
        self.assertEqual(max(schema for _first, schema in STACK_SCHEMA_FLOORS), floor,
                         "a release raising requires.stack_schema adds a STACK_SCHEMA_FLOORS entry")
        self.assertEqual(required_stack_schema(manifest["version"]), floor)
        self.assertIsNone(required_stack_schema("1.15.5"))
        self.assertIsNone(required_stack_schema("not-a-version", "x"))
        self.assertEqual(required_stack_schema("v1.16.0b1"), 5)
        self.assertEqual(required_stack_schema(None, "6"), 6)


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class UpdateAdmissionTests(TestCase):
    @staticmethod
    def _write_availability(root):
        store = RuntimeStore(root).ensure()
        (store.state_dir / "image-available.json").write_text(
            json.dumps({
                "available": True,
                "images": [{
                    "image": "example/app:latest",
                    "local_digest": "sha256:old",
                    "remote_digest": "sha256:new",
                    "update_available": True,
                    "version": "9.1.0",
                }],
            }),
            encoding="utf-8",
        )

    def setUp(self):
        DluxUpdateState.load()

    def test_image_update_rejects_an_active_inline_run(self):
        with tempfile.TemporaryDirectory() as temp_dir, override_settings(
            DLUX_UPDATE_RUNTIME_ROOT=temp_dir,
        ):
            self._write_availability(temp_dir)
            queue_run(DluxUpdateRun.ACTION_CHECK, "inline-admin")

            with self.assertRaisesRegex(UpdaterError, "inline DjangoLux update"):
                queue_image_update("image-admin")

        self.assertFalse(DluxImageUpdate.objects.exists())

    def test_inline_run_rejects_an_active_image_update(self):
        DluxImageUpdate.objects.create(requested_by_username="image-admin")

        with self.assertRaisesRegex(UpdaterError, "image update"):
            queue_run(DluxUpdateRun.ACTION_CHECK, "inline-admin")

        self.assertFalse(DluxUpdateRun.objects.exists())

    def test_second_image_update_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir, override_settings(
            DLUX_UPDATE_RUNTIME_ROOT=temp_dir,
        ):
            self._write_availability(temp_dir)
            first = queue_image_update("first-admin")

            with self.assertRaisesRegex(UpdaterError, "image update"):
                queue_image_update("second-admin")

        self.assertEqual(DluxImageUpdate.objects.get(), first)

    def test_terminal_image_update_does_not_block_inline_admission(self):
        DluxImageUpdate.objects.create(
            status=DluxImageUpdate.STATUS_COMPLETED,
            is_active=False,
            requested_by_username="image-admin",
        )

        run = queue_run(DluxUpdateRun.ACTION_CHECK, "inline-admin")

        self.assertTrue(run.is_active)

    def test_previous_release_insert_uses_agent_field_database_defaults(self):
        table = connection.ops.quote_name(DluxImageUpdate._meta.db_table)
        now = timezone.now()
        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                INSERT INTO {table} (
                    token, status, is_active, source_version, target_version,
                    requested_by_username, backup_mode, backup_token, progress_log,
                    error, created_at, handoff_at, completed_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    "legacy-image-token",
                    DluxImageUpdate.STATUS_PENDING,
                    True,
                    "1.4.15",
                    "1.5.0",
                    "legacy-admin",
                    DluxImageUpdate.BACKUP_DATA,
                    "",
                    "",
                    "",
                    now,
                    None,
                    None,
                ],
            )

        row = DluxImageUpdate.objects.get(token="legacy-image-token")
        self.assertIsNone(row.control_operation_id)
        self.assertEqual(row.request_source, "local")


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class UpdateAdmissionConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(
            DLUX_UPDATE_RUNTIME_ROOT=self.temp_dir.name,
        )
        self.settings_override.enable()
        DluxUpdateState.load()
        UpdateAdmissionTests._write_availability(self.temp_dir.name)

    def tearDown(self):
        self.settings_override.disable()
        self.temp_dir.cleanup()

    @staticmethod
    def _run_concurrently(*operations):
        barrier = threading.Barrier(len(operations))
        outcomes = []

        def submit(operation):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                operation()
                outcomes.append("accepted")
            except UpdaterError:
                outcomes.append("rejected")
            except Exception as exc:
                outcomes.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=submit, args=(operation,)) for operation in operations]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        return outcomes

    @skipUnlessDBFeature("has_select_for_update")
    def test_state_row_lock_serializes_two_image_requests(self):
        outcomes = self._run_concurrently(
            lambda: queue_image_update("first-admin"),
            lambda: queue_image_update("second-admin"),
        )

        self.assertCountEqual(outcomes, ["accepted", "rejected"])
        self.assertEqual(DluxImageUpdate.objects.count(), 1)

    @skipUnlessDBFeature("has_select_for_update")
    def test_state_row_lock_serializes_inline_and_image_requests(self):
        outcomes = self._run_concurrently(
            lambda: queue_run(DluxUpdateRun.ACTION_CHECK, "inline-admin"),
            lambda: queue_image_update("image-admin"),
        )

        self.assertCountEqual(outcomes, ["accepted", "rejected"])
        self.assertEqual(DluxUpdateRun.objects.count() + DluxImageUpdate.objects.count(), 1)


class ImageUpdateHandoffTests(TestCase):
    def _awaiting_row(self):
        return DluxImageUpdate.objects.create(
            status=DluxImageUpdate.STATUS_AWAITING_RECREATE,
            handoff_at=timezone.now() - timedelta(seconds=5),
            target_version="",
        )

    @staticmethod
    def _write_ack(store, row, exit_code, *, token=None):
        payload = {
            "token": token if token is not None else row.token,
            "exit_code": exit_code,
            "finished_at": timezone.now().isoformat(),
        }
        ack_path(store).write_text(json.dumps(payload) + "\n", encoding="utf-8")

    def test_failed_token_matched_ack_clears_maintenance_without_status_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            row = self._awaiting_row()
            store.set_maintenance(True, token=row.token)
            self._write_ack(store, row, 1)

            UpdateService(store=store)._finalize_image_update(row)

            row.refresh_from_db()
            self.assertEqual(row.status, row.STATUS_FAILED)
            self.assertFalse(row.is_active)
            self.assertIn("exited with status 1", row.error)
            self.assertFalse(store.maintenance_file.exists())
            self.assertEqual(read_composer_ack(store)["token"], row.token)

    def test_successful_token_matched_ack_completes_without_status_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            row = self._awaiting_row()
            store.set_maintenance(True, token=row.token)
            self._write_ack(store, row, 0)

            UpdateService(store=store)._finalize_image_update(row)

            row.refresh_from_db()
            self.assertEqual(row.status, row.STATUS_COMPLETED)
            self.assertFalse(row.is_active)
            self.assertFalse(store.maintenance_file.exists())

    def test_ack_for_an_older_request_cannot_finalize_current_handoff(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            row = self._awaiting_row()
            store.set_maintenance(True, token=row.token)
            self._write_ack(store, row, 1, token="older-request")

            UpdateService(store=store)._finalize_image_update(row)

            row.refresh_from_db()
            self.assertEqual(row.status, row.STATUS_AWAITING_RECREATE)
            self.assertTrue(row.is_active)
            self.assertTrue(store.maintenance_file.exists())

    def test_fresh_failed_status_clears_maintenance_with_detailed_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            row = self._awaiting_row()
            store.set_maintenance(True, token=row.token)
            status_path(store).write_text(
                json.dumps({
                    "status": "failed",
                    "updated_at": timezone.now().isoformat(),
                    "request_token": row.token,
                    "error": "Composer could not create its runtime override.",
                }) + "\n",
                encoding="utf-8",
            )

            UpdateService(store=store)._finalize_image_update(row)

            row.refresh_from_db()
            self.assertEqual(row.status, row.STATUS_FAILED)
            self.assertEqual(row.error, "Composer could not create its runtime override.")
            self.assertFalse(store.maintenance_file.exists())

    def test_undated_status_cannot_finalize_a_new_handoff(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            row = self._awaiting_row()
            store.set_maintenance(True, token=row.token)
            status_path(store).write_text(
                json.dumps({"status": "failed", "error": "stale failure"}) + "\n",
                encoding="utf-8",
            )

            UpdateService(store=store)._finalize_image_update(row)

            row.refresh_from_db()
            self.assertEqual(row.status, row.STATUS_AWAITING_RECREATE)
            self.assertTrue(row.is_active)
            self.assertTrue(store.maintenance_file.exists())

    def test_unacknowledged_handoff_fails_before_full_deploy_timeout(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            row = self._awaiting_row()
            row.handoff_at = timezone.now() - timedelta(seconds=121)
            row.save(update_fields=["handoff_at"])
            store.set_maintenance(True, token=row.token)

            UpdateService(store=store)._finalize_image_update(row)

            row.refresh_from_db()
            self.assertEqual(row.status, row.STATUS_FAILED)
            self.assertIn("did not acknowledge", row.error)
            self.assertFalse(store.maintenance_file.exists())


class AutoUpdateCheckSchedulingTests(TestCase):
    """The background daily check is driven both by the isolated worker loop and,
    reliably, by a Celery-beat task. Both funnel through queue_daily_check_if_due,
    which must gate on enablement, an in-flight run, and the persisted interval."""

    def setUp(self):
        DluxUpdateState.load()

    def _checks(self):
        return DluxUpdateRun.objects.filter(action=DluxUpdateRun.ACTION_CHECK)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=False)
    def test_disabled_never_queues(self):
        self.assertIsNone(queue_daily_check_if_due())
        self.assertEqual(self._checks().count(), 0)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
    def test_first_run_queues_a_check(self):
        run = queue_daily_check_if_due()
        self.assertIsNotNone(run)
        self.assertEqual(run.action, DluxUpdateRun.ACTION_CHECK)
        self.assertEqual(run.requested_by_username, "system")
        self.assertEqual(self._checks().count(), 1)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=True, DLUX_UPDATE_CHECK_INTERVAL=86400)
    def test_recent_check_is_not_re_queued(self):
        state = DluxUpdateState.load()
        state.last_checked_at = timezone.now() - timedelta(hours=1)
        state.save()
        self.assertIsNone(queue_daily_check_if_due())
        self.assertEqual(self._checks().count(), 0)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=True, DLUX_UPDATE_CHECK_INTERVAL=86400)
    def test_stale_check_is_re_queued(self):
        state = DluxUpdateState.load()
        state.last_checked_at = timezone.now() - timedelta(days=2)
        state.save()
        self.assertIsNotNone(queue_daily_check_if_due())
        self.assertEqual(self._checks().count(), 1)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
    def test_active_run_blocks_a_new_check(self):
        state = DluxUpdateState.load()
        state.active_run_token = "busy-token"
        state.save()
        self.assertIsNone(queue_daily_check_if_due())
        self.assertEqual(self._checks().count(), 0)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=True, DLUX_UPDATE_CHECK_INTERVAL=86400)
    def test_a_met_composer_floor_refusal_is_re_checked_at_once(self):
        """E31: the hourly task re-checks once the resident Composer meets the floor."""
        state = DluxUpdateState.load()
        state.last_checked_at = timezone.now() - timedelta(hours=1)
        state.last_check_error = "DjangoLux 1.17.0 requires Composer >=1.11.0b1; this deployment is running 1.10.3."
        state.save()
        with mock.patch("dlux.updater.ops.resident_composer_version", return_value="1.10.3"):
            self.assertIsNone(queue_daily_check_if_due())
        with mock.patch("dlux.updater.ops.resident_composer_version", return_value="1.11.0b1"):
            self.assertIsNotNone(queue_daily_check_if_due())
        self.assertEqual(self._checks().count(), 1)

    def test_the_schedule_registers_the_update_check(self):
        from dlux.utils.settings import dlux_settings

        scope = {}
        dlux_settings(scope)
        entry = scope["DLUX_TASK_SCHEDULE"]["dlux-update-check"]
        self.assertEqual(entry["task"], "dlux.tasks.dlux_update_check")
        self.assertGreater(entry["schedule"], 0)

    @override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
    def test_the_scheduled_task_enqueues_a_check(self):
        from dlux.jobs import dlux_update_check

        dlux_update_check.call()
        self.assertEqual(self._checks().count(), 1)


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class UpdaterApiTests(TestCase):
    def setUp(self):
        self.password = "super-password-123"
        self.user = get_user_model().objects.create_superuser(
            username="updater-admin", email="admin@example.com", password=self.password,
        )
        self.client = Client()
        self.client.login(username=self.user.username, password=self.password)
        system_settings = SystemSettings.load()
        system_settings.is_configured = True
        system_settings.save()
        DluxUpdateState.load()

    def test_previous_apply_failure_flags_failed_version_until_it_succeeds(self):
        from dlux.updater.service import previous_apply_failure
        Run = DluxUpdateRun
        self.assertIsNone(previous_apply_failure("1.4.7"))
        Run.objects.create(
            action=Run.ACTION_APPLY, target_version="1.4.7",
            status=Run.STATUS_ROLLED_BACK, error="health check failed",
        )
        failure = previous_apply_failure("1.4.7")
        self.assertIsNotNone(failure)
        self.assertEqual(failure["version"], "1.4.7")
        self.assertEqual(failure["status"], "rolled_back")
        self.assertIn("health check", failure["error"])
        # A later successful apply of the same version clears the warning.
        Run.objects.create(action=Run.ACTION_APPLY, target_version="1.4.7", status=Run.STATUS_COMPLETED)
        self.assertIsNone(previous_apply_failure("1.4.7"))
        # An unrelated version is unaffected.
        self.assertIsNone(previous_apply_failure("1.4.9"))

    def test_a_failed_pre_update_backup_does_not_flag_the_release(self):
        # R2-103: the release was never tried, so no "already failed to install".
        from dlux.updater import UpdaterError
        from dlux.updater.runtime import RuntimeStore
        from dlux.updater.service import UpdateService, previous_apply_failure

        Run = DluxUpdateRun
        with tempfile.TemporaryDirectory() as temp_dir:
            service = UpdateService(store=RuntimeStore(temp_dir).ensure())
            backing_up = Run.objects.create(
                action=Run.ACTION_APPLY, target_version="1.4.7", status=Run.STATUS_BACKING_UP,
            )
            service._handle_failure(backing_up, UpdaterError("The required pre-update system backup failed."))
            backing_up.refresh_from_db()
            self.assertEqual(backing_up.status, Run.STATUS_FAILED)
            self.assertEqual(backing_up.report["failed_stage"], Run.STATUS_BACKING_UP)
            self.assertIsNone(previous_apply_failure("1.4.7"))
            applying = Run.objects.create(
                action=Run.ACTION_APPLY, target_version="1.4.7", status=Run.STATUS_APPLYING,
            )
            service._handle_failure(applying, UpdaterError("Composer refused the release."))
            self.assertEqual(previous_apply_failure("1.4.7")["status"], Run.STATUS_FAILED)

    def test_an_update_whose_worker_died_before_the_install_does_not_flag_the_release(self):
        from dlux.updater.runtime import RuntimeStore
        from dlux.updater.service import UpdateService, previous_apply_failure

        Run = DluxUpdateRun
        with tempfile.TemporaryDirectory() as temp_dir:
            service = UpdateService(store=RuntimeStore(temp_dir).ensure())
            for stage in (Run.STATUS_DOWNLOADING, Run.STATUS_BACKING_UP):
                run = Run.objects.create(action=Run.ACTION_APPLY, target_version="1.4.7", status=stage)
                DluxUpdateState.objects.update(active_run_token=run.token)
                service.recover_interrupted_run()
                run.refresh_from_db()
                self.assertEqual((run.status, run.report["failed_stage"]), (Run.STATUS_FAILED, stage))
                self.assertIsNone(previous_apply_failure("1.4.7"))
            run = Run.objects.create(action=Run.ACTION_APPLY, target_version="1.4.7", status=Run.STATUS_MIGRATING)
            DluxUpdateState.objects.update(active_run_token=run.token)
            service.recover_interrupted_run()
            self.assertEqual(previous_apply_failure("1.4.7")["status"], Run.STATUS_FAILED)

    def test_state_endpoint_surfaces_latest_version_failure(self):
        state = DluxUpdateState.load()
        state.latest_version = "1.4.7"
        state.save()
        DluxUpdateRun.objects.create(
            action=DluxUpdateRun.ACTION_APPLY, target_version="1.4.7",
            status=DluxUpdateRun.STATUS_ROLLED_BACK, error="health check failed",
        )
        response = self.client.get(reverse("dlux_update_state"))
        self.assertEqual(response.status_code, 200)
        failure = json.loads(response.content)["state"]["latest_version_failure"]
        self.assertIsNotNone(failure)
        self.assertEqual(failure["version"], "1.4.7")

    @mock.patch("dlux.views.updater.image_update_metadata")
    def test_state_endpoint_surfaces_optional_project_image_manifest(self, metadata):
        metadata.return_value = {
            "available": True,
            "target": "v2026.7",
            "runtime_target": "v1.4.12",
            "reason": "A new application image is available.",
            "manifest": {
                "schema_version": 1,
                "version": "2026.7",
                "highlights": ["New report"],
            },
        }

        response = self.client.get(reverse("dlux_update_state"))

        self.assertEqual(response.status_code, 200)
        state = response.json()["state"]
        self.assertEqual(state["image_update_target"], "v2026.7")
        self.assertEqual(state["image_update_manifest"]["highlights"], ["New report"])

    def test_skip_endpoint_adds_removes_and_clears_offered_latest(self):
        state = DluxUpdateState.load()
        state.active_version = "1.4.6"
        state.latest_version = "1.4.7"
        state.latest_compatible = True
        state.save()
        # Skip the currently-offered version.
        resp = self.client.post(reverse("dlux_update_skip"), {"version": "1.4.7"})
        self.assertEqual(resp.status_code, 200)
        body = json.loads(resp.content)["state"]
        self.assertEqual(body["skipped_versions"], ["1.4.7"])
        self.assertEqual(body["latest_version"], "1.4.6")  # no longer offered
        self.assertFalse(body["latest_compatible"])
        # Un-skip.
        resp = self.client.post(reverse("dlux_update_skip"), {"version": "1.4.7", "unskip": "true"})
        self.assertEqual(json.loads(resp.content)["state"]["skipped_versions"], [])

    def test_a_skipped_release_keeps_its_date_and_the_notes_it_was_offered_with(self):
        state = DluxUpdateState.load()
        state.active_version = "1.4.6"
        state.latest_version = "1.4.7"
        state.latest_manifest = {
            "summary": "Offered", "highlights": ["One", "Two"],
            "release_url": "https://github.com/debeski/django-lux/releases/tag/v1.4.7",
        }
        state.save()
        body = json.loads(self.client.post(reverse("dlux_update_skip"), {"version": "1.4.7"}).content)["state"]
        kept = body["skipped_releases"]["1.4.7"]
        self.assertTrue(kept["skipped_at"])
        self.assertEqual(kept["notes"]["highlights"], ["One", "Two"])
        self.assertEqual(kept["notes"]["release_url"], "https://github.com/debeski/django-lux/releases/tag/v1.4.7")
        self.assertEqual(body["latest_manifest"], {}, "the offer itself is still withdrawn")
        # A version skipped by number alone keeps a date and no notes.
        body = json.loads(self.client.post(reverse("dlux_update_skip"), {"version": "1.4.9"}).content)["state"]
        self.assertEqual(body["skipped_releases"]["1.4.9"]["notes"], {})
        # Un-skipping forgets it; skipping again records it afresh.
        body = json.loads(self.client.post(reverse("dlux_update_skip"), {"version": "1.4.7", "unskip": "true"}).content)["state"]
        self.assertNotIn("1.4.7", body["skipped_releases"])
        self.assertNotIn("1.4.7", DluxUpdateState.load().skipped_releases)

    def test_skip_records_older_releases_wrote_still_show(self):
        state = DluxUpdateState.load()
        state.skipped_versions = ["1.4.8"]
        state.skipped_releases = None
        state.save()
        body = self.client.get(reverse("dlux_update_state")).json()["state"]
        self.assertEqual(body["skipped_releases"], {"1.4.8": {"skipped_at": "", "notes": {}}})

    def test_skip_endpoint_requires_superuser(self):
        other = get_user_model().objects.create_user(username="plain", password="pw12345678")
        client = Client()
        client.force_login(other)
        self.assertEqual(
            client.post(reverse("dlux_update_skip"), {"version": "1.4.7"}).status_code, 403
        )

    def test_runtime_health_requires_internal_probe_and_reports_version(self):
        self.assertEqual(Client().get(reverse("dlux_update_runtime_health")).status_code, 404)
        from django.conf import settings

        response = Client().get(
            reverse("dlux_update_runtime_health"),
            HTTP_X_DLUX_UPDATER_PROBE=runtime_probe_token(settings.SECRET_KEY),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], __version__)

    def test_mutations_are_superuser_only_and_csrf_protected(self):
        regular = get_user_model().objects.create_user(username="regular", password="regular-pass-123")
        other = Client()
        other.login(username=regular.username, password="regular-pass-123")
        self.assertEqual(other.post(reverse("dlux_update_check")).status_code, 403)

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.login(username=self.user.username, password=self.password)
        self.assertEqual(csrf_client.post(reverse("dlux_update_check")).status_code, 403)

    def test_manual_check_is_queued_and_recent_result_is_cached(self):
        response = self.client.post(reverse("dlux_update_check"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["run"]["action"], "check")
        self.assertTrue(ActivityLog.objects.filter(action="DLUX_UPDATE_CHECK").exists())
        run = DluxUpdateRun.objects.get(token=response.json()["run"]["token"])
        run.finish(run.STATUS_COMPLETED)
        run.save()
        state = DluxUpdateState.load()
        state.active_run_token = ""
        state.last_checked_at = timezone.now()
        state.save()
        cached = self.client.post(reverse("dlux_update_check"))
        self.assertTrue(cached.json()["cached"])
        self.assertIsNone(cached.json()["run"])

    def test_a_manual_check_joins_one_already_running(self):
        # The worker starts its own check after a channel switch.
        from dlux.updater.service import queue_run

        own = queue_run(DluxUpdateRun.ACTION_CHECK, username="system")
        joined = self.client.post(reverse("dlux_update_check"))
        self.assertEqual(joined.status_code, 200)
        self.assertEqual(joined.json()["run"]["token"], own.token)
        self.assertIn(own.token, joined.json()["run_url"])
        self.assertEqual(DluxUpdateRun.objects.count(), 1)

        DluxUpdateRun.objects.filter(pk=own.pk).update(action=DluxUpdateRun.ACTION_APPLY)
        refused = self.client.post(reverse("dlux_update_check"))
        self.assertEqual(refused.status_code, 409, "a check must not pass off an update as its own run")

    def test_the_card_can_read_the_installed_releases_own_notes(self):
        # The review modal describes the release you have NOT installed. What
        # the running version said about itself is a different question, and the
        # DjangoLux row answers it — when there is an answer.
        from dlux.updater.service import get_ui_state

        state = DluxUpdateState.load()
        self.assertEqual(get_ui_state()["active_manifest"], {},
                         "nothing is recorded until reconcile reads the release, and the row offers nothing")
        state.active_manifest = release_manifest(version="1.9.3", highlights=["Rows, not buttons"])
        state.save()
        manifest = get_ui_state()["active_manifest"]
        self.assertEqual(manifest["version"], "1.9.3")
        self.assertEqual(manifest["highlights"], ["Rows, not buttons"])
        self.assertTrue(manifest["release_url"].startswith("https://"))

    def test_a_queued_run_answers_with_everything_the_card_renders(self):
        # The card renders from this response. When it carried the bare updater
        # state, starting a DjangoLux check blanked the image row's pending
        # update and put a green tick in its place until the next poll — an
        # "up to date" the deployment had not earned.
        with mock.patch("dlux.views.updater.image_update_metadata", return_value={
            "available": True, "target": "1.4.0", "reason": "newer image published", "manifest": {},
        }):
            queued = self.client.post(reverse("dlux_update_check")).json()["state"]
            live = self.client.get(reverse("dlux_update_state")).json()["state"]
        self.assertTrue(queued["image_update_available"], "a pending image update must survive a check")
        self.assertEqual(queued["image_update_target"], "1.4.0")
        self.assertIn("image", queued)
        self.assertEqual(queued["image"], live["image"])

    def test_apply_and_rollback_require_current_password(self):
        state = DluxUpdateState.load()
        state.latest_version = "1.2.3"
        state.latest_compatible = True
        state.previous_version = "1.2.1"
        state.save()
        bad = self.client.post(
            reverse("dlux_update_apply"),
            {"current_password": "wrong"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(bad.status_code, 400)
        good = self.client.post(
            reverse("dlux_update_apply"),
            {"current_password": self.password},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(good.status_code, 200)
        self.assertEqual(good.json()["run"]["target_version"], "1.2.3")

    def test_the_answers_say_when_no_task_worker_runs(self):
        from dlux.models import DluxTaskWorker

        run = DluxUpdateRun.objects.create(action=DluxUpdateRun.ACTION_APPLY, status=DluxUpdateRun.STATUS_BACKING_UP)

        def said():
            return {
                self.client.get(reverse("dlux_update_state")).json()["state"]["worker_stopped"],
                self.client.get(reverse("dlux_update_run", args=[run.token])).json()["worker_stopped"],
            }

        now = timezone.now()
        DluxUpdateState.load()
        DluxUpdateState.objects.update(worker_seen_at=now)
        self.assertEqual(said(), {False}, "Composer restarts the worker during an update")
        DluxUpdateState.objects.update(worker_seen_at=now - timedelta(hours=1))
        self.assertEqual(said(), {True})
        DluxTaskWorker.objects.create(id="busy", heartbeat_at=now)
        self.assertEqual(said(), {False}, "a long backup keeps the worker from reporting, not from running")

    def test_a_refusal_beside_a_running_operation_is_in_the_language_of_the_page(self):
        from dlux.translations.strings import DLUX_STRINGS

        DluxUpdateState.load()
        DluxUpdateState.objects.update(latest_version="1.2.3", latest_compatible=True, previous_version="1.2.1")
        queue_run(DluxUpdateRun.ACTION_APPLY, "somebody")
        for language in ("en", "ar"):
            self.user.profile.preferences = {"language": language}
            self.user.profile.save()
            for name in ("dlux_update_apply", "dlux_update_rollback", "dlux_update_check"):
                with self.subTest(language=language, name=name):
                    answer = self.client.post(reverse(name), {"current_password": self.password},
                                              HTTP_X_REQUESTED_WITH="XMLHttpRequest")
                    self.assertEqual((answer.status_code, answer.json()["error"]),
                                     (409, DLUX_STRINGS[language]["dlux_update_already_running"]))

    def test_singleton_lock_serializes_operations(self):
        queue_run(DluxUpdateRun.ACTION_CHECK, self.user.username)
        with self.assertRaises(UpdaterError):
            queue_run(DluxUpdateRun.ACTION_CHECK, self.user.username)

    def test_the_card_marks_a_degraded_runtime_with_its_reason(self):
        """N-3: the state API said degraded; nothing on the card did (log 30)."""
        import re

        def note(response):
            html = response.content.decode()
            match = re.search(r"<div [^>]*data-dlux-update-degraded[ >][^>]*>(.*?)</div>", html, re.S)
            self.assertIsNotNone(match, "the card has the degraded note")
            return match.group(0)

        healthy = note(self.client.get(reverse("options_view")))
        self.assertIn(" hidden", healthy.split(">", 1)[0])
        reason = "Image below the release floor: DjangoLux 1.17.99 needs a project image with DjangoLux 1.17.99."
        state = DluxUpdateState.load()
        state.degraded = True
        state.degraded_reason = reason
        state.save()
        self.assertEqual(self.client.get(reverse("dlux_update_state")).json()["state"]["degraded_reason"], reason)
        degraded = note(self.client.get(reverse("options_view")))
        self.assertNotIn(" hidden", degraded.split(">", 1)[0])
        self.assertIn("DjangoLux is degraded.", degraded)
        self.assertIn(reason, degraded)
        self.assertIn('dir="auto" data-dlux-update-degraded-reason', degraded)
        self.assertNotIn("style=", degraded)
        script = (Path(__file__).resolve().parents[1] / "static/dlux/system/js/updater.js").read_text(encoding="utf-8")
        for name in ("state.degraded_reason", "data-dlux-update-degraded-reason", "degradedNote.hidden = !state.degraded"):
            self.assertIn(name, script)

    def test_system_info_renders_superuser_controls_and_global_staff_read_only_state(self):
        response = self.client.get(reverse("options_view"))
        self.assertContains(response, "data-dlux-updater")
        self.assertContains(response, "data-dlux-update-check>")
        self.assertContains(response, "data-dlux-update-recheck")
        self.assertContains(response, "Re-check for newer release")
        self.assertContains(response, "dluxUpdateReviewModal")
        self.assertContains(response, "data-dlux-update-progress-panel")
        self.assertContains(response, 'name="current_password" autocomplete="off"')

        global_staff = get_user_model().objects.create_user(
            username="global-updater-reader",
            password="global-reader-pass-123",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type=ContentType.objects.get(app_label="dlux", model="profile"),
            codename="manage_scopes",
        )
        global_staff.user_permissions.add(permission)
        staff_client = Client()
        staff_client.login(username=global_staff.username, password="global-reader-pass-123")
        state_response = staff_client.get(reverse("dlux_update_state"))
        self.assertEqual(state_response.status_code, 200)
        self.assertFalse(state_response.json()["state"]["can_manage"])
        options_response = staff_client.get(reverse("options_view"))
        self.assertContains(options_response, "data-dlux-updater")
        self.assertNotContains(options_response, "data-dlux-update-check>")
        self.assertNotContains(options_response, "data-dlux-update-recheck")
        script = Path(__file__).resolve().parents[1] / "static" / "dlux" / "system" / "js" / "updater.js"
        contents = script.read_text(encoding="utf-8")
        self.assertIn("if (payload.state?.can_manage)", contents)
        self.assertIn("pollReadOnlyState", contents)
        self.assertIn("const PROGRESS", contents)
        self.assertIn("showProgress(run)", contents)
        self.assertIn("run.token === trackedRunToken", contents)
        self.assertIn("modalRecheckButton", contents)
        self.assertIn("reopenReviewAfterCheck", contents)
        self.assertIn("state.image_update_manifest || null", contents)
        self.assertIn("allowSummaryFallback", contents)
        # The Check button spins via the shared loading-button helper and a
        # successful run shows a green "Finish" affordance (the old misleading
        # "Update completed" root-status line was removed).
        self.assertIn("startCheckSpinner(button)", contents)
        self.assertIn("root.dataset.labelFinish", contents)
        self.assertNotIn("setRootStatus(message, 5000)", contents)
        self.assertNotIn("modal.hide()", contents)

    # Exercises the in-container PyPI check, kept until 1.10.0; the 1.8.0 default
    # reads what Composer published instead.
    def _publish_availability(self, store, payload):
        from dlux.updater import package_request

        package_request.availability_path(store).write_text(
            json.dumps(payload), encoding="utf-8")

    def _run_composer_check(self, payload=None):
        """Drain one CHECK run on the 1.8.0 default path."""
        run = queue_run(DluxUpdateRun.ACTION_CHECK, self.user.username)
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            if payload is not None:
                self._publish_availability(store, payload)
            service = UpdateService(store=store)
            service.process_next()
            # Composer's side: re-check, publish, acknowledge the request.
            check_policy.ack_path(store).write_text(json.dumps({"token": run.token}), encoding="utf-8")
            service.tick_check_request()
        run.refresh_from_db()
        return run, DluxUpdateState.load()

    def test_the_default_check_reaches_no_network_at_all(self):
        """1.8.0 reads Composer's report; PyPI is Composer's problem now."""
        with mock.patch("urllib.request.urlopen") as urlopen:
            run, _state = self._run_composer_check({
                "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
            })

        urlopen.assert_not_called()
        self.assertEqual(run.status, run.STATUS_COMPLETED)

    def test_an_available_inline_safe_release_is_offered(self):
        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
        })

        self.assertEqual(state.latest_version, NEWER_VERSION)
        self.assertTrue(state.latest_compatible)
        self.assertEqual(state.last_check_error, "")

    def _release_url(self, version):
        return f"https://github.com/debeski/django-lux/releases/tag/v{version}"

    def test_the_offered_release_carries_its_own_notes(self):
        """The review dialog read `latest_manifest`, which nothing on the
        Composer path ever wrote: every offer said only "Bug fixes and
        improvements". Composer reads the notes from the verified wheel and
        publishes them beside the version."""
        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
            "display": {
                "summary": "Patch beta: forms save once.",
                "highlights": ["Save changes submits the form once.", "  ", "The PDF viewer downloads once."],
                "release_url": self._release_url(NEWER_VERSION),
            },
        })

        self.assertEqual(state.latest_manifest, {
            "version": NEWER_VERSION,
            "summary": "Patch beta: forms save once.",
            "highlights": ["Save changes submits the form once.", "The PDF viewer downloads once."],
            "release_url": self._release_url(NEWER_VERSION),
        })
        self.assertEqual(get_ui_state()["latest_manifest"]["summary"], "Patch beta: forms save once.")

    def test_notes_inside_a_published_manifest_are_read_too(self):
        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
            "manifest": {
                "schema_version": 2, "version": NEWER_VERSION,
                "display": {"summary": "From the manifest.", "highlights": ["One."], "release_url": ""},
            },
        })

        self.assertEqual(state.latest_manifest["summary"], "From the manifest.")
        self.assertEqual(state.latest_manifest["highlights"], ["One."])
        self.assertEqual(state.latest_manifest["release_url"], "")

    def test_notes_are_published_data_and_kept_within_bounds(self):
        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
            "display": {
                "summary": "s" * 5000,
                "highlights": [f"item {index} " + "x" * 400 for index in range(20)],
                "release_url": "https://evil.example/releases/tag/v" + NEWER_VERSION,
            },
        })

        notes = state.latest_manifest
        self.assertEqual(len(notes["summary"]), 1000)
        self.assertEqual(len(notes["highlights"]), 8)
        self.assertTrue(all(len(item) <= 160 for item in notes["highlights"]))
        self.assertEqual(notes["release_url"], "", "only the release's own GitHub page may be linked")

    def test_notes_for_another_version_are_not_shown_as_this_ones(self):
        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
            "manifest": {"version": "0.0.1", "display": {"summary": "Old notes."}},
        })

        self.assertEqual(state.latest_manifest, {})

    def test_a_report_without_notes_clears_the_previous_offer_notes(self):
        state = DluxUpdateState.load()
        state.latest_manifest = {"version": "0.0.2", "summary": "Stale notes."}
        state.save()

        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
        })

        self.assertEqual(state.latest_manifest, {})

    def test_nothing_published_is_reported_as_unknown_not_up_to_date(self):
        """The dangerous failure: silently telling an operator they are current."""
        _run, state = self._run_composer_check(None)

        self.assertFalse(state.latest_compatible)
        self.assertIn("has not reported", state.last_check_error)
        self.assertIsNotNone(state.last_checked_at)

    def test_a_composer_side_failure_surfaces_as_a_check_error(self):
        _run, state = self._run_composer_check({
            "available": False, "version": "", "inline_safe": False,
            "error": "The wheel's PyPI Trusted Publisher attestation is invalid.",
        })

        self.assertFalse(state.latest_compatible)
        self.assertIn("attestation is invalid", state.last_check_error)

    FLOOR_ERROR = "DjangoLux 1.17.0 requires Composer >=1.11.0b1; this deployment is running 1.10.3."

    def test_a_composer_floor_refusal_is_sent_as_a_code_and_its_values(self):
        """E31: the card words it in the reader's language."""
        from dlux.updater.service import get_ui_state

        self._run_composer_check({"available": False, "version": "", "inline_safe": False,
                                  "error": self.FLOOR_ERROR})
        with mock.patch("dlux.updater.ops.resident_composer_version", return_value="1.10.3"):
            ui = get_ui_state()
        self.assertEqual(ui["last_check_error"], self.FLOOR_ERROR)
        self.assertEqual(ui["last_check_error_code"], "composer_floor")
        self.assertEqual(ui["last_check_error_params"],
                         {"release": "1.17.0", "requires": "1.11.0b1", "running": "1.10.3"})

    def test_a_composer_floor_refusal_goes_once_the_resident_composer_meets_it(self):
        """E31: after ``update self`` the stale English error stayed for a day."""
        from dlux.updater.service import get_ui_state

        self._run_composer_check({"available": False, "version": "", "inline_safe": False,
                                  "error": self.FLOOR_ERROR})
        with mock.patch("dlux.updater.ops.resident_composer_version", return_value="1.11.0"):
            ui = get_ui_state()
        self.assertEqual(ui["last_check_error"], "")
        self.assertEqual(ui["last_check_error_code"], "")
        self.assertEqual(DluxUpdateState.load().last_check_error, self.FLOOR_ERROR, "kept until the re-check")

    def test_composer_error_fields_win_over_its_wording(self):
        _run, state = self._run_composer_check({
            "available": False, "version": "", "inline_safe": False,
            "error": "Some other wording.",
            "error_code": "composer_floor",
            "error_params": {"release": "1.17.1", "requires": ">=1.12.1b1", "running": "1.12.0"},
        })
        self.assertTrue(state.last_check_error.startswith(
            "DjangoLux 1.17.1 requires Composer >=1.12.1b1; this deployment is running 1.12.0."))
        self.assertIn("Some other wording.", state.last_check_error)

    def test_other_check_errors_carry_no_code(self):
        from dlux.updater.service import get_ui_state

        self._run_composer_check({"available": False, "version": "", "inline_safe": False,
                                  "error": "The wheel's PyPI Trusted Publisher attestation is invalid."})
        ui = get_ui_state()
        self.assertEqual(ui["last_check_error_code"], "")
        self.assertIn("attestation is invalid", ui["last_check_error"])

    def test_a_release_needing_an_image_rebuild_is_not_offered_inline(self):
        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": False,
            "reason": f"DjangoLux {NEWER_VERSION} requires a project image rebuild.",
        })

        self.assertEqual(state.latest_version, NEWER_VERSION)
        self.assertFalse(state.latest_compatible)
        self.assertIn("image rebuild", state.latest_reason)

    def test_a_skipped_version_is_not_offered_again(self):
        state = DluxUpdateState.load()
        state.skipped_versions = [NEWER_VERSION]
        state.save()

        _run, state = self._run_composer_check({
            "available": True, "version": NEWER_VERSION, "inline_safe": True, "reason": "",
        })

        self.assertFalse(state.latest_compatible)
        self.assertIn("skipped", state.latest_reason)

    def test_an_older_published_version_leaves_the_deployment_up_to_date(self):
        _run, state = self._run_composer_check({
            "available": True, "version": "0.0.1", "inline_safe": True, "reason": "",
        })

        self.assertFalse(state.latest_compatible)
        self.assertIn("up to date", state.latest_reason)

    def test_queueing_is_refused_when_the_runtime_volume_is_unusable(self):
        """Otherwise the run sits at 'queued' forever — nothing can drain it."""
        import os
        import stat

        if os.geteuid() == 0:
            self.skipTest("root can write anywhere; the probe cannot be exercised")
        with tempfile.TemporaryDirectory() as temp_dir:
            locked = Path(temp_dir) / "locked"
            locked.mkdir()
            os.chmod(locked, stat.S_IRUSR | stat.S_IXUSR)
            try:
                with override_settings(DLUX_UPDATE_RUNTIME_ROOT=str(locked / "runtime")):
                    with self.assertRaisesRegex(UpdaterError, "not writable"):
                        queue_run(DluxUpdateRun.ACTION_CHECK, self.user.username)
            finally:
                # Restore before TemporaryDirectory tries to remove the tree.
                os.chmod(locked, 0o700)

            self.assertEqual(DluxUpdateRun.objects.count(), 0)

    def test_status_contract_contains_full_apply_pipeline(self):
        expected = [
            "queued", "downloading", "verifying", "staging", "preflight", "backing_up",
            "maintenance", "migrating", "collecting_static", "switching", "restarting",
            "verifying_health", "completed", "failed", "rolled_back",
        ]
        available = {value for value, _label in DluxUpdateRun.STATUS_CHOICES}
        self.assertTrue(set(expected).issubset(available))

    # Exercises the in-container executor, kept until 1.10.0 behind this setting;
    # the 1.8.0 default hands the operation to Composer instead.
    # Exercises the in-container executor, kept until 1.10.0 behind this setting;
    # the 1.8.0 default hands the operation to Composer instead.
    # Exercises the in-container executor, kept until 1.10.0 behind this setting;
    # the 1.8.0 default hands the operation to Composer instead.
    def test_required_update_backup_is_marked_as_update_trigger(self):
        run = DluxUpdateRun.objects.create(
            action=DluxUpdateRun.ACTION_APPLY,
            requested_by_username=self.user.username,
        )
        service = UpdateService(store=RuntimeStore(tempfile.mkdtemp()).ensure())

        def complete_backup(pk):
            SystemBackup.objects.filter(pk=pk).update(status=SystemBackup.STATUS_COMPLETED)

        with mock.patch('dlux.backup.run_system_backup', side_effect=complete_backup):
            backup = service._create_backup(run)

        self.assertEqual(backup.trigger, SystemBackup.TRIGGER_UPDATE)
        self.assertEqual(backup.requested_by_username, self.user.username)
        # Default mode is quick/data-only (no media copy) so a quick update is fast;
        # the runner reads this off the row, so it survives a Celery handoff.
        self.assertFalse(backup.media_included)

    def test_create_backup_honors_backup_mode_skip_quick_full(self):
        service = UpdateService(store=RuntimeStore(tempfile.mkdtemp()).ensure())

        def complete_backup(pk):
            SystemBackup.objects.filter(pk=pk).update(status=SystemBackup.STATUS_COMPLETED)

        with mock.patch('dlux.backup.run_system_backup', side_effect=complete_backup):
            skip_run = DluxUpdateRun.objects.create(
                action=DluxUpdateRun.ACTION_APPLY, backup_mode=DluxUpdateRun.BACKUP_SKIP,
            )
            self.assertIsNone(service._create_backup(skip_run))
            self.assertFalse(SystemBackup.objects.exists())

            quick_run = DluxUpdateRun.objects.create(
                action=DluxUpdateRun.ACTION_APPLY, backup_mode=DluxUpdateRun.BACKUP_DATA,
            )
            quick = service._create_backup(quick_run)
            self.assertFalse(quick.media_included)

            full_run = DluxUpdateRun.objects.create(
                action=DluxUpdateRun.ACTION_APPLY, backup_mode=DluxUpdateRun.BACKUP_FULL,
            )
            full = service._create_backup(full_run)
            self.assertTrue(full.media_included)

    def test_apply_view_persists_backup_mode_choice(self):
        state = DluxUpdateState.load()
        state.latest_version = NEWER_VERSION
        state.latest_compatible = True
        state.save()
        with mock.patch('dlux.views.updater.require_current_password', return_value=None):
            response = self.client.post(reverse('dlux_update_apply'), {'backup_mode': 'skip'})
        self.assertEqual(response.status_code, 200)
        run = DluxUpdateRun.objects.get(token=response.json()['run']['token'])
        self.assertEqual(run.backup_mode, DluxUpdateRun.BACKUP_SKIP)

    # The in-container path, like its siblings: without this the run is handed to
    # Composer and never reaches a preflight. It passed before only because the
    # hand-off raised AttributeError, which looks exactly like a failed run.
    def test_interrupted_pre_switch_run_restores_static_and_clears_maintenance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.set_maintenance(True, token="interrupted")
            run = queue_run(DluxUpdateRun.ACTION_CHECK, self.user.username)
            run.status = run.STATUS_MIGRATING
            run.save(update_fields=["status"])
            service = UpdateService(store=store)
            with mock.patch.object(service, "_run_manage") as run_manage:
                recovered = service.recover_interrupted_run()
            recovered.refresh_from_db()
            state = DluxUpdateState.load()
            self.assertEqual(recovered.status, run.STATUS_FAILED)
            self.assertFalse(recovered.is_active)
            self.assertTrue(recovered.report["interrupted"])
            self.assertEqual(state.active_run_token, "")
            self.assertFalse(state.degraded)
            self.assertFalse(store.maintenance_file.exists())
            run_manage.assert_called_once()

    def test_interrupted_post_switch_apply_restores_source_pointer(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.release_path(NEWER_VERSION).mkdir()
            store.write_active(NEWER_VERSION, source="volume", generation=1)
            store.set_generation(1)
            store.set_maintenance(True, token="interrupted")
            state = DluxUpdateState.load()
            state.active_version = NEWER_VERSION
            state.active_wheel_url = "https://files.pythonhosted.org/new.whl"
            state.active_wheel_sha256 = "a" * 64
            state.active_manifest = release_manifest()
            state.previous_version = __version__
            state.generation = 1
            state.save()
            run = DluxUpdateRun.objects.create(
                action=DluxUpdateRun.ACTION_APPLY,
                status=DluxUpdateRun.STATUS_VERIFYING_HEALTH,
                source_version=__version__,
                target_version=NEWER_VERSION,
                report={"pointer_switched": True},
            )
            state.active_run_token = run.token
            state.save(update_fields=["active_run_token", "updated_at"])
            service = UpdateService(store=store)
            with mock.patch.object(service, "_run_manage"):
                recovered = service.recover_interrupted_run()
            recovered.refresh_from_db()
            state.refresh_from_db()
            self.assertEqual(recovered.status, run.STATUS_ROLLED_BACK)
            self.assertTrue(recovered.report["pointer_recovered"])
            self.assertEqual(state.active_version, __version__)
            self.assertEqual(state.previous_version, NEWER_VERSION)
            self.assertEqual(store.read_active(__version__)["source"], "image")
            self.assertFalse(store.maintenance_file.exists())
            self.assertTrue(service.restart_worker)

    def test_interrupted_run_recovery_failure_remains_in_maintenance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            store.set_maintenance(True, token="interrupted")
            run = DluxUpdateRun.objects.create(
                action=DluxUpdateRun.ACTION_APPLY,
                status=DluxUpdateRun.STATUS_MIGRATING,
                source_version=__version__,
                target_version=NEWER_VERSION,
            )
            state = DluxUpdateState.load()
            state.active_run_token = run.token
            state.save(update_fields=["active_run_token", "updated_at"])
            service = UpdateService(store=store)
            with mock.patch.object(
                service,
                "_run_manage",
                side_effect=UpdaterError("static recovery failed"),
            ):
                recovered = service.recover_interrupted_run()
            recovered.refresh_from_db()
            state = DluxUpdateState.load()
            self.assertEqual(recovered.status, run.STATUS_FAILED)
            self.assertTrue(recovered.report["recovery_failed"])
            self.assertTrue(state.degraded)
            self.assertTrue(store.degraded_file.exists())
            self.assertTrue(store.maintenance_file.exists())

    # Exercises the in-container executor, kept until 1.10.0 behind this setting;
    # the 1.8.0 default hands the operation to Composer instead.
    # Exercises the in-container executor, kept until 1.10.0 behind this setting;
    # the 1.8.0 default hands the operation to Composer instead.
    # Exercises the in-container executor, kept until 1.10.0 behind this setting;
    # the 1.8.0 default hands the operation to Composer instead.
class InlineProgressMirrorTests(TestCase):
    """During inline maintenance the proxy 503s web, so the run's own status API
    is unreachable and the modal froze. The worker must mirror each phase to the
    proxy-served deploy-status.json / deploy-log.txt, which survive maintenance."""

    def setUp(self):
        DluxUpdateState.load()

    def _run(self, action=None):
        action = action or DluxUpdateRun.ACTION_APPLY
        return DluxUpdateRun.objects.create(
            action=action,
            status=DluxUpdateRun.STATUS_QUEUED,
            requested_by_username="inline-admin",
            token=f"run-{action}",
        )

    def test_transition_mirrors_phase_to_the_shared_volume(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            service = UpdateService(store=store)
            run = self._run()
            service._transition(run, DluxUpdateRun.STATUS_MAINTENANCE, "Entering maintenance mode.")

            doc = read_deploy_status(store)
            self.assertEqual(doc["kind"], "inline")
            self.assertEqual(doc["status"], "maintenance")
            self.assertEqual(doc["run_token"], run.token)
            self.assertEqual(doc["action"], DluxUpdateRun.ACTION_APPLY)
            log = (store.state_dir / "deploy-log.txt").read_text(encoding="utf-8")
            self.assertIn("Entering maintenance mode.", log)

    def test_each_maintenance_phase_is_published(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            service = UpdateService(store=store)
            run = self._run()
            for status in (
                DluxUpdateRun.STATUS_MAINTENANCE,
                DluxUpdateRun.STATUS_MIGRATING,
                DluxUpdateRun.STATUS_COLLECTING_STATIC,
                DluxUpdateRun.STATUS_SWITCHING,
                DluxUpdateRun.STATUS_VERIFYING_HEALTH,
            ):
                service._transition(run, status, f"phase {status}")
                self.assertEqual(read_deploy_status(store)["status"], status)

    def test_complete_publishes_the_terminal_phase(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            service = UpdateService(store=store)
            run = self._run()
            run.append_log("DjangoLux 9.9.9 is active and healthy.")
            service._complete(run, report={"active_version": "9.9.9"})

            doc = read_deploy_status(store)
            self.assertEqual(doc["status"], DluxUpdateRun.STATUS_COMPLETED)
            self.assertEqual(doc["kind"], "inline")
            log = (store.state_dir / "deploy-log.txt").read_text(encoding="utf-8")
            self.assertIn("active and healthy", log)

    def test_failure_during_maintenance_is_published(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            service = UpdateService(store=store)
            run = self._run()
            run.status = DluxUpdateRun.STATUS_MIGRATING
            run.save(update_fields=["status"])
            service._handle_failure(run, RuntimeError("migration blew up"))

            doc = read_deploy_status(store)
            self.assertEqual(doc["status"], DluxUpdateRun.STATUS_FAILED)
            self.assertEqual(doc["kind"], "inline")
            self.assertTrue(doc["error"])

    def test_check_runs_do_not_mirror(self):
        """A background check must never touch the shared progress file — it is
        not a user-visible maintenance operation and would confuse the modal."""
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            service = UpdateService(store=store)
            run = self._run(action=DluxUpdateRun.ACTION_CHECK)
            service._transition(run, DluxUpdateRun.STATUS_VERIFYING, "verifying")
            self.assertFalse(status_path(store).exists())

    @expect_logs(('dlux', 'WARNING'))
    def test_mirror_failure_never_derails_the_transition(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = RuntimeStore(temp_dir).ensure()
            service = UpdateService(store=store)
            run = self._run()
            with mock.patch("dlux.updater.image_update.write_deploy_status", side_effect=OSError("disk full")):
                service._transition(run, DluxUpdateRun.STATUS_SWITCHING, "switching")
            run.refresh_from_db()
            self.assertEqual(run.status, DluxUpdateRun.STATUS_SWITCHING)


class InlineFloorTests(SimpleTestCase):
    def _floor_wheel(self, path, *, version="1.7.1", baseline="1.7.0"):
        return make_wheel(
            path, version=version,
            manifest=release_manifest(version=version, image_baseline=baseline),
        )

    def test_manifest_normalizes_and_validates_image_baseline(self):
        self.assertEqual(
            validate_release_manifest(release_manifest(image_baseline="1.7.0"), "1.2.3")["image_baseline"],
            "1.7.0",
        )
        self.assertNotIn(
            "image_baseline",
            validate_release_manifest(release_manifest(image_baseline="  "), "1.2.3"),
        )
        with self.assertRaisesMessage(UpdaterError, "invalid image baseline"):
            validate_release_manifest(release_manifest(image_baseline="not-a-version"), "1.2.3")

    def test_inline_floor_blocks_a_box_below_the_baseline(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
                mock.patch("dlux.updater.manifest._check_dependency_contract", return_value=[]), \
                mock.patch("dlux.updater.manifest._check_dependencies", return_value=[]):
            wheel = self._floor_wheel(Path(temp_dir) / "candidate.whl")
            candidate = ReleaseCandidate("1.7.1", wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)

            blocked = assess_wheel(candidate, wheel, baked_version="1.6.8")
            self.assertFalse(blocked["compatible"])
            self.assertIn("needs the v1.7.0 project image", blocked["reason"])

    def test_a_stack_schema_floor_blocks_an_older_or_unstamped_stack(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
                mock.patch("dlux.updater.manifest._check_dependency_contract", return_value=[]), \
                mock.patch("dlux.updater.manifest._check_dependencies", return_value=[]):
            wheel = make_wheel(Path(temp_dir) / "candidate.whl", version="1.7.1",
                               manifest=release_manifest(version="1.7.1", minimum_stack_schema=5))
            candidate = ReleaseCandidate("1.7.1", wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)
            for stamp, compatible in (("4", False), ("", False), ("5", True), ("6", True)):
                with mock.patch.dict(os.environ, {"DLUX_STACK_SCHEMA": stamp}):
                    assessment = assess_wheel(candidate, wheel, baked_version="1.7.1")
                self.assertEqual(assessment["compatible"], compatible, stamp)
                if not compatible:
                    self.assertIn("needs stack schema 5", assessment["reason"])
                    self.assertIn("check --fix", assessment["reason"])

    def test_inline_floor_allows_a_box_at_or_above_the_baseline(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
                mock.patch("dlux.updater.manifest._check_dependency_contract", return_value=[]), \
                mock.patch("dlux.updater.manifest._check_dependencies", return_value=[]):
            wheel = self._floor_wheel(Path(temp_dir) / "candidate.whl")
            candidate = ReleaseCandidate("1.7.1", wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)

            for baked in ("1.7.0", "1.7.0.1", "1.8.0"):
                assessment = assess_wheel(candidate, wheel, baked_version=baked)
                self.assertTrue(assessment["compatible"], f"baked {baked} should clear the floor")

    def test_this_release_needs_an_image_that_sends_a_nonce_only_policy(self):
        """Projects generated before 1.17 may still allow inline scripts, which
        dlux.W201 refuses: their update would fail in `migrate` and roll back."""
        shipped = json.loads((Path(__file__).resolve().parents[1] / "release-manifest.json").read_text(encoding="utf-8"))
        version = shipped["version"]
        with tempfile.TemporaryDirectory() as temp_dir, \
                mock.patch("dlux.updater.manifest._check_dependency_contract", return_value=[]), \
                mock.patch("dlux.updater.manifest._check_dependencies", return_value=[]):
            wheel = make_wheel(Path(temp_dir) / "candidate.whl", version=version, manifest=shipped)
            candidate = ReleaseCandidate(version, wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)
            for baked in ("1.16.0", "1.16.6"):
                blocked = assess_wheel(candidate, wheel, baked_version=baked)
                self.assertFalse(blocked["compatible"], baked)
                self.assertIn("needs the v1.17.0 project image", blocked["reason"])
            for baked in ("1.17.0", "1.19.1"):
                self.assertNotIn("project image;", assess_wheel(candidate, wheel, baked_version=baked)["reason"], baked)

    def test_inline_floor_fails_closed_when_image_version_is_unknown(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
                mock.patch("dlux.updater.manifest._check_dependency_contract", return_value=[]), \
                mock.patch("dlux.updater.manifest._check_dependencies", return_value=[]):
            wheel = self._floor_wheel(Path(temp_dir) / "candidate.whl")
            candidate = ReleaseCandidate("1.7.1", wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)

            for baked in (None, "", "garbage"):
                self.assertFalse(assess_wheel(candidate, wheel, baked_version=baked)["compatible"])

    def test_release_without_baseline_is_unaffected(self):
        with tempfile.TemporaryDirectory() as temp_dir, \
                mock.patch("dlux.updater.manifest._check_dependency_contract", return_value=[]), \
                mock.patch("dlux.updater.manifest._check_dependencies", return_value=[]):
            wheel = make_wheel(Path(temp_dir) / "candidate.whl", version="1.7.1",
                               manifest=release_manifest(version="1.7.1"))
            candidate = ReleaseCandidate("1.7.1", wheel.name, "https://files.pythonhosted.org/a.whl", "a" * 64)

            assessment = assess_wheel(candidate, wheel, baked_version="1.6.8")
            self.assertTrue(assessment["compatible"])


@override_settings(DLUX_INLINE_UPDATES_ENABLED=True)
class RollbackSchemaRuleTests(TestCase):
    """R2-058: older code on a newer schema only where every release left says it may."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.store = RuntimeStore(self._tmp.name).ensure()
        state = DluxUpdateState.load()
        state.worker_seen_at = timezone.now()
        state.active_version = "1.17.2"
        state.previous_version = "1.16.6"
        state.save()

    def _stage(self, version, compatible):
        package = self.store.release_path(version) / "dlux"
        package.mkdir(parents=True)
        (package / "release-manifest.json").write_text(json.dumps(
            {**release_manifest(version), "migrations": {"rollback_compatible": compatible}}
        ), encoding="utf-8")

    def test_a_release_in_the_span_that_forbids_it_refuses_the_rollback(self):
        from dlux.updater import UpdaterError
        from dlux.updater.service import queue_run, serialize_state

        self._stage("1.17.2", True)
        self._stage("1.17.0", False)
        self._stage("1.16.0", False)  # below the target: not part of the span
        with override_settings(DLUX_UPDATE_RUNTIME_ROOT=self._tmp.name):
            with self.assertRaisesRegex(UpdaterError, "DjangoLux 1.17.0 declares"):
                queue_run(DluxUpdateRun.ACTION_ROLLBACK, "root")
            state = serialize_state(DluxUpdateState.load())
        self.assertEqual(state["rollback_blocked_by"], "1.17.0")
        self.assertFalse(state["rollback_schema_warning"])
        self.assertFalse(DluxUpdateRun.objects.exists())

    def test_an_allowed_rollback_carries_the_schema_warning(self):
        from dlux.updater.service import queue_run, serialize_state

        self._stage("1.17.2", True)
        self._stage("1.17.0", True)
        with override_settings(DLUX_UPDATE_RUNTIME_ROOT=self._tmp.name):
            state = serialize_state(DluxUpdateState.load())
            run = queue_run(DluxUpdateRun.ACTION_ROLLBACK, "root")
        self.assertEqual(run.target_version, "1.16.6")
        self.assertEqual(state["rollback_blocked_by"], "")
        self.assertTrue(state["rollback_schema_warning"])


class LegacyDegradedReasonTests(TestCase):
    """F9: a pre-1.16.3 reconcile left a sticky degrade on a healthy volume release.

    Re-applying a newer release did not clear it, since volume degrades stay for the
    operator. That one legacy reason is cleared once the active release verifies;
    any other reason on a volume release still stays.
    """

    def _reconcile(self, reason, *, stage=True):
        from dlux.updater.service import UpdateService

        version = newer_version(__version__)
        state = DluxUpdateState.load()
        state.active_version = version
        state.generation = 4
        state.degraded = True
        state.degraded_reason = reason
        state.save()
        temp_dir = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, temp_dir, True)
        store = RuntimeStore(temp_dir).ensure()
        store.set_generation(4)
        if stage:
            _stage_release(store, version)
        store.write_active(version, source="volume", generation=4)
        store.set_degraded(reason)
        return store, UpdateService(store=store).reconcile(), version

    def test_legacy_reason_clears_on_a_verified_volume_release(self):
        from dlux.updater.service import LEGACY_UNRECONSTRUCTABLE_REASON

        store, reconciled, version = self._reconcile(LEGACY_UNRECONSTRUCTABLE_REASON)
        self.assertEqual(store.read_active(__version__)["version"], version)
        self.assertFalse(reconciled.degraded)
        self.assertEqual(reconciled.degraded_reason, "")
        self.assertFalse(store.degraded_file.exists())

    def test_other_volume_degrades_stay_for_the_operator(self):
        store, reconciled, version = self._reconcile("health check failed after activation")
        self.assertEqual(store.read_active(__version__)["version"], version)
        self.assertTrue(reconciled.degraded)
        self.assertTrue(store.degraded_file.exists())
