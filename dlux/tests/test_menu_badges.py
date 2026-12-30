"""Numbers and dots of a project's own on menu entries (dlux/menu_badges.py), and the bar as it is drawn."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import re
from unittest.mock import patch

from django.core.cache import cache
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from dlux import menu_badges
from dlux.discovery import annotate_sidebar_notification_counts
from dlux.menu_badges import DOT, menu_badge_for, register_menu_badge, spoken_text
from dlux.models import SystemSettings
from dlux.tests.test_bottom_bar import BarBase, folder, item
from dlux.translations import get_strings
from dlux.utils.config import theme_picker_places

def page(name, **more):
    return {'kind': 'item', 'id': name, 'url_name': name, 'url': f'/{name}/', 'label': name.title(), 'icon': 'bi-dot', **more}


class Request:
    """Something that attributes can be set on."""


class OwnBadges:
    def setUp(self):
        super().setUp()
        registry = patch.dict(menu_badges._BADGES, clear=True)
        registry.start()
        self.addCleanup(registry.stop)


class MenuBadgeTests(OwnBadges, SimpleTestCase):
    strings = get_strings('en')

    def badge(self, entry, request=None):
        return menu_badge_for(entry, request or Request(), self.strings, 'sidebar')

    def test_a_number_and_a_dot_are_spoken(self):
        for value, shown, spoken in ((3, '3', '3 new'), (120, '99+', '120 new'), (True, '', 'New'), ('4', '4', '4 new')):
            register_menu_badge('inbox', lambda request, value=value: value)
            html = self.badge(page('inbox'))
            self.assertIn(f'aria-hidden="true">{shown}</span>', html)
            self.assertIn(f'<span class="visually-hidden">{spoken}</span>', html)
        for value in (0, None, False, '', -2):
            register_menu_badge('inbox', lambda request, value=value: value)
            self.assertRegex(self.badge(page('inbox')), r'^<span class="dlux-menu-badge"[^>]*></span>$')
        self.assertEqual(self.badge(page('other')), '')

    def test_texts_of_a_project(self):
        self.assertEqual(spoken_text(2, {'waiting': '{count} wait'}, 'waiting'), '2 wait')
        self.assertEqual(spoken_text(2, {}, 'Orders: {count}'), 'Orders: 2')
        self.assertEqual(spoken_text(DOT, {}, 'Orders wait'), 'Orders wait')
        self.assertEqual(spoken_text(5, get_strings('ar')), '5 جديد')
        register_menu_badge('inbox', lambda request: 1, text='<b>{count}</b>')
        self.assertNotIn('<b>', self.badge(page('inbox')))

    def test_it_is_asked_once_a_request_and_only_for_what_is_drawn(self):
        asked = []
        register_menu_badge('inbox', lambda request: asked.append('inbox') or 1)
        register_menu_badge('hidden', lambda request: asked.append('hidden') or 1)
        request = Request()
        self.badge(page('inbox'), request)
        self.badge(page('inbox'), request)
        self.assertEqual(asked, ['inbox'])

    def test_a_badge_that_fails_shows_nothing(self):
        for fails in (lambda request: 1 / 0, lambda request: 'many', lambda request: object()):
            register_menu_badge('inbox', fails)
            with self.assertLogs('dlux', 'ERROR'):
                self.assertNotIn('visually-hidden', self.badge(page('inbox')))
        self.assertNotIn('visually-hidden', menu_badge_for(page('inbox'), None, {}, 'sidebar'))
        for wrong in ((None, len), ('', len), ('inbox', 3)):
            with self.assertRaises(ValueError):
                register_menu_badge(*wrong)

    def test_a_folder_shows_the_sum(self):
        register_menu_badge('one', lambda request: 2)
        register_menu_badge('two', lambda request: True)
        register_menu_badge('three', lambda request: 5)
        group = {'kind': 'group', 'id': 'g', 'items': [page('one'), page('two'), page('three'), page('plain')]}
        self.assertIn('7 new', self.badge(group))
        self.assertIn('>New<', self.badge({**group, 'items': [page('two')]}))
        self.assertEqual(self.badge({**group, 'items': [page('plain'), None]}), '')

    def test_it_takes_the_place_of_the_unread_count_of_its_entry(self):
        entries = [page('inbox', notification_model_key='mail.letter'),
                   {'kind': 'group', 'id': 'g', 'items': [page('inbox', notification_model_key='mail.letter'), page('list', notification_model_key='shop.order')]}]
        register_menu_badge('inbox', lambda request: 2)
        annotate_sidebar_notification_counts(entries, {'mail.letter': 4, 'shop.order': 1})
        self.assertEqual((entries[0]['notification_count'], entries[1]['notification_count']), (0, 1))
        html = render_to_string('dlux/sidebar/tree.html', {
            'entries': entries, 'DLUX_STRINGS': self.strings, 'sidebar_notification_badges_enabled': True, 'request': Request()})
        self.assertEqual((html.count('2 new'), html.count('3 new')), (2, 1))
        self.assertEqual(len(re.findall(r'data-dlux-sidebar-notification-badge\b(?!s)', html)), 2)

    def folder_button(self, entries, counts, enabled=True):
        annotate_sidebar_notification_counts(entries, counts)
        html = render_to_string('dlux/sidebar/tree.html', {
            'entries': entries, 'DLUX_STRINGS': self.strings, 'sidebar_notification_badges_enabled': enabled, 'request': Request()})
        return html, html.partition('sidebar-folder-button')[2].partition('</button>')[0]

    def test_a_folder_counts_its_badges_the_unread_ones_and_its_own_page_together(self):
        register_menu_badge('letters', lambda request: 3)
        register_menu_badge('books', lambda request: 4)
        inside = [page('letters'), page('inbox', notification_model_key='mail.letter')]
        entries = [{'kind': 'group', 'id': 'g', 'label': 'Papers', 'items': inside}]
        _html, button = self.folder_button(entries, {'mail.letter': 5})
        self.assertIn('data-dlux-menu-badge-value="8"', button)
        self.assertIn('8 new', button)
        self.assertIn('data-dlux-count="5"', button)
        _html, button = self.folder_button(entries, {'mail.letter': 5}, enabled=False)
        self.assertIn('data-dlux-menu-badge-value="3"', button)
        entries[0].update(url_name='books', url='/books/')
        html, button = self.folder_button(entries, {'mail.letter': 5})
        self.assertIn('data-dlux-menu-badge-value="12"', button)
        link = re.search(r'<a href="/books/"[^>]*>.*?</a>', html, re.S)[0]
        self.assertIn('data-url-name="books"', link)
        self.assertIn('4 new', link)
        inside.append(page('books'))
        self.assertIn('data-dlux-menu-badge-value="12"', self.folder_button(entries, {'mail.letter': 5})[1])

    def test_a_folder_without_a_number_of_its_own_shows_the_unread_ones_or_a_dot(self):
        for value, unread, shown in ((0, 5, None), (True, 0, ''), (True, 5, '5')):
            register_menu_badge('letters', lambda request, value=value: value)
            entries = [{'kind': 'group', 'id': 'g', 'label': 'Papers', 'items': [page('letters'), page('inbox', notification_model_key='mail.letter')]}]
            _html, button = self.folder_button(entries, {'mail.letter': unread})
            found = re.search(r'data-dlux-menu-badge-value="(\d*)"', button)
            self.assertEqual(found and found[1], shown, (value, unread))


class ThemeCardTests(SimpleTestCase):
    def test_options_keeps_its_card_where_the_bar_replaces_the_sidebar(self):
        config = {'allow_user_theme_override': True, 'theme_picker_location': 'sidebar_toolbar'}
        two = ['light', 'dark']
        for bar, offered in (({}, False), ({'enabled': True, 'mode': 'beside'}, False), ({'enabled': False, 'mode': 'replace'}, False),
                             ({'enabled': True, 'mode': 'replace'}, True)):
            places = theme_picker_places({**config, 'bottom_bar_config': bar}, {'show_toolbar': True}, True, two)
            self.assertEqual((places['sidebar_toggle'], places['options']), (True, offered), bar)


class DrawnBarTests(OwnBadges, BarBase):
    """Through whole pages: the addresses of the test project."""

    def html(self, user, **headers):
        self.client.force_login(user)
        return self.client.get('/sys/options/', **headers).content.decode()

    def bar_of(self, html):
        return html.partition('<div class="dlux-bottom-bar')[2].partition('</dialog>')[0]

    def test_off_nothing_of_it_is_on_a_page(self):
        SystemSettings.objects.update_or_create(pk=1, defaults={'is_configured': True})
        cache.clear()
        html = self.html(self.root)
        self.assertNotRegex(html, r'dlux/bottom_bar/(css|js)/')
        self.assertNotIn('dlux-bottom-bar', html)

    def test_on_the_page_carries_it_with_nothing_inline(self):
        self.store(mode='replace', places=4, sidebar={'entries': [
            item('options_view'), folder('People', 'manage_users'), item('reports_overview'), item('user_activity_log'), item('user_profile')]})
        html = self.html(self.root)
        self.assertRegex(html, r'<script src="[^"]*bottom_bar/js/main\.js[^"]*" nonce="[^"]*" defer>')
        bar = self.bar_of(html)
        self.assertIn('data-dlux-replaces-sidebar', bar)
        self.assertIn('aria-controls="dluxBottomMore"', bar)
        self.assertEqual(bar.count('aria-current="page"'), 1)
        self.assertNotRegex(bar, r'\sstyle=|\son\w+=|javascript:|<script')
        self.assertIn('id="sidebar"', html)

    def test_who_may_not_open_a_page_does_not_get_its_name(self):
        self.store(mode='replace', source='own', entries=[{'url_name': 'user_profile'}, {'url_name': 'system_backup_page'}],
                   sidebar={'entries': [folder('Money', 'control_panel'), item('options_view')]})
        self.member.profile.is_configured = True
        self.member.profile.save()
        asked = []
        register_menu_badge('system_backup_page', lambda request: asked.append(1) or 1)
        bar = self.bar_of(self.html(self.member))
        self.assertIn('user_profile', bar)
        for word in ('system_backup_page', 'control_panel', 'Money'):
            self.assertNotIn(word, bar)
        self.assertEqual(asked, [])
        self.assertIn('system_backup_page', self.bar_of(self.html(self.root)))
        self.assertEqual(asked, [1])

    def test_unread_notices_on_an_own_list_without_a_sidebar(self):
        self.store(source='own', entries=[{'url_name': 'books'}], sidebar={'enabled': False})
        context = self.context(dlux_section_counts={'shop.book': 4})
        from dlux.bottom_bar import bottom_bar_for

        entry = {'url_name': 'books', 'url': '/books/', 'label': 'Books', 'notification_model_key': 'shop.book'}
        with patch('dlux.bottom_bar.visible_menu_entries', return_value=[entry]):
            link, = bottom_bar_for(context)['entries']
        self.assertEqual((link['notification_count'], link['notification_model_keys']), (4, ['shop.book']))
        self.assertTrue(context['menu_notification_badges_enabled'])
        self.assertFalse(context['sidebar_notification_badges_enabled'])
