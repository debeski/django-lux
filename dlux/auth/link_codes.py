"""A signed-in person links a new device of their own: the browser shows a QR code and the app scans it.

The code holds a secret for two minutes. An app that sends it gets a code of its own and a
number; the person types that number in the browser, and only then the app's code buys a token
(``client_apps.exchange_code``), like after the approval page. Only the app shows the number:
whoever scanned over somebody's shoulder has it instead of the owner, who then cannot finish.

One ``ClientGrant`` row carries all of it. Without an app nobody has scanned yet, with one the
person has not answered, and ``approved_at`` is the answer. Rules in ``docs/client-apps.md``.
"""

import secrets
from datetime import timedelta

from django.core.signing import BadSignature, Signer
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .client_apps import CODE_SECONDS, ClientRequestError, forget_old_codes, is_challenge, still_the_same_account
from .linked_devices import digest, end_codes, password_is_the_same
from .return_addresses import clean_app_id

OPEN_SECONDS = 120
# How often the app may ask for its token, and the browser whether somebody has scanned.
ASK_SECONDS = 3

OPEN, ASKS, ALLOWED, OVER = 'open', 'asks', 'allowed', 'over'


def _codes():
    from ..models import ClientGrant

    return ClientGrant.objects.filter(redirect_uri='')


def make(user):
    """``(ClientGrant, secret)``. The secret is in the picture and nowhere else.

    A code of the same person that nobody has allowed yet is over. Raises ``ClientRequestError``
    if the account is not what it was when the request began.
    """
    from ..models import ClientGrant

    now, secret = timezone.now(), secrets.token_urlsafe(32)
    with transaction.atomic():
        if not still_the_same_account(user):
            raise ClientRequestError('account_changed')
        forget_old_codes(now)
        end_codes(user=user, redirect_uri='', approved_at=None)
        grant = ClientGrant.objects.create(
            user=user, code_hash=digest(secret), password_mark=digest(user.password),
            expires_at=now + timedelta(seconds=OPEN_SECONDS),
        )
    return grant, secret


def number_of(grant):
    """Two digits that follow from the app's own code, so no app can choose them."""
    return 10 + int(grant.code_hash[:8], 16) % 90


def scan(params):
    """An app sends what it read: ``(ClientGrant, its code)``. Raises ``ClientRequestError``.

    One statement takes the code, so of two devices one wins. The app's code follows from the
    secret and its challenge: the same request sent again gets the same answer, no other does.
    """
    from ..models import ClientApp

    secret = str(params.get('link') or '')
    if not secret or not is_challenge(params):
        raise ClientRequestError('invalid_request')
    challenge = params['code_challenge']
    code = salted_hmac('dlux.link_code', f'{secret}:{challenge}', algorithm='sha256').hexdigest()
    now = timezone.now()
    alive = _codes().filter(used_at=None, expires_at__gt=now).select_related('app', 'user')
    mine = Q(app__isnull=False, code_hash=digest(code))
    grant = alive.filter(Q(app=None, code_hash=digest(secret)) | mine).first()
    if grant is None or not grant.user.is_active or not password_is_the_same(grant):
        raise ClientRequestError('invalid_grant')
    # Only whoever holds a code that works learns which apps are linked here.
    try:
        app = ClientApp.objects.filter(app_id=clean_app_id(params.get('client_id'))).first()
    except ValueError:
        app = None
    if app is None:
        raise ClientRequestError('app_not_linked')
    if not app.is_active:
        raise ClientRequestError('app_off')
    if grant.app_id is None:
        _codes().filter(pk=grant.pk, app=None, code_hash=digest(secret), used_at=None, expires_at__gt=now).update(
            app=app, code_challenge=challenge, code_hash=digest(code), expires_at=now + timedelta(seconds=CODE_SECONDS))
        # Not ours: another device was faster, or the person pressed Not mine in between.
        grant = alive.filter(mine).first()
    if grant is None or grant.app_id != app.pk:
        raise ClientRequestError('invalid_grant')
    return grant, code


def _signer(request):
    return Signer(salt=f'dlux.link_code:{request.session.session_key}')


def handle_of(request, grant):
    """Names the code in an address. It fits only the browser session that made the code."""
    return _signer(request).sign(str(grant.pk))


def find(request, handle):
    """``(state, ClientGrant)`` of a code this session made for this person."""
    try:
        pk = int(_signer(request).unsign(handle))
    except (BadSignature, ValueError):
        return OVER, None
    grant = _codes().select_related('app').filter(pk=pk, user=request.user).first()
    if grant is None:
        return OVER, None
    if grant.approved_at:
        return ALLOWED, grant
    if grant.used_at or grant.expires_at <= timezone.now() or (grant.app and not grant.app.is_active):
        return OVER, grant
    return (ASKS if grant.app else OPEN), grant


def allow(grant):
    """The person typed the number. ``False`` when the code ended in the meantime."""
    now = timezone.now()
    return bool(_codes().filter(
        pk=grant.pk, user=grant.user_id, app__isnull=False, approved_at=None, used_at=None, expires_at__gt=now,
    ).update(approved_at=now, expires_at=now + timedelta(seconds=CODE_SECONDS)))


def refuse(grant):
    """Not mine: the app gets nothing. An answer already given stays, so this is one statement too.

    ``used_at`` as well: a scan or an answer under way compares the end with a clock it read before.
    """
    now = timezone.now()
    _codes().filter(pk=grant.pk, approved_at=None).update(expires_at=now, used_at=now)
