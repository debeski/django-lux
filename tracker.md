# Project Tracker (django-lux) [Max 100 lines total]

This file is public. It holds product facts only: no names of people, projects, customers or
servers, no logins, no paths of a computer, nothing about who runs what.

## Part 1: Project Related
### Current Verified Snapshot:
- 2026-12-27 **1.21.0b4** (candidate): the sidebar is arranged by finger, notifications fit on a phone, the theme button does not flash. **1.21.0b3** (#280): two sign-in requests about one account at the same moment (backup codes, app codes, connected accounts, one session for each person, linked devices). **1.21.0b2** (#278): home screen icon of a site without a logo, problems first in the Operations window. **1.21.0b1** (#276): pages, tabs, filters and tables switch without a load, the page scrolls on phones, add to home screen, public pages without Bootstrap, large themes on shared rules, a project's own pages in place, old key names removed. Pairs with **Composer 1.14.0b2**; no migration since 1.20.0.
- 2026-12-26 **1.20.3 stable** (#273, #274), pairs with Composer 1.13.3, no migration: fields that need a permission of their own, row filters on the sections page and in the entries export, who hands out a preset, the ribbon preview for superusers; security fixes. A release skips the tests that its pull request passed on identical code (`scripts/ci_passed.py`).
- 2026-12-26 **1.20.0 stable** (#265), one additive migration (`0038_client_apps`), runs with Composer 1.11.0b1 or later: linked apps and devices, saves in a window without a page load, public modal, clean pictures, password once in ten minutes, backups counted by kind, an update that names its steps; security fixes (GHSA-fpfc-hm7v-c96r). 1.20.1 and 1.20.2 followed the same day with fixes.
- 2026-12-23 **1.19.0 stable** (#247) with **Composer 1.13.0**: `DLUX_KEY`, restore with another server's key, sessions kept in the database, stack schema 6 (the proxy sends downloads), optional HTTPS in the stack's Caddy, a check before every start. 1.19.1 to 1.19.4 are fixes.
- Older releases: `CHANGELOG.md`.
- Generated stacks: schema 6 (`worker` service, Composer agent and executor, no Celery inside DjangoLux). Inline installs need a runtime volume writable by the worker.
- Canonical runtime settings are `homepage_config` and `search_config`; legacy keys remain v1.x mirrors.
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
  - [ ] 1.21.0: stable after its betas; projects adapt their sticky bars before they take it.
  - [ ] 1.21.1: small fixes to interface texts, the PDF viewer's arrows, zebra stripes in the large themes and the compact ribbon.
  - [ ] 1.22.0: System Settings split (scripts and forms per step, form build speed), `DluxSortable`, `DluxTreeBuilder`, mobile bottom bar, sidebar lower toggle.
  - [ ] 1.23.0: ribbon smart overflow, table/card truncation, card/grid list view, on phones tables as list rows.
  - [ ] 1.24.0: audio, media tools, HTML transactional mail. 1.25.0: admin panel.
- **Backlog:**
  - [ ] Stale-route pruning stays import-only; revisit builder-save pruning only on a real stale-entry problem.
  - [ ] `update self` says "up to date" when the registry could not be read (Composer wrapper).
### One-line info about last verified Tests:
- 2026-12-27 1.21.0b3: the Python suite, its sign-in tests on PostgreSQL 17 too, the whole browser suite 804/804.
- 2026-12-27 1.21.0b2: the Python suite and the browser tests of the Operations window; on b1 the whole browser suite 803/803.
- 2026-12-26 1.20.3: the whole Python suite 5,390 OK (9 skipped), the whole browser suite 737/737 on its first beta, `release_check` bare + v1.20.2 + `--classify`.
### One-line info about last time edited Docs:
- 2026-12-27: neutral examples in `deprecation-countdown.md`, `ocr.md`, `document-files.md`, `reference.md` and others.
- 2026-12-26: `social-signin.md` and `adding-system-settings.md` (fields that follow a switch), `security-dsrp-1.md` (captcha name), `ui-integration.md` "Text in a form layout".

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
