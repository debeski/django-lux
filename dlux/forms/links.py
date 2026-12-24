"""The forms of the Links window: an app that people sign in to, and pairing with a central panel."""

from urllib.parse import urlsplit

from django import forms

from ..auth.return_addresses import LOOPBACK_HOSTS, ReturnAddressError, clean_redirect_uri
from ..models import ClientApp
from ..translations import get_strings
from .permissions import (
    GroupedPermissionWidget, _apply_permission_visibility, get_assignable_permissions_queryset, keep_hidden_permissions,
)

MAX_TOKEN_DAYS = 3650


class ReturnAddressesField(forms.CharField):
    """One address per line, kept as a list."""

    widget = forms.Textarea

    def prepare_value(self, value):
        return '\n'.join(value) if isinstance(value, (list, tuple)) else value

    def clean(self, value):
        strings, addresses = get_strings(), []
        for line in super().clean(value).splitlines():
            if not line.strip():
                continue
            try:
                addresses.append(clean_redirect_uri(line))
            except ReturnAddressError as exc:
                raise forms.ValidationError(f"{line.strip()[:80]}: {strings.get(f'links_uri_{exc.reason}')}") from exc
        return list(dict.fromkeys(addresses))


class ClientAppForm(forms.ModelForm):
    redirect_uris = ReturnAddressesField()
    token_days = forms.IntegerField(min_value=1, max_value=MAX_TOKEN_DAYS, initial=90)
    permissions = forms.ModelMultipleChoiceField(
        queryset=get_assignable_permissions_queryset(), required=False, widget=GroupedPermissionWidget)

    class Meta:
        model = ClientApp
        fields = ['name', 'redirect_uris', 'access', 'token_days', 'is_active', 'permissions']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        s = get_strings()
        for name in self.fields:
            self.fields[name].label = s.get(f'links_app_{name}')
            self.fields[name].help_text = s.get(f'links_app_{name}_help')
        self.fields['name'].error_messages['unique'] = s.get('links_app_name_taken')
        self.fields['access'].choices = [
            (ClientApp.ACCESS_READ, s.get('links_access_read')), (ClientApp.ACCESS_WRITE, s.get('links_access_write'))]
        self.fields['redirect_uris'].widget.attrs.update(
            rows=3, dir='ltr', spellcheck='false', autocapitalize='off', placeholder='com.example.app:/signin')
        for name in ('name', 'redirect_uris', 'token_days'):
            self.fields[name].widget.attrs['class'] = 'form-control'
        self.fields['access'].widget.attrs['class'] = 'form-select'
        self.fields['is_active'].widget.attrs.update({'class': 'form-check-input', 'role': 'switch'})
        # What the app already has stays on the list, even if it is not offered to users.
        field = self.fields['permissions']
        self.had = list(self.instance.permissions.all()) if self.instance.pk else []
        offered = get_assignable_permissions_queryset().values('pk')
        field.queryset = field.queryset.model.objects.filter(pk__in=offered) | field.queryset.model.objects.filter(
            pk__in=[permission.pk for permission in self.had])
        field.widget.translations = s
        field.widget._filtered_queryset = field.queryset
        _apply_permission_visibility(self)

    def clean_permissions(self):
        return keep_hidden_permissions(self, self.had, self.cleaned_data['permissions'])

    def permission_changes(self):
        """The names added and removed, for the log."""
        def names(permissions):
            return {f'{item.content_type.app_label}.{item.codename}' for item in permissions}

        before, after = names(self.had), names(self.cleaned_data['permissions'])
        return sorted(after - before), sorted(before - after)


class PairingForm(forms.Form):
    """The central panel's address and its one-use token."""

    control_url = forms.CharField(required=False, max_length=500)
    pairing_token = forms.CharField(required=False, max_length=500, widget=forms.PasswordInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        s = self.strings = get_strings()
        url, token = self.fields['control_url'], self.fields['pairing_token']
        url.label, token.label = s.get('control_link_url_label'), s.get('control_link_token_label')
        token.help_text = s.get('control_link_token_help')
        url.widget.attrs.update({
            'class': 'form-control', 'dir': 'ltr', 'inputmode': 'url', 'placeholder': 'https://panel.example.org'})
        token.widget.attrs.update({
            'class': 'form-control', 'dir': 'ltr', 'autocomplete': 'off', 'placeholder': s.get('control_link_token_hint')})

    def clean_control_url(self):
        url = self.cleaned_data['control_url']
        try:
            parts = urlsplit(url)
            host = parts.hostname
        except ValueError:
            parts = host = None
        if not host or not (parts.scheme == 'https' or (
                parts.scheme == 'http' and host in LOOPBACK_HOSTS | {'localhost'})):
            raise forms.ValidationError(self.strings.get('control_link_bad_url'))
        return url

    def clean_pairing_token(self):
        if not self.cleaned_data['pairing_token']:
            raise forms.ValidationError(self.strings.get('control_link_missing_token'))
        return self.cleaned_data['pairing_token']
