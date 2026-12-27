import hashlib
import logging
import secrets
import time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.text import slugify

from ..system.constants import (
    REGISTRATION_ACTIVATION_AUTO_LOGIN,
    REGISTRATION_METHOD_EMAIL_CODE,
    REGISTRATION_METHOD_LINK,
    REGISTRATION_STATUS_ACTIVATED,
    REGISTRATION_STATUS_EXPIRED,
    REGISTRATION_STATUS_PENDING_APPROVAL,
    REGISTRATION_STATUS_PENDING_EMAIL,
)
from ..models import PublicRegistration
from ..utils.config import policy_link
from ..utils import build_config_groups, email_flow_ready, get_client_ip, get_email_service_status, get_system_config, queue_dlux_mail


logger = logging.getLogger('dlux')

REGISTRATION_TOKEN_TTL_SECONDS = 24 * 60 * 60
REGISTRATION_THROTTLE_SECONDS = 60 * 60
REGISTRATION_IP_LIMIT = 10
REGISTRATION_EMAIL_LIMIT = 3


def normalize_registration_email(email):
    return str(email or '').strip().lower()


def public_registration_config():
    config = get_system_config()
    return {
        'enabled': bool(config.get('public_registration_enabled', False)),
        'activation_mode': config.get('registration_activation_mode') or REGISTRATION_ACTIVATION_AUTO_LOGIN,
        'method': config.get('registration_method') or REGISTRATION_METHOD_LINK,
        'throttle_enabled': bool(config.get('registration_throttle_enabled', True)),
        'honeypot_enabled': bool(config.get('honeypot_enabled', True)),
        'require_consent': bool(config.get('registration_require_consent', False)),
        'policy_version': str(config.get('registration_policy_version', '') or '').strip(),
        'privacy_policy_url': config.get('privacy_policy_url', '') or '',
        'terms_url': config.get('terms_url', '') or '',
        'privacy_policy_link': policy_link('privacy', config),
        'terms_link': policy_link('terms', config),
    }


class RegistrationConsentRequired(Exception):
    """Raised when a sign-up arrives without the agreement the site requires."""


def registration_consent(agreed, config=None):
    """
    Enforce ``registration_require_consent`` and return the consent record for a
    new :class:`PublicRegistration`.

    Every sign-up path calls this before it creates a user. It raises
    :class:`RegistrationConsentRequired` when agreement is required and missing.
    The returned dict goes to ``PublicRegistration.create_for_user(consent=...)``:
    ``consented_at`` is set whenever the person agreed (required or not), with the
    operator's ``registration_policy_version`` at that moment.
    """
    config = config if config is not None else public_registration_config()
    agreed = bool(agreed)
    if config.get('require_consent') and not agreed:
        raise RegistrationConsentRequired
    if not agreed:
        return {'consented_at': None, 'policy_version': ''}
    return {
        'consented_at': timezone.now(),
        'policy_version': str(config.get('policy_version', '') or '')[:64],
    }


def activate_public_registration(registration, request=None):
    """
    Activate the user of ``registration`` and send ``public_user_activated`` once.

    Every path that makes a public user active ends here: link verification,
    staff approval, emailed code, and the identity-provider sign-ins. Returns
    False when the registration was already activated. See
    :meth:`PublicRegistration.activate`.
    """
    return registration.activate(request=request)


def public_registration_available():
    config = public_registration_config()
    return bool(config['enabled'] and email_flow_ready(get_email_service_status()))


def _hashed_key(value):
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()


def _increment_throttle(key, timeout):
    count = cache.get(key, 0)
    if count:
        cache.incr(key)
        return count + 1
    cache.set(key, 1, timeout=timeout)
    return 1


def registration_throttle_allows(request, email):
    config = public_registration_config()
    if not config['throttle_enabled']:
        return True

    ip = get_client_ip(request) or 'unknown'
    email_key = _hashed_key(normalize_registration_email(email))
    ip_count = _increment_throttle(f'dlux:registration:ip:{ip}', REGISTRATION_THROTTLE_SECONDS)
    email_count = _increment_throttle(f'dlux:registration:email:{email_key}', REGISTRATION_THROTTLE_SECONDS)
    return ip_count <= REGISTRATION_IP_LIMIT and email_count <= REGISTRATION_EMAIL_LIMIT


def generate_registration_username(email):
    User = get_user_model()
    local_part = normalize_registration_email(email).split('@', 1)[0]
    base = slugify(local_part).replace('-', '_')[:24] or 'user'
    username = base
    while User._default_manager.filter(username__iexact=username).exists():
        username = f"{base}_{secrets.token_hex(3)}"
    return username


def existing_registration_email(email):
    User = get_user_model()
    normalized = normalize_registration_email(email)
    return User._default_manager.filter(email__iexact=normalized).exists()


def create_inactive_registration_user(form, request, consent=None):
    config = public_registration_config()
    if consent is None:
        consent = registration_consent(form.cleaned_data.get('consent'), config=config)
    email = normalize_registration_email(form.cleaned_data['email'])
    User = get_user_model()
    user = User(
        username=generate_registration_username(email),
        email=email,
        first_name=form.cleaned_data.get('first_name', ''),
        last_name=form.cleaned_data.get('last_name', ''),
        is_active=False,
    )
    user.set_password(form.cleaned_data['password1'])
    user._dlux_public_registration = True
    user.save()
    registration, token = PublicRegistration.create_for_user(
        user=user,
        email=email,
        activation_mode=config['activation_mode'],
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', ''),
        ttl_seconds=getattr(settings, 'DLUX_REGISTRATION_TOKEN_TTL_SECONDS', REGISTRATION_TOKEN_TTL_SECONDS),
        consent=consent,
        signup_method='link',
    )
    return registration, token


def send_registration_verification_email(request, registration, token):
    verify_url = request.build_absolute_uri(reverse('register_verify', args=[token]))
    subject = "Verify your account"
    system_config = get_system_config()
    identity = build_config_groups(system_config).get('identity', {})
    context = {
        'registration': registration,
        'verify_url': verify_url,
        'system_name': identity.get('display_name') or 'DjangoLux',
    }
    text_body = render_to_string('registration/email/verify_registration.txt', context)
    if not queue_dlux_mail(subject, text_body, [registration.email], feature='registration'):
        logger.warning("Public registration verification email failed for registration id %s", registration.pk)
        return False
    return True


EMAIL_CODE_ACCOUNT_NEW = 'new'
EMAIL_CODE_ACCOUNT_ACTIVE = 'active'
EMAIL_CODE_ACCOUNT_PENDING_EMAIL = 'pending_email'
EMAIL_CODE_ACCOUNT_PENDING_APPROVAL = 'pending_approval'
EMAIL_CODE_ACCOUNT_UNAVAILABLE = 'unavailable'


class EmailCodeSubject:
    """
    The holder of an emailed sign-in code: an email address, known or not.

    ``send_otp`` and ``verify_otp_logic`` key their cache entries on ``pk``; this
    ``pk`` is a keyed HMAC of the normalised address, so a known and an unknown
    address are handled the same way and no address is stored in a cache key.
    """

    def __init__(self, email):
        self.email = normalize_registration_email(email)
        digest = salted_hmac('dlux.auth.registration.email_code', self.email, algorithm='sha256').hexdigest()
        self.pk = f"email-{digest[:40]}"


def email_code_account(email):
    """
    Classify ``email`` for the emailed-code path: ``(state, user, registration)``.

    Only public-registration accounts may use it. Staff, superusers, internal
    accounts, rejected or deactivated users and ambiguous addresses are
    ``unavailable``: they keep password sign-in (and their 2FA).
    """
    User = get_user_model()
    users = list(User._default_manager.filter(email__iexact=normalize_registration_email(email))[:2])
    if not users:
        return EMAIL_CODE_ACCOUNT_NEW, None, None
    if len(users) > 1:
        return EMAIL_CODE_ACCOUNT_UNAVAILABLE, None, None
    user = users[0]
    registration = PublicRegistration.objects.filter(user=user).first()
    if registration is None or user.is_staff or user.is_superuser:
        return EMAIL_CODE_ACCOUNT_UNAVAILABLE, user, registration
    if registration.status == REGISTRATION_STATUS_ACTIVATED:
        state = EMAIL_CODE_ACCOUNT_ACTIVE if user.is_active else EMAIL_CODE_ACCOUNT_UNAVAILABLE
        return state, user, registration
    if registration.status in (REGISTRATION_STATUS_PENDING_EMAIL, REGISTRATION_STATUS_EXPIRED):
        return EMAIL_CODE_ACCOUNT_PENDING_EMAIL, user, registration
    if registration.status == REGISTRATION_STATUS_PENDING_APPROVAL:
        return EMAIL_CODE_ACCOUNT_PENDING_APPROVAL, user, registration
    return EMAIL_CODE_ACCOUNT_UNAVAILABLE, user, registration


def create_email_code_registration(request, email, consent):
    """
    Create the account of a verified email-code sign-up.

    The address is already proven by the code, so the registration starts
    verified with no link token and no usable password. In
    ``auto_login_after_verify`` mode it is activated (sending
    ``public_user_activated(method='email_code')``); otherwise it waits for
    staff approval.
    """
    config = public_registration_config()
    email = normalize_registration_email(email)
    User = get_user_model()
    with transaction.atomic():
        user = User(username=generate_registration_username(email), email=email, is_active=False)
        user.set_unusable_password()
        user._dlux_public_registration = True
        user.save()
        registration, _token = PublicRegistration.create_for_user(
            user=user,
            email=email,
            activation_mode=config['activation_mode'],
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
            ttl_seconds=getattr(settings, 'DLUX_REGISTRATION_TOKEN_TTL_SECONDS', REGISTRATION_TOKEN_TTL_SECONDS),
            consent=consent,
            signup_method=REGISTRATION_METHOD_EMAIL_CODE,
        )
        registration.token_hash = ''
        registration.verified_at = timezone.now()
        update_fields = ['token_hash', 'verified_at', 'updated_at']
        if config['activation_mode'] != REGISTRATION_ACTIVATION_AUTO_LOGIN:
            registration.status = REGISTRATION_STATUS_PENDING_APPROVAL
            update_fields.append('status')
        registration.save(update_fields=update_fields)
        profile = getattr(user, 'profile', None)
        if profile is not None and not profile.email_verified_at:
            profile.email_verified_at = registration.verified_at
            profile.save(update_fields=['email_verified_at'])
        if config['activation_mode'] == REGISTRATION_ACTIVATION_AUTO_LOGIN:
            registration.activate(request=request)
    return registration


def resend_registration_link(request, email):
    """
    Send a fresh verification link to a pending link sign-up for ``email``.

    Returns True when a link was queued. Callers answer the same way whatever
    this returns, so the result never tells a visitor whether an address has a
    pending sign-up.
    """
    registration = PublicRegistration.objects.filter(
        email__iexact=normalize_registration_email(email),
        status=REGISTRATION_STATUS_PENDING_EMAIL,
        signup_method=REGISTRATION_METHOD_LINK,
    ).select_related('user').first()
    if registration is None or registration.user.is_active:
        return False
    token = registration.rotate_token(
        ttl_seconds=getattr(settings, 'DLUX_REGISTRATION_TOKEN_TTL_SECONDS', REGISTRATION_TOKEN_TTL_SECONDS),
    )
    return send_registration_verification_email(request, registration, token)


def email_code_resend_cooldown_seconds():
    """The System Settings resend wait, shared by emailed codes and link resends."""
    try:
        return max(1, int(get_system_config().get('email_code_resend_cooldown_seconds', 60) or 60))
    except (TypeError, ValueError):
        return 60


def _link_resend_key(email):
    return f"dlux:registration:resend:{_hashed_key(normalize_registration_email(email))}"


def claim_link_resend(email):
    """
    Start the resend wait for ``email``; False while one is already running.

    Called for every link sign-up and resend whatever the address, so the wait a
    visitor sees never depends on whether the address has an account.
    """
    seconds = email_code_resend_cooldown_seconds()
    return bool(cache.add(_link_resend_key(email), time.time() + seconds, timeout=seconds))


def link_resend_remaining(email):
    raw_value = cache.get(_link_resend_key(email))
    if not raw_value:
        return 0
    try:
        return max(0, int(float(raw_value) - time.time()))
    except (TypeError, ValueError):
        return email_code_resend_cooldown_seconds()
