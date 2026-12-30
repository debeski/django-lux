"""The Backups step."""

import re

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.core.exceptions import ValidationError

from ...system.media_folders import backup_folder_is_public
from ...system.normalizers import normalize_backup_config
from ...utils.markup import FinishedHTML
from .._shared import _json_dump
from ..builders import build_settings_toggle_field
from .base import SettingsStep, json_object


class BackupsStep(SettingsStep):
    slug = 'backups'
    title = 'Backups'

    backup_config = forms.CharField(widget=forms.HiddenInput(), required=False)
    backup_scheduled_enabled = forms.BooleanField(required=False, initial=False)
    backup_schedule_interval_hours = forms.IntegerField(required=False, min_value=1, max_value=8760, initial=24)
    backup_retention_days = forms.IntegerField(required=False, min_value=0, max_value=3650, initial=0)
    backup_max_backups_to_keep = forms.IntegerField(required=False, min_value=0, max_value=10000, initial=0)
    backup_auto_export_target = forms.CharField(required=False, max_length=180, initial='dlux_backups')
    backup_incremental_enabled = forms.BooleanField(required=False, initial=False)
    backup_full_every_days = forms.IntegerField(required=False, min_value=1, max_value=365, initial=7)
    backup_max_chain_length = forms.IntegerField(required=False, min_value=1, max_value=500, initial=24)
    backup_auto_retry_enabled = forms.BooleanField(required=False, initial=True)
    backup_stall_timeout_minutes = forms.IntegerField(required=False, min_value=2, max_value=1440, initial=30)
    backup_max_attempts = forms.IntegerField(required=False, min_value=1, max_value=10, initial=3)
    backup_retry_delay_minutes = forms.IntegerField(required=False, min_value=0, max_value=1440, initial=5)

    # Each has a field of its own, `backup_<key>`.
    BACKUP_KEYS = (
        'scheduled_enabled', 'schedule_interval_hours', 'retention_days', 'max_backups_to_keep', 'auto_export_target',
        'incremental_enabled', 'full_every_days', 'max_chain_length', 'auto_retry_enabled', 'stall_timeout_minutes',
        'max_attempts', 'retry_delay_minutes',
    )

    def read(self, row):
        config = self.context.config
        backup = normalize_backup_config(row.backup_config or config.get('backup_config') or config.get('backup') or {})
        return {
            'backup_config': _json_dump(backup, ensure_ascii=False),
            **{f'backup_{key}': backup[key] for key in BackupsStep.BACKUP_KEYS},
        }

    def set_up(self):
        text = self.text
        self.name_field('backup_config', text('form_sys_backup', 'Backup Configuration'))
        self.name_field(
            'backup_scheduled_enabled', text('form_sys_backup_scheduled_enabled', 'Enable scheduled backups'),
            text('help_sys_backup_scheduled_enabled', 'Create full encrypted system backups automatically on the task worker\'s schedule.'))
        self.name_field(
            'backup_schedule_interval_hours', text('form_sys_backup_schedule_interval_hours', 'Backup interval (hours)'),
            text('help_sys_backup_schedule_interval_hours', 'How often a scheduled backup becomes due. The scheduler checks every 15 minutes.'))
        self.name_field(
            'backup_retention_days', text('form_sys_backup_retention_days', 'Retention age (days)'),
            text('help_sys_backup_retention_days', 'Delete completed backups older than this many days. Use 0 to keep them indefinitely.'))
        self.name_field(
            'backup_max_backups_to_keep', text('form_sys_backup_max_backups_to_keep', 'Maximum backups to keep'),
            text('help_sys_backup_max_backups_to_keep', 'Keep only this many of the newest completed backups of each kind: scheduled, manual, and made before an update. Up to three times this number can therefore stay on the disk. A full backup and its increments count as one. Use 0 for no count limit.'))
        self.name_field(
            'backup_auto_export_target', text('form_sys_backup_auto_export_target', 'Automatic export target'),
            text('help_sys_backup_auto_export_target', 'Storage-relative folder in Django default storage, for example dlux_backups or backups/system. Never a public folder: public/, branding, managed images and fonts, or a DLUX_PUBLIC_MEDIA entry.'))
        self.name_field(
            'backup_incremental_enabled', text('form_sys_backup_incremental_enabled', 'Incremental scheduled backups'),
            text('help_sys_backup_incremental_enabled', 'Works only while scheduled backups are on. Scheduled runs store only what changed since the previous backup in their chain. A full backup still starts each new chain.'))
        self.name_field(
            'backup_full_every_days', text('form_sys_backup_full_every_days', 'New full backup every (days)'),
            text('help_sys_backup_full_every_days', 'From 1 to 365; 0 is not accepted, and empty means 7. The next backup must be full once the current chain is this old or has all its increments, whichever comes first. This also counts for manual incremental backups.'))
        self.name_field(
            'backup_max_chain_length', text('form_sys_backup_max_chain_length', 'Increments per chain'),
            text('help_sys_backup_max_chain_length', 'From 1 to 500; 0 is not accepted, and empty means 24. After this many increments the next backup must be full, or earlier when the chain is too old. Longer chains are smaller but slower to restore.'))
        self.name_field(
            'backup_auto_retry_enabled', text('form_sys_backup_auto_retry_enabled', 'Retry failed backups automatically'),
            text('help_sys_backup_auto_retry_enabled', 'Re-run a failed or stalled backup by itself. Backups protected by a passphrase are never retried automatically because the passphrase is never stored; resume those from the Backup & Restore page.'))
        self.name_field(
            'backup_stall_timeout_minutes', text('form_sys_backup_stall_timeout_minutes', 'Stall timeout (minutes)'),
            text('help_sys_backup_stall_timeout_minutes', 'A running backup that reports no progress for this long is treated as dead and marked failed, so an interrupted worker cannot leave it running forever.'))
        self.name_field(
            'backup_max_attempts', text('form_sys_backup_max_attempts', 'Maximum attempts'),
            text('help_sys_backup_max_attempts', 'Total attempts per backup, counting the first one. Use 1 to disable retrying.'))
        self.name_field(
            'backup_retry_delay_minutes', text('form_sys_backup_retry_delay_minutes', 'Retry delay (minutes)'),
            text('help_sys_backup_retry_delay_minutes', 'How long to wait after a failure before the next automatic attempt starts.'))

    def draw(self):
        text = self.text
        return [
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('backup_settings_title', 'System Backup Policy')}</h6>"),
            FinishedHTML("<div class='alert alert-info'>" + text(
                'backup_settings_update_notice',
                'Inline updates and rollbacks always create and verify a full system backup before maintenance. '
                'An update is stopped if that backup fails.') + '</div>'),
            Row(
                build_settings_toggle_field(self, 'backup_scheduled_enabled', css_class='col-12 col-lg-6'),
                Div(
                    Field('backup_schedule_interval_hours', css_class='form-control'),
                    **self._needs_switch('backup_scheduled_enabled', 'col-12 col-lg-6'),
                ),
                Div(Field('backup_retention_days', css_class='form-control'), css_class='col-12 col-lg-6'),
                Div(Field('backup_max_backups_to_keep', css_class='form-control'), css_class='col-12 col-lg-6'),
                css_class='g-3',
            ),
            Field('backup_auto_export_target', css_class='form-control font-monospace', dir='ltr'),
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('backup_settings_incremental_title', 'Incremental Backups')}</h6>"),
            # The two numbers below count for manual incremental backups too, so they stay open.
            Div(
                build_settings_toggle_field(self, 'backup_incremental_enabled'),
                **self._needs_switch('backup_scheduled_enabled', 'col-12'),
            ),
            Row(
                Div(Field('backup_full_every_days', css_class='form-control'), css_class='col-12 col-lg-6'),
                Div(Field('backup_max_chain_length', css_class='form-control'), css_class='col-12 col-lg-6'),
                css_class='g-3',
            ),
            FinishedHTML(f"<h6 class='fw-bold my-3'>{text('backup_settings_recovery_title', 'Interrupted Backup Recovery')}</h6>"),
            Row(
                build_settings_toggle_field(self, 'backup_auto_retry_enabled', css_class='col-12 col-lg-6'),
                Div(Field('backup_stall_timeout_minutes', css_class='form-control'), css_class='col-12 col-lg-6'),
                Div(Field('backup_max_attempts', css_class='form-control'), css_class='col-12 col-lg-6'),
                Div(Field('backup_retry_delay_minutes', css_class='form-control'), css_class='col-12 col-lg-6'),
                css_class='g-3',
            ),
            Field('backup_config'),
        ]

    def clean_backup_config(self):
        return normalize_backup_config(
            json_object(self.cleaned_data.get('backup_config')) or self.instance.backup_config or {})

    def clean_backup_auto_export_target(self):
        target = str(self.cleaned_data.get('backup_auto_export_target') or '').strip().strip('/')
        if not target:
            return normalize_backup_config(self.instance.backup_config or {})['auto_export_target']
        if any(part in {'.', '..'} or not re.fullmatch(r'[A-Za-z0-9._-]+', part) for part in target.split('/')):
            raise ValidationError(self.text(
                'error_sys_backup_target_invalid',
                'Use a relative storage folder containing only letters, numbers, dots, underscores, hyphens, and slashes.'))
        if backup_folder_is_public(target):
            raise ValidationError(self.text(
                'error_sys_backup_target_public',
                'This folder is served to anyone. Choose a folder outside the public media folders.'))
        return target

    def pack(self, cleaned):
        # Not every stored key has a control; those stay as they are.
        base = cleaned.get('backup_config') or normalize_backup_config(self.instance.backup_config or {})
        return {'backup_config': normalize_backup_config({
            **base, **{key: cleaned.get(f'backup_{key}') for key in BackupsStep.BACKUP_KEYS},
        })}
