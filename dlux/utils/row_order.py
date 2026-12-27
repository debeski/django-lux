"""dlux.utils.row_order — the order of rows does not tell about a hidden field.

A field that a person may not see (``dlux_field_permissions``) would still give away the
sequence of its values where the rows are sorted by it. Django itself works the order out
here, with every name, link, annotation, condition and subquery in it; what is asked is
each column and each join of the result.

``hidden_of(model)`` gives the names of the fields hidden from the reader. The functions
that take a user are in ``dlux.utils.authorization``.
"""
import re

from django.db.models import F, Model, QuerySet, Subquery
from django.db.models.expressions import Col, RawSQL
from django.db.models.fields.reverse_related import ForeignObjectRel
from django.db.models.sql.query import Query

from ..access import declaring_models


def _hides_anything(hidden_of):
    return any(hidden_of(model) for model in declaring_models())


def without_hidden_order(hidden_of, rows):
    """``rows`` without the parts of their order that go by a field hidden from the reader.

    The order a view gave counts like the model's own. The rest of it stays; the newest
    records come first where nothing is left, and among equals. A list keeps its order, and
    so does a slice or a combined query, which ``in_visible_order()`` settles.
    """
    if not isinstance(rows, QuerySet) or not _hides_anything(hidden_of) or _is_settled(rows.query):
        return rows
    terms, telling = split_order(hidden_of, rows)
    if not telling:
        return rows
    kept = [term for term in terms if not any(term is one for one in telling)]
    if rows.query.extra_order_by:
        ordered = rows.order_by().extra(order_by=[*kept, *_ties(hidden_of, rows, kept, raw=True)])
    else:
        ordered = rows.order_by(*kept, *_ties(hidden_of, rows, kept))
    cache = rows._result_cache
    if cache is not None:
        # Read already, maybe with something the view put on the records: the same ones, in the new order.
        if all(isinstance(row, Model) for row in cache):
            place = {pk: at for at, pk in enumerate(ordered.values_list('pk', flat=True))}
            ordered._result_cache = sorted(cache, key=lambda row: place.get(row.pk, len(place)))
            ordered._prefetch_done = rows._prefetch_done
    return ordered


def in_visible_order(hidden_of, rows):
    """``without_hidden_order()`` for a table or a file: a slice or a combined query is read, and then sorted."""
    if not isinstance(rows, QuerySet) or not _is_settled(rows.query):
        return without_hidden_order(hidden_of, rows)
    if not _hides_anything(hidden_of) or not split_order(hidden_of, rows)[1]:
        return rows
    read = list(rows)
    if all(isinstance(row, Model) for row in read):
        return sorted(read, key=lambda row: row.pk, reverse=True)
    return sorted(read, key=repr)


def order_tells(hidden_of, rows, term):
    """Would sorting ``rows`` by ``term``, a name or an expression, go by a field hidden from the reader?"""
    return _hides_anything(hidden_of) and _term_tells(hidden_of, rows.query, term, rows.db)


def _is_settled(query):
    return bool(query.is_sliced or query.combinator or query.distinct_fields)


def _own_terms(query):
    """What ``query`` is ordered by, as Django chooses it."""
    if query.extra_order_by:
        return list(query.extra_order_by)
    if query.order_by or not query.default_ordering:
        return list(query.order_by)
    meta = query.get_meta()
    # Django leaves the model's order out of a grouped query by itself.
    return list(meta.ordering or ()) if meta and query.group_by is None else []


def split_order(hidden_of, rows):
    """``(all, telling)`` terms of the order of ``rows``."""
    query, terms = rows.query, _own_terms(rows.query)
    if not terms and query.combinator:
        # Nothing orders the whole: the parts come as they are read.
        parts = [(part, term) for part in query.combined_queries for term in _own_terms(part)]
        return [term for _part, term in parts], [term for part, term in parts if _term_tells(hidden_of, part, term, rows.db)]
    return terms, [term for term in terms if _term_tells(hidden_of, query, term, rows.db)]


def _ties(hidden_of, rows, kept, raw=False):
    """What decides among equal rows, so that the database does not choose an order of its own."""
    query, pk = rows.query, rows.model._meta.pk.name
    if any(isinstance(term, str) and term.lstrip('+-') in ('pk', pk) for term in kept):
        return []
    if not isinstance(query.group_by, tuple) and not (query.distinct and query.has_select_fields):
        return ['-pk']
    if raw:
        return []
    # Another key would change the groups; the shown values are part of them.
    names = [*query.values_select, *query.annotation_select]
    return [F(name) for name in names if not _term_tells(hidden_of, query, F(name), rows.db)]


def _term_tells(hidden_of, query, term, using):
    while query.combinator:
        # The first part names the columns of a combined query.
        query = query.combined_queries[0]
    raw = bool(query.extra_order_by) and isinstance(term, str) and term in query.extra_order_by
    query = query.clone()
    query.clear_ordering(force=True)
    if raw:
        query.extra_order_by = (term,)
    else:
        try:
            query.add_ordering(term)
        except Exception:
            return True
    return _order_of_query_tells(hidden_of, query, (), using)


def _order_of_query_tells(hidden_of, query, around, using):
    try:
        terms = [resolved for resolved, _sql in query.get_compiler(using).get_order_by()]
    except Exception:
        # An order that cannot be looked into is not trusted.
        return True
    return any(_tells(hidden_of, term, (*around, query), using) for term in terms)


def _tells(hidden_of, term, queries, using):
    """Does ``term``, resolved by Django in the last of ``queries``, read a hidden field?"""
    if term is None:
        return False
    if isinstance(term, Col):
        return _column_tells(hidden_of, term, queries, using)
    if isinstance(term, Subquery):
        term = term.query
    if isinstance(term, Query):
        inner = (*queries, term)
        if any(_raw_tells(hidden_of, sql) for sql, _params in term.extra_select.values()):
            return True
        if _is_settled(term) and not term.combinator and _order_of_query_tells(hidden_of, term.clone(), queries, using):
            return True
        parts = (*term.select, *term.annotation_select.values(), term.where, *term.combined_queries)
        return any(_tells(hidden_of, part, inner, using) for part in parts)
    if isinstance(term, RawSQL):
        return _raw_tells(hidden_of, term.sql)
    if hasattr(term, 'sqls'):  # extra(where=…)
        return any(_raw_tells(hidden_of, sql) for sql in term.sqls)
    if isinstance(term, F):  # Belongs to a query around the outermost one.
        return True
    return hasattr(term, 'get_source_expressions') and any(
        _tells(hidden_of, part, queries, using) for part in term.get_source_expressions())


def _column_tells(hidden_of, column, queries, using):
    """The column itself, and every link on the way to its table."""
    target = column.target
    if target.name in hidden_of(target.model):
        return True
    query = next((one for one in reversed(queries) if column.alias in one.alias_map), None)
    if query is None:
        return True
    join, same_record = query.alias_map[column.alias], True

    def declared_on(model):
        """A child, or a proxy, may declare the field of its parent."""
        return same_record and issubclass(model, target.model) and target.name in hidden_of(model)

    while getattr(join, 'parent_alias', None):
        link = join.join_field
        backwards = isinstance(link, ForeignObjectRel)
        field = link.field if backwards else link
        if _link_tells(hidden_of, field) or declared_on(field.model if backwards else field.related_model):
            return True
        relation = join.filtered_relation
        if relation is not None:
            condition = getattr(relation, 'resolved_condition', None)
            if condition is None or _tells(hidden_of, condition, queries, using):
                return True
        to_parent = not backwards and getattr(field.remote_field, 'parent_link', False)
        same_record = same_record and to_parent
        if to_parent and declared_on(field.model):
            return True
        join = query.alias_map[join.parent_alias]
    return declared_on(query.model)


def _link_tells(hidden_of, field):
    if field.name in hidden_of(field.model):
        return True
    # A link of a table between two models belongs to the field that makes that table.
    return any(
        many.remote_field.through is field.model and many.name in hidden_of(model)
        for model in declaring_models() for many in model._meta.many_to_many)


def _raw_tells(hidden_of, sql):
    """Does a piece of SQL name the column of a hidden field? By its words: nothing else can be known of it."""
    sql = str(sql)
    column = re.fullmatch(r'\W*(\w+)\W*\.\W*(\w+)\W*', sql)
    words = set(re.findall(r'\w+', sql))
    tables = {model._meta.db_table for model in declaring_models()}
    for model in declaring_models():
        hidden = hidden_of(model)
        if not hidden:
            continue
        columns = {field.column for field in model._meta.concrete_fields if field.name in hidden}
        if column and column[1] in tables and column[1] != model._meta.db_table:
            continue
        if words & (columns | hidden):
            return True
    return False
