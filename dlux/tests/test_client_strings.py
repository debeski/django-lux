"""The browser gets every project text and only the DjangoLux texts its scripts read."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import importlib.util
import re
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, override_settings

from dlux.translations import get_strings
from dlux.translations import runtime
from dlux.translations.client_keys import BUILT_PREFIXES, SCRIPT_KEYS
from dlux.translations.runtime import client_strings, client_strings_script, client_strings_version

ROOT = Path(__file__).resolve().parents[2]


def _generator():
    spec = importlib.util.spec_from_file_location('client_strings_script', ROOT / 'scripts' / 'client_strings.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ListTests(SimpleTestCase):
    def test_the_list_matches_the_scripts(self):
        names, built = _generator().scan()
        self.assertEqual(set(SCRIPT_KEYS), names, 'run scripts/client_strings.py')
        self.assertEqual(set(BUILT_PREFIXES), built, 'run scripts/client_strings.py')

    def test_no_script_reads_the_table_by_a_name_the_scan_cannot_see(self):
        # A helper reached with a name from a variable, an array or the server would
        # be invisible to the scan. The places that pass a variable pass on names
        # written out elsewhere in the same file.
        allowed = {('setup/js/previews.js', 'titleKey'), ('setup/js/previews.js', 'stringKey'),
                   ('tutorial/js/main.js', 'titleKey'), ('tutorial/js/main.js', 'descriptionKey')}
        found = set()
        call = re.compile(r"(?<![\w$.])(?:t|s|text|tr|str|string|dluxString)\(\s*([A-Za-z_$][\w$.]*)\s*[,)]")
        for path in _generator().scripts():
            text = path.read_text(encoding='utf-8', errors='ignore')
            if 'DLUX_STRINGS' not in text and 'dluxString' not in text:
                continue
            relative = str(path.relative_to(ROOT / 'dlux' / 'static' / 'dlux'))
            for match in call.finditer(text):
                name = match.group(1)
                if name in {'key', 'root', 'widget'} or name.startswith(('this.', 'document', 'window')):
                    continue
                found.add((relative, name))
        self.assertEqual(found - allowed, set())


class TableTests(SimpleTestCase):
    def table(self, lang='en', overrides=None):
        return client_strings(get_strings(lang, overrides=overrides or {}), lang, overrides or {})

    def test_the_file_is_a_fraction_of_the_table(self):
        whole = get_strings('ar', overrides={})
        sent = self.table('ar')
        self.assertLess(len(client_strings_script(sent)), len(client_strings_script(whole)) / 5)
        self.assertLessEqual(set(SCRIPT_KEYS) & set(whole), set(sent))
        self.assertTrue(any(key.startswith('email_status_') for key in sent))

    def test_project_texts_and_overrides_are_always_sent(self):
        owned = runtime._dlux_owned_keys()
        unused = sorted(key for key in owned - SCRIPT_KEYS if not key.startswith(BUILT_PREFIXES))[0]
        self.assertNotIn(unused, self.table())
        self.assertIn(unused, self.table(overrides={'en': {unused: 'Ours'}}))
        self.assertNotIn(unused, self.table('ar', overrides={'en': {unused: 'Ours'}}), 'only its own language')
        with mock.patch.object(runtime, '_app_keys', return_value=frozenset({unused})):
            self.assertIn(unused, self.table())
        strings = {**get_strings('en', overrides={}), 'project_only_text': 'Mine'}
        self.assertEqual(client_strings(strings, 'en', {})['project_only_text'], 'Mine')

    def test_a_project_can_name_more_djangolux_texts(self):
        owned = sorted(runtime._dlux_owned_keys() - SCRIPT_KEYS)
        name = next(key for key in owned if not key.startswith(BUILT_PREFIXES))
        prefix = next(key for key in owned if key.startswith('sysbackup_')).split('_')[0] + '_'
        before = client_strings_version('en', {})
        with override_settings(DLUX_CLIENT_STRINGS=[name, prefix + '*']):
            sent = self.table()
            self.assertIn(name, sent)
            self.assertTrue(all(key in sent for key in owned if key.startswith(prefix)))
            self.assertNotEqual(client_strings_version('en', {}), before, 'a new file, a new address')
