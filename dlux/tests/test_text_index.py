"""The search index over the texts of files: it finds what a search without it finds, and the worker keeps it."""
import random
import threading
import time
from io import StringIO
from itertools import combinations, product
from types import SimpleNamespace
from unittest import mock, skipUnless

from dlux.tests.harness import expect_logs, setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.management import call_command
from django.db import DatabaseError, connection, connections, transaction
from django.db.models import F, Q
from django.test import RequestFactory, SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext, override_settings

from dlux import doctor, ocr, second_labels
from dlux.backup import restore
from dlux.files.registry import register_document_file, unregister_document_file
from dlux.jobs import file_text_index
from dlux.middleware import _thread_locals
from dlux.models import FileText, SecondLabel, SystemSettings
from dlux.ocr import service
from dlux.search import _data_by_words
from dlux.second_labels import write
from dlux.text_index import files as text_index, labels
from dlux.tests.document_files_app.models import Paper, Press, Volume
from dlux.tests.test_word_search import PaperFilter
from dlux.utils import arabic_search_q
from dlux.utils.arabic import TRANSLATED, normalize_arabic
from dlux.utils.config import clear_system_config_cache
from dlux.utils.word_search import asked_words, split_words, still_possible, with_near

on_postgresql = skipUnless(connection.vendor == 'postgresql', 'only PostgreSQL has the index')

LETTERS = 'ابتجدرسعقغكلمنهويأإآةىئؤیک0٣۳7'
AWKWARD = LETTERS + 'ًٍَُِّْـءٰ' + 'abIiİıſςΣσßK%_\\[](){}.*+?^$|-/"\'\n'


class FoldingTests(SimpleTestCase):
    def test_sql_folds_as_python_does(self):
        table = {ord(char): (TRANSLATED[1][at] if at < len(TRANSLATED[1]) else None) for at, char in enumerate(TRANSLATED[0])}
        for char in map(chr, range(0x600, 0x700)):
            self.assertEqual(char.translate(table), normalize_arabic(char), hex(ord(char)))

    def test_what_the_words_leave_possible(self):
        def possible(text, *found):
            return still_possible([one and set(one) for one in found], split_words(text))

        # Two words: a record has to hold both.
        self.assertEqual(possible('north quay', 'abc', None), set('abc'))
        self.assertEqual(possible('north quay', 'abc', 'bcd'), set('bc'))
        # From three on it may miss one, so the first says nothing.
        self.assertIsNone(possible('north quay lease', None, 'abc', None))
        self.assertEqual(possible('north quay lease', 'ab', None, 'bc'), set('abc'))
        self.assertEqual(possible('north quay lease harbour', 'ab', 'bc', 'be', None), set('b'))
        # A little word may not be missing.
        self.assertEqual(possible('north quay lease b', None, None, None, 'az'), set('az'))


class Texts:
    """Papers with the text of a file each."""

    def set_up_texts(self):
        cache.clear()
        self.addCleanup(cache.clear)
        for model, field in ((Paper, 'pdf_file'), (Paper, 'attachment'), (Volume, 'scan')):
            register_document_file(model, field)
            self.addCleanup(unregister_document_file, model, field)
        config = mock.patch('dlux.ocr.config', return_value={**ocr.DEFAULTS, 'enabled': True, 'search': True})
        config.start()
        self.addCleanup(config.stop)
        config = mock.patch('dlux.ocr.service.config', return_value={**ocr.DEFAULTS, 'enabled': True, 'search': True})
        config.start()
        self.addCleanup(config.stop)
        enough = mock.patch.object(text_index, 'FROM_TEXTS', 3)
        enough.start()
        self.addCleanup(enough.stop)

    def paper(self, text, title='', record=None, **values):
        record = record or Paper.objects.create(title=title)
        FileText.objects.create(**{
            'content_type': ContentType.objects.get_for_model(record), 'object_id': record.pk, 'field_name': 'pdf_file',
            'file_name': 'a.pdf', 'file_sha256': f'{FileText.all_objects.count():064d}', 'status': 'done', 'text': text, **values})
        return record


class WithoutPostgreSQLTests(Texts, TestCase):
    @skipUnless(connection.vendor != 'postgresql', 'the other databases')
    def test_nothing_happens(self):
        self.set_up_texts()
        paper = self.paper('north harbour')
        self.assertEqual((file_text_index.call(), text_index.state()), ('unsupported', 'unsupported'))
        text_index.drop('default')
        self.assertFalse(text_index.drop_unusable('default'))
        self.assertIsNone(text_index.texts_holding(['harbour'], 'default'))
        self.assertEqual(list(Paper.objects.filter(arabic_search_q('harbour', ['title'], model=Paper))), [paper])
        self.assertEqual(doctor._check_file_text_index(None).status, doctor.SKIPPED)


class IndexTestCase(Texts, TransactionTestCase):
    def setUp(self):
        self.set_up_texts()
        ContentType.objects.clear_cache()
        self.addCleanup(text_index.drop, 'default')
        self.addCleanup(self.sql, 'DROP EXTENSION IF EXISTS pg_trgm CASCADE')

    def sql(self, statement, params=None):
        with connection.cursor() as cursor:
            cursor.execute(statement, params)
            return cursor.fetchall() if cursor.description else None

    def indexes(self):
        return {name: valid for name, valid in self.sql(
            "SELECT i.relname, x.indisvalid FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE i.relname LIKE 'dlux_file_text_search%%'")}

    def build(self):
        self.assertEqual(text_index.keep(), 'ready')
        self.assertEqual(self.indexes(), {text_index.NAME: True})

    def compared(self, answer):
        """``answer()`` with the index and without one, and what the index was asked."""
        with CaptureQueriesContext(connection) as asked:
            with_it = answer()
        with mock.patch.object(text_index, 'texts_holding', return_value=None):
            without = answer()
        self.assertEqual(with_it, without)
        return with_it, [one['sql'] for one in asked.captured_queries]

    def many(self):
        """Every mixture of six words, some only in the title, and words that nearly all texts hold."""
        words = ('lease', 'harbour', 'الميناء', 'قرار', 'bridge', '١١٢')
        for held in product((0, 1), repeat=6):
            title = 'bridge deed' if held[4] else 'quay'
            text = ' '.join(word for word, there in zip(words, held) if there and word != 'bridge')
            if sum(held) < 3 or held[0] and held[2]:
                self.paper(f'{text} في رقم سنة {"مبنى" if held[1] else ""}', title)
        for number in range(200):
            self.paper(f'في رقم سنة {number}', 'فهرس')
        self.build()
        self.sql('ANALYZE dlux_filetext')
        # More records than are read by themselves in any case.
        few = mock.patch.object(service, 'FEW_RECORDS', 0)
        few.start()
        self.addCleanup(few.stop)

    def groups(self, text, cls=PaperFilter, rows=None, **data):
        request = RequestFactory().get('/')
        rows = Paper.objects.all() if rows is None else rows
        rows = with_near(cls({'keyword': text, **data}, queryset=rows, request=request).qs)
        return {row.pk: getattr(row, 'dlux_near', 0) for row in rows}


@on_postgresql
class TextIndexTests(IndexTestCase):
    # What is found
    #################################################################
    def test_the_same_texts_as_the_pattern_finds(self):
        chance = random.Random(11)
        texts = [''.join(chance.choices(AWKWARD + ' ' * 9, k=60)) for _text in range(120)]
        texts += ['قَرَارٌ رقم ١٢٣/٢٠٢٤ في المبـــنى', 'إقامة الأيام', 'اقامه الايام', 'KILO kilo ſign ςigma', '', 'ء ء ء', 'رقم123']
        for text in texts:
            self.paper(text)
        self.build()
        terms = ['قرار', 'قـرار', '123/2024', '٢٠٢٤ في', 'المبنى', 'أقامه', 'رقم 12', 'م 1', 'kilo', 'sign', 'sigma', 'ıgn', 'ء', '%', '\\']
        for _term in range(300):
            text = chance.choice(texts[:120])
            start, length = chance.randrange(55), chance.randint(1, 9)
            term = text[start:start + length]
            terms.append(chance.choice((term, term.upper(), term.lower(), term.replace('ا', 'أ').replace('ي', 'ی'))))
        helped = 0
        for term in terms:
            if arabic_search_q(term, ['title']):
                known = text_index.texts_holding([term], 'default')
                helped += known[1][term] is not None
                self.compared(lambda term=term: set(Paper.objects.filter(service.search_q(Paper, term)).values_list('pk', flat=True)))
        self.assertGreater(helped, 100)

    def test_letters_whose_cases_do_not_match_are_asked_without_the_index(self):
        paper = self.paper('THE SIGN OF THE QUAY')
        for number in range(6):
            self.paper(f'other {number}')
        self.build()
        self.assertEqual(text_index.texts_holding(['sıgn', 'sign'], 'default')[1],
                         {'sıgn': None, 'sign': [FileText.objects.get(object_id=paper.pk).pk]})

    def test_the_question_uses_the_index(self):
        for number in range(6):
            self.paper(f'harbour {number}')
        self.build()
        with CaptureQueriesContext(connection) as asked:
            text_index.texts_holding(['harbour 2'], 'default')
        question, = (one['sql'] for one in asked.captured_queries if '@>' in one['sql'])
        with transaction.atomic():
            self.sql('SET LOCAL enable_seqscan = off')
            for other in FileText._meta.indexes:
                self.sql(f'DROP INDEX {other.name}')
            plan = '\n'.join(row[0] for row in self.sql('EXPLAIN ' + question.replace('%', '%%')))
            transaction.set_rollback(True)
        self.assertIn(f'Bitmap Index Scan on {text_index.NAME}', plan)
        self.assertEqual(self.sql('SHOW enable_seqscan'), [('on',)])

    def plan(self, term):
        """How PostgreSQL answers the question for ``term``, with the settings that it is asked with."""
        with CaptureQueriesContext(connection) as asked:
            text_index.texts_holding([term], 'default')
        settings, question = (one['sql'].replace('%', '%%') for one in asked.captured_queries if 'show_trgm' in one['sql'])
        with transaction.atomic():
            self.sql(settings)
            plan = '\n'.join(row[0] for row in self.sql(f'EXPLAIN {question}'))
            transaction.set_rollback(True)
        return plan

    def test_no_other_way_is_taken_that_makes_the_trigrams_of_every_text(self):
        """Few and short texts are read faster than an index is asked, and many letters make this index look dear."""
        for number in range(6):
            self.paper(f'harbour {number}')
        self.build()
        self.assertNotIn('Seq Scan', self.plan('harbour'))
        text_index.drop('default')
        for number in range(300):
            self.paper(f'harbour {number}')
        self.build()
        self.assertEqual(self.sql('SELECT attstattarget FROM pg_attribute WHERE attrelid = to_regclass(%s)', [text_index.NAME]), [(0,)])
        for term in ('harbour', 'harbour 2', 'the quick brown fox jumps over a lazy dog and swims to its harbour ' * 3):
            with self.subTest(term=term):
                plan = self.plan(term)
                self.assertIn(f'Bitmap Index Scan on {text_index.NAME}', plan)
                self.assertNotIn('dlux_file_text_status_idx', plan)
                self.assertNotIn('Seq Scan', plan)

    def test_counts_from_before_the_texts_were_read(self):
        self.addCleanup(self.sql, 'ALTER TABLE dlux_filetext RESET (autovacuum_enabled)')
        self.sql('ALTER TABLE dlux_filetext SET (autovacuum_enabled = false)')
        self.paper('waits', status='pending')
        self.sql('ANALYZE dlux_filetext')
        for number in range(300):
            self.paper(f'harbour {number}')
        self.build()
        self.assertIn(f'Bitmap Index Scan on {text_index.NAME}', self.plan('harbour 2'))

    def test_a_question_that_takes_too_long_is_given_up(self):
        paper = self.paper('north harbour')
        for number in range(6):
            self.paper(f'nothing {number}')
        self.build()
        slow = "(SELECT ARRAY['x'] || show_trgm(pg_sleep(3)::text))"
        started = time.monotonic()
        with (mock.patch.object(text_index, 'PATIENCE', 50), mock.patch.object(text_index, 'TRIGRAMS', slow),
              self.assertLogs('dlux', 'WARNING')):
            self.assertEqual(self.groups('harbour'), {paper.pk: 0})
        self.assertLess(time.monotonic() - started, 2)
        with transaction.atomic():
            self.sql("SET LOCAL statement_timeout = '90s'")
            text_index.texts_holding(['harbour'], 'default')
            self.assertEqual(self.sql('SHOW statement_timeout'), [('90s',)])

    def test_the_settings_of_the_question_end_with_it(self):
        for number in range(6):
            self.paper(f'harbour {number}')
        self.build()
        with transaction.atomic():
            text_index.texts_holding(['harbour'], 'default')
            self.assertEqual(self.sql('SHOW enable_seqscan') + self.sql('SHOW work_mem'), [('on',), ('4MB',)])

    def test_common_and_short_terms_read_all_texts(self):
        rare = self.paper('harbour of the north, page 12')
        for number in range(9):
            self.paper(f'the page {number}')
        self.build()
        with mock.patch.object(text_index, 'FROM_TEXTS', 10):
            texts, named = text_index.texts_holding(['harbour', 'page', 'of', 'ءءء', 'page 12', 'quay'], 'default')
        self.assertEqual(texts, 10)
        self.assertEqual({term: ids and len(ids) for term, ids in named.items()},
                         {'harbour': 1, 'page': None, 'of': None, 'ءءء': None, 'page 12': 1, 'quay': []})
        for term in ('harbour', 'page', 'of', 'page 12', 'quay'):
            self.compared(lambda term=term: set(Paper.objects.filter(service.search_q(Paper, term)).values_list('pk', flat=True)))
        self.assertEqual(set(Paper.objects.filter(service.search_q(Paper, 'page 12'))), {rare})

    def test_only_the_current_texts_of_the_model_and_its_shown_files(self):
        wanted = self.paper('north harbour')
        self.paper('north harbour', record=Volume.objects.create(title='Deed'), field_name='scan')
        self.paper('harbour once', is_current=False)
        self.paper('harbour failed', status='failed')
        FileText.objects.filter(pk=FileText.objects.get(object_id=self.paper('harbour deleted').pk).pk).update(deleted_at='2024-01-01T00:00Z')
        second = self.paper('harbour master', field_name='attachment')
        for number in range(6):
            self.paper(f'nothing {number}')
        self.build()

        def found(model=Paper):
            return set(model.objects.filter(arabic_search_q('harbour', ['title'], model=model)).values_list('pk', flat=True))

        self.assertEqual(self.compared(found)[0], {wanted.pk, second.pk})
        self.assertEqual(len(self.compared(lambda: found(Volume))[0]), 1)
        with mock.patch.object(service, '_searched_fields', return_value=['attachment']):
            self.assertEqual(self.compared(found)[0], {second.pk})

    # A list
    #################################################################
    def test_the_same_groups_of_a_list(self):
        self.many()
        for text, names in {
            'lease harbour': True, 'lease الميناء': True, 'lease harbour قرار': True, 'bridge lease harbour': True,
            'lease في رقم': False, 'رقم سنة في': False, 'lease harbour رقم': True, 'lease ميناء رقم سنة bridge': True,
            'lease harbour قرار 112 bridge': True, 'رقم سنة': False, 'سنة': False, 'lease': False, 'lease b م': True,
            'nothing lease في': True, '"في رقم" lease harbour': True,
        }.items():
            for few in (service.FEW_TEXTS, 0):
                with self.subTest(text=text, few=few), mock.patch.object(service, 'FEW_TEXTS', few):
                    found, asked = self.compared(lambda: self.groups(text))
                    self.assertTrue(found or 'nothing' in text)
                    readings = [one for one in asked if 't.whole ~*' in one]
                    if names:
                        # No reading goes through all texts.
                        self.assertTrue(all('"id" IN' in one or '"object_id" IN' in one for one in readings), readings)

    def test_common_words_are_read_only_where_the_rare_ones_are(self):
        self.many()
        _found, asked = self.compared(lambda: self.groups('lease harbour رقم سنة'))
        # The index names the texts of the two rare words and of the whole text.
        rare, common = (one for one in asked if 't.whole ~*' in one)
        self.assertEqual((rare.count('t.whole ~*'), common.count('t.whole ~*')), (3, 2))
        self.assertIn('"id" IN', rare)
        self.assertIn('"object_id" IN', common)
        self.assertFalse([one for one in asked if 'EXISTS' in one and '"text"' in one])

    def test_the_whole_text_may_find_what_the_words_do_not(self):
        self.many()

        class Strict(PaperFilter):
            def filter_keyword(self, rows, name, value):
                found = super().filter_keyword(rows, name, value)
                return found if ' ' in value else found.filter(title__startswith='bridge')

        with mock.patch.object(service, 'FEW_TEXTS', 0):
            found, _asked = self.compared(lambda: self.groups('lease harbour', Strict))
        self.assertIn('quay', set(Paper.objects.filter(pk__in=found).values_list('title', flat=True)))

    def mixed(self):
        """120 papers, each with a volume that names its number; all with a chance mixture of rare and common words."""
        chance = random.Random(3)
        words = {'lease': .1, 'harbour': .12, 'رقم': .8, 'سنة': .85}

        def text():
            return ' '.join(word for word, share in words.items() if chance.random() < share)

        for _spare in range(200):
            Volume.objects.create(title='spare')
        for _number in range(120):
            paper = self.paper(text())
            self.paper(text(), record=Volume.objects.create(title='deed', number=paper.pk), field_name='scan')
        self.build()

    def as_from_all_texts(self, text, cls, rows=None):
        """The same records as where each term is asked of all texts by itself. How many"""
        with mock.patch.object(service, '_read_together', return_value=None):
            wanted = self.groups(text, cls, rows)
        self.assertEqual(self.groups(text, cls, rows), wanted)
        return len(wanted)

    def test_a_filter_that_looks_among_what_it_found(self):
        self.mixed()

        class Newest(PaperFilter):
            def filter_keyword(self, rows, name, value):
                found = rows.filter(arabic_search_q(value, ['title'], model=rows.model))
                return rows.filter(pk__in=found.order_by('-pk').values('pk')[:3])

        class Counted(PaperFilter):
            def filter_keyword(self, rows, name, value):
                found = rows.filter(arabic_search_q(value, ['title'], model=rows.model))
                return rows.filter(pk__in=list(found.order_by('-pk').values_list('pk', flat=True)[:3]))

        class AlsoNewest(PaperFilter):
            def filter_keyword(self, rows, name, value):
                q = arabic_search_q(value, ['title'], model=rows.model)
                return rows.filter(q & Q(pk__in=list(rows.filter(q).order_by('-pk').values_list('pk', flat=True)[:3])))

        class Seen(PaperFilter):
            def filter_keyword(self, rows, name, value):
                found = rows.filter(arabic_search_q(value, ['title'], model=rows.model)).order_by('-pk')
                return rows.filter(pk__in=[row.pk for row in found][:3])

        class OnlyNumbers(PaperFilter):
            def filter_keyword(self, rows, name, value):
                return (Newest if value == 'رقم' else PaperFilter).filter_keyword(self, rows, name, value)

        filters = Newest, Counted, AlsoNewest, Seen, OnlyNumbers
        found = 0
        for few in (0, 5000):
            for cls, text in product(filters, ('lease رقم', 'lease harbour رقم سنة', 'رقم سنة', 'رقم')):
                with self.subTest(cls=cls.__name__, text=text, few=few), mock.patch.object(service, 'FEW_RECORDS', few):
                    found += self.as_from_all_texts(text, cls)
        self.assertGreater(found, 30)

    def test_the_texts_of_linked_records(self):
        """Their keys are not those of the list, and what the list may still hold says nothing of them."""
        self.mixed()

        def volumes(value):
            return Volume.objects.filter(arabic_search_q(value, ['title'], model=Volume)).values_list('number', flat=True)

        class Linked(PaperFilter):
            keys = staticmethod(volumes)

            def filter_keyword(self, rows, name, value):
                return rows.filter(arabic_search_q(value, ['title'], model=Paper) | Q(pk__in=self.keys(value)))

        class LinkedKeys(Linked):
            keys = staticmethod(lambda value: list(volumes(value)))

        class Neighbour(PaperFilter):
            """The next paper, which a list may leave out."""
            def filter_keyword(self, rows, name, value):
                q = arabic_search_q(value, ['title'], model=Paper)
                beside = Paper.objects.filter(q).annotate(beside=F('pk') + 1).values('beside')
                return rows.filter(q | Q(pk__in=beside))

        half = Paper.objects.filter(pk__in=list(Paper.objects.order_by('pk').values_list('pk', flat=True))[::2])
        for few, rows, cls, index in ((5000, None, Linked, True), (0, None, LinkedKeys, True), (5000, half, Neighbour, True),
                                      (5000, None, LinkedKeys, False), (5000, half, Neighbour, False)):
            if not index:
                text_index.drop('default')
            for text in ('lease رقم', 'lease harbour رقم سنة', 'رقم'):
                with (self.subTest(cls=cls.__name__, few=few, text=text, index=index),
                      mock.patch.object(service, 'FEW_RECORDS', few)):
                    self.assertTrue(self.as_from_all_texts(text, cls, rows))

    def test_the_search_at_the_top_reads_common_words_only_where_the_rare_ones_are(self):
        self.many()
        # A link holds the rare word of this one, so its text has to be read for the common ones.
        volume = Volume.objects.create(title='Tides', press=Press.objects.create(name='Zebra lease'))
        self.paper('harbour رقم سنة', record=volume, field_name='scan')
        boss = get_user_model().objects.create_superuser('boss', 'boss@x.com', 'pw12345!')

        def find(text):
            text, words, _limit = asked_words(text, 'words')
            return [[(item['label'], item.get('missing')) for item in one] for one in _data_by_words(boss, text, words, limit=900)]

        with override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.paper', 'document_files_app.volume']):
            for text in ('lease harbour', 'zebra harbour رقم', 'zebra رقم سنة', 'zebra harbour quay رقم', 'lease harbour قرار 112',
                         'رقم سنة في', 'lease في', 'Zebra lease', 'harbour رقم', 'quay رقم سنة 7'):
                with self.subTest(text=text), mock.patch('dlux.search.DATA_LIMIT_PER_MODEL', 400):
                    self.compared(lambda: find(text))
            for text in ('zebra harbour', 'zebra رقم سنة'):
                self.assertEqual(self.compared(lambda: find(text))[0][0], [('Tides', None)], text)
            found, asked = self.compared(lambda: find('zebra harbour رقم سنة'))
        self.assertEqual(found[0], [('Tides', None)])
        self.assertEqual(len([one for one in asked if 'show_trgm' in one and 'INTERSECT' in one]), 1)
        readings = [one for one in asked if 't.whole ~*' in one]
        self.assertTrue(readings and all('"id" IN' in one or '"object_id" IN' in one for one in readings), readings)
        self.paper('سنة في', title='The lease')
        with override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.paper']), mock.patch.object(service, 'FEW_TEXTS', 0):
            _found, asked = self.compared(lambda: find('lease في'))
        # The whole text is read with the second word, in the records of the first.
        self.assertEqual([one.count('t.whole ~*') for one in asked if 't.whole ~*' in one], [1, 2])

    def test_a_filter_that_also_reads_others_keeps_the_short_way(self):
        """A query inside it that has nothing to do with the texts found does not make the others be read."""
        self.many()

        class AlsoListed(PaperFilter):
            def filter_keyword(self, rows, name, value):
                listed = Volume.objects.filter(title__icontains=value).values('number')
                return rows.filter(arabic_search_q(value, ['title'], model=Paper) | Q(pk__in=listed))

        class AlsoLinked(PaperFilter):
            def filter_keyword(self, rows, name, value):
                linked = Volume.objects.filter(arabic_search_q(value, ['title'], model=Volume)).values('number')
                return rows.filter(arabic_search_q(value, ['title'], model=Paper) | Q(pk__in=linked))

        def readings(cls):
            _found, asked = self.compared(lambda: self.groups('lease harbour رقم سنة', cls))
            return ['"object_id" IN' in one for one in asked if 't.whole ~*' in one]

        self.assertEqual(readings(AlsoListed), [False, True])
        # The linked texts are read twice too, all of them for the common words.
        self.assertEqual(sorted(readings(AlsoLinked)), [False, False, False, True])

    def test_an_error_of_the_index_does_not_break_the_page(self):
        paper = self.paper('north harbour')
        for number in range(6):
            self.paper(f'nothing {number}')
        self.build()
        with transaction.atomic(), mock.patch.object(text_index, 'TRIGRAMS', 'gone(text)'), self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.groups('north harbour'), {paper.pk: 0})
            self.assertEqual(set(Paper.objects.filter(service.search_q(Paper, 'harbour'))), {paper})

    # Making it
    #################################################################
    def test_few_texts_need_none(self):
        self.paper('one')
        self.paper('two')
        self.assertEqual((text_index.keep(), self.indexes()), ('small', {}))
        self.assertEqual(self.sql("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'"), [])
        self.paper('three')
        with mock.patch('dlux.ocr.config', return_value={**ocr.DEFAULTS, 'search': False}):
            self.assertEqual((file_text_index.call(), self.indexes()), ('missing', {}))
            self.assertEqual(doctor._check_file_text_index(None).status, doctor.SKIPPED)
        self.assertEqual(doctor._check_file_text_index(None).status, doctor.OK)
        self.assertEqual(file_text_index.call(), 'ready')
        self.assertIn('In place', doctor._check_file_text_index(None).detail)

    def test_no_migration_knows_it(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.build()
        call_command('makemigrations', 'dlux', check=True, dry_run=True, stdout=StringIO())

    def test_a_broken_one_and_one_of_another_version_are_replaced(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.build()
        self.sql('UPDATE pg_index SET indisvalid = false WHERE indexrelid = to_regclass(%s)', [text_index.NAME])
        self.sql('CREATE INDEX dlux_file_text_search_old ON dlux_filetext (object_id)')
        self.assertIsNone(text_index.texts_holding(['two'], 'default'))
        self.build()
        self.assertEqual(len(text_index.texts_holding(['two'], 'default')[1]['two']), 1)

    def test_one_that_is_being_built_is_left_alone(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        with mock.patch.object(text_index, '_indexes', return_value={text_index.NAME: (False, True)}):
            self.assertEqual(text_index.keep(), 'building')
        other = connections.create_connection('default')
        self.addCleanup(other.close)
        with other.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_lock(%s)', [text_index.LOCK])
            self.assertEqual((text_index.keep(), self.indexes()), ('building', {}))
        other.close()
        self.build()

    def test_the_limits_of_the_connection_come_back(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.sql("SET lock_timeout = '7s'")
        self.addCleanup(self.sql, 'RESET lock_timeout')
        self.build()
        self.assertEqual(self.sql('SHOW lock_timeout'), [('7s',)])

    def test_the_lock_ends_with_a_connection_that_cannot_give_it_back(self):
        def broken(cursor, sql, params=None, execute=type(connection.cursor()).execute):
            if 'pg_advisory_unlock' in sql:
                raise DatabaseError('canceled')
            return execute(cursor, sql, params)

        with self.assertRaisesMessage(DatabaseError, 'canceled'), text_index._alone(connection):
            patched = mock.patch('django.db.backends.utils.CursorWrapper.execute', broken)
            patched.start()
            self.addCleanup(patched.stop)
        self.assertEqual(self.sql("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'"), [(0,)])

    def test_a_refusal_is_logged_once_and_the_search_goes_on(self):
        paper = self.paper('north harbour')
        for text in ('two', 'three'):
            self.paper(text)
        self.sql('DROP ROLE IF EXISTS dlux_plain')
        self.sql('CREATE ROLE dlux_plain')
        self.addCleanup(self.sql, 'DROP ROLE dlux_plain')
        self.sql('GRANT SELECT ON ALL TABLES IN SCHEMA public TO dlux_plain')
        self.addCleanup(self.sql, 'DROP OWNED BY dlux_plain')
        self.addCleanup(self.sql, 'RESET ROLE')
        self.sql('SET ROLE dlux_plain')
        with self.assertLogs('dlux', 'WARNING') as logged:
            self.assertEqual([text_index.keep(), text_index.keep()], ['refused', 'refused'])
        self.assertEqual(len(logged.output), 1)
        self.assertEqual(doctor._check_file_text_index(None).status, doctor.SKIPPED)
        self.assertEqual(self.groups('north harbour'), {paper.pk: 0})
        self.sql('RESET ROLE')
        cache.clear()
        self.build()

    def test_no_arabic_in_the_language_setting(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.sql('CREATE EXTENSION pg_trgm')
        self.sql("CREATE SCHEMA other_place; CREATE FUNCTION other_place.show_trgm(text) RETURNS text[] IMMUTABLE LANGUAGE sql AS 'SELECT ARRAY[]::text[]'")
        self.addCleanup(self.sql, 'DROP SCHEMA other_place CASCADE')
        self.addCleanup(self.sql, 'RESET search_path')
        self.sql('SET search_path = other_place, public')
        with self.assertLogs('dlux', 'WARNING'):
            self.assertEqual((text_index.keep(), self.indexes()), ('refused', {}))

    @expect_logs(('dlux', 'WARNING'))
    def test_it_goes_with_the_extension(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.build()
        with mock.patch.object(text_index, '_available', return_value=False):
            self.assertEqual((text_index.keep(), self.indexes()), ('refused', {}))
            self.assertEqual(text_index.keep(), 'refused')

    @expect_logs(('dlux', 'WARNING'))
    def test_a_text_is_stored_although_the_extension_is_gone(self):
        row = FileText.objects.get(object_id=self.paper('', status='running').pk)
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.build()
        save, times = FileText.save, []

        def broken(one, *args, **kwargs):
            times.append(one.pk)
            if self.indexes():
                raise DatabaseError('could not access file "$libdir/pg_trgm"')
            return save(one, *args, **kwargs)

        with mock.patch.object(text_index, '_available', return_value=False), mock.patch.object(FileText, 'save', broken):
            service._store(row, {'text': 'read once'})
        row.refresh_from_db()
        self.assertEqual((row.status, row.text, len(times), self.indexes()), ('done', 'read once', 2, {}))

    def test_a_restore_takes_it_away_first(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        self.build()
        zf = SimpleNamespace(namelist=lambda: [], infolist=lambda: [])
        with mock.patch.object(restore, '_zip_data_member', return_value=None):
            with self.assertRaises(ZeroDivisionError):
                restore._wipe_and_load(zf, [FileText], after_load=lambda: 1 / 0)
            self.assertEqual((self.indexes(), FileText.objects.count()), ({text_index.NAME: True}, 3))
            restore._wipe_and_load(zf, [Paper], partial=True)
            self.assertEqual(self.indexes(), {text_index.NAME: True})
            restore._wipe_and_load(zf, [FileText], partial=True)
        self.assertEqual(self.indexes(), {})

    def broken_off(self, reads):
        """A restore meets a build that waits for an older reader, as for a dump. ``(seconds, what the build says)``"""
        for text in ('one', 'two', 'three'):
            self.paper(text)
        reader = connections.create_connection('default')
        reader.set_autocommit(False)
        with reader.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            cursor.execute(reads)
        built = []

        def build():
            try:
                built.append(text_index.keep())
                with connection.cursor() as cursor:
                    cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()")
                    built.append(cursor.fetchone()[0])
            finally:
                connections.close_all()

        builder = threading.Thread(target=build)
        builder.start()
        self.addCleanup(builder.join, 30)
        self.addCleanup(reader.close)
        until = time.monotonic() + 20
        while time.monotonic() < until and self.sql('SELECT phase FROM pg_stat_progress_create_index') != [('waiting for old snapshots',)]:
            time.sleep(.05)
        started = time.monotonic()
        with mock.patch.object(restore, '_zip_data_member', return_value=None):
            restore._wipe_and_load(SimpleNamespace(namelist=lambda: [], infolist=lambda: []), [FileText], partial=True)
        seconds = time.monotonic() - started
        builder.join(30)
        self.assertEqual((built, FileText.objects.count()), (['missing', 0], 0))
        return seconds

    def test_a_restore_breaks_off_a_build(self):
        self.assertLess(self.broken_off('SELECT count(*) FROM django_content_type'), 5)
        self.assertEqual(self.indexes(), {})

    @expect_logs(('dlux', 'WARNING'))
    def test_a_restore_does_not_wait_for_the_end_of_a_dump(self):
        with mock.patch.object(text_index, 'RESTORE_WAITS', 1):
            self.assertLess(self.broken_off('SELECT count(*) FROM dlux_filetext'), 6)
        self.assertEqual(self.indexes(), {text_index.NAME: False})

    def test_no_build_begins_while_a_restore_runs(self):
        for text in ('one', 'two', 'three'):
            self.paper(text)
        other = connections.create_connection('default')
        self.addCleanup(other.close)
        with transaction.atomic(), other.cursor() as cursor:
            text_index.drop('default')
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [text_index.LOCK])
            self.assertEqual(cursor.fetchone(), (False,))


class EverySource(Texts):
    """Volumes with words in the title, in its text in another language, in the text of a file, and in the name of the
    press in both languages. What a search finds is compared with what each of them holds."""

    #: English in the title and the name of the press, Arabic beside them, both in the files.
    WORDS = {'lease': 'عقد', 'harbour': 'ميناء', 'north': 'الشمال', 'quay': 'رصيف'}
    ON = {'document_files_app.volume': {'title': 'hand'}, 'document_files_app.press': {'name': 'hand'}}

    def set_up_volumes(self):
        self.set_up_texts()
        self.boss = _thread_locals.user = get_user_model().objects.create_superuser('boss', 'boss@x.com', 'pw12345!')
        self.addCleanup(delattr, _thread_locals, 'user')
        chance, words = random.Random(9), list(self.WORDS)
        self.held = {}

        def some(share):
            return [word for word in words if chance.random() < share]

        presses = []
        for _press in range(6):
            name = some(.3)
            press = Press.objects.create(name=' '.join(name) or 'press')
            write(press, 'name', 'ar', ' '.join(self.WORDS[word] for word in name))
            presses.append((press, {*name, *(self.WORDS[word] for word in name)}))
        for number in range(60):
            title, scan = some(.3), [word for pair in self.WORDS.items() for word in pair if chance.random() < .15]
            press, its = chance.choice(presses)
            volume = Volume.objects.create(title=' '.join(title) or 'volume', number=number, press=press)
            write(volume, 'title', 'ar', ' '.join(self.WORDS[word] for word in title))
            self.paper(' رقم '.join(scan), record=volume, field_name='scan')
            self.held[volume.pk] = {*title, *(self.WORDS[word] for word in title), *scan, *its}

    def turn_on(self, entries):
        row = SystemSettings.load()
        row.is_configured, row.tables_config = True, {**row.tables_config, 'second_labels': entries}
        row.save()
        clear_system_config_cache()
        for undo in (second_labels.forget_setting, clear_system_config_cache, SystemSettings.clear_cache):
            self.addCleanup(undo)

    def compare(self):
        words, wrong = [word for pair in self.WORDS.items() for word in pair], []
        for size in (1, 2, 3):
            for text in combinations(words, size):
                misses = {key: [word for word in text if word not in held] for key, held in self.held.items()}
                full = {key for key, missing in misses.items() if not missing}
                near = {key: missing[0] for key, missing in misses.items() if len(missing) == 1} if size > 2 else {}
                asked = ' '.join(text)
                rows = with_near(VolumeFilter({'keyword': asked}, queryset=Volume.objects.all()).qs)
                listed = {row.pk: getattr(row, 'dlux_near', 0) for row in rows}
                if listed != {**dict.fromkeys(full, 0), **dict.fromkeys(near, 1)}:
                    wrong.append(('list', asked))
                with (override_settings(DLUX_SEARCH_DATA_MODELS=['document_files_app.volume']),
                      mock.patch('dlux.search.DATA_LIMIT_PER_MODEL', 99), mock.patch.object(Volume, '__str__', lambda volume: str(volume.pk))):
                    found = _data_by_words(self.boss, *asked_words(asked, 'words')[:2], limit=99)
                if ({int(item['label']) for item in found[0]}, {int(item['label']): item['missing'] for item in found[1]}) != (full, near):
                    wrong.append(('top', asked))
        self.assertEqual(wrong, [])


class VolumeFilter(PaperFilter):
    class Meta:
        model = Volume
        fields = []

    def filter_keyword(self, rows, name, value):
        return rows.filter(arabic_search_q(value, ['title', 'press__name'], model=Volume))


class EverySourceTests(EverySource, TestCase):
    def test_a_word_counts_wherever_it_stands(self):
        self.turn_on(self.ON)
        self.set_up_volumes()
        self.compare()


@on_postgresql
class LabelIndexTests(EverySource, IndexTestCase):
    """The index over the second labels, alone and beside that over the texts of files."""

    def setUp(self):
        super().setUp()
        self.turn_on(self.ON)
        for name, value in (('FROM_TEXTS', 3), ('AT_MOST', 40)):
            patched = mock.patch.object(labels, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.addCleanup(labels.drop, 'default')

    def label_index(self):
        return self.sql('SELECT indisvalid FROM pg_index WHERE indexrelid = to_regclass(%s)', [labels.NAME])

    def test_a_word_counts_wherever_it_stands(self):
        self.set_up_volumes()
        self.assertEqual((file_text_index.call(), text_index.state(), labels.state()), ('ready', 'ready', 'ready'))
        for few in (service.FEW_TEXTS, 0):
            with self.subTest(few=few), mock.patch.object(service, 'FEW_TEXTS', few):
                self.compare()

    def reading(self, text):
        """The questions that read second texts, and what the search found."""
        with CaptureQueriesContext(connection) as asked:
            rows = VolumeFilter({'keyword': text}, queryset=Volume.objects.all()).qs
            found = set(rows)
        return [one['sql'] for one in asked if 'dlux_secondlabel' in one['sql'] and '~*' in one['sql']], found

    def test_only_the_texts_that_can_hold_a_word_are_read(self):
        self.set_up_volumes()
        rare = Volume.objects.create(title='Lamp')
        write(rare, 'title', 'ar', 'مصباح نادر')
        self.assertEqual(self.reading('مصباح نادر')[1], {rare})
        self.assertEqual(labels.keep(), 'ready')
        read, found = self.reading('مصباح نادر')
        self.assertEqual((len(read), found), (2, {rare}), 'volumes and presses')
        self.assertTrue(all('"id" IN (' in one for one in read))
        self.assertEqual(self.reading('زرافة'), ([], set()), 'the index knows that no text holds it')
        with mock.patch.object(labels, 'AT_MOST', 1):
            read, found = self.reading('ميناء')
            self.assertGreater(len(found), 1)
            self.assertFalse([one for one in read if '"id" IN (' in one], 'too many to be named')

    def test_a_text_that_changes(self):
        volume = Volume.objects.create(title='Lamp')
        for number in range(4):
            write(Volume.objects.create(title=f'Rope {number}'), 'title', 'ar', f'حبل {number}')
        self.assertEqual(labels.keep(), 'ready')
        write(volume, 'title', 'ar', 'مصباح')
        self.assertEqual(self.reading('مصباح')[1], {volume})
        volume.title = 'Lantern'
        volume.save()
        self.assertEqual(self.reading('مصباح')[1], set())

    def test_the_way_of_a_search_through_files_stays_short(self):
        """What the second labels add is no query of the project's filter that needs every text."""
        self.turn_on({'document_files_app.paper': {'title': 'hand'}})
        self.many()
        for paper in Paper.objects.all()[:5]:
            write(paper, 'title', 'ar', 'ورقة رقم')
        with CaptureQueriesContext(connection) as asked:
            self.assertTrue(self.groups('ورقه lease سنة رقم'))
        readings = [one['sql'] for one in asked.captured_queries if 't.whole ~*' in one['sql']]
        self.assertTrue(readings and all('"id" IN' in one or '"object_id" IN' in one for one in readings), readings)

    def test_the_doctor_and_a_restore(self):
        self.assertEqual(doctor._check_second_label_index(None).status, doctor.SKIPPED)
        self.set_up_volumes()
        self.assertEqual((file_text_index.call(), doctor._check_second_label_index(None).status), ('ready', doctor.OK))
        with mock.patch.object(restore, '_zip_data_member', return_value=None):
            restore._wipe_and_load(SimpleNamespace(namelist=lambda: [], infolist=lambda: []), [SecondLabel], partial=True)
        self.assertEqual((self.label_index(), self.indexes()), ([], {text_index.NAME: True}))
