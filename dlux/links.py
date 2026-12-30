"""Addresses an administrator typed or imported, checked before a page or a redirect uses them.

A leaf module: the middleware, the menus and the settings review all need it.
"""

import re
from urllib.parse import urlsplit

from django.urls import NoReverseMatch, reverse

from .system.constants import DEFAULT_HOME_URL

#: Browsers drop these from an address, so ``java\tscript:`` would still run.
_CONTROL = re.compile(r'[\x00-\x20\x7f]')
MENU_SCHEMES = frozenset({'', 'http', 'https', 'mailto', 'tel'})


def _scheme(address):
    try:
        return urlsplit(address).scheme.lower()
    except ValueError:
        return None


def menu_link(value):
    """``value`` when it is an address a menu may link to, else ``''``: never a script."""
    address = str(value or '').strip()
    if _scheme(_CONTROL.sub('', address)) not in MENU_SCHEMES:
        return ''
    return address


def page_address(value):
    """Where a stored page setting leads: an address as it is, a page name resolved, ``''`` for neither."""
    target = str(value or '').strip()
    if not target or _CONTROL.search(target):
        return ''
    try:
        return reverse(target)
    except (NoReverseMatch, ValueError):
        pass
    scheme = _scheme(target)
    if scheme in ('http', 'https') or (scheme == '' and '/' in target):
        return target
    return ''


def profile_address(section=''):
    """The profile page, opened at one of its sections (``security``, ``devices``)."""
    address = reverse('user_profile')
    return f'{address}?section={section}' if section else address


def home_address(value):
    """``page_address``, or the person's Overview when the project has no such page."""
    address = page_address(value)
    if address:
        return address
    try:
        return reverse('account_overview')
    except NoReverseMatch:
        return DEFAULT_HOME_URL
