"""Linked records found by their texts in the site's other languages, in lists and at the top, and by whom."""
from itertools import combinations
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, models
from django.db.models import Q, Value
from django.db.models.functions import Concat
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext, isolate_apps

from dlux.access import register_modal_queryset_filter, unregister_modal_queryset_filter
from dlux.linked_texts import _way_to
from dlux.models import Profile
from dlux.search import _data_by_words, _Linked, _readable, search_data
from dlux.second_labels import other_names, write
from dlux.tests.document_files_app.models import Imprint, Loan, Press, Reader, Shelf, ShelfLabel, Volume, Ware, WareLine
from dlux.tests.test_second_labels_shown import ShownTests
from dlux.utils import arabic_search_q, search_by_words
from dlux.utils.word_search import asked_words, with_near

User = get_user_model()
LOAN = 'document_files_app.loan'
ON = {
    'document_files_app.press': {'name': 'hand'}, 'document_files_app.volume': {'title': 'hand', 'lending_token': 'hand'},
    'document_files_app.reader': {'name': 'hand', 'phone': 'hand', 'remark': 'hand'}, 'document_files_app.shelflabel': {'name': 'hand'},
    'document_files_app.loan': {'note': 'hand'}, 'document_files_app.ware': {'name': 'hand'}, 'auth.user': {'first_name': 'hand'},
}


def asking(model, *paths, **more):
    """A FilterSet that searches these paths, the way most projects write it."""
    def ask(self, rows, name, value):
        condition = Q()
        for path in paths:
            condition |= Q(**{f'{path}__icontains': value})
        return rows.filter(condition, **more).distinct()

    return type('Search', (django_filters.FilterSet,), {
        'keyword': django_filters.CharFilter(method='ask'), 'ask': ask, 'Meta': type('Meta', (), {'model': model, 'fields': []})})


@override_settings(DLUX_SEARCH_DATA_MODELS=[LOAN])
class LinkedTextsTestCase(ShownTests, TestCase):
    paths = 'note', 'reader__name', 'reader__phone', 'volume__title', 'labels__name'

    def setUp(self):
        super().setUp()
        self.turn_on(ON)
        self.clerk = self.person('clerk', 'view_loan')
        self.request()

    def person(self, name, *permissions):
        user = User.objects.create_user(name)
        user.user_permissions.set(Permission.objects.filter(codename__in=permissions))
        return User.objects.get(pk=user.pk)

    def reader(self, name, arabic, phone='', arabic_phone='', **values):
        reader = Reader.objects.create(name=name, phone=phone, **values)
        write(reader, 'name', 'ar', arabic)
        if arabic_phone:
            write(reader, 'phone', 'ar', arabic_phone)
        return reader

    def listed(self, text, user=None, search=None, **address):
        """``{note: does it miss a word}``"""
        request = self.request(user=user or self.admin)
        search = search or asking(Loan, *self.paths)
        rows = with_near(search({'keyword': text, **address}, queryset=search.Meta.model.objects.all(), request=request).qs)
        return {str(row): getattr(row, 'dlux_near', 0) for row in rows}

    def top(self, text, user=None):
        user = user or self.admin
        self.request('en', user=user)
        text, words, _limit = asked_words(text, 'words')
        full, near = _data_by_words(user, text, words)
        return [item['label'] for item in full], {item['label']: item['missing'] for item in near}

    def exact(self, text, user=None):
        self.request('en', user=user or self.admin)
        return [item['label'] for item in search_data(user or self.admin, text)]

    def assertFound(self, text, notes, user=None):
        """In the list and at the top, in both kinds of search."""
        self.assertCountEqual([note for note, near in self.listed(text, user).items() if not near], notes, f'{text}, list')
        self.assertCountEqual(self.listed(text, user, dlux_match='exact'), notes, f'{text}, list, exact')
        self.assertCountEqual(self.top(text, user)[0], notes, f'{text}, top')
        self.assertCountEqual(self.exact(text, user), notes, f'{text}, top, exact')


class WhatIsFoundTests(LinkedTextsTestCase):
    def setUp(self):
        super().setUp()
        self.north, self.south = self.reader('North Harbour', 'ميناء الشمال'), self.reader('South Quay', 'رصيف الجنوب')
        maps = Volume.objects.create(title='Maps')
        write(maps, 'title', 'ar', 'خرائط')
        for note, reader, volume in (('spring', self.north, maps), ('summer', self.south, maps), ('autumn', self.north, None), ('winter', None, None)):
            Loan.objects.create(note=note, reader=reader, volume=volume)
        write(Loan.objects.get(note='spring'), 'note', 'ar', 'ربيع')

    def test_as_by_the_original(self):
        for english, arabic, notes in (('harbour', 'مينآء', ['spring', 'autumn']), ('maps', 'خرايط', ['spring', 'summer']),
                                       ('North Harbour', 'ميناء الشمال', ['spring', 'autumn'])):
            self.assertFound(english, notes)
            self.assertFound(arabic, notes)

    def test_the_words_each_in_its_own_language(self):
        same = {'harbour': 'ميناء', 'maps': 'خرائط', 'spring': 'ربيع', 'quay': 'رصيف', 'zebra': 'زرافة'}
        for size in (2, 3):
            for words in combinations(same, size):
                wanted = self.listed(' '.join(words))
                for at in range(size):
                    text = ' '.join([same[words[0]], *words[1:at + 1], *(same[word] for word in words[at + 1:])])
                    with self.subTest(text):
                        self.assertEqual(self.listed(text), wanted)
                        full, near = self.top(text)
                        self.assertCountEqual(full, [note for note, missing in wanted.items() if not missing])
                        self.assertCountEqual(near, [note for note, missing in wanted.items() if missing])
        self.assertEqual(self.top('ميناء خرائط زرافة'), ([], {'spring': 'زرافة'}))
        self.assertEqual(self.listed('ميناء خرائط quay'), {'spring': 1, 'summer': 1})

    def test_more_than_a_query_names(self):
        def answers():
            # The hits have no order of their own.
            def seen(text, user):
                full, near = self.top(text, user)
                return [(sorted(full), near), sorted(self.exact(text, user))]

            return [seen(text, user) for user in (self.admin, self.person_who_reads, self.clerk)
                    for text in ('ميناء', 'ميناء خرائط', 'ميناء خرائط ربيع', 'ميناء maps زرافة', 'أحمر')]

        self.person_who_reads = self.person('viewer', 'view_loan', 'view_reader', 'view_volume')
        red = ShelfLabel.objects.create(name='Red')
        write(red, 'name', 'ar', 'أحمر')
        Loan.objects.get(note='winter').labels.add(red)
        before = answers()
        self.assertEqual(before[4], [(['winter'], {}), ['winter']])
        with mock.patch('dlux.search.LINKED_LIMIT', 0):
            self.assertEqual(answers(), before)

    def test_several_links_and_links_of_links(self):
        red, dark = ShelfLabel.objects.create(name='Red'), ShelfLabel.objects.create(name='Dark')
        write(red, 'name', 'ar', 'أحمر')
        write(dark, 'name', 'ar', 'غامق أحمر')
        Loan.objects.get(note='winter').labels.set([red, dark])
        self.assertFound('احمر', ['winter'])
        volume = Volume.objects.get(title='Maps')
        volume.press = self.press
        volume.save()
        search = asking(Loan, 'volume__press__name')
        self.assertEqual(self.listed('north press', search=search), {'spring': 0, 'summer': 0})
        self.assertEqual(self.listed('الشمال مطبعه', search=search), {'spring': 0, 'summer': 0})
        # From the other end of a link.
        ware = Ware.objects.create(name='Lamp')
        write(ware, 'name', 'ar', 'مصباح')
        WareLine.objects.create(label='line', ware=ware)
        self.assertEqual(self.listed('مصباح', search=asking(WareLine, 'ware__name')), {'line': 0})
        self.assertEqual(self.listed('خرائط', search=asking(Press, 'volumes__title')), {'North Press': 0})

    def test_only_what_the_projects_filter_looks_into(self):
        self.assertEqual(self.listed('ميناء', search=asking(Loan, 'note', 'volume__title')), {})
        self.assertEqual(self.listed('ميناء', search=asking(Loan, 'reader__name', note='autumn')), {'autumn': 0}, 'its other conditions hold')
        self.assertEqual(self.listed('ربيع', search=asking(Loan, 'reader__name')), {'spring': 0}, 'its own texts whatever it names')

        def find(ask, text='ميناء'):
            self.request()
            return {loan.note for loan in search_by_words(Loan.objects.exclude(note='autumn'), text, ask)}

        self.assertEqual(find(lambda rows, text: rows.filter(arabic_search_q(text, ['note', 'reader__name'], model=Loan))), {'spring'})
        self.assertEqual(find(lambda rows, text: rows.exclude(reader__name__icontains=text)), {'spring', 'summer', 'winter'})
        self.assertEqual(find(lambda rows, text: rows.filter(reader__name='North Harbour', note__icontains=text)), set())
        self.assertEqual(find(lambda rows, text: rows.filter(note__icontains='') if text else rows), {'spring', 'summer', 'winter'})
        both = Concat('reader__name', Value(' '), 'reader__phone')
        self.assertEqual(find(lambda rows, text: rows.filter(Q(note=text) | Q(reader__name__istartswith=text))), {'spring'})
        self.assertEqual(find(lambda rows, text: rows.annotate(who=both).filter(who__icontains=text)), set(), 'more than conditions')

    def test_a_restriction_of_the_projects_filter_holds(self):
        """Also one on a field whose text in another language holds what somebody typed."""
        write(self.south, 'name', 'ar', 'رصيف maps الجنوب')

        def find(text, ask, **address):
            search = type('Search', (django_filters.FilterSet,), {
                'keyword': django_filters.CharFilter(method='ask'), 'ask': lambda self, rows, name, value: ask(rows, value),
                'Meta': type('Meta', (), {'model': Loan, 'fields': []})})
            return set(self.listed(text, search=search, **address))

        def north(rows, value):
            return rows.filter(reader__name__startswith='North').filter(volume__title__icontains=value)

        for address in ({}, {'dlux_match': 'exact'}):
            for text in ('maps', 'خرائط'):
                self.assertEqual(find(text, north, **address), {'spring'}, (text, address))
            self.assertEqual(find('ميناء', lambda rows, value: rows.filter(reader__name__iregex=f' {value.upper()} '.strip()), **address),
                             {'spring', 'autumn'}, 'in the spelling of the filter')
            self.assertEqual(find('ميناء الشمال', lambda rows, value: rows.filter(
                *(Q(reader__name__icontains=word) for word in value.split())), **address), {'spring', 'autumn'}, 'one that divides the text itself')

    def test_rows_that_were_put_together(self):
        rows = Loan.objects.filter(note='spring') | Loan.objects.filter(note='autumn')
        for address in ({}, {'dlux_match': 'exact'}):
            for text, notes in (('harbour', {'spring', 'autumn'}), ('ميناء', {'spring', 'autumn'}), ('خرائط', {'spring'}), ('ربيع', {'spring'}), ('رصيف', set())):
                found = asking(Loan, *self.paths)({'keyword': text, **address}, queryset=rows, request=self.request()).qs
                self.assertEqual({loan.note for loan in found}, notes, (text, address))
        # What put the rows together asks for the same word.
        rows = Loan.objects.filter(reader__name__icontains='ميناء') | Loan.objects.filter(note='autumn')
        self.assertEqual({loan.note for loan in asking(Loan, 'reader__name')({'keyword': 'ميناء'}, queryset=rows, request=self.request()).qs}, {'autumn'})

    def test_a_text_whose_original_has_changed(self):
        self.north.name = 'West Harbour'
        self.north.save()
        self.assertFound('الشمال', [])
        self.assertFound('harbour', ['spring', 'autumn'])

    def test_a_field_of_the_table_that_a_linked_record_extends(self):
        self.turn_on({**ON, 'document_files_app.imprint': {'motto': 'hand'}})
        imprint = Imprint.objects.create(name='South Press', motto='Go')
        write(imprint, 'name', 'ar', 'مطبعة الجنوب')
        write(imprint, 'motto', 'ar', 'انطلق')
        volume = Volume.objects.create(title='Atlas', press=Press.objects.get(pk=imprint.pk))
        self.assertEqual(self.listed('الجنوب', search=asking(Volume, 'press__name')), {str(volume): 0})
        self.assertEqual(self.listed('الجنوب انطلق', search=asking(Imprint, 'name')), {str(imprint): 0})
        self.assertEqual(self.listed('انطلق', search=asking(Volume, 'press__imprint__motto')), {}, 'what extends a record is no link of it')

    @isolate_apps('dlux.tests.document_files_app')
    def test_the_way_to_a_linked_record(self):
        class Order(models.Model):
            imprint = models.ForeignKey(Imprint, models.CASCADE, related_name='orders')

            class Meta:
                app_label = 'document_files_app'

        def way(model, path):
            query = model._base_manager.filter(**{f'{path}__icontains': 'x'}).query
            column = query.where.children[0].lhs
            return [(start, link.name, forwards, end, alias == column.alias) for start, link, forwards, end, alias in _way_to(query, column.alias)]

        self.assertEqual(way(Order, 'imprint__name'), [(Order, 'imprint', True, Imprint, False)], 'its name is in the table of the press')
        self.assertEqual(way(Order, 'imprint__motto'), [(Order, 'imprint', True, Imprint, True)])
        self.assertEqual(way(Loan, 'volume__press__name'), [(Loan, 'volume', True, Volume, False), (Volume, 'press', True, Press, True)])
        self.assertEqual(way(Loan, 'labels__name'), [(Loan, 'labels', True, ShelfLabel, True)])
        self.assertEqual(way(Press, 'volumes__title'), [(Volume, 'press', False, Volume, True)])
        self.assertEqual(way(Imprint, 'name'), [])
        self.assertEqual(way(Shelf, 'labels__name'), [(Shelf, 'labels', True, ShelfLabel, True)])
        self.assertEqual(way(ShelfLabel, 'shelf__name'), [(Shelf, 'labels', False, Shelf, True)])

    def test_the_texts_of_a_table_are_read_once_for_a_search(self):
        for search, tables in ((self.listed, 4), (self.top, 5)):
            with CaptureQueriesContext(connection) as queries:
                search('ميناء خرائط ربيع زرافة')
            read = [one['sql'] for one in queries if 'dlux_secondlabel' in one['sql'] and ('REGEXP' in one['sql'] or '~*' in one['sql'])]
            self.assertEqual(len(read), tables, 'loans, readers, volumes and labels, at the top people too')

    def test_a_site_without_them_asks_nothing_more(self):
        self.turn_on({})
        for search in (self.listed, self.top, self.exact):
            search('harbour maps')
            with CaptureQueriesContext(connection) as queries:
                search('harbour maps')
            self.assertFalse([one for one in queries if 'secondlabel' in one['sql']])


class WhoFindsTests(LinkedTextsTestCase):
    """Nobody learns through a text in another language what the pages do not show."""

    def loan(self, note='the loan', **links):
        return Loan.objects.create(note=note, **links)

    def test_whoever_may_not_view_the_reader_finds_by_the_shown_name_alone(self):
        """In every language that the page can show the name in."""
        self.loan(reader=self.reader('Sam Hill', 'سام هيل', 'Ground floor', 'الطابق الأرضي'))
        viewer = self.person('viewer', 'view_loan', 'view_reader')
        for text, clerk, may_view, boss in (('هيل', 1, 1, 1), ('سام هيل', 1, 1, 1), ('الطابق', 0, 1, 1), ('سام الطابق', 0, None, None)):
            for user, seen in ((self.clerk, clerk), (viewer, may_view), (self.admin, boss)):
                if seen is not None:
                    self.assertFound(text, ['the loan'] * seen, user)
        self.assertEqual(self.top('سام loan الطابق', self.clerk), ([], {'the loan': 'الطابق'}))
        self.assertEqual(self.listed('سام loan الطابق', self.clerk), {'the loan': 1})
        self.assertEqual(self.listed('سام loan الطابق', viewer), {'the loan': 0})

    def test_a_name_that_the_record_does_not_show(self):
        self.loan(reader=self.reader('Sam Hill', 'سام هيل', anonymous=True))
        self.assertFound('هيل', [], self.clerk)
        self.assertFound('هيل', ['the loan'], self.person('viewer', 'view_loan', 'view_reader'))

    def test_the_text_of_the_first_field_that_is_the_name(self):
        reader = self.reader('Sam', 'سام', 'Sam', 'سامي')
        self.assertEqual(other_names(self.admin, [reader], ['Sam']), [{('name', 'سام')}])
        self.assertEqual(other_names(self.admin, [reader], ['Somebody']), [set()])

    def test_a_name_in_a_field_that_the_project_leaves_out(self):
        self.loan('one two', reader=self.reader('Sam Hill', 'سام هيل', phone='one'))
        with override_settings(DLUX_SEARCH_DATA_LINKS={LOAN: ['reader__phone']}):
            self.assertEqual(self.top('one two هيل', self.clerk), ([], {'one two': 'هيل'}))
        self.assertEqual(self.top('one two هيل', self.clerk), (['one two'], {}))

    def test_a_hidden_field_and_a_hidden_link(self):
        reader = self.reader('Sam Hill', 'سام هيل', remark='late')
        write(reader, 'remark', 'ar', 'متأخر')
        search = asking(Loan, 'note', 'reader__remark', 'guarantor__name')
        self.loan('remark', reader=reader)
        viewer = self.person('viewer', 'view_loan', 'view_reader', 'change_reader', 'change_loan')
        self.assertEqual((self.listed('متاخر', search=search), self.top('متاخر')[0]), ({'remark': 0}, ['remark']))
        self.assertEqual((self.listed('متاخر', viewer, search), self.top('متاخر', viewer)[0]), ({}, []))
        Loan.objects.all().delete()
        self.loan('link', guarantor=reader)
        self.assertEqual((self.listed('هيل', search=search), self.top('هيل')[0]), ({'link': 0}, ['link']))
        self.assertEqual((self.listed('هيل', viewer, search), self.top('هيل', viewer)[0]), ({}, []))

    def test_a_field_whose_name_speaks_of_a_secret(self):
        volume = Volume.objects.create(title='Maps', lending_token='key')
        write(volume, 'lending_token', 'ar', 'مفتاح')
        self.loan(volume=volume)
        self.assertEqual(self.listed('مفتاح', search=asking(Loan, 'volume__lending_token')), {})
        self.assertEqual(self.top('مفتاح')[0], [])

    def test_rows_that_the_person_may_not_read(self):
        viewer = self.person('viewer', 'view_loan', 'view_reader', 'view_volume', 'view_press')
        volume = Volume.objects.create(title='Maps', press=self.press)
        self.loan(reader=self.reader('Sam Hill', 'سام هيل'), volume=volume)
        by_press = asking(Loan, 'volume__press__name')
        self.assertFound('هيل', ['the loan'], viewer)
        self.assertEqual(self.listed('الشمال', viewer, by_press), {'the loan': 0})
        hidden = Reader

        def nobody(rows, user):
            return rows.filter(pk=0) if rows.model is hidden else rows

        register_modal_queryset_filter(nobody)
        self.addCleanup(unregister_modal_queryset_filter, nobody)
        for user in (self.clerk, viewer, self.admin):
            self.assertFound('هيل', [], user)
        hidden = Volume
        self.assertEqual(self.listed('الشمال', viewer, by_press), {}, 'the record between the two')

    def test_the_way_leads_only_through_records_that_the_person_may_view(self):
        self.loan(volume=Volume.objects.create(title='Maps', press=self.press))
        search = asking(Loan, 'volume__press__name')
        self.assertEqual(self.listed('الشمال', self.person('a', 'view_loan', 'view_press'), search), {})
        self.assertEqual(self.listed('الشمال', self.person('b', 'view_loan', 'view_volume'), search), {'the loan': 0}, 'by the shown name')
        back = asking(Press, 'volumes__title')
        write(Volume.objects.get(), 'title', 'ar', 'خرائط')
        self.assertEqual(self.listed('خرائط', self.person('c', 'view_press'), back), {}, 'no page of a press names its volumes')
        self.assertEqual(self.listed('خرائط', self.person('d', 'view_press', 'view_volume'), back), {'North Press': 0})

    def test_people(self):
        sara = User.objects.create_user('sara77', first_name='Sara', last_name='Quill')
        write(sara, 'first_name', 'ar', 'سارة')
        self.loan('of a clerk', clerk=sara)
        self.loan('written', created_by=sara)
        search = asking(Loan, 'clerk__first_name', 'created_by__first_name')
        self.assertEqual((self.listed('ساره', search=search), self.top('ساره')[0]), ({'of a clerk': 0}, ['of a clerk']))
        for user in (self.clerk, self.person('viewer', 'view_loan', 'view_user')):
            self.assertEqual((self.listed('ساره', user, search), self.top('ساره', user)[0]), ({}, []))
        names = ('user__username', 'user__first_name', 'user__last_name')
        for text, keys in (('ساره', [sara.profile.pk]), ('سام', [])):
            linked = _Linked(self.admin, [text])
            self.assertEqual(linked._holding(_readable(self.admin, Profile), names, others=linked._in_other_languages(Profile, names)), [keys])

    def test_a_way_that_cannot_be_followed(self):
        self.loan(reader=self.reader('Sam Hill', 'سام هيل'))
        with mock.patch('dlux.linked_texts._way_to', side_effect=AttributeError), self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.listed('hill', dlux_match='exact'), {'the loan': 0})
            self.assertEqual(self.listed('هيل', dlux_match='exact'), {})

    def test_nobody_signed_in(self):
        self._sign_out()
        self.loan(reader=self.reader('Sam Hill', 'سام هيل'))
        self.assertEqual(list(search_by_words(Loan.objects.all(), 'هيل', lambda rows, text: rows.filter(reader__name__icontains=text))), [])
