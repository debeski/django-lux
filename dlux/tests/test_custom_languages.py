from dlux.tests.harness import setup_test_environment

setup_test_environment()

from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from dlux.forms import SystemSettingsForm
from dlux.models import SystemSettings
from dlux.system.constants import SETUP_STEP_SLUGS
from dlux.system.normalizers import normalize_language_catalog
from dlux.tests.settings_markup import markup_by_step
from dlux.translations import discover_translation_languages, get_strings, runtime


CUSTOM_CATALOG = {
    'sw': {'name': 'Kiswahili', 'dir': 'ltr', 'flag': '🇰🇪'},
    'ckb': {'name': 'Soranî', 'dir': 'rtl', 'flag': '🏴'},
}


class CustomLanguageRegistryTests(SimpleTestCase):
    def test_custom_language_joins_the_default_catalog(self):
        catalog = normalize_language_catalog(CUSTOM_CATALOG)

        self.assertIn('en', catalog)
        self.assertIn('ar', catalog)
        self.assertEqual(catalog['sw'], {'name': 'Kiswahili', 'dir': 'ltr', 'flag': '🇰🇪'})
        self.assertEqual(catalog['ckb']['dir'], 'rtl')

    def test_string_shorthand_and_direction_inference(self):
        catalog = normalize_language_catalog({'sw': 'Kiswahili', 'fa': 'فارسی'})

        self.assertEqual(catalog['sw'], {'name': 'Kiswahili', 'dir': 'ltr', 'flag': ''})
        self.assertEqual(catalog['fa']['dir'], 'rtl')

    def test_bogus_language_codes_are_dropped(self):
        catalog = normalize_language_catalog({
            'x': {'name': 'Too short'},
            '123': {'name': 'Numeric'},
            '': {'name': 'Empty'},
            'sw': {'name': 'Kiswahili'},
        })

        self.assertNotIn('x', catalog)
        self.assertNotIn('123', catalog)
        self.assertNotIn('', catalog)
        self.assertIn('sw', catalog)

    def test_translation_only_language_is_discoverable(self):
        discovered = discover_translation_languages({'sw': {'greeting': 'Habari'}})

        self.assertIn('sw', discovered)
        self.assertNotIn('sw', normalize_language_catalog())


class CustomLanguageFormTests(TestCase):
    def _steps(self, **stored):
        row = SystemSettings.load()
        for name, value in stored.items():
            setattr(row, name, value)
        row.save()
        return markup_by_step(SystemSettingsForm(mode='setup', instance=row))

    def test_custom_language_flows_into_the_settings_editors(self):
        steps = self._steps(languages=CUSTOM_CATALOG, system_names={'sw': 'Mfumo'})

        self.assertIn('data-language-code="sw"', steps['languages'])
        self.assertIn('Kiswahili', steps['languages'])
        self.assertIn('data-language-code="ckb"', steps['languages'])
        self.assertIn('{"code": "sw"', steps['languages'])
        self.assertIn('data-language-code="sw"', steps['branding'])
        self.assertIn('value="Mfumo"', steps['branding'])
        self.assertIn('id="id_login_hero_message_sw"', steps['login_page'])

    def test_translation_only_language_is_surfaced_as_a_suggestion(self):
        steps = self._steps(translations_override={'sw': {'greeting': 'Habari'}})

        self.assertIn('data-language-suggestion="sw"', steps['languages'])

    def test_custom_language_survives_clean(self):
        form = SystemSettingsForm(mode='setup')
        form.cleaned_data = {'languages': CUSTOM_CATALOG}

        cleaned = form.clean_languages()

        self.assertEqual(cleaned['sw']['name'], 'Kiswahili')
        self.assertEqual(cleaned['ckb']['dir'], 'rtl')
        self.assertIn('en', cleaned)


class DefaultLanguageWithoutTextsTests(TestCase):
    """A default language that DjangoLux has no texts in: what it lacks is in English, on every page."""

    PAGES = (
        'account_overview', 'user_profile', 'initial_user_setup', 'link_device', 'options_view', 'manage_users', 'pending_registrations',
        'user_activity_log', 'reports_overview', 'reports_overview_xlsx', 'reports_print', 'system_backup_page', 'manage_sections',
        'manage_scopes', 'get_scope_form', 'manage_groups', 'get_group_form', 'modal_user', 'manage_assets', 'manage_assets_prune',
        'manage_links', 'client_app_add', 'control_panel', 'dlux_operations_panel', 'global_search', 'confirm_identity',
        'setup_totp', 'scanlink_releases_modal', 'system_settings_export', 'notifications_list', 'user_table_columns',
    )
    PUBLIC_PAGES = ('login', 'register', 'password_reset', 'password_reset_done', 'email_code_start', 'session_ended')

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        # A request leaves its language switched on, here French, for the tests that follow.
        self.addCleanup(translation.deactivate)
        self.people = {
            'administrator': get_user_model().objects.create_superuser('root', 'root@example.com', 'pw'),
            'clerk': get_user_model().objects.create_user('clerk', password='pw'), 'visitor': None}

    def answers(self, default_language):
        row = SystemSettings.load()
        row.is_configured = True
        row.languages = normalize_language_catalog({'fr': 'Français'})
        row.default_language = default_language
        row.save()
        cache.clear()
        found = {}
        for person, user in self.people.items():
            self.client.logout()
            if user:
                self.client.force_login(user)
            addresses = [reverse(name) for name in (self.PAGES if user else self.PUBLIC_PAGES)]
            if person == 'administrator':
                addresses += [reverse('settings_step', args=[slug]) for slug in SETUP_STEP_SLUGS]
            for address in addresses:
                found[person, address] = self.client.get(address).status_code
        return found

    def test_every_page_opens(self):
        english = self.answers('en')
        self.assertGreater(list(english.values()).count(200), 50)
        self.assertEqual(self.answers('fr'), english)
        self.client.logout()
        self.assertIn(get_strings('en')['login_submit'], self.client.get(reverse('login')).content.decode())

    def tables(self, default_language, catalog, owned=frozenset({'shop_go', 'shop_keep'}), **overrides):
        config = {'default_language': default_language, 'translations': overrides}
        with mock.patch.object(runtime, '_discover_and_merge_translations', return_value=catalog), \
                mock.patch.object(runtime, '_dlux_owned_keys', return_value=owned or runtime._dlux_owned_keys()), \
                mock.patch.object(runtime, '_language_config', return_value=config):
            return {code: get_strings(code) for code in ('en', 'ar', 'fr')}

    def test_english_fills_only_what_the_default_language_lacks(self):
        english, arabic = {'shop_go': 'Cancel', 'shop_keep': 'Save'}, {'shop_go': 'إلغاء', 'shop_keep': 'حفظ'}
        french = {'shop_go': 'Annuler', 'shop_keep': 'Enregistrer'}

        none = self.tables('fr', {'en': english, 'ar': arabic}, fr={'shop_keep': 'Garder'})
        self.assertEqual(none['fr'], {'shop_go': 'Cancel', 'shop_keep': 'Garder'})
        self.assertEqual((none['en'], none['ar']), (english, arabic))
        part = self.tables('fr', {'en': english, 'ar': arabic, 'fr': {'shop_go': 'Annuler'}})
        self.assertEqual(part['fr'], {'shop_go': 'Annuler', 'shop_keep': 'Save'})
        whole = self.tables('fr', {'en': english, 'ar': arabic, 'fr': french})
        self.assertEqual((whole['fr'], whole['en'], whole['ar']), (french, english, arabic))
        # A default language comes before English for a language that lacks a text.
        self.assertEqual(self.tables('ar', {'en': english, 'ar': arabic, 'fr': {'shop_go': 'Annuler'}})['fr'],
                         {'shop_go': 'Annuler', 'shop_keep': 'حفظ'})

    def test_a_text_the_project_has_in_english_alone_stays_out_of_arabic(self):
        """Its Arabic is the wording in the project's code, which only a missing text brings up."""
        catalog = {'en': {'shop_go': 'Cancel', 'shop_lamp': 'Lamp'}, 'ar': {'shop_go': 'إلغاء'}}
        self.assertEqual(self.tables('ar', catalog)['ar'], {'shop_go': 'إلغاء'})
        self.assertEqual(self.tables('fr', catalog)['fr'], {'shop_go': 'Cancel', 'shop_lamp': 'Lamp'})

    def test_a_text_under_a_retired_name_is_not_replaced_by_english(self):
        english = {'shop_go': 'Cancel', 'shop_keep': 'Save'}
        retired = {'shop_old_go': 'shop_go', 'shop_old_keep': 'shop_keep'}
        catalog = {'en': english, 'ar': {'shop_old_keep': 'حفظ'}, 'fr': {'shop_old_go': 'Annuler'}}
        with mock.patch.object(runtime, '_STRING_ALIASES', retired):
            found = self.tables('fr', catalog)
            self.assertEqual(found['fr'], {**english, 'shop_old_go': 'Annuler', 'shop_old_keep': 'Save'})
            self.assertEqual(found['en'], {**english, 'shop_old_go': 'Cancel', 'shop_old_keep': 'Save'})
            self.assertEqual(found['ar'], {**english, 'shop_old_go': 'Annuler', 'shop_old_keep': 'حفظ'})
            # The current name decides again where somebody has given it a text.
            self.assertEqual(self.tables('fr', catalog, fr={'shop_go': 'Quitter'})['fr']['shop_old_go'], 'Quitter')
            given = {**catalog, 'fr': {'shop_old_go': 'Annuler', 'shop_go': 'Quitter'}}
            self.assertEqual(self.tables('fr', given)['fr']['shop_old_go'], 'Quitter')

    def test_the_bundled_languages_are_what_they_were(self):
        catalog = runtime._discover_and_merge_translations()
        for default in ('en', 'ar'):
            tables = self.tables(default, catalog, owned=None)
            other = 'ar' if default == 'en' else 'en'
            aliased = set(runtime._STRING_ALIASES)
            for code, expected in ((default, catalog[default]), (other, {**catalog[default], **catalog[other]})):
                self.assertEqual({k: v for k, v in tables[code].items() if k not in aliased},
                                 {k: v for k, v in expected.items() if k not in aliased})
