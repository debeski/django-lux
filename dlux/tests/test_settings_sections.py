"""Settings panels: each section of a settings step or project tile is one panel.

`group_settings_sections()` turns a step's flat layout into panels at its
section headings, and the rows inside are marked so the stylesheet lays each
setting out as a row. A panel boundary must never fall inside a wrapper that an
earlier HTML item opened, or the rendered markup would nest out of order.
"""
import re
from html.parser import HTMLParser
from pathlib import Path

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Div, Field, Layout, Row
from crispy_forms.utils import render_crispy_form
from django import forms
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils.functional import lazy

from dlux import options
from dlux.forms import SystemSettingsForm, settings_section
from dlux.forms.settings_sections import (
    ROWS_CLASS,
    SECTION_CLASS,
    group_settings_sections,
    mark_settings_rows,
    prepare_settings_form,
)
from dlux.models import SystemSettings

CSS = Path(__file__).resolve().parents[1] / 'static/dlux/setup/css/main.css'


def _classes(item):
    return (getattr(item, 'css_class', None) or '').split()


def _panels(items):
    return [item for item in items if SECTION_CLASS in _classes(item)]


def _first_html(panel):
    return str(getattr(panel.fields[0], 'html', '')) if panel.fields else ''


class GroupingTests(SimpleTestCase):
    def test_each_heading_starts_a_panel_and_rules_between_them_go(self):
        grouped = group_settings_sections([
            HTML(''),
            HTML("<h6 class='fw-bold my-3'>One</h6>"),
            Row(Div(Field('a'), css_class='col-12 col-lg-6'), css_class='g-3 mb-3'),
            HTML("<hr class='my-4'>"),
            HTML("<hr class='my-4'><h6 class='fw-bold my-3'>Two</h6>"),
            Row(Div(Field('b'), css_class='col-12'), css_class='g-3'),
        ])
        panels = _panels(grouped)
        self.assertEqual(len(panels), 2)
        self.assertEqual(_first_html(panels[0]), "<h6 class='fw-bold my-3'>One</h6>")
        self.assertEqual(_first_html(panels[1]), "<h6 class='fw-bold my-3'>Two</h6>")
        rendered = ''.join(str(getattr(item, 'html', '')) for panel in panels for item in panel.fields)
        self.assertNotIn('<hr', rendered)

    def test_intro_stays_above_and_controls_before_a_heading_get_an_untitled_panel(self):
        badge = HTML("<div class='dlux-setup-step-badge mb-3'><span>Step 2</span></div>")
        intro = HTML("<div class='alert alert-info'>About this step.</div>")
        editor = HTML("<div class='dlux-names-editor'><input name='x'></div>")
        grouped = group_settings_sections([
            badge, intro, editor, Row(Div(Field('a'), css_class='col-12')),
            HTML("<h6 class='fw-bold my-3'>Named</h6>"), Row(Div(Field('b'), css_class='col-12')),
        ])
        self.assertIs(grouped[0], badge)
        self.assertIs(grouped[1], intro)
        untitled, named = _panels(grouped)
        self.assertIs(untitled.fields[0], editor)
        self.assertEqual(_first_html(named), "<h6 class='fw-bold my-3'>Named</h6>")

    def test_a_heading_inside_an_open_wrapper_stays_a_subheading(self):
        grouped = group_settings_sections([
            HTML("<h6 class='fw-bold my-3'>Email</h6>"),
            HTML("<div class='dlux-dependent-settings'>"),
            HTML("<h6 class='fw-bold my-3'>Delivery Path</h6>"),
            Row(Div(Field('a'), css_class='col-12')),
            HTML('</div>'),
            HTML("<h6 class='fw-bold my-3'>Sender</h6>"),
        ])
        panels = _panels(grouped)
        self.assertEqual(len(panels), 2)
        self.assertEqual(len(panels[0].fields), 5)
        for panel in panels:
            body = ''.join(str(getattr(item, 'html', '')) for item in panel.fields)
            self.assertEqual(body.count('<div'), body.count('</div>'))

    def test_a_closing_tag_for_something_outside_the_step_stays_outside_the_panel(self):
        closer = HTML('</div>')
        grouped = group_settings_sections([HTML("<h6 class='fw-bold my-3'>A</h6>"), Field('a'), closer])
        self.assertIs(grouped[-1], closer)
        self.assertEqual(len(_panels(grouped)), 1)

    def test_a_block_with_its_own_section_heading_is_its_own_panel(self):
        weather = Div(HTML('<h6 class="fw-bold my-3">Weather</h6>'), Field('w'))
        terms = Div(HTML("<h6 class='fw-bold mt-3 mb-2'>Terms text</h6>"), Field('t'), css_class='mb-3')
        cell = Div(HTML("<h6 class='fw-bold my-3'>Cell</h6>"), css_class='col-12')
        grouped = group_settings_sections([
            HTML("<h6 class='fw-bold my-3'>Privacy</h6>"), terms, cell, weather,
        ])
        privacy, own = _panels(grouped)
        self.assertIs(own, weather)
        self.assertIn(terms, privacy.fields)
        self.assertIn(cell, privacy.fields)

    def test_rows_are_marked_but_not_a_row_nested_inside_a_setting(self):
        inner = Row(Div(Field('id'), css_class='col-6'), Div(Field('secret'), css_class='col-6'))
        outer = Row(Div(inner, css_class='col-12 col-lg-6'), css_class='g-3')
        block = Div(Row(Div(Field('c'), css_class='col-12')))
        mark_settings_rows([outer, block])
        self.assertIn(ROWS_CLASS, _classes(outer))
        self.assertNotIn(ROWS_CLASS, _classes(inner))
        self.assertIn(ROWS_CLASS, _classes(block.fields[0]))
        mark_settings_rows([outer])
        self.assertEqual(_classes(outer).count(ROWS_CLASS), 1)


class _SectionParser(HTMLParser):
    """Which named inputs render inside a settings panel, and which outside."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.inside, self.outside = set(), set()
        self.titles = []
        self._title_pending = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'div':
            classes = (attrs.get('class') or '').split()
            self.stack.append(SECTION_CLASS in classes)
            self._title_pending = SECTION_CLASS in classes
            return
        if tag == 'h6' and self._title_pending:
            self.titles.append('')
        elif self._title_pending and tag not in ('h6',):
            self._title_pending = False
        if tag in ('input', 'select', 'textarea') and attrs.get('name') and attrs.get('type') != 'hidden':
            (self.inside if any(self.stack) else self.outside).add(attrs['name'])

    def handle_endtag(self, tag):
        if tag == 'div' and self.stack:
            self.stack.pop()
        if tag == 'h6':
            self._title_pending = False

    def handle_data(self, data):
        if self._title_pending and self.titles and data.strip():
            self.titles[-1] += data.strip()


class RenderedStepsTests(TestCase):
    def setUp(self):
        self.form = SystemSettingsForm(instance=SystemSettings(is_configured=False), mode='setup')

    def test_every_grouped_panel_is_balanced(self):
        for step in self.form.helper.layout.fields:
            if 'wizard-step' not in _classes(step):
                continue
            for panel in _panels(step.fields):
                body = ''.join(str(getattr(item, 'html', '')) for item in panel.fields if isinstance(item, HTML))
                self.assertEqual(
                    len(re.findall(r'<div\b', body)), len(re.findall(r'</div\s*>', body)),
                    f'a panel starting {_first_html(panel)[:60]!r} closes a wrapper it did not open',
                )

    def test_the_security_step_renders_its_sections_as_panels_holding_its_controls(self):
        parser = _SectionParser()
        parser.feed(render_crispy_form(self.form))
        for title in ('Access & Security', 'Client IP Resolution', 'Public Registration', 'Privacy & Consent'):
            self.assertIn(title, parser.titles)
        for name in ('login_lockout_enabled', 'login_lockout_threshold', 'client_ip_mode'):
            self.assertIn(name, parser.inside, f'{name} renders outside a panel')

    def test_rules_between_sections_are_gone(self):
        self.assertNotIn("<hr class='my-4'>", render_crispy_form(self.form))


class StepOrderTests(TestCase):
    """Switches, then choices, then fields, then editors; what belongs together shares a line.

    tests-e2e/settings_alignment.test.mjs measures the drawn result.
    """

    @classmethod
    def setUpTestData(cls):
        form = SystemSettingsForm(instance=SystemSettings(is_configured=False), mode='setup')
        cls.html = render_crispy_form(form)

    def assertOrder(self, *markers):
        places = []
        for marker in markers:
            needle = marker if marker.startswith('data-') else f'name="{marker}"'
            place = self.html.find(needle)
            if place < 0:
                place = self.html.find(needle.replace('"', "'"))
            self.assertGreaterEqual(place, 0, marker)
            places.append(place)
        self.assertEqual(places, sorted(places), markers)

    def assertSameRow(self, *names):
        """Nothing but the settings themselves sits between these names: no new row opens."""
        start = re.search(rf'name=["\']{names[0]}["\']', self.html).start()
        end = re.search(rf'name=["\']{names[-1]}["\']', self.html).start()
        self.assertLess(start, end, names)
        self.assertNotIn(ROWS_CLASS, self.html[start:end], names)

    def test_related_fields_share_a_row(self):
        for names in (
            ('email_config_use_tls', 'email_config_use_ssl', 'email_config_tls_verify'),
            ('email_config_host', 'email_config_port'),
            ('email_config_username', 'email_config_password'),
            ('email_config_default_from_email', 'email_config_failure_recipients'),
            ('signin_google_client_id', 'signin_google_client_secret'),
            ('signin_apple_team_id', 'signin_apple_key_id'),
            ('privacy_policy_url', 'terms_url', 'privacy_notice_text', 'registration_policy_version'),
            ('home_url_discovered', 'home_url'),
            # Choices side by side; the drawn width decides which of them share a line.
            ('titlebar_title_align', 'titlebar_title_size', 'titlebar_home_shape', 'titlebar_height',
             'titlebar_surface', 'titlebar_logo_treatment', 'titlebar_user_hub_style', 'titlebar_actions_layout'),
            ('sidebar_audience', 'sidebar_density', 'sidebar_collapse_mode'),
            ('ribbon_style', 'ribbon_layout', 'ribbon_advanced_trigger', 'ribbon_nesting'),
            ('default_table_density', 'row_actions_style'),
            # A number beside the switch it belongs to.
            ('enforce_strong_passwords', 'strong_password_min_length',
             'inactivity_timeout_enabled', 'inactivity_timeout_minutes',
             'login_lockout_enabled', 'login_lockout_threshold',
             'login_lockout_window_minutes', 'login_lockout_duration_minutes'),
            ('backup_scheduled_enabled', 'backup_schedule_interval_hours',
             'backup_retention_days', 'backup_max_backups_to_keep'),
            ('backup_auto_retry_enabled', 'backup_stall_timeout_minutes',
             'backup_max_attempts', 'backup_retry_delay_minutes'),
        ):
            with self.subTest(names=names):
                self.assertSameRow(*names)

    def test_a_list_of_switches_is_one_row(self):
        # Split over several rows, an odd switch is left alone on a line in the middle of the list.
        for names in (
            ('titlebar_show_title', 'titlebar_show_logo', 'titlebar_show_home_button',
             'titlebar_show_language_switcher', 'titlebar_accent_edge'),
            ('sidebar_enable_reorder', 'sidebar_enable_toolbar', 'sidebar_show_sections_manager',
             'sidebar_allow_user_density', 'sidebar_show_icons', 'sidebar_accent_edge',
             'sidebar_show_notification_badges'),
            ('notification_flash_enabled', 'notification_bridge_enabled', 'notification_email_enabled',
             'notification_email_default', 'notification_auto_crud_enabled', 'notification_auto_delete'),
            ('table_accent_edges', 'sticky_table_headers', 'zebra_striping', 'show_soft_deleted'),
        ):
            with self.subTest(names=names):
                self.assertSameRow(*names)

    def test_switches_come_before_choices_fields_and_editors(self):
        for markers in (
            ('allow_user_language_override', 'data-language-default'),
            ('allow_user_theme_override', 'theme_picker_location', 'data-setup-theme-picker'),
            ('allow_user_font_override', 'data-setup-font-picker'),
            ('titlebar_accent_edge', 'titlebar_title_align', 'titlebar_logo_treatment',
             'titlebar_user_hub_style', 'data-titlebar-actions-order'),
            ('sidebar_show_notification_badges', 'sidebar_audience', 'sidebar_collapse_mode'),
            ('allow_user_home_url', 'home_url_discovered', 'public_root', 'public_root_split_enabled',
             'show_titlebar_on_public', 'public_root_theme', 'public_root_title'),
            ('login_show_logo', 'login_style', 'login_logo_treatment', 'login_banner_color'),
        ):
            with self.subTest(markers=markers):
                self.assertOrder(*markers)

    def test_each_sign_in_provider_is_complete_before_the_next(self):
        self.assertOrder(
            'signin_google_enabled', 'signin_google_client_id', 'signin_google_client_secret',
            'signin_apple_enabled', 'signin_apple_client_id', 'signin_apple_private_key',
        )

    def test_no_heading_repeats_the_label_under_it(self):
        pairs = re.findall(
            r"<h6[^>]*>(?:<span>)?([^<]+)(?:</span>.*?)?</h6>(?:(?!<h6).)*?form-label[^>]*>\s*([^<]+?)\s*<", self.html, re.S)
        self.assertGreater(len(pairs), 10)
        self.assertEqual([title for title, label in pairs if title.strip().lower() == label.strip().lower()], [])


class ProjectSettingsTests(TestCase):
    def setUp(self):
        options.clear_registry()
        self.addCleanup(options.clear_registry)
        self.request = RequestFactory().get('/')

    def test_generated_forms_have_marked_rows(self):
        options.register_app_settings(namespace='proj.simple', title='Simple', fields=[
            {'name': 'enabled', 'type': 'boolean', 'label': 'Enabled'},
            {'name': 'limit', 'type': 'integer', 'label': 'Limit', 'default': 3},
        ])
        definition = options._SETTINGS_REGISTRY['proj.simple']
        form = options.build_app_settings_form(definition, self.request)
        self.assertIn(ROWS_CLASS, render_crispy_form(form))

    def test_a_class_level_helper_is_copied_before_it_is_marked(self):
        class ClassHelperForm(forms.Form):
            limit = forms.IntegerField()
            helper = FormHelper()
            helper.layout = Layout(Row(Div(Field('limit'), css_class='col-12 col-lg-6')))

        form = prepare_settings_form(ClassHelperForm())
        self.assertIn(ROWS_CLASS, _classes(form.helper.layout.fields[0]))
        self.assertNotIn(ROWS_CLASS, _classes(ClassHelperForm.helper.layout.fields[0]))

    def test_a_form_without_a_helper_is_left_alone(self):
        class Plain(forms.Form):
            name = forms.CharField()

        form = Plain()
        self.assertIs(prepare_settings_form(form), form)
        self.assertFalse(hasattr(form, 'helper'))

    def test_settings_section_escapes_its_title_and_marks_its_rows(self):
        class Split(forms.Form):
            limit = forms.IntegerField()

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.helper = FormHelper()
                self.helper.form_tag = False
                self.helper.layout = Layout(settings_section(
                    lazy(lambda: '<b>Receipts</b> {{ secret }}', str)(),
                    Row(Div(Field('limit'), css_class='col-12 col-lg-6')),
                ))

        html = render_crispy_form(Split())
        self.assertIn(f'class="{SECTION_CLASS}"', html)
        self.assertIn('&lt;b&gt;Receipts&lt;/b&gt; {{ secret }}', html)
        self.assertIn(ROWS_CLASS, html)

    def test_tile_and_setup_templates_draw_panels(self):
        root = Path(__file__).resolve().parents[1] / 'templates/dlux'
        tile = (root / 'system/app_settings_form.html').read_text(encoding='utf-8')
        group = (root / 'system/app_settings_group_form.html').read_text(encoding='utf-8')
        setup = (root / 'setup/project_settings_step.html').read_text(encoding='utf-8')
        self.assertIn(f'<div class="{SECTION_CLASS}">{{% crispy form %}}</div>', tile)
        self.assertIn(SECTION_CLASS, group)
        self.assertNotIn('<hr', group)
        self.assertIn(SECTION_CLASS, setup)


class StylesheetTests(SimpleTestCase):
    def test_the_stylesheet_draws_panels_rows_and_pills(self):
        css = CSS.read_text(encoding='utf-8')
        for selector in (
            '.dlux-settings-section {',
            '.dlux-settings-section:has(.dlux-settings-section)',
            ':is(div, section).dlux-settings-section .row.dlux-settings-rows {',
            '.dlux-settings-section .dlux-settings-toggle-field.d-flex[data-dlux-settings-toggle-field]',
            ':not(:has(.dlux-choice-selector__options > :nth-child(7))) > .dlux-choice-selector--toggle',
        ):
            self.assertIn(selector, css)

    def test_the_bright_themes_draw_panels_as_glass(self):
        for theme in ('light', 'blue', 'gold', 'green', 'red', 'mono'):
            with self.subTest(theme=theme):
                css = (CSS.parents[2] / 'themes' / 'css' / f'{theme}.css').read_text(encoding='utf-8')
                rule = css.split(f':root.theme-{theme} .dlux-settings-section:not(:has(.dlux-settings-section)) {{', 1)[1]
                self.assertIn('linear-gradient(160deg, rgba(255, 255, 255, 0.94)', rule.split('}', 1)[0])

    def test_a_setting_alone_on_its_line_fills_it_wherever_it_sits(self):
        css = CSS.read_text(encoding='utf-8')
        self.assertIn('flex: 1 0 50%;', css)
        self.assertNotIn('nth-last-child(1 of', css)

    def test_settings_are_parted_by_stitches_in_light_and_dark(self):
        css = CSS.read_text(encoding='utf-8')
        for part in ('shade', 'light'):
            self.assertRegex(css, rf'--dlux-settings-stitch-{part}: light-dark\(')
        # The rule that strips a switch's box in the dark themes must leave its line.
        box = css.split('div.bg-light.border:is(.dlux-settings-toggle-field, .dlux-email-toggle-field) {', 1)[1]
        self.assertIn('background: var(--dlux-settings-stitch) !important;', box.split('}', 1)[0])

    def test_a_panel_inside_a_panel_keeps_a_full_title(self):
        css = CSS.read_text(encoding='utf-8')
        self.assertIn('.dlux-settings-section > div:not(.dlux-settings-section) > h6.fw-bold', css)
        self.assertNotIn('.dlux-settings-section > div > h6.fw-bold', css)
