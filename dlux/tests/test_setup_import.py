"""A settings file chosen in the first-run setup wizard.

The server holds the file, applies it to the settings that are not saved yet and draws
the wizard from them, so whatever the wizard can show, a file can fill. Everything
here goes through the page: choose a file, load the wizard again, send what it drew.
"""
import json
from copy import deepcopy
from html.parser import HTMLParser
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from dlux import options
from dlux.models import SystemSettings
from dlux.tests import test_round2_ui
from dlux.tests.test_settings_persistence import _leaves, _put
from dlux.system.registry import iter_setting_groups
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload
from dlux.views.options import SETUP_IMPORT_KEY

FORMAT = 'django-lux.system-settings'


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
        self.assertIn('email_config', refused.context['form'].errors)
        saved = self.finish(public_registration_enabled='', email_2fa='')
        self.assertFalse(saved.registration_config['public_registration_enabled'])
        self.assertFalse(saved.auth_config['email_2fa'])
        self.assertEqual(saved.email_config['host'], 'smtp.example.com')

    def test_without_a_file_they_stay_locked(self):
        self.assertNotIn('public_registration_enabled', self.fields())
        form = self.client.get(self.url).context['form']
        self.assertTrue(form.fields['public_registration_enabled'].disabled)

    def test_a_password_in_the_file_is_neither_kept_nor_used(self):
        file = deepcopy(self.FILE)
        file['email_config']['encrypted_password'] = 'someone-elses-token'
        self.assertTrue(self.choose(file).json()['ok'])
        self.assertNotIn('someone-elses-token', json.dumps(self.client.session[SETUP_IMPORT_KEY]))
        self.assertNotIn('someone-elses-token', self.page())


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
