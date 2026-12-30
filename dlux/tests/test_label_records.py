"""What stands in the records of a field with second labels: the look at them, the numbers and the list for the step Tables and data, and the sign in a list."""
from io import BytesIO
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_tables2 as tables
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from dlux import label_records
from dlux.api import label_records as label_records_api
from dlux.fetcher import fetch_excel
from dlux.models import SecondLabel
from dlux.second_labels import write
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import Paper, Shelf, Ware
from dlux.tests.test_second_labels_main import MainTests, WARE
from dlux.tests.test_second_labels_shown import User
from dlux.utils.table_fields import is_drawn

LAMP, NAIL = 'مصباح', 'مسمار'
NAME = f'{WARE}.name'


class RecordsTests(MainTests):
    def wares(self, *names):
        return Ware.objects.bulk_create([Ware(name=name) for name in names])

    def look(self, *names):
        Ware.objects.all().delete()
        self.wares(*names)
        return label_records.look(self.admin, Ware, 'name')


class LookTests(RecordsTests, TestCase):
    def test_which_language_nearly_all_of_them_are_in(self):
        for arabic, english, verdict, share in ((0, 20, 'clear', 100), (2, 18, 'clear', 90), (11, 89, 'mixed', 89), (8, 12, 'mixed', 60)):
            with self.subTest(arabic=arabic, english=english):
                found = self.look(*[LAMP] * arabic, *['Lamp'] * english)
                self.assertEqual((found['verdict'], found['shares'][0]), (verdict, [['en'], share]))
                self.assertEqual(sum(share for _its, share in found['shares']), 100)

    def test_too_few_and_nothing_that_tells(self):
        self.assertEqual(self.look(*['Lamp'] * 19)['verdict'], 'few')
        self.assertEqual(self.look()['verdict'], 'few')
        self.assertEqual(self.look('', *['Lamp'] * 19)['verdict'], 'few')
        self.assertEqual(self.look(*['HP 400'] * 19, *['Lamp'] * 19)['verdict'], 'codes')
        self.assertEqual(self.look(*['HP 400'] * 20), {'verdict': 'codes', 'shares': []})

    def test_two_languages_with_the_same_letters_stand_together(self):
        self.with_french()
        self.assertEqual(self.look(*['Lamp'] * 20)['shares'], [[['en', 'fr'], 100]])

    def test_the_newest_and_the_oldest(self):
        with mock.patch.object(label_records, 'FROM_EACH_END', 10):
            self.assertEqual(self.look(*['Lamp'] * 10, *[LAMP] * 200, *['Lamp'] * 10)['shares'], [[['en'], 100]])

    def test_the_trash_is_not_looked_at(self):
        papers = [Paper.objects.create(title='Lamp') for _ in range(20)]
        self.assertEqual(label_records.look(self.admin, Paper, 'title')['verdict'], 'clear')
        papers[0].delete()
        self.assertEqual(label_records.look(self.admin, Paper, 'title')['verdict'], 'few')


class CountTests(RecordsTests, TestCase):
    def setUp(self):
        super().setUp()
        self.made = self.wares(LAMP, 'Lamp', 'Head Office', 'HP 400', 'طابعة HP LaserJet', 'Red lamp', '', 'Nail')
        write(self.made[1], 'name', 'ar', LAMP)

    def test_what_is_in_another_language_and_what_has_no_text_in_the_main_one(self):
        self.assertEqual(label_records.count(self.admin, Ware, 'name', 'ar'), {'turned': 4, 'missing': 3, 'more': False})
        self.assertEqual(label_records.count(self.admin, Ware, 'name', 'en'), {'turned': 1, 'missing': 1, 'more': False})
        Ware.objects.filter(name='Lamp').update(name='Lantern')
        self.assertEqual(label_records.count(self.admin, Ware, 'name', 'ar')['missing'], 4, 'a text for an earlier original is none')
        self.made[1].refresh_from_db()
        write(self.made[1], 'name', 'ar', '')
        self.assertEqual(label_records.count(self.admin, Ware, 'name', 'ar')['missing'], 4, 'nor is an emptied one')

    def test_every_page_of_them_and_no_more_than_there_is_time_for(self):
        self.wares(*['Rope'] * 7, *[NAIL] * 3)
        with mock.patch.object(label_records, '_KEYS_AT_ONCE', 2):
            self.assertEqual(label_records.count(self.admin, Ware, 'name', 'ar'), {'turned': 11, 'missing': 10, 'more': False})
            with mock.patch.object(label_records, 'MOST_SECONDS', -1):
                self.assertEqual(label_records.count(self.admin, Ware, 'name', 'ar'), {'turned': 2, 'missing': 2, 'more': True})

    def test_the_newest_without_one_each_with_its_address(self):
        address = 'dlux.search._default_data_url'
        with mock.patch(address, side_effect=lambda record: f'/wares/{record.pk}/' if record.name != 'Nail' else None):
            found = label_records.without_main(self.admin, Ware, 'name', 'ar')
        self.assertEqual(found, [{'text': 'Nail', 'url': ''}, {'text': 'Red lamp', 'url': f'/wares/{self.made[5].pk}/'},
                                 {'text': 'Head Office', 'url': f'/wares/{self.made[2].pk}/'}])
        with mock.patch.object(label_records, 'MOST_SHOWN', 2):
            self.assertEqual([one['text'] for one in label_records.without_main(self.admin, Ware, 'name', 'ar')], ['Nail', 'Red lamp'])

    def test_no_look_writes_anything(self):
        before = SecondLabel.objects.count()
        for ask in (label_records.count, label_records.without_main):
            ask(self.admin, Ware, 'name', 'ar')
        self.assertEqual(SecondLabel.objects.count(), before)


class AddressTests(RecordsTests, TestCase):
    def ask(self, do, *fields, status=200, **more):
        self.client.force_login(self.admin)
        answer = self.client.post(reverse('label_records'), {'do': do, 'field': fields, **more})
        self.assertEqual(answer.status_code, status, (do, fields, more))
        return answer.json()

    def test_each_answer(self):
        self.wares(*['Lamp'] * 20)
        self.assertEqual(self.ask('look', NAME)['found'], {NAME: {'verdict': 'clear', 'shares': [[['en'], 100]]}})
        self.assertEqual(self.ask('count', NAME, main='ar')['found'], {NAME: {'turned': 20, 'missing': 20, 'more': False}})
        self.assertEqual(len(self.ask('show', NAME, main='ar')['found'][NAME]), 20)

    def test_a_field_that_is_off_is_looked_at_too(self):
        self.assertEqual(self.ask('look', 'document_files_app.volume.title')['found']['document_files_app.volume.title']['verdict'], 'few')

    def test_what_takes_long_is_asked_for_again(self):
        with mock.patch.object(label_records_api, 'A_WHILE', -1):
            self.assertEqual(list(self.ask('look', NAME, f'{WARE}.supplier_note')['found']), [NAME])

    def test_who_and_what(self):
        self.ask('look', status=400)
        for wrong in ('nothing.here.name', f'{WARE}.gone', f'{WARE}.price', f'{WARE}.grade', 'name', 'auth.user.password', 'auth.user.username',
                      'document_files_app.imprint.name'):
            self.ask('look', NAME, wrong, status=400)
        self.ask('count', NAME, status=400)
        self.ask('count', NAME, main='typed', status=400)
        self.ask('else', NAME, main='ar', status=400)
        self.assertEqual(self.client.get(reverse('label_records')).status_code, 405)
        self.admin.is_superuser, self.admin.is_staff = False, True
        self.admin.save()
        for do in ('look', 'count', 'show'):
            self.ask(do, NAME, main='ar', status=403)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('label_records'), {'do': 'look', 'field': NAME}).status_code, 302)


class WareTable(DluxTable):
    again = tables.Column(accessor='name', linkify=lambda record: f'/ware/{record.pk}/')

    class Meta(DluxTable.Meta):
        model = Ware
        fields = ('name', 'price', 'again')


class SignTests(RecordsTests, TestCase):
    """The small letter behind a text in a list whose text in the main language is missing."""

    def setUp(self):
        super().setUp()
        self.made = self.wares(LAMP, 'Lamp', 'Nail', 'HP 400')
        write(self.made[0], 'name', 'en', 'Lamp')
        write(self.made[1], 'name', 'ar', LAMP)

    def cells(self, column='name', user=None, language='en', table=WareTable):
        request = self.request(language, user=user)
        return [str(row.get_cell(column)) for row in table(Ware.objects.order_by('pk'), request=request).rows]

    def one_who_may(self, *codenames):
        user, _made = User.objects.get_or_create(username='clerk')
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        return User.objects.get(pk=user.pk)

    def test_it_stands_where_the_text_is_missing_and_says_so(self):
        for language, words in (('en', 'Arabic text is missing'), ('ar', 'النص بالعربية ناقص')):
            for column in ('name', 'again'):
                signs = [f'data-letter="ع" title="{words}" aria-label="{words}"' in cell for cell in self.cells(column, language=language)]
                self.assertEqual(signs, [False, False, True, False], (language, column))
        write(self.made[2], 'name', 'ar', NAIL)
        self.assertNotIn('data-letter', ''.join(self.cells()))
        Ware.objects.filter(pk=self.made[2].pk).update(name='Bolt')
        self.assertIn('data-letter', ''.join(self.cells()), 'the text was for another original')

    def test_the_text_of_the_cell_stays_as_it_is_and_escaped(self):
        self.wares('<b>Rope</b> long')
        self.assertTrue(self.cells()[-1].startswith('&lt;b&gt;Rope&lt;/b&gt; long<span class="dlux-label-missing"'))

    def test_only_for_who_may_change_the_records(self):
        self.assertNotIn('data-letter', ''.join(self.cells(user=self.one_who_may('view_ware'))))
        self.assertIn('data-letter', ''.join(self.cells(user=self.one_who_may('view_ware', 'change_ware'))))

    def test_as_typed_and_off_have_none(self):
        self.turn_on({WARE: {'name': {'mode': 'site', 'main': 'typed'}}})
        self.assertNotIn('data-letter', ''.join(self.cells()))
        self.turn_on({WARE: {'name': 'off'}})
        self.assertNotIn('data-letter', ''.join(self.cells()))

    def test_no_file_and_no_title_has_it(self):
        request = self.request('en')
        rows = Ware.objects.order_by('pk')
        sheet = load_workbook(BytesIO(fetch_excel(request, rows, columns=('name',)).content)).active
        plain = ['Lamp', 'Lamp', 'Nail', 'HP 400']
        self.assertEqual([value for value, in sheet.iter_rows(min_row=2, values_only=True)], plain)
        table = WareTable(rows, request=request)
        self.assertEqual([row[0] for row in list(table.as_values())[1:]], plain)
        self.assertEqual(table.get_dlux_record_name(self.made[2]), 'Nail')
        self.assertFalse(is_drawn(table, 'name', table.columns['name'].column), 'it is no drawing of the project')

    def test_a_page_costs_the_same_with_and_without(self):
        def queries():
            self.request('en')
            with CaptureQueriesContext(connection) as asked:
                self.cells()
            return len(asked)

        queries()
        without = queries()
        Ware.objects.update(name='Rope')
        self.assertEqual(queries(), without)

    def test_not_behind_a_linked_record(self):
        class ShelfTable(DluxTable):
            best = tables.Column(accessor='best_ware__name')

            class Meta(DluxTable.Meta):
                model = Shelf
                fields = ('name', 'best')

        self.turn_on({WARE: {'name': 'site'}, 'document_files_app.shelf': {'name': 'site'}})
        shelf = Shelf.objects.create(name='Top', best_ware=self.made[2])
        row = ShelfTable([shelf], request=self.request('en')).rows[0]
        self.assertEqual((str(row.get_cell('best')), 'data-letter' in row.get_cell('name')), ('Nail', True))
