"""Static URLs change with every release.

A generated stack's proxy serves /static/ as immutable for a year, so a plain
{% static %} project script kept its old copy in the browser after an upgrade
(found upgrading Trademarks to DjangoLux 1.16.5). dlux_settings() now swaps
Django's default static storage for VersionedStaticFilesStorage, whose URLs
carry ?v=<DjangoLux version>-<project version>.
"""
from dlux.tests.harness import setup_test_environment

setup_test_environment()

import json
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.template import Context, Template
from django.test import SimpleTestCase, override_settings

from dlux import __version__
from dlux import static_storage
from dlux.static_storage import COLLECTED_MARK, release_revision
from dlux.templatetags.dlux_tags import dlux_static
from dlux.utils.settings import DEFAULT_STATIC_BACKEND, VERSIONED_STATIC_BACKEND, dlux_settings

VERSIONED_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': VERSIONED_STATIC_BACKEND},
}


def _settings_scope(**extra):
    return {'INSTALLED_APPS': [], 'MIDDLEWARE': [], 'TEMPLATES': [], **extra}


class DluxSettingsStorageTests(SimpleTestCase):
    def test_a_project_without_storages_gets_versioned_static_files(self):
        scope = _settings_scope()
        dlux_settings(scope)
        self.assertEqual(scope['STORAGES']['staticfiles']['BACKEND'], VERSIONED_STATIC_BACKEND)
        self.assertEqual(scope['STORAGES']['default']['BACKEND'], 'django.core.files.storage.FileSystemStorage')

    def test_the_default_static_backend_is_swapped_and_the_rest_kept(self):
        """Decrees sets STORAGES with its own default storage and Django's static one."""
        storages = {
            'default': {'BACKEND': 'documents.storage.DocumentStorage'},
            'staticfiles': {'BACKEND': DEFAULT_STATIC_BACKEND, 'OPTIONS': {'location': '/app/staticfiles'}},
        }
        scope = _settings_scope(STORAGES=storages)
        dlux_settings(scope)
        self.assertEqual(scope['STORAGES']['default'], {'BACKEND': 'documents.storage.DocumentStorage'})
        self.assertEqual(scope['STORAGES']['staticfiles'], {
            'BACKEND': VERSIONED_STATIC_BACKEND, 'OPTIONS': {'location': '/app/staticfiles'},
        })
        self.assertEqual(storages['staticfiles']['BACKEND'], DEFAULT_STATIC_BACKEND, 'the project dict is not mutated')

    def test_a_chosen_static_backend_and_the_opt_out_are_respected(self):
        manifest = 'django.contrib.staticfiles.storage.ManifestStaticFilesStorage'
        scope = _settings_scope(STORAGES={'default': {}, 'staticfiles': {'BACKEND': manifest}})
        dlux_settings(scope)
        self.assertEqual(scope['STORAGES']['staticfiles']['BACKEND'], manifest)

        scope = _settings_scope(DLUX_VERSIONED_STATIC=False)
        dlux_settings(scope)
        self.assertNotIn('STORAGES', scope)


@override_settings(STORAGES=VERSIONED_STORAGES, STATIC_URL='/static/', DEBUG=False)
class VersionedStaticUrlTests(SimpleTestCase):
    def setUp(self):
        release_revision.cache_clear()
        self.addCleanup(release_revision.cache_clear)

    def _static(self, path):
        return Template("{% load static %}{% static path %}").render(Context({'path': path}))

    def test_static_urls_carry_the_release(self):
        self.assertEqual(self._static('documents/js/phase4_cases.js'), f'/static/documents/js/phase4_cases.js?v={__version__}')

    def test_the_project_version_joins_the_release(self):
        with tempfile.TemporaryDirectory() as base:
            Path(base, 'release-manifest.json').write_text(json.dumps({'version': '2.2.2'}), encoding='utf-8')
            with self.settings(BASE_DIR=base):
                release_revision.cache_clear()
                url = self._static('documents/js/phase4_cases.js')
        self.assertEqual(url, f'/static/documents/js/phase4_cases.js?v={__version__}-2.2.2')

    def test_dlux_static_adds_no_second_version(self):
        url = dlux_static('dlux/base/js/lazy.js')
        self.assertEqual(url, f'/static/dlux/base/js/lazy.js?v={__version__}')
        self.assertEqual(url.count('v='), 1)


@override_settings(STORAGES=VERSIONED_STORAGES, STATIC_URL='/static/', DEBUG=False)
class FilesOfTheEarlierReleaseTests(SimpleTestCase):
    """Web answers with a new release a moment before its files are collected."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        changed = override_settings(STATIC_ROOT=folder.name)
        changed.enable()
        self.addCleanup(changed.disable)
        self.now = 1000.0
        for patcher in (
            mock.patch.object(static_storage, '_collected', {'yes': False, 'look_at': 0.0}),
            mock.patch.object(static_storage.time, 'monotonic', lambda: self.now),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def url(self):
        self.now += 2
        return dlux_static('dlux/base/js/lazy.js')

    def collect(self):
        call_command('collectstatic', '--noinput', '--clear', verbosity=0)

    def test_until_then_the_address_is_another_one(self):
        address = '/static/dlux/base/js/lazy.js?v=' + release_revision()
        self.assertEqual(self.url(), f'{address}-early')
        (self.root / COLLECTED_MARK).write_text('1.19.4\n', encoding='utf-8')
        self.assertEqual(self.url(), f'{address}-early')
        self.collect()
        self.assertEqual((self.root / COLLECTED_MARK).read_text(encoding='utf-8').strip(), release_revision())
        self.assertTrue((self.root / 'dlux/base/js/lazy.js').is_file())
        self.assertEqual(self.url(), address)
        # Collected again, as every start of the worker does: the address stays.
        (self.root / COLLECTED_MARK).unlink()
        self.assertEqual(self.url(), address)

    def test_the_mark_is_looked_for_once_a_second(self):
        self.url()
        with mock.patch.object(Path, 'read_text', side_effect=AssertionError('read again')):
            for _ in range(100):
                dlux_static('dlux/base/js/lazy.js')

    def test_what_is_kept_in_the_process_changes_with_it(self):
        from dlux.joined_styles import joined_css, stylesheets
        from dlux.templatetags.dlux_tags import dlux_asset_bundles

        tokens = next((token,) for token in stylesheets() if '/static/' in joined_css((token,)))
        self.now += 2
        early = json.dumps(dlux_asset_bundles()), joined_css(tokens)
        self.collect()
        self.now += 2
        after = json.dumps(dlux_asset_bundles()), joined_css(tokens)
        self.assertEqual(['-early' in text for text in early + after], [True, True, False, False])

    def test_a_test_run_does_not_look(self):
        """A project's STATIC_ROOT holds whatever was collected last."""
        for test_run, ending in ((True, ''), (False, '-early')):
            with self.subTest(test_run=test_run), \
                    mock.patch('dlux.utils.settings._is_test_process', lambda: test_run), \
                    mock.patch.object(static_storage, '_collected', {'yes': None, 'look_at': 0.0}):
                self.assertTrue(self.url().endswith(f'?v={release_revision()}{ending}'))

    def test_a_dry_run_leaves_no_mark(self):
        call_command('collectstatic', '--noinput', '--dry-run', verbosity=0)
        self.assertFalse((self.root / COLLECTED_MARK).exists())

    def test_files_served_from_elsewhere_have_one_address(self):
        for root in (None, '', str(self.root / 'not-here')):
            with self.subTest(root=root), self.settings(STATIC_ROOT=root), \
                    mock.patch.object(static_storage, '_collected', {'yes': False, 'look_at': 0.0}):
                self.assertTrue(self.url().endswith(f'?v={release_revision()}'))

    def test_a_storage_without_the_mark_has_one_address(self):
        """Django's own (DLUX_VERSIONED_STATIC = False) or one that the project chose."""
        storages = {**VERSIONED_STORAGES, 'staticfiles': {'BACKEND': DEFAULT_STATIC_BACKEND}}
        with self.settings(STORAGES=storages), mock.patch('dlux.utils.settings._is_test_process', lambda: False), \
                mock.patch.object(static_storage, '_collected', {'yes': None, 'look_at': 0.0}):
            self.assertTrue(self.url().endswith(f'?v={release_revision()}'))

    def test_the_mark_is_where_the_storage_puts_the_files(self):
        with tempfile.TemporaryDirectory() as other:
            storages = {**VERSIONED_STORAGES, 'staticfiles': {'BACKEND': VERSIONED_STATIC_BACKEND, 'OPTIONS': {'location': other}}}
            with self.settings(STORAGES=storages):
                self.assertTrue(self.url().endswith('-early'))
                self.collect()
                self.assertTrue(Path(other, COLLECTED_MARK).is_file())
                self.assertTrue(self.url().endswith(f'?v={release_revision()}'))


@override_settings(STATIC_URL='/static/', DEBUG=False)
class DluxStaticWithoutVersionedStorageTests(SimpleTestCase):
    def test_dlux_static_still_versions_on_django_default_storage(self):
        release_revision.cache_clear()
        self.assertEqual(dlux_static('dlux/base/js/lazy.js'), f'/static/dlux/base/js/lazy.js?v={__version__}')
