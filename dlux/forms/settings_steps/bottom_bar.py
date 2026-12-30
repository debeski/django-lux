"""The Bottom Bar step: ``bottom_bar_config``, its choices as fields and its own list through an editor."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.template.loader import render_to_string

from ...system.constants import (
    BOTTOM_BAR_BESIDE,
    BOTTOM_BAR_FROM_SIDEBAR,
    BOTTOM_BAR_MAX_ENTRIES,
    BOTTOM_BAR_MODE_VALUES,
    BOTTOM_BAR_OWN_LIST,
    BOTTOM_BAR_PLACES_VALUES,
    BOTTOM_BAR_REPLACE,
    BOTTOM_BAR_SOURCE_VALUES,
    DEFAULT_BOTTOM_BAR_PLACES,
    DISCOVERY_PROFILE_BOTTOM_BAR,
)
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, json_object


def _choices(values):
    return [(str(value), str(value)) for value in values]


class BottomBarStep(SettingsStep):
    slug = 'bottom_bar'
    title = 'Bottom Bar'

    bottom_bar_enabled = forms.BooleanField(required=False, initial=False)
    bottom_bar_mode = forms.ChoiceField(
        required=False, choices=_choices(BOTTOM_BAR_MODE_VALUES), initial=BOTTOM_BAR_BESIDE)
    bottom_bar_places = forms.ChoiceField(
        required=False, choices=_choices(BOTTOM_BAR_PLACES_VALUES), initial=str(DEFAULT_BOTTOM_BAR_PLACES))
    bottom_bar_source = forms.ChoiceField(
        required=False, choices=_choices(BOTTOM_BAR_SOURCE_VALUES), initial=BOTTOM_BAR_FROM_SIDEBAR)
    bottom_bar_config = forms.CharField(widget=forms.HiddenInput(), required=False)

    def read(self, row):
        from ...discovery import sanitize_bottom_bar_config

        bar = sanitize_bottom_bar_config(self.context.stored(row, 'bottom_bar_config', 'bottom_bar_config'))
        return {
            'bottom_bar_enabled': bar['enabled'],
            'bottom_bar_mode': bar['mode'],
            'bottom_bar_places': str(bar['places']),
            'bottom_bar_source': bar['source'],
            'bottom_bar_config': _json_dump(bar, ensure_ascii=False),
        }

    def set_up(self):
        text = self.text
        for name in ('bottom_bar_enabled', 'bottom_bar_mode', 'bottom_bar_places', 'bottom_bar_source'):
            self.name_field(name, text(f'form_sys_{name}'), text(f'help_sys_{name}'))
        self.name_field('bottom_bar_config', text('form_sys_bottom_bar_config'))
        self.offer(
            'bottom_bar_mode',
            (BOTTOM_BAR_BESIDE, 'bi-layout-sidebar-inset', text('bottom_bar_beside'), text('bottom_bar_beside_desc')),
            (BOTTOM_BAR_REPLACE, 'bi-phone', text('bottom_bar_replace'), text('bottom_bar_replace_desc')),
        )
        self.offer('bottom_bar_places', *((str(places), str(places), str(places)) for places in BOTTOM_BAR_PLACES_VALUES))
        self.offer(
            'bottom_bar_source',
            (BOTTOM_BAR_FROM_SIDEBAR, 'bi-list-ul', text('bottom_bar_from_sidebar'), text('bottom_bar_from_sidebar_desc')),
            (BOTTOM_BAR_OWN_LIST, 'bi-pencil-square', text('bottom_bar_own_list'), text('bottom_bar_own_list_desc')),
        )

    def draw(self):
        on = self.initial['bottom_bar_enabled']
        return [
            self._heading(self.text('system_settings_bottom_bar')),
            Row(build_settings_toggle_field(self, 'bottom_bar_enabled', css_class='col-lg-12'), css_class='g-3 mb-3'),
            Div(
                Row(
                    Div(Field('bottom_bar_mode'), css_class='col-lg-6'),
                    Div(Field('bottom_bar_source'), css_class='col-lg-6'),
                    Div(Field('bottom_bar_places'), css_class='col-lg-6'),
                ),
                FinishedHTML(render_to_string('dlux/setup/bottom_bar_builder.html', self._bottom_bar_editor())),
                **self._needs(on, '', data_bottom_bar_dependent='true'),
            ),
            Field('bottom_bar_config'),
        ]

    def _bottom_bar_editor(self):
        from ...discovery import discover_routes_for, undrawn_route_names

        context = self.context
        catalog = discover_routes_for(
            DISCOVERY_PROFILE_BOTTOM_BAR, lang_code=context.shown_language, include_system_items=True)
        bar = json_object(self.initial['bottom_bar_config'])
        return {
            'catalog_json': _json_dump(catalog, ensure_ascii=False),
            'undrawn_json': _json_dump(sorted(
                undrawn_route_names(bar, context.shown_language, DISCOVERY_PROFILE_BOTTOM_BAR))),
            'sidebar_json': _json_dump(context.sidebar, ensure_ascii=False),
            'languages_json': _json_dump(context.offered_languages, ensure_ascii=False),
            'own_list': bar.get('source') == BOTTOM_BAR_OWN_LIST,
            'most': BOTTOM_BAR_MAX_ENTRIES,
            'full_text': self.text('bottom_bar_full').replace('{most}', str(BOTTOM_BAR_MAX_ENTRIES)),
            'mode': self.mode,
            'DLUX_STRINGS': context.strings,
        }

    def clean_bottom_bar_config(self):
        from ...discovery import sanitize_bottom_bar_config

        return sanitize_bottom_bar_config(json_object(self.cleaned_data.get('bottom_bar_config')))

    def pack(self, cleaned):
        from ...discovery import sanitize_bottom_bar_config

        if 'bottom_bar_config' not in cleaned:
            return {}
        bar = {**cleaned['bottom_bar_config'], 'enabled': bool(cleaned.get('bottom_bar_enabled'))}
        # Switched off, its controls are greyed out and not posted: what they hold stays.
        if bar['enabled']:
            bar.update({key: cleaned.get(f'bottom_bar_{key}') for key in ('mode', 'places', 'source')})
        return {'bottom_bar_config': sanitize_bottom_bar_config(bar)}
