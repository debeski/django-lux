"""Second labels of DjangoLux's own fields: the names and the signature of a person, and the name of a scope."""
import json
from io import BytesIO
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from openpyxl import load_workbook

from dlux.api.second_label import suggestion
from dlux.fetcher import fetch_excel
from dlux.forms import UserProfileEditForm
from dlux.models import ActivityLog, Profile, Scope, SecondLabel, SystemSettings
from dlux.search import run_search
from dlux.second_labels import fields_on, hand_over, person_name, waiting, write
from dlux.tables import ScopeTable, UserActivityLogTable, UserTable
from dlux.tests.test_second_labels_shown import ShownTests
from dlux.utils.second_label_choices import with_second_labels
from dlux.translations import get_strings

User = get_user_model()
ON = {'auth.user': {'first_name': 'suggest', 'last_name': 'hand'}, 'dlux.profile': {'tagline': 'suggest'}, 'dlux.scope': {'name': 'auto'}}


class PeopleTests(ShownTests):
    def setUp(self):
        super().setUp()
        self.turn_on(ON)
        self.scope = Scope.objects.create(name='Head Office')
        write(self.scope, 'name', 'ar', 'المقر الرئيسي')
        self.sara = User.objects.create_user('sara', password='pw', first_name='Sara', last_name='Salem')
        Profile.all_objects.filter(user=self.sara).update(scope=self.scope, tagline='Always early')
        self.sara = User.objects.get(pk=self.sara.pk)

    def name_her(self, first='سارة', last='سالم'):
        for name, text in (('first_name', first), ('last_name', last)):
            if text:
                write(self.sara, name, 'ar', text)
        return self.sara


class NameTests(PeopleTests, TestCase):
    def test_a_full_name_shows_whole_or_not_at_all(self):
        self.request()
        self.assertEqual(person_name(self.name_her(last='')), 'Sara Salem', 'never half and half')
        self.name_her()
        self.assertEqual(person_name(self.sara), 'سارة سالم')
        self.request('en')
        self.assertEqual(person_name(self.sara), 'Sara Salem')
        self.request()
        self.sara.last_name = 'Omar'
        self.assertEqual(person_name(self.sara), 'Sara Omar')

    def test_a_part_that_is_in_the_language_of_the_page_needs_no_text(self):
        self.request()
        self.name_her()
        self.sara.last_name = 'سالم'
        self.assertEqual(person_name(self.sara), 'سارة سالم')
        self.sara.last_name = ''
        self.assertEqual(person_name(self.sara), 'سارة')

    def test_a_way_of_writing_a_name_that_is_the_projects_own_stays(self):
        self.request()
        self.name_her()
        with mock.patch.object(User, 'get_full_name', lambda self: f'{self.last_name}, {self.first_name}'):
            self.assertEqual(person_name(self.sara), 'Salem, Sara')
        self.assertEqual(person_name(None), '')

    def test_nothing_is_added_to_a_name_by_itself(self):
        self.turn_on({'auth.user': {'first_name': {'mode': 'auto', 'lists': ['general']}, 'last_name': 'auto'}})
        self.assertEqual(fields_on(User), {
            'first_name': {'mode': 'suggest', 'main': '', 'lists': ['general']}, 'last_name': {'mode': 'suggest', 'main': '', 'lists': []}})
        SecondLabel.objects.all().delete()
        User.objects.create_user('light', first_name='Light', last_name='Active')
        self.assertEqual(self.rows(), [])


class ShownPeopleTests(PeopleTests, TestCase):
    def test_the_list_of_people(self):
        for at in range(5):
            User.objects.create_user(f'person{at}', first_name='Sara', last_name='Salem')
        self.name_her()
        request = self.request()
        page = UserTable(User.objects.select_related('profile__scope').order_by('pk'), request=request).as_html(request)
        self.assertIn('سارة سالم', page)
        self.assertIn('المقر الرئيسي', page)
        self.assertIn(json.dumps('عرض سارة سالم').strip('"'), page, 'the menu of the row')
        with CaptureQueriesContext(connection) as queries:
            UserTable(User.objects.select_related('profile__scope').order_by('pk'), request=self.request()).as_html(request)
        self.assertEqual(len([one for one in queries if 'dlux_secondlabel' in one['sql']]), 2, 'people and scopes, each once')

    def test_the_log_the_excel_file_and_the_scopes(self):
        self.name_her()
        request = self.request(user=self.sara)
        entry = ActivityLog.objects.create(created_by=self.sara, action='LOGIN', model_name='session')
        self.request()
        self.assertIn('سارة سالم', UserActivityLogTable([entry], request=request).as_html(request))
        sheet = load_workbook(BytesIO(fetch_excel(self.request(), User.objects.filter(pk=self.sara.pk), columns=('username', 'profile__full_name')).content)).active
        self.assertEqual(list(sheet.iter_rows(values_only=True))[-1], ('sara', 'سارة سالم'))
        self.assertIn('المقر الرئيسي', ScopeTable(Scope.objects.all(), request=self.request()).as_html(request))

    def test_the_windows_and_the_menu(self):
        write(self.name_her().profile, 'tagline', 'ar', 'مبكرة دائماً')
        request = self.request(user=self.sara)
        context = {'user': self.sara, 'target_user': self.sara, 'request': request, 'is_scopes_enabled': True, 'DLUX_STRINGS': get_strings('ar')}
        for template, texts in (('dlux/users/user_hub.html', ('سارة سالم', 'مبكرة دائماً')),
                                ('dlux/users/user_detail_modal.html', ('سارة سالم', 'مبكرة دائماً', 'المقر الرئيسي')),
                                ('dlux/users/_account_profile.html', ('سارة سالم', 'مبكرة دائماً')),
                                ('dlux/scopes/scope_detail.html', ('المقر الرئيسي', 'سارة سالم'))):
            page = render_to_string(template, {**context, 'scope': self.scope, 'users': [self.sara]}, request=request)
            for text in texts:
                with self.subTest(template, text=text):
                    self.assertIn(text, page)
        said = Template('{% load dlux_translation %}{{ user|person_name }}|{{ nobody|person_name }}|{{ admin|person_name }}')
        self.assertEqual(said.render(Context({'user': self.sara, 'nobody': None, 'admin': self.admin})), 'سارة سالم||root')

    def test_a_person_is_found_by_a_name_in_another_language(self):
        self.name_her()
        groups = run_search(self.admin, 'سارة', include_data=True, lang_code='ar', request=self.request())
        self.assertIn('sara', str(groups))


class ProfileFormTests(PeopleTests, TestCase):
    """The form is one of the user, and the signature lies in the profile."""

    def form(self, **given):
        self.request(user=self.sara)
        data = {'first_name': 'Sara', 'last_name': 'Salem', 'tagline': 'Always early', 'email': '', 'phone': '', **given}
        return UserProfileEditForm(data, instance=User.objects.get(pk=self.sara.pk), user=self.sara)

    def save(self, **given):
        form = self.form(**given)
        self.assertEqual(form.errors, {})
        form.save()
        return Profile.all_objects.get(user=self.sara)

    def test_each_of_the_three_says_where_its_text_lies(self):
        write(self.sara.profile, 'tagline', 'ar', 'مبكرة دائماً')
        self.request(user=self.sara)
        form = UserProfileEditForm(instance=User.objects.get(pk=self.sara.pk), user=self.sara)
        marks = {name: json.loads(form[name].build_widget_attrs({}).get('data-dlux-second-labels', 'null')) for name in form.fields}
        self.assertEqual({name: (mark['model'], mark['field'], mark['mode']) for name, mark in marks.items() if mark}, {
            'first_name': ('auth.user', 'first_name', 'suggest'), 'last_name': ('auth.user', 'last_name', 'hand'),
            'tagline': ('dlux.profile', 'tagline', 'suggest')})
        self.assertEqual(marks['tagline']['texts'], {'ar': {'stored': True, 'text': 'مبكرة دائماً', 'by_person': True, 'fits': True}})

    def test_a_text_is_stored_also_where_only_it_changed(self):
        profile = self.save(**{'tagline--second-ar': 'مبكرة دائماً', 'first_name--second-ar': 'سارة'})
        self.assertEqual((self.text(profile, 'tagline'), self.text(self.sara, 'first_name')), ('مبكرة دائماً', 'سارة'))
        profile = self.save(tagline='Always late', **{'tagline--second-ar': 'متأخرة دائماً'})
        self.assertEqual((profile.tagline, self.text(profile, 'tagline')), ('Always late', 'متأخرة دائماً'))
        logged = [entry.details['tagline'] for entry in ActivityLog.objects.order_by('pk') if 'tagline' in (entry.details or {})]
        # Two changes within seconds are one entry about a person.
        self.assertEqual((logged[-1]['new'], logged[-1]['second']['ar']['new']), ('Always late', 'متأخرة دائماً'))

    def test_a_form_that_comes_back_keeps_it(self):
        form = self.form(tagline='x' * 61, **{'tagline--second-ar': 'مبكرة'})
        self.assertIn('tagline', form.errors)
        mark = json.loads(form['tagline'].build_widget_attrs({})['data-dlux-second-labels'])
        self.assertEqual(mark['texts']['ar']['text'], 'مبكرة')
        form = self.form(**{'tagline--second-en': 'Always early'})
        self.assertIn('tagline', form.errors, 'the language of the original')
        write(self.sara.profile, 'tagline', 'en', 'Early')
        self.assertEqual(self.form(**{'tagline--second-en': 'Always early'}).errors, {}, 'one that is there can be changed')

    def test_the_text_of_a_signature_waits_where_the_form_comes_back_for_another_field(self):
        write(self.sara.profile, 'tagline', 'ar', 'مبكرة دائماً')
        form = self.form(tagline='Never early', phone='0' * 16)
        self.assertEqual(list(form.errors), ['phone'])
        mark = json.loads(form['tagline'].build_widget_attrs({})['data-dlux-second-labels'])
        self.assertEqual(mark['texts']['ar'], {'stored': True, 'text': 'مبكرة دائماً', 'by_person': True, 'fits': False, 'of': 'Always early'})

    def test_a_second_text_keeps_the_rules_of_a_field_of_djangolux(self):
        turned = 'مبكرة\u202e abc\n\x07دائماً'
        profile = self.save(**{'tagline--second-ar': turned, 'first_name--second-ar': 'سا\u202eرة\n'})
        self.assertEqual((self.text(profile, 'tagline'), self.text(self.sara, 'first_name')), ('مبكرة abc دائماً', 'سارة'))
        self.assertEqual(self.form(**{'tagline--second-ar': f' {"ن" * 60}\n\u202e'}).errors, {}, 'cleaned before it is measured')
        for name, longest in (('tagline', 60), ('first_name', 150)):
            form = self.form(**{f'{name}--second-ar': 'ن' * (longest + 1)})
            self.assertEqual(list(form.errors), [name])
            self.assertIn(str(longest), form.errors[name][0])
            self.assertEqual(json.loads(form[name].build_widget_attrs({})['data-dlux-second-labels'])['longest'], longest)
        # Code that sets it gets one line too, as with the original.
        write(profile, 'tagline', 'ar', turned)
        self.assertEqual(self.text(profile, 'tagline'), 'مبكرة abc دائماً')
        hand_over(self.scope, 'name', 'ar', turned)
        self.assertEqual(waiting(self.scope), {('name', 'ar'): 'مبكرة abc دائماً'}, 'the log compares it with what is stored')
        self.scope.save()
        self.assertEqual(self.text(self.scope), 'مبكرة abc دائماً')

    def test_off_and_hidden(self):
        self.turn_on({'auth.user': {'first_name': 'hand'}})
        form = self.form(**{'tagline--second-ar': 'مبكرة'})
        self.assertNotIn('data-dlux-second-labels', str(form['tagline']))
        self.assertNotIn('tagline', form.changed_data)

    def test_automatic_adds_to_a_signature(self):
        self.turn_on({'dlux.profile': {'tagline': 'auto'}})
        self.assertEqual(self.text(self.save(tagline='Active'), 'tagline'), 'نشط')

    def test_everybody_may_ask_for_their_own(self):
        other = User.objects.create_user('sara2', first_name='Sara')
        write(other, 'first_name', 'ar', 'سارة')
        self.request(user=self.sara)
        self.assertEqual(suggestion(self.sara, Profile, 'tagline', 'ar', 'Active'), 'نشط')
        self.assertEqual(suggestion(self.sara, User, 'first_name', 'ar', 'Sara'), '', 'not from people that she may not see')
        self.request()
        self.assertEqual(suggestion(self.admin, User, 'first_name', 'ar', 'Sara'), 'سارة')
        self.assertEqual(suggestion(self.admin, User, 'first_name', 'ar', 'Active'), '', 'no word list knows a person')
        self.assertEqual(suggestion(self.sara, Scope, 'name', 'ar', 'Active'), '')


class SettingTests(PeopleTests, TestCase):
    def test_the_step_lists_them_first_and_as_one_kind(self):
        apps.get_model('dlux', 'ScopeSettings').objects.update_or_create(pk=1, defaults={'is_enabled': True})
        tables, found = with_second_labels([{'key': 'auth.user', 'columns': []}], get_strings('en'), SystemSettings.load().tables_config)
        self.assertEqual(([one['key'] for one in found[:2]], found[0]['label']), (['people', 'dlux.scope'], 'People'))
        self.assertNotIn('auth.user', [one['key'] for one in found], 'not twice')
        self.assertEqual(tables[0]['second_labels'], [])
        fields = {field['name']: field for field in found[0]['fields']}
        self.assertEqual([(field['model'], field['label']) for field in fields.values()],
                         [('auth.user', 'First Name'), ('auth.user', 'Last Name'), ('dlux.profile', 'Signature')])
        self.assertEqual(fields['first_name']['modes'], ['off', 'hand', 'suggest'])
        self.assertNotIn('modes', fields['tagline'])
        self.assertEqual([name for name, field in fields.items() if field.get('title')], [], 'no word list knows them')
        self.assertEqual([field['label'] for field in found[1]['fields']], ['Scope Name'])
        apps.get_model('dlux', 'ScopeSettings').objects.update(is_enabled=False)
        _tables, found = with_second_labels([], get_strings('en'), {})
        self.assertNotIn('dlux.scope', [one['key'] for one in found])

    def test_a_person_who_goes_takes_the_texts_along(self):
        self.name_her()
        with self.captureOnCommitCallbacks(execute=True):
            self.sara.delete()
        self.assertEqual(self.rows(content_type__model='user'), [])

    def test_who_may_fill_in_signatures(self):
        self.turn_on({'dlux.profile': {'tagline': 'auto'}, 'dlux.scope': {'name': 'auto'}})
        Profile.all_objects.filter(user=self.sara).update(tagline='Active')
        self.client.force_login(self.admin)
        answer = self.client.post(reverse('automatic_labels'), {'do': 'fill', 'model': 'dlux.profile', 'field': 'tagline'})
        self.assertEqual(answer.json()['count'], 1)
