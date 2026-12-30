from dlux.tests.harness import setup_test_environment

setup_test_environment()

import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import include, path, reverse
from django.utils import timezone

from dlux.system.constants import REGISTRATION_ACTIVATION_PENDING_APPROVAL
from dlux.signals import public_user_activated
from dlux.utils.config import policy_link
from dlux.models import GroupProfile, PublicRegistration, Scope, ScopeSettings, SystemSettings


User = get_user_model()


class RegistrationFlowMixin:
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.client = Client()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save(update_fields=['is_configured'])

    def _enable_registration(self, activation_mode='auto_login_after_verify'):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.public_registration_enabled = True
        settings_obj.registration_activation_mode = activation_mode
        settings_obj.registration_throttle_enabled = False
        settings_obj.save()

    def _registration_payload(self, email='newuser@example.com'):
        return {
            'email': email,
            'password1': 'Strong-test-pass-123',
            'password2': 'Strong-test-pass-123',
            'first_name': 'New',
            'last_name': 'User',
            'website': '',
        }

    def _post_register(self, payload):
        # Mail is sent after commit when no task worker is alive; run that commit here.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('register'), payload)

    def _posted_token(self):
        body = mail.outbox[-1].body
        match = re.search(r'/accounts/register/verify/([^/\s]+)/', body)
        self.assertIsNotNone(match, body)
        return match.group(1)


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='security@example.com',
)
class PublicRegistrationTests(RegistrationFlowMixin, TestCase):
    def test_registration_disabled_returns_404(self):
        response = self.client.get(reverse('register'))
        self.assertEqual(response.status_code, 404)
        self.assertFalse(User.objects.filter(email='newuser@example.com').exists())

    def test_register_page_uses_configured_login_shell(self):
        self._enable_registration()
        settings_obj = SystemSettings.load()
        settings_obj.login_config = {
            'style': 'centered',
            'show_logo': True,
            'logo_treatment': 'halo',
            'logo_treatment_shape': 'soft',
            'banner_color': '',
            'hero_message': {'en': '## Welcome'},
        }
        settings_obj.save()

        response = self.client.get(reverse('register'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'dlux-login--centered')
        self.assertContains(response, 'dlux-public-auth-page--register')
        self.assertContains(response, 'data-login-logo-treatment="halo"')
        self.assertContains(response, 'class="login-input')

    def test_register_page_honours_anonymous_language_switch(self):
        self._enable_registration()

        response = self.client.get(f"{reverse('register')}?lang=ar")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session.get('lang'), 'ar')
        self.assertContains(response, 'إنشاء حساب')

    def test_login_page_marks_public_registration_and_none_logo_treatment(self):
        self._enable_registration()
        settings_obj = SystemSettings.load()
        settings_obj.login_config = {
            'style': 'split',
            'show_logo': True,
            'logo_treatment': 'none',
            'logo_treatment_shape': 'soft',
            'banner_color': '',
            'hero_message': {},
        }
        settings_obj.save()

        response = self.client.get(reverse('login'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'dlux-login--split dlux-login-has-register')
        self.assertContains(response, 'data-login-logo-treatment="none"')
        self.assertRegex(
            response.content.decode(),
            r'(?s)<p class="dlux-login-signup">.*href="%s"' % re.escape(reverse('register')),
        )

    def test_signup_creates_inactive_user_and_hashed_pending_registration(self):
        self._enable_registration()

        response = self._post_register(self._registration_payload())

        self.assertRedirects(response, reverse('register_sent'))
        user = User.objects.get(email='newuser@example.com')
        self.assertFalse(user.is_active)
        registration = PublicRegistration.objects.get(user=user)
        self.assertTrue(registration.token_hash)
        self.assertNotIn(registration.token_hash, mail.outbox[0].body)
        self.assertEqual(len(mail.outbox), 1)

    def test_public_signup_source_badge_renders_on_profile(self):
        self._enable_registration()
        self._post_register(self._registration_payload())
        token = self._posted_token()
        self.client.get(reverse('register_verify', args=[token]))

        response = self.client.get(reverse('user_profile'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Public signup')

    def test_internal_user_profile_does_not_render_public_signup_source(self):
        user = User.objects.create_user('internal', 'internal@example.com', 'internalpass123')
        self.client.force_login(user)

        response = self.client.get(reverse('user_profile'))

        self.assertEqual(response.status_code, 200)
        # Assert on the badge itself: the phrase also ships in the inlined
        # DLUX_STRINGS blob on every page, so matching it proves nothing.
        self.assertNotContains(response, 'bi-person-plus me-1')

    def test_verify_valid_token_activates_and_logs_in(self):
        self._enable_registration()
        self._post_register(self._registration_payload())
        token = self._posted_token()

        response = self.client.get(reverse('register_verify', args=[token]))

        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email='newuser@example.com')
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(str(self.client.session.get('_auth_user_id')), str(user.pk))
        registration = PublicRegistration.objects.get(user=user)
        self.assertEqual(registration.status, 'activated')
        self.assertFalse(registration.token_hash)

    def test_verify_applies_public_registration_scope_and_group_defaults(self):
        self._enable_registration()
        scope_settings = ScopeSettings.load()
        scope_settings.is_enabled = True
        scope_settings.save(update_fields=['is_enabled'])
        default_scope = Scope.objects.create(
            name='Public Scope',
            description='New public accounts land here.',
            is_public_registration_default=True,
        )
        other_scope = Scope.objects.create(name='Other Scope')
        global_group = Group.objects.create(name='Global Public')
        scoped_group = Group.objects.create(name='Scoped Public')
        other_group = Group.objects.create(name='Other Scoped Public')
        GroupProfile.objects.create(group=global_group, is_public_registration_default=True)
        GroupProfile.objects.create(
            group=scoped_group,
            scope=default_scope,
            is_public_registration_default=True,
        )
        GroupProfile.objects.create(
            group=other_group,
            scope=other_scope,
            is_public_registration_default=True,
        )
        self._post_register(self._registration_payload())
        token = self._posted_token()

        response = self.client.get(reverse('register_verify', args=[token]))

        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email='newuser@example.com')
        user.profile.refresh_from_db()
        self.assertEqual(user.profile.scope_id, default_scope.pk)
        self.assertFalse(user.profile.preferences.get('force_password_change', False))
        assigned_names = set(user.groups.values_list('name', flat=True))
        self.assertEqual(assigned_names, {'Global Public', 'Scoped Public'})

    def test_an_old_link_leaves_an_account_alone_that_an_administrator_switched_on(self):
        office = Scope.objects.create(name='Head office')
        Scope.objects.create(name='Citizens', is_public_registration_default=True)
        GroupProfile.objects.create(group=Group.objects.create(name='Public'), is_public_registration_default=True)
        told = []
        public_user_activated.connect(lambda **kwargs: told.append(kwargs), weak=False, dispatch_uid='told')
        self.addCleanup(public_user_activated.disconnect, dispatch_uid='told')
        for mode, expired in (
            ('auto_login_after_verify', False), ('auto_login_after_verify', True), (REGISTRATION_ACTIVATION_PENDING_APPROVAL, False),
            (REGISTRATION_ACTIVATION_PENDING_APPROVAL, True),
        ):
            with self.subTest(mode=mode, expired=expired):
                self._enable_registration(mode)
                user = User.objects.create_user(f'nour-{mode}-{expired}', f'{mode}-{expired}@example.com', 'testpass123', is_active=False)
                registration, token = PublicRegistration.create_for_user(user=user, email=user.email, activation_mode=mode)
                User.objects.filter(pk=user.pk).update(is_active=True)
                user.groups.add(Group.objects.create(name=f'Staff {mode} {expired}'))
                user.profile.scope = office
                user.profile.save()
                if expired:
                    PublicRegistration.objects.filter(pk=registration.pk).update(expires_at=timezone.now() - timedelta(days=1))
                client = Client()
                response = client.get(reverse('register_verify', args=[token]))
                self.assertEqual(response.status_code, 400 if expired else 200)
                # The link lets nobody in who has an account in use.
                self.assertNotIn('_auth_user_id', client.session)
                user.refresh_from_db()
                registration.refresh_from_db()
                self.assertTrue(user.is_active)
                self.assertEqual((registration.status, registration.token_hash), ('activated', ''))
                user.profile.refresh_from_db()
                self.assertEqual(user.profile.scope, office)
                self.assertEqual([group.name for group in user.groups.all()], [f'Staff {mode} {expired}'])
        self.assertEqual(told, [])

    def test_verified_pending_approval_keeps_user_inactive_until_superuser_post_approval(self):
        self._enable_registration(REGISTRATION_ACTIVATION_PENDING_APPROVAL)
        self._post_register(self._registration_payload())
        token = self._posted_token()

        response = self.client.get(reverse('register_verify', args=[token]))

        self.assertEqual(response.status_code, 200)
        user = User.objects.get(email='newuser@example.com')
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        registration = PublicRegistration.objects.get(user=user)
        self.assertEqual(registration.status, 'pending_approval')

        admin = User.objects.create_superuser('admin', 'admin@example.com', 'adminpass123')
        self.client.force_login(admin)
        get_response = self.client.get(reverse('approve_registration', args=[registration.pk]))
        self.assertEqual(get_response.status_code, 405)

        post_response = self.client.post(reverse('approve_registration', args=[registration.pk]))
        self.assertRedirects(post_response, reverse('pending_registrations'))
        user.refresh_from_db()
        registration.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(registration.status, 'activated')

    def test_duplicate_email_gets_generic_success_without_second_user(self):
        self._enable_registration()
        User.objects.create_user('existing', 'newuser@example.com', 'existingpass123')

        response = self._post_register(self._registration_payload())

        self.assertRedirects(response, reverse('register_sent'))
        self.assertEqual(User.objects.filter(email__iexact='newuser@example.com').count(), 1)
        self.assertEqual(PublicRegistration.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_login_accepts_email_when_registration_enabled(self):
        self._enable_registration()
        User.objects.create_user('emailuser', 'emailuser@example.com', 'emailpass123')

        response = self.client.post(reverse('login'), {
            'username': 'emailuser@example.com',
            'password': 'emailpass123',
        })

        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.client.session.get('_auth_user_id'))


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='security@example.com',
)
class RegistrationConsentAndPrivacyTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.client = Client()
        s = SystemSettings.load()
        s.is_configured = True
        s.public_registration_enabled = True
        s.registration_throttle_enabled = False
        s.registration_require_consent = True
        s.privacy_policy_url = 'https://example.com/privacy'
        s.terms_url = 'https://example.com/terms'
        s.privacy_notice_text = 'We log sign-in IPs for security.'
        s.save()

    def _post_register(self, payload):
        # Mail is sent after commit when no task worker is alive; run that commit here.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('register'), payload)

    def _payload(self, **extra):
        data = {
            'email': 'consent@example.com',
            'password1': 'Strong-test-pass-123',
            'password2': 'Strong-test-pass-123',
            'first_name': 'C',
            'last_name': 'User',
            'website': '',
        }
        data.update(extra)
        return data

    def test_config_exposes_privacy_keys(self):
        from dlux.utils import get_system_config
        cache.clear()
        config = get_system_config()
        self.assertEqual(config['privacy_policy_url'], 'https://example.com/privacy')
        self.assertTrue(config['registration_require_consent'])
        self.assertEqual(config['security']['terms_url'], 'https://example.com/terms')

    def test_register_page_shows_consent_and_privacy_notice(self):
        html = self.client.get(reverse('register')).content.decode()
        self.assertIn('dlux-auth-consent', html)
        self.assertIn('name="consent"', html)
        self.assertIn('dlux-auth-privacy', html)
        self.assertIn('https://example.com/privacy', html)
        self.assertIn('We log sign-in IPs for security.', html)

    def test_signup_blocked_without_consent(self):
        response = self._post_register(self._payload())
        self.assertEqual(response.status_code, 200)  # re-rendered with error
        self.assertFalse(User.objects.filter(email='consent@example.com').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_signup_succeeds_with_consent(self):
        response = self._post_register(self._payload(consent='on'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)

    def test_login_page_shows_privacy_notice(self):
        html = self.client.get(reverse('login')).content.decode()
        self.assertIn('dlux-auth-privacy', html)
        self.assertIn('https://example.com/privacy', html)

    def test_consent_line_names_the_linked_policies(self):
        html = self.client.get(reverse('register')).content.decode()
        self.assertIn('href="https://example.com/terms"', html)
        self.assertIn('href="https://example.com/privacy"', html)
        self.assertNotIn('I agree to the terms and privacy policy.', html)

    def test_consent_line_reads_whole_without_policy_links(self):
        s = SystemSettings.load()
        s.privacy_policy_url = ''
        s.terms_url = ''
        s.save()
        cache.clear()
        html = self.client.get(reverse('register')).content.decode()
        self.assertIn('I agree to the terms and privacy policy.', html)
        self.assertNotRegex(html, r'I agree to the\s*\.')

    def test_signup_records_consent_time_and_policy_version(self):
        s = SystemSettings.load()
        s.registration_policy_version = '2026-12'
        s.save()
        cache.clear()
        self._post_register(self._payload(consent='on'))
        registration = PublicRegistration.objects.get(email='consent@example.com')
        self.assertIsNotNone(registration.consented_at)
        self.assertEqual(registration.consent_policy_version, '2026-12')
        self.assertEqual(registration.signup_method, 'link')


class RegistrationConsentHelperTests(TestCase):
    def test_required_consent_refused_without_agreement(self):
        from dlux.auth.registration import RegistrationConsentRequired, registration_consent

        with self.assertRaises(RegistrationConsentRequired):
            registration_consent(False, config={'require_consent': True, 'policy_version': 'v1'})

    def test_agreement_recorded_with_policy_version(self):
        from dlux.auth.registration import registration_consent

        consent = registration_consent(True, config={'require_consent': True, 'policy_version': 'v1'})
        self.assertIsNotNone(consent['consented_at'])
        self.assertEqual(consent['policy_version'], 'v1')

    def test_optional_consent_recorded_only_when_given(self):
        from dlux.auth.registration import registration_consent

        config = {'require_consent': False, 'policy_version': 'v1'}
        self.assertEqual(registration_consent(False, config=config), {'consented_at': None, 'policy_version': ''})
        self.assertIsNotNone(registration_consent(True, config=config)['consented_at'])

    def test_policy_version_reads_system_settings(self):
        from dlux.auth.registration import public_registration_config

        s = SystemSettings.load()
        s.registration_policy_version = '  terms-3  '
        s.save()
        cache.clear()
        self.assertEqual(public_registration_config()['policy_version'], 'terms-3')

    def test_policy_version_survives_export_and_import(self):
        from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

        s = SystemSettings.load()
        s.registration_policy_version = 'v7'
        s.save()
        payload = export_system_settings_payload(s)
        self.assertEqual(payload['settings']['registration_policy_version'], 'v7')

        s.registration_policy_version = ''
        s.save()
        apply_system_settings_import(SystemSettings.load(), payload)
        self.assertEqual(SystemSettings.load().registration_policy_version, 'v7')


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='security@example.com',
)
class PublicUserActivatedSignalTests(RegistrationFlowMixin, TestCase):
    def setUp(self):
        super().setUp()
        from dlux.signals import public_user_activated

        self.calls = []

        def receiver(sender, user, method, registration, request, **kwargs):
            self.calls.append((user.pk, method, registration.pk, user.is_active, request is not None))

        public_user_activated.connect(receiver, weak=False, dispatch_uid='test-public-user-activated')
        self.addCleanup(public_user_activated.disconnect, dispatch_uid='test-public-user-activated')

    def test_link_verification_sends_signal_once(self):
        self._enable_registration()
        self._post_register(self._registration_payload())
        token = self._posted_token()
        self.assertEqual(self.calls, [])

        self.client.get(reverse('register_verify', args=[token]))
        self.client.get(reverse('register_verify', args=[token]))

        user = User.objects.get(email='newuser@example.com')
        registration = PublicRegistration.objects.get(user=user)
        self.assertEqual(self.calls, [(user.pk, 'link', registration.pk, True, True)])
        self.assertIsNotNone(registration.activated_at)

    def test_approval_sends_signal_once_not_at_verification(self):
        self._enable_registration(REGISTRATION_ACTIVATION_PENDING_APPROVAL)
        self._post_register(self._registration_payload())
        self.client.get(reverse('register_verify', args=[self._posted_token()]))
        self.assertEqual(self.calls, [])

        registration = PublicRegistration.objects.get(email='newuser@example.com')
        admin = User.objects.create_superuser('admin', 'admin@example.com', 'adminpass123')
        self.client.force_login(admin)
        self.client.post(reverse('approve_registration', args=[registration.pk]))
        self.client.post(reverse('approve_registration', args=[registration.pk]))

        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1], 'link')

    def test_helper_is_idempotent_for_stale_copies(self):
        from dlux.auth.registration import activate_public_registration

        self._enable_registration()
        self._post_register(self._registration_payload())
        registration = PublicRegistration.objects.get(email='newuser@example.com')
        stale = PublicRegistration.objects.get(pk=registration.pk)

        self.assertTrue(activate_public_registration(registration))
        self.assertFalse(activate_public_registration(stale))
        self.assertEqual(len(self.calls), 1)

    def test_failing_receiver_rolls_activation_back(self):
        from dlux.auth.registration import activate_public_registration
        from dlux.signals import public_user_activated

        def broken(**kwargs):
            raise RuntimeError('receiver failed')

        public_user_activated.connect(broken, weak=False, dispatch_uid='test-broken-receiver')
        self.addCleanup(public_user_activated.disconnect, dispatch_uid='test-broken-receiver')
        self._enable_registration()
        self._post_register(self._registration_payload())
        registration = PublicRegistration.objects.get(email='newuser@example.com')

        with self.assertRaises(RuntimeError):
            activate_public_registration(registration)

        registration = PublicRegistration.objects.select_related('user').get(pk=registration.pk)
        self.assertIsNone(registration.activated_at)
        self.assertFalse(registration.user.is_active)


def _settings_form_data(**overrides):
    data = {
        'system_names': '{"en":"System","ar":"System"}',
        'home_url': '/accounts/profile/',
        'default_language': 'en',
        'default_theme': 'light',
        'allowed_themes': ['light'],
        'languages': '{}',
        'translations_override': '{}',
        'sidebar_config': '{"entries":[]}',
        'default_table_density': 'balanced',
        'table_edges': 'curved',
        'card_edges': 'curved',
        'default_form_density': 'balanced',
        'default_modal_size': 'standard',
        'row_actions_style': 'context',
        'ribbon_layout': 'default',
        'ribbon_style': 'accent',
        'ribbon_advanced_trigger': 'button',
        'public_registration_enabled': 'on',
        'registration_activation_mode': 'auto_login_after_verify',
    }
    data.update(overrides)
    return data


class PolicyTextTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        s = SystemSettings.load()
        s.is_configured = True
        s.public_registration_enabled = True
        s.registration_throttle_enabled = False
        s.registration_require_consent = True
        s.terms_url = 'https://example.com/terms'
        s.privacy_policy_url = 'https://example.com/privacy'
        s.terms_text = {'en': '# Our terms\n\nBe **kind**. <script>alert(1)</script>', 'ar': '# شروطنا'}
        s.save()
        cache.clear()

    def _form(self, step, **overrides):
        from django.test import RequestFactory
        from dlux.forms import SystemSettingsForm

        request = RequestFactory().get(f'/sys/modals/dlux/systemsettings/1/?step={step}')
        return SystemSettingsForm(data=_settings_form_data(**overrides), instance=SystemSettings.load(), request=request)

    def test_pasted_terms_are_served_by_dlux_and_replace_the_url(self):
        html = self.client.get(reverse('register')).content.decode()
        self.assertIn(f'href="{reverse("policy_page", args=["terms"])}"', html)
        self.assertNotIn('https://example.com/terms', html)
        self.assertIn('href="https://example.com/privacy"', html)

    def test_the_link_is_there_when_the_settings_are_read_while_the_addresses_load(self):
        """The first page of a server that just started may do that, for a superuser."""
        links = []

        class Loading:
            @property
            def urlpatterns(self):
                links.append(policy_link('terms', {'terms_text': {'en': 'Terms'}}))
                return [path('', include('dlux.urls'))]

        with override_settings(ROOT_URLCONF=Loading()):
            address = reverse('policy_page', args=['terms'])
            self.assertEqual([str(link) for link in links], [address] * len(links))
        self.assertTrue(links)

    def test_policy_page_shows_the_text_escaped_in_the_current_language(self):
        response = self.client.get(reverse('policy_page', args=['terms']))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn('data-dlux-markdown="# Our terms', html)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertIn("dlux/helpers/markdown/js/main.js", html)
        self.assertRegex(html, r'<script src="[^"]*markdown/js/main\.js[^"]*" nonce="')

        arabic = self.client.get(reverse('policy_page', args=['terms']) + '?lang=ar').content.decode()
        self.assertIn('data-dlux-markdown="# شروطنا"', arabic)

    def test_policy_page_falls_back_to_another_language(self):
        s = SystemSettings.load()
        s.terms_text = {'en': 'English only'}
        s.save()
        cache.clear()
        html = self.client.get(reverse('policy_page', args=['terms']) + '?lang=ar').content.decode()
        self.assertIn('English only', html)

    def test_policy_page_is_missing_without_text_or_for_unknown_kinds(self):
        self.assertEqual(self.client.get(reverse('policy_page', args=['privacy'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('policy_page', args=['cookies'])).status_code, 404)

    def test_login_privacy_notice_links_to_the_pasted_policy(self):
        html = self.client.get(reverse('login')).content.decode()
        self.assertIn(f'href="{reverse("policy_page", args=["terms"])}"', html)

    def test_settings_save_per_language_text(self):
        from dlux.system.constants import SETUP_STEP_SECURITY

        form = self._form(
            SETUP_STEP_SECURITY,
            registration_require_consent='on',
            terms_text_en='  New terms  ',
            terms_text_ar='',
            privacy_policy_text_en='',
            privacy_policy_text_ar='سياسة',
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.terms_text, {'en': 'New terms'})
        self.assertEqual(saved.privacy_policy_text, {'ar': 'سياسة'})

    def test_saving_another_step_keeps_the_pasted_text(self):
        from dlux.system.constants import SETUP_STEP_TABLES

        form = self._form(SETUP_STEP_TABLES)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.terms_text['en'].splitlines()[0], '# Our terms')
        self.assertEqual(saved.terms_text['ar'], '# شروطنا')

    def test_required_agreement_needs_a_policy(self):
        from dlux.system.constants import SETUP_STEP_SECURITY

        empty = dict(terms_url='', privacy_policy_url='', terms_text_en='', terms_text_ar='',
                     privacy_policy_text_en='', privacy_policy_text_ar='')
        form = self._form(SETUP_STEP_SECURITY, registration_require_consent='on', **empty)
        self.assertFalse(form.is_valid())
        self.assertIn('registration_require_consent', form.errors)

        for key, value in (('terms_url', 'https://example.com/t'), ('privacy_policy_text_ar', 'نص')):
            with self.subTest(key=key):
                form = self._form(SETUP_STEP_SECURITY, registration_require_consent='on', **{**empty, key: value})
                self.assertTrue(form.is_valid(), form.errors)

        form = self._form(SETUP_STEP_SECURITY, **empty)
        self.assertTrue(form.is_valid(), form.errors)

    def test_other_steps_save_while_an_older_site_requires_agreement_without_policy(self):
        from dlux.system.constants import SETUP_STEP_TABLES

        s = SystemSettings.load()
        s.terms_url = s.privacy_policy_url = ''
        s.terms_text = {}
        s.save()
        form = self._form(SETUP_STEP_TABLES)
        self.assertTrue(form.is_valid(), form.errors)

    def test_policy_text_survives_export_and_import(self):
        from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

        payload = export_system_settings_payload(SystemSettings.load())
        self.assertEqual(payload['settings']['terms_text']['ar'], '# شروطنا')
        s = SystemSettings.load()
        s.terms_text = {}
        s.save()
        apply_system_settings_import(SystemSettings.load(), payload)
        self.assertEqual(SystemSettings.load().terms_text['ar'], '# شروطنا')

    def test_policy_text_normalizes_strings_and_drops_blank_languages(self):
        from dlux.system.normalizers import normalize_policy_text

        self.assertEqual(normalize_policy_text('Plain'), {'*': 'Plain'})
        self.assertEqual(normalize_policy_text({'en': '  ', 'ar': ' x '}), {'ar': 'x'})
        self.assertEqual(normalize_policy_text(None), {})
