from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.test import SimpleTestCase, TestCase

from dlux.forms import SystemSettingsForm
from dlux.models import SystemSettings
from dlux.system.normalizers import normalize_language_catalog
from dlux.tests.settings_markup import markup_by_step
from dlux.translations import discover_translation_languages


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
