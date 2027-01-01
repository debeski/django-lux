# Project Tracker (django-lux) [Max 100 lines total]

This file is public. It holds product facts only: no names of people, projects, customers or
servers, no logins, no paths of a computer, nothing about who runs what.

## Part 1: Project Related
### Current Verified Snapshot:
- 2026-12-31 **1.22.0b2**, the second beta of 1.22 (repairs only, no migration since 1.22.0b1), four additive migrations (`0039` to `0042`), runs with Composer 1.11.0b1 or later: what it holds is under "Incomplete Tasks" until the stable.
- 2026-12-29 **1.21.2 stable** = the accepted **1.21.2b3** (#290) renumbered, no migration, runs with Composer 1.11.0b1 or later: page switching Automatic / On / Off judged from the drawn page, the phone layout, deletes from a list page at the row's own address.
- 2026-12-29 **1.21.1 stable** = the accepted **1.21.1b1** (#285) renumbered, no migration, runs with Composer 1.11.0b1 or later: email off sends nothing, log retention runs by itself, "Full" notices list every change, a project's changed buttons reach list pages, High Contrast in dark themes, notifications in words; a security fix (sorting by a column that the code hides).
- 2026-12-28 **1.21.0 stable** = the accepted **1.21.0b4** (#283) renumbered, no migration since 1.20.0, pairs with Composer 1.14.0: pages, tabs, filters and tables switch without a load, the page scrolls on phones, add to home screen, the sidebar arranged by finger, public pages without Bootstrap, large themes on shared rules, a project's own pages in place, old key names removed; security fixes (requests about one account at the same moment, rows in the order of a hidden field).
- 2026-12-26 **1.20.3 stable** (#273, #274), pairs with Composer 1.13.3, no migration: fields that need a permission of their own, row filters on the sections page and in the entries export, who hands out a preset, the ribbon preview for superusers; security fixes. A release skips the tests that its pull request passed on identical code (`scripts/ci_passed.py`).
- 2026-12-26 **1.20.0 stable** (#265), one additive migration (`0038_client_apps`), runs with Composer 1.11.0b1 or later: linked apps and devices, saves in a window without a page load, public modal, clean pictures, password once in ten minutes, backups counted by kind, an update that names its steps; security fixes (GHSA-fpfc-hm7v-c96r). 1.20.1 and 1.20.2 followed the same day with fixes.
- 2026-12-23 **1.19.0 stable** (#247) with **Composer 1.13.0**: `DLUX_KEY`, restore with another server's key, sessions kept in the database, stack schema 6 (the proxy sends downloads), optional HTTPS in the stack's Caddy, a check before every start. 1.19.1 to 1.19.4 are fixes.
- Older releases: `CHANGELOG.md`.
- Generated stacks: schema 6 (`worker` service, Composer agent and executor, no Celery inside DjangoLux). Inline installs need a runtime volume writable by the worker.
- Canonical runtime settings are `homepage_config` and `search_config`; legacy keys remain mirrors until 1.26.0, the one release for every planned removal.
- Release channels are in use: classify, beta-first gate, `:beta` never moves backwards, GitHub release after PyPI, channel switch in the interface and on the command line. Not built: an automated reference stack and an acceptance job for published betas.
### Current Project Adopted Standards:
- Integrate settings with `from dlux.utils import dlux_settings; dlux_settings(globals())`; mount `dlux.urls` at root.
- Use Dlux-native UI primitives and feature-first static layout; backend authorization must match UI visibility and mutations are POST-only.
- Background work goes through `dlux.taskrunner`: declare with `@dlux.taskrunner.task` (DjangoLux's in `dlux/jobs.py`), send by name with `enqueue()`, ask `worker_alive()`; never import `celery` or `dlux.tasks` at a call site.
- Project images and fonts go through `ManagedAssetField`, never a raw `ImageField`/`FileField`; namespace isolates each pool and the field's own permission gates upload.
- `dlux.system` owns settings defaults/schema/normalizers; migration-history wrappers remain in `dlux.models`.
- Settings steps order controls per section: toggles, then selectors, then fields, then builders; a field sits in the step its subject belongs to, not its storage group. Builder catalogs hide Dlux-supplied system items behind a default-off Show system items switch.
- Project static files: plain `{% static %}` (versioned by `dlux_settings()`); `{% dlux_static %}` only where a project keeps its own static storage.
### Adopted Standards' rules and policies:
- Read/update this tracker each turn; retain under 100 lines; preserve user work. Repo agent rules live in committed `AGENTS.md`; `CLAUDE.md` only imports it.
- Check tags before changelog edits; tagged versions are immutable. Change code/config/docs and their changelog together.
- **Beta first, every release**: tag `vX.Y.ZbN`, accept it, then the stable (= accepted beta renumbered). A cross-repo floor names the other release's FIRST prerelease. Projects ship on stable versions only.
- **One release line**: fixes ship on `main` only, on `<line>/<work>` branches; projects upgrade to the current stable instead of backports.
- A release job that fails BEFORE anything is published: delete the tag, fix, re-cut the same version. Burn a version only when artifacts were published.
- Drive the run, not the helper: untested claims shipped bugs before (unregistered test modules).
### Cross-Cutting Audits if any:
- 2026-10-21 structural audit: theme overrides outside themes, settings/setup monoliths, base inline CSS. Import-cycle guards remain active.
- 2026-08-31 scoped-model audit: user-visible records using row isolation are scoped; remaining non-scoped tables are global, system or filtered by person, `GroupProfile.scope` managed by preset gates.
### Current Project's Unsolved Known Bugs:
- Composer 1.3.7 to 1.12.5 leaves the wheels of update checks in `/tmp` of `composer-agent`: `./start.sh update self`, then `./start.sh check --fix` with Composer 1.12.6 or later (its `docs/advisories/agent-temp-files.md`).
- A new project on a host with an old `debeski/composer:latest` in its Docker cache starts with that one, and its `check` fails on stack schema 6 until `./start.sh update self`.
- Every `manage.py` command runs Django's system checks, which take several seconds on a small server: the merged settings are rebuilt for each model name outside a request.
- `dlux.tests.test_deleted_rows` fails when `dlux.tests.test_models` ran before it in the same process; `test_all.py` passes because of its order.
### Incomplete Tasks:
- Features ship only in x.y.0; patches are fixes and changes to existing features; every release gets the tidy-up; DjangoLux stays project-agnostic.
  - [ ] Projects adapt their sticky bars before they take 1.21.
  - [ ] 1.22.0, in beta: a script, a form and an address for each settings step; one save for all settings (`save_settings()`); `DluxSortable` for Options cards, columns, sidebar, titlebar order, PDF pages and weather places; translation table in parts; `run_in_background` instead of the `use_celery` keys; homepage read from `homepage_config` alone; `DluxTreeBuilder` under the sidebar and navbar builders; tabs above the person's pages, the profile in three sections; Overview with pins, default order for every table, the small user menu (with Sections for whoever may open it) and the signature, the new Compact as the default style of Options, the ribbon's row of tools and the table header stay in view while a list scrolls, on phones too; the account pages and every file field have a phone layout; a bottom bar for phones; Save order; downloads and file names of lists; search with several words, linked names and an index over file texts; second labels (texts in the site's other languages): one list of all fields with a choice for the whole site and a look at the records, a main language for each field, search and an index of their own; migrations `0039` to `0042`; docs with pictures and a page per settings step.
  - [ ] 1.23.0, lists and windows: more tabs than fit in a list, truncated texts, cards or table, on phones tables as list rows, one Back button in windows.
  - [ ] 1.24.0: files and dates. 1.25.0: audio and video. 1.26.0: HTML mail, notices to people, media storage tools, the planned removals. 1.27.0: admin panel. 1.28.0: tests overhaul.
- **Backlog:**
  - [ ] Stale-route pruning stays import-only; revisit builder-save pruning only on a real stale-entry problem.
  - [ ] `update self` says "up to date" when the registry could not be read (Composer wrapper).
### One-line info about last verified Tests:
- 2027-01-01 Repairs from a stress test of 1.22.0b2 (many people at once, broken connections, wrong input, killed workers, updates and rollbacks): complete run on SQLite, PostgreSQL 17 and Django 5.2, and every browser test file (6,818 Python tests; 1,673 of 1,674 browser tests, the last one on a rerun), run again after the last review
- 2026-12-31 1.22.0b2: shortcuts in every keyboard layout, a release that waits for its own migrations and small repairs: the Python suite 6,716 OK on SQLite and PostgreSQL 17, also as one process and with Django 5.2; 164 browser test files, 1,613 of 1,614, the last one on 18 reruns; an update of a real project watched by a signed-in person, no error; gunicorn and `runserver`.
- 2026-12-30 1.22.0b1: the Python suite 6,700 OK on SQLite (52 skipped) and PostgreSQL 17 (4 skipped), also with all test modules in one process and with Django 5.2 on Python 3.12; 164 browser test files, 1,602 of 1,603, the last one on a rerun; the search on phones changed after that, with 48 files again.
- 2026-12-30 1.22 after the joint review: 15 findings about upgrades, second labels, settings windows, phones and texts repaired; the touched Python modules and browser files passed.
- 2026-12-30 1.22, second labels after the review of the main language: the Python suite 6,677 OK on SQLite (52 skipped), its files about second labels and search on PostgreSQL 17; 62 browser test files about second labels, settings, tables, forms, page switching, themes and phones.
- 2026-12-30 The file field low on every phone form (`docs/file-field.md`), after the review fixes: the Python suite OK on SQLite (47 skipped); 16 browser test files with file fields, windows, settings and themes, all passed; looked at in Safari's engine as well. Not seen on a real phone.
- 2026-12-30 The ribbon's tools and table headers that stay, without the side panel, after the review fixes: the Python suite 6,313 OK on SQLite (15 skipped); 68 browser test files, of which two fail as they did before (sorting at 360px, the columns window by finger) and the top search failed once and passed twice after.
- 2026-12-29 1.22 joined with 1.21.2b1: the Python suite 6,296 OK on SQLite (15 skipped); every browser test file passed on its last run, and after the review fixes the 62 files around the ribbon, forms and page switching again (724 tests).
- 2026-12-29 1.21.2: the same code as 1.21.2b3; `release_check` bare and against v1.21.1, docs tests, package build.
- 2026-12-29 1.21.2b3: the Python suite 5,546 OK on SQLite (10 skipped); the whole browser suite; the test site updated from beta 2.
- 2026-12-29 1.21.2b2: the Python suite 5,546 OK on SQLite (10 skipped); the browser suite 867 of 870, the other three after a fix; a real phone.
- 2026-12-29 1.21.2b1: the Python suite 5,546 OK on SQLite (10 skipped); the browser suite 855 of 862, the other seven after a fix or a new expectation; Safari on a simulated iPhone; a real project on the test site.
- 2026-12-29 1.21.1: the same code as 1.21.1b1; `release_check` bare and against v1.21.0, docs tests, package build.
- 2026-12-29 1.21.1b1: the Python suite 5,534 OK on SQLite (10 skipped) and on PostgreSQL 17 (3 skipped), the whole browser suite 830/830, `release_check` bare and against v1.21.0.
- 2026-12-27 1.21.0b4: the Python suite 5,476 OK, its changed parts on PostgreSQL 17 and Django 5.2, 6.0 and 6.1, the browser suite 809 of 810 (the last one on a rerun); a real phone.
- 2026-12-27 1.21.0b2: the Python suite and the browser tests of the Operations window; on b1 the whole browser suite 803/803.
### One-line info about last time edited Docs:
- 2026-12-29: `ui-integration.md` (names for notification categories and actions, High Contrast), `template-customization.md` (home screen links on public pages).
- 2026-12-27: `docs/settings/`, one page per System Settings step; neutral examples in `deprecation-countdown.md`, `ocr.md`, `document-files.md`, `reference.md` and others.

## Part 2: Global
### Global Standard Helpers, Shortcuts, Info, etc.:
- Generated proxies serve `/static/*` as `immutable, max-age=31536000`; every `{% static %}` URL carries the release, so updates reach browsers without a hard reload.
- Run generated Compose commands through `./start.sh`; inspect updater state through DB/runtime records, not web logs.
### Global Rulesets:
- Keep tracker, docs, and changelog grounded in verified code/runtime behavior.
### Agent Handoff Rules:
- Never alter tagged migrations. Never pin a beta in a project.
- Move/rename public paths only after downstream-usage checks; record compatibility shims in `docs/deprecation-countdown.md`.
### References and Links:
- Deployment: `docs/inline-updater.md`, `docs/composer-agent.md`, `docs/doctor.md`; settings: `docs/adding-system-settings.md`; release: `docs/RELEASING.md`.
