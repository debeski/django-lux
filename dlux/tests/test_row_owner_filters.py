"""Rows that belong to one user stay theirs outside the dynamic modal too.

A project registers who may read a row with `dlux.access.register_modal_queryset_filter`.
The generic record reader (`/sys/api/details/`, `/sys/api/last-entry/`) and the data
search read rows outside the modal, and the activity log copies their values.
"""
from dlux.tests.harness import setup_test_environment  # noqa: F401

import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.test import Client, TestCase

from dlux import access
from dlux.models import SystemSettings, UserActivityLog
from dlux.tests.document_files_app.models import Paper
from dlux.utils import SENSITIVE_ACTIVITY_MASK

User = get_user_model()


def own_papers(queryset, user):
    if queryset.model is Paper:
        return queryset.filter(created_by=user)
    return queryset


class _OwnerBase(TestCase):
    def setUp(self):
        cache.clear()
        settings_row = SystemSettings.load()
        settings_row.is_configured = True
        settings_row.save()
        cache.clear()
        self.alice = User.objects.create_user('alice_rows', 'a@example.com', 'pass12345678')
        self.bob = User.objects.create_user('bob_rows', 'b@example.com', 'pass12345678')
        view = Permission.objects.get(content_type__app_label='document_files_app', codename='view_paper')
        for user in (self.alice, self.bob):
            user.user_permissions.add(view)
        self.alices = Paper.objects.create(title='Alice private plan')
        self.bobs = Paper.objects.create(title='Bob shopping list')
        Paper.objects.filter(pk=self.alices.pk).update(created_by=self.alice)
        Paper.objects.filter(pk=self.bobs.pk).update(created_by=self.bob)
        self.addCleanup(self._clear_filters)

    def _clear_filters(self):
        for registered in access.get_modal_queryset_filters():
            access.unregister_modal_queryset_filter(registered)

    def _as(self, user):
        client = Client()
        client.force_login(user)
        return client


class RecordReaderTests(_OwnerBase):
    def test_details_answer_only_for_the_owners_rows(self):
        access.register_modal_queryset_filter(own_papers)
        bob = self._as(self.bob)
        self.assertEqual(bob.get(f'/sys/api/details/document_files_app/Paper/{self.alices.pk}/').status_code, 404)
        response = bob.get(f'/sys/api/details/document_files_app/Paper/{self.bobs.pk}/')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Alice private plan', response.content.decode())

    def test_last_entry_never_walks_into_another_owners_rows(self):
        access.register_modal_queryset_filter(own_papers)
        bob = self._as(self.bob)
        response = bob.get('/sys/api/last-entry/document_files_app/Paper/')
        self.assertEqual(json.loads(response.content)['_pk'], self.bobs.pk)
        response = bob.get(f'/sys/api/last-entry/document_files_app/Paper/?before_id={self.bobs.pk}')
        self.assertEqual(response.status_code, 404)
        self.assertNotIn('Alice private plan', response.content.decode())

    def test_without_a_filter_shared_rows_read_as_before(self):
        response = self._as(self.bob).get(f'/sys/api/details/document_files_app/Paper/{self.alices.pk}/')
        self.assertEqual(response.status_code, 200)

    def test_a_filter_that_raises_shows_no_row(self):
        def boom(queryset, user):
            raise RuntimeError('bad filter')

        access.register_modal_queryset_filter(boom)
        with self.assertLogs('dlux', level='ERROR'):
            response = self._as(self.alice).get(f'/sys/api/details/document_files_app/Paper/{self.alices.pk}/')
        self.assertEqual(response.status_code, 404)


class DataSearchTests(_OwnerBase):
    def _labels(self, user, query):
        from dlux.search import search_data

        with patch('dlux.search._searchable_models', return_value=[Paper]):
            return [hit['label'] for hit in search_data(user, query)]

    def test_search_lists_only_the_owners_rows(self):
        access.register_modal_queryset_filter(own_papers)
        self.assertEqual(self._labels(self.bob, 'Alice private'), [])
        self.assertEqual(self._labels(self.alice, 'Alice private'), ['Alice private plan'])

    def test_without_a_filter_search_reads_as_before(self):
        self.assertEqual(self._labels(self.bob, 'Alice private'), ['Alice private plan'])


class ActivityLogValuesTests(_OwnerBase):
    def _edit_as(self, user, paper, title):
        from dlux.middleware import _thread_locals

        _thread_locals.user = user
        try:
            paper.title = title
            paper.save()
        finally:
            del _thread_locals.user
        return UserActivityLog.objects.filter(model_key='document_files_app.paper', action='UPDATE').order_by('-pk').first()

    def test_a_model_that_keeps_its_values_out_logs_only_the_event(self):
        with patch.object(Paper, 'dlux_log_values', False, create=True):
            entry = self._edit_as(self.alice, self.alices, 'Alice second plan')
        self.assertIsNotNone(entry, 'the event is still logged')
        self.assertEqual(entry.details, {'title': {'old': SENSITIVE_ACTIVITY_MASK, 'new': SENSITIVE_ACTIVITY_MASK}})
        self.assertEqual(entry.number, f'#{self.alices.pk}')
        self.assertNotIn('plan', json.dumps(entry.details) + (entry.number or ''))

    def test_other_models_keep_their_values(self):
        entry = self._edit_as(self.bob, self.bobs, 'Bob second list')
        self.assertEqual(entry.details['title'], {'old': 'Bob shopping list', 'new': 'Bob second list'})
        self.assertEqual(entry.number, 'Bob second list')
