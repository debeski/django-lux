"""Uploaded pictures: upright, capped in size, and without what a phone or an editor hides in them."""
import io
import random
import struct
import subprocess
import sys
import tempfile
import warnings
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, default_storage, storages
from django.core.files.uploadedfile import SimpleUploadedFile, TemporaryUploadedFile
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils.functional import lazy
from PIL import Image, ImageCms, ImageOps, ImageSequence, PngImagePlugin, TiffImagePlugin, features

from dlux.assets import adopt_stored_asset, clean_asset_upload, create_managed_asset, validate_asset_upload
from dlux.files.forms import apply_document_file_fields
from dlux.files.media import media_decision
from dlux.forms import PictureField, apply_picture_field
from dlux.forms.assets import AssetPickerField, ManagedImageUploadForm
from dlux.models import ManagedAsset, original_picture_upload_to
from dlux.tests.document_files_app.models import Portrait
from dlux.translations import get_strings
from dlux.utils.crud import _build_generic_table_class
from dlux.utils.discovery import resolve_form_class_for_model
from dlux.utils.image_fields import CheckedImageField
from dlux.utils.image_parts import BrokenPictureFile, read_parts
from dlux.utils.images import (
    CleanPicture, PictureError, PictureTooLargeError, clean_picture, is_picture, redraw_picture,
)
from dlux.widgets import DluxFileInput

ORIENTATION, MAKE, GPS_IFD = 0x0112, 0x010F, 0x8825
HIDDEN = b'HIDDEN-PLACE'


class Reached(BaseException):
    """Raised by what a test says must not be reached; nothing catches it."""


XMP = b'<x:xmpmeta xmlns:x="adobe:ns:meta/">HIDDEN-PLACE</x:xmpmeta>'
PROFILE = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
SUFFIX = {'JPEG': 'jpg', 'MPO': 'jpg', 'PNG': 'png', 'GIF': 'gif', 'WEBP': 'webp', 'ICO': 'ico'}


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


def _still(fmt, size=(80, 60), mode='RGB', *, orientation=None, **options):
    """A picture with a place in every spot its format has for one."""
    if fmt == 'PNG':
        notes = PngImagePlugin.PngInfo()
        notes.add_text('Comment', HIDDEN.decode())
        notes.add_itxt('XML:com.adobe.xmp', HIDDEN.decode())
        options.setdefault('pnginfo', notes)
    elif fmt == 'JPEG':
        options = {'xmp': XMP, 'comment': HIDDEN, **options}
    elif fmt == 'WEBP':
        options = {'xmp': XMP, **options}
    elif fmt == 'GIF':
        return _saved(_image(size, mode), fmt, comment=HIDDEN, **options)
    return _saved(_image(size, mode), fmt, exif=_exif(orientation), **options)


def _animated(fmt):
    frames = [_image((40, 30), 'P', (60 * index, 30, 90)) for index in range(4)]
    options = {'comment': HIDDEN} if fmt == 'GIF' else {'exif': _exif()}
    return _saved(frames[0], fmt, save_all=True, append_images=frames[1:], duration=[70, 80, 90, 100], loop=3, **options)


def _icon():
    return _saved(_image((64, 64), 'RGBA'), 'ICO', sizes=[(16, 16), (32, 32), (64, 64)])


def _phone_picture():
    """A JPEG with a second picture behind it, as a phone adds for HDR or depth."""
    main, extra = (Image.open(io.BytesIO(_still('JPEG', size))) for size in ((80, 60), (40, 30)))
    return _saved(main, 'MPO', save_all=True, append_images=[extra], exif=_exif())


def _upload(data, name='picture.jpg'):
    return SimpleUploadedFile(name, data, content_type='application/octet-stream')


def _cleaned(data, edge=0, name='picture.jpg'):
    result = clean_picture(_upload(data, name), edge)
    raw = result.read()
    image = Image.open(io.BytesIO(raw))
    image.load()
    return image, raw, result


def _frames(data):
    with Image.open(io.BytesIO(data)) as image:
        return [(frame.convert('RGBA').tobytes(), frame.info.get('duration')) for frame in ImageSequence.Iterator(image)]


def _with_segments(jpeg, *segments):
    """``jpeg`` with ``(marker, body)`` segments right after its start."""
    return jpeg[:2] + b''.join(
        bytes((0xFF, marker)) + struct.pack('>H', len(body) + 2) + body for marker, body in segments) + jpeg[2:]


def _png_chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))


def _many_scans(count, mode='RGB'):
    """A small progressive JPEG whose last scan is drawn ``count`` times more."""
    data = _saved(_image((64, 48), mode), 'JPEG', progressive=True)
    at = data.rindex(b'\xff\xda')
    return data[:-2] + data[at:-2] * count + data[-2:]


def _screen_profile(*, at=None, tag=b'mmod'):
    """A colour profile with a screen's serial number in ``tag``, which ``at`` puts that far into it."""
    profile = bytearray(PROFILE)
    entry = profile.index(b'cprt')
    profile[entry:entry + 4] = tag
    start, size = struct.unpack_from('>II', profile, entry + 4)
    if at:
        profile += bytes(at - len(profile)) + tag + bytes(size - 4 + 200)
        struct.pack_into('>I', profile, entry + 4, at)
        struct.pack_into('>I', profile, 0, len(profile))
        start = at
    profile[start + 8:start + 8 + len(HIDDEN)] = HIDDEN
    return bytes(profile)


def _is_green(pixel):
    return pixel[1] > 110 and pixel[0] < 90


class CleanPictureTests(SimpleTestCase):
    def assertNothingHidden(self, image, raw):
        self.assertNotIn(HIDDEN, raw)
        self.assertEqual(dict(image.getexif()), {})
        self.assertFalse({'xmp', 'exif', 'comment', 'XML:com.adobe.xmp', 'Comment'} & set(image.info))

    def test_an_upright_picture_keeps_its_exact_pixels(self):
        cases = {
            'JPEG': _still('JPEG', icc_profile=PROFILE),
            'progressive JPEG': _still('JPEG', progressive=True, restart_marker_rows=1),
            'grey JPEG': _still('JPEG', mode='L'),
            'PNG': _still('PNG', mode='RGBA', icc_profile=PROFILE),
            'palette PNG': _still('PNG', mode='P'),
            'GIF': _still('GIF', mode='P'),
            'WEBP': _still('WEBP', mode='RGBA', icc_profile=PROFILE),
            'lossless WEBP': _still('WEBP', mode='RGBA', lossless=True),
        }
        for label, data in cases.items():
            with self.subTest(label):
                self.assertIn(HIDDEN, data)
                image, raw, _result = _cleaned(data, 100)
                self.assertNothingHidden(image, raw)
                self.assertEqual(_frames(raw), _frames(data))
                before = Image.open(io.BytesIO(data))
                self.assertEqual((image.format, image.mode), (before.format, before.mode))
                self.assertEqual(image.info.get('icc_profile'), before.info.get('icc_profile'))

    def test_a_picture_taken_on_the_side_is_turned(self):
        for fmt in ('JPEG', 'PNG', 'WEBP'):
            with self.subTest(fmt):
                # 6: the green corner of the sideways picture belongs at the top right.
                image, raw, _result = _cleaned(_still(fmt, (80, 60), orientation=6))
                self.assertEqual((image.format, image.size), (fmt, (60, 80)))
                rgb = image.convert('RGB')
                self.assertTrue(_is_green(rgb.getpixel((50, 10))))
                self.assertFalse(_is_green(rgb.getpixel((10, 10))))
                self.assertNothingHidden(image, raw)

    def test_every_way_of_holding_the_camera_is_turned(self):
        for fmt in ('JPEG', 'PNG'):
            for orientation in range(1, 9):
                for edge in (0, 40):
                    with self.subTest(fmt, orientation=orientation, edge=edge):
                        data = _still(fmt, (80, 48), orientation=orientation)
                        expected = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGB')
                        if edge:
                            expected.thumbnail((edge, edge))
                        image = _cleaned(data, edge)[0].convert('RGB')
                        self.assertEqual(image.size, expected.size)
                        width, height = image.size
                        for x in (width // 4, width * 3 // 4):
                            for y in (height // 4, height * 3 // 4):
                                self.assertEqual(_is_green(image.getpixel((x, y))), _is_green(expected.getpixel((x, y))))

    def test_a_note_that_cannot_be_read_does_not_refuse_the_picture(self):
        for fmt in ('JPEG', 'PNG', 'WEBP'):
            for note in (b'Exif\0\0' + bytes(20), b'Exif\0\0MM', b'Exif\0\0plain text'):
                with self.subTest(fmt, note=note):
                    data = _saved(_image(), fmt, exif=note, **({'dpi': (72, 72)} if fmt == 'JPEG' else {}))
                    for edge in (0, 40):
                        self.assertEqual(max(_cleaned(data, edge)[0].size), edge or 80)
                    redraw_picture(_upload(data), 40)
        # The way up is read although another tag has a type it should not have.
        note = (b'Exif\0\0MM\0*\0\0\0\x08\0\2' + struct.pack('>HHIHH', ORIENTATION, 3, 1, 6, 0)
                + struct.pack('>HHI4s', 0x011A, 2, 4, b'odd\0') + bytes(4))
        photo = _saved(_image(), 'JPEG', exif=note, dpi=(72, 72))
        self.assertEqual(Image.open(io.BytesIO(photo)).getexif()[0x011A], 'odd')
        self.assertEqual(_cleaned(photo)[0].size, (60, 80))
        self.assertEqual(Image.open(redraw_picture(_upload(photo), 80)).size, (60, 80))

    def test_only_the_camera_says_which_way_is_up(self):
        # No browser turns a picture for a note in its XMP.
        note = b'<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"></x:xmpmeta>'
        notes = PngImagePlugin.PngInfo()
        notes.add_itxt('XML:com.adobe.xmp', note.decode())
        for fmt, options in (('JPEG', {'xmp': note}), ('WEBP', {'xmp': note}), ('PNG', {'pnginfo': notes})):
            with self.subTest(fmt):
                self.assertEqual(_cleaned(_saved(_image(), fmt, **options))[0].size, (80, 60))

    def test_a_picture_prints_as_large_as_before(self):
        for fmt in ('JPEG', 'PNG'):
            with self.subTest(fmt):
                shrunk = _cleaned(_still(fmt, (800, 600), dpi=(300, 300)), 400)[0].info['dpi']
                turned = _cleaned(_still(fmt, (800, 600), dpi=(300, 200), orientation=6))[0].info['dpi']
                both = _cleaned(_still(fmt, (800, 600), dpi=(300, 200), orientation=8), 400)[0].info['dpi']
                for found, expected in ((shrunk, (150, 150)), (turned, (200, 300)), (both, (100, 150))):
                    self.assertEqual(tuple(round(value) for value in found), expected)
        odd = _saved(_image((800, 600)), 'PNG', dpi=(0, 0))
        self.assertEqual(_cleaned(odd, 400)[0].size, (400, 300))
        # 65,535 dots a centimetre are more dots an inch than a JPEG can be given back.
        dense = _still('JPEG', (80, 60), orientation=6, dpi=(72, 72))
        at = dense.index(b'JFIF\0') + 7
        dense = dense[:at] + b'\2\xff\xff\xff\xff' + dense[at + 5:]
        self.assertGreater(Image.open(io.BytesIO(dense)).info['dpi'][0], 65_535)
        turned = _cleaned(dense)[0]
        self.assertEqual((turned.size, turned.info.get('dpi')), ((60, 80), None))
        # Some cameras say it only in their note, which goes, and some say nothing with it.
        for density, expected in (((300, 1), (150, 150)), ((300, 0), None)):
            exif = _exif()
            exif[0x011A], exif[0x0128] = TiffImagePlugin.IFDRational(*density), 2
            data = _saved(_image((800, 600)), 'JPEG', exif=exif)
            data = data[:2] + data[4 + struct.unpack('>H', data[4:6])[0]:]
            dpi = _cleaned(data, 400)[0].info.get('dpi')
            self.assertEqual(dpi and tuple(round(value) for value in dpi), expected)

    def test_a_jpeg_that_stays_as_it_is_keeps_a_print_size_only_the_note_gives(self):
        def scan(mode, dots, unit=2, *segments):
            exif = _exif()
            exif[0x011A], exif[0x0128] = float(dots), unit
            data = _saved(_image().convert(mode), 'JPEG', exif=exif)
            if data[2:4] == b'\xff\xe0':
                data = data[:2] + data[4 + struct.unpack('>H', data[4:6])[0]:]
            return _with_segments(data, *segments)

        # What Photoshop writes, and a header that only gives the shape of a dot.
        adobe, shape = (0xEE, b'Adobe\0\x64\0\0\0\0\1'), (0xE0, b'JFIF\0\1\1\0\0\1\0\1\0\0')
        for name, data, expected in (
            ('colour', scan('RGB', 300), 300), ('grey', scan('L', 300), 300), ('printer', scan('CMYK', 300), 300),
            ('Photoshop', scan('RGB', 300, 2, adobe), 300), ('shape', scan('RGB', 300, 2, shape), 300),
            ('centimetres', scan('RGB', 100, 3), 254), ('nothing', scan('RGB', 0), None), ('too much', scan('RGB', 70_000), None),
            ('header', scan('RGB', 300, 2, (0xE0, b'JFIF\0\1\1\1\0\x48\0\x48\0\0')), 72),
        ):
            with self.subTest(name):
                image, raw, _result = _cleaned(data)
                self.assertEqual(image.info.get('dpi') and round(image.info['dpi'][0]), expected)
                self.assertFalse(set(image.getexif()) - {0x011A, 0x011B, 0x0128})
                self.assertEqual(b'Exif' in raw, name not in ('nothing', 'too much', 'header'))
                self.assertEqual(raw[2:4] == b'\xff\xe0', name in ('shape', 'header'), 'the header comes first')
                self.assertEqual(image.tobytes(), Image.open(io.BytesIO(data)).tobytes())
                self.assertEqual(_cleaned(raw)[1], raw)

    def test_what_says_how_to_read_the_colours_stays(self):
        plain = _saved(_image((80, 60)), 'PNG')
        chunks = [_png_chunk(b'gAMA', struct.pack('>I', 100000)), _png_chunk(b'cHRM', struct.pack('>8I', *range(1, 9))),
                  _png_chunk(b'sRGB', b'\0'), _png_chunk(b'cICP', bytes((9, 16, 0, 1)))]
        more = [_png_chunk(b'sBIT', b'\5\5\5'), _png_chunk(b'pHYs', struct.pack('>IIB', 11811, 11811, 1))]
        data = plain[:33] + b''.join(chunks + more) + plain[33:]
        for chunk in chunks + more:
            self.assertIn(chunk, _cleaned(data)[1])
        shrunk = _cleaned(data, 40)[1]
        for chunk in chunks:
            with self.subTest(chunk[4:8]):
                self.assertIn(chunk, shrunk)
        self.assertIn(b'\xff\xee\0\x0eAdobe', _cleaned(_still('JPEG', mode='CMYK'))[1])

    def test_a_large_picture_is_shrunk_in_its_own_format(self):
        cases = {
            'JPEG': _still('JPEG', (800, 600), icc_profile=PROFILE),
            'CMYK JPEG': _still('JPEG', (800, 600), 'CMYK'),
            'PNG': _still('PNG', (800, 600), 'RGBA', icc_profile=PROFILE),
            'palette PNG': _still('PNG', (800, 600), 'P'),
            'black and white PNG': _still('PNG', (800, 600), '1'),
            'GIF': _still('GIF', (800, 600), 'P'),
            'WEBP': _still('WEBP', (800, 600), 'RGBA'),
        }
        for label, data in cases.items():
            with self.subTest(label):
                image, raw, _result = _cleaned(data, 200)
                before = Image.open(io.BytesIO(data))
                self.assertEqual((image.format, image.size), (before.format, (200, 150)))
                self.assertNothingHidden(image, raw)
                self.assertEqual(image.info.get('icc_profile'), before.info.get('icc_profile'))
                if label not in ('black and white PNG',):
                    self.assertTrue(_is_green(image.convert('RGB').getpixel((20, 20))))

    def test_a_see_through_picture_stays_see_through(self):
        for fmt, options in (('PNG', {}), ('WEBP', {}), ('WEBP', {'lossless': True})):
            with self.subTest(fmt, **options):
                image, _raw, _result = _cleaned(_still(fmt, (800, 600), 'RGBA', **options), 200)
                self.assertEqual(image.convert('RGBA').getpixel((195, 145))[3], 0)
                self.assertEqual(image.convert('RGBA').getpixel((20, 20))[3], 255)

    def test_a_palette_colour_made_see_through_stays_so(self):
        palette = _image((800, 600), 'P')
        data = _saved(palette, 'PNG', transparency=palette.getpixel((10, 10)))
        image, _raw, _result = _cleaned(data, 200)
        self.assertEqual(image.convert('RGBA').getpixel((5, 5))[3], 0)
        self.assertEqual(image.convert('RGBA').getpixel((150, 20))[3], 255)

    def test_a_lossless_webp_stays_lossless(self):
        image, raw, _result = _cleaned(_still('WEBP', (800, 600), lossless=True), 200)
        self.assertEqual(image.size, (200, 150))
        self.assertIn(b'VP8L', raw[:40])
        with patch.object(Image.Image, 'save', autospec=True, side_effect=Reached) as save, self.assertRaises(Reached):
            clean_picture(_upload(raw), 100)
        self.assertEqual((save.call_args.kwargs['quality'], save.call_args.kwargs['method']), (20, 1), 'seconds of work for nothing')
        self.assertNotIn(b'VP8L', _cleaned(_still('WEBP', (800, 600)), 200)[1])

    def test_a_deep_grey_picture_keeps_its_tones(self):
        deep = Image.new('I;16', (300, 2))
        for x in range(300):
            for y in range(2):
                deep.putpixel((x, y), x * 65535 // 299)
        image, _raw, _result = _cleaned(_saved(deep, 'PNG'), 150)
        self.assertLess(image.getpixel((0, 0)), 5)
        self.assertAlmostEqual(image.getpixel((75, 0)), 128, delta=4)
        self.assertGreater(image.getpixel((149, 0)), 250)

    def test_an_animation_keeps_every_frame_whatever_its_size(self):
        for fmt in ('GIF', 'PNG', 'WEBP'):
            with self.subTest(fmt):
                data = _animated(fmt)
                self.assertIn(HIDDEN, data)
                image, raw, _result = _cleaned(data, 10)
                self.assertEqual((image.size, image.n_frames), ((40, 30), 4))
                self.assertEqual(_frames(raw), _frames(data))
                self.assertEqual(image.info.get('loop'), Image.open(io.BytesIO(data)).info.get('loop'))
                self.assertNothingHidden(image, raw)

    def test_an_icon_keeps_every_size(self):
        for data in (_icon(), _saved(_image((32, 32), 'RGBA'), 'ICO', sizes=[(16, 16), (32, 32)], bitmap_format='bmp')):
            before = Image.open(io.BytesIO(data))
            image, raw, _result = _cleaned(data + HIDDEN, 10)
            self.assertEqual(image.format, 'ICO')
            self.assertEqual(image.info['sizes'], before.info['sizes'])
            self.assertNotIn(HIDDEN, raw)
            for size in before.info['sizes']:
                self.assertEqual(image.ico.getimage(size).tobytes(), before.ico.getimage(size).tobytes())

    def test_a_note_inside_a_png_icon_goes_too(self):
        picture = _still('PNG', (16, 16), 'RGBA')
        data = b'\0\0\1\0\1\0' + struct.pack('<BBBBHHII', 16, 16, 0, 0, 1, 32, len(picture), 22) + picture
        self.assertIn(HIDDEN, data)
        self.assertNotIn(HIDDEN, _cleaned(data)[1])

    def test_an_editors_notes_go_whatever_they_are_called(self):
        jpeg = _with_segments(_still('JPEG'), (0xED, b'Photoshop 3.0\0' + HIDDEN), (0xE3, HIDDEN), (0xEC, HIDDEN), (0xE4, HIDDEN))
        gif = _still('GIF', mode='P')
        at = 13 + 3 * (2 << (gif[10] & 7))
        gif = gif[:at] + b'\x21\xff\x0bXMP DataXMP' + bytes((len(HIDDEN),)) + HIDDEN + b'\0' + gif[at:]
        webp = _animated('WEBP')
        frame = webp.index(b'ANMF')
        size = struct.unpack_from('<I', webp, frame + 4)[0]
        note = b'NOTE' + struct.pack('<I', len(HIDDEN)) + HIDDEN
        webp = (webp[:4] + struct.pack('<I', len(webp) - 8 + len(note)) + webp[8:frame + 4] + struct.pack('<I', size + len(note))
                + webp[frame + 8:frame + 8 + size] + note + webp[frame + 8 + size:])
        for label, data in (('JPEG', jpeg), ('GIF', gif), ('WEBP', webp)):
            with self.subTest(label):
                self.assertIn(HIDDEN, data)
                raw = _cleaned(data)[1]
                self.assertNotIn(HIDDEN, raw)
                self.assertEqual(_frames(raw), _frames(data))
        # The header of a WebP no longer promises what is gone.
        self.assertEqual((webp[12:16], webp[20] & 0x0C, _cleaned(webp)[1][20] & 0x0C), (b'VP8X', 0x08, 0))

    def test_a_screens_serial_number_goes_and_its_colours_stay(self):
        profile = _screen_profile()
        for fmt, options in (('JPEG', {}), ('PNG', {}), ('WEBP', {}), ('WEBP', {'lossless': True})):
            for edge in (0, 40):
                with self.subTest(fmt, edge=edge, **options):
                    image = _cleaned(_saved(_image(), fmt, icc_profile=profile, **options), edge)[0]
                    clean = image.info['icc_profile']
                    self.assertNotIn(HIDDEN, clean)
                    self.assertEqual(len(clean), len(profile))
                    screen = ImageCms.ImageCmsProfile(io.BytesIO(clean))
                    lab = ImageCms.createProfile('LAB')
                    self.assertEqual(
                        ImageCms.profileToProfile(_image(), screen, lab, outputMode='LAB').tobytes(),
                        ImageCms.profileToProfile(_image(), ImageCms.ImageCmsProfile(io.BytesIO(profile)), lab, outputMode='LAB').tobytes())
        for tag in (b'mmod', b'meta'):  # as a Mac and as Linux write it
            photo = _saved(_image(), 'JPEG', icc_profile=_screen_profile(tag=tag))
            for image in (_cleaned(photo)[0], Image.open(redraw_picture(_upload(photo), 40))):
                self.assertNotIn(HIDDEN, image.info['icc_profile'])

    def test_a_serial_number_cut_in_two_goes_too(self):
        # A JPEG segment holds 65,519 bytes of a profile, and here the tag begins twelve before that.
        profile = _screen_profile(at=65_507)
        data = _saved(_image(), 'JPEG', icc_profile=profile)
        self.assertEqual(data.count(b'ICC_PROFILE\0'), 2)
        clean = _cleaned(data)[0].info['icc_profile']
        self.assertEqual(len(clean), len(profile))
        self.assertIn(HIDDEN, profile)
        self.assertEqual(clean[65_515:65_515 + len(HIDDEN)], bytes(len(HIDDEN)))

    def test_a_profile_that_cannot_be_read_goes(self):
        plain = _saved(_image(), 'PNG')
        data = plain[:33] + _png_chunk(b'iCCP', b'name\0\0' + HIDDEN) + plain[33:]
        self.assertNotIn(HIDDEN, _cleaned(data)[1])

    def test_the_second_picture_of_a_phone_goes(self):
        data = _phone_picture()
        self.assertEqual(Image.open(io.BytesIO(data)).format, 'MPO')
        image, raw, result = _cleaned(data)
        self.assertEqual((image.format, image.size, result.content_type), ('JPEG', (80, 60), 'image/jpeg'))
        self.assertNothingHidden(image, raw)
        self.assertEqual(raw.count(b'\xff\xd8'), 1)

    def test_what_is_appended_to_a_file_goes(self):
        for data in (_still('JPEG'), _still('PNG'), _still('GIF', mode='P'), _still('WEBP'), _animated('GIF')):
            clean = _cleaned(data)[1]
            self.assertEqual(_cleaned(clean + b'\0\0' + HIDDEN)[1], clean)

    def test_bytes_behind_a_webp_do_not_stop_it_from_shrinking(self):
        for lossless in (False, True):
            data = _still('WEBP', (800, 600), lossless=lossless)
            image, raw, _result = _cleaned(data + b'\0' * 3 + HIDDEN, 200)
            self.assertEqual((image.size, b'VP8L' in raw[:40]), ((200, 150), lossless))

    def test_stray_bytes_between_the_parts_of_a_jpeg_go(self):
        data = _saved(_image(), 'JPEG')
        end = 4 + struct.unpack('>H', data[4:6])[0]
        self.assertEqual(_cleaned(data[:end] + HIDDEN + data[end:])[1], _cleaned(data)[1])

    def test_an_icon_cannot_grow_or_ask_for_more_than_it_is(self):
        picture = _saved(_image((16, 16), 'RGBA'), 'PNG')

        def icon(count, picture=picture, size=None):
            entry = struct.pack('<BBBBHHII', 16, 16, 0, 0, 1, 32, size or len(picture), 6 + 16 * count)
            return b'\0\0\1\0' + struct.pack('<H', count) + entry * count + picture

        clean_picture(_upload(icon(1)))
        huge = _saved(Image.new('1', (5000, 5000)), 'PNG')
        bitmap = struct.pack('<IiiHHIIiiII', 40, 32, 64, 1, 32, 0, 0, 0, 0, 0, 0) + bytes(32 * 32 * 4 + 32 * 4)
        clean_picture(_upload(icon(1, bitmap)))
        wide = struct.pack('<IiiHHIIiiII', 40, 9000, 18000, 1, 8, 1, 0, 0, 0, 0, 0) + bytes(3000)
        note = _png_chunk(b'tEXt', struct.pack('>II', 16, 16) + b'\0')
        header = _png_chunk(b'IHDR', struct.pack('>IIBBBBB', 16, 16, 1, 0, 0, 0, 0))
        kept_note = _png_chunk(b'gAMA', struct.pack('>II', 16, 16))
        cases = {
            'pixels behind a note': icon(1, huge[:8] + note + huge[8:]),
            'pixels behind a note that stays': icon(1, huge[:8] + kept_note + kept_note + huge[8:]),
            'pixels behind a second header': icon(1, huge[:8] + header + huge[8:]),
            'one picture listed 200 times': icon(200), 'one picture listed 300 times': icon(300), 'a picture of 25 million pixels': icon(1, huge),
            'a bitmap of 81 million pixels': icon(1, wide), 'a wrong size': icon(1, bitmap, size=40), 'no picture': icon(1, b''),
        }
        for label, data in cases.items():
            with self.subTest(label):
                # A bitmap cut short is noticed only while it is drawn.
                with patch('PIL.IcoImagePlugin.IcoFile.getimage', side_effect=Reached) if label != 'a wrong size' \
                        else patch.dict({}), self.assertRaises(PictureError):
                    clean_picture(_upload(data, 'favicon.ico'))

    def test_a_jpeg_in_too_many_passes_is_refused(self):
        self.assertEqual(_cleaned(_many_scans(30))[0].size, (64, 48))
        for edge in (0, 20):
            with self.assertRaises(PictureError):
                clean_picture(_upload(_many_scans(60)), edge)
        with self.assertRaises(PictureError):
            redraw_picture(_upload(_many_scans(60)), 20)
        # Not even when its parts cannot be told apart.
        with self.assertRaises(PictureError):
            clean_picture(_upload(_many_scans(60).replace(b'\xff\xdb', b'\xff\0\xff\xdb', 1)), 20)

    def test_pillow_never_sees_what_does_not_draw(self):
        # It reads every note it finds, and joins or unpacks them one by one.
        opened = []
        real = Image.open

        def spy(file, *args, **kwargs):
            opened.append(file.getvalue())
            return real(file, *args, **kwargs)

        jpeg, gif, png, webp = _saved(_image(), 'JPEG'), _still('GIF', mode='P'), _still('PNG'), _still('WEBP')
        colours = 13 + 3 * (2 << (gif[10] & 7))
        note = _png_chunk(b'iCCP', b'other\0\0' + zlib.compress(PROFILE))
        cases = {
            'JPEG': jpeg[:2] + b'\xff\xe1\0\x08Exif\0\0' * 300 + jpeg[2:],
            'JPEG behind stray bytes': jpeg[:2] + b'\xff\0' + b'\xff\xe1\0\x08Exif\0\0' * 300 + jpeg[2:],
            'GIF': gif[:colours] + b'\x21\xfe\1x\0' * 3000 + b'\x21\xfe' + b'\1x' * 3000 + b'\0' + gif[colours:],
            'PNG': png[:33] + _png_chunk(b'iCCP', b'name\0\0' + zlib.compress(PROFILE)) + note * 300 + png[33:],
            'WEBP': webp,
        }
        for label, data in cases.items():
            for attempt in (clean_picture, lambda file: redraw_picture(file, 20),
                            lambda file: clean_asset_upload(file, 'image'), PictureField().clean):
                with self.subTest(label), patch('PIL.Image.open', side_effect=spy):
                    opened.clear()
                    attempt(_upload(data, f'logo.{SUFFIX[label.split()[0]]}'))
                    self.assertTrue(opened)
                    for seen in opened:
                        self.assertLess(len(seen), len(data) - 100 if label != 'WEBP' else len(data))
                        self.assertLessEqual(seen.count(b'iCCP'), 1)
                        self.assertNotIn(HIDDEN, seen)

    def test_a_file_of_very_many_parts_is_refused_unopened(self):
        jpeg = _saved(_image(), 'JPEG')
        for start in (b'', b'\xff\0'):
            data = jpeg[:2] + start + b'\xff\xe1\0\x08Exif\0\0' * 6000 + jpeg[2:]
            with patch('PIL.Image.open', side_effect=Reached):
                for attempt in (clean_picture, lambda file: redraw_picture(file, 20)):
                    with self.assertRaises(PictureError):
                        attempt(_upload(data))
                for attempt in (PictureField().clean, lambda file: clean_asset_upload(file, 'image')):
                    with self.assertRaises(ValidationError):
                        attempt(_upload(data, 'logo.jpg'))

    def test_a_jpeg_is_one_picture_that_draws_something(self):
        jpeg = _saved(_image(), 'JPEG')
        at = jpeg.index(b'\xff\xc0')
        frame = jpeg[at:at + 2 + struct.unpack('>H', jpeg[at + 2:at + 4])[0]]
        cases = {
            'an end before the picture': jpeg[:2] + b'\xff\xd9' + jpeg[2:], 'two frames': jpeg[:at] + frame + jpeg[at:],
            'no frame': jpeg.replace(frame, b''), 'a part without a length': jpeg[:2] + b'\xff\xe1\0\0' + jpeg[2:],
        }
        for label, data in cases.items():
            with self.subTest(label), self.assertRaises(PictureError):
                clean_picture(_upload(data))
            if label != 'two frames':
                with self.subTest(label), self.assertRaises(BrokenPictureFile):
                    read_parts(data, 'JPEG')

    def test_the_way_up_is_read_as_browsers_do(self):
        def note(kind, orientation):
            return b'Exif\0\0II*\0' + struct.pack('<IHHHIII', 8, 1, ORIENTATION, kind, 1, orientation, 0)

        plain = _saved(_image((80, 60)), 'JPEG')
        for label, notes, size in (
            ('a note', [note(3, 6)], (60, 80)), ('the first of two', [note(3, 6), note(3, 1)], (60, 80)),
            ('the first of two says nothing', [note(3, 1), note(3, 6)], (80, 60)), ('a longer number', [note(4, 6)], (60, 80)),
            ('a number of another kind', [note(9, 6)], (80, 60)),
        ):
            with self.subTest(label):
                self.assertEqual(_cleaned(_with_segments(plain, *((0xE1, body) for body in notes)))[0].size, size)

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

    def test_a_jpeg_held_whole_counts_whole(self):
        plain, progressive = (_saved(_image((640, 480)), 'JPEG', progressive=value) for value in (False, True))
        first = progressive.index(b'\xff\xda')
        second = progressive.index(b'\xff\xda', first + 2)
        one_pass = progressive[:progressive.rindex(b'\xff\xc4', first, second)] + b'\xff\xd9'
        self.assertEqual(one_pass.count(b'\xff\xda'), 1)
        at = plain.index(b'\xff\xda')
        one_colour = plain[:at] + b'\xff\xda\0\x08\1\1\0\0\x3f\0' + plain[at + 14:]
        for label, data, scales in (('plain', plain, True), ('progressive', progressive, False),
                                    ('one pass', one_pass, False), ('one colour', one_colour, False)):
            with self.subTest(label):
                self.assertIs(read_parts(data, 'JPEG').scales, scales)
        with patch.dict('dlux.utils.images.MAX_PIXELS', JPEG=100_000):
            clean_picture(_upload(plain), 80)
            for data in (progressive, one_pass, one_colour):
                with self.assertRaises(PictureTooLargeError):
                    clean_picture(_upload(data), 80)

    def test_a_webp_counts_three_times(self):
        for size, fits in (((5000, 4900), True), ((5000, 5100), False)):
            data = _saved(Image.new('RGB', size), 'WEBP', lossless=True, method=0)
            with patch('PIL.WebPImagePlugin.WebPImageFile.load', side_effect=Reached):
                with self.assertRaises(Reached if fits else PictureTooLargeError):
                    clean_picture(_upload(data))

    def test_a_frame_holds_a_picture_and_no_frames(self):
        webp = _animated('WEBP')
        at = webp.index(b'ANMF')
        frame = webp[at:at + 8 + struct.unpack_from('<I', webp, at + 4)[0]]

        def nested(body):
            for _level in range(1500):
                body = frame[8:24] + b'ANMF' + struct.pack('<I', len(body)) + body
            return body

        def around(body):
            chunk = b'ANMF' + struct.pack('<I', len(body)) + body
            return webp[:4] + struct.pack('<I', at + len(chunk) - 8) + webp[8:at] + chunk

        clean_picture(_upload(around(frame[8:])))
        # A frame beside the picture goes, and one instead of it is refused.
        self.assertEqual(_cleaned(around(frame[8:] + frame))[1].count(b'ANMF'), 1)
        for body in (nested(frame[8:]), frame[8:24], frame[8:].replace(b'VP8 ', b'VP9 ').replace(b'VP8L', b'VP9L')):
            with self.assertRaises(PictureError):
                clean_picture(_upload(around(body)))

    def test_a_png_part_with_a_wrong_checksum_is_refused(self):
        data = _still('PNG', mode='P', icc_profile=PROFILE)
        for kind in (b'PLTE', b'iCCP', b'IDAT', b'IHDR'):
            at = data.index(kind)
            end = at + 4 + struct.unpack_from('>I', data, at - 4)[0]
            with self.subTest(kind), self.assertRaises(PictureError):
                clean_picture(_upload(data[:end] + bytes(4) + data[end + 4:]))

    def test_a_file_that_only_lacks_its_end_is_completed(self):
        # Of the last block of the picture, or only the mark that ends the file.
        gif, png = _still('GIF', mode='P')[:-1], _still('PNG')
        gif = gif[:-1] if gif.endswith(b'\0') else gif
        self.assertEqual(png[-8:-4], b'IEND')
        for data, whole in ((gif, _still('GIF', mode='P')), (gif + b'\0', _still('GIF', mode='P')), (png[:-12], png)):
            for edge in (0, 40):
                self.assertEqual(_frames(_cleaned(data, edge)[1]), _frames(_cleaned(whole, edge)[1]))
        # One whose picture is cut off is not.
        for data in (gif[:len(gif) * 2 // 3], png[:-40]):
            with self.assertRaises(PictureError):
                clean_picture(_upload(data))
        # Its last block says it is longer than what is there, but the picture is complete.
        last = 13 + 3 * (2 << (gif[10] & 7))
        last = gif.index(b'\x2c', last)
        position = last + 11 + (3 * (2 << (gif[last + 9] & 7)) if gif[last + 9] & 0x80 else 0)
        while position + gif[position] + 1 < len(gif):
            position += gif[position] + 1
        longer = gif[:position] + bytes((min(255, gif[position] + 9),)) + gif[position + 1:]
        self.assertEqual(_frames(_cleaned(longer)[1]), _frames(_still('GIF', mode='P')))

    def test_a_png_profile_that_unpacks_without_end_is_refused_unopened(self):
        plain = _saved(_image(), 'PNG')
        bomb = _png_chunk(b'iCCP', b'name\0\0' + zlib.compress(bytes(3 * 1024 * 1024)))
        with patch('PIL.Image.open', side_effect=Reached), self.assertRaises(PictureError):
            clean_picture(_upload(plain[:33] + bomb + plain[33:]))

    def test_an_animation_may_have_a_note_on_every_frame(self):
        gif = _animated('GIF')
        at = gif.index(b'\x21\xf9')
        end = gif.index(b'\x2c', at)
        frame = gif[at:gif.index(b'\x21\xf9', end)]
        long = gif[:at] + (b'\x21\xfe\4note\0' + frame) * 1200 + b';'
        self.assertEqual(_cleaned(long)[0].n_frames, 1200)

    def test_tags_of_a_tiff_that_share_their_data_are_refused(self):
        def tiff(tags, size):
            entries = [(256, 3, 1, 16), (257, 3, 1, 16), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (277, 3, 1, 1),
                       (278, 3, 1, 16), (279, 4, 1, 256)]
            at = 8 + 2 + 12 * (len(entries) + 1 + tags) + 4
            entries += [(273, 4, 1, at)] + [(40000 + number, 7, size, at) for number in range(tags)]
            return (b'II*\0' + struct.pack('<IH', 8, len(entries)) + b''.join(struct.pack('<HHII', *entry) for entry in sorted(entries))
                    + bytes(4 + max(size, 256)))

        self.assertEqual(Image.open(redraw_picture(_upload(tiff(3, 100_000)), 20)).size, (16, 16))
        self.assertEqual(Image.open(redraw_picture(_upload(_still('TIFF', (80, 60), orientation=6)), 80)).size, (60, 80))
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
        with self.assertRaises(PictureTooLargeError):
            redraw_picture(_upload(picture[:at] + struct.pack('>II', 4000, 4000) + picture[at + 8:]), 20)

    def test_whatever_pillow_stumbles_over_is_a_refusal(self):
        palette = _saved(_image((300, 20)).convert('P'), 'PNG')
        at = palette.index(b'PLTE') - 4
        bare = palette[:at] + palette[at + 12 + struct.unpack('>I', palette[at:at + 4])[0]:]
        for attempt in (lambda file: clean_picture(file, 100), lambda file: redraw_picture(file, 100)):
            with self.assertRaises(PictureError):
                attempt(_upload(bare))
            for error in (AssertionError, AttributeError, MemoryError):
                with self.subTest(error.__name__), patch('PIL.Image.open', side_effect=error), self.assertRaises(PictureError):
                    attempt(_upload(_still('PNG')))

    def test_a_grey_that_is_see_through_stays_so(self):
        for bits, clear, other in ((1, 1, 0), (2, 3, 1), (2, 1, 3), (4, 15, 3), (4, 7, 15), (8, 255, 9), (16, 65_535, 900), (16, 32_767, 900)):
            row = ''.join(f'{value:0{bits}b}' for value in [clear] * 160 + [other] * 160)
            rows = (b'\0' + int(row, 2).to_bytes(len(row) // 8, 'big')) * 160
            data = (b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', struct.pack('>IIBBBBB', 320, 160, bits, 0, 0, 0, 0))
                    + _png_chunk(b'tRNS', struct.pack('>H', clear)) + _png_chunk(b'IDAT', zlib.compress(rows)) + _png_chunk(b'IEND', b''))
            for name, small in (('clean', _cleaned(data, 80)[0]), ('redraw', Image.open(redraw_picture(_upload(data), 80)))):
                with self.subTest(name, bits=bits, clear=clear):
                    alpha = small.convert('RGBA').getchannel('A')
                    self.assertEqual((small.size, alpha.getpixel((10, 20)), alpha.getpixel((70, 20))), ((80, 40), 0, 255))

    def test_a_damaged_file_of_another_kind_is_refused_like_any_other(self):
        dds = b'DDS ' + struct.pack('<7I', 124, 0x1007, 16, 16, 0, 0, 0) + bytes(44) + struct.pack('<8I', 32, 0x80000000, 0, 0, 0, 0, 0, 0) + bytes(20)
        for attempt in (clean_picture, lambda file: redraw_picture(file, 20)):
            with self.assertRaises(PictureError):
                attempt(_upload(dds))
        with self.assertRaises(ValidationError):
            clean_asset_upload(_upload(dds, 'logo.png'), 'image')

    def test_a_photo_with_16_bits_keeps_its_greys(self):
        deep = Image.new('I;16', (300, 20))
        for x in range(300):
            for y in range(20):
                deep.putpixel((x, y), x * 65535 // 299)
        greys = Image.open(redraw_picture(_upload(_saved(deep, 'PNG')), 300)).convert('L')
        for x in (5, 75, 150, 290):
            self.assertAlmostEqual(greys.getpixel((x, 10)), x * 255 / 299, delta=8)

    def test_a_jpeg_counts_at_the_size_it_is_decoded_at(self):
        wide, sideways = _still('JPEG', (3000, 200)), _still('JPEG', (3000, 200), orientation=6)
        with patch.dict('dlux.utils.images.MAX_PIXELS', JPEG=500_000):
            # A narrow one is decoded small too, and one that stays as it is only looked through.
            self.assertEqual(_cleaned(sideways, 300)[0].size, (20, 300))
            self.assertEqual(_cleaned(wide)[0].size, (3000, 200))
            for data in (sideways, _still('JPEG', (3000, 200), progressive=True)):
                with self.assertRaises(PictureTooLargeError):
                    clean_picture(_upload(data))

    def test_the_thumbnail_a_jpeg_header_can_hold_goes(self):
        data = _saved(_image(), 'JPEG')
        header = b'JFIF\0\1\1\0\0\1\0\1\2\2' + HIDDEN
        self.assertEqual(data[2:4], b'\xff\xe0')
        size = struct.unpack('>H', data[4:6])[0]
        with_thumbnail = data[:4] + struct.pack('>H', len(header) + 2) + header + data[4 + size:]
        self.assertNotIn(HIDDEN, _cleaned(with_thumbnail)[1])

    def test_cleaning_twice_changes_nothing(self):
        for fmt in ('JPEG', 'PNG', 'WEBP'):
            once = _cleaned(_still(fmt, (800, 600), orientation=6), 200)[1]
            self.assertEqual(_cleaned(once, 200)[1], once)
        clean = clean_picture(_upload(_still('JPEG', (800, 600))), 200)
        self.assertIs(clean_picture(clean, 10), clean)

    def test_the_result_is_an_upload_with_the_name_it_came_with(self):
        result = clean_picture(_upload(_still('PNG'), 'شعار الشركة.png'))
        self.assertIsInstance(result, SimpleUploadedFile)
        self.assertEqual((result.name, result.content_type, result.size), ('شعار الشركة.png', 'image/png', len(result.read())))
        self.assertEqual(clean_picture(ContentFile(_still('PNG'))).name, 'picture.png')

    def test_other_formats_and_broken_files_are_refused(self):
        photo = _still('JPEG', (400, 300))
        cases = {
            'TIFF': _saved(_image(), 'TIFF'), 'BMP': _saved(_image(), 'BMP'), 'text': b'hello', 'empty': b'',
            'half a JPEG': photo[:len(photo) // 2], 'half a PNG': _still('PNG', (400, 300))[:900],
        }
        for label, data in cases.items():
            with self.subTest(label), self.assertRaises(PictureError):
                clean_picture(_upload(data))

    def test_more_pixels_than_are_decoded_are_refused(self):
        with self.assertRaises(PictureTooLargeError):
            clean_picture(_upload(_saved(Image.new('1', (10_000, 5_001)), 'PNG')), 100)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with self.assertRaises(PictureTooLargeError):
                clean_picture(_upload(_saved(Image.new('1', (20_000, 9_000)), 'PNG')), 100)

    def test_a_damaged_file_is_refused_or_cleaned_but_never_an_error(self):
        chance = random.Random(20)
        pictures = [_still('JPEG'), _still('JPEG', orientation=6), _phone_picture(), _still('PNG'), _still('WEBP', mode='RGBA'),
                    _animated('GIF'), _animated('PNG'), _animated('WEBP'), _icon()]
        formats = ['JPEG', 'JPEG', 'JPEG', 'PNG', 'WEBP', 'GIF', 'PNG', 'WEBP', 'ICO']
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            for index in range(900):
                which = index % len(pictures)
                data = bytearray(pictures[which])
                if index % 3:
                    for _change in range(chance.randint(1, 5)):
                        data[chance.randrange(min(len(data), 900))] = chance.randrange(256)
                else:
                    del data[chance.randrange(len(data)):]
                for attempt in (lambda: clean_picture(_upload(bytes(data)), 50), lambda: read_parts(bytes(data), formats[which])):
                    try:
                        attempt()
                    except (PictureError, BrokenPictureFile):
                        pass


class ManagedImageTests(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

    def _stored(self, asset):
        with asset.file.open('rb') as handle:
            return handle.read()

    def test_a_logo_is_stored_clean_in_its_own_format(self):
        for fmt in ('PNG', 'JPEG', 'GIF', 'WEBP'):
            with self.subTest(fmt):
                data = _still(fmt, mode='P' if fmt == 'GIF' else 'RGB')
                asset, created = create_managed_asset(_upload(data, f'logo.{SUFFIX[fmt]}'), kind='image')
                raw = self._stored(asset)
                self.assertTrue(created)
                self.assertNotIn(HIDDEN, raw)
                self.assertTrue(asset.file.name.endswith(f'.{SUFFIX[fmt]}'))
                self.assertEqual((asset.title, asset.mime_type, asset.size_bytes), ('logo', Image.MIME[fmt], len(raw)))
                self.assertEqual(_frames(raw), _frames(data))

    @override_settings(DLUX_ASSET_MAX_IMAGE_EDGE=200)
    def test_the_size_on_record_is_that_of_the_stored_file(self):
        asset, _created = create_managed_asset(_upload(_still('JPEG', (800, 600), orientation=6)), kind='image')
        self.assertEqual((asset.width, asset.height), (150, 200))
        self.assertEqual(Image.open(io.BytesIO(self._stored(asset))).size, (150, 200))

    def test_the_cap_comes_from_the_setting(self):
        wide = _saved(Image.new('L', (3900, 10)), 'PNG')
        for value, width in ((None, 3840), (0, 3900), (-1, 3900), ('1000', 1000), ('wide', 3840)):
            with self.subTest(value), override_settings(**({} if value is None else {'DLUX_ASSET_MAX_IMAGE_EDGE': value})):
                self.assertEqual(Image.open(clean_asset_upload(_upload(wide, 'wide.png'), 'image')).width, width)

    def test_the_same_picture_twice_is_one_file(self):
        photo = _still('JPEG', (800, 600), orientation=6)
        first, _created = create_managed_asset(_upload(photo), kind='image')
        second, created = create_managed_asset(_upload(photo, 'again.jpg'), kind='image')
        self.assertFalse(created)
        self.assertEqual(first, second)
        # The place in it is another, the picture is the same.
        moved, created = create_managed_asset(_upload(photo.replace(HIDDEN, b'OTHER--PLACE')), kind='image')
        self.assertFalse(created)
        self.assertEqual(first, moved)

    def test_a_stored_file_is_adopted_as_it_is(self):
        data = _still('JPEG', (800, 600), orientation=6)
        name = default_storage.save('old/logo.jpg', ContentFile(data))

        class Stored:
            storage = default_storage

        Stored.name = name
        with override_settings(DLUX_ASSET_MAX_IMAGE_EDGE=200):
            asset = adopt_stored_asset(Stored())
        self.assertEqual(asset.file.name, name)
        self.assertEqual(self._stored(asset), data)

    def test_a_picture_that_cannot_be_read_is_a_form_error(self):
        whole = _still('JPEG', (400, 300))
        half = whole[:len(whole) // 2]
        message = get_strings()['msg_picture_unreadable']
        with self.assertRaisesMessage(ValidationError, message):
            AssetPickerField(kind='image').clean({'upload': _upload(half)})
        form = ManagedImageUploadForm({}, {'file': _upload(half)})
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors['file'], [message])

    def test_a_damaged_header_is_a_form_error_too(self):
        # A wrong checksum is a SyntaxError in Pillow, not an OSError.
        damaged = bytearray(_still('PNG'))
        at = damaged.index(b'IDAT')
        damaged[at + 4 + struct.unpack_from('>I', damaged, at - 4)[0]] ^= 0xFF
        form = ManagedImageUploadForm({}, {'file': _upload(bytes(damaged), 'logo.png')})
        self.assertEqual(form.errors.get('file'), ['The uploaded file is not a valid image.'])

    @override_settings(DLUX_ASSET_MAX_IMAGE_MB=1, DLUX_ASSET_MAX_IMAGE_EDGE=1200)
    def test_the_size_limit_is_for_the_file_as_it_arrives(self):
        # A palette is one byte a pixel; shrunk, the picture has more colours than a palette holds.
        noise = Image.effect_noise((1300, 1000), 60).convert('RGB').quantize(64)
        data = _saved(noise, 'PNG')
        self.assertLess(len(data), 1024 * 1024)
        form = ManagedImageUploadForm({}, {'file': _upload(data, 'map.png')})
        self.assertTrue(form.is_valid(), form.errors)
        asset, _created = create_managed_asset(form.cleaned_data['file'][0], kind='image')
        self.assertGreater(asset.size_bytes, 1024 * 1024)
        # Cleaning a picture first is no way around the limit.
        large = _saved(Image.effect_noise((1100, 1100), 60).convert('RGB'), 'PNG') + bytes(1024 * 1024)
        clean = clean_picture(_upload(large, 'large.png'), 100)
        self.assertLess(clean.size, 1024 * 1024)
        for upload in (_upload(large, 'large.png'), clean):
            with self.assertRaisesMessage(ValidationError, 'size limit'):
                create_managed_asset(upload, kind='image')

    def test_a_heavy_icon_is_refused_before_it_is_decoded(self):
        huge = _saved(Image.new('1', (5000, 5000)), 'PNG')
        icon = b'\0\0\1\0\1\0' + struct.pack('<BBBBHHII', 16, 16, 0, 0, 1, 32, len(huge), 22) + huge
        with patch('PIL.IcoImagePlugin.IcoFile.getimage', side_effect=Reached):
            with self.assertRaises(ValidationError):
                clean_asset_upload(_upload(icon, 'favicon.ico'), 'image')

    def test_too_many_pixels_say_so(self):
        big = _saved(Image.new('1', (10_000, 5_001)), 'PNG')
        with self.assertRaisesMessage(ValidationError, get_strings()['msg_picture_too_large']):
            clean_asset_upload(_upload(big, 'poster.png'), 'image')
        # An upload somebody has read before is read from its start.
        read = _upload(_still('PNG'), 'logo.png')
        read.read()
        self.assertEqual(validate_asset_upload(read, 'image')['width'], 80)
        # More than Pillow itself opens.
        with self.assertRaisesMessage(ValidationError, get_strings()['msg_picture_too_large']):
            clean_asset_upload(_upload(_saved(Image.new('1', (20_000, 9_000)), 'PNG'), 'poster.png'), 'image')

    def test_the_form_hands_over_the_clean_picture(self):
        selection = AssetPickerField(kind='image').clean({'upload': _upload(_still('JPEG'))})
        self.assertIsInstance(selection.upload, CleanPicture)
        self.assertNotIn(HIDDEN, selection.upload.read())

    def test_an_upload_from_a_picker_is_stored_clean(self):
        admin = get_user_model().objects.create_superuser('pictures', 'pictures@example.com', 'pass12345')
        self.client.force_login(admin)
        answer = self.client.post(reverse('managed_asset_picker_upload'), {'file': _upload(_phone_picture(), 'IMG_1.jpg')})
        self.assertEqual(answer.status_code, 200, answer.content)
        asset = ManagedAsset.objects.get(pk=answer.json()['assets'][0]['id'])
        self.assertEqual(asset.mime_type, 'image/jpeg')
        self.assertNotIn(HIDDEN, self._stored(asset))

    def test_only_an_image_picker_tells_the_browser_to_shrink(self):
        with override_settings(DLUX_ASSET_MAX_IMAGE_EDGE=2500):
            image = AssetPickerField(kind='image').widget
            image.set_asset_choices([])
            self.assertIn('data-dlux-picture-edge="2500"', image.render('logo', None, {'id': 'id_logo'}))
            self.assertIn('data-dlux-picture-edge="2500"', str(ManagedImageUploadForm()['file']))
        font = AssetPickerField(kind='font').widget
        font.set_asset_choices([])
        self.assertNotIn('data-dlux-picture-edge', font.render('font', None, {'id': 'id_font'}))


class PortraitForm(forms.ModelForm):
    options = {}

    class Meta:
        model = Portrait
        fields = ['name', 'photo', 'paper']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['photo'].label = 'Portrait photo'
        apply_picture_field(self, 'photo', **self.options)


class GeneratedFormTests(TestCase):
    """The form DjangoLux makes for a model: the picture is stored as it came, but looked at with care."""

    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

    def form(self, upload=None, instance=None, **data):
        form_class = resolve_form_class_for_model(Portrait)
        return form_class({'name': 'Anna', **data}, {'photo': upload} if upload else {}, instance=instance)

    def test_the_file_is_stored_as_it_came(self):
        for data, name, size in (
            (_phone_picture(), 'phone.jpg', None),
            (_still('TIFF', (50, 40)), 'scan.tiff', (50, 40)),
            (_animated('GIF'), 'wave.gif', None),
        ):
            with self.subTest(name=name):
                form = self.form(_upload(data, name))
                self.assertIs(type(form.fields['photo']), CheckedImageField)
                self.assertTrue(form.is_valid(), form.errors)
                photo = form.cleaned_data['photo']
                self.assertEqual(photo.content_type.split('/')[0], 'image')
                if size:
                    self.assertEqual(photo.image.size, size)
                saved = form.save()
                with saved.photo.open() as stored:
                    self.assertEqual(stored.read(), data)

    def test_pillow_sees_only_what_draws_the_picture(self):
        data = _phone_picture()
        real, seen = Image.open, []
        with patch('PIL.Image.open', side_effect=lambda file, *args, **options: (
                seen.append(file.getvalue()), real(file, *args, **options))[1]):
            self.assertTrue(self.form(_upload(data)).is_valid())
        self.assertEqual(len(seen), 1)
        self.assertNotIn(b'Exif', seen[0])
        self.assertIn(b'Exif', data)

    def test_what_is_no_picture_is_refused_in_words(self):
        for data in (b'%PDF-1.7', b'', _still('PNG')[:60], b'P6 9 9 255 ' + b'x' * 243):
            form = self.form(_upload(data, 'photo.png'))
            self.assertFalse(form.is_valid())
            self.assertEqual(list(form.errors), ['photo'])

    def test_a_large_upload_on_disk_and_a_save_without_a_new_one(self):
        data = _still('JPEG')
        upload = TemporaryUploadedFile('photo.jpg', 'image/jpeg', len(data), None)
        upload.write(data)
        upload.seek(0)
        form = self.form(upload)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        name = saved.photo.name
        with patch('dlux.utils.image_fields.check_picture', side_effect=AssertionError('read again')):
            form = self.form(instance=saved, name='Bea')
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.save().photo.name, name)

    def test_a_field_of_the_projects_own_class_stays(self):
        class OwnField(forms.ImageField):
            pass

        class PortraitForm(forms.ModelForm):
            photo = OwnField(required=False)
            paper = PictureField(required=False)

            class Meta:
                model = Portrait
                fields = ['name', 'photo', 'paper']

        with patch.object(Portrait, 'get_form_class', staticmethod(lambda: PortraitForm), create=True):
            form = resolve_form_class_for_model(Portrait)()
        self.assertEqual((type(form.fields['photo']), type(form.fields['paper'])), (OwnField, PictureField))


class PictureFieldTests(TestCase):
    def setUp(self):
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

    def _form(self, form_class=PortraitForm, instance=None, data=None, **files):
        return form_class({'name': 'Someone', **(data or {})}, files, instance=instance)

    def _save(self, *args, **kwargs):
        form = self._form(*args, **kwargs)
        self.assertTrue(form.is_valid(), form.errors)
        return Portrait.all_objects.get(pk=form.save().pk)

    def _read(self, stored):
        with stored.open('rb') as handle:
            return handle.read()

    def _with(self, **options):
        return type('PortraitForm', (PortraitForm,), {'options': options})

    def test_the_field_stores_a_clean_picture(self):
        portrait = self._save(photo=_upload(_still('JPEG', (2400, 1800), orientation=6), 'IMG_1.jpg'))
        raw = self._read(portrait.photo)
        self.assertEqual(Image.open(io.BytesIO(raw)).size, (1200, 1600))
        self.assertNotIn(HIDDEN, raw)
        self.assertEqual(portrait.photo.name, 'portraits/IMG_1.jpg')

    def test_a_field_without_the_option_stores_what_it_is_given(self):
        data = _still('JPEG', (2400, 1800), orientation=6)
        portrait = self._save(paper=_upload(data, 'evidence.jpg'))
        self.assertEqual(self._read(portrait.paper), data)

    def test_a_large_upload_kept_on_disk_is_cleaned_too(self):
        upload = TemporaryUploadedFile('IMG_1.jpg', 'image/jpeg', 0, None)
        upload.write(_still('JPEG', orientation=6))
        upload.size = upload.tell()
        upload.seek(0)
        self.assertNotIn(HIDDEN, self._read(self._save(photo=upload).photo))

    def test_the_stored_picture_is_not_touched_by_a_later_save(self):
        data = _still('JPEG', (2400, 1800), orientation=6)
        portrait = Portrait.objects.create(name='Old', photo=ContentFile(data, 'old.jpg'))
        name = portrait.photo.name
        saved = self._save(instance=portrait)
        self.assertEqual((saved.photo.name, self._read(saved.photo)), (name, data))

    def test_an_unreadable_picture_is_a_field_error(self):
        form = self._form(photo=_upload(_still('JPEG', (400, 300))[:2000], 'IMG_1.jpg'))
        self.assertEqual(form.errors.get('photo'), [get_strings()['msg_picture_unreadable']])
        # An image field takes a TIFF, but what it hides cannot be taken out.
        form = self._form(photo=_upload(_saved(_image(), 'TIFF'), 'scan.tiff'))
        self.assertEqual(form.errors.get('photo'), [get_strings()['msg_picture_unreadable']])

    def test_the_card_shows_the_picture_and_the_browser_shrinks_it(self):
        html = str(self._form(self._with(max_edge=900))['photo'])
        self.assertIn('data-dlux-picture-edge="900"', html)
        self.assertIn('data-field-label="Portrait photo"', html)
        self.assertIn('accept="image/jpeg,image/png,image/webp,image/gif"', html)
        self.assertNotIn('data-dlux-picture-edge', str(DluxCard()['file']))

    def test_the_original_is_kept_in_private(self):
        data = _still('JPEG', (2400, 1800), orientation=6)
        form_class = self._with(original='photo_original')
        portrait = self._save(form_class, photo=_upload(data, 'IMG_1.JPG'))
        self.assertNotIn(HIDDEN, self._read(portrait.photo))
        self.assertEqual(self._read(portrait.photo_original), data)
        self.assertRegex(portrait.photo_original.name,
                         r'^dlux/assets/private/originals/document_files_app\.portrait/[0-9a-f]{32}\.jpg$')
        # The browser must not touch what has to arrive as it is.
        self.assertIn('data-dlux-picture-edge="0"', str(self._form(form_class)['photo']))

        kept, kept_name = self._read(portrait.photo_original), portrait.photo_original.name
        portrait = self._save(form_class, instance=portrait)
        self.assertEqual(portrait.photo_original.name, kept_name)

        portrait = self._save(form_class, instance=portrait, data={'photo-clear': 'on'})
        self.assertFalse(portrait.photo or portrait.photo_original)
        with default_storage.open(kept_name) as handle:
            self.assertEqual(handle.read(), kept)

    def test_a_large_file_that_is_no_picture_is_kept_twice(self):
        class PaperForm(PortraitForm):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                apply_picture_field(self, 'paper', original='photo_original')

        upload = TemporaryUploadedFile('letter.pdf', 'application/pdf', 0, None)
        upload.write(b'%PDF-1.4 ' + HIDDEN)
        upload.size = upload.tell()
        upload.seek(0)
        portrait = self._save(PaperForm, paper=upload)
        for stored in (portrait.paper, portrait.photo_original):
            self.assertEqual(self._read(stored), b'%PDF-1.4 ' + HIDDEN)
        self.assertNotEqual(portrait.paper.name, portrait.photo_original.name)

    def test_a_field_that_is_only_shown_changes_nothing(self):
        class ShownForm(PortraitForm):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.fields['photo'].disabled = True

        raw = _still('JPEG', (2400, 1800), orientation=6)
        portrait = self._save(self._with(original='photo_original'), photo=_upload(raw, 'IMG_1.jpg'))
        old = Portrait.objects.create(name='Old', photo=ContentFile(raw, 'old.jpg'))
        for record, options in ((portrait, {'original': 'photo_original'}), (portrait, {}), (old, {'original': 'photo_original'})):
            names = record.photo.name, record.photo_original.name
            shown = type('ShownForm', (ShownForm,), {'options': options})
            saved = self._save(shown, instance=record, data={'name': 'Renamed'}, photo=_upload(_still('PNG'), 'other.png'))
            self.assertEqual((saved.name, saved.photo.name, saved.photo_original.name), ('Renamed', *names))
        self.assertEqual(self._read(old.photo), raw)

    def test_asking_again_keeps_the_original(self):
        class TwiceForm(PortraitForm):
            options = {'original': 'photo_original'}

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                apply_picture_field(self, 'photo', max_edge=900)

        form = self._form(TwiceForm)
        self.assertEqual(form.fields['photo'].max_edge, 900)
        self.assertIn('data-dlux-picture-edge="0"', str(form['photo']))

    def test_the_automatic_table_leaves_the_original_out(self):
        columns = _build_generic_table_class(Portrait).base_columns
        self.assertIn('photo', columns)
        self.assertNotIn('photo_original', columns)

    def test_a_clean_method_finds_the_picture_as_django_leaves_it(self):
        form = self._form(photo=_upload(_still('PNG', (900, 600)), 'IMG_1.png'))
        self.assertTrue(form.is_valid(), form.errors)
        photo = form.cleaned_data['photo']
        self.assertEqual((photo.image.size, photo.content_type), ((900, 600), 'image/png'))

    def test_a_field_for_several_files_cannot_ask(self):
        class ManyInput(DluxFileInput):
            allow_multiple_selected = True

        class ManyForm(forms.Form):
            photos = forms.FileField(widget=ManyInput)

        with self.assertRaisesMessage(ImproperlyConfigured, 'takes several files'):
            apply_picture_field(ManyForm(), 'photos')

    def test_nobody_gets_the_original_from_media(self):
        admin = get_user_model().objects.create_superuser('pictures', 'pictures@example.com', 'pass12345')
        portrait = self._save(self._with(original='photo_original'), photo=_upload(_still('JPEG')))
        request = SimpleNamespace(user=admin)
        self.assertTrue(media_decision(request, portrait.photo.name))
        self.assertFalse(media_decision(request, portrait.photo_original.name))

    def test_a_refused_picture_leaves_the_original_alone(self):
        form_class = self._with(original='photo_original')
        portrait = self._save(form_class, photo=_upload(_still('JPEG')))
        form = self._form(form_class, instance=portrait, photo=_upload(_still('JPEG', (400, 300))[:2000], 'IMG_2.jpg'))
        self.assertFalse(form.is_valid())
        self.assertTrue(portrait.photo_original._committed)

    def test_what_downloads_a_record_by_itself_leaves_the_original_out(self):
        from dlux.fetcher import fetch_file
        from dlux.reports.archive import write_backup_zip
        from dlux.utils.archive import stream_model_into_zip
        from dlux.utils.crud import _build_generic_detail_context

        admin = get_user_model().objects.create_superuser('pictures', 'pictures@example.com', 'pass12345')
        portrait = self._save(self._with(original='photo_original'), photo=_upload(_still('JPEG'), 'IMG_1.jpg'))
        request = RequestFactory().get('/')
        request.user = admin

        answer = b''.join(fetch_file(request, portrait))
        self.assertEqual(answer, self._read(portrait.photo))
        # A view of the project may ask for it.
        self.assertIn(HIDDEN, b''.join(fetch_file(request, portrait, file_type='photo_original')))

        rows, new = (_build_generic_detail_context(record, request) for record in (portrait, Portrait(name='New')))
        for found in (rows, new):
            self.assertFalse([row['label'] for row in found if 'original' in str(row['label']).lower()])
        links = [str(row['value']) for row in rows]
        self.assertTrue(any(portrait.photo.name in link for link in links))
        self.assertFalse(any('originals' in link for link in links))

        # The backup has to restore it, the reports archive is read by people.
        backup = io.BytesIO()
        with zipfile.ZipFile(backup, 'w') as archive:
            stream_model_into_zip(archive, Portrait, Portrait.all_objects.all(), {'models': [], 'files': [], 'missing_files': []})
        self.assertTrue(any('/photo_original/' in name for name in zipfile.ZipFile(backup).namelist()))
        report = io.BytesIO()
        write_backup_zip(admin, report)
        names = [name for name in zipfile.ZipFile(report).namelist() if '/portrait/' in name]
        self.assertTrue(any('/photo/' in name for name in names), names)
        self.assertFalse(any('/photo_original/' in name for name in names), names)

    def test_the_name_of_an_original_fits_any_file_field(self):
        for label, name in (('app.portrait', 'IMG_1.JPEG'), ('a_long_application.averylongmodelnameindeed' * 2, 'IMG.jpeg'),
                            ('app.portrait', 'a.' + 'x' * 40)):
            path = original_picture_upload_to(SimpleNamespace(_meta=SimpleNamespace(label_lower=label)), name)
            self.assertLessEqual(len(path), 100)
            self.assertRegex(path, r'/[0-9a-f]{32}(\.jpeg)?$')

    def test_a_storage_of_its_own_does_not_hide_an_open_folder(self):
        field = Portrait._meta.get_field('public_copy')
        media = Path(default_storage.path(''))
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        cases = [
            (FileSystemStorage(), 'portraits/', False), (storages['default'], 'portraits/', False),
            (FileSystemStorage(), 'dlux/assets/private/raw/', True), (FileSystemStorage(), original_picture_upload_to, True),
            (FileSystemStorage(media / 'public'), original_picture_upload_to, False),
            (FileSystemStorage(media / 'dlux/assets/private'), 'raw/', True),
            (FileSystemStorage(outside.name), 'portraits/', True),
            (FileSystemStorage(media.parent), f'{media.name}/portraits/', False),
            (FileSystemStorage(media.parent), f'{media.name}/dlux/assets/private/raw/', True),
            (FileSystemStorage(media.parent), 'elsewhere/', True),
            (FileSystemStorage(media.parent), lambda instance, name: f'{media.name}/portraits/{name}', False),
            (FileSystemStorage(media / 'dlux/assets/private'), lambda instance, name: name, True),
            (default_storage, lambda instance, name: f'dlux/assets/private/{name}', False),
        ]
        for storage, folder, allowed in cases:
            with self.subTest(getattr(storage, 'location', ''), folder=folder), \
                    patch.object(field, 'storage', storage), patch.object(field, 'upload_to', folder):
                if allowed:
                    self._form(self._with(original='public_copy'))
                else:
                    with self.assertRaises(ImproperlyConfigured):
                        self._form(self._with(original='public_copy'))
        # The proxy serves the public folder without asking, whatever the project lists.
        with override_settings(DLUX_APP_ONLY_MEDIA=['public/raw/']), patch.object(field, 'upload_to', 'public/raw/'):
            with self.assertRaises(ImproperlyConfigured):
                self._form(self._with(original='public_copy'))

    def test_an_original_anyone_could_open_is_refused(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'original_picture_upload_to'):
            self._form(self._with(original='public_copy'))
        for name in ('name', 'nothing'):
            with self.subTest(name), self.assertRaises(Exception):
                self._form(self._with(original=name))
        with override_settings(DLUX_APP_ONLY_MEDIA=['portraits/']):
            self._form(self._with(original='public_copy'))

    def test_a_file_field_cleans_pictures_and_leaves_other_files(self):
        class PaperForm(PortraitForm):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                apply_document_file_fields(self)
                apply_picture_field(self, 'paper', max_edge=0)

        pdf = b'%PDF-1.4 ' + HIDDEN
        self.assertEqual(self._read(self._save(PaperForm, paper=_upload(pdf, 'letter.pdf')).paper), pdf)
        photo = _still('JPEG', (2400, 1800))
        raw = self._read(self._save(PaperForm, paper=_upload(photo, 'letter.jpg')).paper)
        self.assertNotIn(HIDDEN, raw)
        self.assertEqual(_frames(raw), _frames(photo))
        # Neither a new name nor a format that cannot be cleaned gets a place past it.
        self.assertNotIn(HIDDEN, self._read(self._save(PaperForm, paper=_upload(photo, 'letter.bin')).paper))
        heif, photoshop = b'\0\0\0\x18ftypheic' + HIDDEN, b'8BPS\0\1' + bytes(6) + struct.pack('>HIIHH', 3, 2, 2, 8, 3) + bytes(26)
        for name, data in (
            ('photo.heic', heif), ('photo.HIF', heif), ('photo', heif), ('photo.dng', HIDDEN), ('photo.jxl', HIDDEN),
            ('photo.bin', b'\0\0\0\x0cJXL \r\n\x87\n' + HIDDEN), ('art.psd', photoshop), ('art.bin', photoshop),
            ('scan.bin', _saved(_image(), 'TIFF')), ('scan.bin', _saved(_image(), 'BMP')),
            *((f'photo{suffix}', HIDDEN) for suffix in ('.raf', '.RW2', '.orf', '.arw', '.nef', '.cr2', '.cr3', '.x3f')),
            *(('photo.bin', head + bytes(20) + HIDDEN) for head in (
                b'FUJIFILMCCD-RAW ', b'IIU\0', b'IIRO', b'FOVb', b'\0MRM', b'\0\0\0\x18ftypcrx ')),
        ):
            with self.subTest(name):
                self.assertIn('paper', self._form(PaperForm, paper=_upload(data, name)).errors)
        self.assertIn('paper', self._form(PaperForm, paper=_upload(b'<html><script></script></html>', 'page.html')).errors)

    def test_a_file_that_only_looks_like_a_picture_is_none(self):
        # Pillow stumbles over the first, and the second is a video.
        mac_font = b'\0\0\1\0' + struct.pack('>III', 0x5F000, 0x5EF00, 0x32) + bytes(240)
        for data in (mac_font, b'BMW contract list\n' * 5, b'\0\0\0\x18ftypisom' + HIDDEN, b'\0\0\0\x14ftypqt  ' + HIDDEN, b'', b'x'):
            with self.subTest(data[:20]):
                notes = _upload(data, 'notes.bin')
                self.assertFalse(is_picture(notes))
                self.assertEqual(notes.tell(), 0)
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            self.assertTrue(is_picture(_upload(_saved(Image.new('1', (20_000, 9_000)), 'PNG'), 'huge.bin')))
        # A file the walker refuses is a picture still, so it is refused instead of stored.
        self.assertTrue(is_picture(_upload(_many_scans(60), 'photo.bin')))
        # Without the library of one format the others are still known.
        with patch.dict(Image.OPEN):
            Image.OPEN.pop('AVIF', None)
            self.assertEqual(redraw_picture(_upload(_saved(_image(), 'TIFF'), 'scan.tif'), 20).name, 'scan.webp')

    def test_a_long_video_is_not_read_to_see_that_it_is_no_picture(self):
        class Counted(io.BytesIO):
            most = 0

            def read(self, size=-1):
                found = super().read(size)
                self.most = max(self.most, len(found))
                return found

        for head in (b'\0\0\0\x18ftypisom', b'RIFF\0\0\x40\0AVI LIST', b'%PDF-1.7\n', b'PK\3\4'):
            with self.subTest(head):
                video = Counted(head + bytes(4 * 1024 * 1024))
                video.name = 'holiday.mp4'
                self.assertFalse(is_picture(video))
                self.assertLess(video.most, 64 * 1024)

    def test_an_image_field_refuses_every_format_it_cannot_clean(self):
        form = self._form(photo=_upload(_saved(_image(), 'PPM'), 'photo.ppm'))
        self.assertEqual(form.errors.get('photo'), [get_strings()['msg_picture_unreadable']])

    def test_too_many_pixels_say_so_on_the_field(self):
        big = _upload(_saved(Image.new('1', (10_000, 5_001)), 'PNG'), 'poster.png')
        self.assertEqual(self._form(photo=big).errors.get('photo'), [get_strings()['msg_picture_too_large']])

    def test_what_the_form_set_on_the_field_stays(self):
        class OwnInput(DluxFileInput):
            def get_context(self, name, value, attrs):
                context = super().get_context(name, value, attrs)
                context['widget']['file_url'] = '/own/photo/'
                return context

        def form(widget, label='Portrait photo', **options):
            class OwnForm(PortraitForm):
                class Meta(PortraitForm.Meta):
                    fields = ['name', 'photo', 'photo_original']
                    widgets = {'photo': widget}

                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    self.fields['photo'].label = label

            OwnForm.options = options
            return self._form(OwnForm, instance=Portrait(name='Old', photo='portraits/a.png'))

        own = form(OwnInput(field_label='On the card', show_scan=True, attrs={'accept': 'image/png'}), label='')
        html = str(own['photo'])
        self.assertIn('/own/photo/', html)
        self.assertIn('data-field-label="On the card"', html)
        self.assertIn('accept="image/png"', html)
        self.assertIn('data-dlux-picture-edge="1600"', html)
        self.assertTrue(own.fields['photo'].widget.show_scan)
        self.assertIn('data-field-label="Portrait photo"', str(form(forms.ClearableFileInput())['photo']))

        # The original is no field of the form, or a browser could send its own.
        kept = form(forms.ClearableFileInput(), original='photo_original')
        self.assertNotIn('photo_original', kept.fields)

    def test_a_required_photo_has_no_clear_button(self):
        class RequiredForm(PortraitForm):
            def __init__(self, *args, **kwargs):
                self.base_fields['photo'].required = True
                super().__init__(*args, **kwargs)

        try:
            form = self._form(RequiredForm)
            self.assertTrue(form.fields['photo'].widget.is_required)
        finally:
            RequiredForm.base_fields['photo'].required = False

    def test_a_declared_field_reads_its_label_when_it_is_drawn(self):
        class DeclaredForm(forms.Form):
            photo = PictureField(label=lazy(lambda: names.pop(0), str)())
            other = PictureField()

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.fields['other'].label = 'Set in init'

        names = ['الصورة'] * 6
        form = DeclaredForm()
        self.assertIn('data-field-label="الصورة"', str(form['photo']))
        self.assertIn('data-field-label="Set in init"', str(form['other']))

    def test_a_declared_field_does_the_same(self):
        class DeclaredForm(forms.Form):
            photo = PictureField(max_edge=300, label='Photo', required=False)

        form = DeclaredForm({}, {'photo': _upload(_still('PNG', (900, 600)), 'IMG_1.png')})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(Image.open(form.cleaned_data['photo']).size, (300, 200))
        self.assertIn('data-dlux-picture-edge="300"', str(form['photo']))
        self.assertIn('data-field-label="Photo"', str(form['photo']))
        self.assertIsNone(DeclaredForm({}, {}).fields['photo'].clean(None))

    def test_one_form_does_not_change_the_next(self):
        self._form(self._with(max_edge=100))
        self.assertIs(type(PortraitForm.base_fields['photo']), forms.ImageField)
        self.assertEqual(self._form().fields['photo'].max_edge, 1600)

    def test_only_a_file_field_can_ask(self):
        form = self._form()
        with self.assertRaises(ImproperlyConfigured):
            apply_picture_field(form, 'name')


class DluxCard(forms.Form):
    file = forms.FileField(widget=DluxFileInput)
