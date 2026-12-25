"""Editing a person's details writes those details and nothing else of the profile.

Each test changes other fields of the profile between the moment the form or view
reads it and the moment it writes it, as another request would.
"""
from contextlib import contextmanager
from io import BytesIO

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models.signals import pre_save
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from dlux.forms import CustomUserChangeForm, CustomUserCreationForm, UserProfileEditForm
from dlux.middleware import _thread_locals
from dlux.models import Profile, SystemSettings
from dlux.utils.config import normalize_profile_config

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
