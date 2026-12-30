"""What the Tables and data step offers to sort by, and how a sorting is called there, in the log and in an import."""
import json
from datetime import date
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_tables2 as tables
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import path, reverse
from django.utils.functional import lazystr
from django.views import View

from dlux.discovery.tables import table_column_catalog
from dlux.forms.settings_steps import settings_step_form
from dlux.models import ActivityLog, SystemSettings
from dlux.system.settings_diff import build_change_set
from dlux.system.settings_save import save_settings
from dlux.tables import DluxTable
from dlux.templatetags.dlux_translation import render_log_details_panel
from dlux.tests.document_files_app.models import LegacyFileText, Press, Volume, WareLine
from dlux.tests.document_files_app.tables import VolumeTable
from dlux.translations import get_strings
from dlux.translations.strings import DLUX_STRINGS
from dlux.utils.config import clear_system_config_cache
from dlux.utils.download_words import download_choices, table_changes
from dlux.utils.order_words import _choice_ends, _values, kind_words, order_choices, sorting_in_words
from dlux.utils.table_columns import baseline_table_columns

User = get_user_model()
KEY = Volume._meta.label_lower


def volumes(request):
    """A list as a function view draws it: nothing on the route names the table."""
    return HttpResponse(VolumeTable(Volume.objects.all(), request=request).as_html(request))


class OrderWordsTestCase(TestCase):
    def setUp(self):
        for clear in (cache.clear, clear_system_config_cache):
            clear()
            self.addCleanup(clear)
        self.admin = User.objects.create_superuser('admin')

    def request(self, user=None, language='en'):
        request = RequestFactory().get('/')
        request.user, request.session, request.dlux_preview_language = user or self.admin, {}, language
        return request

    def catalog(self, *patterns, user=None, language='en', stored=None):
        request = self.request(user, language)
        with (mock.patch('dlux.discovery.tables.get_resolver') as resolver,
              mock.patch('dlux.utils.sections.discover_section_models', return_value=[]),
              mock.patch('dlux.middleware.get_current_user', return_value=request.user)):
            resolver.return_value.url_patterns = patterns
            return {entry['key']: entry for entry in table_column_catalog(request=request, stored=stored)}

    def offered(self, table_class, user=None, language='en', stored=()):
        with baseline_table_columns(), mock.patch('dlux.middleware.get_current_user', return_value=user or self.admin):
            table = table_class([])
        found = order_choices(table, user or self.admin, get_strings(language), stored)
        return {field['name']: field for field in found['fields']}, found


def view_of(table_class):
    return type('ListPage', (View,), {'table_class': table_class}).as_view()


class CatalogTests(OrderWordsTestCase):
    def test_the_list_of_a_function_view_has_a_card_and_its_saved_sorting_is_used(self):
        self.assertIn(KEY, self.catalog(path('volumes/', volumes, name='volumes')))
        for title, day in (('Volume A', 1), ('Volume C', 9), ('Volume B', 5)):
            Volume.objects.create(title=title, published=date(2026, 1, day))
        page = lambda: volumes(self.request()).content.decode()  # noqa: E731
        self.assertLess(page().index('Volume B'), page().index('Volume C'))
        instance = SystemSettings.load()
        instance.is_configured = True  # Without it the stored settings do not count.
        instance.tables_config = {**instance.tables_config, 'columns': {KEY: {'sorting': ['-published'], 'hidden': ['number']}}}
        instance.save()
        clear_system_config_cache()
        self.assertLess(page().index('Volume C'), page().index('Volume B'))
        self.assertLess(page().index('Volume B'), page().index('Volume A'))
        self.assertNotIn('data-dlux-table-col="number"', page())

    def test_a_model_that_a_route_names_keeps_the_card_of_that_table(self):
        class Short(DluxTable):
            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title',)

        entry = self.catalog(path('volumes/', view_of(Short), name='volumes'))[KEY]
        self.assertEqual([column['name'] for column in entry['columns']], ['title'])
        self.assertEqual(entry['routes'], ['volumes'])

    def test_a_module_that_cannot_be_read_costs_only_its_own_cards(self):
        with (mock.patch('dlux.utils.table_fields.import_module', side_effect=ImportError('broken')),
              self.assertLogs('dlux', 'WARNING') as logged):
            self.assertNotIn(KEY, self.catalog())
        self.assertTrue([line for line in logged.output if 'document_files_app.tables' in line])

    def test_no_record_is_read(self):
        SystemSettings.load()
        self.catalog()
        with CaptureQueriesContext(connection) as queries:
            self.catalog()
        self.assertFalse([query['sql'] for query in queries if 'document_files_app' in query['sql']])

    def test_only_what_is_true_for_every_table_of_a_model(self):
        class Declared(VolumeTable):
            class Meta(VolumeTable.Meta):
                order_by = ('-published', 'number')

        class Fixed(VolumeTable):
            class Meta(VolumeTable.Meta):
                dlux_default_order = False

        first, second = path('a/', view_of(Declared), name='a'), path('b/', view_of(Fixed), name='b')
        self.assertEqual(self.catalog(first)[KEY]['sorting']['project'], ['-published', 'number'])
        self.assertTrue(self.catalog(second)[KEY]['sorting']['fixed'])
        both = self.catalog(first, second)[KEY]['sorting']
        self.assertEqual((both['project'], both['fixed']), ([], False))
        self.assertFalse(self.catalog(second, first)[KEY]['sorting']['fixed'])

    def test_the_step_hands_the_stored_sorting_over(self):
        instance = SystemSettings.load()
        instance.tables_config = {'columns': {KEY: {'sorting': ['press__rank', 'gone']}}}
        with mock.patch('dlux.discovery.tables.table_column_catalog', return_value=[]) as catalog:
            for form in (settings_step_form('tables')(instance=instance, request=self.request()),
                         settings_step_form('tables')({'tables_config': json.dumps(instance.tables_config)}, instance=instance)):
                form.helper.layout
                self.assertEqual(catalog.call_args.kwargs['stored']['columns'][KEY]['sorting'], ['press__rank', 'gone'])


class ChoicesTests(OrderWordsTestCase):
    def test_columns_first_then_the_fields_that_no_column_shows(self):
        fields, found = self.offered(VolumeTable)
        self.assertEqual([name for name, field in fields.items() if field.get('column')],
                         ['title', 'number', 'published', 'press', 'worth'])
        self.assertEqual([name for name, field in fields.items() if not field.get('column')], ['id', 'weight', 'created_at'])
        self.assertEqual([found['project'], found['fixed']], [[], False])
        self.assertEqual({name: field['kind'] for name, field in fields.items()}, {
            'title': 'text', 'number': 'number', 'published': 'date', 'press': 'other', 'worth': 'number',
            'id': 'number', 'weight': 'number', 'created_at': 'date'})
        self.assertEqual([name for name, field in fields.items() if field.get('decides')], ['id', 'created_at'])

    def test_a_field_that_some_may_not_see_says_so_and_one_for_nobody_is_not_offered(self):
        fields, _found = self.offered(VolumeTable)
        self.assertEqual([name for name, field in fields.items() if field.get('some')], ['worth'])
        self.assertNotIn('worth', self.offered(VolumeTable, user=User.objects.create_user('clerk'))[0])
        with mock.patch('dlux.utils.authorization.field_permissions',
                        side_effect=lambda model: {'worth': ()} if model is Volume else {}):
            self.assertNotIn('worth', self.offered(VolumeTable)[0])

    def test_what_the_rules_refuse_is_not_offered(self):
        class Open(VolumeTable):
            class Meta(VolumeTable.Meta):
                fields = ('title', 'lending_token', 'created_by')

        for name in ('lending_token', 'scan', 'details', 'created_by', 'labels'):
            self.assertNotIn(name, self.offered(VolumeTable)[0])
        # A header that anybody can click may be chosen, for as long as it shows.
        self.assertTrue(self.offered(Open)[0]['lending_token']['shown'])
        self.assertNotIn('shown', self.offered(Open)[0]['title'])

    def test_a_linked_record_goes_by_a_name(self):
        class Lines(DluxTable):
            class Meta(DluxTable.Meta):
                model = WareLine
                fields = ('label',)

        class Titles(DluxTable):
            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title',)

        fields, _found = self.offered(Lines)
        self.assertEqual([fields['ware__name']['label'], fields['ware__name']['kind']], ['Ware', 'text'])
        self.assertIn('press__name', self.offered(Titles)[0])  # Its model goes by a rank.
        with mock.patch.object(Press._meta, 'ordering', ['name']):
            from dlux.utils.order_words import _record_name

            self.assertEqual(_record_name.__wrapped__(Press), '')

    def test_a_stored_path_is_named_by_its_steps_and_a_dead_one_is_not_offered(self):
        fields, _found = self.offered(VolumeTable, stored=['-press__rank', 'published__year', 'gone', 'labels__name'])
        self.assertEqual(fields['press__rank'], {'name': 'press__rank', 'label': 'Press · Rank', 'kind': 'number'})
        self.assertEqual(fields['published__year']['kind'], 'other')
        self.assertFalse({'gone', 'labels__name'} & set(fields))

    def test_the_order_of_the_class_is_told_whole_or_not_at_all(self):
        def declared(*keys, **more):
            meta = type('Meta', (VolumeTable.Meta,), {'order_by': keys, **more})
            return self.offered(type('Declared', (VolumeTable,), {'Meta': meta}))[1]

        self.assertEqual(declared('-press__rank', 'title')['project'], ['-press__rank', 'title'])
        self.assertEqual(declared('-published', 'created_by')['project'], [])
        self.assertTrue(declared('-published', dlux_default_order=False)['fixed'])
        self.assertTrue(declared('-published', orderable=False)['fixed'])

    def test_columns_that_turn_or_compute_their_order(self):
        class Own(DluxTable):
            age = tables.Column(order_by='-published', empty_values=())
            total = tables.Column(empty_values=())
            both = tables.Column(order_by=('title', 'number'), empty_values=())
            nothing = tables.Column(empty_values=())

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('age', 'total', 'both', 'nothing')

            def order_total(self, rows, is_descending):
                return rows.order_by('-weight' if is_descending else 'weight'), True

        fields, _found = self.offered(Own)
        self.assertEqual((fields['age']['kind'], fields['age']['turned']), ('date', True))
        self.assertNotIn('published', fields)  # The column stands for it.
        self.assertEqual((fields['total']['kind'], fields['both']['kind']), ('other', 'other'))
        self.assertNotIn('nothing', fields)


class WordsTests(OrderWordsTestCase):
    def test_every_kind_has_words_in_both_languages(self):
        for language in ('en', 'ar'):
            words = kind_words(DLUX_STRINGS[language])
            self.assertEqual(set(words), {'date', 'time', 'duration', 'bool', 'number', 'text', 'other'})
            for kind, pair in words.items():
                self.assertEqual(len(set(pair)), 2, kind)
                self.assertFalse([word for word in pair if word.startswith('table_order')])
        self.assertEqual(kind_words(DLUX_STRINGS['en'])['date'], ['oldest first', 'newest first'])
        self.assertEqual(kind_words({})['text'], ['A to Z', 'Z to A'])  # A language without the texts.

    def test_choices_are_named_by_what_really_comes_first(self):
        # Stored as "a_done" and "b_open", so the last label of the list comes first.
        field = mock.Mock(flatchoices=[('', '---'), ('b_open', 'Open'), ('a_done', 'Done')])
        self.assertEqual(_choice_ends(field, {}), ['Done first', 'Open first'])
        self.assertEqual(_choice_ends(field, {**DLUX_STRINGS['ar'], 'choice_a_done': 'منجز'})[0], 'منجز أولًا')
        self.assertIsNone(_choice_ends(mock.Mock(flatchoices=[('a', 'A'), (1, 'One')]), {}))
        self.assertIsNone(_choice_ends(mock.Mock(flatchoices=[]), {}))

    def test_a_number_kept_as_text(self):
        texts = {'file_name': False}
        for name, digits in texts.items():
            table = type('Texts', (DluxTable,), {'Meta': type('Meta', (DluxTable.Meta,), {'model': LegacyFileText, 'fields': (name,)})})
            self.assertEqual(self.offered(table)[0][name].get('digits', False), digits)
        from dlux.utils.order_words import _is_a_number

        self.assertTrue(_is_a_number('serial_no', 'Serial'))
        self.assertTrue(_is_a_number('reference', 'رقم المعاملة'))
        self.assertFalse(_is_a_number('phone', 'رقم الهاتف'))
        self.assertFalse(_is_a_number('note', 'Note'))

    def test_a_linked_record_has_the_words_of_a_name_only_when_it_goes_by_one(self):
        self.assertEqual(_values.__wrapped__(Volume, 'press')[0], 'other')
        with mock.patch.object(Press._meta, 'ordering', ['-name']):
            self.assertEqual(_values.__wrapped__(Volume, 'press'), ('text', None, True))

    def test_one_line_in_both_languages(self):
        names = ['-published', 'number', 'press__name', 'gone_field']
        self.assertEqual(sorting_in_words(KEY, names, DLUX_STRINGS['en']),
                         'Published, newest first · Number, lowest first · Press · Name, A to Z · Gone field, ascending')
        self.assertEqual(sorting_in_words(KEY, ['-number'], DLUX_STRINGS['ar']), 'الرقم، الأعلى أولًا')
        self.assertEqual(sorting_in_words(KEY, [], DLUX_STRINGS['en']), 'Set by the project')
        self.assertEqual(sorting_in_words('no.such', ['-day'], DLUX_STRINGS['en']), 'Day, descending')
        headers = {'published': {'labels': {'en': 'Printed', 'ar': 'الطباعة'}}, 'number': 'broken'}
        with mock.patch('dlux.utils.order_words.get_current_language_code', return_value='ar'):
            self.assertEqual(sorting_in_words(KEY, ['-published'], DLUX_STRINGS['ar'], headers), 'الطباعة، الأحدث أولًا')


class ColumnThatIsNoFieldTests(OrderWordsTestCase):
    """The settings step, the log and the review of an import call it by one name."""
    def words(self, language, **config):
        tables_config = {'columns': {KEY: {'sorting': ['title', 'state']}}, 'downloads': {KEY: {'columns': ['title', 'state']}},
                         'file_names': {KEY: {'prefix': 'none', 'fields': ['state']}}}
        return [new for _name, _old, new in table_changes({}, tables_config, {**DLUX_STRINGS[language], **config})[0]]

    def test_by_the_key_of_its_model(self):
        for language, state in (('en', 'Lent out'), ('ar', 'مُعار')):
            sorting, columns, file_name = self.words(language, label_volume_state=state)
            self.assertIn(state, sorting.rpartition(' · ')[2])
            self.assertEqual((columns.rpartition(' · ')[2], file_name), (state, state))

    def test_by_what_only_the_code_calls_it(self):
        class PlainTable(DluxTable):
            state = tables.Column(accessor='title')

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title',)

        class StateTable(PlainTable):
            state = tables.Column(accessor='title', verbose_name=lazystr('Lent out'))

            class Meta(PlainTable.Meta):
                pass

        with mock.patch('dlux.utils.table_fields._classes', return_value=[PlainTable, StateTable]):
            self.assertEqual([words.rpartition(' · ')[2] for words in self.words('en')], ['Lent out, ascending', 'Lent out', 'Lent out'])
            # A translation of the name goes before it, as in the list.
            self.assertEqual(self.words('en', **{'label_Lent out': 'Away'})[2], 'Away')
            offered = download_choices(StateTable([]), DLUX_STRINGS['en'])['columns']
            self.assertEqual([one['label'] for one in offered if one['name'] == 'state'], ['Lent out'])
        with mock.patch('dlux.utils.table_fields._classes', return_value=[PlainTable]):
            self.assertEqual(self.words('en')[2], 'State')

    def test_a_field_that_the_list_calls_by_another_name(self):
        class SubjectTable(DluxTable):
            title = tables.Column(verbose_name='subject line')
            press__name = tables.Column(verbose_name='Printed by')

            class Meta(DluxTable.Meta):
                model = Volume
                fields = ('title', 'number')

        # The name that DjangoLux's own column takes from the field says nothing about the one of the other table.
        with mock.patch('dlux.utils.table_fields._classes', return_value=[VolumeTable, SubjectTable]):
            self.assertEqual(self.words('en')[0], 'Subject line, A to Z · State, ascending')
            self.assertEqual(self.words('en')[1], 'Subject line · State')
            self.assertEqual(self.words('ar', **{'label_subject line': 'الموضوع'})[1].partition(' · ')[0], 'الموضوع')
            self.assertEqual(sorting_in_words(KEY, ['press__name', 'number'], DLUX_STRINGS['en']),
                             'Printed by, A to Z · Number, lowest first')
            config = {'file_names': {KEY: {'prefix': 'none', 'fields': ['title']}}}
            # The settings step offers it for a file's name as the field that it is, with or without a column.
            self.assertEqual(table_changes({}, config, DLUX_STRINGS['en'])[0][0][2], 'Title')
            for choices in (order_choices(SubjectTable([]), self.admin, DLUX_STRINGS['en'])['fields'],
                            download_choices(SubjectTable([]), DLUX_STRINGS['en'])['columns']):
                self.assertEqual({one['name']: one['label'] for one in choices}['title'].capitalize(), 'Subject line')


class LogAndImportTests(OrderWordsTestCase):
    def change(self, sorting, **more):
        def bring(row):
            row.tables_config = {**row.tables_config, 'columns': {KEY: {'sorting': sorting, **more}}}
        save_settings(bring)

    def test_the_log_names_the_sorting(self):
        self.change(['number'])
        ActivityLog.objects.all().delete()
        with mock.patch('dlux.signals.get_current_user', return_value=self.admin):
            self.change(['-published', 'number'])
            words = self.panel()
            self.assertIn('Default sorting · volumes', words)
            self.assertIn('Number, lowest first', words)
            self.assertIn('Published, newest first · Number, lowest first', words)
            self.assertNotIn('tables config', words)
            self.assertNotIn('-published', words)
            ActivityLog.objects.all().delete()
            self.change([], hidden=['number'])
            words = self.panel()
            self.assertIn('Set by the project', words)
            self.assertIn('hidden', words)  # What is not about sorting stays as it was logged.
            self.assertNotIn('sorting&#x27;', words)

    def test_two_tables_of_one_name_are_told_apart(self):
        def words(*keys):
            new = {'tables_config': {'columns': {key: {'sorting': ['name']} for key in keys}}}
            groups = build_change_set({'tables_config': {'columns': {}}}, new)['groups']
            sortings = [change['sortings'] for group in groups for change in group['changes']][0]
            with mock.patch('dlux.templatetags.dlux_translation.get_current_user', return_value=self.admin):
                panel = render_log_details_panel({'tables_config': {
                    'old': str({'columns': {}}), 'new': str(new['tables_config'])}}, 'dlux.systemsettings')
            labels = [line['label'].removeprefix('Default sorting · ') for line in sortings]
            for label in labels:
                self.assertIn(label.replace('_', ' '), panel)
            return labels

        with mock.patch('dlux.utils.order_words.resolve_model_label', return_value='volumes'):
            app = apps.get_app_config('document_files_app').verbose_name
            self.assertEqual(words('dlux.scope', KEY), [
                f"volumes ({apps.get_app_config('dlux').verbose_name})", f'volumes ({app})'])
            self.assertEqual(words(KEY, 'document_files_app.ware'), [f'volumes ({KEY})', 'volumes (document_files_app.ware)'])

    def panel(self):
        entry = ActivityLog.objects.get(model_key='dlux.systemsettings')
        with mock.patch('dlux.templatetags.dlux_translation.get_current_user', return_value=self.admin):
            return render_log_details_panel(entry.details, entry.model_key)

    def test_an_entry_that_cannot_be_read_shows_as_it_is(self):
        details = {'tables_config': {'old': "{'columns': {'a.b': {'sorting': [", 'new': 'sorting'}}
        with mock.patch('dlux.templatetags.dlux_translation.get_current_user', return_value=self.admin):
            self.assertIn('tables config', render_log_details_panel(details, 'dlux.systemsettings'))

    def test_the_review_of_an_import_names_it_and_applies_what_the_file_says(self):
        old = {'tables_config': {'zebra_striping': True, 'columns': {KEY: {'sorting': ['number']}}}}
        new = {'tables_config': {'zebra_striping': True, 'columns': {KEY: {'sorting': ['-published', 'gone']}}}}
        change, = [change for group in build_change_set(old, new)['groups'] for change in group['changes']]
        self.assertEqual(change['sortings'], [{
            'label': 'Default sorting · volumes', 'current': 'Number, lowest first', 'incoming': 'Published, newest first · Gone, ascending'}])
        self.assertIsNone(change['shown'])
        self.assertEqual(change['patch'], new['tables_config'])
        new['tables_config']['zebra_striping'] = False
        change, = [change for group in build_change_set(old, new)['groups'] for change in group['changes']]
        self.assertFalse(change['shown']['incoming']['zebra_striping'])
        from django.template.loader import render_to_string

        html = render_to_string('dlux/system/settings_import_review.html', {
            'change_set': build_change_set(old, new), 'DLUX_STRINGS': DLUX_STRINGS['en'], 'apply_url': '/'})
        self.assertIn('Published, newest first', html)
        self.assertNotIn('-published', html)

    def test_an_import_and_its_undo_bring_five_fields_and_say_so_in_the_log(self):
        names = ['-published', 'number', 'title', 'weight', 'press__rank']
        self.change(['number'])
        exported = json.loads(self.client_page('get', 'system_settings_export').content)
        exported['settings']['tables_config']['columns'] = {KEY: {'sorting': names}}
        upload = SimpleUploadedFile('site.json', json.dumps(exported).encode(), content_type='application/json')
        self.client_page('post', 'system_settings_import_preview', {'config_file': upload})
        review = self.client_page('get', 'system_settings_import_review').json()['html']
        # Tables of other test modules may give the title a name of their own.
        self.assertRegex(review, r'Published, newest first · Number, lowest first · [^·<]+, A to Z')
        ActivityLog.objects.all().delete()
        self.client_page('post', 'system_settings_import_apply', {'apply': ['tables_config']})
        self.assertEqual(SystemSettings.objects.get().tables_config['columns'][KEY]['sorting'], names)
        self.assertIn('Published, newest first', self.panel())
        ActivityLog.objects.all().delete()
        self.client_page('post', 'system_settings_import_revert')
        self.assertEqual(SystemSettings.objects.get().tables_config['columns'][KEY]['sorting'], ['number'])
        self.assertIn('Published, newest first', self.panel())

    def client_page(self, method, name, data=None):
        SystemSettings.objects.update(is_configured=True)
        cache.clear()
        clear_system_config_cache()
        self.client.force_login(self.admin)
        response = getattr(self.client, method)(reverse(name), data or {})
        self.assertEqual(response.status_code, 200, response.content[:300])
        return response
