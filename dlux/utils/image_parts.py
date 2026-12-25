"""Picture files without the parts that do not draw the picture.

Each file is walked part by part and only the parts a viewer draws from are kept,
so the pixels, the frames and their timing stay exactly as they were. Everything
else is dropped, known or not: the place and the camera, an editor's notes, the
second picture of a phone's JPEG, and whatever was appended to the file.

Pillow is given the result, not the file somebody uploaded: it reads every note it
finds, and what a note asks for has nothing to do with the size of the picture.
"""

import re
import struct
import zlib
from typing import NamedTuple

_ERRORS = (IndexError, struct.error)

# What a file may ask for. Real ones stay far below.
#: The largest colour profile of a PNG, in bytes: Pillow reads no larger one.
MAX_PNG_PROFILE = 1024 * 1024
#: The most pixels in one picture of an icon. Real ones end at 1024 by 1024.
MAX_ICON_PIXELS = 4096 * 4096
#: How often a JPEG may draw over its picture. A progressive one does it about 10 times.
MAX_JPEG_SCANS = 50
#: The most parts of a JPEG. Real ones have some dozens.
MAX_JPEG_SEGMENTS = 5000
#: The most parts of a PNG. One of 50 million pixels has some 25,000.
MAX_PNG_CHUNKS = 100_000


class BrokenPictureFile(ValueError):
    """The file does not follow its format, or asks for more than a picture needs."""


class PictureParts(NamedTuple):
    """What :func:`read_parts` finds in a file."""

    #: The file with only the parts that draw the picture.
    drawn: bytes
    #: The camera's note: read for the way up, and never written back.
    exif: bytes = b''
    #: Can a decoder draw it at a smaller scale without holding it whole?
    scales: bool = False


def _slice(data, start, size):
    end = start + size
    if size < 0 or end > len(data):
        raise BrokenPictureFile('A part runs past the end of the file.')
    return data[start:end]


_SCREEN_TAGS = (b'mmod', b'meta')


def without_screen_serial(profile):
    """The colour profile ``profile`` with the tags that name a screen blanked.

    A Mac puts the profile of its screen into every screenshot, and Apple's ``mmod``
    tag holds the screen's serial number. Linux writes the same into ``meta``. No
    colour is read from either.
    """
    blanked = bytearray(profile)
    for at in range(132, 132 + 12 * min(int.from_bytes(profile[128:132], 'big'), 200), 12):
        if profile[at:at + 4] in _SCREEN_TAGS:
            start, size = struct.unpack_from('>II', profile, at + 4)
            end = min(start + size, len(profile))
            blanked[start + 8:end] = bytes(max(0, end - start - 8))
            blanked[84:100] = bytes(16)  # the checksum of the profile, which is optional
    return bytes(blanked)


_EXIF_NAME = b'Exif\0\0'
_ORIENTATION, _RESOLUTION, _RESOLUTION_UNIT = 0x0112, 0x011A, 0x0128
_SHORT, _LONG, _RATIONAL = 3, 4, 5


def exif_facts(exif):
    """``(orientation, dots per inch)`` of an EXIF block, each None where it does not say.

    Only these numbers are looked at, so nothing else in the block can be in the way.
    """
    if exif.startswith(_EXIF_NAME):
        exif = exif[len(_EXIF_NAME):]
    order = {b'II': '<', b'MM': '>'}.get(exif[:2])
    found = {}
    try:
        start = struct.unpack_from(f'{order}I', exif, 4)[0] if order else 0
        for index in range(struct.unpack_from(f'{order}H', exif, start)[0] if order else 0):
            at = start + 2 + 12 * index
            tag, kind = struct.unpack_from(f'{order}HH', exif, at)
            if tag in (_ORIENTATION, _RESOLUTION_UNIT) and kind in (_SHORT, _LONG):
                number_as = 'H' if kind == _SHORT else 'I'
                found.setdefault(tag, struct.unpack_from(f'{order}{number_as}', exif, at + 8)[0])
            elif tag == _RESOLUTION and kind == _RATIONAL:
                number, by = struct.unpack_from(f'{order}II', exif, struct.unpack_from(f'{order}I', exif, at + 8)[0])
                found.setdefault(tag, number / by if by else 0)
    except _ERRORS:
        pass  # what was found before the block ends still holds
    dots = found.get(_RESOLUTION)
    if dots and found.get(_RESOLUTION_UNIT) == 3:
        dots *= 2.54
    return found.get(_ORIENTATION), dots


# Inside a scan, FF 00 is a data byte and FF D0 to FF D7 are restart marks.
_SCAN_END = re.compile(rb'\xff[^\x00\xd0-\xd7\xff]')
# The frame headers (with DHT and DAC), DQT, DNL, DRI, DHP and EXP.
_JPEG_KEPT = frozenset((*range(0xC0, 0xD0), 0xDB, 0xDC, 0xDD, 0xDE, 0xDF))
_JPEG_FRAMES = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_JPEG_PROFILE = b'ICC_PROFILE\0'


def _jpeg_segment(marker, body):
    """What stays of one segment: its body, or None."""
    if marker in _JPEG_KEPT:
        return body
    if marker == 0xE0 and body.startswith(b'JFIF\0') and len(body) >= 12:
        return body[:12] + b'\0\0'  # without the thumbnail
    if marker == 0xE2 and body.startswith(_JPEG_PROFILE):
        return body
    if marker == 0xEE and body.startswith(b'Adobe'):
        return body[:12]
    return None


def _blank_serial_in_jpeg(parts):
    """The profile may be cut into several segments, each with the name and two numbers before its piece."""
    pieces = [index for index, part in enumerate(parts) if part.startswith(_JPEG_PROFILE)]
    profile = without_screen_serial(b''.join(parts[index][14:] for index in pieces))
    for index in pieces:
        size = len(parts[index]) - 14
        parts[index] = parts[index][:14] + profile[:size]
        profile = profile[size:]


def _print_size(dots):
    """An EXIF segment that says ``dots`` per inch and nothing else, or nothing for a number that makes no sense."""
    if not (dots and 1 <= dots <= 65535):
        return ()
    block = struct.pack(
        '>2sHIH HHII HHII HHIHH I II', b'MM', 42, 8, 3,
        _RESOLUTION, _RATIONAL, 1, 50, _RESOLUTION + 1, _RATIONAL, 1, 50, _RESOLUTION_UNIT, _SHORT, 1, 2, 0,
        0, round(dots * 100), 100)
    return b'\xff\xe1', struct.pack('>H', len(_EXIF_NAME) + len(block) + 2), _EXIF_NAME + block


def _jpeg(data):
    parts, position, segments = [b'\xff\xd8'], 2, 0
    front, says_size = 1, False
    exif, frame, scans = b'', None, []
    while True:
        segments += 1
        if segments > MAX_JPEG_SEGMENTS or len(scans) > MAX_JPEG_SCANS:
            raise BrokenPictureFile('The JPEG has too many parts.')
        # Stray bytes between two segments are skipped, as every viewer does.
        marker = 0
        while marker in (0, 0xFF):
            if marker == 0:
                position = data.find(b'\xff', position)
                if position < 0:
                    raise BrokenPictureFile('A JPEG marker is missing.')
            position += 1
            marker = data[position]
        position += 1
        if marker == 0xD9:
            parts.append(b'\xff\xd9')  # not written when it is missing, or half a file would pass for a whole one
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        size = struct.unpack_from('>H', data, position)[0]
        body = _slice(data, position + 2, size - 2)
        position += size
        if marker == 0xDA:
            scans.append(body[0])
            end = _SCAN_END.search(data, position)
            stop = end.start() if end else len(data)
            parts += (b'\xff\xda', struct.pack('>H', size), body, data[position:stop])
            position = stop
            if end is None:
                break
            continue
        if marker in _JPEG_FRAMES:
            frame = marker, body[5]
        if marker == 0xE1 and not exif and body.startswith(_EXIF_NAME):
            exif = body
        kept = _jpeg_segment(marker, body)
        if kept is not None:
            parts += (bytes((0xFF, marker)), struct.pack('>H', len(kept) + 2), kept)
            if marker == 0xE0:
                front, says_size = len(parts), says_size or kept[7] > 0
    if not (frame and scans):
        raise BrokenPictureFile('The JPEG draws nothing.')
    _blank_serial_in_jpeg(parts)
    if not says_size:
        # Many scans and everything Photoshop writes say it in the EXIF block alone.
        parts[front:front] = _print_size(exif_facts(exif)[1])
    # Drawn in more than one pass, or one colour after the other, it is held whole.
    scales = frame[0] in (0xC0, 0xC1) and scans == [frame[1]]
    return PictureParts(b''.join(parts), exif, scales)


_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_PNG_KEPT = frozenset((
    b'IHDR', b'PLTE', b'IDAT', b'IEND', b'tRNS',
    b'gAMA', b'cHRM', b'sRGB', b'iCCP', b'sBIT', b'cICP', b'mDCV', b'cLLI', b'bKGD', b'pHYs',
    b'acTL', b'fcTL', b'fdAT',
))


def _png_chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(body, zlib.crc32(kind)))


def _png_profile(body):
    """The ``iCCP`` chunk of ``body``, or nothing when its profile cannot be read, so nothing is drawn with it."""
    name, _zero, packed = body.partition(b'\0')
    unpacker = zlib.decompressobj()
    try:
        profile = unpacker.decompress(packed[1:], MAX_PNG_PROFILE)
    except zlib.error:
        return b''
    if unpacker.unconsumed_tail:
        raise BrokenPictureFile('The colour profile is too large.')
    if not profile:
        return b''
    blanked = without_screen_serial(profile)
    return _png_chunk(b'iCCP', body if blanked == profile else name + b'\0\0' + zlib.compress(blanked))


_PNG_END = _png_chunk(b'IEND', b'')


def _png(data):
    if data[:8] != _PNG_SIGNATURE:
        raise BrokenPictureFile('Not a PNG file.')
    parts, position, exif, seen, left = [_PNG_SIGNATURE], 8, b'', set(), MAX_PNG_CHUNKS
    while True:
        left -= 1
        if left < 0:
            raise BrokenPictureFile('The PNG has too many parts.')
        if b'IDAT' in seen and len(data) - position < len(_PNG_END):
            data = data[:position] + _PNG_END  # only the end mark is cut off or missing
        size, kind = struct.unpack_from('>I4s', data, position)
        body = _slice(data, position + 8, size)
        if kind == b'IHDR' and (seen or size != 13):
            raise BrokenPictureFile('A PNG begins with its one header.')
        if kind == b'eXIf' and not exif:
            exif = body
        if kind in _PNG_KEPT and not (kind == b'iCCP' and kind in seen):
            if struct.unpack_from('>I', data, position + 8 + size)[0] != zlib.crc32(body, zlib.crc32(kind)):
                raise BrokenPictureFile('A part of the PNG is damaged.')
            if kind == b'iCCP':
                parts.append(_png_profile(body))
            else:
                parts.append(data[position:position + size + 12])
        seen.add(kind)
        position += size + 12
        if kind == b'IEND':
            return PictureParts(b''.join(parts), exif)


_PNG_COLOUR = frozenset((b'gAMA', b'cHRM', b'sRGB', b'cICP'))


def png_colour_chunks(data):
    """``(name, body)`` of the chunks that say what the numbers in a PNG's pixels mean, but for the profile."""
    chunks, position = [], 8
    while position + 8 <= len(data):
        size, kind = struct.unpack_from('>I4s', data, position)
        if kind == b'IDAT':
            break
        if kind in _PNG_COLOUR:
            chunks.append((kind, _slice(data, position + 8, size)))
        position += size + 12
    return chunks


def _gif_blocks(data, position):
    """The end of a run of sub-blocks that starts at ``position``, which may be behind the end of the file."""
    while position < len(data) and data[position]:
        position += data[position] + 1
    return position + 1


def _gif_colours(flags):
    return 3 * (2 << (flags & 7)) if flags & 0x80 else 0


def _gif_drawn(data, start, blocks):
    """The part from ``start``, its sub-blocks from ``blocks`` closed where the file ends too early."""
    end = _gif_blocks(data, blocks)
    if end <= len(data):
        return data[start:end], end
    last = blocks
    while last + data[last] + 1 < len(data):
        last += data[last] + 1
    there = data[last + 1:]
    return b''.join((data[start:last], bytes((len(there),)) if there else b'', there, b'\0')), len(data)


def _gif(data):
    if data[:6] not in (b'GIF87a', b'GIF89a'):
        raise BrokenPictureFile('Not a GIF file.')
    position = 13 + _gif_colours(data[10])
    parts = [_slice(data, 0, position)]
    while position < len(data) and data[position] != 0x3B:
        start, kind = position, data[position]
        if kind == 0x2C:
            part, position = _gif_drawn(data, start, position + 11 + _gif_colours(data[position + 9]))
            parts.append(part)
        elif kind == 0x21:
            label = data[position + 1]
            position = _gif_blocks(data, position + 2)
            if label == 0xF9:
                parts.append(_slice(data, start, position - start))
            elif label == 0xFF and data[start + 3:start + 14] in (b'NETSCAPE2.0', b'ANIMEXTS1.0'):
                # How often an animation repeats: a block of three bytes, the first a 1.
                if data[start + 14:start + 16] == b'\x03\x01':
                    parts += (_slice(data, start, 18), b'\0')
        else:
            position += 1
    parts.append(b'\x3b')
    return PictureParts(b''.join(parts))


_WEBP_IN_FRAME = frozenset((b'ALPH', b'VP8 ', b'VP8L'))
_WEBP_KEPT = _WEBP_IN_FRAME | {b'VP8X', b'ANIM', b'ANMF', b'ICCP'}
_WEBP_HAS_EXIF_OR_XMP = 0x08 | 0x04


def _webp_chunks(data, position, end):
    while position + 8 <= end:
        kind, size = struct.unpack_from('<4sI', data, position)
        yield kind, _slice(data, position + 8, size)
        position += 8 + size + (size & 1)


def _webp_end(data):
    return min(len(data), struct.unpack_from('<I', data, 4)[0] + 8)


def _webp_frame(body):
    """A frame of an animation: where and how long it shows, then its picture."""
    return _slice(body, 0, 16) + _webp_joined(
        (kind, part) for kind, part in _webp_chunks(body, 16, len(body)) if kind in _WEBP_IN_FRAME)


def _webp_joined(chunks):
    parts = []
    for kind, body in chunks:
        parts += (kind, struct.pack('<I', len(body)), body, b'\0' * (len(body) & 1))
    return b''.join(parts)


def _webp(data):
    if data[:4] != b'RIFF' or data[8:12] != b'WEBP':
        raise BrokenPictureFile('Not a WebP file.')
    chunks, exif = [], b''
    for kind, body in _webp_chunks(data, 12, _webp_end(data)):
        if kind == b'EXIF' and not exif:
            exif = body
        if kind not in _WEBP_KEPT:
            continue
        if kind == b'VP8X':
            body = bytes((body[0] & ~_WEBP_HAS_EXIF_OR_XMP,)) + body[1:]
        elif kind == b'ICCP':
            body = without_screen_serial(body)
        elif kind == b'ANMF':
            body = _webp_frame(body)
        chunks.append((kind, body))
    kept = _webp_joined(chunks)
    return PictureParts(b'RIFF' + struct.pack('<I', len(kept) + 4) + b'WEBP' + kept, exif)


def webp_is_lossless(data):
    return any(kind == b'VP8L' for kind, _body in _webp_chunks(data, 12, _webp_end(data)))


ICO_SIGNATURE = b'\0\0\1\0'


def _icon_pixels(picture):
    if picture.startswith(_PNG_SIGNATURE):
        width, height = struct.unpack_from('>II', picture, 16)
    else:
        header = struct.unpack_from('<I', picture)[0]
        width, height = struct.unpack_from('<HH' if header == 12 else '<ii', picture, 4)
    return abs(width * height)


def _packs_rows(header, picture):
    """Is this a bitmap in run lengths? One code of it may ask for any number of empty rows."""
    return header >= 40 and struct.unpack_from('<I', picture, 16)[0] in (1, 2)


def check_bmp(data):
    """Raise `BrokenPictureFile` for a BMP in run lengths, which hardly any program still writes."""
    if _packs_rows(struct.unpack_from('<I', data, 14)[0], data[14:54]):
        raise BrokenPictureFile('A bitmap in run lengths is not read.')


def _ico(data):
    if data[:4] != ICO_SIGNATURE:
        raise BrokenPictureFile('Not an ICO file.')
    count = struct.unpack_from('<H', data, 4)[0]
    sizes = [struct.unpack_from('<I', data, 14 + 16 * index)[0] for index in range(count)]
    if 6 + 16 * count + sum(sizes) > len(data):
        raise BrokenPictureFile('The pictures of the icon overlap.')
    entries, pictures, offset = [], [], 6 + 16 * count
    for index in range(count):
        entry = _slice(data, 6 + 16 * index, 16)
        size, start = struct.unpack_from('<II', entry, 8)
        picture = _slice(data, start, size)
        if picture.startswith(_PNG_SIGNATURE):
            picture = _png(picture).drawn
        elif _packs_rows(struct.unpack_from('<I', picture)[0], picture):
            raise BrokenPictureFile('A bitmap in run lengths is not read.')
        if _icon_pixels(picture) > MAX_ICON_PIXELS:
            raise BrokenPictureFile('A picture of the icon is too large.')
        entries.append(entry[:8] + struct.pack('<II', len(picture), offset))
        pictures.append(picture)
        offset += len(picture)
    return PictureParts(b''.join((data[:6], *entries, *pictures)))


_WALKERS = {'GIF': _gif, 'ICO': _ico, 'JPEG': _jpeg, 'PNG': _png, 'WEBP': _webp}


def read_parts(data, picture_format):
    """The :class:`PictureParts` of ``data``, a file of ``picture_format``."""
    try:
        return _WALKERS[picture_format](data)
    except _ERRORS as error:
        raise BrokenPictureFile('The file ends too early.') from error


def picture_format(head):
    """The format of the file that begins with the 32 bytes ``head``, when `read_parts` knows it."""
    if head.startswith(b'\xff\xd8\xff'):
        return 'JPEG'
    if head.startswith(_PNG_SIGNATURE):
        return 'PNG'
    if head.startswith((b'GIF87a', b'GIF89a')):
        return 'GIF'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'WEBP'
    if head.startswith(ICO_SIGNATURE) and len(head) >= 22:
        # A Mac's font files begin with these four bytes too, but name no picture behind the list.
        count, start = struct.unpack_from('<4xH12xI', head)
        if 0 < count < 256 and start >= 6 + 16 * count:
            return 'ICO'
    return None


_PICTURE_SIGNATURES = (
    b'II*\0', b'MM\0*', b'II+\0', b'MM\0+',  # TIFF, and most raw files of a camera
    b'8BPS',
    b'\0\0\0\x0cjP  ', b'\xff\x4f\xff\x51',  # JPEG 2000
    b'\0\0\0\x0cJXL ',
    b'FUJIFILMCCD-RAW', b'IIU\0', b'IIRO', b'IIRS', b'MMOR', b'FOVb', b'\0MRM',  # Fujifilm, Panasonic, Olympus, Sigma, Minolta
)
# The still-picture brands of HEIF, AVIF and Canon raw files. A video has others.
_HEIF_BRANDS = frozenset((
    b'heic', b'heix', b'heim', b'heis', b'hevc', b'hevx', b'hevm', b'hevs', b'mif1', b'msf1', b'avif', b'avis', b'crx ',
))
_BMP_HEADERS = frozenset((12, 16, 40, 52, 56, 64, 108, 124))


def begins_like_a_picture(head):
    """Do the 32 bytes ``head`` begin a picture file, one that `read_parts` knows or another?"""
    if picture_format(head) or head.startswith(_PICTURE_SIGNATURES):
        return True
    if head[4:8] == b'ftyp':
        return head[8:12] in _HEIF_BRANDS
    # Two letters are also the start of a text.
    return head.startswith(b'BM') and int.from_bytes(head[14:18], 'little') in _BMP_HEADERS


# A phone's photo has some fifty.
MAX_AVIF_CELLS = 100
#: What the pictures inside an AVIF may measure together: the colours and the transparency of the largest one taken.
MAX_AVIF_PIXELS = 60_000_000
# Boxes in a row, pictures in a list, parts of a picture. A phone's photo has some hundred at the most.
_MAX_AVIF_ENTRIES = 2000
_AV1_SIZE, _AV1_FRAMES = 1, frozenset((3, 6))


def _boxes(data, position, end):
    """``(name, start, start of the contents, end)`` of each box between ``position`` and ``end``."""
    left = _MAX_AVIF_ENTRIES
    while position < end:
        left -= 1
        if left < 0:
            raise BrokenPictureFile('The AVIF has too many parts.')
        size, kind = struct.unpack_from('>I4s', data, position)
        body = position + 8
        if size == 1:
            size, body = struct.unpack_from('>Q', data, body)[0], position + 16
        elif size == 0:
            size = end - position
        if size < body - position:
            raise BrokenPictureFile('A box of the AVIF has no size.')
        yield kind, position, body, min(position + size, end)
        position += size


def _av1_size(body):
    """The most pixels a frame may have after ``body``, the sequence header of an AV1 picture."""
    bits, at = int.from_bytes(body[:128], 'big'), 8 * len(body[:128])

    def take(count):
        nonlocal at
        at -= count
        if at < 0:
            raise BrokenPictureFile('The AVIF does not say how large its picture is.')
        return bits >> at & (1 << count) - 1

    take(4)  # the profile, and whether it is a still picture
    if take(1):
        take(5)
    else:
        if take(1):
            raise BrokenPictureFile('The AVIF holds a video.')
        delay = take(1)
        for _point in range(take(5) + 1):
            take(12)
            if take(5) > 7:
                take(1)
            if delay and take(1):
                take(4)
    wide, high = take(4) + 1, take(4) + 1
    return (take(wide) + 1) * (take(high) + 1)


def _av1_pixels(data, position, end, left):
    """``(pixels, parts left)``: what a decoder draws for the AV1 picture between ``position`` and ``end``."""
    size = frames = 0
    while position < end:
        left -= 1
        if left < 0:
            raise BrokenPictureFile('The AVIF has too many parts.')
        head = data[position]
        position += 2 if head & 4 else 1
        length = end - position
        if head & 2:
            length = shift = 0
            while True:
                byte = data[position]
                length |= (byte & 127) << shift
                position, shift = position + 1, shift + 7
                if not byte & 128:
                    break
                if shift > 56:
                    raise BrokenPictureFile('A part of the AVIF has no size.')
        kind = head >> 3 & 15
        if kind == _AV1_SIZE:
            size = max(size, _av1_size(_slice(data, position, length)))
        frames += kind in _AV1_FRAMES
        position += length
    return size * max(1, frames), left


def _avif_items(data, meta, end):
    """The places of each AV1 picture that the ``meta`` box names, as lists of ``(start, end)``."""
    boxes = {}
    for kind, _start, body, stop in _boxes(data, meta + 4, end):
        if kind in boxes and kind in (b'iinf', b'iloc', b'idat'):
            raise BrokenPictureFile('The AVIF lists its pictures twice.')
        boxes[kind] = body, stop
    listed, stop = boxes[b'iinf']
    pictures = set()
    for name, _start, entry, _stop in _boxes(data, listed + (8 if data[listed] else 6), stop):
        item, _protection, what = struct.unpack_from('>IH4s' if data[entry] > 2 else '>HH4s', data, entry + 4)
        if name == b'infe' and what == b'av01':
            pictures.add(item)

    body, _stop = boxes[b'iloc']
    version, at, left = data[body], body + 6, _MAX_AVIF_ENTRIES
    offsets, lengths, bases, indexes = (half for byte in data[body + 4:body + 6] for half in (byte >> 4, byte & 15))

    def number(size):
        nonlocal at
        at += size
        return int.from_bytes(_slice(data, at - size, size), 'big')

    found = []
    for _item in range(number(4 if version > 1 else 2)):
        item, way = number(4 if version > 1 else 2), number(2) & 15 if version else 0
        number(2)
        base, extents = number(bases), []
        for _extent in range(number(2)):
            left -= 1
            if left < 0:
                raise BrokenPictureFile('The AVIF is kept in too many pieces.')
            number(indexes if version else 0)
            start, size = base + number(offsets), number(lengths)
            if way > 1:
                raise BrokenPictureFile('A picture of the AVIF is kept in another one.')
            first, last = boxes[b'idat'] if way else (0, len(data))
            extents.append((first + start, min(first + start + size, last) if size else last))
        if item in pictures:
            if sum(max(0, last - first) for first, last in extents) > len(data):
                raise BrokenPictureFile('A picture of the AVIF is longer than the file.')
            found.append(extents)
    return found


def avif_without_exif(data):
    """``data``, an AVIF, whose EXIF note no reader finds, or `BrokenPictureFile` when it holds more than it states.

    Pillow copies what each tag of the note points at, and all may point at the same
    bytes. The way up of an AVIF is not in the note. Outside the picture data ``Exif``
    is only the name of that item.

    An AVIF is put together from pictures that state a size of their own. The decoder draws
    each as large as it is, so what they measure is added up. Of a moving AVIF only the still
    picture is left, the one a viewer shows that plays none.
    """
    parts, cells, pixels, left, known = [], 0, 0, _MAX_AVIF_ENTRIES, {}
    for kind, start, body, end in _boxes(data, 0, len(data)):
        box = data[start:end]
        if kind == b'ftyp':
            box = box.replace(b'avis', b'avif')
        elif kind == b'moov':
            box = box[:4] + b'free' + box[8:]
        elif kind == b'meta' and known:
            raise BrokenPictureFile('The AVIF lists its pictures twice.')
        if kind != b'mdat':
            cells += box.count(b'av01')
            if cells > MAX_AVIF_CELLS:
                raise BrokenPictureFile('The AVIF is made of too many pictures.')
            box = box.replace(b'Exif', b'none')
        if kind == b'meta':
            for extents in _avif_items(data, body, end):
                key = tuple(extents)
                if key not in known:
                    whole = extents[0] if len(extents) == 1 else None
                    held = data if whole else b''.join(data[first:last] for first, last in extents)
                    known[key], left = _av1_pixels(held, *(whole or (0, len(held))), left)
                pixels += known[key]
                if pixels > MAX_AVIF_PIXELS:
                    raise BrokenPictureFile('The pictures inside the AVIF are too large.')
        parts.append(box)
    return b''.join(parts)


_TIFF_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}
_TIFF_GROUPS = frozenset((0x8769, 0x8825, 0xA005))  # EXIF, GPS and interoperability
_TIFF_PIECES = frozenset((273, 324))  # where each strip and each tile starts
_TIFF_SIDES = (256, 257, 322, 323)  # the picture's width and height, a tile's width and height
_TIFF_NUMBERS = {1: 'B', 3: 'H', 4: 'I', 6: 'b', 8: 'h', 9: 'i', 16: 'Q', 17: 'q'}
_TIFF_PIECE_BYTES = frozenset((279, 325))  # how many bytes each strip and each tile has
_TIFF_BYTES = frozenset((1, 2, 6, 7))
_TIFF_MOST = {5: 1000, 10: 1000}  # fractions, which Pillow turns into objects one by one
MAX_TIFF_PIECES = 100_000
MAX_TIFF_FILE_PIECES = 500_000  # of all pages together
MAX_TIFF_TILE_PIXELS = 50_000_000


def check_tiff(data):
    """Raise `BrokenPictureFile` when a TIFF makes far more work than its size and its picture say.

    Its tags may all point at the same bytes, and Pillow makes a copy for each. So may
    its strips and tiles, and every tile is unpacked whole, however little of it is used.
    """
    if data[:4] == b'MM\0+':
        raise BrokenPictureFile('Pillow takes this TIFF for another kind.')
    order, large = '<' if data[:2] == b'II' else '>', data[2] == 43
    count_as, entry_as, pointer_as = ('Q', 'HHQQ', 'Q') if large else ('H', 'HHII', 'I')
    count_size, entry_size = struct.calcsize(f'={count_as}'), struct.calcsize(f'={entry_as}')
    left, seen = 4 * len(data) + 1024 * 1024, set()
    drawn, pieces = 2 * len(data) + 1024 * 1024, 0
    waiting = [struct.unpack_from(order + pointer_as, data, 8 if large else 4)[0]]
    while waiting:
        at = waiting.pop()
        if at in seen or not 0 < at <= len(data) - count_size:
            continue
        seen.add(at)
        start = at + count_size
        count = min(struct.unpack_from(order + count_as, data, at)[0], (len(data) - start) // entry_size)
        end = start + count * entry_size
        left -= count * entry_size
        if left < 0:
            raise BrokenPictureFile('The tags of the TIFF share their data.')
        sides = {}
        for tag, kind, number, value in struct.iter_unpack(order + entry_as, data[start:end]):
            left -= _TIFF_SIZES.get(kind, 0) * number
            if left < 0:
                raise BrokenPictureFile('The tags of the TIFF share their data.')
            if tag in _TIFF_GROUPS:
                waiting.append(value)
            elif tag in _TIFF_PIECES:
                pieces += number
                if number > MAX_TIFF_PIECES or pieces > MAX_TIFF_FILE_PIECES:
                    raise BrokenPictureFile('The TIFF has too many strips or tiles.')
            elif kind not in _TIFF_BYTES and number > _TIFF_MOST.get(kind, MAX_TIFF_PIECES):
                raise BrokenPictureFile('A tag of the TIFF has too many numbers.')
            elif tag in _TIFF_PIECE_BYTES:
                # Strips of all pages may name the same bytes, which are unpacked again for each.
                numbers = f'{order}{number}{_TIFF_NUMBERS[kind]}'
                inline = struct.calcsize(numbers) <= struct.calcsize(f'={pointer_as}')
                sizes = struct.unpack_from(
                    numbers, struct.pack(order + pointer_as, value) if inline else data, 0 if inline else value)
                drawn -= sum(sizes)
                if drawn < 0 or min(sizes, default=0) < 0:
                    raise BrokenPictureFile('The strips or tiles of the TIFF share their data.')
            elif tag in _TIFF_SIDES:
                if tag in sides:  # Pillow and its library may each read another one
                    raise BrokenPictureFile('The TIFF gives a side twice.')
                sides[tag] = struct.unpack_from(order + _TIFF_NUMBERS[kind], struct.pack(order + pointer_as, value))[0]
        width, height, across, down = (sides.get(tag, 0) for tag in _TIFF_SIDES)
        if across > 0 and down > 0:
            unpacked = -(-width // across) * across * -(-height // down) * down
            if unpacked > max(MAX_TIFF_TILE_PIXELS, 2 * width * height):
                raise BrokenPictureFile('The tiles of the TIFF are far larger than its picture.')
        if end + struct.calcsize(f'={pointer_as}') <= len(data):
            waiting.append(struct.unpack_from(order + pointer_as, data, end)[0])
