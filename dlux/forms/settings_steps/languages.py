"""The Languages step: which languages the site offers, and its own texts over the shipped ones."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.template.loader import render_to_string

from ...system.normalizers import normalize_language_catalog, normalize_language_config
from ...translations import build_translation_matrix_groups, discover_translation_languages, translation_table_data
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, json_object, json_value
from .context import is_new


class LanguagesStep(SettingsStep):
    slug = 'languages'
    title = 'Languages'

    default_language = forms.CharField(required=True, widget=forms.HiddenInput())
    allow_user_language_override = forms.BooleanField(required=False, initial=True)
    languages = forms.CharField(widget=forms.HiddenInput(), required=False)
    translations_override = forms.CharField(widget=forms.HiddenInput(), required=False)

    def read(self, row):
        context = self.context
        given = context.config if is_new(row) else row.language_config or {}
        return {
            'default_language': LanguagesStep.offered(
                context.offered_languages, row.default_language or context.config.get('default_language', 'en')),
            'allow_user_language_override': bool(given.get('allow_user_language_override', True)),
            'languages': _json_dump(context.offered_languages, ensure_ascii=False),
            'translations_override': _json_dump(
                row.translations_override if row.pk and isinstance(row.translations_override, dict) else {},
                ensure_ascii=False, indent=2),
        }

    @staticmethod
    def offered(languages, code):
        """``code`` where the site offers it, else English or the first language."""
        code = str(code or '').strip().lower().replace('_', '-')
        return code if code in languages else 'en' if 'en' in languages else next(iter(languages), 'en')

    def set_up(self):
        text = self.text
        self.name_field('default_language', text('form_sys_default_lang', 'Default Language'))
        self.name_field(
            'allow_user_language_override',
            text('form_sys_allow_user_language_override', 'Allow user language override'),
            text('help_sys_allow_user_language_override',
                 'Allow users to change their display language from Options. When disabled, the system default '
                 'language is enforced.'))
        self.name_field('languages', text('form_sys_languages', 'Available languages'))
        self.name_field('translations_override', text('form_sys_translations', 'Translation overrides'))

    def draw(self):
        context, strings = self.context, self.context.strings
        languages = context.offered_languages
        overrides = json_value(self['translations_override'].value())
        overrides = overrides if isinstance(overrides, dict) else {}
        return [
            Row(
                Div(Field('default_language'), css_class='d-none'),
                build_settings_toggle_field(self, 'allow_user_language_override', css_class='col-lg-12'),
                css_class='mb-3',
            ),
            FinishedHTML(render_to_string('dlux/setup/language_catalog_editor.html', {
                'language_rows': [
                    {
                        'code': code,
                        'name': language.get('name', code),
                        'dir': language.get('dir', 'ltr'),
                        'flag': language.get('flag', ''),
                    }
                    for code, language in languages.items()
                ],
                'default_language': LanguagesStep.offered(languages, self['default_language'].value()),
                'suggested_languages': [
                    code for code in discover_translation_languages(context.config.get('translations', {}), overrides)
                    if code not in languages
                ],
                'DLUX_STRINGS': strings,
            })),
            FinishedHTML(render_to_string(
                'dlux/setup/translation_matrix_editor.html', self._translation_table(languages, overrides))),
            Field('languages'),
            Field('translations_override'),
        ]

    def _translation_table(self, languages, overrides):
        text = self.text
        groups = build_translation_matrix_groups(languages, overrides)
        for group in groups:
            if group.get('id') == 'project':
                group['label'] = text('translation_matrix_group_project', group.get('label') or 'Project translations')
            elif group.get('id') == 'runtime':
                group['label'] = text('translation_matrix_group_runtime', group.get('label') or 'Settings overrides')
        table = translation_table_data(languages, groups)
        table['source_labels'] = {source: text(f'translation_matrix_source_{source}', source) for source in table['sources']}
        return {'translation_groups': groups, 'translation_table': table, 'DLUX_STRINGS': self.context.strings}

    def clean_languages(self):
        return normalize_language_catalog(json_object(self.cleaned_data.get('languages')))

    def clean_default_language(self):
        return str(self.cleaned_data.get('default_language') or 'en').strip().lower().replace('_', '-')

    def clean_translations_override(self):
        found = {}
        for language, texts in json_object(self.cleaned_data.get('translations_override')).items():
            texts = {
                str(key): str(value or '').strip()
                for key, value in (texts.items() if isinstance(texts, dict) else ()) if key and str(value or '').strip()
            }
            if texts:
                found[str(language).split('-')[0].lower()] = texts
        return found

    def pack(self, cleaned):
        return {
            'default_language': cleaned.get('default_language') or 'en',
            'language_config': normalize_language_config(cleaned),
        }
