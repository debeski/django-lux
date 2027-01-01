"""Writing an outcome that would be lost with the database connection."""
import logging
import time

from django.db import InterfaceError, OperationalError, close_old_connections, connections

logger = logging.getLogger("dlux")

# Waits between attempts to record an outcome while the database is away.
RECORD_RETRY_DELAYS = (1, 2, 5, 10)


def while_database_returns(write):
    """``write()``, tried again while the database restarts, so a finished task keeps its outcome."""
    for delay in RECORD_RETRY_DELAYS:
        try:
            return write()
        except (OperationalError, InterfaceError):
            if any(conn.in_atomic_block for conn in connections.all(initialized_only=True)):
                raise
            logger.warning("The outcome of a task could not be recorded; trying again in %s s.", delay)
            close_old_connections()
            time.sleep(delay)
    return write()
