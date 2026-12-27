"""Email configuration cleaning.

Mixed into SystemSettingsForm; see dlux/forms/system_settings.py.
"""

from email.utils import getaddresses

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.crypto import constant_time_compare
from django.utils.html import format_html, format_html_join

from ...system.constants import (
    EMAIL_CONFIG_RESULT_FIELDS,
    SETUP_STEP_IDENTITY,
    SETUP_STEP_LANGUAGES,
    SETUP_STEP_SECURITY,
    SETUP_STEP_EMAIL,
    SETUP_STEP_LOGIN,
    SETUP_STEP_SIDEBAR,
    SETUP_STEP_NAVBAR,
    SETUP_STEP_TITLEBAR,
    SETUP_STEP_NOTIFICATIONS,
    SETUP_STEP_APPEARANCE,
    SETUP_STEP_LAYOUT,
    SETUP_STEP_LOGGING,
    SETUP_STEP_PROFILE,
    SETUP_STEP_BACKUPS,
    SETUP_STEP_COUNT,
    DEFAULT_HOME_URL,
    DEFAULT_NAVBAR_MODE,
    DEFAULT_SIDEBAR_COLLAPSE_MODE,
    DEFAULT_SIDEBAR_TOGGLE_ICON,
    DEFAULT_SIDEBAR_DENSITY,
    DEFAULT_FORM_DENSITY,
    DEFAULT_MODAL_SIZE,
    DEFAULT_TABLE_DENSITY,
    FORM_DENSITY_CHOICES,
    FORM_DENSITY_VALUES,
    LAYOUT_FOOTER_TEXT_MAX_LENGTH,
    MODAL_SIZE_CHOICES,
    MODAL_SIZE_VALUES,
    OPTIONS_STYLE_CHOICES,
    OPTIONS_STYLE_VALUES,
    DEFAULT_OPTIONS_STYLE,
    THEME_PICKER_LOCATION_CHOICES,
    THEME_PICKER_LOCATION_VALUES,
    THEME_PICKER_LOCATION_TITLEBAR,
    DEFAULT_THEME_PICKER_LOCATION,
    ROW_ACTIONS_STYLE_CHOICES,
    ROW_ACTIONS_STYLE_VALUES,
    DEFAULT_ROW_ACTIONS_STYLE,
    PUBLIC_ROOT_META_DESCRIPTION_MAX_LENGTH,
    PUBLIC_ROOT_TITLE_MAX_LENGTH,
    REGISTRATION_ACTIVATION_CHOICES,
    REGISTRATION_ACTIVATION_VALUES,
    NAVBAR_MODE_CHOICES,
    NAVBAR_MODE_VALUES,
    SIDEBAR_COLLAPSE_MODE_CHOICES,
    SIDEBAR_TOGGLE_DIRECTIONAL_ICONS,
    SIDEBAR_TOGGLE_ICON_MAX_LENGTH,
    SIDEBAR_COLLAPSE_MODE_VALUES,
    SIDEBAR_DENSITY_CHOICES,
    SIDEBAR_DENSITY_VALUES,
    TABLE_DENSITY_CHOICES,
    TABLE_DENSITY_VALUES,
    TITLEBAR_ALIGN_CHOICES,
    TITLEBAR_ALIGN_VALUES,
    TITLEBAR_HEIGHT_CHOICES,
    TITLEBAR_HEIGHT_VALUES,
    TITLEBAR_HOME_SHAPE_CHOICES,
    TITLEBAR_HOME_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_CHOICES,
    TITLEBAR_LOGO_TREATMENT_SHAPE_CHOICES,
    TITLEBAR_LOGO_TREATMENT_SHAPE_VALUES,
    TITLEBAR_LOGO_TREATMENT_VALUES,
    TITLEBAR_SIZE_CHOICES,
    TITLEBAR_SIZE_VALUES,
    TITLEBAR_SURFACE_CHOICES,
    TITLEBAR_SURFACE_VALUES,
    TITLEBAR_GLOBAL_SEARCH_CHOICES,
    TITLEBAR_GLOBAL_SEARCH_VALUES,
    TITLEBAR_ACTIONS_ORDER,
    TITLEBAR_USER_HUB_STYLE_ACTIONS,
    TITLEBAR_USER_HUB_STYLE_CHOICES,
    TITLEBAR_USER_HUB_STYLE_DROPDOWN,
    TITLEBAR_USER_HUB_STYLE_VALUES,
)
from ...utils import (
    CLIENT_IP_MODE_AUTO,
    CLIENT_IP_MODE_CLOUDFLARE,
    CLIENT_IP_MODE_CUSTOM,
    CLIENT_IP_MODE_REMOTE_ADDR,
    CLIENT_IP_MODE_X_FORWARDED_FOR,
    CLIENT_IP_MODE_X_REAL_IP,
    default_client_ip_config,
    default_auth_config,
    default_backup_config,
    default_log_config,
    default_profile_config,
    default_login_config,
    default_navbar_config,
    default_notification_config,
    default_titlebar_config,
    default_email_config,
    decrypt_email_secret,
    encrypt_email_secret,
    apply_system_settings_import,
    get_email_service_status,
    email_features_unlocked,
    email_switch_on,
    get_system_config,
    has_section_models,
    normalize_system_settings_import_payload,
    normalize_email_config,
    normalize_client_ip_config,
    normalize_language_catalog,
    normalize_auth_config,
    normalize_backup_config,
    normalize_log_config,
    normalize_profile_config,
    normalize_login_config,
    normalize_notification_config,
    normalize_sidebar_behavior,
    normalize_sidebar_toggle_icon,
    normalize_system_names,
    normalize_titlebar_actions_order,
    normalize_titlebar_config,
    normalize_allowed_fonts,
    seed_navbar_config_from_sidebar,
)

EMAIL_CONNECTION_FIELDS = (
    'email_config_transport',
    'email_config_secret_storage',
    'email_config_host',
    'email_config_port',
    'email_config_use_tls',
    'email_config_use_ssl',
    'email_config_tls_verify',
    'email_config_tls_verify_shown',
    'email_config_username',
    'email_config_password',
    'email_config_default_from_email',
    'email_config_provider_preset',
    'email_config_failure_recipients',
)


# Provider-server fields. With environment storage the provider comes from the
# environment, so these keep their stored values: switching back to the
# encrypted-database route then restores them instead of starting blank.
EMAIL_PROVIDER_KEYS = (
    'provider_preset', 'host', 'port', 'use_tls', 'use_ssl', 'tls_verify', 'username', 'encrypted_password',
)


def pack_email_config(values, existing):
    """``email_config`` from the Email step's cleaned field values.

    ``values`` holds the ``email_config_*`` field values; ``existing`` is the stored,
    normalized config. Verification carries over and normalize_email_config
    revokes it when a fingerprinted field changed.
    """
    existing = existing if isinstance(existing, dict) else {}
    payload = {
        'transport': values.get('email_config_transport') or existing.get('transport', 'direct'),
        'secret_storage': values.get('email_config_secret_storage') or existing.get('secret_storage', 'env'),
        'default_from_email': values.get('email_config_default_from_email') or '',
        'failure_notification_recipients': values.get('email_config_failure_recipients') or '',
        'enabled': bool(values.get('email_config_enabled', False)),
        'switched_off': existing.get('switched_off', False),
        'timeout': values.get('email_config_timeout') or 0,
        **{key: existing.get(key, '') for key in EMAIL_CONFIG_RESULT_FIELDS},
    }
    # Normalize once to resolve the canonical transport/secret_storage, attach the
    # secret to the *payload*, then normalize again. The verification fingerprint is
    # computed inside normalize over encrypted_password, so a secret attached after
    # normalizing would fingerprint an empty password and revoke verification on the
    # very next read.
    probe = normalize_email_config(payload)
    if probe['secret_storage'] == 'env':
        payload.update({key: existing.get(key) for key in EMAIL_PROVIDER_KEYS if key in existing})
    else:
        payload.update({
            'provider_preset': values.get('email_config_provider_preset') or existing.get('provider_preset', 'custom'),
            'host': values.get('email_config_host') or '',
            'port': values.get('email_config_port') or 587,
            'use_tls': values.get('email_config_use_tls'),
            'use_ssl': values.get('email_config_use_ssl'),
            'username': values.get('email_config_username') or '',
            # The switch is the relay's; direct sends keep Django's verification.
            # Fail closed: without the marker posted beside it, an absent checkbox
            # is a POST that never showed the switch, not a choice to turn it off.
            'tls_verify': (
                bool(values.get('email_config_tls_verify'))
                if probe['transport'] == 'relay' and values.get('email_config_tls_verify_shown')
                else existing.get('tls_verify', True)
            ),
        })
        raw_password = values.get('email_config_password') or ''
        stored_password = existing.get('encrypted_password', '')
        if raw_password:
            # Encrypting the same password again gives another ciphertext, which
            # reads as a changed connection and revokes a passed test. The box
            # still holds the password when Apply, test and Save follow each other.
            payload['encrypted_password'] = (
                stored_password
                if constant_time_compare(decrypt_email_secret(stored_password), raw_password)
                else encrypt_email_secret(raw_password)
            )
        elif existing.get('transport') == probe['transport']:
            payload['encrypted_password'] = stored_password
    config = normalize_email_config(payload)
    config['password_configured'] = bool(config.get('encrypted_password'))
    return config


def settle_email_switch(config, existing, *, shown):
    """Store whether an administrator turned email off, as opposed to never having touched the switch.

    ``shown`` says that the switch was on the submitted form. It shows on for a server
    that sends without it, so off means "stop" only where it stood on before.
    """
    off = config.get('switched_off') or (shown and email_switch_on(existing))
    return normalize_email_config({**config, 'switched_off': bool(off) and not config.get('enabled')})


def people_with_emailed_codes_only():
    """``(people whose second step is an emailed code and nothing else, those of them without backup codes)``."""
    Profile = apps.get_model('dlux', 'Profile')
    rows = Profile.all_objects.filter(
        user__is_active=True, is_email_2fa_enabled=True, is_totp_2fa_enabled=False,
    ).values_list('backup_codes', flat=True)
    codes = list(rows)
    return len(codes), sum(1 for stored in codes if not stored)


class EmailCleanMixin:
    def clean_email_config_default_from_email(self):
        """Accept one RFC mailbox, including the display-name form Django sends."""
        value = (self.cleaned_data.get('email_config_default_from_email') or '').strip()
        if not value:
            return ''
        from ...translations import get_strings

        message = get_strings().get(
            'form_sys_email_invalid_sender',
            'Enter one valid sender email address.',
        )
        if any(char in value for char in '\r\n'):
            raise ValidationError(message, code='invalid')
        try:
            addresses = getaddresses([value])
        except ValueError:
            raise ValidationError(message, code='invalid') from None
        if len(addresses) != 1 or not addresses[0][1]:
            raise ValidationError(message, code='invalid')
        try:
            validate_email(addresses[0][1])
        except ValidationError as exc:
            raise ValidationError(message, code='invalid') from exc
        return value

    def clean_email_config(self):
        existing = normalize_email_config(getattr(self.instance, 'email_config', {}))

        # The connection fields are disabled while the step's master toggle is
        # off, so they are absent from POST and every `cleaned_data.get(...) or
        # ''` below reads empty. Rebuilding from them wiped the stored SMTP host,
        # username and sender. Keep the stored connection and apply only the
        # controls that are still live.
        if not any(name in self.data for name in EMAIL_CONNECTION_FIELDS):
            preserved = dict(existing)
            preserved['enabled'] = self._email_scalar('email_config_enabled', 'enabled', False)
            preserved['timeout'] = self._email_scalar('email_config_timeout', 'timeout', 0) or 0
            return normalize_email_config(preserved)

        values = dict(self.cleaned_data)
        values['email_config_enabled'] = self._email_scalar('email_config_enabled', 'enabled', False)
        values['email_config_timeout'] = self._email_scalar('email_config_timeout', 'timeout', 0) or 0
        return pack_email_config(values, existing)

    def clean_email_config_enabled(self):
        # email_config_enabled lives inside the email_config dict rather than as a
        # flat model attribute, so _clean_preserved_toggle cannot read it back.
        if (
            self.is_bound and self.mode != 'setup' and self.single_step_mode
            and self.single_step_index != SETUP_STEP_EMAIL
        ):
            stored = getattr(self.instance, 'email_config', None)
            return bool(stored.get('enabled', False)) if isinstance(stored, dict) else False
        return bool(self.cleaned_data.get('email_config_enabled', False))

    def clean_email_config_timeout(self):
        if (
            self.is_bound and self.mode != 'setup' and self.single_step_mode
            and self.single_step_index != SETUP_STEP_EMAIL
        ):
            stored = getattr(self.instance, 'email_config', None)
            return (stored or {}).get('timeout', 0) if isinstance(stored, dict) else 0
        return self.cleaned_data.get('email_config_timeout') or 0

    def _email_scalar(self, form_name, key, default):
        """Value for one email scalar, whichever cleaner order Django picks.

        ``email_config`` is a model field, so its position in ``self.fields`` comes
        from ``Meta.fields`` — ahead of the declared-only ``email_config_*`` scalars.
        clean_email_config() therefore packs the group *before* those scalars have
        been cleaned, and reading them out of ``cleaned_data`` silently yielded the
        empty default: a save of any other settings step reset timeout and enabled.
        Fall back to the stored value whenever the scalar has not been cleaned yet.
        """
        if form_name in self.cleaned_data:
            return self.cleaned_data[form_name]
        stored = getattr(self.instance, 'email_config', None)
        return stored.get(key, default) if isinstance(stored, dict) else default

    def _refuse_own_lockout_by_email(self):
        """Nobody may switch off the mail that brings their own sign-in code when nothing else lets them in."""
        user = self._user or getattr(self.request, 'user', None)
        profile = getattr(user, 'profile', None)
        if (profile is not None and profile.is_email_2fa_enabled and not profile.is_totp_2fa_enabled
                and not profile.backup_codes):
            from ...translations import get_strings

            self.add_error('email_config_enabled', get_strings().get('email_off_own_lockout'))

    def email_off_notice_html(self, s):
        """What stops while email is off, under the switch: the features that are on, and who is left without a code."""
        from ..builders import _boolean_field_checked

        on = [
            str(self.fields[name].label)
            for name in ('email_2fa', 'forgot_password_enabled', 'public_registration_enabled', 'notification_email_enabled')
            if name in self.fields and _boolean_field_checked(self, name)
        ]
        lines = [s.get('email_off_notice')]
        if on:
            lines.append(s.get('email_off_features').format(features=s.get('list_separator', ', ').join(on)))
        if self.mode != 'setup' and self.single_step_index in (None, SETUP_STEP_EMAIL):
            only_email, locked_out = people_with_emailed_codes_only()
            if only_email:
                lines.append(s.get('email_off_people').format(count=only_email, locked=locked_out))
        return format_html(
            "<div class='dlux-settings-block alert alert-warning small{}' role='status' data-email-off-notice>{}</div>",
            ' d-none' if _boolean_field_checked(self, 'email_config_enabled') else '',
            format_html_join('', "<div>{}</div>", ((line,) for line in lines if line)),
        )

    def clean_email_2fa(self):
        return self._auth_toggle_clean('email_2fa', False)
