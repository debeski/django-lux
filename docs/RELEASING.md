# Releasing django-lux

This project uses **tag-driven releases**. The git tag *is* the release; PyPI
and the GitHub Release page are produced automatically from it by
[`.github/workflows/release.yml`](../.github/workflows/release.yml).

There is **one source of truth for the version**: the `version` field in
[`dlux/release-manifest.json`](../dlux/release-manifest.json). `dlux/__init__.py`
reads it into `__version__`, and `pyproject.toml` derives the package version from
that attribute. The manifest already ships inside the wheel (remote updaters read
it to verify a downloaded release), so the package version, the updater's
compatibility checks, and the release tag all follow from this one field. Bump it
(and the manifest's `release_url`/`summary`/`migration_policy` for the release) and
everything else follows. The release workflow refuses to run if the pushed tag
doesn't match the manifest version.

---

## One-time setup (do this once, ever)

### 1. PyPI Trusted Publisher (no API token needed)

This lets the GitHub workflow publish to PyPI over OIDC, with no stored secret —
and it works **before the project has ever been published**, via a *pending
publisher*. The first successful run creates the project and binds the publisher.

1. Sign in to PyPI → <https://pypi.org/manage/account/publishing/>.
2. Under **Add a new pending publisher → GitHub**, enter:
   - **PyPI Project Name:** `django-lux`
   - **Owner:** `debeski`
   - **Repository name:** `django-lux`
   - **Workflow name:** `release.yml`
   - **Environment name:** `pypi`
3. Save. That's it — no token, nothing to rotate, no manual first upload.

> Once `django-lux` exists on PyPI, the same publisher is managed at
> <https://pypi.org/manage/project/django-lux/settings/publishing/>.

### 2. GitHub environment

In the repo: **Settings → Environments → New environment → name it `pypi`**.
(Optional but recommended: add yourself as a required reviewer so a release
pauses for your approval before the PyPI upload.) The name must match the
`environment: pypi` in `release.yml` and the trusted-publisher form above.

---

## Cutting a release (the ~30-second ritual)

```sh
# 0. main is green and your working tree is clean
git switch main && git pull

# 1. bump the single version source (patch=fix, minor=feature, major=breaking):
#    set "version" (and "release_url" v-tag, summary, migration_policy) in the manifest
$EDITOR dlux/release-manifest.json

# 2. add a CHANGELOG section for it (newest at top): "## vX.Y.Z"
$EDITOR CHANGELOG.md

#    for a stable version, also add its row to WHATS_NEW.md (see "The plain summary")
$EDITOR WHATS_NEW.md

# 3. commit, tag, push
git commit -am "release: vX.Y.Z"
git tag -a vX.Y.Z -m "vX.Y.Z"
git push && git push --tags

# or just use a one line command like this:
# Stage the release explicitly. `git add -A` sweeps whatever else is in the
# tree — an unfinished branch, another session's work — into the tag.
git add <the paths this release actually changes>
git commit -m "release: vX.Y.Z" && git tag -a vX.Y.Z -m "vX.Y.Z" && git push origin --follow-tags
```

For a release paired with Composer, run Composer's scaffold alignment gate against
this checkout before tagging. A project generated from this scaffold must need
nothing from the paired Composer's `check --fix`:
- no finding fails;
- the only warnings are those that need a live stack or an operator's choice;
- no repair plans a file change;
- `start.sh` / `start.ps1` are byte-identical to Composer's.

```sh
python ../../app-composer/<checkout>/scripts/scaffold_alignment.py --dlux . --dlux-python .venv/bin/python
```

Then run the paired Composer's whole unit suite with this checkout beside it. CI
runs Composer's suite without a DjangoLux checkout and skips the scaffold
comparisons, so they are only exercised here. `DLUX_CHECKOUT` names the checkout,
and the interpreter needs `PyYAML`, `packaging` and `cryptography` (this
checkout's `.venv` has them):

```sh
cd ../../app-composer/<checkout>
DLUX_CHECKOUT=../../pkg-django-lux/<this checkout> \
    ../../pkg-django-lux/<this checkout>/.venv/bin/python -m unittest discover -s tests
```

It must pass with no failures; skips are only those that need `pwsh` or root.
This is the same gate as step 5 of Composer's `docs/RELEASING.md`, from the other
side.

Pushing the tag triggers the pipeline:

1. **classify** — parses the tag, checks it against the manifest version and the
   CHANGELOG, and decides the channel once for every job below. It also asks whether CI
   passed on exactly this code ([`scripts/ci_passed.py`](../scripts/ci_passed.py)): the
   tag sits on the merge of a pull request of this repository, the merge changed nothing
   in it, and its CI run succeeded within the last two days. If so, the release does not
   repeat the tests. Anything but a clear yes runs them, so merge and tag soon after CI
   is green, with nothing merged in between.
2. **build-dist** — validates the packaged release manifest and inline-safe
   migration policy, builds the sdist + wheel, and `twine check`s them.
3. **publish-pypi** — uploads to PyPI via Trusted Publishing.
4. **build-viewer** — runs `make all` in `tools/dlb-viewer/`, producing the 5
   platform binaries.
5. **github-release** — extracts the matching `## vX.Y.Z` section from `CHANGELOG.md` as
   the release notes and publishes a GitHub Release with the wheel/sdist **and**
   the viewer binaries attached. It depends on **publish-pypi**: a release page
   must not appear after a failed upload and imply the version shipped.

Watch it under the repo's **Actions** tab.

### When github-release fails after PyPI published

The job creates a draft, uploads the assets, then publishes the draft. Immutable
releases are on, so a draft must have every asset before it is published. Do not
rerun the job against an existing draft: the action cannot find a draft by tag, so a
rerun makes a duplicate draft, deletes it, and deletes and re-uploads every asset of
the first one, and can die halfway and leave fewer assets than before. Finish it by
hand instead:

1. `gh run download <run-id> -D <empty dir>` fetches the run's `dist` and
   `dlb-viewer-binaries` artifacts. Check the wheel and sdist digests against PyPI.
2. `gh release upload vX.Y.Z <file>` for each missing asset.
3. Compare all seven asset digests (`gh api repos/<owner>/<repo>/releases/<id>`,
   `.assets[].digest`) with the artifacts.
4. Publish with the workflow's own call:
   `gh api -X PATCH repos/<owner>/<repo>/releases/<id> -F draft=false -F prerelease=<true|false> -f make_latest=<true|false>`,
   taking `prerelease` and `make_latest` from the run's classify job.

No workflow listens to release events, so publishing by hand triggers nothing else.

## Channels: stable and beta

**The tag decides where a release is published.** There is no commit-message
keyword, no workflow input and no branch convention — a publication that can be
steered by prose eventually gets steered by a typo.

| Tag | PyPI | GitHub release |
| --- | --- | --- |
| `v1.9.0b1` | `django-lux==1.9.0b1` on the same project | Prerelease, **not** "latest" |
| `v1.9.0rc1` | `django-lux==1.9.0rc1` | Prerelease, **not** "latest" |
| `v1.9.0` | `django-lux==1.9.0` | Stable, takes "latest" |

Betas go to the **same PyPI project**. pip's own prerelease rules already keep
them away from anyone who did not ask, so a second index would add moving parts
without adding safety.

`classify` refuses a tag it cannot publish honestly:

- non-canonical spellings (`v1.9.0-beta1`, `v1.9.0.b1`, `V1.9.0`) — tag `v1.9.0b1`;
- development releases (`v1.9.0.dev1`) and local versions (`v1.9.0+local`);
- post-releases (`v1.9.0.post1`) — a post-release cannot carry code changes,
  so publish a patch version instead;
- a tag that disagrees with `dlux/release-manifest.json`;
- a version with no `## vX.Y.Z` section in `CHANGELOG.md`.

Check a tag before you push it:

```sh
GITHUB_REF_NAME=v1.9.0b1 python -m dlux.updater.release_check --classify
```

### What a beta means downstream

A deployment opts in through **Options → Include beta releases** (or
`composer dlux channel beta`). Stable is the default and excludes every
prerelease. Beta widens *eligibility only* — digest, attestation, manifest,
migration and image-floor checks are identical on both channels.

Opting back out never downgrades anything. The update check only ever offers
versions strictly *above* the installed one, so a deployment on `1.9.0b2` that
leaves the beta channel simply waits for `1.9.0`. Going back to an older release
is the explicit rollback path, with its own database and image-floor checks.

### Every stable release must be a beta first

`classify` refuses a stable tag unless a beta or release candidate of
that exact version is both in the tagged commit's history **and** on PyPI with a
file that is not yanked. `v1.9.0` cannot publish until `v1.9.0b1` (or `rc1`)
has, and a beta tag whose release job failed before upload does not count.

Patch releases are gated too. If PyPI cannot be reached, the tag is refused;
re-run the job once it is.

This proves a beta was *published*. It does not prove the beta passed
acceptance; that stronger gate is still to come.

### Two things that bite on a beta line

**Declare the tested minimum, not the release it precedes.** `1.9.0b1` is *not*
`1.9.0` — `>=1.9.0` is false for `1.9.0b1`, by PEP 440 and deliberately. So a
beta manifest whose Composer requirement was only satisfied by a Composer beta
must say so: `"composer": ">=1.4.0b1"`, not `">=1.4.0"`. Naming the final would
refuse the exact Composer the pair was tested against, and that Composer may not
exist yet.

**Migrations are validated against the last *stable* tag.** Validating `1.9.0b2`
against `1.9.0b1` would check only what changed between the two betas and
silently bless everything b1 introduced. The span that has to be inline-safe is
the one a stable deployment actually traverses.

### Inline-safe release declaration

Every core wheel includes `dlux/release-manifest.json`. Before tagging, update
its version, summary, release URL, updater schema, and migration policy. Set
`inline_safe` to `true` only when all of these hold:

- no requirement is added or tightened since the last stable release, in
  `dependencies` or in an existing extra, and `requires-python` is not raised: an
  inline update installs the wheel without its dependencies. Removing or loosening a
  requirement is fine, and so is a new extra. `release_check` compares
  `pyproject.toml` with the base tag's and refuses the rest;
- Dlux migration changes use only `CreateModel`, `AddIndex`, or `AddField`
  operations that are insertable by the *previous* release's code — i.e. the new
  column is `null=True` **or** carries a `db_default` (a plain Python `default` is
  **not** enough: Django backfills existing rows but drops the column default, so
  old code inserting a row after the migration would hit a NOT NULL violation);
- the release remains compatible with the immediately previous code during a
  manual or automatic pointer rollback.

`v1.2.7` is the current repaired updater bootstrap baseline and is installed
through a normal image rebuild. It supersedes v1.2.4-v1.2.6 because the health
orchestration that races service startup runs from the baked updater and cannot
repair itself from a candidate wheel. The dependency rule governs
subsequent releases that can actually be selected by the repaired inline updater.

`python -m dlux.updater.release_check --base-tag vX.Y.Z` runs the same manifest,
dependency and changed-migration gate locally. The tag workflow determines the prior `v*`
tag automatically. Use `inline_safe: false` and `migration_policy:
image_rebuild` for destructive/renaming/data migrations. Dependency changes or
unsupported updater/Python baselines also require `inline_safe: false` even when
their migration policy remains backward-compatible. The deployed UI then reports
**Project image rebuild required** instead of offering an Update button.

## Manifest schema 2

Schema 1 published a *conclusion* — `inline_safe` — which freezes the policy in
force on release day into an artifact that outlives it, and split the reasoning
across `inline_safe` and `migration_policy`, whose values came from different
axes. Schema 2 states facts and lets the updater decide:

```json
{
  "schema_version": 2,
  "version": "1.9.0",
  "display": { "summary": "...", "highlights": ["..."], "release_url": "..." },
  "requires": {
    "updater_schema": ">=1",
    "baked_image": ">=1.2.7",
    "services": { "composer": ">=1.3.8" }
  },
  "migrations": { "effect": "additive", "rollback_compatible": true, "downtime": "none" },
  "install":  { "inline": "allowed" },
  "rollback": { "supported": true }
}
```

`migrations.rollback_compatible` says whether the code of the release before
this one runs on this release's schema. A rollback across several releases is
safe only when every release it crosses declares `true`; the Updates card and
Composer's downgrade guard check the releases they can read (the active, staged
and target manifests). A release that declares `rollback_compatible: false`
therefore needs a span-aware rollback guard first, because a release the stack
never ran is invisible to both.

`migrations.effect` is one of `none`, `state_only`, `additive`, `altering`,
`destructive`. A release is offered inline only when `install.inline` is
`allowed` **and** the effect is one of the first three — `install.inline` is a
permission, not an override, so an author cannot wave a destructive migration
through.

`requires` describes the **deployment**, never the package. The Composer service
floor is its application version; Docker Compose 5.3.0+ remains a separate host
requirement for generated `pre_start` hooks. There is deliberately
no `python` or dependency key: the wheel already declares those in
`Requires-Python`/`Requires-Dist`, pip enforces them, and a second copy here
could only ever disagree with the authority. `services` is what schema 1 had no
way to state — 1.8.0 requires Composer as a running service, and the manifest
could not say so.

`requires.baked_image` is a single floor, `">=X.Y.Z"`. `release_check` refuses any
other form: supervisors before DjangoLux 1.17.0 strip the leading `>=` and read the
rest as one version, so a compound specifier (`">=1.17.0b1,<2.0"`) would hold the
release on them. Current supervisors and Composer read the value as a PEP 440
specifier and hold a release whose floor they cannot parse.

**Unknown values fail closed.** An unrecognised `migrations.effect`, an
unrecognised `install.inline`, or *any* unknown key inside `requires` is refused
rather than ignored. That last rule is what makes `requires` safely extensible:
add `"postgres": ">=14"` in a later schema and older updaters correctly refuse
instead of installing while ignoring a constraint they cannot evaluate. Unknown
keys outside `requires` (display metadata) are ignored, so cosmetic additions
never break an older reader.

Schema 1 manifests are still accepted and normalised onto the same internal
shape, so there is one code path downstream:

| schema 1 | schema 2 |
|---|---|
| `inline_safe: true/false` | `install.inline: allowed/forbidden` |
| `migration_policy: backward_compatible` | `migrations.rollback_compatible: true` |
| `migration_policy: image_rebuild` | `effect: destructive`, `rollback_compatible: false` |
| `image_baseline: "1.2.7"` | `requires.baked_image: ">=1.2.7"` |
| `minimum_updater_schema: 1` | `requires.updater_schema: ">=1"` |

`rollback.supported: false` is representable but **not yet actionable**: the
automatic health-failure path restores the previous release by swapping the
pointer, it does not restore the database (see `inline-updater.md`). Until that
path can restore the pre-update backup, do not ship a release that needs it.

### Release notes (`display`)

`display` is what administrators read in **Options → Updates** and its
release-notes dialog. Write it for the people who use the site: only what looks
or works differently on the screen, named as the page names it. Class names,
settings keys, required or paired versions, migrations, tests and anything else a
developer needs go in `CHANGELOG.md`; `test_manifest_schema_v2` refuses the usual
ones. A release with nothing to see says so in one line.

The card and the dialog show at most:

| field | limit |
|---|---|
| `summary` | 1000 characters (`SUMMARY_LIMIT`) |
| `highlights` | 8 entries (`HIGHLIGHTS_LIMIT`) |
| each highlight | 160 characters (`HIGHLIGHT_LENGTH`), and a string |

Lengths are counted without surrounding whitespace. A deployment trims anything
longer without a word (`bounded_highlights()`), which is right for published
notes but hides an authoring mistake, so `release_check` refuses it: every form
(bare, `--base-tag`, `--classify`) fails with one `::error::` line per problem,
naming the field, the highlight's index and its length. Shorten the text rather
than relying on the trim.

### The plain summary (`WHATS_NEW.md`)

[What's New](../WHATS_NEW.md) is for people who do not read code. A stable version is not finished without its
row there; a beta gets none.

- **The row:** version and date, what it is (`New`, `Improvements`, `Bug fixes`, `Security fixes`) and one short
  sentence. Name at most three things people notice; the rest is "and other bug fixes".
- **The list above the table:** one line for each new feature or big change of the release line. A fix never goes
  there.
- **The counts:** the folded part says how many versions the line has and how many of them are security fixes.
- **A new release line** also gets its sentence under "At a glance". A line that is still a beta stands there as "in
  testing", without a table.
- **Security fixes:** always marked, in general words. Say what is protected, never how it could be attacked.
- **To do:** add this only when someone must do something, such as moving to a newer Python.

### State-only field changes (`SeparateDatabaseAndState`)

`AlterField` is rejected by the gate outright, and that is deliberate: Django
serialises the *whole* field into the migration, so a harmless `choices` edit and
a `max_length` shrink are byte-for-byte indistinguishable to anything reading the
file. The gate cannot tell them apart, so it refuses the operation rather than
guess.

Some field edits genuinely touch no column — adding a value to `choices` is the
common one, since Django validates choices in Python and never in the schema. For
those, do not leave a bare `AlterField` and downgrade the release. Wrap it:

```python
migrations.SeparateDatabaseAndState(
    database_operations=[],
    state_operations=[
        migrations.AlterField(model_name="...", name="...", field=...),
    ],
)
```

`makemigrations` still sees no drift, `sqlmigrate` reports `-- (no-op)`, and the
empty `database_operations` list makes the zero-SQL claim *checkable* instead of
assumed — the gate verifies that list is empty and accepts nothing else. A
non-empty `database_operations` is rejected with a distinct message.

**Use it only where the change genuinely needs no DDL.** The gate checks that the
list is empty; it cannot check that the list *should* be empty. Wrapping a field
change that really does require a column change — widening `max_length`, adding
`null=True`, changing a type — makes Django record the new state while leaving the
old column in place. Nothing fails at migrate time; the schema and Django's idea
of it simply diverge, and the breakage surfaces later somewhere unrelated. That is
a worse outcome than an honest `inline_safe: false`.

The test: run `sqlmigrate` on the migration with the operation as a plain
`AlterField` first. If it prints `-- (no-op)`, the wrapper is stating a fact. If
it prints DDL, it is not, and the release needs `inline_safe: false` and
`migration_policy: image_rebuild`.

A non-destructive column change is still a column change. Widening a `varchar` is
safe for the schema but not automatically safe for a rollback: the previous
release can read the wider rows but may refuse to re-save them if its own
validation still caps the old length. Backward compatibility covers the data the
new release writes, not just the shape of the table.

Note that Composer executing the update (the only path since 1.10.0; earlier
releases could select it with `DLUX_UPDATE_EXECUTOR=composer`) does **not** relax any of this. `inline_safe` is a statement
about the database, not about who runs the command: rollback returns the
*previous* release to the *same* schema. Composer made rollback an automated,
health-gated path that is actually taken, so backward-compatible migrations
matter more under it, not less. The admission check in `queue_run()` refuses an
APPLY of a release that is not inline-safe under either executor.

### Inline floor after an image-required release (`image_baseline`)

The inline updater always offers the single **highest** available release, not a
step-by-step walk, so a box on an old version can be offered a much later one
directly — skipping over any image-required release in between. Marking a later
release `inline_safe: true` is only true *relative to the image the release
before it left baked*; it is **not** safe to drop onto an older image.

To make this an enforced invariant instead of an authoring convention, set the
optional `image_baseline` manifest field to the most recent version that required
an image rebuild. `assess_wheel` compares it against the box's **baked image**
version and refuses the inline update (fails closed on an unknown image version)
until the project image is rebuilt to at least that baseline:

```
"image_baseline": "1.7.0"
```

This floor is **computed, not carried by hand**. `release_check.expected_image_baseline()`
walks the published tags and returns the highest version whose manifest forbade an
inline install (either schema); `validate_image_baseline()` refuses a manifest that
declares a lower floor, or none at all when one is outstanding.

A release may declare a higher floor than the computed one when it refuses settings
that older images may hold: `>=1.17.0` keeps `dlux.W201`, an error, away from images
generated with a script policy it rejects. Keep such a floor in every later manifest;
`InlineFloorTests` in `test_updater.py` checks the shipped one.

That replaced an authoring convention which had already failed in practice: v1.2.7
shipped `image_rebuild`, and every release from v1.3.0 to v1.7.1 omitted the floor,
so a box on a pre-1.2.7 image could be offered a later inline-safe release and skip
the rebuild entirely. A rule a human has to remember on a release day is a rule
that eventually gets missed.
A box at or above the baseline updates inline as normal; a box below it is told to
image-update first.

PyPI must continue publishing through repository `debeski/django-lux`, workflow
`.github/workflows/release.yml`, and environment `pypi`; deployed updaters verify
that exact attested publisher identity. PyPI's integrity response represents the
workflow field as the basename `release.yml`; the updater checks that canonical
API value after cryptographic attestation verification.

---

## Rules that keep it from getting chaotic again

- **Never edit a version twice.** Only the `version` field in
  `dlux/release-manifest.json`. Two places drift; one can't.
- **A published version is frozen.** PyPI rejects re-uploads of an existing
  version, and a tag is immutable. So any change after a release = a new version.
  (This replaces the old "check `dist/` before editing the changelog" workaround
  — the tooling now enforces it.)
- **Tag from `main` only**, after the merged work's implementation, docs and
  tests pass. There is one release line: fixes land on `main` and consumers
  upgrade to the current stable instead of getting backports.
  `git show vX.Y.Z` shows exactly what shipped.
- **If a release run fails before anything is published**, fix it and re-cut the
  same tag on the fixed commit (`git push origin --delete vX.Y.Z`,
  `git tag -d vX.Y.Z`, tag again, push). First confirm PyPI has no such version
  (`https://pypi.org/pypi/django-lux/X.Y.Z/json` is a 404) and there is no GitHub
  release. A version already on PyPI can never be re-uploaded; then bump instead.
- **Keep changelog entries short.** One bullet per change: a bold title, then one
  to three sentences on what changed for a user or operator, naming the setting,
  route, command or model involved. Aim for under 60 words. Test counts, test
  evidence and implementation walk-throughs go in the PR description, not the changelog. The manual under `docs/` describes the
  result in the present tense and never repeats the changelog.

---

## Companion packages (optional SSO)

The two SSO companions in `tools/` publish **independently** of the main package,
each via its own tag prefix and workflow:

| Package | Source | Tag prefix | Workflow |
| --- | --- | --- | --- |
| `django-lux-sso` | `tools/django-lux-sso/` | `sso-v*` | `release-sso.yml` |
| `django-lux-sso-client` | `tools/django-lux-sso-client/` | `sso-client-v*` | `release-sso-client.yml` |

Their versions live in package-local version files:
`tools/django-lux-sso/dlux_sso/VERSION` and
`tools/django-lux-sso-client/dlux_sso_client/VERSION`. Each package's
`pyproject.toml` derives metadata from `__version__`, so bump the package's
`VERSION` file and the workflow checks the tag matches it. To release one:

```sh
# bump tools/django-lux-sso/dlux_sso/VERSION, then:
git tag -a sso-v0.1.1 -m "django-lux-sso 0.1.1"
git push origin sso-v0.1.1
```

The companion release jobs build through each package's `build.py` helper. Do
not replace that with `python -m build` while the job working directory is the
package directory: each companion also has a local `build.py`, which would shadow
PyPA's `build` module and recursively invoke itself.

**One-time setup per companion** (same pending-publisher flow as above): add a
PyPI pending publisher for project `django-lux-sso` bound to workflow
`release-sso.yml`, and another for `django-lux-sso-client` bound to
`release-sso-client.yml` — both using the `pypi` environment. Until
`django-lux-sso` is published, `pip install django-lux[sso]` will fail (base
`pip install django-lux` is unaffected).

---

## CI test suite

The CI workflow ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs
the curated package Django suite through
[`dlux/tests/test_all.py`](../dlux/tests/test_all.py). That runner uses
`dlux.tests.settings` as the shared package-local test settings module and
includes `test_defaults_and_urls`, scaffold checks, backup/report coverage,
notifications, permissions, middleware, and utility tests. Its `dlb-viewer` job
runs `go vet` and `go test -race` for the backup viewer in `tools/dlb-viewer`,
with the Go version the release build uses.

CI's `test-postgres` job runs the same suite against PostgreSQL 17, the database
every deployed stack uses. SQLite hides what PostgreSQL enforces: foreign keys are
checked at once, `SELECT ... FOR UPDATE` really locks, and a closed connection
stays closed. When the release runs the tests itself, it calls the narrower
`settings-postgres.yml`, which runs only `dlux.tests.test_settings_persistence` on
PostgreSQL; distribution builds depend on it so the concurrent-writer contract cannot
silently skip on SQLite.

The test jobs run the suite with `--parallel auto`: Django splits the test
classes across one process per CPU, each with its own copy of the test database.
`tblib`, installed by those jobs, carries a failing test's traceback back to the
main process; without it the first failure stops the whole run. A test therefore
cannot rely on another test having run before it in the same process: a cache, a
task registry entry or an import that an earlier test left behind is not there in
a fresh worker. Locally, `pip install tblib` and add `--parallel auto` to
`test_all.py`.

`dlux.tests.settings` prints only errors, each as
`[ERROR <logger> <file>:<line>] <message>`, so an unexpected one names its source;
`django.request` is left out, because every 5xx a test provokes is asserted by its
status. A test that triggers a failure on purpose is decorated with
`expect_logs(('dlux', 'ERROR'))` from `dlux.tests.harness`: it then asserts that
the failure was logged, and the expected traceback stays out of the output, where
GitHub's Python problem matcher would mark it as an error.

Every test step runs under `timeout --signal=ABRT` with `PYTHONFAULTHANDLER=1`,
and every test job has a `timeout-minutes` ceiling above it: 20 minutes for the
full suite in a 30-minute job, 10 minutes for `settings-postgres` in a 15-minute
job. The full suite normally takes 3–6 minutes on a hosted runner, and every
job ends its log with the 25 slowest tests (`--durations 25`). The test matrix
runs Python 3.12 on the Django 5.2 LTS and Python 3.13 and 3.14 on the newest
Django. A hung or stalled test therefore
fails its job with every thread's Python stack in the log, which names the
blocking call and any thread an earlier test left running. Locally,
`timeout -s ABRT 20m` with `python -X faulthandler` gives the same dump.

The suite resolves no hostnames. `dlux.tests.settings` installs
`dlux.tests.offline_dns`, which answers every name except `localhost` at once with
"no such host" (`EAI_NONAME`), as a stack without that service would. Stack
service names such as `smtp-relay`, which the System Settings form probes every
time it is built, and `ocr` never reach the machine's resolver, so a resolver
that stops answering cannot add its timeout to each lookup. A test that needs a
listening service binds it on `127.0.0.1` and passes that address, as the relay
availability tests in `test_email_step` do.

`dlux.tests.settings_postgres` is `dlux.tests.settings` with a PostgreSQL
`DATABASES`. It requires `DLUX_TEST_POSTGRES_DB`, `DLUX_TEST_POSTGRES_USER`,
`DLUX_TEST_POSTGRES_PASSWORD`, and `DLUX_TEST_POSTGRES_HOST`; the optional
`DLUX_TEST_POSTGRES_PORT` defaults to 5432. Use a disposable database server with
permission to create test databases. These variables are test-only. To run the
suite locally against a throwaway server (install `psycopg2-binary` first):

```bash
docker run -d --rm --name dlux-pg-tests -e POSTGRES_DB=dlux_tests \
  -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=test-only \
  -p 127.0.0.1:55432:5432 postgres:17
DJANGO_SETTINGS_MODULE=dlux.tests.settings_postgres \
  DLUX_TEST_POSTGRES_DB=dlux_tests DLUX_TEST_POSTGRES_USER=postgres \
  DLUX_TEST_POSTGRES_PASSWORD=test-only DLUX_TEST_POSTGRES_HOST=127.0.0.1 \
  DLUX_TEST_POSTGRES_PORT=55432 .venv/bin/python dlux/tests/test_all.py --noinput
docker stop dlux-pg-tests
```

Test-only apps under `dlux/tests/` that define models need migrations: Django
creates an unmigrated app's tables before the migrated ones, so a foreign key to a
dlux table (every `ScopedModel` has one to `dlux_scope`) fails on PostgreSQL.
`document_files_app` is migrated for this reason. When you change its models, run
`makemigrations document_files_app` with `DJANGO_SETTINGS_MODULE=dlux.tests.settings`;
`dlux.tests.test_fixture_migrations` fails while the migrations lag behind.

Projects that call `dlux_settings(globals())` automatically replace the default
cache with a process-local memory cache during `manage.py test` and pytest runs.
This prevents test `SystemSettings`, sessions, and throttles from leaking into a
development stack's shared Redis. Set `DLUX_ISOLATE_TEST_CACHE=False` only when
the test environment already points at a dedicated disposable cache.

Keep external/manual probes such as `test_m2m.py` and `verify_detailed_logs.py`
out of `TEST_LABELS` unless they are converted to the shared package harness.
Once CI is green on `main`, it can be treated as the required branch-protection
gate for package changes.
