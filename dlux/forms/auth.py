"""Authentication, password reset and password change forms."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, SetPasswordForm
from django.contrib.auth.hashers import check_password
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout, Field, Div, Submit
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from ..translations import get_strings
from ..utils import get_system_config

from ._shared import User
from .builders import build_settings_toggle_field


class DluxAuthenticationForm(AuthenticationForm):
    """
    Preserve normal username login while allowing verified public-registration
    projects to accept email in the username field.
    """

    def clean(self):
        raw_username = self.cleaned_data.get('username')
        if raw_username and '@' in raw_username:
            from ..auth.registration import public_registration_config

            if public_registration_config().get('enabled'):
                match = User._default_manager.filter(email__iexact=str(raw_username).strip()).first()
                if match:
                    self.cleaned_data['username'] = match.get_username()
        return super().clean()


def _apply_autocomplete_attrs(form, mapping):
    for field_name, autocomplete in mapping.items():
        field = form.fields.get(field_name)
        if field is None or not autocomplete:
            continue
        field.widget.attrs['autocomplete'] = autocomplete


class DluxPasswordMustChangeMixin:
    unchanged_password_error_code = 'password_unchanged'

    def clean(self):
        cleaned_data = super().clean()
        if 'old_password' in self.fields and 'old_password' not in self.cleaned_data:
            # What follows would tell whether the new password is the current one.
            return cleaned_data
        password = self.cleaned_data.get('new_password2')
        user = getattr(self, 'user', None)
        # hashers.check_password without a setter: a match here is an error,
        # and must not re-hash (and save) the user's stored password.
        if password and user is not None and check_password(password, user.password):
            s = get_strings()
            self.add_error(
                'new_password2',
                ValidationError(
                    s.get('err_password_unchanged', 'New password must be different from the current password.'),
                    code=self.unchanged_password_error_code,
                ),
            )
        return cleaned_data


class ResetPasswordForm(DluxPasswordMustChangeMixin, SetPasswordForm):
    username = forms.CharField(label="Username", widget=forms.TextInput(attrs={"readonly": "readonly"}))

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        s = get_strings()
        self.fields['username'].initial = user.username
        self.fields['username'].label = s.get('form_username', "Username")
        
        self.helper = FormHelper()
        self.fields["new_password1"].label = s.get('form_new_password', "New Password")
        # Live password-rules card replaces the static requirement bullets.
        self.fields['new_password1'].help_text = ''

        self.fields["new_password2"].label = s.get('form_confirm_new_password', "Confirm New Password")
        self.fields['new_password2'].help_text = s.get('help_password_match', "Enter the same password as...")
        _apply_autocomplete_attrs(
            self,
            {
                'username': 'username',
                'new_password1': 'new-password',
                'new_password2': 'new-password',
            },
        )
        self.helper.layout = Layout(
            Div(
                Field('username', css_class='col-md-12'),
                Field('new_password1', css_class='col-md-12'),
                Field('new_password2', css_class='col-md-12'),
                css_class='row'
            ),
            Submit('submit', s.get('btn_change_password', 'Change Password'), css_class='btn btn-danger rounded-pill'),
        )

    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save()
        return user


class _ConnectedProviders:
    """The connected accounts, listed under the choice to disconnect them.

    Kept out of the toggle's help text: crispy compiles that as a template, and an
    address is something a stranger can write.
    """

    def render(self, form, context, **kwargs):
        return render_to_string(
            'dlux/users/_connected_providers.html',
            {'links': form.connected_providers, 'DLUX_STRINGS': get_strings()},
        )


class CustomPasswordChangeForm(DluxPasswordMustChangeMixin, PasswordChangeForm):
    sign_out_other_sessions = forms.BooleanField(required=False, initial=False)
    disconnect_providers = forms.BooleanField(required=False)

    # Password managers need an account name to pair the password fields with.
    # Without one, Chrome hunts the page for the nearest plausible text input and
    # settles on whatever comes first — which was the titlebar search box, so it
    # loaded pre-filled with a saved username. Naming the account here is the
    # documented fix and also makes the manager offer the right credential.
    #
    # Visually hidden rather than type="hidden": some managers skip hidden
    # inputs entirely. Never read back — the form changes the signed-in user's
    # own password, so the account is already known.
    autofill_username = forms.CharField(required=False)

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        from dlux.utils import get_system_config

        s = get_strings()

        self.fields['autofill_username'].label = ''
        self.fields['autofill_username'].initial = user.get_username()
        self.fields['autofill_username'].widget.attrs.update({
            'autocomplete': 'username',
            'readonly': 'readonly',
            'tabindex': '-1',
            'aria-hidden': 'true',
            'class': 'visually-hidden',
        })

        # Current Password
        self.fields['old_password'].label = s.get('form_old_password', "Current Password")
        self.fields['old_password'].widget.attrs.pop('dir', None) # Remove fixed RTL 
        
        # New Password 1
        self.fields['new_password1'].label = s.get('form_new_password', "New Password")
        # Live password-rules card replaces the static requirement bullets.
        self.fields['new_password1'].help_text = ''
        self.fields['new_password1'].widget.attrs.pop('dir', None)

        # New Password 2
        self.fields['new_password2'].label = s.get('form_confirm_new_password', "Confirm New Password")
        self.fields['new_password2'].help_text = s.get('help_password_match', "Enter the same password as...")
        self.fields['new_password2'].widget.attrs.pop('dir', None)
        _apply_autocomplete_attrs(
            self,
            {
                'old_password': 'current-password',
                'new_password1': 'new-password',
                'new_password2': 'new-password',
            },
        )

        self.helper = FormHelper()
        self.helper.form_tag = False
        # First in the layout so it precedes the password inputs in the DOM,
        # which is where the manager looks for the account name.
        layout_fields = ['autofill_username', 'old_password', 'new_password1', 'new_password2']
        if get_system_config().get('prevent_multiple_active_sessions', False):
            self.fields.pop('sign_out_other_sessions', None)
        else:
            self.fields['sign_out_other_sessions'].label = s.get(
                'form_sign_out_other_sessions',
                'Sign out of all other signed-in devices',
            )
            self.fields['sign_out_other_sessions'].help_text = s.get(
                'help_sign_out_other_sessions',
                'Keep this device signed in and end every other active session after your password changes.',
            )
            layout_fields.append(build_settings_toggle_field(self, 'sign_out_other_sessions'))
        layout_fields.extend(self._provider_choice(s))
        self.helper.layout = Layout(*layout_fields)

    def clean_old_password(self):
        from dlux.auth.identity_check import may_try_password, password_was_right

        if not may_try_password(self.user):
            raise ValidationError(
                get_strings().get(
                    'identity_too_many_tries',
                    'Too many wrong passwords. Wait 15 minutes, or sign out and sign in again with your password.',
                ),
                code='too_many_tries',
            )
        old_password = super().clean_old_password()
        password_was_right(self.user)
        return old_password

    def _provider_choice(self, strings):
        """Offer to disconnect Google and Apple, only when one is connected.

        Ticked beforehand when a connected address is not the account's own, because
        that one may belong to somebody else.
        """
        from ..auth.social import connected_accounts, is_own_address

        self.connected_providers = [
            {
                'name': link.get_provider_display(),
                'email': link.email,
                'other_email': not is_own_address(self.user, link.email),
            }
            for link in connected_accounts(self.user)
        ]
        if not self.connected_providers:
            self.fields.pop('disconnect_providers')
            return []
        field = self.fields['disconnect_providers']
        field.initial = any(link['other_email'] for link in self.connected_providers)
        field.label = strings.get('form_disconnect_providers', "Disconnect Google and Apple")
        field.help_text = strings.get(
            'help_disconnect_providers',
            "Turn this on if you do not recognise an account below, or if somebody else may have used yours.",
        )
        return [
            build_settings_toggle_field(self, 'disconnect_providers', fill_height=False),
            _ConnectedProviders(),
        ]

    def save(self, commit=True):
        self.user._dlux_keep_provider_links = not self.cleaned_data.get('disconnect_providers')
        return super().save(commit)
