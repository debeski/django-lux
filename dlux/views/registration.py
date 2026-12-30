import time

from django.contrib.auth import login
from django.contrib.auth.decorators import user_passes_test
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.http import require_POST

from ..system.constants import (
    REGISTRATION_METHOD_EMAIL_CODE,
    REGISTRATION_STATUS_PENDING_APPROVAL,
    REGISTRATION_STATUS_PENDING_EMAIL,
)
from ..forms import PublicRegistrationForm
from ..forms.registration import (
    EmailCodeConsentForm,
    EmailCodeStartForm,
    EmailCodeVerifyForm,
    RegistrationResendForm,
)
from ..models import PublicRegistration
from ..auth import captcha
from ..notifications import notify
from ..second_labels import read_ahead
from ..auth.registration import (
    EMAIL_CODE_ACCOUNT_ACTIVE,
    EMAIL_CODE_ACCOUNT_NEW,
    EMAIL_CODE_ACCOUNT_PENDING_APPROVAL,
    EMAIL_CODE_ACCOUNT_PENDING_EMAIL,
    EMAIL_CODE_ACCOUNT_UNAVAILABLE,
    EmailCodeSubject,
    RegistrationConsentRequired,
    claim_link_resend,
    create_email_code_registration,
    create_inactive_registration_user,
    email_code_account,
    link_resend_remaining,
    normalize_registration_email,
    resend_registration_link,
    existing_registration_email,
    public_registration_available,
    public_registration_config,
    registration_consent,
    registration_throttle_allows,
    send_registration_verification_email,
)
from ..translations import get_current_language_code, get_strings
from .twofa import (
    EMAIL_SIGNIN_INTENT,
    _otp_cooldown_remaining,
    _record_twofa_ip_event,
    _resolve_safe_login_redirect,
    _set_otp_cooldown,
    _sync_session_device_metadata,
    _twofa_ip_limited,
    get_trusted_device_for_login,
    prepare_login_2fa_challenge,
    send_otp,
    verify_otp_logic,
)
from ..utils import get_system_config, log_user_action
from ..utils.config import POLICY_KINDS, policy_text


def _safe_next(request, value):
    """``value`` when it is a page of this site, else ''."""
    host = request.get_host()
    if value and url_has_allowed_host_and_scheme(value, allowed_hosts={host} if host else set(), require_https=request.is_secure()):
        return value
    return ''


def _ensure_public_registration():
    if not public_registration_config().get('enabled'):
        raise Http404


def _public_auth_context(request):
    config = get_system_config()
    languages = config.get('localization', {}).get('languages') or config.get('languages', {})
    allow_lang_override = bool(
        config.get('localization', {}).get(
            'allow_user_language_override',
            config.get('allow_user_language_override', True),
        )
    )

    lang_param = request.GET.get('lang')
    chosen = lang_param if allow_lang_override and lang_param in languages else None
    if chosen:
        request.session['lang'] = chosen

    signed_in = getattr(getattr(request, 'user', None), 'is_authenticated', False)
    current_lang = (
        # A button pressed on this page, or the language of the frame around it: a person's own comes before the browser's.
        chosen
        or (get_current_language_code(request) if signed_in else request.session.get('lang'))
        or config.get('localization', {}).get('default_language')
        or config.get('default_language', 'en')
    )
    default_lang = config.get('localization', {}).get('default_language') or config.get('default_language', 'en')
    if languages and current_lang not in languages:
        current_lang = default_lang if default_lang in languages else 'en'

    login_cfg = config.get('login', {})
    hero = login_cfg.get('hero_message', '')
    if isinstance(hero, dict):
        hero = hero.get(current_lang) or (next(iter(hero.values()), '') if hero else '')
    project_overrides = config.get('localization', {}).get('translations', config.get('translations', None))

    from ..auth.social import available_providers

    return {
        'login_config': login_cfg,
        'login_hero_message': hero,
        'public_auth_language': current_lang,
        'DLUX_STRINGS': get_strings(current_lang, overrides=project_overrides),
        'social_providers': available_providers(),
    }


def policy_view(request, kind):
    """Show a policy pasted in System Settings; 404 when there is none."""
    if kind not in POLICY_KINDS:
        raise Http404
    context = _public_auth_context(request)
    text = policy_text(kind, get_system_config(), context['public_auth_language'])
    if not text:
        raise Http404
    strings = context['DLUX_STRINGS']
    context['policy_title'] = (
        strings.get('terms_link', 'Terms') if kind == 'terms'
        else strings.get('privacy_policy_link', 'Privacy Policy')
    )
    context['policy_text'] = text
    return render(request, 'registration/policy.html', context)


REGISTER_EMAIL_SESSION_KEY = 'dlux_register_email'
EMAIL_CODE_SESSION_KEY = 'dlux_email_code'
EMAIL_CODE_CONSENT_TTL_SECONDS = 10 * 60


def register_view(request):
    _ensure_public_registration()
    reg_config = public_registration_config()
    if reg_config.get('method') == REGISTRATION_METHOD_EMAIL_CODE:
        next_url = _safe_next(request, request.GET.get('next'))
        return redirect(reverse('email_code_start') + (f"?{urlencode({'next': next_url})}" if next_url else ''))
    context = _public_auth_context(request)
    require_consent = bool(reg_config.get('require_consent'))
    captcha_refused = False
    if request.method == 'POST':
        if reg_config.get('honeypot_enabled', True) and request.POST.get('website'):
            return redirect('register_sent')
        form = PublicRegistrationForm(request.POST, require_consent=require_consent)
        if not captcha.check(request, captcha.PURPOSE_REGISTER):
            captcha_refused = True
        elif form.is_valid():
            try:
                consent = registration_consent(form.cleaned_data.get('consent'), config=reg_config)
            except RegistrationConsentRequired:
                form.add_error('consent', context['DLUX_STRINGS'].get('consent_required', "You must agree to continue."))
            else:
                response = _start_link_registration(request, form, consent, context)
                if response is not None:
                    return response
    else:
        form = PublicRegistrationForm(require_consent=require_consent)
    context['form'] = form
    context['registration_require_consent'] = require_consent
    context['privacy_policy_url'] = reg_config.get('privacy_policy_link', '')
    context['terms_url'] = reg_config.get('terms_link', '')
    context['captcha'] = captcha.form_captcha(captcha.PURPOSE_REGISTER, refused=captcha_refused)
    return render(request, 'registration/register.html', context, status=400 if captcha_refused else 200)


def _start_link_registration(request, form, consent, context):
    email = form.cleaned_data['email']
    if not public_registration_available():
        form.add_error(None, context['DLUX_STRINGS'].get(
            'msg_registration_not_configured',
            "Registration email delivery is not configured.",
        ))
        return None
    request.session[REGISTER_EMAIL_SESSION_KEY] = email
    claim_link_resend(email)
    if not registration_throttle_allows(request, email) or existing_registration_email(email):
        return redirect('register_sent')
    registration, token = create_inactive_registration_user(form, request, consent=consent)
    if not send_registration_verification_email(request, registration, token):
        _safe_error_message(request, context['DLUX_STRINGS'].get(
            'msg_verification_email_failed',
            "We could not send the verification email. Please try again later.",
        ))
    return redirect('register_sent')


def _register_sent_context(request, email='', resend_status=''):
    context = _public_auth_context(request)
    email = email or request.session.get(REGISTER_EMAIL_SESSION_KEY, '')
    context.update({
        'resend_email': email,
        'resend_status': resend_status,
        'resend_wait_seconds': link_resend_remaining(email) if email else 0,
        'captcha': captcha.form_captcha(captcha.PURPOSE_REGISTER_RESEND, refused=resend_status == 'captcha'),
    })
    return context


def register_sent_view(request):
    _ensure_public_registration()
    return render(request, 'registration/register_sent.html', _register_sent_context(request))


@require_POST
def register_resend_view(request):
    """Send a link sign-up's verification link again, after the resend wait.

    The page answers the same way for every address: a pending sign-up, an
    existing account, or nothing at all.
    """
    _ensure_public_registration()
    reg_config = public_registration_config()
    form = RegistrationResendForm(request.POST)
    if not form.is_valid():
        return render(request, 'registration/register_sent.html', _register_sent_context(request, resend_status='invalid'), status=400)
    email = form.cleaned_data['email']
    request.session[REGISTER_EMAIL_SESSION_KEY] = email
    if reg_config.get('honeypot_enabled', True) and form.cleaned_data.get('website'):
        return render(request, 'registration/register_sent.html', _register_sent_context(request, email, 'sent'))
    if not captcha.check(request, captcha.PURPOSE_REGISTER_RESEND):
        return render(request, 'registration/register_sent.html', _register_sent_context(request, email, 'captcha'), status=400)
    if not claim_link_resend(email):
        return render(request, 'registration/register_sent.html', _register_sent_context(request, email, 'wait'))
    if public_registration_available() and registration_throttle_allows(request, email):
        resend_registration_link(request, email)
    return render(request, 'registration/register_sent.html', _register_sent_context(request, email, 'sent'))


def register_verify_view(request, token):
    _ensure_public_registration()
    context = _public_auth_context(request)
    token_hash = PublicRegistration.hash_token(token)
    registration = PublicRegistration.objects.filter(
        token_hash=token_hash,
        status=REGISTRATION_STATUS_PENDING_EMAIL,
    ).select_related('user').first()
    if not registration or not registration.token_matches(token):
        return render(request, 'registration/register_verify.html', {**context, 'status': 'invalid'}, status=400)
    if registration.is_expired:
        registration.mark_expired()
        return render(request, 'registration/register_verify.html', {**context, 'status': 'expired'}, status=400)

    in_use = registration.user.is_active
    registration.mark_verified(request=request)
    if in_use:
        # Switched on by an administrator before the mail was read. The way in is the sign-in page.
        return render(request, 'registration/register_verify.html', {**context, 'status': 'in_use'})
    if registration.user.is_active:
        login(request, registration.user, backend='django.contrib.auth.backends.ModelBackend')
        log_user_action(request, 'REGISTER_VERIFY', instance=registration, details={'status': registration.status})
        return render(request, 'registration/register_verify.html', {**context, 'status': 'activated'})

    return render(request, 'registration/register_verify.html', {**context, 'status': 'pending_approval'})


def _ensure_email_code_method():
    reg_config = public_registration_config()
    if not reg_config.get('enabled') or reg_config.get('method') != REGISTRATION_METHOD_EMAIL_CODE:
        raise Http404
    return reg_config


def _send_email_code(request, email):
    """Send a sign-in code to ``email`` when it may use this path.

    Every address gets the same resend wait, sent or not, so neither the page
    nor the wait tells a visitor whether the address has an account.
    """
    subject = EmailCodeSubject(email)
    if _otp_cooldown_remaining(subject, EMAIL_SIGNIN_INTENT):
        return
    state, _user, _registration = email_code_account(email)
    if state == EMAIL_CODE_ACCOUNT_UNAVAILABLE or not registration_throttle_allows(request, email):
        _set_otp_cooldown(subject, EMAIL_SIGNIN_INTENT)
        return
    send_otp(request, subject, intent=EMAIL_SIGNIN_INTENT)


def _email_code_pending(request):
    pending = request.session.get(EMAIL_CODE_SESSION_KEY)
    return pending if isinstance(pending, dict) and pending.get('email') else None


def email_code_start_view(request):
    reg_config = _ensure_email_code_method()
    context = _public_auth_context(request)
    next_url = _safe_next(request, (request.POST if request.method == 'POST' else request.GET).get('next'))
    captcha_refused = False
    if request.method == 'POST':
        form = EmailCodeStartForm(request.POST)
        if form.is_valid() and not (reg_config.get('honeypot_enabled', True) and form.cleaned_data.get('website')) \
                and not captcha.check(request, captcha.PURPOSE_EMAIL_CODE):
            captcha_refused = True
        elif form.is_valid():
            email = form.cleaned_data['email']
            if not public_registration_available():
                form.add_error(None, context['DLUX_STRINGS'].get(
                    'msg_registration_not_configured',
                    "Registration email delivery is not configured.",
                ))
            else:
                if not (reg_config.get('honeypot_enabled', True) and form.cleaned_data.get('website')):
                    _send_email_code(request, email)
                request.session[EMAIL_CODE_SESSION_KEY] = {'email': email, 'next': next_url}
                return redirect('email_code_verify')
    else:
        initial = {'email': (_email_code_pending(request) or {}).get('email', '')}
        form = EmailCodeStartForm(initial=initial)
    context['form'] = form
    context['email_code_next'] = next_url
    context['captcha'] = captcha.form_captcha(captcha.PURPOSE_EMAIL_CODE, refused=captcha_refused)
    return render(request, 'registration/email_code_start.html', context, status=400 if captcha_refused else 200)


def _email_code_verify_context(request, email, form, resend_status=''):
    context = _public_auth_context(request)
    context.update({
        'form': form,
        'email_code_email': email,
        'email_code_next': (_email_code_pending(request) or {}).get('next', ''),
        'resend_status': resend_status,
        'resend_wait_seconds': _otp_cooldown_remaining(EmailCodeSubject(email), EMAIL_SIGNIN_INTENT),
        'captcha': captcha.form_captcha(captcha.PURPOSE_EMAIL_CODE_RESEND, refused=resend_status == 'captcha'),
    })
    return context


def email_code_verify_view(request):
    reg_config = _ensure_email_code_method()
    pending = _email_code_pending(request)
    if pending is None or pending.get('verified_at'):
        return redirect('email_code_start')
    email = pending['email']
    strings = _public_auth_context(request)['DLUX_STRINGS']
    if request.method == 'POST':
        form = EmailCodeVerifyForm(request.POST)
        if _twofa_ip_limited('verify', request, EMAIL_SIGNIN_INTENT):
            form.is_valid()
            form.add_error(None, strings.get('email_code_rate_limited', "Too many tries. Please wait and try again later."))
        elif form.is_valid():
            verified, _error = verify_otp_logic(EmailCodeSubject(email), form.cleaned_data['code'], intent=EMAIL_SIGNIN_INTENT)
            if verified:
                return _complete_email_code(request, email, reg_config)
            _record_twofa_ip_event('verify', request, EMAIL_SIGNIN_INTENT)
            form.add_error('code', strings.get('email_code_invalid', "That code is wrong or has expired. Ask for a new one."))
        else:
            _record_twofa_ip_event('verify', request, EMAIL_SIGNIN_INTENT)
    else:
        form = EmailCodeVerifyForm()
    return render(request, 'registration/email_code_verify.html', _email_code_verify_context(request, email, form))


@require_POST
def email_code_resend_view(request):
    _ensure_email_code_method()
    pending = _email_code_pending(request)
    if pending is None or pending.get('verified_at'):
        return redirect('email_code_start')
    email = pending['email']
    if not captcha.check(request, captcha.PURPOSE_EMAIL_CODE_RESEND):
        return render(
            request,
            'registration/email_code_verify.html',
            _email_code_verify_context(request, email, EmailCodeVerifyForm(), 'captcha'),
            status=400,
        )
    if _otp_cooldown_remaining(EmailCodeSubject(email), EMAIL_SIGNIN_INTENT):
        status = 'wait'
    else:
        _send_email_code(request, email)
        status = 'sent'
    return render(
        request,
        'registration/email_code_verify.html',
        _email_code_verify_context(request, email, EmailCodeVerifyForm(), status),
    )


def _email_code_status(request, status, http_status=200):
    context = _public_auth_context(request)
    context['status'] = status
    return render(request, 'registration/register_verify.html', context, status=http_status)


def _email_code_sign_in(request, user):
    """Sign ``user`` in and return to the page the sign-in started from."""
    next_url = (request.session.pop(EMAIL_CODE_SESSION_KEY, None) or {}).get('next', '')
    from ..auth.trust import enforce_single_active_session

    trusted_device = None
    profile = getattr(user, 'profile', None)
    if profile is not None and profile.is_2fa_enabled:
        trusted_device = get_trusted_device_for_login(request, user)
        if not trusted_device:
            prepare_login_2fa_challenge(request, user, next_url=next_url)
            return redirect('verify_otp_login')
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    if trusted_device:
        _sync_session_device_metadata(request, trusted_device=trusted_device)
    enforce_single_active_session(request, user)
    return redirect(next_url or _resolve_safe_login_redirect(request))


def _finish_email_code_registration(request, registration):
    log_user_action(request, 'REGISTER_VERIFY', instance=registration, details={'status': registration.status})
    if registration.user.is_active:
        return _email_code_sign_in(request, registration.user)
    request.session.pop(EMAIL_CODE_SESSION_KEY, None)
    return _email_code_status(request, 'pending_approval')


def _complete_email_code(request, email, reg_config):
    """The code is right: sign in, finish a pending sign-up, or create the account."""
    state, user, registration = email_code_account(email)
    if state == EMAIL_CODE_ACCOUNT_NEW:
        if reg_config.get('require_consent'):
            request.session[EMAIL_CODE_SESSION_KEY] = {**(_email_code_pending(request) or {}), 'email': email, 'verified_at': time.time()}
            return redirect('email_code_consent')
        registration = create_email_code_registration(request, email, registration_consent(False, config=reg_config))
        return _finish_email_code_registration(request, registration)
    if state == EMAIL_CODE_ACCOUNT_ACTIVE:
        return _email_code_sign_in(request, user)
    if state == EMAIL_CODE_ACCOUNT_PENDING_EMAIL:
        registration.mark_verified(request=request)
        return _finish_email_code_registration(request, registration)
    request.session.pop(EMAIL_CODE_SESSION_KEY, None)
    if state == EMAIL_CODE_ACCOUNT_PENDING_APPROVAL:
        return _email_code_status(request, 'pending_approval')
    return _email_code_status(request, 'email_code_unavailable', http_status=403)


def email_code_consent_view(request):
    reg_config = _ensure_email_code_method()
    pending = _email_code_pending(request)
    verified_at = (pending or {}).get('verified_at')
    if not verified_at or time.time() - float(verified_at) > EMAIL_CODE_CONSENT_TTL_SECONDS:
        request.session.pop(EMAIL_CODE_SESSION_KEY, None)
        return redirect('email_code_start')
    email = normalize_registration_email(pending['email'])
    context = _public_auth_context(request)
    form = EmailCodeConsentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        try:
            consent = registration_consent(form.cleaned_data.get('consent'), config=reg_config)
        except RegistrationConsentRequired:
            form.add_error('consent', context['DLUX_STRINGS'].get('consent_required', "You must agree to continue."))
        else:
            state, _user, _registration = email_code_account(email)
            if state != EMAIL_CODE_ACCOUNT_NEW:
                request.session.pop(EMAIL_CODE_SESSION_KEY, None)
                return redirect('email_code_start')
            registration = create_email_code_registration(request, email, consent)
            return _finish_email_code_registration(request, registration)
    context.update({
        'form': form,
        'email_code_email': email,
        'privacy_policy_url': reg_config.get('privacy_policy_link', ''),
        'terms_url': reg_config.get('terms_link', ''),
    })
    return render(request, 'registration/email_code_consent.html', context)


def _superuser_required(user):
    return getattr(user, 'is_authenticated', False) and getattr(user, 'is_superuser', False)


def _safe_success_message(request, message):
    try:
        notify.success(message, request=request, action='registration_notice', category='registration')
    except Exception:
        pass


def _safe_error_message(request, message):
    try:
        notify.error(message, request=request, action='registration_error', category='registration')
    except Exception:
        pass


@user_passes_test(_superuser_required)
def pending_registrations_view(request):
    registrations = PublicRegistration.objects.filter(
        status=REGISTRATION_STATUS_PENDING_APPROVAL,
    ).select_related('user').order_by('created_at')
    read_ahead(request.user, [registration.user for registration in registrations])
    return render(request, 'registration/pending.html', {'registrations': registrations})


@user_passes_test(_superuser_required)
@require_POST
def approve_registration_view(request, pk):
    registration = get_object_or_404(PublicRegistration, pk=pk, status=REGISTRATION_STATUS_PENDING_APPROVAL)
    registration.approve(request.user, request=request)
    log_user_action(request, 'APPROVE', instance=registration, details={'email': registration.email})
    _safe_success_message(request, "Registration approved.")
    return redirect('pending_registrations')


@user_passes_test(_superuser_required)
@require_POST
def reject_registration_view(request, pk):
    registration = get_object_or_404(PublicRegistration, pk=pk, status=REGISTRATION_STATUS_PENDING_APPROVAL)
    registration.reject(request.user)
    log_user_action(request, 'REJECT', instance=registration, details={'email': registration.email})
    _safe_success_message(request, "Registration rejected.")
    return redirect('pending_registrations')
