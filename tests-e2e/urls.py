import os

from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path


if os.environ.get('DLUX_E2E_OCR_ENGINE'):
    # The dev venv usually lacks the `ocr` extra; the tests choose the answer.
    import dlux.ocr

    dlux.ocr.engine_installed = lambda: os.environ['DLUX_E2E_OCR_ENGINE'] == '1'

if os.environ.get('DLUX_E2E_OCR_MODELS'):
    # Six models with a file field, so Extra Features lists six models under
    # "Models included in automatic OCR". Layout only: nothing is read or saved.
    from dlux.files.registry import register_document_file
    from dlux.models import ManagedAsset, SystemSettings
    from dlux.models.files import FileVersion
    from dlux.models.users import Profile
    from dlux.tests.document_files_app.models import LegacyFileVersion, Paper

    for model, field in (
        (Paper, 'pdf_file'), (LegacyFileVersion, 'archived_file'), (FileVersion, 'archived_file'),
        (ManagedAsset, 'file'), (SystemSettings, 'logo'), (Profile, 'profile_picture'),
    ):
        register_document_file(model, field)

if os.environ.get('DLUX_E2E_DOCUMENT_FILE'):
    from dlux.files.registry import register_document_file
    from dlux.tests.document_files_app.models import Portrait

    register_document_file(Portrait, 'paper')

if os.environ.get('DLUX_E2E_SOCIAL'):
    # Google sign-in without Google: the relay offers it, and the "worker"
    # answers for the email in the code, after a moment when the code says so
    # (`slow:ada@example.com`).
    import threading

    from dlux.auth import social

    def exchange_code(entry, **kwargs):
        email = entry['code'].rpartition(':')[2]
        return social.identity_claims('google', {'sub': email, 'email': email, 'email_verified': True})

    def queue_exchange(flow_id):
        from django.core.cache import cache

        slow = cache.get(social.exchange_key(flow_id))['code'].startswith('slow:')
        if slow:
            threading.Timer(1.5, social.run_exchange, [flow_id]).start()
        else:
            social.run_exchange(flow_id)
        return True

    social.available_providers = lambda: os.environ['DLUX_E2E_SOCIAL'].split(',')
    social.relay_offers = lambda name: name in social.available_providers()
    social.exchange_code = exchange_code
    social.queue_exchange = queue_exchange

if os.environ.get('DLUX_E2E_EMAIL_2FA'):
    # Emailed two-factor codes without a mail server: the code is always 123456.
    from dlux.views import profile, twofa

    for module in (profile, twofa):
        module.get_2fa_config = lambda: {'email': True, 'phone': False, 'totp': True}
    twofa.queue_dlux_mail = lambda *args, **kwargs: True
    twofa._generate_email_otp_code = lambda: '123456'

if os.environ.get('DLUX_E2E_LINK_CODE'):
    # What the last QR code holds: these tests have no camera.
    from dlux.views import client_apps

    real_picture, last_code = client_apps.qr_picture, []

    def picture(text):
        last_code[:] = [text]
        return real_picture(text)

    client_apps.qr_picture = picture

    def link_address(request, host):
        """The page as a site at ``host`` shows it, without https."""
        request.get_host = lambda: host
        return client_apps._address_page(request)

if os.environ.get('DLUX_E2E_MENU_BADGES'):
    # A project's badges on two pages: what the cookie says for them (`manage_users=3|reports_overview=true`).
    from dlux.menu_badges import register_menu_badge

    def badge_of(page):
        def value(request):
            told = dict(part.partition('=')[::2] for part in request.COOKIES.get('e2e_badges', '').split('|'))
            return told.get(page) == 'true' or int(told.get(page) or 0)
        return value

    register_menu_badge('manage_users', badge_of('manage_users'), text='{count} people wait')
    register_menu_badge('reports_overview', badge_of('reports_overview'))

if os.environ.get('DLUX_E2E_MENU_ENTRIES'):
    # One of each kind the menu builders tell apart; `urlpatterns` gets them below.
    from django.http import HttpResponse, JsonResponse
    from django.shortcuts import render
    from django.urls import path
    from django.views.decorators.http import require_POST

    sample_routes = [
        path('samples/page/', lambda request: render(request, 'dlux/users/profile.html'), name='sample_page'),
        path('samples/unsure/', lambda request: HttpResponse('?'), name='sample_unsure'),
        path('samples/data/', lambda request: JsonResponse({}), name='sample_data'),
        path('samples/move/', require_POST(lambda request: HttpResponse('')), name='sample_move'),
    ]
else:
    sample_routes = []

if os.environ.get('DLUX_E2E_FILE_FIELDS'):
    import file_fields

    sample_routes += file_fields.routes

if os.environ.get('DLUX_E2E_LOOKUP'):
    import lookup_fields

    sample_routes += lookup_fields.routes

INPLACE_SLUGS = ()

if os.environ.get('DLUX_E2E_PROJECT_PAGES'):
    # A project's own pages, marked for the in-place mechanism, and one that is not.
    from django.contrib.auth.decorators import login_required
    from django.shortcuts import render

    from dlux.inplace import inplace_page as marked_page

    def shop_page(request, item=None):
        if 'export' in request.GET:
            from django.http import HttpResponse

            return HttpResponse('a,b', headers={'Content-Type': 'text/csv', 'Content-Disposition': 'attachment; filename="shop.csv"'})
        return render(request, 'e2e/shop.html', {'item': item, 'items': range(1, 60)})

    from dlux.options import register_card

    register_card(id='e2e.shop', title='Shop', template_name='e2e/shop_card.html')
    sample_routes += [
        path('shop/', marked_page(login_required(shop_page), template='e2e/shop.html')),
        path('shop/plain/', login_required(lambda request: shop_page(request, 'plain'))),
        path('shop/found/<int:item>/', login_required(shop_page)),
        path('shop/<slug:item>/', marked_page(login_required(shop_page), template='e2e/shop.html')),
        path('shop/منتج/<int:item>/', marked_page(login_required(shop_page), template='e2e/shop.html')),
    ]

if os.environ.get('DLUX_E2E_CHILD_TABLE'):
    # A list of a model that keeps one of its fields in the table of its parent (second_labels_step.test.mjs).
    from django_tables2 import SingleTableView

    from dlux.tables import DluxTable
    from dlux.tests.document_files_app.models import Imprint

    class ImprintTable(DluxTable):
        class Meta(DluxTable.Meta):
            model = Imprint
            fields = ('name', 'motto')

    sample_routes += [path('imprints/', SingleTableView.as_view(model=Imprint, table_class=ImprintTable), name='imprints')]

if os.environ.get('DLUX_E2E_WORD_LISTS'):
    # A second word list, as a project adds one (second_labels_step.test.mjs).
    from dlux.tests.document_files_app import translations as sample_texts

    sample_texts.DLUX_LABEL_LISTS = {'towns': {'name': {'en': 'Towns', 'ar': 'المدن'}, 'labels': [('Tripoli', 'طرابلس')]}}

if os.environ.get('DLUX_E2E_SECOND_LABELS'):
    # Forms whose fields have a text in another language (second_label_pill.test.mjs).
    from django import forms
    from django.contrib.auth.decorators import login_required
    from django.http import JsonResponse
    from django.shortcuts import redirect, render

    from dlux.models import SecondLabel, SystemSettings
    from dlux.tests.document_files_app.models import Press, Volume

    def labels_mode(request, mode):
        """The records of the seed again, with ``mode`` for both fields: `?lists=` names word lists, `?languages=fr` adds a language, and
        `?main=ar` is the main language, without which every text counts as it is typed."""
        from dlux.second_labels import write

        row = SystemSettings.load()
        setting = {'mode': mode, **({'lists': request.GET['lists'].split(',')} if 'lists' in request.GET else {})}
        row.tables_config = {**(row.tables_config or {}), 'second_label_site': {'main': request.GET.get('main', 'typed')}, 'second_labels': {
            'document_files_app.volume': {'title': setting}, 'document_files_app.press': {'name': setting}}}
        row.language_config = {**(row.language_config or {}), 'languages': (
            {'fr': {'name': 'Français', 'dir': 'ltr'}} if request.GET.get('languages') == 'fr' else {})}
        row.save()
        Volume.objects.filter(number=None).delete()
        SecondLabel.objects.all().delete()
        for number, title, text, by_person in ((1, 'Maps', 'خرائط', True), (2, 'Tides', 'المد والجزر', False), (3, 'Birds', '', True),
                                               (4, 'Winds', '', True), (5, 'Stones', '', True)):
            volume = Volume.objects.get(number=number)
            Volume.objects.filter(pk=volume.pk).update(title=title)
            volume.title = title
            write(volume, 'title', 'ar', text, by_person=by_person)
        return JsonResponse({})

    def labels_stored(request):
        return JsonResponse({'stored': [
            {'field': row.field_name, 'key': row.object_id, 'language': row.language, 'text': row.text, 'by_person': row.by_person, 'outdated': row.outdated}
            for row in SecondLabel.objects.order_by('pk')], 'titles': dict(Volume.objects.values_list('pk', 'title'))})

    VolumeForms = forms.modelformset_factory(Volume, fields=['title', 'number'], extra=5)

    def labels_page(request, shape='grid'):
        rows = VolumeForms(request.POST or None, queryset=Volume.objects.order_by('pk'))
        if request.method == 'POST' and rows.is_valid():
            rows.save()
            return redirect(request.path)
        shapes = {}
        for name in ('group', 'floating', 'flex', 'area', 'plain', 'off'):
            shapes[name] = forms.modelform_factory(Press, fields=['name'])(prefix=name, initial={'name': 'Passport'})
        shapes['area'].fields['name'].widget = forms.Textarea(attrs={'rows': 3})
        shapes['off'].fields['name'].widget.attrs['data-dlux-second-labels'] = 'off'
        for form in shapes.values():
            form.fields['name'].widget.attrs.update({'class': 'form-control', 'dir': 'auto', 'placeholder': 'Name'})
        return render(request, 'e2e/second_labels.html', {'rows': rows, 'shape': shape, 'shapes': shapes})

    sample_routes += [
        path('labels/', login_required(labels_page)),
        path('labels/table/', login_required(lambda request: labels_page(request, 'table'))),
        path('labels/shapes/', login_required(lambda request: labels_page(request, 'shapes'))),
        path('labels/stored/', labels_stored),
        path('labels/mode/<mode>/', labels_mode),
    ]

if os.environ.get('DLUX_E2E_SAVE_ORDER'):
    # Cards of a project whose order waits for "Save order" (save_order.test.mjs).
    from django.contrib.auth.decorators import login_required
    from django.http import HttpResponse, JsonResponse
    from django.shortcuts import render

    from dlux.inplace import inplace_page as marked_card_page
    from dlux.tests.document_files_app.models import Volume

    settings.DLUX_INPLACE_NAVIGATION = True
    Volume.dlux_order_field = 'weight'

    def cards_page(request, part='cards'):
        rows = Volume.objects.order_by('weight', 'pk')
        if request.GET.get('only') == 'odd':
            rows = [row for row in rows if row.number % 2]
        if part == 'window':
            from django.template.loader import render_to_string
            return JsonResponse({'html': render_to_string('e2e/_cards_window.html', {'rows': rows}, request=request)})
        return render(request, 'e2e/cards.html', {'rows': rows, 'part': part})

    def new_cards(request, count):
        Volume.objects.all().delete()
        for number in range(1, count + 1):
            Volume.objects.create(title=f'Card {number}', number=number, weight=0)
        return HttpResponse('')

    def stored_cards(request):
        """The stored order, or with `?order=` one that somebody else gives them."""
        for place, number in enumerate(filter(None, request.GET.get('order', '').split(','))):
            Volume.objects.filter(number=number).update(weight=place)
        return JsonResponse({'order': list(Volume.objects.order_by('weight', 'pk').values_list('number', flat=True))})

    sample_routes += [
        path('cards/', marked_card_page(login_required(cards_page), template='e2e/cards.html')),
        path('cards/other/', marked_card_page(login_required(lambda request: cards_page(request, 'other')), template='e2e/cards.html')),
        path('cards/plain/', login_required(lambda request: cards_page(request, 'plain'))),
        path('cards/window/', login_required(lambda request: cards_page(request, 'window'))),
        path('cards/stored/', stored_cards),
        path('cards/new/<int:count>/', new_cards),
    ]

if os.environ.get('DLUX_E2E_INPLACE_PAGES'):
    from django.apps import apps

    # A section for the sections page.
    apps.get_model('document_files_app', 'VisitedPlace').is_section = True

if os.environ.get('DLUX_E2E_INPLACE'):
    # Sample pages for the in-place mechanism.
    from django.contrib.auth.decorators import login_required
    from django.http import HttpResponseServerError
    from django.shortcuts import redirect, render

    from dlux import inplace

    INPLACE_SLUGS = ('a', 'b', 'slow', 'inline', 'menu', 'broken', 'moved', 'error', 'plain')

    def inplace_page(slug):
        @login_required
        def view(request):
            if slug == 'moved':
                return redirect('/accounts/profile/')
            if slug == 'error':
                return HttpResponseServerError('error page')
            if slug == 'slow':
                import time

                time.sleep(1)
            return render(request, 'e2e/inplace.html', {'slug': slug, 'slugs': INPLACE_SLUGS, 'lines': range(200)})
        return view

    for slug in INPLACE_SLUGS:
        sample_routes.append(path(f'inplace/{slug}/', inplace_page(slug), name=f'e2e_inplace_{slug}'))
        if slug != 'plain':
            inplace.READY_PAGES[f'e2e_inplace_{slug}'] = 'e2e/inplace.html'
    if os.environ.get('DLUX_E2E_MODAL_SAVES'):
        inplace.READY_PAGES['e2e_modal_saves'] = 'e2e/modal_saves.html'

if os.environ.get('DLUX_E2E_OLD_SESSION'):
    # The browser signed in longer ago than a page takes for "just now". With
    # `?code` the account uses two-factor codes; with `?no-password` it has none.
    from django.contrib.auth import update_session_auth_hash
    from django.core.cache import cache
    from django.http import HttpResponse

    from dlux.auth import identity_check, typed_password

    def old_session(request):
        type(request.user.profile).objects.filter(user=request.user).update(is_email_2fa_enabled='code' in request.GET)
        if 'no-password' in request.GET:
            request.user.set_unusable_password()
            request.user.save()
            update_session_auth_hash(request, request.user)
        request.session[identity_check.SIGNED_IN_KEY] = {'user': request.user.pk, 'at': 0}
        request.session.pop(typed_password.SESSION_KEY, None)
        cache.clear()  # the pause between two emailed codes
        return HttpResponse('')

    identity_check.can_email_code = lambda user: True
    sample_routes.append(path('e2e/old-session/', old_session))

    def one_session(request):
        from dlux.models import SystemSettings

        settings_row = SystemSettings.load()
        settings_row.prevent_multiple_active_sessions = 'on' in request.GET
        settings_row.auth_config = {
            **(settings_row.auth_config or {}), 'inactivity_timeout_enabled': 'idle' in request.GET, 'inactivity_timeout_minutes': 1}
        settings_row.save()
        return HttpResponse('')

    sample_routes.append(path('e2e/one-session/', one_session))

if os.environ.get('DLUX_E2E_LINK_CODE'):
    from django.http import JsonResponse

    sample_routes.append(path('e2e/link-code/', lambda request: JsonResponse({'text': ''.join(last_code)})))
    sample_routes.append(path('e2e/link-address/<str:host>/', link_address))

if os.environ.get('DLUX_E2E_MODAL_SAVES'):
    # A project's list page with modal forms: the scopes, with something beside
    # the table that a save may change (`?with=count`, `canvas`, `attribute`, `gone`,
    # `data`), a table of another model (`people`), or changed by a script of its own
    # (`scripted`).
    import django_tables2 as tables
    from django.contrib.auth import get_user_model
    from django.contrib.auth.decorators import login_required
    from django.shortcuts import render
    from django_tables2 import RequestConfig

    from dlux.models import Scope
    from dlux.notifications import queue_flash_notification
    from dlux.tables import ScopeTable
    from dlux.views import DynamicModalManagerView

    class PeopleTable(tables.Table):
        class Meta:
            model = get_user_model()
            fields = ('username', 'email')

    @login_required
    def modal_saves_page(request):
        table = ScopeTable(Scope.objects.order_by('pk'), request=request)
        RequestConfig(request).configure(table)
        people = PeopleTable(get_user_model().objects.order_by('pk'), request=request) if request.GET.get('with') == 'people' else None
        return render(request, 'e2e/modal_saves.html', {
            'people': people,
            'table': table, 'beside': request.GET.get('with', ''), 'count': Scope.objects.count(),
            'ids': ','.join(map(str, Scope.objects.order_by('pk').values_list('pk', flat=True))),
            'saved_beside': Scope.objects.filter(name='Beside gone').exists(),
            'slugs': INPLACE_SLUGS,
            **({'navbar': {'enabled': True}, 'dlux_navbar_crumbs': [{'label': f'{Scope.objects.count()} in all'}]}
               if request.GET.get('with') == 'crumb' else {}),
        })

    class ScopeModal(DynamicModalManagerView):
        model = Scope
        show_table = False

        def post(self, request, *args, **kwargs):
            response = super().post(request, *args, **kwargs)
            if b'"success": true' in response.content:
                queue_flash_notification(request, {'message': 'Scope saved', 'level': 'success', 'tags': 'success'})
            return response

    scope_modal = ScopeModal.as_view()
    sample_routes += [
        path('modal-saves/', modal_saves_page, name='e2e_modal_saves'),
        path('modal-saves/scope/', scope_modal, name='e2e_modal_saves_add'),
        path('modal-saves/scope/<int:pk>/', scope_modal, name='e2e_modal_saves_edit'),
    ]

if os.environ.get('DLUX_E2E_PROJECT_SETTINGS'):
    # One sample project tile, for the setup wizard's Project settings step.
    from dlux.options import register_app_settings

    register_app_settings(
        namespace='e2e.project',
        title='E2E Project',
        fields=[
            {'name': 'enabled', 'type': 'boolean', 'label': 'Enable project feature', 'default': True},
            {'name': 'limit', 'type': 'integer', 'label': 'Limit', 'default': 5, 'min_value': 1, 'max_value': 20},
        ],
    )

    # And one grouped tile: two namespaces, one Options tile, one save.
    from dlux.options import register_app_settings_group

    register_app_settings_group(id='e2e.group', title='E2E Group')
    for order, name in ((1, 'alpha'), (2, 'beta')):
        register_app_settings(
            namespace=f'e2e.{name}',
            title=f'Section {name.title()}',
            group='e2e.group',
            order=order,
            fields=[{'name': 'limit', 'type': 'integer', 'label': 'Limit', 'default': order,
                     'min_value': 1, 'max_value': 50}],
        )

if os.environ.get('DLUX_E2E_OPTION_CARDS'):
    # A project's own card on Options, with a field that saves itself and a script.
    from dlux.options import register_card

    register_card(id='shop.layout', title='Shop layout', template_name='e2e/option_card.html', icon='bi-shop',
                  context_builder=lambda request: {'name': request.user.username})

    if os.environ['DLUX_E2E_OPTION_CARDS'] == 'all':
        # The shapes a card's body comes in: a sentence and one control, or anything else.
        def shape_of(shape):
            def context(request):
                from dlux.widgets import DluxChoiceSelectorWidget

                widget = DluxChoiceSelectorWidget(
                    variant='toggle', option_meta={'table': {'icon': 'bi-table'}, 'cards': {'icon': 'bi-grid'}},
                    choices=[('table', 'Table'), ('cards', 'Cards')])
                return {'shape': shape, 'selector': widget.render('e2e_layout', 'table') if shape == 'field' else ''}
            return context

        for order, shape in enumerate(('link', 'group', 'field', 'list', 'two', 'bare')):
            register_card(id=f'shapes.{shape}', title=f'Card with a {shape}', template_name='e2e/option_card_shapes.html',
                          icon='bi-puzzle', order=200 + order, context_builder=shape_of(shape))


def project_scripts(request):
    """A project page whose {% block scripts %} file runs without defer."""
    from django.shortcuts import render
    return render(request, 'e2e/project_scripts.html')


def ribbon_strips(request):
    """A list page's ribbon: tabs, tabs under them, with ?many a long row of categories and
    with ?own a subtitle and the markup a project may pass as an action."""
    import django_filters
    from django.contrib.auth import get_user_model
    from django.shortcuts import render
    from django.utils.safestring import mark_safe
    from dlux.ribbon import build_ribbon
    from dlux.ribbon.spec import RibbonAction
    from dlux.ribbon.tabs import RibbonTab, RibbonTabs
    from dlux.utils import get_system_config

    class People(django_filters.FilterSet):
        keyword = django_filters.CharFilter(field_name='username', label='Search')
        year = django_filters.ChoiceFilter(field_name='date_joined__year', label='Year', choices=[(2026, '2026')])

        class Meta:
            model = get_user_model()
            fields = ['is_staff', 'is_active']

    def strip(param, labels, **kwargs):
        active = request.GET.get(param, '1')
        return RibbonTabs(param=param, active=active, items=[
            RibbonTab(key=str(key), label=label, url=f'?{request.GET.urlencode()}&{param}={key}', active=str(key) == active,
                      icon='bi bi-tag' if key < 3 else '')
            for key, label in enumerate(labels, 1)
        ], **kwargs)

    words = ['All', 'Hidden', 'Withdrawal decision', 'Cancellation', 'Amendment', 'قرار تنظيم', 'Staff affairs', 'لجان',
             'Appointments and transfers', 'Budget', 'Regulation of working hours', 'Donaudampfschifffahrtsgesellschaftskapitaen']
    count = int(request.GET.get('many', 0))
    actions = [RibbonAction(label='Add', url='#add'), RibbonAction(label='Download all of them', url='#download')]
    if request.GET.get('own'):
        actions = [RibbonAction(label='Add', url='#add')] + [RibbonAction(html=mark_safe(html)) for html in (
            '<a href="#glyph" class="btn btn-outline-primary bi bi-star" aria-label="Star"></a>',
            '<div class="btn-group"><a href="#day" class="btn btn-secondary">Day</a><a href="#week" class="btn btn-secondary">Week</a></div>',
            '<div class="dropdown"><button type="button" class="btn btn-secondary dropdown-toggle" data-bs-toggle="dropdown">More</button>'
            '<ul class="dropdown-menu"><li><a class="dropdown-item" href="#archive">Archive</a></li></ul></div>',
        )]
    if 'actions' in request.GET:
        actions = [RibbonAction(html=request.GET['actions'])] if request.GET['actions'] else []
    ribbon = build_ribbon(
        People(request.GET, queryset=get_user_model().objects.all()), request=request, title='District records',
        title_icon='bi bi-file-earmark', clear_url='?', primary=['keyword', 'year'],
        subtitle='The records of every district, with their decisions, their amendments and their files' if request.GET.get('own') else '',
        actions=actions,
        tabs=[strip('source', ['Director', "District (formerly the Joint Board for the Northern Towns)"]),
              strip('zone', ['First zone', 'Second zone', 'A third zone with a longer name'], relation='child')]
        + ([strip('category', words[:count], relation='axis', label='Category')] if count else []),
        layout={**get_system_config(), 'ribbon_nesting': request.GET.get('nesting', 'chain'),
                'ribbon_layout': request.GET.get('layout', 'default')},
    )
    return render(request, 'e2e/ribbon_strips.html', {'ribbon': ribbon})


from dlux.inplace import inplace_page as _in_place  # noqa: E402


def settings_steps_page(request, steps):
    """Settings steps beside each other on one page, as an admin panel would hold them."""
    from django.core.exceptions import PermissionDenied
    from django.shortcuts import render
    from dlux.forms.settings_steps import settings_step_form

    if not request.user.is_superuser:
        raise PermissionDenied
    forms = [settings_step_form(step)(request=request) for step in steps.split('+')]
    return render(request, 'e2e/settings_steps.html', {'forms': forms})


def option_units_page(request, ids):
    """Units of Options on a page of their own, with nothing on it but what they ask for."""
    from django.shortcuts import render
    from dlux.option_units import needs_of, visible_units

    seen = visible_units(request)
    units = [seen[unit_id] for unit_id in ids.split('+') if unit_id in seen]
    return render(request, 'e2e/option_units.html', {'units': units, 'needs': needs_of(units), 'seen': list(seen)})


def sortable_lists(request):
    """Lists to put in order: marked in the template, and started by a script."""
    from django.shortcuts import render

    samples = {
        'apple': ['Apple', 'Bread', 'Cheese', 'Dates', 'Eggs'],
        'one': ['One', 'Two', 'Three', 'Four'],
        'red': ['Red', 'Green', 'Blue', 'Locked'],
        'a': ['A', 'B', 'C', 'D', 'E', 'F'],
        'mon': ['Mon', 'Tue', 'Wed'],
    }
    return render(request, 'e2e/sortable.html', {'samples': samples, 'lines': range(1, 41)})


def pdf_pages(request, part=''):
    """The PDF page editor in the dynamic modal, over a file of five pages; a save answers with what it got."""
    import io
    import json

    from django.http import HttpResponse, JsonResponse
    from django.shortcuts import render
    from django.template.loader import render_to_string
    from django.utils.safestring import mark_safe
    from pypdf import PdfWriter

    if part == 'file':
        writer = PdfWriter()
        for page in range(5):
            writer.add_blank_page(width=300 + 60 * page, height=400)
        content = io.BytesIO()
        writer.write(content)
        return HttpResponse(content.getvalue(), content_type='application/pdf')
    if part == 'save':
        pdf_pages.saved = json.loads(request.POST['manifest'])
        return JsonResponse({'success': True})
    if part == 'saved':
        return JsonResponse({'pages': [entry['page'] for entry in pdf_pages.saved]})
    if part == 'modal':
        return JsonResponse({'html': render_to_string('dlux/pdf/editor.html', {
            'source_url': '/e2e-pdf/file/', 'edit_url': '/e2e-pdf/save/', 'document': 'Sample', 'accept_extensions': '.pdf',
            'source_input': mark_safe('<input type="file" id="dlux-pdf-file-input">'),
        }, request=request)})
    return render(request, 'e2e/pdf_pages.html')


def password_earlier(request):
    """The password was typed more than ten minutes ago; the browser's own note of it stays."""
    from django.http import HttpResponse

    from dlux.auth import typed_password

    request.session.pop(typed_password.SESSION_KEY, None)
    return HttpResponse('')


def record_manager(request):
    """A stacked manager modal over an auto-built table."""
    from django.contrib.contenttypes.models import ContentType
    from dlux.views import DynamicModalManagerView
    return DynamicModalManagerView.as_view(model=ContentType, manager=True)(request)


# Public pages on dlux/public_base.html under the strict public policy
# (`script-src 'self'; style-src 'self'`, no nonce), for the public modal.
from csp.constants import SELF  # noqa: E402
from csp.decorators import csp_replace  # noqa: E402

PUBLIC_POLICY = {'script-src': [SELF], 'style-src': [SELF]}


@csp_replace(PUBLIC_POLICY)
def public_list(request):
    from django.shortcuts import render
    return render(request, 'e2e/public_list.html', {'items': [1, 2, 3]})


@csp_replace(PUBLIC_POLICY)
def public_item(request, item):
    from django.shortcuts import render
    return render(request, 'e2e/public_item.html', {'item': item, 'next': item % 3 + 1})


@csp_replace(PUBLIC_POLICY)
def public_cases(request):
    from django.shortcuts import render
    return render(request, 'e2e/public_cases.html')


@csp_replace(PUBLIC_POLICY)
def public_case(request, name):
    from django.shortcuts import render
    response = render(request, 'e2e/public_case.html', {'name': name})
    if name == 'download':
        response['Content-Disposition'] = 'attachment; filename="page.html"'
    return response


@csp_replace(PUBLIC_POLICY)
def public_nav(request, links):
    from django.shortcuts import render
    return render(request, 'e2e/public_nav.html', {'links': links})


def volumes(request):
    """A list as a function view draws it: its route does not name the table."""
    from django.contrib.auth.views import redirect_to_login
    from django.shortcuts import render
    from dlux.tests.document_files_app.models import Volume
    from dlux.tests.document_files_app.tables import VolumeTable

    if not request.user.is_authenticated:
        return redirect_to_login(request.path)
    return render(request, 'e2e/volumes.html', {'table': VolumeTable(Volume.objects.order_by('-created_at'), request=request)})


def portraits(request):
    """A list whose records have several file fields."""
    from django.contrib.auth.views import redirect_to_login
    from django.shortcuts import render
    from dlux.tests.document_files_app.models import Portrait
    from dlux.tests.document_files_app.tables import PortraitTable

    if not request.user.is_authenticated:
        return redirect_to_login(request.path)
    return render(request, 'e2e/downloads.html', {'table': PortraitTable(Portrait.objects.order_by('name'), request=request)})


def downloads(request, shape):
    """A list as a project writes it: a filter, buttons of its own, and nothing that knows of downloads."""
    import django_filters
    from django.contrib.auth.views import redirect_to_login
    from django.shortcuts import render
    from dlux.ribbon import build_ribbon
    from dlux.tests.document_files_app.models import Volume
    from dlux.tests.document_files_app.tables import VolumeTable
    from dlux.utils import get_system_config

    class VolumeFilter(django_filters.FilterSet):
        title = django_filters.CharFilter(lookup_expr='icontains')

        class Meta:
            model = Volume
            fields = ('title',)

    if not request.user.is_authenticated:
        return redirect_to_login(request.path)
    if shape in ('declare', 'forget'):
        # As if the project's table named its downloads, or no longer did.
        VolumeTable.Meta.dlux_downloads = ('excel_page',) if shape == 'declare' else ()
        VolumeTable.Meta.dlux_download_columns = ('number', 'press__rank') if shape == 'declare' else ()
    found = VolumeFilter(request.GET, queryset=Volume.objects.order_by('number'), request=request)
    table = VolumeTable(found.qs, request=request)
    # `?quiet`: a stacked ribbon without buttons, so without the three dots of a phone.
    layout = {**get_system_config(), 'ribbon_layout': 'stacked'} if 'quiet' in request.GET else None
    ribbon = None if shape == 'bare' else build_ribbon(found, request=request, title='Volumes', layout=layout, actions=[] if layout else [
        {'url': '?own=1', 'label': 'Own export', 'icon': 'bi bi-file-earmark-arrow-down', 'css_class': 'btn btn-outline-success'},
        {'url': '?add=1', 'label': 'Add', 'icon': 'bi bi-plus-lg'}])
    other = VolumeTable(Volume.objects.order_by('title'), request=request, prefix='b-') if shape == 'two' else None
    from unittest import mock

    # More records than a file takes, without storing a thousand of them.
    with mock.patch('dlux.utils.table_downloads.MAX_ROWS', 3 if shape == 'many' else 1000):
        return render(request, 'e2e/downloads.html', {'table': table, 'ribbon': ribbon, 'other': other, 'window': shape == 'window'})


def public_language(request, code):
    from django.shortcuts import redirect
    request.session['lang'] = code
    return redirect('/e2e-public/')


@_in_place(template='e2e/downloads.html')
def searching(request):
    """A list with a search box, as a project writes it. `?badges=1` puts its texts into badges, `?action=` names a main button."""
    import django_filters
    import django_tables2
    from django.contrib.auth.views import redirect_to_login
    from django.shortcuts import render
    from dlux.ribbon import build_ribbon
    from dlux.tests.document_files_app.models import Volume
    from dlux.tests.document_files_app.tables import VolumeTable
    from dlux.utils import arabic_search_q, get_system_config

    class VolumeFilter(django_filters.FilterSet):
        keyword = django_filters.CharFilter(method='filter_keyword')
        year = django_filters.ChoiceFilter(field_name='published__year', choices=[(2025, '2025'), (2026, '2026')])
        worth__gte = django_filters.NumberFilter(field_name='worth', lookup_expr='gte')

        class Meta:
            model = Volume
            fields = ()

        def filter_keyword(self, rows, name, value):
            return rows.filter(arabic_search_q(value, ['title', 'press__name']))

    class BadgeTable(VolumeTable):
        press = django_tables2.TemplateColumn('<span class="badge bg-primary">{{ record.press }}</span>')

        class Meta(VolumeTable.Meta):
            pass

    if not request.user.is_authenticated:
        return redirect_to_login(request.path)
    found = VolumeFilter(request.GET, queryset=Volume.objects.order_by('number'), request=request)
    return render(request, 'e2e/downloads.html', {
        'table': (BadgeTable if 'badges' in request.GET else VolumeTable)(found.qs, request=request), 'ribbon': build_ribbon(
            found, request=request, title='Volumes', layout={**get_system_config(), **{key: request.GET[key] for key in (
                'ribbon_layout', 'ribbon_style') if key in request.GET}},
            actions=[{'label': request.GET['action'], 'icon': 'bi bi-plus-lg', 'url': '#new'}] if 'action' in request.GET else None,
            preserve_keys=('ribbon_layout', 'ribbon_style', 'badges', 'action'))})


def searching_loaded(request):
    request.e2e_late = True
    return searching(request)


@_in_place(template='e2e/letters.html')
def letters(request):
    """A long, wide list of a project, for what stays in view while it scrolls (sticky_ribbon.test.mjs).

    `?ribbon_…` sets a key of the layout, `?shape=` draws another page: `two` tables under the ribbon, `again` a second
    ribbon with its table, `bare` no ribbon, `own` a ribbon written by hand, `boxed` the ribbon in boxes of its own,
    `frozen` a first column that stays, `empty` no rows, `many` more buttons than fit, `plain` buttons without filters,
    `framed` a page with a boundary and a bar of its own, tabs under tabs and other kinds of buttons, `beside` a
    second ribbon with buttons only, in the same box as the first. `?box=` is the class of a box around the list."""
    import datetime

    import django_filters
    import django_tables2
    from django.contrib.auth import get_user_model
    from django.shortcuts import render
    from django.urls import reverse
    from dlux.ribbon import build_ribbon, build_ribbon_tabs
    from dlux.tables import DluxTable
    from dlux.translations import get_current_language_code
    from dlux.utils import get_system_config

    say = (lambda en, ar: ar) if get_current_language_code(request) == 'ar' else (lambda en, ar: en)
    shape = request.GET.get('shape', '')
    still = {'th': {'class': 'sticky-col'}, 'td': {'class': 'sticky-col'}} if shape == 'frozen' else {}
    names = {'number': say('Number', 'الرقم'), 'subject': say('Subject', 'الموضوع'), 'sender': say('Sender', 'المرسل'),
             'city': say('City', 'المدينة'), 'sent': say('Sent', 'تاريخ الإرسال'), 'arrived': say('Arrived', 'تاريخ الوصول'),
             'folder': say('Folder', 'المجلد'), 'state': say('State', 'الحالة')}
    Letters = type('Letters', (DluxTable,), {
        **{name: django_tables2.Column(verbose_name=label, attrs=still if name == 'number' else {}) for name, label in names.items()},
        'number': django_tables2.TemplateColumn('<a href="#letter-{{ value }}">{{ value }}</a>', verbose_name=names['number'], attrs=still),
        'Meta': type('Meta', (), {
            'sequence': ('number', '...'), 'dlux_per_page': 50, 'row_attrs': {'id': lambda record: f"letter-{record['number']}"}})})

    class LetterFilter(django_filters.FilterSet):
        keyword = django_filters.CharFilter(field_name='username')
        year = django_filters.ChoiceFilter(field_name='date_joined__year', choices=[(2025, '2025'), (2026, '2026')])
        city = django_filters.ChoiceFilter(method='same', label=names['city'], choices=[('oslo', say('Oslo', 'أوسلو')), ('rome', say('Rome', 'روما'))])
        sent__gte = django_filters.DateFilter(field_name='date_joined', lookup_expr='gte', label=names['sent'])
        sent__lte = django_filters.DateFilter(field_name='date_joined', lookup_expr='lte', label=names['sent'])

        class Meta:
            model = get_user_model()
            fields = []

        def same(self, rows, name, value):
            return rows

    cities = [say('Oslo', 'أوسلو'), say('Rome', 'روما'), say('Lisbon', 'لشبونة')]
    subjects = [say('Answer about the new reading room', 'رد بشأن قاعة القراءة الجديدة'), say('Invitation', 'دعوة'),
                say('Repair of the garden wall', 'إصلاح سور الحديقة')]
    start = datetime.date(2026, 3, 1)
    rows = [] if shape == 'empty' else [
        {'number': number, 'subject': subjects[number % 3], 'sender': say(f'Sender {number % 7}', f'المرسل {number % 7}'), 'city': cities[number % 3],
         'sent': start + datetime.timedelta(number), 'arrived': start + datetime.timedelta(number + 3), 'folder': f'A-{number % 5}',
         'state': say('Open', 'مفتوح') if number % 2 else say('Closed', 'مغلق')} for number in range(1, 81)]
    if request.GET.get('keyword'):
        rows = [row for row in rows if request.GET['keyword'] in str(row['number'])]
    kept = {key: value for key, value in request.GET.items() if key.startswith('ribbon_') or key == 'shape'}
    more = [('Print', 'bi-printer'), ('Send all of them on', 'bi-send'), ('Move to another folder', 'bi-folder'), ('Close all of them', 'bi-check')]

    def ribbon(title, panel_id='dlux-ribbon-advanced', plain=shape == 'plain'):
        strips = [{'param': 'kind', 'sources': [
            {'type': 'all'}, {'type': 'static', 'key': 'in', 'label': say('Incoming', 'الوارد'), 'lookup': {}},
            {'type': 'static', 'key': 'out', 'label': say('Outgoing', 'الصادر'), 'lookup': {}}]}]
        actions = [{'label': say('Add letter', 'إضافة رسالة'), 'icon': 'bi bi-plus-lg', 'url': '#add'},
                   *({'label': label, 'icon': f'bi {icon}', 'url': f'#{icon}', 'css_class': 'btn btn-outline-secondary'}
                     for label, icon in (more if shape == 'many' else more[:1]))]
        if shape == 'framed':
            strips += [
                {'param': 'size', 'relation': 'axis', 'label': 'Size', 'sources': [
                    {'type': 'all'}, {'type': 'static', 'key': 'big', 'label': 'Big', 'lookup': {}}]},
                {'param': 'way', 'relation': 'child', 'sources': [
                    {'type': 'all'}, {'type': 'static', 'key': 'sea', 'label': 'By sea', 'lookup': {}}]}]
            actions = [
                {'html': '<span class="e2e-markup"><button type="button" class="btn btn-secondary">Markup</button></span>'},
                {'label': 'Add', 'icon': 'bi bi-plus-lg', 'attrs': {'data-dynamic-modal': reverse('modal_user')}},
                {'label': 'Send on', 'type': 'submit', 'css_class': 'btn btn-outline-primary', 'attrs': {'form': 'e2e-other'}}]
        return build_ribbon(
            None if plain else LetterFilter(request.GET, queryset=get_user_model().objects.all()), request=request,
            title=title, subtitle=say('What came and what went', 'ما ورد وما صدر'), title_icon='bi bi-envelope', panel_id=panel_id,
            layout={**get_system_config(), **kept}, preserve_keys=tuple(kept), hidden=None if plain else list(kept.items()),
            tabs=[build_ribbon_tabs(strip, model=get_user_model(), request=request) for strip in strips],
            actions=actions)

    title = say('Letters', 'الرسائل')
    return render(request, 'e2e/letters.html', {
        'title': title, 'shape': shape, 'box': request.GET.get('box'), 'table': Letters(rows, request=request), 'ribbon': None if shape in ('bare', 'own') else ribbon(title),
        'other': Letters(rows, request=request, prefix='b-') if shape in ('two', 'again', 'beside') else None,
        'second': ribbon(say('More letters', 'رسائل أخرى'), 'more-advanced', shape == 'beside') if shape in ('again', 'beside') else None})


@_in_place(template='e2e/own_filter.html')
def own_filter(request):
    """A page with a filter form of its own, without a ribbon."""
    from django.shortcuts import render

    return render(request, 'e2e/own_filter.html', {'years': ['2025', '2026']})


def filter_names(request, bar):
    """Every kind of filter in a list's filter bar: `plain`, without a ribbon, or `ribbon`.

    `?short` leaves the common ones only, `?odd` adds the rare ones, `?ribbon_…` sets a key of the layout."""
    import django_filters
    from django import forms
    from django.contrib.auth import get_user_model
    from django.shortcuts import render
    from dlux.ribbon import build_ribbon
    from dlux.translations import get_current_language_code
    from dlux.utils import get_system_config, setup_filter_helper

    say = (lambda en, ar: ar) if get_current_language_code(request) == 'ar' else (lambda en, ar: en)
    states = [('open', say('Open', 'مفتوح')), ('closed', say('Closed', 'مغلق'))]

    class Orders(django_filters.FilterSet):
        keyword = django_filters.CharFilter(field_name='username')
        year = django_filters.ChoiceFilter(method='same', choices=[(2025, '2025'), (2026, '2026')])
        state = django_filters.ChoiceFilter(method='same', label=say('State', 'الحالة'), choices=states)
        paid = django_filters.BooleanFilter(method='same', label=say('Paid', 'مدفوع'))
        city = django_filters.CharFilter(method='same', label=say('City', 'المدينة'))
        sent__gte = django_filters.DateFilter(field_name='date_joined', lookup_expr='gte', label=say('Sent', 'الإرسال'))
        sent__lte = django_filters.DateFilter(field_name='date_joined', lookup_expr='lte', label=say('Sent', 'الإرسال'))
        price = django_filters.RangeFilter(method='same', label=say('Price', 'السعر'))
        shop = django_filters.ChoiceFilter(method='same', label=say('Shop', 'المتجر'), empty_label=None,
                                           choices=[('all', say('All', 'الكل')), ('north', say('North', 'الشمال'))])
        ways = django_filters.MultipleChoiceFilter(method='same', label=say('Ways', 'الطرق'), choices=[
            ('sea', say('By sea', 'بحرا')), ('air', say('By air', 'جوا')), ('road', say('By road', 'برا'))])
        marks = django_filters.MultipleChoiceFilter(method='same', label=say('Marks', 'العلامات'), widget=forms.CheckboxSelectMultiple,
                                                    choices=[('new', say('New', 'جديد')), ('big', say('Big', 'كبير'))])
        mine = django_filters.BooleanFilter(method='same', label=say('Only mine', 'طلباتي فقط'), widget=forms.CheckboxInput)

        class Meta:
            model = get_user_model()
            fields = []

        def same(self, rows, name, value):
            return rows

    class Sure(forms.NullBooleanSelect):
        pass

    class OddOrders(Orders):
        size = django_filters.ChoiceFilter(method='same', label=say('Size', 'الحجم'), widget=forms.RadioSelect,
                                           choices=[('s', say('Small', 'صغير')), ('l', say('Large', 'كبير'))])
        born = django_filters.DateFilter(method='same', label=say('Born', 'الميلاد'), widget=forms.SelectDateWidget)
        sure = django_filters.BooleanFilter(method='same', label=say('Sure', 'مؤكد'), widget=Sure)

    found = (OddOrders if 'odd' in request.GET else Orders)(request.GET or None, queryset=get_user_model().objects.all(), request=request)
    if 'short' in request.GET:
        for name in ('shop', 'ways', 'marks', 'mine'):
            del found.form.fields[name]
    context = {'title': say('Orders', 'الطلبات')}
    if bar == 'plain':
        setup_filter_helper(found, request, preserve_keys=['short'])
        context['filter'] = found
    else:
        layout = {key: value for key, value in request.GET.items() if key.startswith('ribbon_')}
        context['ribbon'] = build_ribbon(found, request=request, title=context['title'], preserve_keys=('short', *layout),
                                         layout={**get_system_config(), **layout})
    return render(request, 'e2e/filter_names.html', context)


urlpatterns = [
    path('e2e-project-scripts/', project_scripts),
    path('e2e-ribbon/', ribbon_strips),
    path('e2e-sortable/', sortable_lists),
    path('e2e-settings-steps/<str:steps>/', settings_steps_page),
    path('e2e-option-units/<str:ids>/', option_units_page),
    path('e2e-pdf/', pdf_pages),
    path('e2e-pdf/<str:part>/', pdf_pages),
    path('e2e/password-earlier/', password_earlier),
    path('e2e-records/manage/', record_manager),
    path('e2e-volumes/', volumes),
    path('e2e-downloads/portraits/', portraits),
    path('e2e-downloads/<str:shape>/', downloads),
    path('e2e-filters/<str:bar>/', filter_names),
    path('e2e-search/', searching),
    path('e2e-letters/', letters),
    path('e2e-own-filter/', own_filter),
    path('e2e-search/loaded/', searching_loaded),
    path('e2e-public/', public_list),
    path('e2e-public/item/<int:item>/', public_item),
    path('e2e-public/cases/', public_cases),
    path('e2e-public/case/<str:name>/', public_case),
    path('e2e-public/nav/<str:links>/', public_nav),
    path('e2e-public/lang/<str:code>/', public_language),
    *sample_routes,
    path('', include('dlux.urls')),
]
if os.environ.get('DLUX_E2E_WEATHER'):
    from django.contrib.auth.decorators import login_required
    from django.shortcuts import render

    @login_required
    def weather_dashboard(request):
        return render(request, 'dlux/weather/e2e_dashboard.html')

    urlpatterns.insert(0, path('weather-dashboard/', weather_dashboard))


def media(request, path, **options):
    """As the proxy of a site sends it: without the stored name in a header."""
    from django.views.static import serve

    response = serve(request, path, **options)
    del response['Content-Disposition']
    return response


urlpatterns += static(settings.MEDIA_URL, view=media, document_root=settings.MEDIA_ROOT)
