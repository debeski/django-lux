from dlux.tests.harness import setup_test_environment

setup_test_environment()

import hashlib
import re
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail, signing
from django.core.cache import cache
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

import dlux
from dlux.auth import captcha
from dlux.models import ActivityLog, SystemSettings
from dlux.system.defaults import default_auth_config, default_log_config
from dlux.system.normalizers import normalize_auth_config


User = get_user_model()
SMALL = 2000


def solve(page):
    """The answer the page's script would find, read from the rendered challenge."""
    html = page.content.decode() if hasattr(page, 'content') else page
    box = re.search(r'data-dlux-captcha\s+data-salt="([^"]+)" data-challenge="([0-9a-f]{64})" data-max="(\d+)"', html)
    assert box, 'no captcha on the page'
    salt, challenge, maximum = box.group(1), box.group(2), int(box.group(3))
    token = re.search(r'name="dlux_captcha_token" value="([^"]+)"', html).group(1)
    for number in range(maximum):
        if hashlib.sha256(f'{salt}{number}'.encode()).hexdigest() == challenge:
            return {'dlux_captcha_token': token, 'dlux_captcha_answer': str(number)}
    raise AssertionError('no answer below the maximum')


class CaptchaTestBase(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.client = Client()
        patcher = mock.patch.object(captcha, 'MAX_NUMBER', SMALL)
        patcher.start()
        self.addCleanup(patcher.stop)

    def configure(self, captcha_on=True, **values):
        s = SystemSettings.load()
        s.is_configured = True
        auth = dict(s.auth_config or {})
        auth['captcha_enabled'] = captcha_on
        auth['forgot_password_enabled'] = True
        s.auth_config = auth
        for key, value in values.items():
            setattr(s, key, value)
        s.save()
        cache.clear()


class ChallengeTests(CaptchaTestBase):
    def setUp(self):
        super().setUp()
        self.factory = RequestFactory()

    def post(self, data):
        return self.factory.post('/accounts/register/', data, REMOTE_ADDR='203.0.113.9')

    def answer(self, purpose=captcha.PURPOSE_REGISTER):
        made = captcha.issue_challenge(purpose)
        for number in range(made['max_number']):
            if hashlib.sha256(f"{made['salt']}{number}".encode()).hexdigest() == made['challenge']:
                return {'dlux_captcha_token': made['token'], 'dlux_captcha_answer': str(number)}
        raise AssertionError('unsolvable')

    def test_a_right_answer_passes_once(self):
        data = self.answer()
        self.assertTrue(captcha.verify(self.post(data), captcha.PURPOSE_REGISTER))
        self.assertFalse(captcha.verify(self.post(data), captcha.PURPOSE_REGISTER))

    def test_wrong_answers_are_refused(self):
        data = self.answer()
        wrong = str((int(data['dlux_captcha_answer']) + 1) % SMALL)
        for answer in (wrong, '', 'abc', '-1', str(SMALL), '1' * 12, '²', '1²', '①'):
            self.assertFalse(captcha.verify(self.post({**data, 'dlux_captcha_answer': answer}), captcha.PURPOSE_REGISTER), answer)
        self.assertTrue(captcha.verify(self.post(data), captcha.PURPOSE_REGISTER))

    def test_a_challenge_works_only_for_its_own_form(self):
        data = self.answer(captcha.PURPOSE_REGISTER)
        self.assertFalse(captcha.verify(self.post(data), captcha.PURPOSE_PASSWORD_RESET))

    def test_a_changed_or_unsigned_token_is_refused(self):
        data = self.answer()
        payload = signing.loads(data['dlux_captcha_token'], salt=captcha.SIGNING_SALT)
        payload['m'] = 10 ** 9
        forged = signing.dumps(payload, salt='another salt')
        self.assertFalse(captcha.verify(self.post({**data, 'dlux_captcha_token': forged}), captcha.PURPOSE_REGISTER))
        self.assertFalse(captcha.verify(self.post({**data, 'dlux_captcha_token': data['dlux_captcha_token'][:-2]}), captcha.PURPOSE_REGISTER))

    def test_an_old_challenge_is_refused(self):
        data = self.answer()
        later = signing.time.time() + captcha.LIFETIME_SECONDS + 5
        with mock.patch('django.core.signing.time.time', return_value=later):
            self.assertFalse(captcha.verify(self.post(data), captcha.PURPOSE_REGISTER))

    def test_a_cache_outage_never_lets_an_answer_through(self):
        from dlux.resilient_cache import CacheUnavailable
        data = self.answer()
        with mock.patch.object(captcha.cache, 'add', side_effect=CacheUnavailable('down')):
            with self.assertRaises(CacheUnavailable):
                captcha.verify(self.post(data), captcha.PURPOSE_REGISTER)

    def test_refusals_are_logged_once_per_address_and_window(self):
        for _ in range(3):
            captcha.verify(self.post({}), captcha.PURPOSE_REGISTER)
        self.assertEqual(ActivityLog.objects.filter(action='CAPTCHA_FAILED').count(), 1)

    def test_salt_and_number_fit_one_hash_block(self):
        made = captcha.issue_challenge(captcha.PURPOSE_LOGIN)
        self.assertLessEqual(len(made['salt']) + len(str(captcha.MAX_NUMBER)), 55)

    def test_unknown_purposes_are_rejected(self):
        with self.assertRaises(ValueError):
            captcha.issue_challenge('anything')


class SettingTests(SimpleTestCase):
    def test_off_by_default_and_normalized(self):
        self.assertIs(default_auth_config()['captcha_enabled'], False)
        self.assertIs(normalize_auth_config({})['captcha_enabled'], False)
        self.assertIs(normalize_auth_config({'captcha_enabled': 'true'})['captcha_enabled'], True)

    def test_the_help_text_states_when_sign_in_asks(self):
        from dlux.translations.strings import DLUX_STRINGS

        self.assertEqual((captcha.LOGIN_FAILURES_BEFORE_CAPTCHA, captcha.LOGIN_FAILURE_WINDOW_SECONDS), (2, 15 * 60))
        self.assertIn('two wrong passwords within 15 minutes', DLUX_STRINGS['en']['help_sys_captcha_enabled'])
        self.assertIn('مرتين خلال 15 دقيقة', DLUX_STRINGS['ar']['help_sys_captcha_enabled'])

    def test_refusals_are_an_audit_event(self):
        self.assertTrue(default_log_config()['audit']['events']['captcha_failed'])


@override_settings(
    DEBUG=True,
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    DEFAULT_FROM_EMAIL='security@example.com',
)
class FormTests(CaptchaTestBase):
    def link_signup(self):
        self.configure(public_registration_enabled=True, registration_throttle_enabled=False, registration_method='link')

    def code_signup(self):
        self.configure(public_registration_enabled=True, registration_throttle_enabled=False, registration_method='email_code')

    def registration(self, email='new@example.com'):
        return {
            'email': email, 'password1': 'Strong-test-pass-123', 'password2': 'Strong-test-pass-123',
            'first_name': 'New', 'last_name': 'User', 'website': '',
        }

    def post(self, name, data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse(name), data)

    def test_off_shows_nothing_and_asks_nothing(self):
        self.configure(captcha_on=False, public_registration_enabled=True, registration_throttle_enabled=False, registration_method='link')
        self.assertNotContains(self.client.get(reverse('register')), 'data-dlux-captcha')
        self.assertNotContains(self.client.get(reverse('password_reset')), 'data-dlux-captcha')
        self.assertRedirects(self.post('register', self.registration()), reverse('register_sent'), fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(email='new@example.com').exists())

    def test_signup_needs_an_answer(self):
        self.link_signup()
        page = self.client.get(reverse('register'))
        self.assertContains(page, 'data-dlux-captcha')
        self.assertContains(page, 'dlux/auth/js/captcha')
        refused = self.post('register', self.registration())
        self.assertEqual(refused.status_code, 400)
        self.assertContains(refused, 'could not be checked', status_code=400)
        self.assertContains(refused, 'value="new@example.com"', status_code=400)
        self.assertFalse(User.objects.filter(email='new@example.com').exists())
        self.assertEqual(mail.outbox, [])
        sent = self.post('register', {**self.registration(), **solve(refused)})
        self.assertRedirects(sent, reverse('register_sent'), fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(email='new@example.com').exists())
        self.assertEqual(len(mail.outbox), 1)

    def test_link_resend_needs_an_answer(self):
        self.link_signup()
        page = self.client.get(reverse('register_sent'))
        self.assertContains(page, 'data-dlux-captcha')
        refused = self.post('register_resend', {'email': 'new@example.com', 'website': ''})
        self.assertEqual(refused.status_code, 400)
        self.assertContains(refused, 'could not be checked', status_code=400)

    def test_emailed_code_needs_an_answer(self):
        self.code_signup()
        page = self.client.get(reverse('email_code_start'))
        refused = self.post('email_code_start', {'email': 'new@example.com', 'website': ''})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(mail.outbox, [])
        sent = self.post('email_code_start', {'email': 'new@example.com', 'website': '', **solve(page)})
        self.assertRedirects(sent, reverse('email_code_verify'), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        verify_page = self.client.get(reverse('email_code_verify'))
        self.assertContains(verify_page, 'data-dlux-captcha')
        refused = self.post('email_code_resend', {})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(len(mail.outbox), 1)

    def test_the_trap_field_still_answers_like_a_sent_code(self):
        self.code_signup()
        sent = self.post('email_code_start', {'email': 'bot@example.com', 'website': 'http://spam.example'})
        self.assertRedirects(sent, reverse('email_code_verify'), fetch_redirect_response=False)
        self.assertEqual(mail.outbox, [])

    def test_password_reset_needs_an_answer(self):
        self.configure()
        User.objects.create_user('joe', 'joe@example.com', 'pw12345!')
        page = self.client.get(reverse('password_reset'))
        refused = self.post('password_reset', {'email': 'joe@example.com'})
        self.assertEqual(refused.status_code, 400)
        self.assertContains(refused, 'could not be checked', status_code=400)
        self.assertEqual(mail.outbox, [])
        sent = self.post('password_reset', {'email': 'joe@example.com', **solve(page)})
        self.assertRedirects(sent, reverse('password_reset_done'), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)


@override_settings(DEBUG=True)
class SignInTests(CaptchaTestBase):
    def setUp(self):
        super().setUp()
        self.configure()
        self.user = User.objects.create_user('joe', 'joe@example.com', 'pw12345!')

    def fail(self):
        return self.client.post(reverse('login'), {'username': 'joe', 'password': 'wrong'})

    def test_first_attempts_need_no_check(self):
        self.assertNotContains(self.client.get(reverse('login')), 'data-dlux-captcha')
        self.assertNotContains(self.fail(), 'data-dlux-captcha')

    def test_after_failed_passwords_sign_in_asks_for_the_check(self):
        self.fail()
        page = self.fail()
        self.assertContains(page, 'data-dlux-captcha')
        self.assertContains(self.client.get(reverse('login')), 'data-dlux-captcha')
        refused = self.client.post(reverse('login'), {'username': 'joe', 'password': 'pw12345!'})
        self.assertEqual(refused.status_code, 400)
        self.assertNotIn('_auth_user_id', self.client.session)
        signed_in = self.client.post(reverse('login'), {'username': 'joe', 'password': 'pw12345!', **solve(refused)})
        self.assertEqual(signed_in.status_code, 302)
        self.assertEqual(self.client.session.get('_auth_user_id'), str(self.user.pk))

    def test_a_refused_check_is_not_a_password_attempt(self):
        from dlux.auth import login_throttle
        self.fail()
        self.fail()
        before = cache.get(f'{login_throttle.CACHE_PREFIX}user:joe')
        for _ in range(5):
            self.assertEqual(self.client.post(reverse('login'), {'username': 'joe', 'password': 'wrong'}).status_code, 400)
        self.assertEqual(cache.get(f'{login_throttle.CACHE_PREFIX}user:joe'), before)

    def test_failures_for_one_username_reach_other_addresses(self):
        self.fail()
        self.fail()
        other = Client(REMOTE_ADDR='198.51.100.7')
        self.assertNotContains(other.get(reverse('login')), 'data-dlux-captcha')
        refused = other.post(reverse('login'), {'username': 'joe', 'password': 'pw12345!'})
        self.assertEqual(refused.status_code, 400)
        self.assertContains(refused, 'data-dlux-captcha', status_code=400)

    def test_off_never_asks(self):
        self.configure(captcha_on=False)
        for _ in range(3):
            self.fail()
        self.assertNotContains(self.client.get(reverse('login')), 'data-dlux-captcha')
        self.assertEqual(self.client.post(reverse('login'), {'username': 'joe', 'password': 'pw12345!'}).status_code, 302)


class AssetTests(SimpleTestCase):
    root = Path(dlux.__file__).resolve().parent

    def test_the_script_has_no_dynamic_code(self):
        script = (self.root / 'static/dlux/auth/js/captcha.js').read_text(encoding='utf-8')
        self.assertNotRegex(script, r'\beval\s*\(|new Function|setTimeout\(\s*["\']|innerHTML')

    def test_every_protected_template_includes_the_box(self):
        for name in ('login', 'register', 'register_sent', 'email_code_start', 'email_code_verify', 'password_reset_form'):
            text = (self.root / f'templates/registration/{name}.html').read_text(encoding='utf-8')
            self.assertIn("{% include 'registration/_captcha.html' %}", text, name)
