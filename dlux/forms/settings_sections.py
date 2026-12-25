"""Settings panels: the sections of a settings form, each a panel of setting rows.

System Settings steps and project settings tiles share one look. Each section is
a panel (``.dlux-settings-section``) titled by its first ``<h6>``; inside it each
setting is a row with its label and description on the start side and its
control on the end side. ``setup/css/main.css`` draws the panels and rows; this
module groups layout items into panels and marks the crispy ``Row``s whose
columns become setting rows.
"""

import copy
import re

from crispy_forms.layout import HTML, Div, Row
from django.utils.html import format_html

from ..utils.markup import FinishedHTML

SECTION_CLASS = 'dlux-settings-section'
ROWS_CLASS = 'dlux-settings-rows'

_HEADING = re.compile(r"^\s*(?:<hr\b[^>]*>\s*)?(<h6\b.*)$", re.S | re.I)
_RULE = re.compile(r"^\s*<hr\b[^>]*>\s*$", re.I)
_LEAD_IN = re.compile(r"""^\s*(?:<p\b|<div\s+class=["'](?:alert\b|dlux-setup-step-badge\b))""", re.I)
_OPEN_DIV = re.compile(r"<div\b", re.I)
_CLOSE_DIV = re.compile(r"</div\s*>", re.I)
_SECTION_TITLE = re.compile(r"^\s*<h6\b[^>]*\bmy-3\b", re.I)
_CELL_CLASS = re.compile(r"(?:^|\s)(?:col(?:-\S+)?|d-none|row)(?:\s|$)")


class _SectionTitle:
    """A panel title rendered as escaped text, never as a template."""

    def __init__(self, title):
        self.title = title

    def render(self, form, context, template_pack=None, **kwargs):
        return format_html("<h6 class='fw-bold my-3'>{}</h6>", self.title)


def _html(item):
    return str(item.html) if isinstance(item, HTML) else None


def _div_balance(html):
    return len(_OPEN_DIV.findall(html)) - len(_CLOSE_DIV.findall(html))


def _add_class(item, css_class):
    classes = (getattr(item, 'css_class', None) or '').split()
    if css_class not in classes:
        item.css_class = ' '.join([*classes, css_class])


def _is_section_block(item):
    """A plain block that opens with its own section heading (Weather, OCR)."""
    if not isinstance(item, Div) or isinstance(item, Row) or not item.fields:
        return False
    if _CELL_CLASS.search(getattr(item, 'css_class', None) or ''):
        return False
    first = _html(item.fields[0])
    return first is not None and bool(_SECTION_TITLE.match(first))


def mark_settings_rows(items):
    """Mark the crispy ``Row``s in ``items`` whose columns are setting rows.

    Descends through blocks but not into a marked row's columns, so a row nested
    inside a setting keeps Bootstrap's own spacing. Builders rendered from
    templates are not crispy rows and are never touched.
    """
    for item in items or ():
        if isinstance(item, Row):
            _add_class(item, ROWS_CLASS)
        elif getattr(item, 'fields', None) and not isinstance(item, HTML):
            mark_settings_rows(item.fields)


def group_settings_sections(items):
    """Group a settings step's layout items into panels, one per section heading.

    A section starts at a top-level ``<h6>`` (an ``<hr>`` before it is dropped:
    the panels separate sections now) or at a block that opens with one. The
    step badge and intro text before the first section stay above the panels;
    controls that come before any heading get an untitled panel. Headings inside
    a wrapper that an earlier item opened stay inside it as subheadings, so the
    markup never nests out of order.
    """
    grouped = []
    section = None
    depth = 0

    def close():
        nonlocal section
        if section is not None:
            mark_settings_rows(section)
            grouped.append(Div(*section, css_class=SECTION_CLASS))
        section = None

    for item in items:
        html = _html(item)
        balance = _div_balance(html) if html is not None else 0
        if depth == 0:
            if html is not None and not html.strip():
                grouped.append(item)
                continue
            if html is not None and _RULE.match(html):
                close()
                continue
            heading = _HEADING.match(html) if html is not None else None
            if heading:
                close()
                section = [FinishedHTML(heading.group(1)) if heading.group(1) != html else item]
                depth = max(balance, 0)
                continue
            if _is_section_block(item):
                close()
                _add_class(item, SECTION_CLASS)
                mark_settings_rows(item.fields)
                grouped.append(item)
                continue
            if section is None and html is not None and _LEAD_IN.match(html) and balance == 0:
                grouped.append(item)
                continue
        if depth + balance < 0:
            # Closes something opened outside this step: keep it outside the panel.
            close()
            grouped.append(item)
            depth = 0
            continue
        if section is None:
            section = []
        section.append(item)
        depth += balance
    close()
    return grouped


def group_step_sections(layout):
    """Apply :func:`group_settings_sections` to every wizard step of ``layout``."""
    for item in layout.fields:
        if isinstance(item, Div) and 'wizard-step' in (getattr(item, 'css_class', None) or '').split():
            item.fields = group_settings_sections(item.fields)
    return layout


def settings_section(title, *items, css_class=''):
    """A titled settings panel for a project settings form's layout.

    A tile or setup section is one panel by default; a long form splits itself
    into several by building its layout from these::

        Layout(
            settings_section(_('Receipts'), Row(...), Row(...)),
            settings_section(_('Cash drawer'), Row(...)),
        )

    ``title`` is escaped and may be lazy.
    """
    mark_settings_rows(items)
    classes = ' '.join(part for part in (SECTION_CLASS, css_class) if part)
    return Div(_SectionTitle(title), *items, css_class=classes)


def prepare_settings_form(form):
    """Mark a project settings form's rows so its columns lay out as setting rows.

    A helper set on the form class is copied first, so marking one request's form
    never changes the class.
    """
    helper = getattr(form, 'helper', None)
    layout = getattr(helper, 'layout', None)
    if layout is None or not hasattr(layout, 'fields'):
        return form
    if 'helper' not in vars(form):
        helper = copy.copy(helper)
        helper.layout = copy.deepcopy(layout)
        try:
            form.helper = helper
        except AttributeError:
            return form
    mark_settings_rows(helper.layout.fields)
    return form
