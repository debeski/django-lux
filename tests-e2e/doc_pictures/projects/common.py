"""What the invented projects share: a list page built from a short description, and the home page."""
from dataclasses import dataclass

import django_filters
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.db.models import Count, Q
from django.shortcuts import render
from django.urls import path, reverse, reverse_lazy
from django.utils.functional import lazy
from django.utils.html import format_html
from django_filters.views import FilterView
from django_tables2 import SingleTableMixin

from dlux.ribbon import RibbonMixin
from dlux.tables import DluxTable
from dlux.translations import current_strings

_text = lazy(lambda key: current_strings().get(key, key), str)

COLOURS = {
    'success': 'available returned paid delivered confirmed active passed finished',
    'primary': 'on_loan open packed arrived running enrolled',
    'warning': 'reserved low waiting review draft pending',
    'danger': 'overdue out cancelled missed expired',
}


@dataclass
class Page:
    """A list of one model: its columns, what the search reads, the field its tabs split."""
    model: type
    icon: str
    columns: tuple
    search: tuple
    filters: tuple = ()
    tab: str = 'status'
    order: str = '-number'

    @property
    def name(self):
        return self.model._meta.model_name


class ProjectTable(DluxTable):
    """Rows whose menu opens the record's window, with choices drawn as badges."""

    def window_url(self, record, url):
        return record.window_url() if hasattr(record, 'window_url') else f'{url}?action=view'

    def get_dlux_row_actions(self, record, base_actions):
        app, model = record._meta.app_label, record._meta.object_name
        url, title = reverse('modal_manager', args=[app, model, record.pk]), str(record)
        window = {'type': 'event', 'event': 'dlux:dynamic_modal:open'}
        return [
            {**window, 'label': 'view_label', 'icon': 'bi bi-eye', 'dblclick': True,
             'data': {'url': self.window_url(record, url), 'title': title}},
            {**window, 'label': 'edit_label', 'icon': 'bi bi-pencil', 'data': {'url': url, 'title': title},
             'permissions': [f'{app}.change_{model.lower()}']},
        ]


def badge(field):
    def draw(value, record):
        key = getattr(record, field)
        colour = next((name for name, keys in COLOURS.items() if key in keys.split()), 'secondary')
        return format_html('<span class="badge rounded-pill text-bg-{}">{}</span>', colour,
                           current_strings().get(f'choice_{key}', value))
    return draw


def table_for(page):
    meta = type('Meta', (DluxTable.Meta,), {'model': page.model, 'fields': page.columns})
    drawn = {f'render_{name}': staticmethod(badge(name)) for name in page.columns
             if getattr(page.model._meta.get_field(name), 'choices', None)}
    return type(f'{page.model.__name__}Table', (ProjectTable,), {'Meta': meta, '__module__': page.model.__module__, **drawn})


def filter_for(page):
    def search(self, queryset, name, value):
        query = Q()
        for field in page.search:
            query |= Q(**{f'{field}__icontains': value})
        return queryset.filter(query)

    meta = type('Meta', (), {'model': page.model, 'fields': ['keyword', *page.filters]})
    return type(f'{page.model.__name__}Filter', (django_filters.FilterSet,), {
        'keyword': django_filters.CharFilter(method='search', label=''), 'search': search, 'Meta': meta})


class ListPage(LoginRequiredMixin, PermissionRequiredMixin, RibbonMixin, SingleTableMixin, FilterView):
    template_name = 'projects/list.html'
    page = None

    def get_permission_required(self):
        return [f'{self.model._meta.app_label}.view_{self.page.name}']

    def get_queryset(self):
        return self.model.objects.order_by(self.page.order)

    def get_ribbon_tab_counts(self):
        counts = dict(self.model.objects.order_by().values_list(self.page.tab).annotate(Count('pk')))
        return {**counts, '': sum(counts.values())}

    def get_context_data(self, **kwargs):
        shows_pdf = any(field.name == 'pdf_file' for field in self.model._meta.fields)
        return super().get_context_data(**kwargs, shows_pdf=shows_pdf)

    def get_ribbon_title(self):
        return current_strings().get(f'models_{self.page.name}', '')

    def get_ribbon_subtitle(self):
        return current_strings().get(f'about_{self.page.name}', '')


def view_for(page):
    add = _text(f'add_{page.name}')
    window = reverse_lazy('modal_manager', args=[page.model._meta.app_label, page.model.__name__, 'new'])
    return type(f'{page.model.__name__}List', (ListPage,), {
        'page': page, 'model': page.model, 'table_class': table_for(page), 'filterset_class': filter_for(page),
        'ribbon_title_icon': f'bi {page.icon}', '__module__': page.model.__module__,
        'ribbon_actions': [{'label': add, 'icon': 'bi bi-plus-lg', 'css_class': 'btn btn-primary rounded-pill',
                            'attrs': {'data-dynamic-modal': window, 'data-modal-title': add}}],
        'ribbon_tabs': {'param': page.tab, 'sources': [{'type': 'all'}, {'type': 'field', 'field': page.tab}]},
    })


def home_for(pages, cards, rows):
    """The first page: a card per count and the records that need a look."""
    @login_required
    def home(request):
        strings = current_strings()
        return render(request, 'projects/home.html', {
            'cards': [{'icon': icon, 'value': count(), 'label': strings.get(key, key), 'url': url} for icon, key, url, count in cards],
            'rows': rows(),
        })
    return home


def urls_for(pages, cards, rows):
    return [path('overview/', home_for(pages, cards, rows), name='home'),
            *(path(f'{page.name}s/', view_for(page).as_view(), name=f'{page.name}s') for page in pages)]
