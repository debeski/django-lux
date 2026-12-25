"""A soft-deleted record says so in a list ("Show soft-deleted entries", superadmins only)."""
import re

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_tables2 as tables
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.template import engines
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from dlux.models import SystemSettings
from dlux.tables import DluxTable
from dlux.tests.document_files_app.models import Paper
from dlux.translations import get_strings


class DeletedRowsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser('eraser', 'eraser@example.com', 'eraser-pass-1')
        cls.kept, cls.gone = Paper.objects.create(title='Kept'), Paper.objects.create(title='Gone')
        cls.gone.delete()

    def setUp(self):
        self.show_soft_deleted(True)

    def show_soft_deleted(self, on):
        settings_obj = SystemSettings.load()
        settings_obj.layout_config = {**(settings_obj.layout_config or {}), 'show_soft_deleted': on}
        settings_obj.save()
        cache.clear()

    def rows(self, table_class, data=None, lang='en'):
        request = RequestFactory().get('/')
        request.user = self.user
        request.session = {'lang': lang}
        table = table_class(Paper.all_objects.order_by('title') if data is None else data, request=request)
        html = engines['django'].from_string('{% load django_tables2 %}{% render_table table %}').render(
            {'table': table, 'DLUX_STRINGS': get_strings(lang)}, request)
        body = html.split('<tbody', 1)[1].split('</tbody>', 1)[0]
        return re.findall(r'<tr ([^>]*)>(.*?)</tr>', body, re.S)

    class PaperTable(DluxTable):
        class Meta(DluxTable.Meta):
            model = Paper
            fields = ('title', 'number') if hasattr(Paper, 'number') else ('title',)

    def test_only_the_deleted_record_is_marked(self):
        for lang in ('en', 'ar'):
            (gone, gone_cells), (kept, kept_cells) = self.rows(self.PaperTable, lang=lang)
            with self.subTest(lang=lang):
                self.assertIn('row-deleted', gone)
                self.assertEqual(gone_cells.count('dlux-row-deleted-badge'), 1)
                self.assertIn(f'>{get_strings(lang)["row_deleted"]}</span>', gone_cells)
                self.assertNotIn('row-deleted', kept)
                self.assertNotIn('dlux-row-deleted-badge', kept_cells)

    def test_who_may_not_see_deletions_gets_no_mark(self):
        class Own(self.PaperTable):
            class Meta(self.PaperTable.Meta):
                row_attrs = {'class': 'mine'}

        deferred = Paper.all_objects.only('title').order_by('title')
        staff = get_user_model().objects.create_user('clerk', 'clerk@example.com', 'clerk-pass-1', is_staff=True)
        for user, on in ((staff, True), (self.user, False)):
            self.show_soft_deleted(on)
            self.user = user
            with self.subTest(user=user.username), CaptureQueriesContext(connection) as ran:
                for attrs, cells in self.rows(Own, data=deferred):
                    self.assertIn('mine', attrs)
                    self.assertNotIn('row-deleted', attrs + cells)
                    self.assertNotIn('eraser', cells)
                self.assertFalse([q for q in ran if 'deleted_at' in q['sql'].split('FROM')[0] and 'WHERE' in q['sql'] and '"id" =' in q['sql']],
                                 'no query of its own for a row')

    def test_a_class_of_the_projects_own_stays(self):
        class Own(self.PaperTable):
            class Meta(self.PaperTable.Meta):
                row_attrs = {'class': lambda record: f'is-{record.title.lower()}'}

        class Fixed(self.PaperTable):
            class Meta(self.PaperTable.Meta):
                row_attrs = {'class': 'mine'}

        (gone, _), (kept, _) = self.rows(Own)
        self.assertRegex(gone, r'class="[^"]*is-gone row-deleted')
        self.assertRegex(kept, r'class="[^"]*is-kept')
        self.assertRegex(self.rows(Fixed)[1][0], r'class="[^"]*mine')

    def test_rows_that_are_no_records_work(self):
        class Plain(tables.Table):
            name = tables.Column()

        (attrs, cells), = self.rows(Plain, data=[{'name': 'x'}])
        self.assertNotIn('row-deleted', attrs)
        self.assertNotIn('dlux-row-deleted-badge', cells)

    def test_the_list_itself_shows_them_only_when_asked(self):
        from dlux import middleware

        middleware._thread_locals.user = self.user
        self.addCleanup(lambda: delattr(middleware._thread_locals, 'user') if hasattr(middleware._thread_locals, 'user') else None)
        rows = self.rows(self.PaperTable, data=Paper.objects.order_by('title'))
        self.assertEqual(['row-deleted' in attrs for attrs, _ in rows], [True, False])
