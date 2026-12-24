"""The Links window (Options > admin rail): apps, their sign-ins, and the central panel.

Superuser-only. Every view answers the dynamic modal; ``docs/client-apps.md`` and
``docs/composer-agent.md`` describe what the parts do.
"""

from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from ..auth import client_apps
from ..models import ClientApp, ClientToken
from ..notifications import notify
from ..ribbon import Ribbon, build_ribbon_tabs
from ..translations import get_strings
from ..updater import control_link
from ..updater.service import runtime_store
from ..utils import log_audit_event

SIGN_INS_PER_PAGE = 25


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
    items = [
        {'key': 'apps', 'label': s.get('links_part_apps'), 'icon': 'bi bi-phone'},
        {'key': 'signins', 'label': s.get('links_part_signins'), 'icon': 'bi bi-key'},
    ]
    if with_panel:
        items.append({'key': 'panel', 'label': s.get('links_part_panel'), 'icon': 'bi bi-diagram-3'})
    tabs = build_ribbon_tabs(
        {'param': 'part', 'default': part, 'items': items}, request=request, counts=counts, locked=True)
    for tab in tabs:
        tab.url = _links_url(part=tab.key)
        if tab.key not in counts:
            tab.count = None
    return Ribbon(strips=[tabs], layout='compact', style='accent', show_title=False, strings=s)


def _apps():
    live = Q(tokens__expires_at__gt=timezone.now(), tokens__user__is_active=True)
    return ClientApp.objects.annotate(
        sign_ins=Count('tokens', filter=live, distinct=True), permission_count=Count('permissions', distinct=True))


def _pk(value):
    return int(value) if str(value or '').isdecimal() and len(str(value)) < 19 else 0


def _sign_in_filter(params):
    """One app's or one person's sign-ins: ``(name, object)``, or ``('', None)`` for all."""
    if pk := _pk(params.get('app')):
        return 'app', get_object_or_404(ClientApp, pk=pk)
    if pk := _pk(params.get('user')):
        return 'user', get_object_or_404(get_user_model(), pk=pk)
    return '', None


def _sign_ins_context(request):
    by, owner = _sign_in_filter(request.GET)
    rows = client_apps.live_sign_ins()
    if owner is not None:
        rows = rows.filter(**{by: owner})
    page = Paginator(rows, SIGN_INS_PER_PAGE).get_page(request.GET.get('page'))
    here = {'part': 'signins', by: owner.pk} if owner is not None else {'part': 'signins'}
    return {
        'page': page, 'filter_by': by, 'filter_owner': owner, 'all_url': _links_url(part='signins'),
        'previous_url': _links_url(page=page.previous_page_number(), **here) if page.has_previous() else '',
        'next_url': _links_url(page=page.next_page_number(), **here) if page.has_next() else '',
        'end_all_url': f"{reverse('end_app_sign_ins')}?{by}={owner.pk}" if owner is not None and page else '',
    }


def _window(request, part, *, pairing_form=None):
    from ..forms.links import PairingForm

    link = _panel_state()
    with_panel = _has_agent(link)
    context = {'no_agent': part == 'panel' and not with_panel}
    if part not in ('signins', 'panel') or context['no_agent']:
        part = 'apps'
    if part == 'apps':
        context['apps'] = list(_apps())
    elif part == 'signins':
        context.update(_sign_ins_context(request))
    else:
        context.update(link=link, form=pairing_form or PairingForm(initial={'control_url': link['control_url']}))
    counts = {'apps': ClientApp.objects.count(), 'signins': client_apps.live_sign_ins().count()}
    context.update(part=part, ribbon=_ribbon(request, part, counts, with_panel))
    return _render(request, 'dlux/links/window.html', context)


@login_required
@never_cache
@require_GET
def links_view(request):
    _require_superuser(request)
    part = request.GET.get('part', '')
    if not _in_modal(request):
        return _on_options(part if part in ('signins', 'panel') else '')
    return JsonResponse({'html': _window(request, part)})


# Answers `{'html': ...}`: a menu or a ribbon button opens it as a dynamic modal.
links_view.dlux_modal = True


# ── Apps ─────────────────────────────────────────────────────────────────────

@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def client_app_form_view(request, pk=None):
    """Register an app, or change one."""
    from ..forms.links import ClientAppForm

    _require_superuser(request)
    app = get_object_or_404(ClientApp, pk=pk) if pk else None
    form = ClientAppForm(request.POST or None, instance=app)
    if request.method == 'POST' and form.is_valid():
        if app is None:
            form.instance.created_by = request.user
        saved = form.save()
        added, removed = form.permission_changes()
        if added or removed:
            log_audit_event(request, 'client_app_change', 'APP_PERMISSIONS', instance=saved,
                            details={'added': added, 'removed': removed})
        return _saved()
    html = _render(request, 'dlux/links/app_form.html', {
        'form': form, 'app': app, 'sign_ins': client_apps.live_sign_ins().filter(app=app).count() if app else 0,
    })
    return JsonResponse({'html': html}, status=400 if request.method == 'POST' else 200)


def _confirm(request, *, question, button, back_url=''):
    return JsonResponse({'html': _render(request, 'dlux/links/confirm.html', {
        'question': question, 'button': button, 'action': request.get_full_path(), 'back_url': back_url})})


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def client_app_delete_view(request, pk):
    _require_superuser(request)
    app = get_object_or_404(ClientApp, pk=pk)
    if request.method == 'POST':
        app.delete()
        return _saved()
    s = get_strings()
    return _confirm(request, question=s.get('links_delete_app_ask').format(app=app.name), button=s.get('links_delete_app'),
                    back_url=reverse('client_app_edit', args=[app.pk]))


# ── Sign-ins ─────────────────────────────────────────────────────────────────

def _log_sign_out(request, user, app, count=1, token=None):
    details = {'app': app.name} if app is not None else {}
    if token is not None:
        details['sign_in'] = token.key_prefix
    if count > 1:
        details['count'] = count
    log_audit_event(request, 'client_app_change', 'APP_SIGN_OUT', instance=user or app, model_name='app signin', details=details)


def _name(user):
    return user.get_full_name() or user.get_username()


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def end_app_sign_ins_view(request):
    """End one sign-in (``?signin=``), or all of an app (``?app=``) or a person (``?user=``)."""
    _require_superuser(request)
    s = get_strings()
    if pk := _pk(request.GET.get('signin')):
        token = get_object_or_404(ClientToken.objects.select_related('app', 'user'), pk=pk)
        # Back to the same list: all of them, or one app's or person's.
        back = {'part': 'signins', **{name: _pk(request.GET.get(name)) for name in ('app', 'user')}}
        if request.method == 'POST':
            token.delete()
            _log_sign_out(request, token.user, token.app, token=token)
            return _saved(**back)
        question = s.get('links_end_one_ask').format(app=token.app.name, user=_name(token.user))
        return _confirm(request, question=question, button=s.get('links_end_one'), back_url=_links_url(**back))
    by, owner = _sign_in_filter(request.GET)
    if owner is None:
        raise Http404
    user, app = (owner, None) if by == 'user' else (None, owner)
    if request.method == 'POST':
        count = client_apps.end_sign_ins(user=user, app=app)
        _log_sign_out(request, user, app, count)
        return _saved(part='signins')
    question = s.get(f'links_end_{by}_ask').format(name=_name(owner) if user else owner.name)
    return _confirm(request, question=question, button=s.get('links_end_all'),
                    back_url=_links_url(part='signins', **{by: owner.pk}))


@login_required
@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def end_own_app_sign_in_view(request, pk):
    """A person ends one of their own app sign-ins, from the profile."""
    token = get_object_or_404(ClientToken.objects.select_related('app'), pk=pk, user=request.user)
    s = get_strings()
    if request.method == 'POST':
        token.delete()
        _log_sign_out(request, request.user, token.app, token=token)
        notify.success(s.get('links_own_ended').format(app=token.app.name), request=request,
                       action='app_signed_out', category='security', persist=False)
        return JsonResponse({'success': True, 'refresh_parent': True, 'close_modal': True})
    return _confirm(request, question=s.get('links_own_end_ask').format(app=token.app.name), button=s.get('links_end_one'))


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
