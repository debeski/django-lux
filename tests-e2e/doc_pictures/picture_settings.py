"""Settings of the invented projects that the pictures in ``docs/images/`` are taken from.

The browser harness's own settings, with a database, folder and app of its own, and a
clock that stands still: a picture taken again shows the same dates. ``DOC_PROJECT``
names the project and ``DOC_SITE`` the site made of it.
"""
import datetime
import itertools
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from django.utils import timezone  # noqa: E402

NOW = datetime.datetime(2026, 11, 18, 10, 24, tzinfo=datetime.timezone.utc)
_ticks = itertools.count()
# A millisecond a call: rows made one after the other keep their order.
timezone.now = lambda: NOW + datetime.timedelta(milliseconds=next(_ticks) % 30000)

from django.utils import timesince  # noqa: E402

_since = timesince.timesince
timesince.timesince = lambda moment, now=None, *args, **kwargs: _since(moment, now or timezone.now(), *args, **kwargs)

from settings import *  # noqa: E402,F401,F403

PROJECT = os.environ.get('DOC_PROJECT', 'library')
# Each site has a folder of its own, so several run side by side.
STATE = HERE / 'state' / os.environ.get('DOC_SITE', PROJECT)
# As on a server: no developer's extras on the pages. `runserver --insecure` sends the static files.
DEBUG = False
SECRET_KEY = 'pictures-only-not-a-secret'
ROOT_URLCONF = 'picture_urls'
TIME_ZONE = 'UTC'
INSTALLED_APPS = [app for app in INSTALLED_APPS if not app.startswith('dlux.tests')] + [f'projects.{PROJECT}']  # noqa: F405
TEMPLATES = [{**TEMPLATES[0], 'DIRS': [HERE / 'projects' / 'templates']}]  # noqa: F405
LOGGING = {**LOGGING, 'loggers': {}}  # noqa: F405 - a page that fails says why in server.log
STATICFILES_DIRS = []
DATABASES = {'default': {**DATABASES['default'], 'NAME': str(STATE / 'site.sqlite3')}}  # noqa: F405
MEDIA_ROOT = str(STATE / 'media')
DLUX_UPDATE_RUNTIME_ROOT = str(STATE / 'runtime')
DLUX_APP_VERSION = '2.4.0'
# The Updates card and the Operations window as a deployment shows them; seed_site.py
# writes what the worker and Composer's agent would have recorded.
DLUX_INLINE_UPDATES_ENABLED = True
# The stylesheets of a page come joined, as on a server.
DLUX_JOIN_STYLES = True

# As in every project: puts dlux in front of the packages whose templates it replaces.
from dlux.utils import dlux_settings  # noqa: E402

dlux_settings(globals())
