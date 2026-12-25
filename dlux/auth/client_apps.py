"""Apps that sign in to the site for a person, through the person's own browser.

OAuth 2.0 authorization code with PKCE, for apps that cannot keep a secret: the
app opens ``client_authorize`` in the browser, the person signs in as always and
approves, the app exchanges the one-time code at ``client_token``. The rules are in
``docs/client-apps.md``; what the token is worth afterwards is in ``linked_devices``,
and a request that carries one goes through ``app_requests``.
"""

import base64
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from ..client_api import known
from . import linked_devices
from .linked_devices import digest, password_is_the_same
from .return_addresses import clean_app_id, return_address_allowed

logger = logging.getLogger('dlux')

CODE_SECONDS = 300
# A spent code is remembered this long, so a second use of it still ends the sign-in.
SPENT_CODE_SECONDS = 86400

_CHALLENGE = re.compile(r'[A-Za-z0-9_-]{43}')
_VERIFIER = re.compile(r'[A-Za-z0-9._~-]{43,128}')
_DEVICE_ID = re.compile(r'[\x21-\x7e]{8,64}')


class ClientRequestError(Exception):
    """An error code. ``return_uri`` is set once it is known to be the app's own.

    ``app_id`` and ``asked`` come with ``not_linked``: a superuser may link the app right there.
    """

    def __init__(self, code, return_uri='', state='', *, app_id='', asked=()):
        super().__init__(code)
        self.code, self.return_uri, self.state = code, return_uri, state
        self.app_id, self.asked = app_id, asked


@dataclass(frozen=True)
class SignInRequest:
    app: object
    redirect_uri: str
    code_challenge: str
    state: str


def read_sign_in_request(params):
    """What the app asked for in the address it opened, checked. Raises ``ClientRequestError``."""
    from ..models import ClientApp

    try:
        app_id = clean_app_id(params.get('client_id'))
    except ValueError:
        raise ClientRequestError('invalid_client') from None
    uri = params.get('redirect_uri') or ''
    if not return_address_allowed(app_id, uri):
        # Never a link to an address that is not the app's.
        raise ClientRequestError('invalid_redirect_uri')
    app = ClientApp.objects.filter(app_id=app_id).first()
    if app is None:
        asked = tuple(ability.full_name for ability in known(str(params.get('scope') or '').split()))
        raise ClientRequestError('not_linked', app_id=app_id, asked=asked)
    if not app.is_active:
        raise ClientRequestError('app_off')
    state = str(params.get('state') or '')
    if params.get('response_type') != 'code':
        raise ClientRequestError('unsupported_response_type', uri, state)
    if not is_challenge(params):
        raise ClientRequestError('invalid_request', uri, state)
    return SignInRequest(app, uri, params['code_challenge'], state)


def still_the_same_account(user):
    """Locks the account and compares it with ``user``, as this request read it.

    A new password, a switched-off account and a promotion end every code of the person.
    One of them saved while the person was approving waits for this lock, and then finds
    the new code; saved before it, it shows here. ``no_key``: an exchange that inserts a
    token for the account does not wait for this lock, and so cannot deadlock with it.
    """
    account = get_user_model()._base_manager.select_for_update(no_key=True).filter(pk=user.pk).first()
    return account is not None and all(
        getattr(account, name) == getattr(user, name) for name in ('password', 'is_active', 'is_staff', 'is_superuser'))


def forget_old_codes(now):
    from ..models import ClientGrant

    ClientGrant.objects.filter(expires_at__lt=now - timedelta(seconds=SPENT_CODE_SECONDS)).delete()


def is_challenge(params):
    """Did the app send a proper PKCE challenge?"""
    return params.get('code_challenge_method') == 'S256' and bool(
        _CHALLENGE.fullmatch(str(params.get('code_challenge') or '')))


def issue_code(user, asked):
    """The person approved: ``(ClientGrant, code)``, a one-time code good for five minutes.

    Raises ``ClientRequestError`` if the account is not what it was when the request began.
    """
    from ..models import ClientGrant

    now = timezone.now()
    code = secrets.token_urlsafe(32)
    with transaction.atomic():
        if not still_the_same_account(user):
            raise ClientRequestError('account_changed')
        forget_old_codes(now)
        ClientGrant.objects.filter(user=user, app=asked.app, used_at=None).delete()
        grant = ClientGrant.objects.create(
            app=asked.app, user=user, code_hash=digest(code), code_challenge=asked.code_challenge,
            redirect_uri=asked.redirect_uri, password_mark=digest(user.password),
            expires_at=now + timedelta(seconds=CODE_SECONDS), approved_at=now,
        )
    return grant, code


def _proves(verifier, challenge):
    if not _VERIFIER.fullmatch(verifier):
        return False
    computed = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    return hmac.compare_digest(computed, challenge)


def _returns_to(grant, params):
    """The same return address as at the start. A QR code has none, and what an app sends for it is not looked at."""
    return not grant.redirect_uri or (
        grant.redirect_uri == params.get('redirect_uri') and return_address_allowed(grant.app.app_id, grant.redirect_uri))


def exchange_code(params):
    """The app's token for its code: ``(LinkedDevice, raw token)``. Raises ``ClientRequestError``.

    A code is spent by its first use, right or wrong. A second use means somebody else has
    it too, so the sign-in it bought ends: the app locks its copy and the person signs in again.
    Asking while the person has not answered yet is no use: ``authorization_pending``.
    """
    from ..models import ClientGrant

    if params.get('grant_type') != 'authorization_code':
        raise ClientRequestError('unsupported_grant_type')
    code = str(params.get('code') or '')
    device_id = params.get('device_id')
    if not code or (device_id and not _DEVICE_ID.fullmatch(str(device_id))):
        raise ClientRequestError('invalid_request')
    now = timezone.now()
    with transaction.atomic():
        grant = (
            ClientGrant.objects.select_for_update(of=('self',)).select_related('app', 'user')
            .filter(code_hash=digest(code), app__isnull=False).first()
        )
        issued = None
        if grant is not None and grant.used_at is not None:
            if grant.token_hash:
                logger.warning('App sign-in: a code for %r was used twice; its sign-in ended.', grant.app.name)
                linked_devices.must_sign_in_again(token_hash=grant.token_hash)
        elif grant is not None:
            good = (
                grant.expires_at > now and grant.app.is_active and grant.user.is_active and password_is_the_same(grant))
            if good and grant.approved_at is None:
                raise ClientRequestError('authorization_pending')
            grant.used_at = now
            if (
                good and grant.app.app_id == params.get('client_id') and _returns_to(grant, params)
                and _proves(str(params.get('code_verifier') or ''), grant.code_challenge)
            ):
                issued = linked_devices.sign_in(grant.app, grant.user, params)
                grant.token_hash = issued[0].token_hash
            grant.save(update_fields=['used_at', 'token_hash'])
    if issued is None:
        raise ClientRequestError('invalid_grant')
    return issued
