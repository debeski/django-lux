"""Google and Apple sign-in controls (Access & Security step) and their save policy.

Stored in ``extra_config['signin']`` (``dlux.system.signin``). A secret is never
rendered back: a blank field keeps the stored one, as the weather key does. A
value the server's environment sets is read-only here and never stored.
"""
from crispy_forms.layout import Div, Field, HTML, Row
from django import forms
from django.core.exceptions import ValidationError
from django.utils.html import escape

from ..system.constants import SETUP_STEP_SECURITY
from ..system.signin import ID_PATTERNS, PROVIDERS, environment_names, normalize_signin_config, with_environment
from .builders import build_settings_toggle_field

_TEXT_ATTRS = {
    'autocomplete': 'off', 'spellcheck': 'false', 'dir': 'ltr',
    'data-1p-ignore': '', 'data-lpignore': 'true', 'data-form-type': 'other',
}

FIELDS = {
    'signin_google_enabled': forms.BooleanField(required=False),
    'signin_google_client_id': forms.CharField(required=False, max_length=200, widget=forms.TextInput(attrs=_TEXT_ATTRS)),
    'signin_google_client_secret': forms.CharField(
        required=False, max_length=512, widget=forms.PasswordInput(attrs=_TEXT_ATTRS, render_value=False),
    ),
    'signin_apple_enabled': forms.BooleanField(required=False),
    'signin_apple_client_id': forms.CharField(required=False, max_length=200, widget=forms.TextInput(attrs=_TEXT_ATTRS)),
    'signin_apple_team_id': forms.CharField(required=False, max_length=10, widget=forms.TextInput(attrs=_TEXT_ATTRS)),
    'signin_apple_key_id': forms.CharField(required=False, max_length=10, widget=forms.TextInput(attrs=_TEXT_ATTRS)),
    'signin_apple_private_key': forms.CharField(
        required=False, max_length=4096, widget=forms.Textarea(attrs={**_TEXT_ATTRS, 'rows': 3}),
    ),
}

PROVIDER_FIELDS = {
    provider: tuple(name for name in FIELDS if name.startswith(f'signin_{provider}_'))
    for provider in PROVIDERS
}


def _stored(form):
    return normalize_signin_config((form.instance.extra_config or {}).get('signin'))


def _managed():
    """``{field name: variable}`` for the values the server's environment sets."""
    return {
        f'signin_{provider}_{name}': variable
        for provider in PROVIDERS for name, variable in environment_names(provider).items()
    }


def _active_step(form):
    return not form.single_step_mode or form.single_step_index == SETUP_STEP_SECURITY


def configure_signin_fields(form, strings):
    config = _stored(form)
    effective = with_environment(config)
    for provider in PROVIDERS:
        form.initial[f'signin_{provider}_enabled'] = config[provider]['enabled']
        for name in ID_PATTERNS[provider]:
            form.initial[f'signin_{provider}_{name}'] = effective[provider][name]
    active = _active_step(form)
    for name in FIELDS:
        field = form.fields[name]
        label_key, help_key = 'form_sys_' + name, 'help_sys_' + name
        field.label = strings.get(label_key, name)
        field.help_text = strings.get(help_key, '')
        field.disabled = not active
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
    if config['google']['encrypted_client_secret']:
        form.fields['signin_google_client_secret'].help_text = strings.get(
            'signin_secret_saved', 'Saved. Leave blank to keep it, or enter a replacement.')
    if config['apple']['encrypted_private_key']:
        form.fields['signin_apple_private_key'].help_text = strings.get(
            'signin_secret_saved', 'Saved. Leave blank to keep it, or enter a replacement.')
    managed = strings.get('signin_env_managed', 'Set on the server with {name}. Change it there.')
    for name, variable in _managed().items():
        form.fields[name].disabled = True
        form.fields[name].help_text = managed.format(name=variable)


def _redirect_uri(form, provider):
    request = getattr(form, 'request', None)
    if request is None:
        return f'/accounts/social/{provider}/callback/'
    from ..auth.social import redirect_uri
    return redirect_uri(request, provider)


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
        return HTML(''.join(
            f"<p class='small dlux-warning-text mb-2' data-signin-problem='{provider}'><i class='bi bi-exclamation-triangle me-1'></i>"
            f"{escape(problem_text[code].format(name=variable))}</p>"
            for variable, code in environment_problems(provider)
        ))

    def field(name, css_class=''):
        # The shared greyed look, for a value the server sets or a relay that is missing.
        greyed = 'dlux-dependent-settings is-disabled' if form.fields[name].disabled else ''
        return Div(Field(name), css_class=f'{css_class} {greyed}'.strip())

    def callback(provider):
        uri = _redirect_uri(form, provider)
        label = escape(strings.get('signin_redirect_uri_help', 'Redirect URI to register with the provider'))
        warnings = ''.join(
            f"<p class='small dlux-warning-text mb-1'><i class='bi bi-exclamation-triangle me-1'></i>{escape(warning_text[code])}</p>"
            for code in (redirect_uri_warnings(uri) if uri.startswith('http') else [])
        )
        return HTML(
            f"<div class='dlux-settings-block' data-signin-redirect>"
            f"<label class='form-label' for='signin_{provider}_redirect_uri'>{label}</label>"
            f"<div class='input-group'>"
            f"<input type='text' id='signin_{provider}_redirect_uri' class='form-control font-monospace' dir='ltr' readonly value='{escape(uri)}' data-signin-redirect-uri>"
            f"<button type='button' class='btn btn-outline-secondary' data-signin-copy data-copied-label='{copied_label}'>"
            f"<i class='bi bi-clipboard me-1'></i><span>{copy_label}</span></button>"
            f"</div>{warnings}</div>"
        )

    return Div(
        HTML(f"<h6 class='fw-bold my-3'>{escape(strings.get('signin_settings_title', 'Sign in with Google and Apple'))}</h6>"),
        HTML(f"<p class='small text-muted mb-3'>{escape(strings.get('signin_settings_desc', ''))}</p>"),
        HTML(f"<p class='small text-muted mb-3'>{escape(strings.get('signin_redirect_from_here', 'The redirect URIs are built from the address this page is open on. Open it on the public address your users sign in on, then copy each one into the provider.'))}</p>"),
        # One provider after the other: Google asks for two values and Apple for
        # four, so side by side they left half of the panel empty.
        build_settings_toggle_field(form, 'signin_google_enabled', css_class='col-12'),
        problems('google'),
        callback('google'),
        Row(
            field('signin_google_client_id', 'col-12 col-lg-6'),
            field('signin_google_client_secret', 'col-12 col-lg-6'),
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
        field('signin_apple_private_key'),
        **{'data-signin-settings': ''},
    )


def clean_signin(form, cleaned):
    if not _active_step(form) or 'signin_google_enabled' not in cleaned:
        return
    from ..auth.social import load_apple_key
    from ..translations import get_strings

    strings = get_strings()
    stored = _stored(form)
    managed = _managed()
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
        if not cleaned.get(f'signin_{provider}_enabled'):
            continue
        needed = [f'signin_{provider}_{key}' for key in ID_PATTERNS[provider]]
        if not stored_secret:
            needed.append(secret)
        for name in needed:
            if not cleaned.get(name) and name not in managed:
                form.add_error(name, ValidationError(required))


def apply_signin(form, instance):
    if 'signin_google_enabled' not in form.cleaned_data or not _active_step(form):
        return
    from ..auth.social import encrypt_secret

    # The environment's values are shown in the fields; they are never stored.
    managed = _managed()
    data = {name: value for name, value in form.cleaned_data.items() if name not in managed}
    extra = dict(instance.extra_config or {})
    config = normalize_signin_config(extra.get('signin'))
    for provider in PROVIDERS:
        config[provider]['enabled'] = bool(data.get(f'signin_{provider}_enabled'))
        # A switched-off provider's fields may not post; keep what is stored.
        for key in ID_PATTERNS[provider]:
            config[provider][key] = data.get(f'signin_{provider}_{key}') or config[provider][key]
    if data.get('signin_google_client_secret'):
        config['google']['encrypted_client_secret'] = encrypt_secret(data['signin_google_client_secret'])
    if data.get('signin_apple_private_key'):
        config['apple']['encrypted_private_key'] = encrypt_secret(data['signin_apple_private_key'])
    extra['signin'] = normalize_signin_config(config)
    instance.extra_config = extra
