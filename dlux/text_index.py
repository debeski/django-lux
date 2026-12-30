"""The search indexes over the texts of files and over the second labels: which texts can hold a term, without reading them.

An index keeps every three letters in a row (the trigrams of ``pg_trgm``) of the texts as
``normalize_arabic()`` writes them. A text without one of the trigrams of a term does not hold the term;
the others are read, with the same pattern as without the index, so both find the same.

It is an index of trigram lists and not one of the operator class ``gin_trgm_ops``. That one is asked with a
pattern whose letters stand for several, drops most trigrams of such a pattern, and so leaves most Arabic
texts to be read, each of them folded again.

No migration makes one. The task ``dlux.tasks.file_text_index`` does, where PostgreSQL has the extension and
there are texts enough; without it a search reads all texts.
"""
import logging
import time
from contextlib import contextmanager
from hashlib import sha256

from django.apps import apps
from django.core.cache import cache
from django.db import DatabaseError, NotSupportedError, OperationalError, ProgrammingError, connections, router, transaction

from .utils.arabic import TRANSLATED, normalize_arabic

log = logging.getLogger('dlux')

#: Those that hold whatever stands before and after the term. Its first and last letters have others at the edge of a word.
_CERTAIN = 'ARRAY({})'.format(' INTERSECT '.join(
    f"SELECT unnest(show_trgm('{edge}' || %s || '{edge}'))" for edge in ('', 'x', 'y')))


def _same_in_both_cases(term):
    """PostgreSQL's pattern takes ``ı`` for ``I`` too, but the index holds the lower-case letter of each."""
    return all(len(char.lower()) == 1 and char.upper().lower() == char.lower() for char in term)


class TextIndex:
    """The index over the column ``text`` of one model."""

    # This stands in the SQL as it is, and so does HOLDS: PostgreSQL takes an index only for the very expression it was made with.
    TRIGRAMS = '(show_trgm(translate(text, \'{}\', \'{}\')) COLLATE "C")'.format(*TRANSLATED)
    #: A refusal is remembered for so long, before the extension is asked for again.
    REFUSED_FOR = 86400
    #: Milliseconds after which a question to the index is given up; it takes a few hundredths of a second.
    PATIENCE = 2000
    #: Seconds that a restore waits for others who read the table, before it keeps the index and loads more slowly.
    RESTORE_WAITS = 10

    def __init__(self, model, what, prefix, holds, lock, from_texts, at_most=None, wanted=lambda: True):
        """``holds``: which rows are searched. ``lock``: a number of its own for the lock that lets one worker build.
        Fewer than ``from_texts`` texts are read as fast as the index is asked. What more than half of the texts or
        more than ``at_most`` can hold is not looked up. ``wanted()``: are the texts searched at all?"""
        self.model, self.what, self.PREFIX, self.HOLDS, self.LOCK = model, what, prefix, holds, lock
        self.FROM_TEXTS, self.AT_MOST, self._wanted = from_texts, at_most, wanted
        self.NAME = prefix + sha256(f'{self.TRIGRAMS} {holds}'.encode()).hexdigest()[:10]
        self.REFUSED_KEY = f'dlux:text-index:refused:{model}'

    @property
    def _table(self):
        return apps.get_model(self.model)._meta.db_table

    def _database(self):
        return router.db_for_write(apps.get_model(self.model))

    def named(self, terms, kept, using):
        """``texts_holding()`` for ``{pattern: term}``, by pattern. ``kept``, a dict for one search, holds what was asked before."""
        known = kept.get(self.NAME, (0, {}))
        missing = known and {term: pattern for pattern, term in terms.items() if pattern not in known[1]}
        if missing:
            answer = self.texts_holding(missing, using)
            known = answer and (answer[0], known[1] | {missing[term]: ids for term, ids in answer[1].items()})
            kept[self.NAME] = known
        return known

    # Asking
    #####################################################################
    def _texts_in_table(self, cursor):
        """About how many rows the table of an index that can be used has; None without one."""
        cursor.execute(
            'SELECT t.reltuples FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class t ON t.oid = x.indrelid '
            'WHERE i.relname = %s AND t.oid = to_regclass(%s) AND x.indisvalid', [self.NAME, self._table])
        row = cursor.fetchone()
        return row and max(row[0], self.FROM_TEXTS)

    def texts_holding(self, terms, using):
        """``(texts, {term: ids of the FileText rows that can hold it})``, or None without an index.

        ``texts`` is about how many there are. The ids are None where they are no help: for a term without three
        letters in a row, and one that too many of the texts can hold.
        """
        connection = connections[using]
        if connection.vendor != 'postgresql':
            return None
        found = dict.fromkeys(terms)
        asked = {term: folded for term in terms if _same_in_both_cases(folded := normalize_arabic(term))}
        try:
            with connection.cursor() as cursor:
                texts = self._texts_in_table(cursor)
            if texts is None or not asked:
                return texts and (texts, found)
            # Its rollback takes the settings back, also inside the transaction of a page, and an error stays in here.
            with transaction.atomic(using=using), connection.cursor() as cursor:
                # Making the trigrams of a text takes 2 ms. Never for each row, nor for the rows of a bitmap cut short.
                cursor.execute("SELECT set_config('enable_seqscan', 'off', true), set_config('work_mem', '64MB', true), "
                               f"(SELECT set_config('statement_timeout', CASE WHEN setting::int BETWEEN 1 AND {self.PATIENCE} THEN setting "
                               f"ELSE '{self.PATIENCE}' END, true) FROM pg_settings WHERE name = 'statement_timeout'), "
                               + ', '.join([_CERTAIN] * len(asked)),
                               [folded for folded in asked.values() for _edge in range(3)])
                trigrams = {term: held for term, held in zip(asked, cursor.fetchone()[3:]) if held}
                if trigrams:
                    # Behind a SELECT they are no constant. Of many constants PostgreSQL thinks that they cost more than
                    # another index, whose rows would each have their trigrams made.
                    most = min(int(texts / 2), self.AT_MOST or texts)
                    cursor.execute('SELECT ' + ', '.join([
                        f"(SELECT CASE WHEN count(*) <= {most} THEN coalesce(array_agg(id), '{{}}') END FROM "
                        f'(SELECT id FROM {self._table} WHERE {self.HOLDS} AND {self.TRIGRAMS} @> (SELECT %s::text[]) LIMIT {most + 1}) t)'
                    ] * len(trigrams)), list(trigrams.values()))
                    found.update(zip(trigrams, cursor.fetchone()))
                transaction.set_rollback(True, using=using)
        except DatabaseError:
            log.warning('The index of the %s cannot be asked; all texts are read.', self.what, exc_info=True)
            return None
        return texts, found

    # Making it
    #####################################################################
    def _indexes(self, cursor):
        """``{name: (can be used, is being built)}`` of the indexes of this kind, also those of another version."""
        cursor.execute(
            'SELECT i.relname, x.indisvalid, EXISTS (SELECT 1 FROM pg_stat_progress_create_index p WHERE p.index_relid = i.oid) '
            'FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indrelid = to_regclass(%s) AND i.relname LIKE %s',
            [self._table, self.PREFIX.replace('_', r'\_') + '%'])
        return {name: (valid, building) for name, valid, building in cursor.fetchall()}

    def _available(self, cursor):
        cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_trgm')")
        return cursor.fetchone()[0]

    def _enough(self, cursor):
        cursor.execute(f'SELECT count(*) FROM (SELECT 1 FROM {self._table} WHERE {self.HOLDS} LIMIT {self.FROM_TEXTS}) t')
        return cursor.fetchone()[0] >= self.FROM_TEXTS

    def _drop(self, cursor, names, how=''):
        for name in names:
            cursor.execute(f'DROP INDEX {how} IF EXISTS {connections[cursor.db.alias].ops.quote_name(name)}')

    def drop(self, using):
        """Take the index away, inside the transaction that runs. The task makes it again.

        It stays while somebody else goes on reading the table, a dump for one.
        """
        connection = connections[using]
        if connection.vendor != 'postgresql':
            return
        with connection.cursor() as cursor:
            self._stop_building(cursor)
            try:
                with transaction.atomic(using=using):
                    cursor.execute("SELECT current_setting('lock_timeout'), set_config('lock_timeout', %s, true)", [f'{self.RESTORE_WAITS}s'])
                    before = cursor.fetchone()[0]
                    self._drop(cursor, self._indexes(cursor))
                    cursor.execute("SELECT set_config('lock_timeout', %s, true)", [before])
            except OperationalError:
                log.warning('The index of the %s stays: another connection reads the table.', self.what, exc_info=True)

    def _stop_building(self, cursor):
        """Break off a build, and let none begin before this transaction ends. Waiting for it could take minutes, and
        PostgreSQL ends one of the two with an error when an index is dropped that is being built."""
        for _attempt in range(100):
            cursor.execute('SELECT pg_try_advisory_xact_lock(%s)', [self.LOCK])
            if cursor.fetchone()[0]:
                return
            cursor.execute(
                "SELECT pg_cancel_backend(pid) FROM pg_locks WHERE locktype = 'advisory' AND granted AND objsubid = 1 "
                'AND database = (SELECT oid FROM pg_database WHERE datname = current_database()) '
                'AND (classid::bigint << 32) + objid::bigint = %s', [self.LOCK])
            time.sleep(.1)

    def drop_unusable(self, using):
        """Take the index away where the extension is gone from the server: no text could be stored. Was it so?"""
        connection = connections[using]
        if connection.vendor != 'postgresql':
            return False
        with connection.cursor() as cursor:
            there = self._indexes(cursor)
            if not there or self._available(cursor):
                return False
            self._drop(cursor, there)
        log.warning('PostgreSQL has no pg_trgm any more: the index of the %s is taken away.', self.what)
        return True

    @contextmanager
    def _alone(self, connection):
        """True for the one worker that may build, whose statements may take their time."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s), current_setting('statement_timeout'), current_setting('lock_timeout')", [self.LOCK])
            mine, *before = cursor.fetchone()
            if not mine:
                yield False
                return
            limits = "SELECT set_config('statement_timeout', %s, false), set_config('lock_timeout', %s, false)"
            try:
                cursor.execute(limits, ['0', '0'])
                yield True
            finally:
                given_back = False
                try:
                    cursor.execute(limits, before)
                    cursor.execute('SELECT pg_advisory_unlock(%s)', [self.LOCK])
                    given_back = True
                finally:
                    if not given_back:
                        # The lock and the limits end with the connection.
                        connection.close()

    def state(self, using=None):
        """``unsupported``, ``ready``, ``building``, ``small``, ``refused`` or ``missing``; for the doctor and the task."""
        connection = connections[using or self._database()]
        if connection.vendor != 'postgresql':
            return 'unsupported'
        with connection.cursor() as cursor:
            valid, building = self._indexes(cursor).get(self.NAME, (False, False))
            if valid or building:
                return 'ready' if valid else 'building'
            if not self._enough(cursor):
                return 'small'
            return 'refused' if cache.get(self.REFUSED_KEY) or not self._available(cursor) else 'missing'

    def keep(self):
        """Make the index where it is missing and worth it, and take away what is broken or of another version."""
        using = self._database()
        connection = connections[using]
        if connection.vendor != 'postgresql' or connection.in_atomic_block:
            return 'unsupported'
        if self.drop_unusable(using):
            return 'refused'
        now = self.state(using)
        with connection.cursor() as cursor:
            others = set(self._indexes(cursor)) - {self.NAME}
        build = now == 'missing' and self._wanted()
        if now == 'building' or not (build or others):
            return now
        try:
            return self._make(connection, build, others) or now
        except OperationalError as exc:
            if '57014' not in (getattr(exc.__cause__, name, None) for name in ('sqlstate', 'pgcode')):
                raise
            log.info('The index of the %s is not finished: a restore or an administrator broke it off.', self.what)
            return 'missing'

    def _make(self, connection, build, others):
        """Build the index if so asked, then drop ``others``. The state after a build, None without one."""
        now = None
        with self._alone(connection) as mine:
            if not mine:
                return 'building'
            with connection.cursor() as cursor:
                if build:
                    try:
                        self._build(cursor)
                        now = 'ready'
                    # No right to it, not in the image, or in a schema that is not looked through.
                    except (ProgrammingError, NotSupportedError) as exc:
                        cache.set(self.REFUSED_KEY, True, self.REFUSED_FOR)
                        log.warning('No index for the %s, so a search reads them all: %s', self.what, ' '.join(str(exc).split()))
                        now = 'refused'
                self._drop(cursor, others, 'CONCURRENTLY')
        return now

    def _build(self, cursor):
        cursor.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
        cursor.execute('SELECT show_trgm(%s)', [TRANSLATED[1][:3]])
        if not cursor.fetchone()[0]:
            raise NotSupportedError('the language setting of the database (LC_CTYPE) knows no Arabic letters.')
        # One whose building was broken off is there, but not used.
        self._drop(cursor, [self.NAME], 'CONCURRENTLY')
        # Without ``fastupdate`` new texts do not wait in a list that every search has to read.
        cursor.execute(f'CREATE INDEX CONCURRENTLY {self.NAME} ON {self._table} USING gin ({self.TRIGRAMS}) WITH (fastupdate = off) WHERE {self.HOLDS}')
        # ANALYZE would make the trigrams of all texts, to count what nobody asks for.
        cursor.execute(f'ALTER INDEX {self.NAME} ALTER COLUMN 1 SET STATISTICS 0')
        # With counts from before the texts were read PostgreSQL would go by their status instead of by this index.
        cursor.execute(f'ANALYZE {self._table}')


def _files_are_searched():
    from .ocr import config

    return config()['search']


#: Of the current, finished texts of files.
files = TextIndex('dlux.FileText', 'texts of files', 'dlux_file_text_search_',
                  "is_current AND status = 'done' AND deleted_at IS NULL", 0x646C7578_7478, 2000, wanted=_files_are_searched)
#: Of the texts of short fields in the other languages of the site. They are read in a hundredth of the time.
labels = TextIndex('dlux.SecondLabel', 'second labels', 'dlux_second_label_search_', 'NOT outdated', 0x646C7578_736C, 10000, 5000)
