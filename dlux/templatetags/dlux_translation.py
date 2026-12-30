import json
import re

from django import template
from django.db.models import Model
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

from dlux.system.options_style import STYLE_KEY
from dlux.translations import current_strings
from dlux.utils import (
    SENSITIVE_ACTIVITY_MASK,
    is_sensitive_activity_field_name,
    mask_sensitive_activity_value,
    translate_activity_log_model_name,
)

register = template.Library()

from dlux.second_labels import in_main, language_names, person_name as name_of_person, read_ahead, say, text_of
from dlux.utils.authorization import visible_log_details
from dlux.middleware import get_current_request, get_current_user

@register.filter
def translate_log(value, prefix=''):
    """
    Translates a log value (action, model_name) using the dlux translation system.
    Usage: {{ log.action|translate_log:'action' }} -> looks for 'action_LOGIN' (lowercase)
    Usage: {{ log.model_name|translate_log:'model' }} -> looks for 'model_user' (lowercase)
    """
    if not value:
        return ""
        
    request = get_current_request()
    dlux_strings = current_strings()
        
    if prefix == 'model':
        return translate_activity_log_model_name(value, strings=dlux_strings)

    # Construct key: e.g. 'action_login'
    key = f"{prefix}_{str(value).lower()}" if prefix else str(value).lower()
    
    # Look up
    return dlux_strings.get(key, value)

@register.filter
def dlux_column_label(value):
    """A table header in the viewer's language when the strings table has
    ``label_<header in snake case>`` (``Updated By`` -> ``label_updated_by``);
    otherwise the header as given."""
    text = str(value or '')
    if not text:
        return value
    key = 'label_' + re.sub(r'\W+', '_', text.strip().lower()).strip('_')
    return current_strings().get(key) or value


@register.simple_tag
def second_labels(records):
    """Read the texts of ``records`` in the page's language together, before a loop shows them with ``|second``."""
    read_ahead(get_current_user(), records or ())
    return ''


@register.filter
def second(record, name=None):
    """``{{ record|second:"name" }}``: the field in the page's language, else as it is. Without a name: the record itself."""
    if name is not None:
        return say(get_current_user(), record, name)
    return text_of(get_current_user(), record) if isinstance(record, Model) else record


@register.filter(name='main')
def main_language_text(record, name):
    """``{{ record|main:"name" }}``: the field in its main language, whichever way round it was typed. For an official print."""
    return in_main(get_current_user(), record, name)


@register.filter
def person_name(user):
    """``{{ user|person_name }}``: the full name in the page's language where each part has a text there, else as it is, or the user name."""
    return name_of_person(user) or (user.get_username() if hasattr(user, 'get_username') else '')


@register.simple_tag
def format_log_details(details, model_key=None):
    """
    Format the details JSON into a readable HTML string, without the fields that the
    entry's model (``log.model_key``) hides from the reader.
    """
    if not details or not isinstance(details, dict):
        return ""
    dlux_strings = current_strings()
    details = _in_words(visible_log_details(get_current_user(), model_key, details), model_key, dlux_strings)
    html_parts = []

    # Check for specific types
    if 'filename' in details:
        # Download/Export
        fname = details.get('filename')
        count = details.get('count', 1)
        html_parts.append(format_html(
            '<i class="bi bi-file-earmark-arrow-down me-1"></i> {} <span class="badge bg-light text-dark ms-1">{} {}</span>',
            fname,
            count,
            dlux_strings.get('label_items', 'items'),
        ))
    # Update Diffs
    for field, changes in _changes_to_show(details):
        field_label = _format_detail_label(field)

        if isinstance(changes, dict) and 'old' in changes and 'new' in changes:
            old_val = _prepare_log_value(field, changes['old'])
            new_val = _prepare_log_value(field, changes['new'])

            # Truncate long values
            if old_val and len(str(old_val)) > 20: old_val = str(old_val)[:20] + "..."
            if new_val and len(str(new_val)) > 20: new_val = str(new_val)[:20] + "..."

            if not old_val:
                # Set
                html_parts.append(format_html(
                    '<span class="badge bg-success me-1 text-white">{}: {}</span>',
                    field_label,
                    new_val,
                ))
            elif not new_val:
                # Unset
                html_parts.append(format_html(
                    '<span class="badge bg-danger me-1 text-white">{}: {} <i class="bi bi-x"></i></span>',
                    field_label,
                    old_val,
                ))
            else:
                # Change
                html_parts.append(format_html(
                    '<span class="badge bg-light text-dark border me-1">{}: <span class="text-secondary">{}</span> <i class="bi bi-arrow-right mx-1"></i> <strong>{}</strong></span>',
                    field_label,
                    old_val,
                    new_val,
                ))
        else:
            # Generic key-value: a structure is summarised, long text cut.
            html_parts.append(format_html(
                '<span class="badge bg-secondary me-1 dlux-log-badge">{}: {}</span>',
                field_label,
                _summarise_log_value(field, changes, dlux_strings),
            ))

    return mark_safe("".join(str(part) for part in html_parts))


def _changes_to_show(details):
    """The details without what a download's own line shows: of those only the app it came through."""
    if 'filename' not in details:
        return _with_second_lines(details)
    return [(name, details[name]) for name in ('via_app', 'via_app_device') if name in details]


def _with_second_lines(details):
    """A line of its own, "name (العربية)", for a text in another language."""
    lines = []
    for name, change in details.items():
        texts = change.get('second') if isinstance(change, dict) else None
        if not isinstance(texts, dict) or not change.get('only_second'):
            lines.append((name, change))
        if isinstance(texts, dict):
            languages = language_names()
            lines += [(f'{name} ({languages.get(language, language)})', text) for language, text in texts.items()]
    return lines


def _in_words(details, model_key, dlux_strings):
    """What the settings window or a person's form calls it: the Options style, each table's sorting and downloads, the signature."""
    if not model_key and 'tagline' in details:  # An entry about a person has no model key.
        label = dlux_strings.get('form_tagline', 'Signature')
        return {label if name == 'tagline' else name: value for name, value in details.items()}
    if model_key != 'dlux.systemsettings':
        return details
    # Older entries hold it: a new random value with every save.
    details = {name: value for name, value in details.items() if name != 'cache_revision'}
    if any(name in str(details.get('tables_config', '')) for name in ('sorting', 'downloads', 'file_names', 'second_labels', 'second_label_site', 'label_words')):
        details = _sorting_in_words(details, dlux_strings)
    change = details.get(STYLE_KEY)
    if not isinstance(change, dict):
        return details
    named = {side: dlux_strings.get(f'{STYLE_KEY}_{style}', style) for side, style in change.items()}
    label = dlux_strings.get('form_sys_options_style', 'Preferences page style')
    return {label if name == STYLE_KEY else name: named if name == STYLE_KEY else value for name, value in details.items()}


def _sorting_in_words(details, dlux_strings):
    """A line for each table with another sorting, other downloads, file names or second labels, and the rest of the table settings when more changed."""
    from dlux.utils.download_words import table_changes
    from dlux.utils.order_words import logged_sorting_changes

    found = logged_sorting_changes(details['tables_config'], dlux_strings, table_changes)
    if found is None:
        return details
    lines, old, new = found
    shown = {}
    for name, value in details.items():
        if name != 'tables_config':
            shown[name] = value
            continue
        shown.update({label: {'old': was, 'new': now} for label, was, now in lines})
        if old != new:
            shown[name] = {'old': str(old), 'new': str(new)}
    return shown


def _format_detail_label(field_name):
    return str(field_name).replace("_", " ").strip() or str(field_name)


def _prepare_log_value(field_name, value):
    if is_sensitive_activity_field_name(field_name):
        return SENSITIVE_ACTIVITY_MASK
    if value is None or value == "":
        return ""
    # Entries logged before secrets were masked still show none.
    value = mask_sensitive_activity_value(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _summarise_log_value(field_name, value, strings):
    if isinstance(value, dict) and not is_sensitive_activity_field_name(field_name):
        return str(strings.get('log_value_fields', '{count} fields')).replace('{count}', str(len(value)))
    if isinstance(value, list) and not is_sensitive_activity_field_name(field_name):
        return str(strings.get('log_value_items', '{count} items')).replace('{count}', str(len(value)))
    text = _prepare_log_value(field_name, value)
    return text if len(text) <= 40 else text[:40] + '…'


def _render_detail_value(kind, label, value):
    return format_html(
        '<div class="dlux-log-detail-value dlux-log-detail-value--{}">'
        '<div class="dlux-log-detail-value-label">{}</div>'
        '<div class="dlux-log-detail-value-body">{}</div>'
        '</div>',
        kind,
        label,
        escape(value),
    )


@register.simple_tag
def render_log_details_panel(details, model_key=None):
    """Render a structured activity-log details panel for the detail modal, without the
    fields that the entry's model (``log.model_key``) hides from the reader."""
    if not details or not isinstance(details, dict):
        return ""

    dlux_strings = current_strings()
    items = []
    recorded, details = details, visible_log_details(get_current_user(), model_key, details)
    if len(details) < len(recorded):
        items.append(format_html('<p class="dlux-log-detail-empty">{}</p>', dlux_strings.get(
            'log_fields_hidden', 'Some of the changed fields are not shown: you have no permission to see them.')))
    details = _in_words(details, model_key, dlux_strings)

    if 'filename' in details:
        filename = _prepare_log_value('filename', details.get('filename'))
        count = details.get('count', 1)
        values_html = _render_detail_value(
            'single',
            dlux_strings.get('label_file', 'File'),
            filename,
        )
        if count is not None:
            values_html += _render_detail_value(
                'single',
                dlux_strings.get('label_count', 'Count'),
                str(count),
            )
        items.append(format_html(
            '<div class="dlux-log-detail-item">'
            '<div class="dlux-log-detail-head">'
            '<div class="dlux-log-detail-field">{}</div>'
            '<span class="dlux-log-detail-status is-info"><i class="bi bi-info-circle"></i>{}</span>'
            '</div>'
            '<div class="dlux-log-detail-values">{}</div>'
            '</div>',
            dlux_strings.get('label_download', 'Download'),
            dlux_strings.get('log_change_info', 'Info'),
            mark_safe(values_html),
        ))
    for field, changes in _changes_to_show(details):
        field_label = _format_detail_label(field)

        if isinstance(changes, dict) and 'old' in changes and 'new' in changes:
            old_val = _prepare_log_value(field, changes.get('old'))
            new_val = _prepare_log_value(field, changes.get('new'))

            if old_val and not new_val:
                status_label = dlux_strings.get('log_change_cleared', 'Cleared')
                status_class = 'is-cleared'
                status_icon = 'bi-dash-circle'
                values_html = _render_detail_value(
                    'old',
                    dlux_strings.get('label_previous_value', 'Previous Value'),
                    old_val,
                )
            elif new_val and not old_val:
                status_label = dlux_strings.get('log_change_set', 'Set')
                status_class = 'is-set'
                status_icon = 'bi-plus-circle'
                values_html = _render_detail_value(
                    'new',
                    dlux_strings.get('label_new_value', 'New Value'),
                    new_val,
                )
            else:
                status_label = dlux_strings.get('log_change_changed', 'Changed')
                status_class = 'is-changed'
                status_icon = 'bi-arrow-left-right'
                values_html = (
                    _render_detail_value(
                        'old',
                        dlux_strings.get('label_previous_value', 'Previous Value'),
                        old_val or dlux_strings.get('log_value_empty', 'Empty'),
                    )
                    + _render_detail_value(
                        'new',
                        dlux_strings.get('label_new_value', 'New Value'),
                        new_val or dlux_strings.get('log_value_empty', 'Empty'),
                    )
                )
        else:
            status_label = dlux_strings.get('log_change_info', 'Info')
            status_class = 'is-info'
            status_icon = 'bi-info-circle'
            values_html = _render_detail_value(
                'single',
                dlux_strings.get('label_value', 'Value'),
                _prepare_log_value(field, changes) or dlux_strings.get('log_value_empty', 'Empty'),
            )

        items.append(format_html(
            '<div class="dlux-log-detail-item">'
            '<div class="dlux-log-detail-head">'
            '<div class="dlux-log-detail-field">{}</div>'
            '<span class="dlux-log-detail-status {}"><i class="bi {}"></i>{}</span>'
            '</div>'
            '<div class="dlux-log-detail-values">{}</div>'
            '</div>',
            field_label,
            status_class,
            status_icon,
            status_label,
            mark_safe(values_html),
        ))

    if not items:
        return ""
    return mark_safe('<div class="dlux-log-details">{}</div>'.format("".join(str(item) for item in items)))
