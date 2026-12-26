"""The stylesheet a theme amounts to, for tests that read CSS as text.

The seven large themes share `themes/css/components.css`: one nested block whose
rules read tokens. `effective_css('dark')` is that sheet as Dark sees it, followed
by Dark's own file, with every nested rule written out as `:root.theme-dark .x`.
"""

import re
from functools import lru_cache
from pathlib import Path

THEME_DIR = Path(__file__).resolve().parents[1] / 'static' / 'dlux' / 'themes' / 'css'
COMPONENTS = THEME_DIR / 'components.css'
# Files beside the themes that are not a theme.
NOT_THEMES = frozenset({'components', 'previews'})


def theme_files():
    return [path for path in sorted(THEME_DIR.glob('*.css')) if path.stem not in NOT_THEMES]


def strip_comments(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


def split_selectors(prelude):
    """`a, b:is(c, d)` -> ['a', 'b:is(c, d)']: commas inside parentheses stay."""
    parts, depth, start = [], 0, 0
    for index, char in enumerate(prelude):
        depth += {'(': 1, '[': 1, ')': -1, ']': -1}.get(char, 0)
        if char == ',' and not depth:
            parts.append(prelude[start:index])
            start = index + 1
    parts.append(prelude[start:])
    return [' '.join(part.split()) for part in parts if part.strip()]


def written_out(selector):
    """`.a:is(:hover, :focus) i` -> ['.a:hover i', '.a:focus i']; lists of plain names only."""
    match = re.search(r':is\(([^()]*)\)', selector)
    if not match:
        return [selector]
    return [
        plain
        for choice in split_selectors(match.group(1))
        for plain in written_out(selector[:match.start()] + choice + selector[match.end():])
    ]


def _blocks(css):
    """[(prelude, body)] at the top level of `css`, and its own declarations."""
    blocks, own, depth, start, prelude = [], [], 0, 0, ''
    for index, char in enumerate(css):
        if char == '{':
            if not depth:
                head = css[start:index]
                cut = head.rfind(';') + 1
                own.append(head[:cut])
                prelude, start = ' '.join(head[cut:].split()), index + 1
            depth += 1
        elif char == '}':
            depth -= 1
            if not depth:
                blocks.append((prelude, css[start:index]))
                start = index + 1
    own.append(css[start:])
    return blocks, ''.join(own)


@lru_cache(maxsize=None)
def shared_themes():
    """The slugs the shared sheet dresses, from its opening selector."""
    prelude, _ = _blocks(strip_comments(COMPONENTS.read_text(encoding='utf-8')))[0][0]
    return tuple(re.findall(r'\.theme-([a-z]+)', prelude))


def shared_rules(slug):
    """(root declarations, [(selector, body)]) of the shared sheet for one theme."""
    (_, sheet), = _blocks(strip_comments(COMPONENTS.read_text(encoding='utf-8')))[0]
    tokens, rules = [], []

    def walk(body, scoped):
        blocks, own = _blocks(body)
        if scoped:
            tokens.append(own)
        for prelude, inner in blocks:
            scope = re.fullmatch(r'&:where\((.*)\)', prelude)
            if scope:
                if f'.theme-{slug}' in split_selectors(scope.group(1)):
                    walk(inner, True)
                continue
            for selector in split_selectors(prelude):
                names = re.match(r'&:where\(((?:\.theme-\w+(?:, )?)+)\)\s*', selector)
                if names:
                    if f'.theme-{slug}' not in split_selectors(names.group(1)):
                        continue
                    selector = selector[names.end():]
                rules.extend((plain, inner) for plain in written_out(selector))

    walk(sheet, True)
    return ''.join(tokens), rules


@lru_cache(maxsize=None)
def effective_css(slug):
    own = strip_comments((THEME_DIR / f'{slug}.css').read_text(encoding='utf-8'))
    if slug not in shared_themes():
        return own
    root = f':root.theme-{slug}'
    tokens, rules = shared_rules(slug)
    shared = '\n'.join(
        '%s {%s}' % (selector.replace('&', root) if '&' in selector else f'{root} {selector}', body)
        for selector, body in rules
    )
    head = re.search(re.escape(root) + r'\s*\{([^{}]*)\}', own)
    own_rules = re.sub(
        r'([^{}]+)\{', lambda m: ', '.join(p for s in split_selectors(m.group(1)) for p in written_out(s)) + ' {',
        own[:head.start()] + own[head.end():],
    )
    # The theme's own values come last, as they do in the browser.
    return f'{root} {{{tokens}{head.group(1)}}}\n{shared}\n{own_rules}'


def read_css(path):
    """A stylesheet's text; a theme's is the one it amounts to."""
    path = Path(path)
    if path.parent == THEME_DIR and path.stem not in NOT_THEMES:
        return effective_css(path.stem)
    return path.read_text(encoding='utf-8')
