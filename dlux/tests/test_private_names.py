"""This repository is public: no tracked file names a private project, customer or server.

The names themselves must not be published either, so they are not in this file. They are
regular expressions, one a line, in ``.xclude/private-names.txt`` beside the main checkout.
Where that file is missing (a clone, GitHub's checks) the test is skipped.
"""
import re
import subprocess
from pathlib import Path

from django.test import SimpleTestCase

REPO_ROOT = Path(__file__).resolve().parents[2]
#: Everyday words in two languages: one of them may also be somebody's name.
WORD_LISTS = {'dlux/translations/labels.py'}


def _git(*args):
    return subprocess.run(['git', *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True).stdout


class PrivateNamesTests(SimpleTestCase):
    def test_no_tracked_file_names_a_private_project(self):
        try:
            # Every worktree shares the main checkout's `.git`, so they share its list too.
            shared = Path(_git('rev-parse', '--path-format=absolute', '--git-common-dir').strip()).parent
            names = (shared / '.xclude' / 'private-names.txt').read_text(encoding='utf-8')
        except (OSError, subprocess.CalledProcessError):
            self.skipTest('the list of private names is not on this machine')
        listed = [line.strip() for line in names.splitlines() if line.strip() and not line.startswith('#')]
        pattern = re.compile('|'.join(f'(?:{name})' for name in listed), re.I)
        hits = []
        for name in _git('ls-files', '-z').split('\0'):
            path = REPO_ROOT / name
            if not name or name in WORD_LISTS or '/vendor/' in name or not path.is_file():
                continue
            if pattern.search(name):
                hits.append(name)
            try:
                text = path.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                continue
            hits += [f'{name}:{number}' for number, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
        self.assertEqual(hits, [])
