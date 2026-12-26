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
| A **framework-level** setting that ships with dlux, belongs to a settings group (layout, auth, titlebar…), and is exposed to every project | The full pipeline **in this document** | this file |

If you are building on top of dlux in your own project, you almost always want the
**app-config namespace** — it needs zero framework edits, is superuser-guarded,
audit-logged, size-capped, and gives you an Options tile for free. Do **not** patch
the dlux internals below just to store one project flag. The rest of this document
is for changes to the `dlux` package itself.

---

## 1. The mental model

Framework-owned Extra Features flags can use a top-level namespace inside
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
first and keep explicit bidirectional mirrors for one major-version window.
`homepage_config` and `search_config` are the reference implementations: their
inline-safe migration provides database defaults, runtime resolution promotes
pre-upgrade values without a data migration, `SystemSettings.save()` synchronizes
old and new storage, import/runtime expansion accepts grouped aliases, and every
temporary path is listed in `docs/deprecation-countdown.md`.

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
SystemSettingsForm (POST)
  → clean_<name>()                     validate/preserve per-step   (forms/system_settings.py)
  → SystemSettingsForm.save()          packs group dict + normalizes (forms/system_settings.py)
  → SystemSettings.<group>_config = …  persisted JSON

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

`SystemSettingsForm` reads the registry schema to hydrate initials and pack cleaned
split fields back into normalized groups for the scalar groups in
`_SCHEMA_SIMPLE_CONFIG_GROUPS` (`auth_config`, `registration_config`, the legacy
`public_root_config`, `layout_config`, `client_ip_config`, `backup_config`) and for
`tables_config`. The builders for email secrets, notifications, login hero copy,
titlebar, sidebar, navbar, logging, profile, language catalogs, theme, and font
pickers are custom.

The single most important line: **`normalize_system_settings_import_payload`
whitelists the payload to `SYSTEM_SETTINGS_EXPORT_FIELDS` and silently discards
every key not in that tuple.** Export, import, *and* first-launch `config.json`
bootstrap all pass through it. If your key isn't listed, it evaporates on any of
those paths.

`sidebar_config` and `navbar_config` get a second check on the same path: they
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

### Step 5 — Form field (`forms/system_settings.py`, `SystemSettingsForm`) — FIVE edits
1. **Declare** the field near the other group fields:
   ```python
   show_audit_fields = forms.BooleanField(required=False, initial=False)
   ```
2. **Add to `Meta.fields`** and to the per-step
   field partition list. Both. (Trap 6.)
3. **Label + help** in `__init__` from `DLUX_STRINGS`:
   ```python
   self.fields['show_audit_fields'].label = s.get('form_sys_show_audit_fields', 'Show audit fields')
   self.fields['show_audit_fields'].help_text = s.get('help_sys_show_audit_fields', '…')
   ```
4. **Render** it in the step layout via `build_settings_toggle_field(self, 'show_audit_fields', css_class='col-12 col-lg-6')`,
   inside the section it belongs to. Each top-level `<h6 class='fw-bold my-3'>` heading of a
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
5. **`clean_<name>()`** using the preservation helper with the **correct step index**:
   ```python
   def clean_show_audit_fields(self):
       return self._clean_preserved_toggle('show_audit_fields', SETUP_STEP_TABLES, False)
   ```
   Pass the step's named index (`SETUP_STEP_<slug>` from `dlux/system/constants.py`,
   positions in `SETUP_STEPS`), never a literal. If it's wrong (or you skip the
   helper), saving *any other* step reads the absent checkbox as `False` and wipes
   your value (Trap 2). Choice/text fields have `_clean_preserved_choice` /
   `_clean_preserved_text` equivalents.
6. **Pack on save**: in the layout-group build block, add the key
   to the dict that becomes `layout_config`, preferring an already-present grouped
   value then the cleaned flat value:
   ```python
   'show_audit_fields': bool(layout_config.get(
       'show_audit_fields', self.cleaned_data.get('show_audit_fields', False))),
   ```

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

**Put the field in the step it belongs to by subject, not by storage.** Record
visibility is stored in `layout_config` but lives in *Access & Security*, because
it answers who may see a record rather than how a page looks. The storage group
and the wizard step are independent. The import review groups fields by the step
whose layout renders them (`settings_diff.review_groups()`, from
`SystemSettingsForm.field_steps`), so moving the field in the layout moves it in the
review too. Only a storage field that no single control renders needs an entry in
`settings_diff.UNOWNED_FIELD_STEPS`.

### Step 7a2 — Dim a master toggle's dependents, don't hide them

**Step master toggles** dim and disable their dependent settings rather than hiding
them, so an admin can see what enabling the step will restore. A dimmed dependent
also carries a `data-dlux-tooltip` naming the control that enables it
(`setDependentFieldEnabled()` in `setup/js/dom.js`).

For a field that needs one switch, build its `Div` as
`Div(Field('<field>'), **self._needs_switch('<switch field>', '<css classes>'))`
(`system_settings_groups/layout.py`). The server draws the first state and
`initSwitchDependents()` in `setup/js/dom.js` follows the switch; no script of its own is
needed. A field the server locks for another reason (`field.disabled`, such as a missing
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
`SettingsBoundField` answers with the stored value for each of them. A name in the list
that was posted anyway counts as posted. A dependent needs nothing of its own for this,
as long as it is disabled in the page and is a field of the form; read it from
`cleaned_data` or with `form[name].value()`, not from `form.data`.

Since the value stays, the code that uses it must check the master toggle too: a kept
email default applies only while the email channel is on.

What the admin typed survives a refused save through a copy the page keeps in
`sessionStorage` (`setup/js/state.js`), because the server never sends a password back.
A step opened in the dialog takes that copy only when the server marked the form
`data-dlux-refused`; any other opening drops it and shows what is stored, so one admin
cannot save old values over another's change. `base/js/base_head.js` drops what is left
on the next signed-in page. Only the first-run wizard restores its copy after a reload.

### Step 7b — Bind a visible widget (choice fields)

A choice field declared with `widget=forms.HiddenInput()` — the house pattern for
`options_style`, `row_actions_style` and the ribbon keys — is **invisible** until
`_bind_choice_selector_widget()` attaches a `DluxChoiceSelectorWidget` in
`__init__`. Skip that and the setting still posts, still normalizes and still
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
- Update `docs/` (the topic doc, `reference.md` and `FEATURES.md` as relevant),
  `CHANGELOG.md`, and `tracker.md`. Check `git tag` first — never append to a
  published version.

---

## 4. Flat (`legacy_flat`) vs JSON-only — how to choose

| | `legacy_flat=True` | JSON-only |
|:--|:--|:--|
| Model access | `SystemSettings.<name>` property (auto) | `settings.<group>_config['<name>']` |
| Import alias | auto (flat name accepted) | must add `elif` in `apply_system_settings_import` |
| Form handling | flat field + `clean_<name>` | flat field, but pack + `get_system_config` need manual routing |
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
| Form field / clean / save | `dlux/forms/system_settings.py` · `SystemSettingsForm`; per-step clean mixins in `dlux/forms/system_settings_groups/` |
| Per-step preservation | `dlux/forms/system_settings_groups/shared.py` · `_clean_preserved_toggle/_choice/_text` |
| Import whitelist + apply | `dlux/utils/import_export.py` · `normalize_system_settings_import_payload`, `apply_system_settings_import` |
| Flat⇄group reconcile | `dlux/utils/config.py` · `expand_system_config_groups` |
| Runtime merge/expose | `dlux/utils/config.py` · `get_system_config` |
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

# 2. Survives a save of a DIFFERENT settings step (exercises preservation).
#    Bind the form in single-step mode for another step and save; the flag must hold.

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
   `config.json` bootstrap. Symptom: setting saves via the form but "turns itself
   off on its own" whenever any settings step is saved. **Always add it.**
2. **Wrong/missing step index in `clean_<name>`** — `_clean_preserved_toggle` needs
   the correct 0-indexed step. A checkbox is absent from POST both when unchecked
   *and* when another step is being saved; without preservation the second case
   writes `False`. Use the helper, pass the right index: the step whose block in
   `layout.py` renders the field. `dlux/tests/test_settings_step_anchors.py` fails
   when a toggle, choice or text helper names any other step.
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
6. **Adding to only one `Meta.fields` location** — `SystemSettingsForm` lists fields
   in `Meta.fields` *and* in the per-step partition. Miss one and the field either
   isn't saved or isn't rendered in its step.
7. **Model/form/view/translations imports in `defaults.py`/`normalizers.py`** —
   breaks migration callables and startup with circular imports. Keep them leaf.
8. **Choice not validated in the normalizer** — always check membership in a
   `*_VALUES` set and fall back to the default, or garbage persists.
9. **Losing a value the page never posted** — a group pack that starts from the
   defaults drops every key without a control, and one that clears or reads a
   dependent outside `cleaned_data` wipes what the admin was only switching off.
   Start the pack from the stored group (see `notification_config` in
   `SystemSettingsForm`), and add the switch to
   `tests-e2e/greyed_options_kept.test.mjs`, which switches its masters off and on
   again and compares the stored settings. See Step 7a2.
10. **JSON-only key not routed in `apply_system_settings_import`** — `legacy_flat`
   keys route via the generic setter; JSON-only keys need an explicit `elif`
   (mirror the `options_style` branch) or import/bootstrap silently skips them.

---

## 8. Related

### Catalogue preservation guard

The form derives section ownership from the crispy layout's field names
and named HTML controls. Every editable field must have an owner; the file input
for setup-file import is the only explicit exception in the catalogue
regression. A builder that emits its transport input only in the active section
declares that input in `forms/system_settings_groups/ownership.py`.

Inactive fields are disabled and removed from bound data before validation;
field-level cleaners must still preserve dependent controls and validate the
active section. Do not trigger validation during form construction. Run
`dlux.tests.test_settings_persistence` when adding or moving settings; it is
registered in `test_all.TEST_LABELS` and exercises every section, group boolean
leaves, partial imports, credential retention, explicit clears and stale writes.
The concurrent writer test additionally runs on PostgreSQL (skipped on SQLite).

- `ui-integration.md` — app-owned config namespace `extra_config['app']`
  ([Project-wide app config](ui-integration.md#project-wide-app-config)),
  `register_app_settings()` ([Settings tiles in Options](ui-integration.md#settings-tiles-in-options)),
  `DluxSetupPreview.registerAppPreview()` ([Previewing app settings](ui-integration.md#previewing-app-settings)).
- `reference.md` — runtime config keys.
- `developer-guide.md` — configuration layers, `ScopedModel`, startup patches.
- `docs/RELEASING.md` — tag-driven release + migration-safety rules.
