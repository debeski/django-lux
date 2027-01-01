"""One save for the settings row: a step writes what it declares, the rules between steps, and two people at once."""

import ast
import json
import re
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.db.models.signals import post_save, pre_save
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from dlux.assets import create_managed_asset, register_managed_font
from dlux.forms.settings_steps import SettingsFormBase, settings_form
from dlux.models import ActivityLog, SystemSettings, SystemSettingsSnapshot
from dlux.system import settings_keys, settings_rules
from dlux.system.constants import SETUP_STEP_INDEX, SETUP_STEP_SLUGS, TABLE_CONFIG_KEYS, TITLEBAR_ACTIONS_ORDER
from dlux.system.normalizers import normalize_email_config
from dlux.system.registry import iter_setting_groups
from dlux.system.settings_keys import MIRRORS, SETUP_KEYS, STEP_KEYS, with_unknown_keys
from dlux.system.settings_rules import RULES, RuleContext, keys_changed_by_rules, run_rules
from dlux.system.settings_save import SettingsRefused, save_settings
from dlux.system.weather import normalize_weather_config
from dlux.tests.test_managed_assets import font_upload
from dlux.tests.test_settings_password import PASSWORD
from dlux.tests.test_social_signin import password_typed
from dlux.utils import encrypt_email_secret
from dlux.utils.config import get_group_home_urls, set_group_home_url
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

UNKNOWN = 'key_of_a_newer_version'
AJAX = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}

# Written by hand, so that a wrong declaration in settings_keys fails here. A column alone means all of it.
WRITES = {
    'branding': {
        'system_names', 'logo', 'logo_asset_id', 'favicon', 'favicon_asset_id', 'layout_config.footer_enabled',
        'layout_config.footer_text', 'layout_config.footer_link_text', 'layout_config.footer_link_url',
    },
    # The main language of second texts, which would else follow the default language.
    'languages': {'default_language', 'language_config', 'tables_config', 'tables_kept', *(f'layout_config.{key}' for key in TABLE_CONFIG_KEYS)},
    'email': {'email_config', 'notification_config.email.enabled', 'notification_config.email.default'},
    'security': {'auth_config', 'registration_config', 'client_ip_config', 'extra_config.signin'},
    'appearance': {
        'default_theme', 'theme_config', 'typography_config', 'layout_config.table_edges', 'layout_config.card_edges',
    },
    'titlebar': {f'titlebar_config.{key}' for key in (
        'accent_edge', 'show_title', 'show_logo', 'show_home_button', 'show_sections_button', 'buttons_shape', 'home_shape', 'title_align',
        'title_size', 'height', 'surface', 'logo_treatment', 'logo_treatment_shape', 'user_hub_style',
        'actions_layout', 'show_language_switcher', 'actions_order',
    )},
    'sidebar': {'sidebar_config'},
    'bottom_bar': {'bottom_bar_config'},
    'navbar': {'navbar_config'},
    'ribbon': {'ribbon_config', *(f'layout_config.ribbon_{key}' for key in (
        'layout', 'style', 'title', 'nesting', 'sticky', 'advanced_trigger'))},
    'tables': {'tables_config', 'tables_kept', *(f'layout_config.{key}' for key in TABLE_CONFIG_KEYS)},
    'layout': {'options_style_rev', *(
        f'layout_config.{key}' for key in ('default_form_density', 'default_modal_size', 'options_style', 'inplace_navigation'))},
    'homepage': {
        'homepage_config', 'home_url', 'public_root_config', 'profile_config.allow_user_home_url',
        'titlebar_config.hide_on_public_unauthenticated_index',
    },
    'login_page': {'login_config', 'login_logo_asset_id', 'login_background_asset_id'},
    'profile': {f'profile_config.{key}' for key in (
        'show_completion_widget', 'show_session_device_cards', 'show_activity_feed', 'security_nudges',
        'onboarding_enabled', 'onboarding_options',
    )},
    'search': {'search_config', 'titlebar_config.global_search_mode', 'titlebar_config.global_search_include_data'},
    'notifications': {'notification_config'},
    'logging': {'log_config'},
    'backups': {'backup_config'},
    'extras': {'extra_config.scanlink', 'extra_config.entry_clipboard', 'extra_config.weather', 'extra_config.ocr',
               'extra_config.app.dlux.pdf'},
}

# Valid texts that are not the defaults; switches and numbers are changed by code.
TEXTS = {
    'tables_config': {'default_table_density': 'dense', 'row_actions_style': 'both',
                      'columns': {'auth.user': {'hidden': ['email']}},
                      'downloads': {'auth.user': {'offer': ['excel_page'], 'columns': ['username']}},
                      'second_labels': {'document_files_app.press': {'name': {'mode': 'hand'}}}, 'second_label_site': {'mode': 'auto', 'main': 'fr'}, 'label_words': 'en\tar\nLamp\tمصباح',
                      'file_names': {'auth.user': {'prefix': 'model', 'text': '', 'fields': ['username']}}},
    'registration_config': {
        'registration_activation_mode': 'verified_pending_approval', 'registration_method': 'email_code',
        'terms_url': 'https://example.com/terms', 'privacy_policy_url': 'https://example.com/privacy',
        'privacy_notice_text': 'Read it', 'registration_policy_version': '7', 'terms_text': {'en': 'Terms'},
        'privacy_policy_text': {'ar': 'سياسة'},
    },
    'homepage_config': {'default_url': '/start/', 'public': {
        'url': '/welcome/', 'theme': 'dark', 'title': 'Welcome', 'meta_description': 'A site', 'modal_size': 'wide'}},
    'client_ip_config': {'mode': 'custom', 'custom_header': 'HTTP_X_CLIENT'},
    'notification_config': {
        'flash': {'position': 'bottom_end', 'size': 'compact', 'text_size': 'lg', 'style': 'flat'},
        'automatic': {'update': 'full', 'actor_flash_actions': ['update']}},
    'layout_config': {
        'table_edges': 'normal', 'card_edges': 'half_rounded', 'default_form_density': 'dense', 'default_modal_size': 'wide',
        'options_style': 'cards', 'ribbon_layout': 'compact', 'ribbon_style': 'flat', 'ribbon_nesting': 'rail',
        'inplace_navigation': 'on',
        'ribbon_advanced_trigger': 'always', 'footer_text': 'Our footer', 'footer_link_text': 'More',
        'footer_link_url': 'https://example.com/',
    },
    'language_config': {
        'languages': {'en': {'name': 'English', 'dir': 'ltr', 'flag': ''}, 'ar': {'name': 'العربية', 'dir': 'rtl', 'flag': ''},
                      'fr': {'name': 'Français', 'dir': 'ltr', 'flag': ''}},
        'translations_override': {'en': {'save': 'Keep'}}},
    'theme_config': {'allowed_themes': ['light', 'dark'], 'theme_picker_location': 'titlebar'},
    'login_config': {'style': 'centered', 'banner_color': '#123456', 'logo_treatment': 'halo',
                     'logo_treatment_shape': 'pill', 'hero_message': {'en': 'Hello', 'ar': 'أهلا', 'fr': ''}},
    'titlebar_config': {
        'buttons_shape': 'square', 'home_shape': 'square', 'title_align': 'center', 'title_size': 'lg', 'height': 'dense',
        'surface': 'glass', 'logo_treatment': 'halo', 'logo_treatment_shape': 'pill', 'actions_layout': 'grouped',
        'user_hub_style': 'titlebar_actions', 'actions_order': ['help', *(a for a in TITLEBAR_ACTIONS_ORDER if a != 'help')],
        'global_search_mode': 'always', 'hide_on_public_unauthenticated_index': False},
    'search_config': {'enabled': True, 'display_mode': 'always'},
    'sidebar_config': {'audience': 'staff', 'density': 'dense', 'collapse_mode': 'hidden', 'toggle_icon': 'bi-layout-sidebar',
                       'toggle_position': 'sidebar', 'entries': [
        {'kind': 'item', 'id': 'control_panel', 'url_name': 'control_panel', 'label': 'Mine'}]},
    'bottom_bar_config': {'mode': 'replace', 'source': 'own', 'entries': [
        {'url_name': 'user_profile', 'labels': {'en': 'Me'}, 'icon': 'bi-person'}]},
    'navbar_config': {'default_mode': 'history', 'root': {'mode': 'home'}, 'hierarchy': {'nodes': [
        {'kind': 'route', 'id': 'user_profile', 'url_name': 'user_profile', 'children': []}]}},
    'log_config': {'user': {'models': {'auth.user': {'enabled': False}}}, 'system': {'models': {'auth.group': {'enabled': False}}}},
    'profile_config': {'security_nudges': 'off'},
    'backup_config': {'auto_export_target': 'copies/here', 'exclude_models': ['auth.group']},
    'email_config': {'transport': 'direct', 'secret_storage': 'encrypted_db', 'host': 'smtp.example.com', 'username': 'u',
                     'default_from_email': 'site@example.com', 'failure_notification_recipients': ['ops@example.com']},
}


def changed(value, texts):
    """``value`` with every switch turned and every number raised, and the texts of ``texts``."""
    if isinstance(value, dict) and value:
        given = texts if isinstance(texts, dict) else {}
        return {key: changed(inner, given.get(key)) for key, inner in value.items()}
    if texts is not None:
        return deepcopy(texts)
    if isinstance(value, bool):
        return not value
    return value + 1 if isinstance(value, int) else deepcopy(value)


def with_unknown(value, shape):
    """An unknown key beside the known ones, at every level that has fixed keys."""
    if not isinstance(shape, dict) or not shape or not isinstance(value, dict):
        return value
    return {**{key: with_unknown(inner, shape.get(key)) for key, inner in value.items()}, UNKNOWN: {'kept': [1, 2]}}


def stored():
    return SystemSettings.objects.values().get(pk=1)


def differences(before, after, path=''):
    """The paths whose value is not the same any more; a list or a mapping that is one value counts as one."""
    if isinstance(before, dict) and isinstance(after, dict):
        for key in dict.fromkeys([*before, *after]):
            inner = f'{path}.{key}' if path else key
            if key not in before or key not in after:
                yield inner
            else:
                yield from differences(before[key], after[key], inner)
    elif before != after or type(before) is not type(after):
        yield path


def unknown_paths(value, path=''):
    if isinstance(value, dict):
        for key, inner in value.items():
            here = f'{path}.{key}' if path else key
            if key == UNKNOWN:
                yield here
            else:
                yield from unknown_paths(inner, here)


def declared(step, path):
    return any(path == name or path.startswith(f'{name}.') for name in WRITES[step])


class SettingsSaveBase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        # A request leaves its language switched on, here French, for the tests that follow.
        self.addCleanup(translation.deactivate)
        self.admin = get_user_model().objects.create_superuser('save-admin', 'admin@example.com', PASSWORD)
        self.client.force_login(self.admin)
        password_typed(self.client)

    def fill(self):
        """A configured row on which nothing is the default, with unknown keys in every column."""
        row = SystemSettings(pk=1, is_configured=True, default_language='fr', default_theme='dark', options_style_rev=1)
        for group in iter_setting_groups():
            column = group.storage_field
            if column in ('extra_config', 'ribbon_config', 'public_root_config'):
                continue
            defaults = group.default_factory()
            value = group.normalizer(changed(defaults, TEXTS.get(column)))
            setattr(row, column, with_unknown(value, defaults))
        row.typography_config['allowed_fonts'] = row.typography_config['allowed_fonts'][:2]
        row.typography_config['default_fonts'] = {'en': row.typography_config['allowed_fonts'][1]}
        row.email_config.update(
            port=2525, timeout=45, use_tls=True, use_ssl=False, enabled=True, verified=False,
            encrypted_password=encrypt_email_secret('typed once'), password_configured=True)
        row.ribbon_config = {
            'auth.user': {'action_order': {'manage_users': ['dest:reports']}}, UNKNOWN: {'kept': 1}}
        row.public_root_config = {UNKNOWN: {'kept': 1}}
        row.system_names = {'en': 'Filled', 'ar': 'مليء'}
        row.extra_config = {
            'scanlink': {'enabled': True, 'sites': ['https://scan.example.com'], UNKNOWN: 1},
            'entry_clipboard': {'enabled': True, UNKNOWN: 1},
            'weather': {**normalize_weather_config({
                'enabled': True, 'units': 'imperial', 'encrypted_api_key': 'sealed'}), UNKNOWN: 1},
            'ocr': {'enabled': False, 'threads': 3, UNKNOWN: 1},
            'signin': {
                'google': {'enabled': False, 'client_id': 'id.apps.example', 'encrypted_client_secret': 'sealed', UNKNOWN: 1},
                'apple': {'enabled': False, 'client_id': 'com.example', 'team_id': 'A' * 10, 'key_id': 'B' * 10,
                          'encrypted_private_key': 'sealed', UNKNOWN: 1},
                UNKNOWN: 1,
            },
            'app': {'project.one': {'limit': 41}, 'dlux.pdf': {'editing_enabled': False, UNKNOWN: 1}},
            'group_home_urls': {'Clerks': '/desk/'},
            UNKNOWN: {'kept': 1},
        }
        row.save()
        cache.clear()
        return stored()

    def post(self, step, data=None, **typed):
        if step == 'languages':
            data = {'default_language': 'en', **(data or {})}
        return self.client.post(
            reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + ('' if step is None else f'?step={SETUP_STEP_INDEX[step]}'), {**(data or {}), **typed}, **AJAX)

    def assert_saved(self, response):
        self.assertTrue(response.json().get('success'), response.content.decode()[:600])

    def form(self, step, data=None):
        request = RequestFactory().post('/', data or {})
        request.user = self.admin
        request.session = self.client.session
        return settings_form(
            SETUP_STEP_INDEX[step], request.POST, instance=SystemSettings.objects.get(), request=request)


class OneStepAtATimeTests(SettingsSaveBase):
    def test_the_filled_row_differs_from_the_defaults_everywhere(self):
        row = self.fill()
        for group in iter_setting_groups():
            defaults = group.default_factory()
            if not defaults:
                continue
            same = {
                path for path in _leaf_paths(defaults)
                if _value_at(row[group.storage_field], path) == _value_at(defaults, path)
            }
            with self.subTest(group.key):
                self.assertLessEqual(same, SAME_AS_DEFAULT.get(group.storage_field, set()))

    def test_every_step_changes_only_what_it_declares(self):
        for step in SETUP_STEP_SLUGS:
            for data in ({}, {'dlux_locked_fields': ','.join(self.fields_of(step))}):
                with self.subTest(step=step, locked=bool(data)):
                    before = self.fill()
                    self.assert_saved(self.post(step, data))
                    after = stored()
                    found = set(differences(before, after)) - {'cache_revision'}
                    self.assertEqual({path for path in found if not declared(step, path)}, set())
                    self.assertEqual(set(unknown_paths(before)) - set(unknown_paths(after)), set())
                    if not data:
                        self.assertTrue(found or step in ('extras',), 'The step saved nothing, so this proves nothing.')

    def fields_of(self, step):
        form = self.form(step)
        return [name for name, owner in form.field_steps.items() if owner == SETUP_STEP_INDEX[step]]

    def test_a_locked_section_keeps_what_it_holds(self):
        for step in ('sidebar', 'notifications', 'homepage', 'titlebar', 'tables', 'profile', 'login_page', 'search', 'layout'):
            with self.subTest(step):
                before = self.fill()
                self.assert_saved(self.post(step, {'dlux_locked_fields': ','.join(self.fields_of(step))}))
                self.assertEqual(set(differences(before, stored())) - {'cache_revision'}, set())

    def test_values_nobody_can_use_any_more_do_not_stop_another_step(self):
        """A theme, a font and a page that went away belong to their own steps."""
        for step in SETUP_STEP_SLUGS:
            if step == 'appearance':
                continue
            with self.subTest(step):
                self.fill()
                row = SystemSettings.objects.get()
                row.default_theme = 'gone'
                row.theme_config['allowed_themes'] = ['gone']
                row.typography_config['allowed_fonts'] = ['gone']
                row.save()
                self.assert_saved(self.post(step))
                self.assertEqual(stored()['default_theme'], 'gone')

    def test_a_step_can_empty_what_it_owns(self):
        self.fill()
        self.assert_saved(self.post('ribbon', {'ribbon_config': '{}'}))
        self.assertEqual(stored()['ribbon_config'], {UNKNOWN: {'kept': 1}})
        self.assert_saved(self.post('tables', {'tables_config': json.dumps({'columns': {}})}))
        self.assertEqual(stored()['tables_config']['columns'], {})
        self.assert_saved(self.post('languages', {'default_language': 'en', 'languages': '{}', 'translations_override': '{}'}))
        self.assertEqual(set(stored()['language_config']['languages']), {'en', 'ar'})
        self.assertEqual(stored()['language_config']['translations_override'], {})
        self.assertIn(UNKNOWN, stored()['language_config'])

    def test_the_older_copies_follow_their_column(self):
        self.fill()
        self.assert_saved(self.post('homepage', {
            'home_url': '/first/', 'allow_user_home_url': 'on', 'public_root': 'on', 'show_titlebar_on_public': 'on'}))
        self.assert_saved(self.post('search', {'titlebar_global_search_mode': 'disabled'}))
        self.assert_saved(self.post('tables', {'default_table_density': 'roomy'}))
        row = SystemSettings.objects.get()
        self.assertEqual((row.home_url, row.homepage_config['default_url']), ('/first/', '/first/'))
        self.assertIs(row.public_root_config['public_root'], True)
        self.assertIs(row.profile_config['allow_user_home_url'], True)
        self.assertIs(row.titlebar_config['hide_on_public_unauthenticated_index'], False)
        self.assertEqual((row.search_config['enabled'], row.titlebar_config['global_search_mode']), (False, 'disabled'))
        self.assertEqual(row.tables_config['default_table_density'], 'roomy')
        self.assertEqual({key: row.layout_config[key] for key in TABLE_CONFIG_KEYS},
                         {key: row.tables_config[key] for key in TABLE_CONFIG_KEYS})

    def test_a_save_sends_the_usual_signals_and_names_its_columns(self):
        self.fill()
        seen = []

        def listen(sender, signal, update_fields=None, **kwargs):
            seen.append((signal, set(update_fields or ()) - {'cache_revision'}))

        for signal in (pre_save, post_save):
            signal.connect(listen, sender=SystemSettings)
            self.addCleanup(signal.disconnect, listen, sender=SystemSettings)
        self.assert_saved(self.post('search'))
        columns = {'search_config', 'titlebar_config'}
        self.assertEqual(seen, [(pre_save, columns), (post_save, columns)])

    def test_the_log_names_no_image_that_nobody_touched(self):
        """Without a logo and a favicon the row holds empty texts, and an unchanged save leaves them so."""
        def logged():
            entry = ActivityLog.objects.filter(model_key='dlux.systemsettings').order_by('-pk').first()
            return set(entry.details) if entry else set()

        everything = {'default_language': 'en', 'default_theme': 'light', 'allowed_themes': ['light'], 'allowed_fonts': ['cairo'],
                      'default_table_density': 'balanced'}
        for step, data in (('branding', {}), (None, everything)):
            with self.subTest(step=step):
                self.fill()
                SystemSettings.objects.update(log_config={})
                cache.clear()
                self.assertEqual((stored()['logo'], stored()['favicon']), ('', ''))
                for names in ({'en': 'One'}, {'en': 'Two'}):
                    self.assert_saved(self.post(step, {**data, 'system_names': json.dumps(names)}))
                    self.assertIn('system_names', logged())
                    self.assertEqual(logged() & {'logo', 'favicon'}, set())
                    self.assertEqual((stored()['logo'], stored()['favicon']), ('', ''))

    def test_a_draft_shows_what_the_save_would_leave(self):
        from dlux.system.preview import build_system_draft

        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                self.fill()
                request = RequestFactory().post('/', {'default_language': 'en'} if step == 'languages' else {})
                request.user, request.session = self.admin, self.client.session
                draft = build_system_draft(request, request.POST, mode='options', step=SETUP_STEP_INDEX[step])
                before = stored()
                self.assert_saved(self.post(step))
                for field in SystemSettings._meta.concrete_fields:
                    if field.name != 'cache_revision':
                        value = field.value_from_object(draft)
                        self.assertEqual(getattr(value, 'name', value) or None, stored()[field.attname] or None, field.name)
                self.assertNotEqual(before, stored())

    def test_a_preview_offers_the_languages_of_a_site_that_never_saved_them(self):
        SystemSettings.objects.update_or_create(pk=1, defaults={'is_configured': True, 'language_config': {}})
        cache.clear()
        address = reverse('system_settings_preview_draft') + f"?step={SETUP_STEP_INDEX['tables']}"
        answer = self.client.post(address, {'default_table_density': 'dense'}, **AJAX).json()
        self.assertEqual({language['code'] for language in answer['languages']}, {'en', 'ar'})


class DeclarationTests(SimpleTestCase):
    def test_every_known_key_has_one_owner(self):
        copies = {key for keys in MIRRORS.values() for key in keys}
        owners = {}
        for step, keys in STEP_KEYS.items():
            for key in keys:
                self.assertNotIn(key, owners)
                self.assertNotIn(key, copies, 'A copy follows its column and is owned by no step.')
                owners[key] = step
        for group in iter_setting_groups():
            column = group.storage_field
            for name in settings_keys._known_keys(column) if column != 'public_root_config' else ():
                with self.subTest(column=column, name=name):
                    self.assertTrue({(column,), (column, name)} & (set(owners) | copies))

    def test_the_hand_written_list_says_the_same(self):
        for step in SETUP_STEP_SLUGS:
            keys = {*STEP_KEYS[step], *keys_changed_by_rules((step,))}
            for column, copies in MIRRORS.items():
                if (column,) in keys:
                    keys.update(copies)
            names = {'.'.join(key) + ('_id' if key[0].endswith('_asset') else '') for key in keys}
            whole = {name for name in names if '.' not in name}
            names = {name for name in names if name in whole or name.split('.')[0] not in whole}
            with self.subTest(step):
                self.assertEqual(names, WRITES[step])

    def test_setup_saves_every_column(self):
        self.assertEqual(
            {key[0] for key in SETUP_KEYS} | {key[0] for keys in MIRRORS.values() for key in keys},
            {field.name for field in SystemSettings._meta.concrete_fields}
            - {'id', 'cache_revision'})

    def test_the_pdf_options_are_the_ones_of_the_pdf_tools(self):
        from dlux.pdf import NAMESPACE

        self.assertIn(('extra_config', 'app', NAMESPACE), STEP_KEYS['extras'])

    def test_what_normalizing_returns_is_known(self):
        """A key a normalizer adds without a default would never be replaced."""
        for group in iter_setting_groups():
            if group.key in ('extra', 'ribbon'):
                continue
            with self.subTest(group.key):
                self.assertEqual(set(group.normalizer({})), set(settings_keys._known_keys(group.storage_field)))

    def test_nobody_loads_the_settings_and_saves_them_without_the_lock(self):
        """``SystemSettings.load()`` may be an older, cached copy: saving it undoes somebody else's change."""
        root = Path(settings_keys.__file__).resolve().parents[1]
        found = []
        for path in root.rglob('*.py'):
            if {'tests', 'migrations', 'scaffold'} & set(path.relative_to(root).parts):
                continue
            source = path.read_text(encoding='utf-8')
            if 'SystemSettings' not in source:
                continue
            for function in ast.walk(ast.parse(source)):
                if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if _saves_a_settings_row(function):
                        found.append(f'{path.relative_to(root)}:{function.name}')
        # The sealed secrets of every table are re-locked in one transaction, with the row locked first;
        # the command's reset locks the row, deletes it and writes a new one.
        self.assertEqual(sorted(found), ['management/commands/dlux_settings.py:_reset', 'sealing.py:_walk'])


def _saves_a_settings_row(function):
    rows, saved = set(), set()
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and re.search(r'\bSystemSettings\b', ast.unparse(node.value)):
            for target in node.targets:
                names = target.elts if isinstance(target, ast.Tuple) else [target]
                rows.update(name.id for name in names if isinstance(name, ast.Name))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'save':
            if isinstance(node.func.value, ast.Name):
                saved.add(node.func.value.id)
    return bool(rows & saved)


class UnknownKeyTests(SettingsSaveBase):
    def test_a_plain_save_keeps_them_in_every_column(self):
        before = self.fill()
        for update_fields in (None, ['titlebar_config'], ['profile_config'], ['layout_config'], ['homepage_config'], ['home_url']):
            for loaded in (SystemSettings.load, SystemSettings.objects.get):
                with self.subTest(update_fields=update_fields, loaded=loaded):
                    loaded().save(update_fields=update_fields)
                    self.assertEqual(set(differences(before, stored())) - {'cache_revision'}, set())

    def test_import_and_undo_keep_them(self):
        before = self.fill()
        payload = export_system_settings_payload(SystemSettings.objects.get())
        row = SystemSettings.objects.get()
        apply_system_settings_import(row, {
            'homepage_config': {'default_url': '/x/'}, 'titlebar_config': {'height': 'roomy'}, 'sidebar_config': {'density': 'roomy'},
            'email_config': {'timeout': 99}, 'auth_config': {'captcha_enabled': False}, 'table_edges': 'curved',
            'log_config': {'enabled': True}, 'extra_config': {'weather': {'units': 'metric'}},
        }, preserve_email_secret=True)
        self.assertEqual(set(unknown_paths(stored())), set(unknown_paths(before)))
        self.assertEqual(stored()['homepage_config']['default_url'], '/x/')
        apply_system_settings_import(
            row, payload, preserve_email_secret=True, replace_groups=True, clear_images=True,
            drop_unknown_routes=False, keep_email_verification=True)
        self.assertEqual(set(unknown_paths(before)) - set(unknown_paths(stored())), set())
        self.assertEqual({path for path in differences(before, stored())} - {'cache_revision'}, set())

    def test_an_owned_mapping_is_replaced_whole(self):
        current = {'languages': {'en': {}, 'fr': {}}, UNKNOWN: 1}
        self.assertEqual(
            with_unknown_keys('language_config', current, {'languages': {'en': {}}, 'translations_override': {}}),
            {'languages': {'en': {}}, UNKNOWN: 1, 'translations_override': {}})


class TwoPeopleTests(SettingsSaveBase):
    def meet(self, step, data, meanwhile):
        """Save ``step`` while ``meanwhile`` happens after the form was checked and before it locks the row."""
        save = SettingsFormBase.save

        def late(form, commit=True):
            with patch.object(SettingsFormBase, 'save', save):
                meanwhile()
            return save(form, commit)

        with patch.object(SettingsFormBase, 'save', late):
            return self.post(step, data)

    def test_different_steps_both_keep_their_change(self):
        """Every step against the next one, with one form built before the other is saved."""
        for index, step in enumerate(SETUP_STEP_SLUGS):
            other = SETUP_STEP_SLUGS[(index + 1) % len(SETUP_STEP_SLUGS)]
            with self.subTest(step=step, other=other):
                before = self.fill()
                self.assert_saved(self.post(other))
                alone = {path: _value_at(stored(), path) for path in differences(before, stored()) if declared(other, path)}
                self.fill()
                self.assert_saved(self.meet(step, {}, lambda: self.assert_saved(self.post(other))))
                both = stored()
                for path, value in alone.items():
                    if not declared(step, path):
                        self.assertEqual(_value_at(both, path), value, path)

    def test_the_form_is_not_built_again_for_another_step(self):
        self.fill()
        form = self.form('search', {'titlebar_global_search_mode': 'icon'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assert_saved(self.post('sidebar'))
        with patch.object(type(form), '__init__', side_effect=AssertionError('built again')):
            form.save()
        self.assertEqual(stored()['search_config']['display_mode'], 'icon')
        self.assertIs(stored()['sidebar_config']['enabled'], False)

    def test_a_secret_removed_meanwhile_does_not_come_back(self):
        self.fill()

        def remove():
            self.assertEqual(self.client.post(reverse('signin_secret_remove', args=['google']), **AJAX).status_code, 200)

        self.assert_saved(self.meet('security', {}, remove))
        signin = stored()['extra_config']['signin']
        self.assertEqual((signin['google']['encrypted_client_secret'], signin['apple']['encrypted_private_key']), ('', 'sealed'))

    def test_a_rule_reads_the_row_as_it_is_now(self):
        """Mail stopped working after the form was checked: the step is refused on the page, not with an error page."""
        self.fill()
        row = SystemSettings.objects.get()
        row.registration_config['public_registration_enabled'] = False
        row.save()

        def break_mail():
            row = SystemSettings.objects.get()
            row.email_config = {**row.email_config, 'host': ''}
            row.save()

        with patch('dlux.utils.email_features_unlocked', return_value=True):
            answer = self.meet('security', {'public_registration_enabled': 'on'}, break_mail)
        self.assertEqual(answer.status_code, 200)
        self.assertIs(answer.json()['success'], False)
        self.assertIn('working email', answer.json()['html'])
        self.assertIs(stored()['registration_config']['public_registration_enabled'], False)
        self.assertEqual(stored()['registration_config']['terms_url'], 'https://example.com/terms')

    def test_the_single_purpose_writers_use_the_row_and_not_a_cached_copy(self):
        from dlux.views.options import _record_email_verification

        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        uploads = override_settings(MEDIA_ROOT=media.name)
        uploads.enable()
        self.addCleanup(uploads.disable)
        asset, _ = create_managed_asset(font_upload(), kind='font')

        def font():
            register_managed_font(asset, slug='one_more', family='One More')
            self.assertIn('one_more', stored()['typography_config']['allowed_fonts'])

        def bring():
            with TemporaryDirectory() as folder:
                file = Path(folder) / 'settings.json'
                file.write_text(json.dumps({'home_url': '/brought/'}), encoding='utf-8')
                call_command('dlux_settings', 'import', input_path=str(file), stdout=StringIO())

        for name, write in {
            'landing page': lambda: set_group_home_url('Clerks', '/other/'),
            'font': font,
            'secret': lambda: self.client.post(reverse('signin_secret_remove', args=['google']), **AJAX),
            'mail test': lambda: _record_email_verification(True),
            'command': bring,
            'configure': lambda: call_command('dlux_settings', 'configure', stdout=StringIO()),
        }.items():
            with self.subTest(name):
                self.fill()
                stale = SystemSettings.load()
                newer = SystemSettings.objects.get()
                newer.auth_config = {**newer.auth_config, 'strong_password_min_length': 30}
                newer.extra_config = {**newer.extra_config, 'app': {'project.two': {'limit': 1}}}
                newer.save()
                with patch.object(SystemSettings, 'load', return_value=stale):
                    write()
                self.assertEqual(stored()['auth_config']['strong_password_min_length'], 30)
                self.assertEqual(stored()['extra_config']['app'], {'project.two': {'limit': 1}})

    def test_a_mail_test_counts_for_the_connection_it_went_over(self):
        from dlux.views.options import _record_email_verification

        self.fill()
        tested = normalize_email_config(stored()['email_config'])
        row = SystemSettings.objects.get()
        row.email_config = {**row.email_config, 'host': 'other.example.com'}
        row.save()
        self.assertFalse(_record_email_verification(True, tested))
        self.assertIs(stored()['email_config']['verified'], False)
        self.assertTrue(_record_email_verification(True, stored()['email_config']))
        self.assertTrue(_record_email_verification(False, tested))
        self.assertIs(stored()['email_config']['verified'], True)

    def test_the_test_page_notes_nothing_for_a_connection_changed_meanwhile(self):
        """The host is changed by somebody else while the message is on its way."""
        def send(*args, **kwargs):
            if meanwhile:
                row = SystemSettings.objects.get()
                row.email_config = {**row.email_config, 'host': meanwhile}
                row.save()
            return 1

        for meanwhile, verified in (('', True), ('other.example.com', False)):
            with self.subTest(meanwhile=meanwhile), patch('dlux.views.options.send_dlux_mail', side_effect=send) as sent:
                self.fill()
                answer = self.client.post(reverse('email_send_test'), {'recipient': 'someone@example.com'}, **AJAX)
                self.assertEqual((answer.status_code, answer.json()['ok'], sent.call_count), (200, True, 1))
                self.assertIs(stored()['email_config']['verified'], verified)


class RuleTests(SettingsSaveBase):
    def row(self, **columns):
        return SimpleNamespace(**{
            'default_language': 'en', 'language_config': {'languages': {'en': {}, 'ar': {}}}, 'default_theme': 'light',
            'theme_config': {'allowed_themes': ['light']}, 'typography_config': {}, 'registration_config': {},
            'auth_config': {}, 'email_config': {}, 'notification_config': {}, **columns,
        })

    def ask(self, row, *steps, mail=True, **context):
        outcome = run_rules(row, RuleContext(steps=frozenset(steps), mail_ready=lambda config: mail, **context))
        return outcome.changes, [(refusal.field, refusal.message_key) for refusal in outcome.refusals]

    def test_each_rule_runs_for_the_steps_it_names(self):
        broken = self.row(
            default_language='fr', default_theme='dark', auth_config={'email_2fa': True},
            typography_config={'allowed_fonts': ['one'], 'default_fonts': {'en': 'two', 'ar': 'one'}},
            registration_config={'registration_require_consent': True, 'public_registration_enabled': True},
            notification_config={'email': {'enabled': True, 'default': True}})
        off = {('notification_config', 'email', 'enabled'): False, ('notification_config', 'email', 'default'): False}
        consent = ('registration_require_consent', 'error_consent_needs_policy')
        needs = 'email_required_for_features'
        expected = {
            'languages': ({('default_language',): 'en'}, []),
            'appearance': ({('typography_config', 'default_fonts'): {'en': 'one', 'ar': 'one'}},
                           [('default_theme', 'error_default_theme_not_allowed')]),
            'security': ({}, [consent, ('public_registration_enabled', needs), ('email_2fa', needs)]),
            'email': (off, [('email_config_enabled', needs)]),
            'notifications': (off, []),
        }
        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                self.assertEqual(self.ask(broken, step, mail=False), expected.get(step, ({}, [])))

    def test_nothing_is_said_about_a_row_that_is_in_order(self):
        fine = self.row(
            auth_config={'email_2fa': True}, notification_config={'email': {'enabled': True}},
            registration_config={'registration_require_consent': True, 'terms_text': {'en': 'x'}})
        self.assertEqual(self.ask(fine, *SETUP_STEP_SLUGS), ({}, []))
        self.assertEqual(self.ask(self.row(), *SETUP_STEP_SLUGS, mail=False), ({}, []))

    def test_what_a_context_excuses(self):
        consent = self.row(registration_config={'registration_require_consent': True})
        self.assertEqual(self.ask(consent, 'security', locked=frozenset({'registration_require_consent'})), ({}, []))
        mail = self.row(notification_config={'email': {'enabled': True}})
        self.assertEqual(self.ask(mail, 'email', mail=False, from_file=frozenset({'notification_config'})), ({}, []))

    def test_a_rule_that_changes_more_than_it_says_is_stopped(self):
        rule = settings_rules.SettingsRule(
            'greedy', frozenset({'layout'}), lambda row, context, outcome: outcome.changes.update({('home_url',): '/x/'}))
        with patch.object(settings_rules, 'RULES', (*RULES, rule)), self.assertRaisesMessage(ValueError, 'greedy'):
            self.ask(self.row(), 'layout')

    def test_the_texts_exist_in_both_languages(self):
        from dlux.translations.strings.ar import STRINGS as arabic
        from dlux.translations.strings.en import STRINGS as english

        for key in ('error_default_theme_not_allowed', 'error_consent_needs_policy', 'email_required_in_setup',
                    'email_required_for_features', 'settings_not_saved', 'settings_not_saved_more'):
            self.assertTrue(english[key] and arabic[key])
            self.assertNotEqual(english[key], arabic[key])

    def without_mail(self):
        self.fill()
        row = SystemSettings.objects.get()
        row.registration_config['public_registration_enabled'] = True
        row.email_config = {**row.email_config, 'host': '', 'default_from_email': ''}
        row.save()
        cache.clear()

    def test_incomplete_mail_stops_only_the_step_that_would_leave_it_so(self):
        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                self.without_mail()
                data = {'public_registration_enabled': 'on'} if step == 'security' else {}
                answer = self.post(step, data).json()
                self.assertIs(answer['success'], step != 'email')
                if not answer['success']:
                    self.assertIn('working email', answer['html'])
                    beside_save = answer['html'].split('data-dlux-save-refusal', 1)[1]
                    self.assertIn('working email', beside_save.split("type='submit'", 1)[0])

    def test_what_needs_mail_can_stay_on_or_be_turned_off_without_it_but_not_turned_on(self):
        sign_up = lambda: (stored()['registration_config']['public_registration_enabled'], stored()['auth_config']['email_2fa'])
        on = {'public_registration_enabled': 'on', 'email_2fa': 'on'}
        self.without_mail()
        html = self.client.get(reverse('modal_manager', args=['dlux', 'SystemSettings', 1]) + f"?step={SETUP_STEP_INDEX['security']}").json()['html']
        for name in on:
            control = re.search(rf"<input[^>]*name='{name}'[^>]*>", html)[0]
            self.assertIn('checked', control)
            self.assertNotIn('disabled', control)
        self.assert_saved(self.post('security', {**on, 'strong_password_min_length': '20'}))
        self.assertEqual((sign_up(), stored()['auth_config']['strong_password_min_length']), ((True, True), 20))
        self.assert_saved(self.post('security'))
        self.assertEqual(sign_up(), (False, False))
        # Locked now, so the page sends nothing and a request that does is not listened to.
        self.assert_saved(self.post('security', on))
        self.assertEqual(sign_up(), (False, False))
        with patch('dlux.utils.email_features_unlocked', return_value=True):
            answer = self.post('security', on).json()
        self.assertIs(answer['success'], False)
        self.assertIn('working email', answer['html'])
        self.assertEqual(sign_up(), (False, False))

    def test_mail_for_notifications_can_stay_on_or_be_turned_off_without_mail_but_not_turned_on(self):
        mail = lambda: (stored()['notification_config']['email']['enabled'], stored()['notification_config']['email']['default'])
        on = {'notification_email_enabled': 'on', 'notification_email_default': 'on'}
        self.without_mail()
        self.assertEqual(mail(), (True, True))
        self.assert_saved(self.post('notifications', {**on, 'notification_flash_max_visible': '9'}))
        self.assertEqual((mail(), stored()['notification_config']['flash']['max_visible']), ((True, True), 9))
        self.assert_saved(self.post('notifications', {'notification_email_enabled': 'on'}))
        self.assertEqual(mail(), (True, False))
        self.assert_saved(self.post('notifications', on))
        self.assertEqual(mail(), (True, False))
        self.assert_saved(self.post('notifications'))
        self.assertEqual(mail(), (False, False))

    def test_the_email_step_can_put_mail_in_order(self):
        self.without_mail()
        self.assert_saved(self.post('email', {
            'email_config_enabled': 'on', 'email_config_transport': 'direct', 'email_config_secret_storage': 'encrypted_db',
            'email_config_host': 'smtp.example.com', 'email_config_port': '587', 'email_config_use_tls': 'on',
            'email_config_username': 'u', 'email_config_default_from_email': 'site@example.com'}))
        self.assertIs(stored()['registration_config']['public_registration_enabled'], True)
        self.assert_saved(self.post('security'))

    def test_mail_that_stops_working_clears_the_mail_switches_from_two_steps(self):
        for step in SETUP_STEP_SLUGS:
            with self.subTest(step):
                self.fill()
                row = SystemSettings.objects.get()
                row.registration_config['public_registration_enabled'] = False
                row.auth_config['email_2fa'] = False
                row.email_config = {**row.email_config, 'host': ''}
                row.notification_config['email'].update(enabled=True, default=True)
                row.save()
                self.assert_saved(self.post(step))
                mail = stored()['notification_config']['email']
                cleared = step in ('email', 'notifications')
                self.assertEqual((mail['enabled'], mail['default']), (not cleared, not cleared))
                self.assertIn(UNKNOWN, mail)


class WhoAndPasswordTests(SettingsSaveBase):
    def test_only_a_superuser_saves_from_a_page(self):
        before = self.fill()
        staff = get_user_model().objects.create_user('staff', password=PASSWORD, is_staff=True)
        for person in (staff, AnonymousUser()):
            with self.subTest(person), self.assertRaises(PermissionDenied):
                form = self.form('search')
                form.request.user = person
                form.is_valid()
                form.save()
        self.assertEqual(before, stored())

    def test_a_page_cannot_forget_the_password_question(self):
        with self.assertRaises(TypeError):
            save_settings(lambda row: row, person=self.admin)

    def test_a_refused_password_leaves_nothing_behind(self):
        """The change went through no form, so only the shared save can ask."""
        from dlux.forms.settings_password import PasswordQuestion

        before = self.fill()

        def change(row):
            SystemSettingsSnapshot.objects.create()
            row.email_config = {**row.email_config, 'host': 'elsewhere.example.com'}

        request = RequestFactory().post('/', {'current_password': 'nope'})
        request.user, request.session = self.admin, {}
        with self.assertRaises(SettingsRefused) as refused:
            save_settings(change, person=self.admin, password=PasswordQuestion(request))
        self.assertEqual(refused.exception.password, 'current_password_incorrect')
        self.assertEqual((stored(), SystemSettingsSnapshot.objects.count()), (before, 0))
        request = RequestFactory().post('/', {'current_password': PASSWORD})
        request.user, request.session = self.admin, {}
        save_settings(change, person=self.admin, password=PasswordQuestion(request))
        self.assertEqual((stored()['email_config']['host'], SystemSettingsSnapshot.objects.count()), ('elsewhere.example.com', 1))


class WholeRowTests(SettingsSaveBase):
    def test_the_first_setup_checks_everything_and_saves_everything(self):
        self.fill()
        SystemSettings.objects.update(is_configured=False, registration_config={'public_registration_enabled': True})
        SystemSettings.clear_cache()
        session = self.client.session
        session['dlux_initial_setup_language'] = 'en'
        session.save()
        common = {'default_language': 'en', 'default_theme': 'dark', 'allowed_themes': ['light'], 'allowed_fonts': ['cairo'],
                  'default_table_density': 'balanced'}
        response = self.client.post(reverse('system_setup'), {
            **common, 'public_registration_enabled': 'on', 'registration_require_consent': 'on',
            'email_config_transport': 'direct', 'email_config_secret_storage': 'encrypted_db'})
        errors = response.context['form'].errors
        self.assertLessEqual({'default_theme', 'public_registration_enabled', 'registration_require_consent'}, set(errors))
        self.assertIs(stored()['is_configured'], False)
        response = self.client.post(reverse('system_setup'), {
            **common, 'default_theme': 'light', 'system_names': '{"en": "Set up"}', 'home_url': '/begin/'})
        self.assertEqual(response.status_code, 302, response.content[:300])
        row = stored()
        self.assertEqual((row['is_configured'], row['system_names'], row['home_url'], row['homepage_config']['default_url']),
                         (True, {'en': 'Set up'}, '/begin/', '/begin/'))
        self.assertEqual(row['extra_config']['app']['project.one'], {'limit': 41})
        self.assertEqual(row['extra_config']['group_home_urls'], {'Clerks': '/desk/'})
        self.assertIn(UNKNOWN, row['sidebar_config'])

    def test_a_reviewed_import_and_its_undo(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        before = self.fill()
        file = SimpleUploadedFile('settings.json', json.dumps({
            'home_url': '/brought/', 'titlebar_config': {'height': 'roomy'}}).encode(), content_type='application/json')
        self.client.post(reverse('system_settings_import_preview'), {'config_file': file})
        response = self.client.post(reverse('system_settings_import_apply'), {'apply': ['home_url', 'titlebar_config:height']})
        self.assertEqual(response.status_code, 200, response.content)
        row = stored()
        self.assertEqual((row['home_url'], row['homepage_config']['default_url'], row['titlebar_config']['height']),
                         ('/brought/', '/brought/', 'roomy'))
        self.assertEqual(set(unknown_paths(row)), set(unknown_paths(before)))
        self.assertEqual(self.client.post(reverse('system_settings_import_revert')).status_code, 200)
        self.assertEqual(set(differences(before, stored())) - {'cache_revision'}, set())

    def test_nothing_ticked_stores_nothing(self):
        before = self.fill()
        self.client.session['dlux_settings_import_pending'] = {}
        response = self.client.post(reverse('system_settings_import_apply'), {'apply': []})
        self.assertEqual(response.status_code, 400)
        self.assertEqual((stored(), SystemSettingsSnapshot.objects.count()), (before, 0))

    def test_reset_starts_over(self):
        self.fill()
        call_command('dlux_settings', 'reset', yes=True, stdout=StringIO())
        row = stored()
        self.assertIs(row['is_configured'], False)
        self.assertEqual(set(unknown_paths(row)), set())
        self.assertEqual(get_group_home_urls(), {})


def _leaf_paths(value, path=''):
    if isinstance(value, dict) and value:
        for key, inner in value.items():
            yield from _leaf_paths(inner, f'{path}.{key}' if path else key)
    else:
        yield path


def _value_at(value, path):
    for key in path.split('.') if path else ():
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


# What a mail connection that was never tested holds, and what belongs to another choice.
SAME_AS_DEFAULT = {
    # Accepted without effect, and always stored as off.
    'homepage_config': {'public.show_sidebar'},
    'public_root_config': {'show_sidebar_on_public'},
    'email_config': {'transport', 'provider_preset', 'use_tls', 'use_ssl', 'verified', 'verified_at', 'verified_fingerprint',
                     'verified_environment', 'switched_off'},
    'sidebar_config': {'home_url_name'},
    'search_config': {'enabled'},
    'titlebar_config': {'hide_on_public_unauthenticated_index'},
    'log_config': {'audit.enabled', 'audit.immutable'},
    'navbar_config': {'root.url_name'},
}
