"""Styles that a phone needs and a desktop browser does not show."""
import re
from pathlib import Path

from django.test import SimpleTestCase

STATIC = Path(__file__).resolve().parent.parent / 'static' / 'dlux'
FULL_SCREEN = re.compile(r'^\s*((?:min-|max-)?height\s*:[^;]*\b(?:100|66\.666)vh\b[^;]*);')


class FullScreenHeightTests(SimpleTestCase):
    def test_a_full_screen_height_also_sets_the_visible_height(self):
        """100vh runs under a phone's address bar; 100dvh is what shows."""
        checked, missing = 0, []
        for path in sorted(STATIC.rglob('*.css')):
            lines = path.read_text(encoding='utf-8').split('\n')
            for number, line in enumerate(lines, 1):
                match = FULL_SCREEN.match(line)
                if not match:
                    continue
                checked += 1
                visible = re.sub(r'(\d)vh\b', r'\1dvh', match.group(1)).strip()
                if not (number < len(lines) and lines[number].strip().startswith(visible)):
                    missing.append(f'{path.relative_to(STATIC)}:{number}')
        self.assertGreaterEqual(checked, 19)
        self.assertEqual(missing, [])
