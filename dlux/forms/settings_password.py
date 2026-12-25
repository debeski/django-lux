"""Settings whose change asks for the current password.

They are the mail connection, the "Forgot password?" switch and the stored Google and
Apple secrets, wherever they are changed: the settings window, its "Apply email settings",
the trash icon of a secret, an import or its undo. First-launch setup and a preview, which
stores nothing, do not ask.
"""

from django.apps import apps
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare

from ..guards import own_password_message, own_password_refusal
from ..system.normalizers import email_config_fingerprint, normalize_auth_config, normalize_email_config
from ..system.signin import PROVIDERS, SECRET_KEYS, normalize_signin_config
from ..translations import get_strings
from .signin import SECRET_FIELDS


def _guarded(email_config, auth_config, secrets):
    return (
        email_config_fingerprint(normalize_email_config(email_config or {})),
        normalize_auth_config(auth_config or {})['forgot_password_enabled'],
        *secrets,
    )


def _stored_secrets(row):
    signin = normalize_signin_config((row.extra_config or {}).get('signin'))
    return [signin[provider][SECRET_KEYS[provider]] for provider in PROVIDERS]


def _new_secret(typed, stored):
    """What the save will hold: a blank field keeps the stored secret, and the same one again is no change."""
    from ..auth.social import decrypt_secret

    return stored if not typed or constant_time_compare(decrypt_secret(stored), typed) else typed


def _guarded_of(row):
    return _guarded(row.email_config, row.auth_config, _stored_secrets(row))


def _stored_row():
    """The row as it is in the database: a form or a view may hold a changed or a new one."""
    row = apps.get_model('dlux', 'SystemSettings').objects.filter(pk=1).first()
    return row if row is not None and row.is_configured else None


def _refusal(request):
    return own_password_refusal(request, str(request.POST.get('current_password') or ''), allow_recent=True)


def settings_password_refusal(request, changed_row):
    """Why ``changed_row``, not saved yet, has to wait for the password; ``''`` when it may be saved."""
    stored = _stored_row()
    if stored is None or _guarded_of(stored) == _guarded_of(changed_row):
        return ''
    return _refusal(request)


def clean_settings_password(form, cleaned):
    """The settings form's last check; ``form.password_refusal`` tells its view that only the password is missing."""
    from ..middleware import get_current_request

    request = getattr(form, 'request', None) or get_current_request()
    if request is None or form.errors or getattr(form, 'is_preview', False) or (stored := _stored_row()) is None:
        return
    # From the form's own row: that is the one it writes back.
    secrets = [_new_secret(cleaned.get(SECRET_FIELDS[provider]), secret)
               for provider, secret in zip(PROVIDERS, _stored_secrets(form.instance))]
    if _guarded(cleaned['email_config'], cleaned['auth_config'], secrets) == _guarded_of(stored):
        return
    form.password_refusal = _refusal(request)
    if form.password_refusal:
        form.add_error(None, own_password_message(form.password_refusal))


def password_question(refusal, status=400, about='settings_password'):
    """The answer that makes the page ask and send again (``dluxConfirmPassword.whenAsked``).

    ``about`` names the texts of the question, ``<about>_title`` and ``<about>_desc``.
    """
    strings = get_strings()
    message = own_password_message(refusal)
    return JsonResponse({
        'ok': False,
        'success': False,
        'error': message,
        'message': message,
        'confirm_password': {
            'title': strings.get(f'{about}_title', 'Confirm with your password'),
            'description': strings.get(
                f'{about}_desc',
                'This changes the email settings, "Forgot password?" or a sign-in secret, so it needs your current password.'),
        },
    }, status=status)
