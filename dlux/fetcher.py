# Fundemental imports
#####################################################################
from django.http import HttpResponse, HttpResponseRedirect
from django.db.models.query import QuerySet
from django.db.models import FileField
from django.db.models.fields.files import FieldFile
from django.utils.http import content_disposition_header, url_has_allowed_host_and_scheme
from .utils.authorization import hidden_fields as fields_hidden_from, hides_path, in_visible_order, visible_value
from .files.serving import serve_file
from .notifications import notify
from .system.media_folders import is_original_picture
from .translations import get_strings
from .utils import log_user_action
from .utils.record_values import as_cell, read_linked, value_at
from .utils.spreadsheets import append_text_safe_row
from .utils.list_workbook import rows_sheet, write_list
from .utils.file_names import FileNames, record_guess as _get_record_metadata, shown_name
from .utils.second_label_lists import ListTexts
from .utils.table_rows import shown_rows
from .utils.zip_stream import ZipResponse, left_out_note

def _safe_referer(request, fallback='/'):
    referer = request.META.get('HTTP_REFERER')
    if referer:
        from django.conf import settings
        allowed_hosts = {request.get_host()}
        if hasattr(settings, 'ALLOWED_HOSTS') and settings.ALLOWED_HOSTS:
            for host in settings.ALLOWED_HOSTS:
                if host:
                    if host.startswith('.'):
                        allowed_hosts.add(host[1:])
                    elif host != '*':
                        allowed_hosts.add(host)
        if url_has_allowed_host_and_scheme(url=referer, allowed_hosts=allowed_hosts, require_https=request.is_secure()):
            return referer
    return fallback


def _rows_of(data, scope):
    from django_tables2 import Table

    return shown_rows(data, scope) if isinstance(data, Table) else data


# Universal Downloader
#####################################################################
def fetch_file(request, data, file_type=None, scope='page'):
    """
    Universal downloader for single objects, lists, or querysets.
    
    Args:
    - request: Django request object.
    - data: A single Model instance, a List of instances, a QuerySet, or the table of a list,
            built for this request: its page as it is on screen.
    - file_type: Optional specific field name to download (e.g., 'pdf_file'). 
                 If None or 'all', downloads all found non-empty FileFields, but for
                 a picture's original (`dlux.models.original_picture_upload_to`),
                 which has to be asked for by name.
    - scope: For a table: 'page', or 'all' for every record that the filters left.
    
    Returns:
    - FileResponse (single file) or Zip Response (multiple files), sent while it is made. A file that
      is missing on the disk is left out, and named in a text in the ZIP.

    The names follow the rule an administrator chose for the model (`dlux.utils.file_names`).
    """
    
    # 1. Normalize input to a list of instances
    records = []
    data = _rows_of(data, scope)
    if isinstance(data, QuerySet):
        records = list(in_visible_order(request.user, data))
    elif isinstance(data, list):
        records = data
    else:
        # Assume single model instance
        records = [data]
        
    s = get_strings()
    if not records:
        notify.error(
            s.get('err_download_empty_records'),
            request=request,
            action='download_empty_records',
            category='files',
            metadata={'message_key': 'err_download_empty_records'},
        )
        return HttpResponseRedirect(_safe_referer(request))

    # 2. Collect Files
    files_to_download = []
    names, logged_names = FileNames(request.user), FileNames()

    for record in records:
        model_name = _get_record_metadata(record, request.user)['model_name']
        hidden = fields_hidden_from(request.user, type(record))
        for field in record._meta.get_fields():
            if not isinstance(field, FileField) or field.name in hidden:
                continue
            if file_type and file_type != 'all' and field.name != file_type:
                continue
            file_obj = getattr(record, field.name, None)
            if file_obj and file_obj.name and (field.name == file_type or not is_original_picture(file_obj.name)):
                files_to_download.append({
                    'filename': names.give(record, field.name),
                    # Whoever may read the log sees no hidden field in it.
                    'logged_as': logged_names.give(record, field.name),
                    'file': file_obj
                })

    # 3. Decision: Error, Single File, or Zip
    if not files_to_download:
        notify.error(
            s.get('err_download_no_valid_files'),
            request=request,
            action='download_no_valid_files',
            category='files',
            metadata={'message_key': 'err_download_no_valid_files'},
        )
        return HttpResponseRedirect(_safe_referer(request))
        
    if len(files_to_download) == 1:
        # Serve Single File
        target = files_to_download[0]
        _log_download_action(request, target['logged_as'], model_name=model_name)
        return serve_file(request, target['file'], as_attachment=True, filename=target['filename'])
    else:
        # Serve Zip
        # Name zip based on first record's model and range
        first_rec_meta = _get_record_metadata(records[0], request.user)
        last_rec_meta = _get_record_metadata(records[-1], request.user)
        
        model_name = first_rec_meta['model_name']
        first_num = first_rec_meta['identifier']
        last_num = last_rec_meta['identifier']
        
        zip_name = f"{model_name}_{first_num}-{last_num}.zip"
        zip_name = _sanitize_filename(zip_name)
        
        first, last = (_get_record_metadata(record)['identifier'] for record in (records[0], records[-1]))
        _log_download_action(
            request, _sanitize_filename(f"{model_name}_{first}-{last}.zip"), model_name=model_name, count=len(files_to_download))
        return ZipResponse(
            [(item['filename'], item['file']) for item in files_to_download], zip_name, note=left_out_note(s, names))


def _sanitize_filename(filename):
    """Remove unsafe characters from filename."""
    return filename.replace('/', '_').replace('\\', '_').replace(':', '-').replace(' ', '_')


# Excel Exporter
#####################################################################
def fetch_excel(request, queryset, exclude_fields=None, hidden_fields=None, sheet_title="Excel", scope='all', columns=None,
                headers=None):
    """
    Export a queryset to Excel with Smart Hiding.
    
    Args:
    - queryset: Data to export, or the table of a list, built for this request: its records
                in the order on screen.
    - exclude_fields: List of field names to completely omit, on top of the ones the
                      model hides from this user (`dlux_field_permissions`).
    - hidden_fields: List of field names to include but hide the column.
                     (FileFields and Auto-Timestamps are automatically hidden).
    - sheet_title: Title of the worksheet.
    - scope: For a table: 'all' records that the filters left, or 'page'.
    - columns: The fields to write, in this order, in place of all of them: names of fields,
               also of a linked record (`category__name`), and of attributes. Dates and numbers
               stay such, and a choice is written as its label. A field hidden from this user
               is left out.
    - headers: {name: heading} for the headings that should not be the field's own label.
    """
    s = get_strings()
    queryset = _rows_of(queryset, scope)
    model = queryset.model if isinstance(queryset, QuerySet) else None
    # Before the rows are read: their order tells about a field that is left out below.
    queryset = in_visible_order(request.user, queryset)
    if not queryset:
        notify.error(
            s.get('err_export_empty_data'),
            request=request,
            action='export_empty_data',
            category='reports',
            metadata={'message_key': 'err_export_empty_data'},
        )
        return HttpResponseRedirect(_safe_referer(request))

    # Normalize to iterable if list passed
    data_list = queryset
    if model is None and isinstance(queryset, list):
        model = queryset[0].__class__
        
    if not model:
        notify.error(
            s.get('err_export_model_unknown'),
            request=request,
            action='export_model_unknown',
            category='reports',
            metadata={'message_key': 'err_export_model_unknown'},
        )
        return HttpResponseRedirect(_safe_referer(request))

    from openpyxl.utils import get_column_letter
    from django.db.models import FileField, DateTimeField

    if columns is not None:
        return _chosen_columns(request, model, data_list, columns, headers or {}, sheet_title, s)

    # Prepare Field Lists
    exclude_fields = set(exclude_fields or []) | fields_hidden_from(request.user, model)
    user_hidden_fields = set(hidden_fields or [])
    
    final_fields = [] # List of (field_name, verbose_name, is_hidden)
    
    for field in model._meta.fields:
        if field.name in exclude_fields:
            continue
            
        is_hidden = False
        
        # 1. User specified hidden
        if field.name in user_hidden_fields:
            is_hidden = True
        
        # 2. Auto-Hide FileFields/ImageFields
        elif isinstance(field, FileField):
            is_hidden = True
            
        # 3. Auto-Hide System Timestamps
        elif isinstance(field, DateTimeField):
            if field.auto_now or field.auto_now_add:
                is_hidden = True
        
        final_fields.append({
            'name': field.name,
            'verbose': field.verbose_name.title(),
            'hidden': is_hidden
        })

    # Create Workbook
    wb, ws = rows_sheet(sheet_title or "Export")

    # Apply Hidden Columns, before the first row is written
    # openpyxl columns are 1-indexed (A=1, B=2...)
    for idx, field_info in enumerate(final_fields, start=1):
        if field_info['hidden']:
            col_letter = get_column_letter(idx)
            ws.column_dimensions[col_letter].hidden = True

    # Write Header Row
    append_text_safe_row(ws, [f['verbose'] for f in final_fields])

    # Write Data Rows
    read_linked(model, data_list, [field_info['name'] for field_info in final_fields])
    texts = ListTexts(request.user, model, lambda: data_list)
    say = {field_info['name']: texts.at(field_info['name']) for field_info in final_fields}
    for obj in data_list:
        row = []
        for field_info in final_fields:
            name = field_info['name']
            
            # Simple attribute access
            val = visible_value(request.user, obj, name, getattr(obj, name, ""))
            if say[name] is not None and val is not None:
                val = say[name](obj, val)
            
            # Files (their stored name), linked records, enums and dates as text
            if val is not None:
                row.append(str(val))
            else:
                row.append("")
        append_text_safe_row(ws, row)

    # Filename generation
    obj_count = len(data_list)
    filename = f"{model._meta.model_name}_export_{obj_count}.xlsx"

    # Log Action
    try:
        if request.user.is_authenticated:
            log_user_action(request, "EXPORT", model_name=model._meta.verbose_name, model_key=model._meta.label_lower, details={'filename': filename, 'count': obj_count})
    except Exception as e:
        # Don't fail download if logging fails
        print(f"Logging failed: {e}")

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


def _chosen_columns(request, model, records, columns, headers, title, strings):
    """`fetch_excel()` with the columns that its caller names."""
    from .utils.order_words import path_label
    from .utils.record_values import reads_right_to_left

    names = [name for name in columns if not hides_path(request.user, model, name)]
    headings = [str(headers.get(name) or path_label(model, name, strings)) for name in names]
    read_linked(model, records, names)
    texts = ListTexts(request.user, model, lambda: records)
    say = {name: texts.at(name) for name in names}

    def cell(record, name):
        value = visible_value(request.user, record, name, value_at(record, name))
        if say[name] is not None and value is not None:
            value = say[name](record, value)
        return as_cell(shown_name(value, request.user) if isinstance(value, FieldFile) else value, strings)

    rows = ([cell(record, name) for name in names] for record in records)
    filename = f"{model._meta.model_name}_export_{len(records)}.xlsx"
    return excel_response(request, model, write_list(headings, rows, title, reads_right_to_left()), filename, len(records))


def excel_response(request, model, workbook, filename, count):
    """The workbook as an attachment, noted in the activity log."""
    _log_download_action(
        request, filename, model_name=model._meta.verbose_name, count=count, action="EXPORT", model_key=model._meta.label_lower)
    response = HttpResponse(workbook, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = content_disposition_header(True, filename)
    response['Cache-Control'] = 'private, no-store'
    return response


def _log_download_action(request, filename, model_name="Document", count=1, action="DOWNLOAD", model_key=None):
    """Helper to log download actions."""
    try:
        if not request.user.is_authenticated:
            return
        log_user_action(request, action, model_name=model_name, model_key=model_key, details={'filename': filename, 'count': count})
    except Exception as e:
        print(f"Logging failed: {e}")
