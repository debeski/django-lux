"""How long a device stays signed in, every way that ends, and what a restore does."""

import tempfile
from datetime import timedelta
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group, update_last_login
from django.db import connection
from django.db.models import Value
from django.db.models.signals import post_delete
from django.test import override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from dlux.auth import link_codes, linked_devices
from dlux.auth.linked_devices import APP_OFF, SIGN_IN_AGAIN, SIGNED_OUT, digest
from dlux.backup import run_system_backup, run_system_restore
from dlux.backup.chain import open_chain_head
from dlux.backup.config import get_system_backup_models
from dlux.backup.dispatch import incremental_backup_row
from dlux.models import (
    ActivityLog, ClientApp, ClientGrant, DluxNotification, LinkedDevice, SignedOutToken, SystemBackup, SystemRestore,
    SystemSettings,
)
from dlux.models.client_apps import _StoredDigest
from dlux.tests.client_app_case import ClientAppCase, User
from dlux.tests.document_files_app.models import PushAddress, PushTopic


class DeviceCase(ClientAppCase):
    def setUp(self):
        super().setUp()
        self.device, self.raw = self.sign_in(device_id='phone-0001', device_name='iPhone')

    def assertErased(self, raw):
        """Ended on purpose: the app erases its copy, however late it asks."""
        self.assertEqual(self.works(raw), SIGNED_OUT)
        response = self.call(raw, reverse('client_account'))
        self.assertRefused(response, 401, 'signed_out')
        self.assertEqual(response['WWW-Authenticate'], 'Bearer error="invalid_token"')

    def assertLocked(self, raw=None):
        self.assertEqual(self.works(raw or self.raw), SIGN_IN_AGAIN)
        self.assertTrue(LinkedDevice.objects.filter(pk=self.device.pk).exists())
        self.assertFalse(SignedOutToken.objects.exists())

    def fresh(self):
        self.device.refresh_from_db()
        return self.device


class LengthTests(DeviceCase):
    def at(self, **later):
        return patch('django.utils.timezone.now', return_value=self.start + timedelta(**later))

    def setUp(self):
        super().setUp()
        self.start = self.device.signed_in_at

    def test_use_moves_the_end_and_a_year_is_the_most(self):
        self.assertEqual(self.device.expires_at, self.start + timedelta(days=90))
        for day in (80, 160, 240, 320):
            with self.at(days=day):
                self.assertIs(self.works(self.raw), True, day)
        self.assertEqual(self.fresh().expires_at, self.start + timedelta(days=365))
        with self.at(days=364, hours=23):
            self.assertIs(self.works(self.raw), True)
        with self.at(days=365):
            self.assertLocked()

    def test_too_long_without_use(self):
        with self.at(days=89, hours=23):
            self.assertIs(self.works(self.raw), True)
        with self.at(days=180):
            self.assertLocked()

    def test_the_last_use_is_written_now_and_then(self):
        for minutes, written in ((4, 0), (6, 6), (10, 6), (12, 12)):
            with self.at(minutes=minutes):
                self.works(self.raw)
            self.assertEqual(self.fresh().last_used_at, self.start + timedelta(minutes=written), minutes)

    def test_the_answer_names_the_end_as_it_is_now(self):
        with self.at(days=10):
            answer = self.call(self.raw, reverse('client_account')).json()
        self.assertEqual(answer['expires_at'][:10], (self.start + timedelta(days=100)).date().isoformat())

    def test_a_request_under_way_cannot_bring_an_ended_sign_in_back(self):
        old = LinkedDevice.objects.select_related('app').get(pk=self.device.pk)
        linked_devices.must_sign_in_again(user=self.user)
        with self.at(minutes=10):
            linked_devices.was_used(old)
            self.assertLocked()
        # The same device signed in again: the old copy of the row moves nothing either.
        self.sign_in(device_id='phone-0001')
        end = self.fresh().expires_at
        with self.at(days=1):
            linked_devices.was_used(old)
        self.assertEqual(self.fresh().expires_at, end)

    def use_while(self, happens):
        """A request writes the last use, ten minutes after the sign-in; ``happens`` right before that."""
        real = linked_devices._until

        def until(*args):
            happens()
            return real(*args)

        LinkedDevice.objects.update(last_used_at=self.start - timedelta(minutes=10))
        device = LinkedDevice.objects.select_related('app').get(pk=self.device.pk)
        with patch.object(linked_devices, '_until', until):
            linked_devices.was_used(device)

    def test_a_sign_in_that_ends_while_its_last_use_is_written_stays_ended(self):
        self.use_while(lambda: linked_devices.must_sign_in_again(user=self.user))
        self.assertLocked()

    def test_fewer_days_while_a_last_use_is_written(self):
        def fewer():
            app = ClientApp.objects.get(pk=self.app.pk)
            app.idle_days = 7
            app.save()
            linked_devices.days_changed(app)

        self.use_while(fewer)
        self.assertLessEqual(self.fresh().expires_at, self.start + timedelta(days=7))

    def test_the_last_use_is_written_when_nothing_happens(self):
        self.use_while(lambda: None)
        self.assertGreaterEqual(self.fresh().last_used_at, self.start)
        self.assertGreater(self.device.expires_at, self.start + timedelta(days=90))

    def test_another_number_of_days(self):
        self.app.idle_days = 7
        self.app.save()
        linked_devices.days_changed(self.app)
        self.assertEqual(self.fresh().expires_at, self.start + timedelta(days=7))
        # A longer one begins with the next use, and never opens a sign-in that ended.
        self.app.idle_days = 365
        self.app.save()
        linked_devices.days_changed(self.app)
        self.assertEqual(self.fresh().expires_at, self.start + timedelta(days=7))
        with self.at(days=6):
            self.assertIs(self.works(self.raw), True)
        self.assertEqual(self.fresh().expires_at, self.start + timedelta(days=365))

    def test_a_shorter_number_leaves_a_locked_device_alone(self):
        linked_devices.must_sign_in_again(user=self.user)
        end = self.fresh().expires_at
        ClientApp.objects.update(idle_days=30)
        self.app.refresh_from_db()
        linked_devices.days_changed(self.app)
        self.assertEqual(self.fresh().expires_at, end)


class NameAndLimitTests(DeviceCase):
    def test_a_taken_name_gets_a_number(self):
        names = [self.sign_in(device_name=name)[0].name for name in ('iphone', 'iPhone', 'Tablet', '')]
        self.assertEqual(names, ['iphone 2', 'iPhone 3', 'Tablet', 'Phone'])
        self.assertEqual(self.sign_in(device_model='Pixel 9')[0].name, 'Pixel 9')
        long = 'x' * 80
        self.assertEqual([len(self.sign_in(device_name=long)[0].name) for _ in range(2)], [80, 77])
        # Another person, and another app, has names of its own.
        other = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        self.assertEqual(self.sign_in(other, device_name='iPhone')[0].name, 'iPhone')
        desk = ClientApp.objects.create(name='Desk', app_id='com.example.desk')
        self.assertEqual(self.sign_in(app=desk, device_name='iPhone')[0].name, 'iPhone')

    def test_an_app_that_names_no_device_has_a_new_one_each_time(self):
        self.sign_in()
        self.sign_in()
        self.assertEqual(LinkedDevice.objects.count(), 3)

    def test_what_a_device_says_about_itself_is_cleaned(self):
        device, _ = self.sign_in(device_name=' My\n\u202ephone\x00 ', device_model='m' * 200, app_version='\t2.0')
        self.assertEqual((device.name, device.model, device.app_version), ('My phone', 'm' * 80, '2.0'))

    def test_the_least_recently_used_goes_without_an_order_to_erase(self):
        LinkedDevice.objects.update(last_used_at=timezone.now() - timedelta(days=3))
        with patch.object(linked_devices, 'DEVICES_PER_APP', 3):
            for _ in range(3):
                self.sign_in()
        self.assertEqual(LinkedDevice.objects.count(), 3)
        self.assertFalse(LinkedDevice.objects.filter(pk=self.device.pk).exists())
        self.assertEqual(self.works(self.raw), SIGN_IN_AGAIN)

    def test_the_same_device_again_makes_no_room(self):
        with patch.object(linked_devices, 'DEVICES_PER_APP', 1):
            again, _ = self.sign_in(device_id='phone-0001')
        self.assertEqual(again.pk, self.device.pk)

    def test_another_device_signs_in_while_room_is_made(self):
        """Its row is there right after the devices were read, and there is room for all three."""
        other = []

        def right_after(execute, sql, *args):
            answer = execute(sql, *args)
            if sql.startswith('SELECT') and 'ORDER BY COALESCE' in sql and not other:
                other.append(None)
                other[0] = self.sign_in(device_id='laptop-0001')[1]
            return answer

        with connection.execute_wrapper(right_after):
            _, mine = self.sign_in(device_id='tablet-0001')
        self.assertEqual([self.works(raw) for raw in (self.raw, other[0], mine)], [True] * 3)

    def test_the_same_new_device_with_two_codes_needs_room_once(self):
        _, second = self.sign_in(device_id='laptop-0001')
        real, first = linked_devices._make_room, []

        def make_room(*args):
            if not first:
                first.append(None)
                first[0] = self.sign_in(device_id='tablet-0001')[1]
            real(*args)

        with patch.object(linked_devices, 'DEVICES_PER_APP', 2), patch.object(linked_devices, '_make_room', make_room):
            _, mine = self.sign_in(device_id='tablet-0001')
        self.assertEqual([self.works(raw) for raw in (second, mine)], [True] * 2)

    def test_the_one_that_has_to_go_signs_in_again_first(self):
        real, again = linked_devices.forget, []

        def forget(device):
            again.append(self.sign_in(device_id=device.device_uid)[1])
            real(device)

        with patch.object(linked_devices, 'DEVICES_PER_APP', 1), patch.object(linked_devices, 'forget', forget):
            _, mine = self.sign_in(device_id='tablet-0001')
        self.assertEqual([self.works(raw) for raw in (*again, mine)], [True] * 2)


class SignedOutTests(DeviceCase):
    """Somebody ended it on purpose."""

    def test_by_hand(self):
        other, stays = self.sign_in()
        self.assertEqual(linked_devices.sign_out([self.device]), 1)
        self.assertErased(self.raw)
        self.assertIs(self.works(stays), True)
        self.assertEqual(list(LinkedDevice.objects.all()), [other])

    def test_everyone_of_a_person_or_an_app(self):
        other = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        _, theirs = self.sign_in(other)
        self.approve()
        self.assertEqual(linked_devices.sign_out_everyone(user=self.user), 1)
        self.assertErased(self.raw)
        self.assertFalse(ClientGrant.objects.exists())
        self.assertIs(self.works(theirs), True)
        self.assertEqual(linked_devices.sign_out_everyone(app=self.app), 1)
        self.assertErased(theirs)

    def test_the_account_or_the_app_is_deleted(self):
        other = User.objects.create_user('omar', 'omar@example.org', 'testpass123')
        _, theirs = self.sign_in(other)
        other.delete()
        self.assertErased(theirs)
        self.app.delete()
        self.assertErased(self.raw)

    def test_it_signs_in_again_while_its_account_is_deleted(self):
        again = []

        def right_after(execute, sql, *args):
            answer = execute(sql, *args)
            if sql.startswith('SELECT') and 'FROM "dlux_linkeddevice"' in sql and not again:
                again.append(None)
                again[0] = self.sign_in(device_id='phone-0001')[1]
            return answer

        with connection.execute_wrapper(right_after):
            self.user.delete()
        self.assertErased(again[0])

    @skipUnlessDBFeature('has_select_for_update')
    def test_a_code_used_at_this_moment_is_not_deleted_for_a_new_one(self):
        """Its row is locked and looked at again, or its second use would no longer end the sign-in."""
        with CaptureQueriesContext(connection) as queries:
            self.approve()
            link_codes.make(self.user)
        reads = [query['sql'] for query in queries if 'dlux_clientgrant' in query['sql'] and '"used_at" IS NULL' in query['sql']
                 or '"approved_at" IS NULL' in query['sql']]
        self.assertGreaterEqual(len(reads), 2)
        for sql in reads:
            self.assertIn('FOR UPDATE', sql)

    def test_the_account_is_switched_off(self):
        code, _ = self.approve()
        self.user.is_active = False
        self.user.save()
        self.assertErased(self.raw)
        self.assertEqual(self.exchange(code).status_code, 400)
        entry = ActivityLog.objects.get(action='APP_SIGN_OUT')
        self.assertEqual((entry.object_id, entry.details['count']), (self.user.pk, 1))
        self.user.save()
        self.assertEqual(ActivityLog.objects.filter(action='APP_SIGN_OUT').count(), 1)

    def test_an_older_copy_of_the_account_saves_something_else(self):
        older = User.objects.get(pk=self.user.pk)
        older.is_active = False
        older.save(update_fields=['last_login'])
        self.assertIs(self.works(self.raw), True)

    def test_it_signed_in_again_after_the_list_was_read(self):
        listed = list(LinkedDevice.objects.all())
        _same, raw = self.sign_in(device_id=self.device.device_uid)
        self.assertEqual(linked_devices.sign_out(listed), 1)
        self.assertErased(raw)
        self.assertFalse(LinkedDevice.objects.exists())

    def test_it_signs_in_again_while_it_is_signed_out(self):
        rows, late = linked_devices._delete, []

        def meanwhile(device):
            late.append(self.sign_in(device_id=self.device.device_uid)[1])
            return rows(device)

        with patch.object(linked_devices, '_delete', meanwhile):
            linked_devices.sign_out([self.device])
        # A new sign-in after the sign-out: it works and is in the list.
        self.assertErased(self.raw)
        self.assertIs(self.works(late[0]), True)
        self.assertEqual(LinkedDevice.objects.count(), 1)

    def test_switched_off_past_the_signals_is_caught_at_the_next_request(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertErased(self.raw)
        self.assertFalse(LinkedDevice.objects.exists())

    def test_a_locked_device_is_still_erased(self):
        linked_devices.lock_everyone(self.user)
        self.assertLocked()
        linked_devices.sign_out([self.fresh()])
        self.assertErased(self.raw)

    def test_what_hangs_on_the_device_goes_along(self):
        address = PushAddress.objects.create(device=self.device, address='x')
        PushTopic.objects.create(push_address=address, name='news')
        linked_devices.sign_out([self.device])
        self.assertFalse(PushAddress.objects.exists() or PushTopic.objects.exists())

    def test_an_error_in_a_projects_receiver_does_not_keep_it_alive(self):
        def broken(sender, **kwargs):
            raise RuntimeError('project code')

        PushAddress.objects.create(device=self.device, address='x')
        post_delete.connect(broken, sender=PushAddress)
        self.addCleanup(post_delete.disconnect, broken, sender=PushAddress)
        with self.assertLogs('dlux', 'ERROR'):
            linked_devices.sign_out([self.device])
        self.assertErased(self.raw)
        self.assertFalse(LinkedDevice.objects.signed_in().exists())

    def test_the_app_signs_out_itself(self):
        for value in (self.raw, self.raw, 'x', ''):
            response = self.api.post(reverse('client_revoke'), {'token': value})
            self.assertEqual((response.status_code, response.json()), (200, {}))
        self.assertEqual(self.works(self.raw), SIGN_IN_AGAIN)
        self.assertFalse(LinkedDevice.objects.exists() or SignedOutToken.objects.exists())
        self.assertEqual(ActivityLog.objects.filter(action='APP_SIGN_OUT').count(), 1)

    def test_the_app_signs_out_while_it_is_switched_off(self):
        ClientApp.objects.update(is_active=False)
        self.assertEqual(self.api.post(reverse('client_revoke'), {'token': self.raw}).json(), {})
        self.assertFalse(LinkedDevice.objects.exists())


class LockedTests(DeviceCase):
    """The person signs in again, and nothing on the device is lost."""

    def test_a_new_password(self):
        code, _ = self.approve()
        self.user.set_password('another-pass-9')
        self.user.save()
        self.assertLocked()
        self.assertEqual(self.exchange(code).status_code, 400)

    def test_a_password_turned_off(self):
        self.user.set_unusable_password()
        self.user.save()
        self.assertLocked()

    def test_signing_in_again_keeps_the_link(self):
        PushAddress.objects.create(device=self.device, address='x')
        self.user.set_password('another-pass-9')
        self.user.save()
        again, raw = self.sign_in(device_id='phone-0001')
        self.assertEqual((again.pk, again.link_id), (self.device.pk, self.device.link_id))
        self.assertIs(self.works(raw), True)
        self.assertEqual(self.works(self.raw), SIGN_IN_AGAIN)
        self.assertTrue(PushAddress.objects.filter(device=again).exists())

    def test_a_rehash_or_another_change_does_nothing(self):
        code, _ = self.approve()
        with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
            before = self.user.password
            self.assertTrue(self.user.check_password('testpass123'))
            self.assertNotEqual(self.user.password, before)
        self.user.first_name = 'Sara'
        self.user.save()
        self.assertIs(self.works(self.raw), True)
        self.assertEqual(self.exchange(code).status_code, 200)

    def test_a_sign_in_that_ends_during_a_rehash(self):
        """It held its code, so the codes' new mark waited for it."""
        before, late = User.objects.get(pk=self.user.pk), []

        def right_after(execute, sql, *args):
            answer = execute(sql, *args)
            if sql.startswith('UPDATE "dlux_clientgrant"') and not late:
                late.append(self.sign_in(before, device_id='laptop-0001')[1])
            return answer

        with connection.execute_wrapper(right_after), patch(
                'django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
            self.assertTrue(self.user.check_password('testpass123'))
        self.assertIs(self.works(late[0]), True)

    def test_a_password_written_past_the_signals(self):
        hashed = make_password('another-pass-9')
        for change in (
            lambda user: user.save(), lambda user: user.save(update_fields=['password']),
            lambda user: User.objects.filter(pk=user.pk).update(password=hashed),
        ):
            with self.subTest(change):
                user = User.objects.get(pk=self.user.pk)
                user.set_password('testpass123')
                user.save()
                user = User.objects.get(pk=self.user.pk)
                _, raw = self.sign_in(user)
                code, _ = self.approve(user=user)
                self.assertIs(self.works(raw), True)
                user.password = hashed
                change(user)
                self.assertEqual(self.works(raw), SIGN_IN_AGAIN)
                self.assertEqual(self.exchange(code).status_code, 400)
        self.assertFalse(LinkedDevice.objects.signed_in().exists())
        self.assertTrue(LinkedDevice.objects.exists())

    def test_a_second_password_of_one_object_is_never_a_rehash(self):
        def rehashed(user):
            with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
                self.assertTrue(user.check_password('testpass123'))

        def saved(user):
            user.set_password('testpass123')
            user.save()

        for first in (rehashed, saved):
            for second in (make_password(None), make_password('another-pass-9')):
                with self.subTest(first=first.__name__, usable=not second.startswith('!')):
                    saved(User.objects.get(pk=self.user.pk))
                    user = User.objects.get(pk=self.user.pk)
                    first(user)
                    _, raw = self.sign_in(user)
                    self.assertIs(self.works(raw), True)
                    user.password = second
                    user.save(update_fields=['password'])
                    self.assertEqual(self.works(raw), 'invalid_token')

    def test_a_sign_in_with_an_object_loaded_before_the_rehash_keeps_them(self):
        users = [User.objects.get(pk=self.user.pk) for _ in range(2)]
        with patch('django.contrib.auth.hashers.MD5PasswordHasher.must_update', return_value=True):
            hashes = {user.check_password('testpass123') and user.password for user in users}
        self.assertEqual(len(hashes - {False, self.user.password}), 2)
        self.assertIs(self.works(self.raw), True)

    def test_a_password_saved_later_than_it_was_set_is_a_new_one(self):
        def other_field(user):
            user.save(update_fields=['email'])

        for between in (other_field, lambda user: update_last_login(None, user)):
            with self.subTest(between):
                user = User.objects.get(pk=self.user.pk)
                _, raw = self.sign_in(user)
                user.set_password('another-pass-9')
                between(user)
                self.assertIs(self.works(raw), True)
                user.save(update_fields=['password'])
                self.assertEqual(self.works(raw), 'invalid_token')

    def test_a_password_changed_right_after_the_account_was_made(self):
        for number, second in enumerate((make_password(None), make_password('another-pass-9'))):
            with self.subTest(usable=not second.startswith('!')):
                user = User(username=f'omar{number}', email=f'omar{number}@example.org')
                user.set_password('testpass123')
                user.save()
                # The first save leaves this on the object, as a re-hash does.
                self.assertIsNone(vars(user)['_password'])
                _, raw = self.sign_in(user)
                self.assertIs(self.works(raw), True)
                user.password = second
                user.save(update_fields=['password'])
                self.assertEqual(self.works(raw), 'invalid_token')

    def test_an_account_that_never_had_a_password_keeps_them(self):
        self.user.set_unusable_password()
        self.user.save()
        _, self.raw = self.sign_in()
        self.user.first_name = 'Sara'
        self.user.save()
        self.user.set_unusable_password()
        self.user.save(update_fields=['password'])
        self.assertIs(self.works(self.raw), True)

    def test_a_new_role(self):
        for role in ('is_staff', 'is_superuser'):
            with self.subTest(role):
                self.user.refresh_from_db()
                _, self.raw = self.sign_in(device_id='phone-0001')
                setattr(self.user, role, True)
                self.user.save()
                self.assertLocked()
        self.assertEqual(len(self.told('apps_ended')), 2)
        self.assertTrue(ActivityLog.objects.filter(action='APP_LOCK', object_id=self.user.pk).exists())
        # Taking a role away takes the power away too; nothing has to end.
        _, self.raw = self.sign_in()
        self.user.is_superuser = False
        self.user.save()
        self.assertIs(self.works(self.raw), True)

    def test_a_new_role_without_a_device_tells_nothing(self):
        LinkedDevice.objects.all().delete()
        self.user.is_staff = True
        self.user.save()
        self.assertFalse(DluxNotification.objects.filter(action='account_apps_ended').exists())


class AppOffTests(DeviceCase):
    def test_it_pauses_and_goes_on(self):
        for active in (False, True, False):
            ClientApp.objects.update(is_active=active)
            self.assertEqual(self.works(self.raw), True if active else APP_OFF)
        self.assertRefused(self.call(self.raw, reverse('client_account')), 403, 'app_off')
        self.assertFalse(LinkedDevice.objects.signed_in().exists())

    def test_a_reason_to_sign_in_again_comes_first(self):
        ClientApp.objects.update(is_active=False)
        self.user.set_password('another-pass-9')
        self.user.save()
        self.assertLocked()

    def test_signing_out_reaches_a_paused_app(self):
        ClientApp.objects.update(is_active=False)
        linked_devices.sign_out([self.device])
        self.assertErased(self.raw)


class ListTests(DeviceCase):
    def test_signed_in_and_the_badge_agree(self):
        now = timezone.now()
        good = digest(self.user.password)
        for values, problem in (
            ({}, ''), ({'token_hash': None}, SIGN_IN_AGAIN), ({'expires_at': now}, SIGN_IN_AGAIN), ({'password_mark': 'x'}, SIGN_IN_AGAIN),
        ):
            for active in (True, False):
                with self.subTest(values=values, active=active):
                    LinkedDevice.objects.update(**{
                        'token_hash': 'h', 'expires_at': now + timedelta(days=1), 'password_mark': good, **values})
                    ClientApp.objects.update(is_active=active)
                    device = LinkedDevice.objects.select_related('app', 'user').get()
                    expected = problem or ('' if active else APP_OFF)
                    self.assertEqual(linked_devices.state_of(device), expected)
                    self.assertEqual(LinkedDevice.objects.signed_in().exists(), expected == '')

    def test_whoever_must_set_a_new_password_is_sent_nothing(self):
        for preferences, sent in (({'force_password_change': True}, False), ({'force_password_change': False}, True), ({}, True)):
            self.user.profile.preferences = preferences
            self.user.profile.save()
            self.assertEqual(LinkedDevice.objects.signed_in().exists(), sent, preferences)

    def test_postgresql_makes_the_digest_without_an_extension(self):
        sql, _ = _StoredDigest(Value('x')).as_postgresql(
            LinkedDevice.objects.all().query.get_compiler('default'), connection)
        self.assertEqual(sql, "ENCODE(SHA256(CONVERT_TO(%s, 'UTF8')), 'hex')")

    def test_the_rows_are_never_in_the_log(self):
        linked_devices.sign_out([self.device])
        self.approve()
        self.assertFalse(ActivityLog.objects.filter(
            model_key__in=['dlux.linkeddevice', 'dlux.clientgrant', 'dlux.signedouttoken']).exists())
        self.assertNotIn(self.device.password_mark, str(list(ActivityLog.objects.values())))


class BackupTests(DeviceCase):
    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        patched = override_settings(MEDIA_ROOT=media.name)
        patched.enable()
        self.addCleanup(patched.disable)
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        self.address = PushAddress.objects.create(device=self.device, address='x')
        PushTopic.objects.create(push_address=self.address, name='news')

    def back_up(self, **fields):
        backup = SystemBackup.objects.create(requested_by_username='boss', encryption='server_key', **fields)
        run_system_backup(backup.pk)
        backup.refresh_from_db()
        self.assertEqual(backup.status, 'completed', backup.error)
        return backup

    def restore(self, backup):
        row = SystemRestore.objects.create(requested_by_username='boss', backup_file_path=backup.file_path)
        run_system_restore(row.pk)
        row.refresh_from_db()
        self.assertEqual(row.status, 'completed', row.error)

    def test_what_a_backup_holds(self):
        full, portable = get_system_backup_models(), get_system_backup_models(include_system_data=False)
        for model, in_full, in_portable in (
            (ClientApp, True, False), (LinkedDevice, True, False), (PushAddress, True, False), (PushTopic, True, False),
            (ClientGrant, False, False), (SignedOutToken, False, False),
        ):
            with self.subTest(model):
                self.assertEqual((model in full, model in portable), (in_full, in_portable))

    def test_a_restore_locks_every_device_and_changes_the_link(self):
        before = self.device.link_id
        backup = self.back_up()
        self.approve()
        LinkedDevice.objects.update(name='Renamed later')
        later, later_raw = self.sign_in(device_id='phone-0002')
        self.restore(backup)
        self.assertEqual(self.works(self.raw), SIGN_IN_AGAIN)
        device = LinkedDevice.objects.get()
        self.assertEqual((device.pk, device.name), (self.device.pk, 'iPhone'))
        self.assertNotEqual(device.link_id, before)
        self.assertTrue(PushTopic.objects.filter(push_address__device=device).exists())
        self.assertFalse(ClientGrant.objects.exists())
        # Linked after the backup was made: locked too, though the site no longer lists it.
        self.assertEqual(self.works(later_raw), SIGN_IN_AGAIN)

    def increment(self):
        head, reason = open_chain_head()
        self.assertIsNotNone(head, reason)
        row = incremental_backup_row(head, requested_by='boss', trigger='manual')
        run_system_backup(row.pk)
        row.refresh_from_db()
        self.assertEqual((row.status, row.kind), ('completed', 'incremental'), row.error)
        return row

    def test_the_same_device_and_app_under_new_keys_in_an_increment(self):
        self.back_up()
        linked_devices.sign_out([self.device])
        again, _raw = self.sign_in(device_id=self.device.device_uid, device_name='Again')
        self.restore(self.increment())
        self.assertEqual([(d.pk, d.name) for d in LinkedDevice.objects.all()], [(again.pk, 'Again')])
        self.back_up()
        linked_devices.sign_out_everyone(app=self.app)
        self.app.delete()
        app = ClientApp.objects.create(name='Phone', app_id=self.app.app_id)
        self.sign_in(app=app, device_id=self.device.device_uid)
        self.restore(self.increment())
        self.assertEqual([a.pk for a in ClientApp.objects.all()], [app.pk])
        self.assertEqual(LinkedDevice.objects.get().app, app)

    def test_what_was_signed_out_after_the_backup_stays_signed_out(self):
        backup = self.back_up()
        linked_devices.sign_out([self.device])
        self.restore(backup)
        self.assertErased(self.raw)
        self.assertFalse(LinkedDevice.objects.exists() or PushAddress.objects.exists())

    def test_a_portable_restore_removes_the_devices_without_an_order_to_erase(self):
        self.address.groups.add(Group.objects.create(name='Readers'))
        backup = self.back_up(system_data_included=False)
        self.restore(backup)
        self.assertEqual(self.works(self.raw), SIGN_IN_AGAIN)
        self.assertFalse(LinkedDevice.objects.exists() or PushAddress.objects.exists() or PushTopic.objects.exists())
        self.assertFalse(SignedOutToken.objects.exists())
        self.assertTrue(ClientApp.objects.exists())


class RecordTests(ClientAppCase):
    def test_an_app_needs_a_real_id_and_days(self):
        from django.core.exceptions import ValidationError

        for values in ({'app_id': 'x'}, {'app_id': ''}, {'idle_days': 0}, {'idle_days': 366}, {'idle_days': None}):
            with self.subTest(values), self.assertRaises(ValidationError):
                ClientApp(**{'name': 'New', 'app_id': 'com.example.new', **values}).full_clean()
        ClientApp(name='New', app_id='com.example.new', idle_days=365).full_clean()

    def test_a_data_reset_keeps_what_was_signed_out(self):
        self.assertIs(SignedOutToken.dlux_reset, False)
