"""What each settings step owns in the System Settings row, and how its keys are put there.

A key is a path: a column alone, or a column and the keys inside it. A step that is saved
replaces its own keys (``STEP_KEYS``); the rules in ``settings_rules`` may change a few more,
and an older copy of an owned column follows it (``MIRRORS``). Nothing else moves, and a key
this version does not know stays wherever it is found.
"""

from copy import deepcopy
from functools import lru_cache

from .constants import SETUP_STEP_SLUGS, SYSTEM_APP_CONFIG_NAMESPACE, TABLE_CONFIG_KEYS
from .defaults import (
    default_layout_config,
    default_profile_config,
    default_scanlink_config,
    default_titlebar_config,
)
from .normalizers import (
    homepage_config_legacy_values,
    normalize_entry_clipboard_config,
    search_config_legacy_values,
)
from .old_names import MOVED_SWITCHES, RENAMED_SWITCHES, settle_moved_switches
from .registry import get_setting_group, iter_setting_groups
from .signin import default_signin_config
from .table_columns import KEPT_KEYS
from .weather import default_weather_config

_PUBLIC_TITLEBAR_KEY = 'hide_on_public_unauthenticated_index'
_SEARCH_COPIES = ('global_search_mode', 'global_search_include_data')


def _inside(column, *keys):
    return tuple((column, key) for key in keys)


def _all_but(column, defaults, *left_out):
    return tuple((column, key) for key in defaults if key not in left_out)


STEP_KEYS = {
    'branding': (
        ('system_names',),
        ('logo',), ('logo_asset',), ('favicon',), ('favicon_asset',),
        *_inside('layout_config', 'footer_enabled', 'footer_text', 'footer_link_text', 'footer_link_url'),
    ),
    'languages': (('default_language',), ('language_config',)),
    'email': (('email_config',),),
    'security': (
        ('auth_config',), ('registration_config',), ('client_ip_config',), ('extra_config', 'signin'),
    ),
    'appearance': (
        ('default_theme',), ('theme_config',), ('typography_config',),
        *_inside('layout_config', 'table_edges', 'card_edges'),
    ),
    'titlebar': _all_but('titlebar_config', default_titlebar_config(), _PUBLIC_TITLEBAR_KEY, *_SEARCH_COPIES),
    'sidebar': (('sidebar_config',),),
    'bottom_bar': (('bottom_bar_config',),),
    'navbar': (('navbar_config',),),
    'ribbon': (
        ('ribbon_config',),
        *_inside('layout_config', *(key for key in default_layout_config() if key.startswith('ribbon_'))),
    ),
    'tables': (('tables_config',),),
    'layout': (
        *_inside('layout_config', 'default_form_density', 'default_modal_size', 'options_style', 'inplace_navigation'),
        ('options_style_rev',),
    ),
    # The titlebar still carries the older, opposite switch of the public page.
    'homepage': (('homepage_config',), ('titlebar_config', _PUBLIC_TITLEBAR_KEY)),
    'login_page': (('login_config',), ('login_logo_asset',), ('login_background_asset',)),
    'profile': _all_but('profile_config', default_profile_config(), 'allow_user_home_url'),
    'search': (('search_config',),),
    'notifications': (('notification_config',),),
    'logging': (('log_config',),),
    'backups': (('backup_config',),),
    'extras': (
        *_inside('extra_config', 'scanlink', 'entry_clipboard', 'weather', 'ocr'),
        ('extra_config', SYSTEM_APP_CONFIG_NAMESPACE, 'dlux.pdf'),
    ),
}

# The first setup saves every step, what a settings file brought beside them and the project's own settings.
SETUP_KEYS = (
    *(key for step in SETUP_STEP_SLUGS for key in STEP_KEYS[step] if key[0] != 'extra_config'),
    ('extra_config',),
    ('is_configured',),
)

# The column that counts, and the older copies written from it.
MIRRORS = {
    'homepage_config': (('home_url',), ('public_root_config',), ('profile_config', 'allow_user_home_url')),
    'search_config': _inside('titlebar_config', *_SEARCH_COPIES),
    'tables_config': (*_inside('layout_config', *TABLE_CONFIG_KEYS), ('tables_kept',)),
    'titlebar_config': tuple(old for old, (column, _name) in MOVED_SWITCHES if column == 'titlebar_config'),
}


def keys_of(steps):
    return tuple(key for step in steps for key in STEP_KEYS[step])


def columns_of(keys):
    return tuple(dict.fromkeys(key[0] for key in keys))


def _feature_shapes():
    """The features of ``extra_config`` that lose a key they do not know when they are normalized.

    The OCR and PDF options are not among them: their own code keeps what it does not know.
    """
    return {
        'scanlink': {**default_scanlink_config(), 'sites': []},
        'entry_clipboard': normalize_entry_clipboard_config({}),
        'weather': default_weather_config(),
        'signin': default_signin_config(),
    }


@lru_cache(maxsize=None)
def _json_columns():
    return frozenset(group.storage_field for group in iter_setting_groups())


@lru_cache(maxsize=None)
def _known_keys(column):
    group = get_setting_group(column)
    defaults = group.default_factory()
    kept = group.normalizer(defaults)
    return {key: value for key, value in defaults.items() if key in kept}


def _shape(column, *values):
    """The keys this version knows in ``column``: a dict with keys is looked into, anything else is one value."""
    known = {str(key) for value in values if isinstance(value, dict) for key in value}
    if column == 'ribbon_config':
        # Keyed by model; what is not a model's name is not ours.
        return {key: None for key in known if '.' in key}
    if column == 'extra_config':
        features = _feature_shapes()
        return {key: features.get(key) for key in known}
    # The older name of a switch goes when the new value has none.
    return _known_keys(column) | dict.fromkeys(RENAMED_SWITCHES.get(column, ()))


def _replaced(current, new, shape):
    """``new`` in the place of ``current``, which keeps what ``shape`` does not name."""
    if not isinstance(shape, dict) or not shape or not isinstance(new, dict):
        return deepcopy(new)
    result = dict(current) if isinstance(current, dict) else {}
    for key, inner in shape.items():
        if key in new:
            result[key] = _replaced(result.get(key), new[key], inner)
        else:
            result.pop(key, None)
    return result


def with_unknown_keys(column, current, new):
    """``new`` as the value of ``column``, with the keys of ``current`` that this version does not know."""
    return _replaced(current, new, _shape(column, new, current))


def value_at(value, path):
    """What a mapping holds under ``path``, and whether it holds anything there."""
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return value, False
        value = value[key]
    return value, True


def _shape_at(column, path):
    shape = _feature_shapes() if column == 'extra_config' else _shape(column)
    value, found = value_at(shape, path)
    return value if found else None


def _set_at(value, path, new, found, shape):
    result = dict(value) if isinstance(value, dict) else {}
    key, rest = path[0], path[1:]
    if rest:
        result[key] = _set_at(result.get(key), rest, new, found, shape)
    elif found:
        result[key] = _replaced(result.get(key), new, shape)
    else:
        result.pop(key, None)
    return result


def set_key(row, key, value, found=True):
    column, *path = key
    if path:
        setattr(row, column, _set_at(getattr(row, column), path, value, found, _shape_at(column, path)))
    elif column in _json_columns():
        setattr(row, column, with_unknown_keys(column, getattr(row, column), value))
    else:
        setattr(row, column, deepcopy(value))


def _plain_value(row, column):
    field = row._meta.get_field(column)
    value = field.value_from_object(row)
    # A file or an asset goes over by its name or number: the object belongs to the other row.
    return field.attname, value.name if hasattr(value, 'storage') else value


def key_value(row, key):
    column, *path = key
    if path or column in _json_columns():
        return value_at(getattr(row, column), path)
    return _plain_value(row, column)[1], True


def take_keys(row, source, keys):
    """Put what ``source`` holds under ``keys`` onto ``row``, and nothing else."""
    for key in keys:
        if len(key) > 1 or key[0] in _json_columns():
            set_key(row, key, *key_value(source, key))
        else:
            attname, value = _plain_value(source, key[0])
            setattr(row, attname, deepcopy(value))


def copy_of_row(row):
    """The row's values in an object of their own, so that changing one leaves the other."""
    return type(row)(**{
        attname: deepcopy(value)
        for attname, value in (_plain_value(row, field.name) for field in row._meta.concrete_fields)
    })


def copy_columns(target, source):
    for field in source._meta.concrete_fields:
        attname, value = _plain_value(source, field.name)
        setattr(target, attname, value)


def write_mirrors(row, column):
    """Bring the older copies of ``column`` in line with it; the columns that hold them."""
    if column == 'homepage_config':
        copies = homepage_config_legacy_values(row.homepage_config)
        row.home_url = copies['home_url']
        row.public_root_config = with_unknown_keys(
            'public_root_config', row.public_root_config, copies['public_root_config'])
        set_key(row, ('profile_config', 'allow_user_home_url'), copies['allow_user_home_url'])
    elif column == 'search_config':
        for name, value in search_config_legacy_values(row.search_config).items():
            set_key(row, ('titlebar_config', name), value)
    elif column == 'tables_config':
        for name in TABLE_CONFIG_KEYS:
            if name in row.tables_config:  # Not in a row that leaves them all to the project.
                set_key(row, ('layout_config', name), row.tables_config[name])
        kept = {name: deepcopy(row.tables_config[name]) for name in KEPT_KEYS if row.tables_config.get(name)}
        row.tables_kept = {**dict.fromkeys(KEPT_KEYS, {}), **kept} if kept else None
    elif column == 'titlebar_config':
        changed = settle_moved_switches({name: getattr(row, name) for name in (column, *columns_of(MIRRORS[column]))})
        for name, value in changed.items():
            setattr(row, name, value)
    return columns_of(MIRRORS[column])
