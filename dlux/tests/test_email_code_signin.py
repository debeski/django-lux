from dlux.tests.harness import setup_test_environment

setup_test_environment()

import re
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from dlux.models import PublicRegistration, SystemSettings
from dlux.signals import public_user_activated
from dlux.system.constants import REGISTRATION_ACTIVATION_PENDING_APPROVAL


User = get_user_model()


def _strip_request_tokens(html):
    """Drop what differs on every request (CSRF tokens, CSP nonces)."""
    return re.sub(r'[A-Za-z0-9_-]{32,}', 'TOKEN', html)


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='security@example.com',
)
class EmailCodeTestBase(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.client = Client()
        self.configure()
        self.activations = []

        def receiver(sender, user, method, registration, request, **kwargs):
            self.activations.append((user.email, method))

        public_user_activated.connect(receiver, weak=False, dispatch_uid='test-email-code-activation')
        self.addCleanup(public_user_activated.disconnect, dispatch_uid='test-email-code-activation')

    def configure(self, **values):
        s = SystemSettings.load()
        s.is_configured = True
        s.public_registration_enabled = True
        s.registration_method = 'email_code'
        s.registration_throttle_enabled = False
        for key, value in values.items():
            setattr(s, key, value)
        s.save()
        cache.clear()

    def start(self, email, **extra):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('email_code_start'), {'email': email, 'website': '', **extra})

    def resend(self):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('email_code_resend'))

    def last_code(self):
        match = re.search(r'\b(\d{6})\b', mail.outbox[-1].body)
        self.assertIsNotNone(match, mail.outbox[-1].body)
        return match.group(1)

    def verify(self, code):
        return self.client.post(reverse('email_code_verify'), {'code': code})

    def wrong(self, code):
        return '000000' if code != '000000' else '111111'

    def public_user(self, email='member@example.com', **user_kwargs):
        user = User.objects.create_user(email.split('@')[0], email, None, **user_kwargs)
        registration, _token = PublicRegistration.create_for_user(user=user, email=email, activation_mode='auto_login_after_verify')
        registration.activate()
        return user


class EmailCodeRoutingTests(EmailCodeTestBase):
    def test_the_sign_in_card_offers_the_code_as_a_button_and_no_second_sign_up(self):
        self.configure()
        page = self.client.get(reverse('login')).content.decode()
        self.assertRegex(page, r'href="%s" class="[^"]*dlux-social-signin__button--email-code' % re.escape(reverse('email_code_start')))
        self.assertNotIn('dlux-login-signup', page)

    def test_pages_404_while_method_is_link(self):
        self.configure(registration_method='link')
        self.assertEqual(self.client.get(reverse('email_code_start')).status_code, 404)
        self.assertEqual(self.client.post(reverse('email_code_resend')).status_code, 404)

    def test_register_redirects_to_email_code(self):
        self.assertRedirects(self.client.get(reverse('register')), reverse('email_code_start'), fetch_redirect_response=False)

    def test_login_page_links_to_email_code(self):
        html = self.client.get(reverse('login')).content.decode()
        self.assertIn(reverse('email_code_start'), html)

    def test_resend_is_post_only(self):
        self.assertEqual(self.client.get(reverse('email_code_resend')).status_code, 405)

    def test_verify_without_started_flow_goes_back_to_start(self):
        self.assertRedirects(self.client.get(reverse('email_code_verify')), reverse('email_code_start'), fetch_redirect_response=False)


class EmailCodeSignUpTests(EmailCodeTestBase):
    def test_new_email_creates_active_account_and_signs_in(self):
        response = self.start('New@Example.com')
        self.assertRedirects(response, reverse('email_code_verify'), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['new@example.com'])

        response = self.verify(self.last_code())

        self.assertEqual(response.status_code, 302)
        user = User.objects.get(email='new@example.com')
        self.assertTrue(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(str(self.client.session.get('_auth_user_id')), str(user.pk))
        registration = PublicRegistration.objects.get(user=user)
        self.assertEqual(registration.signup_method, 'email_code')
        self.assertEqual(registration.status, 'activated')
        self.assertIsNotNone(registration.verified_at)
        self.assertFalse(registration.token_hash)
        self.assertIsNone(registration.consented_at)
        self.assertEqual(self.activations, [('new@example.com', 'email_code')])

    def test_no_user_is_created_before_the_code_is_verified(self):
        self.start('pending@example.com')
        self.assertFalse(User.objects.filter(email='pending@example.com').exists())

    def test_consent_required_asks_after_the_code_and_records_it(self):
        self.configure(registration_require_consent=True, registration_policy_version='2026-12')
        self.start('agree@example.com')
        response = self.verify(self.last_code())
        self.assertRedirects(response, reverse('email_code_consent'), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(email='agree@example.com').exists())

        refused = self.client.post(reverse('email_code_consent'), {})
        self.assertEqual(refused.status_code, 200)
        self.assertFalse(User.objects.filter(email='agree@example.com').exists())

        accepted = self.client.post(reverse('email_code_consent'), {'consent': 'on'})
        self.assertEqual(accepted.status_code, 302)
        registration = PublicRegistration.objects.get(email='agree@example.com')
        self.assertIsNotNone(registration.consented_at)
        self.assertEqual(registration.consent_policy_version, '2026-12')
        self.assertEqual(self.activations, [('agree@example.com', 'email_code')])

    def test_consent_line_links_policies_or_reads_whole(self):
        self.configure(registration_require_consent=True, terms_url='https://example.com/terms')
        self.start('words@example.com')
        self.verify(self.last_code())
        html = self.client.get(reverse('email_code_consent')).content.decode()
        self.assertIn('href="https://example.com/terms"', html)

        self.configure(registration_require_consent=True, terms_url='')
        html = self.client.get(reverse('email_code_consent')).content.decode()
        self.assertIn('I agree to the terms and privacy policy.', html)

        self.configure(registration_require_consent=True, terms_url='https://example.com/terms', terms_text={'en': 'Our terms'})
        html = self.client.get(reverse('email_code_consent')).content.decode()
        self.assertIn(f'href="{reverse("policy_page", args=["terms"])}"', html)
        self.assertNotIn('https://example.com/terms', html)

    def test_consent_page_needs_a_verified_code(self):
        self.configure(registration_require_consent=True)
        self.start('skip@example.com')
        response = self.client.post(reverse('email_code_consent'), {'consent': 'on'})
        self.assertRedirects(response, reverse('email_code_start'), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(email='skip@example.com').exists())

    def test_consent_step_expires(self):
        self.configure(registration_require_consent=True)
        self.start('late@example.com')
        self.verify(self.last_code())
        with mock.patch('dlux.views.registration.time.time', return_value=time.time() + 11 * 60):
            response = self.client.post(reverse('email_code_consent'), {'consent': 'on'})
        self.assertRedirects(response, reverse('email_code_start'), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(email='late@example.com').exists())

    def test_approval_mode_waits_and_approval_sends_the_signal_once(self):
        self.configure(registration_activation_mode=REGISTRATION_ACTIVATION_PENDING_APPROVAL)
        self.start('wait@example.com')
        response = self.verify(self.last_code())
        self.assertEqual(response.status_code, 200)
        registration = PublicRegistration.objects.get(email='wait@example.com')
        self.assertEqual(registration.status, 'pending_approval')
        self.assertFalse(registration.user.is_active)
        self.assertIsNone(self.client.session.get('_auth_user_id'))
        self.assertEqual(self.activations, [])

        admin = User.objects.create_superuser('admin', 'admin@example.com', 'adminpass123')
        self.client.force_login(admin)
        self.client.post(reverse('approve_registration', args=[registration.pk]))
        self.client.post(reverse('approve_registration', args=[registration.pk]))
        self.assertEqual(self.activations, [('wait@example.com', 'email_code')])


class EmailCodeSignInTests(EmailCodeTestBase):
    def test_existing_public_user_signs_in_without_a_second_signal(self):
        user = self.public_user()
        self.activations.clear()
        self.start('member@example.com')
        response = self.verify(self.last_code())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(str(self.client.session.get('_auth_user_id')), str(user.pk))
        self.assertEqual(self.activations, [])

    def test_user_with_2fa_still_gets_the_second_factor(self):
        user = self.public_user()
        user.profile.is_totp_2fa_enabled = True
        user.profile.totp_secret = 'JBSWY3DPEHPK3PXP'
        user.profile.save()
        self.start('member@example.com')
        response = self.verify(self.last_code())
        self.assertRedirects(response, reverse('verify_otp_login'), fetch_redirect_response=False)
        self.assertIsNone(self.client.session.get('_auth_user_id'))

    def test_pending_link_signup_is_finished_by_the_code(self):
        user = User.objects.create_user('linky', 'linky@example.com', 'Strong-test-pass-123', is_active=False)
        PublicRegistration.create_for_user(user=user, email='linky@example.com', activation_mode='auto_login_after_verify')
        self.start('linky@example.com')
        self.verify(self.last_code())
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(self.activations, [('linky@example.com', 'link')])

    def test_staff_and_internal_accounts_get_no_code(self):
        User.objects.create_user('staffer', 'staff@example.com', 'pass-123-strong', is_staff=True)
        User.objects.create_user('internal', 'internal@example.com', 'pass-123-strong')
        for email in ('staff@example.com', 'internal@example.com'):
            response = self.start(email)
            self.assertRedirects(response, reverse('email_code_verify'), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.verify('123456').status_code, 200)
        self.assertIsNone(self.client.session.get('_auth_user_id'))


class EmailCodeEnumerationTests(EmailCodeTestBase):
    def _answer(self, email):
        self.client = Client()
        start = self.start(email)
        page = self.client.get(reverse('email_code_verify'))
        resend = self.resend()
        return (
            start.status_code,
            start['Location'],
            page.status_code,
            page.content.decode().replace(email, 'EMAIL'),
            resend.status_code,
            resend.content.decode().replace(email, 'EMAIL'),
        )

    def _normalise(self, answer):
        return tuple(_strip_request_tokens(part) if isinstance(part, str) else part for part in answer)

    def test_known_unknown_and_ineligible_emails_get_the_same_answer(self):
        self.public_user('known@example.com')
        User.objects.create_user('staffer', 'staffer@example.com', 'pass-123-strong', is_staff=True)
        answers = {
            email: self._normalise(self._answer(email))
            for email in ('known@example.com', 'unknown@example.com', 'staffer@example.com')
        }
        self.assertEqual(answers['known@example.com'], answers['unknown@example.com'])
        self.assertEqual(answers['known@example.com'], answers['staffer@example.com'])

    def test_honeypot_sends_nothing_and_answers_the_same(self):
        response = self.start('bot@example.com', website='http://spam.example')
        self.assertRedirects(response, reverse('email_code_verify'), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 0)


class EmailCodeLimitsTests(EmailCodeTestBase):
    def test_wrong_tries_follow_the_setting(self):
        self.configure(email_code_max_attempts=2)
        self.start('tries@example.com')
        code = self.last_code()
        self.verify(self.wrong(code))
        self.verify(self.wrong(code))
        response = self.verify(code)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email='tries@example.com').exists())

    def test_code_lifetime_follows_the_setting(self):
        from dlux.views import twofa

        self.configure(email_code_lifetime_minutes=7)
        with mock.patch.object(twofa.cache, 'set', wraps=twofa.cache.set) as cache_set:
            self.start('life@example.com')
        timeouts = [call.kwargs.get('timeout') for call in cache_set.call_args_list if str(call.args[0]).startswith('otp_email-')]
        self.assertEqual(timeouts, [7 * 60])
        self.assertIn('7', mail.outbox[-1].body)

    def test_code_stops_working_after_its_lifetime(self):
        self.configure(email_code_lifetime_minutes=1)
        self.start('expire@example.com')
        code = self.last_code()
        with mock.patch('time.time', return_value=time.time() + 61):
            response = self.verify(code)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email='expire@example.com').exists())

    def test_resend_waits_for_the_cooldown_then_replaces_the_code(self):
        self.configure(email_code_resend_cooldown_seconds=30)
        self.start('again@example.com')
        first = self.last_code()

        response = self.resend()
        self.assertContains(response, 'disabled')
        self.assertEqual(len(mail.outbox), 1)

        with mock.patch('time.time', return_value=time.time() + 31):
            self.resend()
        self.assertEqual(len(mail.outbox), 2)
        second = self.last_code()
        if second != first:
            self.assertEqual(self.verify(first).status_code, 200)
            self.assertFalse(User.objects.filter(email='again@example.com').exists())
        self.assertEqual(self.verify(second).status_code, 302)
        self.assertTrue(User.objects.filter(email='again@example.com').exists())

    def test_email_throttle_stops_sends_to_one_address(self):
        self.configure(registration_throttle_enabled=True, email_code_resend_cooldown_seconds=10)
        now = time.time()
        for step in range(5):
            with mock.patch('time.time', return_value=now + step * 20):
                self.start('flood@example.com')
        self.assertEqual(len(mail.outbox), 3)

    def test_ip_throttle_stops_sends_from_one_address(self):
        self.configure(registration_throttle_enabled=True)
        for index in range(12):
            self.start(f'user{index}@example.com')
        self.assertEqual(len(mail.outbox), 10)

    def test_ip_verify_limit_refuses_even_the_right_code(self):
        self.configure(email_code_max_attempts=10)
        self.start('guess@example.com')
        code = self.last_code()
        with mock.patch('dlux.views.twofa.TWOFA_IP_VERIFY_LIMIT', 2):
            self.verify(self.wrong(code))
            self.verify(self.wrong(code))
            response = self.verify(code)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email='guess@example.com').exists())


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='security@example.com',
)
class RegistrationLinkResendTests(TestCase):
    payload = {
        'email': 'link@example.com',
        'password1': 'Strong-test-pass-123',
        'password2': 'Strong-test-pass-123',
        'website': '',
    }

    def setUp(self):
        cache.clear()
        mail.outbox = []
        s = SystemSettings.load()
        s.is_configured = True
        s.public_registration_enabled = True
        s.registration_throttle_enabled = False
        s.email_code_resend_cooldown_seconds = 30
        s.save()
        cache.clear()

    def post(self, name, data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse(name), data)

    def token(self):
        return re.search(r'/accounts/register/verify/([^/\s]+)/', mail.outbox[-1].body).group(1)

    def test_resend_waits_then_sends_a_new_link_and_retires_the_old(self):
        self.post('register', self.payload)
        old_token = self.token()

        page = self.client.get(reverse('register_sent'))
        self.assertContains(page, reverse('register_resend'))
        self.assertContains(page, 'link@example.com')

        waiting = self.post('register_resend', {'email': 'link@example.com'})
        self.assertContains(waiting, 'disabled')
        self.assertEqual(len(mail.outbox), 1)

        with mock.patch('time.time', return_value=time.time() + 31):
            self.post('register_resend', {'email': 'link@example.com'})
        self.assertEqual(len(mail.outbox), 2)
        new_token = self.token()
        self.assertNotEqual(old_token, new_token)
        self.assertEqual(self.client.get(reverse('register_verify', args=[old_token])).status_code, 400)
        self.assertEqual(self.client.get(reverse('register_verify', args=[new_token])).status_code, 200)

    def test_resend_answers_the_same_for_unknown_and_active_addresses(self):
        User.objects.create_user('active', 'active@example.com', 'pass-123-strong')
        answers = []
        for email in ('nobody@example.com', 'active@example.com'):
            response = self.post('register_resend', {'email': email})
            answers.append((response.status_code, _strip_request_tokens(response.content.decode().replace(email, 'EMAIL'))))
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_is_post_only(self):
        self.assertEqual(self.client.get(reverse('register_resend')).status_code, 405)


class EmailCodeReturnPageTests(EmailCodeTestBase):
    """The code signs the visitor in on the page they came for."""

    PAGE = '/claim/ABC/?step=2'

    def sign_in(self, email, next_url):
        self.start(email, next=next_url)
        return self.verify(self.last_code())

    def test_the_sign_in_page_hands_the_page_to_the_button(self):
        html = self.client.get(reverse('login'), {'next': self.PAGE}).content.decode()
        self.assertIn(f'href="{reverse("email_code_start")}?next=/claim/ABC/%3Fstep%3D2"', html)
        start = self.client.get(reverse('email_code_start'), {'next': self.PAGE}).content.decode()
        self.assertIn(f'name="next" value="{self.PAGE}"', start)
        self.assertIn(f'href="{reverse("login")}?next=/claim/ABC/%3Fstep%3D2"', start)

    def test_a_member_lands_on_it(self):
        self.public_user()
        self.assertRedirects(self.sign_in('member@example.com', self.PAGE), self.PAGE, fetch_redirect_response=False)

    def test_a_new_account_lands_on_it(self):
        self.assertRedirects(self.sign_in('new@example.com', self.PAGE), self.PAGE, fetch_redirect_response=False)

    def test_it_survives_the_consent_step(self):
        self.configure(registration_require_consent=True)
        self.assertRedirects(self.sign_in('new@example.com', self.PAGE), reverse('email_code_consent'), fetch_redirect_response=False)
        done = self.client.post(reverse('email_code_consent'), {'consent': 'on'})
        self.assertRedirects(done, self.PAGE, fetch_redirect_response=False)

    def test_it_survives_two_step_sign_in(self):
        from dlux.views.twofa import PRE_2FA_NEXT_URL_SESSION_KEY

        user = self.public_user()
        user.profile.is_email_2fa_enabled = True
        user.profile.save()
        response = self.sign_in('member@example.com', self.PAGE)
        self.assertRedirects(response, reverse('verify_otp_login'), fetch_redirect_response=False)
        self.assertEqual(self.client.session[PRE_2FA_NEXT_URL_SESSION_KEY], self.PAGE)

    def test_it_survives_another_address_and_a_new_code(self):
        self.start('member@example.com', next=self.PAGE)
        link = f'href="{reverse("email_code_start")}?next=/claim/ABC/%3Fstep%3D2"'
        self.assertIn(link, self.client.get(reverse('email_code_verify')).content.decode())
        self.assertIn(link, self.resend().content.decode())

    def test_the_sign_up_address_passes_it_on(self):
        response = self.client.get(reverse('register'), {'next': self.PAGE})
        self.assertRedirects(response, f'{reverse("email_code_start")}?next=%2Fclaim%2FABC%2F%3Fstep%3D2', fetch_redirect_response=False)

    def test_another_site_is_never_the_return_page(self):
        self.public_user()
        for value in ('https://evil.example/', '//evil.example/', '/\\evil.example', 'javascript:alert(1)'):
            with self.subTest(value=value):
                cache.clear()
                self.assertNotIn('name="next"', self.client.get(reverse('email_code_start'), {'next': value}).content.decode())
                response = self.sign_in('member@example.com', value)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response['Location'].startswith('/') and 'evil' not in response['Location'], response['Location'])
                self.client.logout()

    def test_an_earlier_page_is_not_reused(self):
        self.public_user()
        self.start('member@example.com', next=self.PAGE)
        cache.clear()
        response = self.sign_in('member@example.com', '')
        self.assertNotIn('/claim/', response['Location'])
