"""The parts of a settings form: a step, the form of one step, and what every settings form shares.

A step (``SettingsStep``) declares its fields and says in a few functions what is special about
it. ``SettingsStepForm`` holds the steps named in ``step_classes`` and nothing else;
``SystemSettingsForm``, the form of all steps, shares the rest. Which settings a step
owns is declared in ``dlux.system.settings_keys.STEP_KEYS``; the locked save, the superuser
check and the password question are in ``dlux.system.settings_save``.
"""

import json
import re
from zlib import crc32

from crispy_forms.bootstrap import FormActions
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Div, Layout
from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.functional import cached_property, lazy

from ...guards import own_password_message
from ...middleware import worked_out_once
from ...system.constants import NONVISUAL_PREVIEW_FIELDS, SETUP_STEP_INDEX, SETUP_STEP_SLUGS
from ...system.normalizers import normalize_email_config
from ...system.settings_keys import (
    MIRRORS, STEP_KEYS, copy_columns, copy_of_row, keys_of, set_key, value_at, write_mirrors,
)
from ...system.settings_mark import changed_since, held_values, settings_mark
from ...system.settings_rules import Refusal, RuleContext, run_rules
from ...system.settings_save import SettingsRefused, put_steps_on, save_settings, step_keys_signature
from ...translations import get_strings
from ...utils.common import read_json
from ...utils.import_export import SettingsImportError, refuse_broken_text
from ...utils.markup import FinishedHTML
from ...widgets import DluxChoiceSelectorWidget
from ..builders import SaveRefusal, _bind_choice_selector_widget, _boolean_field_checked, _get_ui_direction
from ..settings_sections import group_step_sections
from .context import SettingsContext

# The browser names the controls it had disabled (setup/js/dom.js), because a
# disabled control and an unchecked box look the same in a POST.
LOCKED_FIELDS_KEY = 'dlux_locked_fields'

# The window of a step says what it was drawn for. The number in its address may mean another
# step after an update, and a control it did not have reads as switched off.
DRAWN_FOR_KEY = 'dlux_settings_window'

# What the steps of the window held when it was drawn (dlux.system.settings_mark).
HELD_KEY = 'dlux_settings_held'

WINDOW_OUTDATED = Refusal(
    None, 'error_sys_window_outdated',
    'Nothing was saved: this window was opened before the system was updated. '
    'Reload the page and make the change again.')
CHANGED_MEANWHILE = Refusal(
    None, 'error_sys_settings_changed',
    'Nothing was saved: these settings were changed after you opened them. '
    'Open them again and make your change there.')


def json_value(value):
    """What an editor wrote into its hidden field; None where it cannot be read."""
    try:
        return read_json(value)
    except (TypeError, ValueError):
        return None


def showable(value):
    """``value``, or a ``ValidationError`` where a text in it holds a character that no page can show."""
    try:
        refuse_broken_text(value)
    except SettingsImportError:
        raise ValidationError(get_strings().get(
            'error_sys_broken_text',
            'A text here holds a character that cannot be shown, such as half of an emoji. Type that text again.')) from None
    return value


def unreadable():
    return get_strings().get(
        'error_sys_editor_unreadable', 'These settings arrived unreadable. Reload the page and try again.')


class _EditorDecoder(json.JSONDecoder):
    """Nesting too deep to read is bad JSON, both where the field cleans it and where it is drawn again."""

    def decode(self, text):
        try:
            return super().decode(text)
        except RecursionError as exc:
            raise json.JSONDecodeError('Nested too deeply', text, 0) from exc


class EditorJSONField(forms.JSONField):
    """The hidden field that an editor writes its JSON into."""

    widget = forms.HiddenInput
    default_error_messages = {'invalid': lazy(unreadable, str)()}

    def __init__(self, **kwargs):
        super().__init__(decoder=_EditorDecoder, **kwargs)


def json_object(value):
    """What an editor wrote into its hidden field, as a dict; nothing at all is an empty one."""
    if isinstance(value, dict):
        return value
    found = json_value(value) if value else {}
    if not isinstance(found, dict):
        raise ValidationError(unreadable())
    return showable(found)


class Prerendered:
    """A layout object for markup that is already rendered.

    Crispy's ``HTML`` compiles its content as a template, so markup holding stored
    values — a project's settings form — would have any ``{{ }}`` in them
    evaluated. This returns what ``build()`` produced, untouched.
    """

    def __init__(self, build):
        self.build = build

    def render(self, form, context, template_pack=None, **kwargs):
        return self.build() or ''


class SettingsBoundField(forms.BoundField):
    """Keeps the stored value of a control the page had locked.

    A locked control is never posted. Read as blank, saving a step with its
    switch off would clear everything the switch had greyed out.
    """

    @property
    def data(self):
        if self.name in self.form.locked_fields:
            return self.initial
        return super().data

    def value(self):
        if self.name in self.form.locked_fields:
            return self.field.prepare_value(self.initial)
        return super().value()


class SettingsStep(forms.Form):
    """One settings step: its fields as class attributes, and what these functions say about it.

    They run on the form that holds the step, so ``self`` is that form: ``self.context`` has the
    site's configuration, texts, languages and page lists, ``self.instance`` the stored row.
    """

    slug = ''
    # The English name, for a language without the text ``system_settings_<slug>``.
    title = ''
    css_class = ''

    def read(self, row):
        """The value each field starts from, as ``row`` holds it."""
        return {}

    def set_up(self):
        """Labels, help and choices of the fields; ``self.initial`` holds what every step read."""

    def draw(self):
        """The layout items of the step; only a form that is shown asks for them."""
        return []

    def step_data(self):
        """More of what ``_step_attrs()`` takes: ``reads`` and ``data_*``."""
        return {}

    def check(self, cleaned):
        """What several fields have to say together: ``self.add_error()``, or a change of ``cleaned``."""

    def pack(self, cleaned):
        """What the step saves, put together from its fields: ``{column: value}``.

        A column that ``STEP_KEYS`` gives the step whole is replaced; of a shared one only the
        keys of the step are named. A field that was refused is missing from ``cleaned``.
        """
        return {}

    def finish(self, values, row):
        """What a save does beside storing ``values``, such as taking in an uploaded image.

        ``row`` is the locked row that is written next. It is None for a preview, which must
        leave nothing behind.
        """


class SettingsFormBase:
    """What the form of one step and the form of all steps have in common."""

    bound_field_class = SettingsBoundField
    # The steps this form builds from their classes.
    step_classes = ()
    mode = 'modal'
    # The settings file of the first setup, when there is one.
    imported = None

    # The view hands the whole save over, so that the row lock spans it.
    handles_save = True
    refresh_parent = True
    extra_form_class = 'dlux-system-setup-form'
    # Closing the window with pending edits asks first.
    dlux_unsaved_guard = True
    # Why the save waits for the current password (settings_password.py).
    password_refusal = ''
    asks_password = True
    # Why nothing of this submission is taken (``refuse_window()``), as a text for the reader.
    window_refusal = ''

    # ── Fields ─────────────────────────────────────────────────────────────

    def _context_of(self, row):
        """What the steps read beside ``row``. Languages that were just sent count as the ones of the site."""
        posted = None
        if self.is_bound and 'languages' in self.fields and self.add_prefix('languages') in self.data:
            posted = json_value(self.data.get(self.add_prefix('languages')))
            posted = posted if isinstance(posted, dict) else {}
        return SettingsContext(row, request=self.request, mode=self.mode, posted_languages=posted)

    def _start_steps(self):
        """The fields of ``step_classes``, each with the value of the row, its texts and its choices."""
        self.context = self._context_of(self.instance)
        self._step_of = {name: step.slug for step in self.step_classes for name in step.base_fields}
        for step in self.step_classes:
            self.initial.update(step.read(self, self.instance))
        for step in self.step_classes:
            step.set_up(self)
        self._mark_nonvisual_fields()

    @property
    def field_steps(self):
        """The number of the step each field belongs to."""
        return {name: SETUP_STEP_INDEX[slug] for name, slug in self._step_of.items() if name in self.fields}

    def add_step_field(self, step, name, field):
        """A field of ``step`` that depends on the site, such as one for each language."""
        self.fields[name] = field
        self._step_of[name] = step.slug

    def text(self, key, default=''):
        return self.context.strings.get(key, default)

    def name_field(self, name, label, help_text=''):
        self.fields[name].label = label
        self.fields[name].help_text = help_text

    def offer(self, name, *options, attrs=None):
        """The choices of a selector, each as (value, icon, label, description).

        A short text in the place of the icon is shown as it is, and the description may be left out.
        """
        self.fields[name].choices = [(value, label) for value, _icon, label, *_ in options]
        _bind_choice_selector_widget(self.fields[name], DluxChoiceSelectorWidget(
            attrs=attrs, variant='toggle', option_meta={
                value: {
                    'icon' if icon.startswith('bi-') else 'surface_label': icon,
                    **({'description': description[0]} if description else {}),
                }
                for value, icon, _label, *description in options
            }))

    def lock_without_mail(self, *names):
        """Switches that send mail can be turned on once a test mail has arrived. One that is on
        can always be turned off, so it is never locked."""
        if self.context.mail_unlocked:
            return
        from ...utils import email_switch_on

        reason = self.text(
            'email_requires_test_tooltip',
            'Email is on, but no test email has succeeded with the current settings. '
            'Open Email Service and press Send test email.',
        ) if email_switch_on(normalize_email_config(self.instance.email_config)) else self.text(
            'email_requires_verification_tooltip',
            'Email is off. Turn it on under Email Service, then press Send test email.')
        for name in names:
            if self.initial.get(name) or not self._file_sets(name) and self.context.config.get(name):
                continue
            self.fields[name].disabled = True
            self.fields[name].dlux_lock_reason = reason

    def _mark_nonvisual_fields(self):
        for name in NONVISUAL_PREVIEW_FIELDS & set(self.fields):
            self.fields[name].dlux_preview = False
            self.fields[name].widget.attrs['data-dlux-preview'] = 'none'

    @cached_property
    def locked_fields(self):
        if not self.is_bound:
            return frozenset()
        names = str(self.data.get(LOCKED_FIELDS_KEY) or '').split(',')
        return frozenset(name for name in names if name in self.fields and self.add_prefix(name) not in self.data)

    def _clean_fields(self):
        """A locked setting keeps what is stored, also a value that is not on offer any more."""
        super()._clean_fields()
        for name in self.locked_fields & set(self._errors):
            del self._errors[name]
            self.cleaned_data[name] = self.get_initial_for_field(self.fields[name], name)

    def posted_or_stored(self, name):
        """What was sent, or the stored value when the page sent nothing at all under this name: an
        editor with nothing chosen. A form of all steps sends every one of them."""
        value = self.cleaned_data.get(name)
        if value or not self.single_step_mode or self.add_prefix(name) in self.data:
            return value
        return self.initial[name]

    def _file_sets(self, name):
        """Whether the setup's settings file holds this setting, so its value stands as it is."""
        return self.imported is not None and name in self.imported.settings

    # ── Markup ─────────────────────────────────────────────────────────────

    def step_div(self, step):
        index = SETUP_STEP_INDEX[step.slug]
        return Div(
            self._step_badge(self.context.strings, step.slug, step.title),
            *step.draw(self),
            **self._step_attrs(index, step.css_class, **step.step_data(self)),
        )

    def _step_badge(self, strings, slug, fallback):
        """The "Step N: Name" pill inside a wizard panel: the step's place in ``SETUP_STEPS`` and the
        name the nav and the Options tile show."""
        if self.mode != 'setup':
            return FinishedHTML('')
        number = SETUP_STEP_INDEX[slug] + 1
        label = strings.get(f'system_settings_{slug}', fallback)
        label = f"{strings.get('system_setup_step_prefix', 'Step')} {number}: {label}"
        return FinishedHTML(
            f"<div class='dlux-setup-step-badge mb-3'>"
            f"<span class='badge rounded-pill text-bg-primary'>{label}</span>"
            f"</div>"
        )

    @property
    def drawn_for(self):
        """Which step the window holds and with which controls."""
        return ' '.join(f"{step.slug}.{crc32(' '.join(sorted(step.base_fields)).encode()):08x}" for step in self.step_classes)

    @property
    def is_outdated(self):
        """Whether this comes from a window that was drawn for another step or before an update.

        One without a word about it is from a version that did not say so. Code that posts the
        fields itself has no token of a page and is taken as it is.
        """
        if not self.is_bound or not self.single_step_mode:
            return False
        drawn_for = self.data.get(DRAWN_FOR_KEY)
        return 'csrfmiddlewaretoken' in self.data if drawn_for is None else drawn_for != self.drawn_for

    # The steps that the mark was made for, where they are not the ones this form saves.
    _held_steps = None

    @property
    def held_mark(self):
        """The mark of what the steps held when the window was drawn.

        A refused form that is drawn again keeps the one it was sent with: what was typed into it
        still belongs to those values."""
        if self.mode == 'setup':
            return ''
        if self.is_bound:
            mark = str(self.data.get(HELD_KEY) or '')
            return mark if re.fullmatch(r'[0-9a-f.]{1,400}', mark) else ''
        return self.stored_mark

    @property
    def stored_mark(self):
        """The mark of what the steps hold now: after a save, for a window that stays open."""
        return settings_mark(self.instance, self._held_steps or self.saved_steps)

    def refuse_window(self):
        """Why nothing of this submission can be stored, as a text; ``''`` when it can.

        It comes from a window that was drawn before an update, or it would undo what was saved in
        the same steps since its window was drawn. Without a mark it is taken as it is: code that
        posts the fields has none. ``save()`` looks again, on the locked row.
        """
        return self._refuse_window(WINDOW_OUTDATED if self.is_outdated else self._undoes(self._row_as_read))

    def _refuse_window(self, refusal):
        self.window_refusal = self.text(refusal.message_key, refusal.message) if refusal else ''
        return self.window_refusal

    def _undoes(self, row):
        """The refusal when this submission would change what was saved on ``row`` since its window was drawn."""
        if self.mode == 'setup' or not self.is_bound or HELD_KEY not in self.data:
            return None
        changed = changed_since(self.data[HELD_KEY], row, self.saved_steps)
        if changed is None and self.saved_steps != tuple(STEP_KEYS):
            # Apply, in the window with every step, sends the mark of that window.
            of_all = changed_since(self.data[HELD_KEY], row, tuple(STEP_KEYS))
            if of_all is not None:
                self._held_steps = tuple(STEP_KEYS)
                return CHANGED_MEANWHILE if of_all else None
        if changed is None:
            return None if self._leaves(row) else WINDOW_OUTDATED
        return CHANGED_MEANWHILE if changed and not self._leaves(row, changed) else None

    def _leaves(self, row, names=None):
        """Whether ``row`` would hold the same after this save: under ``names``, or everywhere in the steps."""
        if self.files:
            return False
        # The save asks for the password, should it change something that needs it.
        self.asks_password = False
        if not self.is_valid():
            return False
        draft = copy_of_row(row)
        try:
            put_steps_on(draft, self.values_on(draft, commit=False), self.saved_keys, self._rule_context())
        except SettingsRefused:
            return False
        before, after = held_values(row, self.saved_steps), held_values(draft, self.saved_steps)
        return all(before[name] == after[name] for name in (before if names is None else names))

    def _step_css_class(self, index):
        shown = self.single_step_index if self.single_step_mode else 0
        return 'wizard-step' if index == shown else 'wizard-step d-none'

    def _step_attrs(self, index, css_class='', reads=(), **data):
        """What the ``Div`` of a step needs: its classes, its slug and its number.

        ``reads`` holds the switches of other steps that this step's script asks for, as they are
        stored: ``{field name: on or off}``. They are written on it (``data-<field-name>``), for a
        form without those steps; where the form holds them the script reads the live controls
        (``readOtherStepSwitch()`` in setup/js/dom.js)."""
        stored = {f'data_{name}': 'true' if on else 'false' for name, on in dict(reads).items()}
        return {
            'css_class': f'{self._step_css_class(index)} {css_class}'.strip(),
            'data_dlux_setup_step': SETUP_STEP_SLUGS[index],
            'data_dlux_setup_step_index': index,
            **stored,
            **data,
        }

    def _needs_switch(self, switch, css_class):
        """What a ``Div`` needs to be greyed out while ``switch`` is off: `startSwitchDependent()` in setup/js/shell.js."""
        on = _boolean_field_checked(self, switch)
        return {
            'css_class': f"{css_class} dlux-dependent-settings{'' if on else ' is-disabled'}".strip(),
            'data_settings_needs_switch': switch,
            'aria_disabled': 'false' if on else 'true',
        }

    def _heading(self, title):
        return FinishedHTML(f"<h6 class='fw-bold my-3'>{title}</h6>")

    def _heading_with_eye(self, title, target):
        """A section title with the preview of what the section is about."""
        return FinishedHTML(
            "<h6 class='fw-bold my-3 dlux-settings-section-title'>"
            f"<span>{title}</span>{self._preview_eye(self.context.strings, target)}</h6>")

    def _needs(self, on, css_class, **data):
        """What a ``Div`` needs that a script of its own greys out: open while ``on``."""
        return {
            'css_class': f"{css_class} dlux-dependent-settings{'' if on else ' is-disabled'}",
            'aria_disabled': 'false' if on else 'true',
            **data,
        }

    def _shown_while(self, shown, css_class, **data):
        """What a ``Div`` needs that is there only for one choice."""
        return {
            'css_class': f"{css_class}{'' if shown else ' d-none'}",
            'aria_hidden': 'false' if shown else 'true',
            **data,
        }

    def _preview_eye(self, strings, target):
        """A section's own preview: opens a real page rendered with the unsaved form."""
        label = strings.get('preview_section_eye', 'Preview this section')
        return (
            "<button type='button' class='dlux-preview-eye' "
            f"data-dlux-preview-target='{target}' aria-label=\"{label}\" title=\"{label}\">"
            "<i class='bi bi-eye' aria-hidden='true'></i></button>"
        )

    def _preview_button(self, strings):
        label = strings.get('btn_preview', 'Preview')
        unavailable = strings.get('preview_unavailable', 'Preview is not available for this step.')
        return (
            "<button type='button' class='btn btn-outline-primary rounded-pill px-4 "
            "dlux-btn-preview' data-dlux-system-settings-preview "
            f"data-preview-unavailable-label=\"{unavailable}\" "
            f"aria-label=\"{label}\"><i class='bi bi-eye me-1' aria-hidden='true'></i>{label}</button>"
        )

    def _save_actions(self, strings):
        """The buttons of a window with one step."""
        return FormActions(
            FinishedHTML(
                "<div class='d-flex flex-wrap justify-content-end align-items-center gap-2 mt-4 "
                f"dlux-setup-wizard-actions' dir='{_get_ui_direction()}'>"
            ),
            SaveRefusal(strings),
            FinishedHTML(
                f"{self._preview_button(strings)}"
                "<button type='submit' name='submit' class='btn btn-primary px-5 rounded-pill fw-bold dlux-btn-submit'>"
                f"{strings.get('btn_save', 'Save')}</button>"
                "</div>"
            ),
        )

    @cached_property
    def helper(self):
        """Drawn when it is asked for: a submission that is saved shows nothing."""
        helper = FormHelper()
        helper.form_tag = False
        try:
            helper.layout = self._window()
        except AttributeError as error:
            # Crispy asks with getattr() and would show the bare fields instead.
            raise RuntimeError(f'The settings steps {self.saved_steps} cannot be drawn: {error}') from error
        return helper

    def _below_the_steps(self):
        """What follows the steps: the buttons of a window."""
        return [self._save_actions(self.context.strings)]

    @worked_out_once()
    def _window(self):
        # Read without asking for a validation: the page is drawn after it, or for no submission.
        refused = ' '.join(name for name in self._errors or () if name in self.fields)
        refused = f" data-dlux-refused-fields='{refused}'" if self._errors else ''
        held = self.held_mark
        return group_step_sections(Layout(
            FinishedHTML(f"<div class='dlux-system-settings-shell mode-{self.mode}'{refused}>"),
            FinishedHTML(f"<input type='hidden' name='{DRAWN_FOR_KEY}' value='{self.drawn_for}'>" if self.single_step_mode else ''),
            # Not an edit, and a browser that loads the page again must not put the old one back.
            FinishedHTML(f"<input type='hidden' name='{HELD_KEY}' value='{held}' autocomplete='off' data-dlux-unsaved-ignore>" if held else ''),
            *(self.step_div(step) for step in self.step_classes),
            *self._below_the_steps(),
            FinishedHTML('</div>'),
        ))

    # ── The rules between steps ────────────────────────────────────────────

    @property
    def saved_steps(self):
        """The slugs of the steps this form saves."""
        return tuple(step.slug for step in self.step_classes)

    def clean(self):
        cleaned = super().clean()
        self._pack_steps(cleaned)
        self._ask_the_rules(cleaned)
        return cleaned

    def _pack_steps(self, cleaned):
        for step in self.step_classes:
            step.check(self, cleaned)
        self._packed = {step.slug: step.pack(self, cleaned) for step in self.step_classes}

    def _put_steps_on(self, row):
        for slug, packed in self._packed.items():
            for key in STEP_KEYS[slug]:
                column, *path = key
                if column not in packed:
                    continue
                if not path:
                    setattr(row, column, packed[column])
                    continue
                # Of a shared column only what the step names; the rest stays as the row has it.
                value, found = value_at(packed[column], path)
                if found:
                    set_key(row, key, value)
        return row

    def _proposed_row(self, cleaned):
        """The row as this save would leave it, for the rules."""
        return self._put_steps_on(copy_of_row(self.instance))

    def _rule_context(self):
        return RuleContext(
            steps=frozenset(self.saved_steps),
            mail_ready=self._mail_ready,
            setup=self.mode == 'setup',
            locked=self.locked_fields,
            before=self.instance,
            from_file=frozenset(name for name in ('notification_config',) if self._file_sets(name)),
        )

    def _mail_ready(self, email_config):
        from ...utils import get_email_service_status

        config = normalize_email_config(email_config)
        backend = getattr(settings, 'EMAIL_BACKEND', 'django.core.mail.backends.smtp.EmailBackend')
        local_backends = {
            'django.core.mail.backends.console.EmailBackend',
            'django.core.mail.backends.locmem.EmailBackend',
            'django.core.mail.backends.filebased.EmailBackend',
        }
        if backend in local_backends and getattr(settings, 'DEBUG', False):
            return True
        return bool(get_email_service_status(email_config=config).get('available'))

    def _ask_the_rules(self, cleaned):
        """The last part of ``clean()``: what the rules change and refuse, then the password question."""
        from ..settings_password import clean_settings_password

        proposed = self._proposed_row(cleaned)
        outcome = run_rules(proposed, self._rule_context())
        for key, value in outcome.changes.items():
            set_key(proposed, key, value)
            self._show_rule_change(cleaned, key, value)
        self._add_refusals(outcome.refusals)
        # It asks only when nothing else stops the save.
        clean_settings_password(self, proposed, cleaned)

    def _show_rule_change(self, cleaned, key, value):
        """What a rule changed, under the name of the control that shows it."""
        if key == ('typography_config', 'default_fonts'):
            cleaned['default_fonts'] = value
        elif key[0] == 'notification_config':
            cleaned[f'notification_email_{key[-1]}'] = value
            stored = cleaned.get('notification_config') or {}
            cleaned['notification_config'] = {**stored, 'email': {**(stored.get('email') or {}), key[-1]: value}}
        else:
            cleaned[key[0]] = value

    def _add_refusals(self, refusals):
        for refusal in refusals:
            self.add_error(refusal.field, self.text(refusal.message_key, refusal.message))

    # ── Saving ─────────────────────────────────────────────────────────────

    @property
    def saved_keys(self):
        return keys_of(self.saved_steps)

    def values_on(self, row, commit=True):
        """An object that holds what this form saves, for the locked ``row``. ``commit`` is False for a preview."""
        values = self._put_steps_on(copy_of_row(row))
        for step in self.step_classes:
            step.finish(self, values, row if commit else None)
        return values

    def _values_for(self, row):
        """What this form holds for the locked ``row``.

        Values nobody typed (a secret left blank, a locked switch) come from the row the form
        read. If another request saved the same step since, the submission is read again on ``row``.
        """
        newer = step_keys_signature(row, self.saved_steps) != step_keys_signature(self._row_as_read, self.saved_steps)
        if newer:
            self._read_again(row)
        if self._refuse_window(self._undoes(row)) or newer and not self.is_valid():
            raise SettingsRefused()
        return self.values_on(row)

    def _read_again(self, row):
        self.instance = self._row_as_read = copy_of_row(row)
        self.context = self._context_of(self.instance)
        for step in self.step_classes:
            self.initial.update(step.read(self, self.instance))
        # A bound field keeps the initial value it was asked for first.
        self._bound_fields_cache.clear()
        self._errors = None
        # The save asks, once it knows what changes on the locked row.
        self.asks_password = False

    def save(self, commit=True):
        """Put the settings of this form's steps on the row as it is now (``dlux.system.settings_save``).

        Without ``commit`` nothing is stored: the instance is left as the save would leave the row.
        """
        if not commit:
            draft = copy_of_row(self._row_as_read)
            columns = put_steps_on(draft, self.values_on(draft, commit=False), self.saved_keys, self._rule_context())
            for column in set(columns) & set(MIRRORS):
                write_mirrors(draft, column)
            copy_columns(self.instance, draft)
            return self.instance

        from ...middleware import get_current_request
        from ..settings_password import PasswordQuestion

        request = self.request or get_current_request()
        try:
            row = save_settings(
                self._values_for, keys=self.saved_keys, context=self._rule_context(),
                person=getattr(request, 'user', None) or self._user, password=PasswordQuestion(request),
            )
        except SettingsRefused as refused:
            self.password_refusal = refused.password
            if refused.password:
                raise ValidationError(own_password_message(refused.password)) from None
            if self.window_refusal:
                self.add_error(None, self.window_refusal)
            self._add_refusals(refused.refusals)
            raise ValidationError(self.errors.as_text()) from None
        copy_columns(self.instance, row)
        self.instance._state.adding = False
        self.instance._remember_table_configs()
        return self.instance


class SettingsStepForm(SettingsFormBase, forms.Form):
    """A settings form that holds only the steps of ``step_classes``: one, for a settings window.

    ``settings_step_form(slug)`` makes the class for a step.
    """

    single_step_mode = True

    @worked_out_once()
    def __init__(self, data=None, files=None, *, instance=None, request=None, user=None, **kwargs):
        self.request = request
        self._user = user
        self.instance = self._stored_row() if instance is None else instance
        super().__init__(data, files, **kwargs)
        if self.is_bound and self.instance.pk:
            self.instance.refresh_from_db()
        # What the values that nobody typed are taken from, to tell another save of the same step.
        self._row_as_read = copy_of_row(self.instance)
        self._start_steps()

    @staticmethod
    def _stored_row():
        from django.apps import apps

        return apps.get_model('dlux', 'SystemSettings').load()

    @property
    def single_step_index(self):
        return SETUP_STEP_INDEX[self.step_classes[0].slug]

