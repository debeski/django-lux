"""dlux.utils.second_label_choices — what the Tables and data step offers for the text of a field in the site's other languages."""
from django.apps import apps
from django.contrib.auth import get_user_model

from ..second_labels import AUTOMATIC, OFF, OWN_FIELDS, PERSON_NAMES, counts, declared_fields, is_person_name, language_names, owner, why_not
from ..system.table_columns import MAX_LABEL_WORD, MAX_LABEL_WORDS, SECOND_LABEL_MODES, normalize_tables_config
from ..translations import get_current_language_code
from ..translations.words import word_lists
from .activity_log import is_model_loggable
from .order_words import _table_names, path_label
from .users import is_scope_enabled


_OWN_LABELS = {'first_name': 'form_firstname', 'last_name': 'form_lastname', 'tagline': 'form_tagline', 'name': 'form_scope_name'}
_LIST_TEXTS = (
    'part', 'people', 'automatic', 'outdated', 'main', 'main_help', 'main_gone', 'typed', 'typed_help', 'how', 'site', 'same_as_site', 'as_project', 'change', 'own', 'for_site', 'follow', 'find',
    'show', 'show_on', 'show_names', 'show_own', 'show_proposals', 'show_all', 'none_shown', 'tick_names', 'look', 'looking', 'also_in', 'ticked',
    'ticked_hidden', 'turn_on', 'turn_off', 'clear', 'now', 'found_clear', 'found_part', 'found_few', 'found_codes', 'use', 'records', 'count',
    'counting', 'counted', 'counted_more', 'counted_none', 'show_records', 'newest', 'ask', 'ask_more', 'ask_now', 'failed')
_RECORD_TEXTS = (
    'fill', 'fill_first', 'fill_said', 'fill_turned', 'fill_part', 'fill_examples', 'fill_unknown', 'fill_unknown_hint', 'fill_now', 'fill_running',
    'fill_done', 'take', 'take_sure', 'take_now', 'take_done', 'failed')
_WORD_TEXTS = ('add', 'find', 'more', 'remove', 'half', 'full')


def second_label_texts(strings, default_language='en'):
    """The texts of ``table_columns/js/second_labels.js`` and ``automatic_labels.js``. ``default_language``: the main one until somebody chooses."""
    return {
        **{name: strings[f'second_label_{name}'] for name in _LIST_TEXTS}, 'by_project': strings['table_order_by_project'], 'cancel': strings['cancel'],
        'modes': [{'mode': mode, 'label': strings[f'second_label_{mode}'], 'help': strings[f'second_label_{mode}_desc']}
                  for mode in SECOND_LABEL_MODES],
        'language_names': {key.rpartition('_')[2]: text for key, text in strings.items() if key.startswith('second_label_language_')},
        'default_language': default_language,
        # A choice of one is none.
        'word_lists': strings['second_label_lists'], 'lists': lists if len(lists := word_lists(strings, get_current_language_code())) > 1 else [],
        'record_texts': {'cancel': strings['cancel'], **{name: strings[f'second_label_{name}'] for name in _RECORD_TEXTS}},
        'words': {'most': MAX_LABEL_WORDS, 'longest': MAX_LABEL_WORD, **{name: strings[f'second_label_words_{name}'] for name in _WORD_TEXTS}},
    }


# --- which fields are names ----------------------------------------------------

_ENDS = {'name', 'title', 'label', 'subject', 'caption'}
#: What makes of a ``name`` right behind it no text that a person thinks up.
_TECHNICAL = (
    'file', 'user', 'host', 'domain', 'model', 'field', 'table', 'column', 'original', 'path', 'url', 'app', 'class', 'template', 'short_code')
#: And the names of people: no word list knows any.
_OF_PEOPLE = ('first', 'last', 'middle', 'family', 'father', 'mother', 'full', 'grandfather', 'grandmother')


def is_a_title(name, languages=(), others=()):
    """Does the field ``name`` say by its name in the code that it holds a name or a title? ``others`` are the fields beside it: one with a
    language of the site in its name means that the project keeps both texts itself."""
    words, codes = name.lower().split('_'), {code.replace('-', '_') for code in languages}
    if words[-1] not in _ENDS or codes & set(words):
        return False
    before = '_'.join(words[:-1])
    if words[-1] == 'name' and any(before == one or before.endswith(f'_{one}') for one in (*_TECHNICAL, *_OF_PEOPLE)):
        return False
    return not any(other in (f'{name}_{code}', f'{code}_{name}') for other in others for code in codes)


# --- the list ------------------------------------------------------------------

def with_second_labels(catalog, strings, stored=None):
    """``(catalog, groups)``: the tables of the builder, each with the keys of its fields that can have second texts, and all these fields,
    grouped by the table that holds them.

    A field of a parent table stands once, under the parent, and its group says in ``also`` which other records have it. A field that cannot have one is
    there only while the setting ``stored`` turns it on, with the reason in ``no``. The first groups are DjangoLux's own: the names and the signature of
    people, and the scopes.
    """
    user, profile, scope = get_user_model(), apps.get_model('dlux', 'Profile'), apps.get_model('dlux', 'Scope')
    people = [(user, name) for name in PERSON_NAMES] + [(profile, name) for name in OWN_FIELDS['dlux.profile']]
    own = {*people, (scope, 'name')}
    entries, numbers, languages = normalize_tables_config(stored)['second_labels'], counts(), list(language_names())
    held, also = {}, {}

    def on(holder, name):
        return entries.get(holder._meta.label_lower, {}).get(name, {'mode': OFF})['mode'] != OFF

    def described(holder, name, reason=None):
        key, start = holder._meta.label_lower, declared_fields(holder).get(name)
        others = {field.name for field in holder._meta.get_fields()}
        return {
            'model': key, 'name': name, 'label': strings[_OWN_LABELS[name]] if (holder, name) in own else path_label(holder, name, strings),
            **({'start': start} if start else {}),
            **({'title': True} if not reason and is_a_title(name, languages, others) and (not start or start['mode'] != OFF) else {}),
            **({'lists': [], 'modes': [mode for mode in SECOND_LABEL_MODES if mode != AUTOMATIC]} if is_person_name(holder, name) else {}),
            **numbers.get((key, name), {}), **({'no': strings[f'second_label_no_{reason}']} if reason else {})}

    def put(model):
        """The fields of ``model`` under the tables that hold them; their keys."""
        its = []
        for field in model._meta.concrete_fields:
            holder, reason = owner(model, field.name)[0], why_not(model, field.name)
            if (holder, field.name) in own or not (reason is None or on(holder, field.name)):
                continue
            held.setdefault(holder, {}).setdefault(field.name, described(holder, field.name, reason))
            if holder is not model._meta.concrete_model:
                also.setdefault(holder, {})[model] = None
            its.append(f'{holder._meta.label_lower}.{field.name}')
        return its

    listed = []
    for entry in catalog:
        try:
            listed.append({**entry, 'second_labels': put(apps.get_model(entry['key']))})
        except LookupError:
            listed.append(entry)
    for model in apps.get_models():
        key = model._meta.label_lower
        if not model._meta.proxy and (key in entries or is_model_loggable(key, model._meta.app_label)):
            put(model)
        known = {field.name for field in model._meta.get_fields()}
        for name in entries.get(key, {}):
            if name not in known and on(model, name):
                held.setdefault(model, {})[name] = described(model, name, 'field')

    names = _table_names({model._meta.label_lower for model in (*held, *(one for its in also.values() for one in its), scope)}, strings)
    first = [
        {'key': 'people', 'label': strings['second_label_people_group'], 'fields': [
            described(model, name, why_not(model, name)) for model, name in people if why_not(model, name) is None or on(model, name)]},
        *([{'key': scope._meta.label_lower, 'label': names[scope._meta.label_lower], 'fields': [described(scope, 'name')]}] if is_scope_enabled() else []),
    ]
    groups = [
        {'key': holder._meta.label_lower, 'label': names[holder._meta.label_lower], 'fields': list(fields.values()),
         **({'also': [names[model._meta.label_lower] for model in also[holder]]} if holder in also else {})}
        for holder, fields in held.items()]
    return listed, [group for group in first if group['fields']] + sorted(groups, key=lambda group: (group['label'].casefold(), group['key']))
