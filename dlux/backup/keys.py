"""Which server key a backup needs, told from its header, and what its secrets become here.

Every header names the keys of the deployment that wrote it by their one-way
fingerprints (``keys``): the ones that lock a server-key container and the stored
secrets inside any backup. So a restore can say "made with another key" instead of
"wrong key or damaged file", before anything is read or replaced. The header is
cleartext and unauthenticated: it only picks the message, never opens anything.
"""

from collections import Counter

from django.apps import apps

from .. import sealing
from .crypto import KEY_SOURCE_DLUX_KEY, KEY_SOURCE_SECRET_KEY, SCHEME_NONE, header_keys

KEY_NAMES = {"dlux_key": "DLUX_KEY", "secret_key": "DJANGO_SECRET_KEY"}
_SOURCES = {KEY_SOURCE_DLUX_KEY: "dlux_key", KEY_SOURCE_SECRET_KEY: "secret_key"}

SECRET_LABELS = {
    "mail password": ("sysrestore_secret_mail", "the mail password"),
    "weather key": ("sysrestore_secret_weather", "the weather key"),
    "Google sign-in secret": ("sysrestore_secret_google", "the Google sign-in secret"),
    "Apple sign-in key": ("sysrestore_secret_apple", "the Apple sign-in key"),
    "dlux.Profile.totp_secret": ("sysrestore_secret_totp", "app two-factor of {count} user(s)"),
}


def _recorded(metadata):
    keys = (metadata or {}).get("keys")
    return keys if isinstance(keys, dict) else {}


def _ours(metadata, name):
    recorded = str(_recorded(metadata).get(name) or "")
    return not recorded or recorded == header_keys().get(name)


def container_key(metadata):
    """``dlux_key`` or ``secret_key`` when a server key locks the container, else ``""``."""
    encryption = (metadata or {}).get("encryption") or {}
    if encryption.get("scheme") == SCHEME_NONE:
        return ""
    return _SOURCES.get(encryption.get("key_source"), "")


def missing_container_key(metadata):
    """The name of the other server's key this container needs, or ``""`` (ours, or unknown)."""
    name = container_key(metadata)
    return KEY_NAMES[name] if name and not _ours(metadata, name) else ""


def missing_secrets_key(metadata):
    """The name of the other server's key the secrets inside need, or ``""`` (ours, unknown, or none inside)."""
    name = str(_recorded(metadata).get("locks") or "")
    if name not in KEY_NAMES or not (metadata or {}).get("system_data_included", True):
        return ""
    return KEY_NAMES[name] if not _ours(metadata, name) else ""


def is_the_key(metadata, value):
    """Is ``value`` one of the keys the backup names? ``None`` when it names none."""
    known = {str(_recorded(metadata).get(name) or "") for name in KEY_NAMES} - {""}
    return sealing.fingerprint(str(value or "").strip()) in known if known else None


def is_container_key(metadata, value):
    """Is ``value`` the very key that locks this server-key container?"""
    recorded = str(_recorded(metadata).get(container_key(metadata)) or "")
    return bool(recorded) and sealing.fingerprint(str(value or "").strip()) == recorded


def describe_secrets(labels):
    """Stored secrets in the reader's words: "the mail password, app two-factor of 3 user(s)"."""
    from ..translations import get_strings

    strings = get_strings()
    counts = labels if isinstance(labels, dict) else Counter(labels)
    parts = []
    for label, count in sorted(counts.items()):
        key, default = SECRET_LABELS.get(label, ("", ""))
        if key:
            parts.append(str(strings.get(key, default)).format(count=count))
            continue
        model_label, _, _field = str(label).rpartition(".")
        try:
            parts.append(f"{apps.get_model(model_label)._meta.verbose_name_plural} ({count})")
        except (LookupError, ValueError):
            parts.append(f"{label} ({count})")
    return str(strings.get("list_separator", ", ")).join(parts)
