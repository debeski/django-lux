"""Image-level (full container) update path.

Deliberately separate from the inline wheel updater (``service.py`` /
``DluxUpdateRun``): image updates are executed by the external Composer agent
container, which recreates the app containers — including this one. Routing that
through the inline worker's durable-run recovery would false-fail every update
(the worker is killed mid-run), so this keeps its own lightweight record and is
finalized by reading composer's ``deploy-status.json``.

Reused from the inline path: ``_create_backup`` (backup modes), maintenance
mode, and the ``DLUX_UPDATE_CHECK_INTERVAL`` check that already records the
latest release + its manifest.
"""

import json
from pathlib import Path

from django.apps import apps
from django.utils import timezone

from django.conf import settings

from packaging.version import InvalidVersion, Version

from . import UpdaterError, shared_files
from . import policy as update_policy
from .runtime import state_dir
from .service import _state_model, active_runtime_version, updates_enabled

# How long to wait for composer to finish after hand-off before giving up and
# clearing maintenance. Generous: a full pull + recreate + migrate can be slow.
HANDOFF_TIMEOUT_SECONDS = 3600
# A watcher should publish a fresh phase or terminal ack almost immediately.
# Keep this separate from the full deployment timeout so a dead watcher cannot
# hold the site in maintenance for an hour without ever starting work.
HANDOFF_START_TIMEOUT_SECONDS = 120

TRIGGER_FILENAME = "image-update-request.json"
ACK_FILENAME = f"{TRIGGER_FILENAME}.ack"
STATUS_FILENAME = "deploy-status.json"
# Published by composer's `watch --availability-file` (composer has registry
# egress; dlux/web is network-isolated). Drives "image update available".
AVAILABILITY_FILENAME = "image-available.json"


def _image_model():
    return apps.get_model("dlux", "DluxImageUpdate")


def _run_model():
    return apps.get_model("dlux", "DluxUpdateRun")


#: Kept as a module-local name: this is where every existing caller and test
#: reaches for it, and the definition moved to ``runtime`` only so the channel
#: policy could share it without importing the image-update protocol.
_state_dir = state_dir


def trigger_path(store=None):
    return _state_dir(store) / TRIGGER_FILENAME


def ack_path(store=None):
    return _state_dir(store) / ACK_FILENAME


def status_path(store=None):
    return _state_dir(store) / STATUS_FILENAME


#: Composer's live status carries the progress log, so it may exceed a request.
STATUS_MAX_BYTES = 1024 * 1024


def read_deploy_status(store=None):
    try:
        data = shared_files.load_json(status_path(store), STATUS_MAX_BYTES)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# The prefix a Composer deploy warning carries in an image update's progress
# log, which is where it outlives the next deploy-status rewrite.
DEPLOY_WARNING_PREFIX = "Composer warning: "
DEPLOY_WARNING_MAX_CHARS = 1000


def deploy_warnings(doc):
    """The ``warnings`` list of a deploy-status document, as one-line strings."""
    raw = doc.get("warnings") if isinstance(doc, dict) else None
    if not isinstance(raw, list):
        return []
    found = []
    for item in raw:
        text = " ".join(str(item or "").split())[:DEPLOY_WARNING_MAX_CHARS]
        if text and text not in found:
            found.append(text)
    return found


def image_update_warnings(row):
    """The Composer warnings recorded on an image update row, oldest first."""
    return [
        line[len(DEPLOY_WARNING_PREFIX):]
        for line in str(getattr(row, "progress_log", "") or "").splitlines()
        if line.startswith(DEPLOY_WARNING_PREFIX)
    ]


def read_composer_ack(store=None):
    """Return composer's terminal token/exit-code acknowledgement, or {}.

    This is an independent fallback to deploy-status.json: the resident watcher
    writes it after every child exit, even if status publication itself fails.
    """
    try:
        data = shared_files.load_json(ack_path(store))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_image_availability(store=None):
    """The image-availability document composer publishes, or {}."""
    try:
        data = json.loads((_state_dir(store) / AVAILABILITY_FILENAME).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _normalize_project_manifest(value):
    """Return the display-safe subset of optional project release metadata."""
    if not isinstance(value, dict):
        return {}
    schema_version = value.get("schema_version", 1)
    if isinstance(schema_version, bool) or schema_version not in (1, "1"):
        return {}

    manifest = {"schema_version": 1}
    version = value.get("version")
    if isinstance(version, str) and version.strip():
        manifest["version"] = version.strip()[:64]
    # The DjangoLux version baked into the candidate image, as published by the
    # project's release manifest. Display-only: the preflight version gate and
    # image-update completion keep using the plain version label.
    baked_dlux_version = value.get("baked_dlux_version")
    if isinstance(baked_dlux_version, str) and baked_dlux_version.strip():
        manifest["baked_dlux_version"] = baked_dlux_version.strip()[:32]
    summary = value.get("summary")
    if isinstance(summary, str) and summary.strip():
        manifest["summary"] = summary.strip()[:1000]
    highlights = value.get("highlights")
    if isinstance(highlights, list):
        clean_highlights = []
        for item in highlights[:8]:
            if isinstance(item, str) and item.strip():
                clean_highlights.append(item.strip()[:160])
        if clean_highlights:
            manifest["highlights"] = clean_highlights
    release_url = value.get("release_url")
    if isinstance(release_url, str):
        release_url = release_url.strip()
        if release_url.startswith("https://"):
            manifest["release_url"] = release_url[:2048]
    return manifest if len(manifest) > 1 else {}


def _display_version(value):
    version = str(value or "").strip()
    if not version:
        return ""
    return version if version.lower().startswith("v") else f"v{version}"


_NO_STACK_BLOCK = {
    "stack_schema_required": None,
    "stack_schema_deployed": None,
    "blocked_code": "",
    "blocked_params": {},
}


def _stack_block(image, baked):
    """Whether the candidate image needs newer stack files than this deployment has.

    A 1.15 app on a schema-4 stack took the 1.16 image from the card: the 1.16
    updater lives only in ``worker``, which that stack did not have, so nothing
    finished the update or lowered the maintenance flag. The image's needs come
    from Composer's ``stack_schema`` (its ``org.dlux.stack-schema`` label) and the
    floor of the DjangoLux release it bakes; the stack's from ``DLUX_STACK_SCHEMA``.
    Composer's version gate refuses the same deploy, for cards older than this.
    """
    from ..contracts.stack import required_stack_schema
    from .manifest import deployment_stack_schema

    required = required_stack_schema(baked, image.get("stack_schema"))
    deployed = deployment_stack_schema()
    result = dict(_NO_STACK_BLOCK, stack_schema_required=required, stack_schema_deployed=deployed)
    # An unstamped stack is unknown, not old, as the doctor's `stack.schema`
    # and Composer's `stack-schema` finding read it: not gated.
    if required and deployed and deployed < required:
        result["blocked_code"] = "stack_schema"
        result["blocked_params"] = {"required": required, "deployed": deployed}
    return result


def stack_block_message(params):
    """The English sentence Composer's version gate uses for the same refusal."""
    required, deployed = params.get("required"), params.get("deployed")
    return (
        f"This image needs stack schema {required}; this deployment's stack files are "
        f"schema {deployed}. Run ./start.sh check --fix on the server first, then update."
    )


def image_update_metadata(store=None):
    """Normalized metadata for the first available project image update.

    Availability remains digest-driven. A project release manifest, the
    configured version label, and the digest fallback are independently
    optional. ``runtime_target`` deliberately excludes the project manifest's
    version because image-update completion compares it with baked DjangoLux.
    """
    data = read_image_availability(store)
    if not data.get("available"):
        return {
            "available": False,
            "target": "",
            "runtime_target": "",
            "baked_dlux": "",
            "local_build": False,
            "reason": "",
            "manifest": {},
            **_NO_STACK_BLOCK,
        }

    candidates = [
        image for image in (data.get("images") or [])
        if isinstance(image, dict) and image.get("update_available")
    ]
    if not candidates:
        return {
            "available": False,
            "target": "",
            "runtime_target": "",
            "baked_dlux": "",
            "local_build": False,
            "reason": "",
            "manifest": {},
            **_NO_STACK_BLOCK,
        }

    selected = next(
        (image for image in candidates if _normalize_project_manifest(image.get("manifest"))),
        None,
    )
    if selected is None:
        selected = next(
            (image for image in candidates if str(image.get("version") or "").strip()),
            candidates[0],
        )

    manifest = _normalize_project_manifest(selected.get("manifest"))
    version_target = _display_version(selected.get("version"))
    digest_target = str(selected.get("remote_digest") or "")[:19]
    runtime_target = version_target or digest_target
    # The image's `version` label is the DjangoLux version it bakes, not the
    # application's own. Showing it as the target read as "update to v1.10.0" on
    # a project at v0.9.0, so the card names the project's version when its
    # release manifest says one, and the build's short digest otherwise; the
    # baked DjangoLux version travels separately and is labelled as such.
    display_target = _display_version(manifest.get("version")) or digest_target or version_target
    baked = str(manifest.get("baked_dlux_version") or selected.get("version") or "").strip()
    return {
        "available": True,
        "target": display_target,
        "runtime_target": runtime_target,
        "baked_dlux": baked[1:] if baked[:1] in ("v", "V") else baked,
        # Composer found no registry digest for the running image: it was built
        # locally (a development overlay), so "newer than what runs" means nothing.
        "local_build": not selected.get("local_digest"),
        "reason": "A new application image is available.",
        "manifest": manifest,
        **_stack_block(selected, baked),
    }


def image_update_available(store=None):
    """(available, target, reason).

    Registry-driven: True when composer reports a newer application image than
    the one currently running (a changed remote tag digest). composer owns this
    check because it has registry egress; dlux/web is network-isolated and only
    reads the published file. ``target`` prefers the optional project manifest
    version, then the image version label, then a short remote digest.
    """
    metadata = image_update_metadata(store)
    return metadata["available"], metadata["target"], metadata["reason"]


def active_image_update():
    return _image_model().objects.filter(is_active=True).order_by("created_at").first()


def app_version():
    """The deployed application's own version (distinct from the DjangoLux
    framework version). Prefers the ``DLUX_APP_VERSION`` setting, then a
    ``VERSION`` file at the project root (``BASE_DIR``), then that project's
    ``release-manifest.json`` — so a project whose version lives only in the
    manifest still reports one instead of going blank."""
    configured = str(getattr(settings, "DLUX_APP_VERSION", "") or "").strip()
    if configured:
        return configured
    try:
        return (Path(settings.BASE_DIR) / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, ValueError, TypeError):
        pass
    from ..utils.settings import get_project_version

    return get_project_version()


def image_status_summary(store=None):
    """Application-image facts for the Updates card: the running vs published
    image digest (from composer's availability file) and the last image update
    (from the DluxImageUpdate history). All best-effort; missing pieces are ''."""
    data = read_image_availability(store)
    images = data.get("images") or []
    first = images[0] if images and isinstance(images[0], dict) else {}
    last = _image_model().objects.order_by("-created_at").first()
    last_summary = None
    if last is not None:
        last_summary = {
            "token": last.token,
            "status": last.status,
            "error": last.error,
            "target": last.target_version,
            "completed_at": last.completed_at.isoformat() if last.completed_at else None,
            "warnings": image_update_warnings(last),
        }
    return {
        "app_version": app_version(),
        "image": first.get("image") or "",
        "running_digest": first.get("local_digest") or "",
        "local_build": bool(first.get("image")) and not first.get("local_digest"),
        "remote_digest": first.get("remote_digest") or "",
        # Best-effort target version composer published (OCI version label); ''
        # when unavailable, in which case the UI falls back to the remote digest.
        "remote_version": str(first.get("version") or "").strip(),
        # Why Composer could not read the registry (login-required, login-refused,
        # not-found, unreachable, failed); '' once it could.
        "remote_reason": "" if first.get("remote_digest") else str(first.get("reason") or "").strip(),
        "update_available": bool(data.get("available")),
        "checked_at": data.get("checked_at") or "",
        "last_update": last_summary,
    }


def serialize_image_update(row, *, store=None, include_log=False):
    if row is None:
        return None
    result = {
        "token": row.token,
        "status": row.status,
        "active": row.is_active,
        "source_version": row.source_version,
        "target_version": row.target_version,
        "error": row.error,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "handoff_at": row.handoff_at.isoformat() if row.handoff_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "control_operation_id": str(row.control_operation_id or ""),
        "request_source": row.request_source,
        "warnings": image_update_warnings(row),
    }
    if row.is_active:
        # Surface composer's live deploy status while an update is in flight.
        result["deploy_status"] = read_deploy_status(store)
    if include_log:
        result["progress_log"] = row.progress_log
    return result



def _active_release_floor(version, *, store=None):
    """The image floor in the active volume release's own manifest, or "".

    ``state.active_manifest`` holds only the release notes, so the floor is read
    where the supervisor reads it.
    """
    from .runtime import RuntimeStore
    from .supervisor import release_image_floor

    try:
        store = store or RuntimeStore(getattr(settings, "DLUX_UPDATE_RUNTIME_ROOT", "/opt/dlux-runtime"))
        release = store.release_path(version)
        return release_image_floor(release) if release.is_dir() else ""
    except Exception:
        return ""


def assess_image_candidate(baked_dlux_version, state=None, *, store=None):
    """Decide what happens to the running release if we recreate onto an image.

    Composer's preflight gate reads one image label — the DjangoLux version
    baked into the candidate image — and refuses anything older than the active
    runtime release. That is the safe default, but it is stricter than the
    deployment actually requires: a volume release is what the supervisor puts
    on ``PYTHONPATH``, so recreating onto an older image normally leaves the
    newer active release running untouched.

    What makes that safe or unsafe is already expressed in the active release's
    own manifest. Composer unpacks a release's wheel without its dependencies,
    so only DjangoLux itself lives on the volume and everything it imports
    comes from the image. ``requires.baked_image`` records the last DjangoLux version that
    needed an image rebuild, which is exactly the floor an image must meet to
    carry a later release. So:

      * baked >= active            -> "adopt": the image is at or ahead of the
        volume, and reconcile resets to the baked release as it always has.
      * baked <  active >= floor   -> "keep": the active release stays on the
        volume and keeps running on the new image.
      * baked <  floor             -> "abort": the image predates a release that
        required a rebuild, so the active release cannot run on it.

    Returns a dict; it never raises, because a gate that errors must not be able
    to wedge a deployment's update path.
    """
    from dlux import __version__

    def _version(value):
        try:
            return Version(str(value).strip())
        except (InvalidVersion, TypeError, AttributeError):
            return None

    if state is None:
        try:
            state = _state_model().load()
        except Exception:
            state = None

    active_text = (
        active_runtime_version(state, store=store) if state is not None
        else str(__version__ or "")
    )
    baked = _version(baked_dlux_version)
    active = _version(active_text)

    result = {
        "verdict": "adopt",
        "active_version": active_text,
        "baked_dlux_version": str(baked_dlux_version or "").strip(),
        "image_baseline": "",
        "reason": "",
    }
    if baked is None or active is None:
        result["verdict"] = "adopt"
        result["reason"] = (
            "The candidate image does not publish a comparable DjangoLux version, "
            "so the baked release is used."
        )
        return result
    if baked >= active:
        result["reason"] = (
            f"The image bakes DjangoLux {baked}, at or ahead of the active {active}."
        )
        return result

    baseline_text = _active_release_floor(active_text, store=store)
    if not baseline_text:
        manifest = (getattr(state, "active_manifest", None) or {}) if state is not None else {}
        baseline_text = str(manifest.get("image_baseline") or "").strip()
    result["image_baseline"] = baseline_text
    baseline = _version(baseline_text) if baseline_text else None

    if baseline is not None and baked < baseline:
        result["verdict"] = "abort"
        result["reason"] = (
            f"DjangoLux {active} needs the v{baseline} project image or newer, but this "
            f"image bakes {baked}. Update the project image past v{baseline} first."
        )
        return result

    result["verdict"] = "keep"
    floor = (
        f"at or above the v{baseline} floor {active} declares"
        if baseline is not None
        else f"and {active} records no image floor to check against"
    )
    result["reason"] = (
        f"The image bakes DjangoLux {baked}, older than the active {active} but {floor}; "
        "the active release stays on the runtime volume and keeps running."
    )
    return result

def queue_image_update(
    username="",
    backup_mode=None,
    *,
    control_operation_id=None,
    request_source="local",
):
    if not updates_enabled():
        raise UpdaterError("Inline DjangoLux updates are disabled for this project.")
    if not update_policy.allows(update_policy.IMAGE_UPDATE):
        raise UpdaterError(update_policy.refusal(update_policy.IMAGE_UPDATE))
    Image = _image_model()
    Run = _run_model()
    if control_operation_id:
        existing = Image.objects.filter(control_operation_id=control_operation_id).first()
        if existing is not None:
            return existing
    backup_mode = backup_mode if backup_mode in dict(Run.BACKUP_MODE_CHOICES) else Run.BACKUP_DATA
    metadata = image_update_metadata()
    if not metadata["available"]:
        raise UpdaterError("No image-level DjangoLux update is available.")
    if metadata["blocked_code"] == "stack_schema":
        raise UpdaterError(stack_block_message(metadata["blocked_params"]))
    from django.db import transaction

    State = _state_model()
    State.load()
    with transaction.atomic():
        state = State.objects.select_for_update().get(pk=1)
        if control_operation_id:
            existing = Image.objects.filter(control_operation_id=control_operation_id).first()
            if existing is not None:
                return existing
        if state.active_run_token:
            raise UpdaterError("An inline DjangoLux update is already running.")
        if Image.objects.filter(is_active=True).exists():
            raise UpdaterError("An image update is already in progress.")
        row = Image.objects.create(
            source_version=active_runtime_version(state),
            target_version=metadata["runtime_target"],
            requested_by_username=str(username or "")[:150],
            backup_mode=backup_mode,
            control_operation_id=control_operation_id,
            request_source="control" if request_source == "control" else "local",
        )
    return row


def requested_token(store=None):
    """The token of the last image update handed to Composer, or ''."""
    try:
        request = shared_files.load_json(trigger_path(store))
    except (OSError, ValueError):
        return ""
    return str(request.get("token") or "").strip() if isinstance(request, dict) else ""


def write_composer_trigger(store, row):
    """Atomically write the Composer agent trigger request onto the shared
    runtime volume. composer's `watch` picks up the changed token and runs a
    full `-uo` update."""
    path = trigger_path(store)
    payload = {
        "token": row.token,
        "target": row.target_version,
        "requested_at": timezone.now().isoformat(),
    }
    if row.control_operation_id:
        payload["operation_id"] = str(row.control_operation_id)
    shared_files.write_text(path, json.dumps(payload) + "\n")


def write_deploy_status(store, status, **extra):
    """Write an initial deploy-status so the live progress page never shows a
    stale `ready` between hand-off and composer taking over. composer overwrites
    this file with its own phases once the `-uo` run starts."""
    path = status_path(store)
    payload = {"status": status, "updated_at": timezone.now().isoformat(), **extra}
    shared_files.write_text(path, json.dumps(payload) + "\n")


LOG_FILENAME = "deploy-log.txt"


def log_path(store=None):
    return _state_dir(store) / LOG_FILENAME


def write_deploy_log(store, text):
    """Publish a progress-log tail to the proxy-served deploy-log.txt. Used by the
    inline updater to keep its log visible while the maintenance flag walls off
    web; composer writes this file itself during image updates."""
    path = log_path(store)
    shared_files.write_text(path, str(text or "") + "\n")
