"""Abstract bases and custom fields every Dlux model builds on."""

from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.cache import cache
from ..system.constants import TABLE_DENSITY_VALUES
from ..system.normalizers import normalize_policy_text
from ..managers import ScopedManager, ScopedQuerySet

from ._shared import logger
from .soft_delete_signals import restored, soft_deleted


SINGLETON_CACHE_SECONDS = 86400
#: The key in the anchor a release from 1.17 keeps under a singleton's class name.
SINGLETON_ANCHOR_FIELD = 'dlux_singleton_anchor'


class SingletonModel(models.Model):
    # A new value on every save, written in the same statement as the fields. The
    # cached row carries the value it was read or saved with, and load() matches it
    # against the database once per request, so an entry a save could not replace
    # (the cache was down, the transaction rolled back, a racing save wrote last)
    # is a miss rather than a stale row served until it expires.
    cache_revision = models.CharField(max_length=32, default='', db_default='', editable=False)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        import uuid

        self.pk = 1
        update_fields = kwargs.get('update_fields')
        if update_fields is not None:
            update_fields = list(update_fields)
        if update_fields is None or update_fields:
            self.cache_revision = uuid.uuid4().hex
            if update_fields and 'cache_revision' not in update_fields:
                kwargs['update_fields'] = [*update_fields, 'cache_revision']
        super().save(*args, **kwargs)
        self.refresh_cache()

    def delete(self, *args, **kwargs):
        pass

    @classmethod
    def _verification_scope(cls):
        """Where a "row already verified" mark lives: the current request.

        Outside a request — a management command, a shell, a task — there is no
        scope, so the probe runs every time exactly as it always did.
        """
        try:
            from ..middleware import get_current_request

            return get_current_request()
        except Exception:
            return None

    @classmethod
    def _row_verified_this_request(cls):
        scope = cls._verification_scope()
        if scope is None:
            return False
        return cls.__name__ in getattr(scope, '_dlux_singleton_verified', ())

    @classmethod
    def _mark_row_verified(cls):
        scope = cls._verification_scope()
        if scope is None:
            return
        seen = getattr(scope, '_dlux_singleton_verified', None)
        if seen is None:
            seen = set()
            try:
                scope._dlux_singleton_verified = seen
            except Exception:
                # A request object that refuses attributes just keeps probing.
                return
        seen.add(cls.__name__)

    @classmethod
    def load(cls):
        if cls.__name__ == 'SystemSettings':
            from ..system.preview_state import current_draft

            draft = current_draft()
            if draft is not None:
                return draft
        # A cache that is down or holds an unusable entry must never bubble up:
        # callers such as get_system_config() would then treat the system as
        # unconfigured and bounce users into the setup wizard.
        obj = cls.cached()

        if obj is not None and not cls._row_verified_this_request():
            # Guard against a cache that outlived its row — a dropped and
            # recreated database, a restore, a wiped dev volume — or that
            # describes an earlier save of it: the revision no longer matches.
            #
            # Once per request, not once per call. `load()` is reached for every
            # translated string, so probing each time cost 106 of the 239 queries
            # on a 500-row list page while asking the same question every time.
            # A row cannot vanish part-way through a request in any way this
            # check would save us from, and the very next request re-verifies.
            try:
                if cls._entry_is_current(obj):
                    cls._mark_row_verified()
                else:
                    obj = None
            except Exception:
                obj = None

        if not obj:
            obj, created = cls.objects.get_or_create(pk=1)
            if created:
                # Seed from codebase DLUX_CONFIG if available
                config = getattr(settings, 'DLUX_CONFIG', {})
                try:
                    from ..utils.config import expand_system_config_groups

                    config = expand_system_config_groups(config)
                except Exception:
                    if not isinstance(config, dict):
                        config = {}
                if hasattr(obj, 'system_names') and isinstance(config.get('system_names'), dict):
                    obj.system_names = config.get('system_names')
                if 'default_language' in config:
                    obj.default_language = config.get('default_language')
                if 'default_theme' in config:
                    obj.default_theme = config.get('default_theme')
                if hasattr(obj, 'default_table_density') and config.get('default_table_density') in TABLE_DENSITY_VALUES:
                    obj.default_table_density = config.get('default_table_density')
                if 'home_url' in config:
                    obj.home_url = config.get('home_url') or obj.home_url
                if hasattr(obj, 'homepage_config') and isinstance(config.get('homepage_config'), dict):
                    obj.homepage_config = config.get('homepage_config')
                if hasattr(obj, 'languages') and isinstance(config.get('languages'), dict):
                    obj.languages = config.get('languages')
                if hasattr(obj, 'translations_override') and isinstance(config.get('translations'), dict):
                    obj.translations_override = config.get('translations')
                if hasattr(obj, 'sidebar_config') and isinstance(config.get('sidebar'), dict):
                    obj.sidebar_config = config.get('sidebar')
                if hasattr(obj, 'email_config') and isinstance(config.get('email_config'), dict):
                    obj.email_config = config.get('email_config')
                if hasattr(obj, 'allowed_themes') and isinstance(config.get('allowed_themes'), (list, tuple, set)):
                    obj.allowed_themes = list(config.get('allowed_themes'))
                if hasattr(obj, 'allow_user_theme_override') and 'allow_user_theme_override' in config:
                    obj.allow_user_theme_override = bool(config.get('allow_user_theme_override'))
                if hasattr(obj, 'allow_user_language_override') and 'allow_user_language_override' in config:
                    obj.allow_user_language_override = bool(config.get('allow_user_language_override'))
                if hasattr(obj, 'titlebar_config') and isinstance(config.get('titlebar'), dict):
                    obj.titlebar_config = config.get('titlebar')
                if hasattr(obj, 'search_config') and isinstance(config.get('search_config'), dict):
                    obj.search_config = config.get('search_config')
                if hasattr(obj, 'navbar_config') and isinstance(config.get('navbar'), dict):
                    obj.navbar_config = config.get('navbar')
                if hasattr(obj, 'notification_config'):
                    notifications = config.get('notifications', config.get('notification_config', None))
                    if isinstance(notifications, dict):
                        obj.notification_config = notifications
                if hasattr(obj, 'backup_config'):
                    backup = config.get('backup_config', config.get('backup'))
                    if isinstance(backup, dict):
                        obj.backup_config = backup
                if hasattr(obj, 'auth_config'):
                    auth = dict(obj.auth_config or {})
                    for auth_key in ('email_2fa', 'forgot_password_enabled', 'prevent_multiple_active_sessions', 'login_lockout_enabled', 'enforce_strong_passwords', 'purge_session_on_exit', 'captcha_enabled', 'inactivity_timeout_enabled'):
                        if auth_key in config:
                            auth[auth_key] = bool(config.get(auth_key))
                    for auth_key in (
                        'login_lockout_threshold',
                        'login_lockout_window_minutes',
                        'login_lockout_duration_minutes',
                        'strong_password_min_length',
                        'inactivity_timeout_minutes',
                        'email_code_lifetime_minutes',
                        'email_code_max_attempts',
                        'email_code_resend_cooldown_seconds',
                    ):
                        if auth_key in config:
                            try:
                                auth[auth_key] = int(config.get(auth_key))
                            except (TypeError, ValueError):
                                pass
                    obj.auth_config = auth
                if hasattr(obj, 'public_root') and 'public_root' in config:
                    obj.public_root = bool(config.get('public_root'))
                if hasattr(obj, 'public_root_split_enabled') and 'public_root_split_enabled' in config:
                    obj.public_root_split_enabled = bool(config.get('public_root_split_enabled'))
                if hasattr(obj, 'public_root_url') and 'public_root_url' in config:
                    obj.public_root_url = str(config.get('public_root_url') or '').strip()
                if hasattr(obj, 'public_root_theme') and 'public_root_theme' in config:
                    obj.public_root_theme = str(config.get('public_root_theme') or '').strip()
                if hasattr(obj, 'public_root_title') and 'public_root_title' in config:
                    obj.public_root_title = str(config.get('public_root_title') or '').strip()
                if hasattr(obj, 'public_root_meta_description') and 'public_root_meta_description' in config:
                    obj.public_root_meta_description = str(config.get('public_root_meta_description') or '').strip()
                if hasattr(obj, 'public_root_modal_size') and 'public_root_modal_size' in config:
                    obj.public_root_modal_size = str(config.get('public_root_modal_size') or '').strip()
                if hasattr(obj, 'show_titlebar_on_public') and 'show_titlebar_on_public' in config:
                    obj.show_titlebar_on_public = bool(config.get('show_titlebar_on_public'))
                if hasattr(obj, 'show_sidebar_on_public') and 'show_sidebar_on_public' in config:
                    obj.show_sidebar_on_public = bool(config.get('show_sidebar_on_public'))
                if hasattr(obj, 'public_registration_enabled') and 'public_registration_enabled' in config:
                    obj.public_registration_enabled = bool(config.get('public_registration_enabled'))
                if hasattr(obj, 'registration_activation_mode') and config.get('registration_activation_mode'):
                    obj.registration_activation_mode = config.get('registration_activation_mode')
                if hasattr(obj, 'registration_method') and config.get('registration_method'):
                    obj.registration_method = config.get('registration_method')
                if hasattr(obj, 'registration_throttle_enabled') and 'registration_throttle_enabled' in config:
                    obj.registration_throttle_enabled = bool(config.get('registration_throttle_enabled'))
                if hasattr(obj, 'honeypot_enabled') and 'honeypot_enabled' in config:
                    obj.honeypot_enabled = bool(config.get('honeypot_enabled'))
                for _reg_url_key in ('privacy_policy_url', 'terms_url', 'privacy_notice_text', 'registration_policy_version'):
                    if hasattr(obj, _reg_url_key) and _reg_url_key in config:
                        setattr(obj, _reg_url_key, str(config.get(_reg_url_key) or '').strip())
                for _policy_key in ('terms_text', 'privacy_policy_text'):
                    if hasattr(obj, _policy_key) and isinstance(config.get(_policy_key), (dict, str)):
                        setattr(obj, _policy_key, normalize_policy_text(config.get(_policy_key)))
                if hasattr(obj, 'registration_require_consent') and 'registration_require_consent' in config:
                    obj.registration_require_consent = bool(config.get('registration_require_consent'))
                if hasattr(obj, 'default_form_density') and config.get('default_form_density') in TABLE_DENSITY_VALUES:
                    obj.default_form_density = config.get('default_form_density')
                if hasattr(obj, 'default_modal_size') and 'default_modal_size' in config:
                    obj.default_modal_size = config.get('default_modal_size')
                if hasattr(obj, 'sticky_table_headers') and 'sticky_table_headers' in config:
                    obj.sticky_table_headers = bool(config.get('sticky_table_headers'))
                if hasattr(obj, 'resizable_table_columns') and 'resizable_table_columns' in config:
                    obj.resizable_table_columns = bool(config.get('resizable_table_columns'))
                if hasattr(obj, 'zebra_striping') and 'zebra_striping' in config:
                    obj.zebra_striping = bool(config.get('zebra_striping'))
                if hasattr(obj, 'show_audit_fields') and 'show_audit_fields' in config:
                    obj.show_audit_fields = bool(config.get('show_audit_fields'))
                if hasattr(obj, 'show_soft_deleted') and 'show_soft_deleted' in config:
                    obj.show_soft_deleted = bool(config.get('show_soft_deleted'))
                if hasattr(obj, 'allowed_fonts') and isinstance(config.get('allowed_fonts'), (list, tuple, set)):
                    obj.allowed_fonts = list(config.get('allowed_fonts'))
                if hasattr(obj, 'default_fonts') and isinstance(config.get('default_fonts'), dict):
                    obj.default_fonts = config.get('default_fonts')
                if hasattr(obj, 'allow_user_font_override') and 'allow_user_font_override' in config:
                    obj.allow_user_font_override = bool(config.get('allow_user_font_override'))
                obj.save()
            cls._store_in_cache(obj)
        return obj

    @classmethod
    def cache_key(cls):
        """The class name: the key every DjangoLux release shares for the row.

        Projects invalidate the row with ``cache.delete('SystemSettings')``, in
        migrations as well as tests, so deleting this key makes every version's
        entry a miss. A release from 1.17 keeps a small anchor here and the row
        under ``entry_key()``; a release before 1.17 keeps its pickled instance
        here, and that is left in place for it.
        """
        return cls.__name__

    @classmethod
    def entry_key(cls):
        """Where this DjangoLux and Django version keeps the row's field values.

        Each version has its own, so two versions sharing a cache (a health
        check on the image's baked release beside the runtime release) never
        overwrite each other's entry.
        """
        return f'dlux:singleton:{cls.__name__}:{cls._cache_token()}'

    @staticmethod
    def _cache_token():
        """Which code wrote a cached row: the DjangoLux and Django versions."""
        import django
        from .. import __version__

        return f'{__version__}|{django.get_version()}'

    @classmethod
    def cached(cls):
        """The row as this DjangoLux and Django version cached it, or None.

        The entry holds the row's field values, not a pickled model instance, so
        an upgrade never unpickles a model another Django version wrote. It is
        not checked against the anchor or the database here: ``load()`` does
        that once per request. An entry missing a field this model now has (a
        migration added it) is an expected miss; an unreadable or malformed one
        is logged and dropped.
        """
        from ..resilient_cache import is_cache_outage, safe_delete

        key = cls.entry_key()
        try:
            payload = cache.get(key)
        except Exception as exc:
            if not is_cache_outage(exc):
                logger.warning("Discarding unreadable cache entry for singleton %s.", cls.__name__, exc_info=True)
                safe_delete(key)
            return None
        if payload is None:
            return None
        names = [f.attname for f in cls._meta.concrete_fields]
        fields = payload.get('fields') if isinstance(payload, dict) and payload.get('token') == cls._cache_token() else None
        if not isinstance(fields, dict):
            logger.warning("Discarding malformed cache entry for singleton %s.", cls.__name__)
        elif not all(name in fields for name in names):
            logger.debug("Cached singleton %s lacks a field this model has; rebuilding it.", cls.__name__)
        else:
            try:
                from django.db import router

                obj = cls.from_db(router.db_for_read(cls), names, [fields[name] for name in names])
                obj._dlux_cache_anchor = payload.get('anchor')
                return obj
            except Exception:
                logger.warning("Discarding unusable cache entry for singleton %s.", cls.__name__, exc_info=True)
        safe_delete(key)
        return None

    @classmethod
    def _read_anchor(cls):
        """What the shared class-name key holds, as ``(present, generation)``.

        ``(False, None)``: nothing, because it was deleted to invalidate the row,
        expired, or the cache is down. ``(True, generation)``: the anchor a
        release from 1.17 wrote. ``(True, None)``: anything else, which is the
        instance a release before 1.17 keeps there.
        """
        from ..resilient_cache import is_cache_outage

        try:
            value = cache.get(cls.cache_key())
        except Exception as exc:
            if is_cache_outage(exc):
                return False, None
            logger.debug("Cache entry %r of an older release is unreadable here: %s", cls.cache_key(), exc)
            return True, None
        if value is None:
            return False, None
        if isinstance(value, dict) and isinstance(value.get(SINGLETON_ANCHOR_FIELD), str):
            return True, value[SINGLETON_ANCHOR_FIELD]
        return True, None

    @classmethod
    def _entry_is_current(cls, obj):
        """Whether the cached ``obj`` still describes the database row.

        Its anchor must still be the shared key's, and the row's revision must
        match. While a release before 1.17 holds the key, its saves set no
        revision and its rebuild after a delete replaces the key like any other
        write, so the row's field values are compared instead: one query, as the
        revision probe is.
        """
        present, generation = cls._read_anchor()
        if not present:
            return False
        if generation is not None:
            return (
                generation == getattr(obj, '_dlux_cache_anchor', None)
                and cls.objects.filter(pk=obj.pk, cache_revision=obj.cache_revision).exists()
            )
        row = cls.objects.filter(pk=obj.pk).first()
        if row is not None and cls._field_values(row) == cls._field_values(obj):
            return True
        logger.debug("Cached singleton %s no longer matches its row; rebuilding it.", cls.__name__)
        return False

    @classmethod
    def _field_values(cls, obj):
        from django.db.models.fields.files import FieldFile

        values = {}
        for field in cls._meta.concrete_fields:
            value = getattr(obj, field.attname)
            values[field.attname] = value.name if isinstance(value, FieldFile) else value
        return values

    @classmethod
    def _store_in_cache(cls, obj, replace_anchor=False):
        """Cache ``obj`` under this version's key, tied to the shared anchor.

        A save replaces the anchor, so every other version's entry, and the
        instance an older release keeps there, become misses. A rebuild after a
        miss adds an anchor only where there is none and leaves another
        release's entry in place.
        """
        import uuid
        from ..resilient_cache import safe_add, safe_set

        generation = uuid.uuid4().hex
        anchor = {SINGLETON_ANCHOR_FIELD: generation}
        if replace_anchor:
            present = safe_set(cls.cache_key(), anchor, SINGLETON_CACHE_SECONDS)
        elif not safe_add(cls.cache_key(), anchor, SINGLETON_CACHE_SECONDS):
            present, generation = cls._read_anchor()
        else:
            present = True
        if present:
            payload = {'token': cls._cache_token(), 'anchor': generation, 'fields': cls._field_values(obj)}
            safe_set(cls.entry_key(), payload, SINGLETON_CACHE_SECONDS)

    @classmethod
    def clear_cache(cls):
        """Make the cached row a miss for every DjangoLux version sharing the cache."""
        from ..resilient_cache import safe_delete

        safe_delete(cls.cache_key())
        safe_delete(cls.entry_key())

    def refresh_cache(self):
         self._store_in_cache(self, replace_anchor=True)
         if self.__class__.__name__ == 'SystemSettings':
             try:
                 from ..context_processors import clear_sidebar_cache
                 clear_sidebar_cache()
             except Exception:
                 pass
             # The merged config is memoised for the length of a request, and the
             # settings form saves and then re-renders inside one — without this
             # it would redraw itself from what it read on the way in.
             try:
                 from ..utils.config import clear_system_config_cache
                 clear_system_config_cache()
             except Exception:
                 pass


class ScopeForeignKey(models.ForeignKey):
    """
    ForeignKey that hides itself from ModelForms when scopes are disabled.
    Keeps schema identical to a normal ForeignKey.
    """

    def formfield(self, **kwargs):
        # Always return a real form field.
        # Visibility is managed globally by dlux.patches.
        return super().formfield(**kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        # Treat as a normal ForeignKey in migrations to avoid churn.
        path = "django.db.models.ForeignKey"
        return name, path, args, kwargs


class ScopedModel(models.Model):
    """
    Abstract base class for models that should be isolated by Scope.
    Provides built-in audit trail (timestamps + actor tracking) and soft-delete.
    All audit fields are editable=False — auto-excluded from ModelForms.
    """
    scope = ScopeForeignKey('dlux.Scope', on_delete=models.PROTECT, null=True, blank=True, verbose_name="Scope")

    # Timestamps (auto-managed)
    created_at = models.DateTimeField(auto_now_add=True, editable=False, verbose_name="Created At")
    updated_at = models.DateTimeField(auto_now=True, editable=False, verbose_name="Updated At")

    # Audit trail (auto-populated via save() override)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, related_name='+',
        on_delete=models.SET_NULL, editable=False, verbose_name="Created By"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, related_name='+',
        on_delete=models.SET_NULL, editable=False, verbose_name="Updated By"
    )

    # Soft-delete
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name="Deleted At")
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, related_name='+',
        on_delete=models.SET_NULL, editable=False, verbose_name="Deleted By"
    )

    objects = ScopedManager()
    all_objects = ScopedQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        """Auto-populate created_by/updated_by and scope from thread-local user."""
        from ..middleware import get_current_user
        user = get_current_user()
        if user and hasattr(user, 'is_authenticated') and user.is_authenticated:
            if not self.pk:
                if not self.created_by_id:
                    self.created_by = user
                # Auto-set scope from user's profile if not explicitly set
                if not self.scope_id and hasattr(user, 'profile') and user.profile.scope_id:
                    from ..utils import is_scope_enabled
                    if is_scope_enabled():
                        self.scope_id = user.profile.scope_id
            self.updated_by = user
        super().save(*args, **kwargs)

    def delete(self, using=None, keep_parents=False):
        """Override: ALL deletes become soft-deletes. Actor auto-detected."""
        from ..middleware import get_current_user
        self.deleted_at = timezone.now()
        user = get_current_user()
        if user and hasattr(user, 'is_authenticated') and user.is_authenticated:
            self.deleted_by = user
        self.save(update_fields=['deleted_at', 'deleted_by'])
        soft_deleted.send(sender=type(self), pks=[self.pk], deleted_at=self.deleted_at, deleted_by_id=self.deleted_by_id)

    def soft_delete(self):
        """Explicit soft-delete (delegates to overridden delete)."""
        self.delete()

    def restore(self):
        """Undo soft-delete; receivers of `restored` (e.g. file history) undo what they deleted with it."""
        deleted_at = self.deleted_at
        self.deleted_at = None
        self.deleted_by = None
        self.save(update_fields=['deleted_at', 'deleted_by'])
        if deleted_at:
            restored.send(sender=type(self), deleted_at_by_pk={self.pk: deleted_at})

    def hard_delete(self, using=None, keep_parents=False):
        """Permanently remove from database (escape hatch)."""
        super().delete(using=using, keep_parents=keep_parents)

    def validate_unique(self, exclude=None):
        """Uniqueness must ignore soft-deleted rows even while a superadmin is in
        the "show soft-deleted" review mode — otherwise a deleted row could
        falsely block reusing its unique value."""
        from ..managers import force_hide_deleted
        with force_hide_deleted():
            super().validate_unique(exclude=exclude)


class TranslationMixin:
    """
    Mixin for zero-boilerplate database content translation.
    Usage example:
        class Product(TranslationMixin, models.Model):
            translated_fields = ['name', 'description']
            name_en = models.CharField(...)
            name_ar = models.CharField(...)
        
        # In template: {{ product.t_name }} prints 'Sample' or 'عينة' magically.
    """
    def __getattr__(self, name):
        """
        Intercepts field access. If name starts with 't_' and the base field is translated,
        it fetches the correct variant based on the thread's language.
        """
        if name.startswith('t_'):
            base_field = name[2:]
            translated_fields = getattr(self.__class__, 'translated_fields', [])
            
            if base_field in translated_fields:
                from django.utils.translation import get_language
                lang = get_language() or 'en'
                
                # Try fetching localized version
                try:
                    val = self.__getattribute__(f"{base_field}_{lang}")
                    if val is not None and val != "":
                        return val
                except AttributeError:
                    pass
                
                # Check default language (fallback 1)
                try:
                    from dlux.utils import get_system_config
                    default_lang = get_system_config().get('default_language', 'en')
                    val = self.__getattribute__(f"{base_field}_{default_lang}")
                    if val is not None and val != "":
                        return val
                except AttributeError:
                    pass
                
                # Fallback to English (fallback 2)
                try:
                    val = self.__getattribute__(f"{base_field}_en")
                    if val is not None and val != "":
                        return val
                except AttributeError:
                    pass

                # Fallback to base (fallback 3)
                try:
                    val = self.__getattribute__(base_field)
                    if val is not None:
                        return val
                except AttributeError:
                    return ""
                    
        raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{name}'")
