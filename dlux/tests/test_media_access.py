import os
import re
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import models
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import isolate_apps
from django.urls import reverse

from dlux.files.media import (
    APP_ONLY_MEDIA, PUBLIC_MEDIA, backup_folder_is_public, media_decision, media_name, refused_media,
)
from dlux.files.serving import PROXY_PREFIX, PROXY_SENDS_FROM
from dlux.files.registry import register_document_file, unregister_document_file
from dlux.models import FileVersion, ReportBackup, Scope, ScopeSettings, SystemBackup, SystemSettings
from dlux.system.normalizers import normalize_backup_config
from dlux.tests.document_files_app.models import Paper, Portrait, Ware

PROXY_TEMPLATES = Path(__file__).resolve().parents[1] / 'scaffold' / 'templates' / 'project' / '.proxy'


class MediaNameTests(SimpleTestCase):
    def test_names_are_decoded_and_normalised_like_the_file_server(self):
        self.assertEqual(media_name('/media/papers/a.pdf'), 'papers/a.pdf')
        self.assertEqual(media_name('/media/papers//./a.pdf?download=1'), 'papers/a.pdf')
        self.assertEqual(media_name('/media/papers%2Fa%20b.pdf'), 'papers/a b.pdf')
        self.assertEqual(media_name('/media/public/%2e%2e/papers/a.pdf'), 'papers/a.pdf')

    def test_anything_outside_media_or_climbing_out_is_refused(self):
        for uri in ('', '/static/a.css', '/media/', '/media/..', '/media/papers/../../etc/passwd',
                    '/media/%2e%2e/secret', '/media/a%00b.pdf', '/media/a%5cb.pdf', '/MEDIA/papers/a.pdf'):
            with self.subTest(uri=uri):
                self.assertIsNone(media_name(uri))


class MediaAccessTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        cache.clear()
        self.addCleanup(cache.clear)
        register_document_file(Paper, 'pdf_file')
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        User = get_user_model()
        self.admin = User.objects.create_superuser('media-admin', 'media-admin@example.com', 'pw12345!')
        self.reader = User.objects.create_user('media-reader', password='pw12345!')
        self.reader.user_permissions.add(Permission.objects.get(codename='view_paper'))
        self.stranger = User.objects.create_user('media-stranger', password='pw12345!')
        self.paper = Paper.objects.create(title='Annual report')
        self.paper.pdf_file.save('original.pdf', ContentFile(b'%PDF-1.4'))
        self.name = self.paper.pdf_file.name

    def decide(self, user, name):
        request = RequestFactory().get('/sys/files/media-access/')
        request.user = user
        return media_decision(request, name)

    def ask(self, uri, user=None, **headers):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(reverse('dlux_media_access'), HTTP_X_FORWARDED_URI=uri, **headers)

    def test_a_link_out_of_the_media_folder_is_refused_to_everyone(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, True)
        Path(outside, 'state.json').write_text('{}')
        for folder in ('notes', 'public'):
            os.makedirs(os.path.join(self.media, folder), exist_ok=True)
            os.symlink(outside, os.path.join(self.media, folder, 'away'))
            os.symlink(os.path.join(outside, 'state.json'), os.path.join(self.media, folder, 'k.json'))
            for name in (f'{folder}/k.json', f'{folder}/away/state.json'):
                self.assertFalse(self.decide(self.admin, name), name)
        Path(self.media, 'notes', 'real.txt').write_text('x')
        os.symlink('real.txt', os.path.join(self.media, 'notes', 'inside.txt'))
        self.assertTrue(self.decide(self.stranger, 'notes/inside.txt'))
        # The media folder itself may be a link.
        link = os.path.join(outside, 'media')
        os.symlink(self.media, link)
        with override_settings(MEDIA_ROOT=link):
            self.assertTrue(self.decide(self.stranger, 'notes/real.txt'))

    def test_public_folders_are_served_to_anyone(self):
        from django.contrib.auth.models import AnonymousUser

        for name in ('public/flyer.pdf', 'dlux/branding/logo.png', 'dlux/assets/image/dlux.systemsettings/a.png',
                     'dlux/assets/font/dlux.fonts/a.woff2', 'PUBLIC/flyer.pdf'):
            with self.subTest(name=name):
                self.assertTrue(self.decide(AnonymousUser(), name))

    def test_app_only_folders_are_refused_even_to_a_superuser(self):
        for name in ('dlux_backups/full.dlb', 'DLUX_BACKUPS/full.dlb', 'dlux/assets/private/installer/x/a.msi',
                     'dlux/file_history/document_files_app_paper/1/pdf_file/v1_original.pdf'):
            with self.subTest(name=name):
                self.assertFalse(self.decide(self.admin, name))

    def test_private_media_needs_a_signed_in_user(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertFalse(self.decide(AnonymousUser(), 'profile_pictures/me.png'))
        self.assertTrue(self.decide(self.stranger, 'profile_pictures/me.png'))

    def test_a_document_file_follows_its_document_permission(self):
        self.assertTrue(self.decide(self.reader, self.name))
        self.assertTrue(self.decide(self.admin, self.name))
        self.assertFalse(self.decide(self.stranger, self.name))

    def test_a_case_variant_of_a_document_file_is_refused(self):
        self.assertFalse(self.decide(self.reader, self.name.upper()))

    def test_the_can_access_hook_decides_first(self):
        register_document_file(Paper, 'pdf_file', can_access=lambda request, document, action: request.user == self.stranger)
        self.assertTrue(self.decide(self.stranger, self.name))
        self.assertFalse(self.decide(self.admin, self.name))

    def test_another_scope_hides_the_file(self):
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        other = Scope.objects.create(name='Other branch')
        mine = Scope.objects.create(name='My branch')
        Paper.all_objects.filter(pk=self.paper.pk).update(scope=other)
        self.reader.profile.scope = mine
        self.reader.profile.save()
        cache.clear()
        self.assertFalse(self.decide(self.reader, self.name))

    def test_files_beside_document_files_are_refused_even_to_a_superuser(self):
        # A replaced original, a project's own history copy, an orphan: no document is left to check.
        for name in ('papers/replaced.pdf', 'papers/paper_1_2026-01-01_V2.pdf', 'PAPERS/orphan.pdf'):
            with self.subTest(name=name):
                self.assertFalse(self.decide(self.admin, name))

    def test_an_attachment_follows_its_document_permission(self):
        from django.contrib.auth.models import AnonymousUser

        self.paper.attachment.save('annex.pdf', ContentFile(b'%PDF-1.4'))
        name = self.paper.attachment.name
        self.assertTrue(self.decide(self.reader, name))
        self.assertTrue(self.decide(self.admin, name))
        self.assertFalse(self.decide(self.stranger, name))
        self.assertFalse(self.decide(AnonymousUser(), name))
        self.assertFalse(self.decide(self.reader, name.upper()))

    def test_an_attachment_in_its_own_folder_stays_in_its_documents_scope(self):
        # Break-it R2-041: an attachment outside the document files' folder was served to any signed-in user.
        Paper.all_objects.filter(pk=self.paper.pk).update(attachment='attachments/attach_B1.txt')
        name = 'attachments/attach_B1.txt'
        self.assertTrue(self.decide(self.reader, name))
        self.assertFalse(self.decide(self.stranger, name))
        self.assertFalse(self.decide(self.stranger, name.upper()))
        self.assertTrue(self.decide(self.stranger, 'attachments/unrelated.txt'))
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        other = Scope.objects.create(name='Other branch')
        mine = Scope.objects.create(name='My branch')
        Paper.all_objects.filter(pk=self.paper.pk).update(scope=other)
        self.reader.profile.scope = mine
        self.reader.profile.save()
        cache.clear()
        self.assertFalse(self.decide(self.reader, name))

    def test_other_folders_and_subfolders_need_a_signed_in_user(self):
        for name in ('papers/2026/scan.pdf', 'reports/q1.pdf', 'loose.pdf'):
            with self.subTest(name=name):
                self.assertTrue(self.decide(self.stranger, name))

    def test_a_file_a_document_had_before_is_refused_in_any_folder(self):
        from django.contrib.contenttypes.models import ContentType

        from dlux.models import FileVersion

        FileVersion.objects.create(
            content_type=ContentType.objects.get_for_model(Paper), object_id=self.paper.pk, document_model='Paper',
            version_number=1, active_name_before='scans/2019/old.pdf', archived_file='scans/2019/old_V1.pdf',
        )
        for name in ('scans/2019/old.pdf', 'scans/2019/old_V1.pdf'):
            with self.subTest(name=name):
                self.assertFalse(self.decide(self.admin, name))
        self.assertTrue(self.decide(self.admin, 'scans/2019/other.pdf'))

    def upload_to(self, value):
        """Give `Paper.pdf_file` another upload folder for this test."""
        from dlux.files.media import _upload_folder

        patch = mock.patch.object(Paper._meta.get_field('pdf_file'), 'upload_to', value)
        patch.start()
        _upload_folder.cache_clear()
        self.addCleanup(_upload_folder.cache_clear)
        self.addCleanup(patch.stop)

    def test_the_file_of_a_removed_document_is_refused_when_the_folder_holds_no_other(self):
        self.paper.hard_delete()
        self.assertFalse(Paper.all_objects.exists())
        for user in (self.stranger, self.reader, self.admin):
            for name in (self.name, self.name.upper()):
                with self.subTest(user=user.username, name=name):
                    self.assertFalse(self.decide(user, name))

    def test_a_pdf_upload_is_refused_when_the_document_file_goes_to_another_folder(self):
        from dlux.files.history import record_upload
        from dlux.tests.test_document_history import PdfWriter, pdf_bytes

        if PdfWriter is None:
            self.skipTest('Install django-lux[pdf] to test file history.')
        self.paper.hard_delete()
        register_document_file(Paper, 'pdf_file', file_name=lambda document, field_name: f'filed/{document.pk}.pdf')
        paper = Paper.objects.create(title='Moved')
        paper.pdf_file.save('scan.pdf', ContentFile(pdf_bytes(1)))
        upload = paper.pdf_file.name
        record_upload(paper, '', user=self.admin)
        self.assertEqual(os.path.dirname(upload), 'papers')
        self.assertEqual(os.path.dirname(paper.pdf_file.name), 'filed')
        self.assertTrue(paper.pdf_file.storage.exists(upload))
        for user in (self.stranger, self.reader, self.admin):
            self.assertFalse(self.decide(user, upload))
        self.assertTrue(self.decide(self.reader, paper.pdf_file.name))

    def test_a_removed_documents_files_are_refused_in_a_folder_nothing_tells(self):
        from dlux.models import FileVersion, UserActivityLog

        for remove in (lambda: self.paper.hard_delete(), lambda: Paper.all_objects.filter(pk=self.paper.pk).only('pk').hard_delete()):
            self.paper = Paper.objects.create(title='Filed')
            storage = Paper._meta.get_field('pdf_file').storage
            for name in ('filed/A-17/final.pdf', 'annexes/annex.txt'):
                storage.save(name, ContentFile(b'%PDF-1.4'))
            Paper.all_objects.filter(pk=self.paper.pk).update(pdf_file='filed/A-17/final.pdf', attachment='annexes/annex.txt')
            self.paper = Paper.all_objects.get(pk=self.paper.pk)
            logged = UserActivityLog.objects.filter(model_name__icontains='version').count()
            remove()
            for user in (self.stranger, self.reader, self.admin):
                # The upload that lay beside the final file, too.
                for name in ('filed/A-17/final.pdf', 'FILED/A-17/final.pdf', 'filed/A-17/scan.pdf', 'annexes/annex.txt'):
                    with self.subTest(user=user.username, name=name):
                        self.assertFalse(self.decide(user, name))
            for name in ('filed/A-18/final.pdf', 'filed/A-17/more/final.pdf', 'filed/loose.pdf', 'annexes/other.txt'):
                self.assertTrue(self.decide(self.stranger, name), name)
            self.assertEqual(UserActivityLog.objects.filter(model_name__icontains='version').count(), logged)
            self.assertFalse(FileVersion._base_manager.exclude(scope=None).exists())
            FileVersion._base_manager.all().delete()

    def test_a_removal_after_its_files_are_gone_still_covers_the_upload_beside_them(self):
        from dlux.admin_actions.data_reset import RESET_MODE_PERMANENT, execute_reset

        storage = self.paper.pdf_file.storage
        for name in ('cases/north/final.pdf', 'cases/north/scan.pdf', 'annexes/annex.txt'):
            storage.save(name, ContentFile(b'%PDF-1.4'))
        Paper.all_objects.filter(pk=self.paper.pk).update(pdf_file='cases/north/final.pdf', attachment='annexes/annex.txt')
        keys = ['document_files_app.paper', 'dlux.fileversion']
        results = execute_reset(self.admin, keys, delete_media=True, mode=RESET_MODE_PERMANENT)
        self.assertEqual([result['status'] for result in results], ['deleted', 'empty'])
        self.assertFalse(storage.exists('cases/north/final.pdf'))
        self.assertTrue(storage.exists('cases/north/scan.pdf'))
        self.assertFalse(self.decide(self.stranger, 'cases/north/scan.pdf'))
        self.assertTrue(self.decide(self.stranger, 'annexes/annex.txt'))

    def test_the_note_of_a_removed_document_owns_no_file(self):
        import io
        import zipfile

        from dlux.models import FileVersion
        from dlux.utils.archive import stream_model_into_zip

        self.paper.hard_delete()
        note = FileVersion._base_manager.get()
        self.assertEqual((note.active_name_before, note.archived_file.name), (self.name, ''))
        manifest = {'models': [], 'files': [], 'missing_files': []}
        with zipfile.ZipFile(io.BytesIO(), 'w') as archive:
            stream_model_into_zip(archive, FileVersion, FileVersion._base_manager.all(), manifest)
        self.assertEqual((manifest['files'], manifest['missing_files']), ([], []))

    def test_a_soft_deleted_document_leaves_no_row_and_no_history_view_shows_one(self):
        from dlux.files.history import next_version_number, versions_for
        from dlux.models import FileVersion

        self.paper.delete()
        self.assertFalse(FileVersion._base_manager.exists())
        self.paper.hard_delete()
        self.assertEqual(FileVersion._base_manager.count(), 1)
        self.paper.pk = FileVersion._base_manager.get().object_id
        self.assertFalse(versions_for(self.paper).exists())
        self.assertEqual(next_version_number(self.paper), 1)

    def test_a_removed_documents_file_that_another_record_holds_is_still_served(self):
        from django.contrib.contenttypes.models import ContentType

        from dlux.tests.document_files_app.models import LegacyFileVersion

        Paper.all_objects.filter(pk=self.paper.pk).update(attachment='shared/annex.txt')
        self.paper.refresh_from_db()
        self.paper.attachment.storage.save('shared/annex.txt', ContentFile(b'x'))
        LegacyFileVersion.objects.create(
            content_type=ContentType.objects.get_for_model(Paper), object_id=1, document_model='Paper',
            version_number=1, archived_file='shared/annex.txt',
        )
        self.paper.hard_delete()
        self.assertTrue(self.decide(self.stranger, 'shared/annex.txt'))

    def test_a_removal_goes_on_when_the_storage_cannot_answer(self):
        with mock.patch('django.core.files.storage.FileSystemStorage.exists', side_effect=OSError('down')):
            self.paper.hard_delete()
        self.assertFalse(Paper.all_objects.exists())
        self.assertFalse(self.decide(self.admin, self.name))

    @isolate_apps('dlux.tests.document_files_app')
    def test_the_key_in_an_upload_folder_follows_its_type(self):
        from dlux.files.media import upload_folder

        class Lettered(models.Model):
            number = models.CharField(max_length=20, primary_key=True)
            pdf_file = models.FileField(upload_to=lambda instance, filename: f'lettered/{instance.pk}/{filename}')

            class Meta:
                app_label = 'document_files_app'

        class Unique(models.Model):
            id = models.UUIDField(primary_key=True)
            pdf_file = models.FileField(upload_to=lambda instance, filename: f'unique/{instance.pk}/{filename}')
            hex_file = models.FileField(upload_to=lambda instance, filename: f'unique/{instance.pk.hex}/{filename}')

            class Meta:
                app_label = 'document_files_app'

        class Part(Lettered):
            part_file = models.FileField(upload_to=lambda instance, filename: f'part/{instance.pk}/{filename}')

            class Meta:
                app_label = 'document_files_app'

        plain, dashed = '0b9a6f0e3f0a4c538a4e3f1f4b6f2c11', '0b9a6f0e-3f0a-4c53-8a4e-3f1f4b6f2c11'
        for model, field_name, folder, known in (
            (Lettered, 'pdf_file', 'lettered/A-17', True), (Lettered, 'pdf_file', 'lettered/A/17', False),
            (Part, 'part_file', 'part/A-17', True),
            (Unique, 'pdf_file', f'unique/{dashed}', True), (Unique, 'hex_file', f'unique/{plain}', True),
            (Unique, 'pdf_file', 'unique/exports', False),
        ):
            with self.subTest(folder=folder, field=field_name):
                self.assertEqual(bool(upload_folder(model, field_name).fullmatch(folder)), known)

    def test_a_passing_error_in_an_upload_function_is_not_remembered(self):
        answers = [OSError('down')]

        def folder(instance, filename):
            if answers:
                raise answers.pop()
            return f'later/{filename}'

        self.upload_to(folder)
        self.assertTrue(self.decide(self.stranger, 'later/old.pdf'))
        self.assertFalse(self.decide(self.stranger, 'later/old.pdf'))

    def test_a_dated_upload_folder_is_known_for_every_date(self):
        self.upload_to('dated/%Y/%m/')
        for name in ('dated/2019/03/old.pdf', 'DATED/2026/12/old.pdf'):
            self.assertFalse(self.decide(self.admin, name), name)
        self.assertTrue(self.decide(self.stranger, 'short/2019/3/old.pdf'))
        self.upload_to('short/%Y/%-m')
        self.assertFalse(self.decide(self.admin, 'short/2019/3/old.pdf'))
        self.upload_to('dated/%Y/%m/')
        for name in ('dated/old.pdf', 'dated/2019/old.pdf', 'dated/2019/03/more/old.pdf', 'dated/exports/03/a.pdf',
                     'archive/dated/2019/03/old.pdf'):
            self.assertTrue(self.decide(self.stranger, name), name)

    def test_an_upload_folder_from_a_function_is_known(self):
        self.upload_to(lambda instance, filename: f'{instance.__class__.__name__.lower()}/{filename}')
        self.assertFalse(self.decide(self.admin, 'paper/old.pdf'))
        self.assertTrue(self.decide(self.stranger, 'paper/sub/old.pdf'))

    def test_an_upload_folder_per_record_is_known_for_every_record(self):
        self.upload_to(lambda instance, filename: f'cases/{instance.pk}/files/{filename}')
        for name in ('cases/7/files/old.pdf', 'cases/None/files/old.pdf'):
            self.assertFalse(self.decide(self.admin, name), name)
        self.assertTrue(self.decide(self.stranger, 'cases/exports/files/a.pdf'))

    def test_a_function_that_needs_a_real_record_changes_nothing(self):
        from dlux.files.media import upload_folder

        self.upload_to(lambda instance, filename: f'owners/{instance.created_by.username}/{filename}')
        with self.assertNumQueries(0):
            self.assertIsNone(upload_folder(Paper, 'pdf_file'))
        self.assertTrue(self.decide(self.stranger, 'owners/sami/old.pdf'))

    def test_the_written_form_of_an_upload_folder_does_not_matter(self):
        for value, name in (('./plain', 'plain/old.pdf'), ('plain', 'plain/old.pdf'), (Path('plain/'), 'plain/old.pdf'),
                            ('.hidden/', '.hidden/old.pdf'), ('', 'old.pdf'), ('100%%/', '100%/old.pdf')):
            with self.subTest(upload_to=value):
                self.upload_to(value)
                self.assertFalse(self.decide(self.admin, name))
                self.assertTrue(self.decide(self.stranger, f'elsewhere/{name}'))

    def test_the_folder_is_worked_out_without_running_the_models_defaults(self):
        calls = []
        field = Paper._meta.get_field('title')
        with mock.patch.object(field, '_get_default', lambda: calls.append(1) or 'x'):
            self.upload_to(lambda instance, filename: f'plain/{filename}')
            self.assertFalse(self.decide(self.admin, 'plain/old.pdf'))
        self.assertEqual(calls, [])

    def test_a_file_another_record_holds_in_the_upload_folder_is_still_served(self):
        from django.contrib.contenttypes.models import ContentType

        from dlux.tests.document_files_app.models import LegacyFileVersion

        self.paper.hard_delete()
        LegacyFileVersion.objects.create(
            content_type=ContentType.objects.get_for_model(Paper), object_id=1, document_model='Paper',
            version_number=1, archived_file='papers/held.pdf',
        )
        self.assertTrue(self.decide(self.stranger, 'papers/held.pdf'))
        self.assertFalse(self.decide(self.stranger, 'papers/HELD.pdf'))
        self.assertFalse(self.decide(self.stranger, 'papers/loose.pdf'))

    def test_a_file_elsewhere_costs_one_lookup_per_file_field_of_a_document_model(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as queries:
            self.assertTrue(self.decide(self.stranger, 'reports/q1.pdf'))
        papers = [q['sql'] for q in queries.captured_queries if Paper._meta.db_table in q['sql']]
        # The registered pdf_file and the attachment field.
        self.assertEqual(len(papers), 2, papers)

    def test_a_page_of_files_is_answered_as_each_file_is(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        other = Paper.objects.create(title='Other', attachment='letters/one.pdf', pdf_file='letters/kept/scan.pdf')
        version = FileVersion.objects.create(
            content_type=ContentType.objects.get_for_model(Paper), object_id=other.pk, field_name='pdf_file', version_number=1,
            active_name_before='before/old.pdf', archived_file='before/copy.pdf')
        backup = SystemBackup.objects.create(file_path='somewhere/full.zip')
        SystemBackup.objects.create(file_path='somewhere/part.dlb')
        Ware.objects.create(name='Lamp', contract='deals/lamp.pdf')
        names = [
            self.name, self.name.upper(), 'papers/beside.pdf', 'PAPERS/Beside.pdf', 'papers/sub/free.pdf', 'letters/one.pdf', 'Letters/One.pdf',
            'letters/free.pdf', 'letters/kept/x.pdf', 'free/a.pdf', 'free/ملف.pdf', 'root.pdf', 'public/a.pdf', 'dlux_backups/a.pdf', 'free/a.dlb',
            version.active_name_before, version.archived_file.name, backup.file_path, 'somewhere/part.idx', 'somewhere/free.idx',
            'deals/lamp.pdf', 'Deals/lamp.pdf', 'deals/free.pdf',
        ]
        for name in names:
            Portrait.objects.create(name='x', paper=name)
        for hook in (None, lambda request, paper, action: False, lambda request, paper, action: paper.title == 'Other'):
            unregister_document_file(Paper, 'pdf_file')
            register_document_file(Paper, 'pdf_file', can_access=hook)
            for user in (self.admin, self.reader, self.stranger):
                request = RequestFactory().get('/')
                request.user = user
                with self.subTest(user=user.username):
                    single = {name for name in names if not media_decision(request, name)}
                    self.assertEqual(refused_media(request, Portrait, names), single)
                    self.assertTrue(single)
        with CaptureQueriesContext(connection) as few:
            refused_media(request, Portrait, ['free/0.pdf'])
        with CaptureQueriesContext(connection) as many:
            refused_media(request, Portrait, [f'free/{number}.pdf' for number in range(150)])
        self.assertEqual(len(many), len(few))

    def test_the_file_the_editor_replaced_stays_on_disk_but_no_one_fetches_it(self):
        from dlux.files.history import save_new_version
        from dlux.tests.test_document_history import PdfWriter, pdf_bytes

        if PdfWriter is None:
            self.skipTest('Install django-lux[pdf] to test file history.')
        self.paper.pdf_file.save('signed.pdf', ContentFile(pdf_bytes(2)))
        before = self.paper.pdf_file.name
        with self.captureOnCommitCallbacks(execute=True):
            saved, _ = save_new_version(self.paper, pdf_bytes(1), user=self.admin)
        self.assertTrue(self.paper.pdf_file.storage.exists(before))
        for user in (self.stranger, self.reader, self.admin):
            self.assertFalse(self.decide(user, before))
        self.assertFalse(self.decide(self.stranger, saved))
        self.assertTrue(self.decide(self.reader, saved))

    def test_a_document_file_without_a_public_rule_is_never_served_signed_out(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertFalse(self.decide(AnonymousUser(), self.name))

    def test_the_public_rule_serves_a_document_file_to_anyone(self):
        from django.contrib.auth.models import AnonymousUser

        register_document_file(Paper, 'pdf_file', public=lambda document: document.title == 'Annual report')
        draft = Paper.objects.create(title='Draft')
        draft.pdf_file.save('draft.pdf', ContentFile(b'%PDF-1.4'))
        self.assertTrue(self.decide(AnonymousUser(), self.name))
        self.assertTrue(self.decide(self.stranger, self.name))
        self.assertFalse(self.decide(AnonymousUser(), draft.pdf_file.name))
        self.assertFalse(self.decide(self.stranger, draft.pdf_file.name))
        self.assertTrue(self.decide(self.reader, draft.pdf_file.name))
        self.assertFalse(self.decide(AnonymousUser(), self.name.upper()))

    def test_a_public_document_file_ignores_the_readers_scope(self):
        register_document_file(Paper, 'pdf_file', public=lambda document: True)
        ScopeSettings.objects.update_or_create(pk=1, defaults={'is_enabled': True})
        Paper.all_objects.filter(pk=self.paper.pk).update(scope=Scope.objects.create(name='Other branch'))
        self.stranger.profile.scope = Scope.objects.create(name='My branch')
        self.stranger.profile.save()
        cache.clear()
        self.assertTrue(self.decide(self.stranger, self.name))

    def test_a_soft_deleted_document_is_not_public(self):
        from django.contrib.auth.models import AnonymousUser

        register_document_file(Paper, 'pdf_file', public=lambda document: True)
        self.paper.delete()
        self.assertFalse(self.decide(AnonymousUser(), self.name))

    @override_settings(DLUX_PUBLIC_MEDIA=['products/'], DLUX_APP_ONLY_MEDIA=('exports',))
    def test_projects_add_public_and_app_only_folders(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertTrue(self.decide(AnonymousUser(), 'products/shoe.jpg'))
        self.assertFalse(self.decide(self.admin, 'exports/2026.xlsx'))

    @override_settings(DLUX_PUBLIC_MEDIA=['publication/*.png'], DLUX_APP_ONLY_MEDIA=['reports/*.xlsx'])
    def test_entries_with_a_wildcard_match_files_one_folder_level_per_slash(self):
        from django.contrib.auth.models import AnonymousUser

        for name, allowed in (('publication/mark.png', True), ('PUBLICATION/MARK.PNG', True),
                              ('publication/mark.pdf', False), ('publication/old/mark.png', False),
                              ('publication.png', False)):
            with self.subTest(name=name):
                self.assertEqual(self.decide(AnonymousUser(), name), allowed)
        self.assertFalse(self.decide(self.admin, 'reports/2026.xlsx'))
        self.assertTrue(self.decide(self.admin, 'reports/2026.csv'))

    @override_settings(ROOT_URLCONF='dlux.tests.urls_with_prefix_mount')
    def test_the_proxy_uri_reaches_a_prefixed_mount(self):
        def ask_root(user=None):
            self.client.logout()
            if user is not None:
                self.client.force_login(user)
            return self.client.get('/sys/files/media-access/', HTTP_X_FORWARDED_URI=f'/media/{self.name}')

        self.assertEqual(reverse('dlux_media_access'), '/dlux/sys/files/media-access/')
        self.assertEqual(ask_root(self.reader).status_code, 204)
        self.assertEqual(ask_root(self.stranger).status_code, 403)
        self.assertEqual(ask_root().status_code, 403)
        self.assertEqual(self.ask(f'/media/{self.name}', self.reader).status_code, 204)

    @override_settings(ROOT_URLCONF='dlux.tests.urls_with_own_media_access')
    def test_a_project_route_at_the_proxy_uri_wins(self):
        self.client.force_login(self.reader)
        root = self.client.get('/sys/files/media-access/', HTTP_X_FORWARDED_URI=f'/media/{self.name}')
        self.assertEqual(root.status_code, 403)
        self.assertEqual(self.ask(f'/media/{self.name}', self.reader).status_code, 204)

    def test_signed_out_requests_look_up_only_public_registrations(self):
        from django.contrib.auth.models import AnonymousUser

        with self.assertNumQueries(0):
            self.assertFalse(self.decide(AnonymousUser(), self.name))

    def test_endpoint_answers_204_or_403_and_is_never_cached(self):
        allowed = self.ask(f'/media/{self.name}', self.reader)
        self.assertEqual(allowed.status_code, 204)
        self.assertEqual(allowed['Cache-Control'], 'no-store')
        self.assertEqual(self.ask(f'/media/{self.name}', self.stranger).status_code, 403)
        self.assertEqual(self.ask(f'/media/{self.name}').status_code, 403)
        self.assertEqual(self.ask('/media/dlux/branding/logo.png').status_code, 204)

    def test_endpoint_reads_only_the_proxy_header(self):
        response = self.client.get(reverse('dlux_media_access'), HTTP_X_ORIGINAL_URI='/media/public/a.pdf')
        self.assertEqual(response.status_code, 403)

    def test_endpoint_refuses_unsafe_methods(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('dlux_media_access'), HTTP_X_FORWARDED_URI='/media/public/a.pdf')
        self.assertEqual(response.status_code, 405)


class BackupMediaTests(TestCase):
    """Backups are refused wherever they are written, not only in `dlux_backups/`."""

    def setUp(self):
        self.settings_obj = SystemSettings.load()
        self.settings_obj.is_configured = True
        self.settings_obj.save()
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = get_user_model().objects.create_superuser('backup-admin', 'backup-admin@example.com', 'pw12345!')

    def use_folder(self, folder):
        self.settings_obj.backup_config = normalize_backup_config({'auto_export_target': folder})
        self.settings_obj.save(update_fields=['backup_config'])
        cache.clear()

    def decide(self, user, name):
        request = RequestFactory().get('/sys/files/media-access/')
        request.user = user
        return media_decision(request, name)

    def test_the_configured_backup_folder_is_refused_even_to_a_superuser(self):
        self.use_folder('backups/system')
        for name in ('backups/system/system-abc.dlb', 'backups/system/system-abc.idx',
                     'backups/system/uploaded-20261106-101500.dlb', 'backups/system/notes.txt',
                     'BACKUPS/System/system-abc.idx'):
            with self.subTest(name=name):
                self.assertFalse(self.decide(self.admin, name))
        self.assertTrue(self.decide(self.admin, 'backups/other/notes.txt'))
        self.client.force_login(self.admin)
        response = self.client.get(reverse('dlux_media_access'), HTTP_X_FORWARDED_URI='/media/backups/system/system-abc.idx')
        self.assertEqual(response.status_code, 403)

    def test_the_folder_is_read_per_request(self):
        self.use_folder('vault')
        self.assertFalse(self.decide(self.admin, 'vault/system-abc.idx'))
        self.use_folder('dlux_backups')
        self.assertTrue(self.decide(self.admin, 'vault/notes.txt'))

    def test_a_backup_archive_is_refused_in_any_folder(self):
        from django.contrib.auth.models import AnonymousUser

        for name in ('papers/system-abc.dlb', 'public/full.dlb', 'Exports/FULL.DLB'):
            with self.subTest(name=name):
                self.assertFalse(self.decide(self.admin, name))
                self.assertFalse(self.decide(AnonymousUser(), name))

    def test_backups_left_in_a_former_folder_stay_refused(self):
        SystemBackup.objects.create(requested_by_username='system', file_path='old_vault/system-abc.dlb')
        ReportBackup.objects.create(user=self.admin, file_path='old_reports/report-abc.zip')
        self.use_folder('new_vault')
        for name in ('old_vault/system-abc.idx', 'OLD_VAULT/system-abc.IDX', 'old_reports/report-abc.zip'):
            with self.subTest(name=name):
                self.assertFalse(self.decide(self.admin, name))
        self.assertTrue(self.decide(self.admin, 'old_vault/notes.txt'))

    @override_settings(DLUX_PUBLIC_MEDIA=['exports/'], DLUX_CONFIG={'reports': {'backup_storage_prefix': 'exports/reports'}})
    def test_the_report_backup_folder_is_refused_even_inside_a_public_folder(self):
        from django.contrib.auth.models import AnonymousUser

        self.assertFalse(self.decide(AnonymousUser(), 'exports/reports/abc.zip'))
        self.assertFalse(self.decide(self.admin, 'exports/reports/abc.zip'))
        self.assertTrue(self.decide(AnonymousUser(), 'exports/catalogue.pdf'))

    def test_refusals_to_signed_out_visitors_stay_query_free(self):
        from django.contrib.auth.models import AnonymousUser

        with self.assertNumQueries(0):
            self.assertFalse(self.decide(AnonymousUser(), 'backups/system/system-abc.idx'))

    @override_settings(DLUX_PUBLIC_MEDIA=['exports/', 'gallery/*'])
    def test_public_folders_cannot_hold_backups(self):
        for folder in ('public', 'public/backups', 'PUBLIC/backups', 'dlux/branding', 'dlux/assets/image/x',
                       'dlux/assets/font', 'exports', 'exports/system', 'gallery'):
            with self.subTest(folder=folder):
                self.assertTrue(backup_folder_is_public(folder))
        for folder in ('dlux_backups', 'backups/system', 'publicity', 'dlux', 'dlux/assets', 'gallery/old', ''):
            with self.subTest(folder=folder):
                self.assertFalse(backup_folder_is_public(folder))


class ProxyTemplateTests(SimpleTestCase):
    """The generated proxies must agree with `dlux.files.media` on what is public."""

    def test_caddy_public_matcher_lists_exactly_the_public_folders(self):
        text = (PROXY_TEMPLATES / 'Caddyfile.tmpl').read_text(encoding='utf-8')
        line = re.search(r'@public_media path (.+)', text).group(1).split()
        self.assertEqual(sorted(line), sorted(f'/media/{prefix}*' for prefix in PUBLIC_MEDIA))
        self.assertIn('uri /sys/files/media-access/', text)
        self.assertNotIn('handle_path /media/*', text)

    def test_nginx_serves_public_folders_and_asks_the_app_for_the_rest(self):
        text = (PROXY_TEMPLATES / 'default.conf.template.tmpl').read_text(encoding='utf-8')
        public = re.findall(r'location \^~ /media/(\S+) \{\n        root /app;\n', text)
        self.assertEqual(sorted(public), sorted(PUBLIC_MEDIA))
        self.assertIn('auth_request /_dlux_media_access;', text)
        self.assertIn('proxy_set_header X-Forwarded-Uri $request_uri;', text)
        # The one alias onto the media folder is the route only nginx itself can enter.
        self.assertEqual(text.count('alias /app/media/'), 1)
        self.assertRegex(text, r'location /_dlux_send/ \{\n        internal;\n        alias /app/media/;\n')

    def test_both_proxies_say_that_they_can_send_files(self):
        caddy = (PROXY_TEMPLATES / 'Caddyfile.tmpl').read_text(encoding='utf-8')
        nginx = (PROXY_TEMPLATES / 'default.conf.template.tmpl').read_text(encoding='utf-8')
        self.assertEqual(f'HTTP_{"X-Dlux-Send-From".upper().replace("-", "_")}', PROXY_SENDS_FROM)
        self.assertIn('header_up X-Dlux-Send-From /app/media\n', caddy)
        self.assertIn('proxy_set_header X-Dlux-Send-From /app/media;\n', nginx)
        self.assertIn(f'@dlux_send header X-Accel-Redirect {PROXY_PREFIX}*\n', caddy)
        self.assertIn(f'location {PROXY_PREFIX} {{', nginx)

    def test_backups_stay_blocked_at_the_proxy(self):
        self.assertIn('dlux_backups/', APP_ONLY_MEDIA)
        for template in ('Caddyfile.tmpl', 'default.conf.template.tmpl'):
            self.assertIn('/media/dlux_backups/', (PROXY_TEMPLATES / template).read_text(encoding='utf-8'))


MEDIA_CSP = "default-src 'none'; sandbox"
MAINTENANCE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"
)
# name → (Content-Security-Policy, Content-Disposition) the proxy must send; every file gets nosniff.
SERVED_HEADERS = {
    'attachments/x.html': (MEDIA_CSP, 'attachment'),
    'attachments/pic.svg': (MEDIA_CSP, 'attachment'),
    'attachments/feed.xml': (MEDIA_CSP, 'attachment'),
    'attachments/run.js': (MEDIA_CSP, 'attachment'),
    'attachments/page.xhtml': (MEDIA_CSP, 'attachment'),
    'attachments/no_extension': (MEDIA_CSP, 'attachment'),
    'attachments/notes.txt': (MEDIA_CSP, 'attachment'),
    'attachments/photo.png': (MEDIA_CSP, None),
    'attachments/PHOTO.JPG': (MEDIA_CSP, None),
    'attachments/scan.pdf': (None, None),
    'attachments/SCAN.PDF': (None, None),
    'public/flyer.svg': (MEDIA_CSP, 'attachment'),
    'public/flyer.html': (MEDIA_CSP, 'attachment'),
    'dlux/branding/logo.png': (MEDIA_CSP, None),
    'dlux/branding/logo.svg': (MEDIA_CSP, 'attachment'),
    'dlux/assets/font/dlux.fonts/a.woff2': (MEDIA_CSP, 'attachment'),
}


class ProxyServingHeadersTests(SimpleTestCase):
    """How the generated proxies serve a stored file (break-it R2-001): an
    uploaded page or SVG must never run as this site, while images and PDF
    stay inline for previews and the PDF viewer."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from dlux.scaffold.project import create_project

        cls._tmp = tempfile.TemporaryDirectory()
        target = Path(cls._tmp.name) / 'demo'
        create_project('demo', str(target), image='demo:latest', repo='acme/demo', interactive=False)
        cls.proxy = target / '.proxy'
        cls.caddyfile = (cls.proxy / 'Caddyfile').read_text(encoding='utf-8')
        cls.nginx = (cls.proxy / 'default.conf.template').read_text(encoding='utf-8')

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()
        super().tearDownClass()

    def test_caddy_imports_the_media_headers_in_both_media_routes(self):
        snippet = re.search(r'^\(dlux_media_headers\) \{\n(.*?)^\}\n', self.caddyfile, re.S | re.M)
        self.assertIsNotNone(snippet, 'the Caddyfile has no dlux_media_headers snippet')
        body = snippet.group(1)
        self.assertIn('header X-Content-Type-Options "nosniff"', body)
        self.assertIn(f'header @dlux_media_sandboxed Content-Security-Policy "{MEDIA_CSP}"', body)
        self.assertIn('header @dlux_media_download Content-Disposition "attachment"', body)
        for opening in ('handle @public_media {', 'handle /media/* {'):
            with self.subTest(route=opening):
                start = self.caddyfile.index(opening)
                block = self.caddyfile[start:self.caddyfile.index('file_server', start)]
                self.assertIn('import dlux_media_headers', block)

    def test_nginx_sends_the_media_headers_in_every_media_location(self):
        self.assertIn('map $uri $dlux_media_csp {', self.nginx)
        self.assertIn('map $uri $dlux_media_disposition {', self.nginx)
        locations = re.findall(r'^    location (?:\^~ )?/media/(?!dlux_backups/)\S* \{\n(.*?)^    \}\n', self.nginx, re.S | re.M)
        self.assertEqual(len(locations), len(PUBLIC_MEDIA) + 1)
        for body in locations:
            self.assertIn('add_header X-Content-Type-Options "nosniff";', body)
            self.assertIn('add_header Content-Security-Policy $dlux_media_csp;', body)
            self.assertIn('add_header Content-Disposition $dlux_media_disposition;', body)

    def test_the_maintenance_page_carries_its_csp_in_both_proxies(self):
        self.assertEqual(self.caddyfile.count(f'header Content-Security-Policy "{MAINTENANCE_CSP}"'), 2)
        self.assertIn(f'add_header Content-Security-Policy "{MAINTENANCE_CSP}" always;', self.nginx)
        self.assertIn(f'add_header Content-Security-Policy "{MAINTENANCE_CSP}";', self.nginx)

    # Live: the generated files in a real Caddy and nginx, with a stub `web` that grants every file.

    def _require_images(self):
        import subprocess

        if not shutil.which('docker'):
            self.skipTest('docker is not available')
        for image in ('caddy:latest', 'nginx:latest'):
            probe = subprocess.run(['docker', 'image', 'inspect', image], capture_output=True, text=True)
            if probe.returncode != 0:
                self.skipTest(f'{image} is not available locally (no daemon, or the image was never pulled)')

    def _start_stack(self, kind):
        import os
        import subprocess

        self._require_images()
        root = Path(tempfile.mkdtemp(dir=self._tmp.name))
        media, runtime = root / 'media', root / 'runtime'
        for name in SERVED_HEADERS:
            path = media / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('<html><body><script>document.title="ran"</script></body></html>', encoding='utf-8')
        page = runtime / 'proxy' / 'maintenance'
        page.mkdir(parents=True)
        (page / 'index.html').write_text('<!doctype html><title>maintenance</title>', encoding='utf-8')
        (runtime / 'state').mkdir()
        stub = root / 'stub'
        stub.write_text(':8000 {\n\trespond /sys/files/media-access/ 204\n\trespond 503\n}\n', encoding='utf-8')
        for path in (root, media, runtime, *root.rglob('*')):
            path.chmod(0o755 if path.is_dir() else 0o644)

        tag = f'dlux-media-headers-{kind}-{os.getpid()}'
        run = lambda *args: subprocess.run(['docker', *args], capture_output=True, text=True, timeout=120)  # noqa: E731
        self.assertEqual(run('network', 'create', tag).returncode, 0)
        self.addCleanup(run, 'network', 'rm', tag)
        started = run('run', '-d', '--rm', '--pull', 'never', '--name', f'{tag}-web', '--network', tag,
                      '--network-alias', 'web', '-v', f'{stub}:/etc/caddy/Caddyfile:ro', 'caddy:latest')
        self.assertEqual(started.returncode, 0, started.stderr)
        self.addCleanup(run, 'rm', '-f', f'{tag}-web')
        mounts = ['-v', f'{media}:/app/media:ro', '-v', f'{runtime}:/opt/dlux-runtime:ro']
        if kind == 'caddy':
            proxy = ['-v', f"{self.proxy / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", 'caddy:latest']
        else:
            proxy = ['-e', 'NGINX_SERVER_NAME=localhost', '-e', 'NGINX_MAX_SIZE=10M', '-e', 'NGINX_ENVSUBST_FILTER=NGINX_',
                     '-v', f"{self.proxy / 'default.conf.template'}:/etc/nginx/templates/default.conf.template:ro",
                     'nginx:latest']
        started = run('run', '-d', '--rm', '--pull', 'never', '--name', tag, '--network', tag,
                      '-p', '127.0.0.1::80', *mounts, *proxy)
        self.assertEqual(started.returncode, 0, started.stderr)
        self.addCleanup(run, 'rm', '-f', tag)
        port = run('port', tag, '80/tcp').stdout.split()[0].rsplit(':', 1)[1]
        return f'http://127.0.0.1:{port}', runtime

    def _get(self, url):
        import time
        import urllib.error
        import urllib.request

        for _ in range(50):
            try:
                with urllib.request.urlopen(url, timeout=10) as response:
                    return response.status, response.headers
            except urllib.error.HTTPError as exc:
                return exc.code, exc.headers
            except (urllib.error.URLError, ConnectionError):
                time.sleep(0.2)
        self.fail(f'{url} never answered')

    def _assert_live_headers(self, kind):
        base, runtime = self._start_stack(kind)
        for name, (csp, disposition) in SERVED_HEADERS.items():
            with self.subTest(proxy=kind, name=name):
                status, headers = self._get(f'{base}/media/{name}')
                self.assertEqual(status, 200)
                self.assertEqual(headers.get('X-Content-Type-Options'), 'nosniff')
                self.assertEqual(headers.get('Content-Security-Policy'), csp)
                self.assertEqual(headers.get('Content-Disposition'), disposition)
        with self.subTest(proxy=kind, name='maintenance assets'):
            status, headers = self._get(f'{base}/_dlux/maintenance/index.html')
            self.assertEqual(status, 200)
            self.assertEqual(headers.get('Content-Security-Policy'), MAINTENANCE_CSP)
        (runtime / 'state' / 'maintenance').write_text('', encoding='utf-8')
        with self.subTest(proxy=kind, name='maintenance page on 503'):
            status, headers = self._get(f'{base}/vault/')
            self.assertEqual(status, 503)
            self.assertEqual(headers.get('Content-Security-Policy'), MAINTENANCE_CSP)

    def test_caddy_serves_active_files_as_sandboxed_downloads(self):
        self._assert_live_headers('caddy')

    def test_nginx_serves_active_files_as_sandboxed_downloads(self):
        self._assert_live_headers('nginx')
