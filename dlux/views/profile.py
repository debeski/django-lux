# Fundemental imports
import logging
from importlib import import_module
from urllib.parse import urlencode

from django.apps import apps
from django.conf import settings
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

# Project imports
from django.utils.module_loading import import_string
from ..guards import keep_session_after_rehash, require_current_password
from ..links import profile_address
from ..notifications import notify
from ..auth.trust import (
    current_session_trusted_device,
    device_label as _device_label,
    enforce_single_active_session,
    issue_trusted_device,
    revoke_linked_session_trust,
    sync_session_device_metadata,
    terminate_other_user_sessions,
    trusted_device_for_session,
)
from ..auth.session_history import (
    flag_sessions_revoked,
    hash_session_key,
    indexed_session_rows,
    mark_presence_sessions_ended,
)
from ..utils import (
    get_system_config,
    get_user_scope,
    get_user_management_tier_state_for_user,
    is_scope_enabled,
    log_audit_event,
    log_user_action,
    resolve_user_theme_preference,
)
from ..utils.preferences import change_preferences
from ..translations import get_strings
from ..models import ClientApp, LinkedDevice
from .client_apps import may_link_device
from .links import device_rows
from ..auth.forced_change import MARK, must_change_password
from ..auth.identity_check import confirmation_state
from .connections import connected_accounts_context
from .overview import overview_context
from .twofa import get_2fa_config

logger = logging.getLogger('dlux')


def _parse_session_datetime(value):
    try:
        parsed = timezone.datetime.fromisoformat(str(value or ''))
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
        return parsed
    except (TypeError, ValueError):
        return None


def _session_device_metadata_from_request(request):
    return sync_session_device_metadata(request)


def _sessions_live_in_table():
    """Whether a ``django_session`` row holds all that the session engine itself would read.

    Not for an engine that keeps copies there, nor for a project's own that loads in another way.
    """
    from django.contrib.sessions.backends.cached_db import SessionStore as CachedDatabaseStore
    from django.contrib.sessions.backends.db import SessionStore as DatabaseStore
    from django.contrib.sessions.models import Session

    try:
        store = import_module(settings.SESSION_ENGINE).SessionStore
        return (
            issubclass(store, DatabaseStore)
            and store.load in (DatabaseStore.load, CachedDatabaseStore.load)
            and store._get_session_from_db is DatabaseStore._get_session_from_db
            and store.get_model_class() is Session
        )
    except Exception:
        return False


def _load_session_from_configured_backend(session_key, row=None):
    """The session's store, data and expiry; ``row`` is its database row, when already read."""
    if not session_key:
        return None, {}, None
    try:
        session_engine = import_module(settings.SESSION_ENGINE)
        session_store = session_engine.SessionStore(session_key=session_key)
        if row is not None:
            session_store._session_cache = session_store.decode(row.session_data)
        data = dict(session_store.items())
        if not data:
            return session_store, {}, None
        return session_store, data, session_store.get_expiry_date()
    except Exception:
        return None, {}, None


def _profile_sessions_for_user(user, current_session_key=None, current_session_data=None, current_expire_date=None):
    sessions = []
    now = timezone.now()
    user_id = str(user.pk)
    has_current_session = False
    trusted_devices = apps.get_model('dlux', 'TrustedDevice').objects.filter(
        user=user,
        revoked_at__isnull=True,
        trusted_until__gt=now,
    )
    trusted_by_id = {device.pk: device for device in trusted_devices}
    trusted_by_session_key = {device.session_key: device for device in trusted_devices if device.session_key}
    PresenceSession = apps.get_model('dlux', 'UserPresenceSession')
    presence_sessions = list(PresenceSession.objects.filter(user=user))
    presence_by_session_hash = {
        item.session_key_hash: item
        for item in presence_sessions
    }
    open_presence_keys = {
        item.session_key
        for item in presence_sessions
        if item.session_key and item.ended_at is None and item.revoked_at is None
    }
    session_rows = {
        session.session_key: session
        for session in indexed_session_rows().order_by('-expire_date')
    }
    database_expiry = {key: row.expire_date for key, row in session_rows.items()}
    rows_are_sessions = _sessions_live_in_table()
    candidate_keys = list(database_expiry)
    candidate_keys.extend(key for key in open_presence_keys if key not in database_expiry)
    if current_session_key and current_session_key not in candidate_keys:
        candidate_keys.append(current_session_key)

    stale_presence_keys = []
    for session_key in candidate_keys:
        is_current = bool(current_session_key and session_key == current_session_key)
        if is_current and isinstance(current_session_data, dict):
            session_store = None
            data = current_session_data
            expire_date = current_expire_date
        else:
            session_store, data, expire_date = _load_session_from_configured_backend(
                session_key, row=session_rows.get(session_key) if rows_are_sessions else None)
        if str(data.get('_auth_user_id') or '') != user_id:
            if session_store is not None and session_key in open_presence_keys:
                stale_presence_keys.append(session_key)
            continue

        metadata = data.get('dlux_device') if isinstance(data.get('dlux_device'), dict) else {}
        presence_session = presence_by_session_hash.get(hash_session_key(session_key))
        observed_user_agents = presence_session.user_agents if presence_session is not None and isinstance(presence_session.user_agents, list) else []
        observed_ips = presence_session.ip_addresses if presence_session is not None and isinstance(presence_session.ip_addresses, list) else []
        user_agent = metadata.get('user_agent') or (observed_user_agents[0] if observed_user_agents else '')
        last_seen = _parse_session_datetime(metadata.get('last_seen'))
        first_seen = _parse_session_datetime(metadata.get('first_seen'))
        if presence_session is not None:
            last_seen = last_seen or presence_session.last_seen_at
            first_seen = first_seen or presence_session.first_seen_at
        trusted_device = None
        trusted_device_id = metadata.get('trusted_device_id')
        if trusted_device_id is not None:
            try:
                trusted_device = trusted_by_id.get(int(trusted_device_id))
            except (TypeError, ValueError):
                trusted_device = None
        if trusted_device is None:
            trusted_device = trusted_by_session_key.get(session_key)

        has_current_session = has_current_session or is_current

        sessions.append({
            'session_key': session_key,
            'is_current': is_current,
            'device_label': _device_label(user_agent),
            'user_agent': user_agent,
            'ip_address': metadata.get('ip_address') or (observed_ips[0] if observed_ips else ''),
            'first_seen': first_seen,
            'last_seen': last_seen,
            'expire_date': expire_date or database_expiry.get(session_key) or now,
            'is_trusted': trusted_device is not None,
            'trusted_until': trusted_device.trusted_until if trusted_device is not None else None,
            'estimated_seconds': presence_session.estimated_seconds if presence_session is not None else 0,
            'request_count': presence_session.request_count if presence_session is not None else 0,
        })

    if stale_presence_keys:
        mark_presence_sessions_ended(stale_presence_keys)

    if current_session_key and not has_current_session:
        metadata = current_session_data.get('dlux_device') if isinstance(current_session_data, dict) and isinstance(current_session_data.get('dlux_device'), dict) else {}
        user_agent = metadata.get('user_agent') or ''
        trusted_device = None
        trusted_device_id = metadata.get('trusted_device_id')
        if trusted_device_id is not None:
            try:
                trusted_device = trusted_by_id.get(int(trusted_device_id))
            except (TypeError, ValueError):
                trusted_device = None
        if trusted_device is None:
            trusted_device = trusted_by_session_key.get(current_session_key)
        presence_session = presence_by_session_hash.get(hash_session_key(current_session_key))
        observed_user_agents = presence_session.user_agents if presence_session is not None and isinstance(presence_session.user_agents, list) else []
        observed_ips = presence_session.ip_addresses if presence_session is not None and isinstance(presence_session.ip_addresses, list) else []
        user_agent = user_agent or (observed_user_agents[0] if observed_user_agents else '')
        sessions.append({
            'session_key': current_session_key,
            'is_current': True,
            'device_label': _device_label(user_agent),
            'user_agent': user_agent,
            'ip_address': metadata.get('ip_address') or (observed_ips[0] if observed_ips else ''),
            'first_seen': _parse_session_datetime(metadata.get('first_seen')) or (presence_session.first_seen_at if presence_session is not None else None),
            'last_seen': _parse_session_datetime(metadata.get('last_seen')) or (presence_session.last_seen_at if presence_session is not None else None) or now,
            'expire_date': current_expire_date or now,
            'is_trusted': trusted_device is not None,
            'trusted_until': trusted_device.trusted_until if trusted_device is not None else None,
            'estimated_seconds': presence_session.estimated_seconds if presence_session is not None else 0,
            'request_count': presence_session.request_count if presence_session is not None else 0,
        })

    sessions = sorted(sessions, key=lambda item: (not item['is_current'], -(item['last_seen'] or item['expire_date']).timestamp()))
    current_is_trusted = any(item['is_current'] and item['is_trusted'] for item in sessions)
    for item in sessions:
        item['is_revoke_protected'] = bool(item['is_trusted'] and not item['is_current'] and not current_is_trusted)
        item['can_revoke'] = bool(not item['is_current'] and not item['is_revoke_protected'])
    return sessions


def _profile_section(request, profile_config):
    """What the section Profile shows: the person, and how complete the account is."""
    user = request.user
    profile = getattr(user, 'profile', None)
    complete = [
        user.first_name and user.last_name, user.email,
        profile and profile.phone, profile and profile.profile_picture,
    ]
    if any(get_2fa_config().values()):
        complete.append(profile and profile.is_2fa_enabled)
    return {
        'profile_show_completion': profile_config.get('show_completion_widget', True),
        'completeness': 100 * sum(map(bool, complete)) // len(complete),
        'current_user_management_tier': get_user_management_tier_state_for_user(user),
    }


#: The sections of the profile: name, text of its tab, icon.
SECTIONS = (
    ('profile', 'profile', 'bi-person'),
    ('security', 'profile_section_security', 'bi-shield-lock'),
    ('devices', 'profile_section_devices', 'bi-laptop'),
)


def devices_section(user, profile_config):
    """What Devices holds for this person: browsers, linked devices, linking one. With none there is no section."""
    can_link = may_link_device(user)
    # Without a linked app there is nothing to say about devices.
    return profile_config.get('show_session_device_cards', True), can_link or ClientApp.objects.exists(), can_link


# Profile View — one address with the sections Profile, Security and Devices; takes the password form
@login_required
def user_profile(request):
    CustomPasswordChangeForm = import_string('dlux.forms.CustomPasswordChangeForm')
    user = request.user
    password_form = None

    if request.method == 'POST':
        password_form = CustomPasswordChangeForm(user, request.POST)
        previous_hash = user.password
        valid = password_form.is_valid()
        if not valid:
            # A correct current password is re-hashed by the check even when the
            # form fails on the new one; keep this session signed in.
            keep_session_after_rehash(request, user, previous_hash)
        if valid:
            sign_out_other_sessions = bool(
                password_form.cleaned_data.get('sign_out_other_sessions')
                and not get_system_config().get('prevent_multiple_active_sessions', False)
            )
            password_form.save()
            profile = getattr(user, 'profile', None)
            preferences = getattr(profile, 'preferences', {}) if profile is not None else {}
            if isinstance(preferences, dict) and preferences.get(MARK):
                def unmark(stored, _profile):
                    stored.pop(MARK, None)

                profile.preferences = change_preferences(user.pk, unmark).preferences
            log_audit_event(request, 'password_change', "PASSWORD_CHANGE", instance=user, model_name="password")
            sessions_ended = 0
            if sign_out_other_sessions:
                sessions_ended = terminate_other_user_sessions(
                    user,
                    keep_session_key=request.session.session_key,
                    reason='signed_out_remotely',
                )
            update_session_auth_hash(request, password_form.user)
            s = get_strings()
            message_key = 'msg_password_changed_sessions_ended' if sessions_ended else 'msg_password_changed'
            default_message = (
                'Password changed and all other signed-in devices were signed out.'
                if sessions_ended else
                'Password changed successfully!'
            )
            notify.success(
                s.get(message_key, default_message),
                request=request,
                action='password_changed',
                category='security',
                metadata={'message_key': message_key, 'sessions_ended': sessions_ended},
            )
            if getattr(password_form.user, '_dlux_providers_unlinked', 0):
                notify.info(
                    s.get('msg_providers_unlinked'),
                    request=request,
                    action='providers_unlinked',
                    category='security',
                    metadata={'message_key': 'msg_providers_unlinked'},
                )
            if LinkedDevice.objects.filter(user=user).exists():
                notify.info(
                    s.get('msg_devices_sign_in_again'),
                    request=request,
                    action='devices_sign_in_again',
                    category='security',
                    metadata={'message_key': 'msg_devices_sign_in_again'},
                )
            return redirect(profile_address('security'))
        else:
            logger.warning("Password change validation failed for user pk=%s", user.pk)

    strings = get_strings()
    profile_config = get_system_config().get('profile_config') or {}
    must_change = must_change_password(user)
    show_browsers, show_linked_devices, can_link_device = devices_section(user, profile_config)
    labels = {name: strings.get(text) for name, text, _icon in SECTIONS
              if name != 'devices' or show_browsers or show_linked_devices}
    section = request.GET.get('section')
    if must_change or request.method == 'POST':
        section = 'security'
    elif section not in labels:
        section = 'profile'
    # A preview takes no clicks, so it shows every section at once, and the Overview above them.
    preview = bool(getattr(request, 'dlux_preview', None))
    shown = tuple(labels) if preview else (section,)

    _session_device_metadata_from_request(request)

    context = {
        'section': section,
        'section_title': labels[section],
        'shown_sections': shown,
        'sections': [] if must_change else [
            {'name': name, 'label': labels[name], 'icon': icon, 'current': name == section,
             'url': profile_address('' if name == 'profile' else name)}
            for name, _text, icon in SECTIONS if name in labels
        ],
        # Another section is another page to the in-place switch: it starts at its top.
        'dlux_page_part': section,
        'profile_config': profile_config,
        'user': user,
        'profile': getattr(user, 'profile', None),
        'force_password_change_required': must_change,
        'identity_state': confirmation_state(request),
        'confirm_url': f"{reverse('confirm_identity')}?{urlencode({'next': profile_address(section)})}",
    }
    if preview and not must_change:
        context.update(overview_context(request, strings, profile_config), overview_preview=True)
    if 'profile' in shown:
        context.update(_profile_section(request, profile_config))
    if 'security' in shown:
        context.update(
            password_form=CustomPasswordChangeForm(user) if password_form is None else password_form,
            config_2fa=get_2fa_config(),
            connected_accounts=connected_accounts_context(user),
        )
    if 'devices' in shown:
        context.update(
            profile_show_devices=show_browsers,
            show_linked_devices=show_linked_devices,
            can_link_device=can_link_device,
        )
        if show_browsers:
            context['active_sessions'] = _profile_sessions_for_user(
                user, request.session.session_key, dict(request.session.items()), request.session.get_expiry_date())
        if show_linked_devices:
            context['linked_devices'] = device_rows(LinkedDevice.objects.filter(user=user))

    return render(request, 'dlux/users/profile.html', context)


@login_required
@require_POST
def revoke_profile_session(request, session_key):
    if failure_response := require_current_password(
            request, redirect_name=profile_address('devices'), allow_confirmed=True, allow_recent=True):
        return failure_response

    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    target_session, decoded, _ = _load_session_from_configured_backend(session_key)
    if target_session is None:
        raise Http404
    if not decoded:
        mark_presence_sessions_ended([session_key])
        raise Http404

    if str(decoded.get('_auth_user_id') or '') != str(request.user.pk):
        message = get_strings().get('session_revoke_denied', 'That session does not belong to your account.')
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': message}, status=403)
        notify.error(
            message,
            request=request,
            action='session_revoke_denied',
            category='security',
            metadata={'message_key': 'session_revoke_denied'},
        )
        return redirect(profile_address('devices'))

    is_current_session = session_key == request.session.session_key
    metadata = decoded.get('dlux_device') if isinstance(decoded.get('dlux_device'), dict) else {}
    trusted_device_id = metadata.get('trusted_device_id')
    target_trusted_device = trusted_device_for_session(request.user, session_key, decoded)
    if target_trusted_device is not None and current_session_trusted_device(request) is None:
        message = get_strings().get('session_revoke_trusted_denied')
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': message}, status=403)
        notify.error(
            message,
            request=request,
            action='session_revoke_trusted_denied',
            category='security',
            metadata={'message_key': 'session_revoke_trusted_denied'},
        )
        return redirect(profile_address('devices'))

    target_session.delete(session_key)
    mark_presence_sessions_ended([session_key], revoked=True)
    if not is_current_session:
        # The other browser will get a "signed out remotely" interstitial next visit.
        flag_sessions_revoked([session_key], reason='signed_out_remotely')
    trusted_device_ids = []
    if trusted_device_id is not None:
        try:
            trusted_device_ids.append(int(trusted_device_id))
        except (TypeError, ValueError):
            pass
    revoke_linked_session_trust(request.user, [session_key], trusted_device_ids=trusted_device_ids)
    log_audit_event(request, 'session_revoke', "SESSION_REVOKE", instance=request.user, model_name="session", number=session_key[:8])

    success_message = get_strings().get('session_revoked_success', 'Session signed out.')
    if is_ajax:
        next_url = reverse('login') if is_current_session else profile_address('devices')
        if is_current_session:
            logout(request)
        return JsonResponse({
            'status': 'success',
            'message': success_message,
            'redirect_url': next_url,
        })

    notify.success(
        success_message,
        request=request,
        action='session_revoked',
        category='security',
        metadata={'message_key': 'session_revoked_success'},
    )
    if is_current_session:
        logout(request)
        return redirect('login')
    return redirect(profile_address('devices'))


@login_required
@require_POST
def trust_current_device(request):
    if failure_response := require_current_password(
            request, redirect_name=profile_address('devices'), allow_confirmed=True):
        return failure_response

    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'
    trusted_device = current_session_trusted_device(request)
    success_message = get_strings().get('trusted_device_added_success')

    if is_ajax:
        response = JsonResponse({
            'status': 'success',
            'message': success_message,
            'redirect_url': profile_address('devices'),
        })
    else:
        notify.success(
            success_message,
            request=request,
            action='trusted_device_added',
            category='security',
            metadata={'message_key': 'trusted_device_added_success'},
        )
        response = redirect(profile_address('devices'))

    if trusted_device is None:
        trusted_device = issue_trusted_device(request, response, request.user)
        log_audit_event(request, 'trusted_device_change', "TRUSTED_DEVICE", instance=request.user, model_name="trusted device")
    else:
        sync_session_device_metadata(request, trusted_device=trusted_device)
        enforce_single_active_session(request, request.user)

    return response


@login_required
def initial_user_setup(request):
    """First-login *Initial User Setup* modal (dlux dynamic modal).

    Lets the user pick theme / language / fonts (and an optional home override) up front —
    writing to ``Profile.preferences`` — instead of digging into Options later, then marks the
    profile configured. GET returns the modal fragment; POST saves + returns ``{success: True}``
    so the dynamic-modal JS closes and refreshes. A ``skip`` field just marks it configured.
    Which fields appear is governed by the admin's ``profile_config.onboarding_options`` and the
    matching ``allow_user_*_override`` flags.
    """
    from ..utils import get_system_config, get_effective_allowed_themes, user_home_override_enabled
    from ..themes import get_theme_options
    from ..fonts import get_available_fonts
    from ..discovery import build_user_home_url_options

    Profile = apps.get_model('dlux', 'Profile')
    profile, _ = Profile.all_objects.get_or_create(user=request.user)
    config = get_system_config()
    profile_config = config.get('profile_config') or {}
    onboarding_options = profile_config.get('onboarding_options') or {}
    s = get_strings()

    allow_theme = bool(onboarding_options.get('theme') and config.get('allow_user_theme_override', True))
    allow_language = bool(onboarding_options.get('language') and config.get('allow_user_language_override', True))
    allow_fonts = bool(onboarding_options.get('fonts') and config.get('allow_user_font_override', True))
    allow_home = user_home_override_enabled(config)

    if request.method == 'POST':
        chosen = {}
        if not request.POST.get('skip'):
            if allow_theme:
                theme = request.POST.get('theme')
                if theme in set(get_effective_allowed_themes(config)):
                    chosen['theme'] = theme
            if allow_language:
                lang = request.POST.get('language')
                if lang in (config.get('languages') or {}):
                    chosen['language'] = lang
            if allow_fonts:
                font = request.POST.get('font')
                allowed_font_slugs = set(config.get('allowed_fonts') or [f['slug'] for f in get_available_fonts()])
                if font in allowed_font_slugs:
                    chosen['font'] = font
            if allow_home:
                home = (request.POST.get('user_home_url') or '').strip()
                valid_home = {o['value'] for o in build_user_home_url_options(request.user)}
                chosen['user_home_url'] = home if home in valid_home else None

        def configure(prefs, stored):
            for key, value in chosen.items():
                if value:
                    prefs[key] = value
                else:
                    prefs.pop(key, None)
            stored.is_configured = True
            # Onboarding is the user's own preference selection — don't log it or fire a
            # "profile updated" notification (the preferences-only skip in signals doesn't catch
            # this two-field save).
            stored.skip_signal_logging = True
            return ['is_configured']

        change_preferences(request.user.pk, configure)
        # refresh_parent makes the dynamic modal reload the page (dismissing the modal and
        # applying the new theme/language immediately) instead of re-opening itself.
        return JsonResponse({'success': True, 'refresh_parent': True})

    prefs = profile.preferences if isinstance(profile.preferences, dict) else {}
    resolved_prefs = resolve_user_theme_preference(
        prefs,
        config,
        scope=get_user_scope(request.user),
        scopes_enabled=is_scope_enabled(),
    )
    allowed_font_slugs = set(config.get('allowed_fonts') or [])
    home_url_options = build_user_home_url_options(request.user) if allow_home else []
    assigned_home_url_option = None
    if allow_home:
        from ..utils import resolve_assigned_home_url
        assigned = resolve_assigned_home_url(request.user)
        assigned_home_url_option = next((o for o in home_url_options if o['value'] == assigned), None)
    context = {
        'allow_theme': allow_theme,
        'allow_language': allow_language,
        'allow_fonts': allow_fonts,
        'allow_home': allow_home,
        'theme_options': get_theme_options(s, config.get('allowed_themes')),
        'language_options': config.get('languages') or {},
        'font_options': [f for f in get_available_fonts() if not allowed_font_slugs or f['slug'] in allowed_font_slugs],
        'current_theme': resolved_prefs.get('theme') or config.get('default_theme'),
        'current_language': prefs.get('language') or config.get('default_language'),
        'current_font': prefs.get('font') or '',
        'current_home': prefs.get('user_home_url') or '',
        'home_url_options': home_url_options,
        'assigned_home_url_option': assigned_home_url_option,
        'DLUX_STRINGS': s,
    }
    # The dlux dynamic modal fetches via AJAX and expects {html: ...}; a direct browser GET
    # gets the rendered fragment.
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        from django.template.loader import render_to_string
        return JsonResponse({'html': render_to_string('dlux/users/initial_setup.html', context, request=request)})
    return render(request, 'dlux/users/initial_setup.html', context)
