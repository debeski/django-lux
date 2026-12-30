"""The SystemSettings singleton and its config-group plumbing."""

from copy import deepcopy

from django.db import models
from django.utils.module_loading import import_string

from ..system.constants import DEFAULT_HOME_URL, TABLE_CONFIG_KEYS
from ..system.table_columns import normalize_tables_config, with_kept_tables
from ..system.defaults import (
    default_auth_config as _default_auth_config,
    default_backup_config as _default_backup_config,
    default_client_ip_config as _default_client_ip_config,
    default_email_config as _default_email_config,
    default_extra_config as _default_extra_config,
    default_homepage_config as _default_homepage_config,
    default_language_config as _default_language_config,
    default_layout_config as _default_layout_config,
    default_login_config as _default_login_config,
    default_navbar_config as _default_navbar_config,
    default_notification_config as _default_notification_config,
    default_public_root_config as _default_public_root_config,
    default_registration_config as _default_registration_config,
    default_search_config as _default_search_config,
    default_theme_config as _default_theme_config,
    default_titlebar_config as _default_titlebar_config,
    default_typography_config as _default_typography_config,
    default_log_config as _default_log_config,
    default_profile_config as _default_profile_config,
)
from ..system.registry import get_config_aliases, get_config_defaults, get_flat_config_fields
from ..system.normalizers import homepage_in_old_columns, normalize_homepage_config, normalize_search_config
from ..system.old_names import MOVED_SWITCHES, RENAMED_SWITCHES, moved_switches, settle_moved_switches, settle_names
from ..system.settings_keys import with_unknown_keys, write_mirrors

from .base import SingletonModel


def default_allowed_fonts():
    return _default_typography_config()['allowed_fonts']


def default_allowed_themes():
    return _default_theme_config()['allowed_themes']


def default_titlebar_config():
    return _default_titlebar_config()


def default_navbar_config():
    return _default_navbar_config()


def default_auth_config():
    """Authentication & session-security policy, consolidated into one JSON field."""
    return _default_auth_config()


def default_backup_config():
    return _default_backup_config()


def default_email_config():
    return _default_email_config()


def default_registration_config():
    return _default_registration_config()


def default_public_root_config():
    return _default_public_root_config()


def default_homepage_config():
    return _default_homepage_config()


def default_client_ip_config():
    return _default_client_ip_config()


def default_notification_config():
    return _default_notification_config()


def default_search_config():
    return _default_search_config()


def default_layout_config():
    return _default_layout_config()


def default_language_config():
    return _default_language_config()


def default_theme_config():
    return _default_theme_config()


def default_typography_config():
    return _default_typography_config()


def default_login_config():
    return _default_login_config()


def default_extra_config():
    return _default_extra_config()


def default_log_config():
    return _default_log_config()


def default_profile_config():
    return _default_profile_config()


_SYSTEM_SETTINGS_CONFIG_DEFAULTS = get_config_defaults()


_SYSTEM_SETTINGS_FLAT_CONFIG_FIELDS = get_flat_config_fields()


def _system_settings_config_get(instance, config_field, key):
    config = getattr(instance, config_field, None)
    if not isinstance(config, dict):
        config = {}
    default_factory = _SYSTEM_SETTINGS_CONFIG_DEFAULTS.get(config_field, dict)
    defaults = default_factory()
    if config_field == 'tables_config' and key not in config:
        legacy = instance.layout_config if isinstance(instance.layout_config, dict) else {}
        return legacy.get(key, defaults.get(key))
    return config.get(key, defaults.get(key))


def _system_settings_config_set(instance, config_field, key, value):
    config = getattr(instance, config_field, None)
    if not isinstance(config, dict):
        config = {}
    config = dict(config)
    config[key] = value
    setattr(instance, config_field, config)
    if config_field == 'tables_config':
        legacy = dict(instance.layout_config) if isinstance(instance.layout_config, dict) else {}
        instance.layout_config = {**legacy, key: value}


def _system_settings_config_property(config_field, key):
    return property(
        lambda self: _system_settings_config_get(self, config_field, key),
        lambda self, value: _system_settings_config_set(self, config_field, key, value),
    )


# What tells the homepage of a stored row (``homepage_in_old_columns``).
_HOMEPAGE_COLUMNS = ('homepage_config', 'home_url', 'public_root_config', 'profile_config', 'is_configured')
# The columns a switch moved between (``MOVED_SWITCHES``).
_MOVED_COLUMNS = tuple(dict.fromkeys(place[0] for places in MOVED_SWITCHES for place in places))


def _moved_switches_of_project():
    """What the project's configuration says about a switch that moved, for a row that says nothing."""
    from django.conf import settings

    project = getattr(settings, 'DLUX_CONFIG', None)
    aliases = get_config_aliases()
    return moved_switches({
        aliases.get(name, name): group for name, group in (project if isinstance(project, dict) else {}).items()
    })


class SystemSettings(SingletonModel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._remember_table_configs()

    def _remember_table_configs(self):
        self.tables_before_save = getattr(self, '_table_config_snapshot', {}).get('tables_config')
        self._table_config_snapshot = {
            name: deepcopy(self.__dict__[name])
            for name in ('tables_config', 'layout_config') if name in self.__dict__
        }

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        row = super().from_db(db, field_names, values, **kwargs)
        for column in RENAMED_SWITCHES:
            if column in row.__dict__:
                setattr(row, column, settle_names(column, getattr(row, column)))
        if row.__dict__.keys() >= set(_MOVED_COLUMNS):
            row._settle_moved_switches(project=True)
        if row.__dict__.keys() >= set(_HOMEPAGE_COLUMNS) and (homepage := homepage_in_old_columns(row.__dict__)):
            row.homepage_config = with_unknown_keys('homepage_config', row.homepage_config, homepage)
        if row.__dict__.get('tables_kept') and 'tables_config' in row.__dict__:
            row.tables_config = with_kept_tables(row.tables_config, row.tables_kept)
            row._remember_table_configs()
        return row

    def _settle_moved_switches(self, before=None, project=False):
        """Make both names of a moved switch say the same."""
        columns = {name: getattr(self, name) for name in _MOVED_COLUMNS}
        if project:
            # A newer key takes its default when a group is normalized, which would hide what the project says.
            for (column, name), on in _moved_switches_of_project().items():
                if columns[column] and (column, name) not in moved_switches(columns):
                    columns[column] = {**columns[column], name: on}
                    setattr(self, column, columns[column])
        for name, value in settle_moved_switches(columns, before).items():
            setattr(self, name, value)

    @classmethod
    def load(cls):
        instance = super().load()
        stale_cache = not hasattr(instance, '_table_config_snapshot')
        if stale_cache:
            instance.refresh_from_db()
        legacy = instance.layout_config if isinstance(instance.layout_config, dict) else {}
        canonical = with_kept_tables(
            instance.tables_config if isinstance(instance.tables_config, dict) else {}, instance.tables_kept)
        # Over what is stored, which may hold a key this version does not know.
        instance.tables_config = {**canonical, **normalize_tables_config({
            **{key: legacy[key] for key in TABLE_CONFIG_KEYS if key in legacy}, **canonical,
        })}
        instance.layout_config = {**legacy, **{key: instance.tables_config[key] for key in TABLE_CONFIG_KEYS}}
        instance._remember_table_configs()
        if stale_cache:
            instance.refresh_cache()
        return instance

    system_names = models.JSONField(default=dict, blank=True, verbose_name="System Names by Language")
    logo = models.ImageField(upload_to='dlux/branding/', null=True, blank=True, verbose_name="System Logo (Logo)")
    favicon = models.ImageField(upload_to='dlux/branding/', null=True, blank=True, verbose_name="Site Icon (Favicon)")
    logo_asset = models.ForeignKey(
        'dlux.ManagedAsset',
        on_delete=models.PROTECT,
        related_name='system_logo_uses',
        null=True,
        blank=True,
        verbose_name="System Logo Asset",
    )
    login_logo_asset = models.ForeignKey(
        'dlux.ManagedAsset',
        on_delete=models.PROTECT,
        related_name='login_logo_uses',
        null=True,
        blank=True,
        verbose_name="Login Logo Asset",
    )
    favicon_asset = models.ForeignKey(
        'dlux.ManagedAsset',
        on_delete=models.PROTECT,
        related_name='favicon_uses',
        null=True,
        blank=True,
        verbose_name="Favicon Asset",
    )
    login_background_asset = models.ForeignKey(
        'dlux.ManagedAsset',
        on_delete=models.PROTECT,
        related_name='login_background_uses',
        null=True,
        blank=True,
        verbose_name="Login Background Asset",
    )
    default_language = models.CharField(max_length=10, default='en', verbose_name="Default Language")
    default_theme = models.CharField(max_length=20, default='light', verbose_name="Default Theme")
    home_url = models.CharField(max_length=255, default=DEFAULT_HOME_URL, verbose_name="Home URL")
    is_configured = models.BooleanField(default=False, verbose_name="Is Configured")
    # Whether the Options style in `layout_config` was chosen (dlux.system.options_style). Not a key of
    # that group: an earlier release drops the keys it does not know.
    options_style_rev = models.PositiveSmallIntegerField(default=0, db_default=0, verbose_name="Options Style Revision")
    auth_config = models.JSONField(default=default_auth_config, blank=True, verbose_name="Authentication Configuration")
    email_config = models.JSONField(default=default_email_config, blank=True, verbose_name="Email Configuration")
    registration_config = models.JSONField(default=default_registration_config, blank=True, verbose_name="Registration Configuration")
    public_root_config = models.JSONField(default=default_public_root_config, blank=True, verbose_name="Public Page Configuration")
    homepage_config = models.JSONField(
        default=default_homepage_config,
        # The column default of migration 0016. A newer key is filled in on reading, not here.
        db_default={
            'default_url': '/accounts/profile/',
            'allow_user_override': False,
            'public': {
                'enabled': False,
                'separate_url': False,
                'url': '',
                'theme': '',
                'title': '',
                'meta_description': '',
                'show_titlebar': False,
                'show_sidebar': False,
            },
        },
        blank=True,
        verbose_name="Homepage Configuration",
    )
    client_ip_config = models.JSONField(default=default_client_ip_config, blank=True, verbose_name="Client IP Configuration")
    notification_config = models.JSONField(default=default_notification_config, blank=True, verbose_name="Notification Configuration")
    layout_config = models.JSONField(default=default_layout_config, blank=True, verbose_name="Layout Configuration")
    language_config = models.JSONField(default=default_language_config, blank=True, verbose_name="Language Configuration")
    theme_config = models.JSONField(default=default_theme_config, blank=True, verbose_name="Theme Configuration")
    typography_config = models.JSONField(default=default_typography_config, blank=True, verbose_name="Typography Configuration")
    login_config = models.JSONField(default=default_login_config, blank=True, verbose_name="Login Page Configuration")
    titlebar_config = models.JSONField(default=default_titlebar_config, blank=True, verbose_name="Titlebar Configuration")
    search_config = models.JSONField(
        default=default_search_config,
        db_default=default_search_config(),
        blank=True,
        verbose_name="Search Configuration",
    )
    sidebar_config = models.JSONField(default=dict, blank=True, verbose_name="Sidebar Configuration")
    bottom_bar_config = models.JSONField(default=dict, db_default={}, blank=True, verbose_name="Bottom Bar Configuration")
    ribbon_config = models.JSONField(default=dict, db_default={}, blank=True, verbose_name="Ribbon Configuration")
    tables_config = models.JSONField(default=dict, db_default={}, blank=True, verbose_name="Tables Configuration")
    # A copy of `KEPT_KEYS` of `tables_config`: an earlier release drops the keys it does not know there.
    tables_kept = models.JSONField(null=True, blank=True, editable=False, verbose_name="Tables Configuration Kept")
    navbar_config = models.JSONField(default=default_navbar_config, blank=True, verbose_name="Nav Bar Configuration")
    log_config = models.JSONField(default=default_log_config, blank=True, verbose_name="Logging Configuration")
    profile_config = models.JSONField(default=default_profile_config, blank=True, verbose_name="Profile Page Configuration")
    backup_config = models.JSONField(default=default_backup_config, blank=True, verbose_name="Backup Configuration")
    extra_config = models.JSONField(default=default_extra_config, blank=True, verbose_name="Extra Configuration")

    class Meta:
        verbose_name = "System Settings"
        verbose_name_plural = "System Settings"

    def __str__(self):
        return "System Settings"

    def _legacy_homepage_config(self):
        profile = self.profile_config if isinstance(self.profile_config, dict) else {}
        return normalize_homepage_config({
            'home_url': self.home_url,
            **dict(self.public_root_config or {}),
            'allow_user_home_url': profile.get('allow_user_home_url', False),
        })

    def _set_homepage(self, homepage):
        self.homepage_config = with_unknown_keys(
            'homepage_config', self.homepage_config, normalize_homepage_config(homepage))
        write_mirrors(self, 'homepage_config')

    def _legacy_search_config(self):
        return normalize_search_config(self.titlebar_config or {})

    def _set_search(self, search):
        self.search_config = with_unknown_keys('search_config', self.search_config, normalize_search_config(search))
        write_mirrors(self, 'search_config')

    def _sync_compat_configs(self, update_fields):
        """Work out which copy of a mirrored setting was changed, for a save that does not say so;
        the columns in which a moved switch differs from what is stored."""
        requested = set(update_fields or ())
        requested.update(
            _SYSTEM_SETTINGS_FLAT_CONFIG_FIELDS.get(field_name, (field_name, None))[0]
            for field_name in tuple(requested)
        )
        previous = None
        if self.pk and not self._state.adding:
            previous = type(self).objects.filter(pk=self.pk).values(
                *_HOMEPAGE_COLUMNS, 'search_config', 'titlebar_config',
                'tables_config', 'layout_config', *RENAMED_SWITCHES, 'sidebar_config',
            ).first()

        for column in RENAMED_SWITCHES:
            setattr(self, column, settle_names(column, getattr(self, column), before=(previous or {}).get(column)))
        self._settle_moved_switches(before=previous)
        # A save of one of their columns alone would leave the other name behind.
        stored = {name: (previous or {}).get(name) or {} for name in _MOVED_COLUMNS}
        moved = {
            column for places in MOVED_SWITCHES for column, name in places
            if (getattr(self, column) or {}).get(name) is not stored[column].get(name)
        }

        tables = dict(self.tables_config) if isinstance(self.tables_config, dict) else {}
        layout = dict(self.layout_config) if isinstance(self.layout_config, dict) else {}
        snapshot = getattr(self, '_table_config_snapshot', {})
        old_tables = snapshot.get('tables_config', (previous or {}).get('tables_config')) or {}
        old_layout = snapshot.get('layout_config', (previous or {}).get('layout_config')) or {}
        canonical_changed = tables != old_tables or 'tables_config' in requested
        for key in TABLE_CONFIG_KEYS:
            legacy_changed = layout.get(key) != old_layout.get(key) or 'layout_config' in requested
            if key in layout and (key not in tables or (legacy_changed and not canonical_changed)):
                tables[key] = layout[key]
        self.tables_config = with_unknown_keys('tables_config', tables, normalize_tables_config(tables))
        write_mirrors(self, 'tables_config')

        canonical_home = normalize_homepage_config(self.homepage_config)
        legacy_home = self._legacy_homepage_config()
        if 'homepage_config' in requested:
            selected_home = canonical_home
        elif requested.intersection({'home_url', 'public_root_config', 'profile_config'}):
            selected_home = legacy_home
        elif previous:
            old_canonical_home = homepage_in_old_columns(previous) or normalize_homepage_config(previous['homepage_config'])
            old_profile = previous.get('profile_config') or {}
            old_legacy_home = normalize_homepage_config({
                'home_url': previous.get('home_url'),
                **dict(previous.get('public_root_config') or {}),
                'allow_user_home_url': old_profile.get('allow_user_home_url', False),
            })
            selected_home = canonical_home if canonical_home != old_canonical_home else legacy_home
            if canonical_home == old_canonical_home and legacy_home == old_legacy_home:
                selected_home = canonical_home
        else:
            selected_home = canonical_home if canonical_home != default_homepage_config() else legacy_home
        self._set_homepage(selected_home)

        canonical_search = normalize_search_config(self.search_config)
        legacy_search = self._legacy_search_config()
        if 'search_config' in requested:
            selected_search = canonical_search
        elif 'titlebar_config' in requested:
            selected_search = legacy_search
        elif previous:
            old_canonical_search = normalize_search_config(previous.get('search_config'))
            old_legacy_search = normalize_search_config(previous.get('titlebar_config'))
            selected_search = canonical_search if canonical_search != old_canonical_search else legacy_search
            if canonical_search == old_canonical_search and legacy_search == old_legacy_search:
                selected_search = canonical_search
        else:
            selected_search = canonical_search if canonical_search != default_search_config() else legacy_search
        self._set_search(selected_search)
        return moved

    def _keep_main_language(self, update_fields):
        """The main language of second texts, written down where another default language would turn it unseen. Was it?"""
        if self._state.adding or (update_fields is not None and 'default_language' not in update_fields):
            return False
        # By name: what holds the texts reads this model.
        keep_main_language = import_string('dlux.second_labels.keep_main_language')
        before = type(self).objects.filter(pk=self.pk).only('default_language', 'is_configured').first()
        if (tables := keep_main_language(before, self)) is None:
            return False
        self.tables_config = with_unknown_keys('tables_config', self.tables_config, tables)
        return True

    def save(self, *args, mirror_from=None, **kwargs):
        """``mirror_from`` names the columns whose older copies follow them (``system.settings_keys.MIRRORS``),
        and nothing else is synchronized. Without it, the copy that was changed wins."""
        update_fields = kwargs.get('update_fields')
        if self._keep_main_language(update_fields):
            mirror_from = mirror_from if mirror_from is None else (*mirror_from, 'tables_config')
            if update_fields is not None:
                update_fields = kwargs['update_fields'] = [*update_fields, 'tables_config']
        if mirror_from is not None:
            copies = [column for source in mirror_from for column in write_mirrors(self, source)]
            if update_fields is not None:
                kwargs['update_fields'] = list(dict.fromkeys([*update_fields, *copies]))
            self._remember_table_configs()
            super().save(*args, **kwargs)
            return
        moved = self._sync_compat_configs(update_fields)
        if update_fields is not None:
            update_fields = list(update_fields)
            requested_storage = {
                _SYSTEM_SETTINGS_FLAT_CONFIG_FIELDS.get(field_name, (field_name, None))[0]
                for field_name in update_fields
            }
            if requested_storage.intersection({'homepage_config', 'home_url', 'public_root_config', 'profile_config'}):
                update_fields.extend(('homepage_config', 'home_url', 'public_root_config', 'profile_config'))
            if requested_storage.intersection({'search_config', 'titlebar_config'}):
                update_fields.extend(('search_config', 'titlebar_config'))
            if set(update_fields).union(requested_storage).intersection(_MOVED_COLUMNS):
                update_fields.extend(sorted(moved))
            if requested_storage.intersection({'tables_config', 'layout_config'}):
                update_fields.extend(('tables_config', 'layout_config', 'tables_kept'))
            normalized_update_fields = []
            for field_name in update_fields:
                config_field = _SYSTEM_SETTINGS_FLAT_CONFIG_FIELDS.get(field_name, (field_name, None))[0]
                if config_field not in normalized_update_fields:
                    normalized_update_fields.append(config_field)
            kwargs['update_fields'] = normalized_update_fields
        self._remember_table_configs()
        super().save(*args, **kwargs)


for _flat_name, (_config_field, _config_key) in _SYSTEM_SETTINGS_FLAT_CONFIG_FIELDS.items():
    setattr(SystemSettings, _flat_name, _system_settings_config_property(_config_field, _config_key))


class SystemSettingsSnapshot(models.Model):
    """The settings payload as it stood immediately before an import was applied.

    Applying a config file to a live, populated system is the one operation here
    that can quietly overwrite a lot at once. The Options-page import writes one
    of these first, so "revert" is a real action rather than a promise — the
    payload is a full `export_system_settings_payload()` result, which the same
    importer can feed straight back in.

    Kept deliberately small and append-only: rows are cheap, and an operator
    looking for "what did I import last Tuesday" is better served by history
    than by a single overwritten slot.
    """

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    created_by = models.ForeignKey(
        'auth.User', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='dlux_settings_snapshots',
    )
    reason = models.CharField(max_length=64, default='config_import')
    # The pre-change export payload, verbatim.
    payload = models.JSONField(default=dict, blank=True)
    # What the operator chose to apply, for the audit trail.
    applied_keys = models.JSONField(default=list, blank=True)
    reverted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "System Settings Snapshot"
        verbose_name_plural = "System Settings Snapshots"
        ordering = ('-created_at',)

    def __str__(self):
        return f"Settings snapshot {self.created_at:%Y-%m-%d %H:%M}"
