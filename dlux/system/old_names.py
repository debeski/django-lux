"""Settings that have a newer name, and how the old one is read.

Each source (config.json, ``DLUX_CONFIG``, an import, the stored row) is translated by itself,
before it meets another source or the defaults: after a merge the default stands under the new
name and hides what the source says under the old one. What is accepted, and until when, is in
docs/deprecation-countdown.md.
"""

from .booleans import parse_boolean

# Switches that are on by default, by the column that holds them: ``{old name: new name}``.
RENAMED_SWITCHES = {
    'backup_config': {'use_celery': 'run_in_background'},
}
# Switches that are on by default and stand in another column now: ``((old column, old name), (column, name))``.
# The old one is written with the new one, on or off, wherever the old column holds anything: that column is
# saved by a step of its own, and an earlier release reads the switch there after a rollback.
MOVED_SWITCHES = (
    (('sidebar_config', 'show_sections_manager'), ('titlebar_config', 'show_sections_button')),
)
# ``DLUX_CONFIG['reports']``, which is read as it stands (``dlux.reports.config``).
RENAMED_REPORT_KEYS = {'backup_use_celery': 'backup_run_in_background'}
# Each older name of a homepage setting, and where it stands in ``homepage_config``.
HOMEPAGE_NAMES = {
    'home_url': ('default_url',),
    'allow_user_home_url': ('allow_user_override',),
    'public_root': ('public', 'enabled'),
    'public_root_split_enabled': ('public', 'separate_url'),
    'public_root_url': ('public', 'url'),
    'public_root_theme': ('public', 'theme'),
    'public_root_title': ('public', 'title'),
    'public_root_meta_description': ('public', 'meta_description'),
    'public_root_modal_size': ('public', 'modal_size'),
    'show_titlebar_on_public': ('public', 'show_titlebar'),
}
PUBLIC_PAGE_KEYS = {name: path[1] for name, path in HOMEPAGE_NAMES.items() if path[0] == 'public'}
# The older names of the search inside ``titlebar_config``, and the keys of ``search_config`` that say the same.
SEARCH_NAMES = {
    'global_search_mode': ('enabled', 'display_mode'),
    'global_search_include_data': ('include_data',),
}
# Settings that do nothing any more: this one, which is ``public.show_sidebar`` in ``homepage_config``.
# They are accepted from every source, read as off, and named nowhere: not by the doctor, a review or the log.
WITHOUT_EFFECT = frozenset({'show_sidebar_on_public'})
REMOVED_IN = '1.26.0'


def settle_names(column, value, before=None):
    """``value`` with its switches under their new names, and the old name beside one that is off.

    An earlier release reads only the old name and takes a missing one for on, so that copy
    keeps the switch off after a rollback. The new name counts where both stand; ``before``,
    what the row held, tells a write that changed only the old one.
    """
    if not isinstance(value, dict):
        return value
    result = dict(value)
    for old, new in RENAMED_SWITCHES.get(column, {}).items():
        by_old, by_new = result.pop(old, None), result.get(new)
        if by_old is None and by_new is None:
            continue
        on = parse_boolean(by_old if by_new is None else by_new, True)
        if by_old is not None and by_new is not None and isinstance(before, dict):
            was_on = parse_boolean(without_old_names(column, before).get(new), True)
            if on == was_on:
                on = parse_boolean(by_old, True)
        result[new] = on
        if not on:
            result[old] = False
    return result


def without_old_names(column, value):
    """``value`` with every switch under its new name only and nothing that is `WITHOUT_EFFECT`:
    what a review or a log entry shows."""
    settled = settle_names(column, value)
    if not isinstance(settled, dict):
        return settled
    moved = {name for (old_column, name), _new in MOVED_SWITCHES if old_column == column}
    if moved & settled.keys():
        settled = {name: item for name, item in settled.items() if name not in moved}
    if column == 'homepage_config' and isinstance(settled.get('public'), dict):
        settled['public'] = {name: item for name, item in settled['public'].items() if name != 'show_sidebar'}
    elif column == 'public_root_config':
        settled = {name: item for name, item in settled.items() if name not in WITHOUT_EFFECT}
    return {key: item for key, item in settled.items() if key not in RENAMED_SWITCHES.get(column, {})}


def switches_in_place(source, aliases):
    """``source``, a project's configuration or a settings file, with every moved switch in its new column only.

    The new name counts where both stand. ``aliases`` are the other names of a group; the switch goes
    into every group of its column that the source has, and into one of its own where there is none.
    """
    if not isinstance(source, dict):
        return source
    result = dict(source)

    def groups_of(column):
        return [name for name, group in result.items() if aliases.get(name, name) == column and isinstance(group, dict)]

    for (old_column, old), (column, new) in MOVED_SWITCHES:
        given = [name for name in groups_of(old_column) if result[name].get(old) is not None]
        if not given:
            continue
        on = parse_boolean(result[given[0]][old], True)
        for name in given:
            result[name] = {key: item for key, item in result[name].items() if key != old}
        targets = groups_of(column)
        if any(result[name].get(new) is not None for name in targets):
            continue
        for name in targets or [column]:
            result[name] = {**(result.get(name) or {}), new: on}
    return result


def moved_switches(columns):
    """What a stored row says about each moved switch, ``{(column, name): on}``: under the new name, else
    under the old one. ``columns`` maps the names of columns to their values."""
    said = {}
    for (old_column, old), (column, new) in MOVED_SWITCHES:
        for value, name in ((columns.get(column), new), (columns.get(old_column), old)):
            if isinstance(value, dict) and value.get(name) is not None:
                said[(column, new)] = parse_boolean(value[name], True)
                break
    return said


def settle_moved_switches(columns, before=None):
    """The columns of a row to change so that both names of each moved switch say the same.

    ``before``, what the row held, tells a write that changed only the old name; otherwise the new one
    counts. A column that holds nothing stays empty: it leaves its settings to the project.
    """
    changed = {}
    said, was = moved_switches(columns), moved_switches(before or {})
    for (old_column, old), (column, new) in MOVED_SWITCHES:
        on = said.get((column, new))
        if on is None:
            continue
        older, group = columns.get(old_column), columns.get(column)
        if before and isinstance(older, dict) and older.get(old) is not None:
            by_old, was_on = parse_boolean(older[old], True), was.get((column, new), True)
            if on == was_on != by_old:
                on = by_old
        for name, value, key in ((column, group, new), (old_column, older, old)):
            if isinstance(value, dict) and value and value.get(key) is not on:
                changed[name] = {**changed.get(name, value), key: on}
    return changed


def homepage_by_old_names(source):
    """What ``source`` says about the homepage under the older names, as a part of ``homepage_config``."""
    profile = source.get('profile_config')
    given = {name: profile[name] for name in ('allow_user_home_url',) if isinstance(profile, dict) and name in profile}
    given |= {name: source[name] for name in HOMEPAGE_NAMES if name in source}
    homepage = {}
    for name, value in given.items():
        *group, key = HOMEPAGE_NAMES[name]
        (homepage.setdefault(group[0], {}) if group else homepage)[key] = value
    return homepage


def _homepage_names_in(source, group_of):
    """The older homepage names that ``source`` is read by, as ``(place, name)``."""
    own = {name: group for name, group in source.items() if group_of(name) == 'homepage_config'}
    if not own:
        yield from (('', name) for name, value in source.items()
                    if name in HOMEPAGE_NAMES and not isinstance(value, dict))
        own = {name: group for name, group in source.items()
               if group_of(name) in ('public_root_config', 'profile_config')}
    for name, group in own.items():
        if not isinstance(group, dict):
            continue
        for old, (*outer, key) in HOMEPAGE_NAMES.items():
            current = group.get(outer[0]) if outer else group
            if old in group and not (isinstance(current, dict) and key in current):
                yield f'{name}.', old


def _search_names_in(source, group_of):
    """The older search names that ``source`` is read by, as ``(place, name)``."""
    own = [name for name in source if group_of(name) == 'search_config']
    for name in own or [name for name in source if group_of(name) == 'titlebar_config']:
        group = source[name]
        if isinstance(group, dict):
            yield from ((f'{name}.', old) for old, new in SEARCH_NAMES.items()
                        if old in group and not all(key in group for key in new))


def old_names_in(source, aliases):
    """``(old name, new name)`` of each setting that ``source``, a project's configuration, gives under
    its old name only. ``aliases`` are the other names of a group (``registry.get_config_aliases()``)."""
    def group_of(name):
        return aliases.get(name, name)

    found = [(f'{place}{old}', '.'.join(('homepage_config', *HOMEPAGE_NAMES[old])))
             for place, old in _homepage_names_in(source, group_of)]
    found += [(f'{place}{old}', ' and '.join(f'search_config.{key}' for key in SEARCH_NAMES[old]))
              for place, old in _search_names_in(source, group_of)]
    for (old_column, old), (column, new) in MOVED_SWITCHES:
        if not any(new in group for name, group in source.items() if group_of(name) == column and isinstance(group, dict)):
            found += [(f'{name}.{old}', f'{column}.{new}') for name, group in source.items()
                      if group_of(name) == old_column and isinstance(group, dict) and old in group]
    for name, group in source.items():
        if isinstance(group, dict):
            renamed = RENAMED_REPORT_KEYS if name == 'reports' else RENAMED_SWITCHES.get(group_of(name), {})
            found += [(f'{name}.{old}', new) for old, new in renamed.items() if old in group and new not in group]
    return found
