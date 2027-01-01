"""A settings file chosen in the first-run setup wizard.

The server holds the file, applies it to the settings that are not saved yet and draws
the wizard from them, so whatever the wizard can show, a file can fill. Everything
here goes through the page: choose a file, load the wizard again, send what it drew.
"""
import json
import tempfile
from contextlib import contextmanager
from copy import deepcopy
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from dlux import options
from dlux.management.commands.migrator import Command as Migrator
from dlux.models import SystemSettings
from dlux.system.constants import SETUP_STEP_EMAIL, SETUP_STEP_EXTRAS, SETUP_STEP_IDENTITY, SETUP_STEP_NOTIFICATIONS
from dlux.tests import test_round2_ui
from dlux.tests.test_settings_persistence import _leaves, _put
from dlux.system.registry import iter_setting_groups
from dlux.utils.import_export import (
    apply_system_settings_import,
    export_system_settings_payload,
    load_system_settings_config_json,
)
from dlux.views.options import SETUP_IMPORT_KEY

FORMAT = 'django-lux.system-settings'


@contextmanager
def no_mail():
    status = {'available': False, 'reason': 'disabled'}
    with patch('dlux.utils.get_email_service_status', return_value=status):
        yield


class _WizardFields(HTMLParser):
    """What a browser would send for the wizard's form."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.data, self.inside, self.select, self.textarea = {}, False, None, None

    def add(self, name, value):
        self.data.setdefault(name, []).append(value)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.inside = 'dlux-system-setup-form' in (attrs.get('class') or '')
        if not self.inside:
            return
        name = attrs.get('name') if 'disabled' not in attrs else None
        if tag == 'input' and name:
            kind = attrs.get('type', 'text')
            if kind in ('checkbox', 'radio'):
                if 'checked' in attrs:
                    self.add(name, attrs.get('value', 'on'))
            elif kind not in ('file', 'submit', 'button'):
                self.add(name, attrs.get('value') or '')
        elif tag == 'select':
            self.select = {'name': name, 'multiple': 'multiple' in attrs, 'first': None, 'chosen': []}
        elif tag == 'option' and self.select:
            value = attrs.get('value') or ''
            if self.select['first'] is None:
                self.select['first'] = value
            if 'selected' in attrs:
                self.select['chosen'].append(value)
        elif tag == 'textarea':
            self.textarea = [name, '']

    def handle_data(self, data):
        if self.textarea:
            self.textarea[1] += data

    def handle_endtag(self, tag):
        if tag == 'form':
            self.inside = False
        elif tag == 'select' and self.select:
            chosen = self.select['chosen']
            if not chosen and not self.select['multiple'] and self.select['first'] is not None:
                chosen = [self.select['first']]
            for value in chosen:
                if self.select['name']:
                    self.add(self.select['name'], value)
            self.select = None
        elif tag == 'textarea' and self.textarea:
            if self.textarea[0]:
                self.add(self.textarea[0], self.textarea[1].removeprefix('\n'))
            self.textarea = None


class SetupImportCase(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse('system_setup')
        self.admin = get_user_model().objects.create_superuser('import-root', 'root@example.com', 'pw12345!')
        self.start()

    def start(self):
        """A server nobody has set up yet, with the wizard's language chosen."""
        SystemSettings.objects.all().delete()
        cache.clear()
        SystemSettings.load()
        self.client.force_login(self.admin)
        session = self.client.session
        session['dlux_initial_setup_language'] = 'en'
        session.pop(SETUP_IMPORT_KEY, None)
        session.save()

    def settings_row(self):
        cache.clear()
        return SystemSettings.load()

    def choose(self, content, name='settings.json'):
        raw = content if isinstance(content, bytes) else json.dumps(content).encode()
        upload = SimpleUploadedFile(name, raw, content_type='application/json')
        return self.client.post(self.url, {'settings_import_file': upload}, headers={'X-Requested-With': 'XMLHttpRequest'})

    def page(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def fields(self):
        parser = _WizardFields()
        parser.feed(self.page())
        return parser.data

    def finish(self, **changes):
        response = self.client.post(self.url, {**self.fields(), **changes})
        if response.status_code == 200:
            self.fail(response.context['form'].errors.as_text() or 'the wizard was drawn again')
        self.assertEqual(response.status_code, 302)
        return self.settings_row()

    def save_step(self, step):
        """Opens one settings window of a finished setup and saves what it drew."""
        url = f"{reverse('modal_manager', args=['dlux', 'SystemSettings', self.settings_row().pk])}?step={step}"
        parser = _WizardFields()
        parser.feed(self.client.get(url, headers={'X-Requested-With': 'XMLHttpRequest'}).json()['html'])
        response = self.client.post(url, parser.data, headers={'X-Requested-With': 'XMLHttpRequest'})
        self.assertTrue(response.json().get('success'), response.content[:2000])
        return self.settings_row()

    def import_and_finish(self, settings, **changes):
        self.assertEqual(self.choose({'format': FORMAT, 'settings': settings}).json(), {'ok': True, 'message': ''})
        return self.finish(**changes)


class RoundTripTests(SetupImportCase):
    maxDiff = None

    def exported(self, enabled):
        """Every setting DjangoLux declares, all switches on or all off, as an export."""
        row = SystemSettings(pk=1, is_configured=True, default_language='ar')
        for group in iter_setting_groups():
            config = group.default_factory()
            for path, default in list(_leaves(config)):
                if isinstance(default, bool):
                    _put(config, path, enabled)
            setattr(row, group.storage_field, group.normalizer(config))
        row.system_names = {'en': 'Round trip', 'ar': 'ذهاب وعودة'}
        row.auth_config.update(login_lockout_threshold=8, strong_password_min_length=16, inactivity_timeout_minutes=45)
        row.backup_config.update(
            schedule_interval_hours=12, retention_days=99, max_backups_to_keep=9, full_every_days=10, max_chain_length=30,
            stall_timeout_minutes=77, max_attempts=4, retry_delay_minutes=11, auto_export_target='exports/nightly',
        )
        row.email_config['switched_off'] = not enabled
        row.notification_config['flash'].update(position='bottom_end', size='compact', timeout_ms=9000, max_visible=7)
        row.notification_config['drawer']['preview_limit'] = 12
        row.notification_config['retention']['default_expiry_days'] = 90
        row.log_config['audit']['retention_days'] = 400
        row.client_ip_config = {'mode': 'x_forwarded_for', 'trusted_proxy_hops': 3}
        row.layout_config.update(ribbon_layout='inline', options_style='tabs', footer_text='Ours', table_edges='normal')
        row.tables_config.update(default_table_density='dense', columns={'auth.user': {'hidden': ['email'], 'order': ['username']}})
        row.login_config.update(style='fullpage', hero_message={'en': 'Hello', 'ar': 'أهلًا'})
        row.homepage_config['public'].update(url='/welcome/', title='Welcome')
        # Two that follow from others: what the public page shows, and how a search that is off opens.
        row.titlebar_config['hide_on_public_unauthenticated_index'] = not enabled
        row.search_config['display_mode'] = 'always' if enabled else 'icon'
        row.theme_config['theme_picker_location'] = 'titlebar'
        row.registration_config.update(terms_url='https://example.com/terms', terms_text={'en': 'Terms', 'ar': 'شروط'})
        row.extra_config = {
            'app': {'project.one': {'limit': 41}}, 'scanlink': {'enabled': enabled, 'sites': ['https://scan.example.com']},
            'entry_clipboard': {'enabled': enabled},
        }
        return json.loads(json.dumps(export_system_settings_payload(row), default=str))

    @override_settings(DEBUG=True, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_every_setting_of_an_export_is_saved_by_the_wizard(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                self.start()
                payload = self.exported(enabled)
                wanted = deepcopy(self.settings_row())
                apply_system_settings_import(wanted, payload, commit=False)
                self.assertTrue(self.choose(payload).json()['ok'])
                self.assertFalse(self.settings_row().is_configured, 'choosing a file saves nothing')
                saved = self.finish(email_config_password='typed-here')
                self.assertTrue(saved.is_configured)
                expected = dict(_leaves(json.loads(json.dumps(export_system_settings_payload(wanted)['settings'], default=str))))
                stored = dict(_leaves(json.loads(json.dumps(export_system_settings_payload(saved)['settings'], default=str))))
                lost = {
                    '.'.join(map(str, path)): (value, stored.get(path)) for path, value in expected.items()
                    if stored.get(path) != value and path != ('email_config', 'password_configured')
                }
                self.assertEqual(lost, {})
                self.assertNotIn(SETUP_IMPORT_KEY, self.client.session)

    def test_settings_the_file_leaves_out_keep_their_defaults(self):
        before = export_system_settings_payload(self.settings_row())['settings']
        saved = self.import_and_finish({'backup_config': {'max_backups_to_keep': 9}})
        self.assertEqual(saved.backup_config['max_backups_to_keep'], 9)
        self.assertEqual(saved.backup_config['schedule_interval_hours'], before['backup_config']['schedule_interval_hours'])
        self.assertEqual(saved.auth_config['login_lockout_threshold'], before['login_lockout_threshold'])

    def test_a_file_with_older_names_beside_the_homepage_of_the_project(self):
        with override_settings(DLUX_CONFIG={'homepage_config': {'default_url': '/mine/', 'public': {'title': 'Mine'}}}):
            self.start()
            saved = self.import_and_finish({
                'home_url': '/brought/', 'public_root': True, 'backup_config': {'use_celery': False},
                'sidebar_config': {'show_sections_manager': False}})
        self.assertIs(saved.titlebar_config['show_sections_button'], False)
        self.assertEqual(saved.homepage_config['default_url'], '/brought/')
        self.assertEqual(saved.homepage_config['public']['title'], 'Mine')
        self.assertIs(saved.homepage_config['public']['enabled'], True)
        self.assertEqual(saved.home_url, '/brought/')
        self.assertIs(saved.backup_config['run_in_background'], False)

    def test_what_is_changed_after_choosing_the_file_wins(self):
        saved = self.import_and_finish(
            {'default_theme': 'dark', 'backup_config': {'max_backups_to_keep': 9, 'retention_days': 99}},
            backup_max_backups_to_keep='4',
        )
        self.assertEqual(saved.default_theme, 'dark')
        self.assertEqual(saved.backup_config['max_backups_to_keep'], 4)
        self.assertEqual(saved.backup_config['retention_days'], 99)

    def test_a_language_only_the_file_has(self):
        saved = self.import_and_finish({
            'system_names': {'en': 'Imported System', 'fr': 'Système importé'},
            'languages': {'fr': {'name': 'Français', 'dir': 'ltr', 'flag': 'FR'}},
            'default_language': 'fr', 'allowed_fonts': ['cairo'], 'default_fonts': {'fr': 'cairo'},
            'allow_user_font_override': False, 'translations_override': {'fr': {'app_dlux': 'Système'}},
            'login_config': {'style': 'fullpage', 'show_logo': False, 'hero_message': {'fr': 'Bienvenue'}},
        })
        self.assertEqual(saved.system_names['fr'], 'Système importé')
        self.assertIn('fr', saved.languages)
        self.assertEqual(saved.default_language, 'fr')
        self.assertEqual(saved.default_fonts['fr'], 'cairo')
        self.assertFalse(saved.allow_user_font_override)
        self.assertEqual(saved.translations_override['fr'], {'app_dlux': 'Système'})
        self.assertEqual(saved.login_config['hero_message'].get('fr'), 'Bienvenue')
        self.assertFalse(saved.login_config['show_logo'])

    def test_menus_titlebar_and_public_page(self):
        saved = self.import_and_finish({
            'home_url': '/imported/', 'public_root': True, 'public_root_split_enabled': True, 'public_root_url': '/public/',
            'sidebar_config': {
                'enabled': False, 'density': 'dense', 'collapse_mode': 'hidden', 'show_notification_badges': False,
                'entries': [{'kind': 'item', 'id': 'home', 'url_name': 'options_view', 'label': 'Options'}],
            },
            'titlebar_config': {
                'show_title': False, 'title_align': 'center', 'logo_treatment': 'halo', 'logo_treatment_shape': 'square',
                'user_hub_style': 'titlebar_actions', 'actions_order': ['auth', 'settings', 'home', 'missing'],
            },
        })
        self.assertEqual(saved.homepage_config['default_url'], '/imported/')
        self.assertEqual(saved.homepage_config['public']['url'], '/public/')
        self.assertTrue(saved.homepage_config['public']['separate_url'])
        self.assertFalse(saved.sidebar_config['enabled'])
        self.assertFalse(saved.sidebar_config['show_notification_badges'])
        self.assertEqual((saved.sidebar_config['density'], saved.sidebar_config['collapse_mode']), ('dense', 'hidden'))
        self.assertEqual([entry['url_name'] for entry in saved.sidebar_config['entries']], ['options_view'])
        self.assertFalse(saved.titlebar_config['show_title'])
        self.assertEqual(saved.titlebar_config['logo_treatment'], 'halo')
        order = saved.titlebar_config['actions_order']
        self.assertEqual([key for key in order if key in ('auth', 'settings', 'home')], ['auth', 'settings', 'home'])
        self.assertNotIn('missing', order)


class ProjectSettingsTests(SetupImportCase):
    def setUp(self):
        super().setUp()
        options.clear_registry()
        self.addCleanup(options.clear_registry)
        options.register_app_settings(namespace='proj.settings', title='Project Options', fields=[
            {'name': 'enabled', 'type': 'boolean', 'label': 'Enabled', 'default': True},
            {'name': 'limit', 'type': 'integer', 'label': 'Limit', 'default': 5, 'min_value': 1, 'max_value': 20},
        ])

    def test_a_projects_own_settings_come_from_the_file(self):
        file = {'extra_config': {'app': {'proj.settings': {'enabled': False, 'limit': 12, 'hidden': 'kept'}, 'other': {'x': 1}}}}
        self.assertTrue(self.choose(file).json()['ok'])
        self.assertEqual(self.fields()['app__proj_settings-limit'], ['12'])
        saved = self.finish(**{'app__proj_settings-limit': '13'})
        self.assertEqual(saved.extra_config['app'], {
            'proj.settings': {'enabled': False, 'limit': 13, 'hidden': 'kept'}, 'other': {'x': 1},
        })


class MailTests(SetupImportCase):
    FILE = {
        'public_registration_enabled': True, 'email_2fa': True,
        'email_config': {
            'enabled': True, 'transport': 'direct', 'secret_storage': 'encrypted_db', 'host': 'smtp.example.com', 'port': 587,
            'username': 'mailer@example.com', 'default_from_email': 'office@example.com', 'password_configured': True,
        },
    }

    def test_what_the_file_turned_on_can_be_turned_off_where_mail_does_not_work(self):
        self.assertTrue(self.choose(self.FILE).json()['ok'])
        fields = self.fields()
        self.assertIn('public_registration_enabled', fields, 'not locked in the on position')
        refused = self.client.post(self.url, fields)
        self.assertEqual(refused.status_code, 200)
        self.assertEqual(set(refused.context['form'].errors), {'public_registration_enabled', 'email_2fa'})
        self.assertContains(refused, "<div class='invalid-feedback text-danger d-block'>This needs working email.", count=2)
        saved = self.finish(public_registration_enabled='', email_2fa='')
        self.assertFalse(saved.registration_config['public_registration_enabled'])
        self.assertFalse(saved.auth_config['email_2fa'])
        self.assertEqual(saved.email_config['host'], 'smtp.example.com')

    def test_without_a_file_they_stay_locked(self):
        self.assertNotIn('public_registration_enabled', self.fields())
        form = self.client.get(self.url).context['form']
        self.assertTrue(form.fields['public_registration_enabled'].disabled)

    def test_what_the_project_turned_on_can_be_turned_off(self):
        with no_mail(), override_settings(DLUX_CONFIG={'public_registration_enabled': True, 'email_2fa': True}):
            self.start()
            fields = self.fields()
            self.assertIn('public_registration_enabled', fields)
            self.assertEqual(self.client.post(self.url, fields).status_code, 200)
            saved = self.finish(public_registration_enabled='', email_2fa='')
        self.assertFalse(saved.registration_config['public_registration_enabled'])
        self.assertFalse(saved.auth_config['email_2fa'])

    def test_a_password_in_the_file_is_neither_kept_nor_used(self):
        file = deepcopy(self.FILE)
        file['email_config']['encrypted_password'] = 'someone-elses-token'
        self.assertTrue(self.choose(file).json()['ok'])
        self.assertNotIn('someone-elses-token', json.dumps(self.client.session[SETUP_IMPORT_KEY]))
        self.assertNotIn('someone-elses-token', self.page())


    def test_mail_notifications_of_the_file_wait_for_mail(self):
        with no_mail():
            saved = self.import_and_finish({'notification_config': {'email': {'enabled': True, 'default': True}}})
            self.assertEqual(saved.notification_config['email'], {'enabled': True, 'default': True})
            # Mail that does not work takes them away with its own step; they send nothing before.
            for step, kept in ((SETUP_STEP_IDENTITY, True), (SETUP_STEP_NOTIFICATIONS, True), (SETUP_STEP_EMAIL, False)):
                saved = self.save_step(step)
                self.assertEqual(saved.notification_config['email'], {'enabled': kept, 'default': kept}, step)
            self.start()
            self.assertEqual(self.finish().notification_config['email'], {'enabled': False, 'default': False})


class WhatThisServerCannotRunTests(SetupImportCase):
    """A switch the server locks keeps the file's value, and setup can still be finished."""

    SIGNIN = {'signin': {
        'google': {'enabled': True, 'client_id': '123-abc.apps.googleusercontent.com'},
        'apple': {'enabled': True, 'client_id': 'com.example.web', 'team_id': 'ABCDE12345', 'key_id': 'ABCDE12345'},
    }}

    def test_sign_in_with_a_provider(self):
        for offered in (False, True):
            with self.subTest(offered=offered), patch('dlux.auth.social.relay_offers', return_value=offered):
                self.start()
                self.assertTrue(self.choose({'extra_config': self.SIGNIN}).json()['ok'])
                page = self.page()
                for field in ('signin_google_client_secret', 'signin_apple_private_key'):
                    self.assertEqual(f'data-settings-import-secret="{field}"' in page, offered)
                if offered:
                    refused = self.client.post(self.url, self.fields())
                    self.assertEqual(
                        set(refused.context['form'].errors), {'signin_google_client_secret', 'signin_apple_private_key'},
                    )
                    self.assertFalse(self.finish(signin_google_enabled='', signin_apple_enabled='').extra_config['signin']['google']['enabled'])
                else:
                    signin = self.finish().extra_config['signin']
                    self.assertTrue(signin['google']['enabled'] and signin['apple']['enabled'])

    def test_weather(self):
        place = {'name': 'Tripoli', 'lat': 32.8872, 'lon': 13.1913}
        file = {'extra_config': {'weather': {'enabled': True, 'units': 'imperial', 'locations': [place]}}}
        for offered in (False, True):
            with self.subTest(offered=offered), patch('dlux.forms.weather.weather_offered', return_value=offered):
                self.start()
                self.assertTrue(self.choose(file).json()['ok'])
                self.assertEqual('data-settings-import-secret="weather_api_key"' in self.page(), offered)
                if offered:
                    refused = self.client.post(self.url, self.fields())
                    self.assertEqual(set(refused.context['form'].errors), {'weather_api_key'})
                    self.assertFalse(self.finish(weather_enabled='').extra_config['weather']['enabled'])
                else:
                    stored = self.finish().extra_config['weather']
                    self.assertEqual((stored['enabled'], stored['units']), (True, 'imperial'))
                    self.assertEqual([row['name'] for row in stored['locations']], ['Tripoli'])
                    # And later, whenever the relay happens to be away.
                    self.assertEqual(self.save_step(SETUP_STEP_EXTRAS).extra_config['weather'], stored)

    def test_ocr(self):
        file = {'extra_config': {'ocr': {'enabled': True, 'automatic_models': ['archive.gone'], 'threads': 3}}}
        with patch('dlux.forms.ocr.available', return_value=False):
            self.assertTrue(self.choose(file).json()['ok'])
            saved = self.finish(dlux_locked_fields='ocr_automatic_models').extra_config['ocr']
            self.assertTrue(saved['enabled'])
            self.assertEqual(saved['threads'], 3)
        self.start()
        with patch('dlux.forms.ocr.available', return_value=True), patch('dlux.ocr.control.request_operation', create=True):
            self.assertTrue(self.choose(file).json()['ok'])
            refused = self.client.post(self.url, self.fields())
            self.assertEqual(set(refused.context['form'].errors), {'ocr_current_password'})
            self.assertFalse(self.finish(ocr_enabled='').extra_config['ocr']['enabled'])

    def test_ocr_that_runs_already(self):
        """``dlux_settings unconfigure`` opens the setup again on a server whose ocr service runs."""
        row = self.settings_row()
        row.extra_config = {'ocr': {'enabled': True}}
        row.save()
        with patch('dlux.forms.ocr.available', return_value=True), patch('dlux.ocr.control.request_service') as asked:
            for file in (None, {'extra_config': {'ocr': {'enabled': False}}}):
                with self.subTest(file=file):
                    if file:
                        self.assertTrue(self.choose(file).json()['ok'])
                    refused = self.client.post(self.url, {**self.fields(), 'ocr_enabled': ''})
                    self.assertEqual(set(refused.context['form'].errors), {'ocr_current_password'})
            asked.assert_not_called()
            self.client.post(self.url, {'settings_import_discard': '1'})
            self.assertTrue(self.finish().extra_config['ocr']['enabled'], 'nothing changed, so nothing is asked')


class ProjectDefaultsTests(SetupImportCase):
    """What the project's DLUX_CONFIG says gives way to the file."""

    @override_settings(DLUX_CONFIG={'public_registration_enabled': True})
    def test_sign_up_the_file_has_off_is_off(self):
        self.assertIs(self.import_and_finish({'public_registration_enabled': False}).registration_config['public_registration_enabled'], False)
        self.start()
        self.choose({'default_theme': 'dark'})
        self.assertTrue(self.client.get(self.url).context['form'].initial['public_registration_enabled'])

    @override_settings(DLUX_CONFIG={'allowed_themes': ['light', 'dark']})
    def test_the_public_pages_theme_may_be_one_only_the_file_allows(self):
        saved = self.import_and_finish({
            'allowed_themes': ['light', 'gold'], 'default_theme': 'light',
            'homepage_config': {'default_url': '/', 'public': {'enabled': True, 'theme': 'gold'}},
        })
        self.assertEqual(saved.homepage_config['public']['theme'], 'gold')

    def test_an_empty_navigation_bar_stays_empty(self):
        saved = self.import_and_finish({
            'navbar_config': {'enabled': True, 'hierarchy': {'nodes': []}},
            'sidebar_config': {'enabled': True, 'entries': [{'kind': 'item', 'id': 'options_view', 'url_name': 'options_view'}]},
        })
        self.assertTrue(saved.sidebar_config['entries'])
        self.assertEqual(saved.navbar_config['hierarchy']['nodes'], [])

    def test_the_pdf_tools(self):
        from dlux import pdf

        with patch.object(pdf, 'pdf_tools_registered', return_value=True):
            for name, value in {'editing_enabled': False, 'history_enabled': False, 'max_pages': 40, 'max_source_mb': 12}.items():
                self.start()
                wanted = {**pdf.DEFAULTS, name: value}
                saved = self.import_and_finish({'extra_config': {'app': {pdf.NAMESPACE: wanted}}})
                self.assertEqual({key: saved.extra_config['app'][pdf.NAMESPACE][key] for key in wanted}, wanted)


class OlderFilesTests(SetupImportCase):
    def test_a_login_banner_and_the_way_accounts_are_activated(self):
        saved = self.import_and_finish({
            'login_config': {'style': 'fullpage', 'banner_color': '#123456'},
            'registration_activation_mode': 'verified_pending_approval',
        })
        self.assertEqual(saved.login_config['banner_color'], '#123456')
        self.assertEqual(saved.registration_config['registration_activation_mode'], 'verified_pending_approval')

    def test_a_titlebar_that_hides_on_the_public_page(self):
        saved = self.import_and_finish({
            'titlebar_config': {'hide_on_public_unauthenticated_index': True}, 'public_root': True,
        })
        self.assertFalse(saved.homepage_config['public']['show_titlebar'])


class HeldFileTests(SetupImportCase):
    """Whatever a file holds, setup stays usable."""

    TEXT = "A{{ request.user.password }}{% x %}{# x #}'\\"

    def test_text_that_looks_like_a_template_is_text(self):
        text = self.TEXT
        saved = self.import_and_finish({
            'system_names': {'en': text}, 'footer_text': text, 'footer_link_text': text,
            'languages': {'en': {'name': text, 'dir': 'ltr', 'flag': text}},
            'translations_override': {'en': {'save': text}},
            'login_config': {'hero_message': {'en': text}},
            'ribbon_config': {text: {'tabs': text}},
            'sidebar_config': {'enabled': True, 'nodes': [{'kind': 'group', 'id': 'one', 'label': text, 'labels': {'en': text}}]},
        })
        self.assertEqual(saved.system_names['en'], text)
        self.assertEqual(saved.languages['en']['name'], text)
        self.assertEqual(saved.translations_override['en']['save'], text)

    def test_a_character_no_page_can_show_is_refused(self):
        for raw in (b'{"system_names": {"en": "Office \\ud83d"}}', b'{"system_names": {"en": "Office \\u0000"}}',
                    b'{"translations_override": {"en": {"\\udc00": "x"}}}'):
            response = self.choose(raw)
            self.assertEqual(response.status_code, 400, raw)
            self.assertIn('cannot be shown', response.json()['message'])
        self.assertTrue(self.choose({'system_names': {'en': 'Office \U0001f600'}}).json()['ok'])

    def test_a_value_of_the_wrong_kind_never_locks_the_wizard(self):
        for value in ([], {}, 7, 'nowhere'):
            self.start()
            self.choose({'theme_picker_location': value, 'default_theme': 'dark'})
            self.assertEqual(self.finish().default_theme, 'dark', value)

    def test_a_file_the_wizard_cannot_draw_is_refused(self):
        with patch('dlux.views.options.render_crispy_form', side_effect=RuntimeError('drawn')), self.assertLogs('dlux.views.options', 'WARNING'):
            response = self.choose({'default_theme': 'dark'})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(SETUP_IMPORT_KEY, self.client.session)

    def test_a_held_file_that_cannot_be_drawn_any_more_is_dropped(self):
        self.choose({'default_theme': 'dark'})
        for method in ('get', 'post'):
            cache.clear()
            session = self.client.session
            held = session[SETUP_IMPORT_KEY]
            with patch('dlux.views.options.apply_system_settings_import', side_effect=RuntimeError('drawn')), \
                    self.assertLogs('dlux.views.options', 'ERROR'):
                response = getattr(self.client, method)(self.url, {'settings_import_id': held['id']}, follow=True)
            self.assertRedirects(response, self.url)
            self.assertRegex(response.content.decode(), r'(?s)dlux-flash-container.*could not be used and was removed')
            self.assertNotIn(SETUP_IMPORT_KEY, self.client.session)
            self.assertNotIn('data-settings-import-loaded', self.page())
            session = self.client.session
            session[SETUP_IMPORT_KEY] = held
            session.save()

    def test_without_a_file_an_error_is_not_hidden(self):
        with patch('dlux.views.options._draw_setup_wizard', side_effect=RuntimeError('drawn')), self.assertRaises(RuntimeError):
            self.client.get(self.url)

    def test_too_many_languages(self):
        names = {f'l{chr(97 + index // 26)}{chr(97 + index % 26)}': {'name': 'x', 'dir': 'ltr'} for index in range(40)}
        response = self.choose({'languages': names})
        self.assertEqual(response.status_code, 400)
        self.assertIn('30', response.json()['message'])


class MessagesTests(SetupImportCase):
    def test_a_config_json_that_cannot_be_read_is_named_on_either_setup_page(self):
        for chosen in (True, False):
            cache.clear()
            session = self.client.session
            if not chosen:
                session.pop('dlux_initial_setup_language')
                session.save()
            with patch('dlux.views.options.bootstrap_system_settings_config_json', side_effect=ValueError('broken')), \
                    self.assertLogs('dlux.views.options', 'WARNING'):
                page = self.client.get(self.url).content.decode()
            self.assertRegex(page, r'(?s)dlux-flash-container.*config\.json could not be loaded', chosen)


class ConfigJsonTests(SetupImportCase):
    """The first-launch ``config.json``, the start command and ``dlux_settings import`` read a file as an upload is read."""

    WRONG = (
        '{"titlebar": {"height": ["dense"]}}', '{"tables_config": {"default_table_density": ["dense"]}}', '{"allowed_themes": [{"name": "light"}]}',
        '{"client_ip_config": {"trusted_proxy_hops": 1e999}}', '[' * 100000, '{"titlebar": ', '[1]', 'null',
        '{"system_names": {"en": "Office \\u0000"}}', '{"system_names": {"en": "Office \\ud83d"}}', '{"logo": "%s"}' % ('x' * 101),
    )

    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'config.json'

    def test_a_wrong_file_leaves_the_setup_to_the_wizard(self):
        for text in self.WRONG:
            with self.subTest(text[:60]):
                self.start()
                self.file.write_text(text, encoding='utf-8')
                with override_settings(BASE_DIR=self.file.parent):
                    with self.assertLogs('dlux.views.options', 'WARNING'):
                        self.assertEqual(self.client.get(self.url).status_code, 200)
                    migrator = Migrator(stdout=StringIO())
                    self.assertEqual(migrator.bootstrap_system_settings(), 'invalid')
                with self.assertRaises(CommandError):
                    call_command('dlux_settings', 'import', '--input', str(self.file), stdout=StringIO())
                self.assertFalse(self.settings_row().is_configured)

    def test_an_operator_reads_where_the_json_is_broken(self):
        self.start()
        for text, place in (('{\n  "default_theme": "dark"\n  "default_language": "ar"\n}', 'line 3 column 3'),
                            ('{"client_ip_config": {"trusted_proxy_hops": NaN}}', 'NaN is not JSON')):
            with self.subTest(text):
                self.file.write_text(text, encoding='utf-8')
                with self.assertRaisesRegex(CommandError, f'not valid JSON.*{place}'):
                    call_command('dlux_settings', 'import', '--input', str(self.file), stdout=StringIO())
                with self.assertRaisesRegex(ValueError, f'not valid JSON.*{place}'):
                    load_system_settings_config_json(self.file)
        self.file.write_text('[1]', encoding='utf-8')
        with self.assertRaisesRegex(CommandError, r'not a settings export\.$'):
            call_command('dlux_settings', 'import', '--input', str(self.file), stdout=StringIO())

    def test_a_right_file_is_brought_in(self):
        settings = {'titlebar': {'height': 'dense'}, 'system_names': {'en': 'Lamps \U0001f600', 'ar': 'مصابيح'}, 'default_theme': 'dark'}
        words = {'translations_override': {'en': {f'shop_{index}': 'x' * 1000 for index in range(2200)}}}
        for given in (settings, {'format': FORMAT, 'settings': settings}, {**settings, **words}):
            for way in ('page', 'command'):
                with self.subTest(way, size=len(given)):
                    self.start()
                    self.file.write_text('\ufeff' + json.dumps(given, ensure_ascii=False), encoding='utf-8')
                    if way == 'page':
                        with override_settings(BASE_DIR=self.file.parent):
                            self.assertEqual(self.client.get(self.url).status_code, 302)
                    else:
                        call_command('dlux_settings', 'import', '--input', str(self.file), stdout=StringIO())
                    row = self.settings_row()
                    self.assertTrue(row.is_configured)
                    self.assertEqual((row.system_names, row.default_theme), (settings['system_names'], 'dark'))
                    self.assertEqual(row.titlebar_config['height'], 'dense')


class TwoTabsTests(SetupImportCase):
    def test_a_page_drawn_before_the_file_was_chosen_saves_what_it_showed(self):
        before = self.fields()
        self.choose({'default_theme': 'dark', 'backup_config': {'max_backups_to_keep': 9}})
        self.assertEqual(self.client.post(self.url, before).status_code, 302)
        saved = self.settings_row()
        self.assertTrue(saved.is_configured)
        self.assertNotEqual(saved.default_theme, 'dark')
        self.assertNotEqual(saved.backup_config['max_backups_to_keep'], 9)
        self.assertNotIn(SETUP_IMPORT_KEY, self.client.session)

    def test_a_page_of_another_file_is_asked_to_look_again(self):
        self.choose({'default_theme': 'dark'})
        first = self.fields()
        self.choose({'default_theme': 'gold'}, 'second.json')
        response = self.client.post(self.url, first, follow=True)
        self.assertRedirects(response, self.url)
        self.assertRegex(response.content.decode(), r'(?s)dlux-flash-container.*replaced or removed in another tab')
        self.assertFalse(self.settings_row().is_configured)
        self.client.post(self.url, {'settings_import_discard': '1'})
        self.assertRedirects(self.client.post(self.url, first), self.url)
        self.assertFalse(self.settings_row().is_configured)

    def test_setup_finished_by_config_json_forgets_the_file(self):
        self.choose({'default_theme': 'dark'})
        for status in ('applied', 'configured'):
            from dlux.views import options as views

            value = getattr(views, f'SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_{status.upper()}')
            session = self.client.session
            session[SETUP_IMPORT_KEY] = {'id': 'x', 'filename': 'a', 'settings': {}}
            session.save()
            with patch.object(views, 'bootstrap_system_settings_config_json', return_value=(value, None, None)):
                self.assertEqual(self.client.get(self.url).status_code, 302)
            self.assertNotIn(SETUP_IMPORT_KEY, self.client.session)


class BackgroundRequestTests(SetupImportCase):
    def test_a_background_request_is_not_answered_with_the_wizard(self):
        for headers in ({'Accept': 'application/json'}, {'X-Requested-With': 'XMLHttpRequest'}):
            response = self.client.get(reverse('weather_current'), headers=headers)
            self.assertEqual((response.status_code, response.json()['error']), (409, 'setup_required'))
            self.assertEqual(response.json()['message'], 'This works after setup is finished.')
        self.assertRedirects(self.client.get(reverse('options_view'), headers={'Accept': 'text/html,*/*'}), self.url)


class ChoosingAFileTests(SetupImportCase):
    def test_a_refused_file_says_why_and_leaves_the_earlier_one(self):
        self.assertTrue(self.choose({'default_theme': 'dark'}, 'good.json').json()['ok'])
        refused = {**test_round2_ui.SettingsImportFileTests.MALFORMED, 'nothing known': b'{"colour": 1}', 'empty': b'',
                   'too large': b' ' * (2 * 1024 * 1024 + 1)}
        for name, raw in refused.items():
            with self.subTest(name=name):
                response = self.choose(raw)
                self.assertEqual(response.status_code, 400)
                self.assertFalse(response.json()['ok'])
                self.assertTrue(response.json()['message'])
                self.assertEqual(self.client.session[SETUP_IMPORT_KEY]['filename'], 'good.json')

    def test_a_second_file_replaces_the_first(self):
        self.choose({'backup_config': {'max_backups_to_keep': 9}})
        self.choose({'default_theme': 'dark'}, 'second.json')
        self.assertIn('second.json', self.page())
        saved = self.finish()
        self.assertEqual(saved.default_theme, 'dark')
        self.assertNotEqual(saved.backup_config['max_backups_to_keep'], 9)

    def test_removing_the_file_brings_the_defaults_back(self):
        self.choose({'default_theme': 'dark'})
        self.assertIn('data-settings-import-loaded', self.page())
        response = self.client.post(self.url, {'settings_import_discard': '1'}, headers={'X-Requested-With': 'XMLHttpRequest'})
        self.assertTrue(response.json()['ok'])
        self.assertNotIn('data-settings-import-loaded', self.page())
        self.assertNotEqual(self.finish().default_theme, 'dark')

    def test_the_file_name_is_shown_as_text(self):
        self.choose({'default_theme': 'dark'}, '{{ form.instance.pk }}<b>.json')
        self.assertIn('{{ form.instance.pk }}&lt;b&gt;.json', self.page())

    def test_the_card_is_there_only_with_a_file(self):
        self.assertNotIn('data-settings-import-loaded', self.page())
        self.assertNotIn('data-settings-import-finish', self.page())

    def test_a_form_sent_without_scripts_does_the_same(self):
        upload = SimpleUploadedFile('plain.json', b'{"default_theme": "dark"}')
        response = self.client.post(self.url, {**self.fields(), 'settings_import_file': upload})
        self.assertRedirects(response, self.url)
        self.assertFalse(self.settings_row().is_configured)
        self.assertIn('plain.json', self.page())

    def test_only_a_superuser_and_only_before_setup(self):
        staff = get_user_model().objects.create_user('staff', 's@example.com', 'pw12345!', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.choose({'default_theme': 'dark'}).status_code, 403)
        self.client.force_login(self.admin)
        SystemSettings.objects.update(is_configured=True)
        cache.clear()
        response = self.choose({'default_theme': 'dark'})
        self.assertRedirects(response, reverse('options_view'), fetch_redirect_response=False)
        self.assertNotIn(SETUP_IMPORT_KEY, self.client.session)

    def test_a_refused_wizard_keeps_the_file_and_what_was_typed(self):
        self.choose({'backup_config': {'max_backups_to_keep': 9, 'retention_days': 99}})
        response = self.client.post(self.url, {
            **self.fields(), 'allowed_themes': ['light'], 'default_theme': 'dark', 'backup_retention_days': '77',
        })
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn('data-settings-import-loaded', body)
        parser = _WizardFields()
        parser.feed(body)
        self.assertEqual(parser.data['backup_retention_days'], ['77'])
        self.assertFalse(self.settings_row().is_configured)

    def test_the_shared_settings_row_is_not_touched_by_drawing_the_wizard(self):
        self.choose({'default_theme': 'dark', 'backup_config': {'max_backups_to_keep': 9}})
        before = SystemSettings.objects.values().get(pk=1)
        with patch.object(SystemSettings, 'save', side_effect=AssertionError('saved')):
            self.page()
        self.assertEqual(SystemSettings.objects.values().get(pk=1), before)
        self.assertNotEqual(SystemSettings.load().default_theme, 'dark')
