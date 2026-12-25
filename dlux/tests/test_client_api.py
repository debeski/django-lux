"""What an app may do with its token: abilities, the mark on a view, requests and answers, notices."""

import copy
import hashlib
import pickle
from types import SimpleNamespace
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from asgiref.sync import async_to_sync
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.auth.models import Group
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connections, models, transaction
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect
from django.test import Client, SimpleTestCase, override_settings
from django.urls import get_resolver, include, path, reverse
from django.utils.decorators import method_decorator
from django.views import View

from dlux import access, client_api_checks
from dlux.auth import app_abilities, app_requests
from dlux.client_api import Ability, Mark, _declared, client_api, mark_of
from dlux.models import (
    ActivityLog, ClientApp, DluxNotification, DluxNotificationRule, DluxNotificationState, LinkedDevice, Scope, ScopeSettings,
)
from dlux.notifications import notify
from dlux.templatetags.dlux_translation import format_log_details, render_log_details_panel
from dlux.middleware import _answering, get_current_request
from dlux.tests.client_app_case import SHOP, ClientAppCase, User, declared
from dlux.tests.document_files_app.models import Paper
from dlux.translations import get_strings
from dlux.utils import log_user_action

SIGNED_IN = client_api.SIGNED_IN


@client_api(needs=SIGNED_IN)
def _open_view(request):
    return JsonResponse({
        'user': request.user.get_username(), 'superuser': request.user.is_superuser,
        'perms': sorted(request.user.get_all_permissions()),
        'view_user': request.user.has_perm('auth.view_user'),
        'delete_user': request.user.has_perms(['auth.delete_user']),
        'auth_app': request.user.has_module_perms('auth'),
        'method': request.method,
    })


@client_api(needs='shop.people_read')
def _people_view(request):
    return JsonResponse({'may_write': client_api.may(request, 'shop.people_write'), 'odd': client_api.may(request, 'shop.none')})


@client_api(needs=('shop.people_read', 'shop.people_write'))
def _both_view(request):
    return JsonResponse({'method': request.method})


@client_api(needs='shop.people_read', reads=True)
def _search_view(request):
    return JsonResponse({'found': 1})


@client_api(needs='shop.own_note')
def _note_view(request):
    return JsonResponse({'written': 1})


@client_api(needs='shop.not_declared')
def _unknown_view(request):
    return JsonResponse({})


@client_api(needs=SIGNED_IN)
def _saving_view(request):
    request.user.first_name = 'x'
    request.user.save()
    return HttpResponse('saved')


@client_api(needs=SIGNED_IN)
def _password_view(request):
    return JsonResponse({'right': request.user.check_password(request.POST['password'])})


@client_api(needs=SIGNED_IN)
async def _async_password_view(request):
    return JsonResponse({'right': await request.user.acheck_password(request.POST['password'])})


@client_api(needs=SIGNED_IN)
def _session_view(request):
    request.session['a'] = 1
    request.session.save()
    return JsonResponse({})


@client_api(needs=SIGNED_IN)
def _reloading_view(request):
    request.user.refresh_from_db()
    return JsonResponse({
        'superuser': request.user.is_superuser, 'view_user': request.user.has_perm('auth.view_user'),
        'saves': request.user.save is not type(request.user).save,
    })


@client_api(needs=SIGNED_IN)
def _adding_view(request):
    scope = Scope.objects.create(name='From the app')
    scope.name = 'Changed by the app'
    scope.save()
    scope.delete()
    return JsonResponse({})


@client_api(needs=SIGNED_IN)
class _ClassView(View):
    def get(self, request):
        return JsonResponse({'user': request.user.get_username()})


class _ChildView(_ClassView):
    def post(self, request):
        return JsonResponse({})


@method_decorator(login_required, name='dispatch')
class _DecoratedChildView(_ClassView):
    pass


@client_api(needs='shop.own_note')
class _MarkedChildView(_ClassView):
    pass


@method_decorator(client_api(needs=SIGNED_IN), name='dispatch')
class _DispatchView(View):
    def get(self, request):
        return JsonResponse({})


class _DispatchChildView(_DispatchView):
    pass


class _Checked(PermissionRequiredMixin, View):
    permission_required = 'auth.view_user'

    def get(self, request):
        return JsonResponse({})


@client_api(needs=SIGNED_IN)
class _MarkedAboveACheck(View):
    pass


class _CheckedBelowTheMark(_MarkedAboveACheck, _Checked):
    pass


@method_decorator(client_api(needs='shop.own_note'), name='dispatch')
class _DispatchMarkedChildView(_ClassView):
    pass


@client_api(needs='shop.people_read')
class _AsyncClassView(View):
    async def get(self, request):
        return JsonResponse({'user': request.user.get_username()})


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


@client_api(needs=SIGNED_IN)
class _MarkedOtherLibraryView(_OtherLibraryView):
    pass


class _OtherLibraryChildView(_MarkedOtherLibraryView):
    pass


@client_api(needs=SIGNED_IN)
def _caching_view(request):
    cache.set('kept', request.user, 60)
    return JsonResponse({})


@client_api(needs=SIGNED_IN)
def _streaming_view(request):
    def lines():
        log_user_action(request, 'EXPORT', details={'filename': 'a.xlsx', 'count': 3})
        yield b'x'

    return StreamingHttpResponse(lines(), content_type='text/csv')


def _shared_view(request):
    return JsonResponse({})


@client_api(needs=SIGNED_IN)
def _naming_view(request):
    """What a project's write code does with the account it is given."""
    with transaction.atomic():
        own = User.objects.select_for_update().get(pk=request.user.pk)
        app = ClientApp.objects.create(name='Made by an app', app_id='com.example.made', created_by=request.user)
        app.created_by = request.user
        app.save()
        rows = ClientApp.objects.filter(created_by=request.user, created_by__in=[request.user]).update(idle_days=7)
    app.refresh_from_db()
    return JsonResponse({'by': app.created_by.get_username(), 'same': app.created_by == request.user == own, 'rows': rows})


@client_api(needs=SIGNED_IN)
def _body_view(request):
    data = b''.join(iter(lambda: request.read(1024), b''))
    return JsonResponse({'length': len(data), 'type': request.content_type, 'digest': hashlib.sha256(data).hexdigest()})


@client_api(needs=SIGNED_IN)
def _part_view(request):
    """A file sent in part, as a project's own file view answers."""
    if request.headers.get('Range') == 'bytes=900-':
        return HttpResponse('too far', status=416, headers={'Content-Range': 'bytes */10'})
    if request.headers.get('If-None-Match') == '"a"':
        return HttpResponse(status=304)
    return HttpResponse(b'2345', status=206, content_type='application/pdf', headers={
        'Content-Range': 'bytes 2-5/10', 'Accept-Ranges': 'bytes',
        'X-Accel-Redirect': '/_dlux_send/a.pdf' if request.headers.get('X-Dlux-Send-From') else ''})


@client_api(needs=SIGNED_IN)
def _browser_view(request, kind):
    """Answers a view made for browsers gives."""
    if kind == 'page':
        return HttpResponse('<p>Saved</p>')
    if kind == 'back':
        return redirect('/t/open/')
    if kind == 'sign-in':
        return redirect(f"{reverse('login')}?next=/")
    if kind == 'stored':
        return HttpResponse('<p>a file</p>', headers={'Content-Disposition': 'attachment; filename="a.html"'})
    if kind == 'proxy':
        return HttpResponse(headers={'X-Accel-Redirect': '/_dlux_send/a.html'})
    if kind == 'done':
        return HttpResponse(status=204)
    if kind == 'empty':
        return HttpResponse(status=201)
    return HttpResponse('<p>wrong</p>', status=422)


async def _async_view(request):
    return JsonResponse({'user': request.user.get_username()})


def _papers_view(request):
    return JsonResponse({'titles': [paper.title for paper in Paper.objects.order_by('title')]})


@client_api(needs=SIGNED_IN)
async def _async_papers_view(request):
    return JsonResponse({'titles': [paper.title async for paper in Paper.objects.order_by('title')],
                         'count': await Paper.objects.acount()})


@client_api(needs=SIGNED_IN)
def _streamed_papers_view(request):
    def titles():
        for paper in Paper.objects.order_by('title'):
            yield f'{paper.title},'

    return StreamingHttpResponse(titles(), content_type='text/csv')


def _async_inside_view(request):
    async def titles():
        return [paper.title async for paper in Paper.objects.order_by('title')]

    return JsonResponse({'titles': async_to_sync(titles)()})


def _streamed_with_a_note_view(request):
    def pieces():
        try:
            for _paper in Paper.objects.all():
                yield 'x'
            yield 'end'
        finally:
            Paper.objects.create(title='sent')

    return StreamingHttpResponse(pieces(), content_type='text/csv')


@client_api(needs=SIGNED_IN)
async def _async_may_view(request):
    return JsonResponse({'may': client_api.may(request, 'shop.people_read')})


@client_api(needs='shop.people_read')
class _ReadingView(View):
    def get(self, request):
        return JsonResponse({'read': 1})


@client_api(needs='shop.people_write')
class _WritingChildView(_ReadingView):
    def post(self, request):
        return JsonResponse({'written': 1})


class _PastItsParentView(_WritingChildView):
    """Goes round the mark of the class above it."""

    def dispatch(self, request, *args, **kwargs):
        return _ReadingView.dispatch(self, request, *args, **kwargs)


class OtherUrls:
    urlpatterns = [
        path('t/open/', lambda request: JsonResponse({'closed to apps': request.user.get_username()})),
        path('t/class/', client_api(_shared_view, needs='shop.people_read')),
    ]


class OtherAddresses:
    """A project's middleware, after DjangoLux's, that gives a request other addresses."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.urlconf = OtherUrls
        return self.get_response(request)


urlpatterns = [
    path('t/open/', _open_view),
    path('t/people/', _people_view),
    path('t/both/', _both_view),
    path('t/search/', _search_view),
    path('t/note/', _note_view),
    path('t/unknown/', _unknown_view),
    path('t/reloading/', _reloading_view),
    path('t/adding/', _adding_view),
    path('t/child/', _ChildView.as_view()),
    path('t/checked/', _CheckedBelowTheMark.as_view()),
    path('t/caching/', _caching_view),
    path('t/streaming/', _streaming_view),
    path('t/shared/', _shared_view),
    path('t/shared-open/', client_api(_shared_view, needs=SIGNED_IN)),
    path('t/shared-note/', client_api(_shared_view, needs='shop.own_note')),
    path('t/async/', client_api(_async_view, needs='shop.people_read')),
    path('t/async-class/', _AsyncClassView.as_view()),
    path('t/async-may/', _async_may_view),
    path('t/papers/', client_api(_papers_view, needs=SIGNED_IN)),
    path('t/papers-async/', _async_papers_view),
    path('t/papers-streamed/', _streamed_papers_view),
    path('t/papers-inside/', _async_inside_view),
    path('t/papers-note/', _streamed_with_a_note_view),
    path('t/reading/', _ReadingView.as_view()),
    path('t/writing/', _WritingChildView.as_view()),
    path('t/past/', _PastItsParentView.as_view()),
    path('t/naming/', _naming_view),
    path('t/body/', _body_view),
    path('t/part/', _part_view),
    path('t/browser/<slug:kind>/', _browser_view),
    path('t/saving/', _saving_view),
    path('t/password/', _password_view),
    path('t/password-async/', _async_password_view),
    path('t/session/', _session_view),
    path('t/class/', _ClassView.as_view()),
    path('t/closed/', lambda request: HttpResponse('page')),
    path('', include('dlux.urls')),
]


def _raise(error):
    raise error


class AbilityTests(SimpleTestCase):
    def test_what_is_written_is_checked(self):
        for name, permissions, error in (
            ('Read', [], ValueError), ('1read', [], ValueError), ('read.all', [], ValueError), ('', [], ValueError),
            ('read', 'shop.view_product', ValueError), ('read', ['view_product'], ValueError), ('read', [None], ValueError),
        ):
            with self.subTest(name=name, permissions=permissions), self.assertRaises(error):
                Ability(name, permissions=permissions)
        with self.assertRaises(TypeError):
            Ability('read')

    def test_the_names_and_the_text_come_from_the_app(self):
        with declared(Ability('files_read', permissions=['drive.view_file']), app='cloud') as patched:
            ability = patched.return_value[0]['cloud.files_read']
        self.assertEqual((ability.text_key, ability.permissions, ability.writes), ('ability_cloud_files_read', ('drive.view_file',), False))

    def _read(self, abilities):
        config = SimpleNamespace(name='shop', label='shop', module=None)
        _declared.cache_clear()
        self.addCleanup(_declared.cache_clear)
        with patch('dlux.client_api.apps.get_app_configs', return_value=[config]), \
                patch('dlux.client_api.module_has_submodule', return_value=True), \
                patch('dlux.client_api.import_module', return_value=SimpleNamespace(**abilities)):
            return _declared()

    def test_the_file_of_an_app_is_read(self):
        found, problems = self._read({'ABILITIES': [Ability('read', permissions=[])]})
        self.assertEqual((list(found), problems), (['shop.read'], []))

    def test_a_broken_file_gives_nothing_and_says_so(self):
        for broken in ({}, {'ABILITIES': ['read']}, {'ABILITIES': [Ability('a', permissions=[]), Ability('a', permissions=[])]}):
            with self.subTest(broken), self.assertLogs('dlux', 'ERROR'):
                problems = self._read(broken)[1]
                self.assertEqual(len(problems), 1)
                self.assertIn('shop.app_abilities', problems[0])

    def test_words_for_people_and_for_the_administrator(self):
        with declared(*SHOP) as patched:
            read, write = (patched.return_value[0][f'shop.{name}'] for name in ('people_read', 'people_write'))
        lines = app_abilities.in_words([read, write], {'ability_shop_people_read': 'See who works here'})
        self.assertEqual(lines[0], {
            'name': 'shop.people_read', 'label': 'See who works here', 'writes': False, 'takes': 'auth.view_user'})
        self.assertEqual((lines[1]['label'], lines[1]['writes']), ('shop.people_write', True))


class CheckTests(SimpleTestCase):
    def ids(self, messages):
        return [message.id for message in messages]

    def test_an_unknown_name_in_a_mark_stops_the_check(self):
        with declared(*SHOP), override_settings(ROOT_URLCONF='dlux.tests.test_client_api'):
            messages = client_api_checks.check_abilities()
        self.assertEqual(self.ids(messages), ['dlux.E302'])
        self.assertIn('shop.not_declared', messages[0].msg)

    def test_a_broken_file_stops_the_check(self):
        with patch('dlux.client_api._declared', return_value=({}, ['shop.app_abilities: no'])):
            self.assertEqual(self.ids(client_api_checks.check_abilities()), ['dlux.E301'])

    def test_a_list_that_can_be_read_once_is_kept(self):
        wanted = Ability('stock_read', permissions=(perm for perm in ['shop.view_product']))
        self.assertEqual(wanted.permissions, ('shop.view_product',))

    def test_a_missing_text_is_a_warning_in_each_language(self):
        with declared(SHOP[0]):
            messages = client_api_checks.check_ability_texts()
        self.assertEqual(self.ids(messages), ['dlux.W303'])
        for language in ('en', 'ar'):
            self.assertIn(f'ability_shop_people_read ({language})', messages[0].msg)
        with declared():
            self.assertEqual(client_api_checks.check_ability_texts(), [])

    def test_only_a_required_cascade_may_point_at_a_device(self):
        from dlux.models.client_apps import relations_to
        from dlux.tests.document_files_app.models import DeviceVisit, PushAddress, PushTopic

        self.assertEqual({r.related_model for r in relations_to(LinkedDevice)}, {PushAddress, DeviceVisit})
        # VisitedPlace reads its visits through a GenericRelation: no key of its own points at them.
        self.assertEqual(relations_to(DeviceVisit), [])
        self.assertEqual(client_api_checks.check_links_to_devices(), [])
        # Also on a row that hangs on a row about a device.
        for model, name in ((PushAddress, 'device'), (PushTopic, 'push_address')):
            field = model._meta.get_field(name)
            for target, attribute, value in (
                (field, 'null', True), (field.remote_field, 'on_delete', models.PROTECT), (field.remote_field, 'on_delete', models.DO_NOTHING),
            ):
                with self.subTest(model=model, attribute=attribute), patch.object(target, attribute, value):
                    messages = client_api_checks.check_links_to_devices()
                    self.assertEqual(self.ids(messages), ['dlux.E304'])
                    self.assertIn(f'{model._meta.label}.{name}', messages[0].msg)


class MarkTests(SimpleTestCase):
    def test_a_mark_says_what_it_needs(self):
        for call in (lambda: client_api(_shared_view), lambda: client_api(), lambda: client_api(needs=_shared_view)):
            with self.assertRaises(TypeError):
                call()
        with self.assertRaises(ValueError):
            client_api(needs=())

    def test_what_each_method_takes(self):
        with declared(*SHOP):
            for needs, reads, method, taken in (
                (SIGNED_IN, False, 'POST', []),
                (('shop.people_read',), False, 'GET', ['shop.people_read']),
                (('shop.people_read',), False, 'POST', None),
                (('shop.people_read',), True, 'POST', ['shop.people_read']),
                (('shop.own_note',), False, 'GET', ['shop.own_note']),
                (('shop.own_note',), False, 'DELETE', ['shop.own_note']),
                (('shop.people_read', 'shop.people_write'), False, 'HEAD', ['shop.people_read']),
                (('shop.people_read', 'shop.people_write'), False, 'PATCH', ['shop.people_write']),
                (('shop.people_read', 'shop.gone'), False, 'GET', None),
            ):
                with self.subTest(needs=needs, method=method):
                    wanted = Mark(needs, reads).wanted(method)
                    self.assertEqual(wanted if wanted is None else [ability.full_name for ability in wanted], taken)

    def test_only_the_marked_class_takes_part(self):
        note, everybody = ('shop.own_note',), SIGNED_IN
        for view, needs in (
            (_ClassView, everybody), (_ChildView, None), (_DecoratedChildView, None), (_MarkedChildView, note),
            (_DispatchView, everybody), (_DispatchChildView, None), (_DispatchMarkedChildView, note),
            (_MarkedOtherLibraryView, everybody), (_OtherLibraryChildView, None), (_OtherLibraryView, None),
        ):
            with self.subTest(view):
                for called in (view.as_view(), login_required(view.as_view())):
                    self.assertEqual(getattr(mark_of(called), 'needs', None), needs)
        # Marked where it is called: the class stays closed elsewhere.
        self.assertEqual(mark_of(client_api(_ChildView.as_view(), needs='shop.own_note')).needs, note)
        self.assertIsNone(mark_of(_ChildView.as_view()))


@override_settings(ROOT_URLCONF='dlux.tests.test_client_api')
class ApiCase(ClientAppCase):
    pass


class WhatAnAppMayDoTests(ApiCase):
    def test_no_more_than_the_person_nor_the_app(self):
        self.give('people_write')
        self.may('auth.view_user', 'auth.delete_user')
        _, raw = self.sign_in()
        data = self.call(raw).json()
        self.assertEqual(data['perms'], ['auth.view_user'])
        self.assertEqual((data['view_user'], data['delete_user'], data['auth_app']), (True, False, True))

    def test_the_three_answers_to_an_ability(self):
        _, raw = self.sign_in()
        self.may('auth.view_user')
        self.assertRefused(self.call(raw, '/t/people/'), 403, 'not_given', ability='shop.people_read')
        self.give('people_read')
        self.assertEqual(self.call(raw, '/t/people/').json(), {'may_write': False, 'odd': False})
        self.user.user_permissions.clear()
        self.assertRefused(self.call(raw, '/t/people/'), 403, 'forbidden')
        self.assertNotIn('ability', self.call(raw, '/t/people/').json())

    def test_inside_a_view_the_same_question(self):
        self.give('people_read', 'people_write')
        self.may('auth.view_user')
        _, raw = self.sign_in()
        self.assertFalse(self.call(raw, '/t/people/').json()['may_write'])
        self.may('auth.change_user')
        self.assertTrue(self.call(raw, '/t/people/').json()['may_write'])
        # A browser is only asked about the person.
        self.take('people_write')
        self.client.force_login(self.user)
        self.assertTrue(self.client.get('/t/people/').json()['may_write'])

    def test_the_mark_checks_browsers_too(self):
        response = self.client.get('/t/people/', headers={'Accept': 'text/html'})
        self.assertRedirects(response, f"{reverse('login')}?next=/t/people/", fetch_redirect_response=False)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/t/people/').status_code, 403)
        self.may('auth.view_user')
        self.assertEqual(self.client.get('/t/people/').status_code, 200)
        # A mark that only reads opens nothing that changes data, for nobody.
        self.assertEqual(self.client.post('/t/people/').status_code, 403)
        self.assertEqual(self.client.post('/t/search/').status_code, 200)
        self.assertEqual(self.client.get('/t/unknown/').status_code, 403)
        self.assertEqual(self.client.get('/t/open/').status_code, 200)

    def test_reading_and_changing(self):
        self.may('auth.view_user', 'auth.change_user')
        self.give('people_read')
        _, raw = self.sign_in()
        self.assertEqual(self.call(raw, '/t/both/').status_code, 200)
        self.assertEqual(self.call(raw, '/t/search/', 'post').status_code, 200)
        self.assertRefused(self.call(raw, '/t/both/', 'post'), 403, 'not_given', ability='shop.people_write')
        self.assertRefused(self.call(raw, '/t/people/', 'delete'), 403, 'forbidden')
        self.assertRefused(self.call(raw, '/t/note/'), 403, 'not_given', ability='shop.own_note')
        self.give('people_write', 'own_note')
        self.assertEqual(self.call(raw, '/t/both/', 'post').json(), {'method': 'POST'})
        self.assertEqual(self.call(raw, '/t/note/', 'post').json(), {'written': 1})

    def test_an_unknown_ability_refuses_everybody(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        _, raw = self.sign_in(root)
        self.assertRefused(self.call(raw, '/t/unknown/'), 403, 'forbidden')

    def test_a_superuser_is_only_what_the_app_was_given(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        self.give('people_read')
        _, raw = self.sign_in(root)
        data = self.call(raw).json()
        self.assertEqual((data['superuser'], data['perms'], data['delete_user']), (False, ['auth.view_user'], False))
        root.refresh_from_db()
        self.assertTrue(root.is_superuser)

    def test_the_limited_account_is_never_saved(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        _, raw = self.sign_in(root)
        self.assertRefused(self.call(raw, '/t/saving/'), 403, 'forbidden')
        root.refresh_from_db()
        self.assertEqual((root.is_superuser, root.first_name), (True, ''))
        limited = app_requests.limited_user(User.objects.get(pk=root.pk), self.app)
        for name in ('save', 'delete', 'save_base'):
            with self.assertRaises(PermissionDenied):
                getattr(limited, name)()

    def test_async_questions_get_the_same_answer(self):
        self.give('people_read')
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        limited = app_requests.limited_user(User.objects.get(pk=root.pk), self.app)
        self.assertTrue(async_to_sync(limited.ahas_perm)('auth.view_user'))
        self.assertFalse(async_to_sync(limited.ahas_perms)(['auth.view_user', 'auth.add_user']))
        self.assertFalse(async_to_sync(limited.ahas_module_perms)('dlux'))
        self.assertEqual(async_to_sync(limited.aget_all_permissions)(), {'auth.view_user'})

    def test_every_unmarked_page_refuses(self):
        root = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        _, raw = self.sign_in(root)
        for url in (
            '/t/closed/', '/t/shared/', '/t/child/', '/', reverse('user_profile'), reverse('options_view'), self.ask(), '/nothing/here/',
            reverse('manage_links'), reverse('api_get_model_details', args=['auth', 'user', self.user.pk]),
        ):
            for method in ('get', 'post'):
                with self.subTest(url=url, method=method):
                    self.assertRefused(self.call(raw, url, method), 403, 'forbidden')

    def test_the_routes_an_app_may_call(self):
        marked = set()

        def walk(patterns):
            for item in patterns:
                if hasattr(item, 'url_patterns'):
                    walk(item.url_patterns)
                elif mark_of(item.callback):
                    marked.add(item.name)

        walk(get_resolver('dlux.urls').url_patterns)
        self.assertEqual(marked, {
            'client_account', 'client_device', 'notifications_list', 'notification_mark_read', 'notifications_read_all'})

    def test_without_a_token_an_app_gets_no_page(self):
        for url in ('/t/open/', '/t/class/', '/t/async/', reverse('client_account')):
            for headers in ({}, {'Accept': '*/*'}, {'Accept': 'application/json'}, {'Authorization': 'Bearer '}):
                self.assertRefused(Client().get(url, headers=headers), 401, 'invalid_token')
            page = Client().get(url, headers={'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8'})
            self.assertRedirects(page, f"{reverse('login')}?next={url}", fetch_redirect_response=False)

    def test_classes_and_async_views_take_part(self):
        self.give('people_read')
        self.may('auth.view_user')
        _, raw = self.sign_in()
        for url in ('/t/class/', '/t/async/', '/t/async-class/'):
            self.assertEqual(self.call(raw, url).json(), {'user': 'sara'})
        self.user.user_permissions.clear()
        self.client.force_login(self.user)
        for url in ('/t/async/', '/t/async-class/'):
            self.assertRefused(self.call(raw, url), 403, 'forbidden')
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(Client().get(url, headers={'Accept': 'text/html,*/*'}).status_code, 302)

    def test_a_mark_leaves_the_checks_of_a_subclass_alone(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/t/checked/').status_code, 403)
        self.may('auth.view_user')
        self.assertEqual(self.client.get('/t/checked/').status_code, 200)

    def test_a_marked_subclass_is_judged_by_its_own_mark(self):
        self.may('auth.view_user', 'auth.change_user')
        self.client.force_login(self.user)
        self.assertEqual(self.client.post('/t/writing/').json(), {'written': 1})
        _, raw = self.sign_in()
        self.give('people_read')
        self.assertRefused(self.call(raw, '/t/writing/', 'post'), 403, 'not_given', ability='shop.people_write')
        self.take('people_read')
        self.give('people_write')
        self.assertEqual(self.call(raw, '/t/writing/', 'post').json(), {'written': 1})
        self.assertEqual(self.call(raw, '/t/writing/').json(), {'read': 1})

    def test_going_round_a_mark_leaves_the_one_above(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/t/past/').status_code, 403)
        self.may('auth.view_user')
        self.assertEqual(self.client.get('/t/past/').status_code, 200)

    def test_inside_an_async_view_the_same_question(self):
        self.give('people_read')
        _, raw = self.sign_in()
        self.client.force_login(self.user)
        for allowed in (False, True):
            if allowed:
                self.may('auth.view_user')
            self.assertEqual(self.call(raw, '/t/async-may/').json(), {'may': allowed})
            self.assertEqual(self.client.get('/t/async-may/').json(), {'may': allowed})

    def test_the_view_that_runs_is_the_one_that_is_asked(self):
        after = [*settings.MIDDLEWARE, 'dlux.tests.test_client_api.OtherAddresses']
        _, raw = self.sign_in()
        with override_settings(MIDDLEWARE=after):
            for method in ('get', 'post'):
                self.assertRefused(self.call(raw, '/t/open/', method), 403, 'forbidden')
            self.assertRefused(self.call(raw, '/t/class/'), 403, 'not_given', ability='shop.people_read')
            self.give('people_read')
            self.may('auth.view_user')
            self.assertEqual(self.call(raw, '/t/class/').status_code, 200)

    def test_a_mark_in_the_url_list_is_for_that_route(self):
        _, raw = self.sign_in()
        for url, status in (('/t/shared/', 403), ('/t/shared-open/', 200), ('/t/shared-note/', 403)):
            self.assertEqual(self.call(raw, url, 'post').status_code, status, url)
        self.assertFalse(hasattr(_shared_view, 'dlux_client_api'))

    @override_settings(PASSWORD_HASHERS=[
        'django.contrib.auth.hashers.PBKDF2PasswordHasher', 'django.contrib.auth.hashers.MD5PasswordHasher'])
    def test_a_right_password_with_an_outdated_hash_is_right(self):
        for url in ('/t/password/', '/t/password-async/'):
            with self.subTest(url):
                User.objects.filter(pk=self.user.pk).update(password=make_password('testpass123', hasher='md5'))
                self.user.refresh_from_db()
                raw = self.sign_in()[1]
                for password, right in (('wrong', False), ('testpass123', True), ('testpass123', True)):
                    self.assertEqual(self.call(raw, url, 'post', data={'password': password}).json(), {'right': right})
                self.user.refresh_from_db()
                self.assertTrue(self.user.password.startswith('pbkdf2_'))
                self.assertIs(self.works(raw), True)

    def test_a_limited_account_out_of_a_cache_or_copied_is_limited(self):
        self.may('auth.view_user', 'auth.delete_user')
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.give('people_read')
        _, raw = self.sign_in(User.objects.get(pk=self.user.pk))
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

    def test_loading_the_account_again_gives_no_power_back(self):
        User.objects.filter(pk=self.user.pk).update(is_superuser=True, is_staff=True)
        _, raw = self.sign_in(User.objects.get(pk=self.user.pk))
        self.assertEqual(self.call(raw, '/t/reloading/').json(), {'superuser': False, 'view_user': False, 'saves': True})
        user = app_requests.limited_user(User.objects.get(pk=self.user.pk), self.app)
        async_to_sync(user.arefresh_from_db)()
        self.assertFalse(user.is_superuser)
        user.refresh_from_db(fields=['is_superuser', 'first_name'])
        self.assertFalse(user.is_superuser)


class RequestTests(ApiCase):
    def test_the_log_names_the_app_and_the_device(self):
        _, raw = self.sign_in(device_name='Till phone')
        self.assertEqual(self.call(raw, '/t/adding/', 'post').status_code, 200)
        entries = {entry.action: entry for entry in ActivityLog.objects.filter(model_key='dlux.scope')}
        self.assertEqual(set(entries), {'CREATE', 'UPDATE', 'DELETE'})
        for entry in entries.values():
            self.assertEqual(
                (entry.user, entry.details['via_app'], entry.details['via_app_device']), (self.user, 'Phone', 'Till phone'))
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
        too_far = self.call(raw, '/t/part/', HTTP_RANGE='bytes=900-')
        self.assertEqual((too_far.status_code, too_far['Content-Range']), (416, 'bytes */10'))
        body = bytes(range(256)) * 20
        for method in ('put', 'patch', 'post'):
            answer = self.call(raw, '/t/body/', method, data=body, content_type='application/octet-stream').json()
            self.assertEqual(answer, {'length': 5120, 'type': 'application/octet-stream', 'digest': hashlib.sha256(body).hexdigest()})

    def test_a_page_is_never_taken_for_a_success(self):
        _, raw = self.sign_in()
        for kind in ('page', 'back'):
            with self.assertLogs('dlux', 'ERROR'):
                self.assertRefused(self.call(raw, f'/t/browser/{kind}/', 'post'), 500, 'not_an_app_answer')
        self.assertRefused(self.call(raw, '/t/browser/sign-in/'), 403, 'forbidden')
        self.assertRefused(self.call(raw, '/t/browser/wrong/'), 422, 'request_failed')
        self.assertEqual(self.call(raw, '/t/browser/stored/').content, b'<p>a file</p>')
        self.assertEqual(self.call(raw, '/t/browser/proxy/').status_code, 200)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/t/browser/back/').status_code, 302)

    def test_an_empty_answer_is_a_success(self):
        _, raw = self.sign_in()
        for kind, status in (('done', 204), ('empty', 201)):
            self.assertEqual(self.call(raw, f'/t/browser/{kind}/', 'post').status_code, status)
        self.assertEqual(self.call(raw, '/t/class/', 'options')['Allow'], 'GET, HEAD, OPTIONS')

    def test_a_refusal_is_in_the_persons_language(self):
        self.user.profile.preferences = {'language': 'ar'}
        self.user.profile.save()
        _, raw = self.sign_in()
        arabic = get_strings('ar')
        for url, key in (('/t/people/', 'client_error_not_given'), ('/t/closed/', 'client_error_route')):
            self.assertEqual(self.call(raw, url).json()['error_description'], arabic[key])

    def test_a_first_copy_of_many_requests_is_not_slowed(self):
        _, raw = self.sign_in()
        self.assertEqual({self.call(raw).status_code for _ in range(400)}, {200})

    def test_a_streamed_answer_names_the_app_too(self):
        _, raw = self.sign_in(device_name='Till phone')
        b''.join(self.call(raw, '/t/streaming/').streaming_content)
        entry = ActivityLog.objects.get(action='EXPORT')
        self.assertEqual((entry.user, entry.details['via_app_device']), (self.user, 'Till phone'))
        for shown in (format_log_details(entry.details), render_log_details_panel(entry.details)):
            for word in ('a.xlsx', 'Phone', 'Till phone'):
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
        self.give('own_note')
        _, raw = self.sign_in()
        with self.modify_settings(MIDDLEWARE={'append': 'django.middleware.csrf.CsrfViewMiddleware'}):
            browser = Client(enforce_csrf_checks=True)
            self.assertEqual(browser.post('/t/note/', HTTP_AUTHORIZATION=f'Bearer {raw}').status_code, 200)
            browser.force_login(self.user)
            self.assertEqual(browser.post('/t/note/').status_code, 403)
            response = browser.post('/t/note/', HTTP_AUTHORIZATION=f'Bearer {raw}')
            self.assertRefused(response, 400, 'invalid_request')
            self.assertNotIn(settings.SESSION_COOKIE_NAME, response.cookies)
            self.assertEqual(browser.post('/t/note/', HTTP_AUTHORIZATION='Bearer other-scheme').status_code, 403)

    def test_wrong_tokens(self):
        device, raw = self.sign_in()
        for wrong in (raw + 'x', 'dluxt_' + device.token_hash):
            response = self.call(wrong)
            self.assertRefused(response, 401, 'invalid_token')
            self.assertEqual(response['WWW-Authenticate'], 'Bearer error="invalid_token"')

    def test_wrong_tokens_are_limited_and_right_ones_are_not(self):
        _, raw = self.sign_in()
        answers = [self.call('dluxt_wrong').status_code for _ in range(61)]
        self.assertEqual((set(answers[:60]), answers[60]), ({401}, 429))
        self.assertEqual(self.call(raw).status_code, 200)

    def test_other_tokens_are_left_alone(self):
        response = self.api.get('/t/closed/', HTTP_AUTHORIZATION='Bearer dlxc_project')
        self.assertNotEqual(response.status_code, 401)
        self.assertFalse(hasattr(response.wsgi_request, 'dlux_client'))

    def test_a_password_that_must_change_comes_first(self):
        _, raw = self.sign_in()
        self.user.profile.preferences = {'force_password_change': True}
        self.user.profile.save()
        self.assertRefused(self.call(raw), 403, 'password_change_required')

    def test_a_site_not_set_up(self):
        _, raw = self.sign_in()
        with override_settings(DLUX_CONFIG={'is_configured': False}):
            self.assertRefused(self.call(raw), 503, 'temporarily_unavailable')
            self.assertEqual(self.exchange('x').status_code, 503)

    def test_who_and_what(self):
        self.give('people_read', 'groups_read')
        self.may('auth.view_user')
        device, raw = self.sign_in(device_name='Till', device_model='Pixel 9', device_system='Android 16', app_version='2.1')
        self.user.first_name, self.user.last_name = 'Sara', 'Ali'
        self.user.save()
        answer = self.call(raw, reverse('client_account')).json()
        self.assertEqual({name: answer[name] for name in ('link_id', 'username', 'full_name', 'abilities', 'device')}, {
            'link_id': str(device.link_id), 'username': 'sara', 'full_name': 'Sara Ali', 'abilities': ['shop.people_read'],
            'device': {'name': 'Till', 'model': 'Pixel 9', 'system': 'Android 16', 'app_version': '2.1'}})
        self.assertTrue(answer['language'] and answer['site_name'])
        self.assertRegex(answer['expires_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        # A browser may ask too: a page of the project can show what the account may do.
        self.client.force_login(self.user)
        answer = self.client.get(reverse('client_account')).json()
        self.assertEqual((answer['link_id'], answer['device'], answer['abilities']), (
            None, None, ['shop.people_read', 'shop.own_book', 'shop.own_note']))

    def test_the_app_says_what_changed_on_the_device(self):
        device, raw = self.sign_in(device_name='Till', device_model='Pixel 9', app_version='2.1')
        response = self.call(raw, reverse('client_device'), 'post', data={'app_version': '2.2\n', 'device_name': 'x', 'device_system': 'A' * 99})
        self.assertEqual((response.status_code, response.json()), (200, {}))
        device.refresh_from_db()
        self.assertEqual((device.name, device.model, device.system, device.app_version), ('Till', 'Pixel 9', 'A' * 80, '2.2'))
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('client_device')).status_code, 403)


class ScopeTests(ApiCase):
    """Which rows somebody sees does not depend on how the view is written."""

    def setUp(self):
        super().setUp()
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        ours, theirs = (Scope.objects.create(name=name) for name in ('Ours', 'Theirs'))
        for scope in (ours, theirs):
            Paper.objects.create(title=f'of {scope.name}', scope=scope)
        self.user.profile.scope = ours
        self.user.profile.save()

    def seen(self, call):
        streamed = b''.join(call('/t/papers-streamed/').streaming_content).decode()
        answer = call('/t/papers-async/').json()
        self.assertEqual(answer['count'], len(answer['titles']))
        return [call('/t/papers/').json()['titles'], answer['titles'], streamed.strip(',').split(',')]

    def test_an_app_and_a_browser(self):
        _, raw = self.sign_in()
        self.client.force_login(self.user)
        for call in (lambda url: self.call(raw, url), self.client.get):
            self.assertEqual(self.seen(call), [['of Ours']] * 3)
        self.user.profile.scope = None
        self.user.profile.save()
        self.assertEqual(self.client.get('/t/papers-async/').json()['titles'], [])

    def test_a_superuser_sees_all_and_so_does_everybody_without_scopes(self):
        self.client.force_login(User.objects.create_superuser('boss', 'boss@example.org', 'testpass123'))
        self.assertEqual(self.seen(self.client.get), [['of Ours', 'of Theirs']] * 3)
        ScopeSettings.objects.update(is_enabled=False)
        self.client.force_login(self.user)
        self.assertEqual(self.seen(self.client.get), [['of Ours', 'of Theirs']] * 3)

    def test_async_code_inside_an_ordinary_view(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/t/papers-inside/').json(), {'titles': ['of Ours']})
        ScopeSettings.objects.update(is_enabled=False)
        self.assertEqual(self.client.get('/t/papers-inside/').json(), {'titles': ['of Ours', 'of Theirs']})

    def test_a_stream_that_is_left_early_ends_as_the_same_person(self):
        self.client.force_login(self.user)
        for early in (False, True):
            answer = self.client.get('/t/papers-note/')
            pieces = iter(answer.streaming_content)
            next(pieces)
            if not early:
                list(pieces)
            # The end of a request closes its connection, which here is the test's own.
            with patch.object(connections['default'], 'close_if_unusable_or_obsolete'):
                answer.close()
            note = Paper.all_objects.get(title='sent')
            self.assertEqual((note.scope, note.created_by), (self.user.profile.scope, self.user), early)
            Paper.all_objects.filter(title='sent').hard_delete()
        self.assertIsNone(get_current_request())

    def test_async_code_that_cannot_tell_the_scope_shows_nothing(self):
        from django.core.exceptions import SynchronousOnlyOperation

        async def titles():
            return [paper.title async for paper in Paper.objects.all()]

        with _answering(SimpleNamespace(user=User.objects.get(pk=self.user.pk))):
            with self.assertRaises(SynchronousOnlyOperation):
                async_to_sync(titles)()


class NotificationTests(ApiCase):
    """An app hears about what it may read, and puts no warning away."""

    def titles(self, raw):
        return [item['title'] for item in self.call(raw, reverse('notifications_list')).json()['items']]

    def test_only_records_the_app_may_view(self):
        self.may('auth.view_user', 'auth.view_group')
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

        self.give('people_read')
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
        self.may('auth.view_user', 'auth.view_group')
        self.give('people_read', 'groups_read')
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
        self.may('auth.view_group')
        self.give('groups_read')
        group = Group.objects.create(name='Night shift')
        _, raw = self.sign_in()
        notify('x', title='Changed', obj=group, recipients=[self.user], to=[])
        self.assertEqual(self.titles(raw), ['Changed'])
        group.delete()
        notify('x', title='Deleted', obj=group, recipients=[self.user], to=[])
        self.assertEqual(self.titles(raw), [])
        self.assertEqual(DluxNotificationState.objects.filter(user=self.user).count(), 2)

    def test_a_number_is_known_however_it_was_written(self):
        self.may('auth.view_group')
        self.give('groups_read')
        group = Group.objects.create(name='Night shift')
        for title, number in (('Plain', group.pk), ('Padded', f'00{group.pk}'), ('Again', group.pk)):
            self.notice(title, source_model_key='auth.group', source_object_id=str(number))
        _, raw = self.sign_in()
        self.assertCountEqual(self.titles(raw), ['Plain', 'Padded', 'Again'])

    def test_a_number_no_key_can_be_made_of_hides_only_its_notice(self):
        self.may('auth.view_group')
        self.give('groups_read')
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
        self.may('auth.view_user', 'auth.view_group')
        self.give('people_read')
        self.notice('About a user', source_model_key='auth.user', source_object_id=str(self.user.pk))
        _, raw = self.sign_in()
        with patch.object(User, 'dlux_notify', {'view_permission': 'auth.view_group'}, create=True):
            self.assertEqual(self.titles(raw), [])
            self.give('groups_read')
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


class MoreAbilitiesTests(ApiCase):
    """An ability added to an app works at once on its devices, and their people hear about it."""

    def add(self, *names):
        with self.captureOnCommitCallbacks(execute=True):
            return self.give(*names)

    def test_everybody_signed_in_is_told_once_with_the_names(self):
        other, away = (User.objects.create_user(name, f'{name}@example.org', 'testpass123') for name in ('omar', 'lina'))
        for user in (self.user, self.user, other, away):
            self.sign_in(user)
        LinkedDevice.objects.filter(user=away).update(token_hash=None)
        self.assertEqual(self.add('people_read', 'groups_read'), (['shop.groups_read', 'shop.people_read'], []))
        for user in (self.user, other):
            self.assertEqual(len(self.told('app_more', user)), 1)
            for word in ('Phone', 'shop.people_read, shop.groups_read'):
                self.assertIn(word, self.told('app_more', user)[0])
        self.assertEqual(self.told('app_more', away), [])
        item = DluxNotification.objects.filter(action='account_app_more').first()
        self.assertEqual(item.category, 'security')
        self.assertNotIn('{', item.title + item.message)

    def test_only_what_is_new_is_told(self):
        self.give('people_read')
        self.sign_in()
        self.assertEqual(self.add('people_read'), ([], []))
        self.assertEqual(self.take('people_read'), ([], ['shop.people_read']))
        self.assertEqual(self.told('app_more'), [])
        self.add('people_read')
        self.assertEqual(len(self.told('app_more')), 1)

    def test_what_nobody_declares_is_not_given_but_kept(self):
        self.assertEqual(app_abilities.give(self.app, ['shop.people_read', 'shop.gone']), (['shop.people_read'], []))
        ClientApp.objects.filter(pk=self.app.pk).update(abilities=['shop.gone', 'shop.people_read'])
        self.app.refresh_from_db()
        self.assertEqual(app_abilities.give(self.app, ['shop.people_read', 'shop.gone', 'shop.never']), ([], []))
        self.assertEqual(self.app.abilities, ['shop.people_read', 'shop.gone'])
        self.assertEqual(app_abilities.give(self.app, []), ([], ['shop.gone', 'shop.people_read']))

    def test_nobody_signed_in_nobody_told(self):
        self.add('people_read')
        self.assertFalse(DluxNotification.objects.filter(action='account_app_more').exists())

    def test_somebody_between_approval_and_sign_in_is_told_too(self):
        self.approve()
        self.add('people_read')
        self.assertEqual(len(self.told('app_more')), 1)

    def test_an_ability_taken_back_before_the_notice_goes_is_not_told(self):
        self.sign_in()
        with self.captureOnCommitCallbacks() as callbacks:
            self.give('people_read')
        self.take('people_read')
        for callback in callbacks:
            callback()
        self.assertEqual(self.told('app_more'), [])

    def test_an_administrator_of_another_scope_reaches_everybody(self):
        settings_row = ScopeSettings.load()
        settings_row.is_enabled = True
        settings_row.save()
        admin = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        for user, name in ((admin, 'North'), (self.user, 'South')):
            user.profile.scope = Scope.objects.create(name=name)
            user.profile.save()
        self.sign_in()
        with patch('dlux.notifications.get_current_user', return_value=admin):
            self.add('people_read')
        self.assertEqual(len(self.told('app_more')), 1)

    def test_a_rule_that_leaves_the_actor_out_still_tells_the_person(self):
        DluxNotificationRule.objects.create(name='Not the actor', delivery_config={'include_actor': False})
        admin = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        self.sign_in()
        with patch('dlux.notifications.get_current_user', return_value=admin):
            self.add('people_read')
        self.assertEqual((len(self.told('app_more')), len(self.told('app_more', admin))), (1, 0))

    def test_everybody_reads_it_in_their_own_language(self):
        other = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        for user, language in ((self.user, 'ar'), (other, 'en')):
            user.profile.preferences = {'language': language}
            user.profile.save()
            self.sign_in(user)
        self.add('people_read')
        for user, language in ((self.user, 'ar'), (other, 'en')):
            item = DluxNotification.objects.get(action='account_app_more', states__user=user)
            strings = get_strings(language)
            self.assertEqual(item.title, strings['account_notice_app_more_title'])
            self.assertEqual(item.message.split('Phone')[0], strings['account_notice_app_more_message'].split('{app}')[0])
