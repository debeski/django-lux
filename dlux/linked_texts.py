"""Linked records in the search of a list, by their texts in the site's other languages.

Which fields of linked records a list searches, the conditions of the project's own filter say. Each of them that
asks for the typed text gets "or the field holds it in another language" beside it. Who finds a record that way
goes by the rules of the search at the top of the page: docs/search.md, "Links that the search at the top follows".
"""
import logging

from django.db.models import CharField
from django.db.models.expressions import Col
from django.db.models.lookups import Exact, In
from django.db.models.sql.where import AND, OR, WhereNode

from .middleware import get_current_user
from .search import _leaves_out, _Linked, _readable, followed_links, linked_names
from .second_labels import fields_on, keys_with
from .utils.authorization import user_has_model_permission
from .utils.pk_in import PkIn
from .utils.word_search import asks_for_a_part, conditions_of

logger = logging.getLogger('dlux')


def with_linked_texts(rows, answer, text, kept):
    """``answer``, which the filter of a list gave for ``text`` among ``rows``. ``kept`` is a dict for one search."""
    conditions, before = conditions_of(answer), conditions_of(rows)
    if (user := get_current_user()) is None:
        return answer
    try:
        children = [one if one in before else _wider(one, answer.query, user, text, kept) for one in conditions]
    except Exception:
        logger.warning('The second texts of what %s links to are not searched.', rows.model._meta.label, exc_info=True)
        return answer
    if all(new is old for new, old in zip(children, conditions)):
        return answer
    answer = answer.all()
    answer.query.where = WhereNode(children, AND)
    return answer


def _wider(condition, query, user, text, kept):
    """``condition``, or one that holds for more records."""
    if isinstance(condition, WhereNode):
        if condition.negated:
            return condition
        children = [_wider(one, query, user, text, kept) for one in condition.children]
        same = all(new is old for new, old in zip(children, condition.children))
        return condition if same else WhereNode(children, condition.connector)
    if not (text := asks_for_a_part(condition, text)):
        return condition  # The project's own restriction, whatever somebody types.
    more = [found for one in condition.lhs.flatten()
            if isinstance(one, Col) and (found := _in_other_languages(one, query, user, text, kept))]
    return WhereNode([condition, *more], OR) if more else condition


def _in_other_languages(column, query, user, text, kept):
    """The condition that ``column``, a field of a linked record, holds ``text`` in another language. None: it does not count."""
    holder, name = column.target.model, column.target.name
    if type(column.target) is not CharField or name not in fields_on(holder) or not (way := _way_to(query, column.alias)):
        return None
    if not all(_followed(user, *step[:2]) for step in way):
        return None
    *between, (_model, _link, forwards, end, _alias) = way
    if name not in linked_names(end, user) or not all(user_has_model_permission(user, step[3], 'view') for step in between):
        return None
    may_view = user_has_model_permission(user, end, 'view')
    # The page of a record shows the names of those that it links to, not of those that link to it.
    if not (may_view or forwards) or not (keys := _keys(user, end, name, text, may_view, kept)):
        return None
    conditions = [Exact(PkIn(keys, Col(column.alias, holder._meta.pk)), True)]
    for *_link, model, alias in between:
        if _leaves_out(readable := _readable(user, model)):
            conditions.append(In(Col(alias, model._meta.pk), readable.values('pk').query))
    return WhereNode(conditions)


def _way_to(query, alias):
    """``[(model, link, forwards, model it leads to, its alias), …]`` from the record of the list to the one at ``alias``.
    ``model`` has the field ``link``; not ``forwards``: it is the one that is led to. Empty for a table of the record itself."""
    joins = []
    while (join := query.alias_map[alias]).parent_alias:
        joins.insert(0, join)
        alias = join.parent_alias
    way, model, many = [], query.model, None
    for join in joins:
        link = join.join_field
        end = link.related_model
        if link.concrete and link.remote_field.parent_link:
            continue  # The rest of the same record.
        if end._meta.auto_created:
            many = next(field for field in end._meta.auto_created._meta.local_many_to_many if field.remote_field.through is end)
            continue
        if many is not None:
            forwards, link, many = link.name == many.m2m_reverse_field_name(), many, None
        else:
            forwards = link.concrete
            link = link if forwards else link.field
        way.append((model if forwards else end, link, forwards, end, join.table_alias))
        model = end
    return way


def _followed(user, model, link):
    return any(field.name == link.name for field in followed_links(model, user))


def _keys(user, model, name, text, may_view, kept):
    """The keys, in the table that has the field ``name``, of the records of ``model`` that ``user`` finds by it."""
    place = 'dlux.linked', model, name, text, user.pk
    if place not in kept:
        link, keys = keys_with(model, name, text)
        if keys and (not may_view or _leaves_out(_readable(user, model))):
            found = dict(_readable(user, model).filter(PkIn(keys, link)).values_list('pk', link))
            held = None if may_view else _Linked(user, [text], kept=kept)._held_by_name(model, (name,), set(found))
            keys = frozenset(key for record, key in found.items() if held is None or held[record])
        kept[place] = keys
    return kept[place]
