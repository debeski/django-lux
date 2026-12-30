"""dlux.utils.table_downloads — a list as an Excel file, and the files of its records.

A download is asked for at the list's own address with ``dlux_download`` added. The view does
not see that: ``DluxMiddleware`` takes the word off the address, lets the view answer as it
always does, and puts the file in place of the page. So every check of the view has run, and
class views and function views work alike. The page is drawn too: only a table that stands in it,
where it would have its button, gives a file. A view that answers with an error, a redirect or a
file of its own keeps that answer.

What a table offers is the administrator's choice for its model (``tables_config.downloads``),
else what the table's code starts with (``Meta.dlux_downloads``), else nothing.
"""
import logging
from collections import namedtuple
from uuid import uuid4

from django.db.models import QuerySet
from django.db.models.fields.files import FieldFile
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.utils.html import format_html, strip_tags

from ..system.constants import record_visibility_column_names
from .authorization import has_view_permission, hidden_fields, user_has_model_permission
from .config import get_system_config
from .page_tables import (
    PARAMETER,
    added_conditions,
    declared_downloads,
    is_alone,
    note_table,
    record_count,
    table_key,
    went_through,
)
from .record_values import as_cell, as_text, read_linked, reads_right_to_left, shows, value_at
from .table_fields import TableFields, is_drawn, keeps_file
from .word_search import full_count, near_row, without_near

logger = logging.getLogger('dlux')

#: The most records one file holds.
MAX_ROWS = 1000
#: The most that the files of one page may be together. The app itself sends a ZIP, and that holds one of its threads.
MAX_FILE_BYTES = 1024 ** 3


# Is the list narrowed?
#####################################################################
def _filled(filterset):
    """Does a filter of ``filterset`` hold a value?"""
    try:
        from django_filters import OrderingFilter
        from django_filters.constants import EMPTY_VALUES

        if not filterset.is_bound:
            return False
        form = filterset.form
        form.is_valid()
        values = getattr(form, 'cleaned_data', {})
        for name, one in filterset.filters.items():
            value = values.get(name)
            if isinstance(one, OrderingFilter) or value in EMPTY_VALUES or (isinstance(value, QuerySet) and not value):
                continue
            # A box that is not ticked says "no" on its own.
            if value is False and form.add_prefix(name) not in form.data:
                continue
            return True
    except Exception:
        logger.warning('Downloads: the filters of %s cannot be read.', type(filterset).__name__, exc_info=True)
    return False


def is_narrowed(request, table):
    """Does a search, a filter or a tab other than the first choice narrow the list of ``table``?

    Only what DjangoLux can tell counts: a filterset of the model that holds a value, and the
    tabs of the ribbon. A word in the address that nobody reads narrows nothing.
    """
    model = table._meta.model._meta.concrete_model
    for filterset in getattr(request, 'dlux_filtersets', ()):
        if _filled(filterset) and went_through(request, table, filterset) and added_conditions(filterset):
            return True
    if not is_alone(request, table):
        return False
    for about, strips in getattr(request, 'dlux_ribbon_strips', ()):
        if len(getattr(request, 'dlux_tables', ())) > 1 if about is None else about._meta.concrete_model is not model:
            continue
        if any(strip.is_narrowing for strip in strips):
            return True
    return False


# What a table offers
#####################################################################
def _settings_of(table):
    config = get_system_config().get('tables_config')
    downloads = config.get('downloads') if isinstance(config, dict) else None
    return (downloads or {}).get(table._meta.model._meta.label_lower) or {}


def file_choice(table):
    """The file fields that ``table`` gives: those chosen for it, all without a choice. A chosen name that is gone gives
    nothing, and neither does a field whose column the project keeps from this reader."""
    from ..files.specs import listed_file_fields

    fields, chosen = listed_file_fields(table._meta.model), _settings_of(table).get('files')
    if chosen is None:
        chosen = declared_downloads(table)[2]
    return [name for name in fields if (chosen is None or name in chosen) and not keeps_file(table, name)]


def has_files(user, table):
    """Does ``table`` give a file field that ``user`` may see?"""
    hidden = hidden_fields(user, table._meta.model)
    return any(name not in hidden for name in file_choice(table))


def offered_kinds(request, table):
    """What the reader may take from ``table``, whatever the page shows at the moment."""
    user, model = getattr(request, 'user', None), getattr(table._meta, 'model', None)
    if not getattr(table, 'dlux_table_enabled', False) or model is None:
        return []
    kinds = _settings_of(table).get('offer')
    if kinds is None:
        kinds = declared_downloads(table)[0]
    if not kinds or not has_view_permission(model) or not user_has_model_permission(user, model, 'view'):
        return []
    return [kind for kind in kinds if kind != 'files_page' or has_files(user, table)]


def _count(table, kind):
    """How many records ``kind`` would hold."""
    if kind == 'excel_filtered':
        full = full_count(table)
        return record_count(table) if full is None else full
    page = getattr(table, 'page', None)
    return record_count(table) if page is None else len(page.object_list.data)


def _filtered_rows(table):
    """The rows that the filters left, without the records that miss a word of the search."""
    rows = table.data.data
    if full_count(table) is None:
        return table.rows[:MAX_ROWS]
    return type(table.rows)(data=without_near(rows)[:MAX_ROWS], table=table)


Offer = namedtuple('Offer', 'kind label note url')


def page_offers(request, table):
    """The entries of the Download menu of ``table``: with an address, or with the reason why there is none."""
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return []  # A list in a window has no address of its own.
    kinds = offered_kinds(request, table)
    if not kinds:
        return []
    from ..translations import get_strings

    note_table(request, table)
    strings, offers, key = get_strings(), [], table_key(request, table)
    size = getattr(table, 'dlux_per_page', None) if getattr(table, 'page', None) is not None else None
    for kind in kinds:
        if kind == 'excel_filtered' and not is_narrowed(request, table):
            continue
        count = _count(table, kind)
        if not count:
            continue
        query = request.GET.copy()
        query[PARAMETER] = f'{kind}.{key}.{size}' if size else f'{kind}.{key}'
        too_many = count > MAX_ROWS
        offers.append(Offer(
            kind, strings[f'download_{kind}'],
            _too_many(strings, count) if too_many else strings['download_count'].replace('{count}', _number(count))
            if kind == 'excel_filtered' else '',
            '' if too_many else f'?{query.urlencode()}',
        ))
    return offers


def offered_mark(request, table):
    """Stands where ``table`` has its Download button, while the page is drawn for a download."""
    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or not offered_kinds(request, table):
        return ''
    note_table(request, table)
    return format_html('<i data-dlux-offered="{}"></i>', _mark(request, table))


def _mark(request, table):
    return f'{request.dlux_download.mark}-{table_key(request, table)}'


def _number(count):
    return f'{count:,}'


def _too_many(strings, count):
    return strings['download_too_many'].replace('{count}', _number(count)).replace('{most}', _number(MAX_ROWS))


# The answer
#####################################################################
class CannotGive(Exception):
    """Why there is no file, in words for the person who asked."""


def _is_page(response):
    return (response.status_code == 200 and not response.streaming and not response.has_header('Content-Disposition')
            and response.get('Content-Type', '').startswith('text/html'))


def _asked_table(request, response):
    """The table that was asked for, where the page has it. A view may build one that its template keeps from this reader."""
    asked, page = request.dlux_download, response.content
    for table in getattr(request, 'dlux_tables', ()):
        if (not asked.key or table_key(request, table) == asked.key) and asked.kind in offered_kinds(request, table) \
                and f'"{_mark(request, table)}"'.encode(response.charset) in page:
            return table
    return None


def _with_cookies_of(response, file):
    """What the view remembers in the browser, it remembers with a download too."""
    file.cookies.update(response.cookies)
    return file


def answer(request, response):
    """The file that was asked for in place of the page, or the page's address with the reason why not."""
    if not getattr(request, 'dlux_download', None) or not _is_page(response):
        return response
    if not getattr(getattr(request, 'user', None), 'is_authenticated', False):
        return response
    from ..notifications import notify
    from ..translations import get_strings

    strings = get_strings()
    table = _asked_table(request, response)
    try:
        if table is None:
            raise CannotGive(strings['download_not_offered'])
        return _with_cookies_of(response, _file_of(request, table, request.dlux_download.kind, strings))
    except CannotGive as reason:
        # A second click right after the first one gets its reason too: only the last answer is shown.
        notify.error(str(reason), request=request, action='list_download', category='files', persist=False, event_key=uuid4().hex)
        return _with_cookies_of(response, HttpResponseRedirect(request.get_full_path()))


def _file_of(request, table, kind, strings):
    if kind == 'excel_filtered' and not is_narrowed(request, table):
        raise CannotGive(strings['download_not_filtered'])
    count = _count(table, kind)
    if not count:
        raise CannotGive(strings['err_export_empty_data' if kind.startswith('excel') else 'err_download_empty_records'])
    if count > MAX_ROWS:
        raise CannotGive(_too_many(strings, count))
    rows = _filtered_rows(table) if kind == 'excel_filtered' else table.paginated_rows
    if kind == 'files_page':
        return _files(request, table, rows, strings)
    return _excel(request, table, rows, strings)


def _list_name(model):
    from .file_names import safe_part

    return f"{safe_part(model._meta.verbose_name_plural) or model._meta.model_name}_{timezone.localdate().isoformat()}"


# Excel
#####################################################################
def _in_page_language(table, path):
    texts = getattr(table, 'dlux_second_texts', None)
    return texts.at(path) if texts else None


def _column_reader(table, name, strings):
    bound = table.columns[name]
    if not is_drawn(table, name, bound.column):  # The value itself: a date or a number stays one.
        say = _in_page_language(table, bound.accessor) or (lambda _record, value: value)
        return lambda row: as_cell(row._get_and_render_with(
            bound, lambda _bound, value=None: say(row.record, value), None), strings)
    return lambda row: as_cell(_written(row.get_cell_value(name)), strings)


def _written(value):
    # What a project draws may be markup that is no longer marked as such.
    return strip_tags(value).strip() if isinstance(value, str) and not hasattr(value, '__html__') else value


def column_heading(column, strings):
    """The heading of ``column`` as plain text, '' for a picture."""
    from ..templatetags.dlux_translation import dlux_column_label

    header = getattr(column.column, 'dlux_header_label', '') or dlux_column_label(column.header)
    return as_text(strip_tags(str(header or ''))).strip()


def _field_reader(table, name, strings):
    from .file_names import name_in_list

    say = _in_page_language(table, name) or (lambda _record, value: value)

    def read(row):
        value = say(row.record, value_at(row.record, name))
        return as_cell(name_in_list(table, row.record, value) if isinstance(value, FieldFile) else value, strings)

    return read


def excel_columns(request, table, strings):
    """``[(name, heading, read)]`` for the file: the columns chosen for it, else those on screen."""
    import django_tables2 as tables
    from .order_words import path_label

    model = table._meta.model
    chosen = _settings_of(table).get('columns')
    if chosen is None:
        chosen = declared_downloads(table)[1]
    columns, fields = [], TableFields(table) if chosen else None
    for name in chosen:
        shown = fields.column(name)
        if shown is not None:
            if all(taken != shown.name for taken, *_rest in columns):
                heading = column_heading(shown, strings) or path_label(model, name, strings)
                columns.append((shown.name, heading, _column_reader(table, shown.name, strings)))
        elif name not in {*record_visibility_column_names(), 'scope'} and not fields.keeps(name) and shows(request.user, model, name):
            columns.append((name, path_label(model, name, strings), _field_reader(table, name, strings)))
    if columns:
        return columns
    for column in table.columns.itervisible():
        heading = column_heading(column, strings)
        # Without a heading it is a picture, a box or a button.
        if heading and not column.column.exclude_from_export and not isinstance(column.column, tables.CheckBoxColumn):
            columns.append((column.name, heading, _column_reader(table, column.name, strings)))
    return columns


def _excel(request, table, rows, strings):
    from ..fetcher import excel_response
    from .list_workbook import write_list

    model = table._meta.model
    columns = excel_columns(request, table, strings)
    if not columns:
        raise CannotGive(strings['err_export_empty_data'])
    records = list(rows.data)
    names = table.columns.names()
    read_linked(model, records, [str(table.columns[name].accessor) if name in names else name for name, *_rest in columns])
    rows.data = records  # What was read together stays on these.
    if getattr(table, 'dlux_second_texts', None):
        table.dlux_second_texts.about(records)
    if any(near_row(table, record)[1] for record in records):
        columns.append(('', strings['search_missing_word'], lambda row: as_cell(near_row(table, row)[1], strings)))
    cells = ([read(row) for _name, _heading, read in columns] for row in rows)
    plural = str(model._meta.verbose_name_plural)
    workbook = write_list([heading for _name, heading, _read in columns], cells, plural, reads_right_to_left())
    return excel_response(request, model, workbook, f'{_list_name(model)}.xlsx', len(records))


# Files
#####################################################################
def _files(request, table, rows, strings):
    from django.template.defaultfilters import filesizeformat

    from ..fetcher import _log_download_action
    from ..files.list_access import ListedFiles
    from ..files.serving import serve_file
    from .file_names import FileNames, file_fields
    from .zip_stream import ZipResponse, left_out_note

    records = [record for record in rows.data if hasattr(record, '_meta')]
    model = table._meta.model
    given = file_choice(table)
    access, keeps = ListedFiles(request, model, records), TableFields(table).keeps_value
    names = FileNames(request.user, keeps=keeps)
    found, missing, refused, size = [], [], 0, 0
    for record in records:
        for field_name in file_fields(record, request.user):
            if field_name not in given:
                continue
            if not access.may_open(record, field_name):
                refused += 1
                continue
            stored, name = getattr(record, field_name), names.give(record, field_name)
            try:
                size += stored.storage.size(stored.name)
            except Exception:
                missing.append(name)
                continue
            found.append((name, stored, record, field_name))
    if not found:
        if not missing and not refused:
            raise CannotGive(strings['err_download_no_valid_files'])
        raise CannotGive(strings['download_no_files'].replace('{missing}', _number(len(missing))).replace('{refused}', _number(refused)))
    if size > MAX_FILE_BYTES:
        raise CannotGive(strings['download_too_big'].replace('{size}', filesizeformat(size)).replace(
            '{most}', filesizeformat(MAX_FILE_BYTES)))
    label = {'model_name': str(model._meta.verbose_name), 'model_key': model._meta.label_lower}
    if len(found) == 1 and not missing and not refused:
        name, stored, record, field_name = found[0]
        _log_download_action(request, FileNames(keeps=keeps).give(record, field_name), **label)
        return serve_file(request, stored, as_attachment=True, filename=name)
    archive = f'{_list_name(model)}.zip'
    _log_download_action(request, archive, count=len(found), **label)
    return ZipResponse([(name, stored) for name, stored, *_rest in found], archive, left_out_note(strings, names, missing, refused))
