"""Cache keys and versioning for the discovered route catalog and rendered sidebar."""

import hashlib
import json
from django.conf import settings
from django.core.cache import cache
from django.urls import get_resolver

from ..resilient_cache import safe_get, safe_set
from ..system.constants import DISCOVERY_PROFILE_SIDEBAR


SIDEBAR_CACHE_TIMEOUT = 300


SIDEBAR_CACHE_VERSION_KEY = 'dlux:sidebar:version'


# The route catalog has its own: a settings save redraws the sidebar, but changes
# no route, and what the catalog reads from the settings is in its key.
ROUTE_CATALOG_VERSION_KEY = 'dlux:routes:version'


SIDEBAR_CACHE_SCHEMA_VERSION = 8


def _stable_hash(value):
    try:
        payload = json.dumps(value, sort_keys=True, default=str, separators=(',', ':'))
    except TypeError:
        payload = repr(value)
    return hashlib.md5(payload.encode()).hexdigest()[:12]


def _cache_version(key):
    version = safe_get(key, cache=cache)
    if version is None:
        version = 1
        safe_set(key, version, None, cache=cache)
    return version


def _bump_cache_version(key):
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 2, timeout=None)


def _sidebar_cache_version():
    return _cache_version(SIDEBAR_CACHE_VERSION_KEY)


def bump_drawn_sidebar():
    _bump_cache_version(SIDEBAR_CACHE_VERSION_KEY)


def bump_sidebar_cache_version():
    """For a project whose pages or `sidebar_exclude` changed: the page list and the sidebar drawn from it."""
    bump_route_catalog_version()
    bump_drawn_sidebar()


def bump_route_catalog_version():
    _bump_cache_version(ROUTE_CATALOG_VERSION_KEY)


def _urlconf_cache_identity():
    resolver = get_resolver()
    return {
        'root': getattr(settings, 'ROOT_URLCONF', ''),
        'module': getattr(getattr(resolver, 'urlconf_module', None), '__name__', ''),
        'patterns_id': id(getattr(resolver, 'url_patterns', None)),
    }


def _route_catalog_cache_key(lang_code, config):
    # One entry per language for the whole install: the catalog is unfiltered,
    # so per-feature projections no longer each need their own cached copy.
    return 'dlux:routes:catalog:{schema}:{version}:{payload}'.format(
        schema=SIDEBAR_CACHE_SCHEMA_VERSION,
        version=_cache_version(ROUTE_CATALOG_VERSION_KEY),
        payload=_stable_hash({
            'lang': lang_code,
            'urlconf': _urlconf_cache_identity(),
            'config': {
                'default_language': config.get('default_language'),
                'translations': config.get('translations'),
                # A project's switches may decide which of its pages are listed.
                'app': (config.get('extra_config') or {}).get('app'),
            },
        }),
    )


def _user_sidebar_permission_hash(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 'anonymous'
    permissions = []
    try:
        permissions = sorted(user.get_all_permissions())
    except Exception:
        permissions = sorted(getattr(user, '_permissions', []) or [])
    try:
        profile = getattr(user, 'profile', None)
    except Exception:
        profile = None
    scope_id = getattr(profile, 'scope_id', None) if profile is not None else getattr(user, 'scope_id', None)
    return _stable_hash({
        'user_id': getattr(user, 'pk', None),
        'is_staff': bool(getattr(user, 'is_staff', False)),
        'is_superuser': bool(getattr(user, 'is_superuser', False)),
        'scope_id': scope_id,
        'permissions': permissions,
    })


def _sidebar_render_cache_key(lang_code, entries, user, profile=DISCOVERY_PROFILE_SIDEBAR):
    return 'dlux:sidebar:render:{schema}:{version}:{payload}'.format(
        schema=SIDEBAR_CACHE_SCHEMA_VERSION,
        version=_sidebar_cache_version(),
        payload=_stable_hash({
            'lang': lang_code,
            'entries': entries,
            'profile': profile,
            'user': _user_sidebar_permission_hash(user),
            'urlconf': _urlconf_cache_identity(),
        }),
    )
