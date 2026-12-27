from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Column, Layout, Row
from django import forms

from .models import Contract


class ContractForm(forms.ModelForm):
    class Meta:
        model = Contract
        fields = ['number', 'subject', 'party', 'job', 'date', 'status', 'pdf_file']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.form_tag = False
        self.helper.layout = Layout(
            Row(Column('number', css_class='col-4'), Column('subject', css_class='col-8')),
            Row(Column('party', css_class='col-6'), Column('job', css_class='col-6')),
            Row(Column('date', css_class='col-6'), Column('status', css_class='col-6')),
            HTML('{{ form.pdf_file }}'),
        )
