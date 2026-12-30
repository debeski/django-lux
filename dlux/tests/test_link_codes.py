"""A device linked by a QR code: the browser shows it, the app scans it, the person types the app's number."""

import base64
import re
import time
from datetime import timedelta
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux.auth import identity_check, link_codes, linked_devices
from dlux.links import profile_address
from dlux.models import ActivityLog, ClientApp, ClientGrant, LinkedDevice
from dlux.tests.client_app_case import APP_ID, CHALLENGE, VERIFIER, ClientAppCase, User
from dlux.translations import get_strings


class LinkCodeCase(ClientAppCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.page = reverse('link_device')

    def show(self, client=None, **data):
        """The page with the code: ``(the secret in the picture, the address that answers)``."""
        with patch('dlux.views.client_apps.qr_picture', return_value='UE5H') as picture:
            response = (client or self.client).post(self.page, {'decision': 'show', **data}, secure=True)
        self.assertEqual(response.status_code, 200, response.content[:300])
        address, _, secret = picture.call_args.args[0].partition('#link=')
        self.assertEqual(address, 'https://testserver' + reverse('client_link'))
        self.assertNotIn(secret, response.content.decode())
        return secret, re.search(r'data-dlux-link-wait="([^"]+)"', response.content.decode()).group(1)

    def scan(self, secret, **changes):
        return self.api.post(reverse('client_link'), {
            'link': secret, 'client_id': APP_ID, 'code_challenge': CHALLENGE, 'code_challenge_method': 'S256', **changes})

    def scanned(self, secret, **changes):
        response = self.scan(secret, **changes)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def fetch(self, code, **changes):
        return self.api.post(reverse('client_token'), {
            'grant_type': 'authorization_code', 'code': code, 'client_id': APP_ID, 'code_verifier': VERIFIER, **changes})

    def state(self, answer, client=None):
        return (client or self.client).get(answer, headers={'X-Requested-With': 'XMLHttpRequest'}).json()

    def answer(self, address, number, decision='allow', client=None, listed=None):
        listed = ' '.join(self.app.abilities) if listed is None else listed
        return (client or self.client).post(address, {'decision': decision, 'number': number, 'listed': listed})

    def link(self):
        """All the way: ``(LinkedDevice, raw token)``."""
        secret, address = self.show()
        got = self.scanned(secret)
        self.assertEqual(self.answer(address, got['number']).status_code, 200)
        answer = self.fetch(got['code'], device_name='iPhone').json()
        return LinkedDevice.objects.get(token_hash=linked_devices.digest(answer['access_token'])), answer['access_token']


class WholeWayTests(LinkCodeCase):
    def test_from_the_profile_to_a_token(self):
        self.give('people_read')
        self.may('auth.view_user')
        self.assertIn(f'href="{self.page}"', self.client.get(profile_address('devices')).content.decode())
        self.assertContains(self.client.get(self.page, secure=True), get_strings()['link_device_show'])
        self.assertFalse(ClientGrant.objects.exists(), 'opening the page makes no code')
        secret, address = self.show()
        self.assertEqual(self.state(address), {'state': 'open'})
        got = self.scanned(secret)
        self.assertEqual({name: got[name] for name in ('interval', 'username', 'expires_in')},
                         {'interval': 3, 'username': 'sara', 'expires_in': 299})
        self.assertRegex(got['number'], r'^[1-9]\d$')
        self.assertEqual(self.state(address), {'state': 'asks'})
        self.assertRefused(self.fetch(got['code']), 400, 'authorization_pending')
        asked = self.client.get(address).content.decode()
        self.assertIn(get_strings()['link_device_ask_title'], asked)
        self.assertIn('people_read', asked)
        self.assertNotIn('value="other"', asked)
        done = self.answer(address, got['number'])
        self.assertContains(done, get_strings()['client_allowed_title'])
        self.assertEqual(self.state(address), {'state': 'allowed'})
        with self.captureOnCommitCallbacks(execute=True):
            answer = self.fetch(got['code'], device_name='iPhone', redirect_uri='anything:/').json()
        self.assertEqual(answer['scope'], 'shop.people_read')
        self.assertIs(self.works(answer['access_token']), True)
        entry = ActivityLog.objects.get(action='APP_APPROVE')
        self.assertEqual((entry.user, entry.details['qr']), (self.user, True))
        self.assertEqual(len(self.told('app_connected')), 1)
        self.assertRefused(self.fetch(got['code']), 400, 'invalid_grant')

    def test_the_browser_learns_nothing_the_device_sent(self):
        secret, address = self.show()
        got = self.scanned(secret, device_name='iPhone, number 47', state='Evil')
        page = self.client.get(address).content.decode()
        for text in ('number 47', 'Evil', f'>{got["number"]}<', got['code'], secret):
            self.assertNotIn(text, page)

    def test_a_picture(self):
        response = self.client.post(self.page, {'decision': 'show'}, secure=True)
        picture = re.search(r'class="dlux-qr" src="data:image/png;base64,([^"]+)"', response.content.decode()).group(1)
        self.assertTrue(base64.b64decode(picture).startswith(b'\x89PNG'))
        self.assertIn('no-store', response['Cache-Control'])


class ScanTests(LinkCodeCase):
    def test_the_same_request_again_gets_the_same_answer(self):
        secret, address = self.show()
        first = self.scanned(secret)
        grant = ClientGrant.objects.get()
        again = self.scanned(secret)
        self.assertEqual((again['code'], again['number']), (first['code'], first['number']))
        self.assertEqual(ClientGrant.objects.get().expires_at, grant.expires_at)
        self.answer(address, first['number'])
        self.assertEqual(self.scanned(secret)['code'], first['code'])
        self.fetch(first['code'])
        self.assertRefused(self.scan(secret), 400, 'invalid_grant')

    def test_the_second_device_gets_nothing(self):
        secret, _address = self.show()
        self.scanned(secret)
        other = 'B' * 43
        self.assertRefused(self.scan(secret, code_challenge=other), 400, 'invalid_grant')
        desk = ClientApp.objects.create(name='Desk', app_id='com.example.desk')
        self.assertRefused(self.scan(secret, client_id=desk.app_id), 400, 'invalid_grant')

    def test_the_one_who_comes_second_in_the_same_moment(self):
        secret, _address = self.show()
        real, calls = link_codes.clean_app_id, []

        def somebody_else_first(value):
            if not calls:
                calls.append(1)
                self.scanned(secret, code_challenge='B' * 43)
            return real(value)

        with patch.object(link_codes, 'clean_app_id', somebody_else_first):
            self.assertRefused(self.scan(secret), 400, 'invalid_grant')
        self.assertEqual(ClientGrant.objects.get().code_challenge, 'B' * 43)

    def test_an_app_that_cannot_does_not_use_the_code_up(self):
        secret, _address = self.show()
        for client_id in ('com.example.unknown', 'x', ''):
            self.assertRefused(self.scan(secret, client_id=client_id), 403, 'app_not_linked')
        ClientApp.objects.update(is_active=False)
        self.assertRefused(self.scan(secret), 403, 'app_off')
        ClientApp.objects.update(is_active=True)
        self.scanned(secret)

    def test_only_who_has_a_code_learns_which_apps_are_linked(self):
        for client_id in (APP_ID, 'com.example.unknown'):
            self.assertRefused(self.scan('x' * 43, client_id=client_id), 400, 'invalid_grant')

    def test_what_is_missing(self):
        secret, _address = self.show()
        for changes in ({'link': ''}, {'code_challenge': 'short'}, {'code_challenge': ''}, {'code_challenge_method': 'plain'}):
            self.assertRefused(self.scan(secret, **changes), 400, 'invalid_request')
        self.scanned(secret)

    def test_wrong_tries_are_counted_and_a_right_one_is_never_refused(self):
        secret, _address = self.show()
        self.assertEqual([self.scan('wrong').status_code for _ in range(21)], [400] * 20 + [429])
        self.assertEqual(self.scan('wrong').json()['error'], 'slow_down')
        self.scanned(secret)

    def test_waiting_neither_spends_nor_counts(self):
        secret, address = self.show()
        got = self.scanned(secret)
        for _ in range(25):
            self.assertRefused(self.fetch(got['code']), 400, 'authorization_pending')
        self.answer(address, got['number'])
        self.assertEqual(self.fetch(got['code']).status_code, 200)

    def test_the_secret_buys_no_token(self):
        secret, address = self.show()
        self.assertRefused(self.fetch(secret), 400, 'invalid_grant')
        got = self.scanned(secret)
        self.answer(address, got['number'])
        self.assertRefused(self.fetch(secret), 400, 'invalid_grant')
        self.assertRefused(self.fetch(got['code'], code_verifier='W' * 43), 400, 'invalid_grant')
        self.assertFalse(LinkedDevice.objects.exists())

    def test_the_answer_is_for_an_app_only(self):
        """No session, no cookie, JSON; before the setup too."""
        secret, _address = self.show()
        response = self.scan(secret)
        self.assertFalse(response.cookies)
        self.assertIn('no-store', response['Cache-Control'])
        with override_settings(DLUX_CONFIG={'is_configured': False}):
            cache.clear()
            self.assertRefused(self.scan(secret), 503, 'temporarily_unavailable')

    def test_a_phones_own_camera(self):
        page = Client().get(reverse('client_link'))
        self.assertContains(page, get_strings()['link_device_camera_title'])
        self.assertContains(page, 'link_device.js')
        self.assertContains(page, 'nonce="')


class AnswerTests(LinkCodeCase):
    def test_a_wrong_number_can_be_corrected(self):
        secret, address = self.show()
        number = self.scanned(secret)['number']
        for wrong in ('', 'x', '9', str(110 - int(number)), '1e1', '9' * 5000):
            if wrong == number:
                continue
            response = self.answer(address, wrong)
            self.assertContains(response, get_strings()['link_device_wrong_number'], status_code=400)
        self.assertIsNone(ClientGrant.objects.get().approved_at)
        self.assertEqual(self.answer(address, number.translate(str.maketrans('0123456789', '٠١٢٣٤٥٦٧٨٩'))).status_code, 200)
        self.assertIsNotNone(ClientGrant.objects.get().approved_at)

    def test_before_anybody_scanned(self):
        secret, address = self.show()
        for response in (self.client.get(address), self.answer(address, '47')):
            self.assertContains(response, get_strings()['link_device_not_scanned'])
        self.assertContains(self.answer(address, '', decision='deny'), get_strings()['link_device_refused_title'])
        self.assertEqual(self.state(address), {'state': 'over'})
        self.assertEqual(self.scan(secret).status_code, 400)

    def test_not_mine(self):
        secret, address = self.show()
        got = self.scanned(secret)
        self.assertContains(self.answer(address, '', decision='deny'), get_strings()['link_device_refused_title'])
        self.assertRefused(self.fetch(got['code']), 400, 'invalid_grant')
        self.assertRefused(self.scan(secret), 400, 'invalid_grant')
        self.assertEqual(self.state(address), {'state': 'over'})
        self.assertContains(self.client.get(address), get_strings()['link_device_over'], status_code=410)

    def test_not_mine_while_a_scan_or_an_answer_is_under_way(self):
        """Both read the clock before the code ended, and write after it."""
        for scanned in (False, True):
            with self.subTest(scanned=scanned):
                secret, _ = self.show()
                if scanned:
                    self.scanned(secret)
                grant = ClientGrant.objects.get(used_at=None)
                with patch('django.utils.timezone.now', return_value=timezone.now() + timedelta(seconds=1)):
                    link_codes.refuse(grant)
                self.assertIs(link_codes.allow(grant), False)
                self.assertRefused(self.scan(secret), 400, 'invalid_grant')

    def test_not_mine_after_the_answer_changes_nothing(self):
        secret, address = self.show()
        got = self.scanned(secret)
        self.answer(address, got['number'])
        self.answer(address, '', decision='deny')
        self.assertEqual(self.fetch(got['code']).status_code, 200)
        self.assertEqual(self.state(address), {'state': 'allowed'})

    def test_only_the_session_that_made_it(self):
        secret, address = self.show()
        number = self.scanned(secret)['number']
        same_person, somebody = Client(), Client()
        same_person.force_login(self.user)
        somebody.force_login(User.objects.create_user('omar', 'omar@example.org', 'testpass123'))
        for client in (same_person, somebody):
            self.assertEqual(self.state(address, client), {'state': 'over'})
            self.assertEqual(self.answer(address, number, client=client).status_code, 410)
        self.assertEqual(Client().get(address).status_code, 302)
        for wrong in ('1', '1:x', 'x:y'):
            self.assertEqual(self.state(reverse('link_device_answer', args=[wrong])), {'state': 'over'})
        self.assertIsNone(ClientGrant.objects.get().approved_at)

    def test_what_was_added_meanwhile_is_read_first(self):
        secret, address = self.show()
        number = self.scanned(secret)['number']
        self.give('people_read')
        self.assertContains(self.answer(address, number, listed=''), get_strings()['link_device_ask_title'])
        self.assertIsNone(ClientGrant.objects.get().approved_at)
        self.assertContains(self.answer(address, number), get_strings()['client_allowed_title'])

    def test_a_code_that_ends_while_the_answer_is_sent(self):
        secret, address = self.show()
        number = self.scanned(secret)['number']
        with patch.object(link_codes, 'allow', side_effect=lambda grant: (linked_devices.lock_everyone(self.user), False)[1]):
            self.assertContains(self.answer(address, number), get_strings()['link_device_over'], status_code=410)
        self.assertFalse(ActivityLog.objects.filter(action='APP_APPROVE').exists())


class EndTests(LinkCodeCase):
    def later(self, seconds):
        now = timezone.now()
        return patch('django.utils.timezone.now', return_value=now + timedelta(seconds=seconds))

    def test_the_three_times(self):
        secret, address = self.show()
        with self.later(121):
            self.assertEqual(self.state(address), {'state': 'over'})
            self.assertRefused(self.scan(secret), 400, 'invalid_grant')
        with self.later(110):
            got = self.scanned(secret)
        with self.later(400):
            self.assertEqual(self.answer(address, got['number']).status_code, 200)
        with self.later(690):
            self.assertEqual(self.fetch(got['code']).status_code, 200)

    def test_too_late_to_answer_and_to_fetch(self):
        secret, address = self.show()
        got = self.scanned(secret)
        with self.later(301):
            self.assertEqual(self.answer(address, got['number']).status_code, 410)
            self.assertRefused(self.fetch(got['code']), 400, 'invalid_grant')
        secret, address = self.show()
        got = self.scanned(secret)
        self.answer(address, got['number'])
        with self.later(302):
            self.assertRefused(self.fetch(got['code']), 400, 'invalid_grant')

    def test_a_new_code_ends_the_one_before(self):
        first, address = self.show()
        got = self.scanned(first)
        second, _address = self.show()
        self.assertEqual(self.state(address), {'state': 'over'})
        self.assertRefused(self.fetch(got['code']), 400, 'invalid_grant')
        self.scanned(second)
        self.assertEqual(ClientGrant.objects.count(), 1)

    def test_an_allowed_code_stays_for_its_app(self):
        secret, address = self.show()
        got = self.scanned(secret)
        self.answer(address, got['number'])
        self.show()
        self.assertEqual(self.fetch(got['code']).status_code, 200)

    def test_what_happens_to_the_account_or_the_app(self):
        def new_password():
            self.user.set_password('another-pass-9')
            self.user.save()

        def past_the_signals():
            User.objects.filter(pk=self.user.pk).update(password='x')

        for name, change in (
            ('password', new_password), ('sql', past_the_signals), ('role', lambda: linked_devices.lock_everyone(self.user)),
            ('app', lambda: linked_devices.sign_out_everyone(app=self.app)),
            ('app off', lambda: ClientApp.objects.update(is_active=False)),
            ('account off', lambda: User.objects.filter(pk=self.user.pk).update(is_active=False)),
        ):
            for allowed in (False, True):
                with self.subTest(name, allowed=allowed):
                    cache.clear()
                    ClientApp.objects.update(is_active=True)
                    self.user = User.objects.get(pk=self.user.pk)
                    self.user.is_active = True
                    self.user.set_password('testpass123')
                    self.user.save()
                    self.client.force_login(self.user)
                    secret, address = self.show()
                    got = self.scanned(secret)
                    if allowed:
                        self.answer(address, got['number'])
                    change()
                    self.assertRefused(self.fetch(got['code']), 400, 'invalid_grant')
                    self.assertFalse(LinkedDevice.objects.exists())

    def test_a_new_password_before_the_scan(self):
        secret, _address = self.show()
        User.objects.filter(pk=self.user.pk).update(password='x')
        self.assertRefused(self.scan(secret), 400, 'invalid_grant')


class WhoMakesOneTests(LinkCodeCase):
    def old_session(self, client=None):
        """Signed in long ago, and nothing typed since."""
        session = (client or self.client).session
        for key in (identity_check.SIGNED_IN_KEY, 'dlux_password_typed'):
            session.pop(key, None)
        session.save()

    def test_an_old_session_types_the_password_once(self):
        self.old_session()
        self.assertContains(self.client.get(self.page, secure=True), 'name="current_password"')
        for password in ('', 'wrong'):
            response = self.client.post(self.page, {'decision': 'show', 'current_password': password}, secure=True)
            self.assertEqual(response.status_code, 400)
        self.assertFalse(ClientGrant.objects.exists())
        self.show(current_password='testpass123')
        self.show()

    def test_new_codes_make_the_ten_minutes_no_longer(self):
        self.old_session()
        self.show(current_password='testpass123')
        session = self.client.session
        session['dlux_link_code_confirmed'] = {'user': self.user.pk, 'at': time.time() - 540}
        session.save()
        before = session['dlux_link_code_confirmed']
        self.show()
        self.assertEqual(self.client.session['dlux_link_code_confirmed'], before)
        # Nor does a sign-in a moment ago, which asked nothing here.
        self.client.logout()
        self.client.force_login(self.user)
        self.show()
        self.assertNotIn('dlux_link_code_confirmed', self.client.session)

    def test_a_question_asked_for_the_first_time_is_no_mistake(self):
        self.old_session()
        page = self.client.post(self.page, {'decision': 'show'}, secure=True)
        self.assertContains(page, 'name="current_password"')
        self.assertNotContains(page, 'is-invalid')

    def test_the_second_factor_is_not_asked_for_every_new_code(self):
        self.old_session()
        with patch('dlux.auth.identity_check.second_factor_on', return_value=True), \
                patch('dlux.forms.connections.second_factor_on', return_value=True, create=True):
            self.client.post(self.page, {'decision': 'show', 'current_password': 'testpass123'}, secure=True)
        self.assertNotIn('dlux_link_code_confirmed', self.client.session)
        self.show(current_password='testpass123')
        self.assertIn('dlux_link_code_confirmed', self.client.session)
        self.old_session()
        self.show()
        session = self.client.session
        session['dlux_link_code_confirmed'] = {'user': self.user.pk, 'at': time.time() - 601}
        session.save()
        self.assertContains(self.client.post(self.page, {'decision': 'show'}, secure=True), 'name="current_password"')

    def test_an_account_without_a_password(self):
        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)
        self.old_session()
        page = self.client.get(self.page, secure=True)
        self.assertContains(page, f"{reverse('confirm_identity')}?next=%2F")
        self.assertContains(self.client.post(self.page, {'decision': 'show'}, secure=True), f"{reverse('confirm_identity')}?next=%2F")
        self.assertFalse(ClientGrant.objects.exists())

    def test_a_site_without_an_app(self):
        ClientApp.objects.update(is_active=False)
        self.assertNotIn(self.page, self.client.get(profile_address('devices')).content.decode())
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(self.page, secure=True).status_code, 403)
        ClientApp.objects.all().delete()
        admin = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        self.client.force_login(admin)
        self.assertIn(self.page, self.client.get(profile_address('devices')).content.decode())
        self.assertEqual(self.client.get(self.page, secure=True).status_code, 200)

    @override_settings(ALLOWED_HOSTS=['*'])
    def test_without_https_the_picture_holds_only_the_address(self):
        for host in ('192.0.2.20', '192.0.2.20:8080', 'shop.example'):
            for method in (self.client.get, self.client.post):
                with self.subTest(host, method=method.__name__), \
                        patch('dlux.views.client_apps.qr_picture', return_value='UE5H') as picture:
                    response = method(self.page, headers={'Host': host})
                    self.assertContains(response, get_strings()['link_device_address_title'])
                    self.assertContains(response, f'enter http://{host} there')
                    self.assertNotContains(response, get_strings()['link_device_show'])
                    picture.assert_called_once_with(f"http://{host}{reverse('client_link')}")
        self.assertFalse(ClientGrant.objects.exists())
        with override_settings(DEBUG=True):
            self.assertContains(self.client.get(self.page), get_strings()['link_device_show'])

    @override_settings(ALLOWED_HOSTS=['*'])
    def test_an_address_of_this_computer_is_no_use_to_a_phone(self):
        for host in ('localhost', 'localhost:8000', 'crm.localhost', '127.0.0.1:81', '[::1]:81'):
            for secure in (False, True):
                with self.subTest(host, secure=secure):
                    response = self.client.post(self.page, {'decision': 'show'}, headers={'Host': host}, secure=secure)
                    self.assertContains(response, f"Only this computer can open {'https' if secure else 'http'}://{host}.")
                    self.assertNotContains(response, 'data:image/png')
        self.assertFalse(ClientGrant.objects.exists())

    def test_who_is_not_signed_in(self):
        self.assertIn(reverse('login'), Client().get(self.page).headers['Location'])
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.user)
        self.assertEqual(browser.post(self.page, {'decision': 'show'}, secure=True).status_code, 403)

    def test_an_app_cannot_make_or_answer_one(self):
        _device, raw = self.link()
        _secret, address = self.show()
        for url in (self.page, address):
            self.assertRefused(self.call(raw, url), 403, 'forbidden')

    def test_a_code_somebody_waits_for_is_not_somebody_who_uses_the_app(self):
        """People are told of new abilities only once they have allowed the app."""
        from dlux.auth.app_abilities import _people_of

        secret, address = self.show()
        got = self.scanned(secret)
        self.assertEqual(list(_people_of(self.app)), [])
        self.answer(address, got['number'])
        self.assertEqual(list(_people_of(self.app)), [self.user.pk])

    def test_the_browser_session_goes_on(self):
        before = Session.objects.count()
        self.link()
        self.assertEqual(Session.objects.count(), before)
        self.assertEqual(self.client.get(reverse('user_profile')).status_code, 200)
