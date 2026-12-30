# Imports of the required python modules and libraries
######################################################
from django.apps import AppConfig
from django.apps import apps
from .system.constants import DEFAULT_HOME_URL


def custom_permission_str(self):
    """Custom translations for Django permissions based on active language"""
    from dlux.translations import get_strings
    
    permission_name = str(self.name)
    strings = get_strings()

    # Translation map for keywords
    replacements = {
        "Can add": strings.get("can_add"),
        "Can change": strings.get("can_change"),
        "Can delete": strings.get("can_delete"),
        "Can view": strings.get("can_view"),
        "permission": strings.get("permission_word"),
    }

    for en, target in replacements.items():
        permission_name = permission_name.replace(en, target)

    return permission_name.strip()

def _scrub_logged_settings_secrets(sender, using='default', verbosity=1, **kwargs):
    """After `migrate`: mask the sealed values older System Settings log entries hold."""
    from django.db import connections
    from dlux.utils.activity_log import scrub_logged_settings_secrets

    ActivityLog = apps.get_model('dlux', 'ActivityLog')
    if ActivityLog._meta.db_table not in connections[using].introspection.table_names():
        return
    changed = scrub_logged_settings_secrets(using)
    if changed and verbosity:
        import sys
        (kwargs.get('stdout') or sys.stdout).write(
            f"  Masked the secrets in {changed} older System Settings log entries.\n")


def _leave_removed_key_names(sender, using='default', verbosity=1, **kwargs):
    """After `migrate`: lock the secrets that only a removed key name opens with the current key."""
    from dlux import sealing

    if using != 'default' or not sealing.removed_key_names():
        return
    moved = sealing.leave_removed_names()
    if moved and verbosity:
        import sys
        (kwargs.get('stdout') or sys.stdout).write(
            f"  Locked {len(moved)} stored secret(s) with the current key instead of "
            f"{' or '.join(sealing.removed_key_names())}, which is no longer read.\n")


def _record_mail_environment(sender, using='default', **kwargs):
    """After `migrate`: tie a mail test from an earlier release to the provider it ran against."""
    from django.db import DEFAULT_DB_ALIAS, DatabaseError, transaction
    from dlux.utils.mail import record_mail_environment

    if using != DEFAULT_DB_ALIAS:
        return
    try:
        with transaction.atomic(using):
            record_mail_environment()
    except DatabaseError:
        pass  # migrated back to before the settings row had its columns


def _forget_rolled_back_sessions(sender, using, **kwargs):
    """After `migrate`, which runs before the site starts: see ``forget_rows_after_rollback``."""
    import logging
    from django.apps import apps
    from django.db import connections
    from dlux.cache_sessions import engine_in_use, forget_rows_after_rollback

    if not engine_in_use():
        return
    try:
        tables = connections[using].introspection.table_names()
        if {'django_session', apps.get_model('dlux', 'DluxUpdateState')._meta.db_table} <= set(tables):
            forget_rows_after_rollback(using)
    except Exception:
        logging.getLogger('dlux').warning("Could not clear the session rows of an earlier release.", exc_info=True)


class DluxConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'dlux'
    verbose_name = "System Management"

    def ready(self):
        # Runtime configuration validation
        self._validate_configuration()

        # Provide sane default auth redirects if user didn't set them
        try:
            from django.conf import settings
            if not getattr(settings, 'LOGIN_REDIRECT_URL', None):
                settings.LOGIN_REDIRECT_URL = DEFAULT_HOME_URL
            if not getattr(settings, 'LOGOUT_REDIRECT_URL', None):
                # Lazy: URLs are not loaded at app-ready, and the path depends on
                # where the host project mounts `dlux.urls` — '/staff/' as often
                # as the root.
                from django.urls import reverse_lazy

                settings.LOGOUT_REDIRECT_URL = reverse_lazy('login')
        except Exception:
            pass
        
        # Patch models and signals
        import dlux.signals
        import dlux.discovery

        import dlux.inplace_checks

        # Dismissible-dialog registry (Options → reset dialog prompts).
        from dlux.dialogs import register_builtin_dialogs
        register_builtin_dialogs()
        # OCR text for registered document files: save listener + search hook.
        from dlux.ocr.service import connect as connect_ocr
        connect_ocr()
        from dlux.automatic_labels import renew_record
        from dlux.second_labels import connect as connect_second_labels
        connect_second_labels(renew_record)
        from dlux.linked_texts import with_linked_texts
        from dlux.utils.word_search import widen_list_search
        widen_list_search(with_linked_texts)
        from django.db.models.signals import post_save
        from dlux.ocr.control import settings_saved
        post_save.connect(settings_saved, sender='dlux.SystemSettings', dispatch_uid='dlux.ocr.settings_saved', weak=False)
        from django.db.models.signals import post_migrate
        post_migrate.connect(_scrub_logged_settings_secrets, sender=self, dispatch_uid='dlux.scrub_logged_settings_secrets')
        post_migrate.connect(_leave_removed_key_names, sender=self, dispatch_uid='dlux.leave_removed_key_names')
        post_migrate.connect(_record_mail_environment, sender=self, dispatch_uid='dlux.record_mail_environment')
        post_migrate.connect(_forget_rolled_back_sessions, sender=self, dispatch_uid='dlux.forget_rolled_back_sessions')
        # System checks: DLUX_TASK_SCHEDULE, the CSP script-src, pypdf for document files, linked apps, hidden fields, order fields.
        import dlux.taskrunner.checks  # noqa: F401
        import dlux.security_checks  # noqa: F401
        import dlux.files.checks  # noqa: F401
        import dlux.client_api_checks  # noqa: F401
        import dlux.access_checks  # noqa: F401
        import dlux.order_checks  # noqa: F401

        # Auto-inject scope handling into ModelForm / FilterSet / Table
        from dlux.patches import apply_scoped_patches, apply_global_translation_patches
        apply_scoped_patches()
        apply_global_translation_patches()
        
        # Lazy str patch for Permission
        try:
            from django.contrib.auth.models import Permission
            Permission.add_to_class("__str__", custom_permission_str)
        except (LookupError, ImportError):
            pass

        # Autodiscover Options cards: import each installed app's optional
        # `dlux_options` module so it can call dlux.options.register_card(...).
        self._autodiscover_option_cards()

    def _autodiscover_option_cards(self):
        """Import ``<app>.dlux_options`` for every installed app, if present.

        Registration is trusted code run once at startup — this is the only path
        by which an Options card can enter the registry. A broken options module
        in one app is logged and skipped so it can't take down site startup.
        """
        import logging
        from importlib import import_module
        from importlib.util import find_spec
        from django.apps import apps as django_apps

        logger = logging.getLogger('dlux')
        for app_config in django_apps.get_app_configs():
            module_name = f"{app_config.name}.dlux_options"
            try:
                if find_spec(module_name) is None:
                    continue
            except (ImportError, AttributeError, ValueError):
                continue
            try:
                import_module(module_name)
            except Exception:
                logger.exception("Failed to import Options cards from '%s'; skipping.", module_name)

    def _validate_configuration(self):
        """Validate dlux configuration at startup and emit warnings."""
        import warnings
        from django.conf import settings

        # Check Middleware
        new_path = 'dlux.middleware.DluxMiddleware'
        old_path = 'dlux.middleware.ActivityLogMiddleware'
        configured_path = getattr(settings, 'DLUX_MIDDLEWARE', new_path)
        configured_middleware = getattr(settings, 'MIDDLEWARE', [])
        
        if configured_path not in configured_middleware and old_path not in configured_middleware:
            warnings.warn(
                f"\n⚠️  dlux: '{configured_path}' not found in MIDDLEWARE.\n"
                "   Activity logging will not work. Run 'python manage.py dlux_doctor' for details.",
                UserWarning
            )

        from .doctor import DLUX_CONTEXT_PROCESSOR, find_dlux_context_processor

        if find_dlux_context_processor() is None:
            warnings.warn(
                f"\n⚠️  dlux: '{DLUX_CONTEXT_PROCESSOR}' not found in TEMPLATES context_processors.\n"
                "   Sidebar and branding will not work. Run 'python manage.py dlux_doctor' for details.",
                UserWarning
            )
