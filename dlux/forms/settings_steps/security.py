"""The Access & Security step: signing in, sign-up, the visitor's address, and the policies people agree to.

The Google and Apple controls are in ``dlux.forms.signin``.
"""

from types import SimpleNamespace

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.core.exceptions import ValidationError

from ...system.constants import (
    REGISTRATION_ACTIVATION_CHOICES,
    REGISTRATION_METHOD_CHOICES,
)
from ...system.normalizers import (
    POLICY_TEXT_MAX_LENGTH,
    _normalize_client_ip_header_name,
    is_web_address,
    normalize_auth_config,
    normalize_client_ip_config,
    normalize_policy_text,
    normalize_registration_config,
)
from ...system.settings_rules import NEEDS_MAIL
from ...utils import CLIENT_IP_MODE_CUSTOM, CLIENT_IP_MODE_X_FORWARDED_FOR, email_flow_ready
from ...utils.markup import FinishedHTML
from ..builders import build_settings_toggle_field
from ..signin import (
    SigninFields,
    apply_signin,
    clean_signin,
    configure_signin_fields,
    read_signin,
    signin_settings_layout,
)
from .base import SettingsStep


class SecurityStep(SigninFields, SettingsStep):
    slug = 'security'
    title = 'Access & Security'

    email_2fa = forms.BooleanField(required=False, initial=False)
    forgot_password_enabled = forms.BooleanField(required=False, initial=False)
    prevent_multiple_active_sessions = forms.BooleanField(required=False, initial=False)
    purge_session_on_exit = forms.BooleanField(required=False, initial=False)
    enforce_strong_passwords = forms.BooleanField(required=False, initial=False)
    strong_password_min_length = forms.IntegerField(required=False, min_value=8, max_value=64, initial=12)
    inactivity_timeout_enabled = forms.BooleanField(required=False, initial=False)
    inactivity_timeout_minutes = forms.IntegerField(required=False, min_value=1, max_value=1440, initial=10)
    login_lockout_enabled = forms.BooleanField(required=False, initial=True)
    login_lockout_threshold = forms.IntegerField(required=False, min_value=1, max_value=50, initial=5)
    login_lockout_window_minutes = forms.IntegerField(required=False, min_value=1, max_value=1440, initial=15)
    login_lockout_duration_minutes = forms.IntegerField(required=False, min_value=1, max_value=1440, initial=15)
    captcha_enabled = forms.BooleanField(required=False, initial=False)
    email_code_lifetime_minutes = forms.IntegerField(required=False, min_value=1, max_value=60, initial=5)
    email_code_max_attempts = forms.IntegerField(required=False, min_value=1, max_value=10, initial=3)
    email_code_resend_cooldown_seconds = forms.IntegerField(required=False, min_value=10, max_value=3600, initial=60)
    client_ip_mode = forms.ChoiceField(required=False, choices=())
    client_ip_trusted_proxy_hops = forms.IntegerField(
        required=False, min_value=0, max_value=8,
        widget=forms.NumberInput(attrs={'class': 'form-control glass-input', 'min': '0', 'max': '8'}))
    client_ip_custom_header = forms.CharField(
        required=False, max_length=255, widget=forms.TextInput(attrs={'class': 'form-control glass-input', 'dir': 'ltr'}))
    public_registration_enabled = forms.BooleanField(required=False, initial=False)
    registration_throttle_enabled = forms.BooleanField(required=False, initial=True)
    honeypot_enabled = forms.BooleanField(required=False, initial=True)
    registration_require_consent = forms.BooleanField(required=False, initial=False)
    registration_method = forms.ChoiceField(required=False, choices=REGISTRATION_METHOD_CHOICES)
    registration_activation_mode = forms.ChoiceField(required=False, choices=REGISTRATION_ACTIVATION_CHOICES)
    privacy_policy_url = forms.CharField(required=False, max_length=500)
    terms_url = forms.CharField(required=False, max_length=500)
    privacy_notice_text = forms.CharField(required=False, max_length=500)
    registration_policy_version = forms.CharField(required=False, max_length=64)

    AUTH_KEYS = (
        'email_2fa', 'forgot_password_enabled', 'prevent_multiple_active_sessions', 'login_lockout_enabled',
        'login_lockout_threshold', 'login_lockout_window_minutes', 'login_lockout_duration_minutes',
        'enforce_strong_passwords', 'strong_password_min_length', 'purge_session_on_exit', 'captcha_enabled',
        'inactivity_timeout_enabled', 'inactivity_timeout_minutes', 'email_code_lifetime_minutes',
        'email_code_max_attempts', 'email_code_resend_cooldown_seconds',
    )
    CLIENT_IP_KEYS = ('mode', 'trusted_proxy_hops', 'custom_header')
    REGISTRATION_KEYS = (
        'public_registration_enabled', 'registration_activation_mode', 'registration_method',
        'registration_throttle_enabled', 'honeypot_enabled', 'privacy_policy_url', 'terms_url', 'privacy_notice_text',
        'registration_require_consent', 'registration_policy_version',
    )
    # Greyed out until people can sign up, so an absent one is nobody's choice.
    SAFEGUARDS = ('registration_throttle_enabled', 'honeypot_enabled')
    # A policy pasted as text has a field for each language.
    POLICY_TEXTS = (
        ('privacy_policy_text', 'form_sys_privacy_policy_text', 'Privacy policy text'),
        ('terms_text', 'form_sys_terms_text', 'Terms text'),
    )

    def read(self, row):
        config = self.context.config
        auth = normalize_auth_config(row.auth_config or config.get('auth_config') or config)
        client_ip = normalize_client_ip_config(row.client_ip_config or config.get('client_ip', {}))
        stored = row.registration_config or {}
        registration = normalize_registration_config({
            **stored,
            'registration_activation_mode': (
                stored.get('registration_activation_mode') or config.get('registration_activation_mode')),
            'registration_method': stored.get('registration_method') or config.get('registration_method'),
            'public_registration_enabled': stored.get('public_registration_enabled') or (
                not self._file_sets('public_registration_enabled') and config.get('public_registration_enabled', False)),
        })
        return {
            **{name: auth[name] for name in SecurityStep.AUTH_KEYS},
            **{f'client_ip_{key}': client_ip[key] for key in SecurityStep.CLIENT_IP_KEYS},
            **{name: registration[name] for name in SecurityStep.REGISTRATION_KEYS},
            **{
                f'{name}_{code}': registration[name].get(code, '')
                for name, _key, _default in SecurityStep.POLICY_TEXTS for code in self.context.languages
            },
            **read_signin(row),
        }

    def set_up(self):
        text = self.text
        self.name_field(
            'email_2fa', text('form_sys_email_2fa', 'Enable Email 2FA'),
            text('help_sys_email_2fa',
                 'Allow users to enable two-factor authentication via email. Requires Dlux email delivery to be '
                 'ready.'))
        self.name_field(
            'forgot_password_enabled', text('form_sys_forgot_password', 'Enable "Forgot password?"'),
            text('help_sys_forgot_password',
                 'Show a "Forgot password?" link on the login page and enable the email-based reset flow. Requires '
                 'Dlux email delivery to be ready.'))
        self.name_field(
            'prevent_multiple_active_sessions', text('form_sys_prevent_multiple_active_sessions'),
            text('help_sys_prevent_multiple_active_sessions'))
        self.name_field(
            'login_lockout_enabled', text('form_sys_login_lockout', 'Enable Login Lockout'),
            text('help_sys_login_lockout',
                 'Temporarily block sign-in after repeated failed password attempts from the same IP or username.'))
        self.name_field(
            'login_lockout_threshold', text('form_sys_login_lockout_threshold', 'Lockout after (attempts)'),
            text('help_sys_login_lockout_threshold',
                 'Failed attempts from the same IP or username before sign-in is locked.'))
        self.name_field(
            'login_lockout_window_minutes', text('form_sys_login_lockout_window_minutes', 'Counting window (minutes)'),
            text('help_sys_login_lockout_window_minutes',
                 'How long failed attempts keep counting toward the threshold.'))
        self.name_field(
            'login_lockout_duration_minutes',
            text('form_sys_login_lockout_duration_minutes', 'Lockout duration (minutes)'),
            text('help_sys_login_lockout_duration_minutes', 'How long sign-in stays blocked once the lock is armed.'))
        self.name_field(
            'enforce_strong_passwords', text('form_sys_enforce_strong_passwords', 'Enforce strong passwords'),
            text('help_sys_enforce_strong_passwords',
                 'Require new passwords to meet the configured minimum length with upper and lower case letters, a '
                 'digit, and a symbol.'))
        self.name_field(
            'strong_password_min_length', text('form_sys_strong_password_min_length', 'Minimum password length'),
            text('help_sys_strong_password_min_length',
                 'Minimum characters required while strong passwords are enforced (8-64).'))
        self.name_field(
            'purge_session_on_exit', text('form_sys_purge_session_on_exit', 'Sign out on browser close'),
            text('help_sys_purge_session_on_exit',
                 'Keep the session only until the browser is fully closed. Closing one tab does not end the '
                 'browser-wide session.'))
        self.name_field(
            'captcha_enabled', text('form_sys_captcha_enabled', 'DjangoLux captcha on public forms'),
            text('help_sys_captcha_enabled',
                 'Built in: no outside service, account or key, and no puzzle. The browser does the work by itself, '
                 'usually within a second, before sign-up, signing in with an emailed code and a password reset. '
                 'Signing in with a password shows nothing of it until there were two wrong passwords within 15 '
                 'minutes, from the same address or for the same username. It slows automated attacks but does not '
                 'prove that a person is there. These forms need JavaScript while it is on.'))
        self.name_field(
            'inactivity_timeout_enabled', text('form_sys_inactivity_timeout', 'Sign out after inactivity'),
            text('help_sys_inactivity_timeout',
                 'Automatically sign users out after a period of no activity. A countdown warning appears shortly '
                 'before sign-out.'))
        self.name_field(
            'inactivity_timeout_minutes', text('form_sys_inactivity_timeout_minutes', 'Inactivity timeout (minutes)'),
            text('help_sys_inactivity_timeout_minutes',
                 'Minutes of inactivity before the user is signed out (1-1440).'))
        self.name_field(
            'email_code_lifetime_minutes', text('form_sys_email_code_lifetime_minutes', 'Code lifetime (minutes)'),
            text('help_sys_email_code_lifetime_minutes',
                 'How long an emailed sign-in or verification code works (1-60).'))
        self.name_field(
            'email_code_max_attempts', text('form_sys_email_code_max_attempts', 'Wrong tries per code'),
            text('help_sys_email_code_max_attempts',
                 'Wrong entries that end a code; the user then asks for a new one (1-10).'))
        self.name_field(
            'email_code_resend_cooldown_seconds',
            text('form_sys_email_code_resend_cooldown_seconds', 'Resend wait (seconds)'),
            text('help_sys_email_code_resend_cooldown_seconds',
                 'How long before another code can be sent to the same user (10-3600).'))
        self.name_field(
            'client_ip_mode', text('form_sys_client_ip_mode'),
            text('help_sys_client_ip_mode'))
        self.offer(
            'client_ip_mode',
            ('auto', 'bi-magic', text('client_ip_mode_auto', 'Auto-detect'),
             text('client_ip_mode_auto_desc', 'Tries XFF, then X-Real-IP, then REMOTE_ADDR.')),
            ('x_forwarded_for', 'bi-diagram-3', text('client_ip_mode_x_forwarded_for'),
             text('client_ip_mode_x_forwarded_for_desc', 'The proxy chain, minus the trusted hops below.')),
            ('remote_addr', 'bi-ethernet', text('client_ip_mode_remote_addr'),
             text('client_ip_mode_remote_addr_desc', 'The socket address only — no proxy in front.')),
            ('x_real_ip', 'bi-hdd-network', text('client_ip_mode_x_real_ip'),
             text('client_ip_mode_x_real_ip_desc', 'The single-value header nginx sets.')),
            ('cloudflare', 'bi-cloud', text('client_ip_mode_cloudflare'),
             text('client_ip_mode_cloudflare_desc', 'CF-Connecting-IP, set by Cloudflare.')),
            ('custom', 'bi-input-cursor-text', text('client_ip_mode_custom'),
             text('client_ip_mode_custom_desc', 'Only the header named below.')),
            attrs={'data-client-ip-mode-input': 'true'},
        )
        self.name_field(
            'client_ip_trusted_proxy_hops', text('form_sys_client_ip_hops'),
            text('help_sys_client_ip_hops'))
        self.name_field(
            'client_ip_custom_header', text('form_sys_client_ip_custom_header'),
            text('help_sys_client_ip_custom_header'))
        self.fields['client_ip_custom_header'].widget.attrs['placeholder'] = text('client_ip_custom_header_placeholder')
        mail = text('form_sys_email_status_ready', 'ready') if email_flow_ready(self.context.mail_status) else text(
            'form_sys_email_status_not_ready', 'not ready')
        self.name_field(
            'public_registration_enabled', text('form_sys_public_registration', 'Enable Public Registration'),
            text('help_sys_public_registration',
                 'Allow anonymous users to request an account. Email verification is mandatory and SMTP/email '
                 'delivery must be configured.')
            + f" {text('email_service_status_label', 'Email service')}: {mail}.")
        self.name_field(
            'registration_method', text('form_sys_registration_method', 'Sign-up method'),
            text('help_sys_registration_method',
                 'How public users sign up: a password with an emailed verification link, or an emailed 6-digit code '
                 'with no password.'))
        self.offer(
            'registration_method',
            ('link', 'bi-key', text('registration_method_link', 'Password and link'),
             text('registration_method_link_desc', 'Users choose a password and confirm their email from a link.')),
            ('email_code', 'bi-envelope-paper', text('registration_method_email_code', 'Emailed code'),
             text('registration_method_email_code_desc',
                  'Users sign up and sign in with a code sent to their email; no password.')),
        )
        self.name_field(
            'registration_activation_mode',
            text('form_sys_registration_activation_mode', 'Registration Activation Mode'),
            text('help_sys_registration_activation_mode',
                 'Choose whether verified users become active immediately or wait for superuser approval.'))
        self.offer(
            'registration_activation_mode',
            ('auto_login_after_verify', 'bi-box-arrow-in-right', text('registration_activation_auto_login',
                                                                      'Auto-login after verification'),
             text('registration_activation_auto_login_desc', 'A verified email signs the new user straight in.')),
            ('verified_pending_approval', 'bi-person-check', text('registration_activation_pending_approval',
                                                                  'Verified pending approval'),
             text('registration_activation_pending_approval_desc',
                  'A verified email waits for a superuser to approve the account.')),
        )
        self.name_field(
            'registration_throttle_enabled', text('form_sys_registration_throttle', 'Enable Registration Throttles'),
            text('help_sys_registration_throttle',
                 'Use cache-based IP/email throttles and resend cooldowns for public registration.'))
        self.name_field(
            'honeypot_enabled', text('form_sys_honeypot_enabled', 'Enable registration honeypot'),
            text('help_sys_honeypot_enabled',
                 'Add a hidden bot-trap field to the registration form; submissions that fill it are silently '
                 'dropped. It works beside the captcha.'))
        self.name_field(
            'privacy_policy_url', text('form_sys_privacy_policy_url', 'Privacy policy URL'),
            text('help_sys_privacy_policy_url',
                 "Link to your organization's privacy policy. When set, a privacy line is shown on the sign-in and "
                 'sign-up pages.'))
        self.name_field(
            'terms_url', text('form_sys_terms_url', 'Terms of service URL'),
            text('help_sys_terms_url',
                 'Optional link to your terms of service, shown alongside the privacy policy in the consent line.'))
        self.name_field(
            'privacy_notice_text', text('form_sys_privacy_notice_text', 'Privacy notice text'),
            text('help_sys_privacy_notice_text',
                 'Optional short notice shown with the privacy link on the auth pages (e.g. what data you collect '
                 'and why). Leave blank for a default line.'))
        self.name_field(
            'registration_require_consent',
            text('form_sys_registration_require_consent', 'Require agreement to sign up'),
            text('help_sys_registration_require_consent',
                 'Show a required "I agree to the Terms & Privacy Policy" checkbox on the public sign-up form. Set '
                 'the policy links under Privacy & Consent.'))
        self.name_field(
            'registration_policy_version', text('form_sys_registration_policy_version', 'Policy version'),
            text('help_sys_registration_policy_version',
                 'Optional label, such as a date, saved with each sign-up agreement. Change it when your terms or '
                 'privacy policy change.'))
        for name, _key, _default in SecurityStep.POLICY_TEXTS:
            for code, language in self.context.languages.items():
                self.add_step_field(SecurityStep, f'{name}_{code}', forms.CharField(
                    required=False, max_length=POLICY_TEXT_MAX_LENGTH, label=language.get('name', code),
                    widget=forms.Textarea(attrs={
                        'rows': 6, 'class': 'form-control font-monospace', 'dir': language.get('dir', 'ltr')})))
        self.lock_without_mail(*NEEDS_MAIL, 'forgot_password_enabled')
        configure_signin_fields(self, self.context.strings)

    def draw(self):
        text, initial = self.text, self.initial

        def switch(name, css_class='col-lg-6'):
            return build_settings_toggle_field(self, name, css_class=css_class)

        def number(name, group, on):
            """A number of a protection, open while its own switch is on."""
            return Div(
                Field(name, css_class='form-control'),
                **self._shown_while(initial[on], f'col-lg-6 dlux-auth-{group}-fields', **{f'data_auth_{group}_fields': 'true'}))

        def needs_sign_up(css_class):
            return self._needs(
                initial['public_registration_enabled'], f'{css_class} dlux-public-registration-dependent',
                data_public_registration_dependent='true')

        def needs_sign_up_switch(name):
            attrs = needs_sign_up('col-12 col-lg-4')
            return build_settings_toggle_field(self, name, css_class=attrs.pop('css_class'), attrs=attrs)

        mode = initial['client_ip_mode']
        return [
            self._heading(text(
                'access_security_settings_title', text('system_settings_security', 'Access & Security'))),
            Row(
                switch('email_2fa'),
                switch('forgot_password_enabled'),
                switch('prevent_multiple_active_sessions'),
                switch('purge_session_on_exit'),
                # Each number stands beside the switch that opens it.
                switch('enforce_strong_passwords'),
                number('strong_password_min_length', 'strong', 'enforce_strong_passwords'),
                switch('inactivity_timeout_enabled'),
                number('inactivity_timeout_minutes', 'inactivity', 'inactivity_timeout_enabled'),
                switch('login_lockout_enabled'),
                number('login_lockout_threshold', 'lockout', 'login_lockout_enabled'),
                number('login_lockout_window_minutes', 'lockout', 'login_lockout_enabled'),
                number('login_lockout_duration_minutes', 'lockout', 'login_lockout_enabled'),
                css_class='g-3 mb-3',
            ),
            Row(switch('captcha_enabled', 'col-12'), css_class='g-3 mb-3'),
            self._heading(text('email_codes_settings_title', 'Emailed codes')),
            Row(
                Div(Field('email_code_lifetime_minutes', css_class='form-control'), css_class='col-12 col-lg-4'),
                Div(Field('email_code_max_attempts', css_class='form-control'), css_class='col-12 col-lg-4'),
                Div(Field('email_code_resend_cooldown_seconds', css_class='form-control'), css_class='col-12 col-lg-4'),
                css_class='g-3 mb-3',
            ),
            self._heading(text('client_ip_settings_title')),
            FinishedHTML(f"<p class='small text-muted mb-3'>{text('client_ip_settings_desc')}</p>"),
            Row(Div(Field('client_ip_mode'), css_class='col-12'), css_class='g-3 mb-3'),
            Row(
                Div(Field('client_ip_trusted_proxy_hops'), **self._shown_while(
                    mode == CLIENT_IP_MODE_X_FORWARDED_FOR, 'col-12 col-lg-6 dlux-client-ip-hops-field',
                    data_client_ip_hops='true')),
                Div(Field('client_ip_custom_header'), **self._shown_while(
                    mode == CLIENT_IP_MODE_CUSTOM, 'col-12 col-lg-6 dlux-client-ip-custom-header-field',
                    data_client_ip_custom_header='true')),
                css_class='g-3 mb-3',
            ),
            self._heading(text('public_registration_settings_title', 'Public Registration')),
            Row(switch('public_registration_enabled', 'col-lg-12'), css_class='g-3 mb-3'),
            Row(
                needs_sign_up_switch('registration_throttle_enabled'),
                needs_sign_up_switch('honeypot_enabled'),
                needs_sign_up_switch('registration_require_consent'),
                css_class='g-3 mb-3',
            ),
            Row(Div(Field('registration_method'), **needs_sign_up('col-12')), css_class='g-3 mb-3'),
            Row(Div(Field('registration_activation_mode'), **needs_sign_up('col-12')), css_class='g-3'),
            signin_settings_layout(self, self.context.strings),
            # The links and texts are on the sign-in page too, whether people can sign up or not.
            self._heading(text('privacy_settings_title', 'Privacy & Consent')),
            FinishedHTML("<p class='small text-muted mb-3'>" + text(
                'privacy_settings_desc',
                'Point users to your own privacy policy and terms. DjangoLux does not supply legal text — see the '
                'Data &amp; Privacy documentation for what personal data it stores.') + '</p>'),
            Row(
                Div(Field('privacy_policy_url'), css_class='col-lg-6'),
                Div(Field('terms_url'), css_class='col-lg-6'),
                Div(Field('privacy_notice_text', dir='auto'), css_class='col-lg-6'),
                Div(Field('registration_policy_version', dir='auto'), css_class='col-lg-6'),
                css_class='g-3 mb-3',
            ),
            *(self._policy_texts(*policy) for policy in SecurityStep.POLICY_TEXTS),
        ]

    def _policy_texts(self, name, key, default):
        languages = self.context.languages
        return Div(
            FinishedHTML(
                f"<h6 class='fw-bold mt-3 mb-2'>{self.text(key, default)}</h6>"
                "<p class='small text-muted mb-3'>" + self.text(
                    'help_sys_policy_text',
                    'Paste the policy here to have DjangoLux show it on its own page; the URL above is then not used. '
                    'Supports Markdown: **bold**, *italic*, # Heading, [link](url), lists.') + '</p>'),
            Row(
                *(Div(Field(f'{name}_{code}'), css_class='col-lg-6' if len(languages) > 1 else 'col-12')
                  for code in languages),
                css_class='g-3',
            ),
        )

    def clean_client_ip_custom_header(self):
        name = self.cleaned_data.get('client_ip_custom_header')
        # Stored with HTTP_ in front, and shown like that the next time.
        self.fields['client_ip_custom_header'].run_validators(_normalize_client_ip_header_name(name))
        return name

    def _policy_address(self, name):
        address = str(self.cleaned_data.get(name) or '').strip()
        if address and not is_web_address(address):
            raise ValidationError(self.text(
                'error_sys_policy_url',
                'Enter an address that starts with https://, http:// or mailto:, or a path of this site that starts with /.'))
        return address

    def clean_privacy_policy_url(self):
        return self._policy_address('privacy_policy_url')

    def clean_terms_url(self):
        return self._policy_address('terms_url')

    def check(self, cleaned):
        if not cleaned.get('public_registration_enabled'):
            for name in SecurityStep.SAFEGUARDS:
                cleaned[name] = bool(self.initial[name])
        clean_signin(self, cleaned)

    def pack(self, cleaned):
        texts = {}
        for name, _key, _default in SecurityStep.POLICY_TEXTS:
            # A language that was not in the page keeps its text.
            texts[name] = normalize_policy_text((self.instance.registration_config or {}).get(name))
            texts[name].update({
                code: str(cleaned.get(f'{name}_{code}') or '').strip() for code in self.context.languages
                if self.add_prefix(f'{name}_{code}') in self.data
            })
        signin = SimpleNamespace(extra_config=self.instance.extra_config)
        apply_signin(self, signin)
        return {
            'auth_config': normalize_auth_config({name: cleaned.get(name) for name in SecurityStep.AUTH_KEYS}),
            'registration_config': normalize_registration_config(
                {**{name: cleaned.get(name) for name in SecurityStep.REGISTRATION_KEYS}, **texts}),
            'client_ip_config': normalize_client_ip_config(
                {key: cleaned.get(f'client_ip_{key}') for key in SecurityStep.CLIENT_IP_KEYS}),
            'extra_config': signin.extra_config,
        }
