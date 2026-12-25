"""The public modal: ``dlux/public/modal.html`` and ``dlux/public/js/public_modal.js``.

It runs on ``dlux/public_base.html`` under ``script-src 'self'; style-src 'self'``,
so the include renders server-side labels and a same-origin script, nothing
inline, and its width comes from the public page settings. Its behaviour in a
browser (open, Back, close, focus, RTL) is covered by
``tests-e2e/public_modal.test.mjs``.
"""

import re
from pathlib import Path

from django.core.management import call_command
from django.http import HttpResponse
from django.template import engines
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import include, path
from django.views.generic import TemplateView

from dlux.models import SystemSettings
from dlux.system.normalizers import normalize_homepage_config, normalize_public_root_config

DLUX = Path(__file__).resolve().parents[1]
SCRIPT = DLUX / 'static' / 'dlux' / 'public' / 'js' / 'public_modal.js'
STYLESHEET = DLUX / 'static' / 'dlux' / 'public' / 'css' / 'public_base.css'
INCLUDE = DLUX / 'templates' / 'dlux' / 'public' / 'modal.html'


LIST_PAGE = """{% extends "dlux/public_base.html" %}
{% block content %}<ul class="list-unstyled">
<li><a href="/catalogue/item/1/" data-dlux-public-modal>First service</a></li>
<li><a href="/catalogue/item/2/">Second service</a></li>
</ul>{% endblock %}
{% block scripts %}{% include "dlux/public/modal.html" %}{% endblock %}"""

ITEM_PAGE = """{% extends "dlux/public_base.html" %}
{% block title %}Service {{ item }}{% endblock %}
{% block content %}<article data-dlux-public-modal-body>
<h1 data-dlux-public-modal-title>Service {{ item }}</h1>
<p>Details for service {{ item }}.</p>
</article>{% endblock %}
{% block scripts %}{% include "dlux/public/modal.html" %}{% endblock %}"""


def _page(source):
    def view(request, **kwargs):
        return HttpResponse(engines['django'].from_string(source).render(kwargs, request))
    return view


urlpatterns = [
    path('catalogue/', _page(LIST_PAGE)),
    path('catalogue/item/<int:item>/', _page(ITEM_PAGE)),
    path('storefront/', TemplateView.as_view(template_name='dlux/public_base.html')),
    path('', include('dlux.urls')),
]


def _configure(**public):
    record = SystemSettings.load()
    record.is_configured = True
    record.allowed_themes = ['light', 'dark']
    record.default_theme = 'light'
    record.homepage_config = {
        **(record.homepage_config or {}),
        'public': {'enabled': True, 'title': 'Citizen Services', 'theme': 'dark', **public},
    }
    record.save()


@override_settings(ROOT_URLCONF='dlux.tests.test_public_modal')
class PublicModalTemplateTests(TestCase):
    def setUp(self):
        _configure()

    def _get(self, url, language=None):
        if language:
            session = self.client.session
            session['lang'] = language
            session.save()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_include_adds_a_dialog_and_one_same_origin_script(self):
        html = self._get('/catalogue/')
        self.assertEqual(html.count('data-dlux-public-modal-dialog'), 1)
        self.assertIn('aria-labelledby="dluxPublicModalTitle"', html)
        scripts = re.findall(r'<script\b[^>]*>', html)
        self.assertEqual(len(scripts), 1)
        self.assertRegex(
            scripts[0], r'^<script src="[^"]*/dlux/public/js/public_modal\.js\?v=[^"]+" nonce="[^"]*" defer>$'
        )

    def test_the_page_still_passes_a_policy_without_inline_code(self):
        html = self._get('/catalogue/')
        self.assertIsNone(re.search(r'<script\b(?![^>]*\bsrc=)[^>]*>', html))
        self.assertNotIn('<style', html)
        self.assertIsNone(re.search(r'\sstyle\s*=', html))
        self.assertIsNone(re.search(r'\son[a-z]+\s*=', html, re.I))
        self.assertNotIn('javascript:', html)
        for marker in ('dlux-strings-data', 'user-prefs-data', 'dlux-config-data', 'application/json'):
            self.assertNotIn(marker, html)

    def test_labels_are_rendered_in_the_visitor_language(self):
        english = self._get('/catalogue/')
        self.assertIn('aria-label="Close"', english)
        self.assertIn('Loading…', english)
        arabic = self._get('/catalogue/', language='ar')
        self.assertIn('dir="rtl"', arabic)
        self.assertIn('aria-label="إغلاق"', arabic)
        self.assertIn('جارٍ التحميل…', arabic)

    def test_the_width_follows_the_public_page_settings(self):
        self.assertIn('data-dlux-public-modal-size="standard"', self._get('/catalogue/'))
        _configure(modal_size='wide')
        self.assertIn('data-dlux-public-modal-size="wide"', self._get('/catalogue/'))
        _configure(modal_size='"><script>')
        self.assertIn('data-dlux-public-modal-size="standard"', self._get('/catalogue/'))

    def test_an_item_page_renders_whole_with_its_marked_fragment(self):
        html = self._get('/catalogue/item/7/')
        self.assertIn('<title>Service 7</title>', html)
        self.assertIn('data-dlux-public-modal-body', html)
        self.assertIn('data-dlux-public-modal-title', html)
        self.assertEqual(html.count('data-dlux-public-modal-dialog'), 1)

    def test_the_shell_without_the_include_is_unchanged(self):
        html = self._get('/storefront/')
        self.assertNotIn('data-dlux-public-modal', html)
        self.assertNotIn('<script', html)


class PublicModalMigrationTests(TestCase):
    def test_the_models_need_no_migration(self):
        call_command('makemigrations', 'dlux', check=True, dry_run=True, verbosity=0)


class PublicModalSettingsTests(SimpleTestCase):
    def test_the_size_does_not_change_the_column_default(self):
        field = SystemSettings._meta.get_field('homepage_config')
        self.assertNotIn('modal_size', field.db_default['public'])
        self.assertEqual(SystemSettings().homepage_config['public']['modal_size'], 'standard')

    def test_the_size_defaults_to_standard_and_rejects_unknown_values(self):
        self.assertEqual(normalize_homepage_config({})['public']['modal_size'], 'standard')
        self.assertEqual(normalize_homepage_config({'public': {'modal_size': 'huge'}})['public']['modal_size'], 'standard')
        self.assertEqual(normalize_homepage_config({'public': {'modal_size': 'compact'}})['public']['modal_size'], 'compact')

    def test_the_legacy_flat_key_maps_to_the_homepage_key(self):
        self.assertEqual(normalize_public_root_config({'public_root_modal_size': 'wide'})['public_root_modal_size'], 'wide')
        self.assertEqual(normalize_homepage_config({'public_root_modal_size': 'wide'})['public']['modal_size'], 'wide')


class PublicModalStaticTests(SimpleTestCase):
    def test_the_script_is_an_isolated_strict_file(self):
        source = SCRIPT.read_text(encoding='utf-8')
        body = re.sub(r'/\*.*?\*/', '', source, flags=re.S)
        self.assertTrue(body.strip().startswith('(function () {'))
        self.assertIn("'use strict';", body)
        self.assertTrue(body.strip().endswith('}());'))
        for forbidden in (
            'eval(', 'new Function', 'innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write',
            "setAttribute('style'", '.style.', 'window.Dlux', 'window.dlux', 'DLUX_STRINGS', 'USER_PREFS',
        ):
            self.assertNotIn(forbidden, body, forbidden)
        self.assertIsNone(re.search(r'set(Timeout|Interval)\(\s*[\'"`]', body))
        self.assertIsNone(re.search(r'^\s*(var|let|const)\s', source.split('(function () {', 1)[0], re.M))

    def test_the_script_cleans_fetched_markup_and_keeps_to_its_origin(self):
        source = SCRIPT.read_text(encoding='utf-8')
        self.assertIn('new DOMParser()', source)
        self.assertIn("credentials: 'same-origin'", source)
        self.assertIn('[data-dlux-public-modal-body]', source)
        self.assertIn("!doc.querySelector('[data-dlux-public-modal-dialog]')", source)
        for dropped in ('script', 'style', 'base', 'animate', 'set'):
            self.assertRegex(source, rf"DROPPED = '[^']*\b{dropped}\b")
        self.assertIn("name.startsWith('on') || name === 'style'", source)
        self.assertIn("value.startsWith('javascript:')", source)
        self.assertIn('location.assign(href)', source)
        self.assertIn("Object.getOwnPropertyDescriptor(Element.prototype, 'attributes')", source)
        self.assertIn('Content-Disposition', source)

    def test_the_stylesheet_mirrors_in_rtl(self):
        css = STYLESHEET.read_text(encoding='utf-8')
        modal = css.split('/* Public modal', 1)[1]
        self.assertIsNone(re.search(r'(?<![\w-])(left|right)\s*:', modal))
        self.assertIsNone(re.search(r'(margin|padding|border)-(left|right)\b', modal))
        self.assertRegex(modal, r'background: linear-gradient\(var\(--body, #f8fafc\), var\(--body, #f8fafc\)\), #fff;')
        for size, width in (('compact', '800px'), ('standard', '1140px'), ('wide', 'min(96vw, 1480px)')):
            self.assertRegex(modal, rf'data-dlux-public-modal-size="{size}"\][^{{]*\{{\s*max-width: {re.escape(width)};')

    def test_the_include_carries_no_inline_code(self):
        html = INCLUDE.read_text(encoding='utf-8')
        self.assertIsNone(re.search(r'\sstyle\s*=', html))
        self.assertIsNone(re.search(r'\son[a-z]+\s*=', html, re.I))
        self.assertIsNone(re.search(r'<script\b(?![^>]*\bsrc=)', html))
