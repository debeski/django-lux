"""dlux.utils.table_order — the order of a table's rows.

A table goes by one order until somebody clicks a header. The first of these that names
something usable counts:

1. the administrator's sorting for the model (``tables_config.columns[model].sorting``);
2. the table's code: its ``order_by=`` argument, else ``Meta.order_by``;
3. the rows as the view gives them: ``order_by()``, else the model's ``Meta.ordering``;
4. last added first.

A key is a column of the table, or else a field of the model that need not be shown. A
clicked header goes before the default order. In a search the records that miss one word
follow those with every word, each group in the default order. Empty values come last in both directions,
and the primary key at the end keeps equal rows in one order over all pages.

A key is checked by itself each time a table is built, for the person looking: one that
leads nowhere or to many records, or that would tell about a hidden field, is skipped.
Neither the setting nor an address sorts by a column that the code hides; the code often
hides one after the table was built, in ``before_render()`` for example, and the rows are
then put back and sorted again.
"""
import copy
import logging
from collections import namedtuple
from datetime import date

from django.core.exceptions import FieldDoesNotExist, FieldError
from django.db.models import (
    BinaryField, CharField, F, FileField, Func, IntegerField, JSONField, Manager, OrderBy, QuerySet, TextField,
)
from django.db.models.functions import Random
from django.db.models.lookups import IsNull
from django_tables2 import Table
from django_tables2.data import TableListData, TableQuerysetData
from django_tables2.utils import Accessor, OrderByTuple

from ..system.constants import SENSITIVE_FIELD_PARTS, record_visibility_column_names
from .authorization import default_order_names, hides_order, order_tells, without_hidden_order
from .row_order import _is_settled, _own_terms
from .word_search import full_first, with_near

logger = logging.getLogger('dlux')

# Who gave a key: it decides what the key may go by.
SETTING, CLASS, VIEW, CLICK = 'setting', 'class', 'view', 'click'

#: Audit fields that say no more than the sequence of entry.
_ENTRY_TIMES = frozenset({'created_at', 'updated_at'})

_reported = set()


class _Filled(Func):
    """Blank text as NULL. Without a parameter, so that every copy of it in a query is spelled alike."""

    template = "NULLIF(%(expressions)s, '')"
    arity = 1


class _NotForThisReader(Exception):
    """The key works, but not for the person looking or not in this table."""


def apply_default_order(table, setting=(), given=None, *, user=None, extra_columns=()):
    """Give a table that was just built its default order.

    ``setting`` holds the administrator's keys and ``given`` the ``order_by=`` argument.
    ``user`` is the person looking and ``extra_columns`` are the ones the table was asked for beside those of its class.
    """
    kind = type(table.data).order_by
    if kind not in (TableQuerysetData.order_by, TableListData.order_by):
        return  # The project sorts these rows itself.
    if isinstance(table.data.data, Manager):
        table.data.data = table.data.data.all()
    if isinstance(table.data.data, QuerySet):
        order = _RowsOrder
    elif isinstance(table.data, TableListData):
        order = _ListOrder
    else:
        return
    table.dlux_order = order(table, user, extra_columns)
    table.dlux_order.begin(setting, given)


def order_by_click(data, names):
    """Order the rows by the clicked columns, or go back to the default. False: not a table of ours."""
    order = getattr(getattr(data, 'table', None), 'dlux_order', None)
    if order is None:
        return False
    order.click(names)
    return True


def sort_by_address(config, table, configure):
    """``configure(config, table)`` of django-tables2, with the rules for an address."""
    order = getattr(table, 'dlux_order', None)
    if order is None:
        return configure(config, table)
    asked, current = tuple(config.request.GET.getlist(table.prefixed_order_by_field)), order.is_current()
    if asked and not current:
        order.replaced = table.data.data, table._order_by
    if asked or current:
        order.asked = asked or order.asked
    order.config, order.from_address = config, True
    try:
        return configure(config, table)
    finally:
        order.from_address = False
        if asked or current:
            order.settle()


def keep_view_order(table):
    """The view draws all its rows itself, as cards that people put in order, and says their order: no setting changes it."""
    order = getattr(table, 'dlux_order', None)
    if order is not None and order.setting and order.is_current() and getattr(
            getattr(order.given_rows, 'query', None), 'order_by', ()):
        order.setting = ()
        order.again()


def visibility_changed(table, name):
    """The code hid or showed a column: sort again when the rows were to go by it."""
    folded = getattr(table, 'dlux_folded_columns', ())
    if name in folded:
        table.dlux_folded_columns = set(folded) - {name}
    order = getattr(table, 'dlux_order', None)
    if order is not None and order.is_current() and order.is_asked_by(name):
        order.again()


def _hidden_in_code(table):
    """The columns that the code does not show; one that the administrator or the person put away is not among them."""
    folded = getattr(table, 'dlux_folded_columns', ())
    return frozenset(name for name, column in table.columns.columns.items() if not column.visible and name not in folded)


def header_sorting(table, column, asked):
    """``(alias, first, goes)`` for the header of ``column``.

    ``alias`` is the column with its direction where it takes part in the order, else ''; ``first``
    says that the rows go by it before all others. ``goes`` is the sorting that a press leads to:
    up, down, then back to the default order, which is ''. The column that the default order begins
    with goes to its other direction and back. ``asked``: the address names a sorting.
    """
    order = getattr(table, 'dlux_order', None)
    shown = [str(alias) for alias in table.order_by or ()]
    if order is None:
        leads, default = shown[0] if shown else '', ''
    else:
        shown += order.behind
        leads, default = order.leads, order.default_leads
    if not asked:
        # The code may have sorted the table once more; without a sorting in the address that is what shows.
        default = leads
    name = column.name
    alias = next((one for one in shown if one.removeprefix('-') == name), '')
    if default.removeprefix('-') == name:
        goes = _other_way(default) if leads == default else ''
    else:
        ways = [f'-{name}', name] if column.column.initial_sort_descending else [name, f'-{name}']
        goes = ways[1] if leads == ways[0] else '' if leads == ways[1] else ways[0]
    return alias, bool(alias) and alias == leads, goes


def _other_way(alias):
    return alias.removeprefix('-') if alias.startswith('-') else f'-{alias}'


class _TableOrder:
    """The order of one table. ``default`` holds the columns that the default order goes by, as aliases."""

    def __init__(self, table, user, extra_columns):
        self.table = table
        self.model = getattr(table._meta, 'model', None) or getattr(table.data.data, 'model', None)
        self.user = user
        self.extra_columns, self.concealed = dict(extra_columns or ()), _hidden_in_code(table)
        self.shown = {column.name for column in table.columns.iterorderable() if column.visible}
        self.default = OrderByTuple(())
        #: The column that the rows go by before all others, '' where that is no column; and in the default order.
        self.leads = self.default_leads = ''
        #: The columns of the default order that follow the clicked ones.
        self.behind = []
        self.from_address = False
        #: What the address asked for, and the ``RequestConfig`` that read it and cut the pages.
        self.asked, self.config = (), None
        #: The rows and their order where the code changed them before an address was read.
        self.replaced = None
        self._withheld = None

    def begin(self, setting, given):
        self.setting, self.given, self.given_rows = tuple(setting or ()), given, self.table.data.data
        self.start(setting, given)
        self.settle()

    def settle(self):
        self.settled = self.table.data.data, self.table._order_by

    def is_current(self):
        """False once the code has sorted or replaced the rows itself."""
        rows, order_by = self.settled
        return rows is self.table.data.data and order_by is self.table._order_by

    def are_ours(self, rows):
        return rows is self.result or rows is self.clicked

    def is_asked_by(self, name):
        """Do the setting or the address name this column, under any name of its field?"""
        names = {alias.removeprefix('-') for alias in map(str, (*self.setting, *self.asked))}
        return name in names or any(
            _is_or_leads_over(_spelled(self.model, _bare(one)), _spelled(self.model, name)) for one in names)

    def again(self):
        """Put the rows back and sort them by what may be used now, and cut the pages again."""
        table, config, page = self.table, self.config, getattr(self.table, 'page', None)
        if self.replaced:
            table.data.data, table._order_by = self.replaced
            self.settle()
        else:
            table.data.data = self.given_rows
            table.dlux_order = type(self)(table, self.user, self.extra_columns)
            table.dlux_order.begin(self.setting, self.given)
        if config is not None:
            config.configure(table)
        if page is not None and table.page is page:
            table.paginate(page=page.number, per_page=page.paginator.per_page)

    def set_default(self, marks):
        """``marks``: per key of the default order its column, or None."""
        self.default = OrderByTuple([mark for mark in marks if mark])
        self.leads = self.default_leads = str(marks[0] or '') if marks else ''

    def default_follows(self):
        return True

    # What the sources say
    def sources(self, setting, given):
        """``(source, keys)``, the first ones first."""
        if setting and self.table.orderable is not False:
            yield SETTING, setting
        if given is not None:
            yield VIEW, _aliases(given)
        elif self.table._meta.order_by:
            yield CLASS, _aliases(self.table._meta.order_by)

    def column(self, name):
        column = self.table.columns[name] if name in self.table.columns else None
        if column is None or not column.orderable:
            return None
        if self.from_address and name in _hidden_in_code(self.table):
            return None
        return column

    def paths(self, column, down):
        """The lookups that a column sorts by, as django-tables2 would choose them."""
        by = column.column.order_by or OrderByTuple((column.accessor,))
        return [str(alias.for_queryset()) for alias in (by.opposite if down else by)]

    # What a key may not go by
    def withheld(self):
        """The lookups of the columns that this one table was built without, in the names of their fields."""
        if self._withheld is None:
            self._withheld = set()
            for name, column in (*type(self.table).base_columns.items(), *self.extra_columns.items()):
                if column is None or name in self.table.columns or name in _ENTRY_TIMES:
                    continue
                self._withheld |= {_spelled(self.model, _bare(path))
                                   for path in (name, column.accessor or name, *(column.order_by or ()))}
        return self._withheld

    def refuse(self, source, name, path, field, column=None):
        """Raise when a key that has no shown column may not be used by ``source``."""
        spelled = _spelled(self.model, path)
        if source in (SETTING, CLASS) and column is None:
            paths = [spelled]
            if _is_link(field, path):
                paths += [f'{spelled}__{_spelled(field.related_model, inner)}'
                          for inner in default_order_names(field.related_model)]
            if any(_is_or_leads_over(one, lookup) for one in paths for lookup in self.withheld()):
                raise _NotForThisReader(name)
        if source != SETTING or name in self.shown:
            return
        gated = {'scope', *record_visibility_column_names()} - _ENTRY_TIMES
        if (name in self.concealed
                or (column is None and any(_is_or_leads_over(spelled, _spelled(self.model, one)) for one in self.concealed))
                or gated.intersection(spelled.split('__'))
                or any(part in path.casefold() for part in SENSITIVE_FIELD_PARTS)
                or isinstance(field, (BinaryField, FileField, JSONField))):
            raise _NotForThisReader(name)

    def skipped(self, source, alias, error):
        """Say once in the log that a key of the setting or of the code does not work."""
        if source == CLICK or isinstance(error, _NotForThisReader):
            return
        place = getattr(getattr(self.model, '_meta', None), 'label_lower', '') or type(self.table).__qualname__
        if (place, source, alias) not in _reported:
            _reported.add((place, source, alias))
            logger.warning('Table %s: the sorting key %r (%s) cannot be used and is skipped: %s', place, alias, source, error)

    def click(self, names):
        """Sort by the clicked columns first. Without a usable one the default order stays, and shows as such;
        rows that the code put there meanwhile stay as they are."""
        ours = self.are_ours(self.table.data.data)
        try:
            marks = self.sort(names)
        except Exception:
            logger.warning('Table %s cannot be sorted by %r.', type(self.table).__qualname__, tuple(names), exc_info=True)
            marks = None
        if not (marks or ours):
            self.leads, self.behind, self.table._order_by = '', [], OrderByTuple(())
            return
        if not marks:
            self.table.data.data = self.result
        self.leads = str(marks[0]) if marks else self.default_leads
        clicked = {str(mark).removeprefix('-') for mark in marks or ()}
        self.behind = [str(mark) for mark in self.default if str(mark).removeprefix('-') not in clicked
                       ] if marks and self.default_follows() else []
        self.table._order_by = OrderByTuple(marks or self.default)


class _RowsOrder(_TableOrder):
    """The order of a queryset."""

    def start(self, setting, given):
        table = self.table
        self.rows = self.result = self.clicked = rows = without_hidden_order(self.user, with_near(table.data.data))
        query = rows.query
        #: Rows that stand for more than one record, or whose order cannot be changed freely.
        self.special = bool(query.combinator or query.distinct_fields or query.extra_order_by
                            or query.values_select or rows._fields is not None or isinstance(query.group_by, tuple))
        self.terms = []
        #: The order the view gave, and whether the class adds one of its own behind every order.
        self.given_terms = [] if self.special or query.is_sliced else _forwards(rows)[1]
        self.sorts_behind = type(table).order_by is not Table.order_by
        if query.is_sliced:
            for column in table.columns.iterall():
                self.not_sortable(column)
        else:
            self.check_columns()
            self.choose(setting, given)
        table.data.data = self.result
        table._order_by = self.default

    def choose(self, setting, given):
        rows = self.rows
        for source, keys in self.sources(setting, given):
            if source == SETTING and rows.query.distinct_fields:
                continue  # The database wants the order of such rows to begin with their own fields.
            read, terms, marks = self.keys(rows, keys, source)
            if terms:
                if source == SETTING and self.sorts_behind:
                    terms = [*terms, *self.given_terms]
                self.rows, self.terms = read, terms
                self.set_default(marks)
                self.result = full_first(self.ordered(read, terms))
                return
        if not self.special:
            self.rows, self.terms = _forwards(rows)
        self.set_default(self.marks(self.terms if not self.special else _forwards(rows)[1]))
        if not self.special and rows._result_cache is None:
            self.result = full_first(self.ordered(self.rows, self.terms))

    def default_follows(self):
        return not (self.special or self.sorts_behind)

    def sort(self, names):
        current = self.table.data.data
        rows, terms, marks = self.keys(self.rows if self.are_ours(current) else current, names, CLICK)
        if terms:
            rows = self.ordered(rows, terms if self.special else [*terms, *(self.given_terms if self.sorts_behind else self.terms)])
            # A pressed header sorts the records that miss a word among the others; the code's own order does not.
            self.table.data.data = self.clicked = rows if self.from_address else full_first(rows)
        return marks

    def keys(self, rows, aliases, source):
        """``(rows, terms, marks)`` of the usable ones among ``aliases``."""
        terms, marks = [], []
        for alias in aliases:
            try:
                rows, more, mark = self.key(rows, str(alias), source)
            except Exception as error:
                self.skipped(source, alias, error)
                continue
            terms += more
            marks.append(mark)
        return rows, terms, marks

    def key(self, rows, alias, source):
        name = alias.removeprefix('-')
        column = self.column(name)
        if column is None:
            if self.special or source == CLICK:
                raise FieldError(f'{name} is not a column to sort by.')
            if source == SETTING and name.split('__')[0] in rows.query.annotations:
                raise _NotForThisReader(name)
            # The column that shows this field may have another name.
            terms, mark = [alias], next(iter(self.marks([alias])), None)
        else:
            changed, does_it_all = column.order(rows, alias.startswith('-'))
            if does_it_all:
                if source == SETTING:
                    self.refuse(source, name, name, None, column)
                terms = _forwards(changed)[1]
                if any(order_tells(self.user, changed, term) for term in terms):
                    raise _NotForThisReader(name)
                return changed, terms, alias
            terms, mark = self.paths(column, alias.startswith('-')), alias
        for term in terms:
            path = term.removeprefix('-')
            field = _field(rows, path, thoroughly=True)
            self.refuse(source, name, path, field, column)
            if order_tells(self.user, rows, term):
                raise _NotForThisReader(name)
        return rows, terms, mark

    def check_columns(self):
        """A header that sorts by nothing is no link: the click would end in an error."""
        # Rows that are distinct by a field can only be sorted by that field.
        distinct = set(self.rows.query.distinct_fields)
        for column in self.table.columns.iterall():
            if column.orderable and not _sorts_itself(self.table, column):
                try:
                    for path in self.paths(column, False):
                        _field(self.rows, path.removeprefix('-'))
                        if distinct and path.removeprefix('-') not in distinct:
                            raise FieldError(path)
                except Exception:
                    self.not_sortable(column)

    def not_sortable(self, column):
        if column.name in self.extra_columns:
            # Handed in by the view, which may keep it for the next request.
            column.column = copy.copy(column.column)
        column.column.orderable = False
        self.shown.discard(column.name)

    def ordered(self, rows, terms):
        raw = tuple(rows.query.extra_order_by)
        if raw and raw == tuple(terms[:len(raw)]):
            return without_hidden_order(self.user, rows)  # An order_<name>() with SQL of its own.
        if self.special or _is_settled(rows.query):
            return without_hidden_order(self.user, rows.order_by(*terms) if terms else rows)
        out, seen, down, decided = [], set(), True, False
        pk = rows.model._meta.pk
        for term in terms:
            name, kind = _name(term), isinstance(term, str)
            if name and (name, kind) in seen:
                continue
            seen.add((name, kind))
            out += _empty_last(rows, term)
            down = term.descending if isinstance(term, OrderBy) else kind and term.startswith('-')
            decided = name in ('?', 'pk', pk.name, pk.attname) or isinstance(term, Random)
            if decided:
                break
        if not out:
            out = self.last_added(rows.model)
        elif not decided:
            out.append('-pk' if down else 'pk')
        return without_hidden_order(self.user, rows.order_by(*out))

    def last_added(self, model):
        key = model._meta.pk
        while key.remote_field:
            key = key.target_field
        if not isinstance(key, IntegerField):
            for field in model._meta.concrete_fields:
                if getattr(field, 'auto_now_add', False) and not hides_order(self.user, model, field.name):
                    return [f'-{field.name}', '-pk']
        return ['-pk']

    def marks(self, terms):
        """The aliases of the columns that ``terms`` begin with."""
        names = []
        for term in terms:
            name = _name(term)
            if not name:
                break
            names.append((name, term.descending if isinstance(term, OrderBy) else
                          isinstance(term, str) and term.startswith('-')))
        columns = {}
        for column in self.table.columns.iterorderable():
            if column.visible and not _sorts_itself(self.table, column):
                for alias, down in ((column.name, False), (f'-{column.name}', True)):
                    key = tuple((path.removeprefix('-'), path.startswith('-')) for path in self.paths(column, down))
                    columns.setdefault(key, alias)
        marks, at = [], 0
        while at < len(names):
            length = next((n for n in range(len(names) - at, 0, -1) if tuple(names[at:at + n]) in columns), 0)
            if not length:
                break
            marks.append(columns[tuple(names[at:at + length])])
            at += length
        return marks


class _ListOrder(_TableOrder):
    """The order of a list: what is equal keeps the place it has there."""

    def start(self, setting, given):
        self.rows = self.result = self.clicked = self.table.data.data
        if self.model is None and self.rows and hasattr(self.rows[0], '_meta'):
            self.model = type(self.rows[0])
        self.paths_of_default = []
        for source, keys in self.sources(setting, given):
            paths, marks = self.keys(keys, source)
            if paths:
                self.paths_of_default = paths
                self.set_default(marks)
                self.table.data.data = self.result = _sorted(self.rows, paths)
                break
        self.table._order_by = self.default

    def sort(self, names):
        paths, marks = self.keys(names, CLICK)
        if paths:
            current = self.table.data.data
            self.table.data.data = self.clicked = _sorted(
                self.rows if self.are_ours(current) else current, [*paths, *self.paths_of_default])
        return marks

    def keys(self, aliases, source):
        paths, marks = [], []
        for alias in map(str, aliases):
            name = alias.removeprefix('-')
            column = self.column(name)
            try:
                if column is not None:
                    more = self.paths(column, alias.startswith('-'))
                    for path in more if source == SETTING else ():
                        self.refuse(source, name, path.removeprefix('-'), None, column)
                    marks.append(alias)
                else:
                    if source == CLICK or not hasattr(self.model, '_meta'):
                        raise FieldError(f'{name} is not a column to sort by.')
                    field = _field(self.model._base_manager.all(), name)
                    self.refuse(source, name, name, field)
                    if hides_order(self.user, self.model, name):
                        raise _NotForThisReader(name)
                    more = [alias]
                    marks.append(None)
            except Exception as error:
                self.skipped(source, alias, error)
                continue
            paths += more
        return paths, marks


#: ``path``: the one lookup that a key goes by, '' where it is more or a method of the table;
#: ``needs_column``: only a shown column with a sortable header makes it usable.
Usable = namedtuple('Usable', 'path terms needs_column')


class SettingKeys:
    """Which names the administrator's sorting may go by in ``table``, a table without rows: the
    rules of a drawn table, asked without reading a record."""

    def __init__(self, table, user):
        drawn = getattr(table, 'dlux_order', None)
        order = self.order = _RowsOrder(table, user, getattr(drawn, 'extra_columns', ()))
        order.rows, order.special = table._meta.model._base_manager.all(), False
        order.check_columns()

    def look(self, name):
        """``Usable``, or None."""
        order, shown = self.order, self.order.shown
        for needs_column in (False, True) if name in shown else (False,):
            order.shown = shown if needs_column else ()
            try:
                _rows, terms, _mark = order.key(order.rows, name, SETTING)
            except _NotForThisReader:
                continue
            except Exception:
                return None
            finally:
                order.shown = shown
            plain = len(terms) == 1 and isinstance(terms[0], str) and (
                name not in order.table.columns or not _sorts_itself(order.table, order.table.columns[name]))
            return Usable(terms[0] if plain else '', terms, needs_column)
        return None

    def tells(self, user, found):
        """Is a field that ``found`` goes by hidden from ``user``?"""
        return any(order_tells(user, self.order.rows, term) for term in found.terms)


def _aliases(value):
    return [str(alias) for alias in (value.split(',') if isinstance(value, str) else value or ())]


def _bare(path):
    return str(path).lstrip('-').replace('.', '__')


def _is_or_leads_over(path, lookup):
    return path == lookup or path.startswith(f'{lookup}__')


def _spelled(model, path):
    """``path`` in the names of its fields: a link may be asked for by its column too (``owner_id``), a key as ``pk``."""
    steps = path.split('__')
    for at, step in enumerate(steps):
        try:
            field = model._meta.pk if step == 'pk' else model._meta.get_field(step)
        except (AttributeError, FieldDoesNotExist):
            break
        steps[at], model = field.name, field.related_model
    return '__'.join(steps)


def _sorts_itself(table, column):
    from django_tables2 import Column

    return hasattr(table, f'order_{column.name}') or type(column.column).order is not Column.order


def _way(rows, path):
    """``(can be empty, last field, what is left over)`` of a path from ``rows``.

    Without a field where only the database knows what the name stands for.
    """
    query, first = rows.query, path.split('__')[0]
    if first in query.annotations:
        return True, None, ()
    if first in query.extra:
        return False, None, ()
    steps, field, _targets, rest = query.names_to_path(path.split('__'), rows.model._meta)
    if any(step.m2m for step in steps):
        raise FieldError(f'{path} leads to many records.')
    empty = (getattr(field, 'null', False) or (rest and isinstance(field, JSONField))
             or any(not step.direct or step.filtered_relation or getattr(step.join_field, 'null', False) for step in steps))
    return bool(empty), field, rest


def _is_link(field, path):
    return (field is not None and field.is_relation and field.related_model is not None
            and path.split('__')[-1] not in ('pk', getattr(field, 'attname', None)))


def _field(rows, path, thoroughly=False, seen=()):
    """The field at the end of ``path``. Raises when the rows cannot be sorted by it, or would become more."""
    if rows.query.combinator:
        _compile(rows, path)
        return None
    _empty, field, rest = _way(rows, path)
    link = _is_link(field, path)
    if link and field.related_model not in seen:
        target = field.related_model
        for name in default_order_names(target):
            if name != '?':
                _field(target._base_manager.all(), name, seen=(*seen, target))
    if rest or field is None or (link and thoroughly):
        _compile(rows, path)
    return field


def _compile(rows, term):
    """Let Django work the order out. Raises when it cannot."""
    query = rows.query.clone()
    query.clear_ordering(force=True)
    query.add_ordering(term)
    query.get_compiler(rows.db).get_order_by()


def _forwards(rows):
    """``(rows, terms)``: what the rows are ordered by, with a ``reverse()`` worked into the terms."""
    query = rows.query
    terms = _own_terms(query)
    if not terms and query.default_ordering and query.group_by is True:
        # Counted records: Django drops the order of their model by itself.
        terms = [term for term in query.get_meta().ordering or () if _keeps_the_groups(rows, term)]
    if query.standard_ordering or query.extra_order_by:
        return rows, terms
    rows = rows.all()
    rows.query.standard_ordering = True
    return rows, [_turned(term) for term in terms]


def _keeps_the_groups(rows, term):
    try:
        return bool(_name(term)) and (_name(term) == '?' or bool(_field(rows, _name(term))))
    except Exception:
        return False


def _turned(term):
    if isinstance(term, str):
        return term if term == '?' else term.removeprefix('-') if term.startswith('-') else f'-{term}'
    if not hasattr(term, 'resolve_expression'):
        return term
    term = term.copy() if isinstance(term, OrderBy) else term.asc()
    term.reverse_ordering()
    return term


def _name(term):
    """The lookup that a term goes by, or None for a calculation."""
    if isinstance(term, OrderBy):
        term = term.expression
    return term.lstrip('+-') if isinstance(term, str) else getattr(term, 'name', None) if isinstance(term, F) else None


def _empty_last(rows, term):
    """``term`` with empty values last, as one or two terms; as it came where it says so itself or cannot be known."""
    marked = isinstance(term, OrderBy)
    if term == '?' or (marked and (term.nulls_first or term.nulls_last)) or not _name(term):
        return [term]
    path = _name(term)
    try:
        empty, field, rest = _way(rows, path)
    except Exception:
        return [term]
    if isinstance(term, str) and _is_link(field, path):
        # Named as text, a link goes by the order of its own model.
        return [IsNull(F(path), True).asc(), term] if empty else [term]
    value = F(path)
    if isinstance(field, (CharField, FileField, TextField)) and field.blank and not rest:
        value, empty = _Filled(value), True
    down = term.descending if marked else isinstance(term, str) and term.startswith('-')
    return [OrderBy(value, descending=down, nulls_last=True)] if empty else [term]


def _sorted(rows, aliases):
    """A list by several paths, empty values last. Values that cannot be compared go by their text."""
    rows = list(rows)
    for alias in reversed(aliases):
        accessor, down = Accessor(alias.removeprefix('-')), alias.startswith('-')
        filled, empty = [], []
        for row in rows:
            value = accessor.resolve(row, quiet=True)
            if value is None or (isinstance(value, str) and not value):
                empty.append(row)
            else:
                filled.append((value, row))
        try:
            filled.sort(key=lambda pair: pair[0], reverse=down)
        except TypeError:
            filled.sort(key=lambda pair: _as_text(pair[0]), reverse=down)
        rows = [row for _value, row in filled] + empty
    return rows


def _as_text(value):
    return value.isoformat() if isinstance(value, date) else str(value)
