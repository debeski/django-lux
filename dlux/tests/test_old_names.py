"""Settings that have a newer name: the old one is read in every source, written where an earlier
release needs it, and never seen twice."""

import json
import re
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from dlux import doctor
from dlux.backup._shared import system_backup_worker_available
from dlux.models import ActivityLog, SystemSettings
from dlux.reports.archive import report_backup_worker_available
from dlux.system.booleans import parse_boolean
from dlux.system.defaults import default_titlebar_config
from dlux.system.normalizers import homepage_config_legacy_values, normalize_backup_config
from dlux.system.old_names import settle_names, switches_in_place, without_old_names
from dlux.tests.harness import password_typed
from dlux.tests.test_settings_import_views import _upload
from dlux.tests.test_settings_save import SettingsSaveBase, stored
from dlux.utils import get_system_config
from dlux.utils.import_export import (
    apply_system_settings_import, bootstrap_system_settings_config_json, export_system_settings_payload,
)


def earlier_release_builds_in_the_background(config):
    """What the backup normalizer of 1.21 and before makes of a stored group."""
    return parse_boolean(config.get('use_celery'), True)


class SettledNamesTests(SimpleTestCase):
    def test_the_old_name_is_read_and_stays_only_beside_a_switch_that_is_off(self):
        for value, on in (
            ({'use_celery': False}, False),
            ({'use_celery': 'false'}, False),
            ({'use_celery': True}, True),
            ({'run_in_background': False}, False),
            ({'run_in_background': True}, True),
            ({}, True),
            ({'run_in_background': True, 'use_celery': False}, True),
            ({'run_in_background': False, 'use_celery': True}, False),
            ({'run_in_background': None, 'use_celery': False}, False),
        ):
            with self.subTest(value):
                config = normalize_backup_config(value)
                self.assertIs(config['run_in_background'], on)
                self.assertEqual(config.get('use_celery', 'not there'), 'not there' if on else False)
                self.assertIs(earlier_release_builds_in_the_background(config), on)
                self.assertEqual(normalize_backup_config(config), config)

    def test_a_group_without_the_switch_says_nothing_about_it(self):
        self.assertEqual(settle_names('backup_config', {'retention_days': 3}), {'retention_days': 3})
        self.assertEqual(settle_names('email_config', {'use_celery': False}), {'use_celery': False})
        self.assertIsNone(settle_names('backup_config', None))

    def test_a_review_sees_the_new_name_alone(self):
        self.assertEqual(without_old_names('backup_config', {'use_celery': False}), {'run_in_background': False})


class BackgroundBackupSwitchTests(SettingsSaveBase):
    def setUp(self):
        super().setUp()
        SystemSettings.objects.filter(pk=1).delete()
        row = SystemSettings.load()
        row.is_configured = True
        row.save()

    def store_raw(self, **backup):
        """A row as an earlier release left it."""
        config = {key: value for key, value in normalize_backup_config({}).items() if key != 'run_in_background'}
        SystemSettings.objects.filter(pk=1).update(backup_config={**config, **backup})
        cache.clear()

    def assert_off(self):
        cache.clear()
        config = stored()['backup_config']
        self.assertIs(get_system_config()['backup_config']['run_in_background'], False)
        self.assertIs(earlier_release_builds_in_the_background(config), False, 'It would be on after a rollback.')
        with patch('dlux.taskrunner.worker_alive', return_value=True):
            self.assertFalse(system_backup_worker_available())

    def assert_on(self):
        cache.clear()
        config = stored()['backup_config']
        self.assertIs(get_system_config()['backup_config']['run_in_background'], True)
        self.assertIs(earlier_release_builds_in_the_background(config), True)
        self.assertNotIn('use_celery', config)
        with patch('dlux.taskrunner.worker_alive', return_value=True):
            self.assertTrue(system_backup_worker_available())

    def test_off_under_the_old_name_stays_off(self):
        self.store_raw(use_celery=False)
        self.assert_off()
        self.assert_saved(self.post('layout', {'default_modal_size': 'wide'}))
        self.assert_off()
        self.assert_saved(self.post('backups', {'backup_retention_days': '7'}))
        self.assertEqual(stored()['backup_config']['retention_days'], 7)
        self.assertIs(stored()['backup_config']['run_in_background'], False)
        self.assert_off()
        SystemSettings.load().save()
        self.assert_off()

    def test_on_under_the_old_name_leaves_no_copy_after_a_save(self):
        self.store_raw(use_celery=True)
        self.assert_saved(self.post('backups', {'backup_retention_days': '7'}))
        self.assert_on()

    def test_a_window_drawn_before_the_update_can_still_be_saved(self):
        self.store_raw(use_celery=False)
        self.assert_saved(self.post('backups', {'backup_config': json.dumps({'use_celery': False, 'retention_days': 1})}))
        self.assert_off()

    def logged_change(self, **posted):
        """What the log says about the group after a save of the window, with the values it was drawn with."""
        ActivityLog.objects.all().delete()
        drawn = {name: value for name, value in self.form('backups').initial.items() if value not in (False, None)}
        self.assert_saved(self.post('backups', {**drawn, **posted}))
        entries = ActivityLog.objects.filter(model_key='dlux.systemsettings')
        return [entry.details['backup_config'] for entry in entries if 'backup_config' in entry.details]

    def test_the_log_names_the_switch_once_and_a_new_name_is_no_change(self):
        for on in (True, False):
            with self.subTest(on=on):
                self.store_raw(use_celery=on)
                self.assertEqual(self.logged_change(), [])
                turned = json.dumps({**normalize_backup_config({}), 'run_in_background': not on})
                change, = self.logged_change(backup_config=turned)
                self.assertIn(f"'run_in_background': {on}", change['old'])
                self.assertIn(f"'run_in_background': {not on}", change['new'])
                self.assertNotIn('use_celery', change['old'] + change['new'])

    def test_code_that_writes_the_old_name_is_heard(self):
        self.store_raw(use_celery=True)
        for on in (False, True, False):
            for update_fields in (None, ['backup_config']):
                with self.subTest(on=on, update_fields=update_fields):
                    row = SystemSettings.objects.get()
                    row.backup_config['use_celery'] = on
                    row.save(update_fields=update_fields)
                    self.assert_on() if on else self.assert_off()

    def test_code_that_writes_the_new_name_is_heard(self):
        for on in (False, True, False, True):
            with self.subTest(on=on):
                row = SystemSettings.load()
                row.backup_config = {**row.backup_config, 'run_in_background': on}
                row.save()
                self.assert_on() if on else self.assert_off()

    def test_an_import_reads_either_name(self):
        for start in (True, False):
            for name in ('use_celery', 'run_in_background'):
                for group in ('backup_config', 'backup'):
                    for on in (True, False):
                        with self.subTest(start=start, name=name, group=group, on=on):
                            self.store_raw(use_celery=start, retention_days=5)
                            row = SystemSettings.load()
                            apply_system_settings_import(row, {group: {name: on}})
                            self.assert_on() if on else self.assert_off()
                            self.assertEqual(stored()['backup_config']['retention_days'], 5)

    def test_an_import_that_does_not_name_it_leaves_it(self):
        self.store_raw(use_celery=False)
        apply_system_settings_import(SystemSettings.load(), {'backup_config': {'retention_days': 9}})
        self.assertEqual(stored()['backup_config']['retention_days'], 9)
        self.assert_off()

    def test_an_export_brings_it_back(self):
        for on in (True, False):
            with self.subTest(on=on):
                self.store_raw(use_celery=on)
                payload = json.loads(json.dumps(export_system_settings_payload()))
                self.assertIs(earlier_release_builds_in_the_background(payload['settings']['backup_config']), on)
                self.store_raw(use_celery=not on)
                apply_system_settings_import(SystemSettings.load(), payload)
                self.assert_on() if on else self.assert_off()

    def test_the_review_shows_one_change_and_its_undo_brings_it_back(self):
        for start, name in ((True, 'use_celery'), (True, 'run_in_background'), (False, 'use_celery')):
            with self.subTest(start=start, name=name):
                self.store_raw(use_celery=start)
                answer = self.client.post(
                    reverse('system_settings_import_preview'), {'config_file': _upload({'backup_config': {name: not start}})})
                self.assertEqual(answer.json()['change_count'], 1)
                html = self.client.get(reverse('system_settings_import_review')).json()['html']
                self.assertIn('backup_config:run_in_background', html)
                self.assertNotIn('use_celery', html)
                password_typed(self.client)
                done = self.client.post(
                    reverse('system_settings_import_apply'), {'apply': ['backup_config:run_in_background']})
                self.assertEqual(done.status_code, 200, done.content)
                self.assert_off() if start else self.assert_on()
                self.assertEqual(self.client.post(reverse('system_settings_import_revert')).status_code, 200)
                self.assert_on() if start else self.assert_off()

    def test_an_export_of_the_same_site_shows_no_change(self):
        for on in (True, False):
            with self.subTest(on=on):
                self.store_raw(use_celery=on)
                settings = json.loads(json.dumps(export_system_settings_payload()))['settings']
                answer = self.client.post(
                    reverse('system_settings_import_preview'),
                    {'config_file': _upload({'backup_config': settings['backup_config']})})
                self.assertEqual(answer.json()['change_count'], 0)

    def test_dlux_config_reads_either_name(self):
        for group in ('backup', 'backup_config'):
            for name in ('use_celery', 'run_in_background'):
                with self.subTest(group=group, name=name), override_settings(DLUX_CONFIG={group: {name: False}}):
                    SystemSettings.objects.all().delete()
                    cache.clear()
                    self.assert_off_in_the_configuration()
                    SystemSettings.load()
                    self.assert_off()

    def assert_off_in_the_configuration(self):
        with patch('dlux.models.SystemSettings.load', side_effect=RuntimeError('not read')), \
                self.assertLogs('dlux', 'WARNING'):
            self.assertIs(get_system_config()['backup_config']['run_in_background'], False)

    def test_config_json_reads_the_old_name(self):
        SystemSettings.objects.all().delete()
        cache.clear()
        with TemporaryDirectory() as folder:
            file = Path(folder) / 'config.json'
            file.write_text(json.dumps({'backup_config': {'use_celery': False}}), encoding='utf-8')
            bootstrap_system_settings_config_json(file)
        self.assert_off()


class SectionsButtonNameTests(SettingsSaveBase):
    """``sidebar_config.show_sections_manager`` is ``titlebar_config.show_sections_button``, in another column."""

    OLD, NEW = 'show_sections_manager', 'show_sections_button'

    def setUp(self):
        super().setUp()
        SystemSettings.objects.all().delete()
        cache.clear()
        row = SystemSettings.load()
        row.is_configured = True
        row.save()

    def store_raw(self, on, configured=True, **sidebar):
        """A row as an earlier release left it."""
        titlebar = {key: value for key, value in default_titlebar_config().items() if key != self.NEW}
        SystemSettings.objects.filter(pk=1).update(
            is_configured=configured, titlebar_config=titlebar,
            sidebar_config={'enabled': True, 'show_toolbar': True, 'entries': [], self.OLD: on, **sidebar})
        cache.clear()

    def shown(self):
        cache.clear()
        config = get_system_config()
        self.assertIs(config['titlebar'][self.NEW], config['titlebar_config'][self.NEW])
        self.assertNotIn(self.OLD, config['sidebar'])
        return config['titlebar'][self.NEW]

    def assert_switch(self, on):
        """What the pages, the settings window and, after a rollback, an earlier release make of the row."""
        self.assertIs(self.shown(), on)
        self.assertIs(self.form('titlebar').initial['titlebar_show_sections_button'], on)
        self.assertIs(stored()['sidebar_config'][self.OLD], on, 'It would turn after a rollback.')

    def test_the_choice_of_an_earlier_release_stays_through_every_save(self):
        saves = {
            'nothing': lambda: None,
            'the titlebar': lambda: self.assert_saved(self.post('titlebar', {
                'titlebar_height': 'dense', **({'titlebar_show_sections_button': 'on'} if self.on else {})})),
            'the sidebar': lambda: self.assert_saved(self.post('sidebar', {
                'sidebar_enabled': 'on', 'sidebar_config': json.dumps({'entries': [], 'density': 'dense'})})),
            'a window drawn before the update': lambda: self.assert_saved(self.post('sidebar', {
                'sidebar_enabled': 'on', 'sidebar_config': json.dumps({'entries': [], self.OLD: not self.on})})),
            'the search': lambda: self.assert_saved(self.post('search', {'global_search_enabled': 'on'})),
            'components': lambda: self.assert_saved(self.post('layout', {'default_modal_size': 'wide'})),
            'the whole row': lambda: SystemSettings.load().save(),
            'one column': lambda: SystemSettings.objects.get().save(update_fields=['sidebar_config']),
            'the other': lambda: SystemSettings.objects.get().save(update_fields=['titlebar_config']),
        }
        for self.on in (False, True):
            for name, save in saves.items():
                with self.subTest(name, on=self.on):
                    self.store_raw(self.on)
                    save()
                    self.assert_switch(self.on)
                    SystemSettings.load().save()
                    self.assert_switch(self.on)

    def test_turned_in_the_window_an_earlier_release_would_see_it_too(self):
        for on in (False, True):
            with self.subTest(on=on):
                self.store_raw(not on, density='dense')
                self.assert_saved(self.post('titlebar', {'titlebar_show_sections_button': 'on'} if on else {}))
                self.assert_switch(on)
                self.assertEqual(stored()['sidebar_config']['density'], 'dense')

    def test_the_project_is_asked_only_where_the_row_says_nothing(self):
        for project in ({'sidebar': {self.OLD: False}}, {'side_nav': {self.OLD: 'no'}}, {'topbar': {self.NEW: False}}):
            with self.subTest(project), override_settings(DLUX_CONFIG=project):
                self.store_raw(True)
                self.assertIs(self.shown(), True)
                titlebar = {key: value for key, value in default_titlebar_config().items() if key != self.NEW}
                SystemSettings.objects.filter(pk=1).update(sidebar_config={}, titlebar_config=titlebar)
                self.assertIs(self.shown(), False)
                self.assertIs(self.form('titlebar').initial['titlebar_show_sections_button'], False)
                apply_system_settings_import(SystemSettings.load(), {'titlebar_config': {'show_title': False}})
                self.assertIs(self.shown(), False)
                self.assertEqual(stored()['sidebar_config'], {}, 'The sidebar would no longer be the project\'s.')
                for sidebar in ({}, {'enabled': True}):
                    SystemSettings.objects.filter(pk=1).update(sidebar_config=sidebar, titlebar_config={})
                    self.assertIs(self.shown(), False)
                    self.assertIs(self.form('titlebar').initial['titlebar_show_sections_button'], False)
                    SystemSettings.load().save()
                    self.assertIs(self.shown(), False)

    def test_the_switch_brings_no_other_setting_of_its_group_along(self):
        """Before the first setup a stored group counts whole where it differs from the defaults."""
        with override_settings(DLUX_CONFIG={'titlebar': {'title_align': 'center'}, 'sidebar': {'density': 'dense'}}):
            self.store_raw(False, configured=False)
            config = get_system_config()
            self.assertEqual((config['titlebar']['title_align'], config['titlebar'][self.NEW]), ('center', False))
            self.assertEqual(config['sidebar']['density'], 'dense')

    def test_the_settings_of_the_project_and_config_json(self):
        for source in (
            {'sidebar': {self.OLD: False}}, {'sidebar_config': {self.OLD: False}, 'titlebar': {'show_title': False}},
            {'side_nav': {self.OLD: False}, 'titlebar_config': {'title_size': 'lg'}},
            {'sidebar': {self.OLD: True}, 'titlebar': {self.NEW: False}}, {'topbar': {self.NEW: False}},
        ):
            with self.subTest(source):
                SystemSettings.objects.all().delete()
                cache.clear()
                with override_settings(DLUX_CONFIG=source):
                    with patch('dlux.models.SystemSettings.load', side_effect=RuntimeError('not read')), \
                            self.assertLogs('dlux', 'WARNING'):
                        self.assertIs(get_system_config()['titlebar'][self.NEW], False)
                    SystemSettings.load()
                    self.assertIs(self.shown(), False)
                SystemSettings.objects.all().delete()
                cache.clear()
                with TemporaryDirectory() as folder:
                    file = Path(folder) / 'config.json'
                    file.write_text(json.dumps(source), encoding='utf-8')
                    bootstrap_system_settings_config_json(file)
                self.assertIs(self.shown(), False)

    def test_an_import_an_export_and_the_undo(self):
        for start in (True, False):
            for group, name in (('sidebar_config', self.OLD), ('sidebar', self.OLD), ('titlebar_config', self.NEW), ('titlebar', self.NEW)):
                with self.subTest(start=start, group=group):
                    self.store_raw(start, density='dense')
                    answer = self.client.post(reverse('system_settings_import_preview'),
                                              {'config_file': _upload({group: {name: not start}})})
                    self.assertEqual(answer.json()['change_count'], 1)
                    html = self.client.get(reverse('system_settings_import_review')).json()['html']
                    self.assertIn(f'titlebar_config:{self.NEW}', html)
                    self.assertNotIn(self.OLD, html)
                    password_typed(self.client)
                    done = self.client.post(reverse('system_settings_import_apply'), {'apply': [f'titlebar_config:{self.NEW}']})
                    self.assertEqual(done.status_code, 200, done.content)
                    self.assert_switch(not start)
                    self.assertEqual(stored()['sidebar_config']['density'], 'dense')
                    self.assertEqual(self.client.post(reverse('system_settings_import_revert')).status_code, 200)
                    self.assert_switch(start)

    def test_an_export_brings_it_back_and_is_no_change_for_the_same_site(self):
        for on in (True, False):
            with self.subTest(on=on):
                self.store_raw(on)
                payload = json.loads(json.dumps(export_system_settings_payload()))
                self.assertIs(payload['settings']['sidebar_config'][self.OLD], on, 'An earlier release reads this one.')
                groups = {name: payload['settings'][name] for name in ('sidebar_config', 'titlebar_config')}
                answer = self.client.post(reverse('system_settings_import_preview'), {'config_file': _upload(groups)})
                self.assertEqual(answer.json()['change_count'], 0)
                self.store_raw(not on)
                apply_system_settings_import(SystemSettings.load(), payload)
                self.assert_switch(on)

    def test_code_that_writes_either_name_is_heard(self):
        for column, name in (('sidebar_config', self.OLD), ('titlebar_config', self.NEW)):
            for on in (False, True, False):
                for update_fields in (None, [column]):
                    with self.subTest(name=name, on=on, update_fields=update_fields):
                        self.store_raw(not on)
                        row = SystemSettings.objects.get()
                        setattr(row, column, {**getattr(row, column), name: on})
                        row.save(update_fields=update_fields)
                        self.assert_switch(on)

    def test_the_log_names_the_new_switch_alone_and_the_move_is_no_change(self):
        def logged():
            return {name: entry.details[name] for entry in ActivityLog.objects.filter(model_key='dlux.systemsettings')
                    for name in ('sidebar_config', 'titlebar_config') if name in entry.details}

        for on in (True, False):
            with self.subTest(on=on):
                self.store_raw(on)
                self.assert_saved(self.post('titlebar', {name: value for name, value in self.form('titlebar').initial.items() if value}))
                ActivityLog.objects.all().delete()
                self.store_raw(on)
                values = {name: value for name, value in self.form('titlebar').initial.items() if value}
                self.assert_saved(self.post('titlebar', values))
                self.assertEqual(logged(), {})
                values.pop('titlebar_show_sections_button', None)
                self.assert_saved(self.post('titlebar', {**values, **({} if on else {'titlebar_show_sections_button': 'on'})}))
                self.assertEqual(set(logged()), {'titlebar_config'})
                self.assertIn(f"'{self.NEW}': {not on}", logged()['titlebar_config']['new'])

    def test_a_source_keeps_its_groups_and_their_names(self):
        aliases = {'sidebar': 'sidebar_config', 'titlebar': 'titlebar_config'}
        for given, expected in (
            ({'sidebar': {self.OLD: False, 'density': 'dense'}}, {'sidebar': {'density': 'dense'}, 'titlebar_config': {self.NEW: False}}),
            ({'sidebar': {self.OLD: False}, 'titlebar': {'show_title': True}}, {'sidebar': {}, 'titlebar': {'show_title': True, self.NEW: False}}),
            ({'sidebar_config': {self.OLD: False}, 'titlebar': {self.NEW: True}}, {'sidebar_config': {}, 'titlebar': {self.NEW: True}}),
            ({'sidebar': {'density': 'dense'}}, {'sidebar': {'density': 'dense'}}), ({'sidebar': None}, {'sidebar': None}), ([], []),
        ):
            with self.subTest(given):
                self.assertEqual(switches_in_place(given, aliases), expected)


class HomepageNamesTests(SettingsSaveBase):
    """The pages read ``homepage_config``; what a project writes under the older names still gets there."""

    PUBLIC = {'public_root': True, 'public_root_split_enabled': True, 'public_root_url': '/shop/',
              'public_root_title': 'A shop', 'show_titlebar_on_public': True}
    AS_STORED = {'enabled': True, 'separate_url': True, 'url': '/shop/', 'title': 'A shop', 'show_titlebar': True}

    def setUp(self):
        super().setUp()
        self.start()

    def start(self, **columns):
        SystemSettings.objects.all().delete()
        cache.clear()
        SystemSettings.load()
        SystemSettings.objects.filter(pk=1).update(is_configured=True, **columns)
        cache.clear()

    def assert_pages(self, home, public=None, allowed=None):
        """What the pages work with, after another request too, and that both columns say the same after a save."""
        cache.clear()
        homepage = get_system_config()['homepage_config']
        self.assertEqual(homepage['default_url'], home)
        for name, value in (public or {}).items():
            self.assertEqual(homepage['public'][name], value, name)
        if allowed is not None:
            self.assertIs(homepage['allow_user_override'], allowed)
        self.assertEqual(self.client.get('/').headers.get('Location'), home)
        visitor = self.client_class()
        self.assertEqual(
            visitor.get('/').headers.get('Location'),
            homepage['public']['url'] if homepage['public']['separate_url'] else home if homepage['public']['enabled']
            else reverse('login'))

    def assert_in_line(self):
        row = stored()
        copies = homepage_config_legacy_values(row['homepage_config'])
        self.assertEqual(row['home_url'], copies['home_url'])
        self.assertEqual(row['public_root_config'], copies['public_root_config'])
        self.assertIs(row['profile_config']['allow_user_home_url'], copies['allow_user_home_url'])

    def test_a_raw_write_of_the_older_columns_alone_reaches_the_pages(self):
        home = reverse('options_view')
        SystemSettings.objects.filter(pk=1).update(home_url=home, public_root_config=self.PUBLIC)
        self.assert_pages(home, self.AS_STORED)
        self.assertEqual(self.form('homepage').initial['home_url'], home)
        self.assertEqual(self.form('homepage').initial['public_root_title'], 'A shop')

    def test_the_first_save_after_it_keeps_it(self):
        home = reverse('options_view')
        for save in (
            lambda: SystemSettings.load().save(),
            lambda: SystemSettings.objects.get().save(update_fields=['extra_config']),
            lambda: self.assert_saved(self.post('layout', {'default_modal_size': 'wide'})),
            lambda: apply_system_settings_import(SystemSettings.load(), {'default_theme': 'dark'}),
        ):
            with self.subTest(save=save):
                self.start(home_url=home, public_root_config=self.PUBLIC)
                save()
                self.assert_pages(home, self.AS_STORED)
        SystemSettings.objects.get().save()
        self.assert_in_line()

    def test_a_change_of_one_older_name_after_it_keeps_the_rest(self):
        home = reverse('options_view')
        for update_fields in (None, ['public_root_config'], ['public_root_title']):
            with self.subTest(update_fields=update_fields):
                self.start(home_url=home, public_root_config=self.PUBLIC)
                row = SystemSettings.load()
                row.public_root_title = 'Another shop'
                row.save(update_fields=update_fields)
                self.assert_pages(home, {**self.AS_STORED, 'title': 'Another shop'})
                self.assert_in_line()

    def test_the_older_attributes_of_a_row_are_heard(self):
        home = reverse('options_view')
        for update_fields in (None, ['home_url', 'public_root_config', 'profile_config']):
            for homepage in ({}, {'default_url': '/before/', 'public': {'title': 'Before'}}):
                with self.subTest(update_fields=update_fields, homepage=homepage):
                    self.start()
                    row = SystemSettings.load()
                    row.homepage_config = homepage
                    row.save()
                    row = SystemSettings.load()
                    row.home_url = home
                    for name, value in self.PUBLIC.items():
                        setattr(row, name, value)
                    row.profile_config = {**row.profile_config, 'allow_user_home_url': True}
                    row.save(update_fields=update_fields)
                    self.assert_pages(home, self.AS_STORED, allowed=True)
                    self.assert_in_line()

    def test_a_raw_write_beside_a_homepage_that_is_set_changes_nothing(self):
        """Nobody can tell which of the two is newer, so the column that counts does."""
        home = reverse('options_view')
        row = SystemSettings.load()
        row.homepage_config = {'default_url': home}
        row.save()
        SystemSettings.objects.filter(pk=1).update(home_url='/elsewhere/')
        self.assert_pages(home)
        SystemSettings.load().save()
        self.assert_in_line()

    def test_the_address_of_the_first_releases_is_no_choice(self):
        self.start(home_url='/sys/')
        SystemSettings.objects.filter(pk=1).update(is_configured=False)
        cache.clear()
        self.assertEqual(get_system_config()['home_url'], '/accounts/profile/')

    def test_keys_of_a_newer_release_stay(self):
        self.start(home_url='/a/', homepage_config={'of_a_newer_release': 1})
        row = SystemSettings.load()
        self.assertEqual((row.homepage_config['default_url'], row.homepage_config['of_a_newer_release']), ('/a/', 1))

    def test_an_import_with_the_older_names_changes_only_those(self):
        home = reverse('options_view')
        for start in ({}, {'default_url': home, 'allow_user_override': True, 'public': {'title': 'Before', 'url': '/kept/'}}):
            for settings in (
                {'public_root': True, 'public_root_title': 'A shop'},
                {'public_root_config': {'public_root': True, 'public_root_title': 'A shop'}},
                {'public': {'public_root': True, 'public_root_title': 'A shop'}},
            ):
                with self.subTest(start=start, settings=settings):
                    self.start()
                    row = SystemSettings.load()
                    row.homepage_config = start
                    row.save()
                    before = SystemSettings.load().homepage_config
                    apply_system_settings_import(SystemSettings.load(), settings)
                    after = SystemSettings.load().homepage_config
                    self.assertEqual(after, {
                        **before, 'public': {**before['public'], 'enabled': True, 'title': 'A shop'}})
                    self.assert_in_line()
        apply_system_settings_import(SystemSettings.load(), {'profile_config': {'allow_user_home_url': False}})
        self.assertIs(SystemSettings.load().homepage_config['allow_user_override'], False)
        self.assert_in_line()

    def test_the_public_page_by_any_group_name_beside_another_older_name(self):
        home = reverse('options_view')
        beside = (
            ({}, {}, {}),
            ({'home_url': '/a/'}, {'default_url': '/a/'}, {}),
            ({'profile': {'allow_user_home_url': False}}, {'allow_user_override': False}, {}),
            ({'public_root_modal_size': 'wide'}, {}, {'modal_size': 'wide'}),
        )
        for group in ('public', 'public_root_config'):
            for on in (True, False):
                for other, changed, changed_public in beside:
                    with self.subTest(group=group, on=on, other=other), TemporaryDirectory() as folder:
                        self.start()
                        row = SystemSettings.load()
                        row.homepage_config = {
                            'default_url': home, 'allow_user_override': True,
                            'public': {'enabled': not on, 'title': 'Before', 'url': '/kept/'}}
                        row.save()
                        before = SystemSettings.load().homepage_config
                        file = Path(folder) / 'settings.json'
                        file.write_text(json.dumps(
                            {**other, group: {'public_root': on, 'public_root_title': 'A shop'}}), encoding='utf-8')
                        call_command('dlux_settings', 'import', '--input', str(file), stdout=StringIO())
                        cache.clear()
                        self.assertEqual(SystemSettings.load().homepage_config, {
                            **before, **changed,
                            'public': {**before['public'], 'enabled': on, 'title': 'A shop', **changed_public}})
                        self.assert_in_line()

    def test_a_name_by_itself_counts_before_the_one_in_its_group(self):
        for group in ('public', 'public_root_config'):
            with self.subTest(group=group):
                self.start()
                apply_system_settings_import(
                    SystemSettings.load(), {group: {'public_root': True, 'public_root_title': 'In it'}, 'public_root_title': 'Alone'})
                public = SystemSettings.load().homepage_config['public']
                self.assertEqual((public['enabled'], public['title']), (True, 'Alone'))

    def test_the_review_names_a_page_that_is_missing_by_any_group_name(self):
        for group in ('public', 'public_root_config'):
            with self.subTest(group=group):
                self.client.post(reverse('system_settings_import_preview'), {
                    'config_file': _upload({'home_url': '/', group: {'public_root_url': '/no-such-page/'}})})
                self.assertIn('/no-such-page/', self.client.get(reverse('system_settings_import_review')).json()['html'])

    def test_in_a_file_with_both_the_homepage_counts(self):
        file = {'homepage_config': {'default_url': '/new/'}, 'home_url': '/old/', 'public_root': True,
                'profile_config': {'allow_user_home_url': True}}
        apply_system_settings_import(SystemSettings.load(), file)
        homepage = SystemSettings.load().homepage_config
        self.assertEqual((homepage['default_url'], homepage['public']['enabled']), ('/new/', False))
        self.assert_in_line()

    def test_the_settings_of_the_project_under_the_older_names(self):
        home = reverse('options_view')
        with override_settings(DLUX_CONFIG={'home_url': home, 'profile': {'allow_user_home_url': True}, **self.PUBLIC}):
            self.start()
            self.assert_pages(home, self.AS_STORED, allowed=True)
            self.assert_in_line()
            # A field that is sent empty takes what the project names.
            row = SystemSettings.load()
            row.homepage_config = {}
            row.save()
            self.assert_saved(self.post('homepage', {'home_url': '', 'public_root_url': ''}))
            self.assert_pages(home, {'url': '/shop/'})

    def test_the_older_names_in_the_configuration_are_copies(self):
        row = SystemSettings.load()
        row.homepage_config = {'default_url': '/a/', 'allow_user_override': True, 'public': dict(self.AS_STORED)}
        row.save()
        cache.clear()
        config = get_system_config()
        self.assertEqual({name: config[name] for name in self.PUBLIC}, self.PUBLIC)
        self.assertEqual({name: config['public_root_config'][name] for name in self.PUBLIC}, self.PUBLIC)
        self.assertEqual((config['home_url'], config['navigation']['home_url']), ('/a/', '/a/'))
        self.assertIs(config['security']['public_root'], True)
        self.assertIs(config['profile_config']['allow_user_home_url'], True)
        exported = export_system_settings_payload()['settings']
        self.assertEqual((exported['home_url'], exported['public_root_url']), ('/a/', '/shop/'))

    def test_dlux_reads_the_older_names_only_where_a_source_is_translated(self):
        """A page, a view or a form that asks for one of them would miss the homepage after 1.26.0."""
        package = Path(__file__).resolve().parents[1]
        translated = {
            'utils/config.py', 'utils/import_export.py', 'models/settings.py', 'models/base.py',
            'system/old_names.py', 'system/normalizers.py', 'system/schema.py', 'system/constants.py',
            'system/defaults.py', 'system/registry.py', 'system/settings_keys.py',
            # The names of its fields, and of the texts that belong to them.
            'forms/settings_steps/homepage.py', 'forms/settings_steps/profile.py',
        }
        asks = re.compile(
            r"""(?:\.get\(\s*|getattr\(\w+,\s*|\w\[)['"](?:public_root\w*|show_\w+_on_public|allow_user_home_url)['"]"""
            r"""|(?:config|settings|row|instance|draft)(?:\.get\(\s*|\[)['"]home_url['"]"""
            r"""|\w\.(?:public_root\w*|show_\w+_on_public|allow_user_home_url)\b"""
            r"""|(?:CONFIG|config|settings|row|instance|draft)\.home_url\b""")
        found = [
            f'{path.relative_to(package)}: {match.group()}'
            for folder in ('**/*.py', 'templates/**/*.html') for path in sorted(package.glob(folder))
            if path.relative_to(package).parts[0] not in ('tests', 'migrations', 'translations')
            and str(path.relative_to(package)) not in translated
            for match in asks.finditer(path.read_text(encoding='utf-8'))
        ]
        self.assertEqual(found, [])


class SwitchWithoutEffectTests(SettingsSaveBase):
    """``show_sidebar_on_public`` drew nothing. Wherever a project still has it, it is taken without a word."""

    SOURCES = (
        {'show_sidebar_on_public': True},
        {'public_root': {'show_sidebar_on_public': True}},
        {'public_root_config': {'show_sidebar_on_public': True}},
        {'homepage_config': {'public': {'show_sidebar': True}}},
    )

    def assert_off(self):
        cache.clear()
        config = get_system_config()
        self.assertIs(config['show_sidebar_on_public'], False)
        self.assertIs(config['public_root_config']['show_sidebar_on_public'], False)
        self.assertIs(config['homepage_config']['public']['show_sidebar'], False)

    def test_the_settings_of_a_project(self):
        for source in self.SOURCES:
            with self.subTest(source), override_settings(DLUX_CONFIG=source):
                SystemSettings.objects.all().delete()
                self.assert_off()

    def test_a_file_changes_nothing_and_is_not_reviewed(self):
        SystemSettings.load()
        SystemSettings.objects.filter(pk=1).update(is_configured=True)
        for source in self.SOURCES:
            with self.subTest(source):
                answer = self.client.post(
                    reverse('system_settings_import_preview'), {'config_file': _upload(source)}).json()
                self.assertEqual(answer['change_count'], 0, answer)
                self.assertNotIn(
                    'sidebar_on_public', self.client.get(reverse('system_settings_import_review')).content.decode())
                apply_system_settings_import(SystemSettings.load(), source)
                self.assert_off()

    def test_a_row_that_has_it_on(self):
        SystemSettings.load()
        SystemSettings.objects.filter(pk=1).update(
            is_configured=True, public_root_config={'public_root': True, 'show_sidebar_on_public': True},
            homepage_config={'default_url': '/a/', 'public': {'enabled': True, 'show_sidebar': True}})
        self.assert_off()
        self.assertNotIn('show_sidebar_on_public', self.form('homepage').fields)
        ActivityLog.objects.all().delete()
        self.assert_saved(self.post('homepage', {'home_url': '/a/', 'public_root': 'on', 'show_sidebar_on_public': 'on'}))
        self.assertIs(stored()['homepage_config']['public']['show_sidebar'], False)
        said = ''.join(str(entry.details) for entry in ActivityLog.objects.all())
        self.assertNotIn('show_sidebar', said)

    def test_an_export_can_go_to_an_earlier_release(self):
        SystemSettings.load()
        settings = export_system_settings_payload()['settings']
        self.assertIs(settings['show_sidebar_on_public'], False)
        self.assertIs(settings['homepage_config']['public']['show_sidebar'], False)


class ReportBackupSwitchTests(SimpleTestCase):
    def test_either_name_and_the_new_one_first(self):
        for reports, on in (
            ({}, True),
            ({'backup_use_celery': False}, False),
            ({'backup_run_in_background': False}, False),
            ({'backup_run_in_background': True, 'backup_use_celery': False}, True),
            ({'backup_run_in_background': False, 'backup_use_celery': True}, False),
        ):
            with self.subTest(reports), override_settings(DLUX_CONFIG={'reports': reports}), \
                    patch('dlux.taskrunner.worker_alive', return_value=True):
                self.assertIs(report_backup_worker_available(), on)


class DoctorNamesTheOldNamesTests(SimpleTestCase):
    def check(self, config=None, file=None):
        with TemporaryDirectory() as folder:
            if file is not None:
                (Path(folder) / 'config.json').write_text(json.dumps(file), encoding='utf-8')
            with override_settings(DLUX_CONFIG=config or {}, BASE_DIR=folder):
                return doctor._check_old_names(None)

    def test_a_file_with_only_the_old_name_is_named(self):
        for file in ({'backup_config': {'use_celery': True}},
                     {'format': 'django-lux.system-settings', 'settings': {'backup_config': {'use_celery': True}}}):
            with self.subTest(file):
                found = self.check(file=file)
                self.assertEqual(found.status, doctor.WARNING)
                self.assertIn('config.json: backup_config.use_celery is now run_in_background', found.detail)
                self.assertIn('1.26.0', found.remedy)

    def test_a_switch_without_effect_is_not_named(self):
        for source in SwitchWithoutEffectTests.SOURCES:
            with self.subTest(source):
                self.assertNotEqual(self.check(source, source).status, doctor.WARNING)

    def test_a_switch_that_moved_to_another_group(self):
        for name in ('sidebar_config', 'sidebar', 'side_nav'):
            with self.subTest(name):
                found = self.check(file={name: {'show_sections_manager': True}, 'titlebar': {'show_title': True}})
                self.assertIn(f'{name}.show_sections_manager is now titlebar_config.show_sections_button', found.detail)
                self.assertEqual(self.check({
                    name: {'show_sections_manager': False}, 'topbar': {'show_sections_button': False}}).status, doctor.OK)

    def test_the_settings_of_the_project_too(self):
        found = self.check({'backup': {'use_celery': False}, 'reports': {'backup_use_celery': False}})
        self.assertIn('DLUX_CONFIG: backup.use_celery is now run_in_background', found.detail)
        self.assertIn('reports.backup_use_celery is now backup_run_in_background', found.detail)

    def test_a_homepage_that_only_the_older_names_describe(self):
        found = self.check({'home_url': '/a/'}, {
            'public_root': False, 'profile_config': {'allow_user_home_url': True}, 'public_root_config': {'public_root_url': '/b/'}})
        self.assertIn('DLUX_CONFIG: home_url is now homepage_config.default_url', found.detail)
        for text in ('public_root is now homepage_config.public.enabled',
                     'profile_config.allow_user_home_url is now homepage_config.allow_user_override',
                     'public_root_config.public_root_url is now homepage_config.public.url'):
            self.assertIn(text, found.detail)
        for name in ('homepage_config', 'homepage'):
            self.assertEqual(self.check(file={'home_url': '/a/', name: {'default_url': '/a/'}}).status, doctor.OK)

    def test_older_homepage_names_inside_the_homepage_group(self):
        for name in ('homepage_config', 'homepage', 'public_homepage'):
            with self.subTest(name):
                found = self.check({name: {'home_url': '/a/', 'public_root': True, 'public_root_title': 'T', 'public': {'title': 'T'}}})
                self.assertIn(f'{name}.home_url is now homepage_config.default_url', found.detail)
                self.assertIn(f'{name}.public_root is now homepage_config.public.enabled', found.detail)
                self.assertNotIn('public_root_title', found.detail)
                self.assertEqual(self.check({name: {'home_url': '/a/', 'default_url': '/a/'}}).status, doctor.OK)

    def test_a_search_that_only_the_older_names_describe(self):
        older = {'global_search_mode': 'always', 'global_search_include_data': True}
        for name in ('titlebar_config', 'titlebar', 'topbar', 'search_config', 'search'):
            with self.subTest(name):
                found = self.check({name: older})
                self.assertIn(
                    f'{name}.global_search_mode is now search_config.enabled and search_config.display_mode', found.detail)
                self.assertIn(f'{name}.global_search_include_data is now search_config.include_data', found.detail)
        for name in ('search_config', 'search', 'global_search'):
            with self.subTest(name):
                self.assertEqual(self.check(file={'titlebar_config': older, name: {'enabled': True}}).status, doctor.OK)

    def test_what_dlux_exports_needs_no_older_name(self):
        row = SystemSettings(homepage_config={'default_url': '/a/'}, backup_config={'run_in_background': False})
        self.assertEqual(self.check(file=json.loads(json.dumps(export_system_settings_payload(row)))).status, doctor.OK)

    def test_the_remedy_keeps_a_switch_that_is_off_off_after_a_rollback(self):
        found = self.check({'reports': {'backup_use_celery': False}})
        self.assertIn('under both names', found.remedy)
        self.assertEqual(self.check({
            'backup': {'run_in_background': False, 'use_celery': False},
            'reports': {'backup_run_in_background': False, 'backup_use_celery': False}}).status, doctor.OK)

    def test_the_new_name_beside_it_says_enough(self):
        both = {'backup_config': {'run_in_background': False, 'use_celery': False}}
        self.assertEqual(self.check(both, both).status, doctor.OK)
        self.assertEqual(self.check().status, doctor.OK)
        self.assertEqual(self.check(file=['not', 'settings']).status, doctor.OK)
