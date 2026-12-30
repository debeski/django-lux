"""What the server draws for the row of tools of a ribbon, and the setting that keeps it in view.
What the row does is in tests-e2e/sticky_ribbon.test.mjs and ribbon_narrow.test.mjs."""

import json
import re

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import RequestFactory, TestCase
from django.urls import reverse

from dlux.models import ActivityLog, SystemSettings
from dlux.ribbon import Ribbon, build_ribbon
from dlux.system.defaults import default_layout_config
from dlux.system.normalizers import normalize_layout_config
from dlux.tests.harness import password_typed
from dlux.tests.test_settings_import_views import _upload
from dlux.tests.test_settings_save import SettingsSaveBase, stored
from dlux.utils import get_system_config
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

LAYOUT = {'ribbon_layout': 'default', 'ribbon_style': 'accent'}


class People(django_filters.FilterSet):
    keyword = django_filters.CharFilter(field_name='username')
    joined__gte = django_filters.DateFilter(field_name='date_joined', lookup_expr='gte')
    joined__lte = django_filters.DateFilter(field_name='date_joined', lookup_expr='lte')

    class Meta:
        model = get_user_model()
        fields = ['is_staff', 'is_active']


def build(query='', layout=LAYOUT, **kwargs):
    request = RequestFactory().get(f'/people/?{query}')
    return build_ribbon(People(request.GET, queryset=get_user_model().objects.all()), request=request, layout=layout, **kwargs)


def drawn(ribbon):
    return Template('{% load dlux_tags %}{% dlux_ribbon ribbon %}').render(Context({'ribbon': ribbon}))


class MainButtonTests(TestCase):
    MARK = 'dlux-ribbon-main'

    def test_it_is_the_first_that_is_no_markup(self):
        html = drawn(build(actions=[
            {'html': '<b>raw</b>'}, {'label': 'First', 'attrs': {'data-dynamic-modal': '/add/'}}, {'label': 'Second', 'url': '/x/'}]))
        self.assertEqual(html.count(self.MARK), 1)
        self.assertRegex(html, rf'class="[^"]* {self.MARK}" data-dynamic-modal="/add/">First')

    def test_it_follows_the_order_of_the_administrator(self):
        actions = [{'label': 'First', 'url': '/first/'}, {'label': 'Second', 'url': '/second/'}]
        html = drawn(build(actions=actions, action_order=['dest:/second/', 'dest:/first/']))
        self.assertRegex(html, rf'<a href="/second/" class="[^"]* {self.MARK}">Second')

    def test_a_main_colour_goes_before_the_order(self):
        actions = [{'label': 'Print', 'url': '/print/', 'css_class': 'btn btn-secondary'}, {'label': 'Add New User', 'url': '/add/'}]
        html = drawn(build(actions=actions))
        self.assertRegex(html, rf'<a href="/add/" class="[^"]* {self.MARK}"><span class="dlux-long-word">Add New User')
        self.assertEqual(html.count(self.MARK), 1)

    def test_none_without_a_real_button(self):
        self.assertNotIn(self.MARK, drawn(build(actions=[{'html': '<b>raw</b>'}])))
        self.assertNotIn(self.MARK, drawn(build()))

    def test_buttons_put_on_a_ready_ribbon_as_plain_dicts(self):
        ribbon = Ribbon(actions=[{'html': 'x', 'is_html': True}, {'label': 'Plain', 'css_class': 'btn', 'type': 'button'}])
        self.assertRegex(drawn(ribbon), rf'<button type="button" class="btn {self.MARK}">Plain')


class FilterCountTests(TestCase):
    def test_the_filters_button_counts_what_is_behind_it(self):
        for query, count in (('', 0), ('keyword=&page=2&sort=x', 0), ('keyword=a', 0),
                             ('joined__gte=2026-01-01&joined__lte=2026-02-01', 1), ('keyword=a&is_staff=true&joined__lte=2026-02-01', 2)):
            with self.subTest(query=query):
                ribbon = build(query)
                self.assertEqual(ribbon.filter_count, count)
                self.assertEqual(ribbon.has_active_filters, bool(count or 'keyword=a' in query))
                found = re.search(r'dlux-ribbon-filters__count[^>]*>(\d+)<', drawn(ribbon))
                self.assertEqual(int(found[1]) if found else 0, count)


class SettingTests(SettingsSaveBase):
    def setUp(self):
        super().setUp()
        self.start()

    def start(self, **layout):
        from django.core.cache import cache

        SystemSettings.load()
        SystemSettings.objects.filter(pk=1).update(is_configured=True, layout_config=layout)
        cache.clear()

    def test_the_tools_stay_in_view_unless_switched_off(self):
        self.assertIs(default_layout_config()['ribbon_sticky'], True)
        for value, kept in ((None, True), ('sometimes', True), (False, False), ('false', False), (0, False)):
            with self.subTest(value):
                self.assertIs(normalize_layout_config({'ribbon_sticky': value})['ribbon_sticky'], kept)
        self.assertIs(get_system_config()['ribbon_sticky'], True)
        self.assertIn('data-dlux-sticky-ribbon="on"', self.client.get(reverse('manage_users')).content.decode())
        ActivityLog.objects.all().delete()
        self.assert_saved(self.post('ribbon', {'ribbon_title': 'on', 'ribbon_config': '{}'}))
        self.assertIs(stored()['layout_config']['ribbon_sticky'], False)
        self.assertIs(get_system_config()['ribbon_sticky'], False)
        self.assertIn("'ribbon_sticky': False", ''.join(str(entry.details) for entry in ActivityLog.objects.all()))
        self.assertIn('data-dlux-sticky-ribbon="off"', self.client.get(reverse('manage_users')).content.decode())
        self.assert_saved(self.post('ribbon', {'ribbon_title': 'on', 'ribbon_sticky': 'on', 'ribbon_config': '{}'}))
        self.assertIs(get_system_config()['ribbon_sticky'], True)

    def test_that_choice_is_exported_reviewed_and_undone(self):
        self.start(ribbon_sticky=False)
        settings = json.loads(json.dumps(export_system_settings_payload()))['settings']
        self.assertIs(settings['ribbon_sticky'], False)
        self.start()
        self.client.post(reverse('system_settings_import_preview'), {'config_file': _upload({'ribbon_sticky': False})})
        password_typed(self.client)
        answer = self.client.post(reverse('system_settings_import_apply'), {'apply': ['ribbon_sticky']})
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertIs(get_system_config()['ribbon_sticky'], False)
        self.assertEqual(self.client.post(reverse('system_settings_import_revert')).status_code, 200)
        self.assertIs(get_system_config()['ribbon_sticky'], True)
        apply_system_settings_import(SystemSettings.load(), {'layout': {'ribbon_sticky': 'nowhere'}})
        self.assertIs(get_system_config()['ribbon_sticky'], True)
