"""The sign-in of one device: how it begins, how long it lasts and the ways it ends.

Two ends are told apart, because the app acts on them (``docs/client-apps.md``):

* ``sign_out()``: a person ended it on purpose. The row goes, the digest of its token stays
  in ``SignedOutToken``, and the app erases its copy when it asks again.
* ``must_sign_in_again()``: a new password, a new role, a restore, a code used twice. The row
  stays, and the app locks its copy and keeps what it has not sent yet.
"""

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import DateTimeField, ExpressionWrapper, F
from django.db.models.functions import Coalesce
from django.utils import timezone

logger = logging.getLogger('dlux')

TOKEN_PREFIX = 'dluxt_'
LAST_USED_EVERY = timedelta(minutes=5)
# One person rarely has more devices than this in one app; the least recently used goes.
DEVICES_PER_APP = 20

SIGNED_OUT, SIGN_IN_AGAIN, APP_OFF = 'signed_out', 'invalid_token', 'app_off'


def digest(value):
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()


def password_is_the_same(row):
    """Is the password of ``row.user`` still the one of the sign-in, however it was changed?

    ``dlux.signals`` ends the sign-ins when an account is saved with a new password. This
    also sees one written to the database, or changed while an older release ran.
    """
    return hmac.compare_digest(row.password_mark, digest(row.user.password))


def state_of(device):
    """``''`` for a working sign-in, otherwise ``APP_OFF`` or ``SIGN_IN_AGAIN``. For the lists."""
    if device.token_hash is None or device.expires_at <= timezone.now() or not password_is_the_same(device):
        return SIGN_IN_AGAIN
    return '' if device.app.is_active else APP_OFF


# ── Beginning and going on ───────────────────────────────────────────────────

def _until(app, signed_in_at, now):
    from ..models import LinkedDevice

    return min(now + timedelta(days=app.idle_days), signed_in_at + timedelta(days=LinkedDevice.LONGEST_DAYS))


def clean_text(value, length):
    return ' '.join(''.join(char if char.isprintable() else ' ' for char in str(value or '')).split())[:length].strip()


def free_name(user, app, wanted, *, besides=None):
    """``wanted``, or "iPhone 2" if the person already calls another device of the app that."""
    from ..models import LinkedDevice

    taken = {name.casefold() for name in
             LinkedDevice.objects.filter(user=user, app=app).exclude(pk=besides).values_list('name', flat=True)}
    name, number = wanted, 1
    while name.casefold() in taken:
        number += 1
        name = f'{wanted[:75].rstrip()} {number}'
    return name


def person_id(user):
    """What an app knows the account by: it outlives another name and a restore.

    Not the key alone. After a restore the next account can get the key of one that was made since the backup.
    """
    return digest(f'{user.pk}:{int(user.date_joined.timestamp())}')[:32]


def sign_in(app, user, details):
    """``user`` signs in to ``app`` on a device: ``(LinkedDevice, raw token)``. The raw token is shown once.

    The same device gets its row back: its name, its link ID and every project row about it.
    """
    from ..models import LinkedDevice

    now = timezone.now()
    facts = {
        'model': clean_text(details.get('device_model'), 80),
        'system': clean_text(details.get('device_system'), 80),
        'app_version': clean_text(details.get('app_version'), 40),
    }
    # An app that names no device has a new one at every sign-in.
    uid = str(details.get('device_id') or '') or secrets.token_urlsafe(24)
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    fresh = {
        **facts, 'token_hash': digest(raw), 'password_mark': digest(user.password),
        'signed_in_at': now, 'last_used_at': now, 'expires_at': _until(app, now, now),
    }
    with transaction.atomic():
        device = LinkedDevice.objects.select_for_update(of=('self',)).filter(user=user, app=app, device_uid=uid).first()
        if device is None:
            _make_room(user, app, uid)
            name = free_name(user, app, clean_text(details.get('device_name'), 80) or facts['model'] or app.name)
            device, created = LinkedDevice.objects.get_or_create(
                user=user, app=app, device_uid=uid, defaults={**fresh, 'name': name, 'linked_at': now})
        else:
            created = False
        if not created:
            for field, value in fresh.items():
                setattr(device, field, value)
            device.save(update_fields=list(fresh))
    return device, raw


def _make_room(user, app, uid):
    from ..models import LinkedDevice

    # The device itself may be there by now, from another code: it needs no room.
    mine = LinkedDevice.objects.filter(user=user, app=app).exclude(device_uid=uid)
    # One query: a device that signs in right after it is not among the ones to go.
    for device in mine.order_by(Coalesce('last_used_at', 'signed_in_at').desc(), '-pk')[DEVICES_PER_APP - 1:]:
        forget(device)


def was_used(device):
    """Writes the last use now and then, and moves the end with it.

    Only if the end is still the one ``device`` was read with: a request that is under way when
    the sign-in ends, or gets fewer days, must not move it.
    """
    from ..models import LinkedDevice

    now = timezone.now()
    if device.last_used_at and now - device.last_used_at <= LAST_USED_EVERY:
        return
    as_read = {'token_hash': device.token_hash, 'expires_at': device.expires_at}
    LinkedDevice.objects.filter(pk=device.pk, expires_at__gt=now, **as_read).update(
        last_used_at=now, expires_at=_until(device.app, device.signed_in_at, now))


def days_changed(app):
    """The app has another number of days without use. A shorter one counts from each device's last use."""
    end = ExpressionWrapper(
        Coalesce('last_used_at', 'signed_in_at') + timedelta(days=app.idle_days), output_field=DateTimeField())
    app.devices.annotate(end=end).filter(expires_at__gt=F('end')).update(expires_at=F('end'))


def look_up(raw):
    """``(LinkedDevice, '')`` for a token that works, otherwise ``(None, why not)``."""
    from ..models import LinkedDevice, SignedOutToken

    if not raw.startswith(TOKEN_PREFIX):
        return None, SIGN_IN_AGAIN
    token_hash = digest(raw)
    device = LinkedDevice.objects.select_related('app', 'user').filter(token_hash=token_hash).first()
    if device is None:
        gone = SignedOutToken.objects.filter(token_hash=token_hash).exists()
        return None, SIGNED_OUT if gone else SIGN_IN_AGAIN
    if not device.user.is_active:
        # Switched off past the signals: by an update of many rows, or in the database.
        sign_out([device])
        return None, SIGNED_OUT
    problem = state_of(device)
    return (None, problem) if problem else (device, '')


# ── Ending ───────────────────────────────────────────────────────────────────

def remember_signed_out(device):
    """The token of ``device`` was ended on purpose. Called for every row that is deleted, too."""
    from ..models import SignedOutToken

    if device.token_hash:
        SignedOutToken.objects.get_or_create(token_hash=device.token_hash)


def _delete(device):
    """Deletes the row with what hangs on it. An error in a project's receiver must not keep the sign-in alive,
    so this is a transaction of its own. A device that signed in again in between keeps its row."""
    try:
        with transaction.atomic():
            ended = type(device).objects.select_for_update(of=('self',)).filter(pk=device.pk, token_hash=None).first()
            if ended is not None:
                ended.delete()
    except Exception:
        logger.exception('A linked device was signed out, but its row could not be deleted.')
        return False
    return True


def _end_token(device):
    """Only the token ``device`` was read with: a sign-in made since then goes on."""
    type(device).objects.filter(pk=device.pk, token_hash=device.token_hash).update(
        token_hash=None, expires_at=timezone.now())
    device.token_hash = None


def sign_out(devices):
    """End these sign-ins on purpose: each app erases its copy when it asks again. Returns how many."""
    from ..models import LinkedDevice

    count = 0
    for device in devices:
        with transaction.atomic():
            # The device may have signed in again since the list was read: the token it has now is the one that ends.
            now = LinkedDevice.objects.select_for_update(of=('self',)).filter(pk=device.pk).first() or device
            remember_signed_out(now)
            _end_token(now)
        _delete(now)
        count += 1
    return count


def forget(device):
    """The row goes without a word to the app: the app ended it itself, or there were too many."""
    _end_token(device)
    _delete(device)


def must_sign_in_again(**which):
    """Lock these devices: the row stays, its token does not work any more. Returns how many worked."""
    from ..models import LinkedDevice

    now = timezone.now()
    return LinkedDevice.objects.filter(expires_at__gt=now, **which).update(expires_at=now)


def end_codes(**which):
    """Delete these codes. One that is used or allowed at this moment is looked at again and stays."""
    from ..models import ClientGrant

    with transaction.atomic():
        # ``delete()`` alone reads the rows first and then deletes them whatever they have become.
        locked = ClientGrant.objects.select_for_update().filter(**which).order_by('pk').values_list('pk', flat=True)
        ClientGrant.objects.filter(pk__in=list(locked)).delete()


def sign_out_everyone(*, user=None, app=None):
    """Sign out every device of a person or of an app, and end the codes still waiting."""
    from ..models import LinkedDevice

    owner = {'user': user} if user is not None else {'app': app}
    end_codes(used_at=None, **owner)
    return sign_out(LinkedDevice.objects.filter(**owner))


def lock_everyone(user):
    """Every device of ``user`` signs in again, and codes still waiting are worth nothing."""
    end_codes(user=user, used_at=None)
    return must_sign_in_again(user=user)


def keep_everyone(user, stored_before):
    """The same password is stored another way: what fitted the old hash goes on with the new one."""
    from ..models import ClientGrant, LinkedDevice

    # The codes first: a sign-in under way holds its code, so its device is there when the devices follow.
    for model in (ClientGrant, LinkedDevice):
        model.objects.filter(user=user, password_mark=digest(stored_before)).update(password_mark=digest(user.password))


def after_restore():
    """Restored sign-ins are of another time: each device signs in again, and is no longer the same link."""
    from ..models import LinkedDevice, SignedOutToken

    # Signed out after the backup was made: it stays signed out.
    LinkedDevice.objects.filter(token_hash__in=SignedOutToken.objects.values('token_hash')).delete()
    now = timezone.now()
    for pk in LinkedDevice.objects.values_list('pk', flat=True):
        LinkedDevice.objects.filter(pk=pk).update(expires_at=now, link_id=uuid.uuid4())
