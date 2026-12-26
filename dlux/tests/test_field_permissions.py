"""Fields a model shows only with a permission (`dlux_field_permissions`), in every general reader of records."""
import json
from io import BytesIO
from types import SimpleNamespace

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_tables2 as tables
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.sessions.backends.db import SessionStore
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import models
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.test.utils import isolate_apps
from django.urls import reverse

from dlux import access
from dlux.access import field_permissions, hidden_fields, hides_lookup, visible_log_details
from dlux.access_checks import check_field_permissions
from dlux.api.introspection import get_last_entry, get_model_details
from dlux.fetcher import fetch_excel, fetch_file
from dlux.files.media import media_decision
from dlux.middleware import _thread_locals
from dlux.models import ActivityLog, DluxNotification, DluxNotificationState, SystemSettings
from dlux.notifications import serialize_notification_state
from dlux.reports.export import _export_field_value, get_report_entry_fields
from dlux.ribbon.tabs import build_ribbon_tabs
from dlux.search import search_data
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import Ware
from dlux.templatetags.dlux_translation import format_log_details, render_log_details_panel
from dlux.utils import _build_generic_detail_context, _build_generic_filter_class, _build_generic_table_class
from dlux.utils.discovery import resolve_form_class_for_model

User = get_user_model()
HIDDEN = {'cost', 'margin', 'supplier_note', 'grade', 'contract'}


class FieldPermissionTests(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(self._sign_out)
        permissions = {name: Permission.objects.get(codename=f'{name}_ware') for name in ('view', 'add', 'change')}
        self.seller = User.objects.create_user('seller', password='x')
        self.seller.user_permissions.add(permissions['view'], permissions['add'])
        self.buyer = User.objects.create_user('buyer', password='x')
        self.buyer.user_permissions.add(*permissions.values())
        self.ware = Ware.objects.create(
            name='Lamp', price=90, cost=4177, margin='12.50', supplier_note='Zanzibar traders', grade='a', contract='wares/none.txt')

    @staticmethod
    def _sign_out():
        for name in ('user', 'request'):
            if hasattr(_thread_locals, name):
                delattr(_thread_locals, name)

    def request(self, user, path='/', **data):
        request = RequestFactory().get(path, data)
        request.user = User.objects.get(pk=user.pk)
        _thread_locals.user, _thread_locals.request = request.user, request
        return request

    def test_the_rule_names_the_hidden_fields(self):
        self.assertEqual(hidden_fields(self.seller, Ware), HIDDEN)
        self.assertEqual(hidden_fields(self.buyer, Ware), frozenset())
        self.assertEqual(hidden_fields(None, Ware), HIDDEN)
        self.assertEqual(hidden_fields(self.seller, User), frozenset())

    def test_autofill_routes_leave_them_out(self):
        for user, seen in ((self.seller, set()), (self.buyer, HIDDEN - {'contract'})):
            answers = [
                get_model_details(self.request(user), 'document_files_app', 'WARE', str(self.ware.pk)),
                get_model_details(self.request(user), 'document_files_app', 'ware', 'empty_schema'),
                get_last_entry(self.request(user), 'document_files_app', 'ware'),
                get_last_entry(self.request(user, before_id=self.ware.pk + 1), 'document_files_app', 'ware'),
            ]
            for answer in answers:
                self.assertEqual(answer.status_code, 200)
                data = json.loads(answer.content)
                self.assertIn('price', data)
                self.assertEqual(HIDDEN & set(data), seen)

    def test_record_window_leaves_them_out(self):
        def shown(user):
            return str(_build_generic_detail_context(self.ware, self.request(user)))

        self.assertIn('4177', shown(self.buyer))
        self.assertNotIn('4177', shown(self.seller))
        self.assertNotIn('Zanzibar', shown(self.seller))
        self.assertIn('Lamp', shown(self.seller))

    def test_generated_form_leaves_them_out_and_keeps_what_is_stored(self):
        form_class = resolve_form_class_for_model(Ware)
        self.request(self.buyer)
        self.assertLessEqual(HIDDEN, set(form_class(instance=self.ware).fields))
        self.request(self.seller)
        form = form_class({'name': 'Desk lamp', 'price': 95, 'cost': 1}, instance=self.ware)
        self.assertFalse(HIDDEN & set(form.fields))
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.ware.refresh_from_db()
        self.assertEqual((self.ware.name, self.ware.cost), ('Desk lamp', 4177))

    def test_a_project_form_drawn_by_the_window_leaves_them_out_of_its_layout(self):
        from crispy_forms.helper import FormHelper
        from crispy_forms.layout import Div, Layout

        class WareForm(forms.ModelForm):
            class Meta:
                model = Ware
                fields = ['name', 'cost']

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.helper = FormHelper()
                self.helper.layout = Layout('name', Div('cost'))

        Ware.get_form_class = classmethod(lambda cls: WareForm)
        self.addCleanup(delattr, Ware, 'get_form_class')
        self.request(self.seller)
        form = resolve_form_class_for_model(Ware)(instance=self.ware)
        self.assertEqual(list(form.fields), ['name'])
        self.assertEqual(form.helper.layout.fields, ['name'])

    def test_tables_lose_the_columns_and_cannot_be_sorted_by_them(self):
        class ProjectTable(DluxTable):
            what_we_paid = tables.Column(accessor='cost')

            class Meta:
                model = Ware
                fields = ('name', 'margin')

        for table_class in (_build_generic_table_class(Ware), ProjectTable):
            for user, seen in ((self.seller, False), (self.buyer, True)):
                table = table_class(Ware.objects.all(), request=self.request(user), order_by='-cost,-margin,-what_we_paid')
                names = set(table.columns.names())
                self.assertIn('name', names)
                self.assertEqual(bool(names & (HIDDEN | {'what_we_paid'})), seen)
                self.assertEqual(bool(table.order_by), seen)

    def test_generated_search_does_not_match_them(self):
        filter_class = _build_generic_filter_class(Ware, keyword_only=True)
        for word in ('Zanzibar', '4177', '12.50'):
            for user, found in ((self.seller, 0), (self.buyer, 1)):
                request = self.request(user, keyword=word)
                for given in (request, None):
                    result = filter_class({'keyword': word}, queryset=Ware.objects.all(), request=given).qs
                    self.assertEqual(result.count(), found, (word, user.username))

    def test_data_search_does_not_match_them(self):
        with self.settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.ware']):
            self.assertEqual(search_data(self.seller, 'Zanzibar'), [])
            self.assertEqual(len(search_data(self.seller, 'Lamp')), 1)
            self.assertEqual(len(search_data(self.buyer, 'Zanzibar')), 1)

    def test_ribbon_tabs_are_not_drawn_from_them(self):
        config = {'sources': [{'type': 'all'}, {'type': 'field', 'field': 'grade'}]}
        for user, keys in ((self.seller, ['']), (self.buyer, ['', 'a', 'b'])):
            tabs = build_ribbon_tabs(config, model=Ware, request=self.request(user))
            self.assertEqual([tab.key for tab in tabs.items], keys)

    def test_exports_leave_the_columns_out(self):
        self.assertFalse(HIDDEN & {field.name for field in get_report_entry_fields(Ware, self.seller)})
        self.assertLessEqual(HIDDEN, {field.name for field in get_report_entry_fields(Ware, self.buyer)})
        self.assertFalse(HIDDEN & {field.name for field in get_report_entry_fields(Ware)})

        from openpyxl import load_workbook
        for user, seen in ((self.seller, False), (self.buyer, True)):
            answer = fetch_excel(self.request(user), Ware.objects.all())
            cells = [str(value) for row in load_workbook(BytesIO(answer.content)).active.values for value in row]
            self.assertIn('Lamp', cells)
            self.assertEqual('4177' in cells, seen)

    def test_files_of_a_hidden_field_are_refused(self):
        self.ware.contract.save('deal.txt', ContentFile(b'deal'))
        self.addCleanup(self.ware.contract.storage.delete, self.ware.contract.name)
        name = self.ware.contract.name
        for user, allowed in ((self.seller, False), (self.buyer, True)):
            self.assertEqual(media_decision(self.request(user), name), allowed)
            self.assertEqual(media_decision(self.request(user), name.upper().replace('WARES', 'wares')), allowed)
            request = self.request(user)
            request.session = SessionStore()
            self.assertEqual(fetch_file(request, self.ware).status_code, 200 if allowed else 302)

    def test_logged_values_follow_the_reader(self):
        details = {'price': {'old': '90', 'new': '95'}, 'cost': {'old': '4177', 'new': '4200'}}
        key = 'document_files_app.ware'
        entry = ActivityLog.objects.create(
            created_by=self.buyer, action='UPDATE', model_name='ware', model_key=key, object_id=self.ware.pk, details=details)
        self.seller.user_permissions.add(Permission.objects.get(codename='view_activitylog'))
        self.buyer.user_permissions.add(Permission.objects.get(codename='view_activitylog'))
        for user, seen in ((self.seller, False), (self.buyer, True)):
            request = self.request(user)
            readings = {
                'timeline': format_log_details(details, key),
                'panel': render_log_details_panel(details, key),
                'no model named': format_log_details(details),
                'autofill': get_model_details(request, 'dlux', 'activitylog', str(entry.pk)).content.decode(),
                'record window': str(_build_generic_detail_context(entry, request)),
            }
            for where, text in readings.items():
                self.assertIn('95', text, where)
                self.assertEqual('4177' in text, seen, where)
            self.assertEqual('permission' in readings['panel'], not seen)
        self.assertEqual(entry.details, details)

    def test_the_log_page_window_follows_the_reader(self):
        settings_row = SystemSettings.load()
        settings_row.is_configured = True
        settings_row.save(update_fields=['is_configured'])
        entry = ActivityLog.objects.create(
            created_by=self.buyer, action='UPDATE', model_name='ware', model_key='document_files_app.ware',
            details={'cost': {'old': '4177', 'new': '4200'}})
        self.seller.is_staff = True
        self.seller.save()
        self.seller.user_permissions.add(Permission.objects.get(codename='view_activitylog'))
        self.client.force_login(self.seller)
        answer = self.client.get(reverse('user_activity_log_detail', args=[entry.pk]))
        self.assertEqual(answer.status_code, 200)
        self.assertNotIn('4177', answer.content.decode())

    def test_an_exported_log_follows_the_reader(self):
        from dlux.reports.export import build_model_entries_xlsx
        from dlux.reports.overview import build_reports_overview
        from openpyxl import load_workbook

        ActivityLog.objects.create(
            created_by=self.buyer, action='UPDATE', model_name='ware', model_key='document_files_app.ware',
            details={'cost': {'old': '4177', 'new': '4200'}, 'price': {'old': '1', 'new': '95'}})
        with self.settings(DLUX_CONFIG={'reports': {'include_models': ['dlux.activitylog', 'document_files_app.ware']}}):
            for user, seen in ((self.seller, False), (self.buyer, True)):
                self.request(user)
                overview = build_reports_overview(user, window='all')
                book = load_workbook(BytesIO(build_model_entries_xlsx(user, overview)))
                text = str([row for sheet in book for row in sheet.values])
                self.assertIn('95', text)
                self.assertEqual('4177' in text, seen)

    def test_a_notice_follows_its_reader(self):
        notice = DluxNotification.objects.create(
            title='Updated', message='Updated', source_model_key='document_files_app.ware',
            metadata={'details': {'cost': {'old': '4177', 'new': '4200'}, 'price': {'old': '90', 'new': '95'}}})
        for user, seen in ((self.seller, {'price'}), (self.buyer, {'price', 'cost'})):
            state = DluxNotificationState.objects.create(notification=notice, user=user)
            self.assertEqual(set(serialize_notification_state(state, self.request(user))['metadata']['details']), seen)


class FieldPermissionDeclarationTests(SimpleTestCase):
    def setUp(self):
        self.forget()
        self.addCleanup(self.forget)

    @staticmethod
    def forget():
        access.declaring_models.cache_clear()

    @isolate_apps('dlux')
    def test_children_and_proxies_add_to_their_parents(self):
        class Base(models.Model):
            dlux_field_permissions = {'cost': 'x.see_cost'}
            cost = models.IntegerField(default=0)

            class Meta:
                app_label = 'dlux'
                abstract = True

        class Item(Base):
            dlux_field_permissions = {'note': ['x.a', 'x.b']}
            note = models.CharField(max_length=5, blank=True)

            class Meta:
                app_label = 'dlux'

        class ItemProxy(Item):
            dlux_field_permissions = {}

            class Meta:
                app_label = 'dlux'
                proxy = True

        self.assertEqual(field_permissions(ItemProxy), {'cost': ('x.see_cost',), 'note': ('x.a', 'x.b')})

    @isolate_apps('dlux')
    def test_a_translated_field_takes_its_languages_along(self):
        class Item(models.Model):
            dlux_field_permissions = {'name': 'x.see'}
            translated_fields = ['name']
            name = models.CharField(max_length=5, blank=True)
            name_ar = models.CharField(max_length=5, blank=True)
            name_plain = models.CharField(max_length=5, blank=True)

            class Meta:
                app_label = 'dlux'

        self.assertEqual(set(field_permissions(Item)), {'name', 'name_ar'})

    def test_a_field_without_a_token_is_hidden_from_everybody(self):
        class Sealed:
            dlux_field_permissions = {'cost': ()}

        Sealed._meta = SimpleNamespace(get_fields=lambda: [])
        boss = SimpleNamespace(is_authenticated=True, is_superuser=True, has_perm=lambda permission: True)
        self.assertEqual(hidden_fields(boss, Sealed), {'cost'})

    def test_a_lookup_counts_from_its_first_step(self):
        hidden = {'cost', 'owner'}
        for path in ('cost', 'owner__name', 'owner.name', 'owner_id', 't_cost'):
            self.assertTrue(hides_lookup(hidden, path), path)
        for path in ('price', 'price__cost', '', None):
            self.assertFalse(hides_lookup(hidden, path), path)

    def test_details_that_are_no_changes_pass(self):
        self.assertIsNone(visible_log_details(None, 'x.y', None))
        self.assertEqual(visible_log_details(None, None, {}), {})

    def test_the_check_names_mistakes(self):
        class Wrong(models.Model):
            dlux_field_permissions = {'nothing': 'x.see', 'cost': 'see cost', 'needed': 'x.see', 'fine': 'is_staff'}
            cost = models.IntegerField(default=0)
            needed = models.IntegerField()
            fine = models.IntegerField(null=True)

            class Meta:
                app_label = 'field_permission_checks'

        from unittest import mock
        with mock.patch('dlux.access_checks.declaring_models', return_value=(Wrong,)):
            found = sorted((message.id, message.msg.split("'")[1]) for message in check_field_permissions())
        self.assertEqual(found, [('dlux.E401', 'nothing'), ('dlux.E402', 'cost'), ('dlux.W403', 'needed')])
