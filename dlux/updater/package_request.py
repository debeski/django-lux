"""Ask Composer to apply or roll back an inline DjangoLux release.

DjangoLux states intent; Composer executes. This is the same shape as the
image-update trigger in ``image_update.py`` — an atomically written request file
on the shared runtime volume, picked up by Composer's executor, acknowledged by
token — but for the *package* rather than the project image.

Why the executor moved out of this package at all: Composer stages and verifies a
release before activating it, and health-gates the restart from outside the
container being swapped. An in-container updater cannot roll back a release that
prevented it from starting. See ``docs/inline-updater.md#who-does-what``.

Removal schedule: DjangoLux 1.8.0 deprecates the in-container executor and 1.10.0
deletes it. Nothing here deletes anything a deployed ``compose.yml`` names — that
file is project-owned, and its ``dlux-updater`` service is ``restart: always``
and ``org.dlux.restart: protected``.
"""
import json
import uuid

from django.utils import timezone

from . import UpdaterError, shared_files
from .image_update import STATUS_MAX_BYTES, _state_dir, read_deploy_status
from .manifest import release_notes

TRIGGER_FILENAME = "package-update-request.json"
ACK_FILENAME = f"{TRIGGER_FILENAME}.ack"
RESULT_FILENAME = "package-update-result.json"

APPLY = "apply"
ROLLBACK = "rollback"
MODES = frozenset({APPLY, ROLLBACK})


def trigger_path(store=None):
    return _state_dir(store) / TRIGGER_FILENAME


def ack_path(store=None):
    return _state_dir(store) / ACK_FILENAME


def read_ack(store=None):
    """Composer's terminal acknowledgement for the last package request, or {}."""
    try:
        data = shared_files.load_json(ack_path(store))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def pending_token(store=None):
    """The token of a request Composer has not acknowledged yet, or ''.

    Used to refuse queueing a second package operation while one is in flight —
    two concurrent swaps of the same volume would race over ``active.json``.
    """
    try:
        request = shared_files.load_json(trigger_path(store))
    except (OSError, ValueError):
        return ""
    if not isinstance(request, dict):
        return ""
    token = str(request.get("token") or "").strip()
    if not token:
        return ""
    return "" if str(read_ack(store).get("token") or "").strip() == token else token


def write_request(
    store=None,
    *,
    mode=APPLY,
    target_version="",
    backup_mode="data",
    token="",
    operation_id="",
):
    """Atomically write the request Composer's executor watches for.

    The payload mirrors the ``dlux.package_update`` agent action so the local
    file path and the control-panel path carry identical fields.
    """
    if mode not in MODES:
        raise UpdaterError("The requested package-update mode is invalid.")
    token = str(token or uuid.uuid4())
    payload = {
        "token": token,
        "requested_at": timezone.now().isoformat(),
        "payload": {
            "mode": mode,
            "target_version": str(target_version or ""),
            "backup_mode": str(backup_mode or "data"),
        },
    }
    if operation_id:
        payload["operation_id"] = str(operation_id)

    path = trigger_path(store)
    shared_files.write_text(path, json.dumps(payload) + "\n")
    return payload


AVAILABILITY_FILENAME = "package-available.json"


def availability_path(store=None):
    return _state_dir(store) / AVAILABILITY_FILENAME


def read_availability(store=None):
    """What Composer last reported as available, or {}.

    Composer publishes this from `composer dlux-update --check`, which resolves,
    downloads and verifies the wheel — the manifest inside it is the only
    authority on `inline_safe`. DjangoLux never reaches PyPI itself.

    An empty dict means "Composer has not reported yet", which the UI must show
    as *unknown* rather than as "up to date".
    """
    try:
        data = shared_files.load_json(availability_path(store))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def availability_notes(report):
    """The offered release's own notes from Composer's report, or {}.

    Composer reads the manifest from the same verified wheel that decides
    `inline_safe` and publishes its ``display`` block (or the whole manifest)
    beside the version, so the review dialog can show what the release changes.
    A Composer that publishes neither leaves the dialog with its generic line.
    """
    version = str(report.get("version") or "").strip()
    if not version:
        return {}
    manifest = report.get("manifest")
    manifest = manifest if isinstance(manifest, dict) else {}
    if str(manifest.get("version") or version).strip() != version:
        return {}
    display = report.get("display")
    if not isinstance(display, dict):
        display = manifest.get("display") if isinstance(manifest.get("display"), dict) else manifest
    return release_notes(display, version)


def composer_failure(token, store=None):
    """Composer's reason for failing the request ``token``, or ''.

    When Composer fails before its package child publishes a result (staging,
    the attestation check, the executor hand-over), it marks the record of the
    run that asked with ``status: failed`` and the reason under ``error``.
    """
    token = str(token or "").strip()
    status = read_deploy_status(store)
    if not token or not status or status.get("status") != "failed":
        return ""
    if token not in {str(status.get("request_token") or ""), str(status.get("run_token") or "")}:
        return ""
    return str(status.get("error") or "").strip()[:1000]


def _is_about(document, token):
    return bool(token) and str(document.get("request_token") or "") == str(token)


def read_result(token, store=None):
    """How Composer ended the request ``token``, or {}.

    The proxy does not serve this file, so it holds the whole failure in
    ``detail``. A Composer before 1.13.1 writes only its outcome to
    ``deploy-status.json``, without naming the request.
    """
    try:
        found = shared_files.load_json(_state_dir(store) / RESULT_FILENAME, STATUS_MAX_BYTES)
    except (OSError, ValueError):
        return {}
    return {**found, "log": _log_lines(found)} if isinstance(found, dict) and _is_about(found, token) else {}


def _log_lines(document):
    lines = document.get("log")
    return [str(line) for line in lines] if isinstance(lines, list) else []


def composer_stage(token, store=None):
    """``(stage, log lines)`` while Composer works on the request ``token``, or ``("", [])``."""
    status = read_deploy_status(store)
    if status.get("kind") != "package" or not _is_about(status, token):
        return "", []
    return str(status.get("status") or ""), _log_lines(status)


def composer_progress(store=None):
    """Composer's progress for a package operation, or {}.

    Composer reuses ``deploy-status.json`` for both operation kinds; entries for
    a package update carry ``kind == "package"``.
    """
    status = read_deploy_status(store)
    if not status:
        return {}
    if status.get("kind") and status.get("kind") != "package":
        return {}
    return status
