"""Named deployment operations Dlux asks Composer to perform.

The deployment rows in the Updates card let an administrator run the things that
otherwise need a shell on the host — `composer check`, the repair it proposes,
and the replacement of the resident pair itself. Dlux gains no Docker authority
by any of it: it writes a typed request naming one operation from ``OPERATIONS``
below, and the resident Composer performs it and writes back a result. An
operation that is not in that table cannot be requested at all, which is the
whole security model — see ``docs/inline-updater.md``.

The file shape mirrors the package-update and channel handoffs: one request at a
time, carrying the run's token, acknowledged under the same token. Composer
publishes the result beside it, so a stale result can never be read as this
run's (the token has to match).

Each operation declares its blast radius rather than relying on its name:
``changes_deployment`` is what the view reads to demand the current password,
so a read-only question — "is there an update?" — never asks for one.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from django.utils import timezone

from . import UpdaterError
from .channel import _atomic_json, _read_json
from .runtime import state_dir

SCHEMA_VERSION = 1
REQUEST_FILENAME = "ops-request.json"
ACK_FILENAME = f"{REQUEST_FILENAME}.ack"
RESULT_FILENAME = "ops-result.json"

#: What an administrator may ask Composer to do, and the Composer that can do it.
#: ``min_composer`` is reported when an older resident never answers, so the UI
#: says "your Composer is too old" instead of "it timed out".
#:
#: The floor names the release's FIRST prerelease, not the release: under PEP 440
#: ``1.5.2b1 < 1.5.2``, so a floor of ``1.5.2`` refuses the very beta that
#: introduced the operation. Found by putting a rig on the published beta and
#: watching the card refuse to ask it anything.
OPERATIONS = {
    "check": {
        # Also returns what `check --fix` would change, so one run answers both
        # "what is wrong" and "what would fix it"; the apply uses its digest.
        "min_composer": "1.5.2b1",
        "changes_deployment": False,
        "needs_preview": False,
        "label": "Run deployment check",
    },
    "agent-check": {
        # Read-only: asks the registry whether the channel publishes a newer
        # Composer than the resident pair runs. Nobody should have to type a
        # password to find out that there is nothing to update.
        "min_composer": "1.5.2b1",
        "changes_deployment": False,
        "needs_preview": False,
        "label": "Check the resident Composer",
    },
    "agent-update": {
        "min_composer": "1.5.2b1",
        "changes_deployment": True,
        "needs_preview": False,
        "label": "Update resident Composer",
    },
    "check-fix-apply": {
        # Writes to the deployment files. Superuser + current password in the
        # view, and it may only apply the repair a preview showed: the digest
        # comes from that preview's result, never from the request.
        "min_composer": "1.5.2b1",
        "changes_deployment": True,
        "needs_preview": True,
        "label": "Apply repairs",
    },
    # The Operations panel (Options > admin rail). ``panel`` operations are
    # offered there only, so an older Composer just disables their buttons
    # instead of flagging the whole deployment as behind.
    "services": {
        "min_composer": "1.7.0b2",
        "changes_deployment": False,
        "needs_preview": False,
        "panel": True,
        "params": (),
        "label": "List services",
    },
    "service-restart": {
        "min_composer": "1.7.0b2",
        "changes_deployment": True,
        "needs_preview": False,
        "panel": True,
        "params": ("service",),
        "label": "Restart service",
    },
    "service-start": {
        "min_composer": "1.8.0b1",
        "changes_deployment": True,
        "needs_preview": False,
        "panel": True,
        "params": ("service",),
        "label": "Start service",
    },
    "service-stop": {
        "min_composer": "1.8.0b1",
        "changes_deployment": True,
        "needs_preview": False,
        "panel": True,
        "params": ("service",),
        "label": "Stop service",
    },
    "service-recreate": {
        # Recreating runs the service's pre_start hooks, which is what applies
        # migrations on worker; only allow-listed services, as for a restart.
        # 1.7.0b2–b4 recreated on compose defaults (no secrets): web could not start.
        "min_composer": "1.7.0b5",
        "changes_deployment": True,
        "needs_preview": False,
        "panel": True,
        "params": ("service",),
        "label": "Recreate service",
    },
    "logs-tail": {
        # 1.7.0b3 merges every service's logs when no service is named.
        "min_composer": "1.7.0b3",
        "changes_deployment": False,
        "needs_preview": False,
        "panel": True,
        # No service means every service, merged in time order.
        "params": ("service?", "lines"),
        "label": "Show logs",
    },
}

# Translation keys for each operation's ``label`` (the English fallback).
OPERATION_LABEL_KEYS = {
    "check": "dlux_ops_check",
    "agent-check": "dlux_ops_agent_check",
    "agent-update": "dlux_ops_agent_update",
    "check-fix-apply": "dlux_ops_apply",
    "services": "dlux_ops_op_services",
    "service-restart": "dlux_ops_op_restart",
    "service-start": "dlux_ops_op_start",
    "service-stop": "dlux_ops_op_stop",
    "service-recreate": "dlux_ops_op_recreate",
    "logs-tail": "dlux_ops_op_logs",
}

#: Names Compose accepts for a service; Composer re-validates against the stack.
SERVICE_NAME_MAX = 64
LOG_LINES_DEFAULT = 200
LOG_LINES_MAX = 1000

#: The only value a request may carry besides the operation name, and it is
#: read from the preview's own result — never from the browser.
DIGEST_FIELD = "compose_digest"

#: How long a request waits for its acknowledgement before the run gives up. The
#: agent answers within one loop tick (2s) plus the check itself, which shells
#: out to Docker and Compose a handful of times.
REQUEST_TIMEOUT_SECONDS = 120

#: Updating the resident pair pulls an image and recreates two containers, and
#: the helper that answers it outlives them; it gets its own, longer budget.
LONG_REQUEST_TIMEOUT_SECONDS = 900


def timeout_for(operation):
    return LONG_REQUEST_TIMEOUT_SECONDS if operation in ("agent-update", "service-recreate") else REQUEST_TIMEOUT_SECONDS


def normalize_params(operation, raw):
    """The arguments ``operation`` takes, validated, or raise ``UpdaterError``."""
    wanted = OPERATIONS[normalize_operation(operation)].get("params") or ()
    raw = raw or {}
    params = {}
    if "service" in wanted or "service?" in wanted:
        service = str(raw.get("service") or "").strip()
        if service or "service" in wanted:
            if not service or len(service) > SERVICE_NAME_MAX or not service.isascii() \
                    or not all(c.isalnum() or c in "_-" for c in service):
                raise UpdaterError("Choose a service from the list.")
            params["service"] = service
    if "lines" in wanted:
        try:
            lines = int(raw.get("lines") or LOG_LINES_DEFAULT)
        except (TypeError, ValueError):
            lines = LOG_LINES_DEFAULT
        params["lines"] = max(1, min(LOG_LINES_MAX, lines))
    return params


def resident_composer_version(store=None):
    """The version the resident composer-agent reports, or ``""``.

    Published by the agent into the bridge status file; DjangoLux already shows
    it on the diagnostics card. Here it decides which operations are offered at
    all, so an administrator is told "your Composer is too old" before running
    something that could only ever time out.
    """
    # Read straight off the volume rather than through `control_link` or
    # `service`: both sit in deferred-import clusters this module must stay out
    # of (see dlux.tests.test_import_graph), and this is one JSON file.
    status = _read_json(state_dir(store) / "agent" / "agent-status.json")
    return str(status.get("composer_version") or status.get("agent_version") or "").strip()


def resident_reported_at(store=None):
    """When the resident composer-agent last wrote its status, or ``None``.

    The agent rewrites the file every minute. After the pair is replaced it
    holds the previous agent's version until the new one writes.
    """
    status = _read_json(state_dir(store) / "agent" / "agent-status.json")
    try:
        stamp = datetime.fromisoformat(str(status.get("observed_at")))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else None


#: The first Composer that writes the steps of a package update to the served status file.
PACKAGE_STEPS_COMPOSER = "1.13.1b1"


def reports_package_steps(composer_version):
    """An unknown version counts as a Composer that does."""
    from packaging.version import InvalidVersion, Version

    try:
        return Version(str(composer_version)) >= Version(PACKAGE_STEPS_COMPOSER)
    except InvalidVersion:
        return True


def supports(operation, composer_version):
    """(bool, reason) — may ``operation`` run against this resident Composer?

    An unknown version is not a refusal: the agent may predate the status file,
    and the run's own timeout still reports the floor it needs.
    """
    operation = normalize_operation(operation)
    spec = OPERATIONS[operation]
    minimum = spec["min_composer"]
    if not composer_version:
        return True, ""
    try:
        from packaging.version import InvalidVersion, Version

        if Version(composer_version) < Version(minimum):
            reason = (
                f"This needs Composer {minimum} or later; the deployment runs "
                f"{composer_version}. "
            )
            # "Update the resident Composer first" is circular advice on the
            # row whose whole job is that update — and it is the row an old
            # deployment lands on. Name the one command that gets it there.
            if operation.startswith("agent-"):
                return False, reason + (
                    "Run './start.sh self update', then './start.sh agent update' on "
                    "the host once; the card can do it from then on."
                )
            return False, reason + "Update the Composer agent first."
    except (InvalidVersion, TypeError):
        return True, ""
    return True, ""


def required_composer(package_root=None):
    """The Composer floor this DjangoLux release declares, e.g. ``"1.5.3b1"``.

    Read from the running release's own manifest (``requires.services.composer``),
    so an inline update that raises the floor raises it here too. ``""`` when the
    manifest declares none or states it as anything but a single ``>=`` floor.
    """
    root = Path(package_root or Path(__file__).resolve().parents[1])
    try:
        manifest = json.loads((root / "release-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    services = (manifest.get("requires") or {}).get("services") or {}
    spec = str(services.get("composer") or "").replace(" ", "")
    if not spec.startswith(">=") or "," in spec:
        return ""
    return spec[2:]


def composer_behind(composer_version, package_root=None):
    """What the card says when the resident Composer is older than it should be.

    ``None`` when it is current enough, or its version is unknown. Otherwise
    ``{"version", "required", "ops_blocked"}``: ``required`` is the highest floor
    it misses — this release's own, or an operation's — and ``ops_blocked`` says
    whether the card can still update it or only the host can. Updating DjangoLux
    before Composer is allowed, so without this the rows it cannot serve would
    just sit disabled.
    """
    from packaging.version import InvalidVersion, Version

    try:
        current = Version(composer_version)
    except (InvalidVersion, TypeError):
        return None
    missed = []
    ops_blocked = False
    for spec in OPERATIONS.values():
        if spec.get("panel"):
            continue
        if current < Version(spec["min_composer"]):
            missed.append(spec["min_composer"])
            ops_blocked = True
    release_floor = required_composer(package_root)
    try:
        if release_floor and current < Version(release_floor):
            missed.append(release_floor)
    except InvalidVersion:
        pass
    if not missed:
        return None
    return {
        "version": composer_version,
        "required": max(missed, key=Version),
        "ops_blocked": ops_blocked,
    }


def normalize_operation(value):
    """A supported operation name, or raise ``UpdaterError``."""
    name = str(value or "").strip().lower()
    if name not in OPERATIONS:
        raise UpdaterError(f"Unknown deployment operation: {value!r}.")
    return name


def request_path(store=None):
    return state_dir(store) / REQUEST_FILENAME


def ack_path(store=None):
    return state_dir(store) / ACK_FILENAME


def result_path(store=None):
    return state_dir(store) / RESULT_FILENAME


def normalize_digest(value):
    """A compose digest as Composer publishes it, or raise ``UpdaterError``."""
    digest = str(value or "").strip().lower()
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise UpdaterError("The repair preview is missing or unusable; preview it again.")
    return digest


def write_request(store, token, operation, *, compose_digest="", params=None):
    """Ask Composer to perform ``operation``. Task worker only — ``store`` required."""
    if store is None:
        raise UpdaterError("Requesting a deployment operation requires the runtime store.")
    operation = normalize_operation(operation)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "token": str(token)[:64],
        "operation": operation,
        "requested_at": timezone.now().isoformat(),
    }
    if OPERATIONS[operation]["needs_preview"]:
        payload[DIGEST_FIELD] = normalize_digest(compose_digest)
    payload.update(normalize_params(operation, params))
    _atomic_json(request_path(store), payload)


def read_ack(store=None, *, token=""):
    """Composer's acknowledgement for ``token``, or ``{}`` when it has not answered."""
    ack = _read_json(ack_path(store))
    if token and str(ack.get("token") or "") != str(token):
        return {}
    return ack


def read_result(store=None, *, token=""):
    """The result document Composer published for ``token``, or ``{}``.

    Token-matched on purpose: the previous operation's result is still on the
    volume, and showing it as this one's would be a lie the UI cannot detect.
    """
    result = _read_json(result_path(store))
    if token and str(result.get("token") or "") != str(token):
        return {}
    return result


def repairs(result):
    """The repairs a preview or apply reported, bounded for the card."""
    return [r for r in (result or {}).get("repairs") or [] if isinstance(r, dict)]


def summarize(result):
    """Counts the card leads with: how many findings, and how bad."""
    findings = [f for f in (result or {}).get("findings") or [] if isinstance(f, dict)]
    levels = [str(f.get("level") or "").lower() for f in findings]
    return {
        "total": len(findings),
        "ok": levels.count("ok"),
        "warn": levels.count("warn"),
        "fail": levels.count("fail"),
    }
