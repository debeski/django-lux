"""Google and Apple sign-in for public users (OpenID Connect, authorization code).

The browser goes to the provider and back; nothing else here touches the
internet. ``web`` and ``worker`` have no route out, so the code exchange and the
providers' signing keys come through the Composer relay (``signin.<provider>.token``
and ``signin.<provider>.keys``), from the task worker:

    web     POST start      state, nonce, PKCE verifier into the session; redirect
    browser                 provider sign-in, back to the callback
    web     GET callback    state checked and spent; code into the cache; task queued
    worker  exchange        relay: code -> id_token; relay: keys; id_token verified
    web     POST finish     claims read once; user found, linked or created; signed in

An ``id_token`` is accepted only when its RS256 signature checks against the
provider's published key and its issuer, audience, expiry, issue time and nonce
are right. See ``docs/social-signin.md``.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import cache
from django.utils.crypto import constant_time_compare

from ..sealing import SIGNIN, Unreadable, seal, unseal
from ..system.signin import (
    ENVIRONMENT, ID_PATTERNS, SECRET_KEYS, SECRET_VALUES, environment_fallbacks, environment_secret, with_environment,
)
from ..utils.common import read_json

logger = logging.getLogger('dlux')

FLOW_SESSION_KEY = 'dlux_social_flow'
FLOW_SECONDS = 600                 # from the start button to the callback
EXCHANGE_SECONDS = 300             # from the callback to the finish
KEYS_SECONDS = 3600                # how long a provider's signing keys are reused
KEYS_REFRESH_SECONDS = 60          # at most one forced key refresh per provider per minute
RELAY_TIMEOUT = 15
LEEWAY_SECONDS = 120               # clock difference allowed on exp / iat
MAX_TOKEN_AGE_SECONDS = 600        # an id_token issued longer ago than this is refused
MAX_ID_TOKEN_CHARS = 8192
START_IP_LIMIT = 30                # sign-in starts per IP per window
START_IP_WINDOW = 600

TOKEN_FIELDS = ('id_token',)
KEY_FIELDS = ('keys.[].kid', 'keys.[].kty', 'keys.[].alg', 'keys.[].use', 'keys.[].n', 'keys.[].e')
APPLE_PRIVATE_RELAY_DOMAIN = 'privaterelay.appleid.com'


@dataclass(frozen=True)
class Provider:
    name: str
    authorize_url: str
    issuers: tuple
    scope: str
    pkce: bool
    response_mode: str = ''

    @property
    def token_operation(self):
        return f'signin.{self.name}.token'

    @property
    def keys_operation(self):
        return f'signin.{self.name}.keys'


PROVIDERS = {
    'google': Provider(
        name='google',
        authorize_url='https://accounts.google.com/o/oauth2/v2/auth',
        issuers=('https://accounts.google.com', 'accounts.google.com'),
        scope='openid email profile',
        pkce=True,
    ),
    # Apple documents no PKCE on its authorization endpoint; state, nonce and the
    # signed client secret bind the exchange instead. It posts the answer back
    # (form_post) whenever name or email is asked for.
    'apple': Provider(
        name='apple',
        authorize_url='https://appleid.apple.com/auth/authorize',
        issuers=('https://appleid.apple.com',),
        scope='name email',
        pkce=False,
        response_mode='form_post',
    ),
}


class SocialSigninError(Exception):
    """A sign-in did not complete. ``code`` is stable and picks the message shown."""

    def __init__(self, code, detail=''):
        super().__init__(f'{code}: {detail}' if detail else code)
        self.code = code
        self.detail = detail


# --- configuration -----------------------------------------------------------

def encrypt_secret(value):
    return seal(SIGNIN, value) if value else ''


def decrypt_secret(value):
    try:
        return unseal(SIGNIN, value)
    except Unreadable:
        return ''


def signin_config():
    """The stored configuration with the server's environment over it: what every sign-in uses."""
    from ..utils.config import get_system_config

    return with_environment((get_system_config().get('extra_config') or {}).get('signin'))


def provider_secret(name, config):
    """The provider's secret in clear, or ``''`` when there is none or it cannot be read."""
    if config.get('secret_from_environment'):
        return environment_secret(name)
    return decrypt_secret(config.get(SECRET_KEYS[name]))


def environment_problems(name, config=None):
    """``[(variable, code)]`` for the unusable environment values sign-in would use: ``invalid``, ``file`` or ``key``.

    A value System Settings stores wins, so the environment's value for it is not judged.
    """
    if config is None:
        from ..utils.config import get_system_config
        config = (get_system_config().get('extra_config') or {}).get('signin')
    names = environment_fallbacks(name, config)
    effective = with_environment(config)[name]
    problems = [(names[field], 'invalid') for field in ID_PATTERNS[name] if field in names and not effective[field]]
    if name == 'apple' and SECRET_VALUES[name] in names:
        pem = environment_secret(name)
        try:
            load_apple_key(pem)
        except ValueError:
            problems.append((ENVIRONMENT[name][SECRET_VALUES[name]], 'key' if pem else 'file'))
    return problems


def provider_configured(name, config=None):
    """Switched on, with every field the exchange needs (secrets present, not checked)."""
    cfg = (config or signin_config()).get(name) or {}
    if not cfg.get('enabled') or not cfg.get('client_id'):
        return False
    if name == 'apple' and not (cfg.get('team_id') and cfg.get('key_id')):
        return False
    return bool(cfg.get(SECRET_KEYS[name]) or (cfg.get('secret_from_environment') and environment_secret(name)))


def relay_offers(name):
    from .. import relay

    provider = PROVIDERS[name]
    return relay.available(provider.token_operation) and relay.available(provider.keys_operation)


def available_providers():
    """
    The providers whose button is shown: configured, and the relay offers their
    calls. DEBUG changes nothing here: every exchange goes through the relay.
    """
    config = signin_config()
    names = []
    for name in PROVIDERS:
        if provider_configured(name, config) and relay_offers(name):
            names.append(name)
    return names


# --- the browser leg ----------------------------------------------------------

def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _digest(value):
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()


def pkce_challenge(verifier):
    return _b64url(hashlib.sha256(verifier.encode('ascii')).digest())


def redirect_uri(request, name):
    from django.urls import reverse

    uri = request.build_absolute_uri(reverse('social_callback', args=[name]))
    scheme, _, rest = uri.partition('://')
    host, slash, path = rest.partition('/')
    return f'{scheme.lower()}://{host.lower()}{slash}{path}'


#: What a flow is for. The last two act on the account that is signed in.
SIGN_IN, CONNECT, CONFIRM = 'signin', 'connect', 'confirm'


def begin(request, name, next_url='', purpose=SIGN_IN):
    """Record a new flow in the session and return the provider's authorization URL."""
    provider = PROVIDERS[name]
    config = signin_config()[name]
    flow = {
        'provider': name,
        'state': secrets.token_urlsafe(32),
        'nonce': secrets.token_urlsafe(32),
        'verifier': secrets.token_urlsafe(64) if provider.pkce else '',
        'redirect_uri': redirect_uri(request, name),
        'client_id': config['client_id'],
        'next': next_url,
        'started_at': time.time(),
        'purpose': purpose,
        'user': None if purpose == SIGN_IN else request.user.pk,
    }
    request.session[FLOW_SESSION_KEY] = flow
    params = {
        'response_type': 'code',
        'client_id': flow['client_id'],
        'redirect_uri': flow['redirect_uri'],
        'scope': provider.scope,
        'state': flow['state'],
        'nonce': flow['nonce'],
    }
    if provider.pkce:
        params.update(code_challenge=pkce_challenge(flow['verifier']), code_challenge_method='S256')
    if provider.response_mode:
        params['response_mode'] = provider.response_mode
    if name == 'google':
        params['prompt'] = 'select_account'
    return f'{provider.authorize_url}?{urlencode(params)}'


def start_allowed(request):
    """A per-IP ceiling on starts, so the button cannot drive the relay's rate limit."""
    from ..utils import get_client_ip

    key = 'dlux:social:start-ip:' + _digest(get_client_ip(request) or 'unknown')
    if cache.add(key, 1, START_IP_WINDOW):
        return True
    try:
        return cache.incr(key) <= START_IP_LIMIT
    except ValueError:
        return True


def _apple_post_key(state):
    return 'dlux:social:apple-post:' + _digest(state)


def hold_apple_post(state, code, user_json, error):
    """Keep Apple's cross-site POST for the same-site GET that follows.

    The session cookie is ``SameSite=Lax``, so it is not sent with Apple's POST.
    The answer waits under the state's digest; only the browser holding the
    matching session can claim it, and a second POST for the same state is ignored.
    """
    cache.add(_apple_post_key(state), {
        'code': str(code or '')[:512],
        'user': str(user_json or '')[:2048],
        'error': str(error or '')[:64],
    }, FLOW_SECONDS)


def flow_purpose(flow):
    return flow.get('purpose') or SIGN_IN if isinstance(flow, dict) else SIGN_IN


def flow_is_for(request, flow):
    """A flow that acts on an account goes on only for the user who started it."""
    return flow_purpose(flow) == SIGN_IN or (
        request.user.is_authenticated and flow.get('user') == request.user.pk)


def claim_apple_post(state):
    key = _apple_post_key(state)
    held = cache.get(key)
    cache.delete(key)
    return held if isinstance(held, dict) else None


def _apple_name(user_json):
    try:
        data = read_json(user_json or '{}')
        name = data.get('name') or {}
        return str(name.get('firstName') or '')[:150], str(name.get('lastName') or '')[:150]
    except (ValueError, TypeError, AttributeError):
        return '', ''


def accept_callback(request, name, *, state, code, error='', user_json=''):
    """Check the callback against the session's flow and spend its state.

    Returns the flow id the worker answers under. Raises ``SocialSigninError``.
    """
    flow = request.session.get(FLOW_SESSION_KEY)
    if not isinstance(flow, dict) or flow.get('provider') != name or not flow.get('state'):
        raise SocialSigninError('state')
    if not flow_is_for(request, flow):
        raise SocialSigninError('state')
    if not state or not constant_time_compare(str(state), flow['state']):
        raise SocialSigninError('state')
    # The state is spent here: a replayed callback finds none.
    flow['state'] = ''
    request.session[FLOW_SESSION_KEY] = flow
    if time.time() - float(flow.get('started_at') or 0) > FLOW_SECONDS:
        raise SocialSigninError('expired')
    if error:
        raise SocialSigninError('cancelled' if error in ('access_denied', 'user_cancelled_authorize') else 'provider')
    if not code or len(code) > 256:
        raise SocialSigninError('provider')
    flow_id = secrets.token_urlsafe(24)
    first_name, last_name = _apple_name(user_json) if name == 'apple' else ('', '')
    cache.set(exchange_key(flow_id), {
        'provider': name,
        'code': code,
        'verifier': flow.get('verifier', ''),
        'redirect_uri': flow['redirect_uri'],
        'client_id': flow['client_id'],
        'nonce': flow['nonce'],
    }, EXCHANGE_SECONDS)
    flow.update(exchange=flow_id, first_name=first_name, last_name=last_name, exchanged_at=time.time())
    request.session[FLOW_SESSION_KEY] = flow
    return flow_id


def exchange_key(flow_id):
    return 'dlux:social:exchange:' + _digest(flow_id)


def result_key(flow_id):
    return 'dlux:social:result:' + _digest(flow_id)


def queue_exchange(flow_id):
    """Ask the task worker for the exchange; under DEBUG with no worker, do it here."""
    from ..taskrunner import enqueue, worker_alive

    if worker_alive():
        try:
            enqueue('dlux.tasks.social_exchange', args=[flow_id])
            return True
        except Exception:
            logger.exception('Could not queue the social sign-in exchange.')
    if settings.DEBUG:
        run_exchange(flow_id)
        return True
    cache.set(result_key(flow_id), {'status': 'error', 'code': 'worker'}, EXCHANGE_SECONDS)
    return False


def exchange_result(flow_id, *, consume=False):
    """``{'status': 'ok', 'claims': ...}``, ``{'status': 'error', 'code': ...}`` or None while pending."""
    key = result_key(flow_id)
    result = cache.get(key)
    if consume and result is not None:
        cache.delete(key)
    return result if isinstance(result, dict) else None


# --- the worker leg -----------------------------------------------------------

def run_exchange(flow_id):
    """Swap the code for a verified identity and leave it for web. Runs in the task worker."""
    entry = cache.get(exchange_key(flow_id))
    cache.delete(exchange_key(flow_id))
    if not isinstance(entry, dict):
        return None
    try:
        result = {'status': 'ok', 'claims': exchange_code(entry)}
    except SocialSigninError as exc:
        logger.warning('Social sign-in (%s) failed: %s', entry.get('provider'), exc)
        result = {'status': 'error', 'code': exc.code}
    cache.set(result_key(flow_id), result, EXCHANGE_SECONDS)
    return result


def _relay_fetch(operation, params, secret=None):
    from .. import relay

    try:
        return relay.fetch(operation, params, secret=secret, timeout=RELAY_TIMEOUT)
    except relay.RelayError as exc:
        refused = exc.code in ('provider', 'credentials', 'invalid')
        raise SocialSigninError('refused' if refused else 'relay', f'{operation}: {exc.code} {exc.detail}') from None


def client_secret(name, config, now=None):
    if name == 'google':
        secret = provider_secret(name, config)
        if not secret:
            raise SocialSigninError('config', 'the Google client secret cannot be read')
        return secret
    return apple_client_secret(
        provider_secret(name, config),
        team_id=config.get('team_id', ''),
        key_id=config.get('key_id', ''),
        client_id=config.get('client_id', ''),
        now=now,
    )


def load_apple_key(pem):
    """The P-256 private key in an Apple ``.p8`` file, or ``ValueError``."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    try:
        key = load_pem_private_key(str(pem or '').strip().encode('ascii'), password=None)
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError('not a PEM private key') from exc
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != 'secp256r1':
        raise ValueError('not a P-256 key')
    return key


def apple_client_secret(pem, *, team_id, key_id, client_id, now=None):
    """Apple's client secret: an ES256 JWT signed with the team's Sign in with Apple key."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

    try:
        key = load_apple_key(pem)
    except ValueError:
        raise SocialSigninError('config', 'the Apple private key cannot be read') from None
    issued = int(now if now is not None else time.time())
    header = {'alg': 'ES256', 'kid': key_id, 'typ': 'JWT'}
    payload = {'iss': team_id, 'iat': issued, 'exp': issued + 300, 'aud': 'https://appleid.apple.com', 'sub': client_id}
    encode = lambda part: _b64url(json.dumps(part, separators=(',', ':'), sort_keys=True).encode())
    signing_input = f'{encode(header)}.{encode(payload)}'
    r, s = decode_dss_signature(key.sign(signing_input.encode('ascii'), ec.ECDSA(hashes.SHA256())))
    return f'{signing_input}.{_b64url(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}'


def _keys_key(name):
    return 'dlux:social:keys:' + name


def signing_keys(name, *, refresh=False):
    """The provider's RSA signing keys as ``{kid: {n, e, alg, use, kty}}``."""
    cached = None if refresh else cache.get(_keys_key(name))
    if isinstance(cached, dict) and cached:
        return cached
    data = _relay_fetch(PROVIDERS[name].keys_operation, {})
    columns = {field: (data or {}).get(field) or [] for field in KEY_FIELDS}
    kids = columns['keys.[].kid']
    keys = {}
    for index, kid in enumerate(kids if isinstance(kids, list) else []):
        row = {field.rsplit('.', 1)[-1]: (columns[field][index] if index < len(columns[field]) else None) for field in KEY_FIELDS}
        if isinstance(kid, str) and kid and row.get('kty') == 'RSA' and row.get('n') and row.get('e'):
            keys[kid] = row
    if not keys:
        raise SocialSigninError('keys', 'the provider published no usable signing key')
    cache.set(_keys_key(name), keys, KEYS_SECONDS)
    return keys


def _b64url_decode(part):
    if not isinstance(part, str) or not part or len(part) > MAX_ID_TOKEN_CHARS:
        raise ValueError('bad segment')
    return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))


def _rsa_key(jwk):
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers

    n = int.from_bytes(_b64url_decode(jwk['n']), 'big')
    e = int.from_bytes(_b64url_decode(jwk['e']), 'big')
    key = RSAPublicNumbers(e, n).public_key()
    if key.key_size < 2048:
        raise ValueError('key too small')
    return key


def _truthy(value):
    return value is True or (isinstance(value, str) and value.lower() == 'true')


def verify_id_token(token, *, provider, client_id, nonce, keys, now=None):
    """The token's claims when it is genuine and meant for us; ``SocialSigninError`` otherwise.

    ``keys`` maps key ids to JWKs. An unknown key id raises ``code='unknown_key'``
    so the caller can fetch the keys again once (providers rotate them).
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    if not isinstance(token, str) or len(token) > MAX_ID_TOKEN_CHARS or token.count('.') != 2:
        raise SocialSigninError('token', 'malformed id_token')
    header_b64, payload_b64, signature_b64 = token.split('.')
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(signature_b64)
    except (ValueError, TypeError, UnicodeError):
        raise SocialSigninError('token', 'undecodable id_token') from None
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise SocialSigninError('token', 'malformed id_token')
    # Only RS256: never "none", never an HMAC keyed with a public key.
    if header.get('alg') != 'RS256' or header.get('crit'):
        raise SocialSigninError('token', 'unexpected algorithm')
    jwk = keys.get(header.get('kid')) if isinstance(header.get('kid'), str) else None
    if jwk is None:
        raise SocialSigninError('unknown_key', 'no published key has this id')
    if jwk.get('alg') not in (None, '', 'RS256') or jwk.get('use') not in (None, '', 'sig'):
        raise SocialSigninError('token', 'the key is not for RS256 signatures')
    try:
        _rsa_key(jwk).verify(
            signature, f'{header_b64}.{payload_b64}'.encode('ascii'), padding.PKCS1v15(), hashes.SHA256(),
        )
    except (InvalidSignature, ValueError, TypeError, KeyError):
        raise SocialSigninError('token', 'bad signature') from None

    provider_def = PROVIDERS[provider]
    if claims.get('iss') not in provider_def.issuers:
        raise SocialSigninError('token', 'wrong issuer')
    audience = claims.get('aud')
    audiences = audience if isinstance(audience, list) else [audience]
    if client_id not in audiences:
        raise SocialSigninError('token', 'wrong audience')
    if len(audiences) > 1 and claims.get('azp') != client_id:
        raise SocialSigninError('token', 'wrong authorized party')
    moment = float(now if now is not None else time.time())
    exp, iat = claims.get('exp'), claims.get('iat')
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp + LEEWAY_SECONDS < moment:
        raise SocialSigninError('token', 'expired')
    if isinstance(iat, bool) or not isinstance(iat, (int, float)) or iat > moment + LEEWAY_SECONDS:
        raise SocialSigninError('token', 'issued in the future')
    if iat + MAX_TOKEN_AGE_SECONDS + LEEWAY_SECONDS < moment:
        raise SocialSigninError('token', 'issued too long ago')
    if not isinstance(claims.get('nonce'), str) or not constant_time_compare(claims['nonce'], nonce):
        raise SocialSigninError('token', 'nonce mismatch')
    subject = claims.get('sub')
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise SocialSigninError('token', 'no subject')
    return claims


def identity_claims(provider, claims):
    """The claims a sign-in uses, normalized; nothing else leaves the worker."""
    email = str(claims.get('email') or '').strip().lower()[:254]
    private = provider == 'apple' and (
        _truthy(claims.get('is_private_email')) or email.endswith('@' + APPLE_PRIVATE_RELAY_DOMAIN)
    )
    return {
        'sub': claims['sub'],
        'email': email,
        'email_verified': bool(email) and _truthy(claims.get('email_verified')),
        'private_email': private,
        'first_name': str(claims.get('given_name') or '')[:150],
        'last_name': str(claims.get('family_name') or '')[:150],
    }


def exchange_code(entry, *, now=None):
    """Code -> verified identity claims, through the relay. Raises ``SocialSigninError``."""
    name = entry.get('provider')
    if name not in PROVIDERS:
        raise SocialSigninError('provider')
    config = signin_config()
    cfg = config[name]
    if not provider_configured(name, config):
        raise SocialSigninError('disabled')
    if cfg['client_id'] != entry.get('client_id'):
        raise SocialSigninError('config', 'the client id changed during the sign-in')
    provider = PROVIDERS[name]
    params = {
        'grant_type': 'authorization_code',
        'code': entry['code'],
        'redirect_uri': entry['redirect_uri'],
        'client_id': cfg['client_id'],
    }
    if provider.pkce:
        params['code_verifier'] = entry['verifier']
    data = _relay_fetch(provider.token_operation, params, secret=client_secret(name, cfg, now=now))
    token = (data or {}).get('id_token')
    try:
        claims = verify_id_token(token, provider=name, client_id=cfg['client_id'], nonce=entry['nonce'],
                                 keys=signing_keys(name), now=now)
    except SocialSigninError as exc:
        if exc.code != 'unknown_key' or not cache.add('dlux:social:keys-refresh:' + name, 1, KEYS_REFRESH_SECONDS):
            raise SocialSigninError('token' if exc.code == 'unknown_key' else exc.code, exc.detail) from None
        claims = verify_id_token(token, provider=name, client_id=cfg['client_id'], nonce=entry['nonce'],
                                 keys=signing_keys(name, refresh=True), now=now)
    return identity_claims(name, claims)


# --- linking ------------------------------------------------------------------

@dataclass
class Outcome:
    """What the finish step does next: sign ``user`` in, or show ``kind``."""
    kind: str                # 'signin', 'consent', 'pending' or 'error'
    user: object = None
    code: str = ''
    created: bool = False


def _existing_user_for(provider, claims):
    """The account an identity already belongs to, by subject first, then by verified email."""
    from django.contrib.auth import get_user_model
    from ..models import RemovedSocialIdentity, SocialIdentity

    identity = SocialIdentity.objects.filter(provider=provider, subject=claims['sub']).select_related('user').first()
    if identity:
        return identity.user, identity
    # Before anything else: neither the email nor a new sign-up brings it back.
    if RemovedSocialIdentity.objects.filter(provider=provider, subject=claims['sub']).exists():
        raise SocialSigninError('removed')
    email = claims.get('email')
    if not email:
        raise SocialSigninError('no_email')
    if not claims.get('email_verified'):
        raise SocialSigninError('unverified')
    if claims.get('private_email'):
        # An Apple relay address is made for this app and this person; an account
        # holding it is linked by subject only, never by the address.
        return None, None
    users = list(get_user_model()._default_manager.filter(email__iexact=email)[:2])
    if len(users) > 1:
        raise SocialSigninError('ambiguous')
    return (users[0], None) if users else (None, None)


def connected_accounts(user):
    """The Google and Apple accounts that sign in to ``user``, newest first."""
    from ..models import SocialIdentity

    return SocialIdentity.objects.filter(user=user)


def is_own_address(user, email):
    own = str(user.email or '').strip().lower()
    return bool(own) and str(email or '').strip().lower() == own


def disconnect(links, *, always_remember=True):
    """Remove ``links`` and return them. A remembered one signs in again only after it is connected on the profile.

    ``always_remember=False`` leaves out a link whose email is the account's own:
    after a new password its owner signs in with it as before, and somebody else's
    address, or an Apple one that no address could match, stays out.
    """
    from django.db import transaction

    from ..models import RemovedSocialIdentity

    links = list(links)
    with transaction.atomic():
        for link in links:
            if always_remember or not is_own_address(link.user, link.email):
                RemovedSocialIdentity.objects.update_or_create(
                    provider=link.provider, subject=link.subject, defaults={'user': link.user})
            link.delete()
    return links


def unlink_on_password_change(user):
    """Disconnect every account after a new password; returns how many."""
    return len(disconnect(connected_accounts(user), always_remember=False))


def connect(user, provider, claims):
    """Connect a verified provider account to ``user``. Returns ``''`` or an error code.

    A new password disconnects every account, so none is connected by a request that began before it.
    """
    from django.db import IntegrityError, transaction

    from ..models import RemovedSocialIdentity, SocialIdentity
    from .client_apps import still_the_same_account

    existing = SocialIdentity.objects.filter(provider=provider, subject=claims['sub']).first()
    if existing:
        return '' if existing.user_id == user.pk else 'taken'
    if connected_accounts(user).filter(provider=provider).exists():
        return 'already'
    try:
        with transaction.atomic():
            if not still_the_same_account(user):
                return 'state'
            SocialIdentity.objects.create(
                user=user, provider=provider, subject=claims['sub'],
                email=claims['email'] if claims.get('email_verified') else '',
                private_email=bool(claims.get('private_email')),
            )
            RemovedSocialIdentity.objects.filter(provider=provider, subject=claims['sub']).delete()
    except IntegrityError:
        return 'taken'
    return ''


def belongs_to(user, provider, claims):
    """Is this verified provider account one that signs in to ``user``?"""
    return connected_accounts(user).filter(provider=provider, subject=claims['sub']).exists()


def has_another_way_in(user, without=None):
    """Could ``user`` sign in without the link ``without``: with a password, another account or an emailed code?"""
    from ..system.constants import REGISTRATION_METHOD_EMAIL_CODE
    from .registration import (
        EMAIL_CODE_ACCOUNT_ACTIVE, email_code_account, public_registration_available, public_registration_config,
    )

    if user.has_usable_password():
        return True
    others = connected_accounts(user).exclude(pk=getattr(without, 'pk', None)).values_list('provider', flat=True)
    if set(others) & set(available_providers()):
        return True
    if public_registration_config().get('method') != REGISTRATION_METHOD_EMAIL_CODE or not public_registration_available():
        return False
    state, found, _registration = email_code_account(user.email)
    return state == EMAIL_CODE_ACCOUNT_ACTIVE and found.pk == user.pk


def _pending_approval(user):
    from ..models import PublicRegistration
    from ..system.constants import REGISTRATION_STATUS_PENDING_APPROVAL

    return PublicRegistration.objects.filter(user=user, status=REGISTRATION_STATUS_PENDING_APPROVAL).exists()


def resolve(request, provider, claims, *, consent_agreed=False, first_name='', last_name=''):
    """Find, link or create the account for verified ``claims``. Returns an ``Outcome``."""
    from django.db import transaction
    from django.utils import timezone

    from ..models import SocialIdentity
    from .client_apps import still_the_same_account
    from .registration import (
        RegistrationConsentRequired, public_registration_config, registration_consent,
        registration_throttle_allows,
    )

    try:
        user, identity = _existing_user_for(provider, claims)
    except SocialSigninError as exc:
        return Outcome('error', code=exc.code)

    if user is not None:
        if not user.is_active:
            return Outcome('pending' if _pending_approval(user) else 'error', code='inactive')
        if identity is None:
            # Linking by email reaches only ordinary accounts: staff and superusers
            # keep their own password and second factor as the only way in.
            if user.is_staff or user.is_superuser:
                return Outcome('error', code='staff')
            with transaction.atomic():
                # Not one that becomes staff at this moment, either.
                if not still_the_same_account(user):
                    return Outcome('error', code='state')
                SocialIdentity.objects.create(
                    user=user, provider=provider, subject=claims['sub'],
                    email=claims.get('email', ''), private_email=bool(claims.get('private_email')),
                )
            from ..utils import log_audit_event

            log_audit_event(request, 'connected_account_change', 'ACCOUNT_CONNECT', instance=user,
                            model_name='connected account')
        else:
            SocialIdentity.objects.filter(pk=identity.pk).update(last_used_at=timezone.now())
        return Outcome('signin', user=user)

    config = public_registration_config()
    if not config['enabled']:
        return Outcome('error', code='no_account')
    try:
        consent = registration_consent(consent_agreed, config)
    except RegistrationConsentRequired:
        return Outcome('consent')
    if not registration_throttle_allows(request, claims['email']):
        return Outcome('error', code='throttled')

    with transaction.atomic():
        user, registration = create_public_user(
            request, provider, claims,
            first_name=first_name or claims.get('first_name', ''),
            last_name=last_name or claims.get('last_name', ''),
            activation_mode=config['activation_mode'],
            consent=consent,
        )
        SocialIdentity.objects.create(
            user=user, provider=provider, subject=claims['sub'],
            email=claims['email'], private_email=bool(claims.get('private_email')),
        )
    if not user.is_active:
        return Outcome('pending', user=user, created=True)
    return Outcome('signin', user=user, created=True)


def create_public_user(request, provider, claims, *, first_name, last_name, activation_mode, consent):
    """
    A public user whose email the provider has verified. In auto-login mode the
    registration activates (sending ``public_user_activated`` with ``method=provider``);
    otherwise it waits for staff approval.
    """
    from django.contrib.auth import get_user_model

    from ..models import PublicRegistration
    from ..utils import get_client_ip
    from .registration import generate_registration_username

    user = get_user_model()(
        username=generate_registration_username(claims['email']),
        email=claims['email'],
        first_name=first_name[:150],
        last_name=last_name[:150],
        is_active=False,
    )
    user.set_unusable_password()
    user._dlux_public_registration = True
    user.save()
    registration, _token = PublicRegistration.create_for_user(
        user=user,
        email=claims['email'],
        activation_mode=activation_mode,
        ip_address=get_client_ip(request),
        user_agent=request.META.get('HTTP_USER_AGENT', ''),
        consent=consent,
        signup_method=provider,
    )
    registration.mark_verified(request=request)
    user.refresh_from_db(fields=['is_active'])
    return user, registration
