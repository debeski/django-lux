"""The site's side of an app signing in: the approval page, the token and what an app asks first.

Rules in ``docs/client-apps.md``, mechanism in ``dlux.auth.client_apps``.
"""

import time

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_deny
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..auth import approval_session, client_apps, identity_check, link_codes, linked_devices
from ..auth.account_notices import strings_for, tell_account
from ..auth.app_abilities import in_words
from ..auth.app_requests import refusal, site_address
from ..auth.password_reset import reset_email_system_name
from ..auth.return_addresses import on_this_computer, return_url
from ..client_api import abilities, client_api, known
from ..forms.connections import ConnectedAccountForm
from ..translations import get_current_language_code, get_strings
from ..utils import get_system_config, log_audit_event
from ..utils.ratelimit import count_public_form_post
from .registration import _public_auth_context
from .social import _no_store
from .twofa import check_identity_code, qr_picture

# What an app asked for when it opened a site that has not linked it: the Links window fills its form with it.
APP_TO_LINK_KEY, APP_TO_LINK_SECONDS = 'dlux_app_to_link', 600
# The question before a QR code was answered here: a two-factor code works only once, a new QR code may be needed.
LINK_CODE_KEY = 'dlux_link_code_confirmed'


def _identity_question(request, decision='allow'):
    """Who is at the browser? An open session is not enough to let an app in for months.

    ``(form, elsewhere)``: the form that asks for the password and the second factor, or
    ``None``; ``elsewhere`` when an account without a password confirms on its own page first.
    """
    if identity_check.just_signed_in(request):
        return None, False
    if identity_check.confirmation_state(request) == identity_check.NEEDED:
        return None, True
    asked = request.POST if request.POST.get('decision') == decision else None
    form = ConnectedAccountForm(asked, request=request, check_code=check_identity_code, allow_recent=True)
    if asked is not None and form.fields.keys() - asked.keys():
        # The page did not ask yet when it was shown: a question, not a mistake.
        asked, form = None, ConnectedAccountForm(request=request, check_code=check_identity_code, allow_recent=True)
    # Checking the form can take the password field out of it.
    errors = form.errors
    for name, field in form.fields.items():
        wrong = asked is not None and errors.get(name)
        field.widget.attrs['class'] = f"login-input{' is-invalid' if wrong else ''}"
    return form, False


def _status_of(form):
    """400 is for an answer that was wrong, not for a question the page asks for the first time."""
    return 400 if form is not None and form.is_bound else 200


def _page(request, status, *, http_status=200, **values):
    context = _public_auth_context(request)
    # The picker's links would drop the app's request from the address. The welcome of a first sign-in
    # waits for a page of the site.
    context.update(language_picker_enabled=False, DLUX_SHOW_INITIAL_USER_SETUP=False, status=status, **values)
    return _no_store(render(request, 'registration/client_app.html', context, status=http_status))


def _answered(request, status, app, uri, **values):
    """The page with the way back to the app. A session that was only for this is over."""
    response = _page(request, status, app=app, return_url=return_url(uri, **values, iss=site_address(request)))
    approval_session.end(request)
    return response


def _what_it_may(request, app):
    """What the person reads before the answer: ``(the names on the page, values for it)``."""
    listed, s = known(app.abilities), get_strings()
    mine = [ability for ability in listed if ability.allowed_to(request.user)]
    names = {ability.full_name for ability in listed}
    return names, {
        'app': app, 'listed': ' '.join(sorted(names)), 'abilities': in_words(mine, s), 'more_later': len(mine) < len(listed),
        'not_checked': s.get('client_not_checked').format(app=app.name),
        'stays': s.get('client_stays').format(days=app.idle_days),
    }


def _has_read(request, names):
    """The app was given more since the page was shown: the person has not seen that."""
    return names <= set(request.POST.get('listed', '').split())


def _log_approval(request, app, grant, **details):
    log_audit_event(request, 'client_app_change', 'APP_APPROVE', instance=request.user, model_name='app signin',
                    # The number keeps two approvals apart in the log.
                    details={'app': app.name, 'approval': grant.pk, **details})


def _cannot(request, error):
    """The app's request cannot be answered. A superuser may link an unknown app from here."""
    may_link = error.code == 'not_linked' and request.user.is_superuser
    if may_link and request.POST.get('decision') == 'link':
        request.session[APP_TO_LINK_KEY] = {'app_id': error.app_id, 'asked': list(error.asked), 'at': time.time()}
        return redirect(f"{reverse('options_view')}#dlux-links-add")
    back = ''
    if error.return_uri:
        back = return_url(error.return_uri, error=error.code, state=error.state, iss=site_address(request))
    response = _page(request, 'error', http_status=403 if error.code in ('not_linked', 'app_off') else 400,
                     error_code=error.code, return_url=back, app_id=error.app_id, may_link=may_link,
                     here=request.get_full_path())
    if not may_link:
        approval_session.end(request)
    return response


@xframe_options_deny
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def client_authorize_view(request):
    """The page an app opens: who asks, for what, and the person's answer.

    It ends with a link, not a redirect: ``form-action 'self'`` stops a redirect to
    an app right after a form post. The request stays in the address, so both steps
    check the same one.
    """
    here = request.get_full_path()
    if not request.user.is_authenticated:
        approval_session.begin(request)
        return redirect_to_login(here)
    if request.POST.get('decision') == 'other':
        logout(request)
        return redirect(here)
    try:
        asked = client_apps.read_sign_in_request(request.GET)
    except client_apps.ClientRequestError as error:
        return _cannot(request, error)
    app = asked.app
    if request.method == 'POST' and request.POST.get('decision') != 'allow':
        return _answered(request, 'denied', app, asked.redirect_uri, error='access_denied', state=asked.state)
    names, about = _what_it_may(request, app)
    if request.method == 'POST' and not _has_read(request, names):
        return redirect(here)
    form, elsewhere = _identity_question(request)
    allowed = request.method == 'POST' and not elsewhere and (form is None or form.is_valid())
    if not allowed:
        return _page(
            request, 'ask', http_status=_status_of(form), here=here, form=form, **about,
            confirm_url=f"{reverse('confirm_identity')}?{urlencode({'next': here})}" if elsewhere else '',
        )
    try:
        grant, code = client_apps.issue_code(request.user, asked)
    except client_apps.ClientRequestError:
        # The account changed under this request: whoever is still signed in is asked again.
        return redirect(here)
    _log_approval(request, app, grant)
    return _answered(request, 'allowed', app, asked.redirect_uri, code=code, state=asked.state)


# ── A device of one's own, by QR code ────────────────────────────────────────

def may_link_device(user):
    """With no app linked there is nothing to scan with. A superuser can link the app in passing."""
    from ..models import ClientApp

    return user.is_superuser or ClientApp.objects.filter(is_active=True).exists()


def _code_page(request, state, *, http_status=200, **values):
    context = _public_auth_context(request)
    context.update(language_picker_enabled=False, DLUX_SHOW_INITIAL_USER_SETUP=False, state=state, **values)
    return _no_store(render(request, 'registration/link_device.html', context, status=http_status))


def _address_page(request):
    """No code: over plain http everybody on the network could read what the app sends for it.

    The picture holds the site's address only, and the app goes on in the phone's browser.
    """
    s, address = get_strings(), site_address(request)
    if on_this_computer(request.get_host()):
        return _code_page(request, 'elsewhere', about=s.get('link_device_elsewhere').format(address=address))
    return _code_page(
        request, 'address', picture=qr_picture(request.build_absolute_uri(reverse('client_link'))),
        about=s.get('link_device_address_body').format(address=address))


@login_required
@xframe_options_deny
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def link_device_view(request):
    """Shows a code for an app to scan. Opening the page makes none: that takes the button, and the
    question the approval page asks too."""
    if not may_link_device(request.user):
        raise PermissionDenied
    here = reverse('link_device')
    if not settings.DEBUG and (not request.is_secure() or on_this_computer(request.get_host())):
        return _address_page(request)
    form, elsewhere = None, False
    if not identity_check.recently_confirmed(request, LINK_CODE_KEY):
        form, elsewhere = _identity_question(request, 'show')
    if request.method != 'POST' or elsewhere or (form is not None and not form.is_valid()):
        return _code_page(
            request, 'start', http_status=_status_of(form), here=here, form=form,
            who=get_strings().get('link_device_start').format(user=request.user.get_username()),
            confirm_url=f"{reverse('confirm_identity')}?{urlencode({'next': here})}" if elsewhere else '')
    try:
        grant, secret = link_codes.make(request.user)
    except client_apps.ClientRequestError:
        return redirect(here)
    if form is not None and form.fields:
        # Ten minutes from the answer. Another code makes them no longer.
        request.session[LINK_CODE_KEY] = {'user': request.user.pk, 'at': time.time()}
    return _code_page(
        request, 'code', seconds=link_codes.OPEN_SECONDS, every=link_codes.ASK_SECONDS,
        picture=qr_picture(request.build_absolute_uri(f"{reverse('client_link')}#link={secret}")),
        by_hand=get_strings().get('link_device_by_hand').format(address=site_address(request)),
        answer_url=reverse('link_device_answer', args=[link_codes.handle_of(request, grant)]))


@login_required
@xframe_options_deny
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def link_device_answer_view(request, handle):
    """The person's answer after an app has scanned the code. The waiting page asks here for the state."""
    state, grant = link_codes.find(request, handle)
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'state': state})
    decision = request.POST.get('decision')
    if state in (link_codes.OPEN, link_codes.ASKS) and decision == 'deny':
        link_codes.refuse(grant)
        return _code_page(request, 'refused')
    if state != link_codes.ASKS:
        return _code_page(request, state, http_status=410 if state == link_codes.OVER else 200, here=request.path)
    names, about = _what_it_may(request, grant.app)
    wrong = False
    if decision == 'allow' and _has_read(request, names):
        try:
            wrong = int(request.POST.get('number') or 0) != link_codes.number_of(grant)
        except ValueError:
            wrong = True
        if not wrong:
            if not link_codes.allow(grant):
                return _code_page(request, link_codes.OVER, http_status=410)
            _log_approval(request, grant.app, grant, qr=True)
            return _code_page(request, link_codes.ALLOWED)
    return _page(request, 'ask', http_status=400 if wrong else 200, here=request.path, by_code=True, wrong_number=wrong, **about)


@csrf_exempt
@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def client_link_view(request):
    """An app sends the code it scanned. A phone's own camera opens this address too, and reads what to do."""
    if request.method != 'POST':
        return _code_page(request, 'camera')
    try:
        grant, code = link_codes.scan(request.POST)
    except client_apps.ClientRequestError as error:
        if error.code in ('app_not_linked', 'app_off'):
            return refusal(error.code, 403, 'client_error_app_off' if error.code == 'app_off' else 'client_error_not_linked')
        result = count_public_form_post(request, 'client_link', per_address=20, total=None, window=300)
        if not result.allowed:
            return refusal('slow_down', 429, 'client_error_slow_down', headers={'Retry-After': str(result.retry_after)})
        return refusal(error.code, 400, 'client_error_link_code' if error.code == 'invalid_grant' else 'client_error_code')
    response = JsonResponse({
        'code': code, 'number': str(link_codes.number_of(grant)),
        'expires_in': max(0, int((grant.expires_at - timezone.now()).total_seconds())), 'interval': link_codes.ASK_SECONDS,
        'site_name': reset_email_system_name(), 'username': grant.user.get_username(), 'full_name': grant.user.get_full_name(),
    })
    response['Cache-Control'] = 'no-store'
    return response


# ── What an app asks ─────────────────────────────────────────────────────────

def _abilities_of(app, user):
    """What works for this person now: given to the app, and the person may do it."""
    return [ability.full_name for ability in known(app.abilities) if ability.allowed_to(user)]


@csrf_exempt
@never_cache
@require_POST
def client_token_view(request):
    """An app exchanges its one-time code for a token."""
    client_id = str(request.POST.get('client_id') or '')
    try:
        device, raw = client_apps.exchange_code(request.POST)
    except client_apps.ClientRequestError as error:
        if error.code == 'authorization_pending':
            return refusal(error.code, 400, 'client_error_pending')
        # Only wrong tries count, per address and app: nobody can lock an app out for others.
        bucket = f'client_code.{linked_devices.digest(client_id)[:16]}'
        result = count_public_form_post(request, bucket, per_address=20, total=None, window=300)
        if not result.allowed:
            return refusal('slow_down', 429, 'client_error_slow_down', headers={'Retry-After': str(result.retry_after)})
        return refusal(error.code, 400, 'client_error_code')
    tell_account(device.user, 'app_connected', strings=strings_for(device.user), app=device.app.name, device=device.name)
    answer = {'access_token': raw, 'token_type': 'Bearer'}
    if given := _abilities_of(device.app, device.user):
        answer['scope'] = ' '.join(given)
    response = JsonResponse(answer)
    response['Cache-Control'] = 'no-store'
    return response


@csrf_exempt
@never_cache
@require_POST
def client_revoke_view(request):
    """An app signs out by itself: its token ends. The answer never says whether there was one."""
    from ..models import LinkedDevice

    raw = str(request.POST.get('token') or '')
    device = LinkedDevice.objects.select_related('app', 'user').filter(token_hash=linked_devices.digest(raw)).first()
    if raw and device is not None:
        details = {'app': device.app.name, 'device': device.name, 'reason': 'app'}
        user = device.user
        linked_devices.forget(device)
        log_audit_event(request, 'client_app_change', 'APP_SIGN_OUT', instance=user,
                        model_name='app signin', details=details)
    return JsonResponse({})


@client_api(needs=client_api.SIGNED_IN)
@never_cache
@require_GET
def client_account_view(request):
    """Who is signed in, on which device, and what works for this person now."""
    user, client = request.user, getattr(request, 'dlux_client', None)
    device = client.device if client else None
    if client:
        # A request a moment ago may have moved the end.
        device.refresh_from_db(fields=['expires_at'])
    return JsonResponse({
        'link_id': str(device.link_id) if device else None,
        'user_id': linked_devices.person_id(user),
        'username': user.get_username(),
        'full_name': user.get_full_name(),
        'language': get_current_language_code(request),
        'site_name': reset_email_system_name(),
        'abilities': _abilities_of(client.app, user) if client else
        [name for name, ability in abilities().items() if ability.allowed_to(user)],
        'expires_at': device.expires_at.replace(microsecond=0) if device else None,
        'device': {name: getattr(device, name) for name in ('name', 'model', 'system', 'app_version')} if device else None,
    })


@client_api(needs=client_api.SIGNED_IN)
@never_cache
@require_POST
def client_device_view(request):
    """The app was updated, or the device was: what the lists show about it."""
    client = getattr(request, 'dlux_client', None)
    if client is None:
        raise PermissionDenied
    device = client.device
    for field, name, length in (('model', 'device_model', 80), ('system', 'device_system', 80), ('app_version', 'app_version', 40)):
        if name in request.POST:
            setattr(device, field, linked_devices.clean_text(request.POST[name], length))
    device.save(update_fields=['model', 'system', 'app_version'])
    return JsonResponse({})
