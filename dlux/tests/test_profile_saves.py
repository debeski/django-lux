"""Editing a person's details writes those details and nothing else of the profile.

Each test changes other fields of the profile between the moment the form or view
reads it and the moment it writes it, as another request would.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
from threading import Barrier, Event
from unittest.mock import patch

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.models.signals import pre_save
from django.test import Client, RequestFactory, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from dlux.admin_actions.force_password_change import force_password_change_for_all_non_superusers
from dlux.forms import CustomUserChangeForm, CustomUserCreationForm, UserProfileEditForm
from dlux.middleware import _thread_locals
from dlux.models import Profile, SystemSettings
from dlux.patches import _persist_table_page_size_preference
from dlux.utils.config import normalize_profile_config
from dlux.utils.preferences import change_preferences
from dlux.views.sidebar import toggle_sidebar

User = get_user_model()
MEANWHILE = {'backup_codes': ['left'], 'is_totp_2fa_enabled': True, 'is_configured': True}


@contextmanager
def another_request_changes_the_profile():
    seen = []

    def change(sender, instance, **kwargs):
        if instance.pk:
            seen.append(kwargs.get('update_fields'))
            Profile.all_objects.filter(pk=instance.pk).update(**MEANWHILE)

    pre_save.connect(change, sender=Profile, weak=False)
    try:
        yield seen
    finally:
        pre_save.disconnect(change, sender=Profile)


class ProfileSaveTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('padmin', 'pa@example.com', 'pw12345678')
        self.user = User.objects.create_user('puser', 'pu@example.com', 'pw12345678', first_name='P', last_name='U')
        Profile.all_objects.filter(user=self.user).update(
            backup_codes=['used', 'left'], preferences={'theme': 'dark', 'admin_home_url': '/sys/options/'},
        )
        self.user = User.objects.get(pk=self.user.pk)

    def stored(self, user=None):
        return Profile.all_objects.get(user=user or self.user)

    def assert_kept(self, user=None):
        profile = self.stored(user)
        for field, value in MEANWHILE.items():
            self.assertEqual(getattr(profile, field), value, field)

    def details(self, **changes):
        return {'username': 'puser', 'first_name': 'P', 'last_name': 'U', 'email': 'pu@example.com', 'is_active': 'on', **changes}

    def test_an_administrator_edits_a_person(self):
        form = CustomUserChangeForm(self.details(phone='0911111111'), instance=self.user, user=self.admin)
        self.assertTrue(form.is_valid(), form.errors)
        with another_request_changes_the_profile() as writes:
            form.save()
        self.assertEqual(len(writes), 1)
        self.assertEqual(self.stored().phone, '0911111111')
        self.assertEqual(self.stored().preferences.get('theme'), 'dark')
        self.assert_kept()

    def test_a_person_edits_their_own_details_and_picture(self):
        raw = BytesIO()
        Image.new('RGB', (40, 40), 'red').save(raw, 'PNG')
        for files, stored in (({}, False), ({'profile_picture': SimpleUploadedFile('me.png', raw.getvalue(), 'image/png')}, True)):
            with self.subTest(picture=stored):
                form = UserProfileEditForm(self.details(phone='0922222222'), files, instance=User.objects.get(pk=self.user.pk))
                self.assertTrue(form.is_valid(), form.errors)
                with another_request_changes_the_profile():
                    form.save()
                profile = self.stored()
                self.assertEqual(profile.phone, '0922222222')
                self.assertEqual(bool(profile.profile_picture), stored)
                self.assertEqual(profile.preferences, {'theme': 'dark', 'admin_home_url': '/sys/options/'})
                self.assert_kept()
        self.stored().profile_picture.delete(save=False)

    def test_a_field_left_as_it_was_keeps_what_another_request_stored(self):
        settings = SystemSettings.load()
        settings.profile_config = normalize_profile_config({'allow_user_home_url': True})
        settings.is_configured = True
        settings.save()
        SystemSettings.clear_cache()
        self.addCleanup(cache.clear)
        for form_class in (CustomUserChangeForm, UserProfileEditForm):
            with self.subTest(form=form_class.__name__):
                Profile.all_objects.filter(user=self.user).update(phone='0911111111', preferences={'admin_home_url': '/sys/options/'})
                user = User.objects.get(pk=self.user.pk)
                kwargs = {'user': self.admin} if form_class is CustomUserChangeForm else {}
                form = form_class(self.details(first_name='Q', phone='0911111111', assigned_home_url='/sys/options/'), instance=user, **kwargs)
                self.assertTrue(form.is_valid(), form.errors)
                Profile.all_objects.filter(user=self.user).update(phone='0999999999', preferences={'admin_home_url': '/sys/users/'})
                form.save()
                self.assertEqual(User.objects.get(pk=self.user.pk).first_name, 'Q')
                self.assertEqual(self.stored().phone, '0999999999')
                self.assertEqual(self.stored().preferences, {'admin_home_url': '/sys/users/'})

    def test_a_cleared_field_is_cleared(self):
        for form_class in (CustomUserChangeForm, UserProfileEditForm):
            with self.subTest(form=form_class.__name__):
                Profile.all_objects.filter(user=self.user).update(phone='0911111111')
                kwargs = {'user': self.admin} if form_class is CustomUserChangeForm else {}
                form = form_class(self.details(phone=''), instance=User.objects.get(pk=self.user.pk), **kwargs)
                self.assertTrue(form.is_valid(), form.errors)
                form.save()
                self.assertFalse(self.stored().phone)

    def test_a_new_person_gets_every_field_of_the_form(self):
        form = CustomUserCreationForm({
            'username': 'newone', 'password1': 'A-long-pass-9', 'password2': 'A-long-pass-9', 'first_name': 'N', 'last_name': 'O',
            'email': 'n@example.com', 'phone': '0933333333', 'is_active': 'on', 'force_password_change': 'on',
        }, user=self.admin)
        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()
        self.assertEqual(self.stored(user).phone, '0933333333')
        self.assertIs(self.stored(user).preferences['force_password_change'], True)

    def test_who_edited_and_when_is_still_recorded(self):
        before = self.stored().updated_at
        _thread_locals.user = self.admin
        self.addCleanup(lambda: setattr(_thread_locals, 'user', None))
        form = CustomUserChangeForm(self.details(phone='0944444444'), instance=self.user, user=self.admin)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(self.stored().updated_by, self.admin)
        self.assertGreater(self.stored().updated_at, before)

    def test_resetting_the_preferences(self):
        self.client.force_login(self.user)
        with another_request_changes_the_profile():
            response = self.client.post(reverse('reset_preferences'))
        self.assertEqual(response.json(), {'success': True})
        self.assertEqual(self.stored().preferences, {'admin_home_url': '/sys/options/'})
        self.assert_kept()

    def request(self, data=None):
        """A request whose person was read before anybody else changed the profile."""
        request = RequestFactory().post('/', data or {})
        request.user, request.session = User.objects.select_related('profile').get(pk=self.user.pk), {}
        return request

    def test_a_page_that_was_open_does_not_take_away_what_was_stored_since(self):
        def page_size(request):
            _persist_table_page_size_preference(request, 50)
            self.assertEqual(request.user.profile.preferences['table_page_size'], 50)

        for write, key, value in ((page_size, 'table_page_size', 50), (toggle_sidebar, 'sidebar_collapsed', True)):
            with self.subTest(key):
                request = self.request({'collapsed': 'true'})
                force_password_change_for_all_non_superusers()
                change_preferences(self.user.pk, lambda prefs, _profile: prefs.update(theme='light'))
                write(request)
                self.assertEqual(self.stored().preferences, {
                    'admin_home_url': '/sys/options/', 'theme': 'light', 'force_password_change': True, key: value})
                Profile.all_objects.filter(user=self.user).update(preferences={'theme': 'dark', 'admin_home_url': '/sys/options/'})

    def test_a_page_size_that_is_stored_already_costs_no_query_and_no_lock(self):
        change_preferences(self.user.pk, lambda prefs, _profile: prefs.update(table_page_size=50))
        request = self.request()
        with self.assertNumQueries(0):
            _persist_table_page_size_preference(request, 50)
        with CaptureQueriesContext(connection) as queries:
            _persist_table_page_size_preference(request, 20)
        # The row that is locked, and the three of every save of a profile. SQLite has its lock from a write.
        own_lock = not connection.features.has_select_for_update
        self.assertEqual(len([query for query in queries if 'SAVEPOINT' not in query['sql']]), 4 + own_lock)

    def test_the_mark_for_a_new_password_is_not_the_persons_to_take_off(self):
        force_password_change_for_all_non_superusers()
        client = Client()
        client.force_login(self.user)
        for name, data in (('update_preferences', {'force_password_change': False}), ('reset_preferences', {})):
            # As a request that came in just before the mark was set.
            with self.subTest(name), patch('dlux.auth.forced_change.must_change_password', return_value=False):
                self.assertEqual(client.post(reverse(name), json.dumps(data), content_type='application/json').status_code, 200)
                self.assertIs(self.stored().preferences['force_password_change'], True)

    def test_a_refused_change_leaves_everything_as_it_was(self):
        client = Client()
        client.force_login(self.user)
        before = self.stored().preferences
        for data, status in (({'theme': 'light', 'sidebar_tree': 'x'}, 400), ({'language': 'en', 'note': 'x' * 70000}, 413)):
            answer = client.post(reverse('update_preferences'), json.dumps(data), content_type='application/json')
            self.assertEqual((answer.status_code, self.stored().preferences), (status, before))


@skipUnlessDBFeature('has_select_for_update')
class PreferencesAtOnceTests(TransactionTestCase):
    """Real connections: what one person's tabs and an administrator store at the same moment all stays."""

    def setUp(self):
        self.user = User.objects.create_user('tabs', password='pw12345678')
        row = SystemSettings.load()
        row.is_configured = True
        row.save()

    def at_once(self, *jobs):
        together = Barrier(len(jobs), timeout=60)

        def run(job):
            try:
                together.wait()
                return job()
            finally:
                connection.close()

        with ThreadPoolExecutor(len(jobs)) as pool:
            return list(pool.map(run, jobs))

    def test_the_tabs_of_one_person(self):
        clients = [Client() for _tab in range(8)]
        for client in clients:
            client.force_login(self.user)

        def update(client, data):
            return lambda: client.post(reverse('update_preferences'), json.dumps(data), content_type='application/json').status_code

        def of_app(client, name):
            address = reverse('update_app_preference', args=[name])
            return lambda: client.post(address, json.dumps(name), content_type='application/json').status_code

        jobs = [update(clients[0], {'table_density': 'dense'}), update(clients[1], {'table_page_size': 50}),
                update(clients[2], {'sticky_forms': True}), update(clients[3], {'app': {'shop.a': 1}}),
                of_app(clients[4], 'shop.b'), of_app(clients[5], 'shop.c'),
                lambda: clients[6].post(reverse('toggle_sidebar'), {'collapsed': 'true'}).status_code,
                lambda: change_preferences(self.user.pk, lambda prefs, _profile: prefs.update(admin_home_url='/sys/users/')) and 200]
        for _round in range(5):
            Profile.all_objects.filter(user=self.user).update(preferences={})
            self.assertEqual(set(self.at_once(*jobs)), {200})
            self.assertEqual(Profile.all_objects.get(user=self.user).preferences, {
                'table_density': 'dense', 'table_page_size': 50, 'sticky_forms': True, 'sidebar_collapsed': True,
                'admin_home_url': '/sys/users/', 'app': {'shop.a': 1, 'shop.b': 'shop.b', 'shop.c': 'shop.c'}})

    def test_the_mark_for_everybody_waits_for_a_change_under_way(self):
        changed, marking = Event(), Event()

        def change():
            with transaction.atomic():
                change_preferences(self.user.pk, lambda prefs, _profile: prefs.update(theme='light'))
                changed.set()
                marking.wait(1)

        def mark():
            changed.wait(30)
            force_password_change_for_all_non_superusers()
            marking.set()

        self.at_once(change, mark)
        self.assertEqual(Profile.all_objects.get(user=self.user).preferences, {'theme': 'light', 'force_password_change': True})
