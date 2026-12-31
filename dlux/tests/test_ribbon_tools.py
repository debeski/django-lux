"""Arrange columns and Download in the ribbon above their table, from the server (dlux/utils/ribbon_tools.py)."""
import re
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.db import connection
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.template import engines
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path

from dlux.ribbon import build_ribbon
from dlux.tests.document_files_app.models import Volume
from dlux.tests.test_table_downloads import DownloadsTestCase, HidingTable, VolumeFilter, VolumeTable
from dlux.urls import urlpatterns as dlux_urls
from dlux.utils import ribbon_tools

LIST = '{% dlux_ribbon %}{% render_table table %}'
FOUND = re.compile(r'class="[^"]*(dlux-ribbon-actions)(?=[ "])|(data-dlux-downloads)|(data-personal-columns-launch)|(<table)|class="(dlux-table-tools)"')


def page_view(request):
    """A page as a project writes it: ``page_view.page`` is its template, ``kind`` how it is sent."""
    found = VolumeFilter(request.GET, queryset=Volume.objects.order_by('number'), request=request)

    def ribbon(title, actions=({'url': '/add/', 'label': 'Add'},)):
        layout = {'ribbon_layout': request.GET.get('layout', 'default')}
        return build_ribbon(found, request=request, title=title, layout=layout, actions=actions if 'bare' not in request.GET else ())

    text = '{% load django_tables2 dlux_tags %}<html><body><main id="mainContent">' + page_view.page + '</main></body></html>'
    html = engines['django'].from_string(text).render({
        'table': VolumeTable(found.qs, request=request), 'ribbon': ribbon('Volumes'), 'second': ribbon('More'),
        'other': VolumeTable(Volume.objects.order_by('title'), request=request, prefix='' if 'shared' in request.GET else 'b-'),
        'whole': VolumeTable(found.qs, request=request, dlux_show_footer=False),
        **({} if 'shared' in request.GET else {'hiding': HidingTable(Volume.objects.all(), request=request)})}, request)
    kind = request.GET.get('kind')
    if kind == 'json':
        return JsonResponse({'html': html})
    if kind == 'stream':
        return StreamingHttpResponse([html])
    return HttpResponse(html, **({'headers': {'Content-Length': len(html.encode())}} if kind == 'length' else {}))


urlpatterns = [path('page/', page_view), *dlux_urls]


@override_settings(ROOT_URLCONF='dlux.tests.test_ribbon_tools')
class RibbonToolsTests(DownloadsTestCase):
    def drawn(self, page=LIST, query='', **headers):
        page_view.page = page
        response = self.client.get(f'/page/?{query}', headers=headers)
        self.assertEqual(response.status_code, 200)
        return response

    def parts(self, *args, **kwargs):
        """What the page has, in its order: ribbons, their tools, tables."""
        names = {'dlux-ribbon-actions': 'ribbon', 'data-dlux-downloads': 'download', 'data-personal-columns-launch': 'columns',
                 '<table': 'table', 'dlux-table-tools': 'bar'}
        html = self.drawn(*args, **kwargs).content.decode()
        self.assertNotIn('<!--dlux-', html)
        return [names[next(filter(None, found.groups()))] for found in FOUND.finditer(html)]

    def test_the_ribbon_has_the_tools_of_its_table_and_the_table_none(self):
        self.assertEqual(self.parts(), ['ribbon', 'download', 'columns', 'table'])
        self.offer(model='other.model')
        self.assertEqual(self.parts(), ['ribbon', 'columns', 'table'])
        html = self.drawn().content.decode()
        self.assertLess(html.index('/add/'), html.index('data-personal-columns-launch'))

    def test_every_layout_with_and_without_buttons_of_its_own(self):
        for layout in ('default', 'stacked', 'compact'):
            for bare in ('', '&bare=1'):
                with self.subTest(layout=layout, bare=bare):
                    self.assertEqual(self.parts(query=f'layout={layout}{bare}'), ['ribbon', 'download', 'columns', 'table'])

    def test_a_table_without_a_footer_leaves_no_empty_bar(self):
        self.assertEqual(self.parts('{% dlux_ribbon %}{% render_table whole %}'), ['ribbon', 'download', 'columns', 'table'])
        self.assertEqual(self.parts('{% render_table whole %}'), ['table', 'bar', 'download', 'columns'])

    def test_each_table_goes_to_the_last_ribbon_above_it(self):
        self.assertEqual(self.parts(LIST + '{% dlux_ribbon second %}{% render_table other %}'),
                         ['ribbon', 'download', 'columns', 'table'] * 2)
        self.assertEqual(self.parts(LIST + '{% render_table other %}'),
                         ['ribbon', 'download', 'columns', 'download', 'columns', 'table', 'table'])
        self.assertEqual(self.parts('{% render_table table %}{% dlux_ribbon %}'), ['table', 'download', 'columns', 'ribbon'])
        # Drawn twice, it has its buttons once.
        self.assertEqual(self.parts(LIST + '{% render_table table %}'), ['ribbon', 'download', 'columns', 'table', 'table'])

    def test_the_buttons_of_two_lists_of_the_same_records_say_which_is_which(self):
        html = self.drawn(LIST + '{% render_table other %}').content.decode()
        buttons = re.findall(r'<button[^>]*data-personal-columns-launch.*?</button>', html, re.S)
        names = [re.search(r'__name[^>]*>([^<]+)<', button)[1] for button in buttons]
        self.assertEqual(len(set(names)), 2, names)
        for button, name in zip(buttons, names):
            self.assertIn(f'aria-label="Arrange columns: {name}"', button)
            self.assertIn(f'data-dlux-tooltip="Arrange columns: {name}"', button)

    def test_one_button_for_the_columns_of_every_list_names_no_single_one(self):
        for drawn, page in (('two', LIST + '{% render_table other %}'), ('one of several', LIST)):
            with self.subTest(drawn=drawn):
                html = self.drawn(page, query='shared=1').content.decode()
                self.assertEqual(re.findall(r'aria-label="(Arrange columns[^"]*)"', html), ['Arrange columns: volumes'])

    def test_a_table_that_the_page_leaves_out_brings_nothing(self):
        self.assertEqual(self.parts('{% dlux_ribbon %}{% if nobody %}{% render_table table %}{% endif %}'), ['ribbon'])

    def test_the_tools_say_what_the_table_has_settled_while_it_was_drawn(self):
        """``before_render()`` hides columns; the filtered number of records comes from the table."""
        html = self.drawn('{% dlux_ribbon %}{% render_table hiding %}').content.decode()
        self.assertLess(html.index('data-personal-columns-launch'), html.index('<table'))
        self.assertNotIn('data-dlux-table-col="number"', html)
        html = self.drawn(query='title=v1').content.decode()
        self.assertLess(html.index('Records: 10'), html.index('<table'))

    def test_no_query_is_asked_for_it(self):
        self.drawn()  # What is kept from one page to the next is asked for now.
        with CaptureQueriesContext(connection) as moved:
            self.drawn()
        with mock.patch.object(ribbon_tools, 'expect_tools'), CaptureQueriesContext(connection) as left:
            self.drawn()
        self.assertEqual(len(moved), len(left))

    def test_a_window_keeps_its_tools(self):
        window = '<div class="modal fade" id="w"><div class="modal-dialog">{}</div></div>'
        self.assertEqual(self.parts('{% dlux_ribbon %}' + window.format('{% render_table table %}')), ['ribbon', 'table', 'download', 'columns'])
        self.assertEqual(self.parts(window.format(LIST)), ['ribbon', 'table', 'download', 'columns'])
        # One that is closed before the table, and one whose name only looks like it.
        self.assertEqual(self.parts('{% dlux_ribbon %}' + window.format('<p>x</p>') + '<div class="modal-like">{% render_table table %}</div>'),
                         ['ribbon', 'download', 'columns', 'table'])
        self.assertEqual(self.parts('{% dlux_ribbon %}' + window.format('{% dlux_ribbon second %}') + '{% render_table table %}'),
                         ['ribbon', 'download', 'columns', 'ribbon', 'table'])

    def test_a_window_is_found_however_its_tag_is_written(self):
        for tag in ("<div class='modal fade'>", '<div data-x="a > b" class="modal fade">', '<div class=modal>',
                    '<div class="modal" data-x="</div>">', '<DIV CLASS="fade modal">', """<div data-x='a "' class="modal">"""):
            with self.subTest(tag=tag):
                self.assertEqual(self.parts('{% dlux_ribbon %}' + tag + '<div></div>{% render_table table %}</div>'),
                                 ['ribbon', 'table', 'download', 'columns'])
        self.assertEqual(self.parts("""{% dlux_ribbon %}<p data-x='class="modal"' title="a modal b">{% render_table table %}</p>"""),
                         ['ribbon', 'download', 'columns', 'table'])

    def test_what_is_not_shown_takes_and_gives_no_tools(self):
        for start, end in (('<!-- ', ' -->'), ('<template>', '</template>'), ('<template><template></template>', '</template>'),
                           ('<script type="text/x">', '</script>'), ('<textarea>', '</textarea>'), ('<noscript>', '</noscript>')):
            with self.subTest(start=start):
                self.assertEqual(self.parts('{% dlux_ribbon %}' + start + '{% dlux_ribbon second %}' + end + '{% render_table table %}'),
                                 ['ribbon', 'download', 'columns', 'ribbon', 'table'])
                self.assertEqual(self.parts('{% dlux_ribbon %}' + start + '{% render_table table %}' + end),
                                 ['ribbon', 'table', 'download', 'columns'])
        # A window or a ribbon by hand in such a place is none.
        for text in ('<!-- <div class="modal"> -->', '<script>const text = \'<div class="modal">\';</script>',
                     '<style>.dlux-ribbon-header { color: red }</style>', '<!-->'):
            with self.subTest(text=text):
                self.assertEqual(self.parts('{% dlux_ribbon %}' + text + '{% render_table table %}'), ['ribbon', 'download', 'columns', 'table'])

    def test_a_ribbon_written_by_hand_gets_them_in_the_browser(self):
        self.assertEqual(self.parts('{% dlux_ribbon %}<div class="dlux-ribbon-header"></div>{% render_table table %}'),
                         ['ribbon', 'table', 'download', 'columns'])

    def test_an_answer_that_is_no_page_stays_as_it_was_drawn(self):
        html = self.drawn(query='kind=json').json()['html']
        self.assertLess(html.index('<table'), html.index('data-dlux-downloads'))
        html = b''.join(self.drawn(query='kind=stream').streaming_content).decode()
        self.assertLess(html.index('<table'), html.index('data-personal-columns-launch'))

    def test_the_length_of_the_page_is_its_own(self):
        response = self.drawn(query='kind=length')
        self.assertEqual(int(response['Content-Length']), len(response.content))

    def test_a_record_cannot_write_a_mark(self):
        Volume.objects.filter(number=0).update(title='<!--dlux-x:beside--><div class="modal">')
        html = self.drawn().content.decode()
        self.assertIn('&lt;!--dlux-x:beside--&gt;', html)
        self.assertLess(html.index('data-personal-columns-launch'), html.index('<table'))
