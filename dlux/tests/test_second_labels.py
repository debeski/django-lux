"""Second labels: the table, which fields take part, and what happens to a text when its record changes or goes."""
import json
import re
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest import mock

from dlux.tests.harness import expect_logs, setup_test_environment

setup_test_environment()

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.cache import cache
from django.db import DatabaseError, connection, models, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.state import ProjectState
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.test.utils import CaptureQueriesContext, isolate_apps
from django.urls import reverse

from dlux import second_labels
from dlux.models import Profile, Scope, SecondLabel, SystemSettings, TranslationMixin
from dlux.notifications import FLASH_SESSION_KEY
from dlux.second_labels import clean, digest, fields_on, fits, hand_over, known_fields, read, stored, waiting, why_not, write
from dlux.system.table_columns import KEPT_KEYS, normalize_tables_config, with_kept_tables
from dlux.tests.document_files_app.models import HousePress, Imprint, LentVolume, Paper, Press, Shelf, Volume, Ware
from dlux.templatetags.dlux_translation import _in_words
from dlux.translations import get_strings
from dlux.utils.config import clear_system_config_cache

User = get_user_model()
PRESS, IMPRINT, PAPER, LENT, WARE = (model._meta.label_lower for model in (Press, Imprint, Paper, LentVolume, Ware))
ON = {
    PRESS: {'name': 'hand'}, IMPRINT: {'motto': 'suggest'}, PAPER: {'title': 'hand'}, LENT: {'name': 'auto'},
    WARE: {'name': 'hand', 'supplier_note': 'hand'},
}


class SecondLabelTests:
    """The setting is on for the models of ``ON``; the rest of the file runs with and without a transaction around a test."""

    def setUp(self):
        super().setUp()
        self.turn_on(ON)
        self.addCleanup(second_labels.forget_setting)
        self.addCleanup(clear_system_config_cache)
        self.addCleanup(SystemSettings.clear_cache)  # The row is rolled back, and its copy in the cache is not.
        self.admin = User.objects.create_superuser('root', 'root@example.com', 'pw')

    #: What the fields follow; the main languages have tests of their own (test_second_labels_main.py).
    site = {'main': 'typed'}

    def turn_on(self, entries):
        row = SystemSettings.load()
        row.is_configured = True
        row.tables_config = {**row.tables_config, 'second_labels': entries, 'second_label_site': self.site}
        row.save()
        clear_system_config_cache()

    def texts(self, *records, language='ar', user=None):
        return read(user or self.admin, records, language=language)

    def text(self, record, name='name', language='ar'):
        return self.texts(record, language=language).get((0, name))

    def rows(self, **where):
        return list(SecondLabel.objects.filter(**where).order_by('object_id', 'field_name', 'language')
                    .values_list('text', flat=True))


class DigestTests(SimpleTestCase):
    #: Rule 1 for ever. A changed digest hides every stored text.
    FIXED = {
        'Visa': '1:0d90671fa6e505715de740a378988846',
        ' إدارةٌ  مبنـى أمن  Straße ': '1:4c10a8ab00921ca0286dad67f1c92c7d',
        '': '1:cae66941d9efbd404e4d88758ea67670',
    }

    def test_rule_1_never_changes(self):
        self.assertEqual({text: digest(text) for text in self.FIXED}, self.FIXED)

    def test_case_spaces_marks_and_spellings_are_the_same_original(self):
        for one, other in (('Visa', ' VISA '), ('Head  Office', 'head office'), ('شهادة', 'شهاده'), ('إدارة', 'اداره'),
                           ('مُدِير', 'مدير'), ('مبنى', 'مبني'), ('Cafe\u0301', 'Caf\u00e9')):
            with self.subTest(one=one):
                self.assertTrue(fits(digest(one), other))
        self.assertFalse(fits(digest('Lamp'), 'Lamps'))

    def test_a_text_is_compared_by_the_rule_it_was_written_with(self):
        with mock.patch.dict(second_labels._RULES, {'2': lambda text: 'new'}), mock.patch.object(second_labels, '_RULE', '2'):
            self.assertEqual(digest('Lamp'), '2:new')
            self.assertTrue(fits('1:' + second_labels._rule_1('Lamp'), 'LAMP'))
        self.assertFalse(fits('9:' + second_labels._rule_1('Lamp'), 'Lamp'))

    def test_the_language_of_an_original(self):
        for text, page, language in (('Lamp', 'en', 'en'), ('Lampe', 'fr', 'fr'), ('Lamp', 'ar', 'en'), ('مصباح', 'en', 'ar'),
                                     ('چراغ', 'fa', 'fa'), ('4471', 'en', ''), ('12-05-2026', 'ar', ''), ('', 'en', '')):
            with self.subTest(text=text, page=page):
                self.assertEqual(second_labels.language_of(text, page), language)

    def test_the_language_of_a_text_beside_it_is_not_that_of_the_original(self):
        for text, page, beside, language in (('North Press', 'fr', 'fr', 'en'), ('طابعة HP LaserJet Pro', 'ar', 'en', 'ar'),
                                             ('North Press', 'fr', 'ar', 'fr'), ('4471', 'en', 'en', ''), ('North Press', 'en', 'en', 'en')):
            with self.subTest(text=text, page=page, beside=beside):
                self.assertEqual(second_labels.language_of(text, page, other_than=beside), language)

    def test_when_the_language_of_an_original_is_sure(self):
        two = ('en', 'ar')
        for text, languages, language in (
                ('North Press 2', two, 'en'), ('مطبعة الشمال 2', two, 'ar'), ('Café', two, 'en'), ('', two, ''), ('4471', two, ''),
                ('طابعة HP LaserJet Pro', two, ''), ('Север', two, ''), ('North Press', ('en', 'ar', 'fr'), ''),
                ('مطبعة', ('en', 'ar', 'fr'), 'ar'), ('مطبعة', ('en', 'ar', 'fa'), ''), ('North Press', ('ar', 'fr'), '')):
            with self.subTest(text=text, languages=languages):
                self.assertEqual(second_labels.surely_in(text, languages), language)


class WhichFieldsTests(SimpleTestCase):
    def test_why_not(self):
        with isolate_apps('dlux.tests.document_files_app'):
            class Base(models.Model):
                dlux_second_labels = {'banned': False, 'wished': 'suggest'}

                class Meta:
                    abstract = True
                    app_label = 'document_files_app'

            class Locked(models.CharField):
                pass

            class Everything(TranslationMixin, Base):
                # What the parent bans stays banned.
                dlux_second_labels = {'banned': 'hand'}
                translated_fields = ['label']

                code = models.CharField(max_length=10, primary_key=True)
                name = models.CharField(max_length=50, unique=True)
                longest = models.CharField(max_length=1000)
                too_long = models.CharField(max_length=1001)
                notes = models.TextField()
                choice = models.CharField(max_length=5, choices=[('a', 'A')])
                fixed = models.CharField(max_length=5, editable=False)
                locked = Locked(max_length=5)
                mail = models.EmailField()
                slug = models.SlugField()
                address = models.URLField()
                number = models.IntegerField()
                other = models.ForeignKey('self', on_delete=models.CASCADE)
                access_token = models.CharField(max_length=50)
                sealed = models.CharField(max_length=50)
                banned = models.CharField(max_length=50)
                wished = models.CharField(max_length=50)
                label = models.CharField(max_length=50)
                label_en = models.CharField(max_length=50)
                label_ar = models.CharField(max_length=50)
                label_size = models.CharField(max_length=50)

                class Meta:
                    app_label = 'document_files_app'

            class Private(models.Model):
                dlux_log_values = False
                dlux_second_labels = {'title': 'hand'}

                title = models.CharField(max_length=50)
                diary = models.CharField(max_length=50)

                class Meta:
                    app_label = 'document_files_app'

        with mock.patch.dict('dlux.sealing._SEALED_FIELDS', {('document_files_app.Everything', 'sealed'): ('email', '')}):
            found = {field.name: why_not(Everything, field.name) for field in Everything._meta.fields}
        self.assertEqual(found, {
            'code': 'kind', 'name': None, 'longest': None, 'too_long': 'long', 'notes': 'kind', 'choice': 'kind', 'fixed': 'kind',
            'locked': 'kind', 'mail': 'kind', 'slug': 'kind', 'address': 'kind', 'number': 'kind', 'other': 'kind',
            'access_token': 'secret', 'sealed': 'secret', 'banned': 'project', 'wished': None,
            'label': 'translated', 'label_en': 'translated', 'label_ar': 'translated', 'label_size': None,
        })
        self.assertEqual(why_not(Everything, 'gone'), 'field')
        self.assertEqual(second_labels.declared_fields(Everything), {'banned': False, 'wished': {'mode': 'suggest'}})
        self.assertEqual((why_not(Private, 'title'), why_not(Private, 'diary')), (None, 'private'))

    def test_the_fields_of_djangolux_and_the_names_of_people(self):
        for model, name, reason in (
                (User, 'first_name', None), (User, 'last_name', None), (User, 'username', 'own'), (User, 'email', 'own'), (Permission, 'name', 'own'),
                (Scope, 'name', None), (Scope, 'description', 'own'), (Profile, 'tagline', None), (Profile, 'phone', 'own')):
            with self.subTest(field=f'{model._meta.label}.{name}'):
                self.assertEqual(why_not(model, name), reason)

    def test_every_reason_has_its_text(self):
        source = Path(second_labels.__file__).read_text(encoding='utf-8')
        body = source[source.index('def why_not('):source.index('def _translated_by_project(')]
        reasons = set(re.findall(r"return '(\w+)'", body))
        self.assertGreater(len(reasons), 6)
        for language in ('en', 'ar'):
            self.assertEqual([one for one in reasons if not get_strings(language).get(f'second_label_no_{one}')], [])

    def test_only_a_few_files_name_the_table(self):
        """Who reads it past ``dlux.second_labels`` forgets to ask who may see the field."""
        root = Path(second_labels.__file__).parent
        named = {path.relative_to(root).as_posix() for path in root.rglob('*.py') if 'SecondLabel' in path.read_text(encoding='utf-8')}
        named = {name for name in named if not name.startswith(('tests/', 'migrations/'))}
        # The search index gives keys of rows and no text.
        self.assertEqual(named, {'second_labels.py', 'models/__init__.py', 'models/second_labels.py', 'text_index.py'})


class SettingTests(SecondLabelTests, TestCase):
    def test_a_field_is_a_small_dict_and_a_bare_word_is_understood(self):
        self.assertEqual(normalize_tables_config({'second_labels': {
            'app.model': {'name': 'suggest', 'code': {'mode': 'auto', 'lists': ['general', 'cars', 'cars', 'no way', 3], 'more': 1},
                          'title': {'mode': 'off'}, 'bad name': 'hand', 'one': 'always', 'two': {'lists': ['general']}, 'three': None},
            'app.empty': {'name': 'sometimes'}, 'no model': {'name': 'hand'}, 'app.list': ['name'],
        }})['second_labels'], {'app.model': {
            'name': {'mode': 'suggest'}, 'code': {'mode': 'auto', 'lists': ['general', 'cars']}, 'title': {'mode': 'off'}}})
        for value in (None, [], 'hand', {'second_labels': []}):
            self.assertEqual(normalize_tables_config(value)['second_labels'], {})

    def test_an_earlier_release_that_drops_the_key_does_not_lose_it(self):
        self.assertIn('second_labels', KEPT_KEYS)
        row = SystemSettings.objects.get(pk=1)
        dropped = {name: value for name, value in row.tables_config.items() if name not in KEPT_KEYS}
        SystemSettings.objects.filter(pk=1).update(tables_config=dropped)
        self.assertEqual(SystemSettings.objects.get(pk=1).tables_config['second_labels'][PRESS], {'name': {'mode': 'hand'}})
        self.assertEqual(with_kept_tables({'second_labels': {}}, row.tables_kept)['second_labels'], {})

    def test_the_setting_of_a_parent_table_counts_for_its_children_and_proxies(self):
        self.assertEqual(fields_on(Press), {'name': {'mode': 'hand', 'main': ''}})
        self.assertEqual(fields_on(HousePress), {'name': {'mode': 'hand', 'main': ''}})
        self.assertEqual(fields_on(Imprint), {'name': {'mode': 'hand', 'main': ''}, 'motto': {'mode': 'suggest', 'main': ''}})
        self.turn_on({IMPRINT: {'name': 'hand'}})  # Not the table that has the column.
        self.assertEqual(fields_on(Imprint), {})

    def test_off_is_known_and_not_on(self):
        self.turn_on({PRESS: {'name': 'off'}})
        self.assertEqual((fields_on(Press), known_fields(Press)), ({}, {'name': {'mode': 'off', 'main': 'typed'}}))

    def test_a_field_that_cannot_is_off_whatever_is_stored(self):
        self.turn_on({'document_files_app.volume': {'title': 'hand', 'lending_token': 'hand', 'number': 'hand', 'gone': 'hand'}})
        self.assertEqual(list(fields_on(Volume)), ['title'])

    def test_the_project_may_give_a_start_and_a_ban(self):
        self.turn_on({'document_files_app.shelf': {'code': 'hand'}})
        self.addCleanup(second_labels.declared_fields.cache_clear)
        with mock.patch.object(Shelf, 'dlux_second_labels', {'name': 'suggest', 'code': False}, create=True):
            second_labels.declared_fields.cache_clear()
            self.assertEqual(fields_on(Shelf), {'name': {'mode': 'suggest', 'main': ''}})
            self.turn_on({'document_files_app.shelf': {'name': 'off'}})
            self.assertEqual(fields_on(Shelf), {})

    def test_saving_the_step_turns_nothing_on_that_cannot_be(self):
        tables = normalize_tables_config({'second_labels': {
            PRESS: {'name': 'hand'}, WARE: {'grade': 'hand', 'price': 'off'}, 'document_files_app.volume': {'lending_token': 'hand'},
            'not.here': {'name': 'hand'}}})
        self.assertEqual(second_labels.refuse_new(tables, {})['second_labels'], {
            PRESS: {'name': {'mode': 'hand'}}, WARE: {'price': {'mode': 'off'}}, 'not.here': {'name': {'mode': 'hand'}}})
        self.assertEqual(second_labels.refuse_new(tables, tables), tables)

    def test_without_a_request_the_setting_is_read_once_in_a_while_and_a_save_counts_at_once(self):
        fields_on(Press)
        with CaptureQueriesContext(connection) as queries, mock.patch.object(second_labels, '_read_tables') as read_again:
            for number in range(20):
                Volume(title=f'Volume {number}').save()
        read_again.assert_not_called()
        self.assertEqual(len(queries), 20)
        self.turn_on({})
        self.assertEqual(fields_on(Press), {})

    @override_settings(DLUX_CONFIG={'tables_config': {'second_labels': {PRESS: {'name': 'suggest'}}}})
    def test_before_the_setup_the_project_decides(self):
        SystemSettings.objects.filter(pk=1).update(is_configured=False, tables_config={}, tables_kept=None)
        cache.clear()
        second_labels.forget_setting()
        self.assertEqual(fields_on(Press), {'name': {'mode': 'suggest', 'main': 'en'}})


class StepTests(SecondLabelTests, TestCase):
    """The setting in "Tables and data", in the log, in an export and in the review of an import."""

    def offered(self, language='en', **entries):
        from dlux.discovery.tables import table_column_catalog
        from dlux.utils.second_label_choices import with_second_labels

        tables, groups = with_second_labels(table_column_catalog(), get_strings(language), {'second_labels': entries})
        self.tables = {entry['key']: entry for entry in tables}
        return {group['key']: group for group in groups}

    def form(self, tables):
        from dlux.forms.settings_steps import settings_step_form

        return settings_step_form('tables')({'tables_config': json.dumps(tables)}, instance=SystemSettings.load())

    def test_every_field_that_can_have_one_is_in_the_list(self):
        found = self.offered()
        self.assertEqual(found['document_files_app.volume'], {'key': 'document_files_app.volume', 'label': 'volumes', 'fields': [
            {'model': 'document_files_app.volume', 'name': 'title', 'label': 'Title', 'title': True}]})
        self.assertEqual(self.tables['document_files_app.volume']['second_labels'], ['document_files_app.volume.title'])
        self.assertTrue(self.tables['document_files_app.volume']['columns'])
        self.assertIn(LENT, found, 'no list shows it')
        self.assertEqual(list(found)[0], 'people')
        labels = [group['label'].casefold() for group in found.values()][1:]
        self.assertEqual(labels, sorted(labels))
        # Kept out of the log by the project, so not offered by itself.
        self.assertNotIn('document_files_app.pushaddress', found)
        self.assertIn('document_files_app.pushaddress', self.offered(**{'document_files_app.pushaddress': {'address': 'hand'}}))

    def test_a_field_of_a_parent_table_stands_once_and_says_where_else_it_is(self):
        from dlux.utils.second_label_choices import with_second_labels

        found = self.offered()
        self.assertEqual([field['name'] for field in found[IMPRINT]['fields']], ['motto'])
        self.assertEqual(([field['name'] for field in found[PRESS]['fields']], found[PRESS]['also']), (['name'], ['imprints']))
        self.assertNotIn('also', found[IMPRINT])
        tables, _groups = with_second_labels([{'key': IMPRINT, 'label': 'Imprints', 'columns': [], 'is_system': False}], get_strings('en'))
        self.assertEqual(tables[0]['second_labels'], [f'{PRESS}.name', f'{IMPRINT}.motto'])

    def test_a_stored_field_that_cannot_says_why(self):
        found = self.offered(**{WARE: {'grade': 'hand', 'gone': 'auto', 'price': 'off'}})[WARE]['fields']
        reasons = {field['name']: field.get('no') for field in found}
        self.assertEqual(reasons, {'name': None, 'supplier_note': None, 'grade': 'Only plain text that people type can have a second text.',
                                   'gone': 'The field is no longer in the project.'})

    def test_the_numbers_and_the_start_of_the_project_are_there(self):
        for letter in 'ab':
            write(LentVolume.objects.create(name=letter), 'name', 'ar', 'نص', by_person=letter == 'a')
        field, = self.offered()[LENT]['fields']
        self.assertEqual((field['people'], field['automatic'], field['outdated']), (1, 1, 0))
        self.addCleanup(second_labels.declared_fields.cache_clear)
        for declared, start, title in (('suggest', {'mode': 'suggest'}, True), ({'mode': 'site', 'main': 'en'}, {'mode': 'site', 'main': 'en'}, True),
                                       ('off', {'mode': 'off'}, False)):
            with mock.patch.object(LentVolume, 'dlux_second_labels', {'name': declared}, create=True):
                second_labels.declared_fields.cache_clear()
                field = self.offered()[LENT]['fields'][0]
                self.assertEqual((field['start'], field.get('title', False)), (start, title))

    def test_which_fields_are_ticked_as_names_and_titles(self):
        from dlux.utils.second_label_choices import is_a_title

        for name in ('name', 'title', 'label', 'subject', 'caption', 'press_name', 'customer_name', 'supplier_name', 'job_title', 'file_title', 'profile_name'):
            self.assertTrue(is_a_title(name, ['en', 'ar']), name)
        for name in ('code', 'names', 'name_of_press', 'file_name', 'filename', 'user_name', 'username', 'host_name', 'domain_name', 'model_name', 'field_name', 'table_name',
                     'column_name', 'original_name', 'path_name', 'url_name', 'app_name', 'class_name', 'template_name', 'short_code_name', 'scan_file_name',
                     'first_name', 'last_name', 'middle_name', 'family_name', 'father_name', 'mother_name', 'grandfather_name', 'full_name', 'owner_full_name',
                     'title_ar', 'en_name', 'name_en'):
            self.assertFalse(is_a_title(name, ['en', 'ar']), name)
        self.assertFalse(is_a_title('name', ['en', 'ar'], ['name', 'name_ar']))
        self.assertFalse(is_a_title('name', ['en', 'ar'], ['name', 'ar_name']))
        self.assertTrue(is_a_title('name', ['en', 'ar'], ['name', 'title_ar']), 'the text of another field')
        self.assertTrue(is_a_title('name_en'.removesuffix('_en'), ['fr'], ['name_en']), 'no language of this site')

    def test_opening_the_step_asks_for_no_record(self):
        LentVolume.objects.create(name='Lamp')
        self.client.force_login(self.admin)
        with CaptureQueriesContext(connection) as asked:
            self.client.get(reverse('settings_step', args=['tables']), headers={'X-Requested-With': 'XMLHttpRequest'})
        self.assertEqual([one['sql'] for one in asked if 'FROM "document_files_app_' in one['sql']], [])

    def test_the_step_draws_it_in_both_languages(self):
        for language, title in (('en', 'Text in the other languages'), ('ar', 'النص باللغات الأخرى')):
            self.client.force_login(self.admin)
            session = self.client.session
            session['lang'] = language
            session.save()
            page = self.client.get(reverse('settings_step', args=['tables']), headers={'X-Requested-With': 'XMLHttpRequest'})
            self.assertIn(title, page.json()['html'])

    def test_a_save_stores_it_and_turns_nothing_on_that_cannot_be(self):
        form = self.form({'second_labels': {WARE: {'name': {'mode': 'auto', 'lists': ['cars']}, 'price': 'hand', 'grade': 'suggest'}}})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data['tables_config']['second_labels'], {WARE: {'name': {'mode': 'auto', 'lists': ['cars']}}})

    def test_export_import_and_review(self):
        from dlux.system.settings_diff import build_change_set
        from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

        exported = json.loads(json.dumps(export_system_settings_payload(SystemSettings.load())))
        current = exported['settings']
        self.assertEqual(current['tables_config']['second_labels'][LENT], {'name': {'mode': 'auto'}})
        # A file written by hand may hold the word alone.
        entries = {**current['tables_config']['second_labels'], LENT: {'name': 'off'}}
        exported['settings'] = {**current, 'tables_config': {**current['tables_config'], 'second_labels': entries}}
        change, = build_change_set(current, exported['settings'])['groups'][0]['changes']
        self.assertEqual(change['sortings'], [{
            'label': 'Text in the other languages · lent volumes', 'current': 'Name: Automatic', 'incoming': 'Off'}])
        self.assertIsNone(change['shown'])
        apply_system_settings_import(SystemSettings.load(), exported)
        self.assertEqual(SystemSettings.objects.get(pk=1).tables_config['second_labels'][LENT], {'name': {'mode': 'off'}})

    def test_the_log_says_it_in_words(self):
        from dlux.utils.download_words import table_changes

        old, new = {'second_labels': {}}, {'second_labels': {WARE: {
            'name': {'mode': 'suggest', 'lists': ['general', 'cars']}, 'supplier_note': 'hand', 'grade': 'off', 'gone': 'auto'}}}
        lines, was, now = table_changes(old, new, get_strings('en'))
        self.assertEqual(lines, [('Text in the other languages · wares', 'Off',
                                  'Gone: Automatic · Name: Suggest (General, cars) · Supplier note: By hand')])
        self.assertEqual((was, now), ({}, {}))
        details = {'tables_config': {'old': str(old), 'new': str(new)}}
        self.assertIn('Text in the other languages · wares', _in_words(details, 'dlux.systemsettings', get_strings('en')))


class ReadTests(SecondLabelTests, TestCase):
    def test_a_page_of_records_costs_one_query_for_each_table_that_holds_a_field(self):
        records = [Imprint.objects.create(name=f'Press {number}', motto=f'Motto {number}') for number in range(5)]
        for number, record in enumerate(records):
            write(record, 'name', 'ar', f'مطبعة {number}')
            write(record, 'motto', 'ar', f'شعار {number}')
            write(record, 'motto', 'fr', f'Devise {number}')
        ContentType.objects.get_for_models(Press, Imprint)
        fields_on(Imprint)
        with self.assertNumQueries(2):
            found = self.texts(*records)
        self.assertEqual(found[3, 'name'], 'مطبعة 3')
        self.assertEqual(found[0, 'motto'], 'شعار 0')
        self.assertEqual(len(found), 10)
        with self.assertNumQueries(1):
            self.assertEqual(len(read(self.admin, records, ['motto'], 'fr')), 5)

    def test_with_nothing_on_nothing_is_asked(self):
        self.turn_on({})
        press = Press.objects.create(name='North Press')
        fields_on(Press)
        with self.assertNumQueries(0):
            self.assertEqual(self.texts(press), {})
        self.assertEqual(read(self.admin, []), {})

    def test_the_parent_the_child_and_the_proxy_show_the_same_text(self):
        imprint = Imprint.objects.create(name='North Press')
        write(imprint, 'name', 'ar', 'مطبعة الشمال')
        self.assertEqual(SecondLabel.objects.get().content_type, ContentType.objects.get_for_model(Press))
        for model in (Press, Imprint, HousePress):
            self.assertEqual(self.text(model.objects.get(pk=imprint.pk)), 'مطبعة الشمال')

    def test_a_hidden_field_hides_its_text(self):
        ware = Ware.objects.create(name='Lamp', supplier_note='Late')
        write(ware, 'name', 'ar', 'مصباح')
        write(ware, 'supplier_note', 'ar', 'متأخر')
        clerk = User.objects.create_user('clerk')
        self.assertEqual(self.texts(ware, user=clerk), {(0, 'name'): 'مصباح'})
        self.assertEqual(self.texts(ware, user=AnonymousUser()), {(0, 'name'): 'مصباح'})
        self.assertEqual([key[1] for key in stored(clerk, [ware])], ['name'])
        clerk.user_permissions.add(Permission.objects.get(codename='change_ware'))
        self.assertEqual(self.texts(ware, user=User.objects.get(pk=clerk.pk)), {(0, 'name'): 'مصباح', (0, 'supplier_note'): 'متأخر'})

    def test_off_and_on_again(self):
        press = Press.objects.create(name='North Press')
        write(press, 'name', 'ar', 'مطبعة الشمال')
        self.turn_on({PRESS: {'name': 'off'}})
        self.assertIsNone(self.text(press))
        self.assertEqual(self.rows(), ['مطبعة الشمال'])
        self.turn_on(ON)
        self.assertEqual(self.text(press), 'مطبعة الشمال')

    def test_the_language_of_the_page_and_never_a_third(self):
        press = Press.objects.create(name='North Press')
        write(press, 'name', 'fr', 'Presse du Nord')
        with mock.patch('dlux.translations.get_current_language_code', return_value='ar'):
            self.assertEqual(read(self.admin, [press]), {})
        with mock.patch('dlux.translations.get_current_language_code', return_value='fr'):
            self.assertEqual(read(self.admin, [press]), {(0, 'name'): 'Presse du Nord'})

    def test_a_field_that_was_left_out_of_the_query_is_not_read_record_by_record(self):
        press = Press.objects.create(name='North Press')
        write(press, 'name', 'ar', 'مطبعة الشمال')
        with self.assertNumQueries(2):
            self.assertEqual(self.texts(*Press.objects.defer('name')), {})

    def test_everything_about_a_record(self):
        press = Press.objects.create(name='North Press')
        write(press, 'name', 'ar', 'مطبعة الشمال', by_person=False)
        write(press, 'name', 'fr', 'Presse du Nord')
        press.name = 'South Press'
        self.assertEqual(stored(self.admin, [press]), {
            (0, 'name', 'ar'): {'text': 'مطبعة الشمال', 'by_person': False, 'fits': False, 'original_language': 'en', 'original_digest': digest('North Press')},
            (0, 'name', 'fr'): {'text': 'Presse du Nord', 'by_person': True, 'fits': False, 'original_language': 'en', 'original_digest': digest('North Press')}})

    def test_nobody_reads_the_table_by_itself(self):
        from dlux.api.introspection import _can_view_model
        from dlux.search import _searchable_models
        from dlux.utils.activity_log import is_model_loggable

        self.assertFalse(_can_view_model(self.admin, SecondLabel))
        self.assertNotIn(SecondLabel, _searchable_models(self.admin))
        self.assertFalse(is_model_loggable('dlux.secondlabel'))
        self.assertFalse(Permission.objects.filter(content_type__model='secondlabel').exists())


class WriteTests(SecondLabelTests, TestCase):
    def test_a_person_wins_and_keeps_the_row(self):
        press = Press.objects.create(name='North Press')
        write(press, 'name', 'ar', 'تلقائي', by_person=False)
        write(press, 'name', 'ar', 'تلقائي آخر', by_person=False)
        self.assertEqual(self.text(press), 'تلقائي آخر')
        write(press, 'name', 'ar', '  مطبعة الشمال ')
        write(press, 'name', 'ar', 'تلقائي', by_person=False)
        write(press, 'name', 'ar', '', by_person=False)
        self.assertEqual(self.text(press), 'مطبعة الشمال')
        self.assertEqual(SecondLabel.objects.get().original_language, 'en')
        # Emptied by a person: nothing comes back by itself.
        write(press, 'name', 'ar', '')
        write(press, 'name', 'ar', 'تلقائي', by_person=False)
        self.assertIsNone(self.text(press))
        self.assertEqual(self.rows(), [''])

    def test_an_automatic_text_without_an_answer_goes_and_an_empty_one_makes_no_row(self):
        press = Press.objects.create(name='North Press')
        write(press, 'name', 'ar', 'تلقائي', by_person=False)
        write(press, 'name', 'ar', '', by_person=False)
        write(press, 'name', 'fr', '')
        self.assertEqual(self.rows(), [])

    def test_an_original_without_a_letter_has_no_second_text(self):
        for name in ('4471', '12-05-2026', ''):
            write(Press.objects.create(name=name), 'name', 'ar', 'نص')
        self.assertEqual(self.rows(), [])

    def test_a_text_that_was_handed_over_is_written_with_its_record(self):
        press = Press(name='North Press')
        hand_over(press, 'name', 'ar', 'مطبعة الشمال')
        hand_over(press, 'rank', 'ar', 'لا')  # Not a field that takes part.
        self.assertEqual(self.rows(), [])
        press.save()
        self.assertEqual(self.text(press), 'مطبعة الشمال')
        self.assertEqual((waiting(press), self.rows()), ({}, ['مطبعة الشمال']))

    def test_a_save_without_the_field_leaves_the_text_waiting(self):
        press = Press.objects.create(name='North Press')
        press.name = 'South Press'
        hand_over(press, 'name', 'ar', 'مطبعة الجنوب')
        press.save(update_fields=['rank'])
        self.assertEqual((list(waiting(press)), self.rows()), ([('name', 'ar')], []))
        press.save(update_fields=['name'])
        self.assertEqual(self.text(press), 'مطبعة الجنوب')

    @expect_logs(('dlux', 'ERROR'))
    def test_a_text_that_cannot_be_written_leaves_the_record_saved_and_says_so(self):
        request = RequestFactory().post('/')
        request.session = self.client.session
        press = Press(name='North Press')
        hand_over(press, 'name', 'ar', 'مطبعة الشمال')
        with mock.patch('dlux.second_labels.write', side_effect=DatabaseError('full')), \
                mock.patch('dlux.middleware.get_current_request', return_value=request):
            press.save()
        self.assertTrue(Press.objects.filter(name='North Press').exists())  # And the transaction is whole.
        self.assertIn('could not be stored', request.session[FLASH_SESSION_KEY][0]['message'])


@skipUnlessDBFeature('has_select_for_update')
class TwoPeopleTests(SecondLabelTests, TransactionTestCase):
    def test_the_text_belongs_to_the_original_that_is_stored(self):
        """Two people save one record: whoever is last leaves both the original and its text."""
        press = Press.objects.create(name='North Press')
        writing, stored_by_other = Event(), Event()
        real = second_labels.write

        def slow_for_the_first(*args, **kwargs):
            if not writing.is_set():
                writing.set()
                stored_by_other.wait(1)
            return real(*args, **kwargs)

        def save(name, text, first):
            try:
                client = Client()
                client.force_login(self.admin)
                if not first:
                    writing.wait(30)
                answer = client.post(reverse('modal_manager', args=['document_files_app', 'Press', press.pk]),
                                     {'name': name, 'rank': 0, 'name--second-ar': text, 'name--second-ar-of': name})
                return answer.json()['success']
            finally:
                if not first:
                    stored_by_other.set()
                connection.close()

        with mock.patch.object(second_labels, 'write', slow_for_the_first), ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(save, ('Green', 'Blue'), ('خضراء', 'زرقاء'), (True, False))), [True, True])
        press.refresh_from_db()
        self.assertEqual((press.name, self.text(press)), ('Blue', 'زرقاء'))


class PartingTests(SecondLabelTests, TransactionTestCase):
    """What parts a text from its record, with real commits."""

    def setUp(self):
        super().setUp()
        self.press = Press.objects.create(name='North Press')
        write(self.press, 'name', 'ar', 'مطبعة الشمال')

    def outdated(self):
        return list(SecondLabel.objects.order_by('pk').values_list('outdated', flat=True))

    def test_another_original_hides_the_text_and_the_old_one_brings_it_back(self):
        self.press.name = 'South Press'
        self.press.save()
        self.assertIsNone(self.text(self.press))
        self.assertEqual((self.rows(), self.outdated()), (['مطبعة الشمال'], [True]))
        self.press.name = 'NORTH  press'
        self.press.save()
        self.assertEqual(self.text(self.press), 'مطبعة الشمال')
        self.assertEqual(self.outdated(), [False])

    def test_an_update_by_sql_hides_it_too_and_the_cleaning_marks_it(self):
        Press.objects.filter(pk=self.press.pk).update(name='South Press')
        self.press.refresh_from_db()
        self.assertIsNone(self.text(self.press))
        self.assertEqual(self.outdated(), [False])
        self.assertEqual(clean(), (0, 1))
        self.assertEqual(self.outdated(), [True])
        self.assertEqual(clean(), (0, 0))

    def test_deleting_takes_the_texts_along(self):
        others = [Press.objects.create(name=f'Press {number}') for number in range(4)]
        for other in others:
            write(other, 'name', 'ar', 'مطبعة')
        others[0].delete()
        self.assertEqual(len(self.rows()), 4)
        Press.objects.exclude(pk=self.press.pk).delete()
        self.assertEqual(self.rows(), ['مطبعة الشمال'])

    def test_deleting_with_the_field_off_takes_them_along_too(self):
        self.turn_on({PRESS: {'name': 'off'}})
        self.press.delete()
        self.assertEqual(self.rows(), [])

    def test_many_deleted_records_cost_few_queries(self):
        many = Press.objects.bulk_create([Press(name=f'Press {number}') for number in range(600)])
        kind = ContentType.objects.get_for_model(Press)
        SecondLabel.objects.bulk_create([SecondLabel(
            content_type=kind, object_id=str(one.pk), field_name='name', language='ar', text='مطبعة', original_digest=digest(one.name)) for one in many])
        with CaptureQueriesContext(connection) as queries:
            Press.objects.exclude(pk=self.press.pk).delete()
        self.assertEqual(self.rows(), ['مطبعة الشمال'])
        self.assertLess(len(queries), 40)

    def test_a_delete_that_was_rolled_back_keeps_the_text(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.press.delete()
            raise RuntimeError
        other = Press.objects.create(name='Other Press')
        other.delete()  # The next commit asks for both keys.
        self.assertEqual(self.text(Press.objects.get(name='North Press')), 'مطبعة الشمال')

    def test_a_save_that_was_rolled_back_leaves_no_text(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            press = Press(name='Lost Press')
            hand_over(press, 'name', 'ar', 'مفقود')
            press.save()
            raise RuntimeError
        self.assertEqual(self.rows(), ['مطبعة الشمال'])

    def test_the_trash_keeps_the_text(self):
        paper = Paper.objects.create(title='Contract')
        write(paper, 'title', 'ar', 'عقد')
        paper.delete()
        self.assertFalse(Paper.objects.filter(pk=paper.pk).exists())
        self.assertEqual(clean(), (0, 0))
        self.assertEqual(self.text(Paper.all_objects.get(pk=paper.pk), 'title'), 'عقد')

    def test_a_child_table_and_its_parent(self):
        imprint = Imprint.objects.create(name='Harbour', motto='Slowly')
        write(imprint, 'name', 'ar', 'الميناء')
        write(imprint, 'motto', 'ar', 'ببطء')
        imprint.delete(keep_parents=True)
        self.assertEqual(self.rows(), ['مطبعة الشمال', 'الميناء'])
        self.assertEqual(self.text(Press.objects.get(name='Harbour')), 'الميناء')
        Press.objects.get(name='Harbour').delete()
        self.assertEqual(self.rows(), ['مطبعة الشمال'])

    def test_keys_that_are_no_numbers(self):
        lent = LentVolume.objects.create(name='Maps')
        write(lent, 'name', 'ar', 'خرائط')
        same = LentVolume(code=str(lent.pk).upper(), name='Maps')
        self.assertEqual((self.text(lent), self.text(same)), ('خرائط', 'خرائط'))
        self.assertEqual(clean(), (0, 0))
        lent.delete()
        self.assertEqual(self.rows(), ['مطبعة الشمال'])

    def test_a_record_that_sql_deleted_is_cleaned_away(self):
        kind = ContentType.objects.get_for_model(Press)
        with connection.cursor() as cursor:
            cursor.execute(f'DELETE FROM {Press._meta.db_table}')
        SecondLabel.objects.create(content_type=kind, object_id=str(uuid.uuid4()), field_name='name', language='ar', text='x', original_digest='1:')
        self.assertEqual(clean(), (2, 0))

    def test_the_cleaning_goes_through_all_pages_and_leaves_what_it_does_not_know(self):
        kind = ContentType.objects.get_for_model(Press)
        presses = Press.objects.bulk_create([Press(name=f'Press {number}') for number in range(7)])
        SecondLabel.objects.bulk_create([
            SecondLabel(content_type=kind, object_id=str(one.pk), field_name=name, language='ar', text='x', original_digest=digest(made))
            for one in presses for name, made in (('name', 'Another'), ('renamed', 'x'))])
        unknown = ContentType.objects.create(app_label='removed_app', model='thing')
        SecondLabel.objects.create(content_type=unknown, object_id='1', field_name='name', language='ar', text='x', original_digest='1:')
        with mock.patch.object(second_labels, '_KEYS_AT_ONCE', 3):
            self.assertEqual(clean(), (0, 7))
        self.assertEqual(SecondLabel.objects.count(), 16)
        self.assertEqual(second_labels.lost_fields(), {f'{PRESS}.renamed': 7, 'removed_app.thing.name': 1})

    def test_a_fixture_brings_its_own_texts(self):
        dump = serializers.serialize('json', [self.press, *SecondLabel.objects.all()], use_natural_foreign_keys=True)
        Press.objects.all().delete()
        self.assertEqual(self.rows(), [])
        with mock.patch.object(second_labels, 'fields_on') as asked:
            for one in serializers.deserialize('json', dump):
                one.save()
        asked.assert_not_called()
        self.assertEqual(self.text(Press.objects.get()), 'مطبعة الشمال')

    def test_a_model_of_a_migration_is_left_alone(self):
        old = ProjectState.from_apps(apps).apps.get_model('document_files_app', 'Press')
        with mock.patch.object(second_labels, '_entries', side_effect=AssertionError):
            press = old.objects.create(name='Old')
            press.delete()

    def test_the_transaction_around_a_failing_text_stays_whole(self):
        def broken(*args, **kwargs):
            with connection.cursor() as cursor:
                cursor.execute('SELECT nothing FROM nowhere')

        with self.assertLogs('dlux', 'ERROR'), mock.patch.object(second_labels, 'write', broken), transaction.atomic():
            press = Press(name='Kept')
            hand_over(press, 'name', 'ar', 'نص')
            press.save()
            Press.objects.create(name='After it')
        self.assertEqual(Press.objects.filter(name__in=['Kept', 'After it']).count(), 2)


class BackupTests(SecondLabelTests, TestCase):
    def test_texts_go_with_their_records_and_not_with_a_model_that_is_left_out(self):
        from dlux.backup.config import _system_model_queryset, get_system_backup_models

        for record, name in ((Press.objects.create(name='North Press'), 'name'), (Paper.objects.create(title='Contract'), 'title')):
            write(record, name, 'ar', 'نص')
        exported = get_system_backup_models(include_system_data=False)
        self.assertIn(SecondLabel, exported)
        self.assertEqual(_system_model_queryset(SecondLabel, exported).count(), 2)
        without = [model for model in exported if model is not Paper]
        self.assertEqual(_system_model_queryset(SecondLabel, without).get().field_name, 'name')

    def test_backup_and_restore(self):
        from dlux.backup import run_system_backup, run_system_restore

        SystemBackup, SystemRestore = apps.get_model('dlux', 'SystemBackup'), apps.get_model('dlux', 'SystemRestore')
        row = SystemSettings.load()
        row.backup_config = {**(row.backup_config or {}), 'exclude_models': [PAPER]}
        row.save()
        write(Paper.objects.create(title='Contract'), 'title', 'ar', 'عقد')
        press, lent = Press.objects.create(name='North Press'), LentVolume.objects.create(name='Maps')
        write(press, 'name', 'ar', 'مطبعة الشمال')
        write(lent, 'name', 'ar', 'خرائط')
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            backup = SystemBackup.objects.create(requested_by_username='root')
            run_system_backup(backup.pk)
            backup.refresh_from_db()
            self.assertEqual(backup.status, SystemBackup.STATUS_COMPLETED, backup.error)
            write(press, 'name', 'ar', 'نص آخر')
            write(Press.objects.create(name='Newer'), 'name', 'ar', 'أحدث')
            restore = SystemRestore.objects.create(requested_by_username='root', backup_file_path=backup.file_path)
            run_system_restore(restore.pk)
            restore.refresh_from_db()
            self.assertEqual(restore.status, SystemRestore.STATUS_COMPLETED, restore.error)
        self.assertEqual(self.text(Press.objects.get()), 'مطبعة الشمال')
        self.assertEqual(self.text(LentVolume.objects.get()), 'خرائط')
        self.assertEqual(SecondLabel.objects.count(), 2)
        queued = apps.get_model('dlux', 'DluxTaskRun').objects.values_list('task_name', flat=True)
        self.assertIn('dlux.tasks.clean_second_labels', queued)


class UpkeepTests(SecondLabelTests, TestCase):
    def test_the_worker_cleans_once_a_day(self):
        from dlux.jobs import clean_second_labels
        from dlux.utils.settings import DLUX_BUILTIN_TASK_SCHEDULE

        entry = DLUX_BUILTIN_TASK_SCHEDULE['dlux-clean-second-labels']
        self.assertEqual((entry['task'], entry['schedule'], entry['options']), (clean_second_labels.name, 86400.0, {'priority': -9}))
        SecondLabel.objects.create(content_type=ContentType.objects.get_for_model(Press), object_id='404', field_name='name',
                                   language='ar', text='x', original_digest='1:')
        clean_second_labels.call()
        self.assertEqual(self.rows(), [])

    def test_a_migration_of_a_project_may_save_the_settings_row(self):
        write(Press.objects.create(name='Press'), 'name', 'ar', 'أ')
        old = MigrationExecutor(connection).loader.project_state().apps.get_model('dlux', 'SystemSettings')
        row = old.objects.get()
        # Another main language too: what would make our own row ask for a clean.
        row.tables_config = {**row.tables_config, 'second_label_site': {'main': 'ar'}}
        row.extra_config = {**row.extra_config, 'app': {'notes': {'color': 'blue'}}}
        row.save()
        self.assertEqual(SystemSettings.objects.get().extra_config['app']['notes'], {'color': 'blue'})

    def test_the_numbers_of_the_settings(self):
        presses = [Press.objects.create(name=f'Press {letter}') for letter in 'abcd']
        write(presses[0], 'name', 'ar', 'أ')
        write(presses[1], 'name', 'ar', 'ب', by_person=False)
        write(presses[2], 'name', 'ar', 'ج')
        write(presses[3], 'name', 'ar', 'د')
        write(presses[3], 'name', 'ar', '')
        presses[2].name = 'Another'
        presses[2].save()
        self.assertEqual(second_labels.counts(), {(PRESS, 'name'): {'people': 2, 'automatic': 1, 'outdated': 1}})

    def test_the_doctor_names_texts_of_a_field_that_is_gone(self):
        from dlux import doctor

        there = SimpleNamespace(db_available=True)
        self.assertEqual(doctor._check_second_labels(there).status, doctor.OK)
        SecondLabel.objects.create(content_type=ContentType.objects.get_for_model(Press), object_id='1', field_name='renamed',
                                   language='ar', text='x', original_digest='1:')
        found = doctor._check_second_labels(there)
        self.assertEqual(found.status, doctor.WARNING)
        self.assertIn(f'{PRESS}.renamed (1)', found.detail)

    def test_the_fake_data_the_reset_and_the_reports_leave_the_table_out(self):
        from dlux.admin_actions.data_reset import is_reset_eligible
        from dlux.reports.eligibility import is_report_eligible_model

        self.assertFalse(is_reset_eligible(SecondLabel))
        self.assertFalse(is_report_eligible_model(SecondLabel))
        self.assertIs(SecondLabel.dlux_seed, False)
