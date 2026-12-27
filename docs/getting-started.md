# Getting Started

Use this page when adding `django-lux` to a host Django project for the first time.

## Requirements

- Python 3.12+, tested on 3.12 to 3.14. The optional `ocr` extra needs Python 3.14 or earlier: its inference engine, `onnxruntime`, publishes no Python 3.15 wheels, so generated project images build on `python:3.14-slim`.
- Django 5.2+ (the 5.2 LTS and Django 6.x are both supported)
- `django-crispy-forms`
- `crispy-bootstrap5`
- `django-tables2`
- `django-filter`
- `pillow`
- `psutil`
- `pyotp`
- `qrcode`
- `cryptography`
- `openpyxl`
- `packaging`

## Install the Package

```bash
pip install django-lux
# OR
pip install git+https://github.com/debeski/django-lux.git
```

## Fastest Greenfield Start

If you are starting a brand-new project, use the DjangoLux scaffold instead of raw Django defaults:

```bash
python -m dlux startproject myproject --image acme/myproject --repo acme/myproject
cd myproject
```

`startproject` prompts on a terminal for the two release settings (press Enter to
accept the default):

- `--image name[:tag]` — the Docker image the deployment pulls and the generated
  release workflow pushes; written to `.secrets/.env` as `WEB_IMAGE`. Defaults to
  the bare project name, which exists in no registry, so image-update discovery
  never fires unless you set it.
- `--repo owner/name` — the GitHub repository (or its `https://` or `git@` address) for the
  release URL in `release-manifest.json`. Optional; blank leaves an `OWNER/REPO`
  placeholder.
- `--no-input` — never prompt (CI); use the flag values or their defaults.

The project name becomes the Compose project name, the folder name and the
database name (`<name>_db`), so `startproject` refuses a name those cannot use: it
must be ASCII letters, digits, `-` and `_`, start with a letter, and be at most 50
characters (`-` becomes `_`). Python keywords, `true`, `false` and `null` (which
YAML reads as a boolean or null in `compose.yml`'s `name:`), and Windows device
names (`con`, `nul`, `com1` …) are refused too. `--image` follows Docker's
reference rules: a lowercase path, an optional registry host (with port), and an
optional tag of up to 128 characters; digest references (`@sha256:`) are refused.
Every refusal happens before anything is written.

`startproject` writes `.secrets/.env` readable by its owner only (mode `0600`),
with a random `DJANGO_SECRET_KEY`, a random `DLUX_KEY` and a random
`POSTGRES_PASSWORD` (URL-safe characters only). At a terminal it shows `DLUX_KEY` once:
save it, because [backups open on another server only with it](deployment-configuration.md#the-deployment-key). Change `POSTGRES_PASSWORD` only before the first start: the
database keeps the value it was created with. `ADMIN_PASS` is the `admin`
superuser's password and starts empty: `./start.sh` asks for it at a terminal on
the first start, and `./start.sh check --fix` asks while it is empty. Without
either, no admin account is created until it is set, and none while it is
`admin`. An existing `admin` account is never changed.

For new apps inside a DjangoLux project:

```bash
python -m dlux startapp billing
# or
python -m dlux startapp billing --register
```

The app gets example models named after it (`BillingRecord`, `BillingSection`,
`BillingChildSection`, `BillingParentSection`), so several generated apps live
side by side, and list, detail, form and delete pages for `BillingRecord`. Every
word those pages show is a `{{ DLUX_STRINGS.key|default:"…" }}` lookup: the
generic actions use DjangoLux's own keys (`back_to_list`, `btn_edit`, `cancel`,
`save`, `confirm_delete`, `delete_label`), and the rest are English and Arabic
entries in the app's `translations.py` ([Translation guide](translation-guide.md)).
`startapp` refuses an app name that would hide an importable module (the
standard library or an installed package, such as `json`, `email` or `csp`) or
that is already an app label (`auth`, `sessions`, `admin`, the project's own
`INSTALLED_APPS`), and checks it with the interpreter that runs the command, so
run it with the project's own environment. It also refuses the folders the stack uses
itself (`media`, `static`, `logs`, `templates` and others), Windows device names and
names over 40 characters.

`--register` adds the app to `INSTALLED_APPS` and its URLs to `urlpatterns`
between `# DjangoLux generated … start` / `… end` marker lines. It reads both
files with Python's parser, so a hand-edited file keeps its line endings (CRLF
stays CRLF), a multi-line `from django.urls import (...)` stays as it is (a
missing `include` or `path` gets its own import line), and text in a docstring or
comment is never mistaken for the list. It works out both edits before it writes
anything: when `INSTALLED_APPS` or `urlpatterns` is not a list, a marker line is
missing, or either file is not writable, it stops without creating the app, and it
writes the two files together or not at all.

The generated project already includes a Docker baseline, a `worker` service
running DjangoLux's [Task Runner](task-runner.md) (`dlux_worker`), outbound-only
`composer-agent` and isolated `composer-executor` services, persistent `dlux_runtime` and private agent-state
volumes, a Caddy proxy (nginx fallback) with a maintenance/progress page, a `/health/` endpoint, a generated
`.secrets/.env` file with the bootstrap secret values, logging that writes
warnings and server errors (with their traceback) to the container log, baseline
`django-cors-headers` / `django-csp` setup in `config/settings.py` (a nonce-only
`script-src`, see [Content Security Policy](security-dsrp-1.md#content-security-policy)), and a
tag-driven release pipeline (`release-manifest.json`,
`.github/workflows/release.yml`, and `tools/validate_project_release_manifest.py`).
It has no Celery: declare the project's own background work with
`@dlux.taskrunner.task` and schedule it in `DLUX_TASK_SCHEDULE`. Celery for project
tasks is deprecated; a project that still uses it moves its tasks as
[Task Runner](task-runner.md#moving-project-tasks-from-celery) describes.

The deployment timezone is driven by the `TIME_ZONE` variable (IANA name, e.g.
`Africa/Tripoli`) in `.secrets/.env`, passed through the Compose `x-environment`
block into `settings.TIME_ZONE`, which cron entries in `DLUX_TASK_SCHEDULE` also
use; it defaults to `UTC`.
See [Deployment Configuration](deployment-configuration.md) for the canonical
list of accepted `DLUX_*` Django settings and environment variables.

The scaffold enables Composer-driven verified inline updates. Hand-wired and
non-Compose projects remain without that update path by default. Existing
generated projects should run `./start.sh check`, review the result, and use
`./start.sh check --fix` only when Composer proposes a recognized migration.
See [Verified Inline Updates](inline-updater.md) and
[Composer Agent Integration](composer-agent.md) for the boot, enrollment, volume,
and security boundaries.

### HTTPS

The stack serves plain HTTP unless told otherwise. There are two ways to HTTPS:

| | Use when |
|---|---|
| A front proxy or TLS terminator ends it ([below](#behind-a-front-proxy--tls-terminator)) | the server sits behind one already |
| The stack's own Caddy ends it ([HTTPS ended by Caddy](deployment-configuration.md#https-ended-by-caddy)) | visitors reach this server directly |

### Behind a Front Proxy / TLS Terminator

By default the scaffold's Caddy (and the nginx fallback) listens on plain HTTP and expects
a front proxy or TLS terminator (pfSense/HAProxy, another nginx, a cloud load
balancer) in production. Caddy trusts the upstreams named by `DLUX_FRONT_PROXY`
(`servers { trusted_proxies static {$DLUX_FRONT_PROXY:private_ranges} }`), and
the nginx fallback appends to `X-Forwarded-For` and passes an incoming
`X-Forwarded-Proto` through — so forwarded headers from the front hop reach
Django instead of being replaced. The front proxy must do its half:

- **Overwrite `X-Forwarded-Proto`** on the TLS frontend (HAProxy:
  `http-request set-header X-Forwarded-Proto https`; in pfSense's HAProxy
  package: frontend action *http-request header set*, name
  `X-Forwarded-Proto`, fmt `https`, no condition). Use *set*, not *add*, so
  clients cannot spoof it.
- **Append the real client IP to `X-Forwarded-For`** (HAProxy:
  `option forwardfor`; in pfSense: the frontend's "Use 'forwardfor' option"
  checkbox).

With both in place, the chain arriving at Django is `client_ip, front_proxy_ip`
and dlux's default `client_ip_config` (`x_forwarded_for` mode,
`trusted_proxy_hops = 1`) resolves the real client IP — required for correct
per-IP login lockout, registration/2FA throttling, and audit-log attribution.
Without them, every visitor appears as the front proxy's address.

Caddy accepts forwarded headers only from the peers it trusts, and any trusted
peer can write its own `X-Forwarded-For`. `DLUX_FRONT_PROXY` in `.secrets/.env`
sets that trust:

| `DLUX_FRONT_PROXY` | Caddy trusts | Use when |
|---|---|---|
| unset | every private address | a front proxy on a private address that is not pinned yet |
| `10.0.0.5` (addresses or networks, space-separated, no quotes) | only those | users reach the server only through that front proxy |
| empty (`DLUX_FRONT_PROXY=`) | no one | users reach Caddy directly, with no front proxy |

While it is unset, a user who reaches Caddy's published port directly from a
private network chooses the address DjangoLux records, which gets around the
per-address login lockout and form limits. Name the front proxy, or firewall
the server so only the front proxy reaches that port. `./start.sh check`
reports the current trust, warns while it is unset and fails on a value Caddy
cannot start with (commas, quotes); run `./start.sh` after changing the value
so `caddy` is recreated. Composer's `./start.sh check --fix` moves an older
Caddyfile and compose file to this variable without changing their behaviour.

## Minimum Django Configuration

Add the required apps:

```python
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "crispy_forms",
    "crispy_bootstrap5",
    "django_filters",
    "django_tables2",
    "dlux",
]
```

Add middleware, context processor, and Crispy settings:

```python
MIDDLEWARE = [
    # ...
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "dlux.middleware.DluxMiddleware",
]

TEMPLATES = [
    {
        # ...
        "OPTIONS": {
            "context_processors": [
                # ...
                "dlux.context_processors.dlux_context",
            ],
        },
    },
]

CRISPY_ALLOWED_TEMPLATE_PACKS = "bootstrap5"
CRISPY_TEMPLATE_PACK = "bootstrap5"
```

A project may list its own context processor instead of `dlux_context`, as long as
it calls `dlux_context` and returns its keys. The start-up warning and the doctor's
`settings.context_processors` row accept either.

Mount URLs at project root:

```python
from django.urls import include, path

urlpatterns = [
    path("", include("dlux.urls")),
]
```

This gives you:

- `/accounts/login/` and `/accounts/logout/`
- `/sys/setup/` for first launch
- `/sys/`-prefixed system views such as users, logs, scopes, sections, and options

If your project does not define its own `/` view, dlux will catch an otherwise unresolved `/` request and redirect into the bundled login/setup flow.

On a fresh and unconfigured install, Dlux also guards ordinary anonymous requests
before normal app pages render. That means a host project's public `/` page will
still be redirected into the setup/login path until the system is configured.
After setup completes, control returns to the host project's normal root view
behavior.

If your project already owns `/accounts/`, mount dlux under a prefix and update auth redirects explicitly:

```python
urlpatterns = [
    path("dlux/", include("dlux.urls")),
]

LOGIN_URL = "/dlux/accounts/login/"
LOGIN_REDIRECT_URL = "/dlux/accounts/profile/"
LOGOUT_REDIRECT_URL = "/dlux/accounts/login/"
```

Dlux's own browser code resolves runtime API URLs from Django-reversed metadata,
so built-in preferences, theme switching, notifications, search, session
keepalive, and autofill continue to work when mounted at `/dlux/` or behind an
i18n prefix. Project JavaScript should follow the same rule: use `{% url %}` in
templates for concrete endpoints, or use `window.dluxEndpoint(name, params,
fallbackPath)` / `window.dluxUrl("/sys/...")` for Dlux routes instead of
hardcoding root-relative `/sys/...` or `/accounts/...` URLs.

## Run Initial Setup

Run the setup helper:

```bash
python manage.py dlux_setup
```

What it does:

- appends the recommended `dlux_settings()` helper block to the active settings
  file unless it is already wired up or `--skip-configure` is used
- runs `makemigrations dlux` unless `--no-migrate` is used
- runs `migrate dlux` unless `--no-migrate` is used
- runs `dlux_doctor` unless `--skip-check` is used

Useful follow-up command:

```bash
python manage.py dlux_doctor
```

`dlux_doctor` is the deployment doctor. It reports on settings wiring, URL
mounting, database reachability, pending migrations, cache and SMTP round-trips,
collected static files, and production-safety settings, and exits 1 when any
check fails — so it works in CI. `--apply` runs the safe fixes it found;
database-mutating fixes additionally require `--allow-stateful`. See
[Deployment Doctor](doctor.md) for the checks and remediation tiers, and
[reference.md](reference.md) for the full flag list.

Useful scaffold commands:

```bash
python -m dlux startproject myproject --image acme/myproject --repo acme/myproject
python -m dlux startapp billing --register
```

## What Happens on First Launch

The first start creates the superuser `admin` with the password in `ADMIN_PASS`
(`.secrets/.env`). When `ADMIN_PASS` is empty or `admin`, no superuser is created
and the `migrator` log says so: set a real password there and restart the stack,
or run `python manage.py createsuperuser`. Changing `ADMIN_PASS` later does not
touch an existing `admin` account. See
[Deployment Configuration](deployment-configuration.md#core-and-registry-settings).

On a fresh install, Dlux protects ordinary requests until the system is configured. In practice, an anonymous visitor can be redirected toward `/sys/setup/`, then on to login, and the first superuser who signs in is guided through the wizard.

![The sign-in page of a fresh installation, with the DjangoLux logo](images/sign-in.webp)

The setup flow first asks the superuser to choose the setup language. That choice
controls only the first-launch setup UI language and direction. The saved system
default language is selected separately in the Languages step and can be
different.

![The setup wizard on its first step, Branding, with its nineteen steps and the project's own step listed above](images/setup-wizard.webp)

The wizard then walks through every System Settings step in order, from Branding
and Languages to Backups and Extra Features, plus a final Project Settings step
when the project registers its own settings tiles. See
[System Configuration](system-configuration.md#first-launch-setup) for the list of
steps and what each one configures.

When the form is saved:

- `SystemSettings.is_configured` becomes `True`
- the sidebar tree is stored as the system default
- the selected home URL becomes the project-wide runtime home target

After setup, the same configuration stays editable from the superuser System Settings entry in the Options view.

## Minimum Verification Checklist

- You can log in through `/accounts/login/`.
- The first superuser reaches `/sys/setup/` on a fresh install.
- If your project has a public `/` page, it is redirected into setup/login before configuration and behaves normally again after setup.
- `python manage.py dlux_doctor` reports the core configuration as valid.
- `/sys/options/` loads after setup.

## Next Reads

- [System Configuration](system-configuration.md) for the setup wizard, the
  Options view, and runtime preferences, and [Operations](operations.md) for
  day-to-day administration.
- [Developer Guide](developer-guide.md) for the system mental model and integration patterns.
- [Translations](translation-guide.md),
  [UI Integration](ui-integration.md#sections-and-dynamic-modals) and
  [Template and Form Customization](template-customization.md) for translations,
  sections, dynamic modals, and template overrides.
- [Verified Inline Updates](inline-updater.md) for generated-Compose deployment, guarded bootstrap, updates, and rollback.
