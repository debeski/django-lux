"""The name of a record's file wherever DjangoLux shows or sends it: its own addresses, the history, the record window, the file card and a list."""
import re
from datetime import date
from io import BytesIO
from unittest import mock
from urllib.parse import unquote

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django import forms
from django.conf import settings
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from dlux.access import declaring_models, field_permissions
from dlux.fetcher import fetch_excel
from dlux.files.history import archive_previous, record_upload, versions_for
from dlux.files.registry import register_document_file, unregister_document_file
from dlux.files.serving import PROXY_SENDS_FROM
from dlux.files.views import document_file_context
from dlux.models import SystemSettings
from dlux.reports.export import build_model_entries_xlsx
from dlux.reports.overview import build_reports_overview
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import Paper, Portrait, Press, Volume
from dlux.tests.test_file_names import FileNamesTestCase
from dlux.translations import current_strings, get_strings
from dlux.utils.authorization import hidden_fields
from dlux.utils.config import clear_system_config_cache
from dlux.utils.crud import _build_generic_detail_context
from dlux.utils.file_names import name_beside_form, name_in_list, naming_rule, shown_name
from dlux.utils.table_downloads import excel_columns
from dlux.widgets import DluxFileInput

RANDOM = '9f3c0a5b7d1e4f6a8b2c3d4e5f607182'


def day_of(record):
    return timezone.localtime(record.created_at).date().isoformat()


class ShownNamesTestCase(FileNamesTestCase):
    def setUp(self):
        super().setUp()
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        clear_system_config_cache()

    def register(self, model, field_name='pdf_file', **options):
        register_document_file(model, field_name, **options)
        self.addCleanup(unregister_document_file, model, field_name)

    def answer(self, name, record, field_name='pdf_file', user=None, headers=None, **more):
        self.client.force_login(user or self.admin)
        response = self.client.get(reverse(f'dlux_document_file_{name}', kwargs={
            'app_label': record._meta.app_label, 'model_name': record._meta.model_name, 'pk': record.pk, 'field_name': field_name, **more,
        }), headers=headers)
        self.addCleanup(self.let_go, response)
        return response

    def sent_name(self, *args, **more):
        header = self.answer(*args, **more)['Content-Disposition']
        plain = re.search(r'filename="([^"]*)"', header)
        return header.split(';')[0], plain[1] if plain else unquote(header.partition("filename*=utf-8''")[2])


class OwnAddressesTests(ShownNamesTestCase):
    def setUp(self):
        super().setUp()
        self.register(Paper)
        self.saved = self.paper('Deed', 'pdf_file', name=f'{RANDOM}.pdf')
        self.standard = f'Paper_Pdf_file_{self.saved.pk}_{day_of(self.saved)}'

    def test_source_and_download_go_by_the_rule_and_the_stored_name_stays(self):
        stored = self.saved.pdf_file.name
        self.assertEqual(self.sent_name('source', self.saved), ('inline', f'{self.standard}.pdf'))
        self.assertEqual(self.sent_name('download', self.saved), ('attachment', f'{self.standard}.pdf'))
        self.rule(Paper, 'custom', 'title', text='File')
        self.assertEqual(self.sent_name('download', self.saved), ('attachment', 'File_Deed.pdf'))
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.pdf_file.name, stored)

    def test_an_arabic_name_arrives(self):
        Paper.objects.filter(pk=self.saved.pk).update(title='قرار رقم 112')
        self.rule(Paper, 'none', 'title')
        for name, kind in (('source', 'inline'), ('download', 'attachment')):
            self.assertEqual(self.sent_name(name, self.saved), (kind, 'قرار_رقم_112.pdf'))

    def test_a_range_an_unchanged_file_and_the_proxy(self):
        part = self.answer('source', self.saved, headers={'Range': 'bytes=0-3'})
        self.assertEqual((part.status_code, b''.join(part)), (206, b'Deed'))
        self.assertIn(self.standard, part['Content-Disposition'])
        tag = part['ETag']
        # The record is called something else by now: the file is not sent again, its name is.
        self.rule(Paper, 'none', 'title')
        same = self.answer('source', self.saved, headers={'If-None-Match': tag})
        self.assertEqual((same.status_code, same.content), (304, b''))
        self.assertEqual(same['Content-Disposition'], 'inline; filename="Deed.pdf"')
        self.client.defaults[PROXY_SENDS_FROM] = settings.MEDIA_ROOT
        sent = self.answer('download', self.saved)
        self.assertEqual(sent['X-Accel-Redirect'], f'/_dlux_send/{self.saved.pdf_file.name}')
        self.assertEqual(sent['Content-Disposition'], 'attachment; filename="Deed.pdf"')

    def test_the_stored_file_says_what_type_it_is(self):
        self.saved.pdf_file.save('page.html', ContentFile(b'<b>x</b>'))
        self.rule(Paper, 'none', 'title')
        page = self.answer('source', self.saved)
        self.assertEqual((page['Content-Type'], page['Content-Disposition']), ('text/html', 'attachment; filename="Deed.html"'))
        self.assertIn('sandbox', page['Content-Security-Policy'])
        self.saved.pdf_file.save('noending', ContentFile(b'<b>x</b>'))
        Paper.objects.filter(pk=self.saved.pk).update(title='x.pdf')
        page = self.answer('source', self.saved)
        self.assertEqual((page['Content-Type'], page['Content-Disposition']), ('application/octet-stream', 'attachment; filename="x.pdf"'))

    def test_the_viewer_has_the_name(self):
        self.assertEqual(document_file_context(self.request(), self.saved)['file_name'], f'{self.standard}.pdf')

    def test_the_viewer_beside_a_refused_form(self):
        self.rule(Paper, 'none', 'title')
        self.saved.title = 'Typed'
        for method, expected in (('GET', 'Typed.pdf'), ('POST', 'Deed.pdf')):
            with mock.patch('dlux.middleware.get_current_request', return_value=getattr(RequestFactory(), method.lower())('/')):
                self.assertEqual(document_file_context(self.request(), self.saved)['file_name'], expected)

    def test_the_viewer_after_a_save_that_broke_the_transaction(self):
        self.rule(Paper, 'none', 'title')
        with mock.patch('dlux.middleware.get_current_request', return_value=RequestFactory().post('/')), transaction.atomic():
            current_strings()
            naming_rule(Paper)
            transaction.set_rollback(True)
            self.assertEqual(shown_name(self.saved.pdf_file, self.admin), 'Deed.pdf')
            self.assertEqual(name_beside_form(self.saved.pdf_file, self.admin), 'Deed.pdf')

    def test_a_name_holds_nothing_that_the_reader_may_not_see(self):
        self.register(Volume, 'scan')
        self.reader.user_permissions.add(Permission.objects.get(codename='view_volume'))
        volume = self.volume(title='Atlas', number=7, worth=950)
        self.rule(Volume, 'none', 'number', 'worth', 'title')
        for user, expected in ((self.admin, '7_950_Atlas.pdf'), (self.reader, '7_Atlas.pdf')):
            for name in ('source', 'download'):
                self.assertEqual(self.sent_name(name, volume, 'scan', user=user)[1], expected)
            self.assertEqual(document_file_context(self.request(user), volume, 'scan')['file_name'], expected)

    def test_a_view_of_the_project_that_says_no_name(self):
        """It hands the file to ``serve_file()``, as before."""
        from dlux.files.serving import serve_file

        paper = self.paper('Deed', 'pdf_file', 'attachment', name='letter.pdf')
        self.rule(Paper, 'none', 'title')
        random = self.paper('Will', 'attachment', name=f'{RANDOM}.pdf')
        for file, more, expected in (
                (paper.pdf_file, {}, 'Deed.pdf'), (random.attachment, {}, 'Will.pdf'),
                # A name that somebody gave the file stays, and so does the one that the view gives.
                (paper.attachment, {}, paper.attachment.name.rpartition('/')[2]), (paper.pdf_file, {'filename': '7.pdf'}, '7.pdf')):
            response = serve_file(self.request(), file, **more)
            self.addCleanup(self.let_go, response)
            self.assertEqual(response['Content-Disposition'], f'inline; filename="{expected}"')

    def test_a_record_whose_name_fails_still_opens(self):
        self.rule(Paper, 'none', 'title')
        with mock.patch('dlux.utils.file_names._values', side_effect=ZeroDivisionError), self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.sent_name('download', self.saved), ('attachment', f'paper_{self.saved.pk}.pdf'))


class ProjectNamesTests(ShownNamesTestCase):
    """The project names its document file itself."""

    def setUp(self):
        super().setUp()
        self.register(Paper, file_name=lambda document, field_name: f'deed-{document.pk}.pdf')
        self.saved = self.paper('Deed', 'pdf_file', name='deed-of-1999.pdf')

    def test_its_name_stays_until_an_administrator_chooses_one(self):
        self.assertEqual(self.sent_name('download', self.saved), ('attachment', 'deed-of-1999.pdf'))
        self.rule(Paper, 'model', 'title')
        self.assertEqual(self.sent_name('download', self.saved), ('attachment', 'Paper_Deed.pdf'))

    def test_a_file_that_it_did_not_name_goes_by_the_rule(self):
        for name in (RANDOM, f'{RANDOM}_a1B2c3D', '9f3c0a5b-7d1e-4f6a-8b2c-3d4e5f607182'):
            saved = self.paper('Other', 'pdf_file', name=f'{name}.pdf')
            self.assertEqual(shown_name(saved.pdf_file, self.admin), f'Paper_Pdf_file_{saved.pk}_{day_of(saved)}.pdf')

    def test_not_for_a_reader_from_whom_a_linked_record_keeps_a_field(self):
        self.register(Volume, 'scan', file_name=lambda document, field_name: f'{document.press.name}.pdf')
        volume = self.volume(number=7, press=Press.objects.create(name='Harbour'))
        volume.scan.save('Harbour.pdf', ContentFile(b'%PDF'))
        with mock.patch.object(Volume, 'dlux_field_permissions', {}), \
                mock.patch.object(Press, 'dlux_field_permissions', {'name': 'is_superuser'}, create=True):
            for kept in (field_permissions, declaring_models):
                kept.cache_clear()
                self.addCleanup(kept.cache_clear)
            self.assertFalse(hidden_fields(self.reader, Volume))
            self.assertEqual(shown_name(volume.scan, self.admin), 'Harbour.pdf')
            self.assertEqual(shown_name(volume.scan, self.reader), 'Volume_Scan_7.pdf')

    def test_not_for_a_reader_who_may_not_see_every_field(self):
        self.register(Volume, 'scan', file_name=lambda document, field_name: f'worth-{document.worth}.pdf')
        volume = self.volume(title='Atlas', number=7, worth=950)
        volume.scan.save('worth-950.pdf', ContentFile(b'%PDF'))
        self.assertEqual(shown_name(volume.scan, self.admin), 'worth-950.pdf')
        for user in (self.reader, None):
            self.assertEqual(shown_name(volume.scan, user), 'Volume_Scan_7.pdf')


class EarlierFilesTests(ShownNamesTestCase):
    def names(self, record):
        """What the history shows, and what it sends."""
        html = self.answer('history', record).json()['html']
        shown = [text.strip() for text in re.findall(r'rel="noopener">\s*([^<]+?)\s*</a>', html)]
        sent = [self.sent_name('version', record, version=row.version_number)[1] for row in versions_for(record)]
        self.assertEqual(shown, sent)
        return sent

    def replaced(self, record, name):
        previous = record.pdf_file.name
        record.pdf_file.save(name, ContentFile(b'newer'))
        archive_previous(record, previous)

    def test_an_earlier_file_says_so(self):
        self.register(Paper)
        saved = self.paper('Deed', 'pdf_file', name=f'{RANDOM}.PDF')
        for name in ('b.docx', 'c.pdf'):
            self.replaced(saved, name)
        self.rule(Paper, 'none', 'title')
        self.assertEqual(self.names(saved), ['Deed_Earlier_version_2.docx', 'Deed_Earlier_version_1.PDF'])
        self.assertNotIn(shown_name(saved.pdf_file, self.admin), self.names(saved))
        # However long the name is, that part stays.
        Paper.objects.filter(pk=saved.pk).update(title='عقد ' * 24)
        for name in self.names(saved):
            self.assertRegex(name, r'_Earlier_version_[12]\.')
            self.assertLessEqual(len(name.encode()), 200)

    def test_it_holds_nothing_that_the_reader_may_not_see(self):
        self.reader.user_permissions.add(Permission.objects.get(codename='view_volume'))
        volume = self.volume(number=7, worth=950)
        volume.scan.save('worth-950.pdf', ContentFile(b'%PDF'))
        previous = volume.scan.name
        volume.scan.save('worth-951.pdf', ContentFile(b'newer'))
        archive_previous(volume, previous, field_name='scan')

        def names(user):
            row, = versions_for(volume, 'scan')
            html = self.answer('history', volume, 'scan', user=user).json()['html']
            return self.sent_name('version', volume, 'scan', user=user, version=row.version_number)[1], html

        # The project's own name first, then the rule.
        self.register(Volume, 'scan', file_name=lambda document, field_name: f'worth-{document.worth}.pdf')
        for whole, less in (('worth-950', 'Volume_Scan_7'), ('7_950', '7')):
            for user, expected in ((self.admin, whole), (self.reader, less)):
                sent, html = names(user)
                self.assertEqual(sent, f'{expected}_Earlier_version_1.pdf')
                self.assertIn(sent, html)
                self.assertEqual('950' in html, user == self.admin)
            self.rule(Volume, 'none', 'number', 'worth')

    def test_after_the_file_was_taken_out(self):
        self.register(Paper)
        saved = self.paper('Deed', 'pdf_file', name=f'{RANDOM}.pdf')
        previous, saved.pdf_file = saved.pdf_file.name, None
        saved.save()
        record_upload(saved, previous)
        self.rule(Paper, 'none', 'title')
        self.assertEqual(self.names(saved), ['Deed_Earlier_version_1.pdf'])

    def test_the_name_of_the_project_says_it_too(self):
        self.register(Paper, file_name=lambda document, field_name: 'deed.pdf')
        saved = self.paper('Deed', 'pdf_file', name='deed-of-1999.pdf')
        self.replaced(saved, 'deed-of-2000.pdf')
        self.assertEqual(self.names(saved), ['deed-of-1999_Earlier_version_1.pdf'])

    def test_in_arabic(self):
        self.register(Paper)
        saved = self.paper('Deed', 'pdf_file', name=f'{RANDOM}.pdf')
        self.replaced(saved, 'b.pdf')
        self.rule(Paper, 'none', 'title')
        with mock.patch('dlux.translations.current_strings', return_value=get_strings('ar')):
            self.assertEqual(self.names(saved), ['Deed_نسخة_سابقة_1.pdf'])


class PagesTests(ShownNamesTestCase):
    def test_the_record_window(self):
        saved = self.paper('Deed & co', 'pdf_file', 'attachment', name=f'{RANDOM}.pdf')
        saved.attachment.save('sheet.xlsx', ContentFile(b'x'))
        self.rule(Paper, 'none', 'title')
        found = [row['value'] for row in _build_generic_detail_context(saved, self.request()) if 'bi-download' in str(row['value'])]
        # A project may look for the link by its address.
        self.assertTrue(found[0].startswith(f'<a href="{saved.pdf_file.url}" '))
        self.assertIn('download="Deed_&amp;_co.pdf"', found[0])
        # What a browser can show opens beside the download.
        self.assertEqual([one.count(f'href="{file.url}"') for one, file in zip(found, (saved.pdf_file, saved.attachment))], [2, 1])
        self.assertIn('aria-label="Open file"', found[0])
        self.assertIn('download="Deed_&amp;_co_Attachment.xlsx"', found[1])
        self.assertNotIn(' style=', ''.join(found))

    def test_the_record_window_with_an_address_of_the_project(self):
        """Its view may answer with a sign-in page, which must open and not be saved as the file."""
        saved = self.paper('Deed', 'pdf_file')
        for address in ('/files/deed.pdf', '/mediation/deed.pdf', 'https://files.example/media/deed.pdf'):
            with mock.patch.object(FileSystemStorage, 'url', return_value=address):
                found, = [row['value'] for row in _build_generic_detail_context(saved, self.request()) if 'bi-download' in str(row['value'])]
            self.assertTrue(found.startswith(f'<a href="{address}" target="_blank" '))
            self.assertNotIn('download="', found)
            self.assertEqual(found.count('<a '), 1)

    def test_a_refused_save_does_not_change_the_name(self):
        """The form leaves what was typed in the record that it hands to the page."""
        volume = self.volume(number=7, title='Atlas')
        portrait = Portrait(name='Ann')
        portrait.paper.save('a.pdf', ContentFile(b'%PDF'), save=False)
        portrait.save()
        self.choose(file_names={
            Volume._meta.label_lower: {'prefix': 'none', 'text': '', 'fields': ['number', 'title']},
            Portrait._meta.label_lower: {'prefix': 'none', 'text': '', 'fields': ['name']}})
        self.client.force_login(self.admin)
        for record, typed, name in (
                (volume, {'number': 999, 'title': 'Typed', 'published': 'nonsense', 'worth': 1, 'weight': 1}, '7_Atlas.pdf'),
                (portrait, {'name': 'Typed', 'photo': SimpleUploadedFile('x.png', b'no picture')}, 'Ann.pdf')):
            address = reverse('modal_manager', args=[record._meta.app_label, record._meta.model_name, record.pk])
            page = self.client.get(address).content.decode()
            self.assertIn(name, page)
            page = self.client.post(address, typed, headers={'X-Requested-With': 'XMLHttpRequest'}).content.decode()
            self.assertIn('Typed', page)
            self.assertIn(name, page)
            self.assertNotRegex(page, r'Typed[^"<]*\.pdf')

    def card(self, value, user=None):
        request = self.request(user)
        with mock.patch('dlux.middleware.get_current_user', return_value=request.user):
            return DluxFileInput().get_context('pdf_file', value, {})['widget']

    def test_the_file_card(self):
        saved = self.paper('Deed', 'pdf_file', name=f'{RANDOM}.pdf')
        self.rule(Paper, 'none', 'title')
        card = self.card(saved.pdf_file)
        self.assertEqual((card['display_name'], card['file_url']), ('Deed.pdf', saved.pdf_file.url))
        volume = self.volume(number=7, worth=950)
        self.rule(Volume, 'none', 'number', 'worth')
        self.assertEqual([self.card(volume.scan, user)['display_name'] for user in (self.admin, self.reader, AnonymousUser())],
                         ['7_950.pdf', '7.pdf', '7.pdf'])

    def test_a_card_without_a_saved_record_keeps_the_name_of_the_file(self):
        class Loose:
            name, url = 'folder/letter.pdf', '/x/letter.pdf'

        self.assertEqual(self.card(Loose())['display_name'], 'letter.pdf')
        self.assertEqual(self.card(Paper(pdf_file='papers/new.pdf').pdf_file)['display_name'], 'new.pdf')

    def test_a_plain_file_field(self):
        saved = self.paper('Deed', 'pdf_file', name=f'{RANDOM}.pdf')
        self.rule(Paper, 'none', 'title')

        class PlainForm(forms.ModelForm):
            class Meta:
                model = Paper
                fields = ['pdf_file']
                widgets = {'pdf_file': forms.ClearableFileInput(attrs={'class': 'plain'})}

        html = render_to_string('dlux/forms/crispy_file_field.html', {'field': PlainForm(instance=saved)['pdf_file']})
        self.assertIn(f'<a href="{saved.pdf_file.url}">Deed.pdf</a>', html)


class ListsTests(ShownNamesTestCase):
    def cells(self, table, name):
        return [str(row.get_cell(name)) for row in table.rows], [row.get_cell_value(name) for row in table.rows]

    def table(self, model, names, rows, user=None, **more):
        Meta = type('Meta', (DluxTable.Meta,), {'model': model, 'fields': names, **more})
        return type(f'{model.__name__}Files', (DluxTable,), {'Meta': Meta})(rows, request=self.request(user))

    def test_a_column_of_files(self):
        saved = self.volume(title='x', number=112, published=date(2026, 12, 20))
        drawn, written = self.cells(self.table(Volume, ('number', 'published', 'scan'), [saved]), 'scan')
        name = 'Volume_Scan_112_2026-12-20.pdf'
        self.assertEqual(written, [name])
        self.assertIn(f'title="{name}">{name}</span>', drawn[0])
        self.assertIn('class="exists"', drawn[0])
        # What the list keeps from the reader is not in the name either.
        self.rule(Volume, 'none', 'number', 'title')
        self.assertEqual(self.cells(self.table(Volume, ('number', 'title', 'scan'), [saved]), 'scan')[1], ['112_x.pdf'])
        self.assertEqual(self.cells(self.table(Volume, ('number', 'scan'), [saved]), 'scan')[1], ['112.pdf'])

    def test_the_excel_files_say_it_too(self):
        saved = self.volume(title='x', number=112, worth=950)
        self.rule(Volume, 'none', 'number', 'worth')
        self.choose(downloads={Volume._meta.label_lower: {'offer': ['excel_page'], 'columns': ['number', 'scan']}})
        for user, expected in ((self.admin, '112_950.pdf'), (self.reader, '112.pdf')):
            table = self.table(Volume, ('number', 'worth'), [saved], user)
            *_columns, (_name, _heading, read) = excel_columns(table.request, table, get_strings())
            self.assertEqual(read(table.rows[0]), expected)
            answer = fetch_excel(self.request(user), Volume.objects.all(), columns=('number', 'scan'))
            self.assertEqual([cell.value for cell in load_workbook(BytesIO(answer.content)).active[2]], [112, expected])

    def test_the_exported_entries(self):
        saved = self.volume(title='x', number=112, worth=950, press=Press.objects.create(name='Harbour'))
        self.volume(number=113)
        Volume.objects.filter(number=113).update(scan='')
        self.rule(Volume, 'none', 'number', 'worth', 'title', 'press__name')

        def cells(user, reports=None, **more):
            with self.settings(DLUX_CONFIG={'reports': {'include_models': [Volume._meta.label_lower], **(reports or {})}}):
                book = load_workbook(BytesIO(build_model_entries_xlsx(user, build_reports_overview(user, window='all'), **more)))
            heading, *rows = [row for sheet in book for row in sheet.values if 'Scan' in row or 'scan' in row or 112 in row or 113 in row]
            return [row[[str(text).lower() for text in heading].index('scan')] for row in rows]

        self.assertEqual(cells(self.admin), ['112_950_x_Harbour.pdf', None])
        self.reader.user_permissions.add(Permission.objects.get(codename='view_volume'))
        self.assertEqual(cells(self.reader), ['112_x_Harbour.pdf', None])
        # What the project leaves out of the entries is not in the name either.
        self.assertEqual(cells(self.admin, {'entries_exclude_fields': {
            Volume._meta.label_lower: ['title'], Press._meta.label_lower: ['name']}}), ['112_950.pdf', None])
        # Inside the archive a row leads to its file by the stored name.
        self.assertEqual(cells(self.admin, stored_files=True), [saved.scan.name, None])

    def test_the_exported_entries_ask_no_more_for_more_rows(self):
        """The worker builds them outside a request."""
        press = Press.objects.create(name='Harbour')
        self.rule(Volume, 'both', 'number', 'press__name')
        asked = []
        with self.settings(DLUX_CONFIG={'reports': {'include_models': [Volume._meta.label_lower]}}):
            for _more in range(2):
                Volume.objects.bulk_create(Volume(number=number, press=press, scan=f'volumes/{number}.pdf') for number in range(10))
                overview = build_reports_overview(self.admin, window='all')
                with CaptureQueriesContext(connection) as queries:
                    build_model_entries_xlsx(self.admin, overview)
                asked.append(len(queries))
        self.assertEqual(asked[0], asked[1])

    def test_the_file_of_a_linked_record(self):
        saved = self.volume(title='x', number=112)
        value = Volume.objects.get(pk=saved.pk).scan
        table = self.table(Volume, ('number', 'scan'), [saved])
        # A record that the list is not about: which one it is, and nothing else of it.
        self.assertEqual(name_in_list(table, saved, value), f'Volume_Scan_{saved.pk}.pdf')

    def test_a_rule_that_names_the_file_itself(self):
        saved = self.volume(title='x', number=112)
        self.rule(Volume, 'none', 'number', 'scan')
        self.assertEqual(self.cells(self.table(Volume, ('number', 'scan'), [saved]), 'scan')[1], ['112.pdf'])

    def test_a_list_that_is_not_ours_is_left_alone(self):
        import django_tables2 as tables

        class Plain(tables.Table):
            class Meta:
                model = Volume
                fields = ('scan',)

        saved = self.volume(title='x', number=112)
        self.assertEqual(self.cells(Plain([saved]), 'scan')[1], [saved.scan.name.rsplit('/', 1)[-1]])
