"""dlux.utils.hidden_column_order — rows are not sorted by a column that the code hides.

A column with ``visible=False``, or hidden with ``table.columns.hide()``, is not shown, but
its order would still tell about its values. ``?sort=`` and the administrator's sorting skip
it. The code often hides a column after the rows were sorted, in ``before_render()`` for
example: the rows are then put back and sorted again without it.

A column that the administrator or the person put away is only a matter of looks and can
still be sorted by.
"""
import copy
import logging

from django.core.exceptions import FieldError

_STATE = '_dlux_order_state'


class _State:
    """How the rows were before the setting and the address sorted them, and what those asked for."""

    def __init__(self, table):
        data = table.data.data
        self.rows = list(data) if isinstance(data, list) else data
        self.order_by = table.order_by
        self.setting, self.asked, self.config = (), (), None

    def settle(self, table):
        self.after, self.shown = (table.order_by, table.data.data), self.usable(table)
        setattr(table, _STATE, self)

    def is_current(self, table):
        """False once the code has sorted or replaced the rows itself."""
        return self.after[0] is table.order_by and self.after[1] is table.data.data

    def usable(self, table):
        return _shown(table, (*self.setting, *self.asked))


def _state(table):
    state = getattr(table, _STATE, None)
    return state if state is not None and state.is_current(table) else None


def _shown(table, aliases):
    folded = getattr(table, 'dlux_folded_columns', ())
    hidden = {name for name, column in table.columns.columns.items() if not column.visible and name not in folded}
    return [alias for alias in aliases if alias.removeprefix('-') not in hidden]


def fold_column(table, name):
    """Put a column away because the administrator or the person asked for it."""
    table.dlux_folded_columns = {*getattr(table, 'dlux_folded_columns', ()), name}
    table.columns[name].column.visible = False


def sort_by_setting(table, aliases):
    """Sort by the administrator's choice; one that the table cannot sort by keeps the order of the code."""
    state = _state(table) or _State(table)
    state.setting = tuple(aliases)
    usable, previous = _shown(table, aliases), table.order_by
    if usable:
        try:
            table.order_by = tuple(usable)
        except (FieldError, TypeError, ValueError):
            table.order_by = previous
            logging.getLogger('dlux').warning(
                'Table %s ignored unsupported default sorting %r.', table._meta.model._meta.label_lower, usable,
                exc_info=True)
    state.settle(table)


def sort_by_address(config, table, configure):
    """``configure(config, table)`` of django-tables2, without the columns that the code hides."""
    request, field = config.request, table.prefixed_order_by_field
    asked = request.GET.getlist(field)
    state = _state(table)
    if not asked:
        if state is not None:
            state.config = config  # It cuts the pages.
        return configure(config, table)
    state = state or _State(table)
    state.asked, state.config = tuple(asked), config
    shown = _shown(table, asked)
    if len(shown) < len(asked):
        config.request = copy.copy(request)
        config.request.GET = request.GET.copy()
        if shown:
            config.request.GET.setlist(field, shown)
        else:
            del config.request.GET[field]
    try:
        return configure(config, table)
    finally:
        config.request = table.request = request
        state.settle(table)


def visibility_changed(table, name):
    """The code hid or showed a column: sort again when the rows were to go by it."""
    table.dlux_folded_columns = set(getattr(table, 'dlux_folded_columns', ())) - {name}
    state = _state(table)
    if state is None or state.usable(table) == state.shown:
        return
    delattr(table, _STATE)
    if isinstance(table.data.data, list):
        table.data.data[:] = state.rows
    else:
        table.data.data = state.rows
    table._order_by = state.order_by
    if state.setting:
        sort_by_setting(table, state.setting)
    if state.config is not None:
        state.config.configure(table)
