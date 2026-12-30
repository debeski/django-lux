"""dlux.utils.second_label_lists — a list in the page's language: its columns and its Excel file."""
from django.contrib.auth import get_user_model
from django.core.exceptions import FieldDoesNotExist
from django.db.models import Model
from django.utils.html import format_html

from ..second_labels import (
    fields_on, kept_texts, lacks_main, language_in_words, letter_of, main_of, person_name, read_ahead, say, text_of,
)
from ..translations import get_strings
from .authorization import may_with_records


#: In place of a field's name: the full name of a person.
_FULL_NAME = 'get_full_name'


def _leads_to(model, path):
    """``(steps, name)``: what ``path`` shows is the field ``name``, or with None the record itself, that ``steps`` lead to. None: no text there."""
    if (person := _person_at(model, str(path).replace('.', '__').split('__'))) is not None:
        return (person, _FULL_NAME) if fields_on(_leads_to_record(model, person)) else None
    way, name = [], None
    for step in str(path).replace('.', '__').split('__'):
        try:
            field = model._meta.get_field(step)
        except FieldDoesNotExist:
            return None
        if name is not None or field.name != step:
            return None
        if field.many_to_one or field.one_to_one:
            way.append(step)
            model = field.related_model
        elif step in fields_on(model):
            name = step
        else:
            return None
    return (tuple(way), name) if fields_on(model) else None


def _leads_to_record(model, way):
    for step in way:
        try:
            model = model._meta.get_field(step).related_model
        except (FieldDoesNotExist, AttributeError):
            return None
    return model


def _person_at(model, steps):
    """The way to the user whose full name stands at ``steps``, as ``get_full_name`` or ``full_name`` of the profile. None: no name there."""
    *way, last = steps
    record, user = _leads_to_record(model, way), get_user_model()
    if last == 'get_full_name' and record is not None and issubclass(record, user):
        return tuple(way)
    if last == 'full_name' and record is not None and record._meta.label_lower == 'dlux.profile':
        return tuple(way[:-1] if way and _leads_to_record(model, way[:-1]) is user else (*way, 'user'))
    return None


def _end(record, way):
    for step in way:
        record = getattr(record, step, None)
    return record


class ListTexts:
    """The texts of the records of one list, read together at the first cell that asks.

    ``records`` gives them when it is called: only then are the rows of a table known.
    """

    def __init__(self, user, model, records):
        self.user, self.model, self.records = user, model, records
        self._kept, self._read = None, set()

    def about(self, records):
        """The list goes on with other ``records``, those of a file."""
        self.records, self._read = lambda: records, set()

    def read(self):
        """Read the texts of the records themselves, for what draws them without a cell."""
        self._read_together(())

    def at(self, path):
        """``function(record, value)`` for what stands at ``path``: ``value`` in the page's language where it has a text. None: never one."""
        found = _leads_to(self.model, path) if self.model is not None else None
        if found is None:
            return None
        way, name = found

        def in_page_language(record, value):
            end = _end(record, way)
            if not isinstance(end, Model):
                return value
            self._read_together(way)
            if name is _FULL_NAME:
                return person_name(end, self.user, self._kept) or value
            if name is not None:
                return say(self.user, end, name, self._kept)
            text = text_of(self.user, end, self._kept)
            return value if text == str(value) else text

        return in_page_language

    def sign_at(self, path):
        """``function(record, said)`` for a field of the records themselves: ``said`` with a sign behind it where the text in the main language
        is missing. None: nobody here needs one, as only who may change the records does."""
        found = _leads_to(self.model, path) if self.model is not None else None
        way, name = found or ((), None)
        main = main_of(self.model, name) if name in fields_on(self.model) and not way else ''
        if not main or not may_with_records(self.user, self.model, 'change'):
            return None
        words = []

        def signed(record, said):
            self._read_together(())
            if not isinstance(record, Model) or not lacks_main(self.user, record, name, main, self._kept):
                return said
            if not words:
                strings = get_strings()
                words.append(strings['second_label_missing'].format(language=language_in_words(main, strings)))
            # Drawn by the style sheet, so that nobody copies it with the text.
            return format_html('{}<span class="dlux-label-missing" role="img" data-letter="{}" title="{}" aria-label="{}"></span>',
                               said, letter_of(main), words[0], words[0])

        return signed

    def text_of(self, record):
        self._read_together(())
        return text_of(self.user, record, self._kept)

    def person_name(self, record):
        self._read_together(())
        return person_name(record, self.user, self._kept)

    def _read_together(self, way):
        if way in self._read:
            return
        self._read.add(way)
        self._kept = kept_texts(self.user) if self._kept is None else self._kept
        read_ahead(self.user, [end for record in self.records() if isinstance(end := _end(record, way), Model)], self._kept)


def _page_records(table):
    return table.paginated_rows.data


def show_in_page_language(table, columns, user):
    """Give ``table`` a ``render_<column>`` for each of its ``columns``, ``{name: column}``, that can have such texts.

    Before django-tables2 binds the columns. A drawing of the project's own wins, on the table or of a column type.
    """
    import django_tables2 as tables

    texts = table.dlux_second_texts = ListTexts(user, getattr(table._meta, 'model', None), lambda: _page_records(table))
    for name, column in columns.items():
        if column is None or hasattr(table, f'render_{name}') or type(column).render is not tables.Column.render or 'render' in vars(column):
            continue
        if (say_it := texts.at(column.accessor or name)) is not None:
            sign = texts.sign_at(column.accessor or name)
            setattr(table, f'render_{name}', _renderer(say_it, sign))
            if sign is not None and not hasattr(table, f'value_{name}'):
                setattr(table, f'value_{name}', _renderer(say_it))  # A file has the text alone.


def _renderer(say_it, sign=None):
    # django-tables2 passes what the signature names, and draws nothing for a name it does not know.
    def render(record, value):
        said = say_it(record, value)
        return said if sign is None else sign(record, said)

    render.dlux_second = True
    return render


def is_ours(render):
    """Is ``render`` or ``value`` of a table's column the one from above, and no drawing of the project?"""
    return getattr(render, 'dlux_second', False)
