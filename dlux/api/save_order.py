"""The address behind "Save order" of a list (``data-dlux-sortable-save``, docs/ui-integration.md)."""
import logging

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import DatabaseError
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from ..translations import get_strings
from ..utils.authorization import hidden_fields, user_has_model_permission, user_has_section_manage_permission
from ..utils.common import read_json
from ..utils.save_order import Changed, Gone, Mixed, order_field, put_in_order

logger = logging.getLogger('dlux')


def _refuse(status, text_key, **more):
    return JsonResponse({'success': False, 'message': get_strings().get(text_key, ''), **more}, status=status)


def _may_order(user, model, field):
    if getattr(model, 'is_section', False):
        allowed = user_has_section_manage_permission(user)
    else:
        allowed = user_has_model_permission(user, model, 'change')
    return allowed and field.name not in hidden_fields(user, model)


def _keys(model, values):
    """The posted keys as the model's own, each of them once, or ``None``."""
    if not isinstance(values, list) or not values:
        return None
    try:
        keys = [model._meta.pk.to_python(value) for value in values]
        return keys if None not in keys and len(set(keys)) == len(keys) else None
    except (ValidationError, TypeError, ValueError, OverflowError):
        return None


@login_required
@require_POST
def save_order(request, app_label, model_name):
    """``order``, once per record, is the new sequence; ``before``, a JSON list, the one the person started from."""
    try:
        model = apps.get_model(app_label, model_name)
    except LookupError:
        model = None
    field = order_field(model)[0] if model else None
    if field is None:
        return _refuse(404, 'sortable_not_saved')
    if not _may_order(request.user, model, field):
        return _refuse(403, 'sortable_not_allowed')
    try:
        before = read_json(request.POST.get('before', ''))
    except ValueError:
        before = None
    order, before = _keys(model, request.POST.getlist('order')), _keys(model, before)
    if not order or not before or set(order) != set(before):
        return _refuse(400, 'sortable_not_saved')
    try:
        changed = put_in_order(request.user, model, order, before)
    except (Gone, OverflowError):  # Or a key greater than any number the database holds.
        return _refuse(409, 'sortable_gone')
    except Mixed:
        return _refuse(400, 'sortable_not_saved')
    except Changed as other:
        return _refuse(409, 'sortable_changed', order=[str(pk) for pk in other.order])
    except DatabaseError:
        logger.exception('dlux: the order of %s was not saved.', model._meta.label)
        return _refuse(409, 'sortable_not_saved')
    if changed:
        from .. import log_activity

        log_activity('UPDATE', model=model, details={'order': [str(pk) for pk in order]})
    return JsonResponse({'success': True, 'changed': changed})
