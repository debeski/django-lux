"""Texts that lists, record windows and section requests write themselves follow the language of the page."""

import json
import re
from datetime import timedelta

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from dlux.discovery import is_active_path
from dlux.middleware import _thread_locals
from dlux.models import ActivityLog, Profile
from dlux.translations import get_strings
from dlux.utils.crud import _build_generic_detail_context, _build_generic_filter_class

User = get_user_model()
ARABIC = re.compile('[\u0621-\u064a]')


@override_settings(DLUX_CONFIG={'is_configured': True})
class LanguageTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('root', 'root@example.org', 'testpass123')

    def speak(self, language):
        Profile.all_objects.filter(user=self.user).update(preferences={'language': language})
        self.client.force_login(self.user)
        request = RequestFactory().get('/')
        request.session, request.user = {'lang': language}, User.objects.get(pk=self.user.pk)
        _thread_locals.request = request
        self.addCleanup(lambda: setattr(_thread_locals, 'request', None))
        self.assertEqual(get_strings()['filter_year'], get_strings(language)['filter_year'])
        return get_strings(language)

    def test_the_year_and_dates_of_a_generic_filter(self):
        for language in ('en', 'ar'):
            with self.subTest(language):
                s = self.speak(language)
                form = _build_generic_filter_class(ActivityLog)({}, queryset=ActivityLog.objects.all()).form
                self.assertEqual(form.fields['year'].choices[0][1], s['filter_year'])
                self.assertEqual([form.fields[name].widget.attrs['placeholder'] for name in ('date_gte', 'date_lte')],
                                 [s['filter_date_from'], s['filter_date_to']])

    def test_the_download_button_of_a_record(self):
        profile = Profile.all_objects.get(user=self.user)
        profile.profile_picture.name = 'a.png'
        for language in ('en', 'ar'):
            with self.subTest(language):
                s = self.speak(language)
                shown = str(_build_generic_detail_context(profile, request=_thread_locals.request))
                self.assertIn(f"</i> {s['label_download']}</a>", shown)

    def test_a_moment_ago_is_not_zero_minutes(self):
        tag = Template('{% load dlux_tags %}{% dlux_timesince moment %}')
        for language in ('en', 'ar'):
            with self.subTest(language):
                s = self.speak(language)
                now = timezone.now()
                self.assertEqual(tag.render(Context({'moment': now})), s['time_just_now'])
                self.assertNotEqual(tag.render(Context({'moment': now - timedelta(minutes=2)})), s['time_just_now'])

    def test_what_a_section_request_answers(self):
        address = reverse('delete_section')
        for language in ('en', 'ar'):
            s = self.speak(language)
            for key, response in (
                ('err_invalid_method', self.client.get(address)),
                ('err_section_request', self.client.post(address, '{', content_type='application/json')),
                ('err_section_request', self.client.post(address, '{}', content_type='application/json')),
                ('err_section_not_found', self.client.post(
                    address, json.dumps({'model': 'none', 'pk': 1}), content_type='application/json')),
                ('err_section_request', self.client.get(reverse('get_section_details'))),
            ):
                with self.subTest(language=language, key=key):
                    self.assertEqual(response.json()['error'], s[key])
                    self.assertEqual(bool(ARABIC.search(s[key])), language == 'ar')


class ActiveEntryTests(SimpleTestCase):
    def test_the_front_page_is_only_active_on_itself(self):
        self.assertTrue(is_active_path('/', '/'))
        self.assertFalse(is_active_path('/sys/users/', '/'))
        self.assertTrue(is_active_path('/sys/users/3/', '/sys/users/'))
        self.assertFalse(is_active_path('/sys/users-old/', '/sys/users/'))

    def test_the_tag_agrees(self):
        tag = Template("{% load sidebar_tags %}{% sidebar_item_class 'manage_users' %}")
        for path, expected in ((reverse('manage_users'), 'active'), ('/', '')):
            self.assertEqual(tag.render(Context({'request': RequestFactory().get(path)})), expected)
