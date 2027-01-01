"""Second labels that DjangoLux adds by itself: at a save, for the records that are there, and from the site's own words."""
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.db import DatabaseError, connection, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from dlux import automatic_labels, background_jobs, second_labels
from dlux.api.second_label import suggestion
from dlux.models import ActivityLog, SecondLabel, SystemSettings
from dlux.second_labels import hand_over, write
from dlux.system.table_columns import MAX_LABEL_WORDS, normalize_tables_config
from dlux.tests.document_files_app.models import Imprint, LentVolume, Paper, Press, Volume, Ware
from dlux.tests.test_second_label_suggestions import ProjectLists
from dlux.tests.test_second_labels import SecondLabelTests
from dlux.translations import get_strings
from dlux.translations.words import sure_texts
from dlux.utils.config import clear_system_config_cache
from dlux.utils.download_words import table_changes

WARE, VOLUME, PRESS = 'document_files_app.ware', 'document_files_app.volume', 'document_files_app.press'
WORDS = 'en\tar\nLamp\tمصباح\nHead Office\tالمقر الرئيسي'


def words(*pairs, codes=('en', 'ar')):
    return '\n'.join('\t'.join(line) for line in (codes, *pairs))


class AutomaticTests(SecondLabelTests):
    def setUp(self):
        super().setUp()
        self.turn_on({WARE: {'name': 'auto'}, VOLUME: {'title': 'hand'}, PRESS: {'name': 'auto'},
                      'document_files_app.lentvolume': {'name': 'auto'}, 'document_files_app.paper': {'title': 'auto'}}, WORDS)

    def turn_on(self, entries, own=''):
        row = SystemSettings.load()
        row.tables_config = {**row.tables_config, 'label_words': own}
        row.save()
        super().turn_on(entries)

    def ware(self, name='Lamp', **values):
        return Ware.objects.create(name=name, **values)

    def row(self, record, language='ar'):
        return SecondLabel.objects.filter(object_id=str(record.pk), language=language).values_list('text', 'by_person', 'outdated').first()


class SureTests(ProjectLists, SimpleTestCase):
    languages = ['en', 'ar', 'fr']

    def test_only_one_answer_from_the_language_it_is_in(self):
        self.assertEqual(sure_texts('Active', ['en', 'ar']), ('en', {'ar': 'نشط'}))
        self.assertEqual(sure_texts('  NUSHOT ', ['en', 'ar']), ('', {}))
        own = words(('Chair', 'كرسي', 'Chaise'), ('Flesh', 'لحم', 'Chair'), codes=('en', 'ar', 'fr'))
        self.assertEqual(sure_texts('Chaise', self.languages, own=own), ('fr', {'en': 'Chair', 'ar': 'كرسي'}))
        self.assertEqual(sure_texts('Chair', self.languages, own=own), ('en', {}), 'English or French, and not the same in Arabic')
        self.assertEqual(sure_texts('كرسي', self.languages, own=own, sources=['ar']), ('ar', {'en': 'Chair', 'fr': 'Chaise'}))
        self.assertEqual(sure_texts('Chaise', self.languages, own=own, sources=['en', 'fr']), ('fr', {'ar': 'كرسي'}), 'none in a language that it may be in')
        self.assertEqual(sure_texts('Date', self.languages, own=words(('Date', 'التاريخ', 'Date'), codes=self.languages)), ('en', {'ar': 'التاريخ'}))

    def test_letters_that_tell_the_language_leave_no_doubt(self):
        own = words(('Visa', 'فيزا'), ('Card', 'Visa'))
        self.assertEqual(sure_texts('Visa', ['en', 'ar'], own=own)[1], {})
        self.assertEqual(sure_texts('Visa', ['en', 'ar'], own=own, sources=['en'])[1], {'ar': 'فيزا'})

    def test_the_words_of_the_site_come_before_the_lists(self):
        self.assertEqual(sure_texts('Active', ['en', 'ar'], own=words(('Active', 'فعّال')))[1], {'ar': 'فعّال'})
        self.assertEqual(sure_texts('Active', ['en', 'ar'], own=words(('Active', 'فعّال'), ('Active', 'شغّال')))[1], {}, 'two answers are none')
        self.assertEqual(sure_texts('Active', ['en', 'ar'], lists=[], own=words(('Lamp', 'مصباح')))[1], {})

    def test_what_is_stored_of_them(self):
        def kept(raw):
            return normalize_tables_config({'label_words': raw})['label_words']

        self.assertEqual(kept(' en \tar\n Head   Office\tالمقر \n\nAlone\t\nHead Office\tالمقر'), 'en\tar\nHead Office\tالمقر')
        self.assertEqual(kept('en\tar\nLamp\tمصباح\textra'), 'en\tar\nLamp\tمصباح')
        for bad in (None, {}, '', 'en\tar', 'en\ten\nA\tB', '<b>\tar\nA\tB', ['en']):
            self.assertEqual(kept(bad), '', bad)
        many = kept(words(*((f'Word {at}', f'كلمة {at}') for at in range(MAX_LABEL_WORDS + 5))))
        self.assertEqual(len(many.split('\n')), MAX_LABEL_WORDS + 1)
        self.assertEqual(kept(many), many)
        self.assertEqual(len(kept(words(('x' * 300, 'ب'))).split('\n')[1].split('\t')[0]), 200)


class SavedTests(AutomaticTests, TestCase):
    def test_a_known_text_is_added_with_the_record_and_goes_by_its_original(self):
        ware = self.ware()
        self.assertEqual(self.row(ware), ('مصباح', False, False))
        ware.name = 'Head office'
        ware.save()
        self.assertEqual(self.row(ware), ('المقر الرئيسي', False, False))
        ware.name = 'Nobody knows'
        ware.save()
        self.assertIsNone(self.row(ware))
        ware.name = 'المقر الرئيسى'
        ware.save()
        self.assertEqual([self.row(ware), self.row(ware, 'en')], [None, ('Head Office', False, False)])

    def test_a_person_wins_an_emptied_text_included(self):
        ware = self.ware()
        write(ware, 'name', 'ar', 'قنديل')
        ware.save()
        self.assertEqual(self.row(ware), ('قنديل', True, False))
        for name in ('Nobody knows', 'Head Office'):
            ware.name = name
            ware.save()
            self.assertEqual(self.row(ware), ('قنديل', True, True), 'kept, and out of date')
        ware.name = 'Lamp'
        hand_over(ware, 'name', 'ar', '')
        ware.save()
        ware.save()
        self.assertEqual(self.row(ware), ('', True, False))
        given = Ware(name='Lamp')
        hand_over(given, 'name', 'ar', 'سراج')
        given.save()
        self.assertEqual(self.row(given), ('سراج', True, False))

    def test_a_person_who_was_there_meanwhile_keeps_the_row(self):
        ware = self.ware()
        ware.name, real = 'Head Office', automatic_labels.digest

        def slow(original):
            SecondLabel.objects.update(text='قنديل', by_person=True)
            return real(original)

        with mock.patch.object(automatic_labels, 'digest', slow):
            ware.save()
        self.assertEqual(self.row(ware)[:2], ('قنديل', True))

        def slower(original):
            write(Ware.objects.latest('pk'), 'name', 'ar', 'سراج')
            return real(original)

        with mock.patch.object(automatic_labels, 'digest', slower):
            other = self.ware()
        self.assertEqual(self.row(other)[:2], ('سراج', True))

    def test_a_word_that_changed_reaches_the_record_with_its_next_save_and_one_that_went_leaves_it(self):
        ware = self.ware()
        self.turn_on({WARE: {'name': 'auto'}}, words(('Lamp', 'قنديل')))
        ware.save()
        self.assertEqual(self.row(ware)[0], 'قنديل')
        self.turn_on({WARE: {'name': 'auto'}})
        ware.save()
        self.assertEqual(self.row(ware)[0], 'قنديل')

    def test_every_way_of_saving_but_a_fixture_and_only_with_the_field(self):
        with CaptureQueriesContext(connection) as queries:
            self.ware('Nobody knows')
        self.assertFalse([one for one in queries if 'secondlabel' in one['sql']], 'an unknown one costs no question')
        ware = self.ware()
        SecondLabel.objects.all().delete()
        ware.save(update_fields=['price'])
        self.assertIsNone(self.row(ware))
        next(serializers.deserialize('json', serializers.serialize('json', [ware]))).save()
        self.assertIsNone(self.row(ware))
        ware.save(update_fields=['name'])
        self.assertEqual(self.row(ware)[0], 'مصباح')
        with CaptureQueriesContext(connection) as queries:
            ware.save()
        self.assertEqual(len([one for one in queries if 'secondlabel' in one['sql']]), 1, 'and one is enough where nothing changes')

    def test_an_import_reads_the_setting_once_and_not_for_each_record(self):
        self.ware()
        with CaptureQueriesContext(connection) as queries:
            for _ in range(5):
                self.ware('Nobody knows')
        self.assertFalse([one for one in queries if 'dlux_systemsettings' in one['sql'] or 'dlux_managedasset' in one['sql']])

    def test_a_field_of_a_parent_table_and_a_key_that_is_no_number(self):
        imprint = Imprint.objects.create(name='Lamp', motto='Lamp')
        self.assertEqual(self.rows(object_id=str(imprint.press_ptr_id)), ['مصباح'])
        lent = LentVolume.objects.create(name='Lamp')
        self.assertEqual(self.text(lent), 'مصباح')

    def test_other_choices_add_nothing_and_automatic_texts_stay(self):
        self.assertIsNone(self.row(Volume.objects.create(title='Lamp')))
        ware = self.ware()
        self.turn_on({WARE: {'name': 'hand'}}, WORDS)
        ware.save()
        self.assertEqual(self.text(ware), 'مصباح')
        ware.name = 'Head Office'
        ware.save()
        self.assertEqual(self.row(ware), ('مصباح', False, True))

    def test_an_original_without_a_letter_has_none_whatever_the_words_say(self):
        self.turn_on({WARE: {'name': 'auto'}}, words(('Lamp', 'مصباح'), ('2024', 'عام ألفين وأربعة وعشرين'), ('24/7', 'على مدار الساعة')))
        self.ware('2024')
        ware = self.ware()
        ware.name = '24/7'
        ware.save()
        self.assertEqual(self.rows(), [], 'the automatic one went with its original')

    def test_a_fault_of_automatic_loses_no_text_of_a_person(self):
        ware = Ware(name='Lamp')
        hand_over(ware, 'name', 'ar', 'قنديل')
        with mock.patch.object(automatic_labels, '_renew', side_effect=ValueError), self.assertLogs('dlux', 'ERROR'), \
                mock.patch.object(second_labels, '_tell_not_stored') as told:
            ware.save()
        self.assertEqual(self.row(ware), ('قنديل', True, False))
        told.assert_not_called()

    def test_a_fault_stops_no_save_and_troubles_nobody(self):
        with mock.patch.object(automatic_labels, '_renew', side_effect=DatabaseError), self.assertLogs('dlux', 'ERROR'), \
                mock.patch.object(second_labels, '_tell_not_stored') as told:
            ware = self.ware()
        self.assertTrue(Ware.objects.filter(pk=ware.pk).exists())
        told.assert_not_called()


class FillTests(AutomaticTests, TestCase):
    def setUp(self):
        super().setUp()
        Ware.objects.bulk_create([Ware(name=name) for name in ('Lamp', 'lamp', 'Head Office', 'Rope', 'Rope', 'Nail', '4471')])
        self.wares = {ware.name: ware for ware in Ware.objects.order_by('pk')}
        self.client.force_login(self.admin)

    def ask(self, do, model=WARE, field='name', status=200):
        response = self.client.post(reverse('automatic_labels'), {'do': do, 'model': model, 'field': field})
        self.assertEqual(response.status_code, status)
        return response.json()

    def test_the_preview_says_what_filling_then_does(self):
        write(self.wares['Head Office'], 'name', 'ar', 'الإدارة')
        found = self.ask('preview')
        self.assertEqual({name: found[name] for name in ('records', 'changed', 'person', 'there', 'unknown', 'more')},
                         {'records': 6, 'changed': 2, 'person': 1, 'there': 0, 'unknown': 3, 'more': False})
        self.assertEqual(dict(found['examples']), {'Lamp': 'مصباح', 'lamp': 'مصباح'})
        self.assertEqual(found['texts'], [['Rope', 2, 'en'], ['Nail', 1, 'en']])
        self.assertEqual(self.rows(), ['الإدارة'], 'nothing is written')
        self.assertEqual(self.ask('fill'), {'success': True, 'count': 2, 'numbers': {'people': 1, 'automatic': 2, 'outdated': 0}})
        self.assertEqual(sorted(self.rows()), sorted(['الإدارة', 'مصباح', 'مصباح']))
        self.assertEqual({name: self.ask('preview')[name] for name in ('changed', 'person', 'there')}, {'changed': 0, 'person': 1, 'there': 2})
        self.assertEqual(self.ask('fill')['count'], 0)

    def test_the_preview_names_no_text_that_is_kept_from_who_asks(self):
        rows = [lambda rows, user: rows.exclude(name__in=('Lamp', 'Rope')) if rows.model is Ware else rows]
        with mock.patch('dlux.access._MODAL_QUERYSET_FILTERS', rows):
            found = self.ask('preview')
        self.assertEqual((found['records'], found['changed'], found['unknown']), (6, 3, 3), 'the numbers count all')
        self.assertEqual((sorted(dict(found['examples'])), found['texts']), (['Head Office', 'lamp'], [['Nail', 1, 'en']]))
        for do in ('preview', 'fill', 'take'):
            with mock.patch('dlux.api.automatic_labels.hidden_fields', return_value=frozenset({'name'})):
                self.assertEqual(self.ask(do, status=400), {'success': False})

    def test_taking_many_away_asks_the_log_nothing_for_each(self):
        kind = ContentType.objects.get_for_model(Ware)
        SecondLabel.objects.bulk_create([
            SecondLabel(content_type=kind, object_id=str(10000 + number), field_name='name', language='ar', text='مصباح',
                        original_digest='1:x', by_person=False) for number in range(300)])
        write(self.wares['Rope'], 'name', 'ar', 'حبل')
        with mock.patch('dlux.signals.get_active_log_config') as asked, CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.ask('take')['count'], 300)
        self.assertLess(asked.call_count, 10)
        self.assertEqual(sum('DELETE' in query['sql'] for query in queries), 1)
        self.assertEqual(self.rows(), ['حبل'])
        self.assertEqual(ActivityLog.objects.filter(action='SECOND_LABELS_TAKEN').count(), 1)
        self.assertEqual(SecondLabel._meta.related_objects, (), 'what hangs on a text has to go with it')

    def test_what_is_out_of_date_is_made_anew(self):
        lamp = self.wares['Lamp']
        write(lamp, 'name', 'ar', 'قديم', by_person=False)
        Ware.objects.filter(pk=lamp.pk).update(name='Head Office')
        self.ask('fill')
        self.assertEqual(self.row(lamp), ('المقر الرئيسي', False, False))
        Ware.objects.filter(pk=lamp.pk).update(name='Rope')
        self.ask('fill')
        self.assertIsNone(self.row(lamp))

    def test_all_pages_of_records_the_trash_and_a_limit_for_the_preview(self):
        paper = Paper.objects.create(title='Lamp', scope=None)
        SecondLabel.objects.all().delete()
        Paper.objects.filter(pk=paper.pk).delete()
        with mock.patch.object(automatic_labels, '_KEYS_AT_ONCE', 2), mock.patch.object(automatic_labels, 'MOST_LOOKED_AT', 4):
            found = self.ask('preview')
            self.assertEqual((found['records'], found['more']), (4, True))
            self.assertEqual(self.ask('fill')['count'], 3)
            self.assertEqual(self.ask('fill', 'document_files_app.paper', 'title')['count'], 1)

    def test_who_saves_while_it_works_gets_the_text_for_the_new_original(self):
        real = automatic_labels._renew
        for name, text in (('Head Office', 'المقر الرئيسي'), ('Rope', None), ('4471', None)):
            for there in (True, False):
                with self.subTest(name=name, there=there):
                    lamp = self.wares['Lamp']
                    Ware.objects.filter(pk=lamp.pk).update(name='Lamp')
                    SecondLabel.objects.all().delete()
                    if there:
                        write(lamp, 'name', 'ar', 'قديم', by_person=False)
                    saves = [name]

                    def renew(*args, **options):
                        if saves:  # After the originals were read, and before their texts are.
                            changed = Ware.objects.get(pk=lamp.pk)
                            changed.name = saves.pop()
                            changed.save()
                        return real(*args, **options)

                    with mock.patch.object(automatic_labels, '_renew', renew):
                        self.ask('fill')
                    self.assertEqual(self.row(lamp), text and (text, False, False))

    def test_taking_away_leaves_those_of_people(self):
        self.ask('fill')
        write(self.wares['Lamp'], 'name', 'ar', 'قنديل')
        self.assertEqual(self.ask('take')['count'], 2)
        self.assertEqual(self.rows(), ['قنديل'])

    def test_each_is_logged_once_under_its_field(self):
        ActivityLog.objects.all().delete()
        self.ask('preview')
        self.ask('fill')
        self.ask('fill')
        self.ask('take')
        logged = list(ActivityLog.objects.order_by('pk').values_list('action', 'model_key', 'details'))
        self.assertEqual(logged, [('SECOND_LABELS_FILLED', WARE, {'name': 3}), ('SECOND_LABELS_TAKEN', WARE, {'name': 3})])
        for language in ('en', 'ar'):
            for action, _key, _details in logged:
                self.assertIn(f'action_{action.lower()}', get_strings(language))

    def test_who_and_what(self):
        for given in ({'model': 'nothing.here'}, {'field': 'gone'}, {'do': 'else'}, {'model': 'document_files_app.imprint'}):
            self.ask(**{'do': 'fill', 'status': 400, **given})
        self.ask('preview', VOLUME, 'title', status=400)  # Not on Automatic.
        self.assertEqual(self.ask('fill', VOLUME, 'title')['count'], 0)
        self.admin.is_superuser = False
        self.admin.is_staff = True
        self.admin.save()
        for do in ('preview', 'fill', 'take'):
            self.ask(do, status=403)
        self.assertEqual(self.client.get(reverse('automatic_labels')).status_code, 405)

    def test_a_worker_does_it_where_one_is_alive(self):
        with mock.patch.object(background_jobs, 'worker_available', return_value=True):
            answer = self.ask('fill', status=202)
        self.assertEqual(self.rows(), [])
        job = background_jobs._job_model().objects.get(token=answer['token'])
        background_jobs.run_job(job.pk)
        self.assertEqual(self.client.get(answer['status_url']).json()['result'], {'count': 3, 'numbers': {'people': 0, 'automatic': 3, 'outdated': 0}})
        self.assertEqual(ActivityLog.objects.filter(action='SECOND_LABELS_FILLED').values_list('created_by', flat=True).get(), self.admin.pk)

    def test_only_who_started_it_and_still_may_hears_of_the_work_and_has_it_done(self):
        with mock.patch.object(background_jobs, 'worker_available', return_value=True):
            answer = self.ask('fill', status=202)
        self.assertEqual(self.client.get(answer['status_url']).status_code, 200)
        self.client.force_login(type(self.admin).objects.create_superuser('other', password='pw'))
        self.assertEqual(self.client.get(answer['status_url']).status_code, 404)
        self.client.force_login(self.admin)
        type(self.admin).objects.filter(pk=self.admin.pk).update(is_superuser=False, is_staff=True)
        self.assertEqual(self.client.get(answer['status_url']).status_code, 404)
        with self.assertLogs('dlux', 'ERROR'):
            job = background_jobs.run_job(background_jobs._job_model().objects.get(token=answer['token']).pk)
        self.assertEqual((job.status, self.rows()), ('failed', []))

    def test_many_records_cost_few_queries(self):
        Ware.objects.bulk_create([Ware(name='Lamp') for _ in range(1200)])
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(self.ask('fill')['count'], 1203)
        # Django before 6 writes fewer rows at a time to SQLite.
        self.assertLess(len(queries), 80)


class OwnWordsTests(AutomaticTests, TestCase):
    def test_suggestions_ask_them_too(self):
        self.turn_on({WARE: {'name': 'suggest'}}, WORDS)
        self.assertEqual(suggestion(self.admin, Ware, 'name', 'ar', 'head office'), 'المقر الرئيسي')

    def test_the_log_says_what_came_and_went(self):
        old, new = ({'label_words': words(*pairs)} for pairs in ([('Lamp', 'مصباح'), ('Rope', 'حبل')], [('Lamp', 'مصباح'), ('Nail', 'مسمار')]))
        lines, *rest = table_changes(old, new, get_strings('en'))
        self.assertEqual(lines, [("The site's own words", 'Rope = حبل', 'Nail = مسمار')])
        self.assertEqual(rest, [{}, {}])
        self.assertEqual(table_changes(old, old, get_strings('en'))[0], [])

    def test_an_earlier_release_that_drops_them_does_not_lose_them(self):
        row = SystemSettings.objects.get(pk=1)
        self.assertEqual(row.tables_kept['label_words'], WORDS)
        SystemSettings.objects.filter(pk=1).update(tables_config={'columns': {}})
        clear_system_config_cache()
        self.assertEqual(SystemSettings.objects.get(pk=1).tables_config['label_words'], WORDS)


class TwoWritersTests(AutomaticTests, TransactionTestCase):
    def test_a_save_that_was_rolled_back_leaves_no_text(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.ware()
            raise RuntimeError
        self.assertEqual(self.rows(), [])
