"""The site's side of an app signing in: the approval page and the token endpoints.

Rules in ``docs/client-apps.md``, mechanism in ``dlux.auth.client_apps``.
"""

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_deny
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..auth import client_apps, identity_check
from ..auth.account_notices import tell_account
from ..auth.app_permissions import permissions_in_words
from ..auth.return_addresses import return_url
from ..client_api import client_api
from ..forms.connections import ConnectedAccountForm
from ..utils import log_audit_event
from ..utils.ratelimit import count_public_form_post
from .registration import _public_auth_context
from .social import _no_store
from .twofa import check_identity_code


def _permission_labels(user, listed, strings):
    """What the app was given and this person has, in words; and does the list hold more than that?"""
    mine = [perm for perm in listed if user.has_perm(f'{perm.content_type.app_label}.{perm.codename}')]
    return permissions_in_words(mine, strings), len(mine) < len(listed)


def _identity_question(request):
    """Who is at the browser? An open session is not enough to let an app in for months.

    ``(form, elsewhere)``: the form that asks for the password and the second factor, or
    ``None``; ``elsewhere`` when an account without a password confirms on its own page first.
    """
    if identity_check.just_signed_in(request):
        return None, False
    if identity_check.confirmation_state(request) == identity_check.NEEDED:
        return None, True
    asked = request.POST if request.POST.get('decision') == 'allow' else None
    form = ConnectedAccountForm(asked, request=request, check_code=check_identity_code, allow_recent=True)
    # Checking the form can take the password field out of it.
    errors = form.errors
    for name, field in form.fields.items():
        wrong = asked is not None and errors.get(name)
        field.widget.attrs['class'] = f"login-input{' is-invalid' if wrong else ''}"
    return form, False


def _page(request, status, *, http_status=200, **values):
    context = _public_auth_context(request)
    # The picker's links would drop the app's request from the address.
    context.update(language_picker_enabled=False, status=status, **values)
    return _no_store(render(request, 'registration/client_app.html', context, status=http_status))


@xframe_options_deny
@never_cache
@login_required
@require_http_methods(['GET', 'POST'])
def client_authorize_view(request):
    """The page an app opens: who asks, for what, and the person's answer.

    It ends with a link, not a redirect: ``form-action 'self'`` stops a redirect to
    an app right after a form post. The request stays in the address, so both steps
    check the same one.
    """
    try:
        asked = client_apps.read_sign_in_request(request.GET)
    except client_apps.ClientRequestError as error:
        back = ''
        if error.return_uri:
            back = return_url(error.return_uri, error=error.code, state=error.state)
        return _page(request, 'error', http_status=400, error_code=error.code, return_url=back)
    if request.method == 'POST' and request.POST.get('decision') != 'allow':
        back = return_url(asked.redirect_uri, error='access_denied', state=asked.state)
        return _page(request, 'denied', app=asked.app, return_url=back)
    listed = list(asked.app.permissions.select_related('content_type'))
    if request.method == 'POST' and not {str(perm.pk) for perm in listed} <= set(request.POST.get('listed', '').split(',')):
        # The app was given more since the page was shown: the person has not seen that.
        return redirect(request.get_full_path())
    form, elsewhere = _identity_question(request)
    allowed = request.method == 'POST' and not elsewhere and (form is None or form.is_valid())
    if not allowed:
        strings = _public_auth_context(request)['DLUX_STRINGS']
        permissions, more_later = _permission_labels(request.user, listed, strings)
        here = request.get_full_path()
        return _page(
            request, 'ask', http_status=400 if request.method == 'POST' else 200,
            app=asked.app, listed=','.join(str(perm.pk) for perm in listed), can_write=asked.access == client_apps.WRITE, permissions=permissions,
            more_later=more_later, token_days=asked.app.token_days, here=here, form=form,
            confirm_url=f"{reverse('confirm_identity')}?{urlencode({'next': here})}" if elsewhere else '',
        )
    try:
        grant, code = client_apps.issue_code(request.user, asked)
    except client_apps.ClientRequestError:
        # The account changed under this request: whoever is still signed in is asked again.
        return redirect(request.get_full_path())
    log_audit_event(request, 'client_app_change', 'APP_APPROVE', instance=request.user, model_name='app signin',
                    # The number keeps two approvals apart in the log.
                    details={'app': asked.app.name, 'access': asked.access, 'approval': grant.pk})
    return _page(request, 'allowed', app=asked.app,
                 return_url=return_url(asked.redirect_uri, code=code, state=asked.state))


@csrf_exempt
@never_cache
@require_POST
def client_token_view(request):
    """An app exchanges its one-time code for a token."""
    client_id = str(request.POST.get('client_id') or '')
    try:
        token, raw = client_apps.exchange_code(request.POST)
    except client_apps.ClientRequestError as error:
        # Only wrong tries count, per address and app: nobody can lock an app out for others.
        bucket = f'client_code.{client_apps.digest(client_id)[:16]}'
        result = count_public_form_post(request, bucket, per_address=20, total=None, window=300)
        if not result.allowed:
            return client_apps.refusal('slow_down', 429, 'client_error_slow_down',
                                       headers={'Retry-After': str(result.retry_after)})
        return client_apps.refusal(error.code, 400, 'client_error_code')
    tell_account(token.user, 'app_connected', app=token.app.name)
    response = JsonResponse({
        'access_token': raw,
        'token_type': 'Bearer',
        'expires_in': token.app.token_days * 86400,
        'scope': token.access,
    })
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@never_cache
@require_POST
def client_revoke_view(request):
    """An app signs out: its own token ends. The answer never says whether there was one."""
    token = client_apps.find_token(str(request.POST.get('token') or ''))
    if token is not None:
        user, details = token.user, {'app': token.app.name, 'sign_in': token.key_prefix}
        token.delete()
        log_audit_event(request, 'client_app_change', 'APP_SIGN_OUT', instance=user,
                        model_name='app signin', details=details)
    return JsonResponse({})


@client_api
@login_required
@never_cache
@require_GET
def client_account_view(request):
    """Who is signed in, and what this sign-in may do."""
    user = request.user
    client = getattr(request, 'dlux_client', None)
    return JsonResponse({
        'username': user.get_username(),
        'full_name': user.get_full_name(),
        'permissions': sorted(user.get_all_permissions()),
        'access': client.token.access if client else client_apps.WRITE,
        'expires_at': client.token.expires_at.isoformat() if client else None,
    })
