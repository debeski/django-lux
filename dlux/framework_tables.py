"""Which tables belong to the framework and not to a project's records."""


def is_framework_table(model):
    """DjangoLux's and Django's own tables: jobs, backups, sessions, sign-ins and the like.

    They open on their own pages only, never by name in a window made for records.
    Scopes, sections and System Settings are records like a project's.
    """
    from django.contrib.sessions.base_session import AbstractBaseSession

    if issubclass(model, AbstractBaseSession):
        return True
    if getattr(model, 'is_section', False) or model._meta.model_name in {'scope', 'systemsettings'}:
        return False
    package = model._meta.app_config.name
    return package == 'dlux' or package.startswith('django.contrib.')
