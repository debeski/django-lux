"""A number or a dot of a project's own on the entry of a page, in the sidebar and the bottom bar
(docs/bottom-bar.md, "A number or a dot on an entry").

    from dlux.menu_badges import register_menu_badge

    register_menu_badge('shop:orders', lambda request: Order.objects.filter(open=True).count(),
                        text='open_orders_count')
"""

import logging

from django.utils.html import format_html

logger = logging.getLogger('dlux')

#: The badge of an entry that has something new and no number.
DOT = True
_COUNT_TEXT, _DOT_TEXT = 'menu_badge_count', 'menu_badge_dot'
_CACHE = '_dlux_menu_badges'
_BADGES = {}


def register_menu_badge(url_name, function, *, text=''):
    """Shows what ``function(request)`` returns on the entry of the page ``url_name``.

    It returns a number, ``True`` for a dot, or nothing. It is asked once for a page, and only when the
    entry is drawn, so only for people who see it. ``text`` says what is counted for those who cannot see
    the badge: a text or the key of a translated one, with ``{count}`` for the number. The badge takes the
    place of the count of unread notifications on that entry.
    """
    if not isinstance(url_name, str) or not url_name or not callable(function):
        raise ValueError('register_menu_badge() takes the name of a page and a function')
    _BADGES[url_name] = (function, str(text or ''))


def has_menu_badge(url_name):
    return url_name in _BADGES


def _value(request, url_name):
    """A number from 1 up, ``DOT`` or ``None``."""
    if request is None:
        return None
    known = getattr(request, _CACHE, None)
    if known is None:
        known = {}
        setattr(request, _CACHE, known)
    if url_name not in known:
        try:
            value = _BADGES[url_name][0](request)
            known[url_name] = DOT if value is True else max(0, int(value or 0)) or None
        except Exception:
            logger.exception('The menu badge of %s failed', url_name)
            known[url_name] = None
    return known[url_name]


def spoken_text(value, strings, text=''):
    text = strings.get(text, text) if text else ''
    if not text:
        text = strings.get(_DOT_TEXT if value is DOT else _COUNT_TEXT) or ('New' if value is DOT else '{count} new')
    return text.replace('{count}', '' if value is DOT else str(value)).strip()


def _mark(value, strings, text=''):
    if not value:
        return ''
    dot = value is DOT
    return format_html(
        '<span class="dlux-sidebar-notification-badge{}" data-dlux-menu-badge-value="{}" aria-hidden="true">{}</span>'
        ' <span class="visually-hidden">{}</span>',
        ' dlux-sidebar-notification-badge--dot' if dot else '', '' if dot else value,
        '' if dot else '99+' if value > 99 else value, spoken_text(value, strings, text))


def menu_badge_for(entry, request, strings, menu, count_unread=False):
    """The markup of the badge on ``entry``, an entry of a menu or the name of a page; empty when nothing
    is registered for it.

    A folder shows one badge for its own page and the pages in it, each counted once, with their unread
    notifications when ``count_unread`` says that these show. ``menu`` tells the menus of a page apart,
    which lets the in-place navigation bring each badge up to date.
    """
    if isinstance(entry, str):
        entry = {'url_name': entry}
    if not isinstance(entry, dict) or not _BADGES:
        return ''
    if entry.get('kind') == 'group':
        inside = [entry.get('url_name'), *(item.get('url_name') for item in entry.get('items') or () if isinstance(item, dict))]
        inside = [name for name in dict.fromkeys(inside) if has_menu_badge(name)]
        if not inside:
            return ''
        name, text = f"folder:{entry.get('id')}", ''
        value = _sum(_value(request, page) for page in inside)
        unread = entry.get('notification_count') if count_unread else 0
        if value and isinstance(unread, int):
            value = _sum([value, unread])
    else:
        name = entry.get('url_name')
        if not has_menu_badge(name):
            return ''
        text, value = _BADGES[name][1], _value(request, name)
    return format_html(
        '<span class="dlux-menu-badge" data-dlux-menu-badge="{}" data-dlux-menu-badge-text="{}" '
        'data-dlux-inplace-label="badge:{}:{}">{}</span>',
        name, strings.get(text, text) if text else '', menu, name, _mark(value, strings, text))


def _sum(values):
    values = [value for value in values if value]
    return sum(value for value in values if value is not DOT) or (DOT if values else None)
