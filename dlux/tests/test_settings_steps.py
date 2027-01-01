"""One form per settings step (``dlux.forms.settings_steps``): what it holds, draws and saves, and who may open it.

The steps against the whole row are in ``test_settings_save``; the browser side is in
``tests-e2e/settings_scripts.test.mjs``.
"""

import json
import re
import time
from html import unescape
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from crispy_forms.utils import render_crispy_form
from django import forms
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import include, path, reverse

from dlux.auth import typed_password
from dlux.discovery import build_log_model_catalog
from dlux.forms import SystemSettingsForm
from dlux.forms.settings_steps import STEP_CLASSES, SettingsStepForm, settings_form, settings_step_form
from dlux.forms.settings_steps.base import DRAWN_FOR_KEY, HELD_KEY
from dlux.models import SystemSettings
from dlux.search import PDF_WORDS, SETTING_WORDS, run_search
from dlux.system.constants import SETUP_STEP_INDEX, SETUP_STEP_SLUGS, SETUP_STEPS
from dlux.system.settings_keys import MIRRORS, columns_of, keys_of
from dlux.tests.settings_markup import NamedControls, ShownNames, controls_by_step
from dlux.tests.test_settings_password import PASSWORD
from dlux.tests.test_settings_save import AJAX, SettingsSaveBase, differences, stored
from dlux.translations import get_strings
from dlux.utils import set_profile_totp_state
from dlux.utils.config import clear_system_config_cache, get_system_config, policy_link
from dlux.views.sections import DynamicModalManagerView

# Controls of an editor that are never settings: the icon choosers.
EDITOR_CONTROLS = {
    'ribbon': {'ribbon_builder_entry_icon'}, 'tables': {'table_builder_entry_icon'}, 'sidebar': {'sidebar_builder_entry_icon'},
    'bottom_bar': {'bottom_bar_entry_icon'},
}
# What every window posts beside its settings.
WINDOW_CONTROLS = {'csrfmiddlewaretoken', DRAWN_FOR_KEY, HELD_KEY}
# A list without anything to choose from has no control: no model here takes OCR.
NOT_DRAWN = {'extras': {'ocr_automatic_models'}}


# Headings and labels that name no setting: what an editor offers to choose from, or looks through, and a question.
NO_SETTINGS = ('sidebar_icon_field', 'sidebar_available_title', 'navbar_available_routes', 'translation_matrix_part',
               'translation_matrix_filter', 'weather_results_title', 'form_sys_ocr_current_password',
               'sidebar_show_system_items', 'sidebar_show_form_pages', 'sidebar_show_unsure')

# What the picker of an image sends beside the file itself.
PICKER_PARTS = re.compile(r'^(logo|favicon|login_logo|login_background)_(asset|upload|clear)$')


def _field_of(name):
    return PICKER_PARTS.sub(r'\1', name)


def address(step):
    return reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f'?step={SETUP_STEP_INDEX[step]}'


class StepFormTests(SettingsSaveBase):
    def fill(self):
        super().fill()
        row = SystemSettings.objects.get()
        row.language_config = {**row.language_config, 'allow_user_language_override': True}
        row.save()
        cache.clear()
        return stored()

    def window(self, step, language='en'):
        profile = self.admin.profile
        profile.refresh_from_db()
        profile.preferences = {'language': language}
        profile.save()
        response = self.client.get(address(step))
        self.assertEqual(response.status_code, 200)
        return response.json()['html']

    def test_a_field_belongs_to_the_step_that_draws_it(self):
        """The fields of the classes against the names found in the markup of the whole form."""
        with patch('dlux.pdf.pdf_tools_registered', return_value=True):
            form = SystemSettingsForm(instance=SystemSettings.load(), mode='setup')
            drawn = controls_by_step(form)
        self.assertEqual(list(drawn), list(SETUP_STEP_SLUGS))
        for slug, names in drawn.items():
            with self.subTest(slug):
                own = {name for name, index in form.field_steps.items() if index == SETUP_STEP_INDEX[slug]}
                extra = {'settings_import_file'} if slug == 'branding' else set()
                self.assertEqual({_field_of(name) for name in names}, (own | extra | EDITOR_CONTROLS.get(slug, set())) - NOT_DRAWN.get(slug, set()))

    def test_a_window_holds_only_its_own_step(self):
        self.fill()
        for slug, step in STEP_CLASSES.items():
            for language in ('en', 'ar'):
                with self.subTest(slug, language=language):
                    html = self.window(slug, language)
                    self.assertEqual(re.findall(r'data-dlux-setup-step="(\w+)"', html), [slug])
                    names = {_field_of(name) for name in NamedControls(html).names} - WINDOW_CONTROLS
                    fields = set(settings_step_form(slug)(instance=SystemSettings.objects.get()).fields)
                    self.assertLessEqual(set(step.base_fields) - fields, {'pdf_editing_enabled', 'pdf_history_enabled',
                                                                          'pdf_max_pages', 'pdf_max_source_mb'})
                    self.assertEqual(names, (fields | EDITOR_CONTROLS.get(slug, set())) - NOT_DRAWN.get(slug, set()))
                    self.assertIn(get_strings(language)['btn_save'], html)
                    title = re.search(r"<h6[^>]*>(?:<span>)?([^<]+)", html)
                    if title:
                        self.assertIn(title[1], get_strings(language).values())

    def test_a_label_is_there_in_both_languages(self):
        for language in ('en', 'ar'):
            strings = get_strings(language)
            with patch('dlux.forms.settings_steps.context.get_strings', return_value=strings):
                for slug in STEP_CLASSES:
                    form = settings_step_form(slug)(instance=SystemSettings.load())
                    for name in STEP_CLASSES[slug].base_fields:
                        field = form.fields.get(name)
                        if field is None or isinstance(field.widget, forms.HiddenInput):
                            continue
                        with self.subTest(slug, language=language, field=name):
                            self.assertIn(field.label, strings.values())
                            # Two of them end with how mail stands.
                            self.assertTrue(not field.help_text or any(
                                text and field.help_text.startswith(text) for text in strings.values()), field.help_text)

    def found_by(self, text, language, match='exact'):
        """The addresses of the settings steps in the answer of the search at the top."""
        return [one['url'] for group in run_search(self.admin, text, lang_code=language, match=match)
                if group['type'] == 'setting' for one in group['items']]

    @patch('dlux.pdf.pdf_tools_registered', return_value=True)
    def test_the_search_finds_a_step_by_every_name_it_shows(self, _registered):
        self.fill()
        for language in ('en', 'ar'):
            strings = get_strings(language)
            # A text for each language stands under the name of the language.
            no_settings = {*(strings[key] for key in NO_SETTINGS), 'English', 'العربية', 'Français'}
            # The kinds of records that the log may leave out are data: a search for one means its page.
            no_settings |= {one['label'] + one['key'] for part in build_log_model_catalog(language).values() for one in part}
            for slug in STEP_CLASSES:
                html = self.window(slug, language)
                names = set(ShownNames(html).texts) - no_settings
                self.assertTrue(names)
                for name in names:
                    for match in ('exact', 'words'):
                        with self.subTest(slug, language=language, name=name, match=match):
                            self.assertIn(reverse('settings_step', args=[slug]), self.found_by(name, language, match))
                # What a script draws, such as the settings of one table, stands in the markup as data.
                for key in (*SETTING_WORDS.get(slug, ()), *(PDF_WORDS if slug == 'extras' else ())):
                    with self.subTest(slug, language=language, key=key):
                        self.assertIn(strings[key], unescape(html))

    def test_the_search_finds_a_step_by_what_people_call_it(self):
        self.fill()
        for slug, _icon, hints in SETUP_STEPS:
            for hint in hints:
                with self.subTest(slug, hint=hint):
                    self.assertIn(reverse('settings_step', args=[slug]), self.found_by(hint, 'en'))
        for language, slug, texts in (
            ('en', 'tables', ('default sorting', 'file names', 'columns excel')), ('en', 'ribbon', ('tools stay', 'sticky ribbon')),
            ('ar', 'tables', ('أسماء الملفات', 'تحميل', 'الفرز', 'فرز')), ('ar', 'ribbon', ('بقاء الأدوات',)),
            ('en', 'logging', ('failed sign-in', 'permission denied', 'default actions')), ('ar', 'logging', ('محاولة دخول فاشلة', 'إنهاء جلسة')),
            ('en', 'security', ('password length',)), ('ar', 'security', ('كلمة المرور', 'كلمات مرور', 'طول كلمة المرور')), ('ar', 'email', ('البريد', 'كلمة المرور')),
        ):
            for text in texts:
                with self.subTest(slug, text=text):
                    self.assertIn(reverse('settings_step', args=[slug]), self.found_by(text, language, 'words'))

    @patch('dlux.pdf.pdf_tools_registered', return_value=False)
    def test_the_search_does_not_name_tools_that_the_step_leaves_out(self, _registered):
        self.assertEqual(self.found_by(get_strings('en')['pdf_option_history_enabled'], 'en'), [])

    def test_the_whole_form_saves_a_step_as_its_own_form_does(self):
        for slug in STEP_CLASSES:
            with self.subTest(slug):
                found = []
                before = self.fill()
                for whole in (False, True):
                    SystemSettings.objects.update(**before)
                    request = RequestFactory().post('/', {'default_language': 'en'} if slug == 'languages' else {})
                    request.user, request.session = self.admin, self.client.session
                    kwargs = {'instance': SystemSettings.objects.get(), 'request': request}
                    form = (
                        SystemSettingsForm(request.POST, step=SETUP_STEP_INDEX[slug], **kwargs) if whole
                        else settings_step_form(slug)(request.POST, **kwargs)
                    )
                    self.assertTrue(form.is_valid(), form.errors)
                    form.save()
                    found.append(stored())
                self.assertEqual(set(differences(*found)) - {'cache_revision'}, set())

    def test_every_step_has_a_form_of_its_own(self):
        self.assertEqual(tuple(STEP_CLASSES), SETUP_STEP_SLUGS)
        self.assertIs(type(settings_form(None)), SystemSettingsForm)
        for index in range(len(SETUP_STEP_SLUGS)):
            self.assertIsInstance(settings_form(index), SettingsStepForm)

    def test_a_saved_step_is_not_drawn(self):
        self.fill()
        for slug in STEP_CLASSES:
            with self.subTest(slug), patch.object(
                SettingsStepForm, '_window', side_effect=AssertionError('drawn')
            ):
                self.assert_saved(self.post(slug))

    def test_an_error_while_drawing_is_not_swallowed(self):
        """Crispy reads ``form.helper`` with getattr(), which hides an AttributeError."""
        form = settings_step_form('search')(instance=SystemSettings.load())
        with patch.object(STEP_CLASSES['search'], 'draw', side_effect=AttributeError('typo')):
            with self.assertRaisesMessage(RuntimeError, 'typo'):
                render_crispy_form(form)

    def test_a_refused_step_shows_what_was_typed_and_why(self):
        self.fill()
        html = self.post('backups', {
            'backup_retention_days': '-5', 'backup_max_attempts': '7', 'backup_auto_export_target': '../out'}).json()['html']
        self.assertIn('data-dlux-refused', html)
        self.assertRegex(html, r'name="backup_max_attempts" value="7"')
        beside_save = html.split('data-dlux-save-refusal', 1)[1].split("type='submit'", 1)[0]
        self.assertIn('Retention age (days)', beside_save)
        self.assertIn('relative storage folder', beside_save)
        self.assertEqual(re.findall(r'data-dlux-setup-step="(\w+)"', html), ['backups'])

    def test_weather_without_a_key_is_refused_in_a_language_without_our_texts(self):
        self.fill()
        row = SystemSettings.objects.get()
        row.extra_config = {}
        row.save()
        with patch('dlux.translations.get_strings', return_value={}), patch('dlux.forms.weather.weather_offered', return_value=True):
            form = self.form('extras', {'weather_enabled': 'on', 'weather_locations': '{'})
            self.assertEqual(set(form.errors), {'weather_api_key', 'weather_locations'})

    def test_an_editor_that_sends_nonsense_is_refused(self):
        before = self.fill()
        for step, name in (('navbar', 'navbar_config'), ('profile', 'profile_config'), ('logging', 'log_config'),
                           ('backups', 'backup_config')):
            for value in ('{', '[1]', '"x"'):
                with self.subTest(step, value=value):
                    answer = self.post(step, {name: value}).json()
                    self.assertFalse(answer['success'])
                    self.assertIn('unreadable', answer['html'])
        self.assertEqual(before, stored())
        from dlux.translations.strings.ar import STRINGS as arabic
        from dlux.translations.strings.en import STRINGS as english

        for key in ('error_sys_editor_unreadable', 'error_sys_backup_target_invalid', 'error_sys_window_outdated'):
            self.assertTrue(english[key] and arabic[key] and english[key] != arabic[key])

    def test_a_character_no_page_can_show_is_refused(self):
        before = self.fill()
        entry = {'kind': 'item', 'id': 'x', 'url_name': 'user_profile'}
        for text in ('Office \ud83d', 'Office \0'):
            for step, name, value in (
                    ('languages', 'translations_override', {'en': {'save': text}}), ('languages', 'languages', {'en': {'name': text}}),
                    ('branding', 'system_names', {'en': text}), ('sidebar', 'sidebar_config', {'entries': [{**entry, 'label': text}]}),
                    ('ribbon', 'ribbon_config', {'auth.user': {'tabs': [{'label': text}]}}),
                    ('tables', 'tables_config', {'file_names': {'auth.user': {'prefix': text}}})):
                with self.subTest(step, name=name, text=ascii(text)):
                    answer = self.post(step, {name: json.dumps(value)}).json()
                    self.assertFalse(answer['success'])
                    self.assertIn('cannot be shown', answer['html'])
        self.assertEqual(before, stored())
        self.assert_saved(self.post('branding', {'system_names': json.dumps({'en': 'Office \U0001f600', 'ar': 'مكتب'})}))
        self.assertEqual(stored()['system_names'], {'en': 'Office \U0001f600', 'ar': 'مكتب'})

    def test_an_editor_nested_too_deep_is_refused(self):
        before = self.fill()
        for step, name in (('profile', 'profile_config'), ('tables', 'tables_config'), ('ribbon', 'ribbon_config')):
            for text in ('{', '[' * 100000, '[' * 100000 + ']' * 100000):
                with self.subTest(step, text=text[:2], size=len(text)):
                    answer = self.post(step, {name: text}).json()
                    self.assertFalse(answer['success'])
                    self.assertIn('unreadable', answer['html'])
        with patch('dlux.forms.weather.weather_offered', return_value=True):
            answer = self.post('extras', {'weather_enabled': 'on', 'weather_api_key': 'k' * 32, 'weather_locations': '[' * 100000})
        self.assertIn('Locations must be valid', answer.json()['html'])
        self.assertEqual(before, stored())

    def test_a_list_or_an_object_in_place_of_a_choice(self):
        self.fill()
        self.assert_saved(self.post('profile', {'profile_config': json.dumps({'security_nudges': {}, 'show_activity_feed': False})}))
        self.assertFalse(stored()['profile_config']['show_activity_feed'])

    def test_a_greeting_given_as_one_text_stays(self):
        self.fill()
        row = SystemSettings.objects.get()
        row.default_language = 'ar'
        row.login_config = {**row.login_config, 'hero_message': 'Welcome to the shop'}
        row.save()
        cache.clear()
        form = self.form('login_page')
        self.assertEqual(form.initial['login_hero_message_ar'], 'Welcome to the shop')
        self.assertEqual(form.initial['login_hero_message_en'], '')
        for greeting in ({'en': 'Hello', 'ar': 'أهلًا'}, ''):
            SystemSettings.objects.update(login_config={**row.login_config, 'hero_message': greeting})
            initial = self.form('login_page').initial
            self.assertEqual(
                {code: initial[f'login_hero_message_{code}'] for code in ('en', 'ar')}, greeting or {'en': '', 'ar': ''})

    def greetings(self):
        """What a visitor reads on the sign-in, sign-up and code pages, in each language."""
        cache.clear()
        found = {}
        for page in ('login', 'password_reset', 'verify_otp_login'):
            for language in ('en', 'ar'):
                visitor = self.client_class()
                session = visitor.session
                session.update({'lang': language, 'pre_2fa_user_id': self.admin.pk, 'pre_2fa_method': 'totp',
                                'pre_2fa_started_at': time.time()})
                session.save()
                html = visitor.get(reverse(page)).content.decode()
                found[page, language] = unescape(re.search(r'data-dlux-login-hero="([^"]*)"', html)[1])
        return found

    def test_a_greeting_given_as_one_text_still_greets_everybody_after_a_save(self):
        self.fill()
        row = SystemSettings.objects.get()
        set_profile_totp_state(self.admin.profile, raw_secret='JBSWY3DPEHPK3PXP', enabled=True)
        for default, text in (('ar', 'أهلًا بكم'), ('en', 'Welcome to the shop')):
            with self.subTest(default):
                row.default_language = default
                row.login_config = {**row.login_config, 'style': 'fullpage', 'hero_message': text}
                row.save()
                before = self.greetings()
                self.assertEqual(set(before.values()), {text})
                opened = self.form('login_page').initial
                self.assert_saved(self.post('login_page', {
                    name: 'on' if value is True else value for name, value in opened.items() if value}))
                self.assertEqual(stored()['login_config']['hero_message'], {'en': '', 'ar': '', 'fr': '', default: text})
                self.assertEqual(self.greetings(), before)

    def test_an_empty_greeting_shows_the_one_that_is_filled_in(self):
        self.fill()
        row = SystemSettings.objects.get()
        set_profile_totp_state(self.admin.profile, raw_secret='JBSWY3DPEHPK3PXP', enabled=True)
        for english, arabic in (('Hello', 'أهلًا'), ('Hello', ''), ('', 'أهلًا'), ('', '')):
            with self.subTest(english=english, arabic=arabic):
                row.login_config = {**row.login_config, 'style': 'fullpage', 'hero_message': {'en': english, 'ar': arabic}}
                row.save()
                self.assertEqual(
                    self.greetings(), {(page, language): text for page in ('login', 'password_reset', 'verify_otp_login')
                                       for language, text in (('en', english or arabic), ('ar', arabic or english))})

    def test_the_name_of_a_header_fits_with_its_prefix(self):
        self.fill()
        for name, fits in (('X' * 251, False), ('HTTP_' + 'X' * 250, True), ('X' * 250, True), ('CF-Connecting-IP', True)):
            form = self.form('security', {'client_ip_mode': 'custom', 'client_ip_custom_header': name})
            self.assertEqual('client_ip_custom_header' not in form.errors, fits, len(name))
        self.assert_saved(self.post('security', {'client_ip_mode': 'custom', 'client_ip_custom_header': 'X' * 250}))
        kept = stored()['client_ip_config']['custom_header']
        self.assertEqual(kept, 'HTTP_' + 'X' * 250)
        self.assert_saved(self.post('security', {'client_ip_mode': 'custom', 'client_ip_custom_header': kept}))

    def test_a_policy_address_leads_to_a_page(self):
        self.fill()
        long = 'https://example.com/terms?' + 'x' * 474
        for address in ('javascript:alert(1)', 'data:text/html,x', '//example.com/terms', 'example.com/terms', 'terms'):
            answer = self.post('security', {'terms_url': address, 'privacy_policy_url': address}).json()
            self.assertFalse(answer['success'], address)
            self.assertEqual(set(self.form('security', {'terms_url': address, 'privacy_policy_url': address}).errors),
                             {'terms_url', 'privacy_policy_url'})
            self.assertIn('starts with https://', answer['html'].split('data-dlux-save-refusal', 1)[1])
        for address in (long, 'HTTP://example.com', '/pages/terms/', 'mailto:privacy@example.com', ''):
            self.assert_saved(self.post('security', {'terms_url': address, 'privacy_policy_url': address}))
            saved = stored()['registration_config']
            self.assertEqual((saved['terms_url'], saved['privacy_policy_url']), (address, address))

    def test_a_stored_policy_address_that_is_a_script_is_no_link(self):
        for address, drawn in (('javascript:alert(1)', False), ('data:text/html,x', False), ('https://example.com/terms', True),
                               ('/pages/terms/', True), ('//example.com/terms', True)):
            config = {'terms_url': address, 'privacy_policy_url': address}
            self.assertEqual([policy_link(kind, config) for kind in ('terms', 'privacy')], [address if drawn else ''] * 2)

    def test_the_sidebar_window_shows_what_the_project_says_about_a_choice_that_is_not_stored(self):
        """What was stored before the choice was there says nothing about it, and saving the window must not change it."""
        SystemSettings.objects.update(sidebar_config={'enabled': True, 'density': 'roomy'})
        with override_settings(DLUX_CONFIG={'sidebar': {'toggle_position': 'sidebar', 'density': 'dense'}}):
            cache.clear()
            clear_system_config_cache()
            initial = settings_form(SETUP_STEP_INDEX['sidebar'], instance=SystemSettings.objects.get()).initial
            in_force = get_system_config()['sidebar']
        clear_system_config_cache()
        for key, value in (('toggle_position', 'sidebar'), ('density', 'roomy')):
            self.assertEqual((initial[f'sidebar_{key}'], in_force[key]), (value, value), key)

    def test_a_policy_text_in_a_language_the_page_did_not_show_stays(self):
        """The window was opened before somebody added a language."""
        self.fill()
        row = SystemSettings.objects.get()
        kept = {'en': 'Terms', 'ar': 'الشروط', 'fr': 'Conditions'}
        row.registration_config = {**row.registration_config, 'terms_text': kept, 'privacy_text': kept}
        row.save()
        cache.clear()
        self.assertEqual(set(self.form('security').context.languages), set(kept))
        self.assert_saved(self.post('security', {
            'terms_text_en': 'New terms', 'terms_text_ar': '', 'privacy_text_en': 'Privacy', 'privacy_text_ar': 'الخصوصية'}))
        saved = stored()['registration_config']
        self.assertEqual(saved['terms_text'].get('fr'), 'Conditions')
        self.assertEqual(saved['privacy_text'].get('fr'), 'Conditions')
        self.assertEqual((saved['terms_text'].get('en'), saved['terms_text'].get('ar') or ''), ('New terms', ''))

    def test_the_same_step_saved_meanwhile_is_read_again_and_not_built_again(self):
        """What the page had greyed out follows the newer row, what was typed stands."""
        self.fill()
        form = self.form('backups', {
            'dlux_locked_fields': 'backup_schedule_interval_hours,backup_incremental_enabled', 'backup_retention_days': '9'})
        self.assertTrue(form.is_valid(), form.errors)
        row = SystemSettings.objects.get()
        row.backup_config = {
            **row.backup_config, 'schedule_interval_hours': 77, 'incremental_enabled': False, 'retention_days': 400}
        row.save()
        with patch.object(type(form), '__init__', side_effect=AssertionError('built again')):
            form.save()
        saved = stored()['backup_config']
        self.assertEqual((saved['schedule_interval_hours'], saved['incremental_enabled'], saved['retention_days']), (77, False, 9))

    def test_a_draft_holds_what_the_save_would_leave_and_stores_nothing(self):
        for slug in STEP_CLASSES:
            with self.subTest(slug):
                before = self.fill()
                form = self.form(slug, {'default_language': 'en'} if slug == 'languages' else {})
                self.assertTrue(form.is_valid(), form.errors)
                draft = form.save(commit=False)
                self.assertEqual(before, stored())
                wanted = {column: getattr(draft, column) for column in self.columns(slug)}
                self.assert_saved(self.post(slug))
                saved = SystemSettings.objects.get()
                self.assertEqual({column: getattr(saved, column) for column in wanted}, wanted)

    def columns(self, slug):
        own = columns_of(keys_of((slug,)))
        return {*own, *(name for column in own for name in columns_of(MIRRORS.get(column, ())))}


class ThemeThatIsNotAllowedAnyMoreTests(SettingsSaveBase):
    def store(self, theme):
        self.fill()
        row = SystemSettings.objects.get()
        row.default_theme = theme
        row.theme_config = {**row.theme_config, 'allowed_themes': ['dark']}
        row.homepage_config = {
            **row.homepage_config, 'public': {**row.homepage_config['public'], 'enabled': False, 'theme': theme}}
        row.save()
        cache.clear()

    def test_it_stops_no_other_step(self):
        for step in SETUP_STEP_SLUGS:
            if step in ('appearance', 'extras'):
                continue
            with self.subTest(step):
                self.store('light')
                self.assert_saved(self.post(step))
                self.assertEqual(stored()['default_theme'], 'light')

    def test_the_greyed_out_public_page_keeps_it(self):
        """With the public page off its theme is not posted, and is stored as it is."""
        self.store('light')
        self.assert_saved(self.post('homepage', {
            'home_url': '/changed/',
            'dlux_locked_fields': 'public_root_theme,public_root_title,public_root_url,public_root_url_discovered'}))
        homepage = stored()['homepage_config']
        self.assertEqual((homepage['default_url'], homepage['public']['theme']), ('/changed/', 'light'))

    def test_a_value_that_was_typed_is_still_checked(self):
        self.store('light')
        answer = self.post('homepage', {'public_root': 'on', 'public_root_theme': 'light'}).json()
        self.assertFalse(answer['success'])

    def test_themes_and_fonts_ask_for_another_one(self):
        self.store('light')
        self.assertFalse(self.post('appearance', {'default_theme': 'light', 'allowed_themes': ['dark']}).json()['success'])
        self.assert_saved(self.post('appearance', {'default_theme': 'dark', 'allowed_themes': ['dark']}))


class WhoMayOpenAStepTests(SettingsSaveBase):
    def test_nobody_but_a_superuser_at_any_step(self):
        before = self.fill()
        users = get_user_model().objects
        for person in (users.create_user('plain', password=PASSWORD), users.create_user('staff', password=PASSWORD, is_staff=True), None):
            self.client.logout()
            if person:
                self.client.force_login(person)
            for step in SETUP_STEP_SLUGS:
                with self.subTest(step, person=str(person)):
                    own = reverse('settings_step', args=[step])
                    for response in (self.client.get(address(step)), self.post(step), self.client.get(own), self.client.post(own, {}, **AJAX)):
                        self.assertIn(response.status_code, (403,) if person else (302, 401, 403))
                        self.assertNotIn(b'wizard-step', response.content)
        self.assertEqual(before, stored())

    def test_the_address_of_a_step_asks_for_a_superuser_itself(self):
        """The view of a project behind it may let everybody in."""
        self.fill()
        users = get_user_model().objects
        people = (users.create_user('plain', password=PASSWORD), users.create_user('staff', password=PASSWORD, is_staff=True), None)
        with override_settings(ROOT_URLCONF=OpenWindow):
            own = reverse('settings_step', args=['search'])
            for person in people:
                self.client.logout()
                if person:
                    self.client.force_login(person)
                for send in (self.client.get, self.client.post):
                    with self.subTest(person=str(person), method=send.__name__):
                        self.assertEqual(send(own).status_code, 403 if person else 302)
            self.client.force_login(self.admin)
            with self.assertRaisesMessage(AssertionError, 'reached'):
                self.client.get(own)

    def test_a_step_form_by_itself_saves_for_nobody_else(self):
        before = self.fill()
        staff = get_user_model().objects.create_user('staff', password=PASSWORD, is_staff=True)
        for slug in STEP_CLASSES:
            with self.subTest(slug):
                form = self.form(slug, {'default_language': 'en'} if slug == 'languages' else {})
                form.request.user = staff
                form.asks_password = False
                self.assertTrue(form.is_valid(), form.errors)
                with self.assertRaises(PermissionDenied):
                    form.save()
        self.assertEqual(before, stored())


class ProjectWindow(DynamicModalManagerView):
    def get(self, request, *args, **kwargs):
        answer = super().get(request, *args, **kwargs)
        answer['X-Project'] = request.GET['step']
        return answer


def let_in_everybody(request, **kwargs):
    raise AssertionError('reached')


# A project that puts its own view on the address of the window, before DjangoLux's urls.
urlpatterns = [
    path('sys/modals/manager/<str:app_label>/<str:model_name>/<str:pk>/', ProjectWindow.as_view()),
    path('', include('dlux.urls')),
]


class OpenWindow:
    """The same with a view that answers whoever asks."""

    urlpatterns = [path('sys/modals/manager/<str:app_label>/<str:model_name>/<str:pk>/', let_in_everybody), path('', include('dlux.urls'))]


class StepAddressTests(SettingsSaveBase):
    def test_every_step_opens_and_saves_at_its_own_address(self):
        def tidy(html):
            return re.sub(r'(csrfmiddlewaretoken" value|action)="[^"]*"', '', html)

        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                before = self.fill()
                own = reverse('settings_step', args=[step])
                self.assertTrue(own.startswith('/sys/settings/step/'))
                html = self.client.get(own).json()['html']
                self.assertEqual(tidy(html), tidy(self.client.get(address(step)).json()['html']))
                self.assertIn(f'action="{own}?step={SETUP_STEP_INDEX[step]}"', html)
                data = {'default_language': 'en'} if step == 'languages' else {}
                self.assert_saved(self.client.post(own, data, **AJAX))
                at_own = stored()
                SystemSettings.objects.update(**before)
                cache.clear()
                self.assert_saved(self.post(step))
                self.assertEqual(set(differences(at_own, stored())) - {'cache_revision'}, set())

    def test_the_address_decides_and_not_a_number_in_it(self):
        self.fill()
        html = self.client.get(reverse('settings_step', args=['search']) + '?step=0').json()['html']
        self.assertEqual(re.findall(r'data-dlux-setup-step="(\w+)"', html), ['search'])

    def test_a_window_from_before_an_update_saves_nothing(self):
        """The number in its address may be another step by now, and a switch it did not have would read as off."""
        before = self.fill()
        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                html = self.window_html(step)
                mark = re.search(rf"name='{DRAWN_FOR_KEY}' value='([^']+)'", html)[1]
                other = next(slug for slug in SETUP_STEP_SLUGS if slug != step)
                older = {'csrfmiddlewaretoken': 'x'}
                for sent in (older, {**older, DRAWN_FOR_KEY: self.form(other).drawn_for}, {DRAWN_FOR_KEY: f'{step}.0'}):
                    for own in (address(step), reverse('settings_step', args=[step])):
                        answer = self.client.post(own, sent, **AJAX)
                        self.assertEqual((answer.status_code, answer.json()['success']), (409, False))
                        self.assertIn('Reload the page', answer.json()['error'])
                self.assertEqual(mark, self.form(step).drawn_for)
        self.assertEqual(before, stored())
        # The window as it is drawn now is saved.
        self.assert_saved(self.client.post(address('titlebar'), {
            'csrfmiddlewaretoken': 'x', DRAWN_FOR_KEY: self.form('titlebar').drawn_for}, **AJAX))

    def window_html(self, step):
        return self.client.get(address(step)).json()['html']

    def test_no_other_step_and_no_other_method(self):
        self.fill()
        self.assertEqual(self.client.get('/sys/settings/step/nothing/').status_code, 404)
        self.assertEqual(self.client.delete(reverse('settings_step', args=['search'])).status_code, 405)

    @override_settings(ROOT_URLCONF='dlux.tests.test_settings_steps')
    def test_a_project_that_replaced_the_window_keeps_it(self):
        self.fill()
        answer = self.client.get(reverse('settings_step', args=['search']))
        self.assertEqual(answer['X-Project'], str(SETUP_STEP_INDEX['search']))
        self.assert_saved(self.client.post(reverse('settings_step', args=['search']), {}, **AJAX))

    def test_the_refused_password_is_asked_for_there_too(self):
        before = self.fill()
        session = self.client.session
        session.pop(typed_password.SESSION_KEY, None)
        session.save()
        answer = self.client.post(reverse('settings_step', args=['email']), {'email_config_host': 'x.example.com'}, **AJAX).json()
        self.assertFalse(answer['success'])
        self.assertIn('confirm_password', answer)
        self.assertEqual(before, stored())

    def test_two_steps_on_one_page_share_no_id_and_no_name(self):
        self.fill()
        request = RequestFactory().get('/')
        request.user, request.session, request.csp_nonce = self.admin, self.client.session, ''
        ids, names = {}, {}
        for step in SETUP_STEP_SLUGS:
            html = render_to_string('dlux/setup/step_form.html', {'form': settings_step_form(step)(request=request)}, request=request)
            self.assertIn(f'action="{reverse("settings_step", args=[step])}"', html)
            for id_ in set(re.findall(r'''\sid=["']([^"']+)''', html)):
                ids.setdefault(id_, []).append(step)
            for name in NamedControls(html).names - WINDOW_CONTROLS:
                names.setdefault(name, []).append(step)
        self.assertGreater(len(ids), 400)
        self.assertEqual({key: steps for found in (ids, names) for key, steps in found.items() if len(steps) > 1}, {})


class ProjectsOwnFormTests(TestCase):
    """``SystemSettingsForm`` is public: a project may extend it, or put its own view on the address of the window."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = get_user_model().objects.create_superuser('own-admin', 'own@example.com', PASSWORD)
        SystemSettings(pk=1, is_configured=True).save()

    def answer(self, view, data=None):
        window = f"/sys/modals/manager/dlux/SystemSettings/1/?step={SETUP_STEP_INDEX['search']}"
        factory = RequestFactory()
        request = factory.get(window) if data is None else factory.post(window, data, **AJAX)
        request.user, request.session = self.admin, {}
        request.csp_nonce = ''
        return json.loads(view.as_view()(request, app_label='dlux', model_name='SystemSettings', pk=1).content)

    def test_a_view_of_the_project_gets_the_window_of_the_step(self):
        class ProjectView(DynamicModalManagerView):
            pass

        html = self.answer(ProjectView)['html']
        self.assertEqual(re.findall(r'data-dlux-setup-step="(\w+)"', html), ['search'])
        self.assertTrue(self.answer(ProjectView, {'titlebar_global_search_mode': 'always'})['success'])
        self.assertEqual(stored()['search_config']['display_mode'], 'always')

    def test_a_form_of_the_project_keeps_the_window(self):
        class ProjectForm(SystemSettingsForm):
            project_note = forms.CharField(required=False)

            def clean(self):
                cleaned = super().clean()
                seen.append((cleaned['project_note'], cleaned['titlebar_global_search_mode']))
                return cleaned

        class ProjectView(DynamicModalManagerView):
            form_class = ProjectForm

        seen = []
        self.assertIn('data-dlux-setup-step="search"', self.answer(ProjectView)['html'])
        self.assertTrue(self.answer(ProjectView, {
            'titlebar_global_search_mode': 'always', 'project_note': 'hello'})['success'])
        self.assertEqual(seen, [('hello', 'always')])
        self.assertEqual(stored()['search_config']['display_mode'], 'always')
