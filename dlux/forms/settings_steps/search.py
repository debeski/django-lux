"""The Global Search step."""

from crispy_forms.layout import Div, Field, Row
from django import forms

from ...system.constants import TITLEBAR_GLOBAL_SEARCH_CHOICES
from ...system.defaults import default_search_config
from ...system.normalizers import normalize_search_config, normalize_titlebar_config
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep
from .context import is_new


class SearchStep(SettingsStep):
    slug = 'search'
    title = 'Global Search'

    titlebar_global_search_mode = forms.ChoiceField(
        required=False, choices=TITLEBAR_GLOBAL_SEARCH_CHOICES, initial='icon')
    titlebar_global_search_include_data = forms.BooleanField(required=False, initial=False)
    search_config = forms.CharField(widget=forms.HiddenInput(), required=False)

    def read(self, row):
        # The titlebar held these two settings before they had a column.
        titlebar = normalize_search_config(
            normalize_titlebar_config(self.context.stored(row, 'titlebar_config', 'titlebar')))
        given = self.context.config.get('search_config') if is_new(row) else row.search_config
        search = normalize_search_config(given or titlebar)
        if search == default_search_config():
            search = titlebar
        return {
            'search_config': _json_dump(search, ensure_ascii=False),
            'titlebar_global_search_mode': search['display_mode'] if search['enabled'] else 'disabled',
            'titlebar_global_search_include_data': search['include_data'],
        }

    def set_up(self):
        text = self.text
        self.name_field(
            'titlebar_global_search_mode', text('form_sys_titlebar_global_search', 'Global search'),
            text('help_sys_titlebar_global_search',
                 'Show a search box in the titlebar to jump to pages, settings, and actions from anywhere.'))
        self.offer(
            'titlebar_global_search_mode',
            ('always', 'bi-search', text('global_search_mode_always', 'Always visible'),
             text('global_search_mode_always_desc', 'Show the search field in the titlebar at all times.')),
            ('icon', 'bi-search-heart', text('global_search_mode_icon', 'Icon, expand on focus'),
             text('global_search_mode_icon_desc', 'Show a search icon that expands into a field on focus.')),
            ('disabled', 'bi-slash-circle', text('global_search_mode_disabled', 'Disabled'),
             text('global_search_mode_disabled_desc', 'Hide global search entirely.')),
        )
        self.name_field(
            'titlebar_global_search_include_data',
            text('form_sys_titlebar_global_search_include_data', 'Include data records in search'),
            text('help_sys_titlebar_global_search_include_data',
                 'When on, global search also matches records the user can view, not just app components (pages, settings, actions).'))

    def draw(self):
        off = self.initial.get('titlebar_global_search_mode', 'icon') == 'disabled'
        return [
            Row(Div(Field('titlebar_global_search_mode'), css_class='col-lg-12'), css_class='g-3 mb-3'),
            Row(
                build_settings_toggle_field(self, 'titlebar_global_search_include_data', css_class='col-lg-12'),
                css_class=f"g-3 mb-3 dlux-global-search-data-field{' d-none' if off else ''}",
                data_global_search_data_field='true',
                aria_hidden='true' if off else 'false',
            ),
            Field('search_config'),
        ]

    def pack(self, cleaned):
        mode = cleaned.get('titlebar_global_search_mode') or 'icon'
        return {'search_config': normalize_search_config({
            'enabled': mode != 'disabled',
            'display_mode': mode if mode != 'disabled' else 'icon',
            'include_data': bool(cleaned.get('titlebar_global_search_include_data')),
        })}
