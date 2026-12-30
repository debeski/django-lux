"""The Links window (Options > admin rail): linked apps and the central panel, and the devices in both
places that show them.

The window is for superusers. A person's devices are also on their own profile and on their record
under Users. Every view answers the dynamic modal; ``docs/client-apps.md`` and
``docs/composer-agent.md`` describe what the parts do.
"""

import time
from datetime import timedelta
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..auth import linked_devices
from ..forms.settings_password import password_question
from ..guards import own_password_refusal
from ..middleware import get_current_user
from ..models import ClientApp, LinkedDevice
from ..models.client_apps import linked_apps
from ..notifications import notify
from ..ribbon import Ribbon, build_ribbon_tabs
from ..second_labels import person_name, read_ahead
from ..translations import get_strings
from ..updater import control_link
from ..updater.service import runtime_store
from ..utils import get_system_config, log_audit_event
from ..utils.users import can_modify_target_user
from .client_apps import APP_TO_LINK_KEY, APP_TO_LINK_SECONDS

DEVICES_PER_PAGE = 25


def _require_superuser(request):
    if not getattr(getattr(request, 'user', None), 'is_superuser', False):
        raise PermissionDenied


def _in_modal(request):
    return request.headers.get('x-requested-with') == 'XMLHttpRequest'


def _on_options(part=''):
    """The Options page with this window open on it (``options.js`` reads the fragment)."""
    return redirect(f"{reverse('options_view')}#dlux-links{f'-{part}' if part else ''}")


def _panel_state():
    try:
        return control_link.control_link_state(runtime_store())
    except Exception:
        return {'bridge_available': False, 'enrolled': False, 'pending': False,
                'control_url': '', 'last_enroll': {}, 'agent_status_present': False}


def _has_agent(link):
    """Only the resident Composer agent can pair, and it always leaves its status file."""
    return bool(link['bridge_available'] and link['agent_status_present'])


def _links_url(**params):
    query = urlencode({name: value for name, value in params.items() if value})
    return reverse('manage_links') + (f'?{query}' if query else '')


def _render(request, template, context):
    return render_to_string(template, {'DLUX_STRINGS': get_strings(), **context}, request=request)


def _saved(**params):
    """The save is done: the modal goes on at this part of the window."""
    return JsonResponse({
        'success': True, 'show_url': _links_url(**params), 'show_title': get_strings().get('links_title')})


# ── The window ───────────────────────────────────────────────────────────────

def _ribbon(request, part, counts, with_panel):
    s = get_strings()
    items = [{'key': 'apps', 'label': s.get('links_part_apps'), 'icon': 'bi bi-phone'}]
    if with_panel:
        items.append({'key': 'panel', 'label': s.get('links_part_panel'), 'icon': 'bi bi-diagram-3'})
    tabs = build_ribbon_tabs(
        {'param': 'part', 'default': part, 'items': items}, request=request, counts=counts, locked=True)
    for tab in tabs:
        tab.url = _links_url(part=tab.key)
        if tab.key not in counts:
            tab.count = None
    return Ribbon(strips=[tabs], layout='compact', style='accent', show_title=False, strings=s)


def _password_missing(request, about, *, allow_recent):
    """The question that comes back instead of the save, or ``None``.

    Linking an app and giving it more ask every time, so an account without a password cannot,
    like other administration. What ends something (``allow_recent``) does not ask again within
    ten minutes, and never an account that has no password.
    """
    if allow_recent and not request.user.has_usable_password():
        return None
    refusal = own_password_refusal(request, str(request.POST.get('current_password') or ''), allow_recent=allow_recent)
    return password_question(refusal, about=about) if refusal else None


def may_end_devices_of(actor, user):
    """Who may sign out somebody else's device: superusers, and whoever may change that account."""
    return actor.is_superuser or (actor.has_perm('auth.change_user') and can_modify_target_user(actor, user))


def device_rows(devices):
    """Devices for a list, each with what its badge says and when it was used."""
    from ..templatetags.dlux_tags import dlux_timesince

    rows, s, now = list(devices.select_related('app', 'user')), get_strings(), timezone.now()
    read_ahead(get_current_user(), [device.user for device in rows])
    for device in rows:
        used_at = device.last_used_at or device.signed_in_at
        device.problem = linked_devices.state_of(device)
        device.used_text = (
            s.get('linked_device_used_now') if now - used_at < timedelta(minutes=1)
            else s.get('linked_device_used').format(time=dlux_timesince({}, used_at)))
    return rows


def _devices_context(request, app):
    page = Paginator(app.devices.order_by('-linked_at', '-pk'), DEVICES_PER_PAGE).get_page(request.GET.get('page'))
    here = {'part': 'devices', 'app': app.pk}
    return {
        'app': app, 'page': page, 'devices': device_rows(page.object_list), 'apps_url': _links_url(),
        'previous_url': _links_url(page=page.previous_page_number(), **here) if page.has_previous() else '',
        'next_url': _links_url(page=page.next_page_number(), **here) if page.has_next() else '',
    }


def _pk(value):
    return int(value) if str(value or '').isdecimal() and len(str(value)) < 19 else 0


def _window(request, part, *, pairing_form=None):
    from ..forms.links import PairingForm

    link = _panel_state()
    with_panel = _has_agent(link)
    context = {'no_agent': part == 'panel' and not with_panel}
    if part == 'devices':
        context.update(_devices_context(request, get_object_or_404(ClientApp, pk=_pk(request.GET.get('app')))))
    elif part == 'panel' and with_panel:
        context.update(link=link, form=pairing_form or PairingForm(initial={'control_url': link['control_url']}))
    else:
        part = 'apps'
        context['apps'] = list(linked_apps())
    tab = 'panel' if part == 'panel' else 'apps'
    context.update(part=part, ribbon=_ribbon(request, tab, {'apps': ClientApp.objects.count()}, with_panel))
    return _render(request, 'dlux/links/window.html', context)


@login_required
@never_cache
@require_GET
def links_view(request):
    _require_superuser(request)
    part = request.GET.get('part', '')
    if not _in_modal(request):
        return _on_options(part if part in ('add', 'panel') else '')
    if part == 'add':
        # From the approval page: the app that nobody has linked yet.
        return client_app_form_view(request)
    return JsonResponse({'html': _window(request, part)})


# Answers `{'html': ...}`: a menu or a ribbon button opens it as a dynamic modal.
links_view.dlux_modal = True


# ── Linked apps ──────────────────────────────────────────────────────────────

def _app_that_asked(request):
    """The app a superuser opened this site with a moment ago: ``(its ID, what it asked for)``."""
    kept = request.session.get(APP_TO_LINK_KEY)
    if not isinstance(kept, dict) or not 0 <= time.time() - float(kept.get('at') or 0) < APP_TO_LINK_SECONDS:
        return '', []
    return str(kept.get('app_id') or ''), list(kept.get('asked') or [])


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def client_app_form_view(request, pk=None):
    """Link an app, or change what it may do."""
    from ..forms.links import ClientAppForm

    _require_superuser(request)
    app = get_object_or_404(ClientApp, pk=pk) if pk else None
    app_id, asked = ('', []) if app else _app_that_asked(request)
    form = ClientAppForm(request.POST or None, instance=app, asked=asked, initial={'app_id': app_id} if app_id else None)
    if request.method == 'POST' and form.is_valid():
        # Another ID is another app.
        if app is None or form.adds_abilities() or 'app_id' in form.changed_data:
            if question := _password_missing(request, 'links_password', allow_recent=False):
                return question
        if app is None:
            form.instance.created_by = request.user
        saved, added, taken = form.save()
        request.session.pop(APP_TO_LINK_KEY, None)
        if app is None or added or taken:
            log_audit_event(request, 'client_app_change', 'APP_PERMISSIONS', instance=saved,
                            details={'added': added, 'removed': taken})
        return _saved()
    html = _render(request, 'dlux/links/app_form.html', {
        'form': form, 'app': app, 'app_that_asked': app_id,
        'app_asks': get_strings().get('links_app_asks').format(app=app_id),
        'action': reverse('client_app_edit', args=[app.pk]) if app else reverse('client_app_add'),
        'device_count': app.devices.count() if app else 0,
    })
    return JsonResponse({'html': html}, status=400 if request.method == 'POST' else 200)


def _confirm(request, *, question, button, back_url='', icon='bi-box-arrow-right'):
    return JsonResponse({'html': _render(request, 'dlux/links/confirm.html', {
        'question': question, 'button': button, 'action': request.get_full_path(), 'back_url': back_url, 'icon': icon})})


def _log_sign_out(request, instance, **details):
    log_audit_event(request, 'client_app_change', 'APP_SIGN_OUT', instance=instance, model_name='app signin', details=details)


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def client_app_delete_view(request, pk):
    """Unlink an app: its devices are signed out, and it is not known here any more."""
    _require_superuser(request)
    app = get_object_or_404(ClientApp, pk=pk)
    s, count = get_strings(), app.devices.count()
    if request.method == 'POST':
        if question := _password_missing(request, 'links_end_password', allow_recent=True):
            return question
        if count := linked_devices.sign_out_everyone(app=app):
            _log_sign_out(request, app, app=app.name, count=count)
        app.delete()
        return _saved()
    return _confirm(request, question=s.get('links_unlink_ask').format(app=app.name, count=count),
                    button=s.get('links_unlink'), back_url=reverse('client_app_edit', args=[app.pk]), icon='bi-link-45deg')


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def client_app_sign_out_view(request, pk):
    """Sign everyone out of an app that stays linked."""
    _require_superuser(request)
    app = get_object_or_404(ClientApp, pk=pk)
    s = get_strings()
    if request.method == 'POST':
        if question := _password_missing(request, 'links_end_password', allow_recent=True):
            return question
        if count := linked_devices.sign_out_everyone(app=app):
            _log_sign_out(request, app, app=app.name, count=count)
        return _saved(part='devices', app=app.pk)
    return _confirm(request, question=s.get('links_sign_out_all_ask').format(app=app.name, count=app.devices.count()),
                    button=s.get('links_sign_out_all'), back_url=_links_url(part='devices', app=app.pk))


# ── One device ───────────────────────────────────────────────────────────────

def _name(user):
    return person_name(user) or user.get_username()


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def linked_device_sign_out_view(request, pk):
    """Sign one device out: the person's own, or one of an account the signed-in person may manage.

    ``?from=links`` and ``?from=user`` say which list to go back to.
    """
    device, s = LinkedDevice.objects.select_related('app', 'user').filter(pk=pk).first(), get_strings()
    if device is None:
        # Signed out in another window, or by the app itself: what was asked for is so.
        if request.method != 'POST':
            return JsonResponse({'html': _render(request, 'dlux/links/gone.html', {})})
        if request.GET.get('from') == 'links' and request.user.is_superuser:
            return _saved()
        return JsonResponse({'success': True, 'refresh_parent': True, 'close_modal': True})
    user, own = device.user, device.user_id == request.user.pk
    if not own and not may_end_devices_of(request.user, user):
        raise PermissionDenied
    came_from = request.GET.get('from', '')
    if came_from == 'links' and request.user.is_superuser:
        back = _links_url(part='devices', app=device.app_id, page=_pk(request.GET.get('page')))
    else:
        back = reverse('user_detail_modal', args=[user.pk]) if came_from == 'user' and not own else ''
    if request.method == 'POST':
        if question := _password_missing(request, 'links_end_password', allow_recent=True):
            return question
        linked_devices.sign_out([device])
        _log_sign_out(request, user, app=device.app.name, device=device.name)
        if back:
            title = s.get('links_title') if came_from == 'links' else s.get('user_details_header')
            return JsonResponse({'success': True, 'show_url': back, 'show_title': title})
        notify.success(s.get('linked_device_signed_out').format(device=device.name), request=request,
                       action='app_signed_out', category='security', persist=False)
        return JsonResponse({'success': True, 'refresh_parent': True, 'close_modal': True})
    used = device.last_used_at or device.signed_in_at
    text = s.get('linked_device_sign_out_ask' if own else 'linked_device_sign_out_other_ask').format(
        device=device.name, app=device.app.name, user=_name(user), used=date_format(timezone.localtime(used), 'Y-m-d H:i'))
    if own and get_system_config().get('profile_config', {}).get('show_session_device_cards', True):
        text = f"{text} {s.get('linked_device_browser_too')}"
    return _confirm(request, question=text,
        button=s.get('linked_device_sign_out'), back_url=back)


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def linked_device_rename_view(request, pk):
    from ..forms.links import DeviceNameForm

    device = get_object_or_404(LinkedDevice.objects.select_related('app', 'user'), pk=pk, user=request.user)
    form = DeviceNameForm(request.POST or None, device=device)
    if request.method == 'POST' and form.is_valid():
        LinkedDevice.objects.filter(pk=device.pk).update(name=form.cleaned_data['name'])
        return JsonResponse({'success': True, 'refresh_parent': True, 'close_modal': True})
    html = _render(request, 'dlux/links/device_name.html', {'form': form, 'action': request.path})
    return JsonResponse({'html': html}, status=400 if request.method == 'POST' else 200)


# ── Central panel ────────────────────────────────────────────────────────────

@login_required
@require_GET
def control_panel_page(request):
    """The address menus and notifications have: the window, open at its Central panel part."""
    _require_superuser(request)
    return _on_options('panel')


@login_required
@require_GET
def control_panel_status_view(request):
    _require_superuser(request)
    return JsonResponse({'ok': True, 'link': _panel_state()})


def _tell_pairing(request, level, message, action='control_panel_pair'):
    getattr(notify, level)(message, request=request, action=action, category='control_panel', persist=False, flash=True)


@login_required
@csrf_protect
@require_POST
def control_panel_connect_view(request):
    from ..forms.links import PairingForm

    _require_superuser(request)
    if 'cancel' in request.POST:
        return control_panel_cancel_view(request)
    form, s = PairingForm(request.POST), get_strings()
    if form.is_valid() and not _has_agent(_panel_state()):
        form.add_error(None, s.get('links_no_agent'))
    if form.is_valid():
        # The web tier cannot write the agent bridge (read-only runtime mount);
        # the update worker publishes this on its next tick.
        control_link.queue_enroll_request(form.cleaned_data['control_url'], form.cleaned_data['pairing_token'])
    if _in_modal(request):
        if form.is_valid():
            return _saved(part='panel')
        return JsonResponse({'success': False, 'html': _window(request, 'panel', pairing_form=form)}, status=400)
    if form.is_valid():
        _tell_pairing(request, 'success', s.get('control_link_requested'))
    else:
        _tell_pairing(request, 'error', next(iter(form.errors.values()))[0])
    return redirect('control_panel')


@login_required
@csrf_protect
@require_POST
def control_panel_cancel_view(request):
    _require_superuser(request)
    control_link.queue_cancel_request()
    if _in_modal(request):
        return _saved(part='panel')
    _tell_pairing(request, 'success', get_strings().get('control_link_cancelled'), 'control_panel_pair_cancel')
    return redirect('control_panel')
