"""dlux.utils.download_words — the downloads, the file names and the second labels of a table in plain words, for the settings log and the review of an import."""
from django.apps import apps
from django.contrib.auth.models import AnonymousUser

from ..second_labels import language_in_words
from ..system.constants import record_visibility_column_names
from ..system.table_columns import AS_TYPED, DOWNLOAD_KINDS, KEPT_KEYS, second_label_setting
from ..translations import current_strings, get_current_language_code
from ..translations.words import site_entries, word_lists
from .authorization import hides_path
from .order_words import _table_names, _text, column_label, list_label, path_label, sorting_changes
from .page_tables import declared_downloads
from .record_values import can_be_shown


def _entries(config, key):
    entries = config.get(key) if isinstance(config, dict) else None
    return {model: entry for model, entry in entries.items() if isinstance(entry, dict)} if isinstance(entries, dict) else {}


def _fields(key, names, strings, label=path_label):
    try:
        model = apps.get_model(key)
    except (LookupError, ValueError):
        return ' · '.join(map(str, names))
    return ' · '.join(label(model, str(name), strings) for name in names)


def _offer(key, entry, strings):
    if 'offer' not in entry:
        return _text(strings, 'table_order_by_project')
    kinds = [_text(strings, f'download_{kind}') for kind in DOWNLOAD_KINDS if kind in entry['offer']]
    return ' · '.join(kinds) or _text(strings, 'download_nothing')


def _columns(key, entry, strings):
    if 'columns' not in entry:
        return _text(strings, 'table_order_by_project')
    names = entry['columns']
    return _fields(key, names, strings, list_label) if names else _text(strings, 'download_columns_shown')


def _files(key, entry, strings):
    if 'files' not in entry:
        return _text(strings, 'table_order_by_project')
    return _fields(key, entry['files'], strings) or _text(strings, 'download_nothing')


def _name(key, rule, strings):
    if not rule:
        return _text(strings, 'download_names_guess')
    model, kind = _text(strings, 'download_name_model'), _text(strings, 'download_name_type')
    before = {'model': [model], 'type': [kind], 'both': [model, kind], 'custom': [f"“{rule.get('text', '')}”"]}
    return ' · '.join([*before.get(rule.get('prefix'), []), *filter(None, [_fields(key, rule.get('fields') or [], strings)])])


def _second_label(setting, strings):
    """The mode and the main language of ``setting``, as far as it says them."""
    main = setting.get('main')
    return ' · '.join(filter(None, (
        'mode' in setting and _text(strings, f"second_label_{setting['mode']}"),
        main and (_text(strings, 'second_label_typed') if main == AS_TYPED else language_in_words(main, strings)))))


def _second_labels(key, entry, strings):
    said, names = [], {one['key']: one['label'] for one in word_lists(strings, get_current_language_code())}
    for name, setting in sorted(entry.items()):
        setting = second_label_setting(setting)
        if setting and setting['mode'] != 'off':
            lists = f" ({', '.join(names.get(key, key) for key in setting['lists'])})" if 'lists' in setting else ''
            said.append(f"{_fields(key, [name], strings)}: {_second_label(setting, strings)}{lists}")
    return ' · '.join(said) or _text(strings, 'second_label_off')


def _whole_site_changes(old, new, strings):
    """What the fields follow that are set "as the site", one line."""
    sites = [config.get('second_label_site') if isinstance(config, dict) else None for config in (old, new)]
    said = [_second_label(site, strings) if isinstance(site, dict) else '' for site in sites]
    if said[0] == said[1]:
        return []
    return [(_text(strings, 'second_label_whole_site').format(name=_text(strings, 'second_label_part')), *said)]


#: The key in ``tables_config``, the text that names the setting, and its value in words.
_SETTINGS = (
    ('downloads', 'download_title', _offer),
    ('downloads', 'download_columns', _columns),
    ('downloads', 'download_files', _files),
    ('file_names', 'download_names', _name),
    ('second_labels', 'second_label_part', _second_labels),
)


def download_changes(old, new, strings):
    """What two ``tables_config`` say differently about downloads, file names and second labels: ``[(name, old, new), ...]``."""
    lines = []
    for setting, title, words in _SETTINGS:
        before, after = _entries(old, setting), _entries(new, setting)
        sides = {key: [words(key, entries.get(key, {}), strings) for entries in (before, after)] for key in sorted({*before, *after})}
        changed = {key: said for key, said in sides.items() if said[0] != said[1]}
        names = _table_names(changed, strings)
        lines += [(f'{_text(strings, title)} · {names[key]}', *said) for key, said in changed.items()]
    return lines


#: More words than this are counted.
_WORDS_NAMED = 20


def _site_word_changes(old, new, strings):
    """The site's own words that went and that came, one line."""
    kept = [config.get('label_words') if isinstance(config, dict) else '' for config in (old, new)]
    sides = [dict.fromkeys(' = '.join(filter(None, entry.values())) for entry in site_entries(words)) if words and isinstance(words, str) else {}
             for words in kept]
    said = [[one for one in side if one not in other] for side, other in (sides, sides[::-1])]
    if not any(said):
        return []
    return [(_text(strings, 'second_label_words'), *(
        ' · '.join(its[:_WORDS_NAMED]) + (f' … ({len(its)})' if len(its) > _WORDS_NAMED else '') for its in said))]


def table_changes(old, new, strings=None):
    """``sorting_changes()`` with the downloads, the file names and the second labels among the lines, and out of the rest."""
    strings = current_strings() if strings is None else strings
    lines, *rest = sorting_changes(old, new, strings)
    rest = [{key: value for key, value in config.items() if key not in KEPT_KEYS} if isinstance(config, dict) else config
            for config in rest]
    return [*lines, *download_changes(old, new, strings), *_whole_site_changes(old, new, strings), *_site_word_changes(old, new, strings)], *rest


def download_choices(table, strings, stored=(), named=()):
    """What an administrator may choose for the downloads of ``table``, built without rows, and for the names of its files.

    ``kinds`` and ``project``, what the code of the table starts with (``offer``, ``columns``, ``files``); ``differs``,
    the parts of it in which the tables of a model differ; ``columns`` for an Excel file, those of the table first;
    ``files``, the file fields; ``names``: the ``fields`` for a file's name, the rule to ``start`` with and what the prefixes would say, None for a model without files.

    ``stored`` and ``named`` are the columns and the fields chosen so far: one that is not offered by itself, such as a
    field of a linked record, is listed where it works. An entry says ``column`` where the table shows it, ``some``
    where not everybody may see it and ``partly`` where not every table of the model shows it.
    """
    from ..files.specs import file_field_names, listed_file_fields
    from .file_names import starting_rule
    from .table_columns import configurable_table_columns
    from .table_fields import leads_through, path_of, shown_by_some

    model, files = table._meta.model, file_field_names(table._meta.model)
    kinds, declared, declared_files = declared_downloads(table)
    has_files = bool(listed_file_fields(model))
    listed_files = [name for name in listed_file_fields(model) if name in (declared_files or ()) or name not in (table._meta.exclude or ())]
    kept_back = {*(table._meta.exclude or ()), *(set(record_visibility_column_names()) - {'created_at', 'updated_at'}), 'scope'}
    fields = [field.name for field in model._meta.concrete_fields if not getattr(field.remote_field, 'parent_link', False)]
    shown = [(column.name, str(column.header).strip() or str(
        strings.get(f'table_columns_{column.name}') or column.name.replace('_', ' ').title()))
        for column in configurable_table_columns(table)]
    names = {name for name, _header in shown}
    partly = shown_by_some(type(table))

    def entry(name, label):
        flags = {'column': name in names, 'some': hides_path(AnonymousUser(), model, name),
                 'partly': leads_through(path_of(model, name), partly)}
        return {'name': name, 'label': label, **{flag: True for flag, on in flags.items() if on}}

    def listed(more, known=(), files=True):
        return [entry(name, path_label(model, name, strings)) for name in dict.fromkeys((*fields, *map(str, more)))
                if name not in known and name.partition('__')[0] not in kept_back and can_be_shown(model, name, files)]

    columns = [entry(name, column_label(model, name, header, strings)) for name, header in shown] + listed(
        (*declared, *stored), names | set(record_visibility_column_names()))
    start = starting_rule(model)
    # A number that the project works out itself is no field, and stands in the standard name all the same.
    worked_out = [entry(name, path_label(model, name, strings)) for name in start['fields'] if name not in fields]
    return {
        'kinds': [kind for kind in DOWNLOAD_KINDS if has_files or kind != 'files_page'],
        'differs': [],
        'project': {'offer': kinds, 'columns': declared, 'files': None if declared_files is None else [
            name for name in listed_files if name in declared_files]},
        'columns': columns,
        'files': [{'name': name, 'label': path_label(model, name, strings),
                   **({'some': True} if hides_path(AnonymousUser(), model, name) else {})} for name in listed_files],
        'names': {
            'fields': worked_out + listed(named, files=False),
            'start': start,
            'model': str(model._meta.verbose_name),
            'types': [path_label(model, name, strings) for name in files],
        } if files else None,
    }
