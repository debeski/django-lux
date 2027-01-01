"""Validating and cleaning stored sidebar/navbar configuration."""


from .inference import _normalize_sidebar_labels, _plain_text
from .meta import HIDDEN_SIDEBAR_GROUP_KEYS, SYSTEM_ROUTE_META, _route_leaf
from .routes import _is_api_navigation_route, _is_configurable_system_url, known_route_names, unlisted_route_names
from ..system.constants import DISCOVERY_PROFILE_BOTTOM_BAR, DISCOVERY_PROFILE_NAVBAR, DISCOVERY_PROFILE_SIDEBAR
from ..system.menu_entries import clean_menu_entries


def _listable_route_names(profile):
    known = known_route_names()
    return None if known is None else known - unlisted_route_names(profile)


def _is_hidden_sidebar_url(url_name, allow_system_items=False):
    if not url_name or not isinstance(url_name, str):
        return False
    if _route_leaf(url_name) in SYSTEM_ROUTE_META:
        if allow_system_items and _is_configurable_system_url(url_name):
            return False
        return True
    namespace = url_name.split(':')[0] if ':' in url_name else ''
    if allow_system_items and _is_configurable_system_url(url_name):
        return False
    return namespace in HIDDEN_SIDEBAR_GROUP_KEYS


def _is_hidden_sidebar_entry(entry, allow_system_items=False):
    if not isinstance(entry, dict):
        return False

    url_name = entry.get('url_name')
    entry_id = entry.get('id')
    if not url_name and isinstance(entry_id, str):
        url_name = entry_id

    if _is_api_navigation_route(url_name, entry.get('url')):
        return True
    if allow_system_items and _is_configurable_system_url(url_name):
        return False

    group_key = entry.get('group_key')
    if group_key in HIDDEN_SIDEBAR_GROUP_KEYS:
        return True

    if _is_hidden_sidebar_url(url_name, allow_system_items=allow_system_items):
        return True

    if isinstance(entry_id, str) and _is_hidden_sidebar_url(entry_id, allow_system_items=allow_system_items):
        return True

    return False


def _sidebar_entry_route_is_missing(entry, known_routes):
    """True when the entry names a route the URLconf no longer defines.

    ``known_routes`` of ``None`` means the URLconf could not be read, so nothing
    is pruned. Manual links carry a literal ``url`` instead of a route name and
    are always kept.
    """
    if known_routes is None:
        return False
    url_name = entry.get('url_name')
    if not isinstance(url_name, str) or not url_name.strip():
        if str(entry.get('url') or '').strip():
            return False
        url_name = entry.get('id')
    url_name = url_name.strip() if isinstance(url_name, str) else ''
    return bool(url_name) and url_name not in known_routes


def _with_text_names(entry):
    """The entry with its names as texts: a settings file may give a number. None where one is a list or an object."""
    odd = {key: entry[key] for key in ('id', 'url_name') if entry.get(key) and not isinstance(entry[key], str)}
    if any(isinstance(name, (dict, list)) for name in odd.values()):
        return None
    return {**entry, **{key: _plain_text(name) for key, name in odd.items()}} if odd else entry


def _sidebar_entries(entries, allow_system_items=False, known_routes=None):
    def clean(entry, inner, _level):
        if not isinstance(entry, dict):
            return []
        entry = _with_text_names(entry)
        if entry is None:
            return []
        cleaned = dict(entry)

        if entry.get('kind', 'item') == 'group':
            cleaned['items'] = inner(entry.get('items', []))
            if not cleaned['items']:
                return []
            cleaned['label'] = _plain_text(entry.get('label') or 'Group')
            # No icon stays no icon: the sidebar then uses the one its items suggest.
            cleaned['icon'] = _plain_text(entry.get('icon') or '')
        else:
            if _is_hidden_sidebar_entry(entry, allow_system_items=allow_system_items):
                return []
            if _sidebar_entry_route_is_missing(entry, known_routes):
                return []
            for key in ('label', 'icon', 'group_label'):
                if key in cleaned:
                    cleaned[key] = _plain_text(cleaned[key])

        labels = _normalize_sidebar_labels(cleaned.get('labels'))
        if labels:
            cleaned['labels'] = labels
        else:
            cleaned.pop('labels', None)
        return [cleaned] if cleaned else []

    return clean_menu_entries(entries, clean)


def sanitize_sidebar_config(sidebar_config, allow_system_items=False, drop_unknown_routes=False):
    """Clean a stored sidebar tree.

    ``drop_unknown_routes`` additionally discards entries whose ``url_name`` is
    not in the current URLconf, or is no page (``unlisted_route_names``) —
    imported configuration otherwise keeps naming them, and the builder shows them
    as chosen even though the rendered sidebar drops them.
    """
    from ..utils import normalize_sidebar_behavior

    known_routes = _listable_route_names(DISCOVERY_PROFILE_SIDEBAR) if drop_unknown_routes else None

    if not isinstance(sidebar_config, dict):
        return normalize_sidebar_behavior({
            'home_url_name': None,
            'entries': [],
        })

    sanitized = dict(sidebar_config)
    sanitized_entries = _sidebar_entries(sidebar_config.get('entries', []), allow_system_items, known_routes)

    home_url_name = sidebar_config.get('home_url_name')
    if _is_hidden_sidebar_url(home_url_name, allow_system_items=allow_system_items):
        home_url_name = None
    if known_routes is not None and home_url_name and home_url_name not in known_routes:
        home_url_name = None

    top_level_items = [
        entry.get('url_name')
        for entry in sanitized_entries
        if entry.get('kind') == 'item' and entry.get('url_name')
    ]
    if home_url_name not in top_level_items:
        home_url_name = None

    sanitized['home_url_name'] = home_url_name
    sanitized['entries'] = sanitized_entries
    sanitized.update(normalize_sidebar_behavior(sidebar_config))
    sanitized['home_url_name'] = home_url_name
    sanitized['entries'] = sanitized_entries
    return sanitized


def sanitize_bottom_bar_config(bottom_bar_config, drop_unknown_routes=False):
    """Clean the stored bar of a phone's screen; ``drop_unknown_routes`` as for the sidebar."""
    from ..system.normalizers import normalize_bottom_bar_config

    known_routes = _listable_route_names(DISCOVERY_PROFILE_BOTTOM_BAR) if drop_unknown_routes else None
    sanitized = normalize_bottom_bar_config(bottom_bar_config)
    sanitized['entries'] = [
        entry for entry in sanitized['entries']
        if not _is_hidden_sidebar_entry(entry, allow_system_items=True)
        and not _sidebar_entry_route_is_missing(entry, known_routes)
    ]
    return sanitized


def sanitize_navbar_config(navbar_config, drop_unknown_routes=False):
    """Clean a stored navbar hierarchy.

    ``drop_unknown_routes`` discards route nodes the URLconf no longer defines,
    lifting their children in their place, the same way removed API routes are
    handled.
    """
    from ..system.defaults import default_navbar_config
    from ..system.normalizers import normalize_navbar_config

    known_routes = _listable_route_names(DISCOVERY_PROFILE_NAVBAR) if drop_unknown_routes else None
    sanitized = normalize_navbar_config(navbar_config)

    def clean(node, inner, _level):
        children = inner(node['children'])
        url_name, url = node.get('url_name'), node.get('url', '')
        if node['kind'] == 'route':
            if _is_api_navigation_route(url_name, url) or (known_routes is not None and url_name not in known_routes):
                return children
        elif url and _is_api_navigation_route(url=url):
            if not children:
                return []
            node = {key: value for key, value in node.items() if key != 'url'}
        return [{**node, 'children': children}]

    sanitized['hierarchy']['nodes'] = clean_menu_entries(sanitized['hierarchy']['nodes'], clean)
    root = sanitized.get('root', {})
    if root.get('mode') == 'route' and (
        _is_api_navigation_route(root.get('url_name'))
        or (known_routes is not None and root.get('url_name') not in known_routes)
    ):
        sanitized['root'] = default_navbar_config()['root']
    return sanitized


def _sidebar_entry_id(entry):
    if not isinstance(entry, dict):
        return None
    return entry.get('id') or entry.get('url_name') or entry.get('url')


def _clone_sidebar_entry(entry):
    cloned = dict(entry)
    if cloned.get('kind') == 'group':
        cloned['items'] = [_clone_sidebar_entry(item) for item in cloned.get('items', []) if isinstance(item, dict)]
    return cloned
