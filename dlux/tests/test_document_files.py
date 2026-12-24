import struct
from io import BytesIO
from unittest import skipUnless
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from PIL import Image, ImageOps

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:
    PdfReader = PdfWriter = None

from dlux.files import (
    accept_attribute, detect_file_type, get_file_type, register_file_type, to_pdf_bytes, validate_upload,
)
from dlux.files.types import DEFAULT_DPI, image_to_pdf
from dlux.utils.images import redraw_picture


def image_bytes(fmt, size=(300, 150), mode='RGB', dpi=None, frames=1, exif_orientation=None):
    image = Image.new(mode, size, 'red' if mode != 'RGBA' else (255, 0, 0, 0))
    output = BytesIO()
    kwargs = {}
    if dpi:
        kwargs['dpi'] = (dpi, dpi)
    if frames > 1:
        kwargs.update(save_all=True, append_images=[Image.new(mode, (size[1], size[0]), 'blue') for _ in range(frames - 1)])
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kwargs['exif'] = exif
    image.save(output, format=fmt, **kwargs)
    return output.getvalue()


def pdf_bytes(sizes):
    writer = PdfWriter()
    for width, height in sizes:
        writer.add_blank_page(width=width, height=height)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def page_sizes(data):
    pages = PdfReader(BytesIO(data)).pages
    return [(round(float(page.mediabox.width)), round(float(page.mediabox.height)), page.rotation) for page in pages]


class FileTypeRegistryTests(SimpleTestCase):
    def test_builtin_kinds_and_accept_attribute(self):
        self.assertEqual(get_file_type('pdf').extensions, ('.pdf',))
        self.assertEqual(get_file_type('image').extensions, ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.webp'))
        attribute = accept_attribute()
        for value in ('application/pdf', '.pdf', 'image/webp', '.tiff'):
            self.assertIn(value, attribute)
        self.assertEqual(accept_attribute(('pdf',)), 'application/pdf,.pdf')

    def test_content_decides_not_the_name(self):
        self.assertEqual(detect_file_type(pdf_bytes([(100, 100)]), 'scan.pdf').name, 'pdf')
        for fmt, name in (('JPEG', 'a.jpg'), ('JPEG', 'a.jpeg'), ('PNG', 'a.png'), ('TIFF', 'a.tif'), ('TIFF', 'a.tiff'), ('WEBP', 'a.webp')):
            with self.subTest(name=name):
                self.assertEqual(detect_file_type(image_bytes(fmt), name).name, 'image')
        with self.assertRaisesRegex(ValueError, 'damaged'):
            detect_file_type(image_bytes('PNG'), 'renamed.pdf')
        with self.assertRaisesRegex(ValueError, 'damaged'):
            detect_file_type(pdf_bytes([(100, 100)]), 'renamed.png')
        with self.assertRaisesRegex(ValueError, 'damaged'):
            detect_file_type(b'not an image at all', 'broken.jpg')
        with self.assertRaisesRegex(ValueError, 'not accepted'):
            detect_file_type(b'GIF89a', 'animation.gif')
        with self.assertRaisesRegex(ValueError, 'not accepted'):
            detect_file_type(image_bytes('PNG'), 'photo.png', accept=('pdf',))

    def test_validate_upload_raises_validation_error_and_rewinds(self):
        upload = SimpleUploadedFile('photo.png', image_bytes('PNG'))
        self.assertEqual(validate_upload(upload).name, 'image')
        self.assertEqual(upload.read(4), b'\x89PNG')
        with self.assertRaises(ValidationError):
            validate_upload(SimpleUploadedFile('fake.pdf', b'hello'))
        with self.assertRaises(ValidationError):
            validate_upload(SimpleUploadedFile('big.png', image_bytes('PNG')), limit=10)

    def test_projects_register_their_own_kinds(self):
        register_file_type('text', extensions=['txt'], sniff=lambda data: data.isascii(), label='Text')
        self.addCleanup(lambda: __import__('dlux.files', fromlist=['_registry'])._registry.pop('text'))
        self.assertEqual(detect_file_type(b'plain', 'notes.TXT', accept=('text',)).name, 'text')
        with self.assertRaisesRegex(ValueError, 'cannot be turned into PDF'):
            to_pdf_bytes(b'plain', 'notes.txt', accept=('text',))
        with self.assertRaises(LookupError):
            get_file_type('missing')


@skipUnless(PdfReader, 'Install django-lux[pdf] to test page conversion.')
class ImagePageTests(SimpleTestCase):
    def test_each_format_becomes_a_page_at_its_own_size(self):
        for fmt in ('JPEG', 'PNG', 'TIFF', 'WEBP'):
            with self.subTest(fmt=fmt):
                data = to_pdf_bytes(image_bytes(fmt, size=(300, 150), dpi=150), f'a.{fmt.lower()}')
                self.assertEqual(page_sizes(data), [(144, 72, 0)])

    def test_missing_or_absurd_dpi_falls_back(self):
        width = round(300 / DEFAULT_DPI * 72)
        self.assertEqual(page_sizes(to_pdf_bytes(image_bytes('PNG'), 'a.png'))[0][0], width)
        self.assertEqual(page_sizes(to_pdf_bytes(image_bytes('PNG', dpi=5000), 'a.png'))[0][0], width)

    def test_multipage_tiff_gives_one_page_per_frame(self):
        self.assertEqual(len(page_sizes(to_pdf_bytes(image_bytes('TIFF', frames=3), 'scan.tiff'))), 3)

    def test_exif_orientation_and_transparency_are_applied(self):
        # An untouched JPEG keeps its pixels; the EXIF turn becomes the page rotation.
        upright = page_sizes(to_pdf_bytes(image_bytes('JPEG', size=(300, 150), dpi=72, exif_orientation=6), 'phone.jpg'))
        self.assertEqual(upright, [(300, 150, 90)])
        mirrored = page_sizes(to_pdf_bytes(image_bytes('PNG', size=(300, 150), dpi=72, exif_orientation=6), 'turned.png'))
        self.assertEqual(mirrored, [(150, 300, 0)])
        self.assertEqual(len(page_sizes(to_pdf_bytes(image_bytes('PNG', mode='RGBA'), 'logo.png'))), 1)

    def test_jpeg_is_embedded_byte_for_byte(self):
        original = image_bytes('JPEG', size=(320, 200), dpi=200)
        page = PdfReader(BytesIO(to_pdf_bytes(original, 'photo.jpg'))).pages[0]
        xobject = page['/Resources']['/XObject']['/Im0'].get_object()
        self.assertEqual(xobject['/Filter'], '/DCTDecode')
        self.assertEqual(xobject._data, original)

    def test_only_the_picture_of_a_phone_jpeg_goes_into_the_page(self):
        def photo(size):
            exif = Image.Exif()
            exif[0x0112], exif[0x010F] = 6, 'HIDDEN-PLACE'
            buffer = BytesIO()
            Image.linear_gradient('L').resize(size).convert('RGB').save(buffer, 'JPEG', exif=exif, comment=b'HIDDEN-PLACE')
            return buffer.getvalue()

        main, extra = photo((300, 150)), photo((60, 30))
        two = BytesIO()
        Image.open(BytesIO(main)).save(two, 'MPO', save_all=True, append_images=[Image.open(BytesIO(extra))],
                                       exif=Image.open(BytesIO(main)).info['exif'])
        self.assertEqual(Image.open(BytesIO(two.getvalue())).format, 'MPO')
        for label, data in (('one picture', main), ('two pictures', two.getvalue())):
            with self.subTest(label):
                self.assertIn(b'HIDDEN-PLACE', data)
                pdf = to_pdf_bytes(data, 'IMG_1.jpg', accept=['image'])
                page = PdfReader(BytesIO(pdf)).pages[0]
                stored = page['/Resources']['/XObject']['/Im0'].get_object()
                self.assertEqual((stored['/Filter'], page.rotation), ('/DCTDecode', 90))
                self.assertNotIn(b'HIDDEN-PLACE', stored._data)
                self.assertEqual(stored._data.count(b'\xff\xd8'), 1)
                self.assertEqual(Image.open(BytesIO(stored._data)).tobytes(), Image.open(BytesIO(data)).tobytes())

    def test_a_mirrored_jpeg_is_redrawn_upright(self):
        for orientation in (2, 4, 5, 7):
            with self.subTest(orientation):
                data = image_bytes('JPEG', exif_orientation=orientation)
                page = PdfReader(BytesIO(to_pdf_bytes(data, 'mirror.jpg'))).pages[0]
                stored = page['/Resources']['/XObject']['/Im0'].get_object()
                self.assertEqual((stored['/Filter'], page.rotation), ('/FlateDecode', 0))
                self.assertEqual(stored.get_data(), ImageOps.exif_transpose(Image.open(BytesIO(data))).tobytes())

    def test_a_jpeg_in_too_many_passes_is_not_decoded(self):
        for mode in ('RGB', 'CMYK'):
            buffer = BytesIO()
            Image.new(mode, (64, 48)).save(buffer, 'JPEG', progressive=True)
            data = buffer.getvalue()
            self.assertTrue(to_pdf_bytes(data, 'print.jpg'))
            scan = data[data.rindex(b'\xff\xda'):-2]
            with self.assertRaises(ValueError):
                to_pdf_bytes(data[:-2] + scan * 60 + data[-2:], 'print.jpg')

    def test_stray_bytes_in_a_jpeg_stay_out_of_the_page(self):
        original = image_bytes('JPEG', size=(320, 200))
        odd = original[:2] + b'\xff\0' + original[2:]
        stored = PdfReader(BytesIO(to_pdf_bytes(odd, 'odd.jpg'))).pages[0]['/Resources']['/XObject']['/Im0'].get_object()
        self.assertEqual(stored['/Filter'], '/DCTDecode')
        self.assertEqual(Image.open(BytesIO(stored._data)).tobytes(), Image.open(BytesIO(original)).tobytes())

    def test_a_scan_with_16_bits_keeps_its_greys(self):
        deep = Image.new('I;16', (100, 50))
        for x in range(100):
            for y in range(50):
                deep.putpixel((x, y), x * 65535 // 99)
        for fmt in ('PNG', 'TIFF'):
            with self.subTest(fmt):
                buffer = BytesIO()
                deep.save(buffer, fmt)
                page = PdfReader(BytesIO(to_pdf_bytes(buffer.getvalue(), 'xray.png'))).pages[0]
                greys = page['/Resources']['/XObject']['/Im0'].get_object().get_data()
                self.assertEqual(len(greys), 5000)
                for x in (0, 25, 50, 99):
                    self.assertAlmostEqual(greys[x], x * 255 / 99, delta=1.5)

    def test_a_scan_with_12_bits_keeps_its_greys(self):
        greys = [x * 4095 // 99 for x in range(100)]
        row = int(''.join(f'{grey:012b}' for grey in greys), 2).to_bytes(150, 'big')
        fields = ((256, 100), (257, 50), (258, 12), (259, 1), (262, 1), (273, 122), (277, 1), (278, 50), (279, 7500))
        scan = (b'II*\0' + struct.pack('<IH', 8, len(fields)) + b''.join(struct.pack('<HHII', tag, 4, 1, value) for tag, value in fields)
                + bytes(4) + row * 50)
        page = PdfReader(BytesIO(to_pdf_bytes(scan, 'xray.tif'))).pages[0]
        drawn = page['/Resources']['/XObject']['/Im0'].get_object().get_data()
        photo = Image.open(redraw_picture(SimpleUploadedFile('xray.tif', scan), 100)).convert('L')
        self.assertEqual(len(drawn), 5000)
        for x in (0, 25, 50, 99):
            self.assertAlmostEqual(drawn[4900 + x], x * 255 / 99, delta=1.5)
            self.assertAlmostEqual(photo.getpixel((x, 25)), x * 255 / 99, delta=8)

    def test_the_grey_or_colour_that_is_see_through_becomes_white(self):
        for mode, clear, other in (('L', 90, 200), ('RGB', (90, 10, 10), (200, 20, 20)), ('I;16', 90 * 257, 200 * 257)):
            with self.subTest(mode):
                image = Image.new(mode, (40, 20), clear)
                image.paste(other, (20, 0, 40, 20))
                buffer = BytesIO()
                image.save(buffer, 'PNG', transparency=clear)
                page = PdfReader(BytesIO(to_pdf_bytes(buffer.getvalue(), 'stamp.png'))).pages[0]
                stream = page['/Resources']['/XObject']['/Im0'].get_object()
                drawn = stream.get_data()
                self.assertEqual((stream['/ColorSpace'], len(drawn)), ('/DeviceRGB', 40 * 20 * 3))
                self.assertEqual((drawn[:3], drawn[60:63]), (b'\xff' * 3, bytes(other) if mode == 'RGB' else bytes([200] * 3)))

    def test_a_picture_that_needs_much_memory_has_a_lower_limit(self):
        with patch.dict('dlux.utils.images.MAX_PIXELS', WEBP=1000, JPEG=1000):
            for fmt, mode, size, taken in (
                ('WEBP', 'RGBA', (40, 25), True), ('WEBP', 'RGBA', (40, 26), False),
                ('JPEG', 'CMYK', (25, 20), True), ('JPEG', 'CMYK', (26, 20), False), ('JPEG', 'RGB', (400, 200), True),
            ):
                with self.subTest(fmt, mode=mode, size=size):
                    data = image_bytes(fmt, size=size, mode=mode)
                    if taken:
                        self.assertTrue(image_to_pdf(data))
                    else:
                        with self.assertRaises(ValueError):
                            image_to_pdf(data)

    def test_a_note_that_cannot_be_read_is_no_reason_to_refuse_the_image(self):
        note = b'Exif\0\0MM\0*\0\0\0\x08\0\1' + struct.pack('>HHI4s', 0x011A, 2, 4, b'odd\0') + bytes(4)
        for fmt, mode in (('PNG', 'RGB'), ('WEBP', 'RGB'), ('JPEG', 'CMYK'), ('JPEG', 'RGB')):
            for exif in (note, b'Exif\0\0MM'):
                with self.subTest(fmt, mode=mode, exif=exif):
                    buffer = BytesIO()
                    Image.new(mode, (60, 40)).save(buffer, fmt, exif=exif)
                    self.assertEqual(len(PdfReader(BytesIO(to_pdf_bytes(buffer.getvalue(), 'odd.png'))).pages), 1)

    def test_an_image_that_could_unpack_without_end_is_an_ordinary_error(self):
        buffer = BytesIO()
        Image.new('1', (10_000, 10_000)).save(buffer, 'PNG')
        with self.assertRaisesMessage(ValueError, 'could not be read'):
            image_to_pdf(buffer.getvalue())

    def test_the_page_is_as_large_as_the_camera_says(self):
        def width(**options):
            buffer = BytesIO()
            Image.new('RGB', (600, 300)).save(buffer, 'JPEG', **options)
            data = buffer.getvalue()
            data = data[:2] + data[4 + int.from_bytes(data[4:6], 'big'):]  # without the header that has a number of its own
            return float(PdfReader(BytesIO(to_pdf_bytes(data, 'IMG_1.jpg'))).pages[0].mediabox.width)

        exif = Image.Exif()
        self.assertAlmostEqual(width(), 600 * 72 / 150, places=1)
        exif[0x0112] = 1
        self.assertAlmostEqual(width(exif=exif), 600, places=1)
        exif[0x011A], exif[0x0128] = 300.0, 2
        self.assertAlmostEqual(width(exif=exif), 600 * 72 / 300, places=1)
        exif[0x011A], exif[0x0128] = 100.0, 3
        self.assertAlmostEqual(width(exif=exif), 600 * 72 / 254, places=1)

    def test_a_file_of_another_kind_is_not_opened(self):
        dds = b'DDS ' + struct.pack('<7I', 124, 0x1007, 16, 16, 0, 0, 0) + bytes(44) + struct.pack('<8I', 32, 0x80000000, 0, 0, 0, 0, 0, 0) + bytes(20)
        with self.assertRaisesMessage(ValueError, 'damaged'):
            detect_file_type(dds, 'logo.png')

    def test_other_images_keep_every_pixel(self):
        noisy = Image.effect_noise((120, 80), 64).convert('RGB')
        for fmt in ('PNG', 'TIFF', 'WEBP'):
            with self.subTest(fmt=fmt):
                buffer = BytesIO()
                noisy.save(buffer, format=fmt, **({'lossless': True} if fmt == 'WEBP' else {}))
                page = PdfReader(BytesIO(to_pdf_bytes(buffer.getvalue(), f'graph.{fmt.lower()}'))).pages[0]
                xobject = page['/Resources']['/XObject']['/Im0'].get_object()
                self.assertEqual(xobject['/Filter'], '/FlateDecode')
                self.assertEqual(xobject.get_data(), noisy.tobytes())

    def test_decompression_bombs_are_refused(self):
        from unittest.mock import patch

        with patch('dlux.files.types.MAX_IMAGE_PIXELS', 100):
            with self.assertRaises(ValueError):
                to_pdf_bytes(image_bytes('PNG'), 'huge.png')


@skipUnless(PdfReader, 'Install django-lux[pdf] to test optional PDF assembly.')
class AssemblyPageOptionTests(SimpleTestCase):
    def assemble(self, manifest, sources, **kwargs):
        from dlux.pdf.assembly import assemble_pdf

        return assemble_pdf(manifest, sources.__getitem__, **kwargs)

    def test_images_join_pdf_pages_when_accepted(self):
        sources = {'current': pdf_bytes([(100, 200)]), 'upload_0': image_bytes('PNG', dpi=72)}
        output = self.assemble([{'source': 'current', 'page': 1}, {'source': 'upload_0', 'page': 1}], sources, accept=('pdf', 'image'))
        self.assertEqual(page_sizes(output), [(100, 200, 0), (300, 150, 0)])
        with self.assertRaises(ValueError):
            self.assemble([{'source': 'upload_0', 'page': 1}], sources)

    def test_rotation_is_recorded_per_page(self):
        output = self.assemble([{'source': 'current', 'page': 1, 'rotate': 90}], {'current': pdf_bytes([(100, 200)])})
        self.assertEqual(page_sizes(output), [(100, 200, 90)])

    def test_fit_to_a4_keeps_orientation_and_proportions(self):
        sources = {'current': pdf_bytes([(842, 1191), (400, 100)])}
        output = self.assemble([
            {'source': 'current', 'page': 1, 'fit': 'a4'},
            {'source': 'current', 'page': 2, 'fit': 'a4'},
            {'source': 'current', 'page': 2, 'fit': 'a4', 'rotate': 90},
        ], sources)
        self.assertEqual(page_sizes(output), [(595, 842, 0), (842, 595, 0), (595, 842, 0)])

    def test_saving_stores_a_repeated_image_once(self):
        photo = image_bytes('JPEG', size=(800, 600), dpi=150)
        once = self.assemble([{'source': 'img', 'page': 1}], {'img': photo}, accept=('image',))
        twice = self.assemble([{'source': 'img', 'page': 1}] * 3, {'img': photo}, accept=('image',))
        self.assertLess(len(twice), len(once) + len(photo) // 2)

    def test_invalid_page_options_are_rejected(self):
        for item in ({'rotate': 45}, {'rotate': True}, {'fit': 'letter'}):
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.assemble([{'source': 'current', 'page': 1, **item}], {'current': pdf_bytes([(100, 100)])})


class ConvertEndpointTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.core.cache import cache

        from dlux.models import SystemSettings

        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()
        cache.clear()
        self.user = get_user_model().objects.create_superuser('converter', 'converter@example.com', 'pw12345!')

    def post(self, upload, user=True):
        from django.test import Client
        from django.urls import reverse

        client = Client()
        if user:
            client.force_login(self.user)
        return client.post(reverse('dlux_files_convert'), {'file': upload} if upload else {})

    @skipUnless(PdfReader, 'Install django-lux[pdf] to test page conversion.')
    def test_images_come_back_as_pdf_pages(self):
        response = self.post(SimpleUploadedFile('scan.tiff', image_bytes('TIFF', frames=2)))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertEqual(len(page_sizes(response.content)), 2)

    def test_refusals(self):
        self.assertEqual(self.post(SimpleUploadedFile('scan.png', image_bytes('PNG')), user=False).status_code, 302)
        self.assertEqual(self.post(None).status_code, 400)
        self.assertEqual(self.post(SimpleUploadedFile('doc.pdf', pdf_bytes([(10, 10)]) if PdfWriter else b'%PDF-1.4')).status_code, 400)
        self.assertEqual(self.post(SimpleUploadedFile('fake.png', b'not an image')).status_code, 400)

    def test_get_is_not_allowed(self):
        from django.test import Client
        from django.urls import reverse

        client = Client()
        client.force_login(self.user)
        self.assertEqual(client.get(reverse('dlux_files_convert')).status_code, 405)


class EditorAcceptTests(TestCase):
    def render(self, accept):
        import json
        from unittest.mock import Mock, patch

        from django.contrib.auth import get_user_model
        from django.test import RequestFactory

        from dlux.pdf.views import PdfEditorView

        user = get_user_model()(username='editor-accept', pk=1)
        adapter = Mock()
        adapter.context.return_value = {'source_url': '', 'edit_url': '/e/', 'history_url': '/h/', 'download_url': ''}
        adapter.revision.return_value = 'r'
        from django.contrib.sessions.middleware import SessionMiddleware

        request = RequestFactory().get('/e/')
        SessionMiddleware(lambda req: None).process_request(request)
        request.user = user
        with patch('dlux.pdf.views.get_pdf_features', return_value={'editing_enabled': True, 'history_enabled': False, 'max_pages': 5, 'max_source_mb': 1}):
            response = PdfEditorView.as_view(adapter=adapter, accept=accept)(request)
        return json.loads(response.content)['html']

    def test_editor_offers_only_accepted_kinds(self):
        html = self.render(('pdf',))
        self.assertIn('data-accept-extensions=".pdf"', html)
        self.assertIn('accept="application/pdf,.pdf"', html)
        html = self.render(('pdf', 'image'))
        self.assertIn('data-accept-extensions=".pdf .jpg .jpeg .png .tif .tiff .webp"', html)
        self.assertIn('data-convert-url="/sys/files/convert/"', html)
        self.assertIn('data-fit-selected', html)
        self.assertNotIn('localhost:5000', html)
