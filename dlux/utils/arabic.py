"""Arabic search normalization helpers.

Arabic free text is written with well-documented orthographic variance: the
alef hamza forms (ا/أ/إ/آ), final ya vs alef maqsura (ي/ى), ta marbuta vs ha
(ة/ه), regional consonant swaps such as Maghrebi ق↔غ for the "ga" sound,
optional diacritics/tatweel, Farsi keyboard look-alikes (ی/ک), and
Arabic-Indic vs ASCII digits. Exact `icontains` matching misses records whose
stored spelling differs from the typed search term.

Two complementary tools are provided:

- ``normalize_arabic(value)`` folds a string to one canonical form (for
  Python-side comparison, dedup keys, or a stored shadow column).
- ``arabic_search_q(term, fields)`` builds a ``Q`` that matches *unmodified*
  database values against every spelling variant of the term, by compiling the
  term into a case-insensitive regex whose confusable letters become character
  classes and whose letters may be separated by diacritics/tatweel. Backed by
  ``__iregex``, which Django supports on PostgreSQL, MySQL/MariaDB, and SQLite.

Typical FilterSet usage::

    from dlux.utils import arabic_search_q

    def filter_keyword(self, queryset, name, value):
        return queryset.filter(
            arabic_search_q(value, ["title", "keywords", "category__name"], model=queryset.model)
        )

Passing ``model`` also matches text kept outside the model's own fields that a
feature registered with ``register_model_text_search()`` — the OCR text of its
registered document files, when OCR and its search option are on (``dlux.ocr``).
"""
import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cached_property, reduce
from operator import or_

from django.db.models import Q

# Each group is one equivalence class; the FIRST character is the canonical
# fold target used by normalize_arabic(). Letter groups cover:
#  - alef with/without hamza/madda/wasla
#  - ya, alef maqsura, hamza-on-ya, Farsi yeh (mobile keyboards)
#  - waw with/without hamza
#  - ha vs ta marbuta
#  - qaf vs ghayn (Maghrebi/Libyan "ga" interchange)
#  - Arabic kaf vs Farsi keheh (mobile keyboards)
# Digit groups fold Arabic-Indic and Extended (Persian) digits onto ASCII.
ARABIC_EQUIVALENCE_GROUPS = (
    "اأإآٱ",  # ا أ إ آ ٱ
    "يىئی",        # ي ى ئ ی
    "وؤ",                    # و ؤ
    "هة",                    # ه ة
    "قغ",                    # ق غ
    "كک",                    # ك ک
    "0٠۰", "1١۱", "2٢۲", "3٣۳",
    "4٤۴", "5٥۵", "6٦۶", "7٧۷",
    "8٨۸", "9٩۹",
)

# Characters ignored entirely on both sides of a match: harakat/Quranic marks
# (U+064B–U+065F), superscript alef, tatweel, and the standalone hamza (often
# omitted or added inconsistently, e.g. بناء vs بنا).
_IGNORABLE_RANGE = "\u064B-\u065F\u0670\u0640\u0621"
_IGNORABLE_RE = re.compile(f"[{_IGNORABLE_RANGE}]")
#: Any run of them, in a pattern.
IGNORED = f"[{_IGNORABLE_RANGE}]*"

def _char_maps(groups):
    fold, variants = {}, {}
    for group in groups:
        for char in group:
            fold[char] = group[0]
            variants[char] = group
    return fold, variants

_DEFAULT_FOLD, _DEFAULT_VARIANTS = _char_maps(ARABIC_EQUIVALENCE_GROUPS)

_OTHERS = [char for char, first in _DEFAULT_FOLD.items() if char != first]
#: ``normalize_arabic()`` as the second and third argument of SQL's ``translate()``.
TRANSLATED = (''.join(_OTHERS) + ''.join(filter(_IGNORABLE_RE.match, map(chr, range(0x600, 0x700)))),
              ''.join(_DEFAULT_FOLD[char] for char in _OTHERS))


def normalize_arabic(value, *, groups=None):
    """Fold *value* to its canonical spelling.

    Confusable letters collapse to the first character of their equivalence
    group, digits become ASCII, and diacritics/tatweel/standalone hamza are
    removed. Non-Arabic characters pass through unchanged.
    """
    if not value:
        return ""
    fold = _DEFAULT_FOLD if groups is None else _char_maps(groups)[0]
    stripped = _IGNORABLE_RE.sub("", str(value))
    return "".join(fold.get(char, char) for char in stripped)


#: The article, alone or after "and" and "with", and as "for the" is written.
_ARTICLE = re.compile('{0}(?:(?:[وب]{0})?[اٱ]{0}ل|ل{0}ل){0}'.format(IGNORED))
#: Folded words that say nothing by themselves: the article and "and".
LITTLE_WORDS = frozenset({'ال', 'و'})


def without_article(word):
    """*word* without its Arabic article, or '' where it has none or fewer than three letters would be left."""
    article = _ARTICLE.match(word)
    rest = word[article.end():] if article else ''
    return rest if sum(map(str.isalpha, normalize_arabic(rest))) >= 3 else ''


def arabic_search_pattern(term, *, groups=None):
    """Compile *term* into a regex matching every orthographic variant.

    Each confusable character becomes its full equivalence class, other
    characters are regex-escaped literally, and any run of ignorable marks may
    appear between characters — so the stored value never needs normalizing.
    Returns ``""`` for an empty/ignorable-only term.
    """
    variants = _DEFAULT_VARIANTS if groups is None else _char_maps(groups)[1]
    parts = []
    for char in str(term or ""):
        if _IGNORABLE_RE.match(char):
            continue
        group = variants.get(char)
        parts.append(f"[{group}]" if group else re.escape(char))
    return IGNORED.join(parts)


def arabic_search_q(term, fields, *, groups=None, model=None):
    """Build an OR'd ``Q`` matching *term* (and its variants) in *fields*.

    Uses ``__iregex`` per field, so it behaves like a variant-aware
    ``icontains``. An empty term yields an empty ``Q`` (matches everything),
    mirroring how django-filter skips blank filter values. With ``model``, rows
    whose current OCR text matches are included too, and a field that ``model``
    keeps from the signed-in user (``dlux_field_permissions``) is not searched.
    """
    pattern = arabic_search_pattern(term, groups=groups)
    condition, fields = Q(), list(fields)
    if not pattern:
        return condition
    searched = fields if model is None else _shown(model, fields)
    if not searched and fields:
        condition = Q(pk__in=[])  # An empty condition would find everything.
    for field in searched:
        condition |= Q(**{f"{field}__iregex": pattern})
    if model is not None:
        condition |= model_text_q(model, term, searched)
    return condition


_field_rules = []


def follow_field_rule(hides):
    """``hides(model, path)`` says which fields ``arabic_search_q`` leaves out; ``dlux.utils.authorization`` gives it."""
    _field_rules[:] = [hides]
    return hides


def _shown(model, fields):
    return [field for field in fields if not any(hides(model, field) for hides in _field_rules)]


_together = ContextVar('dlux_search_terms', default=None)


class _Together:
    """The terms by their pattern, and in ``kept`` what a text search has worked out for them."""

    def __init__(self, terms, kept, rows):
        self.terms, self.patterns, self.kept = terms, tuple(terms), kept
        self._ask_rows, self._few, self.narrowed, self._everywhere = rows, {}, None, False
        #: Are the rare terms asked first, so that ``narrow()`` spares the others work?
        self.in_turn = False
        #: Was an answer given for a part of the records only, and the queries that used an answer.
        self.cut, self.used_in = False, []

    @cached_property
    def _rows(self):
        return self._ask_rows() if self._ask_rows else None

    def searches(self, model):
        """Are the records of ``model`` the ones that are searched, and not some that these are linked to?"""
        return self._rows is not None and self._rows.model._meta.concrete_model is model._meta.concrete_model

    def narrow(self, keys, terms=()):
        """From here on the answers, for ``terms``, have to be right for the records ``keys`` only; None takes it back."""
        self.narrowed = None if keys is None else frozenset(keys)
        self.patterns = tuple(self.terms) if keys is None else tuple(map(arabic_search_pattern, terms))

    def ask_everywhere(self):
        """From here on every answer has to be right for all records."""
        self._everywhere, self.in_turn = True, False
        self.narrow(None)

    def few(self, most, model):
        """The keys of the records that are searched. None where they are more than ``most``, not known, or not
        records of ``model``."""
        if self._everywhere or not self.searches(model):
            return None
        keys = self.narrowed
        if keys is None:
            if most not in self._few:
                found = frozenset(self._rows.order_by().values_list('pk', flat=True)[:most + 1])
                self._few[most] = found if len(found) <= most else None
            keys = self._few[most]
        self.cut = self.cut or keys is not None
        return keys


@contextmanager
def asked_together(terms, kept=None, rows=None):
    """While this runs, a registered text search may work out its answers for all ``terms`` at once.

    It keeps them in ``kept``, a dict that one request may hand in several times. ``rows()`` gives the records
    that are searched, or None: only for these does an answer have to be right.
    """
    by_pattern = {pattern: term for term in terms if (pattern := arabic_search_pattern(term))}
    together = _Together(by_pattern, {} if kept is None else kept, rows)
    before = _together.set(together)
    try:
        yield together
    finally:
        _together.reset(before)


def terms_asked_together():
    """What ``asked_together()`` holds in this thread, or None."""
    return _together.get()


_MODEL_TEXT_SEARCHES, _LIST_TEXT_SEARCHES, _TEXTS_TO_READ = [], [], []


def register_model_text_search(builder, to_read=None, in_lists=False):
    """Add ``builder(model, term) -> Q | None`` to ``model_text_q`` (once per builder).

    ``to_read(model, term)`` says which share of the texts, 0 to 1, it has to read for a term, None where it does
    not know before. ``in_lists``: the search box of every list asks it too, whatever the project's own filter
    looks into. It is called with a third argument, the names of the fields that the page itself searches.
    """
    if builder not in _MODEL_TEXT_SEARCHES:
        _MODEL_TEXT_SEARCHES.append(builder)
        if to_read is not None:
            _TEXTS_TO_READ.append(to_read)
        if in_lists:
            _LIST_TEXT_SEARCHES.append(builder)


def texts_to_read(model, term):
    """The largest share of its texts that a registered search has to read for ``term``, None where none knows."""
    return max((share for one in _TEXTS_TO_READ if (share := one(model, term)) is not None), default=None)


def list_text_q(model, term, asked=()):
    """What every search box of a list of ``model`` finds for ``term`` beside the project's filter, which asks the
    fields ``asked``, or an empty ``Q``."""
    return reduce(or_, filter(None, (builder(model, term, asked) for builder in _LIST_TEXT_SEARCHES)), Q())


def model_text_q(model, term, asked=()):
    """OR of the registered text searches for ``model``, beside a search in its fields ``asked``; an empty ``Q`` when none applies."""
    condition = Q()
    for builder in _MODEL_TEXT_SEARCHES:
        extra = builder(model, term, asked) if builder in _LIST_TEXT_SEARCHES else builder(model, term)
        if extra is not None:
            condition |= extra
    return condition
