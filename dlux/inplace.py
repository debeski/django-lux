"""Which pages may be switched in place, without a full page load.

``DLUX_INPLACE_NAVIGATION`` left unset switches in place wherever that is safe. A site
whose own scripts run on every page has to say that they are ready (``True``), and
``False`` turns it off.

``dlux/base/js/inplace.js`` swaps the page only between two pages listed in
``READY_PAGES``. Their scripts start and stop with their markup
(``DluxDom.component()``); a page whose scripts run once at load cannot be left
in place, because nothing would undo their timers and listeners. So a page also
loses the mark when a project replaced its template or puts its own cards on Options.

A page is ready when the shared scripts that prepare its markup at load do the same
for ``dlux:page-content-loaded``.
"""
import re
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
    'manage_users': 'dlux/users/manage_users.html',
    'user_activity_log': 'dlux/activitylog/activity_log.html',
    'user_profile': 'dlux/users/profile.html',
    'system_backup_page': 'dlux/backup/manage.html',
    'manage_sections': 'dlux/sections/manage_sections.html',
}

TEMPLATE_ROOTS = [Path(__file__).resolve().parent / 'templates']
# What a project adds to every page.
PROJECT_INCLUDES = ('dlux/includes/custom_head.html', 'dlux/includes/custom_scripts.html')
COMMENTS = re.compile(r'{#.*?#}|{%\s*comment\b.*?%}.*?{%\s*endcomment\s*%}|<!--.*?-->', re.S)
# Links and meta tags, and the template tags that cannot bring in a script of their own.
HARMLESS = re.compile(
    r"""{%\s*(?:load|static|dlux_static|url|if|elif|else|endif|with|endwith)\b.*?%}|</?(?:link|meta)\b[^>]*>|\s+""", re.S)


def _adds_only_links(name):
    """Whether a project's include for every page is missing, or holds nothing but links and meta tags."""
    try:
        source = get_template(name).template.source
    except TemplateDoesNotExist:
        return True
    return not HARMLESS.sub('', COMMENTS.sub('', source))


def is_enabled():
    chosen = getattr(settings, 'DLUX_INPLACE_NAVIGATION', None)
    return bool(chosen) if chosen is not None else all(map(_adds_only_links, PROJECT_INCLUDES))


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
    if getattr(template, 'name', None) is None or READY_PAGES.get(getattr(match, 'view_name', None)) != getattr(template, 'name', None):
        return None
    if not request.user.is_authenticated:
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
