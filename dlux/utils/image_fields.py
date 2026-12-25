"""The image fields of the forms DjangoLux makes for a project's models."""

from django import forms
from django.core.files.uploadedfile import UploadedFile
from PIL import Image

from .images import PictureError, check_picture, refused_picture


class CheckedImageField(forms.ImageField):
    """An ``ImageField`` that reads a picture as the cleaning fields do, and stores the file as it came."""

    #: ``get_strings``, for the message; this module stays free of the translations.
    strings = dict

    def to_python(self, data):
        value = forms.FileField.to_python(self, data)
        if value is None or not isinstance(data, UploadedFile):
            return value
        try:
            value.image = check_picture(value)
        except PictureError as error:
            raise refused_picture(error, self.strings()) from error
        value.content_type = Image.MIME.get(value.image.format)
        return value


def check_image_fields(form, strings):
    """Make the plain image fields of ``form`` such fields. A project's own field class stays."""
    for field in form.fields.values():
        if type(field) is forms.ImageField:
            field.__class__ = CheckedImageField
            field.strings = strings
