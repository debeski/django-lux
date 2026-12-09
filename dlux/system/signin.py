"""Google and Apple sign-in configuration: import-safe defaults and validation.

Stored in ``SystemSettings.extra_config['signin']`` and edited in the Access &
Security step. Secrets are kept encrypted (``dlux.auth.social``) and never leave
through an export: ``portable_signin_config`` drops them.
"""
import re

PROVIDERS = ('google', 'apple')
SECRET_KEYS = {'google': 'encrypted_client_secret', 'apple': 'encrypted_private_key'}

CLIENT_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,200}$')
APPLE_TEAM_ID_RE = re.compile(r'^[A-Z0-9]{10}$')
APPLE_KEY_ID_RE = re.compile(r'^[A-Z0-9]{10}$')


def default_signin_config():
    return {
        'google': {'enabled': False, 'client_id': '', 'encrypted_client_secret': ''},
        'apple': {'enabled': False, 'client_id': '', 'team_id': '', 'key_id': '', 'encrypted_private_key': ''},
    }


def _text(value, pattern):
    text = str(value or '').strip()
    return text if pattern.match(text) else ''


def normalize_signin_config(value):
    from .booleans import parse_boolean

    cfg = value if isinstance(value, dict) else {}
    result = default_signin_config()
    google = cfg.get('google') if isinstance(cfg.get('google'), dict) else {}
    apple = cfg.get('apple') if isinstance(cfg.get('apple'), dict) else {}
    result['google'].update(
        enabled=parse_boolean(google.get('enabled')),
        client_id=_text(google.get('client_id'), CLIENT_ID_RE),
    )
    result['apple'].update(
        enabled=parse_boolean(apple.get('enabled')),
        client_id=_text(apple.get('client_id'), CLIENT_ID_RE),
        team_id=_text(apple.get('team_id'), APPLE_TEAM_ID_RE),
        key_id=_text(apple.get('key_id'), APPLE_KEY_ID_RE),
    )
    for provider, source in (('google', google), ('apple', apple)):
        key = SECRET_KEYS[provider]
        if isinstance(source.get(key), str):
            result[provider][key] = source[key][:8192]
    return result


def portable_signin_config(value):
    """The configuration without its secrets, for exports."""
    result = normalize_signin_config(value)
    for provider, key in SECRET_KEYS.items():
        result[provider].pop(key, None)
    return result


def with_secrets_of(value, existing):
    """``value`` carrying ``existing``'s stored secrets: an import never supplies one."""
    result = normalize_signin_config(value)
    stored = normalize_signin_config(existing)
    for provider, key in SECRET_KEYS.items():
        result[provider][key] = stored[provider][key]
    return result


_LOCAL_SUFFIXES = ('.local', '.localhost', '.lan', '.internal', '.home', '.corp', '.test', '.invalid', '.example')


def redirect_uri_warnings(uri):
    """
    Why Google or Apple would refuse ``uri`` as a redirect URI: ``not_https`` and
    ``not_public`` (an IP address, ``localhost`` or a local-only name). Google allows
    ``http://localhost`` for testing; Apple allows neither.
    """
    import ipaddress
    from urllib.parse import urlsplit

    parts = urlsplit(str(uri or ''))
    host = (parts.hostname or '').lower().rstrip('.')
    warnings = []
    if parts.scheme != 'https':
        warnings.append('not_https')
    try:
        ipaddress.ip_address(host)
        local = True
    except ValueError:
        local = host == 'localhost' or '.' not in host or host.endswith(_LOCAL_SUFFIXES)
    if local:
        warnings.append('not_public')
    return warnings
