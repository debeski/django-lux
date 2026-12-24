"""Picture fields for project forms.

A project's file field stores what it is given. These make one clean the pictures
first: upright, no longer than a given number of pixels, and without the place, the
camera and the other data a phone hides in them. Off unless a form asks, because a
document field may hold a scan or a piece of evidence that has to stay as it came.
"""

import posixpath
from functools import lru_cache
from pathlib import Path

from django import forms
from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.core.files import File
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import UploadedFile
from django.db.models import FileField as FileModelField

from ..models.files import original_picture_upload_to
from ..system.media_folders import ORIGINAL_PICTURES, is_app_only_media
from ..translations import get_strings
from ..utils.images import PictureError, clean_picture, is_picture, redraw_picture, refused_picture
from ..widgets import DluxFileInput

DEFAULT_PICTURE_EDGE = 1600
_ACCEPT = 'image/jpeg,image/png,image/webp,image/gif'


class _CleansPictures:
    """Cleans a newly uploaded picture. A stored file and a file that is no picture pass untouched."""

    max_edge = DEFAULT_PICTURE_EDGE
    #: ``(instance, field name)`` that keeps the upload as it came.
    original = None

    def to_python(self, data):
        # A field that is only shown gets the stored file here.
        if not isinstance(data, UploadedFile):
            return super().to_python(data)
        # Cleaned before anything else opens it, so an image field never reads the file as it came.
        return super().to_python(self._cleaned(forms.FileField.to_python(self, data)))

    def clean(self, data, initial=None):
        value = super().clean(data, initial)
        if self.original and (value is False or isinstance(value, UploadedFile)):
            instance, name = self.original
            setattr(instance, name, self._as_it_came(data, value) if value else None)
        return value

    @staticmethod
    def _as_it_came(upload, stored):
        # Django moves a large upload to its place. One file cannot be moved to two.
        return File(upload.file, name=upload.name) if stored is upload else upload

    def _cleaned(self, upload):
        # An image field takes nothing but pictures, whatever the file looks like.
        if not isinstance(self, forms.ImageField) and not is_picture(upload):
            return upload
        try:
            return self._redone(upload)
        except PictureError as error:
            raise refused_picture(error, get_strings()) from error

    def _redone(self, upload):
        return clean_picture(upload, self.max_edge)

    def get_bound_field(self, form, field_name):
        # Read when the form is drawn, as the label beside the field is.
        if isinstance(self.widget, DluxFileInput) and not self.widget.field_label:
            self.widget.field_label = self.label or ''
        return super().get_bound_field(form, field_name)


class PictureField(_CleansPictures, forms.ImageField):
    """An ``ImageField`` that stores its picture upright, small and without hidden data."""

    def __init__(self, *, max_edge=DEFAULT_PICTURE_EDGE, **kwargs):
        self.max_edge = max_edge
        kwargs.setdefault('widget', DluxFileInput(attrs={'accept': _ACCEPT}, picture_edge=max_edge))
        super().__init__(**kwargs)


class ProfilePictureField(PictureField):
    """The photo of an account, redrawn at the one size and in the one format it is stored in."""

    def _redone(self, upload):
        return redraw_picture(upload, apps.get_model('dlux', 'Profile').PICTURE_EDGE)


@lru_cache(maxsize=None)
def _cleaning_class(field_class):
    return type(field_class.__name__, (_CleansPictures, field_class), {})


def _is_private(storage, folder):
    """Does ``/media/`` refuse what ``storage`` keeps in ``folder``, or does it not serve it at all?"""
    name = posixpath.join(str(folder).strip('/'), 'picture')
    if storage != default_storage:
        try:
            media = Path(default_storage.path('')).resolve()
            if callable(folder) and media.is_relative_to(Path(storage.path('')).resolve()):
                return False  # it may answer a folder that is served
            name = Path(storage.path(name)).resolve().relative_to(media).as_posix()
        except (NotImplementedError, ValueError):
            return True
    return is_app_only_media(name)


def _original_field(form, name):
    """``(instance, name)`` of the model field that keeps the raw upload, refused unless it is private."""
    instance = getattr(form, 'instance', None)
    model_field = instance._meta.get_field(name) if instance is not None else None
    if not isinstance(model_field, FileModelField):
        raise ImproperlyConfigured(f'original={name!r} must name a FileField of the model behind {type(form).__name__}.')
    folder = ORIGINAL_PICTURES if model_field.upload_to is original_picture_upload_to else model_field.upload_to
    if not _is_private(model_field.storage, folder):
        raise ImproperlyConfigured(
            f'{model_field} keeps pictures with their hidden data, so its folder must be one the proxy refuses: '
            'use upload_to=dlux.models.original_picture_upload_to. A folder of your own is given as text and listed '
            'in DLUX_APP_ONLY_MEDIA; what another function answers is not known here.')
    return instance, name


def apply_picture_field(form, name, *, max_edge=DEFAULT_PICTURE_EDGE, original=''):
    """Make the file field ``name`` of ``form`` clean the pictures it is given.

    Call it from the form's ``__init__``. The field gets the file card with the picture
    on it, and the browser shrinks a photo before sending it. ``max_edge`` is the longest
    side in pixels; ``0`` shrinks nothing. A field that also takes other files, such as a
    PDF, stores those as they came.

    ``original`` names a second ``FileField`` of the same model that keeps the
    upload as it came, next to the cleaned picture. Its folder must be private:
    ``upload_to=dlux.models.original_picture_upload_to``, or a folder given as text
    that is listed in ``DLUX_APP_ONLY_MEDIA``.
    """
    field = form.fields[name]
    if not isinstance(field, forms.FileField):
        raise ImproperlyConfigured(f'{name!r} is not a file field of {type(form).__name__}.')
    if getattr(field.widget, 'allow_multiple_selected', False):
        raise ImproperlyConfigured(f'{name!r} of {type(form).__name__} takes several files, a picture field takes one.')
    if not isinstance(field, _CleansPictures):
        field.__class__ = _cleaning_class(type(field))
    field.max_edge = max_edge
    if original:
        field.original = _original_field(form, original)
        form.fields.pop(original, None)
    # The original has to arrive as it is, so the browser only shows it.
    edge = 0 if field.original else max_edge
    widget = field.widget
    if not isinstance(widget, DluxFileInput):
        widget = DluxFileInput(attrs=widget.attrs, show_scan=getattr(widget, 'show_scan', False))
        widget.is_required = field.required
        field.widget = widget
    widget.attrs['data-dlux-picture-edge'] = edge
    if isinstance(field, forms.ImageField) and widget.attrs.get('accept') in (None, 'image/*'):
        widget.attrs['accept'] = _ACCEPT
    return field
