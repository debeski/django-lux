"""Built-in file types: PDF, and JPEG/PNG/TIFF/WebP images that become PDF pages."""

import time
import zlib
from io import BytesIO

IMAGE_FORMATS = ('JPEG', 'PNG', 'TIFF', 'WEBP')
# Refuse a single frame above this many pixels: ~ an A3 page scanned at 1200 DPI.
MAX_IMAGE_PIXELS = 280_000_000
_TIFF_ORIENTATION = 274
# A page that has to be turned is held twice while it is made.
MAX_REDRAWN_PIXELS = 50_000_000
MAX_PAGES = 1000
#: What the pages of one file may unpack to in all, in bytes.
MAX_UNPACKED_BYTES = 2 * 1024 ** 3
#: What they may be packed to again, and how long that may take. Half the time a web server gives a request.
MAX_PDF_BYTES = 500 * 1024 ** 2
MAX_PDF_SECONDS = 60
DEFAULT_DPI = 150
# Level 9 needs minutes for a dithered page and saves about a tenth.
PDF_COMPRESSION = 6


def sniff_pdf(data):
    return b'%PDF-' in data[:1024]


def _open_image(data):
    """``(image, parts)``, see `dlux.utils.images.open_picture`."""
    import warnings

    from PIL import Image

    from dlux.utils.images import open_picture

    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        image, parts = open_picture(data, IMAGE_FORMATS)
    if image.width * image.height > MAX_IMAGE_PIXELS:
        image.close()
        raise ValueError('Image is too large.')
    return image, parts


def sniff_image(data):
    from PIL import Image

    from dlux.utils.images import READ_ERRORS

    try:
        image, _parts = _open_image(data)
        with image:
            image.verify()
        return True
    except (*READ_ERRORS, Image.DecompressionBombWarning):
        return False


def _frames(image):
    """The pages one after the other, so that only one is held."""
    from PIL import Image, ImageSequence

    if image.format != 'TIFF':
        image.seek(0)
        yield image
        return
    unpacked, limit = 0, min(MAX_IMAGE_PIXELS, Image.MAX_IMAGE_PIXELS or MAX_IMAGE_PIXELS)
    for number, frame in enumerate(ImageSequence.Iterator(image)):
        pixels = frame.width * frame.height
        unpacked += pixels // 2 if frame.mode == '1' else pixels * len(_page_mode(frame))
        # Pillow turns a page while it loads it.
        turned = frame.tag_v2.get(_TIFF_ORIENTATION, 1) != 1 and pixels > MAX_REDRAWN_PIXELS
        if number >= MAX_PAGES or pixels > limit or turned or unpacked > MAX_UNPACKED_BYTES:
            raise ValueError('The image has too many pages or is too large.')
        yield frame


def _is_clear(frame):
    return frame.has_transparency_data


def _page_mode(frame):
    """The mode the PDF writer takes this image in."""
    if _is_clear(frame):
        return 'RGB'
    if frame.mode.startswith('I;16'):
        return 'L'
    return frame.mode if frame.mode in _COLOR_SPACES else 'RGB'


def _packed_pixels(frame, deadline):
    """The page's pixels, opaque and compressed, made a band of rows at a time so that it is never held twice."""
    from PIL import Image

    from dlux.utils.images import eight_bit, grey_step

    mode, clear, step = _page_mode(frame), _is_clear(frame), grey_step(frame)
    packer, packed = zlib.compressobj(PDF_COMPRESSION), []
    rows = max(1, 1_000_000 // frame.width)
    frame.load()
    for top in range(0, frame.height, rows):
        if time.monotonic() > deadline:
            raise ValueError('The image takes too long.')
        band = eight_bit(frame.crop((0, top, frame.width, min(top + rows, frame.height))), step)
        if clear:
            band = band if band.mode == 'RGBA' else band.convert('RGBA')
            flat = Image.new('RGB', band.size, (255, 255, 255))
            flat.paste(band, mask=band)
            band = flat
        elif band.mode != mode:
            band = band.convert(mode)
        packed.append(packer.compress(band.tobytes()))
    packed.append(packer.flush())
    return b''.join(packed)


def _dpi(image, parts):
    from dlux.utils.image_parts import exif_facts

    dpi = image.info.get('dpi')
    if dpi is None and image.format == 'JPEG' and parts.exif:
        dpi = exif_facts(parts.exif)[1]
        if dpi is None:
            dpi = 72  # what a camera that gives no number means
    try:
        value = float(dpi[0] if isinstance(dpi, (tuple, list)) else dpi)
    except (TypeError, ValueError, IndexError):
        return DEFAULT_DPI
    return value if 72 <= value <= 1200 else DEFAULT_DPI


# EXIF orientation -> clockwise page rotation for an untouched JPEG; mirrored
# orientations (2, 4, 5, 7) cannot be expressed as /Rotate and are re-drawn losslessly.
_JPEG_ROTATION = {1: 0, 3: 180, 6: 90, 8: 270}
_COLOR_SPACES = {'1': ('/DeviceGray', 1), 'L': ('/DeviceGray', 8), 'RGB': ('/DeviceRGB', 8), 'CMYK': ('/DeviceCMYK', 8)}


def _image_stream(width, height, mode, data, *, jpeg):
    from pypdf.generic import NameObject, NumberObject, StreamObject

    color_space, bits = _COLOR_SPACES[mode]
    stream = StreamObject()
    stream.set_data(data)
    stream.update({
        NameObject('/Filter'): NameObject('/DCTDecode' if jpeg else '/FlateDecode'),
        NameObject('/Type'): NameObject('/XObject'),
        NameObject('/Subtype'): NameObject('/Image'),
        NameObject('/Width'): NumberObject(width),
        NameObject('/Height'): NumberObject(height),
        NameObject('/ColorSpace'): NameObject(color_space),
        NameObject('/BitsPerComponent'): NumberObject(bits),
    })
    return stream


def _add_image_page(writer, stream, width, height, dpi, rotate=0):
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    page_w, page_h = width * 72.0 / dpi, height * 72.0 / dpi
    page = writer.add_blank_page(width=page_w, height=page_h)
    content = DecodedStreamObject()
    content.set_data(f'q {page_w:.4f} 0 0 {page_h:.4f} 0 0 cm /Im0 Do Q'.encode())
    page[NameObject('/Resources')] = DictionaryObject({
        NameObject('/XObject'): DictionaryObject({NameObject('/Im0'): writer._add_object(stream)}),
    })
    page[NameObject('/Contents')] = writer._add_object(content.flate_encode())
    if rotate:
        page.rotate(rotate)


def image_to_pdf(data):
    """One PDF page per image (per frame of a multi-page TIFF), sized from the image at its own DPI, without quality loss.

    A JPEG is embedded with its compressed pixels untouched (its EXIF orientation
    becomes the page rotation); every other image is stored as Flate-compressed
    pixels, which is lossless. Only what draws the picture goes into the page.
    Transparency is flattened onto white.
    """
    from PIL import Image
    from pypdf import PdfWriter

    from dlux.utils.image_parts import exif_facts
    from dlux.utils.images import MAX_PIXELS, READ_ERRORS, most_pixels, picture_turn

    writer = PdfWriter()
    try:
        image, parts = _open_image(data)
        with image:
            dpi = _dpi(image, parts)
            turn = picture_turn(parts)
            rotation = _JPEG_ROTATION.get(exif_facts(parts.exif)[0]) if turn is not None else 0
            if image.format == 'JPEG' and image.mode in ('L', 'RGB') and rotation is not None:
                stream = _image_stream(image.width, image.height, image.mode, parts.drawn, jpeg=True)
                _add_image_page(writer, stream, image.width, image.height, dpi, rotation)
            else:
                if image.format in MAX_PIXELS and image.width * image.height > most_pixels(image):
                    raise ValueError('Image is too large.')
                deadline, packed = time.monotonic() + MAX_PDF_SECONDS, 0
                for frame in _frames(image):
                    if turn is not None:
                        if frame.width * frame.height > MAX_REDRAWN_PIXELS:
                            raise ValueError('Image is too large.')
                        frame = frame.transpose(turn)
                    pixels = _packed_pixels(frame, deadline)
                    packed += len(pixels)
                    if packed > MAX_PDF_BYTES:
                        raise ValueError('The PDF would be too large.')
                    stream = _image_stream(frame.width, frame.height, _page_mode(frame), pixels, jpeg=False)
                    _add_image_page(writer, stream, frame.width, frame.height, dpi)
    except (*READ_ERRORS, Image.DecompressionBombWarning) as exc:
        raise ValueError('The image could not be read.') from exc
    output = BytesIO()
    writer.write(output)
    return output.getvalue()
