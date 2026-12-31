"""dlux.utils.preferences — the one way to change ``Profile.preferences``.

The preferences are one JSON value that many places write a part of: every tab of the person,
and an administrator who requires a new password of everybody. Whoever writes back a value read
earlier takes away what somebody else stored meanwhile.
"""
import json
from copy import deepcopy

from django.apps import apps
from django.db import transaction

from .row_lock import locked


def _coerce_prefs_dict(value):
    """Return a plain dict for a stored preferences value (tolerating legacy str)."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def change_preferences(user_id, change):
    """Let ``change(preferences, profile)`` edit what is stored now for ``user_id``; returns the profile as saved.

    The row is locked from the reading to the saving, so ``change`` should be short. It may
    return the names of other profile fields that it set. Without a difference nothing is
    written, and an exception leaves everything as it was. ``request.user.profile`` is
    another object and keeps what it has.
    """
    Profile = apps.get_model('dlux', 'Profile')
    with transaction.atomic():
        rows = Profile.all_objects.filter(user_id=user_id)
        profile = locked(rows).first()
        if profile is None:
            Profile.all_objects.get_or_create(user_id=user_id)
            profile = locked(rows).get()
        preferences = deepcopy(_coerce_prefs_dict(profile.preferences))
        fields = list(change(preferences, profile) or ())
        if preferences != profile.preferences:
            profile.preferences = preferences
            fields.append('preferences')
        if fields:
            profile.save(update_fields=fields)
    return profile
