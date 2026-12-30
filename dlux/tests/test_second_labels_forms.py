"""Second labels in forms: which inputs take one, what comes back and is stored, and the line of it in the activity log."""
import html
import json
import re
from unittest import mock

from dlux.tests.harness import setup_test_environment

setup_test_environment()

from crispy_forms.helper import FormHelper
from crispy_forms.layout import Field, Layout
from django import forms
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db.models.signals import post_save
from django.http import QueryDict
from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse

from dlux import second_labels
from dlux.forms.second_labels import MARK, takes_second
from dlux.models import ActivityLog, SecondLabel, SystemSettings
from dlux.second_labels import waiting, write
from dlux.templatetags.dlux_translation import format_log_details, render_log_details_panel
from dlux.tests.document_files_app.models import Paper, Press, Ware
from dlux.tests.test_second_labels_shown import NORTH, SOUTH, ShownTests
from dlux.utils.config import clear_system_config_cache

PressForm = forms.modelform_factory(Press, fields=['name', 'rank'])
MARKED = {'mode': 'hand', 'model': 'document_files_app.press', 'field': 'name', 'longest': 1000, 'main': '', 'texts': {},
          'languages': {'en': {'name': 'English', 'said': 'English', 'dir': 'ltr'}, 'ar': {'name': 'العربية', 'said': 'Arabic', 'dir': 'rtl'}}}


def marks(page):
    """``{input name: what its mark says}``."""
    found = {}
    for tag in re.findall(r'<(?:input|textarea)[^>]*>', str(page)):
        if (mark := re.search(rf'{MARK}="([^"]*)"', tag)) and mark[1] != 'off':
            found[re.search(r'\bname="([^"]*)"', tag)[1]] = json.loads(html.unescape(mark[1]))
    return found


class Drawn(forms.Widget):
    template_name = 'django/forms/widgets/textarea.html'


class FormTests(ShownTests):
    def setUp(self):
        super().setUp()
        self.request('en')

    def posted(self, form_class=PressForm, instance=None, **data):
        """``name__ar`` stands for the text that the browser sends as ``name--second-ar``, ``name__ar_of`` for the original it was given for."""
        body = QueryDict(mutable=True)
        for name, value in data.items():
            body[re.sub(r'__(ar|en|fr)(_of)?$', lambda found: f'--second-{found[1]}{"-of" if found[2] else ""}', name)] = value
        return form_class(body, instance=instance)


class DrawnTests(FormTests, TestCase):
    def test_the_input_says_how_it_takes_a_text_and_which_are_there(self):
        kept = {'ar': {'stored': True, 'text': NORTH, 'by_person': True, 'fits': True}}
        self.assertEqual(marks(PressForm(instance=self.press)), {'name': {**MARKED, 'texts': kept}})
        self.assertEqual(marks(PressForm()), {'name': MARKED})
        self.press.name = 'South Press'
        self.assertFalse(marks(PressForm(instance=self.press))['name']['texts']['ar']['fits'])
        write(self.press, 'name', 'ar', '')
        self.assertEqual(marks(PressForm(instance=self.press))['name']['texts']['ar']['text'], '')
        self.turn_on({'document_files_app.press': {'name': {'mode': 'suggest', 'lists': ['general']}}})
        self.request('en')
        self.assertEqual(marks(PressForm())['name']['mode'], 'suggest')

    def test_every_way_of_drawing(self):
        class Swapped(PressForm):
            title = 'x'

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.fields['name'].widget = forms.Textarea()

        class Anew(PressForm):
            name = forms.CharField(max_length=20, widget=forms.TextInput(attrs={'class': 'wide'}))

        class Laid(PressForm):
            helper = FormHelper()
            helper.layout = Layout(Field('name', css_class='x'), 'rank')

        for form_class, source in (
                (PressForm, '{{ form }}'), (PressForm, '{{ form.name }}'), (PressForm, '{% for field in form %}{{ field }}{% endfor %}'),
                (PressForm, '{% load crispy_forms_tags %}{{ form|crispy }}'), (PressForm, '{% load crispy_forms_tags %}{{ form.name|as_crispy_field }}'),
                (Laid, '{% load crispy_forms_tags %}{% crispy form %}'), (Swapped, '{{ form.as_p }}'), (Anew, '{{ form.as_table }}')):
            with self.subTest(form=form_class.__name__, source=source):
                self.assertEqual(list(marks(Template(source).render(Context({'form': form_class(instance=self.press)})))), ['name'])
        # It is added to a drawing, not to the class: the next person has their own.
        self.assertNotIn(MARK, PressForm.base_fields['name'].widget.attrs)

    def refusing(self):
        """``(why, form class)``: inputs that take no text."""
        def with_name(why, **options):
            class Refusing(PressForm):
                name = forms.CharField(required=False, **options)
            return why, Refusing

        def with_class(why, **attrs):
            return why, type('Refusing', (PressForm,), attrs)

        yield with_name('disabled', disabled=True)
        yield with_name('read only', widget=forms.TextInput(attrs={'readonly': True}))
        yield with_name('read only, written empty', widget=forms.TextInput(attrs={'readonly': ''}))
        yield with_name('disabled in the widget', widget=forms.TextInput(attrs={'disabled': True}))
        yield with_name('hidden', widget=forms.HiddenInput())
        yield with_name('a list', widget=forms.Select(choices=[('North Press', 'North')]))
        yield with_name('of another type', widget=forms.TextInput(attrs={'type': 'number'}))
        yield with_name('the input says no', widget=forms.TextInput(attrs={MARK: 'off'}))
        yield with_name('drawn by the project', widget=Drawn())
        yield with_class('the form says no', dlux_second_labels=False)
        yield with_class('the project has its own input', name_ar=forms.CharField(required=False))
        yield with_class('the project has its own input too', name__en=forms.CharField(required=False))
        yield 'the form does not store it', forms.modelform_factory(
            Press, form=type('Extra', (forms.ModelForm,), {'name': forms.CharField(required=False)}), fields=['rank'])
        yield 'the form leaves it out', forms.modelform_factory(
            Press, form=type('Extra', (forms.ModelForm,), {'name': forms.CharField(required=False)}), exclude=['name'])

    def test_what_takes_none_shows_none_and_accepts_none(self):
        for why, form_class in self.refusing():
            with self.subTest(why=why):
                press = Press.objects.create(name='North Press')
                self.assertEqual(marks(form_class(instance=press)), {})
                without = self.posted(form_class, press, name='North Press', rank='1').changed_data
                form = self.posted(form_class, press, name='North Press', rank='1', name__ar='خطأ')
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.changed_data, without)
                form.save()
                self.assertFalse(SecondLabel.objects.filter(object_id=press.pk).exists())

    def test_who_may_not_see_it_and_a_field_that_is_off(self):
        ware = Ware.objects.create(name='Lamp', supplier_note='Zanzibar traders')
        form_class = forms.modelform_factory(Ware, fields=['name', 'supplier_note'])

        def refuse():
            self.assertNotIn('supplier_note', marks(form_class(instance=ware)))
            self.posted(form_class, ware, name='Lamp', supplier_note='Zanzibar traders', supplier_note__ar='خطأ').save()
            self.assertEqual(SecondLabel.objects.filter(field_name='supplier_note').count(), 0)

        self.assertIn('supplier_note', marks(form_class(instance=ware)))
        self.request('en', user=self.seller())
        self.assertIn('name', marks(form_class(instance=ware)))
        refuse()
        for sign_out in (lambda: self.request('en', user=AnonymousUser()), self._sign_out):
            sign_out()
            refuse()
            self.assertEqual(marks(form_class(instance=ware)), {})
        self.turn_on({'document_files_app.ware': {'supplier_note': 'off'}})
        self.request('en')
        refuse()

    def test_a_drawing_that_is_read_only_has_no_mark(self):
        form = PressForm(instance=self.press)
        self.assertEqual(marks(form['name'].as_widget(attrs={'readonly': True})), {})
        self.assertEqual(marks(form['name'].as_hidden()), {})
        self.assertFalse(takes_second(forms.Form(), 'name'))

    def test_the_rows_of_a_formset_are_read_together(self):
        for number in range(6):
            write(Press.objects.create(name=f'Press {number}'), 'name', 'ar', f'مطبعة {number}')
        formset_class = forms.modelformset_factory(Press, fields=['name'], extra=1)
        self.request('en')
        formset = formset_class(queryset=Press.objects.order_by('pk'))
        with self.assertNumQueries(2):
            found = marks(str(formset))
        self.assertEqual([one['texts'].get('ar', {}).get('text') for one in found.values()], [NORTH, *(f'مطبعة {number}' for number in range(6)), None])
        self.assertEqual(marks(formset.empty_form), {'form-__prefix__-name': MARKED})


class SavedTests(FormTests, TestCase):
    def test_a_text_is_stored_with_the_record_however_it_is_saved(self):
        def save(form):
            return form.save()

        def later(form):
            record = form.save(commit=False)
            self.assertEqual(waiting(record), {('name', 'ar'): SOUTH})
            record.save()
            return record

        def without_the_form(form):
            form.is_valid()
            form.instance.save()
            return form.instance

        for way in (save, later, without_the_form):
            for instance in (None, Press.objects.create(name='East Press')):
                with self.subTest(way=way.__name__, new=instance is None):
                    record = way(self.posted(instance=instance, name='South Press', rank='1', name__ar=f' {SOUTH} '))
                    self.assertEqual(self.text(record), SOUTH)
                    self.assertTrue(SecondLabel.objects.get(object_id=record.pk).by_person)

    def test_what_nobody_touched_stays_and_an_emptied_one_stays_empty(self):
        self.posted(instance=self.press, name='North Press', rank='5').save()
        self.assertEqual(self.text(self.press), NORTH)
        self.posted(instance=self.press, name='North Press', rank='5', name__ar='').save()
        self.assertEqual((self.text(self.press), self.rows()), (None, ['']))

    def test_a_text_in_the_language_that_the_original_surely_is_in_is_an_error_and_not_lost(self):
        for name, own, language in (('South Press', 'en', 'English'), (SOUTH, 'ar', 'Arabic')):
            with self.subTest(name=name):
                form = self.posted(name=name, rank='1', **{f'name__{own}': 'Another'})
                self.assertEqual((form.is_valid(), list(form.errors)), (False, ['name']))
                self.assertIn(language, form.errors['name'][0])
                its = marks(form)['name']['texts'][own]
                self.assertEqual((its['text'], its['stored'], waiting(form.instance)), ('Another', False, {}))
                # Emptied, or in a language that the site does not have, there is nothing to lose.
                record = self.posted(name=name, rank='1', **{f'name__{own}': ' '}, name__fr='Presse du Sud').save()
                self.assertFalse(SecondLabel.objects.filter(object_id=record.pk).exists())

    def test_a_name_in_two_scripts_takes_a_text_in_every_language(self):
        printer = 'طابعة HP LaserJet Pro'
        for page in ('ar', 'en'):
            with self.subTest(page=page):
                self.request(page)
                record = self.posted(name=printer, rank='1', name__en='HP LaserJet Pro printer').save()
                self.assertEqual(self.text(record, language='en'), 'HP LaserJet Pro printer')
                self.assertEqual(SecondLabel.objects.get(object_id=record.pk).original_language, 'ar')

    def test_a_third_language_is_taken_on_its_own_page_too(self):
        row = SystemSettings.load()
        row.language_config = {**(row.language_config or {}), 'languages': {'fr': {'name': 'Français'}}}
        row.save()
        clear_system_config_cache()
        write(self.press, 'name', 'fr', 'Presse Nord')
        for page in ('fr', 'en', 'ar'):
            with self.subTest(page=page):
                self.request(page)
                text = f'Presse du Nord ({page})'
                self.posted(instance=self.press, name='North Press', rank='1', name__fr=text).save()
                self.assertEqual(self.text(self.press, language='fr'), text)
                self.assertEqual(SecondLabel.objects.get(object_id=self.press.pk, language='fr').original_language, 'en')

    def test_a_text_that_is_stored_can_be_changed_and_emptied_whatever_its_language(self):
        write(self.press, 'name', 'en', 'The Northern Press')
        for text in ('Northern Press', ''):
            self.posted(instance=self.press, name='North Press', rank='1', name__en=text).save()
            self.assertEqual(self.rows(language='en'), [text])

    def test_a_text_given_for_an_earlier_original_is_kept_and_does_not_show(self):
        for instance in (None, self.press):
            with self.subTest(new=instance is None):
                form = self.posted(instance=instance, name='South Press', rank='no number', name__ar=SOUTH, name__ar_of='Press')
                self.assertEqual(marks(form)['name']['texts']['ar'], {
                    'stored': instance is not None, 'text': SOUTH, 'by_person': True, 'fits': False, 'touched': True, 'of': 'Press'})
                record = self.posted(instance=instance, name='South Press', rank='1', name__ar=SOUTH, name__ar_of='Press').save()
                row = SecondLabel.objects.get(object_id=record.pk)
                self.assertEqual((row.text, row.outdated, self.text(record)), (SOUTH, True, None))
                record.name = 'PRESS'
                record.save()
                self.assertEqual((self.text(record), SecondLabel.objects.get(object_id=record.pk).outdated), (SOUTH, False))
        # The same original in other letters is no earlier one.
        record = self.posted(name='South Press', rank='1', name__ar=SOUTH, name__ar_of='south  press').save()
        self.assertEqual(self.text(record), SOUTH)

    def test_automatic_shows_nothing_at_a_new_record(self):
        self.turn_on({'document_files_app.press': {'name': 'auto'}})
        self.request('en')
        self.assertEqual(marks(PressForm()), {})
        self.assertEqual(marks(PressForm(instance=self.press))['name']['mode'], 'auto')
        form = self.posted(name='South Press', rank='no number', name__ar=SOUTH)
        self.assertEqual(marks(form)['name']['texts']['ar']['text'], SOUTH, 'what came is not lost')

    def test_a_site_with_one_language_has_none(self):
        with mock.patch('dlux.second_labels.site_languages', return_value={'en': {'name': 'English', 'dir': 'ltr'}}):
            self.assertEqual(marks(PressForm(instance=self.press)), {})

    def test_a_text_that_is_too_long_is_an_error_of_the_field(self):
        form = self.posted(name='South Press', rank='1', name__ar='ن' * 1001)
        self.assertFalse(form.is_valid())
        self.assertIn('العربية: ', form.errors['name'][0])
        self.assertIn('1000', form.errors['name'][0])
        self.assertEqual(waiting(form.instance), {})
        self.assertTrue(self.posted(name='South Press', rank='1', name__ar='ن' * 1000).is_valid())

    def test_a_form_that_comes_back_keeps_what_was_given(self):
        for instance in (None, self.press):
            touched = {'stored': instance is not None, 'text': SOUTH, 'by_person': True, 'fits': True, 'touched': True}
            with self.subTest(new=instance is None):
                form = self.posted(instance=instance, name='South Press', rank='no number', name__ar=SOUTH)
                self.assertFalse(form.is_valid())
                self.assertEqual(marks(form)['name']['texts'], {'ar': touched})
                self.assertEqual(waiting(form.instance), {})  # A later save of the record stores nothing unseen.
        form = self.posted(instance=self.press, name='North Press', rank='no number', name__ar='')
        self.assertEqual(marks(form)['name']['texts'], {'ar': {**touched, 'text': ''}})
        form = self.posted(name='South Press', rank='1', name__ar='<' * 1001)
        self.assertEqual(marks(form)['name']['texts']['ar']['text'], '<' * 1001)

    def test_a_stored_text_goes_by_what_stands_in_the_input_and_not_by_what_the_record_kept(self):
        class Taken(PressForm):
            def clean_name(self):
                raise ValidationError('Exists already')

        def its(form):
            mark = marks(form)['name']['texts']['ar']
            return mark['fits'], mark.get('of')

        # Refused itself, the field leaves the record as it was; with another error the record has the new original.
        for form_class, rank in ((Taken, '1'), (PressForm, 'no number')):
            for name, said in (('Quite another', (False, 'North Press')), (' NORTH press', (True, None))):
                with self.subTest(form=form_class.__name__, name=name):
                    form = self.posted(form_class, Press.objects.get(pk=self.press.pk), name=name, rank=rank)
                    self.assertFalse(form.is_valid())
                    self.assertEqual(its(form), said)
        self.assertEqual(its(PressForm(instance=self.press, initial={'name': 'From elsewhere'})), (False, None))
        formset_class = forms.modelformset_factory(Press, form=Taken)
        formset = formset_class({'form-TOTAL_FORMS': '1', 'form-INITIAL_FORMS': '1', 'form-0-id': str(self.press.pk), 'form-0-name': 'Quite another',
                                 'form-0-rank': '1'}, queryset=Press.objects.filter(pk=self.press.pk))
        self.assertFalse(formset.is_valid())
        self.assertFalse(marks(formset)['form-0-name']['texts']['ar']['fits'])

    def test_a_formset_stores_a_row_in_which_only_the_text_changed(self):
        south = Press.objects.create(name='South Press')
        formset_class = forms.modelformset_factory(Press, fields=['name'], extra=1)

        def formset(**more):
            body = QueryDict(mutable=True)
            body.update({
                'form-TOTAL_FORMS': '3', 'form-INITIAL_FORMS': '2', 'form-0-id': str(self.press.pk), 'form-0-name': 'North Press',
                'form-1-id': str(south.pk), 'form-1-name': 'South Press', 'form-2-name': '', **more})
            return formset_class(body, queryset=Press.objects.order_by('pk'))

        same = formset()
        self.assertTrue(same.is_valid(), same.errors)
        self.assertEqual(same.save(), [])
        changed = formset(**{'form-1-name--second-ar': SOUTH, 'form-2-name--second-ar': 'لصف فارغ'})
        self.assertTrue(changed.is_valid(), changed.errors)
        self.assertEqual((changed.save(), changed.forms[1].changed_data), ([south], ['name']))
        self.assertEqual((self.text(south), Press.objects.count()), (SOUTH, 2))
        back = formset(**{'form-0-name': '', 'form-1-name--second-ar': SOUTH})
        self.assertFalse(back.is_valid())
        self.assertTrue(marks(back)['form-1-name']['texts']['ar']['touched'])

    def test_a_form_with_its_own_check_after_ours(self):
        class Strict(PressForm):
            def clean(self):
                raise ValidationError('No')

        form = self.posted(Strict, name='South Press', rank='1', name__ar=SOUTH)
        self.assertEqual((form.is_valid(), waiting(form.instance)), (False, {}))

    def test_the_window_of_a_record_stores_and_shows_it(self):
        self.client.force_login(self.admin)
        address = reverse('modal_manager', kwargs={'app_label': 'document_files_app', 'model_name': 'press', 'pk': self.press.pk})
        self.assertEqual(marks(self.client.get(address).json()['html'])['name']['texts']['ar']['text'], NORTH)
        answer = self.client.post(address, {'name': 'North Press', 'rank': 'x', 'name--second-ar': SOUTH}).json()
        self.assertTrue(marks(answer['html'])['name']['texts']['ar']['touched'])
        self.client.post(address, {'name': 'North Press', 'rank': '3', 'name--second-ar': SOUTH})
        self.assertEqual(self.text(self.press), SOUTH)


class LogTests(FormTests, TestCase):
    def setUp(self):
        super().setUp()
        ActivityLog.objects.all().delete()

    def entry(self, record):
        entry = ActivityLog.objects.get(model_key=record._meta.label_lower)
        return entry, re.sub(r'\s+', ' ', re.sub('<[^>]+>', ' ', render_log_details_panel(entry.details, entry.model_key))).strip()

    def test_a_second_text_alone_is_a_line_of_its_own_under_the_key_of_its_field(self):
        self.posted(instance=self.press, name='North Press', rank='2', name__ar=SOUTH).save()
        entry, window = self.entry(self.press)
        self.assertEqual(entry.details, {
            'name': {'old': 'North Press', 'new': 'North Press', 'only_second': True, 'second': {'ar': {'old': NORTH, 'new': SOUTH}}}})
        self.assertEqual(window, f'name (العربية) Changed Previous Value {NORTH} New Value {SOUTH}')
        self.assertIn('name (العربية): ', format_log_details(entry.details, entry.model_key))

    def test_it_does_not_matter_who_hears_of_the_save_first(self):
        from dlux.signals import log_save

        post_save.disconnect(log_save)  # As a restore does.
        post_save.connect(log_save)
        self.posted(instance=self.press, name='North Press', rank='2', name__ar=SOUTH).save()
        self.assertEqual(self.entry(self.press)[0].details['name']['second'], {'ar': {'old': NORTH, 'new': SOUTH}})

    def test_beside_a_change_of_the_field_itself(self):
        self.posted(instance=self.press, name='South Press', rank='2', name__ar='').save()
        entry, window = self.entry(self.press)
        self.assertEqual(entry.details['name'], {'old': 'North Press', 'new': 'South Press', 'second': {'ar': {'old': NORTH, 'new': ''}}})
        self.assertEqual(window, f'name Changed Previous Value North Press New Value South Press name (العربية) Cleared Previous Value {NORTH}')

    def test_the_same_text_again_and_automatic_ones_are_no_change(self):
        self.posted(instance=self.press, name='North Press', rank='2', name__ar=NORTH).save()
        write(self.press, 'name', 'ar', SOUTH, by_person=False)
        self.press.save()
        self.assertFalse(ActivityLog.objects.filter(model_key='document_files_app.press').exists())
        number = Press.objects.create(name='4471')
        ActivityLog.objects.all().delete()
        second_labels.hand_over(number, 'name', 'ar', 'نص')  # A number has none, so none is stored.
        number.save()
        self.assertFalse(ActivityLog.objects.filter(model_key='document_files_app.press').exists())

    def test_a_save_without_the_field_logs_nothing_of_it(self):
        second_labels.hand_over(self.press, 'name', 'ar', SOUTH)
        self.press.rank = 9
        self.press.save(update_fields=['rank'])
        self.assertEqual(list(self.entry(self.press)[0].details), ['rank'])

    def test_a_model_whose_values_stay_out_of_the_log(self):
        with mock.patch.object(Press, 'dlux_log_values', False, create=True), \
                mock.patch.object(Press, 'dlux_second_labels', {'name': 'hand'}, create=True):
            second_labels.declared_fields.cache_clear()
            self.addCleanup(second_labels.declared_fields.cache_clear)
            self.posted(instance=self.press, name='North Press', rank='2', name__ar=SOUTH).save()
            entry, window = self.entry(self.press)
        self.assertEqual(self.text(self.press), SOUTH)
        self.assertNotIn(SOUTH, json.dumps(entry.details, ensure_ascii=False) + window)
        self.assertEqual(list(entry.details['name']['second']), ['ar'])
        self.assertRegex(window, r'^name \(العربية\) ')

    def test_a_masked_change_of_the_field_beside_its_text_is_told(self):
        paper = Paper.objects.create(title='Lamp')
        ActivityLog.objects.all().delete()
        form_class = forms.modelform_factory(Paper, fields=['title'])
        with mock.patch.object(Paper, 'dlux_log_values', False, create=True), \
                mock.patch.object(Paper, 'dlux_second_labels', {'title': 'hand'}, create=True), \
                mock.patch('dlux.notifications.notify_model_event') as told:
            second_labels.declared_fields.cache_clear()
            self.addCleanup(second_labels.declared_fields.cache_clear)
            self.posted(form_class, paper, title='Light', title__ar='ضوء').save()
            entry, window = self.entry(paper)
            self.assertEqual(told.call_args.kwargs['details'], {'title': {'old': '********', 'new': '********'}})
            told.reset_mock()
            self.posted(form_class, paper, title='Light', title__ar='نور').save()
            told.assert_not_called()
        self.assertRegex(window, r'^title Changed .* title \(العربية\) ')

    def test_a_notice_tells_of_the_field_and_not_of_its_texts(self):
        with mock.patch('dlux.notifications.notify_model_event') as told:
            paper = Paper.objects.create(title='Plan')
            told.reset_mock()
            form_class = forms.modelform_factory(Paper, fields=['title'])
            self.posted(form_class, paper, title='Plan', title__ar='خطة').save()
            told.assert_not_called()
            self.posted(form_class, paper, title='Map', title__ar='خريطة').save()
        self.assertEqual(told.call_args.kwargs['details'], {'title': {'old': 'Plan', 'new': 'Map'}})

    def test_a_fault_while_the_texts_are_looked_up_stops_no_save(self):
        with mock.patch('dlux.second_labels.changes_waiting', side_effect=ValueError('broken')), self.assertLogs('dlux', 'ERROR'):
            self.posted(instance=self.press, name='West Press', rank='2', name__ar=SOUTH).save()
        self.assertEqual((Press.objects.get(pk=self.press.pk).name, self.text(self.press)), ('West Press', SOUTH))
