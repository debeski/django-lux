# Adding a System Setting (A → Z)

The definitive procedure for adding a new **first-class** DjangoLux system setting:
one that lives in the `SystemSettings` singleton, is editable from the Setup wizard
and the Options → System Settings form, survives export/import and `config.json`
bootstrap, and is readable app-wide through `get_system_config()`.

---

## 0. First decide: do you even need a first-class setting?

There are **two** ways to add configuration, and picking the wrong one wastes hours.

| You want… | Use | Where it's documented |
|:--|:--|:--|
| A **project-owned** flag/value for *your* app (a downstream project using dlux) | The `extra_config['app'][<namespace>]` app-config namespace + `register_app_settings()` | [Project-wide app config](ui-integration.md#project-wide-app-config), [Settings tiles in Options](ui-integration.md#settings-tiles-in-options) |
| A **platform-level** setting that ships with dlux, belongs to a settings group (layout, auth, titlebar…), and is exposed to every project | The full pipeline **in this document** | this file |

If you are building on top of dlux in your own project, you almost always want the
**app-config namespace** — it needs no edits in DjangoLux, is superuser-guarded,
audit-logged, size-capped, and gives you an Options tile for free. Do **not** patch
the dlux internals below just to store one project flag. The rest of this document
is for changes to the `dlux` package itself.

---

## 1. The mental model

DjangoLux's own Extra Features flags can use a top-level namespace inside
`extra_config`, as ScanLink and the entry clipboard do, without adding a model
column. They still need a canonical default and normalizer, step-scoped form
initialization/save guards, import/export and uploaded-file support, translated
controls, runtime asset gating, and regression tests. Keep `default_extra_config()`
empty so project-supplied `DLUX_CONFIG['extra']` keys retain their precedence;
normalize a feature namespace only when present. See [Entry clipboard](entry-clipboard.md).

A setting has up to **three representations**. Understanding which you need drives
everything else.

```
                    ┌─────────────────────────────────────────────────┐
   1. STORAGE       │  SystemSettings.<group>_config  (a JSON field)   │
                    │      e.g. layout_config = {"zebra_striping": …}  │
                    └─────────────────────────────────────────────────┘
                                        │
                    ┌───────────────────┴───────────────────┐
   2. FLAT KEY      │  optional legacy_flat mirror:          │
      (optional)    │  SystemSettings.zebra_striping property │  ← model attr + import alias
                    └───────────────────┬───────────────────┘
                                        │
                    ┌───────────────────┴───────────────────┐
   3. RUNTIME       │  get_system_config()["zebra_striping"] │  ← what the whole app reads
                    └────────────────────────────────────────┘
```

- **Every** setting lives inside a **group** JSON field on `SystemSettings`
  (`layout_config`, `auth_config`, `titlebar_config`, …). This is the source of truth.
- A setting is either **`legacy_flat`** (gets an auto-generated flat model property
  `SystemSettings.<name>`, a flat import alias, and flat form handling) or
  **JSON-only** (read/written only through the group dict). Pick `legacy_flat=True`
  for anything the Setup wizard / SystemSettingsForm edits as a top-level field
  (this is the common case). JSON-only keys need manual routing in a couple of
  places (§4, §5) — `options_style` / `show_audit_fields` are JSON-only examples.
- Runtime code reads the resolved value from **`get_system_config()`**, never from
  the model directly. `get_system_config()` merges three layers, in order:
  1. package defaults (`build_default_system_config()`, derived from each group's
     `default_factory`: groups, their flat keys and the runtime group names; only
     settings outside every group are listed by hand)
  2. `settings.DLUX_CONFIG` (project code)
  3. the `SystemSettings` DB singleton (UI edits)

  Whether a stored group joins layer 3 is its `SettingGroup.db_override_policy`,
  decided by `dlux.system.registry.db_group_applies()`. The only policy,
  `configured_or_non_default`, admits a stored group once setup has completed,
  and before that only where it differs from the group's defaults. An empty
  group (never saved) never overrides the project. Extra Features merge per
  feature key and `app` namespaces per namespace, so a stored entry replaces only
  the project's copy of that one entry.

When replacing an already-shipped field/group, add the canonical representation
first and keep explicit bidirectional mirrors until the removal release that
[Deprecation Countdown](deprecation-countdown.md) names.
`homepage_config` and `search_config` are the reference implementations: their
inline-safe migration provides database defaults, `SystemSettings.from_db()` promotes
pre-upgrade homepage values without a data migration, `SystemSettings.save()` synchronizes
old and new storage, import/runtime expansion accepts grouped aliases, and every
temporary path is listed in `docs/deprecation-countdown.md`. The old names of a
renamed key, switch or group are declared in `dlux/system/old_names.py`, a switch that moves to
another group in `MOVED_SWITCHES`. Translate each
source by itself, before it is merged with another or with the defaults: after a merge
the default stands under the new name and hides what the source says under the old one.

### The canonical module: `dlux/system/`

All group defaults, normalizers, and the typed schema live in `dlux.system`, split
so migration callables and Django startup stay import-safe:

| File | Owns | Import rule |
|:--|:--|:--|
| `system/constants.py` | choice tuples, `*_VALUES` sets, `SYSTEM_SETTINGS_EXPORT_FIELDS` | leaf only |
| `system/defaults.py` | `default_<group>_config()` factories | **no** model/form/view/translations imports |
| `system/normalizers.py` | `normalize_<group>_config()` validators | leaf registries (themes/fonts) only, lazily |
| `system/schema.py` | `SYSTEM_SETTING_GROUPS` — the typed `SettingField`/`SettingGroup` table | imports defaults + normalizers |
| `system/registry.py` | derived lookups (`get_flat_config_fields()`, aliases, …) | imports schema |

Keeping `defaults.py`/`normalizers.py` import-free is not a style choice — migrations
(through the `dlux.models` wrappers below) and startup call these; a stray model
import there causes circular-import crashes at `migrate` time. (Trap 7.)

**Migration invariant.** Published migrations (`0001`, `0002`, `0004`, `0016`,
`0017`) serialize their JSON field defaults as `dlux.models.default_<group>_config`
paths, so **those wrappers** must stay importable indefinitely. Keep them as thin
delegates to `dlux.system.defaults`; do not move canonical settings logic back into
`dlux.models`. This covers only the wrappers: no migration references
`dlux.constants`.

---

## 2. Anatomy of the save/load pipeline

Trace one save so you know every function your key must pass through:

```
The form of the step (POST)            settings_form(step)          (forms/settings_steps/__init__.py)
  → clean_<name>()                     checks one field             (forms/settings_steps/<step>.py)
  → clean()                            packs the groups, asks the rules between steps (system/settings_rules.py)
                                       and the password question     (forms/settings_password.py)
  → save()                             the same for every settings form (forms/settings_steps/base.py)
      → save_settings()                locks the row                (system/settings_save.py)
      → take_keys()                    puts the step's own keys on it, nothing else (system/settings_keys.py)
      → run_rules()                    the same rules, on the row as it is now
      → SystemSettings.save()          the columns of the step, with the usual signals

Export / Import / config.json bootstrap
  → normalize_system_settings_import_payload(payload)               (utils/import_export.py)
      → expand_system_config_groups()  flat ⇄ group reconciliation  (utils/config.py)
      → **whitelists to SYSTEM_SETTINGS_EXPORT_FIELDS**  ← drops anything not listed
      → sanitize_sidebar_config/sanitize_navbar_config(drop_unknown_routes=True)
                                       drops routes this URLconf lacks (discovery/sanitize.py)
  → apply_system_settings_import(instance, payload)                 (utils/import_export.py)
      → routes each field onto the instance (flat→group elif chains)

A file chosen in the first setup
  → system_setup_view keeps the normalized settings in the session  (views/options.py)
  → apply_system_settings_import(instance, …, commit=False) on every draw and on the final save
  → SystemSettingsForm(instance)       draws the wizard from that instance; nothing is copied in JavaScript

Read (everywhere)
  → get_system_config()                merges defaults+DLUX_CONFIG+DB              (utils/config.py)
```

The single most important line: **`normalize_system_settings_import_payload`
whitelists the payload to `SYSTEM_SETTINGS_EXPORT_FIELDS` and silently discards
every key not in that tuple.** Export, import, *and* first-launch `config.json`
bootstrap all pass through it. If your key isn't listed, it evaporates on any of
those paths.

`sidebar_config`, `bottom_bar_config` and `navbar_config` get a second check on the same path: they
name routes as strings, so an imported file routinely references routes this
project never had or has since removed. `known_route_names()` reads the live
URLconf and those entries are pruned, keeping the builders in step with what can
actually render. It returns `None` — never an empty set — while the URLconf
cannot be read, and nothing is pruned in that case.

---

## 3. The checklist (do every step)

Adding a `legacy_flat` boolean to the **layout** group (`show_audit_fields`) as the
worked example. Adapt the group/type as needed.

### Step 1 — Default (`system/defaults.py`)
Add the key to the group factory with its shipped default:
```python
def default_layout_config():
    return {
        ...
        'show_audit_fields': False,
    }
```

### Step 2 — Normalizer (`system/normalizers.py`)
Add the key to the group normalizer. **Coerce/clamp** — never trust the stored
shape. For a bool: `bool(cfg.get('show_audit_fields', False))`. For a choice:
validate against a `*_VALUES` set and fall back to the default (Trap 8):
```python
def normalize_layout_config(value):
    cfg = value if isinstance(value, dict) else {}
    ...
    return {
        ...
        'show_audit_fields': bool(cfg.get('show_audit_fields', False)),
    }
```

### Step 3 — Constants (`system/constants.py`) — TWO edits
1. If it's a **choice**, add its `_CHOICES` tuple and derived `_VALUES` set here.
2. **Add the key to `SYSTEM_SETTINGS_EXPORT_FIELDS`.** This is not optional and it
   is the step everyone forgets. Without it the key is dropped by the import
   normalizer (§2). Put flat keys in this tuple by their flat name; whole groups
   (`layout_config`) are also listed for nested-payload passthrough.

### Step 4 — Schema (`system/schema.py`)
Add a `_field(...)` to the group's `fields=(...)`:
```python
_field('layout', 'show_audit_fields', field_type='bool', default=False,
       widget='switch', legacy_flat=True),
```
`legacy_flat=True` auto-generates: the `SystemSettings.show_audit_fields` property
(via `get_flat_config_fields()` → `dlux/models/settings.py`), the flat import alias, and the
`form_sys_<name>` / `help_sys_<name>` label/help keys. `field_type` ∈
`str|bool|int|email|dict|list`; `widget` ∈ `switch|choice|multiselect|json|text`.

A group's `aliases=` are the only place group names are listed: runtime expansion
(`get_config_aliases()`) and import files (`get_import_aliases()`) both read them.
An alias that is also a flat setting name (`public_root`, `languages`) keeps its
flat meaning on import. `SettingGroup` carries no step metadata: the step that
owns a field is wherever the settings layout renders it.

### Step 5 — Form field

A step is a class of its own in `dlux/forms/settings_steps/`, one file per step, listed in
`STEPS` (`settings_steps/__init__.py`) in the order of `SETUP_STEPS`.

The window of a step holds that step and nothing else (`settings_window_form()`);
`SystemSettingsForm`, the form of the first setup, holds every step and calls the same
functions. Both save through `save_settings()`, which checks for a superuser, locks the row
and asks for the password. A step never does any of that itself.

**Declare the owner** in `STEP_KEYS` (`system/settings_keys.py`): the step
that saves the key. A new key of a column that one step owns whole (`tables_config`,
`auth_config`, …) is covered; a key of a shared column (`layout_config`, `titlebar_config`,
`profile_config`, `extra_config`) is named by itself. Without an owner the form shows the
control and never stores it. `dlux.tests.test_settings_save` fails for a known key without
exactly one owner, and its hand-written table `WRITES` takes the new key too.

**How a step is laid out.** Each top-level `<h6 class='fw-bold my-3'>` heading of a
step starts a panel (`dlux/forms/settings_sections.py`); no `<hr>` goes between sections.
Inside a panel every switch, number, short list and choice selector of six options or fewer
is a row, label and description on the start side and control on the end side; the `Row`s
of a panel show two settings per line on wide screens, and a setting left alone in its line
takes the whole line. Keep the switches of one list in one `Row`, the choices after them in
another, each in a `col-lg-6` column so that the ones that fit share a line, and a number
right after its switch. A stitched line is drawn above each setting. Give an editor or a
notice the class `dlux-settings-block`
([How a settings tile looks](ui-integration.md#how-a-settings-tile-looks)).
`tests-e2e/settings_alignment.test.mjs` opens every step and fails on uneven gaps, empty
columns, controls that are not level and a missing line between two settings.

### Step 5a — The class of a step

`SettingsStep` (`settings_steps/base.py`) is a class of Django fields with a `slug`, a
`title` (the English name) and these functions. They run on the form that holds the step, so
`self` is the form, `self.instance` the stored row and `self.context` the site's
configuration, texts, languages and page lists (`settings_steps/context.py`), each worked out
when it is first asked for.

| Function | What it says |
|:--|:--|
| `read(row)` | The value each field starts from, as `row` holds it: `{field: value}`. It only reads, and runs again on a newer row when somebody saved the same step meanwhile |
| `set_up()` | Labels, help and choices: `self.name_field(name, label, help)`, and `self.offer(name, (value, icon, label, description), …)` for a selector. Texts come from `self.text(key, default)` |
| `draw()` | The layout items. Called only when the form is shown, so what an editor needs (page lists, catalogs) is worked out here and a save does not pay for it |
| `step_data()` | More for the `Div` of the step: `reads` and `data_*` ([Step 7b4](#step-7b4--a-script-of-a-step-starts-and-ends-with-it)) |
| `clean_<field>()` | A check of one field, as in any Django form |
| `check(cleaned)` | A check of several fields together: `self.add_error()`, or a change of `cleaned` |
| `pack(cleaned)` | What is saved: `{column: value}`. Of a shared column only the keys of the step are taken. A field that was refused is missing from `cleaned` |
| `finish(values, row)` | What a save does beside storing `values`, such as taking in an uploaded image. `row` is `None` for a preview, which must leave nothing behind |

For the worked example, in `settings_steps/tables.py`:

```python
class TablesStep(SettingsStep):
    show_audit_fields = forms.BooleanField(required=False, initial=False)

    def read(self, row):
        ...                       # covered: every key of TABLE_CONFIG_KEYS is read and packed

    def set_up(self):
        self.name_field(
            'show_audit_fields', self.text('form_sys_show_audit_fields', 'Show audit fields'),
            self.text('help_sys_show_audit_fields', '…'))

    def draw(self):
        return [..., build_settings_toggle_field(self, 'show_audit_fields', css_class='col-12 col-lg-6')]
```

A class attribute beside the fields is read by the name of the class (`TablesStep.KEYS`), not
through `self`: `SystemSettingsForm` inherits from every step. For the same reason a helper
method of a step needs a name no other step has.

A window has no field of another step. What a step needs from one is read from the row or the
context: `theme_choice()` in `settings_steps/appearance.py` serves the Sidebar step too.

A field that depends on the site, such as one for each language, is added in `set_up()` with
`self.add_step_field(<Step>, name, field)`, and its value belongs in what `read()` returns.

A switch that sends mail goes through `self.lock_without_mail('<field>')`: it can be turned on
only after a test email has succeeded, and one that is on is never locked, so that it can be
turned off while mail does not work. A rule that refuses it compares with the row before the save
(`_was_on()` in `system/settings_rules.py`).

`dlux.tests.test_settings_steps` checks that each field is drawn by its own step, that a window
holds no control of another one and that labels exist in both languages.

**A new step** is a file with its class, a line in `STEPS`, a row in `SETUP_STEPS` and an entry
in `STEP_KEYS`. Its window opens at `/sys/settings/step/<slug>/`, so a project's own
view on the modal manager's address does not see these windows.

### Step 5b — The address of a step, and a step on a page

`/sys/settings/step/<slug>/` (`settings_step`) opens and saves one step for a superuser: GET
answers `{"html": …}` for the dialog, POST saves. Options, search and ScanLink link to it. It
hands over to the view behind `modal_manager` for System Settings with `?step=<number>`, which
opens the same window; a project that shadows that address with its own view or form keeps both.

The window of a step says which fields it was drawn with (the hidden input `dlux_settings_window`). One that was
opened before an update and has other fields saves nothing: the address answers 409 with a text that asks to open it again.
A test or script that posts without a CSRF token and without this input is taken as it is.

It also carries a mark of what the step held when it was drawn (the hidden input `dlux_settings_held`,
`system/settings_mark.py`): an HMAC with `SECRET_KEY` over the normalized values, so nothing can be read from it, a
secret included. `SettingsFormBase.refuse_window()` compares it before anything else is checked, and `save()` once
more on the locked row. If the step holds something else by then and this save would change it, nothing is stored and
the answer is 409 with the reason in `error`; `form.save()` of your own code raises `ValidationError` with the same text.

- A post without the input is taken as it is, and the first setup carries none.
- A refused form that is drawn again keeps its first mark.
- Whatever stores a part of the step while its window stays open has to hand over the new mark: answer with
  `settings_mark` (`form.stored_mark`, or `settings_mark(row, steps)`) and give it to
  `DluxSetup.takeSettingsMark(form, mark)`, as "Apply email settings" and the trash icon of a sign-in secret do.
- A value that the server writes by itself into a column of a step must not count as somebody's change: leave it out in
  `held_values()`, as the result of a mail test is. What a rule of another step changes is compared alone.

A step also stands on a page of its own, or several beside each other:

```python
from dlux.forms.settings_steps import settings_step_form

forms = [settings_step_form(slug)(request=request) for slug in ('titlebar', 'sidebar')]
```

```django
{% for form in forms %}{% include 'dlux/setup/step_form.html' %}{% endfor %}
```

The view that draws them checks for a superuser itself. Each form posts to the address of its
step, saves without a page load and is drawn again; the others keep what was typed
(`setup/js/step_page.js`, which announces a save as `dlux:settings-step-saved`). While it is
saved nothing can be typed into it, and the focus returns to its Save button. The line under the
form (`data-dlux-step-status`) says how the save went and stays in the page, for screen readers. Leaving
the page with something unsaved asks: Save, Discard or Go back, once for each such form. No two steps use
the same `id`, but the same step twice would. `tests-e2e/settings_step_page.test.mjs` has such a
page.

### Step 6 — Runtime exposure (`utils/config.py`, `get_system_config()`)
- **`legacy_flat` scalars** (density, footer_text…) are surfaced by the existing
  gated blocks — add one following the `_should_apply_db_override()` pattern so a
  DB value only wins when configured **or** non-default (Trap 4). A whole group
  goes through `_group_applies('<storage_field>', value)` instead, which applies
  the group's declared `db_override_policy`.
- **Nonvisual controls** (a toggle or number that changes no page, such as
  `scanlink_enabled`) belong in `NONVISUAL_PREVIEW_FIELDS`
  (`dlux/system/constants.py`). The form then marks the control
  `data-dlux-preview="none"`, and editing it does not swap the live page behind
  the Options modal for a draft render.
- **JSON-only opt-in flags** are **not** auto-exposed by a property; read them from
  the stored `layout_config` dict and set the flat key explicitly, as done for
  `show_audit_fields` / `show_soft_deleted` / `options_style`:
  ```python
  _layout_json = getattr(sys_settings, 'layout_config', None)
  if isinstance(_layout_json, dict):
      for _flag in ('show_audit_fields', 'show_soft_deleted'):
          if bool(_layout_json.get(_flag)):
              db_config[_flag] = True
  ```
  (Trap 5.)

### Step 7 — Import routing for JSON-only keys (`utils/import_export.py`)
`legacy_flat` keys route themselves via the generic `hasattr(instance, field_name)`
setter. A **JSON-only** key needs routing in `apply_system_settings_import` to fold
it into its group dict. For a JSON-only **layout** key, add the name to
`JSON_ONLY_LAYOUT_KEYS` (`system/constants.py`) — the export, import and runtime
override paths all read that one list. Other groups still need an explicit `elif`.
Skip this and import/bootstrap won't apply it. (Trap 9.)

### Step 7a — Where the field goes in its step

Two conventions govern placement, and both are pinned by tests:

**Within a section, order by control type:** toggles first, then selectors, then
free-text/number fields, then builders. Per section, not per step — a step whose
sections are split by subject (Layout, for instance) would read worse with every
toggle hoisted to the top.

**Put the field in the step it belongs to by subject, not by storage.** The footer
is stored in `layout_config` but lives in *Branding*, because it says whose site
this is rather than how a page is laid out. The storage group
and the wizard step are independent. The import review groups fields by the step
that has them (`settings_diff.review_groups()`), so a field that moves to another step
moves in the review too. A field without a control of its name goes to the owner of its key in
`STEP_KEYS`; only a column that several steps share needs an entry in
`settings_diff.SHARED_FIELD_STEPS`.

### Step 7a2 — Dim a master toggle's dependents, don't hide them

**Step master toggles** dim and disable their dependent settings rather than hiding
them, so an admin can see what enabling the step will restore. A dimmed dependent
also carries a `data-dlux-tooltip` naming the control that enables it
(`setDependentFieldEnabled()` in `setup/js/dom.js`).

For a field that needs one switch, build its `Div` as
`Div(Field('<field>'), **self._needs_switch('<switch field>', '<css classes>'))`
(`settings_steps/base.py`). The server draws the first state and
`setup/js/shell.js` follows the switch; no script of its own is needed. A field the server locks for another reason (`field.disabled`, such as a missing
relay) must not use it, or the script unlocks the field whenever the switch is on: draw it
greyed with that reason as its `data-dlux-tooltip` (`signin_settings_layout()` in
`forms/signin.py`).

Variant switches (email transport, client-IP mode, login style) still hide their
inapplicable fields — they are not on/off dependencies. The cross-step public page
and public-registration flags are the deliberate exception: their fields are
injected into other steps, so they stay hidden when inapplicable.

A dimmed setting keeps its stored value, whether the save is accepted or refused. In a
POST a disabled control and an unchecked box look the same, so `setup/js/dom.js` adds
`dlux_locked_fields`, the names of the controls that were disabled, and
`SettingsBoundField` answers with the stored value for each of them, also when that value is
not on offer any more (a theme that is no longer allowed). A name in the list
that was posted anyway counts as posted. A dependent needs nothing of its own for this,
as long as it is disabled in the page and is a field of the form; read it from
`cleaned_data` or with `form[name].value()`, not from `form.data`.

Since the value stays, the code that uses it must check the master toggle too: a kept
email default applies only while the email channel is on.

A refused save of a step names the reasons twice: at the setting, and beside the Save
button, which stays on screen however far the step is scrolled (`SaveRefusal` in
`forms/builders.py`, announced with `role="alert"`; the first three reasons, then how many
more). `build_settings_toggle_field()` ties the reason to its switch with `aria-invalid` and
`aria-describedby`, and does not dim a locked switch that carries one. A new control needs
nothing for this but a translated `label` and `form.add_error('<field>', ...)`.

The page then scrolls to the first refused setting and puts the focus in it
(`showFirstRefusedSetting()` in `setup/js/main.js`), in the first setup too. What was refused
is still unsaved, so closing the window asks first (`dluxUnsavedGuard.submitRefused()`).

What the admin typed survives a refused save through a copy the page keeps in
`sessionStorage` (`setup/js/state.js`), because the server never sends a password back.
A step opened in the dialog takes that copy only when the server marked the form
`data-dlux-refused`; any other opening drops it and shows what is stored, so one admin
cannot save old values over another's change; the refused form keeps its mark (Step 5b). `base/js/base_head.js` drops what is left
on the next signed-in page. Only the first-run wizard restores its copy after a reload.

### Step 7b — Bind a visible widget (choice fields)

A choice field declared with `widget=forms.HiddenInput()` — the house pattern for
`options_style`, `row_actions_style` and the ribbon keys — is **invisible** until
`self.offer()` in `set_up()` attaches a `DluxChoiceSelectorWidget`. Skip that and the setting still posts, still normalizes and still
round-trips through import/export, so every pipeline test passes while the step
shows nothing. Assert the bound widget type in a test, not just the stored value.

### Step 7b2 — Keep `option_meta` keyed on the choice values

`DluxChoiceSelectorWidget(option_meta={...})` is keyed by choice **value**. If a
value is renamed and the meta key is not, that option silently loses its icon and
description and renders its bare value as both label and caption. Assert the key
set equals the choice set.

### Step 7b3 — A selector is a radio group, not a `<select>`

Two habits break the moment a dropdown becomes a `DluxChoiceSelectorWidget`:

- **Reading the value in JS.** `form.querySelector('[name="x"]').value` returns the
  *first* option, whatever is checked. Use `getNamedFieldValue(form, 'x')` from
  `setup/js/dom.js`, and bind `change` on every input in the group, not on one.
  Marker attributes passed through `attrs={...}` land on each radio too, so
  `querySelectorAll` — never `querySelector` — is what finds the control.
- **Disabling an individual option.** A disabled `<option>` survived its `<select>`
  being re-enabled; a disabled radio does not. `disabled_values` therefore stamps
  `data-dlux-selector-locked="true"`, and `setNamedFieldDisabled()` leaves those
  inputs disabled when a dependent section switches back on.

### Step 7b4 — A script of a step starts and ends with it

A step gets its `Div` from the form (`step_div()`), which writes its slug and
its number on it: `data-dlux-setup-step="sidebar"`, `data-dlux-setup-step-index="6"`. The
page is the only list of the steps and their order in the browser.

A step that needs a script gets a file in `setup/js/`, in the `settings` bundle of
`dlux/lazy_assets.py` after what it uses and before `main.js`, and registers on its own
markup:

```javascript
function startSidebarOptions(step, { signal }) {
    const form = step.closest('form');
    form.addEventListener('change', sync, { signal });
    sync();
}
root.DluxDom.component('[data-dlux-setup-step="sidebar"]', startSidebarOptions);
```

- Every listener outside the step's own markup takes the `signal`; anything else that must
  end (an inspector shell, a timer) goes into the function the start returns.
- A page may hold more than one settings form, so a control is found by name inside its
  form (`getNamedField(form, 'sidebar_enabled')`), never by id.
- A form may hold one step or all of them. A script that needs a switch of another step
  asks `readOtherStepSwitch(form, '<field>', step)`: the live control where the form holds
  that step, else the stored value, which the step carries as `data-<field>` when
  `step_data()` returns it in `reads` (`{'<field>': on_or_off}`). Any other value goes on the
  step as a `data-*` attribute of its own.
- Starting is no change: what a script writes into a hidden field when it starts is what
  the server would store, or the unsaved-changes guard and the preview see an edit.

`setup/js/state.js` comes before every step and puts back what was typed before a refused
save; `main.js` comes after them and lets the running steps know.

### Step 7c — New static directories need collecting

A new directory under `dlux/static/` is **not** picked up by a running stack
until `collectstatic` runs there. `{% dlux_static %}` builds its cache-buster
from the source file's mtime, so the URL updates and the `<link>` looks correct
while the file itself 404s and the page silently renders unstyled. Check the
asset's HTTP status, not just that the tag is present.

### Step 8 — Translations (`translations/strings/`)
Add `form_sys_<name>` and `help_sys_<name>` to **both** `dlux/translations/strings/en.py`
and `ar.py`. No raw HTML in i18n strings (crispy renders help unescaped).

### Step 9 — Consume it
Read via `get_system_config().get('show_audit_fields')` — or, better, wrap policy in
a helper (e.g. `dlux/utils/authorization.py::audit_fields_visible()`) so callers
don't re-implement the permission/superuser gate. Never read `SystemSettings`
directly in view/template code.

### Step 10 — Migration (only if needed)
Adding a JSON key needs **no migration** — the group field already exists and
`normalize_*` fills defaults on read. You only need a migration for a **new model
field** or a **new permission** (`AlterModelOptions`). If you add one, it must be in
`ALLOWED_MIGRATION_OPERATIONS` (`updater/release_check.py`) to pass the inline
updater's migration-safety gate.

### Step 11 — Tests, docs, changelog (same turn)
- **Test through the save path** (§6). A test that only sets `layout_config`
  directly proves nothing (Trap 3).
- Update `docs/` (the topic doc, `reference.md` and `FEATURES.md` as relevant) and
  `CHANGELOG.md`. Check `git tag` first — never append to a
  published version.

---

## 4. Flat (`legacy_flat`) vs JSON-only — how to choose

| | `legacy_flat=True` | JSON-only |
|:--|:--|:--|
| Model access | `SystemSettings.<name>` property (auto) | `settings.<group>_config['<name>']` |
| Import alias | auto (flat name accepted) | must add `elif` in `apply_system_settings_import` |
| Form handling | the same: `read()` and `pack()` of its step | the same; `get_system_config` needs manual routing |
| `get_system_config` exposure | via a gated `_should_apply_db_override` block | must read group dict and set flat key manually |
| Use when | the wizard/form edits it as a top-level control (most cases) | new opt-in flags where you want to avoid a model property |

Both still **must** be in `SYSTEM_SETTINGS_EXPORT_FIELDS`.

---

## 5. Where each piece lives (quick file map)

| Concern | File · symbol |
|:--|:--|
| Group default | `dlux/system/defaults.py` · `default_<group>_config()` |
| Validation | `dlux/system/normalizers.py` · `normalize_<group>_config()` |
| Choices / **export whitelist** | `dlux/system/constants.py` · `*_CHOICES`, `SYSTEM_SETTINGS_EXPORT_FIELDS` |
| Typed field | `dlux/system/schema.py` · `SYSTEM_SETTING_GROUPS` → `_field(...)` |
| Flat property generation | `dlux/models/settings.py` · `get_flat_config_fields()` loop (auto) |
| A step: fields, texts, layout, packing | `dlux/forms/settings_steps/<step>.py` · a `SettingsStep` listed in `STEPS` |
| What every settings form shares, and its save | `dlux/forms/settings_steps/base.py` · `SettingsFormBase`, `SettingsStepForm` |
| The form of the first setup | `dlux/forms/system_settings.py` · `SystemSettingsForm` |
| The address of a step, a step on a page | `dlux/views/settings_step.py`, `dlux/templates/dlux/setup/step_form.html` |
| Which step saves which key, older copies | `dlux/system/settings_keys.py` · `STEP_KEYS`, `MIRRORS` |
| Rules between steps | `dlux/system/settings_rules.py` · `RULES` |
| The locked save of the row | `dlux/system/settings_save.py` · `save_settings` |
| The mark of a window, two people in one step | `dlux/system/settings_mark.py` · `settings_mark`, `changed_since` |
| Import whitelist + apply | `dlux/utils/import_export.py` · `normalize_system_settings_import_payload`, `apply_system_settings_import` |
| Flat⇄group reconcile | `dlux/utils/config.py` · `expand_system_config_groups` |
| Runtime merge/expose | `dlux/utils/config.py` · `get_system_config` |
| Scripts of the steps | `dlux/static/dlux/setup/js/` · Step 7b4 |
| Strings | `dlux/translations/strings/en.py` + `ar.py` |
| `config.json` bootstrap | `dlux/utils/import_export.py` · `bootstrap_system_settings_config_json` |

---

## 6. Verification recipe (run before claiming it works)

Prove the **round-trip through the real save path**, not a direct dict write:

```python
from dlux.models import SystemSettings
from dlux.utils.import_export import apply_system_settings_import

s = SystemSettings.load()

# 1. Applies and persists via the import normalizer (exercises the whitelist).
apply_system_settings_import(s, {'show_audit_fields': True})
assert SystemSettings.load().show_audit_fields is True          # survives reload

# 2. Survives a save of a DIFFERENT settings step.
#    Bind settings_form(<another step>) and save; the flag must hold.

# 3. Reaches runtime config.
from dlux.utils.config import get_system_config
assert get_system_config().get('show_audit_fields') is True

# 4. Is in the export whitelist.
from dlux.system.constants import SYSTEM_SETTINGS_EXPORT_FIELDS
assert 'show_audit_fields' in SYSTEM_SETTINGS_EXPORT_FIELDS
```

Then run the full suite. See `dlux/tests/test_audit_visibility.py::SettingsPersistenceTests`
for the pattern that catches a whitelist drop.

---

## 7. Known traps (the things that actually bite)

1. **Not in `SYSTEM_SETTINGS_EXPORT_FIELDS`** — the #1 bug. The import normalizer
   whitelists to this tuple, so an unlisted key is dropped on export, import, and
   `config.json` bootstrap. The form's own values go through the same function, so the
   setting is not saved at all. **Always add it.**
2. **A setting of another step read from the form** — a window has no field of another step.
   Read it from `self.instance` or `self.context`, and for a script return it from `step_data()`.
3. **Tests that bypass the save path** — setting `layout_config` directly and
   asserting behavior tests nothing about persistence. It passes while the real
   feature is broken (it cannot see trap 1). Drive tests through
   `apply_system_settings_import` and the bound form.
4. **Unconditional DB override in `get_system_config`** — applying a value without
   `_should_apply_db_override()` materializes the whole group via `expand`, which
   can clobber a `settings.DLUX_CONFIG` override on an unconfigured system. Gate it.
5. **JSON-only key with no explicit exposure** — a property alone does **not** put a
   key into the flat `get_system_config()` dict. Read the group dict and set the
   flat key (the `show_audit_fields` loop).
6. **A field in `read()` but not in `pack()`, or the other way round** — it is shown and never
   saved, or saved from a blank. `dlux.tests.test_settings_save` saves each step on a filled row.
7. **Model/form/view/translations imports in `defaults.py`/`normalizers.py`** —
   breaks migration callables and startup with circular imports. Keep them leaf.
8. **Choice not validated in the normalizer** — always check membership in a
   `*_VALUES` set and fall back to the default, or garbage persists.
9. **Losing a value the page never posted** — a group pack that starts from the
   defaults drops every key without a control, and one that clears or reads a
   dependent outside `cleaned_data` wipes what the admin was only switching off.
   Start the pack from the stored group (see `NotificationsStep.pack()`), and add the switch to
   `tests-e2e/greyed_options_kept.test.mjs`, which switches its masters off and on
   again and compares the stored settings. See Step 7a2.
10. **No owner in `STEP_KEYS`** — the control is drawn and validated, the save answers
   "saved", and nothing is stored. See Step 5.
11. **JSON-only key not routed in `apply_system_settings_import`** — `legacy_flat`
   keys route via the generic setter; JSON-only keys need an explicit `elif`
   (mirror the `options_style` branch) or import/bootstrap silently skips them.

---

## 8. Related

### Catalogue preservation guard

The fields of a step class belong to that step, and `field_steps` of a form gives the number of
the step for each. The file input for setup-file import is the only field without one.
Run
`dlux.tests.test_settings_persistence` when adding or moving settings; it is
registered in `test_all.TEST_LABELS` and exercises every section, group boolean
leaves, partial imports, credential retention, explicit clears and stale writes.
The concurrent writer test additionally runs on PostgreSQL (skipped on SQLite).
`dlux.tests.test_settings_save` saves each step on a row where nothing is the
default and every column holds a key of another version, and compares the whole row.

### A rule between two steps

A condition that reads another step's settings, or changes them, goes into
`dlux/system/settings_rules.py` and not into the form's `clean()`. A rule is a function
that gets the row as it would be stored, the `RuleContext` and an `Outcome`:

- It names the `steps` whose save it runs for. The first setup runs every rule.
- To change a key it writes `outcome.changes[key]`, and the rule lists that key in
  `changes`; any other change raises `ValueError`.
- To refuse, it appends a `Refusal` with a field that the saved step shows, the key of
  the text and its English default. An error on a field of another step is not shown
  and stops nothing.

Rules run twice, while the form validates and again on the locked row, so they must
not write anything or depend on the request.

### Writing the row from other code

Use `save_settings(change)` from `dlux.system.settings_save`; never save what
`SystemSettings.load()` returned, which can be an older, cached copy. `change(row)` gets
the locked row, changes it and may run a second time after the password question; it
returns `False` when there is nothing to save. Name the columns in `update_fields`. A
settings page passes `person=request.user`, who has to be a superuser, and
`password=PasswordQuestion(request)`, and answers `SettingsRefused.password` with
`password_question()`. `test_settings_save` fails for a function that loads and saves the
row by itself.

- `ui-integration.md` — app-owned config namespace `extra_config['app']`
  ([Project-wide app config](ui-integration.md#project-wide-app-config)),
  `register_app_settings()` ([Settings tiles in Options](ui-integration.md#settings-tiles-in-options)),
  `DluxSetupPreview.registerAppPreview()` ([Previewing app settings](ui-integration.md#previewing-app-settings)).
- `reference.md` — runtime config keys.
- `developer-guide.md` — configuration layers, `ScopedModel`, startup patches.
- `docs/RELEASING.md` — tag-driven release + migration-safety rules.
