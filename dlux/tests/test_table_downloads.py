"""The Download button of a list and what it gives. The views here are written as projects write them: none knows of it."""
import html
import re
import tempfile
import zipfile
from datetime import date
from io import BytesIO
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.db import connection
from django.db.models import Q
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.template import Context, Template, engines
from django.template.response import TemplateResponse
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path
from django.utils.html import format_html
from django_filters.views import FilterView
from openpyxl import load_workbook

from dlux.files.registry import register_document_file, unregister_document_file
from dlux.notifications import FLASH_SESSION_KEY
from dlux.models import ActivityLog, SystemSettings
from dlux.ribbon import RibbonMixin, build_ribbon
from dlux.system.settings_save import save_settings
from dlux.system.table_columns import normalize_tables_config
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import Paper, Portrait, Press, Volume, Ware
from dlux.urls import urlpatterns as dlux_urls
from dlux.utils import shown_rows, table_downloads, table_fields
from dlux.utils.config import clear_system_config_cache
from dlux.utils.record_values import as_cell

User = get_user_model()
VOLUME, PAPER, WARE = (model._meta.label_lower for model in (Volume, Paper, Ware))
ALL = ['excel_page', 'excel_filtered', 'files_page']
BASE = """<html><body><main id="mainContent">{% load django_tables2 dlux_tags %}
    {% if ribbon %}{% dlux_ribbon %}{% endif %}{% render_table table %}{% if other %}{% render_table other %}{% endif %}</main></body></html>"""


class VolumeTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'number', 'published', 'press', 'worth')


class DeclaringTable(VolumeTable):
    class Meta(VolumeTable.Meta):
        dlux_downloads = ('excel_page', 'files_page')
        dlux_download_columns = ('number', 'title')


class PlainTable(tables.Table):
    """Of django-tables2, with cells that the project draws."""
    title = tables.Column(verbose_name='Name of it')
    number = tables.Column()
    price = tables.Column(accessor='weight', verbose_name='Price')
    stars = tables.Column(accessor='worth', verbose_name='Stars')
    open = tables.TemplateColumn('<a href="/x/">Open {{ record.title }}</a>', verbose_name=' ')
    picked = tables.CheckBoxColumn(accessor='pk')
    labels = tables.ManyToManyColumn()
    note = tables.Column(accessor='weight', verbose_name='Note', exclude_from_export=True)

    class Meta:
        model = Volume
        fields = ('title', 'number')

    def render_price(self, value):
        return format_html('<b>{}</b> &amp; more', value)

    def render_stars(self, value):
        return '***'

    def before_render(self, request):
        if not request.user.has_perm('document_files_app.change_volume'):
            self.columns.hide('number')


class PaperTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Paper
        fields = ('title', 'created_at')


class VolumeFilter(django_filters.FilterSet):
    title = django_filters.CharFilter(lookup_expr='icontains')
    order = django_filters.OrderingFilter(fields=('title',))

    class Meta:
        model = Volume
        fields = ('title', 'weight')


def draw(request, **context):
    return HttpResponse(Template(BASE).render(Context({'request': request, **context})))


@login_required
@permission_required('document_files_app.view_volume', raise_exception=True)
def function_view(request):
    """Checks the page size itself, sends a refused one on, and has a download of its own."""
    filterset = VolumeFilter(request.GET, queryset=Volume.objects.all(), request=request)
    table = VolumeTable(filterset.qs, request=request)
    unknown = set(request.GET) - {'title', 'weight', 'order', 'per_page', 'page', 'sort', 'downloadexcel'}
    if unknown:
        return HttpResponse(f'unknown: {unknown}', status=400)
    per_page = request.GET.get('per_page', 20)
    if int(per_page) not in (10, 20, 50):
        return HttpResponseRedirect(f'{request.path}?per_page=20')
    tables.RequestConfig(request, paginate={'per_page': per_page}).configure(table)
    if 'downloadexcel' in request.GET:
        return JsonResponse([row.title for row in table.page.object_list.data], safe=False)
    ribbon = build_ribbon(filterset, request=request, title='Volumes', actions=[
        {'url': f'{request.path}?downloadexcel=1', 'label': 'Own Excel'}])
    return draw(request, table=table, ribbon=ribbon)


class ClassView(LoginRequiredMixin, PermissionRequiredMixin, RibbonMixin, tables.SingleTableMixin, FilterView):
    permission_required = 'document_files_app.view_volume'
    model = Volume
    table_class = VolumeTable
    filterset_class = VolumeFilter
    paginate_by = 20
    ribbon_tabs = {'param': 'kind', 'default': 'heavy', 'sources': [
        {'type': 'static', 'key': 'heavy', 'label': 'Heavy', 'lookup': {'weight__gte': 3}},
        {'type': 'static', 'key': 'light', 'label': 'Light', 'lookup': {'weight__lt': 3}}]}
    drawn = 0

    def render_to_response(self, context, **kwargs):
        def count(response):
            ClassView.drawn += 1

        response = TemplateResponse(self.request, engines['django'].from_string(BASE), context)
        response.add_post_render_callback(count)
        return response


class WordsFilter(django_filters.FilterSet):
    keyword = django_filters.CharFilter(method='find')

    class Meta:
        model = Volume
        fields = ()

    def find(self, rows, name, value):
        return rows.filter(Q(title__icontains=value) | Q(press__name__icontains=value))


@login_required
def words_view(request):
    filterset = WordsFilter(request.GET, queryset=Volume.objects.all(), request=request)
    table = VolumeTable(filterset.qs, request=request)
    return draw(request, table=table, ribbon=build_ribbon(filterset, request=request, title='Volumes'))


def words_table(address, user):
    request = RequestFactory().get(address)
    request.user, request.session = user, {}
    return VolumeTable(WordsFilter(request.GET, queryset=Volume.objects.all(), request=request).qs, request=request)


def two_tables(request):
    filterset = VolumeFilter(request.GET, queryset=Volume.objects.filter(weight__lt=50), request=request)
    first = VolumeTable(filterset.qs, request=request, prefix=request.GET.get('p1', 'a-'))
    second = VolumeTable(Volume.objects.filter(weight__gte=4), request=request, prefix=request.GET.get('p2', 'b-'))
    return draw(request, table=first, other=second)


def plain_view(request):
    rows = Volume.objects.all()
    if 'list' in request.GET:
        rows = [volume for volume in rows]
    table = PlainTable(rows, **({'dlux_show_footer': False} if 'whole' in request.GET else {}))
    tables.RequestConfig(request).configure(table)
    return draw(request, table=table)


def paper_view(request):
    return draw(request, table=PaperTable(Paper.objects.order_by('pk'), request=request))


def ware_view(request):
    class WareTable(DluxTable):
        class Meta(DluxTable.Meta):
            model = Ware
            fields = ('name', 'price', 'cost')

    return draw(request, table=WareTable(Ware.objects.order_by('pk'), request=request))


def values_view(request):
    class CountTable(DluxTable):
        class Meta(DluxTable.Meta):
            model = Volume
            fields = ('title', 'press')
            dlux_download_columns = ('weight',)

    return draw(request, table=CountTable(Volume.objects.values('title', 'press', 'weight'), request=request))


def json_window(request):
    table = VolumeTable(Volume.objects.all(), request=request)
    return JsonResponse({'html': table.as_html(request)})


def declaring_view(request):
    return draw(request, table=DeclaringTable(Volume.objects.all(), request=request))


class MaskedTable(DluxTable):
    """Reads one field under another name, twice."""
    card = tables.Column(accessor='number', verbose_name='Card')
    price = tables.Column(accessor='weight', verbose_name='Price')
    act = tables.TemplateColumn('<a href="/x/">Open</a>', accessor='pk', verbose_name='Act')

    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'published')

    def render_card(self, value):
        return '****'

    def render_published(self, value):
        return value.strftime('%d/%m/%Y')


class HidingTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'number', 'press')

    def before_render(self, request):
        if not request.user.is_superuser:
            self.columns.hide('number')
            self.columns.hide('press')


class OpenTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title',)


def masked_view(request):
    exclude = () if request.user.is_superuser else ('price',)
    return draw(request, table=MaskedTable(Volume.objects.all(), request=request, exclude=exclude))


def undrawn_view(request):
    """Builds the list for everybody. Its template shows it to some, and `lost` puts it together for nothing."""
    table = VolumeTable(Volume.objects.all(), request=request)
    if 'lost' in request.GET:
        table.as_html(request)
    return HttpResponse(Template(
        '<html><body>{% load django_tables2 %}{% if user.is_superuser %}{% render_table table %}{% else %}Not for you{% endif %}</body></html>'
    ).render(Context({'request': request, 'user': request.user, 'table': table})))


class UndrawnView(ClassView):
    def render_to_response(self, context, **kwargs):
        return TemplateResponse(self.request, engines['django'].from_string('<p>Not for you</p>'), context)


class AllTabView(ClassView):
    ribbon_tabs = {'param': 'kind', 'default': 'heavy', 'sources': [
        *ClassView.ribbon_tabs['sources'], {'type': 'all', 'lookup': {'weight__gte': 0}},
        {'type': 'static', 'key': 'every', 'label': 'Every', 'lookup': {}}]}

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response.set_cookie('seen', request.GET.get('kind', ''), max_age=60)
        return response


class ChoiceFilter(django_filters.FilterSet):
    show = django_filters.ChoiceFilter(choices=[('all', 'All'), ('heavy', 'Heavy'), ('both', 'Both')], method='pick')

    class Meta:
        model = Volume
        fields = ()

    def pick(self, rows, name, value):
        if value == 'both':
            return rows.filter(weight=6).union(rows.filter(weight=5))
        return rows if value == 'all' else rows.filter(weight__gte=3)


def choice_view(request):
    return draw(request, table=VolumeTable(ChoiceFilter(request.GET, queryset=Volume.objects.all(), request=request).qs, request=request))


def portrait_view(request):
    class PortraitTable(DluxTable):
        class Meta(DluxTable.Meta):
            model = Portrait
            fields = ('name',)

    return draw(request, table=PortraitTable(Portrait.objects.order_by('pk'), request=request))


urlpatterns = [
    path('masked/', masked_view), path('undrawn/', undrawn_view), path('undrawn-class/', UndrawnView.as_view()),
    path('hiding/', lambda request: draw(request, table=HidingTable(Volume.objects.all(), request=request))),
    path('open/', lambda request: draw(request, table=OpenTable(Volume.objects.all(), request=request))),
    path('all-tab/', AllTabView.as_view()), path('choice/', choice_view), path('portraits/', portrait_view),
    path('volumes/', function_view), path('class/', ClassView.as_view()), path('two/', two_tables), path('words/', words_view), path('plain/', plain_view),
    path('papers/', paper_view), path('wares/', ware_view), path('window/', json_window), path('values/', values_view), path('declares/', declaring_view),
    *dlux_urls,
]


@override_settings(ROOT_URLCONF='dlux.tests.test_table_downloads')
class DownloadsTestCase(TestCase):
    def setUp(self):
        for clear in (cache.clear, clear_system_config_cache):
            clear()
            self.addCleanup(clear)
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=media.name))
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        self.admin = User.objects.create_superuser('admin')
        self.reader = User.objects.create_user('reader')
        self.reader.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='document_files_app', codename__in=['view_volume', 'view_paper', 'view_ware', 'view_portrait']))
        # Not the tables that other tests have for these models.
        found = table_fields._classes
        own = mock.patch.object(table_fields, '_classes', lambda model: [one for one in found(model) if one.__module__ == __name__])
        self.enterContext(own)
        self.press = Press.objects.create(name='North')
        for number in range(30):
            Volume.objects.create(title=f'v{number:02}', number=number, published=date(2026, 1, 1 + number % 9),
                                  press=self.press, worth=9000 + number, weight=number % 7)
        self.offer()
        self.client.force_login(self.reader)

    def offer(self, *kinds, model=VOLUME, columns=(), files=None, **more):
        def change(row):
            row.tables_config = normalize_tables_config({**row.tables_config, 'downloads': {
                model: {'offer': list(kinds or ALL), 'columns': list(columns), 'files': files}}, **more})
            return row

        save_settings(change, keys=(('tables_config',),))
        cache.clear()
        clear_system_config_cache()

    def page(self, address):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        return html.unescape(response.content.decode())

    def links(self, address):
        page = self.page(address)
        return dict(re.findall(r'href="\?[^"]*dlux_download=(\w+)[^"]*"', page) and [
            (kind, link) for link, kind in re.findall(r'href="(\?[^"]*dlux_download=(\w+)[^"]*)"', page)])

    def get(self, address, kind):
        links = self.links(address)
        self.assertIn(kind, links)
        return self.client.get(address.partition('?')[0] + links[kind])

    def sheet(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertIn('spreadsheetml', response['Content-Type'], response.content[:200])
        return list(load_workbook(BytesIO(response.content)).active.values)

    def titles(self, *args):
        rows = self.sheet(self.get(*args))
        return [row[rows[0].index('Title')] for row in rows[1:]]

    def refused(self, address, words):
        response = self.client.get(address)
        self.assertEqual(response.status_code, 302, response)
        self.assertNotIn('dlux_download', response['Location'])
        self.assertIn(words, ' '.join(notice['message'] for notice in self.client.session[FLASH_SESSION_KEY]))
        session = self.client.session
        del session[FLASH_SESSION_KEY]
        session.save()
        return response

    def shown(self, address):
        return re.findall(r'<td[^>]*>\s*(v\d\d)\s*</td>', self.page(address))


class ButtonTests(DownloadsTestCase):
    def test_nothing_is_there_until_somebody_says_so(self):
        SystemSettings.objects.update(tables_config={}, tables_kept=None)
        cache.clear()
        clear_system_config_cache()
        for address in ('/volumes/', '/class/', '/plain/'):
            self.assertNotIn('data-dlux-downloads', self.page(address))
            self.refused(f'{address}?dlux_download=excel_page', 'not available')
        links = self.links('/declares/')
        self.assertEqual(list(links), ['excel_page', 'files_page'])
        self.assertEqual(self.sheet(self.client.get(f'/declares/{links["excel_page"]}'))[0], ('Number', 'Title'))
        # What the administrator saved wins over the code, "nothing" included.
        def nothing(row):
            row.tables_config = normalize_tables_config({'downloads': {VOLUME: {'offer': []}}})
        save_settings(nothing)
        cache.clear()
        clear_system_config_cache()
        self.assertNotIn('data-dlux-downloads', self.page('/declares/'))

    def test_one_choice_is_the_button_and_several_are_a_menu(self):
        self.assertIn('data-bs-toggle="dropdown"', self.page('/volumes/'))
        self.offer('excel_page')
        page = self.page('/volumes/')
        self.assertNotIn('data-bs-toggle="dropdown"', page)
        self.assertIn('Excel of this page', page)
        # Only filtered results, and nothing is filtered: no button.
        self.offer('excel_filtered')
        self.assertNotIn('data-dlux-downloads', self.page('/volumes/'))
        self.assertIn('Excel of the filtered results', self.page('/volumes/?title=v1'))

    def test_who_may_not_see_the_records_has_no_button(self):
        plain = User.objects.create_user('plain')
        self.client.force_login(plain)
        self.assertNotIn('data-dlux-downloads', self.page('/plain/'))
        self.refused('/plain/?dlux_download=excel_page', 'not available')
        self.assertEqual(self.client.get('/volumes/?dlux_download=excel_page').status_code, 403)
        self.client.logout()
        self.assertNotIn('data-dlux-downloads', self.page('/plain/'))
        self.assertIn('text/html', self.client.get('/plain/?dlux_download=excel_page')['Content-Type'])
        login = self.client.get('/volumes/?title=v1&dlux_download=excel_page')
        self.assertEqual((login.status_code, 'dlux_download' in login['Location']), (302, False))

    def test_a_list_in_a_window_has_no_button(self):
        answer = self.client.get('/window/?dlux_download=excel_page', headers={'x-requested-with': 'XMLHttpRequest'})
        self.assertNotIn('data-dlux-downloads', answer.json()['html'])

    def test_an_empty_list_and_a_model_without_files(self):
        self.assertNotIn('data-dlux-downloads', self.page('/volumes/?title=nothing'))
        self.refused('/volumes/?title=nothing&dlux_download=excel_filtered', 'No data')
        self.offer(model=PAPER)
        Paper.objects.create(title='x')
        self.assertEqual(list(self.links('/papers/')), ['excel_page', 'files_page'])
        self.refused('/papers/?dlux_download=files_page', 'No valid files')

    def test_the_first_setup_goes_before_everything(self):
        SystemSettings.objects.update(is_configured=False)
        cache.clear()
        clear_system_config_cache()
        self.client.force_login(self.admin)
        response = self.client.get('/volumes/?dlux_download=excel_page')
        self.assertEqual((response.status_code, response['Location']), (302, '/sys/setup/'))

    def test_the_button_stands_without_a_footer_too(self):
        page = self.page('/plain/?whole=1')
        self.assertIn('data-dlux-table-tools', page)
        self.assertIn('data-dlux-downloads', page)


class ExcelTests(DownloadsTestCase):
    def test_the_page_as_it_is_on_screen(self):
        self.reader.profile.preferences = {'table_page_size': 10}
        self.reader.profile.save()
        for address in ('/volumes/', '/class/'):
            for query in ('', '?sort=title', '?sort=-title', '?per_page=20', '?title=v1',
                          *(['?page=2', '?sort=-title&page=2'] if address == '/volumes/' else [])):
                with self.subTest(address=address, query=query):
                    shown = self.shown(address + query)
                    self.assertTrue(shown)
                    self.assertEqual(self.titles(address + query, 'excel_page'), shown)

    def test_the_size_of_the_page_is_that_of_the_page(self):
        """Another list may have changed the person's page size since."""
        link = self.links('/volumes/')['excel_page']
        self.reader.profile.preferences = {'table_page_size': 10}
        self.reader.profile.save()
        self.assertEqual(len(self.sheet(self.client.get(f'/volumes/{link}'))), 21)
        self.reader.profile.refresh_from_db()
        self.assertEqual(self.reader.profile.preferences, {'table_page_size': 10})
        # A size that the table does not offer is no way around it.
        self.assertEqual(len(self.sheet(self.client.get('/volumes/?dlux_download=excel_page'))), 11)
        key = link.split('.')[1]
        self.assertEqual(len(self.sheet(self.client.get(f'/volumes/?dlux_download=excel_page.{key}.9999'))), 11)

    def test_the_view_never_sees_the_word(self):
        """`function_view` answers 400 to a word that it does not know."""
        self.assertEqual(self.client.get('/volumes/?dlux_downloads=1').status_code, 400)
        self.assertEqual(self.client.get('/volumes/?dlux_download=excel_page').status_code, 200)
        self.assertIn('text/html', self.client.get('/volumes/?dlux_download=everything')['Content-Type'])

    def test_a_redirect_an_error_and_an_own_file_stay(self):
        response = self.client.get('/volumes/?per_page=33&dlux_download=excel_page')
        self.assertEqual((response.status_code, response['Location']), (302, '/volumes/?per_page=20'))
        self.assertEqual(self.client.get('/class/?page=99&dlux_download=excel_page').status_code, 404)
        self.assertEqual(self.client.get('/volumes/?downloadexcel=1&dlux_download=excel_page').json(), self.shown('/volumes/'))
        self.assertEqual(self.client.post('/plain/?dlux_download=excel_page').status_code, 200)
        self.assertEqual(self.client.get('/volumes/?downloadexcel=1').json(), self.shown('/volumes/'))
        self.assertIn('Own Excel', self.page('/volumes/'))

    def test_a_table_that_the_page_does_not_show_gives_nothing(self):
        for address in ('/undrawn/', '/undrawn/?lost=1', '/undrawn-class/'):
            with self.subTest(address=address):
                self.assertNotIn('v29', self.page(address))
                key = table_downloads.table_key(None, VolumeTable([]))
                for kind in ('excel_page', f'excel_page.{key}', f'excel_page.{key}.20', 'files_page'):
                    self.refused(f'{address}{"&" if "?" in address else "?"}dlux_download={kind}', 'not available')
        self.client.force_login(self.admin)
        self.assertEqual(len(self.sheet(self.get('/undrawn/', 'excel_page'))), 21)

    def test_a_compressed_page_still_gives_its_file(self):
        from django.conf import settings

        with override_settings(MIDDLEWARE=[*settings.MIDDLEWARE, 'django.middleware.gzip.GZipMiddleware']):
            response = self.client.get('/volumes/?dlux_download=excel_page', headers={'accept-encoding': 'gzip'})
            self.assertEqual(len(self.sheet(response)), 21)

    def test_what_the_view_remembers_in_the_browser_stays(self):
        response = self.client.get('/all-tab/?kind=light&dlux_download=excel_page')
        self.assertEqual(len(self.sheet(response)), 15)
        self.assertEqual((response.cookies['seen'].value, response.cookies['seen']['max-age']), ('light', 60))
        refused = self.refused('/all-tab/?kind=every&dlux_download=excel_filtered', 'Search or filter')
        self.assertEqual(refused.cookies['seen'].value, 'every')

    def test_only_a_narrowed_list_gives_more_than_its_page(self):
        for address, narrowed in (
                ('/volumes/', False), ('/volumes/?sort=title&per_page=10&page=2', False), ('/volumes/?title=', False),
                ('/volumes/?order=title', False), ('/volumes/?title=v1', True), ('/volumes/?weight=3', True),
                ('/class/', False), ('/class/?kind=heavy', False), ('/class/?kind=nonsense', False), ('/class/?kind=light', True),
                ('/class/?title=v', True), ('/plain/?q=1', False), ('/all-tab/?kind=light', True), ('/all-tab/?kind=every', False),
                ('/all-tab/?kind=', False), ('/choice/?show=all', False), ('/choice/?show=heavy', True), ('/choice/?show=both', True)):
            with self.subTest(address=address):
                self.assertEqual('excel_filtered' in self.links(address), narrowed)
                asked = f'{address}{"&" if "?" in address else "?"}dlux_download=excel_filtered'
                if narrowed:
                    self.assertEqual(self.client.get(asked).status_code, 200)
                else:
                    self.refused(asked, 'Search or filter')
        self.assertEqual(self.titles('/volumes/?title=v&sort=-title&page=2', 'excel_filtered'), [f'v{n:02}' for n in range(29, -1, -1)])
        self.assertEqual(self.titles('/class/?kind=light&sort=title', 'excel_filtered'),
                         [f'v{n:02}' for n in range(30) if n % 7 < 3])

    def test_a_search_with_several_words(self):
        self.offer()
        Volume.objects.all().delete()
        press = Press.objects.create(name='Harbour press')
        for number, (title, of) in enumerate((('North lease', press), ('Lease', press), ('North', press), ('Lease, north', None), ('Tides', None)), 1):
            Volume.objects.create(title=title, number=number, press=of)
        words, plain = '/words/?keyword=lease+north+harbour&sort=number', '/words/?sort=number'
        self.assertIn('Records: 1', self.page(words))
        page = self.sheet(self.get(words, 'excel_page'))
        self.assertEqual([row[-1] for row in page], ['Missing word', None, 'north', 'lease', 'harbour'])
        self.assertEqual(page[0][:-1], self.sheet(self.get(plain, 'excel_page'))[0])
        self.assertEqual(self.sheet(self.get(words, 'excel_filtered')), [page[0][:-1], page[1][:-1]])
        for address in (words, '/words/?keyword=lease+north&sort=number'):
            table = words_table(address, self.reader)
            self.assertEqual([one.number for one in shown_rows(table, 'all')], [1] if address is words else [1, 4])
            self.assertEqual([one.number for one in shown_rows(table)], [1, 2, 3, 4] if address is words else [1, 4])

        # What was typed is no formula.
        typed = '/words/?keyword=north+harbour+%3D1%2B1'
        response = self.get(typed, 'excel_page')
        cells = [cell for row in load_workbook(BytesIO(response.content)).active.iter_rows(min_row=2) for cell in row[-1:]]
        self.assertEqual([(cell.value, cell.data_type) for cell in cells], [('=1+1', 's')] * 2)

        # Only the records with every word count towards the most, and without one there is no such file.
        with mock.patch.object(table_downloads, 'MAX_ROWS', 1):
            self.assertIn('excel_filtered', self.links(words))
        nothing = '/words/?keyword=tides+north+lease'
        self.assertEqual(set(self.links(nothing)), {'excel_page', 'files_page'})
        self.refused(f'{nothing}&dlux_download=excel_filtered', 'No data')

    def test_too_many_records_are_greyed_with_the_number(self):
        with mock.patch.object(table_downloads, 'MAX_ROWS', 25):
            page = self.page('/volumes/?title=v')
            self.assertIn('This list has 30 records and a file takes at most 25.', page)
            self.assertEqual(list(self.links('/volumes/?title=v')), ['excel_page', 'files_page'])
            self.refused('/volumes/?title=v&dlux_download=excel_filtered', '30 records')
            # A list without pages is one long page.
            self.assertEqual(self.links('/plain/?whole=1'), {})
            self.refused('/plain/?whole=1&dlux_download=excel_page', '30 records')

    def test_dates_numbers_and_text_as_such(self):
        Volume.objects.all().delete()
        volume = Volume.objects.create(title='=HYPERLINK("x")', number=5, published=date(2026, 12, 20), press=self.press)
        Volume.objects.create(title='bell\x07', number=2147483647, published=date(1850, 1, 1))
        self.client.force_login(self.admin)
        response = self.get('/volumes/?sort=number', 'excel_page')
        sheet = load_workbook(BytesIO(response.content)).active
        rows = list(sheet.values)
        self.assertEqual(rows[0], ('Title', 'Number', 'Published', 'Press', 'Worth'))
        self.assertEqual((rows[1][0], rows[1][1], rows[1][2].date(), rows[1][3], rows[1][4]), (volume.title, 5, volume.published, 'North', 0))
        self.assertEqual((sheet['A2'].data_type, sheet['C2'].is_date, sheet.freeze_panes), ('s', True, 'A2'))
        self.assertEqual(rows[2], ('bell', 2147483647, '1850-01-01', None, 0))
        self.assertEqual(as_cell(12345678901234567, {}), '12345678901234567')  # Excel keeps 15 digits of a number.
        self.assertFalse(sheet.sheet_view.rightToLeft)
        self.assertRegex(response['Content-Disposition'], r'filename="volumes_\d{4}-\d\d-\d\d\.xlsx"')

    def test_the_cells_that_a_project_draws(self):
        for query in ('', '?list=1'):
            rows = self.sheet(self.client.get(f'/plain/{query or "?"}&dlux_download=excel_page'))
            # No heading, no column; a box is none; `worth` is hidden from the reader and the number put away in `before_render()`.
            self.assertEqual(rows[0], ('Name of it', 'Price', 'Labels'))
            self.assertRegex(rows[1][1], r'^\d & more$')
        self.client.force_login(self.admin)
        rows = self.sheet(self.client.get('/plain/?dlux_download=excel_page'))
        self.assertEqual(rows[0], ('Name of it', 'Number', 'Price', 'Stars', 'Labels'))
        self.assertEqual(rows[1][3], '***')

    def test_chosen_columns(self):
        self.offer('excel_page', columns=('scan', 'press__rank', 'title', 'worth', 'lending_token', 'created_by', 'details', 'gone'))
        self.assertEqual(self.sheet(self.get('/volumes/', 'excel_page'))[0], ('Scan', 'Press · Rank', 'Title'))
        self.client.force_login(self.admin)
        self.assertEqual(self.sheet(self.get('/volumes/', 'excel_page'))[0], ('Scan', 'Press · Rank', 'Title', 'Worth'))
        # What the code puts away does not come back by the setting.
        self.offer('excel_page', columns=('title', 'number', 'note'))
        self.client.force_login(self.reader)
        self.assertEqual(self.sheet(self.get('/plain/', 'excel_page'))[0], ('Name of it',))

    def test_a_field_that_the_table_keeps_back_under_another_name(self):
        def heads(address, *columns):
            self.offer('excel_page', columns=columns)
            return self.sheet(self.get(address, 'excel_page'))[0]

        # Excluded for this reader, and drawn as stars: the column that shows the field is taken for it.
        self.assertEqual(heads('/masked/', 'title', 'weight', 'number', 'card', 'pk'), ('Title', 'Card', 'ID'))
        self.assertEqual(self.sheet(self.get('/masked/', 'excel_page'))[1][1], '****')
        self.assertEqual(heads('/hiding/', 'title', 'press__name', 'press_id', 'number'), ('Title',))
        # Another table shows it to other people. What this one names for its files is no secret.
        self.assertEqual(heads('/open/', 'title', 'weight', 'press__name'), ('Title',))
        with mock.patch.object(OpenTable.Meta, 'dlux_download_columns', ('weight',), create=True):
            self.assertEqual(heads('/open/', 'title', 'weight', 'press__name'), ('Title', 'Weight'))
        self.assertEqual(heads('/open/', 'title', 'scan'), ('Title', 'Scan'))
        self.client.force_login(self.admin)
        self.assertEqual(heads('/masked/', 'title', 'weight'), ('Title', 'Price'))
        self.assertEqual(heads('/hiding/', 'title', 'press__name', 'number'), ('Title', 'Press · Name', 'Number'))

    def test_rows_that_are_no_records(self):
        self.offer(columns=('title', 'weight'))
        self.assertEqual(self.sheet(self.get('/values/?sort=title', 'excel_page'))[:3], [('Title', 'Weight'), ('v00', 0), ('v01', 1)])
        self.refused('/values/?dlux_download=files_page', 'No valid files')

    def test_columns_that_somebody_put_away(self):
        def change(row):
            row.tables_config = normalize_tables_config({
                'downloads': {VOLUME: {'offer': ['excel_page']}},
                'columns': {VOLUME: {'hidden': ['press'], 'headers': {'title': {'labels': {'en': 'Name'}}}, 'order': ['published', 'title']}}})
        save_settings(change)
        cache.clear()
        clear_system_config_cache()
        self.assertEqual(self.sheet(self.get('/volumes/', 'excel_page'))[0], ('Published', 'Name', 'Number'))

        def chosen(row):
            row.tables_config = {**row.tables_config, 'downloads': {VOLUME: {'offer': ['excel_page'], 'columns': ['press', 'title']}}}
        save_settings(chosen)
        cache.clear()
        clear_system_config_cache()
        self.assertEqual(self.sheet(self.get('/volumes/', 'excel_page'))[0], ('Press', 'Name'))

    def test_a_hidden_field_is_nowhere(self):
        Ware.objects.create(name='Lamp', price=5, cost=77)
        self.offer('excel_page', model=WARE, columns=('name', 'cost', 'price', 'supplier_note'))
        self.assertEqual(self.sheet(self.get('/wares/', 'excel_page')), [('Name', 'Price'), ('Lamp', 5)])
        self.assertNotIn('77', str(ActivityLog.objects.values_list('details', flat=True)))
        self.offer('excel_page', model=WARE)
        self.assertEqual(self.sheet(self.get('/wares/', 'excel_page'))[0], ('Name', 'Price'))

    def test_linked_records_are_read_together_and_the_log_says_who(self):
        for number in range(12):
            Volume.objects.filter(number=number).update(press=Press.objects.create(name=f'P{number}'), weight=5)
        link = self.links('/class/?title=v')['excel_filtered']
        ActivityLog.objects.all().delete()
        with CaptureQueriesContext(connection) as asked:
            rows = self.sheet(self.client.get(f'/class/{link}'))
        self.assertGreater(len(rows), 21)
        # The page reads them one by one, as this view leaves it, the file all at once.
        self.assertEqual(sum('FROM "document_files_app_press"' in query['sql'] for query in asked), 20 + 1)
        logged = ActivityLog.objects.get(action='EXPORT')
        self.assertEqual((logged.created_by, logged.model_key, logged.details['count']), (self.reader, VOLUME, len(rows) - 1))
        self.assertRegex(logged.details['filename'], r'^volumes_[\d-]+\.xlsx$')

    def test_in_arabic(self):
        self.reader.profile.preferences = {'language': 'ar'}
        self.reader.profile.save()
        page = self.page('/volumes/')
        self.assertIn('ملف Excel لهذه الصفحة', page)
        sheet = load_workbook(BytesIO(self.get('/volumes/', 'excel_page').content)).active
        self.assertTrue(sheet.sheet_view.rightToLeft)

    def test_two_tables_on_a_page(self):
        for query in ('', '?p1=&p2=', '?title=v0', '?title=v0&p1=x&p2=x'):
            with self.subTest(query=query):
                page = self.page(f'/two/{query}')
                links = re.findall(r'href="(\?[^"]*dlux_download=(\w+)[^"]*)"', page)
                parts = [re.findall(r'<td[^>]*>\s*(v\d\d)\s*</td>', part) for part in page.split('class="dlux-table-shell"')[1:]]
                files = [self.sheet(self.client.get(f'/two/{link}')) for link, kind in links if kind == 'excel_page']
                self.assertEqual([[row[0] for row in rows[1:]] for rows in files], parts)
                # The filter stands before the first table only.
                self.assertEqual(sum(kind == 'excel_filtered' for _link, kind in links), 1 if 'title' in query else 0)
        self.refused('/two/?title=v0&dlux_download=excel_filtered.nothing', 'not available')


class FilesTests(DownloadsTestCase):
    def setUp(self):
        super().setUp()
        self.offer(model=PAPER, file_names={PAPER: {'prefix': 'none', 'fields': ['title']}})
        self.papers = [self.paper('a', 'pdf_file', 'attachment'), self.paper('b', 'pdf_file'), self.paper('c')]

    def paper(self, title, *fields):
        paper = Paper(title=title)
        for field in fields:
            getattr(paper, field).save('scan.pdf', ContentFile(f'{title} {field}'.encode()), save=False)
        paper.save()
        return paper

    def files(self):
        response = self.client.get('/papers/' + self.links('/papers/')['files_page'])
        self.assertEqual(response['Content-Type'], 'application/zip', response)
        archive = zipfile.ZipFile(BytesIO(b''.join(response)))
        return {name: archive.read(name) for name in archive.namelist()}

    def test_every_file_of_the_page(self):
        ActivityLog.objects.all().delete()
        self.assertEqual(self.files(), {'a.pdf': b'a pdf_file', 'a_Attachment.pdf': b'a attachment', 'b.pdf': b'b pdf_file'})
        logged = ActivityLog.objects.get(action='DOWNLOAD')
        self.assertEqual((logged.model_key, logged.details['count']), (PAPER, 3))
        self.assertRegex(logged.details['filename'], r'^papers_[\d-]+\.zip$')

    def test_one_file_is_sent_as_itself(self):
        Paper.objects.exclude(title='b').delete()
        response = self.client.get('/papers/?dlux_download=files_page')
        self.assertEqual((response['Content-Type'], response['Content-Disposition']), ('application/pdf', 'attachment; filename="b.pdf"'))
        self.assertEqual(b''.join(response), b'b pdf_file')
        # Something is missing: a file alone could not say so.
        self.papers[0].pdf_file.storage.delete(self.papers[0].pdf_file.name)
        Paper.all_objects.filter(title='a').update(deleted_at=None, attachment='')
        self.assertEqual(list(self.files()), ['b.pdf', 'Files left out.txt'])

    def test_a_missing_file_is_told(self):
        self.papers[0].pdf_file.storage.delete(self.papers[0].pdf_file.name)
        files = self.files()
        self.assertEqual(list(files), ['a_Attachment.pdf', 'b.pdf', 'Files left out.txt'])
        self.assertEqual(files['Files left out.txt'].decode('utf-8-sig').splitlines(), ['Missing on the server: 1', '- a.pdf'])
        for paper in self.papers[:2]:
            for file in filter(None, (paper.pdf_file, paper.attachment)):
                file.storage.delete(file.name)
        self.refused('/papers/?dlux_download=files_page', 'Missing on the server: 3')

    def test_a_document_file_follows_its_own_rules(self):
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        register_document_file(Paper, 'pdf_file', can_access=lambda request, paper, action: False if paper.title == 'a' else None)
        files = self.files()
        # The attachment of a document follows the document.
        self.assertEqual(list(files), ['b.pdf', 'Files left out.txt'])
        self.assertEqual(files['Files left out.txt'].decode('utf-8-sig').splitlines(), ['Not open to you: 2'])
        register_document_file(Paper, 'pdf_file', can_access=lambda request, paper, action: action != 'download')
        self.assertEqual(list(self.files()), ['a_Attachment.pdf', 'Files left out.txt'])
        register_document_file(Paper, 'pdf_file', queryset=lambda request, model: model.objects.filter(title='b'))
        self.assertEqual(list(self.files())[:1], ['b.pdf'])
        register_document_file(Paper, 'pdf_file', queryset=lambda request, model: model.objects.none(), public=lambda paper: paper.title == 'b')
        self.assertEqual(list(self.files())[:1], ['b.pdf'])
        register_document_file(Paper, 'pdf_file', queryset=lambda request, model: model.objects.none())
        self.refused('/papers/?dlux_download=files_page', 'Not open to you: 3')

    def test_a_folder_that_only_a_view_of_the_project_serves(self):
        with override_settings(DLUX_APP_ONLY_MEDIA=('papers/',)):
            self.refused('/papers/?dlux_download=files_page', 'Not open to you: 3')

    def test_a_storage_of_its_own_is_the_project_s_affair(self):
        from django.conf import settings
        from django.core.files.storage import FileSystemStorage

        field = Paper._meta.get_field('attachment')
        for folder, expected in ((settings.MEDIA_ROOT, ['a.pdf', 'a_Attachment.pdf', 'b.pdf']),
                                 (f'{settings.MEDIA_ROOT}/papers', ['a.pdf', 'b.pdf', 'Files left out.txt'])):
            with mock.patch.object(field, 'storage', FileSystemStorage(location=folder)):
                self.assertEqual(list(self.files()), expected)

    def test_a_field_hidden_from_the_reader(self):
        ware = Ware(name='Lamp')
        ware.contract.save('c.pdf', ContentFile(b'x'), save=False)
        ware.save()
        self.offer(model=WARE)
        self.assertEqual(list(self.links('/wares/')), ['excel_page'])
        self.refused('/wares/?dlux_download=files_page', 'not available')
        self.client.force_login(self.admin)
        self.assertIn('files_page', self.links('/wares/'))

    def test_only_the_chosen_file_fields_are_given(self):
        everything = {'a.pdf', 'a_Attachment.pdf', 'b.pdf'}
        for names, expected in ((None, everything), (['attachment', 'pdf_file'], everything), (['pdf_file'], {'a.pdf', 'b.pdf'}),
                                (['pdf_file', 'gone'], {'a.pdf', 'b.pdf'}), ('pdf_file', {'a.pdf', 'b.pdf'})):
            with self.subTest(names=names):
                self.offer(model=PAPER, files=names)
                self.assertEqual(set(self.files()), expected)
        # What the choice leaves out is not counted as missing, and is not even looked at.
        self.papers[0].attachment.storage.delete(self.papers[0].attachment.name)
        self.offer(model=PAPER, files=['pdf_file'])
        self.assertEqual(set(self.files()), {'a.pdf', 'b.pdf'})
        self.offer(model=PAPER, files=['attachment'])
        self.refused('/papers/?dlux_download=files_page', 'Missing on the server: 1')
        # Records whose chosen field is empty have nothing to give.
        Paper.objects.update(attachment='')
        self.refused('/papers/?dlux_download=files_page', 'No valid files')

    def test_a_choice_of_which_nothing_is_left_gives_nothing(self):
        for names in (['gone'], [], {'pdf_file': 1}, 7):
            with self.subTest(names=names):
                self.offer(model=PAPER, files=names)
                self.assertEqual(list(self.links('/papers/')), ['excel_page'])
                self.refused('/papers/?dlux_download=files_page', 'not available')

    def test_the_project_names_its_file_fields_until_something_is_chosen(self):
        with mock.patch.object(PaperTable.Meta, 'dlux_download_files', 'attachment', create=True):
            self.offer(model=PAPER)
            self.assertEqual(self.client.get('/papers/?dlux_download=files_page')['Content-Disposition'],
                             'attachment; filename="a_Attachment.pdf"')
            self.offer(model=PAPER, files=['pdf_file'])
            self.assertEqual(set(self.files()), {'a.pdf', 'b.pdf'})
        with mock.patch.object(PaperTable.Meta, 'dlux_download_files', ('gone',), create=True):
            self.offer(model=PAPER)
            self.assertNotIn('files_page', self.links('/papers/'))

    def test_the_choice_only_narrows(self):
        ware = Ware(name='Lamp')
        ware.contract.save('c.pdf', ContentFile(b'x'), save=False)
        ware.save()
        self.offer(model=WARE, files=['contract'])
        self.assertEqual(list(self.links('/wares/')), ['excel_page'])
        self.refused('/wares/?dlux_download=files_page', 'not available')
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        register_document_file(Paper, 'pdf_file', can_access=lambda request, paper, action: paper.title != 'a')
        self.offer(model=PAPER, files=['pdf_file'])
        self.assertEqual(list(self.files()), ['b.pdf', 'Files left out.txt'])
        # A choice in an import cannot reach the original of a picture either.
        portrait = Portrait(name='Ann')
        for field in ('photo_original', 'paper'):
            getattr(portrait, field).save('ann.pdf', ContentFile(field.encode()), save=False)
        portrait.save()
        self.offer(model=Portrait._meta.label_lower, files=['photo_original'])
        self.refused('/portraits/?dlux_download=files_page', 'not available')

    def test_a_file_whose_column_the_project_keeps_from_the_reader(self):
        everything, without = {'a.pdf', 'a_Attachment.pdf', 'b.pdf'}, {'a.pdf', 'b.pdf'}

        class WithColumns(PaperTable):
            class Meta(PaperTable.Meta):
                fields = ('title', 'pdf_file', 'attachment')

        class Hiding(WithColumns):
            Meta = WithColumns.Meta

            def before_render(self, request):
                if not request.user.is_superuser:
                    self.columns.hide('attachment')

        class Excluding(WithColumns):
            Meta = WithColumns.Meta

            def __init__(self, *args, request=None, **kwargs):
                super().__init__(*args, request=request, exclude=() if request.user.is_superuser else ('attachment',), **kwargs)

        class OtherName(PaperTable):
            Meta = PaperTable.Meta
            letter = tables.Column(accessor='attachment', verbose_name='Letter')

            def before_render(self, request):
                self.columns['letter'].column.visible = request.user.is_superuser

        class ShownElsewhere(Hiding):
            Meta = Hiding.Meta
            letter = tables.Column(accessor='attachment', verbose_name='Letter')

        class NotInExcel(PaperTable):
            Meta = PaperTable.Meta
            attachment = tables.Column(exclude_from_export=True)

        for table, expected in ((WithColumns, everything), (Hiding, without), (Excluding, without), (OtherName, without),
                                (ShownElsewhere, everything), (NotInExcel, everything), (PaperTable, everything)):
            for chosen in (None, ['pdf_file', 'attachment']):
                with self.subTest(table=table.__name__, chosen=chosen), mock.patch(f'{__name__}.PaperTable', table):
                    self.offer(model=PAPER, files=chosen)
                    self.assertEqual(set(self.files()), expected)
        with mock.patch(f'{__name__}.PaperTable', Hiding):
            self.offer(model=PAPER, files=['attachment'])
            self.assertEqual(list(self.links('/papers/')), ['excel_page'])
            self.refused('/papers/?dlux_download=files_page', 'not available')
        # Put away by an administrator: a matter of looks.
        with mock.patch(f'{__name__}.PaperTable', WithColumns):
            self.offer(model=PAPER, file_names={})
            save_settings(lambda row: setattr(row, 'tables_config', normalize_tables_config({
                **row.tables_config, 'columns': {PAPER: {'hidden': ['attachment']}}})) or row, keys=(('tables_config',),))
            clear_system_config_cache()
            self.assertNotIn('data-dlux-table-col="attachment"', self.page('/papers/'))
            self.assertEqual(len(self.files()), 3)
        self.client.force_login(self.admin)
        for table in (Hiding, Excluding, OtherName):
            with self.subTest(table=table.__name__, user='admin'), mock.patch(f'{__name__}.PaperTable', table):
                self.offer(model=PAPER)
                self.assertEqual(len(self.files()), 3)

    def test_a_file_field_that_the_table_leaves_out_for_everybody(self):
        class Without(PaperTable):
            class Meta(PaperTable.Meta):
                exclude = ('attachment',)

        class Naming(Without):
            class Meta(Without.Meta):
                dlux_download_files = ('pdf_file', 'attachment')

        for table, expected in ((Without, {'a.pdf', 'b.pdf'}), (Naming, {'a.pdf', 'a_Attachment.pdf', 'b.pdf'})):
            with self.subTest(table=table.__name__), mock.patch(f'{__name__}.PaperTable', table):
                self.offer(model=PAPER)
                self.assertEqual(set(self.files()), expected)

    def test_the_name_says_nothing_that_the_list_keeps_back(self):
        volume = Volume.objects.get(title='v29')
        volume.scan.save('x.pdf', ContentFile(b'x'))

        def name(address):
            return self.client.get(f'{address}?dlux_download=files_page')['Content-Disposition'].partition('filename=')[2].strip('"')

        standard = 'Volume_Scan_29_2026-01-03.pdf'
        for rule, names in (({}, (f'Volume_Scan_{volume.pk}_2026-01-03.pdf', f'Volume_Scan_{volume.pk}.pdf', standard)),
                            ({VOLUME: {'prefix': 'none', 'fields': ['number', 'published', 'press__name', 'title']}},
                             (f'{volume.pk}_2026-01-03_v29.pdf', f'{volume.pk}_v29.pdf', '29_2026-01-03_North_v29.pdf'))):
            self.offer(file_names=rule)
            self.client.force_login(self.reader)
            with self.subTest(rule=rule):
                ActivityLog.objects.all().delete()
                self.assertEqual(name('/masked/'), names[0])
                self.assertEqual(ActivityLog.objects.get(action='DOWNLOAD').details['filename'], names[0])
                self.assertEqual(name('/open/'), names[1])
                self.assertNotRegex(name('/hiding/'), r'(^|_)29_')  # The number, not the day of a date.
                self.assertNotIn('North', name('/hiding/'))
                self.assertEqual(name('/volumes/'), names[2])

    def test_a_file_that_media_refuses_is_not_given(self):
        self.offer(model=Portrait._meta.label_lower)
        portrait = Portrait(name='Ann')
        portrait.paper.save('ann.pdf', ContentFile(b'ann'), save=False)
        portrait.save()
        self.addCleanup(unregister_document_file, Paper, 'pdf_file')
        register_document_file(Paper, 'pdf_file', can_access=lambda request, paper, action: False)
        self.assertEqual(b''.join(self.client.get('/portraits/?dlux_download=files_page')), b'ann')
        beside = portrait.paper.storage.save('papers/letter.pdf', ContentFile(b'letter'))
        for name in (self.papers[0].pdf_file.name, self.papers[0].pdf_file.name.upper(), self.papers[0].attachment.name, beside):
            with self.subTest(name=name):
                Portrait.objects.update(paper=name)
                self.refused('/portraits/?dlux_download=files_page', 'Not open to you: 1')

    def test_too_much_for_one_download(self):
        with mock.patch.object(table_downloads, 'MAX_FILE_BYTES', 20):
            self.refused('/papers/?dlux_download=files_page', 'one download takes at most')

    def test_the_answer_is_not_put_together_in_memory(self):
        with mock.patch('dlux.utils.zip_stream.CHUNK_SIZE', 4):
            response = self.client.get('/papers/?dlux_download=files_page')
            pieces = list(response)
        self.assertGreater(len(pieces), 5)
        self.assertNotIn('Content-Length', response)
