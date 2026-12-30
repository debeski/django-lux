"""Text that was typed, stored, translated or read from an address is drawn as text."""

import ast
from pathlib import Path
from unittest.mock import patch

import django_filters
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Layout
from crispy_forms.utils import render_crispy_form
from django import forms
from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils.html import escape
from django.utils.translation import override

import dlux
from dlux.forms import SystemSettingsForm
from dlux.forms.auth import ResetPasswordForm
from dlux.forms.builders import SaveRefusal, build_settings_toggle_field
from dlux.models import Scope, SystemSettings
from dlux.system.constants import SETUP_STEP_COUNT
from dlux.utils import setup_filter_helper
from dlux.utils.markup import FinishedHTML, PlainHidden, PlainSubmit

TAGS = ('{{ form }}', '{% x %}', '{# x #}')
MIXED = 'A{{ form }}B{% x %}C{# x #}D'


class ScopeFilter(django_filters.FilterSet):
    class Meta:
        model = Scope
        fields = ['name']


class SwitchForm(forms.Form):
    ready = forms.BooleanField(label=MIXED, help_text=MIXED)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(build_settings_toggle_field(self, 'ready'))


class LayoutPieceTests(SimpleTestCase):
    def draw(self, *pieces, data=None):
        form = forms.Form(data)
        form.helper = FormHelper()
        form.helper.layout = Layout(*pieces)
        return render_crispy_form(form)

    def test_finished_markup_is_drawn_as_it_is(self):
        self.assertIn(f'<b>{MIXED}</b>', self.draw(FinishedHTML(f'<b>{MIXED}</b>')))

    def test_values_keep_every_character(self):
        for value in (*TAGS, MIXED, '"><b>x</b>', "it's & that"):
            html = self.draw(PlainHidden('type', value), PlainSubmit('go', value))
            self.assertEqual(html.count(f'value="{escape(value)}"'), 2, value)
            self.assertNotIn('<b>', html)

    def test_switch_draws_its_texts_and_its_errors(self):
        with override('en'):
            html = render_crispy_form(SwitchForm({}))
        self.assertEqual(html.count(MIXED), 3)
        self.assertIn("<div class='invalid-feedback text-danger d-block'>This field is required.</div>", html)
        self.assertIn("aria-invalid='true' aria-describedby='id_ready_errors'", html)
        self.assertIn("<div id='id_ready_errors'>", html)
        untouched = render_crispy_form(SwitchForm())
        for left in ('field errors', 'field-errors', 'aria-invalid', 'id_ready_errors'):
            self.assertNotIn(left, untouched)

    def test_a_locked_switch_is_not_dimmed_while_it_carries_a_refusal(self):
        class LockedForm(SwitchForm):
            ready = forms.BooleanField(disabled=True)
            ready.dlux_lock_reason = 'Mail first'

        self.assertIn('--locked dlux-dependent-settings is-disabled', render_crispy_form(LockedForm()))
        refused = render_crispy_form(LockedForm({}))
        self.assertNotIn('is-disabled', refused)
        for kept in ('--locked', "aria-disabled='true'", ' disabled', "data-dlux-tooltip='Mail first'"):
            self.assertIn(kept, refused)

    def test_the_reason_beside_save_names_settings_once_and_leaves_the_rest_to_the_page(self):
        class ManyForm(forms.Form):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                for number in range(6):
                    self.fields[f'f{number}'] = forms.CharField(label=f'<b>{MIXED}{number}</b>', required=False)
                self.helper = FormHelper()
                self.helper.layout = Layout(SaveRefusal({'settings_not_saved_more': 'and {count}'}))

            def clean(self):
                for number in range(6):
                    self.add_error(f'f{number}', 'same' if number < 2 else f'<i>{number}</i>')

        self.assertNotIn('save-refusal', render_crispy_form(ManyForm()))
        html = render_crispy_form(ManyForm({}))
        self.assertEqual(html.count("role='alert'"), 1)
        self.assertIn(f"{escape(f'<b>{MIXED}0</b>')} · {escape(f'<b>{MIXED}1</b>')}: same", html)
        self.assertIn(escape('<i>3</i>'), html)
        self.assertNotIn(escape('<i>4</i>'), html)
        self.assertIn('<div>and 2</div>', html)
        self.assertNotIn('<i>', html)

    def test_only_templates_written_in_the_code_are_compiled(self):
        """Crispy compiles what these take, so they may hold nothing but a literal."""
        root = Path(dlux.__file__).parent
        found = []
        for path in root.rglob('*.py'):
            if 'tests' in path.parts or path == root / 'utils' / 'markup.py':
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                    continue
                name, args = node.func.id, node.args
                if name == 'HTML' and not (args and isinstance(args[0], ast.Constant)):
                    found.append(f'{path.relative_to(root)}:{node.lineno}')
                if name in ('Hidden', 'Fieldset', 'Alert') and not all(isinstance(arg, ast.Constant) for arg in args):
                    found.append(f'{path.relative_to(root)}:{node.lineno}')
        self.assertEqual(found, [])


class FilterBarTests(TestCase):
    def test_kept_values_are_drawn_as_they_came(self):
        for key in ('type', 'sort', 'per_page', 'export_type', 'model', 'id', 'category'):
            for value in (*TAGS, MIXED, '"><b>x</b>'):
                request = RequestFactory().get('/list/', {key: value})
                filterset = ScopeFilter(request.GET, queryset=Scope.objects.all())
                setup_filter_helper(filterset, request)
                html = render_crispy_form(filterset.form)
                self.assertInHTML(f'<input type="hidden" name="{key}" value="{escape(value)}">', html, 1)


class SettingsTextTests(TestCase):
    def test_every_step_draws_stored_text_as_text(self):
        row = SystemSettings.load()
        row.is_configured = True
        row.system_names = {'en': MIXED, 'ar': MIXED}
        row.languages = {
            'en': {'name': MIXED, 'dir': 'ltr', 'flag': MIXED},
            'ar': {'name': MIXED, 'dir': 'rtl', 'flag': MIXED},
        }
        row.translations_override = {'en': {'save': MIXED, 'footer_settings_title': MIXED}}
        row.footer_text = row.footer_link_text = MIXED
        row.sidebar_config = {
            'enabled': True, 'nodes': [
                {'kind': 'group', 'id': MIXED, 'label': MIXED, 'labels': {'en': MIXED}, 'icon': MIXED, 'children': []},
            ],
        }
        row.save()
        user = get_user_model().objects.create_superuser('markup', password='markup-pass-1')
        request = RequestFactory().get('/')
        request.user, request.session = user, self.client.session
        seen = 0
        for step in range(SETUP_STEP_COUNT):
            form = SystemSettingsForm(instance=SystemSettings.load(), request=request, user=user, step=step)
            seen += render_crispy_form(form).count('{% x %}')
        self.assertGreater(seen, 5)

    def test_password_button_carries_the_translated_label(self):
        user = get_user_model().objects.create_user('button', password='button-pass-1')
        with patch('dlux.forms.auth.get_strings', return_value={'btn_change_password': MIXED}):
            html = render_crispy_form(ResetPasswordForm(user))
        self.assertIn(f'value="{MIXED}"', html)
