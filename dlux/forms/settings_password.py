"""Settings whose change asks for the current password.

Which ones they are is a rule of ``dlux.system.settings_rules``, and ``dlux.system.settings_save``
holds every save to it: the settings window, its "Apply email settings", the trash icon of a
secret, an import or its undo. The form asks here first, so that its page can say what is missing.
First-launch setup and a preview, which stores nothing, do not ask.
"""

from django.apps import apps
from django.http import JsonResponse
from django.utils.crypto import constant_time_compare

from ..auth import typed_password
from ..guards import own_password_message, own_password_refusal
from ..system.settings_rules import password_guarded
from ..system.signin import PROVIDERS, SECRET_KEYS, normalize_signin_config
from ..translations import get_strings
from .signin import SECRET_FIELDS


def _stored_secrets(row):
    signin = normalize_signin_config((row.extra_config or {}).get('signin'))
    return [signin[provider][SECRET_KEYS[provider]] for provider in PROVIDERS]


def _new_secret(typed, stored):
    """What the save will hold: a blank field keeps the stored secret, and the same one again is no change."""
    from ..auth.social import decrypt_secret

    return stored if not typed or constant_time_compare(decrypt_secret(stored), typed) else typed


def _stored_row():
    """The row as it is in the database: a form or a view may hold a changed or a new one."""
    row = apps.get_model('dlux', 'SystemSettings').objects.filter(pk=1).first()
    return row if row is not None and row.is_configured else None


class PasswordQuestion:
    """The question for the current password in ``request``, as ``save_settings`` asks it.

    Without a request there is nobody to ask, so it counts as answered.
    """

    def __init__(self, request):
        self.request = request

    def answered(self):
        """Typed right in this very request, or in the last ten minutes with nothing typed now."""
        if self.request is None or getattr(self.request, '_dlux_password_typed', False):
            return True
        return not self.request.POST.get('current_password') and typed_password.typed_lately(self.request)

    def refusal(self):
        """Checks what was typed: a text key, or ``''`` when it was right."""
        return own_password_refusal(
            self.request, str(self.request.POST.get('current_password') or ''), allow_recent=True)


def clean_settings_password(form, proposed, cleaned):
    """The settings form's last check, on the row it ``proposed``; ``form.password_refusal`` tells
    its view that only the password is missing."""
    from ..middleware import get_current_request

    request = getattr(form, 'request', None) or get_current_request()
    if request is None or form.errors or getattr(form, 'is_preview', False) or not form.asks_password:
        return
    if not {'email', 'security'} & set(form.saved_steps) or (stored := _stored_row()) is None:
        return
    secrets = _stored_secrets(form.instance)
    if 'security' in form.saved_steps:
        secrets = [_new_secret(cleaned.get(SECRET_FIELDS[provider]), secret)
                   for provider, secret in zip(PROVIDERS, secrets)]
    if (*password_guarded(proposed)[:2], *secrets) == password_guarded(stored):
        return
    form.password_refusal = PasswordQuestion(request).refusal()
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
