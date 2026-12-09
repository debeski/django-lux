import hashlib
import logging
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from ..system.constants import REGISTRATION_ACTIVATION_AUTO_LOGIN
from ..models import PublicRegistration
from ..utils.config import policy_link
from ..utils import build_config_groups, get_client_ip, get_email_service_status, get_system_config, queue_dlux_mail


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
    email_status = get_email_service_status()
    return bool(config['enabled'] and email_status.get('available'))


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
    if not queue_dlux_mail(subject, text_body, [registration.email]):
        logger.warning("Public registration verification email failed for registration id %s", registration.pk)
        return False
    return True
