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

`greyed_options_kept.test.mjs` starts from `--every-option` (every main switch on and no
option under it at its default), switches each one off and on again with a save each time,
and compares `storedSettings()`: only the switch itself may change.

`button_sides.test.mjs` opens the pages, every settings step and the dialogs at desktop width,
narrows them to a phone, in English and Arabic, and lists each group of buttons that was at the
inline end and fell to the start when its row wrapped (`button_sides.mjs` does the measuring).

`closed_menus.test.mjs` clicks and tabs through the pages and fails when a closed menu takes
either (`unseen_focus.mjs` lists the focus stops nobody can see). `phone_lists.test.mjs` checks
empty tables, sort links and the Options tabs on a phone.

`high_contrast.test.mjs` switches High Contrast on in all 12 themes and measures every text
and icon of three pages, then that the open entry, the open tab and a switch stand out.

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

9 pages x 12 themes = 108 screenshots per run.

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
