"""The Sidebar step: ``sidebar_config``, its switches as fields and its entries through an editor."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string

from ...system.constants import (
    DEFAULT_SIDEBAR_COLLAPSE_MODE,
    DEFAULT_SIDEBAR_TOGGLE_ICON,
    DEFAULT_SIDEBAR_TOGGLE_POSITION,
    SIDEBAR_AUDIENCE_EVERYONE,
    SIDEBAR_AUDIENCE_VALUES,
    SIDEBAR_COLLAPSE_MODE_CHOICES,
    SIDEBAR_DENSITY_CHOICES,
    SIDEBAR_TOGGLE_DIRECTIONAL_ICONS,
    SIDEBAR_TOGGLE_ICON_MAX_LENGTH,
    SIDEBAR_TOGGLE_POSITION_VALUES,
)
from ...system.normalizers import normalize_sidebar_behavior, normalize_sidebar_toggle_icon
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .appearance import theme_choice
from .base import SettingsStep, json_object


class SidebarStep(SettingsStep):
    slug = 'sidebar'
    title = 'Sidebar'

    sidebar_enabled = forms.BooleanField(required=False, initial=True)
    sidebar_accent_edge = forms.BooleanField(required=False, initial=False)
    sidebar_enable_reorder = forms.BooleanField(required=False, initial=True)
    sidebar_enable_toolbar = forms.BooleanField(required=False, initial=True)
    sidebar_show_icons = forms.BooleanField(required=False, initial=True)
    sidebar_show_notification_badges = forms.BooleanField(required=False, initial=True)
    sidebar_density = forms.ChoiceField(
        required=False, choices=SIDEBAR_DENSITY_CHOICES, widget=forms.HiddenInput())
    sidebar_allow_user_density = forms.BooleanField(required=False, initial=True)
    sidebar_collapse_mode = forms.ChoiceField(
        required=False, choices=SIDEBAR_COLLAPSE_MODE_CHOICES, initial=DEFAULT_SIDEBAR_COLLAPSE_MODE)
    sidebar_audience = forms.ChoiceField(
        required=False, choices=[(value, value) for value in SIDEBAR_AUDIENCE_VALUES], initial=SIDEBAR_AUDIENCE_EVERYONE)
    sidebar_toggle_position = forms.ChoiceField(
        required=False, choices=[(value, value) for value in SIDEBAR_TOGGLE_POSITION_VALUES],
        initial=DEFAULT_SIDEBAR_TOGGLE_POSITION)
    sidebar_toggle_icon = forms.CharField(
        required=False, initial=DEFAULT_SIDEBAR_TOGGLE_ICON, max_length=SIDEBAR_TOGGLE_ICON_MAX_LENGTH,
        widget=forms.HiddenInput())
    sidebar_config = forms.CharField(widget=forms.HiddenInput(), required=False)

    # The key of ``sidebar_config`` behind each field.
    SIDEBAR_KEYS = {
        'sidebar_enabled': 'enabled',
        'sidebar_accent_edge': 'accent_edge',
        'sidebar_enable_reorder': 'enable_reorder',
        'sidebar_enable_toolbar': 'show_toolbar',
        'sidebar_show_icons': 'show_icons',
        'sidebar_show_notification_badges': 'show_notification_badges',
        'sidebar_density': 'density',
        'sidebar_allow_user_density': 'allow_user_density',
        'sidebar_collapse_mode': 'collapse_mode',
        'sidebar_audience': 'audience',
        'sidebar_toggle_position': 'toggle_position',
        'sidebar_toggle_icon': 'toggle_icon',
    }

    def read(self, row):
        sidebar = self.context.sidebar_of(row)
        behavior = normalize_sidebar_behavior(sidebar)
        return {
            **{name: behavior[key] for name, key in SidebarStep.SIDEBAR_KEYS.items()},
            'sidebar_config': _json_dump(sidebar, ensure_ascii=False),
        }

    def set_up(self):
        text = self.text
        self.name_field('sidebar_config', text('form_sys_sidebar', 'Sidebar Configuration'))
        self.name_field(
            'sidebar_enabled', text('form_sys_sidebar_enabled', 'Enable sidebar'),
            text('help_sys_sidebar_enabled',
                 'Show the runtime sidebar. When disabled, content expands and sidebar toolbar controls are ignored.'))
        self.name_field(
            'sidebar_accent_edge', text('form_sys_sidebar_accent_edge', 'Sidebar accent edge'),
            text('help_sys_sidebar_accent_edge',
                 'Use the active theme color on the sidebar edge facing the page content.'))
        self.name_field(
            'sidebar_enable_reorder', text('form_sys_sidebar_enable_reorder', 'Enable sidebar reorder'),
            text('help_sys_sidebar_enable_reorder',
                 'Show the quick reorder control in the sidebar toolbar so users can rearrange sidebar items from '
                 'the UI.'))
        self.name_field(
            'sidebar_enable_toolbar', text('form_sys_sidebar_enable_toolbar', 'Enable sidebar toolbar'),
            text('help_sys_sidebar_enable_toolbar',
                 'Show the sidebar toolbar that contains the quick theme picker, the density picker and the reorder '
                 'toggle.'))
        self.name_field(
            'sidebar_show_icons', text('form_sys_sidebar_show_icons', 'Show sidebar icons'),
            text('help_sys_sidebar_show_icons',
                 'Show icons beside sidebar items and folders in the expanded sidebar.'))
        self.name_field(
            'sidebar_show_notification_badges',
            text('form_sys_sidebar_show_notification_badges', 'Show notification badges in sidebar'),
            text('help_sys_sidebar_show_notification_badges',
                 'Show unread notification counters beside model-backed sidebar sections and their groups.'))
        self.name_field(
            'sidebar_density', text('form_sys_sidebar_density', 'Sidebar density'),
            text('help_sys_sidebar_density', 'Choose the default row density for the sidebar.'))
        self.offer(
            'sidebar_density',
            ('dense', 'bi-list-ul', text('table_density_dense', 'Dense'),
             text('sidebar_density_dense_desc', 'Tighter rows and spacing for a denser sidebar.')),
            ('balanced', 'bi-layout-sidebar-inset', text('table_density_balanced', 'Balanced'),
             text('sidebar_density_balanced_desc', 'The default balance between density and readability.')),
            ('roomy', 'bi-distribute-vertical', text('table_density_roomy', 'Roomy'),
             text('sidebar_density_roomy_desc', 'Larger row height and spacing for a more relaxed sidebar.')),
        )
        self.name_field(
            'sidebar_allow_user_density',
            text('form_sys_sidebar_allow_user_density', 'Allow user sidebar density override'),
            text('help_sys_sidebar_allow_user_density',
                 'Allow users to change sidebar density from the sidebar toolbar at runtime.'))
        self.name_field(
            'sidebar_audience', text('form_sys_sidebar_audience', 'Show the sidebar to'),
            text('help_sys_sidebar_audience',
                 'Everyone, or only staff and superusers. Standard users without it still reach their pages through '
                 'links, dashboards and search.'))
        self.offer(
            'sidebar_audience',
            ('everyone', 'bi-people', text('sidebar_audience_everyone', 'Everyone'),
             text('sidebar_audience_everyone_desc', 'Every signed-in user.')),
            ('staff', 'bi-person-badge', text('sidebar_audience_staff', 'Staff only'),
             text('sidebar_audience_staff_desc', 'Staff and superusers. Standard users work without it.')),
        )
        self.name_field(
            'sidebar_collapse_mode', text('form_sys_sidebar_collapse_mode', 'Desktop collapse mode'),
            text('help_sys_sidebar_collapse_mode', 'Choose how the sidebar behaves when collapsed on large screens.'))
        self.offer(
            'sidebar_collapse_mode',
            ('icons', 'bi-layout-sidebar-inset', text('sidebar_collapse_icons', 'Icons only'),
             text('sidebar_collapse_icons_desc', 'Collapse to an icon rail on desktop.')),
            ('hidden', 'bi-eye-slash', text('sidebar_collapse_hidden', 'Hide completely'),
             text('sidebar_collapse_hidden_desc', 'Collapse to a fully hidden desktop sidebar.')),
            ('locked_expanded', 'bi-lock', text('sidebar_collapse_locked_expanded', 'Always expanded'),
             text('sidebar_collapse_locked_expanded_desc', 'Disable desktop collapsing and keep the sidebar open.')),
        )
        self.name_field(
            'sidebar_toggle_position', text('form_sys_sidebar_toggle_position', 'Place of the sidebar toggle'),
            text('help_sys_sidebar_toggle_position',
                 'Where the sidebar is opened and closed on wide screens. Below 1100 pixels the button is always in '
                 'the titlebar.'))
        self.offer(
            'sidebar_toggle_position',
            ('titlebar', 'bi-window', text('sidebar_toggle_in_titlebar', 'In the titlebar'),
             text('sidebar_toggle_in_titlebar_desc', 'The button at the start of the titlebar.')),
            ('sidebar', 'bi-layout-sidebar', text('sidebar_toggle_on_sidebar', 'On the sidebar'),
             text('sidebar_toggle_on_sidebar_desc', "A small tab at the lower end of the sidebar's edge.")),
        )
        self.name_field(
            'sidebar_toggle_icon', text('form_sys_sidebar_toggle_icon', 'Sidebar toggle icon'),
            text('help_sys_sidebar_toggle_icon',
                 'Choose the icon shown on the titlebar button that opens and closes the sidebar.'))

    def draw(self):
        text, initial, context = self.text, self.initial, self.context
        toggle_icon = self.fields['sidebar_toggle_icon']
        # Always expanded, the sidebar has no toggle on a wide screen.
        has_toggle = initial['sidebar_enabled'] and initial['sidebar_collapse_mode'] != 'locked_expanded'

        def note(attribute, shown, message):
            return FinishedHTML(
                f"<div class='alert alert-warning small dlux-settings-block{'' if shown else ' d-none'}' {attribute}>"
                f"{message}</div>")

        return [
            Row(build_settings_toggle_field(self, 'sidebar_enabled', css_class='col-lg-12'), css_class='g-3 mb-3'),
            note('data-sidebar-disabled-note', not initial['sidebar_enabled'], text(
                'sidebar_disabled_navigation_note',
                'Disabling the sidebar can leave the app without built-in navigation. You will need to rely on '
                'dashboards and modals, or add your own back buttons and navigation entries in forms, lists, and '
                'dashboards.')),
            FinishedHTML("<div class='dlux-sidebar-dependent-settings' data-sidebar-dependent>"),
            Row(
                build_settings_toggle_field(self, 'sidebar_enable_reorder', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'sidebar_enable_toolbar', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'sidebar_allow_user_density', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'sidebar_show_icons', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'sidebar_accent_edge', css_class='col-lg-6'),
                build_settings_toggle_field(self, 'sidebar_show_notification_badges', css_class='col-lg-6'),
                css_class='g-3 mb-3',
            ),
            note('data-sidebar-toolbar-note', not initial['sidebar_enable_toolbar'], text(
                'sidebar_toolbar_disable_note',
                'Without the toolbar nobody can reorder the sidebar or change its density from the page. A theme '
                'picker that stood there moves to the titlebar.')),
            Row(
                Div(Field('sidebar_audience'), css_class='col-lg-6'),
                Div(Field('sidebar_density'), css_class='col-lg-6'),
                Div(Field('sidebar_collapse_mode'), css_class='col-lg-6'),
                Div(Field('sidebar_toggle_position'),
                    **self._needs(has_toggle, 'col-lg-6', data_sidebar_toggle_position='true')),
            ),
            Row(
                Div(FinishedHTML(render_to_string('dlux/helpers/icon_picker.html', {
                    'field_name': 'sidebar_toggle_icon',
                    'label': toggle_icon.label,
                    'help_text': toggle_icon.help_text,
                    'current_icon': initial['sidebar_toggle_icon'],
                    'default_icon': DEFAULT_SIDEBAR_TOGGLE_ICON,
                    # The live preview reads the icons that are mirrored off the element.
                    'directional_icons': ' '.join(SIDEBAR_TOGGLE_DIRECTIONAL_ICONS),
                    'inline': False,
                    'disabled': not has_toggle,
                    'mode': self.mode,
                    'DLUX_STRINGS': context.strings,
                })), css_class='col-lg-12'),
                css_class='g-3 mb-3',
            ),
            FinishedHTML(render_to_string('dlux/setup/sidebar_builder.html', self._sidebar_editor())),
            FinishedHTML('</div>'),
            Field('sidebar_config'),
            Field('sidebar_toggle_icon'),
        ]

    def _sidebar_editor(self):
        from ...discovery import discover_sidebar_catalog, undrawn_route_names

        context = self.context
        catalog = discover_sidebar_catalog(lang_code=context.shown_language, include_system_items=True)
        return {
            'sidebar_catalog': catalog,
            'sidebar_catalog_json': _json_dump(catalog, ensure_ascii=False),
            'sidebar_catalog_fallback_json': _json_dump(
                discover_sidebar_catalog(lang_code='en', include_system_items=True), ensure_ascii=False),
            'sidebar_undrawn_json': _json_dump(sorted(undrawn_route_names(context.sidebar, context.shown_language))),
            'sidebar_config_json': _json_dump(self.initial['sidebar_config'], ensure_ascii=False),
            'languages_json': _json_dump(context.offered_languages, ensure_ascii=False),
            'mode': self.mode,
            'DLUX_STRINGS': context.strings,
        }

    def step_data(self):
        themes = theme_choice(self.context, self.instance)
        return {
            'reads': {'allow_user_theme_override': themes['allow_user_theme_override']},
            'data_dlux_allowed_theme_count': len(themes['allowed_themes']),
            'data_dlux_theme_picker_location': themes['theme_picker_location'],
        }

    def clean_sidebar_config(self):
        from ...discovery import sanitize_sidebar_config

        sidebar = json_object(self.cleaned_data.get('sidebar_config'))
        if not isinstance(sidebar.get('entries', []), list):
            raise ValidationError(self.text(
                'error_sys_editor_unreadable', 'These settings arrived unreadable. Reload the page and try again.'))
        return sanitize_sidebar_config({**sidebar, 'home_url_name': None}, allow_system_items=True)

    def clean_sidebar_toggle_position(self):
        return self.posted_or_stored('sidebar_toggle_position')

    def clean_sidebar_toggle_icon(self):
        # Written into a class attribute, so an unknown shape falls back to the default.
        return normalize_sidebar_toggle_icon(self.cleaned_data.get('sidebar_toggle_icon'))

    def pack(self, cleaned):
        if 'sidebar_config' not in cleaned:
            return {}
        sidebar = {
            **cleaned['sidebar_config'],
            'enabled': bool(cleaned.get('sidebar_enabled')),
            'accent_edge': bool(cleaned.get('sidebar_accent_edge')),
        }
        # Switched off, its other controls are greyed out and not posted: what they hold stays.
        if sidebar['enabled']:
            sidebar.update({
                key: cleaned.get(name) for name, key in SidebarStep.SIDEBAR_KEYS.items() if name in cleaned})
        return {'sidebar_config': {**normalize_sidebar_behavior(sidebar), 'home_url_name': None}}
