"""Keep the manual navigable and free of release narration.

The manual (``docs/``, the root README and the tool READMEs) describes current
behaviour. Release history belongs in ``CHANGELOG.md``; these checks fail when
links rot, a doc drops out of the index, or prerelease notes creep back in.
"""
import re
import unicodedata
from pathlib import Path

from django.test import SimpleTestCase, TestCase

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS = REPO_ROOT / 'docs'

ROOT_DOCS = ('README.md', 'WHATS_NEW.md', 'CONTRIBUTING.md', 'SECURITY.md', 'CODE_OF_CONDUCT.md')

# Docs whose subject is versions themselves.
VERSIONED_DOCS = {'RELEASING.md', 'deprecation-countdown.md', 'stack-schema.md'}

FENCE = re.compile(r'^(```|~~~).*?^\1', re.M | re.S)
INLINE_CODE = re.compile(r'`[^`\n]*`')
HEADING = re.compile(r'^#{1,6}\s+(.+?)\s*#*\s*$', re.M)
PICTURE = re.compile(r'!\[([^\]]*)\]\(\s*<?([^)\s>]+)')
HTML_PICTURE = re.compile(r'<img\s[^>]*>')
LINK = re.compile(r'!?\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)')
HTML_ANCHOR = re.compile(r'<a\s+(?:name|id)="([^"]+)"')
PRERELEASE = re.compile(r'\bv?\d+\.\d+\.\d+(?:a|b|rc)\d+\b')
NARRATION = re.compile(r'\bunreleased\b', re.I)
# The manual is public: no working files, no folders of a developer's computer, no names of
# private repositories. `.xclude/` is named only where it is Composer's folder on a server.
INTERNAL = re.compile(r'tracker\.md|/Users/|~/Desktop|\.claude\b|`project-[a-z]+(?:-[a-z]+)*`|`?\.xclude\b')
XCLUDE_DOCS = {
    'composer-agent.md', 'deployment-configuration.md', 'developer-guide.md', 'inline-updater.md', 'reference.md',
}
# The root README is PyPI's long description, where relative links resolve against
# pypi.org and break, so it links into the repository by absolute URL. Those links
# are checked against this checkout like relative ones.
REPO_LINK = re.compile(r'^https://github\.com/debeski/django-lux/(?:blob|tree)/main/(.*)$')
# Its pictures are absolute too: raw files of `main`.
RAW_LINK = re.compile(r'^https://raw\.githubusercontent\.com/debeski/django-lux/main/(.*)$')
SCHEME = re.compile(r'^[a-z][a-z0-9+.-]*:', re.I)


def manual_files():
    files = [REPO_ROOT / name for name in ROOT_DOCS if (REPO_ROOT / name).exists()]
    files += sorted(DOCS.rglob('*.md'))
    files += sorted(REPO_ROOT.glob('tools/*/README.md'))
    tests_e2e = REPO_ROOT / 'tests-e2e' / 'README.md'
    if tests_e2e.exists():
        files.append(tests_e2e)
    return files


def slugify(heading):
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', heading)
    text = text.replace('`', '').strip().lower()
    text = ''.join(
        ch for ch in text
        if ch in ' -_' or unicodedata.category(ch)[0] in 'LNM'
    )
    return text.replace(' ', '-')


def anchors_of(path):
    source = FENCE.sub('', path.read_text(encoding='utf-8'))
    found, seen = set(HTML_ANCHOR.findall(source)), {}
    for heading in HEADING.findall(source):
        slug = slugify(heading)
        if slug in seen:
            seen[slug] += 1
            found.add(f'{slug}-{seen[slug]}')
        else:
            seen[slug] = 0
            found.add(slug)
    return found


def links_of(path):
    source = INLINE_CODE.sub('', FENCE.sub('', path.read_text(encoding='utf-8')))
    return LINK.findall(source)


def pictures_of(path):
    """``(alt text, target)`` of every picture on a page."""
    source = INLINE_CODE.sub('', FENCE.sub('', path.read_text(encoding='utf-8')))
    attribute = lambda tag, name: (re.search(rf'\b{name}="([^"]*)"', tag) or ['', ''])[1]
    return PICTURE.findall(source) + [
        (attribute(tag, 'alt'), attribute(tag, 'src')) for tag in HTML_PICTURE.findall(source)
    ]


def prose_of(path):
    return FENCE.sub('', path.read_text(encoding='utf-8'))


class DocsHygieneTests(SimpleTestCase):
    def setUp(self):
        if not DOCS.is_dir():
            self.skipTest('source documentation is not installed')

    def test_relative_links_and_anchors_resolve(self):
        anchor_cache, broken = {}, []
        for path in manual_files():
            for target in links_of(path):
                repo_link = REPO_LINK.match(target) or RAW_LINK.match(target)
                if repo_link:
                    base, local = REPO_ROOT, repo_link.group(1)
                elif SCHEME.match(target):
                    continue
                else:
                    base, local = path.parent, target
                file_part, _, anchor = local.partition('#')
                resolved = (base / file_part).resolve() if file_part else path
                rel = path.relative_to(REPO_ROOT)
                if not resolved.exists():
                    broken.append(f'{rel} -> {target} (missing file)')
                    continue
                if anchor and resolved.suffix == '.md':
                    if resolved not in anchor_cache:
                        anchor_cache[resolved] = anchors_of(resolved)
                    if anchor not in anchor_cache[resolved]:
                        broken.append(f'{rel} -> {target} (missing anchor)')
        self.assertEqual(broken, [])

    def test_readme_links_work_on_pypi(self):
        relative = [
            target for target in links_of(REPO_ROOT / 'README.md')
            if not SCHEME.match(target)
        ]
        self.assertEqual(relative, [])

    def test_every_doc_is_in_the_index(self):
        index = DOCS / 'README.md'
        linked = {
            (index.parent / target.partition('#')[0]).resolve()
            for target in links_of(index)
            if target.partition('#')[0]
        }
        missing = sorted(
            path.name for path in DOCS.glob('*.md')
            if path != index and path.resolve() not in linked
        )
        self.assertEqual(missing, [])

    def test_nothing_internal_is_published(self):
        hits = []
        for path in manual_files():
            found = INTERNAL.findall(path.read_text(encoding='utf-8'))
            if path.parent == DOCS and path.name in XCLUDE_DOCS:
                found = [hit for hit in found if '.xclude' not in hit]
            hits += [f'{path.relative_to(REPO_ROOT)}: {hit}' for hit in found]
        self.assertEqual(hits, [])

    def test_every_settings_page_is_in_its_parent(self):
        parent = DOCS / 'system-configuration.md'
        linked = {(DOCS / target.partition('#')[0]).resolve() for target in links_of(parent)}
        self.assertEqual([page.name for page in (DOCS / 'settings').glob('*.md') if page.resolve() not in linked], [])

    def test_pictures_exist_are_used_and_have_alt_text(self):
        used, wrong = set(), []
        for path in manual_files():
            for alt, target in pictures_of(path):
                rel = path.relative_to(REPO_ROOT)
                raw = RAW_LINK.match(target)
                if SCHEME.match(target) and not raw:
                    continue
                file = (REPO_ROOT / raw[1] if raw else path.parent / target).resolve()
                used.add(file)
                if not file.is_file():
                    wrong.append(f'{rel} -> {target} (missing picture)')
                if len(alt.strip()) < 12:
                    wrong.append(f'{rel} -> {target} (no useful alt text)')
        self.assertEqual(wrong, [])
        unused = sorted(file.name for file in (DOCS / 'images').iterdir() if file.resolve() not in used)
        self.assertEqual(unused, [])

    def test_manual_has_no_prerelease_narration(self):
        hits = []
        for path in manual_files():
            if path.parent == DOCS and path.name in VERSIONED_DOCS:
                continue
            prose = prose_of(path)
            rel = path.relative_to(REPO_ROOT)
            hits += [f'{rel}: {m}' for m in PRERELEASE.findall(prose) + NARRATION.findall(prose)]
        self.assertEqual(hits, [])


#: The page of each System Settings step, by the step's slug (``SETUP_STEPS``).
SETTINGS_PAGES = {
    'branding': 'branding', 'languages': 'languages', 'email': 'email', 'security': 'access-and-security',
    'appearance': 'themes-and-fonts', 'titlebar': 'titlebar', 'sidebar': 'sidebar', 'bottom_bar': 'bottom-bar', 'navbar': 'navbar',
    'ribbon': 'ribbon', 'tables': 'tables', 'layout': 'components', 'homepage': 'home-and-public-pages',
    'login_page': 'login-page', 'profile': 'profile-page', 'search': 'global-search',
    'notifications': 'notifications', 'logging': 'logging', 'backups': 'system-backup', 'extras': 'extra-features',
}


class SettingsPagesTests(TestCase):
    """Every control of System Settings is explained on the page of its step."""

    def setUp(self):
        if not DOCS.is_dir():
            self.skipTest('source documentation is not installed')

    def test_every_field_is_explained(self):
        from dlux.forms import SystemSettingsForm
        from dlux.models import SystemSettings
        from dlux.system.constants import SETUP_STEPS

        slugs = [step[0] for step in SETUP_STEPS]
        self.assertEqual(sorted(SETTINGS_PAGES), sorted(slugs))
        form = SystemSettingsForm(instance=SystemSettings.load(), mode='setup')
        missing = []
        for name, field in form.fields.items():
            if field.widget.is_hidden:
                continue
            step = form.field_steps.get(name)
            page = DOCS / 'settings' / f"{SETTINGS_PAGES[slugs[step or 0]]}.md"
            # A text per language is explained once: `login_hero_message_en`.
            names = {name, re.sub(r'_[a-z]{2}$', '', name)}
            if not any(f'`{key}`' in page.read_text(encoding='utf-8') for key in names):
                missing.append(f'{page.name}: {name}')
        self.assertEqual(missing, [])
