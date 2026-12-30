"""The Components step: forms, dialogs, the Options page and how pages change. Its settings are part of ``layout_config``."""

from crispy_forms.layout import Div, Field, Row
from django import forms

from ...system.constants import (
    DEFAULT_FORM_DENSITY,
    DEFAULT_INPLACE_NAVIGATION,
    DEFAULT_MODAL_SIZE,
    FORM_DENSITY_CHOICES,
    INPLACE_NAVIGATION_CHOICES,
    MODAL_SIZE_CHOICES,
    OPTIONS_STYLE_CHOICES,
)
from ...system.normalizers import normalize_layout_config
from ...system.options_style import CHOSEN, REV_KEY, options_style_in_force
from ...utils.markup import FinishedHTML
from .base import SettingsStep


class ComponentsStep(SettingsStep):
    slug = 'layout'
    title = 'Layout'
    css_class = 'dlux-settings-panels'

    default_form_density = forms.ChoiceField(
        required=False, choices=FORM_DENSITY_CHOICES, widget=forms.HiddenInput())
    default_modal_size = forms.ChoiceField(
        required=False, choices=MODAL_SIZE_CHOICES, widget=forms.HiddenInput())
    options_style = forms.ChoiceField(
        required=False, choices=OPTIONS_STYLE_CHOICES, widget=forms.HiddenInput())
    inplace_navigation = forms.ChoiceField(
        required=False, choices=INPLACE_NAVIGATION_CHOICES, widget=forms.HiddenInput())

    LAYOUT_KEYS = ('default_form_density', 'default_modal_size', 'options_style', 'inplace_navigation')

    def read(self, row):
        config = self.context.config
        layout = normalize_layout_config({
            **{name: config.get(name) for name in ('default_form_density', 'default_modal_size', 'inplace_navigation')},
            **(row.layout_config or {}),
        })
        return {
            **{name: layout[name] for name in ComponentsStep.LAYOUT_KEYS},
            'options_style': options_style_in_force(row),
        }

    def set_up(self):
        text = self.text
        self.name_field(
            'default_form_density', text('form_sys_default_form_density', 'Default Form Density'),
            text('help_sys_default_form_density',
                 'Spacing of form fields in dynamic modals and pages, independent of table density.'))
        self.offer(
            'default_form_density',
            ('dense', 'bi-text-paragraph', text('table_density_dense', 'Dense'),
             text('form_density_dense_desc', 'Tighter field spacing to fit more on screen.')),
            (DEFAULT_FORM_DENSITY, 'bi-textarea-resize', text('table_density_balanced', 'Balanced'),
             text('form_density_balanced_desc', 'Comfortable default spacing for form fields.')),
            ('roomy', 'bi-distribute-vertical', text('table_density_roomy', 'Roomy'),
             text('form_density_roomy_desc', 'Larger fields and more breathing room.')),
        )
        self.name_field(
            'default_modal_size', text('form_sys_default_modal_size', 'Default Modal Size'),
            text('help_sys_default_modal_size', 'Default width of the dynamic modal: compact, standard, or wide.'))
        self.offer(
            'default_modal_size',
            ('compact', 'bi-aspect-ratio', text('modal_size_compact', 'Compact'),
             text('modal_size_compact_desc', 'A narrower dialog for short forms.')),
            (DEFAULT_MODAL_SIZE, 'bi-window', text('modal_size_standard', 'Standard'),
             text('modal_size_standard_desc', 'The default extra-large dialog width.')),
            ('wide', 'bi-arrows-angle-expand', text('modal_size_wide', 'Wide'),
             text('modal_size_wide_desc', 'An extra-wide dialog for dense content.')),
        )
        self.name_field(
            'options_style', text('form_sys_options_style', 'Preferences page style'),
            text('help_sys_options_style',
                 'How the Options page is laid out: every setting in rows on one page, one section at a time behind tabs, or cards that people can arrange.'))
        self.offer(
            'options_style',
            ('cards', 'bi-grid-1x2', text('options_style_cards', 'Cards'),
             text('options_style_cards_desc', 'Cards in a grid that people can arrange.')),
            ('tabs', 'bi-segmented-nav', text('options_style_tabs', 'Tabs'),
             text('options_style_tabs_desc', 'One section at a time behind tabs.')),
            ('compact', 'bi-list-ul', text('options_style_compact', 'Compact'),
             text('options_style_compact_desc', 'Every setting on one page, in rows like these (the default).')),
        )
        self.name_field(
            'inplace_navigation', text('form_sys_inplace_navigation', 'Switch pages without a reload'),
            text('help_sys_inplace_navigation',
                 'Moving between pages keeps the menu and the bars where they are and changes only the page.'))
        self.offer(
            'inplace_navigation',
            (DEFAULT_INPLACE_NAVIGATION, 'bi-magic', text('inplace_navigation_auto', 'Automatic'),
             text('inplace_navigation_auto_desc', 'The built-in pages, and the pages of this project that surely work this way.')),
            ('on', 'bi-lightning-charge', text('inplace_navigation_on', 'On'),
             text('inplace_navigation_on_desc', 'Every page. If something on a page stops answering, go back to Automatic.')),
            ('off', 'bi-arrow-clockwise', text('inplace_navigation_off', 'Off'),
             text('inplace_navigation_off_desc', 'Every click loads the whole page.')),
        )

    def draw(self):
        text, strings = self.text, self.context.strings
        return [
            FinishedHTML(
                "<h6 class='fw-bold my-3 dlux-settings-section-title'>"
                f"<span>{text('forms_settings_title', 'Forms')}</span>{self._preview_eye(strings, 'sample_form')}</h6>"),
            Row(Div(Field('default_form_density'), css_class='col'), css_class='mb-3'),
            FinishedHTML(
                "<h6 class='fw-bold my-3 dlux-settings-section-title'>"
                f"<span>{text('modal_settings_title', 'Modals')}</span>{self._preview_eye(strings, 'sample_modal')}</h6>"),
            Row(Div(Field('default_modal_size'), css_class='col'), css_class='mb-3'),
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('options_page_settings_title', 'Preferences Page')}</h6>"),
            Row(Div(Field('options_style'), css_class='col'), css_class='mb-3'),
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('inplace_navigation_title', 'Moving Between Pages')}</h6>"),
            Row(Div(Field('inplace_navigation'), css_class='col'), css_class='mb-3'),
        ]

    def pack(self, cleaned):
        layout = normalize_layout_config(cleaned)
        return {'layout_config': {name: layout[name] for name in ComponentsStep.LAYOUT_KEYS}, REV_KEY: CHOSEN}
