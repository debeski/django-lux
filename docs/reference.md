# Reference

A lookup sheet: management commands, routes, configuration keys, template tags and
helpers. How each feature behaves is in its own guide (see
[Feature Guides](#feature-guides)); every `DLUX_*` setting and environment variable
is in [Deployment Configuration](deployment-configuration.md).

- [Scaffold Commands](#scaffold-commands)
- [Management Commands](#management-commands)
- [Routes](#routes)
- [Configuration Keys](#configuration-keys)
- [Tables](#tables)
- [Helpers](#helpers)
- [Template Tags and Filters](#template-tags-and-filters)
- [Authorization Contracts](#authorization-contracts)
- [Optional SSO Packages](#optional-sso-packages)
- [Feature Guides](#feature-guides)
- [Codebase Entry Points](#codebase-entry-points)

## Scaffold Commands

| Command | Purpose |
| --- | --- |
| `python -m dlux startproject myproject` | Create a new DjangoLux-ready Django project (prompts for image/repo on a TTY). |
| `python -m dlux startproject myproject --image acme/app:tag --repo acme/app` | Set the Docker image (written to `.secrets/.env` as `WEB_IMAGE`) and the GitHub repo for the release URL non-interactively. |
| `python -m dlux startproject myproject --no-input` | Scaffold without prompting; use `--image`/`--repo` values or their defaults (CI). |
| `python -m dlux startapp billing` | Create a new DjangoLux-native app in the current project. |
| `python -m dlux startapp billing --register` | Create the app and also patch project settings and URLs. |
| `./start.sh update` | Update the Composer deployer, then pull and recreate the stack and resident pair (wrapper 5+). Name services to update only those. |
| `./start.sh update self` | Update only the Composer deployer, pinned to its channel's signed release in `.composer-image` (wrapper 7+). `self update` is a deprecated alias. |
| `./start.sh check` | Inspect a generated stack for Composer topology, runtime-volume, and migration drift. |
| `./start.sh check --fix` | Apply only Composer's recognized, reviewed repairs; originals are preserved under `.xclude/` and the resulting Compose configuration is validated. |


Generated project baseline:

- `.secrets/.env` with scaffolded bootstrap secret values, readable by its owner only (`0600`)
- `config/settings.py` wired for env-driven Django secret, Postgres and Redis cache
- `config/settings.py` wired with `corsheaders` / `csp`, their middleware, and starter
  CORS/CSP settings
- `compose.yml` and `compose.dev.yml` keeping the standard inline-env pattern
- a generated Docker baseline with `web`, `worker` (DjangoLux's task worker), outbound-only `composer-agent`
  (no Docker access), the isolated `composer-executor` that holds the real Docker
  socket and answers every Docker request of the agent, `db`, `redis`, `caddy` (active proxy; `nginx` fallback), and internal
  `smtp-relay` services. Compose 5.3.0 or later is required for the `worker`
  `pre_start` migration hooks; `./start.sh check --fix` repairs existing stacks.
- `requirements.txt` pinned to the generated stable `django-lux` release with the
  `updater`, `ocr` and `pdf` extras, and to gunicorn's major version
- `config/settings.py` `LOGGING` sending warnings and `django.request` errors, with
  their traceback, to stderr (the container log); `DEBUG` lowers the root level to
  `DEBUG`
- a persistent `dlux_runtime` volume, project-owned process supervisor, and a
  proxy-served maintenance/progress page

Generated app scaffold baseline:

- discovery-friendly `models.py`, `forms.py`, `filters.py`, `tables.py`, `views.py`,
  `urls.py`, `translations.py`, templates, and tests
- example models named after the app (`<App>Record`, `<App>Section`, …) with list,
  detail, form and delete templates whose text comes from `DLUX_STRINGS` (the app's
  `translations.py`, English and Arabic)
- optional `--register` patching for `INSTALLED_APPS` and root project URLs, planned
  before anything is written ([getting started](getting-started.md#fastest-greenfield-start))
- modal/list conventions that align with Dlux discovery, sections, and table/filter helpers

## Management Commands



### Setup and settings

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_setup` | Create migrations, apply migrations, and run the config check. |
| `python manage.py dlux_setup --skip-check` | Skip the validation pass after setup. |
| `python manage.py dlux_setup --no-migrate` | Skip `makemigrations` and `migrate`. |
| `python manage.py dlux_setup --skip-configure` | Do not append the `dlux_settings(globals())` helper to the active settings module. |
| `python manage.py dlux_settings status` | Inspect the `SystemSettings` singleton without creating it. |
| `python manage.py dlux_settings configure` | Mark the singleton configured without replacing its values. |
| `python manage.py dlux_settings unconfigure` | Preserve settings but mark setup incomplete so `/sys/setup/` opens again. |
| `python manage.py dlux_settings delete --yes` | Delete the singleton row; the next load recreates it. |
| `python manage.py dlux_settings reset --yes` | Recreate the singleton from model defaults and mark it unconfigured. |
| `python manage.py dlux_settings export --output config.json` | Export portable System Settings JSON. |
| `python manage.py dlux_settings import --input config.json` | Import portable System Settings JSON and mark setup configured. |

### Diagnostics and stack contract

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_doctor` | Run the deployment doctor: settings wiring, URLs, database, migrations, cache, SMTP, static files, and production-safety checks. Exits 1 when any check fails. |
| `python manage.py dlux_doctor --format json` | Emit the machine-readable report Composer consumes. |
| `python manage.py dlux_doctor --group security` | Limit to one group (`settings`, `urls`, `database`, `services`, `static`, `security`, `packages`); repeatable. |
| `python manage.py dlux_doctor --strict` | Exit 1 on warnings as well as errors. |
| `python manage.py dlux_doctor --apply` | Apply the safe fixes for failing checks (for example `collectstatic`). |
| `python manage.py dlux_doctor --apply --allow-stateful` | Also run fixes that mutate the database (`migrator`). |
| `python manage.py dlux_check` | Deprecated alias for `dlux_doctor`; warns on stderr and delegates. |
| `python manage.py dlux_stack_contract` | Print the stack contract (services/networks/mounts/env) as JSON, version-stamped, for the release actually running. Generated stack files carry its `schema_version` as a stamp; see [Stack Schema Stamps](stack-schema.md). |
| `python -m dlux.mount_access gate` | Entrypoint check: under a non-root uid, exit 78 naming any path in the top two levels of the container's mounts the app cannot use; a root process passes. See [File permissions](deployment-configuration.md#file-permissions). |
| `python -m dlux.mount_access report` | The same check over every entry, as JSON; as root it judges uid 10001 (gid 0). |
| `python manage.py dlux_runtime_contract` | Print the runtime-volume contract (layout, `active.json`, which process writes what) as JSON. |
| `python manage.py dlux_relay [OPERATION ...]` | Report whether the Composer egress relay answers and which operations it offers; exits non-zero if a named operation is not on offer. See [Outbound Requests](outbound-requests.md). |

### Backups, assets and data

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_backup [--scope data\|full] [--trigger update\|manual\|scheduled] [--requested-by NAME]` | Take a system backup in the foreground (server key, system data included) and print one JSON line: `ok`, `token`, `status`, `trigger`, `scope`, `rows`, `files`, `size`, `path`, `error`. Exits non-zero unless it completed, and never leaves an automatic retry armed. Composer runs it before an operator's `dlux update`/`dlux rollback`. |
| `python manage.py dlux_prune_assets [--apply] [--namespace NS] [--kind KIND] [--include-shared]` | Report managed assets that nothing references, through any relation; `--apply` deletes them, each row before its file. Limit by namespace (repeatable) or kind; the shared pool is skipped unless asked for. See [Managed Assets](managed-assets.md). |
| `python manage.py dlux_key [status\|relock\|revert\|adopt] [--old-key]` | Show which key locks the stored secrets and server-key backups, move them to `DLUX_KEY`, bring the secrets back to the earlier key before a rollback below 1.19, or take over a database moved from another server ([The deployment key](deployment-configuration.md#the-deployment-key)). Prints no key or secret. |
| `python manage.py dlux_prune_activity_log --dry-run` | Preview log rows outside configured category retention windows. |
| `python manage.py dlux_prune_activity_log` | Delete rows outside configured category retention windows. |
| `python manage.py dlux_backfill_report_activity` | Count, per report model, the records with no `CREATE` activity row (saved before activity logging), which reports therefore never count. `--apply` writes them from each record's creation time, creator, scope and number, marked `details.backfilled`; reruns skip what is already logged. `--model app.Model` (repeatable) limits the run. On a generated stack: `./start.sh run -m web dlux_backfill_report_activity`. |

### Document files and OCR

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_adopt_file_history app_label.Model [--apply] [--verify]` | Copy a project's own file-history rows into `dlux.FileVersion`; archived files stay where they are. `--verify` checks every source row against its copy. See [Document Files](document-files.md). |
| `python manage.py dlux_ocr_backfill` | OCR existing registered document files in resumable batches (`--files`, `--batch-size`, `--limit`, `--enqueue`, `--retry-failed`, `--restart`, `--dry-run`). See [OCR](ocr.md). |
| `python manage.py dlux_adopt_ocr_text app_label.Model [--apply]` | Copy a project's own OCR rows into `dlux.FileText`. |

### Translations

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_translations` | Audit translation strings: keys missing from a language, looked up but undefined, permission/model labels, duplicates, and values left in English. See [Translations](translation-guide.md#auditing-strings). |
| `python manage.py dlux_translations --lang ar --stub ar` | Print every Arabic gap as paste-ready entries grouped by `translations.py`. |
| `python manage.py dlux_translations --fail [--check …] [--app LABEL] [--json] [--core]` | Exit 1 on failing gaps (CI); limit checks or apps, emit JSON, or audit DjangoLux's own catalogue. |

### Seed data

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_seed` | Dry-run auto-discovery and show the project models and empty canonical dependencies that would be seeded. |
| `python manage.py dlux_seed --count 25 --seed 42 --apply` | Generate 25 deterministic rows per discovered project model from field metadata. |
| `python manage.py dlux_seed --count 25 --log --apply` | Generate rows and one reportable `CREATE` activity entry per row, attributed to random active users. |
| `python manage.py dlux_seed --user-id 1 --scope-id 1 --apply` | Generate rows attributed to one user and scope; either attribution option implies `--log`. |
| `python manage.py dlux_seed app.Model --apply` | Seed only the named model; `--app`, `--exclude`, `--database`, and `--no-populate` further constrain the run. |

### Generated-stack internals

| Command | Purpose |
| --- | --- |
| `python manage.py migrator` | Internal generated-project migration/static/bootstrap command, run by the `worker` service's Compose `pre_start` hook under the runtime supervisor. |
| `python manage.py migrator -mm` | Force makemigrations for every target app, then migrate, then collectstatic. |
| `python manage.py migrator -nm` | Skip makemigrations and migrate; still collect static. Mutually exclusive with `-mm`. |
| `python manage.py migrator -a APP` | Scope the target-app list instead of auto-discovering local apps. |
| `python manage.py dlux_reconcile` | Reset the active runtime pointer to the baked image when a volume-pinned release is not newer than it. Touches only the runtime volume and always exits 0, so it runs before migrations. |
| `python manage.py dlux_image_gate --baked-dlux-version X.Y.Z` | Print, as JSON, whether a candidate image adopts, keeps or blocks the active DjangoLux release. |
| `python manage.py dlux_update_worker` | Legacy update queue worker. Generated stacks do not run it: the scheduled state tick hands update intent to Composer. |

### Task worker

| Command | Purpose |
| --- | --- |
| `python manage.py dlux_worker [--threads N] [--queue NAME] [--no-schedule]` | Run the DjangoLux task worker (the `worker` service of a generated stack). It runs queued tasks in a thread pool plus `DLUX_TASK_SCHEDULE`, sends a heartbeat, recovers runs lost with a dead worker and prunes finished runs. On SIGTERM it exits after running tasks finish. See [Task Runner](task-runner.md). |
| `python manage.py dlux_worker --burst` | Run what is due now in this process, then exit. |
| `python manage.py dlux_worker --check` | Exit 0 when a worker on this host has a fresh heartbeat (container healthcheck). Runs without Django's system checks. |

### `dlux_seed` behaviour

`dlux_seed` excludes Django/Dlux internals, unmanaged/proxy/auto-created models, and
models outside the project root. Set `dlux_seed = False` on a project model that
must never receive generated rows, or `dlux_seed = True` to explicitly include a
model outside the normal project-path heuristic. It generates choices, text,
numbers, decimals, booleans, dates/times, UUIDs, JSON, IP addresses, required
files, foreign keys, one-to-one relations, and automatic many-to-many relations.
Required PDF fields receive a valid one-page PDF with a complete cross-reference
table, so downstream PDF readers can open and rewrite seeded files. Optional file
fields remain empty. Unsupported required fields or unresolved relation cycles are
reported and skipped without aborting valid models.

Activity logging is off by default. `--log` chooses a random active user for each
seeded row and writes a `user`-category `CREATE` entry in the same transaction, so
the work is included in General Reports. `--user-id` fixes the actor for every row;
`--scope-id` fixes the scope for every row; either option enables logging without a
separate `--log`. Without a fixed scope, the command uses the selected actor's scope
or the scope assigned to the generated model row. Standard Dlux `created_by`,
`updated_by`, and `scope` relations receive the same attribution.

Projects with canonical lookup data can declare ownership through their local
`populate` command:

```python
class Command(BaseCommand):
    dlux_populate_models = (
        "catalog.Category",
        "catalog.Supplier",
    )
```

If that command accepts `--models`, DjangoLux passes only empty related model
labels; otherwise it runs `populate` once. Models owned by `populate`
are reused as dependencies and never receive random rows from `dlux_seed`.
`--no-populate` preserves that ownership: empty canonical models stay empty and
dependent seed models are reported as skipped.

## Routes

### Core Routes

The routes operators and integrators reach directly. Internal JSON endpoints that
shipped pages call are left out; `dlux/urls.py` has every route.

| Route | Purpose |
| --- | --- |
| `/accounts/login/` | Login screen |
| `/accounts/logout/` | Logout |
| `/accounts/register/` | Public registration form; returns 404 unless enabled |
| `/accounts/register/sent/` | Generic registration email-sent response |
| `/accounts/register/verify/<token>/` | Email verification endpoint for hashed-token registrations |
| `/policies/terms/`, `/policies/privacy/` | Public page for a policy pasted in System Settings (`policy_page`); 404 when none is pasted |
| `/accounts/register/resend/` | POST-only: send a pending link sign-up's verification link again after the resend wait; same answer for every address |
| `/accounts/email-code/` | Passwordless sign-in / sign-up: email address; 404 unless `registration_method` is `email_code` |
| `/accounts/email-code/verify/` | Enter the emailed 6-digit code |
| `/accounts/email-code/resend/` | POST-only: a new code after the resend wait |
| `/accounts/email-code/consent/` | Agreement step for a new account when `registration_require_consent` is on |
| `/accounts/social/<provider>/start/` | POST: begin Google or Apple sign-in (`google`, `apple`); 404 unless the provider is configured and the relay offers it. See [Sign in with Google and Apple](social-signin.md) |
| `/accounts/social/<provider>/callback/` | The provider's redirect URI: GET (Google), or Apple's form POST, held and resumed by GET |
| `/accounts/social/<provider>/continue/` | "Signing you in" page that waits for the worker |
| `/accounts/social/<provider>/status/` | JSON `{"state": "pending" \| "ready" \| "error"}` for that page; never the identity |
| `/accounts/social/<provider>/finish/` | POST: find, link or create the account and sign in, asking for consent first when required |
| `/accounts/profile/connect/<provider>/` | Dialog: connect a Google or Apple account to the signed-in one, after the password and a two-factor code. See [Connected accounts](social-signin.md#connected-accounts) |
| `/accounts/profile/connect/<provider>/open/` | Opens the provider once, for the flow that dialog started |
| `/accounts/profile/disconnect/<id>/` | Dialog: disconnect one, with a new password first when it is the only way in |
| `/accounts/confirm/` | For an account without a password: confirm with an emailed code or a connected provider; lasts ten minutes |
| `/accounts/confirm/<provider>/` | POST: the provider part of that page |
| `/accounts/confirm/code/` | POST: email the two-factor code the two dialogs ask for |
| `/sys/users/<id>/accounts/<id>/remove/` | POST, superuser with their own password: disconnect a user's account |
| `/accounts/overview/` | [The Overview](overview-page.md): what needs attention, pins, sign-ins, site health, own activity |
| `/accounts/profile/` | [The Account page](account-page.md): `?section=security` and `?section=devices` open its other sections. GET shows, POST changes the own password |
| `/accounts/profile/sessions/<session_key>/revoke/` | POST-only revocation for one of the current user’s signed-in sessions |
| `/health/` | Django health-check endpoint for readiness checks |
| `/fonts/<slug>.css` | `@font-face` rules for one font System Settings allows, plus `--dlux-main-font`; public, cached for an hour; 404 for any other font. Linked by `dlux/public_base.html` |
| `/sys/api/styles/<version>.css` | Every registered font's `@font-face` rules, the font picker samples, custom theme swatches and the default `--dlux-main-font`/`--dlux-font-fallback`; public, cached for good under its version (a digest of the content). Linked by `dlux/base.html` |
| `/sys/api/home-screen/<version>/<language>.webmanifest`, `/sys/api/home-screen/<version>/<icon>.png` | The web manifest and its square icons (`180`, `192`, `512`, `maskable-512`), made from System Settings; public, cached for good under their version, 404 at an older one |
| `/sys/setup/` | First-launch setup language gate and system setup wizard |
| `/sys/options/` | Options view, the Preferences tab of [the Options tabs](options-tabs.md) |
| `/sys/settings/step/<slug>/` | Superuser-only (`settings_step`): GET opens and POST saves one System Settings step. See [The address of a step, and a step on a page](adding-system-settings.md#step-5b--the-address-of-a-step-and-a-step-on-a-page) |
| `/sys/files/media-access/` | Asked by the proxy before it serves a private `/media/` file (`X-Forwarded-Uri`); answers 204 or 403. `DluxMiddleware` also answers this root URI when the project mounts `dlux.urls` under a prefix. See [Stored files](deployment-configuration.md#stored-files-media). |
| `/sys/options/app-settings/<namespace>/` | Superuser-only modal for settings registered with `register_app_settings(...)` |
| `/sys/options/app-settings-group/<group_id>/` | Superuser-only modal for a tile registered with `register_app_settings_group(...)`: every grouped section, one Save |
| `/sys/users/` | User management |
| `/sys/registrations/` | Superuser-only pending public registration approvals |
| `/sys/registrations/<int:pk>/approve/` | POST-only public registration approval |
| `/sys/registrations/<int:pk>/reject/` | POST-only public registration rejection |
| `/sys/reset_password/<int:pk>/` | Staff password-reset endpoint for a target user |
| `/sys/logs/` | Activity log |
| `/sys/logs/<int:pk>/details/` | Activity log detail modal |
| `/sys/reports/` | Activity reports overview; its user buttons open `/sys/users/<pk>/report/` in the activity view (`user_report_access()`) for report viewers without user-directory/activity-log access |
| `/sys/reports/backup.zip` | Permission-gated report backup ZIP |
| `/sys/reports/export/start/` | `POST`: start Export Entries on the task worker (`{async, status_url}`), or `{async: false, download_url}` without one |
| `/sys/api/jobs/<token>/` | A background job's status for the user who started it (`dlux.background_jobs.payload`) |
| `/sys/api/jobs/<token>/download/` | That job's file, while the user still holds the kind's permission |
| `/sys/backup/` | Superuser-only full system backup and restore page. Its two histories paginate with `backups-page` and `restores-page` (fixed sizes 10 and 5) |
| `/sys/backup/create/` | Create a `.dlb` system backup: `backup_encryption` (`server_key` default, `passphrase` + `backup_passphrase`/`backup_passphrase_confirm`, `none`), `backup_scope` (`full`/`data`), `include_system_data` (`1` default, `0` = portable). Returns 409 while another backup is pending or running |
| `/sys/backup/<token>/status/` | Backup status JSON, including `log` (console history), `elapsed`, `eta`, `encryption`, `system_data_included` |
| `/sys/backup/<token>/download-chain/` | ZIP of every chain member from the full backup up to this increment |
| `/sys/backup/<token>/cancel/` | POST-only: cancel a pending or running backup (JSON for XHR, redirect otherwise) |
| `/sys/backup/<token>/delete/` | POST-only: delete a finished backup and its file; refused while it is active |
| `/sys/backup/upload/` | Upload an encrypted `.dlb` for restore |
| `/sys/backup/restore/` | Start a system restore from an uploaded or existing `.dlb`. `other_server_key` opens a backup made with another server's key; `clear_secrets` (`yes`) restores without the secrets no key opens. Refused before it is queued when the header names a key that is missing or wrong |
| `/sys/scopes/manage/` | Scope management |
| `/sys/scopes/delete/<int:pk>/` | POST-only scope delete; blocked with related-object details when records still reference it |
| `/sys/groups/manage/` | Permission group / preset management (requires `dlux.manage_groups`) |
| `/sys/groups/<int:pk>/delete/` | POST-only group preset delete; ignores the preset sidecar and permission M2M but blocks on assigned users/history |
| `/sys/groups/<int:pk>/members/` | Preset membership modal + who/which/when history |
| `/sys/sections/` | Section management |
| `/sys/api/dlux-update/runtime-health/` | HMAC-authenticated version health of the running processes, read by the updater |
| `/sys/api/task-worker-health/` | POST-only, staff: re-read the Options Tasks row (`dlux_worker` heartbeats, due and failed runs) as JSON |

### Route Access Contracts

- `/sys/sections/`, `/sys/section/details/`, `/sys/section/delete/` and the
  subsection CRUD endpoints require the section permissions. Section detail, delete
  and subsection CRUD accept only a discovered Dlux section or section child model,
  never an arbitrary `model=` token.
- Section Manager searches the selected model through one DjangoLux-owned `keyword`
  field, with no Advanced controls. It keeps the discovered FilterSet's unbound
  queryset restrictions and the model manager's scope; project-specific filter
  fields apply only on their own list pages.
- `/sys/users/` and the user-detail page and modal require `auth.view_user` for
  staff users; superusers bypass.
- `/sys/reset_password/<int:pk>/` requires `auth.change_user` and the same
  staff, scope, superuser and rank checks as the user-management modals
  (`can_modify_target_user`). It refuses the signed-in user's own account, which
  changes on the profile page, and the users table does not offer it there. A new
  password equal to the target's current one is refused, and so is one the password validators reject (including the configured
  strong-password rules). The users page submits the Reset Password dialog in the
  background (`X-Requested-With: XMLHttpRequest`): a refusal changes nothing and
  answers `400` with the re-rendered form, so the errors show in the open dialog
  without the submitted passwords; a success answers `{"ok": true}`, sends a success
  notification and reloads the page. A plain form POST redirects to the users list
  with an error or success notification.
- `/accounts/profile/` offers `sign_out_other_sessions` only on the user's own
  password-change form, and only while `prevent_multiple_active_sessions` is off.
  When ticked, a successful change keeps the current browser, deletes every other
  session, its database copy included, marks their presence rows ended and revoked, and
  lets Django rotate the kept session key. Trusted devices stay trusted. The backend
  ignores a forged toggle while single-session enforcement is on.
- Signed-in devices and session revocation resolve through the configured
  `SESSION_ENGINE`: database rows for database sessions, `UserPresenceSession` as
  the index for cache-backed ones, `dlux.cache_sessions` included. Missing cache entries are omitted and their stale
  presence rows closed without being marked revoked.
- The create-user modal can set `profile.preferences["force_password_change"]`.
  `DluxMiddleware` then sends that user to `/accounts/profile/?force_password_change=1`
  until a password change succeeds, which clears the marker; the new password must
  differ from the old one. An account without a password is let through. Initial User Setup waits until then.
- `/sys/admin/force-password-change-all/` is a POST-only superuser endpoint behind
  the Options Admin panel. It requires the
  [current password](security-dsrp-1.md#when-the-current-password-is-asked-for) and sets the same marker
  on every non-superuser with a password, keeping their other preferences. It writes 500 profiles per
  `bulk_update`, so its query count does not grow per user.
- `/sys/logs/` and `/sys/logs/<int:pk>/details/` require `dlux.view_activitylog` or
  superuser status. Activity snippets on user-detail pages need the same permission.
- Sidebar system routes and the dashboard and user-hub shortcuts use the same
  helper-backed checks. Sidebar items need the view permission; there is no implicit
  staff fallback (see [Sidebar Permission Inference](#sidebar-permission-inference)).

Report and backup routes are described with their features in
[Operations](operations.md) and [Backups](backups.md).

### 2FA Routes

| Route | Purpose |
| --- | --- |
| `/sys/2fa/enable/` | Start enabling a 2FA method |
| `/sys/2fa/setup/totp/` | Generate a TOTP secret and QR code |
| `/sys/2fa/verify/login/` | Verify OTP during login |
| `/sys/2fa/verify/enable/` | Verify OTP during 2FA enable flow |
| `/sys/2fa/disable/` | Disable a 2FA method |
| `/sys/2fa/backup-codes/generate/` | Generate backup codes |
| `/sys/2fa/resend/<intent>/` | Resend an OTP |

2FA security contract:

- `/sys/2fa/enable/`, `/sys/2fa/setup/totp/`, `/sys/2fa/disable/`,
  `/sys/2fa/backup-codes/generate/`, and resend endpoints are POST-only mutators
- backup codes are stored hashed in `Profile.backup_codes`
- login 2FA redirects validate `next` against allowed hosts before redirecting
- destructive profile-side 2FA actions such as disable, backup-code regeneration, and
  session revocation require the current-password guard on the backend; the first two and
  trusting the current browser [ask every time](security-dsrp-1.md#when-the-current-password-is-asked-for)
- Profile can trust the current browser after current-password confirmation; untrusted
  sessions cannot revoke trusted sessions
- when `prevent_multiple_active_sessions` is enabled, each newly authenticated session
  revokes every other active session for that user; the older browser is redirected to
  the session-ended page on its next request. Apps signed in for that user are not
  sessions and stay signed in ([Linked Devices](client-apps.md#when-a-sign-in-ends))
- when `prevent_multiple_active_sessions` is disabled, successful logins do not revoke
  another browser's database- or cache-backed session; changing the system setting
  takes effect through normalized runtime config without a restart
- email 2FA supports auto-send on login and a resend wait (`email_code_resend_cooldown_seconds`) to reduce authentication friction
- TOTP setup persists secret/enabled state through `set_profile_totp_state(...)`
  instead of the full `Profile.save()` path, so unrelated profile-save side effects do
  not block authenticator setup

### API Endpoints

#### Apps

| Route | Method | Purpose |
| --- | --- | --- |
| `/accounts/apps/authorize/` | `GET`, `POST` | The page where a person allows an app to sign in |
| `/accounts/apps/token/` | `POST` | Exchange a one-time code for a token |
| `/accounts/apps/revoke/` | `POST` | End the app's own sign-in |
| `/accounts/apps/link/` | `POST` | Exchange a scanned QR code for a code and a number. `GET` is for a phone's own camera: a page that says to scan inside the app |
| `/.well-known/oauth-authorization-server` | `GET` | At the root of the site, wherever `dlux.urls` is mounted: where the addresses above are. A project's own route there wins |
| `/sys/api/account/` | `GET` | Who is signed in, on which device, and what works for them |
| `/sys/api/device/` | `POST` | The app reports its version, the device's model and system |

What an app sends and gets is in the [App Guide](client-app-guide.md), the routes it may
call in [Linked Apps And Devices](client-apps.md#marking-a-view).

The Links window and what it saves (dynamic modal views, superusers only), and a
person's own devices:

| Route | Purpose |
| --- | --- |
| `/sys/links/` | `manage_links`: `?part=apps`, `add`, `panel` or `devices` with `&app=<pk>`; in the address bar it opens Options with the window |
| `/sys/links/apps/add/`, `/sys/links/apps/<pk>/`, `…/<pk>/delete/` | Link, change and unlink an app |
| `/sys/links/apps/<pk>/sign-out/` | Sign out every device of an app |
| `/accounts/devices/<pk>/sign-out/` | Sign out a device: one's own, or one of an account the caller may change |
| `/accounts/devices/<pk>/rename/` | Give one's own device another name |
| `/accounts/profile/link-device/` | Plain pages: [link a device by QR code](client-apps.md#linking-a-device-by-qr-code) |

#### Order of records

| Route | Method | Purpose |
| --- | --- | --- |
| `/sys/api/order/<app>/<model>/` (`dlux_save_order`) | `POST` | Save the order of the records of a model with `dlux_order_field` ([Save order](ui-integration.md#save-order)) |

#### Autofill

| Route | Method | Purpose |
| --- | --- | --- |
| `/sys/api/last-entry/<app>/<model>/` | `GET` | Return the most recent record for sticky-form cloning |
| `/sys/api/details/<app>/<model>/empty_schema/` | `GET` | Return an empty field structure for clearing autofill targets |
| `/sys/api/details/<app>/<model>/<pk>/` | `GET` | Return serialized model details for autofill |

Autofill security contract:

- detail and autofill serialization return only direct fields of the requested model
- reverse OneToOne expansion such as `user.profile.*` is intentionally excluded
- reads use the model default manager so scoped query behavior is preserved
- `auth.User` and `dlux.Profile` rows are limited to the caller's manageable users
  (the user directory's tiers) and the caller's own row (`restrict_user_rows()`);
  global data search applies the same limit
- `dlux.ActivityLog` rows are the ones the log page lists for the caller
  (`restrict_log_rows()`); global data search, record windows and the user details
  window apply the same limit, and an entry names its linked record only to a reader
  who may open that record
- every read then passes the scope filter and the project's row filters
  (`dlux.access.register_modal_queryset_filter()`), as the dynamic modal does, and
  global data search reads through the same set
- a field that needs a permission of its own (`dlux_field_permissions`) is left out of the
  answer for a caller without it

#### Preferences

| Route | Method | Purpose |
| --- | --- | --- |
| `/sys/api/preferences/update/` | `POST` | Merge updated preference values into `Profile.preferences` |
| `/sys/api/preferences/reset/` | `POST` | Clear saved preferences and related session keys |
| `/sys/api/second-label/` | `POST` | [A suggestion](second-labels.md#suggestions) for the text of a field in another language |
| `/sys/api/settings/tables/automatic-labels/` | `POST` | [Automatic texts](second-labels.md#automatic) for the records that are there: preview, fill, take away. Superusers |
| `/sys/api/settings/tables/label-records/` | `POST` | [Which language the records of a field are in](second-labels.md#a-look-at-the-records), and how many have no text in the main one. Superusers |
| `/sys/api/preferences/pins/` | `POST` | Add, remove or order the caller's own [pins](pins.md) |
| `/sys/api/preferences/app/<namespace>/` | `POST` | Set (or clear) one app-owned preference namespace |

App-owned preference namespaces are described in
[UI Integration](ui-integration.md#per-user-app-preferences).

#### Notifications

| Route | Method | Purpose |
| --- | --- | --- |
| `/sys/api/notifications/` | `GET` | Return the current user’s notification drawer items, unread count, and unread `section_counts` keyed by source model |
| `/sys/api/notifications/<pk>/read/` | `POST` | Mark one notification state as read for the current user |
| `/sys/api/notifications/<pk>/dismiss/` | `POST` | Mark one notification state dismissed for the current user |
| `/sys/api/notifications/read-all/` | `POST` | Mark all current-user notification states as read |
| `/sys/api/notifications/clear-all/` | `POST` | Dismiss read current-user notification states from the drawer |

#### Strings

| Route | Method | Purpose |
| --- | --- | --- |
| `/sys/api/strings/<lang>.<version>.js` | `GET` | The strings for `<lang>` as a script that sets `window.DLUX_STRINGS`: project texts, overrides, and the DjangoLux texts its scripts read; cached for good under its version. See [Translations](translation-guide.md#strings-in-the-browser). |

#### Weather

| Route | Method | Purpose |
| --- | --- | --- |
| `/sys/api/weather/` | `GET` | Current conditions for the configured locations |
| `/sys/api/weather/locations/` | `POST` | City search for superusers: `202` with a token and `result_url` |
| `/sys/api/weather/locations/<token>/` | `GET` | That search's answer: `202` pending, `200` locations, `502` reason |

See [Weather](weather.md).

## Configuration Keys

### Profile Preferences

Common `Profile.preferences` keys:

- `theme`
- `lang`
- `table_density`
- `table_page_size`
- `search_match` — `words` or `exact`: how the lists and the search at the top are searched ([Searching A List](search.md#words-or-exact-text))
- `sidebar_collapsed`
- `open_accordions` — ids of the open sidebar folders
- `sidebar_tree` — the person's own order ([Personal sidebar order](settings/sidebar.md#personal-sidebar-order))
- `autofill_enabled`
- `trusted_device` (internal): whether the current session is trusted for 30 days

### Sidebar

Common runtime sidebar config keys in `get_system_config()["sidebar"]`:

- `enabled`
- `audience` — `everyone` (default) or `staff`
- `home_url_name`
- `entries`
- `enable_reorder`
- `show_toolbar`
- `show_icons`
- `density`
- `allow_user_density`
- `collapse_mode`
- `toggle_icon`
- `toggle_position` — `titlebar` (default) or `sidebar`

When `enabled` is `false`, Dlux does not render the runtime sidebar, ignores
sidebar toolbar/reorder/density controls, and lets the main layout expand.
`dlux.utils.authorization.sidebar_shown_to(user, sidebar_config)` answers whether
the sidebar is drawn for one user; the context processor's `sidebar_enabled` is
that answer.

The sidebar step and the toggle are described in [Sidebar](settings/sidebar.md).

### SystemSettings Storage

`SystemSettings` keeps identity and asset fields as columns (`system_names`, `logo`,
`favicon`, `default_language`, `default_theme`, `is_configured`). Everything mutable
lives in JSON groups: `auth_config`, `email_config`, `registration_config`,
`homepage_config`, `client_ip_config`, `notification_config`, `layout_config`,
`language_config`, `theme_config`, `typography_config`, `login_config`,
`titlebar_config`, `search_config`, `sidebar_config`,
[`bottom_bar_config`](bottom-bar.md#the-setting), `ribbon_config`,
`tables_config`, `navbar_config`, `log_config`, `profile_config`, `backup_config`
and `extra_config`. Asset foreign keys stay standalone protected references and are
never embedded in JSON.

`extra_config['signin']` holds Google and Apple sign-in (edited in Access & Security):

```json
{
  "google": {"enabled": false, "client_id": "", "encrypted_client_secret": ""},
  "apple": {"enabled": false, "client_id": "", "team_id": "", "key_id": "", "encrypted_private_key": ""}
}
```

The `encrypted_*` values are never exported, and an import keeps the stored ones. The
`DLUX_GOOGLE_*` and `DLUX_APPLE_*` variables fill these values where none is stored, and are
never stored here; see
[From the server's environment](social-signin.md#from-the-servers-environment).

`homepage_config` is the home and public-page group. `dlux.utils.homepage_settings(config=None)`
returns it from the running configuration, complete and coerced:

```json
{
  "default_url": "/accounts/profile/",
  "allow_user_override": false,
  "public": {
    "enabled": false,
    "separate_url": false,
    "url": "",
    "theme": "",
    "title": "",
    "meta_description": "",
    "modal_size": "standard",
    "show_titlebar": false,
    "show_sidebar": false
  }
}
```

`public.show_sidebar` has no effect and always reads as `false`; see
[Deprecation Countdown](deprecation-countdown.md#the-sidebar-on-the-public-page).
`public.modal_size` (`compact`, `standard` or `wide`; legacy flat key
`public_root_modal_size`) sets the width of the public modal
(`dlux/public/modal.html`) on wide screens.

New code uses `homepage_config` and `search_config`, or their accepted aliases
(`homepage`/`public_homepage`, `search`/`global_search`). Until 1.26.0 the legacy
`home_url` column, `public_root_config`, `profile_config['allow_user_home_url']` and
the titlebar global-search keys stay synchronized mirrors, and `get_system_config()`
also flattens grouped values back to legacy keys such as `home_url`, `public_root`,
`allowed_themes`, `default_table_density` and `translations_override`; see
[Deprecation Countdown](deprecation-countdown.md). `translations_override` holds
overrides only: the merged translation catalog is never stored.

`dlux.system` is the source for the groups: `constants.py` (choices and constants),
`defaults.py` (`default_*_config()` factories), `normalizers.py` (coercion), and
`schema.py`/`registry.py` (groups, legacy flat keys, runtime aliases, import/export
coverage). Import constants from `dlux.system.constants`. How to add a setting is in
[Adding a System Setting](adding-system-settings.md).

### Runtime Flags

Common keys in `get_system_config()`:

- `email_2fa` — Enable email-based 2FA (set via `DLUX_CONFIG['email_2fa']` or the
  System Settings UI)
- `forgot_password_enabled` — Show the login-page **Forgot password?** link and enable
  the self-service email reset flow (`/accounts/password-reset/`). Default off;
  additionally self-gates on email readiness (`email_flow_ready()`), so the
  link and reset views stay hidden/404 until Dlux email delivery is ready. The
  reset email is queued through `queue_dlux_mail`, and every reset page renders in the
  configured login style/direction/language.
- `prevent_multiple_active_sessions` — When true, each successful login or completed
  2FA login becomes the user's only active session. Dlux evicts other session keys for
  that user regardless of trusted-device status; trusted devices keep their trust
  record but must start a new session next time.
- `login_lockout_enabled` — Cache-based failed-login lockout on the password step (default on).
- `login_lockout_threshold` — Failed attempts from the same IP or username before the
  lock arms (1–50, default 5). A browser that has signed in to the account before
  ignores both locks and counts only its own failures against the same threshold.
- `login_lockout_window_minutes` — Rolling window during which failed attempts keep
  counting (1–1440, default 15).
- `login_lockout_duration_minutes` — How long sign-in stays blocked once the lock is
  armed (1–1440, default 15). The `DLUX_LOGIN_LOCKOUT_MAX_ATTEMPTS` /
  `DLUX_LOGIN_LOCKOUT_SECONDS` Django settings act only as a fallback when system
  config cannot be resolved.
- `captcha_enabled` — DjangoLux's own captcha on sign-up, link and code resends,
  emailed codes, password reset, and sign-in after two failed passwords (default
  off). See [DSRP-1](security-dsrp-1.md#rate-limiting--session-controls).
- `email_code_lifetime_minutes` — How long an emailed sign-in or verification code
  works (1–60, default 5). The code mail states it.
- `email_code_max_attempts` — Wrong entries that end a code (1–10, default 3).
- `email_code_resend_cooldown_seconds` — Wait before another code can be sent to the
  same user, for sign-in and for setup (10–3600, default 60).
- `enforce_strong_passwords` — Enable the strict password validator on every set-password path.
- `strong_password_min_length` — Minimum length the strict validator (and the live
  checklist card) requires while enforcement is on (8–64, default 12).
- `purge_session_on_exit` — When true, the session cookie is a browser-session cookie
  (`session.set_expiry(0)`, no persistent `Max-Age`), so a new browser session
  requires authentication. Tabs share this cookie, so closing one tab cannot end the
  session while the browser session remains open. Enforced by `DluxMiddleware` on
  authenticated requests (default off).
- `inactivity_timeout_enabled` — Enable idle sign-out. When on, `DluxMiddleware`
  expires the session after inactivity (overriding the static
  `DLUX_SESSION_IDLE_TIMEOUT_SECONDS`), and authenticated pages load
  `session_timeout.js`, which shows a countdown modal ~30s before expiry with a "Stay
  signed in" dismiss (pings `/accounts/session-keepalive/`) and a "Sign out now"
  action (default off).
- `inactivity_timeout_minutes` — Minutes of inactivity before sign-out while
  `inactivity_timeout_enabled` is on (1–1440, default 10).
- `email_config` — Redacted Dlux email delivery config. Supports delivery `transport`
  (`direct` or `relay`) plus `secret_storage` (`env` or `encrypted_db`); exports never
  include SMTP secrets. `provider_preset` is `custom`, `gmail`, `outlook`, `ses` or
  `mailgun`; a stored `relay` preset reads as `custom`, and a relay-transport port of
  1025 with no provider host reads as 587 with STARTTLS, keeping its verification. `tls_verify`
  (default `true`) is the relay's certificate check for *Entered here*; see
  [Provider certificate](deployment-configuration.md#provider-certificate).
  `dlux.utils.effective_email_settings()` returns the connection a send uses
  (`source` `database`, `relay_env` or `django`; never the password, only
  `password_set`; `internal_relay` when the web service's `EMAIL_*` names the internal
  relay), `dlux.utils.email_flow_ready()` whether a page may tell someone to wait for
  an email (see [Ready to send](settings/email.md#ready-to-send)), and `dlux.utils.describe_mail_failure(exc)` names the failed hop
  and step of a send. `dlux.utils.queue_dlux_mail(subject, message, recipients,
  from_email=, alert_on_failure=, feature=)` sends DjangoLux mail off the request path: queued
  for `dlux_worker`, or sent in-process after commit when no worker runs (see
  [How mail leaves](settings/email.md#how-mail-leaves));
  `dlux.utils.send_dlux_mail` sends synchronously. While an administrator has email
  [switched off](settings/email.md#switching-email-off) (`email_config`'s
  `switched_off`, `dlux.utils.email_switched_off()`) they send nothing, answer `False`
  and `0`, and tell the administrators which `feature` had mail to send (`signin_code`,
  `password_reset`, `registration`, `account_notice`, `notifications`, else `other`).
  The `relay` option is offered only while the internal relay answers on
  `smtp-relay:1025` (`dlux.utils.internal_smtp_relay_available`; its greeting via
  `dlux.utils.internal_smtp_relay_greeting`, read by
  `dlux.smtp_session.relay_checks_certificates`; overridable via
  `DLUX_SMTP_RELAY_HOST`/`_PORT`) — the relay starts its listener unconditionally
  and resolves its upstream per message, so reachability never depends on this
  setting. A relay already stored is left selectable even while it is down, so an
  outage cannot quietly reset a deployment to direct SMTP. Building the form reuses
  an answer from the last 10 s (`DLUX_SMTP_RELAY_GREETING_MAX_AGE`, the
  `max_age=` argument of `internal_smtp_relay_greeting()`; other callers default to
  0 and always check); otherwise it checks and answers within 1.5 s
  (`DLUX_SMTP_RELAY_PROBE_TIMEOUT`), name lookup included. A check still waiting on
  the resolver reads as no relay, and later checks of the same host and port share
  it instead of starting another.
- `public_registration_enabled` — Enable disabled-by-default public signup.
- `registration_activation_mode` — `auto_login_after_verify` or `verified_pending_approval`.
- `registration_method` — `link` (password + verification link, default) or
  `email_code` (passwordless emailed code). See [Public Registration](registration.md#sign-up-methods).
- `registration_throttle_enabled` — Enable cache throttles for public signup
  (default on). While `public_registration_enabled` is off, this and
  `honeypot_enabled` keep their stored values on save: their toggles are disabled
  in the page then, so a submission without them changes nothing.
- `honeypot_enabled` — Enable the hidden `website` bot-trap on the registration
  form (`registration_config.honeypot_enabled`, default on). When on, a submission
  that fills the hidden field is silently redirected to `register_sent`. Exposed as
  `APP_CONFIG.security.honeypot_enabled`.
- `privacy_policy_url` / `terms_url` — Operator-supplied policy links
  (`registration_config`). When `privacy_policy_url` is set, a privacy line/link is
  rendered on the sign-in and sign-up pages (shared `dlux/auth/privacy_notice.html`,
  reading `APP_CONFIG.security`). DjangoLux ships no legal text.
- `terms_text` / `privacy_policy_text` — Policy text pasted as Markdown, a
  `{language: text}` map (`registration_config`). A policy with text is served at
  `/policies/terms/` or `/policies/privacy/` and its links point there instead of
  the URL; `APP_CONFIG.security.terms_link` and `privacy_policy_link` hold where
  each link points.
- `privacy_notice_text` — Optional short notice shown with the privacy link.
- `registration_require_consent` — When true, the public registration form shows a
  **required** "I agree to the Terms & Privacy Policy" checkbox (validated in
  `PublicRegistrationForm(require_consent=...)`) and enforced on every sign-up path
  by `registration_consent()`. See [Data & Privacy](data-privacy.md).
- `registration_policy_version` — Optional label (max 64 characters) stored with
  each sign-up's agreement as `PublicRegistration.consent_policy_version`.
- Public-registration defaults are model markers, not configuration keys:
  `Scope.is_public_registration_default` selects the one default landing scope
  while scopes are enabled, and `GroupProfile.is_public_registration_default`
  marks one or more live Group presets to assign after verification/approval.
  `Scope.description` is optional and nullable for inline-safe edits.
- `client_ip_config` — Centralized Client IP resolution configuration. Supports
  `mode` (`auto`, `x_forwarded_for`, `remote_addr`, `x_real_ip`, `cloudflare`,
  or `custom`), `trusted_proxy_hops` (0–8), and `custom_header` for custom mode.
  Resolution is only as good as the proxy chain feeding it: each proxy hop must
  append the client to `X-Forwarded-For` (the scaffold's Caddy trusts the
  upstreams in `DLUX_FRONT_PROXY`, every private address while it is unset; a
  front terminator needs e.g. HAProxy
  `option forwardfor`), and `trusted_proxy_hops` must equal the number of
  trusted hops that append — the scaffold default of `1` matches one front
  proxy ahead of the bundled Caddy/nginx. See
  [Getting Started → Behind a Front Proxy](getting-started.md#behind-a-front-proxy--tls-terminator).
- `homepage_config.public.theme` — Fixed theme applied to anonymous visitors on the public
  page (blank = inherit the normal theme).
  Its stylesheet is emitted even if it is not in the normally-allowed theme set.
  The control appears under Themes and Typography only while public page is enabled.
- `homepage_config.public.title` / `.meta_description` — Optional `<title>` and
  `<meta name="description">` emitted only for the anonymous public index
  (length-bounded). Templates read them as `APP_CONFIG.homepage_config.public.*`;
  the controls appear under Identity only while public page is enabled.
- `homepage_config.public.show_titlebar` — Whether visitors see the titlebar on the
  public page (default **off**). It replaces the deprecated
  `titlebar_config.hide_on_public_unauthenticated_index` and gates `base.html`'s titlebar
  via the shared `_is_public_index()` context flag. Its control is in the Homepage step.
- `default_table_density` — System default table density (`balanced`, `dense`, or `roomy`)
- `default_form_density` — System default form field spacing (`balanced`, `dense`,
  or `roomy`), independent of table density. Drives `--dlux-form-*` CSS variables
  via `body[data-dlux-form-density]`. Exposed as `APP_CONFIG.appearance.default_form_density`.
- `default_modal_size` — Default width of the shared dynamic modal (`compact` →
  `modal-lg`, `standard` → `modal-xl`, `wide` → `modal-xl dlux-modal-wide`). The
  resolved class is `APP_CONFIG.appearance.modal_size_class`.
- `table_edges` — Global Dlux table-shell corner style (`layout_config`; edited on the
  **Themes & Fonts** step, since edge shape is a
  surface decision like the palette and every builder previews in it):
  `curved` uses the shipped 1.35rem radius, `half_rounded` uses
  square top corners with 1.35rem bottom corners, and `normal` uses the standard
  Bootstrap 0.375rem radius. `base.html` emits the normalized choice as
  `body[data-dlux-table-edges]`; `tables/css/main.css` applies it through shared
  top, bottom, and shape variables to the shell, card, header cells, and footer.
- `card_edges` — Global Dlux outer-card corner style (`layout_config`; edited on the
  **Themes & Fonts** step alongside `table_edges`):
  `curved` applies the house `1.35rem` radius, `half_rounded`
  applies `0 0 1.35rem 1.35rem`, and `normal` applies the standard `0.375rem`.
  Child card sections, list-group bottoms, Ribbon surfaces, and profile panels
  consume the same shape contract. Opt an element in with
  `data-dlux-card-surface` or out with `data-dlux-card-edges-ignore`; a control
  whose proportions are the point — a progress track, say — should opt out
  rather than cohere. `base.html` emits the
  normalized choice as `body[data-dlux-card-edges]`; `base/css/card_edges.css`
  targets Bootstrap and Dlux card surfaces while excluding table cards and modal
  shells. Custom card surfaces can opt in with `data-dlux-card-surface` or opt out
  with `data-dlux-card-edges-ignore`.
- Accent edges are independent, default-off settings:
  `sidebar_config.accent_edge` is configured in Sidebar,
  `titlebar_config.accent_edge` in Titlebar, and
  `layout_config.table_accent_edges` under Layout's table controls. `base.html`
  emits one body state attribute per surface. Their rules live in each surface's
  existing stylesheet and use the active theme's `--primal` color with CSS
  logical borders, so sidebar and table edges follow RTL/LTR direction. The
  titlebar accent is declared after theme surface rules so their bottom-border
  styles cannot mask it.
- `sticky_table_headers` / `resizable_table_columns` / `zebra_striping` — Toggle
  (default on) the sticky table header row, draggable table-column resizing, and
  alternating row shading; gated in `tables.css` / `tables.js` via
  `body[data-dlux-sticky-header]`, `body[data-dlux-table-resize]`, and
  `body[data-dlux-zebra]` emitted from `base.html`. Enabled headers show subtle
  resize dividers. Dragging one divider redistributes the fixed table width across
  the other columns, keeping the table inside its parent even with sticky headers;
  proportional widths are stored per table in browser `localStorage` and can be
  reset by double-clicking a resize handle. After resizing, nowrap body-cell values
  such as dates truncate with an ellipsis rather than overlapping adjacent columns.
- `options_style` — Layout of the Options page (`/sys/options/`): `compact` (default,
  rows in panels like the System Settings forms), `tabs` (one section at a time behind
  a generated tab strip — the Admin panel is the first tab), or `cards` (rearrangeable
  card grid). The style in force is at `APP_CONFIG.appearance.options_style` and on
  `#dluxOptionsGrid` as `data-options-style`. The stored one counts once
  `SystemSettings.options_style_rev` is 1, see [The Preferences
  Page](options-page.md#which-style-a-site-has).
- `inplace_navigation` — Whether DjangoLux's pages switch without a page load (`layout_config`):
  `auto` (default), `on` or `off`. See [In-place navigation](developer-guide.md#in-place-navigation).
- `row_actions_style` — How table row actions are triggered (`layout_config`):
  `context` (default) keeps the right-click / long-press
  context menu; `column` adds a dedicated last three-dot column (`dlux_row_actions`)
  and turns the row's right-click marker (`data-dlux-context`) off so the button is
  the only trigger; `both` enables the column and the context menu. Distinct from a
  table's `dlux_actions` Meta flag, which gates whether row actions exist at all.
  The column is added by the patched `Table.__init__` and its three-dot button
  (`.dlux-row-actions-trigger`) reuses the row's `data-dlux-actions` payload via the
  shared context-menu JS. Exposed at `APP_CONFIG.appearance.row_actions_style`.
- `ribbon_layout` — How the list-page ribbon is arranged (`layout_config`): `default`
  (title and actions on one row, filters
  beneath), `stacked` (actions on their own row under the filters), or `compact`
  (one row: no title, actions as the last column of the filter row). Rendered by
  `{% dlux_ribbon %}` from `dlux/templates/dlux/ribbon/_<layout>.html`.
  The layout alone decides where the actions sit, so there is no separate
  setting for it. `compact` also overrides `ribbon_title`, enforced server-side
  by `Ribbon.shows_title` and mirrored in the Ribbon step by
  `ribbon/js/ribbon_settings.js`.
- `ribbon_style` — How the ribbon looks, independently of its arrangement
  (`layout_config`): `accent` (a coloured edge down the side of a
  bordered header), `panel` (a softly rounded, raised panel), or `flat` (no
  panel, just a dividing rule). Emitted as `dlux-ribbon-skin-<style>` on the
  root, which also carries `data-dlux-card-surface` so `card_edges` applies, and
  `glass-profile` on the panel skin so the themes own its surface. A new style is
  a CSS block plus a choice and an `option_meta` entry.
- `ribbon_title` — Whether the page title renders inside the ribbon (`layout_config`,
  default `True`). Off means the ribbon carries filters and actions only
  and the page supplies its own heading.
- `ribbon_advanced_trigger` — How the advanced filters are reached (`layout_config`):
  `button` (default, a toggle whose open state is remembered per list in
  `localStorage`), `always` (the panel is always open and no toggle renders), or
  `off` (the advanced fields are not rendered at all). A server-rendered open panel
  wins over a stored "collapsed" so a filter that is in effect is never hidden.
- `ribbon_sticky` — Whether the ribbon's row of tools stays under the titlebar while the page
  scrolls (`layout_config`, default `True`); on the page as `body[data-dlux-sticky-ribbon]`. See
  [Ribbon](ribbon.md#while-the-page-scrolls).
- `footer_text` — Optional copyright/description line for the global page footer
  (`layout_config.footer_text`, max 300 chars, blank by default). Edited from
  *System Settings → Identity → Footer* and exposed to templates as
  `APP_CONFIG.appearance.footer_text`; the `dlux/system/footer.html` partial
  renders it, falling back to `DLUX_STRINGS.footer_text` then `© <year> <system name>`.

### Activity Logging (`log_config`)

`ActivityLog` is the single store for all logs (`UserActivityLog` remains an importable
alias). Every row carries a `category`:

- `user` — project work and dev-invoked logs (auto-discovered project/auxiliary models).
- `system` — dlux-internal events (`app_label == 'dlux'`, backups, etc.).
- `audit` — security events (login success/failure, logout, lockout, refused captcha, 2FA
  enable/disable/failure, password change, session & trusted-device revoke, permission
  denied). Audit rows are **append-only** (cannot be edited/deleted in-app) and are never
  auto-pruned by default.

`log_config` (setup step 18, Logging) governs logging:

- `enabled` — master switch (does not gate audit).
- `user` / `system` — each has `enabled`, `default_actions` (`create`/`update`/`delete`),
  `retention_days` (0 = keep forever), and a sparse `models` override map keyed by
  `"app_label.model"` supporting per-action sub-toggles.
- The system list carries a synthetic **User accounts** entry (`dlux.useridentity`)
  controlling the unified User+Profile identity log — user accounts are a core dlux
  component, so identity rows are stored under the `system` category.
- `audit` — `enabled` (always on), per-event `events` flags, `immutable`, and its own
  `retention_days`.

Only models that produce meaningful logs appear in the grid — Django framework internals
(`auth`/`sessions`/`contenttypes`/`admin`), health-check/`testmodel` models, and dlux
operational/identity/self/dummy models (devices, presence, notifications, backups, Profile,
ActivityLog, the fieldless Section placeholder) are hard-excluded.

**Custom actions:** actions beyond `create`/`update`/`delete` (e.g. `DOWNLOAD`, `EXPORT`,
`APPROVE`) are **logged by default** with no configuration. To surface a toggle for one in
the settings grid, declare it on the model:

```python
class Contract(ScopedModel):
    dlux_log_actions = ["download", "export"]   # adds per-action toggles in the Logging step
```

A dev can then disable a specific action via its per-model `actions` override
(`{"download": false}`) without affecting CRUD. Security-sensitive account actions (password
reset, 2FA, lockouts) are logged under `audit`, not the per-model grid.

A correctness floor (`LOG_FORCED_EXCLUDED_MODEL_KEYS`) — Session and other
non-integer-PK/bookkeeping tables — is never logged regardless of config.

Custom dev logging (zero boilerplate):

```python
from dlux import log_activity
log_activity("APPROVE", obj)                       # instance form
log_activity("EXPORT", pk, model="documents.contract")  # pk + model form
```

It resolves model/scope/actor/IP from the current request, defaults to the `user` category,
and honours `log_config` gating.

Lists, reports and the Logging step name an action by the string `action_<name>` and a model by
`model_<name>`, both in lower case (`action_approve`, `model_contract`), in the reader's language.
Add the ones your project introduces to its `translations.py`; a name without a string shows as
written, and a model in the Logging step by its verbose name. DjangoLux translates every action
and model name it writes itself.

The worker enforces retention once a day (`dlux-prune-activity-log`): it deletes
`user`/`system` rows past their `retention_days` for good, skips `audit` unless its own
`retention_days > 0`, and writes a `LOG_PRUNED` audit entry with the number of rows. The
`dlux_prune_activity_log` management command does the same at once; its `--dry-run` only
counts. The `/sys/logs/` view shows user/system/audit
tabs (`?category=`); the audit tab is restricted to superusers/global staff.

### Profile Page and Onboarding (`profile_config`)

`profile_config` (setup step 15, Profile) governs the user profile page and the
first-login experience — it is **not** personalization defaults (those stay in
theme/typography/layout/language configs) and **not** per-user prefs (those live in
`Profile.preferences`):

- `show_completion_widget`, `show_session_device_cards` — gate the matching parts of
  [the Account page](account-page.md); `show_session_device_cards` hides the list
  of browsers, and [linked devices](client-apps.md#linked-devices) are always shown.
- `show_activity_feed` — the two lists of activity on [the Overview](overview-page.md), with at most
  the latest five project activity entries and latest five system interaction entries. Their System Settings
  controls share an auto-fitting row and wrap as the available width narrows.
- `security_nudges` — `off` / `subtle` / `persistent` (what [the Overview](overview-page.md) says is missing for
  the safety of the account; `off` hides it).
- `homepage_config.allow_user_override` — let users pick their own landing page
  (stored as `Profile.preferences['user_home_url']`; honoured at login after an
  explicit `?next` and before `homepage_config.default_url` via
  `resolve_user_home_url()`).
  `profile_config['allow_user_home_url']` is a compatibility mirror.
  The same switch lets administrators assign landing pages (no schema change):
  **Edit User** writes `Profile.preferences['admin_home_url']`, which
  `/sys/api/preferences/update/` refuses to write and `/sys/api/preferences/reset/`
  keeps; the group preset form writes `extra_config['group_home_urls']`
  (`{group name: url}`, kept across renames and pruned on delete, via
  `get_group_home_urls()` / `set_group_home_url(name, url, previous_name=None)`).
  Both fields are hidden while the switch is off. Resolution order is the user's own
  pick, then `admin_home_url`, then the first active group preset by name with an
  entry, then `default_url`; `resolve_assigned_home_url(user, config=None)` returns
  the admin part alone and skips any page the user cannot open
  (`build_user_home_url_options`). `user_home_override_enabled(config=None)` reads
  the switch. Options and the first-login modal label the "default" choice with the
  assigned page.
- `onboarding_enabled` + `onboarding_options` (`theme`/`language`/`fonts`) —
  whether the first-login modal runs and which preferences it offers. These three choices
  render as an evenly distributed, wrapping horizontal rail in System Settings.
  `homepage_config.allow_user_override` independently controls whether the same modal and the
  Options page expose the permission-filtered landing-page selector.

System and anonymous landing behavior share `homepage_config`: `default_url`
is the authenticated/system destination and `public.url` is the optional separate
anonymous destination. Per-user `user_home_url` remains in `Profile.preferences`.
The `home_url`, `public_root_config` and flat public-page keys are synchronized
compatibility mirrors until 1.26.0; see [Deprecation Countdown](deprecation-countdown.md).

**Initial User Setup** is the per-user first-login counterpart to the system setup wizard: a
lightweight dlux dynamic modal (`/accounts/welcome/`, `initial_user_setup`) that auto-opens
once per user when `onboarding_enabled` and the user's `Profile.is_configured` is false. It
writes the chosen theme/language/fonts (+ optional home override) into `Profile.preferences`
and sets `Profile.is_configured`; "Skip for now", or closing the modal without saving (X,
Escape, the backdrop), just sets the flag. The auto-open trigger is
gated by the `DLUX_SHOW_INITIAL_USER_SETUP` context flag, and is suppressed while
`Profile.preferences["force_password_change"]` is active so a first-login password change
always happens before optional onboarding preferences.

### Backups (`backup_config`)

`backup_config` (setup step 19, Backups) holds the schedule, retention, retry and
incremental-chain policy. Its keys and the backup lifecycle are in
[Backups](backups.md).

### Theme and Options Hooks

Theme runtime:

- official theme ordering comes from `dlux/themes.py`
- the options page uses `.theme-preview` selectors
- the sidebar toolbar picker uses `.theme-option-circle` selectors
- runtime theme changes dispatch the `dlux:theme-changed` event so secondary UI such
  as the sidebar indicator can sync without a refresh
- a page links only the active theme's stylesheet (`DLUX_ACTIVE_THEME`,
  `link[data-dlux-theme-css]`), after `themes/css/components.css`
  (`link[data-dlux-theme-components]`) for the seven themes that share it; the other allowed themes' links sit in the inert
  `<template id="dlux-theme-stylesheets">`
- `window.setTheme(slug)` loads the target theme's stylesheet beside the active one
  and switches once it has loaded; only the latest of several quick switches applies
- `window.dluxLoadThemeStylesheet(slug[, url])` loads a theme's stylesheet without
  switching and returns a promise of `true` once it has loaded (`false` when no URL is
  known or the request failed)

Options page:

- in the `cards` style, Options cards are put in order through per-card handles, with the
  mouse, a finger or the arrow keys, and the order is persisted in browser `localStorage`
- the wide System Info card intentionally keeps a double-column span inside the grid
- Autofill and Reset Defaults are standalone cards in the shared Options card system,
  not nested sub-cards
- `tabs` style keeps Theme and Language as separate cards/tabs even when the
  card/compact layouts would merge a small number of choices into one combined card
- the authenticated Navbar groups Dlux-owned routes under an unclickable `System`
  crumb by default; unplaced Dlux system routes may also follow
  `SYSTEM_ROUTE_META[*].breadcrumb_parent` to mirror Dlux page links, so Backup &
  Restore falls under Preferences unless the hierarchy builder explicitly
  places it elsewhere; configurable Dlux system routes remain available in that
  builder for overrides

## Tables

### DjangoLux-Owned Table Surface

Dlux owns the default table chrome for standard `django_tables2` tables.

- stock `django_tables2` templates such as `django_tables2/bootstrap5.html` are
  remapped at runtime to `dlux/tables/table.html`
- tables with no explicit template are also auto-captured
- explicit non-stock custom templates are left alone by default
- the system default density comes from `SystemSettings.default_table_density`
- the per-user override lives in `Profile.preferences["table_density"]`
- the per-user page-size preference lives in `Profile.preferences["table_page_size"]`
- built-in pagination and page-size controls are rendered by `dlux/tables/table.html`
- the paginator enforces `dlux_per_page_options` and fixed `dlux_per_page` values even
  when the URL supplies another size; invalid sizes fall back to the saved/default
  value, including prefixed and custom `Meta.per_page_field` query parameters
- the recommended handwritten-table base class is `dlux.tables.DluxTable`
- DjangoLux's list-screen arrangement is `dlux/list_page.html` (Ribbon over table,
  no card); blocks `list_before_table`, `list_body`, `list_after_table`,
  `list_modals`, `list_page_attrs`

Supported table Meta overrides:

- `dlux_table = False` to opt out of the DjangoLux renderer
- `dlux_density = "dense" | "balanced" | "roomy"` to force density for one table
- `dlux_per_page = 20` to force a fixed default page size for one table
- `dlux_per_page_options = (10, 20, 50, 100)` to override the built-in page-size choices
- `dlux_actions = False` to disable default Dlux row actions
- `order_by = ("-date", "number")` for the [default order](table-sorting.md), columns or
  fields that are not shown
- `dlux_default_order = False` to keep that order out of the administrator's setting
- `dlux_downloads = ("excel_page", "excel_filtered", "files_page")`,
  `dlux_download_columns = ("number", "date")` and `dlux_download_files = ("pdf_file",)` for what the
  [Download button](list-downloads.md#starting-values-in-the-table) starts with
- `dlux_refresh_in_place = False` to load the page after a modal save instead of
  redrawing the table ([Showing a save on the page](ui-integration.md#showing-a-save-on-the-page))
- `dlux_show_footer = False` to drop the footer toolbar (page-size, density switcher,
  record summary, pagination); such a table renders unpaginated, since nothing would
  be left to reach page two

Supported table extension hook:

- `get_dlux_row_actions(self, record, base_actions)` to extend or replace the default
  action list before permission filtering

Column layouts are described in [Table Columns](table-columns.md).

### Context Menu Events

| Event | Purpose |
| --- | --- |
| `dlux:record:view` | View a record from a context-enabled element |
| `dlux:record:edit` | Open or route into an edit flow |
| `dlux:record:delete` | Asks once, naming `data.name`, then deletes at `data.delete_url`; without one at `/<app>/<id>/delete/`. See [Deleting from a row](ui-integration.md#deleting-from-a-row) |

Common action keys (types and behaviour: [Row actions](ui-integration.md#row-actions)):

- `label`
- `icon`
- `url`
- `type`
- `event`
- `data`
- `confirm`
- `target`
- `dblclick`
- `textClass`
- `permission`
- `permissions`

### Common Activity Log Actions

The system records several action families out of the box, including:

- `CREATE`
- `UPDATE`
- `DELETE`
- `LOGIN`
- `LOGOUT`
- `DOWNLOAD`
- `EXPORT`
- `RESTORE`
- `RESET`
- `APPROVE` and `REJECT`

## Helpers

### View and Security Helpers

| Helper | Purpose |
| --- | --- |
| `require_current_password(request, redirect_name='user_profile', allow_confirmed=False, allow_recent=False)` | Reusable backend guard for destructive profile/security actions. Returns a failure response or `None`. `redirect_name`, a URL name or an address, is where a refused plain form post goes and where confirming another way leads back to. `allow_recent=True` lets a script's request through without a password when it was typed in this session in the last ten minutes; see [When the current password is asked for](security-dsrp-1.md#when-the-current-password-is-asked-for). `allow_confirmed=True` lets an account without a password through for ten minutes after it has confirmed itself on `/accounts/confirm/`; use it for a person's own settings only, never for administration. |
| `check_own_password(request, raw_password, user=None)` | `user.check_password()` for the signed-in user that keeps the session: when a correct password is re-hashed because the hasher raised its work factor (a Django upgrade), the session auth hash is refreshed instead of signing the user out. `require_current_password` uses it. It counts and remembers nothing. |
| `own_password_refusal(request, raw_password, user=None, allow_recent=False, rehash=True)` | For a form that checks the current password itself: why it is refused, as a text key, or `''`. Counts and logs wrong ones, and starts the ten minutes after a right one. `own_password_message(refusal)` is its translated text. |
| `set_profile_totp_state(profile, raw_secret=..., enabled=...)` | Persist encrypted TOTP secret and/or enabled state directly without routing through the full `Profile.save()` path. |
| `client_api(view=None, needs=…, reads=False)` | Decorator from `dlux.client_api`: opens the view to linked apps and is its permission check, for apps and browsers. `needs` names one or several abilities, or `client_api.SIGNED_IN`; `reads=True` lets a search use `POST`. Goes on top. See [Linked Apps And Devices](client-apps.md#marking-a-view). |
| `client_api.may(request, name)` | Inside a view: may this request use the ability `name`, too? For a browser and an app. |
| `Ability(name, permissions=[…], writes=False)` | From `dlux.client_api`: one thing an administrator can let an app do, listed in a Django app's `app_abilities.py`. See [Abilities](client-apps.md#abilities). |
| `LinkedDevice.objects.signed_in()` | From `dlux.models`: the devices whose sign-in works now. Ask it before anything is sent to a device. |
| `public_form_limit(bucket, per_address=5, total=300, window=3600, on_limited=None)` | Decorator from `dlux.utils.ratelimit`: limits a public form view's POSTs per client address and in total, answering 429 with `Retry-After` and the translated message, or with `on_limited(request, result, *args, **kwargs)`. See [DSRP-1](security-dsrp-1.md#rate-limiting--session-controls). |
| `within_limit(name, times, window=60)` | From `dlux.utils.ratelimit`: counts one use of `name`, such as an action of one signed-in person, and says whether it is among the first `times` of the window. |
| `count_public_form_post(request, bucket, per_address=5, total=300, window=3600)` | Counts one POST against the same limits and returns `PublicFormLimitResult(allowed, limit, retry_after)`, for views that decide their own refusal. `rate_limited_response(request, result)` builds the default 429. |

Typical current-password guard usage:

```python
from dlux.guards import require_current_password


def my_sensitive_view(request):
    if failure_response := require_current_password(request):
        return failure_response
    # continue mutation
```

From a page, `window.dluxConfirmPassword({ title, description, confirmLabel, danger,
requirePassword: true, onConfirm(password, { showError }) })` opens the shared window and
posts what `onConfirm` sends. With `allowRecent: true` it leaves the field out while the
password was typed lately and hands `onConfirm` an empty string; give it only for a view
that passes `allow_recent=True`.

For a request that needs the password only sometimes, `dluxConfirmPassword.whenAsked(send)`
calls `send('')` first. When the answer carries `confirm_password: { title, description }`
the window opens and `send(password)` runs again. It resolves with the parsed answer, or
with `null` when the window was closed.

Typical TOTP state persistence usage:

```python
from dlux.utils import set_profile_totp_state


set_profile_totp_state(request.user.profile, raw_secret="BASE32SECRET", enabled=True)
```

Typical public form limit usage, re-rendering the form with a notice:

```python
from dlux.utils.ratelimit import public_form_limit


def complaint_limited(request, result):
    return render(request, "public/complaint.html", {"form": ComplaintForm(), "rate_limited": True}, status=429)


@public_form_limit("complaint", per_address=3, total=150, on_limited=complaint_limited)
def complaint(request):
    ...
```

### Form and UI Helpers

| Helper | Purpose |
| --- | --- |
| `build_file_field('field_name', css_class='...')` | Render the Dlux custom file widget explicitly instead of relying on template shadowing. Field validation errors render visibly below the file card; set `field.widget.attrs['data-max-file-bytes']` for immediate client size validation while retaining server-side validation. |
| `{% block lean_page %}` in `dlux/public_base.html` | Any text in it leaves Bootstrap and its icons out of the page. See [Template Customization](template-customization.md#a-public-page-without-bootstrap). |
| `{% block nav %}` in `dlux/public_base.html` | Links and buttons for the public header, in a row while they fit and behind a menu button when they do not. Script: `dlux/public/js/public_nav.js`, loaded only when the block has content. See [Template Customization](template-customization.md#header-links). |
| `{% include "dlux/public/modal.html" %}` | The public modal for pages on `dlux/public_base.html`, included once in the `scripts` block of the list page and of the item page. Links marked `data-dlux-public-modal` open their page's `data-dlux-public-modal-body` fragment in a dialog (title from `data-dlux-public-modal-title` or the fragment's `<h1>`); width from `homepage_config.public.modal_size`. Script: `dlux/public/js/public_modal.js`. See [Template Customization](template-customization.md#public-modal). |
| `apply_picture_field(form, 'field_name', max_edge=1600, original='')` | Make a file field store pictures upright, small and without hidden data, and show them on the file card. `PictureField` is the same for a form without a model. See [UI Integration](ui-integration.md#picture-fields). |
| `build_settings_toggle_field(form, 'field_name', css_class='...')` | Render the shared setup/System Settings toggle-card control for boolean fields. |
| `settings_section(title, *items)` | A titled panel for a project settings form's layout, to split a long tile into several panels. See [UI Integration](ui-integration.md#how-a-settings-tile-looks). |
| `data-dlux-sortable`, `DluxSortable.create(list, options)` | A list that is put in order by mouse, finger or keyboard, or exchanges entries with others. See [UI Integration](ui-integration.md#sortable-lists). |
| `DluxPhoneOverlays.register(options)` | Tells what lies over the page on a phone, so that one is open at a time and Back closes it. See [Phone Overlays](phone-overlays.md). |
| `data-dlux-sortable-save="<address>"` | A sortable list whose new order waits for "Save order". See [Save order](ui-integration.md#save-order). |
| `dlux_order_field = 'position'` (model attribute) | The whole-number field that holds the order of the records, for `dlux_save_order`; `'-position'` when the highest number comes first. |
| `dlux_order_within = 'product'` (model attribute) | The link to the parent whose records have an order of their own ([Save order](ui-integration.md#the-address-for-a-model)). |
| `DluxTreeBuilder.create(element, place)` | Entries in levels beside a list of what can be added, in the `settings` bundle. See [Tree Builder](tree-builder.md). |
| `DluxLookupField(queryset=..., create={...})` | Turn a ForeignKey into a search-and-add box: type a name, reuse an exact match, get warned about a near miss, add what is genuinely new. See [UI Integration](ui-integration.md#search-and-add-fields). |

### Frequently Used Helpers

| Helper | Purpose |
| --- | --- |
| `get_system_config()` | Return the merged runtime configuration |
| `get_scope_settings()`, `is_scope_enabled()` | The `ScopeSettings` row (None while its table is missing) and whether scoping is on, read once per request; saving the row drops the request's copy. Code that changes the row loads it with `ScopeSettings.load()` |
| `get_theme_names()` | Return the active official theme-name list from the shared theme registry |
| `get_theme_choices()` | Return the active theme tuples used by settings/forms choice fields |
| `get_theme_options()` | Return the active theme metadata used by previews, labels, CSS inclusion, and runtime pickers |
| `dlux_settings()` | Apply the default DjangoLux settings requirements from a project `settings.py` via `dlux_settings(globals())`, including app stack, locale and activity middleware, context processor, Crispy defaults, `MESSAGE_TAGS`, and core language/format defaults |
| `get_secret()` | Read a Docker secret file first, then fall back to an environment variable |
| `scanlink_enabled()`, `scanlink_sites()` | Whether ScanLink is on, and the other websites the administrator lets use it (`extra_config['scanlink']`); see [ScanLink](scanlink.md#allowed-websites) |
| `get_model_classes()` | Resolve model, form, table, and filter classes via conventions or overrides |
| `get_user_linked_models()` | Find all models with a OneToOneField to the User model |
| `resolve_model_by_name()` | Find a model class dynamically by name |
| `filter_context_actions()` | Hide context-menu actions the current user should not see |
| `is_global_staff(user)` | Returns `True` if user is non-scoped staff with `manage_scopes` permission (can manage ALL users and scopes) |
| `is_central_staff(user)` | Returns `True` if user is non-scoped staff WITHOUT `manage_scopes` permission (can only manage scopeless users) |
| `can_manage_target_user(actor, target)` | Returns `True` if actor can manage target user, respecting superuser self-only rules, scope boundaries, and Central Staff restrictions |
| `can_modify_target_user(actor, target)` | `can_manage_target_user` plus `not target_outranks_actor`: the gate for editing, resetting, deactivating or deleting another user |
| `restrict_user_rows(actor, model, queryset)` | Limits a generic read of `auth.User` / `dlux.Profile` rows to the actor's manageable users plus itself; other models pass through |
| `restrict_log_rows(actor, model, queryset)` | Limits a read of `dlux.ActivityLog` rows to what the log page lists for the actor: superusers' own actions for superusers only, the audit category as `can_view_audit_log()` says; other models pass through |
| `can_view_audit_log(user)` | `True` for superusers and Global Staff: who sees the audit category of the activity log |
| `visible_rows(user, model, queryset=None)` (`dlux.utils.users`) | The rows of a model that a generic read may show: `restrict_user_rows()`, `restrict_log_rows()`, scope, then the project's row filters. The model's `view` permission is the caller's to check |
| `target_outranks_actor(actor, target)` | `True` when the target holds a permission (direct or through groups, active or not) that the actor lacks, or is a superuser the actor is not |
| `get_visible_group_presets(user)` | Preset Groups (auth.Group + GroupProfile) a user may see/assign: global + own-scope for scoped staff, all for superuser/Global Staff |
| `presets_beyond_actor(actor, presets, target=None)` | Those of `presets` that the actor may not hand to `target`: one that makes somebody staff over others beyond the actor's own rights, and, on the actor's own account, any with a permission the actor lacks. Superusers hand out every preset |
| `can_manage_group_preset(actor, group)` | `True` if actor may CRUD/manage-membership on a preset (global presets are superuser/Global-Staff only; scoped staff manage own-scope presets) |
| `set_user_group_presets(user, groups, actor, manageable_groups=None)` | Reconcile a user's preset membership within the manageable set — syncs native `user.groups` and the `GroupMembership` audit rows |
| `set_group_members(group, users, actor, manageable_users=None)` | Group-centric inverse of the above: set one preset's members, syncing `group.user_set` and audit rows |
| `get_manageable_users_queryset(actor)` | Users an actor may add to/remove from presets, honouring the same tiers as the user directory |
| `apply_public_registration_defaults(user)` | Apply the marked public-registration default scope and matching global/scope Group presets to an activated public-registration user |
| `dlux.auth.registration.registration_consent(agreed, config=None)` | Enforce `registration_require_consent` (raises `RegistrationConsentRequired`) and return the `consent` record for `PublicRegistration.create_for_user()`. See [Public Registration](registration.md#consent-on-every-sign-up-path) |
| `dlux.auth.registration.activate_public_registration(registration, request=None)` | Activate a public user once and send `dlux.signals.public_user_activated(user, method, registration, request)`; `False` when already active. See [Public Registration](registration.md#activation-signal) |
| `collect_related_objects(instance, ignore_relations=None)` | Inspect reverse and related objects for reporting or delete warnings; `ignore_relations` names internal accessors to skip |
| `has_related_records()` | Fast relation check before destructive actions |
| `setup_filter_helper()` | Normalize filter UI and clear-button behavior |
| `dlux.utils.markup`: `FinishedHTML`, `PlainHidden`, `PlainSubmit` | Crispy layout pieces that draw their text as it is. See [UI Integration](ui-integration.md#text-in-a-form-layout) |
| `arabic_search_q(term, fields, model=None)` | Variant-aware Arabic `icontains`: one OR'd `Q` over `fields` matching every common spelling of `term` (alef/hamza forms, ي/ى/ئ, ة/ه, ق/غ, و/ؤ, Farsi ی/ک, Arabic-Indic digits, ignoring diacritics/tatweel/hamza) via `__iregex` — stored values need no migration. `model=` adds the [OCR text](ocr.md) of the record's files and leaves out fields that the model keeps from the signed-in user |
| `search_by_words(rows, text, ask, request=None)` | The records with every word of `text`, for a view that reads its search text itself; `ask(rows, text)` is the view's own condition. See [Searching A List](search.md#a-view-that-reads-its-search-text-itself) |
| `arabic_search_pattern(term)` | The underlying regex builder (confusable letters become character classes); reusable for custom lookups |
| `normalize_arabic(value)` | Fold a string to one canonical Arabic spelling (for Python-side comparison, dedup keys, or a stored shadow column); `ARABIC_EQUIVALENCE_GROUPS` is the overridable default fold table (`groups=` kwarg on all three) |
| `set_field_attrs()` | Apply DjangoLux-friendly widget classes and affordances to a form, including the shared datepicker hook (`.dlux-datepicker`; `.flatpickr` is still accepted). `inline_labels=True` puts each label into its control, as the placeholder or first option |
| `translate_choices()` | Translate choice lists using the system translation engine |
| `log_user_action()` | Create consistent audit log entries |
| `fetch_file()` | Download one file, many files, or ZIP bundles from model instances, or from a [table](table-sorting.md#downloads) (its page, or `scope="all"`), sent while they are read. The names follow [the rule of the model](list-downloads.md#file-names). A picture's [kept original](ui-integration.md#keeping-the-original) only by its field name |
| `fetch_excel()` | Export queryset data, or a [table](table-sorting.md#downloads) (all its records, or `scope="page"`), to Excel with hidden system/file columns. `columns=` and `headers=` [name the columns](list-downloads.md#in-code) |
| `dlux.utils.file_names`: `file_name(record, field, user=None)`, `FileNames(user)`, `shown_name(field_file, user=None)` | [What the file of a record is called](list-downloads.md#file-names): one name, those of a ZIP with no two alike, or the name on the pages of the record |
| `shown_rows(table, scope="page")` | The records of a table [in the order on screen](table-sorting.md#downloads): those of the page as a list, or with `"all"` every record that the filters left, without those that miss a word of a search |
| `dlux.utils.spreadsheets.append_text_safe_row()` | Append an openpyxl row whose strings stay text cells, never formulas |

### Row Filters

| API | Purpose |
| --- | --- |
| `dlux.access.register_modal_queryset_filter(fn)` | `fn(queryset, user)` returns the rows `user` may read, or `None` to leave them. Applies to the dynamic modal, stored-file routes, autofill details, last entry and data search. Duplicates ignored; a filter that raises shows no row. |
| `dlux.access.unregister_modal_queryset_filter(fn)` | Remove a filter (tests). |
| `dlux.access.apply_modal_queryset_filters(queryset, user)` | Run every registered filter, for a project view that reads rows itself. |
| `dlux_field_permissions = {'field': 'app.codename'}` (model attribute) | Fields that need a permission of their own; every general reader leaves them out for a user without it. See [Developer Guide](developer-guide.md#fields-that-need-a-permission). |
| `dlux.utils.hidden_fields(user, model)` | The names of the fields of `model` that `user` may not see, for a project's own view. |
| `dlux.utils.hides_path(user, model, path)` | Whether a table accessor or a lookup from `model`, such as `product__cost`, passes a field that `user` may not see. |
| `inplace_page(view, template=None)` | Decorator from `dlux.inplace`: the page may switch without a load. See [A project's own pages in place](developer-guide.md#a-projects-own-pages-in-place). |
| `DluxDom.scroller()` | In the browser: the element that scrolls the page, `#mainContent` or the document on a phone. |
| `DluxDom.zoom()` | In the browser: how much larger the page is drawn than its styles say, 1.5 with Large Display. See [Developer Guide](developer-guide.md#authenticated-page-scroll-boundaries). |
| `dlux.utils.visible_log_details(user, model_key, details)` | The `details` of a log entry without the values `user` may not see. |
| `dlux_log_values = False` (model attribute) | The activity log keeps the event and the changed field names, never the values or the record's text. |
| `dlux_second_labels = {'name': 'suggest', 'code': False}` (model attribute) | A start or a ban for [texts in the site's other languages](second-labels.md#in-the-projects-code). |
| `dlux_second_records = {'motto': 'details'}` (ModelForm attribute) | An input whose text belongs to [another record beside the form's own](second-labels.md#in-forms). |
| `DLUX_LABELS`, `DLUX_LABEL_LISTS` (in an app's `translations.py`) | [Word lists](second-labels.md#word-lists) that suggestions come from. |
| `dlux.second_labels`: `say()`, `text_of()`, `person_name()`, `read_ahead()`, `read()`, `stored()`, `search_q()`, `fields_on()`, `why_not()`, `hand_over()`, `write()` | [Reading and writing those texts](second-labels.md#in-code), for a project's own view. |
| `dlux_logged = False` (model attribute) | Rows of this table are not logged, the Logging step does not offer it, and data search leaves it out unless `DLUX_SEARCH_DATA_MODELS` names it. For bookkeeping only. |

See [Developer Guide](developer-guide.md#rows-that-belong-to-one-user).

### Permission Visibility

| API | Purpose |
| --- | --- |
| `dlux.access.register_permission_visibility_filter(fn)` | `fn()` returns a `Q` over `Permission` to hide from the group/user permission editors, or `None`. Evaluated per form; duplicates ignored. |
| `dlux.access.unregister_permission_visibility_filter(fn)` | Remove a filter (tests). |
| `dlux.access.hidden_permission_ids()` | Permission ids hidden right now. |
| `dlux.forms.keep_hidden_permissions(form, current, submitted)` | `submitted` plus the `current` permissions the form hid; the group and user forms save through it. |

See [Developer Guide](developer-guide.md#hiding-permissions-of-a-disabled-feature).

### Task API (`dlux.taskrunner`)

| API | Purpose |
| --- | --- |
| `@task(name=, priority=, queue_name=, takes_context=, max_retries=, requeue_lost=, sensitive=, on_lost=)` | Declare a task in an app's `tasks.py`; returns a `DluxTask`. |
| `DluxTask.enqueue(*args, **kwargs)` / `.delay(...)` | Queue a run; returns its id. |
| `DluxTask.using(priority=, queue_name=, run_after=, countdown=)` | A copy with other options, e.g. `.using(countdown=60).enqueue(...)`. |
| `DluxTask.call(*args, **kwargs)` | Run it in this process, now. |
| `enqueue(name, args=, kwargs=, priority=, run_after=, countdown=, queue_name=, sensitive=)` | Queue a task by name without importing its module. |
| `Retry(delay, counts=True)` | Raise in a task to run it again after `delay` seconds, up to `max_retries`; `counts=False` waits without using that budget. |
| `TaskContext` | First argument of a `takes_context` task: `attempt`, `retries`, `priority`, `run_id`. |
| `crontab(minute=, hour=, day_of_week=, day_of_month=, month_of_year=)` | Cron schedule for `DLUX_TASK_SCHEDULE`, Celery's arguments, in `TIME_ZONE`. |
| `worker_alive()` | Whether a `dlux_worker` heartbeat is fresh (one query). |
| `worker_started` / `worker_stopping` | Signals sent with `worker=` when a worker is ready to claim and when it stops claiming. |
| `registered_tasks()` | The tasks this process has imported, by name. |
| `dlux.taskrunner.backend.DatabaseBackend` | `django.tasks` backend over the same queue (Django 6.0+; the default `TASKS` backend unless the project sets `TASKS`). |

See [Task Runner](task-runner.md).

## Template Tags and Filters

### `dlux_tags`

| Name | Type | Purpose |
| --- | --- | --- |
| `dlux_timesince` | simple tag | Translated relative timestamp output |
| `dlux_static` | simple tag | `{% static %}` with `?v=<DjangoLux version>-<project version>` (`dlux.static_storage`), for a project that keeps its own static storage; with `VersionedStaticFilesStorage` (the `dlux_settings()` default) plain `{% static %}` carries the same `v`. See [Settings integration](project-configuration.md#settings-integration). |
| `dlux_bottom_bar` | simple tag | The entries of the bar at the bottom of a phone's screen for who is signed in, or `None`: `{% dlux_bottom_bar as bar %}`. See [The Bottom Bar](bottom-bar.md#the-entries-of-one-person). |
| `dlux_menu_badge` | simple tag | The number or dot a project registered for a menu entry: `{% dlux_menu_badge entry 'sidebar' %}`. See [A number or a dot on an entry](bottom-bar.md#a-number-or-a-dot-on-an-entry) for `register_menu_badge()` and `DluxMenu.setBadge()`. |
| `dlux_public_shell` | simple tag | What `dlux/public_base.html` takes from the public page settings: `{% dlux_public_shell as shell %}` gives `public`, `title`, `theme`, `font` and `home_url`, never from visitor preferences. See [Template Customization](template-customization.md#public-page-and-layout-behavior). |
| `dlux_join_styles` | block tag | Around a run of DjangoLux stylesheet links: one link to all of them outside `DEBUG`. See [UI Integration](ui-integration.md#joined-stylesheets). |
| `dlux_page_tools` | block tag | Prints its content and notes in `dlux_page_tools` which on-demand page tools it uses (date fields, uploads, lookups, second texts, row menus), so `dlux/base.html` links only those. See [UI Integration](ui-integration.md#on-demand-assets). |
| `dlux_asset_bundles` | simple tag | The on-demand asset bundles (`dlux.lazy_assets.ASSET_BUNDLES`) with versioned URLs; `dlux/base.html` publishes them as `#dlux-asset-bundles` for `dlux/base/js/lazy.js`. See [UI Integration](ui-integration.md#on-demand-assets). |
| `include_if_exists` | simple tag | Render a template only if it exists |
| `include_once` | simple tag | Render a template at most once per request (dedupes shared asset partials) |
| `dlux_option_unit` | simple tag | Draw one setting or action of the Options page: `{% dlux_option_unit unit %}`, `look='chip'` for the chip of an action, `look='row'` in a row of Compact. See [Units of the Options page](developer-guide.md#units-of-the-options-page). |
| `dlux_option_row` | block tag | A row of the Compact style around a setting, with the arguments of `dlux_option_card`. See [Markup wrappers](developer-guide.md#markup-wrappers). |
| `dlux_option_pin` | simple tag | The icon that pins units to the person's Overview: `{% dlux_option_pin 'option:theme' title %}`, several ids separated by spaces. See [Pins](pins.md). |
| `dlux_ribbon` | simple tag | Render a list page's ribbon — title, filters and actions — from the `ribbon` context object put there by `dlux.ribbon.RibbonMixin`; `{% dlux_ribbon %}`, or pass one explicitly. Renders nothing when there is no ribbon. See [Ribbon](ribbon.md). |
| `dlux_ribbon_field` | filter | The bound field for a name, or empty when the form lacks it — used by the ribbon templates |
| `dlux_file_name` | filter | In `dlux_files`: `{{ contract.pdf_file\|dlux_file_name }}` is [the name of a record's file](list-downloads.md#file-names) for the person who reads the page |
| `dlux_table_downloads` | simple tag | For a table template of your own: `{% dlux_table_downloads table %}` draws [the Download button](list-downloads.md), or nothing |
| `dlux_sort_header` | simple tag | For a table template of your own: `{% dlux_sort_header table column as sort %}` gives `url`, `direction` (`asc`, `desc` or empty), `first` and `hint` for the header of a sortable column. See [Table Sorting](table-sorting.md#the-headers). |
| `dlux_search_group` | simple tag | For rows a template draws itself: `{% dlux_search_group table row as near %}` gives `heading`, `missing` and `note` for a record that misses one word of the search; without `as` it draws them. See [Searching A List](search.md#rows-that-a-project-draws-itself). |
| `json_script_utf8` | filter | Django's `json_script` with non-ASCII text kept as UTF-8 instead of `\uXXXX` escapes; `<`, `>` and `&` are escaped the same way |
| `dlux_filter_field` | simple tag | How a filter is drawn with [its name inside](ui-integration.md#the-name-of-a-filter); `dlux/forms/filter_field.html` uses it |
| `dlux_audit_trail` | inclusion tag | Render a grouped audit block (created/edited/deleted by and at) for a model instance — `{% dlux_audit_trail object %}`. Self-gates on the `show_audit_fields` setting + `dlux.view_audit_fields` permission (deleted line is superadmin-only); renders nothing otherwise. Drop into any detail template to replace hand-rolled audit sections. |

### `dlux_translation`

| Name | Type | Purpose |
| --- | --- | --- |
| `translate_log` | filter | Translate log values with a prefix such as `action` or `model` |
| `user\|person_name` | filter (`dlux_translation`) | [The full name of a person](second-labels.md#people-and-scopes) in the page's language, or the user name |
| `{% second_labels records %}`, `record\|second:"name"` | simple tag, filter (`dlux_translation`) | [A field in the page's language](second-labels.md#in-a-projects-own-template) in a project's own template |
| `format_log_details` | simple tag | Render structured log details as HTML badges; a dict or list value shows as a count (`log_value_fields`, `log_value_items`) and long text is cut at 40 characters |
| `dlux_column_label` | filter | A table header in the viewer's language from `label_<header in snake case>` (`Updated By` → `label_updated_by`), else the header unchanged; `dlux/tables/table.html` applies it |

### `sidebar_tags`

| Name | Type | Purpose |
| --- | --- | --- |
| `auto_sidebar` | inclusion tag | Render auto-discovered sidebar items |
| `extra_sidebar` | inclusion tag | Render additional sidebar groups |
| `sidebar_item_class` | simple tag | Return `active` when the current request matches a URL name |

## Authorization Contracts

- `DynamicModalManagerView` and `DynamicModalDeleteView` are backend-authorized
  surfaces, not login-only helpers
- `accounts/profile/edit/<pk>/modal/` is self-only, and changing the email there, or on
  your own account in the user manager, needs `current_password`
- `/sys/modals/manager/…` and any `DynamicModalManagerView` without its own `form_class`
  refuse the `User` and `Profile` models
- the address opens records only: DjangoLux's and Django's own tables (jobs, backups,
  sessions, groups, sign-ins; `dlux.utils.is_framework_table()`) are refused there and in
  `modal_delete`, for superusers too. Scopes, sections and System Settings open. A
  `DynamicModalManagerView` that names its `model`, or its `form_class` (`template_name`
  for a view without a form), decides for itself, but its rows of those tables offer no
  Delete, because `modal_delete` still refuses them
- a section that links to accounts or to one of those tables offers them as choices, not as
  a subsection to edit
- dedicated user-management modals follow the same staff/scope/superuser rules as
  `dlux/views/users.py`
- changing another user — editing (including `is_active`), the permissions modal,
  a staff password reset, and `delete_user` — goes through
  `can_modify_target_user()`: the staff/scope/superuser rules of
  `can_manage_target_user()`, plus the target must not hold any permission the
  actor lacks (checked with `user_matches_permission_token()`, groups included,
  and for inactive targets too). A scoped admin with `auth.change_user` therefore
  cannot reset or edit a staff manager (`dlux.manage_staff`, `dlux.manage_scopes`)
  in its scope. The edit and permissions modals also require `auth.change_user`
  (`auth.add_user` to create); users editing themselves keep their own access
- `/sys/users/` and user-detail surfaces require `auth.view_user` OR
  `dlux.manage_staff` for staff callers (superusers still bypass)
- **Staff Tier System**: Three non-superuser staff tiers exist:
  - **Global Staff** (`is_global_staff`): Non-scoped staff with `dlux.manage_scopes`
    permission — can create scopes, assign any scope, and manage ALL users
  - **Central Staff** (`is_central_staff`): Non-scoped staff WITHOUT `manage_scopes` —
    can only create/manage scopeless users, completely blind to scoped users
  - **Scoped Staff**: Staff assigned to a specific scope — can only manage users within that scope
- Only **superusers** can create Global Staff users (assign `manage_scopes` permission)
- Global Staff and superusers can create Central Staff
- Central Staff cannot see scoped users in `/sys/users/`, cannot assign scopes, and
  cannot access scope management
- user-detail activity snippets require `dlux.view_activitylog`
- sidebar system items, dashboard cards, and user-hub shortcuts for Users / Sections /
  Activity Log follow the same helper-backed authorization rules
- section-management routes require `dlux.view_sections` or `dlux.manage_sections`
- `filter_context_actions()` lets `manage_sections` reveal only actions flagged
  `section_action: True`; it never bypasses per-model delete or change permissions
- Options diagnostics are privileged-only; personal preference controls remain
  available to authenticated users
- `SYSTEM_ROUTE_META` supplies a system route's `group_key` before model app-label
  inference, so `manage_users` stays under dlux System even though it is backed by
  `auth.User`

### Sidebar Permission Inference

Sidebar items are only visible to users who have the required view permission. The
permission for each item is inferred in this order:

1. **The view's own**: `sidebar_permissions` (any one is enough), else the
   `permission_required` of the view class or of Django's decorator (all are needed).
2. **System route meta**: items in `SYSTEM_ROUTE_META` use their declared `__dlux_*`
   permission tokens:
   - `manage_users` → `__dlux_user_directory__`
   - `user_activity_log` → `__dlux_activity_log__`
   - `manage_sections` → `__dlux_sections_view__`
   - `options_view` → `__dlux_authenticated__`
   - `system_backup_page` → `is_superuser`
3. **Model-based inference**: for class-based views with a model, the permission is
   `app_label.view_model_name`.
4. **URL pattern inference**: for function-based views without a model, the app label
   comes from the URL namespace (or callback module) and the model name from the URL
   name prefix (e.g., `documents:outgoing_list` → `documents.view_outgoing`).
5. **No inference**: if none of the above produce a permission, the item is hidden
   from non-superusers.

Internal tokens are resolved by `user_matches_permission_token()` in
`dlux/utils/authorization.py` and re-exported from `dlux.utils`.

## Naming: Management Screens

Two conventions, so the name tells you what a thing is:

- **URL names are `manage_<plural>`** — `manage_users`, `manage_scopes`,
  `manage_groups`, `manage_sections`, `manage_assets`, `manage_links`.
- **Template names say whether it is a page or a fragment.**
  `manage_<plural>.html` is a full page that extends a base;
  `_<noun>_manager.html` is an embeddable partial rendered into a modal, and
  carries the leading underscore dlux uses for every partial.

`dlux/tests/test_ribbon.py` asserts both, so the distinction stays load-bearing
rather than coincidental.

## Optional SSO Packages

| Package | Purpose |
| --- | --- |
| `django-lux-sso` | Optional OIDC provider plugin for a standalone Dlux SSO deployment. |
| `django-lux-sso-client` | Lightweight Django client SDK for connected projects; does not depend on `django-lux`. |

The provider is cross-platform OIDC. Non-Django projects should use their normal
OIDC library and the provider discovery document:

```text
https://sso.example.com/o/.well-known/openid-configuration/
```

Portable client role claim: `dlux_sso_role`.

Provider integration is explicit:

```python
from dlux_sso.settings import dlux_sso_settings

dlux_sso_settings(globals())
```

Client integration is explicit:

```python
from dlux_sso_client.settings import configure_dlux_sso

configure_dlux_sso(
    globals(),
    issuer_url="https://sso.example.com",
    client_id="client-id",
    client_secret="client-secret",
)
```

See [Optional SSO Packages](sso.md), [Public Registration
Playground](registration.md), and [DSRP-1 Security Standard](security-dsrp-1.md).

## Feature Guides

These features are documented in their own guides:

| Feature | Guide |
| --- | --- |
| Backups and restore | [Backups](backups.md) |
| Inline updates, runtime volume, updater routes | [Verified Inline Updater](inline-updater.md) |
| App-owned preferences and settings | [UI Integration](ui-integration.md#app-preferences-and-app-owned-settings) |
| Options-page cards | [UI Integration](ui-integration.md#options-page-cards) |
| Global search | [UI Integration](ui-integration.md#global-search) |
| Unsaved-changes guard and dismissible dialogs | [UI Integration](ui-integration.md#unsaved-changes-guard) |
| Search-and-add (lookup) fields | [UI Integration](ui-integration.md#search-and-add-fields) |
| Picture fields that clean their uploads | [UI Integration](ui-integration.md#picture-fields) |
| Alert auto-close and the Lux signature | [UI Integration](ui-integration.md#alert-auto-close) |
| Assisted entry and sticky forms | [Template Customization](template-customization.md#assisted-entry) |
| Entry clipboard | [Entry Clipboard](entry-clipboard.md) |
| Titlebar and user hub styles | [System Configuration](system-configuration.md) |
| Translation keys and coverage | [Translations](translation-guide.md) |
| Document files and stored-file serving | [Document Files](document-files.md) |
| OCR | [OCR](ocr.md) |
| PDF toolkit | [PDF Toolkit](pdf-toolkit.md) |
| ScanLink | [ScanLink](scanlink.md) |
| Table column layouts | [Table Columns](table-columns.md) |
| Ribbon | [Ribbon](ribbon.md) |
| Weather | [Weather](weather.md) |

## Codebase Entry Points

When you need to trace behavior in the code, these are the usual first stops:

- `dlux/models/` for `SystemSettings` (`settings.py`), `ScopedModel` (`base.py`),
  `Profile` (`users.py`), notifications, files, backup/restore records and updater
  state
- `dlux/system/` for settings constants, defaults, normalizers and the registry
- `dlux/forms/` for form logic: `settings_steps/` (one form per
  settings step), `system_settings.py` (setup wizard), `users.py`, `auth.py`, `registration.py`, `scopes.py`,
  `permissions.py` and `builders.py` (the developer-facing field builders)
- `dlux/views/sections.py` for sections and dynamic modal flows
- `dlux/views/updater.py` and `dlux/updater/` for updater HTTP boundaries,
  verification, runtime storage and orchestration
- `dlux/translations/` for built-in strings and language resolution
- `dlux/utils/` for authorization, configuration merging, filtering and CRUD helpers,
  import/export, navigation, settings integration and UI utilities
