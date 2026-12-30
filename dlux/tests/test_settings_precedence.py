"""Which layer wins: framework defaults, then the project's DLUX_CONFIG, then the stored row."""

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from dlux.middleware import memo_holder, worked_out_once
from dlux.models import SystemSettings
from dlux.system.registry import db_group_applies, iter_setting_groups
from dlux.translations import get_strings
from dlux.utils import config
from dlux.utils.config import clear_system_config_cache, get_system_config

# Runtime key, storage field, the project's value and a different stored value.
CASES = (
    ('sidebar', 'sidebar_config', {'density': 'dense'}, {'density': 'roomy'}, 'density'),
    ('navbar', 'navbar_config', {'default_mode': 'history'}, {'default_mode': 'hierarchy', 'allow_user_mode_override': False}, 'default_mode'),
    ('login', 'login_config', {'style': 'centered'}, {'style': 'split', 'hero_message': 'x'}, 'style'),
    ('titlebar', 'titlebar_config', {'title_align': 'center'}, {'title_align': 'start', 'title_size': 'lg'}, 'title_align'),
    ('email_config', 'email_config', {'host': 'smtp.project.test'}, {'host': 'smtp.stored.test'}, 'host'),
)


class SettingsPrecedenceTests(TestCase):
    def tearDown(self):
        clear_system_config_cache()
        cache.clear()

    def stored(self, *, configured, **groups):
        obj = SystemSettings.load()
        obj.is_configured = configured
        for storage, value in groups.items():
            group = next(g for g in iter_setting_groups() if g.storage_field == storage)
            setattr(obj, storage, group.normalizer({**group.default_factory(), **value}))
        obj.save()
        clear_system_config_cache()
        cache.clear()

    def resolved(self, project):
        with override_settings(DLUX_CONFIG=project):
            clear_system_config_cache()
            return get_system_config()

    def test_every_group_declares_a_known_policy(self):
        for group in iter_setting_groups():
            db_group_applies(group.storage_field, group.default_factory() or {'x': 1}, configured=False)

    def test_a_default_valued_row_never_masks_the_project_before_setup(self):
        self.stored(configured=False, **{storage: {} for _key, storage, *_rest in CASES})
        for runtime_key, _storage, project, _stored, leaf in CASES:
            with self.subTest(group=runtime_key):
                self.assertEqual(self.resolved({runtime_key: project})[runtime_key][leaf], project[leaf])

    def test_a_changed_row_wins_before_setup(self):
        for runtime_key, storage, project, stored, leaf in CASES:
            with self.subTest(group=runtime_key):
                self.stored(configured=False, **{storage: stored})
                self.assertEqual(self.resolved({runtime_key: project})[runtime_key][leaf], stored[leaf])

    def test_the_row_wins_once_configured_even_at_its_defaults(self):
        self.stored(configured=True, **{storage: {} for _key, storage, *_rest in CASES})
        for runtime_key, storage, project, _stored, leaf in CASES:
            with self.subTest(group=runtime_key):
                group = next(g for g in iter_setting_groups() if g.storage_field == storage)
                default = group.normalizer(group.default_factory())[leaf]
                self.assertEqual(self.resolved({runtime_key: project})[runtime_key][leaf], default)

    def test_a_group_never_saved_leaves_the_project_in_charge(self):
        self.stored(configured=True)
        self.assertEqual(SystemSettings.load().sidebar_config, {})
        self.assertEqual(self.resolved({'sidebar': {'density': 'dense'}})['sidebar']['density'], 'dense')

    def test_stored_extra_features_merge_with_the_project_per_feature_and_namespace(self):
        obj = SystemSettings.load()
        obj.is_configured = True
        obj.extra_config = {'entry_clipboard': {'enabled': True}, 'app': {'project.stored': {'n': 1}}}
        obj.save()
        project = {'extra': {
            'weather': {'enabled': True},
            'entry_clipboard': {'enabled': False},
            'app': {'project.baseline': {'n': 0}, 'project.stored': {'n': 0}},
        }}
        extra = self.resolved(project)['extra_config']
        self.assertTrue(extra['weather']['enabled'])
        self.assertTrue(extra['entry_clipboard']['enabled'])
        self.assertEqual(extra['app']['project.baseline'], {'n': 0})
        self.assertEqual(extra['app']['project.stored'], {'n': 1})


class WorkedOutOnceTests(TestCase):
    """Outside a request a piece of work may keep the merged configuration, as a request does."""

    def tearDown(self):
        cache.clear()

    def test_it_is_built_once_and_forgotten_afterwards(self):
        with mock.patch('dlux.utils.config._build_system_config', wraps=config._build_system_config) as build:
            with worked_out_once():
                first = get_system_config()
                with worked_out_once():
                    self.assertIs(get_system_config(), first)
                self.assertIs(get_system_config(), first)
                self.assertEqual(get_strings()['save'], get_strings()['save'])
            self.assertEqual(build.call_count, 1)
            self.assertIsNot(get_system_config(), first)
            self.assertIsNone(memo_holder())

    def test_a_saved_row_is_seen_at_once(self):
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        with worked_out_once():
            get_system_config()
            row.home_url = '/elsewhere/'
            row.homepage_config = {**(row.homepage_config or {}), 'home_url': '/elsewhere/'}
            row.save()
            self.assertEqual(get_system_config()['home_url'], '/elsewhere/')

    def test_the_settings_form_builds_it_a_few_times_at_most(self):
        from dlux.forms import SystemSettingsForm

        row = SystemSettings.load()
        with mock.patch('dlux.utils.config._build_system_config', wraps=config._build_system_config) as build:
            SystemSettingsForm(instance=row)
        self.assertLessEqual(build.call_count, 3)

    def test_the_fields_of_a_step_are_found_by_their_tags(self):
        from dlux.tests.settings_markup import NamedControls

        markup = '''<div data-x='<b name="no">'>name="no"<INPUT type="hidden" name="a" value="1 > 0">
            <select data-json='{"k": "a > b"}' name='b'><option value="c" name="no"></select>
            <textarea class="x"
                name="c">&lt;input name="no"&gt;</textarea><input value="unnamed"><inputs name="no"></div>'''
        self.assertEqual(NamedControls(markup).names, {'a', 'b', 'c'})


class SettingsFormWorkTests(TestCase):
    """What opening and saving a settings window must not work out for nothing."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache

        cache.clear()
        self.addCleanup(cache.clear)
        self.root = get_user_model().objects.create_superuser('root-work', 'root-work@example.com', 'pw-12345-x')
        row = SystemSettings.load()
        row.is_configured = True
        row.save()

    def _form(self, step):
        from django.test import RequestFactory

        from dlux.forms import SystemSettingsForm

        request = RequestFactory().get(f'/?step={step}')
        request.user = self.root
        request.session = {}
        return SystemSettingsForm(instance=SystemSettings.load(), request=request)

    def test_the_translation_table_is_worked_out_for_its_own_step_only(self):
        from unittest.mock import patch

        from crispy_forms.utils import render_crispy_form

        from dlux.forms.settings_steps import languages
        from dlux.system.constants import SETUP_STEP_LANGUAGES, SETUP_STEP_TABLES

        build = languages.build_translation_matrix_groups
        with patch.object(languages, 'build_translation_matrix_groups', side_effect=build) as called:
            render_crispy_form(self._form(SETUP_STEP_TABLES))
            form = self._form(SETUP_STEP_LANGUAGES)
            called.assert_not_called()
            self.assertIn('id="dlux-translation-table-data"', render_crispy_form(form))
            called.assert_called_once()

    def test_a_settings_save_keeps_the_list_of_routes(self):
        from unittest.mock import patch

        from dlux.context_processors import clear_sidebar_cache
        from dlux.discovery import discover_routes, routes

        discover_routes()
        with patch.object(routes, '_discover_routes_uncached', side_effect=routes._discover_routes_uncached) as walked:
            row = SystemSettings.load()
            row.home_url = '/elsewhere/'
            row.save()
            discover_routes()
            walked.assert_not_called()
            # What a route is called comes from the settings: that does make a new list.
            row.language_config = {**row.language_config, 'translations_override': {'en': {'manage_users': 'People here'}}}
            row.save()
            labels = {entry['url_name']: entry['label'] for entry in discover_routes(lang_code='en')}
            self.assertEqual(labels['manage_users'], 'People here')
            walked.assert_called_once()
            clear_sidebar_cache()
            discover_routes(lang_code='en')
            self.assertEqual(walked.call_count, 2)
