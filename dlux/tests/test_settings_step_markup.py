"""What a settings step says about itself, and how the scripts of the steps start and end.

A form may hold one step or all of them. So the scripts read which steps there are, and
in which order, from the page; they find a control by name inside its form; and a step
whose script needs a switch of another step carries that switch as stored, for a form
without the other step. The browser side is covered by tests-e2e/settings_scripts.test.mjs.
"""
import json
import re
from html.parser import HTMLParser
from pathlib import Path

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from crispy_forms.utils import render_crispy_form
from django.test import SimpleTestCase, TestCase

from dlux.forms import SystemSettingsForm
from dlux.lazy_assets import ASSET_BUNDLES
from dlux.models import SystemSettings
from dlux.system.constants import SETUP_STEP_INDEX, SETUP_STEP_SLUGS

SETUP_JS = Path(__file__).resolve().parents[1] / 'static' / 'dlux' / 'setup' / 'js'


class _Steps(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.steps = []
        self.sidebar_data = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        if 'wizard-step' in classes:
            self.steps.append(attrs)
        if 'dlux-navbar-sidebar-data' in classes:
            self.sidebar_data = {**attrs, 'text': ''}
            self._inside = True

    def handle_data(self, data):
        if getattr(self, '_inside', False):
            self.sidebar_data['text'] += data

    def handle_endtag(self, tag):
        self._inside = False


def drawn(**kwargs):
    return _Steps(render_crispy_form(SystemSettingsForm(instance=SystemSettings.load(), **kwargs)))


class StepMarkupTests(TestCase):
    def store(self, **values):
        settings = SystemSettings.load()
        settings.is_configured = True
        for name, value in values.items():
            stored = getattr(settings, name)
            setattr(settings, name, {**stored, **value} if isinstance(stored, dict) else value)
        settings.save()

    def step(self, slug, **kwargs):
        return next(step for step in drawn(**kwargs).steps if step['data-dlux-setup-step'] == slug)

    def test_every_step_carries_its_slug_and_its_number_in_order(self):
        steps = drawn(mode='setup').steps
        self.assertEqual(tuple(step['data-dlux-setup-step'] for step in steps), SETUP_STEP_SLUGS)
        self.assertEqual([step['data-dlux-setup-step-index'] for step in steps], [str(n) for n in range(20)])

    def test_the_sidebar_step_carries_the_theme_choice(self):
        self.store(allow_user_theme_override=True, allowed_themes=['light', 'dark', 'blue'])
        step = self.step('sidebar', step=SETUP_STEP_INDEX['sidebar'])
        self.assertEqual(step['data-allow-user-theme-override'], 'true')
        self.assertEqual(step['data-dlux-allowed-theme-count'], '3')

        self.store(allow_user_theme_override=False, allowed_themes=['light'])
        step = self.step('sidebar', step=SETUP_STEP_INDEX['sidebar'])
        self.assertEqual(step['data-allow-user-theme-override'], 'false')
        self.assertEqual(step['data-dlux-allowed-theme-count'], '1')

    def test_the_sidebar_step_carries_the_place_of_the_theme_picker(self):
        for place in ('sidebar_toolbar', 'titlebar', 'disabled'):
            with self.subTest(place=place):
                self.store(theme_picker_location=place)
                step = self.step('sidebar', step=SETUP_STEP_INDEX['sidebar'])
                self.assertEqual(step['data-dlux-theme-picker-location'], place)

    def test_the_appearance_step_carries_the_sidebar_switches(self):
        for enabled, toolbar in ((True, True), (True, False), (False, True)):
            with self.subTest(enabled=enabled, toolbar=toolbar):
                self.store(sidebar_config={'enabled': enabled, 'show_toolbar': toolbar})
                step = self.step('appearance', step=SETUP_STEP_INDEX['appearance'])
                self.assertEqual(step['data-sidebar-enabled'], str(enabled).lower())
                self.assertEqual(step['data-sidebar-enable-toolbar'], str(toolbar).lower())

    def test_the_email_step_carries_the_switches_that_need_mail(self):
        for registration, codes in ((False, False), (True, False), (False, True)):
            with self.subTest(registration=registration, codes=codes):
                self.store(
                    registration_config={'public_registration_enabled': registration}, auth_config={'email_2fa': codes},
                )
                step = self.step('email', step=SETUP_STEP_INDEX['email'])
                self.assertEqual(step['data-public-registration-enabled'], str(registration).lower())
                self.assertEqual(step['data-email-2fa'], str(codes).lower())

    def test_a_posted_step_still_says_what_is_stored_of_the_others(self):
        # The window posts only its own step; a switch that is not there is not "off".
        self.store(allow_user_theme_override=True, allowed_themes=['light', 'dark'])
        form = SystemSettingsForm({'sidebar_enabled': 'on'}, instance=SystemSettings.load(), step=SETUP_STEP_INDEX['sidebar'])
        step = next(s for s in _Steps(render_crispy_form(form)).steps if s['data-dlux-setup-step'] == 'sidebar')
        self.assertEqual(step['data-allow-user-theme-override'], 'true')
        self.assertEqual(step['data-dlux-allowed-theme-count'], '2')

    def test_the_first_setup_gives_the_navbar_step_the_sidebar_entries(self):
        entry = {'kind': 'item', 'id': 'options_view', 'url_name': 'options_view', 'label': 'Options'}
        self.store(sidebar_config={'enabled': True, 'entries': [entry]})
        given = drawn(mode='setup').sidebar_data
        self.assertEqual([e['url_name'] for e in json.loads(given['text'])['entries']], ['options_view'])
        # A window edits a navbar that exists; it does not start one.
        self.assertIsNone(drawn(step=SETUP_STEP_INDEX['navbar']).sidebar_data)


class ScriptLifecycleTests(SimpleTestCase):
    """Every module starts with its own markup and takes everything back when that leaves."""

    @property
    def modules(self):
        return {path.name: path.read_text(encoding='utf-8') for path in sorted(SETUP_JS.glob('*.js'))}

    def test_nothing_watches_or_scans_the_whole_page(self):
        for name, source in self.modules.items():
            with self.subTest(module=name):
                self.assertNotIn('MutationObserver', source)
                self.assertNotRegex(source, r'\bscan\(')
                self.assertNotIn('DOMContentLoaded', source)

    def test_every_module_with_a_start_registers_it(self):
        helpers = {'dom.js', 'builder_model.js'}
        for name, source in self.modules.items():
            if name in helpers:
                continue
            with self.subTest(module=name):
                self.assertRegex(source, r"root\.(?:DluxDom|DluxTreeBuilder)\.component\('[^']+', \w+\);")

    def test_controls_are_not_looked_up_by_id(self):
        for name, source in self.modules.items():
            with self.subTest(module=name):
                self.assertNotRegex(source, r"#id_|getElementById\('id_")

    def test_listeners_on_the_page_end_with_their_markup(self):
        """A listener outside the module's own markup outlives it unless it has the signal.

        `dom.js` listens to `formdata` once for all forms; the popup and the glass mode of
        previews.js add their key handlers when they open and take them back when they close.
        """
        def call(source, start):
            depth, at = 1, start
            while depth:
                depth += {'(': 1, ')': -1}.get(source[at], 0)
                at += 1
            return source[start:at - 1]

        kept = {('dom.js', 'document'), ('previews.js', 'document'), ('previews.js', 'modal')}
        for name, source in self.modules.items():
            for match in re.finditer(r'\b(document|window|root|modal|form)\.addEventListener\(', source):
                if (name, match.group(1)) in kept:
                    continue
                with self.subTest(module=name, line=source[:match.start()].count('\n') + 1):
                    self.assertRegex(call(source, match.end()), r'\bsignal\s*\}\s*$')

    def test_the_restored_values_come_before_every_step_and_the_restore_ends_last(self):
        order = [path.rsplit('/', 1)[1] for path in ASSET_BUNDLES['settings']['js'] if path.startswith('dlux/setup/js/')]
        first = next(name for name in order if 'DluxDom.component(' in self.modules[name])
        self.assertEqual((first, *order[-2:]), ('state.js', 'main.js', 'step_page.js'))
