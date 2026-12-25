"""Notification endpoints.

Read and dismiss the caller's own notifications. Every query is bound to
``request.user`` — no path here reads another user's rows.

An app (``client_api``) lists them and marks them as read, as its approval page says.
It cannot put them away, and a security notice stays unread until the person sees it
on the site: it may be the one that tells them about the app.
"""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ..client_api import client_api


def _is_app(request):
    return hasattr(request, 'dlux_client')


@client_api(needs=client_api.SIGNED_IN)
@login_required
@never_cache
def notifications_list(request):
    from ..notifications import get_notification_context

    try:
        limit = int(request.GET.get('limit') or 20)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 50))
    context = get_notification_context(request, limit=limit)
    return JsonResponse({
        'enabled': context.get('enabled', False),
        'items': context.get('items', []),
        'unread_count': context.get('unread_count', 0),
        'unread_level': context.get('unread_level', ''),
        'section_counts': context.get('section_counts', {}),
    })

@client_api(needs=client_api.SIGNED_IN)
@login_required
@require_POST
def notification_mark_read(request, pk):
    from ..notifications import mark_notification_read, serialize_notification_state, states_for_request

    states = None
    if _is_app(request):
        states = states_for_request(request)
        if states.filter(notification_id=pk, notification__category='security').exists():
            raise PermissionDenied
    try:
        state = mark_notification_read(request.user, pk, states)
    except Exception:
        if _is_app(request):
            raise Http404
        return JsonResponse({'success': False, 'error': 'Notification not found'}, status=404)
    return JsonResponse({'success': True, 'item': serialize_notification_state(state, request=request)})

@login_required
@require_POST
def notification_dismiss(request, pk):
    from ..notifications import NotificationLockedError, dismiss_notification

    try:
        dismiss_notification(request.user, pk)
    except NotificationLockedError as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=409)
    except Exception:
        return JsonResponse({'success': False, 'error': 'Notification not found'}, status=404)
    return JsonResponse({'success': True})

@client_api(needs=client_api.SIGNED_IN)
@login_required
@require_POST
def notifications_mark_all_read(request):
    from ..notifications import get_notification_context, mark_all_notifications_read, states_for_request

    if not _is_app(request):
        count = mark_all_notifications_read(request.user)
        return JsonResponse({'success': True, 'updated': count, 'unread_count': 0})
    count = mark_all_notifications_read(
        request.user, states_for_request(request).exclude(notification__category='security'))
    left = get_notification_context(request, limit=0)['unread_count']
    return JsonResponse({'success': True, 'updated': count, 'unread_count': left})

@login_required
@require_POST
def notifications_clear_all(request):
    from ..notifications import clear_all_notifications

    count = clear_all_notifications(request.user)
    return JsonResponse({'success': True, 'updated': count, 'unread_count': 0})
