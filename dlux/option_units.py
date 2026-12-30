"""The settings and actions of the Options page as units a page can draw one by one.

A unit is the smallest thing a person can use alone: one accessibility switch, the theme
picker, the window of one settings step. It names its template, the texts and icon it is
announced with, who may see it, and the files and windows it does not work without.
Its context is built when ``{% dlux_option_unit unit %}`` draws it, never before, so a
page pays for the units it shows.

    units = visible_units(request)                  # id -> unit, only what the person may see
    needs = needs_of(units.values())                # each file and window once

An id starts with its kind: ``option:`` a personal setting, ``action:`` a window or
command of the administrator, ``step:`` a settings step, ``settings:`` and
``settings-group:`` a project's settings, ``card:`` a project's own card. An id grants
nothing: ``visible_units()`` asks again for each request.

A unit stands on a page at most once, because its fields have ids of their own.
"""
from dataclasses import dataclass, fields
from typing import Any, Callable

from django.forms.utils import flatatt
from django.urls import reverse

from . import options
from .second_labels import suggestions_offered
from .system.constants import SETUP_STEPS
from .utils import (
    get_system_config,
    normalize_navbar_config,
    normalize_sidebar_behavior,
    scanlink_enabled,
    user_home_override_enabled,
)
from .utils.authorization import sidebar_shown_to, user_matches_permission_token
from .utils.config import font_choice_offered, language_choice_offered, theme_picker_places

OPTIONS_CSS = 'dlux/system/css/options.css'
OPTIONS_COMPACT_CSS = 'dlux/system/css/options_compact.css'
SETTINGS_CSS = 'dlux/setup/css/main.css'
UNITS_JS = 'dlux/system/js/option_units.js'
OPTIONS_JS = 'dlux/system/js/options.js'
ADMIN_JS = 'dlux/system/js/admin_panel.js'
NOTES_JS = 'dlux/system/js/release_notes.js'
NOTES_WINDOW = 'dlux/system/release_notes_modal.html'


@dataclass(frozen=True)
class Needs:
    """What a part of a page does not work without. ``a + b`` holds each name once, in order.

    ``settings_styles`` go into the block of that name, ahead of the theme; ``styles`` into
    ``extra_head``, after it. ``windows`` are templates of dialogs.
    """

    settings_styles: tuple = ()
    styles: tuple = ()
    scripts: tuple = ()
    windows: tuple = ()

    def _join(self, merge):
        return Needs(**{part.name: tuple(merge(part.name)) for part in fields(self)})

    def __add__(self, other):
        return self._join(lambda part: dict.fromkeys(getattr(self, part) + getattr(other, part)))

    def __sub__(self, other):
        return self._join(lambda part: [name for name in getattr(self, part) if name not in getattr(other, part)])


def needs_of(units):
    return sum((unit.needs for unit in units), Needs())


def _everybody(request):
    return True


def _superuser(request):
    return user_matches_permission_token(request.user, 'is_superuser')


@dataclass(frozen=True)
class OptionUnit:
    id: str
    template: str
    icon: str
    # The Options card it stands in.
    card: str = ''
    # Names of texts; a project's own words come as `title` and `description`.
    title_key: str = ''
    description_key: str = ''
    title: str = ''
    description: str = ''
    needs: Needs = Needs()
    shown: Callable = _everybody
    # A dict, or callable(request, strings, title) -> dict.
    context: Any = None
    # Whether a person can pin it to their Overview (dlux.option_pins).
    pinnable: bool = True

    @property
    def kind(self):
        """The first word of the id: ``option``, ``action``, ``step``, ``settings``, ``settings-group`` or ``card``."""
        return self.id.partition(':')[0]

    def draws_with(self, request, strings):
        """The template context: the unit, its texts, and what its own ``context`` gives."""
        title = strings.get(self.title_key, self.title)
        own = self.context(request, strings, title) if callable(self.context) else self.context
        return {
            'option_unit': self,
            'option_title': title,
            'option_description': strings.get(self.description_key, self.description),
            **(own or {}),
        }


def _personal(slug, icon, title_key, description_key='', *, template=None, settings_styles=(), scripts=(UNITS_JS,), windows=(), **rest):
    return OptionUnit(
        id=f'option:{slug}', card=slug.partition('.')[0], icon=icon, title_key=title_key, description_key=description_key,
        template=template or f'dlux/system/units/{slug.replace("-", "_")}.html',
        needs=Needs(settings_styles, (OPTIONS_CSS,), scripts, windows), **rest,
    )


def _accessibility(mode, icon):
    name = mode.replace('-', '_')
    return _personal(f'accessibility.{mode}', icon, name, template='dlux/system/units/accessibility.html',
                     context={'mode': mode, 'mode_name': name})


def _assist(row, preference, element_id, **rest):
    def texts(request, strings, title):
        return {
            'preference': preference, 'element_id': element_id,
            'enabled_message': strings.get(f'assist_{row}_on', ''),
            'disabled_message': strings.get(f'assist_{row}_off', ''),
        }

    return _personal(f'autofill.{row}', 'bi-magic', f'assist_{row}_label', f'assist_{row}_desc',
                     template='dlux/system/units/assist.html', context=texts, **rest)


def _landing_pages(request, strings, title):
    from .discovery import build_user_home_url_options
    from .translations import get_current_language_code
    from .utils import resolve_assigned_home_url

    pages = build_user_home_url_options(request.user, lang_code=get_current_language_code(request))
    assigned = resolve_assigned_home_url(request.user)
    chosen = (getattr(getattr(request.user, 'profile', None), 'preferences', None) or {}).get('user_home_url', '')
    return {
        # A page the person chose and may not open any more.
        'lost_home_url': '' if chosen in {page['value'] for page in pages} else chosen,
        'user_home_url_options': pages,
        'assigned_home_url_option': next((page for page in pages if page['value'] == assigned), None),
    }


def _theme_choice(request):
    config = get_system_config()
    sidebar = normalize_sidebar_behavior(config.get('sidebar', {}))
    return theme_picker_places(config, sidebar, sidebar_shown_to(request.user, sidebar))['options']


def _navbar_choice(request):
    navbar = normalize_navbar_config(get_system_config().get('navbar', {}))
    return bool(navbar.get('enabled') and navbar.get('allow_user_mode_override'))


def _sidebar_choice(request):
    sidebar = normalize_sidebar_behavior(get_system_config().get('sidebar', {}))
    return sidebar_shown_to(request.user, sidebar) and sidebar.get('allow_user_density', True)


PERSONAL_UNITS = (
    _accessibility('high-contrast', 'bi-circle-half'),
    _accessibility('grayscale', 'bi-droplet-half'),
    _accessibility('invert', 'bi-yin-yang'),
    _accessibility('large-text', 'bi-zoom-in'),
    _accessibility('no-animations', 'bi-pause-circle'),
    _personal('landing-page', 'bi-house-door', 'options_landing_page', 'options_landing_page_desc',
              settings_styles=(SETTINGS_CSS,), context=_landing_pages,
              shown=lambda request: user_home_override_enabled()),
    _personal('theme', 'bi-palette', 'themes', 'themes_desc', settings_styles=(SETTINGS_CSS,), shown=_theme_choice),
    _personal('language', 'bi-translate', 'language', 'language_desc', settings_styles=(SETTINGS_CSS,),
              shown=lambda request: language_choice_offered(get_system_config())),
    _personal('typography', 'bi-fonts', 'typography', 'typography_desc', settings_styles=(SETTINGS_CSS,),
              shown=lambda request: font_choice_offered(get_system_config())),
    _personal('table-density', 'bi-table', 'table_density', 'table_density_desc'),
    _personal('form-density', 'bi-textarea-resize', 'form_density', 'form_density_desc'),
    _personal('modal-size', 'bi-window', 'modal_size', 'modal_size_desc'),
    _personal('navbar-mode', 'bi-signpost-split', 'navbar_options_title', 'navbar_options_desc', shown=_navbar_choice),
    _personal('sidebar-density', 'bi-layout-sidebar-inset', 'sidebar_density', 'sidebar_density_desc', shown=_sidebar_choice),
    _assist('related', 'autofill_from_related', 'assistRelatedToggle'),
    _assist('sticky', 'sticky_forms', 'assistStickyToggle'),
    _assist('second_label', 'second_label_suggestions', 'assistSuggestToggle', shown=lambda request: suggestions_offered()),
    # Its script is on every page of a site with ScanLink (dlux/base.html).
    _personal('scanlink', 'bi-printer', 'scanlink_card_title', scripts=(NOTES_JS,), windows=(NOTES_WINDOW,),
              shown=lambda request: scanlink_enabled()),
)


def _opens(url_name, *args, **attrs):
    """An action that opens a window: the dynamic modal loads its own scripts."""
    def act(request, strings, title):
        return {'data-dynamic-modal': reverse(url_name, args=args), 'data-modal-title': title, **attrs}
    return act


def _force_passwords(request, strings, title):
    return {
        'data-force-pass-change-open': True, 'data-url': reverse('dlux_force_pass_change_all'), 'data-title': title,
        'data-description': strings.get('force_pass_change_all_warning', ''),
        'data-confirm-label': strings.get('force_pass_change_all_confirm', ''),
    }


def _reset_data(request, strings, title):
    return {
        'data-data-reset-open': True, 'data-preview-url': reverse('dlux_data_reset_preview'),
        'data-execute-url': reverse('dlux_data_reset_execute'), 'data-title': title,
        'data-description': strings.get('data_reset_password_prompt', ''),
    }


def _import_settings(request, strings, title):
    return {
        'data-settings-import-open': True, 'data-settings-import-preview-url': reverse('system_settings_import_preview'),
        'data-settings-import-apply-url': reverse('system_settings_import_apply'),
    }


def _action(unit_id, icon, act, *, short_key='', kind='', scripts=(), windows=(), **texts):
    """A tile or a chip. ``act(request, strings, title)`` gives the attributes that say what a
    click does; one that holds ``href`` is a link."""
    def build(request, strings, title):
        attrs = act(request, strings, title)
        return {
            'action_attrs': flatatt(attrs), 'action_is_link': 'href' in attrs, 'action_kind': kind,
            'action_short': strings.get(short_key, title),
        }

    return OptionUnit(id=unit_id, icon=icon, template='dlux/system/units/action.html', shown=_superuser, context=build,
                      needs=Needs(styles=(OPTIONS_CSS,), scripts=scripts, windows=windows), **texts)


# The commands beside the title of the admin panel.
COMMAND_UNITS = (
    _action('action:operations', 'bi-tools', _opens('dlux_operations_panel'),
            title_key='dlux_ops_panel_title', description_key='dlux_ops_panel_desc'),
    _action('action:assets', 'bi-images', _opens('manage_assets'),
            title_key='asset_manager_title', description_key='asset_manager_desc'),
    _action('action:links', 'bi-link-45deg', _opens('manage_links', **{'data-dlux-links-open': True}),
            title_key='links_title', description_key='links_desc'),
    _action('action:force-passwords', 'bi-key-fill', _force_passwords, kind='danger', scripts=(ADMIN_JS,),
            title_key='force_pass_change_all_title', description_key='force_pass_change_all_desc',
            short_key='force_pass_change_all_short'),
    _action('action:reset-data', 'bi-trash3-fill', _reset_data, kind='danger',
            scripts=('dlux/system/js/data_reset.js',), windows=('dlux/system/data_reset_modal.html',),
            title_key='data_reset_title', description_key='data_reset_desc', short_key='data_reset_short'),
)
STEP_UNITS = tuple(
    _action(f'step:{slug}', icon, _opens('settings_step', slug, **{'data-dlux-settings-step': slug}),
            title_key=f'system_settings_{slug}', description_key=f'system_settings_{slug}_desc')
    for slug, icon, _keywords in SETUP_STEPS
)
FILE_UNITS = (
    _action('action:export-settings', 'bi-download', lambda request, strings, title: {'href': reverse('system_settings_export')},
            kind='secondary', title_key='system_settings_export', description_key='system_settings_export_desc',
            pinnable=False),
    _action('action:import-settings', 'bi-upload', _import_settings, kind='secondary',
            title_key='system_settings_import', description_key='system_settings_import_desc'),
)


def _project_settings_unit(tile):
    group = tile['kind'] == 'group'
    description = tile['description']
    return _action(
        f"settings-group:{tile['id']}" if group else f"settings:{tile['namespace']}", tile['icon'],
        _opens('dlux_app_settings_group_modal', tile['id']) if group else _opens('dlux_app_settings_modal', tile['namespace']),
        title=tile['title'], description=description, description_key='' if description else 'app_settings_default_desc',
    )


def settings_units(request):
    """The tiles of the System Settings part of the admin panel, in their order."""
    if not _superuser(request):
        return []
    projects = [_project_settings_unit(tile) for tile in options.get_visible_app_settings_tiles(request)]
    return [*STEP_UNITS, *projects, *FILE_UNITS]


def _project_card_unit(request, card):
    title = options.card_title(request, card)
    return title is not None and OptionUnit(
        id=f"card:{card['id']}", card=card['id'], icon=card['icon'], template='dlux/system/units/project_card.html', title=title,
        # options.js binds the card's preference fields and tells its script that the page is ready.
        needs=Needs((SETTINGS_CSS,), (OPTIONS_CSS,), (OPTIONS_JS,)),
        context=lambda request, strings, title: {'option_card': options.render_card(request, card, strings)},
    )


def visible_units(request):
    """``{id: unit}`` of everything on Options that this person may see and use alone."""
    if not request.user.is_authenticated:
        return {}
    units = [
        *(unit for unit in (*PERSONAL_UNITS, *COMMAND_UNITS) if unit.shown(request)),
        *settings_units(request),
        *filter(None, (_project_card_unit(request, card) for card in options.get_visible_cards(request))),
    ]
    return {unit.id: unit for unit in units}


@dataclass(frozen=True)
class OptionCard:
    """A card of the Options page. Left out, its icon and texts are those of its unit."""

    slug: str
    icon: str = ''
    title_key: str = ''
    description_key: str = ''
    description_class: str = ''
    body_class: str = ''
    attrs: str = ''


OPTION_CARDS = (
    OptionCard('accessibility', 'bi-eye', 'accessibility', 'accessibility_desc', body_class='d-grid gap-3 dlux-options-switch-list'),
    OptionCard('landing-page', description_class='mb-3'),
    OptionCard('theme'),
    OptionCard('language'),
    OptionCard('typography'),
    OptionCard('table-density'),
    OptionCard('form-density'),
    OptionCard('modal-size'),
    OptionCard('navbar-mode'),
    OptionCard('sidebar-density'),
    OptionCard('autofill', 'bi-magic', 'assist_card_title', 'assist_card_desc', body_class='d-grid gap-3',
               attrs='data-options-deeplink="autofill"'),
    OptionCard('scanlink', body_class='dlux-options-card-body'),
)


# The panels of the Compact style, in their order: a title and the cards it holds as rows. A panel
# without a title is one card, and each of its units a row.
OPTION_PANELS = (
    ('look', 'options_panel_look', ('theme', 'typography', 'language')),
    ('size', 'options_panel_size', ('table-density', 'form-density', 'sidebar-density', 'modal-size')),
    ('navigation', 'options_panel_navigation', ('landing-page', 'navbar-mode')),
    ('accessibility', '', ('accessibility',)),
    ('autofill', '', ('autofill',)),
    ('scanlink', '', ('scanlink',)),
)


def option_cards(request, strings):
    """DjangoLux's cards for this person, each with its units; one without any is left out."""
    shown = [unit for unit in PERSONAL_UNITS if unit.shown(request)]
    cards = []
    for card in OPTION_CARDS:
        units = [unit for unit in shown if unit.card == card.slug]
        if units:
            cards.append({
                'slug': card.slug, 'icon': card.icon or units[0].icon, 'units': units,
                'pins': ' '.join(unit.id for unit in units),
                'title': strings.get(card.title_key or units[0].title_key, ''),
                'description': strings.get(card.description_key or units[0].description_key, ''),
                'description_class': card.description_class, 'body_class': card.body_class, 'attrs': card.attrs,
            })
    return cards


def option_panels(cards, strings):
    """What ``option_cards()`` returned, put into the panels of Compact; a panel without cards is left out."""
    by_slug = {card['slug']: card for card in cards}
    panels = []
    for slug, title_key, slugs in OPTION_PANELS:
        held = [by_slug[name] for name in slugs if name in by_slug]
        if held:
            own = None if title_key else held[0]
            panels.append({'slug': slug, 'title': own['title'] if own else strings.get(title_key, ''), 'card': own, 'cards': held})
    return panels
