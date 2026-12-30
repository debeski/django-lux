"""The email connection, "Forgot password?" and the sign-in secrets ask for the current password, wherever they change."""

import base64
import json
from unittest.mock import patch

from dlux.tests.harness import password_typed, setup_test_environment

setup_test_environment()

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from dlux.models import ActivityLog, SystemSettings, SystemSettingsSnapshot
from dlux.system.constants import SETUP_STEP_EMAIL, SETUP_STEP_IDENTITY, SETUP_STEP_LAYOUT, SETUP_STEP_SECURITY
from dlux.system.normalizers import normalize_email_config
from dlux.system.signin import normalize_signin_config
from dlux.tests import test_social_signin as signin_tests
from dlux.tests.test_email_step import _mark_verified, _store_email_config
from dlux.tests.test_system_settings_previews import _form_data
from dlux.tests.test_typed_password import AJAX, PASSWORD, REQUIRED, WAIT, WRONG, Base

PIXEL = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='
STAYS, GOES = 'smtp.example.com', 'mail.other.example'
MAIL = {
    'email_config_enabled': 'on', 'email_config_transport': 'direct', 'email_config_secret_storage': 'encrypted_db',
    'email_config_provider_preset': 'custom', 'email_config_host': STAYS, 'email_config_port': '587',
    'email_config_use_tls': 'on', 'email_config_username': '', 'email_config_password': '',
    'email_config_default_from_email': 'noreply@example.com', 'email_config_failure_recipients': '',
}


class SettingsBase(Base):
    def setUp(self):
        super().setUp()
        signin_tests.SettingsTests.publish_relay(self, signin_tests.SIGNIN_OPERATIONS)
        self.start()

    def start(self):
        signin_tests.configure()
        settings = SystemSettings.load()
        settings.auth_config = {**(settings.auth_config or {}), 'forgot_password_enabled': False}
        settings.save()
        _store_email_config(secret_storage='encrypted_db')
        _mark_verified()

    def save(self, step, data=None, pk=1, **typed):
        address = reverse('modal_manager', args=['dlux', 'SystemSettings', pk]) + ('' if step is None else f'?step={step}')
        return self.client.post(address, {**(data or {}), **typed}, **AJAX)

    def bring(self, values, *ticks, **typed):
        payload = json.dumps({'format': 'django-lux.system-settings', 'settings': values}).encode()
        self.client.post(reverse('system_settings_import_preview'), {
            'config_file': SimpleUploadedFile('config.json', payload, content_type='application/json')})
        return self.client.post(reverse('system_settings_import_apply'), {'apply': list(ticks), **typed}, **AJAX)

    def set_up(self):
        """Finish the first-launch setup with another mail server."""
        session = self.client.session
        session['dlux_initial_setup_language'] = 'en'
        session.save()
        return self.client.post(reverse('system_setup'), _form_data(**{**MAIL, 'email_config_host': GOES}))

    def host(self):
        return SystemSettings.objects.get().email_config['host']

    def forgot(self):
        return SystemSettings.objects.get().auth_config['forgot_password_enabled']

    def secret(self, provider='google'):
        signin = normalize_signin_config(SystemSettings.objects.get().extra_config['signin'])
        return signin[provider]['encrypted_client_secret' if provider == 'google' else 'encrypted_private_key']

    def security(self, **change):
        """The Access & Security step as the page would post it with nothing changed."""
        return {'default_language': 'en', **change}

    def guarded(self):
        """name: (send, what it changes)."""
        return {
            'the mail step': (lambda **typed: self.save(SETUP_STEP_EMAIL, {**MAIL, 'email_config_host': GOES}, **typed), self.host),
            'apply email settings': (lambda **typed: self.client.post(
                reverse('email_config_apply'), {**MAIL, 'email_config_host': GOES, **typed}, **AJAX), self.host),
            'forgot password': (lambda **typed: self.save(
                SETUP_STEP_SECURITY, self.security(forgot_password_enabled='on'), **typed), self.forgot),
            'the Google secret': (lambda **typed: self.save(
                SETUP_STEP_SECURITY, self.security(signin_google_client_secret='GOCSPX-new'), **typed), self.secret),
            'the Apple key': (lambda **typed: self.save(
                SETUP_STEP_SECURITY, self.security(signin_apple_private_key=signin_tests.APPLE_PEM), **typed), lambda: self.secret('apple')),
            'removing a secret': (lambda **typed: self.client.post(
                reverse('signin_secret_remove', args=['google']), typed, **AJAX), self.secret),
            'an import': (lambda **typed: self.bring(
                {'email_config': {'host': GOES}}, 'email_config:host', **typed), self.host),
            'an import of the switch': (lambda **typed: self.bring(
                {'forgot_password_enabled': True}, 'forgot_password_enabled', **typed), self.forgot),
        }


class GuardedSettingsTests(SettingsBase):
    def test_nothing_changes_without_the_password(self):
        for name, (send, value) in self.guarded().items():
            with self.subTest(name):
                before = value()
                answer = send().json()
                self.assertEqual(value(), before)
                self.assertFalse(answer.get('success') or answer.get('ok'))
                self.assertEqual(answer['message'], REQUIRED)
                self.assertIn('email settings', answer['confirm_password']['description'])
                self.assertNotIn('html', answer)
        self.assertFalse(SystemSettingsSnapshot.objects.exists())
        self.assertFalse(ActivityLog.objects.filter(action='PERMISSION_DENIED').exists())

    def test_a_wrong_one_is_refused_and_counted_with_every_other_question(self):
        for name, (send, value) in list(self.guarded().items())[:5]:
            with self.subTest(name):
                before = value()
                self.assertEqual(send(current_password='nope').json()['message'], WRONG)
                self.assertEqual(value(), before)
        send, value = self.guarded()['apply email settings']
        self.assertIn(WAIT, send(current_password=PASSWORD).json()['message'])
        self.assertEqual(value(), STAYS)
        self.assertEqual(ActivityLog.objects.filter(action='PERMISSION_DENIED').count(), 5)

    def test_the_right_one_saves(self):
        for name in self.guarded():
            with self.subTest(name):
                self.start()
                self.mark(at=0)
                send, value = self.guarded()[name]
                before = value()
                self.assertEqual(send(current_password=PASSWORD).status_code, 200)
                self.assertNotEqual(value(), before)

    def test_typed_lately_is_enough(self):
        for name in self.guarded():
            with self.subTest(name):
                self.start()
                self.mark(at=0)
                password_typed(self.client)
                send, value = self.guarded()[name]
                before = value()
                self.assertEqual(send().status_code, 200)
                self.assertNotEqual(value(), before)

    def test_undoing_an_import_asks_too(self):
        password_typed(self.client)
        self.assertEqual(self.bring({'email_config': {'host': GOES}}, 'email_config:host').status_code, 200)
        self.mark(at=0)
        undo = reverse('system_settings_import_revert')
        self.assertEqual(self.client.post(undo).json()['message'], REQUIRED)
        self.assertEqual(self.host(), GOES)
        self.assertIsNone(SystemSettingsSnapshot.objects.get().reverted_at)
        self.assertEqual(self.client.post(undo, {'current_password': PASSWORD}).status_code, 200)
        self.assertEqual(self.host(), STAYS)

    def test_each_part_of_the_mail_connection_counts(self):
        for name, value in (
            ('transport', 'relay'), ('secret_storage', 'env'), ('port', '2525'), ('username', 'x@example.com'),
            ('password', 'new'), ('default_from_email', 'x@example.com'), ('use_tls', ''),
        ):
            with self.subTest(name):
                data = {**MAIL, f'email_config_{name}': value}
                if not value:
                    del data[f'email_config_{name}']
                self.assertEqual(self.save(SETUP_STEP_EMAIL, data).json()['message'], REQUIRED)
        _store_email_config(secret_storage='encrypted_db', use_tls=False)
        ssl = {**MAIL, 'email_config_use_ssl': 'on'}
        del ssl['email_config_use_tls']
        self.assertEqual(self.save(SETUP_STEP_EMAIL, ssl).json()['message'], REQUIRED)

    def test_a_save_that_meets_another_one_asks_when_it_would_undo_it(self):
        """The timeout alone asks nothing, but the row it is written on has another host by then."""
        from dlux.forms.settings_steps import SettingsFormBase

        save = SettingsFormBase.save

        def late(form, commit=True):
            row = SystemSettings.objects.get()
            row.email_config = {**row.email_config, 'host': GOES}
            row.save()
            return save(form, commit)

        data = {**MAIL, 'email_config_timeout': '45'}
        with patch.object(SettingsFormBase, 'save', late):
            answer = self.save(SETUP_STEP_EMAIL, data)
            self.assertEqual((answer.status_code, answer.json()['message']), (200, REQUIRED))
            _store_email_config(secret_storage='encrypted_db')
            self.assertEqual(self.save(SETUP_STEP_EMAIL, data, current_password='nope').json()['message'], WRONG)
        self.assertEqual(self.host(), GOES)
        self.assertEqual(ActivityLog.objects.filter(action='PERMISSION_DENIED').count(), 1)

    def test_a_refused_import_leaves_nothing_behind(self):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage

        from dlux.models import ManagedAsset

        name = default_storage.save('dlux/branding/settings-password.png', ContentFile(base64.b64decode(PIXEL)))
        self.addCleanup(default_storage.delete, name)
        values = {'email_config': {'host': GOES}, 'logo': name}
        self.assertEqual(self.bring(values, 'email_config:host', 'logo').json()['message'], REQUIRED)
        self.assertFalse(ManagedAsset.objects.exists())
        self.assertEqual(self.bring(values, 'email_config:host', 'logo', current_password=PASSWORD).status_code, 200)
        self.assertTrue(ManagedAsset.objects.exists())
        self.assertEqual(self.host(), GOES)

    def test_the_certificate_check_of_the_relay_counts(self):
        _store_email_config(secret_storage='encrypted_db', transport='relay')
        data = {**MAIL, 'email_config_transport': 'relay', 'email_config_tls_verify_shown': '1'}
        self.assertTrue(self.save(SETUP_STEP_EMAIL, {**data, 'email_config_tls_verify': 'on'}).json()['success'])
        self.assertEqual(self.save(SETUP_STEP_EMAIL, data).json()['message'], REQUIRED)


class FreeSettingsTests(SettingsBase):
    """Every other setting is saved without a question."""

    def saved(self, response):
        self.assertTrue(response.json().get('success') or response.json().get('ok'), response.content)

    def test_the_rest_of_the_mail_step(self):
        for change in ({}, {'email_config_timeout': '30'}, {'email_config_failure_recipients': 'ops@example.com'}):
            with self.subTest(change):
                self.saved(self.save(SETUP_STEP_EMAIL, {**MAIL, **change}))
        off = {'email_config_timeout': '30'}
        self.saved(self.save(SETUP_STEP_EMAIL, off))
        self.assertFalse(SystemSettings.objects.get().email_config['enabled'])

    def test_the_rest_of_access_and_security(self):
        self.saved(self.save(SETUP_STEP_SECURITY, self.security(
            login_lockout_enabled='on', signin_google_enabled='on', signin_google_client_id='new.apps.googleusercontent.com')))
        signin = SystemSettings.objects.get().extra_config['signin']
        self.assertEqual((signin['google']['client_id'], signin['apple']['enabled']), ('new.apps.googleusercontent.com', False))

    def test_other_steps_and_other_imports(self):
        self.saved(self.save(SETUP_STEP_LAYOUT, {'zebra_striping': 'on'}))
        self.saved(self.bring({'home_url': '/x/'}, 'home_url'))

    def test_the_stored_password_typed_again_is_no_change(self):
        from dlux.utils import encrypt_email_secret

        _store_email_config(secret_storage='encrypted_db', encrypted_password=encrypt_email_secret('same'))
        self.saved(self.save(SETUP_STEP_EMAIL, {**MAIL, 'email_config_password': 'same'}))
        for name, value in (('google_client_secret', 'GOCSPX-new'), ('apple_private_key', signin_tests.APPLE_PEM)):
            with self.subTest(name):
                posted = self.security(**{f'signin_{name}': value})
                self.saved(self.save(SETUP_STEP_SECURITY, posted, current_password=PASSWORD))
                self.mark(at=0)
                self.saved(self.save(SETUP_STEP_SECURITY, posted))

    def test_other_errors_come_first_and_cost_no_try(self):
        answer = self.save(SETUP_STEP_EMAIL, {**MAIL, 'email_config_host': GOES, 'email_config_timeout': 'x'}, current_password='nope').json()
        self.assertIn('html', answer)
        self.assertNotIn('confirm_password', answer)
        self.assertFalse(ActivityLog.objects.filter(action='PERMISSION_DENIED').exists())

    def test_the_first_launch_does_not_ask(self):
        settings = SystemSettings.objects.get()
        settings.is_configured = False
        settings.save()
        response = self.set_up()
        self.assertEqual(response.status_code, 302, response.content[:2000])
        self.assertEqual(self.host(), GOES)
        self.assertTrue(SystemSettings.objects.get().is_configured)

    def test_a_preview_does_not_ask(self):
        response = self.client.post(
            reverse('system_settings_preview_draft') + f'?step={SETUP_STEP_EMAIL}', {**MAIL, 'email_config_host': GOES})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.host(), STAYS)


class EveryPostTests(SettingsBase):
    """The answer is the same however the settings form is posted."""

    def test_the_mail_fields_sent_to_another_step(self):
        posted = {**MAIL, 'email_config_host': GOES, 'forgot_password_enabled': 'on', 'default_language': 'en'}
        self.assertTrue(self.save(SETUP_STEP_LAYOUT, posted).json()['success'])
        self.assertEqual((self.host(), self.forgot()), (STAYS, False))
        self.assertEqual(self.save(SETUP_STEP_SECURITY, posted).json()['message'], REQUIRED)
        self.assertEqual((self.host(), self.forgot()), (STAYS, False))
        self.assertTrue(self.save(SETUP_STEP_SECURITY, posted, current_password=PASSWORD).json()['success'])
        self.assertEqual((self.host(), self.forgot()), (STAYS, True))

    def test_the_whole_form_without_a_step(self):
        posted = _form_data(**{**MAIL, 'email_config_host': GOES, 'forgot_password_enabled': 'on'})
        for step in (None, 99):
            with self.subTest(step):
                self.start()
                self.mark(at=0)
                self.assertEqual(self.save(step, posted).json()['message'], REQUIRED)
                self.assertEqual((self.host(), self.forgot()), (STAYS, False))
                self.assertTrue(self.save(step, posted, current_password=PASSWORD).json()['success'])
                self.assertEqual((self.host(), self.forgot()), (GOES, True))

    def test_there_is_one_settings_row_whatever_the_address_says(self):
        answer = self.save(SETUP_STEP_EMAIL, {**MAIL, 'email_config_host': GOES}, pk='new')
        self.assertEqual(answer.json()['message'], REQUIRED)
        self.assertEqual(self.host(), STAYS)
        secrets = self.secret(), self.secret('apple')
        self.assertTrue(all(secrets))
        self.assertTrue(self.save(SETUP_STEP_LAYOUT, {'zebra_striping': 'on'}, pk='new').json()['success'])
        self.assertEqual((self.secret(), self.secret('apple')), secrets)

    def test_a_form_on_an_empty_row_drops_no_secret(self):
        from dlux.forms import SystemSettingsForm

        # The mail settings are the defaults, so the two secrets are the only difference.
        SystemSettings.objects.update(email_config={})
        secrets = self.secret(), self.secret('apple')
        self.assertTrue(all(secrets))
        request = self.client.post('/').wsgi_request
        for step, refusal in ((SETUP_STEP_LAYOUT, ''), (SETUP_STEP_SECURITY, 'current_password_required')):
            with self.subTest(step):
                form = SystemSettingsForm({'zebra_striping': 'on'}, instance=SystemSettings(), step=step, request=request)
                self.assertEqual((form.is_valid(), form.password_refusal), (not refusal, refusal))
                if not refusal:
                    form.save()
                self.assertEqual((self.secret(), self.secret('apple')), secrets)

    def test_a_setup_file_sent_to_the_settings_window_changes_nothing(self):
        """Only the first setup and the import page read one, and the import page asks."""
        payload = json.dumps({'format': 'django-lux.system-settings', 'settings': {
            'email_config': {'host': GOES, 'enabled': True}, 'forgot_password_enabled': True}}).encode()
        for step in (SETUP_STEP_IDENTITY, SETUP_STEP_EMAIL):
            with self.subTest(step):
                file = SimpleUploadedFile('c.json', payload, content_type='application/json')
                self.save(step, {'settings_import_file': file})
                self.assertEqual((self.host(), self.forgot()), (STAYS, False))
        file = SimpleUploadedFile('c.json', payload, content_type='application/json')
        self.assertTrue(self.save(None, _form_data(settings_import_file=file, **MAIL)).json()['success'])
        self.assertEqual((self.host(), self.forgot()), (STAYS, False))

    def test_the_setup_page_is_closed_once_the_system_is_set_up(self):
        response = self.set_up()
        self.assertRedirects(response, reverse('options_view'), fetch_redirect_response=False)
        self.assertEqual(self.host(), STAYS)

    def test_a_form_made_without_its_request_still_asks(self):
        from dlux.forms import SystemSettingsForm
        from dlux.middleware import _thread_locals

        request = self.client.get(reverse('options_view')).wsgi_request
        _thread_locals.request = request
        self.addCleanup(lambda: hasattr(_thread_locals, 'request') and delattr(_thread_locals, 'request'))
        form = SystemSettingsForm({**MAIL, 'email_config_host': GOES}, instance=SystemSettings.load(), step=SETUP_STEP_EMAIL)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.password_refusal, 'current_password_required')

    def test_others_than_superusers_are_refused_as_before(self):
        from django.contrib.auth import get_user_model

        staff = get_user_model().objects.create_user('staff', password=PASSWORD, is_staff=True)
        self.client = Client()
        self.client.force_login(staff)
        for name, (send, value) in self.guarded().items():
            with self.subTest(name):
                before = value()
                self.assertEqual(send(current_password=PASSWORD).status_code, 403)
                self.assertEqual(value(), before)
