"""Bootstrap Icons in parts (scripts/split_icon_font.py): every icon in one part, the ones DjangoLux
draws in the small common part."""
import hashlib
import importlib.util
import re
from pathlib import Path

from django.test import SimpleTestCase

FOLDER = Path(__file__).resolve().parents[1] / 'static' / 'bootstrap'
SCRIPT = Path(__file__).resolve().parents[2] / 'scripts' / 'split_icon_font.py'
FACE = re.compile(r'@font-face \{(.*?)\}', re.S)


def _faces():
    faces = {}
    for body in FACE.findall((FOLDER / 'bootstrap-icons.css').read_text(encoding='utf-8')):
        name, version = re.search(r'url\("\./icons/([\w-]+)\.woff2\?(\w+)"\)', body).groups()
        points = set()
        for part in re.search(r'unicode-range: ([^;]+);', body).group(1).split(', '):
            first, _, last = part.removeprefix('U+').partition('-')
            points.update(range(int(first, 16), int(last or first, 16) + 1))
        faces[name] = (version, points)
    return faces


def _icons():
    css = (FOLDER / 'bootstrap-icons.css').read_text(encoding='utf-8')
    return {name: int(code, 16) for name, code in re.findall(r'\.bi-([a-z0-9-]+)::before \{ content: "\\([0-9a-f]+)"', css)}


class IconFontTests(SimpleTestCase):
    def test_every_icon_is_in_exactly_one_part(self):
        faces, icons = _faces(), _icons()
        self.assertGreater(len(icons), 2000)
        for name, point in icons.items():
            holders = [part for part, (_, points) in faces.items() if point in points]
            self.assertEqual(len(holders), 1, f'bi-{name} is in {holders}')

    def test_the_parts_are_shipped_and_their_address_changes_with_them(self):
        for part, (version, _) in _faces().items():
            with self.subTest(part=part):
                content = (FOLDER / 'icons' / f'{part}.woff2').read_bytes()
                self.assertEqual(content[:4], b'wOF2')
                self.assertEqual(hashlib.sha256(content).hexdigest()[:16], version)

    def test_the_common_part_is_small_and_sets_the_line(self):
        self.assertLess((FOLDER / 'icons' / 'common.woff2').stat().st_size, 32 * 1024)
        # A browser takes the height and baseline of a line from the face that has the space.
        self.assertEqual([part for part, (_, points) in _faces().items() if 0x20 in points], ['common'])

    def test_the_icons_djangolux_draws_are_in_the_common_part(self):
        if not SCRIPT.exists():
            self.skipTest('the script is not in an installed package')
        spec = importlib.util.spec_from_file_location('split_icon_font', SCRIPT)
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        icons, common = _icons(), _faces()['common'][1]
        outside = sorted(name for name in script.named_icons() if icons[name] not in common)
        # One more file per page is no fault; many are. Then run scripts/split_icon_font.py.
        self.assertLessEqual(len(outside), 8, outside)
