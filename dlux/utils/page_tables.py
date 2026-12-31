"""dlux.utils.page_tables — the tables, filters and tabs of the page that is being made, and the download asked of it.

They leave a note on the request, for ``dlux.utils.table_downloads`` and the ribbon.
"""
import hashlib
from collections import namedtuple
from uuid import uuid4

from django.db.models import QuerySet

from ..system.table_columns import DOWNLOAD_KINDS

PARAMETER = 'dlux_download'
#: ``kind``, and where the menu of a page asks: which table, and how many rows it showed on a page. ``mark`` is a word
#: that nobody can know, for the places in the page where a table would have its button.
Asked = namedtuple('Asked', 'kind key size mark')


def take_from_address(request):
    """Note the download that the address asks for on ``request``, and take the word off the address."""
    if request.method != 'GET' or PARAMETER not in request.GET:
        return
    query = request.GET.copy()
    kind, _dot, rest = query.pop(PARAMETER)[-1].partition('.')
    key, _dot, size = rest.partition('.')
    query._mutable = False
    request.GET = query
    request.META['QUERY_STRING'] = query.urlencode()
    if kind in DOWNLOAD_KINDS:
        request.dlux_download = Asked(kind, key, int(size) if size.isdecimal() and len(size) < 5 else None, uuid4().hex)
        # The page is read before the file takes its place.
        request.META.pop('HTTP_ACCEPT_ENCODING', None)


def note_table(request, table):
    """Remember a table that belongs to the page of ``request``."""
    if request is not None and getattr(table, 'dlux_table_enabled', False) and getattr(table._meta, 'model', None) is not None:
        noted = request.__dict__.setdefault('dlux_tables', [])
        if not any(one is table for one in noted):
            noted.append(table)


def note_filterset(request, filterset):
    if request is not None:
        request.__dict__.setdefault('dlux_filtersets', []).append(filterset)


def note_ribbon(request, model, strips):
    if request is not None and strips:
        request.__dict__.setdefault('dlux_ribbon_strips', []).append((model, strips))


def _conditions(rows):
    return list(rows.query.where.children) if isinstance(rows, QuerySet) and not rows.query.combinator else []


def added_conditions(filterset):
    """The conditions that ``filterset`` puts on its rows: none for a choice such as "all"."""
    unfiltered, rows = _conditions(filterset.queryset), filterset.qs
    if isinstance(rows, QuerySet) and rows.query.combinator and not filterset.queryset.query.combinator:
        return [rows.query.combinator]  # A union has no conditions of its own.
    return [one for one in _conditions(rows) if one not in unfiltered]


def is_alone(request, table):
    """Is ``table`` the only one of its model on the page?"""
    model = table._meta.model._meta.concrete_model
    return sum(one._meta.model._meta.concrete_model is model for one in getattr(request, 'dlux_tables', ())) < 2


def went_through(request, table, filterset):
    """Are the rows of ``table`` those that ``filterset`` left, not others of the same model?"""
    about = getattr(getattr(filterset, '_meta', None), 'model', None) or getattr(filterset.queryset, 'model', None)
    if about is None or about._meta.concrete_model is not table._meta.model._meta.concrete_model:
        return False
    if is_alone(request, table):
        return True
    kept = _conditions(table.data.data)
    return all(one in kept for one in added_conditions(filterset))


def carries_conditions(table, filterset):
    """Do the rows of ``table`` say that they went through ``filterset``? None where they say nothing: a plain list, a union."""
    rows = table.data.data
    if not isinstance(rows, QuerySet) or rows.query.combinator:
        return None
    kept = _conditions(rows)
    return all(one in kept for one in added_conditions(filterset))


def record_count(table):
    """How many records ``table`` holds over all its pages."""
    page, rows = getattr(table, 'page', None), table.data.data
    if page is None:
        return rows.count() if isinstance(rows, QuerySet) and rows._result_cache is None else len(rows)
    try:
        return page.paginator.count
    except NotImplementedError:
        return len(table.data)


def personal_table_key(table):
    identity = '|'.join((type(table).__module__, type(table).__qualname__,
                         table._meta.model._meta.label_lower, table.prefix or ''))
    return hashlib.sha256(identity.encode()).hexdigest()[:24]


def table_key(request, table):
    """A short name for ``table`` that the next request for the same page gives it too."""
    key = personal_table_key(table)[:10]
    alike = [one for one in getattr(request, 'dlux_tables', ()) if personal_table_key(one)[:10] == key]
    place = next((number for number, one in enumerate(alike) if one is table), 0)
    return f'{key}-{place + 1}' if place else key


def table_name(request, table):
    """What ``table`` lists, with a number where the page has several lists of the same records."""
    model = table._meta.model
    alike = [one for one in getattr(request, 'dlux_tables', ()) if one._meta.model is model]
    place = next((number for number, one in enumerate(alike, start=1) if one is table), 1)
    return f'{model._meta.verbose_name_plural} {place}' if len(alike) > 1 else str(model._meta.verbose_name_plural)


def columns_name(request, table):
    """What Arrange columns of ``table`` says it is for: no number where all lists of these records share their columns."""
    model = table._meta.model
    keys = {personal_table_key(one) for one in getattr(request, 'dlux_tables', ()) if one._meta.model is model}
    return table_name(request, table) if len(keys) > 1 else str(model._meta.verbose_name_plural)


def asked_page_size(request, table):
    """The page size of the page from which a download of ``table`` was asked for."""
    asked = getattr(request, 'dlux_download', None)
    if not asked or not asked.size or getattr(table._meta, 'model', None) is None:
        return None
    return asked.size if asked.key.partition('-')[0] == table_key(None, table) else None


def declared_downloads(table):
    """What the code of ``table``, or of a table class, starts with: ``(kinds, columns, files)``, the last None where it names no file fields."""
    meta = getattr(table if isinstance(table, type) else type(table), 'Meta', None)

    def names(option):
        value = getattr(meta, option, None)
        return value if value is None else [value] if isinstance(value, str) else list(value)

    kinds = names('dlux_downloads') or ()
    return [kind for kind in DOWNLOAD_KINDS if kind in kinds], names('dlux_download_columns') or [], names('dlux_download_files')
