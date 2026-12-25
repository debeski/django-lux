"""The forms of the Links window: linking an app, and pairing with a central panel."""

from urllib.parse import urlsplit

from django import forms
from django.db import transaction

from ..auth.app_abilities import give, in_words
from ..auth.linked_devices import clean_text, days_changed
from ..auth.return_addresses import LOOPBACK_HOSTS, clean_app_id
from ..client_api import abilities as declared_abilities
from ..models import ClientApp, LinkedDevice
from ..translations import get_strings


class ClientAppForm(forms.ModelForm):
    """``asked`` marks what the app itself asked for: it is not ticked, the superuser decides."""

    idle_days = forms.IntegerField(min_value=1, max_value=LinkedDevice.LONGEST_DAYS, initial=90)
    abilities = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = ClientApp
        fields = ['app_id', 'name', 'idle_days', 'is_active']

    def __init__(self, *args, asked=(), **kwargs):
        super().__init__(*args, **kwargs)
        s = self.strings = get_strings()
        for name in self.fields:
            self.fields[name].label = s.get(f'links_app_{name}')
            self.fields[name].help_text = s.get(f'links_app_{name}_help')
        self.fields['name'].error_messages['unique'] = s.get('links_app_name_taken')
        self.fields['app_id'].error_messages['unique'] = s.get('links_app_id_taken')
        self.fields['app_id'].widget.attrs.update(
            dir='ltr', spellcheck='false', autocapitalize='off', autocomplete='off', placeholder='com.example.app')
        for name in ('name', 'app_id', 'idle_days'):
            self.fields[name].widget.attrs['class'] = 'form-control'
        self.fields['is_active'].widget.attrs.update({'class': 'form-check-input', 'role': 'switch'})
        if self.instance.pk and self.instance.devices.exists():
            # The devices know the app by it, and return addresses follow from it.
            self.fields['app_id'].disabled = True
            self.fields['app_id'].help_text = s.get('links_app_id_fixed')
        here = in_words(declared_abilities().values(), s)
        self.had = set(self.instance.abilities or ())
        gone = sorted(self.had - {line['name'] for line in here})
        self.fields['abilities'].choices = [(line['name'], line['label']) for line in here] + [(name, name) for name in gone]
        self.fields['abilities'].initial = sorted(self.had)
        ticked = set(self['abilities'].value() or ())
        self.ability_rows = [
            {**line, 'asked': line['name'] in asked, 'ticked': line['name'] in ticked} for line in here]
        self.gone_rows = [{'name': name, 'ticked': name in ticked} for name in gone]

    def clean_app_id(self):
        try:
            return clean_app_id(self.cleaned_data['app_id'])
        except ValueError:
            raise forms.ValidationError(self.strings.get('links_app_id_wrong')) from None

    def adds_abilities(self):
        return bool(set(self.cleaned_data['abilities']) - self.had)

    def save(self):
        """``(app, added, taken away)``."""
        with transaction.atomic():
            app = super().save()
            if 'idle_days' in self.changed_data:
                days_changed(app)
            added, taken = give(app, self.cleaned_data['abilities'])
        return app, added, taken


class DeviceNameForm(forms.Form):
    name = forms.CharField(max_length=80)

    def __init__(self, *args, device, **kwargs):
        super().__init__(*args, initial={'name': device.name}, **kwargs)
        s = self.strings = get_strings()
        self.device = device
        self.fields['name'].label = s.get('linked_device_name')
        self.fields['name'].help_text = s.get('linked_device_name_help')
        self.fields['name'].widget.attrs['class'] = 'form-control'

    def clean_name(self):
        name = clean_text(self.cleaned_data['name'], 80)
        others = LinkedDevice.objects.filter(user=self.device.user, app=self.device.app).exclude(pk=self.device.pk)
        if name.casefold() in {other.casefold() for other in others.values_list('name', flat=True)}:
            raise forms.ValidationError(self.strings.get('linked_device_name_taken'))
        return name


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
