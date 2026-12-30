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
from django.template import engines
from django.urls import include, path, re_path
from django.utils import translation
from django.utils.safestring import mark_safe
from django.views.generic import TemplateView, View

from dlux import doctor, inplace, inplace_scripts, options
from dlux.forms import SystemSettingsForm
from dlux.inplace_checks import PROJECT_INCLUDES, TEMPLATE_ROOT
from dlux.widgets import DluxChoiceSelectorWidget
from dlux.models import Profile, SystemSettings
from dlux.system.constants import INPLACE_NAVIGATION_VALUES
from dlux.system.normalizers import normalize_layout_config
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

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
    return render(request, 'shop/other.html')


def found(request, **kwargs):
    """Nobody marked it: DjangoLux finds out."""
    return render(request, 'shop/found.html')


urlpatterns = [
    path('shop/', include([
        path('', ShopView.as_view()),
        path('item/<int:pk>/', shop_item),
        path('item-a.b/<int:pk>/<slug:name>/', shop_item),
        path('unmarked/', unmarked),
        path('found/', include([path('<int:pk>/', found), re_path(r'^x/', found)])),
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


def _rewrite(target, source):
    """Django keeps a template once it was loaded."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source, encoding='utf-8')
    for loader in engines['django'].engine.template_loaders:
        loader.reset()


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

    def test_a_page_of_ours_that_is_not_listed_has_no_mark(self):
        with mock.patch.dict(inplace.READY_PAGES, clear=True):
            self._assert_unmarked(self._page())

    @mock.patch.dict(inplace.READY_PAGES, {**PAGE, 'no_such_page': 'dlux/users/profile.html'}, clear=True)
    def test_a_listed_page_names_the_addresses_to_ask_for(self):
        html = self._page()
        self.assertEqual(json.loads(MARK.search(html).group(1)), {'paths': ['/accounts/profile/'], 'patterns': [], 'part': 'profile'})
        self.assertIn('base/js/inplace.js', html)
        self.assertEqual(
            re.findall(r'data-dlux-inplace-region="([\w-]+)"', html), ['modals', 'form-tools', 'scripts', 'tools'])
        self.assertEqual(re.findall(r'data-dlux-inplace-label="([\w-]+)"', html),
                         ['icon', 'manifest', 'touch-icon', 'logo', 'page', 'name', 'footer'])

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

    def _with(self, name, source):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        target = Path(folder.name) / name
        target.parent.mkdir(parents=True)
        target.write_text(source, encoding='utf-8')
        cache.clear()
        with _with_templates(folder.name):
            return self._page()

    def test_a_base_page_of_the_project_has_no_mark(self):
        self._assert_unmarked(self._with('dlux/base.html', ''))

    def test_what_a_project_adds_to_every_page_keeps_our_pages_in_place(self):
        """Unless the browser would refuse it after a switch."""
        for source, marked in (
            ('<script src="/static/shop/late.js" defer></script>', True),
            ('{% now "Y" %}', True),
            ('<!-- <script>one()</script> -->', True),
            ('<script type="application/json">{}</script>', True),
            ('<script nonce="{{ request.csp_nonce }}">one()</script>', False),
            ('<script src="https://cdn.example.org/a.js"></script>', False),
            ('<style>p { color: red }</style>', False),
        ):
            for name in PROJECT_INCLUDES:
                with self.subTest(include=name, source=source):
                    self.assertEqual(bool(MARK.search(self._with(name, source))), marked)

    def test_our_page_with_a_template_of_the_project_is_judged_by_its_scripts(self):
        page = '{% extends "dlux/base.html" %}{% block content %}Mine{% endblock %}'
        self.assertRegex(self._with('dlux/users/profile.html', page), MARK)
        self.assertNotRegex(self._with('dlux/users/profile.html', page + '{% block scripts %}<script src="/static/no.js"></script>{% endblock %}'), MARK)


class WhoDecidesTests(TestCase):
    """System Settings first, then the Django setting; Automatic without either."""

    def setUp(self):
        cache.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'static').mkdir()
        scripts = self.root / 'dlux/includes/custom_scripts.html'
        scripts.parent.mkdir(parents=True)
        scripts.write_text("""{% load static %}<script src="{% static 'late.js' %}"></script>
            <script src="{% static 'fine.js' %}"></script>""", encoding='utf-8')
        (self.root / 'static/late.js').write_text("document.addEventListener('DOMContentLoaded', start);")
        (self.root / 'static/fine.js').write_text("document.addEventListener('click', act);")
        for scope in (_with_templates(folder.name), override_settings(STATICFILES_DIRS=[str(self.root / 'static')])):
            scope.enable()
            self.addCleanup(scope.disable)

    def _choose(self, value):
        apply_system_settings_import(SystemSettings.load(), {'inplace_navigation': value}, mark_configured=True)

    def _finding(self):
        return doctor._check_inplace_navigation(mock.Mock(db_available=True))

    def test_the_order(self):
        for stored, setting, mode in (
            ('auto', None, 'auto'), ('auto', True, 'auto'), ('auto', False, 'off'),
            ('on', None, 'on'), ('on', False, 'on'), ('off', None, 'off'), ('off', True, 'off'),
        ):
            self._choose(stored)
            with self.subTest(stored=stored, setting=setting), override_settings(DLUX_INPLACE_NAVIGATION=setting):
                self.assertEqual(inplace.mode(), mode)

    def test_the_doctor_names_what_keeps_the_projects_pages_loading(self):
        finding = self._finding()
        self.assertEqual(finding.status, doctor.WARNING)
        self.assertIn('late.js', finding.detail)
        self.assertNotIn('fine.js', finding.detail)
        _rewrite(self.root / 'dlux/includes/custom_scripts.html', '<script>one()</script>')
        self.assertIn('the script in dlux/includes/custom_scripts.html', self._finding().detail)

    def test_the_doctor_accepts_a_decision(self):
        for value in ('on', 'off'):
            self._choose(value)
            with self.subTest(value):
                self.assertEqual(self._finding().status, doctor.OK)
        self._choose('auto')
        _rewrite(self.root / 'dlux/includes/custom_scripts.html', '<script src="{% static \'fine.js\' %}"></script>')
        self.assertEqual(self._finding().status, doctor.OK)

    def test_the_choice_is_stored_offered_and_exported(self):
        self.assertEqual(normalize_layout_config({'inplace_navigation': 'nope'})['inplace_navigation'], 'auto')
        self._choose('on')
        self.assertEqual(SystemSettings.load().layout_config['inplace_navigation'], 'on')
        self.assertEqual(export_system_settings_payload(SystemSettings.load())['settings']['inplace_navigation'], 'on')
        field = SystemSettingsForm(mode='setup').fields['inplace_navigation']
        self.assertIsInstance(field.widget, DluxChoiceSelectorWidget)
        self.assertEqual(set(field.widget.option_meta), INPLACE_NAVIGATION_VALUES)


class OwnScriptsTests(SimpleTestCase):
    # What they do with `beforeunload` is not about unsaved work that the person is asked for.
    OTHER_USE = {'dlux/base/js/inplace.js', 'dlux/base/js/phone_overlays.js', 'dlux/sidebar/js/reorder.js'}

    def test_a_script_that_asks_about_unsaved_work_also_asks_in_place(self):
        # A project's page with only DjangoLux's files is switched in place without a look into them.
        names = {str(file.relative_to(inplace_scripts.OWN_FILES)) for file in inplace_scripts.OWN_FILES.glob('dlux/**/*.js')
                 if 'vendor' not in file.parts}
        self.assertIn('dlux/setup/js/step_page.js', names)
        self.assertEqual({name for name in names if inplace_scripts.asks_only_at_load(name)} - self.OTHER_USE, set())


class ReadyPagesTests(SimpleTestCase):
    def test_every_ready_page_closes_what_it_opens(self):
        """One closing tag too many ends the part that is swapped before its windows."""
        for template in inplace.READY_PAGES.values():
            source = (TEMPLATE_ROOT / template).read_text(encoding='utf-8')
            for block in re.split(r'{% block \w+ %}', source)[1:]:
                with self.subTest(page=template, block=block[:40]):
                    self.assertEqual(len(re.findall(r'<div\b', block)), block.count('</div>'))


class OptionsAndReportsTests(MarkedPageCase):
    """What the pages name, with and without a project's cards on Options."""

    def _paths(self, address):
        mark = MARK.search(self.client.get(address).content.decode())
        return json.loads(mark.group(1))['paths'] if mark else None

    ALL = ['/accounts/overview/', '/accounts/profile/', '/sys/backup/', '/sys/logs/', '/sys/options/', '/sys/reports/', '/sys/sections/', '/sys/users/']

    def test_every_page_names_them_all(self):
        for address in self.ALL:
            with self.subTest(page=address):
                self.assertEqual(self._paths(address), self.ALL)

    def _card(self, source, **parts):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, text in {'card': source, **parts}.items():
            (Path(folder.name) / f'{name}.html').write_text(text, encoding='utf-8')
        scope = _with_templates(folder.name)
        scope.enable()
        self.addCleanup(scope.disable)
        options.register_card(id='sample', title='Sample', template_name='card.html',
                              context_builder=lambda request: {'part': 'tail.html', 'markup': mark_safe('<script src="/static/a.js"></script>')})
        self.addCleanup(options.unregister_card, 'sample')

    def test_a_card_without_a_script_changes_nothing(self):
        self._card('{# <script> #}<select data-dlux-app-pref="a.b"></select>{{ part|json_script:"part" }}'
                   '<script type="application/json">{}</script>{% include "tail.html" %}', tail='<p>Tail</p>')
        self.assertEqual(self._paths('/sys/options/'), self.ALL)
        self.assertEqual(self._paths('/sys/reports/'), self.ALL)

    def test_a_card_that_needs_a_load_takes_options_out(self):
        without = [path for path in self.ALL if path != '/sys/options/']
        for name, source, tail in (
            ('a script that cannot be found', '<script src="/static/none.js" defer></script>', ''),
            ('a style', '<style>p { color: red }</style>', ''),
            ('in a part named by the view', '{% include part %}', '<script>one()</script>'),
            ('in what the view hands over', '{{ markup }}', ''),
        ):
            with self.subTest(name):
                cache.clear()
                self._card(source, tail=tail)
                self.assertIsNone(self._paths('/sys/options/'))
                self.assertEqual(self._paths('/sys/reports/'), without)
        cache.clear()
        self._card('<p>Fine again</p>')
        self.assertEqual(self._paths('/sys/options/'), self.ALL)

    def test_a_pinned_card_that_needs_a_load_takes_the_overview_out(self):
        self._card('<script src="/static/none.js" defer></script>')
        self.assertEqual(self._paths('/accounts/overview/'), self.ALL)
        Profile.objects.update(pins=['card:sample'])
        self.assertIsNone(self._paths('/accounts/overview/'))
        self.assertEqual(self._paths('/sys/reports/'), [path for path in self.ALL if path != '/accounts/overview/'])


@override_settings(ROOT_URLCONF='dlux.tests.test_inplace')
class ProjectPagesTests(MarkedPageCase):
    """A project's pages: those DjangoLux finds ready, and those marked with ``inplace_page``."""

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self._write('shop/page.html', '{% extends "dlux/base.html" %}{% block content %}Shop{% endblock %}')
        self._write('shop/other.html', '{% extends "dlux/base.html" %}{% block content %}Other{% endblock %}'
                    '{% block scripts %}<script src="/static/late.js"></script>{% endblock %}')
        changed = override_settings(
            TEMPLATES=[{**settings.TEMPLATES[0], 'DIRS': [self.folder]}], STATICFILES_DIRS=[self.folder / 'static'])
        (self.folder / 'static').mkdir()
        changed.enable()
        self.addCleanup(changed.disable)

    def _write(self, name, source):
        _rewrite(self.folder / name, source)

    def _state(self, address):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        mark = MARK.search(response.content.decode())
        return json.loads(mark[1]) if mark else None

    def _named(self, address, target):
        state = self._state(address)
        return state and any(re.search(pattern, target) for pattern in state['patterns'])

    def test_a_page_is_found_ready_by_the_scripts_that_are_in_it(self):
        self._write('static/late.js', "document.addEventListener('DOMContentLoaded', start);")
        self._write('static/looks.js', "document.getElementById('a').hidden = true;")
        self._write('static/listens.js', "document.addEventListener('click', act);")
        self._write('static/starts.js', "const all = document.querySelectorAll('a'); DluxDom.component('a', start);")
        self._write('static/asks.js', "window.addEventListener('beforeunload', ask); DluxDom.component('a', start);")
        for scripts, ready in (
            ('', True), ('<script src="/static/listens.js?v=1"></script>', True), ('<script src="/static/starts.js"></script>', True),
            ('<script src="/static/listens.0123456789ab.js"></script>', True), ('<script src="/static/dlux/lookup/js/lookup.js"></script>', True),
            ('<script src="/static/late.js"></script>', False), ('<script src="/static/looks.js"></script>', False),
            ('<script src="/static/asks.js"></script>', False), ('<script src="/static/none.js"></script>', False),
            ('<script src="/jsi18n/"></script>', False), ('<script>one()</script>', False), ('<style>p {}</style>', False),
        ):
            with self.subTest(scripts=scripts):
                cache.clear()
                self._write('shop/found.html', '{% extends "dlux/base.html" %}{% block content %}Found{% endblock %}{% block scripts %}' + scripts + '{% endblock %}')
                self.assertFalse(self._named('/shop/', '/shop/found/7/'), 'asked for before anyone opened it')
                self.assertEqual(bool(self._state('/shop/found/5/')), ready)
                self.assertEqual(self._named('/shop/', '/shop/found/7/'), ready)

    def test_a_page_that_is_no_longer_ready_is_forgotten(self):
        self._write('shop/found.html', '{% extends "dlux/base.html" %}')
        self.assertTrue(self._named('/shop/found/5/', '/shop/found/7/'))
        self._write('shop/found.html', '{% extends "dlux/base.html" %}{% block content %}<script>one()</script>{% endblock %}')
        self.assertIsNone(self._state('/shop/found/5/'))
        self.assertFalse(self._named('/shop/', '/shop/found/7/'))

    def test_on_takes_what_automatic_leaves_and_off_takes_none(self):
        def choose(value):
            apply_system_settings_import(SystemSettings.load(), {'inplace_navigation': value}, mark_configured=True)

        self._write('shop/found.html', '{% extends "dlux/base.html" %}{% block scripts %}<script>one()</script>{% endblock %}')
        choose('on')
        self.assertIsNotNone(self._state('/shop/unmarked/'))
        self.assertTrue(self._named('/shop/', '/shop/unmarked/'))
        self.assertIsNone(self._state('/shop/found/5/'), 'the browser refuses an inline script')
        choose('auto')
        self.assertFalse(self._named('/shop/', '/shop/unmarked/'))
        choose('off')
        self.assertIsNone(self._state('/shop/'))
        self.assertIsNone(self._state('/accounts/profile/'))

    def test_a_script_on_every_page_counts_for_the_projects_pages_only(self):
        self._write('static/late.js', "document.addEventListener('DOMContentLoaded', start);")
        self._write('shop/found.html', '{% extends "dlux/base.html" %}')
        self._write('dlux/includes/custom_scripts.html', '<script src="/static/late.js"></script>')
        self.assertIsNone(self._state('/shop/found/5/'))
        self.assertIsNotNone(self._state('/shop/'), 'the project answers for a page it marked')
        self.assertIsNotNone(self._state('/accounts/profile/'))

    def test_marked_pages_and_djangolux_pages_name_each_other(self):
        state = self._state('/shop/')
        self.assertEqual(self._state('/shop/item/5/'), state)
        self.assertEqual(self._state('/accounts/profile/'), {**state, 'part': 'profile'})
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
                self.assertFalse([address for address, _view in inplace.ready_pages() if 'local' in address])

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
        self._write('static/a.js', "// A comment ends with its line.\ndocument.addEventListener('DOMContentLoaded', start);")
        self._write('static/b.js', "document.addEventListener('DOMContentLoaded', () => DluxDom.component('.b', start));")
        self._write('static/c.js', "// waits for DOMContentLoaded\n/* window.onload */\ndocument.addEventListener('click', act);")
        self._write('static/d.js', "window.addEventListener('beforeunload', ask);")
        self.assertEqual(sorted(self._found()), [
            ('dlux.W501', 'a.js'), ('dlux.W502', 'shop/frame.html'), ('dlux.W504', 'd.js')])

    def test_what_counts_as_waiting_for_the_load(self):
        from dlux.inplace_scripts import WAITS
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
        self.assertEqual(self._found(), [])
        with override_settings(DLUX_INPLACE_NAVIGATION=False):
            self.assertEqual([number for number, _name in self._found()], ['dlux.W503'])
