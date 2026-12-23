from urllib.parse import urlsplit

from . import __version__
from .system.constants import (
    CLIENT_CONFIG_KEYS,
    DEFAULT_FORM_DENSITY,
    DEFAULT_MODAL_SIZE,
    DEFAULT_TABLE_DENSITY,
    DEFAULT_THEME_PICKER_LOCATION,
    THEME_PICKER_LOCATION_TITLEBAR,
    THEME_PICKER_LOCATION_VALUES,
    FORM_DENSITY_VALUES,
    MODAL_SIZE_CHOICES,
    MODAL_SIZE_VALUES,
    SIDEBAR_TOGGLE_DIRECTIONAL_ICONS,
    TABLE_DENSITY_CHOICES,
    TABLE_DENSITY_VALUES,
    TITLEBAR_DROPDOWN_ACTION_KEYS,
    TITLEBAR_USER_HUB_STYLE_ACTIONS,
)
from .links import home_address, page_address
from .navbar import resolve_navbar_mode, strip_navbar_mode_preference
from .utils import (
    get_effective_allowed_themes,
    get_user_scope,
    get_user_management_tier_state_for_user,
    has_section_models,
    is_scope_enabled,
    normalize_navbar_config,
    normalize_homepage_config,
    normalize_sidebar_behavior,
    normalize_titlebar_actions_order,
    resolve_sidebar_collapsed_preference,
    resolve_sidebar_density_preference,
    resolve_user_theme_preference,
    user_can_view_activity_log,
    user_can_view_reports,
    user_can_view_user_directory,
    user_has_any_permission_tokens,
    user_has_section_view_permission,
)
from django.conf import settings
import hashlib
import json
from django.urls import reverse, NoReverseMatch
from .discovery import (
    SYSTEM_ROUTE_META,
    annotate_sidebar_notification_counts,
    build_sidebar_navigation,
)
from .page_styles import page_stylesheet_version
from .themes import generate_theme_preview_css, get_theme_names, get_theme_options


def _normalize_runtime_path(value):
    raw_value = str(value or '').strip()
    if not raw_value:
        return ''
    parsed = urlsplit(raw_value)
    path = str(parsed.path or raw_value).strip()
    if not path.startswith('/'):
        return ''
    return path if path == '/' else path.rstrip('/')


def _is_public_index(request, final_config):
    """True when this request is an anonymous visitor on the public page.

    Centralizes the detection previously embedded in the titlebar-hide check so
    titlebar, sidebar, public theme, and public SEO overrides all share one rule.
    """
    homepage = normalize_homepage_config(final_config.get('homepage_config') or final_config)
    public = homepage['public']
    if not public['enabled']:
        return False
    user = getattr(request, 'user', None)
    if user and getattr(user, 'is_authenticated', False):
        return False

    current_path = _normalize_runtime_path(getattr(request, 'path', ''))
    if not current_path:
        return False

    public_paths = {'/'}
    anonymous_public_path = public['url'] if public['separate_url'] else homepage['default_url']
    target_path = _normalize_runtime_path(page_address(anonymous_public_path))
    if target_path:
        public_paths.add(target_path)
    return current_path in public_paths


def _should_hide_titlebar_for_public_index(request, final_config):
    # Titlebar is hidden on the public page unless explicitly shown.
    if not _is_public_index(request, final_config):
        return False
    homepage = normalize_homepage_config(final_config.get('homepage_config') or final_config)
    return not homepage['public']['show_titlebar']


def _reverse_or_empty(url_name):
    try:
        return reverse(url_name)
    except NoReverseMatch:
        return ''


def _reverse_template_or_empty(url_name, *args):
    try:
        return reverse(url_name, args=args)
    except NoReverseMatch:
        return ''


def _dlux_url_prefix():
    """Resolve the path prefix dlux.urls is mounted under, so client-side JS can
    build correct URLs regardless of where the host project includes dlux
    (root, a sub-path, or behind an i18n language prefix).

    dlux's JS historically hardcodes root-relative paths like
    ``/sys/api/preferences/update/``; when the app is served under a prefix those
    404. We derive the prefix by reversing a known dlux route and stripping its
    known root-relative tail. Returns a string that always starts and ends with
    ``/`` (``/`` when mounted at root, e.g. ``/en/`` behind i18n_patterns).
    ``reverse`` runs per-request with the active language, so an i18n prefix is
    resolved correctly for the current page.
    """
    known_tail = 'sys/api/preferences/update/'
    try:
        full = reverse('update_preferences')
    except NoReverseMatch:
        return '/'
    idx = full.rfind(known_tail)
    if idx == -1:
        return '/'
    prefix = full[:idx]
    if not prefix.startswith('/'):
        prefix = '/' + prefix
    if not prefix.endswith('/'):
        prefix = prefix + '/'
    return prefix


def _dlux_client_urls():
    model_details = _reverse_template_or_empty('api_get_model_details', '__app__', '__model__', 0)
    if model_details:
        model_details = model_details.replace('/0/', '/__pk__/', 1)
    urls = {
        'preferencesUpdate': _reverse_or_empty('update_preferences'),
        'preferencesReset': _reverse_or_empty('reset_preferences'),
        'appPreference': _reverse_template_or_empty('update_app_preference', '__namespace__'),
        'notificationsList': _reverse_or_empty('notifications_list'),
        'globalSearch': _reverse_or_empty('global_search'),
        'sessionKeepalive': _reverse_or_empty('session_keepalive'),
        'logout': _reverse_or_empty('logout'),
        'sessionEnded': _reverse_or_empty('session_ended'),
        'lastEntry': _reverse_template_or_empty('api_get_last_entry', '__app__', '__model__'),
        'modelDetails': model_details,
        'settingsPreviewDraft': _reverse_or_empty('system_settings_preview_draft'),
    }
    return {key: value for key, value in urls.items() if value}


def _build_titlebar_actions(request, context, final_config, dlux_strings):
    titlebar_config = context.get('titlebar') or {}
    action_order = normalize_titlebar_actions_order(titlebar_config.get('actions_order'))
    user = getattr(request, 'user', None)
    resolver_match = getattr(request, 'resolver_match', None)
    current_url_name = getattr(resolver_match, 'url_name', '')
    available_actions = {}

    if user and getattr(user, 'is_authenticated', False):
        # Search, theme and language used to be hardcoded ahead of the action
        # group, which is why they could not be reordered and why the end side
        # carried two flex contexts that overlapped instead of shrinking.
        if (context.get('search') or {}).get('enabled'):
            available_actions['search'] = {
                'key': 'search',
                'kind': 'search',
                'label': dlux_strings.get('global_search_placeholder', 'Search'),
                'icon': 'bi-search',
            }
        if context.get('titlebar_theme_picker_enabled'):
            available_actions['theme'] = {
                'key': 'theme',
                'kind': 'theme',
                'label': dlux_strings.get('theme_change', 'Change theme'),
                'icon': 'bi-circle-half',
            }
        if context.get('language_picker_enabled'):
            available_actions['language'] = {
                'key': 'language',
                'kind': 'language',
                'label': dlux_strings.get('titlebar_language_switch', 'Switch language'),
                'icon': 'bi-translate',
            }
        if context.get('dlux_notifications_enabled'):
            available_actions['notifications'] = {
                'key': 'notifications',
                'kind': 'notifications',
                'label': dlux_strings.get('notifications', 'Notifications'),
                'icon': 'bi-bell-fill',
            }
        weather_action = _weather_titlebar_action(final_config, dlux_strings)
        if weather_action:
            available_actions['weather'] = weather_action
        if titlebar_config.get('show_home_button', True):
            available_actions['home'] = {
                'key': 'home',
                'kind': 'link',
                'label': dlux_strings.get('btn_home', 'Home'),
                'icon': 'bi-house-fill',
                'url': home_address(
                    normalize_homepage_config(final_config.get('homepage_config') or final_config)['default_url']),
            }

        profile_url = _reverse_or_empty('user_profile')
        if profile_url:
            available_actions['profile'] = {
                'key': 'profile',
                'kind': 'link',
                'label': dlux_strings.get('profile', 'Profile'),
                'icon': 'bi-person-bounding-box',
                'url': profile_url,
            }

        available_actions['help'] = {
            'key': 'help',
            'kind': 'help',
            'label': dlux_strings.get('help', 'Help'),
            'icon': 'bi-question-circle-fill',
        }

        users_url = _reverse_or_empty('manage_users')
        if context.get('can_view_user_directory') and users_url:
            available_actions['users'] = {
                'key': 'users',
                'kind': 'link',
                'label': dlux_strings.get('manage_users', 'Manage users'),
                'icon': 'bi-people-fill',
                'url': users_url,
            }

        activity_url = _reverse_or_empty('user_activity_log')
        if context.get('can_view_activity_log') and activity_url:
            available_actions['activity'] = {
                'key': 'activity',
                'kind': 'link',
                'label': dlux_strings.get('activity_log', 'Activity log'),
                'icon': 'bi-clock-history',
                'url': activity_url,
            }

        reports_url = _reverse_or_empty('reports_overview')
        if context.get('can_view_reports') and reports_url:
            available_actions['reports'] = {
                'key': 'reports',
                'kind': 'link',
                'label': dlux_strings.get('reports_title', 'Reports'),
                'icon': 'bi-bar-chart-fill',
                'url': reports_url,
            }

        settings_url = _reverse_or_empty('options_view')
        if settings_url:
            available_actions['settings'] = {
                'key': 'settings',
                'kind': 'link',
                'label': dlux_strings.get('options_title', 'Options'),
                'icon': 'bi-gear-fill',
                'url': settings_url,
            }

        logout_url = _reverse_or_empty('logout')
        if logout_url:
            available_actions['auth'] = {
                'key': 'auth',
                'kind': 'logout',
                'label': dlux_strings.get('logout', 'Logout'),
                'icon': 'bi-box-arrow-right',
                'url': logout_url,
            }
    elif current_url_name != 'login':
        login_url = _reverse_or_empty('login')
        if login_url:
            available_actions['auth'] = {
                'key': 'auth',
                'kind': 'link',
                'label': dlux_strings.get('login', 'Login'),
                'icon': 'bi-person-lock',
                'url': login_url,
            }

    # Every action renders; `scope` says which styles offer it, and CSS hides the
    # rest. Filtering here instead would mean the settings page could not preview a
    # style change without a round trip — which read as the titlebar disagreeing
    # with the form while you were still choosing.
    for key, action in available_actions.items():
        action.setdefault('scope', (
            'shared' if key in TITLEBAR_DROPDOWN_ACTION_KEYS else TITLEBAR_USER_HUB_STYLE_ACTIONS
        ))

    return [available_actions[key] for key in action_order if key in available_actions]


def _weather_titlebar_action(final_config, dlux_strings):
    """Weather as a titlebar action, when its placement puts it there.

    Its scope comes from the placement rather than a fixed list: Titlebar keeps it
    in the bar under every hub style, User hub lets it follow the hub — inside the
    dropdown card, or in the bar when the hub style lays its actions out there.
    Reads the system config this processor already loaded, through the leaf
    normaliser: `dlux.weather` would pull this module into an import cluster.
    """
    from .system.weather import normalize_weather_config

    config = normalize_weather_config((final_config.get('extra_config') or {}).get('weather'))
    if not config['enabled'] or config['placement'] not in ('titlebar', 'user_hub'):
        return None
    if not any(item['id'] == config['default_location'] for item in config['locations']):
        return None
    return {
        'key': 'weather',
        'kind': 'weather',
        'label': dlux_strings.get('weather_title', 'Weather'),
        'icon': 'bi-cloud-sun',
        'scope': 'shared' if config['placement'] == 'titlebar' else TITLEBAR_USER_HUB_STYLE_ACTIONS,
    }

# Helper functions for Sidebar - KEPT PRIVATE
def _get_config_hash(config):
    """Generate a hash of the config for cache key."""
    # Exclude EXTRA_ITEMS from hash since they're processed separately
    config_copy = {k: v for k, v in config.items() if k != 'EXTRA_ITEMS'}
    config_str = json.dumps(config_copy, sort_keys=True)
    return hashlib.md5(config_str.encode()).hexdigest()[:8]

def _process_extra_items(config, request, user_prefs=None, dlux_strings=None):
    """
    Process EXTRA_ITEMS config into sidebar-ready format.
    
    Returns dict of groups, each with icon and list of items with resolved URLs.
    """
    from django.utils.text import slugify
    if user_prefs is None:
        user_prefs = {}
    if dlux_strings is None:
        dlux_strings = {}
    open_accordions = user_prefs.get('open_accordions', [])

    extra_items = config.get('EXTRA_ITEMS', {})
    processed_groups = {}
    
    for group_name, group_config in extra_items.items():
        # Prefer the explicitly provided 'label' in config, then translation, then group_name itself
        translated_group_name = group_config.get('label', dlux_strings.get(group_name, group_name))
        group_icon = group_config.get('icon', 'bi-gear')
        
        group_url_name = group_config.get('url_name', '')
        group_url = '#'
        try:
            if group_url_name:
                group_url = reverse(group_url_name)
        except NoReverseMatch:
            import logging
            logging.getLogger('dlux').warning(
                f"SIDEBAR_AUTO EXTRA_ITEMS: Could not resolve url_name '{group_url_name}' "
                f"for group '{group_name}'. Check the URL name exists and includes the correct namespace."
            )
            
        items = []
        
        for item in group_config.get('items', []):
            url_name = item.get('url_name', '')
            
            # Check permission if specified (supports string or list/tuple/set)
            permission = item.get('permission')
            if permission:
                perms = permission if isinstance(permission, (list, tuple, set)) else [permission]
                if not user_has_any_permission_tokens(request.user, perms):
                    continue
            
            # Resolve URL
            try:
                url = reverse(url_name)
                active = request.path == url or request.path.startswith(url.rstrip('/') + '/')
            except NoReverseMatch:
                url = '#'
                active = False
            
            raw_label = item.get('label', url_name)
            translated_label = dlux_strings.get(raw_label, raw_label)
            
            items.append({
                'url_name': url_name,
                'url': url,
                'label': translated_label,
                'icon': item.get('icon', 'bi-link'),
                'active': active,
            })
        
        if items:  # Only add group if it has visible items
            group_id = f"extraGroup-{slugify(group_name)}"
            has_active = any(item['active'] for item in items)
            is_open = (group_id in open_accordions) or has_active
            
            # Auto-expand if the group's dashboard URL is currently active
            # (Behavior removed: we now rely solely on 'active' inner items or explicit user 'open_accordions' state)
            processed_groups[group_name] = {  # Use internal group_name as key for easier sorting logic
                'label': translated_group_name,
                'icon': group_icon,
                'url': group_url,
                'items': items,
                'has_active': any(item['active'] for item in items),
                'is_open': is_open,
                'id': group_id,
                'raw_name': group_name, # Keep for reordering lookups
            }
    
    return processed_groups

def _sort_sidebar(items, order, id_field='url_name'):
    """Helper to sort sidebar items list based on a list of IDs."""
    if not order or not items:
        return items
    
    # items might be a list or a list-like dict values
    items_list = list(items)
    
    item_map = {item.get(id_field): item for item in items_list if item.get(id_field)}
    sorted_items = []
    
    for id_val in order:
        if id_val in item_map:
            sorted_items.append(item_map.pop(id_val))
    
    # Append any remaining items (newly discovered, etc.)
    sorted_items.extend(item_map.values())
    return sorted_items

def dlux_context(request):
    """
    Unified context processor for the entire Dlux package.
    Combines:
    1. Branding Configuration (APP_CONFIG)
    2. Scope Settings
    3. Sidebar Navigation items
    4. Theme Settings
    """
    context = {}

    # 1. Branding / App Config
    from .utils import build_config_groups, get_system_config, normalize_allowed_fonts
    final_config = get_system_config()
    homepage_config = normalize_homepage_config(final_config.get('homepage_config') or final_config)
    public_homepage = homepage_config['public']
    current_route_name = getattr(getattr(request, 'resolver_match', None), 'url_name', '')

    # 4. Language / i18n (resolved BEFORE branding overrides so we know current_lang)
    from .translations import get_strings

    # Available languages from config (default: English and Arabic)
    languages = final_config.get('localization', {}).get('languages') or final_config.get('languages', {})

    # Resolve active language: preview session → user pref/session override → config default → 'en'
    default_lang = final_config.get('localization', {}).get('default_language') or final_config.get('default_language', 'en')
    allow_user_language_override = bool(
        final_config.get('localization', {}).get(
            'allow_user_language_override',
            final_config.get('allow_user_language_override', True),
        )
    )
    
    current_lang = None
    settings_preview_lang = getattr(request, 'dlux_preview_language', None)
    if settings_preview_lang in languages:
        current_lang = settings_preview_lang
    preview_lang = request.session.get('lang')
    if not current_lang and request.session.get('dlux_force_language_preview') and preview_lang in languages:
        current_lang = preview_lang

    setup_lang = request.session.get('dlux_initial_setup_language')
    if (
        not current_lang
        and current_route_name == 'system_setup'
        and not final_config.get('is_configured', False)
        and setup_lang in languages
    ):
        current_lang = setup_lang

    # 1. User Preference
    if not current_lang and request.user.is_authenticated and hasattr(request.user, 'profile'):
        user_prefs = request.user.profile.preferences or {}
        if not allow_user_language_override:
            user_prefs = {key: value for key, value in user_prefs.items() if key != 'language'}
        elif 'language' in user_prefs:
            current_lang = user_prefs.get('language')
    else:
        user_prefs = {}
    
    # 2. Session Preference (for anonymous users or overrides)
    if not current_lang and allow_user_language_override:
        current_lang = request.session.get('lang')
        
    # 3. Default
    if not current_lang:
        current_lang = default_lang

    # Validate the resolved language exists in available languages
    if current_lang not in languages:
        current_lang = default_lang if default_lang in languages else 'en'

    final_config.update(build_config_groups(final_config, current_lang))

    context['APP_CONFIG'] = final_config
    context['DLUX_VERSION'] = __version__


    # 2. Scope Settings
    # We add this boolean so templates know if the scope feature is ON globally
    scopes_enabled = is_scope_enabled()
    context['scope_settings'] = {'is_enabled': scopes_enabled}
    context['can_view_user_directory'] = user_can_view_user_directory(request.user)
    context['can_view_activity_log'] = user_can_view_activity_log(request.user)
    context['can_view_reports'] = user_can_view_reports(request.user)
    context['can_view_sections'] = user_has_section_view_permission(request.user)
    context['current_user_management_tier'] = get_user_management_tier_state_for_user(request.user)

    # 3. User Preferences (for JS injection & server-side logic)
    user_prefs = {}
    if request.user.is_authenticated and hasattr(request.user, 'profile'):
        user_prefs = request.user.profile.preferences or {}
    if not isinstance(user_prefs, dict):
        user_prefs = {}
    if not allow_user_language_override and not request.session.get('dlux_force_language_preview'):
        user_prefs = {key: value for key, value in user_prefs.items() if key != 'language'}
    user_scope = get_user_scope(request.user) if scopes_enabled else None
    user_prefs = resolve_user_theme_preference(
        user_prefs,
        final_config,
        scope=user_scope,
        scopes_enabled=scopes_enabled,
    )
    navbar_runtime_config = normalize_navbar_config(final_config.get('navbar', {}))
    user_prefs = strip_navbar_mode_preference(user_prefs, navbar_runtime_config)
    default_table_density = final_config.get('default_table_density', DEFAULT_TABLE_DENSITY)
    if default_table_density not in TABLE_DENSITY_VALUES:
        default_table_density = DEFAULT_TABLE_DENSITY
    if user_prefs.get('table_density') not in TABLE_DENSITY_VALUES:
        user_prefs = {**user_prefs, 'table_density': default_table_density}
    # Form density + modal size are per-user overridable (Options), like table
    # density: resolve to the user's value when valid, else the admin default.
    default_form_density = final_config.get('default_form_density', DEFAULT_FORM_DENSITY)
    if default_form_density not in FORM_DENSITY_VALUES:
        default_form_density = DEFAULT_FORM_DENSITY
    if user_prefs.get('form_density') not in FORM_DENSITY_VALUES:
        user_prefs = {**user_prefs, 'form_density': default_form_density}
    default_modal_size = final_config.get('default_modal_size', DEFAULT_MODAL_SIZE)
    if default_modal_size not in MODAL_SIZE_VALUES:
        default_modal_size = DEFAULT_MODAL_SIZE
    if user_prefs.get('modal_size') not in MODAL_SIZE_VALUES:
        user_prefs = {**user_prefs, 'modal_size': default_modal_size}
    user_prefs = resolve_sidebar_density_preference(user_prefs, final_config)
    # Public page theme override: anonymous visitors on the public page see the
    # admin-selected fixed theme instead of the system default / their own pref.
    public_index_theme = _is_public_index(request, final_config)
    public_root_theme = public_homepage['theme']
    if public_index_theme and public_root_theme:
        user_prefs = {**user_prefs, 'theme': public_root_theme}
    context['user_preferences'] = user_prefs # Injected for JS use

    lang_config = languages.get(current_lang, {'name': 'English', 'dir': 'ltr', 'flag': '🇬🇧'})
    current_dir = lang_config.get('dir', 'ltr')

    # Get translated strings (with project-level overrides from config)
    from .translations.runtime import client_strings_version, config_translation_overrides

    project_overrides = config_translation_overrides(final_config)
    dlux_strings = get_strings(current_lang, overrides=project_overrides)
    allowed_theme_names = list(get_effective_allowed_themes(final_config))
    # Ensure the public page theme's stylesheet is emitted even if it is not in
    # the normally-allowed set, so the forced public theme actually applies.
    if public_index_theme and public_root_theme and public_root_theme not in allowed_theme_names:
        allowed_theme_names = [*allowed_theme_names, public_root_theme]
    theme_options = get_theme_options(dlux_strings, allowed_themes=allowed_theme_names)
    context['DLUX_THEME_NAMES'] = allowed_theme_names
    context['DLUX_THEMES'] = theme_options
    # Only the resolved theme's stylesheet is linked; base.html lists the other
    # allowed themes' sheets in an inert <template> the switcher loads from.
    context['DLUX_ACTIVE_THEME'] = next(
        (theme for theme in theme_options if theme['slug'] == user_prefs.get('theme')),
        theme_options[0] if theme_options else None,
    )
    context['theme_preview_css'] = generate_theme_preview_css()
    context['DLUX_TABLE_DENSITIES'] = list(TABLE_DENSITY_CHOICES)
    context['DLUX_MODAL_SIZES'] = list(MODAL_SIZE_CHOICES)
    context['DLUX_URL_PREFIX'] = _dlux_url_prefix()
    context['DLUX_URLS'] = _dlux_client_urls()

    context['CURRENT_LANG'] = current_lang
    context['CURRENT_DIR'] = current_dir
    context['LANGUAGES'] = languages
    context['LANG_CONFIG'] = lang_config
    context['DLUX_STRINGS'] = dlux_strings
    # Pages load the table as a cached script. A settings preview renders a
    # draft the script endpoint cannot see, so it keeps the table inline.
    strings_url = ''
    if not getattr(request, 'dlux_preview', None):
        try:
            strings_url = reverse('dlux_strings', kwargs={
                'lang': current_lang,
                'version': client_strings_version(current_lang, project_overrides),
            })
        except NoReverseMatch:
            strings_url = ''
    context['DLUX_STRINGS_URL'] = strings_url

    # 5. Setup State
    system_setup_required = bool(
        request.user.is_authenticated and
        request.user.is_superuser and
        not final_config.get('is_configured', False)
    )
    context['SYSTEM_SETUP_REQUIRED'] = system_setup_required
    context['SYSTEM_SETUP_URL'] = reverse('system_setup')

    # Initial User Setup (first-login onboarding modal): a non-superuser who hasn't completed
    # it yet, when onboarding is enabled and we're not mid system-setup. Superusers own the
    # system (and run the system-setup wizard), so they are excluded from this user-facing nudge.
    profile_config = final_config.get('profile_config') or {}
    profile_obj = getattr(request.user, 'profile', None) if request.user.is_authenticated else None
    profile_preferences = getattr(profile_obj, 'preferences', {}) if profile_obj is not None else {}
    force_password_change_required = bool(
        isinstance(profile_preferences, dict)
        and profile_preferences.get('force_password_change')
    )
    # ScanLink ships nothing to the page unless the deployment opted in; the
    # helper only exists on operator desktops that installed the tray app.
    from .utils import scanlink_enabled
    context['DLUX_SCANLINK_ENABLED'] = scanlink_enabled()
    from .system.normalizers import normalize_entry_clipboard_config
    clipboard_config = normalize_entry_clipboard_config((final_config.get('extra_config') or {}).get('entry_clipboard'))
    context['DLUX_ENTRY_CLIPBOARD_ENABLED'] = clipboard_config['enabled']
    if context['DLUX_SCANLINK_ENABLED']:
        import json as _json
        from .system.constants import SCANLINK_CONNECT_ORIGINS
        context['scanlink_connect_origins_json'] = _json.dumps(list(SCANLINK_CONNECT_ORIGINS))
        from .utils import scanlink_sites
        context['scanlink_sites'] = scanlink_sites()

    context['DLUX_SHOW_INITIAL_USER_SETUP'] = bool(
        profile_obj is not None
        and not getattr(request.user, 'is_superuser', False)
        and not getattr(profile_obj, 'is_configured', False)
        and not force_password_change_required
        and profile_config.get('onboarding_enabled', True)
        and not system_setup_required
    )

    # 6. Sidebar Context (single tree model shared with setup builder)
    sidebar_tree_pref = user_prefs.get('sidebar_tree', {})
    if not isinstance(sidebar_tree_pref, dict):
        sidebar_tree_pref = {}

    navigation = build_sidebar_navigation(
        lang_code=current_lang,
        sidebar_override=sidebar_tree_pref,
        user=request.user,
        request_path=request.path,
        open_accordions=user_prefs.get('open_accordions', []),
    )

    context['sidebar_entries'] = navigation.get('entries', [])
    context['sidebar_tree_state'] = navigation.get('entries', [])
    context['sidebar_auto_items'] = navigation.get('auto_items', [])
    context['sidebar_extra_groups'] = navigation.get('extra_groups', [])
    sidebar_runtime_config = normalize_sidebar_behavior(final_config.get('sidebar', {}))
    from .utils.authorization import sidebar_shown_to
    sidebar_enabled = sidebar_shown_to(getattr(request, 'user', None), sidebar_runtime_config)
    context['sidebar_enabled'] = sidebar_enabled
    context['sidebar_notification_badges_enabled'] = bool(
        sidebar_enabled
        and sidebar_runtime_config.get('show_notification_badges', True)
        and final_config.get('notifications', {}).get('enabled', True)
    )
    theme_picker_allowed = bool(
        final_config.get('allow_user_theme_override', True) and len(allowed_theme_names) > 1
    )
    # The stored location is intent; the sidebar toolbar can only host the picker
    # while it exists, so an unhostable choice resolves to the titlebar rather
    # than silently dropping the picker.
    sidebar_toolbar_hostable = sidebar_enabled and bool(sidebar_runtime_config.get('show_toolbar', True))
    theme_picker_location = final_config.get('theme_picker_location', DEFAULT_THEME_PICKER_LOCATION)
    if theme_picker_location not in THEME_PICKER_LOCATION_VALUES:
        theme_picker_location = DEFAULT_THEME_PICKER_LOCATION
    if theme_picker_location == DEFAULT_THEME_PICKER_LOCATION and not sidebar_toolbar_hostable:
        theme_picker_location = THEME_PICKER_LOCATION_TITLEBAR
    context['theme_picker_location'] = theme_picker_location
    context['sidebar_theme_picker_enabled'] = bool(
        sidebar_enabled
        and theme_picker_allowed
        and theme_picker_location == DEFAULT_THEME_PICKER_LOCATION
    )
    context['sidebar_theme_toggle_enabled'] = bool(
        context['sidebar_theme_picker_enabled'] and len(allowed_theme_names) == 2
    )
    context['titlebar_theme_picker_enabled'] = bool(
        theme_picker_allowed and theme_picker_location == THEME_PICKER_LOCATION_TITLEBAR
    )
    context['titlebar_theme_toggle_enabled'] = bool(
        context['titlebar_theme_picker_enabled'] and len(allowed_theme_names) == 2
    )
    # The Options themes card is redundant only when the chrome already offers a
    # one-click switch between the two available themes.
    context['options_theme_card_enabled'] = bool(
        theme_picker_allowed
        and not (len(allowed_theme_names) == 2 and context['sidebar_theme_toggle_enabled'])
    )
    context['language_picker_enabled'] = bool(
        final_config.get('allow_user_language_override', True) and len(languages) > 1
    )
    context['sidebar_density_picker_enabled'] = bool(sidebar_enabled and sidebar_runtime_config.get('allow_user_density', True))
    context['sidebar_reorder_enabled'] = bool(sidebar_enabled and sidebar_runtime_config.get('enable_reorder', True))
    context['sidebar_has_sections_manager'] = bool(
        sidebar_enabled and
        sidebar_runtime_config.get('show_sections_manager', True) and
        request.user.is_authenticated and
        has_section_models() and
        context['can_view_sections']
    )
    context['sidebar_toolbar_enabled'] = bool(sidebar_runtime_config.get('show_toolbar', True)) and any([
        context['sidebar_theme_picker_enabled'],
        context['sidebar_density_picker_enabled'],
        context['sidebar_reorder_enabled'],
        context['sidebar_has_sections_manager'],
    ])
    navbar_enabled = bool(navbar_runtime_config.get('enabled', False)) and current_route_name != 'system_setup'
    context['navbar_enabled'] = navbar_enabled
    context['navbar_mode'] = resolve_navbar_mode(user_prefs, navbar_runtime_config)
    context['navbar'] = {
        **navbar_runtime_config,
        'enabled': navbar_enabled,
        'mode': context['navbar_mode'],
    }

    # 7. Sidebar State (Collapsed/Expanded)
    # Prioritize DB preference if available, else session, else default
    session_collapsed = request.session.get('sidebarCollapsed', False)
    db_collapsed, user_prefs = resolve_sidebar_collapsed_preference(user_prefs, final_config, session_collapsed=session_collapsed)
    context['sidebar_collapsed'] = db_collapsed
    context['sidebar_density'] = user_prefs.get('sidebar_density', sidebar_runtime_config.get('density', 'balanced'))
    context['user_preferences'] = user_prefs
    context['config'] = final_config
    context['client_config'] = {key: final_config.get(key) for key in CLIENT_CONFIG_KEYS}
    context['user'] = request.user
    context['languages'] = languages
    context['translations'] = dlux_strings
    context['sidebar'] = {
        **sidebar_runtime_config,
        # Render-only: arrows and chevrons point "at" the sidebar, so they have to
        # be mirrored in RTL. Not stored — derived from the chosen glyph.
        'toggle_icon_directional': (
            sidebar_runtime_config.get('toggle_icon') in SIDEBAR_TOGGLE_DIRECTIONAL_ICONS
        ),
        'entries': context['sidebar_entries'],
        'auto_items': context['sidebar_auto_items'],
        'extra_groups': context['sidebar_extra_groups'],
    }
    context['titlebar'] = final_config.get('appearance', {}).get('titlebar', final_config.get('titlebar', {}))
    context['search'] = final_config.get('search_config') or final_config.get('search') or {}
    try:
        from .notifications import get_notification_context, get_request_flash_notifications

        notification_context = get_notification_context(request)
        context['dlux_notification_config'] = notification_context.get('config', final_config.get('notifications', {}))
        context['dlux_notifications'] = notification_context.get('items', [])
        context['dlux_notifications_enabled'] = notification_context.get('enabled', False)
        context['dlux_unread_notifications_count'] = notification_context.get('unread_count', 0)
        context['dlux_unread_notifications_level'] = notification_context.get('unread_level', '')
        annotate_sidebar_notification_counts(
            context['sidebar_entries'],
            notification_context.get('section_counts', {}),
        )
        context['dlux_flash_notifications'] = get_request_flash_notifications(request)
    except Exception:
        context['dlux_notification_config'] = final_config.get('notifications', {})
        context['dlux_notifications'] = []
        context['dlux_notifications_enabled'] = False
        context['dlux_unread_notifications_count'] = 0
        context['dlux_unread_notifications_level'] = ''
        annotate_sidebar_notification_counts(context['sidebar_entries'], {})
        context['dlux_flash_notifications'] = []
    context['titlebar_actions'] = _build_titlebar_actions(request, context, final_config, dlux_strings)
    is_public_index = _is_public_index(request, final_config)
    context['dlux_is_public_index'] = is_public_index
    context['hide_titlebar_for_public_index'] = bool(
        is_public_index and not public_homepage['show_titlebar']
    )
    # Sidebar visibility: always for authenticated users; for anonymous public page
    # visitors only when explicitly enabled. Replaces the old base.html hardcode
    # that hid the sidebar for every unauthenticated user.
    _user = getattr(request, 'user', None)
    _is_authenticated = bool(_user and getattr(_user, 'is_authenticated', False))
    context['dlux_show_sidebar'] = bool(
        context.get('sidebar_enabled', True)
        and (
            _is_authenticated
            or (is_public_index and public_homepage['show_sidebar'])
        )
    )
    # 8. Font Resolution
    from .fonts import (
        generate_font_face_css,
        get_available_fonts,
        get_default_font_family,
        get_font_by_slug,
        resolve_font_slug,
    )
    available_fonts = get_available_fonts()
    allowed_fonts = normalize_allowed_fonts(final_config.get('allowed_fonts'))
    # base.html links the page stylesheet; font_face_css stays for project
    # templates that print the rules themselves (PDF renders).
    context['font_face_css'] = generate_font_face_css(allowed_fonts)
    try:
        context['DLUX_PAGE_STYLES_URL'] = reverse('dlux_page_styles', kwargs={'version': page_stylesheet_version()})
    except NoReverseMatch:
        context['DLUX_PAGE_STYLES_URL'] = ''
    context['default_font_family'] = get_default_font_family()
    context['font_families'] = {
        font['slug']: font['family']
        for font in available_fonts
    }
    context['option_fonts'] = [font for font in available_fonts if font.get('slug') in allowed_fonts]
    
    allow_user_font_override = bool(final_config.get('allow_user_font_override', True))
    active_font = resolve_font_slug(
        allowed_fonts,
        final_config.get('default_fonts'),
        current_lang,
        preferred=user_prefs.get('font') if allow_user_font_override else None,
    )

    active_font_config = get_font_by_slug(active_font) if active_font else None
    context['active_font'] = active_font
    context['active_font_family'] = (
        active_font_config.get('family')
        if active_font_config
        else get_default_font_family()
    )
    context['font_picker_enabled'] = bool(allow_user_font_override and len(allowed_fonts) > 1)
    
    return context

def clear_sidebar_cache():
    """
    Clear the sidebar items cache.
    Call this when models or URLs change and sidebar needs refresh.
    """
    from .discovery import bump_sidebar_cache_version

    bump_sidebar_cache_version()
