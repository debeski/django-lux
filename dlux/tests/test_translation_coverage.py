"""Every referenced translation key must resolve in every shipped language.

A key that exists in neither dict silently falls back to the hardcoded English
default at its call site, so an Arabic UI renders English with no error anywhere.
That is how ~40 strings went unnoticed; this guard fails the build instead.
"""
import ast
import re
from collections import Counter, defaultdict
from pathlib import Path

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.test import SimpleTestCase

_ROOT = Path(__file__).resolve().parents[1]

# `{# ... #}` is prose, not a reference — base.html documents DLUX_STRINGS keys
# in comments.
_DJANGO_COMMENT = re.compile(r'\{#.*?#\}', re.S)
_TEMPLATE_REF = re.compile(r"DLUX_STRINGS\.([a-z0-9_]+)")

# Keys the shipped catalogue deliberately leaves undefined: templates test for
# their presence and fall through when absent, so defining one would change
# behaviour rather than translate it. Projects supply them via
# `language_config.translations_override`.
_OPTIONAL_OVERRIDE_KEYS = {
    # footer.html: absent -> generated "© <year> <system name>" line.
    'footer_text',
}
_PYTHON_REF = re.compile(r"""(?:\b(?:s|strings|dlux_strings|ui_strings)|_strings\(\))\.get\(\s*(?:'([a-z0-9_]+)'|"([a-z0-9_]+)")""")
_ARABIC = re.compile('[\u0621-\u064a]')
# Letters the code works with, the language's own name, and the month and day names of the date picker.
_ARABIC_ON_PURPOSE = {
    'translations/labels.py', 'second_labels.py', 'lookup.py', 'utils/arabic.py', 'utils/common.py', 'system/constants.py', 'static/dlux/base/js/base_runtime.js',
    # Looks for a Save button that a project's own markup brings.
    'utils/crud.py',
    # Knows a number by the word for it in the label of its field.
    'utils/order_words.py',
}
_TUTORIAL_REF = re.compile(r"['\"](tut_[a-z0-9_]+)['\"]")


def _dict_literal(path, name):
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == name:
            return node.value
    raise AssertionError(f'{name} not found in {path}')


def _catalogue():
    # One module per language since the translations package split; each holds a
    # plain `STRINGS` dict literal, still read statically rather than imported.
    catalogue = {}
    for path in sorted((_ROOT / 'translations' / 'strings').glob('*.py')):
        if path.name == '__init__.py':
            continue
        node = _dict_literal(path, 'STRINGS')
        catalogue[path.stem] = {k.value for k in node.keys if isinstance(k, ast.Constant)}
    return catalogue


def _aliases():
    node = _dict_literal(_ROOT / 'translations' / 'aliases.py', 'STRING_ALIASES')
    return {k.value: v.value for k, v in zip(node.keys, node.values)}


def _referenced_keys():
    refs = defaultdict(set)
    for path in (_ROOT / 'templates').rglob('*.html'):
        body = _DJANGO_COMMENT.sub('', path.read_text(encoding='utf-8'))
        for match in _TEMPLATE_REF.finditer(body):
            refs[match.group(1)].add(str(path.relative_to(_ROOT)))
    for path in _ROOT.rglob('*.py'):
        if (path.parts[-2:] == ('translations', 'aliases.py') or '/tests/' in str(path)
                or '/translations/' in str(path)):
            continue
        for match in _PYTHON_REF.finditer(path.read_text(encoding='utf-8')):
            refs[match.group(1) or match.group(2)].add(str(path.relative_to(_ROOT)))
    return refs


class TranslationCoverageTests(SimpleTestCase):
    def test_every_referenced_key_resolves_in_every_language(self):
        catalogue = _catalogue()
        aliases = _aliases()
        refs = _referenced_keys()

        def resolves(key, keys):
            seen = set()
            while key and key not in seen:
                if key in keys:
                    return True
                seen.add(key)
                key = aliases.get(key)
            return False

        broken = []
        for key, sources in sorted(refs.items()):
            if key in _OPTIONAL_OVERRIDE_KEYS:
                continue
            for lang, keys in catalogue.items():
                if not resolves(key, keys):
                    broken.append(f"  {key!r} missing from '{lang}'  <- {sorted(sources)[0]}")

        self.assertEqual(
            broken, [],
            'Referenced translation keys that do not resolve — they render the '
            'hardcoded English default in every language:\n' + '\n'.join(broken),
        )

    def test_no_table_has_a_key_twice(self):
        """The later one wins without a word, so a change to the first one does nothing."""
        for path in sorted((_ROOT / 'translations' / 'strings').glob('[!_]*.py')):
            keys = Counter(key.value for key in _dict_literal(path, 'STRINGS').keys)
            self.assertEqual([key for key, times in keys.items() if times > 1], [], path.name)

    def test_no_arabic_text_outside_the_language_files(self):
        """A text written into the code shows on every site, whatever its language."""
        found = []
        for path in sorted(_ROOT.rglob('*')):
            name = path.relative_to(_ROOT).as_posix()
            if (not path.is_file() or path.suffix not in ('.py', '.html', '.js') or name in _ARABIC_ON_PURPOSE or '/vendor/' in name
                    or name.startswith(('tests/', 'migrations/', 'translations/strings/', 'scaffold/'))):
                continue
            body = path.read_text(encoding='utf-8')
            if path.suffix == '.py':
                tree = ast.parse(body)
                docs = {id(node.body[0].value) for node in ast.walk(tree)
                        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                        and node.body and isinstance(node.body[0], ast.Expr)}
                texts = [(node.lineno, node.value) for node in ast.walk(tree)
                         if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs]
            else:
                texts = enumerate(_DJANGO_COMMENT.sub('', body).splitlines(), 1)
            found += [f'{name}:{line}' for line, text in texts if _ARABIC.search(text)]
        self.assertEqual(found, [], 'Move these texts to translations/strings/, in every language.')

    def test_languages_define_the_same_keys(self):
        catalogue = _catalogue()
        langs = sorted(catalogue)
        base = langs[0]
        for other in langs[1:]:
            with self.subTest(lang=other):
                self.assertEqual(
                    sorted(catalogue[base] - catalogue[other]), [],
                    f"defined in '{base}' but not '{other}'",
                )
                self.assertEqual(
                    sorted(catalogue[other] - catalogue[base]), [],
                    f"defined in '{other}' but not '{base}'",
                )

    def test_strings_hold_no_html(self):
        """Templates print strings as text, so a tag in one shows up on the page."""
        from dlux.translations.strings import ar, en

        drawn_as_html = {'email_delivery_settings_desc'}  # a crispy HTML block in the Email step
        for module in (en, ar):
            tagged = [
                key for key, text in module.STRINGS.items()
                if isinstance(text, str) and key not in drawn_as_html
                and re.search(r'</?(?:strong|b|em|i|a|br|code|span|small|p|ul|li)\b[^>]*>', text)
            ]
            self.assertEqual(tagged, [], module.__name__)

    def test_tutorial_javascript_keys_resolve_in_every_language(self):
        catalogue = _catalogue()
        aliases = _aliases()
        script = _ROOT / 'static' / 'dlux' / 'tutorial' / 'js' / 'main.js'
        keys = set(_TUTORIAL_REF.findall(script.read_text(encoding='utf-8')))

        def resolves(key, language_keys):
            seen = set()
            while key and key not in seen:
                if key in language_keys:
                    return True
                seen.add(key)
                key = aliases.get(key)
            return False

        missing = [
            f'{key} missing from {language}'
            for language, language_keys in sorted(catalogue.items())
            for key in sorted(keys)
            if not resolves(key, language_keys)
        ]
        self.assertEqual(missing, [], '\n'.join(missing))

    def test_aliases_point_at_keys_that_exist(self):
        catalogue = _catalogue()
        aliases = _aliases()

        dangling = sorted(
            f'{src} -> {dst}'
            for src, dst in aliases.items()
            if not any(dst in keys or dst in aliases for keys in catalogue.values())
        )

        self.assertEqual(dangling, [], f'aliases resolving to nothing: {dangling}')


_COMMAND = re.compile(r'(?:\./start\.sh|\.\\start\.ps1|python (?:-m|manage\.py))[^\u2069<]*')


class ArabicCommandIsolationTests(SimpleTestCase):
    def test_commands_in_arabic_strings_sit_in_ltr_isolates(self):
        from dlux.translations.strings.ar import STRINGS

        bare = []
        for key, text in STRINGS.items():
            if not isinstance(text, str):
                continue
            for match in _COMMAND.finditer(text):
                before = text[:match.start()]
                if before.count('\u2066') <= before.count('\u2069'):
                    bare.append(f'{key}: {match.group(0)!r}')
        self.assertEqual(bare, [], 'wrap commands in \\u2066…\\u2069 so RTL text keeps their order')

    def test_arabic_and_stays_apart_from_latin_words(self):
        from dlux.translations.strings.ar import STRINGS

        joined = [
            f'{key}: {match.group(0)!r}'
            for key, text in STRINGS.items() if isinstance(text, str)
            for match in re.finditer(r'(?<![؀-ۿ])و[A-Za-z]', text)
        ]
        self.assertEqual(joined, [], 'put a space after و before a Latin word, or RTL display reorders it')
