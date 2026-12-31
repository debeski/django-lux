"""Restoring a system backup, including the wipe-and-load path."""

import io
import json
import os
import posixpath
import secrets
import stat
import tempfile
import zipfile
import zlib
from collections import Counter
from datetime import timedelta
from django.apps import apps
from django.conf import settings
from django.core import serializers
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management.color import no_style
from django.db import connection, transaction
from django.utils import timezone
from packaging.version import InvalidVersion, Version

from ._shared import _dlux_version, _log_system_action, _storage_free_bytes, get_current_migration_state, logger
from .config import _is_user_model, get_system_backup_models, get_system_backup_storage_prefix, models_about_devices
from .chain import resolve_chain_paths, verify_chain_members
from .crypto import decrypt_dlb_to_tempfile, read_dlb_metadata
from .keys import (
    container_key,
    describe_secrets,
    is_container_key,
    is_the_key,
    missing_container_key,
    missing_secrets_key,
)
from ..second_labels import clean_later
from .errors import BackupError
from .reporters import _format_count, format_size


#: A data member that unpacks to this many times its size, and past this size, is not a backup's.
MAX_EXPANSION = 500
MAX_EXPANSION_FROM = 256 * 1024 * 1024
#: Names of files a restore could not put back that its report keeps.
KEPT_FILE_NAMES = 50
#: Rows between two progress reports of one model, and in one batch of the activity log.
ROWS_AT_ONCE = 500
#: A restore without a sign of life for this long no longer blocks another one.
RESTORE_STALE_AFTER = timedelta(hours=1)
#: What reading an archive with damaged contents raises.
DAMAGED_CONTENTS = (
    zipfile.BadZipFile, zlib.error, serializers.base.DeserializationError, KeyError, AttributeError, TypeError,
    json.JSONDecodeError, UnicodeDecodeError, RecursionError, ValidationError, EOFError,
)


def _damaged_contents():
    return BackupError(
        "sysrestore_error_contents", "Nothing was restored: the contents of this backup file are damaged",
    )


def _read_manifest(zf):
    """The archive's manifest, refused unless it has the shape every reader takes for granted."""
    try:
        manifest = json.loads(zf.read("manifest.json"))
    except DAMAGED_CONTENTS:
        raise _damaged_contents() from None
    if not isinstance(manifest, dict) or not all(
        isinstance(manifest.get(name) or [], list)
        and all(isinstance(entry, dict) for entry in manifest.get(name) or [])
        for name in ("models", "files")
    ):
        raise _damaged_contents()
    for info in zf.infolist():
        if (info.filename.endswith(".json") and info.file_size > MAX_EXPANSION_FROM
                and info.file_size > MAX_EXPANSION * max(info.compress_size, 1)):
            raise _damaged_contents()
    return manifest


def _is_newer(version, other):
    try:
        return Version(version) > Version(other)
    except InvalidVersion:
        return False


def _rows(zf, member, model):
    """The rows in ``member``; one of another model is not a backup's."""
    try:
        with zf.open(member) as raw:
            text = io.TextIOWrapper(raw, encoding="utf-8")
            for item in serializers.deserialize("json", text, handle_forward_references=True):
                if item.object._meta.concrete_model is not model._meta.concrete_model:
                    raise _damaged_contents()
                yield item
    except DAMAGED_CONTENTS as exc:
        if isinstance(exc.__cause__, FieldDoesNotExist):
            made_on = str(_read_manifest(zf).get("dlux_version") or "")
            if model._meta.app_label == "dlux" and _is_newer(made_on, _dlux_version()):
                raise BackupError(
                    "sysrestore_error_newer_version",
                    "Nothing was restored: this backup was made on DjangoLux {backup_version}, which is newer than the "
                    "{current_version} this system runs. Update this system to {backup_version}, then restore again",
                    backup_version=made_on, current_version=_dlux_version(),
                ) from exc
            raise  # another schema, restored on purpose: the field's name is the answer
        logger.exception("The backup member %s cannot be read", member)
        raise _damaged_contents() from None


def build_migration_report(manifest):
    """Compare the backup's migration state against this instance's."""
    backup_state = set(manifest.get("migration_state") or [])
    current_state = set(get_current_migration_state())
    return {
        "match": backup_state == current_state,
        "missing_on_target": sorted(backup_state - current_state),
        "extra_on_target": sorted(current_state - backup_state),
        "backup_dlux_version": manifest.get("dlux_version"),
        "current_dlux_version": _dlux_version(),
    }


def restore_error_message(exc):
    """The failure text a restore row stores, in the operator's language."""
    if isinstance(exc, BackupError):
        return exc.translated()
    from ..translations import get_strings

    return get_strings().get(
        "sysrestore_error_unexpected", "The restore stopped with an unexpected error: {error}",
    ).format(error=str(exc) or exc.__class__.__name__)


def migration_mismatch_message(report):
    """Why a restore was refused for its schema, and the two ways forward.

    Rolling back an update moves code only, so the database keeps the newer
    release's migrations and the pre-update backup no longer matches.
    """
    from ..translations import get_strings

    strings = get_strings()
    missing = list(report.get("missing_on_target") or [])
    extra = list(report.get("extra_on_target") or [])
    examples = (missing + extra)[:3]
    return strings.get(
        "sysrestore_migration_mismatch_error",
        "The backup's database schema does not match this system's (backup taken on DjangoLux "
        "{backup_version}, this system runs {current_version}): {missing} migration(s) only in the "
        "backup and {extra} only here, such as {examples}. Rolling back an update changes code only "
        "and never reverses migrations. Either update this system to the backup's version and "
        "restore again, or restore with \u201c{override}\u201d.",
    ).format(
        backup_version=report.get("backup_dlux_version") or "?",
        current_version=report.get("current_dlux_version") or "?",
        missing=len(missing),
        extra=len(extra),
        examples=", ".join(examples) or "-",
        override=str(strings.get("sysrestore_ignore_mismatch") or "Ignore version mismatch").strip().rstrip(".\u06d4"),
    )


def _models_in_scope(manifest):
    """Models a restore replaces.

    A full backup replaces every backed-up model (one that has no rows in the
    archive is emptied). A portable backup carries no Dlux system data, so only
    the models it lists are replaced and this system's settings, logs and
    notifications are kept.
    """
    if manifest.get("system_data_included", True):
        return get_system_backup_models()
    listed = {entry.get("model") for entry in manifest.get("models") or []}
    return [
        model for model in get_system_backup_models()
        if model._meta.label_lower in listed
    ]


def _reconcile_kept_references(models_restored):
    """Repair rows a portable restore kept that point into replaced tables.

    Restored rows keep their backup primary keys, so on the system the backup
    came from nothing dangles. Restored somewhere else, a kept profile or
    notification may name a user the backup does not have: nullable links are
    cleared, required ones lose their row, so the restore can commit instead of
    failing its constraint check.
    """
    restored = set(models_restored)
    kept = [model for model in get_system_backup_models() if model not in restored]
    for model in kept:
        manager = model._base_manager
        for field in model._meta.concrete_fields:
            target = getattr(field, "related_model", None)
            if not field.is_relation or target not in restored:
                continue
            valid = target._base_manager.values(field.target_field.attname)
            dangling = manager.exclude(**{f"{field.attname}__isnull": True}).exclude(
                **{f"{field.attname}__in": valid},
            )
            if field.null:
                dangling.update(**{field.attname: None})
            else:
                dangling.delete()
        for field in model._meta.many_to_many:
            through = field.remote_field.through
            if not through._meta.auto_created or field.related_model not in restored:
                continue
            target_fk = field.m2m_reverse_field_name()
            valid = field.related_model._base_manager.values("pk")
            through._base_manager.exclude(**{f"{target_fk}__in": valid}).delete()


def _zip_data_member(zf, model):
    name = f"data/{model._meta.app_label}/{model._meta.model_name}.json"
    try:
        zf.getinfo(name)
    except KeyError:
        return None
    return name


def _delete_model_rows_sql(model):
    return f"DELETE FROM {connection.ops.quote_name(model._meta.db_table)}"


def _delete_auto_m2m_rows(cursor, models_to_restore):
    """Clear implicit M2M tables so stale links cannot survive a restore."""
    seen = set()
    for model in models_to_restore:
        for field in model._meta.many_to_many:
            through = field.remote_field.through
            if not through._meta.auto_created or through._meta.db_table in seen:
                continue
            seen.add(through._meta.db_table)
            through_table = connection.ops.quote_name(through._meta.db_table)
            cursor.execute(f"DELETE FROM {through_table}")


def _current_superuser_passwords():
    User = apps.get_model(settings.AUTH_USER_MODEL)
    return dict(User._default_manager.filter(is_superuser=True).values_list(User.USERNAME_FIELD, "password"))


def _apply_superuser_password_policy(deserialized, current_passwords):
    obj = deserialized.object
    if not _is_user_model(obj.__class__) or not getattr(obj, "is_superuser", False):
        return
    username = getattr(obj, obj.USERNAME_FIELD)
    current_password = current_passwords.get(username)
    if current_password:
        obj.password = current_password
    else:
        obj.set_unusable_password()


def _deleted_member(zf, model):
    name = f"deleted/{model._meta.app_label}/{model._meta.model_name}.json"
    try:
        zf.getinfo(name)
    except KeyError:
        return None
    return name


def _delete_rows(cursor, model, models_to_restore, pks):
    """Raw-delete ``pks`` of ``model`` and their implicit M2M links.

    Raw on purpose: an increment's deletions are the exact rows gone at that
    point, cascades included, so ORM cascades would only delete rows a later
    member still holds.
    """
    pk_column = connection.ops.quote_name(model._meta.pk.column)
    table = connection.ops.quote_name(model._meta.db_table)
    links = []
    for owner in models_to_restore:
        for field in owner._meta.many_to_many:
            through = field.remote_field.through
            if not through._meta.auto_created:
                continue
            if owner is model:
                links.append((through._meta.db_table, field.m2m_column_name()))
            if field.related_model is model:
                links.append((through._meta.db_table, field.m2m_reverse_name()))
    for start in range(0, len(pks), 500):
        chunk = pks[start:start + 500]
        placeholders = ", ".join(["%s"] * len(chunk))
        for through_table, column in links:
            cursor.execute(
                f"DELETE FROM {connection.ops.quote_name(through_table)} "
                f"WHERE {connection.ops.quote_name(column)} IN ({placeholders})",
                chunk,
            )
        cursor.execute(f"DELETE FROM {table} WHERE {pk_column} IN ({placeholders})", chunk)


def _apply_increment(zf, models_to_restore, current_superuser_passwords, deferred, counts):
    """Delete the rows gone since the increment's parent, then upsert its changed rows.

    In this order over all models: a row deleted and made again has a new key and the old unique values.
    """
    for model in models_to_restore:
        gone = _deleted_member(zf, model)
        if gone is not None:
            pks = [model._meta.pk.to_python(value) for value in json.loads(zf.read(gone))]
            if pks:
                with connection.cursor() as cursor:
                    _delete_rows(cursor, model, models_to_restore, pks)
    for model in models_to_restore:
        member = _zip_data_member(zf, model)
        if member is not None:
            loaded = 0
            for obj in _rows(zf, member, model):
                _apply_superuser_password_policy(obj, current_superuser_passwords)
                # Deserialized saves are raw: UPDATE by primary key, INSERT
                # when the row is new, so a changed row simply replaces.
                obj.save()
                if getattr(obj, "deferred_fields", None):
                    deferred.append(obj)
                loaded += 1
            counts[model._meta.label_lower] = counts.get(model._meta.label_lower, 0) + loaded


def check_restore_keys(metadata, *, old_key="", clear_secrets=False):
    """Refuse a restore that lacks the other server's key, before anything is read or replaced.

    Only a header that names its keys can be judged; an older backup is left to
    the decryption and to the check inside the restore's transaction.
    """
    container, secrets = missing_container_key(metadata), missing_secrets_key(metadata)
    if old_key:
        if container and is_the_key(metadata, old_key) and not is_container_key(metadata, old_key):
            raise BackupError(
                "sysrestore_error_other_of_the_two",
                "That is the other key of that server. This backup needs its {name}",
                name=container,
            )
        if (container or secrets) and is_the_key(metadata, old_key) is False:
            raise BackupError(
                "sysrestore_error_not_that_key",
                "The key you entered is not the {name} of the server that made this backup",
                name=container or secrets,
            )
        return
    if container:
        raise BackupError(
            "sysrestore_error_other_key",
            "This backup was made with another {name}. Enter the key of the server that made it",
            name=container,
        )
    if secrets and not clear_secrets:
        raise BackupError(
            "sysrestore_error_secrets_key",
            "The two-factor, mail and sign-in secrets in this backup are locked with another {name}. Enter the key "
            "of the server that made it, or choose to restore without those secrets",
            name=secrets,
        )


def _decrypt_member(stream, metadata, *, passphrase, old_key, on_chunk):
    """``decrypt_dlb_to_tempfile``, telling a damaged file from another key where the header can."""
    try:
        return decrypt_dlb_to_tempfile(stream, passphrase=passphrase, old_key=old_key, on_chunk=on_chunk)
    except BackupError as exc:
        if exc.key != "sysrestore_error_wrong_key" or not container_key(metadata) or not metadata.get("keys"):
            raise
        if missing_container_key(metadata) and not is_container_key(metadata, old_key):
            raise
        raise BackupError(
            "sysrestore_error_damaged",
            "This backup file is damaged: the key is right, but the contents do not match it",
        ) from None


def _adopt_restored_secrets(models, *, old_key, clear_secrets):
    """Lock the restored secrets with this deployment's key, inside the restore's transaction."""
    from ..sealing import adopt_secrets

    result = adopt_secrets(
        old_keys=(old_key,) if old_key else (),
        models={model._meta.label_lower for model in models},
        clear=clear_secrets,
    )
    if result["unreadable"] and not clear_secrets:
        raise BackupError(
            "sysrestore_error_secrets_locked",
            "Nothing was restored: no key here opens {secrets}. Enter the key of the server that made the backup, "
            "or choose to restore without those secrets",
            secrets=describe_secrets(result["unreadable"]),
        )
    return {"moved": len(result["moved"]), "cleared": dict(Counter(result["unreadable"]))}


def _insert_rows(model, rows):
    """Store deserialized ``rows``, whose keys are known, as they are.

    Not with ``bulk_create()``, which sets ``auto_now`` times anew. A row whose key
    is there already, written by something else since the wipe, is replaced.
    """
    there = set(model._base_manager.using(connection.alias).filter(
        pk__in=[row.object.pk for row in rows],
    ).values_list("pk", flat=True))
    for row in rows:
        if row.object.pk in there:
            row.save()
    objects = [row.object for row in rows if row.object.pk not in there]
    if not objects:
        return
    fields = [field for field in model._meta.local_concrete_fields if not field.generated]
    at_once = max(connection.ops.bulk_batch_size(fields, objects), 1)
    for start in range(0, len(objects), at_once):
        model._base_manager._insert(
            objects[start:start + at_once], fields=fields, using=connection.alias, raw=True,
        )


def _wipe_and_load(zf, models_to_restore, reporter=None, *, span=(35, 70), partial=False, increments=(), after_load=None):
    """Replace every restorable model's rows with the backup contents.

    Runs inside one transaction with FK checks deferred/disabled, so neither
    the wipe nor the load order matters; integrity is verified before commit.

    ``reporter`` progress spans ``span`` and is mirrored through the cache,
    because a row written from inside this transaction stays invisible to the
    polling web process until the whole load commits.

    ``increments`` are the open archives of a chain's later members, applied in
    order after the base inside the same transaction, so a chain restore
    commits as a whole or not at all. ``after_load`` runs inside it too, once
    every row is in place.
    """
    from ..auth.linked_devices import after_restore as lock_restored_devices
    from .. import text_index
    from ..signals import suspend_dlux_signals
    from ..utils.backup_progress import NullRestoreReporter
    from ..translations import get_strings

    if reporter is None:
        reporter = NullRestoreReporter()
    strings = get_strings()
    stage = "database"
    span_start, span_end = span
    total_models = max(len(models_to_restore), 1)
    counts = {}
    current_superuser_passwords = _current_superuser_passwords()
    ActivityLog = apps.get_model("dlux", "ActivityLog")
    with suspend_dlux_signals():
        with transaction.atomic():
            if connection.vendor == "postgresql":
                # Without a worker the restore runs in a web process, whose lock waits are cut short.
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = 0")
            with connection.constraint_checks_disabled():
                reporter.checkpoint(
                    span_start,
                    strings.get("sysrestore_stage_wiping", "Clearing current data..."),
                    stage=stage,
                )
                for index in (text_index.files, text_index.labels):
                    if any(model._meta.label == index.model for model in models_to_restore):
                        # Row by row it would cost more than making it anew, which the worker does.
                        index.drop(connection.alias)
                with connection.cursor() as cursor:
                    # These rows FK to users (which are being replaced) but are
                    # excluded from the payload — clear them so no dangling refs remain.
                    not_in_payload = [apps.get_model("dlux", name) for name in ("ReportBackup", "ClientGrant")]
                    not_in_payload += [
                        model for model in reversed(models_about_devices()) if model not in models_to_restore]
                    _delete_auto_m2m_rows(cursor, [*not_in_payload, *models_to_restore])
                    for model in not_in_payload:
                        cursor.execute(_delete_model_rows_sql(model))
                    for model in reversed(models_to_restore):
                        cursor.execute(_delete_model_rows_sql(model))
                deferred = []
                load_start = span_start + 2
                load_span = max(span_end - load_start, 1)
                loading_label = strings.get("sysrestore_stage_loading", "Restoring")
                for index, model in enumerate(models_to_restore):
                    reporter.tick(
                        load_start + int((index / total_models) * load_span),
                        f"{loading_label} {model._meta.verbose_name} ({index + 1}/{total_models})",
                        stage=stage,
                    )
                    member = _zip_data_member(zf, model)
                    if member is None:
                        counts[model._meta.label_lower] = 0
                        continue
                    loaded = 0
                    # A signal handler of the project may have made rows since the wipe. Only without
                    # any is the UPDATE that a save tries first sure to find nothing.
                    emptied = not model._base_manager.using(connection.alias).exists()
                    waiting = []
                    for obj in _rows(zf, member, model):
                        _apply_superuser_password_policy(obj, current_superuser_passwords)
                        if model is ActivityLog:
                            waiting.append(obj)
                        else:
                            obj.save(force_insert=emptied)
                        if getattr(obj, "deferred_fields", None):
                            deferred.append(obj)
                        loaded += 1
                        if loaded % ROWS_AT_ONCE == 0:
                            if waiting:
                                _insert_rows(model, waiting)
                                waiting = []
                            reporter.tick(
                                load_start + int((index / total_models) * load_span),
                                f"{loading_label} {model._meta.verbose_name} "
                                f"({_format_count(loaded)})",
                                stage=stage,
                            )
                    if waiting:
                        _insert_rows(model, waiting)
                    counts[model._meta.label_lower] = loaded
                reporter.checkpoint(
                    span_end - 1,
                    strings.get("sysrestore_stage_integrity", "Verifying integrity..."),
                    stage=stage,
                )
                for position, increment in enumerate(increments, start=1):
                    reporter.tick(
                        span_end - 2,
                        strings.get(
                            "sysrestore_stage_increment", "Applying increment {done} of {total}...",
                        ).format(done=position, total=len(increments)),
                        stage=stage,
                    )
                    _apply_increment(increment, models_to_restore, current_superuser_passwords, deferred, counts)
                for obj in deferred:
                    obj.save_deferred_fields()
                if partial:
                    _reconcile_kept_references(models_to_restore)
                lock_restored_devices()
                if after_load is not None:
                    after_load()
                table_names = [model._meta.db_table for model in models_to_restore]
                connection.check_constraints(table_names=table_names)
    # Outside the transaction: bring PK sequences in line with the restored ids.
    reset_sql = connection.ops.sequence_reset_sql(no_style(), models_to_restore)
    if reset_sql:
        with connection.cursor() as cursor:
            for statement in reset_sql:
                cursor.execute(statement)
    return counts


def _file_entries(manifest):
    return [
        (str(entry["path"]), str(entry["name"])) for entry in manifest.get("files") or []
        if entry.get("path") and entry.get("name")
    ]


def _backup_folders():
    """The folders that hold backups. Read once per restore: the settings are built anew on every read here."""
    return tuple(f"{folder.strip('/')}/" for folder in ("dlux_backups", get_system_backup_storage_prefix()))


def _is_backup_file(name, backup_folders):
    """Does ``name`` lie in a folder that holds backups? No backup carries another one."""
    return (posixpath.normpath(name.replace("\\", "/")) + "/").startswith(backup_folders)


_DISK_BLOCK = 4096


def _on_disk(size):
    """What a file of ``size`` bytes takes up: a disk fills in whole blocks."""
    return -(-size // _DISK_BLOCK) * _DISK_BLOCK


def _space_given_back(target, written, links):
    """Bytes that replacing ``target`` frees: none while another hard link still holds the content."""
    if target in written:
        return written[target]
    try:
        there = os.lstat(target)
    except OSError:
        return 0
    if not stat.S_ISREG(there.st_mode):
        return 0
    links[there.st_dev, there.st_ino] += 1
    return _on_disk(there.st_size) if links[there.st_dev, there.st_ino] == there.st_nlink else 0


def _ensure_space_for_files(archives, manifests):
    """Refuse, before anything is replaced, a restore whose files cannot fit.

    Follows the restore in its own order: each file is written beside the one it
    replaces, so what counts is the most the volume holds at any moment.
    """
    used, most, folders, made = Counter(), Counter(), {}, set()
    written, links, backup_folders = {}, Counter(), _backup_folders()
    for zf, manifest in zip(archives, manifests):
        sizes = {info.filename: info.file_size for info in zf.infolist()}
        for path, name in _file_entries(manifest):
            if path not in sizes or _is_backup_file(name, backup_folders):
                continue
            try:
                folder, base = os.path.split(default_storage.path(name))
            except (NotImplementedError, AttributeError, ValueError):
                return
            if folder not in folders:
                real = there = os.path.realpath(folder)
                missing = set()
                while not os.path.isdir(there) and os.path.dirname(there) != there:
                    missing.add(there)
                    there = os.path.dirname(there)
                volume = os.stat(there).st_dev
                folders[folder] = (real, volume, name)
                used[volume] += len(missing - made) * _DISK_BLOCK
                made |= missing
            real, volume, _ = folders[folder]
            target, size = os.path.join(real, base), _on_disk(sizes[path])
            used[volume] += size
            most[volume] = max(most[volume], used[volume])
            used[volume] -= _space_given_back(target, written, links)
            written[target] = size
    for _, volume, name in folders.values():
        needed, free = most[volume], _storage_free_bytes(name)
        if free is not None and free < needed:
            raise BackupError(
                "sysrestore_error_no_space",
                "Nothing was restored: the files in this backup need {needed} more and {free} is free. Free some "
                "space, then restore again",
                needed=format_size(needed), free=format_size(free),
            )


def _replace_file(zf, archive_path, name):
    """Put one archived file in place. The one that is there stays until the new one is whole."""
    try:
        target = default_storage.path(name)
    except (NotImplementedError, AttributeError):
        # No path to swap: read the member to its end first, which also checks it.
        with tempfile.TemporaryFile() as whole, zf.open(archive_path) as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                whole.write(chunk)
            whole.seek(0)
            if default_storage.exists(name):
                default_storage.delete(name)
            default_storage.save(name, File(whole))
        return
    folder, _, base = name.rpartition("/")
    beside = f".restoring-{secrets.token_hex(6)}{posixpath.splitext(base)[1]}"
    beside = f"{folder}/{beside}" if folder else beside
    try:
        with zf.open(archive_path) as source:
            beside = default_storage.save(beside, File(source))
        os.replace(default_storage.path(beside), target)
    except BaseException:
        if default_storage.exists(beside):
            default_storage.delete(beside)
        raise


def _restore_files(zf, manifest, reporter=None, *, span=(70, 92)):
    """Restore the archive's files. Returns ``(restored count, names that failed)``."""
    from ..utils.backup_progress import NullRestoreReporter
    from ..translations import get_strings

    if reporter is None:
        reporter = NullRestoreReporter()
    strings = get_strings()
    entries = _file_entries(manifest)
    total = max(len(entries), 1)
    span_start, span_end = span
    span_width = max(span_end - span_start, 1)
    label = strings.get("sysrestore_stage_files", "Restoring files")
    reporter.checkpoint(
        span_start,
        f"{label} (0/{_format_count(len(entries))})",
        stage="files",
    )
    restored, failed, backup_folders = 0, [], _backup_folders()
    for index, (archive_path, storage_name) in enumerate(entries):
        try:
            if _is_backup_file(storage_name, backup_folders):
                raise ValueError("a backup does not hold other backups")
            _replace_file(zf, archive_path, storage_name)
            restored += 1
        except Exception:
            logger.exception("Failed to restore backup file %s", storage_name)
            failed.append(storage_name)
        reporter.tick(
            span_start + int(((index + 1) / total) * span_width),
            f"{label} ({_format_count(index + 1)}/{_format_count(len(entries))})",
            stage="files",
        )
    return restored, failed


def fail_lost_system_restore(restore_pk):
    """Fail a restore whose task-worker run was lost with its worker. Returns whether a row was failed.

    The data load is one transaction, so a worker that died inside it changed
    nothing; one that died while copying files may have restored some of them.
    """
    SystemRestore = apps.get_model("dlux", "SystemRestore")
    restore = SystemRestore.objects.filter(
        pk=restore_pk, status__in=(SystemRestore.STATUS_PENDING, SystemRestore.STATUS_RUNNING),
    ).first()
    if restore is None:
        return False
    from ..db_outage import clear_restore_in_progress
    from ..translations import get_strings
    from ..utils.backup_progress import finish_restore_progress, read_restore_progress

    # The row's own progress is the last one committed before the database
    # phase; the live figures are in the cache mirror.
    live = read_restore_progress(restore)
    restore.progress_percent = live["progress_percent"]
    restore.progress_message = live["progress_message"][:SystemRestore._meta.get_field("progress_message").max_length]
    restore.stage = live["stage"]
    restore.error = get_strings().get(
        "sysrestore_worker_lost_error",
        "The task worker stopped during this restore at {percent}%. Check the data before relying on it, "
        "and run the restore again if it is incomplete.",
    ).format(percent=restore.progress_percent)[:1000]
    restore.status = SystemRestore.STATUS_FAILED
    restore.completed_at = timezone.now()
    restore.save(update_fields=["status", "completed_at", "error", "progress_percent", "progress_message", "stage"])
    clear_restore_in_progress()
    logger.warning("System restore pk=%s was lost with its task worker at %s%%.", restore.pk, restore.progress_percent)
    finish_restore_progress(restore, success=False, error=restore.error)
    return True


def other_active_restore(restore_pk=None, *, lock=False):
    """A restore other than ``restore_pk`` that is running, or waiting to, and gave a recent sign of life."""
    from ..utils.backup_progress import read_restore_progress

    SystemRestore = apps.get_model("dlux", "SystemRestore")
    active = SystemRestore.objects.filter(
        status__in=(SystemRestore.STATUS_PENDING, SystemRestore.STATUS_RUNNING),
    ).order_by("pk")
    for restore in active.select_for_update() if lock else active:
        if restore.pk == restore_pk:
            continue
        if restore_pk is not None and restore.status == SystemRestore.STATUS_PENDING:
            continue
        if (restore.seconds_since_signal() < RESTORE_STALE_AFTER.total_seconds()
                or read_restore_progress(restore)["progress_percent"] > restore.progress_percent):
            return restore
    return None


def _claim(restore):
    """Mark ``restore`` running, or raise when another one is."""
    with transaction.atomic():
        if other_active_restore(restore.pk, lock=True) is not None:
            raise BackupError(
                "sysrestore_error_already_running", "Another restore is running. Wait until it has finished",
            )
        restore.status = restore.STATUS_RUNNING
        restore.started_at = timezone.now()
        restore.save(update_fields=["status", "started_at"])


def run_system_restore(restore_pk, passphrase=None, *, old_key="", clear_secrets=False):
    """Task-or-inline runner that fully replaces system data from an .dlb file.

    ``old_key`` is the key of the server that made the backup, used for this run
    only. ``clear_secrets`` restores without the secrets no key opens; without
    it such a backup is refused and nothing changes.
    """
    old_key = str(old_key or "").strip()
    SystemRestore = apps.get_model("dlux", "SystemRestore")
    restore = SystemRestore.objects.filter(pk=restore_pk).first()
    if restore is None or restore.status != SystemRestore.STATUS_PENDING:
        return restore
    from ..utils.backup_progress import RestoreReporter, finish_restore_progress
    from ..translations import get_strings
    try:
        _claim(restore)
    except BackupError as exc:
        restore.status = SystemRestore.STATUS_FAILED
        restore.completed_at = timezone.now()
        restore.error = exc.translated()
        restore.save(update_fields=["status", "completed_at", "error"])
        finish_restore_progress(restore, success=False, error=restore.error)
        return restore
    strings = get_strings()
    reporter = RestoreReporter(restore)
    try:
        if not restore.backup_file_path or not default_storage.exists(restore.backup_file_path):
            raise BackupError("sysrestore_error_file_missing", "Backup file not found in storage")
        reporter.checkpoint(
            2,
            strings.get("sysrestore_stage_reading", "Reading the backup file..."),
            stage=SystemRestore.STAGE_READING,
        )
        with default_storage.open(restore.backup_file_path, "rb") as fh:
            target_meta = read_dlb_metadata(fh)
        check_restore_keys(target_meta, old_key=old_key, clear_secrets=clear_secrets)
        member_paths = resolve_chain_paths(restore.backup_file_path, target_meta)
        sizes = []
        for path in member_paths:
            try:
                sizes.append(default_storage.size(path))
            except Exception:
                sizes.append(0)
        container_size = sum(sizes)
        decrypt_label = strings.get("sysrestore_stage_decrypting", "Decrypting")
        total_label = format_size(container_size) if container_size else ""
        done_before = [0]

        def _on_decrypt(consumed):
            consumed += done_before[0]
            if container_size:
                percent = 3 + int(min(consumed / container_size, 1.0) * 27)
                message = f"{decrypt_label} {format_size(consumed)} / {total_label}"
            else:
                percent = 15
                message = f"{decrypt_label} {format_size(consumed)}"
            reporter.tick(percent, message, stage=SystemRestore.STAGE_DECRYPTING)

        temps, archives, headers = [], [], []
        try:
            for path, size in zip(member_paths, sizes):
                with default_storage.open(path, "rb") as fh:
                    metadata, zip_tmp = _decrypt_member(
                        fh, read_dlb_metadata(fh), passphrase=passphrase, old_key=old_key, on_chunk=_on_decrypt,
                    )
                temps.append(zip_tmp)
                headers.append(metadata)
                try:
                    archives.append(zipfile.ZipFile(zip_tmp))
                except zipfile.BadZipFile:
                    raise _damaged_contents() from None
                done_before[0] += size
            reporter.checkpoint(
                32,
                strings.get("sysrestore_stage_manifest", "Checking the backup contents..."),
                stage=SystemRestore.STAGE_READING,
            )
            manifests = [_read_manifest(zf) for zf in archives]
            verify_chain_members(headers, manifests)
            base_manifest = manifests[0]
            migration_report = build_migration_report(base_manifest)
            report = {"metadata": target_meta, "migrations": migration_report, "chain_members": len(archives)}
            base_state = sorted(base_manifest.get("migration_state") or [])
            if any(sorted(item.get("migration_state") or []) != base_state for item in manifests[1:]):
                raise BackupError(
                    "sysrestore_error_chain_schema_change",
                    "The backup chain spans a schema change and cannot be restored as one",
                )
            if not migration_report["match"] and not restore.ignore_version_mismatch:
                restore.report = report
                restore.status = SystemRestore.STATUS_FAILED
                restore.completed_at = timezone.now()
                restore.error = migration_mismatch_message(migration_report)[:1000]
                restore.save(update_fields=["report", "status", "completed_at", "error"])
                finish_restore_progress(restore, success=False, error=restore.error)
                return restore
            _ensure_space_for_files(archives, manifests)
            models_to_restore = _models_in_scope(base_manifest)
            # From here until the restore ends, its transaction holds locks most
            # pages wait on: those requests get a 503 instead of hanging.
            reporter.close_site()
            def adopt():
                report["secrets"] = _adopt_restored_secrets(
                    models_to_restore, old_key=old_key, clear_secrets=clear_secrets,
                )

            counts = _wipe_and_load(
                archives[0], models_to_restore, reporter,
                partial=not base_manifest.get("system_data_included", True),
                increments=archives[1:],
                after_load=adopt,
            )
            files_restored, files_failed = 0, []
            width = 22 / len(archives)
            for position, (zf, manifest) in enumerate(zip(archives, manifests)):
                restored, failed = _restore_files(
                    zf, manifest, reporter,
                    span=(70 + int(position * width), 70 + int((position + 1) * width)),
                )
                files_restored += restored
                files_failed += failed
            report["restored_rows"] = sum(counts.values())
            report["restored_models"] = len(counts)
            report["restored_files"] = files_restored
            report["failed_files"] = len(files_failed)
            report["failed_file_names"] = files_failed[:KEPT_FILE_NAMES]
        finally:
            for zf in archives:
                zf.close()
            for tmp in temps:
                tmp.close()
        reporter.checkpoint(
            95,
            strings.get("sysrestore_stage_finalizing", "Clearing caches and sessions..."),
            stage=SystemRestore.STAGE_FINALIZING,
        )
        # Restored data invalidates every cached artifact: sessions (all users
        # must sign back in with restored credentials), the SystemSettings
        # singleton, sidebar caches, and content-type caches.
        from django.contrib.contenttypes.models import ContentType
        from django.core.cache import cache
        from ..cache_sessions import clear_session_rows
        ContentType.objects.clear_cache()
        clear_session_rows()
        cache.clear()
        restore.report = report
        restore.status = SystemRestore.STATUS_COMPLETED
        restore.completed_at = timezone.now()
        restore.error = ""
        restore.save()
        _log_system_action(restore.requested_by_username, "RESTORE", {
            "kind": "system_restore",
            "rows": report.get("restored_rows"),
            "files": report.get("restored_files"),
            "failed_files": report.get("failed_files"),
            "backup_created_at": target_meta.get("created_at"),
            "chain_members": report.get("chain_members", 1),
            "other_server_key": bool(old_key),
            "secrets_cleared": sum((report.get("secrets") or {}).get("cleared", {}).values()),
        })
        finish_restore_progress(restore, success=True)
        # Texts of records that the backup does not have, or has with another original.
        clean_later()
    except Exception as exc:
        logger.exception("System restore pk=%s failed", restore_pk)
        restore.status = SystemRestore.STATUS_FAILED
        restore.completed_at = timezone.now()
        restore.error = restore_error_message(exc)[:1000]
        restore.save(update_fields=["status", "completed_at", "error"])
        finish_restore_progress(restore, success=False, error=restore.error)
    finally:
        reporter.open_site()
    return restore
