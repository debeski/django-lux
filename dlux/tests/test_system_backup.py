import bisect
import io
import json
import math
import zipfile

from dlux.tests.harness import setup_test_environment, expect_logs

setup_test_environment()

import os
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.query import QuerySet
from django.template.loader import render_to_string
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux.backup import (
    apply_backup_retention,
    decrypt_dlb_to_tempfile,
    get_system_backup_models,
    get_system_backup_storage_prefix,
    read_dlb_metadata,
    run_scheduled_system_backup,
    run_system_backup,
    run_system_restore,
    write_system_backup,
)
from dlux.utils import backup_progress as dlux_backup_progress
from dlux.reports import build_relation_schema
from dlux.system.defaults import default_backup_config
from dlux.system.normalizers import normalize_backup_config

User = get_user_model()


def _tiny_png():
    from PIL import Image

    stream = io.BytesIO()
    Image.new('RGB', (1, 1), 'red').save(stream, format='PNG')
    return stream.getvalue()


class SystemBackupPolicyTests(TestCase):
    def setUp(self):
        self.SystemSettings = apps.get_model('dlux', 'SystemSettings')
        self.SystemBackup = apps.get_model('dlux', 'SystemBackup')
        self.settings_obj = self.SystemSettings.load()
        self.settings_obj.is_configured = True

    def _save_config(self, **overrides):
        self.settings_obj.backup_config = normalize_backup_config({
            **default_backup_config(),
            **overrides,
        })
        self.settings_obj.save(update_fields=['backup_config', 'is_configured'])

    def test_policy_normalization_is_conservative_and_sanitizes_target(self):
        defaults = normalize_backup_config({})
        self.assertFalse(defaults['scheduled_enabled'])
        self.assertEqual(defaults['retention_days'], 0)
        self.assertEqual(defaults['max_backups_to_keep'], 0)
        self.assertEqual(normalize_backup_config({'auto_export_target': '../escape'})['auto_export_target'], 'dlux_backups')
        self._save_config(auto_export_target='protected/dlux')
        self.assertEqual(get_system_backup_storage_prefix(), 'protected/dlux')

    @override_settings(DLUX_PUBLIC_MEDIA=['exports/'])
    def test_the_backup_folder_cannot_be_a_public_folder(self):
        for folder in ('public', 'public/backups', 'dlux/branding', 'dlux/assets/image', 'Dlux/Assets/Font/x',
                       'exports', 'exports/system'):
            with self.subTest(folder=folder):
                self.assertEqual(normalize_backup_config({'auto_export_target': folder})['auto_export_target'], 'dlux_backups')
        self.assertEqual(normalize_backup_config({'auto_export_target': 'backups/system'})['auto_export_target'], 'backups/system')

    @override_settings(DLUX_PUBLIC_MEDIA=['exports/'])
    def test_the_settings_form_refuses_a_public_backup_folder(self):
        from dlux.forms.settings_steps import settings_step_form

        def refused(folder):
            form = settings_step_form('backups')({'backup_auto_export_target': folder}, instance=self.settings_obj)
            return form.errors.get('backup_auto_export_target'), form.cleaned_data.get('backup_auto_export_target')

        for folder in ('public/backups', 'dlux/branding', 'exports', '../elsewhere', 'a//b'):
            with self.subTest(folder=folder):
                self.assertTrue(refused(folder)[0])
        self.assertEqual(refused('/backups/system/'), (None, 'backups/system'))

    def test_count_retention_keeps_newest_completed_backups(self):
        self._save_config(max_backups_to_keep=2)
        backups = [
            self.SystemBackup.objects.create(
                requested_by_username='system',
                status=self.SystemBackup.STATUS_COMPLETED,
                trigger=self.SystemBackup.TRIGGER_SCHEDULED,
                completed_at=timezone.now(),
            )
            for _ in range(3)
        ]
        removed = apply_backup_retention(protected_pk=backups[-1].pk)
        self.assertEqual(removed, 1)
        self.assertEqual(self.SystemBackup.objects.filter(status=self.SystemBackup.STATUS_COMPLETED).count(), 2)
        self.assertFalse(self.SystemBackup.objects.filter(pk=backups[0].pk).exists())

    def test_trigger_has_database_default_for_previous_release_inserts(self):
        # Regression for the 1.2.5 inline-update crash: the updater's pre-update
        # backup is created by the *previous* release's code, which has no `trigger`
        # field. An INSERT that omits the column must still succeed, relying on the
        # column's database-level default rather than a (dropped) Python default.
        field = self.SystemBackup._meta.get_field('trigger')
        self.assertEqual(field.db_default, self.SystemBackup.TRIGGER_MANUAL)
        self.assertEqual(self.SystemBackup._meta.get_field('progress_percent').db_default, 0)
        self.assertEqual(self.SystemBackup._meta.get_field('progress_message').db_default, '')

        from django.db import connection

        table = self.SystemBackup._meta.db_table
        with connection.cursor() as cursor:
            cursor.execute(
                f"INSERT INTO {table} "
                "(token, requested_by_username, status, file_path, file_size, "
                " model_count, row_count, file_count, missing_file_count, "
                " passphrase_required, error, created_at) "
                "VALUES ('oldcode-token', 'admin', 'pending', '', 0, 0, 0, 0, 0, FALSE, '', %s)",
                [timezone.now()],
            )
        row = self.SystemBackup.objects.get(token='oldcode-token')
        self.assertEqual(row.trigger, self.SystemBackup.TRIGGER_MANUAL)
        self.assertEqual(row.encryption, self.SystemBackup.ENCRYPTION_SERVER_KEY)
        self.assertTrue(row.system_data_included)
        self.assertEqual(row.progress_log, [])

    @expect_logs(('dlux', 'ERROR'))
    def test_run_system_backup_reads_media_choice_from_row(self):
        # The runner must derive its options from the row (not arguments) so the
        # choice survives a Celery handoff, where the task only receives the pk.
        captured = {}

        def fake_write(dest, **kwargs):
            captured.update(kwargs)
            return (
                {'models': 0, 'rows': 0, 'files': 0, 'passphrase_required': False},
                {'missing_files': []},
            )

        backup = self.SystemBackup.objects.create(
            requested_by_username='boss',
            media_included=False,
            system_data_included=False,
            encryption=self.SystemBackup.ENCRYPTION_NONE,
        )
        with mock.patch('dlux.backup.create.write_system_backup', side_effect=fake_write):
            run_system_backup(backup.pk)
        self.assertFalse(captured['include_media'])
        self.assertFalse(captured['include_system_data'])
        self.assertFalse(captured['encrypt'])
        self.assertIsNone(captured['passphrase'])

    def test_scheduler_is_disabled_by_default_and_deduplicates_interval(self):
        self._save_config(scheduled_enabled=False)
        self.assertIsNone(run_scheduled_system_backup())
        self.assertEqual(self.SystemBackup.objects.count(), 0)

        self._save_config(scheduled_enabled=True, schedule_interval_hours=24)
        with mock.patch('dlux.backup.dispatch.run_system_backup', side_effect=lambda pk: self.SystemBackup.objects.get(pk=pk)) as runner:
            first = run_scheduled_system_backup()
            second = run_scheduled_system_backup()
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.trigger, self.SystemBackup.TRIGGER_SCHEDULED)
        self.assertEqual(first.requested_by_username, 'system')
        runner.assert_called_once_with(first.pk)


class DlbContainerTests(TestCase):
    def test_data_only_backup_excludes_media_blobs(self):
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            admin = User.objects.create_superuser('media-admin', 'm@example.com', 'pass12345')
            admin.profile.profile_picture.save('avatar.png', ContentFile(_tiny_png()), save=True)

            full = io.BytesIO()
            _meta, full_manifest = write_system_backup(full, include_media=True)
            self.assertTrue(full_manifest['media_included'])
            self.assertTrue(
                any(entry['field'] == 'profile_picture' for entry in full_manifest['files']),
                "full backup should archive the profile picture blob",
            )

            data_only = io.BytesIO()
            meta, data_manifest = write_system_backup(data_only, include_media=False)
            self.assertFalse(data_manifest['media_included'])
            self.assertEqual(data_manifest['files'], [])
            self.assertEqual(meta['files'], 0)
            self.assertFalse(meta['media_included'])
            # The record JSON (including the file-field name) is still present, so the
            # row is fully restorable; only the blob copy is skipped.
            self.assertGreater(meta['rows'], 0)

    def test_manifest_bakes_relation_schema_for_standalone_viewer(self):
        buffer = io.BytesIO()
        _meta, manifest = write_system_backup(buffer)
        schema = manifest.get('schema')
        self.assertIsInstance(schema, dict)
        self.assertTrue(schema)

        # Foreign key recorded on a known dlux model.
        notif_state = schema.get('dlux.dluxnotificationstate', {})
        self.assertEqual(
            notif_state.get('relations', {}).get('notification', {}).get('kind'),
            'fk',
        )

        # One-to-one to the user model recorded as o2o pointing at it.
        profile = schema.get('dlux.profile', {})
        user_rel = profile.get('relations', {}).get('user', {})
        self.assertEqual(user_rel.get('kind'), 'o2o')
        self.assertEqual(user_rel.get('to'), User._meta.label_lower)

        # FKs to the user model serialize as natural keys, so the user model's
        # natural-key fields are recorded for the viewer to resolve them.
        user_schema = schema.get(User._meta.label_lower, {})
        self.assertEqual(user_schema.get('natural_key_fields'), [User.USERNAME_FIELD])

    def test_build_relation_schema_marks_m2m_relations(self):
        schema = build_relation_schema(get_system_backup_models())
        groups_rel = (
            schema.get(User._meta.label_lower, {}).get('relations', {}).get('groups', {})
        )
        self.assertEqual(groups_rel.get('kind'), 'm2m')
        self.assertEqual(groups_rel.get('to'), 'auth.group')

    def test_container_round_trip(self):
        admin = User.objects.create_superuser('dlb-admin', 'a@example.com', 'pass12345')
        original_hash = admin.password
        buffer = io.BytesIO()
        metadata, manifest = write_system_backup(buffer)
        self.assertEqual(metadata['kind'], 'dlux-system-backup')
        self.assertGreater(metadata['rows'], 0)

        buffer.seek(0)
        header_meta = read_dlb_metadata(buffer)
        self.assertEqual(header_meta['rows'], metadata['rows'])
        self.assertTrue(header_meta['encryption']['salt'])

        read_meta, zip_tmp = decrypt_dlb_to_tempfile(buffer)
        try:
            with zipfile.ZipFile(zip_tmp) as zf:
                inner = json.loads(zf.read('manifest.json'))
                self.assertEqual(inner['kind'], 'dlux-system-backup')
                self.assertTrue(inner['migration_state'])
                model_keys = {item['model'] for item in inner['models']}
                self.assertIn('auth.user', {key.lower() for key in model_keys})
                self.assertNotIn('dlux.systembackup', {key.lower() for key in model_keys})
                users = json.loads(zf.read('data/auth/user.json'))
                admin_payload = next(item for item in users if item['fields']['username'] == 'dlb-admin')
                self.assertNotEqual(admin_payload['fields']['password'], original_hash)
                self.assertTrue(admin_payload['fields']['password'].startswith('!'))
        finally:
            zip_tmp.close()

    def test_passphrase_protected_container_requires_passphrase(self):
        User.objects.create_superuser('dlb-admin', 'a@example.com', 'pass12345')
        buffer = io.BytesIO()
        metadata, _manifest = write_system_backup(buffer, passphrase='vault-pass')
        self.assertTrue(metadata['passphrase_required'])
        self.assertEqual(metadata['encryption']['key_source'], 'passphrase')

        buffer.seek(0)
        with self.assertRaises(ValueError):
            decrypt_dlb_to_tempfile(buffer)

        buffer.seek(0)
        with self.assertRaises(Exception):
            decrypt_dlb_to_tempfile(buffer, passphrase='wrong-pass')

        buffer.seek(0)
        read_meta, zip_tmp = decrypt_dlb_to_tempfile(buffer, passphrase='vault-pass')
        try:
            self.assertTrue(read_meta['passphrase_required'])
            with zipfile.ZipFile(zip_tmp) as zf:
                inner = json.loads(zf.read('manifest.json'))
            self.assertEqual(inner['kind'], 'dlux-system-backup')
        finally:
            zip_tmp.close()

    def test_rejects_non_dlb_file(self):
        with self.assertRaises(ValueError):
            read_dlb_metadata(io.BytesIO(b'PK\x03\x04 definitely a zip'))

    def test_models_are_dependency_ordered(self):
        """Natural-key FK targets must load before their referrers regardless of
        INSTALLED_APPS order (regression: Profile loaded before User NULLed the
        deferred user_id on hosts that list dlux before django.contrib.auth)."""
        from dlux.backup import get_system_backup_models

        ordered = get_system_backup_models()
        index = {model._meta.label_lower: i for i, model in enumerate(ordered)}
        self.assertLess(index['auth.user'], index['dlux.profile'])
        self.assertLess(index['auth.group'], index['auth.user'])
        self.assertLess(index['dlux.scope'], index['dlux.profile'])
        self.assertNotIn('dlux.dluxupdatestate', index)
        self.assertNotIn('dlux.dluxupdaterun', index)

    def test_system_backup_does_not_require_queryset_iterator(self):
        """Regression: PostgreSQL server-side cursors can disappear in pooled deployments."""
        User.objects.create_superuser('dlb-admin', 'a@example.com', 'pass12345')
        buffer = io.BytesIO()
        with mock.patch.object(QuerySet, 'iterator', side_effect=AssertionError('named cursor disabled')):
            metadata, manifest = write_system_backup(buffer)
        self.assertGreater(metadata['rows'], 0)
        self.assertTrue(manifest['models'])


class SystemRestoreRoundTripTests(TestCase):
    def test_full_backup_and_restore_replaces_everything(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                admin = User.objects.create_superuser('root', 'root@example.com', 'rootpass123')
                original_hash = admin.password
                worker = User.objects.create_user('worker', 'w@example.com', 'workerpass1', is_staff=True)
                worker_hash = worker.password
                worker.profile.profile_picture.save('pic.png', ContentFile(_tiny_png()), save=True)
                picture_name = worker.profile.profile_picture.name
                ActivityLog = apps.get_model('dlux', 'ActivityLog')
                ActivityLog.objects.create(created_by=worker, action='CREATE', model_name='Thing')

                SystemBackup = apps.get_model('dlux', 'SystemBackup')
                backup = SystemBackup.objects.create(requested_by_username='root')
                run_system_backup(backup.pk)
                backup.refresh_from_db()
                self.assertEqual(backup.status, SystemBackup.STATUS_COMPLETED)
                self.assertTrue(default_storage.exists(backup.file_path))
                self.assertGreater(backup.file_size, 0)
                self.assertGreater(backup.row_count, 0)
                self.assertEqual(backup.progress_percent, 100)
                self.assertTrue(backup.progress_message)

                DluxNotification = apps.get_model('dlux', 'DluxNotification')
                self.assertTrue(DluxNotification.objects.filter(
                    source_model_key='dlux.systembackup',
                    source_object_id=str(backup.pk),
                    action='backup_completed',
                ).exists())
                backup_log = ActivityLog.objects.get(action='EXPORT', model_key='dlux.systembackup')
                self.assertEqual(backup_log.category, 'system')
                self.assertEqual(backup_log.model_name, 'Dlux System Backup')

                # Mutate the world after the snapshot.
                admin.set_password('changed-pass-9')
                admin.save()
                User.objects.create_user('intruder', 'i@example.com', 'intruderpass')
                ActivityLog.objects.all().delete()
                default_storage.delete(picture_name)
                worker.delete()

                SystemRestore = apps.get_model('dlux', 'SystemRestore')
                restore = SystemRestore.objects.create(
                    requested_by_username='root',
                    backup_file_path=backup.file_path,
                )
                run_system_restore(restore.pk)
                restore.refresh_from_db()
                self.assertEqual(restore.status, SystemRestore.STATUS_COMPLETED, restore.error)
                self.assertGreater(restore.report.get('restored_rows', 0), 0)

                # Snapshot state is back, but the target superuser password is
                # preserved because superuser hashes are omitted from .dlb files.
                restored_admin = User.objects.get(username='root')
                self.assertNotEqual(restored_admin.password, original_hash)
                self.assertTrue(restored_admin.check_password('changed-pass-9'))
                self.assertFalse(User.objects.filter(username='intruder').exists())
                restored_worker = User.objects.get(username='worker')
                self.assertEqual(restored_worker.password, worker_hash)
                self.assertTrue(restored_worker.check_password('workerpass1'))
                self.assertEqual(restored_worker.profile.profile_picture.name, picture_name)
                self.assertTrue(default_storage.exists(picture_name))
                self.assertEqual(ActivityLog.objects.filter(action='CREATE', model_name='Thing').count(), 1)
                restore_log = ActivityLog.objects.get(action='RESTORE')
                self.assertEqual(restore_log.category, 'system')
                self.assertEqual(restore_log.model_key, 'dlux.systemrestore')
                self.assertEqual(restore_log.model_name, 'Dlux System Restore')

    def test_timestamps_survive_a_round_trip_to_the_microsecond(self):
        import datetime

        exact = datetime.datetime(2026, 10, 30, 15, 52, 34, 319663, tzinfo=datetime.timezone.utc)
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                User.objects.create_superuser('root', 'root@example.com', 'rootpass123')
                clerk = User.objects.create_user('clerk', 'c@example.com', 'clerkpass1')
                User.objects.filter(pk=clerk.pk).update(date_joined=exact, last_login=exact + datetime.timedelta(microseconds=22))
                SystemBackup = apps.get_model('dlux', 'SystemBackup')
                backup = SystemBackup.objects.create(requested_by_username='root', media_included=False)
                run_system_backup(backup.pk)
                backup.refresh_from_db()
                self.assertEqual(backup.status, SystemBackup.STATUS_COMPLETED, backup.error)

                User.objects.filter(pk=clerk.pk).update(date_joined=timezone.now(), last_login=None)
                SystemRestore = apps.get_model('dlux', 'SystemRestore')
                restore = SystemRestore.objects.create(requested_by_username='root', backup_file_path=backup.file_path)
                run_system_restore(restore.pk)
                restore.refresh_from_db()
                self.assertEqual(restore.status, SystemRestore.STATUS_COMPLETED, restore.error)

                restored = User.objects.get(username='clerk')
                self.assertEqual(restored.date_joined, exact)
                self.assertEqual(restored.last_login, exact + datetime.timedelta(microseconds=22))

    def test_the_backup_serializer_keeps_microseconds_and_utc(self):
        import datetime

        from dlux.utils.archive import _ExactJSONEncoder

        moment = datetime.datetime(2026, 1, 2, 3, 4, 5, 123456, tzinfo=datetime.timezone.utc)
        encoded = json.dumps({'at': moment, 'time': datetime.time(9, 30, 0, 654321)}, cls=_ExactJSONEncoder)
        self.assertEqual(json.loads(encoded), {'at': '2026-01-02T03:04:05.123456Z', 'time': '09:30:00.654321'})

    def test_restore_blocks_on_migration_mismatch(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                User.objects.create_superuser('root', 'root@example.com', 'rootpass123')
                SystemBackup = apps.get_model('dlux', 'SystemBackup')
                backup = SystemBackup.objects.create(requested_by_username='root')
                run_system_backup(backup.pk)
                backup.refresh_from_db()

                SystemRestore = apps.get_model('dlux', 'SystemRestore')
                restore = SystemRestore.objects.create(
                    requested_by_username='root',
                    backup_file_path=backup.file_path,
                )
                with mock.patch(
                    'dlux.backup.restore.get_current_migration_state',
                    return_value=['fakeapp.0001_initial'],
                ):
                    run_system_restore(restore.pk)
                restore.refresh_from_db()
                self.assertEqual(restore.status, SystemRestore.STATUS_FAILED)
                self.assertFalse(restore.report['migrations']['match'])
                # The data was left untouched.
                self.assertTrue(User.objects.filter(username='root').exists())

                forced = SystemRestore.objects.create(
                    requested_by_username='root',
                    backup_file_path=backup.file_path,
                    ignore_version_mismatch=True,
                )
                with mock.patch(
                    'dlux.backup.restore.get_current_migration_state',
                    return_value=['fakeapp.0001_initial'],
                ):
                    run_system_restore(forced.pk)
                forced.refresh_from_db()
                self.assertEqual(forced.status, SystemRestore.STATUS_COMPLETED, forced.error)


class SystemBackupViewTests(TestCase):
    def setUp(self):
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save(update_fields=['is_configured'])
        self.superuser = User.objects.create_superuser('boss', 'boss@example.com', 'bosspass123')
        self.staff = User.objects.create_user('staffer', 's@example.com', 'staffpass123', is_staff=True)

    def test_page_requires_superuser(self):
        client = Client()
        client.login(username='staffer', password='staffpass123')
        self.assertEqual(client.get(reverse('system_backup_page')).status_code, 403)
        self.assertEqual(client.get(reverse('system_backup_list_status')).status_code, 403)
        self.assertEqual(client.post(reverse('system_backup_create')).status_code, 403)
        self.assertEqual(client.post(reverse('system_restore_start')).status_code, 403)

    def test_superuser_page_renders(self):
        client = Client()
        client.login(username='boss', password='bosspass123')
        response = client.get(reverse('system_backup_page'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'sysbackup-create-btn')
        self.assertContains(response, reverse('system_backup_list_status'))
        self.assertContains(response, 'id="sysbackup-table-body"')
        self.assertContains(response, 'data-autoclose="false"')
        self.assertContains(response, 'dlux-backup-page')
        self.assertContains(response, 'id="sysbackup-create-form"')
        self.assertContains(response, 'id="sysbackup-create-fields" class="dlux-backup-create-form"')
        self.assertContains(response, 'dlux-backup-create-row')
        self.assertContains(response, 'dlux-table-shell')
        self.assertContains(response, 'data-dlux-file-widget')
        self.assertContains(response, 'data-max-file-bytes="536870912"')
        self.assertContains(response, 'name="backup_file"')
        self.assertNotContains(response, 'name="backup_file" accept=".dlb" class="form-control')
        html = response.content.decode()
        ribbon_start = html.index('dlux-ribbon-header')
        create_start = html.index('dlux-backup-create-row')
        notice_start = html.index('dlux-backup-notice')
        self.assertLess(ribbon_start, create_start)
        self.assertLess(create_start, notice_start)
        ribbon_html = html[ribbon_start:create_start]
        create_html = html[create_start:notice_start]
        self.assertNotIn('sysbackup-create-form', ribbon_html)
        self.assertIn(reverse('options_view'), ribbon_html)
        self.assertIn('sysbackup-create-form', create_html)
        self.assertIn('sysbackup-create-btn', create_html)

    def test_manual_backup_scope_choice_sets_media_included_flag(self):
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        client = Client()
        client.login(username='boss', password='bosspass123')
        # Mock the runners so we only assert the row the view creates from the choice.
        with mock.patch('dlux.views.backup.dispatch_system_backup', return_value=False), \
                mock.patch('dlux.views.backup.run_system_backup'), \
                mock.patch('dlux.views.backup._active_backup', return_value=None):
            client.post(reverse('system_backup_create'), {'backup_scope': 'data'})
            client.post(reverse('system_backup_create'), {'backup_scope': 'full'})
            client.post(reverse('system_backup_create'))  # default = full

        rows = list(SystemBackup.objects.order_by('pk'))
        self.assertEqual([r.media_included for r in rows], [False, True, True])

    def test_live_backup_list_reports_completed_size_and_download_action(self):
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        pending = SystemBackup.objects.create(requested_by_username='boss')
        completed = SystemBackup.objects.create(
            requested_by_username='boss',
            status=SystemBackup.STATUS_COMPLETED,
            file_path='protected/dlux/complete.dlb',
            file_size=4096,
            row_count=3000,
            file_count=12,
            completed_at=timezone.now(),
        )
        client = Client()
        client.login(username='boss', password='bosspass123')

        response = client.get(reverse('system_backup_list_status'))

        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers.get('Cache-Control', ''))
        payload = response.json()
        self.assertTrue(payload['active'])
        self.assertTrue(payload['revision'])
        self.assertEqual(
            {item['token']: item['status'] for item in payload['items']},
            {
                pending.token: SystemBackup.STATUS_PENDING,
                completed.token: SystemBackup.STATUS_COMPLETED,
            },
        )
        self.assertRegex(payload['html'], r'<td[^>]*>\s*3000\s*</td>')
        self.assertIn('4.0\xa0KB', payload['html'])
        self.assertIn(reverse('system_backup_download', args=[completed.token]), payload['html'])

    def test_individual_backup_status_is_never_cached(self):
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        backup = SystemBackup.objects.create(requested_by_username='boss')
        client = Client()
        client.login(username='boss', password='bosspass123')

        response = client.get(reverse('system_backup_status', args=[backup.token]))

        self.assertEqual(response.status_code, 200)
        self.assertIn('no-store', response.headers.get('Cache-Control', ''))
        self.assertEqual(response.json()['status'], SystemBackup.STATUS_PENDING)
        self.assertEqual(response.json()['progress_percent'], 0)

    def test_active_artifact_is_not_listed_as_an_external_backup(self):
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        backup = SystemBackup.objects.create(
            requested_by_username='boss',
            status=SystemBackup.STATUS_RUNNING,
        )
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                path = f'dlux_backups/system-{backup.token}.dlb'
                default_storage.save(path, ContentFile(b'partial-artifact'))
                client = Client()
                client.login(username='boss', password='bosspass123')

                response = client.get(reverse('system_backup_page'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, f'system-{backup.token}.dlb')

    def test_restore_requires_password_and_confirmation(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                client = Client()
                client.login(username='boss', password='bosspass123')
                SystemBackup = apps.get_model('dlux', 'SystemBackup')
                backup = SystemBackup.objects.create(requested_by_username='boss')
                run_system_backup(backup.pk)
                backup.refresh_from_db()

                SystemRestore = apps.get_model('dlux', 'SystemRestore')
                # Wrong password → bounced, nothing created.
                client.post(reverse('system_restore_start'), {
                    'backup_token': backup.token,
                    'current_password': 'wrong',
                    'confirm_replace': 'yes',
                })
                self.assertEqual(SystemRestore.objects.count(), 0)
                # Missing confirmation checkbox → bounced.
                client.post(reverse('system_restore_start'), {
                    'backup_token': backup.token,
                    'current_password': 'bosspass123',
                })
                self.assertEqual(SystemRestore.objects.count(), 0)
                # Proper request runs. The view runs the restore inline only when
                # `dispatch_system_restore()` fails to queue it, so this asserted
                # COMPLETED purely because the test environment had no broker — in a
                # container that can reach Celery it queued instead and the status
                # stayed `pending`. Pin the path rather than depend on what happens
                # to be reachable.
                with mock.patch('dlux.views.backup.dispatch_system_restore', return_value=False):
                    client.post(reverse('system_restore_start'), {
                        'backup_token': backup.token,
                        'current_password': 'bosspass123',
                        'confirm_replace': 'yes',
                    })
                self.assertEqual(SystemRestore.objects.count(), 1)
                restore = SystemRestore.objects.first()
                self.assertEqual(restore.status, SystemRestore.STATUS_COMPLETED, restore.error)


class DlbUploadViewTests(TestCase):
    """Upload rejection paths.

    The failure these cover: a multi-GB ``.dlb`` cut short by the reverse proxy
    body limit (``CADDY_MAX_SIZE`` / ``NGINX_MAX_SIZE``, both 10M by default)
    leaves ``request.FILES`` empty, and the view used to report that missing part
    as "not a valid backup file" — pointing the operator at the file instead of
    the proxy.
    """

    def setUp(self):
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save(update_fields=['is_configured'])
        User.objects.create_superuser('boss', 'boss@example.com', 'bosspass123')
        self.client = Client()
        self.client.login(username='boss', password='bosspass123')

    def _post(self, **payload):
        with mock.patch('dlux.views.backup.notify') as notify:
            response = self.client.post(reverse('system_backup_upload'), payload)
        return response, notify

    def test_truncated_upload_reports_an_incomplete_transfer_not_a_bad_file(self):
        response, notify = self._post()

        self.assertEqual(response.status_code, 302)
        self.assertEqual(notify.error.call_args.kwargs['action'], 'backup_upload_incomplete')

    def test_oversized_upload_reports_the_size_limit(self):
        from dlux.views import backup as backup_views

        with override_settings(DLUX_DLB_UPLOAD_MAX_MB=1):
            response, notify = self._post(
                backup_file=ContentFile(b'x' * (2 * 1024 * 1024), name='big.dlb'),
            )
        self.assertEqual(backup_views._dlb_upload_max_mb(), backup_views.DLB_UPLOAD_MAX_MB_DEFAULT)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(notify.error.call_args.kwargs['action'], 'backup_upload_too_large')

    def test_complete_but_corrupt_file_is_still_reported_as_invalid(self):
        response, notify = self._post(
            backup_file=ContentFile(b'PK\x03\x04 definitely a zip', name='fake.dlb'),
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(notify.error.call_args.kwargs['action'], 'backup_upload_invalid')

    def test_an_uploaded_backup_gets_an_unguessable_name(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        with override_settings(MEDIA_ROOT=media), mock.patch('dlux.views.backup.read_dlb_metadata', return_value={}):
            _response, notify = self._post(backup_file=ContentFile(b'DLB', name='mine.dlb'))
            _dirs, files = default_storage.listdir(get_system_backup_storage_prefix())
        self.assertEqual(notify.success.call_args.kwargs['action'], 'backup_upload_done')
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0], r'^uploaded-\d{8}-\d{6}-[A-Za-z0-9_-]{22}\.dlb$')

    def test_page_shows_the_copy_into_backup_folder_route(self):
        response = self.client.get(reverse('system_backup_page'))
        self.assertContains(response, 'copy the .dlb file straight into the backup folder')


class RestoreProgressTests(TestCase):
    """Live progress for a running restore.

    The failure these cover: a restore reported nothing at all — only a bare
    'running' badge — so an operator watching a multi-GB restore could not tell a
    working run from a hung one. The database phase is the hard part: it runs in
    one transaction, so a row UPDATE from inside it is invisible to the polling
    web process until the whole load commits.
    """

    def setUp(self):
        from django.core.cache import cache

        # notify() dedupes identical events for 2s through the cache, which
        # TestCase does not roll back — so two tests that each restore row pk=1
        # would have the second notification silently swallowed. Local LocMem
        # cache only; this never runs against a shared cache.
        cache.clear()
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save(update_fields=['is_configured'])
        self.SystemRestore = apps.get_model('dlux', 'SystemRestore')
        User.objects.create_superuser('boss', 'boss@example.com', 'bosspass123')
        self.client = Client()
        self.client.login(username='boss', password='bosspass123')

    def _restore(self, **kwargs):
        return self.SystemRestore.objects.create(
            requested_by_username='boss', backup_file_path='x.dlb', **kwargs,
        )

    def test_in_transaction_progress_is_visible_through_the_cache_mirror(self):
        from django.db import transaction

        from dlux.utils.backup_progress import read_restore_progress, set_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_RUNNING)
        # Inside an atomic block a row UPDATE is invisible to other connections;
        # the mirror is what the status view must be reading.
        with transaction.atomic():
            set_restore_progress(restore, 42, 'Restoring users', stage='database')
            live = read_restore_progress(restore)
        self.assertEqual(live['progress_percent'], 42)
        self.assertEqual(live['progress_message'], 'Restoring users')
        self.assertEqual(live['stage'], 'database')

    def test_a_stale_mirror_never_drags_the_row_backwards(self):
        from dlux.utils.backup_progress import read_restore_progress, set_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_RUNNING)
        set_restore_progress(restore, 20, 'early', stage='database')
        self.SystemRestore.objects.filter(pk=restore.pk).update(progress_percent=80, progress_message='later')
        restore.refresh_from_db()
        self.assertEqual(read_restore_progress(restore)['progress_percent'], 80)

    def test_finished_restore_ignores_the_mirror_entirely(self):
        from dlux.utils.backup_progress import read_restore_progress, set_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_RUNNING)
        set_restore_progress(restore, 55, 'mid-flight', stage='files')
        self.SystemRestore.objects.filter(pk=restore.pk).update(
            status=self.SystemRestore.STATUS_COMPLETED, progress_percent=100, progress_message='done',
        )
        restore.refresh_from_db()
        self.assertEqual(read_restore_progress(restore)['progress_percent'], 100)

    def test_status_endpoint_reports_progress(self):
        from dlux.utils.backup_progress import set_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_RUNNING)
        set_restore_progress(restore, 61, 'Restoring documents', stage='database')
        payload = self.client.get(
            reverse('system_restore_status', args=[restore.token])
        ).json()
        self.assertEqual(payload['status'], 'running')
        self.assertEqual(payload['progress_percent'], 61)
        self.assertEqual(payload['progress_message'], 'Restoring documents')
        self.assertEqual(payload['stage'], 'database')

    def test_list_status_renders_rows_and_tracks_activity(self):
        from dlux.utils.backup_progress import set_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_RUNNING)
        set_restore_progress(restore, 37, 'Restoring groups', stage='database')
        payload = self.client.get(reverse('system_restore_list_status')).json()
        self.assertTrue(payload['active'])
        self.assertIn('Restoring groups', payload['html'])
        self.assertIn('dlux-backup-progress', payload['html'])
        self.assertIn('value="37"', payload['html'])

        first_revision = payload['revision']
        set_restore_progress(restore, 58, 'Restoring documents', stage='database')
        second = self.client.get(reverse('system_restore_list_status')).json()
        self.assertNotEqual(second['revision'], first_revision)

    def test_list_status_requires_superuser(self):
        User.objects.create_user('staffer', 's@example.com', 'staffpass123', is_staff=True)
        client = Client()
        client.login(username='staffer', password='staffpass123')
        self.assertEqual(client.get(reverse('system_restore_list_status')).status_code, 403)

    def test_terminal_notification_is_emitted_for_a_finished_restore(self):
        from dlux.utils.backup_progress import finish_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_COMPLETED)
        finish_restore_progress(restore, success=True)

        DluxNotification = apps.get_model('dlux', 'DluxNotification')
        notification = DluxNotification.objects.filter(action='restore_completed').first()
        self.assertIsNotNone(notification)
        self.assertEqual(notification.metadata.get('backup_kind'), 'restore')
        restore.refresh_from_db()
        self.assertEqual(restore.progress_percent, 100)

    def test_failed_restore_notification_carries_the_error(self):
        from dlux.utils.backup_progress import finish_restore_progress

        restore = self._restore(status=self.SystemRestore.STATUS_FAILED, error='boom')
        finish_restore_progress(restore, success=False, error='boom')

        DluxNotification = apps.get_model('dlux', 'DluxNotification')
        notification = DluxNotification.objects.filter(action='restore_failed').first()
        self.assertIsNotNone(notification)
        self.assertIn('boom', notification.message)

    def test_page_renders_the_live_restore_table(self):
        response = self.client.get(reverse('system_backup_page'))
        self.assertContains(response, 'id="sysrestore-table-body"')
        self.assertContains(response, reverse('system_restore_list_status'))

    def test_a_real_restore_reports_every_phase_and_ends_at_100(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                worker = User.objects.create_user('worker', 'w@example.com', 'workerpass1')
                worker.profile.profile_picture.save('pic.png', ContentFile(_tiny_png()), save=True)
                SystemBackup = apps.get_model('dlux', 'SystemBackup')
                backup = SystemBackup.objects.create(requested_by_username='boss')
                run_system_backup(backup.pk)
                backup.refresh_from_db()

                restore = self.SystemRestore.objects.create(
                    requested_by_username='boss', backup_file_path=backup.file_path,
                )
                seen = []
                real = dlux_backup_progress.set_restore_progress

                def record(target, percent, message, stage=None):
                    seen.append((int(percent), stage))
                    return real(target, percent, message, stage=stage)

                with mock.patch.object(dlux_backup_progress, 'set_restore_progress', record):
                    run_system_restore(restore.pk)

                restore.refresh_from_db()
                self.assertEqual(restore.status, self.SystemRestore.STATUS_COMPLETED, restore.error)
                self.assertEqual(restore.progress_percent, 100)
                stages = [stage for _percent, stage in seen]
                for expected in ('reading', 'decrypting', 'database', 'files', 'finalizing'):
                    self.assertIn(expected, stages, stages)
                # Progress only ever moves forward while the run is live.
                percents = [percent for percent, _stage in seen]
                self.assertEqual(percents, sorted(percents), percents)


class RestoreSpaceTests(TestCase):
    """The space asked for before a restore is the most its files take up on the way, in whole disk blocks."""

    BLOCK = 4096

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        self.root = folder.name

    def put(self, name, size, *links):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as stream:
            stream.write(b'o' * size)
        for link in links:
            os.link(path, os.path.join(self.root, link))

    def used(self):
        found, folders = {}, 0
        for folder, inner, names in os.walk(self.root):
            folders += len(inner)
            for name in names:
                there = os.lstat(os.path.join(folder, name))
                size = 0 if os.path.islink(os.path.join(folder, name)) else there.st_size
                found[there.st_dev, there.st_ino] = math.ceil(size / self.BLOCK)
        return (folders + sum(found.values())) * self.BLOCK

    def check(self, *backups, refused=()):
        """Restore a chain of ``[(name, size)]`` for real and compare the most it used with what was asked for."""
        from dlux.backup import restore
        from dlux.backup.errors import BackupError

        archives, manifests = [], []
        for files in backups:
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, 'w') as archive:
                for name, size in files:
                    archive.writestr(f'files/{name}', b'n' * size)
            archives.append(zipfile.ZipFile(payload))
            manifests.append({'files': [{'path': f'files/{name}', 'name': name} for name, _ in files]})

        def fits(free):
            with mock.patch.object(restore, '_storage_free_bytes', return_value=free):
                try:
                    restore._ensure_space_for_files(archives, manifests)
                except BackupError:
                    return False
            return True

        asked = bisect.bisect_left(range(100 * self.BLOCK), True, key=fits)
        before, seen, replace = self.used(), [], os.replace

        def watched(source, target):
            seen.append(self.used() - before)
            replace(source, target)

        with mock.patch('dlux.backup.restore.os.replace', watched):
            for archive, manifest in zip(archives, manifests):
                self.assertEqual(restore._restore_files(archive, manifest)[1], list(refused))
        self.assertEqual(asked, max(seen))
        return asked / self.BLOCK

    def test_a_file_replaced_by_its_like_needs_room_for_one_copy(self):
        self.put('a', self.BLOCK)
        self.put('b', 3 * self.BLOCK)
        self.assertEqual(self.check([('a', self.BLOCK), ('b', 3 * self.BLOCK)]), 3)

    def test_files_that_share_their_content_free_it_only_with_the_last_one(self):
        self.put('0', 10, *'123456789')
        self.assertEqual(self.check([(name, 10) for name in '0123456789']), 10)

    def test_content_shared_with_a_file_outside_the_backup_is_never_freed(self):
        self.put('a', 10, 'kept')
        self.put('b', 10)
        self.assertEqual(self.check([('a', 10), ('b', 10)]), 2)

    def test_a_file_in_two_backups_of_a_chain_is_freed_once(self):
        self.put('a', 5 * self.BLOCK)
        self.assertEqual(self.check([('a', 1)], [('a', 1), ('b', 9 * self.BLOCK)]), 5)

    def test_space_freed_later_does_not_help_the_files_before_it(self):
        self.put('big', 9 * self.BLOCK)
        self.assertEqual(self.check([('new', 6 * self.BLOCK), ('big', 1)]), 7)

    def test_small_files_take_a_whole_block_each(self):
        self.assertEqual(self.check([(str(number), 5) for number in range(20)] + [('large', 5 * self.BLOCK + 1)]), 26)

    def test_a_new_folder_takes_a_block_of_its_own(self):
        self.assertEqual(self.check([('2026/01/a', 1), ('2026/02/b', 1), ('2026/02/c', 1)]), 6)

    def test_a_file_reached_through_a_linked_folder_is_one_file(self):
        self.put('files/a', self.BLOCK)
        os.symlink(os.path.join(self.root, 'files'), os.path.join(self.root, 'uploads'))
        self.assertEqual(self.check([('files/a', self.BLOCK), ('uploads/a', self.BLOCK)]), 1)

    def test_a_link_to_a_file_elsewhere_frees_nothing(self):
        self.put('elsewhere', self.BLOCK)
        os.symlink(os.path.join(self.root, 'elsewhere'), os.path.join(self.root, 'a'))
        self.assertEqual(self.check([('a', 1), ('b', 1)]), 2)

    def test_the_backup_folders_are_read_once_for_all_files(self):
        """Outside a page every read of the settings costs queries, and a site can have 200,000 files."""
        from dlux.backup import restore

        payload = io.BytesIO()
        with zipfile.ZipFile(payload, 'w') as archive:
            for number in range(50):
                archive.writestr(f'files/{number}', b'n')
        manifest = {'files': [{'path': f'files/{number}', 'name': str(number)} for number in range(50)]}
        with mock.patch.object(restore, 'get_system_backup_storage_prefix', return_value='saved') as read:
            restore._ensure_space_for_files([zipfile.ZipFile(payload)], [manifest])
            self.assertEqual(read.call_count, 1)
            self.assertEqual(restore._restore_files(zipfile.ZipFile(payload), manifest), (50, []))
            self.assertEqual(read.call_count, 2)

    @expect_logs(('dlux', 'ERROR'))
    def test_a_backup_inside_the_backup_frees_nothing(self):
        self.put('dlux_backups/x.dlb', 9 * self.BLOCK)
        self.assertEqual(self.check([('dlux_backups/x.dlb', 1), ('a', 1), ('b', 1)], refused=['dlux_backups/x.dlb']), 2)


class RestoredRowsTests(TestCase):
    """The rows a restore stores are the rows that were backed up, column by column."""

    def setUp(self):
        from datetime import datetime, timezone as utc

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        batches = mock.patch('dlux.backup.restore.ROWS_AT_ONCE', 4)
        batches.start()
        self.addCleanup(batches.stop)
        self.ActivityLog = apps.get_model('dlux', 'ActivityLog')
        self.SystemRestore = apps.get_model('dlux', 'SystemRestore')
        root = User.objects.create_superuser('root', 'root@example.com', 'rootpass123')
        clerk = User.objects.create_user('clerk', 'c@example.com', 'clerkpass1')
        scope = apps.get_model('dlux', 'Scope').objects.create(name='North')
        self.ActivityLog._base_manager.all().delete()
        details = [{}, None, {'title': ['أ', "it's %s"], 'deep': {'n': 1.5, 'none': None, 'yes': True}}, [1, 'two'], 'text']
        for number in range(15):
            self.ActivityLog._base_manager.create(
                action=f'STEP{number}', category=('user', 'system', 'audit')[number % 3],
                model_name='Thing' if number % 2 else None, model_key='docs.thing' if number % 2 else '',
                object_id=number if number % 4 else None, number=str(number) if number % 3 else None,
                ip_address=(None, '10.1.2.3', '2001:db8::7')[number % 3], user_agent='Browser\n1' if number % 2 else None,
                details=details[number % 5], scope=scope if number % 2 else None,
                created_by=(root, clerk, None)[number % 3], updated_by=(None, root)[number % 2],
                deleted_by=clerk if number == 7 else None)
        for number, row in enumerate(self.ActivityLog._base_manager.order_by('pk')):
            stamp = datetime(2020, 1, 1 + number, 4, 5, 6, 123456 + number, tzinfo=utc.utc)
            self.ActivityLog._base_manager.filter(pk=row.pk).update(
                created_at=stamp, updated_at=stamp + timedelta(microseconds=7), deleted_at=stamp if number == 7 else None)
        self.ActivityLog._base_manager.filter(action='STEP5').delete()
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        # Before the backup, which logs itself.
        self.stored = self.columns()
        self.top = max(row[0] for row in self.stored)
        backup = SystemBackup.objects.create(requested_by_username='root')
        run_system_backup(backup.pk)
        backup.refresh_from_db()
        self.assertEqual(backup.status, 'completed', backup.error)
        self.path = backup.file_path

    def columns(self):
        """Every column of the log as the database holds it, the key first."""
        from django.db import connection

        names = ', '.join(connection.ops.quote_name(field.column) for field in self.ActivityLog._meta.concrete_fields)
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT {names} FROM dlux_activitylog WHERE action LIKE 'STEP%' ORDER BY id")
            return cursor.fetchall()

    def restore(self):
        row = self.SystemRestore.objects.create(requested_by_username='root', backup_file_path=self.path)
        run_system_restore(row.pk)
        row.refresh_from_db()
        return row

    def forget_the_sequence(self):
        """As on a new server, where the restored keys are ahead of it."""
        from django.db import connection

        with connection.cursor() as cursor:
            if connection.vendor == 'postgresql':
                cursor.execute("SELECT setval(pg_get_serial_sequence('dlux_activitylog', 'id'), 1, false)")
            else:
                cursor.execute("DELETE FROM sqlite_sequence WHERE name = 'dlux_activitylog'")

    def test_every_column_of_the_activity_log_comes_back_as_it_was(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.assertEqual(self.ActivityLog._meta.concrete_fields[0].name, 'id')
        self.assertEqual(len(self.stored), 14)
        self.ActivityLog._base_manager.all().update(action='CHANGED', details={})
        self.forget_the_sequence()
        with CaptureQueriesContext(connection) as queries:
            row = self.restore()
        self.assertEqual(row.status, 'completed', row.error)
        self.assertEqual(self.columns(), self.stored)
        self.assertFalse(self.ActivityLog._base_manager.filter(action='CHANGED').exists())
        sent = [query['sql'] for query in queries]
        inserts = [sql for sql in sent if sql.startswith('INSERT INTO "dlux_activitylog"')]
        self.assertEqual(len(inserts), 4 + 1, 'four batches of the rows, and the restore logs itself')
        self.assertFalse([sql for sql in sent if sql.startswith(('UPDATE "dlux_activitylog"', 'UPDATE "auth_user"'))])
        self.assertEqual(self.ActivityLog.objects.get(action='RESTORE').pk, self.top + 1)

    @expect_logs(('dlux', 'ERROR'))
    def test_a_failure_between_two_batches_leaves_everything_as_it_was(self):
        from dlux.backup import restore

        real, calls = restore._insert_rows, []

        def fails(model, rows):
            calls.append(len(rows))
            if len(calls) == 3:
                raise RuntimeError('the disk is full')
            real(model, rows)

        self.ActivityLog._base_manager.filter(action='STEP1').update(details={'since': 'the backup'})
        User.objects.create_user('later')
        stored = self.columns()
        with mock.patch('dlux.backup.restore._insert_rows', side_effect=fails):
            row = self.restore()
        self.assertEqual((row.status, calls), ('failed', [4, 4, 4]))
        self.assertIn('the disk is full', row.error)
        self.assertEqual(self.columns(), stored)
        self.assertTrue(User.objects.filter(username='later').exists())

    def test_a_row_that_a_handler_of_the_project_makes_first_gives_way_to_the_stored_one(self):
        from django.contrib.auth.models import Group
        from django.db.models.signals import post_save

        Scope = apps.get_model('dlux', 'Scope')
        group, first = Group.objects.create(name='Clerks'), self.stored[0][0]
        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        backup = SystemBackup.objects.create(requested_by_username='root')
        run_system_backup(backup.pk)
        backup.refresh_from_db()
        self.path = backup.file_path

        def eager(sender, instance, **kwargs):
            Group.objects.get_or_create(pk=group.pk, defaults={'name': 'made by a handler'})
            self.ActivityLog._base_manager.get_or_create(pk=first, defaults={'action': 'made by a handler'})

        post_save.connect(eager, sender=Scope)
        self.addCleanup(post_save.disconnect, eager, sender=Scope)
        self.ActivityLog._base_manager.all().delete()
        row = self.restore()
        self.assertEqual(row.status, 'completed', row.error)
        self.assertEqual(Group.objects.get(pk=group.pk).name, 'Clerks')
        self.assertEqual(self.columns(), self.stored)


class DamagedRestoreTests(TestCase):
    """A restore says what it could not do, and loses nothing it cannot replace."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        media = override_settings(MEDIA_ROOT=folder.name)
        media.enable()
        self.addCleanup(media.disable)
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        SystemSettings.objects.filter(pk=SystemSettings.load().pk).update(is_configured=True)
        User.objects.create_superuser('boss', 'boss@example.com', 'bosspass123')
        self.client.login(username='boss', password='bosspass123')
        self.worker = User.objects.create_user('worker', 'w@example.com', 'workerpass1')
        self.worker.profile.profile_picture.save('pic.png', ContentFile(_tiny_png()), save=True)
        self.picture = self.worker.profile.profile_picture.name
        self.original = self.picture_bytes()
        self.SystemRestore = apps.get_model('dlux', 'SystemRestore')

    def backup(self, change=None):
        """An unencrypted backup, its archive passed through ``change(members)``."""
        from dlux.backup.crypto import SCHEME_NONE

        SystemBackup = apps.get_model('dlux', 'SystemBackup')
        row = SystemBackup.objects.create(requested_by_username='boss', encryption=SystemBackup.ENCRYPTION_NONE)
        run_system_backup(row.pk)
        row.refresh_from_db()
        with default_storage.open(row.file_path, 'rb') as stream:
            metadata = read_dlb_metadata(stream)
            self.assertEqual(metadata['encryption']['scheme'], SCHEME_NONE)
            with zipfile.ZipFile(io.BytesIO(stream.read())) as archive:
                members = {name: archive.read(name) for name in archive.namelist()}
        if change:
            change(members)
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, content in members.items():
                archive.writestr(name, content)
        header = json.dumps(metadata).encode()
        path = 'dlux_backups/crafted.dlb'
        if default_storage.exists(path):
            default_storage.delete(path)
        default_storage.save(path, ContentFile(
            b'DLB1' + len(header).to_bytes(4, 'big') + header + payload.getvalue()))
        return path

    def restore(self, path):
        row = self.SystemRestore.objects.create(requested_by_username='boss', backup_file_path=path)
        run_system_restore(row.pk)
        row.refresh_from_db()
        return row

    def picture_bytes(self):
        with default_storage.open(self.picture, 'rb') as stream:
            return stream.read()

    def change_manifest(self, members, change):
        manifest = json.loads(members['manifest.json'])
        change(manifest)
        members['manifest.json'] = json.dumps(manifest).encode()

    def leftovers(self):
        folder = os.path.dirname(default_storage.path(self.picture))
        return [name for name in os.listdir(folder) if name.startswith('.restoring')]

    @expect_logs(('dlux', 'ERROR'))
    def test_a_file_missing_from_the_archive_is_named_and_the_live_one_stays(self):
        def drop(members):
            manifest = json.loads(members['manifest.json'])
            del members[next(entry['path'] for entry in manifest['files'] if entry['name'] == self.picture)]

        row = self.restore(self.backup(drop))
        self.assertEqual(row.status, 'completed', row.error)
        self.assertEqual((row.report['failed_files'], row.report['failed_file_names']), (1, [self.picture]))
        self.assertEqual(self.picture_bytes(), self.original)
        self.assertIn(self.picture, row.progress_message)
        notice = apps.get_model('dlux', 'DluxNotification').objects.get(action='restore_completed')
        self.assertEqual(notice.level, 'warning')
        self.assertIn(self.picture, notice.message)
        self.client.login(username='boss', password='bosspass123')
        page = self.client.get(reverse('system_backup_page'))
        self.assertContains(page, 'Files missing')
        self.assertContains(page, '1 file(s) could not be restored')

    @expect_logs(('dlux', 'ERROR'))
    def test_a_disk_that_fills_up_leaves_the_live_file_whole(self):
        path = self.backup()
        real = default_storage._wrapped._save

        def full(name, content):
            if '.restoring' in name:
                with open(default_storage.path(name), 'wb') as stream:
                    stream.write(b'half')
                raise OSError(28, 'No space left on device')
            return real(name, content)

        with mock.patch.object(type(default_storage._wrapped), '_save', side_effect=full):
            row = self.restore(path)
        self.assertEqual(row.report['failed_files'], 1)
        self.assertEqual(self.picture_bytes(), self.original)
        self.assertEqual(self.leftovers(), [])

    @expect_logs(('dlux', 'ERROR'))
    def test_files_that_cannot_fit_refuse_the_restore_before_the_wipe(self):
        path = self.backup()
        extra = User.objects.create_user('later')
        with mock.patch('dlux.backup.restore._storage_free_bytes', return_value=1):
            row = self.restore(path)
        self.assertEqual(row.status, 'failed')
        self.assertIn('Nothing was restored', row.error)
        self.assertTrue(User.objects.filter(pk=extra.pk).exists())

    def test_a_whole_restore_replaces_the_file_and_leaves_nothing_beside_it(self):
        path = self.backup()
        with open(default_storage.path(self.picture), 'wb') as stream:
            stream.write(b'changed since')
        row = self.restore(path)
        self.assertEqual((row.status, row.report['failed_files']), ('completed', 0))
        self.assertEqual(self.picture_bytes(), self.original)
        self.assertEqual(self.leftovers(), [])

    def test_a_storage_without_paths_is_restored_too(self):
        path = self.backup()
        real = type(default_storage._wrapped).path

        def no_path(storage, name):
            if name == self.picture:
                raise NotImplementedError
            return real(storage, name)

        with mock.patch('dlux.backup.restore._ensure_space_for_files'), \
                mock.patch('dlux.backup.restore.default_storage') as storage:
            storage.path.side_effect = NotImplementedError
            storage.exists.side_effect = default_storage.exists
            storage.open.side_effect = default_storage.open
            storage.size.side_effect = default_storage.size
            storage.delete.side_effect = default_storage.delete
            storage.save.side_effect = default_storage.save
            row = self.restore(path)
        self.assertEqual((row.status, row.report['failed_files']), ('completed', 0))
        self.assertEqual(self.picture_bytes(), self.original)

    @expect_logs(('dlux', 'ERROR'))
    def test_an_archive_cannot_replace_another_backup(self):
        default_storage.save('dlux_backups/other.dlb', ContentFile(b'precious'))

        def aim(members):
            self.change_manifest(members, lambda manifest: manifest['files'][0].update(
                name='x/../dlux_backups/other.dlb'))

        row = self.restore(self.backup(aim))
        self.assertEqual(row.report['failed_files'], 1)
        with default_storage.open('dlux_backups/other.dlb') as stream:
            self.assertEqual(stream.read(), b'precious')

    @expect_logs(('dlux', 'ERROR'))
    def test_damaged_contents_get_one_plain_answer_and_change_nothing(self):
        users = 'data/auth/user.json'
        foreign = b'[{"model": "dlux.dluxtaskrun", "pk": "x", "fields": {"task_name": "t"}}]'
        cases = {
            'a row of another model': lambda members: members.update({users: foreign}),
            'not json': lambda members: members.update({users: b'[{"model"'}),
            'a list of numbers': lambda members: members.update({users: b'[1, 2]'}),
            'a manifest that is a list': lambda members: members.update({'manifest.json': b'[]'}),
            'files that are text': lambda members: self.change_manifest(
                members, lambda manifest: manifest.update(files=['a'])),
            'no manifest': lambda members: members.pop('manifest.json'),
        }
        for name, change in cases.items():
            with self.subTest(name):
                row = self.restore(self.backup(change))
                self.assertEqual(row.status, 'failed')
                self.assertEqual(row.error, 'Nothing was restored: the contents of this backup file are damaged')
                self.assertTrue(User.objects.filter(username='worker').exists())

    @expect_logs(('dlux', 'ERROR'))
    def test_a_backup_of_a_newer_release_names_both_versions(self):
        import dlux
        from dlux.translations import get_strings

        def newer(members, model='dlux.systemsettings', version='999.1.0'):
            member = 'data/{}/{}.json'.format(*model.split('.'))
            rows = json.loads(members[member])
            rows[0]['fields']['a_field_of_tomorrow'] = 1
            members[member] = json.dumps(rows).encode()
            self.change_manifest(members, lambda manifest: manifest.update(dlux_version=version))

        row = self.restore(self.backup(newer))
        self.assertEqual(row.status, 'failed')
        self.assertIn('made on DjangoLux 999.1.0', row.error)
        self.assertIn(f'the {dlux.__version__} this system runs', row.error)
        self.assertTrue(User.objects.filter(username='worker').exists())
        with mock.patch('dlux.translations.get_strings', return_value=get_strings('ar')):
            row = self.restore(self.backup(newer))
        self.assertIn('حدّث هذا النظام إلى الإصدار 999.1.0', row.error)
        self.assertIn(dlux.__version__, row.error)
        # An update of DjangoLux is no answer to these.
        for change in (lambda members: newer(members, model='auth.user'),
                       lambda members: newer(members, version='1.0.0')):
            self.assertIn('a_field_of_tomorrow', self.restore(self.backup(change)).error)

    def test_one_restore_at_a_time(self):
        path = self.backup()
        self.SystemRestore.objects.create(
            requested_by_username='x', backup_file_path=path, status='running', started_at=timezone.now())
        row = self.restore(path)
        self.assertEqual(row.status, 'failed')
        self.assertIn('Another restore is running', row.error)
        response = self.client.post(reverse('system_restore_start'), {
            'current_password': 'bosspass123', 'confirm_replace': 'yes', 'backup_file_name': 'crafted.dlb',
        }, follow=True)
        self.assertContains(response, 'Another restore is running')
        self.assertEqual(self.SystemRestore.objects.count(), 2)
        self.SystemRestore.objects.filter(status='running').update(
            started_at=timezone.now() - timedelta(hours=2), created_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.restore(path).status, 'completed')

    def test_a_malformed_file_in_the_folder_does_not_take_the_page_down(self):
        def header(value):
            raw = json.dumps(value).encode()
            return b'DLB1' + len(raw).to_bytes(4, 'big') + raw

        good = {'kind': 'dlux-system-backup'}
        shapes = [
            b'', b'DLB1', b'DLB1\x00\x00', header([]), header(None), header({**good, 'encryption': 'text'}),
            header({**good, 'encryption': {'key_source': ['a']}}), header({**good, 'keys': {'locks': {}}}),
            header({'kind': ['x']}), b'DLB1' + (20).to_bytes(4, 'big') + b'\xff' * 20,
            b'DLB1' + (200000).to_bytes(4, 'big') + b'[' * 200000,
        ]
        for number, content in enumerate(shapes):
            default_storage.save(f'dlux_backups/bad-{number}.dlb', ContentFile(content))
            upload = SimpleUploadedFile('bad.dlb', content or b' ')
            self.client.post(reverse('system_backup_upload'), {'backup_file': upload})
        self.assertEqual(self.client.get(reverse('system_backup_page')).status_code, 200)
        self.assertEqual([name for name in default_storage.listdir('dlux_backups')[1] if name.startswith('uploaded')], [])


class ProgressCellLayoutTests(TestCase):
    """The percentage must never be orphaned onto its own line.

    The failure this covers: percentage and status message were one text run
    joined by ' · ', so the spaces around that separator were legal break points.
    A long running-phase message wrapped and stranded "0%" alone on the line
    above, while a short completed message happened to fit — which is why the bug
    only showed at 0%. They are now flex siblings, so the number always shares
    the message's first line.
    """

    LONG_MESSAGE = 'Decrypting 1.2 GB / 9.8 GB of an unusually large container'

    def setUp(self):
        self.SystemBackup = apps.get_model('dlux', 'SystemBackup')
        self.SystemRestore = apps.get_model('dlux', 'SystemRestore')

    def _cell(self, html):
        start = html.index('dlux-backup-progress-status')
        return html[start:html.index('</small>', start)]

    def test_backup_row_keeps_percent_and_message_as_flex_siblings(self):
        from dlux.views.backup_tables import SystemBackupTable

        backup = self.SystemBackup.objects.create(
            requested_by_username='x', status='running',
            progress_percent=0, progress_message=self.LONG_MESSAGE,
        )
        html = SystemBackupTable([backup]).render_progress(record=backup)
        cell = self._cell(html)
        self.assertIn('dlux-backup-progress-percent">0%<', cell)
        self.assertIn(f'dlux-backup-progress-note">{self.LONG_MESSAGE}<', cell)
        # The middot separator is what could break; a gap replaces it.
        self.assertNotIn('·', cell)

    def test_restore_row_keeps_percent_and_message_as_flex_siblings(self):
        from dlux.views.backup_tables import SystemRestoreTable

        restore = self.SystemRestore.objects.create(
            requested_by_username='x', backup_file_path='x.dlb', status='running',
            progress_percent=0, progress_message=self.LONG_MESSAGE, stage='decrypting',
        )
        html = SystemRestoreTable([restore]).render_progress(record=restore)
        cell = self._cell(html)
        self.assertIn('dlux-backup-progress-percent">0%<', cell)
        self.assertIn(f'dlux-backup-progress-note">{self.LONG_MESSAGE}<', cell)
        self.assertNotIn('·', cell)

    def test_finished_rows_show_duration_not_progress(self):
        """A finished run's last progress message is history, not status."""
        from datetime import timedelta

        from dlux.views.backup_tables import SystemBackupTable

        started = timezone.now() - timedelta(minutes=3, seconds=10)
        backup = self.SystemBackup.objects.create(
            requested_by_username='x', status='completed',
            progress_percent=100, progress_message='Backup ready.',
            started_at=started, completed_at=started + timedelta(minutes=3, seconds=10),
        )
        html = SystemBackupTable([backup]).render_progress(record=backup)
        self.assertNotIn('dlux-backup-progress-status', html)
        self.assertNotIn('Backup ready.', html)
        self.assertIn('3m 10s', html)

    def test_stylesheet_defines_the_layout_the_markup_relies_on(self):
        from pathlib import Path

        import dlux

        css = (
            Path(dlux.__file__).parent / 'static' / 'dlux' / 'notifications' / 'css' / 'main.css'
        ).read_text(encoding='utf-8')
        block = css[css.index('.dlux-backup-progress-status'):]
        self.assertIn('display: flex', block)
        self.assertIn('.dlux-backup-progress-percent', block)
        self.assertIn('flex: 0 0 auto', block)
