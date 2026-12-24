"""A picture asks for no more work than it is worth: what Pillow is given, and what is refused before it opens."""
import io
import random
import struct
import subprocess
import sys
import warnings
import zlib
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image, ImageCms, ImageOps, features

from dlux.assets import validate_asset_upload
from dlux.files import to_pdf_bytes
from dlux.forms.users import ProfilePictureField
from dlux.utils.images import PictureError, redraw_picture

try:
    import pypdf
except ImportError:
    pypdf = None

ORIENTATION, MAKE, GPS_IFD = 0x0112, 0x010F, 0x8825
HIDDEN = b'HIDDEN-PLACE'


class Reached(BaseException):
    """Raised by what a test says must not be reached; nothing catches it."""


XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/">HIDDEN-PLACE</x:xmpmeta>'
PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()


def _exif(orientation=None):
    exif = Image.Exif()
    if orientation:
        exif[ORIENTATION] = orientation
    exif[MAKE] = HIDDEN.decode()
    exif.get_ifd(GPS_IFD).update({1: 'N', 2: (32.0, 53.0, 0.0)})
    return exif


def _image(size=(80, 60), mode='RGB', color=(200, 30, 30)):
    """Red, with a green top left quarter; see-through at the bottom right in an alpha mode."""
    image = Image.new('RGBA', size, (*color, 255))
    image.paste((0, 160, 0, 255), (0, 0, size[0] // 2, size[1] // 2))
    image.paste((0, 0, 0, 0), (size[0] * 3 // 4, size[1] * 3 // 4, *size))
    return image if mode == 'RGBA' else image.convert(mode)


def _saved(image, fmt, **options):
    buffer = io.BytesIO()
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def _phone_picture():
    """A JPEG with a second picture behind it, as a phone adds for HDR or depth."""
    main, extra = (Image.open(io.BytesIO(_saved(_image(size), 'JPEG', exif=_exif()))) for size in ((80, 60), (40, 30)))
    return _saved(main, 'MPO', save_all=True, append_images=[extra], exif=_exif())


def _png_chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))


def _many_scans(count, mode='RGB'):
    """A small progressive JPEG whose last scan is drawn ``count`` times more."""
    data = _saved(_image((64, 48), mode), 'JPEG', progressive=True)
    at = data.rindex(b'\xff\xda')
    return data[:-2] + data[at:-2] * count + data[-2:]


def _is_green(pixel):
    return pixel[1] > 110 and pixel[0] < 90


def _upload(data, name='picture.jpg'):
    return SimpleUploadedFile(name, data, content_type='application/octet-stream')


def _photo(data):
    return Image.open(redraw_picture(_upload(data), 80))


def _with_notes(jpeg, count):
    return jpeg[:2] + b'\xff\xe1\0\x08Exif\0\0' * count + jpeg[2:]


#: Every place that opens an upload, and what it answers to one it refuses.
ENTRIES = {
    'profile picture': (lambda data: redraw_picture(_upload(data), 80), PictureError),
    'profile form': (lambda data: ProfilePictureField().clean(_upload(data)), ValidationError),
    'logo': (lambda data: validate_asset_upload(_upload(data), 'image'), ValidationError),
}
if pypdf:
    ENTRIES['PDF page'] = (lambda data: to_pdf_bytes(data, 'picture.jpg'), ValueError)


class PictureReaderTests(SimpleTestCase):
    def test_every_entry_refuses_the_same_files_before_pillow_opens_them(self):
        jpeg = _saved(_image(), 'JPEG')
        at = jpeg.index(b'\xff\xc0')
        cases = {
            'many passes': _many_scans(60), 'many parts': _with_notes(jpeg, 6000),
            'many parts behind stray bytes': jpeg[:2] + b'\xff\0' + _with_notes(jpeg, 6000)[2:],
            'no end of a part': jpeg[:at + 3],
            'a profile that unpacks without end': (
                lambda png: png[:33] + _png_chunk(b'iCCP', b'name\0\0' + zlib.compress(bytes(3 * 1024 * 1024))) + png[33:]
            )(_saved(_image(), 'PNG')),
        }
        for entry, (attempt, refusal) in ENTRIES.items():
            for label, data in cases.items():
                with self.subTest(entry=entry, file=label), patch('PIL.Image.open', side_effect=Reached), self.assertRaises(refusal):
                    attempt(data)
            with self.subTest(entry=entry):
                self.assertTrue(attempt(_many_scans(30)))
                self.assertTrue(attempt(_with_notes(jpeg, 300)))

    def test_pillow_never_sees_what_does_not_draw(self):
        opened, real = [], Image.open

        def spy(file, *args, **kwargs):
            opened.append(file.getvalue())
            return real(file, *args, **kwargs)

        data = _saved(_image(), 'JPEG', exif=_exif(), comment=HIDDEN, xmp=XMP)
        for entry, (attempt, _refusal) in ENTRIES.items():
            with self.subTest(entry), patch('PIL.Image.open', side_effect=spy):
                opened.clear()
                attempt(data)
                self.assertTrue(opened)
                self.assertFalse([seen for seen in opened if HIDDEN in seen])

    def test_an_icon_too_large_for_one_is_refused_unopened(self):
        def icon(side):
            picture = _saved(Image.new('1', (side, side)), 'PNG')
            return b'\0\0\1\0\1\0' + struct.pack('<BBBBHHII', 0, 0, 0, 0, 1, 32, len(picture), 22) + picture

        for entry in ('profile picture', 'profile form', 'logo'):
            attempt, refusal = ENTRIES[entry]
            with self.subTest(entry):
                self.assertTrue(attempt(icon(64)))
                with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(refusal):
                    attempt(icon(5000))

    def test_a_picture_looks_the_same_as_before(self):
        def before(data):
            image = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
            image = image.convert('RGBA' if image.has_transparency_data else 'RGB')
            image.thumbnail((80, 80), Image.Resampling.LANCZOS)
            image.info, output = {}, io.BytesIO()
            image.save(output, 'WEBP', quality=80, exif=b'')
            return Image.open(output).convert('RGBA').tobytes()

        cases = {f'{fmt} {turn} {mode}': _saved(_image(mode=mode), fmt, exif=_exif(turn))
                 for fmt, mode in (('JPEG', 'RGB'), ('JPEG', 'L'), ('JPEG', 'CMYK'), ('PNG', 'RGBA'), ('PNG', 'P'), ('WEBP', 'RGB'), ('TIFF', 'RGB'))
                 for turn in range(1, 9)}
        cases |= {'phone': _phone_picture(), 'GIF': _saved(_image(mode='P'), 'GIF'), 'BMP': _saved(_image(), 'BMP'),
                  'ICO': _saved(_image((64, 64), 'RGBA'), 'ICO'), 'profile': _saved(_image(), 'PNG', icc_profile=PROFILE)}
        for label, data in cases.items():
            with self.subTest(label):
                self.assertEqual(_photo(data).convert('RGBA').tobytes(), before(data))

    def test_a_jpeg_that_cannot_be_decoded_small_counts_whole(self):
        plain, progressive = (_saved(_image((640, 480)), 'JPEG', progressive=value) for value in (False, True))
        with patch.dict('dlux.utils.images.MAX_PIXELS', JPEG=100_000):
            self.assertEqual(_photo(plain).size, (80, 60))
            with self.assertRaises(PictureError):
                _photo(progressive)

    @skipUnless(pypdf, 'pypdf is not installed')
    def test_a_page_keeps_the_way_up_and_the_print_size(self):
        def page(data):
            found = pypdf.PdfReader(io.BytesIO(to_pdf_bytes(data, 'picture.jpg'))).pages[0]
            return found, found['/Resources']['/XObject']['/Im0'].get_object()

        exif = _exif(6)
        exif[0x011A], exif[0x0128] = 200.0, 2
        turned = _saved(_image((400, 200)), 'JPEG', exif=exif)
        found, stored = page(turned)
        self.assertEqual((found.rotation, float(found.mediabox.width), stored._data), (90, 144, turned))
        for turn in (2, 4, 5, 7):
            mirrored = _saved(_image((400, 200)), 'JPEG', exif=_exif(turn))
            found, stored = page(mirrored)
            self.assertEqual((found.rotation, stored['/Filter']), (0, '/FlateDecode'))
            self.assertEqual(stored.get_data(), ImageOps.exif_transpose(Image.open(io.BytesIO(mirrored))).tobytes())

    def test_a_damaged_file_is_refused_or_read_but_never_an_error(self):
        chance = random.Random(20)
        pictures = [_saved(_image(), 'JPEG', exif=_exif(6)), _phone_picture(), _saved(_image(), 'PNG'), _saved(_image(mode='RGBA'), 'WEBP'),
                    _saved(_image(mode='P'), 'GIF'), _saved(_image((64, 64), 'RGBA'), 'ICO'), _saved(_image(), 'TIFF'), _saved(_image(), 'BMP')]
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            for index in range(480):
                data = bytearray(pictures[index % len(pictures)])
                if index % 3:
                    for _change in range(chance.randint(1, 5)):
                        data[chance.randrange(min(len(data), 900))] = chance.randrange(256)
                else:
                    del data[chance.randrange(len(data)):]
                for attempt, refusal in ENTRIES.values():
                    try:
                        attempt(bytes(data))
                    except (refusal, ValidationError):
                        pass

    def test_tags_of_a_tiff_that_share_their_data_are_refused(self):
        def tiff(tags, size):
            entries = [(256, 3, 1, 16), (257, 3, 1, 16), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (277, 3, 1, 1),
                       (278, 3, 1, 16), (279, 4, 1, 256)]
            at = 8 + 2 + 12 * (len(entries) + 1 + tags) + 4
            entries += [(273, 4, 1, at)] + [(40000 + number, 7, size, at) for number in range(tags)]
            return (b'II*\0' + struct.pack('<IH', 8, len(entries)) + b''.join(struct.pack('<HHII', *entry) for entry in sorted(entries))
                    + bytes(4 + max(size, 256)))

        self.assertEqual(Image.open(redraw_picture(_upload(tiff(3, 100_000)), 20)).size, (16, 16))
        self.assertEqual(Image.open(redraw_picture(_upload(_saved(_image(), 'TIFF', exif=_exif(6))), 80)).size, (60, 80))
        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
            redraw_picture(_upload(tiff(100, 100_000)), 20)
        # Also when it hides in the directory the camera's note is in, and that names itself again.
        shared = bytearray(tiff(100, 100_000))
        looped = b'II*\0' + struct.pack('<IH', 8, 1) + struct.pack('<HHII', 0x8769, 4, 1, 26) + bytes(4)
        inner = bytes(shared[8:])
        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
            redraw_picture(_upload(looped + inner), 20)
        for looped in (struct.pack('<IHHHIII', 8, 1, 0x8769, 4, 1, 8, 8), struct.pack('<IHI', 8, 0, 8)):
            with self.assertRaises(PictureError):
                redraw_picture(_upload(b'II*\0' + looped + bytes(20)), 20)

    def test_a_tiff_in_pieces_that_make_far_more_work_than_its_picture_is_refused(self):
        def tiff(entries, *, order='<', large=False, data=b''):
            """``entries`` are ``(tag, kind, number, value)``; ``value`` is None for where ``data`` starts."""
            count_as, entry_as, pointer_as = ('Q', 'HHQ', 'Q') if large else ('H', 'HHI', 'I')
            first = 16 if large else 8
            known = [(258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (277, 3, 1, 1), *entries]
            size = struct.calcsize('=' + pointer_as)
            at = first + struct.calcsize('=' + count_as) + (struct.calcsize('=' + entry_as) + size) * len(known) + size
            block = b''
            for tag, kind, number, value in sorted(known, key=lambda entry: entry[0]):
                short = kind == 3 and number == 1
                place = struct.pack(order + ('H' if short else pointer_as), at if value is None else value)
                block += struct.pack(order + entry_as, tag, kind, number) + place.ljust(size, b'\0')
            start = struct.pack(order + 'HHHQ', 43, 8, 0, first) if large else struct.pack(order + 'HI', 42, first)
            return ((b'II' if order == '<' else b'MM') + start + struct.pack(order + count_as, len(known)) + block + bytes(size) + data)

        def tiled(size, tile, pieces=1, extra=(), kind=4, **options):
            return tiff([(256, 3, 1, size[0]), (257, 3, 1, size[1]), (322, kind, 1, tile[0]), (323, 3, 1, tile[1]),
                         (324, 4, pieces, None), (325, 4, pieces, tile[0] * tile[1]), *extra], **options)

        for order in '<>':
            for large in (False, True):
                if large and order == '>':
                    continue  # refused before, Pillow takes it for another kind
                how = {'order': order, 'large': large}
                with self.subTest(**how):
                    whole = tiled((64, 64), (256, 256), kind=3, data=b'\x80' * 65_536, **how)
                    self.assertEqual(Image.open(redraw_picture(_upload(whole), 20)).size, (20, 20))
                    for refused in (
                        tiled((16, 1600), (1_048_576, 16), 100, **how), tiled((64, 64), (20_000, 20_000), **how),
                        tiled((64, 64), (1_048_576, 256), extra=[(322, 4, 1, 256)], data=bytes(65_536), **how), tiled((64, 64), (256, 256), kind=5, **how),
                        tiff([(256, 3, 1, 1), (257, 4, 1, 100_001), (278, 3, 1, 1), (273, 3, 100_001, None), (279, 3, 100_001, None)],
                             data=bytes(200_002), **how),
                    ):
                        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
                            redraw_picture(_upload(refused), 20)

    @skipUnless(features.check('jpg_2000'), 'Pillow was built without JPEG 2000')
    def test_a_jpeg_2000_has_a_limit_of_its_own(self):
        picture = _saved(_image(), 'JPEG2000')
        self.assertEqual(Image.open(redraw_picture(_upload(picture), 20)).size, (20, 15))
        at = picture.index(b'ihdr') + 4
        with self.assertRaises(PictureError):
            redraw_picture(_upload(picture[:at] + struct.pack('>II', 4000, 4000) + picture[at + 8:]), 20)

    @skipUnless(features.check('avif'), 'Pillow was built without AVIF')
    def test_a_profile_photo_in_avif_is_turned(self):
        photo = Image.open(redraw_picture(_upload(_saved(_image((80, 60)), 'AVIF', exif=_exif(6))), 80))
        self.assertEqual(photo.size, (60, 80))
        self.assertTrue(_is_green(photo.convert('RGB').getpixel((55, 5))))
        damaged = _saved(_image(), 'AVIF')
        at = damaged.index(b'mdat') + 4
        with self.assertRaises(PictureError):
            redraw_picture(_upload(damaged[:at] + bytes(len(damaged) - at)), 80)

    def test_a_format_is_known_before_anything_else_was_opened(self):
        # Pillow learns about TIFF only when it is asked for a format it does not know yet.
        code = ("import io, sys; from django.conf import settings; settings.configure()\n"
                "from django.core.files.uploadedfile import SimpleUploadedFile\n"
                "from dlux.utils.images import redraw_picture\n"
                "print(redraw_picture(SimpleUploadedFile('scan.tif', sys.stdin.buffer.read()), 20).name)")
        found = subprocess.run([sys.executable, '-c', code], input=_saved(_image(), 'TIFF'), capture_output=True,
                               cwd=Path(__file__).resolve().parents[2], timeout=60)
        self.assertEqual(found.stdout.strip(), b'scan.webp', found.stderr.decode())
