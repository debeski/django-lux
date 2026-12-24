import base64
import hashlib
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import get_resolver, include, path, reverse
from django.utils import timezone
from django.views import View

from dlux.auth import client_apps, return_addresses
from dlux.client_api import client_api
from dlux.models import ActivityLog, ClientApp, ClientGrant, ClientToken, DluxNotification

User = get_user_model()

RETURN = 'com.example.app:/signin'
VERIFIER = 'v' * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b'=').decode()


@client_api
def _open_view(request):
    return JsonResponse({
        'user': request.user.get_username(), 'superuser': request.user.is_superuser,
        'perms': sorted(request.user.get_all_permissions()),
        'view_user': request.user.has_perm('auth.view_user'),
        'delete_user': request.user.has_perms(['auth.delete_user']),
        'auth_app': request.user.has_module_perms('auth'),
        'method': request.method,
    })


@client_api(access='read')
def _search_view(request):
    return JsonResponse({'found': 1})


@client_api(access='write')
def _write_view(request):
    return JsonResponse({'written': 1})


@client_api
def _saving_view(request):
    request.user.first_name = 'x'
    request.user.save()
    return HttpResponse('saved')


@client_api
def _session_view(request):
    request.session['a'] = 1
    request.session.save()
    return JsonResponse({})


@client_api
class _ClassView(View):
    def get(self, request):
        return JsonResponse({'user': request.user.get_username()})


urlpatterns = [
    path('t/open/', _open_view),
    path('t/search/', _search_view),
    path('t/write/', _write_view),
    path('t/saving/', _saving_view),
    path('t/session/', _session_view),
    path('t/class/', _ClassView.as_view()),
    path('t/closed/', lambda request: HttpResponse('page')),
    path('', include('dlux.urls')),
]


class ReturnAddressTests(SimpleTestCase):
    def test_addresses_an_app_may_have(self):
        for uri in (RETURN, 'https://app.example.org/back?x=1', 'http://127.0.0.1/back', 'http://[::1]:81/back'):
            with self.subTest(uri):
                self.assertEqual(return_addresses.clean_redirect_uri(uri), uri)

    def test_addresses_no_app_may_have(self):
        for uri in (
            '', 'javascript:alert(1)', 'data:text/html,x', 'file:///etc', 'myapp:/back', 'http://example.org/',
            'http://localhost/', 'https:///x', 'https://a@example.org/', 'https://example.org/#x', 'https://example.org/#',
            'https://example.org/a b', 'https://example.org/\\x', '//example.org/', 'https://exämple.org/',
            'https://example.org:bad/', 'https://e.org/' + 'a' * 500, 'java\nscript.x:/a',
        ):
            with self.subTest(uri), self.assertRaises(ValueError):
                return_addresses.clean_redirect_uri(uri)

    def test_only_the_port_of_the_same_computer_is_free(self):
        app = ClientApp(redirect_uris=['http://127.0.0.1/back', 'https://app.example.org/back', RETURN])
        for uri, allowed in (
            ('http://127.0.0.1:5123/back', True), (RETURN, True), ('http://127.0.0.1:5123/other', False),
            ('http://[::1]:5123/back', False), ('https://app.example.org:444/back', False),
            ('https://app.example.org/back/', False), ('https://app.example.org/back?x=1', False),
            ('com.example.app:/signin2', False), ('http://127.0.0.1.example.org/back', False),
        ):
            with self.subTest(uri):
                self.assertIs(return_addresses.redirect_uri_allowed(app, uri), allowed)

    def test_the_way_back_keeps_the_query_and_escapes(self):
        self.assertEqual(return_addresses.return_url('https://e.org/b?x=1', code='a&b', state=''), 'https://e.org/b?x=1&code=a%26b')


@override_settings(DLUX_CONFIG={'is_configured': True}, ROOT_URLCONF='dlux.tests.test_client_apps')
class ClientAppCase(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('sara', 'sara@example.org', 'testpass123')
        self.app = ClientApp.objects.create(name='Phone', redirect_uris=[RETURN], access='write')
        self.api = Client(enforce_csrf_checks=True)

    def perm(self, name):
        label, codename = name.split('.')
        return Permission.objects.get(content_type__app_label=label, codename=codename)

    def sign_in(self, access='write', user=None):
        return client_apps.issue_token(self.app, user or self.user, access)

    def call(self, raw, url='/t/open/', method='get', **extra):
        return getattr(self.api, method)(url, HTTP_AUTHORIZATION=f'Bearer {raw}', **extra)

    def ask(self, **changes):
        values = {
            'response_type': 'code', 'client_id': self.app.client_id, 'redirect_uri': RETURN,
            'code_challenge': CHALLENGE, 'code_challenge_method': 'S256', 'state': 's1', 'scope': 'write', **changes,
        }
        from django.utils.http import urlencode

        return f"{reverse('client_authorize')}?{urlencode({k: v for k, v in values.items() if v is not None})}"

    def approve(self, **changes):
        self.client.force_login(self.user)
        response = self.client.post(self.ask(**changes), {'decision': 'allow'})
        back = parse_qs(urlsplit(response.context['return_url']).query)
        return back['code'][0], back.get('state', [''])[0]

    def exchange(self, _code, **changes):
        return self.api.post(reverse('client_token'), {
            'grant_type': 'authorization_code', 'code': _code, 'client_id': self.app.client_id,
            'redirect_uri': RETURN, 'code_verifier': VERIFIER, **changes,
        })


class ApprovalTests(ClientAppCase):
    def test_a_stranger_signs_in_first_and_comes_back(self):
        response = self.client.get(self.ask())
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])
        self.assertIn('client_id', response['Location'])

    def test_the_page_names_the_app_and_asks(self):
        self.app.permissions.add(self.perm('auth.view_user'), self.perm('auth.delete_user'))
        self.user.user_permissions.add(self.perm('auth.view_user'))
        self.client.force_login(self.user)
        response = self.client.get(self.ask())
        self.assertContains(response, 'Phone')
        self.assertContains(response, 'sara')
        self.assertEqual([item['actions'] for item in response.context['permissions']], [['view']])
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(ClientGrant.objects.exists())

    def test_an_unknown_app_or_address_gets_no_way_back(self):
        self.client.force_login(self.user)
        for changes in ({'client_id': 'x'}, {'client_id': None}, {'redirect_uri': 'https://evil.example/'}, {'redirect_uri': None}):
            with self.subTest(changes):
                for method in ('get', 'post'):
                    response = getattr(self.client, method)(self.ask(**changes))
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.context['return_url'], '')
                    self.assertNotContains(response, 'evil.example', status_code=400)
        ClientApp.objects.filter(pk=self.app.pk).update(is_active=False)
        self.assertEqual(self.client.get(self.ask()).status_code, 400)

    def test_a_bad_request_goes_back_with_its_reason(self):
        self.client.force_login(self.user)
        ClientApp.objects.filter(pk=self.app.pk).update(access='read')
        for changes, code in (
            ({'response_type': 'token'}, 'unsupported_response_type'), ({'code_challenge': None}, 'invalid_request'),
            ({'code_challenge_method': 'plain'}, 'invalid_request'), ({'code_challenge': 'short'}, 'invalid_request'),
            ({'scope': 'write'}, 'invalid_scope'), ({'scope': 'admin'}, 'invalid_scope'),
        ):
            with self.subTest(changes):
                response = self.client.post(self.ask(**changes), {'decision': 'allow'})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.context['return_url'], f'{RETURN}?error={code}&state=s1')
        self.assertFalse(ClientGrant.objects.exists())

    def test_refusing_shares_nothing(self):
        self.client.force_login(self.user)
        for data in ({'decision': 'deny'}, {}):
            response = self.client.post(self.ask(), data)
            self.assertEqual(response.context['return_url'], f'{RETURN}?error=access_denied&state=s1')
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
        code = parse_qs(urlsplit(response.context['return_url']).query)['code'][0]
        self.assertFalse(ClientGrant.objects.filter(code_hash=code).exists())
        self.assertNotIn(code, str(list(ActivityLog.objects.values())))


class ExchangeTests(ClientAppCase):
    def test_a_code_is_worthless_once_its_address_is_taken_off_the_app(self):
        code, _state = self.approve()
        self.app.redirect_uris = ['com.example.other:/signin']
        self.app.save()
        self.assertEqual(self.exchange(code).status_code, 400)
        self.assertFalse(ClientToken.objects.exists())

    def test_a_code_becomes_a_token_that_works(self):
        code, state = self.approve()
        self.assertEqual(state, 's1')
        response = self.exchange(code, device_name='Sara\x00s phone')
        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertFalse(response.cookies)
        data = response.json()
        self.assertEqual((data['token_type'], data['scope'], data['expires_in']), ('Bearer', 'write', 90 * 86400))
        token = ClientToken.objects.get()
        self.assertEqual(token.device_name, 'Saras phone')
        self.assertTrue(data['access_token'].startswith(token.key_prefix))
        self.assertNotIn(data['access_token'], str(list(ClientToken.objects.values())))
        me = self.call(data['access_token'], reverse('client_account')).json()
        self.assertEqual((me['username'], me['access']), ('sara', 'write'))
        self.assertTrue(DluxNotification.objects.filter(action='account_app_connected').exists())

    def test_a_wrong_exchange_spends_the_code(self):
        other = ClientApp.objects.create(name='Other', redirect_uris=[RETURN])
        for changes in (
            {'code_verifier': 'w' * 64}, {'code_verifier': ''}, {'client_id': other.client_id}, {'client_id': 'ü'},
            {'redirect_uri': 'https://example.org/'},
        ):
            with self.subTest(changes):
                code, _ = self.approve()
                response = self.exchange(code, **changes)
                self.assertEqual((response.status_code, response.json()['error']), (400, 'invalid_grant'))
                self.assertEqual(self.exchange(code).status_code, 400)
        self.assertFalse(ClientToken.objects.exists())

    def test_a_code_used_twice_ends_its_sign_in(self):
        code, _ = self.approve()
        raw = self.exchange(code).json()['access_token']
        self.assertEqual(self.call(raw).status_code, 200)
        with self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.exchange(code).status_code, 400)
        self.assertEqual(self.call(raw).status_code, 401)

    def test_a_code_ends_with_time_the_app_or_the_person(self):
        code, _ = self.approve()
        ClientGrant.objects.update(expires_at=timezone.now())
        self.assertEqual(self.exchange(code).status_code, 400)
        code, _ = self.approve()
        ClientApp.objects.update(is_active=False)
        self.assertEqual(self.exchange(code).status_code, 400)
        ClientApp.objects.update(is_active=True)
        code, _ = self.approve()
        User.objects.update(is_active=False)
        self.assertEqual(self.exchange(code).status_code, 400)

    def test_only_the_code_grant(self):
        for changes, error in (({'grant_type': 'password'}, 'unsupported_grant_type'), ({'code': ''}, 'invalid_request')):
            self.assertEqual(self.exchange('x', **changes).json()['error'], error)
        self.assertEqual(self.api.get(reverse('client_token')).status_code, 405)

    def test_wrong_codes_are_limited_and_right_ones_are_not(self):
        code, _ = self.approve()
        answers = [self.exchange('wrong').status_code for _ in range(21)]
        self.assertEqual(answers, [400] * 20 + [429])
        self.assertEqual(self.exchange(code).status_code, 200)

    def test_signing_out_ends_the_token_and_tells_nothing(self):
        _, raw = self.sign_in()
        for value in (raw, raw, 'x', ''):
            response = self.api.post(reverse('client_revoke'), {'token': value})
            self.assertEqual((response.status_code, response.json()), (200, {}))
        self.assertEqual(self.call(raw).status_code, 401)
        self.assertEqual(ActivityLog.objects.filter(action='APP_SIGN_OUT').count(), 1)

    def test_the_endpoints_refuse_a_browser_session(self):
        self.client.force_login(self.user)
        for name in ('client_token', 'client_revoke'):
            response = self.client.post(reverse(name), {})
            self.assertEqual(response.status_code, 400)
            self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)

    def test_the_oldest_sign_in_goes(self):
        first, _ = self.sign_in()
        with patch.object(client_apps, 'TOKENS_PER_APP', 3):
            for _ in range(3):
                self.sign_in()
        self.assertEqual(ClientToken.objects.count(), 3)
        self.assertFalse(ClientToken.objects.filter(pk=first.pk).exists())


class TokenRequestTests(ClientAppCase):
    def test_no_more_than_the_person_nor_the_app(self):
        self.app.permissions.add(self.perm('auth.view_user'), self.perm('auth.add_user'))
        self.user.user_permissions.add(self.perm('auth.view_user'), self.perm('auth.delete_user'))
        _, raw = self.sign_in()
        data = self.call(raw).json()
        self.assertEqual(data['perms'], ['auth.view_user'])
        self.assertEqual((data['view_user'], data['delete_user'], data['auth_app']), (True, False, True))

    def test_a_superuser_is_only_what_the_app_was_given(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        self.app.permissions.add(self.perm('auth.view_user'))
        _, raw = self.sign_in(user=root)
        data = self.call(raw).json()
        self.assertEqual((data['superuser'], data['perms'], data['delete_user']), (False, ['auth.view_user'], False))
        root.refresh_from_db()
        self.assertTrue(root.is_superuser)

    def test_the_limited_account_is_never_saved(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        _, raw = self.sign_in(user=root)
        response = self.call(raw, '/t/saving/')
        self.assertEqual((response.status_code, response.json()['error']), (403, 'forbidden'))
        root.refresh_from_db()
        self.assertEqual((root.is_superuser, root.first_name), (True, ''))
        limited = client_apps.limited_user(User.objects.get(pk=root.pk), self.app)
        for name in ('save', 'delete', 'save_base'):
            with self.assertRaises(PermissionDenied):
                getattr(limited, name)()

    def test_async_questions_get_the_same_answer(self):
        from asgiref.sync import async_to_sync

        self.app.permissions.add(self.perm('auth.view_user'))
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        limited = client_apps.limited_user(User.objects.get(pk=root.pk), self.app)
        self.assertTrue(async_to_sync(limited.ahas_perm)('auth.view_user'))
        self.assertFalse(async_to_sync(limited.ahas_perms)(['auth.view_user', 'auth.add_user']))
        self.assertFalse(async_to_sync(limited.ahas_module_perms)('dlux'))
        self.assertEqual(async_to_sync(limited.aget_all_permissions)(), {'auth.view_user'})

    def test_every_unmarked_page_refuses(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        _, raw = self.sign_in(user=root)
        for url in ('/t/closed/', '/', reverse('user_profile'), reverse('options_view'), self.ask(), '/nothing/here/'):
            for method in ('get', 'post'):
                with self.subTest(url=url, method=method):
                    response = self.call(raw, url, method)
                    self.assertEqual((response.status_code, response.json()['error']), (403, 'forbidden'))

    def test_the_routes_an_app_may_call(self):
        marked = set()

        def walk(patterns):
            for item in patterns:
                if hasattr(item, 'url_patterns'):
                    walk(item.url_patterns)
                elif getattr(item.callback, 'dlux_client_api', None):
                    marked.add(item.name)

        walk(get_resolver('dlux.urls').url_patterns)
        self.assertEqual(marked, CLIENT_ROUTES)

    def test_read_and_write(self):
        _, raw = self.sign_in('read')
        self.assertEqual(self.call(raw).status_code, 200)
        self.assertEqual(self.call(raw, '/t/search/', 'post').status_code, 200)
        for url, method in (('/t/open/', 'post'), ('/t/open/', 'delete'), ('/t/write/', 'get')):
            response = self.call(raw, url, method)
            self.assertEqual((response.status_code, response.json()['error']), (403, 'insufficient_scope'))
        _, raw = self.sign_in('write')
        self.assertEqual(self.call(raw, '/t/open/', 'post').status_code, 200)
        ClientApp.objects.update(access='read')
        self.assertEqual(self.call(raw, '/t/open/', 'post').status_code, 403)

    def test_a_class_view_can_take_part(self):
        _, raw = self.sign_in('read')
        self.assertEqual(self.call(raw, '/t/class/').json(), {'user': 'sara'})

    def test_no_session_and_no_cookie(self):
        _, raw = self.sign_in()
        before = Session.objects.count()
        for url in ('/t/session/', '/t/open/', reverse('notifications_list')):
            response = self.call(raw, url)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(response.cookies)
        self.assertEqual(Session.objects.count(), before)

    def test_csrf_is_waived_for_a_valid_token_only(self):
        _, raw = self.sign_in()
        with self.modify_settings(MIDDLEWARE={'append': 'django.middleware.csrf.CsrfViewMiddleware'}):
            browser = Client(enforce_csrf_checks=True)
            self.assertEqual(browser.post('/t/write/', HTTP_AUTHORIZATION=f'Bearer {raw}').status_code, 200)
            browser.force_login(self.user)
            self.assertEqual(browser.post('/t/write/').status_code, 403)
            response = browser.post('/t/write/', HTTP_AUTHORIZATION=f'Bearer {raw}')
            self.assertEqual((response.status_code, response.json()['error']), (400, 'invalid_request'))
            self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
            response = browser.post('/t/write/', HTTP_AUTHORIZATION='Bearer other-scheme')
            self.assertEqual(response.status_code, 403)

    def test_wrong_tokens(self):
        token, raw = self.sign_in()
        self.assertEqual(self.call(raw + 'x').status_code, 401)
        response = self.call('dluxt_' + token.token_hash)
        self.assertEqual((response.status_code, response.json()['error']), (401, 'invalid_token'))
        self.assertIn('Bearer', response['WWW-Authenticate'])
        ClientToken.objects.update(expires_at=timezone.now())
        self.assertEqual(self.call(raw).status_code, 401)

    def test_wrong_tokens_are_limited_and_right_ones_are_not(self):
        _, raw = self.sign_in()
        answers = [self.call('dluxt_wrong').status_code for _ in range(61)]
        self.assertEqual((set(answers[:60]), answers[60]), ({401}, 429))
        self.assertEqual(self.call(raw).status_code, 200)

    def test_other_tokens_are_left_alone(self):
        response = self.api.get('/t/open/', HTTP_AUTHORIZATION='Bearer dlxc_project')
        self.assertNotEqual(response.status_code, 401)
        self.assertFalse(hasattr(response.wsgi_request, 'dlux_client'))

    def test_last_use_is_written_now_and_then(self):
        token, raw = self.sign_in()
        self.call(raw)
        token.refresh_from_db()
        first = token.last_used_at
        self.call(raw)
        token.refresh_from_db()
        self.assertEqual(token.last_used_at, first)
        ClientToken.objects.update(last_used_at=first - timedelta(minutes=6))
        self.call(raw)
        token.refresh_from_db()
        self.assertGreater(token.last_used_at, first)

    def test_a_password_that_must_change_comes_first(self):
        _, raw = self.sign_in()
        self.user.profile.preferences = {'force_password_change': True}
        self.user.profile.save()
        self.assertEqual(self.call(raw).json()['error'], 'password_change_required')

    def test_answers_are_json(self):
        _, raw = self.sign_in()
        response = self.call(raw, reverse('api_get_model_details', args=['auth', 'user', 999999]))
        self.assertIn(response.status_code, (403, 404))
        self.assertEqual(response['Content-Type'], 'application/json')

    def test_a_site_not_set_up(self):
        _, raw = self.sign_in()
        with override_settings(DLUX_CONFIG={'is_configured': False}):
            self.assertEqual(self.call(raw).status_code, 503)
            self.assertEqual(self.exchange('x').status_code, 503)


class EndingTests(ClientAppCase):
    def setUp(self):
        super().setUp()
        _, self.raw = self.sign_in()
        self.approve()

    def assertEnded(self):
        self.assertFalse(ClientToken.objects.filter(user=self.user).exists())
        self.assertFalse(ClientGrant.objects.filter(user=self.user).exists())
        self.assertEqual(self.call(self.raw).status_code, 401)

    def test_a_new_password(self):
        self.user.set_password('another-pass-9')
        self.user.save()
        self.assertEnded()

    def test_a_rehash_or_another_change_does_not(self):
        with patch('django.contrib.auth.hashers.PBKDF2PasswordHasher.must_update', return_value=True):
            self.assertTrue(self.user.check_password('testpass123'))
        self.user.first_name = 'Sara'
        self.user.save()
        self.assertEqual(self.call(self.raw).status_code, 200)

    def test_an_account_switched_off(self):
        self.user.is_active = False
        self.user.save()
        self.assertEnded()

    def test_an_app_switched_off(self):
        self.app.is_active = False
        self.app.save()
        self.assertEnded()
        self.app.is_active = True
        self.app.save()
        self.assertEqual(self.call(self.raw).status_code, 401)

    def test_a_bulk_update_is_caught_at_the_next_request(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.call(self.raw).status_code, 401)


class RecordTests(ClientAppCase):
    def test_an_app_needs_real_addresses(self):
        for uris in ([], 'x', ['javascript:x'], None):
            with self.subTest(uris), self.assertRaises(ValidationError):
                ClientApp(name='New', redirect_uris=uris).full_clean()
        app = ClientApp(name='New', redirect_uris=[RETURN, RETURN])
        app.full_clean()
        self.assertEqual(app.redirect_uris, [RETURN])

    def test_backups_leave_the_sign_ins_out(self):
        from dlux.backup.config import get_system_backup_models

        everything = get_system_backup_models()
        self.assertIn(ClientApp, everything)
        self.assertNotIn(ClientToken, everything)
        self.assertNotIn(ClientGrant, everything)
        self.assertNotIn(ClientApp, get_system_backup_models(include_system_data=False))

    def test_a_token_row_is_never_in_the_log(self):
        self.sign_in()
        self.assertFalse(ActivityLog.objects.filter(model_key__in=['dlux.clienttoken', 'dlux.clientgrant']).exists())

    def test_client_api_refuses_an_unknown_access(self):
        with self.assertRaises(ValueError):
            client_api(access='admin')


CLIENT_ROUTES = {
    'client_account', 'api_get_last_entry', 'api_get_model_details', 'api_get_empty_schema',
    'notifications_list', 'notifications_read_all', 'notifications_clear_all', 'notification_mark_read',
    'notification_dismiss',
}
