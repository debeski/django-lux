"""Where an app may be sent back to after its sign-in (``docs/client-apps.md``).

Imports nothing of DjangoLux, so the models can use it.
"""

import re
from urllib.parse import urlencode, urlsplit

REDIRECT_URI_LENGTH = 500
LOOPBACK_HOSTS = frozenset({'127.0.0.1', '::1'})
# RFC 8252: an app's own scheme is a domain name in reverse, so it has a dot. That
# also keeps out every scheme a browser acts on (javascript, data, blob, file).
_APP_SCHEME = re.compile(r'^[a-z][a-z0-9-]*(\.[a-z0-9-]+)+$')


class ReturnAddressError(ValueError):
    """``reason`` names the rule that was broken; forms have a text for each."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def clean_redirect_uri(uri):
    """The return address if an app may have it; ``ReturnAddressError`` says why not."""
    text = str(uri or '').strip()
    if not text or len(text) > REDIRECT_URI_LENGTH:
        raise ReturnAddressError('length', f"A return address has 1 to {REDIRECT_URI_LENGTH} characters.")
    if not text.isascii() or any(char.isspace() or ord(char) < 32 or char in '\\<>"\'' for char in text):
        raise ReturnAddressError('characters', f"{text!r} has characters a return address cannot have.")
    try:
        parts = urlsplit(text)
        host = parts.hostname
        parts.port  # Raises for a bad port.
    except ValueError as exc:
        raise ReturnAddressError('address', f"{text!r} is not an address.") from exc
    if parts.fragment or '#' in text:
        raise ReturnAddressError('fragment', f"{text!r} has a fragment (#).")
    if parts.username is not None or parts.password is not None:
        raise ReturnAddressError('user', f"{text!r} has a user name in it.")
    if parts.scheme == 'https':
        if not host:
            raise ReturnAddressError('host', f"{text!r} has no host.")
    elif parts.scheme == 'http':
        if host not in LOOPBACK_HOSTS:
            raise ReturnAddressError('http', f"{text!r}: http is only for an app on the same computer (http://127.0.0.1/…).")
    elif not _APP_SCHEME.match(parts.scheme):
        raise ReturnAddressError('scheme', f"{text!r}: an app's own scheme is a reversed domain name, such as com.example.app:/signin.")
    return text


def redirect_uri_allowed(app, uri):
    """Exactly one of the app's addresses; on 127.0.0.1 the port is the app's to choose."""
    try:
        if clean_redirect_uri(uri) != uri:
            return False
    except ValueError:
        return False
    if uri in app.redirect_uris:
        return True
    given = urlsplit(uri)
    if given.scheme != 'http':
        return False
    return any(
        (known.scheme, known.hostname, known.path, known.query)
        == (given.scheme, given.hostname, given.path, given.query)
        for known in map(urlsplit, app.redirect_uris)
    )


def return_url(uri, **params):
    values = {name: value for name, value in params.items() if value}
    return f"{uri}{'&' if '?' in uri else '?'}{urlencode(values)}"
