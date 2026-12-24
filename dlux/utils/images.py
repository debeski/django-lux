"""Uploaded pictures redrawn small, upright and without the data a camera adds."""

import io
import posixpath
import struct
import zlib

from django.core.files.base import ContentFile
from PIL import Image

from .image_parts import (
    PictureParts, avif_without_exif, check_bmp, check_tiff, exif_facts, picture_format, read_parts,
)

# The most pixels decoded for one upload: about half a gigabyte of memory.
MAX_DECODED_PIXELS = 50_000_000
# Whole, a JPEG may be a photo of the usual 61 megapixels. Decoded at a reduced
# scale, only the reduced size counts. For a WebP or an AVIF the decoder needs three times
# the memory, for a JPEG 2000 four times, and that one is slow.
MAX_PIXELS = {'AVIF': 25_000_000, 'JPEG': 65_000_000, 'JPEG2000': 15_000_000, 'WEBP': 25_000_000}

# What Pillow lets out of a damaged file, depending on where it is damaged.
READ_ERRORS = (
    ArithmeticError, AssertionError, AttributeError, EOFError, LookupError, MemoryError, OSError, RuntimeError,
    SyntaxError, TypeError, ValueError,
    struct.error, zlib.error, Image.DecompressionBombError,
)

# Taken apart by `read_parts` before Pillow opens them.
_READ_FORMATS = ('GIF', 'ICO', 'JPEG', 'PNG', 'WEBP')
# What is opened at all. Pillow knows many more, some of them no pictures.
PICTURE_FORMATS = (*_READ_FORMATS, 'AVIF', 'BMP', 'JPEG2000', 'PSD', 'TIFF')

_Turn = Image.Transpose
_TURNS = {
    2: _Turn.FLIP_LEFT_RIGHT, 3: _Turn.ROTATE_180, 4: _Turn.FLIP_TOP_BOTTOM, 5: _Turn.TRANSPOSE,
    6: _Turn.ROTATE_270, 7: _Turn.TRANSVERSE, 8: _Turn.ROTATE_90,
}


class PictureError(ValueError):
    """The file is not a picture that can be read safely."""


class RedrawnPicture(ContentFile):
    """The result of :func:`redraw_picture`, which needs no second pass."""


def open_picture(data, formats=PICTURE_FORMATS):
    """``(image, parts)`` of ``data``, a file somebody uploaded.

    Pillow is given only the parts that draw the picture. A format that cannot be
    taken apart is opened as it is.
    """
    known = picture_format(data[:32])
    if known:
        parts, formats = read_parts(data, known), [known] if known in formats else []
    else:
        if data[:2] in (b'II', b'MM'):
            check_tiff(data)
        elif data[:2] == b'BM':
            check_bmp(data)
        elif data[4:8] == b'ftyp':
            data = avif_without_exif(data)
        parts = PictureParts(data)
        # Pillow has some formats only when it was built with their library.
        Image.init()
        formats = [name for name in formats if name not in _READ_FORMATS and name in Image.OPEN]
    if not formats:
        raise PictureError('This format is not taken here.')
    image = Image.open(io.BytesIO(parts.drawn), formats=formats)
    if not known:
        parts = parts._replace(exif=image.info.get('exif') or b'')
    return image, parts


def _decode(image, parts, edge):
    """Decode ``image``, a JPEG at the smallest scale that has ``edge`` pixels on its long side."""
    if parts.scales:
        longest = max(image.size)
        image.draft(None, tuple(max(1, side * edge // longest) for side in image.size))
    if image.width * image.height > MAX_PIXELS.get(image.format, MAX_DECODED_PIXELS):
        raise PictureError('The picture has too many pixels.')
    image.load()


def picture_turn(parts):
    """What turns the picture of ``parts`` the way it was held, or None.

    Read from the EXIF block alone, as browsers do: a block that cannot be read says
    nothing about the way up.
    """
    return _TURNS.get(exif_facts(parts.exif)[0])


def redraw_picture(file, edge):
    """``file`` as a new WebP at most ``edge`` pixels long, named like the original.

    Only the pixels and the colour profile carry over. A phone stores the picture
    as its sensor saw it, with the way it was held, the place and the camera as
    metadata: the turn is applied to the pixels and the rest is dropped.
    """
    if isinstance(file, RedrawnPicture):
        return file
    try:
        file.seek(0)
        image, parts = open_picture(file.read())
        # Twice the size, so the shrinking has something to smooth.
        _decode(image, parts, edge * 2)
        turn = picture_turn(parts)
        profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
        mode = 'RGBA' if image.has_transparency_data else 'RGB'
        if image.mode != mode:
            image = image.convert(mode)
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        if turn is not None:
            image = image.transpose(turn)
        image.info = {}
        output = io.BytesIO()
        image.save(output, format='WEBP', quality=80, exif=b'', **({'icc_profile': profile} if profile else {}))
    except PictureError:
        raise
    except READ_ERRORS as error:
        raise PictureError(str(error)) from error
    stem = posixpath.splitext(posixpath.basename(str(file.name or '')))[0] or 'picture'
    return RedrawnPicture(output.getvalue(), name=f'{stem}.webp')
