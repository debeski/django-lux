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
from dlux.utils.images import PictureError, open_picture, redraw_picture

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

    def test_a_bitmap_in_run_lengths_is_refused_unopened(self):
        def header(compression, height=16, *, side=16):
            return struct.pack('<IiiHHIIiiII', 40, side, height, 1, 8, compression, 0, 0, 0, 0, 0) + bytes(1024)

        def bmp(compression):
            return b'BM' + struct.pack('<IHHI', 0, 0, 0, 14 + 40 + 1024) + header(compression) + bytes(16 * 16)

        def icon(compression):
            picture = header(compression, 32) + bytes(16 * 16 + 16 * 4)
            return b'\0\0\1\0\1\0' + struct.pack('<BBBBHHII', 16, 16, 0, 0, 1, 8, len(picture), 22) + picture

        for label, make in (('BMP', bmp), ('ICO', icon)):
            for entry in ('profile picture', 'profile form', 'logo'):
                attempt, refusal = ENTRIES[entry]
                with self.subTest(label, entry=entry):
                    self.assertTrue(attempt(make(0)))
                    for compression in (1, 2):
                        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(refusal):
                            attempt(make(compression))

    @skipUnless(features.check('avif'), 'Pillow was built without AVIF')
    def test_the_note_of_an_avif_is_never_read(self):
        photo = _saved(_image(), 'AVIF', exif=_exif(6))
        self.assertIn(HIDDEN, photo)
        real, notes = Image.Exif.load, []

        def spy(exif, data):
            notes.append(data)
            return real(exif, data)

        for entry in ('profile picture', 'profile form', 'logo'):
            with self.subTest(entry), patch.object(Image.Exif, 'load', spy):
                self.assertTrue(ENTRIES[entry][0](photo))
        self.assertFalse([note for note in notes if note and HIDDEN in note])
        second = struct.unpack_from('>I', photo)[0]
        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
            _photo(photo[:second] + struct.pack('>I', 4) + photo[second + 4:])

    def _tiff(self, pages=1, *, extra=()):
        """Grey pages of 16 by 16."""
        data, block = b'', 256
        entries = 9 + len(extra)
        size = 2 + 12 * entries + 4
        tables = 8 + pages * size
        for page in range(pages):
            at = tables + page * block
            known = [(256, 3, 1, 16), (257, 3, 1, 16), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, 1, at),
                     (277, 3, 1, 1), (278, 3, 1, 16), (279, 4, 1, block), *extra]
            following = 8 + (page + 1) * size if page + 1 < pages else 0
            data += struct.pack('<H', entries) + b''.join(struct.pack('<HHII', *entry) for entry in sorted(known)) + struct.pack('<I', following)
        return b'II*\0' + struct.pack('<I', 8) + data + bytes(block * pages)

    def test_strips_that_share_their_data_are_refused_unopened(self):
        self.assertEqual(_photo(self._tiff(3)).size, (16, 16))
        page = self._tiff()
        at = page.index(struct.pack('<HHI', 279, 4, 1)) + 8
        negative = page[:at - 8] + struct.pack('<HHIi', 279, 9, 1, -5_000_000) + page[at + 4:]
        for data in (page[:at] + struct.pack('<I', 5_000_000) + page[at + 4:], negative):
            with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
                _photo(data)

    def test_the_strips_of_all_pages_count_together(self):
        with patch('dlux.utils.image_parts.MAX_TIFF_FILE_PIECES', 3):
            self.assertEqual(_photo(self._tiff(3)).size, (16, 16))
            with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
                _photo(self._tiff(4))

    @skipUnless(features.check('avif'), 'Pillow was built without AVIF')
    def test_an_avif_of_very_many_pictures_is_refused_unopened(self):
        photo = _saved(_image(), 'AVIF')
        self.assertTrue(_photo(photo))
        cells = struct.pack('>I4s', 8 + 4 * 101, b'free') + b'av01' * 101
        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
            _photo(photo + cells)

    @skipUnless(features.check('avif'), 'Pillow was built without AVIF')
    def test_an_avif_counts_as_large_as_the_pictures_in_it(self):
        whole, clear = _saved(_image(), 'AVIF'), _saved(_image(mode='RGBA'), 'AVIF')
        size = struct.pack('>II', 80, 60)
        self.assertIn(size, whole)
        smaller = whole.replace(size, struct.pack('>II', 8, 6))
        for data, pixels in ((whole, 4800), (smaller, 4800), (clear, 9600)):
            with self.subTest(pixels=pixels), patch('dlux.utils.image_parts.MAX_AVIF_PIXELS', pixels - 1):
                with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
                    _photo(data)
            with patch('dlux.utils.image_parts.MAX_AVIF_PIXELS', pixels):
                self.assertTrue(open_picture(data))

    @skipUnless(features.check('avif'), 'Pillow was built without AVIF')
    def test_a_moving_avif_gives_its_still_picture(self):
        red, blue = Image.new('RGB', (80, 60), (200, 30, 30)), Image.new('RGB', (80, 60), (30, 30, 200))
        moving = _saved(red, 'AVIF', save_all=True, append_images=[blue, blue])
        self.assertEqual(Image.open(io.BytesIO(moving)).n_frames, 3)
        image, parts = open_picture(moving)
        self.assertEqual(getattr(image, 'n_frames', 1), 1)
        self.assertIn(b'moov', moving)
        self.assertNotIn(b'moov', parts.drawn)
        self.assertGreater(_photo(moving).convert('RGB').getpixel((40, 30))[0], 150)

    @skipUnless(features.check('avif'), 'Pillow was built without AVIF')
    def test_an_avif_that_lists_its_pictures_oddly_is_refused_unopened(self):
        photo = _saved(_image(), 'AVIF')
        start = photo.index(b'meta') - 4
        meta = photo[start:start + struct.unpack_from('>I', photo, start)[0]]
        places = meta.index(b'iloc') + 4
        # One entry with 65,535 pieces, for which the list needs no byte.
        endless = meta[:places + 4] + struct.pack('>HHHHH', 0, 1, 1, 0, 65_535) + meta[places + 14:]
        for reason, data in {
            'lists its pictures twice': photo + meta,
            'iloc': photo.replace(b'iloc', b'free'),
            'too many pieces': photo.replace(meta, endless),
            'too many parts': photo + struct.pack('>I4s', 8, b'free') * 2001,
        }.items():
            with self.subTest(reason), patch('PIL.Image.open', side_effect=Reached):
                with self.assertRaisesMessage(PictureError, reason):
                    _photo(data)

    def test_a_png_of_very_many_parts_is_refused_unopened(self):
        photo = _saved(_image(), 'PNG')
        at = photo.index(b'IDAT') - 4
        for name, (entry, refusal) in ENTRIES.items():
            for number, refused in ((10, False), (200, True)):
                data = photo[:at] + _png_chunk(b'IDAT', b'') * number + photo[at:]
                with self.subTest(name, number=number), patch('dlux.utils.image_parts.MAX_PNG_CHUNKS', 100):
                    if refused:
                        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(refusal):
                            entry(data)
                    else:
                        self.assertTrue(entry(data))

    def test_a_tag_of_very_many_fractions_is_refused_unopened(self):
        for number, refused in ((10, False), (1001, True)):
            data = self._tiff(extra=[(282, 5, number, 8)]) + bytes(8 * 1001)
            with self.subTest(number):
                if refused:
                    with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
                        _photo(data)
                else:
                    self.assertEqual(_photo(data).size, (16, 16))

    @skipUnless(pypdf, 'pypdf is not installed')
    def test_the_pages_of_one_file_have_a_limit(self):
        def pages(data):
            return len(pypdf.PdfReader(io.BytesIO(to_pdf_bytes(data, 'scan.tif'))).pages)

        self.assertEqual(pages(self._tiff(5)), 5)
        limits = (('MAX_PAGES', 4), ('MAX_UNPACKED_BYTES', 4 * 256), ('MAX_IMAGE_PIXELS', 255),
                  ('MAX_PDF_BYTES', 10), ('MAX_PDF_SECONDS', -1))
        for limit, value in limits:
            with self.subTest(limit), patch(f'dlux.files.types.{limit}', value), self.assertRaises(ValueError):
                pages(self._tiff(5))

    @skipUnless(pypdf, 'pypdf is not installed')
    def test_a_page_that_has_to_be_redrawn_has_a_lower_limit(self):
        with patch('dlux.files.types.MAX_REDRAWN_PIXELS', 1000):
            for mode, orientation in (('RGB', None), ('L', None)):
                self.assertTrue(to_pdf_bytes(_saved(_image(mode=mode), 'PNG', exif=_exif(orientation)), 'a.png'))
            for data in (_saved(_image(), 'PNG', exif=_exif(6)), _saved(_image(), 'TIFF', tiffinfo={274: 6})):
                with self.assertRaises(ValueError):
                    to_pdf_bytes(data, 'a.png')

    @skipUnless(pypdf, 'pypdf is not installed')
    def test_a_page_made_in_bands_has_every_pixel(self):
        for mode in ('1', 'L', 'P', 'RGB', 'RGBA', 'LA', 'CMYK', 'I;16'):
            noise = image = Image.effect_noise((1003, 2501), 90)
            image = image.point(lambda value: value * 200, 'I').convert('I;16') if mode == 'I;16' else image.convert(mode)
            if mode in ('RGBA', 'LA'):
                image.putalpha(Image.linear_gradient('L').resize(image.size))
            if mode in ('1', 'L', 'RGB', 'CMYK'):
                expected = image
            elif mode in ('RGBA', 'LA'):
                expected = Image.new('RGB', image.size, 'white')
                expected.paste(image.convert('RGBA'), mask=image.getchannel('A'))
            elif mode == 'I;16':
                expected = noise.point(lambda value: value * 200 // 257)
            else:
                expected = image.convert('RGB')
            stored = pypdf.PdfReader(io.BytesIO(to_pdf_bytes(_saved(image, 'TIFF'), 'scan.tif'))).pages[0]
            stored = stored['/Resources']['/XObject']['/Im0'].get_object()
            with self.subTest(mode):
                self.assertTrue(stored.get_data() == expected.tobytes())

    def test_a_png_whose_end_mark_is_cut_off_is_read(self):
        whole = _saved(_image(), 'PNG')
        for missing in range(1, 13):
            for entry, (attempt, _refusal) in ENTRIES.items():
                with self.subTest(entry, missing=missing):
                    self.assertTrue(attempt(whole[:-missing]))
        with self.assertRaises(PictureError):
            _photo(whole[:-40])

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
        exif[0x011A], exif[0x0128], exif[0x010F] = 200.0, 2, 'Some camera'
        turned = _saved(_image((400, 200)), 'JPEG', exif=exif)
        found, stored = page(turned)
        self.assertEqual((found.rotation, float(found.mediabox.width)), (90, 144))
        self.assertEqual(stored._data, open_picture(turned)[1].drawn)
        self.assertEqual((b'Some camera' in turned, b'Some camera' in stored._data), (True, False))
        self.assertTrue(stored._data[-2000:] == turned[-2000:])
        exif[0x011A] = 0.0
        found, _stored = page(_saved(_image((300, 150)), 'JPEG', exif=exif))
        self.assertEqual(float(found.mediabox.width), 144)  # 150 dots per inch, as for any image that gives no usable number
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
