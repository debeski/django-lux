"""dlux.utils.row_lock — reading a row to change it, with everybody else kept out until the transaction ends."""
from django.db import connections
from django.db.models import F


def locked(rows):
    """``rows`` with ``select_for_update()``, to be read first in a transaction.

    SQLite knows no such lock and refuses at once, without waiting, a transaction that has read before it
    writes while another one writes. There a write that changes nothing takes the lock of the whole file.
    """
    if not connections[rows.db].features.has_select_for_update:
        key = rows.model._meta.pk.name
        rows.update(**{key: F(key)})
    return rows.select_for_update()
