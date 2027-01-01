"""The endpoint behind the pin icons and the pins of the Overview (:mod:`dlux.option_pins`)."""

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from ..option_pins import CHANGES, KEPT_LIMIT, PinsRefused, change_pins
from ..translations import get_strings
from ..utils.common import read_json


def _refuse(text_key):
    return JsonResponse({'success': False, 'message': get_strings().get(text_key, '')}, status=400)


@login_required
@require_POST
def update_pins(request):
    """``{"change": "add" | "remove" | "order" | "clear", "ids": [...]}`` for the calling person's own pins."""
    try:
        body = read_json(request.body)
    except (TypeError, ValueError):
        body = None
    change, ids = (body.get('change'), body.get('ids', [])) if isinstance(body, dict) else (None, None)
    if not isinstance(change, str) or change not in CHANGES or not isinstance(ids, list) or len(ids) > KEPT_LIMIT \
            or not all(isinstance(unit_id, str) for unit_id in ids):
        return _refuse('pins_not_saved')
    try:
        return JsonResponse({'success': True, 'pins': change_pins(request, change, ids)})
    except PinsRefused as refused:
        return _refuse(refused.text_key)
