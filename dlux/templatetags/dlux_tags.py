import json

from django import template
from django.template.loader import get_template
from django.template import TemplateDoesNotExist
from django.templatetags.static import static as _django_static
from django.http import QueryDict
from django.utils.timesince import timesince
from django.core.serializers.json import DjangoJSONEncoder
from django.utils.html import avoid_wrapping, format_html, json_script, strip_tags
from django.utils.safestring import mark_safe
from django.conf import settings
from ..links import page_address, profile_address as address_of_profile
from ..static_storage import static_revision, with_revision
from ..translations import current_strings, get_strings
from ..navbar import build_navbar_hierarchy_crumbs, build_navbar_route_label_map

register = template.Library()

_JSON_SCRIPT_ESCAPES = {ord('>'): '\\u003E', ord('<'): '\\u003C', ord('&'): '\\u0026'}


@register.filter(is_safe=True)
def json_script_utf8(value, element_id):
    """``json_script`` that keeps non-ASCII text as UTF-8.

    Django's filter writes every non-ASCII character as a six-byte ``\\uXXXX``
    escape, which more than doubles an Arabic strings table. The ``<``, ``>``
    and ``&`` escapes that keep the block from closing early are the same.
    """
    payload = json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False).translate(_JSON_SCRIPT_ESCAPES)
    return format_html(
        '<script id="{}" type="application/json">{}</script>', element_id, mark_safe(payload),
    )


@register.filter
def json_text(value):
    """``value`` as JSON for a ``data-*`` attribute; the template escapes it."""
    return json.dumps(value or [], cls=DjangoJSONEncoder, ensure_ascii=False)


@register.simple_tag
def dlux_static(path):
    """Like ``{% static path %}`` with a ``?v=`` cache buster that changes with
    every release (``dlux.static_storage.static_revision``: the DjangoLux version,
    plus the project version and, in DEBUG, the source file's modification time).

    With ``VersionedStaticFilesStorage`` (set by ``dlux_settings()``) plain
    ``{% static %}`` URLs carry the same ``v`` and this adds nothing; it still
    versions the URLs of a project that keeps another static storage.
    """
    return with_revision(_django_static(path), path)


_ASSET_BUNDLES_CACHE = {}


@register.simple_tag
def dlux_asset_bundles():
    """The on-demand asset bundles (``dlux.lazy_assets``) with versioned URLs,
    for ``#dlux-asset-bundles``. Resolved once per revision outside DEBUG."""
    from ..lazy_assets import asset_bundle_urls

    if settings.DEBUG:
        return asset_bundle_urls(dlux_static)
    revision = static_revision('')
    if revision not in _ASSET_BUNDLES_CACHE:
        _ASSET_BUNDLES_CACHE[revision] = asset_bundle_urls(dlux_static)
    return _ASSET_BUNDLES_CACHE[revision]

class CaptureNode(template.Node):
    """Keeps ``nodelist`` in reach of ``{% extends %}``, which a simple block tag does not."""

    def __init__(self, nodelist, name):
        self.nodelist = nodelist
        self.name = name

    def render(self, context):
        content = self.nodelist.render(context)
        context[self.name] = content if content.strip() else ''
        return ''


@register.tag
def dlux_capture(parser, token):
    """``{% dlux_capture name %}...{% enddlux_capture %}`` stores the rendered content
    under ``name``, empty when it is only whitespace, so a template can wrap a block
    that a page may leave empty."""
    parts = token.split_contents()
    if len(parts) != 2 or not parts[1].isidentifier():
        raise template.TemplateSyntaxError(f"'{parts[0]}' takes one name to store its content under.")
    nodelist = parser.parse(('enddlux_capture',))
    parser.delete_first_token()
    return CaptureNode(nodelist, parts[1])


class PageToolsNode(template.Node):
    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        from ..lazy_assets import page_tools

        content = self.nodelist.render(context)
        context['dlux_page_tools'] = page_tools(content)
        return content


class JoinStylesNode(template.Node):
    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        from ..joined_styles import is_enabled, join_links

        links = self.nodelist.render(context)
        return mark_safe(join_links(links)) if is_enabled() else links


@register.tag
def dlux_join_styles(parser, token):
    """``{% dlux_join_styles %}...{% enddlux_join_styles %}`` around a run of DjangoLux
    stylesheet links makes it one link to all of them (``dlux.joined_styles``)."""
    nodelist = parser.parse(('enddlux_join_styles',))
    parser.delete_first_token()
    return JoinStylesNode(nodelist)


@register.tag
def dlux_page_tools(parser, token):
    """``{% dlux_page_tools %}...{% enddlux_page_tools %}`` prints its content and notes
    in ``dlux_page_tools`` which on-demand bundles that content uses
    (``dlux.lazy_assets.page_tools``), so ``dlux/base.html`` links only those."""
    nodelist = parser.parse(('enddlux_page_tools',))
    parser.delete_first_token()
    return PageToolsNode(nodelist)


class InplacePageNode(template.Node):
    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        from ..inplace import PLACE, is_candidate, judge

        candidate = context['DLUX_INPLACE'] = is_candidate(context)
        page = self.nodelist.render(context)
        if not candidate:
            return page
        state = judge(page, context)
        mark = '' if state is None else format_html(
            '{}<script src="{}" nonce="{}" defer></script>', json_script(state, 'dlux-inplace-page'),
            dlux_static('dlux/base/js/inplace.js'), getattr(context['request'], 'csp_nonce', ''))
        return mark_safe(page.replace(PLACE, mark, 1))


@register.tag
def dlux_inplace_page(parser, token):
    """``{% dlux_inplace_page %}...{% enddlux_inplace_page %}`` around a whole page prints it and,
    where ``{% dlux_inplace_mark %}`` stands, what the page tells ``inplace.js`` (``dlux.inplace``)."""
    nodelist = parser.parse(('enddlux_inplace_page',))
    parser.delete_first_token()
    return InplacePageNode(nodelist)


@register.simple_tag(takes_context=True)
def dlux_inplace_mark(context):
    from ..inplace import PLACE

    return mark_safe(PLACE) if context.get('DLUX_INPLACE') else ''


@register.simple_tag(takes_context=True)
def dlux_account_tabs(context):
    """The tabs above the pages of a person's Options (``dlux.account_tabs``)."""
    from ..account_tabs import account_tabs

    return account_tabs(context.get('request'), context.get('DLUX_STRINGS'))


@register.simple_tag
def profile_address(section=''):
    """The address of the profile, or of one of its sections."""
    return address_of_profile(section)


@register.simple_tag
def dlux_phone_page_scroll():
    """Whether the page itself scrolls on a phone, or ``#mainContent`` as on a wide screen."""
    return bool(getattr(settings, 'DLUX_PHONE_PAGE_SCROLL', True))


@register.inclusion_tag('dlux/base/home_screen.html', takes_context=True)
def dlux_home_screen(context, own='', colour='', linked=True):
    """The links that let a phone put the site on its home screen (``dlux.home_screen``).

    ``own`` is what the project adds to the page's head: a manifest, an icon or a colour of
    its own there takes the place of ours. ``colour`` is the page's theme colour.
    ``linked=False`` gives the colour alone, for pages that strangers see: a proxy may keep
    ``/sys/``, where the manifest and the icons are, to the staff.
    """
    from ..home_screen import links
    from ..utils import get_system_config

    config = context.get('APP_CONFIG') or get_system_config()
    language = context.get('CURRENT_LANG') or config.get('default_language') or 'en'
    found = links(config, language) or {}
    if not linked:
        found = {'colour': found.get('colour')}
    own = str(own)
    return {
        'manifest': '' if 'rel="manifest"' in own else found.get('manifest'),
        'touch_icon': '' if 'apple-touch-icon' in own else found.get('touch_icon'),
        'colour': '' if 'name="theme-color"' in own else colour or found.get('colour'),
        'linked': linked,
        'DLUX_INPLACE': context.get('DLUX_INPLACE'),
    }


@register.simple_tag(takes_context=True)
def dlux_public_shell(context):
    """What ``dlux/public_base.html`` takes from System Settings' public page settings.

    Theme, font and home link come from the settings alone, never from the
    visitor's preferences, so every visitor gets the same page.
    """
    from ..fonts import resolve_font_slug
    from ..system.normalizers import normalize_allowed_fonts
    from ..themes import get_theme_options
    from ..utils import get_system_config, homepage_settings

    config = context.get('APP_CONFIG') or get_system_config()
    public = homepage_settings(config)['public']
    theme_slug = public['theme'] or config.get('default_theme') or ''
    themes = get_theme_options(allowed_themes=[theme_slug]) if theme_slug else []
    language = context.get('CURRENT_LANG') or config.get('default_language') or 'en'
    identity = config.get('identity') if isinstance(config.get('identity'), dict) else {}
    return {
        'public': public,
        'title': public['title'] or identity.get('display_name') or 'DjangoLux',
        'theme': themes[0] if themes else None,
        'font': resolve_font_slug(
            normalize_allowed_fonts(config.get('allowed_fonts')), config.get('default_fonts'), language,
        ),
        'home_url': (public['enabled'] and public['separate_url'] and page_address(public['url'])) or '/',
    }


@register.simple_tag(takes_context=True)
def dlux_timesince(context, value, arg=None):
    """
    Standard timesince but translates units using DLUX_STRINGS.
    Example: 9 hours, 52 minutes -> 9 ساعات و 52 دقيقة
    Usage: {% dlux_timesince user.last_login %}
    """
    if not value:
        return ""
    
    try:
        ts = timesince(value, arg)
    except Exception:
        return ""

    strings = current_strings()
    current_lang = strings.get('lang_code_id', 'en')  # Safe fallback if needed by template tag processing, but mainly current_strings() handles the translation mapping natively now.
    
    # Normalize buffer (replace non-breaking spaces)
    ts = ts.replace('\xa0', ' ')
    
    if ts.startswith('0 '):
        return strings.get('time_just_now', 'Just now')

    # Replacement map (Order matters: plural first)
    replacements = [
        ("minutes", strings.get('duration_minutes', 'minutes')),
        ("minute", strings.get('duration_minute', 'minute')),
        ("hours", strings.get('duration_hours', 'hours')),
        ("hour", strings.get('duration_hour', 'hour')),
        ("days", strings.get('duration_days', 'days')),
        ("day", strings.get('duration_day', 'day')),
        ("weeks", strings.get('duration_weeks', 'weeks')),
        ("week", strings.get('duration_week', 'week')),
        ("months", strings.get('duration_months', 'months')),
        ("month", strings.get('duration_month', 'month')),
        (",", f" {strings.get('duration_and', ',')} " if current_lang == 'ar' else strings.get('duration_and', ', ')),
    ]
    
    for en, localized in replacements:
        ts = ts.replace(en, localized)
        
    return avoid_wrapping(ts)

@register.simple_tag(takes_context=True)
def include_if_exists(context, template_name):
    """
    Include a template if it exists, otherwise do nothing.
    Usage: {% include_if_exists 'path/to/template.html' %}
    """
    try:
        t = get_template(template_name)
        return t.render(context.flatten())
    except TemplateDoesNotExist:
        return ""


@register.simple_tag(takes_context=True)
def include_once(context, template_name):
    """
    Include a template at most once per request, no matter how many places
    invoke it. Used for shared asset partials (e.g. form CSS/JS) that may be
    pulled both globally from base.html and again from form_base.html or the
    dynamic modal — the first render wins, later calls render nothing so the
    same <link>/<script> tags are never emitted twice on one page.
    Usage: {% include_once 'path/to/template.html' %}
    """
    request = context.get("request")
    seen = getattr(request, "_dlux_included_once", None) if request is not None else None
    if seen is None:
        seen = set()
        if request is not None:
            request._dlux_included_once = seen
    if template_name in seen:
        return ""
    seen.add(template_name)
    try:
        t = get_template(template_name)
    except TemplateDoesNotExist:
        return ""
    return t.render(context.flatten())


@register.simple_tag(takes_context=True)
def dlux_option_unit(context, unit, **extra):
    """Draw one unit of the Options page (``dlux.option_units``); its context is built here."""
    drawn = unit.draws_with(context['request'], context.get('DLUX_STRINGS') or get_strings())
    with context.push(**drawn, **extra):
        return get_template(unit.template).template.render(context)


@register.simple_tag(takes_context=True)
def dlux_drawn_units(context, entries, **extra):
    """Those of ``entries`` whose ``unit`` could be drawn, each with its markup as ``drawn``. A project's card can fail."""
    drawn = ({**entry, 'drawn': dlux_option_unit(context, entry['unit'], **extra)} for entry in entries or ())
    return [entry for entry in drawn if entry['drawn'].strip()]


@register.simple_tag(takes_context=True)
def dlux_option_pin(context, ids, title):
    """The icon that pins units to the person's Overview: ``ids`` separated by spaces (``dlux.option_pins``)."""
    from ..option_pins import pin_state

    request, ids = context.get('request'), str(ids).split()
    if not ids or not getattr(getattr(request, 'user', None), 'is_authenticated', False):
        return ''
    with context.push(pin_ids=' '.join(ids), pin_title=title, pin_state=pin_state(request, ids)):
        return get_template('dlux/system/option_pin.html').template.render(context)


@register.simple_tag(takes_context=True)
def dlux_ribbon(context, ribbon=None):
    """Render a list page's ribbon — its title, filters and actions.

    Reads `ribbon` from the context (put there by `dlux.ribbon.RibbonMixin`)
    unless one is passed explicitly.
    """
    from django.template.loader import render_to_string

    ribbon = ribbon if ribbon is not None else context.get('ribbon')
    if ribbon is None:
        return ""
    from ..ribbon.build import with_page_sizes, with_search_line, with_table_sorting

    request = context.get('request')
    tab = next((tab['label'] for tab in context.get('DLUX_ACCOUNT_TABS') or () if tab['current']), None)
    tools = getattr(request, 'dlux_ribbon_tools', None)
    return mark_safe(render_to_string(
        'dlux/ribbon/ribbon.html',
        {'ribbon': with_search_line(with_table_sorting(with_page_sizes(ribbon, request), request), request), 'request': request,
         'words': current_strings(), 'title_in_tab': tab is not None and tab == ribbon.title,
         'in_the_bar': bool(ribbon.title) and str(ribbon.title).strip() == strip_tags(str(context.get('dlux_page_title') or '')).strip(),
         **(tools.places() if tools else {})},
    ))


@register.filter
def dlux_page_items(page):
    """The page numbers under a table: ``number`` (``None`` for a gap), and whether a ``wide``
    screen and a ``phone`` show it. A phone gets five at most, so they fit beside the total."""
    last, here = page.paginator.num_pages, page.number
    wide = {1, last, *range(max(1, here - 2), min(last, here + 2) + 1)}
    if last <= 5:
        phone = set(range(1, last + 1))
    elif here <= 3:
        phone = {1, 2, 3, last}
    elif here >= last - 2:
        phone = {1, last - 2, last - 1, last}
    else:
        phone = {1, here, last}
    items = []
    for number in sorted(wide | phone):
        before = {name: max((n for n in shown if n < number), default=None) for name, shown in (('wide', wide), ('phone', phone))}
        gap = {name: number in shown and before[name] is not None and number - before[name] > 1
               for name, shown in (('wide', wide), ('phone', phone))}
        if any(gap.values()):
            items.append({'number': None, **gap})
        items.append({'number': number, 'wide': number in wide, 'phone': number in phone})
    return items


@register.filter
def dlux_short_word(label):
    """``Add New User`` as ``Add``, for a phone; empty when DjangoLux has no short word for it."""
    first, _space, rest = str(label or '').strip().partition(' ')
    return first if rest and first.casefold() in current_strings().get('short_button_words', '').casefold().split() else ''


@register.filter
def dlux_duration(seconds):
    """Compact localized duration for a number of seconds (``3m 10s``)."""
    from ..utils.backup_progress import format_duration

    return format_duration(seconds)


@register.filter
def dlux_format_duration(template, seconds):
    """Fill ``{duration}`` in a translated string with a compact duration."""
    from ..utils.backup_progress import format_duration

    return str(template or "").replace("{duration}", format_duration(seconds))


@register.filter
def dlux_ribbon_field(form, name):
    """The bound field for `name`, or empty when the form does not have it."""
    if form is None or name not in getattr(form, 'fields', {}):
        return ""
    return form[name]


@register.simple_tag
def dlux_filter_field(field, show_errors=False):
    """How the filter `field` is drawn with its name inside: see `dlux/utils/filter_fields.py`."""
    from ..utils.filter_fields import filter_field

    return filter_field(field, bool(show_errors))


@register.inclusion_tag('dlux/navbar/main.html', takes_context=True)
def dlux_navbar(context):
    request = context.get('request')
    navbar = context.get('navbar') or {}
    app_config = context.get('APP_CONFIG') or {}
    if request is None or not navbar.get('enabled', False):
        return {'navbar_enabled': False}

    hierarchy_crumbs = build_navbar_hierarchy_crumbs(
        request,
        navbar,
        context.get('CURRENT_LANG', 'en'),
        context.get('DLUX_STRINGS') or {},
        runtime_crumbs=context.get('dlux_navbar_crumbs'),
        home_url=(app_config.get('homepage_config') or {}).get('default_url') or '',
    )
    page_crumb = hierarchy_crumbs[-1] if hierarchy_crumbs else {}
    return {
        'navbar_enabled': True,
        'navbar_mode': navbar.get('mode', 'hierarchy'),
        'navbar_crumbs': hierarchy_crumbs,
        'navbar_hierarchy_crumbs': hierarchy_crumbs,
        'navbar_route_labels': build_navbar_route_label_map(context.get('CURRENT_LANG', 'en')),
        'navbar_current_label': page_crumb.get('label', ''),
        'navbar_current_path': getattr(request, 'path', ''),
        'DLUX_STRINGS': context.get('DLUX_STRINGS') or {},
    }


@register.simple_tag(takes_context=True)
def dlux_bottom_bar(context):
    """
    The bar at the bottom of a phone's screen for who is signed in, or None (docs/bottom-bar.md).
    Usage, before the titlebar and the sidebar: {% dlux_bottom_bar as bar %}
    """
    from ..bottom_bar import bottom_bar_for

    return bottom_bar_for(context)


@register.simple_tag(takes_context=True)
def dlux_menu_badge(context, entry, menu):
    """
    The number or dot a project registered for a menu entry or page name (dlux/menu_badges.py), or nothing.
    Usage: {% dlux_menu_badge entry 'sidebar' as badge %}
    """
    from ..menu_badges import menu_badge_for

    return menu_badge_for(
        entry, context.get('request'), context.get('DLUX_STRINGS') or {}, menu,
        count_unread=bool(context.get('sidebar_notification_badges_enabled')))


@register.simple_tag(takes_context=True)
def dlux_querystring(context, key, value):
    """
    Return the current request querystring with one dynamic key updated.
    Usage: {% dlux_querystring table.prefixed_page_field 3 %}
    """
    request = context.get('request')
    if request is not None:
        querydict = request.GET.copy()
    else:
        querydict = QueryDict('', mutable=True)

    key = str(key or '').strip()
    if not key:
        encoded = querydict.urlencode()
        return f'?{encoded}' if encoded else ''

    if value in (None, ''):
        querydict.pop(key, None)
    else:
        querydict[key] = value

    encoded = querydict.urlencode()
    return f'?{encoded}' if encoded else ''


@register.simple_tag(takes_context=True)
def dlux_table_downloads(context, table):
    """The Download button of a list, with what the reader may take from it; nothing on most lists."""
    from ..utils.page_tables import table_key, table_name
    from ..utils.table_downloads import offered_mark, page_offers

    request = context.get('request') or getattr(table, 'request', None)
    if getattr(request, 'dlux_download', None):
        return offered_mark(request, table)
    offers = page_offers(request, table) if request is not None else []
    if not offers:
        return ''
    return get_template('dlux/tables/_downloads.html').render({
        'offers': offers, 'key': table_key(request, table), 'name': table_name(request, table),
        'DLUX_STRINGS': context.get('DLUX_STRINGS') or get_strings(),
    }, request)


@register.simple_tag(takes_context=True)
def dlux_table_tools(context, table, bar=False):
    """What a table brings for the ribbon above it: Download, and Arrange columns. ``bar`` puts them into a row of their own."""
    from ..utils.page_tables import columns_name, table_key

    request = context.get('request') or getattr(table, 'request', None)
    tools = {}
    downloads = dlux_table_downloads(context, table)
    if downloads:
        tools[f'download {table_key(request, table)}'] = downloads
    if getattr(table, 'dlux_user_columns_url', ''):
        with context.push(table=table, table_name=columns_name(request, table)):
            tools[f'columns {table.dlux_user_columns_key}'] = get_template('dlux/tables/_columns_launch.html').template.render(context)
    if not tools:
        return ''
    html = mark_safe(''.join(tools.values()))
    if bar:
        html = format_html('<div class="dlux-table-tools" data-dlux-table-tools>{}</div>', html)
    noted = getattr(request, 'dlux_ribbon_tools', None)
    return noted.marked(tools, html) if noted and noted.has_ribbon else html


@register.simple_tag(takes_context=True)
def dlux_sort_header(context, table, column):
    """
    What the header of a sortable column shows and says, and its link: page 1 in the order that a press leads to.
    Usage: {% dlux_sort_header table column as sort %}
    """
    from ..utils.table_order import header_sorting

    request = context.get('request')
    query = request.GET.copy() if request is not None else QueryDict('', mutable=True)
    asked = any(query.getlist(table.prefixed_order_by_field))
    alias, first, goes = header_sorting(table, column, asked)
    text, fallback = (
        ('table_order_default', 'Back to the default sorting') if not goes
        else ('table_order_down', 'Sort descending') if goes.startswith('-')
        else ('table_order_up', 'Sort ascending'))
    query.pop(table.prefixed_page_field, None)
    query.pop(table.prefixed_order_by_field, None)
    if goes:
        query[table.prefixed_order_by_field] = goes
    return {
        # An empty address would be the one that is open, with its sorting.
        'url': f'?{query.urlencode()}',
        'direction': ('desc' if alias.startswith('-') else 'asc') if alias else '',
        'first': first,
        'hint': (context.get('DLUX_STRINGS') or {}).get(text) or fallback,
    }


class _SearchGroup:
    """What a search has to say of one row; '' and nothing drawn for a record with every word."""

    def __init__(self, opens, missing, strings, column=''):
        self.missing, self.column = missing, column
        self.heading = (strings.get('search_missing_one') or 'Missing one word') if opens else ''
        before, _word, after = (strings.get('search_without') or 'without: {word}').partition('{word}')
        self.note = format_html('<span class="dlux-search-without">{}<bdi>{}</bdi>{}</span>', before, missing, after) if missing else ''

    def __html__(self):
        heading = format_html('<div class="dlux-search-group" role="heading" aria-level="2">{}</div>', self.heading) if self.heading else ''
        return format_html('{}{}', heading, self.note)

    __str__ = __html__


@register.simple_tag(takes_context=True)
def dlux_search_marks(context, table):
    """What a search looked for in the rows of `table`, for tables/js/search_marks.js, or ''."""
    from ..utils.word_search import mark_patterns

    note = _search_of(context, table)
    patterns = mark_patterns(note) if note else None
    return json.dumps(patterns, ensure_ascii=False) if patterns else ''


def _search_of(context, table):
    """How the rows of `table` were searched, or None."""
    from ..utils.page_tables import carries_conditions, went_through

    request = context.get('request') or getattr(table, 'request', None)
    if getattr(table._meta, 'model', None) is None:
        return None
    for filterset in getattr(request, 'dlux_filtersets', ()):
        note = getattr(filterset, 'dlux_search', None)
        if (note and note.text and went_through(request, table, filterset)
                and carries_conditions(table, filterset) is not False):
            return note
    return None


@register.simple_tag(takes_context=True)
def dlux_search_words_url(context, table):
    """The address that searches for each word by itself, where `table` was searched for the exact text of several; else ''."""
    from ..utils.word_search import PARAMETER, WORDS, searched_exactly

    note, request = _search_of(context, table), context.get('request')
    if not note or request is None or not searched_exactly(note):
        return ''
    query = request.GET.copy()
    query.pop(table.prefixed_page_field, None)
    query[PARAMETER] = WORDS
    return f'?{query.urlencode()}'


@register.simple_tag(takes_context=True)
def dlux_search_group(context, table, row):
    """
    After the records with every word of a search come those that miss one: the heading before the first of them
    on the page, and which word a row misses. Draws both, or gives `heading`, `missing` and `note`.
    `column` names the column with room for the note.
    Usage: {% dlux_search_group table row %} or {% dlux_search_group table row as near %}
    """
    from ..utils.word_search import near_row

    opens, missing = near_row(table, row)
    return _SearchGroup(opens, missing, context.get('DLUX_STRINGS') or {}, _note_column(table) if missing else '')


def _note_column(table):
    """The first column with a heading in words. One without holds a box, a picture or a button."""
    from django_tables2 import CheckBoxColumn

    from ..utils.table_downloads import column_heading

    if not hasattr(table, '_dlux_note_column'):
        shown = list(table.columns.itervisible())
        wide = [column for column in shown if column.name != 'dlux_row_actions' and not isinstance(column.column, CheckBoxColumn)
                and any(map(str.isalpha, column_heading(column, {})))]
        table._dlux_note_column = (wide or shown)[0].name
    return table._dlux_note_column


@register.simple_tag(takes_context=True)
def dlux_querystring_multi(context, *args):
    """
    Return the current request querystring with multiple dynamic keys updated.
    Usage: {% dlux_querystring_multi table.prefixed_page_field '' table.dlux_per_page_field 50 %}
    """
    request = context.get('request')
    if request is not None:
        querydict = request.GET.copy()
    else:
        querydict = QueryDict('', mutable=True)

    pair_count = len(args) - (len(args) % 2)
    for index in range(0, pair_count, 2):
        key = str(args[index] or '').strip()
        value = args[index + 1]
        if not key:
            continue
        if value in (None, ''):
            querydict.pop(key, None)
        else:
            querydict[key] = value

    encoded = querydict.urlencode()
    return f'?{encoded}' if encoded else ''


@register.filter
def get_item(dictionary, key):
    """
    Template filter to get an item from a dictionary by key.
    Usage: {{ my_dict|get_item:my_key }}
    """
    if not isinstance(dictionary, dict):
        return None
    return dictionary.get(key)


@register.inclusion_tag('dlux/activitylog/audit_trail.html', takes_context=True)
def dlux_audit_trail(context, instance):
    """Render the audit trail (created/updated/deleted by/at) for a model
    instance, gated by the show_audit_fields setting + the view_audit_fields
    permission. Renders nothing unless the viewer is permitted. The deleted-by
    line additionally requires the superadmin soft-delete gate. Drop it into any
    detail template: ``{% dlux_audit_trail object %}``.
    """
    from ..utils.authorization import hidden_fields
    from ..utils.authorization import audit_fields_visible, soft_deleted_visible

    request = context.get('request')
    user = getattr(request, 'user', None)
    visible = bool(instance is not None and audit_fields_visible(user))
    return {
        'instance': instance,
        'visible': visible,
        'show_deleted': visible and soft_deleted_visible(user),
        'hidden': hidden_fields(user, type(instance)) if visible else (),
        'DLUX_STRINGS': context.get('DLUX_STRINGS') or get_strings(),
    }


class _WrapperNode(template.Node):
    """Renders a wrapper around its block content from a template partial.

    The partial receives the rendered inner HTML as ``content`` plus whatever
    keyword arguments the tag was given, so a wrapper stays editable as markup
    instead of being built by string concatenation in Python.
    """

    def __init__(self, nodelist, template_name, kwargs):
        self.nodelist = nodelist
        self.template_name = template_name
        self.kwargs = kwargs
        self._template = None

    def render(self, context):
        resolved = {key: value.resolve(context) for key, value in self.kwargs.items()}
        resolved['content'] = mark_safe(self.nodelist.render(context))

        # Render into the *current* context, exactly as {% include %} does.
        #
        # The obvious `get_template(name).render(resolved, request)` builds a new
        # RequestContext, which re-runs every context processor — so a page with
        # 13 wrapped cards ran `dlux_context` (and its config/font lookups) 13
        # extra times. Pushing onto the existing context keeps the outer
        # variables visible to the partial and costs nothing.
        if self._template is None:
            self._template = get_template(self.template_name).template
        with context.push(**resolved):
            return self._template.render(context)


def _wrapper_tag(name, template_name):
    """Register ``{% name key=value %}...{% endname %}`` for a wrapper partial."""

    def compile_wrapper(parser, token):
        bits = token.split_contents()[1:]
        kwargs = {}
        for bit in bits:
            if '=' not in bit:
                raise template.TemplateSyntaxError(
                    f"{name} takes keyword arguments only, got '{bit}'")
            key, value = bit.split('=', 1)
            kwargs[key] = parser.compile_filter(value)
        nodelist = parser.parse((f'end{name}',))
        parser.delete_first_token()
        return _WrapperNode(nodelist, template_name, kwargs)

    register.tag(name, compile_wrapper)


_wrapper_tag('dlux_table_shell', 'dlux/tables/shell.html')
_wrapper_tag('dlux_card', 'dlux/base/card.html')
_wrapper_tag('dlux_alert', 'dlux/notifications/alert.html')
_wrapper_tag('dlux_option_card', 'dlux/system/option_card.html')
_wrapper_tag('dlux_option_row', 'dlux/system/option_row.html')
