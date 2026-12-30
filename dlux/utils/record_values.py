"""dlux.utils.record_values — what a field of a record says, for a file: a cell in Excel, a part of a file name."""
import os
import re
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from html import unescape

from django.db.models import BinaryField, FileField, JSONField, Manager, Model, QuerySet, prefetch_related_objects
from django.db.models.fields.files import FieldFile
from django.utils import timezone
from django.utils.html import strip_tags

from ..system.constants import SENSITIVE_FIELD_PARTS, record_visibility_column_names
from .authorization import hides_path

#: Excel keeps fifteen digits of a number; a longer one is an identifier and stays text.
_LONGEST_NUMBER = 10 ** 15
#: What the file format cannot hold.
_UNWRITABLE = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


def field_at(model, path):
    """The field that ``path`` (``department__name``) ends at, None when it leads nowhere or to many records."""
    field = None
    for step in str(path).split('__'):
        if model is None or (field is not None and (field.many_to_many or field.one_to_many)):
            return None
        try:
            field = model._meta.pk if step == 'pk' else model._meta.get_field(step)
        except Exception:
            return None
        model = getattr(field, 'related_model', None)
    # Django before 6 calls a many-to-many field concrete, although the record has no column for it.
    return field if field is not None and field.concrete and not field.many_to_many else None


def can_be_shown(model, path, files=True):
    """May an administrator put the field at ``path`` into a file? Each reader is asked again (``shows``)."""
    field = field_at(model, path)
    if field is None or isinstance(field, (BinaryField, JSONField)) or (isinstance(field, FileField) and not files):
        return False
    return not any(part in str(path).lower() for part in SENSITIVE_FIELD_PARTS)


def shows(user, model, path):
    """May ``user`` get the value at ``path`` in a file? Without a user: only what nobody needs a permission for."""
    from .authorization import audit_fields_visible

    if hides_path(user, model, path) or not can_be_shown(model, path):
        return False
    kept = set(record_visibility_column_names()) - {'created_at', 'updated_at'}
    return not kept & set(str(path).split('__')) or (user is not None and audit_fields_visible(user))


def value_at(record, path):
    """The value at ``path``: the label of a choice in place of what is stored, a linked record as itself."""
    if isinstance(record, dict):  # A row of ``values()``.
        return record.get(path)
    *way, name = str(path).split('__')
    for step in way:
        record = getattr(record, step, None)
        if record is None:
            return None
    field = field_at(type(record), name) if isinstance(record, Model) else None
    if getattr(field, 'choices', None):
        display = getattr(record, f'get_{name}_display', None)
        if display is not None:
            return display()
    return getattr(record, name, None)


def read_linked(model, records, paths):
    """Read the records that ``paths`` lead to for all of ``records`` together, not one by one."""
    found = []
    for path in paths:
        current, way = model, []
        for step in str(path).replace('.', '__').split('__'):
            try:
                field = current._meta.get_field(step)
            except Exception:
                break
            if not field.is_relation or not field.concrete or field.related_model is None:
                break
            way.append(step)
            current = field.related_model
        if way:
            found.append('__'.join(way))
    if found and records and all(isinstance(record, model) for record in records):
        prefetch_related_objects(records, *dict.fromkeys(found))


def as_text(value):
    """``value`` as people read it, without markup."""
    if hasattr(value, '__html__'):
        return ' '.join(unescape(strip_tags(str(value))).split())
    return str(value)


def as_cell(value, strings):
    """``value`` as a cell: dates and numbers as such, everything else as text."""
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        return str(strings['download_yes'] if value else strings['download_no'])
    if isinstance(value, Enum):
        value = getattr(value, 'label', value.value)
    if isinstance(value, (int, float, Decimal)):
        return value if value == value and abs(value) < _LONGEST_NUMBER else str(value)
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.make_naive(value)
        value = value.replace(microsecond=0)
        return value if value.year >= 1900 else value.isoformat(' ')
    if isinstance(value, date):
        return value if value.year >= 1900 else value.isoformat()
    if isinstance(value, time):
        return value.replace(microsecond=0, tzinfo=None)
    if isinstance(value, FieldFile):
        value = os.path.basename(value.name or '')
    elif isinstance(value, (Manager, QuerySet)):
        value = ', '.join(as_text(one) for one in value.all())
    return _UNWRITABLE.sub('', as_text(value)) or None


def reads_right_to_left():
    """Is the language of the reader written from the right?"""
    from ..translations import get_current_language_code
    from .config import get_system_config

    code = get_current_language_code()
    language = (get_system_config().get('languages') or {}).get(code)
    return (language or {}).get('dir', 'rtl' if code.startswith(('ar', 'fa', 'he', 'ur')) else 'ltr') == 'rtl'
