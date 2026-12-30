"""Email setup step: verification lifecycle and the lock it puts on mail-dependent settings."""

from dlux.tests.harness import password_typed, setup_test_environment

setup_test_environment()

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from dlux.forms import EMAIL_DEPENDENT_SETTING_FIELDS, SystemSettingsForm
from dlux.forms.settings_steps import settings_step_form
from dlux.models import SystemSettings
from dlux.system.constants import (
    SETUP_STEP_APPEARANCE,
    SETUP_STEP_COUNT,
    SETUP_STEP_EMAIL,
    SETUP_STEP_HOMEPAGE,
    SETUP_STEP_LANGUAGES,
    SETUP_STEP_SECURITY,
    SETUP_STEPS,
)
from dlux.system.normalizers import email_config_fingerprint, normalize_email_config
from dlux.utils import email_features_unlocked, internal_smtp_relay_available
from dlux.middleware import _thread_locals
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

User = get_user_model()

WORKING_SMTP = {
    'host': 'smtp.example.com',
    'port': 587,
    'use_tls': True,
    'default_from_email': 'noreply@example.com',
    'enabled': True,
}


class _IsolatedSettingsTestCase(TestCase):
    """Drops the thread-local actor left behind by any earlier client login.

    SystemSettings.save() stamps audit rows with get_current_user(); a stale user
    from a previous test's transaction leaves an unresolvable FK at teardown.
    """

    def setUp(self):
        super().setUp()
        for attr in ('user', 'request'):
            if hasattr(_thread_locals, attr):
                delattr(_thread_locals, attr)
        self.addCleanup(lambda: [
            delattr(_thread_locals, a) for a in ('user', 'request') if hasattr(_thread_locals, a)
        ])


def _store_email_config(**overrides):
    instance = SystemSettings.load()
    config = normalize_email_config({**WORKING_SMTP, **overrides})
    instance.email_config = config
    instance.save(update_fields=['email_config'])
    return config


def _mark_verified():
    """Persist a verified email config the way a passed test send does."""
    instance = SystemSettings.load()
    config = normalize_email_config(getattr(instance, 'email_config', {}) or {})
    config['verified'] = True
    config['verified_at'] = '2026-08-05T10:00:00+00:00'
    config['verified_fingerprint'] = email_config_fingerprint(config)
    instance.email_config = config
    instance.save(update_fields=['email_config'])
    return config


class EmailStepPlacementTests(TestCase):
    def test_email_step_precedes_access_and_security(self):
        """Security options depend on mail, so mail is configured first."""
        self.assertLess(SETUP_STEP_EMAIL, SETUP_STEP_SECURITY)
        self.assertEqual(SETUP_STEP_COUNT, len(SETUP_STEPS))

    def test_the_order_keeps_each_step_after_what_feeds_it(self):
        """The two dependencies the wizard order exists to satisfy.

        Theme & Fonts assigns fonts per language, so it follows Languages; the
        Homepage theme picker is populated from `allowed_themes`, so it follows
        Theme & Fonts. Homepage used to run third and offered a choice from a
        list decided nine steps later.
        """
        self.assertLess(SETUP_STEP_LANGUAGES, SETUP_STEP_APPEARANCE)
        self.assertLess(SETUP_STEP_APPEARANCE, SETUP_STEP_HOMEPAGE)

    def test_options_panel_exposes_one_tile_per_wizard_step(self):
        from dlux.option_units import STEP_UNITS
        from dlux.system.constants import SETUP_STEPS
        from dlux.translations import get_strings
        from dlux.views.options import setup_step_cards

        # Made from the steps rather than written by hand, which is how the
        # Ribbon step came to have no tile and the wizard nav came to be a step
        # short of the panels it addresses.
        self.assertEqual([unit.id for unit in STEP_UNITS], [f'step:{slug}' for slug, *_rest in SETUP_STEPS])

        cards = setup_step_cards(get_strings('en'))
        self.assertEqual([card['index'] for card in cards], list(range(SETUP_STEP_COUNT)))
        self.assertIn(get_strings('en')['system_settings_email'],
                      [card['label'] for card in cards])


class EmailVerificationLifecycleTests(_IsolatedSettingsTestCase):
    def test_verification_survives_a_reload_but_not_a_connection_edit(self):
        _store_email_config()
        self.assertFalse(SystemSettings.load().email_config.get('verified'))

        _mark_verified()
        self.assertTrue(SystemSettings.load().email_config.get('verified'))

        # Any connection change re-arms verification on every write path.
        _store_email_config(host='smtp.elsewhere.com', verified=True,
                            verified_fingerprint=SystemSettings.load().email_config['verified_fingerprint'])
        self.assertFalse(SystemSettings.load().email_config.get('verified'))

    def test_verification_cannot_be_forged_through_import(self):
        instance = SystemSettings.load()
        apply_system_settings_import(instance, {
            'email_config': {**WORKING_SMTP, 'verified': True, 'verified_fingerprint': 'not-a-real-digest'},
        })

        self.assertFalse(SystemSettings.load().email_config.get('verified'))

    def test_export_never_carries_this_hosts_verification(self):
        _store_email_config()
        verified = _mark_verified()
        self.assertTrue(verified['verified'])

        redacted = normalize_email_config(verified, redact_secret=True)
        self.assertFalse(redacted['verified'])
        self.assertEqual(redacted['verified_at'], '')
        self.assertNotIn('encrypted_password', redacted)


class EmailTestSendGuardTests(TestCase):
    def setUp(self):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save(update_fields=['is_configured'])
        self.user = User.objects.create_superuser(
            username='mail-admin', email='mail-admin@example.com', password='adminpass123',
        )
        self.client = Client()
        self.client.login(username='mail-admin', password='adminpass123')
        _store_email_config()

    def _send_test(self):
        return self.client.post(reverse('email_send_test'),
                                {'recipient': 'someone@example.com'})

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp.example.com',
        EMAIL_PORT=587,
        DEFAULT_FROM_EMAIL='noreply@example.com',
    )
    def test_successful_test_send_verifies_the_configuration(self):
        with patch('dlux.views.options.send_dlux_mail', return_value=True):
            response = self._send_test()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        self.assertTrue(SystemSettings.load().email_config.get('verified'))
        self.assertTrue(SystemSettings.load().email_config.get('verified_at'))

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp.example.com',
        EMAIL_PORT=587,
        DEFAULT_FROM_EMAIL='noreply@example.com',
    )
    def test_failed_test_send_revokes_verification(self):
        _mark_verified()
        self.assertTrue(SystemSettings.load().email_config.get('verified'))

        with patch('dlux.views.options.send_dlux_mail', side_effect=OSError('connection refused')):
            response = self._send_test()

        self.assertEqual(response.status_code, 502)
        self.assertFalse(SystemSettings.load().email_config.get('verified'))

    def test_test_send_requires_superuser(self):
        staff = User.objects.create_user(username='plain', password='plainpass123', is_staff=True)
        client = Client()
        client.login(username='plain', password='plainpass123')

        self.assertEqual(
            client.post(reverse('email_send_test'), {'recipient': 'a@b.com'}).status_code, 403,
        )


class EmailDependentLockTests(_IsolatedSettingsTestCase):
    def test_dependent_toggles_lock_until_email_is_enabled_and_verified(self):
        _store_email_config(enabled=False)
        form = SystemSettingsForm(instance=SystemSettings.load())
        for name in EMAIL_DEPENDENT_SETTING_FIELDS:
            with self.subTest(field=name, state='disabled email'):
                self.assertTrue(form.fields[name].disabled)

        _store_email_config(enabled=True)
        form = SystemSettingsForm(instance=SystemSettings.load())
        for name in EMAIL_DEPENDENT_SETTING_FIELDS:
            with self.subTest(field=name, state='enabled but unverified'):
                self.assertTrue(form.fields[name].disabled)

        _mark_verified()
        form = SystemSettingsForm(instance=SystemSettings.load())
        for name in EMAIL_DEPENDENT_SETTING_FIELDS:
            with self.subTest(field=name, state='verified'):
                self.assertFalse(form.fields[name].disabled)

    def test_locked_toggles_explain_themselves_on_hover(self):
        from django.template import Context, Template

        _store_email_config(enabled=False)
        form = SystemSettingsForm(instance=SystemSettings(is_configured=False), mode='setup')
        html = Template('{% load crispy_forms_tags %}{% crispy form %}').render(Context({'form': form}))

        self.assertIn('dlux-settings-toggle-field--locked dlux-dependent-settings is-disabled', html)
        self.assertIn("aria-disabled='true'", html)
        self.assertIn('data-dlux-tooltip=', html)
        self.assertIn('Email is off. Turn it on under Email Service', html)

    def test_a_switch_that_is_on_can_be_turned_off_without_mail_and_not_on_again(self):
        """Locked in the on position, a site whose mail does not work could never get rid of it."""
        instance = SystemSettings.load()
        apply_system_settings_import(instance, {'email_2fa': True, 'forgot_password_enabled': True})
        _store_email_config(enabled=False)
        self.assertTrue(SystemSettings.load().email_2fa)

        security = settings_step_form('security')
        for sent, stays in (({'email_2fa': 'on', 'forgot_password_enabled': 'on'}, True), ({}, False), (
            {'email_2fa': 'on', 'forgot_password_enabled': 'on'}, False,
        )):
            with self.subTest(sent=sent, stays=stays):
                form = security(sent, instance=SystemSettings.load())
                self.assertIs(form.fields['email_2fa'].disabled, not SystemSettings.load().email_2fa)
                self.assertTrue(form.is_valid(), form.errors)
                saved = form.save()
                self.assertEqual((saved.email_2fa, saved.forgot_password_enabled), (stays, stays))

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', DEBUG=True)
    def test_local_debug_backend_unlocks_without_a_test_send(self):
        self.assertTrue(email_features_unlocked())


class ToggleErrorTests(_IsolatedSettingsTestCase):
    def test_a_refused_switch_shows_why_under_it(self):
        # Reported: "Require agreement" re-rendered the step with no visible reason.
        from django.template import Context, Template
        from django.test import RequestFactory

        admin = get_user_model().objects.create_superuser(username='toggle-admin', email='t@e.com', password='adminpass123')
        data = {'registration_require_consent': 'on'}
        request = RequestFactory().post(f'/?step={SETUP_STEP_SECURITY}', data)
        request.user = admin
        form = SystemSettingsForm(data=data, instance=SystemSettings.load(), request=request, user=admin)
        self.assertFalse(form.is_valid())
        self.assertIn('registration_require_consent', form.errors)
        html = Template('{% load crispy_forms_tags %}{% crispy form %}').render(Context({'form': form}))
        start = html.index("data-dlux-settings-toggle-field='registration_require_consent'")
        toggle = html[start:html.index("name='registration_require_consent'", start)]
        self.assertIn('invalid-feedback text-danger d-block', toggle)
        self.assertIn('before requiring agreement', toggle)


class VerificationSurvivesStepSavesTests(_IsolatedSettingsTestCase):
    """Reported: a passed test unlocked the mail switches, the next save locked them again."""

    def setUp(self):
        super().setUp()
        instance = SystemSettings.load()
        instance.is_configured = True
        instance.save(update_fields=['is_configured'])
        get_user_model().objects.create_superuser(username='step-admin', email='s@e.com', password='adminpass123')
        self.client = Client()
        self.client.login(username='step-admin', password='adminpass123')
        password_typed(self.client)
        _store_email_config(enabled=True)
        _mark_verified()

    def _save_step(self, step, data):
        url = reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f'?step={step}'
        response = self.client.post(url, data, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertIn('"success": true', response.content.decode())

    def test_saving_another_step_keeps_the_verification(self):
        from dlux.system.constants import SETUP_STEP_LAYOUT

        self._save_step(SETUP_STEP_LAYOUT, {'zebra_striping': 'on'})
        self.assertTrue(SystemSettings.load().email_config['verified'])
        self.assertTrue(email_features_unlocked())

    def test_saving_the_email_step_unchanged_keeps_the_verification(self):
        stored = SystemSettings.load().email_config
        self._save_step(SETUP_STEP_EMAIL, {
            'email_config_transport': stored['transport'],
            'email_config_secret_storage': stored['secret_storage'],
            'email_config_provider_preset': stored.get('provider_preset') or 'custom',
            'email_config_host': stored['host'],
            'email_config_port': str(stored['port']),
            **({'email_config_use_tls': 'on'} if stored['use_tls'] else {}),
            **({'email_config_use_ssl': 'on'} if stored['use_ssl'] else {}),
            'email_config_username': stored['username'],
            'email_config_default_from_email': stored['default_from_email'],
            'email_config_enabled': 'on',
            'email_config_password': '',
        })
        self.assertTrue(SystemSettings.load().email_config['verified'])

    def _email_post(self, **overrides):
        return {
            'email_config_transport': 'relay',
            'email_config_secret_storage': 'encrypted_db',
            'email_config_provider_preset': 'custom',
            'email_config_host': 'mail.example.com',
            'email_config_port': '587',
            'email_config_use_tls': 'on',
            'email_config_username': 'sender@example.com',
            'email_config_default_from_email': 'sender@example.com',
            'email_config_enabled': 'on',
            'email_config_password': 'hunter2',
            **overrides,
        }

    def _apply_and_test(self, data):
        response = self.client.post(reverse('email_config_apply'), data)
        self.assertEqual(response.status_code, 200, response.content)
        with patch('dlux.views.options.send_dlux_mail', return_value=True):
            response = self.client.post(reverse('email_send_test'), {'recipient': 'someone@example.com'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(email_features_unlocked())

    def test_the_mail_password_shows_no_account_password_checklist(self):
        from dlux.forms.system_settings import SystemSettingsForm

        attrs = SystemSettingsForm.base_fields['email_config_password'].widget.attrs
        self.assertEqual(attrs['data-dlux-password-rules'], 'off')
        self.assertEqual(attrs['autocomplete'], 'new-password')

    def test_saving_with_the_tested_password_still_in_the_box_keeps_the_verification(self):
        # Reported: Apply, a passed test, then Save locked the mail switches again.
        data = self._email_post()
        self._apply_and_test(data)
        tested = SystemSettings.load().email_config['encrypted_password']

        self._save_step(SETUP_STEP_EMAIL, data)

        self.assertEqual(SystemSettings.load().email_config['encrypted_password'], tested)
        self.assertTrue(email_features_unlocked())

    def test_saving_a_different_password_asks_for_a_new_test(self):
        from dlux.utils import decrypt_email_secret

        self._apply_and_test(self._email_post())
        self._save_step(SETUP_STEP_EMAIL, self._email_post(email_config_password='another'))

        self.assertEqual(decrypt_email_secret(SystemSettings.load().email_config['encrypted_password']), 'another')
        self.assertFalse(email_features_unlocked())

    @override_settings(DEFAULT_FROM_EMAIL='noreply@example.com')
    def test_environment_route_with_an_older_typed_password_keeps_the_verification(self):
        from dlux.system.constants import SETUP_STEP_LAYOUT

        self.client.post(reverse('email_config_apply'), self._email_post())
        environment = {
            'email_config_transport': 'relay',
            'email_config_secret_storage': 'env',
            'email_config_default_from_email': 'sender@example.com',
            'email_config_enabled': 'on',
        }
        for step, data in ((SETUP_STEP_EMAIL, environment), (SETUP_STEP_LAYOUT, {'zebra_striping': 'on'})):
            with self.subTest(step=step):
                self._apply_and_test(environment)
                self._save_step(step, data)
                self.assertTrue(email_features_unlocked())
                # Switching back to Entered here restores the typed provider.
                self.assertTrue(SystemSettings.load().email_config['encrypted_password'])

    def test_the_lock_says_whether_email_is_off_or_only_untested(self):
        from dlux.translations import get_strings

        strings = get_strings('en')
        for enabled, key in ((False, 'email_requires_verification_tooltip'), (True, 'email_requires_test_tooltip')):
            _store_email_config(enabled=enabled, switched_off=not enabled)
            form = SystemSettingsForm(instance=SystemSettings.load())
            for name in EMAIL_DEPENDENT_SETTING_FIELDS:
                with self.subTest(enabled=enabled, field=name):
                    self.assertTrue(form.fields[name].disabled)
                    self.assertEqual(form.fields[name].dlux_lock_reason, strings[key])

    def test_a_settings_file_still_cannot_carry_verification(self):
        # Same connection and a matching digest: only a test on this host verifies.
        carrying = {'email_config': dict(SystemSettings.load().email_config)}
        self.assertTrue(carrying['email_config']['verified'])
        for stored in ({}, {'host': 'other.example.com'}):
            with self.subTest(stored=stored):
                _store_email_config(enabled=True, **stored)
                apply_system_settings_import(SystemSettings.load(), carrying, preserve_email_secret=True)
                config = SystemSettings.load().email_config
                self.assertEqual(config['host'], carrying['email_config']['host'])
                self.assertFalse(config['verified'])

    def test_importing_the_connection_in_use_keeps_its_verification(self):
        portable = export_system_settings_payload(SystemSettings.load())
        self.assertFalse(portable['settings']['email_config']['verified'])
        apply_system_settings_import(SystemSettings.load(), portable, preserve_email_secret=True)
        self.assertTrue(SystemSettings.load().email_config['verified'])


class EncryptedSecretVisibilityTests(_IsolatedSettingsTestCase):
    """A secret stored under a different SECRET_KEY must be reported, not silently blank."""

    def test_secret_state_distinguishes_absent_from_undecryptable(self):
        from django.test import override_settings

        from dlux.utils import (
            EMAIL_SECRET_ABSENT,
            EMAIL_SECRET_OK,
            EMAIL_SECRET_UNDECRYPTABLE,
            email_secret_state,
            encrypt_email_secret,
        )

        self.assertEqual(email_secret_state(''), EMAIL_SECRET_ABSENT)

        with override_settings(SECRET_KEY='key-that-encrypted-it'):
            token = encrypt_email_secret('hunter2')
            self.assertEqual(email_secret_state(token), EMAIL_SECRET_OK)

        # Same ciphertext, different deployment key — the old code returned '' here,
        # which read identically to "no password configured".
        with override_settings(SECRET_KEY='a-completely-different-key'):
            self.assertEqual(email_secret_state(token), EMAIL_SECRET_UNDECRYPTABLE)

    def test_lenient_decrypt_still_degrades_for_the_send_path(self):
        from django.test import override_settings

        from dlux.utils import decrypt_email_secret, encrypt_email_secret

        with override_settings(SECRET_KEY='original'):
            token = encrypt_email_secret('hunter2')
        with override_settings(SECRET_KEY='rotated'):
            self.assertEqual(decrypt_email_secret(token), '')
            with self.assertRaises(Exception):
                decrypt_email_secret(token, strict=True)

    def test_test_send_names_an_undecryptable_secret_instead_of_failing_in_smtp(self):
        from django.contrib.auth import get_user_model
        from django.test import Client, override_settings
        from django.urls import reverse

        from dlux.utils import encrypt_email_secret

        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save(update_fields=['is_configured'])
        User = get_user_model()
        User.objects.create_superuser(username='sec-admin', email='s@e.com', password='adminpass123')

        with override_settings(SECRET_KEY='key-that-encrypted-it'):
            token = encrypt_email_secret('hunter2')
        _store_email_config(
            secret_storage='encrypted_db',
            username='mailer@example.com',
            encrypted_password=token,
        )

        with override_settings(
            SECRET_KEY='a-completely-different-key',
            EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
            EMAIL_HOST='smtp.example.com',
            EMAIL_PORT=587,
            DEFAULT_FROM_EMAIL='noreply@example.com',
        ):
            # Session cookies are signed with SECRET_KEY, so authenticate under the
            # rotated key — exactly the state a real deployment is in after rotation.
            client = Client()
            client.login(username='sec-admin', password='adminpass123')
            response = client.post(reverse('email_send_test'), {'recipient': 'a@b.com'})

        self.assertEqual(response.status_code, 409)
        self.assertIn('cannot be decrypted', response.json()['message'])
        self.assertFalse(SystemSettings.load().email_config.get('verified'))


class VerificationSurvivesSaveTests(_IsolatedSettingsTestCase):
    """Saving the Email step must not revoke a verification it did not change."""

    def _save_email_step(self, **overrides):
        from dlux.forms import SystemSettingsForm

        data = {
            'email_config_transport': 'relay',
            'email_config_secret_storage': 'encrypted_db',
            'email_config_provider_preset': 'custom',
            'email_config_host': 'mail.example.com',
            'email_config_port': '465',
            'email_config_use_ssl': 'on',
            'email_config_username': 'sender@example.com',
            'email_config_default_from_email': 'sender@example.com',
            'email_config_enabled': 'on',
            'email_config_password': '',
            **overrides,
        }
        form = SystemSettingsForm(data=data, instance=SystemSettings.load())
        form.is_valid()
        return form.cleaned_data.get('email_config')

    def test_saving_without_retyping_the_password_keeps_verification(self):
        """Regression: the fingerprint was computed before the secret was attached.

        The stored fingerprint covered an empty password while the persisted config
        held the real ciphertext, so verification was revoked on the very next read
        and every mail-dependent toggle silently re-locked after a save.
        """
        from dlux.utils import encrypt_email_secret

        instance = SystemSettings.load()
        instance.email_config = normalize_email_config({
            'transport': 'relay',
            'secret_storage': 'encrypted_db',
            'host': 'mail.example.com',
            'port': 465,
            'use_ssl': True,
            'username': 'sender@example.com',
            'default_from_email': 'sender@example.com',
            'enabled': True,
            'encrypted_password': encrypt_email_secret('hunter2'),
        })
        instance.save(update_fields=['email_config'])
        verified = _mark_verified()
        self.assertTrue(verified['verified'])

        saved = self._save_email_step()

        self.assertTrue(saved['encrypted_password'], 'password must be preserved')
        self.assertTrue(saved['verified'], 'an unchanged connection must stay verified')
        # And it must survive the round trip through the DB, not just this dict.
        instance.email_config = saved
        instance.save(update_fields=['email_config'])
        self.assertTrue(SystemSettings.load().email_config['verified'])

    def test_changing_a_connection_field_still_revokes_verification(self):
        """The ordering fix must not blunt the re-arming guarantee."""
        from dlux.utils import encrypt_email_secret

        instance = SystemSettings.load()
        instance.email_config = normalize_email_config({
            'transport': 'relay',
            'secret_storage': 'encrypted_db',
            'host': 'mail.example.com',
            'port': 465,
            'use_ssl': True,
            'username': 'sender@example.com',
            'default_from_email': 'sender@example.com',
            'enabled': True,
            'encrypted_password': encrypt_email_secret('hunter2'),
        })
        instance.save(update_fields=['email_config'])
        _mark_verified()

        saved = self._save_email_step(email_config_host='mail.elsewhere.com')

        self.assertFalse(saved['verified'])

    def test_retyping_the_password_revokes_verification(self):
        from dlux.utils import encrypt_email_secret

        instance = SystemSettings.load()
        instance.email_config = normalize_email_config({
            'transport': 'relay',
            'secret_storage': 'encrypted_db',
            'host': 'mail.example.com',
            'port': 465,
            'use_ssl': True,
            'username': 'sender@example.com',
            'default_from_email': 'sender@example.com',
            'enabled': True,
            'encrypted_password': encrypt_email_secret('hunter2'),
        })
        instance.save(update_fields=['email_config'])
        _mark_verified()

        saved = self._save_email_step(email_config_password='a-new-secret')

        self.assertFalse(saved['verified'], 'a new secret is an untested connection')


class EmailApplyEndpointTests(_IsolatedSettingsTestCase):
    """In-form Apply writes only email_config so a test send can follow immediately."""

    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model

        instance = SystemSettings.load()
        instance.is_configured = True
        instance.save(update_fields=['is_configured'])
        User = get_user_model()
        User.objects.create_superuser(username='apply-admin', email='a@e.com', password='adminpass123')
        self.client = Client()
        self.client.login(username='apply-admin', password='adminpass123')
        password_typed(self.client)

    def _post(self, **overrides):
        from django.urls import reverse

        data = {
            'email_config_transport': 'relay',
            'email_config_secret_storage': 'encrypted_db',
            'email_config_provider_preset': 'custom',
            'email_config_host': 'mail.example.com',
            'email_config_port': '465',
            'email_config_use_ssl': 'on',
            'email_config_username': 'sender@example.com',
            'email_config_default_from_email': 'sender@example.com',
            'email_config_enabled': 'on',
            'email_config_password': 'hunter2',
            **overrides,
        }
        return self.client.post(reverse('email_config_apply'), data)

    def test_apply_persists_the_email_group_without_a_full_save(self):
        response = self._post()

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()['ok'])
        stored = SystemSettings.load().email_config
        self.assertEqual(stored['host'], 'mail.example.com')
        self.assertEqual(stored['port'], 465)
        self.assertTrue(stored['enabled'])
        self.assertTrue(stored['encrypted_password'])

    def test_apply_accepts_a_sender_with_a_display_name(self):
        response = self._post(email_config_default_from_email='Office <info@example.com>')

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            SystemSettings.load().email_config['default_from_email'],
            'Office <info@example.com>',
        )

    def test_apply_rejects_multiple_sender_addresses_and_header_newlines(self):
        for value in (
            'First <first@example.com>, Second <second@example.com>',
            'sender@example.com\r\nBcc: other@example.com',
        ):
            with self.subTest(value=value):
                response = self._post(email_config_default_from_email=value)
                self.assertEqual(response.status_code, 400)

    def test_invalid_field_error_names_the_field(self):
        response = self._post(email_config_timeout='not-a-number')

        self.assertEqual(response.status_code, 400)
        self.assertIn('SMTP timeout (seconds):', response.json()['message'])

    def test_form_wide_error_is_reported_without_a_label(self):
        def add_form_error(form, cleaned):
            form.add_error(None, 'Whole-form problem.')

        with patch('dlux.forms.settings_steps.email.EmailStep.check', add_form_error):
            response = self._post()

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['message'], 'Whole-form problem.')

    def test_step_argument_selects_the_single_step(self):
        form = SystemSettingsForm(instance=SystemSettings.load(), step=SETUP_STEP_EMAIL)

        self.assertTrue(form.single_step_mode)
        self.assertEqual(form.single_step_index, SETUP_STEP_EMAIL)

    def test_apply_leaves_other_settings_groups_untouched(self):
        """Only email_config is written; every other step keeps its stored value."""
        instance = SystemSettings.load()
        instance.layout_config = {**(instance.layout_config or {}), 'show_audit_fields': True}
        instance.home_url = '/somewhere/custom/'
        instance.save(update_fields=['layout_config', 'home_url'])

        self._post()

        refreshed = SystemSettings.load()
        self.assertTrue(refreshed.layout_config.get('show_audit_fields'))
        self.assertEqual(refreshed.home_url, '/somewhere/custom/')

    def test_apply_requires_superuser(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        User = get_user_model()
        User.objects.create_user(username='plain-apply', password='plainpass123', is_staff=True)
        client = Client()
        client.login(username='plain-apply', password='plainpass123')

        self.assertEqual(client.post(reverse('email_config_apply'), {}).status_code, 403)

    def test_apply_is_post_only(self):
        from django.urls import reverse

        self.assertEqual(self.client.get(reverse('email_config_apply')).status_code, 405)

    def test_applied_config_is_immediately_testable(self):
        """The whole point: apply then test, without leaving the step."""
        from unittest.mock import patch
        from django.test import override_settings
        from django.urls import reverse

        self._post()
        with override_settings(
            EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
            EMAIL_HOST='smtp.example.com',
            EMAIL_PORT=587,
            DEFAULT_FROM_EMAIL='sender@example.com',
        ), patch('dlux.views.options.send_dlux_mail', return_value=True):
            response = self.client.post(reverse('email_send_test'), {'recipient': 'someone@example.com'})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(SystemSettings.load().email_config['verified'])


class TimeoutSettingPersistenceTests(_IsolatedSettingsTestCase):
    """The UI timeout must behave like any other first-class setting."""

    def _stored(self, **overrides):
        instance = SystemSettings.load()
        instance.email_config = normalize_email_config({
            'transport': 'relay', 'secret_storage': 'encrypted_db',
            'host': 'mail.example.com', 'port': 465, 'use_ssl': True,
            'default_from_email': 'a@b.com', 'enabled': True, 'timeout': 120,
            **overrides,
        })
        instance.save(update_fields=['email_config'])
        return instance

    def test_it_survives_saving_a_different_settings_step(self):
        """Trap 2: an absent field on another step's save must not reset it."""
        from django.contrib.auth import get_user_model
        from django.test import RequestFactory

        from dlux.forms import SystemSettingsForm
        from dlux.system.constants import SETUP_STEP_LAYOUT

        self._stored()
        admin = get_user_model().objects.create_superuser(
            username='t-admin', email='t@e.com', password='adminpass123',
        )
        req = RequestFactory().post(f'/?step={SETUP_STEP_LAYOUT}', {'zebra_striping': 'on'})
        req.user = admin
        form = SystemSettingsForm(
            data={'zebra_striping': 'on'}, instance=SystemSettings.load(),
            request=req, mode='modal',
        )
        self.assertTrue(form.is_valid(), form.errors)

        # Drive the real save path — asserting on the cleaner in isolation proves
        # nothing, since form construction has already run a full_clean.
        saved = form.save()
        self.assertEqual(saved.email_config['timeout'], 120)
        self.assertTrue(saved.email_config['enabled'])

    def test_it_survives_import_and_reaches_runtime_config(self):
        from dlux.utils.import_export import apply_system_settings_import
        from dlux.utils.mail import get_dlux_email_config, resolve_smtp_timeouts

        apply_system_settings_import(SystemSettings.load(), {'email_config': {
            'transport': 'relay', 'secret_storage': 'encrypted_db',
            'host': 'mail.example.com', 'port': 465, 'use_ssl': True,
            'default_from_email': 'a@b.com', 'enabled': True, 'timeout': 120,
        }})

        self.assertEqual(SystemSettings.load().email_config['timeout'], 120)
        self.assertEqual(get_dlux_email_config().get('timeout'), 120)
        self.assertEqual(resolve_smtp_timeouts(get_dlux_email_config()), (120, 135))

    def test_changing_only_the_timeout_does_not_revoke_verification(self):
        """It is an operational knob, not part of the connection the test proved."""
        self._stored()
        verified = _mark_verified()
        self.assertTrue(verified['verified'])

        instance = SystemSettings.load()
        config = dict(instance.email_config, timeout=200)
        instance.email_config = normalize_email_config(config)
        instance.save(update_fields=['email_config'])

        self.assertTrue(SystemSettings.load().email_config['verified'])
        self.assertEqual(SystemSettings.load().email_config['timeout'], 200)


class InternalRelayAvailabilityTests(TestCase):
    """Relay transport is offered only while the relay is listening.

    The Options panel's "smtp-relay" detail has always been an echo of
    `email_config.transport` — a label for what was chosen, not a check that
    anything is there. A deployment without the relay container could therefore
    select a transport that hands every message to a socket nothing is on, and
    find out on the next test send.
    """

    @staticmethod
    def _fake_relay():
        """A socket that speaks just enough SMTP to be recognised."""
        import socket
        import threading

        listener = socket.socket()
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)

        def serve():
            try:
                conn, _addr = listener.accept()
                with conn:
                    conn.sendall(b'220 dlux test relay\r\n')
                    while True:
                        line = conn.recv(1024)
                        if not line or line.upper().startswith(b'QUIT'):
                            conn.sendall(b'221 Bye\r\n')
                            return
                        conn.sendall(b'250 OK\r\n')
            except OSError:
                pass

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        return listener, listener.getsockname()[1]

    def test_a_listening_relay_is_found(self):
        listener, port = self._fake_relay()
        try:
            self.assertTrue(internal_smtp_relay_available(host='127.0.0.1', port=port))
        finally:
            listener.close()

    def test_a_missing_relay_is_not_found_and_fails_fast(self):
        """The probe runs while the settings page renders, so it cannot hang.

        Both real "not deployed" shapes resolve immediately: nothing bound to
        the port, and no such host at all.
        """
        import time

        for kwargs in ({'host': '127.0.0.1', 'port': 9}, {'host': 'no-such-relay-host.invalid'}):
            started = time.monotonic()
            self.assertFalse(internal_smtp_relay_available(**kwargs), kwargs)
            self.assertLess(time.monotonic() - started, 5, kwargs)

    def test_the_relay_is_found_by_its_stack_name(self):
        """The default name, once it resolves to a listening relay, reads as one."""
        import socket

        resolve = socket.getaddrinfo
        asked = []

        def stack_resolver(host, *args, **kwargs):
            asked.append(host)
            return resolve('127.0.0.1' if host == 'smtp-relay' else host, *args, **kwargs)

        def no_fqdn(*args, **kwargs):
            raise AssertionError('the probe looked up the local FQDN')

        listener, port = self._fake_relay()
        try:
            with patch('socket.getaddrinfo', stack_resolver), patch('socket.getfqdn', no_fqdn), \
                    override_settings(DLUX_SMTP_RELAY_PORT=port):
                self.assertTrue(internal_smtp_relay_available())
        finally:
            listener.close()
        self.assertEqual(asked, ['smtp-relay'])

    def test_a_stalled_resolver_reads_as_no_relay_within_the_timeout(self):
        """Socket timeouts do not cover the name lookup; the probe's deadline does.

        A resolver that stopped answering held every lookup of `smtp-relay` for
        glibc's 10 s, once per settings form build. Probes of that name share
        the stalled check and answer at once, and the first probe after the
        resolver answers asks it again rather than reusing an old answer.
        """
        import socket
        import threading
        import time

        from dlux.utils import mail

        host, port, timeout = 'stalled-resolver.test', 1025, 0.5
        answered = threading.Event()
        self.addCleanup(answered.set)
        resolve = socket.getaddrinfo
        asked = []

        def stalled_resolver(name, *args, **kwargs):
            if name != host:
                return resolve(name, *args, **kwargs)
            asked.append(name)
            answered.wait(30)
            raise socket.gaierror(socket.EAI_NONAME, 'Name or service not known')

        with patch('socket.getaddrinfo', stalled_resolver):
            started = time.monotonic()
            self.assertFalse(internal_smtp_relay_available(host=host, port=port, timeout=timeout))
            self.assertLess(time.monotonic() - started, timeout + 1)

            started = time.monotonic()
            self.assertFalse(internal_smtp_relay_available(host=host, port=port, timeout=timeout))
            self.assertLess(time.monotonic() - started, 0.2)
            self.assertEqual(asked, [host])

            stalled = mail._relay_probes[(host, port)]
            answered.set()
            self.assertTrue(stalled.finished.wait(5))
            self.assertFalse(internal_smtp_relay_available(host=host, port=port, timeout=timeout))
            self.assertEqual(asked, [host, host])

    def _transport_widget(self, transport='direct'):
        from dlux.models import SystemSettings

        instance = SystemSettings(is_configured=False)
        instance.email_config = {**(instance.email_config or {}), 'transport': transport}
        form = SystemSettingsForm(instance=instance, mode='modal')
        return str(form['email_config_transport'])

    @override_settings(DLUX_SMTP_RELAY_PORT=9)
    def test_the_relay_choice_is_disabled_when_no_relay_answers(self):
        html = self._transport_widget()
        self.assertIn('value="relay" disabled', html)
        self.assertNotIn('value="direct" disabled', html)
        # The Delivery path control is a radio group now, so the step's enable
        # toggle re-enables every input in it. The lock marker is what keeps the
        # unreachable relay out of reach when that happens.
        self.assertIn('data-dlux-selector-locked="true"', html)

    def test_the_relay_choice_stays_available_when_the_relay_answers(self):
        listener, port = self._fake_relay()
        try:
            with override_settings(DLUX_SMTP_RELAY_HOST='127.0.0.1', DLUX_SMTP_RELAY_PORT=port):
                html = self._transport_widget()
        finally:
            listener.close()
        self.assertNotIn('disabled', html)

    @override_settings(DLUX_SMTP_RELAY_PORT=9)
    def test_a_relay_already_in_use_is_never_disabled(self):
        """A relay that is merely down must not reset an operator's transport.

        A disabled option that is also the selected one is submitted by some
        browsers and dropped by others, so the stored choice is left alone and
        only *newly* choosing an absent relay is prevented.
        """
        html = self._transport_widget(transport='relay')
        self.assertIn('value="relay" checked', html)
        self.assertNotIn('disabled', html)
