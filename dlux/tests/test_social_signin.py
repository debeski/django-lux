"""Google and Apple sign-in: id_token checks, the relay exchange, linking rules, views, settings."""
import base64
import json
import os
import re
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from dlux.tests.harness import expect_logs, password_typed, setup_test_environment

setup_test_environment()

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape

from dlux.auth import social, typed_password
from dlux.forms import SystemSettingsForm
from dlux.forms.signin import PROVIDER_FIELDS
from dlux.models import PublicRegistration, SocialIdentity, SystemSettings
from dlux.system.constants import (
    REGISTRATION_STATUS_ACTIVATED,
    REGISTRATION_STATUS_PENDING_APPROVAL,
    SETUP_STEP_SECURITY,
)
from dlux.system.signin import normalize_signin_config
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

User = get_user_model()
FIXTURES = Path(__file__).parent / 'fixtures'
GOOGLE_CLIENT = '1234-abc.apps.googleusercontent.com'
APPLE_CLIENT = 'com.example.web'
NONCE = 'n' * 43


def b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def b64url_json(data):
    return b64url(json.dumps(data, separators=(',', ':')).encode())


RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SMALL_RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=1024)
APPLE_KEY = ec.generate_private_key(ec.SECP256R1())
APPLE_PEM = APPLE_KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
).decode()


def jwk(key, kid='k1', **extra):
    numbers = key.public_key().public_numbers()
    return {'kid': kid, 'kty': 'RSA', 'alg': 'RS256', 'use': 'sig',
            'n': b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, 'big')),
            'e': b64url(numbers.e.to_bytes(3, 'big')), **extra}


def keys_columns(*jwks):
    """What the relay's keys operation returns: one list per projected field."""
    return {field: [row.get(field.rsplit('.', 1)[-1]) for row in jwks] for field in social.KEY_FIELDS}


def claims_for(provider='google', **change):
    now = int(time.time())
    base = {
        'iss': 'https://accounts.google.com' if provider == 'google' else 'https://appleid.apple.com',
        'aud': GOOGLE_CLIENT if provider == 'google' else APPLE_CLIENT,
        'sub': '1000001', 'iat': now, 'exp': now + 600, 'nonce': NONCE,
        'email': 'person@example.com', 'email_verified': True,
    }
    base.update(change)
    return {key: value for key, value in base.items() if value is not None}


def sign(claims, key=RSA_KEY, header=None):
    header = header or {'alg': 'RS256', 'kid': 'k1', 'typ': 'JWT'}
    signing_input = f'{b64url_json(header)}.{b64url_json(claims)}'
    signature = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f'{signing_input}.{b64url(signature)}'


def configure(google=True, apple=True):
    record = SystemSettings.load()
    extra = dict(record.extra_config or {})
    extra['signin'] = normalize_signin_config({
        'google': {'enabled': google, 'client_id': GOOGLE_CLIENT,
                   'encrypted_client_secret': social.encrypt_secret('GOCSPX-test-secret')},
        'apple': {'enabled': apple, 'client_id': APPLE_CLIENT, 'team_id': 'TEAM123456', 'key_id': 'KEY1234567',
                  'encrypted_private_key': social.encrypt_secret(APPLE_PEM)},
    })
    record.extra_config = extra
    record.is_configured = True
    record.save()


class IdTokenTests(SimpleTestCase):
    keys = {'k1': jwk(RSA_KEY)}

    def verify(self, token, provider='google', nonce=NONCE, keys=None, now=None):
        client = GOOGLE_CLIENT if provider == 'google' else APPLE_CLIENT
        return social.verify_id_token(token, provider=provider, client_id=client, nonce=nonce,
                                      keys=keys or self.keys, now=now)

    def refused(self, token, code='token', **kwargs):
        with self.assertRaises(social.SocialSigninError) as caught:
            self.verify(token, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_a_genuine_token_passes_for_each_issuer(self):
        self.assertEqual(self.verify(sign(claims_for()))['sub'], '1000001')
        self.assertEqual(self.verify(sign(claims_for(iss='accounts.google.com')))['sub'], '1000001')
        self.assertEqual(self.verify(sign(claims_for('apple')), provider='apple')['sub'], '1000001')

    def test_the_algorithm_must_be_rs256(self):
        body = b64url_json(claims_for())
        self.refused(f"{b64url_json({'alg': 'none', 'kid': 'k1'})}.{body}.")
        self.refused(f"{b64url_json({'alg': 'none', 'kid': 'k1'})}.{body}.c2ln")
        # HS256 keyed with the public modulus: the classic confusion attack.
        import hmac
        header = b64url_json({'alg': 'HS256', 'kid': 'k1'})
        mac = hmac.new(self.keys['k1']['n'].encode(), f'{header}.{body}'.encode(), 'sha256').digest()
        self.refused(f'{header}.{body}.{b64url(mac)}')
        self.refused(sign(claims_for(), header={'alg': 'RS256', 'kid': 'k1', 'crit': ['exp']}))

    def test_the_signature_must_check_against_the_published_key(self):
        self.refused(sign(claims_for(), key=OTHER_RSA_KEY))
        token = sign(claims_for())
        header, _payload, signature = token.split('.')
        self.refused(f"{header}.{b64url_json(claims_for(sub='attacker'))}.{signature}")
        self.refused(sign(claims_for(), key=SMALL_RSA_KEY), keys={'k1': jwk(SMALL_RSA_KEY)})

    def test_an_unknown_key_id_asks_for_fresh_keys(self):
        self.refused(sign(claims_for(), header={'alg': 'RS256', 'kid': 'rotated'}), code='unknown_key')
        self.refused(sign(claims_for(), header={'alg': 'RS256'}), code='unknown_key')

    def test_a_key_published_for_something_else_is_refused(self):
        self.refused(sign(claims_for()), keys={'k1': jwk(RSA_KEY, alg='RS512')})
        self.refused(sign(claims_for()), keys={'k1': jwk(RSA_KEY, use='enc')})

    def test_issuer_audience_and_authorized_party(self):
        self.refused(sign(claims_for(iss='https://evil.example.com')))
        self.refused(sign(claims_for('apple')))  # an Apple token offered as Google's
        self.refused(sign(claims_for(aud='someone-else.apps.googleusercontent.com')))
        self.refused(sign(claims_for(aud=[GOOGLE_CLIENT, 'other'])))
        self.refused(sign(claims_for(aud=[GOOGLE_CLIENT, 'other'], azp='other')))
        self.assertTrue(self.verify(sign(claims_for(aud=[GOOGLE_CLIENT, 'other'], azp=GOOGLE_CLIENT))))

    def test_time_claims(self):
        now = int(time.time())
        self.refused(sign(claims_for(exp=now - social.LEEWAY_SECONDS - 5)))
        self.refused(sign(claims_for(iat=now + social.LEEWAY_SECONDS + 60)))
        self.refused(sign(claims_for(iat=now - social.MAX_TOKEN_AGE_SECONDS - social.LEEWAY_SECONDS - 5, exp=now + 600)))
        self.refused(sign(claims_for(exp=None)))
        self.refused(sign(claims_for(exp='9999999999')))
        self.refused(sign(claims_for(iat=True)))

    def test_nonce_binds_the_token_to_this_sign_in(self):
        self.refused(sign(claims_for(nonce='x' * 43)))
        self.refused(sign(claims_for(nonce=None)))
        self.refused(sign(claims_for()), nonce='another-flow-nonce-value-000000000000000000')

    def test_a_subject_is_required(self):
        self.refused(sign(claims_for(sub=None)))
        self.refused(sign(claims_for(sub='')))
        self.refused(sign(claims_for(sub='s' * 256)))

    def test_malformed_tokens(self):
        for token in (None, '', 'a.b', 'a.b.c.d', '!!.!!.!!', 'x' * (social.MAX_ID_TOKEN_CHARS + 1)):
            with self.subTest(token=str(token)[:20]):
                self.refused(token)

    def test_identity_claims_normalize_email_flags(self):
        apple = social.identity_claims('apple', claims_for(
            'apple', email='Abc@PrivateRelay.AppleID.com', email_verified='true', is_private_email='true'))
        self.assertEqual((apple['email'], apple['email_verified'], apple['private_email']),
                         ('abc@privaterelay.appleid.com', True, True))
        apple = social.identity_claims('apple', claims_for('apple', email_verified='false'))
        self.assertFalse(apple['email_verified'])
        google = social.identity_claims('google', claims_for(email_verified=False, given_name='Ada'))
        self.assertEqual((google['email_verified'], google['private_email'], google['first_name']), (False, False, 'Ada'))


class AppleClientSecretTests(SimpleTestCase):
    def test_the_secret_is_an_es256_jwt_apple_can_check(self):
        secret = social.apple_client_secret(APPLE_PEM, team_id='TEAM123456', key_id='KEY1234567',
                                            client_id=APPLE_CLIENT, now=1_800_000_000)
        header_b64, payload_b64, signature_b64 = secret.split('.')
        pad = lambda part: base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))
        self.assertEqual(json.loads(pad(header_b64)), {'alg': 'ES256', 'kid': 'KEY1234567', 'typ': 'JWT'})
        self.assertEqual(json.loads(pad(payload_b64)), {
            'iss': 'TEAM123456', 'iat': 1_800_000_000, 'exp': 1_800_000_300,
            'aud': 'https://appleid.apple.com', 'sub': APPLE_CLIENT})
        raw = pad(signature_b64)
        self.assertEqual(len(raw), 64)
        der = encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big'))
        APPLE_KEY.public_key().verify(der, f'{header_b64}.{payload_b64}'.encode(), ec.ECDSA(hashes.SHA256()))
        self.assertLessEqual(len(secret), 512)  # Composer's sealed-secret ceiling

    def test_a_key_that_is_not_a_p256_pem_is_refused(self):
        rsa_pem = RSA_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption()).decode()
        for pem in ('', 'not a key', rsa_pem):
            with self.subTest(pem=pem[:10]), self.assertRaises(social.SocialSigninError) as caught:
                social.apple_client_secret(pem, team_id='T', key_id='K', client_id='c')
            self.assertEqual(caught.exception.code, 'config')


class RelayContractTests(SimpleTestCase):
    def test_operations_and_fields_match_what_composer_ships(self):
        spec = {op['name']: op for op in json.loads((FIXTURES / 'relay_signin_ops.json').read_text())['operations']}
        names = set()
        for provider in social.PROVIDERS.values():
            token, keys = spec[provider.token_operation], spec[provider.keys_operation]
            names |= {provider.token_operation, provider.keys_operation}
            self.assertEqual((token['method'], token['auth']), ('POST', {'placement': 'form', 'name': 'client_secret'}))
            self.assertEqual(tuple(token['response']['fields']), social.TOKEN_FIELDS)
            self.assertGreaterEqual(token['response']['field_max'], social.MAX_ID_TOKEN_CHARS)
            self.assertEqual(tuple(keys['response']['fields']), social.KEY_FIELDS)
            self.assertNotIn('auth', keys)
        self.assertEqual(names, set(spec))


class FlowMixin:
    """A configured provider, a fake Composer agent answering the four operations, a client."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        configure()
        # A development host the relay's redirect_uri pattern accepts over http.
        self.client = Client(HTTP_HOST='localhost')
        self.token_claims = {}
        self.agent = self.fake_agent()

    def fake_agent(self):
        from dlux.relay_testing import FakeAgent
        from dlux.updater.runtime import RuntimeStore

        root = tempfile.mkdtemp()
        store = RuntimeStore(root).ensure()
        override = override_settings(DLUX_UPDATE_RUNTIME_ROOT=root)
        override.enable()
        self.addCleanup(override.disable)
        self.keys_served = [jwk(RSA_KEY)]

        def token(provider):
            def handler(params, secret):
                nonce = self.token_claims.get('nonce') or self.current_nonce()
                claims = claims_for(provider, nonce=nonce, **{k: v for k, v in self.token_claims.items() if k != 'nonce'})
                return {'id_token': sign(claims, header=self.token_header)}
            return handler

        self.token_header = None
        handlers = {
            'signin.google.token': token('google'),
            'signin.apple.token': token('apple'),
            'signin.google.keys': lambda params, secret: keys_columns(*self.keys_served),
            'signin.apple.keys': lambda params, secret: keys_columns(*self.keys_served),
        }
        agent = FakeAgent(store, handlers, operations={
            name: {'response': 'json', 'auth': name.endswith('.token'), 'params': []} for name in handlers})
        agent.publish()
        from dlux import relay
        real_submit = relay.submit

        def submit_and_answer(*args, **kwargs):
            ticket = real_submit(*args, **kwargs)
            agent.step()
            return ticket

        patcher = patch('dlux.relay.submit', submit_and_answer)
        patcher.start()
        self.addCleanup(patcher.stop)
        return agent

    def current_nonce(self):
        flow = self.client.session.get(social.FLOW_SESSION_KEY) or {}
        return flow.get('nonce', '')

    def start(self, provider='google'):
        response = self.client.post(reverse('social_start', args=[provider]))
        self.assertEqual(response.status_code, 200, getattr(response, 'content', b'')[:300])
        return parse_qs(urlparse(response.context['provider_url']).query)

    def callback(self, provider='google', state=None, **extra):
        state = state if state is not None else self.client.session[social.FLOW_SESSION_KEY]['state']
        if provider == 'apple':
            posted = Client().post(reverse('social_callback', args=['apple']),
                                   {'state': state, 'code': 'c0de.apple.1', **extra})
            return self.client.get(posted['Location'])
        return self.client.get(reverse('social_callback', args=[provider]), {'state': state, 'code': '4/0Ae-code_1', **extra})

    def sign_in(self, provider='google', **post):
        self.start(provider)
        response = self.callback(provider)
        self.assertRedirects(response, reverse('social_continue', args=[provider]), fetch_redirect_response=False)
        return self.client.post(reverse('social_finish', args=[provider]), post)

    def signed_in_user(self):
        from django.contrib.auth import SESSION_KEY

        pk = self.client.session.get(SESSION_KEY)
        return User.objects.get(pk=pk) if pk else None


@override_settings(DEBUG=True)
class ExchangeTests(FlowMixin, TestCase):
    def test_google_exchange_sends_the_declared_parameters_with_the_secret_sealed(self):
        query = self.start('google')
        self.assertEqual(query['code_challenge_method'], ['S256'])
        flow = self.client.session[social.FLOW_SESSION_KEY]
        self.assertEqual(query['code_challenge'], [social.pkce_challenge(flow['verifier'])])
        self.assertEqual((query['state'], query['nonce'], query['client_id']), ([flow['state']], [flow['nonce']], [GOOGLE_CLIENT]))
        self.callback('google')
        spec = {op['name']: op for op in json.loads((FIXTURES / 'relay_signin_ops.json').read_text())['operations']}
        token_call = next(seen for seen in self.agent.seen if seen['op'] == 'signin.google.token')
        declared = spec['signin.google.token']['params']
        self.assertLessEqual(set(token_call['params']), set(declared))
        self.assertTrue({n for n, rule in declared.items() if rule.get('required', True)} <= set(token_call['params']))
        self.assertEqual(token_call['params']['code_verifier'], flow['verifier'])
        self.assertEqual(token_call['params']['redirect_uri'], 'http://localhost/accounts/social/google/callback/')
        self.assertEqual(token_call['secret'], 'GOCSPX-test-secret')
        import re
        for seen in self.agent.seen:
            for name, value in seen['params'].items():
                self.assertRegex(value, re.compile(spec[seen['op']]['params'][name]['pattern']))

    def test_apple_exchange_sends_a_signed_client_secret_and_no_pkce(self):
        query = self.start('apple')
        self.assertEqual(query['response_mode'], ['form_post'])
        self.assertNotIn('code_challenge', query)
        self.callback('apple')
        token_call = next(seen for seen in self.agent.seen if seen['op'] == 'signin.apple.token')
        self.assertNotIn('code_verifier', token_call['params'])
        header = json.loads(base64.urlsafe_b64decode(token_call['secret'].split('.')[0] + '=='))
        self.assertEqual(header['alg'], 'ES256')

    def test_signing_keys_are_reused_and_refreshed_once_for_a_new_key_id(self):
        user = User.objects.create_user('ada', 'person@example.com', 'pw')
        SocialIdentity.objects.create(user=user, provider='google', subject='1000001')
        self.assertEqual(self.sign_in('google').status_code, 302)
        self.assertEqual(sum(seen['op'] == 'signin.google.keys' for seen in self.agent.seen), 1)
        self.client.logout()
        self.sign_in('google')
        self.assertEqual(sum(seen['op'] == 'signin.google.keys' for seen in self.agent.seen), 1)
        # The provider rotates its key: one refresh finds it.
        self.client.logout()
        self.keys_served = [jwk(RSA_KEY, kid='k2')]
        self.token_header = {'alg': 'RS256', 'kid': 'k2'}
        response = self.sign_in('google')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(sum(seen['op'] == 'signin.google.keys' for seen in self.agent.seen), 2)

    def test_an_unknown_key_after_the_refresh_fails_closed(self):
        self.token_header = {'alg': 'RS256', 'kid': 'nowhere'}
        response = self.sign_in('google')
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.signed_in_user())

    def test_relay_failures_are_reported_without_signing_in(self):
        from dlux import relay

        for code, expected in (('agent', 'relay'), ('timeout', 'relay'), ('provider', 'refused'), ('credentials', 'refused')):
            with self.subTest(code=code), patch('dlux.relay.fetch', side_effect=relay.RelayError(code, 'x')):
                with self.assertRaises(social.SocialSigninError) as caught:
                    social.exchange_code({'provider': 'google', 'code': 'c', 'verifier': 'v' * 43,
                                          'redirect_uri': 'https://x/', 'client_id': GOOGLE_CLIENT, 'nonce': NONCE})
                self.assertEqual(caught.exception.code, expected)

    def test_a_client_id_changed_mid_flow_is_refused(self):
        with self.assertRaises(social.SocialSigninError) as caught:
            social.exchange_code({'provider': 'google', 'code': 'c', 'verifier': 'v' * 43,
                                  'redirect_uri': 'https://x/', 'client_id': 'old-client', 'nonce': NONCE})
        self.assertEqual(caught.exception.code, 'config')


@override_settings(DEBUG=True)
class ViewFlowTests(FlowMixin, TestCase):
    @expect_logs(('django.security.csrf', 'WARNING'), ('django.request', 'WARNING'))
    def test_start_is_post_only_and_csrf_protected(self):
        self.assertEqual(self.client.get(reverse('social_start', args=['google'])).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        with self.modify_settings(MIDDLEWARE={'append': 'django.middleware.csrf.CsrfViewMiddleware'}):
            self.assertEqual(strict.post(reverse('social_start', args=['google'])).status_code, 403)
        self.assertEqual(self.client.post(reverse('social_start', args=['github'])).status_code, 404)

    def test_start_hands_off_with_a_page_not_a_cross_origin_redirect(self):
        # Reported: the button did nothing. form-action 'self' covers the redirect
        # that answers a form post, so a 302 to the provider was refused.
        response = self.client.post(reverse('social_start', args=['google']))
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Location', response)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response['Referrer-Policy'], 'same-origin')
        body = response.content.decode()
        url = response.context['provider_url']
        self.assertTrue(url.startswith('https://accounts.google.com/'))
        self.assertIn('data-dlux-social-redirect', body)
        self.assertIn(f'href="{escape(url)}"', body)
        self.assertRegex(body, r'<script src="[^"]*social_signin\.js[^"]*" nonce=')

    def test_a_disabled_or_unconfigured_provider_does_not_start(self):
        configure(google=False)
        response = self.client.post(reverse('social_start', args=['google']))
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(social.FLOW_SESSION_KEY, self.client.session)

    def test_starts_are_limited_per_address(self):
        with patch.object(social, 'START_IP_LIMIT', 2):
            for _ in range(2):
                self.assertEqual(self.client.post(reverse('social_start', args=['google'])).status_code, 200)
            self.assertEqual(self.client.post(reverse('social_start', args=['google'])).status_code, 429)

    def test_a_wrong_state_is_refused_and_a_spent_state_cannot_be_replayed(self):
        self.start('google')
        state = self.client.session[social.FLOW_SESSION_KEY]['state']
        self.assertEqual(self.callback('google', state='forged').status_code, 400)
        self.assertEqual(self.agent.seen, [])
        self.start('google')
        state = self.client.session[social.FLOW_SESSION_KEY]['state']
        self.assertEqual(self.callback('google', state=state).status_code, 302)
        self.assertEqual(self.callback('google', state=state).status_code, 400)

    def test_a_callback_without_a_started_flow_or_from_another_browser_is_refused(self):
        self.assertEqual(self.client.get(reverse('social_callback', args=['google']),
                                         {'state': 'x', 'code': 'y'}).status_code, 400)
        self.start('google')
        state = self.client.session[social.FLOW_SESSION_KEY]['state']
        other = Client()
        self.assertEqual(other.get(reverse('social_callback', args=['google']), {'state': state, 'code': 'y'}).status_code, 400)

    def test_an_expired_flow_is_refused(self):
        self.start('google')
        session = self.client.session
        flow = session[social.FLOW_SESSION_KEY]
        flow['started_at'] -= social.FLOW_SECONDS + 1
        session[social.FLOW_SESSION_KEY] = flow
        session.save()
        self.assertEqual(self.callback('google', state=flow['state']).status_code, 400)

    def test_a_cancelled_sign_in_says_so(self):
        self.start('google')
        state = self.client.session[social.FLOW_SESSION_KEY]['state']
        response = self.client.get(reverse('social_callback', args=['google']), {'state': state, 'error': 'access_denied'})
        self.assertContains(response, 'Sign-in was cancelled.', status_code=400)

    def test_status_reports_progress_but_never_the_identity(self):
        self.start('google')
        self.callback('google')
        response = self.client.get(reverse('social_status', args=['google']))
        self.assertEqual(response.json(), {'state': 'ready'})
        self.assertNotIn(b'person@example.com', response.content)
        self.assertEqual(Client().get(reverse('social_status', args=['google'])).json(), {'state': 'error'})

    def test_continue_page_waits_with_a_script_and_a_button(self):
        self.start('google')
        flow_session = self.client.session
        with patch('dlux.auth.social.queue_exchange'):
            self.callback('google')
        response = self.client.get(reverse('social_continue', args=['google']))
        self.assertContains(response, 'data-dlux-social-finish')
        self.assertContains(response, 'data-dlux-social-ready="false"')
        self.assertContains(response, 'social_signin.js')
        content = response.content.decode()
        self.assertNotIn('<script>', content)
        self.assertNotIn(' onclick=', content)
        self.assertIn('no-store', response['Cache-Control'])
        self.assertTrue(flow_session)
        # Reported: Continue answered 403. Under 'no-referrer' a browser posts with
        # 'Origin: null'; tests-e2e/social_signin.test.mjs drives the real thing.
        self.assertEqual(response['Referrer-Policy'], 'same-origin')

    def test_finish_before_the_worker_answers_goes_back_to_waiting(self):
        self.start('google')
        with patch('dlux.auth.social.queue_exchange'):
            self.callback('google')
        response = self.client.post(reverse('social_finish', args=['google']))
        self.assertRedirects(response, reverse('social_continue', args=['google']), fetch_redirect_response=False)

    def test_the_claims_are_handed_out_once(self):
        user = User.objects.create_user('ada', 'person@example.com', 'pw')
        SocialIdentity.objects.create(user=user, provider='google', subject='1000001')
        self.start('google')
        self.callback('google')
        flow_id = self.client.session[social.FLOW_SESSION_KEY]['exchange']
        self.client.post(reverse('social_finish', args=['google']))
        self.assertIsNone(social.exchange_result(flow_id))
        self.assertNotIn(social.FLOW_SESSION_KEY, self.client.session)
        self.assertEqual(self.client.post(reverse('social_finish', args=['google'])).status_code, 400)

    def test_next_is_kept_only_when_it_is_local(self):
        user = User.objects.create_user('ada', 'person@example.com', 'pw')
        SocialIdentity.objects.create(user=user, provider='google', subject='1000001')
        self.client.post(reverse('social_start', args=['google']), {'next': 'https://evil.example.com/'})
        self.assertEqual(self.client.session[social.FLOW_SESSION_KEY]['next'], '')
        self.client.post(reverse('social_start', args=['google']), {'next': '/reports/'})
        self.callback('google')
        response = self.client.post(reverse('social_finish', args=['google']))
        self.assertRedirects(response, '/reports/', fetch_redirect_response=False)

    def test_apple_posts_back_without_the_session_and_the_get_claims_it(self):
        self.start('apple')
        state = self.client.session[social.FLOW_SESSION_KEY]['state']
        cookieless = Client(enforce_csrf_checks=True)
        csrf = self.modify_settings(MIDDLEWARE={'append': 'django.middleware.csrf.CsrfViewMiddleware'})
        csrf.enable()
        self.addCleanup(csrf.disable)
        posted = cookieless.post(reverse('social_callback', args=['apple']), {
            'state': state, 'code': 'c0de.apple.1',
            'user': json.dumps({'name': {'firstName': 'Ada', 'lastName': 'Lovelace'}})})
        self.assertEqual(posted.status_code, 302)
        # A second post for the same state cannot replace the held answer.
        cookieless.post(reverse('social_callback', args=['apple']), {'state': state, 'code': 'attacker.code'})
        self.assertNotIn('csrftoken', posted.cookies)
        response = self.client.get(posted['Location'])
        self.assertRedirects(response, reverse('social_continue', args=['apple']), fetch_redirect_response=False)
        token_call = next(seen for seen in self.agent.seen if seen['op'] == 'signin.apple.token')
        self.assertEqual(token_call['params']['code'], 'c0de.apple.1')
        self.assertEqual(self.client.session[social.FLOW_SESSION_KEY]['first_name'], 'Ada')
        # The held answer is claimed once.
        self.assertEqual(self.client.get(posted['Location']).status_code, 400)

    def test_a_resume_with_nothing_held_is_refused_and_google_takes_no_post(self):
        self.assertEqual(self.client.get(reverse('social_callback', args=['apple']), {'resume': 'x'}).status_code, 400)
        self.assertEqual(self.client.post(reverse('social_callback', args=['google']), {'state': 'x'}).status_code, 405)

    def test_buttons_show_only_for_configured_providers_the_relay_offers(self):
        self.assertContains(self.client.get(reverse('login')), 'Continue with Google')
        configure(google=False, apple=True)
        page = self.client.get(reverse('login')).content.decode()
        self.assertNotIn('Continue with Google', page)
        self.assertIn('Continue with Apple', page)
        self.assertIn('form="dlux-social-signin"', page)

    def test_without_the_relay_operations_no_button_shows_even_under_debug(self):
        from dlux.relay_testing import FakeAgent
        from dlux.updater.runtime import RuntimeStore
        from django.conf import settings as dj

        FakeAgent(RuntimeStore(dj.DLUX_UPDATE_RUNTIME_ROOT).ensure(), {'weather.current': lambda p, s: {}}).publish()
        for debug in (False, True):
            with self.subTest(debug=debug), override_settings(DEBUG=debug):
                self.assertNotContains(self.client.get(reverse('login')), 'Continue with')
                self.assertEqual(self.client.post(reverse('social_start', args=['google'])).status_code, 404)


@override_settings(DEBUG=True)
class LinkingTests(FlowMixin, TestCase):
    def enable_registration(self, **change):
        record = SystemSettings.load()
        record.public_registration_enabled = True
        record.registration_throttle_enabled = False
        for key, value in change.items():
            setattr(record, key, value)
        record.save()

    def test_a_linked_identity_signs_in_by_subject_even_after_an_email_change(self):
        user = User.objects.create_user('ada', 'old@example.com', 'pw')
        SocialIdentity.objects.create(user=user, provider='google', subject='1000001')
        self.token_claims = {'email': 'new@example.com'}
        response = self.sign_in('google')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.signed_in_user(), user)
        self.assertIsNotNone(SocialIdentity.objects.get(user=user).last_used_at)

    def test_a_verified_email_links_an_ordinary_account(self):
        user = User.objects.create_user('ada', 'Person@Example.com', 'pw')
        self.sign_in('google')
        self.assertEqual(self.signed_in_user(), user)
        identity = SocialIdentity.objects.get(provider='google', subject='1000001')
        self.assertEqual(identity.user, user)
        self.assertTrue(user.has_usable_password())

    def test_staff_and_superusers_are_never_linked_by_email(self):
        for flags in ({'is_staff': True}, {'is_superuser': True}):
            with self.subTest(flags=flags):
                User.objects.all().delete()
                User.objects.create_user('boss', 'person@example.com', 'pw', **flags)
                self.client.logout()
                response = self.sign_in('google')
                self.assertContains(response, 'This account signs in with its password.', status_code=403)
                self.assertIsNone(self.signed_in_user())
                self.assertFalse(SocialIdentity.objects.exists())

    def test_an_unverified_or_missing_email_neither_links_nor_creates(self):
        self.enable_registration()
        User.objects.create_user('ada', 'person@example.com', 'pw')
        for change in ({'email_verified': False}, {'email': None}):
            with self.subTest(change=change):
                self.client.logout()
                self.token_claims = change
                response = self.sign_in('google')
                self.assertEqual(response.status_code, 403)
                self.assertIsNone(self.signed_in_user())
        self.assertFalse(SocialIdentity.objects.exists())
        self.assertEqual(User.objects.count(), 1)

    def test_an_apple_relay_address_never_links_an_existing_account(self):
        self.enable_registration()
        existing = User.objects.create_user('ada', 'abc@privaterelay.appleid.com', 'pw')
        self.token_claims = {'email': 'abc@privaterelay.appleid.com', 'is_private_email': 'true', 'email_verified': 'true'}
        self.sign_in('apple')
        user = self.signed_in_user()
        self.assertNotEqual(user, existing)
        identity = SocialIdentity.objects.get(provider='apple')
        self.assertTrue(identity.private_email)
        self.assertEqual(identity.user, user)

    def test_an_apple_real_address_links_like_google(self):
        user = User.objects.create_user('ada', 'person@example.com', 'pw')
        self.token_claims = {'email_verified': 'true', 'is_private_email': 'false'}
        self.sign_in('apple')
        self.assertEqual(self.signed_in_user(), user)

    def test_duplicate_emails_are_not_guessed_between(self):
        User.objects.create_user('a1', 'person@example.com', 'pw')
        User.objects.create_user('a2', 'PERSON@example.com', 'pw')
        self.assertEqual(self.sign_in('google').status_code, 403)
        self.assertIsNone(self.signed_in_user())

    def test_an_inactive_account_does_not_sign_in(self):
        user = User.objects.create_user('ada', 'person@example.com', 'pw', is_active=False)
        SocialIdentity.objects.create(user=user, provider='google', subject='1000001')
        self.assertContains(self.sign_in('google'), 'cannot sign in', status_code=403)
        self.assertIsNone(self.signed_in_user())

    def test_without_public_registration_an_unknown_email_gets_no_account(self):
        self.assertContains(self.sign_in('google'), 'There is no account', status_code=403)
        self.assertFalse(User.objects.filter(email='person@example.com').exists())

    def test_a_new_user_is_created_active_with_no_password(self):
        self.enable_registration()
        self.token_claims = {'given_name': 'Ada', 'family_name': 'Lovelace'}
        response = self.sign_in('google')
        self.assertEqual(response.status_code, 302)
        user = self.signed_in_user()
        self.assertEqual((user.email, user.first_name, user.last_name, user.is_active), ('person@example.com', 'Ada', 'Lovelace', True))
        self.assertFalse(user.has_usable_password())
        registration = PublicRegistration.objects.get(user=user)
        self.assertEqual(registration.status, REGISTRATION_STATUS_ACTIVATED)
        self.assertIsNotNone(registration.verified_at)
        self.assertEqual(SocialIdentity.objects.get(user=user).subject, '1000001')

    def test_approval_mode_leaves_the_new_user_waiting(self):
        self.enable_registration(registration_activation_mode='verified_pending_approval')
        response = self.sign_in('google')
        self.assertContains(response, 'waiting for approval')
        self.assertIsNone(self.signed_in_user())
        user = User.objects.get(email='person@example.com')
        self.assertFalse(user.is_active)
        self.assertEqual(PublicRegistration.objects.get(user=user).status, REGISTRATION_STATUS_PENDING_APPROVAL)
        # Signing in again while waiting says so too, and creates nothing new.
        self.client.logout()
        self.assertContains(self.sign_in('google'), 'waiting for approval')
        self.assertEqual(User.objects.count(), 1)

    def test_consent_is_asked_before_a_new_account_and_enforced(self):
        self.enable_registration(registration_require_consent=True, terms_url='https://example.com/terms')
        response = self.sign_in('google')
        self.assertContains(response, 'name="consent"')
        self.assertContains(response, 'https://example.com/terms')
        self.assertEqual(response['Referrer-Policy'], 'same-origin')
        self.assertFalse(User.objects.filter(email='person@example.com').exists())
        response = self.client.post(reverse('social_finish', args=['google']), {'consent_step': '1'})
        self.assertContains(response, 'You must agree to continue.')
        self.assertFalse(User.objects.filter(email='person@example.com').exists())
        response = self.client.post(reverse('social_finish', args=['google']), {'consent_step': '1', 'consent': 'on'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.signed_in_user().email, 'person@example.com')

    def test_the_consent_step_links_a_pasted_policy_page(self):
        self.enable_registration(registration_require_consent=True, terms_text={'en': 'Be kind.'})
        response = self.sign_in('google')
        self.assertContains(response, 'name="consent"')
        self.assertContains(response, 'href="/policies/terms/"')

    def test_consent_is_not_asked_of_an_existing_account(self):
        self.enable_registration(registration_require_consent=True)
        user = User.objects.create_user('ada', 'person@example.com', 'pw')
        self.sign_in('google')
        self.assertEqual(self.signed_in_user(), user)

    def record_activations(self):
        from dlux.signals import public_user_activated

        calls = []

        def receiver(sender, user, method, registration, request, **kwargs):
            calls.append((user.pk, method, registration.pk, request is not None))

        public_user_activated.connect(receiver, weak=False, dispatch_uid='test-social-activated')
        self.addCleanup(public_user_activated.disconnect, dispatch_uid='test-social-activated')
        return calls

    def test_a_new_user_records_the_provider_and_activates_once(self):
        self.enable_registration()
        calls = self.record_activations()
        self.sign_in('google')
        user = self.signed_in_user()
        registration = PublicRegistration.objects.get(user=user)
        self.assertEqual(registration.signup_method, 'google')
        self.assertIsNotNone(registration.activated_at)
        self.assertIsNone(registration.consented_at)
        self.assertEqual(calls, [(user.pk, 'google', registration.pk, True)])
        # A later sign-in uses the linked identity and sends nothing.
        self.client.logout()
        self.sign_in('google')
        self.assertEqual(self.signed_in_user(), user)
        self.assertEqual(len(calls), 1)

    def test_agreeing_records_the_consent_time_and_policy_version(self):
        self.enable_registration(registration_require_consent=True, registration_policy_version='terms-4')
        calls = self.record_activations()
        self.sign_in('apple')
        self.assertEqual(calls, [])
        self.client.post(reverse('social_finish', args=['apple']), {'consent_step': '1', 'consent': 'on'})
        registration = PublicRegistration.objects.get(email='person@example.com')
        self.assertIsNotNone(registration.consented_at)
        self.assertEqual(registration.consent_policy_version, 'terms-4')
        self.assertEqual(registration.signup_method, 'apple')
        self.assertEqual([call[1] for call in calls], ['apple'])

    def test_approval_mode_activates_only_when_staff_approve(self):
        self.enable_registration(registration_activation_mode='verified_pending_approval')
        calls = self.record_activations()
        self.sign_in('google')
        self.assertEqual(calls, [])
        registration = PublicRegistration.objects.get(email='person@example.com')
        self.assertIsNone(registration.activated_at)
        staff = User.objects.create_user('staff', 'staff@example.com', 'pw', is_staff=True)
        registration.approve(staff)
        self.assertEqual([call[1] for call in calls], ['google'])
        self.assertTrue(User.objects.get(email='person@example.com').is_active)

    def test_linking_an_existing_account_sends_no_activation(self):
        User.objects.create_user('ada', 'person@example.com', 'pw')
        calls = self.record_activations()
        self.sign_in('google')
        self.assertEqual(calls, [])
        self.assertFalse(PublicRegistration.objects.exists())

    def test_a_second_factor_still_applies(self):
        user = User.objects.create_user('ada', 'person@example.com', 'pw')
        SocialIdentity.objects.create(user=user, provider='google', subject='1000001')
        profile = user.profile
        profile.is_email_2fa_enabled = True
        profile.save()
        with patch('dlux.views.twofa.prepare_login_2fa_challenge') as challenge:
            response = self.sign_in('google')
        self.assertRedirects(response, reverse('verify_otp_login'), fetch_redirect_response=False)
        challenge.assert_called_once()
        self.assertIsNone(self.signed_in_user())


SIGNIN_OPERATIONS = ('signin.google.token', 'signin.google.keys', 'signin.apple.token', 'signin.apple.keys')


class SettingsTests(TestCase):
    BASE = {'system_names': '{"en":"System","ar":"System"}', 'home_url': '/dashboard/',
            'default_language': 'en', 'default_theme': 'light', 'allowed_themes': ['light'],
            'languages': '{}', 'translations_override': '{}', 'sidebar_config': '{"enabled":true,"entries":[]}'}

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = User.objects.create_superuser(username='signin-admin', password='test-password')
        record = SystemSettings.load()
        record.is_configured = True
        record.extra_config = {'app': {'crm': {'keep': 7}}}
        record.save()
        self.publish_relay(SIGNIN_OPERATIONS)

    def publish_relay(self, names):
        from dlux.relay_testing import FakeAgent
        from dlux.updater.runtime import RuntimeStore

        root = tempfile.mkdtemp()
        override = override_settings(DLUX_UPDATE_RUNTIME_ROOT=root)
        override.enable()
        self.addCleanup(override.disable)
        FakeAgent(RuntimeStore(root).ensure(), {name: (lambda p, s: {}) for name in names}).publish()
        cache.clear()

    def form(self, data, step=SETUP_STEP_SECURITY):
        request = RequestFactory().get('/?step=' + str(step))
        request.user = self.admin
        request.session = {typed_password.SESSION_KEY: {'user': self.admin.pk, 'at': time.time()}}
        return SystemSettingsForm(data={**self.BASE, **data}, instance=SystemSettings.load(), request=request)

    def save(self, data, step=SETUP_STEP_SECURITY):
        form = self.form(data, step)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        return normalize_signin_config((SystemSettings.load().extra_config or {}).get('signin'))

    def full(self, **change):
        return {'signin_google_enabled': 'on', 'signin_google_client_id': GOOGLE_CLIENT,
                'signin_google_client_secret': 'GOCSPX-test-secret',
                'signin_apple_enabled': 'on', 'signin_apple_client_id': APPLE_CLIENT,
                'signin_apple_team_id': 'TEAM123456', 'signin_apple_key_id': 'KEY1234567',
                'signin_apple_private_key': APPLE_PEM, **change}

    def test_secrets_are_stored_encrypted_kept_when_blank_and_never_rendered(self):
        config = self.save(self.full())
        self.assertNotIn('GOCSPX', json.dumps(config))
        self.assertEqual(social.decrypt_secret(config['google']['encrypted_client_secret']), 'GOCSPX-test-secret')
        self.assertEqual(social.decrypt_secret(config['apple']['encrypted_private_key']), APPLE_PEM.strip())
        self.assertEqual(SystemSettings.load().extra_config['app'], {'crm': {'keep': 7}})
        config = self.save(self.full(signin_google_client_secret='', signin_apple_private_key=''))
        self.assertEqual(social.decrypt_secret(config['google']['encrypted_client_secret']), 'GOCSPX-test-secret')
        self.assertTrue(social.provider_configured('apple', config))
        html = self.form({}).as_p()
        self.assertNotIn('GOCSPX', html)
        self.assertNotIn('PRIVATE KEY', html)
        self.assertNotIn(config['google']['encrypted_client_secret'], html)

    def test_without_the_relay_operations_the_switches_are_disabled_and_keep_what_is_stored(self):
        self.save(self.full())
        self.publish_relay(['signin.google.token', 'signin.google.keys'])
        form = self.form({})
        self.assertFalse(form.fields['signin_google_enabled'].disabled)
        self.assertTrue(form.fields['signin_apple_enabled'].disabled)
        self.assertIn('Composer 1.12.4', str(form.fields['signin_apple_enabled'].dlux_lock_reason))
        self.assertIn('disabled', form['signin_apple_enabled'].as_widget())
        # Reported: no tooltip said why, and the provider's fields stayed editable.
        for name in ('signin_apple_client_id', 'signin_apple_team_id', 'signin_apple_key_id', 'signin_apple_private_key'):
            self.assertTrue(form.fields[name].disabled, name)
        for name in ('signin_google_client_id', 'signin_google_client_secret'):
            self.assertFalse(form.fields[name].disabled, name)
        from django.template import Context, Template
        html = Template('{% load crispy_forms_tags %}{% crispy form %}').render(Context({'form': form}))
        start = html.index("data-dlux-settings-toggle-field='signin_apple_enabled'")
        self.assertIn('data-dlux-tooltip=', html[start:html.index('>', start)])
        self.assertIn('Composer 1.12.4', html[start:html.index('>', start)])
        config = self.save({**self.full(signin_google_client_secret='', signin_apple_private_key=''),
                            'signin_apple_client_id': 'com.example.other'})
        self.assertEqual(config['apple']['client_id'], APPLE_CLIENT)
        kept = self.full(signin_google_client_secret='', signin_apple_private_key='')
        config = self.save({**kept, 'signin_google_enabled': '', 'signin_apple_enabled': ''})
        self.assertFalse(config['google']['enabled'])
        self.assertTrue(config['apple']['enabled'])
        self.publish_relay([])
        config = self.save({**kept, 'signin_apple_enabled': ''})
        self.assertFalse(config['google']['enabled'])
        self.assertTrue(config['apple']['enabled'])

    def step_html(self, data=None):
        from django.template import Context, Template

        request = RequestFactory().get('/?step=' + str(SETUP_STEP_SECURITY))
        request.user = self.admin
        form = SystemSettingsForm(instance=SystemSettings.load(), request=request) if data is None else self.form(data)
        if data is not None:
            self.assertFalse(form.is_valid())
        return Template('{% load crispy_forms_tags %}{% crispy form %}').render(Context({'form': form}))

    def wrappers(self, html):
        """``{field: attributes of the wrapper that greys it}`` for every field of both providers."""
        found = {}
        for name in [name for names in PROVIDER_FIELDS.values() for name in names if not name.endswith('_enabled')]:
            before = html[:html.index(f'id="div_id_{name}"')]
            found[name] = re.findall(r'<div([^>]*)>', before)[-1]
            self.assertIn('dlux-dependent-settings', found[name], name)
        return found

    def test_each_provider_s_fields_follow_its_own_switch_from_the_first_paint(self):
        for google in (False, True):
            for apple in (False, True):
                with self.subTest(google=google, apple=apple):
                    self.save(self.full())
                    on = {'google': google, 'apple': apple}
                    self.save({f'signin_{provider}_enabled': 'on' for provider in on if on[provider]} | {
                        name: value for name, value in self.full().items() if on[name.split('_')[1]] and not name.endswith('_enabled')})
                    html = self.step_html()
                    for name, attributes in self.wrappers(html).items():
                        provider = name.split('_')[1]
                        self.assertIn(f'data-settings-needs-switch="signin_{provider}_enabled"', attributes, name)
                        self.assertEqual('is-disabled' in attributes, not on[provider], name)
                        self.assertIn(f'aria-disabled="{"false" if on[provider] else "true"}"', attributes, name)
                    # Registered with the provider before the switch goes on, so never greyed.
                    self.assertEqual(html.count('data-signin-redirect-uri'), 2)
                    self.assertEqual(html.count('data-settings-needs-switch="signin_'), 6)

    def test_a_refused_save_paints_the_fields_by_the_switch_as_posted(self):
        attributes = self.wrappers(self.step_html({'signin_google_enabled': 'on'}))
        self.assertNotIn('is-disabled', attributes['signin_google_client_id'])
        self.assertIn('is-disabled', attributes['signin_apple_client_id'])

    def test_fields_locked_by_a_missing_relay_say_why_and_do_not_follow_the_switch(self):
        self.save(self.full())
        self.publish_relay(['signin.google.token', 'signin.google.keys'])
        for name, attributes in self.wrappers(self.step_html()).items():
            apple = name.startswith('signin_apple_')
            # Following a switch stored as on, the page's script would unlock them.
            self.assertEqual('data-settings-needs-switch' in attributes, not apple, name)
            self.assertEqual('Composer 1.12.4' in attributes, apple, name)
            self.assertEqual('is-disabled' in attributes, apple, name)

    def test_switching_on_needs_every_field(self):
        form = self.form({'signin_google_enabled': 'on', 'signin_apple_enabled': 'on'})
        self.assertFalse(form.is_valid())
        for name in ('signin_google_client_id', 'signin_google_client_secret', 'signin_apple_client_id',
                     'signin_apple_team_id', 'signin_apple_key_id', 'signin_apple_private_key'):
            self.assertIn(name, form.errors)

    def test_bad_values_are_refused(self):
        form = self.form(self.full(signin_apple_private_key='-----BEGIN PRIVATE KEY-----\nnope\n-----END PRIVATE KEY-----',
                                   signin_apple_team_id='team', signin_google_client_id='has space'))
        self.assertFalse(form.is_valid())
        self.assertEqual(set(form.errors) & {'signin_apple_private_key', 'signin_apple_team_id', 'signin_google_client_id'},
                         {'signin_apple_private_key', 'signin_apple_team_id', 'signin_google_client_id'})

    def test_switching_off_keeps_the_rest_and_other_steps_leave_it_alone(self):
        before = self.save(self.full())
        self.assertTrue(before['google']['encrypted_client_secret'] and before['apple']['encrypted_private_key'])
        config = self.save({})
        self.assertFalse(config['google']['enabled'] or config['apple']['enabled'])
        self.assertEqual(config, {
            'google': {**before['google'], 'enabled': False}, 'apple': {**before['apple'], 'enabled': False}})
        self.save(self.full(signin_google_client_secret='', signin_apple_private_key=''))
        from dlux.system.constants import SETUP_STEP_EXTRAS
        config = self.save({}, step=SETUP_STEP_EXTRAS)
        self.assertTrue(config['google']['enabled'] and config['apple']['enabled'])

    def test_exports_carry_no_secret_and_imports_keep_the_stored_ones(self):
        self.save(self.full())
        exported = export_system_settings_payload()
        text = json.dumps(exported)
        self.assertNotIn('encrypted_client_secret', text)
        self.assertNotIn('encrypted_private_key', text)
        self.assertEqual(exported['settings']['extra_config']['signin']['google']['client_id'], GOOGLE_CLIENT)
        payload = {'extra_config': {'signin': {'google': {'enabled': True, 'client_id': 'other.apps.googleusercontent.com',
                                                          'encrypted_client_secret': 'planted'}}}}
        record = SystemSettings.load()
        apply_system_settings_import(record, payload)
        record.save()
        config = normalize_signin_config(SystemSettings.load().extra_config['signin'])
        self.assertEqual(config['google']['client_id'], 'other.apps.googleusercontent.com')
        self.assertEqual(social.decrypt_secret(config['google']['encrypted_client_secret']), 'GOCSPX-test-secret')

    def environment(self, **values):
        patcher = patch.dict(os.environ, {f'DLUX_{name}': value for name, value in values.items()})
        patcher.start()
        self.addCleanup(patcher.stop)

    def key_file(self, text=APPLE_PEM):
        path = os.path.join(tempfile.mkdtemp(), 'signin-apple.p8')
        with open(path, 'w', encoding='ascii') as handle:
            handle.write(text)
        return path

    def test_what_is_stored_wins_and_the_page_names_the_server_value(self):
        self.save(self.full())
        self.environment(GOOGLE_ID='env.apps.googleusercontent.com', GOOGLE_SECRET='GOCSPX-env-secret')
        config = social.signin_config()
        self.assertEqual(config['google']['client_id'], GOOGLE_CLIENT)
        self.assertEqual(social.client_secret('google', config['google']), 'GOCSPX-test-secret')
        form = self.form({})
        for name, variable in (('signin_google_client_id', 'DLUX_GOOGLE_ID'),
                               ('signin_google_client_secret', 'DLUX_GOOGLE_SECRET')):
            self.assertFalse(form.fields[name].disabled, name)
            self.assertIn(variable, form.fields[name].help_text)
            self.assertIn('only while this field is empty', form.fields[name].help_text)
        html = form.as_p()
        self.assertNotIn('env.apps.googleusercontent.com', html)
        self.assertNotIn('GOCSPX', html)
        for text in (json.dumps(export_system_settings_payload()), json.dumps(SystemSettings.load().extra_config)):
            self.assertNotIn('env.apps', text)
            self.assertNotIn('env-secret', text)

    def test_the_server_value_fills_an_empty_field_and_clearing_hands_back_to_it(self):
        self.save(self.full())
        self.environment(GOOGLE_ID='env.apps.googleusercontent.com', GOOGLE_SECRET='GOCSPX-env-secret')
        self.assertIn('data-signin-secret-remove=', self.render_with(RequestFactory().get('/?step=' + str(SETUP_STEP_SECURITY))))
        answer = self.remove('google').json()
        self.assertIn('DLUX_GOOGLE_SECRET in .env is used', answer['help'])
        self.assertEqual(answer['message'], 'The saved secret is removed.')
        stored = self.save(self.full(signin_google_client_id='', signin_google_client_secret='',
                                     signin_apple_private_key=''))
        self.assertEqual(stored['google']['client_id'], '')
        self.assertEqual(stored['google']['encrypted_client_secret'], '')
        self.assertTrue(stored['apple']['encrypted_private_key'], 'the other provider keeps its secret')
        config = social.signin_config()
        self.assertEqual(config['google']['client_id'], 'env.apps.googleusercontent.com')
        self.assertEqual(social.client_secret('google', config['google']), 'GOCSPX-env-secret')
        form = self.form({})
        self.assertIn('is used', form.fields['signin_google_client_id'].help_text)
        self.assertEqual(form.initial['signin_google_client_id'], '', 'the server value is never shown in the field')

    def test_clearing_a_secret_with_nothing_on_the_server_asks_for_one(self):
        self.save(self.full())
        answer = self.remove('google').json()
        self.assertIn('stays hidden until a new secret is entered', answer['message'])
        self.assertNotIn('google', social.available_providers())
        form = self.form(self.full(signin_google_client_secret='', signin_apple_private_key=''))
        self.assertFalse(form.is_valid())
        self.assertIn('signin_google_client_secret', form.errors)

    def test_the_environment_alone_is_enough_to_switch_both_on(self):
        self.environment(GOOGLE_ID=GOOGLE_CLIENT, GOOGLE_SECRET='GOCSPX-env-secret',
                         APPLE_ID=APPLE_CLIENT, APPLE_TEAM='TEAM123456', APPLE_KEY_ID='KEY1234567',
                         APPLE_KEY_FILE=self.key_file())
        self.assertEqual(social.available_providers(), [])
        stored = self.save({'signin_google_enabled': 'on', 'signin_apple_enabled': 'on'})
        self.assertEqual(stored['google'], {'enabled': True, 'client_id': '', 'encrypted_client_secret': ''})
        self.assertFalse(stored['apple']['client_id'] or stored['apple']['encrypted_private_key'])
        self.assertEqual(social.available_providers(), ['google', 'apple'])
        self.assertTrue(social.client_secret('apple', social.signin_config()['apple']))

    def test_a_bad_server_value_in_use_is_named_and_a_stored_value_wins_over_it(self):
        cases = {
            'GOOGLE_ID': ('has space', 'google', 'invalid'),
            'APPLE_TEAM': ('zz-not-a-team', 'apple', 'invalid'),
            'APPLE_KEY_FILE': ('/nowhere/signin-apple.p8', 'apple', 'file'),
        }
        good = {'DLUX_GOOGLE_ID': GOOGLE_CLIENT, 'DLUX_GOOGLE_SECRET': 'GOCSPX-env-secret',
                'DLUX_APPLE_ID': APPLE_CLIENT, 'DLUX_APPLE_TEAM': 'TEAM123456',
                'DLUX_APPLE_KEY_ID': 'KEY1234567', 'DLUX_APPLE_KEY_FILE': self.key_file()}
        for name, (value, provider, code) in cases.items():
            with self.subTest(name=name), patch.dict(os.environ, {**good, f'DLUX_{name}': value}):
                # Nothing stored: the server's values are used, so a bad one is named and that sign-in stays off.
                SystemSettings.objects.filter(pk=SystemSettings.load().pk).update(extra_config={})
                cache.clear()
                self.save({'signin_google_enabled': 'on', 'signin_apple_enabled': 'on'})
                self.assertEqual(social.environment_problems(provider), [(f'DLUX_{name}', code)])
                self.assertNotIn(provider, social.available_providers())
                html = self.render_with(RequestFactory().get('/?step=' + str(SETUP_STEP_SECURITY)))
                self.assertIn(f"data-signin-problem='{provider}'", html)
                self.assertNotIn(value, html)
                # A value stored in System Settings wins, and the server's bad value no longer matters.
                self.save(self.full())
                self.assertEqual(social.environment_problems(provider), [])
                self.assertIn(provider, social.available_providers())
        with patch.dict(os.environ, {'DLUX_APPLE_KEY_FILE': self.key_file('not a key')}):
            self.save(self.full())
            self.remove('apple')
            config = self.save(self.full(signin_apple_private_key='', signin_google_client_secret=''))
            self.assertEqual(config['apple']['encrypted_private_key'], '')
            self.assertEqual(social.environment_problems('apple'), [('DLUX_APPLE_KEY_FILE', 'key')])
            with self.assertRaises(social.SocialSigninError):
                social.client_secret('apple', social.signin_config()['apple'])

    def test_what_the_doctor_says(self):
        from types import SimpleNamespace

        from dlux.doctor import _check_social_signin as check

        ctx = SimpleNamespace(db_available=True)
        self.assertEqual(check(ctx).status, 'skipped')
        self.save(self.full())
        self.assertEqual(check(ctx).status, 'ok')
        self.environment(APPLE_KEY_FILE='/nowhere/signin-apple.p8')
        self.assertEqual(check(ctx).status, 'ok', 'the stored key wins, so the server file is not used')
        self.remove('apple')
        result = check(ctx)
        self.assertEqual(result.status, 'warning')
        self.assertIn('Apple: the file named by DLUX_APPLE_KEY_FILE', result.detail)
        self.assertNotIn('Google', result.detail)
        self.assertEqual(check(SimpleNamespace(db_available=False)).status, 'skipped')

    def test_only_web_and_the_worker_get_the_values(self):
        from pathlib import Path

        import dlux
        from dlux.system.signin import ENVIRONMENT

        template = (Path(dlux.__file__).parent / 'scaffold/templates/project/compose.yml.tmpl').read_text(encoding='utf-8')
        services = re.split(r'(?m)^  (?=[a-z-]+:$)', template)
        for variables in ENVIRONMENT.values():
            for variable in variables.values():
                carriers = [part.split(':')[0] for part in services if f'{variable}: ${{{variable}:-}}' in part]
                self.assertEqual(carriers, ['web', 'worker'], variable)

    def render_with(self, request):
        from crispy_forms.utils import render_crispy_form

        request.user = self.admin
        form = SystemSettingsForm(instance=SystemSettings.load(), request=request)
        return render_crispy_form(form)

    def remove(self, provider, user=None):
        client = Client()
        client.force_login(user or self.admin)
        password_typed(client)
        return client.post(reverse('signin_secret_remove', args=[provider]))

    def test_a_trash_icon_follows_each_saved_secret_field(self):
        step = '/?step=' + str(SETUP_STEP_SECURITY)
        html = self.render_with(RequestFactory().get(step))
        self.assertNotIn('data-signin-secret-remove', html)
        self.save(self.full())
        html = self.render_with(RequestFactory().get(step))
        for provider, name in (('google', 'signin_google_client_secret'), ('apple', 'signin_apple_private_key')):
            url = reverse('signin_secret_remove', args=[provider])
            self.assertEqual(html.count(f"data-signin-secret-remove='{url}'"), 1, provider)
            field = html[html.index(f'id="id_{name}"'):]
            # Rendered right after its own field, for the script to move inside it.
            self.assertNotIn('id="div_id_', field[:field.index('data-signin-secret-remove')])
            self.assertEqual(html.count(f'id="div_id_{name}"'), 1, 'a plain field, as the settings styles know it')
        self.assertEqual(html.count("class='dlux-secret-remove'"), 2)
        self.assertNotIn('btn-outline-danger', html)
        self.assertEqual(html.count("data-dlux-tooltip='Remove the saved secret'"), 2)
        self.assertNotIn('secret_clear', html)
        self.assertNotIn('private_key_clear', html)
        # A field the page greys out (no relay for it) shows no button.
        self.publish_relay(['signin.google.token', 'signin.google.keys'])
        html = self.render_with(RequestFactory().get(step))
        self.assertEqual(html.count('data-signin-secret-remove'), 1)

    def test_removing_a_secret_takes_one_post_and_touches_nothing_else(self):
        before = self.save(self.full())
        response = self.remove('google')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(before['google']['encrypted_client_secret'], response.content.decode())
        self.assertNotIn('GOCSPX', response.content.decode())
        after = normalize_signin_config(SystemSettings.load().extra_config['signin'])
        self.assertEqual(after['google']['encrypted_client_secret'], '')
        self.assertEqual({**after['google'], 'encrypted_client_secret': 'x'},
                         {**before['google'], 'encrypted_client_secret': 'x'})
        self.assertEqual(after['apple'], before['apple'])
        self.assertEqual(SystemSettings.load().extra_config['app'], {'crm': {'keep': 7}})
        self.assertEqual(self.remove('google').status_code, 200, 'nothing left to remove is not an error')

    def test_the_removal_is_logged_without_the_secret(self):
        from dlux.models import ActivityLog

        before = self.save(self.full())
        ActivityLog.objects.all().delete()
        self.remove('apple')
        self.assertEqual([entry.action for entry in ActivityLog.objects.exclude(action='LOGIN')], ['UPDATE'])
        entries = list(ActivityLog.objects.filter(action='UPDATE'))
        self.assertEqual(entries[0].user, self.admin)
        self.assertEqual(entries[0].details, {'signin_apple_private_key': {'old': '********', 'new': ''}})
        self.assertNotIn(before['apple']['encrypted_private_key'], json.dumps(entries[0].details))

    def test_only_a_superuser_can_remove_and_only_by_post(self):
        self.save(self.full())
        url = reverse('signin_secret_remove', args=['google'])
        staff = User.objects.create_user(username='signin-staff', password='test-password', is_staff=True)
        self.assertEqual(self.remove('google', user=staff).status_code, 403)
        self.assertEqual(Client().post(url).status_code, 302)
        client = Client()
        client.force_login(self.admin)
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(reverse('signin_secret_remove', args=['github'])).status_code, 404)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.admin)
        with self.modify_settings(MIDDLEWARE={'append': 'django.middleware.csrf.CsrfViewMiddleware'}):
            self.assertEqual(strict.post(url).status_code, 403)
        stored = normalize_signin_config(SystemSettings.load().extra_config['signin'])
        self.assertTrue(stored['google']['encrypted_client_secret'], 'still stored after every refused request')

    @override_settings(ALLOWED_HOSTS=['*'])
    def test_the_full_redirect_uris_are_shown_from_the_open_address(self):
        request = RequestFactory().get('/?step=' + str(SETUP_STEP_SECURITY), secure=True, HTTP_HOST='App.Example.com')
        html = self.render_with(request)
        self.assertIn("value='https://app.example.com/accounts/social/google/callback/'", html)
        self.assertIn("value='https://app.example.com/accounts/social/apple/callback/'", html)
        self.assertEqual(html.count('data-signin-copy'), 2)
        self.assertNotIn('is not https', html)
        self.assertNotIn('not a public domain', html)

    @override_settings(ALLOWED_HOSTS=['*'])
    def test_a_plain_http_or_local_address_is_warned_about(self):
        request = RequestFactory().get('/?step=' + str(SETUP_STEP_SECURITY), HTTP_HOST='192.168.1.20:8088')
        html = self.render_with(request)
        self.assertIn("value='http://192.168.1.20:8088/accounts/social/google/callback/'", html)
        self.assertEqual(html.count('is not https'), 2)
        self.assertEqual(html.count('not a public domain'), 2)

    def test_redirect_uri_warnings(self):
        from dlux.system.signin import redirect_uri_warnings

        cases = {
            'https://app.example.com/accounts/social/google/callback/': [],
            'https://portal.example.org/x/': [],
            'http://app.example.com/x/': ['not_https'],
            'http://localhost:8000/x/': ['not_https', 'not_public'],
            'https://10.0.0.5/x/': ['not_public'],
            'https://[::1]/x/': ['not_public'],
            'https://intranet/x/': ['not_public'],
            'https://server.local/x/': ['not_public'],
            'https://app.localhost/x/': ['not_public'],
        }
        for uri, expected in cases.items():
            with self.subTest(uri=uri):
                self.assertEqual(redirect_uri_warnings(uri), expected)

    def test_every_new_string_exists_in_english_and_arabic(self):
        from dlux.translations.strings import ar, en

        keys = {key for key in en.STRINGS if key.startswith(('social_', 'signin_', 'form_sys_signin_', 'help_sys_signin_'))}
        self.assertGreater(len(keys), 30)
        self.assertEqual(keys - set(ar.STRINGS), set())
