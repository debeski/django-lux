"""Who has to choose a new password before anything else.

The mark is ``force_password_change`` in the preferences of the profile. An account without
a password, such as one that signs in with Google or Apple, has none to change: the form asks
for the current one, and every other page would stay closed to its owner.
"""
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX

MARK = 'force_password_change'
NO_PASSWORD = {'password__startswith': UNUSABLE_PASSWORD_PREFIX}


def must_change_password(user):
    preferences = getattr(getattr(user, 'profile', None), 'preferences', None)
    return bool(isinstance(preferences, dict) and preferences.get(MARK) and user.has_usable_password())
