"""dlux.utils.config — Runtime config defaults/validators and the system-config builder.

Split from the original ``dlux/utils.py`` (kept intact, inert).
"""
import base64
import hashlib
import json
import logging
import os
import re
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import inspect
from pathlib import Path
import unicodedata
from django import forms
from django.apps import apps
from django.conf import settings
from django.contrib.messages import constants as messages
from django.db import models as dj_models
from django.db.models import ManyToManyRel, Q
from django.db.models.fields.files import FieldFile
from django.db.models.fields.related import ManyToManyField
from django.forms import modelform_factory
from django.http import JsonResponse
from django.core.mail import EmailMessage, get_connection, send_mail
from django.core.exceptions import FieldDoesNotExist
from django.db.utils import OperationalError, ProgrammingError
from django.urls import NoReverseMatch, reverse
from django.utils.functional import lazy
from django.utils.module_loading import import_string
from ..db_errors import clear_read_failure, last_read_failure, note_read_failure, read_recently_failed
from ..system.constants import (
    BOTTOM_BAR_REPLACE,
    DEFAULT_HOME_URL,
    DEFAULT_NAVBAR_MODE,
    DEFAULT_SIDEBAR_COLLAPSE_MODE,
    DEFAULT_SIDEBAR_DENSITY,
    DEFAULT_FORM_DENSITY,
    DEFAULT_MODAL_SIZE,
    DEFAULT_INPLACE_NAVIGATION,
    DEFAULT_OPTIONS_STYLE,
    DEFAULT_RIBBON_ADVANCED_TRIGGER,
    DEFAULT_RIBBON_NESTING,
    DEFAULT_RIBBON_LAYOUT,
    DEFAULT_RIBBON_STYLE,
    DEFAULT_ROW_ACTIONS_STYLE,
    JSON_ONLY_LAYOUT_KEYS,
    DEFAULT_TABLE_DENSITY,
    DEFAULT_TABLE_EDGES,
    DEFAULT_CARD_EDGES,
    MODAL_SIZE_CLASSES,
    REGISTRATION_ACTIVATION_AUTO_LOGIN,
    REGISTRATION_ACTIVATION_VALUES,
    REGISTRATION_METHOD_LINK,
    REGISTRATION_METHOD_VALUES,
    NAVBAR_MODE_VALUES,
    SIDEBAR_COLLAPSE_MODE_VALUES,
    SIDEBAR_DENSITY_VALUES,
    TABLE_DENSITY_VALUES,
    THEME_PICKER_LOCATION_TITLEBAR,
    THEME_PICKER_LOCATION_VALUES,
    DEFAULT_THEME_PICKER_LOCATION,
    TITLEBAR_ALIGN_VALUES,
    TITLEBAR_HEIGHT_VALUES,
    TITLEBAR_HOME_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_VALUES,
    TITLEBAR_SIZE_VALUES,
    TITLEBAR_SURFACE_VALUES,
    TITLEBAR_ACTIONS_ORDER,
    TITLEBAR_ACTIONS_ORDER_VALUES,
    TITLEBAR_USER_HUB_STYLE_DROPDOWN,
    TITLEBAR_USER_HUB_STYLE_VALUES,
)
from ..fonts import DEFAULT_FONT_SLUG, get_available_fonts
from ..system.constants import (
    CLIENT_IP_MODE_AUTO,
    CLIENT_IP_MODE_CLOUDFLARE,
    CLIENT_IP_MODE_CUSTOM,
    CLIENT_IP_MODE_REMOTE_ADDR,
    CLIENT_IP_MODE_VALUES,
    CLIENT_IP_MODE_X_FORWARDED_FOR,
    CLIENT_IP_MODE_X_REAL_IP,
    EMAIL_CONFIG_SECRET_STORAGES,
    EMAIL_CONFIG_TRANSPORTS,
    LOGIN_STYLE_VALUES,
)
from ..system.defaults import (
    default_auth_config as _default_auth_config,
    default_backup_config as _default_backup_config,
    default_client_ip_config as _default_client_ip_config,
    default_email_config as _default_email_config,
    default_extra_config as _default_extra_config,
    default_homepage_config as _default_homepage_config,
    default_language_config as _default_language_config,
    default_layout_config as _default_layout_config,
    default_login_config as _default_login_config,
    default_navbar_config as _default_navbar_config,
    default_notification_config as _default_notification_config,
    default_public_root_config as _default_public_root_config,
    default_registration_config as _default_registration_config,
    default_search_config as _default_search_config,
    default_theme_config as _default_theme_config,
    default_titlebar_config as _default_titlebar_config,
    default_typography_config as _default_typography_config,
    default_log_config as _default_log_config,
    default_profile_config as _default_profile_config,
)
from ..system.normalizers import (
    normalize_policy_text,
    normalize_group_home_urls,
    _normalize_client_ip_header_name as _system_normalize_client_ip_header_name,
    normalize_allowed_fonts as _system_normalize_allowed_fonts,
    normalize_auth_config as _system_normalize_auth_config,
    normalize_backup_config as _system_normalize_backup_config,
    normalize_client_ip_config as _system_normalize_client_ip_config,
    normalize_default_fonts as _system_normalize_default_fonts,
    normalize_email_config as _system_normalize_email_config,
    normalize_extra_config as _system_normalize_extra_config,
    homepage_config_legacy_values,
    normalize_homepage_config as _system_normalize_homepage_config,
    normalize_language_config as _system_normalize_language_config,
    normalize_layout_config as _system_normalize_layout_config,
    normalize_log_config as _system_normalize_log_config,
    normalize_login_config as _system_normalize_login_config,
    normalize_navbar_config as _system_normalize_navbar_config,
    normalize_notification_config as _system_normalize_notification_config,
    normalize_profile_config as _system_normalize_profile_config,
    normalize_public_root_config as _system_normalize_public_root_config,
    normalize_registration_config as _system_normalize_registration_config,
    normalize_search_config as _system_normalize_search_config,
    search_config_legacy_values,
    normalize_sidebar_behavior as _system_normalize_sidebar_behavior,
    normalize_theme_config as _system_normalize_theme_config,
    normalize_titlebar_actions_order as _system_normalize_titlebar_actions_order,
    normalize_titlebar_config as _system_normalize_titlebar_config,
    normalize_typography_config as _system_normalize_typography_config,
)
from ..system.old_names import MOVED_SWITCHES, PUBLIC_PAGE_KEYS, moved_switches, switches_in_place, without_old_names
from ..system.registry import (
    build_default_system_config,
    get_config_aliases,
    get_config_normalizers,
    get_flat_config_keys_by_group,
)
from ..links import menu_link
from ..themes import is_valid_theme, normalize_allowed_themes
from ..translations import get_current_language_code, get_strings
# try-except for django_filters as it might not be installed (though likely is)
try:
    import django_filters
except ImportError:
    django_filters = None

logger = logging.getLogger('dlux')


def _system_config_db_unavailable_error(exc):
    """Return True for expected startup/test cases where config DB cannot be read yet."""
    if exc.__class__.__name__ == 'DatabaseOperationForbidden':
        return True
    if isinstance(exc, (OperationalError, ProgrammingError)):
        message = str(exc).lower()
        return any(
            fragment in message
            for fragment in (
                'no such table',
                'does not exist',
                'undefined table',
            )
        )
    return False

# Set while the database does not answer config reads, so the outage is logged
# once (no traceback) instead of on every config build.
_config_db_outage = False


class _ConfigReadSkipped(Exception):
    """The database failed moments ago; this config build does not try it."""


def _config_db_breaker_open():
    """Whether this build skips the database: it failed moments ago, outside a request.

    Outside a request nothing memoises the config, so every translated string
    rebuilt it and paid one connection attempt per read: hundreds in one
    ``manage.py check``. A request still tries; the web connect breaker makes
    that attempt fail fast, and a skipped read there could show the setup wizard.
    """
    return read_recently_failed() and _current_request() is None


def _note_config_db_outage(exc):
    """Log a database outage once per outage; return whether ``exc`` was one."""
    global _config_db_outage
    if not isinstance(exc, _ConfigReadSkipped) and not note_read_failure(exc):
        return False
    if _config_db_outage:
        logger.debug("SystemSettings still unreadable: the database is unavailable.")
    else:
        _config_db_outage = True
        logger.warning(
            "Failed to read SystemSettings: the database is unavailable; system config uses "
            "defaults until it answers (%s).", last_read_failure(),
        )
    return True


def _note_config_db_answered():
    global _config_db_outage
    clear_read_failure()
    if _config_db_outage:
        _config_db_outage = False
        logger.info("The database answers again; system config reads SystemSettings.")

# ── intra-package imports (shared + feature deps) ──
from .common import DEFAULT_LANGUAGE_CATALOG, _coerce_import_bool, _normalize_asset_url
from .localization import _merge_translation_layers, _normalize_language_code, normalize_language_catalog
from .navigation import _dedupe_sidebar_entries, default_navbar_config, default_sidebar_config, normalize_navbar_config, normalize_sidebar_behavior

# Email Config - Function returns the default outbound email configuration.
def default_email_config():
    return _default_email_config()

# Client IP - Function returns the default client address resolution policy.
def default_client_ip_config():
    return _default_client_ip_config()


def default_notification_config():
    return _default_notification_config()

# Client IP - Helper converts custom proxy headers to Django META keys.
def _normalize_client_ip_header_name(value):
    raw_value = str(value or '').strip()
    if not raw_value:
        return ''
    normalized = raw_value.upper().replace('-', '_')
    if normalized in {'REMOTE_ADDR', 'CONTENT_TYPE', 'CONTENT_LENGTH'}:
        return normalized
    if not normalized.startswith('HTTP_'):
        normalized = f'HTTP_{normalized}'
    return normalized

# Client IP - Function resolves the request IP from the configured proxy strategy.
def get_client_ip(request):
    """Extract client IP address from request."""
    if not request:
        return None

    try:
        config = normalize_client_ip_config(get_system_config().get('client_ip'))
    except Exception:
        config = default_client_ip_config()

    meta = getattr(request, 'META', {}) or {}
    remote_addr = str(meta.get('REMOTE_ADDR') or '').strip()

    # Client IP - Helper reads a configured request header safely.
    def _header_value(header_name):
        return str(meta.get(header_name) or '').strip()

    # Client IP - Helper splits proxy IP chains into ordered candidates.
    def _parse_chain(raw_value):
        parts = [part.strip() for part in str(raw_value or '').split(',') if part.strip()]
        if not parts:
            return ''
        trusted_proxy_hops = max(0, int(config.get('trusted_proxy_hops', 1) or 0))
        if len(parts) > trusted_proxy_hops:
            return parts[-(trusted_proxy_hops + 1)]
        return parts[0]

    mode = config.get('mode', CLIENT_IP_MODE_X_FORWARDED_FOR)
    candidate = ''

    if mode == CLIENT_IP_MODE_AUTO:
        # Try each source in order; take the first non-empty result.
        # Leftmost XFF is the original client when a single trusted proxy is in play.
        xff_raw = _header_value('HTTP_X_FORWARDED_FOR')
        if xff_raw:
            candidate = xff_raw.split(',')[0].strip()
        if not candidate:
            candidate = _header_value('HTTP_X_REAL_IP')
        if not candidate:
            candidate = _header_value('HTTP_CF_CONNECTING_IP')
        if not candidate:
            candidate = remote_addr
    elif mode == CLIENT_IP_MODE_REMOTE_ADDR:
        candidate = remote_addr
    elif mode == CLIENT_IP_MODE_X_FORWARDED_FOR:
        candidate = _parse_chain(_header_value('HTTP_X_FORWARDED_FOR'))
    elif mode == CLIENT_IP_MODE_X_REAL_IP:
        candidate = _header_value('HTTP_X_REAL_IP')
    elif mode == CLIENT_IP_MODE_CLOUDFLARE:
        candidate = _header_value('HTTP_CF_CONNECTING_IP')
    elif mode == CLIENT_IP_MODE_CUSTOM:
        candidate = _header_value(config.get('custom_header'))

    if candidate:
        return candidate

    # Ordered fallback: XFF leftmost → X-Real-IP → REMOTE_ADDR
    xff_raw = _header_value('HTTP_X_FORWARDED_FOR')
    if xff_raw:
        leftmost = xff_raw.split(',')[0].strip()
        if leftmost:
            return leftmost
    x_real = _header_value('HTTP_X_REAL_IP')
    if x_real:
        return x_real
    return remote_addr or None

# Bidi embedding, override and isolate controls (U+202A-202E, U+2066-2069) and
# C0/C1 controls. In a name they reverse or hide the text around it in the
# titlebar and every page title, so names never keep them.
_NAME_CONTROL_RE = re.compile('[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]')


def strip_name_controls(value):
    return _NAME_CONTROL_RE.sub('', str(value or ''))


# Branding Config - Function normalizes language-keyed system display names.
def normalize_system_names(value):
    names = {}
    if isinstance(value, dict):
        for raw_code, raw_name in value.items():
            code = _normalize_language_code(raw_code)
            name = strip_name_controls(raw_name).strip()
            if code and name:
                names[code] = name
    return names

# Branding Config - Function selects the best system name for a language.
def resolve_system_name(system_names, lang_code=None, default_language='en'):
    names = normalize_system_names(system_names)
    lang = _normalize_language_code(lang_code) or _normalize_language_code(default_language) or 'en'
    default_lang = _normalize_language_code(default_language) or 'en'
    for code in (lang, default_lang):
        if code in names and names[code]:
            return names[code]
    for value in names.values():
        if value:
            return value
    return 'DjangoLux'

# System Config - Function builds grouped config views for templates and forms.
POLICY_KINDS = {
    'terms': ('terms_text', 'terms_url'),
    'privacy': ('privacy_policy_text', 'privacy_policy_url'),
}


def policy_text(kind, config, language=None):
    """Return the pasted Markdown for a policy, in ``language`` when it has one."""
    texts = normalize_policy_text(config.get(POLICY_KINDS[kind][0]))
    if not texts:
        return ''
    default_language = (config.get('localization') or {}).get('default_language') or config.get('default_language')
    for lang in (language, default_language, '*'):
        if lang and texts.get(lang):
            return texts[lang]
    return next(iter(texts.values()))


def login_greeting(login, language):
    """The greeting of the login page in ``language``; where that is empty, the first one that is filled in."""
    greeting = login.get('hero_message', '')
    if not isinstance(greeting, dict):
        return greeting
    return greeting.get(language) or next((text for text in greeting.values() if text), '')


def policy_link(kind, config):
    """Where a policy link points: DjangoLux's own page when text is pasted, else the URL."""
    text_key, url_key = POLICY_KINDS[kind]
    if normalize_policy_text(config.get(text_key)):
        try:
            return reverse('policy_page', kwargs={'kind': kind})
        except KeyError:
            # The addresses are still loading: a filter or form class that is made then asks for its
            # rows, and a superuser's rows ask for the settings. The link is worked out when it is read.
            return lazy(policy_link, str)(kind, config)
        except NoReverseMatch:
            pass
    return menu_link(config.get(url_key))


def build_config_groups(config, current_language=None):
    languages = normalize_language_catalog(config.get('languages', {}))
    default_language = _normalize_language_code(config.get('default_language')) or 'en'
    if default_language not in languages:
        default_language = 'en' if 'en' in languages else next(iter(languages), 'en')
    display_language = _normalize_language_code(current_language) or default_language
    if display_language not in languages:
        display_language = default_language
    system_names = normalize_system_names(config.get('system_names'))
    display_name = resolve_system_name(system_names, display_language, default_language)
    homepage = homepage_config_legacy_values(config.get('homepage_config'))
    public_page = homepage['public_root_config']
    return {
        'identity': {
            'system_names': system_names,
            'display_name': display_name,
            'logo_url': config.get('logo_url'),
            'login_logo_url': config.get('login_logo_url'),
            'favicon_url': config.get('favicon_url'),
        },
        'localization': {
            'languages': languages,
            'default_language': default_language,
            'translations': config.get('translations', {}),
            'allow_user_language_override': bool(config.get('allow_user_language_override', True)),
        },
        'security': {
            'public_root': public_page['public_root'],
            'email_2fa': bool(config.get('email_2fa', False)),
            'email_config': normalize_email_config(config.get('email_config', {}), redact_secret=True),
            'public_registration_enabled': bool(config.get('public_registration_enabled', False)),
            'registration_activation_mode': config.get(
                'registration_activation_mode',
                REGISTRATION_ACTIVATION_AUTO_LOGIN,
            ),
            'registration_method': config.get('registration_method', REGISTRATION_METHOD_LINK) or REGISTRATION_METHOD_LINK,
            'registration_throttle_enabled': bool(config.get('registration_throttle_enabled', True)),
            'honeypot_enabled': bool(config.get('honeypot_enabled', True)),
            'privacy_policy_url': config.get('privacy_policy_url', '') or '',
            'terms_url': config.get('terms_url', '') or '',
            'privacy_notice_text': config.get('privacy_notice_text', '') or '',
            'registration_require_consent': bool(config.get('registration_require_consent', False)),
            'registration_policy_version': config.get('registration_policy_version', '') or '',
            'terms_link': policy_link('terms', config),
            'privacy_policy_link': policy_link('privacy', config),
            'forgot_password_enabled': bool(config.get('forgot_password_enabled', False)),
            'login_lockout_enabled': bool(config.get('login_lockout_enabled', True)),
            'login_lockout_threshold': int(config.get('login_lockout_threshold', 5) or 5),
            'login_lockout_window_minutes': int(config.get('login_lockout_window_minutes', 15) or 15),
            'login_lockout_duration_minutes': int(config.get('login_lockout_duration_minutes', 15) or 15),
            'enforce_strong_passwords': bool(config.get('enforce_strong_passwords', False)),
            'strong_password_min_length': int(config.get('strong_password_min_length', 12) or 12),
            'purge_session_on_exit': bool(config.get('purge_session_on_exit', False)),
            'captcha_enabled': bool(config.get('captcha_enabled', False)),
            'inactivity_timeout_enabled': bool(config.get('inactivity_timeout_enabled', False)),
            'inactivity_timeout_minutes': int(config.get('inactivity_timeout_minutes', 10) or 10),
            'email_code_lifetime_minutes': int(config.get('email_code_lifetime_minutes', 5) or 5),
            'email_code_max_attempts': int(config.get('email_code_max_attempts', 3) or 3),
            'email_code_resend_cooldown_seconds': int(config.get('email_code_resend_cooldown_seconds', 60) or 60),
            **{name: public_page[name] for name in (
                'public_root_theme', 'public_root_title', 'public_root_meta_description', 'public_root_modal_size',
                'show_titlebar_on_public', 'show_sidebar_on_public',
            )},
        },
        'navigation': {
            'home_url': homepage['home_url'],
            'sidebar': config.get('sidebar', default_sidebar_config()),
            'navbar': config.get('navbar', default_navbar_config()),
        },
        'appearance': {
            'default_theme': config.get('default_theme', 'light'),
            'allowed_themes': list(config.get('allowed_themes', [])),
            'default_table_density': config.get('default_table_density', DEFAULT_TABLE_DENSITY),
            'table_edges': config.get('table_edges', DEFAULT_TABLE_EDGES),
            'card_edges': config.get('card_edges', DEFAULT_CARD_EDGES),
            'table_accent_edges': bool(config.get('table_accent_edges', False)),
            'default_form_density': config.get('default_form_density', DEFAULT_FORM_DENSITY),
            'default_modal_size': config.get('default_modal_size', DEFAULT_MODAL_SIZE),
            'modal_size_class': MODAL_SIZE_CLASSES.get(
                config.get('default_modal_size', DEFAULT_MODAL_SIZE),
                MODAL_SIZE_CLASSES[DEFAULT_MODAL_SIZE],
            ),
            'sticky_table_headers': bool(config.get('sticky_table_headers', True)),
            'resizable_table_columns': bool(config.get('resizable_table_columns', True)),
            'zebra_striping': bool(config.get('zebra_striping', True)),
            'options_style': config.get('options_style', DEFAULT_OPTIONS_STYLE),
            'inplace_navigation': config.get('inplace_navigation', DEFAULT_INPLACE_NAVIGATION),
            'row_actions_style': config.get('row_actions_style', DEFAULT_ROW_ACTIONS_STYLE),
            'ribbon_layout': config.get('ribbon_layout', DEFAULT_RIBBON_LAYOUT),
            'ribbon_style': config.get('ribbon_style', DEFAULT_RIBBON_STYLE),
            'ribbon_title': bool(config.get('ribbon_title', True)),
            'ribbon_advanced_trigger': config.get(
                'ribbon_advanced_trigger', DEFAULT_RIBBON_ADVANCED_TRIGGER),
            'ribbon_nesting': config.get('ribbon_nesting', DEFAULT_RIBBON_NESTING),
            'ribbon_sticky': bool(config.get('ribbon_sticky', True)),
            'footer_enabled': bool(config.get('footer_enabled', True)),
            'footer_text': config.get('footer_text', '') or '',
            'footer_link_text': config.get('footer_link_text', '') or '',
            'footer_link_url': config.get('footer_link_url', '') or '',
            'titlebar': config.get('titlebar', default_titlebar_config()),
        },
        'personalization': {
            'allow_user_theme_override': bool(config.get('allow_user_theme_override', True)),
            'theme_picker_location': config.get('theme_picker_location', DEFAULT_THEME_PICKER_LOCATION),
            'allow_user_language_override': bool(config.get('allow_user_language_override', True)),
            'allow_user_sidebar_density': bool(
                normalize_sidebar_behavior(config.get('sidebar', {})).get('allow_user_density', True)
            ),
        },
    }

# Titlebar Config - Function returns default titlebar behavior.
def default_titlebar_config():
    return _default_titlebar_config()

# Login Config - Function returns default public login/register page settings.
def default_login_config():
    return _default_login_config()


# Auth Config - Default authentication/session-security policy.
def default_auth_config():
    return _default_auth_config()


def default_backup_config():
    return _default_backup_config()


def default_registration_config():
    return _default_registration_config()


def default_public_root_config():
    return _default_public_root_config()


def default_homepage_config():
    return _default_homepage_config()


def default_layout_config():
    return _default_layout_config()


def default_language_config():
    return _default_language_config()


def default_theme_config():
    return _default_theme_config()


def default_typography_config():
    return _default_typography_config()


def default_extra_config():
    return _default_extra_config()


def default_search_config():
    return _default_search_config()


_CONFIG_GROUP_FLAT_KEYS = get_flat_config_keys_by_group()

def default_log_config():
    return _default_log_config()


_LOG_ACTION_KEYS = ('create', 'update', 'delete')


def _normalize_log_section(value, defaults):
    """Normalize a user/system log section: enabled, default_actions, retention_days, models."""
    section = value if isinstance(value, dict) else {}
    out = {
        'enabled': bool(section.get('enabled', defaults['enabled'])),
        'default_actions': {},
        'retention_days': 0,
        'models': {},
    }
    base_actions = defaults['default_actions']
    raw_actions = section.get('default_actions') if isinstance(section.get('default_actions'), dict) else {}
    for key in _LOG_ACTION_KEYS:
        out['default_actions'][key] = bool(raw_actions.get(key, base_actions.get(key, True)))

    try:
        out['retention_days'] = max(0, int(section.get('retention_days', 0) or 0))
    except (TypeError, ValueError):
        out['retention_days'] = 0

    raw_models = section.get('models') if isinstance(section.get('models'), dict) else {}
    for raw_key, raw_override in raw_models.items():
        key = str(raw_key or '').strip().lower()
        if not key or '.' not in key or not isinstance(raw_override, dict):
            continue
        entry = {'enabled': bool(raw_override.get('enabled', True))}
        raw_entry_actions = raw_override.get('actions') if isinstance(raw_override.get('actions'), dict) else {}
        actions = {}
        for act_key, act_val in raw_entry_actions.items():
            norm_act = str(act_key or '').strip().lower()
            if norm_act:
                actions[norm_act] = bool(act_val)
        if actions:
            entry['actions'] = actions
        out['models'][key] = entry
    return out


def default_profile_config():
    return _default_profile_config()


def homepage_settings(config=None):
    """The homepage and public page as ``config``, a system config, has them; whatever a source gave
    under an older name (``dlux.system.old_names``) stands there too."""
    if config is None:
        config = get_system_config()
    return normalize_homepage_config(config.get('homepage_config'))


def user_home_override_enabled(config=None):
    """True when System Settings lets users (and admins, for them) set a landing page."""
    if config is None:
        config = get_system_config()
    return homepage_settings(config)['allow_user_override']


def get_group_home_urls(config=None):
    """Group presets' landing pages, ``{group name: url}``, from ``extra_config``."""
    from ..system.constants import GROUP_HOME_URLS_KEY
    if config is None:
        config = get_system_config()
    extra = config.get('extra_config') if isinstance(config, dict) else None
    value = extra.get(GROUP_HOME_URLS_KEY) if isinstance(extra, dict) else None
    return normalize_group_home_urls(value)


def set_group_home_url(group_name, url, previous_name=None):
    """Store (or clear, for an empty ``url``) a group preset's landing page.

    Keyed by group name so a portable settings export stays meaningful on another
    install; ``previous_name`` drops the entry a rename leaves behind.
    """
    from ..system.constants import GROUP_HOME_URLS_KEY
    from ..system.settings_save import save_settings

    name = str(group_name or '').strip()
    url = str(url or '').strip()

    def store(row):
        extra = dict(row.extra_config) if isinstance(row.extra_config, dict) else {}
        urls = normalize_group_home_urls(extra.get(GROUP_HOME_URLS_KEY))
        before = dict(urls)
        if previous_name:
            urls.pop(str(previous_name).strip(), None)
        if name and url:
            urls[name] = url
        elif name:
            urls.pop(name, None)
        if urls == before:
            return False
        if urls:
            extra[GROUP_HOME_URLS_KEY] = urls
        else:
            extra.pop(GROUP_HOME_URLS_KEY, None)
        row.extra_config = extra

    save_settings(store, update_fields=['extra_config'])


def resolve_assigned_home_url(user, config=None):
    """Return the landing page an administrator assigned to ``user``, else ''.

    ``Profile.preferences['admin_home_url']`` wins; otherwise the first active group
    preset (by name) the user belongs to with an entry in ``get_group_home_urls()``.
    A page the user cannot open is skipped, so a permission change never lands them
    on a 403. Does not consult ``allow_user_override``; ``resolve_user_home_url`` does.
    """
    from ..system.constants import ADMIN_HOME_URL_PREFERENCE
    if not getattr(user, 'is_authenticated', False):
        return ''
    try:
        profile = getattr(user, 'profile', None)
        prefs = getattr(profile, 'preferences', None) if profile is not None else None
        candidates = [str(prefs.get(ADMIN_HOME_URL_PREFERENCE) or '').strip()] if isinstance(prefs, dict) else []
        group_urls = get_group_home_urls(config)
        if group_urls:
            names = user.groups.filter(
                name__in=list(group_urls), dlux_profile__is_active=True,
            ).order_by('name').values_list('name', flat=True)
            candidates.extend(group_urls[name] for name in names)
        candidates = [url for url in candidates if url]
        if not candidates:
            return ''
        from dlux.discovery import build_user_home_url_options
        accessible = {option['value'] for option in build_user_home_url_options(user)}
        return next((url for url in candidates if url in accessible), '')
    except Exception:
        logger.debug("Could not resolve assigned landing page for user pk=%s", getattr(user, 'pk', None), exc_info=True)
    return ''


def resolve_user_home_url(user, config=None):
    """Return the user's landing page when ``homepage_config.allow_user_override`` is
    enabled, else ''. The user's own pick (``Profile.preferences['user_home_url']``)
    wins over an administrator's assignment (``resolve_assigned_home_url``). Never raises."""
    try:
        if not user_home_override_enabled(config):
            return ''
        profile = getattr(user, 'profile', None)
        prefs = getattr(profile, 'preferences', None) if profile is not None else None
        if isinstance(prefs, dict):
            own = str(prefs.get('user_home_url') or '').strip()
            if own:
                return own
        return resolve_assigned_home_url(user, config)
    except Exception:
        pass
    return ''


_CONFIG_GROUP_NORMALIZERS = get_config_normalizers()


def expand_system_config_groups(config):
    """Return config with nested group aliases normalized and flattened.

    Existing flat keys remain authoritative for the established schema groups.
    The canonical homepage/search groups are mirrored back to their deprecated
    keys so old projects keep the same public settings contract.
    """
    if not isinstance(config, dict):
        return {}
    expanded = deepcopy(config)
    expanded.pop('show_sidebar_on_public', None)  # Without effect: old_names.WITHOUT_EFFECT.
    alias_map = get_config_aliases()
    expanded = switches_in_place(expanded, alias_map)
    for alias, canonical in alias_map.items():
        if canonical not in expanded and isinstance(expanded.get(alias), dict):
            expanded[canonical] = deepcopy(expanded[alias])
    from ..system.constants import TABLE_CONFIG_KEYS

    legacy_layout = expanded.get('layout_config')
    if isinstance(legacy_layout, dict):
        legacy_tables = {key: legacy_layout[key] for key in TABLE_CONFIG_KEYS if key in legacy_layout}
        if legacy_tables:
            canonical_tables = expanded.get('tables_config')
            expanded['tables_config'] = {
                **legacy_tables,
                **(canonical_tables if isinstance(canonical_tables, dict) else {}),
            }
    if 'homepage_config' not in expanded:
        legacy_homepage = {}
        if 'home_url' in expanded:
            legacy_homepage['home_url'] = expanded['home_url']
        public_root = expanded.get('public_root_config')
        if isinstance(public_root, dict):
            legacy_homepage.update(public_root)
        for legacy_key in PUBLIC_PAGE_KEYS:
            if legacy_key in expanded:
                legacy_homepage[legacy_key] = expanded[legacy_key]
        profile = expanded.get('profile_config')
        if isinstance(profile, dict) and 'allow_user_home_url' in profile:
            legacy_homepage['allow_user_home_url'] = profile['allow_user_home_url']
        if legacy_homepage:
            expanded['homepage_config'] = legacy_homepage
    if 'search_config' not in expanded:
        titlebar = expanded.get('titlebar_config')
        if isinstance(titlebar, dict) and (
            'global_search_mode' in titlebar or 'global_search_include_data' in titlebar
        ):
            expanded['search_config'] = titlebar
    # Legacy migration: titlebar_config.hide_on_public_unauthenticated_index now
    # maps to public_root_config.show_titlebar_on_public (inverted). Only seed it
    # when the new key is not already provided, so explicit values always win.
    _titlebar_group = expanded.get('titlebar_config')
    if isinstance(_titlebar_group, dict) and 'hide_on_public_unauthenticated_index' in _titlebar_group:
        _public_root_group = expanded.get('public_root_config')
        _has_show_titlebar = (
            (isinstance(_public_root_group, dict) and 'show_titlebar_on_public' in _public_root_group)
            or 'show_titlebar_on_public' in expanded
        )
        if not _has_show_titlebar:
            expanded['show_titlebar_on_public'] = not bool(
                _titlebar_group.get('hide_on_public_unauthenticated_index', False)
            )
    for group_name, flat_keys in _CONFIG_GROUP_FLAT_KEYS.items():
        if group_name not in expanded and not any(flat_key in expanded for flat_key in flat_keys):
            continue
        group = deepcopy(expanded.get(group_name, {})) if isinstance(expanded.get(group_name), dict) else {}
        for flat_key in flat_keys:
            if flat_key in expanded:
                group[flat_key] = expanded[flat_key]
        normalized = _CONFIG_GROUP_NORMALIZERS[group_name](group)
        expanded[group_name] = normalized
        for flat_key in flat_keys:
            if flat_key not in expanded and flat_key in normalized:
                expanded[flat_key] = normalized[flat_key]
    for group_name in (
        'client_ip_config',
        'email_config',
        'notification_config',
        'login_config',
        'titlebar_config',
        'homepage_config',
        'search_config',
        'navbar_config',
        'sidebar_config',
        'bottom_bar_config',
        'log_config',
        'profile_config',
        'backup_config',
        'tables_config',
        'extra_config',
    ):
        if group_name in expanded:
            expanded[group_name] = _CONFIG_GROUP_NORMALIZERS[group_name](expanded[group_name])
    if isinstance(expanded.get('layout_config'), dict) and isinstance(expanded.get('tables_config'), dict):
        expanded['layout_config'].update({key: expanded['tables_config'][key] for key in TABLE_CONFIG_KEYS})
    canonical_aliases = {
        'client_ip_config': 'client_ip',
        'notification_config': 'notifications',
        'login_config': 'login',
        'titlebar_config': 'titlebar',
        'homepage_config': 'homepage',
        'search_config': 'search',
        'navbar_config': 'navbar',
        'sidebar_config': 'sidebar',
        'log_config': 'log',
        'profile_config': 'profile',
        'backup_config': 'backup',
    }
    for canonical, alias in canonical_aliases.items():
        if alias not in expanded and canonical in expanded:
            expanded[alias] = deepcopy(expanded[canonical])
    if 'homepage_config' in expanded:
        homepage = normalize_homepage_config(expanded['homepage_config'])
        expanded['homepage_config'] = homepage
        expanded['homepage'] = deepcopy(homepage)
        legacy = homepage_config_legacy_values(homepage)
        expanded['home_url'] = legacy['home_url']
        expanded['public_root_config'] = legacy['public_root_config']
        expanded.update(legacy['public_root_config'])
        profile = dict(expanded.get('profile_config') or {})
        profile['allow_user_home_url'] = legacy['allow_user_home_url']
        expanded['profile_config'] = profile
        expanded['profile'] = deepcopy(profile)
    if 'search_config' in expanded:
        search = normalize_search_config(expanded['search_config'])
        expanded['search_config'] = search
        expanded['search'] = deepcopy(search)
        titlebar = dict(expanded.get('titlebar_config') or {})
        titlebar.update(search_config_legacy_values(search))
        expanded['titlebar_config'] = normalize_titlebar_config(titlebar)
        expanded['titlebar'] = deepcopy(expanded['titlebar_config'])
    if 'translations' not in expanded and 'translations_override' in expanded:
        expanded['translations'] = deepcopy(expanded['translations_override'])
    return expanded

# Theme Config - Function resolves the allowed theme set with default protection.
def get_effective_allowed_themes(config):
    if not isinstance(config, dict):
        return tuple(normalize_allowed_themes())
    return tuple(normalize_allowed_themes(config.get('allowed_themes')))

# Theme Config - Function resolves user theme preference under system policy.
def resolve_user_theme_preference(user_prefs, config, *, scope=None, scopes_enabled=False):
    prefs = dict(user_prefs or {})
    allowed_themes = set(get_effective_allowed_themes(config))
    default_theme = config.get('default_theme', 'light')
    if default_theme not in allowed_themes:
        default_theme = next(iter(allowed_themes), 'light')
    if scopes_enabled and scope is not None:
        scope_theme = str(getattr(scope, 'default_theme', '') or '').strip()
        if scope_theme in allowed_themes:
            default_theme = scope_theme

    if not config.get('allow_user_theme_override', True):
        prefs.pop('theme', None)
        prefs['theme'] = default_theme
        return prefs

    if prefs.get('theme') not in allowed_themes:
        prefs['theme'] = default_theme
    return prefs


def theme_picker_places(config, sidebar, sidebar_shown, themes=None):
    """Where a person may change the theme: ``location``, and whether each place offers it.

    ``sidebar`` and ``titlebar`` offer a picker, their ``_toggle`` a switch between just
    two themes; ``options`` is the card on Options.
    """
    themes = get_effective_allowed_themes(config) if themes is None else themes
    allowed = bool(config.get('allow_user_theme_override', True) and len(themes) > 1)
    location = config.get('theme_picker_location', DEFAULT_THEME_PICKER_LOCATION)
    if location not in THEME_PICKER_LOCATION_VALUES:
        location = DEFAULT_THEME_PICKER_LOCATION
    # The stored location is intent; the sidebar toolbar can only host the picker
    # while it exists, so an unhostable choice resolves to the titlebar rather
    # than silently dropping the picker.
    if location == DEFAULT_THEME_PICKER_LOCATION and not (sidebar_shown and sidebar.get('show_toolbar', True)):
        location = THEME_PICKER_LOCATION_TITLEBAR
    in_sidebar = bool(sidebar_shown and allowed and location == DEFAULT_THEME_PICKER_LOCATION)
    in_titlebar = bool(allowed and location == THEME_PICKER_LOCATION_TITLEBAR)
    two = len(themes) == 2
    bar = config.get('bottom_bar_config') or {}
    sidebar_everywhere = not (bar.get('enabled') and bar.get('mode') == BOTTOM_BAR_REPLACE)
    return {
        'location': location,
        'sidebar': in_sidebar, 'sidebar_toggle': in_sidebar and two,
        'titlebar': in_titlebar, 'titlebar_toggle': in_titlebar and two,
        # Redundant only when the sidebar already offers a one-click switch between two themes, on phones too.
        'options': allowed and not (in_sidebar and two and sidebar_everywhere),
    }


def language_choice_offered(config):
    """Whether a person may choose the language, and there is more than one."""
    languages = (config.get('localization') or {}).get('languages') or config.get('languages', {})
    return bool(config.get('allow_user_language_override', True) and len(languages) > 1)


def font_choice_offered(config, fonts=None):
    """Whether a person may choose the font, and there is more than one."""
    fonts = normalize_allowed_fonts(config.get('allowed_fonts')) if fonts is None else fonts
    return bool(config.get('allow_user_font_override', True) and len(fonts) > 1)


# Canonical settings normalizers live in ``dlux.system.normalizers``. Keep the
# public names in this module as aliases for existing callers.
_normalize_client_ip_header_name = _system_normalize_client_ip_header_name
normalize_allowed_fonts = _system_normalize_allowed_fonts
normalize_auth_config = _system_normalize_auth_config
normalize_backup_config = _system_normalize_backup_config
normalize_client_ip_config = _system_normalize_client_ip_config
normalize_default_fonts = _system_normalize_default_fonts
normalize_email_config = _system_normalize_email_config
normalize_extra_config = _system_normalize_extra_config
normalize_homepage_config = _system_normalize_homepage_config
normalize_language_config = _system_normalize_language_config
normalize_layout_config = _system_normalize_layout_config
normalize_log_config = _system_normalize_log_config
normalize_login_config = _system_normalize_login_config
normalize_navbar_config = _system_normalize_navbar_config
normalize_notification_config = _system_normalize_notification_config
normalize_profile_config = _system_normalize_profile_config
normalize_public_root_config = _system_normalize_public_root_config
normalize_registration_config = _system_normalize_registration_config
normalize_search_config = _system_normalize_search_config
normalize_sidebar_behavior = _system_normalize_sidebar_behavior
normalize_theme_config = _system_normalize_theme_config
normalize_titlebar_actions_order = _system_normalize_titlebar_actions_order
normalize_titlebar_config = _system_normalize_titlebar_config
normalize_typography_config = _system_normalize_typography_config


def _stored_asset_url(field_file):
    if not field_file:
        return ''
    name = str(getattr(field_file, 'name', '') or '').strip()
    if not name:
        return ''
    storage = getattr(field_file, 'storage', None)
    if storage is not None:
        try:
            if not storage.exists(name):
                return ''
        except Exception:
            pass
    try:
        return str(field_file.url or '').strip()
    except Exception:
        return ''


#: Attribute the merged config is parked on for the length of one request.
SYSTEM_CONFIG_REQUEST_ATTR = '_dlux_system_config'


def clear_system_config_cache():
    """Drop the per-request merged config, so a save is seen by its own request.

    The settings form writes and then re-renders inside one request; without
    this it would redraw itself from the config it read on the way in.
    """
    request = _current_request()
    if request is not None:
        try:
            delattr(request, SYSTEM_CONFIG_REQUEST_ATTR)
        except AttributeError:
            pass


def _current_request():
    try:
        from dlux.middleware import memo_holder

        return memo_holder()
    except Exception:
        return None


# System Config - Function merges defaults, settings, and DB-backed runtime config.
def get_system_config():
    """
    Returns the deeply merged system configuration.
    1. Default config
    2. settings.DLUX_CONFIG (host project codebase)
    3. SystemSettings Singleton (database UI overrides)

    Merged once per request. It is reached for every translated attribute on
    every row — `TranslatedName.__getattr__` asks it for the default language —
    so rebuilding it each time cost 105 of the 134 remaining queries on a
    500-row list page, all of them re-reading the same managed assets. Outside a
    request there is nowhere to park it, so it is rebuilt as before.
    """
    request = _current_request()
    if request is not None:
        cached = getattr(request, SYSTEM_CONFIG_REQUEST_ATTR, None)
        if cached is not None:
            return cached

    config = _build_system_config()
    if request is not None:
        try:
            setattr(request, SYSTEM_CONFIG_REQUEST_ATTR, config)
        except Exception:
            pass
    return config


def _merge_extra_layers(*layers):
    """Extra Features merge per feature; project app namespaces merge per namespace.

    A stored feature or namespace replaces the project's copy of that one entry,
    never the project's other features or namespaces.
    """
    from ..system.constants import SYSTEM_APP_CONFIG_NAMESPACE

    merged = {}
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        for key, value in layer.items():
            if key == SYSTEM_APP_CONFIG_NAMESPACE and isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **deepcopy(value)}
            else:
                merged[key] = deepcopy(value)
    return merged


def _build_system_config():
    default_config = build_default_system_config()

    # Project settings
    user_config = getattr(settings, 'DLUX_CONFIG', {})
    if not isinstance(user_config, dict):
        user_config = {}
    default_config = expand_system_config_groups(default_config)
    user_config = expand_system_config_groups(user_config)
    
    # DB settings
    db_config = {}
    db_switches = {}
    db_outage = False
    try:
        if _config_db_breaker_open():
            raise _ConfigReadSkipped()
        from dlux.models import SystemSettings
        sys_settings = SystemSettings.load()
        system_is_configured = bool(getattr(sys_settings, 'is_configured', False))

        # System Config - Helper decides when DB settings should override file settings.
        def _should_apply_db_override(value, default):
            return system_is_configured or value != default

        from ..system.options_style import options_style_in_force
        from ..system.registry import db_group_applies

        def _group_applies(storage_field, value):
            return db_group_applies(storage_field, value, configured=system_is_configured)

        if _group_applies('tables_config', getattr(sys_settings, 'tables_config', None)):
            db_config['tables_config'] = _CONFIG_GROUP_NORMALIZERS['tables_config'](sys_settings.tables_config)

        if (
            isinstance(getattr(sys_settings, 'system_names', None), dict)
            and sys_settings.system_names
            and _should_apply_db_override(
                normalize_system_names(sys_settings.system_names),
                default_config['system_names'],
            )
        ):
            db_config['system_names'] = sys_settings.system_names
        logo_url = _stored_asset_url(getattr(getattr(sys_settings, 'logo_asset', None), 'file', None))
        if not logo_url:
            logo_url = _stored_asset_url(sys_settings.logo)
        if logo_url:
            db_config['logo'] = logo_url
            db_config['logo_url'] = logo_url
        login_logo_url = _stored_asset_url(
            getattr(getattr(sys_settings, 'login_logo_asset', None), 'file', None)
        )
        if login_logo_url:
            db_config['login_logo_url'] = login_logo_url
        elif logo_url:
            db_config['login_logo_url'] = logo_url
        login_background_url = _stored_asset_url(
            getattr(getattr(sys_settings, 'login_background_asset', None), 'file', None)
        )
        if login_background_url:
            db_config['login_background_url'] = login_background_url
        favicon_url = _stored_asset_url(getattr(getattr(sys_settings, 'favicon_asset', None), 'file', None))
        if not favicon_url:
            favicon_url = _stored_asset_url(sys_settings.favicon)
        if favicon_url:
            db_config['favicon'] = favicon_url
            db_config['favicon_url'] = favicon_url
        homepage_config = normalize_homepage_config(getattr(sys_settings, 'homepage_config', None))
        if _should_apply_db_override(homepage_config, default_config['homepage_config']):
            db_config['homepage_config'] = homepage_config
        if (
            getattr(sys_settings, 'default_language', None)
            and _should_apply_db_override(sys_settings.default_language, default_config['default_language'])
        ):
            db_config['default_language'] = sys_settings.default_language
        if (
            getattr(sys_settings, 'default_theme', None)
            and _should_apply_db_override(sys_settings.default_theme, default_config['default_theme'])
        ):
            db_config['default_theme'] = sys_settings.default_theme
        if (
            isinstance(getattr(sys_settings, 'allowed_themes', None), list)
            and sys_settings.allowed_themes
            and _should_apply_db_override(sys_settings.allowed_themes, default_config['allowed_themes'])
        ):
            db_config['allowed_themes'] = sys_settings.allowed_themes
        if (
            hasattr(sys_settings, 'allow_user_theme_override')
            and _should_apply_db_override(
                bool(sys_settings.allow_user_theme_override),
                default_config['allow_user_theme_override'],
            )
        ):
            db_config['allow_user_theme_override'] = bool(sys_settings.allow_user_theme_override)
        if (
            hasattr(sys_settings, 'theme_picker_location')
            and _should_apply_db_override(
                sys_settings.theme_picker_location,
                default_config['theme_picker_location'],
            )
        ):
            db_config['theme_picker_location'] = sys_settings.theme_picker_location
        if (
            hasattr(sys_settings, 'allow_user_language_override')
            and _should_apply_db_override(
                bool(sys_settings.allow_user_language_override),
                default_config['allow_user_language_override'],
            )
        ):
            db_config['allow_user_language_override'] = bool(sys_settings.allow_user_language_override)
        if (
            getattr(sys_settings, 'default_table_density', None)
            and _should_apply_db_override(
                sys_settings.default_table_density,
                default_config['default_table_density'],
            )
        ):
            db_config['default_table_density'] = sys_settings.default_table_density
        # footer_enabled is a real toggle (False is meaningful), but it must use
        # the same gate as the other layout keys: applying it unconditionally
        # would materialize a full layout_config group (via expand) that clobbers
        # a settings-level default_table_density override on unconfigured systems.
        _footer_enabled = bool(getattr(sys_settings, 'footer_enabled', True))
        if _should_apply_db_override(_footer_enabled, bool(default_config.get('footer_enabled', True))):
            db_config['footer_enabled'] = _footer_enabled
        if (
            getattr(sys_settings, 'default_form_density', None)
            and _should_apply_db_override(
                sys_settings.default_form_density,
                default_config['default_form_density'],
            )
        ):
            db_config['default_form_density'] = sys_settings.default_form_density
        if (
            getattr(sys_settings, 'default_modal_size', None)
            and _should_apply_db_override(
                sys_settings.default_modal_size,
                default_config['default_modal_size'],
            )
        ):
            db_config['default_modal_size'] = sys_settings.default_modal_size
        # sticky_table_headers / resizable_table_columns / zebra_striping default
        # True (False is meaningful);
        # gate like footer_enabled so toggling them does not clobber a settings-level
        # layout override on an unconfigured system.
        _sticky_headers = bool(getattr(sys_settings, 'sticky_table_headers', True))
        if _should_apply_db_override(_sticky_headers, bool(default_config.get('sticky_table_headers', True))):
            db_config['sticky_table_headers'] = _sticky_headers
        _resizable_columns = bool(getattr(sys_settings, 'resizable_table_columns', True))
        if _should_apply_db_override(_resizable_columns, bool(default_config.get('resizable_table_columns', True))):
            db_config['resizable_table_columns'] = _resizable_columns
        _zebra_striping = bool(getattr(sys_settings, 'zebra_striping', True))
        if _should_apply_db_override(_zebra_striping, bool(default_config.get('zebra_striping', True))):
            db_config['zebra_striping'] = _zebra_striping
        # JSON-only keys have no column of their own (inline-safe): read them from
        # the stored layout_config dict rather than a model attribute.
        _layout_json = getattr(sys_settings, 'layout_config', None)
        if isinstance(_layout_json, dict):
            for _key in JSON_ONLY_LAYOUT_KEYS:
                _value = _layout_json.get(_key)
                # `ribbon_title` is a bool, and False is a real stored choice —
                # test for absence, not falsiness, or turning the title off
                # would never survive a reload.
                if _value is None or _value == '':
                    continue
                if _should_apply_db_override(_value, default_config.get(_key)):
                    db_config[_key] = _value
            # JSON-only opt-in flags (default False): surface them as flat keys so
            # audit_fields_visible()/soft_deleted_visible() can read them.
            for _flag in ('show_audit_fields', 'show_soft_deleted'):
                if bool(_layout_json.get(_flag)):
                    db_config[_flag] = True
        db_config['options_style'] = options_style_in_force(sys_settings)
        if str(getattr(sys_settings, 'footer_text', '') or '').strip():
            db_config['footer_text'] = sys_settings.footer_text
        if str(getattr(sys_settings, 'footer_link_text', '') or '').strip():
            db_config['footer_link_text'] = sys_settings.footer_link_text
        if str(getattr(sys_settings, 'footer_link_url', '') or '').strip():
            db_config['footer_link_url'] = sys_settings.footer_link_url
        if isinstance(sys_settings.languages, dict) and sys_settings.languages:
            db_config['languages'] = sys_settings.languages
        if isinstance(sys_settings.translations_override, dict) and sys_settings.translations_override:
            db_config['translations_override'] = sys_settings.translations_override
            db_config['translations'] = sys_settings.translations_override
        # A switch that moved to another group brings none of the other settings of either group along.
        stored_sidebar = without_old_names('sidebar_config', getattr(sys_settings, 'sidebar_config', None))
        if _group_applies('sidebar_config', stored_sidebar):
            db_config['sidebar'] = stored_sidebar
        if _group_applies('bottom_bar_config', getattr(sys_settings, 'bottom_bar_config', None)):
            db_config['bottom_bar_config'] = sys_settings.bottom_bar_config
        if _group_applies('navbar_config', getattr(sys_settings, 'navbar_config', None)):
            db_config['navbar'] = sys_settings.navbar_config
        if _group_applies('email_config', getattr(sys_settings, 'email_config', None)):
            db_config['email_config'] = normalize_email_config(sys_settings.email_config)
        stored_titlebar = getattr(sys_settings, 'titlebar_config', None)
        db_switches = {
            name: on for (column, name), on in moved_switches({
                'titlebar_config': stored_titlebar, 'sidebar_config': getattr(sys_settings, 'sidebar_config', None),
            }).items() if column == 'titlebar_config' and _should_apply_db_override(on, default_config[column][name])
        }
        if isinstance(stored_titlebar, dict) and _group_applies(
                'titlebar_config', {key: value for key, value in stored_titlebar.items() if key not in db_switches}):
            db_config['titlebar'] = stored_titlebar
        if hasattr(sys_settings, 'search_config'):
            search_config = normalize_search_config(getattr(sys_settings, 'search_config', None) or {})
            legacy_search_config = normalize_search_config(
                getattr(sys_settings, 'titlebar_config', None) or {}
            )
            if (
                search_config == default_search_config()
                and legacy_search_config != default_search_config()
            ):
                search_config = legacy_search_config
            if _group_applies('search_config', search_config):
                db_config['search_config'] = search_config
        if _group_applies('login_config', getattr(sys_settings, 'login_config', None)):
            db_config['login'] = sys_settings.login_config
        if hasattr(sys_settings, 'notification_config'):
            notification_config = normalize_notification_config(getattr(sys_settings, 'notification_config', None) or {})
            if _group_applies('notification_config', notification_config):
                db_config['notifications'] = notification_config
        if hasattr(sys_settings, 'log_config'):
            log_config = normalize_log_config(getattr(sys_settings, 'log_config', None) or {})
            if _group_applies('log_config', log_config):
                db_config['log_config'] = log_config
                db_config['log'] = log_config
        if hasattr(sys_settings, 'profile_config'):
            profile_config = normalize_profile_config(getattr(sys_settings, 'profile_config', None) or {})
            if _group_applies('profile_config', profile_config):
                db_config['profile_config'] = profile_config
                db_config['profile'] = profile_config
        if hasattr(sys_settings, 'backup_config'):
            backup_config = normalize_backup_config(getattr(sys_settings, 'backup_config', None) or {})
            if _group_applies('backup_config', backup_config):
                db_config['backup_config'] = backup_config
                db_config['backup'] = backup_config
        if system_is_configured:
            db_config['is_configured'] = True
        # Authentication/session toggles live in the consolidated auth_config JSON
        # field. We flatten them back to top-level config keys so every existing
        # read site (`config.get('email_2fa')`, etc.) keeps working unchanged.
        if hasattr(sys_settings, 'auth_config'):
            auth_config = normalize_auth_config(getattr(sys_settings, 'auth_config', None) or {})
            if _should_apply_db_override(auth_config, default_config['auth_config']):
                db_config['auth_config'] = auth_config
            for auth_key in (
                'email_2fa',
                'forgot_password_enabled',
                'prevent_multiple_active_sessions',
                'login_lockout_enabled',
                'login_lockout_threshold',
                'login_lockout_window_minutes',
                'login_lockout_duration_minutes',
                'enforce_strong_passwords',
                'strong_password_min_length',
                'purge_session_on_exit',
                'captcha_enabled',
                'inactivity_timeout_enabled',
                'inactivity_timeout_minutes',
        'email_code_lifetime_minutes',
        'email_code_max_attempts',
        'email_code_resend_cooldown_seconds',
                'email_code_lifetime_minutes',
                'email_code_max_attempts',
                'email_code_resend_cooldown_seconds',
            ):
                # auth_config is already normalized (bools are bools, the lockout /
                # min-length knobs are clamped ints) — don't bool()-coerce here.
                if _should_apply_db_override(auth_config.get(auth_key), default_config[auth_key]):
                    db_config[auth_key] = auth_config.get(auth_key)
        client_ip_config = normalize_client_ip_config(getattr(sys_settings, 'client_ip_config', {}))
        if _should_apply_db_override(client_ip_config, default_config['client_ip']):
            db_config['client_ip'] = client_ip_config
        if (
            hasattr(sys_settings, 'public_registration_enabled')
            and _should_apply_db_override(
                bool(sys_settings.public_registration_enabled),
                default_config['public_registration_enabled'],
            )
        ):
            db_config['public_registration_enabled'] = bool(sys_settings.public_registration_enabled)
        if (
            hasattr(sys_settings, 'registration_activation_mode')
            and sys_settings.registration_activation_mode in REGISTRATION_ACTIVATION_VALUES
            and _should_apply_db_override(
                sys_settings.registration_activation_mode,
                default_config['registration_activation_mode'],
            )
        ):
            db_config['registration_activation_mode'] = sys_settings.registration_activation_mode
        if (
            hasattr(sys_settings, 'registration_method')
            and sys_settings.registration_method in REGISTRATION_METHOD_VALUES
            and _should_apply_db_override(
                sys_settings.registration_method,
                default_config['registration_method'],
            )
        ):
            db_config['registration_method'] = sys_settings.registration_method
        if (
            hasattr(sys_settings, 'registration_throttle_enabled')
            and _should_apply_db_override(
                bool(sys_settings.registration_throttle_enabled),
                default_config['registration_throttle_enabled'],
            )
        ):
            db_config['registration_throttle_enabled'] = bool(sys_settings.registration_throttle_enabled)

        for _reg_url_key in ('privacy_policy_url', 'terms_url', 'privacy_notice_text', 'registration_policy_version'):
            if hasattr(sys_settings, _reg_url_key):
                _reg_url_val = str(getattr(sys_settings, _reg_url_key) or '').strip()
                if _should_apply_db_override(_reg_url_val, default_config[_reg_url_key]):
                    db_config[_reg_url_key] = _reg_url_val
        for _policy_key in ('terms_text', 'privacy_policy_text'):
            _policy_val = getattr(sys_settings, _policy_key, None)
            if isinstance(_policy_val, dict) and _policy_val:
                db_config[_policy_key] = _policy_val
        if hasattr(sys_settings, 'registration_require_consent') and _should_apply_db_override(
            bool(sys_settings.registration_require_consent),
            default_config['registration_require_consent'],
        ):
            db_config['registration_require_consent'] = bool(sys_settings.registration_require_consent)

        if (
            isinstance(getattr(sys_settings, 'allowed_fonts', None), (list, tuple, set))
            and _should_apply_db_override(
                normalize_allowed_fonts(sys_settings.allowed_fonts),
                default_config['allowed_fonts'],
            )
        ):
            db_config['allowed_fonts'] = normalize_allowed_fonts(sys_settings.allowed_fonts)

        if isinstance(getattr(sys_settings, 'default_fonts', None), dict) and sys_settings.default_fonts:
            db_config['default_fonts'] = sys_settings.default_fonts

        allow_user_font_override = bool(getattr(sys_settings, 'allow_user_font_override', True))
        if _should_apply_db_override(
            allow_user_font_override,
            default_config['allow_user_font_override'],
        ):
            db_config['allow_user_font_override'] = allow_user_font_override
        if _group_applies('extra_config', getattr(sys_settings, 'extra_config', None)):
            db_config['extra_config'] = normalize_extra_config(sys_settings.extra_config)
    except Exception as exc:
        if _system_config_db_unavailable_error(exc):
            logger.debug(
                "SystemSettings are unavailable while building system config; using defaults."
            )
        elif _note_config_db_outage(exc):
            db_outage = True
        else:
            logger.warning(
                "Failed to read SystemSettings while building system config; using defaults for the failed fields.",
                exc_info=True,
            )

    # Safety net: a failure while *reading* config above (e.g. an unreadable cache
    # entry, or any error in the merge block) must never masquerade as "system not
    # configured" — that bounces authenticated users into the setup wizard. If the
    # persisted row says the system is configured, honor it via a direct, cache-free
    # DB check regardless of whatever went wrong above.
    if not db_outage and not db_config.get('is_configured'):
        try:
            from dlux.models import SystemSettings
            if SystemSettings.objects.filter(pk=1, is_configured=True).exists():
                db_config['is_configured'] = True
        except Exception as exc:
            if _system_config_db_unavailable_error(exc):
                logger.debug(
                    "SystemSettings are unavailable during fallback is_configured check."
                )
            elif _note_config_db_outage(exc):
                db_outage = True
            else:
                logger.warning("Fallback is_configured DB check failed.", exc_info=True)

    if not db_outage:
        _note_config_db_answered()

    db_config = expand_system_config_groups(db_config)

    user_sidebar = user_config.get('sidebar', {})
    if not isinstance(user_sidebar, dict):
        user_sidebar = {}
    user_client_ip = user_config.get('client_ip', user_config.get('client_ip_config', {}))
    if not isinstance(user_client_ip, dict):
        user_client_ip = {}
    db_sidebar = db_config.get('sidebar', {})
    if not isinstance(db_sidebar, dict):
        db_sidebar = {}
    user_navbar = user_config.get('navbar', {})
    if not isinstance(user_navbar, dict):
        user_navbar = {}
    db_navbar = db_config.get('navbar', {})
    if not isinstance(db_navbar, dict):
        db_navbar = {}
    user_titlebar = user_config.get('titlebar', {})
    if not isinstance(user_titlebar, dict):
        user_titlebar = {}
    db_titlebar = db_config.get('titlebar', {})
    if not isinstance(db_titlebar, dict):
        db_titlebar = {}
    user_notifications = user_config.get('notifications', user_config.get('notification_config', {}))
    if not isinstance(user_notifications, dict):
        user_notifications = {}
    db_notifications = db_config.get('notifications', db_config.get('notification_config', {}))
    if not isinstance(db_notifications, dict):
        db_notifications = {}

    final_config = deepcopy(default_config)
    for layer in (user_config, db_config):
        for key, value in layer.items():
            if key in ['system_names', 'languages', 'translations', 'sidebar', 'navbar', 'titlebar', 'notifications', 'notification_config', 'extra_config']:
                continue
            final_config[key] = value
    final_config['extra_config'] = _merge_extra_layers(
        default_config.get('extra_config'),
        user_config.get('extra_config'),
        db_config.get('extra_config'),
    )

    final_config['system_names'] = normalize_system_names(
        {
            **normalize_system_names(default_config.get('system_names', {})),
            **normalize_system_names(user_config.get('system_names', {})),
            **normalize_system_names(db_config.get('system_names', {})),
        }
    )

    final_config['languages'] = normalize_language_catalog(
        default_config.get('languages', {}),
        user_config.get('languages', {}),
        db_config.get('languages', {}),
    )
    final_config['translations'] = _merge_translation_layers(
        default_config.get('translations', {}),
        user_config.get('translations', {}),
        db_config.get('translations', {}),
    )

    from ..discovery import sanitize_navbar_config, sanitize_sidebar_config

    merged_sidebar = deepcopy(default_config['sidebar'])
    for layer in (user_sidebar, db_sidebar):
        for key, value in layer.items():
            if key == 'entries':
                continue
            merged_sidebar[key] = value
    merged_sidebar['entries'] = _dedupe_sidebar_entries(
        list(db_sidebar.get('entries', [])) + list(user_sidebar.get('entries', []))
    )
    merged_sidebar = sanitize_sidebar_config(merged_sidebar, allow_system_items=True)
    final_config['sidebar'] = normalize_sidebar_behavior(merged_sidebar)
    merged_navbar = deepcopy(default_config['navbar'])
    for layer in (user_navbar, db_navbar):
        if isinstance(layer, dict):
            merged_navbar.update(layer)
    final_config['navbar'] = sanitize_navbar_config(merged_navbar)
    merged_titlebar = deepcopy(default_config['titlebar'])
    for layer in (user_titlebar, db_titlebar):
        for key, value in layer.items():
            merged_titlebar[key] = value
    # An empty group of a row counts as the defaults, but a moved switch it does not name is the project's.
    merged_titlebar.update({
        **{name: user_titlebar[name] for _, (column, name) in MOVED_SWITCHES if name in user_titlebar}, **db_switches})
    final_config['titlebar'] = normalize_titlebar_config(merged_titlebar)
    merged_notifications = deepcopy(default_config['notifications'])
    for layer in (user_notifications, db_notifications):
        if not isinstance(layer, dict):
            continue
        for key, value in layer.items():
            if isinstance(value, dict) and isinstance(merged_notifications.get(key), dict):
                merged_notifications[key].update(value)
            else:
                merged_notifications[key] = value
    final_config['notifications'] = normalize_notification_config(merged_notifications)
    final_config['notification_config'] = deepcopy(final_config['notifications'])
    final_config['backup_config'] = normalize_backup_config(final_config.get('backup_config', {}))
    final_config['backup'] = deepcopy(final_config['backup_config'])
    merged_client_ip = deepcopy(default_config['client_ip'])
    if isinstance(user_client_ip, dict):
        merged_client_ip.update(user_client_ip)
    if isinstance(db_config.get('client_ip', {}), dict):
        merged_client_ip.update(db_config.get('client_ip', {}))
    final_config['client_ip'] = normalize_client_ip_config(merged_client_ip)
    final_config['client_ip_config'] = deepcopy(final_config['client_ip'])
    user_login = user_config.get('login', {})
    if not isinstance(user_login, dict):
        user_login = {}
    merged_login = deepcopy(default_config['login'])
    merged_login.update(user_login)
    merged_login.update(db_config.get('login', {}))
    final_config['login'] = normalize_login_config(merged_login)

    final_config['allowed_themes'] = list(normalize_allowed_themes(final_config.get('allowed_themes')))
    if final_config.get('default_theme') not in set(final_config['allowed_themes']):
        final_config['default_theme'] = final_config['allowed_themes'][0]
    elif not is_valid_theme(final_config.get('default_theme')):
        final_config['default_theme'] = final_config['allowed_themes'][0]
    final_config['allow_user_theme_override'] = bool(final_config.get('allow_user_theme_override', True))
    if final_config.get('theme_picker_location') not in THEME_PICKER_LOCATION_VALUES:
        final_config['theme_picker_location'] = default_config['theme_picker_location']
    final_config['allow_user_language_override'] = bool(final_config.get('allow_user_language_override', True))
    final_config['email_config'] = normalize_email_config(final_config.get('email_config', {}))
    if final_config.get('default_table_density') not in TABLE_DENSITY_VALUES:
        final_config['default_table_density'] = default_config['default_table_density']

    final_config['logo_url'] = _normalize_asset_url(
        final_config.get('logo_url') or final_config.get('logo') or default_config['logo']
    )
    final_config['login_logo_url'] = _normalize_asset_url(
        final_config.get('login_logo_url') or final_config.get('login_logo') or final_config['logo_url']
    )
    final_config['login_background_url'] = _normalize_asset_url(
        final_config.get('login_background_url') or ''
    )
    final_config['login']['background_url'] = final_config['login_background_url']
    final_config['favicon_url'] = _normalize_asset_url(
        final_config.get('favicon_url') or final_config.get('favicon') or default_config['favicon']
    )

    final_config['home_url_name'] = None
    final_config['homepage_config'] = homepage_settings(final_config)
    final_config['homepage'] = deepcopy(final_config['homepage_config'])
    homepage_legacy = homepage_config_legacy_values(final_config['homepage_config'])
    final_config['home_url'] = homepage_legacy['home_url']
    final_config['public_root_config'] = homepage_legacy['public_root_config']
    final_config.update(homepage_legacy['public_root_config'])
    final_config['profile_config'] = normalize_profile_config({
        **dict(final_config.get('profile_config') or {}),
        'allow_user_home_url': homepage_legacy['allow_user_home_url'],
    })
    final_config['profile'] = deepcopy(final_config['profile_config'])
    final_config['search_config'] = normalize_search_config(
        final_config.get('search_config') or final_config.get('titlebar_config') or {}
    )
    final_config['search'] = deepcopy(final_config['search_config'])
    final_config['titlebar'].update(search_config_legacy_values(final_config['search_config']))
    final_config['titlebar'] = normalize_titlebar_config(final_config['titlebar'])
    final_config['titlebar_config'] = deepcopy(final_config['titlebar'])
    if final_config.get('default_language') not in final_config['languages']:
        final_config['default_language'] = 'en' if 'en' in final_config['languages'] else next(iter(final_config['languages']), 'en')

    auth_seed = (
        dict(final_config.get('auth_config'))
        if isinstance(final_config.get('auth_config'), dict)
        else {}
    )
    for auth_key in (
        'email_2fa',
        'forgot_password_enabled',
        'prevent_multiple_active_sessions',
        'login_lockout_enabled',
        'login_lockout_threshold',
        'login_lockout_window_minutes',
        'login_lockout_duration_minutes',
        'enforce_strong_passwords',
        'strong_password_min_length',
        'purge_session_on_exit',
        'captcha_enabled',
        'inactivity_timeout_enabled',
        'inactivity_timeout_minutes',
    ):
        if auth_key in final_config:
            auth_seed[auth_key] = final_config[auth_key]
    final_config['auth_config'] = normalize_auth_config(auth_seed)
    for auth_key, auth_value in final_config['auth_config'].items():
        final_config[auth_key] = auth_value
    final_config['registration_config'] = normalize_registration_config(final_config)
    final_config.update(final_config['registration_config'])
    final_config['public_root_config'] = normalize_public_root_config(final_config['public_root_config'])
    final_config.update(final_config['public_root_config'])
    final_config['layout_config'] = normalize_layout_config(final_config)
    final_config.update(final_config['layout_config'])
    final_config['theme_config'] = normalize_theme_config(final_config)
    final_config.update(final_config['theme_config'])
    final_config['typography_config'] = normalize_typography_config(final_config)
    final_config.update(final_config['typography_config'])
    final_config['language_config'] = normalize_language_config({
        'languages': final_config.get('languages', {}),
        'translations_override': _merge_translation_layers(
            user_config.get('translations_override', {}),
            db_config.get('translations_override', {}),
        ),
        'allow_user_language_override': final_config.get('allow_user_language_override', True),
    })
    final_config['extra_config'] = normalize_extra_config(final_config.get('extra_config', {}))

    final_config.update(build_config_groups(final_config, final_config.get('default_language')))

    return final_config


def get_app_system_config(namespace, default=None):
    """Read one app-owned system-config namespace.

    Returns the opaque value stored at ``SystemSettings.extra_config['app'][namespace]``
    (see the superuser-only write endpoint), or ``default`` when unset. This is the
    global, project-wide counterpart of the per-user ``app`` preferences namespace.
    """
    from ..system.constants import SYSTEM_APP_CONFIG_NAMESPACE
    extra = get_system_config().get('extra_config') or {}
    app_bag = extra.get(SYSTEM_APP_CONFIG_NAMESPACE)
    if not isinstance(app_bag, dict) or namespace not in app_bag:
        return default
    return app_bag[namespace]
