"""The Email Service step. ``email_config`` is written here and by the result of a test message."""

import os
from email.utils import getaddresses

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.utils.html import conditional_escape, format_html, format_html_join

from ...system.constants import EMAIL_CONFIG_RESULT_FIELDS
from ...system.normalizers import normalize_email_config
from ...utils import decrypt_email_secret, email_switch_on, encrypt_email_secret
from ...utils.markup import FinishedHTML
from ..builders import (
    _boolean_field_checked,
    build_email_effective_panel,
    build_email_relay_certificate_warning,
    build_email_test_control,
    build_email_toggle_field,
    build_settings_toggle_field,
)
from .base import Prerendered, SettingsStep

# Greyed out while mail is off, so none of them is posted then.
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

# The server of the mail provider. With environment storage it comes from the environment, and
# these keep their stored values: switching back restores them instead of starting blank.
EMAIL_PROVIDER_KEYS = (
    'provider_preset', 'host', 'port', 'use_tls', 'use_ssl', 'tls_verify', 'username', 'encrypted_password',
)


def pack_email_config(values, existing):
    """``email_config`` from the step's ``email_config_*`` values and the stored, normalized ``existing``.

    The result of the last test message carries over; ``normalize_email_config`` drops it when
    the connection it went over changed.
    """
    existing = existing if isinstance(existing, dict) else {}
    # The fingerprint of a tested connection covers the secret, so it has to be there when the
    # whole is normalized.
    payload = {
        'transport': values.get('email_config_transport') or existing.get('transport', 'direct'),
        'secret_storage': values.get('email_config_secret_storage') or existing.get('secret_storage', 'env'),
        'default_from_email': values.get('email_config_default_from_email') or '',
        'failure_notification_recipients': values.get('email_config_failure_recipients') or '',
        'enabled': bool(values.get('email_config_enabled', False)),
        'switched_off': existing.get('switched_off', False),
        'timeout': values.get('email_config_timeout') or 0,
        **{key: existing[key] for key in (*EMAIL_PROVIDER_KEYS, *EMAIL_CONFIG_RESULT_FIELDS) if key in existing},
    }
    route = normalize_email_config(payload)
    if route['secret_storage'] != 'env':
        payload.update({
            'provider_preset': values.get('email_config_provider_preset') or existing.get('provider_preset', 'custom'),
            'host': values.get('email_config_host') or '',
            'port': values.get('email_config_port') or 587,
            'use_tls': values.get('email_config_use_tls'),
            'use_ssl': values.get('email_config_use_ssl'),
            'username': values.get('email_config_username') or '',
        })
        # The switch is the relay's; direct sends keep Django's verification. A POST without the
        # marker beside it never showed the switch, so an absent box is no choice to turn it off.
        if route['transport'] == 'relay' and values.get('email_config_tls_verify_shown'):
            payload['tls_verify'] = bool(values.get('email_config_tls_verify'))
        typed, stored = values.get('email_config_password') or '', existing.get('encrypted_password', '')
        # The same password again is no change, though encrypting it gives another text. The box
        # still holds it when Apply, test and Save follow each other.
        if typed and not constant_time_compare(decrypt_email_secret(stored), typed):
            payload['encrypted_password'] = encrypt_email_secret(typed)
    return normalize_email_config(payload)


def settle_email_switch(config, existing, *, shown):
    """Store whether an administrator turned email off, as opposed to never having touched the switch.

    ``shown`` says that the switch was on the submitted form. It shows on for a server
    that sends without it, so off means "stop" only where it stood on before.
    """
    off = config.get('switched_off') or (shown and email_switch_on(existing))
    return normalize_email_config({**config, 'switched_off': bool(off) and not config.get('enabled')})


def people_with_emailed_codes_only():
    """``(people whose second step is an emailed code and nothing else, those of them without backup codes)``."""
    codes = list(apps.get_model('dlux', 'Profile').all_objects.filter(
        user__is_active=True, is_email_2fa_enabled=True, is_totp_2fa_enabled=False,
    ).values_list('backup_codes', flat=True))
    return len(codes), sum(1 for stored in codes if not stored)


class EmailStep(SettingsStep):
    slug = 'email'
    title = 'Email'


    email_config_transport = forms.ChoiceField(required=False)
    email_config_secret_storage = forms.ChoiceField(required=False)
    email_config_provider_preset = forms.ChoiceField(required=False)
    email_config_host = forms.CharField(
        required=False, max_length=255, widget=forms.TextInput(attrs={'class': 'form-control glass-input'}))
    email_config_port = forms.IntegerField(
        required=False, min_value=1, max_value=65535, widget=forms.NumberInput(attrs={'class': 'form-control glass-input'}))
    email_config_use_tls = forms.BooleanField(required=False, initial=True)
    email_config_use_ssl = forms.BooleanField(required=False, initial=False)
    email_config_tls_verify = forms.BooleanField(required=False, initial=True)
    # Posted beside the switch: an unticked checkbox posts nothing, so only a POST
    # that carries this marker may turn certificate checks off.
    email_config_tls_verify_shown = forms.BooleanField(required=False, widget=forms.HiddenInput)
    email_config_username = forms.CharField(
        required=False, max_length=255, widget=forms.TextInput(attrs={'class': 'form-control glass-input'}))
    # new-password: a browser must not fill in the administrator's own password.
    # It is the mail provider's password, so the account password rules do not apply.
    email_config_password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False, attrs={
        'autocomplete': 'new-password', 'data-dlux-password-rules': 'off', 'class': 'form-control glass-input'}))
    # A sender may be "Name <address>": in a right-to-left form its brackets need the text's own direction.
    email_config_default_from_email = forms.CharField(required=False, max_length=320, widget=forms.TextInput(attrs={
        'inputmode': 'email', 'dir': 'auto', 'class': 'form-control glass-input'}))
    email_config_failure_recipients = forms.CharField(required=False, widget=forms.Textarea(attrs={
        'rows': 2, 'class': 'form-control glass-input'}))
    email_config_enabled = forms.BooleanField(required=False, initial=False)
    # Beside the switch for the same reason: only a POST that carries it may stop the mail.
    email_config_enabled_shown = forms.BooleanField(required=False, widget=forms.HiddenInput)
    email_config_timeout = forms.IntegerField(
        required=False, min_value=0, max_value=300, widget=forms.NumberInput(attrs={'class': 'form-control glass-input'}))

    def read(self, row):
        mail = normalize_email_config(row.email_config or self.context.config.get('email_config', {}))
        return {
            **{f'email_config_{key}': mail[key] for key in (
                'transport', 'secret_storage', 'provider_preset', 'host', 'port', 'use_tls', 'use_ssl', 'tls_verify',
                'username', 'default_from_email')},
            'email_config_enabled': email_switch_on(mail),
            'email_config_failure_recipients': '\n'.join(mail['failure_notification_recipients']),
            'email_config_timeout': mail['timeout'] or None,
        }

    def set_up(self):
        text = self.text
        self.name_field('email_config_transport', text('form_sys_email_transport', 'Delivery path'))
        self.offer(
            'email_config_transport',
            ('relay', 'bi-hdd-network', text('email_transport_relay', 'Internal SMTP relay'),
             text('email_transport_relay_desc',
                  'Web and the task worker hand mail to the internal relay service, which connects to your provider.')),
            ('direct', 'bi-send', text('email_transport_direct', 'Direct SMTP'),
             text('email_transport_direct_desc', 'The web service opens the provider SMTP connection itself.')),
        )
        self.name_field('email_config_secret_storage', text('form_sys_email_secret_storage', 'Provider settings'))
        self.offer(
            'email_config_secret_storage',
            ('encrypted_db', 'bi-shield-lock', text('email_secret_storage_encrypted_db', 'Entered here'),
             text('email_secret_storage_encrypted_db_desc',
                  'Enter the provider server here; the password is stored encrypted in the database.')),
            ('env', 'bi-file-earmark-lock', text('email_secret_storage_env', 'Environment (.secrets/.env)'),
             text('email_secret_storage_env_desc',
                  'Use the provider settings in the deployment environment (.secrets/.env). Nothing is entered here.')),
        )
        self.name_field('email_config_host', text('form_sys_email_host', 'Provider SMTP host'))
        self.name_field('email_config_port', text('form_sys_email_port', 'Provider SMTP port'))
        self.name_field('email_config_use_tls', text('form_sys_email_use_tls', 'Provider STARTTLS'))
        self.name_field('email_config_use_ssl', text('form_sys_email_use_ssl', 'Provider SSL'))
        self.name_field(
            'email_config_tls_verify', text('form_sys_email_tls_verify', "Verify the provider's certificate"),
            text('help_sys_email_tls_verify',
                 'The relay signs in only to a server whose certificate a trusted CA signed for this host. For a '
                 "private CA, set SMTP_RELAY_CA_FILE in the relay's environment instead of turning this off."))
        self.name_field('email_config_username', text('form_sys_email_username', 'Provider SMTP username'))
        self.name_field('email_config_password', text('form_sys_email_password', 'Provider SMTP password'))
        self.name_field(
            'email_config_default_from_email', text('form_sys_email_default_from', 'Default from email'),
            text('help_sys_email_default_from',
                 'The sender address of Dlux mail. Leave blank to use DEFAULT_FROM_EMAIL.'))
        self.name_field(
            'email_config_provider_preset', text('form_sys_email_provider_preset', 'Provider preset'),
            text('help_sys_email_provider_preset',
                 'Prefills SMTP host/port/encryption for common providers. Choose Custom to enter values manually.'))
        self.offer(
            'email_config_provider_preset',
            ('custom', 'bi-sliders', text('email_provider_preset_custom', 'Custom / manual'),
             text('email_provider_preset_custom_desc', 'Enter the host, port and encryption yourself.')),
            ('gmail', 'bi-google', text('email_provider_preset_gmail', 'Gmail'), 'smtp.gmail.com:587'),
            ('outlook', 'bi-microsoft', text('email_provider_preset_outlook', 'Outlook / Office 365'), 'smtp.office365.com:587'),
            ('ses', 'bi-amazon', text('email_provider_preset_ses', 'Amazon SES'), 'email-smtp.us-east-1.amazonaws.com:587'),
            ('mailgun', 'bi-envelope-paper', text('email_provider_preset_mailgun', 'Mailgun'), 'smtp.mailgun.org:587'),
            attrs={'data-email-provider-preset': ''},
        )
        self.name_field(
            'email_config_failure_recipients', text('form_sys_email_failure_recipients', 'Failure alert recipients'),
            text('help_sys_email_failure_recipients',
                 'Comma or newline separated emails warned in-app when transactional mail fails to send. Requires '
                 'notifications enabled.'))
        self.name_field(
            'email_config_timeout', text('form_sys_email_timeout', 'SMTP timeout (seconds)'),
            text('help_sys_email_timeout',
                 'How long to wait for the mail server. Leave blank for the default. Raise it if your server accepts '
                 'the connection quickly but is slow to accept the message.'))
        self.name_field(
            'email_config_enabled', text('form_sys_email_config_enabled', 'Enable email delivery'),
            text('help_sys_email_config_enabled',
                 'Turn on to configure SMTP. Features that send mail stay locked until a test email succeeds.'))
        sender = getattr(settings, 'DEFAULT_FROM_EMAIL', '') or os.getenv('DEFAULT_FROM_EMAIL', '')
        if sender:
            self.fields['email_config_default_from_email'].widget.attrs['placeholder'] = sender
        if self._password_is_stored():
            # The field is always blank; say that a password is there, so blank does not read as lost.
            self.fields['email_config_password'].help_text = text(
                'help_sys_email_password_saved',
                'A password is saved. Leave blank to keep it, or type a new one to replace it.')
        self._look_for_the_relay()

    def _password_is_stored(self):
        return bool(normalize_email_config(self.instance.email_config)['encrypted_password'])

    def _look_for_the_relay(self):
        """Offer the internal relay only while it answers.

        The stored transport says what was chosen, not whether the relay runs. It listens before
        it is configured, so it can be asked. The value in force is never locked: a relay that is
        merely down must not reset the choice, and a locked radio posts nothing.
        """
        from ...utils import internal_smtp_relay_greeting
        from ...utils.mail import DLUX_SMTP_RELAY_GREETING_MAX_AGE

        # Kept for the certificate rows: the greeting says whether the relay checks certificates.
        self._relay_greeting = internal_smtp_relay_greeting(max_age=DLUX_SMTP_RELAY_GREETING_MAX_AGE)
        if self._relay_greeting is not None:
            return
        field = self.fields['email_config_transport']
        reason = self.text(
            'help_sys_email_transport_relay_missing',
            'The internal SMTP relay is not running, so this deployment cannot use it.')
        if self.initial['email_config_transport'] != 'relay':
            field.widget.disabled_values = {'relay'}
        field.widget.option_meta['relay']['description'] = reason
        field.help_text = reason

    def _relay_skips_certificate_check(self):
        """True when the running relay greets without the certificate check (an older DjangoLux)."""
        from ...smtp_session import relay_checks_certificates

        return self._relay_greeting is not None and not relay_checks_certificates(self._relay_greeting)

    def draw(self):
        text, initial, strings = self.text, self.initial, self.context.strings
        on = initial['email_config_enabled']
        typed_here = initial['email_config_secret_storage'] == 'encrypted_db'
        status = str(self.context.mail_status.get('reason') or 'unknown')
        status = conditional_escape(text(f'email_status_{status}', status.replace('_', ' ')))
        return [
            self._heading(text('email_delivery_settings_title', 'Email Delivery')),
            FinishedHTML(f"<p class='small text-muted mb-3'>{text('email_step_intro')}</p>"),
            Row(build_settings_toggle_field(self, 'email_config_enabled', css_class='col-lg-12'), css_class='g-3 mb-3'),
            FinishedHTML(f"<input type='hidden' name='{self.add_prefix('email_config_enabled_shown')}' value='1'>"),
            Prerendered(self._off_notice),
            FinishedHTML(
                f"<div class='dlux-dependent-settings dlux-email-config-section{'' if on else ' is-disabled'}' "
                f"aria-disabled='{'false' if on else 'true'}' data-email-config-section>"
                "<p class='small text-muted mb-3'>" + text(
                    'email_delivery_settings_desc',
                    'Choose the delivery path first. Internal SMTP relay is the route for projects created with '
                    'python -m dlux startproject: web and the task worker have no internet access, and the relay '
                    'service connects to your provider. Then choose where the provider settings come from: entered '
                    'here, or the deployment environment.') + '</p>'),
            Row(
                Div(Field('email_config_transport'), css_class='col-12 col-lg-6'),
                Div(Field('email_config_secret_storage'), css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            FinishedHTML(
                f"<div class='dlux-email-provider-fields{'' if typed_here else ' d-none'}' data-email-provider-fields>"),
            Row(Div(Field('email_config_provider_preset'), css_class='col-12'), css_class='g-3 mb-3'),
            self._heading(text('email_connection_settings_title', 'Provider Server')),
            Row(
                build_email_toggle_field(self, 'email_config_use_tls', css_class='col-12 col-lg-6'),
                build_email_toggle_field(self, 'email_config_use_ssl', css_class='col-12 col-lg-6'),
                Div(
                    build_email_toggle_field(self, 'email_config_tls_verify', fill='flex-grow-1'),
                    FinishedHTML(
                        "<input type='hidden' value='1' "
                        f"name='{self.add_prefix('email_config_tls_verify_shown')}'>"),
                    Prerendered(self._relay_certificate_warning),
                    css_class='col-12 dlux-email-tls-verify-column' + (
                        '' if initial['email_config_transport'] == 'relay' else ' d-none'),
                ),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('email_config_host'), css_class='col-12 col-lg-6'),
                Div(Field('email_config_port'), css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('email_config_username'), css_class='col-12 col-lg-6'),
                Div(Field('email_config_password'), css_class='col-12 col-lg-6 dlux-email-config-password-field'),
                css_class='g-3 mb-3',
            ),
            FinishedHTML('</div>'),
            Prerendered(self._environment_panels),
            Row(Div(Field('email_config_timeout'), css_class='col-12 col-lg-6'), css_class='g-3 mb-3'),
            self._heading(text('email_sender_settings_title', 'Sender & Alerts')),
            Row(
                Div(Field('email_config_default_from_email'), css_class='col-12 col-lg-6'),
                Div(Field('email_config_failure_recipients'), css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            FinishedHTML(
                "<div class='dlux-settings-block'>"
                "<div class='d-flex flex-wrap align-items-center justify-content-between gap-2'>"
                "<span class='dlux-email-status small text-muted'>"
                f"<i class='bi bi-info-circle me-1'></i>{text('email_service_status_label', 'Email service')}: "
                f"<span data-email-service-reason>{status}</span></span>"
                "<button type='button' class='btn btn-outline-secondary dlux-email-apply-btn ms-auto' "
                "data-email-apply "
                f"data-email-apply-url='{reverse('email_config_apply')}'>"
                "<span class='spinner-border spinner-border-sm me-2 d-none' role='status' "
                "aria-hidden='true' data-email-apply-spinner></span>"
                f"{text('email_apply_button', 'Apply email settings')}</button>"
                "</div>"
                "<div class='small' data-email-apply-result aria-live='polite'></div>"
                "</div>"),
            build_email_test_control(
                self, reverse('email_send_test'), text('email_send_test_button', 'Send test email'), strings=strings),
            FinishedHTML('</div>'),
        ]

    def _off_notice(self):
        """What stops while email is off, under the switch: the features that are on, and who is left without a code."""
        text, row = self.text, self.instance
        auth, registration = row.auth_config or {}, row.registration_config or {}
        on = [str(label) for name, label, stored in (
            ('email_2fa', text('form_sys_email_2fa', 'Enable Email 2FA'), auth.get('email_2fa')),
            ('forgot_password_enabled', text('form_sys_forgot_password', 'Enable "Forgot password?"'),
             auth.get('forgot_password_enabled')),
            ('public_registration_enabled', text('form_sys_public_registration', 'Enable Public Registration'),
             registration.get('public_registration_enabled')),
            ('notification_email_enabled', text('form_sys_notification_email_enabled', 'Enable notification email channel'),
             ((row.notification_config or {}).get('email') or {}).get('enabled')),
        ) if (_boolean_field_checked(self, name) if name in self.fields else stored)]
        lines = [text('email_off_notice')]
        if on:
            lines.append(text('email_off_features').format(features=text('list_separator', ', ').join(on)))
        if self.mode != 'setup':
            only_email, locked_out = people_with_emailed_codes_only()
            if only_email:
                lines.append(text('email_off_people').format(count=only_email, locked=locked_out))
        return format_html(
            "<div class='dlux-settings-block alert alert-warning small{}' role='status' data-email-off-notice>{}</div>",
            ' d-none' if _boolean_field_checked(self, 'email_config_enabled') else '',
            format_html_join('', '<div>{}</div>', ((line,) for line in lines if line)),
        )

    def _relay_certificate_warning(self):
        if not self._relay_skips_certificate_check():
            return ''
        return (
            "<div class='alert alert-warning small mt-2 mb-0' role='status' data-email-relay-outdated>"
            f"{build_email_relay_certificate_warning(self.context.strings)}</div>"
        )

    def _environment_panels(self):
        """What a send would use with the settings of the environment, for both transports; the script
        shows the one that is chosen."""
        from ...utils import effective_email_settings

        chosen = self.initial['email_config_transport'], self.initial['email_config_secret_storage']
        panels = ''
        for transport in ('relay', 'direct'):
            panel = build_email_effective_panel(
                effective_email_settings({'transport': transport, 'secret_storage': 'env'}), self.context.strings,
                panel=transport, relay_checks_certificates=not self._relay_skips_certificate_check())
            if chosen != (transport, 'env'):
                panel = panel.replace("class='dlux-email-effective ", "class='dlux-email-effective d-none ", 1)
            panels += panel
        return panels

    def step_data(self):
        registration, codes = (self.instance.registration_config or {}), (self.instance.auth_config or {})
        return {
            'reads': {
                'public_registration_enabled': registration.get('public_registration_enabled'),
                'email_2fa': codes.get('email_2fa'),
            },
            'data_dlux_mail_password_stored': 'true' if self._password_is_stored() else 'false',
        }

    def clean_email_config_default_from_email(self):
        """Accept one RFC mailbox, including the display-name form Django sends."""
        value = (self.cleaned_data.get('email_config_default_from_email') or '').strip()
        if not value:
            return ''
        refused = ValidationError(
            self.text('form_sys_email_invalid_sender', 'Enter one valid sender email address.'), code='invalid')
        try:
            addresses = getaddresses([value])
        except ValueError:
            raise refused from None
        if any(char in value for char in '\r\n') or len(addresses) != 1 or not addresses[0][1]:
            raise refused
        try:
            validate_email(addresses[0][1])
        except ValidationError as error:
            raise refused from error
        return value

    def check(self, cleaned):
        """Nobody may switch off the mail that brings their own sign-in code when nothing else lets them in."""
        existing = normalize_email_config(self.instance.email_config)
        if (cleaned.get('email_config_enabled') or existing['switched_off'] or not email_switch_on(existing)
                or not cleaned.get('email_config_enabled_shown')):
            return
        profile = getattr(self._user or getattr(self.request, 'user', None), 'profile', None)
        if (profile is not None and profile.is_email_2fa_enabled and not profile.is_totp_2fa_enabled
                and not profile.backup_codes):
            self.add_error('email_config_enabled', self.text('email_off_own_lockout'))

    def pack(self, cleaned):
        existing = normalize_email_config(self.instance.email_config)
        if any(self.add_prefix(name) in self.data for name in EMAIL_CONNECTION_FIELDS):
            config = pack_email_config(cleaned, existing)
        else:
            # With mail switched off only the two controls beside the connection are live.
            config = normalize_email_config({
                **existing,
                'enabled': bool(cleaned.get('email_config_enabled')),
                'timeout': cleaned.get('email_config_timeout') or 0,
            })
        return {'email_config': settle_email_switch(
            config, existing, shown=bool(cleaned.get('email_config_enabled_shown')))}
