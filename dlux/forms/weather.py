"""Weather's Extra Features controls and save policy."""
import json

from crispy_forms.layout import Div, Field, HTML, Row
from django import forms
from django.template.loader import render_to_string
from django.core.exceptions import ValidationError

from ..system.weather import normalize_locations, normalize_weather_config
from ..utils.common import read_json
from ..utils.markup import FinishedHTML
from ..weather_relay import weather_offered
from ..widgets import DluxChoiceSelectorWidget
from .builders import _bind_choice_selector_widget, build_settings_toggle_field

CHOICES = {
    'placement': [('titlebar', 'Titlebar'), ('user_hub', 'User hub'), ('floating', 'Floating'), ('embed', 'Project embeds only')],
    'display': [('icon', 'Icon only'), ('temperature', 'Temperature only'), ('combined', 'Icon + temperature'), ('full', 'Full')],
    'units': [('metric', 'Celsius'), ('imperial', 'Fahrenheit')],
    'corner': [('bottom-end', 'Bottom end'), ('bottom-start', 'Bottom start'), ('top-end', 'Top end'), ('top-start', 'Top start')],
}

KEY_HELP = 'Enter an OpenWeather API key with Current Weather and Geocoding access.'

# Toggle selectors with an icon per option, like the other settings steps. The
# corner arrows are drawn for a left-to-right UI; setup/css mirrors them under
# `[dir="rtl"]`, where "end" is on the left.
ICONS = {
    'placement': {'titlebar': 'bi-window-stack', 'user_hub': 'bi-person-circle',
                  'floating': 'bi-pin-angle', 'embed': 'bi-layout-text-window'},
    'display': {'icon': 'bi-cloud-sun', 'temperature': 'bi-thermometer-half',
                'combined': 'bi-cloud-sun-fill', 'full': 'bi-card-text'},
    'units': {'metric': 'bi-thermometer-snow', 'imperial': 'bi-thermometer-sun'},
    'corner': {'bottom-end': 'bi-arrow-down-right', 'bottom-start': 'bi-arrow-down-left',
               'top-end': 'bi-arrow-up-right', 'top-start': 'bi-arrow-up-left'},
}


class WeatherFields(forms.Form):
    """The fields of this section, for the step that shows it."""

    weather_enabled = forms.BooleanField(required=False)
    weather_placement = forms.ChoiceField(required=False)
    weather_display = forms.ChoiceField(required=False)
    weather_units = forms.ChoiceField(required=False)
    weather_corner = forms.ChoiceField(required=False)
    # A provider key, not an account password: a plain text field, so neither the
    # password-rules checker nor a password manager treats it as one. The saved
    # key is never rendered back; a blank field keeps it.
    weather_api_key = forms.CharField(required=False, max_length=256, widget=forms.TextInput(attrs={
        'autocomplete': 'off', 'spellcheck': 'false', 'dir': 'ltr',
        'data-1p-ignore': '', 'data-lpignore': 'true', 'data-form-type': 'other',
    }))
    weather_locations = forms.CharField(required=False, widget=forms.HiddenInput())
    weather_default_location = forms.CharField(required=False, widget=forms.HiddenInput())


def read_weather(row):
    config = normalize_weather_config((row.extra_config or {}).get('weather'))
    return {
        **{f'weather_{key}': config[key] for key in ('enabled', *CHOICES, 'default_location')},
        'weather_locations': json.dumps(config['locations']),
    }


def configure_weather_fields(form, strings):
    config = normalize_weather_config((form.instance.extra_config or {}).get('weather'))
    # Which options wait for the switch is the page's to show (`data-weather-dependent`): locked
    # here, their tiles would stay greyed out after the switch is turned on.
    for name in WeatherFields.base_fields:
        label_key = 'form_sys_' + name
        form.fields[name].label = strings.get(label_key, name)
    for key, choices in CHOICES.items():
        name = 'weather_' + key
        translated = []
        for value, label in choices:
            label_key = 'weather_' + value
            translated.append((value, strings.get(label_key, label)))
        form.fields[name].choices = translated
        option_meta = {value: {'icon': icon} for value, icon in ICONS[key].items()}
        _bind_choice_selector_widget(
            form.fields[name],
            DluxChoiceSelectorWidget(choices=translated, variant='toggle', option_meta=option_meta),
        )
    form.fields['weather_corner'].help_text = strings.get('weather_corner_help', 'Start and end follow the interface direction.')
    form.fields['weather_api_key'].help_text = strings.get('weather_key_saved', 'API key saved. Leave blank to keep it, or enter a replacement.') if config['encrypted_api_key'] else strings.get('weather_key_help', KEY_HELP)
    if not weather_offered():
        form.fields['weather_enabled'].disabled = True
        form.fields['weather_enabled'].help_text = strings.get(
            'weather_relay_missing',
            'Unavailable: the Composer agent is not answering or does not offer the weather operations. '
            'Update it with `./start.sh self update` and `./start.sh agent update`.')


def weather_settings_layout(form, strings):
    return Div(
        FinishedHTML('<h6 class="fw-bold my-3">' + strings.get('weather_title', 'Weather') + '</h6>'),
        build_settings_toggle_field(form, 'weather_enabled', css_class='col-12'),
        Div(
            Row(
                Div(Field('weather_placement'), css_class='col-lg-6'),
                Div(Field('weather_display'), css_class='col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('weather_units'), css_class='col-lg-6'),
                Div(Field('weather_corner'), css_class='col-lg-6', **{'data-weather-corner': ''}),
                css_class='g-3 mb-3',
            ),
            Field('weather_api_key'),
            Field('weather_locations'), Field('weather_default_location'),
            # The locations live in a hidden field, whose errors crispy never
            # shows: without this a rejected list reloaded the modal silently.
            HTML("{% if form.weather_locations.errors %}<div class='alert alert-danger dlux-settings-block' data-autoclose='false'>"
                 "{{ form.weather_locations.errors|join:' ' }}</div>{% endif %}"),
            FinishedHTML(render_to_string('dlux/weather/settings.html', {'DLUX_STRINGS': strings})),
            **{'data-weather-dependent': ''},
        ),
        **{'data-weather-settings': ''},
    )


def clean_weather(form, cleaned):
    if not cleaned.get('weather_enabled'):
        return
    from ..weather import api_key
    from ..translations import get_strings
    strings = get_strings()
    config = normalize_weather_config((form.instance.extra_config or {}).get('weather'))
    # Locations are optional: switching weather on and entering the key is a save
    # of its own, and nothing is displayed until a location is added.
    try:
        cleaned['weather_locations'] = normalize_locations(read_json(cleaned.get('weather_locations') or '[]'))
    except (ValueError, TypeError):
        form.add_error('weather_locations', ValidationError(strings.get(
            'weather_choose_location', 'Locations must be valid, and there can be at most ten.')))
    # Locked by the server, the switch only keeps its value, and the key has no field.
    if not form.fields['weather_enabled'].disabled and not cleaned.get('weather_api_key') and not api_key(config):
        form.add_error('weather_api_key', strings.get('weather_key_help', KEY_HELP))


def apply_weather(form, instance):
    if 'weather_enabled' not in form.cleaned_data:
        return
    extra = dict(instance.extra_config or {})
    config = normalize_weather_config(extra.get('weather'))
    config['enabled'] = bool(form.cleaned_data.get('weather_enabled'))
    if config['enabled']:
        for key in ('placement', 'display', 'units', 'corner', 'locations', 'default_location'):
            value = form.cleaned_data.get('weather_' + key)
            if value not in (None, ''):
                config[key] = value
        if form.cleaned_data.get('weather_api_key'):
            from ..weather import encrypt_api_key
            config['encrypted_api_key'] = encrypt_api_key(form.cleaned_data['weather_api_key'])
    extra['weather'] = normalize_weather_config(config)
    instance.extra_config = extra
