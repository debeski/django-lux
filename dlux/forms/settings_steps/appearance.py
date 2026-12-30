"""The Themes & Fonts step: the themes and fonts people may choose from, and how round tables and cards are."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string

from ...fonts import get_available_fonts, get_font_choices
from ...system.constants import (
    CARD_EDGES_CHOICES,
    DEFAULT_THEME_PICKER_LOCATION,
    TABLE_EDGES_CHOICES,
    THEME_PICKER_LOCATION_CHOICES,
    THEME_PICKER_LOCATION_TITLEBAR,
    THEME_PICKER_LOCATION_VALUES,
)
from ...system.normalizers import (
    normalize_allowed_fonts,
    normalize_layout_config,
    normalize_theme_config,
    normalize_typography_config,
)
from ...themes import get_theme_choices, get_theme_options, is_valid_theme, normalize_allowed_themes
from ...utils.markup import FinishedHTML
from .._shared import FONT_CHOICES, THEME_CHOICES, _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, json_value
from .context import is_new


def theme_choice(context, row):
    """What the site offers people to choose from, and where. The Sidebar step asks for it too."""
    config = context.config
    given = config if is_new(row) else row.theme_config or {}
    place = given.get('theme_picker_location')
    if place not in THEME_PICKER_LOCATION_VALUES:
        place = DEFAULT_THEME_PICKER_LOCATION
    # The sidebar toolbar shows the picker, so it cannot once the sidebar or its toolbar is off.
    # The same rule holds on the pages themselves.
    if place == DEFAULT_THEME_PICKER_LOCATION and not toolbar_is_there(context.sidebar_of(row)):
        place = THEME_PICKER_LOCATION_TITLEBAR
    return {
        'allowed_themes': list(normalize_allowed_themes(given.get('allowed_themes') or config.get('allowed_themes'))),
        'allow_user_theme_override': bool(given.get('allow_user_theme_override', True)),
        'theme_picker_location': place,
    }


def toolbar_is_there(sidebar):
    return bool(sidebar.get('enabled', True)) and bool(sidebar.get('show_toolbar', True))


class AppearanceStep(SettingsStep):
    slug = 'appearance'
    title = 'Themes & Fonts'

    default_theme = forms.ChoiceField(
        choices=[(value, value) for value, _, _ in THEME_CHOICES], widget=forms.HiddenInput(), required=False)
    allowed_themes = forms.MultipleChoiceField(
        required=False, choices=[(value, value) for value, _, _ in THEME_CHOICES])
    allow_user_theme_override = forms.BooleanField(required=False, initial=True)
    theme_picker_location = forms.ChoiceField(
        required=False, choices=THEME_PICKER_LOCATION_CHOICES, initial=DEFAULT_THEME_PICKER_LOCATION)
    allowed_fonts = forms.MultipleChoiceField(required=False, choices=FONT_CHOICES)
    allow_user_font_override = forms.BooleanField(required=False, initial=True)
    default_fonts = forms.CharField(widget=forms.HiddenInput(), required=False)
    table_edges = forms.ChoiceField(required=False, choices=TABLE_EDGES_CHOICES, widget=forms.HiddenInput())
    card_edges = forms.ChoiceField(required=False, choices=CARD_EDGES_CHOICES, widget=forms.HiddenInput())

    EDGES = ('table_edges', 'card_edges')

    def read(self, row):
        context, config = self.context, self.context.config
        new = is_new(row)
        fonts = config if new else row.typography_config or {}
        layout = normalize_layout_config({
            **{name: config[name] for name in AppearanceStep.EDGES if config.get(name) is not None},
            **(row.layout_config or {}),
        })
        return {
            'default_theme': (None if new else row.default_theme) or config.get('default_theme') or 'light',
            **theme_choice(context, row),
            'allowed_fonts': list(normalize_allowed_fonts(fonts.get('allowed_fonts') or config.get('allowed_fonts'))),
            'allow_user_font_override': bool(fonts.get('allow_user_font_override', True)),
            'default_fonts': _json_dump(
                (row.typography_config or {}).get('default_fonts') or config.get('default_fonts', {}), ensure_ascii=False),
            **{name: layout[name] for name in AppearanceStep.EDGES},
        }

    def set_up(self):
        text = self.text
        themes = [(value, value) for value, _, _ in get_theme_choices()]
        self.fields['default_theme'].choices = themes
        self.fields['allowed_themes'].choices = themes
        self.fields['allowed_fonts'].choices = get_font_choices()
        self.name_field('default_theme', text('form_sys_default_theme', 'Default Theme'))
        self.name_field(
            'allowed_themes', text('form_sys_allowed_themes', 'Allowed themes'),
            text('help_sys_allowed_themes',
                 'Choose which themes are available in this project. The default theme must remain enabled.'))
        self.name_field(
            'theme_picker_location', text('form_sys_theme_picker_location', 'Theme picker location'),
            text('help_sys_theme_picker_location',
                 'Where users switch theme. The Options page always keeps a themes card unless the sidebar toolbar '
                 'already offers a direct two-theme toggle.'))
        self.offer(
            'theme_picker_location',
            ('sidebar_toolbar', 'bi-layout-sidebar-inset', text('theme_picker_location_sidebar', 'Sidebar toolbar'),
             text('theme_picker_location_sidebar_desc', 'In the sidebar toolbar, next to density and reorder.')),
            ('titlebar', 'bi-window-sidebar', text('theme_picker_location_titlebar', 'Titlebar action'),
             text('theme_picker_location_titlebar_desc', 'A titlebar action, beside the language switcher.')),
            ('disabled', 'bi-slash-circle', text('theme_picker_location_disabled', 'Options only'),
             text('theme_picker_location_disabled_desc', 'Nowhere in the chrome — the Options page only.')),
        )
        self.name_field(
            'allow_user_theme_override', text('form_sys_allow_user_theme_override', 'Allow user theme override'),
            text('help_sys_allow_user_theme_override',
                 'Allow users to switch between the allowed themes at runtime from Options and the sidebar toolbar.'))
        self.name_field(
            'allowed_fonts', text('form_sys_allowed_fonts', 'Allowed fonts'),
            text('help_sys_allowed_fonts',
                 'Choose which fonts are available in this project. The default fonts for each language must remain '
                 'enabled.'))
        self.name_field(
            'allow_user_font_override', text('form_sys_allow_user_font_override', 'Allow user font override'),
            text('help_sys_allow_user_font_override',
                 'Allow users to switch between the allowed fonts at runtime from Options.'))
        self.name_field('default_fonts', text('form_sys_default_fonts', 'Default fonts by language'))
        self.name_field(
            'table_edges', text('form_sys_table_edges', 'Table edges'),
            text('help_sys_table_edges', 'Choose curved, half-rounded, or standard-radius table corners.'))
        self.offer(
            'table_edges',
            ('curved', 'bi-app', text('table_edges_curved', 'Curved'),
             text('table_edges_curved_desc', 'Use the distinctive rounded Dlux table shell.')),
            ('half_rounded', 'bi-square-half', text('table_edges_half_rounded', 'Half-rounded'),
             text('table_edges_half_rounded_desc', 'Use square top corners and curved bottom corners.')),
            ('normal', 'bi-square', text('table_edges_normal', 'Normal'),
             text('table_edges_normal_desc', 'Use restrained standard-radius table corners.')),
        )
        self.name_field(
            'card_edges', text('form_sys_card_edges', 'Card edges'),
            text('help_sys_card_edges', 'Choose curved, half-rounded, or standard-radius card corners.'))
        self.offer(
            'card_edges',
            ('curved', 'bi-app-indicator', text('card_edges_curved', 'Curved'),
             text('card_edges_curved_desc', "Keep each Dlux card's designed rounded corners.")),
            ('half_rounded', 'bi-square-half', text('card_edges_half_rounded', 'Half-rounded'),
             text('card_edges_half_rounded_desc', 'Use square top corners and curved bottom corners.')),
            ('normal', 'bi-square', text('card_edges_normal', 'Normal'),
             text('card_edges_normal_desc', 'Use restrained standard-radius card corners.')),
        )
        if not toolbar_is_there(self.context.sidebar):
            self.fields['theme_picker_location'].widget.disabled_values = {DEFAULT_THEME_PICKER_LOCATION}

    def draw(self):
        text, strings = self.text, self.context.strings
        fonts = json_value(self['default_fonts'].value())
        chosen = {
            'DLUX_STRINGS': strings,
            'DLUX_FONTS': get_available_fonts(),
            'allowed_fonts': set(self['allowed_fonts'].value() or ()),
        }
        return [
            Row(build_settings_toggle_field(self, 'allow_user_theme_override', css_class='col-12')),
            Row(
                Div(
                    Field('theme_picker_location'),
                    **self._needs(
                        self.initial['allow_user_theme_override'], 'col-12 dlux-theme-picker-location',
                        data_theme_picker_location='true',
                        data_sidebar_hostable='true' if toolbar_is_there(self.context.sidebar) else 'false'),
                ),
                css_class='g-3 mb-3',
            ),
            FinishedHTML(render_to_string('dlux/setup/theme_settings_matrix.html', {
                'selected_theme': self['default_theme'].value(),
                'picker_mode': 'setup',
                'allowed_input_name': 'allowed_themes',
                'allowed_themes': set(self['allowed_themes'].value() or ()),
                'DLUX_STRINGS': strings,
                'DLUX_THEMES': get_theme_options(strings),
                'label': self.fields['default_theme'].label,
                'help_text': self.fields['allowed_themes'].help_text,
            })),
            Field('default_theme'),
            self._heading(text('typography_settings_title', 'Typography Settings')),
            build_settings_toggle_field(self, 'allow_user_font_override', css_class='col-12'),
            FinishedHTML(render_to_string('dlux/setup/font_settings_matrix.html', {
                **chosen,
                'picker_mode': 'setup',
                'input_id': 'id_allowed_fonts',
                'allowed_input_name': 'allowed_fonts',
                'label': self.fields['allowed_fonts'].label,
                'help_text': self.fields['allowed_fonts'].help_text,
            })),
            FinishedHTML(render_to_string('dlux/setup/language_fonts_editor.html', {
                **chosen,
                'current_languages': self.context.offered_languages,
                'default_fonts': fonts if isinstance(fonts, dict) else {},
            })),
            Field('default_fonts'),
            self._heading_with_eye(text('edges_settings_title', 'Surfaces & Edges'), 'sample_table'),
            Row(
                Div(Field('table_edges'), css_class='col-12 col-lg-6'),
                Div(Field('card_edges'), css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
        ]

    def step_data(self):
        sidebar = self.context.sidebar
        return {'reads': {
            'sidebar_enabled': sidebar.get('enabled', True), 'sidebar_enable_toolbar': sidebar.get('show_toolbar', True)}}

    def clean_default_theme(self):
        theme = self.cleaned_data.get('default_theme') or self.initial['default_theme']
        if not is_valid_theme(theme):
            raise ValidationError(self.fields['default_theme'].error_messages['invalid_choice'] % {'value': theme})
        return theme

    def clean_allowed_themes(self):
        themes = self.posted_or_stored('allowed_themes')
        if not themes:
            raise ValidationError(self.text('error_sys_no_theme', 'At least one theme must stay allowed.'))
        return list(normalize_allowed_themes(themes))

    def clean_allowed_fonts(self):
        return list(normalize_allowed_fonts(self.posted_or_stored('allowed_fonts')))

    def clean_default_fonts(self):
        fonts = json_value(self.posted_or_stored('default_fonts'))
        return fonts if isinstance(fonts, dict) else {}

    def pack(self, cleaned):
        layout = normalize_layout_config(cleaned)
        return {
            'default_theme': cleaned.get('default_theme') or 'light',
            'theme_config': normalize_theme_config(cleaned),
            # The rule between fonts and languages looks at the chosen fonts as they were sent.
            'typography_config': {
                **normalize_typography_config(cleaned), 'default_fonts': cleaned.get('default_fonts') or {}},
            'layout_config': {name: layout[name] for name in AppearanceStep.EDGES},
        }
