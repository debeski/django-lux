from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from packaging.version import InvalidVersion, Version

from django.apps import apps
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import RunActiveError, UpdaterError, get_baked_version
from . import channel, check_policy, shared_files
from . import policy as update_policy
from .. import sealing
from .manifest import package_release_notes, release_notes
from .runtime import RuntimeStore


logger = logging.getLogger("dlux.updater")

# How long a run handed to Composer may sit unacknowledged. Its work is bounded
# (download, swap, restart, health wait); past this, nothing is coming.
PACKAGE_HANDOFF_TIMEOUT = timedelta(minutes=30)
#: How long after a Composer update the card waits for the agent's next report.
COMPOSER_REPORT_WAIT = timedelta(minutes=3)
#: Free space an inline update needs on the runtime volume before it is handed over:
#: the wheel, its unpacked copy and Composer's status and acknowledgement.
RUNTIME_MIN_FREE_BYTES = 32 * 1024 * 1024
#: Below this the volume is full: Composer can write neither its status nor its ack.
RUNTIME_FULL_BYTES = 1024 * 1024
#: How long a hand-off waits on a full volume before it is failed.
RUNTIME_FULL_GRACE = timedelta(minutes=2)


def runtime_free_bytes(store):
    """Free bytes on the runtime volume, or None when it cannot be measured."""
    try:
        return shutil.disk_usage(store.root).free
    except OSError:
        return None


def runtime_space_problem(store, minimum=RUNTIME_MIN_FREE_BYTES):
    """Why the runtime volume is too full to stage a release, or ""."""
    free = runtime_free_bytes(store)
    if free is None or free >= minimum:
        return ""
    return (
        f"The DjangoLux runtime volume has {free // (1024 * 1024)} MB free; an inline update "
        f"needs at least {minimum // (1024 * 1024)} MB to stage a release. Free space on the "
        "volume (old releases/ and leftovers in staging/), then try again."
    )
# How long a success ack may wait for web and worker to report the new release.
HANDOFF_VERIFY_WINDOW = timedelta(minutes=3)
WEB_PROBE_TIMEOUT_SECONDS = 5
# Starts the degraded reason reconcile records while the image is below the
# active release's floor, so reconcile knows the mark is its own to clear.
IMAGE_FLOOR_REASON_PREFIX = "Image below the release floor: "
# Written by reconcile before 1.16.3 when a volume release had no recorded wheel.
# Volume degrades stay sticky, so a newer reconcile clears this one reason itself
# once the active release is staged and verifies.
LEGACY_UNRECONSTRUCTABLE_REASON = "The active release cannot be reconstructed from verified metadata."

TERMINAL_STATUSES = frozenset({"completed", "failed", "rolled_back"})
# The state tick runs every few seconds; the writer's report is only rewritten
# once a minute, and counts as gone after ten.
WORKER_REPORT_MIN_INTERVAL = 60
WORKER_REPORT_STALE_AFTER = 600
SECRETS_KEY_FILENAME = "secrets-key.json"
INTERRUPTED_BACKUP = (
    "The worker stopped while this update was being prepared, before anything was changed. Start the update again."
)
_SECRET_KEY_PATTERN = r"[A-Za-z0-9_.-]*(?:password|secret|token|authorization|dlux_key)[A-Za-z0-9_.-]*"
_SECRET_VALUE_PATTERN = r'''(?:(?:bearer|basic)\s+\S+|"(?:\\.|[^"])*"|'(?:\\.|[^'])*'|[^\s,;]+)'''
SECRET_RE = re.compile(
    rf'''(?ix)(["']?{_SECRET_KEY_PATTERN}["']?\s*[:=]\s*){_SECRET_VALUE_PATTERN}'''
)
SECRET_FLAG_RE = re.compile(rf"(?i)(--?{_SECRET_KEY_PATTERN}\s+)(\S+)")


def updates_enabled():
    return bool(getattr(settings, "DLUX_INLINE_UPDATES_ENABLED", False))


def local_runtime_volume_problem():
    """Why *this process* cannot write the runtime volume, or "" when it can.

    A pure stat probe — no mkdir — so the panel can call it per request.

    It answers for the calling process only. Since 1.8.0 the web container
    mounts the runtime volume read-only and the task worker owns every write, so a
    failure here is the normal healthy arrangement in web and says nothing about
    whether updates can run. ``runtime_volume_problem()`` is the deployment-wide
    verdict; call this one only when you mean the current process.

    Deliberately NOT a fallback to some other writable directory. The supervisor
    and Composer both resolve releases through the path in
    ``runtime_contract.json``; staging somewhere else would make an update look
    like it worked while nothing ever loaded it.
    """
    root = Path(getattr(settings, "DLUX_UPDATE_RUNTIME_ROOT", "/opt/dlux-runtime")).expanduser()
    probe = root
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if not probe.exists():
        return f"The runtime volume path {root} does not exist and cannot be created."
    if not os.access(probe, os.W_OK):
        return (
            f"The runtime volume at {root} is not writable. Inline updates need a "
            "writable runtime volume; set DLUX_UPDATE_RUNTIME_ROOT, or leave "
            "DLUX_INLINE_UPDATES_ENABLED off outside a Compose deployment."
        )
    return ""


def selected_channel(state=None):
    """The channel this deployment installs from, as recorded by the admin.

    The database column is the record of the administrator's choice; the policy
    file is its published mirror for Composer. They agree in the steady state,
    and when they do not the column wins here — a file that failed to publish
    must not silently change what the UI says the admin chose. The disagreement
    is surfaced through ``channel_status``, not hidden.
    """
    if state is None:
        try:
            state = _state_model().objects.filter(pk=1).only("update_channel").first()
        except Exception:
            return channel.STABLE
    value = str(getattr(state, "update_channel", "") or "").strip().lower()
    return value if value in channel.CHANNELS else channel.STABLE


def channel_status(state=None):
    """Channel fields for the UI: chosen, awaiting the worker, and any error."""
    chosen = selected_channel(state)
    published, error = channel.read_policy()
    pending = ""
    try:
        pending = channel.pending_request()
    except Exception:
        pending = ""
    if not pending and published != chosen:
        # The column moved but the mirror has not caught up. Composer is still
        # resolving against the old channel until it does, so say so.
        pending = chosen
    return {
        "update_channel": chosen,
        "channel_pending": pending if pending != published else "",
        "channel_error": error,
    }


def set_update_channel(new_channel, *, username="", store=None):
    """Record the administrator's channel choice and publish it.

    Callable from either side of the read-only mount. With a store (the worker)
    the policy file is published immediately. Without one (web) the column is the
    whole change: web's runtime mount is read-only, so it writes no file, and the
    worker's reconcile publishes the column; the UI reports the change as pending
    until the published policy matches. Returns the refreshed UI state dict.
    """
    new_channel = channel.normalize_channel(new_channel)
    state = _state_model().load()
    if str(state.update_channel or "") != new_channel:
        state.update_channel = new_channel
        state.save(update_fields=["update_channel", "updated_at"])
        # A queued offer was resolved under the previous channel and may name a
        # release this one does not admit. Drop it rather than let an opt-out
        # leave a prerelease sitting in the Apply button.
        _invalidate_stale_offer(state, new_channel)
    if store is not None:
        channel.publish_policy(store, new_channel, source=f"admin:{username}" if username else "admin")
        channel.clear_request(store)
    return get_ui_state()


def _invalidate_stale_offer(state, new_channel):
    """Forget the answer the previous channel gave.

    The last check named the newest release *that* channel admits, so after a
    switch it answers the old question: an opt-in kept offering the last stable
    while a newer prerelease waited. Clearing ``last_checked_at`` keeps the
    card's Review hidden until a check on the new channel lands, and the
    worker's next tick runs that check. A prerelease offer the new channel does
    not admit is dropped outright, with the reason.
    """
    state.last_checked_at = None
    fields = ["last_checked_at", "updated_at"]
    version = str(state.latest_version or "").strip()
    try:
        offered = Version(version) if version else None
    except InvalidVersion:
        offered = None
    if offered is not None and offered.is_prerelease and not channel.prereleases_allowed(new_channel):
        baseline = state.active_version or state.baked_version
        state.latest_version = baseline
        state.latest_wheel_url = ""
        state.latest_wheel_sha256 = ""
        state.latest_manifest = {}
        state.latest_compatible = False
        state.latest_reason = (
            f"DjangoLux {version} is a prerelease and this deployment is on the "
            "stable channel."
        )
        fields += [
            "latest_version", "latest_wheel_url", "latest_wheel_sha256",
            "latest_manifest", "latest_compatible", "latest_reason",
        ]
    state.save(update_fields=fields)


def reconcile_channel_policy(service):
    """Worker side: apply a pending request, then keep the mirror in step.

    The only writer of the policy file. Runs on the state tick, so a request
    written by web or by Composer's host CLI is picked up within seconds, and a
    policy file that was lost with the volume is republished without anyone
    having to notice.
    """
    store = service.store
    state = _state_model().load()
    requested = channel.pending_request(store)
    if requested:
        request = channel.read_request(store)
        token = str(request.get("token") or "")
        try:
            if str(state.update_channel or "") != requested:
                state.update_channel = requested
                state.save(update_fields=["update_channel", "updated_at"])
                _invalidate_stale_offer(state, requested)
            channel.publish_policy(store, requested, source="request", token=token)
        except Exception as exc:
            channel.write_ack(store, token=token, channel=requested, applied=False, error=str(exc))
            return channel.read_policy(store)[0]
        channel.write_ack(store, token=token, channel=requested, applied=True)
        return requested
    chosen = selected_channel(state)
    published, error = channel.read_policy(store)
    if error or published != chosen:
        channel.publish_policy(store, chosen, source="reconcile")
    return chosen


def queue_ops_run(operation, username="", params=None):
    """Queue a named deployment operation for Composer. Web side: the row only.

    Guarded like ``queue_run``: a usable runtime volume and a live worker, since
    nothing else can hand the request over. One operation at a time — the panel
    is a remote hand on the deployment, and two of them is how an operator ends
    up debugging Composer instead of their stack.
    """
    from . import ops

    operation = ops.normalize_operation(operation)
    params = ops.normalize_params(operation, params)
    allowed, reason = ops.supports(operation, ops.resident_composer_version())
    if not allowed:
        raise UpdaterError(reason)
    if operation == "agent-update" and not update_policy.allows(update_policy.COMPOSER_UPDATE):
        raise UpdaterError(update_policy.refusal(update_policy.COMPOSER_UPDATE))
    problem = runtime_volume_problem()
    if problem:
        raise UpdaterError(problem)
    if worker_report_is_stale():
        raise UpdaterError(
            "The DjangoLux update worker has not reported for over "
            f"{WORKER_REPORT_STALE_AFTER // 60} minutes, so a queued operation would "
            "not be picked up. Check that the worker service (dlux_worker) is running."
        )
    Ops = _ops_model()
    if ops.OPERATIONS[operation]["needs_preview"] and not _latest_preview_digest():
        raise UpdaterError(
            "Preview the repairs first: this applies the change that preview showed, "
            "and there is no preview to apply."
        )
    with transaction.atomic():
        if Ops.objects.select_for_update().filter(is_active=True).exists():
            raise UpdaterError("Another deployment operation is already running.")
        return Ops.objects.create(operation=operation, requested_by_username=username or "", params=params)


def _latest_preview_digest():
    """The digest from the most recent successful preview, or ``""``.

    Read from the preview run's own result. The browser never supplies it, so an
    apply cannot be pointed at a state nobody previewed.
    """
    from . import ops

    Ops = _ops_model()
    # The check carries the dry-run repairs and their digest, so it IS the
    # preview. `check-fix-preview` is still read for a deployment updated from
    # 1.9.2, whose card asked for it separately.
    # A completed apply consumes the preview before it: what it showed is now on
    # disk, so a second apply needs a new check. A failed apply leaves it usable.
    preview = Ops.objects.filter(
        operation__in=("check", "check-fix-preview", "check-fix-apply"), status=Ops.STATUS_COMPLETED,
    ).order_by("-created_at", "-pk").first()
    if preview is None or preview.operation == "check-fix-apply":
        return ""
    try:
        return ops.normalize_digest((preview.result or {}).get(ops.DIGEST_FIELD))
    except UpdaterError:
        return ""


def tick_ops_run(service):
    """Worker side: hand a queued operation over, then finish it from the result.

    Two ticks in the ordinary case — write the request, read the answer — so a
    slow `composer check` never blocks the worker loop that also drains updates.
    """
    from . import ops

    Ops = _ops_model()
    run = Ops.objects.filter(is_active=True).order_by("created_at").first()
    if run is None:
        return None
    store = service.store
    if run.status == Ops.STATUS_QUEUED:
        if run.operation == "agent-update" and not update_policy.allows(update_policy.COMPOSER_UPDATE, store):
            # The policy can tighten while the run waits for a worker: refuse it
            # again at hand-over, as the inline and image paths do.
            run.finish(Ops.STATUS_FAILED, error=update_policy.refusal(update_policy.COMPOSER_UPDATE))
            run.save(update_fields=["status", "is_active", "completed_at", "error"])
            return run
        try:
            ops.write_request(
                store, run.token, run.operation,
                compose_digest=_latest_preview_digest(),
                params=run.params,
            )
        except (UpdaterError, OSError) as exc:
            run.finish(Ops.STATUS_FAILED, error=f"Could not hand the operation to Composer: {exc}")
            run.save(update_fields=["status", "is_active", "completed_at", "error"])
            return run
        run.status = Ops.STATUS_RUNNING
        run.requested_at = timezone.now()
        run.save(update_fields=["status", "requested_at"])
        return run

    ack = ops.read_ack(store, token=run.token)
    if not ack:
        waited = (timezone.now() - (run.requested_at or run.created_at)).total_seconds()
        if waited < ops.timeout_for(run.operation):
            return run
        minimum = ops.OPERATIONS[run.operation]["min_composer"]
        run.finish(Ops.STATUS_FAILED, error=(
            f"Composer did not answer within {ops.timeout_for(run.operation)}s. On a busy server "
            "the work may still be going on: wait a little and check again. If it never answers, "
            f"this deployment needs Composer {minimum} or later running as a service."
        ))
        run.save(update_fields=["status", "is_active", "completed_at", "error"])
        return run

    result = ops.read_result(store, token=run.token)
    error = str(ack.get("error") or result.get("error") or "")
    try:
        exit_code = int(ack.get("exit_code", 0) or 0)
    except (TypeError, ValueError):
        exit_code = 1
    # A check that finds problems is a SUCCESSFUL check: its exit code reports
    # the deployment's health, not whether the operation ran. Only a refusal or
    # a crash — which carries an error — is a failed run.
    if error:
        run.finish(Ops.STATUS_FAILED, error=error, result=result)
    else:
        run.finish(Ops.STATUS_COMPLETED, result=result)
    run.result = result
    run.save(update_fields=["status", "is_active", "completed_at", "error", "result"])
    return run


def serialize_ops_run(run):
    from . import ops

    if run is None:
        return None
    result = run.result or {}
    return {
        "token": run.token,
        "operation": run.operation,
        "status": run.status,
        "active": run.is_active,
        "error": run.error,
        "findings": [f for f in result.get("findings") or [] if isinstance(f, dict)],
        "repairs": ops.repairs(result),
        "summary": ops.summarize(result),
        "exit_code": result.get("exit_code"),
        "composer_version": result.get("composer_version", ""),
        "resident": result.get("resident") if isinstance(result.get("resident"), dict) else None,
        "params": run.params or {},
        "services": [s for s in result.get("services") or [] if isinstance(s, dict)],
        "logs": str(result.get("logs") or ""),
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
    }


def _latest_completed(*operations):
    Ops = _ops_model()
    return Ops.objects.filter(
        operation__in=operations, status=Ops.STATUS_COMPLETED,
    ).order_by("-created_at", "-pk").first()


def _resident_status(composer_version):
    """What the Composer row shows: the resident version, and news about it.

    ``checked`` is deliberately false until an ``agent-check`` has run, and
    false again once an ``agent-update`` has replaced the pair: the row then
    offers a check rather than claiming to know. Claiming "on latest" from a
    check that predates the update would be a guess, and the row's whole job is
    to be the thing an administrator can believe without opening a shell.

    ``update_unmoved``: an update finished, yet the pair has since reported the
    version the check saw. The update runs in the resident executor, so an older
    one can end in success without replacing anything; that check still holds.
    ``update_settling``: the pair has not reported since the update finished, so
    the version on file may be the replaced agent's.
    """
    from . import ops

    status = {"version": composer_version, "checked": False, "update_available": False,
              "published_version": "", "channel": "", "checked_at": None, "detail": "",
              "update_unmoved": False, "update_settling": False,
              "notes": {}, "published_notes": {}}
    checked = _latest_completed("agent-check")
    if checked is None:
        return status
    resident = (checked.result or {}).get("resident")
    if not isinstance(resident, dict):
        return status
    updated = _latest_completed("agent-update")
    if updated is not None and updated.created_at > checked.created_at:
        same = bool(composer_version and resident.get("update_available")
                    and composer_version == str(resident.get("version") or ""))
        if not same:
            return status
        finished = updated.completed_at or updated.created_at
        reported = ops.resident_reported_at()
        if reported is None or reported <= finished:
            status["update_settling"] = timezone.now() - finished < COMPOSER_REPORT_WAIT
            return status
        status["update_unmoved"] = True
    status.update({
        "version": composer_version or str(resident.get("version") or ""),
        "checked": bool(resident.get("checked")),
        "update_available": bool(resident.get("update_available")),
        "published_version": str(resident.get("published_version") or ""),
        "channel": str(resident.get("channel") or ""),
        "checked_at": checked.completed_at.isoformat() if checked.completed_at else None,
    })
    # Notes travel with the check that read them: the running release's only
    # while it is still the version that check saw.
    if status["version"] and str(resident.get("version") or "") == status["version"]:
        status["notes"] = release_notes(resident.get("notes"), status["version"], "composer")
    if status["update_available"]:
        status["published_notes"] = release_notes(
            resident.get("published_notes"), status["published_version"], "composer",
        )
    if not status["checked"]:
        # Composer says why it could not decide (the registry could not be read);
        # without it the row just stopped spinning and showed nothing.
        findings = (checked.result or {}).get("findings")
        first = findings[0] if isinstance(findings, list) and findings and isinstance(findings[0], dict) else {}
        status["detail"] = str(first.get("message") or "").strip()[:300]
    return status


def get_ops_state():
    """What the Operations card renders: the newest run, and what may be run."""
    from . import ops

    try:
        run = _ops_model().objects.order_by("-created_at").first()
        # The rows keep their own last answer: a Composer check must not blank
        # what the deployment check found, and vice versa.
        # An apply answers with the findings after the repair, so it is the
        # newest word on the deployment until the next check.
        check = _latest_completed("check", "check-fix-preview", "check-fix-apply")
        services = _latest_completed("services")
        logs = _latest_completed("logs-tail")
        resident = _resident_status(ops.resident_composer_version())
    except Exception:
        run, check, services, logs, resident = None, None, None, None, _resident_status("")
    composer_version = ops.resident_composer_version()
    from dlux.translations import get_strings
    strings = get_strings()
    operations = []
    composer_allowed = update_policy.allows(update_policy.COMPOSER_UPDATE)
    for name, spec in ops.OPERATIONS.items():
        allowed, reason = ops.supports(name, composer_version)
        if allowed and name == "agent-update" and not composer_allowed:
            allowed, reason = False, update_policy.refusal(update_policy.COMPOSER_UPDATE)
        operations.append({
            "name": name,
            "label": strings.get(ops.OPERATION_LABEL_KEYS.get(name, "")) or spec["label"],
            "changes_deployment": spec["changes_deployment"],
            "needs_preview": spec["needs_preview"],
            "min_composer": spec["min_composer"],
            "panel": bool(spec.get("panel")),
            "available": allowed,
            "unavailable_reason": reason,
        })
    return {
        "operations": operations,
        "run": serialize_ops_run(run),
        "check": serialize_ops_run(check),
        "services": serialize_ops_run(services),
        "logs": serialize_ops_run(logs),
        "resident": resident,
        "has_preview": bool(_latest_preview_digest()),
        "composer_version": composer_version,
        "composer_behind": ops.composer_behind(composer_version),
    }


def set_check_interval(minutes, *, username=""):
    """Record how often Composer checks for updates. Web side: column only.

    The worker's ``reconcile_check_policy`` publishes it on its next tick.
    Returns the refreshed UI state dict.
    """
    minutes = check_policy.normalize_interval(minutes)
    state = _state_model().load()
    if state.check_interval_minutes != minutes:
        state.check_interval_minutes = minutes
        state.save(update_fields=["check_interval_minutes", "updated_at"])
    return get_ui_state()


def reconcile_check_policy(service):
    """Worker side: keep ``state/check-policy.json`` equal to the column."""
    state = _state_model().load()
    try:
        chosen = check_policy.normalize_interval(state.check_interval_minutes)
    except UpdaterError:
        chosen = check_policy.DEFAULT_INTERVAL_MINUTES
    if check_policy.read_policy(service.store) != chosen:
        check_policy.publish_policy(service.store, chosen)
    return chosen


def reconcile_secrets_key(service):
    """Worker side: keep ``state/secrets-key.json`` equal to the recorded key.

    Composer reads it before a rollback and before it offers to create a ``DLUX_KEY``.
    """
    recorded = sealing.recorded_key()
    wanted = {
        "schema_version": 1,
        "locked_with_dlux_key": bool(recorded),
        "fingerprint": recorded,
        "first_release": sealing.FIRST_RELEASE,
    }
    path = service.store.state_dir / SECRETS_KEY_FILENAME
    if channel._read_json(path) != wanted:
        channel._atomic_json(path, wanted)
    return wanted


def worker_volume_report(state=None):
    """What the runtime-volume writer last reported, or None if it never has.

    ``{"seen_at": datetime, "problem": str, "stale": bool}``. The writer is the
    only process whose probe is worth anything, so this is what every reader
    consults. Pass an already-loaded state row to avoid a second query.
    """
    if state is None:
        try:
            state = (
                _state_model().objects
                .filter(pk=1)
                .only("worker_seen_at", "worker_volume_problem")
                .first()
            )
        except Exception:
            return None
    seen_at = getattr(state, "worker_seen_at", None)
    if not seen_at:
        return None
    return {
        "seen_at": seen_at,
        "problem": str(getattr(state, "worker_volume_problem", "") or ""),
        "stale": timezone.now() - seen_at > timedelta(seconds=WORKER_REPORT_STALE_AFTER),
    }


def record_worker_volume_report(problem=""):
    """Stamp the writer's own runtime-volume verdict on the state row.

    The task worker owns the write side of the runtime volume, so it is the only process
    whose writability probe describes the mount updates actually run against.
    Recording the verdict here is what lets web decide from a read-only mount:
    it reads this instead of probing a volume it is deliberately not given write
    access to. Rate-limited because the state tick fires every few seconds.
    """
    problem = _sanitize(problem, 1000)
    try:
        state = _state_model().load()
    except Exception:
        return None
    now = timezone.now()
    fields = ["worker_seen_at"]
    if state.worker_volume_problem != problem:
        state.worker_volume_problem = problem
        fields.append("worker_volume_problem")
    elif (
        state.worker_seen_at
        and now - state.worker_seen_at < timedelta(seconds=WORKER_REPORT_MIN_INTERVAL)
    ):
        return state
    state.worker_seen_at = now
    state.save(update_fields=fields + ["updated_at"])
    return state


def runtime_volume_problem(state=None):
    """Why inline updates cannot proceed in this deployment, or "" when they can.

    The authority is whichever process writes the runtime volume — the task
    worker — because only its probe reflects the mount an update runs against.
    Web mounts the same volume read-only by design, so its own probe answers a
    different question and must never decide for the deployment; that leftover
    is what disabled the panel and refused queueing on a perfectly healthy
    read-only web mount.

    Until a writer has reported — a fresh install whose worker has not ticked
    yet, a single-process deployment, a management command on a laptop — the
    local probe is the only evidence there is, so it still stands in.
    """
    report = worker_volume_report(state)
    if report is not None:
        return report["problem"]
    return local_runtime_volume_problem()


def worker_report_is_stale(state=None):
    """The writer reported once and then went quiet: a queued run would sit."""
    report = worker_volume_report(state)
    return bool(report and report["stale"])


def inline_updates_available():
    """Updates are switched on *and* the volume backing them is usable."""
    return updates_enabled() and not runtime_volume_problem()


def running_version():
    """The DjangoLux this process imported: the release its supervisor chose."""
    from dlux import __version__

    return str(__version__)


def _log_line(key, default, **params):
    """A run-log line in the site's language; ``params`` fill its ``{name}`` slots.

    The worker writes the log, so the catalog resolves to the site's default
    language. Text from Composer and the commands it runs is not ours and stays
    as it was written.
    """
    try:
        from ..translations import get_strings

        text = get_strings().get(key) or default
    except Exception:
        text = default
    if not params:
        return text
    return re.sub(
        r"\{(\w+)\}",
        lambda match: str(params[match.group(1)]) if match.group(1) in params else match.group(0),
        text,
    )


def _same_version(left, right):
    try:
        return Version(str(left).strip()) == Version(str(right).strip())
    except InvalidVersion:
        return str(left or "").strip() == str(right or "").strip()


def _parse_iso(value):
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed)


def probe_web_version():
    """Ask the web service which DjangoLux it runs: ``(version, "")`` or ``("", problem)``.

    ``DLUX_UPDATE_WEB_URL`` (setting or environment) is web on the stack's
    internal network; a generated stack (``DLUX_STACK_SCHEMA`` set) defaults to
    ``http://web:8000``. The probe is signed with the ``SECRET_KEY`` web and
    worker share, and goes through no proxy.
    """
    import urllib.error
    import urllib.request
    from django.urls import reverse

    from .health import runtime_probe_token

    base = str(
        getattr(settings, "DLUX_UPDATE_WEB_URL", "")
        or os.getenv("DLUX_UPDATE_WEB_URL", "")
        or ("http://web:8000" if os.getenv("DLUX_STACK_SCHEMA") else "")
    ).rstrip("/")
    if not base:
        return "", "no web address to probe (set DLUX_UPDATE_WEB_URL)"
    try:
        url = base + reverse("dlux_update_runtime_health")
        request = urllib.request.Request(url, headers={
            "X-Dlux-Updater-Probe": runtime_probe_token(settings.SECRET_KEY),
            "Accept": "application/json",
        })
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=WEB_PROBE_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read(4096).decode("utf-8"))
        version = str(payload.get("version") or "").strip() if isinstance(payload, dict) else ""
    except (urllib.error.URLError, OSError, ValueError, UnicodeDecodeError) as exc:
        return "", f"{base} did not answer the version probe ({_sanitize(exc)})"
    except Exception as exc:
        return "", f"the version probe of {base} failed ({_sanitize(exc)})"
    if not version:
        return "", f"{base} answered the version probe without a version"
    return version, ""


def runtime_store():
    """The runtime volume, created on demand.

    A deployment that is not a generated Compose project may have no volume and
    no permission to create one at the default location — running the worker on
    a laptop, say. That is a configuration problem, not a bug, so it gets a
    named error instead of a raw OSError from deep inside ``mkdir``. Reading the
    panel does not come through here; only queue work does.
    """
    root = getattr(settings, "DLUX_UPDATE_RUNTIME_ROOT", "/opt/dlux-runtime")
    try:
        return RuntimeStore(root).ensure()
    except OSError as exc:
        raise UpdaterError(
            f"The DjangoLux runtime volume at {root} is not usable ({exc.strerror or exc}). "
            "Inline updates need a writable runtime volume; set DLUX_UPDATE_RUNTIME_ROOT, "
            "or leave DLUX_INLINE_UPDATES_ENABLED off outside a Compose deployment."
        ) from exc


def _ops_model():
    return apps.get_model("dlux", "DluxOpsRun")


def _state_model():
    return apps.get_model("dlux", "DluxUpdateState")


def _run_model():
    return apps.get_model("dlux", "DluxUpdateRun")


# A DEBUG log record in the level-first formats projects use: basicConfig's
# `DEBUG:name:message`, or `%(levelname)s %(message)s`.
_DEBUG_RECORD_RE = re.compile(r"^DEBUG[:\s]")


def _without_debug_records(text):
    """Command output minus its debug log records.

    A project that turns debug logging on, with
    ``logging.basicConfig(level=logging.DEBUG)`` whenever DEBUG is set, makes
    every manage.py child print those records on stderr, and the update dialog
    showed them as progress.
    """
    return "\n".join(
        line for line in str(text or "").splitlines()
        if not _DEBUG_RECORD_RE.match(line.lstrip())
    )


def _sanitize(value, limit=4000):
    value = str(value or "").replace("\x00", "")
    value = SECRET_FLAG_RE.sub(r"\1<redacted>", value)
    value = SECRET_RE.sub(r"\1<redacted>", value)
    return value[-limit:]


ROLLBACK_SCHEMA_WARNING = (
    "Rolling back changes code and static files only and never reverses database "
    "migrations. The database keeps the newer release's migrations, so the pre-update "
    "backup no longer matches it: to restore that backup later, update back to its "
    "version first, or restore it with \u201cIgnore database version mismatch\u201d."
)


#: In a database's own words, quoted parts are names, addresses and values of rows.
#: The same patterns as Composer's ``failure_hints``, which writes the same files.
_DATABASE_ERROR_RE = re.compile(
    r"\bdjango\.db\.|\bpsycopg|\b(?:Operational|Programming|Integrity|Data)Error\b"
    r"|\b(?:FATAL|PANIC|ERROR):  |connection to server at "
    # The migrator prints "MIGRATE FAILED: " and the bare message; psycopg's classes and the commonest messages.
    r"|\bFAILED: |[a-z]Violation\b|duplicate key value|violates [a-z -]+ constraint|invalid input syntax"
    r"|could not create unique index"
)
#: A quoted value, also one whose end was cut off; the apostrophe of "isn't" opens none.
_QUOTED_RE = re.compile(r"\"[^\"]*(?:\"|$)|(?<![A-Za-z]{2})'[^']*(?:'|$)|(?<=\)=)\([^)]*(?:\)|$)")
#: The lines PostgreSQL adds below its error: a row, a statement. Django's own "HINT:" has one space after it.
_DATABASE_DETAIL_RE = re.compile(
    r"^(.*?\b(?:(?:DETAIL|CONTEXT|STATEMENT|LINE \d+):(?=\s)|(?:HINT|QUERY):(?=  ))).*"
)
_COLOUR_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_ADDRESS_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def _public_text(text):
    """``text`` for the files the proxy serves to anyone: no addresses, nothing a database error quotes."""
    lines = []
    for line in str(text or "").splitlines():
        line = _DATABASE_DETAIL_RE.sub(r"\1 […]", _ADDRESS_RE.sub("[address]", _COLOUR_RE.sub("", line)))
        lines.append(_QUOTED_RE.sub("[…]", line) if _DATABASE_ERROR_RE.search(line) else line)
    return "\n".join(lines)


def _one_line(message):
    """``(the message in one line, the whole of it when it had more)``.

    A Composer before 1.13.1 puts the services' logs into the message.
    """
    text = str(message or "").strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        return text, ""
    ending = re.search(r"Rolled back to .+\.$", lines[-1])
    first = lines[0].rstrip(".:")
    return f"{first}. {ending.group(0)}" if ending else f"{first}.", text


def _declares_rollback_compatible(manifest):
    """``True``/``False`` as the manifest declares it, ``None`` when it does not say."""
    if not isinstance(manifest, dict):
        return None
    migrations = manifest.get("migrations")
    value = migrations.get("rollback_compatible") if isinstance(migrations, dict) else None
    if value is None:
        value = manifest.get("rollback_compatible")
    return value if isinstance(value, bool) else None


def rollback_schema_blocker(source, target, *, store=None):
    """The release that forbids running ``target`` on ``source``'s schema, or "".

    Older code may run on a newer schema only when the release being left, and
    every release between it and the target that this side can read (the staged
    releases on the runtime volume, and the release this process runs), declare
    ``migrations.rollback_compatible: true``.
    """
    from dlux import __version__

    from .supervisor import _is_newer

    source, target = str(source or "").strip(), str(target or "").strip()
    if not source or not target or not _is_newer(source, target):
        return ""
    manifests = {}
    store = store or runtime_store()
    try:
        staged = store.staged_versions()
    except Exception:
        staged = []
    for version in staged:
        if _is_newer(version, target) and not _is_newer(version, source):
            try:
                manifests[version] = shared_files.load_json(
                    store.release_path(version) / "dlux" / "release-manifest.json"
                )
            except (OSError, ValueError, UpdaterError):
                continue
    if str(__version__) == source and source not in manifests:
        try:
            manifests[source] = shared_files.load_json(
                Path(__file__).resolve().parents[1] / "release-manifest.json"
            )
        except (OSError, ValueError):
            pass
    for version in sorted(manifests, key=lambda item: Version(item), reverse=True):
        if _declares_rollback_compatible(manifests[version]) is False:
            return version
    return ""


def rollback_schema_refusal(blocker):
    return (
        f"DjangoLux {blocker} declares that older code cannot run on its database schema "
        "(migrations.rollback_compatible is false), so a rollback below it is refused. "
        f"Restore the backup taken before DjangoLux {blocker} was installed instead: it "
        "returns the database and the code together."
    )


def _rollback_schema_state(state):
    """What the card's rollback review says about the database schema."""
    if not state.previous_version:
        return {"rollback_blocked_by": "", "rollback_schema_warning": False, "rollback_needs_key_revert": False}
    try:
        blocker = rollback_schema_blocker(state.active_version or state.baked_version, state.previous_version)
    except Exception:
        logger.debug("The rollback schema rule could not be evaluated.", exc_info=True)
        blocker = ""
    return {
        "rollback_blocked_by": blocker,
        "rollback_schema_warning": not blocker,
        "rollback_needs_key_revert": sealing.rollback_blocked(state.previous_version),
    }


_COMPOSER_FLOOR_ERROR = re.compile(
    r"DjangoLux (?P<release>\S+) requires Composer (?P<requires>\S+); "
    r"this deployment is running (?P<running>\S+?)\.?(?=\s|$)"
)


def composer_floor_error(text):
    """``{"release", "requires", "running"}`` when ``text`` is Composer's refusal
    of a release that needs a newer Composer, else ``None``.

    Composer writes it into its availability report as plain English (every
    version up to 1.12.0 sends only that), and the check row keeps it until the
    next check, so it is recognised by its wording.
    """
    match = _COMPOSER_FLOOR_ERROR.search(str(text or ""))
    return match.groupdict() if match else None


def composer_floor_met(requires, running):
    """Whether Composer ``running`` satisfies the specifier ``requires``."""
    from packaging.specifiers import InvalidSpecifier, SpecifierSet

    try:
        return SpecifierSet(str(requires)).contains(Version(str(running)), prereleases=True)
    except (InvalidSpecifier, InvalidVersion, TypeError):
        return False


def stale_composer_floor_error(text, resident_version=None):
    """True when ``text`` is a Composer-floor refusal the resident Composer now meets.

    The refusal is only re-read on the next check, so after ``./start.sh agent
    update`` (or ``update self``) the card kept it, in English, for up to a day.
    """
    floor = composer_floor_error(text)
    if not floor:
        return False
    if resident_version is None:
        from . import ops

        resident_version = ops.resident_composer_version()
    return bool(resident_version) and composer_floor_met(floor["requires"], resident_version)


#: ``last_check_error`` after a check Composer did not finish in time. The card
#: words it from ``last_check_error_code``.
CHECK_NO_ANSWER = (
    "Composer has not finished the update check yet. The result appears here as soon as it reports. "
    "If it does not, run ./start.sh check on the server."
)


#: ``last_check_error`` while Composer has published no report at all; worded like the one above.
CHECK_NO_REPORT = (
    "Composer has not reported DjangoLux availability yet. Inline updates "
    "require Composer running as a service in this deployment; run "
    "'./start.sh check' on the server to verify it is installed and wired."
)


def _moment(text):
    """An ISO timestamp as an aware datetime, or ``None``."""
    try:
        moment = datetime.fromisoformat(str(text or ""))
    except ValueError:
        return None
    return timezone.make_aware(moment) if timezone.is_naive(moment) else moment


def _check_error_state(state):
    """The check row's error as the card shows it.

    A Composer-floor refusal travels as a code and its values, so the card words
    it in the reader's language; once the resident Composer meets the floor it
    is not shown at all, and the worker re-checks (``queue_daily_check_if_due``).
    """
    error = state.last_check_error or ""
    plain = {CHECK_NO_ANSWER: "no_answer", CHECK_NO_REPORT: "no_report"}.get(error)
    if plain:
        return {"last_check_error": error, "last_check_error_code": plain, "last_check_error_params": {}}
    floor = composer_floor_error(error)
    if not floor:
        return {"last_check_error": error, "last_check_error_code": "", "last_check_error_params": {}}
    from . import ops

    resident = ops.resident_composer_version()
    if resident and composer_floor_met(floor["requires"], resident):
        return {"last_check_error": "", "last_check_error_code": "", "last_check_error_params": {}}
    requires = floor["requires"]
    return {
        "last_check_error": error,
        "last_check_error_code": "composer_floor",
        "last_check_error_params": {
            "release": floor["release"],
            "requires": requires[2:] if requires.startswith(">=") and "," not in requires else requires,
            "running": resident or floor["running"],
        },
    }


def held_releases(state, store=None):
    """Releases newer than the running one that Composer holds back here, newest first.

    An update to one was undone on this deployment, so Composer leaves it out of
    what it offers. Without this the card would call the older one up to date.
    """
    from . import package_request

    store = store or RuntimeStore(getattr(settings, "DLUX_UPDATE_RUNTIME_ROOT", "/opt/dlux-runtime"))
    listed = package_request.read_availability(store).get("quarantined")
    current = state.active_version or state.baked_version
    held = []
    for version in listed if isinstance(listed, list) else []:
        version = str(version)
        if len(version) > 64 or not UpdateService._version_is_newer(version, current):
            continue
        try:
            reason = (store.failed / version / "quarantine-reason.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            # Composer's record may be readable by its own user only.
            reason = ""
        held.append({"version": version, "reason": " ".join(reason.split())[:300]})
    return sorted(held, key=lambda entry: Version(entry["version"]), reverse=True)


def serialize_state(state):
    report = worker_volume_report(state)
    unavailable_reason = runtime_volume_problem(state) if updates_enabled() else ""
    return {
        "enabled": updates_enabled() and not unavailable_reason,
        "unavailable_reason": unavailable_reason,
        "worker_seen_at": report["seen_at"].isoformat() if report else None,
        "worker_stale": bool(report and report["stale"]),
        "baked_version": state.baked_version,
        "active_version": state.active_version,
        "previous_version": state.previous_version,
        "latest_version": state.latest_version,
        "latest_manifest": state.latest_manifest or {},
        # What the installed release and the rollback target say about
        # themselves, read by reconcile from their own packages: the DjangoLux
        # row's notes control and the rollback review. Empty until reconcile has
        # run, or for a release without notes, and the row then offers nothing
        # rather than an empty page.
        "active_manifest": state.active_manifest or {},
        "previous_manifest": state.previous_manifest or {},
        **_rollback_schema_state(state),
        "latest_compatible": state.latest_compatible,
        "latest_reason": state.latest_reason,
        "last_checked_at": state.last_checked_at.isoformat() if state.last_checked_at else None,
        **_check_error_state(state),
        "generation": state.generation,
        "degraded": state.degraded,
        "degraded_reason": state.degraded_reason,
        "active_run_token": state.active_run_token,
        "skipped_versions": list(state.skipped_versions or []),
        "skipped_releases": skipped_releases(state),
        "held_releases": held_releases(state),
        **channel_status(state),
        "check_interval_minutes": state.check_interval_minutes,
        "check_interval_choices": list(check_policy.INTERVAL_CHOICES_MINUTES),
    }


def serialize_run(run, *, include_log=False):
    result = {
        "token": run.token,
        "action": run.action,
        "status": run.status,
        "active": run.is_active,
        "source_version": run.source_version,
        "target_version": run.target_version,
        "manifest": run.manifest or {},
        "backup_token": run.backup_token,
        "report": {key: value for key, value in (run.report or {}).items() if include_log or key != "composer_detail"},
        "error": run.error,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
    }
    if include_log:
        result["progress_log"] = run.progress_log
    # While Composer works, its own steps say more than "applying". Its log comes apart,
    # so the page can put what it reads from the volume in its place.
    if run.is_active and run.status == run.STATUS_APPLYING:
        from .package_request import composer_stage

        result["stage"], lines = composer_stage(run.token)
        if include_log:
            result["stage_log"] = lines
    return result


def get_ui_state():
    from dlux import __version__

    try:
        state = _state_model().load()
    except Exception:
        return {
            "enabled": updates_enabled(),
            "baked_version": get_baked_version(),
            "active_version": __version__,
            "previous_version": "",
            "latest_version": "",
            "latest_manifest": {},
            "active_manifest": {},
            "previous_manifest": {},
            "latest_compatible": False,
            "latest_reason": "",
            "last_checked_at": None,
            "last_check_error": "",
            "last_check_error_code": "",
            "last_check_error_params": {},
            "generation": 0,
            "degraded": False,
            "degraded_reason": "",
            "active_run_token": "",
            "skipped_versions": [],
            "skipped_releases": {},
            "held_releases": [],
            "worker_seen_at": None,
            "worker_stale": False,
            "update_channel": channel.STABLE,
            "channel_pending": "",
            "channel_error": "",
            "check_interval_minutes": check_policy.DEFAULT_INTERVAL_MINUTES,
            "check_interval_choices": list(check_policy.INTERVAL_CHOICES_MINUTES),
        }
    return serialize_state(state)


_BEFORE_INSTALL_STAGES = frozenset({
    "queued", "checking", "downloading", "verifying", "preflight", "backing_up",
})


def previous_apply_failure(version):
    """If the most recent apply of ``version`` failed (or was auto-rolled-back),
    return a small dict describing it, else None. Powers a re-apply confirmation
    guard: the admin is warned that a version they're about to install already
    failed once, but can still retry on their own responsibility (not a block).
    A later successful apply of the same version clears the warning.
    """
    version = str(version or "").strip()
    if not version:
        return None
    Run = _run_model()
    run = (
        Run.objects.filter(action=Run.ACTION_APPLY, target_version=version)
        .order_by("-created_at")
        .first()
    )
    if run is None or run.status not in (Run.STATUS_FAILED, Run.STATUS_ROLLED_BACK):
        return None
    if (run.report or {}).get("failed_stage") in _BEFORE_INSTALL_STAGES:
        # The run stopped before the release was tried (the pre-update backup
        # failed, say): nothing is known against the release itself.
        return None
    when = run.completed_at or run.created_at
    return {
        "version": version,
        "status": run.status,
        "error": (run.error or "")[:500],
        "at": when.isoformat() if when else None,
    }


def skipped_releases(state):
    """When each skipped version was skipped, and the notes it was offered with."""
    kept = state.skipped_releases if isinstance(state.skipped_releases, dict) else {}
    found = {}
    for version in state.skipped_versions or []:
        entry = kept.get(version) if isinstance(kept.get(version), dict) else {}
        found[version] = {
            "skipped_at": str(entry.get("skipped_at") or ""),
            "notes": release_notes(entry.get("notes"), version),
        }
    return found


def set_version_skipped(version, skipped=True):
    """Add or remove a version from the permanent skip list. When skipping the
    version currently offered as the latest update, clear the ``latest_*`` fields
    so the UI stops offering it immediately (the next check then selects the
    latest non-skipped release). Returns the refreshed UI state dict."""
    version = str(version or "").strip()
    if not version:
        return get_ui_state()
    if skipped:
        try:
            valid = len(version) <= 64 and bool(Version(version))
        except ValueError:
            valid = False
        if not valid:
            raise UpdaterError("That is not a version number.")
    state = _state_model().load()
    skipped_list = list(state.skipped_versions or [])
    kept = dict(state.skipped_releases) if isinstance(state.skipped_releases, dict) else {}
    changed = []
    if skipped:
        if version not in skipped_list:
            skipped_list.append(version)
            state.skipped_versions = skipped_list
            changed.append("skipped_versions")
        if version not in kept:
            offered = state.latest_manifest if state.latest_version == version else {}
            kept[version] = {"skipped_at": timezone.now().isoformat(), "notes": release_notes(offered, version)}
            state.skipped_releases = kept
            changed.append("skipped_releases")
        if state.latest_version == version:
            baseline = state.active_version or state.baked_version
            for field, value in {
                "latest_version": baseline,
                "latest_wheel_url": "",
                "latest_wheel_sha256": "",
                "latest_manifest": {},
                "latest_compatible": False,
                "latest_reason": "This version was skipped.",
            }.items():
                if getattr(state, field) != value:
                    setattr(state, field, value)
                    changed.append(field)
    elif version in skipped_list:
        state.skipped_versions = [v for v in skipped_list if v != version]
        changed.append("skipped_versions")
        if kept.pop(version, None) is not None:
            state.skipped_releases = kept
            changed.append("skipped_releases")
    if changed:
        state.save(update_fields=list(dict.fromkeys(changed + ["updated_at"])))
    return get_ui_state()


def queue_run(action, username="", backup_mode=None):
    if not updates_enabled():
        raise UpdaterError("Inline DjangoLux updates are disabled for this project.")
    problem = runtime_volume_problem()
    if problem:
        # Refuse here rather than letting the run queue: nothing could drain it.
        # The verdict is the writer's, not this process's — web queues intent
        # from a read-only mount and is not entitled to an opinion on it.
        raise UpdaterError(problem)
    if worker_report_is_stale():
        raise UpdaterError(
            "The DjangoLux update worker has not reported for over "
            f"{WORKER_REPORT_STALE_AFTER // 60} minutes, so a queued run would not be "
            "picked up. Check that the worker service (dlux_worker) is running."
        )
    Run = _run_model()
    if action not in {Run.ACTION_CHECK, Run.ACTION_APPLY, Run.ACTION_ROLLBACK}:
        raise UpdaterError("The requested updater action is invalid.")
    if action == Run.ACTION_APPLY and not update_policy.allows(update_policy.INLINE_UPDATE):
        raise UpdaterError(update_policy.refusal(update_policy.INLINE_UPDATE))
    backup_mode = backup_mode if backup_mode in dict(Run.BACKUP_MODE_CHOICES) else Run.BACKUP_DATA
    State = _state_model()
    State.load()
    with transaction.atomic():
        state = State.objects.select_for_update().get(pk=1)
        Image = apps.get_model("dlux", "DluxImageUpdate")
        if Image.objects.filter(is_active=True).exists():
            raise UpdaterError("An image update is already in progress.")
        if state.active_run_token:
            active = Run.objects.filter(token=state.active_run_token, is_active=True).first()
            if active:
                raise RunActiveError("Another DjangoLux update operation is already running.", active)
            state.active_run_token = ""
        if action == Run.ACTION_APPLY:
            if not state.latest_version or not state.latest_compatible:
                raise UpdaterError("No verified inline-safe DjangoLux update is available.")
            source = state.active_version or state.baked_version
            target = state.latest_version
        elif action == Run.ACTION_ROLLBACK:
            if not state.previous_version:
                raise UpdaterError("No previous DjangoLux release is available for rollback.")
            source = state.active_version or state.baked_version
            target = state.previous_version
            blocker = rollback_schema_blocker(source, target)
            if blocker:
                raise UpdaterError(rollback_schema_refusal(blocker))
            if sealing.rollback_blocked(target):
                raise UpdaterError(sealing.ROLLBACK_REFUSAL)
        else:
            source = state.active_version or state.baked_version
            target = ""
        run = Run.objects.create(
            action=action,
            source_version=source,
            target_version=target,
            requested_by_username=str(username or "")[:150],
            backup_mode=backup_mode,
        )
        state.active_run_token = run.token
        state.save(update_fields=["active_run_token", "updated_at"])
    return run


_PROCESS_RECONCILED = False
_RECONCILED_GENERATION = None


def active_runtime_version(state, *, store=None):
    """The release the deployment is actually running.

    ``state.active_version`` is a cache refreshed by ``reconcile()``; anything
    that reports a version to an operator should prefer the runtime itself, so a
    stale row cannot make one run report two different "current" versions. Order:
    the runtime volume's ``active.json``, then the release this process imported,
    then the recorded column.
    """
    from dlux import __version__

    try:
        active = (store or runtime_store()).read_active(state.baked_version)
        version = str(active.get("version") or "").strip()
        if version:
            return version
    except Exception:
        logger.debug("The active runtime release could not be read.", exc_info=True)
    return str(__version__ or "").strip() or state.active_version or state.baked_version


def _runtime_generation(service):
    """The runtime volume's generation counter, or None when it cannot be read.

    None never compares equal to a recorded generation, so an unreadable volume
    reconciles rather than silently skipping.
    """
    try:
        return service.store.read_generation()
    except Exception:
        return None


def _pointer_lost(service, active_version, baked_version):
    """True while ``state/active.json`` cannot be served (unreadable, or naming a
    release that is not staged), or is missing although a volume release is
    recorded as active.

    Losing the pointer moves neither the generation nor the baked version, so the
    tick checks it directly and reconciles, which rebuilds it from the volume,
    without waiting for the worker process to restart. A missing pointer on a
    stack that runs its baked package is the normal image state, not a loss.
    """
    try:
        if service.store.active_file.exists():
            service.store.read_active(baked_version)
            return False
    except Exception:
        return True
    return bool(active_version) and active_version != baked_version


def reconcile_state_if_due(service):
    """Refresh the state row against the runtime when it can have drifted.

    ``UpdateService.reconcile()`` is what keeps ``baked_version``,
    ``active_version`` and the rollback target true. Its only caller was
    ``dlux_update_worker`` at startup, and when the scheduled state tick replaced
    that worker in 1.8.0 the call was not carried over — so an upgraded
    deployment kept rendering the versions recorded before the upgrade and kept
    offering a rollback to a release that is no longer installed anywhere. The
    pre-start ``dlux_reconcile`` cannot stand in for it: that command runs before
    migrations and deliberately never touches the database.

    Runs once per worker process — the boot case, after ``migrator`` — and after
    that on either of the two events that can move the running release: the
    recorded baked version stops matching the package actually installed (a
    project-image swap under a running worker), or the runtime volume's
    generation advances (an inline or Composer update activating a new release).

    Watching the baked version alone was not enough. An update moves
    ``active_version`` and leaves the image untouched, so the one event that
    actually changes the active release never re-triggered a reconcile, and
    ``active_version`` stayed frozen at whatever this process last recorded —
    which is what ``queue_image_update()`` then reported as the source version.

    Reconcile reads the volume and writes the state row; the tick fires every
    few seconds.
    """
    global _PROCESS_RECONCILED, _RECONCILED_GENERATION

    if _PROCESS_RECONCILED:
        try:
            row = (
                _state_model().objects
                .filter(pk=1)
                .values_list("baked_version", "active_version")
                .first()
            )
        except Exception:
            return None
        recorded, active_version = row if row else (None, None)
        baked_version = get_baked_version()
        baked_unchanged = recorded is not None and recorded == baked_version
        if (
            baked_unchanged
            and _runtime_generation(service) == _RECONCILED_GENERATION
            and not _pointer_lost(service, active_version, baked_version)
        ):
            return None
    try:
        state = service.reconcile()
    except Exception:
        logger.warning(
            "The DjangoLux state reconcile failed; the reported versions may be stale.",
            exc_info=True,
        )
        return None
    _PROCESS_RECONCILED = True
    # After reconcile: it can bump the generation itself, and the value recorded
    # here is what the next tick compares against.
    _RECONCILED_GENERATION = _runtime_generation(service)
    if service.restart_worker:
        # Nothing to do here: reconcile bumped the generation, and the supervisor
        # this worker runs under restarts it onto the selected release.
        logger.info("The runtime release changed during reconcile; awaiting a supervisor restart.")
    return state


def queue_daily_check_if_due():
    if not updates_enabled():
        return None
    interval = max(300, int(getattr(settings, "DLUX_UPDATE_CHECK_INTERVAL", 86400) or 86400))
    State = _state_model()
    try:
        state = State.load()
    except Exception:
        return None
    if state.active_run_token:
        return None
    if (
        state.last_checked_at
        and timezone.now() - state.last_checked_at < timedelta(seconds=interval)
        and not stale_composer_floor_error(state.last_check_error)
    ):
        return None
    try:
        return queue_run(_run_model().ACTION_CHECK, username="system")
    except UpdaterError:
        return None


def queue_channel_switch_check(service):
    """Queue the check a channel switch owes, on the state tick.

    A switch clears ``last_checked_at``. It is also empty on a deployment that
    was never checked, where Composer may not have reported yet and a check
    would leave that error on the card for a day; that one waits for the hourly
    look. The policy file tells them apart: it exists only once a channel was
    chosen. A refused run (another update is active) is tried again next tick.
    """
    if not channel.policy_path(service.store).exists():
        return None
    if _state_model().load().last_checked_at is not None:
        return None
    return queue_daily_check_if_due()


class UpdateService:
    def __init__(self, *, store=None, command_runner=subprocess.run):
        self.store = store or runtime_store()
        self.command_runner = command_runner
        self.restart_worker = False

    def reconcile(self):
        State = _state_model()
        state = State.load()
        self._forget_rows_after_rollback()
        changed = []
        restoration_succeeded = False
        baked_version = get_baked_version()
        if state.baked_version != baked_version:
            state.baked_version = baked_version
            changed.append("baked_version")
        try:
            active = self.store.read_active(baked_version)
        except UpdaterError:
            active = None
        _rebuild_reason = "A newer project-image DjangoLux release was activated."
        if active and active["source"] == "volume" and self._version_is_newer(
            baked_version, active["version"]
        ):
            next_generation = self.store.read_generation() + 1
            self._reset_to_baked_image(state, baked_version, next_generation, _rebuild_reason, changed)
            self.store.set_generation(next_generation)
            active = self.store.read_active(baked_version)
            self.restart_worker = True
        elif active and active["source"] == "image" and not active.get("held") and (
            not state.active_version
            or self._version_is_newer(baked_version, state.active_version)
        ):
            # A normal project-image rebuild replaces the old baked package.
            # Treat that as an intentional activation, not as a missing volume
            # release that should be reconstructed from stale database metadata.
            generation = self.store.read_generation()
            self._reset_to_baked_image(state, baked_version, generation, _rebuild_reason, changed)
            active = self.store.read_active(baked_version)
        if active is None or (
            not self.store.active_file.exists()
            and state.active_version
            and state.active_version != baked_version
            and not self._image_activated_since(state)
        ):
            try:
                if self._restore_recorded_active(state, baked_version, changed):
                    self.restart_worker = True
                active = self.store.read_active(baked_version)
                restoration_succeeded = True
            except Exception as exc:
                active = None
                state.degraded = True
                state.degraded_reason = _sanitize(exc)
                self.store.set_degraded(state.degraded_reason)
                changed.extend(["degraded", "degraded_reason"])
        if active:
            if self.store.read_generation() != active["generation"]:
                self.store.set_generation(active["generation"])
            if (
                active["source"] == "image"
                and not active.get("held")
                and self.store.active_file.exists()
                and self.store.recorded_version() != active["version"]
            ):
                # The image moved backward under an image activation (an older app
                # image, or a removed source mount). read_active() already serves
                # the baked package, but the file still names the newer version,
                # and Composer would report it as installed and offer no update.
                self.store.write_active(baked_version, source="image", generation=active["generation"])
            if state.active_version != active["version"]:
                state.active_version = active["version"]
                changed.append("active_version")
            if state.generation != active["generation"]:
                state.generation = active["generation"]
                changed.append("generation")
            # Clear a lingering degraded flag once the runtime has demonstrably
            # converged onto a healthy release. That means either a successful
            # restoration just ran, OR the runtime is now serving the baked image
            # (the known-good fallback). A transient degrade must not wedge the
            # runtime permanently once it is healthily back on baked. Volume
            # releases are deliberately excluded: a degrade tied to a failed
            # volume activation/rollback target stays sticky for operator review.
            converged_on_baked = (
                active["version"] == baked_version and active["source"] == "image"
                and not active.get("held")
            )
            legacy_reason_obsolete = (
                str(state.degraded_reason or "").strip() == LEGACY_UNRECONSTRUCTABLE_REASON
                and active["source"] == "volume"
                and not self._staged_release_problem(active["version"], baked_version)
            )
            self._report_image_floor(state, active, changed)
            if (restoration_succeeded or converged_on_baked or legacy_reason_obsolete) and (
                state.degraded or state.degraded_reason
            ):
                state.degraded = False
                state.degraded_reason = ""
                changed.extend(["degraded", "degraded_reason"])
            if not state.degraded:
                self.store.clear_degraded()
            # Safety net for the "stuck on the update screen" outage: a healthy
            # runtime must never sit behind a raised maintenance flag. A failed or
            # interrupted update can converge the app back onto a healthy release
            # (a successful restore, or the baked image) yet leave state/maintenance
            # raised — notably the unsafe-recovery path in _handle_failure, which
            # deliberately keeps the flag up while the app might be broken. Once the
            # runtime is demonstrably healthy again, that flag is just a stale file
            # 503-ing the whole site behind an "update in progress" screen with
            # nothing running (and compose down/up can't clear it — it lives in the
            # runtime volume). If we've healthily converged and no run or image
            # update still owns the flag, lower it. The owner guards ensure we never
            # race an update that is legitimately mid-flight.
            if (
                (restoration_succeeded or converged_on_baked or legacy_reason_obsolete)
                and not state.degraded
                and not state.active_run_token
                and self.store.maintenance_file.exists()
            ):
                from .image_update import active_image_update
                if active_image_update() is None:
                    self.store.set_maintenance(False)
        # `previous_version` gates the panel's Rollback button and its admission
        # check, and only the retired in-container swap ever wrote it. On a
        # Composer-executed stack — the default since 1.8.0 — the button
        # therefore never appeared, even with the previous release staged on the
        # volume and Composer able to restore it. Derive it the way Composer
        # chooses its target so the panel offers what would actually come back.
        target = self._volume_rollback_target(state, baked_version)
        if state.previous_version != target:
            state.previous_version = target
            changed.append("previous_version")
        # The DjangoLux row's release notes and the rollback review read these,
        # and, like `previous_version`, only the retired in-container swap ever
        # wrote them. Each release's own package says what it is, so they follow
        # every apply, rollback and rebuild, Composer's or anyone's.
        for prefix, version in (
            ("active", state.active_version or baked_version),
            ("previous", state.previous_version),
        ):
            notes = self._installed_release_notes(version, baked_version) if version else {}
            if getattr(state, f"{prefix}_manifest") != notes:
                setattr(state, f"{prefix}_manifest", notes)
                changed.append(f"{prefix}_manifest")
        # An installed release must stop being an offer. `latest_*` is recomputed
        # only by a check run, so after any successful install the card kept
        # advertising the version that had just become active — through a panel
        # update, a `composer dlux-update apply` on the host, or a project image
        # rebuild — until somebody happened to check again. Standing the offer
        # down is the one conclusion reconcile can draw on its own: what is
        # installed is not an update. Raising an offer stays with the check,
        # which is where skip lists and inline-safety are decided.
        effective = state.active_version or baked_version
        if (
            state.latest_compatible
            and state.latest_version
            and not self._version_is_newer(state.latest_version, effective)
        ):
            state.latest_compatible = False
            state.latest_reason = "DjangoLux is up to date."
            changed.extend(["latest_compatible", "latest_reason"])
        # A release installed outside a check run (`./start.sh dlux update` on the
        # host) can be newer than the latest one the last check recorded. The
        # installed release is then the newest known, so the recorded one is
        # raised to it, never past it.
        if state.latest_version and self._version_is_newer(effective, state.latest_version):
            for field, value in {
                "latest_version": effective,
                "latest_wheel_url": "",
                "latest_wheel_sha256": "",
                "latest_manifest": {},
                "latest_compatible": False,
                "latest_reason": "DjangoLux is up to date.",
            }.items():
                if getattr(state, field) != value:
                    setattr(state, field, value)
                    changed.append(field)
        if changed:
            state.save(update_fields=list(dict.fromkeys(changed + ["updated_at"])))
        return state

    def _report_image_floor(self, state, active, changed):
        """Mark the runtime degraded while the image is below the active release's
        floor, and clear that mark once it is not.

        The supervisor already serves the baked package in that case; this puts
        the reason where the Updates card and the doctor read it. An image whose
        own supervisor predates the floor check serves the release anyway, and
        this process then runs it, so the reason names what runs. The degraded
        file is not written: it fails the worker's health check, and whichever
        package runs is serving.
        """
        held = active.get("held") or {}
        if held:
            from .supervisor import held_release_outcome

            outcome = held_release_outcome(active["version"], running_version())
            reason = (
                f"{IMAGE_FLOOR_REASON_PREFIX}{held.get('reason')}. {outcome}; "
                "deploy an image that meets the floor, or roll the runtime back."
            )
            if not state.degraded or state.degraded_reason != reason:
                logger.warning("%s", reason)
                state.degraded = True
                state.degraded_reason = reason
                changed.extend(["degraded", "degraded_reason"])
        elif str(state.degraded_reason or "").startswith(IMAGE_FLOOR_REASON_PREFIX):
            state.degraded = False
            state.degraded_reason = ""
            changed.extend(["degraded", "degraded_reason"])

    def _volume_rollback_target(self, state, baked_version):
        """What a rollback would actually activate, or "" when nothing would.

        Composer's rule: the newest staged release below the active one, else the
        release baked into the image. The one case this does not offer is a
        target below the baked version — reconcile resets anything under that
        floor on its next pass, so offering it would advertise a rollback that
        gets undone. Better no button than a wrong one.
        """
        active = state.active_version or baked_version
        try:
            staged = self.store.staged_versions()
        except Exception:
            return state.previous_version
        below = [version for version in staged if self._version_is_newer(active, version)]
        if below:
            target = below[-1]
            return "" if self._version_is_newer(baked_version, target) else target
        return baked_version if baked_version and baked_version != active else ""

    def _installed_release_notes(self, version, baked_version):
        """``version``'s notes from its package on disk, or {} when it has none here."""
        try:
            release = self.store.release_path(version)
            if release.is_dir():
                return package_release_notes(release / "dlux", version)
            if version == baked_version:
                package = self._baked_package()
                return package_release_notes(package, version) if package else {}
        except Exception:
            logger.debug("The release notes of DjangoLux %s could not be read.", version, exc_info=True)
        return {}

    def _baked_package(self):
        """The image's own ``dlux`` package, never a release on the runtime volume.

        This process may be running a volume release, which puts that release
        first on the path; the baked one is the first copy outside the volume.
        """
        import dlux

        runtime = self.store.root.resolve()
        candidates = [Path(dlux.__file__).resolve().parent]
        candidates += [Path(entry or os.curdir).resolve() / "dlux" for entry in sys.path]
        for package in candidates:
            if not package.is_relative_to(runtime) and (package / "release-manifest.json").is_file():
                return package
        return None

    @staticmethod
    def _version_is_newer(candidate, current):
        try:
            return Version(str(candidate)) > Version(str(current))
        except ValueError:  # also a number too long for Python to read
            return False

    def _reset_to_baked_image(self, state, baked_version, generation, reason, changed):
        """Activate the baked image release and clear all volume-update metadata.

        Shared by every path that converges the runtime back onto the immutable
        image package: a project-image rebuild, and the recovery fallback when a
        recorded release can no longer be served. Clears the degraded marker —
        baked is the known-good runtime — but leaves generation bumping and worker
        restart to the caller, since those differ per path.
        """
        self.store.write_active(baked_version, source="image", generation=generation)
        reset_fields = {
            "active_version": baked_version,
            "active_wheel_url": "",
            "active_wheel_sha256": "",
            "active_manifest": {},
            "previous_version": "",
            "previous_wheel_url": "",
            "previous_wheel_sha256": "",
            "previous_manifest": {},
            "latest_version": "",
            "latest_wheel_url": "",
            "latest_wheel_sha256": "",
            "latest_manifest": {},
            "latest_compatible": False,
            "latest_reason": reason,
            "generation": generation,
            "degraded": False,
            "degraded_reason": "",
        }
        for field, value in reset_fields.items():
            if getattr(state, field) != value:
                setattr(state, field, value)
                changed.append(field)
        self.store.clear_degraded()
        self.store.set_maintenance(False)

    def _image_activated_since(self, state):
        """True when the generation moved since this row recorded it.

        Composer returns a deployment to its baked package by removing
        ``state/active.json`` and advancing ``state/generation`` (``restore({})``,
        a rollback to the image). A pointer that was lost or deleted leaves the
        generation where it was. Only the second is rebuilt from the volume;
        rebuilding the first would undo the rollback.
        """
        try:
            return self.store.read_generation() != int(state.generation or 0)
        except (OSError, ValueError, TypeError):
            return False

    def _restore_recorded_active(self, state, baked_version, changed):
        """Rewrite a lost or unreadable ``active.json`` from the runtime volume alone.

        Composer stages every release and ``worker`` has no internet, so the
        recorded release is either still under ``releases/`` or beyond reach from
        here: nothing is downloaded or installed. A staged copy is re-activated
        once it passes the check Composer runs before activating one; anything
        else reverts to the baked image. Returns True when the processes must
        restart: ones that booted without a readable pointer run the baked image.
        """
        recorded = state.active_version
        if not recorded or recorded == baked_version:
            self.store.write_active(baked_version, source="image", generation=state.generation)
            self.store.set_generation(state.generation)
            return False
        generation = self.store.read_generation() + 1
        problem = self._staged_release_problem(recorded, baked_version)
        if not problem:
            self.store.write_active(recorded, source="volume", generation=generation)
            self.store.set_generation(generation)
            logger.warning("The runtime pointer was missing or unreadable; it now names staged DjangoLux %s.", recorded)
            return True
        reason = (
            f"The recorded DjangoLux release {recorded} could not be served ({problem}), "
            "so the runtime was reverted to the baked image."
        )
        self._reset_to_baked_image(state, baked_version, generation, reason, changed)
        self.store.set_generation(generation)
        logger.warning("%s", reason)
        return True

    def _staged_release_problem(self, version, baked_version):
        """Why ``releases/<version>`` cannot be re-activated, or "" when it can.

        Applies the version check of Composer's ``verify_release``: the release
        manifest inside the directory must name the version the directory claims. The directory must
        also resolve inside ``releases/`` and be newer than the baked image, the
        two conditions under which the supervisor serves it at all.
        """
        try:
            release = self.store.release_path(version)
        except UpdaterError:
            return "its version is not a valid release version"
        if not self._version_is_newer(release.name, baked_version):
            return "the project image bakes a newer DjangoLux"
        if not release.is_dir():
            return "it is not staged on the runtime volume"
        try:
            release.resolve().relative_to(self.store.releases.resolve())
        except ValueError:
            return "its directory resolves outside the runtime volume's releases"
        try:
            manifest = json.loads((release / "dlux" / "release-manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "its release manifest is missing or unreadable"
        declared = str(manifest.get("version") or "").strip() if isinstance(manifest, dict) else ""
        if declared != release.name:
            return f"its directory contains DjangoLux {declared or 'unknown'}"
        return ""

    def recover_interrupted_run(self):
        """Recover a durable run claimed by a worker that exited unexpectedly."""
        State = _state_model()
        Run = _run_model()
        state = State.load()
        if not state.active_run_token:
            return None
        run = Run.objects.filter(token=state.active_run_token, is_active=True).first()
        if run is None:
            state.active_run_token = ""
            state.save(update_fields=["active_run_token", "updated_at"])
            return None
        if run.status == Run.STATUS_QUEUED:
            return None

        preparing = run.status in (run.STATUS_DOWNLOADING, run.STATUS_BACKING_UP)
        report = {**(run.report or {}), "interrupted": True}
        if preparing:
            report["failed_stage"] = run.status
            self._fail_orphaned_backup(run)
        run.report = report
        run.append_log(_log_line(
            "dlux_update_log_worker_restarted",
            "The update worker restarted before this operation completed.",
        ))
        run.save(update_fields=["report", "progress_log"])
        pointer_switched = bool(report.get("pointer_switched"))
        try:
            if pointer_switched:
                self._restore_interrupted_source(state, run)
                report["pointer_recovered"] = True
                self.restart_worker = True
            elif self.store.maintenance_file.exists():
                active = self.store.read_active(state.baked_version)
                env = (
                    self.store.python_env_for(active["path"])
                    if active["source"] == "volume" else self._image_env()
                )
                self._run_manage(
                    ["collectstatic", "--noinput", "--clear"],
                    env,
                    run,
                    timeout=600,
                )
            self.store.set_maintenance(False)
            self.store.archive_failed_stage(self.store.stage_path(run.token), run.token)
        except Exception as exc:
            report["recovery_failed"] = True
            run.report = report
            run.save(update_fields=["report"])
            self._handle_failure(run, exc)
            return run

        run.report = report
        run.append_log(_log_line("dlux_update_log_recovery_done", "Interrupted operation recovery completed."))
        run.save(update_fields=["report", "progress_log"])
        status = (
            run.STATUS_ROLLED_BACK
            if pointer_switched and run.action == run.ACTION_APPLY
            else run.STATUS_FAILED
        )
        error = INTERRUPTED_BACKUP if preparing and status == run.STATUS_FAILED else ""
        self._complete(run, status=status, report=report, error=error)
        return run

    def _fail_orphaned_backup(self, run):
        """Fail the backup that ``run``'s dead worker left unfinished, without a retry: its update is over.

        One that a living process still builds is left alone.
        """
        from dlux.backup import fail_lost_system_backup

        if not run.backup_token:
            return
        try:
            with self.store.backup_lock(exclusive=True) as nobody_builds, transaction.atomic():
                # Only the first attempt is built under the lock; a retry is a task of its own,
                # which waits for the row here and then finds it ended.
                backup = apps.get_model("dlux", "SystemBackup").objects.select_for_update().filter(
                    token=run.backup_token, attempt_count__lte=1,
                ).first()
                if nobody_builds and backup is not None:
                    fail_lost_system_backup(backup.pk, retryable=False)
        except Exception:
            logger.warning("Could not end the backup of an interrupted update.", exc_info=True)

    def recover_lost_operation(self):
        """End an update whose worker died while it was still this side's work.

        Called at the start of a state tick. An update is prepared inside one tick
        and ticks never overlap, so one still being prepared here has nobody left.
        """
        from . import package_request
        from .image_update import active_image_update, read_composer_ack, requested_token

        Run = _run_model()
        run = Run.objects.filter(
            token=_state_model().load().active_run_token,
            is_active=True,
            action__in=(Run.ACTION_APPLY, Run.ACTION_ROLLBACK),
        ).exclude(status__in=(Run.STATUS_QUEUED, Run.STATUS_APPLYING)).first()
        if run is not None:
            handed_off = run.token in (
                package_request.pending_token(self.store),
                str(package_request.read_ack(self.store).get("token") or ""),
            )
            if handed_off:
                self._transition(run, run.STATUS_APPLYING)
            else:
                self.recover_interrupted_run()
        row = active_image_update()
        if row is not None and row.status == row.STATUS_BACKING_UP:
            if row.token in (requested_token(self.store), str(read_composer_ack(self.store).get("token") or "")):
                row.status = row.STATUS_AWAITING_RECREATE
                row.handoff_at = timezone.now()
                row.save(update_fields=["status", "handoff_at"])
                return
            try:
                self.store.set_maintenance(False)
            except Exception:
                logger.warning("Could not clear maintenance after an interrupted update.", exc_info=True)
            self._fail_orphaned_backup(row)
            self._fail_image_update(row, UpdaterError(INTERRUPTED_BACKUP))

    def _restore_interrupted_source(self, state, run):
        source_version = str(run.source_version or "").strip()
        if not source_version:
            raise UpdaterError("The interrupted update has no recorded source release.")
        if source_version == state.baked_version:
            source = "image"
            env = self._image_env()
        else:
            source_path = self.store.release_path(source_version)
            if not source_path.is_dir():
                raise UpdaterError("The interrupted update's source release is unavailable.")
            source = "volume"
            env = self.store.python_env_for(source_path)

        next_generation = self.store.read_generation() + 1
        self.store.write_active(source_version, source=source, generation=next_generation)
        self._select_state_version(state, source_version, next_generation)
        try:
            self._run_manage(
                ["collectstatic", "--noinput", "--clear"],
                env,
                run,
                timeout=600,
            )
        finally:
            self.store.bump_generation()

    @staticmethod
    def _select_state_version(state, version, generation):
        fields = ("version", "wheel_url", "wheel_sha256", "manifest")
        if state.active_version != version:
            if state.previous_version != version:
                raise UpdaterError("The interrupted update source is absent from runtime state.")
            active = {field: getattr(state, f"active_{field}") for field in fields}
            previous = {field: getattr(state, f"previous_{field}") for field in fields}
            for field in fields:
                setattr(state, f"active_{field}", previous[field])
                setattr(state, f"previous_{field}", active[field])
        state.generation = generation
        state.save()

    def claim_next(self):
        Run = _run_model()
        with transaction.atomic():
            run = Run.objects.select_for_update().filter(
                status=Run.STATUS_QUEUED,
                is_active=True,
            ).order_by("created_at").first()
            if not run:
                return None
            run.started_at = timezone.now()
            run.status = Run.STATUS_CHECKING if run.action == Run.ACTION_CHECK else Run.STATUS_DOWNLOADING
            run.append_log(_log_line(f"dlux_update_log_started_{run.action}", f"Started {run.action} request."))
            run.save(update_fields=["started_at", "status", "progress_log"])
            return run

    def process_next(self):
        run = self.claim_next()
        if not run:
            return None
        try:
            if run.action == run.ACTION_CHECK:
                self._process_check(run)
            elif run.action == run.ACTION_APPLY:
                self._process_apply(run)
            else:
                self._process_rollback(run)
        except Exception as exc:
            self._handle_failure(run, exc)
        return run

    def _transition(self, run, status, message=""):
        run.status = status
        if message:
            run.append_log(message)
        run.save(update_fields=["status", "progress_log"])
        self._mirror_inline_progress(run)

    def _mirror_inline_progress(self, run, status=""):
        """Mirror an inline apply/rollback run's phase to the proxy-served
        deploy-status.json / deploy-log.txt on the shared volume.

        The run's own status API is served by ``web``, which the proxy walls off
        with a 503 the moment the maintenance flag is written — so every phase
        from ``maintenance`` through ``verifying_health`` is invisible to the
        browser polling web. These two files are served straight off the volume
        by the proxy (which stays up), so the live modal and the full-page
        maintenance view keep advancing. Best-effort: a mirror failure must never
        derail the update itself.
        """
        Run = _run_model()
        if run.action not in (Run.ACTION_APPLY, Run.ACTION_ROLLBACK):
            return
        if run.status == Run.STATUS_APPLYING and not status:
            # Composer is executing and publishes its own phases to this file.
            # Mirroring "inline" over them would blank the modal's progress until
            # its next write — and it is the only progress there is to show.
            return
        try:
            from .image_update import write_deploy_log, write_deploy_status

            write_deploy_status(
                self.store,
                status or run.status,
                kind="inline",
                run_token=run.token,
                action=run.action,
                error=_public_text(run.error)[:1000],
            )
            write_deploy_log(self.store, _public_text(run.progress_log))
        except Exception:
            logger.warning("Failed to mirror inline update progress to the shared volume.", exc_info=True)

    def _complete(self, run, *, report=None, status=None, error=""):
        status = status or run.STATUS_COMPLETED
        with transaction.atomic():
            state = _state_model().objects.select_for_update().get(pk=1)
            run.finish(status, report=report, error=error)
            run.save(update_fields=[
                "status", "is_active", "completed_at", "error", "report", "progress_log",
            ])
            if state.active_run_token == run.token:
                state.active_run_token = ""
                state.save(update_fields=["active_run_token", "updated_at"])
        # Publish the terminal phase to the shared volume too, so a browser still
        # behind the maintenance wall sees the run finish rather than freezing on
        # the last phase before web became reachable again.
        self._mirror_inline_progress(run)
        # The runtime is now durably on the new release — let admins know.
        if run.action == run.ACTION_APPLY and status == run.STATUS_COMPLETED:
            self._forget_old_session_rows(run.source_version)
            self._notify_admins_app_updated(run)

    def _forget_rows_after_rollback(self):
        from ..cache_sessions import forget_rows_after_rollback

        try:
            with transaction.atomic():
                forget_rows_after_rollback()
        except Exception:
            logger.warning("Could not clear the session rows of an earlier release.", exc_info=True)

    def _forget_old_session_rows(self, source_version):
        from ..cache_sessions import forget_rows_from_before

        try:
            forget_rows_from_before(source_version)
        except Exception:
            logger.warning("Could not clear the session rows of an earlier release.", exc_info=True)

    def _notify_admins_app_updated(self, run):
        """Post a notification to admins (superusers) that DjangoLux was updated.

        Best-effort and fully isolated: a notification failure must never affect
        the (already durably-committed) update lifecycle.
        """
        try:
            from django.contrib.auth import get_user_model
            from django.urls import NoReverseMatch, reverse

            from ..notifications import notify
            from ..translations import get_strings

            version = str((run.report or {}).get("active_version") or "").strip()
            admins = list(get_user_model().objects.filter(is_active=True, is_superuser=True))
            if not admins:
                return
            try:
                target_url = reverse("options_view")
            except NoReverseMatch:
                target_url = ""
            s = get_strings()
            title = s.get("notif_app_updated_title", "DjangoLux updated")
            template = s.get(
                "notif_app_updated_message",
                "DjangoLux was updated to version {version}.",
            )
            message = template.replace("{version}", version) if version else template
            notify.success(
                message,
                title=title,
                recipients=admins,
                category="system",
                action="dlux_update_applied",
                source="updater",
                target_url=target_url,
                metadata={"version": version, "message_key": "notif_app_updated_message"},
            )
        except Exception:
            logger.warning("Failed to emit the app-updated admin notification.", exc_info=True)

    def _process_check_via_composer(self, run):
        """Ask Composer for a fresh check; ``tick_check_request`` finishes the run.

        Reading the report straight away would show whatever the agent found on
        its last interval check, which is what "Check for updates" must not do.
        """
        try:
            check_policy.write_request(self.store, run.token)
        except Exception:
            logger.warning("Could not request a Composer check; reading its last report.", exc_info=True)
            return self._finish_check_from_report(run, answered=False)
        run.report = {"check_requested_at": timezone.now().isoformat()}
        run.append_log(_log_line("dlux_update_log_check_requested", "Asked Composer for a fresh check."))
        run.save(update_fields=["report", "progress_log"])
        return None

    def tick_check_request(self):
        """Finish a check run once Composer acknowledges it, or once it times out."""
        Run = _run_model()
        run = Run.objects.filter(
            action=Run.ACTION_CHECK, status=Run.STATUS_CHECKING, is_active=True,
        ).order_by("created_at").first()
        if run is None:
            return None
        requested_at = str((run.report or {}).get("check_requested_at") or "")
        if not requested_at:
            return None
        answered = check_policy.acknowledged(self.store, run.token)
        if not answered:
            started = _moment(requested_at)
            waited = (timezone.now() - started).total_seconds() if started else None
            if waited is not None and waited < check_policy.REQUEST_TIMEOUT_SECONDS:
                return None
            run.append_log(_log_line(
                "dlux_update_log_check_no_answer",
                "Composer did not finish the check in time; showing its last report. "
                "A later answer appears on the card by itself.",
            ))
            run.save(update_fields=["progress_log"])
        try:
            self._finish_check_from_report(run, answered=answered)
        except Exception as exc:
            self._handle_failure(run, exc)
        return run

    def follow_composer_report(self):
        """Take over a report Composer wrote after the last check.

        Composer checks on the interval the card sets, and it finishes a slow
        check after the run that asked for it gave up. Runs on the state tick.
        A channel switch is left to the check it owes, and a scheduled check
        that failed does not withdraw the last answer: only the check someone
        is waiting for reports its failure.
        """
        from . import package_request

        if not updates_enabled():
            return False
        state = _state_model().load()
        if state.active_run_token or state.last_checked_at is None:
            return False
        report = package_request.read_availability(self.store)
        reported_at = _moment(report.get("checked_at"))
        if reported_at is None or reported_at <= state.last_checked_at:
            return False
        chosen = selected_channel(state)
        if str(report.get("channel") or chosen) != chosen:
            return False
        failed = bool(report.get("error") or report.get("error_code"))
        if failed and state.last_check_error != CHECK_NO_ANSWER:
            return False
        self._apply_report(state, report, min(reported_at, timezone.now()))
        return True

    def _finish_check_from_report(self, run, *, answered=True):
        """Read what Composer published instead of reaching PyPI.

        Composer resolves, downloads and verifies the wheel in
        `composer dlux-update --check`, so the manifest — the only authority on
        `inline_safe` — has already been read from the artifact itself. This is
        the last piece that made DjangoLux talk to the network.

        When Composer did not answer in time (``answered`` is false), a report
        older than the request says nothing about now: an offer in it stands,
        but "up to date" does not, and the run ends with ``CHECK_NO_ANSWER``.
        """
        from . import package_request

        state = _state_model().load()
        report = package_request.read_availability(self.store)
        if report and not answered:
            asked_at = _moment((run.report or {}).get("check_requested_at")) or run.created_at
            reported_at = _moment(report.get("checked_at"))
            fresh = bool(reported_at and reported_at >= asked_at)
            if not fresh and not self._report_offers_release(state, report):
                state.last_checked_at = timezone.now()
                state.last_check_error = CHECK_NO_ANSWER
                state.save(update_fields=["last_checked_at", "last_check_error", "updated_at"])
                self._complete(run, report={"update_available": False, "unanswered": True})
                return

        if not report:
            state.last_checked_at = timezone.now()
            state.last_check_error = CHECK_NO_REPORT
            state.latest_compatible = False
            state.save()
            run.append_log(state.last_check_error)
            run.save(update_fields=["progress_log"])
            self._complete(run, report={"update_available": False, "unknown": True})
            return

        line, outcome = self._apply_report(state, report, timezone.now())
        if "version" in outcome:
            run.target_version = outcome["version"]
        run.append_log(line)
        run.save(update_fields=["target_version", "progress_log"])
        self._complete(run, report=outcome)

    def _report_offers_release(self, state, report):
        """Whether ``report`` names a newer release this deployment would be shown."""
        if report.get("error") or report.get("error_code"):
            return False
        version = str(report.get("version") or "").strip()
        return bool(
            version
            and self._version_is_newer(version, state.active_version or state.baked_version)
            and version not in (state.skipped_versions or [])
            and not self._prerelease_off_channel(version, state)
        )

    def _apply_report(self, state, report, checked_at):
        """Store Composer's report on the state row: ``(log line, run report)``."""
        from . import package_request

        state.last_checked_at = checked_at
        fields = ["last_checked_at", "last_check_error", "latest_compatible", "updated_at"]
        if report.get("error") or report.get("error_code"):
            state.last_check_error = self._check_error_text(report)[:4000]
            state.latest_compatible = False
            state.save(update_fields=fields)
            line = _log_line(
                "dlux_update_log_check_failed",
                "Composer could not check for updates: {error}",
                error=state.last_check_error,
            )
            return line, {"update_available": False, "error": state.last_check_error}

        state.last_check_error = ""
        current = state.active_version or state.baked_version
        version = str(report.get("version") or "").strip()
        newer = bool(version) and self._version_is_newer(version, current)
        skipped = version in (state.skipped_versions or [])
        inline_safe = bool(report.get("inline_safe"))
        # Composer resolves the candidate from the same policy file, so this
        # normally agrees. It is checked again because the two sides can drift
        # for a tick after an opt-out, and the safe drift is to offer less.
        ineligible = self._prerelease_off_channel(version, state)

        state.latest_version = version or current
        state.latest_manifest = package_request.availability_notes(report)
        state.latest_compatible = bool(newer and inline_safe and not skipped and not ineligible)
        if not newer:
            state.latest_reason = "DjangoLux is up to date."
        elif ineligible:
            state.latest_reason = ineligible
        elif skipped:
            state.latest_reason = f"DjangoLux {version} was skipped for this deployment."
        elif not inline_safe:
            state.latest_reason = report.get("reason") or (
                f"DjangoLux {version} requires a project image rebuild."
            )
        else:
            state.latest_reason = ""
        state.save(update_fields=[*fields, "latest_version", "latest_manifest", "latest_reason"])
        line = state.latest_reason or _log_line(
            "dlux_update_log_available", "DjangoLux {version} is available.", version=version,
        )
        return line, {
            "update_available": state.latest_compatible,
            "version": state.latest_version,
            "inline_safe": inline_safe,
        }

    @staticmethod
    def _check_error_text(report):
        """Composer's error, worded so ``composer_floor_error`` can read it back.

        Composer 1.12.1 and later also send the refusal as ``error_code`` and
        ``error_params``; those win over whatever the English text says.
        """
        text = str(report.get("error") or "").strip()
        params = report.get("error_params")
        if report.get("error_code") != "composer_floor" or not isinstance(params, dict):
            return text
        floor = {key: str(params.get(key) or "").strip() for key in ("release", "requires", "running")}
        if not all(floor.values()) or composer_floor_error(text) == floor:
            return text
        canonical = (
            f"DjangoLux {floor['release']} requires Composer {floor['requires']}; "
            f"this deployment is running {floor['running']}."
        )
        rest = text.replace(canonical, "").strip() if composer_floor_error(text) is None else ""
        return f"{canonical} {rest}".strip()

    def _prerelease_off_channel(self, version, state):
        """A reason string when ``version`` is a prerelease this channel bars."""
        text = str(version or "").strip()
        if not text:
            return ""
        try:
            parsed = Version(text)
        except InvalidVersion:
            return ""
        if not parsed.is_prerelease:
            return ""
        if channel.prereleases_allowed(selected_channel(state)):
            return ""
        return (
            f"DjangoLux {text} is a prerelease. Turn on \u201cInclude beta releases\u201d "
            "to install it."
        )

    def _process_check(self, run):
        return self._process_check_via_composer(run)

    def _handoff_to_composer(self, run, mode):
        """Write the intent Composer's executor watches, and wait for its ack.

        The run row stays the source of truth for the admin UI; Composer owns the
        staging, the restart and the rollback decision.
        """
        from . import ops, package_request

        pending = package_request.pending_token(self.store)
        if pending:
            raise UpdaterError("Composer is already performing a DjangoLux update.")
        if mode == package_request.APPLY:
            problem = runtime_space_problem(self.store)
            if problem:
                raise UpdaterError(problem)
        # The snapshot comes first and must succeed: Composer is only told to
        # swap code once there is a backup to come back to. This step lived in
        # the in-container executor and was lost with it in 1.10.0, so inline
        # updates ran without the backup the settings page promises.
        phase = "pre-rollback" if mode == package_request.ROLLBACK else "pre-update"
        self._transition(run, run.STATUS_BACKING_UP, self._backup_phase_message(run, phase))
        backup = self._create_backup(run)
        if backup is not None:
            run.backup_token = backup.token
            run.save(update_fields=["backup_token"])
        state = _state_model().load()
        target = "" if mode == package_request.ROLLBACK else (run.target_version or state.latest_version or "")
        if target and run.target_version != target:
            # Completion checks the active release against this.
            run.target_version = target
            run.save(update_fields=["target_version"])
        if not type(run).objects.filter(pk=run.pk, is_active=True).exists():
            raise UpdaterError("This update was ended while its backup was still running.")
        # No operation_id: `control_operation_id` belongs to DluxImageUpdate, the
        # row the agent bridge creates for a control-plane `dlux.image_update`.
        # A package run is always local — the bridge accepts no package action —
        # and Composer correlates it by the run's own token. Reading that field
        # off this model raised AttributeError before the request was ever
        # written, so no hand-off could reach Composer at all.
        # Said before Composer can begin: whatever the page reads from the volume until
        # Composer's first step is then "applying", never the backup that is over. An older
        # Composer writes no steps and its maintenance page does not know that word; there
        # the file is read only while the services restart.
        steps = ops.reports_package_steps(ops.resident_composer_version(self.store))
        self._mirror_inline_progress(run, run.STATUS_APPLYING if steps else run.STATUS_RESTARTING)
        package_request.write_request(
            self.store,
            mode=mode,
            target_version=target,
            backup_mode=run.backup_mode,
            token=run.token,
        )
        self._transition(
            run,
            run.STATUS_APPLYING,
            _log_line(
                f"dlux_update_log_handoff_{mode}",
                f"Handed the {mode} to Composer; it stages, restarts and health-gates it.",
            ),
        )
        return True

    def _process_apply(self, run):
        from . import package_request

        # Queued before the policy changed: refuse before the backup and hand-off.
        if not update_policy.allows(update_policy.INLINE_UPDATE, self.store):
            raise UpdaterError(update_policy.refusal(update_policy.INLINE_UPDATE))
        return self._handoff_to_composer(run, package_request.APPLY)

    def _process_rollback(self, run):
        from . import package_request

        return self._handoff_to_composer(run, package_request.ROLLBACK)

    @staticmethod
    def _backup_phase_message(run, phase):
        Run = _run_model()
        mode = getattr(run, "backup_mode", Run.BACKUP_DATA) or Run.BACKUP_DATA
        action = "rollback" if phase == "pre-rollback" else "update"
        if mode == Run.BACKUP_SKIP:
            return _log_line(
                f"dlux_update_log_backup_skip_{action}", f"Skipping the {phase} backup (operator choice)."
            )
        scope = "full" if mode == Run.BACKUP_FULL else "data-only"
        key = "full" if mode == Run.BACKUP_FULL else "data"
        return _log_line(
            f"dlux_update_log_backup_{key}_{action}", f"Creating a {scope} {phase} DjangoLux backup."
        )

    def _create_backup(self, run):
        """Create the pre-update/-rollback backup per the run's backup_mode.

        Returns the SystemBackup, or None when the operator chose to skip it.
        Quick (data-only) is the default; an inline update never touches media on
        disk, so copying unchanged uploads would only slow a quick update. The
        runner reads media_included off the row so the choice survives the task handoff.
        """
        from dlux.backup import run_system_backup

        Run = _run_model()
        mode = getattr(run, "backup_mode", Run.BACKUP_DATA) or Run.BACKUP_DATA
        if mode == Run.BACKUP_SKIP:
            return None
        SystemBackup = apps.get_model("dlux", "SystemBackup")
        with self.store.backup_lock() as locked:
            backup = SystemBackup.objects.create(
                requested_by_username=run.requested_by_username,
                trigger=SystemBackup.TRIGGER_UPDATE,
                media_included=(mode == Run.BACKUP_FULL),
            )
            if locked:
                # Named before it is built, for whoever finds this update without its worker.
                run.backup_token = backup.token
                run.save(update_fields=["backup_token"])
            run_system_backup(backup.pk)
        backup.refresh_from_db()
        if backup.status != SystemBackup.STATUS_COMPLETED:
            raise UpdaterError("The required pre-update system backup failed.")
        return backup

    # --- image-level (full container) updates ---------------------------------
    # Separate from the inline wheel lifecycle above. Driven from the worker
    # loop via tick_image_update(); the actual pull/recreate is done by the
    # external Composer agent, and finalized by reading its deploy-status.

    def tick_image_update(self):
        """Advance the single active image update, if any. No-op otherwise.

        Never touches DluxUpdateRun / active_run_token, so the inline worker's
        durable-run recovery is unaffected.
        """
        from .image_update import active_image_update

        row = active_image_update()
        if row is None:
            return None
        try:
            if row.status == row.STATUS_PENDING:
                self._begin_image_update(row)
            elif row.status == row.STATUS_AWAITING_RECREATE:
                self._finalize_image_update(row)
        except Exception as exc:
            try:
                self.store.set_maintenance(False)
            except Exception:
                pass
            self._fail_image_update(row, exc)
        return row

    def tick_package_update(self):
        """Finish a run Composer executed. No-op unless one is waiting.

        The hand-off ends at `write_request`: nothing in this process can see
        what Composer then did. Its ack on the shared volume — token plus exit
        code — is the only completion signal there is, and without reading it a
        handed-off run stayed active for ever, which made `queue_run` refuse
        every later update on the deployment.
        """
        from . import package_request

        Run = _run_model()
        state = _state_model().load()
        if not state.active_run_token:
            return None
        run = Run.objects.filter(
            token=state.active_run_token,
            is_active=True,
            status=Run.STATUS_APPLYING,
        ).first()
        if run is None:
            return None

        ack = package_request.read_ack(self.store)
        if str(ack.get("token") or "").strip() != run.token:
            return self._expire_stale_handoff(run)
        try:
            exit_code = int(ack.get("exit_code", 0) or 0)
        except (TypeError, ValueError):
            exit_code = 1

        # Composer changed the release on the volume; the versions this row
        # reports are stale until they are read again.
        try:
            self.reconcile()
        except Exception:
            logger.warning("Could not reconcile state after Composer's update.", exc_info=True)

        detail = package_request.read_result(run.token, self.store)
        steps = detail.get("log", [])[:-1]  # Its last line is the message, added below.
        detail = detail or package_request.composer_progress(self.store) or {}
        message, whole = _one_line(detail.get("message"))
        whole = str(detail.get("detail") or "") or whole
        report = {**(run.report or {}), "composer_exit_code": exit_code}
        if exit_code and whole:
            # Shown to administrators on the card. It stays out of the run's log, which
            # is mirrored to a file anyone can read while web is down.
            report["composer_detail"] = _sanitize(whole, limit=16000)

        if exit_code == 0:
            verdict = self._verify_handoff(run, report)
            if verdict is None:
                return None
            for line in steps:
                run.append_log(line)
            # Whatever Composer did, the active release is not the one whose
            # static files are in the volume.
            report["static_collected"] = self._collect_static_after_handoff(run)
            if verdict:
                run.report = report
                run.save(update_fields=["report"])
                self._handle_failure(run, UpdaterError(verdict))
                return run
            run.append_log(message or _log_line("dlux_update_log_composer_applied", "Composer applied the release."))
            run.save(update_fields=["progress_log"])
            self._complete(run, report=report)
            return run

        # Composer failed or rolled back: whatever is active now still needs its
        # own static files.
        for line in steps:
            run.append_log(line)
        report["static_collected"] = self._collect_static_after_handoff(run)
        message = message or package_request.composer_failure(run.token, self.store)

        if exit_code == 3:
            # Composer's "needs a human": the rollback did not come back healthy
            # either, so nothing automatic should touch this deployment again.
            message = message or (
                "Composer rolled the release back and the previous one did not become "
                "healthy either. The deployment needs an operator."
            )
        elif not message:
            message = _log_line(
                "dlux_update_log_composer_failed",
                "Composer could not apply the release (exit {code}).",
                code=exit_code,
            )

        # With exit 3 the earlier release is active but does not run: nothing was undone.
        if detail.get("rolled_back") and exit_code != 3 and not detail.get("critical"):
            run.append_log(message)
            self._complete(
                run, status=Run.STATUS_ROLLED_BACK, report=report, error=message,
            )
            return run

        run.report = report
        run.save(update_fields=["report"])
        self._handle_failure(run, UpdaterError(message))
        return run

    def _verify_handoff(self, run, report):
        """Check what Composer's success ack claims before reporting it.

        Returns "" when the active release is the one the run asked for and the
        processes run it, a failure message when they do not, or None while a
        process has not restarted onto it yet (the tick asks again, for at most
        ``HANDOFF_VERIFY_WINDOW``). ``report`` gains what was found.
        """
        running = running_version()
        try:
            active = self.store.read_active(get_baked_version())
        except Exception as exc:
            return f"Composer reported success, but the active release cannot be read: {_sanitize(exc)}"
        active_version = str(active.get("version") or "")
        report["active_version"] = active_version
        held = active.get("held") or {}
        why = f" ({held.get('reason')})" if held else ""
        if run.action == run.ACTION_APPLY:
            target = str(run.target_version or "").strip()
            if target and not _same_version(active_version, target):
                return (
                    f"Composer reported that it applied DjangoLux {target}, but the active "
                    f"release is {active_version}{why}."
                )
        elif run.action == run.ACTION_ROLLBACK:
            source = str(run.source_version or "").strip()
            if source and _same_version(active_version, source):
                return f"Composer reported a rollback, but DjangoLux {active_version} is still active{why}."

        lagging = []
        report["worker_version"] = str(running)
        if not _same_version(running, active_version):
            lagging.append(f"the worker runs {running}")
        web_version, web_problem = probe_web_version()
        report["web_version"] = web_version
        if web_problem:
            report["web_probe"] = web_problem
            if not report.get("web_probe_logged"):
                report["web_probe_logged"] = True
                run.append_log(_log_line(
                    "dlux_update_log_web_unchecked",
                    "The web version could not be checked: {problem}",
                    problem=web_problem,
                ))
        elif not _same_version(web_version, active_version):
            lagging.append(f"web runs {web_version}")
        if not lagging:
            return ""
        now = timezone.now()
        since = _parse_iso(report.get("verify_since"))
        if since is None:
            report["verify_since"] = now.isoformat()
            run.report = report
            run.save(update_fields=["report", "progress_log"])
            since = now
        if now - since < HANDOFF_VERIFY_WINDOW:
            return None
        minutes = int(HANDOFF_VERIFY_WINDOW.total_seconds() // 60)
        return (
            f"DjangoLux {active_version} is active, but {' and '.join(lagging)} "
            f"{minutes} minutes after Composer reported success."
        )

    def _collect_static_after_handoff(self, run):
        """Collect the now-active release's static files.

        The inline path collects them as one of its own steps, but `_process_apply`
        returns at the hand-off long before reaching it — so on a Composer-executed
        stack, which is the default since 1.8.0, nothing did. The deployment kept
        serving the previous release's CSS and JS against the new release's
        templates until something else happened to run `collectstatic`, and the
        symptom is an app that looks half-updated: unstyled controls, dead scripts,
        and no error anywhere to explain it.

        Composer restarts the containers, so this process is already running the
        active release; the release path is put on `PYTHONPATH` anyway so the
        collected files can never come from the baked image instead.

        Nothing in here may escape. Reading the runtime volume can fail on its own
        — a read-only mount, a corrupt `active.json` — and an exception out of the
        tick would leave the run active for ever, which makes `queue_run()` refuse
        every later update. A deployment that cannot collect its static files must
        still be able to take the update that fixes that.
        """
        try:
            state = _state_model().load()
            active = self.store.read_active(state.baked_version)
            env = (
                self.store.python_env_for(active["path"])
                if active.get("source") == "volume" and active.get("path")
                else self._image_env()
            )
            self._run_manage(
                ["collectstatic", "--noinput", "--clear"], env, run, timeout=600,
            )
        except Exception as exc:
            # Composer swapped and health-checked the release, so it is genuinely
            # active; failing the run would misreport that. But static that does
            # not match the templates is precisely the failure that hides, so it
            # is recorded and named rather than swallowed.
            logger.warning(
                "Could not collect static files after Composer's update.", exc_info=True
            )
            run.append_log(_log_line(
                "dlux_update_log_static_failed",
                "The release is active, but its static files could not be collected: {error} "
                "Until `manage.py collectstatic --noinput --clear` is run on the "
                "deployment it will serve the previous release's CSS and JS.",
                error=exc,
            ))
            run.save(update_fields=["progress_log"])
            return False
        return True

    def _expire_stale_handoff(self, run):
        """Fail a hand-off Composer never acknowledged, but only well past the
        point where it could still be working.

        Composer's own operation is bounded — download, swap, restart, health
        wait — so an ack this far out means its executor died or never saw the
        request. Leaving the run active instead would be worse than a wrong
        verdict: it blocks every future update, and the release it was applying
        may well be active anyway.
        """
        started = run.started_at or run.created_at
        if not started:
            return None
        waited = timezone.now() - started
        free = runtime_free_bytes(self.store)
        if free is not None and free < RUNTIME_FULL_BYTES and waited > RUNTIME_FULL_GRACE:
            # A full volume leaves Composer unable to write its status or its ack,
            # so waiting out the hand-off timeout would only block every update.
            self._handle_failure(run, UpdaterError(
                "The DjangoLux runtime volume is full, so Composer could not report on the "
                "update. Free space on the volume (leftovers in staging/, old releases/), "
                "check what the Options card reports as installed, then try again."
            ), stage=run.STATUS_PREFLIGHT)
            return run
        if waited <= PACKAGE_HANDOFF_TIMEOUT:
            return None
        minutes = int(PACKAGE_HANDOFF_TIMEOUT.total_seconds() // 60)
        self._handle_failure(run, UpdaterError(
            f"Composer did not acknowledge the update within {minutes} minutes. "
            "Check the composer-executor logs — the release may or may not be active; "
            "the Options card reports what is actually installed."
        ))
        return run

    def tick_control_link(self):
        """Apply queued Control Panel pairing actions onto the agent bridge.

        The web tier records intent in ``DluxControlLinkRequest`` because its
        runtime mount is read-only; this worker owns the only read-write mount.
        An applied row is deleted immediately, so the one-use pairing token is at
        rest for at most one tick. A failed row is kept with its token cleared so
        the tile can surface the error.

        Also retires a published request the agent has already confirmed, which
        the read-only web tier cannot clean up itself.
        """
        from ..models import DluxControlLinkRequest
        from . import control_link

        applied = 0
        for row in DluxControlLinkRequest.objects.filter(error="").order_by("created_at"):
            try:
                if row.action == DluxControlLinkRequest.ACTION_CANCEL:
                    control_link.clear_enroll_request(self.store)
                else:
                    control_link.write_enroll_request(
                        self.store,
                        row.control_url,
                        row.pairing_token,
                        operation_id=row.operation_id,
                    )
            except Exception as exc:
                row.pairing_token = ""
                row.error = str(exc)[:500]
                row.save(update_fields=["pairing_token", "error"])
                continue
            row.delete()
            applied += 1

        status = control_link.read_agent_status(self.store) or {}
        published = control_link.read_enroll_request(self.store)
        last = status.get("last_enroll") if isinstance(status.get("last_enroll"), dict) else {}
        if (
            published
            and last.get("operation_id") == published.get("operation_id")
            and last.get("state") == "ok"
        ):
            control_link.clear_enroll_request(self.store)
        self._detect_control_link_disconnect(status)
        return applied

    def _detect_control_link_disconnect(self, status):
        """Alert admins once when a previously-connected Control Panel enrollment
        drops (revoked, or the agent is no longer enrolled).

        The web tier can render the disconnected state on the panel, but a
        superadmin who never opens that page would not know. Detection lives here
        because only the worker has the read-write runtime mount for the dedup
        marker. Fully isolated — a failure never affects the tick.
        """
        from . import control_link

        try:
            control_url = str(status.get("control_url") or "").strip()
            connected = bool(status.get("enrolled")) and not bool(status.get("revoked"))
            notice = control_link.read_link_notice(self.store)
            if connected:
                # Record the live connection and re-arm, so a later drop alerts
                # again (and a move to a different panel re-arms too).
                if notice.get("connected_url") != control_url or notice.get("disconnect_notified"):
                    control_link.write_link_notice(
                        self.store, {"connected_url": control_url, "disconnect_notified": False}
                    )
                return
            # Not connected: only alert if we actually witnessed a prior connection
            # (never for a deployment that was already disconnected on first sight).
            prior = str(notice.get("connected_url") or "").strip()
            if prior and not notice.get("disconnect_notified"):
                self._notify_admins_control_link_disconnected(prior, bool(status.get("revoked")))
                control_link.write_link_notice(
                    self.store, {"connected_url": prior, "disconnect_notified": True}
                )
        except Exception:
            logger.warning("Control-link disconnect detection failed.", exc_info=True)

    def _notify_admins_control_link_disconnected(self, control_url, revoked):
        try:
            from django.contrib.auth import get_user_model
            from django.urls import NoReverseMatch, reverse

            from ..notifications import notify
            from ..translations import get_strings

            admins = list(get_user_model().objects.filter(is_active=True, is_superuser=True))
            if not admins:
                return
            try:
                target_url = reverse("control_panel")
            except NoReverseMatch:
                target_url = ""
            s = get_strings()
            title = s.get("notif_control_link_disconnected_title", "Control Panel disconnected")
            if revoked:
                template = s.get(
                    "notif_control_link_revoked_message",
                    "This deployment's Control Panel enrollment ({url}) was revoked. "
                    "Local updates still work; pair again to reconnect.",
                )
            else:
                template = s.get(
                    "notif_control_link_disconnected_message",
                    "This deployment is no longer connected to its Control Panel ({url}). "
                    "Pair again to reconnect.",
                )
            message = template.replace("{url}", control_url)
            notify.warning(
                message,
                title=title,
                recipients=admins,
                category="system",
                action="control_link_disconnected",
                source="updater",
                target_url=target_url,
                metadata={"control_url": control_url, "revoked": bool(revoked)},
            )
        except Exception:
            logger.warning("Failed to emit the control-link disconnect notification.", exc_info=True)

    def _begin_image_update(self, row):
        from .image_update import write_composer_trigger, write_deploy_log, write_deploy_status

        # Queued before the policy changed: refuse before the backup and maintenance.
        if not update_policy.allows(update_policy.IMAGE_UPDATE, self.store):
            raise UpdaterError(update_policy.refusal(update_policy.IMAGE_UPDATE))
        # Publish an initial status immediately so the live progress page shows
        # "preparing" (not a stale 'ready' from a previous update) while we back
        # up and enter maintenance, before composer takes over the status file.
        # The log goes with it: composer only clears it once it picks the request
        # up, after the backup, and until then the previous update's log showed.
        write_deploy_status(self.store, "preparing")
        write_deploy_log(self.store, "")
        row.status = row.STATUS_BACKING_UP
        row.append_log(_log_line("dlux_update_log_image_backup", "Creating pre-update backup."))
        row.save(update_fields=["status", "progress_log"])
        backup = self._create_backup(row)
        if backup is not None:
            row.backup_token = backup.token
            row.save(update_fields=["backup_token"])
        # Maintenance stays on until composer finishes (success: cleared by the
        # new container's reconcile reset-to-baked; failure/no-recreate: cleared
        # by _finalize_image_update).
        self.store.set_maintenance(True, token=row.token)
        write_composer_trigger(self.store, row)
        row.status = row.STATUS_AWAITING_RECREATE
        row.handoff_at = timezone.now()
        row.append_log(_log_line(
            "dlux_update_log_image_handoff", "Maintenance enabled; requested image recreate from composer."
        ))
        row.save(update_fields=["status", "handoff_at", "progress_log"])

    def _finalize_image_update(self, row):
        from django.utils.dateparse import parse_datetime

        from .image_update import (
            HANDOFF_START_TIMEOUT_SECONDS,
            HANDOFF_TIMEOUT_SECONDS,
            read_composer_ack,
            read_deploy_status,
        )

        doc = read_deploy_status(self.store)
        dstatus = str(doc.get("status") or "")
        ack = read_composer_ack(self.store)
        ack_matches = str(ack.get("token") or "") == str(row.token)
        try:
            ack_exit_code = int(ack.get("exit_code")) if ack_matches else None
        except (TypeError, ValueError):
            ack_exit_code = None
        # composer rewrites deploy-status every run; only trust one written
        # at/after our hand-off so a stale 'ready' from a prior update is ignored.
        fresh = row.handoff_at is None
        updated = parse_datetime(str(doc.get("updated_at") or ""))
        if updated is not None and row.handoff_at is not None:
            fresh = updated >= row.handoff_at

        if fresh:
            self._record_deploy_warnings(row, doc)

        status_failed = fresh and dstatus == "failed"
        ack_failed = ack_matches and ack_exit_code not in (None, 0)
        if status_failed or ack_failed:
            error = ""
            if status_failed or str(doc.get("request_token") or "") == str(row.token):
                error = str(doc.get("error") or "").strip()
            if not error:
                error = (
                    f"Composer update process exited with status {ack_exit_code}."
                    if ack_exit_code is not None
                    else "The image update failed."
                )
            self.store.set_maintenance(False)
            self._fail_image_update(row, error)
            return

        status_ready = fresh and dstatus == "ready"
        ack_ready = ack_matches and ack_exit_code == 0
        if status_ready or ack_ready:
            baked = get_baked_version()
            target_ok = True
            try:
                if row.target_version:
                    target_ok = Version(str(baked)) >= Version(str(row.target_version))
            except InvalidVersion:
                target_ok = True
            if target_ok:
                self.store.set_maintenance(False)
                self._complete_image_update(row, baked)
                return

        # Still in progress (or the target isn't live yet). Bail out and lift
        # maintenance only once the hand-off has clearly timed out.
        if row.handoff_at is not None:
            elapsed = (timezone.now() - row.handoff_at).total_seconds()
            acknowledged = fresh or (ack_matches and ack_exit_code is not None)
            if not acknowledged and elapsed > HANDOFF_START_TIMEOUT_SECONDS:
                self.store.set_maintenance(False)
                self._fail_image_update(
                    row, "Composer did not acknowledge the image update request."
                )
                return
            if elapsed > HANDOFF_TIMEOUT_SECONDS:
                self.store.set_maintenance(False)
                self._fail_image_update(
                    row, "The image update did not complete within the expected time."
                )

    def _record_deploy_warnings(self, row, doc):
        """Copy the warnings Composer put in deploy-status onto the row's log.

        Composer rewrites deploy-status on every run, so a warning raised by
        this one would be gone after the next. Each is recorded once.
        """
        from .image_update import DEPLOY_WARNING_PREFIX, deploy_warnings, image_update_warnings

        known = set(image_update_warnings(row))
        added = False
        for warning in deploy_warnings(doc):
            if warning not in known:
                row.append_log(f"{DEPLOY_WARNING_PREFIX}{warning}")
                known.add(warning)
                added = True
        if added:
            row.save(update_fields=["progress_log"])

    def _complete_image_update(self, row, baked):
        row.status = row.STATUS_COMPLETED
        row.is_active = False
        row.completed_at = timezone.now()
        from .image_update import image_update_warnings

        warnings = image_update_warnings(row)
        version = row.target_version or baked
        if len(warnings) == 1:
            line = _log_line(
                "dlux_update_log_image_done_warning",
                "Image update to {version} completed with 1 warning (baked {baked}).",
                version=version, baked=baked,
            )
        elif warnings:
            line = _log_line(
                "dlux_update_log_image_done_warnings",
                "Image update to {version} completed with {count} warnings (baked {baked}).",
                version=version, count=len(warnings), baked=baked,
            )
        else:
            line = _log_line(
                "dlux_update_log_image_done",
                "Image update to {version} completed (baked {baked}).",
                version=version, baked=baked,
            )
        row.append_log(line)
        row.save(update_fields=["status", "is_active", "completed_at", "progress_log"])
        self._forget_old_session_rows(row.source_version)

    def _fail_image_update(self, row, error):
        row.status = row.STATUS_FAILED
        row.is_active = False
        row.completed_at = timezone.now()
        row.error = _sanitize(error)
        row.append_log(_log_line("dlux_update_log_image_failed", "Image update failed: {error}", error=row.error))
        row.save(update_fields=["status", "is_active", "completed_at", "error", "progress_log"])

    def _image_env(self):
        env = os.environ.copy()
        root = str(self.store.root)
        paths = [part for part in env.get("PYTHONPATH", "").split(os.pathsep) if part]
        env["PYTHONPATH"] = os.pathsep.join(part for part in paths if not part.startswith(root))
        return env

    def _manage_py(self):
        path = Path(settings.BASE_DIR) / "manage.py"
        if not path.is_file():
            raise UpdaterError("The generated project's manage.py could not be found.")
        return path

    def _run_manage(self, args, env, run, *, timeout=300, required=True):
        command = [sys.executable, str(self._manage_py()), *args]
        completed = self.command_runner(
            command,
            cwd=str(settings.BASE_DIR),
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = _sanitize(_without_debug_records(f"{completed.stdout}\n{completed.stderr}"))
        if output:
            run.append_log(output)
            run.save(update_fields=["progress_log"])
        if completed.returncode != 0 and required:
            raise UpdaterError(f"Updater command failed: {' '.join(args)}")
        return completed

    def _handle_failure(self, run, exc, *, stage=None):
        report = run.report or {}
        recovery_unsafe = bool(
            report.get("recovery_failed")
            or (report.get("pointer_switched") and not report.get("pointer_recovered"))
        )
        if not recovery_unsafe:
            try:
                self.store.set_maintenance(False)
            except Exception:
                pass
        try:
            self.store.archive_failed_stage(self.store.stage_path(run.token), run.token)
        except Exception:
            pass
        message = _sanitize(exc)
        run.append_log(message)
        run.report = {**report, "failed_stage": stage or run.status}
        with transaction.atomic():
            state = _state_model().objects.select_for_update().get(pk=1)
            run.finish(run.STATUS_FAILED, error=message)
            run.save(update_fields=[
                "status", "is_active", "completed_at", "error", "report", "progress_log",
            ])
            if state.active_run_token == run.token:
                state.active_run_token = ""
            if run.action == run.ACTION_CHECK:
                state.last_checked_at = timezone.now()
                state.last_check_error = message
                state.latest_compatible = False
                state.latest_reason = message
            elif recovery_unsafe:
                state.degraded = True
                state.degraded_reason = message
                self.store.set_degraded(message)
                self.restart_worker = True
            state.save()
        # Surface a failure that struck while the maintenance flag was up.
        self._mirror_inline_progress(run)
