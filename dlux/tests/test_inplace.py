"""In-place navigation: which pages say they may be switched without a load.

The browser side is covered by tests-e2e/inplace.test.mjs.
"""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

import json
import re
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.conf.urls.i18n import i18n_patterns
from django.urls import include, path, re_path
from django.utils import translation
from django.views.generic import TemplateView, View

from dlux import inplace, options
from dlux.models import SystemSettings

PAGE = {'user_profile': 'dlux/users/profile.html'}


@inplace.inplace_page
class ShopView(TemplateView):
    template_name = 'shop/page.html'


@inplace.inplace_page(template='shop/page.html')
def shop_item(request, pk, name='-'):
    return render(request, 'shop/other.html' if 'other' in request.GET else 'shop/page.html')


class NewShopView(ShopView):
    template_name = 'shop/other.html'


def unmarked(request, **kwargs):
    return render(request, 'shop/page.html')


urlpatterns = [
    path('shop/', include([
        path('', ShopView.as_view()),
        path('item/<int:pk>/', shop_item),
        path('item-a.b/<int:pk>/<slug:name>/', shop_item),
        path('unmarked/', unmarked),
        path('new/', NewShopView.as_view()),
        path('tag/all/', unmarked),
        path('tag/<int:pk>/print/', unmarked),
        path('tag/<slug:pk>/', shop_item),
        path('tag/late/', unmarked),
        path('منتجات/<int:pk>/', shop_item),
        re_path(r'^old/(?P<pk>\d+)/$', shop_item),
    ])),
    path('', include('dlux.urls')),
    *i18n_patterns(path('local/', shop_item, {'pk': 1}), prefix_default_language=False),
]

MARK = re.compile(r'<script id="dlux-inplace-page" type="application/json">(.*?)</script>', re.S)


def _with_templates(folder):
    return override_settings(TEMPLATES=[{**settings.TEMPLATES[0], 'DIRS': [folder]}])


class MarkedPageCase(TestCase):
    def setUp(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        cache.clear()
        user = get_user_model().objects.create_superuser('inplace-admin', 'inplace@example.com', 'pw-for-tests-only')
        self.client = Client()
        self.client.force_login(user)


class PageMarkTests(MarkedPageCase):
    def _page(self):
        response = self.client.get('/accounts/profile/')
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def _assert_unmarked(self, html):
        self.assertNotIn('dlux-inplace-page', html)
        self.assertNotIn('data-dlux-inplace-region', html)
        self.assertNotIn('data-dlux-inplace-label', html)
        self.assertNotIn('base/js/inplace.js', html)

    def test_on_by_default_and_off_when_the_site_says_so(self):
        self.assertRegex(self._page(), MARK)
        with override_settings(DLUX_INPLACE_NAVIGATION=False):
            self._assert_unmarked(self._page())

    @override_settings(DLUX_INPLACE_NAVIGATION=True)
    def test_a_page_that_is_not_listed_has_no_mark(self):
        with mock.patch.dict(inplace.READY_PAGES, clear=True):
            self._assert_unmarked(self._page())

    @override_settings(DLUX_INPLACE_NAVIGATION=True)
    @mock.patch.dict(inplace.READY_PAGES, {**PAGE, 'no_such_page': 'dlux/users/profile.html'}, clear=True)
    def test_a_listed_page_names_the_addresses_to_ask_for(self):
        html = self._page()
        self.assertEqual(json.loads(MARK.search(html).group(1)), {'paths': ['/accounts/profile/'], 'patterns': []})
        self.assertIn('base/js/inplace.js', html)
        self.assertEqual(
            re.findall(r'data-dlux-inplace-region="([\w-]+)"', html), ['modals', 'form-tools', 'scripts', 'tools'])
        self.assertEqual(re.findall(r'data-dlux-inplace-label="([\w-]+)"', html),
                         ['icon', 'manifest', 'touch-icon', 'logo', 'page', 'name', 'footer'])

    @override_settings(DLUX_INPLACE_NAVIGATION=True)
    @mock.patch.dict(inplace.READY_PAGES, PAGE, clear=True)
    def test_a_project_footer_is_not_swapped(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'dlux/includes/custom_footer.html'
            target.parent.mkdir(parents=True)
            target.write_text('<b>Project footer</b>', encoding='utf-8')
            with _with_templates(folder):
                html = self._page()
        self.assertIn('<b>Project footer</b>', html)
        self.assertNotIn('data-dlux-inplace-label="footer"', html)

    @override_settings(DLUX_INPLACE_NAVIGATION=True)
    @mock.patch.dict(inplace.READY_PAGES, PAGE, clear=True)
    def test_project_templates_take_the_mark_away(self):
        for name in ('dlux/users/profile.html', 'dlux/base.html'):
            with self.subTest(template=name), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / name
                target.parent.mkdir(parents=True)
                own = inplace.TEMPLATE_ROOTS[0] / name
                target.write_text(own.read_text(encoding='utf-8') if own.exists() else '', encoding='utf-8')
                with _with_templates(folder):
                    self._assert_unmarked(self._page())


    def test_what_a_project_adds_to_every_page(self):
        """Links and meta tags change nothing; a script of its own has to be vouched for."""
        cases = (
            ('', True),
            ('{% load static %}\n<link rel="stylesheet" href="{% static \'a.css\' %}">', True),
            ('{# <script> in a comment #}{% comment %}<script>{% endcomment %}<!-- <script> -->'
             '{% if request.user.is_authenticated %}<meta name="theme-color" content="{{ color|default:"#fff" }}">{% endif %}', True),
            ('<script src="/static/a.js" defer></script>', False),
            ('{% include "own/scripts.html" %}', False),
            ('{% now "Y" %}', False),
            ('{{ markup|safe }}', False),
            ('<nav><a href="/">Home</a></nav>', False),
        )
        for include in inplace.PROJECT_INCLUDES:
            for source, plain in cases:
                with self.subTest(include=include, source=source), tempfile.TemporaryDirectory() as folder:
                    target = Path(folder) / include
                    target.parent.mkdir(parents=True)
                    target.write_text(source, encoding='utf-8')
                    with _with_templates(folder):
                        self.assertEqual(inplace.is_enabled(), plain)
                        with override_settings(DLUX_INPLACE_NAVIGATION=True):
                            self.assertTrue(inplace.is_enabled())


class ReadyPagesTests(SimpleTestCase):
    def test_every_ready_page_closes_what_it_opens(self):
        """One closing tag too many ends the part that is swapped before its windows."""
        for template in inplace.READY_PAGES.values():
            source = (inplace.TEMPLATE_ROOTS[0] / template).read_text(encoding='utf-8')
            for block in re.split(r'{% block \w+ %}', source)[1:]:
                with self.subTest(page=template, block=block[:40]):
                    self.assertEqual(len(re.findall(r'<div\b', block)), block.count('</div>'))

    def test_every_ready_page_is_a_djangolux_template(self):
        for url_name, template in inplace.READY_PAGES.items():
            with self.subTest(page=url_name):
                self.assertTrue(inplace._is_ours(template))


@override_settings(DLUX_INPLACE_NAVIGATION=True)
class OptionsAndReportsTests(MarkedPageCase):
    """What the pages name, with and without a project's cards on Options."""

    def _paths(self, address):
        mark = MARK.search(self.client.get(address).content.decode())
        return json.loads(mark.group(1))['paths'] if mark else None

    ALL = ['/accounts/profile/', '/sys/backup/', '/sys/logs/', '/sys/options/', '/sys/reports/', '/sys/sections/', '/sys/users/']

    def test_every_page_names_them_all(self):
        for address in self.ALL:
            with self.subTest(page=address):
                self.assertEqual(self._paths(address), self.ALL)

    def test_a_card_of_a_project_takes_options_out(self):
        options.register_card(id='sample', title='Sample', template_name='dlux/system/footer.html')
        self.addCleanup(options.unregister_card, 'sample')
        self.assertIsNone(self._paths('/sys/options/'))
        self.assertEqual(self._paths('/sys/reports/'), [path for path in self.ALL if path != '/sys/options/'])


@override_settings(ROOT_URLCONF='dlux.tests.test_inplace')
class ProjectPagesTests(MarkedPageCase):
    """Pages a project marks with ``inplace_page``."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self._write('shop/page.html', '{% extends "dlux/base.html" %}{% block content %}Shop{% endblock %}')
        self._write('shop/other.html', '{% extends "dlux/base.html" %}{% block content %}Other{% endblock %}')
        changed = override_settings(
            TEMPLATES=[{**settings.TEMPLATES[0], 'DIRS': [self.folder]}], STATICFILES_DIRS=[self.folder / 'static'])
        (self.folder / 'static').mkdir()
        changed.enable()
        self.addCleanup(changed.disable)

    def _write(self, name, source):
        target = self.folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding='utf-8')

    def _state(self, address):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        mark = MARK.search(response.content.decode())
        return json.loads(mark[1]) if mark else None

    def test_marked_pages_and_djangolux_pages_name_each_other(self):
        state = self._state('/shop/')
        self.assertEqual(self._state('/shop/item/5/'), state)
        self.assertEqual(self._state('/accounts/profile/'), state)
        self.assertIn('/sys/options/', state['paths'])
        found = {address: [pattern for pattern in state['patterns'] if re.search(pattern, address)] for address in (
            '/shop/', '/shop/item/5/', '/shop/item-a.b/5/red/', '/shop/item/x/', '/shop/item-axb/5/red/', '/shop/unmarked/', '/shop/old/5/')}
        self.assertEqual({address for address, patterns in found.items() if patterns},
                         {'/shop/', '/shop/item/5/', '/shop/item-a.b/5/red/'})
        self.assertFalse(any('?P<' in pattern or r'\Z' in pattern for pattern in state['patterns']))

    def test_an_unmarked_page_that_comes_first_is_not_asked_for_in_place(self):
        patterns = self._state('/shop/')['patterns']
        named = [address for address in ('/shop/tag/red/', '/shop/tag/all/', '/shop/tag/late/', '/shop/tag/5/print/', '/shop/منتجات/5/')
                 if any(re.search(pattern, address) for pattern in patterns)]
        # The marked page is tried before the last one, so that address is the marked page.
        self.assertEqual(named, ['/shop/tag/red/', '/shop/tag/late/', '/shop/منتجات/5/'])

    def test_a_view_made_from_a_marked_one_is_not_marked(self):
        self.assertIsNone(inplace.marked_template(NewShopView.as_view()))
        self.assertIsNone(self._state('/shop/new/'))

    def test_an_address_with_a_language_prefix_loads_in_every_language(self):
        for language in (settings.LANGUAGE_CODE, 'ar', settings.LANGUAGE_CODE):
            with self.subTest(language=language), translation.override(language):
                self.assertFalse([address for address, _view in inplace.marked_pages() if 'local' in address])

    def test_other_pages_and_other_templates_load(self):
        self.assertIsNone(self._state('/shop/unmarked/'))
        self.assertIsNone(self._state('/shop/item/5/?other'))
        with override_settings(DLUX_INPLACE_NAVIGATION=False):
            self.assertIsNone(self._state('/shop/'))
        self.client.logout()
        self.assertIsNone(self._state('/shop/'))

    def test_a_mark_needs_a_template(self):
        for view in (View, lambda request: HttpResponse()):
            with self.subTest(view=view), self.assertRaises(TypeError):
                inplace.inplace_page(view)

    def _found(self):
        from dlux.inplace_checks import check_marked_pages
        return [(message.id, message.msg.split(' ')[0]) for message in check_marked_pages()]

    def test_the_check_names_scripts_that_would_stay_silent(self):
        self._write('shop/tools.html', """{% load static %}
            <script src="{% static 'a.js' %}"></script><script src="{% static 'b.js' %}" defer></script>
            <script src="{% static 'c.js' %}"></script><script src="{% static 'd.js' %}"></script>
            <script src="{% static 'missing.js' %}"></script><script type="application/json">{"a": 1}</script>
            {# <script>one()</script> #}""")
        self._write('shop/page.html', '''{% extends "shop/frame.html" %}{% block scripts %}{% include 'shop/tools.html' %}{% endblock %}''')
        self._write('shop/frame.html', '''{% extends "dlux/base.html" %}{% block extra_head %}<script>two()</script>{% endblock %}''')
        self._write('static/a.js', "document.addEventListener('DOMContentLoaded', start);")
        self._write('static/b.js', "document.addEventListener('DOMContentLoaded', () => DluxDom.component('.b', start));")
        self._write('static/c.js', "// waits for DOMContentLoaded\n/* window.onload */\ndocument.addEventListener('click', act);")
        self._write('static/d.js', "window.addEventListener('beforeunload', ask);")
        self.assertEqual(sorted(self._found()), [
            ('dlux.W501', 'a.js'), ('dlux.W502', 'shop/frame.html'), ('dlux.W504', 'd.js')])

    def test_what_counts_as_waiting_for_the_load(self):
        from dlux.inplace_checks import WAITS
        for source, waits in (
            ("DluxDom.ready(start)", True), ("jQuery(function ($) {})", True), ("$(() => start())", True),
            ("jQuery(document).ready(start)", True), ("$(document).on('ready', start)", True),
            ("window.addEventListener('load', start)", True), ("addEventListener('load', start)", True),
            ("reader.addEventListener('load', read)", False), ("img.addEventListener( 'load', show)", False),
            ("$('.a').on('click', act)", False), ("list.$(function () {})", False),
        ):
            with self.subTest(source=source):
                self.assertEqual(bool(WAITS.search(source)), waits)

    def test_a_template_with_a_mistake_does_not_stop_the_check(self):
        self._write('shop/page.html', '{% extends "dlux/base.html" %}{% if %}')
        self.assertEqual(self._found(), [])

    def test_the_check_says_when_marks_do_nothing(self):
        self._write('dlux/includes/custom_scripts.html', '<script src="/static/a.js"></script>')
        self.assertEqual([number for number, _name in self._found()], ['dlux.W503'])
        self.assertIsNone(self._state('/shop/'))
        with override_settings(DLUX_INPLACE_NAVIGATION=True):
            self.assertEqual(self._found(), [])
            self.assertIsNotNone(self._state('/shop/'))
