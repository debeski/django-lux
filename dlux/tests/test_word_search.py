"""A search with several words: how a text is split, what a FilterSet finds, and what stays as it is."""
import json
import pickle
import re
import uuid
from datetime import date
from html import unescape
from itertools import count
from threading import Barrier, Thread
from types import SimpleNamespace
from unittest import mock, skipUnless

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import connection
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.db.models.functions import Length
from django.http import HttpResponse
from django.template import Context, RequestContext, Template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from django_filters.views import FilterView
from django_tables2 import RequestConfig, SingleTableMixin

from dlux import ocr
from dlux.files.registry import register_document_file, unregister_document_file
from dlux.middleware import _thread_locals
from dlux.models import FileText, SystemSettings
from dlux.ribbon import RibbonMixin, build_ribbon
from dlux.ribbon.build import with_search_line
from dlux.search import run_search
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import LentVolume, Paper, Press, ShelfLabel, Volume
from dlux.urls import urlpatterns as dlux_urls
from dlux.utils import arabic_search_q, search_by_words
from dlux.utils.config import clear_system_config_cache
from dlux.utils.crud import _build_generic_filter_class
from dlux.utils.pk_in import PkIn
from dlux.utils.table_downloads import is_narrowed
from dlux.utils.word_search import MAX_TEXT, MAX_WORD, WordsFound, near_row, split_words, with_near

User = get_user_model()
urlpatterns = [path('volumes/', lambda request: HttpResponse()), *dlux_urls]


class VolumeFilter(django_filters.FilterSet):
    """Written as projects write theirs: texts of the record and of a link, and a number by hand."""
    keyword = django_filters.CharFilter(method='filter_keyword')
    number__gte = django_filters.NumberFilter(field_name='number', lookup_expr='gte')

    class Meta:
        model = Volume
        fields = []

    def filter_keyword(self, rows, name, value):
        found = arabic_search_q(value, ['title', 'press__name', 'lending_token'], model=rows.model)
        if value.isdigit():
            found |= Q(number=int(value)) | Q(published__year=int(value))
        return rows.filter(found)


def filter_with(answer):
    """A FilterSet of volumes whose search field answers with ``answer(rows, value)``."""
    return type('MadeFilter', (VolumeFilter,), {'filter_keyword': lambda self, rows, name, value: answer(rows, value)})


class SplittingTests(SimpleTestCase):
    def words(self, text):
        return [word.text for word in split_words(text)]

    def test_words_and_their_edges(self):
        for text, words in {
            'lease  north\tharbour\n': ['lease', 'north', 'harbour'],
            '(north), harbour; - 12/2025. 77-A': ['north', 'harbour', '12/2025', '77-A'],
            '"blue horizon" lease': ['blue horizon', 'lease'],
            '«الأفق الأزرق» رسالة': ['الأفق الأزرق', 'رسالة'],
            '“a b” „c d“ 5" pipe': ['a b', 'c d', '5', 'pipe'],
            '"open end': ['open', 'end'],
            'North north NORTH': ['North'],
            'إجازة اجازه أجازة': ['إجازة'],
            '١١٢ 112': ['١١٢'],
            'ء ميناء ـــ ً': ['ميناء'],
            '\u200fميناء\u200f': ['ميناء'],
            '... - "': [],
            '': [],
        }.items():
            self.assertEqual(self.words(text), words, text)

    def test_little_words_do_not_count(self):
        self.assertEqual([(word.text, word.counts) for word in split_words('b ال و 7 ٧٧ لا go')],
                         [('b', False), ('ال', False), ('و', False), ('7', True), ('٧٧', True), ('لا', True), ('go', True)])

    def test_the_article(self):
        for word, short in {
            'المباني': 'مباني', 'والمباني': 'مباني', 'بالميناء': 'ميناء', 'للنقل': 'نقل', 'ٱلميناء': 'ميناء',
            'الـميناء': 'ميناء', 'وَالمِيناء': 'مِيناء', 'النّقل': 'نّقل',
            'الله': '', 'والد': '', 'بالغ': '', 'ال112': '', 'ألمانيا': '', 'إلزام': '', 'مباني': '', 'alibi': '', '«المباني»': '',
        }.items():
            self.assertEqual(split_words(word)[0].short, short, word)


class WordSearchTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.harbour, cls.office = Press.objects.create(name='Harbour press'), Press.objects.create(name='مطبعة الميناء')
        place = count()

        def volume(title, number=None, year=2020, press=None, **values):
            return Volume.objects.create(title=title, number=number, published=date(year, 1, 1 + next(place)), press=press, **values)

        cls.all_three = volume('Lease of the north wing', 5, press=cls.harbour)
        cls.no_lease = volume('The north quay', 112, press=cls.harbour)
        cls.no_north = volume('Harbour lease', 9, 2025)
        cls.no_harbour = volume('Lease, north side', 12)
        cls.only_one = volume('North', 3)
        cls.arabic = volume('قرار تنظيم مباني قديمة', 112, 2024, cls.office)
        cls.other = volume('Bridge')

    def find(self, text, cls=VolumeFilter, rows=None, **data):
        return cls({'keyword': text, **data}, queryset=Volume.objects.all() if rows is None else rows)

    def found(self, *args, **data):
        return set(self.find(*args, **data).qs)

    def condition(self, filterset):
        return next((one.lhs for one in filterset.qs.query.where.children if isinstance(getattr(one, 'lhs', None), WordsFound)), None)

    def near(self, *args, **data):
        condition = self.condition(self.find(*args, **data))
        return {Volume.objects.get(pk=key): condition.words[at] for key, at in condition.near.items()} if condition else None


class WordSearchTests(WordSearchTestCase):
    def test_each_word_may_stand_in_another_field(self):
        self.assertEqual(self.found('lease press'), {self.all_three})
        self.assertEqual(self.found('112 north'), {self.no_lease})
        self.assertEqual(self.found('north ١١٢'), {self.no_lease})
        self.assertEqual(self.found('harbour 2025'), {self.no_north})
        self.assertEqual(self.found('قرار ميناء ١١٢'), {self.arabic})
        self.assertEqual(self.found('wing lease'), self.found('lease wing'))
        self.assertEqual(self.found('lease "north side"'), {self.no_harbour})
        self.assertEqual(self.found('"north lease"'), set())

    def test_the_article_is_not_needed(self):
        self.assertEqual(self.found('القرار المباني'), {self.arabic})
        self.assertEqual(self.found('والمباني للتنظيم'), {self.arabic})
        self.assertEqual(self.found('المباني'), set())
        self.assertEqual(self.found('المباني القرار', dlux_match='exact'), set())

    def test_what_the_whole_text_finds_is_kept(self):
        odd = filter_with(lambda rows, value: rows.filter(title='Bridge') if ' ' in value else rows.filter(title__icontains=value))
        self.assertEqual(self.found('north lease', odd), {self.all_three, self.no_harbour, self.other})

    def test_the_missing_word(self):
        self.assertEqual(self.found('lease north harbour'), {self.all_three})
        self.assertEqual(self.near('lease north harbour'), {
            self.no_lease: 'lease', self.no_north: 'north', self.no_harbour: 'harbour'})
        self.assertEqual(self.near('lease north'), {})
        self.assertEqual(self.near('lease north b'), {})
        self.assertEqual(self.near('lease north harbour w'), {})
        self.assertEqual(self.near('112 north harbour')[self.all_three], '112')
        self.assertEqual(self.near('قرار المباني bridge'), {self.arabic: 'bridge'})

    def test_a_word_against_a_slow_count_by_hand(self):
        words = ['lease', 'north', 'harbour', 'press', '112', 'المباني']
        for size in (2, 3, 4, 6):
            asked = words[:size]
            holds = {one: [bool(self.found(word, dlux_match='exact') & {one}) for word in asked] for one in Volume.objects.all()}
            self.assertEqual(self.found(' '.join(asked)), {one for one, held in holds.items() if all(held)})
            if size > 2 and 'المباني' not in asked:
                self.assertEqual(self.near(' '.join(asked)), {
                    one: asked[held.index(False)] for one, held in holds.items() if held.count(False) == 1})

    def test_exact_and_a_single_word_are_the_query_of_the_project(self):
        def sql(rows):
            return str(rows.query)

        def plain(value):
            return sql(VolumeFilter.filter_keyword(None, Volume.objects.all(), 'keyword', value))

        self.assertEqual(sql(self.find('lease north harbour', dlux_match='exact').qs), plain('lease north harbour'))
        self.assertEqual(sql(self.find('harbour').qs), plain('harbour'))
        self.assertEqual(sql(self.find('...').qs), plain('...'))
        with CaptureQueriesContext(connection) as asked:
            self.find('harbour').qs
        self.assertFalse(asked.captured_queries)
        self.assertEqual(self.found('harbour, harbour'), self.found('harbour'))
        self.assertEqual(self.found('(harbour)'), self.found('harbour'))

    def test_other_filters_and_later_changes_hold(self):
        self.assertEqual(self.found('lease north', number__gte='6'), {self.no_harbour})
        rows = self.find('lease north').qs
        self.assertEqual(set(rows.exclude(number=12)), {self.all_three})
        self.assertEqual(rows.annotate(many=Count('labels')).get(number=12).many, 0)
        self.assertEqual(rows.filter(number__gte=6).distinct().select_related('press').count(), 1)
        self.assertEqual(Volume.objects.filter(pk__in=rows).count(), 2)
        self.assertEqual(rows.aggregate(most=Count('pk'))['most'], 2)
        self.assertEqual(set(pickle.loads(pickle.dumps(rows))), set(rows))
        copy = rows.all()
        copy.query = pickle.loads(pickle.dumps(rows.query))
        self.assertEqual((set(copy), copy.query.where), (set(rows), rows.query.where))
        self.assertFalse(self.find('lease nowhere').qs.exists())
        self.assertEqual(self.find('lease nowhere').qs.count(), 0)

    def test_a_filter_that_gives_records_twice_and_asks_for_each_once(self):
        labels = [ShelfLabel.objects.create(name=name) for name in ('quay one', 'quay two')]
        self.no_harbour.labels.set(labels)
        many = filter_with(lambda rows, value: rows.filter(
            Q(title__icontains=value) | Q(labels__name__icontains=value)).distinct().select_related('press').prefetch_related('labels'))
        rows = self.find('quay lease', many, Volume.objects.filter(labels__in=labels)).qs
        self.assertEqual(list(rows), [self.no_harbour])
        with self.assertNumQueries(2):
            for one in rows.all():
                self.assertEqual((one.press, len(one.labels.all())), (None, 2))

    def test_filters_that_do_more_stay_as_they_are(self):
        title = Q(title__icontains='north')
        for answer in (
            lambda rows, value: rows.filter(title).order_by('-number'),
            lambda rows, value: rows.filter(title)[:2],
            lambda rows, value: rows.filter(title).union(rows.filter(number=9)),
            lambda rows, value: rows.annotate(size=Length('title')).filter(title),
            lambda rows, value: rows.alias(size=Length('title')).filter(title),
            lambda rows, value: rows.filter(title).reverse(),
            lambda rows, value: rows.filter(title).values('title'),
            lambda rows, value: rows.filter(title).extra(select={'one': '1'}),
        ):
            filterset = self.find('lease north harbour', filter_with(answer))
            rows, plain = filterset.qs, answer(Volume.objects.all(), 'lease north harbour')
            self.assertEqual(list(rows), list(plain))
            self.assertEqual(filterset.dlux_search.words, ())

        class NotThese(VolumeFilter):
            keyword = django_filters.CharFilter(field_name='title', lookup_expr='icontains', exclude=True)

        class OwnWay(VolumeFilter):
            def filter_queryset(self, queryset):
                return queryset.filter(number=3)

        self.assertEqual(self.found('lease north', NotThese), set(Volume.objects.all()))
        self.assertEqual(self.found('lease north', OwnWay), {self.only_one})

    def test_a_filter_that_changes_a_value_of_the_view(self):
        begins = Case(When(title__istartswith='the north', then=Value(1)), default=Value(0), output_field=IntegerField())
        rows = Volume.objects.annotate(rank=Value(0, output_field=IntegerField()))
        filterset = self.find('the north', filter_with(lambda rows, value: rows.annotate(rank=begins).filter(title__icontains=value)), rows)
        self.assertEqual(dict(filterset.qs.values_list('title', 'rank')), {'Lease of the north wing': 0, 'The north quay': 1})
        filterset = self.find('north the', filter_with(lambda rows, value: rows.filter(title__icontains=value)), rows)
        self.assertEqual((filterset.qs.count(), filterset.dlux_search.words), (2, ('north', 'the')))

    def test_rows_that_cannot_be_asked_word_by_word(self):
        rows = Volume.objects.values('title')
        self.assertFalse(self.find('lease north', rows=rows).qs)
        self.assertIsNone(self.condition(self.find('lease north', rows=rows)))

    def test_records_from_outside_the_given_rows_are_not_lost(self):
        few = Volume.objects.filter(number__lt=6)
        wide = filter_with(lambda rows, value: Volume.objects.filter(title__icontains=value))
        self.assertEqual(self.found('lease, north', wide, few), {self.no_harbour})
        either = filter_with(lambda rows, value: rows.filter(title__icontains=value) | rows.filter(press__name__icontains=value))
        self.assertEqual(self.found('lease harbour', either, few), {self.all_three})

    def test_an_error_over_a_single_word_leaves_the_exact_text(self):
        def answer(rows, value):
            if value == 'north':
                raise ValueError(value)
            return rows.filter(title__icontains=value)

        with self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.found('lease, north', filter_with(answer)), {self.no_harbour})
        with self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.found(f'{"9" * 30} north'), set())

    def test_the_filter_remembers_the_text_that_was_typed(self):
        asked = []
        self.found('lease north', filter_with(lambda rows, value: asked.append(value) or rows.filter(title__icontains=value)))
        self.assertEqual(asked[-1], 'lease north')

    def test_keys_that_are_no_numbers(self):
        lent = [LentVolume.objects.create(name=name) for name in ('lease of north harbour', 'north harbour', 'lease')]
        generic = _build_generic_filter_class(LentVolume)
        filterset = generic({'keyword': 'harbour lease north'}, queryset=LentVolume.objects.all())
        self.assertEqual(set(filterset.qs), {lent[0]})
        self.assertEqual({key: at for key, at in self.condition(filterset).near.items()}, {lent[1].pk: 1})

    def test_a_field_that_the_reader_may_not_see(self):
        Volume.objects.filter(pk=self.other.pk).update(worth=777, title='Bridge over water')
        generic = _build_generic_filter_class(Volume)
        self.addCleanup(lambda: [delattr(_thread_locals, name) for name in ('user', 'request') if hasattr(_thread_locals, name)])
        for reader, full, near in ((User.objects.create_superuser('chief'), {self.other}, {}),
                                   (User.objects.create_user('reader'), set(), {self.other: '777'})):
            request = RequestFactory().get('/')
            request.user = _thread_locals.user = reader
            filterset = generic({'keyword': 'bridge 777 water'}, queryset=Volume.objects.all(), request=request)
            self.assertEqual(set(filterset.qs), full)
            self.assertEqual({Volume.objects.get(pk=key): self.condition(filterset).words[at]
                              for key, at in self.condition(filterset).near.items()}, near)

    def test_two_tables_of_one_model(self):
        for text in ('lease north harbour', 'lease north', 'lease north nowhere'):
            filterset = self.find(text)
            meta = SimpleNamespace(model=Volume)
            searched, other = (SimpleNamespace(_meta=meta, data=SimpleNamespace(data=rows))
                               for rows in (filterset.qs.order_by('title'), Volume.objects.all()))
            request = SimpleNamespace(dlux_tables=[searched, other], dlux_filtersets=[filterset])
            self.assertTrue(is_narrowed(request, searched), text)
            self.assertFalse(is_narrowed(request, other), text)

    def test_two_threads_with_different_words(self):
        met, answers = Barrier(2, timeout=10), {}

        class Slow(VolumeFilter):
            def filter_keyword(self, rows, name, value):
                met.wait()
                self.__dict__.setdefault('asked', []).append(value)
                return rows.none()

        def ask(text):
            filterset = Slow({'keyword': text}, queryset=Volume.objects.all())
            filterset.qs
            answers[text] = filterset.asked, filterset.dlux_search.words

        threads = [Thread(target=ask, args=(text,)) for text in ('lease north', 'harbour press')]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(answers, {text: ([*text.split(), text], tuple(text.split())) for text in ('lease north', 'harbour press')})


class LimitTests(WordSearchTestCase):
    def test_ten_words_count(self):
        ten = 'lease north harbour press of the wing o h l'
        for text, limit in ((ten, ''), (f'{ten} nowhere', 'words')):
            filterset = self.find(text)
            self.assertEqual(set(filterset.qs), {self.all_three})
            self.assertEqual((filterset.dlux_search.limit, len(filterset.dlux_search.words)), (limit, 10))
        Volume.objects.filter(pk=self.other.pk).update(title='one two three four five six 7 8 9 10 11')
        self.assertIn(self.other, self.found('one two three four five six 7 8 9 10 11'))

    def test_a_long_word_and_a_long_text(self):
        long = 'x' * (MAX_WORD + 1)
        Volume.objects.filter(pk=self.other.pk).update(lending_token='')
        filterset = self.find(f'lease {long}')
        self.assertFalse(filterset.qs.exists())
        self.assertEqual(filterset.dlux_search, ('words', (), 'word', f'lease {long}'))
        self.assertEqual(self.find(long).qs.count(), 0)

        asked = []
        plain = filter_with(lambda rows, value: asked.append(value) or rows.filter(title__icontains=value))
        for match, text in (('exact', 'north ' * 100), ('words', 'n' * 5000), ('words', 'north ' * 100)):
            asked.clear()
            filterset = self.find(text, plain, dlux_match=match)
            filterset.qs
            self.assertEqual(max(map(len, asked)), MAX_TEXT)
            self.assertEqual(filterset.dlux_search.limit, 'text')
        self.assertIn(self.only_one, filterset.qs)

    def test_many_keys(self):
        everything = frozenset(range(1, 40_000))
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(Volume.objects.filter(WordsFound(everything, {}, ('a', 'b'))).count(), Volume.objects.count())
        self.assertIn('39999', asked.captured_queries[0]['sql'])

    def test_many_keys_that_are_no_numbers(self):
        LentVolume.objects.bulk_create(LentVolume(name=name) for name in ['lease north harbour'] * 6 + ['lease north'] * 4)

        class LentTable(DluxTable):
            class Meta(DluxTable.Meta):
                model, fields, per_page, dlux_per_page = LentVolume, ('name',), 10, 10

        request = RequestFactory().get('/', {'keyword': 'harbour lease north'})
        request.user, request.session = AnonymousUser(), {}
        for few in (500, 3):
            with mock.patch.object(PkIn, 'FEW', few):
                filterset = _build_generic_filter_class(LentVolume)(request.GET, queryset=LentVolume.objects.all(), request=request)
                self.assertEqual(len(self.condition(filterset).near), 4, few)
                self.assertEqual(len(LentTable(filterset.qs, request=request).page), 10, few)
        everything = [uuid.uuid4() for _ in range(70_000)]
        there = LentVolume.objects.first()
        self.assertEqual(LentVolume.objects.filter(PkIn(everything)).count(), 0)
        self.assertEqual(LentVolume.objects.filter(PkIn([*everything, there.pk])).get(), there, 'more than a database takes as parameters')


class ModeTests(WordSearchTestCase):
    def mode(self, cls=VolumeFilter, request=None, **data):
        filterset = cls({'keyword': 'lease harbour', **data}, queryset=Volume.objects.all(), request=request)
        rows = set(filterset.qs)
        self.assertEqual(rows, {self.no_north} if not hasattr(filterset, 'dlux_search') or filterset.dlux_search.match == 'exact'
                         else {self.all_three, self.no_north})
        return filterset.dlux_search.match if hasattr(filterset, 'dlux_search') else 'off'

    def setUp(self):
        Volume.objects.filter(pk=self.no_north.pk).update(lending_token='lease harbour')

    def test_the_address_then_the_project(self):
        exact, off, words = (type('Chosen', (VolumeFilter,), {'dlux_search_words': option}) for option in ('exact', False, True))
        self.assertEqual(self.mode(), 'words')
        self.assertEqual(self.mode(dlux_match='exact'), 'exact')
        self.assertEqual(self.mode(dlux_match='anything'), 'words')
        self.assertEqual(self.mode(exact), 'exact')
        self.assertEqual(self.mode(exact, dlux_match='words'), 'words')
        self.assertEqual(self.mode(off), 'off')
        self.assertEqual(self.mode(off, dlux_match='words'), 'off')
        with override_settings(DLUX_SEARCH_WORDS='exact'):
            self.assertEqual((self.mode(), self.mode(words), self.mode(dlux_match='words')), ('exact', 'words', 'words'))
        with override_settings(DLUX_SEARCH_WORDS=False):
            self.assertEqual((self.mode(), self.mode(words), self.mode(exact)), ('off', 'words', 'exact'))

    def test_a_filterset_that_was_given_only_its_values(self):
        self.assertEqual(self.mode(request=RequestFactory().get('/', {'dlux_match': 'exact'})), 'exact')
        self.assertEqual(self.mode(request=RequestFactory().get('/', {'dlux_match': 'exact'}), dlux_match='words'), 'words')

    def test_the_mode_is_kept_with_the_presentation(self):
        request = RequestFactory().get('/volumes/', {'keyword': 'lease', 'dlux_match': 'exact'})
        ribbon = build_ribbon(VolumeFilter(request.GET, queryset=Volume.objects.all()), request=request)
        self.assertIn(('dlux_match', 'exact'), ribbon.hidden)
        self.assertEqual(ribbon.clear_url, '/volumes/?dlux_match=exact')
        empty = RequestFactory().get('/volumes/', {'dlux_match': 'exact'})
        self.assertFalse(build_ribbon(VolumeFilter(empty.GET, queryset=Volume.objects.all()), request=empty).has_active_filters)

        from dlux.utils import setup_filter_helper

        for keep in (None, ['tab']):
            filterset = VolumeFilter(empty.GET, queryset=Volume.objects.all())
            setup_filter_helper(filterset, empty, preserve_keys=keep)
            drawn = str([getattr(one, 'html', '') or vars(one) for one in filterset.form.helper.layout.fields])
            self.assertIn('dlux_match', drawn)
            self.assertNotIn('dlux-filter-clear', drawn)


    def test_the_choice_of_the_person_between_the_address_and_the_project(self):
        person = User.objects.create_user('reader')

        def asked(chosen, **query):
            person.profile.preferences = chosen
            request = RequestFactory().get('/volumes/', query)
            request.user = person
            return request

        for chosen, mode in (({}, 'words'), ({'search_match': 'exact'}, 'exact'), ({'search_match': 'other'}, 'words'), ('', 'words')):
            self.assertEqual(self.mode(request=asked(chosen)), mode)
        exact = {'search_match': 'exact'}
        self.assertEqual(self.mode(request=asked(exact), dlux_match='words'), 'words')
        self.assertEqual(self.mode(request=asked(exact, dlux_match='words')), 'words')
        off = type('Off', (VolumeFilter,), {'dlux_search_words': False})
        self.assertEqual(self.mode(off, request=asked(exact)), 'off')
        ask = lambda rows, text: rows.filter(title__icontains=text)
        self.assertFalse(search_by_words(Volume.objects.all(), 'lease harbour', ask, asked(exact)).exists())
        self.assertTrue(search_by_words(Volume.objects.all(), 'lease harbour', ask).exists())

    def test_only_a_known_choice_is_stored(self):
        person = User.objects.create_user('reader')
        self.client.force_login(person)

        def store(value):
            self.assertEqual(self.client.post(reverse('update_preferences'), {'search_match': value}).status_code, 200)
            person.profile.refresh_from_db()
            return person.profile.preferences.get('search_match')

        self.assertEqual([store(value) for value in ('exact', 'words', 'exact', 'something')], ['exact', 'words', 'exact', None])


class SwitchTests(WordSearchTestCase):
    """The switch in the ribbon, and the line under the search."""
    def ribbon(self, cls=VolumeFilter, table=True, user=None, build=None, **query):
        request = RequestFactory().get('/volumes/', query)
        request.user, request.session = user or AnonymousUser(), {}
        filterset = cls(request.GET, queryset=Volume.objects.all(), request=request)
        ribbon = build_ribbon(filterset, request=request, **(build or {}))
        if table:
            RequestConfig(request).configure(VolumeTable(filterset.qs, request=request))
        return Template('{% load dlux_tags %}{% dlux_ribbon %}').render(RequestContext(request, {'ribbon': ribbon}))

    def fields(self, html):
        return re.findall(r'<input type="hidden" name="dlux_match" value="(\w*)">', html)

    def test_the_form_says_the_mode_once(self):
        for query, mode in (({}, 'words'), ({'dlux_match': 'exact'}, 'exact'), ({'dlux_match': 'other'}, 'words')):
            html = self.ribbon(**query)
            self.assertEqual(self.fields(html), [mode])
            name = 'Words. Press to search for the exact text.' if mode == 'words' else 'Exact text. Press to search for each word by itself.'
            self.assertIn(f'<button type="button" class="dlux-search-match" id="id_keyword_match" data-dlux-match="{mode}" aria-label="{name}">', html)
            shown, hidden = re.search(r'data-match="words"[^>]*>', html)[0], re.search(r'data-match="exact"[^>]*>', html)[0]
            self.assertEqual((' hidden' in shown, ' hidden' in hidden), (mode == 'exact', mode == 'words'))
        self.assertEqual(self.fields(self.ribbon(build={'hidden': [('dlux_match', 'exact'), ('tab', '1')]})), ['words'])

    def test_the_choice_is_kept_for_somebody_signed_in(self):
        self.assertNotIn('data-dlux-match-keep', self.ribbon())
        person = User.objects.create_user('reader')
        person.profile.preferences = {'search_match': 'exact'}
        html = self.ribbon(user=person)
        self.assertIn('data-dlux-match-keep', html)
        self.assertEqual(self.fields(html), ['exact'])

    def test_it_is_no_filter(self):
        html = self.ribbon(dlux_match='exact')
        self.assertNotIn('dlux-ribbon-filters__count', html)
        self.assertNotIn('dlux-filter-clear', html)
        self.assertIn('dlux-filter-clear', self.ribbon(keyword='lease', dlux_match='exact'))

    def test_no_switch_where_there_is_nothing_to_choose(self):
        off = type('Off', (VolumeFilter,), {'dlux_search_words': False})
        numbers = type('Numbers', (django_filters.FilterSet,), {
            'number': django_filters.NumberFilter(), 'Meta': type('Meta', (), {'model': Volume, 'fields': []})})
        for cls, build in ((off, {}), (numbers, {}), (VolumeFilter, {'primary': ['number__gte'], 'advanced': ['keyword']})):
            html = self.ribbon(cls, build=build)
            self.assertNotIn('dlux-search-match', html)
            self.assertEqual(self.fields(html), [])
        plain = SimpleNamespace(form=VolumeFilter().form)
        self.assertNotIn('dlux-search-match', str(build_ribbon(plain).primary))
        self.assertEqual(build_ribbon(plain).hidden, [])

    def test_a_plain_filter_bar_has_it_too(self):
        from crispy_forms.utils import render_crispy_form

        from dlux.utils import setup_filter_helper

        request = RequestFactory().get('/volumes/', {'dlux_match': 'exact'})
        for cls, fields in ((VolumeFilter, ['exact']), (type('Off', (VolumeFilter,), {'dlux_search_words': False}), ['exact'])):
            filterset = cls(request.GET, queryset=Volume.objects.all())
            setup_filter_helper(filterset, request)
            html = render_crispy_form(filterset.form)
            self.assertEqual(re.findall(r'<input[^>]*name="dlux_match"[^>]*value="(\w*)"', html), fields)
            self.assertEqual('id="id_keyword_match"' in html, cls is VolumeFilter)

    def test_the_switch_brings_no_label_back(self):
        from crispy_forms.utils import render_crispy_form

        from dlux.utils import setup_filter_helper

        request = RequestFactory().get('/volumes/')
        request.user = AnonymousUser()
        for more in ({}, {'label': ''}, {'label': 'Subject'}):
            search = django_filters.CharFilter(method='filter_keyword', **more)
            filterset = type('MadeFilter', (VolumeFilter,), {'keyword': search})(request.GET, queryset=Volume.objects.all())
            setup_filter_helper(filterset, request)
            with self.subTest(more):
                html = render_crispy_form(filterset.form)
                self.assertIn('id="id_keyword_match"', html)
                self.assertEqual(filterset.form['keyword'].label, '')
                self.assertNotIn('for="id_keyword"', html)
                self.assertNotIn('<label', Template('{% load crispy_forms_tags %}{{ form|crispy }}').render(Context({'form': filterset.form})))

    def line(self, *args, **options):
        found = re.search(r'<p class="dlux-search-line" role="status">(.*?)</p>', self.ribbon(*args, **options))
        return found and found[1]

    def test_the_line(self):
        self.assertEqual(self.line(keyword='lease north harbour'), '1 with all the words, 3 missing one word.')
        self.assertEqual(self.line(keyword='lease north'), '2 with all the words.')
        self.assertEqual(self.line(keyword='lease north harbour', number__gte='10'), '0 with all the words, 2 missing one word.')
        self.assertEqual(self.line(keyword=f'lease {"x" * 65}'),
                         'A word is longer than 64 characters, so the exact text was searched.')
        self.assertEqual(self.line(keyword='lease north', dlux_match='exact'), 'Searched for the exact text.')
        self.assertEqual(self.line(keyword='lease north ' * 30, dlux_match='exact'),
                         'Searched for the exact text. Only the first 255 characters count.')
        self.assertEqual(self.line(keyword='lease north harbour press of the wing 1 2 3 4'), 'Only the first 10 words count.')
        for query in ({}, {'keyword': 'lease'}, {'keyword': 'lease', 'dlux_match': 'exact'}, {'keyword': 'no such words'}):
            self.assertIsNone(self.line(**query), query)
        self.assertIsNone(self.line(keyword='lease north harbour', table=False))

    def test_other_tables_of_the_model_say_nothing_of_the_search(self):
        request = RequestFactory().get('/volumes/', {'keyword': 'lease north harbour'})
        request.user, request.session = AnonymousUser(), {}

        def page(*rows):
            request.dlux_tables, request.dlux_filtersets = [], []
            filterset = VolumeFilter(request.GET, queryset=Volume.objects.all(), request=request)
            shown = [VolumeTable(one(filterset.qs), request=request, prefix=f't{at}') for at, one in enumerate(rows)]
            line = with_search_line(build_ribbon(filterset, request=request), request).search_line
            return line, ['data-dlux-search-marks' in self.drawn(request, table) for table in shown]

        everything = lambda _found: Volume.objects.order_by('-pk')
        few, many = lambda found: found.filter(number__lt=10), lambda found: found.filter(number__gte=10)
        self.assertEqual(page(few), ('1 with all the words, 1 missing one word.', [True]))
        self.assertEqual(page(everything), ('', [False]))
        self.assertEqual(page(everything, few), ('1 with all the words, 1 missing one word.', [False, True]))
        # The records of two tables are not to be added up: one may be in both.
        self.assertEqual(page(few, many), ('', [True, True]))
        self.assertEqual(page(lambda found: found.values('title')), ('', [True]))
        self.assertEqual(page(list), ('', [True]))

    def test_the_way_out_of_an_exact_search_that_finds_nothing(self):
        def drawn(**query):
            request = RequestFactory().get('/volumes/', query)
            request.user, request.session = AnonymousUser(), {}
            filterset = VolumeFilter(request.GET, queryset=Volume.objects.all(), request=request)
            return self.drawn(request, VolumeTable(filterset.qs, request=request))

        html = drawn(keyword='harbour north', dlux_match='exact', page='3', number__gte='1')
        self.assertIn('Nothing was found for this exact text.', html)
        self.assertIn('<a href="?keyword=harbour+north&amp;dlux_match=words&amp;number__gte=1" data-dlux-match-link="words">Search for the words</a>', html)
        for query in ({'keyword': 'zebra bridge', 'dlux_match': 'words'}, {'keyword': 'zebra', 'dlux_match': 'exact'},
                      {'keyword': '', 'number__gte': '9999', 'dlux_match': 'exact'}):
            self.assertNotIn('data-dlux-match-link', drawn(**query), query)
            self.assertIn('dlux-table-empty-row', drawn(**query), query)

    def drawn(self, request, table):
        return Template('{% load django_tables2 %}{% render_table table %}').render(RequestContext(request, {'table': table}))

    def marks(self, text, cls=VolumeFilter, **query):
        request = RequestFactory().get('/volumes/', {'keyword': text, **query})
        request.user, request.session = AnonymousUser(), {}
        found = cls(request.GET, queryset=Volume.objects.all(), request=request).qs
        html = self.drawn(request, VolumeTable(found, request=request))
        patterns = re.search(r'data-dlux-search-marks="(.*?)"', html)
        return [re.compile(pattern, re.I) for pattern in json.loads(unescape(patterns[1]))] if patterns else None

    def test_what_is_marked_in_the_rows(self):
        def shown(text, *searches, **query):
            return sorted({match[0] for pattern in self.marks(text, **query) for match in pattern.finditer(' '.join(searches))})

        self.assertEqual(shown('القرار ٱلمبانى', 'قرار بشأن المباني القديمة والقرارات'), ['القرار', 'المباني', 'قرار', 'مباني'])
        self.assertEqual(shown('lease  12/2025', 'Lease (12/2025) 2025'), ['12/2025', 'Lease'])
        self.assertEqual(shown('lease', 'Lease release'), ['Lease', 'lease'])
        self.assertEqual(shown('"north wing" lease', 'north north wing'), ['north wing'])
        self.assertEqual(shown('b ال و bridge', 'b a bridge و'), ['bridge'])
        self.assertEqual(shown('north wing', 'north wing, north', dlux_match='exact'), ['north wing'])
        self.assertEqual(shown('<a> "&', '<a> "&', dlux_match='exact'), ['<a> "&'])
        self.assertEqual(shown('الميناء بنا', 'أرض الميناء وبناءً'), ['الميناء', 'بناءً', 'ميناء'])
        self.assertIsNone(self.marks(''))
        self.assertIsNone(self.marks('lease north', type('Off', (VolumeFilter,), {'dlux_search_words': False})))


class VolumeTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'number', 'press')
        order_by = ('-number',)
        dlux_per_page_options = [10, 25]
        dlux_per_page = 10


class NewestTable(VolumeTable):
    """Ends every order with its own, as a project does that overrides the setter."""
    class Meta(VolumeTable.Meta):
        pass

    @property
    def order_by(self):
        return super().order_by

    @order_by.setter
    def order_by(self, value):
        tables.Table.order_by.fset(self, value)
        if self.order_by:
            self.data.data = self.data.data.order_by(*self.data.data.query.order_by, '-published')


class VolumeList(RibbonMixin, SingleTableMixin, FilterView):
    model, table_class, filterset_class, paginate_by = Volume, VolumeTable, VolumeFilter, 10
    ordering = ['-published']

    def render_to_response(self, context, **kwargs):
        page = Template('{% load django_tables2 %}{% render_table table %}|{{ paginator.count }}')
        return HttpResponse(page.render(RequestContext(self.request, context)))


@override_settings(ROOT_URLCONF='dlux.tests.test_word_search')
class GroupTests(WordSearchTestCase):
    """Behind the records with every word come those that miss one."""
    TEXT = 'lease north harbour'

    def setUp(self):
        for clear in (cache.clear, clear_system_config_cache):
            clear()
            self.addCleanup(clear)
        self.reader = User.objects.create_superuser('chief')
        self.client.force_login(self.reader)

    def table(self, change=lambda rows: rows, cls=VolumeTable, text=TEXT, query=None, **options):
        request = RequestFactory().get('/volumes/', {'keyword': text, **(query or {})})
        request.user, request.session = self.reader, {}
        rows = VolumeFilter(request.GET, queryset=Volume.objects.all()).qs
        return cls(change(rows), request=request, **options)

    def shown(self, *args, **options):
        """``[(number, missing word)]`` in the order on screen."""
        table = self.table(*args, **options)
        return [(row.record.number, near_row(table, row)[1]) for row in table.paginated_rows]

    def opening(self, *args, **options):
        table = self.table(*args, **options)
        return [row.record.number for row in table.paginated_rows if near_row(table, row)[0]]

    def draw(self, table, template='{% load django_tables2 %}{% render_table table %}'):
        return Template(template).render(RequestContext(table.request, {'table': table}))

    GROUPED = [(5, ''), (112, 'lease'), (12, 'harbour'), (9, 'north')]

    def test_each_group_in_the_default_order(self):
        self.assertEqual(self.shown(), self.GROUPED)
        self.assertEqual(self.shown(order_by='number'), [(5, ''), (9, 'north'), (12, 'harbour'), (112, 'lease')])
        self.assertEqual(self.shown(lambda rows: rows.order_by('title').reverse(), order_by=()),
                         [(5, ''), (112, 'lease'), (12, 'harbour'), (9, 'north')])
        self.assertEqual(self.shown(text='lease north'), [(12, ''), (5, '')])
        self.assertEqual(self.shown(text='wing quay north'), [(112, 'wing'), (5, 'quay')])
        self.assertEqual(self.opening(), [112])
        self.assertEqual(self.opening(text='wing quay north'), [112])
        instance = SystemSettings.load()
        instance.tables_config = {**instance.tables_config, 'columns': {Volume._meta.label_lower: {'sorting': ['title']}}}
        instance.save()
        clear_system_config_cache()
        self.assertEqual(self.shown(), [(5, ''), (9, 'north'), (12, 'harbour'), (112, 'lease')])

    def test_a_pressed_header_sorts_them_all(self):
        self.assertEqual(self.shown(query={'sort': 'number'}), [(5, ''), (9, 'north'), (12, 'harbour'), (112, 'lease')])
        self.assertEqual(self.shown(query={'sort': '-number'}), [(112, 'lease'), (12, 'harbour'), (9, 'north'), (5, '')])
        self.assertEqual(self.opening(query={'sort': '-number'}), [])
        self.assertEqual(self.shown(query={'sort': 'nothing'}), self.GROUPED)
        self.assertEqual(self.opening(query={'sort': 'nothing'}), [112])

    def test_an_order_from_code_keeps_the_groups(self):
        table = self.table()
        table.order_by = 'number'
        self.assertEqual([row.record.number for row in table.rows], [5, 9, 12, 112])
        self.assertTrue(any(near_row(table, row)[0] for row in table.rows))
        self.assertEqual(self.shown(cls=NewestTable), self.GROUPED)
        self.assertEqual(self.shown(cls=NewestTable, query={'sort': '-number'})[0], (112, 'lease'))
        table.data.data = Volume.objects.order_by('number')
        self.assertFalse(any(any(near_row(table, row)) for row in table.rows))
        table.order_by = '-number'

    def test_changes_of_the_view_before_the_table(self):
        self.assertEqual(self.shown(lambda rows: rows.filter(number__gt=5)), self.GROUPED[1:])
        self.assertEqual(self.shown(lambda rows: rows.exclude(number=112)), [self.GROUPED[0], *self.GROUPED[2:]])
        for change in (lambda rows: rows.distinct(), lambda rows: rows.annotate(many=Count('labels')),
                       lambda rows: rows.select_related('press').only('title', 'press'), lambda rows: rows & Volume.objects.all()):
            self.assertEqual(self.shown(change), self.GROUPED)

    def test_rows_that_are_no_single_records_hold_full_matches_only(self):
        for change in (
            lambda rows: rows[:10], list, lambda rows: rows.union(Volume.objects.filter(number=5)),
            lambda rows: Volume.objects.filter(pk__in=rows), lambda rows: rows | Volume.objects.filter(number=5),
            lambda rows: (len(rows), rows)[1], lambda rows: rows.extra(order_by=['number']),
        ):
            self.assertEqual(self.shown(change), [(5, '')])
        values = self.table(lambda rows: rows.values('pk', 'number', 'title', 'press'))
        self.assertEqual([row.record['number'] for row in values.rows], [5])
        self.assertFalse(near_row(values, values.rows[0])[1])
        self.assertIn('Lease of the north wing', self.draw(values))

    def test_what_the_view_put_on_its_records_stays(self):
        def marked(rows):
            for one in rows:
                one.mark = 'kept'
            return rows

        self.assertEqual([row.record.mark for row in self.table(marked, order_by=()).rows], ['kept'])

    def many(self):
        Volume.objects.all().delete()
        for number in range(43):
            Volume.objects.create(title=f'lease north {"harbour" if number % 4 == 0 else "quay"}', number=number % 5)

    def test_no_record_twice_and_none_lost_over_the_pages(self):
        self.many()
        for query in ({}, {'sort': 'number'}, {'sort': '-title'}):
            seen, marks = [], []
            for page in range(1, 6):
                table = self.table(query={**query, 'page': page})
                seen += [row.record.pk for row in table.paginated_rows]
                marks += [bool(near_row(table, row)[1]) for row in table.paginated_rows]
            self.assertEqual((len(seen), len(set(seen)), sum(marks), table.paginator.count), (43, 43, 32, 43))
            self.assertEqual(marks == sorted(marks), not query)

    def test_the_heading_and_the_missing_word_on_the_page(self):
        self.many()
        for page, headings, notes in ((1, 0, 0), (2, 1, 9), (3, 1, 10)):
            drawn = self.draw(self.table(query={'page': page}))
            self.assertEqual(drawn.count('class="dlux-search-group-row"'), headings, page)
            self.assertEqual(drawn.count('without: <bdi>harbour</bdi>'), notes, page)
        self.assertRegex(drawn, r'<th scope="rowgroup" colspan="3"><span class="dlux-search-group">Missing one word</span></th>')
        self.assertNotIn('dlux-search-group', self.draw(self.table(query={'page': 2, 'sort': 'number'})))
        self.assertNotIn('dlux-search', self.draw(self.table(text='lease north')))
        drawn = self.draw(self.table(text='lease north <b>x</b>'))
        self.assertIn('without: <bdi>b&gt;x&lt;/b</bdi>', drawn)
        self.assertNotIn('<b>x', drawn)
        table = self.table(query={'page': 2})
        table.request.session['lang'] = 'ar'
        drawn = self.draw(table)
        self.assertIn('تنقصها كلمة واحدة', drawn)
        self.assertIn('بدون: <bdi>harbour</bdi>', drawn)

    def test_the_missing_word_stands_where_there_is_room(self):
        class BoxedTable(VolumeTable):
            box = tables.CheckBoxColumn(accessor='pk', verbose_name='Choose')
            dot = tables.Column(empty_values=(), verbose_name='', orderable=False)
            place = tables.Column(empty_values=(), verbose_name='#', orderable=False)

            class Meta(VolumeTable.Meta):
                sequence = ('box', 'dot', 'place', '...')

        cells = re.findall(r'<td(.*?)</td>', self.draw(self.table(cls=BoxedTable)), re.S)
        self.assertEqual({at % 6 for at, cell in enumerate(cells) if 'dlux-search-without' in cell}, {3})

        class DotTable(VolumeTable):
            dot = tables.Column(empty_values=(), verbose_name='', orderable=False)

            class Meta(VolumeTable.Meta):
                fields = ('dot',)

        self.assertIn('without: <bdi>harbour</bdi>', self.draw(self.table(cls=DotTable)))

    def test_a_project_that_draws_its_rows_itself(self):
        cards = '{% load dlux_tags %}{% for row in table.paginated_rows %}'
        drawn = self.draw(self.table(), cards + '{% dlux_search_group table row %}[{{ row.record.number }}]{% endfor %}')
        self.assertEqual(drawn.count('Missing one word'), 1)
        self.assertLess(drawn.index('[5]'), drawn.index('Missing one word'))
        self.assertLess(drawn.index('Missing one word'), drawn.index('[112]'))
        drawn = self.draw(self.table(), cards + (
            '{% dlux_search_group table row.record as near %}{{ near.heading }}[{{ row.record.number }}]{{ near.missing }}{% endfor %}'))
        self.assertEqual(drawn, '[5]Missing one word[112]lease[12]harbour[9]north')

    def test_a_view_with_pages_of_its_own(self):
        self.many()
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        clear_system_config_cache()
        with mock.patch.object(urlpatterns[0], 'callback', VolumeList.as_view()):
            seen = []
            for page in range(1, 6):
                answer = self.client.get('/volumes/', {'keyword': self.TEXT, 'page': page})
                self.assertEqual(answer.status_code, 200, page)
                seen.append(answer.content.decode().count('without: '))
                self.assertIn(f'<strong class="dlux-table-summary__pages">{page}</strong>', answer.content.decode())
            self.assertEqual(sum(seen), 32)
            self.assertTrue(self.client.get('/volumes/', {'keyword': self.TEXT}).content.decode().endswith('|11'))
            self.assertEqual(self.client.get('/volumes/', {'keyword': self.TEXT, 'page': 6}).status_code, 404)
            self.assertEqual(self.client.get('/volumes/', {'keyword': 'lease north', 'page': 6}).status_code, 404)
            self.assertEqual(self.client.get('/volumes/', {'keyword': self.TEXT, 'page': 'x'}).status_code, 404)

    def test_a_link_stores_no_choice(self):
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        clear_system_config_cache()
        with mock.patch.object(urlpatterns[0], 'callback', VolumeList.as_view()):
            self.assertTrue(self.client.get('/volumes/', {'keyword': 'lease north', 'dlux_match': 'exact'}).content.decode().endswith('|0'))
            self.assertTrue(self.client.get('/volumes/', {'keyword': 'lease north'}).content.decode().endswith('|2'))
        self.reader.profile.refresh_from_db()
        self.assertNotIn('search_match', self.reader.profile.preferences)

    def test_the_search_still_counts_as_narrowing(self):
        request = RequestFactory().get('/volumes/', {'keyword': self.TEXT})
        request.user, request.session = self.reader, {}
        filterset = VolumeFilter(request.GET, queryset=Volume.objects.all(), request=request)
        searched, other = VolumeTable(filterset.qs, request=request), VolumeTable(Volume.objects.all(), request=request, prefix='b')
        self.assertEqual((searched.paginator.count, filterset.qs.count()), (4, 1))
        self.assertTrue(is_narrowed(request, searched))
        self.assertFalse(is_narrowed(request, other))

    def test_keys_that_are_no_numbers_in_a_table(self):
        for name in ('lease of north harbour', 'north harbour', 'north harbour view', 'harbour lease'):
            LentVolume.objects.create(name=name)
        generic = _build_generic_filter_class(LentVolume)
        rows = generic({'keyword': 'harbour lease north'}, queryset=LentVolume.objects.order_by('name')).qs

        class LentTable(DluxTable):
            class Meta(DluxTable.Meta):
                model, fields = LentVolume, ('name',)

        table = LentTable(rows)
        self.assertEqual([(row.record.name, near_row(table, row)[1]) for row in table.rows], [
            ('lease of north harbour', ''), ('harbour lease', 'north'), ('north harbour', 'lease'), ('north harbour view', 'lease')])


class PaperFilter(django_filters.FilterSet):
    keyword = django_filters.CharFilter(method='filter_keyword')

    title = django_filters.CharFilter(lookup_expr='icontains')

    class Meta:
        model = Paper
        fields = []

    def filter_keyword(self, rows, name, value):
        return rows.filter(arabic_search_q(value, ['title'], model=rows.model))


class TextsOfFilesTests(TestCase):
    """The text that OCR read is searched with the fields, and a page reads it once."""
    def setUp(self):
        register_document_file(Paper, 'pdf_file')
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        config = mock.patch('dlux.ocr.service.config', return_value={**ocr.DEFAULTS, 'enabled': True, 'search': True})
        config.start()
        self.addCleanup(config.stop)
        kind, self.papers = ContentType.objects.get_for_model(Paper), {}
        for title, text in (('Deed', 'north harbour lease'), ('Lease', 'of a quay in the north'), ('Harbour', ''), ('Note', 'nothing')):
            self.papers[title] = paper = Paper.objects.create(title=title, pdf_file=f'papers/{title}.pdf')
            FileText.objects.create(content_type=kind, object_id=paper.pk, field_name='pdf_file', file_name='a.pdf',
                                    file_sha256='0' * 64, is_current=True, status='done', text=text)

    def find(self, request=None, **data):
        return PaperFilter(data, queryset=Paper.objects.all(), request=request)

    def titles(self, **options):
        return set(self.find(**options).qs.values_list('title', flat=True))

    def test_words_in_the_fields_and_the_text(self):
        self.assertEqual(self.titles(keyword='lease north'), {'Deed', 'Lease'})
        self.assertEqual(self.titles(keyword='quay lease'), {'Lease'})
        self.assertEqual(self.titles(keyword='quay lease', dlux_match='exact'), set())
        rows = with_near(self.find(keyword='lease north harbour').qs)
        self.assertEqual({one.title: one.dlux_near for one in rows}, {'Deed': 0, 'Lease': 1})

    def test_a_page_finds_the_same_as_a_filter_alone(self):
        for data in ({'keyword': 'harbour'}, {'keyword': 'north harbour', 'dlux_match': 'exact'}, {'keyword': 'lease north harbour'}):
            self.assertEqual(self.titles(**data, request=RequestFactory().get('/')), self.titles(**data))

    @override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.paper'])
    def test_the_search_at_the_top_reads_them_once(self):
        user = User.objects.create_superuser('boss', 'boss@x.com', 'pw12345!')
        with CaptureQueriesContext(connection) as asked:
            groups = run_search(user, 'lease north harbour', include_data=True, lang_code='en', match='words')
        found = {group['type']: [item['label'] for item in group['items']] for group in groups if group['type'] in ('data', 'near')}
        self.assertEqual(len(found['data']), 1)
        self.assertEqual(groups[-1]['items'][-1]['missing'], 'harbour')
        if connection.vendor == 'postgresql':
            self.assertEqual(sum('"text"' in one['sql'] and '~*' in one['sql'] for one in asked.captured_queries), 1)

    @skipUnless(connection.vendor == 'postgresql', 'only PostgreSQL reads them together')
    def test_few_records_are_read_alone(self):
        lease, note = self.papers['Lease'], self.papers['Note']

        def asked(cls=PaperFilter, rows=None, **data):
            request = RequestFactory().get('/')
            with CaptureQueriesContext(connection) as queries:
                found = set(cls(data, queryset=Paper.objects.all() if rows is None else rows, request=request).qs.values_list('title', flat=True))
            texts = [one['sql'] for one in queries.captured_queries if '"text"' in one['sql'] and '~*' in one['sql']]
            return found, texts

        class Narrow(PaperFilter):
            pk__gte = django_filters.NumberFilter(field_name='pk', lookup_expr='gte')
            newest = django_filters.BooleanFilter(method='filter_newest')

            def filter_newest(self, rows, name, value):
                return rows.filter(pk__in=rows.order_by('-pk').values('pk')[:1])

        with mock.patch('dlux.ocr.service.FEW_RECORDS', 2):
            for text, match in (('north quay', 'words'), ('north', 'words'), ('quay in', 'exact')):
                # Rows that the view narrowed, and a filter after the search.
                found, texts = asked(rows=Paper.objects.filter(pk__in=[lease.pk, note.pk]), keyword=text, dlux_match=match)
                self.assertEqual((found, len(texts)), ({'Lease'}, 1), text)
                self.assertIn('"object_id" IN', texts[0])
                found, texts = asked(Narrow, Paper.objects.filter(pk__lte=lease.pk), keyword=text, dlux_match=match, pk__gte=lease.pk)
                self.assertEqual((found, len(texts)), ({'Lease'}, 1), text)
                self.assertIn('"object_id" IN', texts[0])
                # More rows than that are read from all texts.
                found, texts = asked(keyword=text, dlux_match=match)
                self.assertIn('Lease', found)
                self.assertNotIn('"object_id" IN', texts[0])
                # The newest among what was found, not the newest of all: that filter says nothing before the search.
                self.assertEqual(asked(Narrow, keyword=text, dlux_match=match, newest=True)[0], {'Lease'}, text)
            self.assertEqual(asked(rows=Paper.objects.none(), keyword='north quay')[0], set())

    @skipUnless(connection.vendor == 'postgresql', 'only PostgreSQL reads them together')
    def test_one_reading_for_a_page(self):
        def readings(request, *searches):
            with CaptureQueriesContext(connection) as asked:
                for data in searches:
                    rows = self.find(request, **data).qs
                    (rows.count(), list(rows))
            return sum('"text"' in one['sql'] and '~*' in one['sql'] for one in asked.captured_queries)

        exact = {'keyword': 'north harbour', 'dlux_match': 'exact'}
        get, post = RequestFactory().get, RequestFactory().post
        for one in ({'keyword': 'harbour'}, exact, {'keyword': 'lease north harbour'}):
            self.assertEqual(readings(get('/'), one, one), 1)
        self.assertEqual(readings(get('/'), exact, {'keyword': 'harbour'}), 2)
        self.assertEqual(readings(post('/'), exact), 2)
        self.assertEqual(readings(None, exact), 2)


class HelperTests(WordSearchTestCase):
    @staticmethod
    def ask(rows, text):
        return rows.filter(Q(title__icontains=text) | Q(press__name__icontains=text))

    def test_a_view_that_reads_its_text_itself(self):
        rows = Volume.objects.all()
        self.assertEqual(set(search_by_words(rows, ' lease press ', self.ask)), {self.all_three})
        self.assertEqual(set(search_by_words(rows, None, self.ask)), set(rows))
        self.assertEqual(set(search_by_words(rows, 'lease', self.ask)), {self.all_three, self.no_north, self.no_harbour})
        self.assertEqual(list(search_by_words(rows.order_by('number'), 'lease north', self.ask)[:1]), [self.all_three])
        self.assertEqual(search_by_words(rows, 'lease press', lambda rows, text: [text]), ['lease press'])
        exact = RequestFactory().get('/', {'dlux_match': 'exact'})
        self.assertFalse(search_by_words(rows, 'lease press', self.ask, exact))
        with override_settings(DLUX_SEARCH_WORDS=False):
            self.assertFalse(search_by_words(rows, 'lease press', self.ask))
