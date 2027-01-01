# System Configuration

An administrator sets up a DjangoLux site in the browser: once in the wizard at
`/sys/setup/`, and from then on under **Options → System Settings**. Nothing here needs
code, a new image or a restart. Projects that need defaults in their code start with
[Project Configuration](project-configuration.md).

## The same platform, different looks

One page of one site. The data and the code are the same; only System Settings changed.

| As installed | After a few choices |
|---|---|
| ![A library's list of loans with the default settings: light theme, sidebar with icons, rounded table](images/look-library-default.webp) | ![The same list with a dark theme, a centred title, a trail above the page, a compact ribbon and dense square rows](images/look-library-restyled.webp) |

The second one uses the Aether theme, a centred title and grouped actions in a dense
[titlebar](settings/titlebar.md), a [navbar](settings/navbar.md), a compact flat
[ribbon](settings/ribbon.md), and dense square [tables](settings/tables.md) with an
actions column.

Three more projects, each with its own work and its own mix of the same settings:

| A shop | An engineering office | A language school, in Arabic |
|---|---|---|
| ![A home-goods shop's products in gold, with a stacked panel ribbon, accent edges and a sidebar without icons](images/look-shop.webp) | ![An engineering office's jobs in the Prism theme without a sidebar, with a trail and dense rows](images/look-studio.webp) | ![A language school's students from right to left in the Retro theme, with roomy rows and all filters open](images/look-school.webp) |

And their sign-in pages:

| Centered card | Full-page split | Floating |
|---|---|---|
| ![A sign-in card in the middle of the page under the shop's logo](images/look-sign-in-centered.webp) | ![A sign-in page with a welcome message on one half and the form on the other](images/look-sign-in-fullpage.webp) | ![A dark floating sign-in card in Arabic with Google and Apple buttons](images/look-sign-in-floating.webp) |

## The steps

Twenty steps, and one more when the project brings settings of its own. Each page
explains every switch, field, selector and builder of its step.

| For | Steps |
|---|---|
| **The site's identity** | [Branding](settings/branding.md) · [Languages](settings/languages.md) |
| **Its look** | [Themes & Fonts](settings/themes-and-fonts.md) · [Titlebar](settings/titlebar.md) · [Sidebar](settings/sidebar.md) · [Bottom Bar](settings/bottom-bar.md) · [Navbar](settings/navbar.md) · [Components](settings/components.md) |
| **Its pages** | [Home & Public Pages](settings/home-and-public-pages.md) · [Login Page](settings/login-page.md) · [Profile Page](settings/profile-page.md) |
| **Working with lists** | [Ribbon](settings/ribbon.md) · [Tables and data](settings/tables.md) · [Global Search](settings/global-search.md) |
| **People and safety** | [Access & Security](settings/access-and-security.md) · [Logging](settings/logging.md) · [System Backup](settings/system-backup.md) |
| **Messages** | [Email Service](settings/email.md) · [Notifications](settings/notifications.md) |
| **Optional parts** | [Extra Features](settings/extra-features.md) |
| **Your own project** | [Project Settings](settings/project-settings.md) |

What all steps have in common:

- A main switch that is off greys out what depends on it. The values are kept.
- **Preview** shows the change on real pages before it is saved.
- Closing a window with unsaved changes asks first.
- Only superusers open System Settings.

## Configuration layers

### Starting with manual setup

Set `DLUX_SKIP_CONFIG_IMPORT=True` in the web and migrator service environments to
bypass automatic `config.json` import. With Composer 1.5.3 or later,
`./start.sh --skip-config` injects it (also with `-d` or `update`).

Both migration bootstrap and setup-page requests honor the option: the file is
neither read nor changed, and the setup wizard remains available. Explicit settings
imports still work, and existing configuration and data are not reset.

Repeat the flag on later deployments until setup is complete, or declare the
environment variable in Compose for a persistent policy. Restarting the same
containers retains the flag; recreating them without it restores normal auto-import
for an unconfigured database.

### Resolution order

DjangoLux resolves configuration in this order:

1. package defaults;
2. project defaults in `settings.DLUX_CONFIG`;
3. live overrides in the `SystemSettings` singleton; and
4. per-user preferences in `Profile.preferences`.

The first three determine system policy. Personal theme, language, sidebar state,
density, and assisted-entry choices remain user-specific and do not rewrite system
defaults.

## First-launch setup

`/sys/setup/` is the initial configuration workflow. It first asks for the setup
language; that choice affects only the wizard UI. The persisted default language is
selected later in **Languages**.

Save validates settings on the server across all steps. A field hidden on the current
step cannot prevent the form from being submitted; validation errors return with the
step that owns the field available for correction.

![The first-run wizard, open on Branding, with its twenty steps and the project's own step above it](images/setup-wizard.webp)

The wizard has twenty steps, in the order of `SETUP_STEPS`
(`dlux/system/constants.py`): Branding, Languages, Email Service, Access & Security,
Themes & Fonts, Titlebar, Sidebar, Bottom Bar, Navbar, Ribbon, Tables, Components, Home & Public
Pages, Login Page, Profile Page, Global Search, Notifications, Logging, System Backup and
Extra Features. [The steps](#the-steps) links to the page of each.

A project that registers app settings tiles with `register_app_settings()` adds a
**Project Settings** step after these: each tile's own form, one section per tile.
It is always last, so no Dlux step changes number, and it appears only while at
least one tile is not registered with `setup=False`. Finishing setup saves each
section with the rest of the wizard (see
[App settings in first-run setup](ui-integration.md#app-settings-in-first-run-setup)).

System Settings modal editors opened from Options use these same categories but show
only the selected category. Browser validation checks only that category, and the
other categories keep their stored values on save; the first-run wizard checks every
step before it saves. Setup export/import is intended for reusable development
and staging configuration: it exports settings JSON, not uploaded logo/favicon
binaries or host-specific email verification state. The file is
[named](backups.md#names-of-downloaded-files) after the project and the time. An imported file, in the wizard
or on Options, is at most 2 MB of UTF-8 JSON (a byte-order mark is allowed). A file
that is larger, is not JSON, holds `NaN`, an infinite number or a character no page
can show (NUL, half of a surrogate pair), nests too deep to parse, holds a text longer
than its column or is not a settings payload is refused with a translated message, and
nothing changes. `config.json` and the file of `dlux_settings import` are checked the
same way, but may be of any size: a refused `config.json` leaves the setup to the wizard,
and the command names the reason, for broken JSON with the line and column. A logo or
site icon path that is absolute or leaves the media folder is left out.

A file chosen in the wizard fills in every step, a project's own settings step
included, and replaces what was entered before it, so choose it first. Settings the
file leaves out keep their defaults. Nothing is saved until setup is finished: every
step can still be changed, **Remove the file** brings the defaults back, and another
file replaces the first. The wizard also refuses a file with more than 30 languages,
and one it cannot draw its steps from.

A file never holds a secret: the mail password, the Google client secret, the Apple
private key and the weather key. The card that names the file lists the ones the
file's settings need, each with a button that opens its step, and offers **Finish
setup** once they are typed or their feature is switched off. When the mail password
is among them, the wizard opens on **Email Service**. A file that turns OCR on starts
its service, so finishing asks for your own password. A feature that sends mail and is
on in the file can be switched off in its own step when mail does not work yet; one
this server cannot run is greyed out and keeps the file's value.

The file belongs to your session, not to a browser tab. A tab that was opened before
the file was chosen saves what it shows, without the file. A tab that shows a file
which was since replaced or removed in another tab saves nothing: it is drawn again,
with a notice, so the settings can be checked first.

System names are stored without bidi embedding, override or isolate controls
(U+202A–U+202E, U+2066–U+2069) or other control characters, which would reverse or
hide the text around them in the titlebar and every page title.

### Unsaved previews

A preview is a real page rendered by the server with the unsaved form — never a page
patched in the browser. **Preview** (and a section's eye) POSTs the form to
`system_settings_preview_draft` (`/sys/settings/preview/draft/`), which validates it
exactly as a save would (the form of one step adds `?step=N`) and
answers with a short-lived token instead of saving.

A frame then loads an ordinary page with `?_dlux_preview=<token>`. For that one
request `SystemSettings.load()` returns the draft (`dlux/system/preview.py`), so
every template, context processor and project view renders what a save would
produce — the project's own pages and branding included.

A preview request:

- renders in the viewer's own language (their profile or session choice, when the
  draft lets users choose a language and offers it), otherwise in the draft's default
  language; `_dlux_preview_lang` picks another. It keeps the viewer's personal theme, table/form density, modal size and font unless
  the draft changes that default, in which case the new default shows;
- is superuser-only and GET-only, and its token only works for the superuser who
  drafted it;
- runs in a transaction that is always rolled back, restores the session it found,
  and skips the auth-redirect sync, device tracking and setup redirects;
- keeps its token through redirects, is sent `Cache-Control: no-store` and
  `X-Frame-Options: SAMEORIGIN`, has page animations disabled, and carries a static
  guard script (`dlux/system/js/preview_guard.js`) that swallows clicks and submits.
  Nothing inline is added, so previews keep the page CSP-compliant.

Only the existing Save action persists anything.

Controls that change no page — ScanLink, the entry clipboard and the PDF tool
options — are listed in `NONVISUAL_PREVIEW_FIELDS` and rendered with
`data-dlux-preview="none"`. Editing one never swaps the page behind the Options modal
for a draft render; the draft still carries its value.

**Behind the Options modal.** On the steps whose subject is page chrome — Branding,
Languages, Themes and Fonts, Titlebar, Sidebar, Navbar and Components — the page
behind the modal follows the form. Once a value differs from how the step opened, a
frame of the current page rendered with the draft replaces it (at the same scroll
position, still dimmed by the modal backdrop), and it re-renders on every change.
Setting a value back returns to the real page.

The step's **Preview** lifts the modal off that page (glass mode); click anywhere,
Escape or Q returns, and the exit click never reaches the page. The modal itself
also takes the draft's default font for the page's language, since fonts are chosen
there.

**The popup.** Steps whose subject is not on the Options page open the popup from
**Preview**:

- Ribbon: a sample list page;
- Home and Public Pages: the configured home page, with a visitor/signed-in switch
  when a public page is enabled;
- Login Page: the login page as a visitor sees it;
- Profile Page: the Account page, with its three sections below each other.

The popup offers the draft's languages and desktop/tablet/mobile widths.

**Section eyes.** Where even that cannot show the subject, the section heading
carries an eye that opens the popup on a sample page built from the standard shells:
*Surfaces & Edges* and *Tables* (a list page with a ribbon, nested tab strips and a
`DluxTable`), *Forms* (a form in the shared form markup) and *Modals* (the real
dynamic modal opened with a form). Sample pages live at
`/sys/settings/preview/sample/<kind>/` and exist only inside a preview.

**The first-run wizard** is a page of its own with nothing behind it, so its Preview
always opens the popup, on the step's page. Email, Access and Security, Global
Search, Notifications, Logging, System Backup and Extra Features have no page
representation; their Preview is disabled with a bubble that says why.

## Day-to-day Options

![The Options page of a superuser: system information, updates, and a tile for each settings step](images/options.webp)

`/sys/options/` is the operational hub after setup, the **Preferences** tab of
[the Options tabs](options-tabs.md). Its styles and personal settings are described in
[The Preferences Page](options-page.md). It provides personal display
preferences to ordinary users and superuser-only System Settings, setup export,
backup, Extra Features, and update actions. The System Information card presents
deployment facts and on-demand service diagnostics; the Tasks row reads the
`dlux_worker` heartbeats and queue counts from the database and rereads them on
demand (see [Task Runner](task-runner.md)).

For operational procedures, use [Operations](operations.md). For assets, use
[Managed Assets](managed-assets.md). For deploy/update safety, use
[Verified Inline Updates](inline-updater.md) and [Deployment Doctor](doctor.md).

## Settings persistence contracts

Focused System Settings editors own only the fields rendered in their section. The
form derives ownership from its layout, disables inactive fields server-side, and
ignores their omitted or stale POST/file values. Ownership is established before
template rendering may trigger validation. Capability locks (such as verified email
requirements) still apply to the active section.

Configuration imports are patches: only supplied keys change; nested objects merge
and explicit lists replace the previous lists. Normalization retains input presence
rather than synthesizing neighboring changes from defaults. The review shows the
effective merged result, while apply retains the original patch. Unspecified app
namespaces and Extra Features remain intact. A `null` leaves its setting alone, unless
the setting may be empty.

`apply_system_settings_import(instance, payload, replace_groups=False)` uses these
patch semantics by default. Complete settings forms and snapshot reverts pass
`replace_groups=True`, so explicitly clearing a mapping or restoring an older
snapshot remains possible. A snapshot revert also passes `clear_images=True`, which
takes away an image the settings had none of. Redacted/omitted SMTP credentials keep
the current encrypted password, also while the mail settings read the environment, so
going back to the stored password needs no new entry. The
internal `preserve_email_secret=True` path also accepts a newly encrypted credential
produced by the settings form. Import review/apply/revert share the same semantics
and apply against a locked current settings row.

All settings normalizers use `dlux.system.booleans.parse_boolean`: booleans, numeric
0/1 and the text tokens `true/false`, `yes/no`, `y/n`, `on/off`, and `1/0` are
recognized case-insensitively after trimming. Empty text is false; missing or
invalid input uses the caller's explicit default. Derived credential and
verification markers and mandatory immutable audit logging retain their own
prerequisites.

### Saving settings

Everything DjangoLux writes to the settings row goes through
`dlux.system.settings_save.save_settings()`: the settings windows, the first setup,
"Apply email settings", a reviewed import and its undo, `dlux_settings import`, app
namespaces, landing pages of groups, font uploads and removed sign-in secrets. It locks
the row with `select_for_update()` inside a transaction, changes it as it is at that
moment and saves with the usual signals, whose `update_fields` name the columns.

- **A step saves what it owns.** `STEP_KEYS` in `dlux/system/settings_keys.py` lists the
  columns and single keys of each step. They are replaced, so a step can empty a list;
  every other setting stays as it is stored. Two people who save different steps at the
  same time both keep their change.
- **The same step, opened twice, is saved once.** When somebody else, or another tab, saved a
  change in the step after a window was opened, Save in that window stores nothing and says
  that these settings were changed meanwhile. What was typed stays there; open the step again
  and make the change in it. A save that leaves every setting as it is stored is never refused.
  The result of a mail test counts as no change.
- **Locked controls keep their values.** A switch the page greyed out, or a secret field
  left blank, keeps what is stored.
- **Keys of another version stay.** A key this version does not know is kept in every
  column by a save, an import and an undo. It goes with `dlux_settings reset` and, inside
  a list or mapping, with the list or mapping that a step replaces.
- **Older copies follow.** `home_url`, `public_root_config` and
  `profile_config.allow_user_home_url` are written from `homepage_config`, the search
  keys of `titlebar_config` from `search_config`, and the table keys of `layout_config`
  from `tables_config`. A step names the column that counts; for a plain
  `SystemSettings.save()` the copy that was changed wins.
- **The older homepage columns are never read by a page.** Code of a project that writes
  them alone past `save()`, such as a migration or `queryset.update()`, is heard while
  `homepage_config` holds nothing but defaults: the row takes them over when it is read,
  and the next save of the homepage writes both. Beside a homepage that is set they
  change nothing, so write `homepage_config`.

A few rules reach over the steps (`dlux/system/settings_rules.py`), each for the steps it
names. The first setup checks all of them.

| Rule | Runs for | What it does |
|:--|:--|:--|
| Public registration and emailed two-factor codes need complete mail settings | Email Service, Access & Security | Refuses the save; Access & Security refuses only to turn one on |
| Required consent needs a terms or privacy policy | Access & Security | Refuses the save |
| The default theme is one of the allowed themes | Appearance | Refuses the save |
| A language's font is one of the allowed fonts | Appearance | Takes the first allowed font |
| The default language is one of the languages | Languages | Takes English, or the first one left |
| Notifications go out by mail only while the mail settings are complete | Email Service, Notifications | Switches the two mail switches off; the Notifications step leaves one that was on |

A change of the mail connection, "Forgot password?" or a sign-in secret needs the
current password at every one of these addresses, and only superusers save from them.
An import is not held to the rules between steps: it stores what was ticked.

Stored settings override the project's `DLUX_CONFIG` per group by its
`db_override_policy` (`configured_or_non_default`): after setup always, before setup
only where the stored group differs from its defaults, and never when the group was
never saved. Extra Features merge per feature key and app namespaces per namespace,
so a stored ScanLink or app value does not hide the project's other features or
namespaces.

Registered catalogue regressions cover ownership, explicit on/off edits, partial
imports, import revert, credentials and concurrent namespace updates.
