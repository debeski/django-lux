# UI Integration

Use Dlux-native primitives before introducing a project-specific alternative. The
component catalog and import paths live in the
[Developer Guide](developer-guide.md#dlux-owned-ui-primitives).

**Contents**

- [Sections and dynamic modals](#sections-and-dynamic-modals) — modal contract,
  manager behaviour, [unsaved-changes guard](#unsaved-changes-guard),
  [dismissible dialogs](#dismissible-dialogs)
- [App preferences and app-owned settings](#app-preferences-and-app-owned-settings)
  — per-user and project-wide app data, Options tiles and cards, first-run setup
- [Global search](#global-search)
- [Search-and-add fields](#search-and-add-fields) — `DluxLookupField`
- [Inspector Shell](#inspector-shell) — builder editors
- [Sortable lists](#sortable-lists) — `DluxSortable`, putting things in order
- [Tree Builder](tree-builder.md) — `DluxTreeBuilder`, entries in levels beside what can be added
- [Tables, filters, and row actions](#tables-filters-and-row-actions)
- [Download helpers](#download-helpers)
- [Notifications](#notifications) — `notify()`, models, rules and `notification_config`
- [Activity logging](#activity-logging)
- [Tutorials and client behavior](#tutorials-and-client-behavior) — URL and JSON
  helpers, alert auto-close, Lux signature

## Sections and dynamic modals

![A record's form in the dynamic modal, over the list it was opened from](images/record-form.webp)

Register small project-owned configuration or CRUD surfaces as sections and serve
modal content through the Dlux dynamic-modal contract. Modal endpoints return
`JsonResponse({"html": ...})`; returning raw HTML makes the client render the
response inline rather than opening the modal.

Keep authorization in the view as well as the card, action, or route discovery
metadata. Mutating actions are POST-only and require CSRF protection.

Manager deletes are guarded by related-record discovery. `manage_scopes`,
`manage_groups`, and `manage_sections` delete only records with no external
dependents; blocked deletes return the `related` payload the UI shows to explain
which records must be removed or unlinked first. Group preset deletion ignores
its `GroupProfile` sidecar and permission assignment M2M because those define the
preset itself, but users and membership history still block deletion.

The standalone `manage_sections` page renders its table directly; do not wrap
`{% render_table table %}` in a page-level card, because `DluxTable` already owns
the table surface. Its section form is a manage-only expandable editor above the
table. The normal browse state keeps the editor collapsed; the ribbon Add action
opens a blank form, a row Edit action opens the selected record's form, and
validation failures keep the editor expanded with bound errors. The Cancel action
removes only the add/edit state from the URL, preserving the active model and
filters.

Stacked dynamic-modal managers for `is_section` models use the same section
authorization: `dlux.view_sections` can open the list/detail surfaces, while
`dlux.manage_sections` can add, edit, and delete isolated section records. Their
row actions carry the modal delete endpoint in `data.delete_url`, so a delete
inside a manager posts to that manager record instead of a parent page's CRUD
handler.

The modal keeps the views it moves through. A view opened from inside the modal
(a section manager's record, an entry's PDF history or extracted text, the PDF
editor) sits on top of the one it was opened from, and takes the trigger's
`data-modal-title`. Back returns to the view below, title included: a
`.dynamic-back-btn` in the view, or, on a view without one, the Back button the
modal shows in its header (`#dynamicModalBack`). With nothing below, Back returns
to the view the modal was opened on, and on that view it closes the modal: a
modal opened straight at one record (a row action dispatching
`dlux:dynamic_modal:open` with that record's URL, which is how a modal-first
project opens every view) has nothing to go back to. A Back button can name where
to go when the modal was opened on its own view with `data-dlux-back-url`.
Nothing is required of the caller. Returning to the view the modal was opened on,
by Back or after a save, and closing the modal both clear the views kept.

Moving between views keeps the modal open, so instead of `hide.bs.modal` the
modal first dispatches a cancelable `dlux:dynamic_modal:leave` on
`#universalDynamicModal`. The unsaved-changes guard and the PDF editor cancel it
while they hold unsaved work, ask the same Save / Discard / Go back question as on
close, and call `event.detail.proceed()` when the user leaves. A project view
with unsaved state of its own can do the same.

Save behavior follows the modal surface. A successful form-only modal
(`DynamicModalManagerView.as_view(show_table=False)`) closes, and the page behind it
shows the created or edited row (see [Showing a save on the page](#showing-a-save-on-the-page)).
A combined manager modal keeps its shell open and reloads its own table, and so
does a stacked manager (`manager=True`) at any depth — a modal that has navigated
past the surface it was opened on returns to that surface instead of reloading the
page behind it. Forms may set `refresh_parent = True` or `False` to override that
default; validation failures always replace the modal body with the bound form and
its errors, and the scripts that markup carries run again as they did on first load
(see `DluxDom.runScripts()` below).

While a form is saved, the modal takes no typing into it and no second submit: the form is `inert`, and
its fields and submit buttons in the pinned footer are disabled, as the answer takes the place of the
form. When the password question of a save is closed, the form goes on where it was, still unsaved. So it
does when the server does not answer or answers with an `error` and no form: the reason stands above it.
Without an answer the record may be stored all the same, and the reason says so. Closing the window then
redraws the tables of the page. Where more than they has changed, such as a count beside them, the page
stays and a notice says to reload it.

Whoever was signed out while the form was open is told, and can sign in again in another tab and then
press Save: after a `403` that is no JSON the page's CSRF token is fetched again and the form is sent once
more. When another person has signed in meanwhile, nothing is sent under that name and the form says so. A
form is sent to an address of the site only. A settings step on a page of its own behaves the same.

A project page that is not built on `dlux/base.html` can use the modal too: the markup of
`dlux/helpers/dynamic_modal.html`, `bootstrap.bundle.min.js` and `dlux/helpers/dynamic_modal/js/main.js`
are enough. Without the texts of the site (`window.DLUX_STRINGS`) its messages are in English, a browser
dialog tells what a notice would, and a save loads the page again. Without a `csrf-token` meta tag a form
refused for its token is not sent again.

The window can be closed, or show another view, while its form is saved. A notice then says that it is
saved, and the tables of the saved model are redrawn. The rest of the page stays as it is, for the person
may be busy on it already; where more than the tables has changed, the notice says to reload the page. A
`redirect_url` is not followed then. An answer that has stored nothing yet, because the page it goes on to
does, adds `"stored": false`, and no notice says "Saved.". If the save is refused or fails, a notice that stays until it is closed says
that what was entered is not saved. A notice that is still shown when the page is replaced or loaded
again is shown there too.

Closing the window gives the focus back to the control that opened it: the `[data-dynamic-modal]` element,
or for `dlux:dynamic_modal:open` the element in `detail.trigger`, else the button or link that had the
focus. After a save that redraws a table it goes to that table.

Create forms that support successive entry should submit the secondary action as
`<button type="submit" name="save_add_more">`. The modal includes the clicked
submitter in the POST, recognizes that key as succession mode, shows the new row in
the parent list, and opens a fresh create form. A form may also set `add_more = True`
while binding. Succession mode always outranks `refresh_parent`, including an explicit
`refresh_parent = True`; a normal Save still follows the surface default above.

A modal view that answers a save itself may return `show_url` (and `show_title`) beside
`success: true` to continue at another view of the same window, for example the list
behind a form. That view becomes the window's base, without **Back**.

### Showing a save on the page

A save that has to show on the page behind the modal redraws the page's DjangoLux
tables of the saved model and leaves the rest of the page as it is: scroll position,
open panels, project scripts. The modal's answer names the model (`saved_model`,
`app.model`), and `tables/js/refresh.js` asks for the page at its current address,
puts its tables of that model in place and shows the notices the save left.

The page is loaded again instead, and `save_add_more` reopens the form after it, when:

- the page has no DjangoLux table of that model, or `#mainContent` has a `<canvas>`;
- the table holds a button, field, form or link without an address of its own. A page
  script may have been bound to it. A `[data-dynamic-modal]` trigger and the row menu
  button do not count;
- the server sends anything else on the page differently after the save: a total, a
  filter's choices, an attribute (`data-values="…"`, `disabled`), another table,
  `json_script` data;
- the save changed the viewer's own account, or System Settings;
- the page cannot be asked for again.

The comparison is between two answers of the server for the same address, so what a
script changed after the content was loaded does not count. A script that changes it
while it is still loading (inline in the `content` block, or in the head without
`defer`) does count, and every save then loads the page: put it in the `scripts` block
or give it `defer`. A value that differs in every answer, such as the time of day, has
the same effect.

It covers `#mainContent`, navbar included, the modals of `page_modals`, and the inline
scripts and `json_script` data of the `content` and `scripts` blocks. Left out are the
notices, `<noscript>`, the columns button of a table, CSRF tokens and nonces. Inline
scripts and data of the `scripts` block are read from the page as it stands: a script
that removes or rewrites its own data tag, or adds one to the body, makes every save
load the page.

The sidebar, the titlebar, the footer, the head (`extra_head`) and anything else in
`page_modals` are not compared. A page that shows the saved data there asks for the page
load itself:

- `refresh_parent = 'page'` on the form loads the page whenever the save would show on
  it. A manager modal (`manager=True`) and a form opened deeper in a stacked modal still
  go back to their own list;
- `dlux_refresh_in_place = False` in `Table.Meta` keeps that table out.

A page that replaces the `layout` block keeps this only while its table is inside
`#mainContent`. `base.html` loads `refresh.js` after the content and not deferred: it
notes the content before other scripts change it.

A script that prepares table rows as the page loads listens for
`dlux:table-refreshed`, which bubbles from each new `.dlux-table-shell`
(`event.detail.model` names the model). A project view that answers the modal itself
may add `saved_model` beside `refresh_parent` or `add_more`; without it the page is
loaded. Page code can call `DluxTables.refresh('app.model')` after its own save: it
resolves to `false` when the page has to be loaded. The [buttons of the tables in the
ribbon](ribbon.md#buttons-that-a-table-brings) are renewed with it.

With Entry clipboard enabled in Extra Features, eligible text fields support
manual snippets through an accessible clipboard-icon popover button beside the
sticky-form header switch; ribbons and Dlux reports are always excluded. Widget
attribute `data-dlux-entry-clipboard="false"` excludes a field or containing
element. Sticky forms continue to own automatic prefill and Save & Add More reuse
(see [Assisted entry](template-customization.md#assisted-entry)). Custom forms
without model capability markers receive the Assisted entry legend and clipboard
icon when enabled, without a sticky-reuse switch. Extending `form_base.html` alone
does not identify the model inside custom form markup. The popover uses icon
actions beside its field/search controls and compact snippet rows with
insert/replace actions; entry text opens a full-content view with Back. See
[Entry clipboard](entry-clipboard.md) for eligibility and storage rules.

When `manage_sections` has to build a layout for a section form with no
developer-provided Crispy helper, it renders every visible non-hidden field in a
two-column grid (`col-12 col-lg-6`) with the translated field label preserved on
the control. Selects, text inputs, date inputs, textareas, file fields, and Dlux
file widgets all use the same row rhythm.

BooleanFields named `is_active`, `active`, `enabled`, or `is_enabled` are treated
as footer controls and render as Dlux settings toggles. Generated section forms
place the Dlux Save action in that footer, with Cancel pointing back to the
table-only state. A custom form can opt another BooleanField into the same footer
by setting `field.dlux_footer = True`, `field.footer = True`,
`field.on_footer = True`, or widget attr `data-dlux-footer="true"`. Forms with
their own helper can expose `form.dlux_footer_bound_fields` to let Dlux append
the same footer without replacing the form's custom layout; if that helper
already supplies a submit control, Dlux appends only the footer fields and leaves
the form's actions alone.

System Settings -> Titlebar stores `titlebar_config.show_sections_button`. When
false, [the user menu](user-menu.md) has no Sections button — and only that. The page
stays reachable, because `manage_sections` is offered in the sidebar and ribbon
builders as a configurable system item that an admin may have placed there
deliberately. Who may open it is a permission question, not a chrome one.

### Deleting from a row

A row's Delete dispatches `dlux:record:delete`. DjangoLux asks once, in the page's language and with
`data.name`, and then posts to `data.delete_url`, on a page as in a window. No window or script of your
own is needed:

```python
def get_dlux_row_actions(self, record, base_actions):
    return [{"label": "delete", "icon": "bi bi-trash", "type": "event", "event": "dlux:record:delete",
             "data": {"id": record.pk, "name": str(record), "delete_url": reverse("letter_delete", args=[record.pk])}}]
```

The address may answer with JSON or, like any form view, with a redirect:

- `{"success": true}` or a redirect: the page is shown again, in place where it can be, with the notice the
  view left.
- `{"success": false, "error": "...", "related": {"Files": ["a.pdf"]}}`: the reason is told, and nothing changes.

`/sys/modals/delete/<app>/<model>/<pk>/` is DjangoLux's own such address: it needs the delete permission of
the model, refuses a record that others refer to, and passes on the message of a `ValidationError` that the
model's `delete()` raises. A project with other rules names its own view. Without a `delete_url` the
delete goes to `/<app>/<id>/delete/`, the address of a scaffolded app.

### Unsaved-changes guard

A modal form that sets `form.dlux_unsaved_guard = True` renders with
`data-dlux-unsaved-guard`, and `unsaved_guard.js` intercepts `hide.bs.modal` —
the single event behind the backdrop, the X button and Escape — and the dynamic
modal's `dlux:dynamic_modal:leave` (Back, or a link to another view in the modal)
when the form's values differ from the snapshot taken after its initializers
settle. The `#dluxUnsavedModal` prompt offers:

- **Save** — submits through `requestSubmit` with the form's named submitter, so
  the form's own validation runs;
- **Discard** — closes or leaves, and drops the edits;
- **Go back** — cancels the close or move and returns to the form. Escape inside
  the prompt does the same, and keyboard focus returns to the control that had it and
  stays inside the modal.

Leaving the page while a window holds changes asks as well: Back where the
[pages are switched in place](developer-guide.md#in-place-navigation) opens the same prompt, and
Save then stays on the page; a load of the page brings the browser's own question. A script that
leaves whatever was typed, as the sign-out after inactivity does, calls
`dluxUnsavedGuard.release()` first.

A refused save leaves the form unsaved: the form drawn from the answer is compared
with the snapshot of the one it replaces. A script that replaces a refused form itself
calls `dluxUnsavedGuard.submitRefused(form, drawn)`.

Only one prompt is open at a time, and Save submits once, even though a click on a
dynamic modal's X raises `hide.bs.modal` twice (Bootstrap's dismiss handler and
`dynamic_modal`'s) and both reach the guard.

Project settings tiles ([`register_app_settings`](#settings-tiles-in-options))
are guarded by default: their form renders the marker unless it sets
`dlux_unsaved_guard = False`, so a `form_class` that only makes sense to close
freely can opt out.

Dirtiness is a value snapshot rather than an input listener on purpose: the
System Settings form rewrites its own hidden JSON carriers during init and live
preview, dispatching synthetic events that would otherwise mark it dirty
immediately. A scratch input that only wires a shared component (a builder's
icon field) carries `data-dlux-unsaved-ignore` and is left out of the snapshot;
see [Icon pickers in a builder](#icon-pickers-in-a-builder).

The prompt's "don't ask again" switch stores the `skip_unsaved_settings_prompt`
user preference; while it is set, a dirty close discards without prompting. This
is intentionally not a standalone Options toggle: the Options footer's
**Restore prompts** action clears the dismissal and shows the warning again (see
[Dismissible dialogs](#dismissible-dialogs)).

### Dismissible dialogs

Any prompt with a "don't show again" switch should register itself, so the
Options footer's **Restore prompts** action can bring it back. Without that, the
opt-out is a one-way door:

```python
from dlux.dialogs import register_dismissible_dialog

register_dismissible_dialog(
    id='archive.install_app',          # stable slug, [A-Za-z0-9._-], namespaced
    label='Install as app prompt',     # shown to developers/operators
    app_namespace='archive.pwa',       # preferences['app']['archive.pwa']
    app_preference_key='dismissed',    # ...['dismissed']
    description='The add-to-home-screen prompt.',
)
```

Call it once at startup (an `AppConfig.ready()` is the natural place). Dismissal
state can live in any of:

| Argument | Stored in |
| --- | --- |
| `preference_key` | a top-level key in `Profile.preferences` (Dlux-owned) |
| `app_namespace` + `app_preference_key` | `Profile.preferences['app'][<namespace>][<key>]` — the right home for project prompts |
| `profile_field` | a boolean field on `Profile` (Dlux-internal; projects cannot add fields to Dlux's `Profile`) |

At least one location is required, and `app_namespace` and `app_preference_key`
are given together. Registering the same `id` twice replaces the earlier entry,
so a module imported more than once does not accumulate duplicates.

`POST /sys/api/preferences/dialogs/reset/` (`reset_dialog_prompts`) clears every
registered dismissal for the current user and returns
`{"success": true, "reset": <n>, "registered": <n>}`. It is deliberately narrower
than `reset_preferences`: theme, density, language and every other preference are
left alone, and only the dismissed key is removed from an app namespace — other
keys in that namespace survive. Dlux registers two built-ins: the unsaved-changes
warning, and the first-login Initial User Setup modal.

## App preferences and app-owned settings

A project keeps its own UI state and configuration in two reserved, opaque
namespaces, and can surface the configuration in Options and first-run setup
without touching Dlux's own forms:

| Store | Scope | Written by | Read with |
| --- | --- | --- | --- |
| `Profile.preferences['app'][<ns>]` | one user | that user | `window.getAppPreference()` |
| `SystemSettings.extra_config['app'][<ns>]` | whole project | superusers | `get_app_system_config()` |

Settings tiles and Options cards are registered from `<yourapp>/dlux_options.py`.
Dlux autodiscovers and imports that module for every installed app; registration
is trusted Python run once at startup, and there is no HTTP, database or settings
path that injects a tile or card.

### Per-user app preferences

Downstream projects can persist their **own** per-user state (dashboard layouts,
saved views, collapsed panels, …) so it follows the user across browsers and
devices, without adding a model. It lives under a single **reserved top-level
key** in `Profile.preferences`:

```jsonc
// Profile.preferences
{
  "theme": "dark",                 // Dlux-owned keys (validated by Dlux)
  "app": {                          // reserved namespace — opaque to Dlux
    "myproject.dashboard.v1": { "order": [3,1,2], "hidden": ["kpis"] }
  }
}
```

Dlux never inspects the shape of anything under `app`; it only merges at the
namespace level and enforces the size cap. A namespace key is any string of up to
128 characters (dotted by convention); prefix it with your project to avoid
collisions.

- **Bulk write** — `POST /sys/api/preferences/update/` (`update_preferences`)
  with `{"app": {"<ns>": <value>}}` merges that namespace, preserving sibling
  namespaces and Dlux keys. A `null` value clears a namespace.
- **Targeted, concurrent-safe write** —
  `POST /sys/api/preferences/app/<namespace>/` (`update_app_preference`) with the
  namespace's new value as the JSON body writes *only* that namespace, so two tabs
  writing different namespaces do not clobber each other. A `null` body clears it.
  Returns `{status, namespace, value}`.
- **Size cap** — the whole `Profile.preferences` blob is inlined into every
  authenticated page as `window.USER_PREFS`, so a hard ceiling applies. Writes
  that would exceed it are rejected with **HTTP 413**. Default 64 KB; override
  with `settings.DLUX_MAX_PREFERENCES_BYTES` (never below 1 KB).

Browser helpers (global, defined alongside `window.updatePreferences`):

```js
// read (from the inlined window.USER_PREFS.app, no request)
const layout = window.getAppPreference('myproject.dashboard.v1', { order: [] });

// write just this namespace (targeted endpoint); returns the fetch Promise
window.updateAppPreference('myproject.dashboard.v1', layout)
  .then(res => { if (res.status === 413) { /* too large */ } });

// clear it
window.updateAppPreference('myproject.dashboard.v1', null);
```

`updateAppPreference()` mirrors a successful write into `window.USER_PREFS.app`,
so a later `getAppPreference()` sees it. `window.updatePreferences(data, options)` writes
Dlux-owned keys and returns a promise that resolves with `true` once they are saved; `options` go
to `fetch`, for example `{keepalive: true}` for a save that has to outlive the page. Anything that navigates or
reloads after saving a preference must await it, or the navigation races the POST
and the new page renders the old value.

Both helpers resolve their endpoint through `window.dluxEndpoint()`, so they work
in mounted and language-prefixed projects; project scripts should do the same
(see [URL and JSON helpers](#url-and-json-helpers)).

`localStorage` remains a fine fallback/migration layer — read it if
`getAppPreference` returns your default, then write through to the namespace so
the value becomes cross-device.

### Project-wide app config

The global, project-wide counterpart of the per-user `app` namespace. Downstream
projects store opaque JSON under a reserved key in `SystemSettings.extra_config`:

```jsonc
// SystemSettings.extra_config
{ "app": { "myproject.settings": { "feature_x": true } } }
```

- **Write over HTTP** — `POST /sys/api/system-config/app/<namespace>/`
  (`update_app_system_config`) with the namespace's new value as the JSON body.
  It is **superuser-only** (non-superusers get 403), POST + CSRF, and
  namespace-scoped: only `extra_config['app'][<ns>]` is touched, so it can never
  reach Dlux's own settings or other keys. The namespace must match
  `[A-Za-z0-9._-]` (up to 128 characters). Writes are size-capped (**HTTP 413**;
  default 64 KB, override `settings.DLUX_MAX_SYSTEM_APP_CONFIG_BYTES`),
  **audit-logged**, and refresh the config cache. A `null` body clears the
  namespace.
- **Read** — `from dlux.utils import get_app_system_config`;
  `get_app_system_config('myproject.settings', default)`. It reads through the
  cached `get_system_config()`, where a stored namespace replaces only that
  namespace from `DLUX_CONFIG['extra']['app']`; the project's other namespaces
  stay.
- **Write from Python** — `from dlux.options import write_app_system_config`;
  `write_app_system_config('myproject.settings', {...}, request=None)` for
  server-side writes (migrations, management commands, signals). It applies the
  same namespace validation, size cap (raises `AppSystemConfigError`),
  persistence, and cache refresh as the endpoint, and audit-logs when a `request`
  is passed. Pass `value=None` to clear the namespace.
  `write_app_system_configs({namespace: value, ...}, request=None)` writes several
  namespaces in one save.

Single and grouped writers lock the authoritative settings row and update only
`extra_config`, preserving independent namespace and scalar-setting changes.
Core settings imports use supplied-key patch semantics by default; complete
forms and snapshot restores explicitly replace their groups. See
[Settings persistence contracts](system-configuration.md#settings-persistence-contracts).

Because it is opaque JSON written only by superusers into a walled-off key, it
cannot be used to tamper with security-relevant Dlux configuration. Card
templates that display this data get Django's auto-escaping — do **not** `|safe`
it.

### Settings tiles in Options

If a downstream app has project-level settings worth exposing, register a
settings surface with `register_app_settings()`. Dlux adds one tile per
registered namespace to the Options admin settings grid, visible to superusers
only. The tile opens a modal (`/sys/options/app-settings/<namespace>/`) that is
separate from `SystemSettingsForm` and saves only `extra_config['app'][namespace]`.

Simple built-in controls:

```python
# myapp/dlux_options.py
from dlux.options import register_app_settings

register_app_settings(
    namespace="myproject.catalog",
    title="Catalog Settings",
    description="Project-wide catalog defaults.",
    icon="bi-grid",
    fields=[
        {
            "name": "enabled",
            "type": "boolean",
            "label": "Enable catalog",
            "help_text": "Show catalog navigation and catalog-specific actions.",
            "default": True,
        },
        {
            "name": "default_view",
            "type": "choice",
            "label": "Default view",
            "choices": [("grid", "Grid"), ("table", "Table")],
            "default": "grid",
            "control": "selector",
            "variant": "toggle",
            "option_meta": {
                "grid": {"icon": "bi-grid"},
                "table": {"icon": "bi-table"},
            },
        },
        {
            "name": "page_size",
            "type": "integer",
            "label": "Default page size",
            "default": 24,
            "min_value": 1,
            "max_value": 200,
        },
    ],
)
```

| Argument | Default | Purpose |
| --- | --- | --- |
| `namespace` | required | The `extra_config['app']` key the tile saves (`[A-Za-z0-9._-]`, up to 128 characters). |
| `title` | required | Tile and modal heading; see translation below. |
| `description` | `''` | Text under the title. |
| `fields` / `form_class` | — | Built-in controls, or a custom form. Supply exactly one. |
| `defaults` | `{}` | Values used when the namespace holds none for a field. |
| `icon` | `'bi-sliders2'` | Bootstrap-Icons class. |
| `order` | `100` | Sort weight; lower sorts first. |
| `visible` | `None` | `callable(request) -> bool`; fails closed (a raising check hides the tile). |
| `group` | `None` | The [group tile](#grouping-several-settings-into-one-tile) to appear in. |
| `setup` | `True` | Include the tile in [first-run setup](#app-settings-in-first-run-setup). |

Supported field `type` values are `boolean`, `choice`, `multiple_choice`,
`char` (the default), `text`, `integer`, `number`, and `json`. `choice` and
`multiple_choice` require `choices`, and can use Dlux's selector widgets with
`control="selector"` and `variant="card"` or `"toggle"`. Other spec keys are
`required`, `min_value`/`max_value` (numbers), `max_length` (`char`), `rows`
(`text`) and `css_class` (the layout column). Existing unknown keys in the
namespace are preserved when the generated form saves, so adding or removing
surfaced fields does not wipe other app-owned data.

**Titles, descriptions and labels that follow the reader's language.** Pass a
lazy string — a plain `str` is resolved once, at import, and freezes the tile to
whichever language happened to be active when the worker booted:

```python
from django.utils.translation import gettext_lazy as _

register_app_settings(
    namespace="myproject.catalog",
    title=_("Catalog Settings"),                    # lazy: resolved per request
    description=_("Project-wide catalog defaults."),
    fields=[{"name": "enabled", "type": "boolean", "label": _("Enable catalog")}],
)
```

`title` and `description` accept a string, a lazy string, `f(request)`, or
`f()` — both callable shapes, because both read naturally and neither should be
a trap. A callable of any other shape raises at registration, where the mistake
is, rather than on the Options page later. Field `label` and `help_text` are
handed to the form field untouched, so a lazy value stays lazy there too.

If a title or description raises while the page is being built, the tile is
still shown with its namespace as the title and the error is logged: text is
cosmetic, and hiding a whole settings surface over it reads to an operator as
the page losing their settings. `visible()` is the exception and fails closed,
because that one is a permission decision.

Custom form escape hatch:

```python
from django import forms
from dlux.options import register_app_settings

class CatalogSettingsForm(forms.Form):
    label = forms.CharField(max_length=80)

    def to_app_config(self, current_value):
        value = dict(current_value or {})
        value["label"] = self.cleaned_data["label"].strip()
        return value

register_app_settings(
    namespace="myproject.catalog",
    title="Catalog Settings",
    form_class=CatalogSettingsForm,
    defaults={"label": "Catalog"},
)
```

The form receives `data` and `initial` (the stored value), plus whichever of
`request`, `namespace`, `current_value`, `settings_definition` and `prefix` its
`__init__` accepts by name or through `**kwargs`. `to_app_config(current_value)`
decides the saved value; without it, the cleaned data is merged into the stored
value.

#### How a settings tile looks

A tile's form is drawn the way System Settings steps are: as a panel in which
each switch, number, short list and choice selector of six options or fewer is
a row, its label and description on the start side and its control on the end
side, mirrored for right-to-left languages. The crispy `Row`s of the form show
two settings per line on wide screens, and a setting left alone in its line
takes the whole line. The two columns are always halves, whatever `col-md-*`,
`col-lg-*` or `col-xl-*` span a column asks for; only `12` takes the whole line.
Text fields, text areas and larger selectors keep their label above the control,
and so do a number and a short list that share a line with a text field. Put
all switches of a list in one `Row`: split over several, an odd switch is left
alone on a line in the middle of the list.

Two choice selectors share a line when the label and the pills of each fit in
half of it, which depends on the words and so on the language; a wider one takes
the whole line. Put choices that follow each other in one `Row`, each in a
`col-12 col-lg-6` column, and the browser pairs the ones that fit. With up to
four options the description runs under the label and the pills. A number goes
in the column after the switch it belongs to.

A faint stitched line parts the settings of a panel, so a form adds no `<hr>` or
border between them. There is none under a title, and none above a notice
(`.alert`) or an editor with a border of its own. Its colours are
`--dlux-settings-stitch-shade` and `--dlux-settings-stitch-light`, each with a
value for light and for dark themes.

The same panel holds the tile in the first-run setup
step and in a [group tile](#grouping-several-settings-into-one-tile), where each
registered form is a panel of its own.

The bright themes (light, blue, gold, green, red and mono) give the panels the
white glass of the Options cards, each in its own file under `themes/css/`; the
dark themes tint them with their text colour.

A tile is one panel. A long custom form splits itself into several with
`settings_section()` from `dlux.forms`; the title is escaped and may be lazy:

```python
from crispy_forms.helper import FormHelper
from crispy_forms.layout import Div, Field, Layout, Row
from django.utils.translation import gettext_lazy as _
from dlux.forms import build_settings_toggle_field, settings_section

class PointOfSaleSettingsForm(forms.Form):
    ...
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            settings_section(
                _("Receipts"),
                Row(
                    build_settings_toggle_field(self, "print_receipts", css_class="col-12 col-lg-6"),
                    Div(Field("receipt_copies"), css_class="col-12 col-lg-6"),
                ),
            ),
            settings_section(_("Cash drawer"), Row(Div(Field("drawer_port"), css_class="col-12"))),
        )
```

Anything in a panel that is not a setting row, such as an editor, a notice or a
button with its help text, takes the class `dlux-settings-block` on its outer
element. It then keeps the same distance to its neighbours as the rows do, and a
`label.form-label` directly inside it reads like a setting's label. Leave `mt-*`
and `mb-*` classes off it.

Give a small button in a panel (move, reset, remove) `btn-outline-secondary` or
`btn-outline-danger`: those wear the colours of the theme. Close and Cancel in a dialog
are `btn-secondary`: a light pill on a bright theme, a tint of the text colour on a dark
one, so they stay behind the `btn-primary` beside them. `btn-light` is near white in every
theme, the dark ones included.

A neutral badge is `badge text-bg-light` or `badge bg-secondary-subtle
text-secondary-emphasis`, on any page: light in the bright themes, a tint of the text
colour in the dark ones. Put no fixed light fill such as `#fff` behind a text that
follows the theme.

#### Text in a form layout

Crispy compiles the text given to `HTML`, `Hidden`, `Submit`, `Button`, `Reset` and
`StrictButton`, and the legend of a `Fieldset`, as a Django template. `Alert` does not
compile its text but shows it without escaping. Use them for text written in the code. A
name, label, translation or value that was typed, stored or sent by the browser goes into
the pieces of `dlux.utils.markup`:

```python
from django.utils.html import format_html
from dlux.utils.markup import FinishedHTML, PlainHidden

Layout(
    FinishedHTML(format_html("<p class='small text-muted'>{}</p>", branch.name)),
    PlainHidden("branch", request.GET.get("branch", "")),
)
```

`FinishedHTML` escapes nothing, so build its markup with `format_html()`. `PlainHidden`
and `PlainSubmit` escape their value.

### Grouping several settings into one tile

A project with several small settings surfaces can show them as one tile instead
of one tile each. Register the tile with `register_app_settings_group()` and
name it in each `register_app_settings(group=...)`:

```python
from dlux.options import register_app_settings, register_app_settings_group

register_app_settings_group(
    id="myproject.store",
    title=_("Store options"),
    description=_("Store-wide settings for the catalog and the till."),
    icon="bi-sliders",
    order=50,
)

register_app_settings(
    namespace="myproject.catalog", title=_("Catalog"),
    group="myproject.store", order=10, fields=[...],
)
register_app_settings(
    namespace="myproject.till", title=_("Point of sale"),
    group="myproject.store", order=20, form_class=TillSettingsForm,
)
```

Each grouped registration becomes a section of the tile's modal
(`/sys/options/app-settings-group/<group_id>/`), under the same `<h6>` section
headings core settings steps use, ordered by its own `order`, with its `title` as
the heading and its `description` beneath. Its form is built exactly as its own
tile would build it, with field names prefixed by
`app_settings_form_prefix(namespace)` so sections cannot clash. Every section
validates before anything is saved, and all of them land in **one** write of the
settings row through `write_app_system_configs({namespace: value, ...})` — never
one load-and-save per section. Each keeps its own `extra_config['app'][namespace]`,
so code reading a namespace does not change when it joins a group.

- A group whose `visible()` returns false or raises hides its tile (fail
  closed); a group with no visible sections shows no tile.
- A registration naming a group that was never registered keeps its own tile.
- `/sys/options/app-settings/<namespace>/` still opens one section on its own,
  for links that point at a single namespace.
- The group modal carries the [unsaved-changes guard](#unsaved-changes-guard)
  unless a section's form sets `dlux_unsaved_guard = False`.
- `registerAppPreview()` previews apply to standalone tiles; the group modal
  offers no Preview action.
- `get_visible_app_settings()` lists every registration;
  `get_visible_app_settings_tiles()` is the folded list the Options page draws.

### Previewing app settings

An app's settings preview is a page of its own, rendered by the server with the
unsaved app form — the same mechanism as core System Settings (see
[Unsaved previews](system-configuration.md#unsaved-previews)). The shared
app-settings template includes a hidden Preview action; registering the namespace
makes it available and names the page to render:

```javascript
const unregister = window.DluxSetupPreview.registerAppPreview('myproject.catalog', {
  path: '/catalog/',            // or (form) => '/catalog/?view=' + form.elements.default_view.value
  audience: '',                 // 'anonymous' to render a public page as a visitor sees it
});
```

Preview POSTs the app form to `system_settings_preview_draft` with
`_dlux_preview_kind=app`; the server builds it with `build_app_settings_form()`
and `get_app_settings_form_value()` exactly as a save would, places the value at
`extra_config['app'][<namespace>]` of a draft that is never saved, and renders
`path` with it in the popup. Anything the page reads through
`get_app_system_config()` shows the unsaved value; nothing is written.

`registerAppPreview()` throws without a `path`. The returned `unregister()`
removes the registration and hides the Preview action again.

### App settings in first-run setup

Every tile registered with `register_app_settings()` also appears in the setup
wizard, in a **Project Settings** step after Dlux's own (so it is the last step
and no Dlux step changes index). Each tile is one section of that step, built
with the same `build_app_settings_form()` its Options modal uses, with its field
names prefixed `app__<namespace>-` (non-alphanumerics become `_`) so sections
cannot clash with each other or with Dlux's fields. A custom `form_class` gets the
prefix through its `prefix` argument or `**kwargs`; one that accepts neither has
`form.prefix` set after construction, so markup its `__init__` builds would miss
it. It takes its values from `initial` or `current_value`, which hold those of a
settings file chosen in the wizard, not from the stored settings. A tile whose form
cannot be built is logged and left out of setup; it stays reachable from Options.

Sections validate with the rest of the wizard, and every section reports its
errors in the same round. On finish, each value comes from
`get_app_settings_form_value()` (so `to_app_config()` still decides it) and is
merged by `merge_app_system_config()` — the size and JSON checks
`write_app_system_config()` applies — into the row the wizard saves, in that one
save. A refused value is shown on its section and nothing is saved.

Pass `setup=False` to keep a tile out of setup, e.g. settings that only make sense
once data exists. The step appears only when at least one visible tile remains.

### Options-page cards

Downstream apps add cards to `/sys/options/` with `register_card()` in
`<yourapp>/dlux_options.py` — the only supported path:

```python
# myapp/dlux_options.py
from dlux.options import register_card


def _settings():
    from dlux.utils import get_app_system_config
    return get_app_system_config("myproject.settings", {})


register_card(
    id="myproject.dashboard",          # [A-Za-z0-9._-]; the data-options-card value, and the
                                       # slug for /sys/options/#dlux-option-<id> deep links
    title="Dashboard Layout",          # str, or callable(request)->str for i18n
    icon="bi-grid",                    # Bootstrap-Icons class(es)
    template_name="myapp/options/dashboard_card.html",  # rendered as the card *body*
    order=100,                          # lower sorts first
    superuser_only=False,               # or permission="myapp.change_thing"
    context_builder=lambda request: {"settings": _settings()},  # optional
    search_keywords=("layout", "تخطيط"),  # optional global-search synonyms
    visible=lambda request: _settings().get("enabled", True),   # optional, fail-closed
)
```

`visible` is an optional `callable(request)->bool` for **config-driven
visibility** — e.g. show the card only when a feature is enabled in
`extra_config`. It is evaluated server-side *after* `superuser_only`/`permission`,
and **fail-closed**: if it raises, the card is hidden.

The card is also a **global-search result**, deep-linking to
`/sys/options/#dlux-option-<id>`. Its entry is built per request — so the label
is whatever `title(request)` returns in the user's language, and the same
`superuser_only`/`permission`/`visible` gates decide who can find it. Matching
uses that label plus `search_keywords`, which are **not** translated: list the
synonyms for every language you ship.

Your template renders only the card body; Dlux supplies the surrounding card
chrome (heading, drag handle) and includes it in reordering/tabs like any
built-in card. In the [Compact style](options-page.md) the card is a row of the panel
**More options**. A body that is a sentence in a `<p>` and one control (a link, a button, a
`fieldset`, a button group, a list, a settings field) has the control beside the title;
anything else stands below it. The body is drawn once and stays where it is, so its scripts
and fields work alike in every style, and on the [Overview](overview-page.md) of whoever
[pinned](pins.md) the card. The card body context is your `context_builder` output plus
`request`, `user`, and `DLUX_STRINGS`. Guarantees:

- **Server-side gating** — `superuser_only`/`permission` are enforced before the
  builder runs or the template renders.
- **Sandboxed** — a card that raises is logged and skipped; it can never blank
  the Options page.
- **Lifecycle hook** — after `options.js` initializes it dispatches
  `document`-level `dlux:options-ready` (`event.detail.cardIds` lists all
  rendered cards); attach your card's JS there instead of patching `options.js`.
- **No page load**: Options [switches in place](developer-guide.md#in-place-navigation) while the scripts of
  its cards keep working. One that starts on `dlux:options-ready` belongs in `custom_scripts.html`: that event
  comes each time Options is shown, and a file inside the card runs only once.

### Auto-persisting a card control

Rather than wiring `updateAppPreference` by hand, mark any control inside your
card with `data-dlux-app-pref="<namespace>"`. On `change`, Dlux writes its value
to that per-user `app` namespace and fires a `document`-level
`dlux:app-pref-changed` event (`detail: {namespace, field, value}`) so you can
apply it live:

```html
<!-- scalar value -> USER_PREFS.app["myproject.catalog_layout"] = "table" -->
<select data-dlux-app-pref="myproject.catalog_layout">
  <option value="grid">Grid</option>
  <option value="table">Table</option>
</select>
```

```js
document.addEventListener('dlux:app-pref-changed', (e) => {
  if (e.detail.namespace === 'myproject.catalog_layout') applyCatalogLayout(e.detail.value);
});
```

A checkbox persists its `checked` state; other controls persist their `value`.
Add `data-dlux-app-pref-field="<key>"` to merge one field into an object-valued
namespace instead of replacing it. Controls in the initial page are bound
automatically; call `window.bindAppPrefControls(root)` after injecting new DOM.

Resolve the effective value app-side as *user pref → global default*, e.g.
`window.getAppPreference('myproject.catalog_layout', globalDefault)`, where the
global default comes from `get_app_system_config(...)`. Dlux's **Reset Defaults**
clears the `app` namespace along with the rest, so a reset falls back to the
global default.

## Global search

![The global search under the titlebar: a book with every word, and one that misses a word](images/global-search.webp)

Global search has its own System Settings step and canonical `search_config`
JSON:

| Key | Default | Meaning |
| --- | --- | --- |
| `enabled` | `true` | Renders the titlebar control and enables its endpoint. |
| `display_mode` | `icon` | `icon` expands on focus; `always` keeps the field shown. |
| `include_data` | `false` | Also permits searching viewable data records. |

Below 768px, `always` intentionally uses the icon interaction too; activating
either mode opens the field and results below the titlebar instead of consuming
its width.

New code should read `search_config`; the titlebar receives it as the `search`
template context. Until 1.26.0, `titlebar_config.global_search_mode` (`disabled`,
`icon`, or `always`) and `titlebar_config.global_search_include_data` are still
accepted, and canonical saves are mirrored back to them
(see [Deprecation Countdown](deprecation-countdown.md#global-search-titlebar-aliases)).

The titlebar control is served by the `login_required` JSON endpoint
`global_search` (`/search/?q=…`). It returns permission-filtered, translated
results grouped by type. Result labels follow the viewer's language (resolved
with Dlux's own `get_current_language_code`: session preview → profile preference
→ session → config; the index is cached per language), so an Arabic UI returns
Arabic results and an Arabic query matches. The titlebar sends one search at a time: what is
typed while it runs is sent after its answer, the newest text alone. A search without an answer is given
up after 60 seconds, or after about five while a newer text waits.
The results are:

- **Pages** come from the global route discovery through the `search` profile,
  filtered by each route's inferred permissions. That profile accepts form pages,
  so an add page such as `chapter_add` is findable by name; id-bound pages
  (`chapter_edit`) are not, since a search result needs a URL that resolves
  without arguments.
- **Settings** are one result per System Settings step, each deep-linking to the
  same step-scoped dynamic modal the Options page uses (superuser-only). Selecting
  one dispatches `dlux:dynamic_modal:open` from `document.body` with
  `bubbles: true`; the modal helper listens on `document`, which also receives the
  element-dispatched events table row actions emit. Each settings result also
  carries a `fallback_url` pointing at the admin panel card
  (`#dlux-option-admin-panel`), used when the page has no dynamic-modal host so a
  click is never silently inert.
- **Options** are the Options-page user-preference cards (theme, language,
  accessibility, typography, densities, modal size, nav-bar mode, landing page,
  autofill), visible to every authenticated user, plus the cards apps register
  with [`register_card()`](#options-page-cards). Only cards the current
  configuration actually renders are indexed — a single-language install returns
  no Language result, a single-theme install no Theme result, and the same
  applies to `allow_user_home_url`, `allow_user_font_override`,
  `navbar.allow_user_mode_override`, and `sidebar.allow_user_density`.
- **Actions** are the Security and Devices sections of the Account page, Devices only for
  whoever [has that section](account-page.md). The pages of
  [the Options tabs](options-tabs.md) are found by the name of their tab and by words such as
  "profile", "application options" and "signature".
- **Data**, only when `search_config.include_data` is on **and** the request
  passes `?data=1`, searches the text fields of the project's real models (the
  activity-log model set plus User/Profile) and the [text of their files](ocr.md), gated by each
  model's `view` permission; scoped models are row-filtered automatically by
  `ScopedManager`. Fields that a model hides from the reader and fields whose names suggest secrets
  (password, token, hash, …) are skipped. A number also matches the primary key.

**Several words** are looked for one by one, as in
[the search of a list](search.md#the-search-at-the-top-of-the-page): each in the name, the group or the
keywords of a page, setting or action, and each in any field of a record. Every word goes by the
[Arabic spellings](developer-guide.md#tables-and-filter-pages), and a number is also compared with a
record's whole-number fields, but for those with `choices`. The names of the records that a record is
linked to are read too, in `exact` as well, as far as the person sees them
([Links](search.md#links-that-the-search-at-the-top-follows)). What the whole text finds comes first, then the
entry whose weakest word fits best, and records found through a link after those that hold the words
themselves. From three words on, a last group of type `near` holds what
misses one of them. Each item names it in `missing`. The group takes the room that full matches leave:
8 entries of a kind and 8 in all, 5 records of a model and 20 in all.

The request says the kind of search with `match=words` or `match=exact`. Without it the choice of the
person counts, else `DLUX_SEARCH_WORDS`. `exact` takes the text as it is, side by side and in one
field. The answer repeats it in `match`, and `note` holds the sentence about
[a limit](search.md#limits) that was applied. `run_search()` in `dlux.search` takes the same `match`; its
default is `"exact"`.

The component index is keyed on the sidebar cache version, which
`SystemSettings.refresh_cache()` bumps on save, so configuration changes take
effect at once. An Options result deep-links to `/sys/options/#dlux-option-<slug>`
and scrolls to the card. Under the tabbed Options layout the target card usually
sits in an inactive pane, so the deep link activates that pane before scrolling.
A `hashchange` handler re-runs the same logic, because selecting a second Options
result while already on the page changes only the hash and never reloads.

Data results come only from models the reader has `view` permission on, and only
rows the generic record reader would show them: the user directory's tiers, the
scope and the project's row filters
([Developer Guide](developer-guide.md#rows-that-belong-to-one-user)).

Three optional settings tune the data provider:

- `DLUX_SEARCH_DATA_MODELS` — an allowlist of `app_label.model` strings; when
  set, only these models are searched (otherwise the default heuristic set is
  used).
- `DLUX_SEARCH_DATA_LINKS` — `False`, or the links to follow for each model
  ([Links](search.md#links-that-the-search-at-the-top-follows)). `DLUX_SEARCH_DATA_MODELS` says nothing of
  links: it names what is found, not what a found record is linked to.
- `DLUX_SEARCH_DATA_URL_RESOLVER` — dotted path to a callable `obj → url` that
  produces the click-through URL for a data result. Without it, results link
  only when a `<model>_detail`, `<model>_update` or `<app_label>_<model>_detail`
  route exists, and are shown non-clickable otherwise.

## Search-and-add fields

A dropdown makes a reader scroll a register of hundreds; a free text box makes a
second "Acme Trading" the moment somebody types a space differently. A lookup
field (`DluxLookupField`) is the middle, and a form declares one field to get it:

```python
from dlux.forms import DluxLookupField

class InvoiceForm(forms.ModelForm):
    supplier = DluxLookupField(
        queryset=Party.objects.filter(kind='company', is_active=True),
        create={'kind': 'company', 'subtype': 'supplier'},
    )
```

That is the whole adoption. No companion fields, no `clean()`, no `save()`, no
template, no script.

**What is derived.** The queryset a `ModelChoiceField` already carries *is* the
search scope, so searching needs no configuration. Only `create` has to be
stated, because what a new row must be is not derivable from a queryset. Passing
the same mapping used to scope the queryset is usually right: it keeps a record
created here findable by the field that created it.

| `create` | Behaviour |
| --- | --- |
| omitted / `None` | **Search only** — the default. A name matching nothing is a validation error, and the control never offers to add. |
| `True` | Add a record carrying only the name. |
| `{...}` | Add a record carrying the name plus these values. |

Adding is opt-**in**: a field left as it comes searches a fixed list and nothing
else, which is what most fields want. On such a field a near miss is reported as
a suggestion — *"No entry called X. Did you mean Y?"* — and the consent box is
not rendered at all, because offering to add on a field that cannot add is a
dead end.

**What a typed name means**, in order — only the last is a new record:

1. an exact name (case- and space-insensitive) is *that* record, reused;
2. a name close to an existing one is refused, naming what it resembles;
3. anything else is new.

Case 2 is a question rather than a verdict, because two real bodies can have
near-identical names. The widget renders the suggestion as a one-click button
and a consent box beside it; a submit carrying that consent goes ahead. Consent
never duplicates an *exact* name — it answers "is this a typo?", not "make me a
second copy".

**Arabic.** Names are folded before comparison — hamzated alef to alef, `ة` to
`ه`, `ى` to `ي`, tatweel and harakat dropped — so the ways the script writes one
letter do not read as typos. `شركه النور` *is* `شركة النور`: reused exactly,
nothing to confirm. Latin text contains none of these, so other alphabets are
unaffected.

**Tuning.** The defaults lean towards catching typos, which is the right trade
when a false positive costs one click and a false negative costs a duplicate. A
register of part numbers or postcodes will want its own values.

| Argument | Default | Purpose |
| --- | --- | --- |
| `create` | `None` | What a new record must be, or search-only. |
| `search_field` | `'name'` | The attribute searched and written. |
| `near_ratio` | `0.90` | How alike two names must be to be treated as a typo. |
| `boilerplate_share` | `0.15` | A word on this share of the register stops distinguishing anything in it. |

**How it posts.** One field name carries both: a key when a row was picked, the
typed name otherwise, so tests and API callers can post either. `<name>__typed`
and `<name>__confirm` ride alongside and belong to the widget — a form never
declares them. Matching runs on the server, so a form posted without the script
resolves identically; the script only ranks the rows as you type.

**Notifications.** A record the field adds is logged like any other create, but
does not flash at the actor: adding it was a side effect of saving the form, not
a second act, and automatic CRUD would otherwise announce it as one. The parent
object's own banner is unaffected.

**Why a name that matched nothing is unsaved.** The field returns an *unsaved*
instance, and `dlux.patches` writes it immediately before the form's own object.
Validating a form must never write, or a form failing a later rule leaves a
record behind.

## Picture fields

A plain `ImageField` or `FileField` stores what it is given: a phone's photo with the place
it was taken, often on its side and several megabytes large. A form can ask for clean
pictures:

```python
from dlux.forms import apply_picture_field, build_file_field

class PersonForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = ['name', 'photo']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['photo'].label = 'Photo'
        apply_picture_field(self, 'photo', max_edge=1600)
```

The stored picture is upright, at most `max_edge` pixels long (default `1600`, `0` shrinks
nothing) and without the place, the camera and other hidden data. It keeps its format, as
[managed images](managed-assets.md#uploaded-pictures-are-cleaned) do. The field gets the
[file card](file-field.md) with the picture on it, and the browser shrinks a large JPEG before sending it.
Place it with `build_file_field('photo')`.

- Call it in `__init__`, and after `apply_document_file_fields()` when the form uses both.
  The card reads the field's label when it is drawn.
- A `DluxFileInput` the form already has, a subclass of its own too, stays with its label,
  its `accept` and its Scan button. Any other widget is replaced.
- JPEG, PNG, WebP, GIF and ICO files can be cleaned, within the
  [limits of managed images](managed-assets.md#uploaded-pictures-are-cleaned). Another
  picture, such as TIFF, HEIC or a camera's raw file, is refused, because what it hides
  cannot be taken out.
- The field's validators and `clean_photo()` see the cleaned picture, which may be larger than
  the file somebody chose. The size of that file is `uploaded_size` on it.
- It is for a field that takes one file. A widget for several is refused when the form is
  built.
- On a `FileField` that also takes other files, a PDF for example, a picture is recognised by
  its name or its content. Everything else is stored as it came, a video or a PDF with the
  data it holds.
- A picture that is already stored is not touched by a save that brings no new one, nor when
  the field is `disabled`.
- For a form without a model, declare `dlux.forms.PictureField(max_edge=1600)`.
- `DluxFileInput(picture_edge=1600)` alone only shows the picture and shrinks it in the
  browser. It cleans nothing.

A form DjangoLux makes for a model (the record windows, a section without a form of its
own) stores an `ImageField` as it came. It looks at the file the same careful way first and
refuses one that cannot be read; formats beyond JPEG, PNG, WebP, GIF, ICO, AVIF, BMP, JPEG
2000, PSD and TIFF are not taken. A field class of your own is left alone.

For a picture that several records share, use
[`ManagedAssetField`](managed-assets.md#using-an-asset-field-in-a-project) instead: it cleans
by itself.

### Keeping the original

When the upload itself has to be kept, name a second field for it:

```python
from dlux.models import original_picture_upload_to

class Person(ScopedModel):
    photo = models.ImageField(upload_to='people/', blank=True)
    photo_original = models.FileField(upload_to=original_picture_upload_to, blank=True)
```

```python
apply_picture_field(self, 'photo', original='photo_original')
```

`photo_original` then holds the file as it came, and is set and cleared together with `photo`.
A replaced file stays on disk. Leave `photo_original` out of the form's `fields`. The
browser sends the photo unshrunk.

`original_picture_upload_to` writes to `dlux/assets/private/originals/`, which `/media/`
refuses to everyone, so only a view of the project can hand the file out. `fetch_file()`
includes it only when it is asked for by name (`file_type='photo_original'`), and the
automatic table, the generic record details and the reports archive leave it out. A backup
holds it, or a restore would lose it.

Another folder has to be given as text and listed in `DLUX_APP_ONLY_MEDIA`, or the form
refuses it when it is built: what a function of your own answers is not known at that point.
Those helpers know only the built-in folder, so they include files from another one.
A folder outside `MEDIA_ROOT` is accepted as it is: who may read it is for the project to
settle.

## Inspector Shell

Use the Dlux inspector shell for builder-style editors that need a selected
object, a contextual action row, and a compact field grid. Include
`dlux/helpers/inspector/css/main.css` and `dlux/helpers/inspector/js/main.js`,
then create it with `window.DluxInspectorShell.create(container, { adapter })`.
Both files are part of the on-demand `settings` bundle rather than every page, so
outside a settings form load them yourself or mark the container
`data-dlux-assets="settings"` ([On-demand assets](#on-demand-assets)).
The Nav Bar, Sidebar and Ribbon builders run on it, as do the table-column
builder and the weather settings.

The adapter owns meaning and persistence. It may provide `getSelection()`,
`getTitle()`, `getSubtitle()`, `getBadge()`, `getActions()`, `getFields()`,
`clearSelection()`, and `commit()`. Actions render in the order returned by the
adapter; the shell adds a pinned Clear selection action by default. Field specs
cover `text`, `url`, `number`, `email`, `textarea`, `select`, `toggle`,
`localized-text`, and `custom`. Use `custom` for controls that already own their
own markup, such as the shared icon picker.

An action may be `type: 'toggle'`, rendered as a switch in the action row and
reporting the value it now holds to `onChange`. Use it for per-entry on/off state
that belongs beside the actions rather than among the fields.

The editor panel carries the selection's header and fields only, so it is hidden
whenever nothing is selected. An adapter that offers an action with no selection
therefore renders an action row alone, not an empty card.

Fields flex into the row they are given: they share the available width evenly
and wrap once each would fall below `--dlux-inspector-field-min` (12rem). Set that
custom property on the host to change where they wrap; `fullWidth` fields and
`textarea`/`localized-text` still span the whole row.

Rendering is never persistence. `render()` may be called after selecting an item
without making the settings form dirty. Mutations should happen in action or
field callbacks, and persistence should happen through `commitOn`, by returning
`{ commit: true }`, or by calling the adapter's `commit()` from the shell event
flow. That separation is required for System Settings exit guards. A builder that
rewrites a hidden System Settings field calls
`window.DluxSetupPreview.applySystemSettingsPreview(form)`, which schedules a
re-render of the draft page behind the Options modal (see
[Unsaved previews](system-configuration.md#unsaved-previews)).

### Popover presentation

The default presentation is inline. Pass `presentation: 'popover'` when the
field editor should float over the builder instead of reserving form height; the
action row stays inline and the selected editor panel becomes an anchored
popover spanning the host's width. `actionsPlacement: 'panel'` moves the action
row inside the popover, above the fields.

Give a popover an anchor. `getAnchor()` returns the element the panel belongs to
— usually the selected row — and the shell places the panel just below it, or
just above it when there is no room below, never over it. The panel follows the
anchor on scroll and resize, and hides itself while the anchor is scrolled out of
view. Without an anchor the panel falls back to hanging off the bottom of the
shell host, which pins it to the top of the builder where it covers the first rows
of whatever sits below.

The panel is a popover, and a layer a field opens over it — an icon picker's
dropdown — is another. That layer floats outside the panel and is not confined by
it: it is not measured into the panel's placement, and it is never clipped or
resized to fit. The panel is correspondingly never given a height cap, because a
capped panel scrolls and a scrolling panel clips exactly that layer; when it is
too tall for either side it takes the roomier one and is nudged inside the visible
band whole. A panel higher than the band itself stays under its anchor and is scrolled
with the content, so that its end can be reached; when it shrinks and fits again, the
anchor is scrolled back into view and the panel stays in sight. A panel whose anchor is
scrolled away goes out of sight with it. With `staysInUse: true` one that somebody has pressed
or typed in stays where it is and is scrolled with the content: for a long
popover with a list of its own, as the one of a table's columns. Placement measures the panel's own box, never its `scrollHeight` — an
out-of-flow layer inflates a scroll container's overflow without being part of it.

Room is measured inside whatever actually clips the panel — every scrolling or
`overflow: hidden` ancestor, intersected with the viewport — not the viewport
alone. In a dynamic modal (`.modal-dialog-scrollable` gives the body
`overflow-y: auto` and the content `overflow: hidden`) there is usually screen
below the modal but none inside it; measuring the viewport would put the panel
past the modal's edge, clipped out of sight and lengthening the modal's scroll
area. When the panel fits on neither side it caps its height to the roomier one
and scrolls its own content, so it degrades to cramped rather than invisible.

`dismissOnOutsideClick: true` clears the selection when a click lands outside the
shell. Pass `dismissIgnoreSelector` for the elements that *change* the selection
(the rows themselves): the handler runs in the capture phase, before the host's
own click handler, so an ignored click re-anchors the panel instead of dismissing
it.

### Builders on the shell

The **Sidebar** and **Nav Bar** builders stand on [`DluxTreeBuilder`](tree-builder.md), which
owns the shell: the panel is a popover over the tree alone, anchored to the row it edits, with
the entry's buttons above its fields, so the list of what can be added stays in reach. Pressing
another row moves the panel there, pressing the same row or elsewhere closes it. Choosing an
entry only draws; adding, moving, removing, renaming or changing an icon or address writes the
hidden field. A group with no name in any language reads as "Untitled group" in the tree and in
the head of the panel; its generated id is not a name.

The **Ribbon** builder has no toolbar to hang actions off: a tab pill belongs to a
strip, and a strip belongs to a page, so a single row of actions at the top of the
builder would have nothing to act on. It passes `actionsPlacement: 'panel'`, so
the popover carries Restore and Remove for the strip that owns the selected entry,
a `type: 'toggle'` action for whether the tab is shown, and the pinned Clear
selection above the fields. Selecting a tab gives labels and an icon; selecting a
custom button gives labels, icon and destination; selecting a strip caption gives
the action row alone, which is how a strip whose split produces no tabs can still
be removed.

### Fields that builders share

`window.DluxInspectorFields` (`dlux/helpers/inspector/js/fields.js`, in the same bundle) makes the
field specs that every builder has:

```js
const { names, icon } = DluxInspectorFields;
names({ languages, labels: node.labels, placeholder, onChange: (labels) => { … } });

const picker = icon({ picker, holder, value, fallback: 'bi-link-45deg', signal });
picker.field('icon', node.icon, (next) => { … });
```

- `names()` returns one text field per language of `languages` (`{ code: { name } }`). `onChange`
  gets `{ code: name }` with the names that are filled in; the given `labels` stay as they are.
- `icon()` lends out the page's one icon picker: `picker` and `holder` are its field and the hidden
  box it waits in, `value` the hidden input it writes to. `fallback` is what an emptied box stands
  for; without it, empty stays empty.

### Icon pickers in a builder

The entry icon uses the shared Dlux icon picker rather than a builder-local grid.
Because that picker is a server-rendered component, the template renders it once
into a hidden `data-builder-icon-picker-holder` and the inspector's `custom` field
borrows the node, returning it to the holder on the next render — the same node
throughout, so the picker keeps its bindings.

Builders borrow `dlux/helpers/icon_picker.html` in its collapsed (`inline=False`)
form rather than rendering a grid inline. The grid is ~600 buttons; an always-open
copy would rebuild all of them on every render of the inspector and fill the
popover instead of dropping over it. The shared field builds them only while open.
It reports a pick by writing to the form field its `field_name` names, so the
borrowing builder must render a hidden input carrying that name — without one the
pick updates the picker and reaches nothing else. Mark that input
`data-dlux-unsaved-ignore`: it holds the *selected* entry's icon, so selecting an
entry rewrites it, and the [unsaved-changes guard](#unsaved-changes-guard) would
otherwise read inspecting an entry as an edit.

Pass `allow_empty=True` where "no icon" is a real answer — a ribbon tab with no
override keeps the icon its page already supplies. Without it an emptied box and
Reset both write the default back, so an icon cannot be removed at all.

The grid drops below the field, or rises above it when the room below runs out,
measured against the box that actually clips it rather than the viewport — inside
a scrollable modal there is usually screen below the modal and none inside it.

## Sortable lists

`DluxSortable` puts the entries of a list in order, or moves them between lists, with
the mouse, a pen, a finger and the keyboard. It moves the element on the page and says
what changed; your code owns the data and saves it. It is the `sortable` bundle
([On-demand assets](#on-demand-assets)), so a page without such a list does not load it.

A simple list needs markup only. It starts when it is on the page or arrives later, and
ends when it leaves:

```html
<ul data-dlux-sortable="y">
  <li data-dlux-sortable-item="{{ step.pk }}" data-dlux-sortable-label="{{ step.name }}">
    <button type="button" data-dlux-sortable-handle aria-label="{{ DLUX_STRINGS.sidebar_reorder }}: {{ step.name }}">
      <i class="bi bi-grip-vertical" aria-hidden="true"></i>
    </button>
    {{ step.name }}
  </li>
</ul>
```

```js
document.addEventListener('dlux:sorted', ({ detail }) => save(detail.order));
```

The event comes once for each move, on the list that the entry is in afterwards. After a
move between two lists `detail.fromOrder` holds the keys that are left in the other one.

| On the list | Meaning |
| --- | --- |
| `data-dlux-sortable` | The direction: `y` (a column), `x` (a row) or `grid` |
| `data-dlux-sortable-group` | Lists with the same group exchange entries |
| `data-dlux-sortable-name` | What the list is called when a move is read out; without it, its `aria-label` |
| `data-dlux-sortable-whole` | The whole entry is the handle |
| `data-dlux-sortable-disabled` | Nothing in it moves, nothing leaves it and nothing comes in |
| `data-dlux-sortable-save="<address>"` | A new order waits for "Save order" and is then sent to this address ([Save order](#save-order)) |

| In the list | Meaning |
| --- | --- |
| `data-dlux-sortable-item="<key>"` | An entry. Its key is unique within the group |
| `data-dlux-sortable-handle` | Its handle, a real `<button type="button">` with a name of its own |
| `data-dlux-sortable-label` | The name of the entry; without it, its `aria-label` or its text |
| `data-dlux-sortable-locked` | On an entry: it cannot be taken, though others may pass it. Its handle and its buttons get `aria-disabled` |
| `data-dlux-sortable-move="previous"`, `"next"` | On a button in an entry: moves it one place |
| `data-dlux-sortable-open` | On a button with `aria-expanded`, in a list: a drag that rests on it while it is `false` clicks it, so a closed group opens; so do Page Up and Page Down with `aria-controls` |

### Starting a list from a script

```js
DluxAssets.load('sortable').then(() => {
  const sortable = DluxSortable.create(list, {
    items: '.row',
    handle: '.grip',
    key: 'data-id',
    axis: 'y',
    onChange: ({ order }) => save(order),
  });
});
```

| Option | Meaning |
| --- | --- |
| `items` | Selector of the entries; `[data-dlux-sortable-item]` by default. In a group it has to match the entries of the other lists too |
| `handle` | Selector of the handle. Without it the whole entry is the handle |
| `hold` | `true` when a finger has to hold the handle for a moment, as it does an entry without one: for a wide handle in a list that is scrolled by finger. A selector limits this to the part of the handle it matches |
| `unordered` | `true` for a list that entries are only taken from and put back into, such as a list of what can be added: nothing changes place in it, a drop on it shows no line, and the keys neither move its entries nor bring one in |
| `key` | The attribute with the key, or a function that gets the entry; `data-dlux-sortable-item` by default |
| `axis` | `y` (default), `x` or `grid` |
| `group` | Name of the group of lists that exchange entries |
| `canDrop({ key, item, from, to, index })` | Return `false` to refuse a place. `from` and `to` are the elements of the lists, `index` the place in `to` without the entry |
| `onChange(change)` | Called after a move, never for a drag that changed nothing |
| `labels` | `item`: a function that gives the name of an entry; `list`: the name of the list; `hint`, `moved`, `movedList` and `cancelled`: texts in place of the usual ones, with `{name}`, `{position}`, `{total}` and `{list}` |
| `disabled` | `true`, or a function that gets the entry and returns `true` when it may not move |
| `save` | The address that saves the order when the person asks for it ([Save order](#save-order)) |

`onChange` and the `detail` of `dlux:sorted` hold `key`, `item`, `from`, `to`,
`fromIndex`, `index`, `order` (the keys of `to`), `fromOrder` (the keys of `from`) and
`source`: `pointer`, `keyboard`, `button` or `api`. In a move between two lists both are
asked and told; a function that the two share is called once.

| Method | Meaning |
| --- | --- |
| `move(key, index, toList)` | Move an entry as a drag does, with its report; `true` when it moved |
| `order()`, `order(keys)` | The keys in order. With keys, put them in that order first, without a report: a stored order, or the old one after a save failed. A key from another list of the group is fetched from there |
| `refresh()` | Read `disabled` again, also after `data-dlux-sortable-locked` or `data-dlux-sortable-disabled` changed on the page. New entries are noticed without it |
| `destroy()` | End it; the entries stay as they are |

`DluxSortable.get(list)` returns the same methods for a list that has already started,
also one started by its markup. Keys may be given as numbers; the keys in a report are the
text of the attribute, or what your `key` function returns.
`DluxSortable.say(element, message)` reads a message out the way a move is, for what your
code does with the list itself.

### What a person can do

- **Mouse:** drag the handle, or the entry when it has none. A line shows the place and a label follows the
  pointer. An entry goes before or after another by the half under the pointer, in the
  reading direction. Over a list that `canDrop` closes to it, the list around that one takes
  it, so a folder can go before or after another folder.
- **Finger and pen:** drag the handle at once, or hold an entry without a handle (or with `hold`) for a moment;
  a quick slide scrolls as usual.
- **Near an edge** the scroll box around the list scrolls by itself, then the one
  around that. In a dialog nothing outside it scrolls.
- **Escape** or an interrupted touch puts everything back and leaves the dialog open.
- **Keyboard,** on the handle: the arrow keys move one place, Home and End to the ends,
  Page Up and Page Down to the list before or after in the group. A closed group on the way
  that can take the entry opens for it, when its button carries `data-dlux-sortable-open` and
  `aria-controls`. Left and Right follow the reading direction.
- A live region reads the new position, and the name of the list in a group. It also says
  when a drag was cancelled, `canDrop` refused the place or no other list takes the entry.

Handles matter on a phone and for the keyboard: use one wherever an entry holds fields
or buttons. Without handles an entry that cannot take the focus gets a `tabindex`.

The list may be drawn again at any time, from `onChange` or in the middle of a drag:
entries are known by their key, so the drag goes on and the focus returns to the same
entry, without scrolling the page to it. An empty list needs some height to be reached.

### Save order

A list whose order other people see, such as the cards of a public page, should not change by
an accidental drag. With `data-dlux-sortable-save` nothing is sent while entries are moved. A
bar with **Save order** and **Cancel** appears under the list, stays in view while the page
scrolls, and goes when the order is saved, put back or moved back by hand:

```python
class Service(models.Model):
    dlux_order_field = "position"

    position = models.PositiveIntegerField(default=0, db_index=True)
```

```html
<div data-dlux-sortable="grid"
     {% if perms.catalog.change_service %}data-dlux-sortable-save="{% url 'dlux_save_order' 'catalog' 'service' %}"{% endif %}>
  {% for service in services %}
  <article data-dlux-sortable-item="{{ service.pk }}" data-dlux-sortable-label="{{ service.name }}">
    {% if perms.catalog.change_service %}<button type="button" data-dlux-sortable-handle aria-label="{{ DLUX_STRINGS.sidebar_reorder }}: {{ service.name }}">…</button>{% endif %}
    {{ service.name }}
  </article>
  {% endfor %}
</div>
```

The page shows the records by that field (`order_by("position", …)`); no script and no view of
its own is needed.

- **Cancel** puts the entries back and the focus on the handle that was used last.
- **A refused or unanswered save** keeps the new order on the page and says why in the bar.
  Whoever was signed out can sign in again in another tab and then save here.
- **Leaving** with an unsaved order asks with the window of the
  [unsaved-changes guard](#unsaved-changes-guard): Save, Discard or Go back. That holds for
  links, filters and Back where pages switch in place, and for closing the window that the list is in. For a
  reload, a closed tab or a form that posts, the browser asks. Whoever chose "Don't ask again"
  there is not asked here either, and the order is discarded.
- **The same page shown again**, after a save in a window for example, takes the unsaved order over.
  If somebody else saved another order meanwhile, the bar says so before it is overwritten.
- The list exchanges no entries with others: `data-dlux-sortable-group` has no effect on it.

#### The address for a model

`dlux_save_order` (`/sys/api/order/<app>/<model>/`) takes a `POST` for a model that names its
order field, an `IntegerField` of any size. `"-position"` says that the highest number comes first.
For any other model it answers `404`; `manage.py check` reports a name that is no such field
(`dlux.E601`). It asks for:

- the change permission of the model, for a section the permission to manage sections, and the
  permission of the order field if [`dlux_field_permissions`](developer-guide.md#fields-that-need-a-permission) names it;
- records that the person may read: scope and the project's
  [row filters](reference.md#row-filters). One record outside them, or a deleted one, refuses the whole order.

The records that are on the page exchange their numbers, and no other record is written, so a filtered
list or one page of a longer list can be put in order. Only where some of the records on the page have
equal or empty numbers, as in a table that nobody has ordered yet, do the records around them that the
person may see get different numbers too, in the sequence they had. Records that the person may not see
are never written.

Where each parent has an order of its own, such as the photos of a product, name the link to the parent:

```python
class Photo(models.Model):
    dlux_order_field = "position"
    dlux_order_within = "product"
```

Then only the photos of that product can get other numbers, and a list with those of several products is
refused with `400`. Without it, the first order of one product's photos also gives different numbers to
the photos of the other products, which keep their sequence. `manage.py check` reports a name that is no
column of the model (`dlux.E602`).

If somebody else saved another order of these records meanwhile, nothing is written and the bar says so.
Cancel then shows the other order, and Save order puts one's own in its place.

A window that saves one of the records at that moment leaves it where the new order put it, unless the
place itself was changed in the window
([what one save holds](developer-guide.md#saves-at-the-same-moment)).

A save that changed something is one `UPDATE` entry of the model in the activity log, with the keys
in their new order. It writes the numbers alone: no `save()`, no `post_save` and no new
`updated_at`. Django accepts 1,000 fields in one request, so a list of more than 999 entries needs a
higher `DATA_UPLOAD_MAX_NUMBER_FIELDS`.

#### An address of your own

`data-dlux-sortable-save` may name any address of the site. It gets a `POST` with the CSRF token in
`X-CSRFToken` and two form fields: `order`, once per entry (`request.POST.getlist("order")`), and
`before`, the sequence before the first move as a JSON list. Check the permission and the records
there. The order counts as saved when the answer has a status from 200 to 299, unless it is an HTML page, was
reached by a redirect or says `{"success": false}`. A `message` in the JSON is shown in the bar.
With status `409` an `order` in it is what the list goes back to on Cancel. After a `403` without a
`message` or `{"success": false}` the page's CSRF token is fetched again and the `POST` is sent once
more, because a new sign-in replaces the token.

#### From a script

`DluxSortable.create(list, { save: address })` does the same; the entries can be moved once the bundle
`sortable_save` is there. `onChange` and `dlux:sorted` still come with
each move. `dlux:order-saved` and `dlux:order-cancelled` come on the list afterwards, with the keys in
`detail.order`. `order(keys)` gives the list a stored order, so nothing waits after it.
`destroy()` takes the bar away and leaves the entries where they are.

## Tables, filters, and row actions

Prefer `DluxTable` for handwritten tables. It supplies the standard responsive
shell, density handling, pagination, empty state, and row-action contract.
`Table.Meta` can:

- opt out with `dlux_table = False`;
- force density with `dlux_density`;
- set `dlux_per_page` (with a single `dlux_per_page_options` value the footer
  shows no page-size picker);
- disable actions with `dlux_actions = False`;
- have the page loaded after a modal save, instead of redrawing the table in place,
  with `dlux_refresh_in_place = False` (see
  [Showing a save on the page](#showing-a-save-on-the-page));
- drop the footer toolbar with `dlux_show_footer = False`, which also stops
  pagination, so every row renders.

New list pages should use the [Ribbon](ribbon.md) (`{% dlux_ribbon %}`), which
derives the filter band from the FilterSet and is configurable by the
administrator. `setup_filter_helper()` remains for pages not yet migrated;
`advanced_filter_helper()` is removed (see
[Deprecation Countdown](deprecation-countdown.md#advanced_filter_helper)).

Render filters with `{% crispy filter.form %}`, not `{{ filter.form|crispy }}`:
the filter form helper owns the form tag, action controls, advanced-collapse
markup, and autosubmit data attributes. Use `setup_filter_helper()` for a plain
filter bar.

#### The name of a filter

The name of a filter stands inside its field, in a plain filter bar and in the ribbon alike. It is
large while the field is empty and small at the top of the field once it has a value or the focus,
so "Open" or "2025" never stands there without a name. The field keeps its size in every form
density, and no script takes part in it.

| Filter | What it shows |
| --- | --- |
| Text, number, date | The name. A `placeholder` of your own is a hint beside it, shown while the field has the focus; without a label it is the name |
| Drop-down, yes or no | The name while nothing is chosen. The empty entry of the opened list reads "All" (`filter_all`) and filters nothing |
| Drop-down with an "All" of your own, a real choice with a value | Your "All" stays as it is; the empty entry carries the name |
| Two boxes for a range, and a pair `<name>__gte` / `<name>__lte` | The name with "From" and "To", for numbers with "Least" and "Most" |
| Several choices, check boxes, radio buttons | A frame like a field, the name small on its first line. An empty radio button without a text of your own reads "All" |
| Several controls in one widget, like Django's `SelectDateWidget` | The same frame, with the controls in it |
| One check box | The name beside the box, in a field that is pressed as a whole |
| `keyword`, `q`, `search` | The placeholder of the search, and no label |

`setup_filter_helper()` and `build_ribbon()` find the name (see
[Ribbon](ribbon.md#what-is-derived-and-how)) and draw each filter with
`dlux/forms/filter_field.html`. The form itself says the name as the placeholder or the first
option of the control, so a template that draws `{{ filter.form.status }}` by itself still shows it.
A widget with a template of its own is drawn as it is. `setup_filter_helper(…, inline_labels=False)`
gives the usual labels above the fields, and forms for records always have those.

The visible name is a `label` tied to its control. A screen reader takes the name from the control's
`aria-label`, because a list in a window may repeat the ids of the list under it.

The Clear control reflects filter state, not table presentation state. `page`,
`per_page`, and `sort` never activate it.

The advanced panel's open/closed state persists per list page in `localStorage`
(`dluxFilterAdvanced:<path>#<advanced_target>`), so paginating or re-applying a
filter does not collapse a panel the user opened. The filter script still expands
the panel server-side whenever an advanced field holds a value; that takes
precedence over a stored collapsed state, so an active filter is never hidden.
Persistence rides on `filter_assets_scripts.html`, which `dlux/list_base.html`
already includes — a template that renders a filter bar without those assets
keeps the server-side behaviour only.

The global Layout setting selects context-menu, actions-column, or both row action
triggers. Custom tables should continue to provide `data-dlux-actions`; the column
trigger reuses that same payload.

### Row actions

![The context menu of a row with View and Edit](images/row-menu.webp)

A row action is a dictionary: a `label`, an `icon`, and a `type` that says what a
click does.

| `type` | Needs | What a click does |
| --- | --- | --- |
| `event` | `event` | Dispatches that event on the row; it bubbles, with `detail.originalTarget`, `detail.action` and `detail.data` |
| `url` | `url` | Opens the address with a GET, in a new tab with `"target": "_blank"` |
| `link` | `url` | The same as `url` |
| `form` | `url` | Sends a POST with the page's CSRF token and the `data` pairs as fields; never a GET |
| `divider` | | Draws a separator |

`"confirm": "…"` asks first, for `url`, `link` and `form`. An action without a type,
or with another one, opens its `url` or else dispatches its `event`; another type also
logs a console warning, and so does an action with nothing to run. The first action
with `"dblclick": True` also runs on a double click of the row, exactly as from the
menu.

Use `form` for anything that changes data, and check the permission in the view:
`permission` and `permissions` only hide the entry. They work for the actions a
table returns from `get_dlux_row_actions()`; a table that writes `data-dlux-actions`
itself filters its list with `filter_context_actions()`.

## Download helpers

Use `fetch_file()` for controlled file downloads and `fetch_excel()` for XLSX
exports. They keep request handling, feedback, and activity logging aligned with
the platform. Do not implement a second browser download flow when these helpers
fit the operation. `fetch_excel()` writes every string as a text cell, so a stored
value such as `=HYPERLINK(...)` is never a formula; a project that builds its own
workbook appends rows with `dlux.utils.spreadsheets.append_text_safe_row()`.

For the list itself no helper is needed: an administrator, or two lines in the table's `Meta`,
switch on [a Download button](list-downloads.md) with Excel and the files.

Both take the table of a list as well as records, and then follow the order and the page on
screen: see [Downloads](table-sorting.md#downloads).

## Notifications

Dlux notifications replace Django message storage for Dlux-owned notices with a
durable event pipeline. The public API:

```python
from dlux.notifications import notify

notify("Invoice approved.")
notify.success("Saved.")
notify.error("Could not delete record.", obj=record)
notify("Backup completed.", action="backup_complete", target_url="/sys/backup/")
notify.success(message_key="msg_password_changed")
notify.error("Export failed.", event_key=f"export:{job.pk}:failed")
```

Optional routing stays compact:

```python
notify(
    "Payroll batch exported.",
    obj=batch,
    action="export",
    category="reports",
    to="watchers",
    email=True,
)
```

For language-aware Dlux-owned notices, pass `message_key` and optional `title_key`
values from `DLUX_STRINGS`. The stored `DluxNotification.message` remains a fallback
for history/email, while flash notices, the titlebar drawer, and
`/sys/api/notifications/` resolve keyed text in the active request language at render
time. Legacy rows without metadata also rerender when the stored text exactly matches
a known Dlux/app/project translation value; interpolated and free-form messages remain
stored text.

The small line under a notification names what it is about: the record's kind, or
the category when there is no record, and the action. `category` and `action` are
codes that rules match, so give your own a name with the strings
`notification_category_<category>` and `action_<action>`. A code without a name is
left out; a category or action written as plain words is shown as it is. The list
endpoint returns the line as `origin`.

Data model:

- `DluxNotification(ScopedModel)`: durable event content, level, category,
  source/action, source model/object metadata, target URL, request path, unique
  optional `event_key`, per-event badge eligibility, metadata, audience type, and
  expiry.
- `DluxNotificationState`: per-user read/dismiss/email state for each delivered notification.
- `DluxNotificationRule(ScopedModel)`: JSON match/delivery rules for
  persist/flash/badge/email/recipient routing and deliberate actor inclusion.
- `DluxNotificationWatch(ScopedModel)`: model-level watches per user/scope;
  object-level watches are not supported.

Automatic behavior:

- `ScopedModel` create/update/delete events are notification-capable by default unless
  the model sets `dlux_notify = False`. Successful automatic CRUD excludes the actor
  from durable delivery; configured create/delete flash feedback remains request-local
  and does not create an unread state or sidebar badge.
- Durable automatic CRUD routes to model watchers plus users returned by the object's
  `dlux_notification_recipients()` hook. Dlux requires active users, matching scope,
  the model's view permission, and any row-level `dlux_notification_visible_to()`
  check before creating recipient state. Permission makes a user eligible; it does not
  subscribe every permission holder.
- Updates use the activity-log diff payload, including existing sensitive-field
  masking, and default to quiet persisted summaries for recipients rather than actor
  flash.
- Generic modal/context-menu CRUD attaches route/surface metadata before the signal
  pipeline emits the event.
- Activity logs remain the audit source; notifications are user-facing delivery
  records, so an automatic event with no eligible recipient leaves no orphan
  notification row.
- Automatic CRUD uses `crud:activity:<pk>` as its durable event key. Other
  retryable/asynchronous callers should pass their own stable `event_key`; the
  database unique constraint is the idempotency boundary. A two-second cache
  guard also drops an event identical to the previous one: same actor, level,
  source, action, object, text, metadata and `event_key`. It does not look at the
  recipients, so give events that differ only by recipient a per-recipient
  `event_key`.

Model tuning:

```python
class Invoice(ScopedModel):
    dlux_notify = {
        "watchable": True,
        "update": "summary",
        "flash": ["create", "delete"],
        "view_permission": "billing.view_invoice",
    }

    def dlux_notification_recipients(self, *, action, actor):
        return [self.owner, self.approver]

    def dlux_notification_visible_to(self, *, user, action, actor):
        return user in {self.owner, self.approver}


class TempCalculation(ScopedModel):
    dlux_notify = False
```

The standard `app_label.view_model` permission is required unless `view_permission`
names another permission. `dlux_notification_visible_to()` is an additional row-level
restriction, not a permission grant. A delivery rule may set `to` from `actor`,
`watchers`, `related`, `staff`, `users`, and `broadcast`; automatic sources still
remove the actor unless that rule explicitly sets `include_actor: true`.

`any_scope=True` with `recipients=[…]` delivers to the people named whatever their scope.
Use it only for a notice about their own account. With `obj`, the view permission and
`dlux_notification_visible_to()` still count.

System Settings store `notification_config` with:

- `enabled`: top-level master gate (default on), edited in the **Notifications** setup
  step. When off, `emit_notification_event()`, `get_flash_notifications()`, and
  `get_notification_context()` short-circuit, suppressing flash notices, the titlebar
  drawer/badge, emails, automatic CRUD notifications, and `notify(...)` — the same
  enable/disable pattern as the sidebar and nav bar.
- `flash`: `enabled`, `position`, `size`, `text_size`, `style`, `timeout_ms`, `max_visible`.
  `style` is the ribbon's three looks: `panel` (default, a raised notice),
  `accent` (adds a coloured edge in the notice's tone) or `flat` (no shadow, a thin
  border). `messages.html` sets it on the container as `data-dlux-flash-style`; a
  project template without it shows Panel.
- `drawer`: `enabled`, `badge_enabled`, `preview_limit`
- `bridge.django_messages_enabled`: optional compatibility bridge for host-project Django messages
- `email.enabled/default`: `enabled` is the master gate for notification email. It is
  turned on only while Dlux email delivery is configured, and saving Email Service
  without a working connection turns it off;
  `default` emails eligible persisted notifications only after that gate is on
- `retention.default_expiry_days`
- `automatic.scoped_model_crud`: master switch for automatic `ScopedModel` CRUD notification sources
- `automatic.create/delete`: per-action gates under the automatic CRUD source
- `automatic.update`: `off`, `summary`, or `full`; `summary` sends one line that names the
  record; `full` also lists every changed field with its old and new value when the
  notice is opened, without the fields hidden from its reader (`changes` in the
  serialized notice)
- `automatic.actor_flash_actions/watchable`: actor flash defaults and model-watch support
- `automatic.include_actor`: defaults to `false`; rules or model policy must
  deliberately opt successful automatic CRUD into durable self-notification

The separate `sidebar_config.show_notification_badges` flag controls whether
model-backed entries of the sidebar and the [bottom bar](bottom-bar.md) use each notification's existing
`source_model_key` to show per-section unread counters. It is independent from
`notification_config.drawer.badge_enabled`; the global notifications master
switch still disables both. Sidebar groups aggregate unique child model keys,
counts are scoped to the current user's undismissed/unexpired notification
states whose event has `badge_enabled=True`; a `badge: false` delivery rule keeps
the item in the drawer without increasing titlebar/sidebar counts. The notification
list API returns the same mapping as
`section_counts` for live updates.

Test trigger, available only with `DEBUG`:

- `/sys/debug/notifications/` creates test notifications for the current
  superuser/global-staff user when `settings.DEBUG` is true; outside DEBUG it returns
  404.
- Query examples: `?level=success`, `?level=all`, `?persist=0`, `?flash=0`, `?next=/sys/options/`.

The drawer routes are listed in the [Reference](reference.md#notifications).

## Activity logging

For a project action outside the automatic CRUD signals, call:

```python
from dlux import log_activity

log_activity("APPROVE", invoice, details={"source": "billing"})
```

The helper resolves the request actor, scope, IP, user agent, model metadata, and
active logging policy. It returns `None` when policy disables the event. Use
`category="user"` for business actions that belong in reports. Name a new action
for readers with the string `action_<name>`
([Activity logging](reference.md#activity-logging-log_config)).

## Tutorials and client behavior

DjangoLux uses Driver.js for path-aware tours. The tour and Driver.js load on the
first click of a tour button (`#start-tour` or `[data-dlux-start-tour]`), which
then calls `window.DluxTutorial.start()`. Add project steps through
`window.get_custom_tutorial_steps(path)` from
`templates/dlux/includes/custom_scripts.html`; the tour reads it when it starts.
Return steps only for rendered, permitted controls; an invisible selector is not
a valid tutorial target.

For loading buttons, file inputs, icon pickers, toggles, choice selectors, and
dynamic modal lifecycle events, use the shipped Dlux components rather than raw
controls. This preserves RTL behavior, accessibility, CSP-safe external assets,
and DjangoLux's event conventions.

### URL and JSON helpers

`dlux/base/js/base_head.js` defines these globals on every page built on
`dlux/base.html`:

| Global | Purpose |
| --- | --- |
| `window.DLUX_URL_PREFIX` | The path prefix Dlux is mounted under: `/` at the root, or e.g. `/en/` behind an i18n language prefix or a sub-path mount. |
| `window.DLUX_URLS` | Reversed Dlux route templates, such as `preferencesUpdate` and `appPreference`. |
| `window.DLUX_CONFIG` | The few system settings scripts need: `default_theme`, `allowed_fonts`, the password rules and the inactivity timeout (`CLIENT_CONFIG_KEYS` in `dlux.system.constants`). Every visitor receives it, signed in or not, so it never carries the rest of the system configuration; templates read that server-side from `config`. |
| `window.dluxUrl(path)` | Rewrites a root-relative path onto that prefix; absolute and already-prefixed URLs pass through. |
| `window.dluxEndpoint(name, params, fallbackPath)` | Fills the `__param__` placeholders of a named template from `DLUX_URLS` (or `fallbackPath`), then prefixes it. |
| `window.dluxParseJson(text, fallback)` | Parses a JSON string, returning `fallback` when it is empty or invalid. |
| `window.dluxShortcutKey(event)` | The Latin letter of a `Ctrl/Cmd` shortcut in a `keydown` event, whatever the keyboard layout, or `''` for no shortcut and with Shift or Alt held. |

Built-in preference, theme, language and table-density writes use the reversed
`preferencesUpdate` endpoint, and app-preference writes use the reversed
`appPreference` template, so they work under `/`, `/dlux/`, or an active i18n
prefix. Downstream JS should use `{% url %}` for concrete routes or these
helpers for Dlux route templates rather than posting directly to `/sys/api/...`.

Feature scripts use `dluxParseJson` instead of defining their own copy. Page data
for scripts goes through Django's `json_script` filter, never a hand-assembled
`<script type="application/json">`.

### On-demand assets

`dlux/base.html` loads only what every page uses. Assets that a few surfaces need
are grouped into bundles in `dlux/lazy_assets.py` (`ASSET_BUNDLES`) and loaded by
`dlux/base/js/lazy.js` the first time they are needed:

| Bundle | Contents | Loads when |
| --- | --- | --- |
| `settings` | The System Settings editors: `setup/js/*`, the ribbon, sidebar, navbar and table-column builders, the inspector shell, the icon picker, the weather and OCR settings panels, and their stylesheets | Markup matching the bundle's selector (a `form.dlux-system-setup-form`, a builder, `[data-dlux-icon-picker]`, `[data-weather-settings]`, `[data-ocr-settings]`, `[data-dlux-assets~="settings"]` ...) is on the page at `DOMContentLoaded` or arrives through the dynamic modal. Options also fetches it once the page is idle (`data-dlux-assets-warm="settings"`). |
| `tutorial` | Driver.js and the tour | A tour button is clicked |
| `sortable` | `DluxSortable` ([Sortable lists](#sortable-lists)) | `[data-dlux-sortable]` is on the page or arrives, or code calls `DluxAssets.load('sortable')` |
| `sortable_save` | The bar of [Save order](#save-order) | `[data-dlux-sortable-save]` is on the page or arrives, or `DluxSortable.create()` gets `save` |
| `pdf` | PDF.js | The PDF viewer or page editor opens a file (`window.DluxPdfJs.load()`) |
| `dates` | The date picker | The page has a `.dlux-datepicker` or `.flatpickr` field, or `initDluxDatepickers(root)` finds one |
| `uploads` | File fields, the picture picker and photo shrinking | `[data-dlux-file-widget]`, `[data-asset-picker]` or `[data-managed-image-input]` is on the page or arrives |
| `lookup` | Search-and-select fields | `[data-dlux-lookup]` is on the page or arrives |
| `second_label` | [The pill](second-labels.md#the-pill) of a text in another language | `[data-dlux-second-labels]` is on the page or arrives |
| `search_marks` | The marks over [what a search found](search.md#what-was-found-is-marked) | `[data-dlux-search-marks]` is on the page or arrives |
| `row_menu` | The menu of a table row | `[data-dlux-context]`, `[data-dlux-actions]` or `.dlux-row-actions-trigger` is on the page or arrives |

`dates`, `uploads`, `lookup`, `second_label` and `row_menu` are tools of the page itself. `{% dlux_page_tools %}` in `dlux/base.html`
looks for their `markers` in the finished body, and a page that shows one links its
files like any other asset, in time for the project's `{% block scripts %}`. Markup that
arrives later brings them: the dynamic modal waits for them before it shows its content,
and elements put on the page by a script load them on arrival. A project script therefore
calls `window.initDluxDatepickers(root)` for date fields it adds, and does not rely on
`window.Datepicker` being there on a page that shows no date field.

Each file loads once; a file the page already includes is not fetched again.
The `settings` stylesheets are inserted ahead of the theme stylesheet
(`css_before_theme`) and the tour's at the end of `<body>`, so each cascades
where it would if loaded up front. Stylesheets load before the bundle's scripts,
which run in the listed order. Injected tags carry the page's CSP nonce, so bundles also load
under a nonce-only `script-src`.

| Global | Purpose |
| --- | --- |
| `window.DluxAssets.load(name)` | Load a bundle; resolves once its scripts have run. |
| `window.DluxAssets.ensure(root)` | Load every bundle that markup inside `root` needs. |
| `window.DluxAssets.forMarkup(html)` | Load the page tools that the text `html` uses; resolves when it can be shown, and never rejects. |
| `window.DluxAssets.missing(root)` | Names of the bundles `root` needs that have not finished loading. |
| `window.DluxDom.onAdded(selector, callback)` | Call `callback(element)` for each element matching `selector` added to the document later, from one shared observer. |
| `window.DluxDom.ready(callback)` | Call `callback` at `DOMContentLoaded`, or at once when that has passed: for a script that may load on demand. |
| `window.DluxDom.runScripts(root, response, skip)` | Run the `<script>` tags that fetched markup put into `root` (`innerHTML` never runs them). A script carrying the nonce of `response`, the `fetch()` response that delivered the markup, runs with the page's nonce; any other keeps its own, so a nonce-only policy blocks it. JSON blocks are left alone, and `skip(script)` returning true keeps a script out. |

A project page that uses settings components outside a settings form marks its
container with `data-dlux-assets="settings"` (or calls
`DluxAssets.load('settings')` before using `DluxSetupDom`,
`DluxInspectorShell` or `initIconPickers()`). A script that has to notice markup
added anywhere uses `DluxDom.onAdded()` rather than its own observer on the whole
document; markup that only arrives through the dynamic modal binds to
`dlux:modal-content-loaded` instead.

### Joined stylesheets

A browser shows no text before it has every stylesheet of the page. Outside `DEBUG`,
`{% dlux_join_styles %}` turns each run of DjangoLux's own stylesheet links in
`dlux/base.html` into one address, `/sys/api/styles/<files>.<signature>.<digest>.css`, which answers
with the same files in the same order and is cached for a year. The theme, Bootstrap, the
icons and a project's stylesheets keep addresses of their own, so the cascade does not
change. The signature is the site's own, so only its pages can ask for a file. When a
project ships a file of its own under the path of one of these stylesheets, the run stays
apart. `DLUX_JOIN_STYLES = False` links every file by itself, to look for a rule's file on
a deployed site for example.

### Icons

`bootstrap/bootstrap-icons.css` has every Bootstrap icon, and its font comes in parts
with a `unicode-range` each: the icons DjangoLux draws itself in a small common part,
the others in ten more. The browser fetches a part when the page shows one of its icons,
so a template, a menu entry or a project uses any `bi bi-<name>` class and names no part.
After an update of Bootstrap Icons, `scripts/split_icon_font.py` cuts the parts again
from the whole font, `bootstrap/bootstrap-icons.woff2`.

### Alert auto-close

`dlux/base/js/base_runtime.js` auto-hides only the `.alert` elements that opt in
with `data-autohide="true"`. Every other alert — modal notices, form warnings,
setup instructions, inline hints — stays until the user dismisses it, with no
attribute needed.

Default Django messages render through `dlux/notifications/messages.html`, which
stamps `data-autohide="true"` on each message, so flash notices fade out after the
Notifications step's flash timeout (`notification_config.flash.timeout_ms`,
default 3200 ms, carried as `data-dlux-flash-timeout` on the container; `0` keeps
them). `data-autoclose="false"` pins an alert that would otherwise auto-hide. The
runtime binds the alerts present when the page loads or arriving with a page
switched in place, and any later one inside a flash container. Another alert that a
script adds is not auto-hidden.

```html
<!-- fades out after the flash timeout (3200 ms outside a flash container) -->
<div class="alert alert-success" data-autohide="true">Saved.</div>

<!-- stays until the user dismisses it: no attribute needed -->
<div class="alert alert-info">
    This setup notice remains visible until the user resolves it.
</div>
```

A script shows such a notice with `window.showToast(text, kind)`; `kind` is
`info` (the default), `success`, `warning` or `error`. The text is set as plain text,
already in the page's language. The notice takes its look, place, time and the
largest number at once from the Notifications step, through the
`<template data-dlux-flash-template>` that `messages.html` puts on the page, and
stands above an open window. With notifications or flash notices switched off it
shows nothing and returns `null`, so a failure must also be told where it happened.
A project that defines `window.showToast` itself keeps its own.

```js
if (window.showToast) window.showToast(button.dataset.savedMessage, 'success');
```

Reserve `data-autohide="true"` for transient success/error notices. Alerts that
remain actionable after the first few seconds — validation blockers,
missing-secret warnings, setup/import instructions, or messages explaining why a
field must change before the form can submit — must not carry it.

The messages render as compact fixed flash notices rather than full-width
titlebar overlays. Authenticated pages use `.dlux-flash-container`, positioned
below `--header-height`; public auth pages pass `dlux_flash_mode='page'` to use
`.dlux-page-alert-container` near the viewport top. Both containers are
`pointer-events: none`, while visible alerts remain closeable, and
`.dlux-alert--closing` disables pointer events before the removal transition.

The context processor takes the queued notices out of the session once per request
(`get_request_flash_notifications()`) and hands every render of that request the
same list, so a page that renders parts of itself with the request, as the Options
cards do, still shows them. `get_flash_notifications()` drains the queue on every
call.

Profile password-change validation is modal-scoped: invalid submissions render
field errors inside `#resetPasswordModal`, reopen that modal on the response, and
do not enqueue the generic form-error flash.

### Lux signature

`dlux/system/js/signature.js` is the removable, client-only DjangoLux attribution
layer. It reads `<html data-dlux="DjangoLux X.Y.Z ...">`, prints one quiet console
credit on load, exposes non-enumerable `window.lux` / `window.dlux` console
getters, and reveals a compact `.dlux-signature-pop` visual credit when a user
types `dlux` on the page outside input, textarea, select, or contenteditable
targets. It makes no network calls and stores no data.
