"""Confirming who is there, and connecting or disconnecting a Google or Apple account."""

from django import forms
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError

from ..auth import identity_check, typed_password
from ..translations import get_strings


class ConnectedAccountForm(forms.Form):
    """What connecting or disconnecting asks for: the password, a fresh two-factor code when that is on, and
    (``new_password``) a first password when the account would be left with no way in.

    An account without a password has confirmed itself on the ``confirm_identity`` page before.
    ``check_code`` is ``views.twofa.check_identity_code``, handed in so that forms import no view.
    ``allow_recent`` leaves the password out for ten minutes after it was typed.
    """

    def __init__(self, *args, request, check_code, new_password=False, allow_recent=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.request, self.user, self.check_code = request, request.user, check_code
        self.allow_recent = allow_recent
        s = self.strings = get_strings()
        if new_password:
            for name, label, help_text in (
                ('new_password1', 'form_new_password', ''),
                ('new_password2', 'form_confirm_new_password', s.get('help_password_match', '')),
            ):
                self.fields[name] = forms.CharField(
                    strip=False, label=s.get(label), help_text=help_text,
                    widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
                )
        # A page drawn before the password was typed elsewhere may still send one: that is checked.
        typed = self.data.get(self.add_prefix('current_password'))
        if self.user.has_usable_password() and (
                typed or not (allow_recent and typed_password.typed_lately(request))):
            self.fields['current_password'] = forms.CharField(
                strip=False, label=s.get('current_password'),
                widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}),
            )
        self.asks_code = identity_check.second_factor_on(self.user)
        self.can_email_code = self.asks_code and self.user.profile.is_email_2fa_enabled
        if self.asks_code:
            self.fields['code'] = forms.CharField(
                max_length=16, label=s.get('connected_code_label'), help_text=s.get('connected_code_help'),
                widget=forms.TextInput(attrs={'autocomplete': 'one-time-code', 'dir': 'ltr'}),
            )
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'

    def clean(self):
        from ..guards import own_password_message, own_password_refusal

        cleaned, s = super().clean(), self.strings
        if self.errors:
            return cleaned
        if 'new_password1' in self.fields:
            if cleaned['new_password1'] != cleaned['new_password2']:
                self.add_error('new_password2', ValidationError(s.get('err_passwords_differ')))
            else:
                try:
                    password_validation.validate_password(cleaned['new_password1'], self.user)
                except ValidationError as exc:
                    self.add_error('new_password1', exc)
        if 'current_password' in self.fields:
            if refusal := own_password_refusal(self.request, cleaned['current_password']):
                self.add_error('current_password', ValidationError(own_password_message(refusal), code=refusal))
        # Last, and only when the rest is right: a code works once.
        if self.asks_code and not self.errors and not self.check_code(
                self.request, cleaned['code'], second_factor=True):
            self.add_error('code', ValidationError(s.get('2fa_invalid_code')))
        if self.errors and self.allow_recent and 'current_password' not in self.errors:
            self.fields.pop('current_password', None)
        return cleaned
