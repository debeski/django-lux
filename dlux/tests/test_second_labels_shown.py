"""Second labels on the pages: tables, linked records, the window of a record, Excel files, a project's own template, and what never tells one."""
import ast
import json
from io import BytesIO
from pathlib import Path
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_tables2 as tables
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.http import HttpResponse
from django.template import Context, Template
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from openpyxl import load_workbook

import dlux
from dlux import second_labels
from dlux.api.second_label import suggestion
from dlux.api.introspection import get_last_entry, get_model_details
from dlux.fetcher import fetch_excel
from dlux.middleware import _thread_locals
from dlux.models import ActivityLog, SystemSettings
from dlux.search import search_data
from dlux.second_labels import read_ahead, say, text_of, write
from dlux.tables import DluxTable
from dlux.templatetags.dlux_translation import format_log_details, render_log_details_panel
from dlux.tests.document_files_app.models import Imprint, Press, Shelf, ShelfLabel, Volume, Ware
from dlux.tests.test_second_labels import SecondLabelTests
from dlux.urls import urlpatterns as dlux_urls
from dlux.utils import _build_generic_detail_context, _build_generic_table_class
from dlux.utils.config import clear_system_config_cache
from dlux.utils.table_fields import TableFields
from dlux.views.sections import DynamicModalManagerView

User = get_user_model()
NORTH, SOUTH, ATLAS = 'مطبعة الشمال', 'مطبعة الجنوب', 'أطلس'


class VolumeTable(DluxTable):
    press_name = tables.Column(accessor='press__name', linkify=lambda record: f'/press/{record.press_id}/')
    loud = tables.Column(accessor='title')
    drawn = tables.TemplateColumn('{{ record.title }}', accessor='title')

    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'number', 'press', 'press_name', 'loud', 'drawn', 'worth')

    def render_loud(self, value):
        return value.upper()


class ShortTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('number',)


class UserActivityLogDetails(DluxTable):
    class Meta(DluxTable.Meta):
        model = ActivityLog
        fields = ('details',)


def volumes(request, table=VolumeTable):
    table = table(Volume.objects.select_related('press').order_by('number'), request=request)
    return HttpResponse(Template('{% load django_tables2 %}<main id="mainContent">{% render_table table %}</main>').render(
        Context({'request': request, 'table': table})))


urlpatterns = [*dlux_urls, path('volumes/', volumes), path('manager/<app_label>/<model_name>/<pk>/', DynamicModalManagerView.as_view(manager=True)), path('short/', volumes, {'table': ShortTable})]


class ShownTests(SecondLabelTests):
    def setUp(self):
        super().setUp()
        self.turn_on({
            'document_files_app.press': {'name': 'hand'}, 'document_files_app.volume': {'title': 'suggest'},
            'document_files_app.ware': {'name': 'auto', 'supplier_note': 'suggest'}, 'document_files_app.shelflabel': {'name': 'hand'},
            'document_files_app.lentvolume': {'name': 'hand'}, 'document_files_app.paper': {'title': 'hand'},
        })
        self.addCleanup(self._sign_out)
        self.press = Press.objects.create(name='North Press', rank=2)
        write(self.press, 'name', 'ar', NORTH)

    @staticmethod
    def _sign_out():
        for name in ('user', 'request'):
            if hasattr(_thread_locals, name):
                delattr(_thread_locals, name)

    def request(self, language='ar', user=None, address='/'):
        request = RequestFactory().get(address)
        request.user, request.session = user or self.admin, {'lang': language}
        _thread_locals.user, _thread_locals.request = request.user, request
        second_labels.fields_on(Volume)  # Reads the settings of the site, once for each request.
        return request

    def seller(self):
        """May see wares, not the note of their supplier."""
        seller, _made = User.objects.get_or_create(username='seller')
        seller.user_permissions.add(*Permission.objects.filter(codename__in=['view_ware', 'view_activitylog']))
        return User.objects.get(pk=seller.pk)


class TableTests(ShownTests, TestCase):
    def setUp(self):
        super().setUp()
        self.volume = Volume.objects.create(title='Atlas', number=7, press=self.press)
        write(self.volume, 'title', 'ar', ATLAS)

    def cells(self, table):
        row = table.paginated_rows[0]
        return {name: str(row.get_cell(name)) for name in table.columns.names()}

    def test_a_column_shows_the_language_of_the_page_and_the_projects_drawing_wins(self):
        cells = self.cells(VolumeTable(Volume.objects.all(), request=self.request()))
        self.assertEqual((cells['title'], cells['press']), (ATLAS, NORTH))
        self.assertHTMLEqual(cells['press_name'], f'<a href="/press/{self.press.pk}/">{NORTH}</a>')
        self.assertEqual((cells['loud'], cells['drawn'], cells['number']), ('ATLAS', 'Atlas', '7'))
        cells = self.cells(VolumeTable(Volume.objects.all(), request=self.request('en')))
        self.assertEqual((cells['title'], cells['press']), ('Atlas', 'North Press'))

    def test_a_text_is_escaped(self):
        write(self.volume, 'title', 'ar', '<b>أطلس</b>')
        self.assertEqual(self.cells(VolumeTable(Volume.objects.all(), request=self.request()))['title'], '<b>أطلس</b>')
        page = VolumeTable(Volume.objects.all(), request=self.request()).as_html(self.request())
        self.assertIn('&lt;b&gt;أطلس&lt;/b&gt;', page)
        self.assertNotIn('<b>أطلس</b>', page)

    def test_a_page_costs_one_query_for_each_model_whatever_its_length(self):
        def queries(entries):
            self.turn_on(entries)
            request = self.request()
            table = VolumeTable(Volume.objects.select_related('press').order_by('number'), request=request, dlux_show_footer=False)
            with CaptureQueriesContext(connection) as asked:
                drawn = [[str(row.get_cell(name)) for name in ('title', 'press', 'press_name')] + [table.row_attrs['data-dlux-actions'](row.record)]
                         for row in table.paginated_rows]
            return len(asked), drawn

        on = {'document_files_app.press': {'name': 'hand'}, 'document_files_app.volume': {'title': 'suggest'}}
        for number in range(30):
            press = Press.objects.create(name=f'Press {number}')
            write(press, 'name', 'ar', f'مطبعة {number}')
            write(Volume.objects.create(title=f'Book {number}', number=10 + number, press=press), 'title', 'ar', f'كتاب {number}')
        without, _drawn = queries({})
        count, drawn = queries(on)
        self.assertEqual(count, without + 2)
        self.assertEqual([row[:3] for row in drawn][-1], ['كتاب 29', 'مطبعة 29', f'<a href="/press/{press.pk}/">مطبعة 29</a>'])
        # The title of the record's window is what its row menu says.
        self.assertIn('كتاب 29', json.loads(drawn[-1][3])[0]['data']['name'])

    def test_a_linked_record_that_is_written_with_more_than_a_field_stays(self):
        self.request()
        with mock.patch.object(Press, '__str__', lambda press: f'{press.name} ({press.rank})'):
            cells = self.cells(VolumeTable(Volume.objects.all(), request=self.request()))
            self.assertEqual((cells['press'], text_of(self.admin, self.press)), ('North Press (2)', 'North Press (2)'))

    def test_a_hidden_field_leads_to_no_text(self):
        write(ware := Ware.objects.create(name='Lamp', supplier_note='Zanzibar traders'), 'supplier_note', 'ar', 'زنجبار')
        write(ware, 'name', 'ar', 'مصباح')
        table_class = _build_generic_table_class(Ware)
        self.assertIn('زنجبار', table_class(Ware.objects.all(), request=self.request()).as_html(self.request()))
        request = self.request(user=self.seller())
        page = table_class(Ware.objects.all(), request=request).as_html(request)
        self.assertIn('مصباح', page)
        self.assertNotIn('زنجبار', page)

    def test_rows_that_are_no_records_and_records_without_a_table(self):
        rows = [{'title': 'Atlas', 'number': 7, 'press': None, 'worth': 0}]
        self.assertEqual(self.cells(VolumeTable(rows, request=self.request()))['title'], 'Atlas')
        self.assertEqual(self.cells(VolumeTable([self.volume], request=self.request()))['title'], ATLAS)
        self.request()
        self.assertEqual(self.cells(VolumeTable(Volume.objects.all()))['title'], ATLAS)

    def test_a_field_of_a_parent_table(self):
        imprint = Imprint.objects.create(name='North Press', motto='Onward')
        write(imprint, 'name', 'ar', NORTH)
        table = _build_generic_table_class(Imprint)(Imprint.objects.all(), request=self.request())
        self.assertEqual(self.cells(table)['name'], NORTH)

    def test_what_we_draw_is_no_drawing_of_the_project(self):
        # Else the name of a file, which holds the original, would be taken for one that the page keeps back.
        table = VolumeTable(Volume.objects.all(), request=self.request())
        self.assertFalse(TableFields(table).keeps_value(self.volume, 'title', 'Atlas'))
        self.assertTrue(table.render_title.dlux_second)

    def test_pages_of_a_project_read_together_and_print_one(self):
        others = [Volume.objects.create(title=f'Book {number}') for number in range(20)]
        page = Template('{% load dlux_translation %}{% second_labels rows %}{% for row in rows %}{{ row|second:"title" }},{% endfor %}')
        self.request()
        rows = Volume.objects.order_by('pk')
        with self.assertNumQueries(2):
            self.assertEqual(page.render(Context({'rows': rows})), ','.join([ATLAS, *(one.title for one in others)]) + ',')
        alone = Template('{% load dlux_translation %}{{ row|second:"title" }} {{ row.press|second }} {{ row|second:"number" }} {{ none|second:"x" }}{{ none|second }}')
        self.request()
        with self.assertNumQueries(2):
            self.assertEqual(alone.render(Context({'row': self.volume, 'none': ''})), f'{ATLAS} {NORTH} 7 ')

    def test_what_was_read_goes_by_the_original_and_by_what_is_written(self):
        self.request()
        read_ahead(self.admin, [self.volume])
        with self.assertNumQueries(0):
            read_ahead(self.admin, [self.volume, Volume(pk=self.volume.pk)])
        self.volume.title = 'Globe'
        self.assertEqual(say(self.admin, self.volume, 'title'), 'Globe')
        self.volume.title = 'Atlas'
        with self.assertNumQueries(0):
            self.assertEqual(say(self.admin, self.volume, 'title'), ATLAS)
        write(self.volume, 'title', 'ar', 'أطلس العالم')
        self.assertEqual(say(self.admin, self.volume, 'title'), 'أطلس العالم')
        self.assertEqual(say(self.admin, Volume(title='Atlas'), 'title'), 'Atlas')

    def test_what_was_read_for_one_person_or_language_is_not_there_for_another(self):
        write(ware := Ware.objects.create(name='Lamp', supplier_note='Zanzibar traders'), 'supplier_note', 'ar', 'زنجبار')
        request = self.request()
        self.assertEqual(say(self.admin, ware, 'supplier_note'), 'زنجبار')
        self.assertEqual(say(self.seller(), ware, 'supplier_note'), 'Zanzibar traders')
        request.session['lang'] = 'en'
        self.assertEqual(say(self.admin, ware, 'supplier_note'), 'Zanzibar traders')

    def test_a_record_that_was_read_without_its_field_does_not_answer_for_the_others(self):
        self.request()
        read_ahead(self.admin, [Volume.objects.defer('title').get()])
        self.assertEqual(say(self.admin, Volume.objects.get(), 'title'), ATLAS)

    def test_a_list_that_was_read_without_the_field_of_str_asks_no_more_for_each_row(self):
        for number in range(5):
            write(Volume.objects.create(title=f'Book {number}'), 'title', 'ar', f'كتاب {number}')
        for rows in (Volume.objects.only('number'), Volume.objects.defer('title')):
            request = self.request()
            table = VolumeTable(rows.order_by('pk'), request=request)
            records = [row.record for row in table.paginated_rows]
            with CaptureQueriesContext(connection) as asked:
                named = [table.get_dlux_record_name(record) for record in records]
            self.assertEqual(named, [ATLAS, *(f'كتاب {number}' for number in range(5))])
            self.assertEqual(len([one for one in asked if 'dlux_secondlabel' in one['sql']]), 1)

    def test_a_field_that_was_left_out_and_says_nothing_here_is_not_read(self):
        write(Ware.objects.create(name='Lamp', supplier_note='Zanzibar traders'), 'supplier_note', 'ar', 'زنجبار')
        self.request()
        ware = Ware.objects.defer('supplier_note').get()
        with self.assertNumQueries(1):
            self.assertEqual(text_of(self.admin, ware), 'Lamp')

    def test_an_emptied_text_shows_the_original(self):
        write(self.volume, 'title', 'ar', '')
        self.request()
        self.assertEqual((text_of(self.admin, self.volume), say(self.admin, self.volume, 'title')), ('Atlas', 'Atlas'))

    def test_many_records_are_asked_for_in_parts(self):
        records = [self.volume] * 3 + [Volume(pk=self.volume.pk + 1 + number, title='Atlas') for number in range(1200)]
        with self.assertNumQueries(3):
            self.assertEqual(second_labels.read(self.admin, records, language='ar'), {(place, 'title'): ATLAS for place in range(3)})


class ExcelTests(ShownTests, TestCase):
    def setUp(self):
        super().setUp()
        for number in range(3):
            volume = Volume.objects.create(title=f'Book {number}', number=number, press=self.press)
            write(volume, 'title', 'ar', f'كتاب {number}')

    def rows(self, response):
        body = response.content if hasattr(response, 'content') else b''.join(response)
        return [list(row) for row in load_workbook(BytesIO(body)).active.iter_rows(values_only=True)]

    def test_the_file_of_a_view(self):
        rows = Volume.objects.order_by('number')
        named = self.rows(fetch_excel(self.request(), rows, columns=('number', 'title', 'press', 'press__name')))
        self.assertEqual(named[1:], [[number, f'كتاب {number}', NORTH, NORTH] for number in range(3)])
        whole = self.rows(fetch_excel(self.request(), rows))
        self.assertIn('كتاب 1', whole[2])
        self.assertIn(NORTH, whole[2])
        self.assertEqual(self.rows(fetch_excel(self.request('en'), rows, columns=('title',)))[1:], [['Book 0'], ['Book 1'], ['Book 2']])
        as_dicts = fetch_excel(self.request(), rows.values('title'), columns=('title',))
        self.assertEqual(self.rows(as_dicts)[1], ['Book 0'])

    @override_settings(ROOT_URLCONF=__name__)
    def test_the_download_of_a_list_says_what_the_screen_says(self):
        def download(address='/volumes/', **setting):
            row = SystemSettings.load()
            row.tables_config = {**row.tables_config, 'downloads': {'document_files_app.volume': {'offer': ['excel_page'], **setting}}}
            row.save()
            clear_system_config_cache()
            self.client.force_login(self.admin)
            session = self.client.session
            session['lang'] = 'ar'
            session.save()
            return self.rows(self.client.get(f'{address}?dlux_download=excel_page'))

        self.assertEqual([row[:5] for row in download()[1:]], [[f'كتاب {number}', number, NORTH, NORTH, f'BOOK {number}'] for number in range(3)])
        # A column of the list, a field that the list does not show, and a linked record.
        self.assertEqual(download(columns=['title', 'press__name', 'press'])[1:], [[f'كتاب {number}', NORTH, NORTH] for number in range(3)])
        with mock.patch('dlux.utils.table_fields.fields_elsewhere', return_value=set()):
            short = download('/short/', columns=['number', 'title', 'press'])
        self.assertEqual(short[1:], [[number, f'كتاب {number}', NORTH] for number in range(3)])


class WindowTests(ShownTests, TestCase):
    def fields(self, record, language='ar', user=None):
        request = self.request(language, user)
        return {field['label'].lower(): field for field in _build_generic_detail_context(record, request)}

    def test_the_page_language_first_and_the_others_below(self):
        volume = Volume.objects.create(title='Atlas', press=self.press)
        write(volume, 'title', 'ar', ATLAS, by_person=False)
        volume.labels.add(label := ShelfLabel.objects.create(name='Rare'))
        write(label, 'name', 'ar', 'نادر')
        with mock.patch('dlux.utils.crud.resolve_detail_field_label', lambda instance, field, **kwargs: field.name):
            shown = self.fields(volume)
            self.assertEqual((shown['title']['value'], shown['press']['value'], shown['labels']['value']), (ATLAS, NORTH, 'نادر'))
            self.assertEqual(shown['title']['note'], 'أضيف تلقائياً')
            self.assertEqual([(one['language'], one['text'], one['note']) for one in shown['title']['others']], [('en', 'Atlas', '')])
            shown = self.fields(volume, 'en')
            self.assertEqual((shown['title']['value'], shown['title']['note']), ('Atlas', ''))
            self.assertEqual(shown['title']['others'], [
                {'language': 'ar', 'label': shown['title']['others'][0]['label'], 'text': ATLAS, 'note': 'added automatically'}])
            volume.title = 'Globe'  # Out of date: only the original.
            self.assertNotIn('others', self.fields(volume, 'en')['title'])

    def test_the_window_draws_it(self):
        volume = Volume.objects.create(title='Atlas', press=self.press)
        write(volume, 'title', 'ar', '<i>أطلس</i>')
        self.client.force_login(self.admin)
        address = reverse('modal_manager', kwargs={'app_label': 'document_files_app', 'model_name': 'volume', 'pk': volume.pk})
        page = self.client.get(address, {'action': 'view'}).json()['html']
        self.assertIn('العربية: <bdi lang="ar">&lt;i&gt;أطلس&lt;/i&gt;</bdi>', page)

    def test_many_linked_records_are_read_together(self):
        volume = Volume.objects.create(title='Atlas')

        def queries():
            self.request()
            with CaptureQueriesContext(connection) as asked:
                self.fields(volume)
            return len(asked)

        volume.labels.add(ShelfLabel.objects.create(name='Rare'))
        queries()
        one = queries()
        volume.labels.add(*(ShelfLabel.objects.create(name=f'Label {number}') for number in range(5)))
        self.assertEqual(queries(), one)

    @override_settings(ROOT_URLCONF=__name__)
    def test_the_heading_of_a_window_that_opens_in_another(self):
        self.client.force_login(self.admin)
        session = self.client.session
        session['lang'] = 'ar'
        session.save()
        page = self.client.get(f'/manager/document_files_app/press/{self.press.pk}/', {'action': 'view'}).json()['html']
        self.assertRegex(page, f'<h1[^>]*>{NORTH}</h1>')

    def test_the_details_of_a_section_entry(self):
        self.turn_on({'document_files_app.shelf': {'name': 'hand'}, 'document_files_app.ware': {'name': 'hand'}})
        ware = Ware.objects.create(name='Lamp')
        shelf = Shelf.objects.create(name='Top', best_ware=ware)
        write(shelf, 'name', 'ar', 'العلوي')
        write(ware, 'name', 'ar', 'مصباح')
        self.client.force_login(self.admin)
        session = self.client.session
        session['lang'] = 'ar'
        session.save()
        details = self.client.get(reverse('get_section_details'), {'model': 'shelf', 'pk': shelf.pk}).json()
        self.assertEqual(details['title'], 'العلوي')
        self.assertLessEqual({'العلوي', 'مصباح'}, set(details['fields'].values()))


class NobodyTellsTests(ShownTests, TestCase):
    """A reader that forgets to ask who may see a field would tell its text."""

    #: Each function that asks what is hidden from somebody, and what it does with a text in another language:
    #: "text" shows it, "original" shows the field as it is stored, "none" shows no value.
    READERS = {
        'api/automatic_labels.py': {'add_automatic_labels': 'none'},
        'api/introspection.py': {'_serialize_instance': 'original'},
        'api/label_records.py': {'_field': 'original'},
        'api/save_order.py': {'_may_order': 'none'},
        'api/second_label.py': {'suggestion': 'text'},
        'fetcher.py': {'_chosen_columns': 'text', 'cell': 'text', 'fetch_excel': 'text', 'fetch_file': 'original'},
        'files/list_access.py': {'example_names': 'original'},
        'files/media.py': {'_field_hidden': 'none', 'refused_media': 'none'},
        'files/views.py': {'can_access': 'none', 'document_file_context': 'none'},
        'forms/second_labels.py': {'_settings_of': 'text'},
        'notifications.py': {'serialize_notification_state': 'original'},
        'ocr/service.py': {'_searched_fields': 'none'},
        'patches.py': {'_changes_column': 'text', '_without_hidden_columns': 'none', 'render': 'text'},
        'reports/export.py': {'build_model_entries_xlsx': 'original', 'get_report_entry_fields': 'none'},
        'ribbon/tabs.py': {'_relation_label': 'original', '_source_hidden': 'none'},
        'search.py': {'_person_names': 'text', '_searchable_fields': 'text'},
        'second_labels.py': {'_rows': 'text', '_main_row': 'text', 'search_q': 'text', 'window_texts': 'text'},
        'templatetags/dlux_tags.py': {'dlux_audit_trail': 'none'},
        'templatetags/dlux_translation.py': {'format_log_details': 'text', 'render_log_details_panel': 'text'},
        'utils/crud.py': {
            '_build_generic_detail_context': 'text', '_build_generic_filter_class': 'original', '_hidden': 'original',
            'collect_related_objects': 'original', 'sticky_form_initial': 'original'},
        'utils/discovery.py': {'hide_form_fields': 'none'},
        'utils/download_words.py': {'download_choices': 'none', 'entry': 'none'},
        'utils/file_names.py': {'_number_of': 'original', '_project_name': 'original', '_values': 'original', 'file_fields': 'none'},
        'utils/record_values.py': {'shows': 'none'},
        'utils/sections.py': {'_create_minimal_instance_from_post': 'none'},
        'utils/table_downloads.py': {'excel_columns': 'text', 'has_files': 'none'},
        'utils/users.py': {'_without_hidden_files': 'none'},
        'views/sections.py': {'add_subsection': 'none', 'core_models_view': 'none', 'get_section_details': 'text'},
    }

    def test_every_reader_was_decided_about(self):
        asked = {'hidden_fields', 'fields_hidden_from', 'hides_path', 'visible_value', 'shows', 'visible_log_details', 'visible_changes'}
        root, found = Path(dlux.__file__).parent, {}
        for source in sorted(root.rglob('*.py')):
            name = source.relative_to(root).as_posix()
            if name.startswith('tests/') or name == 'utils/authorization.py':
                continue
            for function in ast.walk(ast.parse(source.read_text())):
                if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for call in ast.walk(function):
                        if isinstance(call, ast.Call) and getattr(call.func, 'id', getattr(call.func, 'attr', '')) in asked:
                            found.setdefault(name, set()).add(function.name)
        self.assertEqual(found, {name: set(its) for name, its in self.READERS.items()})

    def test_no_reader_tells_the_text_of_a_hidden_field(self):
        ware = Ware.objects.create(name='Lamp', supplier_note='CANARY', price=5)
        self.request()
        ware.name = 'Lantern'
        second_labels.hand_over(ware, 'supplier_note', 'ar', 'CANARIO')
        ware.save()
        entry = ActivityLog.objects.get(model_key='document_files_app.ware')
        self.assertEqual(entry.details['supplier_note']['second'], {'ar': {'old': '', 'new': 'CANARIO'}})
        form_class = forms.modelform_factory(Ware, fields=['name', 'supplier_note'])

        def answers(user):
            def request():
                return self.request(user=user)

            rows = Ware.objects.all()
            yield 'table', _build_generic_table_class(Ware)(rows, request=request()).as_html(request())
            yield 'window', _build_generic_detail_context(ware, request())
            for options in ({}, {'columns': ('name', 'supplier_note')}):
                sheet = load_workbook(BytesIO(fetch_excel(request(), rows, **options).content)).active
                yield f'excel {len(options)}', list(sheet.iter_rows(values_only=True))
            yield 'autofill', get_model_details(request(), 'document_files_app', 'ware', str(ware.pk)).content.decode()
            yield 'last entry', get_last_entry(request(), 'document_files_app', 'ware').content.decode()
            yield 'log line', format_log_details(entry.details, entry.model_key)
            yield 'log window', render_log_details_panel(entry.details, entry.model_key)
            yield 'log table', UserActivityLogDetails([entry], request=request()).as_html(request())
            yield 'log in excel', list(load_workbook(BytesIO(fetch_excel(request(), [entry], columns=('details',)).content)).active.values)
            with self.settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.ware']):
                yield 'search', search_data(request().user, 'canario')
            yield 'filter', Template('{% load dlux_translation %}{{ ware|second:"supplier_note" }}{{ ware|main:"supplier_note" }}{{ ware|second }}').render(Context({'ware': ware}))
            yield 'form', str(form_class(instance=ware))
            yield 'suggestion', suggestion(request().user, Ware, 'supplier_note', 'ar', 'CANARY')

        def telling(user):
            return {name for name, answer in answers(user) if 'CANARIO' in str(answer)}

        self.assertEqual(telling(self.admin), {
            'table', 'window', 'excel 0', 'excel 1', 'log line', 'log window', 'log table', 'log in excel', 'filter', 'form', 'suggestion'})
        self.assertEqual(telling(self.seller()), set())
