"""What the tests about linked apps share: a site that declares abilities, an app, and its requests."""

import base64
import hashlib
from dataclasses import replace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode

from dlux.auth import app_abilities, identity_check, linked_devices, typed_password
from dlux.client_api import Ability
from dlux.models import ClientApp, DluxNotification, DluxNotificationState

User = get_user_model()

APP_ID = 'com.example.app'
RETURN = f'{APP_ID}:/signin'
VERIFIER = 'v' * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b'=').decode()

SHOP = (
    Ability('people_read', permissions=['auth.view_user']),
    Ability('people_write', permissions=['auth.view_user', 'auth.change_user'], writes=True),
    Ability('groups_read', permissions=['auth.view_group']),
    Ability('own_book', permissions=[]),
    Ability('own_note', permissions=[], writes=True),
)


def declared(*abilities, app='shop'):
    """These abilities instead of the ones on disk, until the patch is stopped."""
    found = {}
    for ability in abilities:
        named = replace(ability)
        object.__setattr__(named, 'full_name', f'{app}.{ability.name}')
        found[named.full_name] = named
    return patch('dlux.client_api._declared', return_value=(found, []))


@override_settings(DLUX_CONFIG={'is_configured': True})
class ClientAppCase(TestCase):
    def setUp(self):
        cache.clear()
        abilities = declared(*SHOP)
        abilities.start()
        self.addCleanup(abilities.stop)
        self.user = User.objects.create_user('sara', 'sara@example.org', 'testpass123')
        self.app = ClientApp.objects.create(name='Phone', app_id=APP_ID)
        self.api = Client(enforce_csrf_checks=True)

    def perm(self, name):
        label, codename = name.split('.')
        return Permission.objects.get(content_type__app_label=label, codename=codename)

    def may(self, *names, user=None):
        """The person gets these permissions."""
        (user or self.user).user_permissions.add(*map(self.perm, names))

    def give(self, *names, app=None):
        """The app gets these abilities on top of the ones it has."""
        app = app or self.app
        return app_abilities.give(app, [*app.abilities, *(f'shop.{name}' for name in names)])

    def take(self, *names):
        return app_abilities.give(self.app, set(self.app.abilities) - {f'shop.{name}' for name in names})

    def sign_in(self, user=None, app=None, **details):
        return linked_devices.sign_in(app or self.app, user or self.user, details)

    def call(self, raw, url='/t/open/', method='get', **extra):
        return getattr(self.api, method)(url, HTTP_AUTHORIZATION=f'Bearer {raw}', **extra)

    def assertRefused(self, response, status, code, **more):
        self.assertEqual((response.status_code, response['Content-Type']), (status, 'application/json'))
        answer = response.json()
        self.assertEqual(answer['error'], code)
        self.assertTrue(answer['error_description'])
        for name, value in more.items():
            self.assertEqual(answer[name], value)

    def works(self, raw):
        """``True``, or the error the app gets for its token."""
        response = self.call(raw, reverse('client_account'))
        return True if response.status_code == 200 else response.json()['error']

    def ask(self, **changes):
        values = {
            'response_type': 'code', 'client_id': self.app.app_id, 'redirect_uri': RETURN,
            'code_challenge': CHALLENGE, 'code_challenge_method': 'S256', 'state': 's1', **changes,
        }
        return f"{reverse('client_authorize')}?{urlencode({k: v for k, v in values.items() if v is not None})}"

    def later(self, **values):
        """The signed-in browser's session, ``values`` changed; it began, and last saw the password, too long ago."""
        session = self.client.session
        session[identity_check.SIGNED_IN_KEY] = {'user': self.user.pk, 'at': 0}
        session.pop(typed_password.SESSION_KEY, None)
        session.update(values)
        session.save()

    def notice(self, title, user=None, read=False, **values):
        item = DluxNotification.objects.create(title=title, message=title, **values)
        DluxNotificationState.objects.create(
            notification=item, user=user or self.user, read_at=timezone.now() if read else None)
        return item

    def told(self, action, user=None):
        return list(DluxNotificationState.objects.filter(
            user=user or self.user, notification__action=f'account_{action}').values_list('notification__message', flat=True))

    def approve(self, user=None, **changes):
        self.client.force_login(user or self.user)
        listed = ' '.join(self.app.abilities)
        response = self.client.post(self.ask(**changes), {'decision': 'allow', 'listed': listed})
        back = self.way_back(response)
        return back['code'], back.get('state', '')

    def way_back(self, response):
        """What the app reads from the address it is called back with."""
        address = response.context['return_url']
        self.assertTrue(address.startswith(f'{RETURN}?') or address.startswith('http://'), address)
        return {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}

    def exchange(self, _code, **changes):
        return self.api.post(reverse('client_token'), {
            'grant_type': 'authorization_code', 'code': _code, 'client_id': self.app.app_id,
            'redirect_uri': RETURN, 'code_verifier': VERIFIER, **changes,
        })
