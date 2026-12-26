"""Custom-property contract between the theme files and the rest of the CSS.

The seven large themes share one component stylesheet, `themes/css/components.css`,
written against tokens; each theme's own file is mostly token values. That has
exactly one silent failure mode: a token the shared sheet references that some
theme forgets to define. CSS does not error on it — `var(--gone)` with no fallback makes the whole
declaration invalid at computed-value time, so the property falls back to
inherited or initial and the page merely looks slightly wrong, in one theme, on
one component.

These tests make that failure loud. A theme is read as what it amounts to, the
shared sheet and its own file together (`theme_css.py`): the rule is about tokens,
not about which file declares them.
"""
import re
from pathlib import Path

from django.test import SimpleTestCase

from .theme_css import COMPONENTS, effective_css, read_css, shared_themes, split_selectors, theme_files

STATIC = Path(__file__).resolve().parents[1] / 'static'
THEME_DIR = STATIC / 'dlux' / 'themes' / 'css'

DEFINITION = re.compile(r'(--[a-zA-Z0-9_-]+)\s*:')
# Group 2 is the comma that introduces a fallback: var(--x, something).
REFERENCE = re.compile(r'var\(\s*(--[a-zA-Z0-9_-]+)\s*(,)?')


def _strip_comments(css):
    return re.sub(r'/\*.*?\*/', '', css, flags=re.S)


_theme_files = theme_files


def _dlux_css(include_themes=True):
    """Stylesheets dlux owns — the only ones whose references are policed.

    `include_themes=False` means "the shared layer": everything that is not a
    per-theme value sheet. `components.css` lives beside the themes but is shared
    by seven of them; `SharedComponentSheetTests` holds it to their tokens.
    """
    theme_files = {p for p in _theme_files()}
    for path in sorted((STATIC / 'dlux').rglob('*.css')):
        if not include_themes and path in theme_files:
            continue
        yield path


def _vendor_css():
    """Vendored third-party CSS: a source of definitions, never of obligations.

    Bootstrap references several of its own tokens that it deliberately leaves
    undefined (`--bs-nav-link-font-size`, `--bs-body-text-align`,
    `--bs-breadcrumb-font-size`), where unset means "inherit the default". Those
    are Bootstrap's business. But it also *defines* most of the `--bs-*` tokens
    dlux builds on, so it must still count when resolving our references.
    """
    dlux_root = STATIC / 'dlux'
    for path in sorted(STATIC.rglob('*.css')):
        if not path.is_relative_to(dlux_root):
            yield path


def _tokens_defined_by(path):
    return set(DEFINITION.findall(_strip_comments(read_css(path))))


# Tokens referenced with no fallback that nothing defines. Every one of these is
# a dead declaration today — verified in a real browser, where each resolves to
# the empty string while a working token such as `--title` resolves to a colour.
#
# They are recorded rather than fixed because making them live is a visual
# change, not a mechanical one: the declarations would begin applying colours
# that have never rendered. Fixing them means deciding what each should map to.
#
#   --text        7 uses  panel/css/main.css, system/css/options.css
#                         (three inside color-mix(), which invalidates the whole
#                          function, not just the one component)
#   --muted       )  navbar/css/main.css — `var(--muted, var(--text-muted))`
#   --text-muted  )  and `var(--glass-bg, var(--body-bg))`: in both, the
#   --glass-bg    )  fallback is itself undefined, so the chain is dead end to
#   --body-bg     )  end and the declaration never applies.
#
# The point of the allowlist is that it must never grow. A new entry means new
# dead CSS.
KNOWN_DEAD_TOKENS = {
    '--text',
    '--text-muted',
    '--muted',
    '--glass-bg',
    '--body-bg',
}

# Set from JavaScript at runtime via `style.setProperty`, never in a stylesheet,
# and every rule that reads one is guarded by the matching data-attribute
# (`.page[data-login-background-url]`, `.right[data-login-banner-color]`) so the
# declaration only exists once the value does. Undefined in CSS is correct here,
# not a defect — see the DSRP-1 note in auth/css/login.css.
RUNTIME_SET_TOKENS = {
    '--dlux-login-background-image',
    '--login-banner-color',
}


class ThemeTokenContractTests(SimpleTestCase):
    def test_no_new_dangling_token_references(self):
        """Every no-fallback var() resolves, or is a recorded known-dead token.

        Guards the refactor's silent failure mode: a structural stylesheet that
        references a token no theme supplies renders wrong instead of failing.
        """
        defined = set()
        for path in (*_dlux_css(), *_vendor_css()):
            defined |= _tokens_defined_by(path)

        dangling = {}
        for path in _dlux_css():
            css = _strip_comments(path.read_text(encoding='utf-8'))
            for name, fallback in REFERENCE.findall(css):
                if fallback or name in defined:
                    continue
                dangling.setdefault(name, set()).add(path.relative_to(STATIC).as_posix())

        allowed = KNOWN_DEAD_TOKENS | RUNTIME_SET_TOKENS
        new = {k: sorted(v) for k, v in dangling.items() if k not in allowed}
        self.assertEqual(
            new, {},
            'CSS references these custom properties with no fallback and nothing '
            'defines them, so the declarations are silently dropped:\n'
            + '\n'.join(f'  {k}  <- {", ".join(v)}' for k, v in sorted(new.items())),
        )

    def test_known_dead_tokens_are_still_dead(self):
        """The allowlist must shrink, never linger once a token is fixed.

        Without this, defining `--text` would leave a stale entry that keeps
        hiding a genuine future regression on the same name.
        """
        defined = set()
        for path in (*_dlux_css(), *_vendor_css()):
            defined |= _tokens_defined_by(path)

        resurrected = sorted(KNOWN_DEAD_TOKENS & defined)
        self.assertEqual(
            resurrected, [],
            'These are now defined somewhere, so remove them from '
            f'KNOWN_DEAD_TOKENS: {resurrected}',
        )

    def test_theme_supplied_tokens_are_supplied_by_every_theme(self):
        """A token the shared CSS needs, and no base file defines, must come
        from *every* theme.

        This is the invariant the extraction depends on. Scope matters: only
        references made from NON-theme stylesheets count. A theme is free to
        define private palette tokens for its own use — `--neon-cyan`,
        `--mono-500`, `--gothic-black` and friends are deliberately local, and
        requiring every theme to define another theme's palette would be
        nonsense.

        `components.css` is left to `SharedComponentSheetTests`: the five light
        themes never load it.
        """
        base = set()
        for path in (*_dlux_css(include_themes=False), *_vendor_css()):
            if path != COMPONENTS:
                base |= _tokens_defined_by(path)

        per_theme = {p.stem: _tokens_defined_by(p) for p in _theme_files()}
        self.assertTrue(per_theme, 'no theme files found')

        # Scope matters a second time, now on the reference side: a rule may
        # target a subset of themes, so each token is only required from the
        # themes whose rules actually reference it.
        all_themes = set(per_theme)
        required_from = {}
        for path in _dlux_css(include_themes=False):
            if path == COMPONENTS:
                continue
            css = _strip_comments(path.read_text(encoding='utf-8'))
            for sel, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
                scoped = set(re.findall(r'\.theme-([a-z0-9_-]+)', sel)) & all_themes
                audience = scoped or all_themes
                for name, fallback in REFERENCE.findall(body):
                    if fallback:
                        continue
                    required_from.setdefault(name, set()).update(audience)

        for name in list(required_from):
            if name in base or name in KNOWN_DEAD_TOKENS or name in RUNTIME_SET_TOKENS:
                del required_from[name]

        gaps = {}
        for theme, tokens in per_theme.items():
            missing = sorted(
                name for name, audience in required_from.items()
                if theme in audience and name not in tokens
            )
            if missing:
                gaps[theme] = missing
        self.assertEqual(
            gaps, {},
            'Some themes do not define tokens that only themes can supply. Any '
            'page using one renders with an inherited or initial value instead:\n'
            + '\n'.join(f'  {t}: {", ".join(v)}' for t, v in sorted(gaps.items())),
        )

    def test_every_selectable_theme_declares_a_root_token_block(self):
        """Each theme owns exactly one `:root.theme-<name>` token block.

        The extraction rewrites these blocks wholesale, so it matters that the
        shape is uniform and that the block is addressable by theme name.
        """
        for path in _theme_files():
            css = _strip_comments(path.read_text(encoding='utf-8'))
            blocks = [
                sel for sel, _ in re.findall(r'([^{}]+)\{([^{}]*)\}', css)
                if re.fullmatch(rf':root\.theme-{re.escape(path.stem)}', ' '.join(sel.split()))
            ]
            self.assertEqual(
                len(blocks), 1,
                f'{path.name} should declare exactly one ":root.theme-{path.stem}" '
                f'token block, found {len(blocks)}',
            )


class ThemeSelectorsLiveInThemeFilesTests(SimpleTestCase):
    """A rule for one named theme belongs in that theme's stylesheet.

    Feature CSS styles components for every theme through tokens; a selector
    such as `:root.theme-dark .x` outside `themes/css/` is a second place a
    theme's look is decided.
    """

    THEME_NAMES = 'light|blue|gold|green|red|mono|dark|gothic|retro|neon|prism|aether'

    def test_no_theme_qualified_selectors_outside_theme_files(self):
        named = re.compile(r'(?:(?<=\s)|(?<=^)|(?<=:root)|(?<=\)))\.theme-(%s)(?![\w-])' % self.THEME_NAMES, re.M)
        offenders = []
        for path in sorted((STATIC / 'dlux').rglob('*.css')):
            if THEME_DIR in path.parents or '.min.' in path.name:
                continue
            for prelude in re.findall(r'([^{}]+)\{', _strip_comments(path.read_text(encoding='utf-8'))):
                if named.search(prelude):
                    offenders.append(f'{path.relative_to(STATIC)}: {prelude.strip()[:80]}')
        self.assertEqual(offenders, [])


def _root_tokens(path):
    css = _strip_comments(read_css(path))
    match = re.search(r':root\.theme-%s\s*\{(.*?)\}' % re.escape(path.stem), css, re.S)
    return dict(re.findall(r'(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);', match.group(1))) if match else {}


def _resolve(value, tokens, depth=0):
    value = value.strip()
    ref = re.fullmatch(r'var\(\s*(--[a-zA-Z0-9_-]+)\s*(?:,\s*(.+))?\)', value)
    if ref and depth < 10:
        return _resolve(tokens.get(ref.group(1), ref.group(2) or ''), tokens, depth + 1)
    return value


def _luminance(hex_colour):
    digits = hex_colour.lstrip('#')
    if len(digits) == 3:
        digits = ''.join(c * 2 for c in digits)
    channels = []
    for i in (0, 2, 4):
        c = int(digits[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class OnAccentTokenContrastTests(SimpleTestCase):
    """`--on-primal` is the text colour for a `--primal` fill and
    `--on-primal_dark` for a `--primal_dark` fill (hover/active). Every theme
    declares both, and each pair meets WCAG AA for normal text (4.5:1)."""

    PAIRS = (('--on-primal', '--primal'), ('--on-primal_dark', '--primal_dark'))

    def test_every_theme_pairs_its_accents_with_an_aa_on_accent_colour(self):
        for path in _theme_files():
            tokens = _root_tokens(path)
            for text_token, fill_token in self.PAIRS:
                with self.subTest(theme=path.stem, token=text_token):
                    self.assertIn(text_token, tokens)
                    text = _resolve(tokens[text_token], tokens)
                    fill = _resolve(tokens[fill_token], tokens)
                    self.assertRegex(text, r'^#[0-9a-fA-F]{3,6}$')
                    self.assertRegex(fill, r'^#[0-9a-fA-F]{3,6}$')
                    self.assertGreaterEqual(round(_contrast(text, fill), 2), 4.5, (text, fill))

    def test_the_shared_fallback_declares_both_tokens(self):
        css = _strip_comments((STATIC / 'dlux' / 'base' / 'css' / 'main.css').read_text(encoding='utf-8'))
        root = re.search(r':root\s*\{(.*?)\}', css, re.S).group(1)
        tokens = dict(re.findall(r'(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);', root))
        for text_token, fill_token in self.PAIRS:
            self.assertGreaterEqual(_contrast(tokens[text_token].strip(), tokens[fill_token].strip()), 4.5)

    def test_public_shell_fills_use_the_on_accent_tokens(self):
        css = _strip_comments((STATIC / 'dlux' / 'public' / 'css' / 'public_base.css').read_text(encoding='utf-8'))
        for declaration in (
            '--bs-btn-color: var(--on-primal',
            '--bs-btn-bg: var(--primal',
            '--bs-btn-hover-color: var(--on-primal_dark',
            '--bs-btn-hover-bg: var(--primal_dark',
            '--bs-nav-pills-link-active-color: var(--on-primal',
            '--bs-pagination-active-color: var(--on-primal',
            '--bs-list-group-active-color: var(--on-primal',
        ):
            self.assertIn(declaration, css)

    def test_staff_primary_button_text_uses_the_on_accent_token(self):
        css = (STATIC / 'dlux' / 'base' / 'css' / 'buttons.css').read_text(encoding='utf-8')
        block = re.search(r'\n\.btn-primary\s*\{(.*?)\}', css, re.S).group(1)
        self.assertIn('color: var(--on-primal', block)
        self.assertNotIn('color: #fff', block)


class AccentTextTokenTests(SimpleTestCase):
    """An accent that carries dark ink is too faint to be text on a page: CSS prints
    the accent through `--dlux-accent-text`, which those themes set to a deeper shade."""

    LIGHT = ('light', 'blue', 'gold', 'green', 'red', 'mono')

    def test_the_accent_as_text_is_readable_on_the_page_in_every_theme(self):
        for path in _theme_files():
            tokens = _root_tokens(path)
            page = '#ffffff' if path.stem in self.LIGHT else _resolve(tokens['--body'], tokens)
            for token, fallback in (('--dlux-accent-text', '--primal'), ('--dlux-accent-text_dark', '--primal_dark')):
                with self.subTest(theme=path.stem, token=token):
                    text = _resolve(tokens.get(token, tokens[fallback]), tokens)
                    if path.stem not in self.LIGHT and token.endswith('_dark'):
                        continue  # a dark theme's second accent is a fill, checked rendered in tests-e2e
                    self.assertGreaterEqual(round(_contrast(text, page), 2), 4.5, (text, page))

    def test_package_css_never_prints_the_bare_accent(self):
        bare = re.compile(r'(?<![\w-])color\s*:\s*[^;{}]*var\(\s*--(?:primal|primal_dark|bs-primary)\b[^;{}]*;')
        for path in sorted((STATIC / 'dlux').rglob('*.css')):
            if 'themes' in path.parts:
                continue
            for declaration in bare.findall(_strip_comments(path.read_text(encoding='utf-8'))):
                with self.subTest(path=path.name, declaration=declaration):
                    self.assertIn('--dlux-accent-text', declaration)

    def test_dark_themes_set_light_status_text(self):
        for path in _theme_files():
            if path.stem not in self.LIGHT:
                with self.subTest(theme=path.stem):
                    tokens = _root_tokens(path)
                    for token in ('--dlux-danger-text', '--dlux-success-text', '--dlux-warning-text'):
                        self.assertIn(token, tokens)

    def test_dark_themes_set_every_bootstrap_surface(self):
        """They print light text, and Bootstrap's own values for these are light too."""
        for path in _theme_files():
            if path.stem not in self.LIGHT:
                with self.subTest(theme=path.stem):
                    tokens = _root_tokens(path)
                    for token in ('--bs-body-bg', '--bs-tertiary-bg', '--bs-secondary-bg', '--bs-code-color'):
                        self.assertIn(token, tokens)

    def test_dark_themes_lighten_the_close_button(self):
        for path in _theme_files():
            if path.stem not in self.LIGHT:
                with self.subTest(theme=path.stem):
                    self.assertRegex(
                        effective_css(path.stem),
                        rf':root\.theme-{path.stem} \.btn-close \{{[^}}]*filter: (?:var\(--dlux-btn-close-filter, )?invert\(',
                    )

    def test_emphasis_text_is_only_used_on_its_subtle_badge(self):
        """Dark themes keep Bootstrap's light palette: its emphasis text is dark on dark anywhere else."""
        package = Path(__file__).resolve().parents[1]
        emphasis = re.compile(r'text-(success|warning|danger|info)-emphasis')
        for path in (*(package / 'templates').rglob('*.html'), *(package / 'forms').rglob('*.py')):
            for line in path.read_text(encoding='utf-8').splitlines():
                for status in emphasis.findall(line):
                    with self.subTest(path=path.name, line=line.strip()[:80]):
                        self.assertIn(f'bg-{status}-subtle', line)


class FormActionThemeTests(SimpleTestCase):
    """The modal footer's ✓/✗ actions and the form cards take every colour from theme tokens."""

    def _rules(self, path, needle):
        css = _strip_comments(read_css(path))
        for block in css.split('}'):
            selector, _, body = block.partition('{')
            if needle in selector:
                yield selector.strip(), body

    def test_form_action_and_card_rules_use_no_literal_colours(self):
        path = STATIC / 'dlux' / 'forms' / 'css' / 'form_actions.css'
        rules = list(self._rules(path, '.dlux-form-action')) + list(self._rules(path, '.dlux-form-card'))
        self.assertTrue(rules)
        for selector, body in rules:
            # Literal colours are allowed only as var() fallbacks.
            bare = re.sub(r'var\([^()]*(?:\([^()]*\)[^()]*)*\)', '', body)
            with self.subTest(selector=selector):
                self.assertNotRegex(bare, r'#[0-9a-fA-F]{3,8}\b|rgba?\(\s*\d')

    def test_primary_action_uses_the_primary_fill_and_on_accent_ink(self):
        path = STATIC / 'dlux' / 'forms' / 'css' / 'form_actions.css'
        body = ''.join(b for s, b in self._rules(path, '.dlux-form-action-primary') if 'icon' not in s)
        self.assertIn('var(--primal', body)
        self.assertIn('var(--dlux-btn-primary-end', body)
        self.assertIn('color: var(--on-primal', body)

    def test_themes_do_not_restyle_form_actions_or_cards(self):
        for path in _theme_files():
            for needle in ('dlux-form-action', 'dlux-form-card'):
                for selector, _body in self._rules(path, needle):
                    with self.subTest(theme=path.stem, selector=selector[:80]):
                        stripped = selector.replace(':not(.dlux-form-action .bi)', '').replace(':not(.dlux-form-card-icon .bi)', '')
                        self.assertNotIn(needle, stripped)


class SharedComponentSheetTests(SimpleTestCase):
    """`components.css` dresses the seven large themes; a theme's file sets tokens and
    holds what only that theme does."""

    def test_it_covers_the_themes_that_link_it(self):
        from dlux.themes import THEME_COMPONENTS_CSS, get_builtin_themes

        linking = {theme['slug'] for theme in get_builtin_themes() if theme.get('components_path')}
        self.assertEqual(set(shared_themes()), linking)
        self.assertEqual({theme.get('components_path') for theme in get_builtin_themes()} - {None}, {THEME_COMPONENTS_CSS})
        self.assertEqual(STATIC / THEME_COMPONENTS_CSS, COMPONENTS)

    def test_every_scope_names_shared_themes(self):
        css = _strip_comments(COMPONENTS.read_text(encoding='utf-8'))
        for scope in re.findall(r'&:where\(((?:\.theme-\w+(?:, )?)+)\)', css):
            names = [name.removeprefix('.theme-') for name in split_selectors(scope)]
            with self.subTest(scope=scope):
                self.assertLessEqual(set(names), set(shared_themes()))
                self.assertLess(len(set(names)), len(shared_themes()), 'a scope of every theme is no scope')

    def test_the_ring_of_a_theme_chip_keeps_its_colour(self):
        rings = {
            'dark': '2px solid #343a40',
            'prism': '2px solid rgba(255, 255, 255, 0.14)',
            'aether': '2px solid rgba(255, 255, 255, 0.14)',
            'neon': '2px solid rgba(var(--primal-rgb), 0.3)',
        }
        for slug, ring in rings.items():
            with self.subTest(theme=slug):
                self.assertIn(f'--dlux-theme-preview-outline: {ring};', effective_css(slug))

    def test_every_token_it_reads_reaches_every_theme(self):
        """A token without a fallback is set by the theme, by the sheet, or by the base styles."""
        elsewhere = set()
        for path in (*_dlux_css(include_themes=False), *_vendor_css()):
            if path != COMPONENTS:
                elsewhere |= _tokens_defined_by(path)
        for slug in shared_themes():
            css = effective_css(slug)
            # A value may itself be a fallback: only a reference with no comma after its name counts.
            missing = {
                name for name, fallback in REFERENCE.findall(css) if not fallback
            } - set(DEFINITION.findall(css)) - elsewhere
            with self.subTest(theme=slug):
                self.assertEqual(sorted(missing), [])

    def test_no_theme_sets_a_token_nobody_reads(self):
        everything = '\n'.join(
            path.read_text(encoding='utf-8')
            for path in (Path(__file__).resolve().parents[1]).rglob('*')
            if path.is_file() and path.suffix in {'.css', '.js', '.html'} and 'tests' not in path.parts
        )
        read = set(re.findall(r'var\(\s*(--dlux-[\w-]+)', everything)) | set(re.findall(r"getPropertyValue\(\s*['\"](--[\w-]+)", everything))
        for slug in shared_themes():
            own = _strip_comments((THEME_DIR / f'{slug}.css').read_text(encoding='utf-8'))
            root = re.search(r':root\.theme-%s\s*\{([^{}]*)\}' % slug, own).group(1)
            with self.subTest(theme=slug):
                self.assertEqual(sorted({t for t in DEFINITION.findall(root) if t.startswith('--dlux-')} - read), [])

    def test_a_rule_most_themes_share_is_not_repeated_in_their_files(self):
        """The same selector and property in four of the seven files belongs in the shared sheet."""
        seen = {}
        for slug in shared_themes():
            css = _strip_comments((THEME_DIR / f'{slug}.css').read_text(encoding='utf-8'))
            for prelude, body in re.findall(r'([^{}]+)\{([^{}]*)\}', css):
                for selector in split_selectors(prelude):
                    if f':root.theme-{slug} ' not in selector:
                        continue
                    for name in re.findall(r'(?:^|;)\s*([a-z-]+)\s*:', body):
                        seen.setdefault((selector.replace(f'.theme-{slug}', ''), name), set()).add(slug)
        self.assertEqual({key: sorted(slugs) for key, slugs in seen.items() if len(slugs) > 3}, {})
