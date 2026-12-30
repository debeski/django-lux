"""What the file of a record is called: the rule of an administrator, the standard name without one, and two files that would be alike."""
import json
import tempfile
import zipfile
from datetime import date
from io import BytesIO
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.signals import request_finished
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from dlux.access import field_permissions
from dlux.discovery.tables import table_column_catalog
from dlux.fetcher import fetch_excel, fetch_file
from dlux.files.list_access import example_names
from dlux.files.registry import register_document_file, unregister_document_file
from dlux.models import ActivityLog, SystemSettings
from dlux.system.settings_save import save_settings
from dlux.system.table_columns import normalize_tables_config
from dlux.tables import DluxTable
from dlux.templatetags.dlux_translation import render_log_details_panel
from dlux.tests.document_files_app.models import Paper, Portrait, Press, Shelf, Volume, Ware
from dlux.tests.document_files_app.tables import VolumeTable
from dlux.translations import get_strings
from dlux.utils.config import clear_system_config_cache, get_system_config
from dlux.utils.download_words import download_choices, table_changes
from dlux.utils.file_names import FileNames, file_name, safe_part, starting_rule
from dlux.utils.import_export import export_system_settings_payload
from dlux.utils.table_columns import baseline_table_columns
from dlux.utils.table_fields import shown_by_some

User = get_user_model()
PAPER, VOLUME, WARE = (model._meta.label_lower for model in (Paper, Volume, Ware))


class FileNamesTestCase(TestCase):
    def setUp(self):
        for clear in (cache.clear, clear_system_config_cache):
            clear()
            self.addCleanup(clear)
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.admin = User.objects.create_superuser('admin')
        self.reader = User.objects.create_user('reader')

    @staticmethod
    def let_go(response):
        """Close the file. Django takes a close for the end of a request and ends the connection, on PostgreSQL also inside a test."""
        with mock.patch.object(request_finished, 'send'):
            response.close()

    def choose(self, **config):
        """What an administrator saves in the Tables and data step."""
        def change(row):
            row.tables_config = normalize_tables_config({**row.tables_config, **config})
            return row

        save_settings(change, keys=(('tables_config',),))
        clear_system_config_cache()

    def rule(self, model, prefix='none', *fields, text=''):
        self.choose(file_names={model._meta.label_lower: {'prefix': prefix, 'text': text, 'fields': list(fields)}})

    def request(self, user=None):
        request = RequestFactory().get('/')
        request.user, request.session = user or self.admin, {}
        return request

    def paper(self, title, *fields, name='scan 1.PDF'):
        paper = Paper(title=title)
        for field in fields:
            getattr(paper, field).save(name, ContentFile(f'{title} {field}'.encode()), save=False)
        paper.save()
        return paper

    def volume(self, **values):
        volume = Volume(**values)
        volume.scan.save('a.pdf', ContentFile(b'%PDF'), save=False)
        volume.save()
        return volume

    def zipped(self, response):
        archive = zipfile.ZipFile(BytesIO(b''.join(response)))
        self.assertIsNone(archive.testzip())
        return {name: archive.read(name) for name in archive.namelist()}


class NamesTests(FileNamesTestCase):
    def test_the_standard_name_without_a_rule(self):
        volume = self.volume(title='x', number=112, published=date(2026, 12, 20))
        response = fetch_file(self.request(), volume)
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="Volume_Scan_112_2026-12-20.pdf"')
        self.let_go(response)
        paper = self.paper('x', 'pdf_file', 'attachment')
        day = timezone.localtime(paper.created_at).strftime('%Y-%m-%d')
        response = fetch_file(self.request(), paper)
        self.assertEqual(response['Content-Disposition'], f'attachment; filename="paper_{paper.pk}-{paper.pk}.zip"')
        self.assertEqual(self.zipped(response), {
            f'Paper_Pdf_file_{paper.pk}_{day}.PDF': b'x pdf_file', f'Paper_Attachment_{paper.pk}_{day}.PDF': b'x attachment'})

    def ware(self, **values):
        ware = Ware(**values)
        ware.contract.save('c.pdf', ContentFile(b'%PDF'), save=False)
        ware.save()
        return ware

    def test_the_standard_name_is_what_the_settings_begin_with(self):
        day = date(2026, 3, 25)
        for values, middle in (({'number': 4, 'published': day}, '4_2026-03-25'), ({'number': 0, 'published': day}, '0_2026-03-25'),
                               ({'number': 5}, '5'), ({'published': day}, '{pk}_2026-03-25'), ({}, '{pk}')):
            volume = self.volume(title='x', **values)
            for user in (self.admin, self.reader, None):
                with self.subTest(values=values, user=user):
                    rule = starting_rule(Volume)
                    standard = f'Volume_Scan_{middle.format(pk=volume.pk)}'
                    self.assertEqual(file_name(volume, 'scan', user), f'{standard}.pdf')
                    self.assertEqual(FileNames(user, {Volume: rule}).give(volume, 'scan'), f'{standard}.pdf')
                    # Pressing a tile adds to the name and turns nothing around.
                    rule['fields'].append('title')
                    self.assertEqual(FileNames(user, {Volume: rule}).give(volume, 'scan'), f'{standard}_x.pdf')

    def test_a_number_that_the_project_works_out_itself(self):
        ware = self.ware(name='Lamp')
        self.assertEqual(file_name(ware, 'contract', self.admin), f'Ware_Contract_{ware.pk}.pdf')
        with mock.patch.object(Ware, 'number', property(lambda ware: '7/26 *' if ware.name == 'Lamp' else ''), create=True):
            self.assertEqual(starting_rule(Ware)['fields'], ['number'])
            self.assertEqual(file_name(ware, 'contract', self.admin), 'Ware_Contract_7_26.pdf')
            self.rule(Ware, 'both', 'number', 'name')
            self.assertEqual(file_name(ware, 'contract', self.admin), 'Ware_Contract_7_26_Lamp.pdf')
            # The settings have a tile for it.
            class WareTable(DluxTable):
                class Meta(DluxTable.Meta):
                    model = Ware

            with baseline_table_columns():
                names = download_choices(WareTable([]), get_strings('en'))['names']
            self.assertIn({'name': 'number', 'label': 'Number'}, names['fields'])
            self.assertTrue({*names['start']['fields']} <= {field['name'] for field in names['fields']})
            other = self.ware(name='Desk')
            self.assertEqual(file_name(other, 'contract', self.admin), f'Ware_Contract_{other.pk}_Desk.pdf')

    def test_the_key_stands_there_once(self):
        volume = self.volume()
        self.rule(Volume, 'none', 'number', 'id')
        self.assertEqual(file_name(volume, 'scan', self.admin), f'{volume.pk}.pdf')

    def test_long_labels_give_way_to_the_number_and_the_date(self):
        labels = {'model': 'سجل المحاضر والقرارات الصادرة عن اللجنة العليا للتخطيط والمتابعة',
                  'type': 'نسخة ضوئية موقعة من المحضر الأصلي المعتمد لدى الأمانة العامة'}
        day = date(2026, 3, 25)
        with mock.patch('dlux.utils.file_names._labels', return_value=(labels['model'], labels['type'])):
            for prefix in ('both', 'model', 'type'):
                self.rule(Volume, prefix, 'number', 'published', 'title')
                for number in (1, 2):
                    name = file_name(self.volume(title='x', number=number, published=day), 'scan', self.admin)
                    with self.subTest(prefix=prefix, number=number):
                        self.assertTrue(name.endswith(f'_{number}_2026-03-25_x.pdf'), name)
                        self.assertLessEqual(len(name.encode()), 200)
                        # Both labels are still there.
                        for label in ('model', 'type') if prefix == 'both' else (prefix,):
                            self.assertIn(labels[label][:12].replace(' ', '_'), name)
            self.choose(file_names={})
            self.assertTrue(file_name(self.volume(number=7, published=day), 'scan', self.admin).endswith('_7_2026-03-25.pdf'))
            # The type at the end leaves room for them too, and so does the number that tells two files apart.
            self.rule(Paper, 'model', 'title')
            paper = self.paper('عقد ' * 10 + '112', 'pdf_file', 'attachment')
            names = FileNames(self.admin)
            for name in [names.give(paper, field) for field in ('pdf_file', 'attachment', 'attachment')]:
                self.assertIn('_112', name)
                self.assertLessEqual(len(name.encode()), 200)
            self.assertTrue(name.endswith('_2.PDF'), name)
        # Of values that are too long themselves the longest is cut, not the last.
        self.rule(Paper, 'custom', 'title', 'created_at', text='x' * 60)
        paper = self.paper('ع' * 100, 'pdf_file')
        self.assertTrue(file_name(paper, 'pdf_file', self.admin).endswith(f'ع_{timezone.localtime(paper.created_at):%Y-%m-%d}.PDF'))

    def test_two_records_that_look_alike_are_told_apart(self):
        day = date(2026, 1, 1)
        rows = [self.volume(number=number, published=day) for number in (7, 7, 8, 7)]
        self.assertEqual(list(self.zipped(fetch_file(self.request(), rows))), [
            'Volume_Scan_7_2026-01-01.pdf', 'Volume_Scan_7_2026-01-01_2.pdf',
            'Volume_Scan_8_2026-01-01.pdf', 'Volume_Scan_7_2026-01-01_3.pdf'])

    def test_what_stands_before_and_the_fields_in_their_order(self):
        press = Press.objects.create(name='North Press')
        volume = self.volume(title='Old / new: *a*', number=112, published=date(2026, 12, 20), press=press)
        for prefix, fields, text, expected in (
                ('none', ('number', 'published'), '', '112_2026-12-20.pdf'),
                ('model', ('published', 'number'), '', 'Volume_2026-12-20_112.pdf'),
                ('type', ('number',), '', 'Scan_112.pdf'),
                ('both', ('number',), '', 'Volume_Scan_112.pdf'),
                ('custom', ('number', 'title'), 'My "files"', 'My_files_112_Old_new_a.pdf'),
                ('none', ('press', 'press__rank'), '', 'North_Press_0.pdf'),
                ('model', (), '', 'Volume.pdf'),
                ('none', ('gone', 'number', 'scan__size', 'details'), '', '112.pdf'),
                ('none', ('labels',), '', f'{volume.pk}.pdf')):
            with self.subTest(prefix=prefix, fields=fields):
                self.rule(Volume, prefix, *fields, text=text)
                self.assertEqual(file_name(volume, 'scan', self.admin), expected)

    def test_the_second_file_of_a_record_says_what_it_is(self):
        self.rule(Paper, 'none', 'title')
        both = self.paper('Deed', 'pdf_file', 'attachment')
        self.assertEqual(list(self.zipped(fetch_file(self.request(), both))), ['Deed.PDF', 'Deed_Attachment.PDF'])
        # The same name when it comes alone, and none is needed where it is the only one.
        alone = fetch_file(self.request(), both, file_type='attachment')
        self.assertIn('"Deed_Attachment.PDF"', alone['Content-Disposition'])
        self.let_go(alone)
        self.assertEqual(file_name(self.paper('Will', 'attachment'), 'attachment', self.admin), 'Will.PDF')

    def test_records_that_would_share_a_name_get_the_type_then_a_number(self):
        self.rule(Paper, 'none', 'title')
        papers = [self.paper('Deed', 'pdf_file', 'attachment'), self.paper('deed', 'pdf_file'), self.paper('Deed', 'pdf_file'),
                  self.paper('DEED', 'attachment')]
        names = FileNames(self.admin)
        given = [names.give(paper, field) for paper in papers for field in ('pdf_file', 'attachment') if getattr(paper, field)]
        self.assertEqual(given, [
            'Deed.PDF', 'Deed_Attachment.PDF', 'deed_Pdf_file.PDF', 'Deed_Pdf_file_2.PDF', 'DEED_Attachment_2.PDF'])
        self.assertEqual(len({name.casefold() for name in given}), 5)

    def test_every_name_is_safe_on_every_system(self):
        for text, expected in (
                ('../../etc/passwd', 'etc_passwd'), ('C:\\temp\\x', 'C_temp_x'), ('قرار رقم ١٢/٢٠٢٦', 'قرار_رقم_١٢_٢٠٢٦'),
                ('a\r\nSet-Cookie: x', 'a_Set-Cookie_x'), ('exe\u202egpj', 'exegpj'), ('می\u200cخواهم', 'می\u200cخواهم'),
                ('  .hidden. ', 'hidden'), ('nul\x00l', 'null')):
            with self.subTest(text=text):
                self.assertEqual(safe_part(text), expected)
        volume = self.volume(title='CON', number=1)
        self.rule(Volume, 'none', 'title')
        self.assertEqual(file_name(volume, 'scan', self.admin), '_CON.pdf')
        Volume.objects.filter(pk=volume.pk).update(title='قرار' * 12)
        volume.refresh_from_db()
        self.rule(Volume, 'custom', 'title', 'title', 'published', text='ق' * 60)
        name = file_name(volume, 'scan', self.admin)
        self.assertLessEqual(len(name.encode()), 200)
        # What stands before gives way to the fields.
        self.assertTrue(name.startswith('ق' * 40) and name.endswith('قرار' * 12 + '.pdf'), name)
        response = fetch_file(self.request(), volume)
        self.assertIn("filename*=utf-8''%D9%82", response['Content-Disposition'])
        self.let_go(response)

    def test_labels_in_the_language_of_the_reader(self):
        with override_settings(DLUX_STRINGS={}):
            self.rule(Paper, 'both', 'title')
            paper = self.paper('عقد', 'pdf_file')
            request = self.request()
            request.dlux_preview_language = 'ar'
            from dlux.middleware import _answering
            with _answering(request):
                name = file_name(paper, 'pdf_file', self.admin)
        self.assertTrue(name.endswith('_عقد.PDF'), name)

    def test_a_hidden_field_stays_out_of_the_name_and_of_the_log(self):
        ware = Ware(name='Lamp', cost=77, supplier_note='secret deal', grade='a')
        ware.contract.save('c.pdf', ContentFile(b'%PDF'), save=False)
        ware.save()
        self.rule(Ware, 'none', 'cost', 'grade', 'name')
        self.assertEqual(file_name(ware, 'contract', self.admin), '77_Grade_A_Lamp.pdf')
        self.assertEqual(file_name(ware, 'contract', self.reader), 'Lamp.pdf')
        self.assertEqual(file_name(ware, 'contract'), 'Lamp.pdf')
        ActivityLog.objects.all().delete()
        response = fetch_file(self.request(), ware)
        self.assertIn('77_Grade_A_Lamp.pdf', response['Content-Disposition'])
        self.let_go(response)
        self.assertEqual(ActivityLog.objects.get().details['filename'], 'Lamp.pdf')
        volume = self.volume(title='x', number=1, lending_token='abc', worth=5, created_by=self.admin)
        self.rule(Volume, 'none', 'lending_token', 'worth', 'created_by', 'number')
        self.assertEqual(file_name(volume, 'scan', self.reader), '1.pdf')
        # Who made a record stands behind a setting and a permission.
        self.assertEqual(file_name(volume, 'scan', self.admin), '5_1.pdf')

    def test_the_original_of_a_picture_is_no_second_file(self):
        portrait = Portrait(name='Ann')
        portrait.photo_original.save('raw.jpg', ContentFile(b'raw'), save=False)
        portrait.paper.save('p.pdf', ContentFile(b'%PDF'), save=False)
        portrait.save()
        self.rule(Portrait, 'none', 'name')
        self.assertEqual(file_name(portrait, 'paper', self.admin), 'Ann.pdf')
        self.assertEqual(file_name(portrait, 'photo_original', self.admin), 'Ann_Photo_original.jpg')

    def test_what_the_settings_begin_with(self):
        self.assertEqual(starting_rule(Volume), {'prefix': 'both', 'text': '', 'fields': ['number', 'published']})
        self.assertEqual(starting_rule(Shelf), {'prefix': 'both', 'text': '', 'fields': ['code']})
        # Without a number of its own a record goes by its key, as its name does without a rule.
        self.assertEqual(starting_rule(Paper)['fields'], ['id', 'created_at'])


class ChoicesTests(FileNamesTestCase):
    def test_what_the_tables_step_may_offer(self):
        class PaperTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = Paper
                fields = ('title',)
                dlux_downloads = ('files_page', 'excel_page')

        with baseline_table_columns():
            paper, volume = PaperTable([]), VolumeTable([])
        choices = download_choices(paper, get_strings('en'))
        self.assertEqual(choices['project'], {'offer': ['excel_page', 'files_page'], 'columns': [], 'files': None})
        self.assertEqual(choices['files'], [{'name': 'pdf_file', 'label': 'Pdf file'}, {'name': 'attachment', 'label': 'Attachment'}])
        self.assertEqual([column['name'] for column in choices['columns']], ['title', 'id', 'pdf_file', 'attachment'])
        self.assertEqual([field['label'] for field in choices['names']['fields']][1:4], ['Created At', 'Updated At', 'Title'])
        self.assertEqual((choices['names']['model'], choices['names']['types']), ('paper', ['Pdf file', 'Attachment']))
        choices = download_choices(volume, get_strings('en'))
        offered = {column['name'] for column in choices['columns']}
        self.assertTrue({'title', 'weight', 'scan', 'press'} <= offered)
        self.assertFalse({'lending_token', 'details', 'created_by'} & offered)
        self.assertNotIn('scan', {field['name'] for field in choices['names']['fields']})

        class PressTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = Press

        with baseline_table_columns():
            choices = download_choices(PressTable([]), get_strings('en'))
        self.assertEqual((choices['kinds'], choices['files'], choices['names']), (['excel_page', 'excel_filtered'], [], None))

    def test_the_file_fields_that_may_be_chosen(self):
        class PortraitTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = Portrait
                dlux_download_files = ('paper', 'gone', 'photo')

        class WareTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = Ware
                dlux_download_files = 'gone'

        with baseline_table_columns():
            portrait, ware = (download_choices(table([]), get_strings('en')) for table in (PortraitTable, WareTable))
        # The original of a picture is given by no list, so it is no choice.
        self.assertEqual([field['name'] for field in portrait['files']], ['photo', 'public_copy', 'paper'])
        self.assertEqual(portrait['project']['files'], ['photo', 'paper'])
        # None of the names is there: that is "none", not "all".
        self.assertEqual(ware['project']['files'], [])
        self.assertEqual(ware['files'], [{'name': 'contract', 'label': 'Contract', 'some': True}])

    def test_only_what_is_true_for_every_table_of_the_model(self):
        class First(DluxTable):
            class Meta(DluxTable.Meta):
                model = Portrait
                fields = ('name',)
                exclude = ('photo',)
                dlux_downloads = ('files_page',)

        class Second(First):
            class Meta(First.Meta):
                exclude = ()
                dlux_download_files = ('paper',)

        def found(*classes):
            with mock.patch('dlux.utils.sections.discover_section_models', return_value=[]), \
                    mock.patch('dlux.discovery.tables.declared_tables', return_value={Portrait: classes}), \
                    mock.patch('dlux.discovery.tables._iterate_named_patterns', return_value=[]):
                return table_column_catalog()[0]['downloads']

        self.assertEqual((found(First)['differs'], found(Second)['project']['files']), ([], ['paper']))
        for classes in ((First, Second), (Second, First), (First, Second, First)):
            both = found(*classes)
            # They differ in the file fields alone, so what they offer together stays.
            self.assertEqual((both['differs'], both['project']), (['files'], {'offer': ['files_page'], 'columns': [], 'files': None}))
            self.assertEqual({field['name'] for field in both['files']}, {'photo', 'public_copy', 'paper'})
        # A field whose column the table leaves out is no choice.
        self.assertEqual([field['name'] for field in found(First)['files']], ['public_copy', 'paper'])

    def test_a_field_that_only_some_tables_show_is_marked(self):
        class StaffTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title', 'number', 'published', 'press', 'worth', 'weight')

        chosen = ('press__name', 'weight'), ('weight',)
        for classes, expected in (([VolumeTable], []), ([VolumeTable, StaffTable], ['weight'])):
            with baseline_table_columns(), mock.patch('dlux.utils.table_fields._classes', return_value=classes):
                for table in (VolumeTable, StaffTable)[:len(classes)]:
                    choices = download_choices(table([]), get_strings('en'), *chosen)
                    self.assertEqual([one['name'] for one in choices['columns'] if one.get('partly')], expected)
                    self.assertEqual([one['name'] for one in choices['names']['fields'] if one.get('partly')], expected)
        # What a table names for its files, it gives.
        with mock.patch('dlux.utils.table_fields._classes', return_value=[VolumeTable, StaffTable]), \
                mock.patch.object(VolumeTable.Meta, 'dlux_download_columns', ('weight',), create=True):
            self.assertEqual(shown_by_some(VolumeTable), set())

    @mock.patch('dlux.utils.table_fields._classes', return_value=[VolumeTable])
    def test_a_chosen_field_of_a_linked_record_stays_in_the_list(self, _classes):
        with baseline_table_columns():
            table = VolumeTable([])
        choices = download_choices(table, get_strings('en'), ('press__rank', 'gone', 'created_by__username', 'title'), ('press__name', 'scan'))
        columns = {column['name']: column for column in choices['columns']}
        self.assertEqual(columns['press__rank'], {'name': 'press__rank', 'label': 'Press · Rank'})
        self.assertFalse({'gone', 'created_by__username'} & set(columns))
        self.assertTrue(columns['title']['column'])
        # Not everybody may see it.
        self.assertEqual([name for name, column in columns.items() if column.get('some')], ['worth'])
        named = [field['name'] for field in choices['names']['fields']]
        self.assertIn('press__name', named)
        self.assertNotIn('scan', named)
        entry = {VOLUME: {'columns': ['press__rank']}}
        with mock.patch('dlux.utils.sections.discover_section_models', return_value=[]):
            found = next(one for one in table_column_catalog(stored={'downloads': entry, 'file_names': {VOLUME: {'fields': ['press__name']}}})
                         if one['key'] == VOLUME)
        self.assertIn('press__rank', [column['name'] for column in found['downloads']['columns']])
        self.assertIn('press__name', [field['name'] for field in found['downloads']['names']['fields']])

    def test_the_example_does_not_jump_with_the_first_press(self):
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        cache.clear()
        self.client.force_login(self.admin)
        for values in ({'number': 9}, {'published': date(2026, 3, 25)}, {}):
            self.volume(title='Winds', **values)
            with self.subTest(values=values):
                start = starting_rule(Volume)
                standard, begun, pressed = [
                    self.client.get(reverse('file_name_example'), {'model': VOLUME, 'rule': json.dumps(rule)}).json()['names'][0]
                    for rule in ({}, start, {**start, 'fields': [*start['fields'], 'title']})]
                self.assertEqual((begun, pressed), (standard, standard.replace('.pdf', '_Winds.pdf')))

    def test_the_example_shows_no_record_that_the_person_may_not_read(self):
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        cache.clear()
        for title in ('Open', 'Closed'):
            self.paper(title, 'pdf_file')
        self.client.force_login(self.admin)
        ask = lambda: self.client.get(reverse('file_name_example'), {  # noqa: E731
            'model': PAPER, 'rule': json.dumps({'fields': ['title']})}).json()['names']
        self.assertEqual(ask(), ['Closed.PDF'])
        with mock.patch('dlux.access.apply_modal_queryset_filters', lambda rows, user: rows.exclude(title='Closed')):
            self.assertEqual(ask(), ['Open.PDF'])
        register_document_file(Paper, field_name='pdf_file', can_access=lambda request, record, action: record.title != 'Closed')
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        self.assertEqual(ask(), ['Open.PDF'])

    def test_the_example_is_found_behind_many_records_without_a_file(self):
        rule, request = {'fields': ['title']}, self.request()
        for title in ('Older', 'Old'):
            self.paper(title, 'attachment')
        Paper.objects.bulk_create(Paper(title=f'New {number}') for number in range(60))
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(example_names(request, Paper, rule), ['Old.PDF'])
        self.assertEqual([one['sql'].count('LIMIT 50') for one in asked if 'paper' in one['sql']], [1])
        with mock.patch('dlux.access.apply_modal_queryset_filters', lambda rows, user: rows.exclude(title='Old')):
            self.assertEqual(example_names(request, Paper, rule), ['Older.PDF'])
        Paper.objects.exclude(title__startswith='New').delete()
        self.assertEqual(example_names(request, Paper, rule), [])

    def test_the_example_does_not_go_by_files_that_the_person_may_not_see(self):
        rule, request = {'fields': ['title']}, self.request(self.reader)
        self.paper('Secret', 'pdf_file')
        self.paper('Open', 'pdf_file', 'attachment')
        Paper.objects.bulk_create(Paper(title=f'New {number}', pdf_file=f'papers/{number}.pdf') for number in range(60))
        declared = {'pdf_file': 'is_superuser'}
        self.addCleanup(field_permissions.cache_clear)
        with mock.patch.object(Paper, 'dlux_field_permissions', declared, create=True):
            field_permissions.cache_clear()
            self.assertEqual(example_names(request, Paper, rule), ['Open.PDF'])
            self.assertEqual(example_names(self.request(), Paper, rule), ['New_59.pdf'])
            declared['attachment'] = 'is_superuser'
            field_permissions.cache_clear()
            with self.assertNumQueries(0):
                self.assertEqual(example_names(request, Paper, rule), [])

    def test_the_example_answers_in_the_first_setup(self):
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': False})
        cache.clear()
        clear_system_config_cache()
        self.client.force_login(self.admin)
        answer = self.client.get(reverse('file_name_example'), {'model': PAPER}, headers={'x-requested-with': 'XMLHttpRequest'})
        self.assertEqual((answer.status_code, answer.json()['names']), (200, []))

    def test_the_example_is_the_name_of_a_real_record(self):
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        cache.clear()
        self.paper('Deed', 'pdf_file', 'attachment')
        self.paper('Newer, without a file')
        address, rule = reverse('file_name_example'), json.dumps({'prefix': 'model', 'fields': ['title']})
        self.client.force_login(self.admin)
        answer = self.client.get(address, {'model': PAPER, 'rule': rule})
        self.assertEqual(answer.json()['names'], ['Paper_Deed.PDF', 'Paper_Deed_Attachment.PDF'])
        self.assertRegex(self.client.get(address, {'model': PAPER}).json()['names'][0], r'^Paper_Pdf_file_\d+_[\d-]+\.PDF$')
        self.assertEqual(self.client.get(address, {'model': VOLUME, 'rule': rule}).json()['names'], [])
        for query in ({'model': 'no.model'}, {'model': PAPER, 'rule': '{'}, {}):
            self.assertEqual(self.client.get(address, query).status_code, 400)
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(address, {'model': PAPER, 'rule': rule}).status_code, 403)


class FetcherTests(FileNamesTestCase):
    def test_a_file_that_is_gone_is_named_in_the_zip(self):
        papers = [self.paper('a', 'pdf_file'), self.paper('b', 'pdf_file', 'attachment')]
        self.rule(Paper, 'none', 'title')
        papers[1].pdf_file.storage.delete(papers[1].pdf_file.name)
        response = fetch_file(self.request(), papers)
        self.assertTrue(response.streaming)
        files = self.zipped(response)
        self.assertEqual(list(files), ['a.PDF', 'b_Attachment.PDF', 'Files left out.txt'])
        self.assertEqual(files['Files left out.txt'].decode('utf-8-sig'), 'Missing on the server: 1\r\n- b.PDF\r\n')

    def test_the_bytes_of_a_zip_can_still_be_asked_for_at_once(self):
        response = fetch_file(self.request(), self.paper('a', 'pdf_file', 'attachment'))
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertEqual(response.content[:2], b'PK')
        self.assertEqual(response.content, b''.join(response))

    def sheet(self, response):
        return list(load_workbook(BytesIO(response.content)).active.values)

    def test_excel_with_chosen_columns(self):
        press = Press.objects.create(name='North')
        Volume.objects.create(title='=1+1', number=112, published=date(2026, 12, 20), press=press, worth=3)
        Volume.objects.create(title='', number=None, weight=1)
        response = fetch_excel(self.request(self.reader), Volume.objects.order_by('pk'), headers={'press__name': 'Printer'},
                               columns=('title', 'worth', 'number', 'published', 'press', 'press__name'))
        rows = self.sheet(response)
        self.assertEqual(rows[0], ('Title', 'Number', 'Published', 'Press', 'Printer'))
        self.assertEqual(rows[1][:2] + rows[1][3:], ('=1+1', 112, 'North', 'North'))
        self.assertEqual(rows[1][2].date(), date(2026, 12, 20))
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="volume_export_2.xlsx"')
        self.assertEqual(ActivityLog.objects.get().details, {'filename': 'volume_export_2.xlsx', 'count': 2})

    def test_excel_without_them_is_what_it_was(self):
        press = Press.objects.create(name='North')
        for number in range(30):
            Volume.objects.create(title=f'v{number}', number=number, published=date(2026, 1, 2), press=press)
        with CaptureQueriesContext(connection) as asked:
            response = fetch_excel(self.request(), Volume.objects.order_by('pk'), hidden_fields=['weight'])
        self.assertEqual(sum('_press" WHERE' in query['sql'] for query in asked), 1)
        book = load_workbook(BytesIO(response.content))
        rows = list(book.active.values)
        first = dict(zip(rows[0], rows[1]))
        self.assertEqual((first['Title'], first['Number'], first['Published'], first['Press']), ('v0', '0', '2026-01-02', 'North'))
        hidden = [rows[0][index] for index, letter in enumerate('ABCDEFGHIJKL') if book.active.column_dimensions[letter].hidden]
        self.assertEqual(hidden, ['Weight', 'Scan', 'Created At'])
        self.assertEqual(book.active.title, 'Excel')


class SettingsTests(FileNamesTestCase):
    RULES = {'downloads': {PAPER: {'offer': ['excel_page', 'files_page'], 'columns': ['title', 'created_at'], 'files': ['pdf_file']}, VOLUME: {'offer': []}},
             'file_names': {PAPER: {'prefix': 'custom', 'text': 'Deed', 'fields': ['title']}}}

    def stored(self):
        return SystemSettings.objects.values_list('tables_config', flat=True).get()

    def test_only_what_is_sound_is_kept(self):
        clean = normalize_tables_config({
            'downloads': {
                'app.a': {'offer': ['files_page', 'excel_page', 'all', 3], 'columns': ['b', 'a', 'b', '../x', None]},
                'app.b': {'offer': []}, 'app.c': {'offer': 'excel_page'}, 'app.d': [], 'nothing': {'offer': []}, 'app.e': {'columns': []},
                'app.f': {'files': ['scan', 'scan', '../x', 'old']}, 'app.g': {'files': ['../x']}, 'app.h': {'files': []},
                'app.i': {'files': None}, 'app.j': {'files': 'pdf_file'}, 'app.k': {'files': {'pdf_file': 1}}, 'app.l': {'files': 'no name'}},
            'file_names': {
                'app.a': {'prefix': 'nonsense', 'fields': ['b', 'a__c', 'b', 'x y'], 'text': ' a\n b '},
                'app.b': {'prefix': 'none', 'fields': []}, 'app.c': {'prefix': 'custom', 'text': '  '}, 'app.d': {'prefix': 'model'},
                'app.e': {'fields': [f'f{number}' for number in range(9)]}}})
        self.assertEqual(clean['downloads'], {
            'app.a': {'offer': ['excel_page', 'files_page'], 'columns': ['b', 'a']}, 'app.b': {'offer': []}, 'app.e': {'columns': []},
            'app.f': {'files': ['scan', 'old']}, 'app.g': {'files': []}, 'app.h': {'files': []},
            'app.j': {'files': ['pdf_file']}, 'app.k': {'files': []}, 'app.l': {'files': []}})
        self.assertEqual({key: rule['fields'] for key, rule in clean['file_names'].items()}, {
            'app.a': ['b', 'a__c'], 'app.d': [], 'app.e': [f'f{number}' for number in range(6)]})
        self.assertEqual(clean['file_names']['app.a'], {'prefix': 'none', 'text': 'a b', 'fields': ['b', 'a__c']})
        self.assertEqual(normalize_tables_config(clean), clean)
        self.assertEqual({key: normalize_tables_config({'downloads': 7, 'file_names': None})[key] for key in ('downloads', 'file_names')},
                         {'downloads': {}, 'file_names': {}})

    def test_the_step_saves_them_and_another_step_leaves_them(self):
        self.client.force_login(self.admin)
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        cache.clear()
        for step, data in (('tables', {'tables_config': json.dumps(self.RULES), 'default_table_density': 'dense'}),
                           ('layout', {'default_form_density': 'dense'})):
            response = self.client.post(reverse('settings_step', args=[step]), data, headers={'x-requested-with': 'XMLHttpRequest'})
            self.assertTrue(response.json().get('success'), response.content[:300])
            self.assertEqual({key: self.stored()[key] for key in self.RULES}, self.RULES)
        self.assertEqual(self.stored()['default_table_density'], 'dense')

    def test_an_earlier_release_and_the_way_back(self):
        self.choose(**self.RULES)
        # What a release before 1.22 does with any save: it drops the keys it does not know, and knows no copy.
        before = {key: value for key, value in self.stored().items() if key not in self.RULES}
        with connection.cursor() as cursor:
            cursor.execute('UPDATE dlux_systemsettings SET tables_config = %s, cache_revision = %s', [json.dumps(before), 'older'])
        cache.clear()
        clear_system_config_cache()
        self.assertEqual({key: get_system_config()['tables_config'][key] for key in self.RULES}, self.RULES)
        # The next save of any setting stores them again.
        SystemSettings.load().save()
        self.assertEqual({key: self.stored()[key] for key in self.RULES}, self.RULES)
        # What was taken away on this release stays away.
        self.choose(downloads={}, file_names={})
        self.assertIsNone(SystemSettings.objects.get().tables_kept)
        self.assertEqual(SystemSettings.load().tables_config['downloads'], {})

    def test_the_log_and_the_review_of_an_import_say_it_in_words(self):
        lines, old, new = table_changes({'columns': {}}, {'columns': {}, **self.RULES}, get_strings('en'))
        self.assertEqual(lines, [
            ('Download · papers', 'Set by the project', 'Excel of this page · Files of this page'),
            ('Download · volumes', 'Set by the project', 'Nothing'),
            ('Excel columns · papers', 'Set by the project', 'Title · Created At'),
            ('Files in the download · papers', 'Set by the project', 'Pdf file'),
            ('File names · papers', 'The standard name', '“Deed” · Title')])
        self.assertEqual(old, new)
        self.client.force_login(self.admin)
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        cache.clear()
        exported = export_system_settings_payload()
        self.assertEqual(exported['settings']['tables_config']['downloads'], {})
        self.assertNotIn('tables_kept', json.dumps(exported))
        exported['settings']['tables_config'].update(self.RULES)
        upload = SimpleUploadedFile('site.json', json.dumps(exported).encode(), content_type='application/json')
        self.assertEqual(self.client.post(reverse('system_settings_import_preview'), {'config_file': upload}).status_code, 200)
        review = self.client.get(reverse('system_settings_import_review')).json()['html']
        self.assertIn('Excel of this page · Files of this page', review)
        for url, data, expected in (('apply', {'apply': ['tables_config']}, self.RULES), ('revert', {}, {'downloads': {}, 'file_names': {}})):
            ActivityLog.objects.all().delete()
            self.assertEqual(self.client.post(reverse(f'system_settings_import_{url}'), data).status_code, 200)
            self.assertEqual({key: self.stored()[key] for key in expected}, expected)
            logged = ActivityLog.objects.get(model_key='dlux.systemsettings')
            self.assertNotIn('tables_kept', logged.details)
            panel = render_log_details_panel(logged.details, logged.model_key)
            self.assertIn('Files of this page', panel)
            self.assertNotIn('files_page', panel)
