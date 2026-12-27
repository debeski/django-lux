# DjangoLux — A UI Platform for Django

[![PyPI version](https://img.shields.io/pypi/v/django-lux?color=blue)](https://pypi.org/project/django-lux/)
[![Python versions](https://img.shields.io/pypi/pyversions/django-lux)](https://pypi.org/project/django-lux/)
[![Django versions](https://img.shields.io/badge/Django-5.2%20%7C%206-092E20?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![License](https://img.shields.io/pypi/l/django-lux?color=green)](https://github.com/debeski/django-lux/blob/main/LICENSE)
[![Downloads](https://img.shields.io/pypi/dm/django-lux?color=orange)](https://pypi.org/project/django-lux/)

<p align="center">
  <img src="https://raw.githubusercontent.com/debeski/django-lux/main/dlux/static/img/login_logo.svg" alt="DjangoLux Logo" width="450"/>
</p>

DjangoLux is a design-first UI Platform for Django. It ships a themeable design
system on Bootstrap 5 (built-in and custom themes, custom fonts, full RTL/LTR and
multilingual rendering) together with the infrastructure a real application needs:
a first-launch setup wizard, users, scopes and two-factor sign-in, an audit trail,
zero-boilerplate CRUD, tables, document files, backups and a built-in task runner.
All of it is wired together and configurable at runtime, so a project spends its
code on its own features.

`python -m dlux startproject` generates a project already wired for DjangoLux, with a
Docker Compose stack that [Composer](https://github.com/debeski/composer) deploys,
checks and updates. The long-form manual lives in
[`docs/`](https://github.com/debeski/django-lux/blob/main/docs/README.md).

![A library's list of books: sidebar, titlebar with search, a ribbon with tabs and filters, and a table with status badges](https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/library-books.webp)

## One platform, many projects

DjangoLux is not built for one purpose or one product. It is a shared UI/UX base: each
project brings its models and its rules, and DjangoLux brings the rest. These are
different projects on the same release, in different themes and languages:

| A shop's orders | A clinic's appointments, in Arabic |
|---|---|
| ![A home-goods shop's orders in the Gold theme](https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/shop-orders.webp) | ![A clinic's appointments in Arabic, from right to left, in the Green theme](https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/clinic-appointments-arabic.webp) |
| **An engineering office's contracts** | **A language school's courses** |
| ![An engineering office's contracts in the Dark theme](https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/studio-contracts-dark.webp) | ![A language school's courses in Arabic in the Neon theme](https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/school-courses.webp) |

It works the same on a phone:

<p align="center">
  <img src="https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/phone-shop.webp" alt="The shop's orders on a phone" width="260"/>
  &nbsp;&nbsp;
  <img src="https://raw.githubusercontent.com/debeski/django-lux/main/docs/images/phone-clinic-arabic.webp" alt="The clinic's overview on a phone, in Arabic" width="260"/>
</p>

What guides it:

- **Its own parts, few others.** DjangoLux keeps third-party dependencies to a minimum and
  replaces them with its own where it can: its task runner took the place of Celery, and
  Composer's own agent that of a Docker socket proxy.
- **Modular.** Features have switches and stay out of the way while they are off. Larger
  ones are optional extras.
- **Changed by settings, not by code.** Look, navigation, tables, sign-in and more are
  chosen in the browser, so projects share one platform with few code changes and few
  image builds. See [how different one site can look](https://github.com/debeski/django-lux/blob/main/docs/system-configuration.md#the-same-platform-different-looks).

## Highlights

- **Configuration:** a 19-step first-launch wizard at `/sys/setup/`, live System
  Settings editors, a database-backed `SystemSettings` over the `DLUX_CONFIG`
  fallback, and themes, fonts and translations edited in the UI.
  [System Configuration](https://github.com/debeski/django-lux/blob/main/docs/system-configuration.md)
- **Security and accounts:** password policy, lockout, email and TOTP two-factor
  sign-in, trusted devices, staff tiers and scopes, optional email-verified public
  registration, and optional OIDC SSO packages.
  [DSRP-1](https://github.com/debeski/django-lux/blob/main/docs/security-dsrp-1.md) ·
  [Operations](https://github.com/debeski/django-lux/blob/main/docs/operations.md)
- **Operations:** an activity log and reports; encrypted full, data-only, portable
  and incremental backups with an offline `.dlb` viewer; managed assets; and a
  database-backed task runner (`dlux_worker`) for DjangoLux's and the project's
  background work.
  [Backups](https://github.com/debeski/django-lux/blob/main/docs/backups.md) ·
  [Task Runner](https://github.com/debeski/django-lux/blob/main/docs/task-runner.md)
- **Tables, forms and UI:** `DluxTable` with administrator and personal column
  layouts, the list-page ribbon, sections and dynamic-modal CRUD, context-menu
  actions, global search, tutorials and Dlux-owned inputs.
  [UI Integration](https://github.com/debeski/django-lux/blob/main/docs/ui-integration.md) ·
  [Table Columns](https://github.com/debeski/django-lux/blob/main/docs/table-columns.md)
- **Documents:** one `register_document_file()` call connects upload, ScanLink
  scanning, a viewer, page editing and file history to a model field, with OCR and
  the PDF toolkit as optional extras.
  [Document Files](https://github.com/debeski/django-lux/blob/main/docs/document-files.md)
- **Deployment and updates:** the generated Compose stack, verified inline updates
  on a stable or beta channel, the Operations panel, the deployment doctor,
  non-root app images, and outbound requests only through the Composer relay.
  [Verified Inline Updates](https://github.com/debeski/django-lux/blob/main/docs/inline-updater.md) ·
  [Deployment Doctor](https://github.com/debeski/django-lux/blob/main/docs/doctor.md)
- **Developer integration:** `dlux_settings(globals())`, root `dlux.urls`, app
  scaffolds, `ScopedModel` with audit fields, soft delete and actor tracking, and
  template extension points.
  [Developer Guide](https://github.com/debeski/django-lux/blob/main/docs/developer-guide.md)

Every capability, with the doc that explains it, is in
[Features](https://github.com/debeski/django-lux/blob/main/docs/FEATURES.md).

## Quick Start

DjangoLux needs Python 3.12 or later (tested on 3.12 to 3.14) and Django 5.2 or
later. Its other dependencies install with it.

### A new project

```bash
pip install django-lux
python -m dlux startproject myproject --image acme/myproject --repo acme/myproject
cd myproject
./start.sh -d -b
```

`startproject` writes a Django project wired for DjangoLux, a Compose stack (`web`,
`worker`, `db`, `redis`, Caddy, the SMTP relay, the `ocr` service and Composer's
agent), `.secrets/.env` with the bootstrap secrets, and a tag-driven release
pipeline. `--image` is the Docker image the deployment pulls and the release
workflow pushes, and `--repo` is the GitHub repository for release links. On a
terminal it prompts for both; `--no-input` keeps the defaults.

`./start.sh -d -b` builds the image and starts the development stack. The first
boot creates the superuser `admin` with the `ADMIN_PASS` from `.secrets/.env`; sign
in and complete the setup wizard at `/sys/setup/`. Add an app with
`python -m dlux startapp billing --register`.

### An existing Django project

1. Call the settings helper at the end of `settings.py`. It adds the required apps,
   middleware, context processor and Crispy Bootstrap 5 settings, and fills in the
   runtime defaults your settings do not already set.

   ```python
   from dlux.utils import dlux_settings

   dlux_settings(globals())
   ```

2. Mount `dlux.urls` at the project root, which serves `/accounts/...` and
   `/sys/...`.

   ```python
   from django.urls import include, path

   urlpatterns = [
       path("", include("dlux.urls")),
   ]
   ```

3. Run `python manage.py dlux_setup`, which applies DjangoLux's migrations and runs
   the deployment doctor. Then sign in as a superuser and complete `/sys/setup/`.

[Getting Started](https://github.com/debeski/django-lux/blob/main/docs/getting-started.md)
covers manual wiring, mounting under a prefix, running behind a front proxy and
what the first launch does.

## Optional Extras

```bash
pip install "django-lux[pdf,ocr]"
```

| Extra | Adds |
|:--|:--|
| `pdf` | `pypdf`, for the [PDF toolkit](https://github.com/debeski/django-lux/blob/main/docs/pdf-toolkit.md)'s server-side assembly. |
| `ocr` | The engine of the optional `ocr` service, pinned exactly. It needs Python 3.14 or earlier, because `onnxruntime` publishes no Python 3.15 wheels; generated project images build on `python:3.14-slim`. See [OCR](https://github.com/debeski/django-lux/blob/main/docs/ocr.md). |
| `sso` | `django-lux-sso`, the OIDC provider plugin. The client SDK is the separate `django-lux-sso-client` package. See [SSO](https://github.com/debeski/django-lux/blob/main/docs/sso.md). |
| `updater` | Nothing. Composer downloads, verifies and stages every release, so projects can drop it from their requirements. |

## Deployment with Composer

Generated projects deploy with [Composer](https://github.com/debeski/composer),
DjangoLux's containerized operations companion. `./start.sh` (or `start.ps1`) runs
Composer from its image, so the host needs Docker but no local Python or Compose
toolchain. Composer resolves the secrets, brings the stack up, waits for health checks and applies updates. Inside
the stack, `composer-agent` checks for DjangoLux releases and project images and
relays the stack's outbound requests, since `web` and `worker` have no internet
access. `composer-executor`, which is not network-facing, holds the only Docker
write access.

| DjangoLux | Composer | DLUX Control Plane (optional) |
|:--|:--|:--|
| Application policy: backups, maintenance, update admission and locking, migration safety, permissions and final application state. | Container execution: secret handoff, registry checks, the Compose lifecycle, health verification, deployment status and the agent relay. | Fleet coordination: enrollment, authorization, typed command routing, batches, audit history and relayed snapshots. |

DjangoLux decides whether an operation may proceed; Composer performs the container
work. The agent has no inbound listener and accepts only typed, allowlisted
operations, and local operations keep working while the Control Plane is
unreachable.

```bash
./start.sh            # start the production stack
./start.sh -d         # start with the development override
./start.sh update     # pull and recreate updated services
./start.sh check      # check the stack; --fix applies recognized migrations
```

See [Composer Agent Integration](https://github.com/debeski/django-lux/blob/main/docs/composer-agent.md),
[Verified Inline Updates](https://github.com/debeski/django-lux/blob/main/docs/inline-updater.md),
[Outbound Requests](https://github.com/debeski/django-lux/blob/main/docs/outbound-requests.md)
and the [Composer image](https://hub.docker.com/r/debeski/composer).

## Updating an Older Deployment

Two routes update a server. An **inline update** (the Updates card's DjangoLux row, or
`./start.sh dlux update`) swaps only the DjangoLux package in the running project
image. The **image route** installs a new project image from the shell, and it is the
one for a server that was left behind.
It may jump straight to the newest release: migrations are cumulative, so no
version in between is needed (tested from 1.12 to 1.20).

### Compatibility map

What the server must already have before it moves to a DjangoLux line:

| To DjangoLux | For an inline update, the project image needs | Composer | Stack schema |
|:--|:--|:--|:--|
| 1.13 | DjangoLux 1.11 or later | 1.5.3 or later | any |
| 1.14 | DjangoLux 1.11 or later | 1.8.0 or later | any |
| 1.15 | DjangoLux 1.15 | 1.9.0 or later | any; 4 keeps stored files private |
| 1.16 | DjangoLux 1.16 or later | 1.10.0 or later | 5 (the `worker` service) |
| 1.17 to 1.18 | DjangoLux 1.16 or later | 1.11.0 or later | 5 |
| 1.19 | DjangoLux 1.16 or later | 1.11.0 or later; 1.13.0 for schema 6 | 5; 6 lets the proxy send downloads |
| 1.20 | DjangoLux 1.17 or later | 1.11.0 or later; 1.13.0 for schema 6 | 5; 6 lets the proxy send downloads |

The image route has no such floor for the old image. The stack schema is the
`DLUX_STACK_SCHEMA` line in `compose.yml`; a file without that line comes from an
older layout. [Stack Schema](https://github.com/debeski/django-lux/blob/main/docs/stack-schema.md)
lists what each number changes.

### The safe order

1. Create a full backup under **Options > Backups**, download it, and copy the whole
   deployment folder with `media/` and `.secrets/`. A snapshot of the whole server, if
   you can take one, is the quickest way back.
2. `./start.sh self update` brings in the newest Composer. Write it in this word order:
   a launcher from before Composer 1.9.1 does not know `update self` and answers
   `no such service: self`.
3. `./start.sh pull web` downloads the new project image. Nothing restarts.
4. Replace `compose.yml`, `start.sh`, `start.ps1` and `.proxy/` with the files of the
   project's new release. Keep `.secrets/`, `media/`, `logs/` and other data folders.
5. `./start.sh check --fix` repairs the files and removes services the stack no longer
   has. It can still report that `worker` has no container: the next step starts it.
6. `./start.sh` deploys the new image and applies the migrations.
7. `./start.sh check` must report no problem. Then open the address of a stored file
   while signed out: the answer must be 403.

### Things to avoid

| Do not | What happens | Instead |
|:--|:--|:--|
| Install a new project image from the Updates card while the stack still has a `celery` service and no `worker` | An image on DjangoLux 1.16 or later has no Celery. The update never finishes, the site stays on its maintenance page and scheduled work stops. The data is not harmed. The card itself refuses this from DjangoLux 1.17.1 on; an older one offers the button. | Follow the order above. If it already happened: `./start.sh self update`, then `./start.sh check --fix`, and the site comes back. |
| Trust a quiet Updates card on DjangoLux 1.15 or earlier | It cannot read the requirements of 1.16 and later. It offers nothing, or says `unsupported requirements: stack_schema`, and can look up to date. | Compare the version with the [changelog](https://github.com/debeski/django-lux/blob/main/CHANGELOG.md) and use the image route. |
| Keep the old files in `.proxy/`, or skip the signed-out test in step 7 | Up to stack schema 3 the proxy hands a stored file to anyone who knows its address. Private files arrive with the newer proxy files. | Take the proxy files of the project's release, or start from those of a fresh `python -m dlux startproject`, then test for the 403. |
| Go back by starting the old image | Migrations do not run backwards, so Composer refuses. | Return to the server snapshot, or start the old release on empty volumes and restore the backup from step 1 there. After `dlux_key relock`, run `./start.sh run -m web dlux_key revert` before going below 1.19. |
| Move a backup to another server without the old server's keys | Two-factor and mail secrets stay locked with the old `DLUX_KEY` or `DJANGO_SECRET_KEY`, also in a backup with a passphrase. The restore stops and changes nothing. | Keep both keys with the backup and enter the old one in the restore form. A backup from an older DjangoLux also needs "Ignore database version mismatch". |

## Built with DjangoLux

| Project | What it shows |
|:--|:--|
| [**Switch POS**](https://github.com/debeski/dlux-crm)<br><sub>Sales CRM · POS · Catalog · Finance</sub> | A sales system covering product catalogs, inventory, hybrid-currency pricing, invoices, finance and role-controlled sales workflows, on DjangoLux as the foundation of a day-to-day business application. |
| [**DLUX Control Plane**](https://github.com/debeski/dlux-panel)<br><sub>Fleet management · Secure operations · Deployment</sub> | A scoped control plane that monitors and operates fleets of DjangoLux Compose deployments through their outbound agents: enrollment, typed operational commands, update orchestration, audit history and security-focused administration. |

## Documentation

- [Documentation index](https://github.com/debeski/django-lux/blob/main/docs/README.md): every guide, grouped for operators and developers
- [Features](https://github.com/debeski/django-lux/blob/main/docs/FEATURES.md): the capability map
- [Getting Started](https://github.com/debeski/django-lux/blob/main/docs/getting-started.md): install, wiring and first launch
- [Developer Guide](https://github.com/debeski/django-lux/blob/main/docs/developer-guide.md): the mental model and integration patterns
- [Deployment Configuration](https://github.com/debeski/django-lux/blob/main/docs/deployment-configuration.md): every `DLUX_*` setting and environment variable
- [Reference](https://github.com/debeski/django-lux/blob/main/docs/reference.md): commands, routes, template tags and helpers
- [Standalone .dlb Backup Viewer](https://github.com/debeski/django-lux/blob/main/tools/dlb-viewer/README.md)
- [What's New](https://github.com/debeski/django-lux/blob/main/WHATS_NEW.md): each version in plain words
- [Changelog](https://github.com/debeski/django-lux/blob/main/CHANGELOG.md): every change in detail, and [Releasing](https://github.com/debeski/django-lux/blob/main/docs/RELEASING.md)
- [Security Policy](https://github.com/debeski/django-lux/blob/main/SECURITY.md), [Contributing Guide](https://github.com/debeski/django-lux/blob/main/CONTRIBUTING.md) and [Code of Conduct](https://github.com/debeski/django-lux/blob/main/CODE_OF_CONDUCT.md)

## License

DjangoLux is released under the [MIT License](https://github.com/debeski/django-lux/blob/main/LICENSE).
