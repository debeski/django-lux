"""Fields a model shows only with a permission (`dlux_field_permissions`), in every general reader of records."""
import json
from functools import partial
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
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.expressions import RawSQL
from django.db.models.functions import Coalesce, Lower, Rank
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.test.utils import isolate_apps
from django.urls import reverse
from openpyxl import load_workbook

from dlux import access
from dlux.access import field_permissions
from dlux.utils.authorization import hidden_fields, hides_path, visible_log_details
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
from dlux.tests.document_files_app.models import Paper, Shelf, ShelfLabel, Ware, WareLine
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
            name='Lamp', price=90, cost=41774177, margin='12.50', supplier_note='Zanzibar traders', grade='a', contract='wares/none.txt')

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

    def test_the_arabic_search_goes_by_what_the_reader_sees(self):
        from dlux.utils import arabic_search_q

        line = WareLine.objects.create(label='Shelf one', ware=self.ware)

        def found(rows, term, *fields, **options):
            return list(rows.objects.filter(arabic_search_q(term, fields, **options)))

        for user, wares, lines in ((self.seller, [], []), (self.buyer, [self.ware], [line])):
            self.request(user)
            self.assertEqual(found(Ware, 'zanzibar', 'name', 'supplier_note', model=Ware), wares)
            self.assertEqual(found(Ware, 'zanzibar', 'supplier_note', model=Ware), wares)
            self.assertEqual(found(WareLine, 'zanzibar', 'label', 'ware__supplier_note', model=WareLine), lines)
            self.assertEqual(found(Ware, 'lamp', 'name', 'supplier_note', model=Ware), [self.ware])
            self.assertEqual(found(Ware, 'zanzibar', 'supplier_note'), [self.ware])
            self.assertEqual(found(Ware, '', 'supplier_note', model=Ware), [self.ware])
            self.assertEqual(found(Ware, 'zanzibar', model=Ware), [self.ware])

    def test_record_window_leaves_them_out(self):
        def shown(user):
            return str(_build_generic_detail_context(self.ware, self.request(user)))

        self.assertIn('41774177', shown(self.buyer))
        self.assertNotIn('41774177', shown(self.seller))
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
        self.assertEqual((self.ware.name, self.ware.cost), ('Desk lamp', 41774177))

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
        for word in ('Zanzibar', '41774177', '12.50'):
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
            self.assertEqual('41774177' in cells, seen)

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
        details = {'price': {'old': '90', 'new': '95'}, 'cost': {'old': '41774177', 'new': '4200'}}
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
                self.assertEqual('41774177' in text, seen, where)
            self.assertEqual('permission' in readings['panel'], not seen)
        self.assertEqual(entry.details, details)

    def test_the_log_page_window_follows_the_reader(self):
        settings_row = SystemSettings.load()
        settings_row.is_configured = True
        settings_row.save(update_fields=['is_configured'])
        entry = ActivityLog.objects.create(
            created_by=self.buyer, action='UPDATE', model_name='ware', model_key='document_files_app.ware',
            details={'cost': {'old': '41774177', 'new': '4200'}})
        self.seller.is_staff = True
        self.seller.save()
        self.seller.user_permissions.add(Permission.objects.get(codename='view_activitylog'))
        self.client.force_login(self.seller)
        answer = self.client.get(reverse('user_activity_log_detail', args=[entry.pk]))
        self.assertEqual(answer.status_code, 200)
        self.assertNotIn('41774177', answer.content.decode())

    def test_an_exported_log_follows_the_reader(self):
        from dlux.reports.export import build_model_entries_xlsx
        from dlux.reports.overview import build_reports_overview
        from openpyxl import load_workbook

        ActivityLog.objects.create(
            created_by=self.buyer, action='UPDATE', model_name='ware', model_key='document_files_app.ware',
            details={'cost': {'old': '41774177', 'new': '4200'}, 'price': {'old': '1', 'new': '95'}})
        with self.settings(DLUX_CONFIG={'reports': {'include_models': ['dlux.activitylog', 'document_files_app.ware']}}):
            for user, seen in ((self.seller, False), (self.buyer, True)):
                self.request(user)
                overview = build_reports_overview(user, window='all')
                book = load_workbook(BytesIO(build_model_entries_xlsx(user, overview)))
                text = str([row for sheet in book for row in sheet.values])
                self.assertIn('95', text)
                self.assertEqual('41774177' in text, seen)

            def none_of_them(queryset, user):
                return queryset.none() if queryset.model is Ware and user == self.seller else queryset

            access.register_modal_queryset_filter(none_of_them)
            self.addCleanup(access.unregister_modal_queryset_filter, none_of_them)
            for user, seen in ((self.seller, False), (self.buyer, True)):
                book = load_workbook(BytesIO(build_model_entries_xlsx(user, build_reports_overview(user, window='all'))))
                self.assertEqual('Zanzibar' in str([row for sheet in book for row in sheet.values]) or
                                 'Lamp' in str([row for sheet in book for row in sheet.values]), seen)

    def test_a_notice_follows_its_reader(self):
        notice = DluxNotification.objects.create(
            title='Updated', message='Updated', source_model_key='document_files_app.ware',
            metadata={'details': {'cost': {'old': '41774177', 'new': '4200'}, 'price': {'old': '90', 'new': '95'}}})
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
        self.ware = Ware.objects.create(name='Lamp', cost=41774177, contract='wares/none.txt')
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

    def test_the_sections_page_follows_the_row_filters(self):
        def none_of_them(queryset, user):
            return queryset.none() if queryset.model is Shelf and not user.is_superuser else queryset

        page = reverse('manage_sections') + '?model=shelf'
        self.assertContains(self.client.get(page), 'Top')
        access.register_modal_queryset_filter(none_of_them)
        self.addCleanup(access.unregister_modal_queryset_filter, none_of_them)
        self.assertNotContains(self.client.get(page), 'Top')
        self.assertEqual(self.client.get(reverse('get_section_details'), {'model': 'shelf', 'pk': self.shelf.pk}).status_code, 404)
        self.shelf.best_ware = None
        self.shelf.save()
        self.shelf.labels.clear()
        gone = self.client.post(
            reverse('delete_section'), json.dumps({'model': 'shelf', 'pk': self.shelf.pk}), content_type='application/json')
        self.assertEqual(gone.status_code, 404)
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
                                   details={'cost': {'old': '41774177', 'new': '4200'}, 'price': {'old': '1', 'new': '95'}})
        answer = fetch_excel(self.request(), ActivityLog.objects.filter(action='UPDATE'))
        text = str(list(load_workbook(BytesIO(answer.content)).active.values))
        self.assertIn('95', text)
        self.assertNotIn('41774177', text)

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


class FieldPermissionReachTests(TestCase):
    """The same rule from other records, for a project's own forms, and in what is written down."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(FieldPermissionTests._sign_out)
        self.seller = User.objects.create_user('seller', password='x')
        for codename in ('view_ware', 'add_ware', 'view_wareline', 'view_fileversion'):
            self.seller.user_permissions.add(Permission.objects.get(codename=codename))
        self.buyer = User.objects.create_superuser('buyer', password='x')
        self.lamp = Ware.objects.create(name='Lamp', price=90, cost=41774177, margin='12.50', grade='a')
        self.chair = Ware.objects.create(name='Chair', price=20, cost=9, margin='88.25', grade='b')
        self.lines = [WareLine.objects.create(label=f'line {ware.name}', ware=ware) for ware in (self.lamp, self.chair)]

    request = FieldPermissionTests.request

    def test_a_table_of_other_records_shows_and_sorts_by_none(self):
        class Lines(DluxTable):
            paid = tables.Column(accessor='ware.cost')
            quality = tables.Column(accessor='ware.get_grade_display')
            by_cost = tables.Column(accessor='label', order_by=('ware__cost',))

            class Meta:
                model = WareLine
                fields = ('label', 'ware', 'ware__margin')

        for user, seen in ((self.seller, False), (self.buyer, True)):
            table = Lines(WareLine.objects.all(), request=self.request(user))
            names = set(table.columns.names())
            self.assertLessEqual({'label', 'ware', 'by_cost'}, names)
            self.assertEqual(bool(names & {'paid', 'quality', 'ware__margin'}), seen)
            self.assertEqual(table.columns['by_cost'].orderable, seen)

    def test_a_table_of_a_list_is_known_by_its_records(self):
        class Loose(DluxTable):
            name = tables.Column()
            cost = tables.Column()

        for user, names in ((self.seller, ['name']), (self.buyer, ['name', 'cost'])):
            table = Loose(list(Ware.objects.all()), request=self.request(user))
            self.assertEqual([name for name in table.columns.names() if name in {'name', 'cost'}], names)
            table = Loose((ware for ware in Ware.objects.all()), request=self.request(user))
            self.assertEqual([name for name in table.columns.names() if name in {'name', 'cost'}], names)
            self.assertEqual(len(table.rows), 2)
        for rows in ([{'name': 'x', 'cost': 1}], []):
            Loose(rows, request=self.request(self.seller))
        raw = Loose(ShelfLabel.objects.raw('select id, name from document_files_app_shelflabel'), request=self.request(self.seller))
        self.assertIn('name', raw.columns.names())

    def test_a_table_draws_the_changes_of_a_log_without_them(self):
        ActivityLog.objects.create(created_by=self.buyer, action='UPDATE', model_name='ware', model_key='document_files_app.ware',
                                   details={'cost': {'old': '41774177'}, 'price': {'old': '95'}})
        entries = ActivityLog.objects.filter(action='UPDATE')

        class Counting(tables.Column):
            def render(self, value):
                return f'{len(value)} changes'

        class Named(DluxTable):
            details = tables.Column()

            class Meta:
                model = ActivityLog
                fields = ('action', 'details')

        class Other(tables.Table):
            what = tables.Column(accessor='details')
            cost = tables.Column(accessor='details.cost.old')
            many = Counting(accessor='details')
            template = tables.TemplateColumn('{{ value.price.old }} by {{ record.action }}', accessor='details')
            action = tables.Column(accessor='action')

        for user, seen in ((self.seller, False), (self.buyer, True)):
            request = self.request(user)
            for table in (Named(entries, request=request), Other(entries, request=request),
                          Other(entries.values('action', 'details', 'model_key'), request=request)):
                text = str([[str(cell) for cell in row] for row in table.rows])
                self.assertIn('95', text)
                self.assertEqual('41774177' in text, seen, (user.username, text))
                self.assertNotIn('41774177' if not seen else 'nothing', text)
                if 'many' in table.columns.names():
                    self.assertIn('2 changes' if seen else '1 changes', text)
                    self.assertIn('95 by UPDATE', text)

    def test_the_models_own_order_does_not_tell(self):
        from dlux.utils.users import visible_rows

        third = Ware.objects.create(name='Desk', cost=500)
        table_class = _build_generic_table_class(Ware)
        with mock.patch.object(Ware._meta, 'ordering', ['cost']):
            for user, order in ((self.seller, [third, self.chair, self.lamp]), (self.buyer, [self.chair, third, self.lamp])):
                table = table_class(Ware.objects.all(), request=self.request(user))
                self.assertEqual([row.record for row in table.rows], order)
                self.assertEqual(list(visible_rows(user, Ware)), order)
                self.assertEqual(list(visible_rows(user, Ware, Ware.objects.order_by('name'))), [self.chair, third, self.lamp])

    def test_a_single_related_record_in_the_trash_is_named(self):
        from django.utils import timezone

        from dlux.models import Profile
        from dlux.utils import collect_related_objects

        name = str(Profile._meta.verbose_name)
        self.assertEqual(collect_related_objects(self.seller, user=self.buyer)[name], [str(self.seller.profile)])
        Profile._base_manager.filter(user=self.seller).update(deleted_at=timezone.now())
        self.assertFalse(Profile.objects.filter(user=self.seller).exists())
        seller = User.objects.get(pk=self.seller.pk)
        self.assertEqual(collect_related_objects(seller, user=self.buyer)[name], [str(seller.profile)])

    def test_a_strip_names_only_records_its_reader_may_see(self):
        config = {'default': str(self.buyer.pk), 'sources': [{'type': 'field', 'field': 'created_by'}]}
        for user, names in ((self.seller, ['seller']), (self.buyer, ['seller', 'buyer'])):
            tabs = build_ribbon_tabs(config, model=ActivityLog, request=self.request(user))
            self.assertEqual(sorted(tab.label for tab in tabs.items), sorted(names))

        def no_lamps(queryset, user):
            return queryset.exclude(name='Lamp') if queryset.model is Ware else queryset

        access.register_modal_queryset_filter(no_lamps)
        self.addCleanup(access.unregister_modal_queryset_filter, no_lamps)
        tabs = build_ribbon_tabs(
            {'sources': [{'type': 'field', 'field': 'ware'}]}, model=WareLine, request=self.request(self.seller))
        self.assertEqual([tab.label for tab in tabs.items], ['Chair'])

    def test_an_order_through_a_related_record_or_an_expression_does_not_tell(self):
        from dlux.utils.authorization import hides_order

        with mock.patch.object(Ware._meta, 'ordering', [Lower('supplier_note').desc()]):
            self.assertTrue(hides_order(self.seller, WareLine, 'ware'))
            self.assertTrue(hides_order(self.seller, WareLine, '-ware__lines__ware'))
            self.assertFalse(hides_order(self.seller, WareLine, 'ware_id'))
            self.assertFalse(hides_order(self.seller, WareLine, 'label'))
            self.assertFalse(hides_order(self.buyer, WareLine, 'ware'))

    def orders(self):
        """Orders a view may give: ``(name, rows, goes by a hidden field)``."""
        C, F, Q, V = Ware.objects, models.F, models.Q, models.Value
        line = WareLine.objects.filter(ware=models.OuterRef('pk'))
        same = C.filter(pk=models.OuterRef('pk'))
        return [
            ('a name', C.order_by('-cost'), True),
            ('an expression', C.order_by(Coalesce('cost', 0).desc()), True),
            ('an annotation', C.annotate(m=F('cost') * 2).order_by('-m'), True),
            ('an annotation of an annotation', C.annotate(m=F('cost') * 2).annotate(n=F('m') + 1).order_by(F('n').desc()), True),
            ('a condition', C.order_by(models.Case(models.When(cost__gt=50, then=1), default=0).desc()), True),
            ('a combined condition', C.order_by(models.Case(models.When(Q(price=1) | ~Q(cost=9), then=1), default=0)), True),
            ('an annotated condition', C.annotate(m=models.Case(models.When(cost__gt=50, then=V(1)), default=V(0))).order_by('m'), True),
            ('a subquery that gives it', C.annotate(m=models.Subquery(same.values('cost')[:1])).order_by('m'), True),
            ('a subquery that asks for it', C.order_by(models.Exists(same.filter(cost__gt=50)).desc()), True),
            ('a subquery that compares it', C.annotate(m=models.Exists(C.filter(price__lt=models.OuterRef('cost')))).order_by('m'), True),
            ('a window', C.annotate(m=models.Window(Rank(), order_by=F('cost').asc())).order_by('m'), True),
            ('a link hidden itself', Shelf.objects.annotate(m=F('best_ware__name')).order_by('m'), True),
            ('a number of hidden links', Shelf.objects.annotate(m=models.Count('labels')).order_by('-m'), True),
            ('the year of an annotation', C.annotate(m=F('cost')).order_by(models.Case(models.When(m__gt=50, then=1), default=0)), True),
            ('a range', C.order_by(models.Case(models.When(price__range=(F('cost') - 9, 100), then=1), default=0)), True),
            ('a filtered relation', C.annotate(few=models.FilteredRelation('lines', condition=Q(cost__gt=50))).order_by('few__label'), True),
            ('two subqueries deep', C.order_by(models.Exists(WareLine.objects.filter(models.Exists(
                ShelfLabel.objects.filter(pk__lt=models.OuterRef(models.OuterRef('cost'))))))), True),
            ('the first of a subquery', WareLine.objects.order_by(models.Case(models.When(
                ware__in=C.order_by('cost')[:1], then=1), default=0)), True),
            ('the order a subquery takes from its model', WareLine.objects.annotate(m=models.Subquery(
                C.filter(pk=models.OuterRef('ware')).order_by('cost').values('name'))).order_by('m'), True),
            ('raw SQL', C.order_by(RawSQL('cost + 1', ())), True),
            ('raw SQL in capitals', C.order_by(RawSQL('COST + 1', ())), True),
            ('a template', C.order_by(models.Func(F('price'), template='cost')), True),
            ('the table of a hidden link', Shelf.objects.annotate(m=models.Exists(
                Shelf.labels.through.objects.filter(shelf=models.OuterRef('pk')))).order_by('m'), True),
            ('raw names that lead on', WareLine.objects.extra(order_by=['ware__cost']), True),
            ('raw columns', C.extra(order_by=['-cost']), True),
            ('raw columns with their table', C.extra(order_by=['-document_files_app_ware.cost']), True),
            ('a link', WareLine.objects.order_by('-ware__cost'), True),
            ('a sum over a link', WareLine.objects.annotate(m=models.Sum('ware__cost')).order_by('m'), True),
            ('another field', C.order_by('-price'), False),
            ('another field, reversed', C.order_by('price').reverse(), False),
            ('another expression', C.annotate(m=F('price') * 2).order_by('-m', Lower('name')), False),
            ('a number of lines', C.annotate(m=models.Count('lines')).order_by('-m'), False),
            ('a subquery about something else', C.annotate(m=models.Subquery(line.values('label')[:1])).order_by('m'), False),
            ('a number of rows that a hidden field picks', C.filter(cost__gt=1).order_by('name'), False),
            ('raw columns of another field', C.extra(order_by=['-document_files_app_ware.price']), False),
            ('a filtered relation that tells nothing', C.annotate(some=models.FilteredRelation(
                'lines', condition=Q(lines__label__gt='a'))).order_by('some__label'), False),
            ('a count in a subquery', C.annotate(m=models.Subquery(
                line.values('ware').annotate(n=models.Count('pk')).values('n')[:1])).order_by('m'), False),
            ('by chance', C.order_by('?'), False),
        ]

    def test_an_order_of_the_view_does_not_tell_either(self):
        from dlux.utils.authorization import without_hidden_order
        from dlux.utils.row_order import split_order

        for name, rows, tells in self.orders():
            with self.subTest(name):
                list(rows)  # The order itself works.
                self.assertEqual(bool(split_order(partial(hidden_fields, self.seller), rows)[1]), tells)
                shown = without_hidden_order(self.seller, rows)
                self.assertEqual([row.pk for row in shown] if tells else shown is rows,
                                 sorted((row.pk for row in rows), reverse=True) if tells else True)
                self.assertIs(without_hidden_order(self.buyer, rows), rows)

    def test_the_rest_of_an_order_stays(self):
        from dlux.utils.authorization import without_hidden_order

        rows = without_hidden_order(self.seller, Ware.objects.order_by('-cost', 'name', Lower('supplier_note')))
        self.assertEqual(rows.query.order_by, ('name', '-pk'))
        with mock.patch.object(Ware._meta, 'ordering', ['cost', '-name']):
            self.assertEqual(without_hidden_order(self.seller, Ware.objects.all()).query.order_by, ('-name', '-pk'))

    def test_values_and_groups_keep_what_they_give(self):
        from dlux.utils.authorization import in_visible_order, without_hidden_order

        values = Ware.objects.order_by('-cost').values('name')
        self.assertCountEqual(in_visible_order(self.seller, values[:2]), list(values[:2]))
        # The hidden value itself is among them: what is left of the row must not come by it.
        Ware.objects.all().delete()
        names = [f'w{number}' for number in range(12)]
        for number, name in enumerate(names):
            Ware.objects.create(name=name, cost=number)
        shown = [row['name'] for row in in_visible_order(self.seller, Ware.objects.order_by('cost').values('cost', 'name')[:12])]
        self.assertCountEqual(shown, names)
        self.assertNotIn(shown, (names, names[::-1]))
        self.assertEqual(sorted(row['name'] for row in without_hidden_order(self.seller, values)), sorted(row['name'] for row in values))
        self.assertEqual(fetch_excel(self.request(self.seller), Ware.objects.order_by('-cost')[:2]).status_code, 200)

    def test_rows_that_were_read_keep_what_the_view_put_on_them(self):
        from dlux.utils.authorization import without_hidden_order

        rows = Ware.objects.order_by('cost')
        for row in rows:
            row.badge = 'seen'
        self.assertEqual([row.badge for row in without_hidden_order(self.seller, rows)], ['seen'] * len(rows))

    def test_lists_of_the_framework_itself_do_not_tell(self):
        from dlux.utils import collect_related_objects

        Ware.objects.all().delete()
        wares = [Ware.objects.create(name=name, cost=cost) for name, cost in (('mid', 50), ('top', 90), ('low', 10))]
        config = {'sources': [{'type': 'field', 'field': 'ware'}]}
        with mock.patch.object(Ware._meta, 'ordering', ['cost']):
            for user, names in ((self.buyer, ['low', 'mid', 'top']), (self.seller, ['low', 'top', 'mid'])):
                tabs = build_ribbon_tabs(config, model=WareLine, request=self.request(user))
                self.assertEqual([tab.label for tab in tabs.items], names)
        for ware in wares:
            WareLine.objects.create(label=ware.name, ware=wares[0])
        with mock.patch.object(WareLine._meta, 'ordering', ['ware__cost', 'label']):
            shown = list(collect_related_objects(wares[0], user=User.objects.get(pk=self.seller.pk)).values())
        self.assertEqual(shown, [['low', 'mid', 'top']])

    def test_a_combined_query_is_asked_in_every_part(self):
        from dlux.utils.authorization import in_visible_order

        def rows(**value):
            return Ware.objects.filter(name='Lamp').annotate(m=models.Value(0)).union(
                Ware.objects.exclude(name='Lamp').annotate(**value)).order_by('m')

        telling, plain = rows(m=models.F('cost')), rows(m=models.F('price'))
        self.assertIsInstance(in_visible_order(self.seller, telling), list)
        self.assertIs(in_visible_order(self.seller, plain), plain)
        self.assertIs(in_visible_order(self.buyer, telling), telling)

    def test_a_cell_of_linked_records_does_not_tell(self):
        labels = [ShelfLabel.objects.create(name=name) for name in ('b', 'c', 'a')]
        shelf = Shelf.objects.create(name='Top')
        shelf.labels.set(labels)

        class ShelfTable(tables.Table):
            marks = tables.ManyToManyColumn(accessor='labels')

            class Meta:
                model = Shelf
                fields = ('name', 'marks')

        self.addCleanup(access.field_permissions.cache_clear)
        hidden = {'name': 'is_superuser'}
        with mock.patch.object(Shelf, 'dlux_field_permissions', {}), \
                mock.patch.object(ShelfLabel, 'dlux_field_permissions', hidden, create=True), \
                mock.patch.object(ShelfLabel._meta, 'ordering', ['name']), \
                mock.patch('dlux.utils.row_order.declaring_models', return_value=(ShelfLabel, Ware)):
            access.field_permissions.cache_clear()
            cells = {user: str(ShelfTable(Shelf.objects.all(), request=self.request(user)).rows[0].get_cell('marks'))
                     for user in (self.seller, self.buyer)}
        self.assertEqual(cells[self.buyer], ', '.join(map(str, sorted(labels, key=lambda label: label.name))))
        self.assertEqual(cells[self.seller], ', '.join(map(str, reversed(labels))))

    def test_a_column_that_sorts_by_an_annotation(self):
        class WareTable(DluxTable):
            name = tables.Column(order_by=('m',))

            class Meta(DluxTable.Meta):
                model = Ware
                fields = ('name',)

        rows = Ware.objects.annotate(m=models.F('cost'))
        for user, sorts in ((self.seller, False), (self.buyer, True)):
            self.assertIs(WareTable(rows, request=self.request(user)).columns['name'].orderable, sorts)

    def test_files_and_tables_come_in_an_order_that_does_not_tell(self):
        Ware.objects.all().delete()
        for name, cost in (('mid', 50), ('top', 90), ('low', 10)):
            Ware.objects.create(name=name, cost=cost, contract=ContentFile(b'x', name=f'{name}.txt'))
        by_cost, entered = ['top', 'mid', 'low'], ['low', 'top', 'mid']

        class WareTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = Ware
                fields = ('name',)

        def sheet(rows, user):
            return [row[1] for row in load_workbook(BytesIO(fetch_excel(self.request(user), rows).content)).active.iter_rows(
                min_row=2, values_only=True)]

        def table(rows, user):
            return [row.record.name for row in WareTable(rows, request=self.request(user)).rows]

        wares = Ware.objects.order_by('-cost')
        # Its parts have no order of their own: Django 5.2 refuses that on SQLite.
        combined = Ware.objects.filter(name='mid').union(Ware.objects.exclude(name='mid')).order_by('-cost')
        for name, rows in (('all', wares), ('a slice', wares[:3]), ('combined', combined)):
            for read in (sheet, table):
                with self.subTest(name, read=read.__name__):
                    self.assertEqual(read(rows.all() if name == 'all' else rows, self.buyer), by_cost)
                    self.assertEqual(read(rows.all() if name == 'all' else rows, self.seller), entered)

    def test_a_grouped_list_keeps_its_groups(self):
        from dlux.utils.authorization import without_hidden_order

        Ware.objects.create(name='Lamp', cost=1, price=10)
        with mock.patch.object(Ware._meta, 'ordering', ['cost']):
            totals = Ware.objects.values('name').annotate(total=models.Sum('price'))
            self.assertEqual(sorted(row['total'] for row in without_hidden_order(self.seller, totals)), [20, 100])
            names = without_hidden_order(self.seller, Ware.objects.values_list('name', flat=True).distinct())
            self.assertEqual(sorted(names), ['Chair', 'Lamp'])

    def test_related_records_are_named_to_those_who_may_view_them(self):
        from dlux.utils import collect_related_objects

        def related(user):
            return list(collect_related_objects(self.lamp, user=User.objects.get(pk=user.pk)).values())

        self.assertEqual(related(self.seller), [['line Lamp']])
        self.seller.user_permissions.remove(Permission.objects.get(codename='view_wareline'))
        self.assertEqual(related(self.seller), [[]])
        self.assertEqual(related(self.buyer), [['line Lamp']])

        # A model without a view permission has nothing to ask for, unless it keeps its values out of the log.
        with mock.patch.object(WareLine._meta, 'default_permissions', ()):
            self.assertEqual(related(self.seller), [['line Lamp']])
            with mock.patch.object(WareLine, 'dlux_log_values', False, create=True):
                self.assertEqual(related(self.seller), [[]])

        def no_lines(queryset, user):
            return queryset.none() if queryset.model is WareLine and not user.is_superuser else queryset

        with mock.patch.object(WareLine, '__str__', side_effect=ValueError):
            self.assertEqual(related(self.buyer), [[]])
        self.seller.user_permissions.add(Permission.objects.get(codename='view_wareline'))
        access.register_modal_queryset_filter(no_lines)
        self.addCleanup(access.unregister_modal_queryset_filter, no_lines)
        self.assertEqual(related(self.seller), [[]])

    def test_ribbon_tabs_from_a_related_record_are_not_drawn(self):
        for user, keys in ((self.seller, []), (self.buyer, ['a', 'b'])):
            tabs = build_ribbon_tabs(
                {'sources': [{'type': 'field', 'field': 'ware__grade'}]}, model=WareLine, request=self.request(user))
            self.assertEqual([tab.key for tab in tabs.items], keys)
        for user, labels in ((self.seller, ['Lamp', 'Chair']), (self.buyer, ['41774177', '9'])):
            tabs = build_ribbon_tabs(
                {'sources': [{'type': 'field', 'field': 'ware', 'label_attr': 'cost'}]}, model=WareLine, request=self.request(user))
            self.assertEqual([tab.label for tab in tabs.items], labels)

    def test_a_translated_name_without_a_column_of_its_own_stops_no_file(self):
        with mock.patch.object(Ware, 'dlux_field_permissions', {'title': 'is_superuser'}), \
                mock.patch.object(Ware, 'translated_fields', ['title'], create=True):
            field_permissions.cache_clear()
            self.addCleanup(field_permissions.cache_clear)
            self.assertTrue(media_decision(self.request(self.seller), 'elsewhere/free.txt'))

    def test_a_replaced_file_in_a_folder_named_after_the_record_stays_refused(self):
        from dlux.files.media import _upload_folder, upload_folder

        field = Ware._meta.get_field('contract')
        _upload_folder.cache_clear()
        self.addCleanup(_upload_folder.cache_clear)
        with mock.patch.object(field, 'upload_to', lambda ware, name: f'deals/{ware.name.lower()}/{name}'):
            Ware.objects.filter(pk=self.lamp.pk).update(contract='deals/lamp/two.txt')
            for name in ('deals/lamp/two.txt', 'deals/lamp/one.txt', 'deals/old name/one.txt'):
                self.assertFalse(media_decision(self.request(self.seller), name), name)
                self.assertTrue(media_decision(self.request(self.buyer), name), name)
            self.assertTrue(media_decision(self.request(self.seller), 'elsewhere/lamp/free.txt'))
        _upload_folder.cache_clear()
        with mock.patch.object(field, 'upload_to', lambda ware, name: f'ware_{ware.name}/{name}'):
            self.assertFalse(media_decision(self.request(self.seller), 'ware_Lamp/one.txt'))
            self.assertTrue(media_decision(self.request(self.seller), 'elsewhere/one.txt'))
        _upload_folder.cache_clear()
        # The first letter is no whole text, so no folder is known in advance.
        with mock.patch.object(field, 'upload_to', lambda ware, name: f'wares/{ware.name[0]}/{name}'):
            self.assertIsNone(upload_folder(Ware, 'contract', True))
        _upload_folder.cache_clear()
        with mock.patch.object(field, 'upload_to', lambda ware, name: f'{ware.name}-{ware.grade}/{name}'):
            # Any folder could be one of this field: only its current files are known.
            self.assertTrue(media_decision(self.request(self.seller), 'elsewhere/free.txt'))
            self.assertFalse(media_decision(self.request(self.seller), 'deals/lamp/two.txt'))

    def test_the_history_of_a_hidden_file_is_not_listed(self):
        from django.contrib.contenttypes.models import ContentType

        from dlux.models import FileVersion

        kind = ContentType.objects.get_for_model(Ware)
        rows = [FileVersion.objects.create(
            content_type=kind, object_id=self.lamp.pk, field_name=name, version_number=number,
            active_name_before=f'wares/{name}.pdf') for number, name in enumerate(('contract', 'removed:contract', 'photo'), 1)]
        for user, statuses in ((self.seller, [404, 404, 200]), (self.buyer, [200, 200, 200])):
            found = []
            for row in rows:
                try:
                    found.append(get_model_details(self.request(user), 'dlux', 'fileversion', str(row.pk)).status_code)
                except Http404:
                    found.append(404)
            self.assertEqual(found, statuses)

    def test_a_sticky_form_starts_without_them(self):
        from dlux.utils.crud import sticky_form_initial

        fields = {'cost': 'cost', 'name': 'name', 'twice': lambda ware: ware.price * 2}
        with mock.patch('dlux.utils.crud.sticky_forms_enabled', return_value=True):
            self.assertEqual(sticky_form_initial(self.request(self.seller), Ware, fields), {'name': 'Chair', 'twice': 40})
            self.assertEqual(sticky_form_initial(self.request(self.buyer), Ware, fields)['cost'], 9)

    def test_the_log_of_a_download_leaves_them_out_for_everybody(self):
        self.lamp.contract.save('deal.txt', ContentFile(b'deal'))
        self.addCleanup(self.lamp.contract.storage.delete, self.lamp.contract.name)
        with mock.patch.object(Ware, 'number', 'SECRETNO', create=True), \
                mock.patch('dlux.utils.authorization.field_permissions', return_value={'number': ('is_superuser',)}):
            answer = fetch_file(self.request(self.buyer), self.lamp)
        self.assertIn('SECRETNO', answer['Content-Disposition'])
        entry = ActivityLog.objects.filter(action='DOWNLOAD').latest('pk')
        self.assertNotIn('SECRETNO', str(entry.details))
        self.assertEqual(entry.details['filename'], f'Ware_Contract_{self.lamp.pk}.txt')

    def test_an_excel_file_of_notices_follows_the_reader(self):
        from openpyxl import load_workbook

        DluxNotification.objects.create(
            title='Lamp', source_model_key='document_files_app.ware',
            metadata={'details': {'cost': {'old': '41774177', 'new': '4200'}, 'price': {'old': '1', 'new': '95'}}})
        for user, seen in ((self.seller, False), (self.buyer, True)):
            answer = fetch_excel(self.request(user), DluxNotification.objects.all())
            text = str(list(load_workbook(BytesIO(answer.content)).active.values))
            self.assertIn('95', text)
            self.assertEqual('41774177' in text, seen)

    def test_notices_ask_for_their_reader_once(self):
        request = self.request(self.seller)
        states = [DluxNotificationState.objects.create(user=self.seller, notification=DluxNotification.objects.create(
            title='Lamp', source_model_key='auth.group', metadata={'details': {'name': {'old': 'a', 'new': 'b'}}})) for _ in range(3)]
        states = list(DluxNotificationState.objects.select_related('notification').filter(pk__in=[state.pk for state in states]))
        serialize_notification_state(states[0], request)  # The settings and the reader's permissions, once.
        with self.assertNumQueries(0):
            for state in states:
                serialize_notification_state(state, request)

    def _window_form(self, form_class, data=None, **kwargs):
        from dlux.views.sections import DynamicModalManagerView

        view = DynamicModalManagerView()
        view.request, view.kwargs = self.request(self.seller), {}
        return view._build_form(form_class, *([data] if data is not None else ()), **kwargs)

    def test_a_projects_form_reports_a_rule_with_a_hidden_field(self):
        class ShelfForm(forms.ModelForm):
            class Meta:
                model = Shelf
                fields = ['name', 'code']

        class WareForm(forms.ModelForm):
            class Meta:
                model = Ware
                fields = ['name', 'cost', 'margin']

            def clean(self):
                self.add_error('margin', 'Too low.')

        Shelf.objects.create(name='Top')
        form = self._window_form(ShelfForm, {'name': 'Top'})
        self.assertEqual(list(form.errors), ['__all__'])
        self.assertTrue(self._window_form(ShelfForm, {'name': 'Low'}).is_valid())
        wrong = ValidationError({'cost': 'Above the price.', 'name': 'No.'})
        with mock.patch.object(Ware, 'clean', side_effect=wrong):
            form = self._window_form(WareForm, {'name': 'Lamp'}, instance=self.lamp)
            self.assertEqual(form.errors, {'__all__': ['Too low.', 'Above the price.'], 'name': ['No.']})

    def test_a_form_built_by_a_wrapper_loses_them_too(self):
        class WareForm(forms.ModelForm):
            hide_fields = 'the form\'s own'

            class Meta:
                model = Ware
                fields = ['name', 'cost']

        class Wrapper:
            def __new__(cls, *args, **kwargs):
                return WareForm(*args, **kwargs)

        WareForm.base_fields['name'].label = 'What it is'
        for form_class in (Wrapper, lambda *args, **kwargs: WareForm(*args, **kwargs), WareForm):
            form = self._window_form(form_class, {'name': 'Lamp', 'cost': 1}, instance=self.lamp)
            self.assertEqual(list(form.fields), ['name'])
            self.assertEqual(form.fields['name'].label, 'What it is')
            form.save()
            self.lamp.refresh_from_db()
            self.assertEqual(self.lamp.cost, 41774177)

    def test_a_rule_on_a_field_that_is_in_no_form_stays_skipped(self):
        class WareForm(forms.ModelForm):
            class Meta:
                model = Ware
                fields = ['name', 'margin']

        rule = models.CheckConstraint(condition=models.Q(cost__gt=0), name='cost_is_known')
        with mock.patch.object(Ware._meta, 'constraints', [rule]):
            self.assertTrue(self._window_form(WareForm, {'name': 'New'}).is_valid())

    def test_only_the_field_goes_from_a_layout(self):
        from crispy_forms.bootstrap import Alert
        from crispy_forms.helper import FormHelper
        from crispy_forms.layout import Div, Layout
        from crispy_forms.utils import render_crispy_form

        from dlux.forms.builders import build_settings_toggle_field

        def layout(form):
            return Layout(
                Alert('PRICES INCLUDE TAX'), 'name', Div(css_id='live-total'), Div(Div('cost'), css_id='cost-box'),
                build_settings_toggle_field(form, 'margin', css_class='margin-box') if 'margin' in form.fields else '')

        class Plain(forms.ModelForm):
            class Meta:
                model = Ware
                fields = ['name', 'cost', 'margin']

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.helper = FormHelper()
                self.helper.layout = layout(self)

        class Property(forms.ModelForm):
            class Meta(Plain.Meta):
                pass

            @property
            def helper(self):
                helper = FormHelper()
                helper.layout = layout(self)
                return helper

        for form_class in (Plain, Property):
            form = self._window_form(form_class, instance=self.lamp)
            self.assertIsInstance(form, form_class)
            page = render_crispy_form(form)
            for kept in ('PRICES INCLUDE TAX', 'live-total', 'name="name"'):
                self.assertIn(kept, page, form_class)
            for gone in ('cost', 'margin'):
                self.assertNotIn(gone, page, form_class)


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

    def test_a_path_counts_at_every_step(self):
        nobody = SimpleNamespace(is_authenticated=True, is_superuser=False, has_perm=lambda permission: False)
        for model, path in (
                (Ware, 'cost'), (Ware, '-cost'), (Ware, 'cost__gte'), (Ware, 't_cost'), (Ware, 'get_grade_display'),
                (WareLine, 'ware.cost'), (WareLine, 'ware__margin'), (WareLine, 'ware.get_grade_display'),
                (Ware, 'lines.first.ware.cost'), (WareLine, 'some_method.cost'), (ActivityLog, 'details.cost.old'),
                (ActivityLog, 'content_object__cost'), (Shelf, 'best_ware'), (Shelf, 'best_ware_id'), (Shelf, 'best_ware__name'),
                (Ware, 'shelf_set.all'), (Ware, 'shelf__name')):
            self.assertTrue(hides_path(nobody, model, path), path)
        for model, path in (
                (Ware, 'price'), (Ware, 'price__cost'), (Ware, ''), (Ware, None), (WareLine, 'ware'), (WareLine, 'ware__name'),
                (WareLine, 'cost'), (Ware, 'lines.first.label'), (Ware, 'get_absolute_url'), (ActivityLog, 'details.price')):
            self.assertFalse(hides_path(nobody, model, path), path)

    @isolate_apps('dlux')
    def test_a_field_is_asked_by_its_own_name_first(self):
        class Supplier(models.Model):
            dlux_field_permissions = {'secret': 'x.see', 'tax': 'x.see', 'shirt': 'x.see'}
            secret = models.CharField(max_length=5, blank=True)
            tax = models.IntegerField(default=0)
            tax_id = models.CharField(max_length=5, blank=True)
            shirt = models.IntegerField(default=0)
            t_shirt = models.IntegerField(default=0)

            class Meta:
                app_label = 'dlux'

        class Match(models.Model):
            first = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name='+')

            class Meta:
                app_label = 'dlux'

        nobody = SimpleNamespace(is_authenticated=True, is_superuser=False, has_perm=lambda permission: False)
        with mock.patch('dlux.utils.authorization.declaring_models', return_value=(Supplier,)):
            self.assertTrue(hides_path(nobody, Match, 'first.secret'))
            self.assertTrue(hides_path(nobody, Supplier, 'tax'))
            for name in ('tax_id', 't_shirt'):
                self.assertFalse(hides_path(nobody, Supplier, name), name)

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

    def _ids(self, *models_):
        self.forget()
        field_permissions.cache_clear()
        self.addCleanup(field_permissions.cache_clear)
        with mock.patch('dlux.access_checks.declaring_models', return_value=models_):
            return [message.id for message in check_field_permissions()]

    def test_the_check_names_what_hides_nothing_or_too_little(self):
        class Child(Ware):
            dlux_field_permissions = {'price': 'x.see'}

            class Meta:
                app_label = 'field_permission_checks'
                proxy = True

        self.assertEqual(self._ids(Child), ['dlux.W404'])  # Its other fields are declared on Ware.
        with mock.patch.object(Ware, 'dlux_field_permissions', {'lines': 'x.see'}):
            self.assertEqual(self._ids(Ware), ['dlux.E401'])
        with mock.patch.object(Ware._meta, 'ordering', ['-cost']):
            self.assertEqual(self._ids(Ware), ['dlux.W405'])
        self.assertEqual(self._ids(Ware), [])
