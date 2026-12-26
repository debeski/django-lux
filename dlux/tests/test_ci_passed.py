"""The release's question whether CI passed on exactly its code (``scripts/ci_passed.py``)."""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

import importlib.util
import pathlib
from datetime import datetime, timedelta, timezone
from unittest import skipUnless

from django.test import SimpleTestCase

_SCRIPT = pathlib.Path(__file__).resolve().parents[2] / 'scripts' / 'ci_passed.py'
NOW = datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)
REPOSITORY = 'someone/django-lux'


@skipUnless(_SCRIPT.is_file(), 'only in the repository')
class CiPassedTests(SimpleTestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('ci_passed', _SCRIPT)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def answer(self, *, tree='tree', merged=True, merge_commit='merge', source=REPOSITORY, **run):
        run = {'head_sha': 'head', 'status': 'completed', 'conclusion': 'success', 'updated_at': '2026-12-26T18:00:00Z', **run}
        answers = {
            'commits/merge/pulls': [{
                'number': 7, 'merge_commit_sha': merge_commit, 'merged_at': '2026-12-26T19:00:00Z' if merged else None,
                'head': {'sha': 'head', 'repo': {'full_name': source}}}],
            'git/commits/head': {'tree': {'sha': tree}},
            'actions/workflows/ci.yml/runs?head_sha=head&event=pull_request&per_page=20': {'workflow_runs': [run]},
        }
        found, reason = self.module.tested_run(REPOSITORY, 'merge', 'tree', answers.__getitem__, NOW)
        self.assertEqual(found is None, reason is not None)
        return bool(found)

    def test_the_run_of_the_merged_pull_request_counts(self):
        self.assertTrue(self.answer())

    def test_everything_else_runs_the_tests(self):
        for case in (
                {'tree': 'another'}, {'merged': False}, {'merge_commit': 'other'}, {'source': 'stranger/django-lux'},
                {'conclusion': 'failure'}, {'conclusion': 'cancelled'}, {'status': 'in_progress', 'conclusion': None},
                {'head_sha': 'older'}, {'updated_at': (NOW - timedelta(days=3)).isoformat()}):
            self.assertFalse(self.answer(**case), case)

    def test_a_commit_without_a_pull_request_runs_them(self):
        found, reason = self.module.tested_run(REPOSITORY, 'merge', 'tree', lambda path: [], NOW)
        self.assertIsNone(found)
        self.assertIn('not the merge', reason)
