"""Discover model-keyed table baselines without fetching rows or rendering pages."""

import logging

from django.urls import get_resolver

from .routes import _iterate_named_patterns, _root_urlconf_is_loading
from ..utils.table_columns import baseline_table_columns, configurable_table_columns
from ..utils.table_fields import declared_tables


logger = logging.getLogger('dlux')


def table_column_catalog(request=None, urlconf=None, stored=None):
    """Union columns across a model's table variants; log unsupported hosts.

    ``stored`` is the ``tables_config`` that the builder opens with: a sorting, an Excel file or
    a file's name in it may go by a path that is not offered by itself.
    """
    if _root_urlconf_is_loading():
        return []
    from ..translations import get_current_language_code, get_strings, resolve_model_label

    from ..utils.download_words import download_choices
    from ..utils.order_words import column_label, order_choices

    strings = get_strings(get_current_language_code(request))
    user = getattr(request, 'user', None)
    stored = stored if isinstance(stored, dict) else {}

    def chosen(part, key, name):
        entries = stored.get(part)
        entry = entries.get(key) if isinstance(entries, dict) else None
        names = entry.get(name) if isinstance(entry, dict) else None
        return names if isinstance(names, (list, tuple)) else ()

    found = {}

    def collect(table_class, route):
        try:
            with baseline_table_columns():
                table = table_class([])
            model = getattr(table._meta, 'model', None)
            if model is None or not getattr(table, 'dlux_table_enabled', False):
                logger.debug('Table catalog skipped %s: no model or Dlux rendering disabled.', route)
                return
            columns = configurable_table_columns(table)
            if not columns:
                return
            key = model._meta.label_lower
            from django.contrib.auth import get_user_model
            module = type(table).__module__
            is_system = (
                model._meta.app_label in {'dlux', 'auth', 'admin', 'contenttypes', 'sessions'}
                or model is get_user_model()
                or module == 'dlux' or module.startswith('dlux.')
            )
            entry = found.setdefault(key, {
                'key': key, 'label': str(resolve_model_label(model, strings=strings)),
                'columns': [], 'routes': [], 'is_system': False,
            })
            entry['is_system'] = entry['is_system'] or is_system
            if route and route not in entry['routes']:
                entry['routes'].append(route)
            known = {item['name'] for item in entry['columns']}
            for column in columns:
                if column.name not in known:
                    name = column.name
                    raw = str(column.header).strip() or str(
                        strings.get(f'table_columns_{name}') or name.replace('_', ' ').title()
                    )
                    entry['columns'].append({
                        'name': name, 'label': column_label(model, name, raw, strings), 'orderable': bool(column.orderable)})
                    known.add(column.name)
            choices = download_choices(
                table, strings, chosen('downloads', key, 'columns'), chosen('file_names', key, 'fields'))
            if 'downloads' not in entry:
                entry['downloads'] = choices
            else:
                merged = entry['downloads']
                for part in ('columns', 'files'):
                    offered = {field['name'] for field in merged[part]}
                    merged[part] += [field for field in choices[part] if field['name'] not in offered]
                # As with the sorting: only what is true for every table of the model.
                for part, value in choices['project'].items():
                    if part not in merged['differs'] and merged['project'][part] != value:
                        merged['differs'].append(part)
                        merged['project'][part] = None if part == 'files' else []
            sorting = order_choices(table, user, strings, chosen('columns', key, 'sorting'))
            if 'sorting' not in entry:
                entry['sorting'] = sorting
            else:
                merged = entry['sorting']
                offered = {field['name'] for field in merged['fields']}
                merged['fields'] += [field for field in sorting['fields'] if field['name'] not in offered]
                # Only what is true for every table of the model.
                merged['project'] = merged['project'] if merged['project'] == sorting['project'] else []
                merged['fixed'] = merged['fixed'] and sorting['fixed']
        except Exception:
            logger.warning('Table catalog skipped %s (%r).', route or 'a table', table_class, exc_info=True)

    try:
        candidates = list(_iterate_named_patterns(get_resolver(urlconf).url_patterns))
    except Exception:
        logger.warning('Table catalog could not enumerate URL patterns.', exc_info=True)
        candidates = []
    for pattern, route, _ in candidates:
        try:
            callback = pattern.callback
            view = getattr(callback, 'view_class', None)
            if view is None:
                continue
            from ..views.sections import DynamicModalManagerView
            if not (hasattr(view, 'get_table_class') or hasattr(view, 'table_class')
                    or issubclass(view, DynamicModalManagerView)):
                continue
            instance = view(**getattr(callback, 'view_initkwargs', {}))
            table_class = getattr(instance, 'table_class', None)
            if hasattr(instance, 'get_table_class'):
                instance.setup(request)
                table_class = instance.get_table_class()
            if table_class is None:
                if isinstance(instance, DynamicModalManagerView) and instance.show_table and instance.model:
                    from ..utils.discovery import get_model_classes
                    model = instance.model
                    table_class = get_model_classes(model._meta.model_name, app_label=model._meta.app_label)['table']
            if table_class is not None:
                collect(table_class, route)
        except Exception:
            logger.warning('Table catalog skipped route %s.', route, exc_info=True)

    try:
        from ..utils.sections import discover_section_models
        for section in discover_section_models():
            collect(section['table_class'], 'manage_sections')
    except Exception:
        logger.warning('Table catalog could not discover section tables.', exc_info=True)

    for model, classes in declared_tables().items():
        # Beside the tables of a route these may be variants that no page shows.
        if model._meta.label_lower not in found:
            for table_class in classes:
                collect(table_class, None)
    return sorted(found.values(), key=lambda item: (item['label'].casefold(), item['key']))
