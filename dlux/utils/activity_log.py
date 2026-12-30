"""dlux.utils.activity_log — Activity-log model keys, masking, and action logging.

Split from the original ``dlux/utils.py`` (kept intact, inert).
"""
import base64
import hashlib
import json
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
from django.utils.module_loading import import_string
from ..system.constants import (
    DEFAULT_HOME_URL,
    DEFAULT_NAVBAR_MODE,
    DEFAULT_SIDEBAR_COLLAPSE_MODE,
    DEFAULT_SIDEBAR_DENSITY,
    DEFAULT_TABLE_DENSITY,
    REGISTRATION_ACTIVATION_AUTO_LOGIN,
    REGISTRATION_ACTIVATION_VALUES,
    NAVBAR_MODE_VALUES,
    SIDEBAR_COLLAPSE_MODE_VALUES,
    SIDEBAR_DENSITY_VALUES,
    TABLE_DENSITY_VALUES,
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
from ..translations import current_strings, get_current_language_code
# try-except for django_filters as it might not be installed (though likely is)
try:
    import django_filters
except ImportError:
    django_filters = None

# ── intra-package imports (shared + feature deps) ──
from .common import SENSITIVE_ACTIVITY_MASK
from .config import get_client_ip

_SENSITIVE_ACTIVITY_FIELD_NAMES = {
    "password",
    "secret",
    "secretkey",
    "totpsecret",
    "otpsecret",
    "otpkey",
    "otpbase32",
    "backupcode",
    "backupcodes",
    "token",
    "accesstoken",
    "refreshtoken",
    "apitoken",
}

# Activity Log - Function normalizes model labels into stable translation keys.
def normalize_activity_log_model_key(value):
    raw = str(value or '').strip().lower()
    if not raw:
        return ''
    normalized = re.sub(r'[^a-z0-9]+', '_', raw)
    normalized = re.sub(r'_+', '_', normalized).strip('_')
    return normalized

# Activity Log - Function maps every name a DjangoLux model is stored under to its translation key.
@lru_cache(maxsize=1)
def _framework_model_label_keys():
    """``{lowercased name: 'model_<name>'}``.

    An entry stores the model's verbose name in the language of whoever made the
    change, so a reader in another language needs the way back to the key.
    """
    from ..translations.aliases import STRING_ALIASES
    from ..translations.strings import DLUX_STRINGS

    keys = {}
    for model in apps.get_app_config('dlux').get_models():
        key = f"model_{model._meta.model_name}"
        names = [getattr(name, 'default_val', name)
                 for name in (model._meta.verbose_name, model._meta.verbose_name_plural)]
        names += [table.get(STRING_ALIASES.get(key, key)) for table in DLUX_STRINGS.values()]
        for name in filter(None, names):
            keys.setdefault(name.casefold(), key)
    return keys


# Activity Log - Function resolves activity model labels through DLUX_STRINGS.
def translate_activity_log_model_name(value, strings=None):
    if not value:
        return ""
    s = strings or current_strings()
    normalized = normalize_activity_log_model_key(value)
    keys_to_try = []
    if normalized:
        keys_to_try.append(f"model_{normalized}")
        keys_to_try.append(f"model_{normalized.replace('_', '')}")
        if '.' in str(value):
            tail = normalize_activity_log_model_key(str(value).split('.')[-1])
            if tail:
                keys_to_try.append(f"model_{tail}")
                keys_to_try.append(f"model_{tail.replace('_', '')}")
    stored_as = _framework_model_label_keys().get(str(value).strip().casefold())
    if stored_as:
        keys_to_try.append(stored_as)
    for key in keys_to_try:
        if key in s:
            return s[key]
    return value

def logs_field_values(model):
    """False for a model that declares `dlux_log_values = False`: its rows belong to
    one person, so the log keeps the event and the changed field names but never
    their values or the record's text."""
    return getattr(model, 'dlux_log_values', True) is not False


# Activity Log - Function identifies fields that must be masked in audit records.
def is_sensitive_activity_field_name(field_name):
    """Return True when an activity-log field should be masked before display/storage."""
    if not field_name:
        return False

    normalized = re.sub(r"[^a-z0-9]+", "", str(field_name).lower())
    if not normalized:
        return False

    if normalized in _SENSITIVE_ACTIVITY_FIELD_NAMES:
        return True
    if "password" in normalized:
        return True
    if "backup" in normalized and "code" in normalized:
        return True
    if ("otp" in normalized or "totp" in normalized) and any(
        marker in normalized for marker in ("secret", "key", "token", "base32")
    ):
        return True
    if normalized.endswith("secret") or normalized.endswith("secretkey"):
        return True
    return False

# A Fernet token, the form every sealed value takes: it starts with the version byte.
_SEALED_VALUE = re.compile(r"gAAAAA[0-9A-Za-z_\-]{40,}={0,2}")


# Activity Log - Function identifies keys inside a stored structure whose text is a secret.
def is_sensitive_activity_value_key(key):
    """True for a key inside a JSON setting that holds a secret: a sealed value
    (`encrypted_*`), a private or API key, or any name the field rule masks."""
    normalized = re.sub(r"[^a-z0-9]+", "", str(key or "").lower())
    if normalized.startswith("encrypted") or normalized.endswith(("privatekey", "apikey")):
        return True
    return is_sensitive_activity_field_name(key)


# Activity Log - Function masks every secret inside a value before it is logged or shown.
def mask_sensitive_activity_value(value):
    """A copy of ``value`` with its secrets masked.

    A JSON setting is logged whole, so the secrets kept inside it are masked by
    key (text only: a switch or a number under such a key stays readable), and
    any sealed value is masked wherever it appears. An empty value stays empty,
    so a removed secret still reads as removed.
    """
    if isinstance(value, dict):
        return {
            key: (SENSITIVE_ACTIVITY_MASK
                  if isinstance(item, str) and item and is_sensitive_activity_value_key(key)
                  else mask_sensitive_activity_value(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [mask_sensitive_activity_value(item) for item in value]
    if isinstance(value, str):
        return _SEALED_VALUE.sub(SENSITIVE_ACTIVITY_MASK, value)
    return value


# Activity Log - Function masks the sealed values older System Settings entries hold.
def scrub_logged_settings_secrets(using='default'):
    """Mask the sealed values that System Settings entries logged before the
    mask existed; returns how many entries changed. Runs after every `migrate`:
    once they are clean, the query finds nothing and reads no entry. Audit
    entries are never touched (none logs settings)."""
    ActivityLog = apps.get_model('dlux', 'ActivityLog')
    rows = (ActivityLog.objects.using(using)
            .filter(model_key='dlux.systemsettings', details__icontains='gAAAAA')
            .exclude(category=LOG_CATEGORY_AUDIT)
            .values_list('pk', 'details'))
    changed = 0
    for pk, details in rows.iterator():
        masked = mask_sensitive_activity_value(details)
        if masked != details:
            ActivityLog.objects.using(using).filter(pk=pk).update(details=masked)
            changed += 1
    return changed


# Activity Log - Function turns a field value into the text a change entry stores.
def activity_log_value_text(value):
    return mask_sensitive_activity_value(str(mask_sensitive_activity_value(value)))


def without_second_texts(details):
    """``details`` for a notice, which tells of the fields themselves and not of their texts in other languages."""
    kept = {}
    for name, change in details.items():
        if isinstance(change, dict) and 'second' in change:
            if change.get('only_second'):
                continue
            change = {side: change[side] for side in ('old', 'new')}
        kept[name] = change
    return kept


def masked_change(change):
    """A change in the log of a model whose values stay out of it."""
    hidden = {'old': SENSITIVE_ACTIVITY_MASK, 'new': SENSITIVE_ACTIVITY_MASK}
    if not isinstance(change, dict) or 'second' not in change:
        return hidden
    kept = {'only_second': True} if change.get('only_second') else {}
    return {**hidden, **kept, 'second': dict.fromkeys(change['second'], hidden)}


LOG_CATEGORY_USER = 'user'
LOG_CATEGORY_SYSTEM = 'system'
LOG_CATEGORY_AUDIT = 'audit'
_LOG_CATEGORY_VALUES = {LOG_CATEGORY_USER, LOG_CATEGORY_SYSTEM, LOG_CATEGORY_AUDIT}

# Action strings that are always security/audit events, regardless of model.
AUDIT_ACTIONS = {
    'LOGIN', 'LOGOUT', 'LOGIN_FAILED', 'LOCKOUT', 'CAPTCHA_FAILED',
    '2FA_ENABLE', '2FA_DISABLE', '2FA_FAILED',
    'PASSWORD_CHANGE', 'PASSWORD_RESET', 'SESSION_REVOKE',
    'TRUSTED_DEVICE', 'TRUSTED_DEVICE_REVOKE', 'PERMISSION_DENIED',
    'REGISTER_VERIFY', 'APPROVE', 'REJECT',
    'DLUX_UPDATE_CHECK', 'DLUX_UPDATE_APPLY', 'DLUX_UPDATE_ROLLBACK',
}

# Locale-display labels (model_key is NULL for these) that denote dlux-internal/system
# events. NOTE: "User Profile" is intentionally NOT here — the merged user-identity entry
# is self-service work and resolves to 'user'.
_SYSTEM_MODEL_NAMES = {
    'session',
    'dlux system backup',
    'dlux reports backup',
}


# Correctness floor: models that must NEVER be logged regardless of config. object_id is an
# IntegerField, so models with non-integer/string PKs would break; plus the log model itself.
LOG_FORCED_EXCLUDED_MODEL_KEYS = {
    'sessions.session',
    'dlux.activitylog',
    'contenttypes.contenttype',
    'admin.logentry',
    'auth.permission',
    # Task-queue bookkeeping, written every few seconds by the worker.
    'dlux.dluxtaskrun',
    'dlux.dluxtaskworker',
}

# Synthetic config/catalog key for the unified user identity (User + Profile changes). The
# real auth.user / dlux.profile models are never gated directly; this key drives whether the
# "User Profile" identity entry is logged, and surfaces as a "User accounts" grid toggle.
LOG_IDENTITY_MODEL_KEY = 'dlux.useridentity'

# Django framework apps (plus health-check's `db` app) whose models are internal bookkeeping,
# never project/system activity. Their models are not logged and never appear in the grid.
LOG_NEVER_LOGGED_APP_LABELS = frozenset({'admin', 'auth', 'contenttypes', 'sessions', 'db'})

# Model names that are always noise regardless of app (e.g. django-health-check's TestModel).
LOG_NEVER_LOGGED_MODEL_NAMES = frozenset({'testmodel'})

# dlux models that produce no meaningful activity log: the unified identity Profile, the log
# model itself, the fieldless Section permission placeholder, high-churn device/presence/
# notification state, backup-run rows, updater bookkeeping and machine-read OCR text (shown
# through its document instead). Never logged and never offered as toggles.
LOG_NEVER_LOGGED_MODEL_KEYS = LOG_FORCED_EXCLUDED_MODEL_KEYS | {
    'dlux.profile',
    'dlux.section',
    'dlux.trusteddevice',
    # Connecting and disconnecting write their own audit rows.
    'dlux.socialidentity',
    'dlux.removedsocialidentity',
    # An app's approval and its end write their own audit rows.
    'dlux.clientgrant',
    'dlux.linkeddevice',
    'dlux.signedouttoken',
    'dlux.userknowndevice',
    'dlux.userpresencesession',
    'dlux.dluxnotification',
    'dlux.dluxnotificationstate',
    'dlux.dluxnotificationrule',
    'dlux.dluxnotificationwatch',
    'dlux.reportbackup',
    'dlux.dluxjob',
    'dlux.systembackup',
    'dlux.systemrestore',
    'dlux.dluxupdatestate',
    'dlux.dluxupdaterun',
    'dlux.filetext',
    # A second text belongs to the entry of its record.
    'dlux.secondlabel',
}


# Activity Log - Function: is this model eligible to be logged / shown in the settings grid?
def is_model_loggable(model_key, app_label=None):
    """False for the correctness floor, dlux operational/identity/self/dummy models, Django
    framework apps, health-check/test models and a project's model with ``dlux_logged = False``
    — i.e. anything that never produces meaningful, user-relevant activity. The synthetic
    identity key is always loggable."""
    key = str(model_key or '').strip().lower()
    if not key:
        return False
    if key == LOG_IDENTITY_MODEL_KEY:
        return True
    if key in LOG_NEVER_LOGGED_MODEL_KEYS:
        return False
    label = (app_label or (key.split('.', 1)[0] if '.' in key else '')).strip().lower()
    if label in LOG_NEVER_LOGGED_APP_LABELS:
        return False
    if key.rsplit('.', 1)[-1] in LOG_NEVER_LOGGED_MODEL_NAMES:
        return False
    try:
        return getattr(apps.get_model(key), 'dlux_logged', True) is not False
    except (LookupError, ValueError):
        return True


# Activity Log - Function decides whether a model CRUD event should be logged per log_config.
def is_model_logging_enabled(category, model_key, action, log_config):
    """Consult log_config for a model CRUD event. Audit bypasses per-model gating (it is
    governed by its event flags elsewhere). Non-loggable models always return False."""
    key = str(model_key or '').strip().lower()
    if not is_model_loggable(key):
        return False
    if not isinstance(log_config, dict):
        return True
    if not log_config.get('enabled', True):
        return False
    if category == LOG_CATEGORY_AUDIT:
        return True
    section = log_config.get(category)
    if not isinstance(section, dict):
        return True
    if not section.get('enabled', True):
        return False
    act = str(action or '').strip().lower()
    models = section.get('models') if isinstance(section.get('models'), dict) else {}
    override = models.get(key) if key else None
    if isinstance(override, dict):
        if not override.get('enabled', True):
            return False
        actions = override.get('actions') if isinstance(override.get('actions'), dict) else {}
        if act in actions:
            return bool(actions[act])
    default_actions = section.get('default_actions') if isinstance(section.get('default_actions'), dict) else {}
    if act in default_actions:
        return bool(default_actions[act])
    return True


# Activity Log - Function returns the active normalized log_config from system settings.
def get_active_log_config():
    """Resolve the effective log_config for signal gating.

    Reads the cached SystemSettings singleton (falling back to a non-creating query).
    Critically it must NOT create the singleton: this runs inside save/delete signals, and
    a get_or_create here would recreate the row mid-mutation (e.g. during settings reset).
    """
    from ..system.defaults import default_log_config
    try:
        from django.apps import apps
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        instance = SystemSettings.cached()
        if instance is None:
            instance = SystemSettings.objects.filter(pk=1).first()
        if instance is not None and hasattr(instance, 'log_config'):
            from .config import normalize_log_config
            return normalize_log_config(getattr(instance, 'log_config', None))
    except Exception:
        pass
    return default_log_config()


# Activity Log - Function classifies a log row into user/system/audit.
def resolve_log_category(action, model=None, model_key=None, model_name=None, explicit=None):
    """Resolve the log category for an entry. Precedence:
    1. explicit argument, 2. model.dlux_log_category attribute,
    3. security action -> audit, 4. app_label == 'dlux' -> system, 5. default 'user'.
    """
    if explicit in _LOG_CATEGORY_VALUES:
        return explicit

    if model is not None:
        declared = getattr(model, 'dlux_log_category', None)
        if declared in _LOG_CATEGORY_VALUES:
            return declared

    act = str(action or '').strip().upper()
    if act in AUDIT_ACTIONS:
        return LOG_CATEGORY_AUDIT

    app_label = None
    if model is not None:
        app_label = getattr(getattr(model, '_meta', None), 'app_label', None)
    if not app_label and model_key and '.' in str(model_key):
        app_label = str(model_key).split('.', 1)[0].strip().lower()
    if app_label == 'dlux':
        return LOG_CATEGORY_SYSTEM

    if not model_key and model_name and str(model_name).strip().lower() in _SYSTEM_MODEL_NAMES:
        return LOG_CATEGORY_SYSTEM

    return LOG_CATEGORY_USER


# Activity Log - Function records a security/audit event if enabled in log_config.
def log_audit_event(request, event_key, action, *, instance=None, model_name=None,
                    details=None, number=None, object_id=None, model_key=None):
    """Record a security event under the privileged 'audit' category, gated by
    ``log_config['audit']['events'][event_key]``. Returns None when audit logging or the
    specific event is disabled. The actor may be anonymous (e.g. failed login)."""
    log_config = get_active_log_config()
    audit = log_config.get('audit') if isinstance(log_config, dict) else None
    if not isinstance(audit, dict) or not audit.get('enabled', True):
        return None
    events = audit.get('events') if isinstance(audit.get('events'), dict) else {}
    if event_key in events and not events.get(event_key):
        return None
    return log_user_action(
        request, action,
        instance=instance, model_name=model_name, details=details,
        number=number, object_id=object_id, model_key=model_key,
        category=LOG_CATEGORY_AUDIT,
    )


# Activity Log - Function names the app that a logged change came from.
def with_client_app(details, request=None):
    """A copy of ``details`` for the log that also names the app the request came from, if one did.

    ``request`` helps where the current one is unknown: another thread, a streamed answer.

    Only the log gets the copy: the same ``details`` feed notifications, where two
    more keys would read as two more changed fields.
    """
    from ..middleware import get_current_request

    client = getattr(request, 'dlux_client', None) or getattr(get_current_request(), 'dlux_client', None)
    if client is None:
        return details
    return {**(details or {}), 'via_app': client.app.name, 'via_app_device': client.device.name}


# Activity Log - Function creates normalized audit entries for user actions.
def loggable_id(key):
    """A row's key as the log can hold it, or ``None``. ``int()`` takes a UUID, too: a number far too long."""
    try:
        number = int(key)
    except (TypeError, ValueError):
        return None
    return number if -(2 ** 31) <= number < 2 ** 31 else None


def log_user_action(request, action, instance=None, model_name=None, details=None, number=None, object_id=None, model_key=None, category=None):
    """
    Centralized activity logging. All manual ActivityLog creation should go through here.

    Args:
        request:    Django request object
        action:     Action string (e.g. 'CREATE', 'LOGIN', 'EXPORT')
        instance:   Optional model instance (auto-extracts pk, number, model_name, model_key)
        model_name: Optional override for the display label (used when no instance exists)
        model_key:  Optional override for the stable "app_label.model_name" key
        details:    Optional dict of extra details to attach to log
        number:     Optional override for the document number field
        category:   Optional 'user'/'system'/'audit' override; derived when omitted.
    """
    ActivityLog = apps.get_model('dlux', 'ActivityLog')
    user = getattr(request, 'user', None) if request else None
    if not user or not getattr(user, 'is_authenticated', False):
        try:
            from ..middleware import get_current_user
            user = get_current_user()
        except Exception:
            user = None
    if user is not None and not getattr(user, 'is_authenticated', False):
        # Sign-in failures and other anonymous events are logged without an actor.
        user = None

    # When an explicit model_name override is given (e.g. "password", "session"), it is a
    # synthetic event label that does not correspond to `instance`'s model, so don't derive
    # the stable key from the instance — keep it None unless the caller passed one.
    if model_name:
        resolved_name = model_name
        resolved_key = model_key
    else:
        resolved_name = instance._meta.verbose_name if instance else None
        resolved_key = model_key or (instance._meta.label_lower if instance else None)

    resolved_object_id = loggable_id(object_id if object_id is not None else (instance.pk if instance else None))

    return ActivityLog.safe_log(
        user=user,
        action=action,
        model_name=resolved_name,
        model_key=resolved_key,
        object_id=resolved_object_id,
        number=number or (getattr(instance, 'number', '') if instance is not None and logs_field_values(type(instance)) else None),
        details=with_client_app(details, request),
        # No request: a management command or a shell changed the account.
        ip_address=get_client_ip(request) if request else None,
        user_agent=request.META.get("HTTP_USER_AGENT", "") if request else "",
        category=category,
    )


LOG_PRUNE_BATCH = 5000


def prune_activity_log(*, dry_run=False):
    """Delete the entries older than the retention set for their category in System Settings.

    ``[(category, days, cutoff, count)]``. 0 days keeps a category for good. Audit
    entries go only when they have a retention of their own; the guard that keeps them
    from being changed is passed by here on purpose. What was deleted is itself logged.
    """
    from datetime import timedelta

    from django.utils import timezone

    ActivityLog = apps.get_model('dlux', 'ActivityLog')
    log_config = get_active_log_config()
    now = timezone.now()
    result = []
    for category in ('user', 'system', 'audit'):
        section = log_config.get(category) if isinstance(log_config, dict) else None
        if not isinstance(section, dict):
            continue
        try:
            days = max(0, int(section.get('retention_days', 0) or 0))
        except (TypeError, ValueError):
            days = 0
        if not days:
            result.append((category, 0, None, 0))
            continue
        cutoff = now - timedelta(days=days)
        rows = ActivityLog.all_objects.filter(category=category, created_at__lt=cutoff)
        if dry_run:
            count = rows.count()
        else:
            count = 0
            # In parts, so that a first run over years of entries holds no long lock.
            while pks := list(rows.order_by('pk').values_list('pk', flat=True)[:LOG_PRUNE_BATCH]):
                # Pruning really frees the rows; ScopedQuerySet.delete() would only soft-delete them.
                ActivityLog.all_objects.filter(pk__in=pks).hard_delete()
                count += len(pks)
        result.append((category, days, cutoff, count))
    deleted = {category: count for category, _days, _cutoff, count in result if count}
    if deleted and not dry_run:
        from .. import log_activity

        log_activity('LOG_PRUNED', details=deleted, category='audit')
    return result
