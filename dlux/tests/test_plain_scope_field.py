"""A project model may own a field called `scope` that has nothing to do with `dlux.Scope`."""
from types import SimpleNamespace
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection, models
from django.test import RequestFactory, TransactionTestCase

from dlux.middleware import _thread_locals
from dlux.models import ActivityLog, DluxNotification, Scope, ScopeSettings
from dlux.notifications import notify
from dlux.reports.backfill import backfill_report_activity
from dlux.utils import get_user_scope
from dlux.utils.common import get_instance_scope, get_instance_scope_id, has_dlux_scope
from dlux.utils.sections import _create_minimal_instance_from_post, _get_m2m_through_defaults

User = get_user_model()


class PlainScopeToken(models.Model):
    name = models.CharField(max_length=50)
    scope = models.CharField(max_length=10, default='read')
    created_at = models.DateTimeField(auto_now_add=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = 'plain_scope_tests'

    def __str__(self):
        return self.name


class ProjectScope(models.Model):
    name = models.CharField(max_length=50)

    class Meta:
        app_label = 'plain_scope_tests'


class ForeignScopeRecord(models.Model):
    """`scope` is a relation, but to the project's own model."""
    name = models.CharField(max_length=50)
    scope = models.ForeignKey(ProjectScope, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'plain_scope_tests'


class DluxScopeRecord(models.Model):
    name = models.CharField(max_length=50)
    scope = models.ForeignKey(Scope, null=True, on_delete=models.SET_NULL, related_name='+')

    class Meta:
        app_label = 'plain_scope_tests'


TEST_MODELS = (PlainScopeToken, ProjectScope, ForeignScopeRecord, DluxScopeRecord)


class PlainScopeFieldTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        with connection.schema_editor() as editor:
            for model in TEST_MODELS:
                editor.create_model(model)
        self.user = User.objects.create_superuser('scope-owner', 'owner@example.com', 'testpass123')
        self.request = RequestFactory().post('/')
        self.request.user = self.user

    def tearDown(self):
        self.sign_out()
        with connection.schema_editor() as editor:
            for model in reversed(TEST_MODELS):
                editor.delete_model(model)
        super().tearDown()

    def sign_in(self):
        _thread_locals.user = self.user
        _thread_locals.request = self.request

    def sign_out(self):
        for name in ('user', 'request'):
            if hasattr(_thread_locals, name):
                delattr(_thread_locals, name)

    def enable_scopes(self, user_scope=None):
        settings = ScopeSettings.load()
        settings.is_enabled = True
        settings.save(update_fields=['is_enabled'])
        if user_scope is not None:
            self.user.profile.scope = user_scope
            self.user.profile.save(update_fields=['scope'])

    def entry(self, model, action):
        return ActivityLog.all_objects.get(model_key=model._meta.label_lower, action=action)

    def test_create_update_and_delete_are_logged_without_a_scope(self):
        self.sign_in()
        token = PlainScopeToken.objects.create(name='Hub', scope='write')
        token.scope = 'read'
        token.save()
        token.delete()

        for action in ('CREATE', 'UPDATE', 'DELETE'):
            self.assertIsNone(self.entry(PlainScopeToken, action).scope)
        self.assertEqual(
            self.entry(PlainScopeToken, 'UPDATE').details['scope'], {'old': 'write', 'new': 'read'},
        )

    def test_delete_alone_is_logged(self):
        token = PlainScopeToken.objects.create(name='Hub', scope='write')
        self.sign_in()
        token.delete()
        self.assertIsNone(self.entry(PlainScopeToken, 'DELETE').scope)

    def test_soft_delete_is_logged(self):
        token = PlainScopeToken.objects.create(name='Hub', scope='write')
        self.sign_in()
        token.deleted_at = token.created_at
        token.save()
        self.assertIsNone(self.entry(PlainScopeToken, 'DELETE').scope)

    def test_relation_to_another_model_is_logged_without_a_scope(self):
        other = ProjectScope.objects.create(name='Europe')
        self.sign_in()
        record = ForeignScopeRecord.objects.create(name='Row', scope=other)
        record.delete()
        for action in ('CREATE', 'DELETE'):
            self.assertIsNone(self.entry(ForeignScopeRecord, action).scope)

    def test_entry_takes_the_actors_scope_like_any_unscoped_model(self):
        office = Scope.objects.create(name='Office')
        self.enable_scopes(office)
        self.sign_in()
        PlainScopeToken.objects.create(name='Hub', scope='write')
        self.assertEqual(self.entry(PlainScopeToken, 'CREATE').scope, office)

    def test_real_scope_is_still_recorded(self):
        office = Scope.objects.create(name='Office')
        self.sign_in()
        DluxScopeRecord.objects.create(name='Row', scope=office)
        self.assertEqual(self.entry(DluxScopeRecord, 'CREATE').scope, office)

    def test_plain_scope_field_does_not_turn_on_automatic_notifications(self):
        self.sign_in()
        with mock.patch('dlux.notifications.notify_model_event') as notify_event:
            token = PlainScopeToken.objects.create(name='Hub', scope='write')
            token.delete()
        notify_event.assert_not_called()

    def test_notification_about_such_an_object_is_stored(self):
        token = PlainScopeToken.objects.create(name='Hub', scope='write')
        notification = notify('Token used', obj=token, user=self.user, request=self.request)
        self.assertIsNotNone(notification)
        self.assertIsNone(DluxNotification.all_objects.get(pk=notification.pk).scope)

    def test_inline_add_keeps_the_submitted_value(self):
        office = Scope.objects.create(name='Office')
        self.enable_scopes(office)
        self.user.is_superuser = False
        self.user.save()
        token, missing = _create_minimal_instance_from_post(
            PlainScopeToken, {'name': 'Hub', 'scope': 'write'}, self.request,
        )
        self.assertEqual(missing, [])
        token.refresh_from_db()
        self.assertEqual(token.scope, 'write')

    def test_many_to_many_rows_get_only_a_dlux_scope(self):
        office = Scope.objects.create(name='Office')
        self.enable_scopes(office)
        for through, expected in ((PlainScopeToken, None), (DluxScopeRecord, {'scope': office})):
            field = SimpleNamespace(many_to_many=True, remote_field=SimpleNamespace(through=through))
            meta = SimpleNamespace(get_field=lambda name, field=field: field)
            with self.subTest(through=through.__name__):
                self.assertEqual(
                    _get_m2m_through_defaults(SimpleNamespace(_meta=meta), 'links', self.request), expected,
                )

    def test_backfill_ignores_a_relation_to_another_model(self):
        ProjectScope.objects.create(name='Africa')
        other = ProjectScope.objects.create(name='Europe')
        ForeignScopeRecord.objects.create(name='Row', scope=other)
        backfill_report_activity(models=[ForeignScopeRecord], apply=True)
        self.assertIsNone(self.entry(ForeignScopeRecord, 'CREATE').scope_id)

    def test_helpers(self):
        office = Scope(pk=7, name='Office')
        self.assertTrue(has_dlux_scope(DluxScopeRecord))
        self.assertFalse(has_dlux_scope(PlainScopeToken))
        self.assertFalse(has_dlux_scope(ForeignScopeRecord))
        self.assertFalse(has_dlux_scope(ProjectScope))
        self.assertEqual(get_instance_scope(DluxScopeRecord(scope=office)), office)
        self.assertEqual(get_instance_scope_id(DluxScopeRecord(scope=office)), 7)
        self.assertIsNone(get_instance_scope(PlainScopeToken(scope='write')))
        self.assertIsNone(get_instance_scope_id(ForeignScopeRecord(scope_id=3)))

    def test_custom_user_with_a_plain_scope_has_no_dlux_scope(self):
        self.assertIsNone(get_user_scope(PlainScopeToken(scope='write')))
        double = SimpleNamespace(pk=1)
        self.assertIs(get_user_scope(SimpleNamespace(scope=double)), double)
