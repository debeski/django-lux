"""Cut Bootstrap Icons into a small file of common icons and a few files with the rest.

    uv run --no-project --with fonttools==4.69.1 --with brotli==1.2.1 scripts/split_icon_font.py

(`--no-project`: otherwise uv installs this checkout into the shared `.venv`.)

The browser fetches a part only when a page shows an icon of its ``unicode-range``, so
no page and no project names a part. The common part holds the icons that DjangoLux's own
templates, scripts and Python code name, without those named only by the icon picker's list.
Reads ``bootstrap-icons.woff2`` (the whole font) and the classes in ``bootstrap-icons.css``;
writes ``bootstrap/icons/*.woff2`` and the ``@font-face`` rules between the two marks in that
stylesheet. Run it after a Bootstrap Icons update, or when ``dlux/tests/test_icon_font.py``
says that too many icons fell out of the common part.
"""
import hashlib
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'dlux'
FOLDER = PACKAGE / 'static' / 'bootstrap'
SHEET = FOLDER / 'bootstrap-icons.css'
WHOLE = FOLDER / 'bootstrap-icons.woff2'
REST_PARTS = 10
START, END = '/* split_icon_font.py: start */', '/* split_icon_font.py: end */'
ICON = re.compile(r'\.bi-([a-z0-9-]+)::before \{ content: "\\([0-9a-f]+)"')
#: Its list offers icons, it does not draw them on a page of its own.
PICKER = PACKAGE / 'static' / 'dlux' / 'helpers' / 'icon_picker'


#: Icons whose class is put together at run time, so their name stands without `bi-`:
#: sign-in providers, the weather (dlux/weather.py) and the entry clipboard's buttons.
BUILT_NAMES = {
    'google', 'apple',
    'cloud', 'cloud-drizzle', 'cloud-fog2', 'cloud-lightning-rain', 'cloud-rain', 'moon-stars', 'snow', 'sun',
    'arrow-counterclockwise', 'arrow-left', 'copy', 'plus', 'x-lg',
}


def icons():
    """``{name: code point}`` of every icon class."""
    return {name: int(code, 16) for name, code in ICON.findall(SHEET.read_text(encoding='utf-8'))}


def named_icons():
    """The icons DjangoLux's own files name."""
    known = icons()
    named = BUILT_NAMES & known.keys()
    for path in PACKAGE.rglob('*'):
        if not path.is_file() or path.suffix not in ('.html', '.js', '.py', '.css') or 'vendor' in path.parts or '.min.' in path.name:
            continue
        inside = path.relative_to(PACKAGE).parts
        if inside[0] == 'tests' or PICKER in path.parents or path.is_relative_to(FOLDER):
            continue
        named.update(set(re.findall(r'\bbi-([a-z0-9-]+)', path.read_text(encoding='utf-8', errors='ignore'))) & known.keys())
    return named


def unicode_range(points):
    """CSS ``unicode-range`` of sorted code points."""
    runs = []
    for point in points:
        if runs and point == runs[-1][1] + 1:
            runs[-1][1] = point
        else:
            runs.append([point, point])
    return ', '.join(f'U+{first:x}' if first == last else f'U+{first:x}-{last:x}' for first, last in runs)


def cut(points):
    from fontTools import subset
    from fontTools.ttLib import TTFont

    options = subset.Options()
    options.flavor = 'woff2'
    options.layout_features = []
    options.name_IDs = [0, 1, 2, 13, 14]
    options.glyph_names = False
    font = TTFont(io.BytesIO(WHOLE.read_bytes()))
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=points)
    subsetter.subset(font)
    # The whole font states every icon's box from 0. Written again, a box starts where the
    # drawing does, so the margin has to say so or the icon moves to the left.
    outlines, margins = font['glyf'], font['hmtx']
    for name in font.getGlyphOrder():
        outlines[name].recalcBounds(outlines)
        margins[name] = (margins[name][0], getattr(outlines[name], 'xMin', 0))
    font['head'].flags &= ~2
    font.recalcTimestamp = False
    out = io.BytesIO()
    font.flavor = 'woff2'
    font.save(out)
    return out.getvalue()


def main():
    known = icons()
    common = sorted(known[name] for name in named_icons())
    # Cut the whole list, then take the common icons out: one icon more in the common part
    # changes one other part, not all of them.
    every = sorted(known.values())
    step = -(-len(every) // REST_PARTS)
    parts = [('common', common)] + [
        (f'rest-{number + 1}', [point for point in every[number * step:(number + 1) * step] if point not in common])
        for number in range(REST_PARTS)
    ]
    folder = FOLDER / 'icons'
    folder.mkdir(exist_ok=True)
    rules = []
    for name, points in parts:
        content = cut(points)
        (folder / f'{name}.woff2').write_bytes(content)
        # The face with the space gives the line its height and baseline, for every icon.
        ranges = unicode_range(points) if name != 'common' else 'U+20, ' + unicode_range(points)
        rules.append(
            '@font-face {\n  font-display: block;\n  font-family: "bootstrap-icons";\n'
            f'  src: url("./icons/{name}.woff2?{hashlib.sha256(content).hexdigest()[:16]}") format("woff2");\n'
            f'  unicode-range: {ranges};\n}}'
        )
        print(f'{name}: {len(points)} icons, {len(content)} bytes')
    sheet = SHEET.read_text(encoding='utf-8')
    block = f'{START}\n' + '\n'.join(rules) + f'\n{END}'
    if START in sheet:
        before, after = sheet.split(START)[0], sheet.split(END, 1)[1]
    else:
        first = sheet.index('@font-face')
        before, after = sheet[:first], sheet[sheet.index('}', first) + 1:]
    SHEET.write_text(before + block + after, encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
