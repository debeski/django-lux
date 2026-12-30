"""dlux.utils.download_names — what a backup, a report or an export of the whole site is called.

``download_name('backup', extension='dlb')`` is ``dlux-harbour-office-backup-2026-12-29-1430.dlb``:
the project, what the file is and the minute it was made. Nothing reads these names back.
The files of records have rules of their own (``file_names``).
"""
import os
from pathlib import Path
from urllib.parse import urlsplit

from django.apps import apps
from django.conf import settings
from django.utils import timezone
from django.utils.text import slugify

from .config import normalize_system_names

_LONGEST_PROJECT = 60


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


def _site_host():
    """The host name in the site's own address (``BASE_URL``). An IP address or ``localhost`` tells no site apart."""
    address = getattr(settings, 'DLUX_BASE_URL', '') or os.environ.get('BASE_URL', '')
    try:
        host = (urlsplit(str(address).strip()).hostname or '').removeprefix('www.')
    except ValueError:
        return ''
    names_a_site = host.isascii() and ':' not in host and not host.rpartition('.')[2].isdigit()
    return host.replace('.', '-') if names_a_site and host != 'localhost' else ''


def _resolve_project_export_slug(system_settings=None):
    """Resolve a stable, human-readable slug of the project for a file name.

    Priority: project directory name (BASE_DIR, when not a generic work-dir name) → the
    configured English system name → the site's host name → the literal ``project``. The
    first one that produces a non-empty slug wins.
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

    candidates += [_system_settings_english_name(system_settings), _site_host()]

    for candidate in candidates:
        slug = slugify(candidate or '').strip('-_')
        if slug:
            return slug
    return 'project'


def download_name(*what, extension, when=None, system_settings=None):
    """The name of a download: ``what`` it is, made at ``when`` (now), in the site's time zone."""
    project = _resolve_project_export_slug(system_settings)[:_LONGEST_PROJECT].rstrip('-_')
    made = timezone.localtime(when or timezone.now(), timezone.get_default_timezone())
    parts = ('dlux', project, *(slugify(str(part)) for part in what), made.strftime('%Y-%m-%d-%H%M'))
    return f"{'-'.join(part for part in parts if part)}.{extension}"
