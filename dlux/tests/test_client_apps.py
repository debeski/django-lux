import base64
import copy
import hashlib
import pickle
import time
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.auth.models import Group, Permission, update_last_login
from django.contrib.contenttypes.models import ContentType
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import get_resolver, include, path, reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import urlencode
from django.views import View

from dlux import access
from dlux.auth import client_apps, identity_check, return_addresses, typed_password
from dlux.auth.app_permissions import permissions_in_words
from dlux.client_api import client_access, client_api
from dlux.models import (
    ActivityLog, ClientApp, ClientGrant, ClientToken, DluxNotification, DluxNotificationRule, DluxNotificationState, Scope,
    TrustedDevice,
)
from dlux.notifications import notify
from dlux.templatetags.dlux_translation import format_log_details, render_log_details_panel
from dlux.utils import log_user_action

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


@client_api
def _reloading_view(request):
    request.user.refresh_from_db()
    return JsonResponse({
        'superuser': request.user.is_superuser, 'view_user': request.user.has_perm('auth.view_user'),
        'saves': request.user.save is not type(request.user).save,
    })


@client_api
def _adding_view(request):
    scope = Scope.objects.create(name='From the app')
    scope.name = 'Changed by the app'
    scope.save()
    scope.delete()
    return JsonResponse({})


class _ChildView(_ClassView):
    def post(self, request):
        return JsonResponse({})


@method_decorator(login_required, name='dispatch')
class _DecoratedChildView(_ClassView):
    pass


@client_api(access='write')
class _MarkedChildView(_ClassView):
    pass


@method_decorator(client_api, name='dispatch')
class _DispatchView(View):
    def get(self, request):
        return JsonResponse({})


class _DispatchChildView(_DispatchView):
    pass


class _Checked(PermissionRequiredMixin, View):
    permission_required = 'auth.view_user'

    def get(self, request):
        return JsonResponse({})


@client_api
class _MarkedAboveACheck(View):
    pass


class _CheckedBelowTheMark(_MarkedAboveACheck, _Checked):
    pass


@method_decorator(client_api(access='write'), name='dispatch')
class _DispatchMarkedChildView(_ClassView):
    pass


class _OtherLibraryView:
    """Builds its view as Django REST framework's ViewSets do: ``cls``, and no ``view_class``."""

    def dispatch(self, request):
        return JsonResponse({})

    @classmethod
    def as_view(cls):
        def view(request):
            return cls().dispatch(request)

        view.cls = cls
        view.__dict__.update(cls.dispatch.__dict__)
        return view


@client_api
class _MarkedOtherLibraryView(_OtherLibraryView):
    pass


class _OtherLibraryChildView(_MarkedOtherLibraryView):
    pass


@client_api
def _caching_view(request):
    cache.set('kept', request.user, 60)
    return JsonResponse({})


@client_api
def _streaming_view(request):
    def lines():
        log_user_action(request, 'EXPORT', details={'filename': 'a.xlsx', 'count': 3})
        yield b'x'

    return StreamingHttpResponse(lines())


def _shared_view(request):
    return JsonResponse({})


@client_api
def _naming_view(request):
    """What a project's write code does with the account it is given."""
    with transaction.atomic():
        own = User.objects.select_for_update().get(pk=request.user.pk)
        app = ClientApp.objects.create(name='Made by an app', redirect_uris=[RETURN], created_by=request.user)
        app.created_by = request.user
        app.save()
        rows = ClientApp.objects.filter(created_by=request.user, created_by__in=[request.user]).update(token_days=7)
    app.refresh_from_db()
    return JsonResponse({'by': app.created_by.get_username(), 'same': app.created_by == request.user == own, 'rows': rows})


@client_api
def _body_view(request):
    data = b''.join(iter(lambda: request.read(1024), b''))
    return JsonResponse({'length': len(data), 'type': request.content_type, 'digest': hashlib.sha256(data).hexdigest()})


@client_api
def _part_view(request):
    """A file sent in part, as a project's own file view answers."""
    if request.headers.get('Range') == 'bytes=900-':
        return HttpResponse('too far', status=416, headers={'Content-Range': 'bytes */10'})
    if request.headers.get('If-None-Match') == '"a"':
        return HttpResponse(status=304)
    return HttpResponse(b'2345', status=206, content_type='application/pdf', headers={
        'Content-Range': 'bytes 2-5/10', 'Accept-Ranges': 'bytes',
        'X-Accel-Redirect': '/_dlux_send/a.pdf' if request.headers.get('X-Dlux-Send-From') else ''})


async def _async_view(request):
    return JsonResponse({'user': request.user.get_username()})


urlpatterns = [
    path('t/open/', _open_view),
    path('t/reloading/', _reloading_view),
    path('t/adding/', _adding_view),
    path('t/child/', _ChildView.as_view()),
    path('t/checked/', _CheckedBelowTheMark.as_view()),
    path('t/caching/', _caching_view),
    path('t/streaming/', _streaming_view),
    path('t/shared/', _shared_view),
    path('t/shared-read/', client_api(_shared_view, access='read')),
    path('t/shared-write/', client_api(_shared_view, access='write')),
    path('t/async/', client_api(_async_view)),
    path('t/search/', _search_view),
    path('t/naming/', _naming_view),
    path('t/body/', _body_view),
    path('t/part/', _part_view),
    path('t/write/', _write_view),
    path('t/saving/', _saving_view),
    path('t/session/', _session_view),
    path('t/class/', _ClassView.as_view()),
    path('t/closed/', lambda request: HttpResponse('page')),
    path('', include('dlux.urls')),
]


def _raise(error):
    raise error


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

    def test_an_address_with_padding_is_another_address(self):
        app = ClientApp(redirect_uris=['https://app.example.org/back', RETURN])
        for uri in (' {}', '{} ', '{}\u3000', '\u00a0{}', '{}\n', '\x1f{}'):
            for known in app.redirect_uris:
                with self.subTest(uri=uri, known=known):
                    self.assertFalse(return_addresses.redirect_uri_allowed(app, uri.format(known)))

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
        return f"{reverse('client_authorize')}?{urlencode({k: v for k, v in values.items() if v is not None})}"

    def later(self, **values):
        """The signed-in browser's session, ``values`` changed; it began, and last saw the password, too long ago."""
        session = self.client.session
        session[identity_check.SIGNED_IN_KEY] = {'user': self.user.pk, 'at': 0}
        session.pop(typed_password.SESSION_KEY, None)
        session.update(values)
        session.save()

    def notice(self, title, user=None, read=False, **values):
        item = DluxNotification.objects.create(title=title, message=title, **values)
        DluxNotificationState.objects.create(
            notification=item, user=user or self.user, read_at=timezone.now() if read else None)
        return item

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

    def test_a_state_comes_back_whole(self):
        self.client.force_login(self.user)
        state = 'a b&c=d/é' * 200
        for decision in ('allow', 'deny'):
            response = self.client.post(self.ask(state=state), {'decision': decision})
            self.assertEqual(parse_qs(urlsplit(response.context['return_url']).query)['state'], [state])

    def test_what_was_added_while_the_page_was_open_is_shown_first(self):
        self.user.user_permissions.add(self.perm('auth.view_user'), self.perm('auth.view_group'))
        self.app.permissions.add(self.perm('auth.view_user'))
        self.client.force_login(self.user)
        listed = self.client.get(self.ask()).context['listed']
        self.app.permissions.add(self.perm('auth.view_group'))
        response = self.client.post(self.ask(), {'decision': 'allow', 'listed': listed})
        self.assertRedirects(response, self.ask(), fetch_redirect_response=False)
        self.assertFalse(ClientGrant.objects.exists())
        page = self.client.get(self.ask())
        self.assertEqual(len(page.context['permissions']), 2)
        self.assertContains(page, f'name="listed" value="{page.context["listed"]}"')
        # Less than was shown needs no second look.
        self.app.permissions.remove(self.perm('auth.view_user'))
        response = self.client.post(self.ask(), {'decision': 'allow', 'listed': page.context['listed']})
        self.assertContains(response, 'data-dlux-client-return')

    def test_the_form_is_sent_once(self):
        # Twice on a page, each script would take the first click for a second one.
        self.client.force_login(self.user)
        self.assertContains(self.client.get(self.ask()), 'prevent_double_submit.js', count=1)

    def test_records_of_the_same_name_are_told_apart(self):
        first, second = self.perm('auth.view_group'), self.perm('dlux.view_scope')
        lines = permissions_in_words([first, second], {'model_group': 'Teams', 'model_scope': 'Teams', 'app_dlux': 'System'})
        self.assertEqual([line['label'] for line in lines], ['Teams [Authentication and Authorization]', 'Teams [System]'])

    def test_a_projects_own_permissions_of_the_same_name_are_told_apart(self):
        kinds = [ContentType.objects.get_by_natural_key(*key) for key in (('auth', 'group'), ('auth', 'user'), ('dlux', 'scope'))]
        same = [Permission.objects.create(codename='export_data', name='Can export', content_type=kind) for kind in kinds]
        # Its short name is the name of a record.
        scope = Permission.objects.create(codename='scope', name='Can scope', content_type=kinds[2])
        lines = permissions_in_words([*same, scope, self.perm('dlux.view_scope')], {'app_auth': 'Accounts', 'app_dlux': 'System'})
        self.assertEqual(sorted(line['label'] for line in lines), ['Can export [Accounts]', 'Can export [System]', 'Can scope', 'Scopes'])

    def test_permissions_of_one_app_that_say_different_things_are_all_shown(self):
        group, user = (ContentType.objects.get_by_natural_key('auth', name) for name in ('group', 'user'))
        for codename, name, kind in (
            ('export', 'Can export groups', group), ('export', 'Can export users', user),
            ('export_group', 'Can export', group), ('export_user', 'Can export', user),
        ):
            self.app.permissions.add(Permission.objects.create(codename=codename, name=name, content_type=kind))
        lines = permissions_in_words(self.app.permissions.all(), {})
        # The same words twice say nothing more.
        self.assertEqual(sorted(line['label'] for line in lines), ['Can export', 'Can export groups', 'Can export users'])

    def test_records_are_named_by_either_key_in_the_readers_language(self):
        for strings, label in (
            ({'models_group': 'المجموعات'}, 'المجموعات'), ({'model_group': 'مجموعة'}, 'مجموعة'),
            ({'models_group': 'المجموعات', 'model_group': 'مجموعة'}, 'المجموعات'), ({}, str(Group._meta.verbose_name_plural)),
        ):
            with self.subTest(strings):
                self.assertEqual(permissions_in_words([self.perm('auth.view_group')], strings)[0]['label'], label)
        lost = Permission.objects.create(
            codename='view_gone', name='x', content_type=ContentType.objects.create(app_label='auth', model='gone'))
        self.assertEqual(permissions_in_words([lost], {})[0]['label'], 'gone')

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


class WhoIsThereTests(ClientAppCase):
    """An open session is not enough to let an app in: a fresh sign-in, or proof."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def allow(self, **data):
        listed = ','.join(str(perm.pk) for perm in self.app.permissions.all())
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
        self.assertAsks(self.allow(), 'current_password')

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
        # The page speaks the session's language, not the profile's, and so does its answer.
        self.user.profile.preferences = {'language': 'ar'}
        self.user.profile.save()
        self.client.force_login(self.user)
        self.later()
        cache.set(twofa._otp_cooldown_key(self.user, twofa.IDENTITY_INTENT), time.time() + 42.5, 60)
        with patch('dlux.views.twofa.send_otp', return_value=False), \
                patch('dlux.auth.identity_check.can_email_code', return_value=True):
            self.assertContains(self.client.post(reverse('confirm_identity'), {'send': '1'}), 'Resend available in 42s.')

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
        self.assertAsks(self.allow(), 'current_password')
        response = self.allow(current_password='wrong-pass')
        self.assertAsks(response, 'current_password')
        self.assertContains(response, 'is-invalid', status_code=400)
        self.assertTrue(ActivityLog.objects.filter(action='PERMISSION_DENIED').exists())
        self.assertContains(self.allow(current_password='testpass123'), 'data-dlux-client-return')
        self.assertEqual(ClientGrant.objects.count(), 1)

    def test_refusing_asks_nothing(self):
        self.later()
        response = self.client.post(self.ask(), {'decision': 'deny'})
        self.assertEqual(response.context['return_url'], f'{RETURN}?error=access_denied&state=s1')

    def test_two_factor_asks_for_a_code_too(self):
        self.later()
        self.user.profile.is_email_2fa_enabled = True
        self.user.profile.save()
        self.assertAsks(self.allow(current_password='testpass123'), 'current_password', 'code')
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
        self.assertEqual(self.allow().status_code, 400)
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
                self.assertRedirects(response, reverse('user_profile'), fetch_redirect_response=False)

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
        self.app.permissions.add(self.perm('auth.view_user'))
        self.assertTrue(self.client.get(self.ask()).context['more_later'])
        self.user.user_permissions.add(self.perm('auth.view_user'))
        self.assertFalse(self.client.get(self.ask()).context['more_later'])

    def test_two_approvals_are_two_entries(self):
        self.allow()
        self.allow()
        self.assertEqual(ActivityLog.objects.filter(action='APP_APPROVE').count(), 2)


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
                elif client_access(item.callback):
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

    def test_only_the_marked_class_takes_part(self):
        _, raw = self.sign_in()
        for method in ('get', 'post'):
            self.assertEqual(self.call(raw, '/t/child/', method).status_code, 403)
        for view, access in (
            (_ClassView, 'method'), (_ChildView, None), (_DecoratedChildView, None), (_MarkedChildView, 'write'),
            (_DispatchView, 'method'), (_DispatchChildView, None), (_DispatchMarkedChildView, 'write'),
            (_MarkedOtherLibraryView, 'method'), (_OtherLibraryChildView, None), (_OtherLibraryView, None),
        ):
            with self.subTest(view):
                self.assertEqual(client_access(view.as_view()), access)
                self.assertEqual(client_access(login_required(view.as_view())), access)
        # Marked where it is called: the class stays closed elsewhere.
        self.assertEqual(client_access(client_api(_ChildView.as_view(), access='read')), 'read')
        self.assertIsNone(client_access(_ChildView.as_view()))

    def test_a_mark_leaves_the_checks_of_a_subclass_alone(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/t/checked/').status_code, 403)
        self.user.user_permissions.add(self.perm('auth.view_user'))
        self.assertEqual(self.client.get('/t/checked/').status_code, 200)

    def test_a_limited_account_out_of_a_cache_or_copied_is_limited(self):
        self.user.user_permissions.add(self.perm('auth.view_user'), self.perm('auth.delete_user'))
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.app.permissions.add(self.perm('auth.view_user'))
        _, raw = self.sign_in(user=User.objects.get(pk=self.user.pk))
        self.assertEqual(self.call(raw, '/t/caching/').status_code, 200)
        kept = cache.get('kept')
        for user in (kept, copy.copy(kept), copy.deepcopy(kept), pickle.loads(pickle.dumps(kept))):
            self.assertEqual((user, user.username, user.profile.user), (self.user, 'sara', self.user))
            self.assertEqual(user.get_all_permissions(), {'auth.view_user'})
            self.assertFalse(user.is_superuser or user.has_perm('auth.delete_user'))
            user.refresh_from_db()
            self.assertFalse(user.is_superuser)
            with self.assertRaises(PermissionDenied):
                user.save()

    def test_a_mark_in_the_url_list_is_for_that_route(self):
        _, raw = self.sign_in('read')
        for url, method, status in (
            ('/t/shared/', 'get', 403), ('/t/shared-read/', 'post', 200), ('/t/shared-write/', 'get', 403),
        ):
            with self.subTest(url):
                self.assertEqual(self.call(raw, url, method).status_code, status)
        self.assertFalse(hasattr(_shared_view, 'dlux_client_api'))

    def test_an_async_view_can_take_part(self):
        from inspect import iscoroutinefunction

        self.assertTrue(iscoroutinefunction(client_api(_async_view)))
        _, raw = self.sign_in('read')
        self.assertEqual(self.call(raw, '/t/async/').json(), {'user': 'sara'})

    def test_loading_the_account_again_gives_no_power_back(self):
        from asgiref.sync import async_to_sync

        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        _, raw = self.sign_in(user=User.objects.get(pk=self.user.pk))
        self.assertEqual(self.call(raw, '/t/reloading/').json(), {'superuser': False, 'view_user': False, 'saves': True})
        user = client_apps.limited_user(User.objects.get(pk=self.user.pk), self.app)
        async_to_sync(user.arefresh_from_db)()
        self.assertFalse(user.is_superuser)
        user.refresh_from_db(fields=['is_superuser', 'first_name'])
        self.assertFalse(user.is_superuser)

    def test_the_log_names_the_app(self):
        token, raw = self.sign_in()
        self.assertEqual(self.call(raw, '/t/adding/', 'post').status_code, 200)
        entries = {entry.action: entry for entry in ActivityLog.objects.filter(model_key='dlux.scope')}
        self.assertEqual(set(entries), {'CREATE', 'UPDATE', 'DELETE'})
        for entry in entries.values():
            self.assertEqual(
                (entry.user, entry.details['via_app'], entry.details['via_app_sign_in']),
                (self.user, 'Phone', token.key_prefix))
        self.assertIn('name', entries['UPDATE'].details)

    def test_the_account_can_be_named_in_other_rows(self):
        _, raw = self.sign_in()
        self.assertEqual(self.call(raw, '/t/naming/', 'post').json(), {'by': 'sara', 'same': True, 'rows': 1})
        self.assertEqual(ClientApp.objects.get(name='Made by an app').created_by, self.user)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('testpass123'))

    def test_files_in_part_and_bodies_that_are_no_form(self):
        _, raw = self.sign_in()
        response = self.call(raw, '/t/part/', HTTP_RANGE='bytes=2-5', HTTP_X_DLUX_SEND_FROM='/app/media')
        self.assertEqual((response.status_code, response.content), (206, b'2345'))
        self.assertEqual((response['Content-Range'], response['X-Accel-Redirect']), ('bytes 2-5/10', '/_dlux_send/a.pdf'))
        head = self.call(raw, '/t/part/', 'head')
        self.assertEqual((head.status_code, head.content, head['Accept-Ranges']), (206, b'', 'bytes'))
        self.assertEqual(self.call(raw, '/t/part/', HTTP_IF_NONE_MATCH='"a"').status_code, 304)
        self.assertEqual(self.call(raw, '/t/part/', HTTP_RANGE='bytes=900-').status_code, 416)
        body = bytes(range(256)) * 20
        for method in ('put', 'patch', 'post'):
            answer = self.call(raw, '/t/body/', method, data=body, content_type='application/octet-stream').json()
            self.assertEqual(answer, {'length': 5120, 'type': 'application/octet-stream', 'digest': hashlib.sha256(body).hexdigest()})

    def test_a_first_copy_of_many_requests_is_not_slowed(self):
        _, raw = self.sign_in()
        self.assertEqual({self.call(raw).status_code for _ in range(400)}, {200})

    def test_a_streamed_answer_names_the_app_too(self):
        token, raw = self.sign_in()
        b''.join(self.call(raw, '/t/streaming/').streaming_content)
        entry = ActivityLog.objects.get(action='EXPORT')
        self.assertEqual((entry.user, entry.details['via_app_sign_in']), (self.user, token.key_prefix))
        for shown in (format_log_details(entry.details), render_log_details_panel(entry.details)):
            for word in ('a.xlsx', 'Phone', token.key_prefix):
                self.assertIn(word, shown)
            self.assertEqual(shown.count('a.xlsx'), 1)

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


class NotificationTests(ClientAppCase):
    """An app hears about what it may read, and puts no warning away."""

    def titles(self, raw):
        return [item['title'] for item in self.call(raw, reverse('notifications_list')).json()['items']]

    def test_only_records_the_app_may_view(self):
        self.user.user_permissions.add(self.perm('auth.view_user'), self.perm('auth.view_group'))
        details = {'details': {'name': {'old': 'a', 'new': 'b'}}, 'route': 'r'}
        hidden = self.notice('About a user', source_model_key='auth.user', source_object_id=str(self.user.pk), metadata=details)
        self.notice('About a group', source_model_key='auth.group')
        self.notice('About a lost model', source_model_key='gone.model')
        self.notice('About no model', source_model_key='nonsense')
        self.notice('Security', category='security')
        _, raw = self.sign_in()
        answer = self.call(raw, reverse('notifications_list'))
        self.assertEqual([item['title'] for item in answer.json()['items']], ['Security'])
        self.assertEqual((answer.json()['unread_count'], answer.json()['section_counts']), (1, {}))
        self.assertNotContains(answer, 'About')
        self.assertEqual(self.call(raw, reverse('notification_mark_read', args=[hidden.pk]), 'post').status_code, 404)

        self.app.permissions.add(self.perm('auth.view_user'))
        answer = self.call(raw, reverse('notifications_list')).json()
        self.assertEqual([item['title'] for item in answer['items']], ['Security', 'About a user'])
        self.assertEqual((answer['unread_count'], answer['section_counts']), (2, {'auth.user': 1}))
        self.assertEqual(answer['items'][1]['metadata'], {'route': 'r'})
        # The person must be able to, too.
        self.user.user_permissions.clear()
        self.assertEqual(self.titles(raw), ['Security'])

        self.client.force_login(self.user)
        answer = self.client.get(reverse('notifications_list')).json()
        self.assertEqual((len(answer['items']), answer['unread_count']), (5, 5))
        self.assertIn(details, [item['metadata'] for item in answer['items']])

    def test_only_the_rows_the_app_may_read(self):
        self.user.user_permissions.add(self.perm('auth.view_user'), self.perm('auth.view_group'))
        self.app.permissions.add(self.perm('auth.view_user'), self.perm('auth.view_group'))
        other = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        mine, theirs = Group.objects.create(name='mine'), Group.objects.create(name='theirs')
        for title, key, pk in (
            ('Me', 'auth.user', self.user.pk), ('Somebody else', 'auth.user', other.pk), ('Gone', 'auth.user', 999999),
            ('No number', 'auth.user', 'x'), ('Mine', 'auth.group', mine.pk), ('Theirs', 'auth.group', theirs.pk),
        ):
            self.notice(title, source_model_key=key, source_object_id=str(pk))

        def only_mine(queryset, user):
            return queryset.filter(name='mine') if queryset.model is Group else queryset

        access.register_modal_queryset_filter(only_mine)
        self.addCleanup(access.unregister_modal_queryset_filter, only_mine)
        _, raw = self.sign_in()
        answer = self.call(raw, reverse('notifications_list')).json()
        self.assertEqual([item['title'] for item in answer['items']], ['Mine', 'Me'])
        self.assertEqual((answer['unread_count'], answer['section_counts']), (2, {'auth.user': 1, 'auth.group': 1}))
        self.assertEqual(self.call(raw, reverse('notifications_read_all'), 'post').json()['updated'], 2)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('notifications_list')).json()['unread_count'], 4)

    def test_a_deleted_record_stays_on_the_site(self):
        self.user.user_permissions.add(self.perm('auth.view_group'))
        self.app.permissions.add(self.perm('auth.view_group'))
        group = Group.objects.create(name='Night shift')
        _, raw = self.sign_in()
        notify('x', title='Changed', obj=group, recipients=[self.user], to=[])
        self.assertEqual(self.titles(raw), ['Changed'])
        group.delete()
        notify('x', title='Deleted', obj=group, recipients=[self.user], to=[])
        self.assertEqual(self.titles(raw), [])
        self.assertEqual(DluxNotificationState.objects.filter(user=self.user).count(), 2)

    def test_a_number_is_known_however_it_was_written(self):
        self.user.user_permissions.add(self.perm('auth.view_group'))
        self.app.permissions.add(self.perm('auth.view_group'))
        group = Group.objects.create(name='Night shift')
        for title, number in (('Plain', group.pk), ('Padded', f'00{group.pk}'), ('Again', group.pk)):
            self.notice(title, source_model_key='auth.group', source_object_id=str(number))
        _, raw = self.sign_in()
        self.assertCountEqual(self.titles(raw), ['Plain', 'Padded', 'Again'])

    def test_a_number_no_key_can_be_made_of_hides_only_its_notice(self):
        self.user.user_permissions.add(self.perm('auth.view_group'))
        self.app.permissions.add(self.perm('auth.view_group'))
        group = Group.objects.create(name='Night shift')
        self.notice('Good', source_model_key='auth.group', source_object_id=str(group.pk))
        self.notice('Odd', source_model_key='auth.group', source_object_id='(1, 2)')
        _, raw = self.sign_in()
        whole = Group._meta.pk.to_python
        for error in (ValidationError('x'), ValueError('x'), TypeError('x')):
            with self.subTest(error), patch.object(
                    type(Group._meta.pk), 'to_python', autospec=True,
                    side_effect=lambda field, value: whole(value) if value != '(1, 2)' else _raise(error)):
                self.assertEqual(self.titles(raw), ['Good'])

    def test_a_models_own_view_permission_counts(self):
        self.user.user_permissions.add(self.perm('auth.view_user'), self.perm('auth.view_group'))
        self.app.permissions.add(self.perm('auth.view_user'))
        self.notice('About a user', source_model_key='auth.user', source_object_id=str(self.user.pk))
        _, raw = self.sign_in()
        with patch.object(User, 'dlux_notify', {'view_permission': 'auth.view_group'}, create=True):
            self.assertEqual(self.titles(raw), [])
            self.app.permissions.add(self.perm('auth.view_group'))
            self.assertEqual(self.titles(raw), ['About a user'])

    def test_reading_leaves_security_notices_for_the_person(self):
        _, raw = self.sign_in()
        security = self.notice('Security', category='security')
        plain, other = self.notice('Plain'), self.notice('Other')
        hidden = self.notice('About a user', source_model_key='auth.user')
        response = self.call(raw, reverse('notification_mark_read', args=[security.pk]), 'post')
        self.assertEqual((response.status_code, response.json()['error']), (403, 'forbidden'))
        response = self.call(raw, reverse('notification_mark_read', args=[plain.pk]), 'post')
        self.assertTrue(response.json()['item']['read'])
        response = self.call(raw, reverse('notifications_read_all'), 'post')
        self.assertEqual(response.json(), {'success': True, 'updated': 1, 'unread_count': 1})
        unread = set(DluxNotificationState.objects.filter(read_at=None).values_list('notification', flat=True))
        self.assertEqual(unread, {security.pk, hidden.pk})
        self.assertIsNotNone(DluxNotificationState.objects.get(notification=other).read_at)

    def test_an_app_puts_nothing_away(self):
        _, raw = self.sign_in()
        item = self.notice('Read', read=True)
        for url in (reverse('notification_dismiss', args=[item.pk]), reverse('notifications_clear_all')):
            self.assertEqual(self.call(raw, url, 'post').status_code, 403)
        self.assertFalse(DluxNotificationState.objects.exclude(dismissed_at=None).exists())

    def test_the_person_does_as_before(self):
        self.client.force_login(self.user)
        security, plain = self.notice('Security', category='security'), self.notice('Plain', source_model_key='auth.user')
        self.assertEqual(self.client.post(reverse('notification_mark_read', args=[security.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('notifications_read_all')).json(),
                         {'success': True, 'updated': 1, 'unread_count': 0})
        self.assertEqual(self.client.post(reverse('notification_dismiss', args=[plain.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse('notifications_clear_all')).json()['updated'], 1)


class MorePermissionsTests(ClientAppCase):
    """A permission added to an app reaches its sign-ins at once, and their people hear about it."""

    def told(self, user=None):
        return list(DluxNotificationState.objects.filter(
            user=user or self.user, notification__action='account_app_more').values_list('notification__message', flat=True))

    def add(self, *names):
        with self.captureOnCommitCallbacks(execute=True):
            self.app.permissions.add(*map(self.perm, names))

    def test_everybody_signed_in_is_told_once_with_the_names(self):
        other, away = (User.objects.create_user(name, f'{name}@example.org', 'testpass123') for name in ('omar', 'lina'))
        for user in (self.user, self.user, other):
            self.sign_in(user=user)
        self.sign_in(user=away)[0].__class__.objects.filter(user=away).update(expires_at=timezone.now())
        self.add('auth.view_user', 'auth.delete_user', 'auth.view_group')
        for user in (self.user, other):
            self.assertEqual(len(self.told(user)), 1)
            for word in ('Phone', '(view, delete)', '(view)'):
                self.assertIn(word, self.told(user)[0])
        self.assertEqual(self.told(away), [])
        item = DluxNotification.objects.filter(action='account_app_more').first()
        self.assertEqual(item.category, 'security')
        self.assertNotIn('{', item.title + item.message)

    def test_only_what_is_new_is_told(self):
        self.app.permissions.add(self.perm('auth.view_user'))
        _, raw = self.sign_in()
        self.add('auth.view_user')
        self.app.permissions.remove(self.perm('auth.view_user'))
        self.assertEqual(self.told(), [])
        with self.captureOnCommitCallbacks(execute=True):
            self.app.permissions.set([self.perm('auth.view_user')])
        self.assertEqual(len(self.told()), 1)

    def test_nobody_signed_in_nobody_told(self):
        self.add('auth.view_user')
        self.assertFalse(DluxNotification.objects.filter(action='account_app_more').exists())

    def test_somebody_between_approval_and_sign_in_is_told_too(self):
        self.approve()
        self.add('auth.view_user')
        self.assertEqual(len(self.told()), 1)

    def test_a_permission_taken_back_before_the_notice_goes_is_not_told(self):
        self.sign_in()
        with self.captureOnCommitCallbacks() as callbacks:
            self.app.permissions.add(self.perm('auth.view_user'))
        self.app.permissions.clear()
        for callback in callbacks:
            callback()
        self.assertEqual(self.told(), [])

    def test_an_administrator_of_another_scope_reaches_everybody(self):
        from dlux.models import ScopeSettings

        settings_row = ScopeSettings.load()
        settings_row.is_enabled = True
        settings_row.save()
        admin = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        for user, name in ((admin, 'North'), (self.user, 'South')):
            user.profile.scope = Scope.objects.create(name=name)
            user.profile.save()
        self.sign_in()
        with patch('dlux.notifications.get_current_user', return_value=admin):
            self.add('auth.view_user')
        self.assertEqual(len(self.told()), 1)

    def test_a_rule_that_leaves_the_actor_out_still_tells_the_person(self):
        DluxNotificationRule.objects.create(name='Not the actor', delivery_config={'include_actor': False})
        admin = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        self.sign_in()
        with patch('dlux.notifications.get_current_user', return_value=admin):
            self.add('auth.view_user')
        self.assertEqual((len(self.told()), len(self.told(admin))), (1, 0))

    def test_everybody_reads_it_in_their_own_language(self):
        from dlux.translations import get_strings

        other = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        for user, language in ((self.user, 'ar'), (other, 'en')):
            user.profile.preferences = {'language': language}
            user.profile.save()
            self.sign_in(user=user)
        self.add('auth.view_user')
        for user, language in ((self.user, 'ar'), (other, 'en')):
            item = DluxNotification.objects.get(action='account_app_more', states__user=user)
            strings = get_strings(language)
            self.assertEqual(item.title, strings['account_notice_app_more_title'])
            self.assertIn(f"({strings['client_can_view']})", item.message)
            self.assertEqual(item.message.split('Phone')[0], strings['account_notice_app_more_message'].split('{app}')[0])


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
        with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
            before = self.user.password
            self.assertTrue(self.user.check_password('testpass123'))
            self.assertNotEqual(self.user.password, before)
        self.user.first_name = 'Sara'
        self.user.save()
        self.assertEqual(self.call(self.raw).status_code, 200)

    def test_a_password_written_past_the_signals(self):
        hashed = make_password('another-pass-9')

        def saved(**options):
            self.user.password = hashed
            self.user.save(**options)

        def updated():
            User.objects.filter(pk=self.user.pk).update(password=hashed)

        for change in (saved, lambda: saved(update_fields=['password']), updated):
            with self.subTest(change):
                self.user = User.objects.get(pk=self.user.pk)
                self.user.set_password('testpass123')
                self.user.save()
                self.user = User.objects.get(pk=self.user.pk)
                _, raw = self.sign_in()
                code, _ = self.approve()
                self.assertEqual(self.call(raw).status_code, 200)
                change()
                self.assertEqual(self.call(raw).status_code, 401)
                self.assertEqual(self.exchange(code).status_code, 400)

    def test_a_second_password_of_one_object_is_never_a_rehash(self):
        def rehashed(user):
            with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
                self.assertTrue(user.check_password('testpass123'))

        def saved(user):
            user.set_password('testpass123')
            user.save()

        for first in (rehashed, saved):
            for second in (make_password(None), make_password('another-pass-9')):
                with self.subTest(first=first.__name__, usable=not second.startswith('!')):
                    saved(User.objects.get(pk=self.user.pk))
                    user = User.objects.get(pk=self.user.pk)
                    first(user)
                    _, raw = self.sign_in(user=user)
                    self.assertEqual(self.call(raw).status_code, 200)
                    user.password = second
                    user.save(update_fields=['password'])
                    self.assertEqual(self.call(raw).status_code, 401)

    def test_a_sign_in_with_an_object_loaded_before_the_rehash_keeps_them(self):
        users = [User.objects.get(pk=self.user.pk) for _ in range(2)]
        with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
            hashes = {user.check_password('testpass123') and user.password for user in users}
        self.assertEqual(len(hashes - {False, self.user.password}), 2)
        self.assertEqual(self.call(self.raw).status_code, 200)

    def test_a_sign_in_that_ended_is_listed_nowhere(self):
        self.assertEqual(client_apps.live_sign_ins().count(), 1)
        User.objects.filter(pk=self.user.pk).update(password=make_password('another-pass-9'))
        self.assertEqual(self.call(self.raw).status_code, 401)
        self.assertEqual(client_apps.live_sign_ins().count(), 0)
        with self.captureOnCommitCallbacks(execute=True):
            self.app.permissions.add(self.perm('auth.view_user'))
        self.assertFalse(DluxNotification.objects.filter(action='account_app_more').exists())

    def test_postgresql_makes_the_digest_without_an_extension(self):
        from django.db import connection
        from django.db.models import Value

        sql, _ = client_apps._StoredDigest(Value('x')).as_postgresql(ClientToken.objects.all().query.get_compiler('default'), connection)
        self.assertEqual(sql, "ENCODE(SHA256(CONVERT_TO(%s, 'UTF8')), 'hex')")

    def test_a_rehash_keeps_a_waiting_code_too(self):
        code, _ = self.approve()
        with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
            self.assertTrue(User.objects.get(pk=self.user.pk).check_password('testpass123'))
        self.assertNotEqual(User.objects.get(pk=self.user.pk).password, self.user.password)
        self.assertEqual(self.exchange(code).status_code, 200)

    def test_a_password_turned_off(self):
        self.user.set_unusable_password()
        self.user.save()
        self.assertEnded()

    def test_a_password_saved_later_than_it_was_set_is_a_new_one(self):
        def other_field(user):
            user.save(update_fields=['email'])

        for between in (other_field, lambda user: update_last_login(None, user)):
            with self.subTest(between):
                user = User.objects.get(pk=self.user.pk)
                _, raw = self.sign_in(user=user)
                user.set_password('another-pass-9')
                between(user)
                self.assertEqual(self.call(raw).status_code, 200)
                user.save(update_fields=['password'])
                self.assertEqual(self.call(raw).status_code, 401)

    def test_a_password_changed_right_after_the_account_was_made(self):
        for number, second in enumerate((make_password(None), make_password('another-pass-9'))):
            with self.subTest(usable=not second.startswith('!')):
                user = User(username=f'omar{number}', email=f'omar{number}@example.org')
                user.set_password('testpass123')
                user.save()
                # The first save leaves this on the object, as a re-hash does.
                self.assertIsNone(vars(user)['_password'])
                _, raw = self.sign_in(user=user)
                self.assertEqual(self.call(raw).status_code, 200)
                user.password = second
                user.save(update_fields=['password'])
                self.assertEqual(self.call(raw).status_code, 401)

    def test_an_account_that_never_had_a_password_keeps_them(self):
        self.user.set_unusable_password()
        self.user.save()
        _, self.raw = self.sign_in()
        self.user.first_name = 'Sara'
        self.user.save()
        self.user.set_unusable_password()
        self.user.save(update_fields=['password'])
        self.assertEqual(self.call(self.raw).status_code, 200)

    def test_a_new_role(self):
        for role in ('is_staff', 'is_superuser'):
            with self.subTest(role):
                _, self.raw = self.sign_in()
                setattr(self.user, role, True)
                self.user.save()
                self.assertEnded()
        self.assertEqual(DluxNotification.objects.filter(action='account_apps_ended').count(), 2)
        self.assertTrue(ActivityLog.objects.filter(action='APP_SIGN_OUT', object_id=self.user.pk).exists())
        # Taking a role away takes the power away too; nothing has to end.
        _, self.raw = self.sign_in()
        self.user.is_superuser = False
        self.user.save()
        self.assertEqual(self.call(self.raw).status_code, 200)

    def test_a_new_role_without_an_app_tells_nothing(self):
        ClientToken.objects.all().delete()
        ClientGrant.objects.all().delete()
        self.user.is_staff = True
        self.user.save()
        self.assertFalse(DluxNotification.objects.filter(action='account_apps_ended').exists())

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
    'notifications_list', 'notifications_read_all', 'notification_mark_read',
}
