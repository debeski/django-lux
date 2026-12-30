"""What may become a menu entry: judged by the view itself, not by the name of its route."""

import json
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.cache import cache
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import path
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import RedirectView, TemplateView
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST, require_safe

from dlux.discovery import (
    build_default_sidebar_config, build_sidebar_navigation, discover_routes, discover_routes_for, sanitize_navbar_config, sanitize_sidebar_config,
    undrawn_route_names,
)
from dlux.discovery.callbacks import accepts_visit, declared_permissions, is_dialog, view_option
from dlux.discovery.evidence import what_opens
from dlux.ribbon.catalog import ribbon_destination_catalog
from dlux.system.constants import DISCOVERY_PROFILES, NAVBAR_LEVELS
from dlux.views.sections import DynamicModalManagerView


class Page(View):
    def get(self, request):
        return HttpResponse('page')


class FormPage(Page):
    def post(self, request):
        return HttpResponse('saved')


class SubmitOnly(View):
    def post(self, request):
        return HttpResponse('done')


class SubmitByList(FormPage):
    http_method_names = ['post']


@method_decorator(require_POST, name='dispatch')
class SubmitByDecorator(FormPage):
    pass


@method_decorator([csrf_exempt, login_required], name='dispatch')
class SignedInPage(FormPage):
    pass


class OwnDispatch(View):
    def dispatch(self, request, *args, **kwargs):
        return render(request, WHOLE)


class OwnProtocol(View):
    def dispatch(self, request, *args, **kwargs):
        return HttpResponse(status=401)


# Two of DjangoLux's own templates: one extends the base page, one is a piece of one.
WHOLE, PIECE = 'dlux/users/profile.html', 'dlux/users/_connected_accounts.html'


def send_zip():
    return FileResponse(iter([b'']))


def whole_or_piece(request):
    if request.headers.get('X-Requested-With'):
        return JsonResponse({})
    return render(request, WHOLE)


class AnswersByHelper(View):
    def get(self, request):
        return self.show(request)

    def show(self, request):
        return render(request, PIECE)


class Export(View):
    def get(self, request):
        answer = HttpResponse('a,b', content_type='text/csv')
        answer['Content-Disposition'] = 'attachment'
        return answer


class Script(TemplateView):
    template_name = 'x/worker.js'
    content_type = 'text/javascript'


class Inherited(TemplateView):
    template_name = PIECE

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs)


def json_for(kind, request):
    return JsonResponse({'kind': kind})


def page_or_counts(request):
    from django.template.loader import render_to_string
    if request.GET.get('counts'):
        return JsonResponse({})
    return HttpResponse(render_to_string(WHOLE))


def piece_or_counts(request):
    from django.template.loader import render_to_string
    if request.GET.get('counts'):
        return JsonResponse({})
    return HttpResponse(render_to_string(PIECE))


def drawn_elsewhere(request):
    return SimpleNamespace(render_page=lambda: None).render_page()


OPENS = {
    'whole': (lambda request: render(request, WHOLE), ('page', True)),
    'either': (whole_or_piece, ('page', True)),
    'own_dispatch': (OwnDispatch.as_view(), ('page', True)),
    'sends_on': (lambda request: redirect('/'), ('page', True)),
    'redirect_view': (RedirectView.as_view(url='/'), ('page', True)),
    'json': (lambda request: JsonResponse({}), ('part', True)),
    'json_by_partial': (partial(json_for, 'letter'), ('part', True)),
    'json_signed_in': (login_required(lambda request: JsonResponse({})), ('part', True)),
    'piece': (AnswersByHelper.as_view(), ('part', True)),
    'piece_inherited': (Inherited.as_view(), ('part', True)),
    'protocol': (OwnProtocol.as_view(), ('part', True)),
    'zip': (lambda request: send_zip(), ('file', True)),
    'export': (Export.as_view(), ('file', True)),
    'script': (Script.as_view(), ('file', True)),
    'text': (lambda request: HttpResponse('who knows'), ('page', False)),
    'elsewhere': (drawn_elsewhere, ('page', False)),
    'filled_by_hand': (page_or_counts, ('page', False)),
    'piece_by_hand': (piece_or_counts, ('part', True)),
    'no_template': (TemplateView.as_view(template_name='not/there.html'), ('page', False)),
}


class OptedOut(Page):
    dlux_exclude = True


class OutOfSearch(Page):
    dlux_exclude = ('search',)


class LegacyOptOut(Page):
    sidebar_exclude = True


class Guarded(PermissionRequiredMixin, Page):
    permission_required = 'notes.read_note'


class GuardedTwice(PermissionRequiredMixin, Page):
    permission_required = ('notes.read_note', 'notes.change_note')


class AsksPerRequest(PermissionRequiredMixin, Page):
    @property
    def permission_required(self):
        raise AssertionError('discovery must not evaluate it')


class ProjectDialog(DynamicModalManagerView):
    pass


class KeptExport(Export):
    dlux_include = True


class KeptInSearch(Export):
    dlux_include = ('search',)


class Labelled(Page):
    sidebar_label = 'My own label'
    sidebar_icon = 'bi-star'


def page(request):
    return HttpResponse('page')


def dialog(request):
    return HttpResponse('{}')


dialog.dlux_modal = True


def project_decorator(view):
    from functools import wraps

    @wraps(view)
    def inner(request, *args, **kwargs):
        return view(request, *args, **kwargs)
    return inner


ROUTES = {
    # pages, whatever they are called
    'notes': Page.as_view(), 'move': FormPage.as_view(), 'signed_in': SignedInPage.as_view(),
    'own_dispatch': OwnDispatch.as_view(), 'read_only': require_GET(page), 'safe': require_safe(page),
    'both': require_http_methods(['GET', 'POST'])(page), 'plain': page,
    # submitted to, never opened
    'rename': SubmitOnly.as_view(), 'pin': SubmitByList.as_view(), 'merge': SubmitByDecorator.as_view(),
    'restore': require_POST(page), 'unpin': login_required(require_POST(page)),
    'send': project_decorator(require_POST(page)), 'sort': Page.as_view(http_method_names=['post']),
    # dialogs without "modal" in the name
    'note_manage': ProjectDialog.as_view(), 'tag_manage': login_required(DynamicModalManagerView.as_view()),
    'picker': dialog, 'not_a_dialog': ProjectDialog.as_view(),
    # they open, and are no place to go to
    'export': Export.as_view(), 'counts': login_required(lambda request: JsonResponse({})), 'piece': AnswersByHelper.as_view(),
    'kept_export': KeptExport.as_view(), 'kept_in_search': KeptInSearch.as_view(),
    # what the class says
    'opted_out': OptedOut.as_view(), 'out_of_search': OutOfSearch.as_view(), 'legacy': LegacyOptOut.as_view(),
    'guarded': Guarded.as_view(), 'guarded_twice': GuardedTwice.as_view(), 'per_request': AsksPerRequest.as_view(),
    'guarded_function': permission_required(('notes.read_note', 'notes.change_note'))(page), 'labelled': Labelled.as_view(),
}
# Their module is DjangoLux's, whose routes menus leave out.
for _view in ROUTES.values():
    _view.sidebar_group = 'notes'
PAGES = {'notes', 'move', 'signed_in', 'own_dispatch', 'read_only', 'safe', 'both', 'plain'}
SUBMITS = {'rename', 'pin', 'merge', 'restore', 'unpin', 'send', 'sort'}
DIALOGS = {'note_manage', 'tag_manage', 'picker'}
LEFTOVERS = {'export', 'counts', 'piece'}
urlpatterns = [path(f'app/{name}/', view, name=name) for name, view in ROUTES.items()]


class EvidenceTests(SimpleTestCase):
    def test_what_is_behind_an_address_that_opens(self):
        for name, (view, expected) in OPENS.items():
            with self.subTest(name=name):
                self.assertEqual(what_opens(view), expected)

    def test_no_view_is_called(self):
        def explodes(request):
            raise AssertionError('called')
        self.assertEqual(what_opens(explodes), ('page', False))


class ViewTests(SimpleTestCase):
    def test_the_answer_matches_what_the_view_does_with_a_visit(self):
        """Checked against the views themselves: 405 is exactly what is not offered."""
        for name in (PAGES | SUBMITS) - {'own_dispatch'}:
            with self.subTest(name=name):
                request = RequestFactory().get('/')
                request.user = SimpleNamespace(is_authenticated=True)
                opened = ROUTES[name](request).status_code != 405
                self.assertEqual((accepts_visit(ROUTES[name]), name in PAGES), (opened, opened))

    def test_dialogs_are_told_by_their_class_or_by_themselves(self):
        for name in DIALOGS:
            self.assertTrue(is_dialog(ROUTES[name]), name)
        for name in PAGES:
            self.assertFalse(is_dialog(ROUTES[name]), name)

        class Unlike(ProjectDialog):
            dlux_modal = False
        self.assertFalse(is_dialog(Unlike.as_view()))

    def test_an_option_is_read_from_the_callback_first_then_the_class(self):
        callback = OptedOut.as_view()
        self.assertIs(view_option(callback, 'dlux_exclude'), True)
        callback.dlux_exclude = ('search',)
        self.assertEqual(view_option(callback, 'dlux_exclude'), ('search',))
        self.assertEqual(view_option(login_required(OptedOut.as_view()), 'dlux_exclude'), True)
        self.assertIsNone(view_option(None, 'dlux_exclude'))

    def test_the_permission_is_the_one_the_view_enforces(self):
        self.assertEqual(declared_permissions(ROUTES['guarded']), (['notes.read_note'], True))
        for name in ('guarded_twice', 'guarded_function'):
            self.assertEqual(declared_permissions(ROUTES[name]), (['notes.read_note', 'notes.change_note'], True), name)
        self.assertEqual(declared_permissions(ROUTES['per_request']), ([], False))
        menu = Guarded.as_view()
        menu.sidebar_permissions = ['a.b', 'c.d']
        self.assertEqual(declared_permissions(menu), (['a.b', 'c.d'], False))


@override_settings(ROOT_URLCONF='dlux.tests.test_menu_entries')
class MenuTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def offered(self, profile):
        return {entry['id'] for entry in discover_routes_for(profile, lang_code='en')}

    def user(self, *permissions):
        return SimpleNamespace(
            pk=1, is_authenticated=True, is_staff=False, is_superuser=False, _permissions=set(permissions),
            has_perm=lambda permission: permission in permissions, get_all_permissions=lambda: set(permissions))

    def test_no_feature_offers_what_cannot_be_opened(self):
        for profile in DISCOVERY_PROFILES:
            with self.subTest(profile=profile):
                offered = self.offered(profile)
                self.assertFalse(offered & SUBMITS)
                self.assertTrue(PAGES <= offered)
                self.assertNotIn('opted_out', offered)
                self.assertNotIn('legacy', offered)
                self.assertEqual('out_of_search' in offered, profile != 'search')
                # A ribbon button opens a dialog; a menu entry would show its raw answer.
                self.assertEqual(offered & DIALOGS, DIALOGS if profile == 'ribbon_destination' else set())

    def test_an_include_does_not_make_a_submit_a_page(self):
        with patch.object(SubmitOnly, 'dlux_include', True, create=True):
            cache.clear()
            self.assertNotIn('rename', self.offered('sidebar'))

    def test_the_ribbon_opens_dialogs_as_dialogs(self):
        kinds = {item['id']: item['kind'] for item in ribbon_destination_catalog()}
        self.assertEqual({kinds.get(name) for name in DIALOGS}, {'modal'})
        self.assertFalse(set(kinds) & SUBMITS)

    def test_the_class_names_its_entry(self):
        entry = next(item for item in discover_routes(lang_code='en') if item['id'] == 'labelled')
        self.assertEqual((entry['label'], entry['icon']), ('My own label', 'bi-star'))

    def saved(self, *names, **extra):
        return {'enabled': True, 'entries': [{'kind': 'item', 'id': name, 'url_name': name, **extra} for name in names]}

    def shown(self, user, sidebar):
        with patch('dlux.utils.get_system_config', return_value={'sidebar': sidebar, 'default_language': 'en'}):
            return [entry['id'] for entry in build_sidebar_navigation(lang_code='en', user=user)['entries']]

    def test_a_saved_menu_drops_them_too(self):
        root = SimpleNamespace(pk=1, is_authenticated=True, is_staff=True, is_superuser=True)
        sidebar = self.saved('notes', 'rename', 'note_manage', 'opted_out', 'move')
        self.assertEqual(self.shown(root, sidebar), ['notes', 'move'])
        cleaned = sanitize_sidebar_config(sidebar, drop_unknown_routes=True)
        self.assertEqual([entry['id'] for entry in cleaned['entries']], ['notes', 'move'])

    def test_a_menu_saved_by_1_18_keeps_only_its_pages(self):
        """1.18 judged by the name alone and saved every entry as a sure page."""
        def entry(name):
            return {
                'kind': 'item', 'id': name, 'url_name': name, 'url': f'/app/{name}/', 'label': name.title(),
                'icon': 'bi-link-45deg', 'permissions': [], 'permissions_explicit': False, 'group_key': 'notes',
                'group_label': 'Notes', 'group_icon': 'bi-folder2-open', 'is_system': False, 'action': 'page',
                'is_form_page': False, 'requires_args': False, 'path_template': f'/app/{name}/',
                'excluded_from': [], 'included_in': [],
            }

        def folder(name, *items):
            return {'kind': 'group', 'id': name, 'label': name, 'icon': '', 'items': [entry(item) for item in items]}

        sidebar = {'enabled': True, 'home_url_name': None, 'entries': [
            entry('own_dispatch'), entry('counts'),
            folder('notes-group', 'notes', 'export', 'rename', 'plain', 'kept_export', 'kept_in_search'),
            folder('tools-group', 'piece', 'picker'),
        ]}
        root = SimpleNamespace(pk=1, is_authenticated=True, is_staff=True, is_superuser=True)
        with patch('dlux.utils.get_system_config', return_value={'sidebar': sidebar, 'default_language': 'en'}):
            drawn = build_sidebar_navigation(lang_code='en', user=root)['entries']
        kept = [('own_dispatch', []), ('notes-group', ['notes', 'plain', 'kept_export'])]
        self.assertEqual([(item['id'], [child['id'] for child in item.get('items', [])]) for item in drawn], kept)
        cleaned = sanitize_sidebar_config(sidebar, drop_unknown_routes=True)['entries']
        self.assertEqual([(item['id'], [child['id'] for child in item.get('items', [])]) for item in cleaned], kept)
        sidebar['entries'] += [entry('gone'), {'kind': 'item', 'id': 'link', 'url': 'https://example.com/'}]
        self.assertEqual(
            undrawn_route_names(sidebar), {'counts', 'export', 'rename', 'kept_in_search', 'piece', 'picker', 'gone'})

    def test_no_menu_offers_a_download_or_data(self):
        for profile in set(DISCOVERY_PROFILES) - {'ribbon_destination'}:
            self.assertFalse(self.offered(profile) & LEFTOVERS, profile)

    def test_the_author_settles_a_doubt(self):
        view = ROUTES['plain']
        view.dlux_include = True
        self.addCleanup(delattr, view, 'dlux_include')
        entry = next(item for item in discover_routes(lang_code='en') if item['id'] == 'plain')
        self.assertFalse(entry['is_unsure'])

    def test_an_unsure_entry_is_flagged_and_never_added_by_itself(self):
        entries = {entry['id']: entry for entry in discover_routes(lang_code='en')}
        self.assertFalse(entries['own_dispatch']['is_unsure'])
        self.assertTrue(entries['plain']['is_unsure'])
        self.assertFalse(entries['rename']['is_unsure'], 'it is sure not to be a page')
        added = [item['id'] for group in build_default_sidebar_config('en')['entries'] for item in group.get('items', [group])]
        self.assertIn('own_dispatch', added)
        self.assertNotIn('plain', added)
        # Somebody chose it: it stays.
        root = SimpleNamespace(pk=1, is_authenticated=True, is_staff=True, is_superuser=True)
        self.assertEqual(self.shown(root, self.saved('plain')), ['plain'])

    def test_a_saved_guess_gives_way_to_the_views_own_permission(self):
        sidebar = self.saved('guarded', permissions=['app.view_guarded'])
        self.assertEqual(self.shown(self.user('app.view_guarded'), sidebar), [])
        self.assertEqual(self.shown(self.user('notes.read_note'), sidebar), ['guarded'])

    def test_every_permission_a_view_needs_is_needed(self):
        sidebar = self.saved('guarded_twice')
        self.assertEqual(self.shown(self.user('notes.read_note'), sidebar), [])
        self.assertEqual(self.shown(self.user('notes.read_note', 'notes.change_note'), sidebar), ['guarded_twice'])

    def test_an_imported_hierarchy_keeps_the_children_of_a_dropped_entry(self):
        nodes = [{'kind': 'route', 'id': 'rename', 'url_name': 'rename', 'children': [
            {'kind': 'route', 'id': 'notes', 'url_name': 'notes', 'children': []}]}]
        cleaned = sanitize_navbar_config({'enabled': True, 'hierarchy': {'nodes': nodes}}, drop_unknown_routes=True)
        self.assertEqual([node['url_name'] for node in cleaned['hierarchy']['nodes']], ['notes'])


class CleanedEntriesTests(SimpleTestCase):
    def test_the_sidebar_keeps_order_unknown_keys_and_the_place_of_each_key(self):
        entries = [
            {'kind': 'group', 'labels': {'EN ': ' Tools ', 'ar': ''}, 'id': 'tools', 'mine': [1], 'items': [
                {'url': '/b/', 'labels': {}, 'id': 'b', 'mine': 2}, 'no entry', {'url': '/a/', 'id': 'a', 'label': None}]},
            {'kind': 'group', 'id': 'empty', 'items': []},
            {'id': 'c', 'url': '/c/'},
        ]
        cleaned = sanitize_sidebar_config({'entries': entries})['entries']
        self.assertEqual(json.dumps(cleaned), json.dumps([
            {'kind': 'group', 'labels': {'en': 'Tools'}, 'id': 'tools', 'mine': [1], 'items': [
                {'url': '/b/', 'id': 'b', 'mine': 2}, {'url': '/a/', 'id': 'a', 'label': ''}], 'label': 'Group', 'icon': ''},
            {'id': 'c', 'url': '/c/'},
        ]))

    def test_the_sidebar_drops_an_entry_that_says_nothing(self):
        for nothing in ({}, {'labels': {}}, {'labels': {'en': ' '}}):
            folder = {'kind': 'group', 'id': 'g', 'label': 'Tools', 'items': [nothing]}
            with self.subTest(nothing=nothing):
                self.assertEqual(sanitize_sidebar_config({'entries': [nothing]})['entries'], [])
                self.assertEqual(sanitize_sidebar_config({'entries': [folder]})['entries'], [])

    def test_the_navbar_keeps_seven_levels_and_only_its_own_keys(self):
        node = None
        for level in range(10, 0, -1):
            node = {'kind': 'manual', 'id': f'l{level}', 'url': f'/{level}/', 'mine': 1, 'labels': {'en_GB': 'Name', '?': 'x'},
                    'children': [node] if node else []}
        [at] = sanitize_navbar_config({'hierarchy': {'nodes': [node]}})['hierarchy']['nodes']
        self.assertEqual(at, {**at, 'kind': 'manual', 'id': 'l1', 'url': '/1/', 'labels': {'en-gb': 'Name'}})
        self.assertNotIn('mine', at)
        levels = 1
        while at['children']:
            [at] = at['children']
            levels += 1
        self.assertEqual((levels, at['id']), (NAVBAR_LEVELS, 'l7'))


class OwnRoutesTests(SimpleTestCase):
    def test_djangoluxs_own_pages_stay_and_open(self):
        from dlux.discovery import CONFIGURABLE_SYSTEM_ROUTE_NAMES

        cache.clear()
        entries = {entry['id']: entry for entry in discover_routes(lang_code='en')}
        offered = {entry['id'] for entry in discover_routes_for('sidebar', lang_code='en', include_system_items=True)}
        self.assertEqual(CONFIGURABLE_SYSTEM_ROUTE_NAMES - offered, set())
        for name in offered:
            self.assertNotIn(entries[name]['action'], ('submit', 'dialog'), name)
