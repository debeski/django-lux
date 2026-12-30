"""The search at the top through links: a word in the name of a linked record finds the record, and tells nobody more
than the pages do."""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

from itertools import combinations
from unittest import mock

import django_filters
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.db import connection, models
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext, isolate_apps

from dlux.access import register_modal_queryset_filter, unregister_modal_queryset_filter
from dlux.models import Profile, Scope, ScopeSettings
from dlux.search import _data_by_words, _Linked, _links, _person_names, _readable, run_search, search_data
from dlux.tests.document_files_app.models import LentVolume, Loan, LoanClerk, LoanSlip, Paper, Press, Reader, ShelfLabel, Volume
from dlux.utils import arabic_search_q
from dlux.utils.word_search import asked_words, with_near

User = get_user_model()
LOAN = 'document_files_app.loan'


class LoanFilter(django_filters.FilterSet):
    keyword = django_filters.CharFilter(method='filter_keyword')

    class Meta:
        model = Loan
        fields = []

    def filter_keyword(self, rows, name, value):
        return rows.filter(arabic_search_q(value, ['note', 'reader__name', 'volume__title'], model=rows.model))


@override_settings(DLUX_SEARCH_DATA_MODELS=[LOAN])
class LinkedSearchTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.boss = User.objects.create_superuser('boss', 'boss@x.com', 'pw12345!')
        self.clerk = self.person('clerk', 'view_loan')

    def person(self, name, *permissions):
        user = User.objects.create_user(name, f'{name}@mailbox.test', 'pw12345!')
        user.user_permissions.set(Permission.objects.filter(codename__in=permissions))
        return User.objects.get(pk=user.pk)

    def find(self, text, user=None):
        """By words: the notes of the loans that hold them all, and the missing word of the others."""
        text, words, _limit = asked_words(text, 'words')
        full, near = _data_by_words(user or self.clerk, text, words)
        return [item['label'] for item in full], {item['label']: item['missing'] for item in near}

    def exact(self, text, user=None):
        return [item['label'] for item in search_data(user or self.clerk, text)]

    def assertFound(self, text, notes, user=None):
        """In both kinds of search."""
        self.assertCountEqual(self.find(text, user)[0], notes, f'{text}, by words')
        self.assertCountEqual(self.exact(text, user), notes, f'{text}, exact')


class WhatIsFoundTests(LinkedSearchTestCase):
    def setUp(self):
        super().setUp()
        north, south = Reader.objects.create(name='North Harbour'), Reader.objects.create(name='مكتبة الجنوب')
        maps, tides = Volume.objects.create(title='Maps'), Volume.objects.create(title='Tides of the North')
        for note, reader, volume in (('spring', north, maps), ('summer maps', south, tides), ('autumn', None, maps),
                                     ('winter', south, None), ('harbour', None, None), ('monsoon', north, tides)):
            Loan.objects.create(note=note, reader=reader, volume=volume)

    def test_the_same_as_in_the_list(self):
        """The list of the model searches the linked names too, and both name the same records."""
        with mock.patch('dlux.search.DATA_LIMIT_PER_MODEL', 20):
            for size in (1, 2, 3):
                for group in combinations(('north', 'maps', 'harbour', 'spring', 'المكتبه', 'tides', 'zebra'), size):
                    text = ' '.join(group)
                    listed = with_near(LoanFilter({'keyword': text}, queryset=Loan.objects.all()).qs)
                    near = {loan.note for loan in listed if getattr(loan, 'dlux_near', 0)}
                    full, missing = self.find(text)
                    self.assertCountEqual(full, {loan.note for loan in listed} - near, text)
                    self.assertEqual(set(missing), near, text)
        for text in ('north', 'North Harbour', 'maps', 'tides of', 'harbour north', 'مكتبة'):
            listed = LoanFilter({'keyword': text, 'dlux_match': 'exact'}, queryset=Loan.objects.all()).qs
            self.assertCountEqual(self.exact(text), listed.values_list('note', flat=True), text)

    def test_a_word_is_missing_only_where_no_link_holds_it(self):
        self.assertEqual(self.find('north maps spring'), (['spring'], {'summer maps': 'spring'}))
        self.assertEqual(self.find('north maps zebra'), ([], {'spring': 'zebra', 'summer maps': 'zebra'}))
        # A loan without a reader is one that misses his name.
        self.assertEqual(self.find('north maps autumn'), ([], {'spring': 'autumn', 'summer maps': 'autumn', 'autumn': 'north'}))
        self.assertEqual(self.find('المكتبه winter'), (['winter'], {}))

    def test_the_drop_down(self):
        for match in ('words', 'exact'):
            groups = run_search(self.clerk, 'tides', include_data=True, lang_code='en', match=match)
            self.assertCountEqual([item['label'] for item in groups[-1]['items']], ['summer maps', 'monsoon'], match)

    def test_what_a_record_holds_itself_comes_first(self):
        Loan.objects.bulk_create([Loan(note=f'other {at}', reader=Reader.objects.get(name='North Harbour')) for at in range(9)])
        late = [Loan.objects.create(note='north gate').note, Loan.objects.create(note='gate, north').note]
        self.assertCountEqual(self.find('north')[0][:2], late)
        self.assertCountEqual(self.exact('north')[:2], late)
        self.assertCountEqual(self.find('north gate')[0], late)
        self.assertEqual((len(self.find('north')[0]), len(self.exact('north'))), (5, 5))

    def test_many_links_of_a_record(self):
        red, dark = ShelfLabel.objects.create(name='red label'), ShelfLabel.objects.create(name='dark red')
        Loan.objects.get(note='spring').labels.set([red, dark])
        Loan.objects.get(note='winter').labels.set([dark])
        self.assertFound('red', ['spring', 'winter'])
        self.assertEqual(self.find('red label north'), (['spring'], {}))
        self.assertEqual(self.find('red north autumn'), ([], {'spring': 'autumn'}))

    def test_more_linked_records_than_a_query_names(self):
        """The link is followed from record to record then, and finds the same."""
        reader = self.person('reader', 'view_loan', 'view_reader', 'view_volume', 'view_shelflabel', 'view_paper')
        Loan.objects.create(note='solstice', reader=Reader.objects.create(name='Northern Light'))
        gone = Paper.objects.create(title='North gone')
        Loan.objects.create(note='gone', paper=gone)
        gone.delete()
        self.assertEqual(self.find('gone north', reader), ([], {}))
        Loan.objects.get(note='spring').labels.set([ShelfLabel.objects.create(name=name) for name in ('red label', 'dark red')])
        asked = ('north', 'north maps', 'north maps spring', 'north maps autumn', 'harbour north zebra', 'red', 'red north autumn')

        def answers():
            return [[sorted(map(sorted, self.find(text, user))) for text in asked] + [sorted(self.exact(text, user)) for text in asked]
                    for user in (self.boss, reader, self.clerk)]

        def nobody(rows, user):
            return rows.exclude(name='North Harbour') if rows.model is Reader else rows

        with mock.patch('dlux.search.DATA_LIMIT_PER_MODEL', 20):
            for hidden in (False, True):
                if hidden:
                    register_modal_queryset_filter(nobody)
                    self.addCleanup(unregister_modal_queryset_filter, nobody)
                before = answers()
                with mock.patch('dlux.search.LINKED_LIMIT', 0):
                    self.assertEqual(answers(), before)
                    found = self.find('north maps spring', reader)
                self.assertEqual(found, ([], {'spring': 'north', 'summer maps': 'spring'}) if hidden else (['spring'], {'summer maps': 'spring'}))
                self.assertIn('solstice', before[1][0][1])

    def test_a_word_of_many_linked_records_reads_their_table_no_more_often(self):
        with mock.patch('dlux.search.LINKED_LIMIT', 0), CaptureQueriesContext(connection) as asked:
            self.assertEqual(self.find('north maps zebra', self.boss)[1], {'spring': 'zebra', 'summer maps': 'zebra'})
        last = [one['sql'] for one in asked.captured_queries if 'dlux_missing' in one['sql']][-1]
        # Once for each of the two links to readers, whatever the number of words.
        self.assertEqual(last.count('JOIN "document_files_app_reader"'), 2)
        self.assertNotIn('FROM "document_files_app_reader"', last)

    def test_a_linked_table_is_read_once_and_only_where_there_is_room(self):
        def readings(text, user):
            with CaptureQueriesContext(connection) as asked:
                self.find(text, user)
            return sum('FROM "document_files_app_reader"' in one['sql'] for one in asked.captured_queries)

        # Two fields of a loan lead to readers.
        self.assertEqual(readings('north maps zebra', self.boss), 1)
        Loan.objects.bulk_create([Loan(note=f'quay {at}') for at in range(5)])
        self.assertEqual(readings('quay', self.boss), 0)


@override_settings(DLUX_SEARCH_DATA_MODELS=[LOAN, 'document_files_app.reader', 'document_files_app.volume'])
class ReadOnceTests(LinkedSearchTestCase):
    """The texts of a table are compared once, for its own records and for those that link to it."""

    def setUp(self):
        super().setUp()
        self.viewer = self.person('viewer', 'view_loan', 'view_reader', 'view_volume')

    def comparisons(self, text, user):
        """The questions that go through the texts of all readers for ``text``."""
        with CaptureQueriesContext(connection) as asked:
            self.find(text, user)
        found = [one['sql'].partition(' WHERE ')[2] for one in asked.captured_queries if 'FROM "document_files_app_reader"' in one['sql']]
        return [one for one in found if any(sign in one for sign in ('REGEXP', '~*', 'LIKE')) and '"id" IN' not in one]

    def test_a_table_is_read_once(self):
        for name in ('ميناء الشمال', 'مكتبة الجنوب', 'ميناء الغرب'):
            Loan.objects.create(note='عقد', reader=Reader.objects.create(name=name, phone='0915'))
        for user in (self.boss, self.viewer):
            for text in ('ميناء', 'ميناء الشمال', 'عقد ميناء الشمال', 'الميناء الشمال القديم جدا'):
                self.assertEqual(len(self.comparisons(text, user)), 1, text)
            # The whole text by itself, for letters that have capitals.
            self.assertEqual(len(self.comparisons('harbour lease zebra', user)), 2)
        with mock.patch.object(_Linked, '_holding', side_effect=ValueError):
            self.assertEqual(self.find('ميناء الشمال', self.viewer)[0], ['ميناء الشمال'])

    def test_the_fields_of_a_record_are_not_one_text(self):
        reader = Reader.objects.create(name='مكتبة الميناء', phone='الشمال', remark='')
        self.assertEqual(self.find('ميناء شمال', self.viewer)[0], [reader.name])
        for text in ('"الميناء الشمال"', '"الميناءالشمال"'):
            self.assertEqual(self.find(text, self.viewer)[0], [], text)
        for text in ('الميناء الشمال', 'الميناء\x1fالشمال'):
            self.assertEqual(self.exact(text, self.viewer), [], text)

    def test_the_same_however_many_records_hold_the_words(self):
        """By their keys, and by their texts where they are too many to name."""
        names = [' '.join(group) for group in combinations(('ميناء', 'الشمال', 'شمال', 'قديم', 'Harbour'), 2)]
        readers = Reader.objects.bulk_create([Reader(name=name, phone=f'09{at}') for at, name in enumerate(names * 9)])
        volumes = Volume.objects.bulk_create([Volume(title=name, number=at) for at, name in enumerate(names)])
        Loan.objects.bulk_create([Loan(note=names[at % 7] if at % 3 else '', reader=reader, volume=volumes[at % 10])
                                  for at, reader in enumerate(readers)])

        def answers():
            return [(sorted(full), set(near), sorted(self.exact(text, user))) for user in (self.viewer, self.clerk) for text in (
                'ميناء', 'ميناء الشمال', 'الشمال ميناء', 'شمال قديم', 'قديم الميناء الشمال', 'ميناء harbour', 'harbour', '7 ميناء',
                'ميناء شمال غرب', 'الشمال harbour 0911', '"ميناء قديم" شمال', 'ال ميناء') for full, near in [self.find(text, user)]]

        with mock.patch('dlux.search.DATA_LIMIT_PER_MODEL', 200), mock.patch.object(_data_by_words, '__defaults__', (900,)), \
                mock.patch.object(search_data, '__defaults__', (None, 900)):
            before = answers()
            for most in (0, 20, 60):
                with mock.patch('dlux.search.LINKED_LIMIT', most):
                    self.assertEqual(answers(), before, most)
        self.assertTrue(all(full for full, _near, _exact in before[:6]))

    def test_capitals_that_only_the_exact_text_knows(self):
        """The database takes this letter for an I, no spelling does. So neither word finds the name by itself."""
        Reader.objects.create(name='ıssız kış')
        if not self.exact('ISSIZ KIŞ', self.viewer):
            self.skipTest('This database takes no ı for an I.')
        for text in ('ISSIZ', 'ISSIZ KIŞ'):
            self.assertEqual(self.find(text, self.viewer)[0], ['ıssız kış'], text)

    def test_the_first_with_words_side_by_side_are_enough(self):
        """Not all records with one of the words are read where many hold them together."""
        sides = ['ميناء الشمال'] * 2 + ['ميناء الغرب'] * 19 + ['ميناء الشمال'] * 40
        Reader.objects.bulk_create([Reader(name=side) for side in sides])
        with override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.reader']), CaptureQueriesContext(connection) as asked:
            self.assertEqual(self.find('ميناء الشمال', self.viewer)[0], ['ميناء الشمال'] * 5)
        limits = [int(one['sql'].rpartition(' LIMIT ')[2]) for one in asked.captured_queries if 'FROM "document_files_app_reader"' in one['sql']]
        self.assertEqual(limits, [21, 5])


class OtherKeysTests(LinkedSearchTestCase):
    """The records of a model are not named by keys that a query cannot take so many of, or not at all."""

    @override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.lentvolume'])
    def test_keys_that_are_no_whole_numbers(self):
        name = 'قارب ميناء شمال بحر نهر جسر باب دار ركن'
        LentVolume.objects.bulk_create([LentVolume(name=name) for _at in range(1900)] + [LentVolume(name='مرسى قديم')], batch_size=500)
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(self.find(f'{name} زرافة', self.boss), ([], {name: 'زرافة'}))
        self.assertLess(max(len(one['sql']) for one in asked.captured_queries), 100_000)
        self.assertEqual(self.find('قديم مرسى', self.boss)[0], ['مرسى قديم'])
        self.assertEqual(self.find('قديم مرسى زرافة', self.boss), ([], {'مرسى قديم': 'زرافة'}))

    @isolate_apps('dlux.tests.document_files_app')
    def test_a_key_of_several_fields(self):
        class Berth(models.Model):
            pk = models.CompositePrimaryKey('quay', 'place')
            quay, place = models.IntegerField(), models.IntegerField()
            name = models.CharField(max_length=50)

            class Meta:
                app_label = 'document_files_app'

            def __str__(self):
                return self.name

        with connection.cursor() as cursor:
            cursor.execute(f'CREATE TABLE {Berth._meta.db_table} (quay integer, place integer, name varchar(50), PRIMARY KEY (quay, place))')
        for place, name in enumerate(('ميناء قديم كبير', 'كبير ميناء')):
            Berth.objects.create(quay=1, place=place, name=name)
        with mock.patch('dlux.search._searchable_models', return_value=[Berth]):
            self.assertCountEqual(self.find('ميناء كبير', self.boss)[0], ['ميناء قديم كبير', 'كبير ميناء'])
            self.assertEqual(self.find('كبير قديم ميناء', self.boss), (['ميناء قديم كبير'], {'كبير ميناء': 'قديم'}))


class ShownNamesTests(LinkedSearchTestCase):
    """The clerk may not view readers, so their shown names decide."""

    def test_a_common_word_beside_a_rare_one(self):
        many = Reader.objects.bulk_create([Reader(name=f'Trading Company {at}') for at in range(250)])
        Loan.objects.bulk_create([Loan(note=f'deal {at}', reader=reader) for at, reader in enumerate(many)])
        Loan.objects.create(note='lease paper', reader=Reader.objects.create(name='Trading Company Nour'))
        for text in ('nour', 'company nour', 'trading company nour', 'lease company nour', 'lease paper company'):
            self.assertEqual(self.find(text)[0], ['lease paper'], text)
            listed = LoanFilter({'keyword': text}, queryset=Loan.objects.all()).qs
            self.assertEqual([loan.note for loan in listed], ['lease paper'], text)
        self.assertEqual(self.find('lease paper company')[1], {})
        self.assertEqual(self.find('lease company zebra'), ([], {'lease paper': 'zebra'}))
        self.assertFound('company nour', ['lease paper'])
        self.assertEqual((len(self.find('company')[0]), len(self.exact('company'))), (5, 5))

    def test_what_only_a_field_holds_does_not_hide_a_name(self):
        """More records than are compared at first hold the text where the clerk does not see it."""
        for at in range(40):
            Loan.objects.create(note=f'other {at}', reader=Reader.objects.create(name=f'Reader {at}', phone=f'555{at}'))
        Loan.objects.create(note='the loan', reader=Reader.objects.create(name='Room 555'))
        self.assertFound('555', ['the loan'])

    def test_a_name_does_not_bear_out_a_guess(self):
        """The name says "Somebody", which is in no field. The answer would tell whether the number is right."""
        Loan.objects.create(note='the deal', reader=Reader.objects.create(name='Sam Hill', phone='555012', anonymous=True))
        for text in ('deal somebody 555012', 'deal somebody 555013', 'somebody 555012', 'somebody 555013'):
            self.assertEqual(self.find(text), ([], {}), text)

    def test_many_links_by_name(self):
        red, dark = ShelfLabel.objects.create(name='red label'), ShelfLabel.objects.create(name='dark blue')
        Loan.objects.create(note='both').labels.set([red, dark])
        Loan.objects.create(note='one').labels.set([dark])
        self.assertFound('red', ['both'])
        self.assertEqual(self.find('red dark'), (['both'], {}))
        self.assertEqual(self.find('red dark zebra'), ([], {'both': 'zebra'}))

    def test_what_is_read_for_the_names(self):
        press = Press.objects.create(name='Quill')

        def asked(size):
            Loan.objects.all().delete()
            for at in range(size):
                reader = Reader.objects.create(name=f'Sam Hill {at}', history='long')
                Loan.objects.create(note=f'loan {at}', reader=reader, volume=Volume.objects.create(title=f'Hill {at}', press=press))
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(len(self.find('hill')[0]), min(size, 5))
            return [query['sql'] for query in queries.captured_queries]

        with mock.patch.object(Volume, '__str__', lambda volume: f'{volume.title} ({volume.press})'):
            asked(1)
            few, many = asked(6), asked(18)
        self.assertEqual(len(many), len(few))
        names = [sql for sql in many if 'FROM "document_files_app_reader"' in sql]
        self.assertEqual(len(names), 2)
        self.assertFalse([sql for sql in names if '"history"' in sql])


class WhoFindsTests(LinkedSearchTestCase):
    """Nobody learns through a link what the pages do not show him."""

    def loan(self, note='the loan', **links):
        return Loan.objects.create(note=note, **links)

    def test_a_reader_who_may_not_be_viewed_is_found_by_the_name_alone(self):
        """The clerk sees the name on the loan, but not the phone."""
        self.loan(reader=Reader.objects.create(name='Sam Hill', phone='555012', remark='late payer', history='once lost a book', level='gold'))
        viewer = self.person('viewer', 'view_loan', 'view_reader')
        for text, clerk, may_view, boss in (
                ('hill', 1, 1, 1), ('555012', 0, 1, 1),
                ('late payer', 0, 0, 1),  # Hidden from both by the model.
                ('once lost', 0, 0, 0), ('gold', 0, 0, 0)):  # A long text, and the code of a choice.
            for user, seen in ((self.clerk, clerk), (viewer, may_view), (self.boss, boss)):
                self.assertFound(text, ['the loan'] * seen, user)
        self.assertEqual(self.find('loan hill 555012'), ([], {'the loan': '555012'}))

    def test_what_no_person_wrote(self):
        """The checksum of a linked file is no name, but a project may ask for it."""
        self.loan(reader=Reader.objects.create(name='Sam Hill', checksum='fee0beef'))
        self.assertFound('fee0', [], self.boss)
        with override_settings(DLUX_SEARCH_DATA_LINKS={LOAN: ['reader__checksum']}):
            self.assertFound('fee0', ['the loan'], self.boss)
            self.assertFound('fee0', [])

    def test_a_link_that_is_the_key_of_its_record(self):
        for title in ('Maps', 'Tides'):
            LoanSlip.objects.create(volume=Volume.objects.create(title=title, lending_token='abc777'), note=f'slip {title[0]}')
        with override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.loanslip']):
            for user in (self.boss, self.person('viewer', 'view_loanslip'), self.person('both', 'view_loanslip', 'view_volume')):
                self.assertFound('maps', ['slip M'], user)
                self.assertFound('abc777', [], user)
                self.assertEqual(self.find('slip tides zebra', user), ([], {'slip T': 'zebra'}))

    @isolate_apps('dlux.tests.document_files_app')
    def test_the_link_to_the_record_that_it_extends(self):
        """Its fields are those of the record itself."""
        class Atlas(Volume):
            volume = models.OneToOneField(Volume, models.CASCADE, parent_link=True, primary_key=True, related_name='+')

            class Meta:
                app_label = 'document_files_app'

        self.assertEqual([field.name for field, _names in _links(Atlas, self.boss)], ['press', 'labels'])

    def test_a_name_that_the_record_does_not_show(self):
        self.loan(reader=Reader.objects.create(name='Sam Hill', anonymous=True))
        self.assertFound('hill', [])
        self.assertFound('hill', ['the loan'], self.person('viewer', 'view_loan', 'view_reader'))

    def test_a_name_that_cannot_be_told(self):
        self.loan(reader=Reader.objects.create(name='Sam Hill'))
        with mock.patch.object(Reader, '__str__', side_effect=ValueError):
            self.assertFound('hill', [])

    def test_a_hidden_link(self):
        self.loan(guarantor=Reader.objects.create(name='Sam Hill'))
        viewer = self.person('viewer', 'view_loan', 'view_reader', 'change_loan', 'change_reader')
        for user, seen in ((self.clerk, 0), (viewer, 0), (self.boss, 1)):
            self.assertFound('hill', ['the loan'] * seen, user)
        self.assertEqual(self.find('the loan hill', viewer), ([], {'the loan': 'hill'}))

    def test_a_field_whose_name_speaks_of_a_secret(self):
        self.loan(volume=Volume.objects.create(title='Maps', lending_token='abc777'))
        self.assertFound('maps', ['the loan'], self.boss)
        self.assertFound('abc777', [], self.boss)

    def test_rows_that_the_person_may_not_read(self):
        viewer = self.person('viewer', 'view_loan', 'view_reader')
        self.loan(reader=Reader.objects.create(name='Sam Hill'))

        def nobody(rows, user):
            return rows.filter(name='Nobody') if rows.model is Reader else rows

        self.assertFound('hill', ['the loan'], viewer)
        register_modal_queryset_filter(nobody)
        self.addCleanup(unregister_modal_queryset_filter, nobody)
        for user in (self.clerk, viewer, self.boss):
            self.assertFound('hill', [], user)

    def test_another_scope_and_a_deleted_record(self):
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        cache.clear()
        mine, theirs = Scope.objects.create(name='Mine'), Scope.objects.create(name='Theirs')
        self.clerk.profile.scope = mine
        self.clerk.profile.save()
        gone = Paper.objects.create(title='Deed gone', scope=mine)
        self.loan('one', paper=Paper.objects.create(title='Deed one', scope=mine))
        self.loan('two', paper=Paper.objects.create(title='Deed two', scope=theirs))
        self.loan('three', paper=gone)
        gone.delete()
        self.assertFound('deed', ['one'], User.objects.get(pk=self.clerk.pk))
        self.assertFound('deed', ['one', 'two'], self.boss)
        self.assertFound('theirs', [], self.boss)

    def test_a_name_behind_another_link_that_the_person_may_not_read(self):
        """One reader may be read and holds the word where it is not shown, the paper shows it and may not be read."""
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        cache.clear()
        mine, theirs = Scope.objects.create(name='Mine'), Scope.objects.create(name='Theirs')
        self.clerk.profile.scope = mine
        self.clerk.profile.save()
        reader = Reader.objects.create(name='Sam Hill', anonymous=True)
        self.loan('one', reader=reader, paper=Paper.objects.create(title='Hill deed', scope=mine))
        self.loan('two', reader=reader, paper=Paper.objects.create(title='Hill deed', scope=theirs))
        self.assertFound('hill', ['one'], User.objects.get(pk=self.clerk.pk))

    def test_users_by_the_name_and_never_by_the_address(self):
        sara = User.objects.create_user('sara77', 'sara@hidden.test', 'pw12345!', first_name='Sara', last_name='Quill')
        self.loan('of a clerk', clerk=sara)
        self.loan('of a helper', helper=LoanClerk.objects.get(pk=sara.pk))
        self.loan('own', clerk=self.clerk)
        both = ['of a clerk', 'of a helper']
        for text in ('sara77', 'quill'):
            self.assertFound(text, both, self.boss)
            # Whoever does not manage users finds nobody else by a link, whatever may be viewed.
            for name, permissions in ((f'a{text}', ()), (f'b{text}', ('view_user', 'view_loanclerk'))):
                self.assertFound(text, [], self.person(name, 'view_loan', *permissions))
        self.assertFound('hidden.test', [], self.boss)
        self.assertFound('clerk', ['of a clerk', 'own'])
        self.assertFound('mailbox', [])

    def test_a_link_to_a_profile_goes_by_the_name_of_its_user(self):
        # No fixture has such a link: a portable backup would take the profiles along.
        sara = User.objects.create_user('sara77', 'sara@hidden.test', 'pw12345!', last_name='Quill')
        names = tuple(_person_names(Profile, self.boss))
        for user, text, keys in ((self.boss, 'quill', [sara.profile.pk]), (self.boss, 'hidden', []), (self.clerk, 'sara77', [])):
            self.assertEqual(_Linked(user, [text])._holding(_readable(user, Profile), names), [keys], text)

    def test_a_person_is_found_once(self):
        with override_settings(DLUX_SEARCH_DATA_MODELS=None):
            self.assertFound('clerk', ['clerk'], self.boss)

    def test_a_manager_of_users_finds_them_by_the_shown_name(self):
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        cache.clear()
        scope = Scope.objects.create(name='Mine')
        chief = self.person('chief', 'view_loan')
        sara = User.objects.create_user('sara77', 'sara@hidden.test', 'pw12345!', first_name='Sara', last_name='Quill')
        for user in (chief, sara):
            user.profile.scope = scope
            user.profile.save()
        self.loan(clerk=sara)
        chief = User.objects.get(pk=chief.pk)
        self.assertFound('sara77', ['the loan'], chief)
        # The loan shows the user name, the list of users the full name.
        self.assertFound('quill', [], chief)
        chief.user_permissions.add(Permission.objects.get(codename='view_user'))
        self.assertFound('quill', ['the loan'], User.objects.get(pk=chief.pk))

    def test_links_that_say_nothing_of_the_record(self):
        writer = User.objects.create_user('writer', first_name='Quentin')
        self.loan(created_by=writer, group=Group.objects.create(name='Night shift'))
        for text in ('writer', 'quentin', 'night'):
            self.assertFound(text, [], self.boss)


class ChosenLinksTests(LinkedSearchTestCase):
    def setUp(self):
        super().setUp()
        reader = Reader.objects.create(name='Sam Hill', phone='555012', remark='late payer', history='once lost a book')
        Loan.objects.create(note='the loan', reader=reader, guarantor=Reader.objects.create(name='Ann Moss'),
                            volume=Volume.objects.create(title='Maps'), clerk=self.clerk)

    def found(self, chosen, user=None):
        """Which of these texts find the loan with the setting."""
        texts = ('hill', '555012', 'once lost', 'late payer', 'moss', 'maps', 'boss@x', 'clerk@mailbox', 'clerk')
        with override_settings(DLUX_SEARCH_DATA_LINKS=chosen):
            by_words = [text for text in texts if self.find(text, user or self.boss)[0]]
            self.assertEqual([text for text in texts if self.exact(text, user or self.boss)], by_words)
        return by_words

    def test_a_project_chooses(self):
        every = ['hill', '555012', 'late payer', 'moss', 'maps', 'clerk']
        self.assertEqual(self.found(True), every)
        self.assertEqual(self.found({'document_files_app.volume': False}), every)
        for off in (False, {'document_files_app.Loan': False}, {LOAN: []}):
            self.assertEqual(self.found(off), [])
        self.assertEqual(self.found({LOAN: ['volume', 'reader__phone']}), ['555012', 'maps'])
        self.assertEqual(self.found({LOAN: 'reader'}), ['hill', '555012', 'late payer'])
        # A long text too, where the project names it.
        self.assertEqual(self.found({LOAN: ['reader__history', 'reader__name']}), ['hill', 'once lost'])

    def test_a_choice_shows_nobody_more(self):
        chosen = {LOAN: ['reader__phone', 'reader__history', 'reader__remark', 'guarantor__name', 'clerk__email', 'created_by', 'nothing__here']}
        self.assertEqual(self.found(chosen, self.clerk), [])
        self.assertEqual(self.found(chosen, self.person('viewer', 'view_loan', 'view_reader')), ['555012', 'once lost'])
        self.assertEqual(self.found({LOAN: ['clerk__email']}), [])
