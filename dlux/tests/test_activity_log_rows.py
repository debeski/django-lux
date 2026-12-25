"""Which activity log rows a person sees, on every page and address that shows them."""
import json
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import Client, TestCase
from django.test.utils import isolate_apps
from django.urls import reverse

from dlux.models import ActivityLog, GroupMembership, Scope, ScopeSettings, SystemSettings
from dlux.reports.export import _entry_export_queryset
from dlux.utils import restrict_log_rows
from dlux.views import DynamicModalManagerView


class ActivityLogRowTests(TestCase):
    def setUp(self):
        # The record window opens the log only for a view that names it, and then by the same rule.
        named = mock.patch.object(DynamicModalManagerView, 'model', ActivityLog)
        named.start()
        self.addCleanup(named.stop)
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

    def grant(self, user, *codenames, **flags):
        for name, value in flags.items():
            setattr(user, name, value)
        user.save()
        user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def test_the_user_window_lists_only_rows_the_reader_may_see(self):
        self.grant(self.clerk, 'view_user', is_staff=True)
        ActivityLog.objects.filter(pk=self.rows[('sara', 'audit')].pk).update(object_id=987654)
        ActivityLog.objects.filter(pk=self.rows[('sara', 'user')].pk).update(object_id=123456)
        address = reverse('user_detail_modal', args=[self.sara.pk])
        shown = self.client_of(self.clerk).get(address).json()['html']
        self.assertIn('123456', shown)
        self.assertNotIn('987654', shown)
        self.assertIn('987654', self.client_of(self.root).get(address).json()['html'])

    def test_a_linked_record_is_named_only_to_people_who_may_open_it(self):
        group = Group.objects.create(name='Night shift')
        row = self.rows[('sara', 'user')]
        ActivityLog.objects.filter(pk=row.pk).update(model_name='auth.Group', model_key='auth.group', object_id=group.pk)
        for name in ('detail page', 'record window'):
            address = self.addresses[name](row)
            with self.subTest(name):
                answer = self.client_of(self.clerk).get(address)
                self.assertEqual(answer.status_code, 200)
                self.assertNotContains(answer, 'Night shift')
                self.assertContains(self.client_of(self.root).get(address), 'Night shift')
        self.grant(self.clerk, 'view_group')
        for name in ('detail page', 'record window'):
            with self.subTest(name, allowed=True):
                self.assertContains(self.client_of(self.clerk).get(self.addresses[name](row)), 'Night shift')

    def test_the_year_list_leaves_out_years_with_hidden_rows_only(self):
        ActivityLog.objects.filter(pk=self.rows[('root', 'audit')].pk).update(created_at='2011-05-05T10:00:00Z')
        page = reverse('user_activity_log')
        self.assertNotContains(self.client_of(self.clerk).get(page), '2011')
        self.assertContains(self.client_of(self.root).get(page), '2011')

    def test_the_report_export_of_the_log_follows_the_rule(self):
        overview = {'activity_qs': ActivityLog.objects.filter(pk__in=[row.pk for row in self.rows.values()])}
        rows = _entry_export_queryset(ActivityLog, self.clerk, {}, overview)
        self.assertEqual({row.pk for row in rows}, {self.rows[('sara', 'user')].pk})
        self.assertEqual(_entry_export_queryset(ActivityLog, self.root, {}, overview).count(), len(self.rows))

    @isolate_apps('dlux')
    def test_a_proxy_of_the_log_follows_the_rule(self):
        class ProjectLog(ActivityLog):
            class Meta:
                proxy = True
                app_label = 'dlux'

        rows = restrict_log_rows(self.clerk, ProjectLog, ProjectLog.objects.filter(pk__in=[r.pk for r in self.rows.values()]))
        self.assertEqual({row.pk for row in rows}, {self.rows[('sara', 'user')].pk})

    def test_the_record_window_does_not_open_the_log_by_its_address(self):
        with mock.patch.object(DynamicModalManagerView, 'model', None):
            for user in (self.root, self.clerk):
                self.assertEqual(self.seen(user, self.addresses['record window']), set())

    def test_a_record_window_without_a_record_is_not_found(self):
        address = reverse('modal_manager', args=['dlux', 'ActivityLog', 'new']) + '?action=view'
        self.assertEqual(self.client_of(self.clerk).get(address).status_code, 404)

    def linked(self, record, reader, name='detail page', model_name=None):
        """Whether the entry names `record` to `reader`; the entry itself must open."""
        row = self.rows[('sara', 'user')]
        label = model_name or record._meta.label
        ActivityLog.objects.filter(pk=row.pk).update(model_name=label, model_key=label.lower(), object_id=record.pk)
        answer = self.client_of(reader).get(self.addresses[name](row))
        self.assertEqual(answer.status_code, 200)
        return answer.context is not None and answer.context.get('related_object') is not None

    def test_an_account_is_named_to_itself_and_to_those_who_manage_it(self):
        self.assertTrue(self.linked(self.clerk, self.clerk))
        self.assertFalse(self.linked(self.sara, self.clerk))
        self.grant(self.clerk, is_staff=True)
        self.assertTrue(self.linked(self.sara, self.clerk))
        self.assertFalse(self.linked(self.root, self.clerk))

    def test_a_model_without_a_view_permission_is_named_as_its_log_row_does(self):
        member = GroupMembership.objects.create(user=self.sara, group=Group.objects.create(name='Clerks'))
        self.assertTrue(self.linked(member, self.clerk))
        with mock.patch.object(GroupMembership, 'dlux_log_values', False, create=True):
            self.assertFalse(self.linked(member, self.clerk))

    def test_with_scopes_on_a_reader_without_a_scope_still_sees_unscoped_records_named(self):
        Paper = apps.get_model('document_files_app', 'Paper')
        harbour = Scope.objects.create(name='Harbour')
        settings_row = ScopeSettings.load()
        settings_row.is_enabled = True
        settings_row.save()
        self.grant(self.clerk, 'view_paper')
        self.assertTrue(self.linked(Paper.objects.create(title='Loose sheet'), self.clerk))
        self.assertFalse(self.linked(Paper.objects.create(title='Harbour sheet', scope=harbour), self.clerk))

    def test_a_failing_check_leaves_the_record_out_and_the_window_open(self):
        for name in ('detail page', 'record window'):
            with self.subTest(name), mock.patch('dlux.api.introspection._may_know_record', side_effect=ValueError('no')):
                with self.assertLogs('dlux.api.introspection', 'ERROR'):
                    self.assertFalse(self.linked(self.sara, self.clerk, name))
