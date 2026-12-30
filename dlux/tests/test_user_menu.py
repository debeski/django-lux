"""The small menu under a person's name, the way from it to every page, and the person's own line."""

import re
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from dlux.forms import UserProfileEditForm
from dlux.models import ActivityLog, ClientApp, Profile, SystemSettings
from dlux.search import run_search
from dlux.text import one_line
from dlux.translations import get_strings

User = get_user_model()
MENU = re.compile(r'<div id="dlux-user-dropdown-card".*?<div id="dlux-user-hub-rail"', re.S)
LINE = 'Ships on time · يصل في موعده'


class OneLineTests(SimpleTestCase):
    def test_what_is_taken_out_and_what_stays(self):
        for typed, kept in (
            ('  two\r\nlines\tand   a tab ', 'two lines and a tab'),
            ('a\u2028b\u2029c\x85d', 'a b c d'),
            ('\u202egnirts\u202c \u2066x\u2069\u200e\u200f\u061c', 'gnirts x'),
            ('nul\x00 bell\x07 esc\x1b[31m', 'nul bell esc[31m'),
            ('soft\u00adhyphen \ufeffmark', 'softhyphen mark'),
            ('می\u200cخواهم 👩\u200d💻 ❤️', 'می\u200cخواهم 👩\u200d💻 ❤️'),
            ('شَدّة & <b>', 'شَدّة & <b>'),
            ('\u202e \n', ''), (None, ''),
        ):
            with self.subTest(typed=typed):
                self.assertEqual(one_line(typed), kept)


class UserMenuCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()

    def setUp(self):
        cache.clear()

    def person(self, name='ada', *permissions, **fields):
        user = User.objects.create_user(name, f'{name}@example.com', 'pw-for-tests-only', **fields)
        for permission in permissions:
            app, codename = permission.split('.')
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=codename))
        self.client.force_login(user)
        return user

    def page(self, address):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def menu(self, address=None):
        return MENU.search(self.page(address or reverse('user_profile'))).group(0)


class UserMenuTests(UserMenuCase):
    def test_help_on_one_end_and_the_gear_and_sign_out_on_the_other(self):
        for name, fields in (('member', {}), ('staff', {'is_staff': True}), ('root', {'is_staff': True, 'is_superuser': True})):
            with self.subTest(name=name):
                self.person(name, **fields)
                menu = self.menu()
                sections = [reverse('manage_sections')] if name == 'root' else []
                self.assertEqual(re.findall(r'<a href="([^"]+)"', menu),
                                 [reverse('user_profile'), *sections, reverse('account_overview')])
                start, end = menu.split('class="dlux-toolbar-right"')
                self.assertIn('data-dlux-start-tour', start)
                self.assertEqual(end.count('dlux-tool-btn'), 2 + len(sections))
                self.assertLess(end.index('data-dlux-options-link'), end.index('<form method="POST" action="/accounts/logout/"'))
                self.assertIn('csrfmiddlewaretoken', end)

    def test_the_sections_button_is_a_tool_of_whoever_may_open_the_page(self):
        address, name = reverse('manage_sections'), get_strings('en')['manage_sections']
        for person, permissions, shown in (
            ('reader', ('dlux.view_sections',), True), ('keeper', ('dlux.manage_sections',), True), ('nobody', (), False),
        ):
            with self.subTest(person):
                self.person(person, *permissions, is_staff=True)
                buttons = re.findall(r'<a href="([^"]+)" class="dlux-tool-btn"[^>]*data-dlux-tooltip="([^"]*)" aria-label="([^"]*)"', self.menu())
                self.assertEqual((address, name, name) in buttons, shown)
                self.assertEqual(self.client.get(address).status_code == 200, shown)
        self.person('one', 'dlux.view_sections')
        with patch('dlux.context_processors.has_section_models', return_value=False):
            self.assertNotIn(address, self.menu())
        settings_obj = SystemSettings.load()
        settings_obj.titlebar_config = {**settings_obj.titlebar_config, 'show_sections_button': False}
        settings_obj.save()
        self.assertNotIn(address, self.menu())
        self.assertEqual(self.client.get(address).status_code, 200)

    def test_no_titlebar_setting_takes_the_way_to_sections_from_a_signed_in_person(self):
        """More of the bottom bar does not repeat the link, so it has to be here on every page."""
        self.person('root', is_staff=True, is_superuser=True)
        address = reverse('user_profile')
        settings_obj = SystemSettings.load()
        bar = {'enabled': True, 'mode': 'replace', 'source': 'own', 'entries': [{'url_name': 'options_view'}]}
        public = {'enabled': True, 'separate_url': True, 'url': address, 'show_titlebar': False}
        for style in ('dropdown', 'titlebar_actions'):
            for hidden in (False, True):
                with self.subTest(style=style, hidden=hidden):
                    settings_obj.bottom_bar_config = bar
                    settings_obj.titlebar_config = {
                        **settings_obj.titlebar_config, 'user_hub_style': style, 'hide_on_public_unauthenticated_index': hidden}
                    settings_obj.homepage_config = {**settings_obj.homepage_config, 'public': public}
                    settings_obj.save()
                    html = self.page(address)
                    self.assertIn('dlux-bottom-bar', html)
                    self.assertIn('data-dlux-sections-link' if style == 'dropdown' else 'data-titlebar-action-key="sections"', html)

    def test_every_page_the_menu_held_is_one_press_behind_the_gear(self):
        for name, permissions, fields, pages in (
            ('member', (), {}, []),
            ('logs', ('dlux.view_activitylog',), {}, ['user_activity_log']),
            ('staff', (), {'is_staff': True}, ['manage_users']),
            ('reports', ('dlux.view_reports',), {'is_staff': True}, ['manage_users', 'reports_overview']),
            ('root', (), {'is_staff': True, 'is_superuser': True}, ['manage_users', 'reports_overview', 'user_activity_log']),
        ):
            with self.subTest(name=name):
                self.person(name, *permissions, **fields)
                gear = re.search(r'<a href="([^"]+)"[^>]*data-dlux-options-link', self.menu()).group(1)
                behind = re.findall(r'data-dlux-account-tab="(\w+)"', self.page(gear))
                self.assertEqual(behind, ['account_overview', 'user_profile', 'options_view', *pages])
                for page in behind:
                    self.page(reverse(page))

    def test_the_users_key_has_its_link_without_the_menu(self):
        link = re.compile(r'<a\s+href="([^"]+)"[^>]*data-titlebar-action-key="users"', re.S)
        self.person('staff', is_staff=True)
        self.assertEqual(link.findall(self.page(reverse('user_profile'))), [reverse('manage_users')])
        self.person('member')
        self.assertEqual(link.findall(self.page(reverse('user_profile'))), [])

    def test_a_site_with_titlebar_buttons_keeps_them(self):
        settings_obj = SystemSettings.load()
        settings_obj.titlebar_config = {**(settings_obj.titlebar_config or {}), 'user_hub_style': 'titlebar_actions'}
        settings_obj.save()
        self.person('root', is_staff=True, is_superuser=True)
        html = self.page(reverse('user_profile'))
        self.assertIsNone(MENU.search(html))
        strings = get_strings('en')
        for key, page, label in (
            ('profile', 'user_profile', 'options_tab_account'), ('users', 'manage_users', 'manage_users'),
            ('activity', 'user_activity_log', 'activity_log'), ('reports', 'reports_overview', 'reports_title'),
            ('sections', 'manage_sections', 'manage_sections'), ('settings', 'account_overview', 'options_title'),
        ):
            with self.subTest(key=key):
                button = re.search(rf'<a\s+href="([^"]+)"[^>]*aria-label="([^"]*)"\s+data-titlebar-action-key="{key}"', html)
                self.assertEqual(button.groups(), (reverse(page), strings[label]))
        self.assertIn('data-titlebar-action-key="help"', html)
        self.assertRegex(html, r'<form method="POST" action="/accounts/logout/"[^>]*data-titlebar-action-key="auth"')

    def test_a_lost_home_page_leads_to_the_overview(self):
        from dlux.links import home_address

        self.assertEqual(home_address('no_such_page'), reverse('account_overview'))
        self.assertEqual(home_address(''), reverse('account_overview'))
        self.assertEqual(home_address('/accounts/profile/'), '/accounts/profile/')

    def test_completeness_counts_two_factor_only_where_it_is_offered(self):
        user = self.person(first_name='Ada', last_name='Lovelace')
        Profile.all_objects.filter(user=user).update(phone='0911111111', profile_picture='profile_pictures/a.webp')
        for methods, shown in (({'email': False, 'phone': False, 'totp': False}, 100), ({'email': False, 'phone': False, 'totp': True}, 80)):
            with self.subTest(methods=methods), patch('dlux.views.profile.get_2fa_config', return_value=methods):
                self.assertIn(f'aria-valuenow="{shown}"', self.page(reverse('user_profile')))


class NamesOfThePagesTests(UserMenuCase):
    def found(self, user, query, lang):
        return {(item['label'], item['url']) for group in run_search(user, query, lang_code=lang) for item in group['items']}

    def test_the_search_finds_the_pages_by_their_tab_and_by_older_words(self):
        user = self.person()
        overview, account, preferences = reverse('account_overview'), reverse('user_profile'), reverse('options_view')
        for lang, query, expected in (
            ('en', 'overview', ('Overview', overview)), ('en', 'preferences', ('Preferences', preferences)),
            ('en', 'options', ('Preferences', preferences)), ('en', 'options', ('Overview', overview)),
            ('en', 'profile', ('Account', account)), ('en', 'signature', ('Account', account)),
            ('en', 'password', ('Security', f'{account}?section=security')), ('en', 'devices', ('Devices', f'{account}?section=devices')),
            ('en', 'application options', ('Preferences', preferences)), ('en', 'application', ('Preferences', preferences)),
            ('ar', 'خيارات التطبيق', ('التفضيلات', preferences)),
            ('ar', 'التفضيلات', ('التفضيلات', preferences)), ('ar', 'الملف الشخصي', ('الحساب', account)),
            ('ar', 'كلمة المرور', ('الأمان', f'{account}?section=security')),
        ):
            with self.subTest(lang=lang, query=query):
                self.assertIn(expected, self.found(user, query, lang))

    def test_the_search_offers_devices_where_the_account_page_has_them(self):
        def shown(user):
            address = reverse('user_profile')
            in_search = ('Devices', f'{address}?section=devices') in self.found(user, 'devices', 'en')
            return in_search, 'data-dlux-account-section="devices"' in self.page(address)

        member = self.person()
        self.assertEqual(shown(member), (True, True))
        settings_obj = SystemSettings.load()
        settings_obj.profile_config = {**(settings_obj.profile_config or {}), 'show_session_device_cards': False}
        settings_obj.save()
        self.assertEqual(shown(member), (False, False))
        self.assertEqual(shown(self.person('root', is_superuser=True)), (True, True))
        self.client.force_login(member)
        app = ClientApp.objects.create(name='Phone', app_id='com.example.phone')
        self.assertEqual(shown(member), (True, True))
        ClientApp.objects.filter(pk=app.pk).update(is_active=False)
        self.assertEqual(shown(member), (True, True))

    def test_no_page_says_application_options(self):
        user = self.person(is_staff=True, is_superuser=True)
        for lang, gone in (('en', 'Application Options'), ('ar', 'خيارات التطبيق')):
            Profile.all_objects.filter(user=user).update(preferences={'language': lang})
            for page in ('account_overview', 'user_profile', 'options_view', 'system_backup_page'):
                with self.subTest(lang=lang, page=page):
                    self.assertNotIn(gone, self.page(reverse(page)))


class RibbonUnderTheStripTests(UserMenuCase):
    HIDDEN = 'class="dlux-ribbon-title-in-tab"'

    def test_the_title_that_the_open_tab_says_is_marked(self):
        user = self.person(is_staff=True, is_superuser=True)
        for lang in ('en', 'ar'):
            Profile.all_objects.filter(user=user).update(preferences={'language': lang})
            for page in ('manage_users', 'reports_overview', 'user_activity_log'):
                with self.subTest(lang=lang, page=page):
                    self.assertIn(self.HIDDEN, self.page(reverse(page)))
        for page in ('system_backup_page', 'manage_sections'):
            with self.subTest(page=page):
                self.assertNotIn(self.HIDDEN, self.page(reverse(page)))

    def test_a_title_of_its_own_stays(self):
        self.person(is_staff=True, is_superuser=True)
        with patch('dlux.views.users.UserListView.get_ribbon_title', return_value='Our people'):
            html = self.page(reverse('manage_users'))
        self.assertNotIn(self.HIDDEN, html)
        self.assertIn('<h1>Our people</h1>', html)


class SignatureTests(UserMenuCase):
    def details(self, user, tagline, **changes):
        return {'username': user.username, 'first_name': 'Ada', 'last_name': 'L', 'email': user.email, 'tagline': tagline, **changes}

    def save(self, user, tagline, **changes):
        return self.client.post(reverse('modal_profile_edit', args=[user.pk]), self.details(user, tagline, **changes),
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def stored(self, user):
        return Profile.all_objects.get(user=user).tagline

    def test_the_person_writes_it_in_their_account(self):
        user = self.person()
        form = self.client.get(reverse('modal_profile_edit', args=[user.pk]), HTTP_X_REQUESTED_WITH='XMLHttpRequest').json()['html']
        field = re.search(r'<input[^>]*name="tagline"[^>]*>', form).group(0)
        self.assertIn('maxlength="60"', field)
        self.assertIn('dir="auto"', field)
        self.assertIn('Signature', form)
        self.assertEqual(self.save(user, f' \u202e{LINE}\n').status_code, 200)
        self.assertEqual(self.stored(user), LINE)
        self.save(user, '')
        self.assertEqual(self.stored(user), '')

    def test_sixty_characters_are_counted_after_cleaning(self):
        user = self.person()
        for typed, valid in (('x' * 60, True), ('\u200f' + 'x' * 60 + '\n', True), ('x' * 61, False)):
            with self.subTest(length=len(typed)):
                self.assertEqual(UserProfileEditForm(self.details(user, typed), instance=user, user=user).is_valid(), valid)

    def test_code_that_sets_it_gets_one_line_too(self):
        user = self.person()
        user.profile.tagline = 'a\nb\u202e'
        user.profile.save(update_fields=['tagline'])
        self.assertEqual(self.stored(user), 'a b')

    def test_it_stands_between_the_name_and_the_role_and_is_escaped(self):
        user = self.person(first_name='Ada', last_name='L')
        self.assertNotIn('dlux-user-tagline', self.menu())
        self.assertNotIn('dlux-profile-tagline', self.page(reverse('user_profile')))
        self.save(user, '<b>x</b>"')
        html, written = self.page(reverse('user_profile')), '&lt;b&gt;x&lt;/b&gt;&quot;'
        self.assertRegex(MENU.search(html).group(0), rf'(?s)dlux-display-name.*dlux-user-tagline" dir="auto">{written}</span>.*dlux-user-role')
        self.assertRegex(html, rf'(?s)</h3>\s*<p class="dlux-profile-tagline[^"]*" dir="auto">{written}</p>.*badge-role')
        self.assertNotIn('<b>x</b>', html)

    def test_it_is_as_public_as_the_name(self):
        member = self.person('member')
        Profile.all_objects.filter(user=member).update(tagline=LINE)
        self.person('staff', is_staff=True)
        html = self.client.get(reverse('user_detail_modal', args=[member.pk])).json()['html']
        self.assertRegex(html, rf'(?s)member</div>\s*<div class="dlux-profile-tagline[^"]*" dir="auto">{LINE}</div>')
        self.person('other')
        self.assertEqual(self.client.get(reverse('user_detail_modal', args=[member.pk])).status_code, 403)

    def test_nobody_else_writes_it(self):
        member = self.person('member')
        self.person('root', is_staff=True, is_superuser=True)
        self.assertEqual(self.save(member, 'not mine').status_code, 403)
        self.assertEqual(self.stored(member), '')

    def test_it_is_logged_like_the_name(self):
        user = self.person()
        ActivityLog.objects.all().delete()
        self.save(user, 'First', first_name='Grace')
        entry = ActivityLog.objects.get(model_name='User Profile')
        self.assertEqual(entry.details['tagline'], {'old': '', 'new': 'First'})
        self.assertEqual(entry.details['first_name']['new'], 'Grace')
        from dlux.templatetags.dlux_translation import render_log_details_panel

        panel = render_log_details_panel(entry.details, entry.model_key)
        self.assertIn('>Signature</div>', panel)
        self.assertIn('First', panel)
