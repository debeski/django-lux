"""Apps that sign in to the site for a person, through the person's own browser.

OAuth 2.0 authorization code with PKCE, for apps that cannot keep a secret: the
app opens ``client_authorize`` in the browser, the person signs in as always and
approves, the app exchanges the one-time code at ``client_token``. The rules are in
``docs/client-apps.md``.

``DluxMiddleware`` hands every request with one of our tokens to ``open_request()``.
Such a request has no session, reaches only views marked with ``client_api`` and
runs as the person limited to what the app was given (``limited_user()``).
"""

import base64
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.base import SessionBase
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models.functions import SHA256
from django.http import JsonResponse
from django.shortcuts import resolve_url
from django.urls import NoReverseMatch, Resolver404, resolve, reverse
from django.utils import timezone

from ..client_api import client_access
from .return_addresses import redirect_uri_allowed

logger = logging.getLogger('dlux')

TOKEN_PREFIX = 'dluxt_'
CODE_SECONDS = 300
# A spent code is remembered this long, so a second use of it still ends the sign-in.
SPENT_CODE_SECONDS = 86400
LAST_USED_EVERY = timedelta(minutes=5)
# One person rarely has more devices than this with one app; the oldest sign-in goes.
TOKENS_PER_APP = 20

READ, WRITE = 'read', 'write'
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})
_CHALLENGE = re.compile(r'^[A-Za-z0-9_-]{43}$')
_VERIFIER = re.compile(r'^[A-Za-z0-9._~-]{43,128}$')


def digest(value):
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()


def _password_is_the_same(row):
    """Is the password of ``row.user`` still the one of the approval, however it was changed?

    ``dlux.signals`` ends the sign-ins when an account is saved with a new password. This
    also sees one written to the database, or changed while an older release ran.
    """
    return hmac.compare_digest(row.password_mark, digest(row.user.password))


# ── Approval and exchange ────────────────────────────────────────────────────

class ClientRequestError(Exception):
    """An OAuth error code. ``return_uri`` is set once it is known to be the app's own."""

    def __init__(self, code, return_uri='', state=''):
        super().__init__(code)
        self.code, self.return_uri, self.state = code, return_uri, state


@dataclass(frozen=True)
class SignInRequest:
    app: object
    redirect_uri: str
    code_challenge: str
    access: str
    state: str


def read_sign_in_request(params):
    """What the app asked for in the address it opened, checked. Raises ``ClientRequestError``."""
    from ..models import ClientApp

    client_id = str(params.get('client_id') or '')[:64]
    app = ClientApp.objects.filter(client_id=client_id, is_active=True).first() if client_id else None
    if app is None:
        raise ClientRequestError('invalid_client')
    uri = params.get('redirect_uri') or ''
    if not redirect_uri_allowed(app, uri):
        # Never a link to an address that is not the app's.
        raise ClientRequestError('invalid_redirect_uri')
    state = str(params.get('state') or '')
    if params.get('response_type') != 'code':
        raise ClientRequestError('unsupported_response_type', uri, state)
    challenge = str(params.get('code_challenge') or '')
    if params.get('code_challenge_method') != 'S256' or not _CHALLENGE.match(challenge):
        raise ClientRequestError('invalid_request', uri, state)
    access = str(params.get('scope') or READ)
    if access not in (READ, WRITE) or (access == WRITE and app.access != WRITE):
        raise ClientRequestError('invalid_scope', uri, state)
    return SignInRequest(app, uri, challenge, access, state)


def _still_the_same_account(user):
    """Locks the account and compares it with ``user``, as this request read it.

    A new password, a switched-off account and a promotion end every code of the person.
    One of them saved while the person was approving waits for this lock, and then finds
    the new code; saved before it, it shows here. ``no_key``: an exchange that inserts a
    token for the account does not wait for this lock, and so cannot deadlock with it.
    """
    account = get_user_model()._base_manager.select_for_update(no_key=True).filter(pk=user.pk).first()
    return account is not None and all(
        getattr(account, name) == getattr(user, name) for name in ('password', 'is_active', 'is_staff', 'is_superuser'))


def issue_code(user, asked):
    """The person approved: ``(ClientGrant, code)``, a one-time code good for five minutes.

    Raises ``ClientRequestError`` if the account is not what it was when the request began.
    """
    from ..models import ClientGrant

    now = timezone.now()
    code = secrets.token_urlsafe(32)
    with transaction.atomic():
        if not _still_the_same_account(user):
            raise ClientRequestError('account_changed')
        ClientGrant.objects.filter(expires_at__lt=now - timedelta(seconds=SPENT_CODE_SECONDS)).delete()
        ClientGrant.objects.filter(user=user, app=asked.app, used_at=None).delete()
        grant = ClientGrant.objects.create(
            app=asked.app, user=user, code_hash=digest(code), code_challenge=asked.code_challenge,
            redirect_uri=asked.redirect_uri, access=asked.access, password_mark=digest(user.password),
            expires_at=now + timedelta(seconds=CODE_SECONDS),
        )
    return grant, code


def _proves(verifier, challenge):
    if not _VERIFIER.match(verifier):
        return False
    computed = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    return hmac.compare_digest(computed, challenge)


def exchange_code(params):
    """The app's token for its code: ``(ClientToken, raw token)``. Raises ``ClientRequestError``.

    A code is spent by its first use, right or wrong. A second use means somebody
    else has it too, so the sign-in it bought ends.
    """
    from ..models import ClientGrant

    if params.get('grant_type') != 'authorization_code':
        raise ClientRequestError('unsupported_grant_type')
    code = str(params.get('code') or '')
    if not code:
        raise ClientRequestError('invalid_request')
    now = timezone.now()
    with transaction.atomic():
        grant = (
            ClientGrant.objects.select_for_update(of=('self',)).select_related('app', 'user')
            .filter(code_hash=digest(code)).first()
        )
        issued = None
        if grant is not None and grant.used_at is not None:
            if grant.token_id:
                logger.warning('App sign-in: a code for %r was used twice; its sign-in ended.', grant.app.name)
                grant.token.delete()
        elif grant is not None:
            grant.used_at = now
            if (
                grant.expires_at > now
                and grant.app.is_active and grant.user.is_active and _password_is_the_same(grant)
                and hmac.compare_digest(grant.app.client_id.encode(), str(params.get('client_id') or '').encode())
                and grant.redirect_uri == params.get('redirect_uri')
                and redirect_uri_allowed(grant.app, grant.redirect_uri)
                and _proves(str(params.get('code_verifier') or ''), grant.code_challenge)
            ):
                issued = issue_token(grant.app, grant.user, grant.access, device_name=params.get('device_name'))
                grant.token = issued[0]
            grant.save(update_fields=['used_at', 'token'])
    if issued is None:
        raise ClientRequestError('invalid_grant')
    return issued


# ── Tokens ───────────────────────────────────────────────────────────────────

def issue_token(app, user, access, *, device_name=''):
    """A new sign-in of ``app`` as ``user``: ``(ClientToken, raw token)``. The raw token is shown once."""
    from ..models import ClientToken

    now = timezone.now()
    mine = ClientToken.objects.filter(user=user, app=app)
    mine.filter(expires_at__lte=now).delete()
    kept = list(mine.order_by('-created_at', '-pk').values_list('pk', flat=True)[:TOKENS_PER_APP - 1])
    mine.exclude(pk__in=kept).delete()
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    device = ''.join(char for char in str(device_name or '') if char.isprintable()).strip()
    token = ClientToken.objects.create(
        app=app, user=user, device_name=device[:80], key_prefix=raw[:12], token_hash=digest(raw),
        access=WRITE if access == WRITE and app.access == WRITE else READ, password_mark=digest(user.password),
        expires_at=now + timedelta(days=app.token_days),
    )
    return token, raw


def find_token(raw):
    """The live sign-in this token belongs to, or ``None``."""
    from ..models import ClientToken

    if not raw.startswith(TOKEN_PREFIX):
        return None
    token = ClientToken.objects.select_related('app', 'user').filter(token_hash=digest(raw)).first()
    if token is None or token.expires_at <= timezone.now() or not token.app.is_active or not token.user.is_active:
        return None
    return token if _password_is_the_same(token) else None


class _StoredDigest(SHA256):
    """``digest()`` of a column. Django's own form for PostgreSQL needs the pgcrypto extension."""

    def as_postgresql(self, compiler, connection, **extra):
        return self.as_sql(
            compiler, connection, template="ENCODE(SHA256(CONVERT_TO(%(expressions)s, 'UTF8')), 'hex')", **extra)


def still_good(rows):
    """Of these sign-ins or codes, the ones that work now (``_password_is_the_same()`` in the database)."""
    return rows.select_related('app', 'user').filter(
        expires_at__gt=timezone.now(), app__is_active=True, user__is_active=True,
        password_mark=_StoredDigest('user__password'))


def live_sign_ins():
    """The sign-ins that still work, newest first."""
    from ..models import ClientToken

    return still_good(ClientToken.objects)


def keep_sign_ins(user, stored_before):
    """The same password is stored another way: what fitted the old hash goes on with the new one."""
    from ..models import ClientGrant, ClientToken

    for model in (ClientToken, ClientGrant):
        model.objects.filter(user=user, password_mark=digest(stored_before)).update(password_mark=digest(user.password))


def end_sign_ins(*, user=None, app=None):
    """End every sign-in, and every code still waiting, of a person or an app."""
    from ..models import ClientGrant, ClientToken

    owner = {'user': user} if user is not None else {'app': app}
    ClientGrant.objects.filter(**owner).delete()
    return ClientToken.objects.filter(**owner).delete()[0]


# ── Requests that carry a token ──────────────────────────────────────────────

class NoSession(SessionBase):
    """What ``request.session`` is for an app: empty, never stored, never a cookie."""

    modified = property(lambda self: False, lambda self, value: None)

    def is_empty(self):
        return True

    def load(self):
        return {}

    def exists(self, session_key):
        return False

    def create(self):
        pass

    def save(self, must_create=False):
        pass

    def delete(self, session_key=None):
        pass

    @classmethod
    def clear_expired(cls):
        pass


@dataclass(frozen=True)
class ClientSignIn:
    app: object
    token: object


def _refuse_change(*args, **kwargs):
    raise PermissionDenied('An app cannot change the account it is signed in to.')


def limited_user(user, app):
    """``user`` with no more than ``app`` was given, whatever the person may do.

    Not a superuser, and every permission question also asks the app's list. The
    object describes less than the person has, so saving it is refused: it would
    write that to the account.
    """
    return _limit(user, frozenset(
        f'{label}.{codename}' for label, codename
        in app.permissions.values_list('content_type__app_label', 'codename')
    ), type(user)._base_manager.get(pk=user.pk))


def _unlimited_yet(model):
    """The first half of a limited user that is copied or comes out of a cache."""
    user = model.__new__(model)

    def restore(state):
        fields, allowed, person = state
        vars(user).clear()
        vars(user).update(fields)
        _limit(user, allowed, person)

    user.__setstate__ = restore
    return user


def _limit(user, allowed, person):
    before = set(vars(user))

    def has_perm(perm, obj=None):
        return perm in allowed and person.has_perm(perm, obj)

    async def ahas_perm(perm, obj=None):
        return perm in allowed and await person.ahas_perm(perm, obj)

    def has_perms(perms, obj=None):
        return all(has_perm(perm, obj) for perm in perms)

    async def ahas_perms(perms, obj=None):
        for perm in perms:
            if not await ahas_perm(perm, obj):
                return False
        return True

    def has_module_perms(app_label):
        return any(perm.split('.', 1)[0] == app_label for perm in allowed) and person.has_module_perms(app_label)

    def refresh_from_db(*args, **kwargs):
        type(user).refresh_from_db(user, *args, **kwargs)
        user.is_superuser = False

    async def ahas_module_perms(app_label):
        return (any(perm.split('.', 1)[0] == app_label for perm in allowed)
                and await person.ahas_module_perms(app_label))

    def only_allowed(name):
        return lambda obj=None: set(getattr(person, name)(obj)) & allowed

    def only_allowed_async(name):
        async def answer(obj=None):
            return set(await getattr(person, name)(obj)) & allowed
        return answer

    user.is_superuser = False
    # arefresh_from_db() calls this one too.
    user.refresh_from_db = refresh_from_db
    user.has_perm, user.has_perms, user.has_module_perms = has_perm, has_perms, has_module_perms
    user.ahas_perm, user.ahas_perms, user.ahas_module_perms = ahas_perm, ahas_perms, ahas_module_perms
    for name in ('get_all_permissions', 'get_user_permissions', 'get_group_permissions'):
        setattr(user, name, only_allowed(name))
        if hasattr(person, f'a{name}'):
            setattr(user, f'a{name}', only_allowed_async(f'a{name}'))
    for name in ('save', 'asave', 'save_base', 'delete', 'adelete'):
        setattr(user, name, _refuse_change)

    def reduce(protocol):
        # The functions above cannot be pickled, and a view may cache a record this account saved.
        fields = {name: value for name, value in user.__getstate__().items() if name not in ours}
        return _unlimited_yet, (type(user),), (fields, allowed, person)

    user.__reduce_ex__ = reduce
    ours = set(vars(user)) - before
    return user


def _text(key):
    from ..translations import get_strings

    return get_strings().get(key, '')


def refusal(code, status, message_key, *, headers=None):
    response = JsonResponse({'error': code, 'error_description': _text(message_key)}, status=status)
    response['Cache-Control'] = 'no-store'
    for name, value in (headers or {}).items():
        response[name] = value
    return response


def _bearer(request):
    kind, _, value = request.META.get('HTTP_AUTHORIZATION', '').partition(' ')
    value = value.strip()
    return value if kind.lower() == 'bearer' and value.startswith(TOKEN_PREFIX) else ''


def _is_endpoint(request):
    if request.method != 'POST':
        return False
    try:
        return request.path in (reverse('client_token'), reverse('client_revoke'))
    except NoReverseMatch:
        return False


def concerns(request):
    """Is this an app talking, rather than a browser?"""
    return bool(_bearer(request)) or _is_endpoint(request)


def _detach_session(request, user):
    from django.contrib.auth.models import AnonymousUser

    user = user or AnonymousUser()

    async def auser():
        return user

    request.session = NoSession()
    request.user = request._cached_user = user
    request.auser = auser


def _wrong_token(request):
    from ..utils.ratelimit import count_public_form_post

    result = count_public_form_post(request, 'client_token_wrong', per_address=60, total=None, window=300)
    if not result.allowed:
        return refusal('slow_down', 429, 'client_error_slow_down', headers={'Retry-After': str(result.retry_after)})
    return refusal('invalid_token', 401, 'client_error_token',
                   headers={'WWW-Authenticate': 'Bearer error="invalid_token"'})


def open_request(request):
    """Turn a request that ``concerns()`` an app into one, or return the refusal."""
    from ..models import ClientToken
    from ..utils import get_system_config

    if settings.SESSION_COOKIE_NAME in request.COOKIES:
        # Two answers to "who is this": a browser's session must keep its CSRF check.
        return refusal('invalid_request', 400, 'client_error_cookie')
    raw = _bearer(request)
    _detach_session(request, None)
    if not get_system_config().get('is_configured', False):
        return refusal('temporarily_unavailable', 503, 'client_error_setup')
    if _is_endpoint(request):
        return None
    try:
        access = client_access(resolve(request.path_info, getattr(request, 'urlconf', None)).func)
    except Resolver404:
        access = None
    token = find_token(raw)
    if token is None:
        return _wrong_token(request)
    _detach_session(request, limited_user(token.user, token.app))
    if access is None:
        return refusal('forbidden', 403, 'client_error_route')
    needs_write = access == WRITE or (access != READ and request.method not in SAFE_METHODS)
    if needs_write and not (token.access == token.app.access == WRITE):
        return refusal('insufficient_scope', 403, 'client_error_read_only',
                       headers={'WWW-Authenticate': 'Bearer error="insufficient_scope", scope="write"'})
    preferences = getattr(getattr(request.user, 'profile', None), 'preferences', None)
    if isinstance(preferences, dict) and preferences.get('force_password_change'):
        return refusal('password_change_required', 403, 'client_error_password')
    now = timezone.now()
    if not token.last_used_at or now - token.last_used_at > LAST_USED_EVERY:
        ClientToken.objects.filter(pk=token.pk).update(last_used_at=now)
    request.dlux_client = ClientSignIn(token.app, token)
    # A browser never sends this header by itself, so there is no request to forge.
    request._dont_enforce_csrf_checks = True
    return None


def finish_response(request, response):
    """An app gets JSON, not a page or the way to the login form."""
    if not hasattr(request, 'dlux_client'):
        return response
    if 300 <= response.status_code < 400:
        target = urlsplit(response.get('Location', '')).path
        if target in (urlsplit(resolve_url(settings.LOGIN_URL)).path, reverse('login')):
            return refusal('forbidden', 403, 'client_error_forbidden')
    if response.status_code >= 400 and not response.get('Content-Type', '').startswith('application/json'):
        code, key = {
            403: ('forbidden', 'client_error_forbidden'),
            404: ('not_found', 'client_error_not_found'),
        }.get(response.status_code, ('request_failed', 'client_error_failed'))
        headers = {name: response[name] for name in ('Allow', 'Retry-After') if response.has_header(name)}
        return refusal(code, response.status_code, key, headers=headers)
    return response
