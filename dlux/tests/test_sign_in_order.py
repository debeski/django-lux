"""Two requests about one account at the same moment: which one counts, and what is left afterwards."""

from importlib import import_module
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.hashers import check_password, identify_hasher
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import DatabaseError
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from dlux.auth import approval_session, client_apps, social
from dlux.auth.trust import enforce_single_active_session, sync_session_device_metadata
from dlux.models import ActivityLog, Profile, SocialIdentity
from dlux.tests.client_app_case import ClientAppCase
from dlux.tests.test_connected_accounts import NEW, PASSWORD, Base, claims
from dlux.views import profile, twofa

User = get_user_model()


class BackupCodeTests(TestCase):
    CODES = ['11111111', '22222222', '33333333']

    def setUp(self):
        self.user = User.objects.create_user('sara', 'sara@example.org', 'testpass123')
        self.store(twofa._hash_backup_code_values(self.CODES))

    def store(self, codes):
        Profile.all_objects.filter(user=self.user).update(backup_codes=codes)

    def profile(self):
        return Profile.all_objects.get(user=self.user)

    def works(self, code):
        return any(check_password(code, stored) for stored in self.profile().backup_codes)

    def use_while(self, code, happens):
        """``code`` is checked, and ``happens`` during its first hash."""
        waiting = [happens]

        def check(*args):
            if waiting:
                waiting.pop()()
            return check_password(*args)

        with patch.object(twofa, 'check_password', check):
            return twofa._consume_backup_code(self.profile(), code)

    def test_a_code_works_once(self):
        for right in (True, False):
            self.assertIs(twofa._consume_backup_code(self.profile(), self.CODES[1]), right)
        self.assertEqual([self.works(code) for code in self.CODES], [True, False, True])

    def test_two_browsers_with_the_same_code(self):
        first = []
        second = self.use_while(
            self.CODES[2], lambda: first.append(twofa._consume_backup_code(self.profile(), self.CODES[2])))
        self.assertEqual((first, second), ([True], False))
        self.assertEqual([self.works(code) for code in self.CODES], [True, True, False])

    def test_two_codes_at_once_are_both_spent(self):
        first = []
        second = self.use_while(
            self.CODES[2], lambda: first.append(twofa._consume_backup_code(self.profile(), self.CODES[0])))
        self.assertEqual((first, second), ([True], True))
        self.assertEqual([self.works(code) for code in self.CODES], [False, True, False])

    def test_new_codes_made_while_an_old_one_is_checked(self):
        browser = Client()
        browser.force_login(self.user)
        made = []

        def new_ones():
            response = browser.post(reverse('generate_backup_codes'), {'current_password': 'testpass123'})
            made.extend(response.json()['codes'])

        with override_settings(DLUX_CONFIG={'is_configured': True}):
            self.assertIs(self.use_while(self.CODES[0], new_ones), False)
        self.assertEqual(len(made), 8)
        self.assertEqual([self.works(code) for code in (*made, *self.CODES)], [True] * 8 + [False] * 3)

    def test_codes_stored_as_they_are_become_hashes(self):
        for wanted, left in (('00000000', self.CODES), (self.CODES[0], self.CODES[1:])):
            with self.subTest(wanted):
                self.store(self.CODES)
                self.assertIs(twofa._consume_backup_code(self.profile(), wanted), wanted in self.CODES)
                self.assertEqual([code for code in self.CODES if self.works(code)], left)
                self.assertTrue(all(identify_hasher(code) for code in self.profile().backup_codes))


@override_settings(DLUX_CONFIG={'is_configured': True, 'prevent_multiple_active_sessions': True})
class OneSessionEachTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user('sara', 'sara@example.org', 'testpass123')

    def signed_in(self, session=None):
        """A request right after ``login()``: who it is, is not stored yet."""
        request = RequestFactory().post('/')
        request.user = AnonymousUser()
        request.session = session or import_module(settings.SESSION_ENGINE).SessionStore()
        login(request, self.user, backend='django.contrib.auth.backends.ModelBackend')
        return request

    def alive(self, *requests):
        return [bool(type(request.session)(request.session.session_key).get('_auth_user_id')) for request in requests]

    def test_two_sign_ins_before_either_ends_the_other(self):
        for engine in ('django.contrib.sessions.backends.db', 'dlux.cache_sessions'):
            with self.subTest(engine), self.settings(SESSION_ENGINE=engine):
                first, second = self.signed_in(), self.signed_in()
                for request in (first, second):
                    enforce_single_active_session(request, self.user)
                self.assertEqual(self.alive(first, second), [False, True])

    def test_one_that_was_ended_ends_nobody(self):
        for engine in ('django.contrib.sessions.backends.db', 'dlux.cache_sessions'):
            with self.subTest(engine), self.settings(SESSION_ENGINE=engine):
                first, second = self.signed_in(), self.signed_in()
                for request in (first, second):
                    request.session.save()
                    sync_session_device_metadata(request)
                for request in (first, second):
                    enforce_single_active_session(request, self.user)
                self.assertEqual(self.alive(first, second), [True, False])

    def test_a_list_that_cannot_be_written_keeps_the_rule(self):
        def fails(*args, **kwargs):
            try:
                User.objects.raw('SELECT * FROM no_such_table')[0]
            except DatabaseError:
                pass

        first, second = self.signed_in(), self.signed_in()
        first.session.save()
        with patch('dlux.auth.trust.remember_request_presence', fails):
            enforce_single_active_session(second, self.user)
        self.assertEqual(self.alive(first, second), [False, True])

    def test_in_a_browser_somebody_else_was_signed_in_with(self):
        """``login()`` empties that session, and the new one has no key before it is stored."""
        omar = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        browser = Client()
        browser.force_login(omar)
        first = self.signed_in()
        first.session.save()
        second = self.signed_in(browser.session)
        self.assertIsNone(second.session.session_key)
        self.assertEqual(enforce_single_active_session(second, self.user), 1)
        self.assertEqual(self.alive(first, second), [False, True])


class ConnectedAccountTests(Base):
    def test_a_new_password_while_an_account_is_connected(self):
        user = self.user()
        same = User.objects.get(pk=user.pk)
        same.set_password(NEW)
        same.save()
        self.assertEqual(social.connect(user, 'google', claims()), 'state')
        self.assertFalse(SocialIdentity.objects.exists())
        self.assertEqual(social.connect(same, 'google', claims()), '')

    def test_somebody_becomes_staff_while_an_account_is_linked_by_its_address(self):
        user = self.user()
        real = social._existing_user_for

        def found(*args):
            answer = real(*args)
            staff = User.objects.get(pk=user.pk)
            staff.is_staff = True
            staff.save()
            return answer

        with patch.object(social, '_existing_user_for', found):
            self.assertEqual(self.resolve().code, 'state')
        self.assertFalse(SocialIdentity.objects.exists())
        self.assertEqual(self.resolve().code, 'staff')

    def test_a_backup_code_that_says_who_it_is_goes_into_the_log(self):
        user = self.user()
        user.profile.is_email_2fa_enabled = True
        user.profile.backup_codes = twofa._hash_backup_code_values(['11111111'])
        user.profile.save()
        client = self.sign_in_as(user)
        log = ActivityLog.objects.filter(action='UPDATE', model_name='2fa')
        self.assertNotIn('success', self.connect(client, current_password=PASSWORD, code='22222222').json())
        self.assertFalse(log.exists())
        self.assertTrue(self.connect(client, current_password=PASSWORD, code='11111111').json()['success'])
        self.assertEqual(log.get().details['method'], 'backup_code')


class ApprovalInTwoTabsTests(ClientAppCase):
    def setUp(self):
        super().setUp()
        self.client.get(self.ask())
        self.client.post(f"{reverse('login')}?next=/", {'username': 'sara', 'password': 'testpass123'})
        self.other_tab = Client()
        self.other_tab.cookies = self.client.cookies
        self.assertTrue(self.client.session[approval_session.SESSION_KEY])

    def opens_a_page(self, tab=None):
        return (tab or self.other_tab).get(reverse('user_profile')).status_code

    def test_the_other_tab_opens_a_page_while_the_answer_is_given(self):
        real, opened = client_apps.issue_code, []

        def issue_code(*args):
            opened.append(self.opens_a_page())
            return real(*args)

        with patch.object(client_apps, 'issue_code', issue_code):
            self.assertContains(self.client.post(self.ask(), {'decision': 'allow'}), 'data-dlux-client-return')
        self.assertEqual([*opened, self.opens_a_page()], [200, 200])
        self.assertNotIn(approval_session.SESSION_KEY, self.client.session)

    def test_the_answer_is_given_while_the_other_tab_waits_for_its_page(self):
        real, answered = profile.may_link_device, []

        def slow(*args):
            if not answered:
                answered.append(None)
                answered[0] = self.client.post(self.ask(), {'decision': 'allow'}).status_code
            return real(*args)

        with patch.object(profile, 'may_link_device', slow):
            self.assertEqual(self.opens_a_page(), 200)
        self.assertEqual((answered, self.opens_a_page()), ([200], 200))
