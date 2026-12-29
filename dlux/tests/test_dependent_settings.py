"""A step's master toggle dims and disables its dependent settings; it never
hides them and never resets them.

Disabled controls do not post, so every conversion from hide→disable needs a
matching server-side guard or switching a feature off would silently wipe the
configuration the admin is only parking.
"""
import json
import re
from pathlib import Path
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, TestCase

from dlux import ocr
from dlux.forms import SystemSettingsForm
from dlux.models import SystemSettings
from dlux.system.constants import (
    SETUP_STEP_BACKUPS, SETUP_STEP_EXTRAS, SETUP_STEP_HOMEPAGE, SETUP_STEP_LOGIN, SETUP_STEP_NAVBAR, SETUP_STEP_NOTIFICATIONS,
    SETUP_STEP_SECURITY, SETUP_STEP_SIDEBAR,
)

_SETUP_JS_DIR = Path(__file__).resolve().parents[1] / 'static' / 'dlux' / 'setup' / 'js'


def _setup_js_source():
    """Every script in the wizard's directory.

    The wizard's JS is split into modules — the dependent-field helpers this
    file asserts on now live in setup/js/dom.js. These assertions are about
    behaviour existing in the wizard, not which file holds it.
    """
    return '\n'.join(
        path.read_text(encoding='utf-8') for path in sorted(_SETUP_JS_DIR.glob('*.js'))
    )
# Loaded on every page (not with the on-demand settings stylesheet), because
# server-locked toggles in project forms use the same state.
_TOGGLE_CSS = Path(__file__).resolve().parents[1] / 'static' / 'dlux' / 'helpers' / 'toggle' / 'css' / 'main.css'

_BASE_DATA = {
    'system_names': '{"en": "System", "ar": "System"}',
    'home_url': '/dashboard/',
    'default_language': 'en',
    'default_theme': 'light',
    'allowed_themes': ['light'],
    'languages': '{}',
    'translations_override': '{}',
    'sidebar_config': '{"enabled":true,"entries":[]}',
}


class DependentSectionAssetTests(SimpleTestCase):
    @property
    def _js(self):
        return _setup_js_source()

    def test_one_helper_owns_the_disabled_state(self):
        js = self._js

        self.assertIn('function setDependentSectionEnabled(form, section, enabled, fieldNames, reason)', js)
        self.assertIn("section.classList.toggle('is-disabled', !enabled);", js)
        self.assertIn("section.setAttribute('aria-disabled', enabled ? 'false' : 'true');", js)

    def test_dependent_sections_are_never_hidden(self):
        js = self._js

        self.assertIn("section.removeAttribute('aria-hidden');", js)
        self.assertIn("section.classList.remove('d-none');", js)

    def test_every_step_master_toggle_uses_the_helper(self):
        js = self._js

        self.assertIn('DEPENDENT_FIELDS.navbar, dependentReason(enabledToggle))', js)
        self.assertIn('DEPENDENT_FIELDS.notifications, dependentReason(masterToggle))', js)
        self.assertIn('setDependentSectionEnabled(form, section, enabled, [], dependentReason(emailEnabledToggle))', js)
        self.assertIn('DEPENDENT_FIELDS.sidebar,', js)

    def test_no_step_master_toggle_still_hides_its_section(self):
        js = self._js

        for stale in (
            "dependentSection.classList.toggle('d-none', !enabledToggle.checked)",
            "dependentSection.classList.toggle('d-none', !masterToggle.checked)",
            "section.classList.toggle('d-none', !enabled)",
        ):
            with self.subTest(stale=stale):
                self.assertNotIn(stale, js)

    def test_field_lists_are_declared_once(self):
        js = self._js

        # The sidebar list previously existed twice and drifted between copies.
        self.assertEqual(js.count("'sidebar_collapse_mode',\n            'sidebar_toggle_icon',"), 1)
        self.assertEqual(js.count('const DEPENDENT_FIELDS = {'), 1)

    def test_disabled_section_reads_as_inert(self):
        css = _TOGGLE_CSS.read_text(encoding='utf-8')

        self.assertIn('.dlux-dependent-settings.is-disabled', css)
        self.assertIn('opacity: 0.58;', css)
        self.assertIn('.dlux-dependent-settings.is-disabled .dlux-navbar-builder', css)


class DependentSectionMarkupTests(TestCase):
    """The server renders the same state the JS maintains, so an off step shows
    its settings on first paint instead of hiding them until JS runs."""

    def _render(self, instance):
        form = SystemSettingsForm(instance=instance)
        return Template('{% load crispy_forms_tags %}{% crispy form %}').render(Context({'form': form}))

    def test_navbar_section_renders_disabled_not_hidden(self):
        html = self._render(SystemSettings(is_configured=True, navbar_config={'enabled': False}))

        self.assertIn('data-navbar-dependent', html)
        self.assertIn('dlux-navbar-dependent-settings is-disabled', html)
        self.assertNotIn('dlux-navbar-dependent-settings d-none', html)

    def test_navbar_section_renders_enabled_when_on(self):
        html = self._render(SystemSettings(is_configured=True, navbar_config={'enabled': True}))

        self.assertIn('data-navbar-dependent', html)
        self.assertNotIn('dlux-navbar-dependent-settings is-disabled', html)

    def test_notifications_section_renders_disabled_not_hidden(self):
        html = self._render(SystemSettings(is_configured=True, notification_config={'enabled': False}))

        self.assertIn('data-notifications-dependent', html)
        self.assertIn('dlux-notifications-dependent-settings is-disabled', html)
        self.assertNotIn('dlux-notifications-dependent-settings d-none', html)

    def test_email_section_renders_disabled_not_hidden(self):
        html = self._render(SystemSettings(is_configured=True, email_config={'switched_off': True}))

        self.assertIn('data-email-config-section', html)
        self.assertIn('dlux-email-config-section is-disabled', html)
        self.assertNotIn('dlux-email-config-section d-none', html)


    def test_what_needs_the_backup_schedule_renders_disabled_while_it_is_off(self):
        for on in (False, True):
            with self.subTest(on=on):
                html = self._render(SystemSettings(is_configured=True, backup_config={'scheduled_enabled': on}))
                greyed = re.findall(r'<div([^>]*data-settings-needs-switch="backup_scheduled_enabled"[^>]*)>', html)
                self.assertEqual(len(greyed), 2)
                for attributes in greyed:
                    self.assertEqual('is-disabled' in attributes, not on)
                    self.assertIn(f'aria-disabled="{"false" if on else "true"}"', attributes)


class DependentSettingsPreservedOnDisableTests(TestCase):
    """The point of the pattern: an off switch parks settings, never erases them."""

    def _save(self, step, data, instance, locked=()):
        request = RequestFactory().get(f'/sys/modals/dlux/systemsettings/1/?step={step}')
        data = {**_BASE_DATA, 'dlux_locked_fields': ','.join(locked), **data}
        form = SystemSettingsForm(data=data, instance=instance, request=request)
        self.assertTrue(form.is_valid(), form.errors)
        return form.save(commit=False)

    def test_turning_the_navbar_off_keeps_its_mode_and_hierarchy(self):
        instance = SystemSettings(
            is_configured=True,
            navbar_config={
                'enabled': True,
                'default_mode': 'history',
                'allow_user_mode_override': False,
                'root': {'mode': 'neutral', 'url_name': ''},
                'hierarchy': {'nodes': [{'kind': 'manual', 'id': 'ops', 'children': []}]},
            },
        )

        # The dependent controls are disabled, so they are absent from POST —
        # exactly what the browser sends once the master toggle is off.
        saved = self._save(SETUP_STEP_NAVBAR, {
            'navbar_config': (
                '{"enabled":false,"default_mode":"history","allow_user_mode_override":false,'
                '"root":{"mode":"neutral","url_name":""},'
                '"hierarchy":{"nodes":[{"kind":"manual","id":"ops","children":[]}]}}'
            ),
        }, instance)

        self.assertFalse(saved.navbar_config['enabled'])
        self.assertEqual(saved.navbar_config['default_mode'], 'history')
        self.assertFalse(saved.navbar_config['allow_user_mode_override'])
        self.assertEqual(len(saved.navbar_config['hierarchy']['nodes']), 1)

    def test_turning_notifications_off_keeps_the_whole_configuration(self):
        instance = SystemSettings(
            is_configured=True,
            notification_config={
                'enabled': True,
                'flash': {
                    'enabled': True,
                    'position': 'bottom_end',
                    'size': 'roomy',
                    'text_size': 'lg',
                    'timeout_ms': 9000,
                    'max_visible': 7,
                },
                'drawer': {'enabled': False, 'badge_enabled': False, 'preview_limit': 12},
                'bridge': {'django_messages_enabled': True},
                'retention': {'default_expiry_days': 90},
                'automatic': {'scoped_model_crud': False, 'create': False,
                              'update': 'off', 'delete': False},
            },
        )

        # A browser posts nothing for the unchecked master, only the locked names.
        saved = self._save(SETUP_STEP_NOTIFICATIONS, {}, instance, locked=(
            'notification_flash_enabled', 'notification_flash_position', 'notification_flash_size',
            'notification_flash_text_size', 'notification_flash_style', 'notification_flash_timeout_ms',
            'notification_flash_max_visible', 'notification_drawer_enabled', 'notification_badge_enabled', 'notification_bridge_enabled',
            'notification_auto_crud_enabled', 'notification_auto_create', 'notification_auto_update',
            'notification_auto_delete',
        ))

        stored = saved.notification_config
        self.assertFalse(stored['enabled'])
        self.assertTrue(stored['flash']['enabled'])
        self.assertEqual(stored['automatic']['update'], 'off')
        self.assertEqual(stored['drawer']['preview_limit'], 12)
        self.assertEqual(stored['retention']['default_expiry_days'], 90)
        self.assertEqual(stored['flash']['position'], 'bottom_end')
        self.assertEqual(stored['flash']['timeout_ms'], 9000)
        self.assertEqual(stored['flash']['max_visible'], 7)
        self.assertFalse(stored['drawer']['badge_enabled'])
        self.assertTrue(stored['bridge']['django_messages_enabled'])
        self.assertFalse(stored['automatic']['create'])

    def test_saving_notifications_keeps_the_values_without_a_control(self):
        instance = SystemSettings(is_configured=True, notification_config={
            'enabled': True, 'drawer': {'preview_limit': 12}, 'retention': {'default_expiry_days': 90},
        })

        stored = self._save(SETUP_STEP_NOTIFICATIONS, {'notifications_enabled': 'on'}, instance).notification_config

        self.assertEqual(stored['drawer']['preview_limit'], 12)
        self.assertEqual(stored['retention']['default_expiry_days'], 90)
        self.assertFalse(stored['flash']['enabled'])

    def test_turning_scheduled_backups_off_keeps_the_interval_and_the_increments(self):
        stored = {'scheduled_enabled': True, 'schedule_interval_hours': 12, 'incremental_enabled': True,
                  'full_every_days': 10, 'max_chain_length': 30, 'max_backups_to_keep': 5}
        instance = SystemSettings(is_configured=True, backup_config=dict(stored))
        posted = {'backup_full_every_days': '11', 'backup_max_chain_length': '30', 'backup_max_backups_to_keep': '5'}

        saved = self._save(SETUP_STEP_BACKUPS, posted, instance,
                           locked=('backup_schedule_interval_hours', 'backup_incremental_enabled')).backup_config

        self.assertEqual({key: saved[key] for key in stored},
                         {**stored, 'scheduled_enabled': False, 'full_every_days': 11})

    def test_increments_can_be_switched_off_while_the_schedule_is_on(self):
        instance = SystemSettings(is_configured=True, backup_config={'scheduled_enabled': True, 'incremental_enabled': True})

        saved = self._save(SETUP_STEP_BACKUPS, {'backup_scheduled_enabled': 'on'}, instance)

        self.assertFalse(saved.backup_config['incremental_enabled'])

    def test_turning_the_public_page_off_keeps_its_options(self):
        public = {
            'enabled': True, 'separate_url': True, 'url': '/welcome/', 'theme': 'gold', 'title': 'Welcome',
            'meta_description': 'About us', 'modal_size': 'wide', 'show_titlebar': True, 'show_sidebar': True,
        }
        instance = SystemSettings(is_configured=True, homepage_config={'default_url': '/', 'public': dict(public)})

        saved = self._save(SETUP_STEP_HOMEPAGE, {}, instance, locked=(
            'public_root_split_enabled', 'public_root_url', 'public_root_url_discovered', 'public_root_theme',
            'public_root_title', 'public_root_meta_description', 'public_root_modal_size', 'show_titlebar_on_public',
            'show_sidebar_on_public',
        ))

        self.assertEqual(saved.homepage_config['public'], {**public, 'enabled': False})

    def test_turning_the_sidebar_off_keeps_its_accent_edge_and_audience(self):
        config = {'enabled': True, 'accent_edge': True, 'audience': 'staff'}
        instance = SystemSettings(is_configured=True, sidebar_config=config)

        saved = self._save(SETUP_STEP_SIDEBAR, {'sidebar_config': json.dumps({**config, 'enabled': False})}, instance,
                           locked=('sidebar_accent_edge', 'sidebar_audience'))

        self.assertFalse(saved.sidebar_config['enabled'])
        self.assertTrue(saved.sidebar_config['accent_edge'])
        self.assertEqual(saved.sidebar_config['audience'], 'staff')

    def test_a_toolbar_without_tools_stays_switched_on(self):
        config = {'enabled': True, 'show_toolbar': True, 'enable_reorder': False, 'allow_user_density': False,
                  'show_sections_manager': False}
        instance = SystemSettings(is_configured=True, sidebar_config=config, theme_config={'allow_user_theme_override': False})

        saved = self._save(SETUP_STEP_SIDEBAR, {'sidebar_enabled': 'on', 'sidebar_config': json.dumps(config)}, instance,
                           locked=('sidebar_enable_toolbar',))

        self.assertTrue(saved.sidebar_config['show_toolbar'])

    def test_another_sign_in_style_keeps_the_welcome_text(self):
        instance = SystemSettings(is_configured=True, login_config={'style': 'fullpage', 'hero_message': {'en': 'Hello'}})

        saved = self._save(SETUP_STEP_LOGIN, {'login_style': 'split'}, instance,
                           locked=('login_hero_message_en', 'login_hero_message_ar'))

        self.assertEqual(saved.login_config['style'], 'split')
        self.assertEqual(saved.login_config['hero_message']['en'], 'Hello')

    def test_required_agreement_kept_while_sign_up_is_off_does_not_refuse_the_save(self):
        instance = SystemSettings(is_configured=True, registration_config={'registration_require_consent': True})

        saved = self._save(SETUP_STEP_SECURITY, {}, instance, locked=('registration_require_consent',))

        self.assertTrue(saved.registration_config['registration_require_consent'])

    def test_turning_notifications_back_on_still_reads_the_posted_values(self):
        # The preservation branch must not swallow a real edit.
        instance = SystemSettings(is_configured=True, notification_config={'enabled': False})

        saved = self._save(SETUP_STEP_NOTIFICATIONS, {
            'notifications_enabled': 'on',
            'notification_flash_enabled': 'on',
            'notification_flash_position': 'top_start',
            'notification_flash_timeout_ms': '4500',
        }, instance)

        self.assertTrue(saved.notification_config['enabled'])
        self.assertEqual(saved.notification_config['flash']['position'], 'top_start')
        self.assertEqual(saved.notification_config['flash']['timeout_ms'], 4500)

    def test_turning_the_sidebar_off_keeps_its_settings(self):
        # The pattern this consistency pass is modelled on — pinned so the
        # reference implementation cannot regress either.
        instance = SystemSettings(
            is_configured=True,
            sidebar_config={
                'enabled': True,
                'entries': [],
                'collapse_mode': 'hidden',
                'density': 'roomy',
                'toggle_icon': 'bi-arrow-bar-left',
                'show_icons': False,
            },
        )

        saved = self._save(SETUP_STEP_SIDEBAR, {
            'sidebar_config': (
                '{"enabled":false,"entries":[],"collapse_mode":"hidden","density":"roomy",'
                '"toggle_icon":"bi-arrow-bar-left","show_icons":false}'
            ),
        }, instance)

        self.assertFalse(saved.sidebar_config['enabled'])
        self.assertEqual(saved.sidebar_config['collapse_mode'], 'hidden')
        self.assertEqual(saved.sidebar_config['density'], 'roomy')
        self.assertEqual(saved.sidebar_config['toggle_icon'], 'bi-arrow-bar-left')


class DependentFieldConversionTests(SimpleTestCase):
    """Access & Security, Logging and Profile steps follow the same rule as the
    Sidebar/Nav Bar/Email steps: dependents are dimmed and inert, never hidden."""

    @property
    def _js(self):
        return _setup_js_source()

    def test_field_level_helper_matches_the_section_contract(self):
        js = self._js

        self.assertIn('function setDependentFieldEnabled(field, enabled, reason)', js)
        self.assertIn("field.classList.remove('d-none');", js)
        self.assertIn("field.setAttribute('aria-disabled', enabled ? 'false' : 'true');", js)

    def test_builder_helper_disables_json_builder_controls(self):
        js = self._js

        self.assertIn('function setBuilderSectionEnabled(section, enabled, reason)', js)
        self.assertIn("section.classList.remove('d-none');", js)

    def test_security_step_dependents_no_longer_hide(self):
        js = self._js

        self.assertIn('setDependentFieldEnabled(field, enabled, registrationReason)', js)
        self.assertIn('setDependentFieldEnabled(field, publicPageEnabled, pageReason)', js)
        self.assertIn('setDependentFieldEnabled(field, splitEnabled, splitReason)', js)
        self.assertNotIn("field.classList.toggle('d-none', !publicPageEnabled)", js)
        self.assertNotIn("field.classList.toggle('d-none', !enabled)", js)

    def test_logging_and_profile_builders_no_longer_hide(self):
        js = self._js

        self.assertIn('setBuilderSectionEnabled(dependent, master.checked,', js)
        self.assertIn('setBuilderSectionEnabled(depEl, enabledInput.checked,', js)
        self.assertIn('setBuilderSectionEnabled(onbDep, onbEnabled.checked,', js)
        self.assertNotIn("dependent.classList.toggle('d-none', !master.checked)", js)
        self.assertNotIn("depEl.classList.toggle('d-none', !enabledInput.checked)", js)
        self.assertNotIn("onbDep.classList.toggle('d-none', !onbEnabled.checked)", js)

    def test_email_actions_are_disabled_with_their_step(self):
        # A plain <button> carries no field name, so the name-based disabling
        # missed it and the apply/test actions stayed clickable.
        js = self._js

        self.assertIn("section.querySelectorAll('button, a.btn').forEach((control) => {", js)
        self.assertIn('control.disabled = !enabled;', js)


class DisabledReasonTooltipTests(SimpleTestCase):
    """A disabled control should say why it is disabled."""

    @property
    def _js(self):
        return _setup_js_source()

    def test_reason_is_taken_from_the_controlling_toggles_own_label(self):
        js = self._js

        self.assertIn('function dependentReason(toggle)', js)
        self.assertIn(".dlux-settings-toggle-field__label", js)
        self.assertIn("template.replace('{name}', name)", js)

    def test_tooltip_is_set_while_disabled_and_removed_when_enabled(self):
        js = self._js

        self.assertIn('function applyDependentTooltip(el, enabled, reason)', js)
        self.assertIn("el.removeAttribute('data-dlux-tooltip');", js)
        self.assertIn("el.setAttribute('data-dlux-tooltip', reason);", js)

    def test_tooltip_lands_on_the_container_not_the_disabled_control(self):
        # A disabled input does not emit pointer events in every browser, so the
        # tooltip has to hang off the wrapper, which is never disabled.
        js = self._js
        block = js[js.index('function setDependentFieldEnabled'):]
        block = block[:block.index('\n    function ', 10)]

        self.assertIn('applyDependentTooltip(field, enabled, reason);', block)


class LockedControlsAfterRefusalTests(TestCase):
    """A refused or accepted save keeps stored values, not blanks, for controls the page had locked."""

    def setUp(self):
        for target in ('dlux.forms.weather.weather_offered', 'dlux.ocr.engine_installed'):
            patcher = patch(target, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        record = SystemSettings.load()
        record.is_configured = True
        record.extra_config = {'ocr': {**ocr.DEFAULTS, 'enabled': False, 'auto_on_save': True, 'search': True, 'mode': 'ocr', 'threads': 4}}
        record.save()

    def _refused(self, **data):
        # Weather on without a key is refused; OCR is off, so its options are locked.
        form = SystemSettingsForm(
            data={**_BASE_DATA, 'weather_enabled': 'on', **data}, instance=SystemSettings.load(),
            request=RequestFactory().get(f'/?step={SETUP_STEP_EXTRAS}'),
        )
        self.assertFalse(form.is_valid())
        self.assertIn('weather_api_key', form.errors)
        return form

    _LOCKED = 'ocr_auto_on_save,ocr_search,ocr_mode,ocr_threads,ocr_service_url'

    def test_locked_controls_show_their_stored_values(self):
        form = self._refused(dlux_locked_fields=self._LOCKED)
        shown = {name: form[name].value() for name in self._LOCKED.split(',')}
        self.assertEqual(shown, {'ocr_auto_on_save': True, 'ocr_search': True, 'ocr_mode': 'ocr', 'ocr_threads': 4,
                                 'ocr_service_url': 'http://ocr:8080'})
        from dlux.forms.builders import _boolean_field_checked

        self.assertTrue(_boolean_field_checked(form, 'ocr_search'))
        self.assertTrue(_boolean_field_checked(form, 'weather_enabled'))

    def test_live_controls_keep_what_was_entered(self):
        form = self._refused(ocr_enabled='on', ocr_threads='9', dlux_locked_fields='')
        self.assertEqual(form['ocr_threads'].value(), '9')
        self.assertFalse(form['ocr_search'].value())

    def test_a_posted_value_is_never_hidden_by_the_list(self):
        form = self._refused(ocr_threads='9', dlux_locked_fields='ocr_threads,not_a_field')
        self.assertEqual(form['ocr_threads'].value(), '9')
        self.assertEqual(form.locked_fields, frozenset())

    def test_only_a_locked_control_keeps_its_stored_value_on_save(self):
        for locked, posted, kept in (('entry_clipboard_enabled', {}, True), ('', {}, False),
                                     ('entry_clipboard_enabled', {'entry_clipboard_enabled': ''}, False)):
            record = SystemSettings.load()
            record.extra_config = {**record.extra_config, 'entry_clipboard': {'enabled': True}}
            record.save()
            form = SystemSettingsForm(
                data={**_BASE_DATA, 'dlux_locked_fields': locked, **posted}, instance=record,
                request=RequestFactory().get(f'/?step={SETUP_STEP_EXTRAS}'),
            )
            with self.subTest(locked=locked, posted=posted):
                self.assertTrue(form.initial['entry_clipboard_enabled'])
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data['entry_clipboard_enabled'], kept)

    def test_only_a_refused_form_may_take_the_tab_copy_back(self):
        # setup/js/state.js restores what was typed onto this marker and nothing else.
        request = RequestFactory().get(f'/?step={SETUP_STEP_EXTRAS}')
        opened = SystemSettingsForm(instance=SystemSettings.load(), request=request)
        for form, marked in ((opened, False), (self._refused(), True)):
            html = render_to_string('dlux/helpers/dynamic_modal_form.html', {'form': form, 'request': request})
            tag = html[html.index('<form'):html.index('>', html.index('<form'))]
            self.assertIn('dlux-system-setup-form', tag)
            self.assertEqual('data-dlux-refused' in tag, marked)
