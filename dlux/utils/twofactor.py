"""dlux.utils.twofactor — TOTP shared-secret encryption and profile 2FA state.

Split from the original ``dlux/utils.py`` (kept intact, inert).
"""
import json
import re
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import inspect
from pathlib import Path
import unicodedata
from django import forms
from django.apps import apps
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
from ..sealing import TOTP, seal, unseal
from ..themes import is_valid_theme, normalize_allowed_themes
from ..translations import get_current_language_code, get_strings
# try-except for django_filters as it might not be installed (though likely is)
try:
    import django_filters
except ImportError:
    django_filters = None

TOTP_SECRET_PREFIX = 'fernet$'

_UNSET = object()

# Two-Factor Secrets - Function detects encrypted TOTP payload markers.
def is_encrypted_totp_secret(value):
    return isinstance(value, str) and value.startswith(TOTP_SECRET_PREFIX)

# Two-Factor Secrets - Function encrypts raw TOTP shared secrets.
def encrypt_totp_secret(raw_secret):
    raw_secret = str(raw_secret or '').strip()
    if not raw_secret:
        return ''
    if is_encrypted_totp_secret(raw_secret):
        return raw_secret
    return f'{TOTP_SECRET_PREFIX}{seal(TOTP, raw_secret)}'

# Two-Factor Secrets - Function decrypts TOTP secrets and tolerates legacy plaintext.
def decrypt_totp_secret(stored_secret):
    stored_secret = str(stored_secret or '').strip()
    if not stored_secret:
        return ''
    if not is_encrypted_totp_secret(stored_secret):
        return stored_secret
    encrypted = stored_secret[len(TOTP_SECRET_PREFIX):]
    try:
        return unseal(TOTP, encrypted)
    except Exception:
        return ''

# Two-Factor Secrets - Function returns a profile TOTP secret in usable plaintext.
def get_profile_totp_secret(profile):
    return decrypt_totp_secret(getattr(profile, 'totp_secret', ''))

# Two-Factor Secrets - Function updates encrypted TOTP state on a profile.
def set_profile_totp_state(profile, *, raw_secret=_UNSET, enabled=_UNSET, only_if=None):
    """Returns the profile, or None when it no longer matches ``only_if`` and nothing was written."""
    if profile is None or not getattr(profile, 'pk', None):
        raise ValueError('Profile must be saved before updating TOTP state.')

    updates = {}
    if raw_secret is not _UNSET:
        updates['totp_secret'] = encrypt_totp_secret(raw_secret) if raw_secret else ''
    if enabled is not _UNSET:
        updates['is_totp_2fa_enabled'] = bool(enabled)
    if not updates:
        return profile

    changed = profile.__class__._default_manager.filter(pk=profile.pk, **(only_if or {})).update(**updates)
    if only_if and not changed:
        return None
    for field_name, value in updates.items():
        setattr(profile, field_name, value)
    return profile
