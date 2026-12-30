import hashlib
import io
import logging
import secrets

from django.apps import apps
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.template import RequestContext
from django.template.loader import get_template, render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from ..backup import (
    ENCRYPTION_MODES,
    backup_retry_policy,
    cancel_system_backup,
    chain_members_after,
    delete_backup_files,
    incremental_backup_row,
    open_chain_head,
    dispatch_system_backup,
    dispatch_system_restore,
    read_dlb_metadata,
    get_system_backup_storage_prefix,
    reap_stalled_system_backups,
    resume_system_backup,
    run_system_backup,
    run_system_restore,
)
from ..backup._shared import BackupStorageFull, store_artifact
from ..backup.chain import eligible_chain_heads
from ..backup.errors import BackupError
from ..backup.keys import describe_secrets, missing_container_key, missing_secrets_key
from ..backup.restore import check_restore_keys, other_active_restore
from ..utils.backup_progress import format_duration, missing_files_message, read_restore_progress
from ..utils.download_names import download_name
from ..files.serving import serve_stored
from ..guards import require_current_password
from ..notifications import notify
from ..translations import get_strings
from ..utils import get_system_config

logger = logging.getLogger('dlux')

DLB_UPLOAD_MAX_MB_DEFAULT = 512


def _dlb_upload_max_mb():
    """Largest .dlb the upload form accepts, in MB (``DLUX_DLB_UPLOAD_MAX_MB``).

    The reverse proxy body limit (``CADDY_MAX_SIZE`` / ``NGINX_MAX_SIZE``) applies
    first, so raising this alone is not enough.
    """
    try:
        return max(int(getattr(settings, 'DLUX_DLB_UPLOAD_MAX_MB', DLB_UPLOAD_MAX_MB_DEFAULT)), 1)
    except (TypeError, ValueError):
        return DLB_UPLOAD_MAX_MB_DEFAULT


def _require_superuser(request):
    user = getattr(request, 'user', None)
    if not user or not getattr(user, 'is_superuser', False):
        raise PermissionDenied


def _system_backup_model():
    return apps.get_model('dlux', 'SystemBackup')


def _system_restore_model():
    return apps.get_model('dlux', 'SystemRestore')


def _system_backup_table(request, *, reap=True):
    """The paginated backup history, after retiring any run whose worker is gone.

    The reap runs on the read path on purpose: this page (and its poller) is
    where an operator watches a backup, so it is also where a run that died
    without a trace has to stop pretending it is still alive. The poller passes
    the page's own query string, so it re-renders the page the operator is on.
    """
    from .backup_tables import SystemBackupTable

    if reap:
        try:
            # allow_inline=False: a retry from here must go to a worker. Building
            # a snapshot inside a status poll would hang the request for as long
            # as the backup takes.
            reap_stalled_system_backups(allow_inline=False)
        except Exception:
            logger.warning('Could not reap stalled system backups', exc_info=True)
    return SystemBackupTable(_system_backup_model().objects.all(), request=request, prefix='backups-')


def _system_restore_table(request):
    from .backup_tables import SystemRestoreTable

    return SystemRestoreTable(_system_restore_model().objects.all(), request=request, prefix='restores-')


def _table_html(request, table):
    """The table as ``{% render_table %}`` draws it on the page, for a poller to swap in.

    Not ``table.as_html(request)``: django-tables2 renders that from a bare dict,
    so no context processor runs and template columns get an empty context. The
    fragment then lost ``DLUX_STRINGS`` (English labels in any language, and a 500
    on an empty table, whose empty state reads it as a filter argument).
    """
    context = RequestContext(request, {'table': table})
    table.context = context
    try:
        table.before_render(request)
        return get_template(table.template_name).template.render(context)
    finally:
        del table.context


def _page_rows(table):
    """The records on the table's current page (what the revision and items cover)."""
    page = getattr(table, 'page', None)
    if page is None:
        return []
    # django-tables2 pages hold BoundRows; the revision and items read the records.
    return [getattr(row, 'record', row) for row in page.object_list]


def _stall_seconds(backup):
    """How long a still-active run has gone without reporting anything."""
    if not backup.is_active:
        return 0
    return backup.seconds_since_signal()


def _system_backup_revision(backups):
    """Return a stable marker for fields rendered in the live backup table."""
    rendered_state = '\x1f'.join(
        ':'.join((
            backup.token,
            backup.status,
            str(backup.file_size),
            str(backup.row_count),
            str(backup.file_count),
            str(backup.missing_file_count),
            str(backup.progress_percent),
            backup.progress_message or '',
            '1' if backup.passphrase_required else '0',
            backup.error or '',
            str(backup.attempt_count),
            backup.stage or '',
            # Bucketed so a live run refreshes its "no progress for Nm" warning
            # without the revision churning on every single poll.
            str(_stall_seconds(backup) // 30),
            backup.next_attempt_at.isoformat() if backup.next_attempt_at else '',
            str((backup.eta_seconds() or 0) // 30),
        ))
        for backup in backups
    )
    return hashlib.sha256(rendered_state.encode('utf-8')).hexdigest()


def _active_backup():
    SystemBackup = _system_backup_model()
    return SystemBackup.objects.filter(
        status__in=(SystemBackup.STATUS_PENDING, SystemBackup.STATUS_RUNNING),
    ).order_by('created_at').first()


def _backup_estimates():
    """Typical duration per scope, from the last three completed runs of each.

    Seeds the create form's estimate before anything runs; once a run starts,
    its own progress rate (``SystemBackup.eta_seconds``) takes over.
    """
    SystemBackup = _system_backup_model()
    estimates = {}
    for key, kind, media in (
        ('full', SystemBackup.KIND_FULL, True),
        ('data', SystemBackup.KIND_FULL, False),
        ('incremental', SystemBackup.KIND_INCREMENTAL, None),
    ):
        rows = SystemBackup.objects.filter(kind=kind)
        if media is not None:
            rows = rows.filter(media_included=media)
        durations = [
            (completed - started).total_seconds()
            for started, completed in rows.filter(
                status=SystemBackup.STATUS_COMPLETED,
                started_at__isnull=False,
                completed_at__isnull=False,
            ).order_by('-completed_at').values_list('started_at', 'completed_at')[:3]
        ]
        if durations:
            estimates[key] = int(sum(durations) / len(durations))
    return estimates


def _open_chain_context(parent_token=None):
    """What an incremental would continue, for the create form."""
    head, reason = open_chain_head(parent_token=parent_token)
    if head is None:
        return {'available': False, 'reason': reason}
    base = _system_backup_model().objects.filter(token=head.chain_id).first()
    return {
        'available': True,
        'head': head,
        'base': base,
        'next_sequence': head.sequence + 1,
        'encryption': head.encryption,
        'media_included': head.media_included,
        'system_data_included': head.system_data_included,
    }


def _chain_payload(request):
    parent_token = str(request.GET.get('backup_parent') or '').strip()
    chain = _open_chain_context(parent_token or None)
    parents = eligible_chain_heads()
    if parent_token and not any(parent.token == parent_token for parent in parents):
        chain = {'available': False, 'reason': 'not_chain_head'}
    return {
        'available': chain['available'],
        'next_sequence': chain.get('next_sequence'),
        'encryption': chain.get('encryption', ''),
        'parent_token': parent_token,
        'has_choices': bool(parents),
        'parents_html': render_to_string('dlux/backup/_parent_options.html', {
            'chain_parents': parents, 'selected_parent': parent_token, 'DLUX_STRINGS': get_strings(),
            'parent_unavailable': bool(parent_token) and not chain['available'],
        }, request=request),
        'html': render_to_string(
            'dlux/backup/_chain_status.html',
            {'open_chain': chain, 'DLUX_STRINGS': get_strings()},
            request=request,
        ),
    }


def _backup_list_payload(request, table):
    """The backup poller's answer: the current page's table and per-row state."""
    backups = _page_rows(table)
    return {
        'revision': _system_backup_revision(backups),
        'active': any(backup.is_active for backup in backups),
        'busy': _active_backup() is not None,
        'chain': _chain_payload(request),
        'items': [
            {
                'token': backup.token,
                'status': backup.status,
                'progress_percent': backup.progress_percent,
                'progress_message': backup.progress_message,
                'stage': backup.stage,
                'attempt_count': backup.attempt_count,
                'seconds_since_progress': _stall_seconds(backup),
                'eta_seconds': backup.eta_seconds(),
                'stalled': bool(
                    backup.is_active
                    and _stall_seconds(backup) > table.backup_stall_warn_seconds
                ),
            }
            for backup in backups
        ],
        'html': _table_html(request, table),
    }


def _posted_passphrase(request):
    return str(request.POST.get('backup_passphrase') or '').strip()


def _needs_other_key(path):
    """Does this file's header say it was made with another server's key?"""
    try:
        with default_storage.open(path, 'rb') as stream:
            metadata = read_dlb_metadata(stream)
        return bool(missing_container_key(metadata) or missing_secrets_key(metadata))
    except Exception:
        # A file copied in by hand can hold anything; it must not take the page down.
        logger.info('Could not read the header of %s', path, exc_info=True)
        return False


def _orphan_dlb_files():
    """.dlb files present under the backup prefix but unknown to SystemBackup rows
    (manually copied or uploaded files a restore can still consume)."""
    prefix = get_system_backup_storage_prefix()
    try:
        _dirs, files = default_storage.listdir(prefix)
    except Exception:
        return []
    known = set(
        _system_backup_model().objects.exclude(file_path='').values_list('file_path', flat=True)
    )
    active_prefixes = {
        f"system-{token}"
        for token in _system_backup_model().objects.filter(
            status__in=('pending', 'running'),
        ).values_list('token', flat=True)
    }
    orphans = []
    for name in sorted(files):
        if not name.lower().endswith('.dlb'):
            continue
        if any(name.startswith(prefix) for prefix in active_prefixes):
            continue
        path = f'{prefix}/{name}'
        if path in known:
            continue
        try:
            size = default_storage.size(path)
        except Exception:
            size = 0
        orphans.append({'name': name, 'path': path, 'size': size, 'other_key': _needs_other_key(path)})
    return orphans


@login_required
def system_backup_page(request):
    _require_superuser(request)
    from ..forms.backup import BackupUploadForm

    backup_table = _system_backup_table(request)
    restore_table = _system_restore_table(request)
    context = {
        'backup_table': backup_table,
        'backup_policy': backup_table.backup_policy,
        'backup_revision': _system_backup_revision(_page_rows(backup_table)),
        'restore_table': restore_table,
        'restore_revision': _system_restore_revision(_page_rows(restore_table)),
        'orphan_files': _orphan_dlb_files(),
        'backup_config': get_system_config().get('backup_config', {}),
        'backup_upload_form': BackupUploadForm(max_bytes=_dlb_upload_max_mb() * 1024 * 1024),
        'active_backup': _active_backup(),
        'open_chain': _open_chain_context(),
        'chain_parents': eligible_chain_heads(),
        'backup_estimates': _backup_estimates(),
    }
    context['ribbon'] = _backup_ribbon(request)
    return render(request, 'dlux/backup/manage.html', context)


def _backup_ribbon(request):
    """The page header, as a Ribbon.

    No filterset: this page lists what exists rather than filtering it. Backup
    creation is the page's primary POST form, so the template renders it as a
    separate row under the title/actions band.
    """
    from ..ribbon import build_action, build_ribbon

    strings = get_strings()
    actions = _backup_action_specs(request)
    return build_ribbon(
        None,
        request=request,
        title=strings.get('sysbackup_title', 'Backup & Restore'),
        subtitle=strings.get('sysbackup_subtitle', ''),
        title_icon='bi bi-safe2-fill',
        actions=[
            action
            for action in (build_action(spec, request=request) for spec in actions)
            if action
        ],
        custom_actions_key='route.system_backup_page',
        custom_actions_host='system_backup_page',
    )


def _backup_action_specs(request=None):
    strings = get_strings()
    return [{
        'label': strings.get('sysbackup_back_to_options', 'Back to Preferences'),
        'icon': 'bi bi-arrow-left',
        'css_class': 'btn btn-outline-secondary rounded-pill dlux-back-link',
        'url': reverse('options_view'),
    }]


system_backup_page.dlux_ribbon_host = True
system_backup_page.dlux_ribbon_actions = _backup_action_specs


def _posted_flag(request, name, default=True):
    """A checkbox paired with a hidden ``0`` input; absent means ``default``."""
    values = request.POST.getlist(name)
    if not values:
        return default
    return str(values[-1]).strip().lower() in ('1', 'on', 'yes', 'true')


def _posted_encryption(request, passphrase):
    mode = str(request.POST.get('backup_encryption') or '').strip().lower()
    if mode in ENCRYPTION_MODES:
        return mode
    # Clients that predate the selector send only the optional passphrase.
    return 'passphrase' if passphrase else 'server_key'


@login_required
@require_POST
def system_backup_create_view(request):
    _require_superuser(request)
    s = get_strings()
    SystemBackup = _system_backup_model()
    active = _active_backup()
    if active is not None:
        return JsonResponse({
            'ok': False,
            'error': s.get('sysbackup_busy', 'A backup is still running. Wait for it to finish before starting another.'),
            'token': active.token,
        }, status=409)
    passphrase = _posted_passphrase(request)
    incremental = str(request.POST.get('backup_kind') or '').strip().lower() == SystemBackup.KIND_INCREMENTAL
    head = None
    parent_token = str(request.POST.get('backup_parent') or '').strip() or None
    if incremental:
        head, _reason = open_chain_head(parent_token=parent_token)
        if head is None:
            return JsonResponse({
                'ok': False,
                'error': s.get('sysbackup_parent_unavailable') if parent_token else s.get(
                    'sysbackup_incremental_unavailable', 'There is no backup chain to continue. Take a full backup first.',
                ),
            }, status=400)
        encryption = head.encryption
    else:
        encryption = _posted_encryption(request, passphrase)
    if encryption == SystemBackup.ENCRYPTION_PASSPHRASE:
        confirm = str(request.POST.get('backup_passphrase_confirm') or '').strip()
        if not passphrase:
            return JsonResponse({
                'ok': False,
                'error': s.get('sysbackup_passphrase_required', 'Enter a passphrase, or choose another encryption option.'),
            }, status=400)
        if passphrase != confirm:
            return JsonResponse({
                'ok': False,
                'error': s.get('sysbackup_passphrase_mismatch'),
            }, status=400)
    else:
        passphrase = ''
    with transaction.atomic():
        # The early check above answers most requests cheaply; this one, under
        # the settings-row lock the scheduler also takes, is what makes two
        # simultaneous submits produce one backup.
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        SystemSettings.objects.get_or_create(pk=1)
        SystemSettings.objects.select_for_update().get(pk=1)
        active = _active_backup()
        if active is not None:
            return JsonResponse({
                'ok': False,
                'error': s.get('sysbackup_busy', 'A backup is still running. Wait for it to finish before starting another.'),
                'token': active.token,
            }, status=409)
        if head is not None:
            # Recheck under the same lock the scheduler takes: a submitted
            # parent may have advanced or closed since the form was rendered.
            current_head, _reason = open_chain_head(parent_token=parent_token)
            if current_head is None or current_head.pk != head.pk:
                return JsonResponse({'ok': False, 'error': s.get('sysbackup_parent_unavailable')}, status=400)
            backup = incremental_backup_row(
                head, requested_by=request.user.get_username(), trigger=SystemBackup.TRIGGER_MANUAL,
            )
        else:
            # Admin chooses scope: "data" = fast data-only (no media blobs); anything else = full.
            include_media = str(request.POST.get('backup_scope') or 'full').strip().lower() != 'data'
            backup = SystemBackup.objects.create(
                requested_by_username=request.user.get_username(),
                passphrase_required=bool(passphrase),
                media_included=include_media,
                system_data_included=_posted_flag(request, 'include_system_data'),
                encryption=encryption,
            )
    if dispatch_system_backup(backup, passphrase=passphrase):
        queued = True
    else:
        # No live worker: build inline (request blocks; small installs only).
        queued = False
        run_system_backup(backup.pk, passphrase=passphrase)
        backup.refresh_from_db()
    return JsonResponse({
        'ok': True,
        'async': queued,
        'token': backup.token,
        'status': backup.status,
        'status_url': reverse('system_backup_status', args=[backup.token]),
    })


def _get_backup_or_404(request, token):
    _require_superuser(request)
    backup = _system_backup_model().objects.filter(token=token).first()
    if backup is None:
        raise Http404
    return backup


@login_required
@never_cache
def system_backup_list_status_view(request):
    """Return the current backup-table fragment for live background updates."""
    _require_superuser(request)
    return JsonResponse(_backup_list_payload(request, _system_backup_table(request)))


@login_required
@never_cache
def system_backup_status_view(request, token):
    backup = _get_backup_or_404(request, token)
    SystemBackup = type(backup)
    policy = backup_retry_policy()
    payload = {
        'status': backup.status,
        'file_size': backup.file_size,
        'rows': backup.row_count,
        'files': backup.file_count,
        'progress_percent': backup.progress_percent,
        'progress_message': backup.progress_message,
        'stage': backup.stage,
        'attempt_count': backup.attempt_count,
        'max_attempts': policy['max_attempts'],
        'seconds_since_progress': _stall_seconds(backup),
        'next_attempt_at': backup.next_attempt_at.isoformat() if backup.next_attempt_at else '',
        'error': backup.error[:200] if backup.status == SystemBackup.STATUS_FAILED else '',
        'active': backup.is_active,
        'elapsed_seconds': backup.duration_seconds,
        'elapsed': format_duration(backup.duration_seconds),
        'eta_seconds': backup.eta_seconds(),
        'eta': format_duration(backup.eta_seconds()),
        'encryption': backup.encryption,
        'media_included': backup.media_included,
        'system_data_included': backup.system_data_included,
        'log': list(backup.progress_log or []),
    }
    if backup.status == SystemBackup.STATUS_COMPLETED:
        payload['download_url'] = reverse('system_backup_download', args=[backup.token])
    return JsonResponse(payload)


@login_required
@require_POST
def system_backup_resume_view(request, token):
    """Run another attempt for a failed backup, on the same history row."""
    backup = _get_backup_or_404(request, token)
    s = get_strings()
    try:
        resume_system_backup(
            backup,
            passphrase=_posted_passphrase(request),
            requested_by=request.user.get_username(),
        )
    except ValueError as exc:
        notify.error(
            s.get('sysbackup_resume_blocked', str(exc)),
            request=request,
            action='backup_resume_blocked',
            category='backup',
        )
        return redirect('system_backup_page')
    notify.success(
        s.get('sysbackup_resume_started', 'Retrying the backup.'),
        request=request,
        action='backup_resume',
        category='backup',
    )
    return redirect('system_backup_page')


@login_required
def system_backup_download_view(request, token):
    backup = _get_backup_or_404(request, token)
    SystemBackup = type(backup)
    if backup.status != SystemBackup.STATUS_COMPLETED or not backup.file_path:
        raise Http404
    if not default_storage.exists(backup.file_path):
        raise Http404
    kind = ('increment', backup.sequence) if backup.is_incremental else ()
    return serve_stored(
        request,
        backup.file_path,
        as_attachment=True,
        filename=download_name('backup', *kind, extension='dlb', when=backup.completed_at),
        content_type='application/octet-stream',
    )


class _ZipSink(io.RawIOBase):
    """A write-only, unseekable buffer: ``zipfile`` then writes data descriptors,
    so the archive can leave as it is built."""

    def __init__(self):
        super().__init__()
        self._chunks = []

    def writable(self):
        return True

    def write(self, data):
        self._chunks.append(bytes(data))
        return len(data)

    def drain(self):
        chunks, self._chunks = self._chunks, []
        return b''.join(chunks)


def stream_chain_zip(paths, chunk_size=4 * 1024 * 1024):
    """Yield a stored (uncompressed) ZIP of ``paths`` as it is written.

    Nothing is read before the first chunk is asked for, and at most one
    ``chunk_size`` read is held at a time.
    """
    import zipfile

    sink = _ZipSink()
    with zipfile.ZipFile(sink, 'w', zipfile.ZIP_STORED, allowZip64=True) as zf:
        for path in paths:
            with default_storage.open(path, 'rb') as src, \
                    zf.open(path.rsplit('/', 1)[-1], 'w', force_zip64=True) as dest:
                while chunk := src.read(chunk_size):
                    dest.write(chunk)
                    yield sink.drain()
            yield sink.drain()
    yield sink.drain()


@login_required
def system_backup_chain_download_view(request, token):
    """One ZIP of every member from the base up to this increment.

    A lone increment cannot be restored, so this is what an incremental row's
    Download offers; upload the members (or keep them in the backup folder) to
    restore elsewhere. The ZIP is streamed while it is written, so the first
    byte leaves at once and nothing is staged on disk.
    """
    from ..backup import resolve_chain_paths

    backup = _get_backup_or_404(request, token)
    if backup.status != 'completed' or not backup.file_path or not default_storage.exists(backup.file_path):
        raise Http404
    try:
        paths = resolve_chain_paths(backup.file_path)
    except ValueError:
        raise Http404
    if not all(default_storage.exists(path) for path in paths):
        raise Http404
    response = StreamingHttpResponse(
        (chunk for chunk in stream_chain_zip(paths) if chunk),
        content_type='application/zip',
    )
    response['Content-Disposition'] = content_disposition_header(
        True, download_name('backup', 'chain', backup.sequence, extension='zip', when=backup.completed_at))
    return response


@login_required
@require_POST
def system_backup_cancel_view(request, token):
    """Stop a pending or running backup; it discards whatever it built."""
    backup = _get_backup_or_404(request, token)
    s = get_strings()
    cancelled = cancel_system_backup(backup, requested_by=request.user.get_username())
    message = (
        s.get('sysbackup_cancel_requested', 'Cancelling the backup.')
        if cancelled
        else s.get('sysbackup_cancel_too_late', 'This backup is no longer running.')
    )
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'ok': cancelled, 'message': message, 'status': backup.status})
    (notify.success if cancelled else notify.warning)(
        message, request=request, action='backup_cancel', category='backup',
    )
    return redirect('system_backup_page')


@login_required
@require_POST
def system_backup_delete_view(request, token):
    backup = _get_backup_or_404(request, token)
    if backup.is_active:
        notify.error(
            get_strings().get('sysbackup_delete_active', 'Cancel a running backup before deleting it.'),
            request=request, action='backup_delete_active', category='backup',
        )
        return redirect('system_backup_page')
    # Later members of a chain cannot be restored without this one, so they go
    # with it (newest first, so no row ever points at a deleted parent).
    members = [backup] if backup.status != 'completed' else chain_members_after(backup)
    for member in sorted(members, key=lambda item: item.sequence, reverse=True):
        delete_backup_files(member)
        member.delete()
    notify.success(get_strings().get('sysbackup_deleted'), request=request, action='backup_delete', category='backup')
    return redirect('system_backup_page')


@login_required
@require_POST
def system_backup_upload_view(request):
    _require_superuser(request)
    s = get_strings()
    uploaded = request.FILES.get('backup_file')
    if uploaded is None:
        # A file was selected but no complete multipart part arrived, so the body was
        # cut short in transit — almost always the reverse proxy body-size limit.
        notify.error(
            s.get('sysbackup_upload_incomplete'),
            request=request,
            action='backup_upload_incomplete',
            category='backup',
        )
        return redirect('system_backup_page')
    max_mb = _dlb_upload_max_mb()
    if uploaded.size > max_mb * 1024 * 1024:
        notify.error(s.get('sysbackup_upload_too_large'), request=request, action='backup_upload_too_large', category='backup')
        return redirect('system_backup_page')
    try:
        read_dlb_metadata(uploaded)
        uploaded.seek(0)
    except Exception:
        notify.error(s.get('sysbackup_upload_invalid'), request=request, action='backup_upload_invalid', category='backup')
        return redirect('system_backup_page')
    stamp = timezone.now().strftime('%Y%m%d-%H%M%S')
    # Unguessable like `system-{token}.dlb`: an upload may be unencrypted.
    name = f'uploaded-{stamp}-{secrets.token_urlsafe(16)}.dlb'
    try:
        store_artifact(f'{get_system_backup_storage_prefix()}/{name}', uploaded, size=uploaded.size)
    except OSError as exc:
        logger.warning('Could not store an uploaded backup: %s', exc)
        message = str(exc) if isinstance(exc, BackupStorageFull) else s.get('sysbackup_upload_store_failed')
        notify.error(message, request=request, action='backup_upload_store_failed', category='backup')
        return redirect('system_backup_page')
    notify.success(s.get('sysbackup_upload_done'), request=request, action='backup_upload_done', category='backup')
    return redirect('system_backup_page')


def _resolve_restore_source(request):
    """Resolve the POSTed restore source to a storage path inside the backup prefix."""
    token = str(request.POST.get('backup_token') or '').strip()
    if token:
        backup = _system_backup_model().objects.filter(token=token).first()
        if backup and backup.file_path:
            return backup.file_path
        return None
    filename = str(request.POST.get('backup_file_name') or '').strip()
    # The filename must be a bare name inside the backup prefix — no path traversal.
    if not filename or '/' in filename or '\\' in filename or not filename.lower().endswith('.dlb'):
        return None
    path = f'{get_system_backup_storage_prefix()}/{filename}'
    return path if default_storage.exists(path) else None


@login_required
@require_POST
def system_restore_start_view(request):
    _require_superuser(request)
    s = get_strings()
    if failure := require_current_password(request, redirect_name='system_backup_page'):
        return failure
    if str(request.POST.get('confirm_replace') or '') != 'yes':
        notify.error(s.get('sysrestore_confirm_required'), request=request, action='restore_confirm_required', category='backup')
        return redirect('system_backup_page')
    source_path = _resolve_restore_source(request)
    if not source_path:
        notify.error(s.get('sysrestore_source_missing'), request=request, action='restore_source_missing', category='backup')
        return redirect('system_backup_page')
    old_key = str(request.POST.get('other_server_key') or '').strip()
    clear_secrets = str(request.POST.get('clear_secrets') or '') == 'yes'
    try:
        with default_storage.open(source_path, 'rb') as stream:
            check_restore_keys(read_dlb_metadata(stream), old_key=old_key, clear_secrets=clear_secrets)
    except BackupError as exc:
        notify.error(exc.translated(), request=request, action='restore_key_required', category='backup')
        return redirect('system_backup_page')
    SystemRestore = _system_restore_model()
    if other_active_restore() is not None:
        notify.error(
            s.get('sysrestore_error_already_running', 'Another restore is running. Wait until it has finished'),
            request=request, action='restore_already_running', category='backup',
        )
        return redirect('system_backup_page')
    restore = SystemRestore.objects.create(
        requested_by_username=request.user.get_username(),
        backup_file_path=source_path,
        ignore_version_mismatch=str(request.POST.get('ignore_version_mismatch') or '') == 'yes',
    )
    passphrase = _posted_passphrase(request)
    if not dispatch_system_restore(restore, passphrase=passphrase, old_key=old_key, clear_secrets=clear_secrets):
        run_system_restore(restore.pk, passphrase=passphrase, old_key=old_key, clear_secrets=clear_secrets)
        restore.refresh_from_db()
        if restore.status == SystemRestore.STATUS_COMPLETED:
            # It ended every session, this one too: there is none left to save into, and
            # the id behind it may be somebody else's in the restored data.
            request.session.flush()
            request.user = AnonymousUser()
    return redirect(f"{reverse('system_backup_page')}?restore={restore.token}")


@login_required
@never_cache
def system_restore_status_view(request, token):
    _require_superuser(request)
    restore = _system_restore_model().objects.filter(token=token).first()
    if restore is None:
        raise Http404
    progress = read_restore_progress(restore)
    return JsonResponse({
        'status': restore.status,
        'report': restore.report or {},
        'error': restore.error[:1000] if restore.error else '',
        'progress_percent': 100 if restore.status == 'completed' else progress['progress_percent'],
        'progress_message': progress['progress_message'],
        'stage': progress['stage'],
        'seconds_since_progress': restore.seconds_since_signal() if restore.is_active else 0,
        'eta': format_duration(restore.eta_seconds(percent=progress['progress_percent'])),
    })


def _attach_restore_progress(restores):
    """Overlay each row with its live progress before rendering or hashing.

    A running restore's fine-grained progress lives in the cache mirror, not the
    row, because the database phase runs inside one transaction — so both the
    template and the revision hash must read through this, never the raw field.
    """
    for restore in restores:
        restore.live_progress = read_restore_progress(restore)
        restore.live_eta = restore.eta_seconds(percent=restore.live_progress['progress_percent'])
        cleared = ((restore.report or {}).get('secrets') or {}).get('cleared') or {}
        restore.cleared_secrets = describe_secrets(cleared) if cleared else ''
        restore.lost_files = missing_files_message(restore.report)
    return restores


def _system_restore_revision(restores):
    """Stable marker for every field rendered in the live restore table."""
    rendered_state = '\x1f'.join(
        ':'.join((
            restore.token,
            restore.status,
            str(restore.live_progress['progress_percent']),
            restore.live_progress['progress_message'],
            restore.live_progress['stage'],
            restore.error or '',
            # Bucketed so an active run refreshes its elapsed marker without the
            # revision churning on every poll.
            str(restore.seconds_since_signal() // 30 if restore.is_active else 0),
            str((restore.live_eta or 0) // 30),
        ))
        for restore in _attach_restore_progress(restores)
    )
    return hashlib.sha256(rendered_state.encode('utf-8')).hexdigest()


@login_required
@never_cache
def system_restore_list_status_view(request):
    """Return the current page of the restore table for live background updates."""
    _require_superuser(request)
    table = _system_restore_table(request)
    restores = _attach_restore_progress(_page_rows(table))
    return JsonResponse({
        'revision': _system_restore_revision(restores),
        'active': any(restore.is_active for restore in restores),
        'html': _table_html(request, table),
    })
