# Translations

DjangoLux uses `DLUX_STRINGS` dictionaries in `translations.py` files. The runtime
merges package, installed-app, project, and database override strings for the
current language; database overrides are for administrator edits, not a copy of the
entire discovered catalog.

## Project strings

Create a project or app `translations.py`:

```python
DLUX_STRINGS = {
    "en": {"billing_invoice": "Invoice"},
    "ar": {"billing_invoice": "فاتورة"},
}
```

Use stable semantic keys. Do not put raw HTML in translated form help or
notification strings: Crispy help text is unescaped. Translate labels and option
values separately when their meaning differs by context.

A lookup with a default — `DLUX_STRINGS.<key>|default:'…'` in a template,
`strings.get('<key>', '…')` in Python — falls back to that literal when the key is
absent. A missing key therefore renders English in every language with no error;
the [audit](#auditing-strings) is what finds it.

In Python, `get_strings()` returns the viewer's table as a dictionary of your own:
change it freely, nobody else sees it. Code that runs for every row of a list reads
`current_strings()` instead, the same table without the copy. It is read-only, and
DjangoLux builds it once per request and language:

```python
from dlux.translations import current_strings

def render_status(self, value):
    return current_strings().get(f"invoice_status_{value}", value)
```

`DLUX_LABELS` in the same file holds words for [suggestions](second-labels.md#word-lists): the texts that people type
into records, not those of the pages.

## Administrator overrides

The translation editor in the **Languages** setup step shows the discovered keys in
parts and opens on the first one. A project's own texts come first: a part for each app
with a `translations.py`, one for the texts of `DLUX_CONFIG`, one for texts only the
settings have. DjangoLux's own texts follow, a part for each component (Sign-in, Sidebar,
Email, Backups and so on), and **All parts** is last.

The editor persists only edited values in `language_config.translations_override`;
code-owned values remain the fallback. This makes imports portable and lets a
project upgrade its source catalog without copying stale rows into the database.

The rows reach the browser as data (`translation_table_data()`, in a `json_script`
block) and `dlux/setup/js/translations.js` draws 50 at a time, with **Previous rows**
and **Next rows** above and below the table. Pressed with the keyboard, either pair
leaves the focus on the one above, so Tab goes on into the new rows. The search looks
through the keys and the current texts of every part, and so do **Missing** and
**Overrides**: the list goes to **All parts**, each row names the part it belongs to, and
choosing a part narrows the hits for as long as it has any. With the search and the filter empty again, the part
from before is back. Where the table has little room, as on a phone, the texts of a row
stand below its key. An edited text is kept while the table
is searched, filtered or paged, and a row being edited stays in view until the search,
filter, part or page changes. Removing a language drops its texts from the save; adding
it again before saving brings them back. Each text box has the direction of its
language. A regional code such as `pt-br` uses the texts of its base language, `pt`. In
the first setup, the browser's Back button brings typed texts back with the rest of the
form.

`dlux/translations/parts.py` decides which part a DjangoLux text belongs to, by the words
its key begins with: `sidebar_reorder` and `form_sys_sidebar_audience` are both Sidebar. A
key none of the names fits goes to **General**. A new component needs its name in that
list, and a new part also a `translation_part_<id>` text in every language;
`test_translation_parts` fails when General grows beyond its limit, a part is empty or too
large, or a name is not used.

![A clinic's overview page in Arabic, mirrored from right to left](images/clinic-home-arabic.webp)

Language catalogs define the display name, direction, and optional flag. A language
is available to users only after an administrator includes it in the system catalog.
Keep the source string complete for both LTR and RTL languages; CSS handles
direction, while prose needs a deliberate translation.

## Strings in the browser

Every `dlux/base.html` page loads its language's strings as a script,
`/sys/api/strings/<lang>.<version>.js`, placed just before `base_head.js` and
carrying the page's CSP nonce. The script sets `window.DLUX_STRINGS` before any
other script runs, so scripts read it synchronously, directly or through
`window.dluxString(key, fallback)`. `window.dluxDeleteQuestion(name)` is the question to ask
before a delete, with the record's name when it is given. Pages do not embed the table; the
`dlux-strings-data` element `base_head.js` adds is only a
[compatibility shim](deprecation-countdown.md#embedded-strings-block) for scripts
that still parse it.

The script carries every text a project's own apps define, and every DjangoLux
text that a project app redefines or System Settings overrides in that language.
Of DjangoLux's other texts it carries only the ones DjangoLux's own scripts read,
listed in `dlux/translations/client_keys.py`; `scripts/client_strings.py`
regenerates that list from the shipped scripts, and `test_client_strings` fails
when it is out of date. A text a script reads that is not in the script gives
that script's fallback.

A project whose own scripts read further DjangoLux texts names them in the
`DLUX_CLIENT_STRINGS` setting; a name ending in `*` is a prefix:

```python
DLUX_CLIENT_STRINGS = ["sysbackup_title", "weather_*"]
```

The version is a digest of the bundled and app catalogs, the default language,
that language's administrator overrides and the list of texts sent, so the URL
changes whenever the script does. The response is sent with `Cache-Control: public, max-age=31536000,
immutable`: a browser fetches each table once and reuses it on every later page.
A request for an outdated version gets the current table with `no-cache`.
The route is open to anyone, the sign-in page included, sets no cookies and
skips the session, device and setup handling of `DluxMiddleware`.

A settings preview renders a draft the route cannot see, so a preview page embeds
its table instead, in a `dlux-strings-data` JSON block written with the
`json_script_utf8` filter (UTF-8 text rather than `\uXXXX` escapes);
`base_head.js` prefers that block when it is present.

## Labels and permissions

Model, section, route, and permission labels resolve through the same catalog.
Provide project keys for custom models and actions rather than hard-coding English
in a template or view. Per-language sidebar/Navbar labels are optional overrides: a
blank value falls back to the discovered translated route name.

## Auditing strings

`python manage.py dlux_translations` compares every project app's `translations.py`
with the code that reads it and prints one section per check:

| Check | Finds |
| --- | --- |
| `missing` | A key one language of a `translations.py` defines and another lacks. |
| `undefined` | A key looked up in code (`t()`, `lazy_t()`, `strings.get()`, `get_strings().get()`, `current_strings().get()`, `label_key`) or templates (`DLUX_STRINGS.key`, `{# #}` comments ignored) that no language defines, after following `STRING_ALIASES`. Shows the template `\|default:` text that users see instead. |
| `models` | `app_<label>`, `model_<model>` and `perm_<codename>` keys the permission manager and model labels read, for every non-English language (English falls back to verbose names). |
| `duplicates` | A key written twice in one dict literal (Python keeps the second silently), two apps defining one key differently (the app loaded last wins), and keys overriding a DjangoLux string (reported, never failing). |
| `same` | A non-English value identical to English, i.e. probably never translated. |
| `unused` | Opt-in (`--check unused`): keys with no reference, ignoring DjangoLux naming conventions, f-string prefixes and `<namespace>_<url name>` route keys. Heuristic; review before removing. |

Options:

| Option | Effect |
| --- | --- |
| `--lang ar` | Limits the audit to one language. |
| `--app catalog` | Limits the audit to one app. |
| `--check <name>` | Runs only the named checks. |
| `--json` | Machine-readable output for tooling. |
| `--fail` | Exits 1 when `missing`, `undefined`, `models` or `duplicates` finds anything (CI). |
| `--stub ar` | Prints every Arabic gap as paste-ready `"key": "English draft",  # TODO translate` lines, grouped by the file they belong in. |
| `--core` | Runs the same checks on DjangoLux's own `translations/strings/*.py` and package code. |

### DjangoLux's own catalogue

`dlux/tests/test_translation_coverage.py` fails the package build when:

- a key referenced in a template, in Python or in the tutorial script does not
  resolve in every shipped language;
- the language dicts in `dlux/translations/strings/` define different key sets;
- a `STRING_ALIASES` entry points at nothing.

Retired keys may resolve through `STRING_ALIASES` (`dlux/translations/aliases.py`)
instead of being defined directly. Keys a template deliberately presence-tests
(`footer_text`) are listed in that test's `_OPTIONAL_OVERRIDE_KEYS`. To run the
checks outside the suite, use `python manage.py dlux_translations --core`.

## Verification

Run `python manage.py dlux_translations --lang <code>`, then check an English and an
Arabic request after adding strings. Verify that controls with directional meaning
mirror correctly, especially navigation arrows, action rails, table pagination, and
titlebar/sidebars. See
[Developer Guide](developer-guide.md#translation-and-scope-behavior) for the runtime
resolver and [Template Customization](template-customization.md) for direction-safe
template patterns.
