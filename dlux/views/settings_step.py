"""An address for each settings step."""

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.urls import get_script_prefix, resolve, reverse
from django.views.decorators.http import require_http_methods

from ..system.constants import SETUP_STEP_INDEX


@login_required
@require_http_methods(['GET', 'POST'])
def settings_step_view(request, step):
    """Opens and saves the settings step ``step`` (its slug), with the answers of its window.

    It hands over to the view behind the address of the window, which a project may have replaced
    with its own (``modal_manager`` for System Settings, with ``?step=``): what a project guards
    or adds there holds here too.
    """
    if not request.user.is_superuser:
        return JsonResponse({'error': 'Permission denied'}, status=403)
    if step not in SETUP_STEP_INDEX:
        raise Http404
    window = reverse('modal_manager', args=['dlux', 'SystemSettings', 1])
    match = resolve('/' + window[len(get_script_prefix()):], getattr(request, 'urlconf', None))
    request.GET = request.GET.copy()
    request.GET['step'] = str(SETUP_STEP_INDEX[step])
    return match.func(request, *match.args, **match.kwargs)
