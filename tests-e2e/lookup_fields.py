"""A form with search-and-select fields, for lookup_field.test.mjs: `/lookup-fields/?key=<number of the entry>`."""
from django import forms
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.template import engines
from django.urls import path

from dlux.forms import DluxLookupField
from dlux.models import Scope

NAMES = ('Harbour Office', 'Harbour Office', 'شركة النور', 'شركه النور', 'Paper Mill', '3')

PAGE = """{% extends 'dlux/base.html' %}{% load crispy_forms_tags %}{% block content %}
<form method="post" action="?" data-lookup-form>{% csrf_token %}{{ form|crispy }}<button class="btn btn-primary" type="submit" data-send>Save</button></form>
{% endblock %}"""


def entries():
    """The keys, in the order of NAMES."""
    kept = list(Scope.objects.order_by('pk').values_list('pk', flat=True))
    return kept or [Scope.objects.create(name=name).pk for name in NAMES]


class LookupForm(forms.Form):
    party = DluxLookupField(queryset=Scope.objects.order_by('pk'), create={}, required=False)
    after = forms.CharField(required=False)
    other = DluxLookupField(queryset=Scope.objects.order_by('pk'), required=False)


@login_required
def page(request):
    keys = entries()
    form = LookupForm(request.POST or None, initial={'party': keys[int(request.GET['key'])]} if 'key' in request.GET else None)
    if request.method == 'POST' and form.is_valid():
        party = form.cleaned_data['party']
        return HttpResponse('saved ' + ('nothing' if party is None else 'new' if party.pk is None else str(keys.index(party.pk))))
    return HttpResponse(engines['django'].from_string(PAGE).render({'form': form}, request))


routes = [path('lookup-fields/', page)]
