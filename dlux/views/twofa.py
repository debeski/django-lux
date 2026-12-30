# Fundemental imports
import base64
import hashlib
import logging
import os
import secrets
import string
import time
from io import BytesIO

try:
    import pyotp
except ImportError:
    pyotp = None

try:
    import qrcode
except ImportError:
    qrcode = None

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import DatabaseError
from django.http import JsonResponse
from django.shortcuts import redirect, render, resolve_url
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.http import url_has_allowed_host_and_scheme
from django.urls import reverse
from django.views.decorators.http import require_POST

# Project imports
from ..links import home_address, page_address, profile_address
from ..guards import require_current_password
from ..notifications import notify
from ..translations import get_strings
from ..auth import identity_check
from ..auth.trust import (
    TRUSTED_DEVICE_COOKIE_NAME,
    TRUSTED_DEVICE_COOKIE_SALT,
    TRUSTED_DEVICE_MAX_AGE,
    device_label as trust_device_label,
    get_trusted_device_for_login as trust_get_trusted_device_for_login,
    issue_trusted_device,
    sync_session_device_metadata,
    trusted_device_model,
    trusted_device_token_hash,
)
from ..utils import email_flow_ready, email_switched_off, get_client_ip, get_email_service_status, get_profile_totp_secret, get_system_config, homepage_settings, log_audit_event, note_held_mail, queue_dlux_mail, set_profile_totp_state

User = get_user_model()
logger = logging.getLogger('dlux')

TWOFA_IP_VERIFY_LIMIT = int(getattr(settings, 'DLUX_2FA_IP_VERIFY_LIMIT', 20))
TWOFA_IP_VERIFY_WINDOW = int(getattr(settings, 'DLUX_2FA_IP_VERIFY_WINDOW', 600))
TWOFA_IP_SEND_LIMIT = int(getattr(settings, 'DLUX_2FA_IP_SEND_LIMIT', 10))
TWOFA_IP_SEND_WINDOW = int(getattr(settings, 'DLUX_2FA_IP_SEND_WINDOW', 3600))
TWOFA_USER_VERIFY_LIMIT = int(getattr(settings, 'DLUX_2FA_USER_VERIFY_LIMIT', 10))
TWOFA_USER_VERIFY_WINDOW = int(getattr(settings, 'DLUX_2FA_USER_VERIFY_WINDOW', 900))
LOGIN_2FA_CHALLENGE_MAX_FAILURES = int(getattr(settings, 'DLUX_2FA_CHALLENGE_MAX_FAILURES', 5))
# The public passwordless sign-in / sign-up (views/registration.py).
EMAIL_SIGNIN_INTENT = 'email_signin'
# Confirming who is at a signed-in browser: no other flow accepts or spends this code.
IDENTITY_INTENT = 'confirm_identity'
ENABLE_INTENTS = frozenset({'enable', 'enable_email', 'enable_phone', 'enable_totp'})
PRE_2FA_USER_ID_SESSION_KEY = 'pre_2fa_user_id'
PRE_2FA_METHOD_SESSION_KEY = 'pre_2fa_method'
PRE_2FA_EMAIL_SENT_SESSION_KEY = 'pre_2fa_email_sent'
PRE_2FA_EMAIL_AUTO_SENT_SESSION_KEY = 'pre_2fa_email_auto_sent'
PRE_2FA_NEXT_URL_SESSION_KEY = 'pre_2fa_next_url'
PRE_2FA_DEFAULT_REDIRECT_SESSION_KEY = 'pre_2fa_default_redirect'
PRE_2FA_STARTED_AT_SESSION_KEY = 'pre_2fa_started_at'
PRE_2FA_FAILURES_SESSION_KEY = 'pre_2fa_failures'
TOTP_SETUP_SESSION_KEY = 'dlux_totp_setup'

# Hard window to complete 2FA after the password step succeeds. The pre-2FA
# session state is abandoned once this elapses, so a half-finished challenge
# cannot linger for the whole session lifetime. 0 disables the window.
LOGIN_2FA_CHALLENGE_WINDOW_SECONDS = int(getattr(settings, 'DLUX_2FA_CHALLENGE_WINDOW_SECONDS', 300))


def _generate_backup_code_values():
    return [''.join(secrets.choice(string.digits) for _ in range(8)) for _ in range(8)]


def _is_hashed_backup_code(value):
    if not isinstance(value, str) or not value:
        return False
    try:
        identify_hasher(value)
        return True
    except Exception:
        return False


def _hash_backup_code_values(codes):
    hashed_codes = []
    for code in codes or []:
        normalized = str(code or '').strip()
        if normalized:
            hashed_codes.append(make_password(normalized))
    return hashed_codes


def _consume_backup_code(profile, raw_code):
    """Is ``raw_code`` a backup code of ``profile``? A right one is spent.

    The hashes take seconds. If another request changed the codes meanwhile, the new list decides.
    """
    normalized = str(raw_code or '').strip()
    if not normalized:
        return False
    # Each new round means that another request has just used or replaced codes.
    for _round in range(10):
        as_read = profile.backup_codes
        matched, remaining_codes = _match_backup_code(as_read or [], normalized)
        if remaining_codes is None:
            return False
        profiles = type(profile)._base_manager.filter(pk=profile.pk)
        if profiles.filter(backup_codes=as_read).update(backup_codes=remaining_codes):
            profile.backup_codes = remaining_codes
            return matched
        profile.refresh_from_db(fields=['backup_codes'], from_queryset=profiles)
    return False


def _match_backup_code(stored_codes, normalized):
    """``(found, the codes to store now)``; ``None`` for the codes when nothing is to be stored."""
    remaining_codes = []
    matched = False
    saw_legacy_value = False

    for stored_code in stored_codes:
        if not isinstance(stored_code, str) or not stored_code:
            continue

        if _is_hashed_backup_code(stored_code):
            if not matched and check_password(normalized, stored_code):
                matched = True
                continue
            remaining_codes.append(stored_code)
            continue

        saw_legacy_value = True
        if not matched and constant_time_compare(normalized, stored_code):
            matched = True
            continue
        remaining_codes.append(make_password(stored_code))

    return matched, remaining_codes if matched or saw_legacy_value else None


def _resolve_safe_login_redirect(request):
    session = getattr(request, 'session', None)
    if session is not None:
        next_url = str(session.get(PRE_2FA_NEXT_URL_SESSION_KEY) or '').strip()
        if next_url:
            return next_url
    # Per-user landing page (user_home_url) wins over the system default, not an explicit next.
    try:
        from ..utils import resolve_user_home_url
        user_home_url = resolve_user_home_url(getattr(request, 'user', None))
    except Exception:
        user_home_url = ''
    if own_page := page_address(user_home_url):
        return own_page
    if session is not None:
        default_redirect = str(session.get(PRE_2FA_DEFAULT_REDIRECT_SESSION_KEY) or '').strip()
        if default_redirect:
            return default_redirect

    next_url = request.GET.get('next') or request.POST.get('next')
    allowed_hosts = {request.get_host()} if request.get_host() else set()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts=allowed_hosts,
        require_https=request.is_secure(),
    ):
        return next_url

    try:
        config = get_system_config()
        home_url = homepage_settings(config)['default_url']
    except Exception:
        home_url = None

    return home_address(home_url)


def _resolve_totp_issuer_name():
    try:
        config = get_system_config()
    except Exception:
        config = {}

    identity = config.get('identity') if isinstance(config, dict) else {}
    if isinstance(identity, dict):
        issuer_name = str(identity.get('display_name') or '').strip()
        if issuer_name:
            return issuer_name

    if isinstance(config, dict):
        issuer_name = str(config.get('display_name') or config.get('verbose_name') or '').strip()
        if issuer_name:
            return issuer_name

    return 'DjangoLux'


def _otp_cache_key(user, intent):
    return f"otp_{user.pk}_{intent}"


def _otp_attempts_key(user, intent):
    return f"otp_attempts_{user.pk}_{intent}"


def _otp_cooldown_key(user, intent):
    return f"otp_cooldown_{user.pk}_{intent}"


def _email_code_setting(key, default):
    try:
        return max(1, int(get_system_config().get(key, default) or default))
    except (TypeError, ValueError):
        return default


def _email_code_lifetime_seconds():
    return _email_code_setting('email_code_lifetime_minutes', 5) * 60


def _email_code_max_attempts():
    return _email_code_setting('email_code_max_attempts', 3)


def _otp_cooldown_seconds(intent='login'):
    return _email_code_setting('email_code_resend_cooldown_seconds', 60)


def _otp_cooldown_scope(intent, recipient_email=None):
    if intent == 'enable_email' and recipient_email:
        return f"{intent}:{str(recipient_email).strip().lower()}"
    return intent


def _otp_cooldown_remaining(user, intent='login', recipient_email=None):
    raw_value = cache.get(_otp_cooldown_key(user, _otp_cooldown_scope(intent, recipient_email)))
    if not raw_value:
        return 0
    if isinstance(raw_value, (int, float)):
        return max(0, int(raw_value - time.time()))
    return _otp_cooldown_seconds(intent)


def _set_otp_cooldown(user, intent='login', recipient_email=None):
    cooldown_seconds = _otp_cooldown_seconds(intent)
    cache.set(
        _otp_cooldown_key(user, _otp_cooldown_scope(intent, recipient_email)),
        time.time() + cooldown_seconds,
        timeout=cooldown_seconds,
    )
    return cooldown_seconds


def _intent_family(intent):
    if intent in ('login', EMAIL_SIGNIN_INTENT):
        return intent
    return 'enable'


def _twofa_ip_key(kind, request, intent='login'):
    ip_address = get_client_ip(request) if request else None
    if not ip_address:
        return None
    if kind == 'verify':
        # One counter per flow: a posted intent string must not open a fresh one.
        normalized_intent = _intent_family(intent)
    else:
        normalized_intent = str(intent or 'login').replace(':', '_')
    return f"dlux:2fa:{kind}:ip:{ip_address}:{normalized_intent}"


def _twofa_user_key(user):
    return f"dlux:2fa:verify:user:{user.pk}" if user is not None and user.pk else None


def _twofa_user_limited(user):
    key = _twofa_user_key(user)
    return bool(key) and int(cache.get(key, 0) or 0) >= TWOFA_USER_VERIFY_LIMIT


def _increment_cache_counter(key, timeout):
    if not key:
        return 0
    cache.add(key, 0, timeout=timeout)
    try:
        return cache.incr(key)
    except ValueError:
        cache.add(key, 0, timeout=timeout)
        return cache.incr(key)


def _twofa_ip_limited(kind, request, intent='login'):
    key = _twofa_ip_key(kind, request, intent)
    if not key:
        return False
    limit = TWOFA_IP_SEND_LIMIT if kind == 'send' else TWOFA_IP_VERIFY_LIMIT
    return int(cache.get(key, 0) or 0) >= limit


def _record_twofa_ip_event(kind, request, intent='login'):
    key = _twofa_ip_key(kind, request, intent)
    timeout = TWOFA_IP_SEND_WINDOW if kind == 'send' else TWOFA_IP_VERIFY_WINDOW
    return _increment_cache_counter(key, timeout)


def _record_twofa_failure(request, user, intent):
    """Count a wrong code against the IP, the account and the sign-in challenge.

    Returns True when the sign-in challenge has used up its attempts.
    """
    _record_twofa_ip_event('verify', request, intent)
    _increment_cache_counter(_twofa_user_key(user), TWOFA_USER_VERIFY_WINDOW)
    if intent != 'login':
        return False
    session = request.session
    failures = int(session.get(PRE_2FA_FAILURES_SESSION_KEY, 0) or 0) + 1
    session[PRE_2FA_FAILURES_SESSION_KEY] = failures
    return failures >= LOGIN_2FA_CHALLENGE_MAX_FAILURES


def _totp_last_step_key(user):
    return f"dlux:2fa:totp:last_step:{user.pk}"


def _verify_totp_code(user, totp, code):
    """Accept a TOTP code once: a time step already used for this account is refused."""
    code = str(code or '').strip()
    if not code.isdigit() or len(code) != int(getattr(totp, 'digits', 6)):
        return False
    interval = int(getattr(totp, 'interval', 30) or 30)
    current = int(time.time()) // interval
    matched_step = None
    for step in (current - 1, current, current + 1):
        if constant_time_compare(totp.generate_otp(step), code):
            matched_step = step
            break
    if matched_step is None:
        return False
    key = _totp_last_step_key(user)
    last_step = cache.get(key)
    try:
        if last_step is not None and matched_step <= int(last_step):
            return False
    except (TypeError, ValueError):
        pass
    if not cache.add(f"{key}:{matched_step}", 1, timeout=interval * 4):
        return False
    cache.set(key, matched_step, timeout=interval * 4)
    return True


def _otp_code_matches(data, raw_code):
    normalized = str(raw_code or '')
    if data.get('code_hash'):
        return check_password(normalized, data.get('code_hash'))
    return constant_time_compare(str(data.get('code', '')), normalized)


def _generate_email_otp_code():
    return ''.join(secrets.choice(string.digits) for _ in range(6))


def _email_otp_exists(user, intent='login'):
    return bool(cache.get(_otp_cache_key(user, intent)))


def _trusted_device_model():
    return trusted_device_model()


def _trusted_device_token_hash(raw_token):
    return trusted_device_token_hash(raw_token)


def _device_label(user_agent):
    return trust_device_label(user_agent)


def _sync_session_device_metadata(request, trusted_device=None):
    """After a sign-in. ``trusted_device`` stood in for the second factor, which nobody has shown."""
    if trusted_device is not None:
        identity_check.forget_sign_in(request)
    return sync_session_device_metadata(request, trusted_device=trusted_device)


def _primary_login_methods(profile):
    methods = []
    if getattr(profile, 'is_totp_2fa_enabled', False):
        methods.append('totp')
    if getattr(profile, 'is_email_2fa_enabled', False):
        methods.append('email')
    if getattr(profile, 'is_phone_2fa_enabled', False):
        methods.append('phone')
    return methods


def _default_login_method(profile):
    methods = _primary_login_methods(profile)
    if 'totp' in methods:
        return 'totp'
    if 'email' in methods:
        return 'email'
    if 'phone' in methods:
        return 'phone'
    return 'email'


def _clear_pre_2fa_session_state(request):
    session = getattr(request, 'session', None)
    if session is None:
        return
    for key in (
        PRE_2FA_USER_ID_SESSION_KEY,
        PRE_2FA_METHOD_SESSION_KEY,
        PRE_2FA_EMAIL_SENT_SESSION_KEY,
        PRE_2FA_EMAIL_AUTO_SENT_SESSION_KEY,
        PRE_2FA_NEXT_URL_SESSION_KEY,
        PRE_2FA_DEFAULT_REDIRECT_SESSION_KEY,
        PRE_2FA_STARTED_AT_SESSION_KEY,
        PRE_2FA_FAILURES_SESSION_KEY,
    ):
        session.pop(key, None)


def _login_challenge_expired(request):
    """True when the pre-2FA challenge has exceeded the completion window."""
    if LOGIN_2FA_CHALLENGE_WINDOW_SECONDS <= 0:
        return False
    started = getattr(request, 'session', {}).get(PRE_2FA_STARTED_AT_SESSION_KEY)
    if not started:
        return False
    try:
        return (time.time() - float(started)) > LOGIN_2FA_CHALLENGE_WINDOW_SECONDS
    except (TypeError, ValueError):
        return False


def get_trusted_device_for_login(request, user):
    return trust_get_trusted_device_for_login(request, user)


def prepare_login_2fa_challenge(request, user, *, next_url='', default_redirect=''):
    profile = user.profile
    primary_methods = _primary_login_methods(profile)
    default_method = _default_login_method(profile)
    session = request.session
    session[PRE_2FA_USER_ID_SESSION_KEY] = user.pk
    session[PRE_2FA_METHOD_SESSION_KEY] = default_method
    session[PRE_2FA_EMAIL_SENT_SESSION_KEY] = False
    session[PRE_2FA_EMAIL_AUTO_SENT_SESSION_KEY] = False
    session[PRE_2FA_NEXT_URL_SESSION_KEY] = str(next_url or '').strip()
    session[PRE_2FA_DEFAULT_REDIRECT_SESSION_KEY] = str(default_redirect or '').strip()
    session[PRE_2FA_STARTED_AT_SESSION_KEY] = time.time()

    auto_sent = False
    if primary_methods == ['email'] and str(user.email or '').strip():
        auto_sent = bool(send_otp(request, user, intent='login'))
        session[PRE_2FA_METHOD_SESSION_KEY] = 'email'
        session[PRE_2FA_EMAIL_SENT_SESSION_KEY] = bool(auto_sent or _email_otp_exists(user, 'login'))
        session[PRE_2FA_EMAIL_AUTO_SENT_SESSION_KEY] = bool(auto_sent)
        if not auto_sent and profile.backup_codes and email_switched_off():
            session[PRE_2FA_METHOD_SESSION_KEY] = 'backup_code'
    session.modified = True
    return auto_sent


def _issue_trusted_device(request, response, user):
    return issue_trusted_device(request, response, user)


def _build_login_challenge_state(request, user):
    s = get_strings()
    profile = user.profile
    session = request.session
    current_method = str(session.get(PRE_2FA_METHOD_SESSION_KEY) or _default_login_method(profile)).strip() or 'email'
    if current_method == 'phone':
        current_method = 'email'
    if current_method == 'backup_code':
        code_length = 8
    else:
        code_length = 6
    return {
        'current_method': current_method,
        'default_method': _default_login_method(profile),
        'email_available': bool(profile.is_email_2fa_enabled),
        'totp_available': bool(profile.is_totp_2fa_enabled),
        'backup_available': bool(profile.backup_codes),
        'email_only': _primary_login_methods(profile) == ['email'],
        'email_sent': bool(session.get(PRE_2FA_EMAIL_SENT_SESSION_KEY) or _email_otp_exists(user, 'login')),
        'email_auto_sent': bool(session.get(PRE_2FA_EMAIL_AUTO_SENT_SESSION_KEY)),
        'email_resend_cooldown_seconds': _otp_cooldown_remaining(user, 'login'),
        'code_length': code_length,
        'trust_device_label': s.get('2fa_trust_device_label'),
        'verify_url': reverse('verify_otp_login'),
        'resend_url': reverse('resend_otp_login'),
    }


# 2FA Helper — Generates and emails a 6-digit OTP code
def send_otp(request, user, intent='login', recipient_email=None):
    """
    Generates a 6-digit OTP, stores it in cache, and sends it via email.
    intent: 'login' or an enable_* flow.
    """
    if _twofa_ip_limited('send', request, intent):
        logger.warning("2FA OTP send rate limited for user pk=%s intent=%s", user.pk, intent)
        return False

    recipient_email = str(recipient_email or user.email or '').strip()
    if _otp_cooldown_remaining(user, intent, recipient_email):
        return False

    if not recipient_email:
        return False

    if email_switched_off():
        # Before a code is stored: the page must not say that one is on its way.
        note_held_mail('signin_code')
        return False

    _record_twofa_ip_event('send', request, intent)

    code = _generate_email_otp_code()
    cache_key = _otp_cache_key(user, intent)
    payload = {'code_hash': make_password(code), 'attempts': 0}
    if intent == 'enable_email':
        payload['email'] = recipient_email
    lifetime = _email_code_lifetime_seconds()
    cache.set(cache_key, payload, timeout=lifetime)
    cache.delete(_otp_attempts_key(user, intent))
    _set_otp_cooldown(user, intent, recipient_email)

    s = get_strings()
    if intent == EMAIL_SIGNIN_INTENT:
        subject_key, body_key = 'email_code_mail_subject', 'email_code_mail_body'
    elif intent == 'login':
        subject_key, body_key = '2fa_login_email_subject', '2fa_email_body'
    else:
        subject_key, body_key = '2fa_setup_email_subject', '2fa_email_body'
    subject = s.get(subject_key)
    body = s.get(body_key).format(code=code, minutes=lifetime // 60)

    if not queue_dlux_mail(subject, body, [recipient_email], feature='signin_code'):
        logger.warning("Failed to send OTP challenge email for user pk=%s intent=%s", user.pk, intent)
        return False
    logger.info("Queued OTP challenge email for user pk=%s intent=%s", user.pk, intent)
    return True


# 2FA Helper — Verifies an OTP code against the cache
def verify_otp_logic(user, code, intent='login'):
    """
    Verifies the OTP from cache.
    Returns: (True, None) or (False, error_message_key)
    """
    cache_key = _otp_cache_key(user, intent)
    data = cache.get(cache_key)

    if not data:
        return False, '2fa_invalid_code'

    # Reserve the attempt atomically before comparing, so parallel guesses
    # cannot share one count.
    attempts_key = _otp_attempts_key(user, intent)
    attempts = _increment_cache_counter(attempts_key, _email_code_lifetime_seconds())
    max_attempts = _email_code_max_attempts()
    if attempts > max_attempts:
        cache.delete(cache_key)
        return False, '2fa_invalid_code'

    if _otp_code_matches(data, code):
        # Several requests may hold the right code at once; only the first to add this passes.
        spent = hashlib.sha256(str(data.get('code_hash') or data.get('code')).encode()).hexdigest()
        first = cache.add(f'otp_spent_{spent}', 1, timeout=_email_code_lifetime_seconds() + 60)
        cache.delete(cache_key)
        cache.delete(attempts_key)
        return (True, None) if first else (False, '2fa_invalid_code')

    if attempts >= max_attempts:
        cache.delete(cache_key)
    return False, '2fa_invalid_code'


def send_identity_code(request):
    """Email the signed-in user a code that confirms who they are. ``(sent, seconds until the next one)``."""
    from ..auth.identity_check import can_email_code

    sent = can_email_code(request.user) and send_otp(request, request.user, intent=IDENTITY_INTENT)
    return bool(sent), _otp_cooldown_remaining(request.user, IDENTITY_INTENT)


def check_identity_code(request, raw_code, *, second_factor):
    """Is ``raw_code`` right? ``second_factor`` takes app and backup codes too; otherwise only an emailed one.

    Wrong codes count against the address and the account, like at sign-in.
    """
    user, code = request.user, str(raw_code or '').strip()
    if not code or _twofa_ip_limited('verify', request, IDENTITY_INTENT) or _twofa_user_limited(user):
        return False
    profile = user.profile
    valid = False
    if second_factor and profile.is_totp_2fa_enabled and pyotp:
        totp_secret = get_profile_totp_secret(profile)
        valid = bool(totp_secret) and _verify_totp_code(user, pyotp.TOTP(totp_secret), code)
    if not valid and (not second_factor or profile.is_email_2fa_enabled):
        valid = verify_otp_logic(user, code, intent=IDENTITY_INTENT)[0]
        if valid:
            # Whoever has just used a code may be asked for another at once.
            cache.delete(_otp_cooldown_key(user, IDENTITY_INTENT))
    if not valid and second_factor:
        valid = _consume_backup_code(profile, code)
        if valid:
            log_audit_event(request, '2fa_change', 'UPDATE', instance=user, model_name='2fa',
                            details={'method': 'backup_code', 'intent': IDENTITY_INTENT})
    if valid:
        cache.delete(_twofa_user_key(user))
        return True
    _record_twofa_failure(request, user, IDENTITY_INTENT)
    log_audit_event(request, '2fa_failed', '2FA_FAILED', model_name='2fa',
                    details={'user_id': user.pk, 'intent': IDENTITY_INTENT})
    return False


# 2FA Config — The 2FA methods a user may set up: switched on and deliverable
def get_2fa_config():
    """The methods offered for setup: email needs the admin switch and working email delivery."""
    config = get_system_config()
    return {
        'email': bool(config.get('email_2fa', False)) and email_flow_ready(get_email_service_status()),
        'phone': bool(os.getenv('SMS_BACKEND')),
        'totp': bool(pyotp and qrcode),
    }


def _login_user_methods(user):
    return {
        'email': user.profile.is_email_2fa_enabled and not email_switched_off(),
        'phone': user.profile.is_phone_2fa_enabled,
        'totp': user.profile.is_totp_2fa_enabled,
        'backup': bool(user.profile.backup_codes),
    }


def _login_style_context(request):
    """Login-page style config so the 2FA verify page mirrors the configured
    login style (split / centered / minimal / fullpage) and hero message.
    APP_CONFIG.login is always available as a template fallback; this also
    resolves the per-language hero used by the fullpage style."""
    from ..utils import get_system_config
    config = get_system_config()
    login_cfg = config.get('login', {}) or {}
    hero = login_cfg.get('hero_message', '')
    if isinstance(hero, dict):
        current_lang = request.session.get('lang') or config.get('default_language', 'en')
        hero = hero.get(current_lang) or (next(iter(hero.values()), '') if hero else '')
    return {'login_config': login_cfg, 'login_hero_message': hero}


# 2FA View — Handles OTP verification for login and method activation
def verify_otp_view(request, intent='login'):
    """
    Handles OTP verification for Login and Activating specific methods.
    intent: 'login', 'enable', 'enable_email', 'enable_phone', 'enable_totp'
    """
    s = get_strings()
    error_message = None
    user = None
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'

    if intent == 'login':
        user_id = request.session.get(PRE_2FA_USER_ID_SESSION_KEY)
        if not user_id:
            return redirect('login')
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            _clear_pre_2fa_session_state(request)
            return redirect('login')
        if _login_challenge_expired(request):
            _clear_pre_2fa_session_state(request)
            expired_msg = s.get('2fa_challenge_expired')
            if is_ajax:
                return JsonResponse(
                    {'status': 'error', 'message': expired_msg, 'redirect_url': reverse('login')},
                    status=440,
                )
            notify.error(expired_msg, request=request, action='2fa_challenge_expired', category='security')
            return redirect('login')
    else:
        if not request.user.is_authenticated:
            if is_ajax:
                return JsonResponse({'status': 'error', 'message': s.get('err_not_authenticated')}, status=403)
            return redirect('login')
        user = request.user

    user_methods = _login_user_methods(user) if intent == 'login' else {}

    if request.method == 'POST':
        code = request.POST.get('otp_code', '').strip()
        method = str(request.POST.get('method') or '').strip() or (
            request.session.get(PRE_2FA_METHOD_SESSION_KEY, 'email') if intent == 'login' else 'email'
        )
        posted_intent = str(request.POST.get('intent') or '').strip()
        if intent != 'login' and posted_intent in ENABLE_INTENTS:
            intent = posted_intent

        if _twofa_ip_limited('verify', request, intent) or _twofa_user_limited(user):
            error_msg = s.get('2fa_invalid_code')
            if is_ajax:
                return JsonResponse({'status': 'error', 'message': error_msg}, status=429)
            error_message = error_msg
            return render(request, 'dlux/auth/verify.html', {
                'intent': intent,
                'error_message': error_message,
                'DLUX_STRINGS': s,
                'user_methods': user_methods,
                'challenge_state': _build_login_challenge_state(request, user) if intent == 'login' else {},
                **_login_style_context(request),
            }, status=429)

        is_valid = False
        error_key = '2fa_invalid_code'
        pending_email = None

        if intent == 'enable_totp' or (intent == 'login' and method == 'totp'):
            totp_secret = get_profile_totp_secret(user.profile)
            if intent == 'login':
                # A setup that was never finished leaves a key behind, which signs nobody in.
                offered = user.profile.is_totp_2fa_enabled
            else:
                # Beside another method only the key that setup_totp gave this session after its question.
                offered = not user.profile.is_2fa_enabled or constant_time_compare(
                    request.session.get(TOTP_SETUP_SESSION_KEY) or '', _totp_setup_mark(totp_secret))
            if pyotp and totp_secret and offered:
                is_valid = _verify_totp_code(user, pyotp.TOTP(totp_secret), code)
        elif intent == 'login' and method == 'backup_code':
            is_valid = _consume_backup_code(user.profile, code)
        elif intent == 'login' and method == 'email':
            is_valid, error_key = verify_otp_logic(user, code, intent='login')
        else:
            check_intent = intent
            if intent == 'enable' and method in {'email', 'phone'}:
                check_intent = f'enable_{method}'
            pending_email = None
            if check_intent == 'enable_email':
                pending_data = cache.get(_otp_cache_key(user, check_intent)) or {}
                pending_email = str(pending_data.get('email') or '').strip()
            is_valid, error_key = verify_otp_logic(user, code, intent=check_intent)

        was_2fa_enabled = user.profile.is_2fa_enabled
        if is_valid and intent == 'enable_totp':
            # Only the key the code was checked against, not one another request stored meanwhile.
            is_valid = set_profile_totp_state(
                user.profile, enabled=True, only_if={'totp_secret': user.profile.totp_secret},
            ) is not None

        if is_valid:
            if intent == 'login':
                cache.delete(_twofa_user_key(user))
                login(request, user)
                _sync_session_device_metadata(request)
                from ..auth.trust import enforce_single_active_session
                enforce_single_active_session(request, user)
                redirect_url = _resolve_safe_login_redirect(request)
                should_trust_device = str(request.POST.get('trust_device') or '').strip().lower() in {'1', 'true', 'on', 'yes'}
                response = JsonResponse({'status': 'success', 'redirect_url': redirect_url}) if is_ajax else redirect(redirect_url)
                if should_trust_device:
                    _issue_trusted_device(request, response, user)
                _clear_pre_2fa_session_state(request)
                return response

            if intent == 'enable_email':
                if pending_email:
                    try:
                        validate_email(pending_email)
                    except ValidationError:
                        return JsonResponse({'status': 'error', 'message': s.get('2fa_invalid_email')}, status=400)
                    if user.email != pending_email:
                        user.email = pending_email
                        user.save(update_fields=['email'])
                user.profile.is_email_2fa_enabled = True
                if hasattr(user.profile, 'email_verified_at'):
                    user.profile.email_verified_at = timezone.now()
            elif intent == 'enable_phone':
                user.profile.is_phone_2fa_enabled = True
            elif intent == 'enable_totp':
                request.session.pop(TOTP_SETUP_SESSION_KEY, None)

            if intent == 'enable_email' and hasattr(user.profile, 'email_verified_at'):
                user.profile.save(update_fields=['is_email_2fa_enabled', 'email_verified_at'])
            elif intent == 'enable_email':
                user.profile.save(update_fields=['is_email_2fa_enabled'])
            elif intent == 'enable_phone':
                user.profile.save(update_fields=['is_phone_2fa_enabled'])

            response_data = {'status': 'success'}
            if not was_2fa_enabled or not user.profile.backup_codes:
                raw_codes = _generate_backup_code_values()
                user.profile.backup_codes = _hash_backup_code_values(raw_codes)
                user.profile.save(update_fields=['backup_codes'])
                response_data['backup_codes'] = raw_codes

            log_audit_event(request, '2fa_change', '2FA_ENABLE', model_name='2fa')

            if is_ajax:
                return JsonResponse(response_data)

            notify.success(s.get('2fa_enabled_msg'), request=request, action='2fa_enabled', category='security')
            return redirect(profile_address('security'))

        challenge_spent = _record_twofa_failure(request, user, intent)
        try:
            log_audit_event(
                request, '2fa_failed', '2FA_FAILED', model_name='2fa',
                details={'user_id': user.pk, 'method': method, 'intent': intent},
            )
        except Exception:
            logger.warning("Could not write the 2FA failure audit event for user pk=%s", user.pk, exc_info=True)
        error_msg = s.get(error_key)
        if challenge_spent:
            _clear_pre_2fa_session_state(request)
            spent_msg = s.get('2fa_challenge_too_many_attempts')
            if is_ajax:
                return JsonResponse(
                    {'status': 'error', 'message': spent_msg, 'redirect_url': reverse('login')},
                    status=440,
                )
            notify.error(spent_msg, request=request, action='2fa_challenge_too_many_attempts', category='security')
            return redirect('login')
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': error_msg})
        error_message = error_msg
    elif intent == 'login' and _primary_login_methods(user.profile) == ['email'] and email_switched_off():
        error_message = s.get('2fa_email_switched_off_backup' if user_methods['backup'] else '2fa_email_switched_off')

    return render(request, 'dlux/auth/verify.html', {
        'intent': intent,
        'error_message': error_message,
        'DLUX_STRINGS': s,
        'user_methods': user_methods,
        'challenge_state': _build_login_challenge_state(request, user) if intent == 'login' else {},
        **_login_style_context(request),
    })


def _totp_setup_mark(raw_secret):
    return salted_hmac('dlux.totp.setup', raw_secret or '').hexdigest()


def qr_picture(text):
    """A QR code of ``text``: a PNG in base64, for a ``data:`` address."""
    buffered = BytesIO()
    qrcode.make(text).save(buffered, format='PNG')
    return base64.b64encode(buffered.getvalue()).decode()


# 2FA Setup — Generates TOTP secret and QR code for authenticator apps
@login_required
@require_POST
def setup_totp(request):
    """Generates secret and QR code."""
    if not pyotp or not qrcode:
        return JsonResponse({'status': 'error', 'message': get_strings().get('err_totp_unavailable')}, status=503)

    profile = request.user.profile
    if profile.is_totp_2fa_enabled:
        # The live seed is never shown again; disable TOTP (password required) to re-enrol.
        return JsonResponse({'status': 'error', 'message': get_strings().get('err_already_enabled')}, status=409)
    beside_another = profile.is_2fa_enabled
    if beside_another:
        # Once confirmed, its codes open the account like those of the method in use.
        if failure_response := require_current_password(request, redirect_name=profile_address('security'), allow_confirmed=True):
            return failure_response
    # Always a new key: an unfinished setup may have shown the last one to somebody else.
    raw_secret = pyotp.random_base32()
    try:
        stored = set_profile_totp_state(profile, raw_secret=raw_secret, only_if={'is_totp_2fa_enabled': False})
    except DatabaseError:
        logger.exception("Failed to save encrypted TOTP secret for user pk=%s", request.user.pk)
        return JsonResponse({
            'status': 'error',
            'message': get_strings().get('err_unable_save_totp'),
        }, status=500)
    except Exception:
        logger.exception("Failed to persist TOTP secret for user pk=%s", request.user.pk)
        return JsonResponse({
            'status': 'error',
            'message': get_strings().get('2fa_totp_prepare_failed'),
        }, status=500)
    if stored is None:
        # Another request confirmed its key in the meantime, and that one stays.
        return JsonResponse({'status': 'error', 'message': get_strings().get('err_already_enabled')}, status=409)
    if beside_another:
        request.session[TOTP_SETUP_SESSION_KEY] = _totp_setup_mark(raw_secret)

    try:
        account_name = str(request.user.email or request.user.get_username() or '').strip()
        totp_uri = pyotp.TOTP(raw_secret).provisioning_uri(
            name=account_name,
            issuer_name=_resolve_totp_issuer_name()
        )

        img_str = qr_picture(totp_uri)
    except Exception:
        logger.exception("Failed to generate TOTP setup payload for user pk=%s", request.user.pk)
        return JsonResponse({
            'status': 'error',
            'message': get_strings().get('2fa_totp_generate_failed'),
        }, status=500)

    return JsonResponse({
        'status': 'success',
        'qr_code': img_str,
        'secret': raw_secret,
    })


# 2FA Setup — Triggers OTP delivery for activating email/phone 2FA
@login_required
@require_POST
def enable_2fa(request):
    """
    Triggers 2FA Setup for Email/Phone.
    Target method specified by POST param 'method' (email/phone).
    """
    s = get_strings()
    method = request.POST.get('method', 'email')
    if method not in {'email', 'phone'}:
        return JsonResponse({'status': 'error', 'message': s.get('err_invalid_method')}, status=400)
    if not get_2fa_config()[method]:
        return JsonResponse({'status': 'error', 'message': s.get('err_2fa_method_unavailable')}, status=403)

    if method == 'email' and request.user.profile.is_email_2fa_enabled:
        return JsonResponse({'status': 'error', 'message': s.get('err_already_enabled')})
    if method == 'phone' and request.user.profile.is_phone_2fa_enabled:
        return JsonResponse({'status': 'error', 'message': s.get('err_already_enabled')})

    recipient_email = None
    if method == 'email':
        recipient_email = str(request.POST.get('email') or request.user.email or '').strip()
        try:
            validate_email(recipient_email)
        except ValidationError:
            return JsonResponse({'status': 'error', 'message': s.get('2fa_invalid_email')}, status=400)
        own_email = str(request.user.email or '').strip()
        if recipient_email.lower() == own_email.lower():
            recipient_email = own_email
        # Another address becomes the account's email once its code is entered, and
        # that needs the current password, as on the profile form.
        elif not request.user.has_usable_password():
            return JsonResponse({'status': 'error', 'message': s.get('help_email_no_password')}, status=403)
        elif failure_response := require_current_password(request, redirect_name=profile_address('security')):
            return failure_response

    intent = f'enable_{method}'
    wait = _otp_cooldown_remaining(request.user, intent, recipient_email or request.user.email)
    if wait:
        response = JsonResponse(
            {'status': 'error', 'message': s.get('2fa_email_resend_wait').format(seconds=wait)}, status=429)
        response['Retry-After'] = str(wait)
        return response
    if send_otp(request, request.user, intent=intent, recipient_email=recipient_email):
        return JsonResponse({'status': 'success'})

    return JsonResponse({'status': 'error', 'message': s.get('err_failed_send_otp')}, status=503)


# 2FA Management — Disables a specific 2FA method and clears its secret
@login_required
@require_POST
def disable_2fa(request):
    """
    Disables a specific 2FA method.
    """
    s = get_strings()
    if failure_response := require_current_password(request, redirect_name=profile_address('security'), allow_confirmed=True):
        return failure_response

    method = request.POST.get('method')
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    profile = request.user.profile

    if method == 'email':
        profile.is_email_2fa_enabled = False
        update_fields = ['is_email_2fa_enabled']
    elif method == 'phone':
        profile.is_phone_2fa_enabled = False
        update_fields = ['is_phone_2fa_enabled']
    elif method == 'totp':
        set_profile_totp_state(profile, raw_secret='', enabled=False)
        update_fields = []
    else:
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': s.get('err_invalid_method')}, status=400)
        notify.error(s.get('err_invalid_method'), request=request, action='2fa_invalid_method', category='security')
        return redirect(profile_address('security'))

    if update_fields:
        profile.save(update_fields=update_fields)

    log_audit_event(request, '2fa_change', '2FA_DISABLE', model_name='2fa')

    if is_ajax:
        return JsonResponse({'status': 'success'})

    notify.success(s.get('2fa_disabled_msg'), request=request, action='2fa_disabled', category='security')
    return redirect(profile_address('security'))


# 2FA Helper — Resends OTP code for login or method activation
@require_POST
def resend_otp(request, intent='login'):
    s = get_strings()
    intent = request.POST.get('intent') or intent
    requested_method = str(request.POST.get('method') or '').strip()
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    user = None

    if intent == 'login':
        user_id = request.session.get(PRE_2FA_USER_ID_SESSION_KEY)
        if user_id:
            try:
                user = User.objects.get(pk=user_id)
            except User.DoesNotExist:
                user = None
    elif request.user.is_authenticated:
        user = request.user

    can_send = bool(user)
    if intent == 'login' and user:
        can_send = bool(getattr(user.profile, 'is_email_2fa_enabled', False))
        if requested_method in {'email', 'totp'}:
            request.session[PRE_2FA_METHOD_SESSION_KEY] = 'email' if requested_method == 'email' else 'totp'
        cooldown_seconds = _otp_cooldown_remaining(user, 'login')
        if requested_method == 'email' and cooldown_seconds:
            if is_ajax:
                return JsonResponse({
                    'status': 'error',
                    'message': s.get('err_unable_send_code'),
                    'cooldown_seconds': cooldown_seconds,
                }, status=400)
            notify.error(s.get('err_unable_send_code'), request=request, action='2fa_resend_blocked', category='security')
            return redirect('verify_otp_login')

    if can_send and send_otp(request, user, intent=intent):
        if intent == 'login':
            request.session[PRE_2FA_METHOD_SESSION_KEY] = 'email'
            request.session[PRE_2FA_EMAIL_SENT_SESSION_KEY] = True
            request.session[PRE_2FA_EMAIL_AUTO_SENT_SESSION_KEY] = False
            request.session.modified = True
        cooldown_seconds = _otp_cooldown_remaining(user, intent, str(user.email or '').strip() if user else None)
        if is_ajax:
            return JsonResponse({
                'status': 'success',
                'message': s.get('msg_code_sent'),
                'cooldown_seconds': cooldown_seconds,
                'resent_method': 'email',
            })
        notify.success(s.get('msg_code_sent'), request=request, action='2fa_code_sent', category='security')
    else:
        cooldown_seconds = _otp_cooldown_remaining(user, intent, str(user.email or '').strip() if user else None) if user else 0
        if is_ajax:
            return JsonResponse({
                'status': 'error',
                'message': s.get('err_unable_send_code'),
                'cooldown_seconds': cooldown_seconds,
            }, status=400)
        notify.error(s.get('err_unable_send_code'), request=request, action='2fa_code_send_failed', category='security')

    if intent == 'login':
        return redirect('verify_otp_login')
    return redirect('verify_otp_enable')


# 2FA Management — Generates new backup codes for account recovery
@login_required
@require_POST
def generate_backup_codes(request):
    """Generates 8 new backup codes for the user."""
    if failure_response := require_current_password(request, redirect_name=profile_address('security'), allow_confirmed=True):
        return failure_response

    raw_codes = _generate_backup_code_values()
    request.user.profile.backup_codes = _hash_backup_code_values(raw_codes)
    request.user.profile.save(update_fields=['backup_codes'])
    return JsonResponse({'status': 'success', 'codes': raw_codes})
