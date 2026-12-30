"""The Extra Features step: parts of ``extra_config``, each switched off until a site needs it.

The controls of weather and OCR are in ``dlux.forms.weather`` and ``dlux.forms.ocr``.
"""

from types import SimpleNamespace

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.core.exceptions import ValidationError
from django.urls import reverse

from ...system.constants import SYSTEM_APP_CONFIG_NAMESPACE
from ...system.normalizers import (
    SCANLINK_MAX_SITES,
    normalize_entry_clipboard_config,
    normalize_scanlink_origin,
    normalize_scanlink_sites,
)
from ...utils.markup import FinishedHTML
from ..builders import build_settings_toggle_field
from ..ocr import OcrFields, apply_ocr, clean_ocr, configure_ocr_fields, ocr_settings_layout, read_ocr
from ..weather import (
    WeatherFields,
    apply_weather,
    clean_weather,
    configure_weather_fields,
    read_weather,
    weather_settings_layout,
)
from .base import SettingsStep


class ExtrasStep(WeatherFields, OcrFields, SettingsStep):
    slug = 'extras'
    title = 'Extra Features'

    entry_clipboard_enabled = forms.BooleanField(required=False, initial=False)
    # There only once a project calls dlux.pdf.register_pdf_options(); stored under the `dlux.pdf`
    # app namespace, where get_pdf_features() reads them.
    pdf_editing_enabled = forms.BooleanField(required=False, initial=True)
    pdf_history_enabled = forms.BooleanField(required=False, initial=True)
    pdf_max_pages = forms.IntegerField(required=False, min_value=1, max_value=5000)
    pdf_max_source_mb = forms.IntegerField(required=False, min_value=1, max_value=500)
    scanlink_enabled = forms.BooleanField(required=False, initial=False)
    scanlink_sites = forms.CharField(required=False, widget=forms.Textarea(attrs={
        'class': 'form-control glass-input', 'dir': 'ltr', 'rows': 3, 'spellcheck': 'false'}))

    PDF_KEYS = {
        'pdf_editing_enabled': 'editing_enabled',
        'pdf_history_enabled': 'history_enabled',
        'pdf_max_pages': 'max_pages',
        'pdf_max_source_mb': 'max_source_mb',
    }

    def read(self, row):
        from ...pdf import NAMESPACE, get_pdf_features

        extra = row.extra_config or {}
        scanlink = extra.get('scanlink') if isinstance(extra.get('scanlink'), dict) else {}
        given = (extra.get(SYSTEM_APP_CONFIG_NAMESPACE) or {}).get(NAMESPACE) if self._file_sets('extra_config') else None
        pdf = get_pdf_features(given)
        return {
            'entry_clipboard_enabled': normalize_entry_clipboard_config(extra.get('entry_clipboard'))['enabled'],
            **{name: pdf[key] for name, key in ExtrasStep.PDF_KEYS.items()},
            'scanlink_enabled': bool(scanlink.get('enabled', False)),
            'scanlink_sites': '\n'.join(normalize_scanlink_sites(scanlink.get('sites'))),
            **read_weather(row),
            **read_ocr(row),
        }

    def set_up(self):
        from ...pdf import PDF_UNAVAILABLE, pdf_available, pdf_tools_registered

        text = self.text
        self.name_field(
            'entry_clipboard_enabled', text('form_sys_entry_clipboard_enabled', 'Enable entry clipboard'),
            text('help_sys_entry_clipboard_enabled',
                 'Adds a snippet clipboard beside the assisted-entry controls in form headers.'))
        self.name_field(
            'scanlink_enabled', text('form_sys_scanlink_enabled', 'Enable ScanLink scanning'),
            text('help_sys_scanlink_enabled',
                 'Adds a Scan button to file fields, driven by the ScanLink helper installed on each operator '
                 'workstation. Leave this off where the helper is not installed: the browser logs a failed '
                 'connection for every scan attempt.'))
        self.name_field(
            'scanlink_sites', text('form_sys_scanlink_sites', 'Other websites that may use ScanLink'),
            text('help_sys_scanlink_sites',
                 'One address per line, such as https://crm.example.org. This site is always allowed. The first time '
                 'an operator scans here, ScanLink asks them once to allow this site and these websites; later '
                 'changes reach their ScanLink at the next scan.'))
        if not pdf_tools_registered():
            for name in ExtrasStep.PDF_KEYS:
                del self.fields[name]
        else:
            self.name_field('pdf_editing_enabled', text('pdf_option_editing_enabled', 'Enable page editing'))
            self.name_field('pdf_history_enabled', text('pdf_option_history_enabled', 'Enable file history'))
            self.name_field('pdf_max_pages', text('pdf_option_max_pages', 'Maximum editable pages'))
            self.name_field(
                'pdf_max_source_mb', text('pdf_option_max_source_mb', 'Maximum combined PDF size (MB)'))
            if not pdf_available():
                # Locked, so a save keeps the stored choice for when the extra is installed.
                self.fields['pdf_editing_enabled'].disabled = True
                self.fields['pdf_editing_enabled'].help_text = text('pdf_editing_unavailable', PDF_UNAVAILABLE)
        configure_weather_fields(self, self.context.strings)
        configure_ocr_fields(self, self.context.strings)

    def draw(self):
        text, strings = self.text, self.context.strings
        return [
            FinishedHTML("<div class='alert alert-info'>" + text(
                'extras_settings_intro',
                'Optional integrations that stay switched off until a deployment needs them. Each one is inert while '
                'disabled.') + '</div>'),
            self._heading(text('entry_clipboard_title', 'Entry clipboard')),
            build_settings_toggle_field(self, 'entry_clipboard_enabled', css_class='col-12'),
            *(self._pdf_tools() if 'pdf_editing_enabled' in self.fields else ()),
            self._heading(text('scanlink_settings_title', 'ScanLink Scanning')),
            build_settings_toggle_field(self, 'scanlink_enabled', css_class='col-12'),
            Div(Field('scanlink_sites', dir='ltr'), css_class='col-12'),
            FinishedHTML(
                "<div class='dlux-settings-block'>"
                "<button type='button' class='btn btn-outline-primary rounded-pill px-4'"
                f" data-dynamic-modal='{reverse('scanlink_releases_modal')}'"
                f" data-modal-title=\"{text('scanlink_releases_title', 'ScanLink Releases')}\">"
                "<i class='bi bi-box-seam me-1'></i> "
                f"{text('scanlink_manage_releases', 'Manage installers')}</button>"
                "<div class='form-text'>" + text(
                    'scanlink_manage_releases_help',
                    'Publish the installer that workstations download and update from.') + '</div></div>'),
            weather_settings_layout(self, strings),
            ocr_settings_layout(self, strings),
        ]

    def _pdf_tools(self):
        text = self.text
        return [
            self._heading(text('pdf_options_title', 'PDF tools')),
            FinishedHTML("<p class='small text-muted mb-3'>" + text(
                'pdf_options_description', 'Disable tools without removing documents or file history.') + '</p>'),
            Row(
                build_settings_toggle_field(self, 'pdf_editing_enabled', css_class='col-12 col-lg-6'),
                build_settings_toggle_field(self, 'pdf_history_enabled', css_class='col-12 col-lg-6'),
                css_class='g-3 mb-3',
            ),
            Row(
                Div(Field('pdf_max_pages', css_class='form-control'), css_class='col-12 col-lg-6'),
                Div(Field('pdf_max_source_mb', css_class='form-control'), css_class='col-12 col-lg-6'),
                css_class='g-3',
            ),
        ]

    def clean_scanlink_sites(self):
        sites = []
        for line in filter(None, map(str.strip, (self.cleaned_data.get('scanlink_sites') or '').splitlines())):
            origin = normalize_scanlink_origin(line)
            if origin is None:
                raise ValidationError(self.text(
                    'form_sys_scanlink_sites_invalid', '"{value}" is not a website address such as https://crm.example.org.',
                ).format(value=line[:80]))
            if origin not in sites:
                sites.append(origin)
        if len(sites) > SCANLINK_MAX_SITES:
            raise ValidationError(self.text(
                'form_sys_scanlink_sites_too_many', 'List at most {count} websites.').format(count=SCANLINK_MAX_SITES))
        return sites

    def check(self, cleaned):
        clean_weather(self, cleaned)
        clean_ocr(self, cleaned)

    def pack(self, cleaned):
        extra = dict(self.instance.extra_config or {})

        def feature(name):
            return dict(extra[name]) if isinstance(extra.get(name), dict) else {}

        extra['scanlink'] = {
            **feature('scanlink'), 'enabled': bool(cleaned.get('scanlink_enabled')),
            'sites': cleaned.get('scanlink_sites') or [],
        }
        extra['entry_clipboard'] = {
            **normalize_entry_clipboard_config(feature('entry_clipboard')),
            'enabled': bool(cleaned.get('entry_clipboard_enabled')),
        }
        if 'pdf_editing_enabled' in self.fields:
            extra[SYSTEM_APP_CONFIG_NAMESPACE] = self._pack_pdf(cleaned, feature(SYSTEM_APP_CONFIG_NAMESPACE))
        self._extras = SimpleNamespace(extra_config=extra)
        apply_weather(self, self._extras)
        apply_ocr(self, self._extras)
        return {'extra_config': self._extras.extra_config}

    def _pack_pdf(self, cleaned, projects):
        from ...pdf import DEFAULTS, NAMESPACE

        pdf = dict(projects[NAMESPACE]) if isinstance(projects.get(NAMESPACE), dict) else {}
        for name, key in ExtrasStep.PDF_KEYS.items():
            value = cleaned.get(name)
            pdf[key] = bool(value) if key.endswith('_enabled') else pdf.get(key, DEFAULTS[key]) if value is None else value
        return {**projects, NAMESPACE: pdf}

    def finish(self, values, row):
        if row is not None:
            # dlux.ocr.control starts or stops the service once this row is really written.
            row._dlux_ocr_service_request = getattr(self._extras, '_dlux_ocr_service_request', None)
