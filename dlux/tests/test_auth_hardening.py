"""Break-it round 2 sign-in and user-management findings (R2-007 … R2-101).

Each test names the finding it guards. They fail on the code the findings were
written against and pass with the fixes.
"""
import json
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db import OperationalError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from dlux.links import profile_address
from dlux.models import Scope, SystemSettings
from dlux.translations import get_strings

User = get_user_model()

LOCKOUT_CONFIG = {
    'auth_config': {
        'login_lockout_enabled': True,
        'login_lockout_threshold': 5,
        'login_lockout_window_minutes': 15,
        'login_lockout_duration_minutes': 15,
    },
}


def _activity_log():
    from django.apps import apps
    return apps.get_model('dlux', 'ActivityLog')


def _grant(user, *tokens):
    for token in tokens:
        app_label, codename = token.split('.', 1)
        user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=codename)
        )


def _fresh():
    cache.clear()
    settings_row = SystemSettings.load()
    settings_row.is_configured = True
    settings_row.save()
    cache.clear()


class TwoFactorFailureTests(TestCase):
    """R2-007 / R2-033: a wrong code is counted, audited, and never a 500."""

    def setUp(self):
        _fresh()
        self.user = User.objects.create_user('totpuser', 'totp@example.com', 'totppass12345')
        self.client = Client(raise_request_exception=True)

    def _prime(self, client=None):
        client = client or self.client
        session = client.session
        session['pre_2fa_user_id'] = self.user.pk
        session['pre_2fa_method'] = 'totp'
        session['pre_2fa_started_at'] = time.time()
        session.save()

    def _enable_totp(self):
        import pyotp
        from dlux.utils import set_profile_totp_state
        secret = pyotp.random_base32()
        set_profile_totp_state(self.user.profile, raw_secret=secret, enabled=True)
        self.user.profile.refresh_from_db()
        return pyotp.TOTP(secret)

    def test_wrong_code_is_counted_and_audited_for_an_anonymous_challenge(self):
        self._enable_totp()
        self._prime()
        response = self.client.post(
            reverse('verify_otp_login'), {'otp_code': '000000', 'method': 'totp'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['status'], 'error')
        self.assertEqual(cache.get('dlux:2fa:verify:ip:127.0.0.1:login'), 1)
        self.assertEqual(cache.get(f'dlux:2fa:verify:user:{self.user.pk}'), 1)
        row = _activity_log().objects.get(action='2FA_FAILED')
        self.assertIsNone(row.created_by)
        self.assertEqual(row.details.get('user_id'), self.user.pk)

    def test_challenge_ends_after_five_wrong_codes(self):
        totp = self._enable_totp()
        self._prime()
        for _ in range(4):
            response = self.client.post(reverse('verify_otp_login'), {'otp_code': '000000', 'method': 'totp'})
            self.assertEqual(response.status_code, 200)
        response = self.client.post(reverse('verify_otp_login'), {'otp_code': '000000', 'method': 'totp'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('login'))
        # The challenge is gone: even the right code no longer signs in.
        response = self.client.post(reverse('verify_otp_login'), {'otp_code': totp.now(), 'method': 'totp'})
        self.assertEqual(response.url, reverse('login'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_account_cap_holds_across_fresh_challenges(self):
        totp = self._enable_totp()
        for _ in range(3):
            client = Client()
            self._prime(client)
            for _ in range(4):
                client.post(reverse('verify_otp_login'), {'otp_code': '000000', 'method': 'totp'})
        client = Client()
        self._prime(client)
        response = client.post(
            reverse('verify_otp_login'), {'otp_code': totp.now(), 'method': 'totp'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 429)
        self.assertNotIn('_auth_user_id', client.session)

    def test_posted_intent_cannot_open_a_fresh_ip_counter(self):
        self._enable_totp()
        self._prime()
        cache.set('dlux:2fa:verify:ip:127.0.0.1:login', 20, timeout=600)
        response = self.client.post(
            reverse('verify_otp_login'),
            {'otp_code': '000000', 'method': 'totp', 'intent': 'login-rotated-1'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 429)

    def test_wrong_email_code_is_counted(self):
        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save(update_fields=['is_email_2fa_enabled'])
        self._prime()
        session = self.client.session
        session['pre_2fa_method'] = 'email'
        session.save()
        from django.contrib.auth.hashers import make_password
        cache.set(f'otp_{self.user.pk}_login', {'code_hash': make_password('123456'), 'attempts': 0}, timeout=300)
        response = self.client.post(reverse('verify_otp_login'), {'otp_code': '000000', 'method': 'email'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(cache.get('dlux:2fa:verify:ip:127.0.0.1:login'), 1)
        self.assertTrue(_activity_log().objects.filter(action='2FA_FAILED').exists())

    def test_email_code_attempts_are_reserved_before_comparing(self):
        from django.contrib.auth.hashers import make_password
        from dlux.views.twofa import verify_otp_logic
        cache.set(f'otp_{self.user.pk}_login', {'code_hash': make_password('123456'), 'attempts': 0}, timeout=300)
        # Three attempts already reserved by parallel requests: the code is spent.
        cache.set(f'otp_attempts_{self.user.pk}_login', 3, timeout=300)
        self.assertEqual(verify_otp_logic(self.user, '123456', 'login'), (False, '2fa_invalid_code'))


class TotpSeedAndReplayTests(TestCase):
    """R2-035: the live seed is not handed out again and a code works once."""

    def setUp(self):
        _fresh()
        import pyotp
        from dlux.utils import set_profile_totp_state
        self.user = User.objects.create_user('seeduser', 'seed@example.com', 'seedpass12345')
        self.secret = pyotp.random_base32()
        set_profile_totp_state(self.user.profile, raw_secret=self.secret, enabled=True)
        self.totp = pyotp.TOTP(self.secret)

    def test_setup_refuses_when_totp_is_enabled(self):
        client = Client()
        client.force_login(self.user)
        response = client.post(reverse('setup_totp'), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 409)
        self.assertNotIn(self.secret, response.content.decode())

    def test_a_key_that_was_never_confirmed_signs_nobody_in(self):
        from dlux.utils import set_profile_totp_state
        profile = self.user.profile
        profile.is_email_2fa_enabled = True
        profile.save()
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                set_profile_totp_state(profile, enabled=enabled)
                client = Client()
                session = client.session
                session['pre_2fa_user_id'] = self.user.pk
                session['pre_2fa_method'] = 'email'
                session['pre_2fa_started_at'] = time.time()
                session.save()
                client.post(reverse('verify_otp_login'), {'otp_code': self.totp.now(), 'method': 'totp'})
                self.assertEqual('_auth_user_id' in client.session, enabled)

    def test_every_setup_draws_a_new_key(self):
        import pyotp
        from dlux.utils import set_profile_totp_state
        set_profile_totp_state(self.user.profile, enabled=False)
        client = Client()
        client.force_login(self.user)
        ajax = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        first, second = (client.post(reverse('setup_totp'), **ajax).json()['secret'] for _ in range(2))
        self.assertEqual(len({self.secret, first, second}), 3)
        for secret, accepted in ((self.secret, False), (first, False), (second, True)):
            client.post(reverse('verify_otp_enable'),
                        {'otp_code': pyotp.TOTP(secret).now(), 'intent': 'enable_totp'}, **ajax)
            self.user.profile.refresh_from_db()
            self.assertEqual(self.user.profile.is_totp_2fa_enabled, accepted)

    def test_two_setups_at_once_never_turn_on_a_key_nobody_confirmed(self):
        from dlux.utils import get_profile_totp_secret, set_profile_totp_state
        from dlux.views import twofa
        profile = self.user.profile
        ajax = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        client = Client()
        client.force_login(self.user)

        def confirm():
            return client.post(reverse('verify_otp_enable'),
                               {'otp_code': self.totp.now(), 'intent': 'enable_totp'}, **ajax)

        def meanwhile(name, act):
            """Runs ``act`` right after the view called ``twofa.<name>``."""
            real, waiting = getattr(twofa, name), [act]

            def call(*args, **kwargs):
                result = real(*args, **kwargs)
                while waiting:
                    waiting.pop()()
                return result
            return patch.object(twofa, name, call)

        set_profile_totp_state(profile, enabled=False)
        with meanwhile('_verify_totp_code', lambda: client.post(reverse('setup_totp'), **ajax)):
            self.assertNotEqual(confirm().json()['status'], 'success')
        profile.refresh_from_db()
        self.assertFalse(profile.is_totp_2fa_enabled)

        cache.clear()
        set_profile_totp_state(profile, raw_secret=self.secret)
        real = twofa.set_profile_totp_state

        def confirmed_first(*args, **kwargs):
            if 'raw_secret' in kwargs:
                self.assertEqual(confirm().json()['status'], 'success')
            return real(*args, **kwargs)

        with patch.object(twofa, 'set_profile_totp_state', confirmed_first):
            self.assertEqual(client.post(reverse('setup_totp'), **ajax).status_code, 409)
        profile.refresh_from_db()
        self.assertTrue(profile.is_totp_2fa_enabled)
        self.assertEqual(get_profile_totp_secret(profile), self.secret)

    def test_a_code_signs_in_only_once(self):
        code = self.totp.now()
        results = []
        for _ in range(2):
            client = Client()
            session = client.session
            session['pre_2fa_user_id'] = self.user.pk
            session['pre_2fa_method'] = 'totp'
            session['pre_2fa_started_at'] = time.time()
            session.save()
            client.post(reverse('verify_otp_login'), {'otp_code': code, 'method': 'totp'})
            results.append('_auth_user_id' in client.session)
        self.assertEqual(results, [True, False])


@override_settings(DLUX_CONFIG=LOCKOUT_CONFIG)
class LoginLockoutTests(TestCase):
    """R2-008 / R2-088 / R2-033."""

    def setUp(self):
        _fresh()
        self.user = User.objects.create_user('u_noperm', 'noperm@example.com', 'rightpass12345')

    def _post(self, username, password, ip='10.0.0.1'):
        return Client().post(reverse('login'), {'username': username, 'password': password}, REMOTE_ADDR=ip)

    def _lock(self):
        for n in range(5):
            # A new address each time, so only the username counter can lock.
            self._post('u_noperm', 'wrong', ip=f'10.1.0.{n + 1}')

    def test_nfkc_spellings_share_the_lock(self):
        self._lock()
        for spelling in ('u_noperm', 'ｕ_noperm', 'ｕ＿ｎｏｐｅｒｍ', 'U_NOPERM'):
            with self.subTest(spelling=spelling):
                response = self._post(spelling, 'rightpass12345', ip='10.2.0.1')
                self.assertEqual(response.status_code, 429)

    def test_email_spelling_shares_the_lock_when_email_sign_in_is_on(self):
        self._lock()
        with patch('dlux.auth.registration.public_registration_config', return_value={'enabled': True}):
            response = self._post('NoPerm@example.com', 'rightpass12345', ip='10.2.0.2')
        self.assertEqual(response.status_code, 429)

    def test_reservations_count_before_the_password_check(self):
        from dlux.auth.login_throttle import reserve_login_attempt
        factory = RequestFactory()
        # Six requests in flight, none finished: the sixth is refused up front.
        results = [reserve_login_attempt(factory.post('/accounts/login/', REMOTE_ADDR=f'10.3.0.{n}'), 'u_noperm')
                   for n in range(6)]
        self.assertEqual(results[:5], [0] * 5)
        self.assertGreater(results[5], 0)

    def test_parallel_burst_gets_at_most_threshold_password_checks(self):
        from dlux.auth import login_throttle
        factory = RequestFactory()
        allowed = []
        barrier = threading.Barrier(20)

        def attempt(n):
            barrier.wait()
            request = factory.post('/accounts/login/', REMOTE_ADDR=f'10.4.0.{n}')
            if login_throttle.reserve_login_attempt(request, 'u_noperm') == 0:
                allowed.append(n)

        threads = [threading.Thread(target=attempt, args=(n,)) for n in range(20)]
        # Threads cannot share the test database; the policy values are fixed here.
        with patch.object(login_throttle, '_enabled', return_value=True), \
             patch.object(login_throttle, '_max_attempts', return_value=5), \
             patch.object(login_throttle, '_window_seconds', return_value=900), \
             patch.object(login_throttle, '_lockout_seconds', return_value=900), \
             patch.object(login_throttle, '_client_ip', side_effect=lambda request: request.META['REMOTE_ADDR']):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(len(allowed), 5)

    def test_an_attempt_in_flight_when_the_lock_arms_is_refused(self):
        from dlux.auth import login_throttle
        # Arming the lock put the counter back one below the threshold; this
        # attempt passed the lock check before that and reserves only now.
        cache.set(login_throttle.LOCK_PREFIX + 'user:u_noperm', time.time() + 900, 900)
        cache.set(login_throttle.CACHE_PREFIX + 'user:u_noperm', 4, 900)
        request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.3.1.1')
        self.assertGreater(login_throttle.reserve_login_attempt(request, 'u_noperm'), 0)

    def test_every_parallel_burst_from_one_address_arms_both_locks_and_alerts_once(self):
        from dlux.auth import login_throttle
        factory = RequestFactory()
        alerts = []
        checked = []
        increment = login_throttle._increment

        def increment_over_the_network(key, window):
            # A shared cache answers over the network; the pause lets the
            # threads interleave between the address and username counters.
            count = increment(key, window)
            time.sleep(0.002)
            return count

        def attempt(barrier):
            barrier.wait()
            request = factory.post('/accounts/login/', REMOTE_ADDR='10.4.1.1')
            if login_throttle.reserve_login_attempt(request, 'u_noperm') == 0:
                checked.append(1)
                login_throttle.register_failed_login(request, 'u_noperm')

        # Threads cannot share the test database; the policy values are fixed here.
        with patch.object(login_throttle, '_enabled', return_value=True), \
             patch.object(login_throttle, '_max_attempts', return_value=5), \
             patch.object(login_throttle, '_window_seconds', return_value=900), \
             patch.object(login_throttle, '_lockout_seconds', return_value=900), \
             patch.object(login_throttle, '_client_ip', side_effect=lambda request: request.META['REMOTE_ADDR']), \
             patch.object(login_throttle, '_increment', side_effect=increment_over_the_network), \
             patch.object(login_throttle, '_log_failed_login'), \
             patch.object(login_throttle, '_alert_account', side_effect=alerts.append):
            for burst in range(20):
                cache.clear()
                alerts.clear()
                checked.clear()
                barrier = threading.Barrier(24)
                threads = [threading.Thread(target=attempt, args=(barrier,)) for _ in range(24)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                with self.subTest(burst=burst):
                    self.assertTrue(cache.get(login_throttle.LOCK_PREFIX + 'user:u_noperm'))
                    self.assertTrue(cache.get(login_throttle.LOCK_PREFIX + 'ip:10.4.1.1'))
                    self.assertEqual(alerts, ['u_noperm'])
                    self.assertLessEqual(len(checked), 5)

    def test_many_right_passwords_at_once_from_one_address_are_not_told_a_time(self):
        """The guard against guessing stays as it is: no more passwords are checked, and a real lock takes its whole time."""
        from dlux.auth import login_throttle

        requests = [RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.0.1') for _ in range(7)]
        answers = [login_throttle.reserve_login_attempt(request, f'person{n}') for n, request in enumerate(requests)]
        self.assertEqual(answers[:5], [0] * 5)
        self.assertTrue(all(answers[5:]))
        self.assertEqual([login_throttle.waits_for_others(request) for request in requests], [False] * 5 + [True] * 2)
        page = self._post('u_noperm', 'rightpass12345', ip='10.5.0.1')
        self.assertEqual(page.status_code, 429)
        self.assertContains(page, get_strings()['login_busy'], status_code=429)
        self.assertNotContains(page, 'data-dlux-lockout-remaining', status_code=429)
        self.assertNotContains(page, 'aria-disabled="true"', status_code=429)
        self.assertContains(page, 'data-dlux-signin-busy="10"', status_code=429)
        login_throttle.clear_failed_logins(requests[0], 'person0')
        self.assertEqual(login_throttle.reserve_login_attempt(requests[5], 'person5'), 0)

        cache.clear()
        guesses = [RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.0.2') for _ in range(20)]
        checked = [request for request in guesses if not login_throttle.reserve_login_attempt(request, 'u_noperm')]
        self.assertEqual(len(checked), 5)
        for request in checked:
            login_throttle.register_failed_login(request, 'u_noperm')
        self.assertGreater(login_throttle.login_lockout_remaining(guesses[0], 'u_noperm'), 14 * 60)
        self.assertGreater(login_throttle.reserve_login_attempt(guesses[0], 'u_noperm'), 14 * 60)
        self.assertFalse(login_throttle.waits_for_others(guesses[0]))

    def _signs_in_when_told(self, clock, ip='10.0.0.1'):
        """Do what the page says until it lets the right password in. Returns the times it named."""
        told = []
        for _ in range(100):
            page = self._post('u_noperm', 'rightpass12345', ip=ip)
            if page.status_code == 302:
                return told
            told.append(page.context.get('lockout_remaining') or 0)
            # Without a time people simply try again.
            clock[0] += told[-1] or 7
        self.fail(f'The right password is refused for ever; the page said {told[:5]}.')

    def test_attempts_that_ended_in_an_error_keep_nobody_out_for_longer_than_the_page_says(self):
        clock = [time.time()]
        with patch('time.time', lambda: clock[0]):
            for pause in (0, 10, 60, 600):
                with self.subTest(pause=pause):
                    _fresh()
                    start = clock[0]
                    with patch('dlux.views.users.DluxAuthenticationForm.clean', side_effect=OperationalError('closed')):
                        for n in range(5):
                            Client(raise_request_exception=False).post(
                                reverse('login'), {'username': f'person{n}', 'password': 'x'}, REMOTE_ADDR='10.0.0.1')
                    clock[0] += pause
                    told = [seconds for seconds in self._signs_in_when_told(clock) if seconds]
                    self.assertLessEqual(len(told), 2, told)
                    self.assertLess(clock[0] - start, 2 * 900 + 60)
                    if pause >= 60:
                        self.assertEqual(len(told), 1)
                        self.assertAlmostEqual(told[0], 900 - pause, delta=2)

    def test_a_clock_that_goes_back_does_not_lengthen_the_moment_without_a_time(self):
        from dlux.auth import login_throttle

        clock = [time.time()]
        with patch('time.time', lambda: clock[0]):
            request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.0.9')
            for n in range(5):
                login_throttle.reserve_login_attempt(request, f'person{n}')
            clock[0] -= 3600
            self.assertGreater(login_throttle.reserve_login_attempt(request, 'person9'), 0)
            self.assertFalse(login_throttle.waits_for_others(request))

    def test_fewer_attempts_allowed_than_somebody_has_used(self):
        row = SystemSettings.load()
        clock = [time.time()]
        with patch('time.time', lambda: clock[0]):
            for failures in (4, 5):
                with self.subTest(failures=failures):
                    row.login_lockout_threshold = 5
                    row.save()
                    _fresh()
                    for _ in range(failures):
                        self._post('u_noperm', 'wrong')
                    row.login_lockout_threshold = 3
                    row.save()
                    clock[0] += 60
                    self.assertEqual(len(self._signs_in_when_told(clock)), 1)

    def test_a_named_time_is_the_longer_one_of_the_address_and_the_username(self):
        from dlux.auth import login_throttle

        clock = [time.time()]
        with patch('time.time', lambda: clock[0]), patch.object(login_throttle, '_window_seconds', return_value=3600):
            with patch('dlux.views.users.DluxAuthenticationForm.clean', side_effect=OperationalError('closed')):
                for n in range(5):
                    Client(raise_request_exception=False).post(
                        reverse('login'), {'username': f'person{n}', 'password': 'x'}, REMOTE_ADDR='10.0.0.1')
            clock[0] += 60
            self._lock()
            told = self._signs_in_when_told(clock)
        self.assertEqual(len(told), 1)
        self.assertGreater(told[0], 3500)

    def test_who_goes_on_trying_gets_no_more_passwords_checked_in_a_window(self):
        """Attempts that neither fail nor sign in lock nothing, and leave as few places as they always did."""
        from dlux.auth import login_throttle

        clock = [time.time()]
        checked = []
        with patch('time.time', lambda: clock[0]):
            start = clock[0]
            while clock[0] < start + 3 * 900 - 60:
                request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.0.3')
                if not login_throttle.reserve_login_attempt(request, 'u_noperm'):
                    checked.append(clock[0])
                clock[0] += 5
        self.assertGreater(len(checked), 5)
        for first, sixth in zip(checked, checked[5:]):
            self.assertGreaterEqual(sixth - first, 900)

    def test_the_end_of_an_earlier_counter_says_nothing_about_this_one(self):
        """A burst may find the counter full before one of those that filled it has noted its end."""
        from dlux.auth import login_throttle

        clock = [time.time()]
        key = login_throttle.CACHE_PREFIX + 'ip:10.5.4.1'
        request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.4.1')
        with patch('time.time', lambda: clock[0]):
            for times in (None, (clock[0] - 901, clock[0] - 1)):
                cache.set(key, 7, 900)
                cache.set(login_throttle.TIMES_PREFIX + 'ip:10.5.4.1', times, 900)
                with self.subTest(times=times):
                    self.assertGreaterEqual(login_throttle.reserve_login_attempt(request, ''), 900)
                    self.assertTrue(login_throttle.waits_for_others(request))
                    clock[0] += 899
                    self.assertTrue(cache.get(key))

    def test_a_cache_in_files_keeps_to_the_time_too(self):
        from django.core.cache.backends.filebased import FileBasedCache

        from dlux.auth import login_throttle

        clock = [time.time()]
        with tempfile.TemporaryDirectory() as folder, patch('time.time', lambda: clock[0]), patch.multiple(
                login_throttle, cache=(files := FileBasedCache(folder, {})), caches={'default': files}):
            start = clock[0]
            checked = []
            while clock[0] < start + 1200:
                request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.0.4')
                if not login_throttle.reserve_login_attempt(request, ''):
                    checked.append(clock[0] - start)
                clock[0] += 9.5
        self.assertEqual(checked[:5], [0, 9.5, 19, 28.5, 38])
        self.assertTrue(937 <= checked[5] <= 948, checked)

    def test_an_attempt_that_takes_the_last_place_of_a_counter_is_told_the_lock_it_armed(self):
        from dlux.auth import login_throttle

        cache.set(login_throttle.CACHE_PREFIX + 'ip:10.5.1.1', 5, 900)
        cache.set(login_throttle.CACHE_PREFIX + 'user:u_noperm', 4, 900)
        request = RequestFactory().post('/accounts/login/', REMOTE_ADDR='10.5.1.1')
        self.assertGreater(login_throttle.reserve_login_attempt(request, 'u_noperm'), 14 * 60)

    def test_a_counter_cleared_while_an_attempt_is_counted(self):
        from dlux.auth import login_throttle

        key = login_throttle.CACHE_PREFIX + 'ip:10.5.2.1'

        def cleared(name, *args, **kwargs):
            cache.delete(name)
            raise ValueError('Key not found')

        cache.set(key, 3, 900)
        with patch.object(cache, 'incr', cleared):
            self.assertEqual(login_throttle._increment(key, 900), 1)
        self.assertEqual(cache.get(key), 1, 'it is the first of the new count')
        with patch.object(cache, 'incr', cleared), patch.object(cache, 'add', return_value=False):
            self.assertGreater(login_throttle._increment(key, 900), 1000, 'what cannot be counted is refused')

    def test_failed_sign_in_writes_an_audit_row(self):
        self._post('u_noperm', 'wrong')
        row = _activity_log().objects.get(action='LOGIN_FAILED')
        self.assertIsNone(row.created_by)
        self.assertEqual(row.number, 'u_noperm')

    def test_anonymous_failures_are_not_merged_across_accounts_or_senders(self):
        self._post('u_noperm', 'wrong', ip='10.7.0.1')
        self._post('someone_else', 'wrong', ip='10.7.0.1')
        self._post('u_noperm', 'wrong', ip='10.7.0.2')
        self._post('u_noperm', 'wrong', ip='10.7.0.2')
        self.assertEqual(_activity_log().objects.filter(action='LOGIN_FAILED').count(), 3)

    def test_lockout_writes_an_audit_row(self):
        self._lock()
        self.assertEqual(_activity_log().objects.filter(action='LOCKOUT').count(), 1)

    def test_right_password_after_four_failures_signs_in(self):
        for n in range(4):
            self._post('u_noperm', 'wrong', ip=f'10.5.0.{n}')
        response = self._post('u_noperm', 'rightpass12345', ip='10.5.0.9')
        self.assertEqual(response.status_code, 302)


class KnownDeviceLockoutTests(TestCase):
    """A script failing one username must not lock its owner out.

    Strangers' failures lock the username; a browser that has signed in to the
    account before is limited only by its own failures, and the account is told.
    """

    def setUp(self):
        _fresh()
        self.user = User.objects.create_user('u_owner', 'owner@example.com', 'rightpass12345')
        self.other = User.objects.create_user('u_other', 'other@example.com', 'otherpass12345')

    def _post(self, username, password, ip='10.0.0.1', client=None):
        client = client or Client()
        return client.post(reverse('login'), {'username': username, 'password': password}, REMOTE_ADDR=ip)

    def _lock(self, username='u_owner'):
        for n in range(5):
            self._post(username, 'wrong', ip=f'10.9.0.{n + 1}')

    def _known_client(self, user=None, token='known-browser-token'):
        from django.apps import apps
        from django.http import HttpResponse

        from dlux.auth.session_history import DEVICE_ID_COOKIE_NAME, hash_token, set_device_identity_cookie
        apps.get_model('dlux', 'UserKnownDevice').objects.create(
            user=user or self.user, device_hash=hash_token(token),
        )
        client = Client()
        response = set_device_identity_cookie(HttpResponse(), token)
        client.cookies[DEVICE_ID_COOKIE_NAME] = response.cookies[DEVICE_ID_COOKIE_NAME].value
        return client

    def _alerts(self, user=None):
        from django.apps import apps
        return apps.get_model('dlux', 'DluxNotificationState').objects.filter(
            user=user or self.user, notification__category='security',
        )

    def test_a_browser_that_signed_in_before_gets_past_strangers_lock(self):
        owner = Client()
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.0.1', client=owner).status_code, 302)
        owner.get(reverse('user_profile'), REMOTE_ADDR='10.8.0.1')
        from dlux.auth.session_history import DEVICE_ID_COOKIE_NAME
        self.assertIn(DEVICE_ID_COOKIE_NAME, owner.cookies, 'signing in left no device cookie')
        owner.post(reverse('logout'), REMOTE_ADDR='10.8.0.1')

        self._lock()
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.0.2').status_code, 429)
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.0.1', client=owner).status_code, 302)

    def test_the_known_browser_also_ignores_a_locked_address(self):
        known = self._known_client()
        for n in range(5):
            self._post(f'stranger{n}', 'wrong', ip='10.6.6.6')
        self.assertEqual(self._post('u_other', 'otherpass12345', ip='10.6.6.6').status_code, 429)
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.6.6.6', client=known).status_code, 302)

    def test_a_known_browser_is_limited_by_its_own_failures(self):
        known = self._known_client()
        for _ in range(5):
            self._post('u_owner', 'wrong', ip='10.8.1.1', client=known)
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.1.1', client=known).status_code, 429)
        # Its failures are its own: the account is not locked for anyone else.
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.1.2').status_code, 302)

    def test_the_owner_signing_in_does_not_lift_strangers_lock(self):
        self._lock()
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.2.1', client=self._known_client()).status_code, 302)
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.2.2').status_code, 429)

    def test_a_browser_known_to_another_account_gets_no_exemption(self):
        self._lock()
        borrowed = self._known_client(user=self.other)
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.3.1', client=borrowed).status_code, 429)

    def test_a_forged_device_cookie_gets_no_exemption(self):
        from dlux.auth.session_history import DEVICE_ID_COOKIE_NAME
        self._known_client()
        self._lock()
        forged = Client()
        forged.cookies[DEVICE_ID_COOKIE_NAME] = 'known-browser-token'
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.8.4.1', client=forged).status_code, 429)

    def test_strangers_lock_notifies_the_account_once_a_day(self):
        from dlux.auth import login_throttle

        attacker = Client()
        for n in range(5):
            self._post('U_OWNER', 'wrong', ip=f'10.9.1.{n + 1}', client=attacker)
        alerts = self._alerts()
        self.assertEqual(alerts.count(), 1)
        notification = alerts.get().notification
        self.assertEqual(notification.level, 'warning')
        self.assertEqual(notification.metadata.get('message_key'), 'login_lockout_alert_message')
        self.assertEqual(notification.target_url, profile_address('security'))
        session = attacker.session
        self.assertFalse(session.get('_dlux_notification_flash_queue'), 'the attempt was told about the alert')

        # The lock runs out and the script locks it again: still one alert today.
        cache.delete(login_throttle.LOCK_PREFIX + 'user:u_owner')
        self._post('u_owner', 'wrong', ip='10.9.2.1')
        self.assertEqual(_activity_log().objects.filter(action='LOCKOUT').count(), 2)
        self.assertEqual(self._alerts().count(), 1)

    def test_an_attempt_the_address_refuses_still_locks_the_username_and_alerts(self):
        from dlux.auth import login_throttle

        # Mid-burst: another attempt from this address took its fifth slot and has
        # not reached the username counter yet, so this one takes the username's
        # fifth slot and is refused by the address before any password check.
        cache.set(login_throttle.CACHE_PREFIX + 'ip:10.9.5.1', 5, 900)
        cache.set(login_throttle.CACHE_PREFIX + 'user:u_owner', 4, 900)
        self.assertEqual(self._post('u_owner', 'wrong', ip='10.9.5.1').status_code, 429)
        self.assertTrue(cache.get(login_throttle.LOCK_PREFIX + 'user:u_owner'))
        self.assertEqual(self._alerts().count(), 1)
        self.assertEqual(_activity_log().objects.filter(action='LOCKOUT').count(), 1)
        self.assertFalse(_activity_log().objects.filter(action='LOGIN_FAILED').exists())
        self.assertEqual(self._post('u_owner', 'rightpass12345', ip='10.9.5.2').status_code, 429)

    def test_accounts_locked_moments_apart_are_each_alerted(self):
        # Strangers lock both accounts within two seconds, with the same alert text.
        self._lock('u_owner')
        self._lock('u_other')
        self.assertEqual(self._alerts().count(), 1)
        self.assertEqual(self._alerts(self.other).count(), 1)

    def test_the_alert_goes_in_app_and_by_email_to_that_account_only(self):
        from dlux import notifications

        with patch.object(notifications, 'notify') as notify:
            self._lock()
        kwargs = notify.warning.call_args.kwargs
        self.assertEqual(kwargs['recipients'], [self.user])
        self.assertEqual(kwargs['to'], [])
        self.assertIs(kwargs['email'], True)
        self.assertIs(kwargs['flash'], False)
        self.assertIs(kwargs['persist'], True)

    def test_no_alert_for_an_unknown_username_or_a_known_browsers_own_lock(self):
        self._lock('nobody_here')
        known = self._known_client()
        for _ in range(5):
            self._post('u_owner', 'wrong', ip='10.9.3.1', client=known)
        self.assertEqual(self._alerts().count(), 0)

    def test_both_languages_carry_the_alert(self):
        from dlux.translations.strings.ar import STRINGS as AR
        from dlux.translations.strings.en import STRINGS as EN
        for key in ('login_lockout_alert_title', 'login_lockout_alert_message'):
            self.assertTrue(EN.get(key))
            self.assertTrue(AR.get(key))


class TargetRankTests(TestCase):
    """R2-009: a scoped admin cannot take over a more-privileged user in its scope."""

    def setUp(self):
        _fresh()
        self.alpha = Scope.objects.create(name='Alpha')
        self.actor = self._user('u_scopeadmin_a', staff=True)
        _grant(self.actor, 'auth.change_user', 'auth.view_user', 'auth.delete_user')
        self.big = self._user('u_bigstaff_a', staff=True)
        _grant(self.big, 'dlux.manage_staff', 'dlux.manage_scopes', 'auth.delete_user')
        self.peer = self._user('u_plain_a')
        self.client = Client()
        self.client.force_login(self.actor)

    def _user(self, username, staff=False):
        user = User.objects.create_user(username, f'{username}@example.com', 'oldpass12345', is_staff=staff)
        user.profile.scope = self.alpha
        user.profile.save(update_fields=['scope'])
        return user

    def _reset(self, target):
        return self.client.post(reverse('reset_password', args=[target.pk]), {
            'reset_password-username': target.username,
            'reset_password-new_password1': 'NewPass!23456',
            'reset_password-new_password2': 'NewPass!23456',
        })

    def test_reset_of_a_higher_ranked_target_is_refused(self):
        self._reset(self.big)
        self.big.refresh_from_db()
        self.assertTrue(self.big.check_password('oldpass12345'))

    def test_reset_of_a_deactivated_higher_ranked_target_is_refused(self):
        User.objects.filter(pk=self.big.pk).update(is_active=False)
        self._reset(User.objects.get(pk=self.big.pk))
        self.big.refresh_from_db()
        self.assertTrue(self.big.check_password('oldpass12345'))

    def test_reset_of_an_equal_or_lower_target_still_works(self):
        self._reset(self.peer)
        self.peer.refresh_from_db()
        self.assertTrue(self.peer.check_password('NewPass!23456'))

    def test_edit_modal_refuses_a_higher_ranked_target(self):
        for route in ('modal_user_edit', 'modal_user_permissions'):
            with self.subTest(route=route):
                url = reverse(route, args=[self.big.pk])
                self.assertEqual(self.client.get(url, HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
                response = self.client.post(
                    url, {'username': self.big.username, 'email': 'attacker@example.com', 'is_active': 'on'},
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest',
                )
                self.assertEqual(response.status_code, 403)
        self.big.refresh_from_db()
        self.assertEqual(self.big.email, 'u_bigstaff_a@example.com')

    def test_edit_modal_needs_change_user(self):
        viewer = self._user('u_viewer_a', staff=True)
        _grant(viewer, 'auth.view_user')
        client = Client()
        client.force_login(viewer)
        response = client.post(
            reverse('modal_user_edit', args=[self.peer.pk]),
            {'username': self.peer.username, 'email': 'changed@example.com'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 403)

    def test_delete_of_a_higher_ranked_target_is_refused(self):
        # ``delete_user`` is exported for projects to route; call it directly.
        from django.contrib.messages.storage.fallback import FallbackStorage
        from dlux.views import delete_user
        request = RequestFactory().post(f'/sys/users/{self.big.pk}/delete/')
        request.user = self.actor
        request.session = self.client.session
        request._messages = FallbackStorage(request)
        delete_user(request, self.big.pk)
        self.big.refresh_from_db()
        self.assertTrue(self.big.is_active)
        self.assertEqual(self.big.username, 'u_bigstaff_a')

    def test_rank_helper(self):
        from dlux.utils import can_modify_target_user, target_outranks_actor
        self.assertTrue(target_outranks_actor(self.actor, self.big))
        self.assertFalse(target_outranks_actor(self.actor, self.peer))
        self.assertFalse(target_outranks_actor(self.actor, self.actor))
        self.assertFalse(can_modify_target_user(self.actor, self.big))
        self.assertTrue(can_modify_target_user(self.actor, self.peer))


class UserRowScopeTests(TestCase):
    """R2-034: the generic details and last-entry APIs honour the user directory's tiers."""

    def setUp(self):
        _fresh()
        alpha = Scope.objects.create(name='Alpha')
        beta = Scope.objects.create(name='Beta')
        self.root = User.objects.create_superuser('root', 'root@example.com', 'rootpass12345')
        self.actor = User.objects.create_user('alpha_admin', 'aa@example.com', 'pass12345678', is_staff=True)
        self.alpha_user = User.objects.create_user('alpha_user', 'au@example.com', 'pass12345678')
        self.beta_user = User.objects.create_user('beta_user', 'bu@example.com', 'pass12345678')
        for user, scope in ((self.actor, alpha), (self.alpha_user, alpha), (self.beta_user, beta)):
            user.profile.scope = scope
            user.profile.save(update_fields=['scope'])
        _grant(self.actor, 'auth.view_user')
        self.client = Client()
        self.client.force_login(self.actor)

    def _details(self, pk):
        return self.client.get(f'/sys/api/details/auth/User/{pk}/')

    def test_details_refuse_other_scopes_and_superusers(self):
        self.assertEqual(self._details(self.alpha_user.pk).status_code, 200)
        self.assertEqual(self._details(self.beta_user.pk).status_code, 404)
        self.assertEqual(self._details(self.root.pk).status_code, 404)

    def test_last_entry_stays_in_scope(self):
        response = self.client.get('/sys/api/last-entry/auth/User/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)['_pk'], self.alpha_user.pk)
        response = self.client.get(f'/sys/api/last-entry/auth/User/?before_id={self.actor.pk}')
        self.assertEqual(response.status_code, 404)

    def test_data_search_stays_in_scope(self):
        from dlux.search import search_data
        labels = ' '.join(row['label'] for row in search_data(self.actor, '_user'))
        self.assertIn('alpha_user', labels)
        self.assertNotIn('beta_user', labels)
        labels = ' '.join(row['label'] for row in search_data(self.actor, 'root'))
        self.assertNotIn('root', labels)


class EditUserScopeTests(TestCase):
    """The edit form offers, and takes, only the scopes its user may assign."""

    def setUp(self):
        _fresh()
        self.alpha, self.beta = Scope.objects.create(name='Alpha'), Scope.objects.create(name='Beta')

    def _user(self, name, scope=None, *permissions, **extra):
        user = User.objects.create_user(name, f'{name}@example.com', 'pass12345678', **extra)
        user.profile.scope = scope
        user.profile.save(update_fields=['scope'])
        if permissions:
            _grant(user, *permissions)
        return User.objects.get(pk=user.pk)

    def _edit(self, actor, target, scope):
        from dlux.forms.users import CustomUserChangeForm

        form = CustomUserChangeForm(
            {'username': target.username, 'email': target.email, 'is_active': 'on', 'scope': str(scope.pk)},
            instance=User.objects.get(pk=target.pk), user=actor,
        )
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        target.profile.refresh_from_db()
        return form, target.profile.scope

    def test_scoped_staff_see_and_keep_their_own_scope(self):
        actor = self._user('alpha_admin', self.alpha, 'dlux.manage_staff', is_staff=True)
        form, scope = self._edit(actor, self._user('alpha_user', self.alpha), self.beta)
        self.assertEqual(list(form.fields['scope'].queryset), [self.alpha])
        self.assertTrue(form.fields['scope'].disabled)
        self.assertEqual(scope, self.alpha)

    def test_central_staff_cannot_assign_a_scope_by_posting_one(self):
        actor = self._user('central', None, 'dlux.manage_staff', is_staff=True)
        _, scope = self._edit(actor, self._user('plain'), self.beta)
        self.assertIsNone(scope)

    def test_a_superuser_still_moves_users(self):
        actor = User.objects.create_superuser('root', 'root@example.com', 'rootpass12345')
        _, scope = self._edit(actor, self._user('alpha_user', self.alpha), self.beta)
        self.assertEqual(scope, self.beta)


class EmailedCodeTests(TestCase):
    def setUp(self):
        _fresh()
        self.user = User.objects.create_user('coded', 'coded@example.com', 'pass12345678')

    def test_a_right_code_is_good_once_even_for_requests_that_already_read_it(self):
        from django.contrib.auth.hashers import make_password
        from dlux.views import twofa

        payload = {'code_hash': make_password('123456'), 'attempts': 0}
        real_get = cache.get

        def still_there(key, *args, **kwargs):
            # What a parallel request holds: it read the code before the first one deleted it.
            return payload if key == f'otp_{self.user.pk}_login' else real_get(key, *args, **kwargs)

        with patch.object(twofa.cache, 'get', side_effect=still_there):
            answers = [twofa.verify_otp_logic(self.user, '123456')[0] for _ in range(3)]
        self.assertEqual(answers, [True, False, False])

    def test_asking_again_too_soon_is_not_a_server_error(self):
        self.client.force_login(self.user)
        config = {'email': True, 'phone': False, 'totp': False}

        def ask():
            return self.client.post(reverse('enable_2fa'), {'method': 'email'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        with patch('dlux.views.twofa.get_2fa_config', return_value=config):
            with patch('dlux.views.twofa.queue_dlux_mail', return_value=False):
                self.assertEqual(ask().status_code, 503)
            cache.clear()
            with patch('dlux.views.twofa.queue_dlux_mail', return_value=True):
                self.assertEqual(ask().status_code, 200)
                again = ask()
        self.assertEqual(again.status_code, 429)
        self.assertIn(again['Retry-After'], again.json()['message'])


class SetupWizardRegistrationSafeguardTests(TestCase):
    """R2-036: clicking through the wizard keeps the sign-up throttle and honeypot on."""

    def test_disabled_toggles_keep_their_defaults(self):
        from dlux.forms import SystemSettingsForm
        _fresh()
        data = {
            'system_names': '{"en": "System", "ar": "System"}',
            'home_url': '/dashboard/',
            'default_language': 'en',
            'default_theme': 'light',
            'allowed_themes': ['light'],
            'languages': '{}',
            'translations_override': '{}',
            'sidebar_config': '{"enabled":true,"entries":[]}',
            'default_table_density': 'balanced',
        }
        request = RequestFactory().post('/sys/setup/')
        form = SystemSettingsForm(data=data, instance=SystemSettings(), request=request, mode='setup')
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save(commit=False)
        self.assertTrue(saved.registration_throttle_enabled)
        self.assertTrue(saved.honeypot_enabled)


class PasswordResetTokenTests(TestCase):
    """R2-089: a reset token stamped in the future is refused; mails are throttled."""

    def setUp(self):
        _fresh()
        self.user = User.objects.create_user('resetme', 'resetme@example.com', 'pass12345678')

    def test_future_dated_token_is_refused(self):
        from dlux.auth.password_reset import reset_token_generator
        future = reset_token_generator._num_seconds(reset_token_generator._now()) + 30 * 86400
        token = reset_token_generator._make_token_with_timestamp(self.user, future, reset_token_generator.secret)
        self.assertFalse(reset_token_generator.check_token(self.user, token))
        self.assertTrue(reset_token_generator.check_token(self.user, reset_token_generator.make_token(self.user)))

    def test_confirm_view_uses_the_strict_generator(self):
        from dlux.auth.password_reset import reset_token_generator
        from dlux.views import DluxPasswordResetConfirmView, DluxPasswordResetView
        self.assertIs(DluxPasswordResetConfirmView.token_generator, reset_token_generator)
        self.assertIs(DluxPasswordResetView.token_generator, reset_token_generator)

    def test_one_mail_per_address_per_cooldown(self):
        from dlux.auth.password_reset import DluxPasswordResetForm
        with patch('dlux.auth.password_reset.queue_dlux_mail') as mocked, \
             patch('dlux.auth.password_reset.loader.render_to_string', return_value='x'):
            form = DluxPasswordResetForm()
            for _ in range(3):
                form.send_mail('s', 'b', {}, None, 'resetme@example.com')
        self.assertEqual(mocked.call_count, 1)

    def test_ip_limit(self):
        from dlux.auth.password_reset import RESET_REQUEST_IP_LIMIT, reset_request_ip_limited
        results = [reset_request_ip_limited('10.6.0.1') for _ in range(RESET_REQUEST_IP_LIMIT + 1)]
        self.assertEqual(results.count(True), 1)
        self.assertTrue(results[-1])
