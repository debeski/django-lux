"""The Tables and data step: ``tables_config``, the switches as fields and the columns through an editor."""

import json

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.template.loader import render_to_string

from ...second_labels import refuse_new, with_main_language
from ...system.constants import (
    DEFAULT_ROW_ACTIONS_STYLE,
    DEFAULT_TABLE_DENSITY,
    ROW_ACTIONS_STYLE_CHOICES,
    TABLE_CONFIG_KEYS,
    TABLE_DENSITY_CHOICES,
    TABLE_DENSITY_VALUES,
)
from ...system.table_columns import (
    DOWNLOAD_KINDS,
    MAX_DOWNLOAD_COLUMNS,
    MAX_NAME_FIELDS,
    MAX_ORDER_KEYS,
    normalize_tables_config,
)
from ...translations import get_strings
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, showable
from .context import is_new


def _download_texts(strings):
    """The texts of the part "Downloads" in the popover of a table (``table_columns/js/downloads.js``)."""
    return {name: strings[key] for name, key in (
        ('title', 'download_part'),
        ('by_project', 'table_order_by_project'),
        ('use_project', 'download_use_project'),
        ('differs', 'download_project_differs'),
        ('files_title', 'download_files'),
        ('files_hint', 'download_files_hint'),
        ('files_one_stays', 'download_files_one_stays'),
        ('columns_title', 'download_columns'),
        ('columns_hint', 'download_columns_hint'),
        ('columns_shown', 'download_columns_shown'),
        ('use_shown', 'download_use_shown'),
        ('names_title', 'download_names'),
        ('names_hint', 'download_names_hint'),
        ('use_guess', 'download_use_guess'),
        ('prefix', 'download_prefix'),
        ('prefix_choice', 'download_prefix_choice'),
        ('name_model', 'download_name_model'),
        ('name_type', 'download_name_type'),
        ('prefix_both', 'download_prefix_both'),
        ('prefix_custom', 'download_prefix_custom'),
        ('prefix_text', 'download_prefix_text'),
        ('example', 'download_example'),
        ('example_none', 'download_example_none'),
        ('tile_place', 'download_tile_place'),
        ('tile_out', 'download_tile_out'),
        ('some_left_out', 'download_some_left_out'),
        ('partly_left_out', 'download_partly_left_out'),
        ('fields', 'table_order_fields'),
        ('gone', 'table_order_gone'),
        ('most', 'table_order_most'),
    )} | {
        'kinds': {kind: strings[f'download_{kind}'] for kind in DOWNLOAD_KINDS},
        'max_columns': MAX_DOWNLOAD_COLUMNS, 'max_names': MAX_NAME_FIELDS,
    }


class TablesStep(SettingsStep):
    slug = 'tables'
    title = 'Tables and data'

    table_accent_edges = forms.BooleanField(required=False, initial=False)
    sticky_table_headers = forms.BooleanField(required=False, initial=True)
    resizable_table_columns = forms.BooleanField(required=False, initial=True)
    zebra_striping = forms.BooleanField(required=False, initial=True)
    show_audit_fields = forms.BooleanField(required=False, initial=False)
    show_soft_deleted = forms.BooleanField(required=False, initial=False)
    default_table_density = forms.ChoiceField(
        required=False, choices=TABLE_DENSITY_CHOICES, widget=forms.HiddenInput())
    row_actions_style = forms.ChoiceField(
        required=False, choices=ROW_ACTIONS_STYLE_CHOICES, widget=forms.HiddenInput())
    tables_config = forms.JSONField(required=False, widget=forms.HiddenInput())

    def read(self, row):
        config = self.context.config
        density = row.default_table_density
        if is_new(row) or density not in TABLE_DENSITY_VALUES:
            density = config.get('default_table_density', DEFAULT_TABLE_DENSITY)
        tables = normalize_tables_config({
            **{name: config.get(name) for name in TABLE_CONFIG_KEYS},
            'default_table_density': density,
            **(row.tables_config or {}),
        })
        return {'tables_config': tables, **{name: tables[name] for name in TABLE_CONFIG_KEYS}}

    def set_up(self):
        text = self.text
        self.name_field(
            'table_accent_edges', text('form_sys_table_accent_edges', 'Table accent edges'),
            text('help_sys_table_accent_edges', 'Use the active theme color around Dlux tables.'))
        self.name_field(
            'sticky_table_headers', text('form_sys_sticky_table_headers', 'Sticky table headers'),
            text('help_sys_sticky_table_headers', 'Keep table header rows pinned to the top while scrolling long tables.'))
        self.name_field(
            'resizable_table_columns', text('form_sys_resizable_table_columns', 'Resizable table columns'),
            text('help_sys_resizable_table_columns',
                 'Let users drag table header edges to resize columns in Dlux data tables.'))
        self.name_field(
            'zebra_striping', text('form_sys_zebra_striping', 'Zebra striping'),
            text('help_sys_zebra_striping', 'Alternate row background shading in tables for easier scanning.'))
        self.name_field(
            'show_audit_fields', text('form_sys_show_audit_fields', 'Show audit fields'),
            text('help_sys_show_audit_fields',
                 'Show created/updated by and at columns in tables and detail views. '
                 'Only users with the "view audit fields" permission see them.'))
        self.name_field(
            'show_soft_deleted', text('form_sys_show_soft_deleted', 'Show soft-deleted entries'),
            text('help_sys_show_soft_deleted',
                 'List entries that were soft-deleted (a deletion timestamp is set). Superadmins only.'))
        self.name_field(
            'default_table_density', text('form_sys_default_table_density', 'Default Table Density'),
            text('help_sys_default_table_density',
                 'Choose the default table density for new users; each user can still override it later from Options.'))
        self.offer(
            'default_table_density',
            ('dense', 'bi-list', text('table_density_dense', 'Dense'),
             text('table_density_dense_desc', 'Fits more rows on screen with tighter spacing.')),
            (DEFAULT_TABLE_DENSITY, 'bi-table', text('table_density_balanced', 'Balanced'),
             text('table_density_balanced_desc', 'Comfortable default for everyday admin work.')),
            ('roomy', 'bi-layout-text-window-reverse', text('table_density_roomy', 'Roomy'),
             text('table_density_roomy_desc', 'Uses larger rows and more breathing room.')),
        )
        self.name_field(
            'row_actions_style', text('form_sys_row_actions_style', 'Table row actions'),
            text('help_sys_row_actions_style',
                 'How row actions are triggered in tables: a right-click / long-press context menu, '
                 'a dedicated three-dot actions column, or both.'))
        self.offer(
            'row_actions_style',
            (DEFAULT_ROW_ACTIONS_STYLE, 'bi-menu-button-wide', text('row_actions_context', 'Context menu'),
             text('row_actions_context_desc', 'Right-click (or long-press on touch) any row.')),
            ('column', 'bi-three-dots-vertical', text('row_actions_column', 'Actions column'),
             text('row_actions_column_desc', 'A three-dot menu button in a dedicated last column.')),
            ('both', 'bi-ui-checks', text('row_actions_both', 'Both'),
             text('row_actions_both_desc', 'Both the context menu and the actions column.')),
        )

    def draw(self):
        from ...discovery.tables import table_column_catalog
        from ...utils.order_words import kind_words
        from ...utils.second_label_choices import second_label_texts, with_second_labels

        # A language without the texts of the editor shows it in English, not empty.
        strings = {**get_strings('en'), **self.context.strings}
        opened = self['tables_config'].value()
        if isinstance(opened, str):
            try:
                opened = json.loads(opened)
            except ValueError:
                opened = None
        catalog, label_fields = with_second_labels(table_column_catalog(request=self.request, stored=opened), strings, opened)
        return [
            FinishedHTML(
                "<h6 class='fw-bold my-3 dlux-settings-section-title'>"
                f"<span>{self.text('settings_tables', 'Tables and data')}</span>{self._preview_eye(strings, 'sample_table')}</h6>"),
            Row(
                build_settings_toggle_field(self, 'table_accent_edges', css_class='col-12 col-lg-6'),
                build_settings_toggle_field(self, 'sticky_table_headers', css_class='col-12 col-lg-6'),
                build_settings_toggle_field(self, 'resizable_table_columns', css_class='col-12 col-lg-6'),
                build_settings_toggle_field(self, 'zebra_striping', css_class='col-12 col-lg-6'),
                build_settings_toggle_field(self, 'show_audit_fields', css_class='col-12 col-lg-6'),
                build_settings_toggle_field(self, 'show_soft_deleted', css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('default_table_density'), css_class='col-lg-6'),
                Div(Field('row_actions_style'), css_class='col-lg-6'),
                css_class='mb-3',
            ),
            Field('tables_config'),
            FinishedHTML(render_to_string('dlux/setup/table_columns_builder.html', {
                'table_columns_catalog_json': _json_dump(catalog, ensure_ascii=False),
                'second_label_fields_json': _json_dump(label_fields, ensure_ascii=False),
                'table_columns_strings_json': _json_dump({
                    name: strings.get(key, fallback) for name, key, fallback in (
                        ('reset', 'table_columns_reset', 'Use table defaults'),
                        ('headers', 'table_columns_headers', 'Shown columns'),
                        ('available', 'table_columns_available', 'Available columns'),
                        ('reorder', 'table_columns_reorder', 'Drag to reorder, or use the left and right arrow keys.'),
                        ('previous', 'table_columns_previous', 'Move earlier'),
                        ('next', 'table_columns_next', 'Move later'),
                        ('keepOne', 'table_columns_keep_one', 'Keep at least one column visible.'),
                        ('column_reset', 'table_columns_column_reset', 'Restore'),
                        ('remove', 'table_columns_remove', 'Remove column'),
                        ('user_controls', 'table_columns_user_controls', 'Allow personal column layouts'),
                        ('shown', 'table_columns_shown', 'Shown'),
                        ('labels', 'table_columns_labels', 'Header text'),
                        ('sorting', 'table_columns_priority', 'Default sorting'),
                        ('direction', 'table_columns_direction', 'Sort direction'),
                        ('by_project', 'table_order_by_project', 'Set by the project'),
                        ('fixed', 'table_order_fixed', 'The project fixes this sorting.'),
                        ('use_project', 'table_order_use_project', "Use the project's sorting"),
                        ('replaces', 'table_order_replaces', "This replaces the project's sorting."),
                        ('add', 'table_order_add', 'Add a field…'),
                        ('columns', 'table_order_columns', 'Columns'),
                        ('fields', 'table_order_fields', 'Other fields'),
                        ('unused', 'table_order_unused', 'Not used'),
                        ('gone', 'table_order_gone', 'Not available. It is skipped.'),
                        ('no_effect', 'table_order_no_effect', 'No effect: “{field}” above it already decides.'),
                        ('as_text', 'table_order_as_text', 'Sorted as text, not as a number: 100 counts as less than 99.'),
                        ('some_readers', 'table_order_some_readers',
                         'Not everyone may see this field. For them it is skipped, and the next one decides.'),
                        ('some', 'table_order_some', '{field} (not for everyone)'),
                        ('most', 'table_order_most', 'At most {count} fields.'),
                        ('named', 'table_order_named', '{field}, {words}'),
                        ('move', 'sidebar_reorder', 'Reorder'),
                        ('take_out', 'table_order_take_out', 'Remove from the sorting'),
                        ('empty_inspector', 'table_columns_empty_inspector',
                         'Select a header to edit it, or a table title for its sorting and other settings.'),
                        ('removed', 'table_columns_removed', 'Removed — select to restore.'),
                        ('clear', 'table_columns_clear', 'Clear selection'),
                    )
                } | {'words': kind_words(strings), 'max_keys': MAX_ORDER_KEYS, 'downloads': _download_texts(strings),
                     'second_labels': second_label_texts(strings, self.context.default_language)}, ensure_ascii=False),
                'DLUX_STRINGS': strings,
                'mode': self.mode,
                'languages_json': _json_dump(self.context.offered_languages, ensure_ascii=False),
                'catalog_language': self.context.shown_language,
            })),
        ]

    def clean_tables_config(self):
        value = self.cleaned_data.get('tables_config')
        if value is None:
            return normalize_tables_config(self.instance.tables_config)
        return refuse_new(normalize_tables_config(showable(value)), self.instance.tables_config)

    def pack(self, cleaned):
        return {'tables_config': with_main_language(normalize_tables_config({
            **(cleaned.get('tables_config') or self.instance.tables_config or {}),
            **{name: cleaned[name] for name in TABLE_CONFIG_KEYS if name in cleaned},
        }), self.context.default_language)}
