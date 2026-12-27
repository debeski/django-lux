"""The window that opens any record by its name is not a door to the framework's own tables."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.sessions.models import Session
from django.db import models
from django.test import TestCase
from django.test.utils import isolate_apps
from django.urls import reverse

from dlux.models import DluxTaskRun, Scope, SystemSettings
from dlux.utils import is_framework_table
from dlux.utils.sections import _is_child_model
from dlux.views import DynamicModalDeleteView, DynamicModalManagerView

AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
RECORDS = {'dlux.SystemSettings', 'dlux.Scope'}


class FrameworkTableTests(TestCase):
    def setUp(self):
        settings = SystemSettings.load()
        settings.is_configured = True
        settings.save()
        self.client.force_login(get_user_model().objects.create_superuser('boss', 'boss@example.com', 'pass-123'))

    def test_every_header_that_offers_to_sort_does(self):
        for name in ('manage_users', 'user_activity_log'):
            page = self.client.get(reverse(name))
            self.assertEqual(page.status_code, 200)
            table = page.context['table']
            columns = [column.name for column in table.columns.iterall() if column.orderable]
            self.assertGreater(len(columns), 3)
            for column in columns:
                for sort in (column, f'-{column}'):
                    with self.subTest(page=name, sort=sort):
                        self.assertEqual(self.client.get(reverse(name), {'sort': sort}).status_code, 200)

    def test_which_tables_are_the_frameworks_own(self):
        for model in apps.get_models():
            framework = model._meta.app_label in {'dlux', 'auth', 'sessions', 'contenttypes', 'admin'}
            with self.subTest(model._meta.label):
                self.assertEqual(is_framework_table(model), framework and model._meta.label not in RECORDS)

    def test_a_superuser_opens_none_of_them_by_name(self):
        tables = [model for model in apps.get_models() if is_framework_table(model) and model._meta.managed]
        self.assertGreater(len(tables), 30)
        for model in tables:
            names = [model._meta.app_label, model.__name__]
            with self.subTest(model._meta.label):
                rows = model._base_manager.count()
                for address in (reverse('modal_manager', args=[*names, 'new']),
                                reverse('modal_manager', args=[*names, 'new']) + '?action=add'):
                    self.assertEqual(self.client.get(address, **AJAX).status_code, 403)
                    self.assertEqual(self.client.post(address, {'name': 'x'}, **AJAX).status_code, 403)
                self.assertEqual(self.client.post(reverse('modal_delete', args=[*names, 1]), **AJAX).status_code, 403)
                self.assertEqual(model._base_manager.count(), rows)

    def test_an_existing_row_neither_opens_nor_goes(self):
        group = Group.objects.create(name='editors')
        address = reverse('modal_manager', args=['auth', 'Group', group.pk])
        self.assertEqual(self.client.get(address, **AJAX).status_code, 403)
        self.assertEqual(self.client.get(f'{address}?action=view', **AJAX).status_code, 403)
        self.assertEqual(self.client.post(address, {'name': 'x'}, **AJAX).status_code, 403)
        self.assertEqual(self.client.post(reverse('modal_delete', args=['auth', 'Group', group.pk]), **AJAX).status_code, 403)
        self.assertEqual(Group.objects.get().name, 'editors')

    def test_a_model_named_in_the_query_is_no_way_in(self):
        class AnyModel(DynamicModalManagerView):
            pass

        from django.test import RequestFactory

        request = RequestFactory().get('/?model=dluxtaskrun', **AJAX)
        request.user = get_user_model().objects.get()
        self.assertEqual(AnyModel.as_view()(request).status_code, 403)

    def test_a_view_that_names_the_model_still_opens_it(self):
        for name, value, table, form in (
            ('model', DluxTaskRun, True, True),
            ('template_name', 'project/task.html', True, False),
            ('form_class', object, False, True),
        ):
            with self.subTest(name):
                view = DynamicModalManagerView()
                view.request = self.client.get(reverse('options_view')).wsgi_request
                self.assertFalse(view._guard_model_access(DluxTaskRun, show_table=True))
                self.assertFalse(view._guard_model_access(DluxTaskRun, show_form=True))
                setattr(view, name, value)
                self.assertEqual(view._guard_model_access(DluxTaskRun, show_table=True), table)
                self.assertEqual(view._guard_model_access(DluxTaskRun, show_form=True), form)

    def test_a_projects_own_name_for_accounts_is_an_account_too(self):
        with isolate_apps('dlux.tests'):
            class Worker(get_user_model()):
                class Meta:
                    proxy = True
                    app_label = 'project'

        view = DynamicModalManagerView()
        view.request = self.client.get(reverse('options_view')).wsgi_request
        self.assertFalse(view._guard_model_access(Worker, show_table=True))
        self.assertFalse(view._guard_model_access(Worker, show_form=True))
        with patch.object(DynamicModalDeleteView, 'model', Worker):
            user = get_user_model().objects.create_user('worker')
            answer = self.client.post(reverse('modal_delete', args=['auth', 'User', user.pk]), **AJAX)
        self.assertEqual(answer.status_code, 403)

    def test_a_section_does_not_edit_the_accounts_it_links_to(self):
        self.assertTrue(any(field.many_to_many and field.auto_created for field in Group._meta.get_fields()))
        for model in (Group, Permission, get_user_model()):
            with self.subTest(model.__name__):
                self.assertFalse(_is_child_model(model))
        with isolate_apps('dlux.tests'):
            class Tag(models.Model):
                class Meta:
                    app_label = 'tests'

            class Worker(get_user_model()):
                class Meta:
                    proxy = True
                    app_label = 'tests'

            # Any field stands for a link from a section.
            with patch('dlux.utils.sections.ManyToManyRel', models.Field):
                self.assertTrue(_is_child_model(Tag))
                self.assertFalse(_is_child_model(Worker))

    def test_scopes_open_and_go_as_before(self):
        scope = Scope.objects.create(name='north')
        self.assertEqual(self.client.get(reverse('modal_manager', args=['dlux', 'Scope', scope.pk]), **AJAX).status_code, 200)
        self.assertTrue(self.client.post(reverse('modal_delete', args=['dlux', 'Scope', scope.pk]), **AJAX).json()['success'])

    def test_the_readers_give_no_session(self):
        from importlib import import_module

        from django.conf import settings

        store = import_module('django.contrib.sessions.backends.db').SessionStore()
        store['x'] = 1
        store.save()
        self.assertTrue(Session.objects.exists(), settings.SESSION_ENGINE)
        for address in (reverse('api_get_last_entry', args=['sessions', 'session']),
                        reverse('api_get_empty_schema', args=['sessions', 'session'])):
            response = self.client.get(address)
            self.assertEqual(response.status_code, 403)
            self.assertNotIn(store.session_key, response.content.decode())
