"""Self-hosted proof-of-work captcha for the public forms.

The page carries a signed challenge: a random salt and the SHA-256 of the salt
followed by a secret number below ``MAX_NUMBER``. The browser tries numbers until
the hash matches (``auth/js/captcha.js``) and sends the number back. The server
checks the signature, the form the challenge was made for, its age, the hash,
and that the challenge has not been used before.

No outside script, no puzzle, no internet access. It makes each attempt cost a
browser about a second of work; it does not prove that a person is there, so the
sign-up limits, the reset limits and the sign-in lockout stay as they are.

The used-challenge record lives in the cache. A cache that does not answer
raises (``dlux.resilient_cache``), so the check never passes by default.

Off by default: ``captcha_enabled`` in the Access & Security step.
"""

import hashlib
import secrets
import time

from django.core import signing
from django.core.cache import cache

PURPOSE_LOGIN = 'login'
PURPOSE_REGISTER = 'register'
PURPOSE_REGISTER_RESEND = 'register_resend'
PURPOSE_EMAIL_CODE = 'email_code'
PURPOSE_EMAIL_CODE_RESEND = 'email_code_resend'
PURPOSE_PASSWORD_RESET = 'password_reset'
PURPOSES = frozenset({
    PURPOSE_LOGIN,
    PURPOSE_REGISTER,
    PURPOSE_REGISTER_RESEND,
    PURPOSE_EMAIL_CODE,
    PURPOSE_EMAIL_CODE_RESEND,
    PURPOSE_PASSWORD_RESET,
})

TOKEN_FIELD = 'dlux_captcha_token'
ANSWER_FIELD = 'dlux_captcha_answer'
SIGNING_SALT = 'dlux.auth.captcha'

#: The browser tries on average half of this many hashes.
MAX_NUMBER = 250_000
LIFETIME_SECONDS = 15 * 60

#: Failed passwords from one address or for one username before sign-in asks for the check.
LOGIN_FAILURES_BEFORE_CAPTCHA = 2
LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60

USED_PREFIX = 'dlux:captcha:used:'
FAIL_PREFIX = 'dlux:captcha:fail:'
LOGGED_PREFIX = 'dlux:captcha:logged:'
LOG_INTERVAL_SECONDS = 10 * 60


def captcha_enabled():
    try:
        from dlux.utils import get_system_config
        return bool(get_system_config().get('captcha_enabled', False))
    except Exception:
        return False


def _digest(salt, number):
    return hashlib.sha256(f'{salt}{number}'.encode('ascii')).hexdigest()


def issue_challenge(purpose):
    """A new challenge for one form, as the template and the script need it."""
    if purpose not in PURPOSES:
        raise ValueError(f'unknown captcha purpose: {purpose}')
    expires = int(time.time()) + LIFETIME_SECONDS
    # Short enough that salt and number fit one SHA-256 block.
    salt = f'{secrets.token_hex(8)}.{expires}.'
    number = secrets.randbelow(MAX_NUMBER)
    challenge = _digest(salt, number)
    token = signing.dumps(
        {'s': salt, 'c': challenge, 'p': purpose, 'm': MAX_NUMBER},
        salt=SIGNING_SALT,
        compress=False,
    )
    return {
        'purpose': purpose,
        'salt': salt,
        'challenge': challenge,
        'max_number': MAX_NUMBER,
        'token': token,
        'token_field': TOKEN_FIELD,
        'answer_field': ANSWER_FIELD,
    }


def verify(request, purpose):
    """True when the request carries a fresh, unused answer for ``purpose``."""
    data = getattr(request, 'POST', None) or {}
    token = str(data.get(TOKEN_FIELD) or '')
    answer = str(data.get(ANSWER_FIELD) or '').strip()
    if not token or not answer.isdecimal() or len(answer) > 9:
        return _refused(request, purpose)
    try:
        payload = signing.loads(token, salt=SIGNING_SALT, max_age=LIFETIME_SECONDS)
    except signing.BadSignature:
        return _refused(request, purpose)
    if not isinstance(payload, dict) or payload.get('p') != purpose:
        return _refused(request, purpose)
    salt, challenge, maximum = payload.get('s'), payload.get('c'), payload.get('m')
    number = int(answer)
    if not isinstance(salt, str) or not isinstance(challenge, str) or not isinstance(maximum, int):
        return _refused(request, purpose)
    if number >= maximum or not secrets.compare_digest(_digest(salt, number), challenge):
        return _refused(request, purpose)
    # One use per challenge. A cache outage raises here: no answer passes without this record.
    if not cache.add(f'{USED_PREFIX}{challenge}', 1, timeout=LIFETIME_SECONDS + 60):
        return _refused(request, purpose)
    return True


def _client_ip(request):
    try:
        from dlux.utils import get_client_ip
        return get_client_ip(request) or 'unknown'
    except Exception:
        return 'unknown'


def _refused(request, purpose):
    """Log a refused check, once per address every ten minutes so bots cannot flood the log."""
    if request is not None and cache.add(f'{LOGGED_PREFIX}{_client_ip(request)}', 1, timeout=LOG_INTERVAL_SECONDS):
        try:
            from dlux.utils import log_audit_event
            log_audit_event(request, 'captcha_failed', 'CAPTCHA_FAILED', model_name='auth', number=purpose)
        except Exception:
            import logging
            logging.getLogger('dlux').warning('Could not write the captcha audit event', exc_info=True)
    return False


def _failure_keys(request, username):
    from .login_throttle import normalize_login_username
    keys = [f'{FAIL_PREFIX}ip:{_client_ip(request)}']
    name = normalize_login_username(username) if username else ''
    if name:
        keys.append(f'{FAIL_PREFIX}user:{name}')
    return keys


def note_failed_login(request, username):
    """Count a wrong password toward asking this address and username for the check."""
    if not captcha_enabled():
        return
    for key in _failure_keys(request, username):
        cache.add(key, 0, timeout=LOGIN_FAILURE_WINDOW_SECONDS)
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=LOGIN_FAILURE_WINDOW_SECONDS)
        cache.touch(key, LOGIN_FAILURE_WINDOW_SECONDS)


def login_needs_captcha(request, username=None):
    """True after enough failed passwords from this address, or for this username when given."""
    if not captcha_enabled():
        return False
    counts = cache.get_many(_failure_keys(request, username))
    return any(int(value or 0) >= LOGIN_FAILURES_BEFORE_CAPTCHA for value in counts.values())


def form_captcha(purpose, refused=False):
    """The challenge for a public form (``registration/_captcha.html``), or None while the captcha is off."""
    if not captcha_enabled():
        return None
    return {**issue_challenge(purpose), 'refused': bool(refused)}


def check(request, purpose):
    """True when the captcha is off, or on and answered."""
    return not captcha_enabled() or verify(request, purpose)
