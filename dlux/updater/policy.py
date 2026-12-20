"""The deployment update policy: which update paths this deployment allows.

``DLUX_UPDATE_POLICY`` (in ``.secrets/.env``) is read by web, the task worker and
the resident Composer pair, and each side refuses what it does not allow:

- ``all``: every update path (the default);
- ``none``: no updates at all;
- a comma list of the paths it allows: ``inline`` (DjangoLux inline runtime
  updates), ``image`` (application image updates), ``composer`` (resident
  Composer updates). ``image`` and ``image,composer`` are the image-only policies.

Checks, rollbacks and the operator's own shell commands stay allowed under every
value. An unknown value, an empty item or a keyword inside a list counts as
``none``: a typo must never allow more than the operator meant.

Composer mirrors this module in ``composer/update_policy.py``;
``dlux/tests/fixtures/update_policy_cases.json`` is the contract both test.

The resident Composer reports the policy it enforces in ``agent-status.json``. The
pair is recreated only by ``./start.sh up`` or ``agent update``, so after an edit
it can still run on the old value; DjangoLux then allows only what both values
allow, because Composer refuses the rest anyway, and says so.
"""

from __future__ import annotations

import os

from django.conf import settings

from .channel import _read_json
from .runtime import state_dir

ALL = "all"
INLINE = "inline"
NONE = "none"

INLINE_UPDATE = "inline"
IMAGE_UPDATE = "image"
COMPOSER_UPDATE = "composer"
#: Every update path, in the order a canonical list names them.
PATHS = (INLINE_UPDATE, IMAGE_UPDATE, COMPOSER_UPDATE)

#: The first Composer whose resident pair reads a list; older ones read it as ``none``.
PATH_LIST_COMPOSER = "1.12.0b2"

_WHAT = {
    INLINE_UPDATE: "inline DjangoLux updates",
    IMAGE_UPDATE: "application image updates",
    COMPOSER_UPDATE: "Composer updates",
}


def parse(value):
    """``(allowed paths, valid)``: empty means ``all``; anything unknown allows nothing."""
    text = str(value if value is not None else "").strip().lower()
    if not text or text == ALL:
        return frozenset(PATHS), True
    if text == NONE:
        return frozenset(), True
    items = [item.strip() for item in text.split(",")]
    if not all(item in PATHS for item in items):
        return frozenset(), False
    return frozenset(items), True


def canonical(paths):
    """The value naming ``paths``: ``all``, ``none``, or the list in ``PATHS`` order."""
    allowed = set(paths)
    if allowed >= set(PATHS):
        return ALL
    return ",".join(path for path in PATHS if path in allowed) or NONE


def normalize(value):
    """``(policy, valid)``: the canonical value; empty means ``all``, unknown ``none``."""
    paths, valid = parse(value)
    return canonical(paths), valid


def needs_path_lists(value):
    """Does a reader without path lists read this valid value as ``none``? It compares the
    value as written: ``inline,image,composer`` means ``all`` here and ``none`` there."""
    text = str(value if value is not None else "").strip().lower()
    return parse(value)[1] and text not in ("", ALL, INLINE, NONE)


def intersect(first, second):
    """The policy naming the paths both values allow."""
    return canonical(parse(first)[0] & parse(second)[0])


def describe(policy):
    """What ``policy`` allows, for the doctor."""
    allowed = parse(policy)[0]
    if allowed >= set(PATHS):
        return "every update path is allowed"
    if not allowed:
        return "updates are refused; checks and rollbacks still run"
    named = " and ".join(_WHAT[path] for path in PATHS if path in allowed)
    refused = " and ".join(_WHAT[path] for path in PATHS if path not in allowed)
    return f"{named} only; {refused} are refused"


def configured_raw():
    return str(getattr(settings, "DLUX_UPDATE_POLICY", os.getenv("DLUX_UPDATE_POLICY", "")) or "")


def configured_policy():
    return normalize(configured_raw())[0]


def resident_policy(store=None):
    """The policy the resident Composer reports enforcing, or ``""`` when it
    does not report one (no agent, or a Composer older than 1.11.0)."""
    try:
        status = _read_json(state_dir(store) / "agent" / "agent-status.json")
    except Exception:
        return ""
    raw = status.get("update_policy") if isinstance(status, dict) else None
    if raw is None:
        return ""
    return normalize(raw)[0]


def resident_reads_lists(store=None):
    """Does the resident Composer know path lists? An unknown version is not a no."""
    from packaging.version import InvalidVersion, Version

    from .ops import resident_composer_version

    try:
        return Version(resident_composer_version(store)) >= Version(PATH_LIST_COMPOSER)
    except InvalidVersion:
        return True


def effective_policy(store=None):
    web = configured_policy()
    resident = resident_policy(store)
    return intersect(web, resident) if resident else web


def allows(kind, store=None):
    return kind in parse(effective_policy(store))[0]


def refusal(kind):
    what = _WHAT[kind]
    return (
        f"{what[0].upper()}{what[1:]} are turned off by this deployment's update policy "
        f"(DLUX_UPDATE_POLICY={effective_policy()}). Deploy from the server instead."
    )


def status(store=None):
    """What the Updates card and the doctor report about the policy."""
    raw = configured_raw()
    web, valid = normalize(raw)
    resident = resident_policy(store)
    effective = effective_policy(store)
    allowed = parse(effective)[0]
    return {
        "policy": effective,
        "configured": web,
        "configured_valid": valid,
        "resident": resident,
        "mismatch": bool(resident) and resident != web,
        # It reads this deployment's list as ``none`` until Composer is updated.
        "resident_too_old": bool(resident) and needs_path_lists(raw) and not resident_reads_lists(store),
        # Web restricts, but no Composer says it enforces it: a compromised web
        # could still write the image trigger.
        "resident_unenforced": not resident and effective != ALL,
        "allows_inline": INLINE_UPDATE in allowed,
        "allows_image": IMAGE_UPDATE in allowed,
        "allows_composer": COMPOSER_UPDATE in allowed,
    }
