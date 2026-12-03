# Project Tracker (django-lux) [Max 100 lines total]
## Part 1: Project Related
### Current Verified Snapshot:
- 2026-12-02 **1.17.1b1 + Composer 1.12.1b1 published and accepted** (django-lux#134 `45827cd`, run 46905335480, PyPI + GitHub prerelease; composer#74 `5122588`, run 46910717277, `:beta` `4a1b4a2b…`, Trivy exit 0): E30 public fonts, stack-layout gate, E31 Composer-floor error, cache-outage 503 logging, context-processor warning. Beta-channel acceptance PASS on testbed-dlux (`testbeds/dlux/.xclude/1.17.1b1-1.12.1b1-beta-channel-2026-12-02/report.md`); stables not cut.
- 2026-11-28 **1.17.0 stable** (#127 `016010f`, tag `v1.17.0`, PyPI wheel `ff5c4466…` = GitHub asset, GitHub Latest) = accepted 1.17.0b3 renumbered: first stable of the fix line, every break-it round 1 + 2 finding (10 Highs) and the 1.16 known bugs; pdf.js 6.5.438; staff screens `style-src 'self'`; new projects nonce-only CSP, no default admin password, random `POSTGRES_PASSWORD`, wrapper 8; `Django>=5.2`; Composer floor `>=1.11.0b1`.
- 2026-11-25 **1.16.6 stable** (#123 `ef49ed6`, tag `v1.16.6`, run 45576364337, PyPI `3df91283…`, GitHub Latest) = 1.16.6b1 (#122) renumbered: `{% static %}` URLs versioned by `dlux.static_storage.VersionedStaticFilesStorage` (set by `dlux_settings()`, opt-out `DLUX_VERSIONED_STATIC`), early `dlux:dynamic_modal:open` requests kept, session kept after a password re-hash (`dlux.guards.check_own_password()`). Accepted on testbed-dlux (Updates card, gen 134, RECORD = PyPI).
- Siblings: **Composer 1.12.0** stable 2026-11-30 (composer#61 `aa485b4`, `:latest` = `:beta` `59088a3e…`, GitHub Latest, Trivy exit 0) = accepted 1.12.0b2 (composer#60: image-only update policies `image` / `image,composer`, dormant until DjangoLux 1.18.0 or 1.17.2) + 1.12.0b1 (#56 post-deploy check, #57 scaffold drifts, #58 `DEBIAN_REFRESH`); reports `testbeds/dlux/.xclude/1.12.0b{1,2}-beta-channel-2026-11-29/`; **Composer 1.11.2** (2026-11-29, composer#54/#55; its image fails the Trivy gate on `libzstd1` CVE-2026-124851, fixed in 1.12.0; 1.11.1 = stack-file owner fix, composer#53; 1.11.0 `95c0f6db…` 2026-11-28, composer#51); **ScanLink 0.8.1** stable (2026-11-28, ScanLink#10, x64/x86 installers; Windows-host checks never run).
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
- **1.17.1 stable (last 1.17.x)** = accepted 1.17.1b3 (#139 L1/L2 contrast; b3 acceptance PASS 2026-12-03, generation 157, `testbeds/dlux/.xclude/1.17.1b3-beta-channel-2026-12-03/`), paired with Composer 1.12.1 stable (= 1.12.1b2 + python base bump #76).
- **For 1.18.0 (b3 acceptance, low):** L4 `users/profile.html` join-date/last-login values use `text-dark` (1.23:1 on aether, 1.17:1 on retro); L5 unmet password rule on mono 4.46:1; L3 Arabic E31 line wrap at 1280 px (cosmetic). Testbed: `build-app.sh` default source path broken since the move into `testbeds/` (use `--source`).
- **Deferred to 1.18.0:** image-only update policy's DjangoLux side (owner said "1.17.2 or 1.18.0"; no 1.17.2 now); R2-053 ScanLink `/health` per-install token.
- Not tested live: ScanLink on a Windows host, `start.ps1`. #55 (files beside documents) has no advisory drafted (owner decision).
- Consumer-side items live in the **Consumer Products Rollout** session's ledger (`local_6c066e2e-…`, `~/Desktop/depy/.xclude/consumer-rollout/LEDGER.md`).
### Incomplete Tasks:
- [x] **1.17.0 / Composer 1.11.0 / ScanLink 0.8.1 stables published 2026-11-28** (owner OK "Release stables") after the b3 beta-channel acceptance PASS (`testbeds/dlux/.xclude/1.17.0b3-beta-channel-2026-11-28/report.md`). Cleanup done: 22 merged worktrees retired (leftovers in each repo's `main/.xclude/retired-worktrees/2026-11-28/`; ScanLink's test venv now `app-scanlink/main/.xclude/retired-worktrees/2026-11-28/callback_hardening/.xclude/venv`), round-2 feature testbeds deleted, 12 fix/break-it sessions archived. Owner 2026-11-27: no 1.16.7; Trademarks attachments must not be public (only the table and its images), fix ships with its 1.17 release. 1.18 guided setup is in `.xclude/plans/fix-plan-1-17-round2.md`.
- **Priority 1 (1.16.x line):**
  - [ ] **gov CRM customised maintenance page**: include when consumers release on 1.16.6 (owner 2026-11-25); sales CRM has it on `main` (0.11.1); gov CRM `main` had uncommitted release files + a deleted `config.json`, left untouched.
- **Priority 2: 1.17.x + Composer 1.11.x fix line** (stables shipped 2026-11-28, above). Open: Django 5.2 proven by CI only (no live 5.2 stack); the scaffold ↔ Composer gate (`scripts/scaffold_alignment.py` must print `aligned`) and the Composer floor `>=1.11.0b1` hold for every 1.17.x.
- **Priority 3: 1.18.x feature line (postponed from 1.17 by the owner 2026-11-25):**
  - [ ] Composer: proxy side of proxy-served downloads (Caddy `handle_response`, nginx `internal`), schema 6.
  - [ ] DjangoLux: proxy-served downloads (`.xclude/plans/proxy-served-downloads.md`); admin dashboard "enhanced"; media storage overview/cleanup/compression/organising with snapshots and revert (asset manager by namespace); reload-free partial updates + polling cleanup; eservices public modal (owner-agreed option 2: `dlux/public/modal.html` + deferred `public_modal.js`, fetch + DOMParser fragment, pushState, strict CSP; `.xclude/plans/public-modal-1-18.md`; after the 1.17 on-accent fix); codebase tidy-up (comments, unused code scan, split `setup/js/main.js`); Python 3.14 default; non-root phase 2 (`USER 10001:0`, schema 6); Celery not installed; `updater` drops `pypi-attestations`; DB-backed sessions (`cached_db`) so a Redis wipe or eviction never signs anyone out (owner 2026-11-25).
  - [ ] ScanLink: check against today's DjangoLux and Composer and update if needed; Updates card release manifests for all three parts + skipped-release history.
- **Backlog:**
  - [ ] 1.10 acceptance leftovers: weather with a valid OpenWeather key; the Composer-behind notice against an older agent; a project tile in first-run setup and in a group.
  - [ ] Follow-ups: CRM sales `.intake-machine-picker` can shrink to `--dlux-choice-option-width: 8.5rem`; Composer image Trivy HIGH in Docker plugins (upstream).
  - [ ] Stale-route pruning stays import-only (postponed 2026-08-28); revisit builder-save pruning only on a real stale-entry problem.
- **Completed Recently:** 2026-11-25 1.16.6b1 tagged (#122); cleanup: 4 finished DjangoLux sessions archived, fix branches retired into `1.16/release_1_16_6`, 10 tracker stashes saved as patches (`.xclude/stash-archive-2026-11-25/`) and dropped; previous tracker in `.xclude/tracker-before-cleanup-2026-11-25.md`. 2026-11-24 1.16.5 (b1 #118/#119, b2 #120, stable #121) and 1.16.4 (#112/#113). 2026-11-23 1.16.3 + Composer 1.10.3.

### One-line info about last verified Tests:
- 2026-12-03 1.17.1b3 published (run 47094619406) + accepted on testbed-dlux: card update by real clicks, muted/met-rule contrast ≥4.5 on gold/mono/dark/retro/aether (prism, gothic not allowed there), served CSS `?v=1.17.1b3`, final `check` 0 problems.
- 2026-12-03 1.17.1b3: #139 CI 6/6, `test_all` 3,942 OK (6 skipped); release checks (bare, `--base-tag v1.17.0`, classify), build + twine, `django check` clean; Composer 1.12.1b2 suite 2,133 OK beside this checkout, gate `aligned`.
- 2026-12-02 1.17.1b1: PRs #129–#133 CI 6/6 each, `test_all` 3,937 OK (6 skipped) on the merged stack-gate branch; Composer 1.12.1 PRs green (#74), suite 2,089 OK, gate `aligned`.
- 2026-12-02 1.17.1b1 acceptance: card update by real clicks to 1.17.1b1; E31 hidden when met, worded from params when not; card and API refuse a stack-gated image (409), Composer refuses an old card's trigger (web untouched); Redis-paused 503 with no 500 traceback. Note N1: RTL reorders the command in the two new strings.
- 2026-11-30 Composer 1.12.0 stable: b2 gates (classifier, alignment, suite 2,032 OK vs DjangoLux v1.17.0), release runs 46312616919 (b2) + 46315466292 (stable) green, Trivy exit 0 on both; b2 acceptance PASS (forged `agent-update` / inline apply refused under `image`, Updates card fails closed, dormant question); `agent update` pins the signed stable.
- 2026-11-29 Composer 1.12.0b1: PR CI green (#58), release run 46303428376 green, Trivy on published `:v1.12.0b1` exit 0, testbed-dlux beta-channel acceptance PASS (post-check exits 0/2/3, admin-pass-default repaired from the Operations panel with no recreate).
- 2026-11-28 b3: DjangoLux 3,912 OK, e2e 310/310, release checks pass, CI 6/6 at `6876ada`; Composer 1,932 OK vs DjangoLux b3, gate `aligned`; ScanLink 129 OK; release runs green for `v1.11.0b3`, `v1.17.0b3`, `v0.8.1b2`. Stables 2026-11-28: PR CI 2/2, 6/6, 3/3; release runs green for `v1.11.0`, `v1.17.0`, `v0.8.1`; PyPI 1.17.0 wheel = GitHub asset.
- 2026-11-25 v1.16.6 stable (tree = b1 + manifest/CHANGELOG): CI 6/6 green, release run green; testbed-dlux stable update PASS (Updates card, RECORD = PyPI, still signed in, 113 assets `?v=1.16.6-2.2.0`); Composer 1.10.4b1 → 1.10.4 PASS on the same stack.
### One-line info about last time edited Docs:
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
