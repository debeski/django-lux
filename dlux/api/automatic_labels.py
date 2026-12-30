"""Automatic second labels for the records that are there, for the Tables and data step (docs/second-labels.md, "Automatic")."""
from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from ..automatic_labels import fill, preview, take_away
from ..background_jobs import KIND_SECOND_LABELS, request_context, start_job, start_payload
from ..utils import user_matches_permission_token
from ..utils.authorization import hidden_fields


@login_required
@require_POST
def add_automatic_labels(request):
    """``do`` one thing for the posted ``field`` of ``model``: ``preview`` what is known, ``fill`` it in, or ``take`` it away again.

    For superusers, and not for a field that is hidden from everybody. A worker fills where one is alive.
    """
    if not user_matches_permission_token(request.user, 'is_superuser'):
        return JsonResponse({'success': False}, status=403)
    name, do = request.POST.get('field', ''), request.POST.get('do')
    try:
        model = apps.get_model(request.POST.get('model', ''))
    except (LookupError, ValueError):
        model = None
    if model is None or name not in {field.name for field in model._meta.local_concrete_fields} - hidden_fields(request.user, model):
        return JsonResponse({'success': False}, status=400)
    if do == 'preview' and (found := preview(model, name, user=request.user)) is not None:
        return JsonResponse({'success': True, **found})
    if do == 'fill':
        params = {'model': model._meta.label_lower, 'field': name, **request_context(request)}
        if (job := start_job(KIND_SECOND_LABELS, request.user, params)) is not None:
            return JsonResponse({'success': True, **start_payload(job)}, status=202)
        return JsonResponse({'success': True, **fill(request, model, name)})
    if do == 'take':
        return JsonResponse({'success': True, **take_away(request, model, name)})
    return JsonResponse({'success': False}, status=400)
