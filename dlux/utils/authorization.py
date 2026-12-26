"""dlux.utils.authorization — Permission checks, tokens, and staff/role predicates.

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
from ..access import declaring_models, field_permissions
from ..fonts import DEFAULT_FONT_SLUG, get_builtin_fonts
from ..themes import is_valid_theme, normalize_allowed_themes
from ..translations import get_current_language_code, get_strings
# try-except for django_filters as it might not be installed (though likely is)
try:
    import django_filters
except ImportError:
    django_filters = None

# ── intra-package imports (shared + feature deps) ──
from .common import get_user_scope, user_has_scope_state
from .users import can_manage_target_user, report_visible_users

# Authorization - Function gates access to user directory surfaces.
def user_can_view_user_directory(user):
    """
    The full user-management surfaces stay staff-only.
    Global Staff and Central Staff can access the directory (with different visibility).
    Scoped staff can also access if they have view_user or manage_staff.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if not getattr(user, 'is_staff', False):
        return False
    if not user_has_scope_state(user):
        return False
    # Global Staff and Central Staff (both non-scoped) can access
    if get_user_scope(user) is None:
        return True
    # Scoped staff need explicit permissions
    return user.has_perm('auth.view_user') or user.has_perm('dlux.manage_staff')

# Authorization - Function gates access to activity logs.
def user_can_view_activity_log(user):
    """
    Activity-log access is explicit.
    Keep a legacy alias check for the old typo'd codename while the package
    finishes converging on `view_activitylog`.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return user.has_perm('dlux.view_activitylog') or user.has_perm('dlux.view_activity_log')

# Authorization - Function gates detailed user reports.
def user_can_view_user_report(actor, target_user=None):
    """
    Full user reports expose activity, network, and device history.
    Require both user-management visibility and activity-log access.
    A user may always view their own report (self-service).
    """
    if (
        actor is not None
        and getattr(actor, 'is_authenticated', False)
        and target_user is not None
        and target_user.pk == actor.pk
    ):
        return True
    if not user_can_view_user_directory(actor):
        return False
    if not user_can_view_activity_log(actor):
        return False
    return can_manage_target_user(actor, target_user)

USER_REPORT_FULL = 'full'
USER_REPORT_ACTIVITY = 'activity'


def user_report_access(actor, target_user):
    """How much of ``target_user``'s report ``actor`` may see, or ``None``.

    ``full`` — the complete report (self, or user-directory + activity-log
    access over a manageable user). ``activity`` — a General Reports viewer
    looking at a user the reports page shows them: identity basics and that
    user's report-eligible actions within the viewer's report scope, without
    devices, addresses, sessions or e-mail. The reports page links every user
    it lists, so this is what keeps those links from answering 403.
    """
    if user_can_view_user_report(actor, target_user):
        return USER_REPORT_FULL
    if not user_can_view_reports(actor) or target_user is None:
        return None
    if report_visible_users(actor).filter(pk=target_user.pk).exists():
        return USER_REPORT_ACTIVITY
    return None


# Authorization - Function gates project-level report overviews.
def user_can_view_reports(user):
    """
    Project-level report overview access.
    This is staff-only and explicit, unlike the self-service per-user report.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if not getattr(user, 'is_staff', False):
        return False
    return user.has_perm('dlux.view_reports')

# Authorization - Function gates backup download permissions.
def user_can_download_backup(user):
    """
    Backup ZIP access is intentionally separate from report viewing.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if not getattr(user, 'is_staff', False):
        return False
    return user.has_perm('dlux.download_backup')

from ..system.constants import DEFAULT_AUDIT_COLUMNS, audit_column_names  # noqa: F401

def user_can_view_audit_fields(user):
    """Whether this user may see audit columns. Superuser always; otherwise the
    explicit `dlux.view_audit_fields` permission."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return user.has_perm('dlux.view_audit_fields')


def audit_fields_visible(user=None):
    """Audit columns show only when the `show_audit_fields` setting is on AND the
    viewer is permitted. Falls back to the thread-local request user, so table and
    detail builders that have no request can still gate correctly per request."""
    if user is None:
        from ..middleware import get_current_user
        user = get_current_user()
    if not user_can_view_audit_fields(user):
        return False
    from .config import get_system_config
    return bool(get_system_config().get('show_audit_fields', False))


def soft_deleted_visible(user=None):
    """Soft-deleted rows are listed only when the `show_soft_deleted` setting is on
    AND the viewer is a superadmin (a hard security gate — never widened here)."""
    if user is None:
        from ..middleware import get_current_user
        user = get_current_user()
    if not user or not getattr(user, 'is_superuser', False):
        return False
    from .config import get_system_config
    return bool(get_system_config().get('show_soft_deleted', False))

# Authorization - Function checks section view access.
def user_has_section_view_permission(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return user.has_perm('dlux.view_sections') or user.has_perm('dlux.manage_sections')

# Authorization - Function checks section management access.
def user_has_section_manage_permission(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    return user.has_perm('dlux.manage_sections')

# Authorization - Function checks a Django model action permission.
def user_has_model_permission(user, model, action):
    """Return True when the user has the Django model permission for the given action."""
    if not user or not getattr(user, 'is_authenticated', False) or not model or not action:
        return False
    if getattr(user, 'is_superuser', False):
        return True
    permission = f'{model._meta.app_label}.{action}_{model._meta.model_name}'
    return user.has_perm(permission)

# Authorization - Function resolves Dlux permission tokens and Django permissions.
def sidebar_shown_to(user, sidebar_config):
    """Whether the sidebar is drawn for this user: switched on, and for the ``staff``
    audience only for staff and superusers. Navigation, not authorization: every
    page still checks its own permission."""
    from ..system.constants import SIDEBAR_AUDIENCE_STAFF

    config = sidebar_config if isinstance(sidebar_config, dict) else {}
    if not config.get('enabled', True):
        return False
    if config.get('audience') == SIDEBAR_AUDIENCE_STAFF:
        return user_matches_permission_token(user, 'is_staff') or user_matches_permission_token(user, 'is_superuser')
    return True


def user_matches_permission_token(user, permission):
    """
    Resolve Dlux-internal permission tokens plus normal Django permission strings.

    Internal tokens are used by discovery/sidebar/template-adjacent code so those
    surfaces can stay aligned with the newer DSRP authorization helpers.
    """
    if not permission:
        return True
    if not user or not getattr(user, 'is_authenticated', False):
        return False

    if permission == 'is_staff':
        return bool(getattr(user, 'is_staff', False))
    if permission == 'is_superuser':
        return bool(getattr(user, 'is_superuser', False))
    if permission == '__dlux_authenticated__':
        return True
    if permission == '__dlux_user_directory__':
        return user_can_view_user_directory(user)
    if permission == '__dlux_activity_log__':
        return user_can_view_activity_log(user)
    if permission == '__dlux_reports__':
        return user_can_view_reports(user)
    if permission == '__dlux_sections_view__':
        return user_has_section_view_permission(user)
    if permission == '__dlux_sections_manage__':
        return user_has_section_manage_permission(user)

    return bool(user.has_perm(permission))

# Authorization - Function tests whether any configured permission token grants access.
def user_has_any_permission_tokens(user, permissions, default_visible_to_all=False):
    """
    Check if user has any of the given permissions.
    
    Args:
        user: The user to check
        permissions: List or string of permissions
        default_visible_to_all: If True and permissions is empty, returns True (backward compatible).
                              If False and permissions is empty, returns False (secure default).
    """
    if not permissions:
        return default_visible_to_all
    if isinstance(permissions, str):
        permissions = [permissions]
    return any(user_matches_permission_token(user, p) for p in permissions)

# Authorization - Fields of a record that need a permission of their own (`dlux_field_permissions`).
def hidden_fields(user, model):
    """The names of the fields of ``model`` that ``user`` may not see.

    A field declared without any token is hidden from everybody.
    """
    declared = field_permissions(model)
    if not declared:
        return frozenset()
    return frozenset(
        name for name, tokens in declared.items()
        if not user_has_any_permission_tokens(user, tokens)
    )


def _next_model(model, step):
    """The model a path from ``model`` is at after ``step``, or None. A step inside a set of records stays there."""
    if step in {'all', 'first', 'last'} or step.isdigit():
        return model
    try:
        return model._meta.get_field(step).related_model
    except FieldDoesNotExist:
        return next((relation.related_model for relation in model._meta.related_objects
                     if relation.get_accessor_name() == step), None)


def _step_hidden(user, model, step):
    names = {step, step.removeprefix('t_'), step.removesuffix('_id'), step.removeprefix('get_').removesuffix('_display')}
    if names & hidden_fields(user, model):
        return True
    # From the other end a relation is named after its accessor.
    return any(
        step in {relation.name, relation.get_accessor_name()} and relation.field.name in hidden_fields(user, relation.related_model)
        for relation in model._meta.related_objects)


def hides_path(user, model, path):
    """Does ``path``, a table accessor or a lookup that starts at ``model``, pass a field hidden from ``user``?"""
    if not declaring_models():
        return False
    for step in str(path or '').lstrip('-').replace('.', '__').split('__'):
        if not hasattr(model, '_meta'):
            return False
        if _step_hidden(user, model, step):
            return True
        model = _next_model(model, step)
    return False


def default_order_names(model):
    """The field names a model's own ordering goes by."""
    names = []
    for item in model._meta.ordering or ():
        expression = getattr(item, 'expression', item)
        name = expression if isinstance(expression, str) else getattr(expression, 'name', None)
        if isinstance(name, str):
            names.append(name.lstrip('-'))
    return names


def without_hidden_order(user, rows):
    """``rows``, newest first when their model would order them by a field hidden from ``user``."""
    query, model = getattr(rows, 'query', None), getattr(rows, 'model', None)
    if (query is None or model is None or not declaring_models() or query.order_by or query.extra_order_by
            or not query.default_ordering or query.is_sliced or query.combinator):
        return rows
    hidden = any(hides_path(user, model, name) for name in default_order_names(model))
    return rows.order_by('-pk') if hidden else rows


def _hidden_in_log(user, model_key):
    if not declaring_models():
        return frozenset()
    try:
        return hidden_fields(user, apps.get_model(model_key))
    except (LookupError, ValueError, TypeError, AttributeError):
        # No model to ask (accounts, older entries): any model's hidden name counts.
        return frozenset().union(*(hidden_fields(user, model) for model in declaring_models()))


def is_log_model(model):
    return issubclass(model, apps.get_model('dlux', 'ActivityLog'))


def visible_log_details(user, model_key, details):
    """``details`` of a log entry or a notice about ``model_key`` without the values of hidden fields."""
    if not isinstance(details, dict) or not details:
        return details
    hidden = _hidden_in_log(user, model_key)
    return {name: value for name, value in details.items() if name not in hidden} if hidden else details


def tells_of_others(model, name):
    """Is ``name`` the field in which ``model``, the activity log or the notices, keeps the values of another record?"""
    if name == 'details':
        return is_log_model(model)
    return name == 'metadata' and issubclass(model, apps.get_model('dlux', 'DluxNotification'))


def visible_value(user, record, name, value):
    """``value`` of the field ``name`` of ``record`` as ``user`` may see it: a log entry or a
    notice comes without the values of hidden fields. For a field that is itself visible."""
    if not isinstance(value, dict) or not tells_of_others(type(record), name):
        return value
    if name == 'details':
        return visible_log_details(user, record.model_key, value)
    if not value.get('details'):
        return value
    key = record.source_model_key or value.get('model_key')
    return {**value, 'details': visible_log_details(user, key, value['details'])}
