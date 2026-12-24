"""The mail server's "verified" mark and what it vouches for: it moves with a re-locked
password, and ends when the provider in the environment changes."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import os
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models.signals import post_migrate
from django.test import TestCase, override_settings
from django.urls import reverse

from dlux import sealing
from dlux.models import SystemSettings, SystemSettingsSnapshot
from dlux.models.updater import DluxUpdateState
from dlux.system.constants import SETUP_STEP_LAYOUT
from dlux.system.normalizers import email_config_fingerprint, normalize_email_config
from dlux.tests.test_deployment_key import KEY, OTHER, earlier, environment
from dlux.tests.test_email_step import _IsolatedSettingsTestCase
from dlux.tests.test_mail_setup import RELAY_ENV
from dlux.utils import (
    decrypt_email_secret,
    email_features_unlocked,
    encrypt_email_secret,
    export_system_settings_payload,
    get_email_service_status,
)
from dlux.utils.import_export import apply_system_settings_import
from dlux.views.options import _get_email_service, _record_email_verification


def store(**values):
    row = SystemSettings.load()
    row.email_config = normalize_email_config({**(row.email_config or {}), 'enabled': True, **values})
    row.save(update_fields=['email_config'])


def result():
    config = SystemSettings.objects.get(pk=1).email_config
    return normalize_email_config(config)['verified'], config.get('verified_at')


class ReLockTests(TestCase):
    def setUp(self):
        patched = environment(DLUX_KEY=KEY)
        patched.start()
        self.addCleanup(patched.stop)
        self.password = encrypt_email_secret('mail-pw')
        store(transport='relay', secret_storage='encrypted_db', host='mail.example.com', encrypted_password=self.password)
        self.assertTrue(_record_email_verification(True))
        self.mark = result()

    def snapshot(self, **values):
        payload = export_system_settings_payload(SystemSettings.load())
        config = payload['settings']['email_config']
        config.update(values, verified=True, verified_at='2026-08-05T10:00:00+00:00')
        config['verified_fingerprint'] = email_config_fingerprint(
            normalize_email_config({**config, 'encrypted_password': self.password}))
        return SystemSettingsSnapshot.objects.create(payload=payload)

    def test_the_mark_follows_the_password_to_the_new_lock_and_back(self):
        for to_deployment_key in (True, False):
            with self.subTest(to_deployment_key=to_deployment_key):
                before = SystemSettings.objects.get(pk=1).email_config['encrypted_password']
                sealing.move_secrets(to_deployment_key=to_deployment_key)
                config = SystemSettings.objects.get(pk=1).email_config
                self.assertNotEqual(config['encrypted_password'], before)
                self.assertEqual(decrypt_email_secret(config['encrypted_password']), 'mail-pw')
                self.assertEqual(result(), self.mark)
        self.assertTrue(email_features_unlocked())

    def test_an_import_can_still_be_taken_back_with_its_mark(self):
        held, spent = self.snapshot(host='other.example.com'), self.snapshot()
        SystemSettingsSnapshot.objects.filter(pk=spent.pk).update(reverted_at='2026-08-06T10:00:00+00:00')
        sealing.move_secrets(to_deployment_key=True)
        held.refresh_from_db()
        apply_system_settings_import(
            SystemSettings.load(), held.payload, preserve_email_secret=True, replace_groups=True, keep_email_verification=True)
        self.assertEqual(SystemSettings.objects.get(pk=1).email_config['host'], 'other.example.com')
        self.assertEqual(result(), (True, '2026-08-05T10:00:00+00:00'))

    def test_a_re_lock_never_makes_a_mark(self):
        _record_email_verification(False)
        sealing.move_secrets(to_deployment_key=True)
        self.assertEqual(result(), (False, ''))
        row = SystemSettings.objects.get(pk=1)
        stale = {**row.email_config, 'verified': True, 'verified_at': 'x', 'verified_fingerprint': 'not-this-connection'}
        SystemSettings.objects.filter(pk=1).update(email_config=stale)
        sealing.move_secrets(to_deployment_key=False)
        self.assertFalse(result()[0])

    def test_a_restore_keeps_the_mark_only_when_this_server_made_the_backup(self):
        sealing.adopt_secrets()
        self.assertEqual(result(), self.mark)

        theirs = sealing._new_lock(sealing.EMAIL, OTHER).encrypt(b'mail-pw').decode()
        store(encrypted_password=theirs)
        _record_email_verification(True)
        self.assertEqual(sealing.adopt_secrets(old_keys=(OTHER,))['unreadable'], [])
        self.assertFalse(result()[0])

    def test_another_servers_data_needs_a_test_here_whatever_it_stores(self):
        for values in ({'encrypted_password': ''}, {'secret_storage': 'env', 'encrypted_password': ''}):
            with self.subTest(values=values):
                store(**values)
                _record_email_verification(True)
                held = SystemSettingsSnapshot.objects.create(payload={
                    'settings': {'email_config': dict(SystemSettings.objects.get(pk=1).email_config)}})
                sealing.adopt_secrets()
                self.assertTrue(result()[0])
                sealing.adopt_secrets(old_keys=(OTHER,), models={'auth.user'})
                self.assertTrue(result()[0], 'a restore without the settings leaves them alone')
                sealing.adopt_secrets(old_keys=(OTHER,))
                self.assertFalse(result()[0])
                held.refresh_from_db()
                self.assertFalse(held.payload['settings']['email_config']['verified'])

    def test_a_re_lock_with_this_servers_earlier_key_keeps_the_mark(self):
        store(encrypted_password=earlier(sealing.EMAIL, 'mail-pw', secret_key='the-old-secret-key'))
        _record_email_verification(True)
        mark = result()
        moved = sealing.move_secrets(to_deployment_key=True, old_keys=('the-old-secret-key',))
        self.assertIn('mail password', moved['moved'])
        self.assertEqual(result(), mark)

    def test_a_cleared_password_takes_the_mark_with_it(self):
        store(encrypted_password='opens-with-no-key')
        _record_email_verification(True)
        self.assertEqual(sealing.adopt_secrets(clear=True)['unreadable'], ['mail password'])
        self.assertFalse(result()[0])


@override_settings(DEFAULT_FROM_EMAIL='noreply@provider.example')
class EnvironmentTests(_IsolatedSettingsTestCase):
    def env(self, **values):
        return patch.dict('os.environ', {**RELAY_ENV, **values})

    def verified(self, **values):
        store(**{'transport': 'relay', 'secret_storage': 'env', **values})
        self.assertTrue(_record_email_verification(True))

    CHANGES = (
        {'SMTP_RELAY_HOST': 'smtp.other.example'}, {'SMTP_RELAY_PORT': '587'}, {'SMTP_RELAY_USE_SSL': 'False'},
        {'SMTP_RELAY_USER': 'someone@provider.example'}, {'SMTP_RELAY_TLS_VERIFY': 'False'},
    )

    def test_a_changed_provider_asks_for_a_new_test(self):
        with self.env():
            self.verified()
            self.assertTrue(email_features_unlocked())
        for change in self.CHANGES:
            with self.subTest(change=change), self.env(**change):
                self.assertFalse(email_features_unlocked())
                self.assertEqual(_get_email_service()['note_key'], 'service_email_unverified')
        with self.env(), override_settings(DEFAULT_FROM_EMAIL='other@provider.example'):
            self.assertFalse(email_features_unlocked())
        with self.env():
            self.assertTrue(email_features_unlocked())

    def test_what_means_the_same_connection_asks_for_nothing(self):
        with self.env():
            self.verified()
        for same in ({'SMTP_RELAY_USE_SSL': 'True'}, {'SMTP_RELAY_HOST': 'SMTP.provider.example '}, {'SMTP_RELAY_TLS_VERIFY': 'True'}):
            with self.subTest(same=same), self.env(**same):
                self.assertTrue(email_features_unlocked())

    def test_a_new_test_vouches_for_the_new_provider(self):
        with self.env():
            self.verified()
        with self.env(SMTP_RELAY_HOST='smtp.other.example'):
            _record_email_verification(True)
            self.assertTrue(email_features_unlocked())
        with self.env():
            self.assertFalse(email_features_unlocked())

    def test_direct_mail_from_the_environment(self):
        django = {'EMAIL_BACKEND': 'django.core.mail.backends.smtp.EmailBackend', 'EMAIL_HOST': 'mail.example.com', 'EMAIL_PORT': 587}
        with override_settings(**django):
            self.verified(transport='direct')
            self.assertTrue(email_features_unlocked())
        with override_settings(**{**django, 'EMAIL_HOST': 'other.example.com'}):
            self.assertFalse(email_features_unlocked())

    def test_direct_mail_through_the_internal_relay_is_the_relays_provider(self):
        django = {'EMAIL_BACKEND': 'django.core.mail.backends.smtp.EmailBackend', 'EMAIL_HOST': 'smtp-relay', 'EMAIL_PORT': 1025}
        with override_settings(**django):
            with self.env():
                self.verified(transport='direct')
                self.assertTrue(email_features_unlocked())
            with self.env(SMTP_RELAY_HOST='smtp.other.example'):
                self.assertFalse(email_features_unlocked())

    def test_entered_settings_do_not_depend_on_the_environment(self):
        with self.env():
            self.verified(secret_storage='encrypted_db', host='mail.example.com', encrypted_password='sealed',
                          default_from_email='sender@example.com')
        with self.env(SMTP_RELAY_HOST='smtp.other.example'):
            self.assertTrue(email_features_unlocked())

    def test_a_process_that_cannot_see_the_relays_settings_does_not_judge(self):
        with self.env():
            self.verified()
        with patch.dict('os.environ'):
            os.environ.pop('SMTP_RELAY_HOST', None)
            self.assertTrue(email_features_unlocked())

    def test_a_provider_without_a_login_needs_its_own_test(self):
        no_login = {'SMTP_RELAY_USER': '', 'SMTP_RELAY_PASSWORD_SET': ''}
        with self.env(**no_login):
            self.verified()
            self.assertFalse(get_email_service_status()['login_missing'])
        with self.env(**no_login, SMTP_RELAY_HOST='smtp.other.example'):
            self.assertTrue(get_email_service_status()['login_missing'])

    def test_saving_a_step_and_an_import_keep_what_was_tested(self):
        admin = get_user_model().objects.create_superuser('mail-admin', 'a@example.com', 'pw')
        self.client.force_login(admin)
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        with self.env():
            self.verified()
            stored = SystemSettings.load().email_config
        with self.env(SMTP_RELAY_HOST='smtp.other.example'):
            url = reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f'?step={SETUP_STEP_LAYOUT}'
            response = self.client.post(url, {'zebra_striping': 'on'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertIn('"success": true', response.content.decode())
            apply_system_settings_import(
                SystemSettings.load(), export_system_settings_payload(SystemSettings.load()), preserve_email_secret=True)
            self.assertFalse(email_features_unlocked())
        self.assertEqual(SystemSettings.objects.get(pk=1).email_config, stored)
        with self.env():
            self.assertTrue(email_features_unlocked())

    def test_an_export_leaves_the_record_out(self):
        with self.env():
            self.verified()
        self.assertTrue(SystemSettings.load().email_config['verified_environment'])
        exported = export_system_settings_payload(SystemSettings.load())['settings']['email_config']
        self.assertEqual(exported['verified_environment'], '')

    def migrated(self):
        config = apps.get_app_config('dlux')
        post_migrate.send(sender=config, app_config=config, verbosity=0, interactive=False, using='default', plan=[], apps=apps)

    def test_an_update_records_the_provider_of_an_older_mark(self):
        with self.env():
            self.verified()
            row = SystemSettings.load()
            older = {key: value for key, value in row.email_config.items() if key != 'verified_environment'}
            row.email_config = older
            row.save(update_fields=['email_config'])
        with self.env(SMTP_RELAY_HOST='smtp.other.example'):
            self.assertTrue(email_features_unlocked(), 'an older mark says nothing about the provider')
        with self.env():
            self.migrated()
            self.assertTrue(email_features_unlocked())
        with self.env(SMTP_RELAY_HOST='smtp.other.example'):
            self.migrated()
            self.assertFalse(email_features_unlocked(), 'a later update must not vouch for another provider')

    def test_an_update_marks_nothing_that_was_not_tested(self):
        with self.env():
            store(transport='relay', secret_storage='env')
            self.migrated()
            self.assertFalse(email_features_unlocked())
            self.assertEqual(SystemSettings.load().email_config['verified_environment'], '')
