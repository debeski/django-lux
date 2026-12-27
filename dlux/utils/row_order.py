"""dlux.utils.row_order — the order of rows does not tell about a hidden field.

A field that a person may not see (``dlux_field_permissions``) would still give away the
sequence of its values where the rows are sorted by it. Django itself works the order out
here, with every name, link, annotation, condition and subquery in it; what is asked is
each column and each join of the result.

``hidden_of(model)`` gives the names of the fields hidden from the reader. The functions
that take a user are in ``dlux.utils.authorization``.
"""
import re

from django.db.models import CharField, Exists, F, Func, Model, QuerySet, Subquery, Value
from django.db.models.expressions import Col, RawSQL
from django.db.models.fields.reverse_related import ForeignObjectRel
from django.db.models.functions import MD5, Cast, Concat
from django.db.models.sql.query import Query
from django.utils.crypto import salted_hmac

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
    if all(isinstance(row, Model) for row in read) and not _term_tells(hidden_of, rows.query, 'pk', rows.db):
        return sorted(read, key=lambda row: row.pk, reverse=True)
    # The values themselves may tell: always the same order, and one that nobody can work out.
    return sorted(read, key=lambda row: _scrambled(getattr(row, 'pk', row)))


def _scrambled(value):
    return salted_hmac('dlux.row_order', repr(value)).hexdigest()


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
    query, pk = rows.query, rows.model._meta.pk
    if any(isinstance(term, str) and term.lstrip('+-') in ('pk', pk.name) for term in kept):
        return []
    if not isinstance(query.group_by, tuple) and not (query.distinct and query.has_select_fields):
        if not _term_tells(hidden_of, query, 'pk', rows.db):
            return ['-pk' if query.standard_ordering else 'pk']
        if raw or query.distinct or pk.column is None:
            return []
        return [MD5(Concat(Value(_scrambled(rows.model._meta.label)), Cast(F(pk.name), CharField())))]
    if raw:
        return []
    # Another key would change the groups; the shown values are part of them.
    names = [*query.values_select, *query.annotation_select]
    return [F(name) for name in names if not _term_tells(hidden_of, query, F(name), rows.db)]


def _term_tells(hidden_of, query, term, using):
    if query.combinator:
        return _combined_term_tells(hidden_of, query, term, using)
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
    return _order_tells(hidden_of, query, (), using)


def _combined_term_tells(hidden_of, query, term, using):
    """The first part names the columns; in the others it is the place that counts."""
    first, *others = query.combined_queries
    if _term_tells(hidden_of, first, term, using):
        return True

    def names(part):
        return [*part.values_select, *part.annotation_select]

    return any(
        _term_tells(hidden_of, part, term, using) if part.combinator or names(part) == names(first)
        else any(_term_tells(hidden_of, part, F(name), using) for name in names(part))
        for part in others)


def _order_tells(hidden_of, query, around, using):
    try:
        terms = [resolved for resolved, _sql in query.get_compiler(using).get_order_by()]
    except Exception:
        # An order that cannot be looked into is not trusted.
        return True
    reader = _Reader(hidden_of, using)
    return any(reader.tells(term, (*around, query)) for term in terms)


class _Reader:
    """Looks for hidden fields in an expression that Django has resolved."""

    def __init__(self, hidden_of, using):
        self.hidden_of, self.using = hidden_of, using
        self.conditions = set()

    def tells(self, term, queries):
        """Does ``term``, resolved in the last of ``queries``, read a hidden field?"""
        if term is None:
            return False
        if isinstance(term, Col):
            return self.column(term, queries)
        if isinstance(term, Subquery):
            return self.query(term.query, queries, ordered=not isinstance(term, Exists))
        if isinstance(term, Query):
            return self.query(term, queries, ordered=True)
        if isinstance(term, RawSQL):
            return self.raw(term.sql, queries)
        if hasattr(term, 'sqls'):  # extra(where=…)
            return any(self.raw(sql, queries) for sql in term.sqls)
        if isinstance(term, F):  # Belongs to a query around the outermost one.
            return True
        if isinstance(term, Func) and any(self.raw(text, queries) for text in term.extra.values() if isinstance(text, str)):
            return True
        return hasattr(term, 'get_source_expressions') and any(
            self.tells(part, queries) for part in term.get_source_expressions())

    def query(self, query, around, ordered=False):
        """``ordered``: the query gives one value, or a list of them, by the order of its rows."""
        inner = (*around, query)
        if any(self.raw(sql, inner) for sql, _params in query.extra_select.values()):
            return True
        if (ordered or _is_settled(query)) and not query.combinator and _own_terms(query):
            if _order_tells(self.hidden_of, query.clone(), around, self.using):
                return True
        if any(self.query(part, inner) for part in query.combined_queries):
            return True
        return any(self.tells(part, inner) for part in (*query.select, *query.annotation_select.values(), query.where))

    def column(self, column, queries):
        """The column itself, and every link on the way to its table."""
        target = column.target
        if target.name in self.hidden_of(target.model) or self.links(target.model, queries):
            return True
        query = next((one for one in reversed(queries) if column.alias in one.alias_map), None)
        if query is None:
            return True
        join, same_record = query.alias_map[column.alias], True

        def declared_on(model):
            """A child, or a proxy, may declare the field of its parent."""
            return same_record and issubclass(model, target.model) and target.name in self.hidden_of(model)

        while getattr(join, 'parent_alias', None):
            link = join.join_field
            backwards = isinstance(link, ForeignObjectRel)
            field = link.field if backwards else link
            if self.link(field, queries) or declared_on(field.model if backwards else field.related_model):
                return True
            if join.filtered_relation is not None and self.condition(join, queries):
                return True
            to_parent = not backwards and getattr(field.remote_field, 'parent_link', False)
            same_record = same_record and to_parent
            if to_parent and declared_on(field.model):
                return True
            join = query.alias_map[join.parent_alias]
        return declared_on(query.model)

    def condition(self, join, queries):
        """The condition of a ``FilteredRelation``, whose own columns lie behind the same join."""
        relation = join.filtered_relation
        if id(relation) in self.conditions:
            return False
        self.conditions.add(id(relation))
        condition = getattr(relation, 'resolved_condition', None)
        return condition is None or self.tells(condition, queries)

    def link(self, field, queries):
        if field.name in self.hidden_of(field.model) or self.links(field.model, queries):
            return True
        # What a link without a column of its own goes by.
        return any(local.name in self.hidden_of(local.model) for local in getattr(field, 'local_related_fields', ()))

    def links(self, model, queries):
        """Is ``model`` the table of a hidden many-to-many field? Not when its own rows are what is listed."""
        return model is not queries[0].model and any(
            many.remote_field.through is model for _model, many in self.hidden_links())

    def hidden_links(self):
        for model in declaring_models():
            hidden = self.hidden_of(model)
            for many in model._meta.many_to_many if hidden else ():
                if many.name in hidden:
                    yield model, many

    def raw(self, sql, queries):
        """Does a piece of SQL name a hidden field? By its words: nothing else can be known of it."""
        sql = str(sql).casefold()
        words = set(re.findall(r'\w+', sql))
        if any(many.remote_field.through._meta.db_table.casefold() in words for _model, many in self.hidden_links()):
            return True
        named = {
            table.casefold() for query in queries for table in (
                *_tables(query.model), *(join.table_name for join in query.alias_map.values() if join.table_name))}
        column = re.fullmatch(r'\W*(\w+)\W*\.\W*(\w+)\W*', sql)
        for model in declaring_models():
            hidden = self.hidden_of(model)
            tables = {table.casefold() for table in _tables(model)}
            if not hidden or model._meta.db_table.casefold() not in named | words:
                continue
            if column and column[1] in named and column[1] not in tables:
                continue
            columns = {field.column.casefold() for field in model._meta.concrete_fields if field.name in hidden and field.column}
            if words & (columns | {name.casefold() for name in hidden}):
                return True
        return False


def _tables(model):
    return [model._meta.db_table, *(parent._meta.db_table for parent in model._meta.get_parent_list())] if model else []
