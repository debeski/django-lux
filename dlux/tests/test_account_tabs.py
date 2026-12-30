"""The strip above the pages of a person's Options: a tab for each page that opens for them."""

import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from dlux.account_tabs import TABS
from dlux.models import Scope, ScopeSettings, SystemSettings
from dlux.translations import get_strings

TAB = re.compile(r'<a href="([^"]+)"( aria-current="page")? class="dlux-account-tabs__tab" data-dlux-account-tab="(\w+)">')
OWN = ['account_overview', 'user_profile', 'options_view']


class AccountTabsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()

    def setUp(self):
        cache.clear()

    def person(self, name='ada', *permissions, **fields):
        user = get_user_model().objects.create_user(name, password='pw-for-tests-only', **fields)
        for permission in permissions:
            app, codename = permission.split('.')
            user.user_permissions.add(Permission.objects.get(content_type__app_label=app, codename=codename))
        self.client.force_login(user)
        return user

    def tabs(self, page='user_profile'):
        response = self.client.get(reverse(page))
        self.assertEqual(response.status_code, 200)
        return TAB.findall(response.content.decode())

    def assert_tabs_open(self, expected):
        """The tabs shown are those of the pages that open, on each of these pages."""
        opens = [name for name, _text in TABS if self.client.get(reverse(name)).status_code == 200]
        self.assertEqual(opens, expected)
        for page in expected:
            with self.subTest(page=page):
                found = self.tabs(page)
                self.assertEqual([name for _url, _current, name in found], expected)
                self.assertEqual([name for _url, current, name in found if current], [page])
                self.assertEqual([url for url, _current, _name in found], [reverse(name) for name in expected])

    def test_an_ordinary_person_has_their_own_three(self):
        self.person()
        self.assert_tabs_open(OWN)

    def test_a_superuser_has_all_of_them(self):
        self.person(is_staff=True, is_superuser=True)
        self.assert_tabs_open(OWN + ['manage_users', 'reports_overview', 'user_activity_log'])

    def test_staff_without_a_permission_open_the_users(self):
        self.person(is_staff=True)
        self.assert_tabs_open(OWN + ['manage_users'])

    def test_one_permission_gives_one_tab(self):
        self.person('logs', 'dlux.view_activitylog')
        self.assert_tabs_open(OWN + ['user_activity_log'])
        self.person('reports', 'dlux.view_reports', is_staff=True)
        self.assert_tabs_open(OWN + ['manage_users', 'reports_overview'])
        self.person('reader', 'dlux.view_reports')
        self.assert_tabs_open(OWN)

    def test_staff_of_a_scope_need_the_permission_for_the_users(self):
        scope_settings = ScopeSettings.load()
        scope_settings.is_enabled = True
        scope_settings.save()
        scope = Scope.objects.create(name='North')
        for name, permissions, expected in (
            ('plain', (), OWN),
            ('viewer', ('auth.view_user',), OWN + ['manage_users']),
            ('reporter', ('dlux.view_reports',), OWN + ['reports_overview']),
        ):
            with self.subTest(name=name):
                user = self.person(name, *permissions, is_staff=True)
                user.profile.scope = scope
                user.profile.save()
                self.assert_tabs_open(expected)

    def test_a_page_that_did_not_open_has_no_strip(self):
        self.person()
        response = self.client.get(reverse('manage_users'))
        self.assertEqual(response.status_code, 403)
        self.assertNotIn(b'data-dlux-account-tab', response.content)

    def test_other_pages_have_no_strip(self):
        self.person(is_staff=True, is_superuser=True)
        for page in ('system_backup_page', 'manage_sections', 'pending_registrations'):
            with self.subTest(page=page):
                html = self.client.get(reverse(page)).content.decode()
                self.assertNotIn('data-dlux-account-tab', html)
                self.assertNotIn('users/css/account_tabs.css', html)
        self.client.logout()
        self.assertNotIn(b'data-dlux-account-tab', self.client.get(reverse('login')).content)

    def test_no_strip_while_the_password_must_change(self):
        user = self.person()
        user.profile.preferences = {'force_password_change': True}
        user.profile.save()
        self.assertEqual(self.tabs(), [])

    def test_the_strip_is_a_navigation_in_both_languages(self):
        user = self.person(is_staff=True, is_superuser=True)
        for lang in ('en', 'ar'):
            with self.subTest(lang=lang):
                user.profile.preferences = {'language': lang}
                user.profile.save()
                strings, html = get_strings(lang), self.client.get(reverse('options_view')).content.decode()
                strip = re.search(r'<nav class="dlux-account-tabs.*?</nav>', html, re.S).group(0)
                self.assertIn(f'aria-label="{strings["options_title"]}"', strip)
                labels = re.findall(r'<span>([^<]*)</span>', strip)
                self.assertEqual(labels, [strings[text] for _name, text in TABS])
                self.assertTrue(all(labels))
                # A project counts this text to find its own entry on the page.
                self.assertNotIn('aria-current="page"><i class="bi', html)
                self.assertNotIn('role="tab', strip)
