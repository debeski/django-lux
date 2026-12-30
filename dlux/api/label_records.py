"""What the Tables and data step asks about the records of a field with second labels (docs/second-labels.md, "A look at the records")."""
import time

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ..label_records import count, look, without_main
from ..second_labels import language_names, why_not
from ..utils import user_matches_permission_token
from ..utils.authorization import hidden_fields

#: So many fields may be asked for at once, and so long, in seconds, one answer takes. The browser asks for the rest again.
MOST_FIELDS, A_WHILE = 50, 2


def _field(user, given):
    """``(model, name)`` for ``app.model.field``: one that ``model`` itself holds, that can have second texts and that ``user`` may see. Else None."""
    key, _point, name = given.rpartition('.')
    try:
        model = apps.get_model(key)
    except (LookupError, ValueError):
        return None
    own = name in {field.name for field in model._meta.local_concrete_fields}
    return (model, name) if own and why_not(model, name) is None and name not in hidden_fields(user, model) else None


@never_cache
@login_required
@require_POST
def look_at_label_records(request):
    """``do`` one thing for each posted ``field``: ``look`` which languages it is in, ``count`` those without a text in the language ``main``,
    or ``show`` the newest of these. ``{'found': {field: answer}}``; a field that is not in it has to wait for the next question.

    For superusers. It goes by the ``main`` that is posted, because the settings on the page may not be saved yet.
    """
    user, do, main = request.user, request.POST.get('do'), request.POST.get('main', '')
    if not user_matches_permission_token(user, 'is_superuser'):
        return JsonResponse({'success': False}, status=403)
    given = list(dict.fromkeys(request.POST.getlist('field')))
    fields = {one: _field(user, one) for one in given[:MOST_FIELDS]}
    if not fields or None in fields.values() or do not in ('look', 'count', 'show') or (do != 'look' and main not in language_names()):
        return JsonResponse({'success': False}, status=400)
    ask, *about = {'look': (look,), 'count': (count, main), 'show': (without_main, main)}[do]
    found, until = {}, time.monotonic() + A_WHILE
    for one, (model, name) in fields.items():
        found[one] = ask(user, model, name, *about)
        if time.monotonic() > until:
            break
    return JsonResponse({'success': True, 'found': found})
