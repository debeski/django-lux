"""dlux.utils.word_search — a search with several words.

While a FilterSet filters, its search field is asked once for each word and once for the whole text,
always through the project's own filter. A word may so stand in another field than the next one, and
what a project does with a number or a year holds for each word. Kept are the keys of the records, not
the conditions: the view's own rows get one more condition, ``WordsFound``, "the record is one of these".

That condition holds the records with every word, and those that the whole text finds, so that nobody
finds less than with the exact text. It also remembers the records that miss one word. ``with_near()``
takes them in where a table shows them as a group of their own.
"""
import logging
import re
from collections import Counter, namedtuple

from django.core.exceptions import EmptyResultSet
from django.db.models import IntegerField, Q, QuerySet
from django.db.models.expressions import Col, Exists, Expression, F
from django.db.models.lookups import Exact
from django.db.models.sql.query import Query
from django.db.models.sql.where import AND, OR, WhereNode

from .arabic import (
    IGNORED, LITTLE_WORDS, arabic_search_pattern, asked_together, list_text_q, normalize_arabic, texts_to_read,
    without_article,
)
from .pk_in import PkIn
from .row_order import _own_terms

logger = logging.getLogger('dlux')

#: A filter under one of these names is a list's free-text search: it leads the ribbon and takes the width left over.
SEARCH_NAMES = ('keyword', 'q', 'search')
#: The key in an address that says how to search, and what it may say.
PARAMETER, WORDS, EXACT = 'dlux_match', 'words', 'exact'
#: Where the preferences of a person keep the same choice.
PREFERENCE = 'search_match'
#: On the rows of ``with_near()``: 0 for a record with every word, 1 for one that misses a word.
NEAR = 'dlux_near'
#: So many different words count; so long may one word and the whole text be.
MAX_WORDS, MAX_WORD, MAX_TEXT = 10, 64, 255
#: From so many words on, the records that miss one of them are kept too.
NEAR_FROM = 3

_PARTS = re.compile(r'["“”„«»](.+?)["“”«»]|(\S+)')
_EDGES = ('"“”„«»\'‘’()[]{}<>،,;؛:.!?؟…-–—/\\|*+'
          '\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff')

#: ``short`` is the word without its article, '' where it stays as typed; ``counts``: it may be the one that is missing.
Word = namedtuple('Word', 'text short counts')
#: How a FilterSet searched, on it as ``dlux_search``: the mode, the words when they were asked one by one, and the
#: limit that was applied: ``words`` (only the first ones count), ``word`` (one is too long, so the text was taken
#: as it is) or ``text`` (it was cut). Last the text itself.
SearchNote = namedtuple('SearchNote', 'match words limit text')


# The words
#####################################################################
def split_words(text):
    """The different words of ``text``. What stands between quotes stays together."""
    found = {}
    for phrase, single in _PARTS.findall(text):
        word = (phrase or single).strip().strip(_EDGES).strip()
        key = normalize_arabic(word).casefold()
        # A word of vowel marks or a lone hamza would find everything.
        if key and arabic_search_pattern(word):
            found.setdefault(key, Word(word, '' if phrase else without_article(word),
                                       key.isdigit() or (len(key) > 1 and key not in LITTLE_WORDS)))
    return list(found.values())


def mark_patterns(note):
    """What to mark in the rows after the search of ``note``: patterns that a browser can read too.

    A little word would be marked in nearly every line, so it is not. A lone hamza and vowel marks at the end of what
    was found belong to it.
    """
    texts = [note.text.strip()]
    if note.words:
        words = split_words(note.text)[:MAX_WORDS]
        texts = [form for word, forms in zip(words, word_forms(words)) if word.counts for form in forms]
    return [pattern + IGNORED for pattern in dict.fromkeys(map(arabic_search_pattern, texts)) if pattern]


def asked_words(text, match):
    """``(text, words, limit)``: what of ``text`` counts, by the limits; no words where the text is taken as it is."""
    limit = 'text' if len(text) > MAX_TEXT else ''
    text = text[:MAX_TEXT]
    words = split_words(text) if match != EXACT else []
    if len(words) > 1 and _has_a_long_one(text):
        words, limit = [], 'word'
    elif len(words) > MAX_WORDS:
        words, limit = words[:MAX_WORDS], 'words'
    return text, words, limit


def searched_exactly(note):
    """Was a text of several words taken as it is, because the exact text was asked for?"""
    return note.match == EXACT and len(split_words(note.text)) > 1


def limit_text(limit, strings):
    """The sentence about the limit that was applied, '' for none."""
    most = {'words': MAX_WORDS, 'word': MAX_WORD, 'text': MAX_TEXT}
    return strings[f'search_limit_{limit}'].replace('{most}', str(most[limit])) if limit else ''


def word_forms(words):
    """What to look for, for each of ``words``: beside others a word also counts without its article."""
    return [[form for form in (word.text, word.short if len(words) > 1 else '') if form] for word in words]


def _has_a_long_one(text):
    return any(len(single.strip(_EDGES)) > MAX_WORD for _phrase, single in _PARTS.findall(text))


# The mode
#####################################################################
def starting_match(option=None):
    """Where a search starts: ``words`` or ``exact``; '' where the project keeps to the text as it is."""
    if option is None:
        from django.conf import settings

        option = getattr(settings, 'DLUX_SEARCH_WORDS', True)
    return '' if option is False else EXACT if option == EXACT else WORDS


def _known(asked):
    return asked if asked in (WORDS, EXACT) else ''


def chosen_match(request):
    """What the person chose with the switch the last time, '' for nobody and for nothing."""
    user = getattr(request, 'user', None)
    if not getattr(user, 'is_authenticated', False):
        return ''
    preferences = getattr(getattr(user, 'profile', None), 'preferences', None)
    return _known(preferences.get(PREFERENCE)) if isinstance(preferences, dict) else ''


def match_in_force(address, start, request=None):
    """What the address says, else what the person of ``request`` chose, else ``start``."""
    return _known(address.get(PARAMETER) if hasattr(address, 'get') else None) or chosen_match(request) or start


def match_of(filterset, request=None):
    """The mode in force for the search field of ``filterset``; '' without one, and where the project switched words off."""
    start = starting_match(getattr(filterset, 'dlux_search_words', None)) if getattr(filterset, 'filters', None) else ''
    if not start or not _search_filters(filterset):
        return ''
    data = getattr(filterset, 'data', None) or {}
    return match_in_force(data if PARAMETER in data else getattr(request, 'GET', None), start, request)


def top_match(request, asked=None):
    """The mode of the search at the top of the page; '' where the project switched words off."""
    start = starting_match()
    return start and match_in_force({PARAMETER: asked}, start, request)


# The search
#####################################################################
class WordsFound(PkIn):
    """The records with every word. ``near`` holds those that miss one: its place in ``words``, by record."""

    def __init__(self, full, near, words):
        super().__init__(full)
        self.full, self.near, self.words = full, near, words

    def __eq__(self, other):
        """One search is one condition, with the records that miss a word or without them."""
        return (isinstance(other, WordsFound) and self.words == other.words and self.column == other.column
                and self.full == other.full)

    def __hash__(self):
        return hash((self.words, len(self.full)))

    def taking_near(self):
        return self._with(self.full.union(self.near))

    def of_full(self):
        return self._with(self.full)

    def _with(self, keys):
        other = self.copy()
        other.keys = keys
        return other


def _search(rows, text, ask, match, kept=None, among=None):
    """``(rows, words, limit)`` of a search for ``text``. ``ask(rows, text)`` is the project's own condition.

    ``kept`` holds what a request has read of the texts of files. ``among`` are fewer rows than ``rows``, where
    the answer is known to be cut down to these.
    """
    text, words, limit = asked_words(text, match)
    # A single word as it was typed is the text itself; a doubled one, or one between quotes, is not.
    if len(words) > 1 or (words and words[0].text != text.strip()):
        try:
            found = _by_words(rows, text, words, ask, kept, among)
        except Exception:
            logger.warning('A search of %s cannot be asked word by word.', getattr(rows, 'model', None), exc_info=True)
            found = None
        if found is not None:
            return found, tuple(word.text for word in words), limit
    limit = '' if limit == 'words' else limit
    if kept is None:
        return _in_other_languages(rows, text, ask(rows, text), {}), (), limit
    with asked_together([text], kept, _whole(rows, among)) as together:
        return _answer(rows, text, ask, together), (), limit


def _drawn_like(whole, result):
    """``result`` with what the project's filter chose besides its conditions."""
    if whole.query.distinct:
        result = result.distinct()
    result.query.select_related, result.query.deferred_loading = whole.query.select_related, whole.query.deferred_loading
    result._prefetch_related_lookups = whole._prefetch_related_lookups
    return result


def _whole(*rows):
    """What ``asked_together()`` takes as ``rows``: the last of these whose rows are whole records."""
    whole = [one for one in rows if isinstance(one, QuerySet) and one_row_per_record(one)]
    return lambda: whole[-1] if whole else None


def _by_words(rows, text, words, ask, kept, among=None):
    """``rows`` with ``WordsFound``, or None where ``ask`` does more than add conditions."""
    if not isinstance(rows, QuerySet) or not one_row_per_record(rows):
        return None
    asked = word_forms(words)
    with asked_together([text, *(form for forms in asked for form in forms)], kept, _whole(rows, among)) as together:
        found, left = [None] * len(words), rare_first(together, rows.model, words, asked)
        while left:
            at = left.pop(0)
            answers = [_answer(rows, form, ask, together) for form in reversed(asked[at])]
            if not all(_only_narrows(rows, answer) for answer in answers):
                return None
            found[at] = set().union(*map(_keys, answers))
            if together.in_turn:
                together.narrow(still_possible(found, words), [form for one in left for form in asked[one]])
        # The whole text last: what the project's filter remembers of a search is the text that was typed.
        together.narrow(None)
        whole = _answer(rows, text, ask, together)
        if not _only_narrows(rows, whole):
            return None
        typed = _keys(whole)
    if not _keeps_conditions(rows, whole) and typed - _keys(rows.filter(PkIn(typed))):
        return None  # It found records that are not among the rows.
    full = frozenset(set.intersection(*found) | typed)
    near = _missing_one(found, [at for at, word in enumerate(words) if word.counts], full)
    return _drawn_like(whole, rows.filter(WordsFound(full, near, tuple(word.text for word in words))))


def rare_first(together, model, words, asked):
    """The places of ``words`` in the order to ask them, each in the forms of ``asked``: the one that the fewest texts
    hold first. ``together.in_turn`` says whether these are read word by word."""
    left = list(range(len(words)))
    shares = [[texts_to_read(model, form) for form in forms] for forms in asked]
    if len(words) > 1 and None not in (share for one in shares for share in one):
        left.sort(key=lambda at: sum(shares[at]))
        # Reading texts twice has to pay off: these are read first, and then what they leave possible.
        first = left[:2 if sum(word.counts for word in words) >= NEAR_FROM else 1]
        together.in_turn = sum(sum(shares[at]) for at in first) <= .5
    return left


def _keys(rows):
    return set(rows.order_by().values_list('pk', flat=True))


def still_possible(found, words):
    """The records that may hold every word, or all but one where that counts, by the words that were asked.
    None while it may be any record."""
    counted = [at for at, word in enumerate(words) if word.counts]
    may_miss = counted if len(counted) >= NEAR_FROM else []
    sets = [one for at, one in enumerate(found) if one is not None and at not in may_miss]
    others = [found[at] for at in may_miss if found[at] is not None]
    if len(others) > 1:
        times = Counter(key for one in others for key in one)
        sets.append({key for key, held in times.items() if held >= len(others) - 1})
    return set.intersection(*sets) if sets else None


def _missing_one(found, counted, full):
    """``{key: place of the missing word}`` for the records that hold every word but a counted one."""
    if len(counted) < NEAR_FROM:
        return {}
    times = {}
    for at in counted:
        for key in found[at]:
            times[key] = times.get(key, 0) + 1
    needed = [found[at] for at in range(len(found)) if at not in counted]
    return {key: next(at for at in counted if key not in found[at]) for key, held in times.items()
            if held == len(counted) - 1 and key not in full and all(key in one for one in needed)}


def one_row_per_record(rows):
    """Is every row one whole record, and is none of them left out for being alike or too many?"""
    query = rows.query
    return not (query.combinator or query.is_sliced or query.distinct_fields or query.values_select
                or rows._fields is not None or isinstance(query.group_by, tuple))


_ORDER = ('order_by', 'extra_order_by', 'default_ordering', 'standard_ordering')


def _only_narrows(rows, answer):
    """Did a filter do nothing to ``rows`` but add conditions?"""
    if not isinstance(answer, QuerySet) or answer.model is not rows.model or not one_row_per_record(answer):
        return False
    before, after = rows.query, answer.query
    return all(getattr(before, name) == getattr(after, name) for name in _ORDER) and all(
        getattr(before, name) == getattr(after, name) for name in ('annotations', 'extra'))


def conditions_of(rows):
    """The conditions that every one of ``rows`` meets. Rows that were put together with ``|`` have one, the whole of it."""
    where = rows.query.where
    return where.children if where.connector == AND and not where.negated else [where]


def _keeps_conditions(rows, answer):
    after = conditions_of(answer)
    return all(one in after for one in conditions_of(rows))


def asked_in(condition, text):
    """What of ``text`` a lookup asks for: the whole text or one of its words, in the spelling of a project's filter. '' for another value."""
    asked = getattr(condition, 'rhs', None)
    if not isinstance(asked, str) or not asked.strip():
        return ''
    folded = _folded(asked)
    return next((one for one in (text, *text.split()) if folded == _folded(one) or asked in (arabic_search_pattern(one), re.escape(one))), '')


def _folded(text):
    return ' '.join(normalize_arabic(text).split()).casefold()


def _answer(rows, text, ask, together):
    """``ask(rows, text)``, complete also where it looks among what was found, for the newest say.

    The texts may have been read for a part of the records only. That is enough for a condition that judges each
    record by itself, and too little where a query of the filter's own, run by now or inside the answer, uses it.
    """
    together.cut, together.used_in = False, []
    answer = ask(rows, text)
    if together.cut and _uses_what_it_found(answer, together):
        together.ask_everywhere()
        answer = ask(rows, text)
    return _in_other_languages(rows, text, answer, together.kept)


#: What asks for a part of a text. Another condition, such as ``=``, may ask for something that nobody typed.
ASKS_FOR_A_PART = {'contains', 'icontains', 'regex', 'iregex', 'startswith', 'istartswith', 'endswith', 'iendswith'}


def asks_for_a_part(condition, text):
    """What of ``text`` a lookup looks for inside a field, '' where it asks for something else."""
    fits = getattr(condition, 'lookup_name', None) in ASKS_FOR_A_PART and hasattr(condition.lhs, 'flatten')
    return asked_in(condition, text) if fits else ''


def _fields_asked(rows, answer, text):
    """The names of the record's own fields in which the conditions that ``answer`` adds to ``rows`` look for ``text``."""
    def own(alias):
        join = answer.query.alias_map.get(alias)
        if join is None or not join.parent_alias:
            return join is not None
        link = join.join_field
        return link.concrete and link.remote_field.parent_link and own(join.parent_alias)

    names, left = set(), [one for one in conditions_of(answer) if one not in conditions_of(rows)]
    while left:
        one = left.pop()
        if isinstance(one, WhereNode):
            left += () if one.negated else one.children
        elif asks_for_a_part(one, text):
            names.update(column.target.name for column in one.lhs.flatten() if isinstance(column, Col) and own(column.alias))
    return names


_wider = []


def widen_list_search(wider):
    """``wider(rows, answer, text, kept)`` gives what the project's filter found for ``text``, or more; ``dlux.linked_texts`` gives it."""
    _wider[:] = [wider]


def _in_other_languages(rows, text, answer, kept):
    """``answer`` with what the texts in the site's other languages find: those of the records, whatever the project's
    filter names, and those of linked records in the fields that it names."""
    if not isinstance(rows, QuerySet) or not _only_narrows(rows, answer) or not _keeps_conditions(rows, answer):
        return answer
    if answer.query.is_empty():
        return answer
    for wider in _wider:
        answer = wider(rows, answer, text, kept)
    if more := list_text_q(rows.model, text, _fields_asked(rows, answer, text)):
        if (within := _without_the_text(rows, answer, text)) is not None:
            more &= Q(pk__in=within.order_by().values('pk'))
        return _drawn_like(answer, rows.filter(Q(pk__in=answer.order_by().values('pk')) | more))
    return answer


def _asks_for(condition, text):
    """Does a lookup ask for ``text``, itself or in a query inside it? ``PkIn`` is how DjangoLux says what it found."""
    if isinstance(condition, WhereNode):
        return any(_asks_for(one, text) for one in condition.children)
    left, right = getattr(condition, 'lhs', condition), getattr(condition, 'rhs', None)
    inside = left.query if isinstance(left, Exists) else right
    if isinstance(inside, Query):
        return _asks_for(inside.where, text)
    return isinstance(left, PkIn) or bool(asked_in(condition, text))


def _besides(condition, text):
    """What ``condition`` asks besides ``text``, None where that is nothing. A condition that nobody can place holds as it is."""
    if not isinstance(condition, WhereNode):
        return None if _asks_for(condition, text) else condition
    if condition.negated:
        return condition
    others = [_besides(one, text) for one in condition.children]
    if condition.connector != AND:
        return None if any(one is None for one in others) else WhereNode(others, condition.connector)
    others = [one for one in others if one is not None]
    return WhereNode(others, AND) if others else None


def _asks_one_thing(condition):
    """Does ``condition`` hold no two that both have to be met?"""
    return not isinstance(condition, WhereNode) or not condition.negated and (
        len(condition.children) == 1 or condition.connector == OR) and all(map(_asks_one_thing, condition.children))


def _without_the_text(rows, answer, text):
    """The records that meet what the project's filter asks besides ``text``. None: nothing else."""
    before = conditions_of(rows)
    added = [one for one in conditions_of(answer) if one not in before]
    others = [left for one in added if (left := _besides(one, text)) is not None]
    # The only one asks for the text, in whatever form the filter put it.
    if not others or (len(added) == 1 and _asks_one_thing(added[0])):
        return None
    within = answer.all()
    within.query.where = WhereNode([*before, *others], AND)
    # A record that is linked to nothing may be found by its own texts.
    within.query.promote_joins(set(within.query.alias_map))
    return within


def _uses_what_it_found(answer, together):
    if not isinstance(answer, QuerySet):
        return True
    query = answer.query.clone()
    try:
        query.get_compiler(answer.db).as_sql()
    except EmptyResultSet:
        pass
    return any(one is not query for one in together.used_in)


def search_by_words(rows, text, ask, request=None):
    """The records of ``rows`` with every word of ``text``, for a view that reads its search text itself.

    ``ask(rows, text)`` is the view's own condition. With ``request`` the address, or else the choice of the
    person, may ask for the exact text.
    """
    text = str(text or '').strip()
    if not text:
        return rows
    match = match_in_force(getattr(request, 'GET', None), starting_match() or EXACT, request)
    return _search(rows, text, ask, match)[0]


# The records that miss one word
#####################################################################
class _MissesOne(Expression):
    """0 or 1 for a record of ``found``. Only the smaller of its two parts is named in the SQL."""

    def __init__(self, found):
        super().__init__(output_field=IntegerField())
        few_miss = len(found.near) < len(found.full)
        self.part, self.of_part = PkIn(tuple(found.near) if few_miss else found.full), int(few_miss)

    def get_source_expressions(self):
        return [self.part]

    def set_source_expressions(self, expressions):
        self.part, = expressions

    def as_sql(self, compiler, connection):
        if not self.part.keys:
            return str(1 - self.of_part), []
        sql, params = compiler.compile(self.part)
        return f'CASE WHEN {sql} THEN {self.of_part} ELSE {1 - self.of_part} END', params

    def get_group_by_cols(self):
        return self.part.column.get_group_by_cols()


def _condition_in(rows):
    """``(place, WordsFound)`` among the conditions that every one of ``rows`` meets, else ``(None, None)``."""
    where = rows.query.where if isinstance(rows, QuerySet) and not rows.query.combinator else None
    if where is not None and where.connector == AND and not where.negated:
        for place, one in enumerate(where.children):
            if isinstance(one, Exact) and isinstance(one.lhs, WordsFound):
                return place, one.lhs
    return None, None


def with_near(rows):
    """``rows`` and the records that miss one word, told apart by ``dlux_near``.

    The rows come back as they are where a row is not one whole record, where their order is SQL of
    its own, and where they were read already, maybe with something the view put on the records.
    """
    place, found = _condition_in(rows)
    if (found is None or not found.near or NEAR in rows.query.annotations or not one_row_per_record(rows)
            or rows.query.extra_order_by or rows._result_cache is not None):
        return rows
    rows = rows.all()
    rows.query.where.children[place] = Exact(found.taking_near(), True)
    return rows.annotate(**{NEAR: _MissesOne(found)})


def without_near(rows):
    """The rows of ``with_near()`` without the records that miss a word."""
    place, found = _condition_in(rows)
    if found is None or NEAR not in rows.query.annotations:
        return rows
    rows = rows.all()
    rows.query.where.children[place] = Exact(found.of_full(), True)
    return rows


def full_count(table):
    """How many records of ``table`` hold every word; None where its rows are not told apart."""
    rows = table.data.data
    if not isinstance(rows, QuerySet) or NEAR not in rows.query.annotations:
        return None
    known = getattr(table, '_dlux_full', None)
    if known is None or known[0] is not rows:
        known = table._dlux_full = rows, without_near(rows).count()
    return known[1]


def full_first(rows):
    """``rows`` in their order, those with every word before those that miss one."""
    query = rows.query
    if NEAR not in query.annotations:
        return rows
    first = NEAR if query.standard_ordering else f'-{NEAR}'
    if query.extra_order_by:
        return rows.extra(order_by=[first, *query.extra_order_by])
    return rows.order_by(first, *_own_terms(query))


def _has_full_first(rows):
    order = rows.query.extra_order_by or rows.query.order_by
    return bool(order) and order[0] in (NEAR, f'-{NEAR}')


def near_row(table, row):
    """``(opens, word)`` for a row of ``table``, or a record: the word that it misses, '' for none, and whether
    the group of those that miss one begins with it on this page."""
    record, rows, page = getattr(row, 'record', row), table.data.data, table.paginated_rows
    known = getattr(table, '_dlux_near', None)
    if known is None or known[0] is not rows or known[1] is not page:
        found = _condition_in(rows)[1] if isinstance(rows, QuerySet) and NEAR in rows.query.annotations else None
        first = next((one.pk for one in page.data if one.pk in found.near), None) if found and _has_full_first(rows) else None
        known = table._dlux_near = rows, page, found, first
    _rows, _page, found, first = known
    key = getattr(record, 'pk', None)
    if found is None or key not in found.near:
        return False, ''
    return key == first, found.words[found.near[key]]


def page_of_near(rows, paginate, not_found):
    """A page of ``paginate(rows)``, the ``paginate_queryset`` of a list view with a table.

    The view counts the records with every word, the table also those that miss one. So the later pages of
    the table are none of the view, which would answer that there is no such page.
    """
    try:
        return paginate(rows)
    except not_found:
        near = with_near(rows)
        if near is rows:
            raise
        return paginate(full_first(near))


# In a FilterSet
#####################################################################
def _search_filters(filterset):
    from django_filters import CharFilter

    return [one for name, one in filterset.filters.items()
            if name in SEARCH_NAMES and isinstance(one, CharFilter) and not one.exclude]


def _only_looks_up(one):
    """Is ``one`` a filter that leaves out what a lookup does not match, whatever the other rows are? A project's own
    may look for the newest among the rows it is given."""
    from django_filters import OrderingFilter

    return (one.method is None and 'filter' not in one.__dict__ and not isinstance(one, OrderingFilter) and all(
        getattr(type(one), name).__module__.startswith('django_filters.') for name in ('filter', 'get_method')))


def _after_search(filterset, search, rows):
    """``(among, sure)``: ``rows`` after the filters that follow ``search``, as far as these are known to only leave
    records out, and whether that holds for every one that has a value."""
    from django_filters.constants import EMPTY_VALUES

    among, sure, after = rows, True, False
    for name, value in getattr(filterset.form, 'cleaned_data', {}).items():
        one = filterset.filters.get(name)
        if after and one is not None and name not in SEARCH_NAMES and value not in EMPTY_VALUES:
            if _only_looks_up(one) and isinstance(rows, QuerySet) and not rows.query.annotations:
                among = one.filter(among, value)
            else:
                sure = False
        after = after or one is search
    return among, sure


def filter_by_words(filterset, rows, filter_queryset, request=None):
    """``filter_queryset(filterset, rows)`` of django-filter, with the search field asked word by word.

    ``request`` is the one of the page, for a FilterSet that was given only some of the address.
    """
    match = match_of(filterset, request)
    if not match:
        return filter_queryset(filterset, rows)
    fields = _search_filters(filterset)
    filterset.dlux_search = SearchNote(match, (), '', '')
    # A page asks one search for its count, its rows and more: it keeps what it read of the texts of files.
    kept = request.__dict__.setdefault('dlux_texts_read', {}) if getattr(request, 'method', '') in ('GET', 'HEAD') else None

    def asking(one, ask):
        def search(rows, value):
            if not isinstance(value, str) or not value:
                return ask(rows, value)
            among, sure = _after_search(filterset, one, rows)
            # A filter that nobody knows may leave the database few records to look into, and reading all texts would
            # take longer.
            found, *note = _search(rows, value, ask, match, kept if sure else None, among)
            filterset.dlux_search = SearchNote(match, *note, value[:MAX_TEXT])
            return found
        return search

    # ``method=`` leaves a ``filter`` on the object itself; without it that is the one of the class.
    own = [(one, one.__dict__.get('filter')) for one in fields]
    for one, _own in own:
        one.filter = asking(one, one.filter)
    try:
        return filter_queryset(filterset, rows)
    finally:
        for one, before in own:
            if before is None:
                del one.filter
            else:
                one.filter = before
