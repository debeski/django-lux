"""Canonical normalizers for Dlux system settings.

Keep this module free of model/form/admin/view/translations imports. It may use
small leaf registries such as themes/fonts lazily when validating choices.
"""

import hashlib
import json
import re
import unicodedata
from copy import deepcopy
from urllib.parse import urlsplit
from .booleans import parse_boolean as _to_bool
from .media_folders import backup_folder_is_public
from .menu_entries import clean_menu_entries, clean_menu_labels

from .constants import (
    BOTTOM_BAR_MAX_ENTRIES,
    BOTTOM_BAR_MODE_VALUES,
    BOTTOM_BAR_PLACES_VALUES,
    BOTTOM_BAR_SOURCE_VALUES,
    GROUP_HOME_URLS_KEY,
    EMAIL_CONFIG_VERIFIED_FIELDS,
    CLIENT_IP_MODE_CUSTOM,
    CLIENT_IP_MODE_VALUES,
    DEFAULT_LANGUAGE_CATALOG,
    DEFAULT_NAVBAR_MODE,
    DEFAULT_NAVBAR_ROOT_MODE,
    DEFAULT_SECURITY_NUDGE,
    DEFAULT_SIDEBAR_COLLAPSE_MODE,
    DEFAULT_SIDEBAR_TOGGLE_ICON,
    DEFAULT_SIDEBAR_DENSITY,
    DEFAULT_TABLE_DENSITY,
    DEFAULT_TABLE_EDGES,
    DEFAULT_CARD_EDGES,
    EMAIL_CONFIG_INTERNAL_RELAY_HOSTS,
    EMAIL_CONFIG_INTERNAL_RELAY_PORT,
    EMAIL_CONFIG_MAX_FAILURE_RECIPIENTS,
    EMAIL_CONFIG_PROVIDER_PRESET_VALUES,
    EMAIL_CONFIG_SECRET_STORAGES,
    EMAIL_CONFIG_TRANSPORTS,
    FORM_DENSITY_VALUES,
    DEFAULT_FORM_DENSITY,
    DEFAULT_MODAL_SIZE,
    DEFAULT_INPLACE_NAVIGATION,
    DEFAULT_OPTIONS_STYLE,
    DEFAULT_RIBBON_ADVANCED_TRIGGER,
    DEFAULT_RIBBON_NESTING,
    DEFAULT_RIBBON_LAYOUT,
    DEFAULT_RIBBON_STYLE,
    DEFAULT_ROW_ACTIONS_STYLE,
    LAYOUT_FOOTER_TEXT_MAX_LENGTH,
    LOGIN_STYLE_VALUES,
    MODAL_SIZE_VALUES,
    INPLACE_NAVIGATION_VALUES,
    OPTIONS_STYLE_VALUES,
    RIBBON_ADVANCED_TRIGGER_VALUES,
    RIBBON_LAYOUT_VALUES,
    RIBBON_NESTING_VALUES,
    RIBBON_STYLE_VALUES,
    ROW_ACTIONS_STYLE_VALUES,
    PUBLIC_ROOT_META_DESCRIPTION_MAX_LENGTH,
    PUBLIC_ROOT_TITLE_MAX_LENGTH,
    NAVBAR_LEVELS,
    NAVBAR_MODE_VALUES,
    NAVBAR_ROOT_MODE_VALUES,
    NOTIFICATION_FLASH_POSITIONS,
    NOTIFICATION_FLASH_SIZES,
    NOTIFICATION_FLASH_TEXT_SIZES,
    NOTIFICATION_UPDATE_MODES,
    REGISTRATION_ACTIVATION_AUTO_LOGIN,
    REGISTRATION_ACTIVATION_VALUES,
    REGISTRATION_METHOD_LINK,
    REGISTRATION_METHOD_VALUES,
    SECURITY_NUDGE_VALUES,
    SIDEBAR_AUDIENCE_VALUES,
    SIDEBAR_COLLAPSE_MODE_VALUES,
    SIDEBAR_TOGGLE_ICON_MAX_LENGTH,
    SIDEBAR_TOGGLE_ICON_PATTERN,
    SIDEBAR_TOGGLE_POSITION_VALUES,
    SIDEBAR_DENSITY_VALUES,
    TABLE_DENSITY_VALUES,
    TABLE_EDGES_VALUES,
    CARD_EDGES_VALUES,
    TITLEBAR_ACTIONS_JOIN,
    TITLEBAR_ACTIONS_ORDER,
    TITLEBAR_ACTIONS_ORDER_VALUES,
    TITLEBAR_ALIGN_VALUES,
    TITLEBAR_HEIGHT_VALUES,
    TITLEBAR_HOME_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_VALUES,
    TITLEBAR_SIZE_VALUES,
    TITLEBAR_GLOBAL_SEARCH_VALUES,
    TITLEBAR_SURFACE_VALUES,
    TITLEBAR_ACTIONS_LAYOUT_VALUES,
    TITLEBAR_USER_HUB_STYLE_VALUES,
)
from .defaults import (
    default_auth_config,
    default_backup_config,
    default_bottom_bar_config,
    default_client_ip_config,
    default_email_config,
    default_entry_clipboard_config,
    default_extra_config,
    default_homepage_config,
    default_language_config,
    default_layout_config,
    default_log_config,
    default_login_config,
    default_navbar_config,
    default_notification_config,
    default_profile_config,
    default_public_root_config,
    default_registration_config,
    default_search_config,
    default_sidebar_config,
    default_theme_config,
    default_titlebar_config,
    default_typography_config,
)
from .old_names import settle_names


_BACKUP_TARGET_SEGMENT_RE = re.compile(r'^[A-Za-z0-9._-]+$')
_RIBBON_ACTION_ID_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,80}$')
_RIBBON_ACTION_HOST_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,160}$')
_RIBBON_ACTION_PERMISSION_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,120}$')
_RIBBON_ACTION_SAFE_ATTRS = {
    'aria-label',
    'data-dlux-modal-size',
    'data-dynamic-modal',
    'data-modal-title',
    'form',
    'formaction',
    'formmethod',
}
_RIBBON_ACTION_LOCAL_URL_ATTRS = {'data-dynamic-modal', 'formaction'}


def _coerce_import_bool(value):
    return _to_bool(value)


def _to_int(value, default, *, min_value=None, max_value=None):
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        parsed = default
    if min_value is not None:
        parsed = max(min_value, parsed)
    if max_value is not None:
        parsed = min(max_value, parsed)
    return parsed


def _normalize_language_code(code):
    normalized = str(code or '').strip().lower().replace('_', '-')
    if not normalized:
        return ''
    if not re.match(r'^[a-z]{2,3}(?:-[a-z0-9]{2,8})?$', normalized):
        return ''
    return normalized


def normalize_language_catalog(*layers):
    merged = deepcopy(DEFAULT_LANGUAGE_CATALOG)
    for layer in layers:
        if not isinstance(layer, dict):
            continue
        for raw_code, payload in layer.items():
            code = _normalize_language_code(raw_code)
            if not code:
                continue
            if isinstance(payload, dict):
                name = str(payload.get('name') or code).strip() or code
                direction = str(payload.get('dir') or '').strip().lower()
                if direction not in {'ltr', 'rtl'}:
                    direction = 'rtl' if code.startswith(('ar', 'fa', 'he', 'ur')) else 'ltr'
                merged[code] = {
                    'name': name,
                    'dir': direction,
                    'flag': str(payload.get('flag') or '').strip(),
                }
            elif payload:
                merged[code] = {
                    'name': str(payload).strip() or code,
                    'dir': 'rtl' if code.startswith(('ar', 'fa', 'he', 'ur')) else 'ltr',
                    'flag': '',
                }
    return merged


def normalize_allowed_fonts(allowed_fonts=None):
    from ..fonts import get_available_fonts

    available_slugs = [font['slug'] for font in get_available_fonts()]
    available = set(available_slugs)
    if allowed_fonts is None:
        return available_slugs

    normalized = []
    if isinstance(allowed_fonts, (list, tuple, set)):
        for font in allowed_fonts:
            if font in available and font not in normalized:
                normalized.append(font)

    return normalized or available_slugs


def normalize_default_fonts(value=None, *, allowed_fonts=None):
    from ..fonts import get_available_fonts

    if not isinstance(value, dict):
        return {}
    allowed = set(normalize_allowed_fonts(allowed_fonts))
    if not allowed:
        allowed = {font['slug'] for font in get_available_fonts()}
    normalized = {}
    for raw_code, raw_font in value.items():
        code = _normalize_language_code(raw_code)
        font = str(raw_font or '').strip()
        if code and font in allowed:
            normalized[code] = font
    return normalized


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


def normalize_client_ip_config(value):
    normalized = default_client_ip_config()
    if not isinstance(value, dict):
        return normalized

    mode = str(value.get('mode') or '').strip().lower()
    if mode in CLIENT_IP_MODE_VALUES:
        normalized['mode'] = mode

    try:
        trusted_proxy_hops = int(value.get('trusted_proxy_hops', normalized['trusted_proxy_hops']))
    except (TypeError, ValueError):
        trusted_proxy_hops = normalized['trusted_proxy_hops']
    normalized['trusted_proxy_hops'] = max(0, min(trusted_proxy_hops, 8))

    normalized['custom_header'] = _normalize_client_ip_header_name(value.get('custom_header'))
    if normalized['mode'] != CLIENT_IP_MODE_CUSTOM:
        normalized['custom_header'] = ''

    return normalized


def normalize_email_config(value, *, redact_secret=False):
    config = value if isinstance(value, dict) else {}
    normalized = default_email_config()
    transport = str(config.get('transport') or '').strip()
    secret_storage = str(config.get('secret_storage') or '').strip()
    if transport in EMAIL_CONFIG_TRANSPORTS:
        normalized['transport'] = transport
    if secret_storage in EMAIL_CONFIG_SECRET_STORAGES:
        normalized['secret_storage'] = secret_storage
    provider_preset = str(config.get('provider_preset') or '').strip().lower()
    if provider_preset in EMAIL_CONFIG_PROVIDER_PRESET_VALUES:
        normalized['provider_preset'] = provider_preset
    normalized['host'] = str(config.get('host') or '').strip()
    try:
        normalized['port'] = int(config.get('port') or normalized['port'])
    except (TypeError, ValueError, OverflowError):
        normalized['port'] = 587
    normalized['use_tls'] = _coerce_import_bool(config.get('use_tls', normalized['use_tls']))
    normalized['use_ssl'] = _coerce_import_bool(config.get('use_ssl', normalized['use_ssl']))
    if normalized['use_ssl']:
        normalized['use_tls'] = False
    normalized['username'] = str(config.get('username') or '').strip()
    # Only an explicit false switches certificate checks off.
    raw_tls_verify = config.get('tls_verify')
    normalized['tls_verify'] = True if raw_tls_verify in (None, '') else _to_bool(raw_tls_verify, True)
    normalized['default_from_email'] = str(config.get('default_from_email') or '').strip()
    encrypted_password = str(config.get('encrypted_password') or '').strip()
    normalized['encrypted_password'] = encrypted_password
    normalized['password_configured'] = bool(encrypted_password) or _to_bool(config.get('password_configured'))
    normalized['failure_notification_recipients'] = _normalize_email_list(
        config.get('failure_notification_recipients'),
        limit=EMAIL_CONFIG_MAX_FAILURE_RECIPIENTS,
    )
    # 0 means "use the shipped default". A real value is clamped to a sane band:
    # below ~5s no SMTP handshake completes, and beyond 300s a synchronous send
    # would hold a request open far longer than any proxy tolerates.
    normalized['timeout'] = _to_int(config.get('timeout', 0), 0, min_value=0, max_value=300)
    if 0 < normalized['timeout'] < 5:
        normalized['timeout'] = 5
    normalized['enabled'] = _coerce_import_bool(config.get('enabled', False))
    normalized['switched_off'] = not normalized['enabled'] and _coerce_import_bool(config.get('switched_off', False))

    # The retired 'relay' preset wrote the internal relay's own port into the
    # provider port. Reset port and encryption to the provider default (587,
    # STARTTLS), keeping any verification: the relay never used them.
    legacy_fingerprint = None
    leaked_relay_port = (
        normalized['transport'] == 'relay'
        and normalized['port'] == EMAIL_CONFIG_INTERNAL_RELAY_PORT
        and normalized['host'].lower() in EMAIL_CONFIG_INTERNAL_RELAY_HOSTS
    )
    if leaked_relay_port:
        legacy_fingerprint = email_config_fingerprint(normalized)
        defaults = default_email_config()
        for key in ('port', 'use_tls', 'use_ssl'):
            normalized[key] = defaults[key]

    # Verification vouches for one exact connection configuration. Recomputing the
    # fingerprint here means *every* write path — form save, import, config.json
    # bootstrap, a hand-edited row — re-arms it on change; there is no path that
    # can leave a stale "verified" claiming an untested server.
    fingerprint = email_config_fingerprint(normalized)
    stored_fingerprint = str(config.get('verified_fingerprint') or '')
    still_verified = (
        _coerce_import_bool(config.get('verified', False))
        and stored_fingerprint in {fingerprint, legacy_fingerprint}
    )
    normalized['verified'] = still_verified
    normalized['verified_at'] = str(config.get('verified_at') or '') if still_verified else ''
    normalized['verified_fingerprint'] = fingerprint if still_verified else ''
    normalized['verified_environment'] = str(config.get('verified_environment') or '') if still_verified else ''

    if redact_secret:
        # Exports travel to other hosts, where neither the secret nor this host's
        # test result is meaningful.
        normalized.pop('encrypted_password', None)
        normalized['verified'] = False
        normalized['verified_at'] = ''
        normalized['verified_fingerprint'] = ''
        normalized['verified_environment'] = ''
    return normalized


def email_config_fingerprint(config):
    """Stable digest of the connection fields a verification test vouches for.

    Certificate checks join the digest only when switched off, so the digest of a
    verifying configuration is the one stored before the switch existed.
    """
    fields = [str(config.get(field, '')) for field in EMAIL_CONFIG_VERIFIED_FIELDS]
    if config.get('tls_verify') is False:
        fields.append('tls_verify=off')
    payload = json.dumps(fields, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _normalize_email_list(value, *, limit):
    """Coerce a list/comma/newline-separated value into deduped valid emails."""
    if isinstance(value, str):
        candidates = re.split(r'[,\n;]+', value)
    elif isinstance(value, (list, tuple, set)):
        candidates = list(value)
    else:
        candidates = []
    cleaned = []
    seen = set()
    for item in candidates:
        email = str(item or '').strip()
        if not email or not _EMAIL_RE.match(email):
            continue
        key = email.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(email)
        if len(cleaned) >= limit:
            break
    return cleaned


def normalize_auth_config(value):
    cfg = value if isinstance(value, dict) else {}
    return {
        'email_2fa': _to_bool(cfg.get('email_2fa', False), False),
        'forgot_password_enabled': _to_bool(cfg.get('forgot_password_enabled', False), False),
        'prevent_multiple_active_sessions': _to_bool(cfg.get('prevent_multiple_active_sessions', False), False),
        'login_lockout_enabled': _to_bool(cfg.get('login_lockout_enabled', True), True),
        'login_lockout_threshold': _to_int(cfg.get('login_lockout_threshold', 5), 5, min_value=1, max_value=50),
        'login_lockout_window_minutes': _to_int(cfg.get('login_lockout_window_minutes', 15), 15, min_value=1, max_value=1440),
        'login_lockout_duration_minutes': _to_int(cfg.get('login_lockout_duration_minutes', 15), 15, min_value=1, max_value=1440),
        'enforce_strong_passwords': _to_bool(cfg.get('enforce_strong_passwords', False), False),
        'strong_password_min_length': _to_int(cfg.get('strong_password_min_length', 12), 12, min_value=8, max_value=64),
        'purge_session_on_exit': _to_bool(cfg.get('purge_session_on_exit', False), False),
        'captcha_enabled': _to_bool(cfg.get('captcha_enabled', False), False),
        'inactivity_timeout_enabled': _to_bool(cfg.get('inactivity_timeout_enabled', False), False),
        'inactivity_timeout_minutes': _to_int(cfg.get('inactivity_timeout_minutes', 10), 10, min_value=1, max_value=1440),
        'email_code_lifetime_minutes': _to_int(cfg.get('email_code_lifetime_minutes', 5), 5, min_value=1, max_value=60),
        'email_code_max_attempts': _to_int(cfg.get('email_code_max_attempts', 3), 3, min_value=1, max_value=10),
        'email_code_resend_cooldown_seconds': _to_int(cfg.get('email_code_resend_cooldown_seconds', 60), 60, min_value=10, max_value=3600),
    }


POLICY_TEXT_MAX_LENGTH = 50000


def normalize_policy_text(value):
    """Return ``{language: markdown}`` with empty languages dropped."""
    if isinstance(value, str):
        value = {'*': value}
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for lang, text in value.items():
        lang = str(lang or '').strip()
        text = str(text or '').strip()[:POLICY_TEXT_MAX_LENGTH]
        if lang and text:
            cleaned[lang] = text
    return cleaned


def normalize_registration_config(value):
    cfg = value if isinstance(value, dict) else {}
    activation_mode = cfg.get('registration_activation_mode') or REGISTRATION_ACTIVATION_AUTO_LOGIN
    if activation_mode not in REGISTRATION_ACTIVATION_VALUES:
        activation_mode = REGISTRATION_ACTIVATION_AUTO_LOGIN
    method = cfg.get('registration_method') or REGISTRATION_METHOD_LINK
    if method not in REGISTRATION_METHOD_VALUES:
        method = REGISTRATION_METHOD_LINK
    return {
        'public_registration_enabled': _to_bool(cfg.get('public_registration_enabled', False), False),
        'registration_activation_mode': activation_mode,
        'registration_method': method,
        'registration_throttle_enabled': _to_bool(cfg.get('registration_throttle_enabled', True), True),
        'honeypot_enabled': _to_bool(cfg.get('honeypot_enabled', True), True),
        'privacy_policy_url': str(cfg.get('privacy_policy_url') or '').strip(),
        'terms_url': str(cfg.get('terms_url') or '').strip(),
        'privacy_notice_text': str(cfg.get('privacy_notice_text') or '').strip(),
        'registration_require_consent': _to_bool(cfg.get('registration_require_consent', False), False),
        'registration_policy_version': str(cfg.get('registration_policy_version') or '').strip()[:64],
        'terms_text': normalize_policy_text(cfg.get('terms_text')),
        'privacy_policy_text': normalize_policy_text(cfg.get('privacy_policy_text')),
    }


def _normalize_public_root_theme(value):
    from ..themes import get_theme_names

    theme = '' if value is None else str(value).strip()
    if not theme:
        return ''
    return theme if theme in set(get_theme_names()) else ''


def _normalize_bounded_text(value, max_length):
    text = '' if value is None else str(value).strip()
    if len(text) > max_length:
        text = text[:max_length].rstrip()
    return text


def _normalize_public_modal_size(value):
    size = '' if value is None else str(value).strip()
    return size if size in MODAL_SIZE_VALUES else DEFAULT_MODAL_SIZE


def normalize_public_root_config(value):
    cfg = value if isinstance(value, dict) else {}
    # Migrate the legacy titlebar-owned hide flag into the centralized show
    # toggle (inverted polarity). The new key wins when both are present.
    if 'show_titlebar_on_public' in cfg:
        show_titlebar = _to_bool(cfg.get('show_titlebar_on_public', False), False)
    elif 'hide_on_public_unauthenticated_index' in cfg:
        show_titlebar = not _to_bool(cfg.get('hide_on_public_unauthenticated_index', False), False)
    else:
        show_titlebar = False
    return {
        'public_root': _to_bool(cfg.get('public_root', False), False),
        'public_root_split_enabled': _to_bool(cfg.get('public_root_split_enabled', False), False),
        'public_root_url': str(cfg.get('public_root_url') or '').strip(),
        'public_root_theme': _normalize_public_root_theme(cfg.get('public_root_theme')),
        'public_root_title': _normalize_bounded_text(
            cfg.get('public_root_title'), PUBLIC_ROOT_TITLE_MAX_LENGTH
        ),
        'public_root_meta_description': _normalize_bounded_text(
            cfg.get('public_root_meta_description'), PUBLIC_ROOT_META_DESCRIPTION_MAX_LENGTH
        ),
        'public_root_modal_size': _normalize_public_modal_size(cfg.get('public_root_modal_size')),
        'show_titlebar_on_public': show_titlebar,
        # Without effect (old_names.WITHOUT_EFFECT); code that reads the key still finds it.
        'show_sidebar_on_public': False,
    }


def normalize_homepage_config(value):
    config = value if isinstance(value, dict) else {}
    defaults = default_homepage_config()
    public = config.get('public') if isinstance(config.get('public'), dict) else {}
    legacy_public = normalize_public_root_config(config)

    default_url = str(
        config.get('default_url', config.get('home_url', defaults['default_url'])) or ''
    ).strip() or defaults['default_url']
    public_url = str(
        public.get('url', config.get('public_root_url', legacy_public['public_root_url'])) or ''
    ).strip()
    return {
        'default_url': default_url,
        'allow_user_override': _to_bool(
            config.get(
                'allow_user_override',
                config.get('allow_user_home_url', defaults['allow_user_override']),
            ),
            defaults['allow_user_override'],
        ),
        'public': {
            'enabled': _to_bool(
                public.get('enabled', config.get('public_root', legacy_public['public_root'])),
                legacy_public['public_root'],
            ),
            'separate_url': _to_bool(
                public.get(
                    'separate_url',
                    config.get('public_root_split_enabled', legacy_public['public_root_split_enabled']),
                ),
                legacy_public['public_root_split_enabled'],
            ),
            'url': public_url,
            'theme': _normalize_public_root_theme(
                public.get('theme', config.get('public_root_theme', legacy_public['public_root_theme']))
            ),
            'title': _normalize_bounded_text(
                public.get('title', config.get('public_root_title', legacy_public['public_root_title'])),
                PUBLIC_ROOT_TITLE_MAX_LENGTH,
            ),
            'meta_description': _normalize_bounded_text(
                public.get(
                    'meta_description',
                    config.get(
                        'public_root_meta_description',
                        legacy_public['public_root_meta_description'],
                    ),
                ),
                PUBLIC_ROOT_META_DESCRIPTION_MAX_LENGTH,
            ),
            'modal_size': _normalize_public_modal_size(
                public.get('modal_size', config.get('public_root_modal_size', legacy_public['public_root_modal_size']))
            ),
            'show_titlebar': _to_bool(
                public.get(
                    'show_titlebar',
                    config.get('show_titlebar_on_public', legacy_public['show_titlebar_on_public']),
                ),
                legacy_public['show_titlebar_on_public'],
            ),
            'show_sidebar': False,
        },
    }


def homepage_config_legacy_values(value):
    homepage = normalize_homepage_config(value)
    public = homepage['public']
    return {
        'home_url': homepage['default_url'],
        'allow_user_home_url': homepage['allow_user_override'],
        'public_root_config': normalize_public_root_config({
            'public_root': public['enabled'],
            'public_root_split_enabled': public['separate_url'],
            'public_root_url': public['url'],
            'public_root_theme': public['theme'],
            'public_root_title': public['title'],
            'public_root_meta_description': public['meta_description'],
            'public_root_modal_size': public['modal_size'],
            'show_titlebar_on_public': public['show_titlebar'],
        }),
    }


def homepage_in_old_columns(columns):
    """The homepage a stored row has in its older columns only, or None. ``columns`` maps names to values.

    They count while ``homepage_config`` holds nothing but defaults: every save of DjangoLux keeps both
    in line, so code that writes the older columns alone, such as a project's migration, left it so.
    """
    homepage = columns.get('homepage_config')
    if homepage and normalize_homepage_config(homepage) != default_homepage_config():
        return None
    home_url = str(columns.get('home_url') or '').strip()
    if home_url == '/sys/' and not columns.get('is_configured'):
        home_url = ''
    public, profile = columns.get('public_root_config'), columns.get('profile_config')
    older = normalize_homepage_config({
        'home_url': home_url,
        **(public if isinstance(public, dict) else {}),
        'allow_user_home_url': profile.get('allow_user_home_url') if isinstance(profile, dict) else False,
    })
    return None if older == default_homepage_config() else older


def _normalize_footer_text_value(value):
    text = '' if value is None else str(value).strip()
    if len(text) > LAYOUT_FOOTER_TEXT_MAX_LENGTH:
        text = text[:LAYOUT_FOOTER_TEXT_MAX_LENGTH].rstrip()
    return text


def _normalize_footer_link_url(value):
    # Only allow safe href schemes; anything else (javascript:, data:, a bare
    # word, protocol-relative //host, …) is dropped so the link silently
    # disappears rather than rendering an unsafe/broken anchor.
    url = '' if value is None else str(value).strip()
    if not url or len(url) > LAYOUT_FOOTER_TEXT_MAX_LENGTH:
        url = url[:LAYOUT_FOOTER_TEXT_MAX_LENGTH] if url else ''
    if not url:
        return ''
    lowered = url.lower()
    if lowered.startswith(('http://', 'https://', 'mailto:')):
        return url
    if url.startswith('/') and not url.startswith('//'):
        return url  # root-relative path
    return ''


def normalize_layout_config(value):
    cfg = value if isinstance(value, dict) else {}
    density = cfg.get('default_table_density') or DEFAULT_TABLE_DENSITY
    if density not in TABLE_DENSITY_VALUES:
        density = DEFAULT_TABLE_DENSITY
    table_edges = cfg.get('table_edges') or DEFAULT_TABLE_EDGES
    if table_edges not in TABLE_EDGES_VALUES:
        table_edges = DEFAULT_TABLE_EDGES
    card_edges = cfg.get('card_edges') or DEFAULT_CARD_EDGES
    if card_edges not in CARD_EDGES_VALUES:
        card_edges = DEFAULT_CARD_EDGES
    form_density = cfg.get('default_form_density') or DEFAULT_FORM_DENSITY
    if form_density not in FORM_DENSITY_VALUES:
        form_density = DEFAULT_FORM_DENSITY
    modal_size = cfg.get('default_modal_size') or DEFAULT_MODAL_SIZE
    if modal_size not in MODAL_SIZE_VALUES:
        modal_size = DEFAULT_MODAL_SIZE
    options_style = cfg.get('options_style') or DEFAULT_OPTIONS_STYLE
    if options_style not in OPTIONS_STYLE_VALUES:
        options_style = DEFAULT_OPTIONS_STYLE
    inplace_navigation = cfg.get('inplace_navigation')
    if inplace_navigation not in INPLACE_NAVIGATION_VALUES:
        inplace_navigation = DEFAULT_INPLACE_NAVIGATION
    row_actions_style = cfg.get('row_actions_style') or DEFAULT_ROW_ACTIONS_STYLE
    if row_actions_style not in ROW_ACTIONS_STYLE_VALUES:
        row_actions_style = DEFAULT_ROW_ACTIONS_STYLE
    ribbon_layout = cfg.get('ribbon_layout') or DEFAULT_RIBBON_LAYOUT
    if ribbon_layout not in RIBBON_LAYOUT_VALUES:
        ribbon_layout = DEFAULT_RIBBON_LAYOUT
    ribbon_style = cfg.get('ribbon_style') or DEFAULT_RIBBON_STYLE
    if ribbon_style not in RIBBON_STYLE_VALUES:
        ribbon_style = DEFAULT_RIBBON_STYLE
    ribbon_nesting = cfg.get('ribbon_nesting') or DEFAULT_RIBBON_NESTING
    if ribbon_nesting not in RIBBON_NESTING_VALUES:
        ribbon_nesting = DEFAULT_RIBBON_NESTING
    advanced_trigger = cfg.get('ribbon_advanced_trigger') or DEFAULT_RIBBON_ADVANCED_TRIGGER
    if advanced_trigger not in RIBBON_ADVANCED_TRIGGER_VALUES:
        advanced_trigger = DEFAULT_RIBBON_ADVANCED_TRIGGER
    footer_enabled = cfg.get('footer_enabled', True)
    return {
        'default_table_density': density,
        'table_edges': table_edges,
        'card_edges': card_edges,
        'table_accent_edges': _to_bool(cfg.get('table_accent_edges', False), False),
        'default_form_density': form_density,
        'default_modal_size': modal_size,
        'sticky_table_headers': _to_bool(cfg.get('sticky_table_headers', True), True),
        'resizable_table_columns': _to_bool(cfg.get('resizable_table_columns', True), True),
        'zebra_striping': _to_bool(cfg.get('zebra_striping', True), True),
        'show_audit_fields': _to_bool(cfg.get('show_audit_fields', False), False),
        'show_soft_deleted': _to_bool(cfg.get('show_soft_deleted', False), False),
        'options_style': options_style,
        'inplace_navigation': inplace_navigation,
        'row_actions_style': row_actions_style,
        'ribbon_layout': ribbon_layout,
        'ribbon_style': ribbon_style,
        'ribbon_title': _to_bool(cfg.get('ribbon_title', True), True),
        'ribbon_nesting': ribbon_nesting,
        'ribbon_advanced_trigger': advanced_trigger,
        'ribbon_sticky': _to_bool(cfg.get('ribbon_sticky', True), True),
        'footer_enabled': _to_bool(footer_enabled, True),
        'footer_text': _normalize_footer_text_value(cfg.get('footer_text')),
        'footer_link_text': _normalize_footer_text_value(cfg.get('footer_link_text')),
        'footer_link_url': _normalize_footer_link_url(cfg.get('footer_link_url')),
    }


def normalize_language_config(value):
    cfg = value if isinstance(value, dict) else {}
    translations_override = cfg.get('translations_override', {})
    if not isinstance(translations_override, dict):
        translations_override = {}
    cleaned_translations = {}
    for lang, values in translations_override.items():
        if not isinstance(values, dict):
            continue
        lang_code = _normalize_language_code(lang)
        if not lang_code:
            continue
        lang_values = {
            str(key): str(text or '').strip()
            for key, text in values.items()
            if str(key or '').strip() and str(text or '').strip()
        }
        if lang_values:
            cleaned_translations[lang_code] = lang_values
    return {
        'languages': normalize_language_catalog(cfg.get('languages', {})),
        'translations_override': cleaned_translations,
        'allow_user_language_override': _to_bool(cfg.get('allow_user_language_override', True), True),
    }


def normalize_theme_config(value):
    from ..themes import normalize_allowed_themes

    from .constants import DEFAULT_THEME_PICKER_LOCATION, THEME_PICKER_LOCATION_VALUES

    cfg = value if isinstance(value, dict) else {}
    location = str(cfg.get('theme_picker_location', '') or '').strip().lower()
    return {
        'allowed_themes': list(normalize_allowed_themes(cfg.get('allowed_themes'))),
        'allow_user_theme_override': _to_bool(cfg.get('allow_user_theme_override', True), True),
        'theme_picker_location': (
            location if location in THEME_PICKER_LOCATION_VALUES else DEFAULT_THEME_PICKER_LOCATION
        ),
    }


def normalize_typography_config(value):
    cfg = value if isinstance(value, dict) else {}
    allowed_fonts = list(normalize_allowed_fonts(cfg.get('allowed_fonts')))
    return {
        'allowed_fonts': allowed_fonts,
        'default_fonts': normalize_default_fonts(cfg.get('default_fonts'), allowed_fonts=allowed_fonts),
        'allow_user_font_override': _to_bool(cfg.get('allow_user_font_override', True), True),
    }


def normalize_entry_clipboard_config(value):
    config = dict(value) if isinstance(value, dict) else {}
    config['enabled'] = _coerce_import_bool(config.get('enabled', default_entry_clipboard_config()['enabled']))
    return config


# ScanLink caps one link at 20 sites, this site included.
SCANLINK_MAX_SITES = 19


def normalize_scanlink_origin(value):
    """``scheme://host[:port]`` for an http(s) website origin, as browsers send it and
    ScanLink compares it; None for anything else (wildcards, paths, credentials)."""
    if not isinstance(value, str) or not value or len(value) > 255:
        return None
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return None
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ('', '/'):
        return None
    host = parts.hostname.lower()
    # Bidi, zero-width and other format or control characters make a host read
    # as another one; a trailing dot names the same site twice. ScanLink refuses
    # both (invalid_site), and compares non-ASCII hosts in their IDNA form.
    if '*' in host or host.endswith('.') or any(unicodedata.category(ch)[0] in 'CZ' for ch in host):
        return None
    if not host.isascii():
        try:
            host = host.encode('idna').decode('ascii')
        except UnicodeError:
            return None
    if ':' in host:
        host = f'[{host}]'
    default_port = 443 if parts.scheme == 'https' else 80
    return f'{parts.scheme}://{host}' + (f':{port}' if port and port != default_port else '')


def normalize_scanlink_sites(values):
    sites = []
    for value in values if isinstance(values, (list, tuple)) else ():
        origin = normalize_scanlink_origin(value)
        if origin and origin not in sites:
            sites.append(origin)
    return sites[:SCANLINK_MAX_SITES]


def normalize_extra_config(value):
    """Normalize framework extras when present; preserve opaque project namespaces."""
    from .weather import normalize_weather_config
    result = dict(value) if isinstance(value, dict) else {}
    if isinstance(result.get('scanlink'), dict):
        result['scanlink'] = {
            **result['scanlink'],
            'enabled': _to_bool(result['scanlink'].get('enabled')),
            'sites': normalize_scanlink_sites(result['scanlink'].get('sites')),
        }
    if 'entry_clipboard' in result:
        result['entry_clipboard'] = normalize_entry_clipboard_config(result['entry_clipboard'])
    if 'weather' in result:
        result['weather'] = normalize_weather_config(result['weather'])
    if 'signin' in result:
        from .signin import normalize_signin_config
        result['signin'] = normalize_signin_config(result['signin'])
    if GROUP_HOME_URLS_KEY in result:
        urls = normalize_group_home_urls(result[GROUP_HOME_URLS_KEY])
        if urls:
            result[GROUP_HOME_URLS_KEY] = urls
        else:
            result.pop(GROUP_HOME_URLS_KEY)
    return result


def normalize_group_home_urls(value):
    """``{group name: landing url}`` with blank names and urls dropped."""
    if not isinstance(value, dict):
        return {}
    return {
        str(name).strip(): str(url).strip()
        for name, url in value.items()
        if str(name or '').strip() and str(url or '').strip()
    }


def normalize_titlebar_actions_order(value):
    if not isinstance(value, (list, tuple)):
        value = []
    normalized = []
    seen = set()
    for item in value:
        action_key = str(item or '').strip()
        if action_key in TITLEBAR_ACTIONS_ORDER_VALUES and action_key not in seen:
            normalized.append(action_key)
            seen.add(action_key)
    for action_key in TITLEBAR_ACTIONS_ORDER:
        if action_key in seen:
            continue
        neighbour = TITLEBAR_ACTIONS_JOIN.get(action_key)
        if neighbour in seen:
            normalized.insert(normalized.index(neighbour), action_key)
            seen.add(action_key)
            continue
        # Insert at the default order's position relative to what is already
        # placed, rather than appending: a key added by a later release belongs
        # where it was designed to sit, not behind every key the admin has ever
        # reordered.
        default_index = TITLEBAR_ACTIONS_ORDER.index(action_key)
        position = len(normalized)
        for index, placed in enumerate(normalized):
            if TITLEBAR_ACTIONS_ORDER.index(placed) > default_index:
                position = index
                break
        normalized.insert(position, action_key)
        seen.add(action_key)
    return normalized


def normalize_titlebar_config(titlebar_config):
    config = titlebar_config if isinstance(titlebar_config, dict) else {}
    normalized = default_titlebar_config()
    normalized['accent_edge'] = _to_bool(config.get('accent_edge', normalized['accent_edge']), normalized['accent_edge'])
    normalized['show_title'] = _to_bool(config.get('show_title', normalized['show_title']), normalized['show_title'])
    normalized['show_logo'] = _to_bool(config.get('show_logo', normalized['show_logo']), normalized['show_logo'])
    normalized['show_home_button'] = _to_bool(config.get('show_home_button', normalized['show_home_button']), normalized['show_home_button'])
    normalized['show_sections_button'] = _to_bool(config.get('show_sections_button'), normalized['show_sections_button'])
    normalized['hide_on_public_unauthenticated_index'] = _to_bool(config.get('hide_on_public_unauthenticated_index', normalized['hide_on_public_unauthenticated_index']), normalized['hide_on_public_unauthenticated_index'])

    buttons_shape = config.get('buttons_shape', config.get('home_shape'))
    if buttons_shape in TITLEBAR_HOME_SHAPE_VALUES:
        normalized['buttons_shape'] = buttons_shape
        normalized['home_shape'] = buttons_shape

    title_align = config.get('title_align')
    if title_align in TITLEBAR_ALIGN_VALUES:
        normalized['title_align'] = title_align

    title_size = config.get('title_size')
    if title_size in TITLEBAR_SIZE_VALUES:
        normalized['title_size'] = title_size

    height = config.get('height')
    if height in TITLEBAR_HEIGHT_VALUES:
        normalized['height'] = height

    surface = config.get('surface')
    if surface in TITLEBAR_SURFACE_VALUES:
        normalized['surface'] = surface

    logo_treatment = config.get('logo_treatment')
    if logo_treatment in TITLEBAR_LOGO_TREATMENT_VALUES:
        normalized['logo_treatment'] = logo_treatment

    logo_treatment_shape = config.get('logo_treatment_shape')
    if logo_treatment_shape in TITLEBAR_LOGO_TREATMENT_SHAPE_VALUES:
        normalized['logo_treatment_shape'] = logo_treatment_shape

    user_hub_style = config.get('user_hub_style')
    if user_hub_style in TITLEBAR_USER_HUB_STYLE_VALUES:
        normalized['user_hub_style'] = user_hub_style

    actions_layout = config.get('actions_layout')
    if actions_layout in TITLEBAR_ACTIONS_LAYOUT_VALUES:
        normalized['actions_layout'] = actions_layout

    normalized['show_language_switcher'] = _to_bool(config.get('show_language_switcher', normalized['show_language_switcher']), normalized['show_language_switcher'])

    normalized['actions_order'] = normalize_titlebar_actions_order(config.get('actions_order'))

    global_search_mode = config.get('global_search_mode')
    if global_search_mode in TITLEBAR_GLOBAL_SEARCH_VALUES:
        normalized['global_search_mode'] = global_search_mode
    normalized['global_search_include_data'] = _to_bool(config.get('global_search_include_data', normalized['global_search_include_data']), normalized['global_search_include_data'])
    return normalized


def normalize_search_config(value):
    config = value if isinstance(value, dict) else {}
    defaults = default_search_config()
    legacy_mode = config.get('global_search_mode', config.get('mode'))
    enabled = _to_bool(config.get('enabled'), legacy_mode != 'disabled')
    display_mode = config.get('display_mode', legacy_mode)
    if display_mode not in {'always', 'icon'}:
        display_mode = defaults['display_mode']
    return {
        'enabled': enabled,
        'display_mode': display_mode,
        'include_data': _to_bool(config.get(
                'include_data',
                config.get('global_search_include_data', defaults['include_data']),
            ), config.get('global_search_include_data', defaults['include_data'])),
    }


def search_config_legacy_values(value):
    search = normalize_search_config(value)
    return {
        'global_search_mode': search['display_mode'] if search['enabled'] else 'disabled',
        'global_search_include_data': search['include_data'],
    }


def normalize_login_config(value):
    config = value if isinstance(value, dict) else {}
    normalized = default_login_config()
    style = config.get('style')
    if style in LOGIN_STYLE_VALUES:
        normalized['style'] = style
    normalized['show_logo'] = _to_bool(config.get('show_logo', True), True)
    banner_color = str(config.get('banner_color') or '').strip()
    if banner_color:
        normalized['banner_color'] = banner_color
    logo_treatment = config.get('logo_treatment')
    if logo_treatment in TITLEBAR_LOGO_TREATMENT_VALUES:
        normalized['logo_treatment'] = logo_treatment
    logo_treatment_shape = config.get('logo_treatment_shape')
    if logo_treatment_shape in TITLEBAR_LOGO_TREATMENT_SHAPE_VALUES:
        normalized['logo_treatment_shape'] = logo_treatment_shape
    raw_hero = config.get('hero_message')
    if isinstance(raw_hero, dict):
        normalized['hero_message'] = {
            str(k): str(v or '').strip()
            for k, v in raw_hero.items()
            if str(k or '').strip()
        }
    else:
        normalized['hero_message'] = str(raw_hero or '').strip()
    return normalized


def normalize_sidebar_behavior(sidebar_config):
    config = sidebar_config if isinstance(sidebar_config, dict) else {}
    normalized = default_sidebar_config()
    normalized['enabled'] = _to_bool(config.get('enabled', normalized['enabled']), normalized['enabled'])
    if config.get('audience') in SIDEBAR_AUDIENCE_VALUES:
        normalized['audience'] = config['audience']
    normalized['accent_edge'] = _to_bool(config.get('accent_edge', normalized['accent_edge']), normalized['accent_edge'])
    normalized['home_url_name'] = config.get('home_url_name') if config.get('home_url_name') else None
    if isinstance(config.get('entries'), list):
        normalized['entries'] = [entry for entry in config.get('entries', []) if isinstance(entry, dict)]
    normalized['enable_reorder'] = _to_bool(config.get('enable_reorder', normalized['enable_reorder']), normalized['enable_reorder'])
    normalized['show_toolbar'] = _to_bool(config.get('show_toolbar', normalized['show_toolbar']), normalized['show_toolbar'])
    normalized['show_icons'] = _to_bool(config.get('show_icons', normalized['show_icons']), normalized['show_icons'])
    normalized['show_notification_badges'] = _to_bool(config.get('show_notification_badges', normalized['show_notification_badges']), normalized['show_notification_badges'])
    normalized['allow_user_density'] = _to_bool(config.get('allow_user_density', normalized['allow_user_density']), normalized['allow_user_density'])

    density = config.get('density')
    if density in SIDEBAR_DENSITY_VALUES:
        normalized['density'] = density

    collapse_mode = config.get('collapse_mode')
    if collapse_mode in SIDEBAR_COLLAPSE_MODE_VALUES:
        normalized['collapse_mode'] = collapse_mode

    normalized['toggle_icon'] = normalize_sidebar_toggle_icon(config.get('toggle_icon'))
    if config.get('toggle_position') in SIDEBAR_TOGGLE_POSITION_VALUES:
        normalized['toggle_position'] = config['toggle_position']

    if not normalized['show_icons'] and normalized['collapse_mode'] == 'icons':
        normalized['collapse_mode'] = 'hidden'

    return normalized


def normalize_sidebar_toggle_icon(value):
    """Coerce a stored toggle glyph to a safe Bootstrap Icons class name.

    The value is rendered straight into a `class` attribute, so anything that is
    not a plain `bi-*` token falls back to the default rather than being escaped
    into the markup.
    """
    icon = str(value or '').strip().lower()
    if not icon:
        return DEFAULT_SIDEBAR_TOGGLE_ICON
    if len(icon) > SIDEBAR_TOGGLE_ICON_MAX_LENGTH:
        return DEFAULT_SIDEBAR_TOGGLE_ICON
    if not re.fullmatch(SIDEBAR_TOGGLE_ICON_PATTERN, icon):
        return DEFAULT_SIDEBAR_TOGGLE_ICON
    return icon


def _bottom_bar_icon(value):
    icon = str(value or '').strip().lower()
    fits = len(icon) <= SIDEBAR_TOGGLE_ICON_MAX_LENGTH and re.fullmatch(SIDEBAR_TOGGLE_ICON_PATTERN, icon)
    return icon if fits else ''


def _bottom_bar_entries(value):
    entries = {}
    for raw in value if isinstance(value, list) else []:
        url_name = raw.get('url_name') if isinstance(raw, dict) and raw.get('kind', 'item') == 'item' else None
        url_name = url_name.strip() if isinstance(url_name, str) else ''
        if not url_name or url_name in entries:
            continue
        # The id is the page: one that names another would bring that page's permission along.
        entry = {'id': url_name, 'url_name': url_name}
        if labels := _normalize_navbar_labels(raw.get('labels')):
            entry['labels'] = labels
        if icon := _bottom_bar_icon(raw.get('icon')):
            entry['icon'] = icon
        entries[url_name] = entry
        if len(entries) == BOTTOM_BAR_MAX_ENTRIES:
            break
    return list(entries.values())


def normalize_bottom_bar_config(value):
    """The bar at the bottom of a phone's screen. Its entries name pages; who may see one is the page's to say."""
    config = value if isinstance(value, dict) else {}
    normalized = default_bottom_bar_config()
    normalized['enabled'] = _to_bool(config.get('enabled', False), False)
    if config.get('mode') in BOTTOM_BAR_MODE_VALUES:
        normalized['mode'] = config['mode']
    if config.get('source') in BOTTOM_BAR_SOURCE_VALUES:
        normalized['source'] = config['source']
    places = _to_int(config.get('places'), 0)
    if places in BOTTOM_BAR_PLACES_VALUES:
        normalized['places'] = places
    normalized['entries'] = _bottom_bar_entries(config.get('entries'))
    return normalized


def _normalize_navbar_labels(value):
    return clean_menu_labels(value, _normalize_language_code, lambda label: str(label or '').strip())


def _clean_navbar_node(raw_node, inner, level):
    if not isinstance(raw_node, dict):
        return []
    kind = 'route' if raw_node.get('kind') == 'route' else 'manual'
    node_id = str(raw_node.get('id') or '').strip()
    if not node_id:
        return []
    children = raw_node.get('children')
    node = {
        'kind': kind,
        'id': node_id[:180],
        'children': inner(children) if isinstance(children, list) and level + 1 < NAVBAR_LEVELS else [],
    }
    labels = _normalize_navbar_labels(raw_node.get('labels'))
    if labels:
        node['labels'] = labels
    url = str(raw_node.get('url') or '').strip()
    if url:
        node['url'] = url[:500]
    if kind == 'route':
        node['url_name'] = str(raw_node.get('url_name') or node_id).strip()[:255]
        if not node['url_name']:
            return []
    return [node]


def _normalize_navbar_nodes(value):
    return clean_menu_entries(value, _clean_navbar_node) if isinstance(value, list) else []


def normalize_navbar_config(navbar_config):
    config = navbar_config if isinstance(navbar_config, dict) else {}
    normalized = default_navbar_config()
    normalized['enabled'] = _to_bool(config.get('enabled', normalized['enabled']), normalized['enabled'])
    mode = config.get('default_mode')
    if mode in NAVBAR_MODE_VALUES:
        normalized['default_mode'] = mode
    normalized['allow_user_mode_override'] = _to_bool(config.get('allow_user_mode_override', normalized['allow_user_mode_override']), normalized['allow_user_mode_override'])
    root = config.get('root')
    root = root if isinstance(root, dict) else {}
    root_mode = str(root.get('mode') or DEFAULT_NAVBAR_ROOT_MODE).strip().lower()
    root_url_name = str(root.get('url_name') or '').strip()[:255]
    if root_mode not in NAVBAR_ROOT_MODE_VALUES or (root_mode == 'route' and not root_url_name):
        root_mode = DEFAULT_NAVBAR_ROOT_MODE
        root_url_name = ''
    normalized['root'] = {
        'mode': root_mode,
        'url_name': root_url_name if root_mode == 'route' else '',
    }
    hierarchy = config.get('hierarchy')
    hierarchy = hierarchy if isinstance(hierarchy, dict) else {}
    normalized['hierarchy'] = {
        'nodes': _normalize_navbar_nodes(hierarchy.get('nodes')),
    }
    return normalized


_LOG_ACTION_KEYS = ('create', 'update', 'delete')


def _normalize_log_section(value, defaults):
    section = value if isinstance(value, dict) else {}
    out = {
        'enabled': _to_bool(section.get('enabled', defaults['enabled']), defaults['enabled']),
        'default_actions': {},
        'retention_days': 0,
        'models': {},
    }
    base_actions = defaults['default_actions']
    raw_actions = section.get('default_actions') if isinstance(section.get('default_actions'), dict) else {}
    for key in _LOG_ACTION_KEYS:
        out['default_actions'][key] = _to_bool(raw_actions.get(key, base_actions.get(key, True)), base_actions.get(key, True))

    try:
        out['retention_days'] = max(0, int(section.get('retention_days', 0) or 0))
    except (TypeError, ValueError):
        out['retention_days'] = 0

    raw_models = section.get('models') if isinstance(section.get('models'), dict) else {}
    for raw_key, raw_override in raw_models.items():
        key = str(raw_key or '').strip().lower()
        if not key or '.' not in key or not isinstance(raw_override, dict):
            continue
        entry = {'enabled': _to_bool(raw_override.get('enabled', True), True)}
        raw_entry_actions = raw_override.get('actions') if isinstance(raw_override.get('actions'), dict) else {}
        actions = {}
        for act_key, act_val in raw_entry_actions.items():
            norm_act = str(act_key or '').strip().lower()
            if norm_act:
                actions[norm_act] = _to_bool(act_val, False)
        if actions:
            entry['actions'] = actions
        out['models'][key] = entry
    return out


def normalize_log_config(value):
    config = value if isinstance(value, dict) else {}
    defaults = default_log_config()
    normalized = {
        'enabled': _to_bool(config.get('enabled', True), True),
        'user': _normalize_log_section(config.get('user'), defaults['user']),
        'system': _normalize_log_section(config.get('system'), defaults['system']),
        'audit': {},
    }

    audit_in = config.get('audit') if isinstance(config.get('audit'), dict) else {}
    audit_defaults = defaults['audit']
    audit = {
        'enabled': True,
        'immutable': True,
        'retention_days': 0,
        'events': {},
    }
    try:
        audit['retention_days'] = max(0, int(audit_in.get('retention_days', 0) or 0))
    except (TypeError, ValueError):
        audit['retention_days'] = 0
    raw_events = audit_in.get('events') if isinstance(audit_in.get('events'), dict) else {}
    for event_key, default_on in audit_defaults['events'].items():
        audit['events'][event_key] = _to_bool(raw_events.get(event_key, default_on), default_on)
    normalized['audit'] = audit
    return normalized


def normalize_backup_config(value):
    config = settle_names('backup_config', value) if isinstance(value, dict) else {}
    defaults = default_backup_config()
    raw_target = str(config.get('auto_export_target') or defaults['auto_export_target']).strip().strip('/')
    target_parts = raw_target.split('/') if raw_target else []
    if (
        not target_parts
        or len(raw_target) > 180
        or any(part in {'', '.', '..'} or not _BACKUP_TARGET_SEGMENT_RE.fullmatch(part) for part in target_parts)
        or backup_folder_is_public(raw_target)
    ):
        raw_target = defaults['auto_export_target']

    excluded = config.get('exclude_models', defaults['exclude_models'])
    if isinstance(excluded, str):
        excluded = [excluded]
    if not isinstance(excluded, (list, tuple, set)):
        excluded = []
    normalized_excluded = []
    for value in excluded:
        model_key = str(value or '').strip().lower()
        if model_key and model_key not in normalized_excluded:
            normalized_excluded.append(model_key)

    return settle_names('backup_config', {
        'scheduled_enabled': _to_bool(config.get('scheduled_enabled'), defaults['scheduled_enabled']),
        'schedule_interval_hours': _to_int(
            config.get('schedule_interval_hours'),
            defaults['schedule_interval_hours'],
            min_value=1,
            max_value=8760,
        ),
        'retention_days': _to_int(
            config.get('retention_days'),
            defaults['retention_days'],
            min_value=0,
            max_value=3650,
        ),
        'max_backups_to_keep': _to_int(
            config.get('max_backups_to_keep'),
            defaults['max_backups_to_keep'],
            min_value=0,
            max_value=10000,
        ),
        'auto_export_target': raw_target,
        'run_in_background': _to_bool(config.get('run_in_background'), defaults['run_in_background']),
        'exclude_models': normalized_excluded,
        'stall_timeout_minutes': _to_int(
            config.get('stall_timeout_minutes'),
            defaults['stall_timeout_minutes'],
            min_value=2,
            max_value=1440,
        ),
        'auto_retry_enabled': _to_bool(config.get('auto_retry_enabled'), defaults['auto_retry_enabled']),
        'max_attempts': _to_int(
            config.get('max_attempts'),
            defaults['max_attempts'],
            min_value=1,
            max_value=10,
        ),
        'retry_delay_minutes': _to_int(
            config.get('retry_delay_minutes'),
            defaults['retry_delay_minutes'],
            min_value=0,
            max_value=1440,
        ),
        'incremental_enabled': _to_bool(config.get('incremental_enabled'), defaults['incremental_enabled']),
        'full_every_days': _to_int(
            config.get('full_every_days'),
            defaults['full_every_days'],
            min_value=1,
            max_value=365,
        ),
        'max_chain_length': _to_int(
            config.get('max_chain_length'),
            defaults['max_chain_length'],
            min_value=1,
            max_value=500,
        ),
    })


def normalize_profile_config(value):
    config = value if isinstance(value, dict) else {}
    defaults = default_profile_config()
    normalized = {
        'show_completion_widget': _to_bool(config.get('show_completion_widget', defaults['show_completion_widget']), defaults['show_completion_widget']),
        'show_session_device_cards': _to_bool(config.get('show_session_device_cards', defaults['show_session_device_cards']), defaults['show_session_device_cards']),
        'show_activity_feed': _to_bool(config.get('show_activity_feed', defaults['show_activity_feed']), defaults['show_activity_feed']),
        'security_nudges': DEFAULT_SECURITY_NUDGE,
        'allow_user_home_url': _to_bool(config.get('allow_user_home_url', defaults['allow_user_home_url']), defaults['allow_user_home_url']),
        'onboarding_enabled': _to_bool(config.get('onboarding_enabled', defaults['onboarding_enabled']), defaults['onboarding_enabled']),
        'onboarding_options': {},
    }
    nudge = config.get('security_nudges')
    if nudge in SECURITY_NUDGE_VALUES:
        normalized['security_nudges'] = nudge
    raw_options = config.get('onboarding_options') if isinstance(config.get('onboarding_options'), dict) else {}
    for key, default_on in defaults['onboarding_options'].items():
        normalized['onboarding_options'][key] = _to_bool(raw_options.get(key, default_on), default_on)
    return normalized


def normalize_notification_config(value=None):
    config = value if isinstance(value, dict) else {}
    defaults = default_notification_config()

    flash = config.get('flash') if isinstance(config.get('flash'), dict) else {}
    position = str(flash.get('position') or defaults['flash']['position']).strip()
    # The same corner under a second name, offered until 1.21.1.
    position = 'top_end' if position == 'titlebar_end' else position
    size = str(flash.get('size') or defaults['flash']['size']).strip()
    text_size = str(flash.get('text_size') or defaults['flash']['text_size']).strip()
    style = str(flash.get('style') or defaults['flash']['style']).strip()

    drawer = config.get('drawer') if isinstance(config.get('drawer'), dict) else {}
    bridge = config.get('bridge') if isinstance(config.get('bridge'), dict) else {}
    email = config.get('email') if isinstance(config.get('email'), dict) else {}
    retention = config.get('retention') if isinstance(config.get('retention'), dict) else {}
    automatic = config.get('automatic') if isinstance(config.get('automatic'), dict) else {}

    update = str(automatic.get('update') or defaults['automatic']['update']).strip()
    if update not in NOTIFICATION_UPDATE_MODES:
        update = defaults['automatic']['update']
    actor_flash_actions = automatic.get('actor_flash_actions')
    if not isinstance(actor_flash_actions, (list, tuple, set)):
        actor_flash_actions = defaults['automatic']['actor_flash_actions']

    return {
        'enabled': _to_bool(config.get('enabled'), defaults['enabled']),
        'flash': {
            'enabled': _to_bool(flash.get('enabled'), defaults['flash']['enabled']),
            'position': position if position in NOTIFICATION_FLASH_POSITIONS else defaults['flash']['position'],
            'size': size if size in NOTIFICATION_FLASH_SIZES else defaults['flash']['size'],
            'text_size': text_size if text_size in NOTIFICATION_FLASH_TEXT_SIZES else defaults['flash']['text_size'],
            'style': style if style in RIBBON_STYLE_VALUES else defaults['flash']['style'],
            'timeout_ms': _to_int(flash.get('timeout_ms'), defaults['flash']['timeout_ms'], min_value=0, max_value=60000),
            'max_visible': _to_int(flash.get('max_visible'), defaults['flash']['max_visible'], min_value=1, max_value=10),
        },
        'drawer': {
            'enabled': _to_bool(drawer.get('enabled'), defaults['drawer']['enabled']),
            'badge_enabled': _to_bool(drawer.get('badge_enabled'), defaults['drawer']['badge_enabled']),
            'preview_limit': _to_int(drawer.get('preview_limit'), defaults['drawer']['preview_limit'], min_value=1, max_value=50),
        },
        'bridge': {
            'django_messages_enabled': _to_bool(
                bridge.get('django_messages_enabled'),
                defaults['bridge']['django_messages_enabled'],
            ),
        },
        'email': {
            'enabled': _to_bool(email.get('enabled'), defaults['email']['enabled']),
            'default': _to_bool(email.get('default'), defaults['email']['default']),
        },
        'retention': {
            'default_expiry_days': _to_int(
                retention.get('default_expiry_days'),
                defaults['retention']['default_expiry_days'],
                min_value=0,
                max_value=3650,
            ),
        },
        'automatic': {
            'scoped_model_crud': _to_bool(
                automatic.get('scoped_model_crud'),
                defaults['automatic']['scoped_model_crud'],
            ),
            'create': _to_bool(automatic.get('create'), defaults['automatic']['create']),
            'update': update,
            'delete': _to_bool(automatic.get('delete'), defaults['automatic']['delete']),
            'actor_flash_actions': [
                str(action).strip().lower()
                for action in actor_flash_actions
                if str(action or '').strip()
            ],
            'watchable': _to_bool(automatic.get('watchable'), defaults['automatic']['watchable']),
            'include_actor': _to_bool(automatic.get('include_actor'), defaults['automatic']['include_actor']),
        },
    }


__all__ = [
    '_normalize_client_ip_header_name',
    '_normalize_language_code',
    '_normalize_navbar_labels',
    '_normalize_navbar_nodes',
    'normalize_allowed_fonts',
    'normalize_auth_config',
    'normalize_backup_config',
    'normalize_client_ip_config',
    'normalize_default_fonts',
    'normalize_email_config',
    'email_config_fingerprint',
    'normalize_extra_config',
    'normalize_group_home_urls',
    'normalize_language_catalog',
    'normalize_language_config',
    'normalize_layout_config',
    'normalize_log_config',
    'normalize_login_config',
    'normalize_navbar_config',
    'normalize_notification_config',
    'normalize_profile_config',
    'normalize_public_root_config',
    'normalize_registration_config',
    'normalize_sidebar_behavior',
    'normalize_sidebar_toggle_icon',
    'normalize_theme_config',
    'normalize_titlebar_actions_order',
    'normalize_titlebar_config',
    'normalize_typography_config',
]


def _normalize_overlay(strip):
    """The presentation an administrator may change on an already-built strip.

    This is the half of a stored strip that carries no meaning: which tabs show,
    in what order, under what name and icon. It applies to a strip however that
    strip was declared — including one whose lookups are `Q` objects or a
    request-scoped queryset, which JSON could never express and which therefore
    used to put the whole model out of reach.
    """
    overlay = {}
    hidden = strip.get('hidden')
    if isinstance(hidden, (list, tuple)):
        keys = [str(key) for key in hidden]
        if keys:
            overlay['hidden'] = keys
    order = strip.get('order')
    if isinstance(order, (list, tuple)):
        keys = [str(key) for key in order]
        if keys:
            overlay['order'] = keys
    icons = strip.get('icons')
    if isinstance(icons, dict):
        cleaned = {
            str(key): str(text).strip()
            for key, text in icons.items()
            if str(text or '').strip()
        }
        if cleaned:
            overlay['icons'] = cleaned

    # A renamed tab is renamed *per language*, the way every other name an
    # operator sets in Settings is. A bare string is read as one name for every
    # language, which is what the shape was before and what a hand-patched
    # config still means.
    labels = strip.get('labels')
    if isinstance(labels, dict):
        cleaned = {}
        for key, value in labels.items():
            if isinstance(value, dict):
                per_language = {
                    str(code): str(text).strip()
                    for code, text in value.items()
                    if str(text or '').strip()
                }
                if per_language:
                    cleaned[str(key)] = per_language
            elif str(value or '').strip():
                cleaned[str(key)] = str(value).strip()
        if cleaned:
            overlay['labels'] = cleaned
    return overlay


def normalize_ribbon_config(value):
    """Clean a stored tab-strip config.

    Everything here is defensive: this JSON is edited by a builder, imported
    from another deployment, and hand-patched in a shell. A malformed strip must
    fall out rather than raise on a page render, because the failure would land
    on a list page rather than in the editor that caused it.

    A model has two strip lists. ``strips`` stores overlays and removals for
    strips declared by the view. ``extra_strips`` stores strips created in
    System Settings. ``custom_actions`` stores administrator-created buttons
    under the route/view host that should render them.
    """
    from .constants import RIBBON_TAB_SOURCE_TYPES

    cfg = value if isinstance(value, dict) else {}
    cleaned = {}

    for model_key, entry in cfg.items():
        if not isinstance(model_key, str) or '.' not in model_key:
            continue
        if not isinstance(entry, dict):
            continue

        declared = []
        for strip in entry.get('strips') or []:
            if not isinstance(strip, dict):
                continue
            kept = _normalize_declared_ribbon_strip(strip)
            if kept is not None:
                declared.append(kept)

        extra = []
        for strip in entry.get('extra_strips') or []:
            if not isinstance(strip, dict):
                continue
            kept = _normalize_extra_ribbon_strip(strip, RIBBON_TAB_SOURCE_TYPES)
            if kept is not None:
                extra.append(kept)

        custom_actions = _normalize_ribbon_custom_actions(entry.get('custom_actions'))
        action_overlays = _normalize_ribbon_action_overlays(entry.get('actions'))
        action_order = {}
        raw_order = entry.get('action_order')
        if isinstance(raw_order, dict):
            for host, keys in raw_order.items():
                if isinstance(host, str) and host.strip() and isinstance(keys, (list, tuple)):
                    ordered = list(dict.fromkeys(key for key in keys
                        if isinstance(key, str) and key.startswith('dest:') and key[5:].strip()))
                    if ordered:
                        action_order[host] = ordered

        if declared or extra or custom_actions or action_overlays or action_order:
            model_entry = {}
            if declared:
                model_entry['strips'] = declared
            if extra:
                model_entry['extra_strips'] = extra
            if custom_actions:
                model_entry['custom_actions'] = custom_actions
            if action_overlays:
                model_entry['actions'] = action_overlays
            if action_order:
                model_entry['action_order'] = action_order
            cleaned[model_key] = model_entry

    return cleaned


def _normalize_ribbon_action_overlays(value):
    """Administrator edits to the buttons a view declares in code.

    Keyed by destination — `modal:<url>` or `url:<url>` — because that is what a
    button *is*: the same identity the runtime dedupes on, and stable across a
    view reordering its `ribbon_actions`. An entry carries only what was changed:
    `enabled: false` for a removed button, `labels` for renames, `icon` for a new
    glyph. An empty entry is dropped, which is what Restore leaves behind.
    """
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for raw_key, raw_overlay in value.items():
        key = str(raw_key or '').strip()
        if not key or not isinstance(raw_overlay, dict):
            continue
        overlay = {}
        if raw_overlay.get('enabled') is False:
            overlay['enabled'] = False
        labels = _normalize_ribbon_action_labels(raw_overlay)
        if labels:
            overlay['labels'] = labels
        icon = str(raw_overlay.get('icon') or '').strip()
        if icon:
            overlay['icon'] = icon
        if overlay:
            cleaned[key] = overlay
    return cleaned


def _normalize_ribbon_custom_actions(value):
    grouped = {}
    if isinstance(value, dict):
        candidates = value.items()
    elif isinstance(value, (list, tuple)):
        candidates = (('*', value),)
    else:
        return {}

    for raw_host_key, raw_actions in candidates:
        host_key = str(raw_host_key or '').strip()
        if host_key != '*' and not _RIBBON_ACTION_HOST_RE.match(host_key):
            continue
        if not isinstance(raw_actions, (list, tuple)):
            continue
        actions = []
        for raw_action in raw_actions:
            if not isinstance(raw_action, dict):
                continue
            action = _normalize_ribbon_custom_action(raw_action)
            if action is not None:
                actions.append(action)
        if actions:
            grouped[host_key] = actions
    return grouped


def _normalize_ribbon_custom_action(action):
    if action.get('html'):
        return None
    action_id = str(action.get('id') or action.get('key') or '').strip()
    if not _RIBBON_ACTION_ID_RE.match(action_id):
        return None

    labels = _normalize_ribbon_action_labels(action)
    label = str(action.get('label') or '').strip()
    if not labels and not label:
        return None

    destination = _normalize_ribbon_action_destination(action.get('destination'))
    url = _normalize_ribbon_local_url(action.get('url'))
    attrs = _normalize_ribbon_action_attrs(action.get('attrs'))
    if destination:
        if destination['kind'] == 'modal':
            attrs.setdefault('data-dynamic-modal', destination['url'])
            title = _first_ribbon_action_label(labels, label) or destination.get('label')
            if title:
                attrs.setdefault('data-modal-title', title[:160])
        elif not url:
            url = destination['url']
    if not url and not attrs.get('data-dynamic-modal') and not attrs.get('formaction'):
        return None

    cleaned = {'id': action_id}
    if labels:
        cleaned['labels'] = labels
    elif label:
        cleaned['label'] = label[:120]
    icon = _normalize_ribbon_action_icon(action.get('icon'))
    if icon:
        cleaned['icon'] = icon
    css_class = str(action.get('css_class') or action.get('btn_class') or '').strip()
    if css_class:
        cleaned['css_class'] = css_class[:160]
    action_type = str(action.get('type') or '').strip().lower()
    if action_type in {'button', 'submit', 'reset'}:
        cleaned['type'] = action_type
    permission = str(action.get('permission') or '').strip()
    if permission and _RIBBON_ACTION_PERMISSION_RE.match(permission):
        cleaned['permission'] = permission
    permissions = _normalize_ribbon_action_permissions(action.get('permissions'))
    if not permissions and destination:
        permissions = destination.get('permissions') or []
    if permissions:
        cleaned['permissions'] = permissions
    if url:
        cleaned['url'] = url
    if attrs:
        cleaned['attrs'] = attrs
    if destination:
        cleaned['destination'] = destination
    return cleaned


def _normalize_ribbon_action_labels(action):
    labels = action.get('labels')
    if not isinstance(labels, dict):
        return {}
    cleaned = {}
    for raw_code, raw_text in labels.items():
        code = _normalize_language_code(raw_code)
        text = str(raw_text or '').strip()
        if code and text:
            cleaned[code] = text[:120]
    return cleaned


def _normalize_ribbon_local_url(value):
    raw = str(value or '').strip()
    if not raw or len(raw) > 2048:
        return ''
    lowered = raw.lower()
    if lowered.startswith(('javascript:', 'data:', 'vbscript:', '//')):
        return ''
    parts = urlsplit(raw)
    if parts.scheme or parts.netloc:
        return ''
    if not raw.startswith(('/', '?', '#')):
        return ''
    return raw


def _normalize_ribbon_action_permissions(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return []
    cleaned = []
    for item in value:
        permission = str(item or '').strip()
        if permission and _RIBBON_ACTION_PERMISSION_RE.match(permission) and permission not in cleaned:
            cleaned.append(permission)
    return cleaned


def _first_ribbon_action_label(labels, label=''):
    text = str(label or '').strip()
    if text:
        return text
    for value in (labels or {}).values():
        text = str(value or '').strip()
        if text:
            return text
    return ''


def _normalize_ribbon_action_destination(value):
    if not isinstance(value, dict):
        return {}
    kind = str(value.get('kind') or '').strip().lower()
    if kind not in {'page', 'form', 'modal'}:
        return {}
    url = _normalize_ribbon_local_url(value.get('url'))
    if not url:
        return {}
    destination = {'kind': kind, 'url': url}
    route_name = str(value.get('route_name') or '').strip()
    if route_name and _RIBBON_ACTION_HOST_RE.match(route_name):
        destination['route_name'] = route_name
    label = str(value.get('label') or '').strip()
    if label:
        destination['label'] = label[:120]
    permissions = _normalize_ribbon_action_permissions(value.get('permissions'))
    if permissions:
        destination['permissions'] = permissions
    return destination


def _normalize_ribbon_action_icon(value):
    raw = str(value or '').strip()
    if not raw or len(raw) > 80:
        return ''
    return ' '.join(part for part in raw.split() if re.match(r'^[A-Za-z0-9_-]+$', part))[:80]


def _normalize_ribbon_action_attrs(value):
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for raw_key, raw_value in value.items():
        key = str(raw_key or '').strip().lower()
        if key not in _RIBBON_ACTION_SAFE_ATTRS:
            continue
        text = str(raw_value or '').strip()
        if not text:
            continue
        if key in _RIBBON_ACTION_LOCAL_URL_ATTRS:
            text = _normalize_ribbon_local_url(text)
            if not text:
                continue
        elif key == 'formmethod':
            text = text.lower()
            if text not in {'get', 'post'}:
                continue
        elif key == 'form' and not re.match(r'^[A-Za-z][A-Za-z0-9_-]{0,79}$', text):
            continue
        else:
            text = text[:160]
        cleaned[key] = text
    return cleaned


def _normalize_declared_ribbon_strip(strip):
    """One declared strip: removal plus presentation overlay."""
    disabled = strip.get('enabled') is False
    overlay = _normalize_overlay(strip)
    if not disabled and not overlay:
        return None

    entry = dict(overlay)
    if disabled:
        entry['enabled'] = False
    param = str(strip.get('param') or '').strip()
    if param:
        entry['param'] = param
    try:
        index = int(strip.get('index'))
    except (TypeError, ValueError):
        index = None
    if index is not None and index < 0:
        index = None
    if not param and index is None:
        return None
    if index is not None:
        entry['index'] = index
    return entry


def _normalize_ribbon_source_lookup(value):
    """A source's shared filter, as JSON-safe `field -> value` pairs.

    Stored config reaches `queryset.filter(**lookup)`, so this stays deliberately
    narrow: plain field paths mapped to scalars or a list of them. No `Q`, no
    callables, nothing that could arrive from an imported settings file and run.
    """
    if not isinstance(value, dict):
        return {}
    cleaned = {}
    for key, raw in value.items():
        name = str(key or '').strip()
        # A field path, optionally with lookups: `is_hidden`, `zone__slug__in`.
        if not name or not all(part.isidentifier() for part in name.split('__') if part):
            continue
        if isinstance(raw, (list, tuple)):
            items = [item for item in raw if isinstance(item, (str, int, float, bool))]
            if items:
                cleaned[name] = list(items)
        elif isinstance(raw, (str, int, float, bool)) or raw is None:
            cleaned[name] = raw
    return cleaned


def normalize_ribbon_preview(strip):
    """The param and sources of a strip that is not saved yet, as saving would keep them, or None."""
    from .constants import RIBBON_TAB_SOURCE_TYPES

    sources = (_normalize_extra_ribbon_strip({'sources': strip.get('sources')}, RIBBON_TAB_SOURCE_TYPES) or {}).get('sources')
    return {'param': str(strip.get('param') or 'tab'), 'sources': sources} if sources else None


def _normalize_extra_ribbon_strip(strip, RIBBON_TAB_SOURCE_TYPES):
    """One Settings-created strip: sources plus its own presentation overlay."""
    sources = []
    for source in (strip.get('sources') or []):
        if not isinstance(source, dict):
            continue
        kind = str(source.get('type') or '').strip()
        if kind not in RIBBON_TAB_SOURCE_TYPES:
            continue
        entry = {'type': kind}
        if kind in ('field', 'flag'):
            field = str(source.get('field') or '').strip()
            if not field:
                continue
            entry['field'] = field
        if kind == 'static':
            entry['key'] = str(source.get('key') or '').strip()
            if not entry['key']:
                continue
        for optional in ('label', 'icon'):
            text = str(source.get(optional) or '').strip()
            if text:
                entry[optional] = text
        for listed in ('only', 'exclude'):
            values = source.get(listed)
            if isinstance(values, (list, tuple)) and values:
                entry[listed] = [str(v) for v in values]
        # `lookup` and `permission` were dropped here even though the render layer
        # has always honoured a lookup. A strip needing either had to be built in
        # Python, and a view that does that overrides `get_ribbon_strips()` and
        # stops merging configured strips at all — so the builder silently ignored
        # anything an administrator added to that page.
        lookup = _normalize_ribbon_source_lookup(source.get('lookup'))
        if lookup:
            entry['lookup'] = lookup
        permission = str(source.get('permission') or '').strip()
        if permission:
            entry['permission'] = permission[:150]
        sources.append(entry)

    if not sources:
        return None

    entry = dict(_normalize_overlay(strip))
    entry['sources'] = sources
    param = str(strip.get('param') or '').strip()
    if param:
        entry['param'] = param
    relation = str(strip.get('relation') or '').strip()
    if relation in {'child', 'axis'}:
        entry['relation'] = relation
    label = str(strip.get('label') or '').strip()
    if label:
        entry['label'] = label
    default = str(strip.get('default') or '').strip()
    if default:
        entry['default'] = default
    drop = strip.get('drop')
    if isinstance(drop, (list, tuple)) and drop:
        entry['drop'] = [str(d) for d in drop]
    when = strip.get('when')
    if isinstance(when, str) and when.strip():
        entry['when'] = when.strip()
    elif isinstance(when, (list, tuple)) and when:
        entry['when'] = [str(w) for w in when if str(w).strip()]
    return entry
