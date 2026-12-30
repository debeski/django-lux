"""The main language of a field with second labels: how a typed text stands to it, where it is set, what a form does with the places of the
texts, and what is missing."""
import json
from pathlib import Path
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from django import forms
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from dlux import second_labels
from dlux.api.second_label import suggestion
from dlux.automatic_labels import preview
from dlux.models import ActivityLog, SecondLabel, SystemSettings
from dlux.second_labels import (
    clean, counts, digest, fields_on, in_main, known_fields, missing, say, search_q, stored, text_of, told, window_texts, write,
)
from dlux.system.table_columns import normalize_tables_config
from dlux.tests.document_files_app.models import Imprint, LentVolume, Press, Shelf, Ware
from dlux.tests.test_second_labels_forms import FormTests, PressForm, marks
from dlux.translations import get_strings, labels
from dlux.utils.config import clear_system_config_cache, get_system_config
from dlux.utils.download_words import table_changes

PRESS, WARE = 'document_files_app.press', 'document_files_app.ware'
LAMP, ELECTRIC = 'مصباح', 'مصباح كهربائي'
CASES = json.loads(Path(__file__).with_name('second_label_main_cases.json').read_text())
TWO = CASES['two']['languages']


class ToldTests(SimpleTestCase):
    def test_how_a_text_stands_to_the_main_language(self):
        for text, *said in CASES['two']['cases']:
            for main, how in zip(('ar', 'en'), said):
                with self.subTest(text=text, main=main):
                    self.assertEqual(told(text, main, TWO)[0], how)
        for text, main, languages, how, its in CASES['more']:
            with self.subTest(text=text, main=main, languages=languages):
                self.assertEqual(told(text, main, languages), (how, its))

    def test_the_starter_list(self):
        pairs = [pair for group in labels.LABELS.values() for pair in group]
        self.assertEqual([text for text, _arabic in pairs if told(text, 'en', TWO)[0] != 'right'], ['IBAN'])
        self.assertEqual([text for _english, text in pairs if told(text, 'ar', TWO)[0] != 'right'], [])


class MainTests(FormTests):
    """The main language is Arabic, unless a test says another."""

    site = {'mode': 'hand', 'main': 'ar'}
    on = {PRESS: {'name': 'site'}, 'document_files_app.imprint': {'motto': 'site'}, WARE: {'name': {'mode': 'site'}, 'supplier_note': 'site'}}

    def setUp(self):
        super().setUp()
        self.turn_on(self.on)
        SecondLabel.objects.all().delete()
        self.request('en')

    def turn_on(self, entries, **site):
        self.site = {**self.site, **site}
        super().turn_on(entries)

    def with_french(self):
        row = SystemSettings.load()
        row.language_config = {**(row.language_config or {}), 'languages': {'fr': {'name': 'Français'}}}
        row.save()
        clear_system_config_cache()
        self.request('en')

    def press_of(self, name, **texts):
        """A saved press; ``ar=…`` are texts of people for it."""
        press = Press.objects.create(name=name)
        for language, text in texts.items():
            write(press, 'name', language, text)
        return press

    def save(self, press, form_class=PressForm, **data):
        form = self.posted(form_class, press and Press.objects.get(pk=press.pk), rank='1', **data)
        self.assertTrue(form.is_valid(), form.errors)
        return Press.objects.get(pk=form.save().pk)

    def kept(self, record):
        """``{language: (text, does it count)}``"""
        return {language: (text, not outdated) for language, text, outdated in SecondLabel.objects.filter(
            object_id=str(record.pk)).values_list('language', 'text', 'outdated')}

    def shows(self, record, name='name'):
        found = {}
        for language in ('en', 'ar'):
            self.request(language)
            found[language] = say(self.admin, record, name)
        self.request('en')
        return found

    def mark(self, press, form=None):
        return marks(form or PressForm(instance=Press.objects.get(pk=press.pk)))['name']


class SettingTests(MainTests, TestCase):
    def test_what_is_stored(self):
        tables = normalize_tables_config({
            'second_label_site': {'mode': 'suggest', 'main': 'ar', 'lists': ['general'], 'more': 1},
            'second_labels': {'app.model': {
                'name': {'mode': 'site'}, 'title': 'site', 'code': {'mode': 'off', 'main': 'en', 'lists': []},
                'alias': {'mode': 'hand', 'main': 'typed'}, 'note': {'mode': 'hand', 'main': 'no language'}}}})
        self.assertEqual(tables['second_label_site'], {'mode': 'suggest', 'main': 'ar'})
        self.assertEqual(tables['second_labels']['app.model'], {
            'name': {'mode': 'site'}, 'title': {'mode': 'site'}, 'code': {'mode': 'off', 'main': 'en', 'lists': []},
            'alias': {'mode': 'hand', 'main': 'typed'}, 'note': {'mode': 'hand'}})
        for raw in ({'mode': 'off'}, {'mode': 'site'}, 'suggest', None, {'main': 5}):
            self.assertEqual(normalize_tables_config({'second_label_site': raw})['second_label_site'], {}, raw)

    def test_a_field_takes_from_the_site_what_it_does_not_say_itself(self):
        for entry, mode, main in (('site', 'hand', 'ar'), ({'mode': 'site', 'main': 'en'}, 'hand', 'en'), ('auto', 'auto', 'ar'),
                                  ({'mode': 'suggest', 'main': 'typed'}, 'suggest', '')):
            self.turn_on({PRESS: {'name': entry}})
            self.assertEqual(fields_on(Press)['name'], {'mode': mode, 'main': main}, entry)
        self.turn_on({PRESS: {'name': 'site'}}, mode='auto', main='en')
        self.assertEqual(fields_on(Press)['name'], {'mode': 'auto', 'main': 'en'}, 'a change of the site counts for every field at once')

    def test_a_site_that_chose_nothing(self):
        self.site = {}
        super().turn_on(self.on)
        self.request('en')
        self.assertEqual(fields_on(Press)['name'], {'mode': 'suggest', 'main': 'en'})

    def test_in_the_code_of_a_model(self):
        self.addCleanup(second_labels.declared_fields.cache_clear)
        with mock.patch.object(Shelf, 'dlux_second_labels', {'name': {'mode': 'site', 'main': 'en'}}, create=True):
            second_labels.declared_fields.cache_clear()
            self.assertEqual(fields_on(Shelf), {'name': {'mode': 'hand', 'main': 'en'}})
            self.turn_on({'document_files_app.shelf': {'name': 'site'}})
            self.assertEqual(fields_on(Shelf), {'name': {'mode': 'hand', 'main': 'ar'}}, 'the entry of the administrator, as a whole')

    def test_a_language_that_the_site_has_no_more(self):
        self.turn_on(self.on, main='fr')
        self.assertEqual((fields_on(Press)['name']['main'], known_fields(Press)['name']['main']), ('', 'fr'))

    def test_automatic_of_the_site_only_suggests_the_names_of_people(self):
        self.turn_on({'auth.user': {'first_name': 'site'}}, mode='auto')
        self.assertEqual(fields_on(type(self.admin)), {'first_name': {'mode': 'suggest', 'main': 'ar', 'lists': []}})

    def test_in_words(self):
        old = {'second_label_site': {}, 'second_labels': {}}
        new = {'second_label_site': {'mode': 'suggest', 'main': 'ar'}, 'second_labels': {
            WARE: {'name': 'site', 'supplier_note': {'mode': 'hand', 'main': 'typed'}, 'price': {'mode': 'site', 'main': 'en'}}}}
        for language, said in (('en', [
                ('Text in the other languages · wares', 'Off', 'Name: As the site · Price: As the site · English · Supplier note: By hand · As typed'),
                ('Text in the other languages, whole site', '', 'Suggest · Arabic')]), ('ar', None)):
            lines, was, now = table_changes(old, new, get_strings(language))
            self.assertEqual((was, now), ({}, {}))
            if said:
                self.assertEqual(lines, said)
            else:
                self.assertEqual(lines[-1], ('النص باللغات الأخرى، الموقع كله', '', 'اقتراح · العربية'))


class PinnedTests(MainTests, TestCase):
    """Another default language of the site leaves the main language of its fields as it is."""

    def setUp(self):
        super().setUp()
        self.site = {}
        super().turn_on(self.on)

    def chosen(self):
        return SystemSettings.objects.get(pk=1).tables_config.get('second_label_site')

    def new_default(self, language='ar', **values):
        row = SystemSettings.load()
        row.default_language = language
        for name, value in values.items():
            setattr(row, name, value)
        row.save()
        clear_system_config_cache()
        self.request('en')

    def test_every_save_writes_the_earlier_one_down(self):
        self.new_default()
        self.assertEqual((get_system_config()['default_language'], self.chosen(), fields_on(Press)['name']['main']), ('ar', {'main': 'en'}, 'en'))
        self.new_default('en')
        self.assertEqual(self.chosen(), {'main': 'en'})

    def test_a_save_of_this_column_alone(self):
        row = SystemSettings.load()
        row.default_language = 'ar'
        row.save(update_fields=['default_language'])
        self.assertEqual(self.chosen(), {'main': 'en'})

    def test_the_languages_step(self):
        from dlux.forms.settings_steps import settings_step_form

        form = settings_step_form('languages')({'default_language': 'ar', 'languages': '{}', 'translations_override': '{}'}, instance=SystemSettings.load())
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(commit=False).tables_config['second_label_site'], {'main': 'en'}, 'a draft shows it too')

    def test_an_import_and_its_undo(self):
        from dlux.utils.import_export import apply_system_settings_import, export_system_settings_payload

        before = json.loads(json.dumps(export_system_settings_payload(SystemSettings.load())))
        after = {**before, 'settings': {**before['settings'], 'default_language': 'ar'}}
        for payload in (after, before):
            apply_system_settings_import(SystemSettings.load(), payload)
            clear_system_config_cache()
            self.request('en')
            self.assertEqual((self.chosen(), fields_on(Press)['name']['main']), ({'main': 'en'}, 'en'))

    def test_a_field_that_only_the_code_turns_on(self):
        super().turn_on({})
        self.new_default()
        self.assertEqual(self.chosen(), {}, 'nothing is on')
        self.addCleanup(second_labels.declared_fields.cache_clear)
        with mock.patch.object(Shelf, 'dlux_second_labels', {'name': 'suggest'}, create=True):
            second_labels.declared_fields.cache_clear()
            super().turn_on({'document_files_app.shelf': {'name': 'off'}})
            self.new_default('en')
            self.assertEqual(self.chosen(), {})
            super().turn_on({})
            self.new_default('ar')
            self.assertEqual(self.chosen(), {'main': 'en'})

    def test_before_the_setup_nothing_is_written(self):
        SystemSettings.objects.filter(pk=1).update(is_configured=False)
        SystemSettings.clear_cache()
        self.new_default(is_configured=True)
        self.assertEqual((self.chosen(), fields_on(Press)['name']['main']), ({}, 'ar'))

    @override_settings(DLUX_CONFIG={'tables_config': {
        'default_table_density': 'dense', 'columns': {PRESS: {'hidden': ['rank']}}, 'second_labels': {PRESS: {'name': 'hand'}}}})
    def test_the_setting_of_the_project_is_kept_whole(self):
        SystemSettings.objects.filter(pk=1).update(tables_config={}, tables_kept=None)
        SystemSettings.clear_cache()
        clear_system_config_cache()
        second_labels.forget_setting()
        self._sign_out()
        row = SystemSettings.objects.get(pk=1)
        row.default_language = 'ar'
        row.save(update_fields=['default_language'], mirror_from=())
        tables = SystemSettings.objects.get(pk=1).tables_config
        self.assertEqual((tables['second_label_site'], tables['columns'], tables['default_table_density'], tables['second_labels']),
                         ({'main': 'en'}, {PRESS: {'hidden': ['rank']}}, 'dense', {PRESS: {'name': {'mode': 'hand'}}}))

    def test_the_tables_step_writes_it_down_where_a_field_is_on(self):
        from dlux.forms.settings_steps import settings_step_form

        def saved(tables):
            form = settings_step_form('tables')({'tables_config': json.dumps(tables)}, instance=SystemSettings.load())
            self.assertTrue(form.is_valid(), form.errors)
            return form.save(commit=False).tables_config['second_label_site']

        self.assertEqual(saved({'second_labels': {PRESS: {'name': 'site'}}}), {'main': 'en'})
        self.assertEqual(saved({'second_labels': {PRESS: {'name': 'site'}}, 'second_label_site': {'mode': 'auto', 'main': 'ar'}}), {'mode': 'auto', 'main': 'ar'})
        self.assertEqual(saved({'second_labels': {PRESS: {'name': 'off'}}}), {})

    def test_an_earlier_release_that_drops_the_key_does_not_lose_it(self):
        self.new_default()
        row = SystemSettings.objects.get(pk=1)
        SystemSettings.objects.filter(pk=1).update(tables_config={'columns': {}})
        self.assertEqual((row.tables_kept['second_label_site'], self.chosen()), ({'main': 'en'}, {'main': 'en'}))


class ShowingTests(MainTests, TestCase):
    def test_pages_read_right_whichever_way_round_it_was_typed(self):
        for press in (self.press_of('Lamp', ar=LAMP), self.press_of(LAMP, en='Lamp')):
            self.assertEqual(self.shows(press), {'en': 'Lamp', 'ar': LAMP})
            self.assertEqual((in_main(self.admin, press, 'name'), missing(self.admin, press, 'name')), (LAMP, ''))
            self.assertEqual(Template('{% load dlux_translation %}{{ press|main:"name" }}').render(Context({'press': press})), LAMP)
        self.assertEqual((in_main(self.admin, press, 'rank'), in_main(self.admin, self.press_of('Lamp'), 'name')), (press.rank, 'Lamp'))

    def test_a_text_in_the_main_language_sleeps_while_the_original_is_in_it(self):
        press = self.press_of('Lamp', ar='احمد')
        press.name = 'أحمد'
        press.save()
        # Written for the same words in another spelling: it would hide that these were corrected.
        SecondLabel.objects.update(original_digest=digest('أحمد'))
        press.save()
        self.assertEqual(self.kept(press), {'ar': ('احمد', False)})
        for ask in (lambda: clean(), lambda: press.save(), lambda: None):
            ask()
            self.request('ar')
            self.assertEqual((say(self.admin, press, 'name'), text_of(self.admin, press), stored(self.admin, [press])), ('أحمد', 'أحمد', {}))
            self.assertEqual(self.kept(press), {'ar': ('احمد', False)}, 'nothing removes it')
        self.assertEqual(Press.objects.filter(search_q(Press, 'احمد') or models_none()).count(), 0)
        self.assertEqual(window_texts(self.admin, press, get_strings('ar')), {})
        self.assertEqual(counts()[PRESS, 'name'], {'people': 0, 'automatic': 0, 'outdated': 0})
        write(press, 'name', 'ar', 'أحمد')
        self.assertEqual(self.kept(press), {'ar': ('أحمد', False)})
        press.name = 'Lamp'
        press.save()
        write(press, 'name', 'ar', LAMP)
        self.assertEqual(self.kept(press), {'ar': (LAMP, True)})
        self.assertEqual(counts()[PRESS, 'name'], {'people': 1, 'automatic': 0, 'outdated': 0})

    def test_missing_begins_and_ends_by_itself(self):
        press = self.press_of('Lamp')
        rows = SecondLabel.objects.count()
        self.assertEqual(missing(self.admin, press, 'name'), 'ar')
        write(press, 'name', 'ar', LAMP)
        self.assertEqual(missing(self.admin, press, 'name'), '')
        Press.objects.filter(pk=press.pk).update(name='Lantern')
        press.refresh_from_db()
        self.assertEqual(missing(self.admin, press, 'name'), 'ar', 'the text is for another original')
        self.turn_on(self.on, main='en')
        self.request('en')
        self.assertEqual(missing(self.admin, press, 'name'), '')
        self.turn_on(self.on, main='ar')
        self.request('en')
        write(press, 'name', 'ar', 'Lantern')
        self.assertEqual(missing(self.admin, press, 'name'), '', 'the same name in Arabic')
        for name in (LAMP, 'HP', '4471', ''):
            self.assertEqual(missing(self.admin, Press(name=name), 'name'), '', name)
        self.assertEqual(SecondLabel.objects.count(), rows + 1, 'nothing is written by looking')

    def test_a_list_in_the_main_language_asks_once(self):
        def queries(many):
            Press.objects.all().delete()
            for number in range(many):
                self.press_of(f'Lamp {number}', ar=f'{LAMP} {number}')
            presses = list(Press.objects.order_by('pk'))
            for tag in ('{% second_labels presses %}', ''):
                self.request('en')
                template = Template('{% load dlux_translation %}' + tag + '{% for one in presses %}{{ one|main:"name" }},{% endfor %}')
                with CaptureQueriesContext(connection) as asked:
                    said = template.render(Context({'presses': presses}))
                self.assertEqual(said, ''.join(f'{LAMP} {number},' for number in range(many)))
                yield len(asked)

        self.assertEqual((next(queries(2)), next(queries(20))), (1, 1))
        self.assertEqual(list(queries(3))[1], 3, 'without the tag one for each')

    def test_the_window_of_a_record(self):
        def said(press, page='en'):
            self.request(page)
            return window_texts(self.admin, press, get_strings(page)).get('name')

        lines = {'missing': 'Arabic text is missing', 'note': '', 'others': []}
        self.assertEqual(said(self.press_of('Lamp')), lines)
        self.assertEqual(said(self.press_of('Lamp'), 'ar')['missing'], 'النص بالعربية ناقص')
        turned, right = self.press_of('Lamp', ar=LAMP), self.press_of(LAMP, en='Lamp')
        self.assertEqual([(line['language'], line['text']) for line in said(turned)['others']], [('ar', LAMP)])
        self.assertEqual([(line['language'], line['text']) for line in said(turned, 'ar')['others']], [('en', 'Lamp')])
        self.assertEqual([(line['language'], line['text']) for line in said(right)['others']], [('ar', LAMP)])
        self.assertIsNone(said(self.press_of('HP')))
        self.client.force_login(self.admin)
        press = self.press_of('Lantern')
        page = self.client.get(reverse('modal_manager', kwargs={'app_label': 'document_files_app', 'model_name': 'press', 'pk': press.pk}) + '?action=view')
        self.assertIn('Arabic text is missing', page.json()['html'])

    def test_a_hidden_field_says_nothing(self):
        ware = Ware.objects.create(name=LAMP, supplier_note='Cheap one')
        self.assertEqual((missing(self.admin, ware, 'supplier_note'), missing(self.seller(), ware, 'supplier_note')), ('ar', ''))
        self.assertNotIn('supplier_note', window_texts(self.seller(), ware, get_strings('en')))

    def test_the_language_of_the_original(self):
        """On an Arabic page a Latin original counted as English before, whatever the site speaks."""
        self.with_french()
        for text, page, language in (('Lampe', 'fr', 'fr'), ('Lampe', 'ar', 'en'), (LAMP, 'en', 'ar'), ('HP', 'en', 'ar')):
            self.assertEqual(second_labels.original_language(text, page, 'ar'), language, (text, page))

    def test_another_main_language_lets_the_search_look_anew(self):
        press = self.press_of('Lamp', ar=LAMP)
        with mock.patch('dlux.taskrunner.enqueue') as enqueue:
            self.turn_on(self.on)
            enqueue.assert_not_called()
            self.turn_on(self.on, main='en')
        self.assertEqual(enqueue.call_args.args, ('dlux.tasks.clean_second_labels',))
        press.name = LAMP
        press.save()
        write(press, 'name', 'en', 'Lamp')
        self.assertEqual(self.kept(press)['en'], ('Lamp', True))
        # A record that is saved while the field is off keeps what does not fit any more.
        self.turn_on({**self.on, PRESS: {'name': 'off'}})
        press.name = 'Torch'
        press.save()
        with mock.patch('dlux.taskrunner.enqueue') as enqueue:
            self.turn_on({**self.on, PRESS: {'name': 'off'}}, mode='suggest')
            enqueue.assert_not_called()
            self.turn_on(self.on)
        self.assertEqual(enqueue.call_args.args, ('dlux.tasks.clean_second_labels',))
        self.assertEqual(list(Press.objects.filter(search_q(Press, 'Lamp') or models_none())), [press])
        clean()
        self.assertEqual(Press.objects.filter(search_q(Press, 'Lamp') or models_none()).count(), 0)
        press.name = LAMP
        press.save()
        write(press, 'name', 'ar', 'نص')
        self.turn_on(self.on, main='ar')
        self.request('en')
        clean()
        self.assertEqual(self.kept(press)['ar'], ('نص', False))


def models_none():
    from django.db.models import Q

    return Q(pk__in=[])


class FormPlacesTests(MainTests, TestCase):
    def test_what_is_taken_goes_by_how_the_original_stands(self):
        for text, *said in CASES['two']['cases']:
            for main, other, how in zip(('ar', 'en'), ('en', 'ar'), said):
                if not second_labels.language_of(text, 'en'):
                    continue
                self.turn_on(self.on, main=main)
                self.request('en')
                with self.subTest(text=text, main=main):
                    form = self.posted(name=text, rank='1', **{f'name__{main}': 'نص'})
                    self.assertEqual(form.is_valid(), how != 'right', form.errors)
                    self.assertTrue(self.posted(name=text, rank='1', **{f'name__{other}': 'نص'}).is_valid())

    def test_the_mark_names_the_main_language(self):
        mark = self.mark(None, PressForm())
        self.assertEqual((mark['mode'], mark['main'], mark['languages']['ar']['said']), ('hand', 'ar', 'Arabic'))
        self.request('ar')
        self.assertEqual([one['said'] for one in self.mark(None, PressForm())['languages'].values()], ['الإنجليزية', 'العربية'])

    def test_a_language_that_the_texts_have_no_word_for(self):
        row = SystemSettings.load()
        row.language_config = {'languages': {'tr': {'name': 'Türkçe'}}}
        row.save()
        clear_system_config_cache()
        for page, said in (('ar', 'النص بلغة Türkçe ناقص'), ('en', 'Türkçe text is missing')):
            self.request(page)
            strings = get_strings(page)
            self.assertEqual(strings['second_label_missing'].format(language=second_labels.language_in_words('tr', strings)), said)

    def test_automatic_has_a_mark_at_a_new_record_too(self):
        self.turn_on(self.on, mode='auto')
        self.request('en')
        self.assertTrue(self.mark(None, PressForm())['new'])
        self.assertNotIn('new', self.mark(self.press_of('Lamp')))

    def test_a_swap_changes_the_places_and_nothing_else(self):
        self.with_french()
        press = self.press_of('Lamp', ar=LAMP, fr='Lampe')
        SecondLabel.objects.filter(language='fr').update(by_person=False)
        press = self.save(press, name=LAMP, name__en='Lamp')
        self.assertEqual(press.name, LAMP)
        self.assertEqual(self.kept(press), {'ar': (LAMP, False), 'en': ('Lamp', True), 'fr': ('Lampe', True)}, 'the third language stays right')
        self.assertFalse(SecondLabel.objects.get(language='fr').by_person)
        self.assertEqual(self.shows(press), {'en': 'Lamp', 'ar': LAMP})
        # And back.
        press = self.save(press, name='Lamp', name__ar=LAMP)
        self.assertEqual({language: ok for language, (_text, ok) in self.kept(press).items()}, {'ar': True, 'en': False, 'fr': True})
        # Changed before the swap it is no exchange.
        press = self.save(press, name=LAMP, name__en='Table lamp')
        self.assertEqual(self.kept(press)['fr'], ('Lampe', False))

    def test_a_new_original_leaves_no_text_right_that_may_be_in_its_language(self):
        """Typed over, the earlier one sent as a text, and nobody said whether the new one is English or French."""
        self.with_french()
        press = self.press_of(LAMP, en='Lamp', fr='Lampe')
        form = self.posted(instance=Press.objects.get(pk=press.pk), name='Torch', rank='no number', name__ar=LAMP)
        self.assertEqual({language: one['fits'] for language, one in self.mark(None, form)['texts'].items()}, {'ar': True, 'en': False, 'fr': False})
        press = self.save(press, name='Torch', name__ar=LAMP)
        self.assertEqual(self.kept(press), {'ar': (LAMP, True), 'en': ('Lamp', False), 'fr': ('Lampe', False)})
        self.assertEqual(self.shows(press), {'en': 'Torch', 'ar': LAMP})
        # Its own English text on top says which of the two it is.
        press = self.save(self.press_of(LAMP, en='Lamp', fr='Lampe'), name='Lamp', name__ar=LAMP)
        self.assertEqual(self.kept(press), {'ar': (LAMP, True), 'en': ('Lamp', False), 'fr': ('Lampe', True)})

    def test_an_exchange_waits_for_the_save_that_writes_its_field(self):
        self.with_french()
        press = self.press_of('Lamp', ar=LAMP, fr='Lampe')
        form = self.posted(instance=Press.objects.get(pk=press.pk), name=LAMP, rank='1', name__en='Lamp')
        record = form.save(commit=False)
        record.save(update_fields=['rank'])
        self.assertEqual(self.kept(press)['fr'], ('Lampe', True))
        record.save(update_fields=['name'])
        self.assertEqual(self.kept(press), {'ar': (LAMP, False), 'en': ('Lamp', True), 'fr': ('Lampe', True)})

    def test_every_original_is_stored_as_it_came(self):
        for text in ('Lamp', LAMP, 'HP', ' Table  lamp'):
            press = self.save(None, name=text)
            self.assertEqual(press.name, text.strip())
            self.assertEqual(self.save(press, name='Garden gate').name, 'Garden gate')

    def test_the_earlier_original_is_kept_and_one_press_brings_it_back(self):
        press = self.save(self.press_of(LAMP, en='Lamp'), name='Table lamp')
        self.assertEqual(self.kept(press), {'ar': (LAMP, False), 'en': ('Lamp', False)})
        self.assertEqual(self.shows(press), {'en': 'Table lamp', 'ar': 'Table lamp'}, 'until somebody presses')
        self.assertEqual(missing(self.admin, press, 'name'), 'ar')
        self.assertEqual({language: (one['text'], one['fits']) for language, one in self.mark(press)['texts'].items()},
                         {'ar': (LAMP, False), 'en': ('Lamp', False)})
        press = self.save(press, name=LAMP, name__en='Table lamp')
        self.assertEqual(self.shows(press), {'en': 'Table lamp', 'ar': LAMP})
        self.assertEqual(missing(self.admin, press, 'name'), '')

    def test_it_is_not_put_in_the_place_of_a_text_that_somebody_gave(self):
        press = self.save(self.press_of(LAMP), name='Table lamp', name__ar='مصباح طاولة')
        self.assertEqual(self.kept(press), {'ar': ('مصباح طاولة', True)})
        # Nor of one that belongs to the new original.
        press = self.press_of('Lamp', ar=LAMP)
        press = self.save(self.save(press, name=ELECTRIC), name='Lamp')
        self.assertEqual(self.kept(press)['ar'], (LAMP, True))
        # A code is not in another language.
        press = self.press_of('المصرف المركزي')
        self.assertEqual(self.kept(self.save(press, name='CBL')), {})

    def test_a_person_s_text_beside_an_original_that_became_a_code(self):
        press = self.save(self.press_of('Central Bank', ar='المصرف المركزي'), name='CBL')
        clean()
        self.assertEqual(self.kept(press), {'ar': ('المصرف المركزي', False)})
        self.assertFalse(self.mark(press)['texts']['ar']['fits'])

    def test_an_emptied_text_in_the_main_language(self):
        press = self.press_of('Lamp', ar=LAMP)
        self.save(press, name=LAMP, name__ar='')
        self.assertEqual(self.kept(press)['ar'][0], LAMP, 'beside an Arabic original there is none to take out')
        self.save(press, name='Lamp', name__ar='')
        self.assertEqual(self.kept(press)['ar'][0], '')

    def test_the_log_has_the_change_of_the_field_and_not_what_was_kept(self):
        press = self.press_of(LAMP)
        ActivityLog.objects.all().delete()
        self.save(press, name='Table lamp')
        self.assertEqual(ActivityLog.objects.get(model_key=PRESS).details['name'], {'old': LAMP, 'new': 'Table lamp'})
        ActivityLog.objects.all().delete()
        self.save(press, name='Table lamp', name__ar='مصباح طاولة')
        self.assertEqual(ActivityLog.objects.get(model_key=PRESS).details['name']['second'], {'ar': {'old': LAMP, 'new': 'مصباح طاولة'}})
        ActivityLog.objects.all().delete()
        self.save(press, name='Table lamp', name__ar='')
        self.assertEqual(ActivityLog.objects.get(model_key=PRESS).details['name']['second'], {'ar': {'old': 'مصباح طاولة', 'new': ''}})

    def test_a_text_that_the_earlier_original_replaces_is_in_the_log(self):
        press = self.press_of('Lamp', ar=LAMP)
        press = self.save(press, name=ELECTRIC)
        self.assertEqual(self.kept(press), {'ar': (LAMP, False)})
        ActivityLog.objects.all().delete()
        press = self.save(press, name='Torch')
        self.assertEqual(self.kept(press), {'ar': (ELECTRIC, False)}, 'the one that stood on top last')
        self.assertEqual(ActivityLog.objects.get(model_key=PRESS).details['name'],
                         {'old': ELECTRIC, 'new': 'Torch', 'second': {'ar': {'old': LAMP, 'new': ELECTRIC}}})
        # One that DjangoLux added is no loss.
        SecondLabel.objects.update(by_person=False)
        self.save(press, name=LAMP)
        ActivityLog.objects.all().delete()
        self.save(press, name='Torch')
        self.assertEqual(ActivityLog.objects.get(model_key=PRESS).details['name'], {'old': LAMP, 'new': 'Torch'})

    def test_what_a_new_record_began_with_is_no_earlier_original(self):
        """It has a key before it is saved."""
        self.turn_on({'document_files_app.lentvolume': {'name': 'site'}})
        form_class = forms.modelform_factory(LentVolume, fields=['name'])
        for record in (LentVolume(name=LAMP), None):
            form = self.posted(form_class, record, name='Atlas')
            volume = form.save()
            self.assertEqual(self.kept(volume), {})
        self.posted(form_class, LentVolume.objects.get(pk=self.posted(form_class, volume, name=LAMP).save().pk), name='Atlas').save()
        self.assertEqual(self.kept(volume), {'ar': (LAMP, False)}, 'and of a saved one it is')

    def test_the_rules_of_the_project_see_what_stands_on_top(self):
        seen = []

        class Strict(PressForm):
            name = forms.CharField(max_length=10)

            def clean_name(self):
                seen.append(self.cleaned_data['name'])
                if Press.objects.filter(name=self.cleaned_data['name']).exists():
                    raise ValidationError('Exists already')
                return f"{self.cleaned_data['name']} 2"

        press = self.save(None, Strict, name=LAMP, name__en='A lamp with a very long name')
        self.assertEqual((seen, press.name, self.kept(press)), ([LAMP], f'{LAMP} 2', {'en': ('A lamp with a very long name', True)}))

    def test_a_form_that_comes_back(self):
        self.with_french()
        press = self.press_of('Lamp', ar=LAMP, fr='Lampe')
        form = self.posted(instance=Press.objects.get(pk=press.pk), name=LAMP, rank='no number', name__en='Lamp')
        self.assertFalse(form.is_valid())
        mark = self.mark(None, form)
        self.assertEqual({language: one['fits'] for language, one in mark['texts'].items()}, {'en': True, 'fr': True}, 'as after the save')
        self.assertNotIn('was', mark)
        # Typed over in English: what stood there before is offered again.
        press = self.save(press, name=ELECTRIC)
        form = self.posted(instance=Press.objects.get(pk=press.pk), name='Table lamp', rank='no number')
        mark = self.mark(None, form)
        self.assertEqual((mark['was'], 'ar' in mark['texts']), (ELECTRIC, False))
        form = self.posted(instance=Press.objects.get(pk=press.pk), name='Table lamp', rank='no number', name__ar='مصباح طاولة')
        self.assertEqual(self.mark(None, form)['texts']['ar']['text'], 'مصباح طاولة')
        self.assertEqual(self.kept(press)['ar'][0], LAMP, 'a form that was refused stores nothing')

    def test_the_field_of_a_parent_table(self):
        imprint = Imprint.objects.create(name=LAMP, motto='انطلق')
        form_class = forms.modelform_factory(Imprint, fields=['name', 'motto'])
        self.posted(form_class, imprint, name='Table lamp', motto='Move forward').save()
        self.assertCountEqual(SecondLabel.objects.filter(object_id=imprint.pk).values_list('field_name', 'text'), [('name', LAMP), ('motto', 'انطلق')])

    def test_as_typed_works_as_without_a_main_language(self):
        self.turn_on(self.on, main='typed')
        self.request('en')
        press = self.save(self.press_of(LAMP), name='Table lamp')
        self.assertEqual((self.kept(press), missing(self.admin, press, 'name'), self.mark(press)['main']), ({}, '', ''))


class SuggestionTests(MainTests, TestCase):
    on = {WARE: {'name': 'suggest'}}

    def ask(self, text, language='ar', page='en', user=None):
        self.request(page, user=user)
        return suggestion(user or self.admin, Ware, 'name', language, text)

    def ware(self, name, language='', text=''):
        ware = Ware.objects.create(name=name)
        if language:
            write(ware, 'name', language, text)
        return ware

    def test_the_other_way_round(self):
        for _number in range(3):
            self.ware(ELECTRIC, 'en', 'Desk lamp')
        self.ware(LAMP, 'en', 'desk lamp')
        self.assertEqual(self.ask('Desk  lamp'.replace('  ', ' ')), ELECTRIC, 'what most of them say')
        self.assertEqual(self.ask('desk lamp', page='ar'), ELECTRIC)
        self.assertEqual(self.ask(ELECTRIC, 'en'), 'Desk lamp', 'and as before')
        self.ware('Garden gate', 'ar', 'بوابة')
        self.assertEqual((self.ask('Garden gate'), self.ask('بوابة', 'en')), ('بوابة', 'Garden gate'))

    def test_only_from_records_that_the_person_may_see_and_texts_that_count(self):
        ware = self.ware(ELECTRIC, 'en', 'Desk lamp')
        clerk = self.seller()
        clerk.user_permissions.add(*type(clerk.user_permissions.first()).objects.filter(codename='change_ware'))
        clerk = type(clerk).objects.get(pk=clerk.pk)
        self.assertEqual(self.ask('Desk lamp', user=clerk), ELECTRIC)
        with mock.patch('dlux.api.second_label._readable', return_value=Ware.objects.none()):
            self.assertEqual(self.ask('Desk lamp', user=clerk), '')
        ware.name = LAMP
        ware.save()
        self.assertEqual(self.ask('Desk lamp'), '')
        # The original was changed where no save tells of it.
        chair = self.ware(ELECTRIC, 'en', 'Office chair')
        Ware.objects.filter(pk=chair.pk).update(name='كرسي')
        self.assertEqual(self.ask('Office chair'), '')
        # An original that is in the wrong language itself is none.
        self.ware('Table lamp', 'en', 'Desk lamp')
        self.assertEqual(self.ask('Desk lamp'), '')

    def test_the_main_language_is_asked_for_only_where_it_does_not_stand_on_top(self):
        with mock.patch('dlux.api.second_label.sure_answer', return_value='answer') as asked:
            for text, language, sources in (('Lamp', 'ar', ['en']), (LAMP, 'ar', None), ('Lamp', 'en', None), (LAMP, 'en', ['ar']), ('HP', 'ar', ['en']),
                                            ('HP', 'en', ['ar']), ('4471', 'ar', None)):
                asked.reset_mock()
                with self.subTest(text=text, language=language):
                    self.assertEqual(self.ask(text, language), 'answer' if sources else '')
                    self.assertEqual(asked.call_args.args[1] if asked.called else None, sources)

    def test_automatic_answers_from_the_lists_alone_and_only_there(self):
        self.ware(ELECTRIC, 'en', 'Desk lamp')
        self.turn_on({WARE: {'name': 'auto'}})
        self.assertEqual((self.ask('Passport'), self.ask('Desk lamp'), self.ask('جواز السفر', 'en'), self.ask('Label')), ('جواز السفر', '', '', 'العنوان'))
        self.turn_on({WARE: {'name': 'hand'}})
        self.assertEqual(self.ask('Passport'), '')

    def test_as_typed_the_other_way_round_too(self):
        self.turn_on(self.on, main='typed')
        self.ware(ELECTRIC, 'en', 'Desk lamp')
        self.assertEqual(self.ask('Desk lamp'), ELECTRIC)


class AutomaticTests(MainTests, TestCase):
    on = {WARE: {'name': 'auto'}}

    def test_the_source_is_the_main_language_or_what_was_typed(self):
        right, turned, unknown = (Ware.objects.create(name=name) for name in ('جواز السفر', 'Passport', 'Garden gate'))
        self.assertEqual((self.kept(right), self.kept(turned), self.kept(unknown)), ({'en': ('Passport', True)}, {'ar': ('جواز السفر', True)}, {}))
        self.assertEqual([missing(self.admin, ware, 'name') for ware in (right, turned, unknown)], ['', '', 'ar'])
        self.assertEqual(turned.name, 'Passport', 'the column stays as it was typed')

    def test_with_english_and_french_only_what_both_say(self):
        self.with_french()
        ware = Ware.objects.create(name='Passport')
        self.assertEqual(self.kept(ware), {'ar': ('جواز السفر', True)}, 'none in a language that it may be in itself')
        self.assertEqual(list(self.kept(Ware.objects.create(name='جواز السفر'))), ['en'])

    def test_a_text_that_sleeps_is_left_alone(self):
        ware = Ware.objects.create(name='Passport')
        ware.name = 'كلمة لا يعرفها أحد'
        ware.save()
        self.assertEqual(self.kept(ware), {'ar': ('جواز السفر', False)})
        ware.name = 'Garden gate'
        ware.save()
        self.assertEqual(self.kept(ware), {}, 'it is for another original')

    def test_an_original_typed_over_with_a_word_that_the_lists_know(self):
        form_class = forms.modelform_factory(Ware, fields=['name'])

        def typed_over(ware, text):
            self.posted(form_class, Ware.objects.get(pk=ware.pk), name=text).save()
            return self.kept(ware), missing(self.admin, Ware.objects.get(pk=ware.pk), 'name')

        ware = Ware.objects.create(name='كلمة')
        self.assertEqual(typed_over(ware, 'Passport'), ({'ar': ('جواز السفر', True)}, ''), 'the text for the new one is added')
        self.assertEqual(typed_over(Ware.objects.create(name='كلمة'), 'Garden gate'), ({'ar': ('كلمة', False)}, 'ar'), 'nobody knows it: the earlier one is kept')
        # A text of a person takes no other by itself.
        write(ware, 'name', 'ar', 'جواز')
        typed_over(ware, LAMP)
        self.assertEqual(typed_over(ware, 'Invoice'), ({'ar': (LAMP, False)}, 'ar'))

    def test_the_preview_counts_both_ways_round(self):
        names = ['جواز السفر', 'كلمة', 'Passport', 'Invoice', 'Garden gate', 'Garden gate', 'HP']
        Ware.objects.bulk_create(Ware(name=name) for name in names)
        person = Ware.objects.create(name='Red lamp')
        write(person, 'name', 'ar', LAMP)
        found = preview(Ware, 'name')
        self.assertEqual({name: found[name] for name in ('records', 'changed', 'turned', 'filled', 'marked', 'language')},
                         {'records': 8, 'changed': 3, 'turned': 5, 'filled': 2, 'marked': 2, 'language': 'Arabic'})
        self.assertEqual({text: language for text, _often, language in found['texts']}, {'Garden gate': 'en', 'كلمة': 'ar', 'HP': 'ar'})
        self.assertEqual(SecondLabel.objects.count(), 1)


if __name__ == '__main__':
    import unittest

    unittest.main()
