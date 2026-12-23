"""Who may fetch a stored file straight from the proxy.

The generated proxy serves `/media/` with its own file server, which is fast but
knows nothing about users. Before it serves anything outside the public folders
it asks `media_access` (Caddy `forward_auth`, nginx `auth_request`), so the
proxy never hands a stored file to someone the app itself would refuse.

Decisions, in order:

- folders only the app serves (backups, protected assets, file history),
  ``DLUX_APP_ONLY_MEDIA`` and any ``.dlb`` archive are refused to everyone;
  their own views serve them after their checks;
- public folders (branding, managed images and fonts, ``public/``) and
  ``DLUX_PUBLIC_MEDIA`` are served to anyone;
- a registered document file follows its document: anyone gets it when the
  registration's ``public`` rule passes, otherwise the user must reach the
  document in its scoped queryset and pass its ``view`` access check;
- the current file of another file field on a document model (an attachment,
  a photo) follows its document's scope and ``view`` check, in any folder;
- any other file in a folder that holds registered document files, or one a
  document had before, is refused: a replaced original, a project's own history
  copy or an orphan has no document left to check;
- everything else needs a signed-in user.

A name that a link takes out of ``MEDIA_ROOT`` is refused to everyone.

Whatever would be granted is refused when it is a backup: a file in the folder
system or report backups are written to now (``backup_config.auto_export_target``
and ``DLUX_CONFIG['reports']['backup_storage_prefix']``, read per request), or
one a backup record names, so moving the folder does not expose older backups.

A project entry is a folder (``products/``) or, when it has a wildcard, a file
pattern matched one folder level per ``/`` (``publication/*.png``).
"""

import os
import posixpath
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.http import require_safe

from dlux.system.media_folders import (  # noqa: F401  re-exported
    APP_ONLY_MEDIA,
    BACKUP_SUFFIX,
    PUBLIC_MEDIA,
    backup_folder_is_public,
    is_public_media,
    listed as _listed,
)

#: Set by the proxy on its sub-request (both templates overwrite any client value).
FORWARDED_URI = 'HTTP_X_FORWARDED_URI'
#: Documents checked per registered field for one requested name.
_DOCUMENT_CANDIDATES = 5


def media_name(uri):
    """The storage name a forwarded ``/media/…`` URI points at, or None.

    Decoded once and normalised the way the proxy's file server resolves it, so
    an encoded or dotted variant names the same file it would serve. Anything
    outside `MEDIA_URL`, or climbing out of it, is None.
    """
    path = urlsplit(uri or '').path
    media_url = urlsplit(settings.MEDIA_URL or '/media/').path or '/media/'
    if not media_url.endswith('/'):
        media_url += '/'
    if not path.startswith(media_url):
        return None
    raw = unquote(path[len(media_url):])
    if not raw or '\x00' in raw or '\\' in raw:
        return None
    name = posixpath.normpath(raw)
    if name in ('.', '..') or name.startswith(('/', '../')):
        return None
    return name


def _stored_under(model, field, folder):
    """Rows whose ``field`` lies under ``folder`` (any depth), or every stored row for the root.

    Compared without regard to case. A document file and any case variant of its
    name share a folder, so a request whose folder holds none of a field's files
    needs no further lookups against that field.
    """
    rows = model._base_manager.exclude(**{f'{field}__isnull': True}).exclude(**{field: ''})
    return rows.filter(**{f'{field}__istartswith': f'{folder}/'}) if folder else rows


def _directly_in(rows, field, folder):
    """Do any of ``rows`` (from `_stored_under`) sit in ``folder`` itself, not in a subfolder?"""
    from django.db.models import CharField
    from django.db.models.functions import Substr

    if not folder:
        return rows.exclude(**{f'{field}__contains': '/'}).exists()
    return rows.annotate(
        dlux_media_rest=Substr(field, len(folder) + 2, output_field=CharField()),
    ).exclude(dlux_media_rest__contains='/').exists()


def _earlier_document_file(name):
    """Does a history row name ``name``, as a document's earlier file or as a kept copy?

    An exact match: these columns have no index, and a case-insensitive scan of
    both costs several times more on every signed-in request.
    """
    from django.db.models import Q

    from dlux.models import FileVersion

    return FileVersion._base_manager.filter(Q(active_name_before=name) | Q(archived_file=name)).exists()


def _attachment_decision(request, name):
    """True or False when ``name`` is the file of an unregistered field on a document model, else None.

    Such a file (an attachment, a photo) belongs to the same record as the
    document file, so it follows the same check: the user must reach the
    document in its scoped queryset and pass its ``view`` access check. Found
    without regard to case, so a case variant cannot slip past its document;
    only the exact name is granted.
    """
    from dlux.views.sections import _scope_filtered_modal_queryset

    from .specs import file_field_names, registered_document_files
    from .views import can_access

    specs = {}
    for spec in registered_document_files():
        specs.setdefault(spec.model, []).append(spec)
    found = False
    for model, model_specs in specs.items():
        registered = {spec.field_name for spec in model_specs}
        for field in file_field_names(model):
            if field in registered or not model._base_manager.filter(**{f'{field}__iexact': name}).exists():
                continue
            found = True
            for spec in model_specs:
                queryset = spec.queryset(request, model) if spec.queryset else _scope_filtered_modal_queryset(model, request.user)
                for document in queryset.filter(**{field: name})[:_DOCUMENT_CANDIDATES]:
                    if can_access(request, spec, document, 'view'):
                        return True
    return False if found else None


def _document_decision(request, name):
    """True or False when ``name`` is or was among registered document files, else None.

    Matched without regard to case: on a case-insensitive host disk a case
    variant reaches the same file, so it must not slip past its document.
    """
    from dlux.views.sections import _scope_filtered_modal_queryset

    from .specs import registered_document_files
    from .views import can_access

    signed_in = request.user.is_authenticated
    folder = posixpath.dirname(name)
    matched = beside = False
    for spec in registered_document_files():
        if not (signed_in or spec.public):
            # Signed out, only a public rule can grant: skip the lookup.
            continue
        model, field = spec.model, spec.field_name
        nearby = _stored_under(model, field, folder)
        if not nearby.exists():
            continue
        if not model._base_manager.filter(**{f'{field}__iexact': name}).exists():
            beside = beside or _directly_in(nearby, field, folder)
            continue
        matched = True
        if spec.public:
            # Unscoped and the same for every reader: signing in must not hide a public file.
            candidates = model._base_manager.filter(**{field: name})
            if hasattr(model, 'deleted_at'):
                candidates = candidates.filter(deleted_at__isnull=True)
            for document in candidates[:_DOCUMENT_CANDIDATES]:
                if spec.public(document):
                    return True
        if not signed_in:
            continue
        queryset = spec.queryset(request, model) if spec.queryset else _scope_filtered_modal_queryset(model, request.user)
        for document in queryset.filter(**{field: name})[:_DOCUMENT_CANDIDATES]:
            if can_access(request, spec, document, 'view'):
                return True
    if matched:
        return False
    if not signed_in:
        # Signed out, everything unmatched is refused anyway: no more lookups.
        return None
    attachment = _attachment_decision(request, name)
    if attachment is not None:
        return attachment
    return False if beside or _earlier_document_file(name) else None


def backup_folders():
    """The folders system and report backups are written to now."""
    from dlux.backup.config import get_system_backup_storage_prefix
    from dlux.reports.archive import get_backup_storage_prefix

    return (get_system_backup_storage_prefix(), get_backup_storage_prefix())


def _is_backup(name):
    """Is ``name`` in a backup folder, or a file a backup record names?"""
    from django.db.models import Q

    from dlux.models import ReportBackup, SystemBackup

    if _listed(name, backup_folders()):
        return True
    archives = Q(file_path__iexact=name)
    stem, dot, suffix = name.rpartition('.')
    if dot and suffix.casefold() == 'idx':
        # A member's row-index sidecar sits beside its archive (`SystemBackup.index_path`).
        archives |= Q(file_path__iexact=f'{stem}{BACKUP_SUFFIX}')
    return (
        SystemBackup._base_manager.filter(archives).exists()
        or ReportBackup._base_manager.filter(file_path__iexact=name).exists()
    )


def _leaves_media_root(name):
    """Does a link in the media folder take ``name`` somewhere else on disk?

    The proxy's file server follows links, so a link to a settings or state file
    would be served like an upload.
    """
    if not settings.MEDIA_ROOT:
        return False
    root = os.path.realpath(settings.MEDIA_ROOT)
    return not os.path.realpath(os.path.join(root, name)).startswith(root.rstrip(os.sep) + os.sep)


def media_decision(request, name):
    """May ``request`` fetch the stored file ``name`` from the proxy?"""
    if _listed(name, APP_ONLY_MEDIA, 'DLUX_APP_ONLY_MEDIA') or name.casefold().endswith(BACKUP_SUFFIX):
        return False
    if _leaves_media_root(name):
        return False
    if is_public_media(name):
        allowed = True
    else:
        decision = _document_decision(request, name)
        allowed = request.user.is_authenticated if decision is None else decision
    # Looked up only when the answer would be yes, so refusals stay query-free.
    return allowed and not _is_backup(name)


@require_safe
def media_access(request):
    """204 when the proxy may serve the forwarded `/media/` file, 403 when not."""
    name = media_name(request.META.get(FORWARDED_URI, ''))
    allowed = name is not None and media_decision(request, name)
    response = HttpResponse(status=204 if allowed else 403)
    response['Cache-Control'] = 'no-store'
    return response
