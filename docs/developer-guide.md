# Developer Guide

This page explains how DjangoLux fits into a Django project and how to think about its
moving parts before you start extending it.

## The Core Mental Model

DjangoLux is a Django app that combines seven layers:

1. runtime configuration
2. generic discovery and generation
3. global patches for translation and scope behavior
4. reusable templates, views, and JavaScript for internal system workflows
5. audit and governance infrastructure
6. data-movement and productivity utilities
7. generated-Compose deployment and verified package activation

If you keep those layers in mind, the package becomes much easier to extend without fighting it.

## Configuration Layers

The runtime configuration comes from `get_system_config()` and is merged in this order:

1. package defaults
2. `settings.DLUX_CONFIG`
3. the database-backed `SystemSettings` singleton

Practical implications:

- use `DLUX_CONFIG` for project-owned defaults checked into source control
- use `SystemSettings` for live runtime edits from the UI
- expect the final resolved configuration to be the merged view, not one single source

To **add a new first-class setting** to the `SystemSettings` pipeline (schema →
normalizer → export whitelist → form → runtime), follow the step-by-step procedure
and trap list in [`adding-system-settings.md`](adding-system-settings.md). To store
**project-owned** config without touching DjangoLux, use the
`extra_config['app']` namespace described in
[Project-wide app config](ui-integration.md#project-wide-app-config).

## Core Models

The main system-level models are:

- `SystemSettings`
  Stores branding plus grouped runtime policy for language, themes, typography,
  authentication, email, registration, notifications, navigation, logging, and
  the profile/onboarding surface.

- `Scope` and `ScopeSettings`
  Represent the optional scope-isolation system and whether scoping is globally
  enabled. `ScopeSettings.auto_create_user_scope` enables automatic creation of a
  dedicated `Scope` for every newly registered user. `Scope.default_theme` provides an
  allowed-theme fallback for users in that scope who have not selected a valid
  personal theme; it is ignored while scopes are disabled. Every scoped queryset
  asks whether scoping is on; `get_scope_settings()` reads the row once per
  request and shares it, so a page of counters costs one query for it.

- `ScopedModel`
  Gives inheriting models audit fields, actor tracking, soft-delete behavior, and
  automatic scope support.

- `Profile`
  Extends the user model with phone, profile picture, preferences, and 2FA state.
  `tagline` is the person's [signature](user-menu.md#the-signature), one line of up to 60
  characters, and `pins` their [pins](pins.md), an ordered list or null.
  Profiles are created automatically. `save()` redraws a new profile picture upright,
  at most `Profile.PICTURE_EDGE` (300) pixels long and as WebP, keeping transparency and
  the colour profile. The profile dialog refuses a picture that cannot be read; code that
  sets the field gets a logged warning and the file as it was.

- `ActivityLog`, `DluxNotification*`, and backup/restore run models
  Persist the audit, user-delivery, report, and recovery control planes.

- `DluxUpdateState` and `DluxUpdateRun`
  Persist the active/baked/previous release state and serialized check/apply/
  rollback history for generated Compose deployments. They do not make Dlux an
  out-of-process Django app; the active release is still imported in-process.

## Working with ScopedModel

Inheriting from `ScopedModel` is the main way to make a model feel native inside DjangoLux.

```python
from django.db import models
from dlux.models import ScopedModel


class Department(ScopedModel):
    name = models.CharField(max_length=100)
```

What you get automatically:

- `scope`
- `created_at`
- `updated_at`
- `created_by`
- `updated_by`
- `deleted_at`
- `deleted_by`

Behavior to remember:

- `save()` auto-assigns actor fields from the current request user
- `save()` can also inherit scope from the current user's profile
- `delete()` becomes a soft-delete
- bulk `queryset.delete()` is a soft-delete too: it sets `deleted_at` and `deleted_by`
  (the current user) on the rows not already deleted, and returns
  `(count, {label: count})`
- `queryset.hard_delete()` really removes rows, for maintenance such as log pruning;
  `queryset.restore()` clears the soft-delete markers in bulk
- `objects` is scope-aware and hides soft-deleted rows, except from a superadmin while
  "Show soft-deleted entries" is on; a DjangoLux table then strikes the row through
  (class `row-deleted`) and adds a "Deleted" badge. For anyone else a table of deleted
  rows (`all_objects`) stays unmarked, as it hides the deletion columns
- `all_objects` is the raw escape hatch (no scoping, soft-deleted rows included, same
  queryset methods)
- Django's cascade from a non-scoped parent still hard-deletes scoped children;
  soft-delete the parent's children yourself when they must survive
- `dlux_reset = False` on a model keeps it out of Reset data, for history tables that
  must only go with the record they describe
- When `ScopeSettings.auto_create_user_scope` is enabled, new users automatically
  receive their own dedicated scope

The scope and the actor come from the request being answered. That holds in an `async`
view, in code it runs with `sync_to_async`, and while a streamed answer is written
(`StreamingHttpResponse`). `async` code that cannot tell the scope, for example after it
loaded the account anew, stops with `SynchronousOnlyOperation` instead of showing the rows
of another one.

A thread started by the view and a background job have no request: `objects` returns the
rows of every scope there, so filter by scope yourself. An asyncio task (`create_task`,
`gather`) keeps the person and the request of the view that started it. Start one that
outlives the answer with `asyncio.create_task(work(), context=contextvars.Context())`.

A model that does not inherit from `ScopedModel` may use the name `scope` for a field of
its own, such as a token's `"read"`/`"write"`. Only a relation to `dlux.Scope` is treated
as the record's scope: anything else is logged with the actor's scope, like a model
without the field, is never filled in from the user's profile, and does not make the
model send automatic notifications. The scope filters of sections, reports and the API
still go by the field's name, so give such a field another name in a model that scoped
staff list there.

Users that history points at are never hard-deleted. Any reverse relation to the user
whose `on_delete` is not `CASCADE` (`created_by`, `deleted_by`, activity logs, a
project's `PROTECT` links) counts as history, and so do Django admin log entries;
`CASCADE` rows (sessions, devices, the profile) belong to the account itself.

User Management, the Django admin (single and bulk) and Reset data all soft-delete
such users (deactivate, soft-delete the profile, rename to `name_del`) and hard-delete
only users with no history. `dlux.utils` exposes `user_has_history()`,
`soft_delete_user()` and `delete_user_preserving_history()` for project code.

## Startup Patches and Zero-Boilerplate Behavior

`DluxConfig.ready()` applies the package's global behavior at startup. That includes:

- permission-label translation
- automatic scope handling for forms, filters, and tables
- automatic translation patches for forms, filters, tables, and some context-menu labels

That is why many dlux features feel "automatic" even when your model or form code looks ordinary.

### The `ready()` Phase: Behind the Magic

When `DluxConfig.ready()` runs at startup, it applies several global monkey-patches to
Django's core components to enable the "Zero-Boilerplate" experience.

#### 1. Automatic Scope Injection
Through `dlux.patches.apply_scoped_patches()`, the system intercepts the `__init__`
methods of `ModelForm`, `FilterSet`, and `Table` (from `django-tables2`).
- **Discovery**: It checks if the underlying model inherits from `ScopedModel`.
- **Injection**: If so, it automatically adds a `scope` field/filter/column if one
  hasn't been explicitly defined or excluded.
- **Access Control**: It locks the field for non-superusers, ensuring they cannot
  change their assigned scope.
- **Disabled scopes**: Resolved CRUD and section forms remove both the injected field
  and any matching nodes in a custom Crispy layout. A form helper may therefore
  include `scope` unconditionally; Dlux clones shared helpers before pruning them so a
  later settings change can re-enable the field safely.

#### 2. Universal Translation Patches
Through `apply_global_translation_patches()`, the system:
- **Monkey-patches `gettext`**: Every call to Django's translation utilities
  (including `_()`) first checks the `DLUX_STRINGS` dictionary and runtime overrides
  before falling back to local PO files.
- **Translates Model Meta**: Automatically wraps `verbose_name` and
  `verbose_name_plural` of ALL models in the project with lazy translators that look
  up keys in `dlux` (`model_<name>` / `models_<name>`). Each falls back to the *other*
  key before the raw name, so a model translated with only one key still resolves on
  every surface (sidebar, nav, section manager). The canonical helper is
  `dlux.translations.resolve_model_label(model)` — the single entry point components
  share so they always agree on the label (order: plural → singular → raw).
- **Translates Permissions**: Dynamic labels in the user management UI are generated
  by translating the "Can add/view/delete" strings in real-time.

#### 3. Auth Redirect Defaults
If `LOGIN_REDIRECT_URL` or `LOGOUT_REDIRECT_URL` are missing from your `settings.py`,
DjangoLux injects its own defaults to ensure a smooth out-of-the-box flow.

A few practical consequences:

- you usually do not add `scope` manually to every form and filter
- translated labels often come from verbose names or translation keys without manual wiring
- opting out is explicit, such as excluding `scope` in form metadata when needed

### Never resolve a URL from a module body

`reverse()` (and anything reaching it) must not run while a module is being
imported. A project's `urls.py` calls `include('dlux.urls')` inside its
`urlpatterns` list literal, so during that call the project's own urls module is
in `sys.modules` **without** `urlpatterns`. Resolving a URL then makes Django
cache that half-built module on the resolver, and every later system check fails
with "The included URLconf does not appear to have any patterns in it".

This is easy to hit indirectly: dlux's global gettext patch answers a lazy
string through `current_strings()`, which reads `get_system_config()`, and Django
resolves lazy strings inside form-class bodies at import time.
`_root_urlconf_is_loading()` (`dlux/discovery/routes.py`, importable from
`dlux.discovery`) is the guard: route discovery, `known_route_names()` and the
table-column catalog skip their URL lookups while it returns true. Add the same
guard to any new code that can resolve a URL from a config or translation lookup.

## Discovery and Generated Components

DjangoLux leans heavily on naming conventions and runtime discovery.

The generic class resolver looks for model-adjacent classes in this order:

- convention-based imports such as `DepartmentForm`, `DepartmentTable`, and `DepartmentFilter`
- explicit model methods that return classes
- explicit dotted-path model methods
- runtime auto-generation

That same discovery model powers both sections and dynamic modal flows.

It also connects to the surrounding UI systems:

- sidebar discovery for runtime navigation
- sidebar permission inference (see below)
- context-menu actions attached to generated tables
- autofill metadata attached to generated or patched form fields
- generic modal/list/detail views that expect convention-friendly classes

### Route Discovery And Feature Profiles

Discovery is global and excludes nothing. `discover_routes()` walks the URLconf
once per language and returns every named route, classified rather than filtered.
Each navigation feature then reads that shared catalog through its own profile
(`discover_routes_for(profile)`), so one feature's rules can never quietly
narrow another's. Profiles are declared in `dlux/system/constants.py`.

Each route is classified into one `action`:

| Action | Matched by | Example |
| --- | --- | --- |
| `submit` | the view answers no GET, so it cannot be opened | a `@require_POST` view |
| `dialog` | the view answers with a dynamic modal's content | a `DynamicModalManagerView` |
| `file` | a page opens, but as a download or a script | an export, `content_type = 'text/javascript'` |
| `part` | it opens as JSON or as a piece of a page | a status check, a template without `{% extends %}` |
| `page` | anything not matched here | `chapter_list` |
| `form` | `add` / `create` route-name token | `chapter_add` |
| `edit` | `edit` / `update` route-name token | `chapter_edit` |
| `async` | `ajax` route-name token | `chapter_ajax_search` |
| `api` | `api` as an exact token, or an API-looking callback | `catalog:api:records` |
| `machinery` | auth/2FA/setup/modal names, paths and namespaces | `verify_otp_login` |

`submit` and `dialog` come first and are read from the view itself, whatever the route
is called: a class's `http_method_names` and handlers, `require_POST` and the other
`require_http_methods` decorators (through `method_decorator` too), and a class that
extends `DynamicModalManagerView`. No menu offers either one, a saved or imported menu
drops it, and `dlux_include` does not bring it back. A ribbon button can still open a
`dialog`; a function view that answers `{"html": …}` says `dlux_modal = True` to be one.

`file` and `part` are told from what the view can answer with. Discovery follows the code
a GET runs, through the view's own methods and the functions it calls, without calling
any of it, and reads the templates it names: a page extends another template or holds
`<html`. One sign of a page is enough for a `page`. No menu offers these two, and a saved
or imported menu leaves them out. To have a download in the menu on purpose, set
`dlux_include = True` on its view: it is then offered, and a saved entry shows.

When that leaves a doubt (a bare `HttpResponse`, a template that is not found, drawing
done by somebody else's code), the entry is a page marked `is_unsure`. The sidebar and
Nav Bar builders list it behind **Show uncertain entries**, and it is never added to a
sidebar by itself. Set `dlux_include = True` on the view to settle that it is a page, or
`dlux_exclude = True` that it is not. A saved entry it is not sure about stays in the menu.

`label_translated` says whether an entry's `label` is a translation: a text of the language
itself or a lazy `sidebar_label` or verbose name. A name made from the route is none, so
the Nav Bar puts a name that was typed for another language before it.

A saved entry the sidebar leaves out stays in the settings, marked **Not shown** in the
sidebar builder, until somebody removes it there. In a Nav Bar hierarchy it stays a step
of the trail without a link. Importing a settings file drops such entries from the file's
menus.

Which profile accepts which action:

| Profile | Accepts | Needs a reversible URL |
| --- | --- | --- |
| `sidebar` | `page`, `form` | yes |
| `bottom_bar` | `page`, `form` | yes |
| `navbar` | `page`, `form`, `edit` | no |
| `navbar_root` | `page` | yes |
| `search` | `page`, `form` | yes |
| `landing` | `page` | yes |

Two consequences worth knowing. A **form page** (`chapter_add`) is a real
destination: it is searchable, placeable in the Navbar hierarchy, and offered in
the sidebar builder behind the *Show form pages* toggle — but it is never added
to a zero-config sidebar and cannot be a landing page or a Navbar root. An
**id-bound page** (`chapter_edit`, `chapter_detail`) cannot be reversed without
arguments, so every feature that needs a real href drops it; only the Navbar
hierarchy accepts it, because its nodes match on route name and a URL-less crumb
renders as plain text.

API endpoints are excluded from every navigation profile. `api` is matched as an
exact token across the full URL namespace/name and resolved path, including
suffixes such as `records_api`, nested names such as `catalog:api:records`, and
callback class or function names such as `RecordsAPIView`. Ordinary names that
merely contain the letters, such as `rapid_report`, remain discoverable. Stored
sidebar/Navbar trees and imported/exported settings are sanitized by the same
rule; when an old API hierarchy node contains valid page children, those children
are kept.

The sidebar, the Navbar hierarchy and a person's own sidebar order are cleaned by one
walk, `clean_menu_entries()` in `dlux/system/menu_entries.py`; each passes a function
that says what an entry may hold. The Navbar keeps seven levels (`NAVBAR_LEVELS`).

Known entries in `SYSTEM_ROUTE_META` use that metadata's `group_key` before model
app-label inference, so `manage_users` remains in the dlux System group even
though the page is backed by `auth.User`.

#### Overriding discovery per view

Set these on the view class, or on the callback of a function view, when the inferred
classification is wrong:

```python
class ChapterAddView(CreateView):
    dlux_exclude = ('search',)      # hide from search only
    dlux_include = ('landing',)     # offer despite the profile's action rules
```

Both accept a profile name, an iterable of names, or `True` for every profile.
`dlux_exclude` always wins over `dlux_include`. `view.sidebar_exclude = True`
hides the view from every feature. `dlux_modal` (`True` or `False`) says whether the
view is a dialog, and `sidebar_label`, `sidebar_icon` and `sidebar_group` name its entry.
`menu_active_for` names the pages its entry on the [bottom bar](bottom-bar.md) also stands for.
An attribute on the callback wins over the class's. An excluded view leaves saved menus
as well.

`sidebar_exclude` may be an object whose truth follows a switch of the project. The list of
pages is made again when `write_app_system_config()` stores the project's settings; where
the switch lives elsewhere, call `bump_sidebar_cache_version()` from `dlux.discovery` after
changing it.

### Sidebar Permission Inference

Sidebar items are only visible to users who have the required view permission. The
permission for each item is inferred in this order:

1. **The view's own**: `sidebar_permissions` (any one is enough), else the
   `permission_required` of a `PermissionRequiredMixin` class or of Django's decorator
   (all are needed, as the view enforces them). It wins over the permission a saved menu
   keeps.
2. **System route meta**: items in `SYSTEM_ROUTE_META` (e.g., `manage_users`,
   `options_view`) use their declared `__dlux_*` permission tokens.
3. **Model-based inference**: for class-based views with a model, the permission is
   `app_label.view_model_name`.
4. **URL pattern inference**: for function-based views without a model, the app label
   comes from the URL namespace (or callback module) and the model name from the URL
   name prefix (e.g., `documents:outgoing_list` → `documents.view_outgoing`).
5. **No inference**: if none of the above produce a permission, the item is hidden
   from non-superusers.

This means staff users will only see sidebar items for models they have explicit
`app.view_model` permissions for. Ensure users are granted the appropriate
permissions.

## Dlux-owned UI primitives

Dlux-owned screens must reuse the DjangoLux primitive before falling back to a raw
Django widget or generic Bootstrap structure:

- `DluxFileInput` from `dlux.widgets` for ordinary file uploads. Inside Crispy
  layouts, use `build_file_field()` so the file card, validation output, drag/drop
  behavior, toolbar, and translations stay intact (see [The File Field](file-field.md)). Do not write a raw
  `<input type="file">` in a Dlux-owned template.
- `apply_picture_field()` or `PictureField` from `dlux.forms` when a file field takes photos:
  stored upright, small and without hidden data. See
  [Picture fields](ui-integration.md#picture-fields).
- `DluxLookupField` from `dlux.forms` when a ForeignKey has more rows than a dropdown
  should hold, or when readers would otherwise create a second record for one that
  already exists. It renders a box you type into, reuses an exact name, refuses a near
  miss with what it resembles, and — given `create` — adds a record that genuinely is
  new. Where several records have the typed name, the form asks to pick one, and the list tells
  them apart by the field's `label_from_instance()`, or by their number where that says no more
  than the name. Do not hand-build a `<datalist>` and a hidden key beside a text input.
- `ManagedAssetField` from `dlux.models` for **any** model image or font — not
  `ImageField`. It supplies the picker, the instant permission-checked upload and the
  namespace that keeps one pool out of another's picker; pair it with
  `ManagedAssetFormMixin` from `dlux.forms` and place it with `build_asset_field()`.
  See `docs/managed-assets.md`.
- `AssetPickerField` from `dlux.forms` when a form field selects a reusable
  `ManagedAsset` without a model field behind it. Its file card opens the saved-file
  library as a dropdown popover and keeps upload/open/clear in the standard toolbar.
- `DluxChoiceSelectorWidget` and `DluxMultipleChoiceSelectorWidget` from
  `dlux.widgets` for card, chip, searchable single-choice, and multi-choice controls.
  Card options share one column width: the widest option's natural width, up to
  12rem. The row holds as many of those columns as fit, stretched evenly to its full
  width, with each card's content centred, and a narrow column falls to one option
  per row. The search box hides
  options without changing the columns. Chip and swatch options wrap the same way
  from a 150px column and stay start-aligned. To change the 12rem or 150px, set
  `--dlux-choice-option-width` on the selector (pass a class through the widget's
  `attrs`) or on an ancestor in your stylesheet; do not redefine the options grid.
  Toggle options set their own columns from the option count.
- Dlux icon picker through `dlux/helpers/icon_picker.html` and `initIconPickers()` for
  Bootstrap Icons fields inside System Settings/setup surfaces, including sidebar
  entry icons. It is lazy-rendered, searchable, keyboard-closeable, and owns the
  shared Bootstrap Icons catalog. The grid opens as a popover anchored under the field
  (the asset picker library's geometry) and closes on an outside click or Escape; pass
  `inline: True` in the include context for an in-flow disclosure that pushes the
  following fields down instead.
- Dlux inspector shell through `dlux/helpers/inspector/css/main.css` and
  `dlux/helpers/inspector/js/main.js` for builder-style editors. These files and the
  icon picker belong to the on-demand `settings` bundle, which loads with a settings
  form; elsewhere mark the container `data-dlux-assets="settings"`
  ([On-demand assets](ui-integration.md#on-demand-assets)).
  `window.DluxInspectorShell.create(container, { adapter })` owns the bordered
  inspector surface, action row, pinned Clear selection action, and responsive field
  grid; the adapter owns the selected object, supported actions, field specs,
  mutation, and commit behavior.
- `DluxSortable` for anything a person puts in order: mark the list with
  `data-dlux-sortable`, or start it with `window.DluxSortable.create(list, options)`
  ([Sortable lists](ui-integration.md#sortable-lists)). For the order of a model's records add
  `data-dlux-sortable-save` ([Save order](ui-integration.md#save-order)). Do not write `dragstart`
  handlers; `dlux/tests/test_drag_code.py` refuses them.
- [`DluxTreeBuilder`](tree-builder.md) for entries in levels, such as a menu with folders,
  and `DluxInspectorFields` for the name and icon fields of a builder
  ([Fields that builders share](ui-integration.md#fields-that-builders-share)).
- `build_settings_toggle_field()` and `build_email_toggle_field()` from `dlux.forms`
  for settings switches; do not hand-build Bootstrap switch markup. For a
  server-locked toggle, set `field.disabled = True` and `field.dlux_lock_reason`: the
  builder applies the shared dimmed dependent state, `aria-disabled`, and a
  bubble with the reason to the whole card.
- `DluxTable` from `dlux.tables`, or the `dlux-table-shell` / `dlux-table-scroll` /
  `dlux-data-table` structure, for Dlux-owned data grids.
- Compact auxiliary tables inside System Settings that do not need the full
  `DluxTable` shell must still own a surface. Use the setup theme tokens such as
  `--dlux-setup-item-bg` and `--dlux-setup-item-border`; do not leave the body
  transparent against the modal. A sticky auxiliary header must layer
  `--dlux-table-header-surface` over an opaque `--table-row` backdrop so scrolling
  content cannot bleed through translucent theme gradients.
- The universal dynamic-modal protocol (`data-dynamic-modal`, JSON `{html}` fragments,
  and `data-dlux-modal-footer`) for modal workflows, and `window.DluxLoadingButton`
  for asynchronous button state.
- To open the dynamic modal from your own code, dispatch `dlux:dynamic_modal:open`
  with `detail.data.url` (and an optional `title`). Dispatch it on any element, on
  `document.body`, or on `document`; dlux listens in the capture phase, so it is
  caught whether or not the event bubbles (a `CustomEvent` does not bubble unless you
  set `bubbles: true`). Pass `bubbles: true` when other listeners also need to see the
  event. A request made while the page loads (as a page script runs, or on
  `DOMContentLoaded`, such as opening a modal from a `?modal=` link) is kept by
  `base_head.js` and opened once the modal's script has started.
- `data-dlux-context` plus the Dlux row-action schema for context menus, and
  `data-dlux-tooltip` for a bubble, instead of one-off menus and tooltips. A **bubble**
  is DjangoLux's own small hint, in the colours of the theme. It opens beside a control
  under the mouse or with the keyboard focus. A control that is switched off with a
  reason uses `aria-disabled="true"`, not `disabled`: it keeps the hover and the focus,
  and a press or tap on it opens the bubble and leaves it open. Its own script has to do
  nothing on that press. A bubble that opened by keyboard focus moves with its control
  when the page scrolls; any other closes.
- `from dlux.notifications import notify` for user-facing success, warning, and error
  feedback so drawer/history behavior remains consistent. Supply a stable `event_key`
  for retryable background events; automatic CRUD already keys durable delivery to its
  activity-log row and does not persist success back to the actor.

### Markup wrappers

Four wrappers cover the repeated structural markup. Three are block tags from
`dlux_tags` (`{% load dlux_tags %}` first), one is a plain include:

```html
{% dlux_table_shell density="balanced" class="" %}
  <table class="table table-hover align-middle dlux-data-table">…</table>
{% enddlux_table_shell %}

{% dlux_card tag="section" class="my-card" attrs="data-x" %}…{% enddlux_card %}

{% dlux_alert level="warning" class="my-notice" role="status" attrs="data-y" %}
  …
{% enddlux_alert %}

{% include 'dlux/tables/empty_row.html' with colspan=4 text=DLUX_STRINGS.x padding=3 %}
```

`dlux/tables/pair_table.html` renders the repeated label/count breakdown grid:
pass `rows`, `label_header`, `count_header`, and `empty_text`.

Options-page cards use their own wrapper, which owns the reorder handle and the
icon heading:

```html
{% dlux_option_card slug="theme" icon="bi-palette" title=DLUX_STRINGS.themes desc=DLUX_STRINGS.theme_desc %}
  …card body…
{% enddlux_option_card %}
```

`slug` becomes `data-options-card` (the reorder/deep-link key). Pass `attrs` for
extras such as `data-options-deeplink`. Cards registered through
`dlux.options.register_card()` are rendered through the same wrapper. In the Compact style
`dlux_option_row` takes its place, with the same arguments: the title and the description of
a row, and the control in a `.dlux-option-row__control`.

#### Units of the Options page

Everything a person can use alone on Options is a *unit* (`dlux/option_units.py`): one
accessibility switch, the theme picker, a settings tile, a command of the admin panel. A card
holds one unit or several. A unit names its template, the texts and icon it is announced
with, who may see it, and its needs: the stylesheets, scripts and windows it does not work
without. `visible_units(request)` returns those the person may see by id, `needs_of(units)`
each file and window once, and `{% dlux_option_unit unit %}` draws one:

```html
{% for file in needs.settings_styles %}…{% endfor %}   {# block settings_styles, ahead of the theme #}
{% for file in needs.styles %}…{% endfor %}            {# block extra_head #}
{% for unit in units %}{% dlux_option_unit unit %}{% endfor %}
{% for window in needs.windows %}{% include window %}{% endfor %}
{% for file in needs.scripts %}…{% endfor %}           {# block scripts, with the nonce #}
```

| Id | Unit |
|---|---|
| `option:theme`, `option:accessibility.invert` | a person's own setting; the part after the dot is a row of the card |
| `step:branding` | the window of a System Settings step |
| `settings:<namespace>`, `settings-group:<id>` | a project's settings tile or group of them |
| `action:operations` and others | a command of the admin panel, the export and the import of settings |
| `card:<id>` | a project's own card, from `register_card()` |

- The context is built when the unit is drawn, so a page pays only for the units it shows. A
  settings tile asks no service.
- An id grants nothing. Take a unit from `visible_units()` in the request that draws it.
- The root of each unit carries `data-option-unit="<id>"`. Its script binds there with
  `DluxDom.component()`, so it starts when the markup arrives and ends with it.
- A page draws a unit once, because its fields have ids of their own.
- A tile or chip stands alone in a `.dlux-option-action`; `with_pin=True` puts its
  [pin icon](pins.md) beside it. `{% dlux_option_unit unit look='chip' %}` draws an action as a chip.
- A page with project cards marks the element around them `data-dlux-options` and loads
  `options.js` last: it binds their `data-dlux-app-pref` fields and dispatches
  `dlux:options-ready`.

To add a setting of a person: its template in `dlux/system/units/`, an entry in
`PERSONAL_UNITS`, a card in `OPTION_CARDS` and its place in `OPTION_PANELS` unless it joins a
card, its behaviour in
`system/js/option_units.js`, and its entry in `OPTIONS_CARDS` of `dlux/search.py`.

Block tags render their body into the partial as `content`, so the wrapper stays
editable markup (`dlux/tables/shell.html`, `dlux/base/card.html`,
`dlux/notifications/alert.html`) rather than HTML built in Python. Use them for
new markup; do not hand-write `dlux-table-shell`/`dlux-table-scroll` pairs.

The reusable form CSS and JavaScript are loaded by `dlux/forms/assets_head.html` and
`dlux/forms/assets_scripts.html`. Keep new primitives compatible with those global,
idempotent initializers so they also work after dynamic-modal replacement.

### Template comment audit

The repository utility scans HTML templates recursively for malformed short
comments that Django would leak as text: a wrong `%}` closer such as
`{# note %}`, or an unclosed `{# note`. It lists every match with its file and
line range and asks before removing anything:

```bash
python scripts/find_template_comments.py
python scripts/find_template_comments.py dlux/templates project/templates
python scripts/find_template_comments.py --include-valid
```

Use `--check` for a read-only CI-style run; it exits with status 1 when comments
exist. Use `--remove` for an explicit non-interactive cleanup. Correctly closed
`{# ... #}` and `{% comment %}...{% endcomment %}` comments are server-stripped
and omitted by default; `--include-valid` adds them to the inventory/removal.
Recursive scans skip dependency, generated-output, cache, and `.xclude`
directories by default; additional directory names can be excluded with
repeatable `--exclude` flags.

### Authenticated-page scroll boundaries

On authenticated screens from 992px, `#mainContent` is the viewport-height scroll pane;
the document itself must have no vertical scroll range. A grid feature root can leak
its overflow to the document scroller even while `document.body.scrollHeight`
matches the viewport: once the inner pane reaches its end, another wheel gesture
scrolls the document, revealing the transparent `<html>` canvas as a white block
and moving the sidebar.

For a feature root that uses grid layout inside this shell, establish a page-local
layout boundary:

```css
.feature-page {
    contain: layout;
    display: grid;
}
```

Keep the boundary on the feature root, not `#mainContent`: global containment can
change the containing block for page overlays. Do not add wrappers as direct
children of a grid root unless they are meant to be another row. Browser coverage
must inspect `document.scrollingElement`, scroll `#mainContent` to its end, then
wheel once more and confirm the document remains at zero and the sidebar stays
under the titlebar. `tests-e2e/backup_page.test.mjs` is the reference guard.

Below 992px the page itself scrolls, so a phone's browser can put its own bars away, and
`#mainContent` is as long as its content. For a project's pages that means:

- A script asks `DluxDom.scroller()` for the element that scrolls, each time it needs it:
  turning a tablet changes the answer. `#mainContent.scrollTop` stays 0 on a phone. An
  `IntersectionObserver` takes no `root` there.
- A bar that sticks to the top of the page sticks behind the titlebar unless it adds what
  covers the page there: `top: var(--dlux-scroll-top, 0px)`. That is the titlebar, and on every
  screen the [ribbon's row of tools](ribbon.md#while-the-page-scrolls) on a page that has one.
  Where `#mainContent` scrolls, the titlebar does not lie over it and only the row counts.
- A sticky bar with a negative offset, which cancels the padding of `#mainContent` while that
  box scrolls, needs an offset of its own below 992px. With the minus it slides that far under
  the titlebar:

  ```css
  .the-bar {
      position: sticky;
      inset-block-start: -1.5rem;
  }

  @media (max-width: 991.98px) {
      :root[data-dlux-page-scroll] .the-bar {
          inset-block-start: var(--dlux-scroll-top, 0px);
      }
  }
  ```
- A bar on an edge of the screen adds `--dlux-safe-bottom`, `--dlux-safe-start`,
  `--dlux-safe-end`, `--dlux-safe-left` or `--dlux-safe-right`, the room that a notch or the
  bar of the home gesture takes. They are `0px` on other screens.
- A part of the page that is fixed to the bottom takes `--dlux-page-bottom` instead, which adds
  the height of a [bottom bar](bottom-bar.md#room-on-the-page). A dialog lies over that bar and
  keeps to `--dlux-safe-bottom`.
- Content wider than the screen widens the whole page. Let it scroll in an element of its own.

Large Display (Options, Accessibility) draws the page 1.5 times as large with `zoom`:

- Boxes (`getBoundingClientRect()`), the pointer and `window.innerWidth` are measured in pixels of
  the screen. What a script writes into a style, reads as `offsetWidth` or adds to `scrollLeft` is
  not. A script that places something works in pixels of the screen and divides by
  `DluxDom.zoom()` as it writes: `` box.style.left = `${left / DluxDom.zoom()}px` ``.
- `vw` and `dvh` stay those of the screen and are enlarged once more. A part that goes by the
  screen takes `var(--dlux-screen-width, 100vw)` and `var(--dlux-screen-height, 100vh)`; the second is
  already what shows of the screen. `dvh` inside `var()` or a variable takes the whole declaration
  away in a browser that does not know it.
- A small phone has about 210px left. Give the columns of a grid `min(12rem, 100%)` instead
  of a fixed smallest width. A button in a row that is as wide as its content takes that only under
  `:root.accessibility-large-text`: the row counts the percentage as nothing and comes out too
  narrow. A media query does not see the zoom.
- Bootstrap's menus are placed wrongly there. `tests-e2e/large_text.test.mjs` opens the pages and
  menus at 320 and 390px in both directions.

`DLUX_PHONE_PAGE_SCROLL = False` keeps `#mainContent` as the scroll pane on every screen.
`tests-e2e/phone_scroll.test.mjs` opens every page for it.

#### Sizes on a phone

Below 768px `:root` has a font size of 90%, so everything written in `rem` follows, a project's own
styles too. The titlebar is `--header-height` (50px) high and shows the text of the page's `title` block
in place of the site's name and logo.

- Write sizes in `rem`. A place that a finger presses is at least 44px in one direction and has room
  around it; write that one in `px`.
- A button of your own with a long text can carry a short one for phones:
  `<span class="dlux-long-word">Add new contract</span><span class="dlux-short-word">Add</span>`.
- A page heading that repeats the `title` block takes the class `dlux-in-the-bar`: a phone does not draw
  it, a screen reader still reads it. With Large Text it is drawn, and the titlebar leaves the name out.

### In-place navigation

A click from one page to another changes only the content: the sidebar, the titlebar and what is open in
them stay. An administrator chooses in [System Settings > Components](settings/components.md); a project
has nothing to add.

| Choice | Pages that switch in place |
|---|---|
| **Automatic** (default) | DjangoLux's own (`READY_PAGES` in `dlux/inplace.py`): Options, Reports, users, the activity log, the Overview, the profile, backups and sections. And every page of the project that extends `dlux/base.html` and whose scripts surely keep working. |
| **On** | All of these, whatever their scripts do. |
| **Off** | None. |

- `DLUX_INPLACE_NAVIGATION = False` in the project's settings turns it off while the choice is
  *Automatic*. Any other value changes nothing.
- **How a page is judged** (`dlux/inplace.py`, `dlux/inplace_scripts.py`): `dlux/base.html` is drawn, and
  then the scripts that are really in it are read. A file surely keeps working when it starts with
  `DluxDom.component()` or `DluxDom.onAdded()`, listens for `dlux:page-content-loaded`, uses a
  `MutationObserver`, or neither waits for the load of the page nor looks for elements in `document`.
  DjangoLux's own files do. A file that cannot be found, or one that asks with `beforeunload` alone, does not.
- What is found is kept in the cache, so a page loads the first time anyone opens it and switches in
  place after that. It is judged again each time it is drawn.
- **With every choice** a page loads that holds an inline script, a `<style>` or a script from another
  site, because the browser would refuse it after a switch. So do the pages of DjangoLux that are not in
  `READY_PAGES`, and pages behind `re_path()` or `i18n_patterns()`.
- The scripts of `custom_head.html` and `custom_scripts.html` are in every page, so one of them that may
  need a load keeps all of the project's own pages loading under *Automatic*. DjangoLux's pages switch all
  the same. `settings.inplace_navigation` in the [doctor](doctor.md) names such scripts.
- A link that gives a file, or a page with other bars, is asked for in place twice in a browser tab and
  then followed as usual.
- `dlux/base/js/inplace.js` follows links to those pages, in the page itself and inside
  `[data-dlux-inplace-links]` around it. It fetches the page as it is and replaces `#mainContent` and the
  `[data-dlux-inplace-region]` parts. Title, address, history, focus and scroll follow.
  After Back or Forward the place stays put while the page fills in, until the visitor
  acts.
  The sidebar, the titlebar actions, the user menu and the navbar trail are such links.
  Two such areas with the same address in them need a name each (`data-dlux-inplace-links="user-menu"`),
  so that each link takes its highlight from its own area.
- What is open around the page stays open: the user menu and the titlebar's action row close on
  a click elsewhere, Escape or their own button. On a phone they lie over the page, so they
  close, as the sidebar does ([Phone Overlays](phone-overlays.md)).
- What is unfolded in a page stays so when the same page is drawn again, after a save or a
  filter: a `<details>` with an `id`, and what a button with `aria-expanded`, `aria-controls`
  and `data-dlux-keep-open` opens.
- A link or a filter form (`method="get"`) that leads to the page itself, such as a tab, a
  sort link or another page of the table, keeps the place on the page, the focus and the
  caret. A page that draws one of several parts at its address, such as the sections of the
  profile, names it as `dlux_page_part` in its context: another part starts at the top.
  A script that sends such a form calls `DluxInplace.submit(form)` first, and
  `form.submit()` when that is missing or returns `false`. When the choice of a select sends it,
  `DluxInplace.submit(form, null, select)`: the select says again what the page shows if somebody
  with unsaved work stays.
- `DluxInplace.renamed(url)` gives the page that is shown another address, without a request.
- `DluxInplace.refresh('.my-card')` replaces only the elements of that selector in
  `#mainContent` by what the server sends for them now. It resolves to `false`, with nothing
  changed, when the answer is not the same page or holds another number of them.
  `dlux:page-part-loaded` follows, with the new elements in `detail.parts`.
- `DluxInplace.refresh()` shows the current address as it is now. A modal save uses it
  instead of a page load on these pages. The system name, logo, icon, footer text and
  home screen links (`[data-dlux-inplace-label]`) follow; when the save changed anything else around
  `#mainContent`, the page loads.
- Anything uncertain is a full load of the same address: a redirect, an error, inline
  script, a different version, language, user, menu or setting, an open window, a dialog
  outside the replaced parts that this page does not have, or a
  listener that cancels `dlux:page-leave`. `dlux:page-content-loaded` follows a switch,
  with the replaced elements in `detail.parts`.
- A script on such a page starts with its markup and ends with it:

```js
window.DluxDom.component('[data-my-panel]', (element, scope) => {
    scope.every(5000, () => refresh(element));
    document.addEventListener('visibilitychange', update, { signal: scope.signal });
    return () => chart.destroy();
});
```

`scope.every()` and `scope.after()` stop, `scope.signal` aborts and the returned function
runs once the element is gone from the document, whether a page, a modal or a region
took it away. A shared script that prepares markup at `DOMContentLoaded` prepares
`detail.parts` again at `dlux:page-content-loaded`, and whatever a page load would reset
(open menus, kept copies of forms, the idle clock) listens for it too. A page belongs in
`READY_PAGES` when `tests-e2e/inplace_pages.test.mjs` finds the same markup after a switch
as after a load, and nothing left running after leaving it. Its template closes every element
it opens, and keeps its windows inside `content` or in the `page_modals` block.

#### A project's own pages in place

Most need nothing. To bring a page along that *Automatic* leaves out, make its scripts ready, as below. Where
they are and DjangoLux cannot tell, for example because a file looks for an element only inside a click
listener, mark the view:

```python
from dlux.inplace import inplace_page

@inplace_page
class CatalogueView(ListView):
    template_name = "catalogue/list.html"

@inplace_page(template="catalogue/item.html")
def item(request, pk): ...
```

A class-based view with a `template_name` takes the mark bare; any other view names the template
it renders. The mark is the project's word that the page's scripts are ready:

1. **A script file runs once** until the next page load, and the page can come and go many times.
   Start what belongs to an element with `DluxDom.component(selector, (element, scope) => { … })`.
   Timers, polls and listeners outside the element go on the scope (`scope.every()`,
   `scope.after()`, `{ signal: scope.signal }`) and end with the element.
2. **One listener on `document`** that looks at `event.target`, added as the file runs, needs no
   change.
3. **No inline scripts.** Such a page is always loaded. Data in `json_script` is fine.
4. **Unsaved work.** `beforeunload` does not come. Cancel `dlux:page-leave` while something is
   unsaved: the page is then left with a load, and `beforeunload` asks. To ask yourself, call
   `event.detail.hold()` instead: nothing happens until you call `leave()` or `stay()` of what it
   returns. `event.detail.again` says that the same page is only shown anew. After `stay()`
   comes `dlux:page-stays` on the document: a control that asked for the other page shows again
   what this one shows. A select that `DluxInplace.submit()` was given does so by itself. A form with the
   [unsaved-changes guard](ui-integration.md#unsaved-changes-guard) in a window needs nothing.
5. **Windows** (`.modal`) of the page go inside `content` or `page_modals`, and every `<div>`
   that a block opens it closes.
6. A script that scrolls asks [`DluxDom.scroller()`](#authenticated-page-scroll-boundaries).

`manage.py check` reads the marked pages' templates and script files. `dlux.W501` names a script
that waits for the load of the page, `dlux.W502` a template with an inline script, and `dlux.W504`
a `beforeunload` without `dlux:page-leave`. `dlux.W503` says that pages are marked while in-place
navigation is off. It cannot see a script that reads the page as the file runs, without
waiting, nor one that the view names in `extra_scripts`: open the page from another page,
leave it, come back, and use it.

## The list page

`dlux/list_page.html` is DjangoLux's arrangement of a records screen: the
Ribbon, then the table, inside a `.dlux-list-page` wrapper. It extends
`dlux/list_base.html`, so the filter assets come with it.

```python
class InvoiceListView(SingleTableMixin, FilterView):
    template_name = "dlux/list_page.html"
    model = Invoice
    table_class = InvoiceTable
    filterset_class = InvoiceFilter
```

The context it reads:

| Key | Purpose |
| --- | --- |
| `ribbon` | the header band; `RibbonMixin` puts it there |
| `table` | rendered with `{% render_table %}` — no card wrapper, `DluxTable` owns its shell |
| `page_title` | the `<title>` |
| `extra_styles` | stylesheet paths, loaded through `dlux_static` |
| `extra_scripts` | script paths, loaded deferred with the page's CSP nonce |

Blocks, for a screen that needs more than the arrangement:

- `list_before_table` — a tab strip, a summary band, an expanding editor
- `list_body` — replaces `{% render_table table %}` outright
- `list_after_table` — totals, per-page switches, anything under the grid
- `list_modals` — page-owned modal markup, outside the wrapper
- `list_page_attrs` — attributes on the wrapper, for a project's own data hooks

This is a starting arrangement, not a constraint. The Ribbon and the table are
components: a screen that wants two columns, or the table somewhere else
entirely, sets its own `template_name` and places `{% dlux_ribbon %}` and
`{% render_table table %}` itself. Two things stay with the Ribbon either way —
the filter form renders inside it, and its own layout and buttons are what the
Ribbon builder in System Settings edits.

## Sections vs Dynamic Modals

Use sections when:

- the model is a simple auxiliary or lookup dataset
- you want a list + filter + modal CRUD flow with minimal code
- the model belongs in the system navigation automatically

Use dynamic modals when:

- the CRUD flow should be embedded inside another screen
- you need form-only, list-only, or read-only modal behavior
- the model should be managed from a custom trigger instead of the sections page

In both cases, the discovery system is the same. What changes is the entry point and
the surrounding UI.

Section Manager always renders one `keyword` search field for the selected
model, without Advanced filters. It searches concrete text fields and, for a
numeric query, numeric fields. Discovered project FilterSets still supply their
unbound base queryset restrictions, but their fields and submitted filter values
do not control this surface. Standalone project lists keep their own filters.

### Saves at the same moment

A dynamic modal and the sections page save an existing record in one transaction, with its row
locked: the model's `save()`, `post_save`, the related rows of the form and the texts in the other
languages. What two people save at once therefore never mixes. The later save wins, except that:

- the number of [`dlux_order_field`](ui-integration.md#save-order) stays as it is stored by then,
  unless the form changed it;
- a record that somebody has deleted meanwhile is not brought back. The window gets a `404` with
  `{"success": false, "error": "…"}` and shows that text; the sections page comes back with it as a notice.

Only the row itself is locked, not the records it links to, whatever the model's `ordering` names.

`transaction.on_commit()` runs when all of this is stored. A `save()` or a receiver that catches a
database error and goes on needs a `transaction.atomic()` of its own around the statement that may
fail, as in any transaction. A form with `handles_save = True` keeps its own transaction.

### The stacked manager modal

`DynamicModalManagerView.as_view(model=Warehouse, manager=True)` turns one route
into a self-contained manager: a list, a form and a detail view that replace each
other *inside* the modal, each under its own Ribbon, and none of which touches the
page behind it.

```python
path(
    "balances/warehouses/manage/",
    DynamicModalManagerView.as_view(
        model=Warehouse,
        manager=True,
        manager_icon="bi bi-building",
    ),
    name="warehouse_manager",
),
```

The route must not take a `pk` in its path — the three surfaces are addressed on
the one URL:

| URL | Surface | Ribbon |
| --- | --- | --- |
| `…/manage/` | the records list | title + Add |
| `…/manage/?action=add` | a create form | title + Back |
| `…/manage/?id=<pk>` | that record's form | record name + Back |
| `…/manage/?id=<pk>&action=view` | that record's detail | record name + Edit + Back |

`manager_title`, `manager_subtitle`, `manager_icon` and `manager_add_label`
override the ribbon copy; the title otherwise comes from the model's translated
`verbose_name_plural`. Ordinary models keep normal Django model permissions: the
list needs `view`, a form needs `add` or `change`, and Add appears only for a
user who may add. A model marked `is_section = True` uses section permissions in
manager mode instead: `dlux.view_sections` for read surfaces and
`dlux.manage_sections` for add/change/delete surfaces. The `User` and `Profile` models
open only with your own `form_class` (or a `template_name` for a view without a form),
because an auto-built form would carry every column.

Rows address the manager's own surfaces because the view sets
`table.dlux_modal_manager_url`; the default row actions read it, and a table with
its own `get_dlux_row_actions` can read it too rather than pointing at a
record route that would navigate the page underneath. Delete actions also carry
`data.delete_url` for `/sys/modals/delete/<app>/<model>/<pk>/`, which keeps
modal-manager deletes independent from any CRUD listener on the page behind it. That
address does not delete accounts or DjangoLux's and Django's own tables: a manager over
one of those needs a delete view of its own.

Back is DjangoLux's Back control: `btn btn-outline-secondary rounded-pill
dlux-back-link` with `bi bi-arrow-left`. Author a back arrow pointing left, as the
page reads in LTR, and give the control `dlux-back-link` — `base/css` mirrors the
icon under `[dir="rtl"]`, the same idiom as the table pagination chevrons.

A save in manager mode never refreshes the parent page — it returns to the
manager's list, which is also what a save does anywhere the modal has navigated
deeper than the surface it was opened on.

### Initialising JavaScript inside a dynamic modal

A dynamic modal shows the dialog first and fetches its content afterwards, so
`shown.bs.modal` is **not** a reliable signal that the content exists — it fires when
the dialog finishes opening, which usually beats the response on anything but a fast
link and a small payload. The body is also re-injected without any `shown` event at
all: by a form that failed validation, by in-modal navigation, and by the saved-state
restore that runs on every page load.

Bind to `dlux:modal-content-loaded` instead. It bubbles from the modal body after
every injection, and its `target` is the element that received the content:

```js
function boot(scope) {
    (scope || document).querySelectorAll('[data-my-widget]').forEach(init);
}

document.addEventListener('dlux:modal-content-loaded', (event) => boot(event.target));
document.addEventListener('shown.bs.modal', (event) => boot(event.target));
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => boot(document));
} else {
    boot(document);
}
```

Keep both listeners — a modal whose content is already in the DOM only fires `shown` —
and make `init()` idempotent, because both can fire for one injection:

```js
function init(root) {
    if (root.dataset.myWidgetReady === '1') return;
    root.dataset.myWidgetReady = '1';
    // ...
}
```

A widget that listens only for `shown.bs.modal` fails in a way that is easy to miss:
nothing throws, the server payload is correct, and the widget renders on the loads
that happen to win the race — so it looks intermittent rather than broken.

Scripts in a modal's markup run each time the modal puts markup in its body,
through `DluxDom.runScripts()`: when it loads a view, and when a refused form submit
returns the form again with its errors. A `<script src>` from the site runs. An
inline script runs only with `nonce="{{ request.csp_nonce }}"`, the nonce of the
response that carried it, and the modal re-runs it under the page's nonce; an inline
script without it, or with any other value, does not run under a nonce-only
`script-src`. The body is replaced whole, so such a script initialises the fresh
markup; a script that also binds to `document` or `window` guards that binding so
it is made once (see the `dataset` guard above).

### Pinning buttons to the modal footer

The dynamic modal owns its header, scrolling body, and persistent footer. AJAX
partials should return body content only: do not add another `.modal-header`,
`.modal-body`, or `.modal-footer`, and use the trigger's `data-modal-title` for the
single shell title.

A fragment that does return Bootstrap modal chrome is normalized automatically: its
embedded title is promoted to the shell, non-title header context stays in the
body, and its footer actions are pinned.

Built-in action bars (auto-form buttons, multi-step wizard controls, the System
Settings wizard bar, and `_build_submit_actions` bars) are detected and moved into the
pinned footer automatically.

For a **custom modal template** (a view that sets `template_name`, or a custom options
screen), mark your own button container with `data-dlux-modal-footer` to have it
pinned the same way:

```html
<form method="post" action="{{ request.path }}">
  {% csrf_token %}
  {% crispy form %}

  <!-- This bar is lifted into the sticky modal footer automatically -->
  <div class="d-flex justify-content-end gap-2" data-dlux-modal-footer>
    <button type="submit" class="btn btn-primary">Save</button>
    <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
  </div>
</form>
```

Notes:

- The marked container takes priority over the built-in bars.
- `data-dlux-modal-footer="phone"` pins it below 768px only, with the submit button last; on a wider
  screen it stays where the form has it. It moves when a phone is turned.
- A refused save brings its first refused field and the error under it into view and puts the focus
  in the field. A date field keeps its calendar closed. A `.alert-danger` counts as an error unless
  the form was opened with it.
- Its buttons are associated to the modal form via the `form=` attribute, so AJAX
  submit interception and multi-step wizard navigation still work after relocation.
- The element is physically moved out of the modal body, so any custom JS for those
  buttons should use document-level event delegation rather than querying the modal
  body after load.
- A button there that opens another modal view replaces the window's base, so there is
  no way back. Give it `data-dlux-modal-within` to keep **Back**, as for a trigger in
  the body.
- Nothing is pinned when the body also carries a records list (`data-dlux-modal-list`,
  which the combined form+table template sets and a custom modal template can set
  itself): in the footer the form's Save would read as the submit for the table above
  it, so the action bar stays under its own form.

## Users, Profiles, and Permissions

The user side of DjangoLux has a few important defaults:

- every user gets a `Profile`
- preferences and 2FA state live on that profile
- the user-management flow uses the interactive modal wizard
- permission labels are translated dynamically instead of staying in raw Django English

If you extend user-facing workflows, treat `Profile` as part of the normal user
contract rather than an optional extra.

### Hiding permissions of a disabled feature

An optional feature can keep its permission cards out of the group and user permission
editors while it is switched off. Register a filter in `AppConfig.ready()`; it runs
every time a permission form is built and returns a `Q` over `Permission` (or `None`
to hide nothing):

```python
from django.db.models import Q
from dlux.access import register_permission_visibility_filter

def hide_pos_permissions():
    from .pos_settings import pos_enabled
    return None if pos_enabled() else Q(content_type__app_label='sales', codename__in=['use_pos', 'pos_unlimited_discount'])

register_permission_visibility_filter(hide_pos_permissions)
```

Hiding is display-only. Saving a group or user keeps every hidden permission it
already holds (`keep_hidden_permissions()`), so turning the feature back on shows the
original grants unchanged, and `has_perm()` is never affected. Filters that raise are
logged and hide nothing; registering the same callable twice is a no-op.
`hidden_permission_ids()` returns what is hidden right now.

### Rows that belong to one user

Scope decides which rows a scope's members share. When a row belongs to one
person (a note, a mailbox, a calendar), register a row filter in
`AppConfig.ready()`. It receives every queryset DjangoLux reads rows from on a
user's behalf and returns the rows that user may read:

```python
from dlux.access import register_modal_queryset_filter

def own_rows(queryset, user):
    if getattr(queryset.model, 'owned_by_user', False):
        return queryset.filter(owner=user)
    return queryset

register_modal_queryset_filter(own_rows)
```

The filter applies to the dynamic modal (view, edit, delete), the sections page with its
details, edits and deletes, the stored-file routes, the autofill details and last-entry
APIs, data search, the report's Excel export of entries and its ZIP, and the tabs a ribbon
strip draws from related records without a `queryset` of its own. Superusers are
not exempt: the filter decides. A filter that raises is logged and shows no row.
Project views that read rows themselves call
`dlux.access.apply_modal_queryset_filters(queryset, request.user)`.

The activity log copies a changed row's old and new values. Keep them out for such
models:

```python
class Note(models.Model):
    dlux_log_values = False
```

The log then keeps the event, the user and the names of the changed fields, with
masked values, and names the record by its number only.

A table that is only bookkeeping, such as how far a phone has read, is not logged at all.
The Logging step does not offer it, and data search leaves it out:

```python
class SyncPosition(models.Model):
    dlux_logged = False
```

### Fields that need a permission

Who may view a record sees all of its fields, unless the model names some that need
a permission of their own:

```python
class Product(models.Model):
    dlux_field_permissions = {
        'cost': 'catalog.change_product',
        'margin': ('catalog.change_product', 'is_superuser'),
    }
```

A value is a permission, `is_staff` or `is_superuser`, or a list of which one is
enough. Declarations add up along a model's parents and proxies, and a field in
`translated_fields` takes its language columns (`name_ar`) with it. Declare a field on the
model it belongs to: a declaration on a child or a proxy does not cover the parent.

For a user without the permission DjangoLux leaves the field out of:

- the record window, section details, and the autofill details and last-entry routes
- forms that DjangoLux builds or draws in its windows and on the sections page; a save keeps the
  stored value. A form's own `clean()` must not count on the field being there. A rule of the
  model that names the field still counts, and is reported for the form as a whole. A form built
  with nobody signed in, in a script or a task, has every field
- the start of a sticky form (`sticky_form_initial()`)
- the names of related records, on both ends of a hidden relation. A record that such a
  relation keeps from being deleted is still not deleted. Related records that the user may not
  view are not named either
- columns of any table, also when a column reaches the field through its accessor or through a
  related record (`product.cost`), and sorting by them. A list that the model itself would order
  by the field comes newest first
- the search box of a generated filter, data search, the text OCR read from a hidden file, what
  `arabic_search_q()` searches when it is given the `model`, and ribbon tabs made from the
  field, also through a related record
- the Excel exports (`fetch_excel()` and the report's entries), and `fetch_file()` with the names
  it gives to files. The log entry of a download names no such field for anybody
- the stored-file routes, the file history and `/media/`, when the field holds a file. In the folder
  such a field uploads to, a file that no record holds any more is refused too. An `upload_to`
  function may name the folder after the record's key or its texts; with anything else, or with
  nothing fixed in the folder's name, only the files that records hold are known
- the old and new values in the activity log and in notices. The log says that some
  fields are not shown
- the order of rows in a table, an Excel export, a ZIP, the ribbon's tabs and the lists of
  linked records. The parts of an order that go by such a field are dropped, the view's own
  order included; the rest stays, and the newest records come first after that. A slice is
  read and sorted again, so it still tells by which records it holds: "the ten dearest" is
  a question the view answers. [Table Sorting](table-sorting.md#hidden-fields) says what else
  an order may not go by.

What stays the project's own work: the order of a plain list and of the choices
in a form or a filter, its views, templates, forms and filters, a property or a
method that works a value out from the field, a text search added with
`register_model_text_search()`, a ribbon tab with a hand-written lookup, and the record's name
(`__str__`), which is shown to everybody who may view the record. Names of changed fields may
appear in a notice's message. A backup holds every field, so `dlux.download_backup` belongs to
people who may see them all.

A rule of the model or the database that ties such a field to a visible one, such as
"the price is at least the cost", answers questions about it to whoever may change the record.
Give the field the change permission then, or leave the rule out.

With nobody signed in, tables, filters, exports and log values leave the fields out. A task that
builds one passes the request or the user it works for.

```python
from dlux.utils import hidden_fields

if 'cost' not in hidden_fields(request.user, Product):
    ...
```

`hides_path(user, model, path)` beside it answers for a path such as `product__cost`.

The system check reports a name that is no field of the model or the other end of a relation
(`dlux.E401`), a value that is no permission (`dlux.E402`), a required field without a default
(`dlux.W403`), because somebody without its permission cannot add a record with a generated form,
a field that belongs to a parent model which does not declare it (`dlux.W404`), and a model
ordered by such a field (`dlux.W405`), because the order of a choice list tells about the values.

## Translation and Scope Behavior

Two behaviours are first-class features, not side effects:

- translations are resolved with layered fallbacks, including user preferences,
  session state, config defaults, and runtime overrides
- scope behavior is auto-injected when enabled and removed when disabled

That means you should usually extend the system by leaning into those mechanisms
rather than rebuilding them locally in each form, table, or view.

## Guided Tutorial Contract

The built-in tutorial reads the same resolved `window.DLUX_STRINGS` object as the
rest of the active page. Do not add a tutorial-only JSON payload or global
translation object. A step that asks for an unprefixed name (`sidebar_title`
instead of the catalog key `tut_sidebar_title`), or a control that reads its own
strings object, silently falls back to its English literal in every language.

Keep these invariants when extending the DjangoLux tour:

- pass exact catalog keys, including the `tut_` prefix, to the tutorial text helper
- define every new `tut_*` key in every shipped language;
  `test_translation_coverage.py` scans the tutorial JavaScript and enforces this
- target stable component classes or `data-*` hooks; candidates are resolved when the
  tour starts and only rendered elements become steps
- avoid assigning two descriptions to the same target; the resolver collapses duplicate elements
- a target inside a hidden container never becomes a step: Options defaults to the
  tabbed layout, where only the active pane renders, so the tour introduces the tab
  strip (`.dlux-options-tabs`) instead of each hidden card
- the pages of the Options tabs have a step for the strip (`.dlux-account-tabs`); the user
  menu's step stands on its trigger, and a site with titlebar buttons has a step for those
- the tour starts from Help in the user hub, and `user_hub.js` closes the hub on that
  click; do not target elements inside `#dlux-user-dropdown-card` from a step, or the
  closed card will drop them
- keep Driver.js positioning LTR internally, but derive popover content, control
  direction, and alignment from the document `dir`

The browser regression in `tests-e2e/tutorial.test.mjs` changes a real user preference
to Arabic, reloads Options, starts the real tour, and verifies Arabic step text,
translated controls, RTL presentation, and current component coverage, including the
Options tab-strip step.

## Audit, Interaction, and Utility Subsystems

DjangoLux also includes a few subsystems that make it feel larger than a normal "app
with some templates":

- Activity logging:
  the system captures login/logout, CRUD, merged User/Profile changes, diffs, and
  download/export events through signals and shared logging helpers.
- Context menus:
  generated or custom tables can emit URL actions or decoupled `dlux:record:*` events,
  which lets the UI layer stay interactive without hard-wiring custom JavaScript
  everywhere.
- Fetch/export helpers:
  `fetch_file()` and `fetch_excel()` provide package-level download/export behavior
  instead of every project reimplementing file handling and Excel generation.
- Productivity helpers:
  autofill, sticky forms, filter setup, and reusable list templates push common
  back-office UX patterns into shared infrastructure.

That cluster of subsystems is a big part of why DjangoLux should be treated like an
internal platform layer, not just a widget library.

## Tables and Filter Pages

A list screen follows this path:

- extend `dlux/list_base.html`, or use the ready arrangement in
  [`dlux/list_page.html`](#the-list-page)
- add `RibbonMixin` to the view (see [Ribbon](ribbon.md)); a page with a plain filter
  bar can keep `setup_filter_helper()`
- render the table with `{% render_table table %}` and do not wrap it in another `.table-responsive`
- prefer `dlux.tables.DluxTable` for handwritten tables

The table contract:

- stock `django_tables2` templates and no-template tables are auto-adopted into the Dlux renderer
- explicit non-stock custom templates are left alone unless you point them at the Dlux
  template yourself
- density precedence is `Table.Meta.dlux_density` ->
  `Profile.preferences["table_density"]` -> `SystemSettings.default_table_density` ->
  `balanced`
- page-size precedence is `Table.Meta.dlux_per_page` -> request `per_page` ->
  `Profile.preferences["table_page_size"]` -> `20`; a size in the address that is not the one
  in force anyway is remembered as the person's own once the table is drawn with it, not by a file
- only sizes in `Meta.dlux_per_page_options` reach the paginator; invalid or oversized
  URL values fall back through that precedence. Prefixes and a custom
  `Meta.per_page_field` are supported; a fixed `Meta.dlux_per_page` wins over the URL.
- built-in per-page controls and the density switcher live in the DjangoLux-owned footer
- below 768px the footer is two lines: the pages, five numbers at most, beside the total, then
  Rows and Density
- tables with forced `dlux_density` intentionally hide the footer density switcher
- `Meta.dlux_show_footer = False` (or the `dlux_show_footer=False` constructor kwarg)
  removes the footer entirely and renders every row, because the footer owns the
  paging controls
- dynamic modal manager tables set that kwarg themselves: a modal has no room for the
  toolbar and its paging links would navigate the page underneath
- default row actions are `dlux:record:view`, `dlux:record:edit`, and `dlux:record:delete`
- rows come in one [default order](table-sorting.md): the administrator's, else
  `Meta.order_by` with any field of the model, else the view's; `Meta.dlux_default_order = False`
  keeps the setting out
- disable default row actions with `Meta.dlux_actions = False`
- customize the action list with `get_dlux_row_actions(self, record, base_actions)`

Typical handwritten table:

```python
from dlux.tables import DluxTable


class InvoiceTable(DluxTable):
    class Meta(DluxTable.Meta):
        model = Invoice
        fields = ("number", "customer", "status", "created_at")
        dlux_density = "balanced"
        dlux_per_page = 50
```

Filter bars without a Ribbon:

- `setup_filter_helper()` puts [the name of a filter](ui-integration.md#the-name-of-a-filter) inside its field
- if you want normal external labels instead, pass `inline_labels=False`
- if a page cannot extend `dlux/list_base.html`, include `dlux/forms/filter_assets_head.html`

For Arabic keyword search, use `arabic_search_q()` instead of hand-rolled `icontains`
chains so أ/ا, ي/ى, ة/ه, ق/غ, diacritics, and Arabic-Indic digits all match
interchangeably:

```python
from dlux.utils import arabic_search_q


class ContractFilter(django_filters.FilterSet):
    keyword = django_filters.CharFilter(method="filter_keyword", label="")

    def filter_keyword(self, queryset, name, value):
        return queryset.filter(
            arabic_search_q(value, ["title", "keywords", "category__name"], model=queryset.model)
        )
```

With `model`, the text that OCR read from the record's files is searched too, and a field that
the model [keeps from the signed-in user](#fields-that-need-a-permission) is left out. A search with several words asks this filter once for each of them, so it needs
nothing for that ([Searching A List](search.md)).

For the full contract and more examples, use:

- [Reference](reference.md)
- [Project Configuration](project-configuration.md)
- [Translations](translation-guide.md)
- [UI Integration](ui-integration.md)
- [Template Customization](template-customization.md)

## Outbound network access

`web` and `worker` have no route to the internet in a generated stack; only
`composer-agent` does. Do not call a public host from a view, signal, task or
management command. Outbound calls go through the Composer relay as named, pinned
operations, and project-specific ones are declared in `relay/operations.json`. The
rule, the topology and the developer API are in [Outbound
Requests](outbound-requests.md).

## Where to Go Next

- Use [Project Configuration](project-configuration.md),
  [Translations](translation-guide.md), [UI Integration](ui-integration.md) and
  [Template Customization](template-customization.md) when you are ready to wire
  your own extensions.
- Use the [Reference](reference.md) when you need commands, endpoints, template tags,
  or helper names quickly.
