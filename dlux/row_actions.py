"""The default row actions of every DjangoLux table."""

from django.urls import reverse

from .framework_tables import is_framework_table


def _record_name(table, record):
    if hasattr(table, 'get_dlux_record_name'):
        return table.get_dlux_record_name(record)
    if hasattr(record, 'get_full_name'):
        value = record.get_full_name() or ''
        if value:
            return value
    return str(record)


def _model_name(table, model):
    if hasattr(table, 'get_dlux_model_name'):
        return table.get_dlux_model_name()
    if getattr(table, 'model_name', None):
        return table.model_name
    if model is not None:
        return model._meta.model_name
    return ''


def build_default_actions(table, record):
    """View, Edit and Delete of one table row, as the row menu's JSON describes them."""
    model = getattr(getattr(table, '_meta', None), 'model', None)
    if model is None or getattr(record, 'pk', None) is None:
        return []

    app_label = model._meta.app_label
    model_name = model._meta.model_name
    payload = {
        'app': app_label,
        'model': _model_name(table, model),
        'id': record.pk,
        'name': _record_name(table, record),
    }
    manager_url = getattr(table, 'dlux_modal_manager_url', '')
    if manager_url:
        payload['delete_url'] = reverse('modal_delete', args=[app_label, model._meta.object_name, record.pk])
    section_action = bool(getattr(table, 'dlux_section_actions', False))

    # A table drawn inside a stacked manager modal addresses its own surfaces, so
    # a row opens the record in the modal it is already in rather than through the
    # record-event fallback, which navigates the page behind it.
    if manager_url:
        view_action = {
            'label': 'view_label',
            'icon': 'bi bi-eye',
            'type': 'event',
            'event': 'dlux:dynamic_modal:open',
            'data': {'url': f"{manager_url}?id={record.pk}&action=view", 'title': payload['name']},
            'dblclick': True,
        }
        edit_action = {
            'label': 'edit_label',
            'icon': 'bi bi-pencil',
            'type': 'event',
            'event': 'dlux:dynamic_modal:open',
            'data': {'url': f"{manager_url}?id={record.pk}", 'title': payload['name']},
            'permissions': [f"{app_label}.change_{model_name}"],
        }
    else:
        view_action = {
            'label': 'view_label',
            'icon': 'bi bi-eye',
            'type': 'event',
            'event': 'dlux:record:view',
            'data': payload,
            'dblclick': True,
        }
        edit_action = {
            'label': 'edit_label',
            'icon': 'bi bi-pencil',
            'type': 'event',
            'event': 'dlux:record:edit',
            'data': payload,
            'permissions': [f"{app_label}.change_{model_name}"],
        }
    if section_action:
        edit_action['section_action'] = True
    delete_action = {
        'label': 'delete_label',
        'icon': 'bi bi-trash',
        'type': 'event',
        'event': 'dlux:record:delete',
        'data': payload,
        'textClass': 'text-danger',
        'permissions': [f"{app_label}.delete_{model_name}"],
    }
    if section_action:
        delete_action['section_action'] = True

    actions = [view_action, {'type': 'divider'}, edit_action]
    # `modal_delete` refuses these tables, whoever asks.
    if not (manager_url and is_framework_table(model)):
        actions.append(delete_action)
    return actions
