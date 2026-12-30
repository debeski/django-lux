"""Whether the Options style that is stored was ever chosen.

Releases before the present Compact wrote their default style into every settings row and every
exported file, so the value alone does not tell a choice from a default. ``options_style_rev`` does:
a column of the settings row, and a key of a settings file.

=====  =========================================================================
``0``  Nobody chose a style. Options is Compact, whatever ``layout_config`` holds.
``1``  An administrator chose the stored one.
=====  =========================================================================

Everything here only reads. The style found at ``0`` stays in the row, so an earlier release that
is started again draws the page as the site knew it.
"""

from .constants import DEFAULT_OPTIONS_STYLE
from .normalizers import normalize_layout_config

REV_KEY = 'options_style_rev'
STYLE_KEY = 'options_style'
CHOSEN = 1


def options_style_in_force(row):
    """The style of the Options page: the stored one if it was chosen, else the default."""
    if not getattr(row, REV_KEY, 0):
        return DEFAULT_OPTIONS_STYLE
    return normalize_layout_config(getattr(row, 'layout_config', None))['options_style']


def with_style_in_force(details, before, after):
    """The changes of a settings row for the log: the page's old and new style instead of the bare mark."""
    if REV_KEY not in details:
        return details
    details = {name: change for name, change in details.items() if name != REV_KEY}
    old, new = options_style_in_force(before), options_style_in_force(after)
    return details if old == new else {**details, STYLE_KEY: {'old': old, 'new': new}}
