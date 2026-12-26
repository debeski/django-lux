"""Generic model reader — the security boundary of this package.

Any authenticated user can call these with an arbitrary ``app_label`` /
``model_name``, so authorization is enforced here rather than by the URL: the
model permission is checked (:func:`_can_view_model`), the queryset is narrowed
to what the caller may see (``utils.users.visible_rows``), and sensitive fields and the
ones the caller may not see (``access.hidden_fields``) are stripped from the serialized
output (:func:`_serialize_instance`).

Read those three together before changing any one of them.
"""
import logging
from datetime import date, datetime

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.base_session import AbstractBaseSession
from django.http import JsonResponse
from django.shortcuts import get_object_or_404

from ..utils import (
    can_manage_target_user,
    get_user_scope,
    is_global_staff,
    is_scope_enabled,
    restrict_log_rows,
    restrict_user_rows,
    user_can_view_user_directory,
    user_has_model_permission,
    user_has_section_view_permission,
)
from ..utils.activity_log import logs_field_values
from ..utils.common import has_dlux_scope
from ..utils.users import (  # noqa: F401  (re-exported by dlux.api)
    _has_scope_field,
    restrict_scoped_rows as _scope_filter_queryset,
    visible_rows as _visible_queryset,
)

logger = logging.getLogger(__name__)

def _can_view_model(user, model):
    """Check if user has permission to view the model. Sessions are not read here."""
    if issubclass(model, AbstractBaseSession):
        return False
    return user_has_model_permission(user, model, "view")

def _may_know_record(user, record):
    model = type(record)
    meta = model._meta
    if getattr(user, "is_superuser", False):
        return True
    if getattr(model, "is_section", False):
        return user_has_section_view_permission(user)
    account = record if isinstance(record, get_user_model()) else None
    if meta.label_lower == "dlux.profile":
        account = record.user
    if account is not None:
        if account.pk == user.pk or (user_can_view_user_directory(user) and can_manage_target_user(user, account)):
            return True
        own_rows = restrict_user_rows(user, model, model._default_manager.filter(pk=record.pk))
        return _can_view_model(user, model) and own_rows.exists()
    if "view" not in meta.default_permissions and f"view_{meta.model_name}" not in dict(meta.permissions):
        # No permission to ask for: the log's own row already names the record, unless its model keeps it out.
        return logs_field_values(model)
    return _can_view_model(user, model)

def readable_record(user, record):
    """`record` when a log entry may name it to `user`, else `None`.

    `record` comes from its model's default manager, so a `ScopedModel` is already
    limited to the reader's scope.
    """
    from ..access import apply_modal_queryset_filters

    model = type(record)
    try:
        if not _may_know_record(user, record):
            return None
        rows = restrict_log_rows(user, model, model._default_manager.filter(pk=record.pk))
        if is_scope_enabled() and has_dlux_scope(model) and not is_global_staff(user):
            rows = rows.filter(scope=get_user_scope(user))
        return record if apply_modal_queryset_filters(rows, user).exists() else None
    except Exception:
        logger.exception("Could not check whether a log entry may name its %s", model._meta.label)
        return None

def _is_sensitive_api_field(field_name):
    lowered = (field_name or "").lower()
    sensitive_markers = (
        "password",
        "secret",
        "token",
        "otp",
        "backup_code",
        "session_key",
        "api_key",
        "private_key",
        "email_config",
    )
    return lowered in {"id", "pk"} or any(marker in lowered for marker in sensitive_markers)

def _serialize_instance(instance, user=None, depth=0):
    """Serialize model instance to a dictionary for autofill, without the fields hidden from ``user``."""
    from ..utils.authorization import hidden_fields, is_log_model, visible_log_details

    if depth > 1:
        return {}
    
    data = {}
    hidden = hidden_fields(user, type(instance))
    is_log = is_log_model(type(instance))

    for field in instance._meta.get_fields():
        if field.auto_created and not field.concrete:
             continue

        if not field.concrete:
            continue

        try:
            field_name = field.name
            
            # Skip sensitive or system fields
            if _is_sensitive_api_field(field_name) or field.auto_created or field_name in hidden:
                continue
                
            value = getattr(instance, field_name)
            if is_log and field_name == 'details':
                value = visible_log_details(user, instance.model_key, value)
            
            # Handle different field types
            if value is None:
                data[field_name] = ""
            
            elif field.is_relation:
                # For ForeignKey, return the PK
                if field.many_to_one:
                     # If value is None handled above
                     data[field_name] = value.pk
                elif field.one_to_one:
                     # Forward OneToOne (e.g. Employee.user -> User)
                     if value:
                         data[field_name] = value.pk
            
            elif isinstance(value, (datetime, date)):
                 data[field_name] = value.isoformat()
                 
            elif field.get_internal_type() in ['FileField', 'ImageField']:
                # Skip files for autofill
                continue
                
            else:
                data[field_name] = value
        except Exception:
            continue
            
    # Include metadata
    data['_pk'] = instance.pk if instance.pk else ''
    return data

@login_required
def get_last_entry(request, app_label, model_name):
    try:
        model = apps.get_model(app_label, model_name)
    except LookupError:
        return JsonResponse({'error': 'Model not found'}, status=404)

    if not _can_view_model(request.user, model):
        return JsonResponse({'error': 'Permission denied'}, status=403)
        
    qs = _visible_queryset(request.user, model).order_by('-pk')
    before_id = request.GET.get('before_id')
    if before_id:
        try:
            qs = qs.filter(pk__lt=int(before_id))
        except ValueError:
            pass
            
    instance = qs.first()
    if not instance:
        return JsonResponse({'error': 'No record found'}, status=404)
        
    return JsonResponse(_serialize_instance(instance, request.user))

@login_required
def get_model_details(request, app_label, model_name, pk):
    """
    Fetch a specific model instance by PK.
    Pass pk='empty_schema' to get an empty structure (for clearing forms).
    """
    try:
        model = apps.get_model(app_label, model_name)
    except LookupError:
        return JsonResponse({'error': 'Model not found'}, status=404)

    if not _can_view_model(request.user, model):
        return JsonResponse({'error': 'Permission denied'}, status=403)
    
    if pk == 'empty_schema':
        # Create empty instance
        instance = model()
        # Create OneToOne relations too? (To get their fields)
        # This is hard because we don't know which ones exist or matter.
        # But `_serialize_instance` iterates fields.
        # getattr(instance, reverse_one_to_one) will likely be None or Error.
        # So we might miss clearing profile fields.
        # Use a workaround: Iterate fields and set empty string if not found.
        data = _serialize_instance(instance, request.user)
        # Manually ensure we return None/Empty for all fields?
        # _serialize_instance handles None -> "".
        return JsonResponse(data)

    instance = get_object_or_404(_visible_queryset(request.user, model), pk=pk)
    return JsonResponse(_serialize_instance(instance, request.user))
