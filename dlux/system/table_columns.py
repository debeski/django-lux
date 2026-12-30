"""Normalize what the Tables and data step stores: the sparse, model-keyed columns, downloads, file names and second labels, and the site's own words for these."""

import re
from functools import lru_cache

from .booleans import parse_boolean
from .constants import TABLE_CONFIG_KEYS
from .normalizers import normalize_layout_config


_MODEL_KEY = re.compile(r'[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*\Z')
_COLUMN_KEY = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\Z')
_LANGUAGE_KEY = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,31}\Z')
#: The most fields that the default order of a table goes by.
MAX_ORDER_KEYS = 5
#: What a list can give as a file, in the order of its menu.
DOWNLOAD_KINDS = ('excel_page', 'excel_filtered', 'files_page')
#: What may stand in a file's name before the chosen fields.
NAME_PREFIXES = ('none', 'model', 'type', 'both', 'custom')
MAX_DOWNLOAD_COLUMNS = 60
MAX_NAME_FIELDS = 6
#: How a field gets its text in the site's other languages.
SECOND_LABEL_MODES = ('off', 'hand', 'suggest', 'auto')
#: In place of a mode, "as the whole site"; in place of a main language, "whatever somebody types on top".
AS_THE_SITE, AS_TYPED = 'site', 'typed'
MAX_WORD_LISTS = 20
#: The site's own words for these texts: lines, and letters in one text.
MAX_LABEL_WORDS, MAX_LABEL_WORD = 1000, 200
#: Keys that a release before 1.22 drops with its next save; ``SystemSettings.tables_kept`` holds a copy.
KEPT_KEYS = ('downloads', 'file_names', 'second_labels', 'second_label_site', 'label_words')
_ICON = re.compile(r'bi-[a-z0-9]+(?:-[a-z0-9]+)*\Z')


def _names(raw, most):
    return list(dict.fromkeys(name for name in raw if isinstance(name, str) and _COLUMN_KEY.fullmatch(name)))[:most]


def _by_model(raw, clean):
    found = {}
    for model, entry in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(model, str) and _MODEL_KEY.fullmatch(model) and isinstance(entry, dict) and (kept := clean(entry)):
            found[model] = kept
    return found


def _downloads(entry):
    """``offer`` and ``files`` empty say "nothing" and ``columns`` empty "those on screen", also where the table itself declares some; missing, the table decides."""
    kept = {}
    if isinstance(entry.get('offer'), (list, tuple)):
        kept['offer'] = [kind for kind in DOWNLOAD_KINDS if kind in entry['offer']]
    if isinstance(entry.get('columns'), (list, tuple)):
        names = _names(entry['columns'], MAX_DOWNLOAD_COLUMNS)
        if names or not entry['columns']:
            kept['columns'] = names
    files = entry.get('files')
    if files is not None:
        # Whatever stands there, a list: a choice never grows into "all".
        files = [files] if isinstance(files, str) else files
        kept['files'] = _names(files, MAX_DOWNLOAD_COLUMNS) if isinstance(files, (list, tuple)) else []
    return kept


def _file_names(entry):
    """The rule for the names of a model's files, nothing where it would say nothing."""
    text = entry.get('text')
    text = ' '.join(text.split())[:60] if isinstance(text, str) else ''
    prefix = entry.get('prefix') if entry.get('prefix') in NAME_PREFIXES else 'none'
    fields = entry.get('fields')
    fields = _names(fields, MAX_NAME_FIELDS) if isinstance(fields, (list, tuple)) else []
    if not fields and (prefix == 'none' or (prefix == 'custom' and not text)):
        return {}
    return {'prefix': prefix, 'text': text, 'fields': fields}


def second_label_setting(raw):
    """``{'mode': …}`` and, where somebody chose them, the ``main`` language and the word ``lists`` it asks. None without a mode, which may
    stand alone as a word."""
    raw = {'mode': raw} if isinstance(raw, str) else raw
    if not isinstance(raw, dict) or raw.get('mode') not in (*SECOND_LABEL_MODES, AS_THE_SITE):
        return None
    lists = raw.get('lists')
    return {'mode': raw['mode'], **_main_language(raw), **({'lists': _names(lists, MAX_WORD_LISTS)} if isinstance(lists, (list, tuple)) else {})}


def _main_language(raw):
    main = raw.get('main')
    return {'main': main} if isinstance(main, str) and _LANGUAGE_KEY.fullmatch(main) else {}


def _second_label_site(raw):
    """What the fields follow that say ``site``: a ``mode`` other than off, and the ``main`` language."""
    raw = raw if isinstance(raw, dict) else {}
    return {**({'mode': raw['mode']} if raw.get('mode') in SECOND_LABEL_MODES[1:] else {}), **_main_language(raw)}


def _second_labels(entry):
    settings = {name: second_label_setting(raw) for name, raw in entry.items() if isinstance(name, str) and _COLUMN_KEY.fullmatch(name)}
    return {name: setting for name, setting in settings.items() if setting}


def _label_words(raw):
    return _clean_words(raw) if isinstance(raw, str) else ''


@lru_cache(maxsize=4)
def _clean_words(raw):
    """The site's own words as one text, which costs a page nothing to carry along: a line of languages, then a line for each
    word with its text in each of them, all parted by tabs as a spreadsheet does."""
    codes, *lines = [[' '.join(cell.split()) for cell in line.split('\t')] for line in raw.splitlines()] or [[]]
    if len(set(codes)) < len(codes) or not all(map(_LANGUAGE_KEY.fullmatch, codes)):
        return ''
    kept = {}
    for cells in lines:
        cells = tuple(cell[:MAX_LABEL_WORD].strip() for cell in cells[:len(codes)])
        cells += ('',) * (len(codes) - len(cells))
        if sum(map(bool, cells)) > 1:
            kept[cells] = None
    return '\n'.join('\t'.join(cells) for cells in (codes, *list(kept)[:MAX_LABEL_WORDS])) if kept else ''


def normalize_tables_config(value):
    value = value if isinstance(value, dict) else {}
    raw_columns = value.get('columns')
    columns = {}
    if isinstance(raw_columns, dict):
        for model, overlay in raw_columns.items():
            if not isinstance(model, str) or not _MODEL_KEY.fullmatch(model):
                continue
            if not isinstance(overlay, dict):
                continue
            entry = {}
            if 'user_columns' in overlay:
                entry['user_columns'] = parse_boolean(overlay['user_columns'], True)
            for key in ('hidden', 'order'):
                raw = overlay.get(key)
                if not isinstance(raw, (list, tuple)):
                    continue
                names = list(dict.fromkeys(
                    name for name in raw
                    if isinstance(name, str) and _COLUMN_KEY.fullmatch(name)
                ))
                if names or not raw:
                    entry[key] = names
            raw_headers = overlay.get('headers')
            if isinstance(raw_headers, dict):
                headers = {}
                for name, raw_header in raw_headers.items():
                    if not isinstance(name, str) or not _COLUMN_KEY.fullmatch(name) or not isinstance(raw_header, dict):
                        continue
                    header = {}
                    if isinstance(raw_header.get('labels'), dict):
                        header['labels'] = {
                            code: label.strip()[:200]
                            for code, label in raw_header['labels'].items()
                            if isinstance(code, str) and _LANGUAGE_KEY.fullmatch(code)
                            and isinstance(label, str) and label.strip()
                        }
                    if 'icon' in raw_header and isinstance(raw_header['icon'], str):
                        icon = raw_header['icon'].strip()
                        if not icon or (len(icon) <= 80 and _ICON.fullmatch(icon)):
                            header['icon'] = icon
                    if header or not raw_header:
                        headers[name] = header
                if headers or not raw_headers:
                    entry['headers'] = headers
            raw_sorting = overlay.get('sorting')
            if isinstance(raw_sorting, (list, tuple)):
                sorting = []
                seen = set()
                for alias in raw_sorting:
                    if not isinstance(alias, str):
                        continue
                    name = alias.removeprefix('-')
                    if _COLUMN_KEY.fullmatch(name) and name not in seen:
                        sorting.append(alias)
                        seen.add(name)
                    if len(sorting) == MAX_ORDER_KEYS:
                        break
                if sorting or not raw_sorting:
                    entry['sorting'] = sorting
            if entry:
                columns[model] = entry
    layout = normalize_layout_config(value)
    return {
        **{key: layout[key] for key in TABLE_CONFIG_KEYS}, 'columns': columns,
        'downloads': _by_model(value.get('downloads'), _downloads),
        'file_names': _by_model(value.get('file_names'), _file_names),
        'second_labels': _by_model(value.get('second_labels'), _second_labels),
        'second_label_site': _second_label_site(value.get('second_label_site')),
        'label_words': _label_words(value.get('label_words')),
    }


def with_kept_tables(tables, kept):
    """``tables``, a stored ``tables_config``, with what an earlier release dropped from it: only such a one has not even the keys."""
    if not isinstance(kept, dict) or not isinstance(tables, dict):
        return tables
    lost = {name: kept[name] for name in KEPT_KEYS if name in kept and name not in tables}
    return {**tables, **lost} if lost else tables
