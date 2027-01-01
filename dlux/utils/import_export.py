"""dlux.utils.import_export — System-settings export/import payload handling.

Split from the original ``dlux/utils.py`` (kept intact, inert).
"""
import base64
import hashlib
import json
import math
import os
import re
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import inspect
from pathlib import Path, PurePosixPath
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
from django.utils.module_loading import import_string
from ..system.constants import (
    DEFAULT_HOME_URL,
    JSON_ONLY_LAYOUT_KEYS,
    DEFAULT_NAVBAR_MODE,
    DEFAULT_SIDEBAR_COLLAPSE_MODE,
    DEFAULT_SIDEBAR_DENSITY,
    DEFAULT_TABLE_DENSITY,
    EMAIL_CONFIG_RESULT_FIELDS,
    REGISTRATION_ACTIVATION_AUTO_LOGIN,
    REGISTRATION_ACTIVATION_VALUES,
    REGISTRATION_METHOD_VALUES,
    NAVBAR_MODE_VALUES,
    SIDEBAR_COLLAPSE_MODE_VALUES,
    SIDEBAR_DENSITY_VALUES,
    TABLE_DENSITY_VALUES,
    THEME_PICKER_LOCATION_VALUES,
    TITLEBAR_ALIGN_VALUES,
    TITLEBAR_HEIGHT_VALUES,
    TITLEBAR_HOME_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_VALUES,
    TITLEBAR_SIZE_VALUES,
    TITLEBAR_SURFACE_VALUES,
)
from ..fonts import DEFAULT_FONT_SLUG, get_builtin_fonts
from ..themes import is_valid_theme, normalize_allowed_themes
from ..translations import get_current_language_code, get_strings
from ..system.normalizers import email_config_fingerprint, homepage_config_legacy_values
from ..system.old_names import (
    HOMEPAGE_NAMES, PUBLIC_PAGE_KEYS, WITHOUT_EFFECT, homepage_by_old_names, switches_in_place,
)
from ..system.options_style import CHOSEN, REV_KEY, options_style_in_force
from ..system.registry import get_exportable_settings, get_import_aliases, normalize_config_group
# try-except for django_filters as it might not be installed (though likely is)
try:
    import django_filters
except ImportError:
    django_filters = None

# ── intra-package imports (shared + feature deps) ──
from .common import _coerce_import_bool
from .config import (
    expand_system_config_groups,
    normalize_allowed_fonts,
    normalize_auth_config,
    normalize_backup_config,
    normalize_client_ip_config,
    normalize_default_fonts,
    normalize_email_config,
    normalize_extra_config,
    normalize_homepage_config,
    normalize_layout_config,
    normalize_log_config,
    normalize_login_config,
    normalize_profile_config,
    normalize_notification_config,
    normalize_search_config,
    normalize_system_names,
    normalize_titlebar_config,
)
from .localization import _normalize_language_code, normalize_language_catalog

SYSTEM_SETTINGS_EXPORT_FORMAT = 'django-lux.system-settings'

SYSTEM_SETTINGS_EXPORT_VERSION = 1

SYSTEM_SETTINGS_EXPORT_FIELDS = get_exportable_settings()

SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_APPLIED = 'applied'
SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_CONFIGURED = 'configured'
SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_MISSING = 'missing'
SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_SKIPPED = 'skipped'

# System Import Export - Helper extracts portable names from file fields.
def _field_file_name(value):
    if isinstance(value, FieldFile):
        return value.name or ''
    return str(value or '')

# System Import Export - Function serializes DB-backed settings for transport.
def export_system_settings_payload(instance=None):
    """Return a portable JSON payload for DB-backed setup settings."""
    from ..discovery import sanitize_bottom_bar_config, sanitize_navbar_config, sanitize_sidebar_config

    if instance is None:
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        instance = SystemSettings.load()

    from dlux import __version__

    data = {}
    auth_export = normalize_auth_config(getattr(instance, 'auth_config', None) or {})
    layout_export = normalize_layout_config(getattr(instance, 'layout_config', None) or {})
    homepage_copies = homepage_config_legacy_values(getattr(instance, 'homepage_config', None))
    homepage_copies.update(homepage_copies.pop('public_root_config'))
    from ..system.constants import TABLE_CONFIG_KEYS
    asset_fields = {
        'logo': 'logo_asset',
        'favicon': 'favicon_asset',
        'login_logo': 'login_logo_asset',
        'login_background': 'login_background_asset',
    }
    for field_name in SYSTEM_SETTINGS_EXPORT_FIELDS:
        if field_name in (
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
        ):
            # These toggles/knobs are stored in the consolidated auth_config JSON
            # field; keep exporting them as flat keys for backward-compatible
            # import files.
            value = auth_export.get(field_name)
        elif field_name in homepage_copies:
            value = homepage_copies[field_name]
        elif field_name in TABLE_CONFIG_KEYS:
            value = getattr(instance, field_name)
        elif field_name == 'options_style':
            value = options_style_in_force(instance)
        elif field_name in JSON_ONLY_LAYOUT_KEYS:
            # No legacy column for these: export them from layout_config.
            value = layout_export.get(field_name)
        elif field_name in asset_fields:
            asset = getattr(instance, asset_fields[field_name], None)
            value = getattr(asset, 'file', None)
            if not value and field_name in {'logo', 'favicon'}:
                value = getattr(instance, field_name, None)
        else:
            value = getattr(instance, field_name, None)
        if field_name in asset_fields:
            data[field_name] = _field_file_name(value)
        elif field_name == 'languages':
            data[field_name] = normalize_language_catalog(value)
        elif field_name == 'system_names':
            data[field_name] = normalize_system_names(value)
        elif field_name == 'sidebar_config':
            data[field_name] = sanitize_sidebar_config(value, allow_system_items=True)
        elif field_name == 'bottom_bar_config':
            # Nothing stored stays nothing, so that an undo gives the project's own bar back.
            data[field_name] = sanitize_bottom_bar_config(value) if value else {}
        elif field_name == 'navbar_config':
            data[field_name] = sanitize_navbar_config(value)
        elif field_name == 'log_config':
            data[field_name] = normalize_log_config(value)
        elif field_name == 'profile_config':
            data[field_name] = normalize_profile_config(value)
        elif field_name == 'backup_config':
            data[field_name] = normalize_backup_config(value)
        elif field_name == 'extra_config':
            from ..system.weather import portable_extra_config
            data[field_name] = portable_extra_config(normalize_extra_config(value))
        elif field_name == 'email_config':
            data[field_name] = normalize_email_config(value, redact_secret=True)
        elif field_name == 'client_ip_config':
            data[field_name] = normalize_client_ip_config(value)
        elif field_name == 'homepage_config':
            data[field_name] = normalize_homepage_config(value)
        elif field_name == 'titlebar_config':
            data[field_name] = normalize_titlebar_config(value)
        elif field_name == 'search_config':
            data[field_name] = normalize_search_config(value)
        elif field_name == 'notification_config':
            data[field_name] = normalize_notification_config(value)
        elif field_name == 'login_config':
            data[field_name] = normalize_login_config(value)
        elif field_name in ('tables_config', 'ribbon_config'):
            data[field_name] = normalize_config_group(field_name, value)
        elif field_name == 'allowed_themes':
            data[field_name] = list(normalize_allowed_themes(value))
        elif field_name == 'allowed_fonts':
            data[field_name] = list(normalize_allowed_fonts(value))
        elif field_name == 'default_fonts':
            data[field_name] = normalize_default_fonts(value, allowed_fonts=getattr(instance, 'allowed_fonts', None))
        else:
            data[field_name] = deepcopy(value)

    return {
        'format': SYSTEM_SETTINGS_EXPORT_FORMAT,
        'version': SYSTEM_SETTINGS_EXPORT_VERSION,
        'dlux_version': __version__,
        REV_KEY: CHOSEN,
        'settings': data,
    }

# A config export is small. Anything much larger is not one, and parsing it
# would only waste memory before failing.
SYSTEM_SETTINGS_IMPORT_MAX_BYTES = 2 * 1024 * 1024


class SettingsImportError(ValueError):
    """An uploaded settings file that cannot be imported. ``code`` names the
    translated message: ``too_large``, ``invalid_json``, ``broken_text``, ``too_long`` or
    ``invalid_file``. ``setting`` and ``limit`` say which text is too long, and for how many characters."""

    def __init__(self, code, *, setting='', limit=0):
        super().__init__(code)
        self.code, self.setting, self.limit = code, setting, limit


def _finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f'non-finite number {text}')
    return value


def _refuse_constant(name):
    raise ValueError(f'{name} is not JSON')


def refuse_broken_text(payload):
    """Half of an emoji and NUL are valid JSON that no page and no PostgreSQL column can hold."""
    waiting = [payload]
    while waiting:
        item = waiting.pop()
        if isinstance(item, dict):
            waiting.extend(item)
            waiting.extend(item.values())
        elif isinstance(item, list):
            waiting.extend(item)
        elif isinstance(item, str) and ('\0' in item or any('\ud800' <= char <= '\udfff' for char in item)):
            raise SettingsImportError('broken_text')


def _refuse_long_text(settings):
    """A text that its column cannot hold; the row would refuse it later, without saying which one."""
    texts = {**settings}
    if 'homepage_config' in settings:
        texts['home_url'] = normalize_homepage_config(settings['homepage_config'])['default_url']
    for field in apps.get_model('dlux', 'SystemSettings')._meta.concrete_fields:
        text = texts.get(field.name)
        if field.max_length and isinstance(text, str) and len(text) > field.max_length:
            raise SettingsImportError('too_long', setting=field.name, limit=field.max_length)


def read_system_settings_import(raw, *, reviewed=True, max_bytes=SYSTEM_SETTINGS_IMPORT_MAX_BYTES):
    """Parse and normalize an uploaded settings file (bytes or text).

    ``reviewed=False`` is for a file whose settings nobody ticks one by one: it brings its
    Options style only when it says that somebody chose it. ``max_bytes=None`` is for a file of
    this server, which may be of any size.

    Raises ``SettingsImportError`` for every file it cannot import: too large,
    not UTF-8 JSON (a UTF-8 byte-order mark is allowed), NaN or infinite numbers,
    nesting deep enough to exhaust the parser, a character no page can show, a text
    longer than its column, or not a settings payload.
    """
    if isinstance(raw, str):
        raw = raw.encode('utf-8')
    raw = raw or b''
    if max_bytes is not None and len(raw) > max_bytes:
        raise SettingsImportError('too_large')
    try:
        payload = json.loads(
            raw.decode('utf-8-sig') or '{}',
            parse_constant=_refuse_constant,
            parse_float=_finite_float,
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise SettingsImportError('invalid_json') from exc
    refuse_broken_text(payload)
    try:
        found = normalize_system_settings_import_payload(payload if reviewed else without_unmarked_style(payload))
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise SettingsImportError('invalid_file') from exc
    _refuse_long_text(found)
    return payload, found


def without_unmarked_style(payload):
    """The settings file without an Options style that it does not mark as chosen, for where nobody reviews it.

    The mark (``dlux.system.options_style``) stands beside the settings, or among them in a file
    that is only settings.
    """
    if not isinstance(payload, dict):
        return payload
    exported = payload.get('format') == SYSTEM_SETTINGS_EXPORT_FORMAT
    settings = payload.get('settings') if exported else payload
    if not isinstance(settings, dict) or payload.get(REV_KEY) or settings.get(REV_KEY):
        return payload
    layouts = {'layout_config', *(name for name, column in get_import_aliases().items() if column == 'layout_config')}
    kept = {
        name: {key: inner for key, inner in value.items() if key != 'options_style'}
        if name in layouts and isinstance(value, dict) else value
        for name, value in settings.items() if name != 'options_style'
    }
    return {**payload, 'settings': kept} if exported else kept


def settings_import_error_message(error, strings):
    return {
        'too_large': strings.get('settings_import_too_large', 'That file is too large to be a settings export.'),
        'invalid_json': strings.get('settings_import_invalid_json', 'That file is not valid JSON.'),
        'broken_text': strings.get('settings_import_broken_text', 'That file holds a character that cannot be shown, such as half of an emoji.'),
        'too_long': strings.get(
            'settings_import_too_long', 'The setting {setting} in that file is too long: it may have {limit} characters at most.',
        ).format(setting=error.setting, limit=error.limit),
    }.get(error.code) or strings.get('settings_import_invalid_file', 'That file is not a settings export.')


def _setting_may_be_empty(field_name):
    try:
        return apps.get_model('dlux', 'SystemSettings')._meta.get_field(field_name).null
    except FieldDoesNotExist:
        return False


def _with_public_page_by_its_name(settings):
    """The older group of the public page under one name: its settings are looked for by that name."""
    names = {name for name, column in get_import_aliases().items() if column == 'public_root_config'}
    given = next((settings[name] for name in names if isinstance(settings.get(name), dict)), None)
    if given is None:
        return settings
    return {'public_root_config': given, **{name: value for name, value in settings.items() if name not in names}}


# System Import Export - Function validates exported or raw settings payloads.
def normalize_system_settings_import_payload(payload, *, drop_unknown_routes=True):
    """Validate and normalize an exported setup payload or a direct settings dict.

    ``drop_unknown_routes=False`` is for this project's own settings (a form save, a
    revert): the menus keep entries they do not draw until somebody removes them.
    """
    from ..discovery import sanitize_bottom_bar_config, sanitize_navbar_config, sanitize_sidebar_config

    if not isinstance(payload, dict):
        raise ValueError("Setup import must be a JSON object.")

    raw_settings = payload.get('settings') if payload.get('format') == SYSTEM_SETTINGS_EXPORT_FORMAT else payload
    if not isinstance(raw_settings, dict):
        raise ValueError("Setup import is missing a valid settings object.")
    raw_settings = switches_in_place(_with_public_page_by_its_name(raw_settings), get_import_aliases())
    original_keys = set(raw_settings)
    supplied_settings = deepcopy(raw_settings)
    explicit_homepage_config = any(
        key in raw_settings for key in ('homepage_config', 'homepage', 'public_homepage')
    )
    explicit_search_config = any(
        key in raw_settings for key in ('search_config', 'search', 'global_search')
    )
    raw_settings = expand_system_config_groups(raw_settings)
    if not explicit_homepage_config:
        for key in ('homepage_config', 'homepage', 'public_homepage'):
            raw_settings.pop(key, None)
        public_keys = {*PUBLIC_PAGE_KEYS, *WITHOUT_EFFECT}
        allowed_legacy_keys = set(original_keys)
        if 'public_root_config' in original_keys:
            allowed_legacy_keys.update(public_keys)
        for key in {'home_url', *public_keys} - allowed_legacy_keys:
            raw_settings.pop(key, None)
    if not explicit_search_config:
        for key in ('search_config', 'search', 'global_search'):
            raw_settings.pop(key, None)
    if not original_keys.intersection({'profile_config', 'profile', 'profile_page', 'onboarding'}):
        raw_settings.pop('profile_config', None)
        raw_settings.pop('profile', None)
    if (
        explicit_search_config
        and not original_keys.intersection({'titlebar_config', 'titlebar', 'topbar'})
    ):
        raw_settings.pop('titlebar_config', None)
        raw_settings.pop('titlebar', None)

    normalized = {}
    for field_name in SYSTEM_SETTINGS_EXPORT_FIELDS:
        if field_name in raw_settings:
            normalized[field_name] = deepcopy(raw_settings[field_name])
    for source_name, target_name in get_import_aliases().items():
        if target_name not in normalized and source_name in raw_settings:
            normalized[target_name] = deepcopy(raw_settings[source_name])
    # null says nothing about a setting that always has a value.
    normalized = {
        name: value for name, value in normalized.items() if value is not None or _setting_may_be_empty(name)
    }

    if 'system_names' in normalized:
        normalized['system_names'] = normalize_system_names(normalized['system_names'])
    if 'languages' in normalized:
        normalized['languages'] = normalize_language_catalog(normalized['languages'])
    if 'translations_override' in normalized and not isinstance(normalized['translations_override'], dict):
        normalized['translations_override'] = {}
    # Imported navigation routinely names routes this project never had or has
    # since removed. Pruning them here keeps the builders showing only entries
    # that can actually render.
    if 'sidebar_config' in normalized:
        normalized['sidebar_config'] = sanitize_sidebar_config(
            normalized['sidebar_config'],
            allow_system_items=True,
            drop_unknown_routes=drop_unknown_routes,
        )
    if 'bottom_bar_config' in normalized:
        normalized['bottom_bar_config'] = sanitize_bottom_bar_config(
            normalized['bottom_bar_config'],
            drop_unknown_routes=drop_unknown_routes,
        )
    if 'navbar_config' in normalized:
        normalized['navbar_config'] = sanitize_navbar_config(
            normalized['navbar_config'],
            drop_unknown_routes=drop_unknown_routes,
        )
    if 'log_config' in normalized:
        normalized['log_config'] = normalize_log_config(normalized['log_config'])
    if 'profile_config' in normalized:
        normalized['profile_config'] = normalize_profile_config(normalized['profile_config'])
    if 'backup_config' in normalized:
        normalized['backup_config'] = normalize_backup_config(normalized['backup_config'])
    if 'email_config' in normalized:
        normalized['email_config'] = normalize_email_config(normalized['email_config'], redact_secret=True)
    if 'client_ip_config' in normalized:
        normalized['client_ip_config'] = normalize_client_ip_config(normalized['client_ip_config'])
    if 'homepage_config' in normalized:
        normalized['homepage_config'] = normalize_homepage_config(normalized['homepage_config'])
    if 'titlebar_config' in normalized:
        normalized['titlebar_config'] = normalize_titlebar_config(normalized['titlebar_config'])
    if 'search_config' in normalized:
        normalized['search_config'] = normalize_search_config(normalized['search_config'])
    if 'notification_config' in normalized:
        normalized['notification_config'] = normalize_notification_config(normalized['notification_config'])
    if 'login_config' in normalized:
        normalized['login_config'] = normalize_login_config(normalized['login_config'])
    if 'extra_config' in normalized:
        from ..system.weather import portable_extra_config
        normalized['extra_config'] = portable_extra_config(normalize_extra_config(normalized['extra_config']))
    if 'tables_config' in normalized:
        from ..system.table_columns import normalize_tables_config
        normalized['tables_config'] = normalize_tables_config(normalized['tables_config'])
    if 'allowed_themes' in normalized:
        normalized['allowed_themes'] = list(normalize_allowed_themes(normalized['allowed_themes']))
    if 'allowed_fonts' in normalized:
        normalized['allowed_fonts'] = list(normalize_allowed_fonts(normalized['allowed_fonts']))
    if 'default_fonts' in normalized:
        normalized['default_fonts'] = normalize_default_fonts(
            normalized['default_fonts'],
            allowed_fonts=normalized.get('allowed_fonts'),
        )
    if 'default_theme' in normalized and not is_valid_theme(normalized['default_theme']):
        normalized.pop('default_theme', None)
    if 'theme_picker_location' in normalized and str(normalized['theme_picker_location']) not in THEME_PICKER_LOCATION_VALUES:
        normalized.pop('theme_picker_location', None)
    if 'default_table_density' in normalized and normalized['default_table_density'] not in TABLE_DENSITY_VALUES:
        normalized.pop('default_table_density', None)
    if 'default_language' in normalized:
        normalized['default_language'] = _normalize_language_code(normalized['default_language']) or 'en'
    if 'home_url' in normalized:
        normalized['home_url'] = str(normalized['home_url'] or '').strip()
    if 'public_root_url' in normalized:
        normalized['public_root_url'] = str(normalized['public_root_url'] or '').strip()
    if (
        'registration_activation_mode' in normalized
        and normalized['registration_activation_mode'] not in REGISTRATION_ACTIVATION_VALUES
    ):
        normalized.pop('registration_activation_mode', None)
    if 'registration_method' in normalized and normalized['registration_method'] not in REGISTRATION_METHOD_VALUES:
        normalized.pop('registration_method', None)
    for bool_field in (
        'allow_user_theme_override',
        'allow_user_font_override',
        'allow_user_language_override',
        'email_2fa',
        'forgot_password_enabled',
        'prevent_multiple_active_sessions',
        'login_lockout_enabled',
        'enforce_strong_passwords',
        'public_root',
        'public_root_split_enabled',
        'show_titlebar_on_public',
        'show_sidebar_on_public',
        'public_registration_enabled',
        'registration_throttle_enabled',
        'honeypot_enabled',
        'registration_require_consent',
        'sticky_table_headers',
        'resizable_table_columns',
        'zebra_striping',
    ):
        if bool_field in normalized:
            normalized[bool_field] = _coerce_import_bool(normalized[bool_field])
    from ..system.settings_patch import retain_import_presence
    return retain_import_presence(normalized, supplied_settings)

def _in_media_folder(name):
    path = PurePosixPath(name.replace('\\', '/'))
    return not path.is_absolute() and '..' not in path.parts


# System Import Export - Function applies normalized settings payloads to SystemSettings.
def apply_system_settings_import(
    instance,
    payload,
    *,
    mark_configured=True,
    commit=True,
    preserve_email_secret=False,
    replace_groups=False,
    keep_email_verification=False,
    clear_images=False,
    drop_unknown_routes=True,
):
    """Apply supplied keys as a patch; complete forms/snapshot restores may replace groups.

    Keys of the row that this version does not know stay. ``commit`` saves ``instance`` as it is; a
    writer that may meet another one calls this from ``dlux.system.settings_save.save_settings``.
    ``clear_images`` (a revert) also takes away an image the settings had none of.
    """
    raw_settings = payload.get('settings') if isinstance(payload, dict) and payload.get('format') == SYSTEM_SETTINGS_EXPORT_FORMAT else payload
    raw_email_config = None
    if isinstance(raw_settings, dict):
        raw_email_config = next((raw_settings[name] for name in ('email_config', 'email', 'mail', 'smtp') if name in raw_settings), None)
    normalized = normalize_system_settings_import_payload(payload, drop_unknown_routes=drop_unknown_routes)
    if not instance:
        raise ValueError("A SystemSettings instance is required.")
    from ..system.registry import iter_setting_groups
    from ..system.settings_keys import with_unknown_keys, write_mirrors
    from ..system.settings_patch import merge_settings_patch
    groups = {group.storage_field: group for group in iter_setting_groups()}
    older_homepage = {} if 'homepage_config' in normalized else homepage_by_old_names(normalized)
    normalized = {
        name: value for name, value in normalized.items()
        if name not in HOMEPAGE_NAMES and name not in WITHOUT_EFFECT
    }
    if older_homepage:
        normalized['homepage_config'] = merge_settings_patch(
            normalize_homepage_config(instance.homepage_config), older_homepage)
    from ..system.constants import TABLE_CONFIG_KEYS

    for field_name, value in normalized.items():
        if field_name in {'logo', 'favicon', 'login_logo', 'login_background'}:
            if value:
                from ..assets import adopt_storage_asset
                asset = adopt_storage_asset(str(value))
                asset_field = {
                    'logo': 'logo_asset',
                    'favicon': 'favicon_asset',
                    'login_logo': 'login_logo_asset',
                    'login_background': 'login_background_asset',
                }[field_name]
                if asset:
                    setattr(instance, asset_field, asset)
                    if field_name in {'logo', 'favicon'}:
                        setattr(instance, field_name, None)
                elif field_name in {'logo', 'favicon'} and _in_media_folder(str(value)):
                    setattr(instance, field_name, str(value))
            elif clear_images:
                setattr(instance, f'{field_name}_asset', None)
                if field_name in {'logo', 'favicon'}:
                    setattr(instance, field_name, None)
        elif field_name == 'extra_config':
            from ..system.weather import normalize_weather_config
            existing = normalize_weather_config((instance.extra_config or {}).get('weather'))
            if not replace_groups:
                value = merge_settings_patch(instance.extra_config or {}, value)
            if 'weather' in value:
                value['weather'] = {**value['weather'], 'encrypted_api_key': existing['encrypted_api_key']}
            if 'signin' in value:
                from ..system.signin import with_secrets_of
                value['signin'] = with_secrets_of(value['signin'], (instance.extra_config or {}).get('signin'))
            instance.extra_config = with_unknown_keys('extra_config', instance.extra_config, value)
        elif field_name == 'email_config':
            existing = instance.email_config or {}
            source = value if replace_groups else merge_settings_patch(existing, value)
            if preserve_email_secret and isinstance(raw_email_config, dict):
                # A stored password stays behind the environment route too: an
                # export never carries it, so nothing could bring it back.
                source['encrypted_password'] = (
                    raw_email_config.get('encrypted_password') or existing.get('encrypted_password', '')
                )
            elif source.get('secret_storage') != 'encrypted_db':
                source.pop('encrypted_password', None)
            else:
                source.setdefault('encrypted_password', existing.get('encrypted_password', ''))
            # A test email vouches for one connection on this host. The row knows the
            # latest result for its own; a form or a snapshot may bring back the one
            # of another connection, a file never does.
            stored = normalize_email_config(existing)
            result = {}
            if email_config_fingerprint(normalize_email_config(source)) == email_config_fingerprint(stored):
                result = stored
            elif keep_email_verification and isinstance(raw_email_config, dict):
                result = raw_email_config
            source.update({key: result.get(key, '') for key in EMAIL_CONFIG_RESULT_FIELDS})
            email_config = normalize_email_config(source)
            if email_config.get('secret_storage') == 'encrypted_db' and not email_config.get('encrypted_password'):
                email_config['password_configured'] = False
            instance.email_config = with_unknown_keys('email_config', existing, email_config)
        elif field_name == 'allowed_fonts':
            instance.allowed_fonts = list(normalize_allowed_fonts(value))
        elif field_name == 'default_fonts':
            instance.default_fonts = normalize_default_fonts(
                value,
                allowed_fonts=normalized.get('allowed_fonts', getattr(instance, 'allowed_fonts', None)),
            )
        elif field_name in (
            'email_2fa',
            'forgot_password_enabled',
            'prevent_multiple_active_sessions',
            'login_lockout_enabled',
            'enforce_strong_passwords',
            'purge_session_on_exit',
            'captcha_enabled',
            'inactivity_timeout_enabled',
        ):
            # Flat auth toggles route into the consolidated auth_config JSON field.
            auth = dict(getattr(instance, 'auth_config', None) or {})
            auth[field_name] = _coerce_import_bool(value)
            instance.auth_config = with_unknown_keys('auth_config', auth, normalize_auth_config(auth))
        elif field_name in (
            'login_lockout_threshold',
            'login_lockout_window_minutes',
            'login_lockout_duration_minutes',
            'strong_password_min_length',
            'inactivity_timeout_minutes',
            'email_code_lifetime_minutes',
            'email_code_max_attempts',
            'email_code_resend_cooldown_seconds',
        ):
            # Flat auth int knobs also route into auth_config; the normalizer
            # clamps out-of-range values back to the shipped defaults.
            auth = dict(getattr(instance, 'auth_config', None) or {})
            auth[field_name] = value
            instance.auth_config = with_unknown_keys('auth_config', auth, normalize_auth_config(auth))
        elif field_name in TABLE_CONFIG_KEYS:
            setattr(instance, field_name, value)
        elif field_name in JSON_ONLY_LAYOUT_KEYS:
            # No legacy column for these: route into layout_config, where the
            # normalizer validates the value.
            layout = dict(getattr(instance, 'layout_config', None) or {})
            layout[field_name] = value
            instance.layout_config = with_unknown_keys('layout_config', layout, normalize_layout_config(layout))
            if field_name == 'options_style':
                instance.options_style_rev = CHOSEN
        elif field_name in groups and isinstance(value, dict):
            stored = getattr(instance, field_name, None) or {}
            merged = value if replace_groups else merge_settings_patch(stored, value)
            kept = {} if field_name == 'bottom_bar_config' and not merged else groups[field_name].normalizer(merged)
            setattr(instance, field_name, with_unknown_keys(field_name, stored, kept))
        elif isinstance(value, dict) and isinstance(getattr(instance, field_name, None), dict):
            setattr(instance, field_name, value if replace_groups else merge_settings_patch(getattr(instance, field_name), value))
        elif hasattr(instance, field_name):
            setattr(instance, field_name, value)

    if 'homepage_config' in normalized:
        write_mirrors(instance, 'homepage_config')
    if mark_configured:
        instance.is_configured = True
    if commit:
        instance.save()
    return instance

def settings_import_error_detail(error):
    """The message for an operator, in English: with the place in the file where its JSON is broken."""
    message = settings_import_error_message(error, {})
    return f'{message} {error.__cause__}' if error.code == 'invalid_json' and error.__cause__ else message


# System Import Export - Function resolves the first-launch config.json path.
def resolve_system_settings_config_json_path(path=None):
    if path is None:
        base_dir = getattr(settings, 'BASE_DIR', None)
        if not base_dir:
            return None
        return Path(base_dir) / 'config.json'
    return Path(path)


# System Import Export - Function loads first-launch config.json settings.
def load_system_settings_config_json(path=None):
    """Load and normalize BASE_DIR/config.json for first-launch setup bootstrapping."""
    config_path = resolve_system_settings_config_json_path(path)
    if config_path is None:
        return None
    if not config_path.exists():
        return None
    if not config_path.is_file():
        raise ValueError("config.json exists but is not a file.")
    try:
        _payload, found = read_system_settings_import(config_path.read_bytes(), reviewed=False, max_bytes=None)
    except OSError as exc:
        raise ValueError("config.json cannot be read.") from exc
    except SettingsImportError as exc:
        raise ValueError(f"config.json was refused. {settings_import_error_detail(exc)}") from exc
    return found


def bootstrap_system_settings_config_json(path=None):
    """Apply first-launch config.json once against the authoritative singleton row."""
    config_path = resolve_system_settings_config_json_path(path)
    from ..system.settings_save import save_settings

    status = SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_APPLIED

    def bring_in(row):
        nonlocal status
        if getattr(row, 'is_configured', False):
            status = SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_CONFIGURED
            return False
        if os.environ.get('DLUX_SKIP_CONFIG_IMPORT', '').strip().lower() in {'1', 'true', 'yes', 'on'}:
            status = SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_SKIPPED
            return False
        imported_settings = load_system_settings_config_json(config_path)
        if imported_settings is None:
            status = SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_MISSING
            return False
        if not imported_settings:
            raise ValueError("config.json contains no supported System Settings keys.")
        return apply_system_settings_import(row, imported_settings, mark_configured=True, commit=False)

    instance = save_settings(bring_in)
    return status, config_path, instance
