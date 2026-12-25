"""An app's ID, and where it may be sent back to after a sign-in (``docs/client-apps.md``).

Imports nothing of DjangoLux, so the models can use it.
"""

import re
from ipaddress import ip_address
from urllib.parse import urlencode, urlsplit

APP_ID_LENGTH = 100
LOOPBACK_HOSTS = frozenset({'127.0.0.1', '::1'})
# RFC 8252: an app's own scheme is a domain name in reverse, so it has a dot. That
# also keeps out every scheme a browser acts on (javascript, data, blob, file).
_APP_ID = re.compile(r'[a-z][a-z0-9-]*(\.[a-z0-9-]+)+')
_SAME_COMPUTER = re.compile(r'http://(127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/signin')


def on_this_computer(host):
    """Whether ``host``, with or without a port, is a name that every device gives itself."""
    try:
        name = (urlsplit(f'//{host}').hostname or '').rstrip('.')
    except ValueError:
        return False
    if name == 'localhost' or name.endswith('.localhost'):
        return True
    try:
        return ip_address(name).is_loopback
    except ValueError:
        return False


def clean_app_id(value):
    """The app ID, or ``ValueError``: small letters, digits, dots and hyphens, with at least one dot."""
    text = str(value or '').strip()
    if len(text) > APP_ID_LENGTH or not _APP_ID.fullmatch(text):
        raise ValueError('An app ID is a reversed domain name in small letters, such as com.example.app.')
    return text


def return_address_allowed(app_id, uri):
    """``com.example.app:/signin``, or ``/signin`` on any port of the same computer. Nothing else."""
    if uri == f'{app_id}:/signin':
        return True
    match = _SAME_COMPUTER.fullmatch(uri)
    return bool(match) and int(match.group(2)) < 65536


def return_url(uri, **params):
    values = {name: value for name, value in params.items() if value}
    return f"{uri}?{urlencode(values)}"
