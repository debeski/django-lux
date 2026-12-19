"""release_check refuses an inline release that needs what an existing image may lack."""

import contextlib
import io
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from dlux.updater import release_check

BASE = {
    "requires-python": ">=3.12",
    "dependencies": ["Django>=5.2", "babel>=2.1", "openpyxl>=3.1,<4"],
    "optional-dependencies": {"ocr": ["numpy==2.5.4"], "updater": ["pypi-attestations>=0.0.29"]},
}


class DependencyErrorTests(SimpleTestCase):
    def errors(self, **changes):
        return release_check.dependency_errors(BASE, {**BASE, **changes})

    def test_removed_and_loosened_requirements_pass(self):
        self.assertEqual(self.errors(), [])
        self.assertEqual(self.errors(
            dependencies=["django>=5.1", "openpyxl>=3.1"],
            **{"requires-python": ">=3.11", "optional-dependencies": {"ocr": [], "updater": []}},
        ), [])

    def test_a_new_extra_passes(self):
        extras = {**BASE["optional-dependencies"], "audio": ["mutagen>=1.47"]}
        self.assertEqual(self.errors(**{"optional-dependencies": extras}), [])

    def test_added_and_tightened_requirements_are_refused(self):
        for line, text in (
            ("pyotp>=2.9", "is new"),
            ("Django>=6.0", "is stricter than"),
            ("Django>=5.2,<6", "is stricter than"),
            ("Django==5.2", "is stricter than"),
            ("Django[argon2]>=5.2", "is stricter than"),
            ('Django>=5.2; python_version > "3.12"', "is new"),
        ):
            with self.subTest(line=line):
                kept = [item for item in BASE["dependencies"] if not (line.startswith("Django") and item.startswith("Django"))]
                errors = self.errors(dependencies=[*kept, line])
                self.assertEqual(len(errors), 1, errors)
                self.assertIn(text, errors[0])

    def test_an_extra_every_project_installs_counts_too(self):
        errors = self.errors(**{"optional-dependencies": {"ocr": ["numpy==2.6.0"]}})
        self.assertEqual(len(errors), 1)
        self.assertIn("(extra ocr)", errors[0])

    def test_a_raised_python_is_refused(self):
        self.assertEqual(len(self.errors(**{"requires-python": ">=3.13"})), 1)


class ReleaseGateTests(SimpleTestCase):
    """The gate runs inside the command, against the base tag's pyproject.toml."""

    def run_check(self, base_text, *, inline=True):
        manifest = {"version": "9.9.9", "inline_safe": inline}
        stderr = io.StringIO()
        with (
            mock.patch.object(release_check, "validate_local_release_manifest", return_value=manifest),
            mock.patch.object(release_check, "validate_inline_migrations"),
            mock.patch.object(release_check, "validate_image_baseline", return_value=[]),
            mock.patch.object(release_check, "validate_migration_baseline", return_value=[]),
            mock.patch.object(release_check, "validate_declared_migration_effect", return_value=[]),
            mock.patch.object(release_check.subprocess, "run", return_value=SimpleNamespace(stdout=base_text)),
            contextlib.chdir(Path(__file__).resolve().parents[2]),
            contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()),
        ):
            return release_check.main(["--base-tag", "v1.0.0"]), stderr.getvalue()

    def test_an_unchanged_contract_passes_and_a_missing_package_is_named(self):
        text = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(self.run_check(text), (0, ""))
        line = tomllib.loads(text)["project"]["dependencies"][-1]
        older = text.replace(f'    "{line}",\n', "", 1)
        self.assertNotEqual(older, text)
        code, stderr = self.run_check(older)
        self.assertEqual(code, 1)
        self.assertIn(f"::error::{line} is new", stderr)

    def test_a_release_that_needs_an_image_rebuild_may_change_them(self):
        self.assertEqual(self.run_check("[project]\ndependencies = []\n", inline=False)[0], 0)
