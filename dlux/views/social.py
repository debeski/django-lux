"""Google and Apple sign-in views for public users. The protocol is in ``dlux.auth.social``."""

import time

from django.contrib.auth import login
from django.http import Http404, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from ..auth import identity_check, social
from ..auth.account_notices import tell_account
from ..auth.registration import public_registration_config
from ..links import profile_address
from ..notifications import notify
from ..translations import get_strings
from ..utils import log_audit_event
from .registration import _public_auth_context, _safe_next

#: The message each failure shows; anything unlisted shows the generic one.
ERROR_STRINGS = {
    'state': ('social_error_state', 'This sign-in link is no longer valid. Start again.'),
    'expired': ('social_error_state', 'This sign-in link is no longer valid. Start again.'),
    'cancelled': ('social_error_cancelled', 'Sign-in was cancelled.'),
    'unavailable': ('social_error_unavailable', 'This sign-in option is not available right now.'),
    'disabled': ('social_error_unavailable', 'This sign-in option is not available right now.'),
    'relay': ('social_error_unavailable', 'This sign-in option is not available right now.'),
    'worker': ('social_error_unavailable', 'This sign-in option is not available right now.'),
    'config': ('social_error_unavailable', 'This sign-in option is not available right now.'),
    'throttled': ('social_error_throttled', 'Too many sign-in attempts. Try again later.'),
    'no_email': ('social_error_unverified', 'Your account there has no verified email address.'),
    'unverified': ('social_error_unverified', 'Your account there has no verified email address.'),
    'no_account': ('social_error_no_account', 'There is no account for this email address.'),
    'staff': ('social_error_staff', 'This account signs in with its password.'),
    'removed': ('social_error_removed', 'This account was disconnected here.'),
    'taken': ('social_error_taken', 'This account is connected to somebody else here.'),
    'already': ('social_error_already', 'An account of this kind is already connected.'),
    'other_account': ('social_error_other_account', 'That is not an account connected to yours.'),
    'inactive': ('social_error_inactive', 'This account cannot sign in. Contact the administrator.'),
    'ambiguous': ('social_error_inactive', 'This account cannot sign in. Contact the administrator.'),
}


def _provider_or_404(provider):
    if provider not in social.PROVIDERS:
        raise Http404
    return social.PROVIDERS[provider]


def _no_store(response):
    response['Cache-Control'] = 'no-store'
    # Nothing to the provider or any other site. Not 'no-referrer': under it a
    # browser posts these pages' own forms with 'Origin: null', which the CSRF
    # check refuses.
    response['Referrer-Policy'] = 'same-origin'
    return response


def _clear_flow(request):
    request.session.pop(social.FLOW_SESSION_KEY, None)


def _error(request, provider, code, status=400, *, back_to=None):
    """The page that says why. ``back_to`` is the page that sent a signed-in person here, when no flow holds it."""
    context = _public_auth_context(request)
    flow = request.session.get(social.FLOW_SESSION_KEY)
    on_account = request.user.is_authenticated and (back_to is not None or social.flow_purpose(flow) != social.SIGN_IN)
    if on_account and back_to is None:
        back_to = flow.get('next')
    key, default = ERROR_STRINGS.get(code, ('social_error_generic', 'Sign-in did not complete. Start again.'))
    context.update(
        status='error',
        provider=provider,
        error_message=context['DLUX_STRINGS'].get(key, default),
        on_account=on_account,
        back_to=back_to,
    )
    _clear_flow(request)
    return _no_store(render(request, 'registration/social.html', context, status=status))


@require_POST
def social_start_view(request, provider):
    """The provider's button: a POST, so a page elsewhere cannot start a sign-in."""
    _provider_or_404(provider)
    if request.user.is_authenticated:
        return redirect('/')
    if provider not in social.available_providers():
        return _error(request, provider, 'unavailable', status=404)
    if not social.start_allowed(request):
        return _error(request, provider, 'throttled', status=429)
    url = social.begin(request, provider, _safe_next(request, request.POST.get('next', '')))
    # A page, not a redirect: browsers hold the redirect that answers a form post
    # to the form's own CSP form-action, and the provider is another origin.
    context = _public_auth_context(request)
    context.update(status='redirect', provider=provider, provider_url=url)
    return _no_store(render(request, 'registration/social.html', context))


@csrf_exempt
@never_cache
def social_callback_view(request, provider):
    """Where the provider sends the browser back.

    Google answers with a GET. Apple POSTs from its own site, without the session
    cookie, so its answer is held under the state and the browser is sent on to
    the same address with a GET, which carries the cookie. CSRF does not apply to
    that POST: it changes nothing but the held answer, which only the session that
    issued the state can claim.
    """
    _provider_or_404(provider)
    if request.method == 'POST':
        if provider != 'apple':
            return HttpResponseNotAllowed(['GET'])
        state = str(request.POST.get('state') or '')[:256]
        if not state:
            return _error(request, provider, 'state')
        social.hold_apple_post(state, request.POST.get('code'), request.POST.get('user'), request.POST.get('error'))
        return _no_store(redirect(reverse('social_callback', args=[provider]) + '?resume=' + _quote(state), permanent=False))
    if request.method != 'GET':
        return HttpResponseNotAllowed(['GET', 'POST'])

    if provider == 'apple':
        state = str(request.GET.get('resume') or '')[:256]
        held = social.claim_apple_post(state) if state else None
        if held is None:
            return _error(request, provider, 'state')
        code, error, user_json = held['code'], held['error'], held['user']
    else:
        state = request.GET.get('state', '')
        code, error, user_json = request.GET.get('code', ''), request.GET.get('error', ''), ''
    try:
        flow_id = social.accept_callback(request, provider, state=state, code=code, error=error, user_json=user_json)
    except social.SocialSigninError as exc:
        return _error(request, provider, exc.code)
    social.queue_exchange(flow_id)
    return _no_store(redirect('social_continue', provider=provider))


def _quote(value):
    from urllib.parse import quote

    return quote(value, safe='')


def _flow(request, provider):
    flow = request.session.get(social.FLOW_SESSION_KEY)
    if not isinstance(flow, dict) or flow.get('provider') != provider or not flow.get('exchange'):
        return None
    if time.time() - float(flow.get('exchanged_at') or 0) > social.EXCHANGE_SECONDS:
        return None
    return flow if social.flow_is_for(request, flow) else None


def _flow_state(flow):
    if flow.get('claims'):
        return 'ready', ''
    result = social.exchange_result(flow['exchange'])
    if result is None:
        return 'pending', ''
    if result.get('status') == 'ok':
        return 'ready', ''
    return 'error', str(result.get('code') or '')


@require_GET
@never_cache
def social_continue_view(request, provider):
    """"Signing you in": waits for the worker, then posts to finish (by script, or a button)."""
    _provider_or_404(provider)
    flow = _flow(request, provider)
    if flow is None:
        return _error(request, provider, 'state')
    state, code = _flow_state(flow)
    if state == 'error':
        return _error(request, provider, code)
    context = _public_auth_context(request)
    context.update(status=state, provider=provider, on_account=social.flow_purpose(flow) != social.SIGN_IN)
    return _no_store(render(request, 'registration/social.html', context))


@require_GET
@never_cache
def social_status_view(request, provider):
    """Whether the worker has answered: ``pending``, ``ready`` or ``error``. Never the identity."""
    _provider_or_404(provider)
    flow = _flow(request, provider)
    if flow is None:
        return _no_store(JsonResponse({'state': 'error'}))
    state, _code = _flow_state(flow)
    return _no_store(JsonResponse({'state': state}))


def _sign_in(request, user, next_url):
    """Sign ``user`` in, through the second factor when the account has one."""
    from ..auth.trust import enforce_single_active_session
    from .twofa import (
        _resolve_safe_login_redirect,
        _sync_session_device_metadata,
        get_trusted_device_for_login,
        prepare_login_2fa_challenge,
    )

    trusted = None
    profile = getattr(user, 'profile', None)
    if profile is not None and profile.is_2fa_enabled:
        trusted = get_trusted_device_for_login(request, user)
        if not trusted:
            prepare_login_2fa_challenge(request, user, next_url=next_url)
            return redirect('verify_otp_login')
    login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    if trusted:
        _sync_session_device_metadata(request, trusted_device=trusted)
    enforce_single_active_session(request, user)
    return redirect(next_url or _resolve_safe_login_redirect(request))


def provider_label(name):
    return dict(google='Google', apple='Apple')[name]


def _finish_account_flow(request, provider, flow, claims):
    """The end of a provider flow that acts on the signed-in account."""
    strings, user, goes_to = get_strings(), request.user, profile_address('security')
    if social.flow_purpose(flow) == social.CONFIRM:
        if not social.belongs_to(user, provider, claims):
            return _error(request, provider, 'other_account', status=403)
        _clear_flow(request)
        identity_check.mark_confirmed(request)
        message, action = strings.get('identity_confirmed'), 'identity_confirmed'
        goes_to = flow.get('next') or goes_to
    else:
        if code := social.connect(user, provider, claims):
            return _error(request, provider, code, status=403)
        _clear_flow(request)
        log_audit_event(request, 'connected_account_change', 'ACCOUNT_CONNECT', instance=user, model_name='connected account')
        message, action = strings.get('connected_done').format(provider=provider_label(provider)), 'account_connected'
        tell_account(user, 'connected', provider=provider_label(provider), email=claims.get('email') or '-')
    notify.success(message, request=request, action=action, category='security', persist=False)
    return redirect(goes_to)


@require_POST
@never_cache
def social_finish_view(request, provider):
    """Find, link or create the account and sign in. Asks for consent first when a new account needs it."""
    _provider_or_404(provider)
    flow = _flow(request, provider)
    if flow is None:
        return _error(request, provider, 'state')
    if not flow.get('claims'):
        result = social.exchange_result(flow['exchange'], consume=True)
        if result is None:
            return redirect('social_continue', provider=provider)
        if result.get('status') != 'ok':
            return _error(request, provider, str(result.get('code') or ''))
        flow['claims'] = result['claims']
        request.session[social.FLOW_SESSION_KEY] = flow

    if social.flow_purpose(flow) != social.SIGN_IN:
        return _finish_account_flow(request, provider, flow, flow['claims'])

    outcome = social.resolve(
        request, provider, flow['claims'],
        consent_agreed=request.POST.get('consent') == 'on',
        first_name=flow.get('first_name', ''),
        last_name=flow.get('last_name', ''),
    )
    if outcome.kind == 'consent':
        context = _public_auth_context(request)
        config = public_registration_config()
        context.update(
            status='consent',
            provider=provider,
            consent_missing=request.POST.get('consent_step') == '1',
            privacy_policy_url=config.get('privacy_policy_link', ''),
            terms_url=config.get('terms_link', ''),
        )
        return _no_store(render(request, 'registration/social.html', context))
    if outcome.kind == 'error':
        return _error(request, provider, outcome.code, status=403)
    next_url = flow.get('next', '')
    _clear_flow(request)
    if outcome.kind == 'pending':
        context = _public_auth_context(request)
        return _no_store(render(request, 'registration/register_verify.html', {**context, 'status': 'pending_approval'}))
    return _sign_in(request, outcome.user, next_url)
