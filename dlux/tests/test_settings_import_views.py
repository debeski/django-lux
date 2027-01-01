"""End-to-end behaviour of the Options-page config import.

The change-set logic is unit tested in test_settings_diff.py. These cover the
parts that only exist once a request, a database and a session are involved:
permissions, that nothing is written until apply, that the snapshot is real,
and that revert puts back what was there.
"""
import json
import os
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from dlux.models import SystemSettings, SystemSettingsSnapshot
from dlux.tests.harness import password_typed
from dlux.system.normalizers import email_config_fingerprint, normalize_email_config
from dlux.utils import export_system_settings_payload
from dlux.views.options import _record_email_verification

User = get_user_model()


def _upload(settings_dict, name='config.json'):
    payload = {'format': 'django-lux.system-settings', 'dlux_version': '1.8.0',
               'settings': settings_dict}
    return SimpleUploadedFile(
        name, json.dumps(payload).encode('utf-8'), content_type='application/json')


class SettingsImportViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser('admin', 'a@example.com', 'pw')
        self.plain = User.objects.create_user('plain', 'p@example.com', 'pw')
        s = SystemSettings.load()
        s.is_configured = True
        s.home_url = '/current/'
        s.save()
        self.preview_url = reverse('system_settings_import_preview')
        self.apply_url = reverse('system_settings_import_apply')
        self.revert_url = reverse('system_settings_import_revert')
        self.review_url = reverse('system_settings_import_review')

    # --- permissions -----------------------------------------------------
    def test_a_non_superuser_cannot_preview(self):
        self.client.force_login(self.plain)
        response = self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/x/'})})
        self.assertEqual(response.status_code, 403)

    def test_a_non_superuser_cannot_apply(self):
        self.client.force_login(self.plain)
        self.assertEqual(self.client.post(self.apply_url, {'apply': ['home_url']}).status_code, 403)

    def test_get_is_rejected(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.preview_url).status_code, 405)

    # --- preview ---------------------------------------------------------
    def test_preview_reports_the_change_without_writing_anything(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['change_count'], 1)
        # Preview parks the change set and returns the address the dynamic modal
        # should fetch; the markup comes from that second request.
        self.assertEqual(body['review_url'], self.review_url)
        review = self.client.get(self.review_url).json()
        self.assertIn('/from-file/', review['html'])
        self.assertEqual(
            SystemSettings.load().home_url, '/current/',
            'preview must not touch the live settings',
        )

    def test_skip_automatic_config_does_not_block_explicit_import(self):
        self.client.force_login(self.admin)
        with patch.dict(os.environ, {'DLUX_SKIP_CONFIG_IMPORT': 'True'}):
            preview = self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/chosen/'})})
            self.assertEqual(preview.status_code, 200)
            response = self.client.post(self.apply_url, {'apply': ['home_url']})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(SystemSettings.load().home_url, '/chosen/')

    def test_preview_rejects_a_non_json_file(self):
        self.client.force_login(self.admin)
        bad = SimpleUploadedFile('c.json', b'not json at all', content_type='application/json')
        response = self.client.post(self.preview_url, {'config_file': bad})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['ok'])

    def test_preview_rejects_a_missing_file(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.preview_url, {}).status_code, 400)

    def test_preview_checkboxes_start_unticked(self):
        """The safe default on a populated system is to keep what is there."""
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        html = self.client.get(self.review_url).json()['html']
        self.assertIn('name="apply"', html)
        self.assertNotIn('checked', html)


    def test_the_review_endpoint_answers_json_for_the_dynamic_modal(self):
        """The modal parses the response and injects `data.html`.

        Returning a bare HTML document made it fail with a JSON parse error and
        fall back to rendering inside the options card, which wrecked the page.
        """
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        response = self.client.get(self.review_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertIn('html', response.json())

    def test_the_review_endpoint_is_graceful_when_nothing_is_pending(self):
        self.client.force_login(self.admin)
        body = self.client.get(self.review_url).json()
        self.assertIn('html', body, 'it must still answer the modal, not blow up')

    def test_a_non_superuser_cannot_read_the_review(self):
        self.client.force_login(self.plain)
        self.assertEqual(self.client.get(self.review_url).status_code, 403)

    # --- apply -----------------------------------------------------------
    def test_apply_writes_only_the_ticked_change(self):
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({
            'home_url': '/from-file/', 'footer_text': 'from file',
        })})
        response = self.client.post(self.apply_url, {'apply': ['home_url']})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        reloaded = SystemSettings.load()
        self.assertEqual(reloaded.home_url, '/from-file/')
        self.assertNotEqual(
            reloaded.footer_text, 'from file',
            'an unticked change must not be applied',
        )

    def test_apply_without_a_preview_is_refused(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.apply_url, {'apply': ['home_url']})
        self.assertEqual(response.status_code, 400)

    def test_apply_with_nothing_ticked_is_refused(self):
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        self.assertEqual(self.client.post(self.apply_url, {}).status_code, 400)

    def test_apply_cannot_be_talked_into_a_value_that_was_never_reviewed(self):
        """The change set is re-read from the session, not from the post."""
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        self.client.post(self.apply_url, {'apply': ['footer_text']})
        self.assertEqual(SystemSettings.load().home_url, '/current/')

    def test_apply_records_a_snapshot_of_what_it_replaced(self):
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        self.client.post(self.apply_url, {'apply': ['home_url']})

        snapshot = SystemSettingsSnapshot.objects.get()
        self.assertEqual(snapshot.applied_keys, ['home_url'])
        self.assertEqual(snapshot.created_by, self.admin)
        self.assertEqual(
            snapshot.payload['settings']['home_url'], '/current/',
            'the snapshot must hold the value that was replaced',
        )

    def test_the_same_import_applied_in_two_tabs_leaves_one_way_back(self):
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        pending = self.client.session['dlux_settings_import_pending']
        for _tab in range(2):
            session = self.client.session
            session['dlux_settings_import_pending'] = pending
            session.save()
            self.assertTrue(self.client.post(self.apply_url, {'apply': ['home_url']}).json()['ok'])
        self.assertEqual(SystemSettingsSnapshot.objects.count(), 1)
        self.client.post(self.revert_url)
        self.assertEqual(SystemSettings.load().home_url, '/current/')

    # --- revert ----------------------------------------------------------
    def test_revert_restores_the_previous_value(self):
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        self.client.post(self.apply_url, {'apply': ['home_url']})
        self.assertEqual(SystemSettings.load().home_url, '/from-file/')

        response = self.client.post(self.revert_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(SystemSettings.load().home_url, '/current/')

    def test_revert_marks_the_snapshot_so_it_is_not_reused(self):
        self.client.force_login(self.admin)
        self.client.post(self.preview_url, {'config_file': _upload({'home_url': '/from-file/'})})
        self.client.post(self.apply_url, {'apply': ['home_url']})
        self.client.post(self.revert_url)

        self.assertIsNotNone(SystemSettingsSnapshot.objects.get().reverted_at)
        self.assertEqual(
            self.client.post(self.revert_url).status_code, 400,
            'a spent snapshot must not be reverted twice',
        )

    def test_revert_with_no_snapshot_is_refused(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.revert_url).status_code, 400)

    # --- what a revert must bring back ------------------------------------
    def _import(self, values, *keys):
        self.client.force_login(self.admin)
        password_typed(self.client)
        self.assertEqual(self.client.post(self.preview_url, {'config_file': _upload(values)}).status_code, 200)
        return self.client.post(self.apply_url, {'apply': list(keys)})

    def test_a_stored_mail_password_survives_an_import_that_uses_the_environment(self):
        row = SystemSettings.load()
        row.email_config = {**(row.email_config or {}), 'secret_storage': 'encrypted_db', 'encrypted_password': 'sealed'}
        row.save()
        response = self._import({'email_config': {'secret_storage': 'env'}}, 'email_config:secret_storage')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(SystemSettings.load().email_config['secret_storage'], 'env')
        self.assertEqual(self.client.post(self.revert_url).status_code, 200)
        config = SystemSettings.load().email_config
        self.assertEqual((config['secret_storage'], config['encrypted_password']), ('encrypted_db', 'sealed'))

    def _verified_mail(self, **values):
        """A mail server this host sent a test email through."""
        row = SystemSettings.load()
        row.email_config = normalize_email_config({
            **(row.email_config or {}), 'enabled': True, 'transport': 'direct', 'secret_storage': 'encrypted_db',
            'host': 'mail.example.com', 'encrypted_password': 'sealed', **values,
        })
        row.save()
        self.assertTrue(_record_email_verification(True))
        return self._mail_mark()

    def _mail_mark(self):
        config = SystemSettings.load().email_config
        return config['verified'], config['verified_at'], config['verified_fingerprint']

    def test_the_mail_mark_survives_an_import_and_its_revert(self):
        cases = {
            'home_url': {'home_url': '/from-file/'},
            'email_config:timeout': {'email_config': {'timeout': 25}},
        }
        for key, values in cases.items():
            with self.subTest(key=key):
                mark = self._verified_mail()
                self.assertEqual(self._import(values, key).status_code, 200)
                self.assertEqual(self._mail_mark(), mark)
                self.assertEqual(self.client.post(self.revert_url).status_code, 200)
                self.assertEqual(self._mail_mark(), mark)

    def test_the_mail_mark_goes_with_the_server_and_comes_back_with_it(self):
        for key, value in (('host', 'other.example.com'), ('username', 'someone'), ('tls_verify', False)):
            with self.subTest(key=key):
                mark = self._verified_mail(username='', tls_verify=True)
                self.assertEqual(self._import({'email_config': {key: value}}, f'email_config:{key}').status_code, 200)
                self.assertEqual(self._mail_mark(), (False, '', ''))
                self.assertEqual(self.client.post(self.revert_url).status_code, 200)
                self.assertEqual(self._mail_mark(), mark)

    def test_a_revert_does_not_bring_back_a_mark_that_was_lost_since(self):
        self._verified_mail()
        self._import({'home_url': '/from-file/'}, 'home_url')
        _record_email_verification(False)
        self.client.post(self.revert_url)
        self.assertEqual(self._mail_mark(), (False, '', ''))

        self._verified_mail()
        self._import({'email_config': {'host': 'other.example.com'}}, 'email_config:host')
        row = SystemSettings.load()
        row.email_config = {**row.email_config, 'encrypted_password': 'another'}
        row.save()
        self.client.post(self.revert_url)
        self.assertEqual(SystemSettings.load().email_config['host'], 'mail.example.com')
        self.assertEqual(self._mail_mark(), (False, '', ''))

    def test_a_failed_test_counts_after_the_server_was_changed(self):
        def use(host):
            row = SystemSettings.load()
            row.email_config = normalize_email_config({**row.email_config, 'host': host})
            row.save()

        for values, key in (({'home_url': '/from-file/'}, 'home_url'),
                            ({'email_config': {'host': 'other.example.com'}}, 'email_config:host')):
            for result, mark_back in ((False, False), (None, True)):
                with self.subTest(key=key, result=result):
                    self._verified_mail()
                    self._import(values, key)
                    use('mail.example.com')
                    if result is False:
                        _record_email_verification(False)
                    use('other.example.com')
                    _record_email_verification(True)
                    self.client.post(self.revert_url)
                    self.assertEqual(SystemSettings.load().email_config['host'], 'mail.example.com')
                    self.assertEqual(self._mail_mark()[0], mark_back)

    def test_the_mark_of_the_retired_relay_preset_comes_back(self):
        config = normalize_email_config({'enabled': True, 'transport': 'relay'})
        config.update(port=1025, verified=True, verified_at='2026-08-05T10:00:00+00:00')
        config['verified_fingerprint'] = email_config_fingerprint(config)
        SystemSettings.objects.update(email_config=config)
        cache.clear()
        self.assertTrue(normalize_email_config(config)['verified'])
        self._import({'email_config': {'transport': 'direct'}}, 'email_config:transport')
        self.assertFalse(self._mail_mark()[0])
        self.client.post(self.revert_url)
        self.assertTrue(self._mail_mark()[0])

    def test_a_snapshot_without_a_mark_keeps_the_one_the_server_has(self):
        mark = self._verified_mail()
        self._import({'home_url': '/from-file/'}, 'home_url')
        snapshot = SystemSettingsSnapshot.objects.get()
        snapshot.payload = export_system_settings_payload(SystemSettings.load())
        snapshot.save()
        self.client.post(self.revert_url)
        self.assertEqual(self._mail_mark(), mark)

    def test_a_file_never_brings_a_mail_mark(self):
        mark = self._verified_mail()
        stored = dict(SystemSettings.load().email_config)
        row = SystemSettings.load()
        row.email_config = {**stored, 'host': 'other.example.com', 'verified': False, 'verified_at': '', 'verified_fingerprint': ''}
        row.save()
        self.assertTrue(mark[0])
        self._import({'email_config': stored}, *[f'email_config:{key}' for key in stored])
        self.assertEqual(SystemSettings.load().email_config['host'], 'mail.example.com')
        self.assertEqual(self._mail_mark(), (False, '', ''))

    def test_revert_takes_back_an_image_that_was_not_there_before(self):
        self.assertEqual(self._import({'logo': 'other/none.svg'}, 'logo').status_code, 200)
        self.assertEqual(str(SystemSettings.load().logo), 'other/none.svg')
        self.client.post(self.revert_url)
        row = SystemSettings.load()
        self.assertFalse(row.logo)
        self.assertIsNone(row.logo_asset)

    def test_null_leaves_a_setting_alone(self):
        before = SystemSettings.load().ribbon_config
        self.client.force_login(self.admin)
        response = self.client.post(self.preview_url, {'config_file': _upload(
            {'ribbon_config': None, 'login_lockout_enabled': None, 'home_url': '/from-file/'})})
        self.assertEqual(response.json()['change_count'], 1)
        response = self.client.post(
            self.apply_url, {'apply': ['ribbon_config', 'login_lockout_enabled', 'home_url']})
        self.assertEqual(response.json()['applied'], ['home_url'])
        self.assertEqual(SystemSettings.load().ribbon_config, before)

    # --- values that no window and no column can take ----------------------
    def bring_in(self, settings):
        self.client.force_login(self.admin)
        self.assertTrue(self.client.post(self.preview_url, {'config_file': _upload(settings)}).json()['ok'])
        response = self.client.post(self.apply_url, {'apply': list(settings)})
        self.assertEqual(response.status_code, 200)
        cache.clear()
        return SystemSettings.objects.get()

    def test_an_image_path_outside_the_media_folder_is_left_out(self):
        branding = reverse('settings_step', args=['branding'])
        for path in ('/x.png', '../../x.png', '/static/img/logo.png', '//cdn.example/x.png', '..\\x.png'):
            with self.subTest(path):
                row = self.bring_in({'logo': path, 'favicon': path})
                self.assertFalse(row.logo or row.favicon)
                self.assertEqual(self.client.get(branding).status_code, 200)
        row = self.bring_in({'logo': 'dlux/branding/a..b.png', 'favicon': 'icon.png'})
        self.assertEqual((row.logo.name, row.favicon.name), ('dlux/branding/a..b.png', 'icon.png'))

    def test_branding_opens_with_such_a_path_stored_already(self):
        self.client.force_login(self.admin)
        for path in ('/x.png', '../../x.png'):
            SystemSettings.objects.update(logo=path, favicon=path)
            cache.clear()
            self.assertEqual(self.client.get(reverse('settings_step', args=['branding'])).status_code, 200, path)

    def test_a_text_longer_than_its_column_is_named(self):
        self.client.force_login(self.admin)
        page = '/' + 'x' * 254
        for name, fits in (('logo', 'x' * 100), ('favicon', 'x' * 100), ('home_url', page), ('homepage_config', page)):
            for text in (fits, fits + 'x'):
                value = {'default_url': text} if name == 'homepage_config' else text
                with self.subTest(name, length=len(text)):
                    response = self.client.post(self.preview_url, {'config_file': _upload({name: value})})
                    self.assertEqual(response.status_code, 200 if text == fits else 400)
                    if text != fits:
                        message = response.json()['message']
                        self.assertIn('home_url' if name == 'homepage_config' else name, message)
                        self.assertIn(str(len(fits)), message)

    def test_a_menu_entry_with_a_number_as_id(self):
        page = {'kind': 'item', 'id': 5, 'url_name': 'manage_users'}
        row = self.bring_in({'sidebar_config': {'entries': [
            page, {'kind': 'group', 'id': 7, 'label': 'Folder', 'items': [{**page, 'id': True}, {**page, 'id': ['x']}]},
            {**page, 'id': {'a': 1}}, {**page, 'id': 'users', 'url_name': ['manage_users']}, {**page, 'id': 'own', 'label': 'Own'},
        ]}})
        entries = row.sidebar_config['entries']
        self.assertEqual([entry['id'] for entry in entries], ['5', '7', 'own'])
        self.assertEqual([entry['id'] for entry in entries[1]['items']], ['True'])
        for name in ('options_view', 'user_profile', 'manage_users'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)

    # --- a page this project does not have --------------------------------
    def test_the_review_names_a_home_page_this_project_does_not_have(self):
        self.client.force_login(self.admin)
        for value, unknown in (('old_app:list', True), ('-1', True), ('user_profile', False), ('/anything/', False)):
            self.client.post(self.preview_url, {'config_file': _upload({'homepage_config': {'default_url': value}})})
            html = self.client.get(self.review_url).json()['html']
            self.assertEqual('has no such page' in html, unknown, value)

    def test_an_unknown_home_page_opens_the_overview(self):
        overview = reverse('account_overview')
        for value in ('old_app:list', '-1', 'a\x01b', 'javascript:alert(1)', 'gone.page'):
            row = SystemSettings.load()
            row.homepage_config = {**row.homepage_config, 'default_url': value}
            row.home_url = value
            row.save()
            cache.clear()
            with self.subTest(value):
                self.client.logout()
                response = self.client.post(reverse('login'), {'username': 'plain', 'password': 'pw'})
                self.assertRedirects(response, overview, fetch_redirect_response=False)
                self.assertEqual(self.client.get(overview).status_code, 200)

    def test_an_unknown_public_page_opens_sign_in(self):
        from dlux.middleware import DluxMiddleware

        targets = DluxMiddleware._resolve_root_targets({'homepage_config': {
            'default_url': 'old_app:list', 'public': {'enabled': True, 'separate_url': True, 'url': 'old_app:front'}}})
        self.assertEqual(targets['home_url'], reverse('account_overview'))
        self.assertEqual(targets['anonymous_public_target'], reverse('login'))


class MenuLinkTests(TestCase):
    def test_a_menu_never_links_to_a_script(self):
        from dlux.links import menu_link

        for value in ('/reports/', 'reports/?a=1', '#top', 'https://example.com/a', 'mailto:a@example.com', '//cdn.example.com/x'):
            self.assertEqual(menu_link(value), value)
        for value in ('javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'java\tscript:alert(1)', '\x01javascript:alert(1)',
                      'data:text/html,x', 'vbscript:x', 'http://[bad', None, ''):
            self.assertEqual(menu_link(value), '', repr(value))

    def test_the_sidebar_and_the_nav_bar_drop_such_a_link(self):
        from dlux.discovery.render import _resolve_group_url, _resolve_sidebar_item
        from dlux.navbar import _node_to_crumb

        bad = {'id': 'x', 'label': 'X', 'url': 'javascript:alert(1)'}
        self.assertIsNone(_resolve_sidebar_item(bad, {}))
        self.assertEqual(_resolve_group_url(bad), '#')
        crumb = _node_to_crumb({**bad, 'kind': 'manual'}, 'en', {})
        self.assertEqual((crumb['url'], crumb['clickable']), ('', False))
        self.assertEqual(_resolve_sidebar_item({**bad, 'url': '/fine/'}, {})['url'], '/fine/')
