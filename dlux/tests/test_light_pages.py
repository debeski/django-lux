"""The sign-in and sign-up pages load only what they use (the `light_page` block of dlux/base.html)."""
import re

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.template import engines
from django.test import RequestFactory, TestCase
from django.urls import reverse

from dlux.models import SystemSettings

#: Parts of the signed-in pages: tables, menus, dialogs, form widgets.
SHELL = (
    'dlux/navbar/', 'dlux/titlebar/', 'dlux/ribbon/', 'dlux/table_columns/', 'dlux/tables/', 'dlux/notifications/js/',
    'dlux/helpers/selector/', 'dlux/helpers/context_menu/', 'dlux/helpers/dynamic_modal/', 'dlux/helpers/filefield/',
    'dlux/helpers/asset_picker/', 'dlux/helpers/wizard/', 'dlux/helpers/autofill/', 'dlux/helpers/sticky/',
    'dlux/lookup/', 'dlux/users/', 'dlux/personal_columns/', 'vanillajs-datepicker/',
)
#: What a sign-in page does use.
KEPT = (
    'bootstrap/bootstrap', 'dlux/base/css/main.css', 'dlux/base/css/buttons.css', 'dlux/notifications/css/alerts.css',
    'dlux/base/js/base_head.js', 'dlux/base/js/lazy.js', 'dlux/base/js/base_runtime.js', 'dlux/themes/js/main.js',
    'dlux/accessibility/js/main.js', 'dlux/language/js/main.js', 'dlux/forms/js/prevent_double_submit.js',
    'dlux/helpers/loading_button/js/main.js', 'dlux/helpers/password_reveal/js/main.js',
    'dlux/helpers/tooltip/js/main.js', 'dlux/system/js/password_rules.js', 'bootstrap/bootstrap.bundle.min.js',
)


def _files(html):
    html = re.sub(r'<template.*?</template>', '', html, flags=re.S)
    return re.findall(r'<(?:script|link)[^>]*?(?:src|href)="([^"]+\.(?:js|css)[^"]*)"', html)


class LightPagesTests(TestCase):
    def setUp(self):
        cache.clear()
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.public_registration_enabled = True
        settings_obj.auth_config = {**(settings_obj.auth_config or {}), 'forgot_password_enabled': True}
        settings_obj.privacy_policy_text = {'*': 'Policy'}
        settings_obj.save()

    def html(self, address):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_the_pages_of_a_visitor_load_no_part_of_the_signed_in_pages(self):
        for address in (
            reverse('login'), reverse('register'), reverse('register_sent'), reverse('password_reset'),
            reverse('password_reset_done'), reverse('policy_page', args=['privacy']),
        ):
            html = self.html(address)
            files = _files(html)
            with self.subTest(address=address):
                self.assertEqual([file for file in files if any(part in file for part in SHELL)], [])
                self.assertEqual([part for part in KEPT if not any(part in file for file in files)], [])
                self.assertNotIn('universalDynamicModal', html)
                self.assertNotIn('dluxContextMenu', html)

    def test_the_emailed_code_pages_are_light_too(self):
        settings_obj = SystemSettings.load()
        settings_obj.registration_method = 'email_code'
        settings_obj.save()
        cache.clear()
        files = _files(self.html(reverse('email_code_start')))
        self.assertEqual([file for file in files if any(part in file for part in SHELL)], [])

    def test_scanlink_adds_nothing_to_them(self):
        settings_obj = SystemSettings.load()
        settings_obj.extra_config = {**(settings_obj.extra_config or {}), 'scanlink': {'enabled': True}}
        settings_obj.save()
        cache.clear()
        self.assertNotIn('scanlink/js', self.html(reverse('login')))
        self.assertIn('scanlink/js', self._render("{% extends 'dlux/base.html' %}", AnonymousUser()))

    def test_a_signed_in_person_gets_the_whole_page(self):
        """The same templates also ask a signed-in person, who has the menus and the session watch."""
        user = get_user_model().objects.create_superuser('light', 'light@example.com', 'light-pass-1')
        html = self._render("{% extends 'registration/public_auth_base.html' %}", user)
        self.assertIn('universalDynamicModal', html)
        self.assertIn('dlux/tables/js/main.js', html)

    def test_other_pages_of_a_visitor_keep_everything(self):
        html = self._render("{% extends 'dlux/base.html' %}{% block content %}x{% endblock %}", AnonymousUser())
        files = _files(html)
        on_demand = ('dlux/helpers/context_menu/', 'dlux/lookup/', 'vanillajs-datepicker/')
        missing = [part for part in SHELL if not any(part in file for file in files)]
        self.assertEqual(missing, list(on_demand))

    def test_a_page_can_ask_for_everything_again(self):
        html = self._render(
            "{% extends 'registration/public_auth_base.html' %}{% block light_page %}{% endblock %}", AnonymousUser())
        self.assertIn('universalDynamicModal', html)

    def _render(self, source, user):
        request = RequestFactory().get('/')
        request.user = user
        request.session = {}
        return engines['django'].from_string(source).render({}, request)
