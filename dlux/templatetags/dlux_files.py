from django import template

register = template.Library()


@register.filter
def dlux_file_name(value):
    """What the file of a record is called for the reader of this page."""
    from dlux.middleware import get_current_user
    from dlux.utils.file_names import name_beside_form

    return name_beside_form(value, get_current_user()) or str(value)


@register.inclusion_tag('dlux/pdf/viewer.html', takes_context=True)
def dlux_document_viewer(context, document, field_name='pdf_file'):
    """The PDF viewer of a registered document file, with edit/history/download wired to DjangoLux routes."""
    from dlux.files.views import document_file_context
    from dlux.ocr.views import viewer_context

    values = dict(context.flatten())
    values.update(document_file_context(context['request'], document, field_name))
    values.update(viewer_context(document, field_name))
    return values
