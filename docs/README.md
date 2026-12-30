# DjangoLux Documentation

The [package README](../README.md) is the landing page. This folder is the manual: it
describes how DjangoLux works now. [What's New](../WHATS_NEW.md) tells in plain words what
each version brought, the [changelog](../CHANGELOG.md) has every change in detail, and
[Features](FEATURES.md) is the one-page capability map.

## Start here

- [Getting Started](getting-started.md): install, configure Django, generate a
  project and launch it.
- [Features](FEATURES.md): what DjangoLux provides, with links to each topic.

## Running a deployment

- [System Configuration](system-configuration.md): how different one site can look, a page
  for each of the 19 System Settings steps, the setup wizard at
  `/sys/setup/`, System Settings and the Options view at `/sys/options/`.
- [The User Menu](user-menu.md): the card under a person's name, and the signature they write.
- [The Options Tabs](options-tabs.md): the strip over the overview, the profile, the
  preferences, user management, reports and the activity log, and who sees which tab.
- [The Overview Page](overview-page.md): what needs a person's attention, their sign-ins,
  the state of the site and their own activity.
- [Pins](pins.md): settings and actions a person puts on their Overview.
- [The Preferences Page](options-page.md): a person's own settings, its three styles, and
  which one a site has.
- [The Account Page](account-page.md): a person's profile, security and devices.
- [Operations](operations.md): users, staff tiers, permissions, activity logs,
  reports, data reset and the Operations panel.
- [Backups](backups.md): full, data-only, portable and incremental backups,
  schedules, retention and restore.
- [Managed Assets](managed-assets.md): uploaded images, fonts and installer files.
- [Task Runner](task-runner.md): `dlux_worker`, the database task queue that runs
  DjangoLux's background work, schedules, retries and recovery, and moving project
  tasks from Celery.
- [Data & Privacy](data-privacy.md): the personal data DjangoLux stores, retention,
  and the privacy and consent controls.
- [Public Registration](registration.md): the disabled-by-default, email-verified
  signup.
- [Sign in with Google and Apple](social-signin.md): public users' sign-in and
  sign-up through Google or Apple, its `id_token` checks and linking rules.
- [Optional SSO Packages](sso.md): the OIDC provider plugin and client SDK.
- [Deployment Configuration](deployment-configuration.md): every accepted `DLUX_*`
  setting and environment variable, with types, defaults and precedence.
- [Verified Inline Updater](inline-updater.md): how Composer updates, verifies,
  activates and rolls back a generated deployment.
- [Composer Agent Integration](composer-agent.md): what DjangoLux and the Composer
  agent each own.
- [Deployment Doctor](doctor.md): diagnosing a deployment, the JSON report and the
  repair tiers.
- [Stack Schema Stamps](stack-schema.md): the contract schema generated stack files
  carry.
- [Outbound Requests](outbound-requests.md): only `composer-agent` reaches the
  internet; how a project asks for an outbound call.
- [ScanLink](scanlink.md): installing and troubleshooting the workstation scanning
  helper.
- [OCR](ocr.md): the optional `ocr` service, its settings and resource limits.

Rules for operators:

- Interface visibility never replaces backend authorization. Changes are POST-only,
  and security-sensitive ones also ask for the current password, some of them
  [once in ten minutes](security-dsrp-1.md#when-the-current-password-is-asked-for).
- Take a full backup before a data reset or a restore.
- Run `composer check` before changing a generated Compose stack.
- Configure the proxy and client-IP policy before relying on lockout, rate limits or
  activity-log attribution.

## Building on DjangoLux

- [Developer Guide](developer-guide.md): the mental model, configuration layers,
  scoped models, discovery and which subsystem to use when.
- [Project Configuration](project-configuration.md): `DLUX_CONFIG`, custom themes
  and fonts, and integration settings.
- [UI Integration](ui-integration.md): sections, modals, tables, filters, downloads,
  activity logging, app-owned settings, global search and dialogs.
- [The Bottom Bar](bottom-bar.md): links at the bottom of a phone's screen, beside the sidebar or
  in its place: More, badges of a project's own, and moving a project's bar over.
- [Phone Overlays](phone-overlays.md): what lies over the page on a phone, one at a time
  and closed by Back, and how a project's own panel takes part.
- [Tree Builder](tree-builder.md): entries in levels beside a list of what can be added,
  as in the sidebar and navbar steps.
- [Table Columns](table-columns.md): administrator and personal column layouts.
- [List Downloads](list-downloads.md): a list as an Excel file, the files of its records,
  and what they are called.
- [Searching A List](search.md): several words in one search, there and at the top of the page,
  the exact text, limits, and what a project can choose.
- [The Search Index Of File Texts](text-search-index.md): fast searches in the text of
  documents and in the second labels, what PostgreSQL needs for it, and how a site gets it by itself.
- [Second Labels](second-labels.md): the text of a short field in the site's other languages,
  for the records of every model, without a migration in the project: where it shows, the pill in
  forms, suggestions and word lists, the log and a project's own templates.
- [Table Sorting](table-sorting.md): the default order of a table, clicks, equal and empty
  values, hidden fields and large tables.
- [Ribbon](ribbon.md): the list-page band carrying a page's title, filters and
  actions.
- [Template Customization](template-customization.md): extension partials, page
  bases, form footers and assisted entry.
- [Translations](translation-guide.md): `DLUX_STRINGS`, overrides and RTL checks.
- [The File Field](file-field.md): the card on which a form takes a file, on a wide screen and on
  a phone.
- [Document Files](document-files.md): `register_document_file()`, the file card,
  viewer, page editor and file history.
- [PDF Toolkit](pdf-toolkit.md): the optional `pdf` extra.
- [Linked Apps And Devices](client-apps.md): linking a phone or desktop app to the site,
  people's own devices, abilities, and opening views to apps.
- [App Guide](client-app-guide.md): for whoever builds an app that works with DjangoLux
  sites.
- [Entry Clipboard](entry-clipboard.md): reusable text snippets in entry forms.
- [Weather](weather.md): the optional weather widget and card.

Rules for extensions:

- Use the Dlux primitives before writing a local equivalent: `DluxFileInput` and
  `AssetPickerField`, choice widgets, the icon picker, toggle builders, `DluxTable`,
  dynamic-modal responses and loading buttons already handle themes, RTL,
  accessibility and lifecycle.
- Keep UI visibility and backend authorization in step.
- Dynamic-modal endpoints return `JsonResponse({"html": ...})`.
- No raw HTML in translated or form-help strings.

## Reference and policy

- [Reference](reference.md): management commands, routes, template tags, helpers
  and configuration keys.
- [DSRP-1 Security Standard](security-dsrp-1.md): the backend authorization and
  security-flow policy, and the no-inline asset rule.
- [Deprecation Countdown](deprecation-countdown.md): removed and deprecated APIs with
  their removal targets.
- [Adding a System Setting](adding-system-settings.md): the procedure for
  contributors.
- [Releasing](RELEASING.md): versioning, betas, release gates and the changelog.
- [Security Policy](../SECURITY.md), [Contributing](../CONTRIBUTING.md) and
  [Code of Conduct](../CODE_OF_CONDUCT.md).
