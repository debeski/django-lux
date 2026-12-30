"""OCR's Extra Features controls and save policy (``extra_config['ocr']``)."""

from crispy_forms.layout import Div, Field, Row
from django import forms
from django.urls import reverse
from django.utils.html import escape

from .. import ocr
from ..ocr import CONFIG_KEY, MODES, available, normalize_ocr_config
from ..utils.markup import FinishedHTML
from ..widgets import DluxChoiceSelectorWidget, DluxMultipleChoiceSelectorWidget
from .builders import _bind_choice_selector_widget, _boolean_field_checked, build_settings_toggle_field

FIELDS = ('enabled', 'auto_on_save', 'search', 'mode', 'service_url', 'timeout', 'max_file_mb', 'threads',
          'background_enabled', 'background_interval', 'background_batch_size', 'background_queue_limit', 'automatic_models')
MODE_ICONS = {'auto': 'bi-layers-half', 'ocr': 'bi-eye'}
LABELS = {
    'enabled': ('form_sys_ocr_enabled', 'Enable OCR'),
    'auto_on_save': ('form_sys_ocr_auto_on_save', 'Read new and replaced files automatically'),
    'search': ('form_sys_ocr_search', 'Include extracted text in search'),
    'mode': ('form_sys_ocr_mode', 'Reading mode'),
    'service_url': ('form_sys_ocr_service_url', 'OCR service address'),
    'timeout': ('form_sys_ocr_timeout', 'Time limit per file (seconds)'),
    'max_file_mb': ('form_sys_ocr_max_file_mb', 'Largest file (MB)'),
    'threads': ('form_sys_ocr_threads', 'CPU threads per file'),
    'background_enabled': ('form_sys_ocr_background_enabled', 'Read older files in the background'),
    'background_interval': ('form_sys_ocr_background_interval', 'Background scan interval (seconds)'),
    'background_batch_size': ('form_sys_ocr_background_batch_size', 'Files queued per background scan'),
    'background_queue_limit': ('form_sys_ocr_background_queue_limit', 'Pause catch-up at this many active files'),
    'automatic_models': ('form_sys_ocr_automatic_models', 'Models included in automatic OCR'),
}
MODE_LABELS = {
    'auto': ('ocr_mode_auto', 'Use the PDF text layer when sound, OCR the rest'),
    'ocr': ('ocr_mode_ocr', 'Always OCR every page'),
}


class OcrFields(forms.Form):
    """The fields of this section, for the step that shows it."""

    ocr_enabled = forms.BooleanField(required=False)
    ocr_auto_on_save = forms.BooleanField(required=False)
    ocr_search = forms.BooleanField(required=False)
    ocr_background_enabled = forms.BooleanField(required=False)
    ocr_background_interval = forms.IntegerField(required=False, min_value=60, max_value=86400)
    ocr_background_batch_size = forms.IntegerField(required=False, min_value=1, max_value=100)
    ocr_background_queue_limit = forms.IntegerField(required=False, min_value=1, max_value=1000)
    ocr_automatic_models = forms.MultipleChoiceField(required=False)
    ocr_mode = forms.ChoiceField(required=False)
    ocr_service_url = forms.RegexField(
        required=False, max_length=200, regex=r'^https?://[^\s/]+(:\d+)?/?$',
        widget=forms.TextInput(attrs={'dir': 'ltr', 'spellcheck': 'false'}))
    ocr_timeout = forms.IntegerField(required=False, min_value=30, max_value=7200)
    ocr_max_file_mb = forms.IntegerField(required=False, min_value=1, max_value=512)
    ocr_threads = forms.IntegerField(required=False, min_value=1, max_value=16)
    # Confirms a change of `ocr_enabled`, which starts or stops the ocr service; never stored.
    ocr_current_password = forms.CharField(
        required=False, strip=False,
        widget=forms.PasswordInput(render_value=False, attrs={'autocomplete': 'current-password'}))


def _ocr_models():
    from ..files.specs import registered_document_files

    return {spec.model._meta.label_lower: spec.model for spec in registered_document_files() if spec.ocr}


def read_ocr(row):
    config = normalize_ocr_config((row.extra_config or {}).get(CONFIG_KEY))
    models = _ocr_models()
    return {
        **{f'ocr_{key}': config[key] for key in FIELDS},
        'ocr_automatic_models': list(models) if config['automatic_models'] is None else [
            key for key in config['automatic_models'] if key in models],
    }


def configure_ocr_fields(form, strings):
    config = normalize_ocr_config((form.instance.extra_config or {}).get(CONFIG_KEY))
    for key in FIELDS:
        form.fields['ocr_' + key].label = strings.get(*LABELS[key])
    choices = [(mode, strings.get(*MODE_LABELS[mode])) for mode in MODES]
    form.fields['ocr_mode'].choices = choices
    _bind_choice_selector_widget(
        form.fields['ocr_mode'],
        DluxChoiceSelectorWidget(choices=choices, variant='toggle', option_meta={k: {'icon': v} for k, v in MODE_ICONS.items()}),
    )
    form.fields['ocr_enabled'].help_text = strings.get(
        'help_sys_ocr_enabled',
        "Reads the text of registered document files with the stack's ocr service. Saving a change here also starts or stops that service.",
    )
    if not available(config):
        form.fields['ocr_enabled'].disabled = True
        form.fields['ocr_enabled'].help_text = strings.get(
            'ocr_engine_missing',
            'Unavailable: this project image does not include the OCR engine. Add django-lux[ocr] to the '
            'project requirements and rebuild the image.')
    from ..utils.activity_log import translate_activity_log_model_name
    models = _ocr_models()
    choices = []
    for key, model in sorted(models.items()):
        label = translate_activity_log_model_name(key, strings)
        choices.append((key, str(model._meta.verbose_name_plural) if label == key else label))
    form.fields['ocr_automatic_models'].choices = choices
    _bind_choice_selector_widget(form.fields['ocr_automatic_models'], DluxMultipleChoiceSelectorWidget(choices=choices, variant='card', searchable=True))
    form.fields['ocr_automatic_models'].help_text = strings.get('help_sys_ocr_automatic_models', 'Excluded models receive no automatic or background OCR. Manual Run OCR remains available. With every model selected, models added later are included too.')
    form.fields['ocr_background_enabled'].help_text = strings.get('help_sys_ocr_background_enabled', 'Catch up on older files that have no OCR result. Finished and failed files are skipped; manual reads take priority.')
    form.fields['ocr_current_password'].label = strings.get('form_sys_ocr_current_password', 'Current password')
    form.fields['ocr_current_password'].help_text = strings.get(
        'help_sys_ocr_current_password',
        'Needed only when you turn OCR on or off: saving then starts or stops the ocr service through Composer.',
    )


def _stored_enabled(form):
    extra = form.instance.extra_config
    if getattr(form, 'imported', None) is not None:
        # The row carries the file already; what runs is what the stored one says.
        extra = type(form.instance)._default_manager.filter(pk=form.instance.pk).values_list('extra_config', flat=True).first()
    return normalize_ocr_config((extra or {}).get(CONFIG_KEY))['enabled']


def clean_ocr(form, cleaned):
    """A changed Enable OCR switch needs the current password: saving it starts or stops the ocr service."""
    from ..translations import get_strings
    from ..ocr.control import operation_for
    from ..ocr import valid_service_url

    form._ocr_service_operation = ''
    if cleaned.get('ocr_service_url') and not valid_service_url(cleaned['ocr_service_url']):
        form.add_error('ocr_service_url', get_strings().get('ocr_service_internal_only', 'Use an internal service name or a private LAN address.'))
    if 'ocr_enabled' not in cleaned or form.fields['ocr_enabled'].disabled:
        return
    if bool(cleaned.get('ocr_enabled')) == _stored_enabled(form):
        return
    strings = get_strings()
    request = getattr(form, 'request', None)
    user = getattr(request, 'user', None) or getattr(form, '_user', None)
    if not user or not getattr(user, 'is_superuser', False):
        form.add_error('ocr_enabled', strings.get('permission_denied', 'Permission denied.'))
        return
    if getattr(form, 'is_preview', False):
        return
    from ..guards import own_password_message, own_password_refusal

    if refusal := own_password_refusal(request, cleaned.get('ocr_current_password'), user, allow_recent=True):
        form.add_error('ocr_current_password', own_password_message(refusal))
        return
    form._ocr_service_operation = operation_for(bool(cleaned.get('ocr_enabled')))


def _service_status(strings, enabled):
    from ..ocr.client import service_health
    from ..ocr.control import service_status

    lines = []
    if enabled:
        health = service_health()
        if health:
            text = strings.get('ocr_service_connected', 'Service connected: {engine} {version}').format(
                engine=health.get('engine', ''), version=health.get('engine_version', ''))
            lines.append(('text-success', text))
        else:
            lines.append(('dlux-warning-text', strings.get('ocr_service_unreachable', 'The OCR service does not answer at the configured address.')))
    status = service_status()
    if status:
        start = status['operation'] == 'service-start'
        if status['state'] == 'unavailable':
            lines.append(('dlux-warning-text', status['message']))
        elif status['state'] in ('queued', 'running'):
            lines.append(('text-body-secondary', strings.get('ocr_service_start_requested', 'Starting the ocr service through Composer.') if start
                          else strings.get('ocr_service_stop_requested', 'Stopping the ocr service through Composer.')))
        elif status['state'] == 'completed':
            lines.append(('text-success', strings.get('ocr_service_started', 'Composer started the ocr service.') if start
                          else strings.get('ocr_service_stopped', 'Composer stopped the ocr service.')))
        else:
            lines.append(('text-danger', strings.get('ocr_service_request_failed', 'Composer could not change the ocr service: {error}').format(error=status['message'])))
    return ''.join(f"<p class='small {css} mb-2' role='status'>{escape(text)}</p>" for css, text in lines)


def ocr_settings_layout(form, strings):
    panel_url = reverse('dlux_operations_panel')
    status = _service_status(strings, _stored_enabled(form))
    from django.core.cache import cache
    from ..ocr.background import STATE_KEY
    background = cache.get(STATE_KEY)
    if background and normalize_ocr_config((form.instance.extra_config or {}).get(CONFIG_KEY))['background_enabled']:
        states = {
            'idle': strings.get('ocr_background_state_idle', 'Idle'),
            'queued': strings.get('ocr_background_state_queued', 'Files queued'),
            'paused_queue': strings.get('ocr_background_state_paused_queue', 'Paused: OCR queue is busy'),
            'paused_service': strings.get('ocr_background_state_paused_service', 'Paused: OCR service is unavailable'),
        }
        label = states.get(background.get('state'), states['idle'])
        text = strings.get('ocr_background_progress', 'Background: {state}. Last scan: {scanned} checked, {queued} queued.').format(
            state=label, scanned=background.get('scanned', 0), queued=background.get('queued', 0))
        status += f"<p class='small text-body-secondary mb-2' role='status'>{escape(text)}</p>"
    # Everything OCR does waits on Enable OCR, so ocr/js/settings.js greys it out
    # with the shared dependent tooltip while the switch is off. The password and
    # the Operations panel stay outside: turning OCR on needs them. The class only
    # covers the first paint; the controls are never disabled server-side, which
    # would keep them greyed after the switch comes back on.
    # Without the engine in this image the service address decides whether OCR can
    # run at all, so it stays out of the greyed section, and the switch is locked
    # until another address is saved.
    remote_only = not ocr.engine_installed()
    locked = not available(normalize_ocr_config((form.instance.extra_config or {}).get(CONFIG_KEY)))
    live = _boolean_field_checked(form, 'ocr_enabled') and not locked
    dependent_class = 'dlux-dependent-settings' + ('' if live else ' is-disabled')
    service_url = Div(Field('ocr_service_url'), css_class='col-12')
    return Div(
        FinishedHTML('<h6 class="fw-bold my-3">' + escape(strings.get('ocr_settings_title', 'OCR text extraction')) + '</h6>'),
        build_settings_toggle_field(form, 'ocr_enabled', css_class='col-12'),
        Div(
            FinishedHTML(status),
            *([service_url] if remote_only else []),
            Div(
                Row(
                    build_settings_toggle_field(form, 'ocr_auto_on_save', css_class='col-12 col-lg-6'),
                    build_settings_toggle_field(form, 'ocr_search', css_class='col-12 col-lg-6'),
                    build_settings_toggle_field(form, 'ocr_background_enabled', css_class='col-12'),
                    css_class='g-3 mb-3',
                ),
                Field('ocr_mode'),
                Field('ocr_automatic_models'),
                Row(
                    Div(Field('ocr_background_interval'), css_class='col-12 col-lg-4'),
                    Div(Field('ocr_background_batch_size'), css_class='col-12 col-lg-4'),
                    Div(Field('ocr_background_queue_limit'), css_class='col-12 col-lg-4'),
                    Div(Field('ocr_timeout'), css_class='col-12 col-lg-4'),
                    Div(Field('ocr_max_file_mb'), css_class='col-12 col-lg-4'),
                    Div(Field('ocr_threads'), css_class='col-12 col-lg-4'),
                    css_class='g-3 mb-3',
                ),
                *([] if remote_only else [service_url]),
                css_class=dependent_class,
                **{'data-ocr-dependent': ''},
            ),
            Field('ocr_current_password'),
            FinishedHTML(
                "<div class='dlux-settings-block'>"
                f"<button type='button' class='btn btn-outline-primary rounded-pill px-4' data-dynamic-modal='{panel_url}'"
                f" data-modal-title=\"{escape(strings.get('dlux_ops_panel_title', 'Operations'))}\">"
                f"<i class='bi bi-hdd-stack me-1'></i> {escape(strings.get('ocr_manage_service', 'Open the Operations panel'))}</button>"
                f"<div class='form-text'>{escape(strings.get('ocr_manage_service_help', 'The ocr service is listed in the Operations panel with the other auxiliary services.'))}</div>"
                "</div>"
            ),
        ),
        **{
            'data-ocr-settings': '',
            **({'data-ocr-locked-reason': str(form.fields['ocr_enabled'].help_text)} if locked else {}),
            'data-ocr-initial-enabled': 'true' if _stored_enabled(form) else 'false',
            'data-ocr-confirm-title': strings.get('ocr_settings_title', 'OCR text extraction'),
            'data-ocr-confirm-description': strings.get('ocr_switch_confirm', 'Saving this starts or stops the ocr service through Composer.'),
        },
    )


def apply_ocr(form, instance):
    if 'ocr_enabled' not in form.cleaned_data:
        return
    extra = dict(instance.extra_config or {})
    stored = extra.get(CONFIG_KEY)
    config = normalize_ocr_config(stored)
    locked = not available(config)
    config['enabled'] = bool(form.cleaned_data.get('ocr_enabled'))
    # With OCR off, or no engine to run it, its other controls are disabled and
    # never posted, so the stored options stay as they were instead of reading
    # as cleared. Without the engine in this image the service address is always
    # posted, so a wrong one can be corrected with OCR off.
    if not ocr.engine_installed():
        config['service_url'] = form.cleaned_data.get('ocr_service_url') or config['service_url']
    if config['enabled'] and not locked:
        for key in FIELDS:
            value = form.cleaned_data.get('ocr_' + key)
            if key != 'enabled' and value not in (None, ''):
                config[key] = value
        for key in ('auto_on_save', 'search', 'background_enabled'):
            config[key] = bool(form.cleaned_data.get('ocr_' + key))
        offered = set(_ocr_models())
        # Every model ticked means all of them, so one registered later is read too.
        if offered and offered <= set(form.cleaned_data.get('ocr_automatic_models') or ()):
            config['automatic_models'] = None
    extra[CONFIG_KEY] = {**(stored if isinstance(stored, dict) else {}), **normalize_ocr_config(config)}
    instance.extra_config = extra
    operation = getattr(form, '_ocr_service_operation', '')
    request = getattr(form, 'request', None)
    if operation and request is not None:
        # Sent by dlux.ocr.control.settings_saved only when this row is really
        # written: Preview builds the same instance and never saves it.
        instance._dlux_ocr_service_request = (request, operation)
