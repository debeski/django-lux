import warnings
from io import BytesIO

from django.test import RequestFactory, SimpleTestCase, TestCase
from django.contrib.auth.models import AnonymousUser
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from unittest.mock import patch
from django.template.loader import render_to_string
from unittest import skipUnless
try:
    from pypdf import PdfReader, PdfWriter
except ImportError:
    PdfReader = PdfWriter = None

from dlux.pdf.assembly import assemble_pdf
from dlux.pdf import get_pdf_features, pdf_available
from dlux.pdf.views import PdfEditorView
from dlux.tests.harness import expect_logs


class PdfIntegrationTests(SimpleTestCase):
    def test_options_defaults_disable_flags_and_bound_limits(self):
        with patch('dlux.utils.get_app_system_config',return_value={}):
            self.assertEqual(get_pdf_features()['max_source_mb'],100)
            self.assertTrue(get_pdf_features()['editing_enabled'])
        with patch('dlux.utils.get_app_system_config',return_value={'editing_enabled':False,'max_pages':-1,'max_source_mb':900}):
            values = get_pdf_features()
            self.assertFalse(values['editing_enabled'])
            self.assertEqual(values['max_pages'],1)
            self.assertEqual(values['max_source_mb'],500)
        with patch('dlux.utils.get_app_system_config',return_value={'max_pages':'invalid'}):
            self.assertEqual(get_pdf_features()['max_pages'],500)

    def test_pdf_available_follows_the_pdf_extra(self):
        with patch('importlib.util.find_spec', return_value=None):
            self.assertFalse(pdf_available())
        self.assertEqual(pdf_available(), PdfWriter is not None)

    def test_viewer_uses_explicit_context_without_a_model_field_contract(self):
        html = render_to_string('dlux/pdf/viewer.html',{'source_url':'/protected/opaque/','file_name':'custom.pdf','download_url':'/download/opaque/','pdf_features':{'editing_enabled':False,'history_enabled':False}})
        self.assertIn('data-pdf-url="/protected/opaque/"',html)
        self.assertIn('data-file-name="custom.pdf"',html)
        self.assertNotIn('data-dynamic-modal=',html)



class PdfModalBackTests(SimpleTestCase):
    """History and the editor go back to the view they were opened from in the
    dynamic modal (its Back history, dynamic_modal/js/main.js) instead of closing
    it; tests-e2e/dynamic_modal_back.test.mjs drives the navigation."""

    def _history(self, return_url=''):
        return render_to_string('dlux/pdf/history.html', {
            'document': 'Doc', 'versions': [], 'is_modal': True, 'history_return_url': return_url,
        })

    def test_modal_history_back_steps_back_instead_of_closing(self):
        html = self._history()
        self.assertIn('dynamic-back-btn', html)
        self.assertNotIn('data-bs-dismiss', html)
        self.assertNotIn('data-dlux-back-url', html)

    def test_history_opened_from_the_editor_names_it_as_the_fallback(self):
        html = self._history('/pdf/1/edit/')
        self.assertIn('data-dlux-back-url="/pdf/1/edit/"', html)
        self.assertEqual(html.count('dynamic-back-btn'), 1)

    def test_editor_back_steps_back_instead_of_closing(self):
        from django.template.loader import get_template
        source = open(get_template('dlux/pdf/editor.html').origin.name, encoding='utf-8').read()
        self.assertIn('dlux-back-link dynamic-back-btn', source)
        self.assertNotIn('data-bs-dismiss="modal"', source)

    def test_modal_shell_carries_a_hidden_header_back(self):
        from django.template.loader import get_template
        source = open(get_template('dlux/helpers/dynamic_modal.html').origin.name, encoding='utf-8').read()
        self.assertRegex(source, r'<button[^>]*id="dynamicModalBack"[^>]*\bhidden\b')
        self.assertIn('dlux-back-link', source)

def source_pdf(widths):
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=200)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


@skipUnless(PdfReader, 'Install django-lux[pdf] to test optional PDF assembly.')
class PdfAssemblyTests(SimpleTestCase):
    def test_reorder_remove_append_and_read_each_source_once(self):
        sources = {'current': source_pdf([100, 120, 140]), 'upload_0': source_pdf([180])}
        calls = []
        def read(key):
            calls.append(key)
            return sources[key]
        output = assemble_pdf([{'source': 'current', 'page': 3}, {'source': 'current', 'page': 1}, {'source': 'upload_0', 'page': 1}], read)
        self.assertEqual([float(page.mediabox.width) for page in PdfReader(BytesIO(output)).pages], [140, 100, 180])
        self.assertEqual(calls, ['current', 'upload_0'])

    def test_malformed_manifest_and_page_numbers_are_rejected(self):
        for value in ({}, [], [None], [{'source': 'current', 'page': True}], [{'source': 'current', 'page': '1'}], [{'source': 'current', 'page': 0}], [{'source': 'current', 'page': 2}]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                assemble_pdf(value, lambda key: source_pdf([100]))

    def test_page_and_total_source_limits(self):
        with self.assertRaises(ValueError):
            assemble_pdf([{'source': 'current', 'page':1}]*2, lambda key: source_pdf([100]), max_pages=1)
        with self.assertRaises(ValueError):
            assemble_pdf([{'source':'current','page':1}], lambda key: source_pdf([100]), max_source_bytes=10)

    def test_encrypted_pdf_is_rejected_without_prompting(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=200)
        writer.encrypt('secret')
        stream = BytesIO()
        writer.write(stream)
        with self.assertRaisesRegex(ValueError, 'Encrypted'):
            assemble_pdf([{'source':'current','page':1}], lambda key: stream.getvalue())

    def test_assembly_uses_no_deprecated_pypdf_api(self):
        # pypdf removes an API one major release after deprecating it (7.0.0 dropped
        # remove_identicals), so a deprecation warning today is a crash tomorrow.
        with warnings.catch_warnings():
            warnings.simplefilter('error', DeprecationWarning)
            output = assemble_pdf([{'source': 'current', 'page': 1}] * 2, lambda key: source_pdf([100]))
        self.assertEqual(len(PdfReader(BytesIO(output)).pages), 2)


class PdfTransportTests(TestCase):
    def setUp(self):
        from unittest.mock import Mock

        self.factory = RequestFactory()
        self.user = get_user_model().objects.create_user(username='pdf-transport')
        self.adapter = Mock()
        self.adapter.lookup.return_value = self.user
        self.adapter.revision.return_value = 'revision-1'
        self.view = PdfEditorView.as_view(adapter=self.adapter)
        self.features = patch('dlux.pdf.views.get_pdf_features', return_value={
            'editing_enabled': True, 'history_enabled': True,
            'max_pages': 5, 'max_source_mb': 1,
        })
        self.features.start()
        self.addCleanup(self.features.stop)

    def request(self, **data):
        request = self.factory.post('/pdf/edit/', {'revision': 'revision-1', 'manifest': '[]', **data})
        request.user = self.user
        return request

    def test_anonymous_and_disabled_editing_never_reach_adapter(self):
        request = self.request()
        request.user = AnonymousUser()
        self.assertEqual(self.view(request).status_code, 302)
        with patch('dlux.pdf.views.get_pdf_features', return_value={'editing_enabled': False}):
            self.assertEqual(self.view(self.request()).status_code, 403)
        self.adapter.lookup.assert_not_called()

    def test_without_the_pdf_extra_the_editor_refuses_before_the_adapter(self):
        """Opening or saving said nothing useful: the save failed on `import pypdf`."""
        import json

        from dlux.translations.strings.ar import STRINGS as AR
        from dlux.translations.strings.en import STRINGS as EN

        for strings in (EN, AR):
            with self.subTest(language=strings['lang_code_id']):
                with patch('dlux.pdf.views.pdf_available', return_value=False), \
                        patch('dlux.translations.get_strings', return_value=strings):
                    get = self.factory.get('/pdf/edit/')
                    get.user = self.user
                    for response in (self.view(get), self.view(self.request())):
                        self.assertEqual(response.status_code, 503)
                        self.assertEqual(json.loads(response.content)['error'], strings['pdf_editing_unavailable'])
                self.assertIn('django-lux[pdf]', strings['pdf_editing_unavailable'])
        self.adapter.lookup.assert_not_called()
        self.adapter.save.assert_not_called()

    def test_authorization_denial_and_revision_conflict_never_save(self):
        self.adapter.lookup.side_effect = PermissionDenied
        with self.assertRaises(PermissionDenied):
            self.view(self.request())
        self.adapter.lookup.side_effect = None
        response = self.view(self.request(revision='stale'))
        self.assertEqual(response.status_code, 409)
        self.adapter.save.assert_not_called()

    @expect_logs(('dlux', 'WARNING'))
    def test_save_exception_rolls_back_adapter_database_writes(self):
        def fail_save(request, document, data):
            document.username = 'changed-by-failed-save'
            document.save(update_fields=['username'])
            raise ValueError('Storage failed')

        self.adapter.save.side_effect = fail_save
        with patch('dlux.pdf.views.assemble_pdf', return_value=b'pdf'):
            response = self.view(self.request())
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, 'pdf-transport')

    def test_success_uses_locked_lookup_and_configured_assembly_limits(self):
        import json

        request = self.request()
        with patch('dlux.pdf.views.assemble_pdf', return_value=b'pdf') as assemble:
            response = self.view(request)
        self.assertEqual(json.loads(response.content), {'success': True, 'refresh_parent': True})
        self.adapter.lookup.assert_called_once_with(request, {}, lock=True)
        self.assertEqual(assemble.call_args.kwargs, {'max_pages': 5, 'max_source_bytes': 1024 * 1024, 'accept': ('pdf',)})
        self.adapter.save.assert_called_once()
