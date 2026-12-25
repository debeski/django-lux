"""Uploaded pictures made upright, small and free of the data a camera adds."""

import io
import posixpath
import struct
import zlib

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from .image_parts import (
    PictureParts, avif_without_exif, begins_like_a_picture, check_bmp, check_tiff, exif_facts, picture_format,
    png_colour_chunks, read_parts, webp_is_lossless, without_screen_serial,
)

# The most pixels decoded for one upload. Most pictures then need less than half a gigabyte;
# a JPEG in many passes that is turned at its full size needs about one.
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

# What `clean_picture` can write back as it came.
CLEANED_FORMATS = ('GIF', 'ICO', 'JPEG', 'PNG', 'WEBP')
# What is opened at all. Pillow knows many more, some of them no pictures.
PICTURE_FORMATS = (*CLEANED_FORMATS, 'AVIF', 'BMP', 'JPEG2000', 'PSD', 'TIFF')
# A field that cleans pictures refuses those it cannot clean, instead of storing them with what they hide.
PICTURE_SUFFIXES = frozenset((
    '.avif', '.bmp', '.gif', '.heic', '.heics', '.heif', '.heifs', '.hif', '.ico', '.jfif', '.jp2', '.jpe', '.jpeg',
    '.jpg', '.jxl', '.png', '.psd', '.tif', '.tiff', '.webp',
    # Raw files of cameras
    '.3fr', '.arw', '.cr2', '.cr3', '.crw', '.dng', '.erf', '.mrw', '.nef', '.nrw', '.orf', '.pef', '.raf', '.rw2',
    '.rwl', '.sr2', '.srf', '.srw', '.x3f',
))

_TIFF_BITS = 258

_Turn = Image.Transpose
_TURNS = {
    2: _Turn.FLIP_LEFT_RIGHT, 3: _Turn.ROTATE_180, 4: _Turn.FLIP_TOP_BOTTOM, 5: _Turn.TRANSPOSE,
    6: _Turn.ROTATE_270, 7: _Turn.TRANSVERSE, 8: _Turn.ROTATE_90,
}
_SIDEWAYS = frozenset((_Turn.TRANSPOSE, _Turn.ROTATE_270, _Turn.TRANSVERSE, _Turn.ROTATE_90))


class PictureError(ValueError):
    """The file is not a picture that can be read safely."""


class PictureTooLargeError(PictureError):
    """The picture has more pixels than are decoded for one upload."""


def refused_picture(error, strings):
    """The ``ValidationError`` a form shows for a :class:`PictureError`, from ``strings = get_strings()``."""
    if isinstance(error, PictureTooLargeError):
        return ValidationError(strings.get(
            'msg_picture_too_large', 'This picture has too many pixels. Choose a smaller one.'))
    return ValidationError(strings.get(
        'msg_picture_unreadable', 'This picture cannot be read. Choose a JPEG, PNG or WebP file.'))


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
        formats = [name for name in formats if name not in CLEANED_FORMATS and name in Image.OPEN]
    if not formats:
        raise PictureError('This format is not taken here.')
    try:
        image = Image.open(io.BytesIO(parts.drawn), formats=formats)
    except Image.DecompressionBombError as error:
        raise PictureTooLargeError(str(error)) from error
    if not known:
        parts = parts._replace(exif=image.info.get('exif') or b'')
    clear = image.info.get('transparency')
    if known == 'PNG' and image.mode == 'L' and isinstance(clear, int):
        # Pillow stretches greys of two and four bits to eight, but not the one that is see-through.
        image.info['transparency'] = clear * {2: 85, 4: 17}.get(parts.drawn[24], 1)
    return image, parts


def check_picture(file):
    """The picture in ``file``, opened but not decoded, for a field that stores the file as it came."""
    try:
        file.seek(0)
        image, _parts = open_picture(file.read())
        # Afterwards an image cannot be read any more, so its size and format are what is left of it.
        image.verify()
        return image
    except PictureError:
        raise
    except READ_ERRORS as error:
        raise PictureError(str(error)) from error
    finally:
        file.seek(0)


def most_pixels(image):
    """How many pixels ``image`` may have to be decoded. A JPEG in four colours needs twice the memory."""
    limit = MAX_PIXELS.get(image.format, MAX_DECODED_PIXELS)
    return limit // 2 if image.mode == 'CMYK' else limit


def _decode(image, parts, edge):
    """Decode ``image``, a JPEG at the smallest scale that has ``edge`` pixels on its long side; 0 is whole."""
    if edge and parts.scales:
        longest = max(image.size)
        image.draft(None, tuple(max(1, side * edge // longest) for side in image.size))
    if image.width * image.height > most_pixels(image):
        raise PictureTooLargeError('The picture has too many pixels.')
    image.load()


def picture_turn(parts):
    """What turns the picture of ``parts`` the way it was held, or None.

    Read from the EXIF block alone, as browsers do: a block that cannot be read says
    nothing about the way up.
    """
    return _TURNS.get(exif_facts(parts.exif)[0])


def grey_step(image):
    """How many of the 16-bit greys of ``image`` make one of 8 bits. A scan of 12 bits counts to 4095 only."""
    return 4095 / 255 if getattr(image, 'tag_v2', {}).get(_TIFF_BITS) == (12,) else 257


def eight_bit(image, step=None):
    """A picture of 16-bit greys with 8 bits, which Pillow would cut off at 255 instead.

    ``step`` is the :func:`grey_step` of the file, for a part of its picture.
    """
    if not image.mode.startswith('I;16'):
        return image
    step = step or grey_step(image)
    clear, info = image.info.get('transparency'), image.info
    image = image.convert('I').point(lambda value: value / step).convert('L')
    image.info = {key: value for key, value in info.items() if key != 'transparency'}
    if isinstance(clear, int):
        image.info['transparency'] = int(clear / step)
    return image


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
        image = eight_bit(image)
        mode = 'RGBA' if image.has_transparency_data else 'RGB'
        if image.mode != mode:  # converting copies the whole picture
            image = image.convert(mode)
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        if turn is not None:
            image = image.transpose(turn)
        image.info = {}
        options = {'icc_profile': without_screen_serial(profile)} if profile else {}
        output = io.BytesIO()
        image.save(output, format='WEBP', quality=80, exif=b'', **options)
    except PictureError:
        raise
    except READ_ERRORS as error:
        raise PictureError(str(error)) from error
    stem = posixpath.splitext(posixpath.basename(str(file.name or '')))[0] or 'picture'
    return RedrawnPicture(output.getvalue(), name=f'{stem}.webp')


def is_picture(file):
    """Does the name or the beginning of ``file`` say that it is a picture?"""
    if posixpath.splitext(str(file.name or ''))[1].lower() in PICTURE_SUFFIXES:
        return True
    file.seek(0)
    head = file.read(32)
    file.seek(0)
    return begins_like_a_picture(head)


class CleanPicture(SimpleUploadedFile):
    """The result of :func:`clean_picture`, which needs no second pass."""

    #: The size of the file as it arrived, which is what a size limit is for.
    uploaded_size = 0


def clean_picture(file, edge=0):
    """``file`` in its own format, upright, at most ``edge`` pixels long, without hidden data.

    A picture that already is upright and small enough keeps its exact pixels; only
    the parts that do not draw it are left out. So does an animation or an icon,
    whatever its size, because redrawing would lose frames. ``edge=0`` shrinks nothing.
    """
    if isinstance(file, CleanPicture):
        return file
    try:
        file.seek(0)
        data = file.read()
        image, parts = open_picture(data, CLEANED_FORMATS)
        format_name, size, turn = image.format, image.size, picture_turn(parts)
        shrinks = bool(edge) and max(size) > edge
        has_frames = format_name == 'ICO' or getattr(image, 'is_animated', False)
        redraws = (shrinks or turn is not None) and not has_frames
        # A JPEG that is not redrawn is only looked at in small, which tells whether it can be read whole.
        _decode(image, parts, edge if shrinks else 0 if redraws else 1)
        cleaned = _redrawn_as(image, format_name, edge, turn, size, parts) if redraws else parts.drawn
    except PictureError:
        raise
    except READ_ERRORS as error:
        raise PictureError(str(error)) from error
    name = posixpath.basename(str(file.name or '')) or f'picture.{format_name.lower()}'
    result = CleanPicture(name, cleaned, content_type=Image.MIME[format_name])
    result.uploaded_size = len(data)
    return result


def _density(image, parts, before, after):
    """``{'dpi': …}`` that prints the picture as large as before, or nothing when the file does not say."""
    dpi = image.info.get('dpi')
    if not dpi and image.format == 'JPEG' and exif_facts(parts.exif)[1]:
        dpi = (exif_facts(parts.exif)[1],) * 2
    if not (isinstance(dpi, tuple) and len(dpi) == 2):
        return {}
    scaled = tuple(float(value) * after / before for value in dpi)
    return {'dpi': scaled} if all(1 <= value <= 30_000 for value in scaled) else {}


def _redrawn_as(image, format_name, edge, turn, size, parts):
    """The decoded picture of ``parts`` turned upright and at most ``edge`` pixels long, as ``format_name``.

    ``size`` is that of the file, because ``image`` may have been decoded at a smaller scale.
    """
    profile = image.info.get('icc_profile')
    source = image
    image = eight_bit(image)
    if image.has_transparency_data:
        if image.mode not in ('LA', 'RGBA'):
            image = image.convert('LA' if image.mode == 'L' else 'RGBA')
    elif image.mode == '1':
        image = image.convert('L')
    elif image.mode not in ('L', 'RGB', 'CMYK'):
        image = image.convert('RGB')
    if edge:
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    options = {} if format_name == 'WEBP' else _density(source, parts, max(size), max(image.size))
    if turn is not None:
        turned = image.transpose(turn)
        image.close()
        image = turned
        if turn in _SIDEWAYS and options:
            options['dpi'] = options['dpi'][::-1]
    if source is not image:
        source.close()  # a large picture is not held twice while it is written
    image.info = {}
    if profile:
        options['icc_profile'] = profile
    if format_name == 'JPEG':
        options |= {'quality': 90, 'optimize': True, 'progressive': True}
    elif format_name == 'WEBP':
        # Without loss, these only say how long to look for a smaller file. More takes up to ten seconds.
        options |= {'lossless': True, 'quality': 20, 'method': 1} if webp_is_lossless(parts.drawn) else {'quality': 90}
    else:
        options['pnginfo'] = PngInfo()
        for kind, body in png_colour_chunks(parts.drawn):
            options['pnginfo'].add(kind, body)
    output = io.BytesIO()
    image.save(output, format=format_name, **options)
    return output.getvalue()
