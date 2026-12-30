"""A filter of a list says its name inside its field, also when it has a value (dlux/utils/filter_fields.py)."""
import re

from dlux.tests.harness import setup_test_environment

setup_test_environment()

import django_filters
from crispy_forms.utils import render_crispy_form
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.forms.widgets import Input
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from dlux.ribbon import build_ribbon
from dlux.translations import get_strings
from dlux.utils import set_field_attrs, setup_filter_helper


class Everything(django_filters.FilterSet):
    keyword = django_filters.CharFilter(label='')
    state = django_filters.ChoiceFilter(choices=[('open', 'Open'), ('shut', 'Shut')], label='State')
    group = django_filters.ModelChoiceFilter(queryset=Group.objects.order_by('name'), label='Team')
    paid = django_filters.BooleanFilter(label='Paid')
    city = django_filters.CharFilter(label='City')
    sent__gte = django_filters.DateFilter(field_name='date_joined', lookup_expr='gte', label='Sent')
    sent__lte = django_filters.DateFilter(field_name='date_joined', lookup_expr='lte', label='Sent')
    price = django_filters.RangeFilter(label='Price')
    between = django_filters.DateFromToRangeFilter(label='Between')
    shop = django_filters.ChoiceFilter(choices=[('all', 'All'), ('north', 'North')], label='Shop', empty_label=None)
    ways = django_filters.MultipleChoiceFilter(choices=[('sea', 'By sea'), ('air', 'By air')], label='Ways')
    marks = django_filters.MultipleChoiceFilter(choices=[('new', 'New')], label='Marks', widget=forms.CheckboxSelectMultiple)
    mine = django_filters.BooleanFilter(label='Only mine', widget=forms.CheckboxInput)

    class Meta:
        model = get_user_model()
        fields = []


class FilterNameTests(TestCase):
    def drawn(self, bar, address='', cls=Everything, **options):
        """Every filter's own part of the bar, by its name."""
        request = RequestFactory().get(f'/list/?{address}')
        filterset = cls(request.GET, queryset=get_user_model().objects.all(), request=request)
        if bar == 'plain':
            setup_filter_helper(filterset, request, **options)
            html = render_crispy_form(filterset.form)
        else:
            html = render_to_string('dlux/ribbon/ribbon.html', {'ribbon': build_ribbon(filterset, request=request), 'request': request})
        parts = re.split(r'<div id="div_id_(\w+)"', html)
        self.filterset, self.html = filterset, html
        return {name: re.sub(r'\s+', ' ', part.split('dlux-filter-controls')[0]) for name, part in zip(parts[1::2], parts[2::2])}

    def each_bar(self, *args, **options):
        for bar in ('plain', 'ribbon'):
            yield self.drawn(bar, *args, **options)

    def labels(self, part):
        return re.findall(r'<label class="dlux-filter-name" for="(\w+)" aria-hidden="true"><span>([^<]*)</span></label>', part)

    def options(self, part):
        return re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', part)

    def test_the_name_stands_in_the_field_and_is_read_out_once(self):
        for address in ('', 'state=open&city=Oslo&paid=true&sent__gte=2026-01-01'):
            for parts in self.each_bar(address):
                for field, name in (('state', 'State'), ('group', 'Team'), ('paid', 'Paid'), ('city', 'City'), ('sent__gte', 'Sent (From)'),
                                    ('sent__lte', 'Sent (To)')):
                    self.assertEqual(self.labels(parts[field]), [(f'id_{field}', name)], field)
                    self.assertEqual(parts[field].count(f'aria-label="{name}"'), 1, field)
                    self.assertNotIn(f'placeholder="{name}"', parts[field])
                self.assertIn('placeholder=" "', parts['city'])

    def test_nothing_chosen_reads_all_in_the_language_of_the_page(self):
        for parts in self.each_bar():
            for field in ('state', 'group', 'paid'):
                self.assertEqual(self.options(parts[field])[0], ('', ' selected', 'All'), field)
            self.assertNotIn('Unknown', self.html)
        self.assertNotEqual(get_strings('ar')['filter_all'], get_strings('en')['filter_all'])
        self.assertEqual({get_strings('ar')[key] for key in ('filter_least', 'filter_most')}, {'الأدنى', 'الأعلى'})

    def test_a_yes_or_no_shows_and_sends_what_was_chosen(self):
        for sent, chosen, value in (('true', 'true', True), ('false', 'false', False), ('', '', None), ('unknown', '', None)):
            for parts in self.each_bar(f'paid={sent}'):
                self.assertEqual([key for key, selected, _text in self.options(parts['paid']) if selected], [chosen])
                self.assertIs(self.filterset.form.cleaned_data['paid'], value)

    def test_an_all_of_the_project_stays_a_choice_of_its_own(self):
        for parts in self.each_bar():
            self.assertEqual(self.options(parts['shop']), [('', ' selected', 'Shop'), ('all', '', 'All'), ('north', '', 'North')])
        for parts in self.each_bar('shop=all'):
            self.assertEqual([key for key, selected, _text in self.options(parts['shop']) if selected], ['all'])

    def test_the_two_boxes_of_a_range_say_which_end_they_are(self):
        for parts in self.each_bar('price_min=10&price_max=90'):
            self.assertEqual(self.labels(parts['price']), [('id_price_0', 'Price (Least)'), ('id_price_1', 'Price (Most)')])
            self.assertEqual(self.labels(parts['between']), [('id_between_0', 'Between (From)'), ('id_between_1', 'Between (To)')])
            self.assertEqual(re.findall(r'name="(price_\w+)" value="(\d+)"', parts['price']), [('price_min', '10'), ('price_max', '90')])
            self.assertEqual(re.findall(r'aria-label="([^"]+)"', parts['price']), ['Price (Least)', 'Price (Most)'])

    def test_choices_to_tick_carry_their_name_in_the_frame(self):
        for parts in self.each_bar('ways=air&marks=new&mine=on'):
            self.assertRegex(parts['ways'], r'<div class="form-control dlux-filter-frame"> <label [^>]*><span>Ways</span></label> <select')
            self.assertEqual([key for key, selected, _text in self.options(parts['ways']) if selected], ['air'])
            self.assertRegex(parts['marks'], r'<fieldset class="form-control dlux-filter-frame"> <legend [^>]*><span>Marks</span></legend>')
            self.assertRegex(parts['marks'], r'value="new"[^>]* checked')
            self.assertRegex(parts['mine'], r'<label class="form-control dlux-filter-check"><input type="checkbox"[^>]* checked[^>]*>'
                                            r'<span class="form-check-label">Only mine</span></label>')

    def test_the_search_keeps_its_placeholder_and_no_label(self):
        for parts in self.each_bar():
            self.assertNotIn('<label', parts['keyword'])
            hint = re.search(r'placeholder="([^"]+)"', parts['keyword'])[1]
            self.assertTrue(hint.strip())
            self.assertEqual(parts['keyword'].count(f'aria-label="{hint}"'), 1)

    def of(self, **filters):
        meta = type('Meta', (), {'model': get_user_model(), 'fields': []})
        return type('Some', (django_filters.FilterSet,), {**filters, 'Meta': meta})

    def test_any_kind_of_search_box_has_no_label(self):
        class Search(Input):  # Django's own is no TextInput either, and older versions have none.
            input_type = 'search'

        cls = self.of(keyword=django_filters.CharFilter(label='', widget=Search))
        for parts in self.each_bar('keyword=x', cls=cls):
            self.assertNotIn('<label', parts['keyword'])
            self.assertRegex(parts['keyword'], r'placeholder="[^" ][^"]*"')

    def test_no_choice_among_radio_buttons_reads_all(self):
        sizes = [('s', 'Small'), ('l', 'Large')]
        cls = self.of(size=django_filters.ChoiceFilter(choices=sizes, label='Size', widget=forms.RadioSelect),
                      cut=django_filters.ChoiceFilter(choices=sizes, label='Cut', widget=forms.RadioSelect, empty_label='Any cut'),
                      shop=django_filters.ChoiceFilter(choices=[('all', 'All')], label='Shop', widget=forms.RadioSelect))
        for parts in self.each_bar(cls=cls):
            said = {name: re.findall(r'class="form-check-label"> ([^<]*?) </label>', part) for name, part in parts.items()}
            self.assertEqual(said, {'size': ['All', 'Small', 'Large'], 'cut': ['Any cut', 'Small', 'Large'], 'shop': ['---------', 'All']})
            self.assertRegex(parts['size'], r'value=""[^>]* checked')

    def test_a_yes_or_no_of_the_project_sends_nothing_when_nothing_is_chosen(self):
        class Sure(forms.NullBooleanSelect):
            pass

        cls = self.of(sure=django_filters.BooleanFilter(label='Sure', widget=Sure(attrs={'data-own': '1'})))
        for sent, chosen in (('', ''), ('unknown', ''), ('true', 'true'), ('false', 'false')):
            for parts in self.each_bar(f'sure={sent}', cls=cls):
                self.assertEqual([key for key, _selected, _text in self.options(parts['sure'])], ['', 'true', 'false'])
                self.assertEqual([key for key, selected, _text in self.options(parts['sure']) if selected], [chosen])
                self.assertIn('data-own="1"', parts['sure'])

    def test_a_widget_of_several_controls_stands_in_a_frame_with_its_name(self):
        cls = self.of(born=django_filters.DateFilter(field_name='date_joined', label='Born', widget=forms.SelectDateWidget))
        for parts in self.each_bar('born_month=2&born_day=3&born_year=2026', cls=cls):
            self.assertRegex(parts['born'], r'<fieldset class="form-control dlux-filter-frame"> <legend [^>]*><span>Born</span></legend>')
            self.assertEqual(parts['born'].count('<select'), 3)
            self.assertNotIn('placeholder', parts['born'])

    def test_a_hint_of_the_project_stays_beside_the_name(self):
        class Hints(django_filters.FilterSet):
            number = django_filters.CharFilter(label='Number', widget=forms.TextInput(attrs={'placeholder': 'like 12/2026'}))
            brand = django_filters.CharFilter(label='', widget=forms.TextInput(attrs={'placeholder': 'Name of the brand'}))

            class Meta:
                model = get_user_model()
                fields = []

        for parts in self.each_bar(cls=Hints):
            self.assertEqual(self.labels(parts['number']), [('id_number', 'Number')])
            self.assertIn('placeholder="like 12/2026"', parts['number'])
            # Without a label the hint was the name all along.
            self.assertEqual(self.labels(parts['brand']), [('id_brand', 'Name of the brand')])
            self.assertIn('placeholder=" "', parts['brand'])

    def test_labels_outside_stay_as_they_were(self):
        parts = self.drawn('plain', inline_labels=False)
        self.assertNotIn('dlux-filter-name', self.html)
        self.assertRegex(parts['state'], r'<label for="id_state" class="form-label"> State </label>')
        self.assertEqual(self.options(parts['state'])[0][2], '---------')

    def test_the_form_itself_still_names_its_fields(self):
        """A project may draw the fields itself, before or after the bar."""
        for parts in self.each_bar():
            form = self.filterset.form
            self.assertIn('>State</option>', str(form['state']))
            self.assertIn('>Paid</option>', str(form['paid']))
            self.assertIn('placeholder="City"', str(form['city']))
            self.assertIn('placeholder="Price (Least)"', str(form['price']))
            self.assertEqual(str(form['state']).count('<option'), len(self.options(parts['state'])))

    def test_a_wrong_date_says_so_under_the_field(self):
        part = self.drawn('plain', 'sent__gte=never')['sent__gte']
        self.assertRegex(part, r'dlux-filter-field is-invalid.*class="[^"]*is-invalid[^"]*".*</div> <div id="\w+_error" class="invalid-feedback">')
        self.assertIn('is-invalid', self.drawn('plain', 'price_min=x')['price'])

    def test_a_wrong_choice_says_so_once_under_its_frame(self):
        parts = self.drawn('plain', 'marks=gone&ways=gone')
        for name, end in (('marks', 'fieldset'), ('ways', 'div')):
            self.assertRegex(parts[name], rf'class="form-control dlux-filter-frame is-invalid">.*</{end}> <div id="\w+_error" class="invalid-feedback">')
            self.assertEqual(parts[name].count('gone is not one of the available choices'), 1)

    def test_the_help_of_choices_to_tick_is_said_once(self):
        cls = self.of(marks=django_filters.MultipleChoiceFilter(choices=[('new', 'New')], label='Marks', help_text='Pick some',
                                                                widget=forms.CheckboxSelectMultiple))
        self.assertEqual(self.drawn('plain', cls=cls)['marks'].count('Pick some'), 1)

    def test_the_names_are_given_once_however_often_it_is_asked(self):
        filterset = Everything({}, queryset=get_user_model().objects.all())
        set_field_attrs(filterset.form)
        setup_filter_helper(filterset)
        setup_filter_helper(filterset)
        self.assertEqual(filterset.form.fields['sent__gte'].dlux_filter[0], 'Sent (From)')

    def test_a_filter_of_records_is_read_once(self):
        Group.objects.create(name='North')
        filterset = Everything({}, queryset=get_user_model().objects.all())
        setup_filter_helper(filterset)
        with CaptureQueriesContext(connection) as asked:
            self.assertIn('>North</option>', render_crispy_form(filterset.form))
        self.assertEqual(len([query for query in asked if 'auth_group' in query['sql']]), 1)
