"""What the pill offers: the word lists, the texts of the pages, what others wrote for the same words, and who may ask."""
import logging
from types import SimpleNamespace
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import connection
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from dlux.api import second_label
from dlux.api.second_label import suggest_second_label, suggestion
from dlux.models import Scope, ScopeSettings
from dlux.option_units import visible_units
from dlux.second_labels import write
from dlux.tests.document_files_app import translations as project_texts
from dlux.tests.document_files_app.models import HousePress, Imprint, LoanClerk, Paper, Press, Shelf, Volume, Ware
from dlux.tests.test_second_labels_shown import ShownTests
from dlux.translations import get_strings, words
from dlux.utils.config import clear_system_config_cache
from dlux.utils.ratelimit import within_limit
from dlux.utils.second_label_choices import second_label_texts
from dlux.utils.users import visible_rows

LAMP, LIGHT = 'مصباح', 'ضوء'


class ProjectLists:
    """``lists(DLUX_LABELS=…)`` stands in for the ``translations.py`` of a project."""

    def lists(self, **given):
        for name, value in given.items():
            patch = mock.patch.object(project_texts, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)
        words.forget_words()
        self.addCleanup(words.forget_words)


class WordListTests(ProjectLists, SimpleTestCase):
    def sure(self, text, target='ar', source='en', **more):
        return words.sure_answer(text, [source], target, **more)

    def test_the_starter_list_answers_both_ways_whatever_the_spelling(self):
        self.assertEqual(self.sure(' national  NUMBER '), 'الرقم الوطني')
        self.assertEqual(self.sure('الرَّقم الوطنى', 'en', 'ar'), 'National Number')
        self.assertEqual(self.sure('National'), '')
        # From English alone; the other way the Arabic belongs to another label.
        self.assertEqual(self.sure('Label'), 'العنوان')
        self.assertEqual(self.sure('العنوان', 'en', 'ar'), 'Address')

    def test_a_project_comes_before_it_and_two_answers_are_none(self):
        self.lists(DLUX_LABELS=[('Passport', 'وثيقة السفر'), {'en': 'Branch', 'ar': 'الفرع', 'fr': 'Agence'},
                                ('Board', 'المجلس'), ('Board', 'اللوحة'), ('Visa', 'فيزا'), ('Visa', 'سمة الدخول')])
        self.assertEqual(self.sure('passport'), 'وثيقة السفر')
        self.assertEqual(self.sure('جواز السفر', 'en', 'ar'), 'Passport')
        self.assertEqual((self.sure('Branch', 'fr'), self.sure('Agence', 'ar', 'fr')), ('Agence', 'الفرع'))
        self.assertEqual((self.sure('Board'), self.sure('Visa')), ('', ''), 'and none from further down either')

    def test_a_field_asks_the_lists_that_it_names(self):
        self.lists(DLUX_LABEL_LISTS={'towns': {'name': {'en': 'Towns', 'ar': 'المدن'}, 'labels': [('Tripoli', 'طرابلس'), ('Passport', 'باسبورت')]}})
        self.assertEqual(self.sure('Tripoli'), '')
        self.assertEqual(self.sure('Tripoli', lists=['towns']), 'طرابلس')
        self.assertEqual(self.sure('Passport', lists=['general', 'towns']), 'جواز السفر')
        self.assertEqual(self.sure('Passport', lists=['towns', 'general']), 'باسبورت')
        self.assertEqual((self.sure('Passport', lists=[]), self.sure('Passport', lists=['gone'])), ('', ''))
        self.assertEqual(words.word_lists(get_strings('ar'), 'ar'), [{'key': 'general', 'label': 'عامة'}, {'key': 'towns', 'label': 'المدن'}])
        self.assertEqual([one['key'] for one in second_label_texts(get_strings('en'))['lists']], ['general', 'towns'])

    def test_one_list_is_no_choice(self):
        words.forget_words()
        self.assertEqual(second_label_texts(get_strings('en'))['lists'], [])

    def test_a_list_that_cannot_be_read_is_told_and_stops_nothing(self):
        with self.assertLogs('dlux', 'WARNING') as told:
            self.lists(DLUX_LABELS=[('Passport',)])
            self.assertEqual(self.sure('Passport'), 'جواز السفر')
        self.assertIn('document_files_app', told.output[0])

    def test_a_list_of_the_wrong_shape_is_told_too_and_the_others_answer(self):
        right = {'name': {'en': 'Towns'}, 'labels': [('Tripoli', 'طرابلس')]}
        for wrong in ([('Tripoli', 'طرابلس')], 'towns', {'name': 'Towns', 'labels': [('Tripoli', 'طرابلس')]}, {'name': {'en': 1}},
                      {'labels': ('Tripoli', 'طرابلس')}, {'labels': 'Tripoli'}, {'labels': ['ab']}, {'labels': [('Tripoli', 5)]}, {'labels': 7}):
            with self.subTest(wrong=wrong), self.assertLogs('dlux', 'WARNING') as told:
                self.lists(DLUX_LABEL_LISTS={'wrong': wrong, 'towns': right})
                self.assertEqual((self.sure('Tripoli', lists=['wrong', 'towns']), self.sure('Passport')), ('طرابلس', 'جواز السفر'))
                self.assertEqual([one['key'] for one in words.word_lists(get_strings('en'), 'en')], ['general', 'towns'])
            self.assertIn('"wrong" of dlux.tests.document_files_app', told.output[0])
        for given in ({'DLUX_LABEL_LISTS': [right]}, {'DLUX_LABEL_LISTS': None, 'DLUX_LABELS': 5}):
            with self.subTest(given=given), self.assertLogs('dlux', 'WARNING'):
                self.lists(**given)
                self.assertEqual(self.sure('Passport'), 'جواز السفر')
        self.lists(DLUX_LABELS=[{'en': 'Tripoli', 'ar': 'طرابلس', 'fr': None}])
        self.assertEqual(self.sure('Tripoli'), 'طرابلس', 'a language without a text is no fault')

    def test_the_texts_of_the_pages_give_the_answer_they_give_most_often(self):
        tables = {'en': {'a': 'Open', 'b': 'Open', 'c': 'open', 'd': 'Shut'}, 'ar': {'a': 'فتح', 'b': 'مفتوح', 'c': 'مفتوح'}}
        with mock.patch.object(words, '_discover_and_merge_translations', return_value=tables):
            words.forget_words()
            self.addCleanup(words.forget_words)
            self.assertEqual(words.likely_answer('OPEN', ['en'], 'ar'), 'مفتوح')
            self.assertEqual(words.likely_answer('Shut', ['en'], 'ar'), '')


class SuggestionTests(ProjectLists, ShownTests, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.turn_on({'document_files_app.ware': {'name': 'suggest', 'supplier_note': 'suggest'}, 'document_files_app.press': {'name': 'suggest'},
                      'document_files_app.paper': {'title': 'suggest'}, 'document_files_app.volume': {'title': 'hand'},
                      'document_files_app.shelf': {'name': 'suggest'}})
        self.request('en')

    def ask(self, text, model=Ware, name='name', language='ar', user=None):
        return suggestion(user or self.admin, model, name, language, text)

    def person(self, *codenames):
        person = get_user_model().objects.create_user(f'person{get_user_model().objects.count()}')
        person.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        return person

    def test_what_people_wrote_for_the_same_words_comes_first_and_the_most_frequent_wins(self):
        self.assertEqual(self.ask('Passport'), 'جواز السفر')
        for text in ('جواز', 'الجواز', 'جواز'):
            write(Ware.objects.create(name='passport'), 'name', 'ar', text)
        write(Ware.objects.create(name='My red folder'), 'name', 'ar', 'آلي', by_person=False)
        self.assertEqual(self.ask('My red folder'), '', 'what DjangoLux added itself is nobody\'s word')
        self.assertEqual(self.ask('Passport'), 'جواز')
        self.assertEqual(self.ask('Passports'), '')
        changed = Ware.objects.create(name='Lamp')
        write(changed, 'name', 'ar', LAMP)
        changed.name = 'Lantern'
        changed.save()
        self.assertEqual((self.ask('Lamp'), self.ask('Lantern')), ('', ''), 'a text that waits for its original says nothing')
        self.assertEqual(self.ask('Passport', Press), 'جواز السفر', 'another field has words of its own')

    def test_the_most_likely_order_of_the_sources(self):
        self.lists(DLUX_LABELS=[('Cancel', 'شطب')])
        self.assertEqual(self.ask('Cancel'), 'شطب')
        self.turn_on({'document_files_app.ware': {'name': {'mode': 'suggest', 'lists': []}}})
        self.request('en')
        self.assertEqual(self.ask('Cancel'), 'إلغاء', 'a text of the pages')

    def test_only_from_records_that_the_person_may_see(self):
        write(Ware.objects.create(name='Lamp'), 'name', 'ar', LAMP)
        self.assertEqual(self.ask('Lamp', user=self.person('add_ware', 'view_ware')), LAMP)
        self.assertEqual(self.ask('Lamp', user=self.person('add_ware')), '')
        self.assertEqual(self.ask('Passport', user=self.person('change_ware')), 'جواز السفر')
        self.filter_rows(lambda rows, user: rows if user.is_superuser or rows.model is not Ware else rows.exclude(name='Lamp'))
        self.assertEqual(self.ask('Lamp', user=self.person('add_ware', 'view_ware')), '')
        self.assertEqual(self.ask('Lamp'), LAMP)

    def test_a_proxy_shows_no_more_than_its_table(self):
        content_type = ContentType.objects.get_for_model(LoanClerk, for_concrete_model=False)
        for action in ('view', 'change'):
            Permission.objects.get_or_create(codename=f'{action}_loanclerk', content_type=content_type, defaults={'name': action})
        self.turn_on({'auth.user': {'first_name': 'suggest'}, 'document_files_app.press': {'name': 'suggest'}})
        hidden = get_user_model().objects.create_user('hidden', first_name='Zorander')
        write(hidden, 'first_name', 'ar', 'زوراندر')
        clerk = self.person('view_loanclerk', 'change_loanclerk')
        self.assertEqual(self.ask('Zorander', LoanClerk, 'first_name', user=clerk), '')
        self.assertEqual(self.ask('Zorander', LoanClerk, 'first_name'), 'زوراندر')
        self.assertEqual(set(visible_rows(clerk, LoanClerk).values_list('pk', flat=True)), {clerk.pk})
        self.client.force_login(clerk)
        self.assertEqual(self.client.get(reverse('api_get_model_details', args=['document_files_app', 'loanclerk', hidden.pk])).status_code, 404)
        write(Press.objects.create(name='Quorn House'), 'name', 'ar', LAMP)
        reader = self.person('view_housepress', 'change_housepress')
        self.assertEqual(self.ask('Quorn House', HousePress, user=reader), LAMP)
        self.filter_rows(lambda rows, user: rows.none() if rows.model is Press else rows)
        self.assertEqual(self.ask('Quorn House', HousePress, user=reader), '')

    def filter_rows(self, project_filter):
        patch = mock.patch('dlux.access._MODAL_QUERYSET_FILTERS', [project_filter])
        patch.start()
        self.addCleanup(patch.stop)

    def test_not_from_another_scope_nor_from_the_trash(self):
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        clear_system_config_cache()
        here, there = Scope.objects.create(name='Here'), Scope.objects.create(name='There')
        write(Paper.objects.create(title='Lamp', scope=there), 'title', 'ar', LAMP)
        person = self.person('add_paper', 'view_paper')
        person.profile.scope = here
        person.profile.save()
        person = get_user_model().objects.get(pk=person.pk)
        self.request('en', user=person)
        self.assertEqual(self.ask('Lamp', Paper, 'title', user=person), '')
        self.request('en')
        self.assertEqual(self.ask('Lamp', Paper, 'title'), LAMP)
        Paper.objects.all().delete()
        self.assertEqual(self.ask('Lamp', Paper, 'title'), '')

    def test_a_visible_answer_behind_many_that_are_not(self):
        with mock.patch.multiple(second_label, READ=40, AT_ONCE=10, ENOUGH=2):
            write(Ware.objects.create(name='Lamp', price=1), 'name', 'ar', LAMP)
            for _number in range(25):
                write(Ware.objects.create(name='Lamp'), 'name', 'ar', LIGHT)
            self.filter_rows(lambda rows, user: rows.filter(price=1))
            self.assertEqual(self.ask('Lamp'), LAMP)
        with mock.patch.multiple(second_label, READ=20, AT_ONCE=10, ENOUGH=2):
            self.assertEqual(self.ask('Lamp'), '', 'it does not read on without an end')

    def test_enough_is_enough(self):
        for _number in range(25):
            write(Ware.objects.create(name='Lamp'), 'name', 'ar', LAMP)
        user = self.admin
        with mock.patch.multiple(second_label, AT_ONCE=10, ENOUGH=10):
            self.ask('Lamp')
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(second_label._of_other_records(user, Ware, 'name', 'ar', 'Lamp', ['en']), LAMP)
        self.assertEqual(len(queries), 2)

    def test_a_field_of_the_parent_table_and_a_section(self):
        write(Imprint.objects.create(name='Lamp'), 'name', 'ar', LAMP)
        self.assertEqual((self.ask('Lamp', Press), self.ask('Lamp', Imprint)), (LAMP, LAMP))
        write(Press.objects.create(name='Lantern'), 'name', 'ar', LIGHT)
        self.assertEqual((self.ask('Lantern', Press), self.ask('Lantern', Imprint)), (LIGHT, ''))
        self.assertEqual(self.ask('Passport', Shelf, user=self.person('add_shelf')), '')
        self.assertEqual(self.ask('Passport', Shelf, user=self.person('manage_sections')), 'جواز السفر')

    def test_who_may_not_ask_and_what_has_no_answer(self):
        write(Ware.objects.create(name='Lamp', supplier_note='Passport'), 'supplier_note', 'ar', 'CANARIO')
        seller = self.person('add_ware', 'view_ware')
        for why, given in (
                ('may only look', {'user': self.person('view_ware')}), ('hidden from the person', {'name': 'supplier_note', 'user': seller}),
                ('by hand', {'model': Volume, 'name': 'title'}), ('no such field', {'name': 'nothing'}), ('off', {'name': 'price'}),
                ('no language of the site', {'language': 'fr'}), ('its own language', {'language': 'en'})):
            with self.subTest(why=why):
                self.assertEqual(self.ask('Passport', **given), '')
        self.assertEqual(self.ask('Passport', name='supplier_note'), 'CANARIO')
        for text in ('4471', '', 'Passport' * 26):
            self.assertEqual(self.ask(text), '')
        with mock.patch.object(second_label, '_of_other_records', side_effect=AssertionError('PostgreSQL refuses it in a query')):
            self.assertEqual(self.ask('Pass\0port'), '')

    def test_the_address(self):
        address = reverse('second_label_suggestion')
        given = {'model': 'document_files_app.ware', 'field': 'name', 'language': 'ar', 'text': ' Passport '}
        self.assertEqual(self.client.post(address, given).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(address).status_code, 405)
        with self.assertNoLogs(logging.getLogger(), 'INFO'):
            answer = self.client.post(address, given)
        self.assertEqual(answer.json(), {'text': 'جواز السفر'})
        self.assertIn('no-store', answer['Cache-Control'])
        for wrong in ({'model': 'gone.model'}, {'model': 'x'}, {'field': ''}, {'text': 'PDF'}):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.client.post(address, {**given, **wrong}).json(), {'text': ''})
        self.assertEqual(self.client.post(address, {}).json(), {'text': ''})

    def test_sixty_a_minute_for_each_person(self):
        self.client.force_login(self.admin)
        given = {'model': 'document_files_app.ware', 'field': 'name', 'language': 'ar', 'text': 'Passport'}
        with mock.patch('dlux.utils.ratelimit.time.time', return_value=1_800_000_000.0):
            answers = [self.client.post(reverse('second_label_suggestion'), given).json()['text'] for _number in range(61)]
            self.assertEqual((set(answers[:60]), answers[60]), ({'جواز السفر'}, ''))
            self.client.force_login(self.person('add_ware'))
            self.assertEqual(self.client.post(reverse('second_label_suggestion'), given).json()['text'], 'جواز السفر')
        with mock.patch('dlux.utils.ratelimit._increment', side_effect=OSError), self.assertLogs('dlux', 'ERROR'):
            self.assertTrue(within_limit('anything', 1))

    def test_what_is_typed_stays_out_of_an_error_report(self):
        from django.views.debug import SafeExceptionReporterFilter

        request = RequestFactory().post('/', {'model': 'document_files_app.ware', 'field': 'name', 'language': 'ar', 'text': 'CANARY'})
        request.user, request.session = self.admin, {}
        with self.settings(DEBUG=False), mock.patch.object(second_label, 'sure_answer', side_effect=ValueError('broken')):
            try:
                suggest_second_label(request)
            except ValueError as error:
                trace, ours = error.__traceback__, 0
            self.assertNotIn('CANARY', str(SafeExceptionReporterFilter().get_post_parameters(request)))
            while trace:
                if trace.tb_frame.f_code.co_filename.endswith('api/second_label.py'):
                    ours += 1
                    self.assertNotIn('CANARY', str(SafeExceptionReporterFilter().get_traceback_frame_variables(request, trace.tb_frame)))
                trace = trace.tb_next
            self.assertEqual(ours, 2)


class SwitchTests(ShownTests, TestCase):
    ID = 'option:autofill.second_label'

    def test_the_personal_switch_is_there_where_a_field_suggests(self):
        self.turn_on({'document_files_app.ware': {'name': 'suggest'}})
        self.assertIn(self.ID, visible_units(self.request('en')))
        with mock.patch('dlux.second_labels.site_languages', return_value={'en': {'name': 'English', 'dir': 'ltr'}}):
            self.assertNotIn(self.ID, visible_units(self.request('en')))
        self.turn_on({'document_files_app.ware': {'name': 'hand'}})
        self.assertNotIn(self.ID, visible_units(self.request('en')))

    def test_it_is_kept_as_yes_or_no(self):
        self.client.force_login(self.admin)
        for given, kept in (('off', False), ('on', True)):
            self.client.post(reverse('update_preferences'), {'second_label_suggestions': given})
            self.assertIs(type(self.admin.profile)._default_manager.get(user=self.admin).preferences['second_label_suggestions'], kept)
