"""Confirming that the person at a signed-in browser is the account's owner.

An open session is not enough to change how an account is signed in to. Most
accounts type their password (``guards.require_current_password``). One that has
none confirms with an emailed code or a fresh Google or Apple sign-in, on the
``confirm_identity`` page; the session then counts as confirmed for ten minutes.

Allowing an app (``views.client_apps``) asks nothing of somebody who signed in to this very
session within those ten minutes, second factor included: they have just shown who they are.

The codes themselves are sent and checked in ``views.twofa`` (``send_identity_code``,
``check_identity_code``): this module is imported by ``guards`` and stays below the views.
"""

import time

from .typed_password import RECENT_SECONDS as CONFIRM_SECONDS, is_recent

SESSION_KEY = 'dlux_identity_confirmed'
SIGNED_IN_KEY = 'dlux_signed_in'
# The log entry of the sign-in this session began with; None if it was not logged.
SIGN_IN_ENTRY_KEY = 'dlux_sign_in_entry'

PASSWORD, CONFIRMED, NEEDED = 'password', 'confirmed', 'needed'


def mark_confirmed(request):
    request.session[SESSION_KEY] = {'user': request.user.pk, 'at': time.time()}


def mark_signed_in(request, user):
    """Called at every sign-in (``dlux.signals``)."""
    if getattr(request, 'session', None) is not None:
        request.session[SIGNED_IN_KEY] = {'user': user.pk, 'at': time.time()}


def forget_sign_in(request):
    """For a sign-in that left something out: it does not say who is there."""
    request.session.pop(SIGNED_IN_KEY, None)


def recently_confirmed(request, key=SESSION_KEY):
    return is_recent(request, key)


def just_signed_in(request):
    """Did this session begin with a sign-in, second factor included, within the last ten minutes?"""
    return recently_confirmed(request, SIGNED_IN_KEY)


def confirmation_state(request):
    """How this account confirms an action now: ``password``, ``confirmed`` (nothing to ask) or ``needed``."""
    if request.user.has_usable_password():
        return PASSWORD
    return CONFIRMED if recently_confirmed(request) else NEEDED


def second_factor_on(user):
    profile = getattr(user, 'profile', None)
    return bool(profile and (profile.is_totp_2fa_enabled or profile.is_email_2fa_enabled))


def can_email_code(user):
    from ..utils import email_flow_ready, get_email_service_status

    return bool(str(user.email or '').strip()) and email_flow_ready(get_email_service_status())
