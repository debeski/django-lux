"""Client apps: programs other than the browser that sign in to this site for a user.

The rules are in ``docs/client-apps.md``; the flow is in ``dlux.auth.client_apps``.
Codes and tokens are stored as SHA-256 digests only. ``password_mark`` is a digest of the
account's stored password hash: a sign-in works only while it fits.
"""

import secrets

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


def generate_client_id():
    return secrets.token_urlsafe(18)


class ClientApp(models.Model):
    """An app a superuser lets people sign in to: where it may return, and what it may do at most."""

    ACCESS_READ, ACCESS_WRITE = 'read', 'write'
    ACCESS_CHOICES = ((ACCESS_READ, "Read"), (ACCESS_WRITE, "Read and write"))

    name = models.CharField(max_length=80, unique=True, verbose_name="Name")
    client_id = models.CharField(
        max_length=64, unique=True, editable=False, default=generate_client_id, verbose_name="Client ID")
    redirect_uris = models.JSONField(default=list, verbose_name="Return Addresses")
    access = models.CharField(max_length=8, choices=ACCESS_CHOICES, default=ACCESS_READ, verbose_name="Access")
    permissions = models.ManyToManyField(
        'auth.Permission', blank=True, related_name='+', verbose_name="Permissions")
    token_days = models.PositiveSmallIntegerField(default=90, verbose_name="Sign-in Lasts (Days)")
    is_active = models.BooleanField(default=True, verbose_name="Active")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
        verbose_name="Created By")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")

    class Meta:
        verbose_name = "Client App"
        verbose_name_plural = "Client Apps"
        ordering = ['name']

    def __str__(self):
        return self.name

    def clean(self):
        from ..auth.return_addresses import clean_redirect_uri

        super().clean()
        uris = self.redirect_uris
        if not isinstance(uris, list) or not uris:
            raise ValidationError({'redirect_uris': "At least one return address is needed."})
        try:
            self.redirect_uris = list(dict.fromkeys(clean_redirect_uri(uri) for uri in uris))
        except ValueError as exc:
            raise ValidationError({'redirect_uris': str(exc)}) from exc
        if not self.token_days:
            raise ValidationError({'token_days': "A sign-in lasts at least one day."})


class ClientToken(models.Model):
    """One app signed in as one user. Ending the sign-in deletes the row."""

    app = models.ForeignKey(ClientApp, on_delete=models.CASCADE, related_name='tokens', verbose_name="App")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='dlux_client_tokens', verbose_name="User")
    device_name = models.CharField(max_length=80, blank=True, verbose_name="Device")
    key_prefix = models.CharField(max_length=16, verbose_name="Token Starts With")
    token_hash = models.CharField(max_length=64, unique=True, verbose_name="Token Digest")
    access = models.CharField(
        max_length=8, choices=ClientApp.ACCESS_CHOICES, default=ClientApp.ACCESS_READ, verbose_name="Access")
    password_mark = models.CharField(max_length=64, verbose_name="Password Digest")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Created At")
    expires_at = models.DateTimeField(db_index=True, verbose_name="Expires At")
    last_used_at = models.DateTimeField(blank=True, null=True, verbose_name="Last Used At")

    class Meta:
        verbose_name = "App Sign-in"
        verbose_name_plural = "App Sign-ins"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.key_prefix}…"


class ClientGrant(models.Model):
    """The one-time code between a person's approval and the app's token."""

    app = models.ForeignKey(ClientApp, on_delete=models.CASCADE, related_name='+', verbose_name="App")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+', verbose_name="User")
    code_hash = models.CharField(max_length=64, unique=True, verbose_name="Code Digest")
    code_challenge = models.CharField(max_length=43, verbose_name="Code Challenge")
    redirect_uri = models.CharField(max_length=500, verbose_name="Return Address")
    access = models.CharField(max_length=8, choices=ClientApp.ACCESS_CHOICES, verbose_name="Access")
    password_mark = models.CharField(max_length=64, verbose_name="Password Digest")
    expires_at = models.DateTimeField(db_index=True, verbose_name="Expires At")
    used_at = models.DateTimeField(blank=True, null=True, verbose_name="Used At")
    # Kept while a second use of the code can still arrive: that ends the token it bought.
    token = models.ForeignKey(
        ClientToken, on_delete=models.SET_NULL, null=True, blank=True, related_name='+', verbose_name="Token")

    class Meta:
        verbose_name = "App Sign-in Code"
        verbose_name_plural = "App Sign-in Codes"
