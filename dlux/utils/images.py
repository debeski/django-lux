"""Uploaded pictures redrawn small, upright and without the data a camera adds."""

import io
import posixpath

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

# MPO is the multi-picture JPEG of phones that add an HDR or depth picture.
JPEG_FORMATS = ('JPEG', 'MPO')

# A JPEG is decoded at a reduced scale; the other formats are decoded whole.
MAX_DECODED_PIXELS = 50_000_000

# Pillow raises SyntaxError for some broken PNG files.
READ_ERRORS = (OSError, ValueError, SyntaxError, Image.DecompressionBombError)


class PictureError(ValueError):
    """The file is not a picture that can be read safely."""


class RedrawnPicture(ContentFile):
    """The result of :func:`redraw_picture`, which needs no second pass."""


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
        image = Image.open(file)
        if image.format in JPEG_FORMATS:
            image.draft(None, (edge * 2, edge * 2))
        elif image.width * image.height > MAX_DECODED_PIXELS:
            raise PictureError('The picture has too many pixels.')
        image.load()
        profile = image.info.get('icc_profile') if image.mode in ('RGB', 'RGBA') else None
        image = ImageOps.exif_transpose(image)
        image = image.convert('RGBA' if image.has_transparency_data else 'RGB')
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        image.info = {}
        output = io.BytesIO()
        image.save(output, format='WEBP', quality=80, exif=b'', **({'icc_profile': profile} if profile else {}))
    except PictureError:
        raise
    except READ_ERRORS as error:
        raise PictureError(str(error)) from error
    stem = posixpath.splitext(posixpath.basename(str(file.name or '')))[0] or 'picture'
    return RedrawnPicture(output.getvalue(), name=f'{stem}.webp')
