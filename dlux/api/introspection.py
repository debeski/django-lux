"""Generic model reader — the security boundary of this package.

Any authenticated user can call these with an arbitrary ``app_label`` /
``model_name``, so authorization is enforced here rather than by the URL: the
model permission is checked (:func:`_can_view_model`), the queryset is narrowed
to the caller's scope (:func:`_visible_queryset`), and sensitive fields are
stripped from the serialized output (:func:`_is_sensitive_api_field`).

Read those three together before changing any one of them.
"""
import logging
from datetime import date, datetime

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import FieldDoesNotExist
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

logger = logging.getLogger(__name__)

def _can_view_model(user, model):
    """Check if user has permission to view the model."""
    return user_has_model_permission(user, model, "view")

def _has_scope_field(model):
    try:
        model._meta.get_field("scope")
    except FieldDoesNotExist:
        return False
    return True

def _scope_filter_queryset(user, queryset):
    """Apply Dlux scope boundaries to generic API querysets."""
    if not is_scope_enabled():
        return queryset
    if getattr(user, "is_superuser", False) or is_global_staff(user):
        return queryset
    if not _has_scope_field(queryset.model):
        return queryset
    user_scope = get_user_scope(user)
    if user_scope is None:
        return queryset.none()
    return queryset.filter(scope=user_scope)

def _visible_queryset(user, model, queryset=None):
    """The rows of `model` the user may read: user and log rows, scope, then the
    project's row filters (`dlux.access.register_modal_queryset_filter`)."""
    from ..access import apply_modal_queryset_filters

    if queryset is None:
        queryset = model._default_manager.all()
    queryset = restrict_user_rows(user, model, queryset)
    queryset = restrict_log_rows(user, model, queryset)
    queryset = _scope_filter_queryset(user, queryset)
    return apply_modal_queryset_filters(queryset, user)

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

def _serialize_instance(instance, depth=0):
    """Serialize model instance to a dictionary for autofill."""
    if depth > 1:
        return {}
    
    data = {}

    for field in instance._meta.get_fields():
        if field.auto_created and not field.concrete:
             continue

        if not field.concrete:
            continue

        try:
            field_name = field.name
            
            # Skip sensitive or system fields
            if _is_sensitive_api_field(field_name) or field.auto_created:
                continue
                
            value = getattr(instance, field_name)
            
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
        
    return JsonResponse(_serialize_instance(instance))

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
        data = _serialize_instance(instance)
        # Manually ensure we return None/Empty for all fields?
        # _serialize_instance handles None -> "".
        return JsonResponse(data)

    instance = get_object_or_404(_visible_queryset(request.user, model), pk=pk)
    return JsonResponse(_serialize_instance(instance))
