"""Buttons that show only an icon, and filters without a visible label, have a name to read out."""
import re
from html.parser import HTMLParser
from pathlib import Path

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
from django import forms
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, TestCase
from django.urls import reverse

from dlux.links import profile_address
from dlux.models import SystemSettings
from dlux.translations import get_strings
from dlux.utils import setup_filter_helper

_VOID = {'area', 'br', 'col', 'hr', 'img', 'input', 'link', 'meta', 'source', 'wbr'}


class _Controls(HTMLParser):
    """The buttons, links and selects of a page, with the text inside each."""

    def __init__(self):
        super().__init__()
        self.open, self.found, self.headings, self.labelled = [], [], [], set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'label' and attrs.get('for'):
            self.labelled.add(attrs['for'])
        if tag not in _VOID:
            self.open.append({'tag': tag, 'attrs': attrs, 'text': ''})

    def handle_endtag(self, tag):
        while self.open:
            node = self.open.pop()
            if node['tag'] in ('button', 'a', 'select'):
                self.found.append(node)
            if node['tag'] == 'h1':
                self.headings.append(node['text'].strip())
            if self.open:
                self.open[-1]['text'] += node['text']
            if node['tag'] == tag:
                break

    def handle_data(self, data):
        if self.open:
            self.open[-1]['text'] += data


def _controls(html):
    page = _Controls()
    page.feed(html)
    return page


def _nameless(page):
    names = []
    for node in page.found:
        attrs = node['attrs']
        named = attrs.get('aria-label') or attrs.get('title') or attrs.get('aria-labelledby')
        if node['tag'] == 'select':
            named = named or attrs.get('id') in page.labelled
        else:
            named = named or node['text'].strip()
        if not named and 'hidden' not in attrs:
            names.append(f"{node['tag']} {attrs}")
    return names


class NamedControlsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser('names', 'names@example.com', 'names-pass-1')
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()

    def setUp(self):
        cache.clear()
        self.client.force_login(self.user)

    def page(self, name, lang='en', **query):
        self.user.profile.preferences = {**(self.user.profile.preferences or {}), 'language': lang}
        self.user.profile.save()
        response = self.client.get(reverse(name), query)
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_every_control_of_the_staff_pages_has_a_name(self):
        for name, query in (
            ('options_view', {}), ('user_profile', {}), ('user_profile', {'section': 'security'}),
            ('user_profile', {'section': 'devices'}), ('manage_users', {}), ('manage_users', {'keyword': 'x'}),
            ('user_activity_log', {}), ('user_activity_log', {'keyword': 'x', 'year': '2026'}),
            ('reports_overview', {}),
        ):
            with self.subTest(page=name, query=query):
                self.assertEqual(_nameless(_controls(self.page(name, **query))), [])

    def test_the_names_are_in_the_language_of_the_page(self):
        for lang in ('ar', 'en'):
            with self.subTest(lang=lang):
                strings = get_strings(lang)
                html = self.page('user_activity_log', lang=lang, keyword='x')
                for key in (
                    'logout', 'options_title', 'table_density_dense', 'table_density_roomy', 'table_density_balanced',
                    'filter_search_action', 'filter_clear_action', 'filter_year',
                ):
                    self.assertIn(f'aria-label="{strings[key]}"', html, key)

    def test_the_older_filter_form_names_its_buttons_too(self):
        class Filter(django_filters.FilterSet):
            status = django_filters.ChoiceFilter(choices=[('a', 'A')], label='Status')

            class Meta:
                model = get_user_model()
                fields = []

        request = RequestFactory().get('/', {'status': 'a'})
        filter_obj = Filter(request.GET, queryset=get_user_model().objects.all(), request=request)
        setup_filter_helper(filter_obj, request)
        from crispy_forms.utils import render_crispy_form

        page = _controls(render_crispy_form(filter_obj.form, helper=filter_obj.form.helper))
        self.assertEqual(len([node for node in page.found if node['tag'] == 'select']), 1)
        self.assertEqual(_nameless(page), [])

    def test_a_name_the_project_gave_its_filter_stays(self):
        from dlux.utils import set_field_attrs

        class Form(forms.Form):
            state = forms.ChoiceField(choices=[('', '-')], widget=forms.Select(attrs={'aria-label': 'Its own'}))

        form = Form()
        set_field_attrs(form, inline_labels=True)
        self.assertEqual(form.fields['state'].widget.attrs['aria-label'], 'Its own')

    def test_every_page_has_one_main_heading(self):
        for name, query in (
            ('options_view', {}), ('user_profile', {}), ('user_profile', {'section': 'security'}),
            ('user_profile', {'section': 'devices'}), ('manage_users', {}), ('user_activity_log', {}), ('reports_overview', {}),
        ):
            with self.subTest(page=name, query=query):
                self.assertEqual(len(_controls(self.page(name, **query)).headings), 1)

    def test_the_delete_question_ends_with_the_mark_of_its_language(self):
        for lang, mark in (('en', '?'), ('ar', '؟')):
            with self.subTest(lang=lang):
                question = re.search(r'id="userName"></span></strong>(.*?)</p>', self.page('manage_users', lang=lang))
                self.assertEqual(question.group(1), mark)

    def test_no_stylesheet_is_linked_twice(self):
        for name in ('options_view', 'user_profile', 'manage_users', 'user_activity_log', 'manage_sections'):
            with self.subTest(page=name):
                html = re.sub(r'<template.*?</template>', '', self.page(name), flags=re.S)
                sheets = re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)
                self.assertEqual(sorted(sheets), sorted(set(sheets)))
                self.assertTrue(any('forms/css/form_fields.css' in sheet for sheet in sheets))


class PopUpTextTests(TestCase):
    """What a script asks or says in a pop-up comes from the translated texts."""

    STATIC = Path(__file__).resolve().parents[1] / 'static' / 'dlux'

    def scripts(self):
        for path in sorted(self.STATIC.rglob('*.js')):
            if 'vendor' not in path.parts and '.min.' not in path.name:
                yield path.relative_to(self.STATIC).as_posix(), path.read_text(encoding='utf-8')

    def test_no_script_asks_or_says_something_in_one_language(self):
        fixed = [
            f'{name}: {match.group(0)}' for name, source in self.scripts()
            for match in re.finditer(r"""\b(?:confirm|alert)\(\s*['"`][^'"`$]{4,}""", source)
            if 'URL not found' not in match.group(0)  # a page built wrong, for its developer
        ]
        self.assertEqual(fixed, [])

    def test_the_question_is_in_both_languages_with_the_name(self):
        for lang in ('en', 'ar'):
            self.assertIn('{name}', get_strings(lang)['delete_question'])
        self.assertNotEqual(get_strings('en')['delete_question_record'], get_strings('ar')['delete_question_record'])


class ProfileSessionQueriesTests(TestCase):
    """The signed-in devices come from one read of the session table."""

    @classmethod
    def setUpTestData(cls):
        settings_obj = SystemSettings.load()
        settings_obj.is_configured = True
        settings_obj.save()

    def setUp(self):
        cache.clear()

    def queries(self, client):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as captured:
            response = client.get(profile_address('devices'))
        self.assertEqual(response.status_code, 200)
        return response, [query['sql'] for query in captured if 'django_session' in query['sql'] and query['sql'].startswith('SELECT')]

    def test_an_engine_that_loads_in_its_own_way_is_asked_for_every_session(self):
        import types
        from unittest import mock

        from django.contrib.sessions.backends.db import SessionStore

        class Strict(SessionStore):
            def load(self):
                return {}

        class Refusing(SessionStore):
            def _get_session_from_db(self):
                return None

        from dlux.views import profile

        for own in (Strict, Refusing):
            with mock.patch.object(profile, 'import_module', return_value=types.SimpleNamespace(SessionStore=own)):
                self.assertFalse(profile._sessions_live_in_table())
        with mock.patch.object(profile, 'import_module', return_value=types.SimpleNamespace(SessionStore=SessionStore)):
            self.assertTrue(profile._sessions_live_in_table())

    def test_more_devices_cost_no_more_queries(self):
        for engine in ('django.contrib.sessions.backends.db', 'django.contrib.sessions.backends.cached_db'):
            with self.subTest(engine=engine), self.settings(SESSION_ENGINE=engine):
                user = get_user_model().objects.create_user(f'devices-{engine[-9:]}', password='devices-pass-1')
                clients = []

                def sign_in(agent):
                    client = self.client_class(HTTP_USER_AGENT=agent)
                    client.force_login(user)
                    client.get(profile_address('devices'))
                    clients.append(client)

                sign_in('Mozilla/5.0 Chrome/122.0 Linux')
                _, alone = self.queries(clients[0])
                for _ in range(6):
                    sign_in('Mozilla/5.0 Firefox/123.0 Windows')
                response, with_others = self.queries(clients[0])
                self.assertEqual(len(with_others), len(alone))
                sessions = response.context['active_sessions']
                self.assertEqual(len(sessions), 7)
                self.assertEqual([item['device_label'] for item in sessions].count('Firefox on Windows'), 6)
