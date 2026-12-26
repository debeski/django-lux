"""System check: stored secrets that only a key under a removed name opens (``docs/deployment-configuration.md``)."""

from django.core.checks import Error, Tags, register
from django.db import DatabaseError

from . import sealing


@register(Tags.database)
def check_removed_key_names(app_configs=None, databases=None, **kwargs):
    """Runs with ``migrate``, so an update that would lock people out of their secrets stops before it changes anything."""
    if not databases or "default" not in databases:
        return []
    try:
        stranded = sealing.locked_with_removed_names()
    except DatabaseError:
        return []  # A new or older database: the tables are not there yet.
    if not stranded:
        return []
    return [
        Error(
            f"{len(stranded)} stored secret(s) are locked with {' or '.join(sealing.removed_key_names())}, "
            f"which DjangoLux no longer reads: {', '.join(sorted(set(stranded)))}.",
            hint="On DjangoLux 1.20, run './start.sh run -m web dlux_key relock', then update again.",
            id="dlux.E501",
        )
    ]
