"""The Links window: apps, their sign-ins, and the card on the profile."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.db.models import Q
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux.access import register_permission_visibility_filter, unregister_permission_visibility_filter
from dlux.auth import client_apps
from dlux.models import ActivityLog, ClientApp, ClientGrant, ClientToken
from dlux.translations import get_strings

User = get_user_model()
RETURN = 'com.example.app:/signin'
AJAX = {'X-Requested-With': 'XMLHttpRequest'}


@override_settings(DLUX_CONFIG={'is_configured': True})
class LinksCase(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser('root', 'root@example.org', 'testpass123')
        self.user = User.objects.create_user('sara', 'sara@example.org', 'testpass123')
        self.app = ClientApp.objects.create(name='Phone <b>', redirect_uris=[RETURN], access='write')
        self.client.force_login(self.admin)

    def html(self, name='manage_links', args=(), status=200, **params):
        response = self.client.get(reverse(name, args=args), params, headers=AJAX)
        self.assertEqual(response.status_code, status)
        return response.json()['html'] if status == 200 else ''

    def post(self, name, args=(), data=None, query=''):
        return self.client.post(reverse(name, args=args) + query, data or {}, headers=AJAX)

    def sign_in(self, user=None, app=None, **changes):
        token, raw = client_apps.issue_token(app or self.app, user or self.user, 'write', device_name='Pixel <i>')
        if changes:
            ClientToken.objects.filter(pk=token.pk).update(**changes)
        return token, raw

    def values(self, **changes):
        return {'name': 'Field app', 'redirect_uris': f'{RETURN}\n\nhttps://app.example.org/back\n{RETURN}',
                'access': 'read', 'token_days': '30', 'is_active': 'on', **changes}


class WhoMayTests(LinksCase):
    def test_only_a_superuser(self):
        token, raw = self.sign_in()
        staff = User.objects.create_user('staff', password='testpass123', is_staff=True)
        staff.user_permissions.set(Permission.objects.filter(content_type__app_label='dlux'))
        self.client.force_login(staff)
        for name, args, query in (
            ('manage_links', (), ''), ('client_app_add', (), ''), ('client_app_edit', (self.app.pk,), ''),
            ('client_app_delete', (self.app.pk,), ''), ('end_app_sign_ins', (), f'?signin={token.pk}'),
            ('end_app_sign_ins', (), f'?app={self.app.pk}'),
        ):
            url = reverse(name, args=args) + query
            with self.subTest(url):
                self.assertEqual(self.client.get(url, headers=AJAX).status_code, 403)
                self.assertIn(self.client.post(url, self.values(), headers=AJAX).status_code, (403, 405))
        self.assertEqual((ClientApp.objects.count(), ClientToken.objects.count()), (1, 1))
        self.client.logout()
        self.assertEqual(self.client.get(reverse('manage_links')).status_code, 302)

    def test_an_app_cannot_reach_it_even_for_a_superuser(self):
        _token, raw = self.sign_in(self.admin)
        self.client.logout()
        for url in (reverse('manage_links'), reverse('client_app_add'), reverse('end_own_app_sign_in', args=[1])):
            self.assertEqual(self.client.get(url, headers={'Authorization': f'Bearer {raw}'}).status_code, 403)

    def test_a_save_needs_the_csrf_token(self):
        token, _raw = self.sign_in(self.admin)
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.admin)
        for url in (
            reverse('client_app_add'), reverse('client_app_edit', args=[self.app.pk]),
            reverse('client_app_delete', args=[self.app.pk]), reverse('end_app_sign_ins') + f'?signin={token.pk}',
            reverse('end_own_app_sign_in', args=[token.pk]), reverse('control_panel_connect'), reverse('control_panel_cancel'),
        ):
            with self.subTest(url):
                self.assertEqual(browser.post(url, self.values(), headers=AJAX).status_code, 403)
        self.assertEqual((ClientApp.objects.count(), ClientToken.objects.count()), (1, 1))

    def test_in_the_address_bar_it_opens_options_with_the_window(self):
        for query, fragment in (('', '#dlux-links'), ('?part=signins', '#dlux-links-signins'), ('?part="><x', '#dlux-links')):
            response = self.client.get(reverse('manage_links') + query)
            self.assertEqual(response['Location'], reverse('options_view') + fragment)


class AppTests(LinksCase):
    def test_the_list(self):
        self.sign_in()
        html = self.html()
        self.assertIn('Phone &lt;b&gt;', html)
        self.assertIn(self.app.client_id, html)
        self.assertIn(f'?part=signins&amp;app={self.app.pk}', html)
        self.assertNotIn('part=panel', html)

    def test_registering_one(self):
        viewer = Permission.objects.get(codename='view_reports')
        response = self.post('client_app_add', data=self.values(permissions=[viewer.pk]))
        self.assertEqual(response.json()['show_url'], reverse('manage_links'))
        app = ClientApp.objects.get(name='Field app')
        self.assertEqual(app.redirect_uris, [RETURN, 'https://app.example.org/back'])
        self.assertEqual((app.access, app.token_days, app.is_active, app.created_by), ('read', 30, True, self.admin))
        self.assertEqual(list(app.permissions.all()), [viewer])
        entry = ActivityLog.objects.get(action='APP_PERMISSIONS')
        self.assertEqual((entry.user, entry.category), (self.admin, 'audit'))
        self.assertIn('dlux.view_reports', str(entry.details))

    def test_what_is_refused(self):
        for name, value in (
            ('name', ''), ('name', self.app.name), ('redirect_uris', ''), ('redirect_uris', ' \n '),
            ('redirect_uris', f'{RETURN}\njavascript:alert(1)'), ('redirect_uris', 'http://example.org/'),
            ('token_days', '0'), ('token_days', '99999'), ('access', 'admin'), ('permissions', '999999'),
        ):
            with self.subTest(name=name, value=value):
                response = self.post('client_app_add', data=self.values(**{name: value}))
                self.assertEqual(response.status_code, 400)
                self.assertIn('invalid-feedback', response.json()['html'])
        self.assertEqual(ClientApp.objects.count(), 1)

    def test_every_reason_an_address_is_refused_has_a_text(self):
        import re
        from pathlib import Path

        from dlux.auth import return_addresses

        reasons = set(re.findall(r"ReturnAddressError\('(\w+)'", Path(return_addresses.__file__).read_text(encoding='utf-8')))
        self.assertGreaterEqual(len(reasons), 8)
        for language in ('en', 'ar'):
            strings = get_strings(language)
            for reason in reasons:
                self.assertTrue(strings.get(f'links_uri_{reason}'), (language, reason))

    def test_a_change_keeps_what_the_form_does_not_offer(self):
        """`auth.view_user` is never offered to users, and a project may hide more."""
        kept, hidden = Permission.objects.get(codename='view_user'), Permission.objects.get(codename='view_reports')
        self.app.permissions.set([kept, hidden])
        hide = register_permission_visibility_filter(lambda: Q(pk=hidden.pk))
        try:
            html = self.html('client_app_edit', [self.app.pk])
            self.assertIn(f'value="{kept.pk}"', html)
            self.assertNotIn(f'value="{hidden.pk}"', html)
            self.post('client_app_edit', [self.app.pk], self.values(permissions=[kept.pk]))
        finally:
            unregister_permission_visibility_filter(hide)
        self.assertEqual(set(self.app.permissions.all()), {kept, hidden})
        self.assertFalse(ActivityLog.objects.filter(action='APP_PERMISSIONS').exists())

    def test_people_signed_in_are_told_of_what_was_added_only(self):
        from dlux.models import DluxNotification

        viewer = Permission.objects.get(codename='view_reports')
        self.sign_in()
        told = DluxNotification.objects.filter(action='account_app_more')
        for chosen, count in (([viewer.pk], 1), ([viewer.pk], 1), ([], 1)):
            with self.subTest(chosen=chosen), self.captureOnCommitCallbacks(execute=True):
                self.assertTrue(self.post('client_app_edit', [self.app.pk], self.values(permissions=chosen)).json()['success'])
            self.assertEqual(told.count(), count)
        self.assertEqual(list(told.get().states.values_list('user', flat=True)), [self.user.pk])

    def test_switching_it_off_ends_its_sign_ins(self):
        _token, raw = self.sign_in()
        values = self.values()
        values.pop('is_active')
        self.assertTrue(self.post('client_app_edit', [self.app.pk], values).json()['success'])
        self.assertIsNone(client_apps.find_token(raw))
        self.assertFalse(ClientToken.objects.exists())

    def test_deleting_asks_first(self):
        self.sign_in()
        self.assertIn('Phone &lt;b&gt;', self.html('client_app_delete', [self.app.pk]))
        self.assertTrue(ClientApp.objects.exists())
        self.assertTrue(self.post('client_app_delete', [self.app.pk]).json()['success'])
        self.assertFalse(ClientApp.objects.exists() or ClientToken.objects.exists())


class SignInTests(LinksCase):
    def test_the_list_holds_live_ones_only_and_filters(self):
        mine, _raw = self.sign_in()
        other = ClientApp.objects.create(name='Desk', redirect_uris=[RETURN])
        admins, _raw = self.sign_in(self.admin, other)
        over, _raw = self.sign_in(self.admin, expires_at=timezone.now() - timedelta(seconds=1))

        def shown(**params):
            html = self.html(part='signins', **params)
            return {token.pk for token in (mine, admins, over) if f'data-dlux-link-sign-in="{token.pk}"' in html}

        self.assertEqual(shown(), {mine.pk, admins.pk})
        self.assertEqual(shown(app=self.app.pk), {mine.pk})
        self.assertEqual(shown(user=self.admin.pk), {admins.pk})
        self.assertEqual(shown(page='nonsense'), {mine.pk, admins.pk})
        self.html(part='signins', app=9999, status=404)
        self.assertIn('Pixel &lt;i&gt;', self.html(part='signins'))
        self.assertNotIn(mine.token_hash, self.html(part='signins'))

    def test_a_long_list_has_pages(self):
        ClientToken.objects.bulk_create(ClientToken(
            app=self.app, user=self.user, key_prefix='dluxt_x', token_hash=str(number),
            password_mark=client_apps.digest(self.user.password),
            expires_at=timezone.now() + timedelta(days=1)) for number in range(30))
        self.assertEqual(self.html(part='signins').count('data-dlux-link-sign-in='), 25)
        second = self.html(part='signins', page=2, app=self.app.pk)
        self.assertEqual(second.count('data-dlux-link-sign-in='), 5)
        self.assertIn('part=signins&amp;app=', second)

    def test_ending_one_keeps_the_filter(self):
        token, raw = self.sign_in()
        _other, stays = self.sign_in()
        query = f'?signin={token.pk}&user={self.user.pk}'
        self.assertTrue(client_apps.find_token(raw))
        self.client.get(reverse('end_app_sign_ins') + query, headers=AJAX)
        self.assertTrue(client_apps.find_token(raw))
        answer = self.post('end_app_sign_ins', query=query).json()
        self.assertEqual(answer['show_url'], f"{reverse('manage_links')}?part=signins&user={self.user.pk}")
        self.assertIsNone(client_apps.find_token(raw))
        self.assertTrue(client_apps.find_token(stays))
        entry = ActivityLog.objects.get(action='APP_SIGN_OUT')
        self.assertEqual((entry.user, entry.object_id), (self.admin, self.user.pk))

    def test_each_one_ended_has_its_own_entry(self):
        for token, _raw in (self.sign_in(), self.sign_in()):
            self.post('end_app_sign_ins', query=f'?signin={token.pk}')
        self.assertEqual(ActivityLog.objects.filter(action='APP_SIGN_OUT').count(), 2)

    def test_ending_all_of_a_person_or_an_app(self):
        other = ClientApp.objects.create(name='Desk', redirect_uris=[RETURN])
        self.sign_in()
        self.sign_in(app=other)
        self.sign_in(self.admin)
        self.post('end_app_sign_ins', query=f'?user={self.user.pk}')
        self.assertEqual([token.user for token in ClientToken.objects.all()], [self.admin])
        ClientGrant.objects.create(
            app=self.app, user=self.user, code_hash='x', code_challenge='y', redirect_uri=RETURN, access='read',
            expires_at=timezone.now() + timedelta(minutes=5))
        self.post('end_app_sign_ins', query=f'?app={self.app.pk}')
        self.assertFalse(ClientToken.objects.exists() or ClientGrant.objects.exists())
        self.assertEqual(ActivityLog.objects.filter(action='APP_SIGN_OUT').count(), 2)

    def test_it_never_ends_everything_by_omission(self):
        self.sign_in()
        for query in ('', '?user=', '?app=x', '?app=0', '?signin=-1'):
            self.assertEqual(self.post('end_app_sign_ins', query=query).status_code, 404)
        self.assertTrue(ClientToken.objects.exists())


class ProfileTests(LinksCase):
    def test_people_see_and_end_their_own(self):
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse('user_profile')), 'data-dlux-app-sign-ins')
        token, raw = self.sign_in()
        admins, admin_raw = self.sign_in(self.admin)
        page = self.client.get(reverse('user_profile'))
        self.assertContains(page, reverse('end_own_app_sign_in', args=[token.pk]))
        self.assertNotContains(page, reverse('end_own_app_sign_in', args=[admins.pk]))
        self.assertEqual(self.post('end_own_app_sign_in', [admins.pk]).status_code, 404)
        self.assertIn('Phone &lt;b&gt;', self.html('end_own_app_sign_in', [token.pk]))
        self.assertTrue(client_apps.find_token(raw))
        self.assertTrue(self.post('end_own_app_sign_in', [token.pk]).json()['refresh_parent'])
        self.assertIsNone(client_apps.find_token(raw))
        self.assertTrue(client_apps.find_token(admin_raw))
        self.assertEqual(ActivityLog.objects.get(action='APP_SIGN_OUT').user, self.user)

    def test_a_superuser_has_no_way_into_somebody_elses_through_the_profile(self):
        token, _raw = self.sign_in()
        self.assertEqual(self.post('end_own_app_sign_in', [token.pk]).status_code, 404)
