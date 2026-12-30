"""What the bar at the bottom of a phone's screen holds for one person (docs/bottom-bar.md).

It is worked out from the template context: a project's own context processor may have taken
entries out of the sidebar by then, and the titlebar and the sidebar have to know whether the
bar takes the sidebar's place. What a person may not open is in nothing that is returned.
"""

from .discovery import (
    _iter_render_sidebar_items,
    _normalized_active_path,
    annotate_sidebar_notification_counts,
    folder_pages,
    is_active_path,
    sanitize_bottom_bar_config,
    visible_menu_entries,
)
from .system.constants import BOTTOM_BAR_FROM_SIDEBAR, BOTTOM_BAR_REPLACE, DISCOVERY_PROFILE_BOTTOM_BAR

_LINK_KEYS = (
    'id', 'url_name', 'url', 'label', 'icon',
    'notification_model_keys', 'notification_count', 'notification_display_count',
)


def pages_in_menu(entries):
    """The pages of a resolved menu, ``{name: address}``, folders opened."""
    return {_name(item): item.get('url') for item in _iter_render_sidebar_items(entries)}


def _name(item):
    return str(item.get('url_name') or item.get('id') or item.get('url') or '')


def _names_page(names, page):
    """Do ``names``, of pages or of the namespaces they are in, name ``page``?"""
    names = (names,) if isinstance(names, str) else names or ()
    return any(page == name or page.startswith(f'{name}:') for name in map(str, names) if name)


def _hidden_by_project(context):
    """Tells the pages that the project keeps out: named in ``dlux_hidden_routes``, or taken out of the sidebar."""
    named = context.get('dlux_hidden_routes')
    left = list(_iter_render_sidebar_items(context.get('sidebar_entries')))
    names, addresses = set(map(_name, left)), {item.get('url') for item in left}
    before = context.get('dlux_sidebar_pages') or {}
    gone = {name for name, url in before.items() if name not in names and url not in addresses}
    return lambda name: name in gone or _names_page(named, name)


def _link(item):
    link = {key: item[key] for key in _LINK_KEYS if item.get(key) not in (None, '')}
    return {
        **link, 'url_name': _name(item), 'active': False, 'active_for': item.get('menu_active_for') or (),
        'off_bar': DISCOVERY_PROFILE_BOTTOM_BAR in (item.get('excluded_from') or ()),
    }


def _has_address(entry):
    return entry.get('url') not in (None, '', '#')


def _sidebar_tree(entries, lang_code, user, left_out, replaces):
    """The sidebar as links and ``{'kind': 'group', 'label', 'icon', 'items'}``, without folders that are empty."""
    entries = [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
    folders = [entry for entry in entries if entry.get('kind') == 'group']
    own_pages = folder_pages(folders, lang_code, user, linked=replaces)

    def links(items):
        found = [_link(item) for item in items if isinstance(item, dict) and _has_address(item)]
        return [link for link in found if not left_out(link)]

    tree = []
    for entry in entries:
        if entry.get('kind') != 'group':
            tree += links([entry])
            continue
        inside = list(_iter_render_sidebar_items(entry.get('items')))
        if page := own_pages.get((str(entry.get('url_name') or ''), str(entry.get('url') or ''))):
            inside.insert(0, {**page, 'label': entry.get('label'), 'icon': entry.get('icon')})
        if items := links(inside):
            tree.append({'kind': 'group', 'label': entry.get('label'), 'icon': entry.get('icon'), 'items': items})
    return tree


def _pages_of(tree):
    return [link for entry in tree for link in (entry['items'] if entry.get('kind') == 'group' else [entry])]


def _addresses(links):
    return {link['url'] for link in links}


def _without(tree, addresses):
    """``tree`` without the links to ``addresses`` and without a second link to the same one. A page that
    takes a project's links to several addresses keeps them all."""
    seen, left = set(addresses), []

    def first(links):
        fresh = []
        for link in links:
            if link['url'] not in seen:
                seen.add(link['url'])
                fresh.append(link)
        return fresh

    for entry in tree:
        if entry.get('kind') != 'group':
            left += first([entry])
        elif items := first(entry['items']):
            left.append({**entry, 'items': items})
    return left


def _mark_active(links, request):
    """Marks the one link that stands for the open page: its address, else a view that says it stands for
    the page (``menu_active_for``), else the nearest page above it."""
    path, whole = getattr(request, 'path', ''), request.get_full_path()
    page = str(getattr(getattr(request, 'resolver_match', None), 'view_name', '') or '')
    active = next((link for link in links if link['url'] == whole), None)
    if active is None:
        active = next((link for link in links if _normalized_active_path(link['url']) == _normalized_active_path(path)), None)
    if active is None:
        active = next((link for link in links if _names_page(link['active_for'], page)), None)
    if active is None:
        above = [link for link in links if is_active_path(path, link['url'])]
        active = max(above, key=lambda link: len(link['url'].rstrip('/')), default=None)
    for link in links:
        link['active'] = link is active
        del link['active_for'], link['off_bar']


def _bar_is_drawn(context, request, config):
    user = getattr(request, 'user', None)
    if not config.get('enabled') or not getattr(user, 'is_authenticated', False):
        return False
    route = getattr(getattr(request, 'resolver_match', None), 'url_name', '')
    return route != 'system_setup' and not context.get('SYSTEM_SETUP_REQUIRED')


def bottom_bar_for(context):
    """The bar for the person who asks, or ``None`` when there is none for them.

    ``entries`` are the links in their places. ``more`` is what the last place opens, or ``None``
    when everything fits: ``entries`` of the bar that found no place, ``sidebar`` pages that are not
    on the bar, under their folders. ``replaces_sidebar`` says that the sidebar and its toggle give way.
    """
    request = context.get('request')
    app_config = context.get('APP_CONFIG') or {}
    config = app_config.get('bottom_bar_config') or {}
    if not _bar_is_drawn(context, request, config):
        return None
    config = sanitize_bottom_bar_config(config)
    user, lang_code = request.user, context.get('CURRENT_LANG')
    replaces = config['mode'] == BOTTOM_BAR_REPLACE and bool(context.get('dlux_show_sidebar'))
    follows = config['source'] == BOTTOM_BAR_FROM_SIDEBAR
    hidden = _hidden_by_project(context)

    def left_out(link):
        # A page kept off the bar by its view stays reachable where the bar takes the sidebar's place.
        return hidden(link['url_name']) or (link['off_bar'] and not replaces)

    tree = []
    if follows or replaces:
        sidebar = app_config.get('sidebar') or {}
        entries = context.get('sidebar_entries')
        if not sidebar.get('enabled', True):
            entries = visible_menu_entries(sidebar.get('entries'), lang_code, user)
            annotate_sidebar_notification_counts(entries, context.get('dlux_section_counts'))
        tree = _without(_sidebar_tree(entries, lang_code, user, left_out, replaces), ())
    if follows:
        bar = [link for link in _pages_of(tree) if not link['off_bar']]
    else:
        own = visible_menu_entries(config['entries'], lang_code, user, DISCOVERY_PROFILE_BOTTOM_BAR)
        annotate_sidebar_notification_counts(own, context.get('dlux_section_counts'))
        bar = [link for link in map(_link, own) if not left_out(link)]
    if not bar:
        return None

    left = _without(tree, _addresses(bar))
    more = None
    if len(bar) > config['places'] or left:
        bar, over = bar[:config['places'] - 1], bar[config['places'] - 1:]
        if follows:
            over, left = [], _without(tree, _addresses(bar))
        more = {'entries': over, 'sidebar': left}

    in_more = [*more['entries'], *_pages_of(more['sidebar'])] if more else []
    _mark_active([*bar, *in_more], request)
    if more:
        more['active'] = any(link['active'] for link in in_more)
    return {'mode': config['mode'], 'replaces_sidebar': replaces, 'entries': bar, 'more': more}
