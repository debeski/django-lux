"""Where the sidebar toggle stands: in the titlebar, or as a tab at the sidebar's edge."""

import json

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.test import SimpleTestCase
from django.urls import reverse

from dlux.models import ActivityLog, SystemSettings
from dlux.system.defaults import default_sidebar_config
from dlux.system.normalizers import normalize_sidebar_behavior
from dlux.tests.harness import password_typed
from dlux.tests.settings_markup import markup_by_step
from dlux.tests.test_settings_import_views import _upload
from dlux.tests.test_settings_save import SettingsSaveBase, stored
from dlux.utils import get_system_config
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload


class NormalizerTests(SimpleTestCase):
    def test_the_titlebar_is_the_default_and_the_answer_to_anything_unknown(self):
        self.assertEqual(default_sidebar_config()['toggle_position'], 'titlebar')
        for value in (None, '', 'left', ['sidebar'], {'sidebar': 1}):
            with self.subTest(value):
                self.assertEqual(normalize_sidebar_behavior({'toggle_position': value})['toggle_position'], 'titlebar')
        self.assertEqual(normalize_sidebar_behavior({'toggle_position': 'sidebar'})['toggle_position'], 'sidebar')


class TogglePositionTests(SettingsSaveBase):
    def setUp(self):
        super().setUp()
        self.start()

    def start(self, **sidebar):
        SystemSettings.load()
        SystemSettings.objects.filter(pk=1).update(is_configured=True, sidebar_config={'enabled': True, 'entries': [], **sidebar})
        from django.core.cache import cache
        cache.clear()

    def position(self):
        return stored()['sidebar_config']['toggle_position']

    def page(self):
        return self.client.get(reverse('options_view')).content.decode()

    def test_a_save_stores_it_and_the_log_names_it(self):
        ActivityLog.objects.all().delete()
        self.assert_saved(self.post('sidebar', {
            'sidebar_enabled': 'on', 'sidebar_config': '{"entries": []}', 'sidebar_toggle_position': 'sidebar'}))
        self.assertEqual(self.position(), 'sidebar')
        self.assertEqual(get_system_config()['sidebar']['toggle_position'], 'sidebar')
        self.assertIn("'toggle_position': 'sidebar'", ''.join(str(entry.details) for entry in ActivityLog.objects.all()))

    def test_a_window_drawn_before_the_update_and_a_locked_control_keep_it(self):
        self.start(toggle_position='sidebar')
        config = json.dumps({'entries': []})
        self.assert_saved(self.post('sidebar', {'sidebar_enabled': 'on', 'sidebar_config': config}))
        self.assertEqual(self.position(), 'sidebar')
        self.assert_saved(self.post('sidebar', {
            'sidebar_enabled': 'on', 'sidebar_config': config, 'sidebar_collapse_mode': 'locked_expanded',
            'dlux_locked_fields': 'sidebar_toggle_position'}))
        self.assertEqual(self.position(), 'sidebar')
        self.assert_saved(self.post('sidebar', {'sidebar_config': json.dumps({'entries': [], 'toggle_position': 'sidebar'})}))
        self.assertEqual(self.position(), 'sidebar')

    def test_export_review_and_undo(self):
        self.start(toggle_position='sidebar')
        settings = json.loads(json.dumps(export_system_settings_payload()))['settings']
        self.assertEqual(settings['sidebar_config']['toggle_position'], 'sidebar')
        self.start()
        self.client.post(reverse('system_settings_import_preview'), {
            'config_file': _upload({'sidebar_config': {'toggle_position': 'sidebar'}})})
        password_typed(self.client)
        answer = self.client.post(reverse('system_settings_import_apply'), {'apply': ['sidebar_config']})
        self.assertEqual(answer.status_code, 200, answer.content)
        self.assertEqual(self.position(), 'sidebar')
        self.assertEqual(self.client.post(reverse('system_settings_import_revert')).status_code, 200)
        self.assertEqual(stored()['sidebar_config'].get('toggle_position', 'titlebar'), 'titlebar')
        apply_system_settings_import(SystemSettings.load(), {'sidebar': {'toggle_position': 'nowhere'}})
        self.assertEqual(self.position(), 'titlebar')

    def test_the_page_has_the_tab_only_where_the_sidebar_closes(self):
        for sidebar, tab in (
            ({}, False), ({'toggle_position': 'sidebar'}, True),
            ({'toggle_position': 'sidebar', 'collapse_mode': 'hidden'}, True),
            ({'toggle_position': 'sidebar', 'collapse_mode': 'locked_expanded'}, False),
            ({'toggle_position': 'sidebar', 'enabled': False}, False),
        ):
            with self.subTest(sidebar):
                self.start(**sidebar)
                page = self.page()
                self.assertEqual('class="sidebar-tab no-print"' in page, tab)
                # The button of the titlebar stays for narrow screens.
                self.assertEqual(page.count('id="sidebarToggle"'), 0 if sidebar.get('enabled') is False else 1)
                self.assertEqual('sidebar-toggle--desktop-disabled' in page,
                                 tab or sidebar.get('collapse_mode') == 'locked_expanded')

    def test_the_tab_says_whether_the_sidebar_is_open(self):
        self.start(toggle_position='sidebar')
        for collapsed in (True, False):
            with self.subTest(collapsed):
                self.admin.profile.preferences = {'sidebar_collapsed': collapsed}
                self.admin.profile.save()
                tab = self.page().partition('class="sidebar-tab no-print"')[2].partition('</button>')[0]
                self.assertIn(f'aria-expanded="{str(not collapsed).lower()}"', tab)
                self.assertEqual('is-collapsed' in tab, collapsed)
                self.assertIn('aria-controls="sidebar"', tab)

    def test_the_choice_is_greyed_out_while_the_sidebar_is_always_open_or_off(self):
        for sidebar, greyed in (({}, False), ({'collapse_mode': 'locked_expanded'}, True), ({'enabled': False}, True)):
            with self.subTest(sidebar):
                self.start(**sidebar)
                html = markup_by_step(self.form('sidebar'))['sidebar']
                part = html[:html.index('data-sidebar-toggle-position')].rpartition('<div')[2]
                self.assertEqual('is-disabled' in part, greyed)
