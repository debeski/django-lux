"""The `/media/` folder rules behind `dlux.files.media`.

A leaf (it reads settings only), so the settings normalizers can use the rules
without importing the media access view.
"""

from fnmatch import fnmatchcase

from django.conf import settings

#: Served only by the app's own views, never by the proxy.
APP_ONLY_MEDIA = ('dlux_backups/', 'dlux/assets/private/', 'dlux/file_history/')
#: Served to anyone. Keep in step with the public `/media/` routes of the
#: scaffold's `.proxy/Caddyfile` and `.proxy/default.conf.template`.
PUBLIC_MEDIA = ('public/', 'dlux/branding/', 'dlux/assets/image/', 'dlux/assets/font/')
#: The system backup archive format; never a file the proxy hands out.
BACKUP_SUFFIX = '.dlb'
#: Where `dlux.models.original_picture_upload_to` keeps pictures as they were uploaded.
ORIGINAL_PICTURES = 'dlux/assets/private/originals/'
_WILDCARDS = frozenset('*?[')


def listed(name, builtin, setting=None):
    """Is ``name`` under one of the folders, or matched by one of the patterns?

    Compared without regard to case: on a case-insensitive host disk a case
    variant reaches the same file.
    """
    extra = (getattr(settings, setting, ()) or ()) if setting else ()
    if isinstance(extra, str):
        extra = (extra,)
    key = name.casefold()
    parts = key.split('/')
    for entry in (*builtin, *extra):
        entry = str(entry or '').strip('/').casefold()
        if not entry:
            continue
        if _WILDCARDS.isdisjoint(entry):
            if (key + '/').startswith(entry + '/'):
                return True
            continue
        pattern = entry.split('/')
        if len(pattern) == len(parts) and all(map(fnmatchcase, parts, pattern)):
            return True
    return False


def is_app_only_media(name):
    """Is ``name`` refused to everyone at `/media/`, so only a view of the app can serve it?

    The proxy serves the built-in public folders without asking, whatever the setting says.
    """
    return listed(name, APP_ONLY_MEDIA, 'DLUX_APP_ONLY_MEDIA') and not listed(name, PUBLIC_MEDIA)


def is_original_picture(name):
    """Is ``name`` a picture as it was uploaded, kept beside the cleaned one?

    What hands out a record's files by itself (a download, a detail page, the reports
    archive) leaves it out: it holds the place and the camera on purpose.
    """
    return listed(str(name or ''), (ORIGINAL_PICTURES,))


def is_public_media(name):
    """Would ``name`` be served to anyone, by the proxy or by `media_decision`?"""
    return listed(name, PUBLIC_MEDIA, 'DLUX_PUBLIC_MEDIA')


def backup_folder_is_public(folder):
    """Would a backup written into ``folder`` be served to anyone?

    True inside a public folder or a ``DLUX_PUBLIC_MEDIA`` entry: the proxy
    serves the public folders without asking the app, so no check could keep
    a backup there private.
    """
    folder = str(folder or '').strip('/')
    return bool(folder) and any(is_public_media(f'{folder}/backup{suffix}') for suffix in (BACKUP_SUFFIX, '.idx'))
