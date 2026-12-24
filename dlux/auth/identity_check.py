"""Confirming that the person at a signed-in browser is the account's owner.

An open session is not enough to change how an account is signed in to. Most
accounts type their password (``guards.require_current_password``). One that has
none confirms with an emailed code or a fresh Google or Apple sign-in, on the
``confirm_identity`` page; the session then counts as confirmed for ten minutes.

The codes themselves are sent and checked in ``views.twofa`` (``send_identity_code``,
``check_identity_code``): this module is imported by ``guards`` and stays below the views.
"""

import time

from django.core.cache import cache, caches

SESSION_KEY = 'dlux_identity_confirmed'
CONFIRM_SECONDS = 600
PASSWORD_TRIES, TRY_SECONDS = 5, 900
_TRIES_KEY = 'dlux:identity:password:'

PASSWORD, CONFIRMED, NEEDED = 'password', 'confirmed', 'needed'


def mark_confirmed(request):
    request.session[SESSION_KEY] = {'user': request.user.pk, 'at': time.time()}


def recently_confirmed(request):
    mark = request.session.get(SESSION_KEY)
    if not isinstance(mark, dict) or mark.get('user') != request.user.pk:
        return False
    try:
        age = time.time() - float(mark.get('at') or 0)
    except (TypeError, ValueError):
        return False
    return 0 <= age < CONFIRM_SECONDS


def confirmation_state(request):
    """How this account confirms an action now: ``password``, ``confirmed`` (nothing to ask) or ``needed``."""
    if request.user.has_usable_password():
        return PASSWORD
    return CONFIRMED if recently_confirmed(request) else NEEDED


def may_try_password(user):
    """Counts a try at the password of a signed-in account; ``False`` after too many wrong ones.

    Its own counter, not the sign-in's: somebody at an open browser must not lock the owner
    out. ``password_was_right()`` starts it again, also when the password was typed at the
    sign-in: the owner's way past somebody who uses the tries up. Tries sent at the same
    moment count one by one only in a cache that adds in one step, as Redis does.
    """
    from ..utils.ratelimit import _increment

    return _increment(caches['default'], f'{_TRIES_KEY}{user.pk}', TRY_SECONDS) <= PASSWORD_TRIES


def password_was_right(user):
    cache.delete(f'{_TRIES_KEY}{user.pk}')


def second_factor_on(user):
    profile = getattr(user, 'profile', None)
    return bool(profile and (profile.is_totp_2fa_enabled or profile.is_email_2fa_enabled))


def can_email_code(user):
    from ..utils import email_flow_ready, get_email_service_status

    return bool(str(user.email or '').strip()) and email_flow_ready(get_email_service_status())
