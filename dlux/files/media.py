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
- the same goes for what a removed document left (`history.remember_removed`)
  and for a folder document files are uploaded to (`upload_folder`), even when
  none is there now, unless another record holds the file;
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
import re
import uuid
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.http import require_safe

from dlux.system.media_folders import (  # noqa: F401  re-exported
    APP_ONLY_MEDIA,
    BACKUP_SUFFIX,
    PUBLIC_MEDIA,
    backup_folder_is_public,
    is_app_only_media,
    is_public_media,
    listed as _listed,
)

#: Set by the proxy on its sub-request (both templates overwrite any client value).
FORWARDED_URI = 'HTTP_X_FORWARDED_URI'
#: Documents checked per registered field for one requested name.
_DOCUMENT_CANDIDATES = 5

#: Folder patterns for the ``strftime`` codes of an ``upload_to``; any other code matches one folder name.
_DATE_PATTERNS = {'%Y': '[0-9]{4}', '%j': '[0-9]{3}', '%%': '%',
                  **{f'%{code}': '[0-9]{2}' for code in 'ymdHMSUWV'}}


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


def _stored_under(model, field, folder, rows=None):
    """Rows whose ``field`` lies under ``folder`` (any depth), or every stored row for the root.

    Compared without regard to case. A document file and any case variant of its
    name share a folder, so a request whose folder holds none of a field's files
    needs no further lookups against that field.
    """
    rows = model._base_manager if rows is None else rows
    rows = rows.exclude(**{f'{field}__isnull': True}).exclude(**{field: ''})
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


def _any_key(model):
    """A stand-in key for "any record" of ``model``, and the pattern its written form becomes."""
    from django.db.models import IntegerField, UUIDField

    key = model._meta.pk
    while key.remote_field:
        key = key.target_field
    if isinstance(key, UUIDField):
        return uuid.UUID('d1e5a7b2-94c3-4f60-8a1b-c6d7e8f90123'), '(?:None|[0-9a-f-]{32,36})'
    if isinstance(key, IntegerField):
        return 987654321, '(?:None|[0-9]+)'
    return 'dluxanyrecord', '[^/]+'


@lru_cache(maxsize=None)
def _upload_folder(model, field_name, any_text):
    """With ``any_text`` two different texts are tried: a folder that shows more of a text than
    the text itself, such as its first letter, has no pattern."""
    if any_text:
        first, second = (_folder_pattern(model, field_name, text) for text in ('dluxanytext', 'xanyothertext'))
        if first != second:
            raise ValueError(f'{model._meta.label}.{field_name}: the folder depends on more than the record can tell')
        return first
    return _folder_pattern(model, field_name, None)


def _folder_pattern(model, field_name, text):
    from django.db.models import CharField, TextField

    field = model._meta.get_field(field_name)
    if not callable(field.upload_to):
        folder = posixpath.dirname(posixpath.normpath(posixpath.join(str(field.upload_to), 'file.pdf')))
        parts = re.split('(%[-_0^#]?[a-zA-Z%])', folder)
        return re.compile(''.join(
            _DATE_PATTERNS.get(part, '[^/]+') if position % 2 else re.escape(part) for position, part in enumerate(parts)
        ), re.IGNORECASE)
    key, key_pattern = _any_key(model)
    # Not `model()`: a default may count, query or write.
    record = model.from_db(
        None, [item.attname for item in model._meta.concrete_fields],
        [key if item.primary_key else text if isinstance(item, (CharField, TextField)) else None
         for item in model._meta.concrete_fields],
    )
    folder = posixpath.dirname(field.generate_filename(record, 'file.pdf'))
    if text and not re.search(r'[^\W_]', re.sub(text, '', folder, flags=re.IGNORECASE)):
        raise ValueError(f'{model._meta.label}.{field_name}: any folder could be one of this field')
    pattern = re.sub(text, '[^/]+', re.escape(folder), flags=re.IGNORECASE) if text else re.escape(folder)
    for written in (re.escape(str(key)), getattr(key, 'hex', None)):
        if written:
            pattern = pattern.replace(written, key_pattern)
    return re.compile(pattern, re.IGNORECASE)


def upload_folder(model, field_name, any_text=False):
    """A pattern for the folder the field uploads to, whatever the date or the record, or None when unknown.

    An ``upload_to`` function gets a record that is empty but for its key, with
    ``any_text`` also for its texts, which then stand for any text. One that needs
    more than that has no folder that can be told in advance. A failure is not
    remembered: the function may have met a passing error.
    """
    try:
        return _upload_folder(model, field_name, any_text)
    except Exception:  # noqa: BLE001 - project code, asked for something it was not written for
        return None


def _held_by_a_record(name):
    from django.apps import apps
    from django.db.models import FileField

    from dlux.models import FileVersion

    return any(
        model._base_manager.filter(**{field.name: name}).exists()
        for model in apps.get_models()
        if model._meta.managed and not model._meta.proxy and model is not FileVersion
        for field in model._meta.local_concrete_fields if isinstance(field, FileField)
    )


def _left_behind(name):
    """Is ``name`` a file documents left, with no record that holds it any more?

    Either a document that was removed for good had it, or it is in the folder
    such a document's file is in or document files are uploaded to: a PDF's own
    upload stays there when the document file is stored elsewhere.
    """
    from django.db.models import Q

    from dlux.models import FileVersion

    from .history import REMOVED
    from .specs import registered_document_files

    folder = posixpath.dirname(name)
    specs = registered_document_files()
    patterns = (upload_folder(spec.model, spec.field_name) for spec in specs)
    if not any(pattern is not None and pattern.fullmatch(folder) for pattern in patterns):
        # The name itself for any file field, and everything beside a document file.
        notes = _stored_under(FileVersion, 'active_name_before', folder, FileVersion._base_manager.filter(
            field_name__startswith=REMOVED))
        notes = notes.filter(
            Q(field_name__in={f'{REMOVED}{spec.field_name}'[:64] for spec in specs}) | Q(active_name_before__iexact=name))
        if not _directly_in(notes, 'active_name_before', folder):
            return False
    return not _held_by_a_record(name)


def _earlier_document_file(name):
    """Does a history row name ``name``, as a document's earlier file or as a kept copy?

    An exact match: these columns have no index, and a case-insensitive scan of
    both costs several times more on every signed-in request.
    """
    from django.db.models import Q

    from dlux.models import FileVersion

    from .history import REMOVED

    return FileVersion._base_manager.filter(
        Q(active_name_before=name) | Q(archived_file=name),
    ).exclude(field_name__startswith=REMOVED).exists()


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


def _field_hidden(user, name):
    """Is ``name`` the file of a field that its model hides from ``user`` (`dlux_field_permissions`)?

    Without regard to case, like the document check. A file that no record holds any more
    counts too when it lies where such a field uploads: it may be one that was replaced.
    """
    from django.db.models import FileField

    from dlux.access import declaring_models
    from dlux.utils.authorization import hidden_fields

    fields = [
        (model, field.name) for model in declaring_models() for hidden in (hidden_fields(user, model),) if hidden
        for field in model._meta.concrete_fields if field.name in hidden and isinstance(field, FileField)
    ]
    if any(model._base_manager.filter(**{f'{field}__iexact': name}).exists() for model, field in fields):
        return True
    patterns = (upload_folder(model, field, any_text) for model, field in fields for any_text in (False, True))
    folder = posixpath.dirname(name)
    return any(pattern is not None and pattern.fullmatch(folder) for pattern in patterns) and not _held_by_a_record(name)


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
    return False if beside or _earlier_document_file(name) or _left_behind(name) else None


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
        allowed = allowed and not _field_hidden(request.user, name)
    # Looked up only when the answer would be yes, so refusals stay query-free.
    return allowed and not _is_backup(name)


def _spellings(name):
    """``name`` as it is, and in capitals as a database writes them: PostgreSQL knows all letters, SQLite the English ones."""
    return {name, name.upper(), name.encode().upper().decode()}


def _held_anywhere(fields, names):
    """Which of ``names`` a record holds in one of ``fields``, ``[(model, field name)]``; without regard to case, in few queries."""
    from django.db.models import CharField, Q
    from django.db.models.functions import Upper

    names, found = sorted(names), set()
    for start in range(0, len(names), 200):
        part = {name: _spellings(name) for name in names[start:start + 200]}
        asked = set().union(*part.values())
        for model, field in fields:
            rows = model._base_manager.annotate(dlux_media_name=Upper(field, output_field=CharField())).filter(
                Q(dlux_media_name__in=asked) | Q(**{f'{field}__in': list(part)}))
            held = set().union(*map(_spellings, rows.values_list(field, flat=True)))
            found.update(name for name, spellings in part.items() if spellings & held)
    return found


def refused_media(request, model, names):
    """Which of ``names``, the current files of records of ``model``, `media_decision` refuses to a signed-in person.

    The same rules for a page of files, in few queries: only a name that belongs to a document is asked for by itself.
    The files of a document model beside its document file count as open: whoever lists them asks for the record.
    """
    from django.db.models import FileField

    from dlux.access import declaring_models
    from dlux.models import FileVersion, ReportBackup, SystemBackup
    from dlux.utils.authorization import hidden_fields

    from .history import REMOVED
    from .specs import file_field_names, registered_document_files

    names, backups = {str(name) for name in names}, backup_folders()
    if not model._meta.managed or model is FileVersion:
        # Nothing tells `_held_by_a_record` of these.
        return {name for name in names if not media_decision(request, name)}
    refused = {name for name in names if is_app_only_media(name) or name.casefold().endswith(BACKUP_SUFFIX)
               or _leaves_media_root(name) or _listed(name, backups)}
    names -= refused
    indexes = {name: f"{name.rpartition('.')[0]}{BACKUP_SUFFIX}" for name in names if name.casefold().endswith('.idx')}
    archives = _held_anywhere(
        [(SystemBackup, 'file_path'), (ReportBackup, 'file_path')], names | set(indexes.values()))
    refused |= {name for name in names if name in archives or indexes.get(name) in archives}
    names = {name for name in names - refused if not is_public_media(name)}

    hidden = [(one, field.name) for one in declaring_models() for closed in (hidden_fields(request.user, one),) if closed
              for field in one._meta.concrete_fields if field.name in closed and isinstance(field, FileField)]
    refused |= _held_anywhere(hidden, names)
    names -= refused

    documents = [(spec.model, spec.field_name) for spec in registered_document_files()]
    models = {one for one, _field in documents}
    files = [(one, field) for one in models - {model} for field in file_field_names(one) if (one, field) not in documents]
    of_a_document = _held_anywhere([*documents, *files], names)
    refused |= {name for name in of_a_document if not media_decision(request, name)}
    if model in models:
        return refused
    names -= of_a_document
    for folder in {posixpath.dirname(name) for name in names}:
        if any(_directly_in(_stored_under(*document, folder), document[1], folder) for document in documents):
            refused |= {name for name in names if posixpath.dirname(name) == folder}
    names = sorted(names - refused)
    for column in ('active_name_before', 'archived_file'):
        refused.update(FileVersion._base_manager.filter(**{f'{column}__in': names}).exclude(
            field_name__startswith=REMOVED).values_list(column, flat=True))
    return refused


@require_safe
def media_access(request):
    """204 when the proxy may serve the forwarded `/media/` file, 403 when not."""
    name = media_name(request.META.get(FORWARDED_URI, ''))
    allowed = name is not None and media_decision(request, name)
    response = HttpResponse(status=204 if allowed else 403)
    response['Cache-Control'] = 'no-store'
    return response
