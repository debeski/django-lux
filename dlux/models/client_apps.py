"""Linked apps, and the devices on which people are signed in to one.

The rules are in ``docs/client-apps.md``; the flow is in ``dlux.auth.client_apps`` and
``dlux.auth.linked_devices``. Codes and tokens are stored as SHA-256 digests only.
``password_mark`` is a digest of the account's stored password hash: a sign-in works only
while it fits.
"""

import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.db.models.functions import SHA256
from django.utils import timezone

from ..auth.forced_change import NO_PASSWORD


class ClientApp(models.Model):
    """An app a superuser linked to this site, and what it may do at most."""

    name = models.CharField(max_length=80, unique=True, verbose_name="Name")
    # The app brings it: a reversed domain name, the same on every site.
    app_id = models.CharField(max_length=100, unique=True, verbose_name="App ID")
    # Names from the project's ``app_abilities.py``, such as "shop.stock_read".
    abilities = models.JSONField(default=list, blank=True, verbose_name="Abilities")
    idle_days = models.PositiveSmallIntegerField(default=90, verbose_name="Days Without Use")
    is_active = models.BooleanField(default=True, verbose_name="Active")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Created By")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")

    class Meta:
        verbose_name = "Linked App"
        verbose_name_plural = "Linked Apps"
        ordering = ['name']

    def __str__(self):
        return self.name

    def clean(self):
        from ..auth.return_addresses import clean_app_id

        super().clean()
        try:
            # Without one the field has its own message.
            self.app_id = clean_app_id(self.app_id) if self.app_id else ''
        except ValueError as exc:
            raise ValidationError({'app_id': str(exc)}) from exc
        if not self.idle_days or self.idle_days > LinkedDevice.LONGEST_DAYS:
            raise ValidationError({'idle_days': f"1 to {LinkedDevice.LONGEST_DAYS} days."})


class _StoredDigest(SHA256):
    """``linked_devices.digest()`` of a column. Django's own form for PostgreSQL needs the pgcrypto extension."""

    def as_postgresql(self, compiler, connection, **extra):
        return self.as_sql(
            compiler, connection, template="ENCODE(SHA256(CONVERT_TO(%(expressions)s, 'UTF8')), 'hex')", **extra)


class SignInQuerySet(models.QuerySet):
    def still_good(self):
        """The ones that work now: in time, for this password, and neither person nor app is switched off."""
        return self.select_related('app', 'user').filter(
            expires_at__gt=timezone.now(), app__is_active=True, user__is_active=True,
            password_mark=_StoredDigest('user__password'))


class LinkedDeviceQuerySet(SignInQuerySet):
    def signed_in(self):
        """The devices whose sign-in works now. Ask this right before anything is sent to a device."""
        # Whoever must set a new password first gets nothing on request either.
        waiting = get_user_model()._base_manager.filter(
            profile__preferences__force_password_change=True).exclude(**NO_PASSWORD)
        return self.still_good().filter(token_hash__isnull=False).exclude(user__in=waiting)


class LinkedDevice(models.Model):
    """One person's one device in one app. The row is the sign-in itself.

    A project may point at it with a required ``ForeignKey(on_delete=CASCADE)``, and only from
    rows that mean nothing without the device, such as a push address (a system check).
    """

    # Everybody signs in again after this long, however often the app is used.
    LONGEST_DAYS = 365

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dlux_linked_devices', verbose_name="User")
    app = models.ForeignKey(ClientApp, on_delete=models.CASCADE, related_name='devices', verbose_name="App")
    # Made by the app at its first start, kept with it on that device.
    device_uid = models.CharField(max_length=64, verbose_name="Device ID")
    # The same number means: this copy of the app still talks to the same sign-in as before.
    link_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, verbose_name="Link ID")
    name = models.CharField(max_length=80, verbose_name="Name")
    model = models.CharField(max_length=80, blank=True, verbose_name="Model")
    system = models.CharField(max_length=80, blank=True, verbose_name="System")
    app_version = models.CharField(max_length=40, blank=True, verbose_name="App Version")
    token_hash = models.CharField(max_length=64, unique=True, null=True, blank=True, verbose_name="Token Digest")
    password_mark = models.CharField(max_length=64, blank=True, verbose_name="Password Digest")
    linked_at = models.DateTimeField(default=timezone.now, verbose_name="Linked At")
    signed_in_at = models.DateTimeField(default=timezone.now, verbose_name="Signed In At")
    last_used_at = models.DateTimeField(blank=True, null=True, verbose_name="Last Used At")
    expires_at = models.DateTimeField(db_index=True, verbose_name="Expires At")

    objects = LinkedDeviceQuerySet.as_manager()

    class Meta:
        verbose_name = "Linked Device"
        verbose_name_plural = "Linked Devices"
        ordering = ['-linked_at', '-pk']
        constraints = [
            models.UniqueConstraint(fields=['user', 'app', 'device_uid'], name='dlux_linked_device_once'),
        ]

    def __str__(self):
        return self.name


class ClientGrant(models.Model):
    """The one-time code between a person's approval and the app's token.

    ``redirect_uri`` is empty for a QR code (``dlux.auth.link_codes``). That one has no app
    until an app scans it, and waits for the person's answer after that.
    """

    app = models.ForeignKey(
        ClientApp, on_delete=models.CASCADE, blank=True, null=True, related_name='+', verbose_name="App")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+', verbose_name="User")
    code_hash = models.CharField(max_length=64, unique=True, verbose_name="Code Digest")
    code_challenge = models.CharField(max_length=43, blank=True, verbose_name="Code Challenge")
    redirect_uri = models.CharField(max_length=500, blank=True, verbose_name="Return Address")
    password_mark = models.CharField(max_length=64, verbose_name="Password Digest")
    expires_at = models.DateTimeField(db_index=True, verbose_name="Expires At")
    approved_at = models.DateTimeField(blank=True, null=True, verbose_name="Approved At")
    used_at = models.DateTimeField(blank=True, null=True, verbose_name="Used At")
    # The sign-in the code bought. Kept while a second use of the code can still arrive: that ends it.
    token_hash = models.CharField(max_length=64, blank=True, verbose_name="Token Digest")

    objects = SignInQuerySet.as_manager()

    class Meta:
        verbose_name = "App Sign-in Code"
        verbose_name_plural = "App Sign-in Codes"


class SignedOutToken(models.Model):
    """A sign-in that was ended on purpose: its app erases its copy when it asks again.

    Points at nothing and is never emptied, neither by a restore nor by a data reset: the
    device may come back online after months.
    """

    dlux_reset = False

    token_hash = models.CharField(max_length=64, unique=True, verbose_name="Token Digest")
    ended_at = models.DateTimeField(default=timezone.now, verbose_name="Ended At")

    class Meta:
        verbose_name = "Signed-out App Sign-in"
        verbose_name_plural = "Signed-out App Sign-ins"


def linked_apps():
    """Apps with their number of devices, for a list."""
    return ClientApp.objects.annotate(device_count=models.Count('devices', filter=Q(devices__user__is_active=True)))


def relations_to(model):
    """Every key that points at ``model``, also one with ``related_name='+'``, which Django hides."""
    return [
        relation for relation in model._meta.get_fields(include_hidden=True)
        if relation.auto_created and not relation.concrete and not relation.related_model._meta.auto_created
        # A GenericRelation is listed the other way round: nothing of its model points here.
        and not relation.field.one_to_many
    ]
