"""DjangoLux's own texts split into parts for the translation table."""

from collections import Counter
from unittest.mock import patch

from django.test import TestCase

from dlux.translations import DLUX_STRINGS, build_translation_matrix_groups, get_strings
from dlux.translations.parts import GENERAL, PARTS, name_of, part_of

GENERAL_LIMIT = 70
PART_LIMIT = 250

KEYS = sorted({key for table in DLUX_STRINGS.values() for key in table})


class PartsOfTheTranslationTableTests(TestCase):
    def setUp(self):
        self.sizes = Counter(part_of(key) for key in KEYS)

    def test_general_stays_small(self):
        texts = [key for key in KEYS if part_of(key) == GENERAL]
        self.assertLessEqual(
            len(texts), GENERAL_LIMIT,
            f'Give the texts of a new component a name in dlux/translations/parts.py: {texts}',
        )

    def test_no_part_is_empty_or_a_dump(self):
        self.assertEqual({part: self.sizes[part] for part, _names in PARTS if not self.sizes[part]}, {})
        self.assertEqual({part: size for part, size in self.sizes.items() if size > PART_LIMIT}, {})
        self.assertEqual(set(self.sizes), {part for part, _names in PARTS})

    def test_every_name_belongs_to_one_part_and_is_used(self):
        names = Counter(name for _part, part_names in PARTS for name in part_names)
        self.assertEqual([name for name, count in names.items() if count > 1], [])
        self.assertEqual(set(names) - {name_of(key) for key in KEYS}, set())

    def test_a_new_text_follows_its_component(self):
        for key, part in {
            'sidebar_new_thing': 'sidebar',
            'form_sys_sidebar_new_thing': 'sidebar',
            'help_sys_new_thing': GENERAL,
            'system_settings_new_thing': GENERAL,
            'form_sys_import_config': 'settings',
            'system_settings_ribbon_more': 'ribbon',
            'form_sys_email_new_thing': 'email',
            'form_email': 'users',
            'help_is_staff': 'users',
            'form_weather_city': 'weather',
            'help_ocr_language': 'documents',
            'label_scan_new_thing': 'documents',
            'form_new_thing': GENERAL,
            'help_new_thing': GENERAL,
            'label_new_thing': GENERAL,
            'label_keyword': GENERAL,
            'label_previous_value': 'activity',
            'form_new_password': 'security',
            'err_registration_new_thing': 'registration',
            'action_login_new_thing': 'activity',
            'sidebars': GENERAL,
            'btn_new_thing': GENERAL,
        }.items():
            with self.subTest(key=key):
                self.assertEqual(part_of(key), part)

    def test_every_part_has_a_name_of_its_own_in_every_language(self):
        for lang, table in DLUX_STRINGS.items():
            with self.subTest(lang=lang):
                names = [table.get(f'translation_part_{part}') for part, _names in PARTS]
                self.assertTrue(all(names), names)
                self.assertEqual(len(set(names)), len(PARTS))
        stale = {key for key in KEYS if key.startswith('translation_part_')}
        self.assertEqual(stale, {f'translation_part_{part}' for part, _names in PARTS})

    def test_groups_hold_every_text_once_in_the_order_of_the_parts(self):
        groups = [group for group in build_translation_matrix_groups({'en': {}, 'ar': {}}) if group['type'] == 'core']
        self.assertEqual([group['id'] for group in groups], [f'dlux-{part}' for part, _names in PARTS])
        self.assertEqual(sorted(row['key'] for group in groups for row in group['rows']), KEYS)
        self.assertEqual([group['label'] for group in groups],
                         [get_strings()[f'translation_part_{part}'] for part, _names in PARTS])

    def test_parts_are_named_in_the_viewers_language(self):
        with patch('dlux.translations.runtime.get_current_language_code', return_value='ar'):
            groups = build_translation_matrix_groups({'en': {}})
        self.assertIn(DLUX_STRINGS['ar']['translation_part_sidebar'], [group['label'] for group in groups])

    def test_the_projects_own_texts_come_first(self):
        layers = [
            {'id': 'dlux', 'label': 'Dlux', 'type': 'core', 'translations': DLUX_STRINGS},
            {'id': 'billing', 'label': 'Billing', 'type': 'app', 'translations': {'en': {'billing_invoice': 'Invoice'}}},
        ]
        with patch('dlux.translations.runtime._discover_translation_source_layers', return_value=layers), \
                self.settings(DLUX_CONFIG={'translations': {'en': {'sidebar_of_the_project': 'Mine'}}}):
            groups = build_translation_matrix_groups({'en': {}}, {'en': {'ribbon_only_here': 'Stored'}})
        self.assertEqual([group['id'] for group in groups[:4]],
                         ['billing', 'project', 'runtime', f'dlux-{PARTS[0][0]}'])
