# Browser test harness

Seeding runs migrations with `run_syncdb=True` so registered fixture apps without
migrations have real tables. Backup tests create full archives and continue a
chosen chain rather than mocking successful backup creation.

Versioned dev tooling. `prune tests-e2e` in `MANIFEST.in` keeps it out of the wheel
and sdist, and only machine-local artefacts (`node_modules/`, `state/`, `shots/`,
`noise.json`) are gitignored,
so nothing here reaches a wheel, an sdist, CI, or the Python test suite. It is a
tool you run, not part of the package.

Two things live here: a screenshot-diff harness (`run.sh`) and functional
wizard tests (`node --test 'tests-e2e/*.test.mjs'`). They share the Django
bootstrap — `settings.py` + `seed.py` — because both need a real server against
a real database.

The screenshot harness was built to make the theme CSS de-duplication safe. That refactor touches 264
selectors shared across 7 themes, and CSS fails silently — a dropped token
renders a wrong colour, never an error. This catches that.

## Functional wizard tests

```bash
node --test --test-concurrency=1 'tests-e2e/*.test.mjs'
```

**`--test-concurrency=1` is required, not optional.** `node --test` runs each
test file in its own process in parallel, and every file's `seed.py` wipes and
rebuilds the same `state/` directory. Run them in parallel and the second file's
`before` hook dies — reported as four cancelled tests, which reads like a product
bug rather than a harness one. `npm test` inside `tests-e2e/` does this for you.

To run files side by side, give each run its own copy of the checkout and its own ports:
`E2E_PORT` is the Django server's, and `E2E_PORT_SHIFT` moves the fixed ports of the tests
that bring a small server of their own. Two runs on one of those ports wait forever.

`settings_alignment.test.mjs` opens every System Settings step in Options and in the
setup wizard, in English and Arabic at desktop, laptop and phone widths, clicks
through the choices that show or lock fields, and measures the drawn form with
`settings_layout_audit.mjs`: uneven gaps, half-empty lines, controls that are not
level, labels of another size, a missing line between two settings, anything wider than its
panel. Two tests name the small settings that share a line. One test opens every step in
all 12 themes and adds text contrast (`faint_text.mjs`), buttons and badges that
stay white in a dark theme, by a colour or a gradient (`white_boxes.mjs`), and switches drawn as boxes. A failure lists each
place as `rule: panel / setting (measure)`.

`phone_overlays.test.mjs` opens the menus of a phone and closes them by Back, a tap, Escape, a
link, a form and a window, and counts the steps in the history with `navigation.entries()`.

`large_text.test.mjs` turns Large Display on at 320 and 390px in English and Arabic: no page wider than
the screen, nothing wider than its card, and the search, the menus, dragging, the calendar, the tour and
the popovers of the settings builders on the screen, beside what they belong to.

`unsaved_guard_leave.test.mjs` leaves the page while a settings window holds a change: Back in place, on a
desktop and a phone, a load of the page, and the sign-out after inactivity.

`sticky_ribbon.test.mjs` scrolls a long, wide list (`/e2e-letters/`, whose `?shape=` draws two tables, two
ribbons, one written by hand and others) and DjangoLux's own pages, on phones and wide screens: the row of
tools and the table header stay, nothing jumps, and focus, links, filters, a calendar and menus work meanwhile,
readable in all 12 themes. `?box=` puts the list into a box of a project; windows, a tablet held upright, the
keyboard of a phone and the tour have cases of their own.

`search_words.test.mjs` searches a list (`/e2e-search/`) and the search at the top of the page for several
words: the group "Missing one word", the switch "Words / Exact text" by mouse, finger and keyboard, what is
remembered, the marks, 320px in both languages, and contrast in all 12 themes.

`updates_refused.test.mjs` starts the site with `DLUX_UPDATE_POLICY=inline` and a report of an application
update that also needs newer stack files, and reads the reason on the Updates card by mouse, finger, keyboard
and name, for an administrator and for somebody who may not update, in all 12 themes and in high contrast.

`greyed_options_kept.test.mjs` starts from `--every-option` (every main switch on and no
option under it at its default), switches each one off and on again with a save each time,
and compares `storedSettings()`: only the switch itself may change.

`settings_refused.test.mjs` starts from `signUpWithoutMail` (public registration and emailed
two-factor codes on, mail incomplete), scrolls Email Service and Access & Security down, and checks
that a refused save shows its reason beside Save and at the setting, that the setting is scrolled
into view with the focus in it, and that both are readable in every theme.

`settings_scripts.test.mjs` opens, changes and saves every settings step in English and Arabic,
and does the whole first setup. For each value a step reads from another one it has a test in its
window and one in the first setup, where the other step is there. It also puts two settings forms
on one page and counts the page's listeners after windows were opened and closed.

`settings_step_page.test.mjs` puts two settings steps on a page of the test project
(`/e2e-settings-steps/<step>+<step>/`): no shared id, each saved, refused or called off at the
password question while the other keeps what was typed.

`user_menu.test.mjs` measures the user menu from 360px to a desktop in English and Arabic with short and
long signatures, goes through it by keyboard, reads it in all 12 themes, writes a signature, follows the
tour, and checks a site with titlebar buttons and the ribbon under the strip of tabs on a phone.

`translation_table.test.mjs` follows own texts of the Languages step through search, filters,
pages, added and removed languages, a refused save, an uploaded settings file and Back to the
hidden field that is posted. It also goes through the parts by keyboard in English and Arabic, light
and dark, at desktop, tablet and phone width, where nothing of the table may be cut off.

`table_sorting.test.mjs` chooses the default sorting of a function view's list (`/e2e-volumes/`,
seeded with `volumes: true`) in the Tables and data step, by mouse, finger and keys, in English and Arabic,
on a phone and in all 12 themes, saves it and reads the list page.

`table_downloads.test.mjs` uses the Download button of a function view's lists (`/e2e-downloads/<shape>/`,
seeded with `downloads: true`) by mouse, keys and finger, in English and Arabic, on a phone and in all
12 themes, takes the files and opens a list whose download is refused.

`second_labels_shown.test.mjs` reads a list and a record's window in Arabic and in English (seeded with
`secondLabels: true`), saves a text through the window as the browser sends it, reads the log and looks for the letter behind a text whose main one is missing.

`second_labels_step.test.mjs` turns fields on in the list of the Tables and data step, one by one and together, by mouse, keys and finger: the bar, the line for
the whole site, the question before a main language changes, the look at the records, 320 pixels, Large Display and all 12 themes.

`automatic_labels.test.mjs` fills the records that are there, takes the texts away and keeps the site's own words in the
Tables and data step (seeded with `labelRecords: true`). `second_labels_people.test.mjs` gives a person's names and signature
in the profile and reads them in Arabic.

`second_label_pill.test.mjs` types into forms whose fields have a text in another language (`/labels/`, a project's
page) by mouse, finger and keys: each state of the pill, what is sent and stored, slow and wrong answers, groups, tables,
a window, 320 pixels and all 12 themes. `second_label_main.test.mjs` does it for fields with a main language: the places of the texts and
each way they change, with the table of cases that the Python tests read too (`dlux/tests/second_label_main_cases.json`).
`second_labels_phone.test.mjs` measures the pill and the settings of the fields in the layout
of phones, with Large Display too, and counts what stays behind on pages that are switched in place.
Both it and `table_sorting.test.mjs` ask `list_arrows.mjs` whether the text of a list ends before its arrow.

`shown_file_names.test.mjs` opens the window and the form of records with files, in English and
Arabic, light and dark, saves the file under the name of the naming rule, and opens it at its address.
A long name has to stay inside the form on a phone.

`table_downloads_step.test.mjs` switches those downloads on in the Tables and data step, presses the
tiles for the file fields, the Excel columns and the file names by mouse, keys and finger, reads the example and the
list afterwards, and checks that the popover is whole in sight at 1280x900, 1024x560 and on a phone,
in English and Arabic, light and dark, readable in all 12 themes, and works in the first setup.

`titlebar_order.test.mjs` puts the buttons of the Titlebar step in order with a mouse, a finger, the
keys and the buttons, and reads the order back from the hidden field, the draft page and a save.

`pdf_pages_order.test.mjs` does the same with the pages of the PDF editor in the dynamic modal
(`/e2e-pdf/`), reads the order back from what the save sent, and checks the cards in all 12 themes.
`weather_order.test.mjs` does it with the chosen places of the weather settings.

`save_order.test.mjs` moves cards whose order waits for "Save order" (`/cards/`, a project's page), by mouse,
finger and keys: Cancel, refused and unanswered saves, an order saved by somebody else, and every way of
leaving the page or the window. `DLUX_E2E_SHOTS=<folder>` keeps pictures of the bar.

`tree_builder.test.mjs` adds, nests, moves and names entries of the Sidebar and Navbar builders and
puts the tabs and buttons of the Ribbon builder in order: on a page, in the window and in the first
setup, by mouse, finger and keys, in English and Arabic. `menu_builder_formats.test.mjs` compares
what the three builders write, letter by letter, with `fixtures/menu_builders.json`, recorded with
the builders before them, so an earlier DjangoLux reads it.

`button_sides.test.mjs` opens the pages, every settings step and the dialogs at desktop width,
narrows them to a phone, in English and Arabic, and lists each group of buttons that was at the
inline end and fell to the start when its row wrapped (`button_sides.mjs` does the measuring).

`closed_menus.test.mjs` clicks and tabs through the pages and fails when a closed menu takes
either (`unseen_focus.mjs` lists the focus stops nobody can see). `phone_lists.test.mjs` checks
empty tables, sort links and the Options tabs on a phone.

`table_headers.test.mjs` presses the headers of a list by keyboard, mouse and finger: up, down and
back to the default order, in place, with Back, search, filters, pages and hidden columns between, in
English and Arabic. It also measures the arrows in all 12 themes.

`account_tabs.test.mjs` goes through the tabs over a person's own pages: in place, by keyboard, and
on a phone at 360, 390 and 430 px in English and Arabic, where the open tab has to be in view.
`account_sections.test.mjs` does it with the profile's sections, and follows a changed password and
a trusted browser back to the section they began in.
`account_phone.test.mjs` measures the same pages, a person's record and the forms of an account at 320
and 390 px in English and Arabic, with Large Text, and that a wide screen keeps its layout.
`modal_refused.test.mjs` saves forms with refused fields of every kind in a dynamic modal, on a phone
and on a wide screen: the error is in view with nothing over it, and the focus is in the field.

`file_field_phone.test.mjs` measures the file card in every kind of field and place at 320, 390 and
767 px, in English and Arabic, with Large Text, and compares the wide card with fixed numbers. The
fields are in `file_fields.py`; `DLUX_E2E_FILE_FIELDS=1` puts them at `/file-fields/`.

`options_compact.test.mjs` measures the rows of the Compact style of Options in English and Arabic from
1440 to 390 px, uses every setting from its row, puts seven shapes of a project's card in it
(`DLUX_E2E_OPTION_CARDS=all`) and reads the texts in all 12 themes. `startServer({ optionsStyle })`
gives the site a chosen style; without it Options is Compact, as on a site where nobody chose one.

`option_pins.test.mjs` pins from each style of Options, uses every setting and action pinned alone on
the Overview, puts the pins in order by mouse, finger and keyboard, and measures and reads the page
from 1440 to 360 px in both languages and all 12 themes.

`bottom_bar.test.mjs` sets a height for a bar at the bottom of the screen and measures that the parts
of a page move up by it, on a phone, a tablet and a wide screen, and that dialogs stay.
`bottom_bar_drawn.test.mjs` uses the bar itself: its places from 320 to 767 px, More, badges, the
sidebar that gives way, page switches in place, large text and all 12 themes.
`bottom_bar_step.test.mjs` builds its list in System Settings, saves it and looks at it on a phone.

`option_units.test.mjs` opens every setting and action of Options alone on a page of the test
project (`/e2e-option-units/<id>+<id>/`) that holds nothing but the files and windows it asks for:
it looks as on Options, works, saves once and ends with its markup.

`high_contrast.test.mjs` switches High Contrast on in all 12 themes and measures every text
and icon of five pages, then that the open entry, the open tab and a switch stand out.

`phone_fields.test.mjs` names every field under 16 px on a touch screen, which an iPhone zooms
into (`small_fields.mjs` does the measuring).

`smtp.mjs` is a local mail server for the tests that send one: it keeps what it receives and
refuses like a provider that wants a login. `startServer({ relayPort })` makes it the internal
relay of a site whose relay has no provider login (`email_status_line.test.mjs`).

Seven tests driving a real server and a real browser, in `wizard.test.mjs`. The
setup wizard writes system configuration and stays reachable after first boot,
so a defect there misconfigures a live deployment rather than a one-off
installer — and it had no tests at all.

They cover what only shows end to end: the language gate, step navigation,
`public_root` gating its dependent fields, that submit caches the form into
sessionStorage *before* validating, that a cached state is restored on load, and
that a configured system is redirected away from the wizard. Every test also
asserts the page reported no console errors or thrown exceptions — a wizard that
throws still renders plausibly, so the screenshots alone would not catch it.

Three behaviours worth knowing, all discovered by writing these:

- State lives in **sessionStorage**, not localStorage — session-scoped on
  purpose, so it survives a reload but not a new tab.
- It is written on **submit only**, not on keystrokes or step changes. A step
  change records the index in a dataset attribute, nothing more. A settings file
  is held by the server, so choosing one drops the copy.
- Dlux switches render the real `<input>` at 0x0 behind a styled control, so
  Playwright cannot click them. `setToggle()` sets `checked` and dispatches a
  bubbling `change`, which is what a real click produces and what the wizard's
  delegated handler listens for.

## Screenshot harness

```bash
./run.sh baseline    # before touching any CSS
./calibrate.sh       # once per machine — measures rendering noise
#   ... do the refactor ...
./run.sh current     # after
./run.sh compare     # exit 0 = clean, exit 1 = something moved
```

`compare` writes an annotated PNG per mismatch to `shots/diff/`.

## What it covers

11 pages x 12 themes = 132 screenshots per run.

Pages are in `routes.mjs`. Only real HTML pages qualify — several `/sys/.../manage/`
URLs return `application/json` modal payloads that a browser renders as raw text,
identical under every theme. `shoot.mjs` rejects any route that answers non-HTML,
redirects, or errors, so one can't be added back by accident.

## Design notes

Each is load-bearing; none is incidental.

**One page load per route, not per theme.** `base.html` emits a `<link>` for
*every* allowed theme, and the active theme is only a class on `<html>`. So the
harness sets the class and re-shoots — 12x fewer navigations, and it isolates the
CSS from the theme-preference plumbing, which is the point when only CSS is
changing.

**Two phases, two databases.** `system_setup_view` redirects away from the wizard
once `SystemSettings.is_configured` is true, and `DluxMiddleware` redirects
everything else *to* the wizard while it is false. The phases cannot share a
database, so `run.sh` seeds, shoots, reseeds inverted, and shoots again.

**The database is rebuilt every run.** Pages render live counters — active
sessions, activity-log rows — that the harness increments by logging in and
browsing. Without a fresh database each run, those drift and every page reports a
phantom diff.

**Digits are flattened to `0` before capture.** The Options page renders the
server clock, RAM used, and uptime. Rather than maintain a selector blocklist
that rots, every digit in every text node becomes `0`. Colour, weight, spacing
and geometry are still compared; only numerals stop varying.

**Viewport capture, not `fullPage`.** Chromium builds a full-page shot by
scrolling and stitching, repainting `position: fixed` layers at each step —
and `neon.css` puts two full-viewport fixed overlays on `<body>` (a scanline
gradient at `z-index: 9999`, a radial glow at `-1`). That made neon the only
theme that never settled, drifting to a different page each run. The viewport is
2400px tall so these pages fit in one unstitched capture.

**Animations removed, not zeroed.** `animation: none`, because neon's
`scanlines 10s linear infinite` still resolved to different frames at
`animation-duration: 0s`.

**Mouse parked and focus cleared.** The virtual mouse stays where the last click
landed, so the next page renders whatever sits under that point in `:hover`, and
the submitted button keeps `:focus`. Both are theme-styled.

## The noise floor

Skia rasterises blurred shadows non-deterministically, and the two themes that
lean hardest on them drift between identical runs:

| theme | text-shadow | box-shadow |
|---|---|---|
| neon | 46 | 137 |
| gothic | 15 | 67 |

Three fixes were tried and rejected, each because it cost real coverage:

- **Raise `--threshold`** until the noise vanishes — blunts colour sensitivity
  on all 108 images, which is the one thing this harness exists to detect.
- **Disable shadows at capture** — blinds it to the 492 `box-shadow`
  declarations the refactor has to convert to tokens.
- **A single global pixel floor** — the floor needed to cover neon (>2,000px)
  is ten times the faintest real regression measured (221px), so it would hide
  exactly the subtle breakage worth catching.

What is used instead: `./calibrate.sh` shoots the unchanged app several times
and records the worst drift *per image*, and `compare.mjs` holds each image to
its own ceiling (measured worst case + 50% headroom). On this machine:

```
images measured : 108
never drift     : 105     <- strict at zero, fail on the first pixel
drift at all    : 3       <- profile__neon 2,177 / reports__gothic 1,449 / backup__gothic 433
```

So 105 of 108 images are maximally strict, and only the three genuinely noisy
ones are relaxed — instead of every image paying for their noise.

Re-run `./calibrate.sh` after changing the machine, the browser, or the route
matrix. **Never after changing CSS**, or you bake a regression into the ceiling.

### Verified in both directions

Not assumed — tested. Injecting one wrong token (`--primal` in `dark.css`)
against a clean baseline:

```
identical            101
CHANGED                6      <- every dark page, 221 to 15,057 px, FAIL
```

Only `dark` pages flagged, no false positives on the other 101.

### Residual flakiness — read this before trusting a red run

The per-image ceilings do **not** fully settle `neon` and `gothic`, the two
shadow-heavy themes. Observed on completely unchanged CSS:

- five consecutive calibration runs reporting **zero** drift on all 108 images
- the very next run reporting 2,258 px on `options__neon`
- and the affected images differing run to run — `options__neon` +
  `reports__gothic` one time, `profile__neon` + `options__neon` the next

So it is intermittent and non-reproducible: roughly one or two of 108 images per
run, in the range 1,500-3,500 px, always in those two themes. Everything tried
against it (source-order freeze via `addInitScript`, `document.fonts.ready`,
pinned Skia flags, no stitching, per-image ceilings) reduced it without
eliminating it.

**How to read a result, then:** a refactor regression is *systematic* — it hits
the same component across many pages with an identical or near-identical pixel
count, because one token feeds many places. That is what the phase-03 pass
caught: exactly 23 px on seven different neon pages. Noise never does that; it
lands on one or two images with unrelated magnitudes and moves around between
runs.

Judge the **shape** of a red run, not just its exit code:

| pattern | reading |
|---|---|
| same count across several pages | real, investigate |
| one or two images, only neon/gothic, moves between runs | noise |
| any palette theme (light/blue/gold/green/red) at all | real — they have no glow to be noisy |

`shots/diff/` is always written. Look at it.
## Pictures of the docs

```bash
node tests-e2e/doc_pictures/take.mjs                 # every picture, a little over a minute
node tests-e2e/doc_pictures/take.mjs library-books   # one, or several by name
node tests-e2e/doc_pictures/take.mjs --list          # the names
```

It fills `docs/images/`, which the README and the docs link to. Look at each picture before
you commit it.

- **The projects are invented.** `doc_pictures/projects/` holds a library, a shop, a clinic,
  an engineering office and a language school, one Django app each. Their data is in
  `data.py`: made-up names, `example.com` addresses. Never put a real project, person,
  host, key or QR code there; this repository is public.
- **`pictures.mjs` is the list**: the site, the address, what to open first, the theme,
  language and size. A new picture is one line there and one link in a page. The docs test
  fails when a picture is missing, unused or has no alt text.
- **`LOOKS` in `data.py`** are the settings behind the showcase in
  `docs/system-configuration.md`.
- **The same picture every time.** Fixed window sizes, a clock that stands still
  (`picture_settings.py`), a seeded random generator and no animation. The browser may still
  round a column line by a pixel.
- **Set up like a real project**, through `dlux_settings(globals())` and with joined
  stylesheets. `dlux.tests.settings` alone lists the apps in another order and then shows
  other templates.
- **Nothing missing.** A page that lost a stylesheet, picture or script is loaded again, up
  to three times; after that the script fails and keeps the old picture.
- **Stand-ins.** These sites have no Composer, worker or internet. `picture_urls.py` answers
  for the weather, the providers' relay and the server's disk; `seed_site.py` writes the
  backups, the deployment check and the service list a real stack would have recorded.
- Each site has its own database under `doc_pictures/state/` and its own port from 8860
  (`E2E_PORT` moves it). Three sites run at once; `DOC_SITES_AT_ONCE=1` is gentler.

**To retake**, as `--list` marks them:

- after 1.21.1, the ones that show a fault fixed there: the arrows of the PDF viewer, the
  Operations window, and zebra stripes and button height in the restyled library;
- before 1.22.0 is released, all of them: run it without names. System Settings, the
  translation editor, Options, the sidebar and the phone layout change in that release.

## Page weight

```bash
node page_weight.mjs 7      # 7 cold loads per page, medians
```

Prints what the sign-in page, two list pages and Options download (HTML, JS,
CSS, script count) and Chromium's script and task time for a fresh tab up to
network idle, plus DOMContentLoaded and load measured from the end of the HTML
response. Run it before and after a change to the page shell; it boots its own
server like the functional tests.

## Files

| | |
|---|---|
| `run.sh` | orchestrator — seed, serve, shoot, tear down |
| `routes.mjs` | the page x theme matrix, viewport, credentials |
| `shoot.mjs` | capture; rejects non-HTML routes |
| `compare.mjs` | pixel diff, per-image ceilings, exit code |
| `calibrate.sh` | measures this machine's rendering noise -> `noise.json` |
| `settings.py` | Django settings (file-backed sqlite; the suite's is in-memory) |
| `seed.py` | rebuilds the database; `--unconfigured` for the setup phase |
| `page_weight.mjs` | bytes and script time per page (see Page weight) |
| `state/` | sqlite + server log (disposable) |
| `shots/` | `baseline/`, `current/`, `diff/` |

Requires the repo's `.venv` and Node (installed via Homebrew; Chromium via
`npx playwright install chromium`).
