"""Which activity log rows a person sees, on every page and address that shows them."""
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase
from django.urls import reverse

from dlux.models import ActivityLog, SystemSettings


class ActivityLogRowTests(TestCase):
    def setUp(self):
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        users = get_user_model().objects
        self.root = users.create_superuser('root', password='pw-123456-x')
        self.sara = users.create_user('sara', password='pw-123456-x')
        self.clerk = users.create_user('clerk', password='pw-123456-x')
        self.clerk.user_permissions.add(Permission.objects.get(codename='view_activitylog'))
        ActivityLog.objects.all().delete()
        self.rows = {
            (author.username, category): ActivityLog.objects.create(
                created_by=author, action='UPDATE', model_name='auth', category=category)
            for author in (self.root, self.sara) for category in ('user', 'audit')
        }

    def client_of(self, user):
        client = Client()
        client.force_login(user)
        ActivityLog.objects.exclude(pk__in=[row.pk for row in self.rows.values()]).delete()
        return client

    def seen(self, user, address):
        client = self.client_of(user)
        return {key for key, row in self.rows.items() if client.get(address(row)).status_code == 200}

    addresses = {
        'record API': lambda row: f'/sys/api/details/dlux/activitylog/{row.pk}/',
        'detail page': lambda row: reverse('user_activity_log_detail', args=[row.pk]),
        'record window': lambda row: reverse('modal_manager', args=['dlux', 'ActivityLog', row.pk]) + '?action=view',
    }

    def test_a_reader_without_the_audit_tab_sees_only_ordinary_rows_of_ordinary_users(self):
        for name, address in self.addresses.items():
            with self.subTest(name):
                self.assertEqual(self.seen(self.clerk, address), {('sara', 'user')})

    def test_a_superuser_sees_every_row(self):
        for name, address in self.addresses.items():
            with self.subTest(name):
                self.assertEqual(self.seen(self.root, address), set(self.rows))

    def test_without_the_permission_nothing_is_shown(self):
        for name, address in self.addresses.items():
            with self.subTest(name):
                self.assertEqual(self.seen(self.sara, address), set())

    def test_a_row_without_an_author_stays_visible(self):
        row = ActivityLog.objects.create(created_by=None, action='UPDATE', model_name='auth', category='system')
        self.rows[('nobody', 'system')] = row
        for name, address in self.addresses.items():
            with self.subTest(name):
                self.assertIn(('nobody', 'system'), self.seen(self.clerk, address))

    def test_the_last_entry_is_the_last_one_the_reader_may_see(self):
        answer = self.client_of(self.clerk).get('/sys/api/last-entry/dlux/activitylog/')
        self.assertEqual(json.loads(answer.content)['_pk'], self.rows[('sara', 'user')].pk)

    def test_global_staff_see_audit_rows_but_not_a_superusers(self):
        self.clerk.is_staff = True
        self.clerk.save()
        self.clerk.user_permissions.add(Permission.objects.get(codename='manage_scopes'))
        for name, address in self.addresses.items():
            with self.subTest(name):
                self.assertEqual(self.seen(self.clerk, address), {('sara', 'user'), ('sara', 'audit')})

    def test_every_surface_agrees_with_the_list(self):
        for user in (self.root, self.clerk):
            client = self.client_of(user)
            listed = {key for key, row in self.rows.items() if f'/sys/logs/{row.pk}/details/'
                      in client.get(reverse('user_activity_log'), {'category': key[1]}).content.decode()}
            for name, address in self.addresses.items():
                with self.subTest(user=user.username, surface=name):
                    self.assertEqual(self.seen(user, address), listed)
