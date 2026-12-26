"""Fields a model shows only with a permission (`dlux_field_permissions`), in every general reader of records."""
import json
from io import BytesIO
from types import SimpleNamespace
from unittest import mock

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
from dlux.access import field_permissions, hides_lookup
from dlux.utils.authorization import hidden_fields, visible_log_details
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
from dlux.ocr.service import config as ocr_config
from dlux.tests.document_files_app.models import Paper, Shelf, ShelfLabel, Ware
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
                'generated table': str([list(row) for row in _build_generic_table_class(ActivityLog)(
                    ActivityLog.objects.filter(pk=entry.pk), request=request).rows]),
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


class HiddenRelationAndWindowTests(TestCase):
    """The places a hidden field came back from: its relations, footers, names, sorting and the database's own rules."""

    def setUp(self):
        cache.clear()
        settings_row = SystemSettings.load()
        settings_row.is_configured = True
        settings_row.save(update_fields=['is_configured'])
        self.user = User.objects.create_user('seller', password='x', is_staff=True)
        for codename in ('view_sections', 'manage_sections', 'view_ware', 'change_ware_name', 'delete_ware', 'view_paper'):
            found = Permission.objects.filter(codename=codename).first()
            if found:
                self.user.user_permissions.add(found)
        self.label, self.other = ShelfLabel.objects.create(name='SECRETLABEL'), ShelfLabel.objects.create(name='other')
        self.ware = Ware.objects.create(name='Lamp', cost=4177, contract='wares/none.txt')
        self.shelf = Shelf.objects.create(name='Top', best_ware=self.ware)
        self.shelf.labels.add(self.label)
        self.client.force_login(self.user)
        self.addCleanup(FieldPermissionTests._sign_out)

    def request(self):
        request = RequestFactory().get('/')
        request.user, request.session = User.objects.get(pk=self.user.pk), SessionStore()
        _thread_locals.user, _thread_locals.request = request.user, request
        return request

    def labels(self):
        return [label.name for label in self.shelf.labels.all()]

    def test_the_section_page_neither_shows_nor_changes_a_hidden_relation(self):
        address = reverse('manage_sections') + f'?model=shelf&id={self.shelf.pk}'
        page = self.client.get(address)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn('SECRETLABEL', page.content.decode())
        self.assertNotIn('name="labels"', page.content.decode())
        for data in ({'name': 'Upper', 'labels': [self.other.pk]}, {'name': 'Upper'}):
            self.client.post(address, data)
            self.assertEqual(self.labels(), ['SECRETLABEL'])
        self.shelf.refresh_from_db()
        self.assertEqual(self.shelf.name, 'Upper')

    def test_a_subsection_is_not_added_to_a_hidden_relation(self):
        address = reverse('add_subsection') + f'?model=shelflabel&parent=shelf&parent_id={self.shelf.pk}&parent_field=labels'
        answer = self.client.post(address, {'name': 'planted'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(answer.status_code, 403)
        self.assertEqual(self.labels(), ['SECRETLABEL'])

    def test_section_details_and_refused_deletes_name_no_hidden_row(self):
        details = self.client.get(reverse('get_section_details'), {'model': 'shelf', 'pk': self.shelf.pk}).json()
        self.assertTrue(details['success'])
        self.assertNotIn('SECRETLABEL', str(details))
        refused = self.client.post(
            reverse('delete_section'), json.dumps({'model': 'shelf', 'pk': self.shelf.pk}), content_type='application/json').json()
        self.assertFalse(refused['success'])
        self.assertTrue(refused['related'])
        self.assertNotIn('SECRETLABEL', str(refused))
        self.assertTrue(Shelf.objects.filter(pk=self.shelf.pk).exists())

    def test_the_other_end_of_a_hidden_relation_names_no_row(self):
        from dlux.utils import collect_related_objects

        self.assertEqual(list(collect_related_objects(self.ware, user=self.user).values()), [[]])
        boss = User.objects.create_superuser('boss', password='x')
        self.assertEqual(list(collect_related_objects(self.ware, user=boss).values()), [['Top']])

    def test_footer_fields_go_with_the_field(self):
        class WareForm(forms.ModelForm):
            class Meta:
                model = Ware
                fields = ['name', 'price', 'cost']

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.dlux_footer_bound_fields = [self['price'], self['cost']]

        Ware.get_form_class = classmethod(lambda cls: WareForm)
        self.addCleanup(delattr, Ware, 'get_form_class')
        self.request()
        form = resolve_form_class_for_model(Ware)(instance=self.ware)
        self.assertEqual([field.name for field in form.dlux_footer_bound_fields], ['price'])

    def test_a_views_own_form_loses_them_in_the_window(self):
        from dlux.views.sections import DynamicModalManagerView

        class WareForm(forms.ModelForm):
            class Meta:
                model = Ware
                fields = ['name', 'cost']

        view = DynamicModalManagerView()
        view.request, view.kwargs = self.request(), {}
        self.assertEqual(list(view._build_form(WareForm, instance=self.ware).fields), ['name'])

    def test_a_uniqueness_rule_with_a_hidden_field_is_a_form_error(self):
        self.request()
        form = resolve_form_class_for_model(Shelf)({'name': 'Top'})
        self.assertFalse(form.is_valid())
        self.assertEqual(list(form.errors), ['__all__'])
        self.assertTrue(resolve_form_class_for_model(Shelf)({'name': 'Low'}).is_valid())

    def test_a_stored_value_the_field_no_longer_takes_does_not_stop_a_save(self):
        Ware.objects.filter(pk=self.ware.pk).update(grade='old')
        self.request()
        form = resolve_form_class_for_model(Ware)({'name': 'Lamp 2', 'price': 1}, instance=Ware.objects.get(pk=self.ware.pk))
        self.assertTrue(form.is_valid(), form.errors)

    def test_without_a_signed_in_user_a_form_is_whole(self):
        self.assertIn('cost', resolve_form_class_for_model(Ware)(instance=self.ware).fields)

    def test_a_table_is_known_by_its_rows_and_does_not_sort_by_a_hidden_field(self):
        class Loose(DluxTable):
            name = tables.Column(order_by=('cost',))
            price = tables.Column()
            cost = tables.Column()

        table = Loose(Ware.objects.all(), request=self.request())
        self.assertNotIn('cost', table.columns.names())
        self.assertFalse(table.columns['name'].orderable)
        self.assertTrue(table.columns['price'].orderable)
        table.order_by = 'name'
        self.assertFalse(table.order_by)

    def test_download_names_leave_them_out(self):
        from dlux.fetcher import _get_record_metadata

        self.ware.code, self.ware.supplier_note = '', 'x'
        with mock.patch.object(Ware, 'number', 'SECRETNO', create=True), \
                mock.patch('dlux.utils.authorization.field_permissions', return_value={'number': ('is_superuser',)}):
            self.assertEqual(_get_record_metadata(self.ware, self.user)['identifier'], str(self.ware.pk))

    def test_an_excel_file_of_the_log_follows_the_reader(self):
        from openpyxl import load_workbook

        ActivityLog.objects.create(created_by=self.user, action='UPDATE', model_name='ware', model_key='document_files_app.ware',
                                   details={'cost': {'old': '4177', 'new': '4200'}, 'price': {'old': '1', 'new': '95'}})
        answer = fetch_excel(self.request(), ActivityLog.objects.filter(action='UPDATE'))
        text = str(list(load_workbook(BytesIO(answer.content)).active.values))
        self.assertIn('95', text)
        self.assertNotIn('4177', text)

    def test_a_default_tab_from_a_hidden_field_falls_back(self):
        config = {'param': 'grade', 'default': 'a', 'sources': [{'type': 'field', 'field': 'grade'}]}
        self.assertEqual(build_ribbon_tabs(config, model=Ware, request=self.request()).active, '')
        config['sources'].append({'type': 'static', 'key': 'rest', 'label': 'Rest'})
        self.assertEqual(build_ribbon_tabs(config, model=Ware, request=self.request()).active, 'rest')

    def test_a_replaced_file_of_a_hidden_field_stays_refused(self):
        self.ware.contract.save('deal.txt', ContentFile(b'deal'))
        old = self.ware.contract.name
        self.addCleanup(self.ware.contract.storage.delete, old)
        self.ware.contract.save('deal2.txt', ContentFile(b'new'))
        self.addCleanup(self.ware.contract.storage.delete, self.ware.contract.name)
        self.assertFalse(media_decision(self.request(), old))
        self.assertTrue(media_decision(self.request(), 'elsewhere/free.txt'))

    def test_the_text_of_a_hidden_file_is_not_searched(self):
        from django.contrib.contenttypes.models import ContentType

        from dlux.files.registry import register_document_file, unregister_document_file
        from dlux.models import FileText
        from dlux.ocr.service import search_q

        register_document_file(Paper, 'pdf_file')
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        paper = Paper.objects.create(title='Deed', pdf_file='papers/deed.pdf')
        FileText.objects.create(
            content_type=ContentType.objects.get_for_model(Paper), object_id=paper.pk, field_name='pdf_file',
            file_name='papers/deed.pdf', file_sha256='0' * 64, is_current=True, status='done', text='zanzibar')
        self.request()
        config = {**ocr_config(), 'search': True}
        with mock.patch('dlux.ocr.service.config', return_value=config):
            self.assertEqual(Paper.objects.filter(search_q(Paper, 'zanzibar')).count(), 1)
            with mock.patch.object(Paper, 'dlux_field_permissions', {'pdf_file': 'is_superuser'}, create=True):
                field_permissions.cache_clear()
                self.addCleanup(field_permissions.cache_clear)
                self.assertEqual(Paper.objects.filter(search_q(Paper, 'zanzibar')).count(), 0)

    def test_the_page_revision_is_keyed(self):
        import hashlib

        from dlux.files.views import document_revision

        values = {field.attname: str(getattr(self.ware, field.attname)) for field in Ware._meta.concrete_fields}
        plain = hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
        self.assertNotEqual(document_revision(self.ware), plain)
        self.assertEqual(document_revision(self.ware), document_revision(self.ware))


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

    def test_a_translated_name_without_a_column_of_its_own_is_no_mistake(self):
        class Item(models.Model):
            dlux_field_permissions = {'title': 'x.see'}
            translated_fields = ['title']
            title_ar = models.CharField(max_length=5, blank=True)
            title_en = models.CharField(max_length=5, blank=True)

            class Meta:
                app_label = 'field_permission_checks'

        with mock.patch('dlux.access_checks.declaring_models', return_value=(Item,)):
            self.assertEqual(check_field_permissions(), [])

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

        with mock.patch('dlux.access_checks.declaring_models', return_value=(Wrong,)):
            found = sorted((message.id, message.msg.split("'")[1]) for message in check_field_permissions())
        self.assertEqual(found, [('dlux.E401', 'nothing'), ('dlux.E402', 'cost'), ('dlux.W403', 'needed')])
