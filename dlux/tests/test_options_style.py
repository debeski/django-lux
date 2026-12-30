"""The one switch to Compact: a style counts once somebody chose it (dlux.system.options_style)."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.urls import reverse

from dlux.models import ActivityLog, SystemSettings, SystemSettingsSnapshot
from dlux.system import preview as settings_preview
from dlux.system.constants import SETUP_STEP_INDEX
from dlux.templatetags.dlux_translation import format_log_details, render_log_details_panel
from dlux.translations import get_strings
from dlux.utils import get_system_config
from dlux.utils.import_export import (
    bootstrap_system_settings_config_json,
    export_system_settings_payload,
    without_unmarked_style,
)

AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


class StyleCase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = get_user_model().objects.create_superuser('style-admin', 'a@example.com', 'pw12345!')
        self.client.force_login(self.admin)

    def older(self, style='tabs', configured=True):
        """A site as an earlier release left it: its style is stored, and nothing says who put it there."""
        SystemSettings.objects.all().delete()
        cache.clear()
        row = SystemSettings.load()
        row.is_configured = configured
        row.save()
        self.write_as_older(style)

    def write_as_older(self, style):
        """An earlier release writes the whole layout and knows nothing of the column."""
        layout = {**SystemSettings.objects.get().layout_config, 'options_style': style}
        with connection.cursor() as cursor:
            cursor.execute('UPDATE dlux_systemsettings SET layout_config = %s', [json.dumps(layout)])
        cache.clear()

    def stored(self):
        cache.clear()
        row = SystemSettings.objects.get()
        return row.layout_config.get('options_style'), row.options_style_rev

    def shown(self):
        cache.clear()
        return self.client.get(reverse('options_view')).content.decode().split('data-options-style="')[1].split('"')[0]

    def save_step(self, step, **data):
        response = self.client.post(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f'?step={SETUP_STEP_INDEX[step]}', data, **AJAX)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json().get('success'), response.content)


class SwitchTests(StyleCase):
    def test_every_older_site_reads_as_compact_and_keeps_its_own_style_stored(self):
        for style in ('tabs', 'cards', 'compact'):
            with self.subTest(style):
                self.older(style)
                self.assertEqual(self.shown(), 'compact')
                self.assertEqual(get_system_config()['options_style'], 'compact')
                SystemSettings.load().save()
                self.save_step('branding', footer_text='Another step')
                self.assertEqual(self.stored(), (style, 0))

    def test_a_site_without_a_setup_reads_as_compact(self):
        self.older('cards', configured=False)
        self.assertEqual(get_system_config()['options_style'], 'compact')

    def test_the_step_shows_the_style_in_force_and_its_save_is_a_choice(self):
        self.older('cards')
        form = self.client.get(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f"?step={SETUP_STEP_INDEX['layout']}", **AJAX)
        self.assertRegex(form.json()['html'], r'name="options_style"[^>]*value="compact"[^>]*checked')
        self.save_step('layout', options_style='tabs')
        self.assertEqual(self.stored(), ('tabs', 1))
        self.assertEqual(self.shown(), 'tabs')

    def test_a_choice_survives_the_older_release_and_a_second_update(self):
        self.older('tabs')
        self.save_step('layout', options_style='cards')
        self.write_as_older('cards')
        self.assertEqual(self.shown(), 'cards')
        # Chosen there, after a choice was made here: it counts as well.
        self.write_as_older('tabs')
        self.assertEqual(self.shown(), 'tabs')

    def test_a_preview_shows_the_style_that_is_being_chosen_and_stores_nothing(self):
        self.older('tabs')
        answer = self.client.post(
            reverse('system_settings_preview_draft') + f"?step={SETUP_STEP_INDEX['layout']}", {'options_style': 'cards'}, **AJAX)
        page = self.client.get(reverse('options_view'), {settings_preview.PREVIEW_PARAM: answer.json()['token']})
        self.assertContains(page, 'data-options-style="cards"')
        self.assertEqual(self.stored(), ('tabs', 0))


class LogTests(StyleCase):
    """What the activity log says of the style: the page's old and new one, never the bare mark."""

    def entry(self):
        return ActivityLog.objects.filter(model_key='dlux.systemsettings').latest('pk').details

    def test_a_choice_is_named_even_where_the_stored_style_stays(self):
        self.older('tabs')
        self.save_step('layout', options_style='tabs')
        details = self.entry()
        self.assertEqual(details['options_style'], {'old': 'compact', 'new': 'tabs'})
        self.assertNotIn('options_style_rev', details)
        for lang in ('en', 'ar'):
            words = get_strings(lang)
            with self.subTest(lang=lang), patch('dlux.templatetags.dlux_translation.current_strings', return_value=words):
                for html in (format_log_details(details, 'dlux.systemsettings'), render_log_details_panel(details, 'dlux.systemsettings')):
                    for key in ('form_sys_options_style', 'options_style_compact', 'options_style_tabs'):
                        self.assertIn(words[key], html)
                    self.assertNotIn('options style', html)
        # Another model's field of that name is its own.
        self.assertIn('options style', format_log_details(details, 'shop.page'))

    def test_a_style_that_only_became_settled_is_not_told_as_a_change(self):
        self.older('compact')
        self.save_step('layout', default_form_density='dense', options_style='compact')
        self.assertEqual(self.stored(), ('compact', 1))
        self.assertFalse({'options_style', 'options_style_rev'} & set(self.entry()))


class SettingsFileTests(StyleCase):
    OLD = {'format': 'django-lux.system-settings', 'version': 1, 'dlux_version': '1.17.1',
           'settings': {'options_style': 'tabs', 'table_edges': 'half_rounded'}}
    MARKED = {**OLD, 'options_style_rev': 1}
    BY_HAND = {'options_style': 'tabs', 'table_edges': 'half_rounded', 'layout': {'options_style': 'cards'}}

    def test_a_file_loses_a_style_it_does_not_vouch_for(self):
        self.assertEqual(without_unmarked_style(self.OLD)['settings'], {'table_edges': 'half_rounded'})
        self.assertEqual(without_unmarked_style(self.BY_HAND), {'table_edges': 'half_rounded', 'layout': {}})
        for file in (self.MARKED, {**self.BY_HAND, 'options_style_rev': 1}, [], None):
            self.assertIs(without_unmarked_style(file), file)
        self.assertEqual(self.OLD['settings']['options_style'], 'tabs')

    def unreviewed(self, file):
        """The three places that take a file as it is, each on a new site: what they stored."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text(json.dumps(file))
            self.older('compact', configured=False)
            bootstrap_system_settings_config_json(path)
            yield 'config.json', self.stored()
            self.older('compact')
            call_command('dlux_settings', 'import', input_path=str(path), stdout=io.StringIO())
            yield 'command', self.stored()
        self.older('compact', configured=False)
        session = self.client.session
        session['dlux_initial_setup_language'] = 'en'
        session.save()
        upload = SimpleUploadedFile('settings.json', json.dumps(file).encode(), content_type='application/json')
        with self.settings(BASE_DIR=Path('/nonexistent')):
            self.assertTrue(self.client.post(reverse('system_setup'), {'settings_import_file': upload}, **AJAX).json()['ok'])
        yield 'wizard', self.client.session['dlux_setup_import']['settings'].get('options_style', 'none')

    def test_an_older_file_does_not_bring_its_style_where_nobody_reviews_it(self):
        for file in (self.OLD, self.BY_HAND):
            for place, found in self.unreviewed(file):
                with self.subTest(place=place):
                    self.assertEqual(found, 'none' if place == 'wizard' else ('compact', 0))
                    if place != 'wizard':
                        self.assertEqual(SystemSettings.objects.get().layout_config['table_edges'], 'half_rounded')

    def test_a_marked_file_brings_it(self):
        for place, found in self.unreviewed(self.MARKED):
            with self.subTest(place=place):
                self.assertEqual(found, 'tabs' if place == 'wizard' else ('tabs', 1))

    def test_an_export_holds_the_style_in_force_and_its_mark(self):
        self.older('cards')
        payload = export_system_settings_payload()
        self.assertEqual((payload['settings']['options_style'], payload['options_style_rev']), ('compact', 1))
        self.save_step('layout', options_style='cards')
        cache.clear()
        self.assertEqual(export_system_settings_payload()['settings']['options_style'], 'cards')

    def review(self, file, *keys):
        upload = SimpleUploadedFile('config.json', json.dumps(file).encode(), content_type='application/json')
        found = self.client.post(reverse('system_settings_import_preview'), {'config_file': upload}).json()
        self.assertTrue(found['ok'])
        changes = self.client.session['dlux_settings_import_pending']
        self.assertTrue(self.client.post(reverse('system_settings_import_apply'), {'apply': keys}).json()['ok'])
        return json.dumps(changes), found

    def test_a_reviewed_file_offers_the_style_and_a_ticked_one_is_a_choice(self):
        self.older('cards')
        changes, found = self.review(self.OLD, 'options_style')
        self.assertIn('options_style', changes)
        self.assertEqual(found['unknown_keys'], [])
        self.assertEqual(self.stored(), ('tabs', 1))

    def test_an_unticked_style_changes_nothing(self):
        self.older('cards')
        self.review(self.OLD, 'table_edges')
        self.assertEqual(self.stored(), ('cards', 0))

    def test_undo_brings_back_what_was_stored_chosen_or_not(self):
        self.older('cards')
        self.review(self.OLD, 'options_style')
        self.assertTrue(self.client.post(reverse('system_settings_import_revert')).json()['ok'])
        self.assertEqual(self.stored(), ('cards', 0))
        self.save_step('layout', options_style='cards')
        self.review(self.OLD, 'options_style')
        self.client.post(reverse('system_settings_import_revert'))
        self.assertEqual(self.stored(), ('cards', 1))

    def test_undo_of_an_older_release_leaves_the_style_alone(self):
        self.older('tabs')
        payload = export_system_settings_payload()
        del payload['options_style_rev']
        payload['settings']['options_style'] = 'tabs'
        SystemSettingsSnapshot.objects.create(reason='config_import', payload=payload, applied_keys=['table_edges'])
        self.save_step('layout', options_style='cards')
        self.assertTrue(self.client.post(reverse('system_settings_import_revert')).json()['ok'])
        self.assertEqual(self.stored(), ('cards', 1))
