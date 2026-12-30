"""Serve a stored file with range and revalidation support.

Callers keep their own access checks; this only turns an already-authorised
file into a response. A viewer such as pdf.js asks for byte ranges when the
server allows them, so it can draw the first page before a large scan has
finished downloading, and a reopened record revalidates with a 304 instead of
downloading the file again.

Who sends the bytes: the proxy, when it says on the request that it can, so a
large or slow download does not hold one of the app's few threads. The
generated proxy sets ``X-Dlux-Send-From`` to the media folder it has mounted
(stack schema 6) and picks up the ``X-Accel-Redirect`` answer. Any other proxy
sets nothing, and the app sends the file itself.
"""

import hashlib
import mimetypes
import os
import re
import stat
from types import SimpleNamespace
from urllib.parse import quote

from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils.cache import get_conditional_response
from django.utils.http import content_disposition_header, http_date, quote_etag

CHUNK_SIZE = 64 * 1024
# Private: these files sit behind a login. no-cache: revalidate every time, so a
# replaced file is never shown stale, but an unchanged one costs a 304.
CACHE_CONTROL = 'private, no-cache'
_RANGE = re.compile(r'^bytes=(\d*)-(\d*)$')

#: The media folder the proxy can send from. Both proxy templates overwrite any client value.
PROXY_SENDS_FROM = 'HTTP_X_DLUX_SEND_FROM'
#: The proxy's internal route; a browser asking for it directly gets a 404.
PROXY_PREFIX = '/_dlux_send/'
#: Types a browser shows without running them. Anything else could act as this site, so it
#: is a download in a sandbox, as on the proxy's own `/media/` routes.
INLINE_TYPES = frozenset({
    'application/pdf', 'image/avif', 'image/bmp', 'image/gif', 'image/jpeg', 'image/png',
    'image/vnd.microsoft.icon', 'image/webp', 'image/x-icon', 'image/x-ms-bmp',
})
SANDBOX_POLICY = "default-src 'none'; sandbox"


def _type_of(filename):
    guessed, encoding = mimetypes.guess_type(filename)
    # `guess_type` names what is inside a compressed file, not the file itself.
    return 'application/octet-stream' if encoding or not guessed else guessed


def opens_in_browser(name):
    """Does a browser show the stored file ``name``, or only save it?"""
    return _type_of(name) in INLINE_TYPES


def is_media_address(url):
    """Does ``url`` lead to ``MEDIA_URL``, and not to a view of the project, which may answer with a page of its own?"""
    return settings.MEDIA_URL not in ('', '/') and url.startswith(settings.MEDIA_URL)


def _file_state(file_field):
    storage, name = file_field.storage, file_field.name
    size = storage.size(name)
    try:
        modified = storage.get_modified_time(name).timestamp()
    except (NotImplementedError, AttributeError, OSError):
        modified = None
    digest = hashlib.sha256(f'{name}:{size}:{modified}'.encode()).hexdigest()[:32]
    return size, modified, quote_etag(digest)


def parse_range(header, size):
    """`(start, end)` inclusive for a single satisfiable range, None to serve the
    whole file, or False when the range cannot be satisfied."""
    match = _RANGE.match((header or '').strip())
    if not match:
        return None
    first, last = match.groups()
    if not first and not last:
        return None
    if not first:
        suffix = int(last)
        if suffix == 0:
            return False
        return max(size - suffix, 0), size - 1
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if start >= size or start > end:
        return False
    return start, end


def _chunks(handle, remaining):
    try:
        while remaining > 0:
            data = handle.read(min(CHUNK_SIZE, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data
    finally:
        handle.close()


def _proxy_path(request, storage, name):
    """Where the proxy finds the file, or None when the app has to send it.

    Only a plain file under ``MEDIA_ROOT`` qualifies: a storage that opens files in its own
    way (remote, encrypted) holds something else on disk than what the user should get.
    """
    announced = request.META.get(PROXY_SENDS_FROM)
    if not announced or not settings.MEDIA_ROOT or not isinstance(storage, FileSystemStorage):
        return None
    if any(getattr(type(getattr(storage, '_wrapped', storage)), method) is not getattr(FileSystemStorage, method)
           for method in ('open', '_open')):
        return None
    root = os.path.realpath(settings.MEDIA_ROOT)
    if os.path.realpath(announced) != root:
        return None
    path = os.path.realpath(storage.path(name))
    if not path.startswith(root + os.sep):
        return None
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return None
    # nginx sends files as its own user; one it may not read would become an error page.
    if not stat.S_ISREG(mode) or not mode & stat.S_IROTH:
        return None
    return PROXY_PREFIX + quote(os.path.relpath(path, root).replace(os.sep, '/'))


def serve_stored(request, name, *, storage=None, **options):
    """`serve_file` for a storage name, such as a backup or a finished job's file."""
    return serve_file(request, SimpleNamespace(storage=storage or default_storage, name=name), **options)


def serve_file(request, file_field, *, content_type=None, as_attachment=False, filename=None):
    """Respond with `file_field`: 200, 206 for one byte range, 304, or 416.

    Without a ``filename`` a document file goes by the naming rule of its record
    (`dlux.utils.file_names`), and so does one whose stored name is random; any other keeps its stored name.

    Behind a proxy that sends files itself, a 200 is empty and names the file for it; the
    proxy then answers the range.
    """
    if not file_field or not file_field.name or not file_field.storage.exists(file_field.name):
        raise Http404('No file is attached.')
    # The type is that of the stored file, whatever a value in the name ends with.
    content_type = content_type or _type_of(filename or file_field.name)
    if not filename:
        from ..utils.file_names import sent_name

        filename = sent_name(file_field, getattr(request, 'user', None))
    size, modified, etag = _file_state(file_field)
    runs_in_browser = content_type.split(';')[0].strip().lower() not in INLINE_TYPES
    as_attachment = as_attachment or runs_in_browser

    def finish(response):
        if runs_in_browser:
            response['Content-Security-Policy'] = SANDBOX_POLICY
        response['X-Content-Type-Options'] = 'nosniff'
        response['ETag'] = etag
        if modified is not None:
            response['Last-Modified'] = http_date(modified)
        response['Cache-Control'] = CACHE_CONTROL
        response['Accept-Ranges'] = 'bytes'
        return response

    conditional = get_conditional_response(request, etag=etag, last_modified=modified)
    if conditional is not None:
        if conditional.status_code == 304:
            # The file is the same, its name may not be: the browser takes it into the copy it has.
            conditional['Content-Disposition'] = content_disposition_header(as_attachment, filename)
        return finish(conditional)

    proxy_path = _proxy_path(request, file_field.storage, file_field.name)
    if proxy_path is not None:
        response = HttpResponse(content_type=content_type)
        response['X-Accel-Redirect'] = proxy_path
        response['Content-Disposition'] = content_disposition_header(as_attachment, filename)
        return finish(response)

    requested = request.META.get('HTTP_RANGE')
    if_range = request.META.get('HTTP_IF_RANGE')
    if requested and (not if_range or if_range.strip() == etag):
        span = parse_range(requested, size)
        if span is False:
            response = HttpResponse(status=416)
            response['Content-Range'] = f'bytes */{size}'
            return finish(response)
        if span is not None:
            start, end = span
            handle = file_field.storage.open(file_field.name, 'rb')
            handle.seek(start)
            response = StreamingHttpResponse(
                _chunks(handle, end - start + 1), status=206, content_type=content_type,
            )
            response['Content-Length'] = str(end - start + 1)
            response['Content-Range'] = f'bytes {start}-{end}/{size}'
            response['Content-Disposition'] = content_disposition_header(as_attachment, filename)
            return finish(response)

    response = FileResponse(
        file_field.storage.open(file_field.name, 'rb'), as_attachment=as_attachment, filename=filename,
        content_type=content_type,
    )
    return finish(response)
