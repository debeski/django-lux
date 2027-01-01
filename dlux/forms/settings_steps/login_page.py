"""The Login Page step."""

from crispy_forms.layout import Div, Field, Row
from django import forms

from ...models.assets import DEFAULT_ASSET_NAMESPACE
from ...system.constants import TITLEBAR_LOGO_TREATMENT_CHOICES, TITLEBAR_LOGO_TREATMENT_SHAPE_CHOICES
from ...system.normalizers import normalize_login_config
from ...translations import get_strings
from ...utils.markup import FinishedHTML
from ..assets import AssetPickerField
from ..builders import build_file_field, build_settings_toggle_field
from .base import SettingsStep
from .branding import chosen_image, offer_images


class LoginPageStep(SettingsStep):
    slug = 'login_page'
    title = 'Login Page'

    login_style = forms.ChoiceField(
        required=False, choices=(('split', ''), ('centered', ''), ('minimal', ''), ('fullpage', '')), initial='split')
    login_show_logo = forms.BooleanField(required=False, initial=True)
    login_logo_treatment = forms.ChoiceField(
        required=False, choices=TITLEBAR_LOGO_TREATMENT_CHOICES, initial='none')
    login_logo_treatment_shape = forms.ChoiceField(
        required=False, choices=TITLEBAR_LOGO_TREATMENT_SHAPE_CHOICES, initial='soft')
    login_logo = AssetPickerField(kind='image', namespace=DEFAULT_ASSET_NAMESPACE)
    login_background = AssetPickerField(kind='image', namespace=DEFAULT_ASSET_NAMESPACE)
    login_banner_color = forms.CharField(required=False, initial='', widget=forms.TextInput(attrs={
        'class': 'form-control',
        'placeholder': '#2b3035',
        'pattern': r'^(#[0-9a-fA-F]{3,8}|[a-z]+)?$',
        'spellcheck': 'false',
    }))

    # The key of ``login_config`` behind each field. The greeting has a field for each language.
    LOGIN_KEYS = {
        'login_style': 'style',
        'login_show_logo': 'show_logo',
        'login_banner_color': 'banner_color',
        'login_logo_treatment': 'logo_treatment',
        'login_logo_treatment_shape': 'logo_treatment_shape',
    }

    def _greeting_fields(self):
        return {code: f'login_hero_message_{code}' for code in self.context.languages}

    def read(self, row):
        login = normalize_login_config(row.login_config or self.context.config.get('login', {}))
        greeting = login['hero_message']
        if not isinstance(greeting, dict):
            # One text for every language, as a settings file may give it.
            greeting = {self.context.default_language: greeting}
        return {
            **{name: login[key] for name, key in LoginPageStep.LOGIN_KEYS.items()},
            'login_logo': row.login_logo_asset,
            'login_background': row.login_background_asset,
            **{name: greeting.get(code, '') for code, name in self._greeting_fields().items()},
        }

    def set_up(self):
        text = self.text
        self.name_field('login_style', text('form_sys_login_style', 'Login Layout Style'))
        self.offer(
            'login_style',
            ('split', 'bi-layout-split', text('login_style_split', 'Split (form + banner)')),
            ('centered', 'bi-credit-card-2-front', text('login_style_centered', 'Centered card')),
            ('minimal', 'bi-window-fullscreen', text('login_style_minimal', 'Floating with background')),
            ('fullpage', 'bi-layout-text-sidebar-reverse', text('login_style_fullpage', 'Full-page split')),
        )
        self.name_field(
            'login_show_logo', text('form_sys_login_show_logo', 'Show Logo'),
            text('help_sys_login_show_logo',
                 'Show the logo on the login screen. When off, the logo is hidden across all login styles.'))
        self.name_field('login_logo_treatment', text('form_sys_login_logo_treatment', 'Login Logo Treatment'))
        self.offer(
            'login_logo_treatment',
            ('none', 'bi-slash-circle', text('titlebar_logo_treatment_none', 'None')),
            ('plate', 'bi-badge-ad', text('titlebar_logo_treatment_plate', 'Plate')),
            ('halo', 'bi-brightness-high', text('titlebar_logo_treatment_halo', 'Halo')),
            ('contrast', 'bi-circle-half', text('titlebar_logo_treatment_contrast', 'Contrast')),
        )
        self.name_field('login_logo_treatment_shape', text('form_sys_login_logo_treatment_shape', 'Treatment Shape'))
        self.offer(
            'login_logo_treatment_shape',
            ('soft', 'bi-app', text('titlebar_logo_treatment_shape_soft', 'Soft')),
            ('pill', 'bi-capsule', text('titlebar_logo_treatment_shape_pill', 'Pill')),
            ('square', 'bi-square', text('titlebar_logo_treatment_shape_square', 'Square')),
        )
        self.name_field(
            'login_logo', text('form_sys_login_logo', 'Login Logo'),
            text('help_sys_login_logo',
                 'Choose a separate reusable logo for public authentication screens. Leave empty to use the system '
                 'logo.'))
        self.name_field(
            'login_background', text('form_sys_login_background', 'Login Background'),
            text('help_sys_login_background', 'Choose a reusable image for the public authentication background.'))
        self.name_field(
            'login_banner_color', text('form_sys_login_banner_color', 'Banner Colour'),
            text('help_sys_login_banner_color',
                 'Optional — enter a CSS colour (hex, rgb, named). Leave empty for the theme default.'))
        offer_images(self, 'login_logo', 'login_background')
        for code, name in self._greeting_fields().items():
            language = self.context.languages[code]
            self.add_step_field(LoginPageStep, name, forms.CharField(
                required=False, label=language.get('name', code), widget=forms.Textarea(attrs={
                    'rows': 5,
                    'class': 'form-control font-monospace',
                    'dir': language.get('dir', 'ltr'),
                    'placeholder': get_strings(code).get('login_hero_placeholder', 'Welcome! Sign in to continue.'),
                })))

    def draw(self):
        text, initial = self.text, self.initial
        greetings = self._greeting_fields().values()
        width = {1: 'col-12', 2: 'col-lg-6', 3: 'col-lg-4'}.get(len(greetings), 'col-lg-3')
        return [
            self._heading(text('login_page_settings_title', 'Login Page Settings')),
            FinishedHTML("<p class='small text-muted mb-3'>" + text(
                'login_page_settings_desc',
                'Choose the login page layout and customise the side banner and logo treatment.') + '</p>'),
            Row(build_settings_toggle_field(self, 'login_show_logo', css_class='col-12'), css_class='g-3 mb-3'),
            Field('login_style'),
            Row(
                Div(Field('login_logo_treatment'), css_class='col-lg-6'),
                Div(
                    Field('login_logo_treatment_shape'),
                    **self._shown_while(
                        initial['login_logo_treatment'] == 'plate', 'col-lg-6 dlux-login-plate-shape-field',
                        data_login_plate_shape='true')),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(build_file_field('login_logo'), css_class='col-lg-6'),
                Div(build_file_field('login_background'), css_class='col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(Div(Field('login_banner_color'), css_class='col-12'), css_class='g-3 mb-3'),
            Div(
                FinishedHTML(
                    f"<h6 class='fw-bold mt-3 mb-2'>{text('form_sys_login_hero_message', 'Hero Message')}</h6>"
                    "<p class='small text-muted mb-3'>" + text(
                        'help_sys_login_hero_message',
                        'Text shown on the start half. Supports Markdown: **bold**, *italic*, # Heading, [link](url), '
                        'lists.') + '</p>'),
                Row(*(Div(Field(name), css_class=width) for name in greetings), css_class='g-3'),
                **self._shown_while(
                    initial['login_style'] == 'fullpage', 'dlux-login-hero-field', data_login_hero_field='true'),
            ),
        ]

    def pack(self, cleaned):
        return {'login_config': normalize_login_config({
            **{key: cleaned.get(name) for name, key in LoginPageStep.LOGIN_KEYS.items()},
            'hero_message': {
                code: str(cleaned.get(name) or '').strip() for code, name in self._greeting_fields().items()} or '',
        })}

    def finish(self, values, row):
        for name in ('login_logo', 'login_background'):
            setattr(values, f'{name}_asset', chosen_image(self, name, getattr(values, f'{name}_asset'), row))
