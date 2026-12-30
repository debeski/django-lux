"""Second labels: the text of a short field in the site's other languages.

The one place that reads and writes the table ``SecondLabel``. A caller hands in records it may
show already; which of their fields the person may see is asked here. How a field takes part is
set in System Settings, "Tables and data", and a model may give a start or a ban::

    class Office(models.Model):
        dlux_second_labels = {'name': 'suggest', 'code': False}

Contract: docs/second-labels.md.
"""

import hashlib
import logging
import re
import threading
import time
import unicodedata
from contextlib import contextmanager
from functools import lru_cache

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db import models, router, transaction
from django.db.models import Case, Q, When
from django.db.models.signals import post_delete, post_save

from .system.constants import SENSITIVE_FIELD_PARTS
from .system.table_columns import AS_THE_SITE, normalize_tables_config, second_label_setting
from .text import one_line

logger = logging.getLogger('dlux')

OFF, BY_HAND, SUGGEST, AUTOMATIC = 'off', 'hand', 'suggest', 'auto'
#: The longest field that takes part, and the longest text.
MAX_LENGTH = 1000
#: Apps whose own fields do not take part, but for these and the names of people.
OWN_APPS = frozenset({'dlux', 'admin', 'auth', 'contenttypes', 'sessions'})
OWN_FIELDS = {'dlux.profile': ('tagline',), 'dlux.scope': ('name',)}
#: The names of a person. No word list knows people, so nothing is added to these by itself.
PERSON_NAMES = ('first_name', 'last_name')
_KEYS_AT_ONCE = 500


# --- the original a text was written for ---------------------------------------

#: Folding of rule 1, written out here on purpose and never to change: each stored digest goes by it.
_FOLD_1 = {
    **str.maketrans({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ٱ': 'ا', 'ة': 'ه', 'ى': 'ي', 'ـ': None}),
    **dict.fromkeys(range(0x064B, 0x0653)),
}


def _rule_1(text):
    text = unicodedata.normalize('NFC', str(text or ''))
    folded = ' '.join(text.split()).casefold().translate(_FOLD_1)
    return hashlib.blake2b(folded.encode(errors='surrogatepass'), digest_size=16).hexdigest()


#: Better folding is a rule 2 beside this one: a text is compared by the rule it was written with.
_RULES = {'1': _rule_1}
_RULE = '1'


def digest(text):
    return f'{_RULE}:{_RULES[_RULE](text)}'


def fits(stored, text):
    """Was a text with the digest ``stored`` written for the original ``text``, whatever its case, spaces and vowel marks?"""
    rule, _colon, made = stored.partition(':')
    return rule in _RULES and _RULES[rule](text) == made


_ARABIC = re.compile('[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff]')
_LATIN = re.compile('[A-Za-z\u00c0-\u024f\u1e00-\u1eff]')
_ARABIC_SCRIPT = ('ar', 'fa', 'ur', 'ps', 'ku', 'ckb', 'ug', 'sd')


def _letters(text):
    return [letter for letter in str(text or '') if letter.isalpha()]


def _in_arabic_script(language):
    return language.split('-')[0] in _ARABIC_SCRIPT


def language_of(text, page, other_than=''):
    """The likely language of an original: its letters tell Arabic from the others, among those it is the page's. '' without a letter.

    ``other_than`` is a language that has a text of its own beside the original.
    """
    letters = _letters(text)
    if not letters:
        return ''
    arabic = len(_ARABIC.findall(''.join(letters)))
    mostly = 2 * arabic >= len(letters)
    likely = [page] if mostly == _in_arabic_script(page) else []
    likely += ['ar' if mostly else 'en', 'ar' if arabic else 'en']
    return next((language for language in likely if language != other_than), likely[0])


def surely_in(text, languages):
    """The one of ``languages`` that an original is in without a doubt: Arabic or English, where no letter and no other language speaks against it. Else ''."""
    letters = _letters(text)
    for language, script in (('ar', _ARABIC), ('en', _LATIN)):
        alike = [code for code in languages if _in_arabic_script(code) == _in_arabic_script(language)]
        if letters and alike == [language] and all(map(script.match, letters)):
            return language
    return ''


#: A word, with what holds its parts together.
_WORD = re.compile("[^\\W_]+(?:['\u2019.&-][^\\W_]+)*")
#: How a text stands to the main language of its field.
RIGHT, TURNED, UNSURE = 'right', 'turned', 'unsure'


def _script(letter):
    return 'arabic' if _ARABIC.match(letter) else 'latin' if _LATIN.match(letter) else 'other'


def _script_of(language):
    return 'arabic' if _in_arabic_script(language) else 'latin'


def _same_everywhere(word):
    """Is ``word`` the same in every language: with a digit, of one or two letters, or up to five Latin capitals (60W, HP, IBM)?"""
    letters = _letters(word)
    return len(letters) < 3 or any(not one.isalpha() for one in word if one.isalnum()) or (
        len(letters) <= 5 and ''.join(letters).isupper() and all(map(_LATIN.match, letters)))


def languages_of(text, languages):
    """Those of ``languages`` that ``text`` may be in by the letters of its words: English and French share theirs. [] where these cannot tell."""
    # A vowel mark would divide a word.
    text = ''.join(one for one in unicodedata.normalize('NFC', str(text or '')) if one != '\u0640' and unicodedata.category(one)[0] != 'M')
    scripts = {_script(letter) for word in _WORD.findall(text) if not _same_everywhere(word) for letter in _letters(word)}
    return [code for code in languages if scripts == {_script_of(code)}]


def told(text, main, languages):
    """``(how, its languages)``: is ``text`` in the language ``main`` of its field (``RIGHT``), in another one of ``languages`` (``TURNED``),
    or can its letters not tell (``UNSURE``)? The script of the pill goes by the same rule."""
    its = languages_of(text, languages) if main in languages else []
    if main in its:
        return RIGHT, [main]
    return (TURNED, its) if its else (UNSURE, [])


def foreign_letters(main):
    """A pattern for the database: a letter that a text in another language than ``main`` has. Only such texts can be ``TURNED``."""
    return (_LATIN if _in_arabic_script(main) else _ARABIC).pattern


def original_language(text, page, main='', other_than=''):
    """The language of the original ``text``: the ``main`` one of its field unless the letters say another. Without a main one, ``language_of()``."""
    if not main or not _letters(text):
        return language_of(text, page, other_than)
    how, its = told(text, main, language_names())
    return main if how != TURNED else page if page in its else its[0]


def asleep(main, language, original):
    """Is a text in ``language`` one in the ``main`` language beside an ``original`` that is in it itself?

    It is kept for the day when the original is in another language again, and until then it is nowhere shown, found or counted.
    """
    return bool(main) and language == main and told(original, main, [main])[0] == RIGHT


# --- which fields take part ----------------------------------------------------

def owner(model, name):
    """``(holder, attribute)``: the model whose table has the column ``name``, and where a record of ``model`` keeps that table's key."""
    model = model._meta.concrete_model
    holder = model._meta.get_field(name).model._meta.concrete_model
    link = model._meta.pk if holder is model else model._meta.get_ancestor_link(holder)
    return holder, link.attname


def _key(holder, value):
    """The key of a record as the table has it: a UUID that was given as a text in capitals is the same one."""
    return str(holder._meta.pk.to_python(value))


@lru_cache(maxsize=None)
def declared_fields(model):
    """``{name: setting, or False for a ban}`` from ``dlux_second_labels`` of ``model`` and its parents. No child lifts a ban."""
    found = {}
    for cls in reversed(model.__mro__):
        for name, raw in (vars(cls).get('dlux_second_labels') or {}).items():
            if found.get(name) is not False:
                found[name] = False if raw is False else second_label_setting(raw) or found.get(name)
    return {name: setting for name, setting in found.items() if setting is not None}


def why_not(model, name):
    """Why the field ``name`` of ``model`` cannot have second texts, as the end of a text's key (``second_label_no_…``). None: it can."""
    try:
        holder, _key = owner(model, name)
        field = model._meta.get_field(name)
    except (FieldDoesNotExist, AttributeError):
        return 'field'
    declared = declared_fields(model).get(name)
    if declared is False:
        return 'project'
    if not is_person_name(holder, name) and name not in OWN_FIELDS.get(holder._meta.label_lower, ()) and (
            holder._meta.app_label in OWN_APPS or name == getattr(holder, 'USERNAME_FIELD', None)):
        return 'own'
    if any(part in name.lower() for part in SENSITIVE_FIELD_PARTS):
        return 'secret'
    # A class of its own may hold anything: an address, a file's path, a text that the project locks.
    if type(field) is not models.CharField or field.choices or field.primary_key or not field.editable or len(holder._meta.pk_fields) > 1:
        return 'kind'
    if not field.max_length or field.max_length > MAX_LENGTH:
        return 'long'
    from .sealing import is_sealed_field
    from .utils.activity_log import logs_field_values

    if is_sealed_field(holder, name):
        return 'secret'
    if declared is None and not logs_field_values(holder):
        return 'private'
    if _translated_by_project(holder, name):
        return 'translated'
    return None


def is_person_name(holder, name):
    from django.contrib.auth import get_user_model

    return name in PERSON_NAMES and holder is get_user_model()


def _is_own(holder, name):
    return holder._meta.app_label in OWN_APPS or is_person_name(holder, name)


def longest(model, name):
    """How long a second text of the field may be: as the original in a field of DjangoLux; a project's may need more room than its original."""
    return model._meta.get_field(name).max_length if _is_own(owner(model, name)[0], name) else MAX_LENGTH


def tidy(model, name, text):
    """``text`` as it is stored for the field: one plain line in a field of DjangoLux, which others see beside their own pages."""
    return one_line(text) if _is_own(owner(model, name)[0], name) else str(text or '').strip()


def _translated_by_project(model, name):
    from django.conf import settings

    codes = {code.replace('-', '_') for code, _label in settings.LANGUAGES}
    return any(name == base or (name.startswith(f'{base}_') and name[len(base) + 1:] in codes)
               for base in getattr(model, 'translated_fields', None) or ())


#: How long work without a request, such as an import, goes by the setting it read.
_REMEMBERED_SECONDS = 5
_remembered = {}


def forget_setting():
    _remembered.clear()


def _remember(what, read):
    until, value = _remembered.get(what, (0, None))
    if time.monotonic() > until:
        value = read()
        _remembered[what] = time.monotonic() + _REMEMBERED_SECONDS, value
    return value


def _entries():
    """``tables_config.second_labels`` as it is in force: ``{model: {field: setting}}``."""
    return _tables().get('second_labels') or {}


def site_choice():
    """What the fields follow that are set "as the site": ``{'mode', 'main'}``. ``main`` is a language, or ``typed``."""
    given = _tables().get('second_label_site') or {}
    return {'mode': given.get('mode') or SUGGEST, 'main': given.get('main') or _default_language()}


def _default_language():
    from .middleware import memo_holder

    return _read_default_language() if memo_holder() is not None else _remember('default language', _read_default_language)


def _read_default_language():
    from .utils.config import get_system_config

    return get_system_config().get('default_language') or 'en'


def _filled_in(setting):
    """``setting`` of a field with what it takes from the whole site."""
    if setting['mode'] != AS_THE_SITE and 'main' in setting:
        return setting
    site = site_choice()
    return {**setting, 'mode': site['mode'] if setting['mode'] == AS_THE_SITE else setting['mode'], 'main': setting.get('main') or site['main']}


def _turned_on(tables):
    """``{(model, field)}``: what ``tables``, a normalized ``tables_config``, or the code of a model turns on."""
    entries = tables['second_labels']
    return {(key, name) for key, fields in entries.items() for name, setting in fields.items() if setting['mode'] != OFF} | {
        (model._meta.label_lower, name) for model in apps.get_models() for name, setting in declared_fields(model).items()
        if setting and setting['mode'] != OFF and name not in entries.get(model._meta.label_lower, {})}


def with_main_language(tables, language):
    """``tables``, a normalized ``tables_config``, with ``language`` written down as the main one where a field is on and nobody has chosen one.

    Another default language of the site would else turn the main language of every field, and nobody would see it.
    """
    if tables['second_label_site'].get('main') or not _turned_on(tables):
        return tables
    return {**tables, 'second_label_site': {**tables['second_label_site'], 'main': language}}


def keep_main_language(before, row, default_language=None):
    """The ``tables_config`` for ``row`` of the settings where its ``default_language`` takes the place of that of ``before``,
    with the main language that counted until then. None: nothing has to be written."""
    from .system.registry import db_group_applies

    if before is None or not before.is_configured or before.default_language == (default_language or row.default_language):
        return None
    # A stored group hides that of the project, so the whole one goes in.
    stored = db_group_applies('tables_config', row.tables_config, configured=True)
    tables = normalize_tables_config(row.tables_config if stored else _tables())
    kept = with_main_language(tables, site_choice()['main'])
    return None if kept is tables else kept


def main_languages(tables):
    """What of ``tables``, a normalized ``tables_config``, says the main language of a field."""
    return tables['second_label_site'].get('main'), {
        (key, name): setting['main'] for key, fields in tables['second_labels'].items() for name, setting in fields.items() if 'main' in setting}


def site_words():
    """The site's own words, ``tables_config.label_words``, for ``dlux.translations.words``."""
    return _tables().get('label_words') or ''


def _tables():
    from .middleware import memo_holder

    if memo_holder() is not None:
        from .utils.config import get_system_config

        tables = get_system_config().get('tables_config')
        return tables if isinstance(tables, dict) else {}
    return _remember('tables', _read_tables)


def _read_tables():
    """The same without the rest of the configuration. Runs in every save, so it makes no settings row and breaks no transaction."""
    from django.conf import settings

    from .system.registry import db_group_applies
    from .utils.config import expand_system_config_groups

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    try:
        row = SystemSettings.cached()
        if row is None:
            with transaction.atomic(using=router.db_for_read(SystemSettings)):
                row = SystemSettings.objects.filter(pk=1).first()
        tables = getattr(row, 'tables_config', None)
        if row is None or not db_group_applies('tables_config', tables, configured=row.is_configured):
            tables = expand_system_config_groups(getattr(settings, 'DLUX_CONFIG', None)).get('tables_config')
        return normalize_tables_config(tables)
    except Exception:
        logger.debug('The setting of second labels could not be read.', exc_info=True)
        return {}


def known_fields(model):
    """``{name: setting}`` for every field that somebody decided about, "off" included, with what it takes from the whole site.

    ``setting['main']`` is the main language, or ``typed``.
    """
    entries, found = _entries(), {}
    for one in (model._meta.concrete_model, *model._meta.all_parents):
        one = one._meta.concrete_model
        # A field of a parent table is kept, and set, under the parent.
        settings = {**{name: setting for name, setting in declared_fields(one).items() if setting}, **entries.get(one._meta.label_lower, {})}
        for name, setting in settings.items():
            try:
                if owner(model, name)[0] is one:
                    found[name] = _filled_in(setting)
            except (FieldDoesNotExist, AttributeError):
                continue
    return found


def fields_on(model):
    """``{name: setting}`` for the fields of ``model`` that have second texts now; ``setting['mode']`` is by hand, suggest or automatic.

    ``setting['main']`` is the main language, '' where whatever is typed counts, also because the site has that language no more.
    """
    found = {}
    for name, setting in known_fields(model).items():
        if setting['mode'] != OFF and why_not(model, name) is None:
            if is_person_name(owner(model, name)[0], name):
                setting = {'lists': [], **setting, 'mode': SUGGEST if setting['mode'] == AUTOMATIC else setting['mode']}
            found[name] = {**setting, 'main': setting['main'] if setting['main'] in language_names() else ''}
    return found


def main_of(model, name):
    """The main language of the field, '' without one."""
    return fields_on(model).get(name, {}).get('main', '')


def suggestions_offered():
    """Does a field of the site suggest texts? Without one, nobody needs a switch for it."""
    return len(language_names()) > 1 and any(
        setting['mode'] == SUGGEST for model in apps.get_models() for setting in fields_on(model).values())


def refuse_new(tables, before):
    """Take out of ``tables``, a normalized ``tables_config``, what turns on a field that cannot have second texts. What stood in ``before`` stays."""
    earlier = (before or {}).get('second_labels') or {}
    kept = {}
    for key, fields in tables['second_labels'].items():
        try:
            model = apps.get_model(key)
        except (LookupError, ValueError):
            kept[key] = fields  # Of an app that is not installed here.
            continue
        fields = {name: setting for name, setting in fields.items()
                  if setting['mode'] == OFF or name in earlier.get(key, {}) or why_not(model, name) is None}
        if fields:
            kept[key] = fields
    return {**tables, 'second_labels': kept}


# --- reading -------------------------------------------------------------------

def _table():
    return apps.get_model('dlux', 'SecondLabel')


def _type(model):
    from django.contrib.contenttypes.models import ContentType

    return ContentType.objects.get_for_model(model)


def _by_owner(model, names):
    """``{(holder, attribute): [name, …]}``, one question to the table for each."""
    groups = {}
    for name in names:
        groups.setdefault(owner(model, name), []).append(name)
    return groups


def _rows(user, records, names=None, languages=None):
    """``(place, row)`` for each text of ``records``, a list of one model. ``place`` is the record's in it.

    One query for each table that holds one of the fields, and for each 500 records. A field hidden from ``user`` is not there.
    """
    from .utils.authorization import hidden_fields

    if not records:
        return
    model = records[0].__class__
    on = fields_on(model)
    if not on:
        return
    wanted = (set(on) if names is None else set(on) & set(names)) - hidden_fields(user, model)
    for (holder, key), its in _by_owner(model, sorted(wanted)).items():
        rows = _table().objects.filter(content_type=_type(holder), field_name__in=its)
        if languages is not None:
            rows = rows.filter(language__in=languages)
        rows = rows.values('object_id', 'field_name', 'language', 'text', 'original_digest', 'original_language', 'by_person')
        keys, by_record = sorted({_key(holder, getattr(record, key)) for record in records}), {}
        for at in range(0, len(keys), _KEYS_AT_ONCE):
            for row in rows.filter(object_id__in=keys[at:at + _KEYS_AT_ONCE]):
                by_record.setdefault(row['object_id'], []).append(row)
        for place, record in enumerate(records):
            for row in by_record.get(_key(holder, getattr(record, key)), ()):
                yield place, row


def stored(user, records, names=None, language=None):
    """``{(place, name, language): row}`` for ``records`` of one model, also what does not fit its original any more.

    ``place`` is the record's in ``records``. A ``row`` is a dict: ``text``, ``by_person``, ``fits``, ``original_language`` and
    ``original_digest``, for ``fits()`` with another original than the record's.
    """
    records = list(records)
    mains = {name: setting['main'] for name, setting in fields_on(type(records[0])).items()} if records else {}
    return {
        (place, name, row['language']): {
            'text': row['text'], 'by_person': row['by_person'], 'original_language': row['original_language'],
            'original_digest': row['original_digest'], 'fits': fits(row['original_digest'], getattr(records[place], name))}
        for place, row in _rows(user, records, names, language and [language])
        # Nobody shows a field that the query left out, and it would be read record by record.
        if (name := row['field_name']) not in records[place].get_deferred_fields()
        and not asleep(mains[name], row['language'], getattr(records[place], name))}


def read(user, records, names=None, language=None):
    """``{(place, name): text}``: what to show in place of the original, in ``language`` or the page's. See ``stored()``."""
    from .translations import get_current_language_code

    rows = stored(user, records, names, language or get_current_language_code())
    return {(place, name): row['text'] for (place, name, _language), row in rows.items() if row['text'] and row['fits']}


# --- showing -------------------------------------------------------------------

_KEPT = '_dlux_second_texts'
_IN_MAIN = 'main'


def kept_texts(user):
    """What this request has read for ``user`` in the page's language: ``{(model, key): {name: (digest, text, main language of the field)}}``,
    and ``{(model, key, _IN_MAIN): {name: (digest, text)}}`` for the texts in the main language. A new dict without a request."""
    from .middleware import memo_holder
    from .translations import get_current_language_code

    holder = memo_holder()
    if holder is None:
        return {}
    return holder.__dict__.setdefault(_KEPT, {}).setdefault((getattr(user, 'pk', None), get_current_language_code()), {})


def read_ahead(user, records, kept=None):
    """Read the texts of ``records``, of any models, together. What shows them one by one then asks no more."""
    from .translations import get_current_language_code

    kept = kept_texts(user) if kept is None else kept
    by_model = {}
    for record in records:
        if isinstance(record, models.Model) and record.pk is not None and (record.__class__, record.pk) not in kept:
            by_model.setdefault(record.__class__, {}).setdefault(record.pk, record)
    for model, its in by_model.items():
        if not (on := fields_on(model)):
            continue
        kept.update({(model, key): {} for key in its})
        keys, page = list(its), get_current_language_code()
        for at, row in _rows(user, list(its.values()), languages={page, *(setting['main'] for setting in on.values() if setting['main'])}):
            name, main = row['field_name'], on[row['field_name']]['main']
            if row['text'] and row['language'] == page:
                kept[model, keys[at]][name] = row['original_digest'], row['text'], main
            if row['text'] and row['language'] == main:
                kept.setdefault((model, keys[at], _IN_MAIN), {})[name] = row['original_digest'], row['text']


def forget_read():
    """What this request has read is no longer what is stored."""
    from .middleware import memo_holder

    if (request := memo_holder()) is not None:
        request.__dict__.pop(_KEPT, None)


def _texts_of(user, record, kept):
    """``{name: (digest, text, main)}``: what is there for ``record``, whatever its originals are now."""
    kept, place = kept_texts(user) if kept is None else kept, (record.__class__, record.pk)
    if place not in kept:
        if record.pk is None or not fields_on(record.__class__):
            return {}
        logger.debug('The second texts of %s #%s are read alone.', record._meta.label, record.pk)
        read_ahead(user, [record], kept)
    return kept[place]


def _shows(kept, original):
    """The text of ``kept``, one of ``_texts_of()``, where it may stand in the place of ``original`` on this page. Else ''."""
    from .translations import get_current_language_code

    made, text, main = kept
    return text if fits(made, original) and not asleep(main, get_current_language_code(), original) else ''


def say(user, record, name, kept=None):
    """The field ``name`` of ``record`` in the page's language, else as it is. The caller asks whether ``user`` may see it."""
    original = getattr(record, name, '')
    its = _texts_of(user, record, kept).get(name) if isinstance(record, models.Model) else None
    return its and _shows(its, original) or original


def _in_main(user, record, name, kept=None):
    """The text of ``record`` in the main language of its field ``name`` that fits its original, '' without one."""
    kept = kept_texts(user) if kept is None else kept
    _texts_of(user, record, kept)
    made, text = kept.get((type(record), record.pk, _IN_MAIN), {}).get(name, ('', ''))
    return text if fits(made, getattr(record, name)) else ''


def _main_row(user, record, name):
    """``(main language, how the original stands to it, the text in it that fits)``; ``('', …)`` for a field without one, or hidden from ``user``."""
    from .utils.authorization import hidden_fields

    main = main_of(type(record), name)
    if not main or name in hidden_fields(user, type(record)):
        return '', UNSURE, ''
    how = told(getattr(record, name), main, language_names())[0]
    return main, how, _in_main(user, record, name) if how != RIGHT else ''


def missing(user, record, name):
    """The main language of the field where the original of ``record`` is in another one and no text stands beside it. Else ''.

    It is worked out here each time, so it is right after an import, an ``update()`` and another setting.
    """
    main, how, text = _main_row(user, record, name)
    return main if how == TURNED and not text else ''


def lacks_main(user, record, name, main, kept=None):
    """``missing()`` as a yes or no for a record whose texts were read ahead; ``main`` is the main language of its field ``name``."""
    return told(getattr(record, name, ''), main, language_names())[0] == TURNED and not _in_main(user, record, name, kept)


def in_main(user, record, name):
    """The field ``name`` of ``record`` in its main language, whichever way round it was typed; else as it is. For an official print."""
    return _main_row(user, record, name)[2] or getattr(record, name, '')


def person_name(person, user=None, kept=None):
    """The full name of ``person``, a user, in the page's language where every part of it has a text there. Else as it is, never half and half.

    ``user`` is who reads it, else the one signed in.
    """
    from .middleware import get_current_user
    from .translations import get_current_language_code

    whole = person.get_full_name() if hasattr(person, 'get_full_name') else ''
    originals = {name: part for name in PERSON_NAMES if (part := getattr(person, name, ''))}
    # A project's own way of writing a name stays.
    if whole != ' '.join(originals.values()) or not isinstance(person, models.Model) or not fields_on(person.__class__):
        return whole
    page, languages, said = get_current_language_code(), list(language_names()), []
    for name, original in originals.items():
        text = say(get_current_user() if user is None else user, person, name, kept)
        if text == original and surely_in(original, languages) != page:
            return whole
        said.append(text)
    return ' '.join(said)


def text_of(user, record, kept=None):
    """``str(record)``; where that is just one of its fields, this field in the page's language."""
    written = str(record)
    if isinstance(record, models.Model):
        left_out = record.get_deferred_fields()  # What str() needs is there by now.
        for name, its in sorted(_texts_of(user, record, kept).items()):
            if name not in left_out and getattr(record, name) == written and (text := _shows(its, written)):
                return text
    return written


def site_languages():
    """``{code: {'name', 'dir', …}}`` of the site's languages."""
    from .middleware import memo_holder

    return _read_languages() if memo_holder() is not None else _remember('languages', _read_languages)


def _read_languages():
    from .utils.config import get_system_config

    return {code: {**language, 'name': language.get('name') or code, 'dir': language.get('dir') or 'ltr'}
            for code, language in (get_system_config().get('languages') or {}).items()}


def language_names():
    """``{code: name}`` of the site's languages."""
    return {code: language['name'] for code, language in site_languages().items()}


def letter_of(language):
    """The small sign of a language beside a text, the one of the pill."""
    return {'ar': '\u0639'}.get(language, language.upper())


def language_in_words(code, strings):
    """What a language is called in the language of ``strings``, else its own name."""
    return strings.get(f'second_label_language_{code}') or strings['second_label_language_other'].format(language=language_names().get(code, code))


def window_texts(user, record, strings):
    """``{name: {'note', 'others', 'missing'}}`` for the window of ``record``: how the text it shows came there, the field in the other
    languages below it, and a sentence where the text in its main language is missing."""
    from .translations import get_current_language_code
    from .utils.authorization import hidden_fields

    page, languages, by_field = get_current_language_code(), language_names(), {}
    model = type(record)
    mains = {name: setting['main'] for name, setting in fields_on(model).items() if name not in hidden_fields(user, model) | record.get_deferred_fields()}
    for (_place, name, language), row in stored(user, [record]).items():
        if row['text'] and row['fits'] and language in languages:
            by_field.setdefault(name, {})[language] = row

    def line(language, text, row=None):
        return {'language': language, 'label': languages.get(language, language), 'text': text, 'note': note(row)}

    def note(row):
        return '' if row is None or row['by_person'] else strings['second_label_by_itself']

    found = {}
    for name, main in mains.items():
        rows, original = by_field.get(name, {}), getattr(record, name)
        lacks = main and main not in rows and told(original, main, languages)[0] == TURNED
        if not rows and not lacks:
            continue
        here = rows.pop(page, None)
        others = [line(language, rows[language]['text'], rows[language]) for language in languages if language in rows]
        if here:
            others.insert(0, line(original_language(original, page, main) if main else here['original_language'], original))
        found[name] = {'note': note(here), 'others': others, 'missing': lacks and strings['second_label_missing'].format(
            language=language_in_words(main, strings)) or ''}
    return found


def shown(user, record, name, value):
    """``value``, which ``record`` has at its field ``name``: a text or a linked record in the page's language, all else as it is."""
    if isinstance(value, models.Model):
        return text_of(user, value)
    return say(user, record, name) if name in fields_on(record.__class__) else value


def written_for(model, name, language, text):
    """``(record key, text)``: what people wrote in ``language`` beside the same original ``text``, in any record, the newest first.

    Who may see which of the records, the caller has to ask.
    """
    made = [f'{rule}:{make(text)}' for rule, make in _RULES.items()]
    return _table().objects.filter(
        content_type=_type(owner(model, name)[0]), field_name=name, language=language, original_digest__in=made, by_person=True, outdated=False,
    ).exclude(text='').order_by('-pk').values_list('object_id', 'text')


def written_as(model, name, languages, text):
    """``(record key, digest of the original)``: the records beside whose original people wrote ``text`` itself in one of ``languages``, the newest
    first. See ``written_for()``."""
    return _table().objects.filter(
        content_type=_type(owner(model, name)[0]), field_name=name, language__in=languages, text__iexact=text, by_person=True, outdated=False,
    ).order_by('-pk').values_list('object_id', 'original_digest')


def other_names(user, records, names):
    """For each of ``records``, of one model and called ``names``, ``{(field, text)}``: what ``text_of()`` gives in place of its name, by the language of the page."""
    found, said, languages = [set() for _record in records], set(), language_names()
    for (place, name, language), row in sorted(stored(user, records).items(), key=lambda one: one[0]):
        if (row['text'] and row['fits'] and language in languages and (place, language) not in said
                and getattr(records[place], name) == names[place]):
            said.add((place, language))
            found[place].add((name, row['text']))
    return found


def search_q(model, term, asked=()):
    """The records of ``model`` with a text for ``term`` in any language of the site, as a ``Q``; None where there are none.

    Not in a field that is hidden from the signed-in person, nor in a text whose original has changed. For somebody who may
    not view the records only in the fields ``asked``, those that the page itself searches: the others show nowhere.
    """
    from .middleware import get_current_user
    from .utils.authorization import hidden_fields, may_with_records

    if not (on := fields_on(model)):
        return None
    user = get_current_user()
    names = set(on) - hidden_fields(user, model)
    if user is not None and not may_with_records(user, model, 'view'):
        names &= set(asked)
    return texts_q(model, names, term)


def texts_q(model, names, term, way=''):
    """The same for the fields ``names``, which may be paths, of the ``model`` that ``way`` leads to. The caller asks which are hidden."""
    from .utils.arabic import arabic_search_pattern
    from .utils.pk_in import PkIn

    pattern, found, by_path = arabic_search_pattern(term), Q(), {}
    for name in names if pattern else ():
        before, _between, name = name.rpartition('__')
        by_path.setdefault(before, []).append(name)
    for before, its in by_path.items():
        end = model
        for step in filter(None, before.split('__')):
            end = end._meta.get_field(step).related_model
        way_there = f'{way}{before}__' if before else way
        for (holder, link), names_of_it in _by_owner(end, sorted(set(its) & set(fields_on(end)))).items():
            texts = _that_hold(holder, pattern, term)
            # All of them, however many: a limit would lose records without a word.
            if keys := frozenset().union(*(texts.get(name, ()) for name in names_of_it)):
                found |= Q(PkIn(keys, way_there + link))
    return found or None


def keys_with(model, name, term):
    """``(attribute, keys)``: the table that has the field ``name`` of ``model`` has these records with a text for ``term``. ``attribute``: see ``owner()``."""
    from .utils.arabic import arabic_search_pattern

    (holder, link), pattern = owner(model, name), arabic_search_pattern(term)
    return link, frozenset(_that_hold(holder, pattern, term).get(name, ())) if pattern and name in fields_on(model) else frozenset()


def _that_hold(holder, pattern, term):
    """``{field: keys}`` of the records in the table of ``holder`` with a text for ``pattern``, that of ``term``. A search reads the texts once for all its terms."""
    from .text_index import labels
    from .utils.arabic import terms_asked_together
    from .utils.pk_in import PkIn

    together = terms_asked_together()
    everything = {} if together is None else together.kept
    kept, terms = everything.setdefault(('dlux.second_labels', holder), {}), {} if together is None else together.terms
    if pattern not in kept:
        asked = {pattern: term, **{one: other for one, other in terms.items() if one not in kept}}
        found = {one: {} for one in asked}
        rows = _table().objects.filter(
            content_type=_type(holder), language__in=list(language_names()), outdated=False, text__iregex='|'.join(asked))
        named = labels.named({**terms, **asked}, everything, rows.db)
        if named and None not in (ids := [named[1][one] for one in asked]):
            rows = rows.filter(PkIn(frozenset().union(*ids)))
        flags = {f'holds_{at}': Case(When(text__iregex=one, then=True), default=False, output_field=models.BooleanField())
                 for at, one in enumerate(asked)} if len(asked) > 1 else {}
        for key, name, *holds in rows.annotate(**flags).values_list('object_id', 'field_name', *flags):
            try:
                key = holder._meta.pk.to_python(key)
            except (ValidationError, TypeError, ValueError):
                continue  # Written for another kind of key.
            for one, held in zip(asked, holds or (True,)):
                if held:
                    found[one].setdefault(name, set()).add(key)
        kept.update(found)
    return kept[pattern]


# --- writing -------------------------------------------------------------------

#: Where a record keeps the texts that a person gave until the record itself is saved.
_WAITING = '_dlux_second_labels'
#: And the originals that they were given for, where the record has another one now.
_WRITTEN_FOR = '_dlux_second_originals'
#: The earlier original of a field whose text only changed places with one in another language.
_EXCHANGED = '_dlux_second_exchanged'


def hand_over(record, name, language, text, original=None):
    """Give ``record`` a person's text for its field ``name``; it is written after the record's own ``save()``. ``original``: see ``write()``."""
    record.__dict__.setdefault(_WAITING, {})[name, language] = tidy(type(record), name, text)
    record.__dict__.setdefault(_WRITTEN_FOR, {})[name, language] = original


def languages_kept(new, main, texts):
    """Those of ``texts``, ``{language: text}``, that stay right where only the places changed and ``new`` is the original now.

    Not the one that ``new`` is in: that text belongs to the earlier original. English or French, nobody may have said which.
    """
    its, made = told(new, main, language_names())[1], digest(new)
    its = [language for language in its if fits(made, texts.get(language, ''))] or its
    # Beside itself a text would say nothing.
    return [language for language, text in texts.items() if language not in (main, *its) and not fits(made, text)]


def exchanged(record, name, old):
    """Tell ``record`` that its field ``name`` held ``old``, which now comes as a text in another language: what fitted ``old`` still fits."""
    record.__dict__.setdefault(_EXCHANGED, {})[name] = old


def _keep_exchanged(record, name, old):
    (holder, key), new = owner(type(record), name), getattr(record, name)
    rows = _table().objects.filter(content_type=_type(holder), object_id=_key(holder, getattr(record, key)), field_name=name)
    fitting = {language: text for language, made, text in rows.values_list('language', 'original_digest', 'text') if fits(made, old)}
    rows.filter(language__in=languages_kept(new, main_of(type(record), name), fitting)).update(original_digest=digest(new), outdated=False)
    forget_read()


def pass_on(record, other):
    """Give the texts that wait at ``record`` to ``other``, which is the same record and will be saved in its place."""
    for name in (_WAITING, _WRITTEN_FOR, _EXCHANGED):
        other.__dict__.setdefault(name, {}).update(record.__dict__.pop(name, {}))


def waiting(record):
    """``{(name, language): text}`` that ``record`` still has to write."""
    return record.__dict__.get(_WAITING) or {}


def changes_waiting(record, update_fields=None):
    """``{name: {language: {'old', 'new'}}}``: what a ``save()`` of ``record`` changes in the texts of its fields."""
    written_for = record.__dict__.get(_WRITTEN_FOR) or {}
    given = {key: text for key, text in waiting(record).items() if update_fields is None or key[0] in update_fields}
    # An earlier original that is kept as a text is in the entry already, as the change of its field.
    kept = {key for key, text in given.items() if written_for.get(key) is not None and text == tidy(type(record), key[0], written_for[key])}
    on = fields_on(type(record)) if given else {}
    given = {key: text for key, text in given.items() if key[0] in on and language_of(getattr(record, key[0]), 'en')}
    found = {}
    for (holder, key), its in _by_owner(type(record), sorted({name for name, _language in given})).items():
        rows = _table().objects.filter(content_type=_type(holder), object_id=_key(holder, getattr(record, key)), field_name__in=its)
        old, of_people = {}, set()
        for name, language, text, by_person in rows.values_list('field_name', 'language', 'text', 'by_person'):
            old[name, language] = text
            if text and by_person:
                of_people.add((name, language))
        for (name, language), text in given.items():
            # What a kept one replaces stands nowhere else.
            if name in its and old.get((name, language), '') != text and not ((name, language) in kept - of_people):
                found.setdefault(name, {})[language] = {'old': old.get((name, language), ''), 'new': text}
    return found


#: Where a record keeps ``changes_waiting()`` for the activity log, which comes when the texts may be written already.
_CHANGES = '_dlux_second_changes'


def note_changes(record, update_fields=None):
    """Before a save. Nothing here may stop it."""
    record.__dict__.pop(_CHANGES, None)
    if record._state.adding or not waiting(record):  # The log keeps no values of a new record.
        return
    try:
        with transaction.atomic(using=router.db_for_read(_table())):
            record.__dict__[_CHANGES] = changes_waiting(record, update_fields)
    except Exception:
        logger.exception('The second texts of %s #%s are not in the log.', record._meta.label, record.pk)


def with_second_texts(details, record):
    """``details`` of a saved ``record``, for the activity log, with the texts that were changed with it.

    They stand under the key of their field, ``{'old', 'new', 'second': {language: {'old', 'new'}}}``, so that
    whatever hides the field hides them too. ``only_second`` is there where the field itself stayed as it was.
    """
    from .utils.activity_log import activity_log_value_text

    details = dict(details)
    for name, texts in record.__dict__.pop(_CHANGES, {}).items():
        same = activity_log_value_text(getattr(record, name))
        # Said here: a mask makes two values of a field look the same.
        details[name] = {**details.get(name, {'old': same, 'new': same, 'only_second': True}), 'second': texts}
    return details


def write(record, name, language, text, by_person=True, original=None):
    """Store ``text`` for the original that ``record`` has now, or for the ``original`` that it was written for: it is kept then, and not shown.

    A person's text takes the row, an emptied one too, so that nothing is added there by itself.
    DjangoLux's own (``by_person=False``) never touches a row of a person, and without a text it is removed.
    An original without a letter, such as a number or a date, has no second text.
    """
    from .translations import get_current_language_code

    SecondLabel = _table()
    current = getattr(record, name)
    original = current if original is None else original
    text = tidy(type(record), name, text)
    page, main = get_current_language_code(), main_of(type(record), name)
    its_language = language_of(current, page) and original_language(original, page, main, other_than=language)
    holder, key = owner(type(record), name)
    where = {'content_type': _type(holder), 'object_id': _key(holder, getattr(record, key)), 'field_name': name, 'language': language}
    rows = SecondLabel.objects.filter(**where)
    if not its_language:
        text = ''
    forget_read()
    made = digest(original)
    new = {'text': text, 'original_digest': made, 'original_language': its_language, 'by_person': by_person,
           'outdated': not fits(made, current) or asleep(main, language, current)}
    if by_person:
        if text or rows.exists():
            SecondLabel.objects.bulk_create(
                [SecondLabel(**where, **new)], update_conflicts=True, unique_fields=list(where), update_fields=[*new, 'updated_at'])
    elif not text:
        rows.filter(by_person=False).delete()
    elif not rows.filter(by_person=False).update(**new, updated_at=_now()):
        SecondLabel.objects.bulk_create([SecondLabel(**where, **new)], ignore_conflicts=True)


def _now():
    from django.utils import timezone

    return timezone.now()


def _takes_part(model):
    # The models of a migration stand for a table as it was, maybe before this one was there.
    from django.contrib.auth import get_user_model

    return model._meta.apps is apps and (
        model._meta.app_label not in OWN_APPS or model._meta.concrete_model is get_user_model() or model._meta.label_lower in OWN_FIELDS)


def _saved(sender, instance, created=False, raw=False, update_fields=None, **kwargs):
    if sender._meta.label_lower == 'dlux.systemsettings':
        forget_setting()
        # In a migration it is a row as it was, without what ours remembers and maybe before our table.
        if not raw and sender._meta.apps is apps and _other_texts_count(instance):
            clean_later()
    if raw or not _takes_part(sender):
        return
    on = {name: setting for name, setting in fields_on(sender).items()
          if name not in instance.get_deferred_fields() and (update_fields is None or name in update_fields)}
    given = {key: waiting(instance).pop(key) for key in list(waiting(instance)) if update_fields is None or key[0] in update_fields}
    written_for = {key: (instance.__dict__.get(_WRITTEN_FOR) or {}).pop(key, None) for key in given}
    places = instance.__dict__.get(_EXCHANGED) or {}
    earlier = {name: places.pop(name) for name in list(places) if update_fields is None or name in update_fields}
    if not on:
        return
    given = {key: text for key, text in given.items() if key[0] in on}
    automatic = {name: setting for name, setting in on.items() if setting['mode'] == AUTOMATIC}
    if created and not given and not automatic:
        return
    if given or not created:
        with _apart(instance, tell=bool(given)):
            for name in on.keys() & earlier.keys():
                _keep_exchanged(instance, name, earlier[name])
            for (name, language), text in given.items():
                write(instance, name, language, text, original=written_for.get((name, language)))
            if not created:
                _mark_outdated(instance, [name for name in on if name not in automatic])
    if automatic:
        # By itself: a fault here must not take a person's text along.
        with _apart(instance):
            _renew_record(instance, automatic, new=created and not given)


def _other_texts_count(settings):
    """Did this save of the ``settings`` change a main language, or turn a field on whose records were saved without a look at their texts?
    Then the search has to learn which texts count."""
    before, now = (normalize_tables_config(tables) for tables in (settings.tables_before_save, settings.tables_config))
    changed = before != now and (main_languages(before) != main_languages(now) or _turned_on(now) - _turned_on(before))
    return bool(changed) and _table().objects.exists()


@contextmanager
def _apart(record, tell=False):
    """The ``record`` is stored already, so a fault with its texts must not undo it or break the transaction it is in."""
    try:
        with transaction.atomic(using=router.db_for_write(_table())):
            yield
    except Exception:
        logger.exception('The second texts of %s #%s were not stored.', record._meta.label, record.pk)
        if tell:
            _tell_not_stored()


def _tell_not_stored():
    from .middleware import get_current_request
    from .notifications import queue_flash_notification
    from .translations import get_strings

    queue_flash_notification(get_current_request(), {'level': 'error', 'message': get_strings()['second_label_not_stored']})


def _mark_outdated(record, names):
    """Bring ``outdated`` in line with the originals that ``record`` has now."""
    SecondLabel = _table()
    for (holder, key), its in _by_owner(type(record), names).items():
        rows = SecondLabel.objects.filter(content_type=_type(holder), object_id=_key(holder, getattr(record, key)), field_name__in=its)
        _correct(rows.values(*FOR_CORRECTION), lambda _key, name: getattr(record, name), type(record))


#: What ``_correct()`` has to know of a row.
FOR_CORRECTION = 'pk', 'object_id', 'field_name', 'language', 'original_digest', 'outdated'


def _correct(rows, original, model):
    """Set ``outdated`` of ``rows``, dicts, right; ``original(object_id, name)`` is the text in the record of ``model``."""
    wrong, mains = {True: [], False: []}, {name: setting['main'] for name, setting in fields_on(model).items()}
    for row in rows:
        text = original(row['object_id'], row['field_name'])
        counts = fits(row['original_digest'], text) and not asleep(mains.get(row['field_name']), row['language'], text)
        if counts is row['outdated']:
            wrong[not row['outdated']].append(row['pk'])
    for outdated, keys in wrong.items():
        if keys:
            _table().objects.filter(pk__in=keys).update(outdated=outdated)
    return len(wrong[True]) + len(wrong[False])


# --- records that go -----------------------------------------------------------

_gone = threading.local()


def _deleted(sender, instance, using=None, **kwargs):
    if not _takes_part(sender) or not known_fields(sender):
        return
    if not hasattr(_gone, 'keys'):
        _gone.keys = {}
    _gone.keys.setdefault((using, sender._meta.concrete_model), set()).add(_key(sender, instance.pk))
    # Asked for each time: a rollback drops what was asked for, and not the keys. They are looked up again before anything goes.
    transaction.on_commit(_remove_deleted, using=using, robust=True)


def _remove_deleted():
    keys, _gone.keys = getattr(_gone, 'keys', {}), {}
    for (using, model), its in keys.items():
        its = sorted(its)
        for at in range(0, len(its), _KEYS_AT_ONCE):
            _remove_orphans(model, its[at:at + _KEYS_AT_ONCE], using)


def _as_keys(model, keys):
    for key in keys:
        try:
            yield model._meta.pk.to_python(key)
        except (ValidationError, TypeError, ValueError):
            continue  # Written for another kind of key.


def _records(model, keys, using=None):
    """The records of ``keys`` that are there. One in the trash is."""
    return getattr(model, 'all_objects', model._base_manager).using(using).filter(pk__in=list(_as_keys(model, keys)))


def _remove_orphans(model, keys, using=None):
    """Remove the texts of those ``keys`` whose record is really gone; how many."""
    there = {str(key) for key in _records(model, keys, using).values_list('pk', flat=True)}
    gone = [key for key in keys if key not in there]
    return _table().objects.filter(content_type=_type(model), object_id__in=gone).delete()[0] if gone else 0


def clean():
    """Remove the texts whose record is gone and correct ``outdated``: what SQL, ``update()`` and a restore leave behind.

    A text of a model or a field that the code does not have (any more) stays: it may have been renamed.
    Returns ``(removed, corrected)``.
    """
    from django.contrib.contenttypes.models import ContentType

    SecondLabel = _table()
    removed = corrected = 0
    for kind in SecondLabel.objects.order_by().values_list('content_type', flat=True).distinct():
        content_type = ContentType.objects.filter(pk=kind).first()
        model = content_type.model_class() if content_type else None
        if model is None:
            continue
        rows, last = SecondLabel.objects.filter(content_type=kind), ''
        while keys := list(rows.filter(object_id__gt=last).order_by('object_id').values_list('object_id', flat=True).distinct()[:_KEYS_AT_ONCE]):
            last = keys[-1]
            removed += _remove_orphans(model, keys)
            corrected += _correct_page(model, rows.filter(object_id__in=keys), keys)
    return removed, corrected


def clean_later():
    """Let the worker do it soon, after what ``save()`` does not see: a restore, or another main language. Pages compare for themselves."""
    from .taskrunner import enqueue

    try:
        with transaction.atomic():
            enqueue('dlux.tasks.clean_second_labels', priority=-9)
    except Exception:
        logger.warning('The second texts are cleaned with the next nightly run.', exc_info=True)


def _correct_page(model, rows, keys):
    columns = {field.name for field in model._meta.concrete_fields}
    names = sorted(columns & set(rows.order_by().values_list('field_name', flat=True).distinct()))
    if not names:
        return 0
    originals = {str(row['pk']): row for row in _records(model, keys).values('pk', *names)}
    return _correct(rows.filter(field_name__in=names, object_id__in=list(originals)).values(*FOR_CORRECTION), lambda key, name: originals[key][name], model)


# --- numbers for the settings, the doctor and the backup -----------------------

def counts():
    """``{(model key, field): {'people', 'automatic', 'outdated'}}``, how many texts there are. Emptied ones do not count, nor those in the
    main language that wait beside an original."""
    from django.contrib.contenttypes.models import ContentType
    from django.db.models import Count

    rows = list(_table().objects.exclude(text='').order_by().values('content_type', 'field_name', 'language', 'by_person', 'outdated').annotate(
        texts=Count('pk')))
    kinds, found = ContentType.objects.in_bulk({row['content_type'] for row in rows}), {}
    mains = {key: {name: setting['main'] for name, setting in fields_on(model).items()}
             for key, kind in kinds.items() if (model := kind.model_class())}
    for row in rows:
        if (kind := kinds.get(row['content_type'])) is None:
            continue
        its = found.setdefault((f'{kind.app_label}.{kind.model}', row['field_name']), dict.fromkeys(('people', 'automatic', 'outdated'), 0))
        if not row['outdated'] or row['language'] != mains.get(row['content_type'], {}).get(row['field_name']):
            its['people' if row['by_person'] else 'automatic'] += row['texts']
            its['outdated'] += row['texts'] * row['outdated']
    return found


def lost_fields():
    """``{'app.model.field': number}``: texts of fields that the code does not have."""
    lost = {}
    for (key, name), numbers in counts().items():
        try:
            apps.get_model(key)._meta.get_field(name)
        except (LookupError, FieldDoesNotExist):
            lost[f'{key}.{name}'] = numbers['people'] + numbers['automatic']
    return lost


def rows_about(queryset, models_kept):
    """``queryset``, the texts of all records, without those of a model that is not among ``models_kept``."""
    from django.contrib.contenttypes.models import ContentType

    kinds = ContentType.objects.get_for_models(*models_kept).values()
    return queryset.filter(content_type__in=[kind.pk for kind in kinds])


def _renew_record(record, settings, new=False):
    """``renew_record()`` of ``dlux.automatic_labels``, which stands on this module; ``connect()`` puts it here."""


def connect(renew_record):
    """Called once from ``DluxConfig.ready()``."""
    global _renew_record
    from .utils.arabic import register_model_text_search

    _renew_record = renew_record
    register_model_text_search(search_q, in_lists=True)
    post_save.connect(_saved, dispatch_uid='dlux.second_labels.saved')
    post_delete.connect(_deleted, dispatch_uid='dlux.second_labels.deleted')
