"""Which pages are switched in place, without a full page load.

The administrator chooses in System Settings > Components:

=========  ==================================================================================
Automatic  DjangoLux's own pages (``READY_PAGES``), and every page of the project whose scripts
           surely keep working (``dlux.inplace_scripts``) or that ``inplace_page`` marks.
On         Every page that can be switched.
Off        None.
=========  ==================================================================================

``dlux/base.html`` is drawn first and judged after that, by the scripts that are really in it.
What was found is kept in the cache, so a link to that page is asked for in place from then on;
until then it is an ordinary load. A page holds the mark (``PAGE_DATA`` in
``dlux/base/js/inplace.js``) only when it may be left in place.

No page can be switched that holds an inline script, a ``<style>`` or a script from another
site: the browser would not run it. A page of DjangoLux that is not in ``READY_PAGES`` loads.
"""
import re
from functools import lru_cache
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.urls import NoReverseMatch, get_resolver, get_script_prefix, get_urlconf, reverse
from django.urls.resolvers import LocalePrefixPattern, RoutePattern
from django.utils.translation import get_language

from . import __version__
from .inplace_scripts import STYLE, file_of, keeps_working, scripts_in

# URL name -> the template its view renders. Pages without URL arguments only.
READY_PAGES = {
    'account_overview': 'dlux/users/overview.html',
    'options_view': 'dlux/system/options.html',
    'reports_overview': 'dlux/reports/overview.html',
    'manage_users': 'dlux/users/manage_users.html',
    'user_activity_log': 'dlux/activitylog/activity_log.html',
    'user_profile': 'dlux/users/profile.html',
    'system_backup_page': 'dlux/backup/manage.html',
    'manage_sections': 'dlux/sections/manage_sections.html',
}

PLACE = '<!--dlux-inplace-page-->'
PAGES_KEY = f'dlux:inplace:pages:{__version__}:'


def mode():
    """``'auto'``, ``'on'`` or ``'off'``. ``DLUX_INPLACE_NAVIGATION = False`` is the project's Off."""
    from .utils import get_system_config

    chosen = get_system_config().get('inplace_navigation')
    if chosen in ('on', 'off'):
        return chosen
    return 'off' if getattr(settings, 'DLUX_INPLACE_NAVIGATION', None) is False else 'auto'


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


def _addresses(patterns, before='', route_before=''):
    """``(address, view, route)`` of every ``path()``, in the order in which they are tried."""
    for entry in patterns:
        route = entry.pattern
        if not isinstance(route, RoutePattern):
            # A regular expression or a language prefix may say anything; such a page loads.
            if isinstance(route, LocalePrefixPattern) or str(route) not in ('', '^'):
                continue
            here = before
        else:
            here = before + route.regex.pattern.removeprefix('^').removesuffix(r'\Z').removesuffix('$')
        # As ResolverMatch.route joins it.
        whole = route_before + str(route).removeprefix('^') if route_before else str(route)
        if hasattr(entry, 'url_patterns'):
            yield from _addresses(entry.url_patterns, here, whole)
        else:
            yield re.sub(r'\(\?P<\w+>', '(?:', here), entry.callback, whole


def _examples(address):
    """Addresses that ``address`` stands for, with a number and with a letter for its arguments."""
    for value in '1a':
        example = re.sub(r'\(\?:[^()]*\)', value, address)
        if re.fullmatch(address, plain := re.sub(r'\\(.)', r'\1', example)):
            yield plain


def _ready(patterns, known):
    """The project's ready pages, each without the addresses that another page before it takes."""
    others = []
    for address, view, route in _addresses(patterns):
        if marked_template(view) or route in known:
            taken = [other for other, examples in others if any(re.fullmatch(address, example) for example in examples)]
            yield ''.join(f'(?!{other}$)' for other in taken) + address, view
        else:
            others.append((address, tuple(_examples(address))))


@lru_cache(maxsize=16)
def _ready_in(urlconf, language, known):
    # A translated address is another one in each language.
    return tuple(_ready(get_resolver(urlconf).url_patterns, known))


def ready_pages(known=frozenset()):
    """``(address, view)`` of the project's pages that are marked or whose route is in ``known``.
    The address is a pattern that a browser reads too."""
    return _ready_in(get_urlconf() or settings.ROOT_URLCONF, get_language(), known)


@lru_cache(maxsize=1)
def _own_views():
    """Every view of ``dlux.urls``."""
    def views(patterns):
        for entry in patterns:
            if hasattr(entry, 'url_patterns'):
                yield from views(entry.url_patterns)
            else:
                yield entry.callback
    return frozenset(views(get_resolver('dlux.urls').url_patterns))


def is_candidate(context):
    """Whether the page being drawn may take part, before its scripts are known."""
    request = context.get('request')
    match = getattr(request, 'resolver_match', None)
    template = getattr(getattr(context, 'template', None), 'name', None)
    if match is None or template is None or not request.user.is_authenticated or mode() == 'off':
        return False
    return READY_PAGES.get(match.view_name) == template or match.func not in _own_views()


def _can_be_switched(html, scripts, request):
    """Whether the browser may run everything in the page after a switch (``readable`` in ``inplace.js``)."""
    return 'id="mainContent"' in html and not STYLE.search(html) and all(
        src and urlsplit(src).netloc in ('', request.get_host()) for src in scripts)


def _is_ready(html, context):
    request = context['request']
    match = request.resolver_match
    scripts = scripts_in(html)
    if not _can_be_switched(html, scripts, request):
        return False
    if mode() == 'on' or marked_template(match.func) == context.template.name:
        return True
    judged = set(scripts) - {context.get('DLUX_STRINGS_URL')}
    if match.view_name in READY_PAGES:
        # What the project adds to every page has no part of ours to set up.
        judged -= set(scripts_in(f"{context.get('dlux_project_head', '')}{context.get('dlux_project_scripts', '')}"))
    names = {file_of(src) for src in judged}
    return all(name and keeps_working(name) for name in names)


def judge(html, context):
    """What the finished page tells ``inplace.js``, or ``None`` when it takes no part.

    ``paths`` are DjangoLux's addresses worth asking for in place, ``patterns`` those of the
    project. Any other link is a full load from the start, so no page is drawn twice. ``part``
    names what of an address with several parts is shown: another part counts as another page.
    """
    request = context['request']
    match = request.resolver_match
    own = match.view_name if match.view_name in READY_PAGES else None
    ready = _is_ready(html, context)
    key = PAGES_KEY + mode()
    pages = cache.get(key) or {}
    page = own or match.route
    # One of ours is taken for ready until a card or a template of the project says otherwise.
    if request.method == 'GET' and pages.get(page, bool(own)) != ready:
        pages = {**pages, page: ready}
        cache.set(key, pages, None)
    if not ready:
        return None
    paths = []
    for url_name in READY_PAGES:
        if pages.get(url_name, True):
            try:
                paths.append(reverse(url_name))
            except NoReverseMatch:
                continue
    known = frozenset(name for name, fine in pages.items() if fine and name not in READY_PAGES)
    prefix = re.escape(get_script_prefix())
    state = {
        'paths': sorted(paths),
        'patterns': [f'^{prefix}{address}$' for address, _view in ready_pages(known)],
    }
    if part := context.get('dlux_page_part'):
        state['part'] = part
    return state
