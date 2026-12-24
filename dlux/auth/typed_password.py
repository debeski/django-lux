"""The password of the signed-in person: how lately it was typed, and how many wrong tries it had.

A password typed correctly, on the sign-in page or at any later question for it, is not asked
for again in this session for ten minutes, except by actions that ask every time. It never
stands in for the second factor. A sign-in with Google, Apple or an emailed code does not
count: at an open browser it can finish without anybody typing anything.

``guards.own_password_refusal`` is the one place that checks a typed password and uses this.
The middleware reads this module too, so it imports nothing from dlux.
"""

import time

from django.core.cache import cache, caches
from django.core.cache.backends.base import BaseCache

RECENT_SECONDS = 600
TRIES, TRY_SECONDS = 5, 900
SESSION_KEY = COOKIE = 'dlux_password_typed'
_TRIES_KEY = 'dlux:identity:password:'


def is_recent(request, key):
    """Does the session hold a mark under ``key`` for this person, not older than ten minutes?"""
    session = getattr(request, 'session', None)
    mark = session.get(key) if session is not None else None
    if not isinstance(mark, dict) or mark.get('user') != request.user.pk:
        return False
    try:
        age = time.time() - float(mark.get('at') or 0)
    except (TypeError, ValueError):
        return False
    return 0 <= age < RECENT_SECONDS


def typed_lately(request):
    return is_recent(request, SESSION_KEY)


def mark_typed(request, user):
    """The password of ``user`` was typed here just now, and it was right.

    Nothing takes the mark away before its time: a session is saved whole, so a request
    running beside this one could bring a deleted mark back.
    """
    was_right(user)
    if getattr(request, 'session', None) is not None:
        request.session[SESSION_KEY] = {'user': user.pk, 'at': time.time()}
        request._dlux_password_typed = True


def attach_cookie(response, request):
    """Lets the scripts know that nothing will be asked. Only a hint: the session decides."""
    if getattr(request, '_dlux_password_typed', False):
        response.set_cookie(COOKIE, '1', max_age=RECENT_SECONDS, secure=request.is_secure(), samesite='Lax')
    return response


def may_try(user):
    """Counts a try at the password of a signed-in account: its number, 0 after too many wrong ones.

    Its own counter, not the sign-in's: somebody at an open browser must not lock the owner out.
    Tries sent at the same moment count one by one only in a cache that adds in one step, as Redis does.
    """
    key = f'{_TRIES_KEY}{user.pk}'
    cache.add(key, 0, timeout=TRY_SECONDS)
    try:
        number = cache.incr(key)
    except ValueError:
        # It ended between the two calls.
        cache.add(key, 1, timeout=TRY_SECONDS)
        number = 1
    if type(caches['default']).incr is BaseCache.incr:
        # The generic incr() stores the key again, with the cache's default timeout.
        cache.touch(key, TRY_SECONDS)
    return number if number <= TRIES else 0


def was_right(user):
    cache.delete(f'{_TRIES_KEY}{user.pk}')
