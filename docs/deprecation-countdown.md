# Deprecation Countdown

This page records live compatibility contracts and their concrete removal targets.
Everything below that has a removal date goes in one release, 1.26.0.

## Active

### Celery for project tasks

DjangoLux runs none of its own work on Celery: its tasks run on `dlux_worker`
(the `worker` service, stack schema 5), and new projects get no Celery. See
[Task Runner](task-runner.md).
- **1.16.0:** Celery for project tasks is deprecated. Doctor check
  `tasks.celery_deprecated` warns while a project has a Celery app, beat entries
  or `CELERY_BROKER_URL`. A stack migrated by `./start.sh check --fix` keeps a
  project-only `celery` service for the project's own tasks.
- Generated stacks install no Celery. A stack that still runs a project `celery`
  service keeps it: Composer's `./start.sh check` warns about it (`celery`) and
  `check --fix` leaves it in place while it can run. Move the project's tasks to
  `@dlux.taskrunner.task` and `DLUX_TASK_SCHEDULE`
  ([Moving project tasks from Celery](task-runner.md#moving-project-tasks-from-celery)),
  then remove the service by hand.

DjangoLux keeps no Celery compatibility names: `dlux_settings()` does not define
`CELERY_BEAT_SCHEDULE` (a project that still runs Celery defines its own), the
backup and report availability checks are `system_backup_worker_available` and
`report_backup_worker_available`, and there is no `dlux.tasks` module; send
DjangoLux's tasks by name with `dlux.taskrunner.enqueue()`.

Task names stay `dlux.tasks.*`.

### `use_celery` in the backup settings

The switches for background builds on the task worker are `backup_config.run_in_background`
and, for the report backups, `DLUX_CONFIG['reports']['backup_run_in_background']`. Their older
names `use_celery` and `backup_use_celery` are read in `config.json`, `DLUX_CONFIG`, an import
and the stored row; where both stand, the new name counts. While backups in the background are
off, DjangoLux also stores and exports `use_celery: false`, so a release that knows only the old
name keeps them off after a rollback. `DLUX_CONFIG` and `config.json` get no such copy: a release
that knows only the old name takes a switch that stands there under the new one alone for on.
Keep a switch that is off under both names there while a return to such a release is possible,
also `backup_run_in_background`, which has no stored copy at all:

```python
DLUX_CONFIG = {
    "backup": {"run_in_background": False, "use_celery": False},
    "reports": {"backup_run_in_background": False, "backup_use_celery": False},
}
```

The doctor names a project whose `config.json` or `DLUX_CONFIG` has only an old name
(`settings.old_names`); both together are fine. The old names are removed in 1.26.0; change them
in the project's configuration.

### `show_sections_manager` in the sidebar settings

The Sections button is in [the user menu](user-menu.md), and its switch is
`titlebar_config.show_sections_button`. The older one, `sidebar_config.show_sections_manager`, is
read in `config.json`, `DLUX_CONFIG`, an import and the stored row; where both stand, the new name
counts. No migration moves it: a release that knows only the old name reads the row after a
rollback, and the files of a project have to be read in either case. DjangoLux stores and exports
the old one with the same value beside the new one, unless `sidebar_config` is empty, which leaves
the sidebar to the project. Only the switch itself is taken over. Whether the sidebar or its
toolbar was on does not count, since the button stands in neither.

The doctor names a `config.json` or `DLUX_CONFIG` that has only the old name (`settings.old_names`).
As with `use_celery`, keep a switch that is off under both names there while a return to such a
release is possible. The old name is removed in 1.26.0.

### The `docker-socket-proxy` service

Generated stacks have no `docker-socket-proxy`: `composer-executor` answers
`composer-agent`'s Docker reads, and the proxy's container inspect would hand the
agent every service's environment. The stack contract lists it under
`removed_services`, and only `composer-executor` may mount the Docker socket, so a
proxy still in the stack is a contract violation. Composer's
`./start.sh check` warns about it (`docker-proxy`), and `./start.sh check --fix`
removes its container and its service from the generated Composer block.

### Homepage settings aliases

`SystemSettings.homepage_config` holds the homepage and the public page, and it is all DjangoLux reads. `home_url`, `public_root_config` with its flat names (`public_root`, `public_root_url` and the others) and `profile_config['allow_user_home_url']` are accepted in `config.json`, `DLUX_CONFIG` and an import that has no `homepage_config`, and mirrored on save and in `get_system_config()`; they are scheduled for removal in 1.26.0. Both columns stay in the row until then, and what a project writes only there is heard as [Saving settings](system-configuration.md#saving-settings) says. The doctor names a `config.json` or `DLUX_CONFIG` that has only the older names, also inside its `homepage_config` (`settings.old_names`). Move host code to `homepage_config` now, or read it with `dlux.utils.homepage_settings()`; user-facing copy should call the anonymous destination the public page.

### The sidebar on the public page

The sidebar is for signed-in people, so `homepage_config.public.show_sidebar` and its older name `show_sidebar_on_public` have no effect. Both are accepted in `config.json`, `DLUX_CONFIG`, an import and a stored row, always read as `false`, and are named by neither the doctor nor the review of an import. A project need not change anything. They go with the homepage aliases in 1.26.0.

### Global-search titlebar aliases

`SystemSettings.search_config` is canonical. `titlebar_config.global_search_mode` and `titlebar_config.global_search_include_data` remain accepted and mirrored, and are removed in 1.26.0. The doctor names a `config.json` or `DLUX_CONFIG` that sets the search only through them (`settings.old_names`). Move host code to `search_config` now.

### Static/template compatibility paths

The `dlux/main/css/{main,buttons,index_cards}.css` compatibility stylesheets and `dlux/includes/messages.html` template shim are removed in 1.26.0. New project code should use `dlux/base/css/...` and `dlux/notifications/messages.html`.

### Embedded strings block

Pages load the strings table as a script and set `window.DLUX_STRINGS`
([Translations](translation-guide.md#strings-in-the-browser)); they no longer embed
it as `<script id="dlux-strings-data" type="application/json">`. For project scripts
that still parse that block, `base_head.js` adds an
empty element with that id whose `textContent` serialises `window.DLUX_STRINGS`
when read. Read `window.DLUX_STRINGS` or `window.dluxString()` instead; the element
is removed in 1.26.0.

### Public package facades

The `dlux.forms`, `dlux.models`, `dlux.reports`, `dlux.discovery`, `dlux.backup`, and `dlux.translations` package facades are public API and remain permanently. Their internal module splits do not require host-project import changes.

### Project-owned PDF adapters and file-history models

As of v1.12.0b2 DjangoLux owns file history (`dlux.FileVersion`) and the wiring between the file card, Scan, viewer, page editor and history (`register_document_file()`, see [Document files](document-files.md)). `PdfEditorView` with a project adapter, and a project's own history models, keep working unchanged until 1.26.0. Move to `register_document_file()` and run `dlux_adopt_file_history <app.Model>`; the adapter path is scheduled for removal in 1.26.0.

### `pdfjsLib` before PDF.js loads

`dlux/pdf/assets.html` loads PDF.js on demand (see
[PDF Toolkit](pdf-toolkit.md#integration)). Before it has loaded,
`dlux/pdf/js/pdfjs.js` sets `window.pdfjsLib` to a stand-in whose
`getDocument(source).promise` (and `destroy()`) loads PDF.js first and a
`GlobalWorkerOptions.workerSrc` set on it carries over, so project code that
calls `window.pdfjsLib.getDocument()` keeps working. Nothing else on the stand-in works. Switch
to `const pdfjsLib = await window.DluxPdfJs.load()`; the stand-in is removed in
1.26.0.

### `destroy()` on a loaded PDF.js document

PDF.js 6 removed `PDFDocumentProxy.prototype.destroy()`; a document is released
by destroying its loading task. So that project code calling `pdf.destroy()` on
a resolved document keeps working, `DluxPdfJs.load().getDocument()` restores a
`destroy()` on the returned document that destroys the loading task. Call
`loadingTask.destroy()` instead; the document-level shim is removed in 1.26.0.

### `dlux/tutorial/main.html`

The guided tour loads on its first click, so `dlux/base.html` does not include
`dlux/tutorial/main.html`. The template is kept and renders nothing for projects
that include it; remove the include. Removed in 1.26.0.

### `dlux/panel/css/main.css`

Pairing with a central panel is a part of the Links window, so DjangoLux has no Control
Panel page of its own: `dlux/panel/main.html` and `dlux/panel/js/main.js` are gone, and
`/sys/control-panel/` opens the window. The stylesheet stays at its path because project
pages load it for `dlux-control-card`; copy the rules you use into the project. The
card rules DjangoLux itself no longer uses are removed in 1.26.0.

### Composer `self update`

Composer 1.9.1b1 (wrapper 5) replaces `./start.sh self update` with `./start.sh update self`, and a plain `./start.sh update` now refreshes the deployer before the stack. `self update` stays as a deprecated alias that prints a pointer to `update self`. DjangoLux keeps showing `./start.sh self update` to stacks whose Composer is too old for an operation (`dlux.updater.ops`, `dlux.relay`, `dlux_relay`, `dlux_ops_composer_behind_host`), because those stacks' wrappers and Composer do not know `update self`. Remove the alias, and switch that guidance to `update self`, only once DjangoLux's Composer floor is at least 1.9.1 and wrapper 5 has been out through one stable cycle; target 1.26.0.

### Raw `ImageField` for project images

As of v1.8.4 a model image or font belongs in the asset library through
`ManagedAssetField`, not a plain `ImageField`/`FileField`. See
[Managed assets](managed-assets.md).

Nothing is removed — Django's own fields are not dlux's to deprecate — but a
project adding a new raw image field is going against the standard, and the
namespaced picker, the permission-checked instant upload and the clean-up action
do not apply to it. Existing fields migrate by adding the asset field beside the
old one and adopting the stored file on first save; `SystemSettings.logo` and
`favicon` are dlux's own example of that pairing and stay readable indefinitely.

`Profile.profile_picture` is a deliberate exception and stays an `ImageField`.
An avatar is one person's, not a reusable library file, and nothing else should
be able to pick it — putting it in a shared, de-duplicating library would be the
wrong shape even before the permission question of a user editing their own row.

## Removed in v1.8.0

- `dlux.constants` — import from `dlux.system.constants`.
- Cookie-based assisted-entry preference (`enable_prefill`) — use `sticky_forms_enabled()` and `sticky_form_initial()`.
- The generated `dlux-updater` Compose service — reconciliation/migrations moved to `celery` `pre_start`; the state tick moved to Celery Beat. Existing generated stacks migrate through `./start.sh check --fix`.

## Removed in v1.10.0

Four compatibility contracts reached their removal date. Nothing below is importable, selectable
or accepted any more; each entry says what to use instead.

### `AUDIT_FIELD_NAMES`

`dlux.utils.AUDIT_FIELD_NAMES` was a plain alias of `DEFAULT_AUDIT_COLUMNS` and never carried a
project's additions. Use `dlux.system.constants`: `audit_column_names()` for the columns gated by
`show_audit_fields`, `deletion_column_names()` for the soft-delete pair, and
`record_visibility_column_names()` for both. Each is extensible by a host project through
`DLUX_AUDIT_COLUMNS` / `DLUX_DELETION_COLUMNS`. Note also that `deleted_by` is no longer treated
as an audit column: a deletion is not a change history, so it answers to `show_soft_deleted` and
the superuser gate along with `deleted_at`.

### In-container update executor

Removed: `DLUX_UPDATE_EXECUTOR = "inline"`, the executor behind it (the in-container check,
apply and rollback paths of `dlux.updater.service`, and the release-selection helpers
`fetch_simple_index` / `select_latest_candidate` that only it used), and the
`python -m dlux enable-updater` / `enable-agent` Compose migrations (`dlux.scaffold.legacy`).
Composer has performed every inline update since v1.8.0; `DLUX_UPDATE_EXECUTOR` is now ignored.
Existing generated stacks migrate with `./start.sh check --fix`. See
[Verified Inline Updates](inline-updater.md#who-does-what).

### `archive_file` names on the file widget

The file-upload widget kept its first names, from before it was part of DjangoLux. They were
replaced in v1.8.3 and the shims are gone:

| Removed | Use |
| --- | --- |
| `build_archive_file_field(...)` | `build_file_field(...)` |
| `_build_archive_file_widget(...)` | `_build_file_widget(...)` |
| `archive_file_*` translation keys (read as a fallback) | `file_field_*` |
| `class="archive-file-input"` selecting the file-card template | `dlux-file-input` |
| `.archive-file-*` classes, `data-archive-file-*` attributes | `.dlux-file-*`, `data-dlux-file-*` |

A project's own helpers built on `DluxFileInput` are not these shims and keep their names. A
project whose own widget still carries `archive-file-input` must move to `dlux-file-input`.

### `advanced_filter_helper`

`dlux.utils.advanced_filter_helper` is removed. It is superseded by the ribbon (`dlux.ribbon`),
which derives a list page's filter band from the FilterSet instead of a per-view
`advanced_config` dict, and whose layout is an administrator setting rather than fixed markup. See
[Ribbon](ribbon.md). `setup_filter_helper()` remains for a plain filter bar. A
project that still calls the helper must adopt the ribbon before it upgrades past v1.9.x.

## Removed in v1.16.3

### App-side wheel download, attestation and install

Reconcile rebuilds a lost active pointer from the runtime volume only: `web` and
`worker` have no internet, and Composer stages every release. The helpers that
fetched, attested and installed a wheel inside the application container are
removed:

| Removed | Use |
| --- | --- |
| `dlux.updater.manifest.download_wheel`, `verify_pypi_attestation` | Composer's agent (`composer/dlux_release_source.py`) |
| `dlux.updater.manifest` constants `ALLOWED_DOWNLOAD_HOSTS`, `MAX_INDEX_BYTES`, `MAX_WHEEL_BYTES`, `PYPI_PROJECT_REPOSITORY`, `PYPI_PROJECT_REPOSITORY_NAME`, `PYPI_RELEASE_WORKFLOW` | Composer's own release-source constants |
| `RuntimeStore.install_wheel`, `wheel_path`, `activate_stage` | Composer's staging into `releases/<version>/` |

The `DluxUpdateState` columns `active_wheel_url`
and `active_wheel_sha256` stay, and nothing reads them. See
[Recovery and rollback](inline-updater.md#recovery-and-rollback).

## Removed in v1.19.0

### Archive form class names

The document-form and form-card classes kept their first names as
aliases. A project that still uses an old name loses its styles; rename it:

| Removed | Use |
| --- | --- |
| `.archive-form-actions` | `.dlux-form-cards` |
| `.archive-form-action`, `-icon`, `-copy`, `-title`, `-meta`, `-primary`, `-secondary`, `-neutral` | `.dlux-form-card`, with the same suffixes |
| `.archive-document-form` | `.dlux-document-form` |
| `.archive-checkbox-field` | `.dlux-checkbox-field` |

The custom properties are `--dlux-document-form-*`.

## Removed in v1.20.0

### `'unsafe-inline'` and `'unsafe-eval'` in a project's `script-src`

System check `dlux.W201` is an error for a project whose `CONTENT_SECURITY_POLICY`
allows `'unsafe-inline'` or `'unsafe-eval'` for scripts, so `manage.py check`,
`migrate` and the deploy stop until the policy is `[SELF, NONCE]`, the one
generated projects send. Move inline scripts and handlers as
[Content Security Policy](security-dsrp-1.md#content-security-policy) describes; a
project that cannot do that yet silences the check there. A server whose project image
has DjangoLux older than 1.17 is not offered the release until it runs a newer image.

## Removed in v1.21.0

- **`DLUX_SECRET_KEY`, `DLUX_TOTP_SECRET_KEY` and `DLUX_EMAIL_SECRET_KEY`**: `DLUX_KEY` replaces
  them. The first `migrate` with a name still set locks its secrets with the current key;
  remove the name afterwards, not before
  ([The deployment key](deployment-configuration.md#the-deployment-key)).
- **The `updater` extra**: `django-lux[updater]` installed nothing. Drop `updater` from a project's
  requirements; pip warns about it and installs the rest.
- **The migration from `django-microsys`**: the command `dlux_migrate_from_microsys` and its
  guide. A logo or icon still stored under `microsys/branding/` is uploaded again in System
  Settings.
