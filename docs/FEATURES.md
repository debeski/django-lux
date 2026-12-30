# DjangoLux Features

What DjangoLux gives a project, one line per capability, with a link to the doc that
explains it. Release history is in [What's New](../WHATS_NEW.md) and,
in detail, in [CHANGELOG.md](../CHANGELOG.md); commands, routes,
tags and helpers are in the [Reference](reference.md).

## Configuration

- **Setup wizard and System Settings:** a 19-step first-run wizard (plus a Project
  Settings step when a project registers settings tiles) and live editors whose
  previews render real pages with the unsaved form. See
  [System Configuration](system-configuration.md), with a page for each step.
- **Layered configuration:** database-backed `SystemSettings` over the `DLUX_CONFIG`
  fallback, portable settings import/export and `config.json` bootstrap, with user
  preferences kept per profile. See [Project Configuration](project-configuration.md).
- **User menu and signature:** the person's account, Overview, help and signing out in one small
  card, with a line they write themselves. See [The User Menu](user-menu.md).
- **The Options tabs:** a person's overview, profile and preferences, and the user
  directory, reports and activity log for whoever may open them, under one strip of tabs.
  See [The Options Tabs](options-tabs.md) and [The Account Page](account-page.md).
- **Overview and pins:** what needs attention, sign-ins, site health and own activity, with
  the settings and actions a person pinned in their own order. See
  [The Overview Page](overview-page.md) and [Pins](pins.md).
- **App-owned settings:** projects register their own preference and system-setting
  namespaces, Options tiles, grouped tiles and previews. See
  [UI Integration](ui-integration.md#app-preferences-and-app-owned-settings).
- **Themes, fonts and languages:** theme and font registries, custom project themes
  and fonts, RTL/LTR layouts, and translation overrides edited in the UI. See
  [Translations](translation-guide.md).
- **Deployment settings:** every accepted `DLUX_*` setting and environment variable
  in one inventory. See [Deployment Configuration](deployment-configuration.md).

## Security and accounts

- **Sign-in:** password policy, lockout, a self-hosted captcha, email and TOTP two-factor authentication,
  trusted devices, session controls and password reset. See
  [DSRP-1](security-dsrp-1.md).
- **Optional public registration** with mandatory email verification and optional
  approval, by password and link or by a passwordless emailed code, with consent
  recorded on every path. See [Registration](registration.md).
- **Sign in with Google and Apple** for public users, linked by verified email, with
  the code exchange through the Composer relay. Its secrets can come from the server's
  environment. People connect and disconnect theirs on the profile. See
  [Sign in with Google and Apple](social-signin.md).
- **Linked apps:** a superuser links a phone or desktop app to the site without a code
  change and ticks what it may do; it works as the person who signs in, and never does
  more than they may. See [Linked Apps And Devices](client-apps.md).
- **Linked devices:** people see the phones and computers on which they use an app, name
  them, sign them out, and link a new one by scanning a QR code. A signed-out app erases
  its copy. See [Linked Devices](client-apps.md#linked-devices).
- **Public form limits:** per-address and global POST limits for anonymous public
  forms. See [DSRP-1](security-dsrp-1.md#rate-limiting--session-controls).
- **Nonce-only script policy:** generated projects allow scripts only from the site
  or with the request's nonce, and system check `dlux.W201` stops a weaker policy.
  See [DSRP-1](security-dsrp-1.md#content-security-policy).
- **Privacy:** client-IP resolution, privacy and consent notices, terms and privacy
  policies linked or pasted and served per language, and a record of the personal
  data DjangoLux stores. See [Data & Privacy](data-privacy.md).
- **Optional SSO:** separate OIDC provider and client packages. See [SSO](sso.md).

## Operations

- **Users and access:** staff tiers, groups and presets, scopes, grouped
  permissions, permission visibility filters, and row filters for rows that belong
  to one user. See [Operations](operations.md) and the
  [Developer Guide](developer-guide.md#rows-that-belong-to-one-user).
- **Audit and reports:** an activity log of CRUD, sign-in and download events, and
  searchable printable/XLSX reports. See [Operations](operations.md).
- **Backups:** full, data-only, portable and incremental backups, encrypted with the
  server key or a passphrase, with scheduling, retention, restore and an offline
  viewer. Backups are never served from `/media/`. See [Backups](backups.md) and the
  [DLB viewer](../tools/dlb-viewer/README.md).
- **Managed assets:** uploaded images, WOFF2 fonts and protected installer files.
  See [Managed Assets](managed-assets.md).
- **Clean pictures:** uploaded images are stored upright, capped in size and without
  location or camera data; a project's file field can ask for the same. See
  [Picture fields](ui-integration.md#picture-fields).
- **Built-in task runner:** DjangoLux's background work runs from a database
  queue with `python manage.py dlux_worker` (the `worker` service), and projects
  use the same API for their own tasks. It has a thread pool, a
  beat-style `DLUX_TASK_SCHEDULE` with `crontab`, retries with delays, at-least-once
  recovery for OCR, heartbeats, and a `django.tasks` backend on Django 6+. Celery
  for project tasks is deprecated. See [Task Runner](task-runner.md).

## Tables, forms and UI

- **Tables:** `DluxTable`, filters, row actions, density and edge styles, and
  administrator and personal column layouts. See [Table Columns](table-columns.md).
- **Default sorting:** one order per table by any field, up to five in order of
  importance, with equal records in one place and empty values last. See
  [Table Sorting](table-sorting.md).
- **Search with several words:** a list's search box and the search at the top of the page find
  what holds every word, in any order and field, and name what misses one, without project code. A
  switch goes to the exact text. See [Searching A List](search.md).
- **List downloads:** a Download button with the page or the filtered results as Excel and
  the files of the page as a ZIP, switched on for each kind of record, with the columns, the
  file fields and the names of the files chosen as tiles. See [List Downloads](list-downloads.md).
- **Second labels:** a name, a title or another short field with its text in the site's other
  languages, for every model and without a migration: lists, windows and Excel show the
  language of the page, and a small pill below the field suggests the text, or known texts are added with the save. With a main
  language the text in it always stands on top. The search
  finds a record in every language, and people have their name and signature in each. See [Second Labels](second-labels.md).
- **Ribbon:** the list-page band carrying a page's title, filters and actions. On a
  phone its tools stand on one line. While a list scrolls, the tools and the header of the
  table stay in view. See [Ribbon](ribbon.md).
- **Sections and modals:** generic CRUD through sections, dynamic modals, context-menu
  actions, downloads and exports. See [UI Integration](ui-integration.md).
- **Assisted entry:** sticky forms and the optional entry clipboard. See
  [Template Customization](template-customization.md#assisted-entry) and
  [Entry Clipboard](entry-clipboard.md).
- **UI primitives:** Dlux-owned inputs, choice selectors, toggles, loading buttons,
  the Dlux icon picker, the Dlux inspector shell, sortable lists and the
  [Tree Builder](tree-builder.md). See
  [Developer Guide](developer-guide.md#dlux-owned-ui-primitives).
- **Bottom bar on phones:** four to six links at the bottom of the screen and More, beside the
  sidebar or in its place, with badges of a project's own. See [The Bottom Bar](bottom-bar.md).
- **Page entrance animation** for index pages (`data-dlux-reveal`), used by
  Options. See [Template Customization](template-customization.md#entrance-animation).
- **Global search, tutorials and dialogs:** shared search, guided tours, the
  unsaved-changes guard and dismissible dialogs. See [UI Integration](ui-integration.md).
- **Optional weather** widget and dashboard card. See [Weather](weather.md).

## Documents

- **Document files:** one `register_document_file()` call connects upload, scan,
  viewer, page editor, downloads and file history to a model field, with
  permission-checked serving of stored files. Earlier files are never deleted,
  so they stay available for audits. See [Document Files](document-files.md).
- **Scanning:** workstation scanning through the ScanLink helper. See
  [ScanLink](scanlink.md).
- **OCR:** text extraction for document files through the optional `ocr` service,
  searchable from global search. See [OCR](ocr.md). Searches in many texts are fast
  through an [index](text-search-index.md) that the worker keeps on PostgreSQL.
- **PDF toolkit:** the optional `pdf` extra's viewer, editor and history. See
  [PDF Toolkit](pdf-toolkit.md).

## Deployment and updates

- **Generated stack:** `startproject` writes a Compose stack with `web`, `worker`,
  `db`, `redis`, Caddy, the SMTP relay and Composer's agent. See
  [Getting Started](getting-started.md) and [Stack Schema](stack-schema.md).
- **Verified inline updates:** stable and beta channels, official-PyPI provenance
  checks, backup before update, health-gated activation and rollback, run by
  Composer. See [Inline Updater](inline-updater.md) and
  [Composer Agent](composer-agent.md).
- **Deployment key:** `DLUX_KEY` locks every stored secret and the server-key backups, so
  `SECRET_KEY` can change without losing them. See
  [Deployment Configuration](deployment-configuration.md#the-deployment-key).
- **Deployment update policy:** `DLUX_UPDATE_POLICY` allows every update, none, or only the
  named paths (DjangoLux inline, application image, Composer); DjangoLux and the resident
  Composer both refuse the rest.
  See [Inline Updater](inline-updater.md#which-updates-a-deployment-allows).
- **Operations panel:** deployment checks and repairs, service restarts and logs as
  audited Composer operations. See [Operations](operations.md).
- **Deployment doctor:** a diagnostic report with safe repairs. See
  [Doctor](doctor.md).
- **Non-root app images:** an image can run as uid 10001 (group 0) on data a root
  image wrote; the entrypoint refuses to start until that data is usable. See
  [File permissions](deployment-configuration.md#file-permissions).
- **Outbound requests** go through the Composer relay; `web` and `worker` have no
  internet access. See [Outbound Requests](outbound-requests.md).

## Developer integration

- **Project wiring:** `dlux_settings(globals())`, root `dlux.urls`, app scaffolds,
  discovery and the sidebar. See [Developer Guide](developer-guide.md).
- **Models:** `ScopedModel`, audit fields, soft delete, and actor and scope
  injection. See [Developer Guide](developer-guide.md).
- **Templates:** extension partials, page bases and form footers. See
  [Template Customization](template-customization.md).
- **Thin public shell:** `dlux/public_base.html` for citizen-facing pages under a
  strict content security policy, driven by the public page settings. See
  [Template Customization](template-customization.md#public-page-and-layout-behavior).
- **Pages without a load:** DjangoLux's own pages, their tabs, filters and tables switch in
  place, and so do the pages a project marks. See
  [Developer Guide](developer-guide.md#in-place-navigation).
- **Public pages without Bootstrap:** a block leaves it out for pages with styles of their own.
  See [Template Customization](template-customization.md#a-public-page-without-bootstrap).
- **Add to home screen:** a manifest, icons and a bar colour made from System Settings, so
  a phone opens the site in a window of its own. See
  [Template Customization](template-customization.md).
- **Public header links:** a `nav` block in the public shell shows a project's links in a
  row while they fit and behind a menu button when they do not. See
  [Template Customization](template-customization.md#header-links).
- **Public modal:** `dlux/public/modal.html` opens marked links on public-shell pages
  in a dialog over the list, with the address bar following and Back closing it,
  under the same strict policy. See
  [Template Customization](template-customization.md#public-modal).
- **Adding a system setting:** the procedure for contributors. See
  [Adding System Settings](adding-system-settings.md).
- **Upgrading:** removed and deprecated APIs with their removal targets. See
  [Deprecation Countdown](deprecation-countdown.md).
