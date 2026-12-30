"""The password is asked once in ten minutes: what remembers it, what it opens, and what asks every time."""

import time
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyotp

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.cache.backends.base import BaseCache
from django.core.cache.backends.locmem import LocMemCache
from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from dlux.auth import identity_check, typed_password
from dlux.guards import own_password_refusal, require_current_password
from dlux.links import profile_address
from dlux.models import ActivityLog, SocialIdentity, SystemSettings
from dlux.tests.test_social_signin import configure
from dlux.updater.service import UpdaterError
from dlux.utils.twofactor import get_profile_totp_secret

User = get_user_model()
AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
PASSWORD, NEW = 'Correct-horse-1', 'Another-horse-2'
REQUIRED, WRONG, WAIT = 'Please enter your current password.', 'Current password is incorrect.', 'Too many wrong passwords'


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        settings = SystemSettings.load()
        settings.is_configured = True
        settings.save()
        self.admin = User.objects.create_superuser('root', 'root@example.com', PASSWORD)
        self.client.force_login(self.admin)

    def mark(self, client=None, **change):
        """``client`` typed its password just now, or as ``change`` says."""
        client = client or self.client
        session = client.session
        session[typed_password.SESSION_KEY] = {
            'user': int(session['_auth_user_id']), 'at': time.time(), **change}
        session.save()

    def sign_in(self, name='root', **extra):
        browser = Client(**extra)
        response = browser.post(reverse('login'), {'username': name, 'password': PASSWORD})
        return browser, response

    def text(self, response):
        return response.content.decode() if response['Content-Type'].startswith('text') else str(response.json())


class MarkTests(Base):
    def test_ten_minutes_of_this_session_and_this_person_count(self):
        request = RequestFactory().post('/')
        request.user = self.admin
        now = time.time()
        for mark, recent in (
            ({'user': self.admin.pk, 'at': now - 590}, True), ({'user': self.admin.pk, 'at': now - 610}, False),
            ({'user': self.admin.pk + 1, 'at': now}, False), ({'user': self.admin.pk, 'at': now + 60}, False),
            ({'user': self.admin.pk}, False), ({'user': self.admin.pk, 'at': 'x'}, False), ('x', False), (None, False),
        ):
            with self.subTest(mark):
                request.session = {typed_password.SESSION_KEY: mark}
                self.assertIs(typed_password.typed_lately(request), recent)

    def test_a_request_without_a_session_remembers_nothing(self):
        request = RequestFactory().post('/')
        request.user = self.admin
        self.assertEqual(own_password_refusal(request, PASSWORD), '')
        self.assertFalse(typed_password.typed_lately(request))
        self.assertEqual(own_password_refusal(request, '', allow_recent=True), 'current_password_required')
        self.assertEqual(own_password_refusal(None, PASSWORD, self.admin), '')

    def test_the_password_of_somebody_else_leaves_no_mark(self):
        request = RequestFactory().post('/')
        request.user, request.session = self.admin, {}
        other = User.objects.create_user('ada', password=NEW)
        self.assertEqual(own_password_refusal(request, NEW, other), '')
        self.assertEqual(request.session, {})
        typed_password.mark_typed(request, self.admin)
        self.assertEqual(own_password_refusal(request, '', other, allow_recent=True), 'current_password_required')

    def test_signing_in_with_the_password_starts_it_and_tells_the_browser(self):
        for secure in (False, True):
            with self.subTest(secure=secure):
                browser = Client()
                response = browser.post(
                    reverse('login'), {'username': 'root', 'password': PASSWORD}, secure=secure)
                self.assertEqual(browser.session[typed_password.SESSION_KEY]['user'], self.admin.pk)
                cookie = response.cookies[typed_password.COOKIE]
                self.assertEqual((cookie.value, cookie['max-age'], cookie['samesite']), ('1', 600, 'Lax'))
                self.assertEqual((bool(cookie['secure']), bool(cookie['httponly'])), (secure, False))
        self.assertNotIn(typed_password.COOKIE, browser.get(reverse('options_view')).cookies)

    def test_a_wrong_password_at_the_sign_in_does_not(self):
        browser = Client()
        response = browser.post(reverse('login'), {'username': 'root', 'password': 'nope'})
        self.assertNotIn(typed_password.SESSION_KEY, browser.session)
        self.assertNotIn(typed_password.COOKIE, response.cookies)

    def test_the_second_factor_step_keeps_it(self):
        self.admin.profile.is_email_2fa_enabled = True
        self.admin.profile.save()
        browser, _ = self.sign_in()
        self.assertNotIn('_auth_user_id', browser.session)
        with patch('dlux.views.twofa.verify_otp_logic', return_value=(True, None)):
            browser.post(reverse('verify_otp_login'), {'otp_code': '111111', 'method': 'email'})
        self.assertEqual(browser.session['_auth_user_id'], str(self.admin.pk))
        self.assertEqual(browser.session[typed_password.SESSION_KEY]['user'], self.admin.pk)

    def test_signing_out_and_another_person_end_it(self):
        browser, _ = self.sign_in()
        browser.post(reverse('logout'))
        self.assertNotIn(typed_password.SESSION_KEY, browser.session)
        browser, _ = self.sign_in()
        browser.force_login(User.objects.create_user('ada', password=PASSWORD))
        self.assertNotIn(typed_password.SESSION_KEY, browser.session)

    def test_a_sign_in_without_the_password_neither_starts_it_nor_clears_the_tries(self):
        # As Google, Apple and an emailed code do: login() alone.
        for _ in range(typed_password.TRIES):
            typed_password.may_try(self.admin)
        browser = Client()
        browser.force_login(self.admin)
        self.assertIn(identity_check.SIGNED_IN_KEY, browser.session)
        self.assertNotIn(typed_password.SESSION_KEY, browser.session)
        self.assertFalse(typed_password.may_try(self.admin))
        self.sign_in()
        self.assertTrue(typed_password.may_try(self.admin))

    def test_using_it_does_not_make_it_longer(self):
        self.mark(at=time.time() - 300)
        before = self.client.session[typed_password.SESSION_KEY]
        response = self.client.post(reverse('dlux_force_pass_change_all'), **AJAX)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session[typed_password.SESSION_KEY], before)
        self.assertNotIn(typed_password.COOKIE, response.cookies)


class GuardTests(Base):
    """``require_current_password``, as projects call it too."""

    def ask(self, data=None, ajax=True, recent=True, **kwargs):
        request = RequestFactory().post('/', data or {}, **(AJAX if ajax else {}))
        request.user = self.admin
        request.session = {typed_password.SESSION_KEY: {'user': self.admin.pk, 'at': time.time()}} if recent else {}
        with patch('dlux.guards.notify'):
            return request, require_current_password(request, **kwargs)

    def test_a_guard_that_does_not_say_so_always_asks(self):
        for recent in (True, False):
            _, failure = self.ask(recent=recent)
            self.assertEqual((failure.status_code, REQUIRED in failure.content.decode()), (400, True))

    def test_one_that_says_so_asks_only_when_it_was_not_typed_lately(self):
        self.assertIsNone(self.ask(allow_recent=True)[1])
        self.assertEqual(self.ask(allow_recent=True, recent=False)[1].status_code, 400)

    def test_a_plain_form_post_always_needs_it(self):
        # It has not passed the "are you sure" window.
        self.assertEqual(self.ask(allow_recent=True, ajax=False)[1].status_code, 302)
        self.assertIsNone(self.ask({'current_password': PASSWORD}, allow_recent=True, ajax=False)[1])

    def test_a_password_that_was_sent_is_checked_even_then(self):
        _, failure = self.ask({'current_password': 'nope'}, allow_recent=True)
        self.assertIn(WRONG, failure.content.decode())

    def test_a_right_one_starts_the_ten_minutes(self):
        request, failure = self.ask({'current_password': PASSWORD}, recent=False)
        self.assertIsNone(failure)
        self.assertTrue(typed_password.typed_lately(request))
        self.assertIn(typed_password.COOKIE, typed_password.attach_cookie(HttpResponse(), request).cookies)
        request, _ = self.ask({'current_password': 'nope'}, recent=False)
        self.assertFalse(typed_password.typed_lately(request))
        self.assertNotIn(typed_password.COOKIE, typed_password.attach_cookie(HttpResponse(), request).cookies)

    def test_a_forgotten_password_field_is_not_a_try(self):
        for _ in range(typed_password.TRIES + 2):
            self.ask(recent=False)
        self.assertIsNone(self.ask({'current_password': PASSWORD}, recent=False)[1])

    def test_wrong_ones_run_out_and_every_one_is_logged(self):
        for _ in range(typed_password.TRIES):
            self.assertIn(WRONG, self.ask({'current_password': 'nope'})[1].content.decode())
        rows = ActivityLog.objects.filter(action='PERMISSION_DENIED').order_by('pk')
        self.assertEqual([row.details for row in rows], [{'attempt': n + 1} for n in range(typed_password.TRIES)])
        self.assertIn(WAIT, self.ask({'current_password': PASSWORD})[1].content.decode())
        # What needs nothing typed still works, and a new sign-in with the password ends the wait.
        self.assertIsNone(self.ask(allow_recent=True)[1])
        self.sign_in()
        self.assertIsNone(self.ask({'current_password': PASSWORD})[1])


class ActionTests(Base):
    """Which actions a password typed a moment ago opens."""

    def setUp(self):
        super().setUp()
        configure()
        self.ada = User.objects.create_user('ada', 'ada@example.com', PASSWORD)
        for target, value in (
            ('dlux.views.updater.queue_run', UpdaterError('queued')),
            ('dlux.views.updater.queue_image_update', UpdaterError('queued')),
            ('dlux.updater.service.queue_ops_run', UpdaterError('queued')),
            ('dlux.auth.social.relay_offers', lambda name: True),
            ('dlux.views.connections.tell_account', lambda *args, **kwargs: None),
        ):
            patcher = patch(target, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def link(self, user, **values):
        return SocialIdentity.objects.create(
            user=user, provider='google', subject=f's{user.pk}', email=user.email, **values)

    def asks(self, url, data=None, **extra):
        """Whether the action, posted without a password, answers that one is needed."""
        response = self.client.post(url, data or {}, **{**AJAX, **extra})
        return REQUIRED in self.text(response)

    def other_session(self):
        browser, _ = self.sign_in()
        browser.get(reverse('user_profile'))
        return browser.session.session_key

    def test_these_open_for_ten_minutes(self):
        actions = {
            'end a session': lambda: (reverse('revoke_profile_session', args=[self.other_session()]), {}),
            'force passwords': lambda: (reverse('dlux_force_pass_change_all'), {}),
            'update': lambda: (reverse('dlux_update_apply'), {}),
            'update the image': lambda: (reverse('dlux_update_image'), {}),
            'go back a version': lambda: (reverse('dlux_update_rollback'), {}),
            'operation': lambda: (reverse('dlux_ops_run'), {'operation': 'service-restart', 'service': 'web'}),
            'remove an account': lambda: (
                reverse('remove_user_account', args=[self.ada.pk, self.link(self.ada).pk]), {}),
        }
        for name, build in actions.items():
            with self.subTest(name):
                url, data = build()
                self.mark(at=time.time() - 601)
                self.assertTrue(self.asks(url, data))
                self.mark()
                self.assertFalse(self.asks(url, data))

    def test_these_ask_every_time(self):
        self.admin.profile.is_email_2fa_enabled = True
        self.admin.profile.save()
        profile = {'username': 'root', 'first_name': 'A', 'last_name': 'B', 'is_active': 'on'}
        actions = {
            'data reset': (reverse('dlux_data_reset_execute'), {'models': ['dlux.activitylog']}),
            'two-factor off': (reverse('disable_2fa'), {'method': 'email'}),
            'backup codes': (reverse('generate_backup_codes'), {}),
            'trust this browser': (reverse('trust_current_device'), {}),
            'authenticator app': (reverse('setup_totp'), {}),
            'own email': (reverse('modal_profile_edit', args=[self.admin.pk]), {**profile, 'email': 'x@example.net'}),
            'own email, as a user': (reverse('modal_user_edit', args=[self.admin.pk]), {**profile, 'email': 'x@example.net'}),
        }
        self.mark()
        for name, (url, data) in actions.items():
            with self.subTest(name):
                self.assertTrue(self.asks(url, data))
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.email, 'root@example.com')

    def test_so_does_the_address_for_emailed_codes(self):
        with patch('dlux.views.twofa.get_2fa_config', return_value={'email': True, 'phone': False, 'totp': True}):
            self.mark()
            self.assertTrue(self.asks(reverse('enable_2fa'), {'method': 'email', 'email': 'x@example.net'}))

    def test_so_do_restoring_and_the_own_password(self):
        self.mark()
        with patch('dlux.views.backup._resolve_restore_source') as source:
            for extra in ({}, AJAX):
                self.client.post(reverse('system_restore_start'), {'confirm_replace': 'yes'}, **extra)
        source.assert_not_called()
        self.client.post(reverse('user_profile'), {'old_password': '', 'new_password1': NEW, 'new_password2': NEW}, **AJAX)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password(PASSWORD))

    def test_connecting_asks_for_it_and_disconnecting_does_not(self):
        self.client.force_login(self.ada)
        link = self.link(self.ada)
        self.mark()
        disconnect, connect = reverse('disconnect_account', args=[link.pk]), reverse('connect_account', args=['google'])
        self.assertNotIn('name="current_password"', self.client.get(disconnect).json()['html'])
        self.assertTrue(self.client.post(disconnect, **AJAX).json()['success'])
        self.assertIn('name="current_password"', self.client.get(connect).json()['html'])
        self.assertIn('name="current_password"', self.client.post(connect, **AJAX).json()['html'])

    def test_a_form_left_open_is_told_when_the_time_ran_out(self):
        self.client.force_login(self.ada)
        url = reverse('disconnect_account', args=[self.link(self.ada).pk])
        self.mark()
        self.assertNotIn('name="current_password"', self.client.get(url).json()['html'])
        self.mark(at=time.time() - 601)
        self.assertIn('name="current_password"', self.client.post(url, **AJAX).json()['html'])
        self.assertTrue(self.client.post(url, {'current_password': PASSWORD}, **AJAX).json()['success'])

    def test_a_form_drawn_before_still_checks_what_it_sends(self):
        self.client.force_login(self.ada)
        url = reverse('disconnect_account', args=[self.link(self.ada).pk])
        self.mark()
        answer = self.client.post(url, {'current_password': 'nope'}, **AJAX).json()
        self.assertIn(WRONG, answer['html'])
        self.assertTrue(SocialIdentity.objects.exists())

    def test_the_right_password_with_a_wrong_code_is_not_asked_again(self):
        self.client.force_login(self.ada)
        self.ada.profile.is_email_2fa_enabled = True
        self.ada.profile.save()
        url = reverse('disconnect_account', args=[self.link(self.ada).pk])
        with patch('dlux.views.connections.check_identity_code', return_value=False):
            html = self.client.post(url, {'current_password': PASSWORD, 'code': '111111'}, **AJAX).json()['html']
        self.assertNotIn('name="current_password"', html)
        self.assertIn('name="code"', html)
        # The code itself is never remembered.
        with patch('dlux.views.connections.check_identity_code', return_value=True) as check:
            self.assertIn('name="code"', self.client.post(url, **AJAX).json()['html'])
            check.assert_not_called()
            self.assertTrue(self.client.post(url, {'code': '111111'}, **AJAX).json()['success'])

    def test_guesses_at_the_new_password_say_nothing_about_the_old_one(self):
        url, same = reverse('user_profile'), 'must be different from the current password'
        for old in ('', 'nope'):
            with self.subTest(old=old):
                answer = self.client.post(url, {'old_password': old, 'new_password1': PASSWORD, 'new_password2': PASSWORD})
                self.assertNotIn(same, self.text(answer))
        answer = self.client.post(url, {'old_password': PASSWORD, 'new_password1': PASSWORD, 'new_password2': PASSWORD})
        self.assertIn(same, self.text(answer))


class AuthenticatorAppTests(Base):
    """Beside another method the app needs the password, and only the key given after it counts."""

    def email_codes(self):
        self.admin.profile.is_email_2fa_enabled = True
        self.admin.profile.save(update_fields=['is_email_2fa_enabled'])

    def key(self, client=None, **data):
        answer = (client or self.client).post(reverse('setup_totp'), data, **AJAX)
        self.admin.profile.refresh_from_db()
        return answer, get_profile_totp_secret(self.admin.profile)

    def enter(self, key, client=None):
        answer = (client or self.client).post(
            reverse('verify_otp_enable'), {'intent': 'enable_totp', 'otp_code': pyotp.TOTP(key).now()}, **AJAX)
        self.admin.profile.refresh_from_db()
        return answer.json()['status'], self.admin.profile.is_totp_2fa_enabled

    def test_the_first_method_asks_nothing(self):
        answer, key = self.key()
        self.assertEqual(answer.json()['status'], 'success')
        self.assertEqual(self.enter(key), ('success', True))

    def test_beside_another_it_asks(self):
        self.email_codes()
        self.mark()
        answer, key = self.key()
        self.assertEqual((answer.status_code, key), (400, ''))
        answer, key = self.key(current_password=PASSWORD)
        self.assertEqual(answer.json()['status'], 'success')
        self.assertEqual(self.enter(key), ('success', True))

    def test_a_key_from_before_the_other_method_is_worth_nothing(self):
        _, early = self.key()
        self.email_codes()
        self.assertEqual(self.enter(early), ('error', False))
        _, key = self.key(current_password=PASSWORD)
        self.assertNotEqual(key, early)
        self.assertEqual(self.enter(early), ('error', False))
        self.assertEqual(self.enter(key), ('success', True))

    def test_a_key_that_was_never_confirmed_opens_no_sign_in(self):
        _, early = self.key()
        self.email_codes()
        _, late = self.key(current_password=PASSWORD)
        for key, opens in ((early, False), (late, False), (late, True)):
            cache.clear()
            if opens:
                self.enter(key)
                cache.clear()
            browser, answer = self.sign_in()
            self.assertNotIn('_auth_user_id', browser.session)
            answer = browser.post(
                reverse('verify_otp_login'), {'method': 'totp', 'otp_code': pyotp.TOTP(key).now()}, **AJAX).json()
            self.assertEqual((answer['status'], '_auth_user_id' in browser.session),
                             ('success', True) if opens else ('error', False))

    def test_only_the_session_that_answered_can_finish(self):
        other, _ = self.sign_in()
        self.email_codes()
        _, key = self.key(current_password=PASSWORD)
        self.assertEqual(self.enter(key, other), ('error', False))
        self.assertEqual(self.enter(key), ('success', True))

    def test_an_account_without_a_password_confirms_itself_instead(self):
        self.email_codes()
        self.admin.set_unusable_password()
        self.admin.save()
        self.client.force_login(self.admin)
        self.assertEqual(self.key()[0].status_code, 400)
        session = self.client.session
        session[identity_check.SESSION_KEY] = {'user': self.admin.pk, 'at': time.time()}
        session.save()
        answer, key = self.key()
        self.assertEqual(answer.json()['status'], 'success')
        self.assertEqual(self.enter(key), ('success', True))

    def test_the_profile_button_says_so(self):
        says = 'data-confirm-msg="Codes from the authenticator app will open your account'
        self.assertNotContains(self.client.get(profile_address('security')), says)
        self.email_codes()
        self.assertContains(self.client.get(profile_address('security')), says)


@override_settings(SESSION_ENGINE='dlux.cache_sessions')
class RestoreEndsTheSessionTests(Base):
    def test_a_restore_without_a_worker_ends_on_the_sign_in(self):
        """The id behind the session may be somebody else's in the restored data."""
        from dlux.backup import run_system_backup
        from dlux.models import SystemBackup, SystemRestore, UserKnownDevice, UserPresenceSession

        with TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            backup = SystemBackup.objects.create(requested_by_username='root')
            run_system_backup(backup.pk)
            backup.refresh_from_db()
            User.objects.filter(pk=self.admin.pk).update(username='renamed')
            browser, _ = self.sign_in('renamed')
            browser.get(reverse('system_backup_page'))
            with patch('dlux.views.backup.dispatch_system_restore', return_value=False):
                answer = browser.post(reverse('system_restore_start'), {
                    'backup_token': backup.token, 'current_password': PASSWORD, 'confirm_replace': 'yes'})
        self.assertEqual(SystemRestore.objects.get().status, SystemRestore.STATUS_COMPLETED)
        self.assertEqual(answer.status_code, 302)
        self.assertEqual(User.objects.get(pk=self.admin.pk).username, 'root')
        self.assertFalse(UserKnownDevice.objects.exists())
        self.assertFalse(UserPresenceSession.objects.exists())
        self.assertIn(reverse('login'), browser.get(answer['Location'])['Location'])


class EveryQuestionCountsTests(Base):
    """The five places that check a typed password share one count of wrong ones."""

    def setUp(self):
        super().setUp()
        configure()

    def tries(self):
        profile = {'username': 'root', 'first_name': 'A', 'last_name': 'B', 'is_active': 'on', 'email': 'x@example.net'}
        link = SocialIdentity.objects.create(user=self.admin, provider='google', subject='s', email='root@example.com')
        return {
            'a guard': lambda typed: self.client.post(reverse('trust_current_device'), {'current_password': typed}, **AJAX),
            'an account': lambda typed: self.client.post(
                reverse('disconnect_account', args=[link.pk]), {'current_password': typed}, **AJAX),
            'own email': lambda typed: self.client.post(
                reverse('modal_profile_edit', args=[self.admin.pk]), {**profile, 'current_password': typed}, **AJAX),
            'own password': lambda typed: self.client.post(
                reverse('user_profile'), {'old_password': typed, 'new_password1': NEW, 'new_password2': NEW}),
            'OCR': self.switch_ocr,
        }

    def switch_ocr(self, typed, mark=False):
        from dlux.forms.ocr import clean_ocr

        if mark:
            self.mark()
        request = self.client.get(reverse('options_view')).wsgi_request
        errors = {}
        form = SimpleNamespace(
            single_step_mode=False, single_step_index=0, instance=SystemSettings.load(), request=request, _user=self.admin,
            fields={'ocr_enabled': SimpleNamespace(disabled=False)},
            add_error=lambda field, message: errors.setdefault(field, str(message)))
        clean_ocr(form, {'ocr_enabled': True, 'ocr_current_password': typed})
        return HttpResponse(' '.join(errors.values()), content_type='text/plain')

    def test_the_ocr_switch_asks_once_in_ten_minutes(self):
        self.assertIn(REQUIRED, self.text(self.switch_ocr('')))
        self.assertEqual(self.text(self.switch_ocr('', mark=True)), '')

    def test_the_sixth_try_is_refused_everywhere(self):
        for name, attempt in self.tries().items():
            with self.subTest(name):
                cache.clear()
                for _ in range(typed_password.TRIES):
                    self.assertIn(WRONG, self.text(attempt('nope')))
                answer = self.text(attempt(PASSWORD))
                self.assertIn(WAIT, answer)
                self.assertNotIn(WRONG, answer)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password(PASSWORD))
        self.assertEqual(self.admin.email, 'root@example.com')

    def test_they_count_together(self):
        attempts = self.tries()
        for name in list(attempts):
            self.assertIn(WRONG, self.text(attempts[name]('nope')))
        self.assertIn(WAIT, self.text(attempts['a guard'](PASSWORD)))

    def test_a_right_one_at_any_of_them_starts_the_ten_minutes(self):
        for name, attempt in self.tries().items():
            if name == 'OCR':
                continue
            with self.subTest(name):
                self.client.force_login(User.objects.get(pk=self.admin.pk))
                session = self.client.session
                session.pop(typed_password.SESSION_KEY, None)
                session.save()
                User.objects.filter(pk=self.admin.pk).update(email='root@example.com')
                response = attempt(PASSWORD)
                self.assertEqual(self.client.session[typed_password.SESSION_KEY]['user'], self.admin.pk)
                self.assertIn(typed_password.COOKIE, response.cookies)


class SettingsPreviewTests(Base):
    def test_a_preview_asks_for_no_password_and_keeps_none(self):
        from dlux.system import preview
        from dlux.tests.test_system_settings_previews import _form_data

        with patch('dlux.forms.ocr.available', return_value=True):
            response = self.client.post(
                reverse('system_settings_preview_draft'), _form_data(ocr_enabled='on', ocr_current_password='typed-here'))
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn('typed-here', str(self.client.session.get(preview.SESSION_KEY)))
        self.assertTrue(self.client.session.get(preview.SESSION_KEY))
        self.assertFalse(ActivityLog.objects.filter(action='PERMISSION_DENIED').exists())


class PlainCountingCache(LocMemCache):
    """Counts like the database and file caches: read, add one, store again."""

    incr = BaseCache.incr


class CountTests(SimpleTestCase):
    def test_the_wait_is_fifteen_minutes_in_every_cache(self):
        user = SimpleNamespace(pk=1)
        for backend in (LocMemCache, PlainCountingCache):
            for default in (20, None):
                with self.subTest(backend=backend.__name__, default=default), override_settings(CACHES={'default': {
                    'BACKEND': f'{backend.__module__}.{backend.__name__}', 'LOCATION': f'{backend.__name__}{default}',
                    'TIMEOUT': default,
                }}):
                    self.assertEqual([typed_password.may_try(user) for _ in range(7)], [1, 2, 3, 4, 5, 0, 0])
                    now = time.time()
                    with patch('django.core.cache.backends.locmem.time.time', return_value=now + 890):
                        self.assertEqual(typed_password.may_try(user), 0)
                    with patch('django.core.cache.backends.locmem.time.time', return_value=now + 1800):
                        self.assertEqual(typed_password.may_try(user), 1)


class LeafModuleTests(SimpleTestCase):
    def test_it_imports_nothing_from_dlux(self):
        import inspect

        self.assertNotRegex(inspect.getsource(typed_password), r'(?m)^\s*(from \.|from dlux|import dlux)')
