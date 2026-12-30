"""dlux.utils.file_names — what the file of a record is called where somebody gets it.

One rule for each model, for a downloaded file and for the same file inside a ZIP. An
administrator chooses it (``tables_config.file_names``): what stands before, then fields
of the record in the order chosen. Without a choice it is ``starting_rule()``: the kind of record, the
kind of file, its number and its date, ``Contract_Attachment_112_2026-12-20.pdf``.

``file_name()`` gives the name of one file, ``FileNames`` those of a ZIP, no two alike.
``shown_name()`` and ``earlier_name()`` are for the pages of a record, ``name_in_list()`` for a list:
they change no stored file, and nothing in them stops the page.
"""
import logging
import os
import re
import unicodedata
from datetime import date, datetime
from functools import cached_property as python_cached_property

from django.db import DatabaseError, transaction
from django.db.models import DateField, DateTimeField, FileField, Model
from django.db.models.fields.files import FieldFile
from django.utils import timezone
from django.utils.functional import cached_property

from ..access import declaring_models
from ..system.media_folders import is_original_picture
from .authorization import _path_steps, hidden_fields
from .config import get_system_config
from .record_values import as_text, can_be_shown, shows, value_at

logger = logging.getLogger('dlux')

#: Bytes of a whole name; a disk takes 255, and an Arabic letter is two.
_LONGEST = 200
_LONGEST_PART = 120
#: Of the kind of file where it stands at the end, so that a long title, a number and a date fit before it.
_LONGEST_ENDING = 60
_UNSAFE = re.compile(r'[\\/:*?"<>|\s]+')
#: Names that Windows keeps for devices, whatever the extension.
_DEVICES = re.compile(r'(?:con|prn|aux|nul|com\d|lpt\d)(?=\.|$)', re.IGNORECASE)
_NUMBER_NAMES = ('number', 'code', 'serial', 'reference', 'ref')
#: A stored name that tells nobody anything: 32 random letters and digits, also with what the storage adds to a taken name.
_RANDOM = re.compile(r'[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}(?:_\w{7})?', re.IGNORECASE)
#: Joins and separates letters, so it is part of the text.
_JOINERS = '\u200c\u200d'


def safe_part(text):
    """``text`` as a part of a file name on any system: no path, no signs that turn the direction of the text."""
    text = ''.join(letter for letter in unicodedata.normalize('NFC', str(text))
                   if letter.isspace() or letter in _JOINERS or unicodedata.category(letter)[0] != 'C')
    return _UNSAFE.sub('_', text).strip('._')


def _cut(text, size):
    return text.encode()[:size].decode(errors='ignore').rstrip('._')


def _size(parts):
    """Bytes of ``parts`` with what joins them."""
    return sum(len(part.encode()) + 1 for part in parts)


def _shortened(parts, room):
    """``parts`` in ``room`` bytes, the longest one cut first."""
    parts = list(parts)
    while any(parts) and _size(parts) > room:
        longest = max(range(len(parts)), key=lambda place: len(parts[place].encode()))
        parts[longest] = parts[longest][:-1].rstrip('._')
    return [part for part in parts if part]


def _whole(before, values, extension, more=''):
    """The name of the parts, never too long: what stands ``before`` gives way first, and ``more``, which tells two files apart, is kept."""
    room = _LONGEST - len(f'{more}{extension}'.encode()) + 1
    before = _shortened(before, room - _size(values))
    stem = '_'.join([*before, *_shortened(values, room - _size(before))]) + more
    return ('_' if _DEVICES.match(stem) else '') + stem + extension


def _extension(name):
    """Of the file itself: ``.pdf``, or nothing."""
    extension = os.path.splitext(os.path.basename(name or ''))[1]
    return extension if re.fullmatch(r'\.[\w-]{1,20}', extension) else ''


def naming_rule(model):
    """What the administrator chose for ``model``, None without a choice."""
    config = get_system_config().get('tables_config')
    rules = config.get('file_names') if isinstance(config, dict) else None
    if not isinstance(rules, dict):
        return None
    return rules.get(model._meta.label_lower) or rules.get(model._meta.concrete_model._meta.label_lower)


def _value_part(value):
    if isinstance(value, datetime):
        value = (timezone.localtime(value) if timezone.is_aware(value) else value).date()
    if isinstance(value, date):
        return value.isoformat()
    if value is None or isinstance(value, bool):
        return ''
    return _cut(safe_part(as_text(value)), _LONGEST_PART)


def file_fields(record, user=None):
    """The names of the file fields of ``record`` that hold a file ``user`` may see, but for the original of a picture."""
    hidden = hidden_fields(user, type(record))
    return [
        field.name for field in record._meta.concrete_fields
        if isinstance(field, FileField) and field.name not in hidden and getattr(record, field.name)
        and not is_original_picture(getattr(record, field.name).name)
    ]


def _labels(record, field_name):
    from ..translations import current_strings
    from .order_words import path_label

    name = str(record._meta.verbose_name)
    return name[:1].upper() + name[1:], path_label(type(record), field_name, current_strings())


def _values(rule, record, user, keeps):
    """What stands in the name for the fields of ``rule``. In the place of a number that is empty or kept from ``user`` stands
    another one of the record, else its key: something has to tell the records apart."""
    model, paths = type(record), {}
    number = starting_rule(model)['fields'][0]
    for path in rule.get('fields', ()):
        if path == number:
            path = _number_of(record, user, keeps) or 'pk'
        elif not can_be_shown(model, path, files=False) or not shows(user, model, path) or (keeps and keeps(record, path, value_at(record, path))):
            continue
        path = 'pk' if path == model._meta.pk.name else path
        paths[path] = _value_part(value_at(record, path))
    return [text for text in paths.values() if text]


def _name_parts(record, field_name, user, rule, keeps=None):
    """``(before, values, ending, type, extension)`` of the name before it is compared with others; the type is None where the name says it."""
    rule = rule or starting_rule(type(record))
    model_label, type_label = map(safe_part, _labels(record, field_name))
    prefix, ending = rule.get('prefix'), ''
    before = {'model': [model_label], 'type': [type_label], 'both': [model_label, type_label],
              'custom': [safe_part(rule.get('text', ''))]}.get(prefix, [])
    before, values = [part for part in before if part], _values(rule, record, user, keeps)
    label = None if prefix in ('type', 'both') else _cut(type_label, _LONGEST_ENDING)
    others = file_fields(record, user)
    if label and others and field_name != others[0]:
        # The second file of a record says which one it is, also when it comes alone.
        ending, label = f'_{label}', None
    return before, values if before or values else [str(record.pk)], ending, label, _extension(getattr(record, field_name).name)


def file_name(record, field_name, user=None):
    """The name of the file in ``field_name`` of ``record``, for ``user``.

    A field that they may not see is left out. Without a user every field that needs a
    permission is, as in the activity log.
    """
    before, values, ending, _label, extension = _name_parts(record, field_name, user, naming_rule(type(record)))
    return _whole(before, values, extension, ending)


def _is_random(name):
    return bool(_RANDOM.fullmatch(os.path.splitext(name)[0]))


def _project_name(record, field_name, stored, user):
    """The name that the project gave the document file itself (``register_document_file(file_name=…)``), else None.

    An administrator's choice goes before it. A reader from whom a field of any model is hidden gets the rule's
    name: what the project wrote into its own, perhaps from a linked record, is not known here.
    """
    from ..files.specs import get_document_file

    spec = get_document_file(record, field_name)
    name = os.path.basename(stored)
    if spec is None or spec.file_name is None or _is_random(name) \
            or naming_rule(type(record)) or any(hidden_fields(user, model) for model in declaring_models()):
        return None
    return name


def _name_of(record, field_name, user, stored, *, own='', keeps=None, more=''):
    """The name for the file at ``stored`` on a page, with ``more`` before its ending. ``own`` is the stored name that the project may have given."""
    try:
        name = _project_name(record, field_name, own, user) if own else None
        if name:
            return name if not more else _whole([], [os.path.splitext(name)[0]], _extension(stored), more)
        before, values, ending, _label, _extension_now = _name_parts(record, field_name, user, naming_rule(type(record)), keeps)
        return _whole(before, values, _extension(stored), ending + more)
    except Exception:
        # A property of the project that fails must not close the page, and the stored name may say too much.
        logger.warning('No name could be made for %s of %s %s.', field_name, record._meta.label, record.pk, exc_info=True)
        return f'{record._meta.model_name}_{record.pk}{more}{_extension(stored)}'


def shown_name(value, user=None):
    """What the file ``value`` of a record is called where a page shows it or sends it to ``user``; a file without a record keeps its own name."""
    stored = getattr(value, 'name', None) or ''
    record = getattr(value, 'instance', None)
    if not isinstance(value, FieldFile) or not isinstance(record, Model) or record._state.adding:
        return stored.rsplit('/', 1)[-1]
    return _name_of(record, value.field.name, user, stored, own=stored)


def name_beside_form(value, user=None):
    """``shown_name()`` on a page that may answer a form: a refused one leaves what was typed in the record, so the
    name is made from the row as it is saved."""
    from ..middleware import get_current_request

    request, record = get_current_request(), getattr(value, 'instance', None)
    if request is not None and request.method not in ('GET', 'HEAD') \
            and isinstance(value, FieldFile) and isinstance(record, Model) and not record._state.adding:
        try:
            with transaction.atomic(using=record._state.db):
                saved = type(record)._base_manager.using(record._state.db).filter(pk=record.pk).first()
        except DatabaseError:
            # The refused save broke the transaction, and the page has to say so.
            saved = None
        if saved is not None:
            value = type(value)(saved, value.field, value.name)
    return shown_name(value, user)


def sent_name(value, user=None):
    """The name for a file that a view sends without saying one: by the rule for a document file and for one whose stored
    name is random, else the stored name, which may be the one that somebody gave the file."""
    from ..files.specs import get_document_file

    name = os.path.basename(value.name)
    if isinstance(value, FieldFile) and isinstance(value.instance, Model) and (
            _is_random(name) or get_document_file(value.instance, value.field.name)):
        return shown_name(value, user)
    return name


def earlier_name(version, record, user=None):
    """The name of an earlier file of ``record``, a ``FileVersion``: it says so, whatever the present file is called."""
    from ..translations import current_strings

    stored = version.archived_file.name
    more = f"_{safe_part(current_strings()['files_earlier_version'])}_{version.version_number}"
    return _name_of(record, version.field_name, user, stored, own=version.active_name_before or stored, more=more)


def name_in_list(table, record, value):
    """What ``table`` calls the file ``value`` of its ``record``: nothing in it that the list keeps from the reader."""
    from ..middleware import get_current_user
    from .table_fields import TableFields

    if not isinstance(value, FieldFile) or not isinstance(value.instance, Model) or value.instance._state.adding:
        return os.path.basename(getattr(value, 'name', None) or '')

    def keeps(*asked):
        # Of a linked record the list tells no more than which one it is.
        if value.instance is not record or table._meta.model is None:
            return True
        if getattr(table, '_dlux_name_fields', None) is None:
            table._dlux_name_fields = TableFields(table)
        return table._dlux_name_fields.keeps_value(*asked)

    user = getattr(getattr(table, 'request', None), 'user', None) or get_current_user()
    return _name_of(value.instance, value.field.name, user, value.name, keeps=keeps)


def name_in_report(record, field, user, leaves_out):
    """What the exported entries call the file in ``field``. ``leaves_out(model)`` names the fields that no entry has."""
    def keeps(asked, path, _value):
        return any(step is not None and step.name in leaves_out(model)
                   for model, step, _name in _path_steps(type(asked), path) if model is not None)

    return _name_of(record, field.name, user, getattr(record, field.name).name, keeps=keeps)


class FileNames:
    """The names of the files in one ZIP: two that would be alike get the kind of file, then a number.

    ``rules``, ``{model: rule}``, goes before what is saved. ``keeps(record, path, value)`` says what a list
    does not show to the reader: that stays out of the names too.
    """

    def __init__(self, user=None, rules=None, keeps=None):
        self.user = user
        self.keeps = keeps
        self.taken = set()
        self._rules = dict(rules or {})

    def give(self, record, field_name):
        model = type(record)
        if model not in self._rules:
            self._rules[model] = naming_rule(model)
        return self._unused(*_name_parts(record, field_name, self.user, self._rules[model], self.keeps))

    def unused(self, stem, extension=''):
        """``stem``, with a number where a file has that name already."""
        return self._unused([], [stem], '', None, extension)

    def _unused(self, before, values, ending, label, extension):
        number, more = 2, ending
        while (name := _whole(before, values, extension, more)).casefold() in self.taken:
            if label:
                more = ending = f'{ending}_{label}'
                label = None
            else:
                more = f'{ending}_{number}'
                number += 1
        self.taken.add(name.casefold())
        return name


def _number_of(record, user, keeps=None):
    """The name of the first attribute that looks like the number of ``record`` and says something; None without one."""
    hidden = hidden_fields(user, type(record))

    def says_something(name):
        value = getattr(record, name, None)
        return not callable(value) and bool(_value_part(value)) and not (keeps and keeps(record, name, value))

    return next((name for name in _NUMBER_NAMES if name not in hidden and says_something(name)), None)


def record_guess(record, user=None):
    """What looks like the number of ``record``, among the fields ``user`` may see, and the kind of record.

    ``{'identifier', 'model_name'}``; without a user no field that needs a permission.
    """
    number = _number_of(record, user)
    return {
        'identifier': str(getattr(record, number) if number else record.pk),
        'model_name': record._meta.model_name,
    }


def _number_name(model):
    """The field or property that looks like the number of a record of ``model``, else its key."""
    fields = {field.name for field in model._meta.concrete_fields}
    kinds = (property, cached_property, python_cached_property)
    return next((name for name in _NUMBER_NAMES if name in fields or isinstance(getattr(model, name, None), kinds)), model._meta.pk.name)


def starting_rule(model):
    """The rule for ``model`` where nobody chose one: it makes the standard name, and the settings begin with it."""
    names = {field.name: field for field in model._meta.concrete_fields}
    days = [name for name, field in names.items() if isinstance(field, DateField)]
    best = [name for name in days if name == 'date'] or [
        name for name in days if not isinstance(names[name], DateTimeField)] or [
        name for name in days if any(part in name for part in ('created', 'joined', 'applied'))] or days
    return {'prefix': 'both', 'text': '', 'fields': [_number_name(model), *best[:1]]}
