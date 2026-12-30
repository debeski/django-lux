"""dlux.utils.order_words — the sorting of a table in plain words.

What the Tables and data step offers to sort a model by, and how a saved sorting is called there, in
the settings log and in the review of an import: "Date, newest first · Number, highest first".
"""
import ast
from functools import lru_cache

from django.apps import apps
from django.contrib.auth.models import AnonymousUser
from django.db.models import (
    BooleanField, CharField, DateField, DateTimeField, DecimalField, DurationField, FloatField, IntegerField, TextField,
    TimeField,
)
from django.utils.html import strip_tags

from ..translations import current_strings, get_current_language_code, get_strings, resolve_model_label
from .authorization import order_tells
from .table_order import SettingKeys, _is_link, _way

#: The kinds of values that have words of their own for the two directions: ``table_order_<kind>_up`` and ``_down``.
_KINDS = (
    (DateField, 'date'), (TimeField, 'time'), (DurationField, 'duration'), (BooleanField, 'bool'),
    ((IntegerField, FloatField, DecimalField), 'number'), ((CharField, TextField), 'text'),
)
KINDS = (*(kind for _classes, kind in _KINDS), 'other')
#: Parts of a name that say a text holds a number.
_NUMBER_NAMES = frozenset({'number', 'no', 'num', 'serial'})
#: Texts that are called a number and that nobody reads as one.
_NO_NUMBERS = frozenset({'phone', 'mobile', 'fax'})
_NAMES_OF_A_RECORD = ('name', 'title', 'label', 'code')


def kind_words(strings):
    """``{kind: [upwards, downwards]}`` in the language of ``strings``."""
    return {kind: [_text(strings, f'table_order_{kind}_{way}') for way in ('up', 'down')] for kind in KINDS}


def _text(strings, key):
    # A language without DjangoLux's own texts shows them in English.
    return str(strings.get(key) or get_strings('en').get(key, key))


@lru_cache(maxsize=None)
def _values(model, path):
    """``(kind, field, turned)`` of the values that ``path`` sorts ``model`` by; ``turned``: upwards shows the last ones first."""
    path, turned = path.removeprefix('-'), path.startswith('-')
    _empty, field, rest = _way(model._base_manager.all(), path)
    if field is None or rest:
        return 'other', None, turned
    if _is_link(field, path):
        # It goes by the order of its own model. Only a name is worth words of its own.
        order = field.related_model._meta.ordering
        if order and isinstance(order[0], str) and order[0] != '?':
            first = field.related_model._meta.get_field(order[0].removeprefix('-')) if '__' not in order[0] else None
            if isinstance(first, (CharField, TextField)) and not first.flatchoices:
                return 'text', None, turned != order[0].startswith('-')
        return 'other', None, turned
    while field.remote_field:
        field = field.target_field
    if field.flatchoices:
        return 'choice', field, turned
    return next((kind for classes, kind in _KINDS if isinstance(field, classes)), 'other'), field, turned


def _choice_ends(field, strings):
    """The labels that come first and last. Choices sort by what is stored, not by what is shown."""
    labels = {value: label for value, label in field.flatchoices if value not in (None, '')}
    try:
        first, last = min(labels), max(labels)
    except (TypeError, ValueError):
        return None
    pattern = _text(strings, 'table_order_choice_first')
    return [pattern.replace('{label}', str(strings.get(f'choice_{value}') or labels[value])) for value in (first, last)]


def _words(kind, field, strings):
    if kind == 'choice':
        return _choice_ends(field, strings) or kind_words(strings)['other']
    return [_text(strings, f'table_order_{kind}_{way}') for way in ('up', 'down')]


def _is_a_number(name, label):
    parts = set(name.split('_'))
    return not _NO_NUMBERS & parts and bool(_NUMBER_NAMES & parts or 'number' in label.casefold() or 'رقم' in label)


def column_label(model, name, raw, strings):
    """The header of a column in the language of ``strings``, by the keys that a drawn table looks it up with."""
    keys = (f'tbl_{model._meta.model_name}_{name}', f'label_{model._meta.model_name}_{name}',
            f'tbl_{name}', f'label_{name}', f'tbl_{raw}', f'label_{raw}', raw)
    return next((str(strings[key]) for key in keys if key in strings), raw)


def path_label(model, path, strings):
    """The labels of all steps of ``path``: "Department · Name"."""
    from .crud import resolve_detail_field_label

    labels = []
    for step in path.split('__'):
        try:
            field = model._meta.pk if step == 'pk' else model._meta.get_field(step)
        except Exception:
            field = None
        if field is not None:
            text = column_label(model, step, str(resolve_detail_field_label(model, field, strings=strings)), strings)
        else:
            text = column_label(model, step, _name_in_code(model, step) or _plain(step, strings), strings)
        labels.append(text[:1].upper() + text[1:])
        model = getattr(field, 'related_model', None) or model
    return ' · '.join(labels)


def list_label(model, name, strings):
    """What the lists of ``model`` call their column ``name``: also a field goes by a name of its own there. Else ``path_label()``."""
    own = _name_in_code(model, name)
    text = column_label(model, name, own, strings) if own else path_label(model, name, strings)
    return text[:1].upper() + text[1:]


def _name_in_code(model, name):
    """What a table of ``model`` calls its column ``name``; '' where the code says nothing but the name of the field."""
    from .table_fields import _classes

    try:
        plain = str(model._meta.get_field(name).verbose_name).casefold()
    except Exception:
        plain = ''
    columns = (table.base_columns.get(name) for table in _classes(model))
    names = (strip_tags(str(column.verbose_name or '')).strip() for column in columns if column)
    return next((own for own in names if own.casefold() not in ('', plain)), '')


def _plain(name, strings):
    return str(strings.get(f'label_{name}') or name.replace('_', ' ').capitalize())


@lru_cache(maxsize=None)
def _decides(model, path):
    """Is no later key ever asked, because no two records are equal here?"""
    path = path.removeprefix('-')
    if '__' in path:
        return False
    field = model._meta.pk if path == 'pk' else model._meta.get_field(path)
    return bool(field.primary_key or (field.unique and not field.null and not field.blank)
                or (isinstance(field, DateTimeField) and field.auto_now_add))


@lru_cache(maxsize=None)
def _hidden_from_some(model, path):
    """Does ``path`` go by a field that needs a permission? The code says so, so one answer holds."""
    return order_tells(AnonymousUser(), model._base_manager.all(), path)


@lru_cache(maxsize=None)
def _record_name(model):
    """The field that a linked record is sorted by when its model has no order by a name; '' when it has one, None without any."""
    order = model._meta.ordering
    texts = [field for field in model._meta.concrete_fields
             if isinstance(field, (CharField, TextField)) and not field.flatchoices and not field.remote_field]
    if order and isinstance(order[0], str) and order[0].lstrip('-') in {field.name for field in texts}:
        return ''
    by_name = {field.name for field in texts}
    return next((name for name in _NAMES_OF_A_RECORD if name in by_name), texts[0].name if texts else None)


def order_choices(table, user, strings, stored=()):
    """What an administrator may sort the model of ``table``, built without rows, by.

    ``fields``: the columns first, then the other fields of the model, and of ``stored`` what
    is neither and works all the same. ``project``: the order that the table's class names,
    where all of it can be told. ``fixed``: the code keeps the setting out.

    A field: ``name``, ``label``, ``kind``, and where they say something ``words`` in place of
    those of the kind, ``column``, ``turned`` (up and down change places), ``decides`` (later
    keys have no effect), ``digits`` (a number kept as text), ``some`` (hidden from some
    readers) and ``shown`` (works only while its column is shown).
    """
    from ..patches import _table_meta_value
    from .table_columns import configurable_table_columns

    model = table._meta.model
    keys = SettingKeys(table, user)
    columns = {column.name: column for column in configurable_table_columns(table)}
    fields, covered = {}, set()

    def offer(name, label, column=False):
        found = keys.look(name)
        if name in fields or found is None:
            return
        path = found.path
        try:
            kind, field, turned = _values(model, path) if path else ('other', None, False)
        except Exception:
            kind, field, turned = 'other', None, False
        entry = {'name': name, 'label': label, 'kind': kind}
        if kind == 'choice':
            words = _choice_ends(field, strings)
            entry.update({'words': words} if words else {'kind': 'other'})
        flags = {
            'column': column, 'turned': turned, 'shown': found.needs_column,
            'decides': bool(path) and _decides(model, path),
            'digits': kind == 'text' and field is not None and _is_a_number(name, label),
            'some': _hidden_from_some(model, path) if path else keys.tells(AnonymousUser(), found),
        }
        fields[name] = {**entry, **{flag: True for flag, on in flags.items() if on}}
        if path:
            covered.add(path.removeprefix('-'))

    for name, column in columns.items():
        raw = str(column.header).strip() or str(strings.get(f'table_columns_{name}') or name.replace('_', ' ').title())
        offer(name, column_label(model, name, raw, strings), column=True)
    for field in model._meta.concrete_fields:
        name = field.name
        if name in columns or getattr(field.remote_field, 'parent_link', False):
            continue
        if field.remote_field:
            inner = _record_name(field.related_model)
            if inner is None:
                continue
            name = f'{name}__{inner}' if inner else name
        if name not in covered:
            offer(name, path_label(model, field.name, strings))
    for alias in stored:
        name = str(alias).removeprefix('-')
        offer(name, path_label(model, name, strings))

    declared = [str(alias) for alias in table._meta.order_by or ()]
    for alias in declared:
        name = alias.removeprefix('-')
        offer(name, path_label(model, name, strings))
    told = all(alias.removeprefix('-') in fields for alias in declared)
    return {
        'fields': list(fields.values()), 'project': declared if told else [],
        'fixed': _table_meta_value(type(table), 'dlux_default_order', True) is False or table.orderable is False,
    }


def sorting_in_words(key, names, strings=None, headers=None):
    """The saved sorting ``names`` of the model ``key`` in one line. ``headers``: the header texts saved for that model."""
    strings = current_strings() if strings is None else strings
    if not names:
        return _text(strings, 'table_order_by_project')
    try:
        model = apps.get_model(key)
    except (LookupError, ValueError):
        model = None
    language = get_current_language_code()
    parts = []
    for alias in map(str, names):
        name, down = alias.removeprefix('-'), alias.startswith('-')
        kind, field, turned = 'other', None, False
        label = _plain(name, strings)
        if model is not None:
            label = list_label(model, name, strings)
            try:
                kind, field, turned = _values(model, name)
            except Exception:
                pass
        texts = (headers or {}).get(name) or {}
        texts = texts.get('labels') or {} if isinstance(texts, dict) else {}
        label = texts.get(language) or texts.get(language.split('-')[0]) or label
        parts.append(_text(strings, 'table_order_named').replace('{words}', _words(kind, field, strings)[down != turned])
                     .replace('{field}', str(label)))
    return ' · '.join(parts)


def sorting_changes(old, new, strings=None):
    """What two ``tables_config`` say differently about sorting: ``([(name, old, new), ...], old, new)``.

    The first is in words, one entry a table; the other two are the settings without any sorting.
    """
    strings = current_strings() if strings is None else strings
    before, after = _entries(old), _entries(new)
    changed = {key: (before.get(key, {}), after.get(key, {})) for key in sorted({*before, *after})}
    changed = {key: (was, now) for key, (was, now) in changed.items()
               if (was.get('sorting') or []) != (now.get('sorting') or [])}
    names = _table_names(changed, strings)
    lines = [(f"{_text(strings, 'table_columns_priority')} · {names[key]}", *(
        sorting_in_words(key, entry.get('sorting'), strings, entry.get('headers')) for entry in sides))
        for key, sides in changed.items()]
    return lines, _unsorted(old), _unsorted(new)


def _table_names(keys, strings):
    """``{key: name}`` of the tables, with the app where two have one name, and the key where that does not tell either."""
    models = {}
    for key in keys:
        try:
            models[key] = apps.get_model(key)
        except (LookupError, ValueError):
            pass
    plain = {key: str(resolve_model_label(models[key], strings=strings)) if key in models else key for key in keys}
    in_app = {key: f'{plain[key]} ({models[key]._meta.app_config.verbose_name})' if key in models else key for key in keys}
    return {key: next((names[key] for names in (plain, in_app) if list(names.values()).count(names[key]) == 1),
                      f'{plain[key]} ({key})') for key in keys}


def _entries(config):
    columns = config.get('columns') if isinstance(config, dict) else None
    return {key: entry for key, entry in columns.items() if isinstance(entry, dict)} if isinstance(columns, dict) else {}


def _unsorted(config):
    if not isinstance(config, dict) or not isinstance(config.get('columns'), dict):
        return config
    columns = {key: {name: value for name, value in entry.items() if name != 'sorting'} if isinstance(entry, dict) else entry
               for key, entry in config['columns'].items()}
    return {**config, 'columns': {key: entry for key, entry in columns.items() if entry}}


def logged_sorting_changes(change, strings=None, compare=sorting_changes):
    """``sorting_changes()`` of an entry of the settings log, which holds both sides as text. None: nothing about sorting.

    ``compare`` may take in more of the settings (``download_words.table_changes``).
    """
    sides = []
    for side in ('old', 'new'):
        text = change.get(side) if isinstance(change, dict) else None
        try:
            value = ast.literal_eval(text) if isinstance(text, str) and text else text
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            return None
        sides.append(value or {})
    lines, old, new = compare(*sides, strings)
    return (lines, old, new) if lines else None
