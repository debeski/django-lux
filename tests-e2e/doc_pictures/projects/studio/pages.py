from django.urls import path

from dlux.views import DynamicModalManagerView

from ..common import Page, urls_for
from .forms import ContractForm
from .models import Contract, Job

PAGES = [
    Page(Contract, 'bi-file-earmark-text', ('number', 'subject', 'party', 'job', 'date', 'status'),
         ('number', 'subject', 'party'), ('party', 'job')),
    Page(Job, 'bi-buildings', ('number', 'name', 'client', 'progress', 'due', 'status'), ('name', 'number', 'client'), ('client',)),
]
urlpatterns = urls_for(PAGES, [
    ('bi-buildings', 'home_running', 'jobs', lambda: Job.objects.filter(status='running').count()),
    ('bi-hourglass-split', 'home_review', 'contracts', lambda: Contract.objects.filter(status='review').count()),
    ('bi-file-earmark-text', 'models_contract', 'contracts', Contract.objects.count),
    ('bi-check2-circle', 'home_delivered', 'jobs', lambda: Job.objects.filter(status='delivered').count()),
], lambda: [(job.name, job.client, job.due.isoformat()) for job in Job.objects.filter(status='running').order_by('due')[:6]])
urlpatterns += [
    path('contracts/<int:pk>/window/', DynamicModalManagerView.as_view(
        model=Contract, show_form=False, show_table=False, template_name='projects/contract.html'), name='contract_window'),
    path('contracts/<int:pk>/form/', DynamicModalManagerView.as_view(
        model=Contract, form_class=ContractForm, show_table=False), name='contract_form'),
]
