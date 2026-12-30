"""What stands in the records of a field with second labels: which language they are in, and which of them have no text in the main one.

Only for a superuser, in the step Tables and data, and never while a page opens or a setting is saved.
Contract: docs/second-labels.md, "A look at the records".
"""
import time
from collections import Counter

from .second_labels import (
    _KEYS_AT_ONCE, TURNED, _table, _type, fits, foreign_letters, language_names, languages_of, told,
)
from .utils.users import visible_rows

#: The look reads so many records from each end: habits change.
FROM_EACH_END = 1000
#: So many texts have to tell their language, and so many of a hundred the same one, before another main language is proposed.
ENOUGH, CLEAR = 20, 90
#: How long one count may take, in seconds, and how many records it shows.
MOST_SECONDS, MOST_SHOWN = 5, 100


def _texts(user, model, name):
    """``(key, text)`` of the field ``name`` of every record that ``user`` may see and that has one."""
    rows = visible_rows(user, model).filter(**{f'{name}__isnull': False}).exclude(**{name: ''})
    return rows.values_list('pk', name)


def look(user, model, name):
    """``{'verdict', 'shares'}`` from the newest and the oldest records. ``shares``: ``[[languages, of a hundred], …]``, the most frequent first.

    ``clear``: nearly all are in one language, or in one of several with the same letters. ``mixed``. ``codes``: half of them or more tell none.
    ``few``: too few to say.
    """
    rows = _texts(user, model, name)
    texts = {key: text for order in ('-pk', 'pk') for key, text in rows.order_by(order)[:FROM_EACH_END]}
    languages = list(language_names())
    found = Counter(tuple(languages_of(text, languages)) for text in texts.values())
    unsure = found.pop((), 0)
    telling = found.total()
    if len(texts) >= ENOUGH and 2 * unsure >= len(texts):
        return {'verdict': 'codes', 'shares': []}
    if telling < ENOUGH:
        return {'verdict': 'few', 'shares': []}
    ordered = found.most_common()
    # All but the first rounded up: they make a hundred, and one text of another language is not forgotten.
    others = [-(-100 * number // telling) for _its, number in ordered[1:]]
    shares = [100 - sum(others), *others]
    return {'verdict': 'clear' if shares[0] >= CLEAR else 'mixed', 'shares': [[list(its), share] for (its, _number), share in zip(ordered, shares)]}


def _turned(user, model, name, main):
    """``[(key, text), …]``, page by page, the newest first: what is in another language than ``main``. The database leaves out what cannot be."""
    rows, last, languages = _texts(user, model, name).filter(**{f'{name}__regex': foreign_letters(main)}).order_by('-pk'), None, list(language_names())
    while page := list((rows if last is None else rows.filter(pk__lt=last))[:_KEYS_AT_ONCE]):
        last = page[-1][0]
        yield [(key, text) for key, text in page if told(text, main, languages)[0] == TURNED]


def _without(model, name, main, page):
    """Those of ``page`` that have no text in ``main`` that fits."""
    rows = _table().objects.filter(
        content_type=_type(model), field_name=name, language=main, object_id__in=[str(key) for key, _text in page]).exclude(text='')
    made = dict(rows.values_list('object_id', 'original_digest'))
    return [(key, text) for key, text in page if not fits(made.get(str(key), ''), text)]


def count(user, model, name, main):
    """``{'turned', 'missing', 'more'}``: how many records are in another language than ``main``, and how many of these have no text in it.
    ``more``: there was no time to look at all of them."""
    found, until = {'turned': 0, 'missing': 0, 'more': False}, time.monotonic() + MOST_SECONDS
    for page in _turned(user, model, name, main):
        found['turned'] += len(page)
        found['missing'] += len(_without(model, name, main, page))
        if time.monotonic() > until:
            return {**found, 'more': True}
    return found


def without_main(user, model, name, main):
    """``[{'text', 'url'}, …]``: the newest records without a text in ``main``, with the address of each where it has one."""
    from .search import record_address

    missing, until = [], time.monotonic() + MOST_SECONDS
    for page in _turned(user, model, name, main):
        missing += _without(model, name, main, page)
        if len(missing) >= MOST_SHOWN or time.monotonic() > until:
            break
    missing = missing[:MOST_SHOWN]
    records = visible_rows(user, model).in_bulk([key for key, _text in missing])
    return [{'text': text, 'url': key in records and record_address(records[key]) or ''} for key, text in missing]
