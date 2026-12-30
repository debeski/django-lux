"""File fields of every kind on one page and in a window (file_field_phone.test.mjs).

`/file-fields/?page=document|tools|cases|places`, the same in a window with `&window=1`.
Nothing is saved: the stored files are names with a drawn picture behind them.
"""
import io
from types import SimpleNamespace

from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Div, Field, Layout
from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import path
from django.utils.translation import get_language

from dlux.forms import build_asset_field, build_file_field
from dlux.forms.assets import AssetPickerField, AssetPickerWidget
from dlux.widgets import DluxFileInput

SHAPES = {'wide': (600, 120), 'tall': (300, 900), 'square': (400, 400), 'photo': (900, 600)}
TEXTS = {
    'number': ('Contract number', 'رقم العقد'),
    'date': ('Date', 'التاريخ'),
    'signed': ('Signed copy', 'النسخة الموقّعة'),
    'attachment': ('Attachment', 'المرفق'),
    'long': ('Decision of the committee with its amendments and appendices', 'قرار اللجنة مع تعديلاته وملاحقه المرفقة به'),
    'stamp': ('Stamp of the office', 'ختم المكتب'),
    'stamp_name': ('Round stamp 2026', 'الختم الدائري 2026'),
    'logo': ('Logo', 'الشعار'),
    'photo': ('Photo', 'الصورة'),
    'video': ('Recording', 'التسجيل'),
    'note': ('PDF, JPG or PNG, up to 10 MB. Scan both sides of a card on one page.',
             'ملف PDF أو JPG أو PNG بحجم لا يتجاوز 10 ميجابايت. امسح وجهي البطاقة في صفحة واحدة.'),
    'refused': ('Only a PDF can be taken here.', 'لا يُقبل هنا إلا ملف PDF.'),
    'contract': ('Contract_112_2026-12-20.pdf', 'عقد_112_2026-12-20.pdf'),
    'letter': ('Letter_to_the_district_office_about_the_annual_maintenance_contract_2026-12-20.pdf',
               'خطاب_إلى_مكتب_المنطقة_بشأن_عقد_الصيانة_السنوي_2026-12-20.pdf'),
}


def text(key):
    return TEXTS[key][get_language() == 'ar']


def stored(name, shape=''):
    return SimpleNamespace(name=name, url=f'/file-fields/picture/{shape}.png' if shape else '/file-fields/paper.pdf')


def card(name, label, value=None, *, note='', required=False, disabled=False, attrs=None, **options):
    class Card(DluxFileInput):
        def get_context(self, *args):
            context = super().get_context(*args)
            if note:
                context['widget']['empty_meta'] = note
            return context

    field = forms.FileField(label=label, required=required, disabled=disabled, initial=value)
    field.widget = Card(attrs=attrs, field_label=label, **options)
    field.widget.is_required = required
    return name, field


class ScanPicker(AssetPickerWidget):
    """The library and the scanner on one card, as a project may build it: all five buttons."""

    def get_context(self, *args):
        context = super().get_context(*args)
        context['widget']['show_scan'] = True
        return context


def picker(name, label, scan=False, title='Main logo', shape='wide'):
    assets = [SimpleNamespace(pk=number, title=title, url=f'/file-fields/picture/{shape}.png', kind='image')
              for number, (title, shape) in enumerate(((title, shape), ('Emblem', 'square'), ('Seal of the northern district', 'square')), 1)]
    field = AssetPickerField(kind='image', namespace='e2e', required=False, label=label, initial=assets[0])
    if scan:
        field.widget = ScanPicker(kind='image', namespace='e2e')
    field.widget.field_label = label
    field.widget.set_asset_choices(assets)
    return name, field


def a_form(fields, layout, bound=False):
    form = type('FileFieldsForm', (forms.Form,), dict(fields))(*(({}, {}) if bound else ()))
    form.helper = FormHelper()
    form.helper.form_tag = False
    form.helper.disable_csrf = True
    form.helper.layout = Layout(*layout)
    return form


def document():
    return [a_form([
        ('number', forms.CharField(label=text('number'), initial='112')),
        ('date', forms.CharField(label=text('date'), initial='2026-12-20')),
        card('signed', text('signed'), stored(text('contract')), show_scan=True),
        card('attachment', text('attachment'), show_scan=True),
    ], ['number', 'date', Field('signed'), Field('attachment')])]


def tools():
    """One form with all five buttons on its card."""
    form = a_form([('number', forms.CharField(label=text('number'), initial='112')), picker('stamp', text('stamp'), scan=True, title=text('stamp_name'), shape='square'),
                   ('date', forms.CharField(label=text('date'), initial='2026-12-20'))], [])
    form.helper.layout = Layout('number', Div(build_file_field('stamp'), css_class='mb-3'), 'date')
    return [form]


def cases():
    label = text('attachment')
    on_card = a_form([
        card('empty', label),
        card('current', label, stored(text('contract')), show_scan=True),
        card('longname', label, stored(text('letter')), show_scan=True),
        card('latin', label, stored('Annual_maintenance_contract_for_the_northern_district (signed).pdf')),
        card('longlabel', text('long'), stored(text('contract')), show_scan=True),
        card('note', label, note=text('note'), show_scan=True),
        card('required', label, stored(text('contract')), required=True),
        card('off', label, stored(text('contract')), disabled=True),
        card('video', text('video'), stored('Recording_7.mp4')),
        card('wide', text('logo'), stored('logo.png', 'wide'), picture_edge=0),
        card('tall', text('logo'), stored('banner.png', 'tall'), picture_edge=0),
        card('photo', text('photo'), stored('photo.png', 'photo'), picture_edge=900, attrs={'data-max-file-bytes': 1024 * 1024}),
        picker('library', text('logo')),
        picker('all', text('logo'), scan=True),
    ], [])
    on_card.helper.layout = Layout(*(
        Div(build_file_field(name), css_class='mb-3', data_case=name) for name in on_card.fields))
    refused = a_form([card('refused', label, show_scan=True)],
                     [Div(build_file_field('refused'), css_class='mb-3', data_case='refused')], bound=True)
    refused.add_error('refused', text('refused'))
    above = a_form([
        card('above_empty', label, show_scan=True),
        card('above_current', label, stored(text('contract')), show_scan=True),
        card('above_long', text('long'), stored(text('letter')), show_scan=True),
        card('above_note', label, note=text('note')),
        card('above_photo', text('photo'), stored('photo.png', 'photo'), picture_edge=900),
        card('above_wide', text('logo'), stored('office_logo_2026.png', 'wide'), picture_edge=0, required=True),
        card('above_scan', text('logo'), stored('office_logo_2026.png', 'wide'), picture_edge=0, show_scan=True),
    ], [])
    above.helper.layout = Layout(*(Div(Field(name), data_case=name) for name in above.fields))
    return [on_card, refused, above]


def places():
    """Narrow columns, a box as wide as what is in it, and rows of a table."""
    label = text('attachment')
    names = ('half', 'half_empty', 'half_above', 'third', 'inline', 'row', 'grid', 'grid_empty', 'cell', 'third_logo', 'half_logo')
    form = a_form([card(name, label, None if name.endswith('empty') else stored('logo.png', 'wide') if name.endswith('logo') else stored(text('contract')), show_scan=True, picture_edge=0) for name in names], [])
    in_case = {name: Div(build_file_field(name), data_case=name) for name in names}
    form.helper.layout = Layout(
        Div(Div(in_case['half'], css_class='col-6'), Div(in_case['half_empty'], css_class='col-6'), css_class='row g-2 mb-3'),
        Div(Div(Field('half_above', wrapper_class='mb-0'), css_class='col-6', data_case='half_above'), Div(in_case['third'], css_class='col-4'), css_class='row g-2 mb-3'),
        Div(in_case['inline'], css_class='d-inline-block mw-100 mb-3'),
        Div(in_case['row'], HTML('<span>1.</span>'), css_class='d-flex gap-2 mb-3'),
        Div(in_case['grid'], in_case['grid_empty'], css_class='e2e-two mb-3'),
        Div(Div(in_case['third_logo'], css_class='col-4'), Div(in_case['half_logo'], css_class='col-6'), css_class='row g-2 mb-3'),
        HTML('<div class="table-responsive"><table class="table"><tbody><tr><td>1</td><td>'), in_case['cell'], HTML('</td></tr></tbody></table></div>'),
    )
    return [form]


@login_required
def page(request):
    name = request.GET.get('page')
    forms_shown = {'document': document, 'tools': tools, 'cases': cases, 'places': places}[name]()
    context = {'forms': forms_shown, 'page': name, 'title': 'عقد جديد' if get_language() == 'ar' else 'New contract'}
    if 'window' in request.GET:
        return JsonResponse({'html': render_to_string('e2e/_file_fields.html', context, request=request)})
    return render(request, 'e2e/file_fields.html', context)


def picture(request, shape):
    """A see-through picture with a mark in each corner, so that a cut one shows."""
    from PIL import Image, ImageDraw

    width, height = SHAPES[shape]
    image = Image.new('RGBA', (width, height), (70, 120, 160, 255) if shape == 'photo' else (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    side = min(width, height) // 3
    draw.ellipse((width // 2 - side, height // 2 - side, width // 2 + side, height // 2 + side), fill=(220, 120, 40))
    for left in (0, width - side):
        for top in (0, height - side):
            draw.rectangle((left, top, left + side, top + side), fill=(30, 110, 90))
    out = io.BytesIO()
    image.save(out, 'PNG')
    return HttpResponse(out.getvalue(), content_type='image/png')


routes = [path('file-fields/', page), path('file-fields/picture/<str:shape>.png', picture)]
