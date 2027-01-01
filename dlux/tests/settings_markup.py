"""Which controls the markup of a settings form holds, read from the markup itself and not from the
declarations of the steps, so that the two can be compared."""

import re
from html.parser import HTMLParser

from crispy_forms.utils import render_crispy_form

_STEP = re.compile(r'data-dlux-setup-step="(\w+)"')


class NamedControls(HTMLParser):
    """The names of the form controls in ``markup``."""

    def __init__(self, markup):
        super().__init__()
        self.names = set()
        self.feed(str(markup))

    def handle_starttag(self, tag, attrs):
        name = dict(attrs).get('name')
        if tag in ('input', 'select', 'textarea') and name:
            self.names.add(name)


class WhatABrowserSends(HTMLParser):
    """``data``: the fields of a form in ``markup`` as they are posted when nobody touches them."""

    def __init__(self, markup):
        super().__init__()
        self.data, self._select, self._options, self._area = {}, None, [], None
        self.feed(str(markup))

    def _send(self, name, value):
        self.data.setdefault(name, []).append(value)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        name, value = attrs.get('name'), attrs.get('value') or ''
        if tag == 'option' and self._select:
            self._options.append((value, 'selected' in attrs))
        elif not name or 'disabled' in attrs:
            return
        elif tag == 'select':
            self._select, self._options = (name, 'multiple' in attrs), []
        elif tag == 'textarea':
            self._area, self._said = name, ''
        elif tag == 'input' and attrs.get('type') in ('checkbox', 'radio'):
            if 'checked' in attrs:
                self._send(name, attrs.get('value', 'on'))
        elif tag == 'input' and attrs.get('type') not in ('file', 'submit'):
            self._send(name, value)

    def handle_data(self, data):
        if self._area:
            self._said += data

    def handle_endtag(self, tag):
        if tag == 'select' and self._select:
            name, multiple = self._select
            chosen = [value for value, selected in self._options if selected]
            for value in chosen or ([] if multiple else [value for value, _selected in self._options[:1]]):
                self._send(name, value)
            self._select = None
        elif tag == 'textarea' and self._area:
            # The first line break after the tag is not part of the text.
            self._send(self._area, self._said.removeprefix('\n'))
            self._area = None


def markup_by_step(form):
    """``{step: markup}`` of a settings form, as it is drawn."""
    _before, *parts = _STEP.split(render_crispy_form(form))
    return dict(zip(parts[::2], parts[1::2]))


def controls_by_step(form):
    return {step: NamedControls(markup).names for step, markup in markup_by_step(form).items()}


class ShownNames(HTMLParser):
    """What headings, labels and switches in ``markup`` say, in ``texts``: the names of the settings. A label that is
    for screen readers only names a search field or the like."""

    def __init__(self, markup):
        super().__init__()
        self.texts, self._open, self._said = [], None, []
        self.feed(str(markup))

    def handle_starttag(self, tag, attrs):
        if self._open is not None:
            return
        classes = (dict(attrs).get('class') or '').split()
        if tag == 'h6' or 'dlux-settings-toggle-field__label' in classes or (
                tag == 'label' and {'form-label', 'form-check-label'} & set(classes)):
            self._open, self._said = tag, []

    def handle_data(self, data):
        if self._open is not None:
            self._said.append(data)

    def handle_endtag(self, tag):
        if tag == self._open:
            self.texts.append(' '.join(''.join(self._said).split()))
            self._open = None
