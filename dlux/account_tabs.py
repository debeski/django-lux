"""The tabs of a person's Options: DjangoLux's own pages, linked by one strip above their content.

A tab is a page at its own address with its own permission check. It shows when that page
would open for the person, by the same permission tokens the menus use.
"""

from django.urls import NoReverseMatch, reverse

from .auth.forced_change import must_change_password
from .discovery.meta import SYSTEM_ROUTE_META
from .translations import current_strings
from .utils import user_has_any_permission_tokens

#: URL name and the text of its tab, in the order of the strip.
TABS = (
    ('account_overview', 'options_tab_overview'),
    ('user_profile', 'options_tab_account'),
    ('options_view', 'options_tab_preferences'),
    ('manage_users', 'manage_users'),
    ('reports_overview', 'reports_title'),
    ('user_activity_log', 'activity_log'),
)


def account_tabs(request, strings=None):
    """The strip for the page this request shows; ``[]`` when it is none of them, or did not open."""
    shown = getattr(getattr(request, 'resolver_match', None), 'view_name', None)
    user = getattr(request, 'user', None)
    if shown not in dict(TABS) or not getattr(user, 'is_authenticated', False):
        return []
    if must_change_password(user):
        return []
    strings, tabs = strings or current_strings(), []
    for name, text in TABS:
        meta = SYSTEM_ROUTE_META[name]
        if not user_has_any_permission_tokens(user, meta['permissions']):
            continue
        try:
            url = reverse(name)
        except NoReverseMatch:
            continue
        tabs.append({
            'name': name, 'url': url, 'label': strings.get(text, ''), 'icon': meta['icon'],
            'current': name == shown,
        })
    return tabs if any(tab['current'] for tab in tabs) else []
