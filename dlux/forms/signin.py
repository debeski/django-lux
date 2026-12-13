"""Google and Apple sign-in controls (Access & Security step) and their save policy.

Stored in ``extra_config['signin']`` (``dlux.system.signin``). A secret is never
rendered back: a blank field keeps the stored one, as the weather key does.
"""
from crispy_forms.layout import Div, Field, HTML, Row
from django import forms
from django.core.exceptions import ValidationError
from django.utils.html import escape

from ..system.constants import SETUP_STEP_SECURITY
from ..system.signin import APPLE_KEY_ID_RE, APPLE_TEAM_ID_RE, CLIENT_ID_RE, normalize_signin_config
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

SECRET_FIELDS = {'signin_google_client_secret': 'google', 'signin_apple_private_key': 'apple'}

PROVIDER_FIELDS = {
    provider: tuple(name for name in FIELDS if name.startswith(f'signin_{provider}_'))
    for provider in ('google', 'apple')
}


def _stored(form):
    return normalize_signin_config((form.instance.extra_config or {}).get('signin'))


def _active_step(form):
    return not form.single_step_mode or form.single_step_index == SETUP_STEP_SECURITY


def configure_signin_fields(form, strings):
    config = _stored(form)
    for provider in ('google', 'apple'):
        form.initial[f'signin_{provider}_enabled'] = config[provider]['enabled']
        form.initial[f'signin_{provider}_client_id'] = config[provider]['client_id']
    form.initial['signin_apple_team_id'] = config['apple']['team_id']
    form.initial['signin_apple_key_id'] = config['apple']['key_id']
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
    for provider in ('google', 'apple'):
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


def _redirect_uri(form, provider):
    request = getattr(form, 'request', None)
    if request is None:
        return f'/accounts/social/{provider}/callback/'
    from ..auth.social import redirect_uri
    return redirect_uri(request, provider)


def signin_settings_layout(form, strings):
    from ..system.signin import redirect_uri_warnings

    copy_label = escape(strings.get('signin_copy', 'Copy'))
    copied_label = escape(strings.get('signin_copied', 'Copied'))
    warning_text = {
        'not_https': strings.get('signin_warn_not_https', 'This address is not https. Apple requires https; Google accepts http only for localhost testing.'),
        'not_public': strings.get('signin_warn_not_public', 'This address is not a public domain name. Google and Apple refuse IP addresses and local names (Google allows localhost for testing). Open these settings on the address your users sign in on.'),
    }

    def callback(provider):
        uri = _redirect_uri(form, provider)
        label = escape(strings.get('signin_redirect_uri_help', 'Redirect URI to register with the provider'))
        warnings = ''.join(
            f"<p class='small text-warning-emphasis mb-1'><i class='bi bi-exclamation-triangle me-1'></i>{escape(warning_text[code])}</p>"
            for code in (redirect_uri_warnings(uri) if uri.startswith('http') else [])
        )
        return HTML(
            f"<div class='mb-2' data-signin-redirect>"
            f"<label class='form-label small mb-1'>{label}</label>"
            f"<div class='input-group input-group-sm'>"
            f"<input type='text' class='form-control font-monospace' dir='ltr' readonly value='{escape(uri)}' data-signin-redirect-uri>"
            f"<button type='button' class='btn btn-outline-secondary' data-signin-copy data-copied-label='{copied_label}'>"
            f"<i class='bi bi-clipboard me-1'></i><span>{copy_label}</span></button>"
            f"</div>{warnings}</div>"
        )

    return Div(
        HTML(f"<h6 class='fw-bold my-3'>{escape(strings.get('signin_settings_title', 'Sign in with Google and Apple'))}</h6>"),
        HTML(f"<p class='small text-muted mb-3'>{escape(strings.get('signin_settings_desc', ''))}</p>"),
        HTML(f"<p class='small text-muted mb-3'>{escape(strings.get('signin_redirect_from_here', 'The redirect URIs are built from the address this page is open on. Open it on the public address your users sign in on, then copy each one into the provider.'))}</p>"),
        Row(
            build_settings_toggle_field(form, 'signin_google_enabled', css_class='col-12 col-lg-6'),
            build_settings_toggle_field(form, 'signin_apple_enabled', css_class='col-12 col-lg-6'),
            css_class='g-3 mb-3',
        ),
        Row(
            Div(
                callback('google'),
                Field('signin_google_client_id'),
                Field('signin_google_client_secret'),
                css_class='col-12 col-lg-6',
            ),
            Div(
                callback('apple'),
                Field('signin_apple_client_id'),
                Row(
                    Div(Field('signin_apple_team_id'), css_class='col-6'),
                    Div(Field('signin_apple_key_id'), css_class='col-6'),
                    css_class='g-2',
                ),
                Field('signin_apple_private_key'),
                css_class='col-12 col-lg-6',
            ),
            css_class='g-3 mb-3',
        ),
        **{'data-signin-settings': ''},
    )


def clean_signin(form, cleaned):
    if not _active_step(form) or 'signin_google_enabled' not in cleaned:
        return
    from ..auth.social import load_apple_key
    from ..translations import get_strings

    strings = get_strings()
    stored = _stored(form)
    required = strings.get('signin_field_required', 'Required to switch this sign-in on.')
    invalid = strings.get('signin_field_invalid', 'This value is not valid.')

    for name, pattern in (
        ('signin_google_client_id', CLIENT_ID_RE),
        ('signin_apple_client_id', CLIENT_ID_RE),
        ('signin_apple_team_id', APPLE_TEAM_ID_RE),
        ('signin_apple_key_id', APPLE_KEY_ID_RE),
    ):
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

    if cleaned.get('signin_google_enabled'):
        if not cleaned.get('signin_google_client_id'):
            form.add_error('signin_google_client_id', ValidationError(required))
        if not cleaned.get('signin_google_client_secret') and not stored['google']['encrypted_client_secret']:
            form.add_error('signin_google_client_secret', ValidationError(required))
    if cleaned.get('signin_apple_enabled'):
        for name in ('signin_apple_client_id', 'signin_apple_team_id', 'signin_apple_key_id'):
            if not cleaned.get(name):
                form.add_error(name, ValidationError(required))
        if not pem and not stored['apple']['encrypted_private_key']:
            form.add_error('signin_apple_private_key', ValidationError(required))


def apply_signin(form, instance):
    if 'signin_google_enabled' not in form.cleaned_data or not _active_step(form):
        return
    from ..auth.social import encrypt_secret

    data = form.cleaned_data
    extra = dict(instance.extra_config or {})
    config = normalize_signin_config(extra.get('signin'))
    for provider in ('google', 'apple'):
        config[provider]['enabled'] = bool(data.get(f'signin_{provider}_enabled'))
    # A switched-off provider's fields may not post; keep what is stored.
    if config['google']['enabled'] or data.get('signin_google_client_id'):
        config['google']['client_id'] = data.get('signin_google_client_id') or config['google']['client_id']
    if config['apple']['enabled'] or data.get('signin_apple_client_id'):
        for key in ('client_id', 'team_id', 'key_id'):
            config['apple'][key] = data.get(f'signin_apple_{key}') or config['apple'][key]
    if data.get('signin_google_client_secret'):
        config['google']['encrypted_client_secret'] = encrypt_secret(data['signin_google_client_secret'])
    if data.get('signin_apple_private_key'):
        config['apple']['encrypted_private_key'] = encrypt_secret(data['signin_apple_private_key'])
    extra['signin'] = normalize_signin_config(config)
    instance.extra_config = extra
