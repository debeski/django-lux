"""Cache-based failed-login lockout for the password step.

Dependency-free brute-force protection that mirrors the existing throttle style
used by registration (``registration.py``) and the 2FA per-IP limiter
(``views/twofa.py``): plain Django cache counters, no third-party packages.

Every password attempt reserves a slot in two rolling counters — one keyed on
the client IP, one on the attempted username — before the password is checked.
The reservation is an atomic ``cache.incr``, so a parallel burst cannot read the
same count: once the threshold is reached, the attempts past it are refused
without a password check. The attempt that brings a counter to the threshold
arms a separate lock key for the lock duration: once its password check fails,
or straight away when the other counter refuses it (in a parallel burst the two
counters fill in different orders). A successful login clears both.

The username key is the NFKC-normalised, case-folded username, the same
normalisation Django's login form applies before authenticating, so
compatibility spellings (full-width letters, ``＿``) share one counter.

A browser that has signed in to the account before (its signed device cookie
matches one of the account's ``UserKnownDevice`` rows) counts only against its
own counter for that account: strangers locking the username, or sharing its IP,
cannot lock it out, and its own failures and successes leave theirs alone. When
strangers' failures lock a username, the account gets a security notification,
at most once a day.

Config (SystemSettings ``auth_config``, resolved via get_system_config):
- ``login_lockout_enabled``          -> on/off toggle
- ``login_lockout_threshold``        -> failed attempts before the lock arms (default 5)
- ``login_lockout_window_minutes``   -> rolling window counting failures (default 15)
- ``login_lockout_duration_minutes`` -> how long the lock lasts once armed (default 15)

The legacy Django-settings knobs (``DLUX_LOGIN_LOCKOUT_MAX_ATTEMPTS`` /
``DLUX_LOGIN_LOCKOUT_SECONDS``) remain only as a fallback when the system config
cannot be resolved at all — the admin-configurable values supersede them.
"""

import sys
import time
import unicodedata

from django.conf import settings
from django.core.cache import cache

CACHE_PREFIX = 'dlux:login:count:'
LOCK_PREFIX = 'dlux:login:lock:'
ALERT_PREFIX = 'dlux:login:alerted:'
ALERT_INTERVAL_SECONDS = 24 * 60 * 60
RESERVATION_ATTR = '_dlux_login_reservation'
KNOWN_DEVICE_ATTR = '_dlux_login_known_device'
DEFAULT_MAX_ATTEMPTS = 5
DEFAULT_LOCKOUT_SECONDS = 15 * 60
INCREMENT_ATTEMPTS = 5
# What a refused attempt is told while the ones that filled the counter are still being checked.
IN_FLIGHT_SECONDS = 5


def _settings_fallback_attempts():
    try:
        return max(int(getattr(settings, 'DLUX_LOGIN_LOCKOUT_MAX_ATTEMPTS', DEFAULT_MAX_ATTEMPTS)), 1)
    except (TypeError, ValueError):
        return DEFAULT_MAX_ATTEMPTS


def _settings_fallback_seconds():
    try:
        return max(int(getattr(settings, 'DLUX_LOGIN_LOCKOUT_SECONDS', DEFAULT_LOCKOUT_SECONDS)), 1)
    except (TypeError, ValueError):
        return DEFAULT_LOCKOUT_SECONDS


def _max_attempts():
    try:
        from dlux.utils import get_system_config
        return max(int(get_system_config().get('login_lockout_threshold', 5)), 1)
    except Exception:
        return _settings_fallback_attempts()


def _window_seconds():
    """Rolling window (seconds) during which failed attempts accumulate."""
    try:
        from dlux.utils import get_system_config
        return max(int(get_system_config().get('login_lockout_window_minutes', 15)), 1) * 60
    except Exception:
        return _settings_fallback_seconds()


def _lockout_seconds():
    """How long (seconds) the lock lasts once the threshold is reached."""
    try:
        from dlux.utils import get_system_config
        return max(int(get_system_config().get('login_lockout_duration_minutes', 15)), 1) * 60
    except Exception:
        return _settings_fallback_seconds()


def _enabled():
    """Resolve the SystemSettings/DLUX_CONFIG toggle, defaulting to on."""
    try:
        from dlux.utils import get_system_config
        return bool(get_system_config().get('login_lockout_enabled', True))
    except Exception:
        return True


def _client_ip(request):
    try:
        from dlux.utils import get_client_ip
        return get_client_ip(request) or 'unknown'
    except Exception:
        return 'unknown'


def normalize_login_username(username):
    """Return the lockout key form of a submitted username.

    Django's ``UsernameField`` NFKC-normalises the value before authenticating;
    case-folding on top makes ``Admin`` and ``admin`` share a counter as well.
    """
    value = unicodedata.normalize('NFKC', str(username or '')).strip()
    if '@' in value:
        value = _username_for_email(value) or value
    return unicodedata.normalize('NFKC', value.casefold())


def _username_for_email(value):
    """Resolve an email the login form would accept to the account's username."""
    try:
        from django.contrib.auth import get_user_model
        from dlux.auth.registration import public_registration_config
        if not public_registration_config().get('enabled'):
            return None
        User = get_user_model()
        match = User._default_manager.filter(email__iexact=value).first()
        return unicodedata.normalize('NFKC', match.get_username()).strip() if match else None
    except Exception:
        return None


def _accounts_for(username):
    """The accounts whose lockout key ``username`` maps to (normally one)."""
    uname = normalize_login_username(username)
    if not uname:
        return []
    try:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        value = unicodedata.normalize('NFKC', str(username or '')).strip()
        if '@' in value:
            value = _username_for_email(value) or value
        field = User.USERNAME_FIELD
        candidates = User._default_manager.filter(**{f'{field}__iexact': value})[:5]
        return [user for user in candidates if normalize_login_username(user.get_username()) == uname]
    except Exception:
        return []


def _known_device_key(request, username):
    """This browser's own counter for the account when it has signed in to it before, else ''.

    The device cookie is signed and set only once a sign-in completes (2FA
    included), and a ``UserKnownDevice`` row ties its hash to the account.
    """
    if request is None:
        return ''
    uname = normalize_login_username(username)
    cached = getattr(request, KNOWN_DEVICE_ATTR, None)
    if cached and cached[0] == uname:
        return cached[1]
    key = ''
    try:
        from django.core.signing import BadSignature

        from .session_history import DEVICE_ID_COOKIE_NAME, DEVICE_ID_COOKIE_SALT, hash_token
        try:
            token = str(request.get_signed_cookie(DEVICE_ID_COOKIE_NAME, salt=DEVICE_ID_COOKIE_SALT) or '').strip()
        except (KeyError, BadSignature):
            token = ''
        accounts = _accounts_for(username) if token else []
        if accounts:
            from django.apps import apps
            device_hash = hash_token(token)
            owner = apps.get_model('dlux', 'UserKnownDevice').objects.filter(
                user__in=accounts, device_hash=device_hash,
            ).values_list('user_id', flat=True).first()
            if owner:
                key = f'{CACHE_PREFIX}device:{device_hash}:{owner}'
    except Exception:
        key = ''
    setattr(request, KNOWN_DEVICE_ATTR, (uname, key))
    return key


def _username_key(username):
    uname = normalize_login_username(username)
    return f'{CACHE_PREFIX}user:{uname}' if uname else ''


def _keys(request, username):
    device_key = _known_device_key(request, username)
    if device_key:
        return [device_key]
    keys = [f'{CACHE_PREFIX}ip:{_client_ip(request)}']
    user_key = _username_key(username)
    if user_key:
        keys.append(user_key)
    return keys


def _lock_key(counter_key):
    return LOCK_PREFIX + counter_key[len(CACHE_PREFIX):]


def _seconds_left(locked_until, now):
    try:
        return max(int(float(locked_until or 0) - now), 0)
    except (TypeError, ValueError):
        return 0


def _lock_remaining(counter_key, now):
    return _seconds_left(cache.get(_lock_key(counter_key)), now)


def _increment(key, window):
    """Atomically add one to ``key`` and return the new count."""
    for _attempt in range(INCREMENT_ATTEMPTS):
        if cache.add(key, 1, timeout=window):
            return 1
        try:
            count = cache.incr(key)
        except ValueError:
            # Expired in between, or cleared by somebody else's sign-in from this address.
            continue
        cache.touch(key, window)
        return int(count)
    # Over every threshold: an attempt that could not be counted is not let through.
    return sys.maxsize


def login_lockout_remaining(request, username):
    """Return seconds remaining if the IP or username is currently locked, else 0."""
    if not _enabled():
        return 0
    now = time.time()
    return max((_lock_remaining(key, now) for key in _keys(request, username)), default=0)


def reserve_login_attempt(request, username):
    """Reserve one password check for this IP and username.

    Returns 0 when the attempt may go ahead, else the seconds to show the user.
    The reservation is kept on the request so ``register_failed_login`` arms the
    lock from the same counts instead of incrementing again.
    """
    if not _enabled():
        return 0
    threshold = _max_attempts()
    window = _window_seconds()
    counts = {key: _increment(key, window) for key in _keys(request, username)}
    if request is not None:
        setattr(request, RESERVATION_ATTR, counts)
    # A lock armed while this attempt was in flight refuses it too, so the
    # counter reset that comes with arming cannot hand out another check.
    now = time.time()
    locks = cache.get_many([_lock_key(key) for key in counts])
    held = {key: _seconds_left(locks.get(_lock_key(key)), now) for key in counts}
    if all(count <= threshold and not held[key] for key, count in counts.items()):
        return 0
    # This attempt may hold one counter's last slot while the other refuses it;
    # it never reaches ``register_failed_login``, so that lock arms here.
    armed = _arm_locks([key for key, count in counts.items() if count == threshold], threshold, window)
    if armed:
        _record_lock(request, username, armed, failed=False)
        return max(_lockout_seconds(), *held.values())
    # No lock: the attempts that filled the counter are not refused yet, and may all have the right password.
    return max(*held.values(), IN_FLIGHT_SECONDS)


def _arm_locks(keys, threshold, window):
    """Arm the lock of each counter in ``keys``; return the ones newly locked."""
    duration = _lockout_seconds()
    now = time.time()
    armed = []
    for key in keys:
        if cache.add(_lock_key(key), now + duration, timeout=duration):
            armed.append(key)
        # After the lock ends one more attempt is checked before it re-arms;
        # the counter outlives the lock so it still counts toward the next one.
        cache.set(key, threshold - 1, timeout=duration + window)
    return armed


def _log_failed_login(request, username, locked, failed=True):
    """Record a failed-login and, when a lock newly arms, a lockout audit event."""
    try:
        from dlux.utils import log_audit_event
        uname = str(username or '').strip()[:50] or None
        if failed:
            log_audit_event(request, 'login_failed', 'LOGIN_FAILED', model_name='auth', number=uname)
        if locked:
            log_audit_event(request, 'lockout', 'LOCKOUT', model_name='auth', number=uname)
    except Exception:
        import logging
        logging.getLogger('dlux').warning('Could not write the failed sign-in audit event', exc_info=True)


def _alert_account(username):
    """Tell the account that strangers' failed sign-ins locked it (once a day at most).

    In-app always; by email too when the site sends notification emails and the
    account has an address. Nothing reaches the browser that made the attempt.
    """
    try:
        from dlux.links import profile_address
        from dlux.notifications import notify
        for user in _accounts_for(username):
            if not getattr(user, 'is_active', True):
                continue
            if not cache.add(f'{ALERT_PREFIX}{user.pk}', 1, timeout=ALERT_INTERVAL_SECONDS):
                continue
            notify.warning(
                title_key='login_lockout_alert_title',
                message_key='login_lockout_alert_message',
                category='security',
                action='lockout',
                recipients=[user],
                to=[],
                persist=True,
                flash=False,
                email=True,
                include_actor=True,
                target_url=profile_address('security'),
                # The text is the same for every account: without its own key the
                # two-second duplicate guard drops the next account's alert.
                event_key=f'login_lockout:{user.pk}:{int(time.time())}',
            )
    except Exception:
        import logging
        logging.getLogger('dlux').warning('Could not notify the account about its sign-in lock', exc_info=True)


def _record_lock(request, username, armed, failed):
    """Audit the attempt; alert the account when its username lock newly armed."""
    _log_failed_login(request, username, locked=bool(armed), failed=failed)
    if _username_key(username) in armed:
        _alert_account(username)


def register_failed_login(request, username):
    """Count a failed attempt; arm the lock when a counter reaches the threshold."""
    if not _enabled():
        return
    counts = getattr(request, RESERVATION_ATTR, None) if request is not None else None
    if counts is None:
        reserve_login_attempt(request, username)
        counts = getattr(request, RESERVATION_ATTR, None) or {}
    if request is not None and hasattr(request, RESERVATION_ATTR):
        delattr(request, RESERVATION_ATTR)
    threshold = _max_attempts()
    armed = _arm_locks([key for key, count in counts.items() if count >= threshold], threshold, _window_seconds())
    _record_lock(request, username, armed, failed=True)


def clear_failed_logins(request, username):
    """Reset counters after a successful authentication.

    A known browser clears only its own counter, so the account owner signing
    in does not hand strangers a fresh set of attempts.
    """
    for key in _keys(request, username):
        cache.delete(key)
        cache.delete(_lock_key(key))
