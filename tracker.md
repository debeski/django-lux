# Project Tracker (django-lux) [Max 100 lines total]
## Part 1: Project Related
### Current Verified Snapshot:
- 2026-12-03 **1.17.1 stable** (#141 `5620f26`, tag `v1.17.1`, run 47103882361, PyPI + GitHub Latest) = accepted 1.17.1b3 (b1 #129–#134: E30 public fonts, stack-layout gate, E31 Composer-floor error, cache-outage 503 logging; b2 #135–#137: N1 Arabic command isolates, dark-theme muted colour, F9 legacy degrade; b3 #139: L1/L2 AA contrast). Paired with Composer 1.12.1. Acceptance: `testbeds/dlux/.xclude/1.17.1b{1,2,3}-*`.
- 2026-12-07 **1.17.2 stable published** (tag `v1.17.2`, stable release run 47761412974 green, PyPI + GitHub Latest); stable testbed acceptance and core-feature stress passed. Report: `testbeds/dlux/.xclude/1.17.2-stress-2026-12-07/report.md`. The run deleted the testbed's pre-update backup by mistake (no copy left); its acceptance batch `dlux-1-17-2-acceptance` and a manual DLB snapshot are still in the testbed.
- 2026-11-28 **1.17.0 stable** (#127 `016010f`, tag `v1.17.0`, PyPI wheel `ff5c4466…` = GitHub asset, GitHub Latest) = accepted 1.17.0b3 renumbered: first stable of the fix line, every break-it round 1 + 2 finding (10 Highs) and the 1.16 known bugs; pdf.js 6.5.438; staff screens `style-src 'self'`; new projects nonce-only CSP, no default admin password, random `POSTGRES_PASSWORD`, wrapper 8; `Django>=5.2`; Composer floor `>=1.11.0b1`.
- 2026-11-25 **1.16.6 stable** (#123 `ef49ed6`, tag `v1.16.6`, run 45576364337, PyPI `3df91283…`, GitHub Latest) = 1.16.6b1 (#122) renumbered: `{% static %}` URLs versioned by `dlux.static_storage.VersionedStaticFilesStorage` (set by `dlux_settings()`, opt-out `DLUX_VERSIONED_STATIC`), early `dlux:dynamic_modal:open` requests kept, session kept after a password re-hash (`dlux.guards.check_own_password()`). Accepted on testbed-dlux (Updates card, gen 134, RECORD = PyPI).
- Siblings: **Composer 1.12.1** stable 2026-12-03 (composer#85, tag `v1.12.1`, run 47103893101, `:latest` = `:v1.12.1` `1feec947…`, signed, GitHub Latest) = accepted 1.12.1b2 + python base bump (#76): orphan containers, update-policy repair leaves `db`, stepping stone honours the image floor, E26 pin restore, S4 relay thread, `composer_floor` codes + stack gate, `celery-env`/`exec` drift, no redraw codes off a TTY. **ScanLink 0.8.1** stable (2026-11-28; Windows-host checks never run).
- Consumers: **CRM sales v0.14.0 on 1.17.0 is next** (owner 2026-11-28; Consumer Products Rollout prepares it; a customer stack is still schema 4 with no `worker`, so its 1.15→1.16 card update left the maintenance flag up: owner given `.\start.ps1` steps, then `check --fix` adds `worker`). Consumers: all six released on 1.16.3 (2026-11-24). Trademarks v2.2.2 on 1.16.5 waits for the owner's OK in its session. Decrees, Archive, CRM gov, CRM sales and eservices skip 1.16.5 and move on 1.16.6 stable (plan-consumer-moves session).
- Generated stacks: schema 5 (`worker` service, Composer agent/executor/proxy, no Celery inside DjangoLux); non-root phase 1 shipped in 1.16.3 (#98 + composer#40). Inline installs need a runtime volume writable by the worker.
- Canonical runtime settings are `homepage_config` and `search_config`; legacy keys remain v1.x mirrors.
- Release channels (`release_channels_plan.md`) implemented and in use: classify, beta-first gate, `:beta` never moves backwards, GitHub release after PyPI, UI/CLI channel switch. Not built: the automated reference-stack harness (§7) and a published-beta acceptance CI job (§3.8); manual real-click acceptance on testbed-dlux replaces them.
### Current Project Adopted Standards:
- Integrate settings with `from dlux.utils import dlux_settings; dlux_settings(globals())`; mount `dlux.urls` at root.
- Use Dlux-native UI primitives and feature-first static layout; backend authorization must match UI visibility and mutations are POST-only.
- Background work goes through `dlux.taskrunner` (1.16+): declare with `@dlux.taskrunner.task` (DjangoLux's in `dlux/jobs.py`), send by name with `enqueue()`, ask `worker_alive()`; never import `celery` or `dlux.tasks` at a call site. Generated stacks: `worker` service, stack schema 5.
- Project images and fonts go through `ManagedAssetField`, never a raw `ImageField`/`FileField`; namespace isolates each pool and the field's own permission gates upload.
- `dlux.system` owns settings defaults/schema/normalizers; migration-history wrappers remain in `dlux.models`.
- Settings steps order controls per section: toggles, then selectors, then fields, then builders; a field sits in the step its subject belongs to, not its storage group. Builder catalogs hide Dlux-supplied system items behind a default-off Show system items switch.
- Project static files: plain `{% static %}` (versioned by `dlux_settings()` from 1.16.6); `{% dlux_static %}` only where a project keeps its own static storage.
### Adopted Standards' rules and policies:
- Read/update this tracker each turn; retain under 100 lines; preserve user work. Repo agent rules live in committed `AGENTS.md`; `CLAUDE.md` only imports it.
- Check tags before changelog edits; tagged versions are immutable. Change code/config/docs and their changelog together.
- **Beta first, every release** (2026-09-24): tag `vX.Y.ZbN`, accept it, then the stable (= accepted beta renumbered). A cross-repo floor names the other release's FIRST prerelease. **Consumers ship stable only** (owner 2026-10-30): betas are tested on testbed compose stacks, never pinned in a consumer.
- **One release line**: fixes ship on `main` only, on `<line>/<work>` branches (`1.16/…`); consumers upgrade to the current stable instead of backports. Retire merged branches without asking.
- A release job that fails BEFORE anything is published: delete the tag, fix, re-cut the same version. Burn a version only when artifacts were published.
- Never delete files; move superseded material into `.xclude/` with its relative path.
- Drive the run, not the helper: untested claims shipped bugs before (unregistered test modules, the 1.8.x hand-off).
### Cross-Cutting Audits if any:
- 2026-10-21 structural audit (`.xclude/validation/code-structure-audit-2026-10-21.md`): theme overrides outside themes, settings/setup monoliths, base inline CSS. Import-cycle guards remain active.
- 2026-08-31 scoped-model audit: user-visible records using row isolation are scoped; remaining non-scoped tables are global/system/owner-filtered, `GroupProfile.scope` managed by preset gates.
### Current Project's Unsolved Known Bugs:
- The 1.17.2 Email Apply 400 is fixed on main (#145, unreleased); `1.17/review_followups` tidies it (form `step` argument, form-wide errors, `## Unreleased`). Windows `start.ps1` + ScanLink remain untested; #55 (files beside documents): advisory or close, owner decision.
- Consumer-side items belong to the **Consumer Products Rollout** session (`local_6c066e2e-…`); its ledger folder `~/Desktop/depy/.xclude/consumer-rollout/` was not on disk on 2026-12-03.
### Incomplete Tasks:
- **Priority 1: consumers onto DjangoLux 1.17.2 + Composer 1.12.1** — the Consumer Products Rollout session; include the gov CRM customised maintenance page (sales CRM has it since 0.11.1). The rebuilt images also pick up Django 6.1.4 / 5.2.20 (Dec 2 security release; none of its CVE triggers are used here: no GeoDjango, admin, `cache_page` or `truncatechars_html`).
- **Priority 1: 1.17.3b1** — candidate on `1.17/release_1_17_3` (Email Apply #146, Options flash #149); owner OK before tagging, then testbed acceptance through the beta channel (Email Apply on its no-query URL, Options fades in once).
- **Priority 2: 1.18.x feature line (postponed from 1.17 by the owner 2026-11-25):**
  - [ ] Composer: proxy side of proxy-served downloads (Caddy `handle_response`, nginx `internal`), schema 6.
  - [ ] DjangoLux: proxy-served downloads (`.xclude/plans/proxy-served-downloads.md`); admin dashboard "enhanced"; media storage overview/cleanup/compression/organising with snapshots and revert (asset manager by namespace); reload-free partial updates + polling cleanup; eservices public modal (owner-agreed option 2: `dlux/public/modal.html` + deferred `public_modal.js`, fetch + DOMParser fragment, pushState, strict CSP; `.xclude/plans/public-modal-1-18.md`; after the 1.17 on-accent fix); codebase tidy-up (comments, unused code scan, split `setup/js/main.js`); Python 3.14 default; non-root phase 2 (`USER 10001:0`, schema 6); Celery not installed; `updater` drops `pypi-attestations`; DB-backed sessions (`cached_db`) so a Redis wipe or eviction never signs anyone out (owner 2026-11-25).
  - [ ] ScanLink: check against today's DjangoLux and Composer and update if needed; Updates card release manifests for all three parts + skipped-release history.
  - [ ] Carried from 1.17: image-only update policy's DjangoLux side (mirror Composer `update_policy` lists); R2-053 ScanLink `/health` per-install token; L4 `users/profile.html` `text-dark` values (1.2:1 on aether/retro); L5 mono unmet password rule 4.46:1; L3 Arabic E31 wrap at 1280 px; Composer `check` WARN for an image baking a vulnerable Django (idea); testbed `build-app.sh` default source path (use `--source`); cached `SystemSettings` pickles survive a Django-version image swap (RuntimeWarning until the key expires: version the cache key or clear it on deploy).
- **Backlog:**
  - [ ] 1.10 acceptance leftovers: weather with a valid OpenWeather key; the Composer-behind notice against an older agent; a project tile in first-run setup and in a group.
  - [ ] Follow-ups: CRM sales `.intake-machine-picker` can shrink to `--dlux-choice-option-width: 8.5rem`; Composer image Trivy HIGH in Docker plugins (upstream).
  - [ ] Stale-route pruning stays import-only (postponed 2026-08-28); revisit builder-save pruning only on a real stale-entry problem.
- **Completed Recently:** 2026-12-07 stable 1.17.2 acceptance/stress; Email Apply fix merged in #145 (`dec10b3`), branch `1.17/email_apply_step` retired; follow-ups #146 (`2d6cc07`) and Options flash #149 (`c0cd7b1`) merged, branches retired. 2026-12-03 1.17.1 + Composer 1.12.1 stables (b1–b3 accepted, Django 5.2 live on b2); retired `1.17/theme_contrast`, `release_1_17_1b3`, `release_1_17_1`, Composer `release_1_12_1`.

### One-line info about last verified Tests:
- 2026-12-07 `1.17.3b1` candidate: `django check` clean; release checks (bare, `--base-tag v1.17.2`, classify = beta) pass; `test_all.py` 3,948 OK (9 skipped); build + twine pass.
- 2026-12-07 stable `v1.17.2`: release workflow 47761412974 green; testbed installed from PyPI. All 19 Options saves and 440 concurrent core-page requests passed; Email Apply failed on its actual no-query browser URL. #145: system check clean, focused email tests 82 OK, `test_all.py` 3,946 OK (9 skipped); browser regressions 14/14 pass, including query-free Apply and no-change saves across all 19 categories with hidden invalid email control.
- 2026-12-03 stable channel on testbed-dlux: `check --stable -y` pinned Composer `v1.12.1@sha256:1feec947…`; Updates card to 1.17.1 by real clicks (generation 158), wheel sha256 = PyPI, 758 RECORD hashes match; 9 pages 200, no tracebacks; `check` 0 problems (`testbeds/dlux/.xclude/1.17.1-1.12.1-stable-channel-2026-12-03/`).
- 2026-12-03 1.17.1b3 published (run 47094619406) + accepted on testbed-dlux: card update by real clicks, muted/met-rule contrast ≥4.5 on gold/mono/dark/retro/aether (prism, gothic not allowed there), served CSS `?v=1.17.1b3`, final `check` 0 problems.
- 2026-12-03 1.17.1b3: #139 CI 6/6, `test_all` 3,942 OK (6 skipped); release checks (bare, `--base-tag v1.17.0`, classify), build + twine, `django check` clean; Composer 1.12.1b2 suite 2,133 OK beside this checkout, gate `aligned`.
- 2026-12-02 1.17.1b1: PRs #129–#133 CI 6/6 each, `test_all` 3,937 OK (6 skipped) on the merged stack-gate branch; Composer 1.12.1 PRs green (#74), suite 2,089 OK, gate `aligned`.
- 2026-12-02 1.17.1b1 acceptance: card update by real clicks to 1.17.1b1; E31 hidden when met, worded from params when not; card and API refuse a stack-gated image (409), Composer refuses an old card's trigger (web untouched); Redis-paused 503 with no 500 traceback. Note N1: RTL reorders the command in the two new strings.
- 2026-11-30 Composer 1.12.0 stable: b2 gates (classifier, alignment, suite 2,032 OK vs DjangoLux v1.17.0), release runs 46312616919 (b2) + 46315466292 (stable) green, Trivy exit 0 on both; b2 acceptance PASS (forged `agent-update` / inline apply refused under `image`, Updates card fails closed, dormant question); `agent update` pins the signed stable.
- 2026-11-29 Composer 1.12.0b1: PR CI green (#58), release run 46303428376 green, Trivy on published `:v1.12.0b1` exit 0, testbed-dlux beta-channel acceptance PASS (post-check exits 0/2/3, admin-pass-default repaired from the Operations panel with no recreate).
- 2026-11-28 b3: DjangoLux 3,912 OK, e2e 310/310, release checks pass, CI 6/6 at `6876ada`; Composer 1,932 OK vs DjangoLux b3, gate `aligned`; ScanLink 129 OK; release runs green for `v1.11.0b3`, `v1.17.0b3`, `v0.8.1b2`. Stables 2026-11-28: PR CI 2/2, 6/6, 3/3; release runs green for `v1.11.0`, `v1.17.0`, `v0.8.1`; PyPI 1.17.0 wheel = GitHub asset.
- 2026-11-25 v1.16.6 stable (tree = b1 + manifest/CHANGELOG): CI 6/6 green, release run green; testbed-dlux stable update PASS (Updates card, RECORD = PyPI, still signed in, 113 assets `?v=1.16.6-2.2.0`); Composer 1.10.4b1 → 1.10.4 PASS on the same stack.
### One-line info about last time edited Docs:
- 2026-12-07 `system-configuration.md`: Options validation checks only the open category; Email Apply reports field labels. `template-customization.md`: own animations beside the entrance.
- 2026-11-25 1.16.6b1: `project-configuration.md` settings integration (versioned static), `template-customization.md` Static files, `deployment-configuration.md` `DLUX_VERSIONED_STATIC`, `developer-guide.md` early modal requests, `reference.md` `check_own_password`, `dlux_static`.
- 2026-11-24 1.16.5: `ui-integration.md` dynamic modal view stack + leave event, `pdf-toolkit.md`, `template-customization.md` entrance animation, `FEATURES.md`.

## Part 2: Global
### Global Standard Helpers, Shortcuts, Info, etc.:
- Generated proxies serve `/static/*` as `immutable, max-age=31536000`; from DjangoLux 1.16.6 every `{% static %}` URL carries the release, so updates reach browsers without a hard reload.
- Prefer `rg`; run generated Compose commands through `./start.sh`; inspect updater state through DB/runtime records, not web logs. Testbed sessions are django-redis cache only.
### Global Rulesets:
- Keep tracker, docs, and changelog grounded in verified code/runtime behavior.
### Agent Handoff Rules:
- Security audit of dlux + Composer + ScanLink (read-only, ranked findings) is deferred until the owner says; never pin a beta in a consumer, use testbed compose mounts/overlays.
- Testbeds live in `~/Desktop/depy/testbeds/<name>/` (admin/db123123); stop what you start; testbed-dlux accepts betas before promotion. Never alter tagged migrations.
- Move/rename public paths only after downstream-usage checks; record compatibility shims in `docs/deprecation-countdown.md`.
### References and Links:
- Deployment: `docs/inline-updater.md`, `docs/composer-agent.md`, `docs/doctor.md`; settings: `docs/adding-system-settings.md`; release: `docs/RELEASING.md`.
