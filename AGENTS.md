# django-lux — package development

This is the UI Platform itself (`dlux`), not a consumer project. The ecosystem
conventions for projects that *consume* dlux apply here too:

@~/.claude/dlux.md
@../AGENTS.private.md

Both imports are local files outside the repo, so a fresh clone or a cloud session
cannot read them. The second one holds what must not be public: the names of the projects,
logins, customers, and what waits for the owner. The rules below are therefore self-contained — keep them that way.

Project state, tasks and known bugs: see `tracker.md`.

## What DjangoLux is (owner, 2026-12-27)

A **UI Platform**: a shared UI/UX base that many projects use with few code changes and few
image builds. Call it that, not a framework. Weigh every design by three questions:

- **Own parts.** Can DjangoLux do it without a new third-party dependency? Its task runner
  replaced Celery, and Composer's agent the Docker socket proxy.
- **Modular and dynamic.** Can it be switched off, and is it chosen in settings instead of code?
- **For every project.** Nothing is built for a single purpose or project.

## Package-development rules (do not move to `~/.claude/dlux.md`)

- **Feature isolation.** Start every feature release or independently releasable
  workstream from the current verified `main` on its own dedicated branch before
  changing code, docs, changelog, or version metadata. Keep one feature per branch;
  do not develop features directly on `main` or reuse another active feature's
  branch. Merge only after that branch's implementation, docs, and tests pass;
  perform shared release versioning and tagging after selecting work for integration.
- **Branch names.** Name a branch `<release line>/<work>` in snake_case, for
  example `1.13/operations_panel` or `1.14/table_builder`. Its checkout directory
  is the last path segment (`../operations_panel`).
- **Release line: 1.19; the 1.17 fix line is closed after 1.17.4** (owner,
  2026-12-09). New features ship only in minor releases (`x.y.0`); patch releases
  carry fixes and changes to existing features only (owner, 2026-12-07). The roadmap
  and its release order are in `tracker.md`. Fixes to 1.19 ship on `1.19/<work>`
  branches, the next features on `1.20/<work>`. Composer 1.13.0 pairs with DjangoLux
  1.19.0, so its work ships on `1.13/<work>` (owner, 2026-12-09). ScanLink 1.0.0
  comes with DjangoLux 1.20.0 (owner, 2026-12-23).
  Consumer releases stay postponed until the owner resumes them (owner,
  2026-12-09). 1.18.0 drops Python 3.11; 3.15 waits for an onnxruntime build. DjangoLux
  owns the task manager since 1.16.0; 1.18.0 removes Celery and its compatibility
  layer, and generated stacks stop installing it.
- **Retire merged branches without asking.** Once a branch is merged into `main`
  and safe to discard, retire it: move its ignored leftovers (`.xclude/`, venv
  links, e2e state and screenshots) into
  `main/.xclude/retired-worktrees/<date>/<checkout>/`, `git worktree remove` the
  checkout, and delete the branch locally and on GitHub. Stop and ask only when
  something blocks it (unmerged commits, a conflict, uncommitted work). This
  overrides any personal rule asking for approval before each worktree removal.
- **Sibling repos stay in step.** `app-composer` (stack contract, manifest
  `requires` keys, updater/ops protocol, relay operations, maintenance page) and
  `app-scanlink` (the ScanLink protocol behind `window.DluxScan`) follow DjangoLux
  in the same release cycle, under the same branch and retirement rules (each has
  its own `AGENTS.md`). A DjangoLux change that needs them ships with their paired
  beta, accepted together on `testbed-dlux`. The DLB viewer (`tools/dlb-viewer`)
  already ships through this repo's release flow.
- **The scaffold and Composer stay in line** (owner, 2026-11-25: "imperative").
  `dlux/scaffold/templates/project/` and Composer's `check` / `check --fix` describe
  the same stack. A change to its shape (services, stamps, proxy config, wrappers,
  image labels, the resident block) lands in both in the same paired release. Before
  tagging a paired beta, run Composer's `scripts/scaffold_alignment.py` against this
  checkout; it must report `aligned` (see `docs/RELEASING.md`).
- **This repository is public**, this file and `tracker.md` included (owner, 2026-12-27).
  Internal working rules belong here. Private and personal things belong in
  `../AGENTS.private.md`, beside the checkouts and outside Git: names of private or
  government projects, customers, colleagues and servers, logins, paths of a computer, who
  runs what. None of them goes into a file, commit message, pull request or release text;
  write "a project". `dlux/tests/test_private_names.py` checks every tracked file where the
  list of names is present.
- **Consumers ship stable only.** Consumer projects (`../project-*`) are committed,
  tagged and published only against published stables of DjangoLux, Composer and
  ScanLink: never a `bN` pin, a `:beta`/`vX.Y.ZbN` image or a beta
  `.composer-channel`, even though one of them doubles as the testbed app. Betas are
  accepted on testbed stacks through compose-level means (source
  mounts, `build-app.sh --wheel` overlays, beta-channel inline updates) that are
  never committed to a consumer. A consumer bumps its DjangoLux pin only after the
  stable is published.
- **Downstream first.** Before moving or renaming a template, static file or public
  symbol, grep the consumer projects (every `../project-*` folder beside this
  repository), shim whatever they import, and
  record it in `docs/deprecation-countdown.md` + `dlux/tests/test_downstream_compat.py`.
- **Import cycles.** `scripts/import_cycles.py` is the detector;
  `dlux/tests/test_import_graph.py` guards it. The function-scope imports are
  load-bearing mitigation for real cycles, not clutter — do not promote them to
  module scope blindly.
- **Docs are same-turn, in the doc that owns the subject.** Any change to a feature,
  schema, setting, API, env var or setup step updates its topic doc under `docs/` in
  the same turn. Edit the section that describes the behaviour; never append a
  release blurb to the top or bottom of a doc. `reference.md` only gains a lookup
  entry (command, route, template tag, helper, config key) and `FEATURES.md` only
  gains or loses a line when a capability is added or removed. A new doc gets a line
  in `docs/README.md`.
- **One doc file per feature** (owner, 2026-12-27). Each feature has its own file under
  `docs/`, and one parent file lists them all, grouped by what they are for and where they
  are found: `docs/FEATURES.md` for the platform, `docs/system-configuration.md` for the
  System Settings steps. A new feature gets a new file and a line in its parent, never a
  section in a page about something else. Pages from before the rule that still hold
  several features are split when they are next reworked.
- **Every setting is explained.** Each System Settings step has a page in `docs/settings/`
  with every toggle, field, selector and builder. `test_docs_hygiene.py` fails when a
  field has no line there.
- **Pictures are taken by a script.** The ones in `docs/images/` come from invented
  projects (`tests-e2e/doc_pictures/`), never from a real one. Change the script and take
  the picture again; see `tests-e2e/README.md`.
- **The manual describes the present.** No version narration ("since", "before",
  "until", "now"), beta or candidate notes, dates or acceptance evidence in `docs/`.
  Release history goes in `CHANGELOG.md`, evidence in `.xclude/validation/`.
  Allowed: "requires Composer X or later" facts, migration numbers a reader needs,
  removal targets in `deprecation-countdown.md`, and the release docs (`RELEASING.md`,
  `stack-schema.md`). `dlux/tests/test_docs_hygiene.py` enforces links, anchors,
  index coverage and no prerelease tokens.
- **Outbound network calls.** Never open a connection to a public host from code
  that runs in `web` or `worker`; route it through the Composer relay
  (`docs/outbound-requests.md`). New features that need the internet ship as relay
  operations, not as a `worker` `egress` requirement. The relay shipped in
  DjangoLux 1.10.0 (`dlux.relay`) with Composer 1.6.0.
- **Removed/deprecated APIs** are tracked in `docs/deprecation-countdown.md` with a
  removal target version — keep it current.

## Security

- dlux must always stay CSP compliant. Any security-sensitive change follows DSRP-1 (`docs/security-dsrp-1.md`).
- Shipped templates have no inline `<script>` bodies, inline event handlers, `style=""` attributes or `javascript:` URLs.
- Every `<script>` carries `nonce="{{ request.csp_nonce }}"`. Pass data to JS with `json_script` or `data-*` attributes.
- Never use `eval`, `new Function` or string timers.
- UI visibility is never authorization. Enforce the same permission on the backend, through `user_matches_permission_token()` rather than ad hoc `is_staff` checks.
- State-changing security flows are POST-only.
- All user-facing strings go through the DjangoLux translation catalogs. Templates, CSS and JS stay theme-, language- and RTL-aware.
- Deployments sit behind Caddy, which terminates TLS. Keep `SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")` in the scaffolded settings so secure cookies, redirects and CSRF work.

## Releases

- Read `docs/RELEASING.md` before touching versions or the changelog. The only version source is `version` in `dlux/release-manifest.json`.
- Every stable release is a beta first (`vX.Y.Zb1`). Never tag or push without my OK.
- Work that isn't released yet goes under `## Unreleased` in `CHANGELOG.md`.
- **`WHATS_NEW.md` is the changelog for normal people** (owner, 2026-12-27). Every stable version gets one row
  there: what it is (new, improvements, bug fixes, security fixes) and one short sentence without code names. A new
  feature or big change also gets a line in its release line's list. Long fix entries become "bug fixes" there; the
  detail stays in `CHANGELOG.md`. `test_whats_new` fails when a stable version has no row.
- Set the manifest's migration and inline-install fields as RELEASING.md describes.
- For updater or migration changes, run `python -m dlux.updater.release_check --base-tag <last stable tag>`.
- Before tagging, also run `python -m dlux.updater.release_check` with no arguments, then `python -m build` and `twine check`: that is what the release's build step runs, and only the bare form validates the manifest's image and migration baselines.

## Checks

Run these with the repo's own interpreter (`.venv/bin/python`); a bare `python` may
not have Django installed.

- `DJANGO_SETTINGS_MODULE=dlux.tests.settings .venv/bin/python -m django check`
- `.venv/bin/python dlux/tests/test_all.py` (add `--parallel auto` for a run about three times faster; it needs `tblib` in the venv)
- For scaffold changes: `.venv/bin/python -m dlux startproject myproject` and `.venv/bin/python -m dlux startapp billing --register`
