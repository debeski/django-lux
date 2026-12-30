"""The Overview: the first page of a person's Options.

What needs attention, the person's pins (``dlux.option_pins``), this and the latest other
sign-in, the state of the site for those who see System Info, and the person's own totals and
latest activity. It opens often, so it reads little: no list of sessions, and of the activity
only the names of the latest entries before the ten it shows.
"""
from datetime import timedelta

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from .. import option_pins, option_units
from ..auth.identity_check import SIGN_IN_ENTRY_KEY, SIGNED_IN_KEY
from ..auth.session_history import _coerce_aware
from ..auth.trust import device_label
from ..links import profile_address
from ..reports import (
    exclude_log_noise,
    filter_report_eligible_activity,
    is_report_eligible_activity_model_name,
    log_report_key,
)
from ..system.constants import REGISTRATION_STATUS_PENDING_APPROVAL
from ..translations import get_strings
from ..utils import (
    email_flow_ready,
    get_client_ip,
    get_email_service_status,
    get_system_config,
    is_global_staff,
    normalize_activity_log_model_key,
)
from .options import site_health
from .twofa import get_2fa_config

SIGN_IN_ACTIONS = {'login', 'logout'}
LATEST_READ = 200
FEED_LIMIT = 5
# Between the log entry of a sign-in and its session, for one that does not know its entry.
SIGN_IN_SLACK = timedelta(minutes=1)

# What dlux/users/overview.html links itself.
PAGE_HAS = option_units.Needs(
    (option_units.SETTINGS_CSS,), (option_units.OPTIONS_CSS, option_units.OPTIONS_COMPACT_CSS), (option_units.OPTIONS_JS,))


def _account_matters(user, strings):
    """What the person can do for the safety of their own account; only what this site offers."""
    profile = getattr(user, 'profile', None)
    if profile is None:
        return []
    security, matters = profile_address('security'), []
    if profile.is_2fa_enabled:
        if not profile.backup_codes:
            matters.append(('bi-shield-exclamation', strings.get('overview_no_backup_codes'), security))
    elif any(get_2fa_config().values()):
        matters.append(('bi-shield-exclamation', strings.get('overview_no_2fa'), security))
    if not str(user.email or '').strip() and email_flow_ready(get_email_service_status()):
        matters.append(('bi-envelope-exclamation', strings.get('overview_no_email'), profile_address()))
    return matters


def _site_matters(strings):
    """What waits for an administrator."""
    from ..updater.image_update import image_update_metadata
    from ..updater.service import get_ui_state

    matters, panel = [], f"{reverse('options_view')}#dlux-option-admin-panel"
    state, image = get_ui_state(), image_update_metadata()
    version = state['latest_version']
    if state['enabled'] and state['latest_compatible'] and version and version != state['active_version']:
        matters.append(('bi-arrow-down-circle', strings.get('overview_dlux_update', '').replace('{version}', version), panel))
    if image['available'] and not image.get('local_build'):
        matters.append(('bi-arrow-down-circle', strings.get('dlux_update_image'), panel))
    waiting = apps.get_model('dlux', 'PublicRegistration').objects.filter(status=REGISTRATION_STATUS_PENDING_APPROVAL).count()
    if waiting:
        matters.append(('bi-person-plus', f"{strings.get('pending_registrations')}: {waiting}", reverse('pending_registrations')))
    return matters


def _entry_nearest_to(began, entries):
    if began is None:
        return None
    near = entries.filter(created_at__range=(began - SIGN_IN_SLACK, began + SIGN_IN_SLACK)).values_list('created_at', 'pk')
    return min(((abs(at - began), pk) for at, pk in near), default=(None, None))[1]


def _sign_ins(request):
    """This sign-in, and the latest one in another browser or before it, if the log has it."""
    session = request.session
    device = session.get('dlux_device') if isinstance(session.get('dlux_device'), dict) else {}
    mark = session.get(SIGNED_IN_KEY) if isinstance(session.get(SIGNED_IN_KEY), dict) else {}
    try:
        began = timezone.datetime.fromtimestamp(float(mark['at']), tz=timezone.get_current_timezone())
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        began = _coerce_aware(device.get('first_seen'))
    this = {
        'at': began, 'device': device_label(request.META.get('HTTP_USER_AGENT')),
        'ip_address': device.get('ip_address') or get_client_ip(request),
    }
    entries = apps.get_model('dlux', 'ActivityLog').objects.filter(created_by=request.user, action__iexact='login')
    entries = entries.order_by('-created_at', '-pk').values('created_at', 'user_agent', 'ip_address')
    if SIGN_IN_ENTRY_KEY in session:
        own = session[SIGN_IN_ENTRY_KEY]
    else:
        own = _entry_nearest_to(began, entries)
    other = entries.exclude(pk=own).first() if own else entries.first()
    return this, other and {
        'at': other['created_at'], 'device': device_label(other['user_agent']), 'ip_address': other['ip_address'],
    }


def _own_activity(user):
    """The person's totals, and their log entries without the noise."""
    own = exclude_log_noise(apps.get_model('dlux', 'ActivityLog').objects.filter(created_by=user))
    work = filter_report_eligible_activity(own)
    for action in SIGN_IN_ACTIONS:
        work = work.exclude(action__iexact=action)
    stats = work.order_by().aggregate(
        total_actions=Count('pk'),
        docs_created=Count('pk', filter=Q(action='CREATE')),
        total_edits=Count('pk', filter=Q(action='UPDATE')),
        total_downloads=Count('pk', filter=Q(action__in=['DOWNLOAD', 'EXPORT'])),
    )
    return stats, own


def _feeds(own):
    """Their latest work, and the latest of everything else."""
    known, recent, system = {}, [], []

    def is_work(entry):
        if normalize_activity_log_model_key(entry.action or '') in SIGN_IN_ACTIONS:
            return False
        name = log_report_key(entry)
        if name not in known:
            known[name] = is_report_eligible_activity_model_name(name)
        return known[name]

    for entry in own.order_by('-created_at').only('pk', 'action', 'model_key', 'model_name')[:LATEST_READ]:
        feed = recent if is_work(entry) else system
        if len(feed) < FEED_LIMIT:
            feed.append(entry.pk)
        if len(recent) == len(system) == FEED_LIMIT:
            break
    entries = own.in_bulk(recent + system)
    return [entries[pk] for pk in recent if pk in entries], [entries[pk] for pk in system if pk in entries]


def overview_context(request, strings, profile_config):
    """Everything on the Overview but the pins."""
    user = request.user
    matters = [] if profile_config.get('security_nudges', 'subtle') == 'off' else _account_matters(user, strings)
    if user.is_superuser:
        matters += _site_matters(strings)
    this_sign_in, other_sign_in = _sign_ins(request)
    stats, own = _own_activity(user)
    context = {
        'attention': [{'icon': icon, 'text': text, 'url': url} for icon, text, url in matters],
        'this_sign_in': this_sign_in, 'other_sign_in': other_sign_in,
        'stats': stats, 'overview_show_activity': profile_config.get('show_activity_feed', True),
        # As the System Info of the admin panel.
        'site_health': site_health(strings) if user.is_superuser or is_global_staff(user) else None,
    }
    if context['overview_show_activity']:
        context['recent_activity'], context['system_interactions'] = _feeds(own)
    return context


@login_required
def account_overview(request):
    strings = get_strings()
    pins = option_pins.pinned_units(request)
    needs = option_units.needs_of(pins)
    return render(request, 'dlux/users/overview.html', {
        **overview_context(request, strings, get_system_config().get('profile_config') or {}),
        'overview_pins': [
            {'unit': unit, 'title': strings.get(unit.title_key, unit.title),
             'description': strings.get(unit.description_key, unit.description)}
            for unit in pins
        ],
        'option_needs': needs - PAGE_HAS,
        # It starts a project's card, after everything else.
        'pins_need_options_js': option_units.OPTIONS_JS in needs.scripts,
    })
