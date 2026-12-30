"""How an app signs in: its addresses, the approval page, who is at the browser, the code and the token."""

import html
import re
import time
from datetime import timedelta
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, override_settings
from django.urls import Resolver404, include, path, reverse
from django.utils import timezone
from django.utils.http import urlencode

from dlux.auth import approval_session, client_apps, identity_check, linked_devices, return_addresses, typed_password
from dlux.links import profile_address
from dlux.models import ActivityLog, ClientApp, ClientGrant, DluxNotification, LinkedDevice, TrustedDevice
from dlux.tests.client_app_case import APP_ID, RETURN, ClientAppCase, User
from dlux.translations import get_strings
from dlux.views.registration import _public_auth_context

SITE = 'http://testserver'
DENIED = f'{RETURN}?error=access_denied&state=s1&iss=http%3A%2F%2Ftestserver'

urlpatterns = [path('staff/', include('dlux.urls')), path('', lambda request: HttpResponse('shop'))]


class AddressTests(SimpleTestCase):
    def test_an_app_id_is_a_reversed_domain_name(self):
        for value in ('com.example.app', ' com.example.my-app2 ', 'ly.dlux.cloud', 'a.b'):
            with self.subTest(value):
                self.assertEqual(return_addresses.clean_app_id(value), value.strip())
        for value in (
            '', None, 'app', 'Com.Example', 'com..app', '.com.app', 'com.app.', 'com.app/x', 'com.app:', 'javascript:x', '1com.app',
            'com.exämple', 'com.example_app', 'com.' + 'a' * 100, 'com.example\n.app', 'com.example.app\n.x',
        ):
            with self.subTest(value), self.assertRaises(ValueError):
                return_addresses.clean_app_id(value)

    def test_the_two_ways_back(self):
        for uri in (RETURN, 'http://127.0.0.1:5123/signin', 'http://[::1]:65535/signin'):
            with self.subTest(uri):
                self.assertTrue(return_addresses.return_address_allowed(APP_ID, uri))
        for uri in (
            '', 'com.example.app:/signin2', 'com.example.app:/signin\n', ' com.example.app:/signin', 'com.example.app://signin',
            'com.example.app:/signin?x=1', 'com.example.app2:/signin', 'COM.EXAMPLE.APP:/signin', 'http://127.0.0.1/signin',
            'http://127.0.0.1:0/signin', 'http://127.0.0.1:65536/signin', 'http://127.0.0.1:99999/signin', 'http://127.0.0.1:80/',
            'http://127.0.0.1:80/signin/', 'http://127.0.0.1:80/signin#x', 'http://localhost:80/signin', 'https://127.0.0.1:80/signin',
            'http://127.0.0.1:80@evil.example/signin', 'http://127.0.0.1.evil.example:80/signin', 'https://evil.example/signin',
            'http://127.0.0.1:٨٠/signin', 'javascript:alert(1)',
        ):
            with self.subTest(uri):
                self.assertFalse(return_addresses.return_address_allowed(APP_ID, uri))

    def test_the_way_back_escapes_and_leaves_out_what_is_empty(self):
        self.assertEqual(return_addresses.return_url(RETURN, code='a&b', state='', iss='https://e.org'),
                         f'{RETURN}?code=a%26b&iss=https%3A%2F%2Fe.org')


class MetadataTests(ClientAppCase):
    ADDRESS = '/.well-known/oauth-authorization-server'

    def test_an_app_that_has_only_the_address_finds_everything(self):
        for urlconf, root in (('dlux.tests.test_client_apps', '/staff/'), ('dlux.urls', '/')):
            with self.subTest(root), override_settings(ROOT_URLCONF=urlconf):
                response = self.api.get(self.ADDRESS)
                self.assertEqual(response.status_code, 200)
                answer = response.json()
                self.assertEqual((answer['issuer'], answer['dlux_root']), (SITE, f'{SITE}{root}'))
                for name, end in (('authorization', 'authorize'), ('token', 'token'), ('revocation', 'revoke')):
                    self.assertEqual(answer[f'{name}_endpoint'], f'{SITE}{root}accounts/apps/{end}/')
                self.assertEqual(reverse('client_account'), f'{root}sys/api/account/')
                self.assertTrue(answer['authorization_response_iss_parameter_supported'])
                self.assertFalse(response.cookies)

    def test_it_says_nothing_about_the_apps_or_the_version(self):
        text = self.api.get(self.ADDRESS).content.decode()
        for word in (APP_ID, 'Phone', 'version'):
            self.assertNotIn(word, text)

    def test_other_methods_and_a_site_not_set_up(self):
        response = self.api.post(self.ADDRESS)
        self.assertRefused(response, 405, 'request_failed')
        self.assertEqual(response['Allow'], 'GET, HEAD')
        with override_settings(DLUX_CONFIG={'is_configured': False}):
            self.assertRefused(self.api.get(self.ADDRESS), 503, 'temporarily_unavailable')

    def test_a_projects_own_answer_comes_first(self):
        own = type('urls', (), {'urlpatterns': [
            path('.well-known/oauth-authorization-server', lambda request: HttpResponse('mine')), *urlpatterns]})
        with override_settings(ROOT_URLCONF=own):
            self.assertEqual(self.client.get(self.ADDRESS).content, b'mine')


class ApprovalTests(ClientAppCase):
    def test_a_stranger_signs_in_first_and_comes_back(self):
        response = self.client.get(self.ask())
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])
        self.assertIn('client_id', response['Location'])

    def test_the_page_names_the_app_and_asks(self):
        self.give('people_read', 'people_write')
        self.may('auth.view_user')
        self.client.force_login(self.user)
        response = self.client.get(self.ask())
        for text in ('Phone', 'sara', 'cannot check that this is really Phone', 'unused: 90.'):
            self.assertContains(response, text)
        # Only what works for this person now.
        self.assertEqual([line['name'] for line in response.context['abilities']], ['shop.people_read'])
        self.assertTrue(response.context['more_later'])
        self.assertNotContains(response, 'ordinary person')
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(ClientGrant.objects.exists())

    def test_a_superuser_reads_what_they_are_here(self):
        self.client.force_login(User.objects.create_superuser('root', 'root@example.org', 'testpass123'))
        self.assertContains(self.client.get(self.ask()), 'ordinary person')

    def test_a_wrong_app_id_or_address_gets_no_way_back(self):
        self.client.force_login(self.user)
        for changes in (
            {'client_id': 'x'}, {'client_id': None}, {'redirect_uri': 'https://evil.example/'}, {'redirect_uri': None},
            {'client_id': 'com.example.other'},
        ):
            with self.subTest(changes):
                for method in ('get', 'post'):
                    response = getattr(self.client, method)(self.ask(**changes), {'decision': 'allow'} if method == 'post' else {})
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.context['return_url'], '')
                    self.assertNotContains(response, 'evil.example', status_code=400)
        self.assertFalse(ClientGrant.objects.exists())

    def test_an_app_that_is_switched_off(self):
        ClientApp.objects.update(is_active=False)
        self.client.force_login(self.user)
        response = self.client.get(self.ask())
        self.assertContains(response, 'switched this app off for now', status_code=403)
        self.assertEqual(response.context['return_url'], '')

    def test_a_bad_request_goes_back_with_its_reason(self):
        self.client.force_login(self.user)
        for changes, code in (
            ({'response_type': 'token'}, 'unsupported_response_type'), ({'code_challenge': None}, 'invalid_request'),
            ({'code_challenge_method': 'plain'}, 'invalid_request'), ({'code_challenge': 'short'}, 'invalid_request'),
        ):
            with self.subTest(changes):
                response = self.client.post(self.ask(**changes), {'decision': 'allow'})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.way_back(response), {'error': code, 'state': 's1', 'iss': SITE})
        self.assertFalse(ClientGrant.objects.exists())

    def test_what_the_app_asks_for_changes_nothing(self):
        self.client.force_login(self.user)
        response = self.client.get(self.ask(scope='shop.own_note shop.people_read nonsense'))
        self.assertEqual((response.status_code, response.context['abilities']), (200, []))

    def test_a_state_comes_back_whole(self):
        self.client.force_login(self.user)
        state = 'a b&c=d/é' * 200
        for decision in ('allow', 'deny'):
            response = self.client.post(self.ask(state=state), {'decision': decision})
            self.assertEqual(self.way_back(response)['state'], state)

    def test_a_program_on_the_same_computer(self):
        self.client.force_login(self.user)
        uri = 'http://127.0.0.1:5123/signin'
        response = self.client.post(self.ask(redirect_uri=uri), {'decision': 'allow'})
        self.assertTrue(response.context['return_url'].startswith(f'{uri}?code='))
        self.assertEqual(self.exchange(self.way_back(response)['code'], redirect_uri=uri).status_code, 200)

    def test_what_was_added_while_the_page_was_open_is_shown_first(self):
        self.may('auth.view_user', 'auth.view_group')
        self.give('people_read')
        self.client.force_login(self.user)
        listed = self.client.get(self.ask()).context['listed']
        self.give('groups_read')
        response = self.client.post(self.ask(), {'decision': 'allow', 'listed': listed})
        self.assertRedirects(response, self.ask(), fetch_redirect_response=False)
        self.assertFalse(ClientGrant.objects.exists())
        page = self.client.get(self.ask())
        self.assertEqual(len(page.context['abilities']), 2)
        self.assertContains(page, f'name="listed" value="{page.context["listed"]}"')
        # Less than was shown needs no second look.
        self.take('people_read')
        response = self.client.post(self.ask(), {'decision': 'allow', 'listed': page.context['listed']})
        self.assertContains(response, 'data-dlux-client-return')

    def test_the_form_is_sent_once(self):
        # Twice on a page, each script would take the first click for a second one.
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.ask()), 'prevent_double_submit.js', count=1)

    def test_refusing_shares_nothing(self):
        self.client.force_login(self.user)
        for data in ({'decision': 'deny'}, {}):
            response = self.client.post(self.ask(), data)
            self.assertEqual(response.context['return_url'], DENIED)
        self.assertFalse(ClientGrant.objects.exists())

    def test_approving_needs_the_csrf_token(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.user)
        with self.modify_settings(MIDDLEWARE={'append': 'django.middleware.csrf.CsrfViewMiddleware'}):
            self.assertEqual(browser.post(self.ask(), {'decision': 'allow'}).status_code, 403)

    def test_the_answer_is_a_link_and_is_recorded(self):
        self.client.force_login(self.user)
        response = self.client.post(self.ask(), {'decision': 'allow'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{RETURN}?code=')
        self.assertContains(response, 'data-dlux-client-return')
        entry = ActivityLog.objects.get(action='APP_APPROVE')
        self.assertEqual((entry.user, entry.category), (self.user, 'audit'))
        back = self.way_back(response)
        self.assertEqual((back['state'], back['iss']), ('s1', SITE))
        self.assertFalse(ClientGrant.objects.filter(code_hash=back['code']).exists())
        self.assertNotIn(back['code'], str(list(ActivityLog.objects.values())))


class NotLinkedTests(ClientAppCase):
    def setUp(self):
        super().setUp()
        self.app.delete()
        self.root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')

    def test_a_person_reads_whom_to_ask(self):
        self.client.force_login(self.user)
        response = self.client.get(self.ask(scope='shop.own_note'))
        self.assertContains(response, 'not linked to this site yet', status_code=403)
        self.assertNotContains(response, 'value="link"', status_code=403)
        response = self.client.post(self.ask(), {'decision': 'link'})
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('dlux_app_to_link', self.client.session)

    def test_a_superuser_goes_to_the_form_with_what_the_app_asked_for(self):
        self.client.force_login(self.root)
        address = self.ask(scope='shop.people_read shop.own_note shop.gone')
        self.assertContains(self.client.get(address), 'value="link"', status_code=403)
        self.assertNotIn('dlux_app_to_link', self.client.session)
        response = self.client.post(address, {'decision': 'link'})
        self.assertRedirects(response, f"{reverse('options_view')}#dlux-links-add", fetch_redirect_response=False)
        kept = self.client.session['dlux_app_to_link']
        self.assertEqual((kept['app_id'], kept['asked']), (APP_ID, ['shop.people_read', 'shop.own_note']))
        self.assertFalse(ClientApp.objects.exists())

    def test_linking_makes_the_session_an_ordinary_one(self):
        self.client.get(self.ask())
        self.client.post(reverse('login'), {'username': 'root', 'password': 'testpass123'})
        self.assertTrue(self.client.session.get(approval_session.SESSION_KEY))
        self.client.post(self.ask(), {'decision': 'link'})
        self.client.get(reverse('options_view'))
        self.assertNotIn(approval_session.SESSION_KEY, self.client.session)
        self.assertIn('dlux_app_to_link', self.client.session)


class ApprovalSessionTests(ClientAppCase):
    """A browser that signs in only to let an app in: over after the answer, and it ends no other session."""

    def setUp(self):
        super().setUp()
        self.desk = Client()
        self.desk.force_login(self.user)

    def sign_in_on_the_phone(self, address=None):
        address = address or self.ask()
        self.client.get(address)
        response = self.client.post(f"{reverse('login')}?{urlencode({'next': address})}", {'username': 'sara', 'password': 'testpass123'})
        self.assertRedirects(response, address, fetch_redirect_response=False)

    def one_session_each(self):
        return override_settings(DLUX_CONFIG={'is_configured': True, 'prevent_multiple_active_sessions': True})

    def at_the_desk(self):
        return self.desk.get(reverse('user_profile')).status_code == 200

    def test_it_is_over_after_the_answer(self):
        for decision in ('allow', 'deny'):
            with self.subTest(decision):
                self.sign_in_on_the_phone()
                self.assertEqual(self.client.get(self.ask()).status_code, 200)
                self.assertContains(self.client.post(self.ask(), {'decision': decision}), 'data-dlux-client-return')
                self.assertNotIn('_auth_user_id', self.client.session)
        self.assertTrue(self.at_the_desk())

    def test_a_browser_that_was_signed_in_before_stays_signed_in(self):
        self.desk.get(self.ask())
        self.desk.post(self.ask(), {'decision': 'allow'})
        self.assertTrue(self.at_the_desk())

    def test_the_page_at_the_desk_goes_on(self):
        with self.one_session_each():
            self.sign_in_on_the_phone()
            self.client.post(self.ask(), {'decision': 'allow'})
            self.assertTrue(self.at_the_desk())

    def test_any_other_page_makes_it_an_ordinary_session(self):
        with self.one_session_each():
            self.sign_in_on_the_phone()
            self.assertTrue(self.at_the_desk())
            self.assertEqual(self.client.get(reverse('user_profile')).status_code, 200)
            self.assertFalse(self.at_the_desk())
            self.client.post(self.ask(), {'decision': 'allow'})
            self.assertIn('_auth_user_id', self.client.session)

    def test_what_the_page_loads_by_itself_does_not(self):
        from django.urls import get_resolver

        self.assertLessEqual(approval_session._ITS_ROUTES, {key for key in get_resolver('dlux.urls').reverse_dict if isinstance(key, str)})
        with self.one_session_each():
            self.sign_in_on_the_phone()
            page = self.client.get(self.ask()).content.decode()
            pieces = set(re.findall(r'(?:src|href)="(/sys/[^"]+)"', page))
            self.assertGreaterEqual(len(pieces), 2)
            for address in pieces:
                self.assertEqual(self.client.get(address).status_code, 200, address)
            self.client.get('/favicon.ico')
            # Whoever sends the header by hand is a visitor there.
            image = {'Sec-Fetch-Dest': 'image'}
            self.assertRedirects(
                self.client.get(reverse('user_profile'), headers=image), f"{reverse('login')}?next={reverse('user_profile')}",
                fetch_redirect_response=False)
            self.assertTrue(self.at_the_desk())
            self.assertEqual(self.client.get(self.ask()).status_code, 200)
            self.client.post(reverse('update_preferences'), {'theme': 'dark'}, headers=image)
            self.assertFalse(self.at_the_desk())

    def test_without_https_a_browser_says_only_what_it_accepts(self):
        style, page = 'text/css,*/*;q=0.1', 'text/html,application/xhtml+xml,*/*;q=0.8'
        with self.one_session_each():
            self.sign_in_on_the_phone()
            for accept in (style, 'image/avif,image/webp,*/*;q=0.8', '*/*'):
                self.client.get(reverse('user_profile'), headers={'Accept': accept})
                self.assertTrue(self.at_the_desk(), accept)
            self.assertTrue(self.client.session[approval_session.SESSION_KEY])
            # The header that says it better counts more.
            self.client.get(reverse('user_profile'), headers={'Accept': style, 'Sec-Fetch-Dest': 'document'})
            self.assertFalse(self.at_the_desk())
        with self.one_session_each():
            self.sign_in_on_the_phone()
            self.client.get(reverse('user_profile'), headers={'Accept': page})
            self.assertFalse(self.at_the_desk())

    def test_a_piece_sent_on_to_the_sign_in_page_stays_there(self):
        self.sign_in_on_the_phone()
        answer = self.client.get(reverse('user_profile'), headers={'Sec-Fetch-Dest': 'style'}, follow=True)
        self.assertEqual((answer.status_code, len(answer.redirect_chain)), (200, 1))

    def test_the_weather_and_a_proof_at_google_leave_it_as_it_is(self):
        with self.one_session_each():
            self.sign_in_on_the_phone()
            self.client.get(reverse('weather_current'), headers={'Sec-Fetch-Dest': 'empty'})
            for name in ('confirm_with_provider', 'social_callback', 'social_status', 'social_finish'):
                self.client.get(reverse(name, args=['google']))
            self.client.post(reverse('confirm_with_provider', args=['google']))
            self.assertTrue(self.at_the_desk())
            self.assertTrue(self.client.session[approval_session.SESSION_KEY])

    def test_the_bare_address_of_the_site_leads_home(self):
        config = {'is_configured': True, 'public_index': {'enabled': True, 'mode': 'separate'}}
        with override_settings(DLUX_CONFIG=config):
            for path_info in ('/', '/favicon.ico'):
                self.client.logout()
                self.sign_in_on_the_phone()
                request = RequestFactory().get(path_info)
                request.session, request.user = self.client.session, self.user
                with patch('dlux.auth.approval_session.resolve', side_effect=Resolver404):
                    self.assertEqual(approval_session.becomes_ordinary(request), path_info == '/')
                self.assertEqual(request.user.is_authenticated, path_info == '/')

    def test_a_script_of_the_page_makes_it_ordinary_too(self):
        with self.one_session_each():
            self.sign_in_on_the_phone()
            self.client.get(reverse('user_profile'), headers={'Sec-Fetch-Dest': 'empty'})
            self.assertFalse(self.at_the_desk())

    def test_it_is_over_when_the_app_cannot_be_answered(self):
        for change in ('wrong', 'off', 'gone'):
            address = self.ask(redirect_uri='https://evil.example/') if change == 'wrong' else self.ask()
            self.sign_in_on_the_phone(address)
            if change == 'off':
                ClientApp.objects.update(is_active=False)
            elif change == 'gone':
                self.app.delete()
            with self.subTest(change):
                self.assertEqual(self.client.get(address).status_code, 400 if change == 'wrong' else 403)
                self.assertNotIn('_auth_user_id', self.client.session)
        # Who was signed in at the site before stays signed in.
        self.desk.get(self.ask())
        self.assertTrue(self.at_the_desk())

    def test_a_session_that_ran_out_does_not_lose_the_app(self):
        config = {'is_configured': True, 'inactivity_timeout_enabled': True, 'inactivity_timeout_minutes': 10,
                  'prevent_multiple_active_sessions': True}
        sign_in = f"{reverse('login')}?{urlencode({'next': self.ask()})}"
        with override_settings(DLUX_CONFIG=config):
            self.client.force_login(self.user)
            session = self.client.session
            session.update({'dlux_session_started_at': 1, 'dlux_last_activity': 1})
            session.save()
            self.assertRedirects(self.client.get(self.ask()), sign_in, fetch_redirect_response=False)
            self.assertTrue(self.client.session[approval_session.SESSION_KEY])
            # Ended by a sign-in elsewhere.
            phone = Client()
            phone.post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
            Client().post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
            self.assertRedirects(phone.get(self.ask()), sign_in, fetch_redirect_response=False)
            self.assertEqual(phone.get(sign_in).status_code, 200)
            # The page's own clock goes the same way.
            self.client.force_login(self.user)
            here = html.escape(self.ask())
            self.assertContains(self.client.get(self.ask()), f'data-dlux-idle-return="{here}"')
            self.assertRedirects(
                self.client.post(reverse('logout'), {'next': self.ask()}), self.ask(), fetch_redirect_response=False)

    def test_the_welcome_window_waits_for_a_page_of_the_site(self):
        self.desk.get(self.ask())
        self.assertNotContains(self.desk.get(self.ask()), 'data-dlux-auto-open')
        self.assertContains(self.desk.get(reverse('user_profile')), 'data-dlux-auto-open')

    def test_an_ordinary_sign_in_still_ends_the_others(self):
        with self.one_session_each():
            Client().post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
            self.assertFalse(self.at_the_desk())

    def test_another_account(self):
        User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        self.assertContains(self.desk.get(self.ask()), 'value="other"')
        response = self.desk.post(self.ask(), {'decision': 'other'})
        self.assertRedirects(response, self.ask(), fetch_redirect_response=False)
        self.assertNotIn('_auth_user_id', self.desk.session)
        self.desk.get(self.ask())
        self.desk.post(reverse('login'), {'username': 'omar', 'password': 'testpass123'})
        self.assertContains(self.desk.get(self.ask()), 'omar')

    def test_a_visitor_who_never_signs_in_leaves_no_trace_in_others(self):
        before = Session.objects.count()
        self.client.get(self.ask())
        self.assertLessEqual(Session.objects.count(), before + 1)
        self.client.get(reverse('login'))
        self.assertEqual(self.client.get(self.ask()).status_code, 302)


class LanguageTests(ClientAppCase):
    """What a person reads is in one language: their own."""

    def test_the_pages_and_the_notice(self):
        self.may('auth.view_user')
        self.give('people_read')
        for default, own in (('en', 'ar'), ('ar', 'en')):
            mine, other = get_strings(own), get_strings(default)
            config = {'is_configured': True, 'default_language': default}
            with self.subTest(own), override_settings(DLUX_CONFIG=config, DEBUG=True):
                self.user.profile.preferences = {'language': own}
                self.user.profile.save()
                self.client.force_login(self.user)
                for address, keys in (
                    (self.ask(), ('client_ask_title', 'client_may_write', 'client_may_not')),
                    (reverse('link_device'), ('link_device', 'link_device_show')),
                ):
                    page = html.unescape(self.client.get(address, follow=True).content.decode())
                    self.assertIn(f'lang="{own}"', page)
                    body = re.sub(r'(?s)<script.*?</script>', '', page)
                    for key in keys:
                        self.assertIn(mine[key], body, address)
                        self.assertNotIn(other[key], body, address)
                code, _state = self.approve()
                self.assertEqual(self.exchange(code, device_name='Pixel').status_code, 200)
                self.assertEqual(
                    self.told('app_connected')[-1],
                    mine['account_notice_app_connected_message'].format(app='Phone', device='Pixel'))
                DluxNotification.objects.all().delete()
                LinkedDevice.objects.all().delete()

    def test_the_buttons_of_a_page_still_choose_its_language(self):
        config = {'is_configured': True, 'default_language': 'en', 'login': {'privacy_policy_enabled': True}}
        self.user.profile.preferences = {'language': 'en'}
        self.user.profile.save()
        self.client.force_login(self.user)
        with override_settings(DLUX_CONFIG=config):
            request = RequestFactory().get('/', {'lang': 'ar'})
            request.session, request.user = self.client.session, self.user
            self.assertEqual(_public_auth_context(request)['public_auth_language'], 'ar')
            request.GET = {}
            self.assertEqual(_public_auth_context(request)['public_auth_language'], 'en')


class WhoIsThereTests(ClientAppCase):
    """An open session is not enough to let an app in: a fresh sign-in, or proof."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def allow(self, **data):
        listed = ' '.join(self.app.abilities)
        return self.client.post(self.ask(), {'decision': 'allow', 'listed': listed, **data})

    def assertAsks(self, response, *fields, status=400):
        self.assertEqual(response.status_code, status)
        self.assertEqual(list(response.context['form'].fields), list(fields))
        self.assertFalse(ClientGrant.objects.exists())

    def test_a_fresh_sign_in_is_not_asked_again(self):
        response = self.client.get(self.ask())
        self.assertIsNone(response.context['form'])
        self.assertNotContains(response, 'name="current_password"')
        self.assertContains(self.allow(), 'data-dlux-client-return')

    def test_ten_minutes_of_this_session_and_this_person_count(self):
        for mark, fresh in (
            ({'user': self.user.pk, 'at': time.time() - 590}, True), ({'user': self.user.pk, 'at': time.time() - 610}, False),
            ({'user': self.user.pk + 1, 'at': time.time()}, False), ({'user': self.user.pk, 'at': time.time() + 60}, False),
            ('x', False), (None, False),
        ):
            with self.subTest(mark):
                self.later(**{identity_check.SIGNED_IN_KEY: mark})
                self.assertIs(self.client.get(self.ask()).context['form'] is None, fresh)

    def test_somebody_elses_fresh_sign_in_does_not_help_an_old_session(self):
        self.later()
        Client().force_login(self.user)
        self.assertAsks(self.allow(), 'current_password', status=200)

    def test_a_real_sign_in_leaves_the_mark(self):
        browser = Client()
        browser.post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
        self.assertEqual(browser.session[identity_check.SIGNED_IN_KEY]['user'], self.user.pk)
        self.assertIsNone(browser.get(self.ask()).context['form'])

    def test_a_trusted_browser_skipped_the_second_factor(self):
        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save()
        trusted = TrustedDevice.objects.create(
            user=self.user, token_hash='t', trusted_until=timezone.now() + timedelta(days=1))
        browser = Client()
        with patch('dlux.views.twofa.trust_get_trusted_device_for_login', return_value=trusted):
            browser.post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
        self.assertEqual(browser.session['_auth_user_id'], str(self.user.pk))
        # The password was typed for that sign-in; the code was not.
        self.assertEqual(list(browser.get(self.ask()).context['form'].fields), ['code'])

    def test_trusting_the_browser_at_a_full_sign_in_leaves_it_fresh(self):
        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save()
        browser = Client()
        browser.post(f"{reverse('login')}?{urlencode({'next': self.ask()})}", {'username': 'sara', 'password': 'testpass123'})
        with patch('dlux.views.twofa.verify_otp_logic', return_value=(True, None)):
            browser.post(reverse('verify_otp_login'), {'otp_code': '111111', 'method': 'email', 'trust_device': '1'})
        self.assertEqual(browser.session['_auth_user_id'], str(self.user.pk))
        self.assertTrue(TrustedDevice.objects.filter(user=self.user, revoked_at=None).exists())
        self.assertIsNone(browser.get(self.ask()).context['form'])
        # The next sign-in shows the cookie in place of a code.
        browser.post(reverse('logout'))
        browser.post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
        self.assertEqual(browser.session['_auth_user_id'], str(self.user.pk))
        # The password was typed for that sign-in; the code was not.
        self.assertEqual(list(browser.get(self.ask()).context['form'].fields), ['code'])

    def test_wrong_passwords_run_out(self):
        self.later()
        for _ in range(typed_password.TRIES):
            self.assertContains(self.allow(current_password='wrong-pass'), 'Current password is incorrect', status_code=400)
        response = self.allow(current_password='testpass123')
        self.assertAsks(response, 'current_password')
        self.assertContains(response, 'Too many wrong passwords', status_code=400)
        # The sign-in itself has its own limit, and a right one starts this anew.
        browser = Client()
        browser.post(reverse('login'), {'username': 'sara', 'password': 'testpass123'})
        self.assertEqual(browser.session['_auth_user_id'], str(self.user.pk))
        self.assertContains(self.allow(current_password='testpass123'), 'data-dlux-client-return')

    def test_a_right_password_starts_the_count_anew(self):
        self.later()
        for _ in range(2):
            for _ in range(typed_password.TRIES - 1):
                self.allow(current_password='wrong-pass')
            self.assertContains(self.allow(current_password='testpass123'), 'data-dlux-client-return')

    def test_a_code_asked_for_too_soon_says_when(self):
        from dlux.views import twofa

        key = twofa._otp_cooldown_key(self.user, twofa.IDENTITY_INTENT)

        def refused(*args, **kwargs):
            # As send_otp() does: the wait begins before the mail goes.
            cache.add(key, time.time() + 42.5, 60)
            return False

        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save()
        for text in ('Unable to send code.', 'Resend available in 42s.'):
            with patch('dlux.views.twofa.send_otp', side_effect=refused), \
                    patch('dlux.auth.identity_check.can_email_code', return_value=True):
                answer = self.client.post(reverse('send_identity_code'))
            self.assertEqual((answer.status_code, answer.json()), (
                400, {'status': 'error', 'message': text, 'cooldown_seconds': 42}))

    def test_the_confirm_page_says_when_too(self):
        from dlux.views import twofa

        self.user.set_unusable_password()
        self.user.save()
        # The page and its answer speak the language of the profile.
        self.user.profile.preferences = {'language': 'ar'}
        self.user.profile.save()
        self.client.force_login(self.user)
        self.later()
        cache.set(twofa._otp_cooldown_key(self.user, twofa.IDENTITY_INTENT), time.time() + 42.5, 60)
        arabic = get_strings('ar')['2fa_email_resend_wait'].replace('{seconds}', '42')
        with patch('dlux.views.twofa.send_otp', return_value=False), \
                patch('dlux.auth.identity_check.can_email_code', return_value=True):
            self.assertContains(self.client.post(reverse('confirm_identity'), {'send': '1'}), arabic)

    def test_a_used_code_ends_the_wait_for_the_next(self):
        from dlux.views import twofa

        def wait():
            return twofa._otp_cooldown_remaining(self.user, twofa.IDENTITY_INTENT)

        cache.set(twofa._otp_cooldown_key(self.user, twofa.IDENTITY_INTENT), time.time() + 60, 60)
        request = RequestFactory().post('/')
        request.user, request.session = self.user, {}
        for right in (False, True):
            self.assertGreater(wait(), 0)
            with patch('dlux.views.twofa.verify_otp_logic', return_value=(right, None)):
                self.assertIs(twofa.check_identity_code(request, '111111', second_factor=False), right)
        self.assertEqual(wait(), 0)

    def test_an_older_session_types_the_password(self):
        self.later()
        self.assertContains(self.client.get(self.ask()), 'name="current_password"')
        self.assertAsks(self.allow(), 'current_password', status=200)
        response = self.allow(current_password='wrong-pass')
        self.assertAsks(response, 'current_password')
        self.assertContains(response, 'is-invalid', status_code=400)
        self.assertTrue(ActivityLog.objects.filter(action='PERMISSION_DENIED').exists())
        self.assertContains(self.allow(current_password='testpass123'), 'data-dlux-client-return')
        self.assertEqual(ClientGrant.objects.count(), 1)

    def test_refusing_asks_nothing(self):
        self.later()
        response = self.client.post(self.ask(), {'decision': 'deny'})
        self.assertEqual(response.context['return_url'], DENIED)

    def test_two_factor_asks_for_a_code_too(self):
        self.later()
        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save()
        # The page did not ask for a code yet, or it asked for nothing else a while ago: questions, no mistakes.
        self.assertAsks(self.allow(current_password='testpass123'), 'current_password', 'code', status=200)
        asked = self.allow(code='111111')
        self.assertAsks(asked, 'current_password', 'code', status=200)
        self.assertFalse(asked.context['form'].errors)
        self.assertAsks(self.allow(current_password='testpass123', code=''), 'current_password', 'code')
        response = self.client.get(self.ask())
        self.assertContains(response, reverse('send_identity_code'))
        self.assertContains(response, 'connected_accounts.js')
        with patch('dlux.views.client_apps.check_identity_code', return_value=False) as check:
            # The password was right, so only the code is asked for again.
            self.assertAsks(self.allow(current_password='testpass123', code='111111'), 'code')
            check.assert_called_once()
        with patch('dlux.views.client_apps.check_identity_code', return_value=True) as check:
            self.assertContains(self.allow(code='111111'), 'data-dlux-client-return')
            check.assert_called_once()

    def test_an_account_without_a_password_confirms_on_its_page_and_comes_back(self):
        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)
        self.later()
        response = self.client.get(self.ask())
        confirm = response.context['confirm_url']
        self.assertContains(response, confirm.replace('&', '&amp;'))
        self.assertNotContains(response, 'value="allow"')
        self.assertEqual(self.allow().status_code, 200)
        self.assertFalse(ClientGrant.objects.exists())
        with patch('dlux.views.connections.check_identity_code', return_value=True), \
                patch('dlux.auth.identity_check.can_email_code', return_value=True):
            back = self.client.post(confirm, {'code': '123456'})
        self.assertRedirects(back, self.ask(), fetch_redirect_response=False)
        self.assertRedirects(self.client.get(confirm), self.ask(), fetch_redirect_response=False)
        self.assertContains(self.allow(), 'data-dlux-client-return')

    def test_the_confirm_page_goes_on_only_within_the_site(self):
        self.user.set_unusable_password()
        self.user.save()
        self.client.force_login(self.user)
        self.later(**{identity_check.SESSION_KEY: {'user': self.user.pk, 'at': time.time()}})
        for address in ('https://evil.example/', '//evil.example/', '/\\evil.example', 'javascript:alert(1)', 'evil', ''):
            with self.subTest(address):
                response = self.client.get(reverse('confirm_identity'), {'next': address})
                self.assertRedirects(response, profile_address('security'), fetch_redirect_response=False)

    def test_an_account_changed_while_the_page_was_answered_gets_no_code(self):
        def change(**values):
            def before(*args, **kwargs):
                User.objects.filter(pk=self.user.pk).update(**values)
                return real(*args, **kwargs)
            return before

        real = client_apps.issue_code
        for values in ({'password': 'x'}, {'is_active': False}, {'is_staff': True}, {'is_superuser': True}):
            with self.subTest(values):
                User.objects.filter(pk=self.user.pk).update(
                    password=self.user.password, is_active=True, is_staff=False, is_superuser=False)
                with patch('dlux.auth.client_apps.issue_code', side_effect=change(**values)):
                    response = self.allow()
                self.assertRedirects(response, self.ask(), fetch_redirect_response=False)
                self.assertFalse(ClientGrant.objects.exists())
                self.assertFalse(ActivityLog.objects.filter(action='APP_APPROVE').exists())

    def test_the_page_says_when_the_list_holds_more_than_the_person_has(self):
        self.give('people_read')
        self.assertTrue(self.client.get(self.ask()).context['more_later'])
        self.may('auth.view_user')
        self.assertFalse(self.client.get(self.ask()).context['more_later'])

    def test_two_approvals_are_two_entries(self):
        self.allow()
        self.allow()
        self.assertEqual(ActivityLog.objects.filter(action='APP_APPROVE').count(), 2)


class ExchangeTests(ClientAppCase):
    DEVICE = {'device_id': 'a1b2c3d4-0001', 'device_name': 'Sara\x00s phone', 'device_model': 'iPhone 16',
              'device_system': 'iOS 19', 'app_version': '2.1'}

    def test_a_code_becomes_a_token_that_works(self):
        self.give('people_read', 'own_book')
        code, state = self.approve()
        self.assertEqual(state, 's1')
        response = self.exchange(code, **self.DEVICE)
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(response.cookies)
        data = response.json()
        # Only what works for this person now, and no promise how long.
        self.assertEqual((data.pop('token_type'), data.pop('scope'), list(data)), ('Bearer', 'shop.own_book', ['access_token']))
        device = LinkedDevice.objects.get()
        self.assertEqual((device.name, device.model, device.system, device.app_version), ('Sara s phone', 'iPhone 16', 'iOS 19', '2.1'))
        self.assertNotIn(data['access_token'], str(list(LinkedDevice.objects.values())))
        me = self.call(data['access_token'], reverse('client_account')).json()
        self.assertEqual((me['username'], me['link_id'], me['user_id']), ('sara', str(device.link_id), linked_devices.person_id(self.user)))
        self.assertIn('Phone on Sara s phone', self.told('app_connected')[0])

    @override_settings(ALLOWED_HOSTS=['192.0.2.20'])
    def test_a_site_on_its_own_network_without_https(self):
        """A shop's computer without a domain: linked, allowed and used over plain http."""
        host = {'HTTP_HOST': '192.0.2.20:8080'}
        site = self.api.get('/.well-known/oauth-authorization-server', **host).json()
        self.assertEqual(site['issuer'], 'http://192.0.2.20:8080')
        self.assertTrue(site['token_endpoint'].startswith('http://192.0.2.20:8080/'))
        self.client.force_login(self.user)
        self.client.defaults.update(host)
        self.api.defaults.update(host)
        back = self.way_back(self.client.post(self.ask(), {'decision': 'allow', 'listed': ''}))
        self.assertEqual(back['iss'], site['issuer'])
        self.assertIs(self.works(self.exchange(back['code']).json()['access_token']), True)

    def test_the_person_stays_the_same_under_another_name_and_never_becomes_another(self):
        def seen(user):
            return self.call(self.sign_in(user=user, device_id='shared-phone')[1], reverse('client_account')).json()['user_id']

        first = seen(self.user)
        self.assertEqual(len(first), 32)
        self.user.username, self.user.email = 'sara.ali', 'other@example.org'
        self.user.save()
        self.assertEqual(seen(self.user), first)
        self.assertNotEqual(seen(User.objects.create_user('omar', password='testpass123')), first)
        # After a restore the next account can get the key of one that was made since the backup.
        key = self.user.pk
        self.user.delete()
        again = User(pk=key, username='sara', date_joined=timezone.now() + timedelta(minutes=5))
        again.save()
        self.assertNotEqual(seen(again), first)

    def test_without_abilities_there_is_no_scope(self):
        code, _ = self.approve()
        self.assertEqual(set(self.exchange(code).json()), {'access_token', 'token_type'})

    def test_a_wrong_exchange_spends_the_code(self):
        other = ClientApp.objects.create(name='Other', app_id='com.example.other')
        for changes in (
            {'code_verifier': 'w' * 64}, {'code_verifier': ''}, {'client_id': other.app_id}, {'client_id': 'ü'},
            {'redirect_uri': 'http://127.0.0.1:80/signin'}, {'redirect_uri': ''},
        ):
            with self.subTest(changes):
                code, _ = self.approve()
                self.assertRefused(self.exchange(code, **changes), 400, 'invalid_grant')
                self.assertEqual(self.exchange(code).status_code, 400)
        self.assertFalse(LinkedDevice.objects.exists())

    def test_a_device_id_that_is_none_does_not_spend_the_code(self):
        code, _ = self.approve()
        for wrong in ('short', 'a' * 65, 'with space 1', 'ü' * 10):
            self.assertRefused(self.exchange(code, device_id=wrong), 400, 'invalid_request')
        self.assertEqual(self.exchange(code, device_id='a' * 64).status_code, 200)

    def test_a_code_used_twice_locks_its_sign_in(self):
        code, _ = self.approve()
        raw = self.exchange(code).json()['access_token']
        self.assertIs(self.works(raw), True)
        with self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.exchange(code).status_code, 400)
        self.assertEqual(self.works(raw), 'invalid_token')
        self.assertTrue(LinkedDevice.objects.exists())

    def test_an_old_code_does_not_touch_a_newer_sign_in(self):
        code, _ = self.approve()
        self.exchange(code, **self.DEVICE)
        newer, _ = self.approve()
        raw = self.exchange(newer, **self.DEVICE).json()['access_token']
        with self.assertLogs('dlux', 'WARNING'):
            self.exchange(code, **self.DEVICE)
        self.assertIs(self.works(raw), True)

    def test_a_code_ends_with_time_the_app_or_the_person(self):
        def over(model, **values):
            code, _ = self.approve()
            before = model.objects.values(*values).first()
            model.objects.update(**values)
            self.assertEqual(self.exchange(code).status_code, 400, values)
            model.objects.update(**before)

        over(ClientGrant, expires_at=timezone.now())
        over(ClientApp, is_active=False)
        over(ClientApp, app_id='com.example.renamed')
        over(User, is_active=False)
        over(User, password='x')
        self.assertFalse(LinkedDevice.objects.exists())

    def test_only_the_code_grant(self):
        for changes, error in (({'grant_type': 'password'}, 'unsupported_grant_type'), ({'code': ''}, 'invalid_request')):
            self.assertEqual(self.exchange('x', **changes).json()['error'], error)
        self.assertEqual(self.api.get(reverse('client_token')).status_code, 405)

    def test_wrong_codes_are_limited_and_right_ones_are_not(self):
        code, _ = self.approve()
        answers = [self.exchange('wrong').status_code for _ in range(21)]
        self.assertEqual(answers, [400] * 20 + [429])
        self.assertEqual(self.exchange(code).status_code, 200)

    def test_the_endpoints_refuse_a_browser_session(self):
        self.client.force_login(self.user)
        for name in ('client_token', 'client_revoke'):
            response = self.client.post(reverse(name), {})
            self.assertEqual(response.status_code, 400)
            self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)

    def test_the_same_device_again_is_the_same_link(self):
        first = self.exchange(self.approve()[0], **self.DEVICE).json()['access_token']
        LinkedDevice.objects.update(name='Work phone')
        before = LinkedDevice.objects.get()
        again = self.exchange(self.approve()[0], **{**self.DEVICE, 'device_name': 'iPhone', 'app_version': '2.2'}).json()['access_token']
        after = LinkedDevice.objects.get()
        self.assertEqual((after.pk, after.link_id, after.name, after.app_version), (before.pk, before.link_id, 'Work phone', '2.2'))
        self.assertGreater(after.signed_in_at, before.signed_in_at)
        self.assertEqual((self.works(first), self.works(again)), ('invalid_token', True))

    def test_somebody_else_on_the_same_device_has_a_row_of_their_own(self):
        other = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        mine = self.exchange(self.approve()[0], **self.DEVICE).json()['access_token']
        theirs = self.exchange(self.approve(user=other)[0], **self.DEVICE).json()['access_token']
        self.assertEqual(LinkedDevice.objects.count(), 2)
        self.assertEqual((self.works(mine), self.works(theirs)), (True, True))
