"""Building the sidebar tree for a request: labels, active state, counts."""

import copy
from django.core.cache import cache
from django.urls import NoReverseMatch, get_script_prefix, reverse

from ..links import menu_link
from ..resilient_cache import safe_get, safe_set
from ..system.constants import DISCOVERY_PROFILE_SIDEBAR
from .cache import SIDEBAR_CACHE_TIMEOUT, _sidebar_render_cache_key
from .inference import _humanize, _normalize_permissions, _pick_sidebar_label
from .merge import merge_sidebar_entries
from .routes import _is_api_navigation_route, _is_unlisted, discover_routes, discover_routes_for, unlisted_route_names
from .sanitize import sanitize_sidebar_config


def _user_has_sidebar_permission(user, permissions, permissions_explicitly_set=False, all_needed=False):
    from ..utils import user_has_any_permission_tokens

    # Superusers can see all sidebar items
    if user and getattr(user, 'is_superuser', False):
        return True
    
    # If no permissions, hide from non-superusers
    if not permissions:
        return False
    
    # Check permissions strictly - user must have the permission
    permissions = _normalize_permissions(permissions)
    if all_needed:
        return all(user_has_any_permission_tokens(user, [permission]) for permission in permissions)
    return user_has_any_permission_tokens(user, permissions, default_visible_to_all=False)


def _user_sees_entry(user, entry):
    return _user_has_sidebar_permission(
        user, entry.get('permissions'), entry.get('permissions_explicit', False), entry.get('permissions_all', False))


def is_active_path(request_path, url):
    """Is ``request_path`` the page at ``url`` or one below it? Every page is below the root, so that is only itself."""
    if not request_path or not url or url == '#':
        return False
    if url.rstrip('/') == get_script_prefix().rstrip('/'):
        return request_path == url
    return request_path == url or request_path.startswith(url.rstrip('/') + '/')


def _normalized_active_path(value):
    value = str(value or '').split('?', 1)[0].strip()
    if not value:
        return ''
    return value.rstrip('/') or '/'


def _iter_render_sidebar_items(entries):
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get('kind') == 'group':
            yield from _iter_render_sidebar_items(entry.get('items'))
            continue
        yield entry


def _apply_sidebar_active_state(entries, request_path, open_accordions):
    items = list(_iter_render_sidebar_items(entries))
    current_path = _normalized_active_path(request_path)
    exact_match = any(_normalized_active_path(item.get('url')) == current_path for item in items)
    for item in items:
        item_url = item.get('url')
        item['active'] = (
            _normalized_active_path(item_url) == current_path
            if exact_match
            else is_active_path(request_path, item_url)
        )

    open_ids = set(open_accordions or [])
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get('kind') == 'group':
            has_active = any(item.get('active') for item in entry.get('items', []))
            entry['has_active'] = has_active
            entry['is_open'] = entry.get('id') in open_ids or has_active


def annotate_sidebar_notification_counts(entries, section_counts):
    from ..menu_badges import has_menu_badge

    normalized_counts = {}
    if isinstance(section_counts, dict):
        for raw_key, raw_count in section_counts.items():
            key = str(raw_key or '').strip().lower()
            try:
                count = max(0, int(raw_count))
            except (TypeError, ValueError):
                count = 0
            if key and count:
                normalized_counts[key] = count

    def annotate(entry):
        if not isinstance(entry, dict):
            return set()
        if entry.get('kind') == 'group':
            model_keys = set()
            for item in entry.get('items', []):
                model_keys.update(annotate(item))
        else:
            key = str(entry.get('notification_model_key') or '').strip().lower()
            model_keys = {key} if key and not has_menu_badge(entry.get('url_name')) else set()

        count = sum(normalized_counts.get(key, 0) for key in model_keys)
        entry['notification_model_keys'] = sorted(model_keys)
        entry['notification_count'] = count
        entry['notification_display_count'] = '99+' if count > 99 else str(count or '')
        return model_keys

    for entry in entries if isinstance(entries, list) else []:
        annotate(entry)
    return entries


def _visible_entries(entries, lang_code, user, profile):
    catalog = {entry['id']: entry for entry in discover_routes_for(profile, lang_code=lang_code, include_system_items=True)}
    unlisted = unlisted_route_names(profile)

    def visible(entry):
        if not isinstance(entry, dict) or (entry.get('url_name') or entry.get('id')) in unlisted:
            return None
        item = _resolve_sidebar_item(entry, catalog, lang_code)
        return item if item and _user_sees_entry(user, item) else None

    shown = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get('kind', 'item') != 'group':
            if item := visible(entry):
                shown.append(item)
            continue
        if not (items := [item for item in map(visible, entry.get('items', [])) if item]):
            continue
        group_id = entry.get('id') or f"group-{len(shown) + 1}"
        label = _pick_sidebar_label(entry.get('labels'), lang_code)
        inferred_label = next((item.get('group_label') for item in items if item.get('group_label')), None)
        inferred_icon = next((item.get('group_icon') for item in items if item.get('group_icon')), None)
        shown.append({
            'kind': 'group',
            'id': group_id,
            'label': label or inferred_label or entry.get('label') or 'Group',
            'icon': entry.get('icon') or inferred_icon or 'bi-folder2-open',
            'url': _resolve_group_url(entry),
            'url_name': entry.get('url_name'),
            'items': items,
            'has_active': False,
            'is_open': False,
            'raw_name': entry.get('id') or group_id,
        })
    return shown


def visible_menu_entries(entries, lang_code=None, user=None, profile=DISCOVERY_PROFILE_SIDEBAR):
    """The stored ``entries`` of a menu as ``user`` sees them: with name, icon and address, and without
    the pages they may not open and the folders that leaves empty. A copy of its own for each caller."""
    key = _sidebar_render_cache_key(lang_code, entries, user, profile)
    return _remembered(key, lambda: _visible_entries(entries, lang_code, user, profile))


def _remembered(key, work_out):
    known = safe_get(key, cache=cache)
    if known is None:
        known = work_out()
        safe_set(key, known, SIDEBAR_CACHE_TIMEOUT, cache=cache)
    return copy.deepcopy(known)


def folder_pages(folders, lang_code=None, user=None, linked=False):
    """The pages that the ``folders`` of a resolved menu open themselves, ``{(url_name, url): entry}``.

    ``linked`` is for a list that stands in for a menu that links them already: only a page that names its
    permission itself, which ``user`` lacks, is left out. Otherwise a guess from the page's name counts too,
    and a page that asks for nothing DjangoLux can name shows to superusers only.
    """
    pages = [(str(folder.get('url_name') or ''), str(folder.get('url') or '')) for folder in folders]
    pages = [page for page in pages if menu_link(page[1]) not in ('', '#')]
    if not pages:
        return {}
    key = _sidebar_render_cache_key(lang_code, ['folder pages', linked, pages], user)
    return _remembered(key, lambda: _folder_pages(pages, lang_code, user, linked))


def _folder_pages(pages, lang_code, user, linked):
    routes = discover_routes(lang_code=lang_code)
    by_name = {route['url_name']: route for route in routes}
    by_address = {_normalized_active_path(route['url']): route for route in routes if route['url']}

    def shown(route):
        if linked and not (route.get('permissions') and route['permissions_explicit']):
            return True
        if not linked and route and _is_unlisted(route, DISCOVERY_PROFILE_SIDEBAR):
            return False
        return _user_sees_entry(user, route)

    found = {}
    for name, address in pages:
        route = (by_name.get(name) if name else by_address.get(_normalized_active_path(address.partition('#')[0]))) or {}
        if shown(route):
            found[name, address] = {**route, 'id': name or address, 'url_name': name or address, 'url': menu_link(address)}
    return found


def build_sidebar_navigation(lang_code=None, sidebar_override=None, user=None, request_path='', open_accordions=None):
    """
    Transform sidebar JSON config into a single render-ready sidebar tree.
    """
    from ..utils import get_system_config

    config = get_system_config()
    sidebar = sanitize_sidebar_config(config.get('sidebar', {}), allow_system_items=True)
    if not sidebar.get('enabled', True):
        return {
            'entries': [],
            'auto_items': [],
            'extra_groups': [],
            'home_url_name': None,
            'sidebar': sidebar,
        }

    render_entries = []
    if isinstance(sidebar_override, dict):
        own_order = sanitize_sidebar_config(sidebar_override, allow_system_items=True).get('entries')
        if own_order:
            merged = merge_sidebar_entries(sidebar.get('entries', []), own_order)
            render_entries = visible_menu_entries(merged, lang_code, user)
            if render_entries:
                sidebar = {'home_url_name': sidebar.get('home_url_name'), 'entries': merged}
    if not render_entries:
        render_entries = visible_menu_entries(sidebar.get('entries', []), lang_code, user)
    _apply_sidebar_active_state(render_entries, request_path, open_accordions)

    return {
        'entries': render_entries,
        'auto_items': [entry for entry in render_entries if entry.get('kind') != 'group'],
        'extra_groups': [entry for entry in render_entries if entry.get('kind') == 'group'],
        'home_url_name': sidebar.get('home_url_name'),
        'sidebar': sidebar,
    }


def _resolve_group_url(entry):
    url_name = entry.get('url_name')
    if url_name:
        try:
            return reverse(url_name)
        except NoReverseMatch:
            return '#'
    return menu_link(entry.get('url')) or '#'


def _resolve_sidebar_item(entry, catalog, lang_code=None):
    item = dict(entry)
    label_override = _pick_sidebar_label(entry.get('labels'), lang_code)
    discovered = catalog.get(item.get('id') or item.get('url_name') or '')
    if discovered:
        merged = dict(discovered)
        # Preserve permissions_explicit from catalog (don't let sidebar override it)
        catalog_permissions_explicit = discovered.get('permissions_explicit', False)
        # What the view enforces beats the copy a saved menu keeps, which may be a guess.
        kept = {'label', 'group_label', 'permissions_explicit', 'permissions_all'}
        if catalog_permissions_explicit:
            kept |= {'permissions', 'permission'}
        merged.update({
            k: v
            for k, v in item.items()
            if k not in kept
            and v not in [None, '', [], {}]
        })
        merged['permissions_explicit'] = catalog_permissions_explicit
        item = merged

    url_name = item.get('url_name')
    if url_name:
        try:
            item['url'] = reverse(url_name)
        except NoReverseMatch:
            return None
    elif link := menu_link(item.get('url')):
        item['url'] = link
    else:
        return None

    if _is_api_navigation_route(url_name, item.get('url')):
        return None

    # A per-language override wins; otherwise the catalog's per-language label
    # (for discovered routes) or the stored/humanized label is used.
    item['label'] = label_override or item.get('label') or _humanize(item.get('id') or url_name or 'link')
    item['icon'] = item.get('icon') or 'bi-link-45deg'
    item['permissions'] = _normalize_permissions(item.get('permissions') or item.get('permission'))
    item['id'] = item.get('id') or url_name or item.get('url')
    item['url_name'] = url_name or item.get('id') or item.get('url')
    return item
