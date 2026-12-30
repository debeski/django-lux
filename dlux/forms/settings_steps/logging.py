"""The Logging step: one editor that writes ``log_config``."""

from crispy_forms.layout import Field
from django import forms
from django.template.loader import render_to_string

from ...system.normalizers import normalize_log_config
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from .base import SettingsStep, json_object


class LoggingStep(SettingsStep):
    slug = 'logging'
    title = 'Logging'

    log_config = forms.CharField(widget=forms.HiddenInput(), required=False)

    def read(self, row):
        return {'log_config': _json_dump(
            normalize_log_config(self.context.stored(row, 'log_config', 'log')), ensure_ascii=False)}

    def set_up(self):
        self.name_field('log_config', self.text('form_sys_log', 'Logging Configuration'))

    def draw(self):
        from ...discovery import build_log_model_catalog

        text = self.text
        named = {
            'create': text('action_create', 'Create'),
            'update': text('action_update', 'Update'),
            'delete': text('action_delete', 'Delete'),
        }
        models = build_log_model_catalog()
        for item in (*models['user'], *models['system']):
            item['display_actions'] = [
                {'key': key, 'label': named.get(key) or text(f'action_{key}', key.replace('_', ' ').title())}
                for key in item.get('actions') or tuple(named)
            ]
        stored = self.initial['log_config']
        events = normalize_log_config(json_object(stored)).get('audit', {}).get('events', {})
        return [
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('log_settings_title', 'Activity Logging')}</h6>"),
            FinishedHTML(render_to_string('dlux/setup/log_builder.html', {
                'log_config_json': stored,
                'sections': [
                    {'key': 'user', 'title': text('form_sys_log_user', 'User activity (project)'), 'models': models['user']},
                    {'key': 'system', 'title': text('form_sys_log_system', 'System activity (dlux)'), 'models': models['system']},
                ],
                'actions': [{'key': key, 'label': label} for key, label in named.items()],
                'audit_events': [
                    {'key': key, 'label': text(f'form_sys_log_audit_{key}', key.replace('_', ' ').title())}
                    for key in events
                ],
                'DLUX_STRINGS': self.context.strings,
            })),
            Field('log_config'),
        ]

    def clean_log_config(self):
        return normalize_log_config(json_object(self.cleaned_data.get('log_config')))

    def pack(self, cleaned):
        return {'log_config': cleaned['log_config']} if 'log_config' in cleaned else {}
