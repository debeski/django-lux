from urllib.parse import urlencode

from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.hashers import check_password
from django.http import JsonResponse
from django.shortcuts import redirect, resolve_url
from django.urls import reverse

from .notifications import notify
from .translations import get_strings


def check_own_password(request, raw_password, user=None):
    """``user.check_password()`` for the signed-in user that keeps them signed in.

    A correct password whose hasher has since raised its work factor (Django
    6.1.3 moved PBKDF2 from 1.2M to 1.5M iterations) is re-hashed and saved by
    ``check_password``. That changes the session auth hash, so this session was
    signed out on its next request. When the check re-hashed the request's own
    user, refresh the session the way Django's password change views do.
    """
    user = user if user is not None else request.user
    before = user.password
    matched = user.check_password(raw_password)
    keep_session_after_rehash(request, user, before)
    return matched


def keep_session_after_rehash(request, user, previous_hash):
    """Refresh this session's auth hash when ``user`` is its user and the stored
    hash changed since ``previous_hash`` (a re-hash during a password check)."""
    if request is None or user is None or user.password == previous_hash:
        return
    session_user = getattr(request, 'user', None)
    if getattr(session_user, 'pk', None) is not None and session_user.pk == user.pk:
        update_session_auth_hash(request, user)


_REFUSALS = {
    'current_password_required': 'Please enter your current password.',
    'current_password_incorrect': 'Current password is incorrect.',
    'identity_too_many_tries': 'Too many wrong passwords. Wait 15 minutes, or sign out and sign in again with your password.',
}


def own_password_refusal(request, raw_password, user=None, *, allow_recent=False, rehash=True):
    """Why the typed password of the signed-in person is not accepted: a text key, or ``''``.

    Every question for it ends here. Wrong tries are counted and logged; a right one is
    remembered in the session for ten minutes (``dlux.auth.typed_password``), and with
    ``allow_recent`` nothing has to be typed in that time. ``rehash=False`` leaves the
    stored password as it is.
    """
    from .auth import typed_password

    user = user if user is not None else request.user
    here = request is not None and getattr(getattr(request, 'user', None), 'pk', None) == user.pk
    if not raw_password:
        recent = allow_recent and here and typed_password.typed_lately(request)
        return '' if recent else 'current_password_required'
    if not (attempt := typed_password.may_try(user)):
        return 'identity_too_many_tries'
    if check_own_password(request, raw_password, user) if rehash else check_password(raw_password, user.password):
        if here:
            typed_password.mark_typed(request, user)
        else:
            typed_password.was_right(user)
        return ''
    try:
        from .utils import log_audit_event

        # The number keeps quick tries apart: the log drops an equal entry within two seconds.
        log_audit_event(request, 'permission_denied', 'PERMISSION_DENIED', instance=user, model_name='password',
                        details={'attempt': attempt})
    except Exception:
        pass
    return 'current_password_incorrect'


def own_password_message(refusal):
    return get_strings().get(refusal, _REFUSALS[refusal])


def require_current_password(request, redirect_name='user_profile', field_name='current_password',
                             allow_confirmed=False, allow_recent=False):
    """
    Enforce current-password confirmation for a POST action.

    ``redirect_name`` is the page a refused plain form post goes to, by URL name or address;
    confirming another way (below) leads there too.

    ``allow_recent`` lets a script's request through without a password when the person
    typed it in this session within the last ten minutes. Leave it out for an action that
    gives lasting access or cannot be undone. The page still asks "are you sure"
    (``dluxConfirmPassword`` with ``allowRecent``); a plain form post has skipped that, so
    it always needs the password.

    ``allow_confirmed`` lets an account that has no password through once it has
    confirmed itself another way (``dlux.auth.identity_check``). It is for a
    person's own sign-in settings, never for administration.

    Usage:
        if failure_response := require_current_password(request):
            return failure_response
    """
    current_password = str(request.POST.get(field_name) or '')
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    s = get_strings()

    if allow_confirmed and not request.user.has_usable_password():
        from .auth.identity_check import recently_confirmed

        if recently_confirmed(request):
            return None
        message = s.get('identity_confirm_needed', 'Confirm that it is you first.')
        confirm_url = f"{reverse('confirm_identity')}?{urlencode({'next': resolve_url(redirect_name)})}"
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': message, 'confirm_url': confirm_url}, status=400)
        return redirect(confirm_url)

    refusal = own_password_refusal(request, current_password, allow_recent=allow_recent and is_ajax)
    if not refusal:
        return None
    message = own_password_message(refusal)
    if is_ajax:
        return JsonResponse({'status': 'error', 'message': message}, status=400)
    notify.error(message, request=request, action=refusal, category='security', metadata={'message_key': refusal})
    return redirect(redirect_name)
