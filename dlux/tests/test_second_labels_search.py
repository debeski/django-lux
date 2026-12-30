"""Second labels in the search box of a list and in the search at the top of the page."""
import itertools
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.models import Exists, OuterRef, Q
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from dlux.models import SecondLabel
from dlux.search import run_search
from dlux.second_labels import digest, keys_with, search_q, write
from dlux.tests.document_files_app.models import Imprint, LentVolume, Paper, Press, Volume, Ware
from dlux.tests.test_second_labels_shown import ShownTests
from dlux.utils import arabic_search_q, search_by_words
from dlux.utils.arabic import asked_together

User = get_user_model()


def searching(model, name):
    """A FilterSet of ``model`` whose search looks into its field ``name`` only, as most projects write it."""
    meta = type('Meta', (), {'model': model, 'fields': []})
    return type('Search', (django_filters.FilterSet,), {
        'keyword': django_filters.CharFilter(field_name=name, lookup_expr='icontains'),
        'pk': django_filters.NumberFilter(), 'Meta': meta})


class ListTests(ShownTests, TestCase):
    def setUp(self):
        super().setUp()
        self.lamp, self.other = (Volume.objects.create(title=title, press=self.press) for title in ('Electric lamp', 'Electric drill'))
        write(self.lamp, 'title', 'ar', 'مصباح كهربائي')
        self.request()

    def find(self, text, model=Volume, name='title', rows=None, **address):
        rows = model.objects.all() if rows is None else rows
        return set(searching(model, name)({'keyword': text, **address}, queryset=rows, request=self.request()).qs)

    def test_a_text_in_any_language_whatever_the_projects_filter_looks_into(self):
        for text in ('مصباح', 'كهربائى مصباح', 'lamp كهربائي', '"مصباح كهربائي"', 'مصباح كهربائي'):
            with self.subTest(text):
                self.assertEqual(self.find(text), {self.lamp})
        self.assertEqual(self.find('electric'), {self.lamp, self.other})
        self.assertEqual(self.find('drill مصباح'), set())
        self.assertEqual(self.find('كهربائي', dlux_match='exact'), {self.lamp})
        self.assertEqual(self.find('كهربائي مصباح', dlux_match='exact'), set(), 'the exact text is another')

    def test_a_view_that_reads_its_search_text_itself(self):
        self.assertEqual(set(search_by_words(Volume.objects.all(), 'lamp كهربائي', lambda rows, text: rows.filter(title__icontains=text))), {self.lamp})
        self.assertEqual(set(Volume.objects.filter(arabic_search_q('مصباح', ['title'], model=Volume))), {self.lamp})

    def test_only_among_the_rows_of_the_list_and_as_the_project_draws_them(self):
        self.assertEqual(self.find('مصباح', rows=Volume.objects.exclude(pk=self.lamp.pk)), set())
        self.assertEqual(self.find('مصباح', pk=self.other.pk), set())
        ask = mock.Mock(side_effect=lambda rows, text: rows.filter(title__icontains=text).select_related('press').distinct())
        rows = search_by_words(Volume.objects.all(), 'مصباح', ask)
        with self.assertNumQueries(1):
            self.assertEqual([one.press.name for one in rows], ['North Press'])
        self.assertTrue(rows.query.distinct)
        newest = search_by_words(Volume.objects.all(), 'مصباح', lambda rows, text: rows.filter(title__icontains=text)[:1])
        self.assertEqual(list(newest), [], 'one that does more than add conditions is left as it is')
        anew = search_by_words(Volume.objects.exclude(pk=self.other.pk), 'مصباح', lambda rows, text: Volume.objects.all())
        self.assertEqual(set(anew), {self.lamp, self.other}, 'nor one that starts from other rows')
        paper = Paper.objects.create(title='Lamp', scope=None)
        write(paper, 'title', 'ar', 'مصباح')
        self.assertEqual(self.find('مصباح', Paper), {paper})
        paper.delete()
        self.assertEqual(self.find('مصباح', Paper), set())

    def test_what_the_projects_filter_asks_besides_the_text(self):
        self.other.title = 'Old lamp'
        self.other.number, self.other.press = 2, None
        self.other.save()
        write(self.other, 'title', 'ar', 'مصباح قديم')
        other_press = Press.objects.create(name='South Press')

        def find(text, ask, match='words'):
            request = self.request()
            request.GET = {'dlux_match': match}
            return set(search_by_words(Volume.objects.all(), text, ask, request))

        for match in ('words', 'exact'):
            for text in ('lamp', 'مصباح'):
                with self.subTest(text, match=match):
                    self.assertEqual(find(text, lambda rows, value: rows.filter(number=2).filter(title__icontains=value), match), {self.other})
                    self.assertEqual(find(text, lambda rows, value: rows.filter(title__icontains=value, press__name__startswith='North'), match), {self.lamp})
                    self.assertEqual(find(text, lambda rows, value: rows.none(), match), set())
            # A record that is linked to nothing, by a filter that asks for the text in a link.
            self.assertEqual(find('مصباح', lambda rows, value: rows.filter(number=2, press__name__icontains=value), match), {self.other})
            # Nothing tells what of the filter asks for the text. A single condition does, two may not.
            self.assertEqual(find('مصباح', lambda rows, value: rows.filter(press__in=Press.objects.filter(pk=other_press.pk)), match), {self.lamp, self.other})
            self.assertEqual(find('مصباح', lambda rows, value: rows.filter(press=other_press, title__icontains=f'{value}?'), match), set())
            self.assertEqual(find('مصباح', lambda rows, value: rows.filter(Q(title__icontains=f'{value}?') | Q(press__name=f'{value}?')), match), {self.lamp, self.other})

    def test_it_holds_in_whatever_form_the_filter_asks_for_the_text(self):
        self.other.title, self.other.number = 'Old lamp', 2
        self.other.save()
        write(self.other, 'title', 'ar', 'مصباح قديم')

        def titled(value):
            return Volume.objects.filter(title__icontains=value)

        forms = {
            'a query': lambda rows, value: rows.filter(number=2, pk__in=titled(value)),
            'exists': lambda rows, value: rows.filter(Exists(titled(value).filter(pk=OuterRef('pk'))), number=2),
            'or': lambda rows, value: rows.filter(Q(number=2, title__icontains=value) | Q(number=2, press__name__icontains=value)),
            'put together': lambda rows, value: rows.filter(number=2, title__icontains=value) | rows.filter(number=2, press__name__icontains=value),
            'left out': lambda rows, value: rows.filter(title__icontains=value).exclude(number=None),
        }
        for name, ask in forms.items():
            for text, match in itertools.product(('lamp', 'مصباح'), ('words', 'exact')):
                with self.subTest(name, text=text, match=match):
                    request = self.request()
                    request.GET = {'dlux_match': match}
                    self.assertEqual(set(search_by_words(Volume.objects.all(), text, ask, request)), {self.other})
        either = search_by_words(Volume.objects.all(), 'مصباح', lambda rows, value: rows.filter(Q(title__icontains=value) | Q(number=2)))
        self.assertEqual(set(either), {self.lamp, self.other}, 'one of two is no restriction')

    def test_rows_that_were_put_together(self):
        rows = Volume.objects.filter(pk=self.lamp.pk) | Volume.objects.filter(title='Nothing')
        for text in ('lamp', 'مصباح', 'lamp مصباح'):
            self.assertEqual(self.find(text, rows=rows), {self.lamp}, text)
        self.assertEqual(self.find('مصباح', rows=rows, dlux_match='exact'), {self.lamp})
        self.assertEqual(self.find('مصباح', rows=Volume.objects.filter(pk=self.other.pk) | Volume.objects.filter(title='Nothing')), set())

    def test_a_reading_that_failed_is_no_answer(self):
        kept = {}
        with mock.patch('dlux.second_labels._table', side_effect=OSError), asked_together(['lamp', 'مصباح'], kept), self.assertRaises(OSError):
            keys_with(Volume, 'title', 'مصباح')
        with asked_together(['lamp', 'مصباح'], kept):
            self.assertEqual(keys_with(Volume, 'title', 'مصباح')[1], {self.lamp.pk})

    def test_not_a_text_that_does_not_show_anywhere(self):
        self.lamp.title = 'Rope'
        self.lamp.save()
        self.assertEqual(self.find('مصباح'), set(), 'out of date')
        self.lamp.title = 'Electric lamp'
        self.lamp.save()
        self.assertEqual(self.find('مصباح'), {self.lamp})
        SecondLabel.objects.filter(text__contains='مصباح').update(language='fr')
        self.assertEqual(self.find('مصباح'), set(), 'of no language of the site')
        SecondLabel.objects.filter(text__contains='مصباح').update(language='ar')
        self.turn_on({'document_files_app.volume': {'title': 'off'}})
        self.assertEqual(self.find('مصباح'), set())

    def test_a_field_that_is_hidden_from_the_person(self):
        ware = Ware.objects.create(name='Lamp', supplier_note='Cheap')
        write(ware, 'supplier_note', 'ar', 'رخيص')
        self.request()
        self.assertEqual(set(Ware.objects.filter(search_q(Ware, 'رخيص'))), {ware})
        self.request(user=self.seller())
        self.assertIsNone(search_q(Ware, 'رخيص'))

    def test_who_may_not_view_the_records_finds_only_what_the_list_itself_searches(self):
        imprint = Imprint.objects.create(name='South Press', motto='Cheap')
        write(imprint, 'name', 'ar', 'مطبعة الجنوب')
        self.turn_on({'document_files_app.press': {'name': 'hand'}, 'document_files_app.imprint': {'motto': 'hand'}})
        write(imprint, 'motto', 'ar', 'رخيص')

        def find(text, ask, user, model=Imprint):
            self.request(user=user)
            return set(search_by_words(model.objects.all(), text, ask))

        ways = {
            'lookup': lambda name: lambda rows, text: rows.filter(**{f'{name}__icontains': text}),
            'several': lambda name: lambda rows, text: rows.filter(Q(**{f'{name}__icontains': text}) | Q(rank=7)),
            'spellings': lambda name: lambda rows, text: rows.filter(arabic_search_q(text, [name], model=rows.model)),
        }
        visitor = User.objects.create_user('visitor')
        viewer = User.objects.create_user('viewer')
        viewer.user_permissions.add(Permission.objects.get(codename='view_imprint'))
        for (way, by), user in itertools.product(ways.items(), (visitor, AnonymousUser())):
            with self.subTest(way, user=user):
                self.assertEqual(find('رخيص', by('name'), user), set(), 'no page says that it holds this')
                self.assertEqual(find('رخ', by('name'), user), set())
                self.assertEqual(find('الجنوب', by('name'), user), {imprint}, 'the list searches it, also in the parent table')
                self.assertEqual(find('رخيص', by('motto'), user), {imprint})
                self.assertEqual(find('رخيص', by('name'), viewer), {imprint})

    def test_a_field_of_a_parent_table_and_a_key_that_is_no_number(self):
        imprint = Imprint.objects.create(name='South Press')
        write(imprint, 'name', 'ar', 'مطبعة الجنوب')
        self.assertEqual(self.find('الجنوب', Imprint, 'name'), {imprint})
        self.assertEqual(self.find('الجنوب', Press, 'name'), {Press.objects.get(pk=imprint.pk)})
        lent = LentVolume.objects.create(name='Atlas')
        write(lent, 'name', 'ar', 'أطلس')
        self.assertEqual(self.find('اطلس', LentVolume, 'name'), {lent})

    def test_a_site_without_them_asks_nothing_more(self):
        self.turn_on({})
        self.find('lamp drill')
        with CaptureQueriesContext(connection) as queries:
            self.find('lamp drill')
        self.assertFalse([one for one in queries if 'secondlabel' in one['sql']])

    def test_a_word_is_looked_up_once_whoever_asks_for_it(self):
        with CaptureQueriesContext(connection) as queries:
            found = search_by_words(Volume.objects.all(), 'lamp كهربائي', lambda rows, text: rows.filter(arabic_search_q(text, ['title'], model=Volume)))
            self.assertEqual(set(found), {self.lamp})
        self.assertEqual(len([one for one in queries if 'dlux_secondlabel' in one['sql'] and ('REGEXP' in one['sql'] or '~*' in one['sql'])]), 1, 'two words and the whole text in one question')

    def test_no_record_is_lost_however_many_share_a_word(self):
        for model, name in ((Volume, 'title'), (LentVolume, 'name')):
            records = model.objects.bulk_create(model(**{name: f'Thing {at}'}) for at in range(6000))
            kind = ContentType.objects.get_for_model(model)
            SecondLabel.objects.bulk_create(SecondLabel(
                content_type=kind, object_id=str(record.pk), field_name=name, language='ar', text=f'شيء {at}',
                original_digest=digest(f'Thing {at}')) for at, record in enumerate(records))
            with self.subTest(model=model.__name__):
                self.assertEqual(len(self.find('شيء', model, name)), 6000)
                self.assertEqual(self.find('شيء 5999', model, name), {records[-1]})


@override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.ware', 'document_files_app.press'])
class TopTests(ShownTests, TestCase):
    def setUp(self):
        super().setUp()
        self.ware = Ware.objects.create(name='Rare lamp', supplier_note='Cheap')
        write(self.ware, 'name', 'ar', 'مصباح نادر')
        write(self.ware, 'supplier_note', 'ar', 'رخيص')

    def find(self, text, match='exact', user=None, language='ar'):
        request = self.request(language, user=user)
        groups = run_search(request.user, text, include_data=True, lang_code=language, request=request, match=match)
        return [item['label'] for group in groups if group['type'] == 'data' for item in group['items']]

    def test_a_text_is_found_and_the_record_named_in_the_language_of_the_page(self):
        for text, match in (('مصباح', 'exact'), ('مصباح', 'words'), ('نادر lamp', 'words')):
            self.assertEqual(self.find(text, match), ['مصباح نادر'], (text, match))
            self.assertEqual(self.find(text, match, language='en'), ['Rare lamp'], (text, match))
        self.assertEqual(self.find('الشمال'), ['مطبعة الشمال'])

    def test_not_by_what_the_person_may_not_see(self):
        seller = self.seller()
        self.assertEqual(self.find('رخيص'), ['مصباح نادر'])
        for match in ('exact', 'words'):
            self.assertEqual(self.find('رخيص', match, seller), [])
            self.assertEqual(self.find('رخيص lamp', match, seller), [])
            self.assertEqual(self.find('الشمال', match, seller), [], 'nor records of another kind')
        self.assertEqual(self.find('مصباح', user=seller), ['مصباح نادر'])
