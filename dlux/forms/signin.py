"""Google and Apple sign-in controls (Access & Security step) and their save policy.

Stored in ``extra_config['signin']`` (``dlux.system.signin``). A secret is never
rendered back: a blank field keeps the stored one, as the weather key does. A
stored secret is removed in place, by its field's trash button
(``signin_secret_remove_view``), not by saving the step. What is stored here wins; a value the server's
environment also sets is used while the field here is empty, and each such field
says so. The environment's values are never shown or stored.
"""
from crispy_forms.layout import Div, Field, Row
from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.utils.html import escape

from ..system.signin import (
    ID_PATTERNS, PROVIDERS, SECRET_KEYS, environment_fallbacks, environment_names, normalize_signin_config,
)
from ..utils.markup import FinishedHTML
from .builders import build_settings_toggle_field

_TEXT_ATTRS = {
    'autocomplete': 'off', 'spellcheck': 'false', 'dir': 'ltr',
    'data-1p-ignore': '', 'data-lpignore': 'true', 'data-form-type': 'other',
}


class SigninFields(forms.Form):
    """The fields of this section, for the step that shows it."""

    signin_google_enabled = forms.BooleanField(required=False)
    signin_google_client_id = forms.CharField(
        required=False, max_length=200, widget=forms.TextInput(attrs=_TEXT_ATTRS))
    signin_google_client_secret = forms.CharField(
        required=False, max_length=512, widget=forms.PasswordInput(attrs=_TEXT_ATTRS, render_value=False))
    signin_apple_enabled = forms.BooleanField(required=False)
    signin_apple_client_id = forms.CharField(
        required=False, max_length=200, widget=forms.TextInput(attrs=_TEXT_ATTRS))
    signin_apple_team_id = forms.CharField(
        required=False, max_length=10, widget=forms.TextInput(attrs=_TEXT_ATTRS))
    signin_apple_key_id = forms.CharField(
        required=False, max_length=10, widget=forms.TextInput(attrs=_TEXT_ATTRS))
    signin_apple_private_key = forms.CharField(
        required=False, max_length=4096, widget=forms.Textarea(attrs={**_TEXT_ATTRS, 'rows': 3}))


FIELDS = tuple(SigninFields.base_fields)
SECRET_FIELDS = {'google': 'signin_google_client_secret', 'apple': 'signin_apple_private_key'}

PROVIDER_FIELDS = {
    provider: tuple(name for name in FIELDS if name.startswith(f'signin_{provider}_'))
    for provider in PROVIDERS
}


def _stored(form):
    return normalize_signin_config((form.instance.extra_config or {}).get('signin'))


def _server_set():
    """``{field name: variable}`` for the values the server's environment also sets."""
    return {
        f'signin_{provider}_{name}': variable
        for provider in PROVIDERS for name, variable in environment_names(provider).items()
    }


def _server_used(config):
    """``{field name: variable}`` for the server's values in use, because nothing is stored for them."""
    return {
        f'signin_{provider}_{name}': variable
        for provider in PROVIDERS for name, variable in environment_fallbacks(provider, config).items()
    }


def field_help(name, config, strings):
    """A field's help: its own text, and whether the server's .env also sets it and which one sign-in uses."""
    help_key = 'help_sys_' + name
    text = strings.get(help_key, '')
    provider = name.split('_')[1]
    if name == SECRET_FIELDS.get(provider) and config[provider][SECRET_KEYS[provider]]:
        text = strings.get('signin_secret_saved', 'Saved. Leave blank to keep it, or enter a replacement.')
    variable = _server_set().get(name)
    if not variable:
        return text
    if name in _server_used(config):
        return strings.get(
            'signin_env_in_use', "Empty here, so the server's {name} in .env is used. A value entered here replaces it.",
        ).format(name=variable)
    note = strings.get(
        'signin_env_standby', "The server's .env also sets {name}; it is used only while this field is empty.",
    ).format(name=variable)
    return f'{text} {note}'.strip()


def read_signin(row):
    """The value each field starts from. A secret has none: the page only says that it is saved."""
    config = normalize_signin_config((row.extra_config or {}).get('signin'))
    return {
        f'signin_{provider}_{name}': config[provider][name]
        for provider in PROVIDERS for name in ('enabled', *ID_PATTERNS[provider])
    }


def configure_signin_fields(form, strings):
    config = _stored(form)
    for name in FIELDS:
        label_key = 'form_sys_' + name
        form.fields[name].label = strings.get(label_key, name)
    from ..auth.social import relay_offers

    unavailable = strings.get(
        'signin_relay_missing',
        'Unavailable: the Composer agent is not answering or does not offer this sign-in. '
        'It needs Composer 1.12.4 or later.')
    for provider in PROVIDERS:
        if relay_offers(provider):
            continue
        # Disabled fields keep their stored values on save; a blank secret keeps the stored one.
        for name in PROVIDER_FIELDS[provider]:
            form.fields[name].disabled = True
        form.fields[f'signin_{provider}_enabled'].dlux_lock_reason = unavailable
    for name in FIELDS:
        form.fields[name].help_text = field_help(name, config, strings)


def _redirect_uri(form, provider):
    request = getattr(form, 'request', None)
    if request is None:
        return f'/accounts/social/{provider}/callback/'
    from ..auth.social import redirect_uri
    return redirect_uri(request, provider)


def missing_secrets(form):
    """The switch and the secret field of every sign-in that has no secret stored and none on the server."""
    stored = _stored(form)
    from_server = _server_set()
    return [
        (f'signin_{provider}_enabled', SECRET_FIELDS[provider]) for provider in PROVIDERS
        if not stored[provider][SECRET_KEYS[provider]] and SECRET_FIELDS[provider] not in from_server
    ]


def signin_settings_layout(form, strings):
    from ..auth.social import environment_problems
    from ..system.signin import redirect_uri_warnings

    copy_label = escape(strings.get('signin_copy', 'Copy'))
    copied_label = escape(strings.get('signin_copied', 'Copied'))
    warning_text = {
        'not_https': strings.get('signin_warn_not_https', 'This address is not https. Apple requires https; Google accepts http only for localhost testing.'),
        'not_public': strings.get('signin_warn_not_public', 'This address is not a public domain name. Google and Apple refuse IP addresses and local names (Google allows localhost for testing). Open these settings on the address your users sign in on.'),
    }

    problem_text = {
        'invalid': strings.get('signin_env_invalid', 'The value of {name} on the server is not valid, so this sign-in stays off.'),
        'file': strings.get('signin_env_file', 'The file named by {name} is missing or cannot be read, so this sign-in stays off.'),
        'key': strings.get('signin_env_key', 'The file named by {name} is not a .p8 key file from Apple, so this sign-in stays off.'),
    }

    def problems(provider):
        return FinishedHTML(''.join(
            f"<p class='small dlux-warning-text mb-2' data-signin-problem='{provider}'><i class='bi bi-exclamation-triangle me-1'></i>"
            f"{escape(problem_text[code].format(name=variable))}</p>"
            for variable, code in environment_problems(provider)
        ))

    stored = _stored(form)

    def greyed(name, css_class):
        """The wrapper of a provider's field: greyed while the provider's switch is off, with the switch named."""
        switch = f"signin_{name.split('_')[1]}_enabled"
        if not form.fields[name].disabled:
            return form._needs_switch(switch, css_class)
        # Locked by the server: following the switch, the script would unlock it.
        reason = getattr(form.fields[switch], 'dlux_lock_reason', '')
        return {
            'css_class': f'{css_class} dlux-dependent-settings is-disabled'.strip(),
            'aria_disabled': 'true',
            **({'data_dlux_tooltip': reason} if reason else {}),
        }

    def field(name, css_class=''):
        return Div(Field(name), **greyed(name, css_class))

    remove_label = escape(strings.get('signin_secret_remove', 'Remove the saved secret'))
    confirm_label = escape(strings.get('signin_secret_remove_confirm', 'Click again to remove the saved secret'))
    failed_label = escape(strings.get('signin_secret_remove_failed', 'The secret could not be removed. Reload the page and try again.'))

    def secret(provider, css_class=''):
        # A trash icon inside the field's end, only while a secret is stored: the
        # first click arms it, the second removes the secret at once. The script
        # moves the icon into the field.
        name = SECRET_FIELDS[provider]
        if not stored[provider][SECRET_KEYS[provider]] or form.fields[name].disabled:
            return field(name, css_class)
        url = escape(reverse('signin_secret_remove', args=[provider]))
        button = FinishedHTML(
            f"<button type='button' class='dlux-secret-remove' data-signin-secret-remove='{url}' "
            f"data-dlux-tooltip='{remove_label}' aria-label='{remove_label}' "
            f"data-remove-label='{remove_label}' data-confirm-label='{confirm_label}' data-failed-label='{failed_label}'>"
            f"<i class='bi bi-trash3' aria-hidden='true'></i></button>"
        )
        return Div(Field(name), button, **greyed(name, css_class))

    def callback(provider):
        uri = _redirect_uri(form, provider)
        label = escape(strings.get('signin_redirect_uri_help', 'Redirect URI to register with the provider'))
        warnings = ''.join(
            f"<p class='small dlux-warning-text mb-1'><i class='bi bi-exclamation-triangle me-1'></i>{escape(warning_text[code])}</p>"
            for code in (redirect_uri_warnings(uri) if uri.startswith('http') else [])
        )
        return FinishedHTML(
            f"<div class='dlux-settings-block' data-signin-redirect>"
            f"<label class='form-label' for='signin_{provider}_redirect_uri'>{label}</label>"
            f"<div class='input-group'>"
            f"<input type='text' id='signin_{provider}_redirect_uri' class='form-control font-monospace' dir='ltr' readonly value='{escape(uri)}' data-signin-redirect-uri>"
            f"<button type='button' class='btn btn-outline-secondary' data-signin-copy data-copied-label='{copied_label}'>"
            f"<i class='bi bi-clipboard me-1'></i><span>{copy_label}</span></button>"
            f"</div>{warnings}</div>"
        )

    return Div(
        FinishedHTML(f"<h6 class='fw-bold my-3'>{escape(strings.get('signin_settings_title', 'Sign in with Google and Apple'))}</h6>"),
        FinishedHTML(f"<p class='small text-muted mb-3'>{escape(strings.get('signin_settings_desc', ''))}</p>"),
        FinishedHTML(f"<p class='small text-muted mb-3'>{escape(strings.get('signin_redirect_from_here', 'The redirect URIs are built from the address this page is open on. Open it on the public address your users sign in on, then copy each one into the provider.'))}</p>"),
        # One provider after the other: Google asks for two values and Apple for
        # four, so side by side they left half of the panel empty.
        build_settings_toggle_field(form, 'signin_google_enabled', css_class='col-12'),
        problems('google'),
        callback('google'),
        Row(
            field('signin_google_client_id', 'col-12 col-lg-6'),
            secret('google', 'col-12 col-lg-6'),
            css_class='g-3 mb-3',
        ),
        build_settings_toggle_field(form, 'signin_apple_enabled', css_class='col-12'),
        problems('apple'),
        callback('apple'),
        field('signin_apple_client_id'),
        Row(
            field('signin_apple_team_id', 'col-12 col-lg-6'),
            field('signin_apple_key_id', 'col-12 col-lg-6'),
            css_class='g-3 mb-3',
        ),
        secret('apple'),
        **{'data-signin-settings': ''},
    )


def clean_signin(form, cleaned):
    if 'signin_google_enabled' not in cleaned:
        return
    from ..auth.social import load_apple_key
    from ..translations import get_strings

    strings = get_strings()
    stored = _stored(form)
    from_server = _server_set()
    required = strings.get('signin_field_required', 'Required to switch this sign-in on.')
    invalid = strings.get('signin_field_invalid', 'This value is not valid.')

    for provider in PROVIDERS:
        for key, pattern in ID_PATTERNS[provider].items():
            name = f'signin_{provider}_{key}'
            value = str(cleaned.get(name) or '').strip()
            cleaned[name] = value
            if value and not pattern.match(value):
                form.add_error(name, ValidationError(invalid))

    pem = str(cleaned.get('signin_apple_private_key') or '').strip()
    cleaned['signin_apple_private_key'] = pem
    if pem:
        try:
            load_apple_key(pem)
        except ValueError:
            form.add_error('signin_apple_private_key', ValidationError(
                strings.get('signin_apple_key_invalid', 'Paste the whole .p8 key file from Apple, including its BEGIN and END lines.')))

    # What the server sets is the server's to fix: the page names it, and the step still saves.
    for provider, secret, stored_secret in (
        ('google', 'signin_google_client_secret', stored['google']['encrypted_client_secret']),
        ('apple', 'signin_apple_private_key', stored['apple']['encrypted_private_key']),
    ):
        # Locked by the server, the switch only keeps its value and nothing can be typed.
        if not cleaned.get(f'signin_{provider}_enabled') or form.fields[f'signin_{provider}_enabled'].disabled:
            continue
        needed = [f'signin_{provider}_{key}' for key in ID_PATTERNS[provider]]
        if not stored_secret:
            needed.append(secret)
        for name in needed:
            if not cleaned.get(name) and name not in from_server:
                form.add_error(name, ValidationError(required))


def apply_signin(form, instance):
    if 'signin_google_enabled' not in form.cleaned_data:
        return
    from ..auth.social import decrypt_secret, encrypt_secret

    data = form.cleaned_data
    extra = dict(instance.extra_config or {})
    config = normalize_signin_config(extra.get('signin'))
    for provider in PROVIDERS:
        config[provider]['enabled'] = bool(data.get(f'signin_{provider}_enabled'))
        # A switched-off provider's fields may not post; keep what is stored. A
        # posted empty field clears the value, so the server's value applies again.
        for key in ID_PATTERNS[provider]:
            name = f'signin_{provider}_{key}'
            if form.add_prefix(name) in form.data and not form.fields[name].disabled:
                config[provider][key] = data.get(name) or ''
        typed, stored = data.get(SECRET_FIELDS[provider]), config[provider][SECRET_KEYS[provider]]
        # The same secret again is no change, though encrypting it gives another text.
        if typed and not constant_time_compare(decrypt_secret(stored), typed):
            config[provider][SECRET_KEYS[provider]] = encrypt_secret(typed)
    extra['signin'] = normalize_signin_config(config)
    instance.extra_config = extra
