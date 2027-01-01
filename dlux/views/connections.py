"""Google and Apple accounts on the profile: connect, disconnect, and confirming that it is you.

The rules are in ``docs/social-signin.md`` (Connected accounts). The provider's
side of it is the sign-in flow (``views.social``), started with another purpose.
"""

from urllib.parse import urlencode

from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from ..auth import identity_check, social
from ..auth.account_notices import tell_account
from ..forms.connections import ConnectedAccountForm
from ..guards import require_current_password
from ..links import profile_address
from ..notifications import notify
from ..translations import get_strings
from ..utils import log_audit_event
from .registration import _public_auth_context
from .social import _error, _no_store, _provider_or_404, provider_label
from .twofa import IDENTITY_INTENT, _otp_cooldown_remaining, check_identity_code, send_identity_code


def connected_accounts_context(user):
    """The profile's list: what is connected, and which providers can still be."""
    links = [
        {'pk': link.pk, 'provider': link.provider, 'name': link.get_provider_display(), 'email': link.email,
         'private_email': link.private_email, 'other_email': not social.is_own_address(user, link.email),
         'created_at': link.created_at, 'last_used_at': link.last_used_at}
        for link in social.connected_accounts(user)
    ]
    taken = {link['provider'] for link in links}
    return {
        'links': links,
        'can_connect': [
            {'provider': name, 'name': provider_label(name)} for name in social.available_providers() if name not in taken
        ],
    }


def _modal(request, context):
    strings = get_strings()
    if 'form' in context:
        key = 'connect_explain' if context['connecting'] else 'disconnect_explain'
        context['explanation'] = strings.get(key).format(provider=context['provider_name'])
    html = render_to_string('dlux/users/connection_modal.html', {'DLUX_STRINGS': strings, **context}, request=request)
    return JsonResponse({'html': html})


def _posted(request):
    # Nothing left to ask is still an answer: an empty post must not read as opening the dialog.
    return request.POST if request.method == 'POST' else None


def _confirm_first(request):
    if identity_check.confirmation_state(request) == identity_check.NEEDED:
        return _modal(request, {'confirm_url': f"{reverse('confirm_identity')}?{urlencode({'next': profile_address('security')})}"})
    return None


@login_required
@never_cache
def connect_account_view(request, provider):
    """The dialog before Google or Apple opens: who is at the browser is settled first."""
    _provider_or_404(provider)
    if provider not in social.available_providers() or social.connected_accounts(request.user).filter(provider=provider).exists():
        raise Http404
    if needed := _confirm_first(request):
        return needed
    form = ConnectedAccountForm(_posted(request), request=request, check_code=check_identity_code)
    context = {'form': form, 'connecting': True, 'provider': provider, 'provider_name': provider_label(provider),
               'action': request.path}
    if request.method == 'POST' and form.is_valid():
        if not social.start_allowed(request):
            form.add_error(None, get_strings().get('social_error_throttled'))
        else:
            request.session['dlux_social_open'] = social.begin(request, provider, purpose=social.CONNECT)
            return JsonResponse({'success': True, 'stored': False, 'redirect_url': reverse('open_account_provider', args=[provider])})
    return _modal(request, context)


@login_required
@require_GET
@never_cache
def open_account_provider_view(request, provider):
    """Hands the browser to the provider, once, for the flow the dialog has just started."""
    _provider_or_404(provider)
    url = request.session.pop('dlux_social_open', '')
    flow = request.session.get(social.FLOW_SESSION_KEY)
    if not url or not isinstance(flow, dict) or flow.get('provider') != provider or not social.flow_is_for(request, flow):
        return redirect(profile_address('security'))
    context = _public_auth_context(request)
    context.update(status='redirect', provider=provider, provider_url=url)
    return _no_store(render(request, 'registration/social.html', context))


@login_required
@never_cache
def disconnect_account_view(request, pk):
    link = get_object_or_404(social.connected_accounts(request.user), pk=pk)
    if needed := _confirm_first(request):
        return needed
    needs_password = not social.has_another_way_in(request.user, without=link)
    form = ConnectedAccountForm(
        _posted(request), request=request, check_code=check_identity_code, new_password=needs_password,
        allow_recent=True)
    if request.method == 'POST' and form.is_valid():
        user, name = request.user, link.get_provider_display()
        # Both or neither: the account never loses its only way in halfway.
        with transaction.atomic():
            social.disconnect([link])
            if needs_password:
                user.set_password(form.cleaned_data['new_password1'])
                # Only the chosen account goes; any other new password ends them all.
                user._dlux_keep_provider_links = True
                user.save(update_fields=['password'])
        if needs_password:
            update_session_auth_hash(request, user)
            log_audit_event(request, 'password_change', 'PASSWORD_CHANGE', instance=user, model_name='password')
        log_audit_event(request, 'connected_account_change', 'ACCOUNT_DISCONNECT', instance=user, model_name='connected account')
        message = get_strings().get('disconnected_done').format(provider=name)
        tell_account(user, 'disconnected', provider=name, email=link.email or '-')
        notify.success(message, request=request, action='account_disconnected', category='security', persist=False)
        return JsonResponse({'success': True, 'refresh_parent': True, 'close_modal': True})
    return _modal(request, {
        'form': form, 'connecting': False, 'provider': link.provider, 'provider_name': link.get_provider_display(),
        'link': link, 'needs_password': needs_password, 'action': request.path,
    })


@login_required
@require_POST
def remove_user_account_view(request, user_pk, pk):
    """A superuser disconnects somebody else's account, with their own password."""
    if not request.user.is_superuser or user_pk == request.user.pk:
        raise PermissionDenied
    if failure := require_current_password(request, allow_recent=True):
        return failure
    target = get_object_or_404(get_user_model(), pk=user_pk)
    link = get_object_or_404(social.connected_accounts(target), pk=pk)
    social.disconnect([link])
    log_audit_event(request, 'connected_account_change', 'ACCOUNT_DISCONNECT', instance=target, model_name='connected account')
    tell_account(target, 'disconnected', provider=link.get_provider_display(), email=link.email or '-')
    message = get_strings().get('disconnected_done').format(provider=link.get_provider_display())
    return JsonResponse({'status': 'success', 'message': message})


# --- confirming that it is you (an account without a password) ---------------

def _next_page(address):
    """The page that sent somebody here to confirm, if it is one of this site's; else ``''``."""
    address = str(address or '')
    return address if address.startswith('/') and url_has_allowed_host_and_scheme(address, allowed_hosts=None) else ''


def _confirm_providers(user):
    mine = set(social.connected_accounts(user).values_list('provider', flat=True))
    return [name for name in social.available_providers() if name in mine]


def _send_code(request, strings):
    """``(sent, seconds until the next one, what to tell the person)``."""
    # A failed send sets the wait too, so only one that was there before is a reason.
    too_soon = _otp_cooldown_remaining(request.user, IDENTITY_INTENT)
    sent, wait = send_identity_code(request)
    if sent:
        text = strings.get('msg_code_sent')
    elif too_soon:
        text = strings.get('2fa_email_resend_wait').format(seconds=wait)
    else:
        text = strings.get('err_unable_send_code')
    return sent, wait, text


@login_required
@never_cache
def confirm_identity_view(request):
    """For an account without a password: an emailed code, or a fresh Google or Apple sign-in.

    ``?next=`` is the page to go on to; without one it is the profile's section Security.
    """
    next_page = _next_page(request.GET.get('next'))
    if identity_check.confirmation_state(request) != identity_check.NEEDED:
        return redirect(next_page or profile_address('security'))
    context = _public_auth_context(request)
    strings, status = context['DLUX_STRINGS'], 200
    if request.method == 'POST':
        if request.POST.get('send'):
            context['code_status'] = _send_code(request, strings)[2]
        elif identity_check.can_email_code(request.user) and check_identity_code(
                request, request.POST.get('code'), second_factor=False):
            identity_check.mark_confirmed(request)
            notify.success(strings.get('identity_confirmed'), request=request, action='identity_confirmed',
                           category='security', persist=False)
            return redirect(next_page or profile_address('security'))
        else:
            context['code_error'], status = strings.get('email_code_invalid'), 400
    context.update(
        can_email_code=identity_check.can_email_code(request.user),
        confirm_email=request.user.email,
        confirm_providers=_confirm_providers(request.user),
        next_page=next_page,
    )
    return _no_store(render(request, 'registration/confirm_identity.html', context, status=status))


@login_required
@require_POST
def confirm_with_provider_view(request, provider):
    _provider_or_404(provider)
    if provider not in _confirm_providers(request.user):
        raise Http404
    next_page = _next_page(request.POST.get('next'))
    if not social.start_allowed(request):
        return _error(request, provider, 'throttled', status=429, back_to=next_page)
    url = social.begin(request, provider, next_url=next_page, purpose=social.CONFIRM)
    context = _public_auth_context(request)
    context.update(status='redirect', provider=provider, provider_url=url)
    return _no_store(render(request, 'registration/social.html', context))


@login_required
@require_POST
def send_identity_code_view(request):
    """Email the code that the connect and disconnect dialogs ask for."""
    if not identity_check.second_factor_on(request.user) or not request.user.profile.is_email_2fa_enabled:
        raise Http404
    sent, wait, text = _send_code(request, get_strings())
    return JsonResponse({
        'status': 'success' if sent else 'error', 'message': text, 'cooldown_seconds': wait,
    }, status=200 if sent else 400)
