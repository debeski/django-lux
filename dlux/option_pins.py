"""What a person pinned to their Overview: an ordered list of unit ids in ``Profile.pins``.

An id is one of ``dlux.option_units``. It grants nothing: only units that
``visible_units()`` gives for the request are stored and drawn. One that is gone, or that
the person may not see at the moment, is left out without a word and stays in the list, so it
is back at its place when it returns.

The page adds, removes and orders; it never sends the whole list, because it does not know
the pins it did not get. Every change is one locked write of ``pins`` alone.
"""
from django.apps import apps
from django.db import transaction

from .option_units import visible_units
from .utils.common import get_user_profile

#: Pins that can be seen at once, and stored ones including those that are not.
SHOWN_LIMIT = 40
KEPT_LIMIT = 200


class PinsRefused(ValueError):
    """A change that is not made. ``text_key`` names the text that says why."""

    def __init__(self, text_key):
        super().__init__(text_key)
        self.text_key = text_key


def _ids(value):
    values = value if isinstance(value, list) else []
    return list(dict.fromkeys(entry for entry in values if isinstance(entry, str) and entry))


def stored_pins(user):
    return _ids(getattr(get_user_profile(user), 'pins', None))


def pinnable_units(request):
    return {unit_id: unit for unit_id, unit in visible_units(request).items() if unit.pinnable}


def pinned_units(request):
    """The units to draw on the Overview, in the person's order."""
    pins = stored_pins(request.user)
    if not pins:
        return []
    units = pinnable_units(request)
    return [units[unit_id] for unit_id in pins if unit_id in units][:SHOWN_LIMIT]


def pin_state(request, ids):
    """``aria-pressed`` of a pin that stands for these units: ``mixed`` when only some are pinned."""
    pinned = getattr(request, '_dlux_pinned', None)
    if pinned is None:
        pinned = request._dlux_pinned = frozenset(stored_pins(request.user))
    found = pinned.intersection(ids)
    return 'false' if not found else 'true' if len(found) == len(set(ids)) else 'mixed'


def _add(pins, ids, units):
    if not ids or any(unit_id not in units for unit_id in ids):
        raise PinsRefused('pins_unknown')
    after = pins + [unit_id for unit_id in ids if unit_id not in pins]
    if sum(unit_id in units for unit_id in after) > SHOWN_LIMIT:
        raise PinsRefused('pins_full')
    unseen = [unit_id for unit_id in after if unit_id not in units]
    dropped = set(unseen[:max(len(after) - KEPT_LIMIT, 0)])
    return [unit_id for unit_id in after if unit_id not in dropped]


def _remove(pins, ids, units):
    return [unit_id for unit_id in pins if unit_id not in ids]


def _order(pins, ids, units):
    """Put the pins the person sees in this order; the others keep their places among them."""
    seen = [unit_id for unit_id in pins if unit_id in units]
    wanted = [unit_id for unit_id in ids if unit_id in seen]
    in_order = iter(wanted + [unit_id for unit_id in seen if unit_id not in wanted])
    return [next(in_order) if unit_id in units else unit_id for unit_id in pins]


def _clear(pins, ids, units):
    return []


CHANGES = {'add': _add, 'remove': _remove, 'order': _order, 'clear': _clear}


def change_pins(request, change, ids=()):
    """Make one of ``CHANGES`` and return the ids the person sees, in order. Raises ``PinsRefused``."""
    units = pinnable_units(request)
    Profile = apps.get_model('dlux', 'Profile')
    with transaction.atomic():
        profile, _created = Profile.all_objects.get_or_create(user=request.user)
        profile = Profile.all_objects.select_for_update().get(pk=profile.pk)
        before = _ids(profile.pins)
        after = CHANGES[change](before, _ids(list(ids)), units)
        if after != before:
            profile.pins = after
            profile.save(update_fields=['pins'])
    return [unit_id for unit_id in after if unit_id in units]
