"""The Titlebar step: ``titlebar_config`` without the copies of the search and the public page settings."""

from crispy_forms.layout import Div, Field, Row
from django import forms

from ...system.constants import (
    TITLEBAR_ACTIONS_LAYOUT_CHOICES,
    TITLEBAR_ACTIONS_LAYOUT_SCATTERED,
    TITLEBAR_ALIGN_CHOICES,
    TITLEBAR_HEIGHT_CHOICES,
    TITLEBAR_HOME_SHAPE_CHOICES,
    TITLEBAR_LOGO_TREATMENT_CHOICES,
    TITLEBAR_LOGO_TREATMENT_SHAPE_CHOICES,
    TITLEBAR_SIZE_CHOICES,
    TITLEBAR_SURFACE_CHOICES,
    TITLEBAR_USER_HUB_STYLE_ACTIONS,
    TITLEBAR_USER_HUB_STYLE_CHOICES,
    TITLEBAR_USER_HUB_STYLE_DROPDOWN,
)
from ...system.normalizers import normalize_titlebar_actions_order, normalize_titlebar_config
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field, build_titlebar_actions_order_builder
from .base import SettingsStep, json_value


class TitlebarStep(SettingsStep):
    slug = 'titlebar'
    title = 'Titlebar'

    titlebar_show_logo = forms.BooleanField(required=False, initial=True)
    titlebar_accent_edge = forms.BooleanField(required=False, initial=False)
    titlebar_show_title = forms.BooleanField(required=False, initial=True)
    titlebar_show_home_button = forms.BooleanField(required=False, initial=True)
    titlebar_show_sections_button = forms.BooleanField(required=False, initial=True)
    titlebar_home_shape = forms.ChoiceField(required=False, choices=TITLEBAR_HOME_SHAPE_CHOICES, initial='circle')
    titlebar_user_hub_style = forms.ChoiceField(
        required=False, choices=TITLEBAR_USER_HUB_STYLE_CHOICES, initial=TITLEBAR_USER_HUB_STYLE_DROPDOWN)
    titlebar_actions_layout = forms.ChoiceField(
        required=False, choices=TITLEBAR_ACTIONS_LAYOUT_CHOICES, initial=TITLEBAR_ACTIONS_LAYOUT_SCATTERED)
    titlebar_show_language_switcher = forms.BooleanField(required=False, initial=False)
    titlebar_actions_order = forms.CharField(required=False, widget=forms.HiddenInput())
    titlebar_title_align = forms.ChoiceField(required=False, choices=TITLEBAR_ALIGN_CHOICES, initial='start')
    titlebar_title_size = forms.ChoiceField(required=False, choices=TITLEBAR_SIZE_CHOICES, initial='md')
    titlebar_height = forms.ChoiceField(required=False, choices=TITLEBAR_HEIGHT_CHOICES, initial='balanced')
    titlebar_surface = forms.ChoiceField(required=False, choices=TITLEBAR_SURFACE_CHOICES, initial='default')
    titlebar_logo_treatment = forms.ChoiceField(
        required=False, choices=TITLEBAR_LOGO_TREATMENT_CHOICES, initial='none')
    titlebar_logo_treatment_shape = forms.ChoiceField(
        required=False, choices=TITLEBAR_LOGO_TREATMENT_SHAPE_CHOICES, initial='soft')

    # The key of ``titlebar_config`` behind each field.
    TITLEBAR_KEYS = {
        'titlebar_accent_edge': 'accent_edge',
        'titlebar_show_title': 'show_title',
        'titlebar_show_logo': 'show_logo',
        'titlebar_show_home_button': 'show_home_button',
        'titlebar_show_sections_button': 'show_sections_button',
        'titlebar_home_shape': 'buttons_shape',
        'titlebar_user_hub_style': 'user_hub_style',
        'titlebar_actions_layout': 'actions_layout',
        'titlebar_show_language_switcher': 'show_language_switcher',
        'titlebar_actions_order': 'actions_order',
        'titlebar_title_align': 'title_align',
        'titlebar_title_size': 'title_size',
        'titlebar_height': 'height',
        'titlebar_surface': 'surface',
        'titlebar_logo_treatment': 'logo_treatment',
        'titlebar_logo_treatment_shape': 'logo_treatment_shape',
    }

    def read(self, row):
        titlebar = normalize_titlebar_config(self.context.stored(row, 'titlebar_config', 'titlebar'))
        return {
            **{name: titlebar[key] for name, key in TitlebarStep.TITLEBAR_KEYS.items()},
            'titlebar_actions_order': _json_dump(titlebar['actions_order'], ensure_ascii=False),
        }

    def set_up(self):
        text = self.text
        self.name_field(
            'titlebar_show_title', text('form_sys_titlebar_show_title', 'Show titlebar title'),
            text('help_sys_titlebar_show_title', 'Show the system title in the titlebar.'))
        self.name_field(
            'titlebar_show_logo', text('form_sys_titlebar_show_logo', 'Show titlebar logo'),
            text('help_sys_titlebar_show_logo', 'Show the configured branding logo beside the title.'))
        self.name_field(
            'titlebar_accent_edge', text('form_sys_titlebar_accent_edge', 'Titlebar accent edge'),
            text('help_sys_titlebar_accent_edge', 'Use the active theme color along the bottom edge of the titlebar.'))
        self.name_field(
            'titlebar_show_home_button', text('form_sys_titlebar_show_home_button', 'Show titlebar home button'),
            text('help_sys_titlebar_show_home_button', 'Show the quick Home button in the titlebar.'))
        self.name_field(
            'titlebar_show_sections_button',
            text('form_sys_titlebar_show_sections_button', 'Show Sections button in the user menu'),
            text('help_sys_titlebar_show_sections_button',
                 'A button to Section Management, for whoever may open that page, in a project that has section '
                 'models.'))
        self.name_field('titlebar_home_shape', text('form_sys_titlebar_home_shape', 'Titlebar buttons shape'))
        self.offer(
            'titlebar_home_shape',
            ('circle', 'bi-circle', text('titlebar_home_shape_circle', 'Circle'),
             text('titlebar_home_shape_circle_desc', 'Round button silhouette.')),
            ('square', 'bi-square', text('titlebar_home_shape_square', 'Square'),
             text('titlebar_home_shape_square_desc', 'Sharp square edges.')),
            ('squircle', 'bi-app-indicator', text('titlebar_home_shape_squircle', 'Squircle'),
             text('titlebar_home_shape_squircle_desc', 'Soft rounded square edges.')),
        )
        self.name_field(
            'titlebar_user_hub_style', text('form_sys_titlebar_user_hub_style', 'Titlebar and user hub style'),
            text('help_sys_titlebar_user_hub_style',
                 'Choose whether user shortcuts stay in the user hub dropdown or move into orderable titlebar action '
                 'buttons.'))
        self.offer(
            'titlebar_user_hub_style',
            ('dropdown', 'bi-person-lines-fill', text('titlebar_user_hub_style_dropdown', 'Dropdown'),
             text('titlebar_user_hub_style_dropdown_desc',
                  'Keep user shortcuts inside the current user hub dropdown.')),
            ('titlebar_actions', 'bi-ui-checks-grid', text('titlebar_user_hub_style_actions', 'Titlebar Actions'),
             text('titlebar_user_hub_style_actions_desc',
                  'Render user shortcuts as orderable titlebar action buttons.')),
        )
        self.name_field(
            'titlebar_actions_layout', text('form_sys_titlebar_actions_layout', 'Titlebar action layout'),
            text('help_sys_titlebar_actions_layout',
                 'For the Titlebar Actions style: keep its buttons along the titlebar, or collect them behind one '
                 'caret. Home always stays on the titlebar, and narrow screens group either style regardless.'))
        self.offer(
            'titlebar_actions_layout',
            ('scattered', 'bi-distribute-horizontal', text('titlebar_actions_layout_scattered', 'Scattered'),
             text('titlebar_actions_layout_scattered_desc', 'Keep every action visible along the titlebar.')),
            ('grouped', 'bi-chevron-bar-contract', text('titlebar_actions_layout_grouped', 'Grouped'),
             text('titlebar_actions_layout_grouped_desc',
                  'Collect the actions behind one caret beside the user hub, leaving the title more room.')),
        )
        self.name_field(
            'titlebar_show_language_switcher',
            text('form_sys_titlebar_show_language_switcher', 'Show titlebar language switcher'),
            text('help_sys_titlebar_show_language_switcher',
                 'Show a single-button switcher in the titlebar that cycles through the available languages.'))
        self.name_field('titlebar_actions_order', text('form_sys_titlebar_actions_order', 'Titlebar action order'))
        self.name_field('titlebar_title_align', text('form_sys_titlebar_title_align', 'Title alignment'))
        self.offer(
            'titlebar_title_align',
            ('start', 'bi-text-left', text('titlebar_align_start', 'Start'),
             text('titlebar_align_start_desc', 'Pin the title to the start side.')),
            ('center', 'bi-text-center', text('titlebar_align_center', 'Center'),
             text('titlebar_align_center_desc', 'Keep the title visually centered.')),
            ('end', 'bi-text-right', text('titlebar_align_end', 'End'),
             text('titlebar_align_end_desc', 'Pin the title to the end side.')),
        )
        self.name_field('titlebar_title_size', text('form_sys_titlebar_title_size', 'Title size'))
        self.offer(
            'titlebar_title_size',
            ('sm', 'S', text('titlebar_size_sm', 'Small'),
             text('titlebar_size_sm_desc', 'Compact title sizing.')),
            ('md', 'M', text('titlebar_size_md', 'Medium'),
             text('titlebar_size_md_desc', 'Balanced default title sizing.')),
            ('lg', 'L', text('titlebar_size_lg', 'Large'),
             text('titlebar_size_lg_desc', 'Larger, more prominent title sizing.')),
        )
        self.name_field('titlebar_height', text('form_sys_titlebar_height', 'Titlebar height'))
        self.offer(
            'titlebar_height',
            ('dense', 'D', text('titlebar_height_dense', 'Dense'),
             text('titlebar_height_dense_desc', 'Tighter vertical titlebar spacing.')),
            ('balanced', 'B', text('titlebar_height_balanced', 'Balanced'),
             text('titlebar_height_balanced_desc', 'Default titlebar spacing.')),
            ('roomy', 'R', text('titlebar_height_roomy', 'Roomy'),
             text('titlebar_height_roomy_desc', 'More breathing room inside the titlebar.')),
        )
        self.name_field('titlebar_surface', text('form_sys_titlebar_surface', 'Titlebar surface'))
        self.offer(
            'titlebar_surface',
            ('default', 'Df', text('titlebar_surface_default', 'Default'),
             text('titlebar_surface_default_desc', 'Standard titlebar surface styling.')),
            ('muted', 'Mu', text('titlebar_surface_muted', 'Muted'),
             text('titlebar_surface_muted_desc', 'Lower-contrast titlebar surface.')),
            ('glass', 'Gl', text('titlebar_surface_glass', 'Glass'),
             text('titlebar_surface_glass_desc', 'Blurred glass-style surface effect.')),
        )
        self.name_field(
            'titlebar_logo_treatment', text('form_sys_titlebar_logo_treatment', 'Logo treatment'),
            text('help_sys_titlebar_logo_treatment',
                 'Choose how Dlux visually assists the logo on mixed theme surfaces.'))
        self.offer(
            'titlebar_logo_treatment',
            ('none', 'bi-slash-circle', text('titlebar_logo_treatment_none', 'None'),
             text('titlebar_logo_treatment_none_desc', 'Leave the logo as uploaded.')),
            ('plate', 'bi-badge-ad', text('titlebar_logo_treatment_plate', 'Plate'),
             text('titlebar_logo_treatment_plate_desc', 'Place the logo on an adaptive material plate.')),
            ('halo', 'bi-brightness-high', text('titlebar_logo_treatment_halo', 'Halo'),
             text('titlebar_logo_treatment_halo_desc', 'Add a subtle adaptive glow behind the logo.')),
            ('contrast', 'bi-circle-half', text('titlebar_logo_treatment_contrast', 'Contrast'),
             text('titlebar_logo_treatment_contrast_desc', 'Apply contrast and shadow assistance for simple logos.')),
        )
        self.name_field(
            'titlebar_logo_treatment_shape', text('form_sys_titlebar_logo_treatment_shape', 'Logo treatment shape'),
            text('help_sys_titlebar_logo_treatment_shape',
                 'Choose the plate silhouette when the Plate treatment is active.'))
        self.offer(
            'titlebar_logo_treatment_shape',
            ('soft', 'bi-app', text('titlebar_logo_treatment_shape_soft', 'Soft'),
             text('titlebar_logo_treatment_shape_soft_desc', 'A modern rounded plate.')),
            ('pill', 'bi-capsule', text('titlebar_logo_treatment_shape_pill', 'Pill'),
             text('titlebar_logo_treatment_shape_pill_desc', 'A fully rounded capsule plate.')),
            ('square', 'bi-square', text('titlebar_logo_treatment_shape_square', 'Square'),
             text('titlebar_logo_treatment_shape_square_desc', 'A sharper compact plate.')),
        )
        if reason := self._no_language_switcher():
            switcher = self.fields['titlebar_show_language_switcher']
            switcher.disabled = True
            switcher.help_text = switcher.dlux_lock_reason = reason

    def _no_language_switcher(self):
        """Why the titlebar cannot switch the language, or ''."""
        text = self.text
        several = len(self.context.languages) > 1
        allowed = bool(self.context.config.get('allow_user_language_override', True))
        if several and allowed:
            return ''
        if several:
            return text('help_sys_titlebar_show_language_switcher_requires_override',
                        'Allow users to change their display language to enable the titlebar language switcher.')
        if allowed:
            return text('help_sys_titlebar_show_language_switcher_requires_languages',
                        'Add at least two active languages to enable the titlebar language switcher.')
        return text('help_sys_titlebar_show_language_switcher_unavailable',
                    'Add a second active language and allow users to change their display language to enable the '
                    'titlebar language switcher.')

    def draw(self):
        text, initial = self.text, self.initial
        logo = initial['titlebar_show_logo']
        as_buttons = initial['titlebar_user_hub_style'] == TITLEBAR_USER_HUB_STYLE_ACTIONS
        return [
            self._heading(text('titlebar_settings_title', 'Titlebar Settings')),
            Row(
                build_settings_toggle_field(self, 'titlebar_show_title', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'titlebar_show_logo', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'titlebar_show_home_button', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'titlebar_show_sections_button', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'titlebar_show_language_switcher', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'titlebar_accent_edge', css_class='col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('titlebar_title_align'), css_class='col-lg-6'),
                Div(Field('titlebar_title_size'), css_class='col-lg-6'),
                Div(Field('titlebar_home_shape'), css_class='col-lg-6'),
                Div(Field('titlebar_height'), css_class='col-lg-6'),
                Div(Field('titlebar_surface'), css_class='col-lg-6'),
                Div(Field('titlebar_logo_treatment'), **self._needs(logo, 'col-lg-6 dlux-titlebar-logo-dependent')),
                Div(
                    Field('titlebar_logo_treatment_shape'),
                    **self._shown_while(
                        logo and initial['titlebar_logo_treatment'] == 'plate',
                        'col-lg-6 dlux-titlebar-logo-plate-dependent'),
                ),
                Div(Field('titlebar_user_hub_style'), css_class='col-lg-6'),
                Div(
                    Field('titlebar_actions_layout'),
                    **self._needs(as_buttons, 'col-lg-6 dlux-titlebar-actions-layout-dependent')),
                css_class='g-3 mb-3',
            ),
            FinishedHTML(build_titlebar_actions_order_builder(
                json_value(initial['titlebar_actions_order']), self.context.strings, visible=as_buttons)),
            Field('titlebar_actions_order'),
        ]

    def clean_titlebar_actions_order(self):
        return normalize_titlebar_actions_order(json_value(self.cleaned_data.get('titlebar_actions_order')))

    def pack(self, cleaned):
        # A selector that sends nothing falls back to what the normalizer has for it.
        return {'titlebar_config': normalize_titlebar_config({
            key: cleaned.get(name) for name, key in TitlebarStep.TITLEBAR_KEYS.items()})}
