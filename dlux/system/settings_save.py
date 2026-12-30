"""The one way DjangoLux writes the System Settings row.

``save_settings`` locks the row, lets the caller change it as it is now, runs the rules between
the steps, asks for the current password where a change needs it, and saves with the usual
signals. Everything that writes settings goes through it: the settings windows, the first
setup, "Apply email settings", an import and its undo, and the single-purpose writers.
"""

from dataclasses import replace

from django.core.exceptions import PermissionDenied
from django.db import transaction

from .settings_keys import MIRRORS, columns_of, copy_of_row, key_value, keys_of, set_key, take_keys
from .settings_rules import keys_changed_by_rules, password_guarded, run_rules


class SettingsRefused(Exception):
    """The save is refused and nothing is stored: ``refusals`` name fields, ``password`` why the
    current password is still needed (a text key of ``dlux.guards``)."""

    def __init__(self, refusals=(), password=''):
        super().__init__(password or ', '.join(refusal.message_key for refusal in refusals))
        self.refusals = tuple(refusals)
        self.password = password


class _PasswordNeeded(Exception):
    pass


def locked_settings_row():
    """The row, locked until the surrounding transaction ends, read from the database and not the cache."""
    from django.apps import apps

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    row = SystemSettings.objects.select_for_update().filter(pk=1).first()
    if row is None:
        # load() creates it with what the project's DLUX_CONFIG gives it.
        SystemSettings.load()
        row = SystemSettings.objects.select_for_update().get_or_create(pk=1)[0]
    return row


def put_steps_on(row, source, keys, context=None):
    """Take ``keys`` over from ``source`` and run the rules of ``context`` on the result; the columns that may differ now."""
    before = copy_of_row(row) if context is not None else None
    take_keys(row, source, keys)
    written = list(keys)
    if context is not None:
        context = replace(context, before=before)
        outcome = run_rules(row, context)
        if outcome.refusals:
            raise SettingsRefused(outcome.refusals)
        for key, value in outcome.changes.items():
            set_key(row, key, value)
        written += keys_changed_by_rules(context.steps)
    return columns_of(written)


def _apply(row, change, keys, context):
    """Change ``row``; the columns to write, None for "nothing to save"."""
    source = change(row)
    if source is False:
        return None
    return () if keys is None else put_steps_on(row, source, keys, context)


def save_settings(change, *, keys=None, context=None, update_fields=None, person=None, password=None):
    """Write the settings row; returns it as it was saved.

    ``change(row)`` gets the locked row. Without ``keys`` it changes that row itself, and
    ``update_fields`` may name the columns. With ``keys`` it returns an object that holds the new
    values, and only what stands under those keys is taken over, so nothing else can move;
    ``context`` (a ``RuleContext``) then runs the rules of its steps. ``False`` saves nothing.

    ``person`` is who saves from a settings page: a superuser, whose ``password`` question
    (``dlux.forms.settings_password.PasswordQuestion``) is asked where the mail connection, "Forgot
    password?" or a sign-in secret changes. Leave both out for code and for writers with a
    permission of their own.

    Raises ``SettingsRefused`` after its transaction has ended, so the record of a wrong password stays.
    """
    if person is not None:
        if password is None:
            raise TypeError('A person saves settings: save_settings() needs the password question too.')
        if not getattr(person, 'is_superuser', False):
            raise PermissionDenied
    refused = None
    with transaction.atomic():
        for password_known in (False, True):
            row = locked_settings_row()
            guarded = password_guarded(row) if password is not None and row.is_configured else None
            try:
                with transaction.atomic():
                    columns = _apply(row, change, keys, context)
                    if columns is None:
                        return row
                    if (
                        guarded is not None and not password_known and password_guarded(row) != guarded
                        and not password.answered()
                    ):
                        raise _PasswordNeeded
                    if keys is None:
                        row.save(update_fields=update_fields)
                    else:
                        row.save(update_fields=columns, mirror_from=tuple(name for name in columns if name in MIRRORS))
                return row
            except _PasswordNeeded:
                if refusal := password.refusal():
                    refused = SettingsRefused(password=refusal)
                    break
            except SettingsRefused as found:
                refused = found
                break
    raise refused


def step_keys_signature(row, steps):
    """What the steps' own keys hold in ``row``, to tell whether somebody else saved the same step."""
    import json

    return json.dumps([key_value(row, key)[0] for key in keys_of(steps)], sort_keys=True, default=str)
