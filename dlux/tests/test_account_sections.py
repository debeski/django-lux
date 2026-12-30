"""The profile in its sections Profile, Security and Devices, at its one address."""

import re
from unittest.mock import patch

import pyotp
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from dlux.auth.account_notices import tell_account
from dlux.links import profile_address
from dlux.models import DluxNotification, SocialIdentity, SystemSettings
from dlux.translations import get_strings
from dlux.utils.twofactor import set_profile_totp_state
from dlux.views import profile as profile_views

SECTION = re.compile(r'<a href="([^"]+)"( aria-current="page")? class="nav-link[^"]*" data-dlux-account-section="(\w+)">')
PASSWORD = 'pw-for-tests-only'
NEW = 'Another-pass-7731'
#: What only this section draws.
MARKS = {'profile': 'class="completeness-container"', 'security': 'id="resetPasswordModal"', 'devices': 'class="profile-session-list"'}


class AccountSectionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        cls.user = get_user_model().objects.create_user('ada', 'ada@example.com', PASSWORD)

    def setUp(self):
        cache.clear()
        self.client.force_login(self.user)

    def page(self, address):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def assert_section(self, html, section):
        self.assertEqual([name for name, mark in MARKS.items() if mark in html], [section])
        self.assertEqual([name for _url, current, name in SECTION.findall(html) if current], [section])

    def change(self, address, *, old=PASSWORD, new=NEW):
        return self.client.post(address, {'old_password': old, 'new_password1': new, 'new_password2': new})

    def must_change(self):
        self.user.profile.preferences = {'force_password_change': True}
        self.user.profile.save(update_fields=['preferences'])

    def test_the_person_comes_before_the_facts(self):
        """A phone shows the picture first; the order of the page is what a screen reader reads."""
        html = self.page(reverse('user_profile'))
        self.assertLess(html.index('profile-img-container'), html.index('class="info-label"'))
        self.assertIn('dlux/users/css/account_phone.css', html)

    def test_buttons_have_a_short_word_for_a_phone(self):
        set_profile_totp_state(self.user.profile, raw_secret=pyotp.random_base32(), enabled=True)
        strings = get_strings()
        with patch.object(profile_views, 'get_2fa_config', return_value={'email': False, 'phone': False, 'totp': True}):
            for section, short in (('', ('user_report_short', 'password')), ('devices', ('trust_this_device_short',)),
                                   ('security', ('btn_change_password_short', '2fa_disable_short', 'btn_generate_new_short'))):
                html = self.page(profile_address(section))
                for key in short:
                    with self.subTest(section=section, key=key):
                        self.assertIn(f'</span><span class="dlux-short-word">{strings[key]}</span>', html)

    def test_the_buttons_of_the_form_are_pinned_on_a_phone(self):
        html = self.client.get(reverse('modal_profile_edit', args=[self.user.pk])).json()['html']
        self.assertIn('data-dlux-modal-footer="phone"', html)

    def test_each_section_is_drawn_alone(self):
        bare = reverse('user_profile')
        for address, section in (
            (bare, 'profile'), (profile_address('security'), 'security'), (profile_address('devices'), 'devices'),
            (f'{bare}?section=profile', 'profile'), (f'{bare}?section=nothing', 'profile'), (f'{bare}?section=', 'profile'),
        ):
            with self.subTest(address=address):
                html = self.page(address)
                self.assert_section(html, section)
                self.assertEqual([url for url, _current, _name in SECTION.findall(html)],
                                 [bare, f'{bare}?section=security', f'{bare}?section=devices'])
                self.assertIn('data-dlux-account-tab="user_profile"', html)

    def test_the_page_is_named_after_its_section(self):
        for lang in ('en', 'ar'):
            self.user.profile.preferences = {'language': lang}
            self.user.profile.save(update_fields=['preferences'])
            strings = get_strings(lang)
            for section, text in (('', 'profile'), ('security', 'profile_section_security'), ('devices', 'profile_section_devices')):
                with self.subTest(lang=lang, section=section):
                    html = self.page(profile_address(section))
                    self.assertRegex(html, rf'<title>[^<]*{strings[text]}</title>')
                    self.assertIn(f'<h1 class="visually-hidden">{strings[text]}</h1>', html)

    def test_the_sessions_are_read_for_the_devices_only(self):
        with patch.object(profile_views, '_profile_sessions_for_user', return_value=[]) as read:
            self.page(reverse('user_profile'))
            self.page(profile_address('security'))
            self.assertEqual(read.call_count, 0)
            self.page(profile_address('devices'))
            self.assertEqual(read.call_count, 1)

    def test_no_section_reads_the_activity(self):
        for section in ('', 'security', 'devices'):
            with self.subTest(section=section), CaptureQueriesContext(connection) as captured:
                self.page(profile_address(section))
            self.assertFalse(any('FROM "dlux_activitylog"' in query['sql'] for query in captured))

    def test_the_bare_address_takes_the_password_and_leads_to_security(self):
        self.assertRedirects(self.change(reverse('user_profile')), profile_address('security'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW))

    def test_a_refused_password_opens_its_window_in_security(self):
        for address in (reverse('user_profile'), profile_address('security'), profile_address('devices')):
            with self.subTest(address=address):
                response = self.change(address, old='wrong')
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                self.assert_section(html, 'security')
                self.assertIn('data-dlux-open-on-load="true"', html)

    def test_while_the_password_must_change_only_that_is_there(self):
        self.must_change()
        for address in ('/accounts/profile/?force_password_change=1', reverse('user_profile'), profile_address('devices')):
            with self.subTest(address=address):
                html = self.page(address)
                self.assertEqual([name for name, mark in MARKS.items() if mark in html], ['security'])
                self.assertEqual(SECTION.findall(html), [])
                for gone in ('data-dlux-account-tab', 'setup-2fa-btn', 'disable-2fa-btn', 'data-dlux-connected-accounts'):
                    self.assertNotIn(gone, html)
                self.assertIn(get_strings()['force_password_change_required'], html)
        self.assertRedirects(self.change('/accounts/profile/?force_password_change=1'), profile_address('security'))
        self.assertIn('setup-2fa-btn', self.page(profile_address('security')))

    def test_a_site_without_anything_about_devices(self):
        row = SystemSettings.load()
        row.profile_config = {**(row.profile_config or {}), 'show_session_device_cards': False}
        row.save()
        cache.clear()
        self.client.force_login(self.user)
        html = self.page(profile_address('devices'))
        self.assert_section(html, 'profile')
        self.assertNotIn('data-dlux-account-section="devices"', html)

    def test_the_profile_leads_to_the_password(self):
        self.assertIn(f'href="{profile_address("security")}#change-password"', self.page(reverse('user_profile')))

    def test_what_the_overview_shows_is_not_on_the_profile(self):
        html = self.page(reverse('user_profile'))
        for part in ('stats-card', 'activity-timeline', 'data-overview-part', get_strings()['tbl_last_login']):
            self.assertNotIn(part, html)

    def without_password(self):
        nopass = get_user_model().objects.create_user('nopass', 'nopass@example.com')
        link = SocialIdentity.objects.create(user=nopass, provider='google', subject='1', email='nopass@example.com')
        self.client.force_login(nopass)
        return nopass, link

    def test_a_person_without_a_password_is_not_asked_to_change_one(self):
        nopass, _link = self.without_password()
        for lang in ('en', 'ar'):
            nopass.profile.preferences = {'language': lang}
            nopass.profile.save(update_fields=['preferences'])
            strings = get_strings(lang)
            with self.subTest(lang=lang):
                html = self.page(profile_address('security'))
                self.assertIn(strings['profile_password_none'], html)
                self.assertNotIn(strings['profile_password_desc'], html)
                self.assertNotIn('resetPasswordModal', html)
                self.assertNotIn('#change-password', self.page(reverse('user_profile')))
        self.client.force_login(self.user)
        html = self.page(profile_address('security'))
        self.assertIn(get_strings()['profile_password_desc'], html)
        self.assertNotIn(get_strings()['profile_password_none'], html)

    def test_a_person_without_a_password_comes_back_to_the_section(self):
        _nopass, link = self.without_password()
        ajax = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        dialog = self.client.get(reverse('disconnect_account', args=[link.pk]), **ajax).json()['html']
        self.assertIn(f"{reverse('confirm_identity')}?next=%2Faccounts%2Fprofile%2F%3Fsection%3Dsecurity", dialog)
        for section, action, data in (
            ('security', reverse('disable_2fa'), {'method': 'totp'}),
            ('security', reverse('generate_backup_codes'), {}),
            ('devices', reverse('trust_current_device'), {}),
        ):
            with self.subTest(action=action):
                confirm = f"{reverse('confirm_identity')}?next=%2Faccounts%2Fprofile%2F%3Fsection%3D{section}"
                self.assertIn(f'data-dlux-confirm-url="{confirm}"', self.page(profile_address(section)))
                answer = self.client.post(action, data, **ajax)
                self.assertEqual((answer.status_code, answer.json()['confirm_url']), (400, confirm))
                self.assertRedirects(self.client.post(action, data), confirm, fetch_redirect_response=False)
                # The page to confirm on leads back there, also without confirming.
                self.assertIn(f'href="{profile_address(section)}"', self.page(confirm))

    def test_ways_back_from_two_factor(self):
        self.assertRedirects(
            self.client.post(reverse('disable_2fa'), {'method': 'totp', 'current_password': 'wrong'}), profile_address('security'))
        for method in ('totp', 'nothing'):
            with self.subTest(method=method):
                self.assertRedirects(
                    self.client.post(reverse('disable_2fa'), {'method': method, 'current_password': PASSWORD}),
                    profile_address('security'))

    def test_ways_back_from_the_page_that_takes_the_code(self):
        verify, secret = reverse('verify_otp_enable'), pyotp.random_base32()
        self.assertIn(f'<a href="{profile_address("security")}" class="login-2fa-back">', self.page(verify))
        set_profile_totp_state(self.user.profile, raw_secret=secret)
        self.assertRedirects(
            self.client.post(verify, {'intent': 'enable_totp', 'otp_code': pyotp.TOTP(secret).now()}),
            profile_address('security'))
        self.user.profile.refresh_from_db()
        self.assertTrue(self.user.profile.is_totp_2fa_enabled)

    def test_a_trusted_device_comes_back_to_the_devices(self):
        answer = self.client.post(
            reverse('trust_current_device'), {'current_password': PASSWORD}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(answer.json()['redirect_url'], profile_address('devices'))
        self.assertRedirects(
            self.client.post(reverse('trust_current_device'), {'current_password': PASSWORD}), profile_address('devices'))

    def test_a_notice_leads_to_where_something_can_be_done(self):
        for key, values, section in (
            ('disconnected', {'provider': 'Google', 'email': 'x@example.com'}, 'security'),
            ('app_connected', {'app': 'Phone', 'device': 'Mine'}, 'devices'),
        ):
            tell_account(self.user, key, **values)
            self.assertEqual(DluxNotification.objects.get(action=f'account_{key}').target_url, profile_address(section))

    def test_the_in_place_switch_hears_which_section_it_is(self):
        for section in ('profile', 'security', 'devices'):
            self.assertIn(f'"part": "{section}"', self.page(f"{reverse('user_profile')}?section={section}"))
