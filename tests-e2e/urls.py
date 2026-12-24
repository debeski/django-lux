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
