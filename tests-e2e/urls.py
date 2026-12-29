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


def public_language(request, code):
    from django.shortcuts import redirect
    request.session['lang'] = code
    return redirect('/e2e-public/')


urlpatterns = [
    path('e2e-project-scripts/', project_scripts),
    path('e2e-ribbon/', ribbon_strips),
    path('e2e/password-earlier/', password_earlier),
    path('e2e-records/manage/', record_manager),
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
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
