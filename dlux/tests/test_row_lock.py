"""One row is locked, whatever a project's models are sorted by and whatever its queries read along.

PostgreSQL refuses ``FOR UPDATE`` on the side of a join that may be empty, and locks every other table that is
joined. SQLite knows no such lock, so what these tests guard shows on PostgreSQL only.
"""
from dlux.tests.harness import setup_test_environment  # noqa: F401

from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Q
from django.forms import modelform_factory
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from dlux.auth.client_apps import still_the_same_account
from dlux.auth.trust import enforce_single_active_session
from dlux.files.registry import register_document_file, unregister_document_file
from dlux.files.views import resolve_document
from dlux.models import SystemSettings
from dlux.tests.document_files_app.models import HousePress, Imprint, LoanSlip, Paper, Shelf, Volume, Ware, WareLine
from dlux.utils.row_lock import locked
from dlux.views.sections import DynamicModalManagerView

User = get_user_model()


def post_window(client, record, **data):
    meta = record._meta
    form = modelform_factory(type(record), fields=list(data))
    with patch.object(DynamicModalManagerView, '_window_form', lambda *_: form):
        return client.post(reverse('modal_manager', args=[meta.app_label, meta.object_name, record.pk]), data)


class _Signed:
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        row = SystemSettings.load()
        row.is_configured = True
        row.save()
        self.person = User.objects.create_superuser('locker', 'locker@example.com', 'pass12345678')
        self.client = Client()
        self.client.force_login(self.person)

    def sorted_by(self, model, *ordering):
        return patch.object(model._meta, 'ordering', list(ordering))


class AnyOrderTests(_Signed, TestCase):
    def test_the_lock_asks_for_no_order(self):
        with self.sorted_by(Volume, 'press__name'):
            self.assertFalse(locked(Volume.objects.all()).ordered)

    def test_a_record_sorted_by_a_link_that_may_be_empty_is_saved_in_its_window(self):
        volume = Volume.objects.create(title='Old')
        for place, ordering in enumerate((['press__name', 'title'], ['press'], ['-created_by__username'], [])):
            with self.subTest(ordering), self.sorted_by(Volume, *ordering):
                answer = post_window(self.client, volume, title=f'New {place}')
                self.assertTrue(answer.json()['success'], answer.content)
                volume.refresh_from_db()
                self.assertEqual(volume.title, f'New {place}')

    def test_other_kinds_of_models(self):
        slip = LoanSlip.objects.create(volume=Volume.objects.create(title='Lent'), note='Old')
        for record, field in ((Imprint.objects.create(name='Old'), 'name'), (HousePress.objects.create(name='Old'), 'name'), (slip, 'note')):
            with self.subTest(record._meta.label):
                self.assertTrue(post_window(self.client, record, **{field: 'New'}).json()['success'])
                self.assertEqual(getattr(type(record).objects.get(pk=record.pk), field), 'New')

    def test_the_sections_page(self):
        shelf = Shelf.objects.create(name='Old')
        with self.sorted_by(Shelf, 'best_ware__name', 'name'):
            self.client.post(reverse('manage_sections') + f'?model=shelf&id={shelf.pk}', {'name': 'New', 'code': 'main'})
        shelf.refresh_from_db()
        self.assertEqual(shelf.name, 'New')

    def test_an_account(self):
        request = SimpleNamespace(session=self.client.session, user=AnonymousUser())
        with self.sorted_by(User, 'profile__phone'), \
                patch('dlux.auth.trust.get_system_config', return_value={'prevent_multiple_active_sessions': True}), \
                patch('dlux.auth.trust.approval_session.is_one', return_value=False), \
                patch('dlux.auth.trust._end_the_others', return_value=3) as ended:
            self.assertTrue(still_the_same_account(self.person))
            with self.assertNoLogs('dlux', 'ERROR'):
                self.assertEqual(enforce_single_active_session(request, self.person), 3)
        ended.assert_called_once()

    def test_a_report_backup_of_an_account_that_is_read_with_its_links(self):
        whole = type(User._default_manager).get_queryset
        with patch.object(type(User._default_manager), 'get_queryset', lambda manager: whole(manager).select_related('profile')):
            self.assertTrue(User.objects.all().query.select_related)
            answer = self.client.post(reverse('reports_backup_start'), {'window': 'all'})
        self.assertLess(answer.status_code, 500, answer.content[:300])


class DocumentTests(_Signed, TestCase):
    def setUp(self):
        super().setUp()
        self.paper = Paper.objects.create(title='Annual report')
        Paper.all_objects.filter(pk=self.paper.pk).update(created_by=None, pdf_file='papers/one.pdf')
        self.paper.refresh_from_db()

    def test_the_editor_of_a_document_that_is_read_with_its_links(self):
        queries = {
            'links read along': lambda request, model: model.objects.select_related('created_by', 'scope'),
            'a filter on a link': lambda request, model: model.objects.filter(
                Q(created_by__isnull=True) | Q(created_by__profile__phone='1')),
            'each once': lambda request, model: model.objects.distinct(),
        }
        request = RequestFactory().post('/')
        request.user = self.person
        for name, queryset in queries.items():
            register_document_file(Paper, 'pdf_file', queryset=queryset)
            self.addCleanup(unregister_document_file, Paper, 'pdf_file')
            with self.subTest(name), self.sorted_by(Paper, 'created_by__username'), transaction.atomic():
                found = resolve_document(request, 'document_files_app', 'paper', self.paper.pk, 'pdf_file', 'edit', lock=True)[1]
                self.assertEqual(found, self.paper)


@skipUnlessDBFeature('has_select_for_update')
class LinkedRecordTests(_Signed, TransactionTestCase):
    def test_the_record_that_a_saved_one_belongs_to_is_not_locked(self):
        """While a line is being saved, somebody else adds another line to the same ware."""
        from concurrent.futures import ThreadPoolExecutor

        ware = Ware.objects.create(name='Lamp')
        line = WareLine.objects.create(label='Old', ware=ware)
        save = WareLine.save

        def add_another():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '2s'")
                return WareLine.objects.create(label='Other', ware=ware)
            finally:
                connection.close()

        def slow(record, *args, **kwargs):
            if record.label == 'New':
                with ThreadPoolExecutor(1) as pool:
                    pool.submit(add_another).result()
            return save(record, *args, **kwargs)

        with self.sorted_by(WareLine, 'ware__name'), patch.object(WareLine, 'save', slow):
            self.assertTrue(post_window(self.client, line, label='New').json()['success'])
        self.assertEqual(WareLine.objects.filter(ware=ware).count(), 2)
