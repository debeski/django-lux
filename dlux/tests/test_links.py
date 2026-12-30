"""The Links window, and a person's linked devices on the profile and on their record."""

import re
import time
from datetime import timedelta

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from dlux.auth import linked_devices, typed_password
from dlux.links import profile_address
from dlux.models import ActivityLog, ClientApp, DluxNotification, LinkedDevice, SignedOutToken
from dlux.tests.client_app_case import APP_ID, ClientAppCase, User
from dlux.translations import get_strings

AJAX = {'X-Requested-With': 'XMLHttpRequest'}
PASSWORD = 'testpass123'


class LinksCase(ClientAppCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser('root', 'root@example.org', PASSWORD)
        ClientApp.objects.filter(pk=self.app.pk).update(name='Phone <b>')
        self.app.refresh_from_db()
        self.client.force_login(self.admin)
        # The password was typed a moment ago.
        self.typed()

    def typed(self, minutes=0, user=None):
        session = self.client.session
        session[typed_password.SESSION_KEY] = {'user': (user or self.admin).pk, 'at': time.time() - minutes * 60}
        session.save()

    def html(self, name='manage_links', args=(), status=200, **params):
        response = self.client.get(reverse(name, args=args), params, headers=AJAX)
        self.assertEqual(response.status_code, status)
        return response.json()['html'] if status == 200 else ''

    def post(self, name, args=(), data=None, query=''):
        return self.client.post(reverse(name, args=args) + query, data or {}, headers=AJAX)

    def device_of(self, user=None, **details):
        return self.sign_in(user, **{'device_name': 'Pixel <i>', **details})

    def values(self, **changes):
        return {'app_id': 'com.example.field', 'name': 'Field app', 'idle_days': '30', 'is_active': 'on',
                'current_password': PASSWORD, **changes}

    def assertAsks(self, response, about, description=None):
        """The answer that makes the window ask for the password and send again."""
        answer = response.json()
        self.assertEqual((response.status_code, answer.get('confirm_password', {}).get('title')), (
            400 if response.status_code == 400 else 403, get_strings()[f'{about}_title']), answer)

    def shown(self, html):
        return {device.pk for device in LinkedDevice.objects.all() if f'data-dlux-linked-device="{device.pk}"' in html}


class WhoMayTests(LinksCase):
    def test_only_a_superuser(self):
        self.device_of()
        staff = User.objects.create_user('staff', password=PASSWORD, is_staff=True)
        staff.user_permissions.set(Permission.objects.filter(content_type__app_label='dlux'))
        self.client.force_login(staff)
        for name, args in (
            ('manage_links', ()), ('client_app_add', ()), ('client_app_edit', (self.app.pk,)), ('client_app_delete', (self.app.pk,)),
            ('client_app_sign_out', (self.app.pk,)),
        ):
            url = reverse(name, args=args)
            with self.subTest(url):
                self.assertEqual(self.client.get(url, headers=AJAX).status_code, 403)
                self.assertIn(self.client.post(url, self.values(), headers=AJAX).status_code, (403, 405))
        self.assertEqual((ClientApp.objects.count(), LinkedDevice.objects.count()), (1, 1))
        self.client.logout()
        self.assertEqual(self.client.get(reverse('manage_links')).status_code, 302)

    def test_an_app_cannot_reach_it_even_for_a_superuser(self):
        device, raw = self.device_of(self.admin)
        for name, args in (
            ('manage_links', ()), ('client_app_add', ()), ('linked_device_sign_out', (device.pk,)), ('linked_device_rename', (device.pk,)),
        ):
            self.assertRefused(self.call(raw, reverse(name, args=args)), 403, 'forbidden')

    def test_a_save_needs_the_csrf_token(self):
        device, _raw = self.device_of(self.admin)
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(self.admin)
        for name, args in (
            ('client_app_add', ()), ('client_app_edit', (self.app.pk,)), ('client_app_delete', (self.app.pk,)),
            ('client_app_sign_out', (self.app.pk,)), ('linked_device_sign_out', (device.pk,)), ('linked_device_rename', (device.pk,)),
            ('control_panel_connect', ()), ('control_panel_cancel', ()),
        ):
            with self.subTest(name):
                self.assertEqual(browser.post(reverse(name, args=args), self.values(), headers=AJAX).status_code, 403)
        self.assertEqual((ClientApp.objects.count(), LinkedDevice.objects.count()), (1, 1))

    def test_in_the_address_bar_it_opens_options_with_the_window(self):
        for query, fragment in (
            ('', '#dlux-links'), ('?part=panel', '#dlux-links-panel'), ('?part=add', '#dlux-links-add'),
            ('?part=devices&app=1', '#dlux-links'), ('?part="><x', '#dlux-links'),
        ):
            response = self.client.get(reverse('manage_links') + query)
            self.assertEqual(response['Location'], reverse('options_view') + fragment)


class AppTests(LinksCase):
    def test_the_list(self):
        self.device_of()
        html = self.html()
        self.assertIn('Phone &lt;b&gt;', html)
        self.assertIn(APP_ID, html)
        self.assertIn(f'?part=devices&amp;app={self.app.pk}', html)
        self.assertNotIn('part=panel', html)
        self.assertNotIn(get_strings()['links_app_off'], html)
        ClientApp.objects.update(is_active=False)
        self.assertIn(get_strings()['links_app_off'], self.html())

    def test_linking_one(self):
        response = self.post('client_app_add', data=self.values(abilities=['shop.people_read', 'shop.own_note']))
        self.assertEqual(response.json()['show_url'], reverse('manage_links'))
        app = ClientApp.objects.get(name='Field app')
        self.assertEqual((app.app_id, app.idle_days, app.is_active, app.created_by), ('com.example.field', 30, True, self.admin))
        self.assertEqual(app.abilities, ['shop.people_read', 'shop.own_note'])
        entry = ActivityLog.objects.get(action='APP_PERMISSIONS')
        self.assertEqual((entry.user, entry.category), (self.admin, 'audit'))
        self.assertEqual(entry.details['added'], ['shop.own_note', 'shop.people_read'])

    def test_linking_asks_for_the_password_every_time(self):
        for password in ('', 'wrong-pass'):
            self.assertAsks(self.post('client_app_add', data=self.values(current_password=password)), 'links_password')
        self.assertEqual(ClientApp.objects.count(), 1)
        self.assertTrue(self.post('client_app_add', data=self.values()).json()['success'])

    def test_an_account_without_a_password_cannot_link_or_give_more(self):
        self.admin.set_unusable_password()
        self.admin.save()
        self.client.force_login(self.admin)
        for name, args, values in (
            ('client_app_add', [], self.values(abilities=['shop.people_write'])),
            ('client_app_edit', [self.app.pk], self.values(app_id=self.app.app_id, name='Phone', abilities=['shop.people_write'])),
        ):
            for password in ('', PASSWORD):
                with self.subTest(name, password=password):
                    response = self.post(name, args, {**values, 'current_password': password})
                    self.assertAsks(response, 'links_password')
        self.assertEqual([(app.pk, app.abilities) for app in ClientApp.objects.all()], [(self.app.pk, [])])
        # What ends something stays possible, for a lost phone.
        self.assertTrue(self.post('client_app_sign_out', [self.app.pk]).json()['success'])

    def test_giving_more_asks_and_taking_away_does_not(self):
        values = {**self.values(app_id=APP_ID), 'current_password': ''}
        more = {**values, 'abilities': ['shop.people_read']}
        self.assertAsks(self.post('client_app_edit', [self.app.pk], more), 'links_password')
        self.app.refresh_from_db()
        self.assertEqual((self.app.abilities, self.app.name), ([], 'Phone <b>'))
        self.assertTrue(self.post('client_app_edit', [self.app.pk], {**more, 'current_password': PASSWORD}).json()['success'])
        for change in (more, values, {**values, 'name': 'New name'}, {k: v for k, v in values.items() if k != 'is_active'}):
            self.assertTrue(self.post('client_app_edit', [self.app.pk], change).json()['success'], change)
        self.app.refresh_from_db()
        self.assertEqual((self.app.abilities, self.app.is_active), ([], False))

    def test_a_wrong_form_is_shown_before_the_password_is_asked(self):
        response = self.post('client_app_add', data=self.values(name='', current_password=''))
        self.assertEqual(response.status_code, 400)
        self.assertIn('invalid-feedback', response.json()['html'])

    def test_what_is_refused(self):
        for name, value in (
            ('name', ''), ('name', self.app.name), ('app_id', ''), ('app_id', APP_ID), ('app_id', 'phone'), ('app_id', 'com.example/x'),
            ('idle_days', '0'), ('idle_days', '366'), ('idle_days', ''), ('abilities', 'shop.gone'), ('abilities', 'x'),
        ):
            with self.subTest(name=name, value=value):
                response = self.post('client_app_add', data=self.values(**{name: value}))
                self.assertEqual(response.status_code, 400)
                self.assertIn('invalid-feedback', response.json()['html'])
        self.assertEqual(ClientApp.objects.count(), 1)

    def test_the_form_says_what_an_ability_takes(self):
        ClientApp.objects.update(abilities=['shop.people_read', 'shop.gone'])
        html = self.html('client_app_edit', [self.app.pk])
        self.assertIn('value="shop.people_read" id="ability-1" checked', html)
        self.assertIn('auth.view_user, auth.change_user', html)
        self.assertEqual(html.count(get_strings()['links_ability_writes']), 2)
        # The app had it, and no release of the project declares it now: it stays until it is unticked.
        self.assertIn('value="shop.gone" id="ability-gone-1" checked', html)
        self.post('client_app_edit', [self.app.pk], self.values(app_id=APP_ID, abilities=['shop.people_read', 'shop.gone']))
        self.app.refresh_from_db()
        self.assertEqual(self.app.abilities, ['shop.people_read', 'shop.gone'])
        self.post('client_app_edit', [self.app.pk], self.values(app_id=APP_ID, abilities=['shop.people_read']))
        self.assertNotIn('shop.gone', self.html('client_app_edit', [self.app.pk]))

    def test_another_id_is_another_app(self):
        change = {**self.values(app_id='com.example.other'), 'current_password': ''}
        self.assertAsks(self.post('client_app_edit', [self.app.pk], change), 'links_password')
        self.app.refresh_from_db()
        self.assertEqual(self.app.app_id, APP_ID)

    def test_the_app_id_is_fixed_while_a_device_is_linked(self):
        self.assertTrue(self.post('client_app_edit', [self.app.pk], self.values(app_id='com.example.renamed')).json()['success'])
        self.app.refresh_from_db()
        self.assertEqual(self.app.app_id, 'com.example.renamed')
        self.device_of()
        self.assertIn(get_strings()['links_app_id_fixed'], self.html('client_app_edit', [self.app.pk]))
        self.post('client_app_edit', [self.app.pk], self.values(app_id='com.example.again'))
        self.app.refresh_from_db()
        self.assertEqual(self.app.app_id, 'com.example.renamed')

    def test_a_shorter_time_without_use_counts_at_once(self):
        device, _raw = self.device_of()
        self.post('client_app_edit', [self.app.pk], self.values(app_id=APP_ID, idle_days='5'))
        device.refresh_from_db()
        self.assertEqual(device.expires_at, device.last_used_at + timedelta(days=5))

    def test_people_signed_in_are_told_of_what_was_added_only(self):
        self.device_of()
        told = DluxNotification.objects.filter(action='account_app_more')
        for chosen, count in ((['shop.people_read'], 1), (['shop.people_read'], 1), ([], 1)):
            with self.subTest(chosen=chosen), self.captureOnCommitCallbacks(execute=True):
                self.assertTrue(self.post(
                    'client_app_edit', [self.app.pk], self.values(app_id=APP_ID, abilities=chosen)).json()['success'])
            self.assertEqual(told.count(), count)
        self.assertEqual(list(told.get().states.values_list('user', flat=True)), [self.user.pk])

    def test_switching_it_off_pauses_it(self):
        _device, raw = self.device_of()
        values = self.values(app_id=APP_ID)
        off = {name: value for name, value in values.items() if name != 'is_active'}
        for posted, answer in ((off, 'app_off'), (values, True)):
            self.assertTrue(self.post('client_app_edit', [self.app.pk], posted).json()['success'])
            self.assertEqual(self.works(raw), answer)

    def test_unlinking_asks_first_and_erases(self):
        _device, raw = self.device_of()
        html = self.html('client_app_delete', [self.app.pk])
        self.assertIn('Phone &lt;b&gt;', html)
        self.assertIn('signed out: 1.', html)
        self.assertTrue(ClientApp.objects.exists())
        self.typed(minutes=11)
        self.assertAsks(self.post('client_app_delete', [self.app.pk]), 'links_end_password')
        self.assertTrue(self.post('client_app_delete', [self.app.pk], {'current_password': PASSWORD}).json()['success'])
        self.assertFalse(ClientApp.objects.exists() or LinkedDevice.objects.exists())
        self.assertEqual(self.works(raw), 'signed_out')
        entry = ActivityLog.objects.get(action='APP_SIGN_OUT')
        self.assertEqual((entry.category, entry.details['app'], entry.details['count']), ('audit', self.app.name, 1))

    def test_every_app_that_is_linked_is_in_the_audit_log(self):
        self.assertTrue(self.post('client_app_add', data=self.values()).json()['success'])
        entry = ActivityLog.objects.get(action='APP_PERMISSIONS')
        self.assertEqual((entry.category, entry.details['added']), ('audit', []))

    def test_a_wrong_app_id_is_said_once_and_read_out(self):
        for app_id in ('phone', '', 'Com.Example.X'):
            html = self.post('client_app_add', data=self.values(app_id=app_id)).json()['html']
            self.assertEqual(html.count('invalid-feedback'), 1, app_id)
            for described in re.findall(r'aria-describedby="([^"]+)"', html):
                for target in described.split():
                    self.assertIn(f'id="{target}"', html)


class AskedToBeLinkedTests(LinksCase):
    """A superuser opened the site with an app nobody has linked."""

    def setUp(self):
        super().setUp()
        self.keep(app_id='com.example.new', asked=['shop.people_read'], at=time.time())

    def keep(self, **kept):
        session = self.client.session
        session['dlux_app_to_link'] = kept
        session.save()

    def test_the_form_is_filled_and_nothing_is_ticked(self):
        for html in (self.html(part='add'), self.html('client_app_add')):
            self.assertIn('value="com.example.new"', html)
            self.assertIn('data-dlux-app-that-asked', html)
            self.assertEqual(html.count(get_strings()['links_ability_asked']), 1)
            self.assertNotIn('" checked aria', html)
            self.assertNotIn('data-dlux-refused', html)

    def test_it_is_used_once(self):
        self.assertTrue(self.post('client_app_add', data=self.values(app_id='com.example.new')).json()['success'])
        self.assertNotIn('data-dlux-app-that-asked', self.html('client_app_add'))

    def test_it_does_not_wait_for_ever(self):
        for kept in ({'app_id': 'com.example.new', 'at': time.time() - 601}, {'app_id': 'com.example.new', 'at': time.time() + 60}, {}):
            self.keep(**kept)
            self.assertNotIn('com.example.new', self.html('client_app_add'))


class DevicesOfAnAppTests(LinksCase):
    def test_the_list(self):
        mine, _raw = self.device_of(device_model='Pixel 9', device_system='Android 16', app_version='2.1')
        locked, _raw = self.device_of(self.admin)
        linked_devices.must_sign_in_again(user=self.admin)
        desk = ClientApp.objects.create(name='Desk', app_id='com.example.desk')
        other, _raw = self.sign_in(app=desk)
        html = self.html(part='devices', app=self.app.pk)
        self.assertEqual(self.shown(html), {mine.pk, locked.pk})
        for text in ('Pixel &lt;i&gt;', 'Pixel 9', 'Android 16', '2.1'):
            self.assertIn(text, html)
        self.assertEqual(html.count(get_strings()['linked_device_again']), 1)
        self.assertNotIn(mine.token_hash, html)
        for app in (9999, 'x', '-1', ''):
            self.html(part='devices', app=app, status=404)

    def many(self, count):
        LinkedDevice.objects.bulk_create(LinkedDevice(
            app=self.app, user=self.user, device_uid=str(number), name=str(number), token_hash=str(number),
            expires_at=timezone.now() + timedelta(days=1)) for number in range(count))

    def test_a_long_list_has_pages(self):
        self.many(30)
        self.assertEqual(len(self.shown(self.html(part='devices', app=self.app.pk))), 25)
        second = self.html(part='devices', page=2, app=self.app.pk)
        self.assertEqual(len(self.shown(second)), 5)
        self.assertIn('part=devices&amp;app=', second)
        self.assertEqual(len(self.shown(self.html(part='devices', page='nonsense', app=self.app.pk))), 25)

    def test_signing_one_out_goes_back_to_its_page(self):
        self.many(27)
        devices = LinkedDevice.objects.order_by('pk')
        second = self.html(part='devices', page=2, app=self.app.pk)
        self.assertIn(f"{reverse('linked_device_sign_out', args=[devices[0].pk])}?from=links&amp;page=2", second)
        answer = self.post('linked_device_sign_out', [devices[0].pk], query='?from=links&page=2').json()
        self.assertEqual(answer['show_url'], f"{reverse('manage_links')}?part=devices&app={self.app.pk}&page=2")

    def test_one_that_is_gone_already(self):
        device, _raw = self.device_of()
        linked_devices.sign_out([device])
        self.assertIn(get_strings()['linked_device_gone'], self.html('linked_device_sign_out', [device.pk]))
        self.assertEqual(self.post('linked_device_sign_out', [device.pk], query='?from=links').json()['show_url'], reverse('manage_links'))

    def test_signing_one_out_goes_back_to_the_list(self):
        device, raw = self.device_of()
        _other, stays = self.device_of()
        self.assertIn('Pixel &lt;i&gt; of sara', self.html('linked_device_sign_out', [device.pk]))
        self.assertIs(self.works(raw), True)
        answer = self.post('linked_device_sign_out', [device.pk], query='?from=links').json()
        self.assertEqual(answer['show_url'], f"{reverse('manage_links')}?part=devices&app={self.app.pk}")
        self.assertEqual((self.works(raw), self.works(stays)), ('signed_out', True))
        entry = ActivityLog.objects.get(action='APP_SIGN_OUT')
        self.assertEqual((entry.user, entry.object_id, entry.details['device']), (self.admin, self.user.pk, 'Pixel <i>'))

    def test_everyone(self):
        raws = [self.device_of()[1], self.device_of(self.admin)[1]]
        desk = ClientApp.objects.create(name='Desk', app_id='com.example.desk')
        _device, stays = self.sign_in(app=desk)
        self.assertIn('signed out: 2.', self.html('client_app_sign_out', [self.app.pk]))
        self.typed(minutes=11)
        self.assertAsks(self.post('client_app_sign_out', [self.app.pk]), 'links_end_password')
        self.assertTrue(self.post('client_app_sign_out', [self.app.pk], {'current_password': PASSWORD}).json()['success'])
        self.assertEqual([self.works(raw) for raw in raws], ['signed_out'] * 2)
        self.assertIs(self.works(stays), True)
        self.assertEqual(ActivityLog.objects.get(action='APP_SIGN_OUT').details['count'], 2)


class ProfileTests(LinksCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        self.typed(user=self.user)

    def profile(self):
        return self.client.get(profile_address('devices')).content.decode()

    def test_people_see_their_own(self):
        self.assertIn(get_strings()['linked_devices_empty'], self.profile())
        mine, _raw = self.device_of()
        self.device_of(self.admin)
        page = self.profile()
        self.assertEqual(self.shown(page), {mine.pk})
        self.assertIn(get_strings()['linked_device_used_now'], page)
        LinkedDevice.objects.update(last_used_at=timezone.now() - timedelta(hours=3, minutes=5))
        self.assertIn('Used 3\xa0hours,\xa05\xa0minutes ago', self.profile())
        for name in ('linked_device_sign_out', 'linked_device_rename'):
            self.assertIn(reverse(name, args=[mine.pk]), page)
        self.assertIn(get_strings()['linked_devices_browsers'], page)

    def test_a_site_without_apps_says_nothing_about_devices(self):
        self.app.delete()
        page = self.profile()
        for key in ('linked_devices_title', 'linked_devices_browsers'):
            self.assertNotIn(get_strings()[key], page)
        self.assertIn(get_strings()['signed_in_devices'], page)

    def test_the_list_of_browsers_can_be_off(self):
        from django.test import override_settings

        with override_settings(DLUX_CONFIG={'is_configured': True, 'profile_config': {'show_session_device_cards': False}}):
            page = self.profile()
            self.assertIn(get_strings()['linked_devices_title'], page)
            for key in ('linked_devices_browsers', 'trust_this_device'):
                self.assertNotIn(f">{get_strings()[key]}<", page)
            self.assertNotIn('profile-session-trust-form', page)
            # Nor does a text send people to a list that is not there.
            device, _raw = self.device_of()
            self.assertNotIn(get_strings()['signed_in_devices_desc'], page)
            self.assertNotIn(get_strings()['linked_device_browser_too'], self.html('linked_device_sign_out', [device.pk]))
        self.assertIn(get_strings()['linked_device_browser_too'], self.html('linked_device_sign_out', [device.pk]))

    def test_signing_out(self):
        device, raw = self.device_of()
        admins, admin_raw = self.device_of(self.admin)
        self.assertEqual(self.post('linked_device_sign_out', [admins.pk]).status_code, 403)
        self.assertIn('Pixel &lt;i&gt;?', self.html('linked_device_sign_out', [device.pk]))
        self.assertIs(self.works(raw), True)
        answer = self.post('linked_device_sign_out', [device.pk]).json()
        self.assertTrue(answer['refresh_parent'] and answer['close_modal'])
        self.assertEqual((self.works(raw), self.works(admin_raw)), ('signed_out', True))
        self.assertEqual(ActivityLog.objects.get(action='APP_SIGN_OUT').user, self.user)
        # Pressed once more in another window: it is signed out, as asked.
        self.assertTrue(self.post('linked_device_sign_out', [device.pk]).json()['close_modal'])

    def test_an_old_session_types_the_password(self):
        device, raw = self.device_of()
        self.typed(minutes=11, user=self.user)
        self.assertAsks(self.post('linked_device_sign_out', [device.pk]), 'links_end_password')
        self.assertIs(self.works(raw), True)
        self.assertTrue(self.post('linked_device_sign_out', [device.pk], {'current_password': PASSWORD}).json()['success'])

    def test_an_account_without_a_password_is_not_asked(self):
        self.user.set_unusable_password()
        self.user.save()
        device, raw = self.device_of()
        self.client.force_login(self.user)
        self.assertTrue(self.post('linked_device_sign_out', [device.pk]).json()['success'])
        self.assertEqual(self.works(raw), 'signed_out')

    def test_renaming(self):
        device, _raw = self.device_of()
        self.device_of(device_name='Tablet')
        self.assertIn('Pixel &lt;i&gt;', self.html('linked_device_rename', [device.pk]))
        for wrong in ('', '  ', 'tablet', 'x' * 81):
            response = self.post('linked_device_rename', [device.pk], {'name': wrong})
            self.assertEqual(response.status_code, 400, wrong)
            self.assertIn('invalid-feedback', response.json()['html'])
        self.assertTrue(self.post('linked_device_rename', [device.pk], {'name': ' Work\tphone '}).json()['refresh_parent'])
        device.refresh_from_db()
        self.assertEqual(device.name, 'Work phone')
        self.client.force_login(self.admin)
        self.assertEqual(self.post('linked_device_rename', [device.pk], {'name': 'Mine now'}).status_code, 404)


class PersonsRecordTests(LinksCase):
    """Whoever manages an account can sign its devices out, for a lost phone."""

    def record(self, user=None):
        return self.html('user_detail_modal', [(user or self.user).pk])

    def test_a_superuser(self):
        self.assertNotIn(get_strings()['linked_devices_title'], self.record())
        device, raw = self.device_of()
        html = self.record()
        self.assertEqual(self.shown(html), {device.pk})
        self.assertIn(reverse('linked_device_sign_out', args=[device.pk]) + '?from=user', html)
        self.assertNotIn(reverse('linked_device_rename', args=[device.pk]), html)
        answer = self.post('linked_device_sign_out', [device.pk], query='?from=user').json()
        self.assertEqual(answer['show_url'], reverse('user_detail_modal', args=[self.user.pk]))
        self.assertEqual(self.works(raw), 'signed_out')

    def test_only_who_may_change_the_account(self):
        device, raw = self.device_of()
        other = User.objects.create_user('omar', 'omar@example.org', PASSWORD, is_staff=True)
        self.client.force_login(other)
        self.typed(user=other)
        self.assertEqual(self.post('linked_device_sign_out', [device.pk]).status_code, 403)
        self.may('auth.view_user', user=other)
        self.assertEqual(self.post('linked_device_sign_out', [device.pk]).status_code, 403)
        admins, admin_raw = self.device_of(self.admin)
        self.may('auth.change_user', user=other)
        self.assertEqual(self.post('linked_device_sign_out', [admins.pk]).status_code, 403)
        self.assertIs(self.works(admin_raw), True)
        self.assertIs(self.works(raw), True)
        self.assertEqual(self.shown(self.record()), {device.pk})
        self.assertTrue(self.post('linked_device_sign_out', [device.pk], query='?from=user').json()['success'])
        self.assertEqual(self.works(raw), 'signed_out')

    def test_somebody_who_only_looks_sees_no_button(self):
        device, _raw = self.device_of()
        other = User.objects.create_user('omar', 'omar@example.org', PASSWORD, is_staff=True)
        self.may('auth.view_user', 'dlux.manage_staff', user=other)
        self.client.force_login(other)
        html = self.record()
        self.assertEqual(self.shown(html), {device.pk})
        self.assertNotIn(reverse('linked_device_sign_out', args=[device.pk]), html)
