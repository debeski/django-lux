"""The bar at the bottom of a phone's screen: what is stored, and what it holds for one person."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import json
from copy import deepcopy
from html import unescape
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.decorators import permission_required
from django.contrib.auth.models import AnonymousUser, Permission, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.operations import AddField
from django.http import HttpResponse
from django.template import RequestContext, engines
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import include, path, resolve, reverse

from dlux.bottom_bar import bottom_bar_for, pages_in_menu
from dlux.context_processors import dlux_context
from dlux.discovery import build_sidebar_navigation, sanitize_bottom_bar_config
from dlux.models import SystemSettings, UserActivityLog
from dlux.system.normalizers import normalize_bottom_bar_config
from dlux.utils.config import get_system_config
from dlux.utils.import_export import (
    apply_system_settings_import, export_system_settings_payload, normalize_system_settings_import_payload,
)

AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


def page(**options):
    def view(request):
        return HttpResponse('<html></html>')
    for name, value in {'sidebar_group': 'shop', **options}.items():
        setattr(view, name, value)
    return view


def open_page(**options):
    return page(sidebar_permissions=['__dlux_authenticated__'], **options)


mail_patterns = ([path('box/', open_page(sidebar_label='Box'), name='box')], 'mail')

urlpatterns = [
    path('', open_page(sidebar_label='Home'), name='start'),
    path('letters/', open_page(sidebar_label='Letters'), name='letters'),
    path('letters/old/', open_page(sidebar_label='Old letters'), name='letters_old'),
    path('letters/<int:number>/', open_page(), name='letter'),
    path('letters/old/<int:number>/', open_page(), name='letter_old'),
    path('books/', open_page(sidebar_label='Books'), name='books'),
    path('inbox/', open_page(sidebar_label='Inbox', menu_active_for='mail'), name='inbox'),
    path('mail/', include(mail_patterns)),
    path('pay/', permission_required('auth.view_group')(page(sidebar_label='Pay')), name='pay'),
    path('nobody/', page(sidebar_label='Nobody'), name='nobody'),
    path('code/', open_page(sidebar_label='Code', dlux_exclude=('bottom_bar',)), name='code'),
    path('gone/', open_page(sidebar_exclude=True), name='not_in_menus'),
    path('extra/', open_page(sidebar_label='Extra'), name='extra'),
    path('', include('dlux.urls')),
]

ALL_OPEN = ['start', 'letters', 'letters_old', 'books', 'inbox', 'extra']


def item(name, **more):
    return {'kind': 'item', 'id': name, 'url_name': name, **more}


def folder(name, *items, **more):
    return {'kind': 'group', 'id': f'folder-{name}', 'labels': {'en': name}, 'items': [item(each) for each in items], **more}


def names(links):
    return [link['url_name'] for link in links]


def every_name(bar):
    """Each page and address anywhere in what would be sent to the browser."""
    return json.dumps(bar)


class NormalizerTests(SimpleTestCase):
    def test_off_by_default_and_only_known_values(self):
        self.assertEqual(normalize_bottom_bar_config(None), {
            'enabled': False, 'mode': 'beside', 'source': 'sidebar', 'places': 5, 'entries': []})
        for wrong in ('x', ['replace'], {}, None, 7):
            read = normalize_bottom_bar_config({'mode': wrong, 'source': wrong, 'places': wrong, 'entries': wrong})
            self.assertEqual(read, normalize_bottom_bar_config({}))
        for places, kept in ((3, 5), (4, 4), (5, 5), ('6', 6), (7, 5), (True, 5)):
            self.assertEqual(normalize_bottom_bar_config({'places': places})['places'], kept)

    def test_entries_name_pages_once_and_store_no_permission(self):
        entries = normalize_bottom_bar_config({'entries': [
            {'id': 'letters', 'url_name': 'pay', 'permissions': ['__dlux_authenticated__'], 'url': 'javascript:x',
             'labels': {'EN': ' Pay ', 'ar': '', 'not a code': 'x'}, 'icon': 'bi-cash'},
            {'url_name': 'pay', 'icon': 'bi-other'},
            {'url_name': 'letters', 'icon': 'x" onclick="y'},
            {'kind': 'group', 'url_name': 'books', 'items': []},
            {'url': '/somewhere/'}, {'url_name': 7}, 'books', None,
        ]})['entries']
        self.assertEqual(entries, [
            {'id': 'pay', 'url_name': 'pay', 'labels': {'en': 'Pay'}, 'icon': 'bi-cash'},
            {'id': 'letters', 'url_name': 'letters'}])
        many = [{'url_name': f'page{number}'} for number in range(40)]
        self.assertEqual(len(normalize_bottom_bar_config({'entries': many})['entries']), 12)

    def test_normalizing_twice_changes_nothing(self):
        once = normalize_bottom_bar_config({'enabled': 'yes', 'places': 4, 'entries': [{'url_name': 'a', 'labels': {'en': 'A'}}]})
        self.assertEqual(normalize_bottom_bar_config(deepcopy(once)), once)


@override_settings(ROOT_URLCONF='dlux.tests.test_bottom_bar', DLUX_CONFIG={})
class BarBase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.member = User.objects.create_user('member', password='pw-for-tests-only')
        self.root = User.objects.create_superuser('root', password='pw-for-tests-only')

    def store(self, sidebar=None, **bar):
        row = SystemSettings.load()
        row.is_configured = True
        row.bottom_bar_config = {'enabled': True, **bar}
        if sidebar is not None:
            row.sidebar_config = {**(row.sidebar_config or {}), **sidebar}
        row.save()
        cache.clear()

    def context(self, user=None, address='/books/', **extra):
        request = RequestFactory().get(address)
        request.user = user or self.member
        request.session = {}
        request.resolver_match = resolve(address.partition('?')[0])
        return {**dlux_context(request), 'request': request, **extra}

    def bar(self, user=None, address='/books/', **extra):
        return bottom_bar_for(self.context(user, address, **extra))


class OwnListTests(BarBase):
    def own(self, *pages, **more):
        self.store(source='own', entries=[each if isinstance(each, dict) else {'url_name': each} for each in pages], **more)

    def test_nothing_without_the_switch_for_visitors_and_in_the_first_setup(self):
        self.assertIsNone(self.bar())
        self.own('books', enabled=False)
        self.assertIsNone(self.bar())
        self.own('books')
        self.assertEqual(names(self.bar()['entries']), ['books'])
        self.assertIsNone(self.bar(AnonymousUser()))
        self.assertIsNone(self.bar(self.root, reverse('system_setup')))
        SystemSettings.objects.update(is_configured=False)
        cache.clear()
        self.assertIsNone(self.bar(self.root))
        self.assertIsNone(bottom_bar_for({}))

    def test_order_name_and_icon_are_the_administrators(self):
        self.own({'url_name': 'letters', 'labels': {'en': 'Post'}, 'icon': 'bi-envelope'}, 'books')
        bar = self.bar()
        self.assertEqual([(link['label'], link['url']) for link in bar['entries']], [('Post', '/letters/'), ('Books', '/books/')])
        self.assertEqual(bar['entries'][0]['icon'], 'bi-envelope')
        self.assertTrue(bar['entries'][1]['icon'].startswith('bi-'))
        self.assertIsNone(bar['more'])

    def test_who_may_not_open_a_page_finds_it_nowhere(self):
        self.own('pay', 'nobody', 'system_backup_page', 'books', mode='replace', sidebar={'entries': [
            item('pay', permissions=['__dlux_authenticated__']), folder('Money', 'pay', 'nobody'), item('letters')]})
        bar = self.bar()
        self.assertEqual(names(bar['entries']), ['books'])
        self.assertEqual(names(bar['more']['sidebar']), ['letters'])
        for word in ('pay', 'Pay', 'nobody', 'Money', 'backup', 'permission'):
            self.assertNotIn(word, every_name(bar))
        self.member.user_permissions.add(Permission.objects.get(codename='view_group', content_type__app_label='auth'))
        member = User.objects.get(pk=self.member.pk)
        self.assertEqual(names(self.bar(member)['entries']), ['pay', 'books'])
        self.assertNotIn('nobody', every_name(self.bar(member)))
        self.assertEqual(names(self.bar(self.root)['entries']), ['pay', 'nobody', 'system_backup_page', 'books'])

    def test_the_page_itself_still_refuses(self):
        self.own('pay')
        self.assertIsNone(self.bar())
        self.client.force_login(self.member)
        self.assertEqual(self.client.get('/pay/').status_code, 302)

    def test_a_person_who_may_open_none_of_it_keeps_the_sidebar(self):
        self.own('pay', mode='replace', sidebar={'entries': [item('letters')]})
        self.assertIsNone(self.bar())
        self.assertTrue(self.bar(self.root)['replaces_sidebar'])

    def test_pages_that_are_gone_excluded_or_no_page_are_left_out(self):
        self.own('no_such_page', 'letter', 'not_in_menus', 'code', 'system_settings_import_apply', 'books')
        for person in (self.member, self.root):
            self.assertEqual(names(self.bar(person)['entries']), ['books'])

    def test_more_takes_the_last_place(self):
        self.own(*ALL_OPEN[:5])
        self.assertEqual(names(self.bar()['entries']), ALL_OPEN[:5])
        self.assertIsNone(self.bar()['more'])
        self.own(*ALL_OPEN)
        bar = self.bar()
        self.assertEqual(names(bar['entries']), ALL_OPEN[:4])
        self.assertEqual(names(bar['more']['entries']), ALL_OPEN[4:])
        self.assertEqual(bar['more']['sidebar'], [])
        self.own(*ALL_OPEN, places=6)
        self.assertEqual(names(self.bar()['entries']), ALL_OPEN)

    def test_more_counts_what_the_person_sees(self):
        self.own('pay', 'nobody', *ALL_OPEN[:5])
        self.assertIsNone(self.bar()['more'])
        self.assertIsNotNone(self.bar(self.root)['more'])

    def test_in_place_of_the_sidebar_every_page_of_it_stays_reachable(self):
        sidebar = {'entries': [
            item('start'), folder('Papers', 'letters', 'letters_old', url_name='books', icon='bi-folder'), item('extra'),
            folder('Only on the bar', 'start')]}
        self.own('start', 'letters', mode='replace', sidebar=sidebar)
        bar = self.bar()
        self.assertTrue(bar['replaces_sidebar'])
        self.assertEqual(names(bar['entries']), ['start', 'letters'])
        self.assertEqual(bar['more']['entries'], [])
        papers, extra = bar['more']['sidebar']
        self.assertEqual((papers['kind'], papers['label'], papers['icon']), ('group', 'Papers', 'bi-folder'))
        self.assertEqual([(link['url_name'], link['label']) for link in papers['items']],
                         [('books', 'Papers'), ('letters_old', 'Old letters')])
        self.assertEqual(extra['url_name'], 'extra')
        self.own('start', 'letters', mode='beside')
        self.assertIsNone(self.bar()['more'])
        self.assertFalse(self.bar()['replaces_sidebar'])

    def test_a_folders_own_page_asks_for_its_permission(self):
        """With the sidebar gone, More links what the sidebar links, less the pages known to be closed."""
        sidebar = {'entries': [
            folder('Papers', 'letters', url_name='pay'), folder('Money', 'letters_old', url='/pay/'),
            folder('Links', 'books', url='https://example.com/'), folder('Open', 'inbox', url_name='nobody'),
            folder('Off', 'extra', url_name='not_in_menus')]}
        self.own('start', mode='replace', sidebar=sidebar)
        bar = self.bar()
        self.assertEqual([names(entry['items']) for entry in bar['more']['sidebar']], [
            ['letters'], ['letters_old'], ['https://example.com/', 'books'], ['nobody', 'inbox'], ['not_in_menus', 'extra']])
        self.assertNotIn('pay', every_name(bar))
        self.assertEqual(names(self.bar(self.root)['more']['sidebar'][0]['items']), ['pay', 'letters'])
        self.assertEqual(self.bar(self.root)['more']['sidebar'][0]['items'][0]['url'], '/pay/')

    def test_beside_the_sidebar_a_folders_page_shows_only_when_known_to_be_open(self):
        self.store(places=4, sidebar={'entries': [
            folder('Papers', 'letters', url_name='books'), folder('Links', 'inbox', url='https://example.com/'),
            folder('Open', 'extra', url_name='nobody')]})
        self.assertEqual(names(self.bar()['entries']), ['books', 'letters', 'inbox', 'extra'])
        self.assertIn('nobody', every_name(self.bar(self.root)))

    def test_folders_of_a_project_keep_their_address(self):
        self.own('start', mode='replace', sidebar={'entries': [item('books')]})
        context = self.context()
        inside = [{'url_name': 'inbox', 'url': '/inbox/', 'label': 'Inbox'}]
        context['sidebar_entries'] += [
            {'kind': 'group', 'label': 'Shop', 'url': '/extra/?kind=shop', 'items': inside},
            {'kind': 'group', 'label': 'Script', 'url': 'javascript:alert(1)', 'items': [{'url': '/a/', 'label': 'A'}]}]
        shop, script = bottom_bar_for(context)['more']['sidebar'][1:]
        self.assertEqual([(link['label'], link['url']) for link in shop['items']], [('Shop', '/extra/?kind=shop'), ('Inbox', '/inbox/')])
        self.assertEqual([link['url'] for link in script['items']], ['/a/'])

    def test_a_person_without_the_sidebar_is_offered_none_of_it(self):
        self.own('start', mode='replace', sidebar={'audience': 'staff', 'entries': [item('letters')]})
        bar = self.bar()
        self.assertFalse(bar['replaces_sidebar'])
        self.assertIsNone(bar['more'])
        self.assertIsNotNone(self.bar(self.root)['more'])

    def test_the_sections_button_is_in_the_user_menu_and_not_in_more(self):
        self.own('start', mode='replace', sidebar={'entries': []})
        self.assertIs(self.context(self.root)['user_menu_has_sections'], True)
        self.assertIsNone(self.bar(self.root)['more'])

    def test_pages_the_project_takes_out_of_the_sidebar_leave_the_bar_too(self):
        """A project's context processor replaces the sidebar's entries with plain dicts of its own."""
        self.own('letters', 'inbox', 'mail:box', 'extra', mode='replace', sidebar={'entries': [
            item('letters'), item('books'), folder('Post', 'inbox', 'mail:box')]})
        context = self.context()
        self.assertEqual(set(context['dlux_sidebar_pages']), {'letters', 'books', 'inbox', 'mail:box'})
        context['sidebar_entries'] = [{'label': 'Books', 'url': '/books/'}, {
            'kind': 'group', 'label': 'Post', 'items': [{'url_name': 'inbox', 'url': '/inbox/', 'label': 'Inbox'}]}]
        bar = bottom_bar_for(context)
        self.assertEqual(names(bar['entries']), ['inbox', 'extra'])
        self.assertEqual([link['url'] for link in bar['more']['sidebar']], ['/books/'])
        self.assertNotIn('letters', every_name(bar))

    def test_pages_the_project_names_as_hidden(self):
        self.own('letters', 'mail:box', 'extra', mode='replace', sidebar={'entries': [item('books'), item('mail:box')]})
        bar = self.bar(dlux_hidden_routes={'mail', 'extra', 'books'})
        self.assertEqual(names(bar['entries']), ['letters'])
        self.assertIsNone(bar['more'])
        self.assertEqual(names(self.bar(dlux_hidden_routes='letters')['entries']), ['mail:box', 'extra'])


class FromTheSidebarTests(BarBase):
    def test_folders_are_opened_and_more_keeps_them(self):
        self.store(places=4, sidebar={'entries': [
            item('start'), folder('Papers', 'letters', 'letters_old', 'books'), item('inbox'), item('letters')]})
        bar = self.bar()
        self.assertEqual(names(bar['entries']), ['start', 'letters', 'letters_old'])
        self.assertEqual(bar['more']['entries'], [])
        papers, inbox = bar['more']['sidebar']
        self.assertEqual((papers['label'], names(papers['items']), inbox['url_name']), ('Papers', ['books'], 'inbox'))
        self.assertFalse(bar['replaces_sidebar'])

    def test_it_reads_the_filtered_entries_and_the_persons_own_order(self):
        self.store(sidebar={'entries': [item('start'), item('letters'), item('books')]})
        self.member.profile.preferences = {'sidebar_tree': {'entries': [
            {'kind': 'item', 'id': 'books'}, {'kind': 'item', 'id': 'letters'}, {'kind': 'item', 'id': 'start'}]}}
        self.member.profile.save()
        self.assertEqual(names(self.bar()['entries']), ['books', 'letters', 'start'])
        context = self.context()
        context['sidebar_entries'] = [entry for entry in context['sidebar_entries'] if entry['url_name'] != 'letters']
        self.assertEqual(names(bottom_bar_for(context)['entries']), ['books', 'start'])

    def test_a_sidebar_that_is_off_or_for_staff_still_feeds_the_bar(self):
        entries = [item('start'), item('pay'), folder('Papers', 'letters', 'nobody')]
        for sidebar in ({'enabled': False}, {'enabled': True, 'audience': 'staff'}):
            with self.subTest(sidebar):
                self.store(mode='replace', sidebar={**sidebar, 'entries': entries})
                bar = self.bar()
                self.assertEqual(names(bar['entries']), ['start', 'letters'])
                self.assertFalse(bar['replaces_sidebar'])
                self.assertNotIn('pay', every_name(bar))
                self.assertNotIn('nobody', every_name(bar))

    def test_a_page_kept_off_the_bar_by_its_view(self):
        self.store(sidebar={'entries': [item('code'), item('start')]})
        self.assertEqual(names(self.bar()['entries']), ['start'])
        self.assertIsNone(self.bar()['more'])
        self.store(mode='replace')
        self.assertEqual(names(self.bar()['more']['sidebar']), ['code'])

    def test_unread_counts_come_along(self):
        self.store(sidebar={'entries': [item('start')]})
        context = self.context()
        context['sidebar_entries'][0].update(notification_count=3, notification_display_count='3', notification_model_keys=['a.b'])
        self.assertEqual(bottom_bar_for(context)['entries'][0]['notification_count'], 3)

    def test_plain_dicts_of_a_project(self):
        self.store(mode='replace', sidebar={'entries': [item('start')]})
        context = self.context()
        for entries in (None, [], ['x', None, {}], [{'kind': 'group'}], [{'label': 'No address'}]):
            context['sidebar_entries'] = entries
            self.assertIsNone(bottom_bar_for(context))
        context['sidebar_entries'] = [{'label': 'Shop', 'url': '/shop/'}]
        self.assertEqual(bottom_bar_for(context)['entries'][0]['url_name'], '/shop/')

    def test_links_through_one_page_to_different_addresses_all_stay(self):
        """A project adds one link for each record, or for each kind, through the same page."""
        ways = [{'url_name': 'letter', 'url': f'/letters/{number}/', 'label': f'Letter {number}'} for number in (1, 2)]
        kinds = [{'url_name': 'books', 'url': '/books/', 'label': 'Books'}, {'url_name': 'books', 'url': '/books/?kind=old', 'label': 'Old'}]
        added = [*ways, *kinds, {'label': 'Books again', 'url': '/books/'}]
        for source in ({'source': 'sidebar', 'places': 4}, {'source': 'own', 'entries': [{'url_name': 'books'}]}):
            with self.subTest(source):
                self.store(mode='replace', sidebar={'entries': [item('start')]}, **source)
                context = self.context(address='/letters/2/')
                context['sidebar_entries'] += added
                bar = bottom_bar_for(context)
                links = [*bar['entries'], *bar['more']['sidebar']]
                self.assertEqual(sorted(link['url'] for link in links), ['/', '/books/', '/books/?kind=old', '/letters/1/', '/letters/2/'])
                self.assertEqual([link['label'] for link in links if link['active']], ['Letter 2'])

    def test_a_page_leaves_only_with_its_last_link(self):
        self.store(mode='replace', source='own', entries=[{'url_name': 'letters'}], sidebar={'entries': [item('letters')]})
        context = self.context()
        context['sidebar_entries'] = [{'url_name': 'x', 'url': '/letters/', 'label': 'A'}, {'url_name': 'x', 'url': '/x/', 'label': 'B'}]
        self.assertEqual(names(bottom_bar_for(context)['entries']), ['letters'])


class ActiveEntryTests(BarBase):
    def active(self, address, *pages, **more):
        self.store(source='own', entries=[{'url_name': each} for each in pages], **more)
        bar = self.bar(address=address)
        links = [*bar['entries'], *(bar['more']['entries'] if bar['more'] else [])]
        self.assertNotIn('active_for', links[0])
        return names(link for link in links if link['active'])

    def test_one_entry_stands_for_the_page(self):
        pages = ('start', 'letters', 'letters_old', 'inbox')
        self.assertEqual(self.active('/', *pages), ['start'])
        self.assertEqual(self.active('/letters/?page=2', *pages), ['letters'])
        self.assertEqual(self.active('/letters/old/', *pages), ['letters_old'])
        self.assertEqual(self.active('/letters/7/', *pages), ['letters'])
        self.assertEqual(self.active('/letters/old/7/', *pages), ['letters_old'])
        self.assertEqual(self.active('/books/', *pages), [])

    def test_a_view_may_stand_for_the_pages_of_another_app(self):
        self.assertEqual(self.active('/mail/box/', 'start', 'inbox'), ['inbox'])
        self.assertEqual(self.active('/mail/box/', 'inbox', 'mail:box'), ['mail:box'])

    def test_more_is_active_for_what_it_holds_and_the_places_do_not_move(self):
        self.store(source='own', places=4, entries=[{'url_name': each} for each in ALL_OPEN])
        here, there = self.bar(address='/books/'), self.bar(address='/')
        self.assertTrue(here['more']['active'])
        self.assertFalse(there['more']['active'])
        self.assertEqual(names(here['entries']), names(there['entries']))
        self.assertEqual(names(here['more']['entries']), names(there['more']['entries']))


class SharedResolverTests(BarBase):
    def test_the_sidebar_and_the_bar_do_not_share_what_they_change(self):
        self.store(sidebar={'entries': [item('books')]})
        first = build_sidebar_navigation('en', user=self.member, request_path='/books/')
        first['entries'][0]['label'] = 'changed'
        again = build_sidebar_navigation('en', user=self.member, request_path='/')
        self.assertEqual((again['entries'][0]['label'], again['entries'][0]['active']), ('Books', False))

    def test_the_bar_costs_no_query_and_reads_the_stored_list_once(self):
        self.store(source='own', entries=[{'url_name': 'books'}])
        self.bar()
        context = self.context()
        with self.assertNumQueries(0), patch('dlux.discovery.render._visible_entries') as resolve_again:
            self.assertIsNotNone(bottom_bar_for(context))
        resolve_again.assert_not_called()

    def test_pages_in_menu_of_odd_values(self):
        self.assertEqual(pages_in_menu(None), {})
        self.assertEqual(pages_in_menu([{'url': '/a/'}, 'x']), {'/a/': '/a/'})


class TagTests(BarBase):
    def test_the_tag_answers_before_the_titlebar(self):
        self.store(source='own', entries=[{'url_name': 'books'}])
        template = engines['django'].engine.from_string(
            '{% load dlux_tags %}{% dlux_bottom_bar as bar %}{% for link in bar.entries %}{{ link.url }} {{ link.active }}{% endfor %}')
        context = self.context()
        request = context['request']
        self.assertEqual(template.render(RequestContext(request, context)), '/books/ True')
        request.user = AnonymousUser()
        self.assertEqual(template.render(RequestContext(request, context)), '')


BAR = {'enabled': True, 'mode': 'replace', 'source': 'own', 'places': 6, 'entries': [
    {'id': 'books', 'url_name': 'books', 'labels': {'en': 'Read', 'ar': 'اقرأ'}, 'icon': 'bi-book'}]}


class StorageTests(BarBase):
    def test_the_site_reads_it_and_the_projects_own_until_somebody_saves_one(self):
        self.assertFalse(get_system_config()['bottom_bar_config']['enabled'])
        with override_settings(DLUX_CONFIG={'bottom_bar': {'enabled': True, 'places': 4}}):
            SystemSettings.objects.update(is_configured=True)
            cache.clear()
            self.assertEqual(get_system_config()['bottom_bar_config'], normalize_bottom_bar_config({'enabled': True, 'places': 4}))
            self.store(**BAR)
            self.assertEqual(get_system_config()['bottom_bar_config'], BAR)

    def test_export_and_import(self):
        self.store(**BAR)
        payload = export_system_settings_payload(SystemSettings.load())
        self.assertEqual(payload['settings']['bottom_bar_config'], BAR)
        row = SystemSettings(pk=1)
        apply_system_settings_import(row, json.loads(json.dumps(payload)), commit=False)
        self.assertEqual(row.bottom_bar_config, BAR)
        apply_system_settings_import(row, {'bottom_bar': {'places': 4}}, commit=False)
        self.assertEqual(row.bottom_bar_config, {**BAR, 'places': 4})

    def test_an_import_drops_pages_this_project_does_not_have(self):
        given = {**BAR, 'entries': [{'url_name': name} for name in ('no_such_page', 'books', 'not_in_menus', 'code')]}
        read = normalize_system_settings_import_payload({'bottom_bar_config': given})
        self.assertEqual(names(read['bottom_bar_config']['entries']), ['books'])
        kept = normalize_system_settings_import_payload({'bottom_bar_config': given}, drop_unknown_routes=False)
        self.assertEqual(names(kept['bottom_bar_config']['entries']), ['no_such_page', 'books', 'not_in_menus', 'code'])
        self.assertEqual(sanitize_bottom_bar_config('x'), normalize_bottom_bar_config({}))

    def test_a_key_of_another_version_stays(self):
        self.store(**BAR, later={'kept': 1})
        row = SystemSettings.objects.get()
        apply_system_settings_import(row, {'bottom_bar_config': {'places': 4}})
        self.assertEqual(SystemSettings.objects.get().bottom_bar_config, {**BAR, 'places': 4, 'later': {'kept': 1}})

    def _review(self, settings):
        upload = SimpleUploadedFile('settings.json', json.dumps(settings).encode(), content_type='application/json')
        answer = self.client.post(reverse('system_settings_import_preview'), {'config_file': upload}, **AJAX).json()
        self.assertTrue(answer['ok'], answer)
        return self.client.get(answer['review_url'], **AJAX).json()['html']

    def test_review_apply_log_and_undo(self):
        self.store()
        for before in ({}, {**BAR, 'entries': [{'id': 'gone', 'url_name': 'gone'}]}):
            with self.subTest(before):
                SystemSettings.objects.update(bottom_bar_config=before)
                cache.clear()
                self.client.force_login(self.root)
                html = self._review({'bottom_bar_config': {**BAR, 'places': 4}})
                self.assertIn('Bottom Bar On Phones', html)
                UserActivityLog.objects.all().delete()
                answer = self.client.post(reverse('system_settings_import_apply'), {'apply': 'bottom_bar_config'}, **AJAX)
                self.assertEqual(answer.json().get('applied'), ['bottom_bar_config'], answer.content)
                self.assertEqual(SystemSettings.objects.get().bottom_bar_config, {**BAR, 'places': 4})
                logged = [entry.details for entry in UserActivityLog.objects.all() if 'bottom_bar_config' in (entry.details or {})]
                self.assertEqual(len(logged), 1)
                answer = self.client.post(reverse('system_settings_import_revert'), **AJAX)
                self.assertTrue(answer.json().get('ok'), answer.content)
                self.assertEqual(SystemSettings.objects.get().bottom_bar_config, before)


class StepTests(BarBase):
    """The Bottom Bar step of System Settings: the test project's own pages are on offer."""

    address = '/sys/settings/step/bottom_bar/'

    def save(self, entries=(), locked='', **choices):
        self.client.force_login(self.root)
        answer = self.client.post(self.address, {
            'bottom_bar_config': json.dumps({'entries': list(entries), **choices.pop('kept', {})}) if not isinstance(entries, str) else entries,
            'dlux_locked_fields': locked, **choices}, **AJAX)
        return answer, SystemSettings.objects.get().bottom_bar_config

    def test_a_save_stores_the_choices_and_the_list(self):
        self.store()
        answer, stored = self.save(
            [{'url_name': 'books', 'labels': {'en': 'Read'}, 'icon': 'bi-book', 'permissions': ['is_superuser']}, {'url_name': 'books'}],
            bottom_bar_enabled='on', bottom_bar_mode='replace', bottom_bar_source='own', bottom_bar_places='6')
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(stored, {'enabled': True, 'mode': 'replace', 'source': 'own', 'places': 6, 'entries': [
            {'id': 'books', 'url_name': 'books', 'labels': {'en': 'Read'}, 'icon': 'bi-book'}]})

    def test_switched_off_it_keeps_what_is_greyed_out(self):
        self.store(**BAR)
        _answer, stored = self.save(kept={**BAR}, entries=BAR['entries'], locked='bottom_bar_mode,bottom_bar_places,bottom_bar_source')
        self.assertEqual(stored, {**BAR, 'enabled': False})

    def test_what_cannot_be_read_is_refused(self):
        self.store(**BAR)
        for wrong, choice in (('{', '6'), ('[]', '6'), ('{}', '9')):
            _answer, stored = self.save(wrong, bottom_bar_enabled='on', bottom_bar_mode='beside', bottom_bar_source='own', bottom_bar_places=choice)
            self.assertEqual(stored, BAR)

    def test_the_window_offers_pages_that_menus_may_show(self):
        self.store(**{**BAR, 'entries': [{'url_name': 'gone_page'}, {'url_name': 'books'}]})
        self.client.force_login(self.root)
        html = self.client.get(self.address, **AJAX).json()['html']
        catalog = json.loads(unescape(html.partition('data-bottom-bar-catalog>')[2].partition('</textarea>')[0]))
        offered = {page['url_name'] for page in catalog}
        self.assertLessEqual({'books', 'letters', 'user_profile'}, offered)
        self.assertFalse({'code', 'not_in_menus', 'letter'} & offered)
        undrawn = json.loads(unescape(html.partition('data-bottom-bar-undrawn>')[2].partition('</textarea>')[0]))
        self.assertEqual(undrawn, ['gone_page'])
        self.client.force_login(self.member)
        self.assertNotIn('data-bottom-bar-builder', self.client.get(self.address, **AJAX).content.decode())


class MigrationTests(TestCase):
    def test_the_release_before_goes_on_writing_rows(self):
        row = SystemSettings.load()
        fields = [field for field in row._meta.concrete_fields if field.name != 'bottom_bar_config']
        values = [field.get_db_prep_save(getattr(row, field.attname), connection) for field in fields]
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM dlux_systemsettings')
            cursor.execute(
                f"INSERT INTO dlux_systemsettings ({', '.join(connection.ops.quote_name(field.column) for field in fields)}) "
                f"VALUES ({', '.join(['%s'] * len(fields))})", values)
        self.assertEqual(SystemSettings.objects.get().bottom_bar_config, {})

    def test_the_migration_only_adds_the_column(self):
        operation, = MigrationLoader(None).get_migration('dlux', '0040_bottom_bar_config').operations
        self.assertIsInstance(operation, AddField)
        self.assertEqual(operation.name, 'bottom_bar_config')
        self.assertTrue(operation.field.has_db_default())
