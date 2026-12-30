"""A release from the runtime volume starts to serve once its own migrations are applied.

An update moves the runtime pointer first. The supervisor of ``web`` and ``worker`` then restarts
their command at once, while Composer still recreates the service that migrates. The entrypoint's
boot gate runs only when a container starts, and the supervisor is the image's own, so the release
itself waits: a page that reads a column that is not there yet would end in an error.
"""
import logging
import os
import pkgutil
import threading
import time
from importlib import import_module
from pathlib import Path

from django.db import DatabaseError, InterfaceError, connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

logger = logging.getLogger('dlux')

#: Seconds. After these the site opens as it is, for a stack in which nobody migrates.
LONGEST_WAIT = 600
_ASK_EVERY = 0.5


def _from_runtime_volume():
    """Does this process run a release that an update put on the volume? Another copy has the boot gate alone, or none."""
    root = Path(os.getenv('DLUX_UPDATE_RUNTIME_ROOT') or '/opt/dlux-runtime').resolve()
    return root / 'releases' in Path(__file__).resolve().parents


def missing_migrations():
    """The names of DjangoLux's own migrations that the database does not have. An update brings no others."""
    module, _explicit = MigrationLoader.migrations_module('dlux')
    if module is None:
        return set()
    names = {name for _finder, name, is_package in pkgutil.iter_modules(import_module(module).__path__)
             if not is_package and name[0] not in '_~'}
    return names - {name for app, name in MigrationRecorder(connection).applied_migrations() if app == 'dlux'}


def _wait():
    until, said = time.monotonic() + LONGEST_WAIT, False
    try:
        while missing := missing_migrations():
            if time.monotonic() >= until:
                logger.error('DjangoLux starts without its migrations %s: nobody applied them within %s seconds.',
                             ', '.join(sorted(missing)), LONGEST_WAIT)
                return
            if not said:
                logger.warning('Waiting until the migrations of this DjangoLux release are applied: %s.', ', '.join(sorted(missing)))
                said = True
            time.sleep(_ASK_EVERY)
    except (DatabaseError, InterfaceError):
        # A database that is away has its own answer (dlux.db_outage).
        logger.warning('The migrations of this DjangoLux release cannot be compared with the database.', exc_info=True)
    finally:
        connection.close()
        # Django keeps a pool (PostgreSQL, ``OPTIONS['pool']``) for the whole process, so a fork would share its connections.
        if close_pool := getattr(connection, 'close_pool', None):
            close_pool()


def wait_for_own_migrations():
    """Return when the database has what this release needs. A copy that is not from the runtime volume returns at once."""
    if not _from_runtime_volume():
        return
    # In a thread, whose connection is its own: gunicorn forks after this, and an ASGI server loads the site in its event loop.
    thread = threading.Thread(target=_wait, name='dlux-own-migrations', daemon=True)
    thread.start()
    thread.join()
