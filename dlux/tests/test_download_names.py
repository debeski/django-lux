"""The names of the downloads DjangoLux makes of a whole site, and that no name is read back."""
import os
import re
from datetime import datetime, timezone as fixed
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux.backup import get_system_backup_storage_prefix
from dlux.tests.test_backup_chains import ChainTestCase
from dlux.utils.download_names import download_name
from dlux.views import options

User = get_user_model()
MADE = datetime(2026, 12, 29, 23, 30, tzinfo=fixed.utc)


@override_settings(BASE_DIR='/srv/Harbour Office', TIME_ZONE='UTC')
class DownloadNameTests(ChainTestCase):
    def setUp(self):
        super().setUp()
        self._config()
        self.boss = User.objects.create_superuser('boss', 'b@example.com', 'bosspass123')
        self.client = Client()
        self.client.force_login(self.boss)

    def _name(self, route, *args, **query):
        header = self.client.get(reverse(route, args=args), query)['Content-Disposition']
        return re.fullmatch(r'attachment; filename="([^"]+)"', header)[1]

    def _made(self, backup):
        self.SystemBackup.objects.filter(pk=backup.pk).update(completed_at=MADE)
        return backup.token

    def test_a_system_backup_names_its_project_its_kind_and_the_minute(self):
        full = self._full()
        Group.objects.create(name='one')
        increment = self._increment()
        self.assertEqual(self._name('system_backup_download', self._made(full)),
                         'dlux-harbour-office-backup-2026-12-29-2330.dlb')
        self.assertEqual(self._name('system_backup_download', self._made(increment)),
                         'dlux-harbour-office-backup-increment-1-2026-12-29-2330.dlb')
        self.assertEqual(self._name('system_backup_chain_download', self._made(increment)),
                         'dlux-harbour-office-backup-chain-1-2026-12-29-2330.zip')

    def test_the_other_downloads_of_a_site_follow_the_same_rule(self):
        stamp = r'\d{4}-\d\d-\d\d-\d{4}'
        for (route, args, query), name in {
            ('system_settings_export', (), ()): rf'settings-{stamp}\.json',
            ('reports_backup_zip', (), (('window', 'week'),)): rf'report-backup-week-{stamp}\.zip',
            ('reports_overview_xlsx', (), (('window', 'month'),)): rf'entries-month-{stamp}\.xlsx',
            ('user_report_xlsx', (self.boss.pk,), (('window', 'week'),)):
                rf'user-report-{self.boss.pk}-week-{stamp}\.xlsx',
        }.items():
            with self.subTest(route=route):
                self.assertRegex(self._name(route, *args, **dict(query)), rf'^dlux-harbour-office-{name}$')

    def test_the_time_is_the_sites_own(self):
        with override_settings(TIME_ZONE='Africa/Tripoli'), timezone.override('America/New_York'):
            self.assertEqual(download_name('backup', extension='dlb', when=MADE),
                             'dlux-harbour-office-backup-2026-12-30-0130.dlb')

    def test_a_site_without_an_english_name_is_called_by_its_address(self):
        arabic = apps.get_model('dlux', 'SystemSettings')(system_names={'ar': 'ميناء', 'en': ''})
        for address, project in (
            ('https://harbour.example.org', 'harbour-example-org'), ('https://www.Port-2.example.org:8443/x', 'port-2-example-org'),
            ('http://localhost:90', 'project'), ('http://192.0.2.7', 'project'), ('https://[2001:db8::1]/', 'project'),
            ('https://[broken', 'project'), ('https://ميناء.example', 'project'), ('', 'project'),
        ):
            with self.subTest(address=address), override_settings(BASE_DIR='/app'), patch.dict(os.environ, BASE_URL=address):
                self.assertEqual(download_name('backup', extension='dlb', when=MADE, system_settings=arabic),
                                 f'dlux-{project}-backup-2026-12-29-2330.dlb')

    @patch.dict(os.environ, BASE_URL='')
    def test_a_name_holds_only_what_every_system_takes(self):
        SystemSettings = apps.get_model('dlux', 'SystemSettings')
        for system_name, project in (
            ('Harbour: "Office" / 2 * <main>?', 'harbour-office-2-main'), ('Café Straße', 'cafe-strae'),
            ('ميناء', 'project'), ('x' * 200, 'x' * 60),
        ):
            with self.subTest(system_name=system_name), override_settings(BASE_DIR='/app'):
                name = download_name('backup', extension='dlb', when=MADE,
                                     system_settings=SystemSettings(system_names={'en': system_name}))
                self.assertEqual(name, f'dlux-{project}-backup-2026-12-29-2330.dlb')

    def test_the_earlier_address_of_the_project_slug_stays(self):
        self.assertEqual(options._resolve_project_export_slug(), 'harbour-office')


class AnyNameRestoresTests(ChainTestCase):
    NAMES = ('dlux-system-backup-2026-12-29.dlb', 'dlux-harbour-office-backup-2026-12-29-1430.dlb',
             'نسخة (2).dlb', 'renamed.bin')

    def setUp(self):
        super().setUp()
        self._config(run_in_background=False)
        User.objects.create_superuser('boss', 'b@example.com', 'bosspass123')
        Group.objects.create(name='kept')
        backup = self._full()
        with default_storage.open(backup.file_path, 'rb') as stream:
            self.content = stream.read()
        self.folder = get_system_backup_storage_prefix()

    def _restore_file(self, stored):
        cache.clear()  # The notice of the previous restore counts as the same one.
        Group.objects.filter(name='kept').delete()
        client = Client()
        self.assertTrue(client.login(username='boss', password='bosspass123'))
        client.post(reverse('system_restore_start'), {
            'current_password': 'bosspass123', 'confirm_replace': 'yes', 'backup_file_name': stored,
        })
        restore = self.SystemRestore.objects.get(backup_file_path=f'{self.folder}/{stored}')
        self.assertEqual(restore.status, 'completed', restore.error)
        self.assertTrue(Group.objects.filter(name='kept').exists())

    def test_an_upload_is_restored_whatever_its_name(self):
        for name in self.NAMES:
            with self.subTest(name=name):
                before = set(default_storage.listdir(self.folder)[1])
                client = Client()
                client.login(username='boss', password='bosspass123')
                client.post(reverse('system_backup_upload'), {'backup_file': ContentFile(self.content, name=name)})
                [stored] = set(default_storage.listdir(self.folder)[1]) - before
                self._restore_file(stored)

    def test_a_file_copied_into_the_folder_is_restored_whatever_its_name(self):
        for name in self.NAMES[:3]:
            with self.subTest(name=name):
                self._restore_file(default_storage.save(f'{self.folder}/{name}', ContentFile(self.content)).rsplit('/', 1)[-1])
