"""Which pages may be switched in place, without a full page load.

Private to DjangoLux: ``DLUX_INPLACE_NAVIGATION`` is off by default and nothing
here is an interface for projects.

``dlux/base/js/inplace.js`` swaps the page only between two pages listed in
``READY_PAGES``. Their scripts start and stop with their markup
(``DluxDom.component()``); a page whose scripts run once at load cannot be left
in place, because nothing would undo their timers and listeners. So a page also
loses the mark when a project replaced its template, adds its own scripts to every
page, or puts its own cards on Options.

A page is ready when the shared scripts that prepare its markup at load do the same
for ``dlux:page-content-loaded``.
"""
from pathlib import Path

from django.conf import settings
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.template.loader_tags import ExtendsNode
from django.urls import NoReverseMatch, reverse

from .options import has_cards

# URL name -> the template its view renders. Pages without URL arguments only.
READY_PAGES = {
    'options_view': 'dlux/system/options.html',
    'reports_overview': 'dlux/reports/overview.html',
}

TEMPLATE_ROOTS = [Path(__file__).resolve().parent / 'templates']
PROJECT_INCLUDES = ('dlux/includes/custom_head.html', 'dlux/includes/custom_scripts.html')


def is_enabled():
    return bool(getattr(settings, 'DLUX_INPLACE_NAVIGATION', False))


def _exists(name):
    try:
        get_template(name)
    except TemplateDoesNotExist:
        return False
    return True


def _is_ours(name):
    """Whether ``name`` and every template it extends come from DjangoLux."""
    while name:
        try:
            template = get_template(name).template
        except TemplateDoesNotExist:
            return False
        origin = Path(template.origin.name).resolve()
        if not any(origin.is_relative_to(root) for root in TEMPLATE_ROOTS):
            return False
        parent = next((node for node in template.nodelist if isinstance(node, ExtendsNode)), None)
        if parent is None:
            return True
        name = parent.parent_name.var
        if not isinstance(name, str):
            return False
    return False


def page_state(context):
    """What the page tells ``inplace.js``, or ``None`` when it takes no part.

    ``paths`` are the addresses worth asking for in place. Any other link is a
    full load from the start, so no page is rendered twice.
    """
    request = context.get('request')
    if request is None or not is_enabled():
        return None
    match = getattr(request, 'resolver_match', None)
    template = getattr(context, 'template', None)
    if match is None or template is None or READY_PAGES.get(match.view_name) != template.name:
        return None
    if not request.user.is_authenticated or any(_exists(name) for name in PROJECT_INCLUDES):
        return None
    paths = {}
    for url_name, template_name in READY_PAGES.items():
        if not _is_ours(template_name) or (url_name == 'options_view' and has_cards()):
            continue
        try:
            paths[url_name] = reverse(url_name)
        except NoReverseMatch:
            continue
    if match.view_name not in paths:
        return None
    return {'paths': sorted(paths.values())}
