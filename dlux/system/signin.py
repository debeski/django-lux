"""Google and Apple sign-in configuration: import-safe defaults and validation.

Stored in ``SystemSettings.extra_config['signin']`` and edited in the Access &
Security step. Secrets are kept encrypted (``dlux.auth.social``) and never leave
through an export: ``portable_signin_config`` drops them.

What System Settings stores wins, value by value. The server's environment
(``ENVIRONMENT``) fills a value only while the stored one is empty or not valid.
It is read where sign-in runs (``with_environment``) and never written to the
settings, so no export, backup or settings page carries it.
"""
import os
import re

PROVIDERS = ('google', 'apple')
SECRET_KEYS = {'google': 'encrypted_client_secret', 'apple': 'encrypted_private_key'}

CLIENT_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,200}$')
APPLE_TEAM_ID_RE = re.compile(r'^[A-Z0-9]{10}$')
APPLE_KEY_ID_RE = re.compile(r'^[A-Z0-9]{10}$')

ID_PATTERNS = {
    'google': {'client_id': CLIENT_ID_RE},
    'apple': {'client_id': CLIENT_ID_RE, 'team_id': APPLE_TEAM_ID_RE, 'key_id': APPLE_KEY_ID_RE},
}

# The Apple key is multi-line, so its variable names a file instead of holding it.
ENVIRONMENT = {
    'google': {
        'client_id': 'DLUX_SIGNIN_GOOGLE_CLIENT_ID',
        'client_secret': 'DLUX_SIGNIN_GOOGLE_CLIENT_SECRET',
    },
    'apple': {
        'client_id': 'DLUX_SIGNIN_APPLE_CLIENT_ID',
        'team_id': 'DLUX_SIGNIN_APPLE_TEAM_ID',
        'key_id': 'DLUX_SIGNIN_APPLE_KEY_ID',
        'private_key': 'DLUX_SIGNIN_APPLE_KEY_FILE',
    },
}
SECRET_VALUES = {'google': 'client_secret', 'apple': 'private_key'}
MAX_SECRET_CHARS = 4096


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


def _environment_value(provider, name):
    return str(os.getenv(ENVIRONMENT[provider][name]) or '').strip()


def environment_names(provider):
    """``{value: variable}`` for the values of ``provider`` the server's environment sets."""
    return {name: variable for name, variable in ENVIRONMENT[provider].items() if _environment_value(provider, name)}


def environment_secret(provider):
    """The provider's secret from the environment; ``''`` when unset, or its file cannot be read."""
    value = _environment_value(provider, SECRET_VALUES[provider])
    if provider != 'apple' or not value:
        return value[:MAX_SECRET_CHARS]
    try:
        with open(value, encoding='ascii') as handle:
            return handle.read(MAX_SECRET_CHARS).strip()
    except (OSError, ValueError):
        return ''


def environment_fallbacks(provider, config):
    """``{value: variable}`` for the values the environment supplies because ``config`` has none."""
    stored = normalize_signin_config(config)[provider]
    found = {}
    for name, variable in environment_names(provider).items():
        key = SECRET_KEYS[provider] if name == SECRET_VALUES[provider] else name
        if not stored.get(key):
            found[name] = variable
    return found


def with_environment(config):
    """
    ``config`` as sign-in uses it: a stored value wins, and a value the environment
    sets fills in only where the stored one is empty or not valid (an environment
    value that is not valid leaves it empty). ``secret_from_environment`` marks a
    secret to read with ``environment_secret``.
    """
    result = normalize_signin_config(config)
    for provider in PROVIDERS:
        names = environment_fallbacks(provider, config)
        for name, pattern in ID_PATTERNS[provider].items():
            if name in names:
                result[provider][name] = _text(_environment_value(provider, name), pattern)
        if SECRET_VALUES[provider] in names:
            result[provider]['secret_from_environment'] = True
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
