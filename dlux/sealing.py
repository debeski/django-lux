"""The one place that locks and opens the secrets DjangoLux stores.

``DLUX_KEY`` locks them: two-factor secrets, the mail password, the weather and
sign-in credentials, a sensitive task's arguments and server-key backups.
``SECRET_KEY`` keeps Django's own uses (sessions, CSRF, the rate limiter, the
updater probe), so it can be changed without losing a stored secret.

Reading tries ``DLUX_KEY`` and then the keys earlier releases used. Writing keeps
the earlier key until ``manage.py dlux_key relock`` has run, because a release
before :data:`FIRST_RELEASE` cannot open anything locked with ``DLUX_KEY``: until
then a rollback to one loses nothing. The command records the key's fingerprint
on ``DluxUpdateState.sealing_key``, which is never part of a backup or an export.

A project that stores a secret with one of these helpers names the column, so the
command re-locks it too::

    from dlux.sealing import register_sealed_field

    register_sealed_field("accounts.Mailbox", "password", purpose="email")
"""

import base64
import hashlib
import hmac
import os

from django.apps import apps
from django.conf import settings

ENV_KEY = "DLUX_KEY"
#: The first DjangoLux that opens what ``DLUX_KEY`` locks.
FIRST_RELEASE = "1.19.0b1"
MIN_LENGTH = 32

TOTP = "totp"
EMAIL = "email"
WEATHER = "weather"
SIGNIN = "signin"
TASKS = "tasks"
PURPOSES = (TOTP, EMAIL, WEATHER, SIGNIN, TASKS)

#: Names of keys for two-factor secrets and the mail password that nothing locks or opens with any more.
#: A value one of them still opens is locked again with the current key (:func:`leave_removed_names`).
REMOVED_KEY_NAMES = ("DLUX_SECRET_KEY", "DLUX_TOTP_SECRET_KEY", "DLUX_EMAIL_SECRET_KEY")

MAIL_PASSWORD = "mail password"

_SEALED_FIELDS = {}


class Unreadable(ValueError):
    """No key this deployment has opens the value."""


class LeftBehind(ValueError):
    """Moving the secrets would leave these locked with a key that is not here."""

    def __init__(self, labels):
        super().__init__("Some stored secrets open with no key here.")
        self.labels = list(labels)


def deployment_key():
    return str(os.getenv(ENV_KEY) or getattr(settings, ENV_KEY, "") or "").strip()


def fingerprint(key):
    """A one-way mark that tells two keys apart without giving either away."""
    return hmac.new(str(key).encode(), b"dlux:key-fingerprint", hashlib.sha256).hexdigest()[:32] if key else ""


def _secret_key():
    return str(getattr(settings, "SECRET_KEY", "") or "")


def _earlier_seeds(purpose, secret_key=None):
    """The seeds earlier releases derived this purpose's key from; the first one wrote."""
    secret = _secret_key() if secret_key is None else str(secret_key)
    if purpose == WEATHER:
        return ["dlux-weather:" + secret]
    if purpose == SIGNIN:
        return ["dlux-signin:" + secret]
    if purpose == TASKS:
        return ["dlux-taskrunner:" + secret]
    return [secret or f"dlux-{purpose}-secret-dev-key"]


def _fernet(digest):
    from cryptography.fernet import Fernet

    return Fernet(base64.urlsafe_b64encode(digest))


def _new_lock(purpose, key):
    return _fernet(hmac.new(key.encode(), f"dlux:{purpose}".encode(), hashlib.sha256).digest())


def _earlier_locks(purpose, secret_key=None):
    return [_fernet(hashlib.sha256(seed.encode()).digest()) for seed in _earlier_seeds(purpose, secret_key)]


def recorded_key():
    """The fingerprint ``relock`` recorded, or ``""`` while the earlier keys still lock."""
    state = apps.get_model("dlux", "DluxUpdateState")
    return state.objects.filter(pk=1).values_list("sealing_key", flat=True).first() or ""


def locks_with_deployment_key():
    return bool(deployment_key()) and bool(recorded_key())


def seal(purpose, text):
    key = deployment_key()
    lock = _new_lock(purpose, key) if key and recorded_key() else _earlier_locks(purpose)[0]
    return lock.encrypt(str(text).encode("utf-8")).decode("ascii")


def unseal(purpose, token, *, old_keys=()):
    """The text inside ``token``. ``old_keys`` are keys typed for this call: each is
    tried as another deployment's ``DLUX_KEY`` and as its ``SECRET_KEY``."""
    from cryptography.fernet import InvalidToken

    key = deployment_key()
    locks = ([_new_lock(purpose, key)] if key else []) + _earlier_locks(purpose)
    for old in old_keys:
        locks += [_new_lock(purpose, old), *_earlier_locks(purpose, old)]
    raw = str(token or "").encode("utf-8")
    for lock in locks:
        try:
            return lock.decrypt(raw).decode("utf-8")
        except (InvalidToken, ValueError, UnicodeError):
            continue
    raise Unreadable(f"No key of this deployment opens this stored secret ({purpose}).")


def opens_with_deployment_key(purpose, token):
    from cryptography.fernet import InvalidToken

    key = deployment_key()
    if not key:
        return False
    try:
        _new_lock(purpose, key).decrypt(str(token or "").encode("utf-8"))
    except (InvalidToken, ValueError, UnicodeError):
        return False
    return True


# --- every stored secret ------------------------------------------------------

def register_sealed_field(model_label, field, *, purpose=EMAIL, prefix=""):
    """Name a project column that holds a value DjangoLux's helpers locked.

    ``purpose`` is the helper's: ``"email"`` for ``encrypt_email_secret()``,
    ``"totp"`` for ``encrypt_totp_secret()`` (with its ``prefix="fernet$"``).
    """
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown purpose {purpose!r}; one of {', '.join(PURPOSES)}.")
    _SEALED_FIELDS[(str(model_label), str(field))] = (purpose, str(prefix))


def is_sealed_field(model, field):
    """Does ``register_sealed_field()`` name this column?"""
    return any(name == field and label.lower() == model._meta.label_lower for label, name in _SEALED_FIELDS)


def _column_secrets(model, field, purpose, prefix="", cleared=None):
    """``(label, purpose, token, write)`` for each locked value in one column.

    ``write(None)`` clears the value, with the ``cleared`` column values.
    """
    rows = model._base_manager.select_for_update().exclude(**{field: ""}).exclude(**{f"{field}__isnull": True})
    label = f"{model._meta.label}.{field}"
    for pk, value in rows.order_by("pk").values_list("pk", field):
        value = str(value)
        if prefix and not value.startswith(prefix):
            continue  # stored before it was locked at all

        def write(token, pk=pk):
            values = {field: prefix + token} if token is not None else {field: "", **(cleared or {})}
            model._base_manager.filter(pk=pk).update(**values)

        yield label, purpose, value[len(prefix):], write


def _settings_secrets(row):
    """The locked values inside the System Settings row; ``write`` changes ``row`` in memory."""
    places = [(EMAIL, row.email_config, "encrypted_password", MAIL_PASSWORD)]
    extra = row.extra_config if isinstance(row.extra_config, dict) else {}
    signin = extra.get("signin") if isinstance(extra.get("signin"), dict) else {}
    places += [
        (WEATHER, extra.get("weather"), "encrypted_api_key", "weather key"),
        (SIGNIN, signin.get("google"), "encrypted_client_secret", "Google sign-in secret"),
        (SIGNIN, signin.get("apple"), "encrypted_private_key", "Apple sign-in key"),
    ]
    for purpose, holder, name, label in places:
        token = holder.get(name) if isinstance(holder, dict) else ""
        if token:
            yield label, purpose, token, lambda value, holder=holder, name=name: holder.__setitem__(name, value or "")


def open_settings_secrets(row):
    """Put the text of each secret in the place of its locked value. ``row`` is a copy that is never
    stored; a value that no key opens stays locked."""
    for _label, purpose, token, write in list(_settings_secrets(row)):
        try:
            write(unseal(purpose, token))
        except Unreadable:
            continue


def _walk(visit, models=None, before_save=None):
    """Call ``visit(label, purpose, token, write)`` for every stored secret, in one transaction.

    ``models`` (lower-case labels) limits it to secrets stored on those models;
    ``before_save`` gets the System Settings row and may change it too.
    """
    from django.db import transaction

    SystemSettings = apps.get_model("dlux", "SystemSettings")
    columns = [
        ("dlux.Profile", "totp_secret", TOTP, "fernet$", {"is_totp_2fa_enabled": False}),
        ("dlux.DluxTaskRun", "sealed_arguments", TASKS, "", None),
        *((label, field, purpose, prefix, None) for (label, field), (purpose, prefix) in sorted(_SEALED_FIELDS.items())),
    ]

    def wanted(label):
        return models is None or label.lower() in models

    with transaction.atomic():
        row = None
        if wanted("dlux.SystemSettings"):
            row = SystemSettings.objects.select_for_update().filter(pk=1).first()
        if row is not None:
            before = (repr(row.email_config), repr(row.extra_config))
            for item in list(_settings_secrets(row)):
                visit(*item)
            if before_save is not None:
                before_save(row)
            if before != (repr(row.email_config), repr(row.extra_config)):
                row.save(update_fields=["email_config", "extra_config"])
        for label, field, purpose, prefix, cleared in columns:
            if wanted(label):
                for item in list(_column_secrets(apps.get_model(label), field, purpose, prefix, cleared)):
                    visit(*item)


def inventory(old_keys=()):
    """``{"deployment_key", "earlier", "unreadable"}``: labels of the stored secrets, by what opens them."""
    found = {"deployment_key": [], "earlier": [], "unreadable": []}

    def visit(label, purpose, token, write):
        if opens_with_deployment_key(purpose, token):
            found["deployment_key"].append(label)
            return
        try:
            unseal(purpose, token, old_keys=old_keys)
        except Unreadable:
            found["unreadable"].append(label)
        else:
            found["earlier"].append(label)

    _walk(visit)
    return found


def removed_key_names():
    """Which of the removed names this deployment still sets."""
    return [name for name in REMOVED_KEY_NAMES if os.getenv(name) or getattr(settings, name, "")]


def leave_removed_names():
    """Lock what only a key under a removed name opens with the current key; the labels of what was moved.

    Runs after every ``migrate``, so the first start of a release without these names loses
    nothing. The release before still opens the result: it reads the current key as well.
    """
    names = removed_key_names()
    if not names:
        return []
    keys = {str(value) for name in names for value in (os.getenv(name), getattr(settings, name, "")) if value}
    without, given = inventory()["unreadable"], inventory(old_keys=keys)["unreadable"]
    if len(given) == len(without):
        return []
    adopt_secrets(old_keys=keys, keep_mail_test=True)
    for label in given:
        without.remove(label)
    return sorted(without)


def _set_recorded_key(value):
    state = apps.get_model("dlux", "DluxUpdateState")
    state.load()
    state.objects.filter(pk=1).update(sealing_key=value)


def _each_mail_config(row):
    """The mail settings of ``row``, then of each import that can still be taken back."""
    if isinstance(row.email_config, dict):
        yield row.email_config
    Snapshot = apps.get_model("dlux", "SystemSettingsSnapshot")
    for snapshot in Snapshot.objects.select_for_update().filter(reverted_at__isnull=True):
        stored = snapshot.payload.get("settings") if isinstance(snapshot.payload, dict) else None
        config = stored.get("email_config") if isinstance(stored, dict) else None
        if isinstance(config, dict):
            before = dict(config)
            yield config
            if config != before:
                snapshot.save(update_fields=["payload"])


def _carry_mail_test(row, old, new):
    """Keep the mail test result while the same password gets a new lock: the
    connection it vouches for includes the locked password."""
    from .system.normalizers import email_config_fingerprint, normalize_email_config

    for config in _each_mail_config(row):
        if normalize_email_config({**config, "encrypted_password": old})["verified"]:
            moved = normalize_email_config({**config, "encrypted_password": new})
            config["verified_fingerprint"] = email_config_fingerprint(moved)


def _drop_mail_test(row):
    from .system.constants import EMAIL_CONFIG_NO_RESULT

    for config in _each_mail_config(row):
        if config.get("verified"):
            config.update(EMAIL_CONFIG_NO_RESULT)


def adopt_secrets(*, old_keys=(), models=None, clear=False, keep_mail_test=None):
    """Lock stored secrets with the key this deployment writes with now, whatever locked them.

    For rows that came from elsewhere: a restored backup, or a database moved by
    hand. A value no key opens is named, and kept, or cleared when ``clear`` is
    set (a cleared two-factor secret also turns that user's app code off).
    Another server's mail test says nothing about this one: ``keep_mail_test`` says
    whether the data is this deployment's own, by default when no foreign key is
    named and nothing is to be cleared.
    """
    from django.db import transaction

    if keep_mail_test is None:
        keep_mail_test = not (old_keys or clear)
    moved, unreadable, mail_locks = [], [], []

    def visit(label, purpose, token, write):
        try:
            text = unseal(purpose, token, old_keys=old_keys)
        except Unreadable:
            unreadable.append(label)
            if clear:
                write(None)
            return
        locked = seal(purpose, text)
        write(locked)
        moved.append(label)
        if label == MAIL_PASSWORD:
            mail_locks.append((token, locked))

    def settle_mail_test(row):
        if keep_mail_test:
            for old, new in mail_locks:
                _carry_mail_test(row, old, new)
        else:
            _drop_mail_test(row)

    with transaction.atomic():
        _walk(visit, models, before_save=settle_mail_test)
    return {"moved": moved, "unreadable": unreadable}


def move_secrets(*, to_deployment_key, old_keys=(), leave_unreadable=False):
    """Lock every stored secret with ``DLUX_KEY``, or with the earlier keys again.

    All or nothing: one transaction changes the secrets and the recorded key.
    A value no key opens stays as it is and is named in the result. When it was
    locked with the recorded key, going on would hide that key's loss and open the
    rollback guard, so that raises :class:`LeftBehind` unless ``leave_unreadable``.
    """
    from django.db import transaction

    with transaction.atomic():
        recorded, wanted = recorded_key(), fingerprint(deployment_key()) if to_deployment_key else ""
        _set_recorded_key(wanted)
        result = adopt_secrets(old_keys=old_keys, keep_mail_test=True)
        if result["unreadable"] and recorded not in ("", wanted) and not leave_unreadable:
            raise LeftBehind(result["unreadable"])
        return result


def relock_problem(baked):
    """Why the secrets cannot be locked with ``DLUX_KEY`` now, or ``""``.

    ``baked`` is the DjangoLux in the application image."""
    key = deployment_key()
    if not key:
        return "DLUX_KEY is not set. Run ./start.sh check --fix at a terminal on the server; it creates one."
    if len(key) < MIN_LENGTH:
        return f"DLUX_KEY has {len(key)} characters; use at least {MIN_LENGTH} random ones."
    if key == _secret_key():
        return "DLUX_KEY is the same as DJANGO_SECRET_KEY. Give it a value of its own."
    if before_first_release(baked):
        return (
            f"The application image has DjangoLux {baked}. The mail relay runs the image's DjangoLux, and one "
            f"before {FIRST_RELEASE} cannot open what DLUX_KEY locks. Deploy an image with DjangoLux 1.19 first."
        )
    return ""


def before_first_release(version):
    """Is ``version`` a release that cannot open what ``DLUX_KEY`` locks? Unknown is no."""
    from packaging.version import InvalidVersion, Version

    try:
        return Version(str(version or "")) < Version(FIRST_RELEASE)
    except InvalidVersion:
        return False


def rollback_blocked(target):
    """Would a rollback to ``target`` leave stored secrets it cannot open?"""
    return bool(recorded_key()) and before_first_release(target)


ROLLBACK_REFUSAL = (
    "The stored secrets are locked with DLUX_KEY, which that release cannot open: two-factor "
    "sign-in and mail would stop. Run './start.sh run -m web dlux_key revert' on the server first, "
    "then roll back."
)
