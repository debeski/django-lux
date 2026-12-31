"""The Branding step: the names of the site, its logo and icon, and the footer.

The images live in a namespace of their own, so the pickers list logos and icons rather than
every photo in the system. They carry no field identity on purpose: without one the upload
endpoint keeps its superuser-only path, which is the right audience for branding.
"""

from pathlib import Path

from crispy_forms.layout import HTML, Div, Field, Row
from django import forms
from django.core.exceptions import SuspiciousFileOperation, ValidationError
from django.template.loader import render_to_string
from django.utils.html import conditional_escape

from ...models.assets import DEFAULT_ASSET_NAMESPACE
from ...system.constants import LAYOUT_FOOTER_TEXT_MAX_LENGTH
from ...system.normalizers import normalize_layout_config
from ...utils import normalize_system_names
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..asset_fields import resolve_asset_selection
from ..assets import AssetPickerField, AssetSelection
from ..builders import build_file_field, build_settings_toggle_field
from .base import SettingsStep, json_value, showable


def chosen_image(form, name, current, row, *, legacy_file=None):
    """The asset the picker ``name`` stands for. Without ``row``, for a preview, an upload is not taken in."""
    return resolve_asset_selection(
        form.cleaned_data.get(name), current, kind='image', namespace=DEFAULT_ASSET_NAMESPACE, legacy_file=legacy_file,
        user=form._user or getattr(form.request, 'user', None), commit=row is not None)


def _is_stored(file):
    try:
        return file.storage.exists(file.name)
    except SuspiciousFileOperation:
        # A path outside the media folder, from a settings file.
        return False


def offer_images(form, *names):
    for name in names:
        widget = form.fields[name].widget
        widget.field_label = form.fields[name].label
        widget.set_asset_choices(form.context.images)


class BrandingStep(SettingsStep):
    slug = 'branding'
    title = 'Branding'

    system_names = forms.CharField(widget=forms.HiddenInput(), required=False)
    logo = AssetPickerField(kind='image', namespace=DEFAULT_ASSET_NAMESPACE)
    favicon = AssetPickerField(kind='image', namespace=DEFAULT_ASSET_NAMESPACE)
    footer_enabled = forms.BooleanField(required=False, initial=True)
    footer_text = forms.CharField(
        required=False, max_length=LAYOUT_FOOTER_TEXT_MAX_LENGTH,
        widget=forms.TextInput(attrs={'class': 'form-control glass-input', 'dir': 'auto'}))
    footer_link_text = forms.CharField(
        required=False, max_length=LAYOUT_FOOTER_TEXT_MAX_LENGTH,
        widget=forms.TextInput(attrs={'class': 'form-control glass-input', 'dir': 'auto'}))
    footer_link_url = forms.CharField(
        required=False, max_length=LAYOUT_FOOTER_TEXT_MAX_LENGTH,
        widget=forms.TextInput(attrs={'class': 'form-control glass-input', 'dir': 'ltr'}))

    FOOTER_KEYS = ('footer_enabled', 'footer_text', 'footer_link_text', 'footer_link_url')

    def read(self, row):
        config = self.context.config
        names = normalize_system_names(row.system_names) or normalize_system_names(
            self.context.project.get('system_names', config.get('system_names', {})))
        layout = normalize_layout_config({
            **{name: config[name] for name in BrandingStep.FOOTER_KEYS if config.get(name) is not None},
            **(row.layout_config or {}),
        })
        return {
            'system_names': _json_dump(names, ensure_ascii=False),
            'logo': row.logo_asset,
            'favicon': row.favicon_asset,
            **{name: layout[name] for name in BrandingStep.FOOTER_KEYS},
        }

    def set_up(self):
        text = self.text
        self.name_field('system_names', text('form_sys_system_names', 'System names'))
        self.name_field(
            'logo', text('form_sys_logo', 'System Logo (Logo)'),
            text('help_sys_logo_asset', 'Choose a reusable image or upload a new system logo.'))
        self.name_field(
            'favicon', text('form_sys_favicon', 'Site Icon (Favicon)'),
            text('help_sys_favicon_asset', 'Choose a reusable image or upload a new site icon.'))
        offer_images(self, 'logo', 'favicon')
        for name in ('logo', 'favicon'):
            # A file from before the image library; the first save takes it in.
            file = getattr(self.instance, name)
            if not self.initial[name] and file and _is_stored(file):
                self.fields[name].widget.legacy_url = file.url
                self.fields[name].widget.legacy_name = Path(file.name).name
        self.name_field(
            'footer_enabled', text('form_sys_footer_enabled', 'Show page footer'),
            text('help_sys_footer_enabled',
                 'Show the faint footer strip at the bottom of every page. Turn off to remove it entirely.'))
        self.name_field(
            'footer_text', text('form_sys_footer_text', 'Footer text'),
            text('help_sys_footer_text',
                 'Optional copyright or short note shown in the faint footer at the bottom of every page. Leave '
                 'blank to show the default "© year · system name" line.'))
        self.name_field(
            'footer_link_text', text('form_sys_footer_link_text', 'Footer link text'),
            text('help_sys_footer_link_text',
                 'Optional label for a link shown after the footer text. Falls back to the URL if left blank.'))
        self.name_field(
            'footer_link_url', text('form_sys_footer_link_url', 'Footer link URL'),
            text('help_sys_footer_link_url',
                 'Optional link beside the footer text (http(s)://, mailto:, or a /relative path). Left blank or '
                 'invalid — no link is shown.'))
        self.fields['footer_text'].widget.attrs['placeholder'] = text(
            'form_sys_footer_text_placeholder', '© 2026 Your Organization · All rights reserved')
        self.fields['footer_link_url'].widget.attrs['placeholder'] = text(
            'form_sys_footer_link_url_placeholder', 'https://example.com')

    def draw(self):
        text, context = self.text, self.context
        names = json_value(self['system_names'].value())
        names = normalize_system_names(names if isinstance(names, dict) else {})
        settings_file = []
        if self.mode == 'setup':
            settings_file = [
                build_file_field('settings_import_file'),
                FinishedHTML(
                    "<div class='dlux-import-error d-none' role='alert' data-settings-import-error></div>"
                    "<div class='dlux-import-busy d-none' data-settings-import-busy>"
                    "<span class='spinner-border spinner-border-sm' aria-hidden='true'></span> "
                    f"{conditional_escape(text('system_setup_import_loading', 'Loading the file…'))}</div>"),
                *([HTML('{% include "dlux/setup/imported_file.html" %}')] if self.imported is not None else []),
            ]
        return [
            *settings_file,
            FinishedHTML(render_to_string('dlux/setup/system_names_editor.html', {
                'language_rows': [
                    {'code': code, 'name': language.get('name', code), 'system_name': names.get(code, '')}
                    for code, language in context.offered_languages.items()
                ],
                'DLUX_STRINGS': context.strings,
            })),
            Field('system_names'),
            Row(
                Div(build_file_field('logo'), css_class='col-md-6'),
                Div(build_file_field('favicon'), css_class='col-md-6'),
                css_class='row',
            ),
            FinishedHTML(f"<hr class='my-4'><h6 class='fw-bold my-3'>{text('footer_settings_title', 'Footer')}</h6>"),
            Row(build_settings_toggle_field(self, 'footer_enabled', css_class='col-12'), css_class='g-3 mb-3'),
            Row(Div(Field('footer_text', dir='auto'), css_class='col-12'), css_class='mb-3'),
            Row(
                Div(Field('footer_link_text', dir='auto'), css_class='col-12 col-lg-6'),
                Div(Field('footer_link_url', dir='ltr'), css_class='col-12 col-lg-6'),
                css_class='mb-3',
            ),
        ]

    def clean_system_names(self):
        data = self.cleaned_data.get('system_names')
        if not data:
            return {}
        names = json_value(data)
        if not isinstance(names, dict):
            raise ValidationError("System names must be a valid JSON object.")
        return normalize_system_names(showable(names))

    def pack(self, cleaned):
        layout = normalize_layout_config(cleaned)
        return {
            'system_names': cleaned.get('system_names', {}),
            'layout_config': {name: layout[name] for name in BrandingStep.FOOTER_KEYS},
        }

    def finish(self, values, row):
        for name in ('logo', 'favicon'):
            chosen = self.cleaned_data.get(name)
            asset = chosen_image(self, name, getattr(values, f'{name}_asset'), row, legacy_file=getattr(values, name))
            setattr(values, f'{name}_asset', asset)
            if asset is not None or isinstance(chosen, AssetSelection) and chosen.clear:
                setattr(values, name, None)
