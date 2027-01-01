"""The mark that a settings window carries: a keyed digest of what its steps held when it was drawn.

Saving compares it with the row as it is by then (``SettingsFormBase`` in ``forms/settings_steps/base.py``),
so that nobody undoes a change that somebody else, or another tab, made in between.

What changes by itself is not in it: the result of the last mail test, another lock on the same
secret, an older way to write the same value. What a rule of another step may change stands in
a digest of its own, because that rule decides about it again. The digests are made with
``SECRET_KEY``, so a mark tells nothing about the secrets that went into it.
"""

import json

from django.conf import settings
from django.utils.crypto import constant_time_compare, salted_hmac

from ..sealing import open_settings_secrets
from .constants import EMAIL_CONFIG_RESULT_FIELDS
from .registry import iter_setting_groups
from .settings_keys import copy_of_row, key_value, keys_of, value_at
from .settings_rules import RULES

# Written with every save of its step, whatever was chosen there.
_NOBODY_CHOOSES = (('options_style_rev',),)


def _keys_of_other_rules(steps):
    """What a rule changes inside a column when another step is saved."""
    return {key for rule in RULES if rule.steps - set(steps) for key in rule.changes if len(key) > 1}


def held_values(row, steps):
    """What ``steps`` hold in ``row``, as ``{name: value}`` with one name for each part that is compared alone."""
    shown = copy_of_row(row)
    open_settings_secrets(shown)
    normalizers = {group.storage_field: group.normalizer for group in iter_setting_groups()}
    columns = {}

    def held(key):
        column, *path = key
        if column not in normalizers:
            return key_value(shown, key)[0]
        if column not in columns:
            columns[column] = normalizers[column](getattr(shown, column))
            if column == 'email_config':
                for name in EMAIL_CONFIG_RESULT_FIELDS:
                    columns[column].pop(name, None)
        value, found = value_at(columns[column], path)
        return value if found else None

    keys = [key for key in keys_of(steps) if key not in _NOBODY_CHOOSES]
    alone = {}
    for key in sorted(_keys_of_other_rules(steps)):
        if any(key[:len(own)] == own for own in keys):
            alone['.'.join(key)] = held(key)
            holder, found = value_at(columns[key[0]], key[1:-1])
            if found and isinstance(holder, dict):
                holder.pop(key[-1], None)
    return {'': [held(key) for key in keys], **alone}


def _digest(key, steps, name, value):
    text = json.dumps([list(steps), name, value], sort_keys=True, default=str)
    return salted_hmac('dlux.settings.mark', text, secret=key, algorithm='sha256').hexdigest()[:32]


def _key_digest(key, steps, names):
    """Tells a mark that was made with another key, or for other parts, from one whose values differ."""
    return _digest(key, steps, 'parts', sorted(names))


def settings_mark(row, steps):
    """The mark of ``steps`` as ``row`` holds them."""
    values = held_values(row, steps)
    key = settings.SECRET_KEY
    return '.'.join([_key_digest(key, steps, values), *(_digest(key, steps, name, value) for name, value in values.items())])


def changed_since(mark, row, steps):
    """The names of ``held_values()`` that differ in ``row`` from what ``mark`` was made of; None for a
    mark that cannot be read, such as one made with another ``SECRET_KEY``."""
    values = held_values(row, steps)
    made_with, *digests = str(mark).split('.')
    if len(digests) != len(values):
        return None
    for key in (settings.SECRET_KEY, *settings.SECRET_KEY_FALLBACKS):
        if constant_time_compare(made_with, _key_digest(key, steps, values)):
            return {
                name for (name, value), digest in zip(values.items(), digests)
                if not constant_time_compare(digest, _digest(key, steps, name, value))
            }
    return None
