"""Styles that a phone needs and a desktop browser does not show."""
import re
from pathlib import Path

from django.test import SimpleTestCase

STATIC = Path(__file__).resolve().parent.parent / 'static' / 'dlux'
FULL_SCREEN = re.compile(r'^\s*((?:min-|max-)?height\s*:[^;]*\b(?:100|66\.666)vh\b[^;]*);')

# The variable has both already (base/css/main.css).
SHOWN = 'var(--dlux-screen-height, 100vh)'


class FullScreenHeightTests(SimpleTestCase):
    def test_a_full_screen_height_also_sets_the_visible_height(self):
        """100vh runs under a phone's address bar; 100dvh is what shows."""
        checked, missing = 0, []
        for path in sorted(STATIC.rglob('*.css')):
            lines = path.read_text(encoding='utf-8').split('\n')
            for number, line in enumerate(lines, 1):
                match = FULL_SCREEN.match(line.replace(SHOWN, ''))
                if not match:
                    continue
                checked += 1
                visible = re.sub(r'(\d)vh\b', r'\1dvh', match.group(1)).strip()
                if not (number < len(lines) and lines[number].strip().startswith(visible)):
                    missing.append(f'{path.relative_to(STATIC)}:{number}')
        self.assertGreaterEqual(checked, 18)
        self.assertEqual(missing, [])

    def test_a_browser_without_the_visible_height_keeps_a_height(self):
        """An unknown unit inside var() takes the whole declaration with it, also the line before it."""
        lost = []
        for path in sorted(STATIC.rglob('*.css')):
            css = re.sub(r'/\*.*?\*/', lambda match: '\n' * match.group().count('\n'), path.read_text(encoding='utf-8'), flags=re.S)
            lines = [line.strip() for line in css.split('\n')]
            for number, line in enumerate(lines):
                if 'dvh' not in line or line.startswith('@supports') or lines[number - 1] == line.replace('dvh', 'vh'):
                    continue
                if not (line.startswith('--dlux-screen-height:') and lines[number - 2] == '@supports (height: 100dvh) {'):
                    lost.append(f'{path.relative_to(STATIC)}:{number + 1}')
        self.assertEqual(lost, [])


class PhoneOnlyTests(SimpleTestCase):
    def test_the_layout_of_the_account_pages_leaves_a_wide_screen_alone(self):
        css = re.sub(r'/\*.*?\*/', '', (STATIC / 'users' / 'css' / 'account_phone.css').read_text(encoding='utf-8'), flags=re.S).strip()
        depth, outside = 0, ''
        for char in css:
            depth -= char == '}'
            outside += char if not depth else ''
            depth += char == '{'
        self.assertEqual(re.sub(r'\s+', ' ', outside), '@media screen and (max-width: 767.98px) {} @media screen and (max-width: 359.98px) {}')


class LargeTextTests(SimpleTestCase):
    def test_what_goes_by_the_width_of_the_screen_knows_the_zoom(self):
        """100vw stays the width of the screen, which the zoom of Large Text enlarges once more."""
        plain = [
            f'{path.relative_to(STATIC)}:{number}'
            for path in sorted(STATIC.rglob('*.css')) if 'vendor' not in path.parts
            for number, line in enumerate(path.read_text(encoding='utf-8').split('\n'), 1)
            if '100vw' in line.replace('var(--dlux-screen-width, 100vw)', '')
        ]
        self.assertEqual(plain, [])
