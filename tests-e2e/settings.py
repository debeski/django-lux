"""Django settings for the local visual-regression harness.

Development-only. `prune tests-e2e` keeps it out of the wheel and sdist, and
nothing in `dlux/` imports this module.

It exists because `dlux.tests.settings` uses an in-memory SQLite database, which
dies with the process that created it — a seeding process and a server process
cannot share one. Everything else is inherited so the harness renders the same
stack the suite does.
"""
import os
from pathlib import Path

from dlux.tests.settings import *  # noqa: F401,F403

BASE_DIR = Path(__file__).resolve().parent
ROOT_URLCONF = 'urls'
TEMPLATES = [{**TEMPLATES[0], 'DIRS': [BASE_DIR / 'templates']}]
STATICFILES_DIRS = [BASE_DIR / 'static']

DEBUG = True
ALLOWED_HOSTS = ['localhost', '127.0.0.1']
# The whole suite as in production, where the stylesheets of a page come joined.
if os.environ.get('DLUX_E2E_JOIN_STYLES'):
    DLUX_JOIN_STYLES = True

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': str(BASE_DIR / 'state' / 'harness.sqlite3'),
        # A page's requests write side by side, and a settings preview loads while a save runs.
        # SQLite refuses the second writer at once unless each takes its turn from the start.
        'OPTIONS': {'transaction_mode': 'IMMEDIATE', 'timeout': 30},
    },
}

MEDIA_ROOT = str(BASE_DIR / 'state' / 'media')

# Screenshots must be byte-identical across runs, so nothing may vary on wall
# time. The session cookie is the only such input the pages read.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 365

# The email step probes the internal SMTP relay and greys out the `relay`
# transport when nothing answers. The default host `smtp-relay` resolves (or
# times out) differently per network, which made the email tests flaky. A closed
# loopback port answers "not running" immediately, on every machine. A test that
# needs a relay starts one and passes its port (`startServer({ relayPort })`).
DLUX_SMTP_RELAY_HOST = '127.0.0.1'
# A runtime folder of the test's own, for what the update worker and the agent leave there.
if os.environ.get('DLUX_E2E_RUNTIME_ROOT'):
    DLUX_UPDATE_RUNTIME_ROOT = os.environ['DLUX_E2E_RUNTIME_ROOT']
DLUX_INLINE_UPDATES_ENABLED = bool(os.environ.get('DLUX_E2E_UPDATES'))
DLUX_SMTP_RELAY_PORT = int(os.environ.get('DLUX_E2E_RELAY_PORT') or 1)
# With DEBUG on, the suite's in-memory backend counts as working mail whatever is configured.
if os.environ.get('DLUX_E2E_MAIL_BY_SMTP'):
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'

# The policy a generated project sends (dlux/scaffold/templates/project/package/
# settings.py.tmpl), so every browser test runs under a nonce-only script-src
# and a style-src that allows no inline style.
from csp.constants import NONCE, SELF  # noqa: E402
from dlux.system.constants import SCANLINK_CONNECT_ORIGINS  # noqa: E402

INSTALLED_APPS = [*INSTALLED_APPS, 'csp']  # noqa: F405
# A generated project also checks CSRF on every post; only a real browser sends
# the Origin header that check reads, so the Python suite cannot stand in.
MIDDLEWARE = [
    'django.middleware.csrf.CsrfViewMiddleware',
    *MIDDLEWARE,  # noqa: F405
    'csp.middleware.CSPMiddleware',
]
CONTENT_SECURITY_POLICY = {
    'DIRECTIVES': {
        'default-src': [SELF],
        'script-src': [SELF, NONCE],
        'style-src': [SELF],
        'img-src': [SELF, 'data:', 'blob:'],
        'font-src': [SELF, 'data:'],
        'connect-src': [SELF, *SCANLINK_CONNECT_ORIGINS],
        'frame-ancestors': [SELF],
        'form-action': [SELF],
    }
}
if os.environ.get('DLUX_E2E_PHONE_BOX'):
    DLUX_PHONE_PAGE_SCROLL = False

# runserver queues ten connections, and macOS resets the rest while the machine is busy.
from django.core.servers.basehttp import WSGIServer  # noqa: E402

WSGIServer.request_queue_size = 128
