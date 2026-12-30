"""Global search backend.

Builds a unified, permission-aware index of the app's navigable *components* —
pages/views (from the sidebar route discovery), System Settings sections (opened
as the same step-deep-linked dynamic modal the Options page uses), and a few
titlebar/nav actions — plus an optional generic *data* provider that searches
text fields of the project's real models. Powers the titlebar global-search
dropdown (see ``dlux/static/dlux/search/js/main.js`` / ``global_search_view``).

Everything is translated through ``DLUX_STRINGS`` and cached per language +
route/config version (mirroring the sidebar catalog). Results are filtered per
user: pages by their inferred permissions, settings by superuser, data by each
model's ``view`` permission and then to the rows the generic record reader would
show (``visible_rows``: user rows, scope and the project's row filters).

A search takes the text as it is, or each of its words by itself (``match='words'``),
by the rules of a list's search box (``dlux.utils.word_search``).
"""
import logging
import re
from functools import partial, reduce
from operator import add, and_, or_

from django.conf import settings
from django.core.cache import cache
from django.db import connections, models as dj_models
from django.db.models import BooleanField, Case, F, Q, Value, When
from django.db.models.functions import Concat
from django.db.models.lookups import Exact, GreaterThanOrEqual, IContains, IRegex
from django.urls import NoReverseMatch, reverse
from django.utils.module_loading import import_string

from .system.constants import SETUP_STEPS
from .system.defaults import default_log_config
from .resilient_cache import safe_get, safe_set
from .second_labels import other_names, texts_q
from .utils.arabic import arabic_search_pattern, asked_together, model_text_q, normalize_arabic
from .utils.pk_in import PkIn
from .utils.word_search import EXACT, NEAR_FROM, asked_words, one_row_per_record, rare_first, still_possible, word_forms

logger = logging.getLogger('dlux')

SEARCH_INDEX_CACHE_TIMEOUT = 300
RESULT_LIMIT_PER_GROUP = 8
DATA_LIMIT_PER_MODEL = 5
DATA_TOTAL_LIMIT = 20
MIN_QUERY_LEN = 2

# System Settings sections, mirroring the Options page tiles so a settings hit
# opens exactly the same step-deep-linked dynamic modal the UI already uses:
# (step slug, title string key, icon, extra keyword hints for field-level finds).
# Derived from the wizard's own step table, so a step cannot be added, moved or
# renamed and then be missing here — which is exactly what happened to Ribbon.
SETTINGS_SECTIONS = tuple(
    (slug, f'system_settings_{slug}', icon, keywords) for slug, icon, keywords in SETUP_STEPS
)

# Curated titlebar/nav actions that are not ordinary sidebar routes. Deduped
# against discovered pages by URL. (url_name, string key, fallback, icon, visibility)
CURATED_ACTIONS = (
    ('account_overview', 'options_tab_overview', 'Overview', 'bi-grid-1x2', 'authenticated'),
    ('user_profile', 'options_tab_account', 'Account', 'bi-person-badge', 'authenticated'),
    ('options_view', 'options_tab_preferences', 'Preferences', 'bi-gear', 'authenticated'),
)

# What a person may call these pages besides the name of their tab: string keys, then words.
PAGE_WORDS = {
    'account_overview': (('options_title', 'pins_title', 'overview_sign_ins'), ('options', 'home', 'pins')),
    'user_profile': (('profile', 'form_tagline', 'btn_edit_profile'), ('profile', 'signature', 'my account')),
    'options_view': (('options_title', 'search_words_preferences'), ('settings',)),
}

# Sections of the Account page: (section, title string key, icon, more string keys, words).
ACCOUNT_SECTIONS = (
    ('security', 'profile_section_security', 'bi-shield-lock', ('btn_change_password', 'model_2fa'), ('password', 'two-factor', '2fa')),
    ('devices', 'profile_section_devices', 'bi-laptop', ('signed_in_devices',), ('sessions', 'sign out', 'browsers')),
)

# What a settings step shows beside the labels of its fields that are called `form_sys_<field>`: string keys of
# its headings and of the settings in its editors. A test compares them with the drawn step.
SETTING_WORDS = {
    'branding': ('footer_settings_title',),
    'languages': (
        'form_sys_default_lang', 'form_sys_translations', 'language_catalog_add_code', 'language_catalog_add_name',
        'language_catalog_add_dir', 'language_catalog_add_flag', 'translation_matrix_search'),
    'email': (
        'email_delivery_settings_title', 'email_connection_settings_title', 'email_sender_settings_title',
        'form_sys_email_transport', 'form_sys_email_secret_storage', 'form_sys_email_provider_preset', 'form_sys_email_host',
        'form_sys_email_port', 'form_sys_email_use_tls', 'form_sys_email_use_ssl', 'form_sys_email_tls_verify',
        'form_sys_email_username', 'form_sys_email_password', 'form_sys_email_default_from',
        'form_sys_email_failure_recipients', 'form_sys_email_timeout', 'form_sys_email_test_recipient'),
    'security': (
        'email_codes_settings_title', 'client_ip_settings_title', 'public_registration_settings_title',
        'signin_settings_title', 'signin_redirect_uri_help', 'privacy_settings_title', 'form_sys_forgot_password',
        'form_sys_inactivity_timeout', 'form_sys_login_lockout', 'form_sys_client_ip_hops', 'form_sys_public_registration',
        'form_sys_registration_throttle', 'form_sys_privacy_policy_text', 'form_sys_terms_text'),
    'appearance': ('typography_settings_title', 'default_fonts_per_lang', 'edges_settings_title'),
    'titlebar': ('titlebar_settings_title',),
    'sidebar': ('sidebar_selected_title',),
    'bottom_bar': ('bottom_bar_entries',),
    'navbar': ('navbar_settings_title', 'navbar_hierarchy_title', 'navbar_root_selector', 'navbar_selected_tree'),
    'ribbon': (
        'ribbon_settings_title', 'ribbon_tabs_settings_title', 'ribbon_builder_buttons', 'ribbon_builder_predefined_strips',
        'ribbon_builder_extra_strips'),
    'tables': (
        'table_columns_headers', 'table_columns_labels', 'table_columns_user_controls', 'table_columns_priority',
        'download_part', 'download_files', 'download_columns', 'download_names', 'download_prefix',
        'second_label_part', 'second_label_main', 'second_label_words'),
    'layout': ('forms_settings_title', 'modal_settings_title', 'options_page_settings_title', 'inplace_navigation_title'),
    'homepage': ('root_home_settings_title', 'public_root_identity_settings_title', 'profile_allow_user_home_url'),
    'login_page': ('login_page_settings_title', 'form_sys_login_hero_message'),
    'profile': (
        'profile_settings_title', 'profile_page_section', 'profile_show_completion', 'profile_show_devices',
        'profile_show_activity', 'profile_security_nudges', 'initial_user_setup_section', 'profile_onboarding_enabled',
        'options_theme', 'options_language', 'options_font'),
    'search': ('form_sys_titlebar_global_search',),
    'notifications': ('form_sys_notification_flash_timeout', 'form_sys_notification_auto_crud'),
    'logging': (
        'log_settings_title', 'form_sys_log_enabled', 'form_sys_log_user', 'form_sys_log_system', 'form_sys_log_retention_days',
        'form_sys_log_default_actions', 'action_create', 'action_update', 'action_delete', 'form_sys_log_audit_title',
        'form_sys_log_audit_retention', *(f'form_sys_log_audit_{event}' for event in default_log_config()['audit']['events'])),
    'backups': ('backup_settings_title', 'backup_settings_incremental_title', 'backup_settings_recovery_title'),
    'extras': ('entry_clipboard_title', 'scanlink_settings_title', 'weather_title', 'weather_chosen_title', 'ocr_settings_title'),
}
# In Extra Features once the project has registered its PDF tools.
PDF_WORDS = (
    'pdf_options_title', 'pdf_option_editing_enabled', 'pdf_option_history_enabled', 'pdf_option_max_pages',
    'pdf_option_max_source_mb')

# User-preference cards on the Options page (available to every authenticated
# user, unlike the superuser System Settings sections). A result deep-links to
# the Options page and scrolls to the card via its data-options-card slug.
# (card slug, title string key, fallback, icon, keyword hints)
OPTIONS_CARDS = (
    ('accessibility', 'accessibility', 'Accessibility', 'bi-eye', ('contrast', 'grayscale', 'large text', 'animations')),
    ('landing-page', 'options_landing_page', 'Landing page', 'bi-house-door', ('home', 'start page')),
    ('theme', 'themes', 'Theme', 'bi-palette', ('theme', 'dark mode', 'color', 'appearance')),
    ('language', 'language', 'Language', 'bi-translate', ('language', 'locale', 'rtl', 'arabic')),
    ('typography', 'typography', 'Typography', 'bi-fonts', ('font', 'typeface', 'text size')),
    ('table-density', 'table_density', 'Table density', 'bi-table', ('table', 'rows', 'spacing')),
    ('form-density', 'form_density', 'Form density', 'bi-textarea-resize', ('form', 'fields', 'spacing')),
    ('modal-size', 'modal_size', 'Modal size', 'bi-window', ('dialog', 'popup', 'width')),
    ('navbar-mode', 'navbar_options_title', 'Nav bar', 'bi-signpost-split', ('breadcrumb', 'navigation')),
    ('sidebar-density', 'sidebar_density', 'Sidebar density', 'bi-layout-sidebar-inset', ('sidebar', 'menu', 'spacing')),
    ('autofill', 'autofill', 'Autofill', 'bi-magic', ('autofill', 'auto fill', 'form')),
)

_EXCLUDE_FIELD_HINTS = ('password', 'secret', 'token', 'hash', 'encrypted', 'salt', 'signature')


def _humanize(value):
    return str(value or '').replace('_', ' ').strip().title()


# ── component index (cached) ─────────────────────────────────────────────────

def _words(strings, keys, words):
    return ' '.join([*(strings.get(key) or '' for key in keys), *words])


def _setting_words(strings, step, words):
    """The settings of ``step`` by the names it shows them under, then ``words``. No form is built for it."""
    from .forms.settings_steps import STEP_CLASSES
    from .pdf import pdf_tools_registered

    # The password that a change of OCR asks for is no setting.
    labels = (f'form_sys_{name}' for name in STEP_CLASSES[step].base_fields if name != 'ocr_current_password')
    more = PDF_WORDS if step == 'extras' and pdf_tools_registered() else ()
    return _words(strings, [key for key in (*labels, *SETTING_WORDS.get(step, ()), *more) if key in strings], words)


def _component_index(lang_code):
    from .discovery import discover_routes_for
    from .links import profile_address
    from .system.constants import DISCOVERY_PROFILE_SEARCH
    from .translations import get_strings
    from .utils import get_system_config

    config = get_system_config()
    strings = get_strings(lang_code, overrides=config.get('translations'))
    entries = []
    page_urls = set()

    for entry in discover_routes_for(DISCOVERY_PROFILE_SEARCH, lang_code=lang_code, include_system_items=True):
        page_urls.add(entry['url'])
        entries.append({
            'type': 'page',
            'label': entry['label'],
            'sublabel': entry.get('group_label', ''),
            'icon': entry.get('icon') or 'bi-link-45deg',
            'url': entry['url'],
            'mode': 'link',
            'keywords': f"{entry.get('group_label', '')} {_words(strings, *PAGE_WORDS.get(entry['url_name'], ((), ())))}",
            '_vis': ('all_permissions' if entry.get('permissions_all') else 'permissions', tuple(entry.get('permissions') or ())),
        })

    try:
        settings_urls = {slug: reverse('settings_step', args=[slug]) for slug, _title, _icon, _keywords in SETTINGS_SECTIONS}
    except NoReverseMatch:
        settings_urls = {}
    try:
        options_fallback = reverse('options_view')
    except NoReverseMatch:
        options_fallback = ''
    if settings_urls:
        settings_group = strings.get('search_group_settings', 'Settings')
        for step, title_key, icon, keywords in SETTINGS_SECTIONS:
            entries.append({
                'type': 'setting',
                'label': strings.get(title_key, _humanize(title_key.replace('system_settings_', ''))),
                'sublabel': settings_group,
                'icon': icon,
                'url': settings_urls[step],
                'mode': 'modal',
                # Where to land if the client cannot open the modal (no dynamic
                # modal host on the page). Better than a click that does nothing.
                'fallback_url': f'{options_fallback}#dlux-option-admin-panel' if options_fallback else '',
                'keywords': _setting_words(strings, step, keywords),
                '_vis': ('superuser', ()),
            })

    for url_name, label_key, fallback, icon, visibility in CURATED_ACTIONS:
        try:
            url = reverse(url_name)
        except NoReverseMatch:
            continue
        if url in page_urls:
            continue
        entries.append({
            'type': 'action',
            'label': strings.get(label_key, fallback),
            'sublabel': strings.get('search_group_actions', 'Actions'),
            'icon': icon,
            'url': url,
            'mode': 'link',
            'keywords': _words(strings, *PAGE_WORDS[url_name]),
            '_vis': (visibility, ()),
        })

    for section, label_key, icon, keys, words in ACCOUNT_SECTIONS:
        try:
            url = profile_address(section)
        except NoReverseMatch:
            break
        entries.append({
            'type': 'action',
            'label': strings.get(label_key, _humanize(section)),
            'sublabel': strings.get('options_tab_account', 'Account'),
            'icon': icon,
            'url': url,
            'mode': 'link',
            'keywords': _words(strings, keys, words),
            '_vis': ('devices' if section == 'devices' else 'authenticated', ()),
        })

    try:
        options_url = reverse('options_view')
    except NoReverseMatch:
        options_url = None
    if options_url:
        options_group = strings.get('search_group_options', 'Options')
        visible_slugs = _visible_option_slugs(config)
        staff_slugs = _staff_only_option_slugs(config)
        for slug, label_key, fallback, icon, keywords in OPTIONS_CARDS:
            # A card this configuration does not render must not be offered:
            # its deep link would land on Options and highlight nothing.
            if slug not in visible_slugs:
                continue
            entries.append({
                'type': 'option',
                'label': strings.get(label_key, fallback),
                'sublabel': options_group,
                'icon': icon,
                'url': f'{options_url}#dlux-option-{slug}',
                'mode': 'link',
                'keywords': ' '.join(keywords),
                '_vis': ('staff' if slug in staff_slugs else 'authenticated', ()),
            })

    return entries


def _app_card_entries(request, lang_code):
    """Options cards an app registered through :func:`dlux.options.register_card`.

    Built per request, never cached: a card's title is a
    ``callable(request)`` and its ``visible``/``permission``/``superuser_only``
    gates are per-request too, so :func:`~dlux.options.get_visible_cards` is the
    only thing that can answer both correctly — and it answers them exactly as
    the Options page itself does, so search can never offer a card the user
    would not be shown.
    """
    from .options import get_visible_cards
    from .translations import get_strings
    from .utils import get_system_config

    try:
        options_url = reverse('options_view')
    except NoReverseMatch:
        return []

    strings = get_strings(lang_code, overrides=get_system_config().get('translations'))
    group = strings.get('search_group_options', 'Options')
    entries = []
    for card in get_visible_cards(request):
        title = card['title']
        if callable(title):
            try:
                title = title(request)
            except Exception:
                logger.exception("Options card '%s' title failed; skipping it in search.", card['id'])
                continue
        label = str(title or '').strip()
        if not label:
            continue
        entries.append({
            'type': 'option',
            'label': label,
            'sublabel': group,
            'icon': card['icon'] or 'bi-puzzle',
            # The card id is its `data-options-card` value, which is what
            # `focusHashCard()` resolves the fragment against.
            'url': f"{options_url}#dlux-option-{card['id']}",
            'mode': 'link',
            'keywords': ' '.join(card['search_keywords']),
            '_vis': ('authenticated', ()),
        })
    return entries


def _staff_only_option_slugs(config):
    """Options cards rendered only for staff: the sidebar's, while only staff see it."""
    from .system.constants import SIDEBAR_AUDIENCE_STAFF
    from .utils import normalize_sidebar_behavior

    sidebar = normalize_sidebar_behavior(config.get('sidebar', {}) or {})
    return {'sidebar-density'} if sidebar.get('audience') == SIDEBAR_AUDIENCE_STAFF else set()


def _visible_option_slugs(config):
    """Which Options cards this configuration actually renders.

    ``OPTIONS_CARDS`` is a static catalogue, so without this the index offered
    every card unconditionally — a result for a Language card that a
    single-language install never renders, whose deep link then lands on Options
    and highlights nothing. The conditions mirror the guards in
    ``dlux/option_units.py``; a card missing from this map is unguarded and
    always shown.

    """
    from .utils import (
        get_effective_allowed_themes,
        normalize_allowed_fonts,
        normalize_navbar_config,
        normalize_sidebar_behavior,
        user_home_override_enabled,
    )

    localization = config.get('localization', {}) or {}
    languages = localization.get('languages') or config.get('languages', {}) or {}
    allow_language = bool(localization.get(
        'allow_user_language_override', config.get('allow_user_language_override', True),
    ))
    try:
        themes = list(get_effective_allowed_themes(config))
    except Exception:
        themes = []
    try:
        fonts = list(normalize_allowed_fonts(config.get('allowed_fonts')))
    except Exception:
        fonts = []
    sidebar = normalize_sidebar_behavior(config.get('sidebar', {}) or {})
    navbar = normalize_navbar_config(config.get('navbar', {}) or {})
    theme_ok = bool(config.get('allow_user_theme_override', True)) and len(themes) > 1
    language_ok = allow_language and len(languages) > 1

    visible = {'accessibility', 'table-density', 'form-density', 'modal-size', 'autofill'}
    if user_home_override_enabled(config):
        visible.add('landing-page')
    if bool(config.get('allow_user_font_override', True)) and len(fonts) > 1:
        visible.add('typography')
    if navbar.get('enabled', True) and navbar.get('allow_user_mode_override', True):
        visible.add('navbar-mode')
    if sidebar.get('enabled', True) and sidebar.get('allow_user_density', True):
        visible.add('sidebar-density')

    # Theme and Language are always their own cards, in every layout style.
    if theme_ok:
        visible.add('theme')
    if language_ok:
        visible.add('language')
    return visible


def get_component_index(lang_code=None):
    from .discovery import _sidebar_cache_version
    from .utils import get_system_config

    config = get_system_config()
    lang_code = (lang_code or config.get('default_language', 'en')).split('-')[0]
    key = f'dlux:search:index:{_sidebar_cache_version()}:{lang_code}'
    index = safe_get(key, cache=cache)
    if index is None:
        index = _component_index(lang_code)
        safe_set(key, index, SEARCH_INDEX_CACHE_TIMEOUT, cache=cache)
    return index


# ── permission filter + ranking ──────────────────────────────────────────────

def _entry_visible(entry, user):
    kind, payload = entry['_vis']
    if kind == 'superuser':
        return bool(user and getattr(user, 'is_superuser', False))
    if kind == 'authenticated':
        return bool(user and getattr(user, 'is_authenticated', False))
    if kind == 'devices':
        from .utils import get_system_config
        from .views.profile import devices_section
        return bool(user and getattr(user, 'is_authenticated', False)) and any(
            devices_section(user, get_system_config().get('profile_config') or {}))
    if kind == 'staff':
        from .utils.authorization import user_matches_permission_token
        return user_matches_permission_token(user, 'is_staff') or user_matches_permission_token(user, 'is_superuser')
    if kind in ('permissions', 'all_permissions'):
        from .discovery import _user_has_sidebar_permission
        return _user_has_sidebar_permission(user, list(payload), all_needed=kind == 'all_permissions')
    return False


def _score(entry, q, fold=str.lower):
    label = fold(entry['label'])
    if label == q:
        return 100
    if label.startswith(q):
        return 80
    if any(word.startswith(q) for word in re.split(r'\s+', label) if word):
        return 60
    if q in label:
        return 40
    if q in fold(entry.get('keywords') or ''):
        return 30
    if q in fold(entry.get('sublabel') or ''):
        return 20
    return 0


def _all_entries(lang_code, request):
    entries = get_component_index(lang_code)
    # App cards resolve per request, so they live outside the cached index; a
    # caller with no request (a management command, a test) simply gets none.
    if request is not None:
        entries = entries + _app_card_entries(request, lang_code or 'en')
    return entries


def search_components(user, query, lang_code=None, request=None):
    q = (query or '').strip().lower()
    if len(q) < MIN_QUERY_LEN:
        return []
    scored = []
    for entry in _all_entries(lang_code, request):
        score = _score(entry, q)
        if score > 0 and _entry_visible(entry, user):
            scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], pair[1]['label'].lower()))
    return [entry for _, entry in scored]


def _folded(text):
    return normalize_arabic(text).casefold()


def _components_by_words(user, text, words, lang_code=None, request=None):
    """``(entries with every word, entries that miss one)``, each word in the name, the group or the keywords.

    An entry that misses a word comes with that word. An entry that the whole text finds is first, then the
    word that fits an entry the least decides.
    """
    text, forms = _folded(text), [list(map(_folded, one)) for one in word_forms(words)]
    counted = [at for at, word in enumerate(words) if word.counts]
    full, near = [], []
    for entry in _all_entries(lang_code, request):
        whole = _score(entry, text, _folded)
        scores = [max(_score(entry, form, _folded) for form in one) for one in forms]
        missing = [at for at, score in enumerate(scores) if not score]
        order = (-whole, -min(filter(None, scores), default=0), entry['label'].lower())
        if whole or not missing:
            if _entry_visible(entry, user):
                full.append((order, entry))
        elif len(counted) >= NEAR_FROM and len(missing) == 1 and missing[0] in counted and _entry_visible(entry, user):
            near.append((order, {**entry, 'missing': words[missing[0]].text}))
    return [[entry for _order, entry in sorted(found, key=lambda pair: pair[0])] for found in (full, near)]


# ── generic data provider ────────────────────────────────────────────────────

def _identity_labels():
    """The user-account identity models (User + Profile) — searchable data even
    though ``is_model_loggable`` special-cases them out of the log catalog."""
    from django.apps import apps
    from django.contrib.auth import get_user_model

    labels = {get_user_model()._meta.label_lower}
    try:
        labels.add(apps.get_model('dlux', 'Profile')._meta.label_lower)
    except Exception:
        pass
    return labels


def _searchable_models(user):
    from django.apps import apps
    from .utils.activity_log import is_model_loggable

    allow = getattr(settings, 'DLUX_SEARCH_DATA_MODELS', None)
    allow = {str(k).lower() for k in allow} if allow else None
    identity = _identity_labels()
    models = []
    for model in apps.get_models():
        meta = model._meta
        if meta.auto_created or meta.proxy or meta.abstract:
            continue
        key = meta.label_lower
        if allow is not None:
            if key not in allow:
                continue
        elif not (is_model_loggable(key, meta.app_label) or key in identity):
            continue
        if not (getattr(user, 'is_superuser', False)
                or user.has_perm(f'{meta.app_label}.view_{meta.model_name}')):
            continue
        models.append(model)
    return models


def _searchable_fields(model, user):
    """The fields that this person may see and whose name does not speak of a secret; as key of the table only a link."""
    from .utils.authorization import hidden_fields

    hidden = hidden_fields(user, model)
    return [field for field in model._meta.get_fields()
            if (field.is_relation or not getattr(field, 'primary_key', False)) and field.name not in hidden
            and not any(hint in field.name.lower() for hint in _EXCLUDE_FIELD_HINTS)]


def _text_field_names(model, user):
    return [field.name for field in _searchable_fields(model, user)
            if isinstance(field, (dj_models.CharField, dj_models.TextField))]


def _number_field_names(model, user):
    """Fields with a whole number that stands on the record's page as it is, so not the code of a choice."""
    return [field.name for field in _searchable_fields(model, user)
            if isinstance(field, dj_models.IntegerField) and not field.choices]


# ── the names of linked records ──────────────────────────────────────────────

#: Up to so many linked records are named in the query. Past it the database follows the link from record to record.
LINKED_LIMIT = 5000
#: So many records are compared with the names they show, at first and at most. The first are mostly enough.
NAMED_LIMITS = (20, 200)
_PERSON_NAMES = ('username', 'first_name', 'last_name')


def _chosen_links(model):
    """What ``DLUX_SEARCH_DATA_LINKS`` says of ``model``: ``{link: names of fields}``, or None for every link.

    DjangoLux's own records are followed only by name: a person would come twice, as the user and as the profile.
    """
    chosen, start = getattr(settings, 'DLUX_SEARCH_DATA_LINKS', True), model._meta.app_label != 'dlux'
    if isinstance(chosen, dict):
        chosen = {str(key).lower(): paths for key, paths in chosen.items()}.get(model._meta.label_lower, start)
    elif chosen is True:
        chosen = start
    if chosen is True:
        return None
    links = {}
    for path in [chosen] if isinstance(chosen, str) else chosen or ():
        link, _, name = path.partition('__')
        links.setdefault(link, set()).add(name)
    return links


def _links(model, user):
    """``(field, text fields of the linked model)`` for every link of ``model`` that a search follows."""
    chosen = _chosen_links(model)
    for field in followed_links(model, user):
        if (chosen is None or field.name in chosen) and (
                not field.many_to_many or field.remote_field.through._meta.auto_created):
            if names := linked_names(field.related_model, user, (chosen or {}).get(field.name, {''})):
                yield field, tuple(names)


def followed_links(model, user):
    """The links of ``model`` that say what a record is about: not a hidden one, and not who wrote a record or its scope."""
    from .system.constants import record_visibility_column_names

    internal = {'scope', *record_visibility_column_names()}
    return [field for field in _searchable_fields(model, user)
            if isinstance(field, (dj_models.ForeignKey, dj_models.ManyToManyField)) and field.name not in internal
            and not getattr(field.remote_field, 'parent_link', False)]


def linked_names(linked, user, only=frozenset({''})):
    """The text fields that name a record of the ``linked`` model, all or ``only`` these. None of the rights and the
    bookkeeping that data search leaves out as records too."""
    from .utils.activity_log import is_model_loggable

    names = _person_names(linked, user)
    if names is not None:
        return [name for name in names if '' in only or name.rpartition('__')[2] in only]
    if not is_model_loggable(linked._meta.concrete_model._meta.label_lower):
        return []
    return [name for name in _text_field_names(linked, user) if name in only or '' in only and _short(linked, name)]


def _short(model, name):
    """A line of text that a person wrote, so not the code of a choice nor the checksum of a file."""
    field = model._meta.get_field(name)
    return isinstance(field, dj_models.CharField) and field.editable and not field.choices


def _person_names(model, user):
    """What names a person in an account, or None for another model. The address, the phone and the rest never count."""
    from django.apps import apps
    from django.contrib.auth import get_user_model
    from .utils.authorization import hides_path

    account = get_user_model()
    if not issubclass(model, (account, apps.get_model('dlux', 'Profile'))):
        return None
    held = {field.name for field in account._meta.get_fields()}
    way = '' if issubclass(model, account) else 'user__'
    return [way + name for name in _PERSON_NAMES if name in held and not hides_path(user, model, way + name)]


def _visible(user, model):
    from .utils.users import visible_rows

    return visible_rows(user, model, model._default_manager.all())


def _readable(user, model):
    """The rows of a linked model that the person may read. For a proxy the rules of its table hold too, for a kind of
    user those of users."""
    from django.contrib.auth import get_user_model
    from .utils.users import visible_rows

    rows = visible_rows(user, model).order_by()
    base = get_user_model() if issubclass(model, get_user_model()) else model._meta.concrete_model
    return rows if model is base else rows.filter(pk__in=visible_rows(user, base).order_by().values('pk'))


def _light(rows):
    """``rows`` without their long fields, and with the records that a name often takes a part from."""
    def long(model, way=''):
        return [way + field.name for field in model._meta.concrete_fields
                if isinstance(field, (dj_models.TextField, dj_models.JSONField, dj_models.BinaryField))]

    links = [field for field in rows.model._meta.concrete_fields if field.is_relation]
    return rows.select_related(*(link.name for link in links)).defer(
        *long(rows.model), *(path for link in links for path in long(link.related_model, f'{link.name}__')))


class _Linked:
    """Which records hold the terms of one search. A model is read once, for itself and for all that link to it.

    ``terms`` are words, or with ``typed`` a text that has to stand there as it is. Only rows that the person may read
    count. Without the right to view the linked model, only what stands in the name of its record counts: the page of
    every record that is linked to it shows that name. A text in another language counts as the field that it was
    written for. ``kept`` is what ``asked_together()`` has for this search.
    """

    def __init__(self, user, terms, typed=False, kept=None):
        self.user, self.terms, self.typed, self.kept = user, terms, typed, {} if kept is None else kept
        self._read, self._shown, self._among = {}, {}, {}
        #: The models with a link to so many of the records that these are not named.
        self.joined = set()
        self._text = _typed_in if typed else _spelled_in

    def own(self, model, names, whole=None):
        """For each term the condition "a field of ``names`` holds it", and last ``whole``, a condition that no record meets
        without the terms. The records are named where they are few enough, so nothing reads the texts again.
        None where the first records that meet ``whole`` are found sooner than all with a term."""
        # The first records with a single word are found sooner than all of them, and so short a word stands nearly everywhere.
        named = names and len(self.terms) > 1 and not any(len(term) < 3 and not term.isdecimal() for term in self.terms)
        try:
            read = self._holding(_visible(self.user, model), names, whole, _most_named(model)) if named else None
        except Exception:
            read = None
        if read == []:
            return None
        if read is None:
            return [self._text(model, names, term) for term in self.terms] + ([] if whole is None else [whole])
        self.only_among(model, names, set().union(*read))
        return [Q(PkIn(keys)) if keys else Q() for keys in read]

    def only_among(self, model, names, keys):
        """No other record of ``model`` that the person may read holds a term in ``names``."""
        self._among[model] = names, keys

    def conditions(self, model):
        """``(sure, by_name, links)``: for each term "is linked to a record that holds it", an empty condition where
        there is none. What ``by_name`` finds through ``links`` counts only where ``missing()`` bears it out."""
        from .utils.authorization import user_has_model_permission

        sure, by_name, links = [Q() for _term in self.terms], [Q() for _term in self.terms], []
        for field, names in _links(model, self.user):
            found = self._through(field, names)
            if self._read[field.related_model, names] is None:
                self.joined.add(model)
            if any(found):
                may_view = user_has_model_permission(self.user, field.related_model, 'view')
                for at, one in enumerate(found):
                    (sure if may_view else by_name)[at] |= one
                if not may_view:
                    links.append((field, names))
        return sure, by_name, links

    def missing(self, rows, sure, links):
        """``{key: places of the terms that it misses}`` for each of ``rows``, by ``sure`` and the names that the
        records behind ``links`` are shown by."""
        held = {f'dlux_held_{at}': _flag(one) for at, one in enumerate(sure) if one}
        keys = {f'dlux_link_{at}': F(f'{field.name}__pk') for at, (field, _names) in enumerate(links) if not field.many_to_many}
        found = {row['pk']: row for row in rows.annotate(**held, **keys).values('pk', *held, *keys)}
        places = {key: {at for at in range(len(sure)) if row.get(f'dlux_held_{at}')} for key, row in found.items()}
        for at, (field, names) in enumerate(links):
            if field.many_to_many:
                own, other = f'{field.m2m_field_name()}__pk', f'{field.m2m_reverse_field_name()}__pk'
                pairs = field.remote_field.through._base_manager.filter(**{f'{own}__in': list(found)}).values_list(own, other)
            else:
                pairs = [(key, row[f'dlux_link_{at}']) for key, row in found.items()]
            pairs = list(pairs)
            shown = self._held_by_name(field.related_model, names, {other for _key, other in pairs})
            for key, other in pairs:
                places[key] |= shown[other]
        return {key: [at for at in range(len(sure)) if at not in held] for key, held in places.items()}

    def _held_by_name(self, model, names, keys):
        """``{key: places of the terms}`` that a field of ``names`` holds and the shown name too. A name with other text
        in it would else tell who guesses whether the rest of a guess stands in a field that he may not see."""
        known = self._shown.setdefault((model, names), {None: set()})
        new = keys - known.keys()
        if new:
            known.update((key, set()) for key in new)
            fold = str.casefold if self.typed else _folded
            held = {f'dlux_held_{at}': _flag(self._text(model, names, term)) for at, term in enumerate(self.terms)}
            called = {}
            for row in _light(_readable(self.user, model)).filter(PkIn(new)).annotate(**held):
                try:
                    called[row] = str(row)
                except Exception:
                    continue
                known[row.pk] = {at for at, term in enumerate(self.terms)
                                 if getattr(row, f'dlux_held_{at}') and fold(term) in fold(called[row])}
            for row, others in zip(called, other_names(self.user, list(called), list(called.values()))):
                known[row.pk] |= {at for at, term in enumerate(self.terms)
                                  if any(field in names and _folded(term) in _folded(text) for field, text in others)}
        return known

    def _in_other_languages(self, model, names, way=''):
        """For each term the condition "a text in another language of a field in ``names`` holds it", of the records of
        ``model`` that ``way`` leads to. None where there are none."""
        with asked_together(self.terms, self.kept):
            return [texts_q(model, names, term, way) for term in self.terms]

    def _through(self, field, names):
        """For each term the condition "``field`` leads to a record that holds it"."""
        key = field.related_model, names
        if key not in self._read:
            try:
                self._read[key] = self._holding(
                    _readable(self.user, field.related_model), names, others=self._in_other_languages(field.related_model, names))
            except Exception:
                logger.debug('The records of %s are not searched for a link.', field.related_model._meta.label, exc_info=True)
                self._read[key] = [[] for _term in self.terms]
        many, link = field.many_to_many, field.name
        if many:
            link, between = field.m2m_reverse_field_name(), field.remote_field.through._base_manager
        if self._read[key] is None:
            readable, text = _readable(self.user, field.related_model), [f'{link}__{name}' for name in names]
            only = Q(**{f'{link}__pk__in': readable.values('pk')}) if _leaves_out(readable) else Q()
            others = self._in_other_languages(field.related_model, names, f'{link}__')
            found = [(self._text(None, text, term) | (more or Q())) & only for term, more in zip(self.terms, others)]
        else:
            found = [keys and Q(PkIn(keys, f'{link}__pk')) or Q() for keys in self._read[key]]
        if many:
            # By the table between, so a record comes once however many of its links fit.
            return [one and Q(pk__in=between.filter(one).values(f'{field.m2m_field_name()}__pk')) for one in found]
        # A record without the link is not linked to these, which is no unknown.
        return [one and one & Q(**{f'{link}__isnull': False}) for one in found]

    def _holding(self, rows, names, whole=None, most=None, others=()):
        """For each term the keys of the ``rows`` that hold it, or None where they are more than ``most``. With ``whole``
        also the keys of those that meet it, and nothing at all where one of these is among the first of many.
        ``others`` holds one more condition for each term, or None."""
        most = LINKED_LIMIT if most is None else most
        model = rows.model
        wide, among = self._among.get(model, ((), ()))
        holds = [self._text(model, names, term) for term in self.terms] + ([] if whole is None else [whole])
        others = [(at, one) for at, one in enumerate(others) if one]
        for at, one in others:
            holds[at] |= one
        flags = {f'dlux_holds_{at}': _flag(one) for at, one in enumerate(holds)}
        any_of_them = Q(PkIn(among)) if set(names).issubset(wide) else self._text(model, names, *self.terms)
        rows = rows.order_by().filter(reduce(or_, (one for _at, one in others), any_of_them)).annotate(**flags)
        first = 2 * DATA_LIMIT_PER_MODEL * len(self.terms)
        for size in sorted({most} if whole is None else {min(first, most), min(10 * first, most), most}):
            found = list(rows.values_list('pk', *flags)[:size + 1])
            if len(found) <= size:
                return [[key for key, *held in found if held[at]] for at in range(len(holds))]
            if whole is not None and any(held[-1] for _key, *held in found):
                return []
        return None


def _most_named(model):
    """Up to so many records of ``model`` are named, none by a key of several fields. Other keys than whole numbers are
    parameters: these are slow, and SQLite takes no more than 32,766 in a query."""
    if len(model._meta.pk_fields) > 1:
        return 0
    key = model._meta.pk
    while key.is_relation:
        key = key.target_field
    return LINKED_LIMIT if isinstance(key, dj_models.IntegerField) else LINKED_LIMIT // 10


def _flag(condition):
    return Case(When(condition, then=True), default=False, output_field=BooleanField())


def _in_place(condition):
    """``condition`` without the help of an index: the first records are then those that a search through the texts
    finds first. By an index PostgreSQL gives them in the order of their keys, and others would come before the limit."""
    return condition and Q(_flag(condition))


def _leaves_out(rows):
    """May a record of the model be missing among ``rows``?"""
    return bool(rows.query.where) or not one_row_per_record(rows)


# ── the search among records ─────────────────────────────────────────────────

def _data_url_resolver():
    path = getattr(settings, 'DLUX_SEARCH_DATA_URL_RESOLVER', None)
    if not path:
        return None
    try:
        return import_string(path)
    except Exception:
        return None


def _default_data_url(obj):
    meta = obj._meta
    for name in (f'{meta.model_name}_detail', f'{meta.model_name}_update',
                 f'{meta.app_label}_{meta.model_name}_detail'):
        try:
            return reverse(name, args=[obj.pk])
        except NoReverseMatch:
            continue
    return None


def record_address(obj, resolver=None):
    """The page of a record that the search leads to, None without one."""
    resolver = resolver or _data_url_resolver()
    return (resolver(obj) if resolver else None) or _default_data_url(obj)


def _truncate(value, length=90):
    text = str(value or '').strip()
    return text if len(text) <= length else text[:length - 1] + '…'


#: Stands between texts that are compared as one. It counts as a space, so no word holds it.
_BETWEEN = '\x1f'
_LOOKUPS = {'icontains': IContains, 'iregex': IRegex}
_PLAIN_TEXTS = (dj_models.CharField, dj_models.TextField, dj_models.EmailField, dj_models.SlugField, dj_models.URLField)


def _text_in(model, names, lookup, value):
    """One of the fields ``names`` holds ``value``. Without ``model`` they may be paths.

    Ordinary fields of ``model`` are compared as one text, which takes half the time of one by one.
    """
    joined = [name for name in names if model and '__' not in name and _BETWEEN not in value
              and type(field := model._meta.get_field(name)) in _PLAIN_TEXTS and not field.db_collation]
    joined = joined if len(joined) > 1 else []
    condition = Q()
    for name in names:
        if name not in joined:
            condition |= Q(**{f'{name}__{lookup}': value})
    if joined:
        parts = [part for name in joined for part in (Value(_BETWEEN), F(name))]
        condition |= Q(_LOOKUPS[lookup](Concat(*parts, output_field=dj_models.TextField()), value))
    return condition


def _typed_in(model, names, q):
    return _text_in(model, names, 'icontains', q)


def _spelled_in(model, names, *words):
    """One of ``words`` in any spelling. A large table is read for five in one pattern about as fast as for one."""
    return _text_in(model, names, 'iregex', '|'.join(map(arabic_search_pattern, words)))


def _in_one_case(model, text):
    """Has ``text`` only letters without capitals? What holds it as it was typed holds each of its words in any spelling
    then. For other letters the database has different rules for the two."""
    return text.lower() == text.upper() and connections[model._default_manager.db].vendor in ('postgresql', 'sqlite')


def _beside_text(model, q, numbers=()):
    """``q`` in the text of a file, or as a number of the record or its own."""
    condition = _file_text(model, q)
    for name in ('pk', *numbers) if q.isdecimal() else ():
        condition |= Q(**{name: int(q)})
    return condition


def _file_text(model, q):
    try:
        return model_text_q(model, q)
    except Exception:
        logger.debug('Registered text search skipped for %s', model._meta.label, exc_info=True)
        return Q()


def _data_items(objects, model, resolver):
    if not objects:
        return
    from .middleware import get_current_user
    from .second_labels import read_ahead, text_of

    user = get_current_user()
    read_ahead(user, objects)
    model_label = str(model._meta.verbose_name).strip().title()
    for obj in objects:
        url = record_address(obj, resolver)
        yield {
            'type': 'data',
            'label': _truncate(text_of(user, obj)) or f'{model_label} #{obj.pk}',
            'sublabel': model_label,
            'icon': 'bi-database-fill',
            'url': url,
            'mode': 'link' if url else 'none',
        }


#: Finds nothing, where an empty condition would find everything.
_NOTHING = Q(pk__in=[])


class _Records:
    """The records that a search has found, each once, as far as there is room for them."""

    def __init__(self, user, limit):
        self.user, self.limit, self.resolver, self._shown = user, limit, _data_url_resolver(), {}

    def room(self, model=None):
        """How many more there may be, of ``model`` or in all."""
        left = self.limit - sum(map(len, self._shown.values()))
        return left if model is None else min(DATA_LIMIT_PER_MODEL - len(self._shown.get(model, ())), left)

    def known(self, model):
        return self._shown.get(model, ())

    def take(self, model, condition, **more):
        """``(record, entry)`` for more records of ``model``; None where they cannot be asked for."""
        from .utils.users import visible_rows

        known = self._shown.setdefault(model, [])
        room = self.room(model)
        if room <= 0 or condition is _NOTHING:
            return []
        try:
            rows = visible_rows(self.user, model, model._default_manager.filter(condition))
            rows = rows.exclude(pk__in=known) if known else rows
            rows = list((rows.annotate(**more) if more else rows)[:room])
        except Exception:
            return None
        known.extend(row.pk for row in rows)
        return list(zip(rows, _data_items(rows, model, self.resolver)))

    def take_shown(self, model, condition, missing, fits):
        """``(places, entry)`` for more records of ``model``, where ``condition`` goes by more than the person sees.
        ``missing(rows)`` gives the places of the terms that a record misses by what is shown, ``fits(places)`` says
        whether it counts then."""
        from .utils.users import visible_rows

        taken = []
        for size in NAMED_LIMITS:
            if self.room(model) <= 0:
                break
            try:
                rows = visible_rows(self.user, model, model._default_manager.filter(condition))
                found = missing(rows.exclude(pk__in=self._shown[model])[:size])
            except Exception:
                logger.debug('The shown names behind %s cannot be compared.', model._meta.label, exc_info=True)
                break
            fitting = {key: places for key, places in found.items() if fits(places)}
            if fitting:
                taken += [(fitting[row.pk], item) for row, item in self.take(model, Q(pk__in=list(fitting))) or ()]
            if len(found) < size:
                break
        return taken


def search_data(user, query, lang_code=None, limit=DATA_TOTAL_LIMIT):
    """The records that hold the text in one field, then those that are linked to a record that does."""
    q = (query or '').strip()
    if len(q) < MIN_QUERY_LEN:
        return []
    records, results, asked = _Records(user, limit), [], []
    linked = _Linked(user, [q], typed=True)
    for model in _searchable_models(user):
        room = records.room(model)
        if records.room() <= 0:
            return results
        names = _text_field_names(model, user)
        # Without a term, so files are read only until there are results enough. The second labels that are read are kept.
        with asked_together((), linked.kept):
            beside = _beside_text(model, q)
        found = records.take(model, _typed_in(model, names, q) | beside or _NOTHING)
        if found is not None:
            results.extend(item for _row, item in found)
            asked.append(model)
            if len(found) < room:
                linked.only_among(model, names, [row.pk for row, _item in found])
    for model in asked:
        if records.room(model) <= 0:
            continue
        sure, by_name, links = linked.conditions(model)
        if any(sure):
            results.extend(item for _row, item in records.take(model, *sure) or ())
        if links:
            results.extend(item for _none, item in records.take_shown(
                model, *by_name, partial(linked.missing, sure=sure, links=links), lambda places: not places))
    return results


def _data_by_words(user, text, words, limit=DATA_TOTAL_LIMIT):
    """``(records with every word, records that miss one)``. What the whole text finds is first, as a search for the
    exact text gives it, then what else holds every word itself, then what holds some only through a link. The
    second take the room that these left."""
    # Whatever holds a word with its article holds it without.
    forms = [normalize_arabic(one[-1]) for one in word_forms(words)]
    # A long word is in few records: asked first, it spares the database the others.
    in_turn = sorted(range(len(words)), key=lambda at: -len(words[at].text))
    counted = [at for at in in_turn if words[at].counts]
    records, full, near, asked = _Records(user, limit), [], [], []
    kept = {}
    linked = _Linked(user, forms, kept=kept)

    def placed(model, found):
        # With the names of linked records in the query PostgreSQL has to weigh the conditions as they are.
        return found if model in linked.joined else list(map(_in_place, found))

    def every(model, found):
        if not all(found):
            return _NOTHING
        found = placed(model, found)
        return reduce(and_, (found[at] for at in in_turn))

    def beside(model, found, together, left):
        """Add to ``found`` what holds each word in the text of a file or as a number."""
        numbers, keys = _number_field_names(model, user), [None] * len(words)
        if together.in_turn:
            sure, by_name, _links = linked.conditions(model)
        while left:
            at = left.pop(0)
            found[at] |= _beside_text(model, forms[at], numbers)
            if together.in_turn and left:
                try:
                    # A link may hold what the record itself lacks.
                    rows = _visible(user, model).filter(found[at] | sure[at] | by_name[at] or _NOTHING)
                    keys[at] = set(rows.order_by().values_list('pk', flat=True))
                except Exception:
                    together.in_turn = False
                    continue
                # The file that holds the whole text holds each word, so these are enough for it too.
                together.narrow(still_possible(keys, words), [*(forms[at] for at in left), text])

    for model in _searchable_models(user):
        if records.room() <= 0:
            break
        names, found = _text_field_names(model, user), [Q() for _word in words]
        whole = _typed_in(model, names, text)
        with asked_together([text, *forms], kept, partial(_visible, user, model)) as together:
            left = rare_first(together, model, words, [[form] for form in forms])
            read = linked.own(model, names, whole) if names and len(words) > 1 and _in_one_case(model, text) else None
            own_later = not (read or together.in_turn)
            if read:
                *found, whole = read
            elif together.in_turn:
                found = linked.own(model, names)
            beside(model, found, together, left)
            rows = records.take(model, _in_place(whole | _beside_text(model, text)) or _NOTHING)
            if rows is None:
                continue
        if own_later and records.room(model) > 0:
            found = [own | more for own, more in zip(linked.own(model, names), found)]
        full.extend(item for _row, item in rows)
        asked.append((model, found, None))
    # Where there is room left, everything that the whole text finds is among the records already.
    for model, found, _missing in asked:
        if records.room(model) > 0:
            rows = records.take(model, every(model, found))
            full.extend(item for _row, item in rows or ())
            if len(words) == 1 and rows is not None and records.room(model) > 0:
                linked.only_among(model, _text_field_names(model, user), records.known(model))
    for at, (model, found, _missing) in enumerate(asked):
        if records.room(model) <= 0:
            continue
        sure, by_name, links = linked.conditions(model)
        if any(sure):
            found = [own | link for own, link in zip(found, sure)]
            full.extend(item for _row, item in records.take(model, every(model, found)) or ())
        missing = partial(linked.missing, sure=found, links=links) if links else None
        if links:
            found = [one | name for one, name in zip(found, by_name)]
            full.extend(item for _none, item in records.take_shown(model, every(model, found), missing, lambda places: not places))
        asked[at] = model, found, missing
    for model, found, missing in asked if len(counted) >= NEAR_FROM else ():
        if records.room(model) <= 0:
            continue
        found = [one or _NOTHING for one in placed(model, found)]
        # What misses one word holds one of any two. The count names each condition once, however long it is.
        held = reduce(add, (Case(When(found[at], then=1), default=0, output_field=dj_models.IntegerField()) for at in counted))
        # By the shown name a record may hold less than by all of its fields.
        enough = (GreaterThanOrEqual if missing else Exact)(held, len(counted) - 1)
        misses_one = (found[counted[0]] | found[counted[1]]) & Q(enough)
        for at in in_turn:
            if at not in counted:
                misses_one &= found[at]
        if missing:
            rows = records.take_shown(model, misses_one, missing, lambda places: len(places) == 1 and places[0] in counted)
            near.extend({**item, 'missing': words[place].text} for (place,), item in rows)
            continue
        rows = records.take(model, misses_one, dlux_missing=Case(
            *(When(~found[at], then=Value(at)) for at in counted), default=None, output_field=dj_models.IntegerField()))
        near.extend({**item, 'missing': words[row.dlux_missing].text} for row, item in rows or ())
    return full, near


# ── orchestrator (used by the view) ──────────────────────────────────────────

COMPONENT_KINDS = ('page', 'setting', 'option', 'action')
_PUBLIC_KEYS = ('type', 'label', 'sublabel', 'icon', 'url', 'mode', 'fallback_url')


def _clean(entry):
    return {key: entry.get(key) for key in _PUBLIC_KEYS}


def run_search(user, query, *, include_data=False, lang_code=None, request=None, match=EXACT):
    """Return grouped, permission-filtered results:
    ``[{'type': 'page'|'setting'|'option'|'action'|'data'|'near', 'items': [...]}]``.

    Pass ``request`` to include app-registered Options cards, which cannot be
    resolved from ``user`` alone. With ``match='words'`` each word is looked for by itself, and the last
    group ``near`` holds what misses one word, named in ``missing`` of the item."""
    text, words, _limit = asked_words((query or '').strip(), match)
    if len(text) < MIN_QUERY_LEN:
        return []
    if words:
        components, near = _components_by_words(user, text, words, lang_code, request)
    else:
        components, near = search_components(user, text, lang_code, request=request), []
    buckets = {kind: [] for kind in COMPONENT_KINDS}
    for entry in components:
        buckets.setdefault(entry['type'], []).append(entry)

    groups = [{'type': kind, 'items': [_clean(entry) for entry in buckets[kind][:RESULT_LIMIT_PER_GROUP]]}
              for kind in COMPONENT_KINDS if buckets[kind]]
    room = {kind: RESULT_LIMIT_PER_GROUP - len(entries) for kind, entries in buckets.items()}
    close = []
    for entry in near:
        if room[entry['type']] > 0 and len(close) < RESULT_LIMIT_PER_GROUP:
            room[entry['type']] -= 1
            close.append(entry)

    if include_data:
        data_items, near = _data_by_words(user, text, words) if words else (search_data(user, text, lang_code), [])
        if data_items:
            groups.append({'type': 'data', 'items': [_clean(entry) for entry in data_items]})
        close.extend(near)
    if close:
        groups.append({'type': 'near', 'items': [{**_clean(entry), 'missing': entry['missing']} for entry in close]})

    return groups
