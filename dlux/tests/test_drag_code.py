"""Everything that is put in order by hand goes through DluxSortable.

The browser's own dragging (``draggable``, ``dragstart`` and the events after it) knows
neither a finger nor the keyboard. This keeps it out of the scripts and templates; a file
that names it for another reason is listed with that reason.
"""
import re
from pathlib import Path

from django.test import SimpleTestCase

PACKAGE = Path(__file__).resolve().parents[1]
BROWSER_DRAG = re.compile(
    r"""\bon(?:drag\w*|drop)\s*=|(?<![\w-])draggable\s*=|\.draggable\b|\[draggable|"""
    r"""['"`](?:draggable|drag(?:start|end|over|enter|leave)|drop)['"`]""")

ALLOWED = {
    'static/dlux/helpers/sortable/js/main.js': 'stops the browser from dragging a link or a picture itself',
    'static/dlux/helpers/filefield/js/main.js': 'takes files that are dropped from the desktop',
    'static/dlux/system/js/preview_guard.js': 'stops dropping in a preview',
}


class DragCodeTests(SimpleTestCase):
    def test_only_the_listed_files_use_the_browsers_dragging(self):
        found = set()
        for pattern in ('static/dlux/**/*.js', 'static/dlux/**/*.css', 'templates/**/*.html', 'forms/**/*.py', 'scaffold/**/*.html'):
            for path in PACKAGE.glob(pattern):
                if 'vendor' in path.parts or path.name.endswith('.min.js'):
                    continue
                if BROWSER_DRAG.search(path.read_text(encoding='utf-8')):
                    found.add(path.relative_to(PACKAGE).as_posix())
        self.assertEqual(found, set(ALLOWED))

    def test_the_pattern_knows_the_old_code(self):
        for line in (
            "node.addEventListener('dragstart', start);", 'button.draggable = true;', '<li draggable="true">',
            "list.addEventListener('drop', put)", '.row[draggable="true"] {', "tab.setAttribute('draggable', 'true')",
            '<ul ondrop="put()">',
        ):
            with self.subTest(line=line):
                self.assertTrue(BROWSER_DRAG.search(line))
        for line in ('<div data-weather-draggable="1">', 'const canDrop = true;', '.dlux-sortable-dragging {', "t('titlebar_actions_order_drag')"):
            with self.subTest(line=line):
                self.assertFalse(BROWSER_DRAG.search(line))
