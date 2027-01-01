"""Two windows on the same settings step: the later save does not undo the earlier one without a word.

The mark of a window is in ``dlux.system.settings_mark``; the browser side is in
``tests-e2e/settings_changed_meanwhile.test.mjs``.
"""

import json
import re
from unittest.mock import patch

from dlux.tests.harness import password_typed, setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from dlux.auth import typed_password
from dlux.forms import SystemSettingsForm
from dlux.forms.settings_steps import settings_step_form
from dlux.forms.settings_steps.base import HELD_KEY, SettingsFormBase
from dlux.models import SystemSettings
from dlux.sealing import seal
from dlux.system.constants import SETUP_STEP_INDEX, SETUP_STEP_SLUGS
from dlux.system.settings_keys import STEP_KEYS
from dlux.system.settings_mark import changed_since, held_values, settings_mark
from dlux.tests.settings_markup import WhatABrowserSends
from dlux.tests.test_settings_password import PASSWORD
from dlux.tests.test_settings_save import AJAX, SettingsSaveBase, differences, stored
from dlux.translations import get_strings
from dlux.utils import encrypt_email_secret
from dlux.views.options import _record_email_verification

CHANGED = get_strings('en')['error_sys_settings_changed']
# One setting of each step and another one, each with what the window sends for it; None switches off, and a mapping
# goes into the JSON of an editor.
TWO_SETTINGS = {
    'branding': ({'footer_text': 'One'}, {'footer_link_text': 'Two'}),
    'languages': ({'default_language': 'en'}, {'allow_user_language_override': 'on'}),
    'email': ({'email_config_port': '2526'}, {'email_config_timeout': '46'}),
    'security': ({'login_lockout_threshold': '9'}, {'login_lockout_window_minutes': '44'}),
    'appearance': ({'default_theme': 'light'}, {'table_edges': 'curved'}),
    'titlebar': ({'titlebar_height': 'roomy'}, {'titlebar_title_align': 'end'}),
    'sidebar': ({'sidebar_accent_edge': None}, {'sidebar_enabled': 'on', 'sidebar_density': 'balanced'}),
    'bottom_bar': ({'bottom_bar_places': '4'}, {'bottom_bar_mode': 'beside'}),
    'navbar': ({'navbar_default_mode': 'hierarchy'}, {'navbar_allow_user_mode_override': 'on'}),
    'ribbon': ({'ribbon_style': 'accent'}, {'ribbon_layout': 'default'}),
    'tables': ({'default_table_density': 'balanced'}, {'row_actions_style': 'context'}),
    'layout': ({'default_form_density': 'balanced'}, {'default_modal_size': 'standard'}),
    'homepage': ({'public_root_title': 'One'}, {'public_root_meta_description': 'Two'}),
    'login_page': ({'login_style': 'split'}, {'login_logo_treatment': 'none'}),
    'profile': ({'profile_config': {'security_nudges': 'subtle'}}, {'profile_config': {'show_activity_feed': True}}),
    'search': ({'titlebar_global_search_mode': 'icon'}, {'titlebar_global_search_include_data': None}),
    'notifications': ({'notification_flash_position': 'top_center'}, {'notification_flash_size': 'balanced'}),
    'logging': ({'log_config': {'audit': {'retention_days': 11}}}, {'log_config': {'system': {'retention_days': 12}}}),
    'backups': ({'backup_retention_days': '11'}, {'backup_max_backups_to_keep': '12'}),
    'extras': ({'weather_units': 'metric'}, {'scanlink_sites': 'https://other.example.com'}),
}


def merged(value, change):
    if not isinstance(change, dict):
        return change
    return {**value, **{key: merged(value.get(key, {}), inner) for key, inner in change.items()}}


class WindowBase(SettingsSaveBase):
    def setUp(self):
        super().setUp()
        self.fill()

    def address(self, step):
        return reverse('settings_step', args=[step])

    def window(self, step):
        """What the window of ``step`` sends untouched, opened now."""
        answer = self.client.get(self.address(step)).json()
        return {**WhatABrowserSends(answer['html']).data, 'csrfmiddlewaretoken': 'x'}

    def save(self, step, window, **typed):
        typed = {name: json.dumps(merged(json.loads(window[name][0]), value)) if isinstance(value, dict) else value
                 for name, value in typed.items()}
        sent = {name: value for name, value in {**window, **typed}.items() if value is not None}
        return self.client.post(self.address(step), sent, **AJAX)

    def assert_refused(self, answer, before=None):
        self.assertEqual((answer.status_code, answer.json()), (409, {'success': False, 'error': CHANGED}))
        if before is not None:
            self.assertEqual(before, stored())


class TwoWindowsTests(WindowBase):
    def test_every_step_is_covered(self):
        self.assertEqual(list(TWO_SETTINGS), list(SETUP_STEP_SLUGS))

    def test_the_second_of_two_windows_undoes_nothing(self):
        for step, (one, other) in TWO_SETTINGS.items():
            with self.subTest(step):
                self.fill()
                first, second = self.window(step), self.window(step)
                self.assertLessEqual({*one, *other}, set(settings_step_form(step)(instance=SystemSettings.objects.get()).fields))
                before = stored()
                self.assert_saved(self.save(step, first, **one))
                saved = stored()
                self.assertTrue(set(differences(before, saved)) - {'cache_revision', 'updated_at'}, 'the first save changes something')
                self.assert_refused(self.save(step, second, **other), saved)
                # Opened again it is saved, and both changes are there.
                self.assert_saved(self.save(step, self.window(step), **other))
                both = self.window(step)
                for name, value in (*one.items(), *other.items()):
                    if isinstance(value, dict):
                        held = json.loads(both[name][0])
                        self.assertEqual(merged(held, value), held, name)
                    else:
                        self.assertEqual(both.get(name), None if value is None else [value], name)

    def test_the_old_address_of_the_window_too(self):
        second = self.window('titlebar')
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height='roomy'))
        self.assert_refused(self.post('titlebar', {**second, 'titlebar_title_align': 'end'}), stored())

    def test_two_different_steps_are_both_kept(self):
        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                self.fill()
                windows = {slug: self.window(slug) for slug in SETUP_STEP_SLUGS if slug != step}
                # The default language has its own test.
                one = {'translations_override': '{}'} if step == 'languages' else TWO_SETTINGS[step][0]
                self.assert_saved(self.save(step, self.window(step), **one))
                row = SystemSettings.objects.get()
                for slug, window in windows.items():
                    self.assertEqual(changed_since(window[HELD_KEY][0], row, (slug,)), set(), slug)

    def test_the_mail_switches_of_notifications_follow_the_mail_step_and_stop_nobody(self):
        row = SystemSettings.objects.get()
        row.auth_config = {**row.auth_config, 'email_2fa': False}
        row.registration_config = {**row.registration_config, 'public_registration_enabled': False}
        row.save()
        cache.clear()
        self.assertTrue(stored()['notification_config']['email']['enabled'])
        window = self.window('notifications')
        self.assert_saved(self.save('email', self.window('email'), email_config_host=''))
        self.assertFalse(stored()['notification_config']['email']['enabled'])
        self.assert_saved(self.save('notifications', window, notification_flash_size='balanced'))
        self.assertFalse(stored()['notification_config']['email']['enabled'])

    def test_the_very_same_value_is_no_change(self):
        first, second = self.window('titlebar'), self.window('titlebar')
        self.assert_saved(self.save('titlebar', first, titlebar_height='roomy'))
        self.assert_saved(self.save('titlebar', second, titlebar_height='roomy'))
        # Saved twice from one window, as after an answer that got lost.
        self.assert_saved(self.save('titlebar', first, titlebar_height='roomy'))

    def test_a_value_that_was_put_back_is_no_change(self):
        second = self.window('titlebar')
        own = second['titlebar_height']
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height='roomy'))
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height=own))
        self.assert_saved(self.save('titlebar', second, titlebar_title_align='end'))

    def test_a_window_that_was_opened_and_not_changed_is_not_asked_to(self):
        """An untouched save changes nothing of its own, yet it would put the older value back."""
        second = self.window('titlebar')
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height='roomy'))
        self.assert_refused(self.save('titlebar', second), stored())

    def test_an_untouched_save_moves_no_mark(self):
        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                # What was never stored is filled in by a first save.
                self.assert_saved(self.save(step, self.window(step)))
                window = self.window(step)
                answer = self.save(step, window)
                self.assert_saved(answer)
                self.assertEqual([answer.json()['settings_mark']], window[HELD_KEY])

    def test_arabic(self):
        row = SystemSettings.objects.get()
        row.language_config = {**row.language_config, 'allow_user_language_override': True}
        row.save()
        cache.clear()
        profile = self.admin.profile
        profile.preferences = {'language': 'ar'}
        profile.save()
        second = self.window('titlebar')
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height='roomy'))
        answer = self.save('titlebar', second, titlebar_title_align='end')
        self.assertEqual((answer.status_code, answer.json()['error']), (409, get_strings('ar')['error_sys_settings_changed']))

    def test_what_was_typed_is_checked_only_after_it(self):
        """Neither a refused field nor the password question comes first: there is nothing to save here."""
        second = self.window('email')
        self.assert_saved(self.save('email', self.window('email'), email_config_timeout='46'))
        session = self.client.session
        session.pop(typed_password.SESSION_KEY)
        session.save()
        for typed in ({'email_config_host': 'other.example.com'}, {'email_config_default_from_email': 'no address'}):
            self.assert_refused(self.save('email', second, **typed), stored())

    def test_an_uploaded_picture_is_refused_and_leaves_nothing(self):
        second = self.window('branding')
        self.assert_saved(self.save('branding', self.window('branding'), footer_text='One'))
        before = stored()
        picture = SimpleUploadedFile('logo.svg', b'<svg xmlns="http://www.w3.org/2000/svg"/>', 'image/svg+xml')
        self.assert_refused(self.save('branding', second, logo_upload=picture), before)


class WindowThatGoesOnTests(WindowBase):
    def mark_in(self, markup):
        return re.search(rf"name='{HELD_KEY}' value='([^']+)'", markup)[1]

    def test_a_refused_form_keeps_its_first_mark(self):
        window = self.window('security')
        typed = {'login_lockout_threshold': '0'}
        answer = self.save('security', window, **typed).json()
        self.assertFalse(answer['success'])
        self.assertEqual([self.mark_in(answer['html'])], window[HELD_KEY])
        # Somebody else saves while the reader looks at the reason.
        self.assert_saved(self.save('security', self.window('security'), login_lockout_window_minutes='44'))
        drawn_again = {**WhatABrowserSends(answer['html']).data, 'csrfmiddlewaretoken': 'x'}
        self.assert_refused(self.save('security', drawn_again, login_lockout_threshold='9'), stored())

    def test_what_is_posted_as_a_mark_is_not_written_into_the_page(self):
        for mark in ("'><b>", 'x' * 9, 'a' * 500, ''):
            form = settings_step_form('layout')({HELD_KEY: mark}, instance=SystemSettings.objects.get())
            self.assertEqual(form.held_mark, '')

    def test_it_goes_on_with_the_mark_of_the_answer(self):
        window = self.window('titlebar')
        answer = self.save('titlebar', window, titlebar_height='roomy')
        self.assert_saved(answer)
        self.assert_refused(self.save('titlebar', window, titlebar_height='dense'))
        self.assert_saved(self.save('titlebar', {**window, HELD_KEY: answer.json()['settings_mark']}, titlebar_height='dense'))

    def test_the_password_question_in_between(self):
        window = self.window('email')
        session = self.client.session
        session.pop(typed_password.SESSION_KEY)
        session.save()
        typed = {'email_config_host': 'other.example.com'}
        self.assertIn('confirm_password', self.save('email', window, **typed).json())
        self.assert_saved(self.save('email', window, **typed, current_password=PASSWORD))
        self.assertEqual(stored()['email_config']['host'], 'other.example.com')

    def test_somebody_saves_while_the_password_is_asked(self):
        window = self.window('email')
        session = self.client.session
        session.pop(typed_password.SESSION_KEY)
        session.save()
        typed = {'email_config_host': 'other.example.com'}
        self.assertIn('confirm_password', self.save('email', window, **typed).json())
        row = SystemSettings.objects.get()
        row.email_config = {**row.email_config, 'timeout': 46}
        row.save()
        cache.clear()
        self.assert_refused(self.save('email', window, **typed, current_password=PASSWORD), stored())

    def test_apply_in_the_window_of_the_mail_settings(self):
        window, other = self.window('email'), self.window('email')
        address = reverse('email_config_apply')
        answer = self.client.post(address, {**window, 'email_config_timeout': '46'}, **AJAX).json()
        self.assertTrue(answer['ok'], answer)
        before = stored()
        refused = self.client.post(address, {**other, 'email_config_port': '2526'}, **AJAX)
        self.assertEqual((refused.status_code, refused.json()), (409, {'ok': False, 'message': CHANGED}))
        self.assertEqual(before, stored())
        window[HELD_KEY] = answer['settings_mark']
        self.assert_saved(self.save('email', window, email_config_timeout='46', email_config_port='2526'))

    def test_apply_in_the_window_with_every_step(self):
        address, apply = reverse('modal_manager', args=['dlux', 'SystemSettings', 1]), reverse('email_config_apply')

        def opened():
            return {**WhatABrowserSends(self.client.get(address, **AJAX).json()['html']).data, 'csrfmiddlewaretoken': 'x'}

        window, other = opened(), opened()
        answer = self.client.post(apply, {**window, 'email_config_timeout': '46'}, **AJAX).json()
        self.assertTrue(answer['ok'], answer)
        self.assertEqual(SystemSettings.objects.get().email_config['timeout'], 46)
        refused = self.client.post(apply, {**other, 'email_config_port': '2526'}, **AJAX)
        self.assertEqual((refused.status_code, refused.json()), (409, {'ok': False, 'message': CHANGED}))
        window = {**window, HELD_KEY: answer['settings_mark'], 'email_config_timeout': '46', 'footer_text': 'Afterwards'}
        self.assert_saved(self.client.post(address, window, **AJAX))
        self.assertIn('Afterwards', str(stored()))

    def test_a_mail_test_is_no_change(self):
        window = self.window('email')
        for verified in (True, False):
            _record_email_verification(verified)
            self.assertEqual([settings_mark(SystemSettings.objects.get(), ('email',))], window[HELD_KEY])

    def test_removing_a_secret_in_the_window_of_the_sign_in_settings(self):
        window, other = self.window('security'), self.window('security')
        address = reverse('signin_secret_remove', args=['google'])
        answer = self.client.post(address, {HELD_KEY: window[HELD_KEY][0]}, **AJAX).json()
        self.assertTrue(answer['ok'], answer)
        self.assert_refused(self.save('security', other, login_lockout_threshold='9'), stored())
        # The other window removes its secret as well and still does not know of the first.
        late = self.client.post(reverse('signin_secret_remove', args=['apple']), {HELD_KEY: other[HELD_KEY][0]}, **AJAX).json()
        self.assertEqual((late['ok'], late['settings_mark']), (True, ''))
        window[HELD_KEY] = answer['settings_mark']
        self.assert_refused(self.save('security', window, login_lockout_threshold='9'), stored())
        self.assertTrue(self.client.post(address, **AJAX).json()['ok'])


class MarkTests(WindowBase):
    def row(self):
        return SystemSettings.objects.get()

    def test_without_a_mark_it_is_taken_as_it_is(self):
        window = self.window('titlebar')
        del window[HELD_KEY]
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height='roomy'))
        self.assert_saved(self.save('titlebar', window, titlebar_title_align='end'))
        self.assert_saved(self.post('titlebar', {'titlebar_title_align': 'start'}))

    def test_the_first_setup_has_none(self):
        row = self.row()
        self.assertEqual(SystemSettingsForm(instance=row, mode='setup').held_mark, '')
        everything = SystemSettingsForm(instance=row).held_mark
        self.assertEqual(changed_since(everything, row, tuple(STEP_KEYS)), set())

    def test_another_secret_key(self):
        """One that is still accepted reads the mark; with any other nothing can be told, which asks for a reload."""
        window = self.window('titlebar')
        with override_settings(SECRET_KEY='another', SECRET_KEY_FALLBACKS=['x', self.settings_key()]):
            self.assertEqual(changed_since(window[HELD_KEY][0], self.row(), ('titlebar',)), set())
        foreign = {**window, HELD_KEY: 'ab.cd'}
        self.assert_saved(self.save('titlebar', foreign))
        before = stored()
        answer = self.save('titlebar', foreign, titlebar_height='roomy')
        self.assertEqual((answer.status_code, answer.json()['error']), (409, get_strings('en')['error_sys_window_outdated']))
        self.assertEqual(before, stored())

    def settings_key(self):
        from django.conf import settings

        return settings.SECRET_KEY

    def test_it_is_the_same_in_every_language_and_step_by_step(self):
        row, marks = self.row(), set()
        for step in STEP_KEYS:
            marks.add(own := settings_mark(row, (step,)))
            with patch('dlux.translations.get_current_language_code', return_value='ar'):
                self.assertEqual(own, settings_mark(row, (step,)))
        self.assertEqual(len(marks), len(STEP_KEYS))
        self.assertIsNone(changed_since(settings_mark(row, ('titlebar',)), row, ('security',)))

    def test_it_tells_nothing_of_a_secret(self):
        row = self.row()
        secret = held_values(row, ('email',))['']
        self.assertIn('typed once', str(secret))
        mark = settings_mark(row, ('email',))
        self.assertRegex(mark, r'^[0-9a-f]{32}(\.[0-9a-f]{32})+$')
        with override_settings(SECRET_KEY='another', SECRET_KEY_FALLBACKS=[], DLUX_KEY='kept'):
            self.assertNotEqual(mark, settings_mark(row, ('email',)))

    def test_another_lock_on_the_same_secret_is_no_change_and_another_secret_is(self):
        row = self.row()
        mark = settings_mark(row, ('email',))
        older = row.email_config['encrypted_password']
        row.email_config = {**row.email_config, 'encrypted_password': encrypt_email_secret('typed once')}
        self.assertNotEqual(older, row.email_config['encrypted_password'])
        self.assertEqual(changed_since(mark, row, ('email',)), set())
        row.email_config = {**row.email_config, 'encrypted_password': encrypt_email_secret('another')}
        self.assertEqual(changed_since(mark, row, ('email',)), {''})

    def test_the_row_is_left_as_it_is(self):
        row = self.row()
        before = {field.attname: str(getattr(row, field.attname)) for field in row._meta.concrete_fields}
        for step in STEP_KEYS:
            settings_mark(row, (step,))
        self.assertEqual(before, {field.attname: str(getattr(row, field.attname)) for field in row._meta.concrete_fields})

    def test_code_that_saves_such_a_form_is_told_by_the_form(self):
        window = self.window('titlebar')
        self.assert_saved(self.save('titlebar', self.window('titlebar'), titlebar_height='roomy'))
        before = stored()
        data = {**{name: values[0] for name, values in window.items() if name != 'csrfmiddlewaretoken'}, 'titlebar_title_align': 'end'}
        request = RequestFactory().post('/')
        request.user, request.session = self.admin, self.client.session
        form = settings_step_form('titlebar')(data, instance=self.row(), request=request)
        self.assertTrue(form.is_valid(), form.errors)
        with self.assertRaises(ValidationError):
            form.save()
        self.assertEqual(form.non_field_errors(), [CHANGED])
        self.assertEqual(before, stored())


class AtTheSameMomentTests(TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        get_user_model().objects.create_superuser('moment-admin', 'moment@example.com', PASSWORD)
        SystemSettings(pk=1, is_configured=True).save()

    def person(self):
        client = Client()
        client.login(username='moment-admin', password=PASSWORD)
        password_typed(client)
        return client

    def both(self, one, other):
        """Two saves that have both read the row before either of them stores anything."""
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        from django.db import close_old_connections, connection

        read = Barrier(2, timeout=60)
        refuse = SettingsFormBase.refuse_window

        def waits(form):
            found = refuse(form)
            read.wait()
            return found

        def save(work):
            step, typed = work
            close_old_connections()
            try:
                client = self.person()
                address = reverse('settings_step', args=[step])
                window = {**WhatABrowserSends(client.get(address).json()['html']).data, 'csrfmiddlewaretoken': 'x'}
                read.wait()
                return client.post(address, {**window, **typed}, **AJAX)
            finally:
                connection.close()

        with patch.object(SettingsFormBase, 'refuse_window', autospec=True, side_effect=waits), ThreadPoolExecutor(2) as pool:
            return [answer.status_code for answer in pool.map(save, (one, other))]

    @skipUnlessDBFeature('has_select_for_update')
    def test_one_step_is_saved_once_and_two_steps_twice(self):
        answers = self.both(('titlebar', {'titlebar_height': 'roomy'}), ('titlebar', {'titlebar_title_align': 'end'}))
        self.assertEqual(sorted(answers), [200, 409])
        saved = SystemSettings.objects.get().titlebar_config
        self.assertEqual([saved['height'] == 'roomy', saved['title_align'] == 'end'].count(True), 1)
        answers = self.both(('sidebar', {'sidebar_density': 'dense'}), ('layout', {'default_modal_size': 'wide'}))
        self.assertEqual(answers, [200, 200])
        row = SystemSettings.objects.get()
        self.assertEqual((row.sidebar_config['density'], row.layout_config['default_modal_size']), ('dense', 'wide'))
