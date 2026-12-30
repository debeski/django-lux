"""dlux.utils.zip_stream — a ZIP of stored files that is sent while it is made, a piece at a time.

Nothing is compressed: documents and pictures are already, and compressing them again costs
minutes of a server's time for a few percent.
"""
import logging
import time
import zipfile

from django.http import StreamingHttpResponse
from django.utils.http import content_disposition_header

logger = logging.getLogger('dlux')

CHUNK_SIZE = 256 * 1024


class _Pipe:
    """What the archive writes to; the pieces are taken out as they come."""

    def __init__(self):
        self.pieces = []

    def write(self, data):
        self.pieces.append(bytes(data))
        return len(data)

    def flush(self):
        pass

    def take(self):
        data, self.pieces = b''.join(self.pieces), []
        return data


def zip_pieces(files, note=None):
    """The bytes of a ZIP of ``files``, ``(name, stored file)`` pairs.

    A file that cannot be opened is left out. ``note(names)`` gets the names of those at the end
    and returns ``(name, text)`` of a text to add, or None. A file that breaks off while it is
    read ends the download: a ZIP that looks whole must not hold half a document.
    """
    pipe, unreadable = _Pipe(), []
    with zipfile.ZipFile(pipe, 'w', zipfile.ZIP_STORED) as archive:
        for name, stored in files:
            try:
                source = stored.storage.open(stored.name, 'rb')
            except Exception:
                logger.warning('A download leaves out a file that cannot be opened: %s', stored.name)
                unreadable.append(name)
                continue
            with source, archive.open(zipfile.ZipInfo(name, time.localtime()[:6]), 'w', force_zip64=True) as target:
                while chunk := source.read(CHUNK_SIZE):
                    target.write(chunk)
                    yield pipe.take()
        added = note(unreadable) if note else None
        if added:
            name, text = added
            # The mark at the start lets every editor read it as UTF-8.
            archive.writestr(zipfile.ZipInfo(name, time.localtime()[:6]), text.encode('utf-8-sig'))
    yield pipe.take()


def left_out_note(strings, names, missing=(), refused=0):
    """The ``note`` of ``zip_pieces()``: what is not in the ZIP and why, None when nothing is missing from it.

    ``names`` (``FileNames``) keeps the text apart from the files.
    """
    def note(unreadable):
        gone, lines = [*missing, *unreadable], []
        if gone:
            lines += [strings['download_left_out_missing'].replace('{count}', str(len(gone))), *(f'- {name}' for name in gone)]
        if refused:
            lines.append(strings['download_left_out_refused'].replace('{count}', str(refused)))
        # Lines end as every text editor of Windows expects.
        return (names.unused(strings['download_left_out'], '.txt'), '\r\n'.join([*lines, ''])) if lines else None

    return note


class ZipResponse(StreamingHttpResponse):
    """A ZIP as an attachment. ``content`` reads all of it, for code that asks for the bytes."""

    def __init__(self, files, filename, note=None):
        super().__init__(zip_pieces(files, note), content_type='application/zip')
        self['Content-Disposition'] = content_disposition_header(True, filename)
        self['X-Content-Type-Options'] = 'nosniff'
        self['Cache-Control'] = 'private, no-store'

    @property
    def content(self):
        whole = b''.join(self.streaming_content)
        self.streaming_content = [whole]
        return whole
