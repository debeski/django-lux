"""Crispy layout pieces whose text is drawn as it is.

Crispy compiles what it is given as a Django template: the text of ``HTML`` and the
value of ``Hidden`` and ``Submit``. That is right for a template written in the code.
Text that was typed, stored, translated or read from an address belongs in these.
"""

from crispy_forms.layout import HTML, Hidden, Submit
from crispy_forms.utils import TEMPLATE_PACK
from django.template.loader import render_to_string
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe

ERRORS_SLOT = '<!-- field errors -->'
INVALID_SLOT = ' data-field-errors-slot'


class FinishedHTML(HTML):
    """Complete markup. With ``errors_of``, that field's errors take the place of ``ERRORS_SLOT``.

    The markup is built before the form is validated, so the errors are read when it is drawn.
    A control that carries ``INVALID_SLOT`` among its attributes is tied to them for screen readers.
    """

    def __init__(self, html, errors_of=''):
        super().__init__(html)
        self.errors_of = errors_of

    def render(self, form, context, template_pack=TEMPLATE_PACK, **kwargs):
        html = str(self.html)
        if self.errors_of:
            errors = form.errors.get(self.errors_of, ())
            errors_id = conditional_escape(f'{form[self.errors_of].auto_id}_errors') if errors else ''
            html = html.replace(ERRORS_SLOT, (
                f"<div id='{errors_id}'>"
                + ''.join(f"<div class='invalid-feedback text-danger d-block'>{conditional_escape(error)}</div>" for error in errors)
                + "</div>"
            ) if errors else '')
            html = html.replace(INVALID_SLOT, f" aria-invalid='true' aria-describedby='{errors_id}'" if errors else '')
        return mark_safe(html)


class _PlainValue:
    def render(self, form, context, template_pack=TEMPLATE_PACK, **kwargs):
        return render_to_string(self.get_template_name(template_pack), {**context.flatten(), 'input': self})


class PlainHidden(_PlainValue, Hidden):
    """A hidden input holding exactly ``value``."""


class PlainSubmit(_PlainValue, Submit):
    """A submit button labelled exactly ``value``."""
