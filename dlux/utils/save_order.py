"""dlux.utils.save_order — the order that people give to the records of a model by hand.

A model names the whole-number field that holds it, ``dlux_order_field = 'position'``, or
``'-position'`` when the highest number comes first. ``put_in_order()`` stores what a list
that waits for "Save order" sends: the records it shows, before and after.

The records that were shown exchange their numbers and no other record is written. Only where
the shown ones have equal or empty numbers do the records around them get different ones too,
those that the person may see. ``dlux_order_within = 'product'`` keeps that to the records of
the same product, where each product's photos count from 1.
"""
from django.core.exceptions import FieldDoesNotExist
from django.db import models, router, transaction
from django.db.models import Case, F, Max, Value, When
from django.db.models.functions import Cast

from .authorization import without_hidden_order
from .users import visible_rows

BATCH = 500


class Gone(Exception):
    """A record of the list is not there any more, or never was for this person."""


class Mixed(Exception):
    """The records belong to several parents (``dlux_order_within``), so they are no one list."""


class Changed(Exception):
    """Somebody else put the records in another order meanwhile: ``order`` holds it."""

    def __init__(self, order):
        super().__init__('The records are in another order by now.')
        self.order = order


def order_field(model):
    """``(field, whether the highest number comes first)`` of ``model``, or ``(None, False)``."""
    declared = getattr(model, 'dlux_order_field', None)
    if not isinstance(declared, str):
        return None, False
    try:
        field = model._meta.get_field(declared.removeprefix('-'))
    except FieldDoesNotExist:
        return None, False
    usable = isinstance(field, models.IntegerField) and not field.primary_key
    return (field, declared.startswith('-')) if usable else (None, False)


def parent_column(model):
    """The column of ``dlux_order_within``, whose records are one list each, or ``None``.

    Raises ``FieldDoesNotExist`` for a name that is no column of ``model``.
    """
    name = getattr(model, 'dlux_order_within', None)
    if not name:
        return None
    field = model._meta.get_field(name)
    if not field.concrete or field.many_to_many:
        raise FieldDoesNotExist(f"{model._meta.label} has no column '{name}'.")
    return field.attname


def put_in_order(user, model, order, before):
    """Give the records ``order`` (keys of ``model``) that sequence, and return how many got another number.

    ``before`` is the sequence in which the person saw them. Raises ``Gone``, ``Mixed`` or
    ``Changed`` without having written anything. The caller has checked the permission.
    """
    field, backwards = order_field(model)
    parent = parent_column(model)
    using = router.db_for_write(model)
    everything = model._base_manager.using(using)
    if backwards:
        order, before = order[::-1], before[::-1]
    chosen = set(order)
    with transaction.atomic(using=using):
        shown_to = visible_rows(user, model, model._default_manager.using(using)).order_by().values('pk')
        rows = everything.filter(pk__in=shown_to)
        shown = rows.filter(pk__in=order)
        numbers = dict(shown.order_by().values_list('pk', field.name))
        if numbers.keys() != chosen:
            raise Gone
        if None in numbers.values() or len(set(numbers.values())) < len(numbers):
            # The records around them change too. Two people who each lock their own page first would wait for each other.
            _locked(_one_list(rows, shown, parent), field)
        numbers = _locked(shown, field)
        if numbers.keys() != chosen:
            raise Gone
        rows = _one_list(rows, shown, parent)
        held = [numbers[pk] for pk in order]
        if _rising(held, strictly=True):
            return 0
        if not _rising([numbers[pk] for pk in before if numbers[pk] is not None]):
            now = _sequence(user, shown, field, backwards)
            raise Changed(now[::-1] if backwards else now)
        if None not in held and len(set(held)) == len(held):
            changed = {pk: number for pk, number in zip(order, sorted(held)) if numbers[pk] != number}
        else:
            numbers = _locked(rows, field)
            # A record that somebody has added since is not among the locked ones.
            sequence = [pk for pk in _sequence(user, rows, field, backwards) if pk in numbers]
            if not chosen <= set(sequence):
                raise Gone
            changed = _renumbered(sequence, numbers, order)
        _store(model, field, changed, using)
    return len(changed)


def _one_list(rows, shown, parent):
    """Those of ``rows`` that belong to the parent of the ``shown`` ones; all without a ``parent`` column."""
    if not parent:
        return rows
    parents = set(shown.order_by().values_list(parent, flat=True))
    if len(parents) > 1:
        raise Mixed
    of_parent, = parents
    return rows.filter(**({f'{parent}__isnull': True} if of_parent is None else {parent: of_parent}))


def _locked(rows, field):
    return dict(rows.order_by('pk').select_for_update().values_list('pk', field.name))


def _rising(numbers, strictly=False):
    if strictly and None in numbers:
        return False
    return all(one < other or (one == other and not strictly) for one, other in zip(numbers, numbers[1:]))


def _sequence(user, rows, field, backwards):
    """The keys of ``rows`` from the lowest number up, empty ones last, equal ones as the model sorts them."""
    number = F(field.name)
    first = number.desc(nulls_first=True) if backwards else number.asc(nulls_last=True)
    # A relation to many in the model's ordering repeats a record.
    ordered = without_hidden_order(user, rows.order_by(first, *rows.model._meta.ordering, 'pk'))
    keys = list(dict.fromkeys(ordered.values_list('pk', flat=True)))
    return keys[::-1] if backwards else keys


def _renumbered(sequence, numbers, order):
    """``{key: number}`` for the records whose number changes when ``order`` takes the places its records hold."""
    moved, others = set(order), iter(order)
    touched = {numbers[pk] for pk in order}
    changed, last, last_was = {}, None, None
    for place in sequence:
        number = was = numbers[place]
        if was is None:
            if None in touched:
                number = 1 if last is None else last + 1
        elif last is not None and (was < last or (was == last and (was in touched or last != last_was))):
            number = last + 1
        last, last_was = number, was
        pk = next(others) if place in moved else place
        if numbers[pk] != number:
            changed[pk] = number
    return changed


def _store(model, field, changed, using):
    # The field of a parent model is in the parent's table, which may have another key.
    rows, key = field.model._base_manager.using(using), field.model._meta.pk.name
    if field.model is not model._meta.concrete_model:
        keys = dict(model._base_manager.using(using).filter(pk__in=changed).values_list('pk', key))
        changed = {keys[pk]: number for pk, number in changed.items()}
    if changed and _is_unique(field):
        # Two records cannot hold one number, not even while they exchange it.
        highest = max(rows.aggregate(highest=Max(field.name))['highest'] or 0, *changed.values())
        _write(rows, field, {pk: highest + step for step, pk in enumerate(changed, 1)})
    _write(rows, field, changed)


def _write(rows, field, changed):
    keys = list(changed)
    for start in range(0, len(keys), BATCH):
        batch = keys[start:start + BATCH]
        number = Case(*(When(pk=pk, then=Value(changed[pk])) for pk in batch), output_field=field)
        rows.filter(pk__in=batch).update(**{field.name: Cast(number, output_field=field)})


def _is_unique(field):
    meta = field.model._meta
    return field.unique or any(field.name in names for names in meta.unique_together) or any(
        isinstance(rule, models.UniqueConstraint) and field.name in rule.fields for rule in meta.constraints)
