"""SystemSettingsForm: every settings step in one form, for the first setup.

The steps and what a settings form does with them are in ``settings_steps``; a settings window
has a form of its own step from there. A project that extends this form and gives it to its own
view of the window gets it for every window, holding only the step in the address.
"""

from crispy_forms.bootstrap import FormActions
from django import forms
from django.apps import apps

from ..middleware import worked_out_once
from ..system.constants import SETUP_STEP_COUNT
from ..system.settings_keys import MIRRORS, SETUP_KEYS, copy_of_row, write_mirrors
from ..utils.markup import FinishedHTML
from .builders import _build_file_widget, _get_ui_direction
from .settings_steps import STEPS, SettingsFormBase
from .settings_steps.base import Prerendered
from .settings_steps.email import EMAIL_CONNECTION_FIELDS  # noqa: F401  (part of dlux.forms)


class SystemSettingsForm(*STEPS, SettingsFormBase, forms.ModelForm):
    # Setup only: read by the view, never saved.
    settings_import_file = forms.FileField(required=False)

    step_classes = STEPS
    single_step_mode = False
    single_step_index = None

    class Meta:
        model = apps.get_model('dlux', 'SystemSettings')
        # The steps read the row and put their settings on it themselves.
        fields = ()

    @worked_out_once()
    def __init__(self, *args, request=None, user=None, mode='modal', setup_extra_step=None, step=None,
                 imported=None, **kwargs):
        self.request = request
        self._user = user
        self.mode = mode
        # Setup only: a callable returning the Project settings step's markup.
        self.setup_extra_step = setup_extra_step
        # Setup only: the settings file ``instance`` already carries (``id``, ``filename`` and ``settings``).
        self.imported = imported
        super().__init__(*args, **kwargs)
        if self.is_bound and mode != 'setup' and self.instance.pk:
            self.instance.refresh_from_db()
        # What the values that nobody typed are taken from, to tell another save of the same step.
        self._row_as_read = copy_of_row(self.instance) if self.is_bound and mode != 'setup' else None
        self._keep_one_step(step)
        self.order_fields(name for step in self.step_classes for name in step.base_fields)
        self._start_steps()
        self._name_settings_file()

    def _keep_one_step(self, number):
        """The window of a project's own form shows the step of its address and holds no other."""
        if self.mode == 'setup':
            return
        if number is None and self.request is not None:
            number = self.request.GET.get('step')
        try:
            number = int(number)
        except (TypeError, ValueError):
            return
        if number not in range(SETUP_STEP_COUNT):
            return
        self.single_step_mode, self.single_step_index = True, number
        self.step_classes = STEPS[number:number + 1]
        for step in STEPS:
            if step not in self.step_classes:
                for name in step.base_fields:
                    del self.fields[name]

    def _name_settings_file(self):
        field = self.fields['settings_import_file']
        self.name_field(
            'settings_import_file', self.text('form_sys_import_config', 'Import system setup file'),
            self.text('help_sys_import_config',
                      'Optional: choose a Dlux-exported JSON setup file. It fills in every step and replaces what you '
                      'entered before, so choose it first.'))
        field.widget = _build_file_widget(
            attrs={'accept': 'application/json,.json', 'data-settings-import-file': 'true'}, field_label=field.label)

    def _below_the_steps(self):
        if self.single_step_mode:
            return super()._below_the_steps()
        return [*self._setup_extra_steps(), self._wizard_actions()]

    def _setup_extra_steps(self):
        """Steps the setup view adds after Dlux's own (the Project settings step).

        Setup only, and always last, so no Dlux step changes its number: the windows
        name a step by it and would otherwise open the wrong one.
        """
        if self.mode != 'setup' or not callable(self.setup_extra_step):
            return []
        return [Prerendered(self.setup_extra_step)]

    def _wizard_actions(self):
        text = self.text
        return FormActions(FinishedHTML(
            "<div class='d-flex flex-wrap justify-content-end align-items-center gap-2 mt-4 dlux-setup-wizard-actions' "
            f"dir='{_get_ui_direction()}'>"
            "<button type='button' class='btn btn-outline-secondary rounded-pill px-4 dlux-btn-prev'>"
            f"{text('btn_prev', 'Previous')}</button>"
            f"{self._preview_button(self.context.strings)}"
            "<button type='button' class='btn btn-outline-primary rounded-pill px-4 dlux-btn-next'>"
            f"{text('btn_next', 'Next')}</button>"
            "<button type='submit' name='submit' class='btn btn-primary px-5 rounded-pill fw-bold dlux-btn-submit'>"
            f"{text('btn_save', 'Save')}</button>"
            "</div>"))

    def _post_clean(self):
        """Nothing to copy onto the row here, and what it holds of another step stops no save."""

    def _pack_steps(self, cleaned):
        super()._pack_steps(cleaned)
        # Whole columns too, for a project that reads them in its own clean().
        proposed = self._proposed_row(cleaned)
        cleaned.update({
            column: getattr(proposed, column) for packed in self._packed.values() for column in packed})

    # ── Saving ─────────────────────────────────────────────────────────────

    @property
    def saved_keys(self):
        if self.mode == 'setup':
            return SETUP_KEYS
        return super().saved_keys + (() if self.single_step_mode else (('is_configured',),))

    def values_on(self, row, commit=True):
        # The first setup writes everything, with what a settings file and the project's own
        # settings brought to the row that is not saved yet.
        values = super().values_on(self.instance if self.mode == 'setup' else row, commit)
        values.is_configured = True
        return values

    def _values_for(self, row):
        return self.values_on(row) if self.mode == 'setup' else super()._values_for(row)

    def save(self, commit=True):
        if commit or self._row_as_read is not None:
            return super().save(commit)
        self.instance = self.values_on(self.instance, commit=False)
        for column in MIRRORS:
            write_mirrors(self.instance, column)
        return self.instance

    def imported_secrets(self):
        """What a settings file never carries and setup asks for, while the server lets it be typed."""
        from ..system.weather import normalize_weather_config
        from ..weather import api_key
        from .signin import missing_secrets

        text = self.text
        email = text('system_settings_email', 'Email Service')
        security = text('system_settings_security', 'Access & Security')
        found = [('', 'email_config_password', email)]
        found += [(switch, field, security) for switch, field in missing_secrets(self)]
        if not api_key(normalize_weather_config((self.instance.extra_config or {}).get('weather'))):
            found.append(('weather_enabled', 'weather_api_key', text('system_settings_extras', 'Extra Features')))
        return [
            {'switch': switch, 'field': field, 'label': self.fields[field].label, 'step': step}
            for switch, field, step in found
            if not self.fields[field].disabled and not (switch and self.fields[switch].disabled)
        ]
