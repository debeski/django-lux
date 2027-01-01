"""The Ribbon step: how the band of a list page looks (part of ``layout_config``) and its tab strips (``ribbon_config``)."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.template.loader import render_to_string

from ...system.constants import (
    DEFAULT_RIBBON_ADVANCED_TRIGGER,
    DEFAULT_RIBBON_LAYOUT,
    DEFAULT_RIBBON_NESTING,
    DEFAULT_RIBBON_STYLE,
    RIBBON_ADVANCED_TRIGGER_CHOICES,
    RIBBON_LAYOUT_CHOICES,
    RIBBON_NESTING_CHOICES,
    RIBBON_STYLE_CHOICES,
)
from ...system.normalizers import normalize_layout_config, normalize_ribbon_config
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, showable


class RibbonStep(SettingsStep):
    slug = 'ribbon'
    title = 'Ribbon'

    ribbon_title = forms.BooleanField(required=False, initial=True)
    ribbon_sticky = forms.BooleanField(required=False, initial=True)
    ribbon_style = forms.ChoiceField(required=False, choices=RIBBON_STYLE_CHOICES, widget=forms.HiddenInput())
    ribbon_layout = forms.ChoiceField(required=False, choices=RIBBON_LAYOUT_CHOICES, widget=forms.HiddenInput())
    ribbon_advanced_trigger = forms.ChoiceField(
        required=False, choices=RIBBON_ADVANCED_TRIGGER_CHOICES, widget=forms.HiddenInput())
    ribbon_nesting = forms.ChoiceField(required=False, choices=RIBBON_NESTING_CHOICES, widget=forms.HiddenInput())
    ribbon_config = forms.JSONField(required=False, widget=forms.HiddenInput())

    RIBBON_KEYS = (
        'ribbon_title', 'ribbon_sticky', 'ribbon_style', 'ribbon_layout', 'ribbon_advanced_trigger', 'ribbon_nesting')

    def read(self, row):
        layout = normalize_layout_config(row.layout_config)
        return {'ribbon_config': row.ribbon_config, **{name: layout[name] for name in RibbonStep.RIBBON_KEYS}}

    def set_up(self):
        text = self.text
        self.name_field(
            'ribbon_title', text('form_sys_ribbon_title', 'Title in the ribbon'),
            text('help_sys_ribbon_title', 'Show the page title inside the ribbon instead of above it.'))
        self.name_field(
            'ribbon_sticky', text('form_sys_ribbon_sticky', 'Tools stay in view'),
            text('help_sys_ribbon_sticky',
                 'While a list scrolls, its search, filters and buttons stay under the titlebar.'))
        self.name_field(
            'ribbon_style', text('form_sys_ribbon_style', 'Ribbon style'),
            text('help_sys_ribbon_style', 'How the ribbon looks, independently of how it is arranged.'))
        self.offer(
            'ribbon_style',
            (DEFAULT_RIBBON_STYLE, 'bi-bookmark-fill', text('ribbon_style_accent', 'Accent'),
             text('ribbon_style_accent_desc', 'A coloured edge down the side of a bordered header.')),
            ('panel', 'bi-square-half', text('ribbon_style_panel', 'Panel'),
             text('ribbon_style_panel_desc', 'A softly rounded, raised panel.')),
            ('flat', 'bi-dash-lg', text('ribbon_style_flat', 'Flat'),
             text('ribbon_style_flat_desc', 'No panel at all, just a dividing rule.')),
        )
        self.name_field(
            'ribbon_layout', text('form_sys_ribbon_layout', 'List page ribbon'),
            text('help_sys_ribbon_layout', 'How the band carrying a list page title, filters and actions is laid out.'))
        self.offer(
            'ribbon_layout',
            (DEFAULT_RIBBON_LAYOUT, 'bi-layout-text-window-reverse', text('ribbon_layout_default', 'Default'),
             text('ribbon_layout_default_desc', 'Title and actions on one row, filters beneath.')),
            ('stacked', 'bi-layout-three-columns', text('ribbon_layout_stacked', 'Stacked'),
             text('ribbon_layout_stacked_desc', 'Actions on their own row below the filters.')),
            ('compact', 'bi-funnel', text('ribbon_layout_compact', 'Compact'),
             text('ribbon_layout_compact_desc', 'Everything in one row, with no title.')),
        )
        self.name_field(
            'ribbon_advanced_trigger', text('form_sys_ribbon_advanced_trigger', 'Advanced filters'),
            text('help_sys_ribbon_advanced_trigger',
                 'How the advanced filters are reached: behind a toggle, always open, or not offered.'))
        self.offer(
            'ribbon_advanced_trigger',
            (DEFAULT_RIBBON_ADVANCED_TRIGGER, 'bi-binoculars-fill', text('ribbon_advanced_button', 'Toggle button'),
             text('ribbon_advanced_button_desc', 'Hidden behind an Advanced button that remembers its state.')),
            ('always', 'bi-eye', text('ribbon_advanced_always', 'Always open'),
             text('ribbon_advanced_always_desc', 'Every filter is visible at all times.')),
            ('off', 'bi-eye-slash', text('ribbon_advanced_off', 'Hidden'),
             text('ribbon_advanced_off_desc', 'Only the primary filters are offered.')),
        )
        self.name_field(
            'ribbon_nesting', text('form_sys_ribbon_nesting', 'Nested tabs'),
            text('help_sys_ribbon_nesting', 'How a tab strip nested under another attaches to it.'))
        self.offer(
            'ribbon_nesting',
            (DEFAULT_RIBBON_NESTING, 'bi-arrow-return-right', text('choice_chain', 'Inline chain'),
             text('ribbon_nesting_chain_desc', 'The nested strip continues its parent\u2019s own row after a mark.')),
            ('rail', 'bi-list-nested', text('choice_rail', 'Nested rail'),
             text('ribbon_nesting_rail_desc', 'The nested strip is indented behind a rule that starts at its parent.')),
            ('tiered', 'bi-text-indent-left', text('choice_tiered', 'Tier by weight'),
             text('ribbon_nesting_tiered_desc', 'No rule and no mark \u2014 weight alone carries the depth.')),
        )

    def draw(self):
        from ...ribbon.catalog import ribbon_destination_catalog, ribbon_tab_catalog

        text = self.text
        return [
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('ribbon_settings_title', 'List Page Ribbon')}</h6>"),
            # ribbon_settings.js locks it under `compact`, a single row without a title.
            Row(
                build_settings_toggle_field(
                    self, 'ribbon_title', css_class='col-12 col-lg-6',
                    attrs={'data_dlux_ribbon_dependent': 'ribbon_title'}),
                build_settings_toggle_field(self, 'ribbon_sticky', css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('ribbon_style'), css_class='col-lg-6'),
                Div(Field('ribbon_layout'), css_class='col-lg-6'),
                Div(Field('ribbon_advanced_trigger'), css_class='col-lg-6'),
                Div(Field('ribbon_nesting'), css_class='col-lg-6'),
                css_class='g-3 mb-3',
            ),
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('ribbon_tabs_settings_title', 'Tab Strips')}</h6>"),
            FinishedHTML(render_to_string('dlux/setup/ribbon_builder.html', {
                'ribbon_catalog_json': _json_dump(ribbon_tab_catalog(request=self.request), ensure_ascii=False),
                'ribbon_destination_catalog_json': _json_dump(
                    ribbon_destination_catalog(request=self.request), ensure_ascii=False),
                'languages_json': _json_dump(self.context.offered_languages, ensure_ascii=False),
                'ribbon_config_json': _json_dump(self.initial.get('ribbon_config') or {}, ensure_ascii=False),
                'ribbon_builder_strings_json': _json_dump({
                    'kind_all': text('ribbon_kind_all', 'All'),
                    'kind_field': text('ribbon_kind_field', 'one tab per value'),
                    'kind_flag': text('ribbon_kind_flag', 'rows where true'),
                    'kind_static': text('ribbon_kind_static', 'fixed'),
                    'add_all': text('ribbon_builder_add_all', 'All (everything)'),
                    'locked': text('ribbon_builder_locked', 'fixed in code'),
                    'relation_primary': text('ribbon_relation_primary', 'Tabs'),
                    'relation_child': text('ribbon_relation_child', 'Within'),
                    'relation_axis': text('ribbon_relation_axis', 'Across'),
                    'restore_strip': text('ribbon_builder_restore_strip', 'Restore'),
                    'remove_strip': text('ribbon_builder_remove_strip', 'Remove'),
                    'removed_strip': text('ribbon_builder_removed_strip', 'removed'),
                    'removed_strip_hint': text(
                        'ribbon_builder_removed_strip_hint', 'Removed \u2014 select to restore it.'),
                    'remove_button': text('ribbon_builder_remove_button', 'Remove button'),
                    'enabled': text('ribbon_builder_enabled', 'Shown'),
                    'clear_selection': text('ribbon_builder_clear_selection', 'Clear selection'),
                    'inspector_empty': text('ribbon_builder_inspector_empty', 'Select a tab or button to edit it.'),
                    'destination': text('ribbon_builder_destination', 'Destination'),
                    'system_destination': text('ribbon_builder_system_destination', 'System'),
                    'icon_field': text('sidebar_icon_field', 'Icon'),
                    'icon_search': text('sidebar_icon_search', 'Search icons...'),
                    'new_button': text('ribbon_builder_new_button', 'New button'),
                    'action_locked': text('ribbon_builder_action_locked', 'Defined in code'),
                    'drawn_note': text(
                        'ribbon_builder_drawn_note', 'Drawn here \u2014 open the page to see its tabs.'),
                    'no_hosts': text('ribbon_builder_no_hosts', 'No ribbon pages match these settings.'),
                    'no_icons': text('sidebar_no_icons_found', 'No icons match your search.'),
                    'locked_hint': text(
                        'ribbon_builder_locked_hint',
                        'This page needs these tabs, so they cannot be removed or extended. '
                        'Renaming and reordering them is fine.'),
                }, ensure_ascii=False),
                'DLUX_STRINGS': self.context.strings,
            })),
            Field('ribbon_config'),
        ]

    def clean_ribbon_config(self):
        """A strip without a usable source is dropped here, in the editor that made it, not on a list page days later."""
        return normalize_ribbon_config(showable(self.cleaned_data.get('ribbon_config')))

    def pack(self, cleaned):
        layout = normalize_layout_config(cleaned)
        packed = {'layout_config': {name: layout[name] for name in RibbonStep.RIBBON_KEYS}}
        if 'ribbon_config' in cleaned:
            packed['ribbon_config'] = cleaned['ribbon_config']
        return packed
