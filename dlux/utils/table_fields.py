"""dlux.utils.table_fields — which fields of its records a table shows, draws its own way, or keeps from the reader.

A file made from a list may hold a field that the list does not show, when an administrator chose it.
It must not hold one that the project keeps back there, under whatever name or path that goes.
"""
import logging
import re
import sys
from datetime import date
from importlib import import_module

from django.apps import apps
from django.utils.module_loading import module_has_submodule

from .page_tables import declared_downloads
from .record_values import as_text

logger = logging.getLogger('dlux')

#: DjangoLux takes these columns out by a setting of the site; who gets the dates in a file is for `record_values.shows`.
_DATES = {('created_at',), ('updated_at',)}


def path_of(model, name):
    """The one spelling of a path from ``model`` as a tuple of field names: ``pk``, ``press_id`` and ``get_kind_display`` are their field."""
    steps = []
    for step in str(name).replace('.', '__').split('__'):
        field = None
        if model is not None:
            for spelled in (step, *re.findall(r'^get_(\w+)_display$', step)):
                try:
                    field = model._meta.pk if spelled == 'pk' else model._meta.get_field(spelled)
                    break
                except Exception:
                    continue
        steps.append(field.name if field is not None else step)
        model = getattr(field, 'related_model', None)
    return tuple(steps)


def leads_through(path, others):
    """Is ``path`` one of ``others``, or a field of a record that one of them leads to?"""
    return any(path[:len(other)] == other for other in others)


def _touch(path, others):
    """Does ``path`` lead to one of ``others``, or through it? A linked record is often written with one of its own fields."""
    return any(path[:len(other)] == other[:len(path)] for other in others)


def _read_by(model, name, accessor):
    """The path that a column shows. A box or a button that takes the key along shows no key."""
    path = path_of(model, accessor or name)
    return path_of(model, name) if path == (model._meta.pk.name,) else path


def _paths(model, name, column):
    """What ``column`` stands for: its name and what it reads."""
    return {path_of(model, name), _read_by(model, name, column.accessor)}


def _paths_of_class(table_class, model):
    found = {path_of(model, name) for name in declared_downloads(table_class)[1]}
    found = found.union(*(_paths(model, name, column) for name, column in table_class.base_columns.items()))
    return found | {(model._meta.pk.name,)}  # No secret: the addresses of a record have it.


def declared_tables():
    """The table classes that the project's apps write in their ``tables`` module, by model.

    A function view builds its table while it runs, so its route does not name the class.
    """
    from django_tables2 import Table

    found = {}
    for config in apps.get_app_configs():
        if config.name == 'dlux' or config.name.startswith('django.') or not module_has_submodule(config.module, 'tables'):
            continue
        name = f'{config.name}.tables'
        try:
            module = import_module(name)
        except Exception:
            logger.warning('Table catalog skipped the module %s.', name, exc_info=True)
            continue
        for value in vars(module).values():
            if not isinstance(value, type) or not issubclass(value, Table):
                continue
            model = getattr(getattr(value, '_meta', None), 'model', None)
            if model is not None and (value.__module__ == name or value.__module__.startswith(f'{name}.')):
                classes = found.setdefault(model, [])
                if value not in classes:
                    classes.append(value)
    return found


def _classes(model):
    """The table classes that the project's modules hold for ``model``. One that a function makes is not among them."""
    from django_tables2 import Table

    declared_tables()  # Its modules are read by then.
    found, waiting = [], [Table]
    while waiting:
        for one in waiting.pop().__subclasses__():
            waiting.append(one)
            about = getattr(one._meta, 'model', None)
            if (about is not None and about._meta.concrete_model is model._meta.concrete_model and one not in found
                    and getattr(sys.modules.get(one.__module__), one.__qualname__, None) is one):
                found.append(one)
    return found


def fields_elsewhere(table_class):
    """The paths that another table of the same model shows and this one does not: the project may keep them from some readers."""
    model = table_class._meta.model
    others = [_paths_of_class(one, model) for one in _classes(model) if one is not table_class]
    return set().union(*others) - _paths_of_class(table_class, model) - _DATES


def shown_by_some(table_class):
    """The paths that some tables of the model show, or name for their files, and others do not."""
    model = table_class._meta.model
    all_paths = [_paths_of_class(one, model) for one in {*_classes(model), table_class}]
    return set().union(*all_paths) - set.intersection(*all_paths) - _DATES


def is_drawn(table, name, column):
    """Does the project draw the cells of ``column``? It may round there, or put stars for what a reader may not see."""
    import django_tables2 as tables

    from .second_label_lists import is_ours

    drawn = [found for part in ('render', 'value') if (found := getattr(table, f'{part}_{name}', None)) is not None]
    if not all(map(is_ours, drawn)) or {'render', 'value'} & set(vars(column)):
        return True
    kind = type(column)
    return not any(kind.render is stock.render and kind.value is stock.value for stock in (
        tables.Column, tables.DateColumn, tables.DateTimeColumn, tables.TimeColumn, tables.BooleanColumn))


def _says(cell, value):
    """Can ``value`` be read in the text ``cell``? A number with any digits, a date in any order."""
    cell, text = as_text(cell).casefold(), as_text(value).strip().casefold()
    numbers = {int(number) for number in re.findall(r'\d+', cell)}
    if isinstance(value, date):
        return value.day in numbers and bool({value.year, value.year % 100} & numbers)
    if isinstance(value, int):
        return value in numbers
    return bool(text) and re.search(rf'(?<!\w){re.escape(text)}(?!\w)', cell) is not None


def put_away(table):
    """The paths of the columns that the project hides or excludes in ``table``, as this reader's page has it.
    One that an administrator or the person put away for its looks is not among them."""
    model, names, folded = table._meta.model, set(table.columns.names()), getattr(table, 'dlux_folded_columns', ())
    found = {path_of(model, name) for name in (*(table._meta.exclude or ()), *(table.exclude or ()))}
    for name, column in table.base_columns.items():
        if name not in names:
            found |= _paths(model, name, column)
    found -= _DATES
    for bound in table.columns.iterall():
        if not bound.visible and bound.name not in folded:
            found |= _paths(model, bound.name, bound.column)
    return found


def keeps_file(table, name):
    """Does ``table`` put the column of the file field ``name`` away, and show the field in no other one?
    What its code puts away for everybody it gives where ``dlux_download_files`` names it."""
    path, model = (name,), table._meta.model
    if not _touch(path, put_away(table)):
        return False
    for_all = {path_of(model, one) for one in table._meta.exclude or ()}.union(*(
        _paths(model, one, column) for one, column in type(table).base_columns.items() if not column.visible))
    if name in (declared_downloads(table)[2] or ()) and _touch(path, for_all):
        return False
    folded = getattr(table, 'dlux_folded_columns', ())
    return not any(_touch(path, [_read_by(model, bound.name, bound.accessor)])
                   for bound in table.columns.iterall() if bound.visible or bound.name in folded)


class TableFields:
    """Asks one table, as this reader's page shows it, for the fields of its records."""

    def __init__(self, table):
        self.table = table
        self.model = table._meta.model
        self.named = {path_of(self.model, name) for name in declared_downloads(table)[1]}
        self.elsewhere = fields_elsewhere(type(table))
        self.kept, self.shown, self._visible, self._answers = put_away(table), {}, set(), {}
        folded = getattr(table, 'dlux_folded_columns', ())
        for bound in table.columns.iterall():
            if bound.column.exclude_from_export or (not bound.visible and bound.name not in folded):
                self.kept |= _paths(self.model, bound.name, bound.column)
                continue
            self._visible.add(bound.name)
            path = _read_by(self.model, bound.name, bound.accessor)
            if path not in self.shown or self._draws(self.shown[path]):
                self.shown[path] = bound

    def _draws(self, bound):
        return is_drawn(self.table, bound.name, bound.column)

    def column(self, name):
        """The column that shows ``name``, which is a column's name or a path; None without one."""
        if name in self.table.columns.names():
            return self.table.columns[name] if name in self._visible else None
        return self.shown.get(path_of(self.model, name))

    def keeps(self, name):
        """Is ``name``, which no column shows, kept from this reader? What the table's code names for its files is not,
        unless it is hidden here."""
        if name not in self._answers:
            self._answers[name] = self._keeps(name)
        return self._answers[name]

    def _keeps(self, name):
        if name in self.table.columns.names():
            return True
        path = path_of(self.model, name)
        if _touch(path, self.kept):
            return True
        if path in self.named:
            return False
        drawn = [shown for shown, bound in self.shown.items() if self._draws(bound)]
        return _touch(path, drawn) or _touch(path, self.elsewhere)

    def keeps_value(self, record, name, value):
        """May ``value``, of ``record`` at ``name``, not stand in the name of a file? Where the project draws the cell, the cell has to say it."""
        bound = self.column(name)
        if bound is None:
            return self.keeps(name)
        if not self._draws(bound):
            return False
        from django_tables2.rows import BoundRow

        return not _says(BoundRow(record, self.table).get_cell_value(bound.name), value)
