"""serve_file: ranges for the PDF viewer, and revalidation instead of re-download."""

import os
import tempfile

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.http import Http404
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase, override_settings

from dlux.files.serving import PROXY_SENDS_FROM, parse_range, serve_file, serve_stored

PAYLOAD = bytes(range(256)) * 40  # 10240 bytes


class _StoredFile:
    """The parts of a FieldFile that serve_file uses."""

    def __init__(self, storage, name):
        self.storage = storage
        self.name = name


class ServeFileTests(SimpleTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = FileSystemStorage(location=self.tmp.name)
        self.file = _StoredFile(self.storage, self.storage.save('scans/contract 7.pdf', ContentFile(PAYLOAD)))
        self.factory = RequestFactory()

    def tearDown(self):
        self.tmp.cleanup()

    def serve(self, **headers):
        return serve_file(self.factory.get('/source/', **headers), self.file)

    def body(self, response):
        return b''.join(response.streaming_content)

    def test_full_response_advertises_ranges_and_validators(self):
        response = self.serve()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.body(response), PAYLOAD)
        self.assertEqual(response['Accept-Ranges'], 'bytes')
        self.assertEqual(response['Cache-Control'], 'private, no-cache')
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response['ETag'].startswith('"'))
        self.assertIn('Last-Modified', response)
        self.assertEqual(response['Content-Disposition'], 'inline; filename="contract 7.pdf"')

    def test_matching_etag_revalidates_without_a_body(self):
        etag = self.serve()['ETag']
        response = self.serve(HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 304)
        self.assertEqual(response['ETag'], etag)

    def test_a_replaced_file_gets_a_new_etag(self):
        etag = self.serve()['ETag']
        self.storage.delete(self.file.name)
        self.storage.save(self.file.name, ContentFile(PAYLOAD + b'more'))
        self.assertNotEqual(self.serve()['ETag'], etag)
        self.assertEqual(self.serve(HTTP_IF_NONE_MATCH=etag).status_code, 200)

    def test_single_ranges_return_exact_bytes(self):
        for header, start, end in (
            ('bytes=0-99', 0, 99),
            ('bytes=10000-', 10000, 10239),
            ('bytes=-40', 10200, 10239),
            ('bytes=10200-99999', 10200, 10239),
        ):
            with self.subTest(header=header):
                response = self.serve(HTTP_RANGE=header)
                self.assertEqual(response.status_code, 206)
                self.assertEqual(self.body(response), PAYLOAD[start:end + 1])
                self.assertEqual(response['Content-Range'], f'bytes {start}-{end}/{len(PAYLOAD)}')
                self.assertEqual(response['Content-Length'], str(end - start + 1))
                self.assertEqual(response['Content-Type'], 'application/pdf')
                self.assertEqual(response['Accept-Ranges'], 'bytes')

    def test_unsatisfiable_range_is_416(self):
        for header in ('bytes=10240-', 'bytes=500-100', 'bytes=-0'):
            with self.subTest(header=header):
                response = self.serve(HTTP_RANGE=header)
                self.assertEqual(response.status_code, 416)
                self.assertEqual(response['Content-Range'], f'bytes */{len(PAYLOAD)}')

    def test_stale_if_range_and_unsupported_ranges_fall_back_to_the_whole_file(self):
        for headers in (
            {'HTTP_RANGE': 'bytes=0-9', 'HTTP_IF_RANGE': '"an-old-etag"'},
            {'HTTP_RANGE': 'bytes=0-9,20-29'},
            {'HTTP_RANGE': 'items=0-9'},
        ):
            with self.subTest(headers=headers):
                response = self.serve(**headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.body(response), PAYLOAD)

    def test_matching_if_range_honours_the_range(self):
        etag = self.serve()['ETag']
        response = self.serve(HTTP_RANGE='bytes=0-9', HTTP_IF_RANGE=etag)
        self.assertEqual(response.status_code, 206)
        self.assertEqual(self.body(response), PAYLOAD[:10])

    def test_attachment_disposition_survives_a_range(self):
        response = serve_file(self.factory.get('/', HTTP_RANGE='bytes=0-9'), self.file, as_attachment=True)
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="contract 7.pdf"')

    def test_missing_file_is_404(self):
        for file_field in (None, _StoredFile(self.storage, ''), _StoredFile(self.storage, 'nope.pdf')):
            with self.subTest(file_field=file_field):
                with self.assertRaises(Http404):
                    serve_file(self.factory.get('/'), file_field)

    def test_parse_range_edges(self):
        self.assertEqual(parse_range('bytes=0-0', 10), (0, 0))
        self.assertEqual(parse_range('bytes=-20', 10), (0, 9))
        self.assertIsNone(parse_range('bytes=-', 10))
        self.assertIsNone(parse_range('', 10))
        self.assertFalse(parse_range('bytes=10-', 10))


class ViewerLoadsTheFileOnceTests(SimpleTestCase):
    def test_the_fallback_frame_is_not_loaded_up_front(self):
        html = render_to_string('dlux/pdf/viewer.html', {
            'source_url': '/source/', 'worker_url': '/worker.js', 'pdf_features': {}, 'DLUX_STRINGS': {},
        })
        self.assertIn('data-pdf-fallback', html)
        self.assertNotIn('src="/source/', html)


class ProxySendsTests(ServeFileTests):
    """Behind a proxy that says it can send files, the app only names the file."""

    def setUp(self):
        super().setUp()
        overrides = override_settings(MEDIA_ROOT=self.tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)

    def ask(self, name=None, storage=None, root=None, **options):
        request = self.factory.get('/source/', **{PROXY_SENDS_FROM: self.tmp.name if root is None else root})
        return serve_stored(request, name or self.file.name, storage=storage or self.storage, **options)

    def assertSentByTheApp(self, response):
        self.assertNotIn('X-Accel-Redirect', response)
        self.assertEqual(self.body(response), PAYLOAD)

    def test_the_answer_is_empty_and_names_the_file(self):
        response = self.ask(as_attachment=True, filename='قرار.pdf')
        self.assertEqual((response.status_code, response.content), (200, b''))
        self.assertEqual(response['X-Accel-Redirect'], '/_dlux_send/scans/contract%207.pdf')
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn("filename*=utf-8''", response['Content-Disposition'])
        self.assertEqual(response['Cache-Control'], 'private, no-cache')
        self.assertEqual(response['ETag'], self.serve()['ETag'])

    def test_names_are_quoted_for_the_proxy(self):
        name = self.storage.save('x.pdf', ContentFile(PAYLOAD))
        os.rename(self.storage.path(name), self.storage.path('a?b#c%2e{d}.pdf'))
        self.assertEqual(self.ask('a?b#c%2e{d}.pdf')['X-Accel-Redirect'], '/_dlux_send/a%3Fb%23c%252e%7Bd%7D.pdf')

    def test_the_proxy_answers_the_range(self):
        request = self.factory.get('/', HTTP_RANGE='bytes=0-9', **{PROXY_SENDS_FROM: self.tmp.name})
        self.assertIn('X-Accel-Redirect', serve_file(request, self.file))

    def test_an_unchanged_file_is_still_a_304_from_the_app(self):
        request = self.factory.get('/', HTTP_IF_NONE_MATCH=self.serve()['ETag'], **{PROXY_SENDS_FROM: self.tmp.name})
        self.assertEqual(serve_file(request, self.file).status_code, 304)

    def test_without_the_announcement_or_with_another_folder_the_app_sends(self):
        self.assertSentByTheApp(self.serve())
        for root in ('', '/', os.path.dirname(self.tmp.name), '/app/media'):
            with self.subTest(root):
                self.assertSentByTheApp(self.ask(root=root))

    def test_a_storage_with_its_own_way_to_open_files_is_not_left_to_the_proxy(self):
        class Encrypted(FileSystemStorage):
            def _open(self, name, mode='rb'):
                return super()._open(name, mode)

        self.assertSentByTheApp(self.ask(storage=Encrypted(location=self.tmp.name)))

    def test_a_file_outside_the_media_folder_is_not_left_to_the_proxy(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            storage = FileSystemStorage(location=elsewhere)
            self.assertSentByTheApp(self.ask(storage.save('b.pdf', ContentFile(PAYLOAD)), storage=storage))
            os.symlink(storage.path('b.pdf'), self.storage.path('link.pdf'))
            self.assertSentByTheApp(self.ask('link.pdf'))

    def test_a_file_only_the_app_may_read_is_not_left_to_the_proxy(self):
        os.chmod(self.storage.path(self.file.name), 0o600)
        self.assertSentByTheApp(self.ask())


class UploadsDoNotActAsTheSiteTests(SimpleTestCase):
    """What the browser would run is a download in a sandbox, as on the proxy's /media/ routes."""

    def answer(self, name, **options):
        with tempfile.TemporaryDirectory() as tmp:
            storage = FileSystemStorage(location=tmp)
            return serve_stored(RequestFactory().get('/'), storage.save(name, ContentFile(b'x')), storage=storage, **options)

    def test_pages_and_drawings(self):
        for name in ('page.html', 'draw.svg', 'code.js', 'data.xml', 'note.txt', 'unknown.zzz'):
            with self.subTest(name):
                response = self.answer(name)
                self.assertTrue(response['Content-Disposition'].startswith('attachment'))
                self.assertEqual(response['Content-Security-Policy'], "default-src 'none'; sandbox")
                self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_pictures_and_pdf_still_open(self):
        for name in ('scan.pdf', 'photo.jpg', 'photo.png', 'icon.ico', 'photo.webp'):
            with self.subTest(name):
                response = self.answer(name)
                self.assertTrue(response['Content-Disposition'].startswith('inline'), response['Content-Disposition'])
                self.assertNotIn('Content-Security-Policy', response)

    def test_the_type_the_view_names_decides(self):
        self.assertTrue(self.answer('old.v1', content_type='application/pdf')['Content-Disposition'].startswith('inline'))
        self.assertTrue(self.answer('fake.pdf', content_type='text/html; charset=utf-8')['Content-Disposition'].startswith('attachment'))

    def test_a_compressed_file_is_not_named_after_its_content(self):
        self.assertEqual(self.answer('all.tar.gz')['Content-Type'], 'application/octet-stream')
