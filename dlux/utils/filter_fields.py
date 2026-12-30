"""dlux.utils.filter_fields — the name of a list's filter, inside its field.

``name_in_control()`` puts the name into the control itself, as its placeholder or first choice, so that every
layout of a project shows it. ``filter_field()`` is what the filter bars of DjangoLux draw with
``dlux/forms/filter_field.html``: there the name is a label in the field, which stays when the field has a value.
It works on copies, so the form keeps what ``name_in_control()`` gave it.
"""
from copy import copy

from django import forms
from django.forms.widgets import ChoiceWidget, Input
from django.utils.safestring import mark_safe

from .word_search import SEARCH_NAMES

_EMPTY = ('', None)
#: What django-filter adds to the names of the two boxes of a range.
_RANGES = (['min', 'max'], ['after', 'before'])
_STOCK = ('django/forms/widgets/', 'django_filters/widgets/')


def range_words(field, strings):
    """What tells the two ends of a range apart: From and To, for numbers Least and Most."""
    first = (getattr(field, 'fields', None) or [field])[0]
    keys = ('filter_least', 'filter_most') if isinstance(first, forms.IntegerField) else ('filter_from', 'filter_to')
    return [strings[key].strip() for key in keys]


def _box_names(field, name, strings):
    widget = field.widget
    if list(getattr(widget, 'suffixes', None) or ()) in _RANGES:
        return [f'{name} ({word})' for word in range_words(field, strings)]
    return [name] * len(widget.widgets)


def _sync_widget_choices(field):
    """Push the field's choices onto its widget.

    A form field and its widget hold choices separately. `ModelChoiceField`
    hands its widget a live `ModelChoiceIterator`, so changing `empty_label`
    shows up in the rendered `<select>` on its own — but a plain `ChoiceField`
    (including django-filter's) gives the widget a snapshot list, so the same
    change never reaches the markup and the placeholder stays "---------".
    That asymmetry is why a model-backed filter picked up its label while a
    year or a status filter did not.
    """
    widget = getattr(field, 'widget', None)
    if widget is None or not hasattr(field, 'choices'):
        return
    try:
        widget.choices = field.choices
    except (AttributeError, TypeError):
        # A widget that does not carry choices (a text input behind a custom
        # field, say) has nothing to sync and is not an error.
        pass


def set_first_choice(field, placeholder):
    """Set the first choice of a specified field safely without overwriting data."""
    # 1. Handle fields with explicit empty_label (ModelChoiceField, etc.)
    if hasattr(field, 'empty_label'):
        field.empty_label = placeholder
        _sync_widget_choices(field)
        return

    # 2. Handle ChoiceFields or fields with a choices attribute
    if not hasattr(field, 'choices'):
        return
        
    choices = list(field.choices)
    
    # Check if the first choice looks like an empty placeholder
    is_empty = False
    if choices:
        val, lbl = choices[0]
        # Common empty values: None, '', 0
        # Common empty labels: empty string, or Django's default '---------'
        if val in ('', None) or (isinstance(val, int) and val == 0 and not lbl):
             is_empty = True
        elif lbl and ('---' in str(lbl) or str(lbl).strip() == ''):
             is_empty = True

    if is_empty:
        val = choices[0][0]
        choices[0] = (val, placeholder)
    else:
        # Otherwise insert a standard empty string choice
        choices.insert(0, ('', placeholder))

    field.choices = choices
    _sync_widget_choices(field)


def name_in_control(field, name, strings):
    """The name as the placeholder or the first choice of ``field``, whose label goes."""
    widget = field.widget
    field.dlux_filter = name, strings
    if isinstance(widget, forms.Select) and not widget.allow_multiple_selected:
        if hasattr(field, 'choices'):
            set_first_choice(field, name)
        else:
            value = next(iter(widget.choices), (None, ''))[0]
            if value in _EMPTY or isinstance(widget, forms.NullBooleanSelect):
                widget.choices = [(value, name), *list(widget.choices)[1:]]
        # The first choice shows the name only until another is chosen.
        widget.attrs.setdefault('aria-label', name)
    elif isinstance(widget, (ChoiceWidget, forms.CheckboxInput)):
        return
    elif isinstance(widget, forms.MultiWidget):
        for box, box_name in zip(widget.widgets, _box_names(field, name, strings)):
            box.attrs.setdefault('placeholder', box_name)
    else:
        widget.attrs.setdefault('placeholder', name)
    field.label = ''


def _empty_when_unknown(widget):
    """A yes or no sends "unknown" where nothing is chosen, which then counts as a filter that is on."""
    chosen = widget.format_value
    widget.format_value = lambda value: ['' if chosen(value) == 'unknown' else chosen(value)]
    widget.choices = [('', ''), *list(widget.choices)[1:]]


def _floating(widget, name, strings):
    """``widget`` with its text for "nothing chosen" out of the way of the label that says ``name``."""
    # An id may stand twice on a page, a list in a window over a list, so the label alone could name the wrong field.
    widget.attrs.setdefault('aria-label', name)
    if not isinstance(widget, forms.Select):
        # A placeholder of the project's own is a hint, seen while the field has the focus.
        if widget.attrs.get('placeholder') in (None, name):
            widget.attrs['placeholder'] = ' '
        return widget
    # list() would ask a query of records for its length too.
    choices = [choice for choice in widget.choices]
    if isinstance(widget, forms.NullBooleanSelect) and choices and choices[0][0] == 'unknown':
        _empty_when_unknown(widget)
        choices = widget.choices
    value, text = choices[0] if choices else (None, '')
    if choices and (value in _EMPTY or str(text) == name or isinstance(widget, forms.NullBooleanSelect)):
        widget.choices = [(value, _every(choices, strings) or name), *choices[1:]]
    return widget


def _every(choices, strings):
    """What the empty entry reads, or None beside an "All" of the project: the two could not be told apart."""
    every = strings['filter_all']
    if not any(str(key).lower() == 'all' or str(label).strip() == every for key, label in choices[1:]):
        return every


def _copied(widget):
    widget = copy(widget)
    widget.attrs = dict(widget.attrs)
    if isinstance(widget, forms.MultiWidget):
        widget.widgets = [_copied(box) for box in widget.widgets]
    return widget


def _boxes(bound, name, invalid, strings):
    """The boxes of a field that has several, each with its own name."""
    widget = bound.field.widget
    names = _box_names(bound.field, name, strings)
    hint = widget.attrs.pop('placeholder', None)
    if hint:
        for box in widget.widgets:
            box.attrs['placeholder'] = hint
    widget.widgets = [_floating(box, box_name, strings) for box, box_name in zip(widget.widgets, names)]
    widget.attrs.pop('aria-label', None)
    if invalid:
        widget.attrs['class'] = f"{widget.attrs.get('class', '')} is-invalid".strip()
    attrs = bound.build_widget_attrs({'id': bound.auto_id} if bound.auto_id else {}, widget)
    drawn = widget.get_context(bound.html_name, bound.value(), attrs)['widget']['subwidgets']
    render = bound.form.renderer.render
    return [{'control': mark_safe(render(box['template_name'], {'widget': box})), 'id': box['attrs'].get('id', ''), 'name': box_name}
            for box, box_name in zip(drawn, names)]


def filter_field(bound, show_errors=False):
    """How ``dlux/forms/filter_field.html`` draws ``bound``: its ``kind``, its ``name`` and a copy as its ``control``."""
    field = copy(bound.field)
    widget = field.widget = _copied(field.widget)
    control = copy(bound)
    control.field = field
    name, strings = getattr(field, 'dlux_filter', ('', {}))
    name = str(name)
    shown = {'control': control, 'name': name, 'id': bound.id_for_label, 'kind': 'plain'}
    stock = (getattr(widget, 'template_name', None) or '').startswith(_STOCK)
    if widget.is_hidden or not name:
        return shown
    if isinstance(widget, forms.CheckboxInput):
        return {**shown, 'kind': 'check'}
    if bound.name in SEARCH_NAMES and isinstance(widget, Input):
        widget.attrs.setdefault('aria-label', widget.attrs.get('placeholder') or name)
        return shown
    if isinstance(widget, forms.SelectMultiple):
        # The frame around the list and its name is drawn as the field.
        widget.attrs.setdefault('aria-label', name)
        widget.attrs['class'] = ' '.join(part for part in widget.attrs.get('class', '').split() if part != 'form-select')
        return {**shown, 'kind': 'list'}
    if isinstance(widget, ChoiceWidget) and not isinstance(widget, forms.Select):
        # Its name stands above it anyway, so only the dashes that nobody chose give way.
        if isinstance(widget, forms.RadioSelect):
            choices = list(widget.choices)
            if choices and choices[0][0] in _EMPTY and not str(choices[0][1]).strip('- '):
                widget.choices = [(choices[0][0], _every(choices, strings) or choices[0][1]), *choices[1:]]
        # Its template draws the help inside the frame, or none; it belongs under it, like the errors.
        control.help_text = ''
        return {**shown, 'kind': 'group', 'stock': isinstance(widget, (forms.CheckboxSelectMultiple, forms.RadioSelect)) and stock}
    if not stock:
        return shown
    if isinstance(widget, forms.MultiWidget):
        return {**shown, 'kind': 'boxes', 'boxes': _boxes(control, name, show_errors and bool(bound.errors), strings)}
    if not isinstance(widget, (Input, forms.Textarea, forms.Select)):
        # Several controls in one widget, like the month, day and year of a date.
        widget.attrs.pop('placeholder', None)
        return {**shown, 'kind': 'group', 'stock': False}
    field.widget = _floating(widget, name, strings)
    return {**shown, 'kind': 'field'}
