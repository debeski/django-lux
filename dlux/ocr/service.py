"""Which files get read, when, and where the text is kept.

``connect_model()`` (called by ``register_document_file``) listens to saves;
``schedule()`` makes the row for the file the document holds now and queues
it; ``run()`` is the worker side. Rows are keyed by file SHA-256, so an
unchanged file is never read twice.
"""

import hashlib
import logging
import time
from datetime import timedelta

from django.core.exceptions import EmptyResultSet
from django.db import DatabaseError, DataError, IntegrityError, connections, transaction
from django.utils import timezone

from ..text_index import files
from ..utils.arabic import terms_asked_together
from ..utils.common import get_instance_scope_id
from ..utils.pk_in import PkIn
from . import RETRY_DELAYS, automatic_model_allowed, config, runnable
from .client import OCRBusy, OCRRejected, OCRUnavailable, call_service

log = logging.getLogger('dlux')

# django.tasks priorities, higher first: Run OCR, then automatic reads, then backfill.
PRIORITY = {'manual': 0, 'auto': -6, 'backfill': -9}
ACTIVE_STATUSES = ('pending', 'running')
#: A search among so many records reads the texts of these only; among more, all texts of their model.
FEW_RECORDS = 5000
#: So many texts are read at once where the index names them, whatever else would leave out more.
FEW_TEXTS = 1000
#: Seconds between the attempts to store a text that was read.
STORE_DELAYS = (1, 5, 15)


def ocr_specs(model_or_instance):
    """The registered document files of a model that take part in OCR."""
    from dlux.files.specs import document_file_fields

    return [spec for spec in document_file_fields(model_or_instance) if spec.ocr]


def ocr_spec(model_or_instance, field_name):
    from dlux.files.specs import get_document_file

    spec = get_document_file(model_or_instance, field_name)
    return spec if spec is not None and spec.ocr else None


def file_sha256(file_field):
    digest = hashlib.sha256()
    with file_field.storage.open(file_field.name, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _active_file(document, field_name):
    file_field = getattr(document, field_name, None)
    if not file_field or not file_field.name or not file_field.storage.exists(file_field.name):
        return None
    return file_field


def _rows(document, field_name):
    from django.contrib.contenttypes.models import ContentType

    from dlux.models import FileText

    content_type = ContentType.objects.get_for_model(document.__class__)
    return content_type, FileText.all_objects.filter(content_type=content_type, object_id=document.pk, field_name=field_name)


def current_result(document, field_name='pdf_file'):
    return _rows(document, field_name)[1].filter(is_current=True, deleted_at__isnull=True).first()


def invalidate_changed_file(document, field_name):
    rows = _rows(document, field_name)[1].filter(is_current=True)
    if not rows.exists():
        return
    file_field = _active_file(document, field_name)
    if file_field is None or file_field.size > config()['max_file_mb'] * 1024 * 1024:
        rows.update(is_current=False)
    else:
        rows.exclude(file_sha256=file_sha256(file_field)).update(is_current=False)


def _stale(result):
    """A running row whose worker died, or a queued row whose message was lost."""
    reference = result.started_at if result.status == 'running' else result.updated_at
    grace = config()['timeout'] + 120
    if result.status == 'pending':
        grace = max(grace, max(RETRY_DELAYS) + 120)
    return reference is None or reference < timezone.now() - timedelta(seconds=grace)


def schedule(document, field_name='pdf_file', *, source='auto', user=None, force=False, enqueue=True):
    """Make the row for the document's current file current, and queue OCR when needed.

    ``force`` (Run OCR) re-reads a finished or failed file. Returns
    ``(row, queued)``; ``row`` is None when OCR is off, the field opted out or
    there is no file.
    """
    from dlux.models import FileVersion

    if not runnable() or ocr_spec(document, field_name) is None or getattr(document, 'deleted_at', None):
        return None, False
    if source != 'manual' and not automatic_model_allowed(document):
        return None, False
    content_type, rows = _rows(document, field_name)
    file_field = _active_file(document, field_name)
    if file_field is None:
        rows.filter(is_current=True).update(is_current=False)
        return None, False
    if file_field.size > config()['max_file_mb'] * 1024 * 1024:
        rows.filter(is_current=True).update(is_current=False)
        log.info('OCR skipped for %s #%s: file exceeds the OCR size limit.', document.__class__.__name__, document.pk)
        return None, False
    digest = file_sha256(file_field)
    version = FileVersion.all_objects.filter(
        content_type=content_type, object_id=document.pk, field_name=field_name, active_name_after=file_field.name,
    ).order_by('-version_number').first()
    keys = {'content_type': content_type, 'object_id': document.pk, 'field_name': field_name, 'file_sha256': digest}
    defaults = {
        'document_model': document.__class__.__name__, 'scope_id': get_instance_scope_id(document),
        'file_name': file_field.name, 'file_version': version, 'source': source, 'requested_by': user,
    }
    with transaction.atomic():
        row = document.__class__._base_manager.select_for_update().filter(pk=document.pk).order_by()
        current_name = row.values_list(field_name, flat=True).first()
        if current_name != file_field.name:
            return None, False
        try:
            with transaction.atomic():
                result, created = rows.get_or_create(**keys, defaults=defaults)
        except IntegrityError:
            result, created = rows.get(**keys), False
        result = rows.select_for_update().get(pk=result.pk)
        rows.filter(is_current=True).exclude(pk=result.pk).update(is_current=False)
        queue = created
        if not created:
            busy = result.status in ACTIVE_STATUSES and not _stale(result)
            queue = (force and not busy) or (result.status in ACTIVE_STATUSES and _stale(result))
            if source == 'manual' and force and result.source != 'manual' and result.status == 'pending' and not automatic_model_allowed(document):
                queue = True
            result.is_current = True
            result.file_name = file_field.name
            result.file_version = version or result.file_version
            if result.deleted_at:
                result.deleted_at = None
                result.deleted_by = None
            if queue:
                result.status, result.source, result.requested_by, result.error = 'pending', source, user, ''
            result.save()
        if queue and enqueue:
            send_task(result)
    return result, queue


def _queue(result_id, priority):
    """Send ``dlux.tasks.ocr_file`` by name, so this module never imports the task module."""
    from dlux.taskrunner import enqueue

    enqueue('dlux.tasks.ocr_file', args=(result_id,), priority=priority)


def send_task(result):
    def send():
        try:
            _queue(result.pk, PRIORITY.get(result.source, PRIORITY['auto']))
        except Exception:
            log.warning('Could not queue OCR for file text %s; it stays queued for the backfill.', result.pk, exc_info=True)

    transaction.on_commit(send)


def run_was_recovered(run_id):
    """Whether task run ``run_id`` was put back after the worker running it died."""
    if not run_id:
        return False
    from django.apps import apps

    try:
        DluxTaskRun = apps.get_model('dlux', 'DluxTaskRun')
        return DluxTaskRun.objects.filter(pk=run_id, recoveries__gt=0).exists()
    except Exception:
        log.warning('Could not read task run %s.', run_id, exc_info=True)
        return False


def run(result_id, *, takeover=False):
    """Read one row's file. Raises ``OCRUnavailable`` when the caller should retry later.

    A ``running`` row is left alone while its claim is fresh, unless ``takeover``
    says the claim belonged to an attempt of this task that ended without a word.
    """
    from dlux.models import FileText

    with transaction.atomic():
        result = FileText.all_objects.select_for_update().filter(pk=result_id).first()
        claimed = result is not None and result.status == 'running' and not _stale(result)
        if result is None or result.status == 'done' or (claimed and not takeover):
            return result
        if claimed:
            log.warning('OCR for file text %s takes over the claim of an attempt that was broken off.', result.pk)
        if not runnable():
            raise OCRUnavailable('OCR is disabled or this image has no OCR engine; queued work will retry after it can run.')
        document = result.document
        if document is not None and result.source != 'manual' and not automatic_model_allowed(document):
            from dlux.translations import get_strings
            return _finish(result, 'skipped', error=get_strings().get('ocr_automatic_model_excluded', 'Automatic OCR is disabled for this model.'))
        alive = document is not None and not getattr(document, 'deleted_at', None)
        file_field = _active_file(document, result.field_name) if alive else None
        if file_field is None:
            return _finish(result, 'skipped', error='The document or its file no longer exists.')
        result.status, result.started_at, result.error = 'running', timezone.now(), ''
        result.attempts += 1
        result.save(update_fields=['status', 'started_at', 'error', 'attempts', 'updated_at'])
    with file_field.storage.open(file_field.name, 'rb') as handle:
        content = handle.read()
    if hashlib.sha256(content).hexdigest() != result.file_sha256:
        return _finish(result, 'skipped', error='The file changed before OCR ran; the new file has its own result.')
    try:
        payload = call_service(content)
    except OCRUnavailable as exc:
        extra = ()
        if isinstance(exc, OCRBusy):
            # A busy engine is reading someone else's file: not an attempt on this one.
            result.attempts, extra = max(0, result.attempts - 1), ('attempts',)
        _finish(result, 'pending', error=str(exc), extra=extra)
        raise
    except OCRRejected as exc:
        return _finish(result, 'failed', error=str(exc))
    return _store(result, payload)


def give_up(result_id, error):
    from dlux.models import FileText

    result = FileText.all_objects.filter(pk=result_id).first()
    if result is not None and result.status != 'done':
        _finish(result, 'failed', error=error)


def _finish(result, status, error='', extra=()):
    result.status, result.error = status, error[:2000]
    result.finished_at = timezone.now() if status != 'pending' else None
    result.save(update_fields=['status', 'error', 'finished_at', 'updated_at', *extra])
    return result


def _store(result, payload):
    timings = payload.get('timings') or {}
    result.engine = str(payload.get('engine') or '')[:64]
    result.engine_version = str(payload.get('engine_version') or '')[:64]
    result.model_version = str(payload.get('model_version') or '')[:64]
    result.markdown = payload.get('markdown') or ''
    result.text = payload.get('text') or ''
    result.pages = payload.get('pages') or []
    result.page_count = int(payload.get('page_count') or len(result.pages))
    result.mean_confidence = payload.get('mean_confidence')
    result.timings = timings
    result.duration_ms = int(timings.get('total_ms') or 0)
    failed = payload.get('failed_pages') or []
    result.error = f'Pages that could not be read: {", ".join(str(index + 1) for index in failed)}' if failed else ''
    result.status = 'done'
    result.finished_at = timezone.now()
    return _save_text(result, [
        'engine', 'engine_version', 'model_version', 'markdown', 'text', 'pages',
        'page_count', 'mean_confidence', 'timings', 'duration_ms', 'error',
        'status', 'finished_at', 'updated_at',
    ])


def _save_text(result, fields):
    """Store a text that was read. Reading takes minutes, so the database gets a few chances first; then the file
    goes back to the queue. One that no database takes, as with a NUL character, fails at once."""
    using = result._state.db
    for delay in (*STORE_DELAYS, None):
        try:
            with transaction.atomic(using=using):
                result.save(update_fields=fields)
            return result
        except (DataError, ValueError) as exc:
            return _finish(result, 'failed', error=f'The text could not be stored: {exc}')
        except DatabaseError as exc:
            error = f'The text was read but could not be stored: {" ".join(str(exc).split())}'
            log.warning('File text %s: %s', result.pk, error)
        try:
            if not connections[using].in_atomic_block:
                connections[using].close_if_unusable_or_obsolete()
            if delay is None:
                _finish(result, 'pending', error=error)
            elif files.drop_unusable(using):
                continue
        except DatabaseError:
            log.warning('File text %s: the database is away.', result.pk)
        if delay is not None:
            time.sleep(delay)
    raise OCRUnavailable(error)


def saved_file_changed(model, pk, fields):
    """Bring each saved OCR field's rows up to date with its file, queueing OCR when it is on.

    Hashes every file, so it runs in the task worker (``dlux.tasks.ocr_saved_document``)
    whenever one is alive; ``document_saved`` calls it inline only without a worker.
    """
    manager = getattr(model, 'all_objects', model._default_manager)
    document = manager.filter(pk=pk).first()
    for field_name in fields if document is not None else ():
        options = config()
        if runnable(options) and options['auto_on_save'] and automatic_model_allowed(document, options):
            schedule(document, field_name, source='auto')
        else:
            invalidate_changed_file(document, field_name)


def document_saved(sender, instance, created=False, raw=False, update_fields=None, **kwargs):
    """post_save: after the surrounding transaction commits, hand the saved OCR fields to the worker."""
    if raw or not ocr_specs(sender):
        return
    fields = [spec.field_name for spec in ocr_specs(sender)
              if update_fields is None or spec.field_name in update_fields]
    if not fields:
        return
    model, pk = instance.__class__, instance.pk

    def scheduled():
        from dlux.taskrunner import enqueue, worker_alive

        try:
            if worker_alive():
                enqueue('dlux.tasks.ocr_saved_document',
                        args=(model._meta.label_lower, pk, fields), priority=PRIORITY['auto'])
                return
        except Exception:
            log.warning('Could not queue OCR checks for %s #%s; checking in this request.', model.__name__, pk, exc_info=True)
        try:
            saved_file_changed(model, pk, fields)
        except Exception:
            log.warning('Automatic OCR scheduling failed for %s #%s.', model.__name__, pk, exc_info=True)

    transaction.on_commit(scheduled)


def connect():
    """Wire OCR into saves and search; called once from ``DluxConfig.ready()``."""
    from django.db.models.signals import post_save

    from dlux.utils.arabic import register_model_text_search

    post_save.connect(document_saved, dispatch_uid='dlux.ocr.document_saved', weak=False)
    register_model_text_search(text_search_q, texts_to_read)


class _Found(PkIn):
    """The listed records that a text search found. While a filter is at work it notes which queries use it."""

    def as_sql(self, compiler, connection):
        if (together := terms_asked_together()) is not None:
            together.used_in.append(compiler.query)
        return super().as_sql(compiler, connection)


def text_search_q(model, term):
    """The model-text search hook: OCR matches for models with OCR files, else None."""
    return search_q(model, term) if ocr_specs(model) else None


def _searched_fields(model):
    """The files of ``model`` whose text a search reads: none that it hides from the signed-in user."""
    from dlux.middleware import get_current_user
    from dlux.utils.authorization import hidden_fields

    specs = ocr_specs(model)
    if not specs or not config()['search']:
        return []
    hidden = hidden_fields(get_current_user(), model)
    return [spec.field_name for spec in specs if spec.field_name not in hidden]


def texts_to_read(model, term):
    """The share of the texts that a search for ``term`` reads, as far as the index says it before."""
    from dlux.utils.arabic import arabic_search_pattern

    together, pattern = terms_asked_together(), arabic_search_pattern(term)
    if together is None or pattern not in together.terms or not _searched_fields(model):
        return None
    known = files.named(together.terms, together.kept, _texts_database())
    if known is None:
        return None
    texts, named = known
    return 1 if named[pattern] is None else len(named[pattern]) / texts


def _read_together(model, fields, pattern):
    """The keys of the records whose text matches, from one reading of the texts for all terms that are asked
    together. None where the text has to be asked for this one.

    Most of the time of a search goes into unpacking the stored texts, and each question unpacks them again.
    Where few records are searched, only their texts are read.
    """
    together, texts = terms_asked_together(), _current_texts(model, fields)
    if together is None or pattern not in together.patterns or connections[texts.db].vendor != 'postgresql':
        return None
    place = 'dlux.ocr', model, tuple(fields)
    known = files.named(together.terms, together.kept, texts.db)
    if known is not None:
        return _read_named(together, known[1], model, place, texts, pattern)
    found = together.kept.setdefault((*place, None), {})
    if pattern not in found and (few := together.few(FEW_RECORDS, model)) is not None:
        if not few:
            return few
        found, texts = together.kept.setdefault((*place, few), {}), texts.filter(object_id__in=few)
    if pattern not in found:
        found.update(_read_texts(texts, [one for one in together.patterns if one not in found]))
    return found[pattern]


def _read_named(together, named, model, place, texts, pattern):
    """The same from the texts that the index names, each read for the terms that it can hold."""
    whole = found = together.kept.setdefault((*place, None), {})
    if pattern in whole:
        return whole[pattern]
    read = together.kept.get((*place, together.narrowed), {}) if together.searches(model) else {}
    if pattern in read:
        together.cut = True
        return read[pattern]

    def quick(one):
        return named[one] is not None and len(named[one]) <= FEW_TEXTS

    if quick(pattern):
        wanted = filter(quick, together.terms)
    else:
        # A text stands only where each part of it stands, such as its words.
        parts, few = [whole[one] for one in whole if one in pattern], together.few(FEW_RECORDS, model)
        if parts:
            few = frozenset(min(parts, key=len)).intersection(*() if few is None else (few,))
        waiting = together.in_turn and few is None and together.searches(model)
        wanted = [pattern] if parts or waiting else together.patterns
        if few is not None:
            if not few:
                return few
            found, texts = together.kept.setdefault((*place, few), {}), texts.filter(object_id__in=few)
    if pattern not in found:
        found.update(_read_texts(texts, [one for one in dict.fromkeys((pattern, *wanted)) if one not in found], named))
    return found[pattern]


def _texts_database():
    from dlux.models import FileText

    return FileText.all_objects.all().db


def _current_texts(model, fields, **more):
    from django.contrib.contenttypes.models import ContentType

    from dlux.models import FileText

    return FileText.all_objects.filter(
        content_type=ContentType.objects.get_for_model(model), field_name__in=fields,
        is_current=True, status='done', deleted_at__isnull=True, **more)


def _read_texts(texts, patterns, named=None):
    """``{pattern: keys}``, in the SQL of PostgreSQL. ``named`` are the ids of the texts that can hold a pattern."""
    from django.db.models import TextField, Value
    from django.db.models.functions import Concat

    ids = [named and named[pattern] for pattern in patterns]
    if None not in ids:
        texts = texts.filter(PkIn(set().union(*ids)))
    found = {pattern: set() for pattern in patterns}
    # Text put together with '' is unpacked once for all patterns; OFFSET 0 keeps the inner query a step of its own.
    try:
        inner, params = texts.order_by().values(
            'id', 'object_id', whole=Concat('text', Value(''), output_field=TextField())).query.get_compiler(texts.db).as_sql()
    except EmptyResultSet:
        return found
    holds = ['t.whole ~* %s' if one is None else 'CASE WHEN t.id = ANY(%s::bigint[]) THEN t.whole ~* %s ELSE false END' for one in ids]
    asked = [value for pattern, one in zip(patterns, ids) for value in ([pattern] if one is None else [one, pattern])]
    with connections[texts.db].cursor() as cursor:
        cursor.execute(f"SELECT t.object_id, {', '.join(holds)} FROM ({inner} OFFSET 0) t", [*asked, *params])
        for key, *hits in cursor:
            for pattern, hit in zip(patterns, hits):
                if hit:
                    found[pattern].add(key)
    return found


def search_q(model, term):
    """``Q`` matching ``model`` rows whose current OCR text contains ``term`` (Arabic-variant aware).

    Empty (matches nothing) when OCR search is off or the model has no OCR field. The text of a
    file that the model hides from the signed-in user is not searched.
    """
    from django.db.models import Exists, OuterRef, Q

    from dlux.utils.arabic import arabic_search_pattern

    pattern, fields = arabic_search_pattern(term), _searched_fields(model)
    if not pattern or not fields:
        return Q(pk__in=[])
    keys = _read_together(model, fields, pattern)
    if keys is not None:
        return Q((_Found if terms_asked_together().searches(model) else PkIn)(keys))
    matches = _current_texts(model, fields, object_id=OuterRef('pk'), text__iregex=pattern)
    known = files.texts_holding([term], matches.db)
    ids = known and known[1][term]
    return Q(Exists(matches if ids is None else matches.filter(PkIn(ids))))
