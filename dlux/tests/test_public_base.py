"""The thin public shell, ``dlux/public_base.html``, and its font stylesheet.

The shell is for citizen-facing pages under a strict content security policy. It
follows System Settings' public page settings, renders the same for every
visitor, and carries no configuration, URL map, preferences, strings or staff
scripts, and nothing inline.
"""

import re

from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.template import TemplateSyntaxError, engines
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import include, path
from django.views.generic import TemplateView

from dlux.models import SystemSettings

NAV_PAGE = '''{% extends "dlux/public_base.html" %}
{% block nav %}<a href="/shop/" aria-current="page">Shop &amp; more</a>
<a href="/find/">{{ request.GET.q }}</a>{% endblock %}'''
EMPTY_NAV_PAGE = '''{% extends "dlux/public_base.html" %}
{% block nav %}
    {# Nothing for this visitor. #}{% if False %}<a href="/staff/">Staff</a>{% endif %}
{% endblock %}'''


def _page(source, **context):
    def view(request):
        template = engines['django'].from_string(source)
        return HttpResponse(template.render({
            name: engines['django'].from_string(value).template for name, value in context.items()
        }, request))
    return view


urlpatterns = [
    path('storefront/', TemplateView.as_view(template_name='dlux/public_base.html')),
    path('nav/', _page(NAV_PAGE)),
    path('nav/empty/', _page(EMPTY_NAV_PAGE)),
    path('nav/more/', _page(
        '{% extends middle %}{% block nav %}{{ block.super }}<a href="/contact/">Contact</a>{% endblock %}',
        middle=NAV_PAGE,
    )),
    path('lean/', _page(
        '{% extends middle %}{% block lean_page %}yes{% endblock %}', middle=NAV_PAGE,
    )),
    path('lean/empty/', _page(
        '{% extends middle %}{% block lean_page %} {% if False %}yes{% endif %} {% endblock %}', middle=NAV_PAGE,
    )),
    path('nav/header/', _page(
        '{% extends middle %}{% block header %}<header>Own header</header>{% endblock %}', middle=NAV_PAGE,
    )),
    path('', include('dlux.urls')),
]

RUNTIME_BLOCKS = (
    'dlux-config-data', 'dlux-url-data', 'user-prefs-data', 'dlux-strings-data',
    'dlux-theme-names', 'dlux-font-families', 'application/json', 'csrf-token',
)


def _configure(**public):
    record = SystemSettings.load()
    record.is_configured = True
    record.allowed_themes = ['light', 'dark', 'gold']
    record.default_theme = 'light'
    record.allowed_fonts = ['cairo', 'changa']
    record.default_fonts = {'en': 'cairo', 'ar': 'changa'}
    record.email_config = {**(record.email_config or {}), 'host': 'smtp.sentinel.example'}
    record.homepage_config = {
        **(record.homepage_config or {}),
        'public': {
            'enabled': True,
            'title': 'Citizen Services',
            'meta_description': 'Find a public service',
            'theme': 'dark',
            'show_titlebar': True,
            **public,
        },
    }
    record.save()


@override_settings(ROOT_URLCONF='dlux.tests.test_public_base')
class PublicBaseTests(TestCase):
    def setUp(self):
        _configure()

    def _page(self, language=None, address='/storefront/'):
        if language:
            session = self.client.session
            session['lang'] = language
            session.save()
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_page_carries_no_runtime_data(self):
        html = self._page()
        for marker in RUNTIME_BLOCKS:
            self.assertNotIn(marker, html)
        self.assertNotIn('smtp.sentinel.example', html)

    def test_a_lean_page_leaves_bootstrap_out(self):
        _configure(theme='dark', show_titlebar=True)
        usual, lean, empty = (self._page(address=address) for address in ('/nav/', '/lean/', '/lean/empty/'))
        self.assertEqual(empty, usual)
        for part in ('bootstrap/', 'themes/css/components.css'):
            self.assertIn(part, usual)
            self.assertNotIn(part, lean)
        self.assertNotIn('public/css/lean.css', usual)
        self.assertLess(lean.index('public/css/lean.css'), lean.index('themes/css/dark.css'))
        self.assertLess(lean.index('themes/css/dark.css'), lean.index('public/css/public_base.css'))
        self.assertEqual(lean.split('<body', 1)[1], usual.split('<body', 1)[1])

    def test_the_page_passes_a_policy_without_inline_code(self):
        html = self._page()
        self.assertNotIn('<script', html)
        self.assertNotIn('<style', html)
        self.assertIsNone(re.search(r'\sstyle\s*=', html))
        self.assertIsNone(re.search(r'\son[a-z]+\s*=', html, re.I))
        self.assertNotIn('javascript:', html)
        self.assertNotIn('nonce', html)

    def test_public_page_settings_shape_the_page(self):
        html = self._page()
        self.assertIn('<title>Citizen Services</title>', html)
        self.assertIn('<meta name="description" content="Find a public service">', html)
        self.assertIn('class="theme-dark"', html)
        self.assertRegex(html, r'href="[^"]*dlux/themes/css/dark\.css')
        self.assertLess(html.index('dlux/themes/css/components.css'), html.index('dlux/themes/css/dark.css'))
        self.assertIn('class="dlux-public-header"', html)
        self.assertIn('href="/fonts/cairo.css"', html)

    def test_the_header_links_to_the_public_address_only_while_the_page_is_on(self):
        for enabled, home in ((True, '/welcome/'), (False, '/')):
            _configure(enabled=enabled, separate_url=True, url='/welcome/')
            with self.subTest(enabled=enabled):
                self.assertIn(f'<a class="dlux-public-brand" href="{home}">', self._page())

    def test_a_hidden_public_titlebar_hides_the_header(self):
        _configure(show_titlebar=False)
        self.assertNotIn('dlux-public-header', self._page())

    def test_without_a_public_theme_the_system_default_applies(self):
        _configure(theme='')
        self.assertIn('class="theme-light"', self._page())

    def test_arabic_renders_right_to_left_with_its_default_font(self):
        html = self._page(language='ar')
        self.assertIn('lang="ar" dir="rtl"', html)
        self.assertIn('bootstrap.rtl.min.css', html)
        self.assertIn('انتقل إلى المحتوى', html)
        self.assertIn('href="/fonts/changa.css"', html)

    def test_a_signed_in_visitor_gets_the_same_page(self):
        anonymous = self._page()
        user = get_user_model().objects.create_superuser('shell-admin', 'shell@example.org', 'pw-for-tests-only')
        user.profile.preferences = {'theme': 'gold', 'font': 'changa'}
        user.profile.save()
        self.client.force_login(user)
        self.assertEqual(self._page(), anonymous)


    def test_header_links_come_with_a_menu_button_and_one_script(self):
        html = self._page(address='/nav/')
        self.assertIn('class="dlux-public-header dlux-public-header--nav"', html)
        self.assertIn('<nav class="dlux-public-nav" aria-label="Main menu"', html)
        self.assertRegex(html, r'<button type="button" class="dlux-public-nav__toggle" aria-expanded="false" '
                               r'aria-controls="dluxPublicNavLinks" aria-label="Menu" [^>]*hidden>')
        self.assertRegex(html, r'id="dluxPublicNavLinks"[^>]*><a href="/shop/" aria-current="page">Shop &amp; more</a>')
        self.assertEqual(re.findall(r'<script[^>]*src="([^"?]*)', html), ['/static/dlux/public/js/public_nav.js'])
        self.assertRegex(html, r'<script src="[^"]*public_nav\.js[^"]*" nonce="[^"]*"></script>')
        self.assertIsNone(re.search(r'\sstyle\s*=|\son[a-z]+\s*=|<style', html, re.I))

    def test_header_links_are_escaped_as_in_any_block(self):
        html = self._page(address='/nav/?q=<script>alert(1)</script>')
        self.assertIn('<a href="/find/">&lt;script&gt;alert(1)&lt;/script&gt;</a>', html)
        self.assertNotIn('<script>', html)

    def test_header_links_in_arabic(self):
        html = self._page(language='ar', address='/nav/')
        self.assertIn('aria-label="القائمة الرئيسية"', html)
        self.assertIn('aria-label="القائمة"', html)

    def test_an_empty_nav_block_leaves_the_page_as_it_is(self):
        self.assertEqual(self._page(address='/nav/empty/'), self._page())
        self.assertNotIn('dlux-public-nav', self._page())

    def test_a_page_adds_to_the_links_of_its_own_base(self):
        html = self._page(address='/nav/more/')
        self.assertRegex(html, r'(?s)Shop &amp; more</a>.*<a href="/contact/">Contact</a></div>')
        self.assertEqual(html.count('<nav '), 1)

    def test_links_follow_the_header_they_stand_in(self):
        self.assertNotIn('public_nav.js', self._page(address='/nav/header/'))
        _configure(show_titlebar=False)
        html = self._page(address='/nav/')
        self.assertNotIn('Shop', html)
        self.assertNotIn('<script', html)


class CaptureTagTests(SimpleTestCase):
    def _render(self, source):
        return engines['django'].from_string('{% load dlux_tags %}' + source).render()

    def test_whitespace_counts_as_nothing(self):
        source = '{%% dlux_capture part %%}%s{%% enddlux_capture %%}[{{ part }}]{%% if part %%}yes{%% endif %%}'
        self.assertEqual(self._render(source % ' \n '), '[]')
        self.assertEqual(self._render(source % ' <b>x</b>'), '[ <b>x</b>]yes')

    def test_it_takes_one_name(self):
        for arguments in ('', ' one two', ' "text"'):
            with self.subTest(arguments=arguments), self.assertRaises(TemplateSyntaxError):
                self._render('{% dlux_capture' + arguments + ' %}x{% enddlux_capture %}')


@override_settings(ROOT_URLCONF='dlux.tests.test_public_base')
class FontStylesheetTests(TestCase):
    def setUp(self):
        _configure()

    def test_an_allowed_font_is_served_as_css(self):
        response = self.client.get('/fonts/changa.css')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/css; charset=utf-8')
        self.assertEqual(response['Cache-Control'], 'public, max-age=3600')
        self.assertNotIn('Set-Cookie', response.headers)
        css = response.content.decode()
        self.assertEqual(css.count('@font-face'), 3)
        self.assertIn("font-family:'Changa'", css)
        self.assertIn("--dlux-main-font:'Changa',sans-serif", css)

    def test_a_font_settings_do_not_allow_is_not_served(self):
        self.assertEqual(self.client.get('/fonts/readex_pro.css').status_code, 404)
        self.assertEqual(self.client.get('/fonts/unknown.css').status_code, 404)

    def test_only_reads_are_accepted(self):
        self.assertEqual(self.client.post('/fonts/cairo.css').status_code, 405)

    def test_unsafe_names_and_urls_never_reach_the_stylesheet(self):
        from dlux.fonts import font_stylesheet_css

        self.assertIsNone(font_stylesheet_css({'family': "X'}body{color:red", 'variants': []}))
        css = font_stylesheet_css({
            'family': 'Safe',
            'variants': [
                {'weight': 400, 'url': "/fonts/a.woff2') ; x:url('http://evil"},
                {'weight': 700, 'url': '/static/fonts/b.woff2'},
            ],
        })
        self.assertEqual(css.count('@font-face'), 1)
        self.assertIn("url('/static/fonts/b.woff2')", css)

    @override_settings(STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'dlux.static_storage.VersionedStaticFilesStorage'},
    })
    def test_versioned_static_urls_keep_every_variant(self):
        from dlux.static_storage import release_revision

        css = self.client.get('/fonts/changa.css').content.decode()
        self.assertEqual(css.count('@font-face'), 3)
        self.assertIn(f".woff2?v={release_revision()}') format('woff2')", css)

    def test_only_a_plain_revision_query_is_accepted(self):
        from dlux.fonts import font_stylesheet_css

        css = font_stylesheet_css({
            'family': 'Safe',
            'variants': [
                {'weight': 400, 'url': '/static/fonts/a.woff2?v=1.17.1-2.0.0'},
                {'weight': 500, 'url': "/static/fonts/b.woff2?v=1')x"},
                {'weight': 600, 'url': '/static/fonts/c.woff2?v=1&x=2'},
                {'weight': 700, 'url': '/static/fonts/d.woff2?x=1'},
            ],
        })
        self.assertEqual(css.count('@font-face'), 1)
        self.assertIn("url('/static/fonts/a.woff2?v=1.17.1-2.0.0')", css)
