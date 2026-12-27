"""``WHATS_NEW.md`` is the short, plain companion of ``CHANGELOG.md``: every released version has its row."""
import re

from django.test import SimpleTestCase

from dlux.tests.test_docs_hygiene import REPO_ROOT

CHANGELOG = REPO_ROOT / 'CHANGELOG.md'
WHATS_NEW = REPO_ROOT / 'WHATS_NEW.md'
ROW = re.compile(r'^\| (\d+\.\d+\.\d+)<br>[^|]+ \| ([^|]+) \| ([^|]+) \|$', re.M)
KINDS = {'new', 'improvements', 'bug fixes', 'security fixes'}
MAX_WORDS = 60
FOLDED = re.compile(r'<summary>(?:The one version|All (\d+) versions) of ([\d.]+)(?: \((\d+) with security fixes\))?</summary>')


class WhatsNewTests(SimpleTestCase):
    def setUp(self):
        if not WHATS_NEW.exists() or not CHANGELOG.exists():
            self.skipTest('runs in a checkout only')
        self.text = WHATS_NEW.read_text(encoding='utf-8')
        self.rows = ROW.findall(self.text)

    def test_every_stable_version_has_its_row(self):
        stable = re.findall(r'^## v(\d+\.\d+\.\d+)\s*$', CHANGELOG.read_text(encoding='utf-8'), re.M)
        self.assertEqual([version for version, _, _ in self.rows], stable)

    def test_rows_stay_short_and_say_what_the_version_is(self):
        for version, kinds, words in self.rows:
            with self.subTest(version=version):
                self.assertLessEqual({kind.strip() for kind in kinds.replace('*', '').lower().split(',')}, KINDS)
                self.assertLessEqual(len(words.split()), MAX_WORDS)

    def test_every_line_counts_its_versions(self):
        lines = {}
        for version, kinds, _ in self.rows:
            lines.setdefault(version.rsplit('.', 1)[0], []).append('security' in kinds.lower())
        folded = {line: (int(count or 1), int(security or 0)) for count, line, security in FOLDED.findall(self.text)}
        self.assertEqual(folded, {line: (len(marks), sum(marks)) for line, marks in lines.items()})
