# Fundemental imports
#####################################################################
from django.http import HttpResponse, HttpResponseRedirect
from django.db.models.query import QuerySet
from django.db.models import FileField
from django.utils.http import url_has_allowed_host_and_scheme
from io import BytesIO
import openpyxl
import zipfile
from .utils.authorization import hidden_fields as fields_hidden_from, in_visible_order, visible_value
from .files.serving import serve_file
from .notifications import notify
from .system.media_folders import is_original_picture
from .translations import get_strings
from .utils import log_user_action
from .utils.spreadsheets import append_text_safe_row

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

# Universal Downloader
#####################################################################
def fetch_file(request, data, file_type=None):
    """
    Universal downloader for single objects, lists, or querysets.
    
    Args:
    - request: Django request object.
    - data: A single Model instance, a List of instances, or a QuerySet.
    - file_type: Optional specific field name to download (e.g., 'pdf_file'). 
                 If None or 'all', downloads all found non-empty FileFields, but for
                 a picture's original (`dlux.models.original_picture_upload_to`),
                 which has to be asked for by name.
    
    Returns:
    - FileResponse (single file) or Zip Response (multiple files).
    """
    
    # 1. Normalize input to a list of instances
    records = []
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
    
    for record in records:
        # Smart Introspection for Metadata
        meta_info = _get_record_metadata(record, request.user)
        number = meta_info['identifier']
        date_str = meta_info['date_str']
        model_name = meta_info['model_name']
            
        # Introspect for FileFields
        model_file_fields = [
            f.name for f in record._meta.get_fields() 
            if isinstance(f, FileField) and f.name not in fields_hidden_from(request.user, type(record))
        ]
        
        for field_name in model_file_fields:
            # Filter by requested file_type
            if file_type and file_type != 'all' and field_name != file_type:
                continue
                
            file_obj = getattr(record, field_name, None)
            if file_obj and file_obj.name and (field_name == file_type or not is_original_picture(file_obj.name)):
                # Construct clean partial filename
                ext = file_obj.name.split('.')[-1]
                
                # Format: ModelName_Identifier_Date_Field.ext
                filename = f"{model_name}_{number}_{date_str}_{field_name}.{ext}"
                filename = _sanitize_filename(filename)
                
                files_to_download.append({
                    'filename': filename,
                    'logged_as': _sanitize_filename(f"{_file_stem(record)}_{field_name}.{ext}"),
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
        return _serve_zip(files_to_download, zip_name)


def _file_stem(record):
    """The start of a file name for the log: whoever may read the log sees no hidden field in it."""
    meta_info = _get_record_metadata(record)
    return f"{meta_info['model_name']}_{meta_info['identifier']}_{meta_info['date_str']}"


def _get_record_metadata(record, user=None):
    """
    Introspects a model instance to find the best Identifier and Date, among the fields ``user``
    may see. Without a user, no field that needs a permission of its own.
    Returns dict: {'identifier': str, 'date_str': str, 'model_name': str}
    """
    meta = record._meta
    hidden = fields_hidden_from(user, type(record))
    fields = [field for field in meta.get_fields() if field.name not in hidden]
    
    # 1. Identifier Strategy
    # Priority: 'number' > 'code' > 'serial' > 'reference' > pk
    identifier = None
    candidates = ['number', 'code', 'serial', 'reference', 'ref']
    
    # Check candidates by name
    for name in candidates:
        if name not in hidden and hasattr(record, name):
            val = getattr(record, name, None)
            if val:
                identifier = str(val)
                break
    
    if not identifier:
        identifier = str(record.pk)

    # 2. Date Strategy
    # Priority: 
    #   1. Field named exactly 'date' (if Date/DateTime type)
    #   2. Any DateField (preferring those without auto_now)
    #   3. Any DateTimeField
    
    from django.db.models import DateField, DateTimeField
    
    best_date = None
    
    # Check for explicit 'date' field
    try:
        date_field = meta.get_field('date')
        if 'date' not in hidden and isinstance(date_field, (DateField, DateTimeField)):
            best_date = getattr(record, 'date', None)
    except Exception:
        pass
        
    if not best_date:
        # Look for DateField (Business Date)
        for f in fields:
            if isinstance(f, DateField) and not isinstance(f, DateTimeField):
                val = getattr(record, f.name, None)
                if val:
                    best_date = val
                    break
    
    if not best_date:
        # Look for DateTimeField (System Timestamp)
        for f in fields:
            if isinstance(f, DateTimeField):
                 # Prefer created_at / date_joined types
                 if 'created' in f.name or 'joined' in f.name or 'applied' in f.name:
                     val = getattr(record, f.name, None)
                     if val:
                         best_date = val
                         break
        
        # If still nothing, take any DateTimeField
        if not best_date:
            for f in fields:
                if isinstance(f, DateTimeField):
                    val = getattr(record, f.name, None)
                    if val:
                        best_date = val
                        break

    date_str = best_date.strftime('%Y-%m-%d') if best_date else 'unknown_date'
    
    return {
        'identifier': identifier,
        'date_str': date_str,
        'model_name': meta.model_name
    }


def _sanitize_filename(filename):
    """Remove unsafe characters from filename."""
    return filename.replace('/', '_').replace('\\', '_').replace(':', '-').replace(' ', '_')


def _serve_zip(files_list, zip_filename):
    """Helper: Create and serve a zip file from list of file objects."""
    zip_buffer = BytesIO()
    with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
        seen_names = set()
        for item in files_list:
            fname = item['filename']
            # Ensure uniqueness in zip
            if fname in seen_names:
                base, ext = fname.rsplit('.', 1)
                fname = f"{base}_{len(seen_names)}.{ext}"
            
            seen_names.add(fname)
            
            try:
                with item['file'].open('rb') as f:
                    zf.writestr(fname, f.read())
            except Exception:
                # If a file fails to open types (e.g. missing on disk), skip it and continue
                continue
                
    zip_buffer.seek(0)
    response = HttpResponse(zip_buffer.getvalue(), content_type="application/zip")
    response['Content-Disposition'] = f'attachment; filename="{zip_filename}"'
    return response


# Excel Exporter
#####################################################################
def fetch_excel(request, queryset, exclude_fields=None, hidden_fields=None, sheet_title="Excel"):
    """
    Export a queryset to Excel with Smart Hiding.
    
    Args:
    - queryset: Data to export.
    - exclude_fields: List of field names to completely omit, on top of the ones the
                      model hides from this user (`dlux_field_permissions`).
    - hidden_fields: List of field names to include but hide the column.
                     (FileFields and Auto-Timestamps are automatically hidden).
    - sheet_title: Title of the worksheet.
    """
    s = get_strings()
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
    model = None
    if isinstance(queryset, QuerySet):
        model = queryset.model
    elif isinstance(queryset, list) and queryset:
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
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title or "Export"

    # Write Header Row
    append_text_safe_row(ws, [f['verbose'] for f in final_fields])

    # Write Data Rows
    for obj in data_list:
        row = []
        for field_info in final_fields:
            name = field_info['name']
            
            # Simple attribute access
            val = visible_value(request.user, obj, name, getattr(obj, name, ""))
            
            # Files (their stored name), linked records, enums and dates as text
            if val is not None:
                row.append(str(val))
            else:
                row.append("")
        append_text_safe_row(ws, row)

    # Apply Hidden Columns
    # openpyxl columns are 1-indexed (A=1, B=2...)
    for idx, field_info in enumerate(final_fields, start=1):
        if field_info['hidden']:
            col_letter = get_column_letter(idx)
            ws.column_dimensions[col_letter].hidden = True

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

def _log_download_action(request, filename, model_name="Document", count=1):
    """Helper to log download actions."""
    try:
        if not request.user.is_authenticated:
            return
        log_user_action(request, "DOWNLOAD", model_name=model_name, details={'filename': filename, 'count': count})
    except Exception as e:
        print(f"Logging failed: {e}")
