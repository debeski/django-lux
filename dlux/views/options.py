"""System options views.

Serves `sys/options/` (`options_view`) and the system administration actions
that hang off it: the live service probes (database, cache, DRF/API, task worker,
email), the System Settings dynamic modal, first-run setup, settings export,
email configuration and test sends, and the two destructive admin actions. Was
named `general.py` until 1.8.0, which undersold it — nothing here is general,
it is one domain, and the route has always been `sys/options/`.
"""
# Fundemental imports
import os
import platform
import sys
import json
import logging
import uuid
from collections import namedtuple
from copy import deepcopy
from pathlib import Path

import django
from crispy_forms.utils import render_crispy_form
from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.cache import caches
from django.core.validators import validate_email
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.template.context_processors import csrf
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST, require_http_methods
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.module_loading import import_string
from django.utils.text import slugify

from dlux import __version__
from dlux.forms.settings_password import password_question, settings_password_refusal
from dlux.guards import require_current_password
from dlux.links import home_address
from dlux.system.constants import DEFAULT_HOME_URL, SETUP_STEP_COUNT, SETUP_STEP_EMAIL
from dlux.notifications import notify
from dlux.translations import get_current_language_code, get_strings
from dlux.utils import (
    SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_APPLIED,
    SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_CONFIGURED,
    apply_system_settings_import,
    bootstrap_system_settings_config_json,
    export_system_settings_payload,
    get_email_service_status,
    get_system_config,
    send_dlux_mail,
    is_global_staff,
    normalize_language_catalog,
    normalize_homepage_config,
    normalize_system_names,
)
from dlux.system.constants import EMAIL_CONFIG_NO_RESULT
from dlux.utils.import_export import (
    SYSTEM_SETTINGS_IMPORT_MAX_BYTES,
    SettingsImportError,
    read_system_settings_import,
    settings_import_error_message,
)
from dlux.utils.mail import email_environment_digest, email_test_holds

logger = logging.getLogger(__name__)




@login_required
@require_POST
def ribbon_tabs_preview_view(request):
    """The tabs a strip would draw, for a strip that has not been saved yet.

    The builder cannot work this out itself. Tabs from a choice field are in the
    catalog already, but a strip over a relation is one tab per *row* — the
    reader's own scoped rows at that — and only the server can enumerate those.
    Without this a strip drawn in Settings rendered as an empty preview: nothing
    to reorder, rename, hide, or even look at, until it had been saved and the
    page reopened.

    Draws through `build_ribbon_tabs`, the same call a list page makes, so the
    preview cannot drift from what the page will actually show.
    """
    # As the settings window it belongs to: a strip names the rows of any related table.
    if not request.user.is_superuser:
        raise PermissionDenied

    from ..ribbon.tabs import build_ribbon_tabs
    from ..system.normalizers import normalize_ribbon_preview

    try:
        payload = json.loads(request.body or '{}')
    except ValueError:
        return JsonResponse({'error': 'invalid payload'}, status=400)

    model_key = str(payload.get('model') or '')
    sources = payload.get('sources')
    if not model_key or not isinstance(sources, list):
        return JsonResponse({'error': 'model and sources are required'}, status=400)

    # Only models the builder itself offers, so this cannot be used to enumerate
    # rows of a table that has nothing to do with the ribbon.
    from ..ribbon.catalog import ribbon_view_models

    entry = ribbon_view_models().get(model_key)
    if entry is None:
        return JsonResponse({'error': 'unknown model'}, status=404)

    # What a saved strip would keep of it, and nothing else: some keys are meant
    # for a strip that a project writes in Python.
    strip = normalize_ribbon_preview(payload)
    if strip is None:
        return JsonResponse({'error': 'model and sources are required'}, status=400)

    try:
        tabs = build_ribbon_tabs(strip, model=entry[0], request=request)
    except Exception as exc:
        # A half-built strip is normal here — the operator is still choosing.
        return JsonResponse({'error': str(exc)}, status=400)

    return JsonResponse({'tabs': [
        {'key': tab.key, 'label': tab.label, 'icon': tab.icon or ''} for tab in tabs
    ]})


def setup_step_cards(strings):
    """The wizard's steps with their strings resolved, in presentation order.

    Both the Options tiles and the setup nav render from this, so neither can
    drift from the other or from `SETUP_STEPS` — the drift this replaces had the
    nav opening the wrong panel for every step past the thirteenth.
    """
    from ..system.constants import SETUP_STEPS

    return [
        {
            'index': index,
            'number': index + 1,
            'slug': slug,
            'icon': icon,
            'label': strings.get(f'system_settings_{slug}', slug.replace('_', ' ').title()),
            'description': strings.get(f'system_settings_{slug}_desc', ''),
        }
        for index, (slug, icon, _keywords) in enumerate(SETUP_STEPS)
    ]


PROJECT_SETTINGS_STEP_ICON = 'bi-sliders2'

# Session key of the settings file chosen in the first setup: normalized, without
# secrets, and applied to the unsaved settings each time the wizard is drawn.
SETUP_IMPORT_KEY = 'dlux_setup_import'
# Each language adds a whole column of texts to the wizard.
SETUP_IMPORT_MAX_LANGUAGES = 30

SetupImport = namedtuple('SetupImport', 'id filename settings')


def _held_setup_import(request):
    held = request.session.get(SETUP_IMPORT_KEY)
    return SetupImport(**held) if held else None


def _keep_setup_import(request, upload, instance, strings):
    """Hold an uploaded settings file for the wizard. Returns the reason it is refused, or ''."""
    try:
        if upload.size > SYSTEM_SETTINGS_IMPORT_MAX_BYTES:
            raise SettingsImportError('too_large')
        _payload, settings_found = read_system_settings_import(upload.read(SYSTEM_SETTINGS_IMPORT_MAX_BYTES + 1))
        if not settings_found:
            raise SettingsImportError('invalid_file')
        if len(settings_found.get('languages') or ()) > SETUP_IMPORT_MAX_LANGUAGES:
            return strings.get(
                'system_setup_import_languages', 'The setup wizard takes a settings file with up to {limit} languages.',
            ).format(limit=SETUP_IMPORT_MAX_LANGUAGES)
        held = SetupImport(uuid.uuid4().hex, str(upload.name or ''), settings_found)
        try:
            # A file the wizard cannot show would leave no page to remove it from.
            form, _sections = _setup_wizard(request, deepcopy(instance), strings, held)
            render_crispy_form(form, context={**csrf(request), 'request': request, 'DLUX_STRINGS': strings})
        except Exception as exc:
            logger.warning('A settings file the setup wizard cannot show was refused.', exc_info=True)
            raise SettingsImportError('invalid_file') from exc
    except SettingsImportError as exc:
        return settings_import_error_message(exc, strings)
    request.session[SETUP_IMPORT_KEY] = held._asdict()
    return ''


def _setup_import_response(request, instance, strings):
    """Take, replace or drop the wizard's settings file.

    The page asks in the background and loads the wizard again; a plain form post
    does the same with a redirect.
    """
    upload = request.FILES.get('settings_import_file')
    problem = ''
    if upload is None:
        request.session.pop(SETUP_IMPORT_KEY, None)
    else:
        problem = _keep_setup_import(request, upload, instance, strings)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': not problem, 'message': problem}, status=400 if problem else 200)
    if problem:
        notify.error(problem, request=request, action='system_setup_import_invalid', category='system')
    return redirect('system_setup')


def _setup_project_sections(request, data=None, extra_config=None):
    """Each registered project settings tile, as a section of the setup wizard.

    The tile's own form, built the way its Options modal builds it but with its
    field names prefixed, so every section posts in the wizard's one form without
    clashing. A tile whose form cannot be built is left out of setup — it is
    still reachable from Options — rather than breaking first-run setup.
    """
    from dlux.options import app_settings_form_prefix, build_app_settings_form, get_setup_app_settings

    sections = []
    for definition in get_setup_app_settings(request):
        try:
            form = build_app_settings_form(
                definition, request, data=data, prefix=app_settings_form_prefix(definition['namespace']),
                extra_config=extra_config,
            )
        except Exception:
            logger.exception(
                "App settings '%s' could not build its form; leaving it out of setup.",
                definition['namespace'],
            )
            continue
        sections.append({
            'definition': definition,
            'form': form,
            'has_helper': getattr(form, 'helper', None) is not None,
        })
    return sections


def _project_setup_step_card(strings, index):
    return {
        'index': index,
        'number': index + 1,
        'slug': 'project_settings',
        'icon': PROJECT_SETTINGS_STEP_ICON,
        'label': strings.get('system_settings_project_settings', 'Project Settings'),
        'description': strings.get('system_settings_project_settings_desc', ''),
    }


def _render_project_setup_step(request, sections, strings, index):
    return render_to_string(
        'dlux/setup/project_settings_step.html',
        {'sections': sections, 'DLUX_STRINGS': strings, 'step_number': index + 1},
        request=request,
    )


def _merge_project_sections(instance, sections):
    """Fold every section's value into ``instance.extra_config``; False on a refusal.

    Merged into the row the wizard is about to save rather than written with
    ``write_app_system_config``: that loads and saves the row again, and a second
    save straight after the wizard's own is one stale read from undoing it.
    """
    from dlux.options import AppSystemConfigError, get_app_settings_form_value, merge_app_system_config

    extra_config = getattr(instance, 'extra_config', None)
    for section in sections:
        namespace = section['definition']['namespace']
        try:
            value = get_app_settings_form_value(section['definition'], section['form'], extra_config=extra_config)
            extra_config = merge_app_system_config(extra_config, namespace, value)
        except AppSystemConfigError as exc:
            section['form'].add_error(None, str(exc))
            return False
    instance.extra_config = extra_config
    return True


def _configured_home_url():
    config = get_system_config()
    return home_address(normalize_homepage_config(config.get('homepage_config') or config)['default_url'])

try:
    import psutil
except ImportError:
    psutil = None

try:
    import rest_framework
except ImportError:
    rest_framework = None

SERVICE_BADGE_CLASSES = {
    'online': 'bg-success',
    'degraded': 'bg-warning text-dark',
    'configured': 'bg-warning text-dark',
    'offline': 'bg-danger',
    'unknown': 'bg-secondary',
}


def _system_settings_english_name(system_settings=None):
    """The admin-configured English system name, only when one was actually set."""
    try:
        if system_settings is None:
            SystemSettings = apps.get_model('dlux', 'SystemSettings')
            system_settings = SystemSettings.load()
        names = normalize_system_names(getattr(system_settings, 'system_names', None))
        return str(names.get('en') or '').strip()
    except Exception:
        return ''


# Generic container / work-dir names (e.g. Docker `WORKDIR /app`) that don't identify a
# project, so the BASE_DIR slug is skipped for these and the configured name takes over.
_GENERIC_PROJECT_DIR_SLUGS = frozenset({
    'app', 'apps', 'src', 'source', 'code', 'project', 'projects',
    'web', 'www', 'site', 'sites', 'backend', 'server', 'srv', 'service',
    'usr', 'opt', 'home', 'workspace', 'root', 'tmp',
})


def _resolve_project_export_slug(system_settings=None):
    """Resolve a stable, human-readable slug for the settings export filename.

    Priority: project directory name (BASE_DIR, when not a generic work-dir name) → the
    configured English system name → the literal ``project``. The first one that produces
    a non-empty slug wins.
    """
    candidates = []

    base_dir = getattr(settings, 'BASE_DIR', None)
    if base_dir:
        try:
            base_name = Path(base_dir).resolve().name
        except (OSError, RuntimeError, TypeError, ValueError):
            base_name = str(base_dir).strip()
        base_slug = slugify(base_name or '').strip('-_')
        if base_slug and base_slug not in _GENERIC_PROJECT_DIR_SLUGS:
            candidates.append(base_slug)

    candidates.append(_system_settings_english_name(system_settings))

    for candidate in candidates:
        slug = slugify(candidate or '').strip('-_')
        if slug:
            return slug
    return 'project'


def _system_settings_export_filename(system_settings=None):
    today = timezone.localdate().isoformat()
    return f"dlux-{_resolve_project_export_slug(system_settings)}-{today}.json"

SERVICE_STATE_LABEL_KEYS = {
    'online': 'status_online',
    'degraded': 'status_degraded',
    'configured': 'status_configured',
    'offline': 'status_offline',
    'unknown': 'status_unknown',
}


def _service_status(state, detail='', note='', url='', note_key='', note_context=None):
    return {
        'state': state,
        'detail': detail,
        'note': note,
        'note_key': note_key,
        'note_context': note_context or {},
        'url': url,
        'badge_class': SERVICE_BADGE_CLASSES.get(state, 'bg-secondary'),
    }


def _localize_service_status(service, strings):
    if not service:
        return None
    service['label'] = strings.get(
        SERVICE_STATE_LABEL_KEYS.get(service['state'], ''),
        service['state'].replace('_', ' ').title(),
    )
    if service.get('note_key'):
        template = strings.get(service['note_key'], service.get('note', ''))
        try:
            service['note'] = template.format(**service.get('note_context', {}))
        except Exception:
            service['note'] = template
    return service


def _database_label():
    vendor = getattr(connection, 'vendor', '') or ''
    label_map = {
        'postgresql': 'PostgreSQL',
        'sqlite': 'SQLite',
        'mysql': 'MySQL',
        'oracle': 'Oracle',
    }
    if vendor in label_map:
        return label_map[vendor]
    engine = connection.settings_dict.get('ENGINE', '')
    if engine:
        return engine.rsplit('.', 1)[-1].replace('_', ' ').title()
    return 'Database'


def _fetch_database_version(cursor):
    vendor = getattr(connection, 'vendor', '')
    if vendor == 'postgresql':
        cursor.execute('SHOW server_version')
    elif vendor == 'sqlite':
        cursor.execute('SELECT sqlite_version()')
    elif vendor == 'mysql':
        cursor.execute('SELECT VERSION()')
    else:
        return ''

    row = cursor.fetchone()
    version = str(row[0]).strip() if row and row[0] else ''

    if vendor == 'postgresql':
        return version.partition(' ')[0]

    return version


def _get_database_service():
    label = _database_label()
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
            try:
                version = _fetch_database_version(cursor)
            except Exception as exc:
                return _service_status(
                    'degraded',
                    detail=label,
                    note=f'Connected, but version lookup failed: {exc}',
                    note_key='service_db_version_lookup_failed',
                    note_context={'error': str(exc)},
                )
    except Exception as exc:
        return _service_status(
            'offline',
            detail=label,
            note=f'Error: {exc}',
            note_key='service_error_detail',
            note_context={'error': str(exc)},
        )

    detail = f'{label} {version}'.strip() if version else label
    return _service_status('online', detail=detail)


def _cache_backend_label(backend_path):
    label_map = {
        'RedisCache': 'Redis',
        'LocMemCache': 'Local Memory Cache',
        'FileBasedCache': 'File Cache',
        'DatabaseCache': 'Database Cache',
        'PyLibMCCache': 'Memcached',
        'PyMemcacheCache': 'Memcached',
        'DummyCache': 'Dummy Cache',
    }
    backend_name = (backend_path or '').rsplit('.', 1)[-1]
    if backend_name in label_map:
        return label_map[backend_name]
    return backend_name.replace('_', ' ') or 'Cache'


def _fetch_redis_version(cache_backend):
    """Best-effort Redis server version lookup across django-redis and Django's builtin backend."""
    client = None
    getter = getattr(getattr(cache_backend, 'client', None), 'get_client', None)
    if callable(getter):
        try:
            client = getter(write=False)
        except TypeError:
            client = getter()
    if client is None:
        getter = getattr(getattr(cache_backend, '_cache', None), 'get_client', None)
        if callable(getter):
            try:
                client = getter(None)
            except TypeError:
                client = getter()
    if client is None:
        return ''

    info = client.info('server')
    return str(info.get('redis_version', '')).strip()


def _get_cache_service():
    default_cache_config = (getattr(settings, 'CACHES', {}) or {}).get('default', {})
    backend_path = default_cache_config.get('BACKEND', '')
    if backend_path.endswith('.DummyCache'):
        return None

    label = _cache_backend_label(backend_path)
    cache_backend = caches['default']
    cache_key = f'dlux:health:{uuid.uuid4().hex}'

    try:
        cache_backend.set(cache_key, 'ok', timeout=15)
        value = cache_backend.get(cache_key)
        cache_backend.delete(cache_key)
    except Exception as exc:
        return _service_status(
            'offline',
            detail=label,
            note=f'Error: {exc}',
            note_key='service_error_detail',
            note_context={'error': str(exc)},
        )

    if value != 'ok':
        return _service_status(
            'degraded',
            detail=label,
            note='Cache responded, but the health probe returned an unexpected value.',
            note_key='service_cache_probe_unexpected',
        )

    detail = label
    if label == 'Redis':
        try:
            version = _fetch_redis_version(cache_backend)
        except Exception:
            version = ''
        if version:
            detail = f'{label} {version}'.strip()

    return _service_status('online', detail=detail)


def _get_drf_service():
    if not rest_framework:
        return None
    if not (apps.is_installed('rest_framework') or hasattr(settings, 'REST_FRAMEWORK')):
        return None
    return {
        'version': getattr(rest_framework, 'VERSION', 'N/A'),
    }


def _get_api_service():
    """The external API row: the task worker's last probe, never a request from web."""
    from ..utils.api_status import cached_api_status

    status = cached_api_status()
    if status is None:
        return None
    return _service_status(
        status['state'],
        note=status.get('note', ''),
        note_key=status.get('note_key', ''),
        note_context=status.get('note_context') or {},
        url=status.get('url', ''),
    )


def _get_email_service():
    """Resolve the Email service status for the admin panel.

    Always resolvable, and deliberately not gated on any feature toggle. It used
    to render only while public registration or email 2FA was on — the two
    settings that are themselves locked until email is verified, so the indicator
    was hidden exactly when an operator needed it to set email up.

    Four distinct states, because "not working" is not one condition:
      offline  — enabled and configured, but the config cannot send
      unknown  — configured but never proven by a test send
      degraded — turned off by the operator
      online   — enabled, configured and verified
    """
    from ..system.normalizers import normalize_email_config
    from ..utils import email_features_unlocked, email_switch_on

    status = get_email_service_status()
    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    try:
        config = normalize_email_config(getattr(SystemSettings.load(), 'email_config', {}) or {})
    except Exception:
        config = {}

    transport = config.get('transport') or status.get('transport') or 'direct'
    detail = 'smtp-relay' if transport == 'relay' else (status.get('backend', '') or '')

    if not email_switch_on(config):
        state, note_key = 'degraded', 'service_email_disabled'
    elif not status.get('available'):
        state, note_key = 'offline', 'service_email_unavailable'
    elif not (email_test_holds(config) or email_features_unlocked()):
        state, note_key = 'unknown', 'service_email_unverified'
    else:
        state, note_key = 'online', 'service_email_verified'

    return _service_status(state, detail=detail, note_key=note_key)


def _get_tasks_service():
    """The Tasks row: ``dlux_worker`` heartbeats and queue counts, read from the database."""
    from ..taskrunner.config import runner_config
    from ..taskrunner.queue import live_dlux_workers, queue_summary

    detail = 'dlux_worker'
    try:
        count = live_dlux_workers().count()
        summary = queue_summary()
    except Exception as exc:
        return _service_status(
            'offline',
            detail=detail,
            note=f'Error: {exc}',
            note_key='service_error_detail',
            note_context={'error': str(exc)},
        )
    if not count:
        return _service_status(
            'offline',
            detail=detail,
            note='No dlux_worker has sent a heartbeat in the last {seconds} seconds; queued tasks wait until one runs.',
            note_key='service_task_worker_offline',
            note_context={'seconds': runner_config()['stale_after']},
        )
    failed = summary['failed'] + summary['schedules_failing']
    return _service_status(
        'degraded' if failed else 'online',
        detail=detail,
        note='{count} worker(s) running; {ready} task(s) due, {failed} failed.',
        note_key='service_task_workers_online',
        note_context={'count': count, 'ready': summary['ready'], 'failed': failed},
    )


def _get_system_backup_summary():
    try:
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        SystemRestore = apps.get_model('dlux', 'SystemRestore')
    except LookupError:
        return {
            'backup_count': 0,
            'completed_count': 0,
            'protected_count': 0,
            'latest_backup': None,
            'latest_completed_backup': None,
            'latest_restore': None,
        }

    backups = SystemBackup.objects.all()
    completed = backups.filter(status=SystemBackup.STATUS_COMPLETED)
    return {
        'backup_count': backups.count(),
        'completed_count': completed.count(),
        'protected_count': completed.filter(passphrase_required=True).count(),
        'latest_backup': backups.order_by('-created_at').first(),
        'latest_completed_backup': completed.order_by('-completed_at', '-created_at').first(),
        'latest_restore': SystemRestore.objects.order_by('-created_at').first(),
    }




# Dashboard View removed as per UX enhancements
# @login_required
# def dashboard(request):
#     ...

# System Options — Displays accessibility settings and live runtime health
@login_required
def options_view(request):
    """
    View for system options, accessibility settings, and live system info.
    """
    strings = get_strings(get_current_language_code(request))
    show_system_diagnostics = bool(request.user.is_superuser or is_global_staff(request.user))

    diagnostic_context = {}

    if show_system_diagnostics:
        system_config = get_system_config()
        db_service = _localize_service_status(_get_database_service(), strings)
        cache_service = _localize_service_status(_get_cache_service(), strings)
        api_service = _localize_service_status(_get_api_service(), strings)
        tasks_service = _localize_service_status(_get_tasks_service(), strings)
        email_service = _localize_service_status(_get_email_service(), strings)
        drf_service = _get_drf_service()
        os_info = f"{platform.system()} {platform.release()}"
        python_version = sys.version.split()[0]
        django_version = django.get_version()
        decrypter_version = os.getenv('DECRYPTER_VERSION', '').strip()
        # The Composer that deployed this stack. `COMPOSER_VERSION` is injected
        # into every service by the Composer run that created it, so it is gone
        # from web the moment anything else recreates that container — which is
        # why this row kept vanishing. The agent publishes the same value, and
        # the agent IS recreated by a deploy, so its copy outlives web's.
        #
        # The agent's own version is a different fact and lives on the
        # deployment rows in Updates and maintenance, not here.
        composer_version = os.getenv('COMPOSER_VERSION', '').strip()
        if not composer_version:
            try:
                from ..updater import control_link as _control_link
                from ..updater.service import runtime_store as _runtime_store
                _agent_status = _control_link.read_agent_status(_runtime_store()) or {}
                composer_version = str(_agent_status.get('deployer_version') or '').strip()
            except Exception:
                composer_version = ''

        try:
            if psutil is None:
                raise RuntimeError("psutil is not installed")
            mem = psutil.virtual_memory()
            ram_total_gb = mem.total / (1024 ** 3)
            ram_used_gb = mem.used / (1024 ** 3)
            ram_percent = mem.percent

            disk = psutil.disk_usage('/')
            disk_total_gb = disk.total / (1024 ** 3)
            disk_used_gb = disk.used / (1024 ** 3)
            disk_percent = disk.percent
        except Exception:
            ram_total_gb = ram_used_gb = ram_percent = 0
            disk_total_gb = disk_used_gb = disk_percent = 0

        diagnostic_context = {
            'os_info': os_info,
            'python_version': python_version,
            'django_version': django_version,
            'decrypter_version': decrypter_version,
            'composer_version': composer_version,
            'drf_service': drf_service,
            'api_service': api_service,
            'db_service': db_service,
            'cache_service': cache_service,
            'tasks_service': tasks_service,
            'email_service': email_service,
            'version': __version__,
            'ram_total': f"{ram_total_gb:.1f}",
            'ram_used': f"{ram_used_gb:.1f}",
            'ram_percent': ram_percent,
            'disk_total': f"{disk_total_gb:.1f}",
            'disk_used': f"{disk_used_gb:.1f}",
            'disk_percent': disk_percent,
        }

    server_time = timezone.localtime(timezone.now())
    context = {
        'show_system_diagnostics': show_system_diagnostics,
        'current_time': server_time,
        'server_time_backend_display': server_time.strftime('%Y-%m-%d %H:%M:%S'),
        'setup_steps': setup_step_cards(get_strings(get_current_language_code(request))),
    }
    # Permission-filtered landing-page options (when the admin allows per-user landing pages).
    profile_config = get_system_config().get('profile_config') or {}
    if profile_config.get('allow_user_home_url'):
        from dlux.discovery import build_user_home_url_options
        from dlux.utils import resolve_assigned_home_url
        context['user_home_url_options'] = build_user_home_url_options(
            request.user, lang_code=get_current_language_code(request),
        )
        assigned = resolve_assigned_home_url(request.user)
        context['assigned_home_url_option'] = next(
            (o for o in context['user_home_url_options'] if o['value'] == assigned), None,
        )
    if request.user.is_superuser:
        context['system_backup_summary'] = _get_system_backup_summary()
    if show_system_diagnostics:
        from dlux.updater.service import get_ui_state

        context['dlux_update_state'] = get_ui_state()
        context['can_manage_dlux_updates'] = bool(
            request.user.is_superuser and context['dlux_update_state']['enabled']
        )
    # App-contributed Options cards (registry-driven, permission-filtered and
    # sandbox-rendered — a failing card is dropped, never blanks the page).
    from dlux.options import get_visible_app_settings, get_visible_app_settings_tiles, render_cards
    context['dlux_option_cards'] = render_cards(request)
    context['dlux_app_settings'] = get_visible_app_settings(request)
    context['dlux_app_settings_tiles'] = get_visible_app_settings_tiles(request)

    context.update(diagnostic_context)
    return render(request, 'dlux/system/options.html', context)


@login_required
@require_http_methods(["GET", "POST"])
def app_settings_modal_view(request, namespace):
    """Render/save one app-registered project settings form.

    This intentionally stays outside ``SystemSettingsForm``. It is superuser-only
    and writes only the app-owned ``extra_config['app'][namespace]`` value.
    """
    if not request.user.is_superuser:
        raise PermissionDenied

    from dlux.options import (
        AppSystemConfigError,
        build_app_settings_form,
        get_app_settings_form_value,
        get_visible_app_setting,
        write_app_system_config,
    )

    definition = get_visible_app_setting(request, namespace)
    if definition is None:
        raise Http404

    if request.method == 'POST':
        form = build_app_settings_form(definition, request, data=request.POST)
        if form.is_valid():
            try:
                value = get_app_settings_form_value(definition, form)
                stored_value = write_app_system_config(definition['namespace'], value, request=request)
            except AppSystemConfigError as exc:
                form.add_error(None, exc.message)
            else:
                return JsonResponse({
                    'success': True,
                    'namespace': definition['namespace'],
                    'value': stored_value,
                    # App-settings tiles have no records table to reopen; without
                    # this the dynamic-modal JS re-loads the form into the modal on
                    # success (it "hides" then pops back up). refresh_parent tells it
                    # to close and reload the Options page so the saved value shows.
                    'refresh_parent': True,
                })
    else:
        form = build_app_settings_form(definition, request)

    strings = get_strings(get_current_language_code(request))
    html = render_to_string(
        'dlux/system/app_settings_form.html',
        {
            'form': form,
            'app_setting': definition,
            'DLUX_STRINGS': strings,
        },
        request=request,
    )
    return JsonResponse({'html': html})


@login_required
@require_http_methods(["GET", "POST"])
def app_settings_group_modal_view(request, group_id):
    """Render/save every section of one grouped app settings tile.

    Each section is its settings' own form with its field names prefixed, so
    they post together. All of them validate before anything is saved, and the
    values land in one write of the settings row (``write_app_system_configs``)
    rather than one load-and-save per section.
    """
    if not request.user.is_superuser:
        raise PermissionDenied

    from dlux.options import (
        AppSystemConfigError,
        app_settings_form_prefix,
        build_app_settings_form,
        get_app_settings_form_value,
        get_visible_app_settings_group,
        write_app_system_configs,
    )

    group = get_visible_app_settings_group(request, group_id)
    if group is None:
        raise Http404

    data = request.POST if request.method == 'POST' else None
    sections = [
        {
            'definition': definition,
            'form': build_app_settings_form(
                definition, request, data=data, prefix=app_settings_form_prefix(definition['namespace']),
            ),
        }
        for definition in group['sections']
    ]
    error = None
    if request.method == 'POST':
        # Every section validates, not just up to the first failure, so the
        # modal shows all of its errors at once.
        if all([section['form'].is_valid() for section in sections]):
            try:
                values = {
                    section['definition']['namespace']: get_app_settings_form_value(
                        section['definition'], section['form'],
                    )
                    for section in sections
                }
                stored = write_app_system_configs(values, request=request)
            except AppSystemConfigError as exc:
                error = exc.message
            else:
                return JsonResponse({
                    'success': True,
                    'group': group['id'],
                    'values': stored,
                    'refresh_parent': True,
                })

    strings = get_strings(get_current_language_code(request))
    html = render_to_string(
        'dlux/system/app_settings_group_form.html',
        {
            'group': group,
            'sections': sections,
            'error': error,
            'unsaved_guard': all(
                getattr(section['form'], 'dlux_unsaved_guard', True) is not False for section in sections
            ),
            'DLUX_STRINGS': strings,
        },
        request=request,
    )
    return JsonResponse({'html': html})


@login_required
@require_POST
def email_health_check_view(request):
    """On-demand Email posture re-read (superuser / global-staff only).

    Cheap and side-effect free: it re-reads configuration and verification state
    and sends nothing. Proving delivery is the test-send button's job.
    """
    if not (request.user.is_superuser or is_global_staff(request.user)):
        raise PermissionDenied

    strings = get_strings(get_current_language_code(request))
    service = _localize_service_status(_get_email_service(), strings)
    return JsonResponse({
        'state': service['state'],
        'label': service['label'],
        'detail': service['detail'],
        'note': service['note'],
        'badge_class': service['badge_class'],
    })


@login_required
@require_POST
def task_worker_health_view(request):
    """Re-read the Tasks row on demand (superuser / global-staff only).

    One database read of the worker heartbeats and queue counts; returns the
    localized status for the JS to paint the Tasks badge.
    """
    if not (request.user.is_superuser or is_global_staff(request.user)):
        raise PermissionDenied

    strings = get_strings(get_current_language_code(request))
    service = _localize_service_status(_get_tasks_service(), strings)
    return JsonResponse({
        'status': 'ok',
        'service': {
            'state': service['state'],
            'label': service['label'],
            'badge_class': service['badge_class'],
            'detail': service['detail'],
            'note': service['note'],
        },
    })


@login_required
@require_POST
def force_password_change_all_view(request):
    """
    Superuser-only admin-panel command that reuses the existing forced password
    change marker used by the create-user form.
    """
    strings = get_strings(get_current_language_code(request))
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest'

    if not request.user.is_superuser:
        message = strings.get('permission_denied', 'Permission denied.')
        if is_ajax:
            return JsonResponse({'status': 'error', 'message': message}, status=403)
        raise PermissionDenied

    if failure_response := require_current_password(request, redirect_name='options_view', allow_recent=True):
        return failure_response

    from ..admin_actions.force_password_change import force_password_change_for_all_non_superusers

    updated_count, total_count = force_password_change_for_all_non_superusers()
    message_template = strings.get(
        'force_pass_change_all_success',
        'Password change is required for {total} non-superuser account(s); {count} newly marked.',
    )
    try:
        message = message_template.format(count=updated_count, total=total_count)
    except Exception:
        message = message_template

    try:
        from dlux.utils import log_audit_event
        log_audit_event(
            request,
            'force_password_change_all',
            'PASSWORD_RESET',
            instance=request.user,
            model_name='user',
            details={'updated_count': updated_count, 'total_count': total_count},
        )
    except Exception:
        logger.debug("Failed to write bulk force-password-change audit event.", exc_info=True)

    notify.success(
        message,
        request=request,
        action='force_password_change_all',
        category='security',
        metadata={
            'message_key': 'force_pass_change_all_success',
            'updated_count': updated_count,
            'total_count': total_count,
        },
    )

    return JsonResponse({
        'status': 'success',
        'success': True,
        'message': message,
        'updated_count': updated_count,
        'total_count': total_count,
    })


@login_required
@require_POST
def data_reset_preview_view(request):
    """Superuser-only listing of the models a data reset can clear (row counts,
    scoped/soft-delete flag, media presence). The run asks for the password."""
    strings = get_strings(get_current_language_code(request))
    if not request.user.is_superuser:
        return JsonResponse({'status': 'error', 'message': strings.get('permission_denied', 'Permission denied.')}, status=403)
    from ..admin_actions.data_reset import build_reset_catalog
    return JsonResponse({'status': 'success', 'models': build_reset_catalog(request.user, strings)})


def _permanent_confirmed(request, strings):
    """The typed acknowledgement permanent mode requires on top of the password.

    Either the localized word or the English default is accepted: an operator
    reading an Arabic UI types the Arabic word, and a script or a second-language
    session is not locked out by a translation.
    """
    from ..admin_actions.data_reset import DATA_RESET_CONFIRM_WORD

    typed = str(request.POST.get('confirm_permanent') or '').strip().casefold()
    if not typed:
        return False
    expected = {
        str(strings.get('data_reset_confirm_word') or '').strip().casefold(),
        DATA_RESET_CONFIRM_WORD.casefold(),
    }
    return typed in {word for word in expected if word}


@login_required
@require_POST
def data_reset_execute_view(request):
    """Superuser-only: current-password-gated execution of a data reset on the
    selected models.

    Soft mode (the default) soft-deletes scoped models and hard-deletes the rest.
    Permanent mode hard-deletes everything selected and empties those models'
    recycle bins, so it additionally requires the typed confirmation word — the
    password proves who is asking, this proves they know it cannot be undone.
    """
    strings = get_strings(get_current_language_code(request))
    if not request.user.is_superuser:
        return JsonResponse({'status': 'error', 'message': strings.get('permission_denied', 'Permission denied.')}, status=403)
    if failure := require_current_password(request, redirect_name='options_view'):
        return failure

    from ..admin_actions.data_reset import RESET_MODE_PERMANENT, normalize_mode
    selected = request.POST.getlist('models')
    if not selected:
        return JsonResponse({'status': 'error', 'message': strings.get('data_reset_no_models', 'Select at least one model to reset.')}, status=400)
    delete_media = str(request.POST.get('delete_media') or '').strip().lower() in {'1', 'true', 'yes', 'on'}
    mode = normalize_mode(request.POST.get('mode'))
    if mode == RESET_MODE_PERMANENT and not _permanent_confirmed(request, strings):
        return JsonResponse({'status': 'error', 'message': strings.get(
            'data_reset_confirm_required',
            'Type the confirmation word to permanently delete this data.',
        )}, status=400)

    from ..background_jobs import KIND_DATA_RESET, request_context, start_job, start_payload

    # Its cost grows with rows times signal handlers, so the worker runs it when one is alive.
    job = start_job(KIND_DATA_RESET, request.user, {
        'models': selected, 'delete_media': delete_media, 'mode': mode, **request_context(request),
    })
    if job is not None:
        return JsonResponse({'status': 'queued', 'job': start_payload(job)}, status=202)

    from ..admin_actions.data_reset import run_data_reset

    return JsonResponse(run_data_reset(
        request.user, selected, delete_media=delete_media, mode=mode,
        request=request, language=get_current_language_code(request),
    ))


def _debug_bool_param(request, name, default=None):
    raw_value = request.GET.get(name)
    if raw_value is None:
        return default
    return str(raw_value).strip().lower() in {'1', 'true', 'yes', 'on'}


@login_required
def debug_notifications_view(request):
    """DEBUG-only internal route for visually testing Dlux notifications."""
    if not settings.DEBUG:
        raise Http404
    if not (request.user.is_superuser or is_global_staff(request.user)):
        raise PermissionDenied

    samples = {
        'success': ('success', 'Dlux notification success test.'),
        'info': ('info', 'Dlux notification info test.'),
        'warning': ('warning', 'Dlux notification warning test.'),
        'error': ('error', 'Dlux notification error test.'),
    }
    requested_level = str(request.GET.get('level') or 'all').strip().lower()
    selected = samples.items() if requested_level == 'all' else [(requested_level, samples.get(requested_level, samples['info']))]
    flash = _debug_bool_param(request, 'flash', None)
    persist = _debug_bool_param(request, 'persist', None)
    email = _debug_bool_param(request, 'email', False)

    try:
        target_url = request.build_absolute_uri(request.GET.get('target') or _configured_home_url())
    except Exception:
        target_url = request.GET.get('target') or DEFAULT_HOME_URL

    for name, (level, text) in selected:
        notify(
            text,
            level=level,
            request=request,
            action=f'debug_notification_{name}',
            category='debug',
            target_url=target_url,
            flash=flash,
            persist=persist,
            email=email,
            to='actor',
            metadata={
                'debug': True,
                'route': 'debug_notifications',
                'nonce': uuid.uuid4().hex,
            },
        )

    next_url = str(request.GET.get('next') or request.META.get('HTTP_REFERER') or '').strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect('options_view')


def _setup_wizard(request, instance, strings, held=None, *, bound=False):
    """The wizard's form and its project sections, drawn from ``instance`` and the held settings file."""
    if held is not None:
        apply_system_settings_import(instance, held.settings, mark_configured=False, commit=False)
    sections = _setup_project_sections(request, data=request.POST if bound else None, extra_config=instance.extra_config)
    project_step = None
    if sections:
        def project_step():
            return _render_project_setup_step(request, sections, strings, SETUP_STEP_COUNT)

    form = import_string('dlux.forms.SystemSettingsForm')(
        *((request.POST, request.FILES) if bound else ()),
        instance=instance,
        request=request,
        user=request.user,
        mode='setup',
        setup_extra_step=project_step,
        imported=held,
    )
    return form, sections


def _setup_wizard_is_valid(form, sections):
    form_valid = form.is_valid()
    # Every section validates, not just up to the first failure, so the
    # step shows all of its errors at once.
    sections_valid = all([section['form'].is_valid() for section in sections])
    return form_valid and sections_valid and _merge_project_sections(form.instance, sections)


def _draw_setup_wizard(request, form, sections, strings):
    setup_steps = setup_step_cards(strings)
    if sections:
        setup_steps.append(_project_setup_step_card(strings, SETUP_STEP_COUNT))
    return render(request, 'dlux/setup/main.html', {
        'form': form,
        'page_title': 'System Setup',
        'hide_sidebar_toggle': True,
        'setup_steps': setup_steps,
    })


@login_required
def system_setup_view(request):
    """Dedicated first-launch setup page for superusers."""
    if not request.user.is_superuser:
        raise PermissionDenied

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    instance = SystemSettings.load()
    if getattr(instance, 'is_configured', False):
        request.session.pop(SETUP_IMPORT_KEY, None)
        return redirect('options_view')

    if request.method != 'POST':
        strings = get_strings()
        try:
            bootstrap_status, _, _ = bootstrap_system_settings_config_json()
        except ValueError as exc:
            logger.warning("Ignoring invalid first-launch config.json: %s", exc)
            notify.warning(
                strings.get(
                    'system_setup_config_auto_invalid',
                    'config.json could not be loaded; continue with manual setup.',
                ),
                request=request,
                action='system_setup_import_invalid',
                category='system',
            )
        else:
            if bootstrap_status == SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_APPLIED:
                notify.success(
                    strings.get('system_setup_config_auto_loaded', 'System setup loaded from config.json.'),
                    request=request,
                    action='system_setup_import_loaded',
                    category='system',
                )
            if bootstrap_status in (SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_APPLIED, SYSTEM_SETTINGS_CONFIG_BOOTSTRAP_CONFIGURED):
                request.session.pop(SETUP_IMPORT_KEY, None)
                return redirect(_configured_home_url())

    config = get_system_config()
    setup_languages = normalize_language_catalog(config.get('languages', {}))
    selected_setup_language = str(request.session.get('dlux_initial_setup_language') or '').strip().lower()
    if selected_setup_language not in setup_languages:
        selected_setup_language = ''

    if not selected_setup_language:
        if request.method == 'POST' and 'setup_language' in request.POST:
            candidate = str(request.POST.get('setup_language') or '').strip().lower().replace('_', '-')
            if candidate in setup_languages:
                request.session['dlux_initial_setup_language'] = candidate
                request.session['lang'] = candidate
                request.session['django_language'] = candidate
                request.session.pop('dlux_force_language_preview', None)
                return redirect('system_setup')

        context = {
            'page_title': 'System Setup',
            'setup_languages': setup_languages,
            'hide_sidebar_toggle': True,
        }
        return render(request, 'dlux/setup/language.html', context)

    strings = get_strings(get_current_language_code(request))
    if request.method == 'POST' and (
        request.FILES.get('settings_import_file') or 'settings_import_discard' in request.POST
    ):
        return _setup_import_response(request, instance, strings)
    held = _held_setup_import(request)
    shown_import = request.POST.get('settings_import_id', '')
    if request.method == 'POST' and shown_import != (held.id if held else ''):
        if shown_import:
            notify.warning(
                strings.get(
                    'system_setup_import_changed',
                    'The settings file was replaced or removed in another tab. Check the settings, then finish again.',
                ),
                request=request, action='system_setup_import_invalid', category='system',
            )
            return redirect('system_setup')
        # The page was drawn before a file was chosen elsewhere, so it holds none of it.
        held = None

    try:
        form, project_sections = _setup_wizard(request, instance, strings, held, bound=request.method == 'POST')
        page = None
        if request.method != 'POST' or not _setup_wizard_is_valid(form, project_sections):
            page = _draw_setup_wizard(request, form, project_sections, strings)
    except Exception:
        if held is None:
            raise
        logger.exception('The setup wizard could not be drawn from the settings file, so the file was dropped.')
        request.session.pop(SETUP_IMPORT_KEY, None)
        notify.error(
            strings.get('system_setup_import_unusable', 'The settings file could not be used and was removed. Setup goes on without it.'),
            request=request, action='system_setup_import_invalid', category='system',
        )
        return redirect('system_setup')
    if page is not None:
        return page

    form.save()
    resolved_language = form.cleaned_data.get('default_language') or selected_setup_language
    saved_languages = normalize_language_catalog(form.cleaned_data.get('languages') or setup_languages)
    if resolved_language in saved_languages:
        request.session['lang'] = resolved_language
        request.session['django_language'] = resolved_language
    request.session.pop('dlux_initial_setup_language', None)
    request.session.pop('dlux_force_language_preview', None)
    request.session.pop(SETUP_IMPORT_KEY, None)
    return redirect(_configured_home_url())


@login_required
def export_system_settings_view(request):
    """Download the DB-backed Dlux setup settings as a portable JSON file."""
    if not request.user.is_superuser:
        raise PermissionDenied

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    instance = SystemSettings.load()
    payload = export_system_settings_payload(instance)
    content = json.dumps(payload, ensure_ascii=False, indent=2)
    response = HttpResponse(content, content_type='application/json; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{_system_settings_export_filename(instance)}"'
    return response


@login_required
@require_POST
def email_config_apply_view(request):
    """Persist just the Email step so a test send can run without leaving it.

    The test button deliberately sends with the *stored* configuration: the SMTP
    relay is a separate container that reads config from the database, so testing
    against unsaved form values would exercise something the relay cannot see.
    Rather than make the test lie, this saves the email group in place — the admin
    edits, applies, and tests in one pass instead of saving the modal, reopening it
    and navigating back to the step.

    Only ``email_config`` is written. The form is bound in single-step mode for the
    Email step, so every other step's values pass through its preservation cleaners
    untouched, and the same packing/normalizing path runs as a full save.
    """
    if not request.user.is_superuser:
        raise PermissionDenied

    strings = get_strings(get_current_language_code(request))
    SystemSettingsForm = import_string('dlux.forms.SystemSettingsForm')
    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    # Locked, so that the row it was checked against is the row it writes.
    with transaction.atomic():
        instance, _ = SystemSettings.objects.select_for_update().get_or_create(pk=1)
        form = SystemSettingsForm(data=request.POST, instance=instance, request=request, step=SETUP_STEP_EMAIL)
        if not form.is_valid():
            if form.password_refusal:
                return password_question(form.password_refusal)
            errors = []
            for field, field_errors in form.errors.items():
                label = form.fields[field].label if field in form.fields else None
                errors.extend(f"{label}: {error}" if label else str(error) for error in field_errors)
            return JsonResponse(
                {
                    'ok': False,
                    'message': '; '.join(errors)
                    or strings.get('email_apply_failed', 'Could not apply the email settings.'),
                },
                status=400,
            )

        config = (form.cleaned_data or {}).get('email_config')
        if not isinstance(config, dict):
            return JsonResponse(
                {'ok': False, 'message': strings.get('email_apply_failed', 'Could not apply the email settings.')},
                status=400,
            )

        instance.email_config = config
        instance.save(update_fields=['email_config'])

    ActivityLog = apps.get_model('dlux', 'ActivityLog')
    ActivityLog.safe_log(user=request.user, action='UPDATE', model_name='Dlux Email Settings')

    status = get_email_service_status()
    return JsonResponse({
        'ok': True,
        'message': strings.get('email_apply_saved', 'Email settings applied. You can send a test now.'),
        'verified': email_test_holds(config),
        'password_configured': bool(config.get('password_configured')),
        'service_reason': status.get('reason', ''),
        'available': bool(status.get('available')),
    })


@login_required
@require_POST
def signin_secret_remove_view(request, provider):
    """Remove the stored Google secret or Apple key at once: the second click of its field's trash button.

    The same people as the settings step (superusers). Nothing else in the step
    changes, and the secret's value is never sent back.
    """
    from dlux.auth.social import provider_configured
    from dlux.forms.signin import SECRET_FIELDS, field_help
    from dlux.system.signin import PROVIDERS, SECRET_KEYS, normalize_signin_config, with_environment
    from dlux.utils.activity_log import log_user_action
    from dlux.utils.common import SENSITIVE_ACTIVITY_MASK

    if not request.user.is_superuser:
        raise PermissionDenied
    if provider not in PROVIDERS:
        raise Http404

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    instance = SystemSettings.load()
    extra = dict(instance.extra_config or {})
    config = normalize_signin_config(extra.get('signin'))
    name = SECRET_FIELDS[provider]
    if config[provider][SECRET_KEYS[provider]]:
        config[provider][SECRET_KEYS[provider]] = ''
        extra['signin'] = normalize_signin_config(config)
        instance.extra_config = extra
        if refusal := settings_password_refusal(request, instance):
            return password_question(refusal)
        # Logged once below, by the field's name only.
        instance.skip_signal_logging = True
        instance.save(update_fields=['extra_config'])
        log_user_action(request, 'UPDATE', instance=instance,
                        details={name: {'old': SENSITIVE_ACTIVITY_MASK, 'new': ''}})

    strings = get_strings(get_current_language_code(request))
    hidden = config[provider]['enabled'] and not provider_configured(provider, with_environment(config))
    return JsonResponse({
        'ok': True,
        'message': strings.get('signin_secret_removed_hidden', 'The saved secret is removed. The sign-in button stays hidden until a new secret is entered.')
        if hidden else strings.get('signin_secret_removed', 'The saved secret is removed.'),
        'help': field_help(name, config, strings),
    })


def _record_email_verification(verified):
    """Persist the outcome of a test send onto email_config.

    The test result is what unlocks the mail-dependent settings, so it is stored
    against a fingerprint of the exact connection it was run over; editing any
    connection field later re-arms verification automatically (see
    normalize_email_config). Returns the resulting verified flag.
    """
    from ..system.normalizers import email_config_fingerprint, normalize_email_config

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    instance = SystemSettings.load()
    config = normalize_email_config(getattr(instance, 'email_config', {}) or {})
    if verified:
        config['verified'] = True
        config['verified_at'] = timezone.now().isoformat()
        config['verified_fingerprint'] = email_config_fingerprint(config)
        config['verified_environment'] = email_environment_digest(config)
    else:
        _forget_snapshot_verification(email_config_fingerprint(config))
        config.update(EMAIL_CONFIG_NO_RESULT)
    instance.email_config = config
    instance.save(update_fields=['email_config'])
    return bool(config['verified'])


def _forget_snapshot_verification(fingerprint):
    """A failed test also counts for the imports that could still be taken back:
    by then the row may hold another connection and no longer know about it."""
    Snapshot = apps.get_model('dlux', 'SystemSettingsSnapshot')
    held = Snapshot.objects.filter(
        reverted_at__isnull=True, payload__settings__email_config__verified_fingerprint=fingerprint,
    )
    for snapshot in held:
        snapshot.payload['settings']['email_config'].update(EMAIL_CONFIG_NO_RESULT)
        snapshot.save(update_fields=['payload'])


def _email_test_answer(ok, message, status=200, **extra):
    """Record a test send's outcome and answer with the service status it left,
    which the step's status line shows."""
    _record_email_verification(ok)
    return JsonResponse(
        {
            'ok': ok,
            'verified': ok,
            'message': message,
            'service_reason': get_email_service_status().get('reason', ''),
            **extra,
        },
        status=status,
    )


@require_POST
def email_send_test_view(request):
    """Send a one-off test email using the saved Dlux email configuration."""
    if not request.user.is_superuser:
        raise PermissionDenied

    strings = get_strings(get_current_language_code(request))
    recipient = str(request.POST.get('recipient') or '').strip()
    try:
        validate_email(recipient)
    except ValidationError:
        return JsonResponse(
            {'ok': False, 'message': strings.get('email_test_invalid_recipient', 'Enter a valid recipient email address.')},
            status=400,
        )

    status = get_email_service_status()
    if not status.get('available'):
        return JsonResponse(
            {'ok': False, 'message': strings.get('email_test_not_configured', 'Email delivery is not configured yet. Save a working configuration first.')},
            status=409,
        )

    # A stored secret that this process cannot decrypt is indistinguishable from
    # "no password" once decryption falls back to '' — the send then fails deep in
    # SMTP (or, with relay transport, in a sidecar whose log nobody is watching)
    # with an error that names neither the key nor the password. Say so up front.
    from ..system.normalizers import normalize_email_config
    from ..utils import EMAIL_SECRET_UNDECRYPTABLE, email_secret_state

    SystemSettings = apps.get_model('dlux', 'SystemSettings')
    stored = normalize_email_config(getattr(SystemSettings.load(), 'email_config', {}) or {})
    if stored.get('secret_storage') == 'encrypted_db':
        if email_secret_state(stored.get('encrypted_password')) == EMAIL_SECRET_UNDECRYPTABLE:
            return _email_test_answer(
                False,
                strings.get(
                    'email_test_secret_undecryptable',
                    'The stored SMTP password cannot be decrypted with this deployment\'s keys. '
                    'It was saved under a different key (DLUX_KEY or DJANGO_SECRET_KEY changed, or a '
                    'container started without it). Re-enter the password to store it again.',
                ),
                status=409,
            )

    subject = strings.get('email_test_subject', 'DjangoLux test email')
    body = strings.get('email_test_body', 'This is a test email confirming your DjangoLux email configuration works.')
    try:
        sent = send_dlux_mail(subject, body, [recipient], fail_silently=False, alert_on_failure=False)
    except Exception as exc:  # noqa: BLE001 — surface any backend/SMTP error to the operator
        from ..utils import describe_mail_failure

        try:
            failure = describe_mail_failure(exc, strings, email_config=stored)
        except Exception:  # noqa: BLE001 — the description must never hide the failure
            failure = {
                'hop': '', 'step': '', 'reason': '',
                'message': strings.get('email_test_failed', 'Sending failed. Check the SMTP host, credentials, and from address.'),
            }
        logger.warning(
            "Dlux test email to %s failed at %s/%s (%s): %s",
            recipient, failure['hop'], failure['step'], failure['reason'], exc,
        )
        return _email_test_answer(
            False, failure['message'], status=502,
            hop=failure['hop'], step=failure['step'], reason=failure['reason'],
        )

    if not sent:
        return _email_test_answer(
            False,
            strings.get('email_test_failed', 'Sending failed. Check the SMTP host, credentials, and from address.'),
            status=502,
        )
    return _email_test_answer(True, strings.get('email_test_sent', 'Test email sent. Check the recipient inbox.'))
