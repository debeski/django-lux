"""The order of a table's rows: one default, equal rows, empty values, clicks, hidden fields and downloads."""
import html
import re
from datetime import date, timedelta
from io import BytesIO
from unittest import mock
from urllib.parse import quote

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db import connection
from django.db.models import Count, F, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce, Lower
from django.http import HttpResponse, JsonResponse
from django.template import Context, Template
from django.test import RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django_filters.views import FilterView
from django_tables2.data import TableQuerysetData

from dlux.fetcher import fetch_excel, fetch_file
from dlux.models import SystemSettings
from dlux.ribbon import Ribbon, RibbonAction, RibbonMixin, build_action, build_ribbon
from dlux.ribbon.build import with_page_sizes, with_table_sorting
from dlux.system.table_columns import MAX_ORDER_KEYS
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import LentVolume, Press, ShelfLabel, Volume
from dlux.urls import urlpatterns as dlux_urls
from dlux.utils import shown_rows
from dlux.utils.config import clear_system_config_cache
from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

User = get_user_model()
KEY = Volume._meta.label_lower


class VolumeTable(DluxTable):
    """Shows no date: an order may still go by it."""
    summary = tables.Column(empty_values=())

    class Meta(DluxTable.Meta):
        model = Volume
        fields = ('title', 'number', 'press', 'weight')


class TableOrderTestCase(TestCase):
    def setUp(self):
        for clear in (cache.clear, clear_system_config_cache):
            clear()
            self.addCleanup(clear)
        reported = mock.patch('dlux.utils.table_order._reported', set())
        reported.start()
        self.addCleanup(reported.stop)
        self.reader = User.objects.create_user('reader')
        self.admin = User.objects.create_superuser('admin')

    def choose(self, *sorting, key=KEY, **overlay):
        """What an administrator saves in the Tables and data step."""
        instance = SystemSettings.load()
        instance.tables_config = {**instance.tables_config, 'columns': {key: {'sorting': list(sorting), **overlay}}}
        instance.save()
        clear_system_config_cache()

    def request(self, query='', user=None):
        request = RequestFactory().get(f'/volumes/?{query}')
        request.user = user or self.reader
        request.session = {}
        return request

    def table(self, rows=None, query='', user=None, table_class=VolumeTable, **kwargs):
        return table_class(Volume.objects.all() if rows is None else rows, request=self.request(query, user), **kwargs)

    def titles(self, *args, **kwargs):
        # '#3' is the third volume of a test, whose title is blank; PostgreSQL gives it another number.
        return ['#3' if str(row).startswith('#') else str(row) for row in self.table(*args, **kwargs).data]

    def ordered_by(self, table):
        sql = str(table.data.data.query)
        return sql.partition(' ORDER BY ')[2].replace('"document_files_app_volume".', '').replace('"', '')


class SourcesTests(TableOrderTestCase):
    def setUp(self):
        super().setUp()
        for title, number, day in (('b', 1, 3), ('c', 2, 1), ('a', 3, 2)):
            Volume.objects.create(title=title, number=number, published=date(2026, 1, day), weight=5)

    def test_the_first_source_that_says_something_counts(self):
        class Declared(VolumeTable):
            class Meta(VolumeTable.Meta):
                order_by = ('-published',)

        by_title = Volume.objects.order_by('title')
        self.assertEqual(self.titles(), ['a', 'c', 'b'])  # Last added first.
        with mock.patch.object(Volume._meta, 'ordering', ['published']):
            self.assertEqual(self.titles(), ['c', 'a', 'b'])
            self.assertEqual(self.titles(by_title), ['a', 'b', 'c'])
        self.assertEqual(self.titles(by_title, table_class=Declared), ['b', 'a', 'c'])
        self.assertEqual(self.titles(by_title, table_class=Declared, order_by='-number'), ['a', 'c', 'b'])
        self.choose('number')
        self.assertEqual(self.titles(by_title, table_class=Declared, order_by='-number'), ['b', 'c', 'a'])
        self.assertEqual(self.titles(by_title, 'sort=-title', table_class=Declared), ['c', 'b', 'a'])

    def test_a_field_that_is_no_column_can_decide(self):
        self.choose('-published')
        table = self.table()
        self.assertNotIn('published', table.columns)
        self.assertEqual([row.title for row in table.data], ['b', 'a', 'c'])
        self.assertEqual(tuple(table.order_by), ())
        # An address can only name columns.
        self.assertEqual(self.titles(query='sort=published'), ['b', 'a', 'c'])

    def test_a_view_that_draws_its_ordered_rows_as_cards(self):
        self.choose('-title')
        by_number = Volume.objects.order_by('number')
        for rows, paginate, footer, expected in (
                (by_number, False, True, 'bca'), (by_number, None, True, 'cba'), (by_number, False, False, 'cba'),
                (Volume.objects.all(), False, True, 'cba')):
            with self.subTest(paginate=paginate, footer=footer, rows=str(rows.query.order_by)):
                request = self.request()
                table = VolumeTable(rows, request=request, dlux_show_footer=footer)
                tables.RequestConfig(request, paginate=paginate).configure(table)
                self.assertEqual(''.join(row.record.title for row in table.rows), expected)
        request = self.request('sort=title')
        table = VolumeTable(by_number, request=request)
        tables.RequestConfig(request, paginate=False).configure(table)
        self.assertEqual(''.join(row.record.title for row in table.rows), 'abc')

    def test_a_table_class_that_adds_an_order_of_its_own_behind_every_order(self):
        class NewestFirst(VolumeTable):
            class Meta(VolumeTable.Meta):
                pass

            @property
            def order_by(self):
                return super().order_by

            @order_by.setter
            def order_by(self, value):
                tables.Table.order_by.fset(self, value)
                self.data.data = self.data.data.order_by(*self.data.data.query.order_by, '-published')

        Volume.objects.update(weight=1)
        Volume.objects.create(title='d', number=2, published=date(2026, 1, 4), weight=1)
        rows = Volume.objects.order_by('-published')
        for saved, query, expected in ((['weight'], '', 'dbac'), (['number'], '', 'bdca'), (['title'], 'sort=weight', 'dbac'),
                                       (['title'], 'sort=-number', 'adcb'), ([], '', 'dbac'), ([], 'sort=number', 'bdca')):
            with self.subTest(saved=saved, query=query):
                self.choose(*saved)
                self.assertEqual(''.join(self.titles(rows, query, table_class=NewestFirst)), expected)
        # Another class keeps the saved sorting behind the pressed header.
        self.choose('title')
        self.assertEqual(self.titles(rows, 'sort=weight'), ['a', 'b', 'c', 'd'])

    def test_the_header_of_the_column_that_shows_the_field_has_the_mark(self):
        class Shelf(VolumeTable):
            last = tables.Column(accessor='published')

            class Meta(VolumeTable.Meta):
                fields = ('title', 'last')
                order_by = ('-published',)

        self.assertEqual(tuple(self.table(table_class=Shelf).order_by), ('-last',))
        self.assertEqual(self.titles(table_class=Shelf), ['b', 'a', 'c'])
        self.choose('published')
        self.assertEqual(tuple(self.table(table_class=Shelf).order_by), ('last',))

    def test_a_key_that_cannot_be_used_is_skipped_and_the_others_stay(self):
        self.choose('summary', 'nothing', 'title__nothing', 'labels', '-published')
        with self.assertLogs('dlux', 'WARNING') as logged:
            self.assertEqual(self.titles(), ['b', 'a', 'c'])
        self.assertEqual(len(logged.output), 4)
        with self.assertNoLogs('dlux', 'WARNING'):  # Once is enough.
            self.assertEqual(self.titles(), ['b', 'a', 'c'])
        self.choose('nothing')
        with mock.patch('dlux.utils.table_order._reported', set()), self.assertLogs('dlux', 'WARNING'):
            self.assertEqual(self.titles(Volume.objects.order_by('title')), ['a', 'b', 'c'])

    def test_several_keys_in_order_of_importance(self):
        Volume.objects.create(title='d', number=2, published=date(2026, 1, 3))
        self.choose('-published', '-number', 'title')
        self.assertEqual(self.titles(), ['d', 'b', 'a', 'c'])
        self.assertEqual(self.ordered_by(self.table()).count(','), 4)  # With the blank text and the key.

    def test_a_column_goes_before_a_field_of_its_name(self):
        class Named(VolumeTable):
            published = tables.Column(accessor='title')

            class Meta(VolumeTable.Meta):
                pass

        class Computed(VolumeTable):
            number = tables.Column(accessor='summary', orderable=False)

            class Meta(VolumeTable.Meta):
                pass

        self.choose('published')
        self.assertEqual(self.titles(table_class=Named), ['a', 'b', 'c'])
        self.choose('number')
        self.assertEqual(self.titles(table_class=Computed), ['b', 'c', 'a'])

    def test_the_code_can_keep_its_order(self):
        class Fixed(VolumeTable):
            class Meta(VolumeTable.Meta):
                order_by = ('-published',)
                dlux_default_order = False

        class Still(Fixed):
            class Meta(Fixed.Meta):
                orderable = False
                dlux_default_order = True

        self.choose('title')
        self.assertEqual(self.titles(table_class=Fixed), ['b', 'a', 'c'])
        self.assertEqual(self.titles(table_class=Fixed, query='sort=title'), ['a', 'b', 'c'])
        self.assertEqual(self.titles(table_class=Still, query='sort=title'), ['b', 'a', 'c'])

    def test_tables_that_dlux_does_not_draw_stay_as_they_are(self):
        class Own(VolumeTable):
            class Meta(VolumeTable.Meta):
                dlux_table = False
                order_by = ('title', 'published')

        self.choose('-title')
        table = self.table(table_class=Own)
        self.assertEqual(self.ordered_by(table), 'title ASC')
        self.assertFalse(hasattr(table, 'dlux_order'))

    def test_a_changed_order_by_of_the_code_counts_as_a_click(self):
        self.choose('-published')
        table = self.table()
        table.order_by = 'title'
        self.assertEqual([row.title for row in table.data], ['a', 'b', 'c'])
        table.order_by = None
        self.assertEqual([row.title for row in table.data], ['b', 'a', 'c'])

    def test_no_query_is_added(self):
        def count():
            with CaptureQueriesContext(connection) as queries:
                self.table(query='sort=title').as_html(self.request())
            return len(queries)

        before = count()
        self.choose('-published', 'press', 'number')
        self.assertEqual(count(), before)


class EqualAndEmptyTests(TableOrderTestCase):
    def test_equal_records_keep_one_place_over_the_pages(self):
        for number in range(60):
            Volume.objects.create(title=f'{number:02}', published=date(2026, 1, 1))
        for sorting, first in (('-published', '59'), ('published', '00')):
            self.choose(sorting)
            read = []
            for page in (1, 2, 3):
                table = self.table(query=f'page={page}')
                read += [row.title for row in table.page.object_list.data]
            self.assertEqual(read[0], first)
            self.assertEqual(sorted(read), [f'{number:02}' for number in range(60)])

    def test_the_last_key_is_added_once_and_only_where_it_can_decide(self):
        for rows, order in (
            (Volume.objects.order_by('weight'), 'weight ASC, id ASC'),
            (Volume.objects.order_by('-weight'), 'weight DESC, id DESC'),
            (Volume.objects.order_by('-weight', 'pk'), 'weight DESC, id ASC'),
            (Volume.objects.order_by('id', 'weight'), 'id ASC'),
            (Volume.objects.order_by(F('pk').desc()), 'id DESC'),
            (Volume.objects.order_by('weight', '-weight'), 'weight ASC, id ASC'),
            (Volume.objects.order_by('?'), 'RANDOM() ASC' if connection.vendor == 'postgresql' else 'RAND() ASC'),
        ):
            with self.subTest(order=order):
                self.assertEqual(self.ordered_by(self.table(rows)), order)

    def test_a_key_without_a_sequence_goes_by_the_time_of_entry(self):
        class LentTable(DluxTable):
            class Meta(DluxTable.Meta):
                model = LentVolume
                fields = ('name',)

        for days, name in ((2, 'middle'), (1, 'last'), (3, 'first')):
            row = LentVolume.objects.create(name=name)
            LentVolume.objects.filter(pk=row.pk).update(lent_at=timezone.now() - timedelta(days=days))
        self.assertEqual(self.titles(LentVolume.objects.all(), table_class=LentTable), ['last', 'middle', 'first'])
        with mock.patch.object(LentVolume._meta.get_field('lent_at'), 'auto_now_add', False):
            table = self.table(LentVolume.objects.all(), table_class=LentTable)
            self.assertTrue(self.ordered_by(table).endswith('.code DESC'), self.ordered_by(table))

    def make_some_empty(self):
        press = Press.objects.create(name='Oak', rank=1), Press.objects.create(name='Elm', rank=2)
        Volume.objects.create(title='a', number=1, published=date(2026, 1, 1), press=press[0])
        Volume.objects.create(title='b', number=2, published=date(2026, 1, 2), press=press[1])
        Volume.objects.create()

    def test_empty_values_come_last_both_ways_for_every_source(self):
        self.make_some_empty()
        for name in ('title', 'number', 'published', 'press', 'press__name'):
            for alias in (name, f'-{name}'):
                with self.subTest(alias=alias):
                    self.assertEqual(self.titles(Volume.objects.order_by(alias))[-1], '#3')
                    self.assertEqual(self.titles(Volume.objects.order_by(F(name).asc()))[-1], '#3')
                    self.choose(alias)
                    self.assertEqual(self.titles()[-1], '#3')
                    self.choose()
                    if name in VolumeTable.base_columns:
                        self.assertEqual(self.titles(query=f'sort={alias}')[-1], '#3')

    def test_only_what_can_be_empty_gets_an_empty_key(self):
        for alias, order in (('-weight', 'weight DESC, id DESC'), ('-number', 'number DESC NULLS LAST, id DESC'),
                             ('title', "NULLIF(title, '') ASC NULLS LAST, id ASC")):
            self.choose(alias)
            self.assertEqual(self.ordered_by(self.table()), order)

    def test_a_link_as_text_goes_by_the_order_of_its_model_and_as_f_by_its_key(self):
        self.make_some_empty()
        self.assertEqual(self.titles(Volume.objects.order_by('press')), ['b', 'a', '#3'])
        self.assertEqual(self.titles(Volume.objects.order_by(F('press'))), ['a', 'b', '#3'])
        self.assertEqual(self.titles(Volume.objects.order_by('press_id')), ['a', 'b', '#3'])

    def test_a_term_that_says_where_empty_ones_go_is_kept(self):
        self.make_some_empty()
        self.assertEqual(self.titles(Volume.objects.order_by(F('published').desc(nulls_first=True))), ['#3', 'b', 'a'])
        self.assertEqual(self.titles(Volume.objects.order_by(Lower('title').desc())), ['b', 'a', '#3'])

    def test_a_reversed_order_keeps_its_direction_and_its_empty_ones_last(self):
        self.make_some_empty()
        self.assertEqual(self.titles(Volume.objects.order_by('published').reverse()), ['b', 'a', '#3'])
        self.assertEqual(self.titles(Volume.objects.order_by(F('published').desc()).reverse()), ['a', 'b', '#3'])
        self.assertEqual(self.titles(Volume.objects.order_by('-press').reverse()), ['b', 'a', '#3'])

    def test_terms_that_cannot_be_looked_into_stay(self):
        self.make_some_empty()
        label = ShelfLabel.objects.create(name='x')
        Volume.objects.get(title='a').labels.add(label)
        self.assertEqual(self.titles(Volume.objects.filter(labels__name='x').order_by('labels__name')), ['a'])
        raw = Volume.objects.extra(select={'twice': 'number * 2'}).order_by('-twice')
        # Where the empty one goes is up to the database here.
        self.assertEqual([title for title in self.titles(raw) if title != '#3'], ['b', 'a'])
        self.assertEqual(self.titles(raw, 'sort=title'), ['a', 'b', '#3'])


class ClickTests(TableOrderTestCase):
    def setUp(self):
        super().setUp()
        for title, weight, day in (('b', 1, 1), ('a', 1, 2), ('c', 2, 3), ('d', 2, 4)):
            Volume.objects.create(title=title, weight=weight, published=date(2026, 1, day))
        self.choose('-published')

    def test_the_default_order_follows_the_clicked_column(self):
        self.assertEqual(self.titles(), ['d', 'c', 'a', 'b'])
        self.assertEqual(self.titles(query='sort=weight'), ['a', 'b', 'd', 'c'])
        self.assertEqual(self.titles(query='sort=-weight'), ['d', 'c', 'a', 'b'])
        self.assertEqual(self.titles(query='sort=weight&sort=title'), ['a', 'b', 'c', 'd'])
        self.assertEqual(tuple(self.table(query='sort=weight').order_by), ('weight',))

    def test_what_is_no_column_to_sort_by_is_no_click(self):
        for name in ('summary', 'nothing', 'published', '', '-', 'weight__gt', 'worth', 'pk'):
            table = self.table(query=f'sort={name}')
            self.assertEqual([row.title for row in table.data], ['d', 'c', 'a', 'b'], name)
            self.assertEqual(tuple(table.order_by), ())
            table.as_html(self.request())

    def test_a_header_without_a_field_is_no_link(self):
        class Linked(VolumeTable):
            marks = tables.Column(accessor='labels')

        table = self.table(table_class=Linked)
        self.assertEqual([c.name for c in table.columns if c.orderable], ['title', 'number', 'press', 'weight'])
        with mock.patch.object(Press._meta, 'ordering', ['volumes__title']):
            self.assertFalse(self.table().columns['press'].orderable)
            self.assertEqual(self.titles(query='sort=press'), ['d', 'c', 'a', 'b'])

    def test_a_column_of_the_view_is_not_changed_for_the_next_request(self):
        column = tables.Column(accessor='summary')
        table = self.table(extra_columns=[('more', column)])
        self.assertFalse(table.columns['more'].orderable)
        self.assertIsNone(column.orderable)

    def test_configured_twice_is_the_same_as_once(self):
        request = self.request('sort=weight')
        table = VolumeTable(Volume.objects.all(), request=request)
        once = self.ordered_by(table)
        tables.RequestConfig(request, paginate={'per_page': 20}).configure(table)
        self.assertEqual(self.ordered_by(table), once)
        tables.RequestConfig(self.request('sort=nothing')).configure(table)
        self.assertEqual([row.title for row in table.data], ['d', 'c', 'a', 'b'])

    def test_two_tables_of_one_model_are_clicked_apart(self):
        query = 'a-sort=title&sort=weight'
        self.assertEqual(self.titles(query=query, prefix='a-'), ['a', 'b', 'c', 'd'])
        self.assertEqual(self.titles(query=query), ['a', 'b', 'd', 'c'])
        self.assertEqual(self.titles(query=query, prefix='b-'), ['d', 'c', 'a', 'b'])

    def test_an_address_names_no_column_that_the_code_hides(self):
        class Concealing(VolumeTable):
            published = tables.Column(visible=False)

            class Meta(VolumeTable.Meta):
                pass

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.columns.hide('weight')

        self.choose('title')
        request = self.request('sort=-published')
        table = Concealing(Volume.objects.all(), request=request)
        self.assertEqual([row.title for row in table.data], ['a', 'b', 'c', 'd'])
        table.order_by = '-published'  # The code itself may.
        self.assertEqual([row.title for row in table.data], ['d', 'c', 'a', 'b'])
        request = self.request('sort=-weight')
        table = Concealing(Volume.objects.all(), request=request)
        tables.RequestConfig(request).configure(table)
        self.assertEqual([row.title for row in table.data], ['a', 'b', 'c', 'd'])
        self.choose('title', hidden=['weight'])
        self.assertEqual(self.titles(query='sort=-weight'), ['c', 'd', 'a', 'b'])

    def test_an_order_method_with_sql_of_its_own(self):
        class Raw(VolumeTable):
            class Meta(VolumeTable.Meta):
                pass

            def order_summary(self, rows, is_descending):
                return rows.extra(order_by=['-title' if is_descending else 'title']), True

        self.assertEqual(self.titles(query='sort=-summary', table_class=Raw), ['d', 'c', 'b', 'a'])

        class ByTable(VolumeTable):
            class Meta(VolumeTable.Meta):
                pass

            def order_summary(self, rows, is_descending):
                return rows.extra(order_by=[f"{'-' * is_descending}{Volume._meta.db_table}.title"]), True

        self.assertEqual(self.titles(query='sort=-summary', table_class=ByTable), ['d', 'c', 'b', 'a'])
        self.assertEqual(self.titles(query='sort=summary', table_class=ByTable), ['a', 'b', 'c', 'd'])

    def test_an_order_method_keeps_what_it_adds_and_the_default_follows(self):
        class Methodical(VolumeTable):
            class Meta(VolumeTable.Meta):
                pass

            def order_summary(self, rows, is_descending):
                return rows.annotate(heavy=F('weight') * 10).order_by('-heavy' if is_descending else 'heavy'), True

        table = self.table(query='sort=-summary', table_class=Methodical)
        self.assertEqual([(row.title, row.heavy) for row in table.data], [('d', 20), ('c', 20), ('a', 10), ('b', 10)])
        self.choose('summary', '-title')
        self.assertEqual(self.titles(table_class=Methodical), ['b', 'a', 'd', 'c'])

    def test_the_headers_show_the_order_in_force(self):
        self.choose('-weight', 'published', 'title')
        self.assertEqual(tuple(self.table().order_by), ('-weight', 'title'))
        self.assertEqual(self.table().columns['weight'].order_by_alias.next, 'weight')
        self.choose()
        self.assertEqual(tuple(self.table(Volume.objects.order_by('-weight', 'title', '-pk')).order_by), ('-weight', 'title'))
        self.assertEqual(tuple(self.table(Volume.objects.order_by('published', 'title')).order_by), ())

        class Pair(DluxTable):
            both = tables.Column(accessor='title', order_by=('weight', '-title'))

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('both',)

        self.assertEqual(tuple(self.table(Volume.objects.order_by('weight', '-title'), table_class=Pair).order_by), ('both',))
        self.assertEqual(tuple(self.table(Volume.objects.order_by('-weight', 'title'), table_class=Pair).order_by), ('-both',))


class HeaderTests(TableOrderTestCase):
    """What the headers show, and where up, down and back lead."""

    def setUp(self):
        super().setUp()
        for title, weight, day in (('b', 1, 1), ('a', 1, 2), ('c', 2, 3), ('d', 2, 4)):
            Volume.objects.create(title=title, weight=weight, published=date(2026, 1, day))

    def headers(self, table=None, request=None, language='en', **kwargs):
        """``{column: (icon, aria-sort, address, what is said)}`` of the page as it is drawn."""
        request = request or (table.request if table else self.request(kwargs.pop('query', '')))
        table = table or kwargs.pop('table_class', VolumeTable)(Volume.objects.all(), request=request, **kwargs)
        request.session['lang'] = language
        page = Template('{% load django_tables2 %}{% render_table table %}').render(Context({'table': table, 'request': request}))
        found = {}
        for name, attributes, cell in re.findall(r'<th[^>]*data-dlux-table-col="(\w+)"([^>]*)>(.*?)</th>', page, re.S):
            link = re.search(r'<a\s+href="([^"]*)".*?title="([^"]*)"\s+aria-description="([^"]*)"', cell, re.S)
            if link:
                self.assertEqual(link.group(2), link.group(3))
                found[name] = (re.search(r'bi-arrow-([\w-]+) dlux-table-sort-icon', cell).group(1),
                               ''.join(re.findall(r'aria-sort="(\w+)"', attributes)),
                               html.unescape(link.group(1)), link.group(2))
        return found

    def walk(self, name, presses, query='', **kwargs):
        """The addresses that pressing the header of ``name`` again and again leads to."""
        seen = []
        for _press in range(presses):
            query = self.headers(query=query, **kwargs)[name][2].removeprefix('?')
            seen.append(query)
        return seen

    def test_up_down_and_back(self):
        self.choose('-weight', 'title')
        self.assertEqual(self.walk('number', 4), ['sort=number', 'sort=-number', '', 'sort=number'])
        self.assertEqual(self.walk('title', 3), ['sort=title', 'sort=-title', ''])
        self.assertEqual(self.walk('weight', 3), ['sort=weight', '', 'sort=weight'])
        # From another column the first one of the default goes back at once: that is its own order.
        self.assertEqual(self.walk('weight', 1, query='sort=title'), [''])
        self.assertEqual(self.walk('weight', 2, query='sort=-weight'), ['sort=weight', ''])
        self.assertEqual(self.walk('title', 1, query='sort=summary'), ['sort=title'])  # An address that is no click.
        self.assertEqual(self.walk('weight', 1, query='sort=summary'), ['sort=weight'])

    def test_arrows_and_what_is_said(self):
        self.choose('-weight', 'title')
        self.assertEqual(self.headers(), {
            'title': ('up', '', '?sort=title', 'Sort ascending'),
            'number': ('down-up', '', '?sort=number', 'Sort ascending'),
            'press': ('down-up', '', '?sort=press', 'Sort ascending'),
            'weight': ('down', 'descending', '?sort=weight', 'Sort ascending'),
        })
        clicked = self.headers(query='sort=number')
        self.assertEqual(clicked['number'], ('up', 'ascending', '?sort=-number', 'Sort descending'))
        # The default order goes on behind the clicked column.
        self.assertEqual(clicked['weight'], ('down', '', '?', 'Back to the default sorting'))
        self.assertEqual(clicked['title'][:2], ('up', ''))
        clicked = self.headers(query='sort=-title', language='ar')
        self.assertEqual(clicked['title'], ('down', 'descending', '?', 'العودة إلى الفرز الافتراضي'))
        self.assertEqual(clicked['number'][3], 'فرز تصاعدي')
        self.assertEqual(self.headers(query='sort=number', language='ar')['number'][3], 'فرز تنازلي')

    def test_no_header_is_first_where_the_rows_go_by_something_else(self):
        self.choose('-published', 'title')
        headers = self.headers()
        self.assertEqual([sort for _icon, sort, _url, _said in headers.values()], [''] * 4)
        self.assertEqual(headers['title'], ('up', '', '?sort=title', 'Sort ascending'))
        self.choose('-weight', 'title', hidden=['weight'])
        headers = self.headers()
        self.assertNotIn('weight', headers)
        self.assertEqual(headers['title'][:2], ('up', ''))
        self.assertEqual(self.walk('title', 3), ['sort=title', 'sort=-title', ''])

    def test_only_the_sorting_and_the_page_leave_the_address(self):
        query = 'title=a+b&page=3&per_page=50&sort=number&sort=weight&a-sort=title&a-page=2&kind=x&kind=y'
        rest = 'title=a+b&per_page=50&a-sort=title&a-page=2&kind=x&kind=y'
        self.assertEqual(self.headers(query=query)['number'][2], f'?{rest}&sort=-number')
        self.assertEqual(self.headers(query=query)['title'][2], f'?{rest}&sort=title')
        own = 'title=a+b&page=3&per_page=50&sort=number&sort=weight&kind=x&kind=y'
        self.assertEqual(self.headers(query=query, prefix='a-')['title'][2], f'?{own}&a-sort=-title')
        self.assertEqual(self.headers(query=f'{own}&a-sort=-title', prefix='a-')['title'][2], f'?{own}')

    def test_a_column_that_starts_with_the_last_ones(self):
        class Newest(VolumeTable):
            weight = tables.Column(initial_sort_descending=True)

            class Meta(VolumeTable.Meta):
                pass

        self.assertEqual(self.walk('weight', 3, table_class=Newest), ['sort=-weight', 'sort=weight', ''])

    def test_no_press_leads_to_the_open_page(self):
        def sorted_by_the_view(request):
            table = VolumeTable(Volume.objects.all(), request=request)
            if 'sort' not in request.GET:
                table.order_by = '-weight'
            return table

        class Ranked(TableQuerysetData):
            def order_by(self, aliases):
                self.data = self.data.order_by(*aliases) if aliases else self.data

        def sorted_by_the_project(request):
            return VolumeTable(Ranked(Volume.objects.order_by('weight')), request=request)

        self.choose('title')
        for build in (sorted_by_the_view, sorted_by_the_project, lambda request: VolumeTable(Volume.objects.all(), request=request),
                      lambda request: VolumeTable(list(Volume.objects.all()), request=request),
                      lambda request: VolumeTable(Volume.objects.union(Volume.objects.all()), request=request)):
            for name in ('title', 'weight', 'number'):
                query = ''
                for _press in range(5):
                    headers = self.headers(build(self.request(query)))
                    self.assertNotEqual(headers[name][2].removeprefix('?'), query, name)
                    query = headers[name][2].removeprefix('?')

    def test_the_way_back_shows_the_default_rows(self):
        self.choose('-published')
        first = self.titles()
        for name in ('title', 'number', 'press', 'weight'):
            for query in self.walk(name, 3):
                rows = self.titles(query=query)
            self.assertEqual((query, rows), ('', first))

    def test_a_personal_layout_keeps_the_way(self):
        self.choose('-weight', 'title')
        with mock.patch('dlux.utils.user_table_columns.apply_user_table_columns', _hide('weight')):
            self.assertEqual({name: header[:2] for name, header in self.headers().items()},
                             {'title': ('up', ''), 'number': ('down-up', ''), 'press': ('down-up', '')})
            self.assertEqual(self.walk('title', 3, query='sort=-weight'), ['sort=title', 'sort=-title', ''])

    def test_a_field_hidden_from_the_reader_leaves_no_trace(self):
        class Worth(DluxTable):
            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title', 'worth')

        self.choose('-worth', 'title')
        self.assertEqual(self.headers(table_class=Worth), {'title': ('up', 'ascending', '?sort=-title', 'Sort descending')})
        self.assertEqual(self.headers(table_class=Worth, query='sort=worth')['title'][:2], ('up', 'ascending'))


def _hide(*names):
    from dlux.utils.table_columns import fold_column

    def apply(table, *_args, **_kwargs):
        for name in names:
            fold_column(table, name)
    return apply


class SpecialRowsTests(TableOrderTestCase):
    def setUp(self):
        super().setUp()
        self.press = Press.objects.create(name='Oak')
        for title, weight in (('b', 1), ('a', 1), ('', 2)):
            Volume.objects.create(title=title, weight=weight, press=self.press)

    def test_a_list_is_sorted_with_empty_ones_last_and_equal_ones_in_their_place(self):
        rows = [{'title': 'b', 'number': 1}, {'title': None, 'number': 2}, {'title': 'a', 'number': 1}, {'number': 1}]
        self.assertEqual([row.get('title') for row in self.table(rows).data], ['b', None, 'a', None])
        self.assertEqual([row.get('title') for row in self.table(rows, 'sort=-title').data], ['b', 'a', None, None])
        self.choose('number')
        self.assertEqual([row.get('title') for row in self.table(rows).data], ['b', 'a', None, None])
        self.assertEqual([row.get('title') for row in self.table(rows, 'sort=title').data], ['a', 'b', None, None])
        self.assertEqual([row.get('title') for row in rows], ['b', None, 'a', None])

    def test_a_list_of_records(self):
        rows = list(Volume.objects.order_by('pk'))
        self.choose('-weight', 'lending_token', 'worth')
        self.assertEqual(self.titles(rows), ['#3', 'b', 'a'])
        # Records cannot be compared: their text is.
        Volume.objects.filter(title='b').update(press=Press.objects.create(name='Elm'))
        self.assertEqual(self.titles(list(Volume.objects.order_by('pk')), 'sort=press'), ['b', '#3', 'a'])

    def test_groups_and_values_stay_as_many_as_they_were(self):
        class Grouped(DluxTable):
            weight = tables.Column()
            total = tables.Column()

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('weight', 'total')

        rows = Volume.objects.values('weight').annotate(total=Count('pk'))
        self.assertEqual(len(self.table(rows, table_class=Grouped).data), 2)
        for query, first in (('sort=total', 2), ('sort=-total', 1)):
            table = self.table(rows, query, table_class=Grouped)
            self.assertEqual([row['weight'] for row in table.data][0], first)
            self.assertEqual(len(table.data), 2)
        self.choose('title', '-total')
        table = self.table(rows, table_class=Grouped)
        self.assertEqual([row['weight'] for row in table.data], [1, 2])

    def test_counted_and_distinct_records(self):
        counted = Volume.objects.annotate(marks=Count('labels'))
        self.choose('title')
        self.assertEqual(self.titles(counted), ['a', 'b', '#3'])
        self.assertEqual(self.titles(Volume.objects.distinct()), ['a', 'b', '#3'])
        self.choose()
        with mock.patch.object(Volume._meta, 'ordering', ['title']):
            # Django itself forgets the order of the model once something is counted.
            self.assertEqual(self.titles(counted), ['a', 'b', '#3'])
        self.assertEqual(self.titles(counted), ['#3', 'a', 'b'])

    def test_the_setting_does_not_go_by_a_value_that_the_view_worked_out(self):
        rows = Volume.objects.annotate(double=F('number') * 2).order_by('title')
        self.choose('-double')
        with self.assertNoLogs('dlux', 'WARNING'):
            self.assertEqual(self.ordered_by(self.table(rows)), "NULLIF(title, '') ASC NULLS LAST, id ASC")
        self.choose('-double', '-weight')
        self.assertEqual(self.ordered_by(self.table(rows)), 'weight DESC, id DESC')

    def test_the_setting_leaves_rows_that_are_distinct_by_a_field(self):
        # Only PostgreSQL reads them, and it wants their own field first.
        rows = Volume.objects.order_by('weight', '-number').distinct('weight')
        self.choose('title')
        table = self.table(rows)
        self.assertEqual(table.data.data.query.order_by, ('weight', '-number'))
        self.assertEqual([column.name for column in table.columns.iterorderable()], ['weight'])
        self.assertEqual(self.table(rows, query='sort=title').data.data.query.order_by, ('weight', '-number'))
        self.assertEqual(self.table(rows, query='sort=-weight').data.data.query.order_by, ('-weight',))

    def test_a_slice_is_never_ordered_again(self):
        self.choose('title')
        rows = Volume.objects.order_by('-title')[:2]
        for query in ('', 'sort=title'):
            table = self.table(rows, query)
            self.assertEqual([row.title for row in table.data], ['b', 'a'])
            self.assertFalse(any(column.orderable for column in table.columns))
            table.as_html(self.request())

    def test_a_combined_query(self):
        rows = Volume.objects.filter(title='a').union(Volume.objects.filter(title='b'))
        self.assertEqual(len(self.table(rows).data), 2)
        self.assertEqual(self.titles(rows, 'sort=-title'), ['b', 'a'])

    def test_rows_that_were_read_keep_what_the_view_put_on_them(self):
        rows = Volume.objects.order_by('title')
        for row in rows:
            row.badge = 'seen'
        self.assertEqual([getattr(row, 'badge', '') for row in self.table(rows).data], ['seen'] * 3)
        self.assertEqual(self.titles(rows, 'sort=title'), ['a', 'b', '#3'])

    def test_a_manager_and_no_rows_at_all(self):
        self.assertEqual(self.titles(Volume.objects), ['#3', 'a', 'b'])
        self.assertEqual(self.titles(Volume.objects.none()), [])
        self.assertEqual(self.titles([]), [])


class HiddenFieldTests(TableOrderTestCase):
    """`worth` shows to superusers only. For anybody else no row may stand where its worth puts it."""

    LAST_ADDED = ['mid', 'top', 'low']

    def setUp(self):
        super().setUp()
        press = Press.objects.create(name='Oak')
        for title, worth in (('low', 1), ('top', 9), ('mid', 5)):
            Volume.objects.create(title=title, worth=worth, press=press)

    def test_no_source_tells_who_may_not_see_it(self):
        class Declared(VolumeTable):
            class Meta(VolumeTable.Meta):
                order_by = ('-worth',)

        class Shown(VolumeTable):
            class Meta(VolumeTable.Meta):
                fields = ('title', 'worth')

        doubled = Volume.objects.annotate(double=F('worth') * 2)
        summed = Press.objects.annotate(total=Sum('volumes__worth'))
        cases = {
            'the table': dict(table_class=Declared),
            'the argument': dict(order_by='-worth'),
            'the view': dict(rows=Volume.objects.order_by('-worth')),
            'the view, read already': dict(rows=Volume.objects.order_by('-worth')),
            'a calculation': dict(rows=Volume.objects.order_by(Coalesce('worth', 0).desc())),
            'an annotation': dict(rows=doubled.order_by('-double')),
            'an annotation as key': dict(rows=doubled, order_by='-double'),
            'a subquery': dict(rows=Volume.objects.annotate(price=Subquery(
                Volume.objects.filter(pk=OuterRef('pk')).values('worth')[:1])).order_by('-price')),
            'a sum over a link': dict(rows=Volume.objects.annotate(total=Subquery(
                summed.filter(pk=OuterRef('press')).values('total'))).order_by('total')),
            'the address': dict(query='sort=-worth', table_class=Shown),
        }
        bool(cases['the view, read already']['rows'])
        for name, case in cases.items():
            with self.subTest(name):
                self.assertEqual(self.titles(**case), self.LAST_ADDED)
                if name != 'a sum over a link':
                    self.assertEqual(self.titles(user=self.admin, **case), ['top', 'mid', 'low'])
        with mock.patch.object(Volume._meta, 'ordering', ['-worth']):
            self.assertEqual(self.titles(), self.LAST_ADDED)
            self.assertEqual(self.titles(user=self.admin), ['top', 'mid', 'low'])

    def test_the_setting_skips_it_and_goes_on_with_the_next_key(self):
        self.choose('-worth', 'title')
        self.assertEqual(self.titles(), ['low', 'mid', 'top'])
        self.assertEqual(self.titles(user=self.admin), ['top', 'mid', 'low'])
        self.assertEqual(self.titles(list(Volume.objects.order_by('pk'))), ['low', 'mid', 'top'])

    def test_a_linked_model_may_not_tell_through_its_own_order(self):
        presses = [Press.objects.create(name=name) for name in ('cheap', 'dear')]
        Volume.objects.filter(title='low').update(press=presses[0])
        Volume.objects.filter(title='top').update(press=presses[1])
        with mock.patch('dlux.utils.row_order.declaring_models', return_value=(Press, Volume)), \
                mock.patch.object(Press, 'dlux_field_permissions', {'rank': 'is_superuser'}, create=True):
            from dlux.access import field_permissions
            field_permissions.cache_clear()
            self.addCleanup(field_permissions.cache_clear)
            self.choose('press')
            self.assertEqual(self.titles(), self.LAST_ADDED)
            self.assertFalse(self.table().columns['press'].orderable)

    def test_a_click_does_not_bring_it_back_as_the_default_behind(self):
        Volume.objects.update(weight=1)
        for rows in (Volume.objects.order_by('-worth'), Volume.objects.order_by('weight', '-worth')):
            self.assertEqual(self.titles(rows, 'sort=weight'), self.LAST_ADDED)
            self.assertNotIn('worth', self.ordered_by(self.table(rows, 'sort=weight')))

    def test_groups_lose_the_key_and_stay_groups(self):
        rows = Volume.objects.values('weight').annotate(total=Sum('worth')).order_by('-total')
        self.assertEqual(len(self.table(rows).data), 1)

    def test_what_the_setting_may_never_go_by(self):
        Volume.objects.filter(title='low').update(lending_token='z', created_by=self.admin, details={'a': 1}, scan='x.pdf')
        for name in ('lending_token', 'scan', 'details', 'details__a', 'created_by', 'created_by_id', 'created_by__pk',
                     'created_by__username', 'created_by_id__username'):
            with self.subTest(name=name):
                self.choose(name)
                self.assertEqual(self.titles(user=self.admin), self.LAST_ADDED)
        self.choose('created_at')
        self.assertEqual(self.titles(), self.LAST_ADDED[::-1])

    def test_a_shown_column_may_be_chosen_whatever_its_name(self):
        class Tokens(VolumeTable):
            class Meta(VolumeTable.Meta):
                fields = ('title', 'lending_token')

        Volume.objects.filter(title='top').update(lending_token='z')
        self.choose('lending_token')
        self.assertEqual(self.titles(table_class=Tokens)[0], 'top')
        self.choose('lending_token', hidden=['lending_token'])
        self.assertEqual(self.titles(table_class=Tokens), self.LAST_ADDED)


class LeftOutColumnTests(TableOrderTestCase):
    """A column that the view leaves out for this reader may not come back as the order of the rows."""

    def setUp(self):
        super().setUp()
        for name, title, number in (('a', 'x', 2), ('b', 'y', 3), ('c', 'z', 1)):
            Volume.objects.create(title=title, number=number, press=Press.objects.create(name=name, rank=number))

    def test_neither_by_its_name_nor_by_what_it_shows(self):
        class Alias(DluxTable):
            amount = tables.Column(accessor='number')
            maker = tables.Column(accessor='press__name')

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title',)

        self.choose('-number')
        self.assertEqual(self.titles(), ['y', 'x', 'z'])
        self.assertEqual(self.titles(exclude=('number',)), ['z', 'y', 'x'])
        self.assertEqual(self.titles(table_class=Alias, exclude=('amount',)), ['z', 'y', 'x'])
        self.assertEqual(self.titles(table_class=Alias, extra_columns=[('amount', None)]), ['z', 'y', 'x'])
        self.choose('press__name')
        self.assertEqual(self.titles(table_class=Alias, exclude=('maker',)), ['z', 'y', 'x'])
        self.assertEqual(self.titles(table_class=Alias), ['x', 'y', 'z'])

    def test_the_link_that_sorts_by_it(self):
        class Rank(DluxTable):
            rank = tables.Column(accessor='press__rank')

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title',)

        self.choose('press')
        self.assertEqual(self.titles(table_class=Rank), ['y', 'x', 'z'])
        self.assertEqual(self.titles(table_class=Rank, exclude=('rank',)), ['z', 'y', 'x'])

    def test_a_link_under_any_of_its_names(self):
        def declared(name):
            class Declared(VolumeTable):
                class Meta(VolumeTable.Meta):
                    order_by = (name,)
            return Declared

        class Numbered(DluxTable):
            maker = tables.Column(accessor='press_id')

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title',)

        class Concealed(VolumeTable):
            press = tables.Column(visible=False)

            class Meta(VolumeTable.Meta):
                pass

        Volume.objects.filter(title='x').update(press=Press.objects.get(name='c'))
        for name in ('press', 'press_id', '-press_id', 'press__pk', 'press_id__id', 'press_id__rank'):
            with self.subTest(name=name):
                self.choose()
                self.assertEqual(self.titles(table_class=declared(name), exclude=('press',)), ['z', 'y', 'x'])
                self.choose(name)
                self.assertEqual(self.titles(exclude=('press',)), ['z', 'y', 'x'])
                self.assertEqual(self.titles(table_class=Numbered, exclude=('maker',)), ['z', 'y', 'x'])
                if '__' not in name:
                    self.assertEqual(self.ordered_by(self.table(table_class=Concealed)), 'id DESC')
                self.assertNotEqual(self.ordered_by(self.table()), 'id DESC')

    def test_a_column_hidden_or_shown_after_the_table_was_built(self):
        Volume.objects.filter(title='x').update(press=Press.objects.get(name='c'))
        for asked in ('press', '-press_id', 'press__pk'):
            with self.subTest(asked=asked):
                self.choose(asked, 'title')
                table = self.table()
                self.assertNotIn('ORDER BY NULLIF', str(table.data.data.query))
                table.columns.hide('press')
                self.assertEqual(self.ordered_by(table), "NULLIF(title, '') ASC NULLS LAST, id ASC")
                table.columns.show('press')
                self.assertNotEqual(self.ordered_by(table), "NULLIF(title, '') ASC NULLS LAST, id ASC")
        self.choose()

        class Concealed(VolumeTable):
            weight = tables.Column(visible=False)

            class Meta(VolumeTable.Meta):
                pass

        request = RequestFactory().get('/', {'sort': 'weight'})
        request.user, request.session = self.reader, {}
        table = Concealed(Volume.objects.all(), request=request)
        self.assertEqual(self.ordered_by(table), 'id DESC')
        table.columns.show('weight')
        self.assertEqual(self.ordered_by(table), 'weight ASC, id ASC')

    def test_hiding_keeps_the_rows_and_the_order_that_the_view_gave_the_table(self):
        request = RequestFactory().get('/', {'sort': 'number'})
        request.user, request.session = self.reader, {}
        table = VolumeTable(Volume.objects.all())
        table.data.data = Volume.objects.filter(title__in='xz').order_by('title')
        tables.RequestConfig(request, paginate=False).configure(table)
        self.assertIn('number', str(table.data.data.query).partition('ORDER BY')[2])
        table.columns.hide('number')
        self.assertEqual([row.title for row in table.data], ['x', 'z'])
        rows = [{'title': 'b', 'number': 2}, {'title': 'a', 'number': 1}]
        table = VolumeTable(rows)
        table.data.data = rows[:1] + [{'title': 'c', 'number': 0}]
        tables.RequestConfig(request, paginate=False).configure(table)
        self.assertEqual([row['title'] for row in table.data], ['c', 'b'])
        table.columns.hide('number')
        self.assertEqual([row['title'] for row in table.data], ['b', 'c'])
        table = VolumeTable(Volume.objects.all(), request=request)
        table.order_by = 'title'
        table.columns.hide('number')
        self.assertEqual([row.title for row in table.data], ['x', 'y', 'z'])

    def test_not_for_columns_that_were_never_meant_to_show(self):
        class Never(VolumeTable):
            class Meta(VolumeTable.Meta):
                exclude = ('number',)

        self.choose('-number')
        self.assertEqual(self.titles(table_class=Never), ['y', 'x', 'z'])
        self.assertEqual(self.titles(Volume.objects.order_by('-number'), exclude=('number',)), ['y', 'x', 'z'])
        self.choose()
        self.assertEqual(self.titles(exclude=('number',), order_by='-number'), ['y', 'x', 'z'])

    def test_a_column_that_the_administrator_or_the_person_hides_still_counts(self):
        self.choose('-number', hidden=['number'])
        table = self.table()
        self.assertNotIn('number', [column.name for column in table.columns])
        self.assertEqual([row.title for row in table.data], ['y', 'x', 'z'])
        from dlux.utils.user_table_columns import personal_table_key
        self.choose('-number')
        self.reader.profile.preferences = {'table_columns': {personal_table_key(self.table()): {'hidden': ['number']}}}
        self.reader.profile.save()
        table = self.table()
        self.assertNotIn('number', [column.name for column in table.columns])
        self.assertEqual([row.title for row in table.data], ['y', 'x', 'z'])


class StoredOrderTests(TableOrderTestCase):
    def test_five_keys_survive_a_save_an_export_and_an_import(self):
        sorting = ['-published', 'number', 'press__name', '-title', 'pk']
        self.choose(*sorting, 'weight')
        stored = SystemSettings.objects.get().tables_config['columns'][KEY]['sorting']
        self.assertEqual((stored, len(stored)), (sorting, MAX_ORDER_KEYS))
        payload = export_system_settings_payload()
        self.choose()
        apply_system_settings_import(SystemSettings.load(), payload)
        self.assertEqual(SystemSettings.objects.get().tables_config['columns'][KEY]['sorting'], sorting)


class OwnTablesTests(TableOrderTestCase):
    def test_scopes_come_by_name(self):
        from dlux.models import Scope
        from dlux.tables import ScopeTable

        for name in ('b', 'a', 'c'):
            Scope.objects.create(name=name)
        self.assertEqual([row.name for row in ScopeTable(Scope.objects.all(), request=self.request()).data], ['a', 'b', 'c'])

    def test_a_table_without_a_model_and_a_visitor(self):
        class Plain(tables.Table):
            title = tables.Column()

        table = Plain(Volume.objects.all(), request=self.request('sort=-title', AnonymousUser()))
        self.assertEqual(self.ordered_by(table), "NULLIF(title, '') DESC NULLS LAST, id DESC")
        Template('{% load django_tables2 %}{% render_table table %}').render(
            Context({'table': table, 'request': self.request()}))


class VolumeFilter(django_filters.FilterSet):
    title = django_filters.CharFilter(lookup_expr='icontains')

    class Meta:
        model = Volume
        fields = ('title', 'weight')


def own_query_url(request, key):
    query = request.GET.copy()
    query[key] = '1'
    return f'{reverse("volumes")}?{query.urlencode()}'


def volume_ribbon(request, filterset, **kwargs):
    actions = [build_action(spec, request=request) for spec in (
        {'url': own_query_url(request, 'downloadzip'), 'label': 'Files'},
        {'url': own_query_url(request, 'downloadexcel'), 'label': 'Excel'},
        {'url': '/elsewhere/?a=1', 'label': 'Elsewhere'},
    )]
    return build_ribbon(filterset, request=request, title='Volumes', actions=actions, **kwargs)


PAGE = Template('{% load django_tables2 dlux_tags %}{% dlux_ribbon %}{% render_table table %}')


def volumes_page_that_cuts_its_own_pages(request):
    """A list with its download as projects write it: nothing of it knows about the order or the chosen size."""
    filterset = VolumeFilter(request.GET, queryset=Volume.objects.all(), request=request)
    table = VolumeTable(filterset.qs, request=request)
    try:
        per_page = int(request.GET.get('per_page', 20))
    except (TypeError, ValueError):
        per_page = 20
    tables.RequestConfig(request, paginate={'per_page': per_page}).configure(table)
    if 'downloadzip' in request.GET or 'downloadexcel' in request.GET:
        paginator = Paginator(list(table.data), per_page)
        try:
            current = paginator.page(request.GET.get('page', 1))
        except PageNotAnInteger:
            current = paginator.page(1)
        except EmptyPage:
            current = paginator.page(paginator.num_pages)
        return JsonResponse([row.title for row in current.object_list], safe=False)
    ribbon = volume_ribbon(request, filterset)
    return HttpResponse(PAGE.render(Context({'table': table, 'ribbon': ribbon, 'request': request})))


class VolumesPage(RibbonMixin, tables.SingleTableMixin, FilterView):
    """The same as a class."""
    queryset = Volume.objects.order_by('-created_at')
    table_class = VolumeTable
    filterset_class = VolumeFilter
    paginate_by = 20

    def get_ribbon_actions(self):
        return volume_ribbon(self.request, None).actions

    def render_to_response(self, context, **kwargs):
        if 'downloadexcel' in self.request.GET or 'downloadzip' in self.request.GET:
            page, per_page = int(self.request.GET.get('page', 1)), int(self.request.GET.get('per_page', 20))
            rows = list(context['table'].data)[(page - 1) * per_page:page * per_page]
            return JsonResponse([row.title for row in rows], safe=False)
        return HttpResponse(PAGE.render(Context({**context, 'request': self.request})))


urlpatterns = [
    path('volumes/', volumes_page_that_cuts_its_own_pages, name='volumes'),
    path('volumes-too/', VolumesPage.as_view(), name='volumes_too'),
    *dlux_urls,
]


@override_settings(ROOT_URLCONF='dlux.tests.test_table_order')
class DownloadTests(TableOrderTestCase):
    def setUp(self):
        super().setUp()
        for number in range(130):
            Volume.objects.create(title=f'{number:03}', weight=number % 7, published=date(2026, 1, 1 + number % 9)
                                  if number % 11 else None)
        SystemSettings.objects.update_or_create(pk=SystemSettings.load().pk, defaults={'is_configured': True})
        clear_system_config_cache()
        self.client.force_login(self.reader)

    def remember(self, size):
        self.reader.profile.preferences = {'table_page_size': size}
        self.reader.profile.save()

    def remembered(self):
        self.reader.profile.refresh_from_db()
        return (self.reader.profile.preferences or {}).get('table_page_size')

    def page_and_files(self, query='', address='/volumes/'):
        """The titles on the page, and those that the two download buttons of its ribbon give."""
        response = self.client.get(f'{address}?{query}')
        page = html.unescape(response.content.decode())
        shown = re.findall(r'<td[^>]*>\s*(\d{3})\s*</td>', page)
        links = [link for link in re.findall(r'<a href="([^"]+)" class="btn', page) if 'download' in link]
        self.assertEqual(len(links), 2)
        return shown, [self.client.get(link).json() for link in links]

    def test_the_file_of_a_page_holds_the_page(self):
        self.choose('-published', 'weight')
        for address in ('/volumes/', '/volumes-too/'):
            with mock.patch(f'{__name__}.reverse', return_value=address):
                for size in (None, 10, 50, 100):
                    self.remember(size)
                    for query in ('', 'page=2', 'sort=weight&page=2', 'sort=-title', 'title=1', 'page=99'):
                        if address == '/volumes-too/' and query == 'page=99':
                            continue  # The page's own answer is an error there.
                        with self.subTest(address=address, size=size, query=query):
                            shown, files = self.page_and_files(query, address)
                            self.assertEqual(files, [shown, shown])
                            self.assertEqual(self.remembered(), size)

    def test_a_size_that_was_refused_is_not_carried_on(self):
        self.remember(50)
        shown, files = self.page_and_files('per_page=15')
        self.assertEqual((len(shown), files), (50, [shown, shown]))

    def test_what_a_link_carries(self):
        def links(*urls, query='', table_class=VolumeTable, prefixes=(None,), **kwargs):
            request = self.request(query)
            for prefix in prefixes:
                table = table_class(Volume.objects.all(), request=request, prefix=prefix, **kwargs)
            ribbon = Ribbon(actions=[RibbonAction(url=url, label='x') for url in urls])
            html_ = Template('{% load dlux_tags %}{% dlux_ribbon %}').render(Context({'ribbon': ribbon, 'request': request}))
            self.assertEqual([action.url for action in ribbon.actions], list(urls))  # The ribbon itself stays.
            return [html.unescape(url) for url in re.findall(r'<a href="([^"]*)"', html_)]

        self.remember(50)
        own = '/volumes/?zip=1'
        self.assertEqual(links(own), [f'{own}&per_page=50'])
        self.assertEqual(links('?zip=1', '/volumes/', f'http://testserver{own}'),
                         ['?zip=1&per_page=50', '/volumes/?per_page=50', f'http://testserver{own}&per_page=50'])
        same = ('/other/?zip=1', '#top', 'mailto:a@example.com', f'https://example.com{own}', '/volumes/?per_page=100')
        self.assertEqual(links(*same), list(same))
        self.assertEqual(links(mark_safe('/volumes/?a=1&amp;b=%20c&amp;b=d')), ['/volumes/?a=1&b=+c&b=d&per_page=50'])
        self.assertEqual(links(own, prefixes=('a-',)), [f'{own}&a-per_page=50'])
        self.assertEqual(links(own, prefixes=('a-', 'b-'), query='b-per_page=20'), [f'{own}&a-per_page=50&b-per_page=20'])
        self.assertEqual(links(own, dlux_show_footer=False), [own])  # One page holds everything.

        class Fixed(VolumeTable):
            class Meta(VolumeTable.Meta):
                dlux_per_page = 100

        self.assertEqual(links(own, table_class=Fixed), [f'{own}&per_page=100'])

    def test_a_link_of_an_arabic_address(self):
        request = RequestFactory().get(f"/{quote('مجلدات')}/", {'title': 'أ'})
        request.user, request.session = self.reader, {}
        VolumeTable(Volume.objects.all(), request=request, dlux_show_footer=True)
        own = f'{request.get_full_path()}&zip=1'
        self.assertIn('%', own.partition('?')[0])
        links = [own, f'{request.path}?zip=1', f"/{quote('كتب')}/?zip=1"]
        drawn = with_page_sizes(Ribbon(actions=[RibbonAction(url=url, label='x') for url in links]), request)
        self.assertEqual([action.url for action in drawn.actions],
                         [f'{own}&per_page=20', f'{request.path}?zip=1&per_page=20', links[2]])

    def test_a_download_is_no_choice_of_a_page_size(self):
        def page_of_fifty(request):
            table = VolumeTable(Volume.objects.all(), request=request)
            tables.RequestConfig(request, paginate={'per_page': 50}).configure(table)
            if 'downloadzip' in request.GET:
                return JsonResponse(len(table.paginated_rows), safe=False)
            ribbon = Ribbon(actions=[RibbonAction(url='?downloadzip=1', label='x'), RibbonAction(url='?kind=1', label='y')])
            return HttpResponse(PAGE.render(Context({'table': table, 'ribbon': ribbon, 'request': request})))

        with mock.patch.object(urlpatterns[0], 'callback', page_of_fifty):
            page = html.unescape(self.client.get('/volumes/').content.decode())
            files, back = re.findall(r'<a href="([^"]+)" class="btn', page)
            self.assertEqual((files, back), ('?downloadzip=1&per_page=50', '?kind=1&per_page=50'))
            self.assertEqual(self.client.get(f'/volumes/{files}').json(), 50)
            self.assertIsNone(self.remembered())
            # Nothing tells this from a view that hands the wanted size back as its default.
            self.client.get(f'/volumes/{back}')
            self.assertEqual(self.remembered(), 50)
            # A view that sends a refused size on to one of its own.
            self.remember(10)
            self.assertEqual(self.client.get('/volumes/?downloadzip=1&per_page=20').json(), 20)
            self.assertEqual(self.remembered(), 10)
            self.client.get('/volumes/?per_page=100')
            self.assertEqual(self.remembered(), 100)

    def test_a_choice_is_kept_where_the_view_reads_the_size_itself(self):
        def view(read):
            def rows(request):
                table = VolumeTable(Volume.objects.all(), request=request)
                tables.RequestConfig(request, paginate={'per_page': read(request.GET.get('per_page', 20))}).configure(table)
                if 'zip' not in request.GET:
                    table.as_html(request)
                return JsonResponse(len(table.paginated_rows), safe=False)
            return rows

        for read in (str, int):
            for stored in (None, 20, 100):
                with self.subTest(read=read, stored=stored), mock.patch.object(urlpatterns[0], 'callback', view(read)):
                    self.remember(stored)
                    self.assertEqual(self.client.get('/volumes/?zip=1&per_page=50').json(), 50)
                    self.assertEqual(self.remembered(), stored)
                    self.assertEqual(self.client.get('/volumes/?per_page=50').json(), 50)
                    self.assertEqual(self.remembered(), 50)
                    self.assertEqual(self.client.get('/volumes/').json(), 50)

    def test_two_tables_that_share_a_field_and_differ_leave_the_link_alone(self):
        class Fixed(VolumeTable):
            class Meta(VolumeTable.Meta):
                dlux_per_page = 100

        request = self.request()
        VolumeTable(Volume.objects.all(), request=request)
        Fixed(Volume.objects.all(), request=request)
        ribbon = Ribbon(actions=[RibbonAction(url='?zip=1', label='x')])
        self.assertIs(with_page_sizes(ribbon, request), ribbon)
        self.assertIs(with_page_sizes(ribbon, self.request()), ribbon)

    def test_search_filters_tabs_and_clear_keep_the_sorting(self):
        query = 'title=0&sort=weight&sort=-title&page=2&per_page=50'
        page = html.unescape(self.client.get(f'/volumes/?{query}').content.decode())
        hidden = re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', page)
        self.assertEqual(hidden, [('sort', 'weight'), ('sort', '-title'), ('per_page', '50')])
        self.assertIn('href="/volumes/?sort=weight&sort=-title&per_page=50"', page)
        sizes = re.findall(r'class="dlux-table-page-size__option[^"]*"\s+href="([^"]*)"', page)
        self.assertIn('?title=0&sort=weight&sort=-title&per_page=100', sizes)

    def test_the_ribbon_keeps_the_sorting_of_a_table_with_names_of_its_own(self):
        def ribbon_after(query, *prefixes, **kwargs):
            request = self.request(query)
            ribbon = volume_ribbon(request, VolumeFilter(request.GET, queryset=Volume.objects.all(), request=request), **kwargs)
            for prefix in prefixes:
                VolumeTable(Volume.objects.all(), request=request, prefix=prefix, order_by_field='by' if prefix is None else None)
            drawn = with_table_sorting(ribbon, request)
            self.assertNotIn('a-sort', dict(ribbon.hidden))  # The ribbon itself stays.
            return drawn.hidden, drawn.clear_url

        query = 'title=0&a-sort=-title&a-page=3&a-per_page=50&b-sort=weight&by=title&c-sort=title'
        with mock.patch(f'{__name__}.reverse', return_value='/volumes/'):
            self.assertEqual(ribbon_after(query, 'a-', 'b-'), (
                [('a-sort', '-title'), ('a-per_page', '50'), ('b-sort', 'weight')],
                '/volumes/?a-sort=-title&a-per_page=50&b-sort=weight'))
            self.assertEqual(ribbon_after(query, None), ([('by', 'title')], '/volumes/?by=title'))
            self.assertEqual(ribbon_after(query), ([], '/volumes/'))
            # What a view names itself: its hidden keys go on, its own Clear stays as it is.
            self.assertEqual(ribbon_after('title=0&sort=title', '', hidden=[('kind', 'x')], clear_url='/volumes/?kind=x'),
                             ([('kind', 'x'), ('sort', 'title')], '/volumes/?kind=x'))

    def test_shown_rows(self):
        self.remember(50)
        self.choose('-published')
        table = self.table(query='page=3')
        self.assertEqual(len(shown_rows(table)), 30)
        with self.assertNumQueries(1):
            self.assertEqual(shown_rows(table), list(shown_rows(table, 'all'))[100:])
        self.assertEqual(shown_rows(table, 'all').values_list('pk', flat=True).count(), 130)
        self.assertEqual(len(shown_rows(self.table(list(Volume.objects.all())))), 50)
        self.assertEqual(len(shown_rows(self.table(dlux_show_footer=False))), 130)
        self.assertEqual(shown_rows(self.table(Volume.objects.none())), [])
        with self.assertRaisesMessage(ValueError, 'request=request'):
            shown_rows(VolumeTable(Volume.objects.all()))
        with self.assertRaises(ValueError):
            shown_rows(table, 'some')

    def excel(self, *args, **kwargs):
        from openpyxl import load_workbook

        response = fetch_excel(*args, **kwargs)
        rows = list(load_workbook(BytesIO(response.content)).active.values)
        title = [str(name).lower() for name in rows[0]].index('title')
        return [row[title] for row in rows[1:]]

    def test_a_table_for_excel_and_for_the_files(self):
        self.choose('-published')
        request = self.request('page=2&sort=-weight')
        table = VolumeTable(Volume.objects.all(), request=request)
        shown = [row.title for row in table.page.object_list.data]
        whole = self.excel(request, table)
        self.assertEqual((len(whole), whole[20:40]), (130, shown))
        self.assertEqual(self.excel(request, table, scope='page'), shown)
        with mock.patch('dlux.fetcher._get_record_metadata', side_effect=StopIteration) as read:
            for scope, first in ({}, shown[0]), ({'scope': 'all'}, whole[0]):
                read.reset_mock()
                with self.assertRaises(StopIteration):
                    fetch_file(request, table, **scope)
                self.assertEqual(read.call_args.args[0].title, first)

    def test_files_of_a_hidden_order_do_not_tell_either(self):
        class Declared(VolumeTable):
            class Meta(VolumeTable.Meta):
                order_by = ('worth',)

        Volume.objects.filter(title='005').update(worth=-1)
        for user, first in ((self.reader, '129'), (self.admin, '005')):
            request = self.request(user=user)
            self.assertEqual(self.excel(request, Declared(Volume.objects.all(), request=request))[0], first)
