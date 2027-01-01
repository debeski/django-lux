"""The address behind "Save order" of a list, and what it writes (docs/ui-integration.md, "Save order")."""
from dlux.tests.harness import setup_test_environment  # noqa: F401

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import IntegrityError, connection, models
from django.forms import modelform_factory
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.test.utils import isolate_apps
from django.urls import reverse

from dlux import access
from dlux.models import Scope, ScopeSettings, SystemSettings, UserActivityLog
from dlux.order_checks import check_order_fields
from dlux.tests.document_files_app.models import HousePress, Imprint, LegacyFileText, LentVolume, Paper, Press, Shelf, ShelfLabel, Volume
from dlux.translations.strings import DLUX_STRINGS
from dlux.utils import save_order
from dlux.views.sections import DynamicModalManagerView

User = get_user_model()


class _OrderBase(TestCase):
    model, field = Volume, 'weight'

    def setUp(self):
        cache.clear()
        settings_row = SystemSettings.load()
        settings_row.is_configured = True
        settings_row.save()
        self.declare(self.model, self.field)
        self.ann = self.person('ann')
        self.addCleanup(cache.clear)

    def declare(self, model, field, name='dlux_order_field'):
        patcher = patch.object(model, name, field, create=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def person(self, name, *codenames, scope=None):
        user = User.objects.create_user(f'{name}_order', f'{name}@example.com', 'pass12345678')
        if codenames != (None,):
            names = codenames or (f'change_{self.model._meta.model_name}',)
            user.user_permissions.add(*Permission.objects.filter(codename__in=names))
        if scope:
            user.profile.scope = scope
            user.profile.save()
        return User.objects.get(pk=user.pk)

    def make(self, *weights):
        return [Volume.objects.create(title=f'V{place}', weight=weight) for place, weight in enumerate(weights)]

    def post(self, order, before, user=None, model=None, **more):
        client = Client()
        client.force_login(user or self.ann)
        address = reverse('dlux_save_order', args=[(model or self.model)._meta.app_label, (model or self.model)._meta.model_name])
        return client.post(address, {'order': [str(getattr(row, 'pk', row)) for row in order],
                                     'before': json.dumps([str(getattr(row, 'pk', row)) for row in before])}, **more)

    def sequence(self):
        return [title for title in Volume.objects.order_by('weight', 'pk').values_list('title', flat=True)]

    def weights(self):
        return dict(Volume.objects.values_list('title', 'weight'))

    def assertRefused(self, response, status, text):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()['message'], DLUX_STRINGS['en'][text])


class PlacesTests(_OrderBase):
    def test_a_whole_list_gets_the_posted_order(self):
        a, b, c = self.make(1, 2, 3)
        response = self.post([c, a, b], [a, b, c])
        self.assertEqual(response.json(), {'success': True, 'changed': 3})
        self.assertEqual(self.sequence(), ['V2', 'V0', 'V1'])

    def test_a_filtered_list_only_exchanges_the_places_of_what_it_shows(self):
        a, b, c, d, e = self.make(10, 20, 30, 40, 50)
        self.post([e, a, c], [a, c, e])
        self.assertEqual(self.sequence(), ['V4', 'V1', 'V0', 'V3', 'V2'])
        self.assertEqual({self.weights()['V1'], self.weights()['V3']}, {20, 40})

    def test_records_without_an_order_yet_get_one_and_those_not_shown_keep_their_place(self):
        a, b, c, d = self.make(0, 0, 0, 0)
        self.post([c, a], [a, c])
        self.assertEqual(self.sequence(), ['V2', 'V1', 'V0', 'V3'])
        self.assertEqual(len(set(self.weights().values())), 4)

    def test_equal_numbers_elsewhere_are_left_alone(self):
        a, b, c, d = self.make(1, 2, 7, 7)
        self.post([b, a], [a, b])
        self.assertEqual(self.weights(), {'V0': 2, 'V1': 1, 'V2': 7, 'V3': 7})

    def test_a_tie_moves_the_numbers_after_it_only_as_far_as_needed(self):
        a, b, c, d, e = self.make(1, 1, 2, 9, 9)
        self.post([b, a], [a, b])
        self.assertEqual(self.weights(), {'V1': 1, 'V0': 2, 'V2': 3, 'V3': 9, 'V4': 9})

    def test_the_page_may_break_ties_differently(self):
        a, b, c = self.make(0, 0, 0)
        self.post([a, b, c], [c, b, a])
        self.assertEqual(self.weights(), {'V0': 0, 'V1': 1, 'V2': 2})

    def test_the_highest_number_first(self):
        self.declare(Volume, '-weight')
        a, b, c, d = self.make(9, 5, 5, 1)
        self.post([d, a, b], [a, b, d])
        self.assertEqual(self.weights(), {'V3': 9, 'V0': 5, 'V2': 5, 'V1': 1})

    def test_empty_numbers_come_last_and_get_one(self):
        self.declare(Volume, 'number')
        rows = [Volume.objects.create(title=f'N{place}', number=number) for place, number in enumerate((4, None, None))]
        self.assertEqual(self.post(rows[::-1], rows).status_code, 200)
        self.assertEqual(list(Volume.objects.order_by('number').values_list('title', 'number')), [('N2', 4), ('N1', 5), ('N0', 6)])

    def test_empty_numbers_of_others_stay_empty(self):
        self.declare(Volume, 'number')
        rows = [Volume.objects.create(title=f'N{place}', number=number) for place, number in enumerate((1, 2, None))]
        self.post([rows[1], rows[0]], rows[:2])
        self.assertEqual(dict(Volume.objects.values_list('title', 'number')), {'N0': 2, 'N1': 1, 'N2': None})

    def test_numbers_that_no_two_records_may_share_change_places(self):
        self.declare(Volume, 'number')
        rows = [Volume.objects.create(title=f'N{place}', number=place + 1) for place in range(3)]
        connection.check_constraints()  # PostgreSQL makes no index while some are still to be checked.
        with connection.cursor() as cursor:
            cursor.execute('CREATE UNIQUE INDEX one_number ON document_files_app_volume (number)')
        with patch.object(save_order, '_is_unique', return_value=True):
            self.assertEqual(self.post(rows[::-1], rows).status_code, 200)
        self.assertEqual(dict(Volume.objects.values_list('title', 'number')), {'N0': 3, 'N1': 2, 'N2': 1})

    def test_long_lists(self):
        rows = self.make(*[0] * 700)
        response = self.post(rows[::-1], rows)
        self.assertEqual(response.json()['changed'], 699)
        self.assertEqual(self.sequence(), [f'V{place}' for place in reversed(range(700))])

    def test_lists_of_other_parents_stay_untouched_when_the_numbers_differ(self):
        first, second = (Press.objects.create(name=name) for name in 'ab')
        rows = {name: Volume.objects.create(title=name, press=press, weight=weight)
                for press, names in ((first, 'ABC'), (second, 'XYZ')) for weight, name in enumerate(names, 1)}
        response = self.post([rows['B'], rows['A'], rows['C']], [rows['A'], rows['B'], rows['C']])
        self.assertEqual(response.json()['changed'], 2)
        self.assertEqual(self.weights(), {'A': 2, 'B': 1, 'C': 3, 'X': 1, 'Y': 2, 'Z': 3})

    def test_a_named_parent_keeps_a_first_order_within_its_own_records(self):
        self.declare(Volume, 'press', 'dlux_order_within')
        first, second = (Press.objects.create(name=name) for name in 'ab')
        rows = {name: Volume.objects.create(title=name, press=press)
                for press, names in ((first, 'ABC'), (second, 'XYZ'), (None, 'NO')) for name in names}
        self.assertEqual(self.post([rows['C'], rows['A']], [rows['A'], rows['C']]).status_code, 200)
        self.assertEqual(self.weights(), {'C': 0, 'B': 1, 'A': 2, 'X': 0, 'Y': 0, 'Z': 0, 'N': 0, 'O': 0})
        self.assertEqual(self.post([rows['O'], rows['N']], [rows['N'], rows['O']]).status_code, 200)
        self.assertEqual(self.weights(), {'C': 0, 'B': 1, 'A': 2, 'X': 0, 'Y': 0, 'Z': 0, 'N': 1, 'O': 0})
        self.assertRefused(self.post([rows['X'], rows['A']], [rows['A'], rows['X']]), 400, 'sortable_not_saved')

    @isolate_apps('dlux.tests.document_files_app')
    def test_a_number_in_the_table_of_a_parent_model_whose_key_is_another(self):
        class Plate(models.Model):
            dlux_order_field = 'rank'
            rank = models.IntegerField(default=0)

            class Meta:
                app_label = 'document_files_app'

        class NumberedPlate(Plate):
            code = models.IntegerField(primary_key=True)
            plate = models.OneToOneField(Plate, parent_link=True, on_delete=models.CASCADE)

            class Meta:
                app_label = 'document_files_app'

        with connection.cursor() as cursor:
            cursor.execute('CREATE TABLE document_files_app_plate (id integer PRIMARY KEY, rank integer NOT NULL)')
            cursor.execute('CREATE TABLE document_files_app_numberedplate (code integer PRIMARY KEY, plate_id integer NOT NULL)')
        for key, rank in ((1, 7), (2, 8)):
            Plate.objects.create(id=key, rank=rank)
        for key, rank in ((1, 1), (2, 2)):
            NumberedPlate.objects.create(code=key, id=key + 10, rank=rank)
        ranks = lambda: dict(Plate.objects.values_list('id', 'rank'))
        self.assertEqual(save_order.put_in_order(self.ann, NumberedPlate, [2, 1], [1, 2]), 2)
        self.assertEqual(ranks(), {1: 7, 2: 8, 11: 2, 12: 1})
        Plate.objects.filter(id__gt=10).update(rank=0)
        with patch.object(save_order, '_is_unique', return_value=True):
            self.assertEqual(save_order.put_in_order(self.ann, NumberedPlate, [2, 1], [1, 2]), 1)
        self.assertEqual(ranks(), {1: 7, 2: 8, 11: 1, 12: 0})

    def test_a_record_that_somebody_adds_during_the_save(self):
        a, b = self.make(0, 0)
        read = save_order._sequence

        def read_later(*args):
            Volume.objects.get_or_create(title='new')
            return read(*args)

        with patch.object(save_order, '_sequence', read_later):
            self.assertEqual(self.post([b, a], [a, b]).status_code, 200)
        self.assertEqual(self.weights(), {'V1': 0, 'V0': 1, 'new': 0})

    def test_a_refusal_of_the_database_is_an_answer(self):
        a, b = self.make(1, 2)
        with patch('dlux.api.save_order.put_in_order', side_effect=IntegrityError), self.assertLogs('dlux', 'ERROR'):
            self.assertRefused(self.post([b, a], [a, b]), 409, 'sortable_not_saved')


class OtherPersonTests(_OrderBase):
    def test_an_order_saved_meanwhile_is_told_and_stays(self):
        a, b, c, hidden = self.make(1, 2, 3, 4)
        self.post([b, a, c], [a, b, c], user=self.person('ben'))
        response = self.post([c, a, b], [a, b, c])
        self.assertRefused(response, 409, 'sortable_changed')
        self.assertEqual(response.json()['order'], [str(row.pk) for row in (b, a, c)])
        self.assertEqual(self.sequence(), ['V1', 'V0', 'V2', 'V3'])

    def test_the_first_order_of_records_without_one_counts_too(self):
        a, b, c = self.make(0, 0, 0)
        self.post([b, a, c], [a, b, c], user=self.person('ben'))
        self.assertRefused(self.post([c, a, b], [a, b, c]), 409, 'sortable_changed')

    def test_an_order_told_from_the_highest_number(self):
        self.declare(Volume, '-weight')
        a, b = self.make(2, 1)
        self.post([b, a], [a, b], user=self.person('ben'))
        a2, b2 = Volume.objects.get(pk=a.pk), Volume.objects.get(pk=b.pk)
        self.assertGreater(b2.weight, a2.weight)
        c, = self.make(0)
        response = self.post([c, a, b], [a, b, c])
        self.assertEqual(response.json()['order'], [str(b.pk), str(a.pk), str(c.pk)])

    def test_the_same_order_saved_by_both_is_fine(self):
        a, b, c = self.make(1, 2, 3)
        self.post([b, a, c], [a, b, c], user=self.person('ben'))
        self.assertEqual(self.post([b, a, c], [a, b, c]).json(), {'success': True, 'changed': 0})

    def test_a_deleted_record(self):
        a, b, c = self.make(1, 2, 3)
        c.delete()
        self.assertRefused(self.post([b, a, c.pk or 999999], [a, b, c.pk or 999999]), 409, 'sortable_gone')
        self.assertEqual(self.sequence(), ['V0', 'V1'])


class WindowTests(_OrderBase):
    """A window that saves a record leaves to others what they wrote since it read the record."""

    def save(self, record, data, meanwhile, fields=('title',)):
        """Post the window of ``record``; ``meanwhile()`` runs between its reading and its saving."""
        build = DynamicModalManagerView._build_form

        def slow(view, *args, **kwargs):
            meanwhile()
            return build(view, *args, **kwargs)

        client = Client()
        client.force_login(User.objects.create_superuser('window', 'w@example.com', 'pass12345678'))
        meta = record._meta
        with patch.object(DynamicModalManagerView, '_build_form', slow), \
                patch.object(DynamicModalManagerView, '_window_form', lambda *_: modelform_factory(type(record), fields=fields)):
            return client.post(reverse('modal_manager', args=[meta.app_label, meta.object_name, record.pk]), data)

    def test_an_order_saved_meanwhile_stays(self):
        a, b, c = self.make(1, 2, 3)
        for fields, data in ((('title',), {'title': 'New'}), (('title', 'weight'), {'title': 'New', 'weight': 1})):
            with self.subTest(fields):
                Volume.objects.filter(pk=a.pk).update(title='V0', weight=1)
                saved = self.save(a, data, lambda: Volume.objects.filter(pk=a.pk).update(weight=3), fields)
                self.assertTrue(saved.json()['success'], saved.content)
                a.refresh_from_db()
                self.assertEqual((a.title, a.weight), ('New', 3))
                User.objects.filter(username='window').delete()

    def test_a_place_that_the_person_typed_is_stored(self):
        a, = self.make(1)
        self.save(a, {'title': 'New', 'weight': 8}, lambda: Volume.objects.filter(pk=a.pk).update(weight=3), ('title', 'weight'))
        self.assertEqual(self.weights(), {'New': 8})

    def test_a_record_deleted_meanwhile_does_not_come_back(self):
        for delete in (Paper.delete, Paper.hard_delete):
            with self.subTest(delete.__name__):
                paper = Paper.objects.create(title='Old')
                answer = self.save(paper, {'title': 'New'}, lambda: delete(Paper.objects.get(pk=paper.pk)))
                self.assertGone(answer)
                self.assertFalse(Paper.objects.filter(pk=paper.pk).exists())
                self.assertFalse(Paper.all_objects.filter(title='New').exists())
                User.objects.filter(username='window').delete()

    def assertGone(self, answer):
        self.assertEqual(answer.status_code, 404)
        self.assertEqual(answer.json(), {'success': False, 'error': DLUX_STRINGS['en']['save_record_gone']})

    def test_a_record_deleted_before_it_is_saved(self):
        paper = Paper.objects.create(title='Old')
        Paper.objects.get(pk=paper.pk).delete()
        self.assertGone(self.save(paper, {'title': 'New'}, lambda: None))

    def test_a_section_deleted_meanwhile_does_not_come_back(self):
        client = Client()
        client.force_login(User.objects.create_superuser('window', 'w@example.com', 'pass12345678'))

        for when in ('before', 'during'):
            with self.subTest(when):
                shelf = Shelf.objects.create(name='Old')
                if when == 'before':
                    Shelf.objects.all().delete()
                with patch('dlux.views.sections.set_field_attrs', lambda *_: Shelf.objects.all().delete()):
                    answer = client.post(reverse('manage_sections') + f'?model=shelf&id={shelf.pk}', {'name': 'New', 'code': 'main'})
                self.assertRedirects(answer, reverse('manage_sections'), fetch_redirect_response=False)
                self.assertFalse(Shelf.objects.exists())
                self.assertContains(client.get(answer.url), DLUX_STRINGS['en']['save_record_gone'])

    def test_a_part_of_a_section_deleted_meanwhile(self):
        """Renamed on the sections page, where a script waits for the answer."""
        client = Client()
        client.force_login(User.objects.create_superuser('window', 'w@example.com', 'pass12345678'))
        address = reverse('edit_subsection', args=[999999]) + '?model=shelflabel&parent=shelf'
        with patch('dlux.views.sections._resolve_allowed_subsection_definition', return_value={'model': ShelfLabel}):
            self.assertGone(client.post(address, {'name': 'New'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'))
            self.assertRedirects(client.post(address, {'name': 'New'}), reverse('manage_sections'), fetch_redirect_response=False)
            label = ShelfLabel.objects.create(name='Old')
            address = address.replace('999999', str(label.pk))
            with patch('dlux.views.sections.resolve_form_class_for_model', side_effect=self.without(label)):
                self.assertGone(client.post(address, {'name': 'New'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest'))
        self.assertFalse(ShelfLabel.objects.exists())

    @staticmethod
    def without(record):
        """Builds the form of the model after somebody has deleted ``record``."""
        def build(model):
            model.objects.filter(pk=record.pk).delete()
            return modelform_factory(model, fields=['name'])
        return build

    def test_a_notice_that_fails_does_not_take_the_record_along(self):
        paper = Paper.objects.create(title='Old')

        def fail(*args, **kwargs):
            Scope.objects.create(name='One')
            Scope.objects.create(pk=Scope.objects.get(name='One').pk, name='Two')

        with patch('dlux.notifications.notify_model_event', side_effect=fail) as told:
            answer = self.save(paper, {'title': 'New'}, lambda: None)
        told.assert_called()
        self.assertTrue(answer.json()['success'])
        paper.refresh_from_db()
        self.assertEqual(paper.title, 'New')

    def test_the_key_of_a_record_may_be_changed_in_its_window(self):
        code, other = 'a' * 32, 'b' * 32
        lent = LentVolume.objects.create(code=code, name='Lent')
        answer = self.save(lent, {'code': other, 'name': 'Lent'}, lambda: None, ('code', 'name'))
        self.assertTrue(answer.json()['success'])
        self.assertEqual({row.hex for row in LentVolume.objects.values_list('pk', flat=True)}, {code, other})


@skipUnlessDBFeature('has_select_for_update')
class AtOnceTests(TransactionTestCase):
    def test_two_pages_of_a_list_without_an_order_yet(self):
        """Each page locked its own records first and then waited for those of the other."""
        waits, locked = Barrier(2, timeout=1), save_order._locked

        def slowly(rows, field):
            found = locked(rows, field)
            try:
                waits.wait()
            except BrokenBarrierError:
                pass
            return found

        def put(page):
            try:
                return save_order.put_in_order(ann, Volume, page[::-1], page)
            finally:
                connection.close()

        ann = User.objects.create_superuser('ann', 'ann@example.com', 'pass12345678')
        keys = [Volume.objects.create(title=f'V{place}').pk for place in range(20)]
        with patch.object(Volume, 'dlux_order_field', 'weight', create=True), \
                patch.object(save_order, '_locked', slowly), ThreadPoolExecutor(2) as pool:
            self.assertTrue(all(pool.map(put, (keys[:10], keys[10:]))))
        self.assertEqual(list(Volume.objects.order_by('weight').values_list('pk', flat=True)), keys[9::-1] + keys[:9:-1])


class WhoMayTests(_OrderBase):
    def test_only_by_post_and_signed_in(self):
        address = reverse('dlux_save_order', args=['document_files_app', 'volume'])
        a, b = self.make(1, 2)
        body = {'order': [b.pk, a.pk], 'before': json.dumps([a.pk, b.pk])}
        self.assertEqual(Client().post(address, body).status_code, 302)
        client = Client()
        client.force_login(self.ann)
        self.assertEqual(client.get(address, body).status_code, 405)
        self.assertEqual(self.sequence(), ['V0', 'V1'])

    def test_a_post_without_the_form_token_is_refused(self):
        a, b = self.make(1, 2)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.ann)
        with self.modify_settings(MIDDLEWARE={'prepend': 'django.middleware.csrf.CsrfViewMiddleware'}):
            response = client.post(reverse('dlux_save_order', args=['document_files_app', 'volume']),
                                   {'order': [b.pk, a.pk], 'before': json.dumps([a.pk, b.pk])})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.sequence(), ['V0', 'V1'])

    def test_the_change_permission_of_the_model(self):
        a, b = self.make(1, 2)
        for codename in (None, 'view_volume', 'add_volume', 'change_press'):
            self.assertRefused(self.post([b, a], [a, b], user=self.person(f'no{codename}', codename)), 403, 'sortable_not_allowed')
        self.assertEqual(self.sequence(), ['V0', 'V1'])

    def test_a_section_asks_what_its_window_asks(self):
        with patch.object(Volume, 'is_section', True, create=True):
            a, b = self.make(1, 2)
            self.assertRefused(self.post([b, a], [a, b]), 403, 'sortable_not_allowed')
            self.assertEqual(self.post([b, a], [a, b], user=self.person('head', 'manage_sections')).status_code, 200)

    def test_an_order_field_that_the_person_may_not_see(self):
        self.declare(Volume, 'worth')
        a, b = self.make(1, 2)
        self.assertRefused(self.post([b, a], [a, b]), 403, 'sortable_not_allowed')

    def test_only_models_that_name_their_field(self):
        for model, field in ((Press, None), (Shelf, 'name'), (Press, 'gone'), (Press, 'id'), (Press, '')):
            with self.subTest(field=field), patch.object(model, 'dlux_order_field', field, create=True):
                self.assertRefused(self.post([1, 2], [2, 1], model=model, user=self.person(
                    f'x{field}', f'change_{model._meta.model_name}')), 404, 'sortable_not_saved')
        client = Client()
        client.force_login(self.ann)
        self.assertEqual(client.post('/sys/api/order/nothing/here/').status_code, 404)

    def test_the_projects_row_filters(self):
        a, b, c = self.make(0, 0, 0)

        def not_b(queryset, user):
            return queryset.exclude(pk=b.pk) if queryset.model is Volume else queryset

        access.register_modal_queryset_filter(not_b)
        self.addCleanup(access.unregister_modal_queryset_filter, not_b)
        self.assertRefused(self.post([b, a], [a, b]), 409, 'sortable_gone')
        self.assertEqual(self.weights(), {'V0': 0, 'V1': 0, 'V2': 0})
        self.assertEqual(self.post([c, a], [a, c]).status_code, 200)
        self.assertEqual(self.weights()['V1'], 0, 'a record the person may not see is not written')


class ScopeTests(_OrderBase):
    model, field = LegacyFileText, 'page_count'

    def test_records_of_another_scope(self):
        scopes = ScopeSettings.load()
        scopes.is_enabled = True
        scopes.save()
        self.addCleanup(cache.clear)
        north, south = Scope.objects.create(name='North'), Scope.objects.create(name='South')
        kind = ContentType.objects.get_for_model(Volume)
        rows = {name: LegacyFileText.objects.create(content_type=kind, object_id=1, file_sha256=name, scope=scope)
                for name, scope in (('n1', north), ('s1', south), ('n2', north))}
        user = self.person('norah', scope=north)
        self.assertRefused(self.post([rows['s1'], rows['n1']], [rows['n1'], rows['s1']], user=user), 409, 'sortable_gone')
        self.assertEqual(self.post([rows['n2'], rows['n1']], [rows['n1'], rows['n2']], user=user).status_code, 200)
        self.assertEqual(dict(LegacyFileText.all_objects.values_list('file_sha256', 'page_count')), {'n2': 0, 'n1': 1, 's1': 0})


class RequestTests(_OrderBase):
    def test_what_is_no_order(self):
        a, b, c = self.make(1, 2, 3)
        for order, before in (([], []), ([b, a], [a]), ([a, a], [a, a]), ([b, a], [a, c]), (['x', a], [a, 'x']), (['9' * 400], ['9' * 400])):
            with self.subTest(order=order):
                self.assertIn(self.post(order, before).status_code, (400, 409))
        client = Client()
        client.force_login(self.ann)
        address = reverse('dlux_save_order', args=['document_files_app', 'volume'])
        for before in ('', 'no json', '{"a": 1}', '[null]', '[[1]]', '7', '[{}]', '[' * 100000):
            with self.subTest(before=before):
                self.assertRefused(client.post(address, {'order': [a.pk], 'before': before}), 400, 'sortable_not_saved')
        self.assertEqual(self.sequence(), ['V0', 'V1', 'V2'])

    def test_keys_that_are_no_numbers(self):
        rows = [LentVolume.objects.create(name=name) for name in 'ab']
        keys = [str(row.pk) for row in rows]
        from dlux.api.save_order import _keys

        self.assertEqual(_keys(LentVolume, keys), [row.pk for row in rows])
        self.assertIsNone(_keys(LentVolume, ['1']))


class LogTests(_OrderBase):
    def test_one_entry_for_a_save_and_none_for_nothing(self):
        rows = self.make(1, 2, 3)
        logged = UserActivityLog.objects.filter(model_key='document_files_app.volume', action='UPDATE')
        before = logged.count()
        self.post(rows[::-1], rows)
        self.assertEqual(logged.count(), before + 1)
        entry = logged.latest('pk')
        self.assertEqual((entry.created_by, entry.details), (self.ann, {'order': [str(row.pk) for row in rows[::-1]]}))
        self.post(rows[::-1], rows)
        self.post(rows, rows)
        self.assertEqual(logged.count(), before + 1)


class CheckTests(SimpleTestCase):
    def test_a_name_that_is_no_whole_number(self):
        with patch.object(Press, 'dlux_order_field', 'name', create=True):
            # The table of its own beside it and the proxy have the name from it.
            self.assertEqual({(message.id, message.obj) for message in check_order_fields()},
                             {('dlux.E601', model) for model in (Press, Imprint, HousePress)})
        with patch.object(Press, 'dlux_order_field', '-rank', create=True):
            self.assertEqual(check_order_fields(), [])

    def test_a_parent_that_is_no_column_of_the_model(self):
        with patch.object(Volume, 'dlux_order_field', 'weight', create=True):
            for name, found in (('gone', ['dlux.E602']), ('labels', ['dlux.E602']), ('press', []), ('', [])):
                with self.subTest(name=name), patch.object(Volume, 'dlux_order_within', name, create=True):
                    self.assertEqual([message.id for message in check_order_fields()], found)

    @isolate_apps('dlux.tests.document_files_app')
    def test_which_numbers_are_unique(self):
        class One(models.Model):
            a = models.IntegerField(unique=True)
            b = models.IntegerField()
            c = models.IntegerField()
            d = models.IntegerField()

            class Meta:
                app_label = 'document_files_app'
                unique_together = [('b', 'd')]
                constraints = [models.UniqueConstraint(fields=['c', 'd'], name='c_d')]

        class Two(models.Model):
            e = models.IntegerField()

            class Meta:
                app_label = 'document_files_app'

        self.assertEqual([save_order._is_unique(One._meta.get_field(name)) for name in 'abcd'], [True] * 4)
        self.assertFalse(save_order._is_unique(Two._meta.get_field('e')))
