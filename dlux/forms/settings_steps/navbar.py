"""The Navbar step."""

from crispy_forms.layout import Field, Row
from django import forms
from django.template.loader import render_to_string

from ...system.constants import (
    DEFAULT_NAVBAR_MODE,
    DISCOVERY_PROFILE_NAVBAR,
    NAVBAR_LEVELS,
    NAVBAR_MODE_CHOICES,
    NAVBAR_MODE_VALUES,
)
from ...utils import seed_navbar_config_from_sidebar
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, json_object


class NavbarStep(SettingsStep):
    slug = 'navbar'
    title = 'Navbar'

    navbar_enabled = forms.BooleanField(required=False, initial=False)
    navbar_allow_user_mode_override = forms.BooleanField(required=False, initial=True)
    navbar_default_mode = forms.ChoiceField(
        required=False, choices=NAVBAR_MODE_CHOICES, initial=DEFAULT_NAVBAR_MODE)
    navbar_config = forms.CharField(widget=forms.HiddenInput(), required=False)

    def read(self, row):
        from ...discovery import sanitize_navbar_config

        navbar = sanitize_navbar_config(self.context.stored(row, 'navbar_config', 'navbar'))
        if self.mode == 'setup' and not row.is_configured and not self._file_sets('navbar_config'):
            navbar = seed_navbar_config_from_sidebar(
                navbar, self.context.sidebar, lang_code=self.context.default_language)
        return {
            'navbar_config': _json_dump(navbar, ensure_ascii=False),
            'navbar_enabled': bool(navbar.get('enabled', False)),
            'navbar_default_mode': navbar.get('default_mode', DEFAULT_NAVBAR_MODE),
            'navbar_allow_user_mode_override': bool(navbar.get('allow_user_mode_override', True)),
        }

    def set_up(self):
        text = self.text
        self.name_field('navbar_config', text('form_sys_navbar'))
        self.name_field('navbar_enabled', text('form_sys_navbar_enabled'), text('help_sys_navbar_enabled'))
        self.name_field(
            'navbar_allow_user_mode_override',
            text('form_sys_navbar_allow_user_mode_override'), text('help_sys_navbar_allow_user_mode_override'))
        self.name_field('navbar_default_mode', text('form_sys_navbar_default_mode'), text('help_sys_navbar_default_mode'))
        self.offer(
            'navbar_default_mode',
            ('hierarchy', 'bi-diagram-3', text('navbar_mode_hierarchy'), text('navbar_mode_hierarchy_desc')),
            ('history', 'bi-clock-history', text('navbar_mode_history'), text('navbar_mode_history_desc')),
        )

    def draw(self):
        from ...discovery import discover_routes_for

        text, context = self.text, self.context
        on = self.initial.get('navbar_enabled', False)
        # The hierarchy also takes pages that need the id of a record, as parents and children.
        catalog = discover_routes_for(
            DISCOVERY_PROFILE_NAVBAR, lang_code=context.shown_language, include_system_items=True)
        return [
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('navbar_settings_title')}</h6>"),
            Row(build_settings_toggle_field(self, 'navbar_enabled', css_class='col-lg-12'), css_class='g-3 mb-3'),
            FinishedHTML(
                f"<div class='dlux-dependent-settings dlux-navbar-dependent-settings{'' if on else ' is-disabled'}' "
                f"aria-disabled='{'false' if on else 'true'}' data-navbar-dependent>"),
            Row(
                build_settings_toggle_field(self, 'navbar_allow_user_mode_override', css_class='col-lg-12'),
                css_class='g-3 mb-3',
            ),
            Field('navbar_default_mode'),
            FinishedHTML(render_to_string('dlux/setup/navbar_builder.html', {
                'navbar_catalog_json': _json_dump(catalog, ensure_ascii=False),
                'navbar_config_json': self.initial['navbar_config'],
                'sidebar_config_json': _json_dump(context.sidebar, ensure_ascii=False) if self.mode == 'setup' else '',
                'languages_json': _json_dump(context.offered_languages, ensure_ascii=False),
                'navbar_levels': NAVBAR_LEVELS,
                'mode': self.mode,
                'DLUX_STRINGS': context.strings,
            })),
            FinishedHTML('</div>'),
            Field('navbar_config'),
        ]

    def clean_navbar_config(self):
        from ...discovery import sanitize_navbar_config

        return sanitize_navbar_config(json_object(self.cleaned_data.get('navbar_config')))

    def pack(self, cleaned):
        from ...discovery import sanitize_navbar_config

        if 'navbar_config' not in cleaned:
            return {}
        navbar = {**cleaned['navbar_config'], 'enabled': bool(cleaned.get('navbar_enabled'))}
        # Switched off, its controls are greyed out and not posted: what they hold stays.
        if navbar['enabled']:
            mode = cleaned.get('navbar_default_mode')
            navbar['default_mode'] = mode if mode in NAVBAR_MODE_VALUES else DEFAULT_NAVBAR_MODE
            navbar['allow_user_mode_override'] = bool(cleaned.get('navbar_allow_user_mode_override'))
        return {'navbar_config': sanitize_navbar_config(navbar)}
