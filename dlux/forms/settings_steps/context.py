"""What the steps of one settings form read beside their own fields: the site's configuration,
its texts, languages and page lists. Each is worked out when a step first asks for it."""

from django.conf import settings
from django.utils.functional import cached_property

from ...system.defaults import default_sidebar_config
from ...system.normalizers import normalize_language_catalog
from ...translations import get_current_language_code, get_strings
from ... import utils


def is_new(row):
    """A row nobody saved yet: the project's own configuration speaks for it."""
    return not getattr(row, 'pk', None) and not getattr(row, 'is_configured', False)


class SettingsContext:
    def __init__(self, row, *, request=None, mode='modal', posted_languages=None):
        self.row = row
        # The languages of a first setup that is sent, not saved yet; None in a window.
        self.posted_languages = posted_languages
        self.request = request
        self.mode = mode

    @cached_property
    def config(self):
        return utils.get_system_config()

    @cached_property
    def project(self):
        """What the project's own code configures (``DLUX_CONFIG``), without what is stored."""
        return getattr(settings, 'DLUX_CONFIG', None) or {}

    @cached_property
    def strings(self):
        return get_strings()

    def stored(self, row, column, name):
        """The ``column`` of ``row``, or what the configuration holds under ``name`` while the row has nothing."""
        given = self.config.get(name, {})
        return (given if is_new(row) else getattr(row, column, None)) or given

    @cached_property
    def languages(self):
        """The languages a text is asked for in."""
        languages = normalize_language_catalog(self.config.get('languages', {}))
        if isinstance(self.row.languages, dict):
            languages = normalize_language_catalog(languages, self.row.languages)
        return languages

    @cached_property
    def offered_languages(self):
        """The languages as the Languages step shows them, for its own table and for the editors of labels."""
        if self.posted_languages is not None:
            return normalize_language_catalog(self.posted_languages)
        stored = self.row.languages if self.row.pk and isinstance(self.row.languages, dict) else None
        return normalize_language_catalog(stored or self.config.get('languages', {}))

    @cached_property
    def default_language(self):
        return self.row.default_language or self.config.get('default_language', 'en')

    @cached_property
    def shown_language(self):
        """The language the person reads now. An editor lists pages in it, whatever the site's default is."""
        return get_current_language_code(self.request) or self.default_language

    @cached_property
    def sidebar(self):
        return self.sidebar_of(self.row)

    def sidebar_of(self, row):
        """The sidebar as stored, or as the project configures it. What is stored may be from before one of the
        choices was there: the project's configuration speaks for that one, so the window shows what it says."""
        from ...discovery import sanitize_sidebar_config

        in_force = self.config.get('sidebar', {})
        choices = default_sidebar_config().keys() - {'entries', 'home_url_name'}
        stored = row.sidebar_config and {
            **{key: value for key, value in in_force.items() if key in choices}, **row.sidebar_config}
        sidebar = sanitize_sidebar_config(stored or in_force, allow_system_items=True)
        sidebar['home_url_name'] = None
        return sidebar

    @cached_property
    def mail_status(self):
        """What a message sent now would find, as the stored settings have it."""
        return utils.get_email_service_status()

    @cached_property
    def mail_unlocked(self):
        """Whether a test message has arrived over the stored connection."""
        return utils.email_features_unlocked()

    @cached_property
    def images(self):
        """The images that can be chosen."""
        from django.apps import apps

        return list(apps.get_model('dlux', 'ManagedAsset').objects.filter(
            kind='image', is_active=True).order_by('title', 'pk'))
