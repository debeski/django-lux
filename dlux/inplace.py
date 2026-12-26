"""Which pages may be switched in place, without a full page load.

``DLUX_INPLACE_NAVIGATION`` left unset switches in place wherever that is safe. A site
whose own scripts run on every page has to say that they are ready (``True``), and
``False`` turns it off.

``dlux/base/js/inplace.js`` swaps the page only between two pages listed in
``READY_PAGES`` or marked by a project with ``inplace_page``. Their scripts start and stop with their markup
(``DluxDom.component()``); a page whose scripts run once at load cannot be left
in place, because nothing would undo their timers and listeners. So a page also
loses the mark when a project replaced its template or puts its own cards on Options.

A page is ready when the shared scripts that prepare its markup at load do the same
for ``dlux:page-content-loaded``.
"""
import re
from functools import lru_cache
from pathlib import Path

from django.conf import settings
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.template.loader_tags import ExtendsNode
from django.urls import NoReverseMatch, get_resolver, get_script_prefix, get_urlconf, reverse
from django.urls.resolvers import LocalePrefixPattern, RoutePattern
from django.utils.translation import get_language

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


def inplace_page(view=None, template=None):
    """Mark a project's own page as ready to be switched in place.

    A class-based view with a ``template_name`` takes it bare; any other view names the
    template it renders, ``@inplace_page(template='shop/item.html')``. A project answers for
    the page's scripts: ``docs/developer-guide.md``, "A project's own pages".
    """
    if view is None:
        return lambda marked: inplace_page(marked, template)
    template = template or getattr(getattr(view, 'view_class', view), 'template_name', None)
    if not isinstance(template, str):
        raise TypeError("inplace_page: name the template the view renders, template='app/page.html'.")
    view.dlux_inplace_template = template
    return view


def marked_template(view):
    """The template of a page that ``inplace_page`` marked, or ``None``."""
    mark = getattr(view, 'dlux_inplace_template', None)
    # From the class itself: a class made from a marked one renders another template.
    return mark or vars(getattr(view, 'view_class', object)).get('dlux_inplace_template')


def _addresses(patterns, before=''):
    """``(address, view)`` of every ``path()``, in the order in which they are tried."""
    for entry in patterns:
        route = entry.pattern
        if not isinstance(route, RoutePattern):
            # A regular expression or a language prefix may say anything; such a page loads.
            if isinstance(route, LocalePrefixPattern) or str(route) not in ('', '^'):
                continue
            here = before
        else:
            here = before + route.regex.pattern.removeprefix('^').removesuffix(r'\Z').removesuffix('$')
        if hasattr(entry, 'url_patterns'):
            yield from _addresses(entry.url_patterns, here)
        else:
            yield re.sub(r'\(\?P<\w+>', '(?:', here), entry.callback


def _examples(address):
    """Addresses that ``address`` stands for, with a number and with a letter for its arguments."""
    for value in '1a':
        example = re.sub(r'\(\?:[^()]*\)', value, address)
        if re.fullmatch(address, plain := re.sub(r'\\(.)', r'\1', example)):
            yield plain


def _marked(patterns):
    """The marked pages, each without the addresses that an unmarked page before it takes."""
    others = []
    for address, view in _addresses(patterns):
        if marked_template(view):
            taken = [other for other, examples in others if any(re.fullmatch(address, example) for example in examples)]
            yield ''.join(f'(?!{other}$)' for other in taken) + address, view
        else:
            others.append((address, tuple(_examples(address))))


@lru_cache(maxsize=None)
def _marked_in(urlconf, language):
    # A translated address is another one in each language.
    return tuple(_marked(get_resolver(urlconf).url_patterns))


def marked_pages():
    """``(address, view)`` of every marked page; the address as a pattern a browser reads too."""
    return _marked_in(get_urlconf() or settings.ROOT_URLCONF, get_language())


def page_state(context):
    """What the page tells ``inplace.js``, or ``None`` when it takes no part.

    ``paths`` are the addresses worth asking for in place, ``patterns`` those of a
    project's marked pages. Any other link is a full load from the start, so no page is
    rendered twice.
    """
    request = context.get('request')
    if request is None or not is_enabled():
        return None
    match = getattr(request, 'resolver_match', None)
    template = getattr(getattr(context, 'template', None), 'name', None)
    if match is None or template is None:
        return None
    ours = READY_PAGES.get(match.view_name) == template
    if not ours and marked_template(match.func) != template:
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
    if ours and match.view_name not in paths:
        return None
    prefix = re.escape(get_script_prefix())
    return {
        'paths': sorted(paths.values()),
        'patterns': [f'^{prefix}{address}$' for address, _view in marked_pages()],
    }
