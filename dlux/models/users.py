"""Profiles, devices, presence and public registration."""

from django.apps import apps
from django.db import models, transaction
from django.conf import settings
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from ..system.constants import (
    REGISTRATION_ACTIVATION_AUTO_LOGIN,
    REGISTRATION_ACTIVATION_CHOICES,
    REGISTRATION_STATUS_ACTIVATED,
    REGISTRATION_STATUS_CHOICES,
    REGISTRATION_STATUS_EXPIRED,
    REGISTRATION_STATUS_PENDING_APPROVAL,
    REGISTRATION_STATUS_PENDING_EMAIL,
    REGISTRATION_STATUS_REJECTED,
)
import hashlib
import secrets
from datetime import timedelta

from ..auth.signals import public_user_activated
from ..text import one_line
from ._shared import logger
from .base import ScopedModel
from .scopes import GroupProfile, Scope, ScopeSettings


class Profile(ScopedModel):
    # Longest side of a stored profile picture, in pixels.
    PICTURE_EDGE = 300

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile', verbose_name="User")
    phone = models.CharField(max_length=15, blank=True, null=True, verbose_name="Phone Number")
    profile_picture = models.ImageField(upload_to='profile_pictures/', null=True, blank=True)
    # deleted_at is inherited from ScopedModel
    preferences = models.JSONField(default=dict, blank=True, verbose_name="User Preferences")
    # Per-user onboarding flag: set once the user completes/skips the Initial User Setup modal.
    is_configured = models.BooleanField(default=False, verbose_name="Completed Initial User Setup")
    # A line of the person's own under their name; the interface calls it "Signature".
    tagline = models.CharField(max_length=60, blank=True, default='', db_default='', verbose_name="Signature")
    # What the person pinned to their Overview, in order. Not in `preferences`: a reset empties those.
    pins = models.JSONField(blank=True, null=True, verbose_name="Pins")

    # 2FA Fields
    is_email_2fa_enabled = models.BooleanField(default=False, verbose_name="2FA via Email")
    is_phone_2fa_enabled = models.BooleanField(default=False, verbose_name="2FA via Phone")
    is_totp_2fa_enabled = models.BooleanField(default=False, verbose_name="2FA via App")
    totp_secret = models.CharField(max_length=255, blank=True, null=True, verbose_name="TOTP Secret")
    backup_codes = models.JSONField(default=list, blank=True, verbose_name="Backup Codes")
    email_verified_at = models.DateTimeField(blank=True, null=True, verbose_name="Email Verified At")

    @property
    def is_2fa_enabled(self):
        """Returns True if any 2FA method is enabled."""
        return self.is_email_2fa_enabled or self.is_phone_2fa_enabled or self.is_totp_2fa_enabled

    @property
    def full_name(self):
        return f"{self.user.first_name} {self.user.last_name}".strip()

    def __str__(self):
        return self.user.username

    @property
    def profile_pic(self):
        """Standardized property to access profile picture with default fallback."""
        if self.profile_picture:
            return self.profile_picture
        return None

    def save(self, *args, **kwargs):
        """Encrypt the TOTP secret and redraw a new profile picture."""
        if self.totp_secret:
            from ..utils import encrypt_totp_secret
            self.totp_secret = encrypt_totp_secret(self.totp_secret)

        update_fields = kwargs.get('update_fields')
        if update_fields is None or 'tagline' in update_fields:
            self.tagline = one_line(self.tagline)
        if update_fields is None or 'profile_picture' in update_fields:
            self._redraw_profile_picture()

        super().save(*args, **kwargs)

    def _redraw_profile_picture(self):
        """Store a picture small, upright and as WebP; a stored WebP is left alone."""
        from ..utils.images import PictureError, RedrawnPicture, redraw_picture

        picture = self.profile_picture
        if not picture or (picture._committed and picture.name.lower().endswith('.webp')):
            return
        try:
            if not isinstance(picture.file, RedrawnPicture):
                redrawn = redraw_picture(picture.file, self.PICTURE_EDGE)
                picture.save(redrawn.name, redrawn, save=False)
        except (PictureError, OSError) as exc:
            logger.warning("Profile picture %s stays as it is: %s", picture.name, exc)

    class Meta:
        verbose_name = "Profile"
        verbose_name_plural = "Profiles"
        default_permissions = ()
        permissions = [
            ("manage_staff", "Can manage staff"),
            ("manage_scopes", "Can manage scopes and all users"),
            ("view_reports", "Can view reports"),
            ("view_audit_fields", "Can view audit fields (created/updated by/at) in tables and detail views"),
            ("download_backup", "Can download backup"),
        ]


def apply_public_registration_defaults(user):
    """
    Apply admin-marked Scope and Group preset defaults to an activated public
    registration account. Defaults are owned by the Scopes and Groups managers,
    not System Settings.
    """
    if not getattr(user, 'pk', None):
        return

    profile, _created = Profile.all_objects.get_or_create(user=user)
    scope = None

    try:
        if ScopeSettings.load().is_enabled:
            scope = Scope.objects.filter(is_public_registration_default=True).order_by('name', 'pk').first()
            if scope is not None and profile.scope_id != scope.pk:
                profile.scope = scope
                profile.save(update_fields=['scope'])
    except Exception:
        logger.exception("Failed to apply default public-registration scope for user pk=%s", user.pk)

    try:
        Group = apps.get_model('auth', 'Group')
        default_profiles = GroupProfile.objects.filter(
            is_active=True,
            is_public_registration_default=True,
        )
        if scope is not None:
            default_profiles = default_profiles.filter(models.Q(scope__isnull=True) | models.Q(scope=scope))
        else:
            default_profiles = default_profiles.filter(scope__isnull=True)
        groups = Group.objects.filter(dlux_profile__in=default_profiles)
        if groups.exists():
            from ..utils import set_user_group_presets
            set_user_group_presets(user, list(groups), actor=None, manageable_groups=groups)
    except Exception:
        logger.exception("Failed to apply default public-registration group presets for user pk=%s", user.pk)


class TrustedDevice(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='trusted_devices',
        verbose_name="User",
    )
    token_hash = models.CharField(max_length=64, unique=True, verbose_name="Token Hash")
    session_key = models.CharField(max_length=64, blank=True, verbose_name="Session Key")
    device_label = models.CharField(max_length=255, blank=True, verbose_name="Device Label")
    ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name="IP Address")
    user_agent = models.TextField(blank=True, verbose_name="User Agent")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    last_used_at = models.DateTimeField(auto_now=True, verbose_name="Last Used At")
    trusted_until = models.DateTimeField(verbose_name="Trusted Until")
    revoked_at = models.DateTimeField(blank=True, null=True, verbose_name="Revoked At")

    class Meta:
        verbose_name = "Trusted Device"
        verbose_name_plural = "Trusted Devices"
        ordering = ['-last_used_at']

    def __str__(self):
        return f"{self.user} trusted device"

    @property
    def is_active(self):
        return self.revoked_at is None and self.trusted_until > timezone.now()


class UserKnownDevice(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='dlux_known_devices',
        verbose_name="User",
    )
    device_hash = models.CharField(max_length=64, verbose_name="Device Hash")
    device_label = models.CharField(max_length=255, blank=True, verbose_name="Device Label")
    trusted_device = models.ForeignKey(
        'dlux.TrustedDevice',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='known_device_links',
        verbose_name="Trusted Device",
    )
    ip_addresses = models.JSONField(default=list, blank=True, verbose_name="IP Addresses")
    user_agents = models.JSONField(default=list, blank=True, verbose_name="User Agents")
    browser_names = models.JSONField(default=list, blank=True, verbose_name="Browsers")
    os_names = models.JSONField(default=list, blank=True, verbose_name="Operating Systems")
    first_seen_at = models.DateTimeField(default=timezone.now, verbose_name="First Seen At")
    last_seen_at = models.DateTimeField(default=timezone.now, verbose_name="Last Seen At")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated At")

    class Meta:
        verbose_name = "Known Device"
        verbose_name_plural = "Known Devices"
        ordering = ['-last_seen_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'device_hash'], name='dlux_unique_known_device'),
        ]
        indexes = [
            models.Index(fields=['user', '-last_seen_at'], name='dlux_known_device_seen_idx'),
        ]

    def __str__(self):
        return f"{self.user} known device"


class UserPresenceSession(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='dlux_presence_sessions',
        verbose_name="User",
    )
    known_device = models.ForeignKey(
        'dlux.UserKnownDevice',
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name='presence_sessions',
        verbose_name="Known Device",
    )
    session_key_hash = models.CharField(max_length=64, verbose_name="Session Key Hash")
    session_key = models.CharField(max_length=64, blank=True, verbose_name="Session Key")
    device_label = models.CharField(max_length=255, blank=True, verbose_name="Device Label")
    ip_addresses = models.JSONField(default=list, blank=True, verbose_name="IP Addresses")
    user_agents = models.JSONField(default=list, blank=True, verbose_name="User Agents")
    browser_names = models.JSONField(default=list, blank=True, verbose_name="Browsers")
    os_names = models.JSONField(default=list, blank=True, verbose_name="Operating Systems")
    first_seen_at = models.DateTimeField(default=timezone.now, verbose_name="First Seen At")
    last_seen_at = models.DateTimeField(default=timezone.now, verbose_name="Last Seen At")
    estimated_seconds = models.PositiveIntegerField(default=0, verbose_name="Estimated Seconds")
    request_count = models.PositiveIntegerField(default=0, verbose_name="Request Count")
    ended_at = models.DateTimeField(blank=True, null=True, verbose_name="Ended At")
    revoked_at = models.DateTimeField(blank=True, null=True, verbose_name="Revoked At")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated At")

    class Meta:
        verbose_name = "Presence Session"
        verbose_name_plural = "Presence Sessions"
        ordering = ['-last_seen_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'session_key_hash'], name='dlux_unique_presence_session'),
        ]
        indexes = [
            models.Index(fields=['user', '-last_seen_at'], name='dlux_presence_seen_idx'),
            models.Index(fields=['session_key_hash'], name='dlux_presence_session_idx'),
        ]

    def __str__(self):
        return f"{self.user} presence session"


class PublicRegistration(models.Model):
    dlux_auto_create_user_profile = False

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='public_registration',
        verbose_name="User",
    )
    email = models.EmailField(db_index=True, verbose_name="Email")
    status = models.CharField(
        max_length=32,
        choices=REGISTRATION_STATUS_CHOICES,
        default=REGISTRATION_STATUS_PENDING_EMAIL,
        db_index=True,
        verbose_name="Status",
    )
    activation_mode = models.CharField(
        max_length=32,
        choices=REGISTRATION_ACTIVATION_CHOICES,
        default=REGISTRATION_ACTIVATION_AUTO_LOGIN,
        verbose_name="Activation Mode",
    )
    token_hash = models.CharField(max_length=64, blank=True, verbose_name="Verification Token Hash")
    signup_method = models.CharField(max_length=32, default='link', db_default='link', verbose_name="Sign-up Method")
    consented_at = models.DateTimeField(blank=True, null=True, verbose_name="Consented At")
    consent_policy_version = models.CharField(max_length=64, blank=True, default='', db_default='', verbose_name="Consent Policy Version")
    activated_at = models.DateTimeField(blank=True, null=True, verbose_name="Activated At")
    ip_address = models.GenericIPAddressField(blank=True, null=True, verbose_name="IP Address")
    user_agent = models.TextField(blank=True, verbose_name="User Agent")
    expires_at = models.DateTimeField(verbose_name="Expires At")
    verified_at = models.DateTimeField(blank=True, null=True, verbose_name="Verified At")
    approved_at = models.DateTimeField(blank=True, null=True, verbose_name="Approved At")
    rejected_at = models.DateTimeField(blank=True, null=True, verbose_name="Rejected At")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        blank=True,
        null=True,
        related_name='approved_public_registrations',
        on_delete=models.SET_NULL,
        verbose_name="Approved By",
    )
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        blank=True,
        null=True,
        related_name='rejected_public_registrations',
        on_delete=models.SET_NULL,
        verbose_name="Rejected By",
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="Updated At")

    class Meta:
        verbose_name = "Public Registration"
        verbose_name_plural = "Public Registrations"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.email} ({self.status})"

    @staticmethod
    def hash_token(token):
        return hashlib.sha256(str(token).encode('utf-8')).hexdigest()

    @classmethod
    def create_for_user(
        cls,
        user,
        email,
        activation_mode,
        ip_address=None,
        user_agent='',
        ttl_seconds=86400,
        consent=None,
        signup_method='link',
    ):
        consent = consent or {}
        token = secrets.token_urlsafe(32)
        registration = cls.objects.create(
            user=user,
            email=email,
            activation_mode=activation_mode,
            token_hash=cls.hash_token(token),
            signup_method=signup_method,
            consented_at=consent.get('consented_at'),
            consent_policy_version=consent.get('policy_version', '') or '',
            ip_address=ip_address,
            user_agent=(user_agent or '')[:2000],
            expires_at=timezone.now() + timedelta(seconds=ttl_seconds),
        )
        return registration, token

    def rotate_token(self, ttl_seconds=86400):
        """Replace the verification token (the old link stops working) and return the new one."""
        token = secrets.token_urlsafe(32)
        self.token_hash = self.hash_token(token)
        self.expires_at = timezone.now() + timedelta(seconds=ttl_seconds)
        self.save(update_fields=['token_hash', 'expires_at', 'updated_at'])
        return token

    def token_matches(self, token):
        if not token or not self.token_hash:
            return False
        return constant_time_compare(self.token_hash, self.hash_token(token))

    @property
    def is_expired(self):
        return timezone.now() >= self.expires_at

    # Every way to register makes the account inactive. One that is active by now was switched on by
    # an administrator who did not wait for the mail: its link closes the registration, nothing else.

    def mark_expired(self):
        if self.status == REGISTRATION_STATUS_PENDING_EMAIL:
            if not self.user.is_active:
                self.status = REGISTRATION_STATUS_EXPIRED
            else:
                self.claim_activation()
            self.token_hash = ''
            self.save(update_fields=['status', 'token_hash', 'updated_at'])

    def mark_verified(self, request=None):
        with transaction.atomic():
            self.verified_at = timezone.now()
            self.token_hash = ''
            update_fields = ['verified_at', 'token_hash', 'updated_at']
            in_use = self.user.is_active
            if in_use:
                self.claim_activation()
            elif self.activation_mode != REGISTRATION_ACTIVATION_AUTO_LOGIN:
                self.status = REGISTRATION_STATUS_PENDING_APPROVAL
                update_fields.append('status')
            self.save(update_fields=update_fields)

            profile = getattr(self.user, 'profile', None)
            if profile and not profile.email_verified_at:
                profile.email_verified_at = self.verified_at
                profile.save(update_fields=['email_verified_at'])

            if self.activation_mode == REGISTRATION_ACTIVATION_AUTO_LOGIN and not in_use:
                self.activate(request=request)

    def approve(self, actor, request=None):
        with transaction.atomic():
            self.approved_at = timezone.now()
            self.approved_by = actor
            self.save(update_fields=['approved_at', 'approved_by', 'updated_at'])
            self.activate(request=request)

    def activate(self, request=None):
        """
        Activate the user and send ``public_user_activated`` once.

        The claim is one conditional UPDATE, so a second call (a double-clicked
        link, two approvals, a stale copy) returns False and sends nothing.
        Receivers run inside this transaction; an exception rolls it back.
        """
        with transaction.atomic():
            if not self.claim_activation():
                return False
            self.user.is_active = True
            self.user.save(update_fields=['is_active'])
            apply_public_registration_defaults(self.user)
            public_user_activated.send(
                sender=type(self),
                user=self.user,
                method=self.signup_method or 'link',
                registration=self,
                request=request,
            )
        return True

    def claim_activation(self):
        """Mark this registration activated once; False when it already was."""
        now = timezone.now()
        claimed = type(self).objects.filter(pk=self.pk, activated_at__isnull=True).exclude(
            status=REGISTRATION_STATUS_ACTIVATED,
        ).update(activated_at=now, status=REGISTRATION_STATUS_ACTIVATED, updated_at=now)
        if claimed:
            self.activated_at = now
            self.status = REGISTRATION_STATUS_ACTIVATED
            self.updated_at = now
        return bool(claimed)

    def reject(self, actor):
        self.status = REGISTRATION_STATUS_REJECTED
        self.rejected_at = timezone.now()
        self.rejected_by = actor
        self.token_hash = ''
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.save(update_fields=['status', 'rejected_at', 'rejected_by', 'token_hash', 'updated_at'])


class SocialIdentity(models.Model):
    """A Google or Apple account linked to a local user, by the provider's subject."""

    dlux_auto_create_user_profile = False

    PROVIDER_CHOICES = (('google', 'Google'), ('apple', 'Apple'))

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='social_identities',
        verbose_name="User",
    )
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES, verbose_name="Provider")
    subject = models.CharField(max_length=255, verbose_name="Subject")
    email = models.EmailField(blank=True, verbose_name="Email")
    private_email = models.BooleanField(default=False, verbose_name="Private Relay Email")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    last_used_at = models.DateTimeField(blank=True, null=True, verbose_name="Last Used At")

    class Meta:
        verbose_name = "Social Identity"
        verbose_name_plural = "Social Identities"
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['provider', 'subject'], name='dlux_social_identity_provider_subject'),
        ]

    def __str__(self):
        return f"{self.provider}:{self.email or self.subject}"


class RemovedSocialIdentity(models.Model):
    """A Google or Apple account that was disconnected: it signs in again only once its owner connects it.

    A table of its own rather than a mark on ``SocialIdentity``, which a release
    without this one would sign in with after a rollback.
    """

    dlux_auto_create_user_profile = False

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='removed_social_identities',
        verbose_name="User",
    )
    provider = models.CharField(max_length=16, choices=SocialIdentity.PROVIDER_CHOICES, verbose_name="Provider")
    subject = models.CharField(max_length=255, verbose_name="Subject")
    removed_at = models.DateTimeField(auto_now=True, verbose_name="Removed At")

    class Meta:
        verbose_name = "Disconnected Account"
        verbose_name_plural = "Disconnected Accounts"
        constraints = [
            models.UniqueConstraint(fields=['provider', 'subject'], name='dlux_removed_identity_provider_subject'),
        ]

    def __str__(self):
        return f"{self.provider}:{self.subject}"
