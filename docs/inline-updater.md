# Verified Inline Updates

Generated DjangoLux Compose projects use Composer for inline package updates.
DjangoLux decides whether an update is allowed and records intent; Composer
fetches, verifies, stages, activates, health-gates and rolls back from outside the
application container. The project image is always the fallback runtime.

## Requirements

This architecture applies only to generated Compose stacks. It requires:

- Docker Compose 5.3.0 or later, for the `pre_start` init containers (the stack
  contract records it as `minimum_compose_version`);
- the Composer service topology (`composer-agent` and `composer-executor`)
  running as services in the deployment, at or above the
  Composer version the running release declares in `requires.services.composer`;
- a writable `dlux_runtime` volume for the state owner, `worker`; and
- stack schema 5, whose `worker` service runs DjangoLux's
  [Task Runner](task-runner.md).

Each release manifest declares the Composer it needs. A Composer below the floor
of the release it is offered reports that requirement instead of attempting an
install it cannot finish, and the Updates card names the floor when the resident
Composer is older (see [Deployment operations](#deployment-operations)). Update it
on the host with `./start.sh self update`, then `./start.sh agent update`.

Ordinary Django installations and non-Compose deployments run without this update
path. They remain fully usable; they simply receive no Composer-driven inline
updates, and `DLUX_INLINE_UPDATES_ENABLED` defaults to off for them.

For an existing generated stack, run `./start.sh check`, review what it reports,
and apply the recognized repairs with `./start.sh check --fix` when Composer
reports missing infrastructure: it installs the Composer services and migrates
obsolete `dlux-updater` wiring. A stack below schema 5 has no `worker` service to
run DjangoLux's tasks, so this DjangoLux is not installed inline onto it. Move it
with Composer 1.10 or later: put the project image on this DjangoLux first
(pull it, or bump the pin and rebuild it), then run `./start.sh check --fix`,
which adds `worker` once the image has `dlux_worker`, and recreate the stack. A
development stack bumps the pin, runs `./start.sh -d check --fix` (which reads
the pinned version) and then `./start.sh -d -b` (see
[Stack Schema Stamps](stack-schema.md#changes-by-schema)).

There is no in-container executor: `DLUX_UPDATE_EXECUTOR` is ignored (see
[Deprecation Countdown](deprecation-countdown.md#in-container-update-executor)),
and a deployment without Composer gets a card that reports it rather than a
fallback.

## Which updates a deployment allows

`DLUX_UPDATE_POLICY` in `.secrets/.env` names the update paths a deployment
allows. An operator who ships images from their own pipeline sets `inline` and
keeps DjangoLux runtime updates on the card while every image and Composer update
comes from the server. One whose deployments take only the images their developer
builds, with the DjangoLux inside them, sets `image` or `image,composer`.

The value is `all`, `none`, or a comma list of the paths it allows: `inline`
(DjangoLux inline updates), `image` (application image updates) and `composer`
(resident Composer updates).

| Path | `all` (default) | `image,composer` | `image` | `inline` | `none` |
| --- | --- | --- | --- | --- | --- |
| DjangoLux inline update | allowed | refused | refused | allowed | refused |
| Application image update (card or control link) | allowed | allowed | allowed | refused | refused |
| Composer update (`agent-update`) | allowed | allowed | refused | refused | refused |
| Control-link recovery deploy (a full `composer update`) | allowed | allowed | allowed | refused | refused |
| Update checks, `agent-check`, the deployment check, inline rollback | allowed | allowed | allowed | allowed | allowed |
| The operator's own `./start.sh update` and `./start.sh agent update` | allowed | allowed | allowed | allowed | allowed |

An empty value means `all`. A list's order, case and spaces do not matter, and
naming all three paths is `all`. Any other value, an empty item or a keyword inside
a list counts as `none` and the doctor warns, so a typo never allows more than was
meant. `DLUX_INLINE_UPDATES_ENABLED` stays a
separate switch: it says whether this deployment has the inline updater at all,
and the policy narrows what it may do. Generated stacks set the switch on in
`compose.yml`, so the policy is the setting an operator changes.

Both sides refuse. DjangoLux refuses when the request is made (the card, the
control link, the Operations run) and again when the worker would hand a queued
request over (an inline update, an image update or a queued `agent-update`), so a
request made before the policy changed neither backs up nor enters maintenance nor
reaches Composer. Composer 1.11.0 or later refuses the same requests on the
resident pair, which `web` cannot reconfigure: a compromised `web` that writes the
image trigger or an `agent-update` request directly gets a refusal, not a deploy.

The generated `compose.yml` passes `DLUX_UPDATE_POLICY: "${DLUX_UPDATE_POLICY:-all}"`
to `web` and `worker` (through the shared environment block) and to
`composer-agent` and `composer-executor`. `./start.sh check --fix` adds the
mapping to an existing stack.

### When the application and the resident pair disagree

The pair reads the policy when it is created, so after an edit to
`.secrets/.env` it enforces the old value until it is recreated.
The agent reports the policy it enforces in `agent/agent-status.json`, and
DjangoLux allows **only what both values allow**, because Composer refuses the rest
anyway. The Updates card and `dlux_doctor`
(`updater.update_policy`) then warn with both values; run `./start.sh` on the
server, and Composer recreates the pair with the secrets file's value.

A resident Composer older than 1.11.0 reports no policy. While the application
restricts updates, the card and the doctor warn that the pair does not enforce
it: only DjangoLux refuses, which does not hold against a compromised `web`.

A list other than `inline` alone needs a resident Composer of 1.12.0 or later. An
older pair reads the list as `none` and refuses every update, so the card warns
about the difference and the doctor names the fix: `./start.sh agent update`.

### What the Updates card shows

![The Updates card: DjangoLux, the application, the Composer agent and the last backup](images/updates-card.webp)

The rows keep their versions and update targets. A row whose path the policy refuses
loses its update button. Checks and rollback stay. A note under the rows says what
the policy turns off and where those updates come from, and names any mismatch.

An application update that the policy refuses, or that
[needs newer stack files](#when-the-image-needs-newer-stack-files), turns the icon of
its row grey and off (`aria-disabled`): a press does nothing, and its bubble gives the
reason to a mouse, a finger, the keyboard and a screen reader. The icon is green only
when a check found nothing newer. Where the policy refuses DjangoLux updates, the
DjangoLux row still names a newer release at its end. The bubble of its check icon gives
the reason to a mouse, the keyboard and a screen reader; a tap checks, so on a phone the
note under the rows gives it. A check covers both rows, so while the application's icon
is off a new one starts from the DjangoLux row, or from the review window when that row
offers an update.

## Deployment architecture

### Who does what

| DjangoLux (`web` and `worker`) | Composer (`composer-agent` and `composer-executor`) |
| --- | --- |
| Update policy: release channel, skip list, check interval, and whether an offered release is admitted | Network fetch and verification of releases from PyPI, including whether a release is inline-safe |
| Locking: one operation at a time, serialized through the `DluxUpdateState` row | Staging: the agent downloads and stages the wheel |
| Backup admission: the pre-update backup finishes before any intent is written | Activation: the executor swaps the release on `dlux_runtime` |
| Intent: request files on the runtime volume | Restart and health-gating of the services that load DjangoLux |
| Durable application state: runs, versions, release notes, audit events | Rollback when the candidate does not come back healthy |

The executor sits on the internal `docker_proxy` network only and never fetches a
wheel itself; the agent, which has egress, stages it. Because Composer performs
all network and container operations from outside the application container, a
failed candidate is rolled back by a process that is not being replaced.

DjangoLux's side runs on its [Task Runner](task-runner.md) in the `worker`
service (`python manage.py dlux_worker`). The `dlux-state-tick` schedule entry
runs `dlux.tasks.dlux_state_tick` every five seconds: a small write-side loop that
publishes state and intent on the runtime volume and reads Composer's answers
back. `web` mounts `dlux_runtime` read-only and records an administrator's intent
in the database; `worker` mounts it read-write and is the only DjangoLux service
that writes it. The services, networks and privileges are described in
[Composer Agent Integration](composer-agent.md#generated-topology).

The scaffold has no `dlux-updater` service. Do not add it back to a stack.

### Boot and ownership

Compose runs two `pre_start` steps on `worker`, each in its own ephemeral
container that must exit 0 before `worker` starts:

1. `dlux_reconcile` repairs the runtime pointer. When a volume release is not
   strictly newer than the release baked into the image, it points the runtime
   back at the image. It touches only the volume, never the database, and always
   exits 0, so it cannot block startup. When the image is below the active release's floor it
   says so on stderr and leaves the pointer alone (see
   [When the image is below the release floor](#when-the-image-is-below-the-release-floor)).
2. `migrator` applies migrations and collects static assets. Two at once on one
   PostgreSQL database run one after the other (`DLUX_MIGRATOR_LOCK_TIMEOUT`, see
   [Deployment Configuration](deployment-configuration.md#core-and-registry-settings)).

Both run under the runtime supervisor (`python -m dlux.updater.supervisor
--no-watch`), so they use the same runtime-active release gunicorn serves
templates from; run raw, `collectstatic` would collect from the baked image. They
live on `worker` because a step inherits its service's mounts, and `web`'s runtime
mount is read-only. Composer passes a deploy's migrator flags to the second step
through `DLUX_MIGRATOR_FLAGS`.

The entrypoint's boot gate, `DLUX_BOOT_GATE`, covers the paths where Compose skips
`pre_start`: a container restarting under its restart policy, which is what a host
reboot does.

`docker compose start worker` on a stopped `worker` is refused by Compose itself
("no hook runner container found … run `docker compose up worker` to prepare fresh
runners"): `start` only reuses the step containers `up` prepared, and a previous
start consumed them. Start it with `./start.sh`, which
prepares the steps again and runs them before `worker`.

| Value | Used by | Behaviour |
| --- | --- | --- |
| `off` | the `pre_start` steps | No gate. A step inherits the entrypoint and would otherwise wait for the migrations it applies. |
| `apply` | `worker` | When `migrate --check` finds unapplied migrations, runs `dlux_reconcile` and `migrate` itself, and refuses to start if they fail. |
| `on` (default) | `web` and every other service | Waits until `migrate --check` passes; never applies. |

`web` does not depend on `worker`; it waits on the migrations themselves, so a sick
worker delays nothing once they are applied.

### Who decides the runtime volume is usable

Only the process that writes the volume. `web` mounts `dlux_runtime` read-only,
which is the intended arrangement, so a writability probe in `web` describes the
web mount, not the mount an update runs against. Do not grant `web` write access.

The worker records its own verdict on the update state row each tick
(`worker_seen_at`, `worker_volume_problem`, refreshed at most once a minute while
unchanged). The update panel, the queue guard and the `updater.runtime_volume`
check in [Deployment Doctor](doctor.md) all read that recorded verdict; `web` never
probes for itself. Until a writer has reported at all (a fresh install, a
single-process deployment, a management command on a laptop) the calling
process's own probe stands in, because it is the only evidence available.

A writer that reported and then went quiet for more than ten minutes is treated as
gone: queueing an update or an operation is refused with that reason rather than
accepting a run nothing would drain, and the state exposes `worker_stale`.

`worker_stopped` is `true` when, besides, no task worker has sent a heartbeat (a large
pre-update backup keeps a worker from reporting, not from running). While an update runs, its
dialog cannot be closed; with `worker_stopped` it says that the worker has to be started with
`./start.sh`, can be closed, and opens again by itself once the worker is back.

### What refreshes the reported versions

`dlux_reconcile` runs before migrations and only repairs the runtime pointer on the
volume; it never writes the database. The database side is
`UpdateService.reconcile()`. The worker's state tick runs it once per worker process
(so after `migrator`), and again whenever the recorded baked version stops
matching the installed package (an image swap under a running worker) or the
runtime volume's generation advances (a release activated by Composer).

### How `web` and `worker` restart on a new release

Both services run their command under the supervisor:
`python -m dlux.updater.supervisor -- <command>`. The supervisor puts the active
release on `PYTHONPATH` and starts the command in a process group of its own.
When `state/generation` on the runtime volume changes, which happens on every
inline update and rollback, it restarts the command:

1. It sends SIGTERM to its direct child only, so a server that stops its own
   workers does so: Celery's warm shutdown lets running tasks finish, and
   gunicorn finishes in-flight requests.
2. Once the direct child has exited, it sends SIGTERM to what is left of the
   process group (the server a `bash -c` wrapper started).
3. It waits until every process in the group has exited. A server still finishing
   an in-flight request keeps its port until then.
4. After `--grace-seconds` (default 30) it sends SIGKILL to the group.
5. Only then does it start the command again, under the new release.

That happens before the new release's migrations are applied: Composer recreates
`worker`, whose steps apply them, only then, and the entrypoint's boot gate runs only when a
container starts. So the release waits by itself. When DjangoLux runs from the runtime
volume, a web process (while it loads the site, before gunicorn or `runserver` listens) and
`dlux_worker` compare DjangoLux's own migrations with the database every half second and go on
once none is missing (`dlux.updater.own_migrations`). Visitors keep the maintenance page until then.
After ten minutes without them the site opens as it is and the log names what is missing. A database
that does not answer is not waited for. A copy from the image, on a laptop or in a test never waits.

A SIGTERM or SIGINT sent to the supervisor (`docker stop`) is passed on and waited
on the same way, and the supervisor exits with the command's exit code.

Composer restarts `web` after the swap and recreates the service that applies
migrations. A task service such as a project `celery` that runs under the watching
supervisor is not restarted by Composer as well: its supervisor already restarted
it on the generation change, and a second restart stopped it mid-task.

`web`'s command is a `bash -c` wrapper that picks `runserver` or `gunicorn` from
`DEBUG_STATUS`. It `exec`s the server, so the server is the supervisor's direct
child, not a shell that dies on SIGTERM before the server does.

The two halves reach a stack in different ways:

- **The supervisor** is the image's baked DjangoLux. It is PID 1 and starts before
  any volume release is on `PYTHONPATH`, so a change to it reaches a stack only
  through a rebuilt image. Inline updates do not replace it.
- **The `exec`** lives in the project's `compose.yml`. It takes effect on the next
  `./start.sh` that recreates `web`, whatever the image.

Keep the `exec` in a hand-edited `compose.yml`. Without it, a supervisor that waits
only for its direct child starts the next gunicorn while the old master still holds
port 8000. The new master logs `Address already in use`, exits 1, and takes the
`web` container down with it.

## Checking for updates

### Which releases are eligible: stable and beta

Stable is the default and admits no prerelease. Beta is a persistent, explicit
opt-in (the **Include beta releases** switch on the Options card, or
`composer dlux channel beta` on the host) and it widens *eligibility only*:
digest, attestation, manifest, migration and image-floor checks are identical on
both.

Turning it off never downgrades anything. A check only ever offers versions
strictly above the installed one, so a deployment on a beta that leaves the beta
channel waits for the next stable release above it rather than being walked back.
Going backwards is the rollback path, which has its own checks.

A release whose update was undone on this deployment is held back: Composer leaves it
out of what it offers and lists it as `quarantined` in `package-available.json`. The
card names each held release newer than the running one, with Composer's reason and the
command that tries it again (`held_releases` in the card's state).

Changing the channel clears the last check, because its offer answered the other
channel: the card shows **Check for updates** instead of **Review** until a check
on the new channel finishes. The worker's state tick starts that check itself,
within seconds of publishing the new channel; if another update is running, as
soon as it ends. A prerelease offer the stable channel does not admit is dropped
outright, with the reason.

Three processes need the same answer and none of them can own it alone:

| | reads | writes |
| --- | --- | --- |
| Options UI (`web`) | the database column | nothing; the runtime volume is read-only there |
| Task worker (`worker`) | both | the database column and `state/channel-policy.json` |
| Composer | `state/channel-policy.json` | nothing |

So the administrator's choice is recorded in `DluxUpdateState.update_channel`, and
the worker mirrors it to the policy file that Composer reads. `web` changes only
the column; the worker's next reconcile publishes it. Composer's host CLI has no
database, so it leaves a token-carrying `state/channel-request.json` beside the
policy, which the worker applies and acknowledges in `channel-request.json.ack` on
its next tick: the same hand-off shape as package and image updates. Either way
the switch reports **pending** until the published policy matches, rather than
claiming a change it has not yet made.

Every failure reads as stable: a missing policy (a deployment that never opted
in), an unreadable one, a malformed one, or one written by a newer DjangoLux whose
schema this release does not understand. A malformed policy also *reports* the
error, so corrupting a file can never be a way to turn beta on. The worker
republishes a policy that disappeared with its volume.

Both sides check the channel independently. Composer resolves the candidate from
the policy, and DjangoLux checks again before it offers or applies one. The two
can disagree for a tick after an opt-out, and the safe direction to disagree is to
offer less.

### How often Composer checks, and checking now

Composer's resident agent checks PyPI for DjangoLux releases and the registry for
project images on an interval. **Check for updates every** on the Options card
sets it with a slider (5 minutes to 24 hours, default 15 minutes; dragging updates
the label, releasing saves). The choice is stored in
`DluxUpdateState.check_interval_minutes` and published by the worker to
`state/check-policy.json` as `{"schema_version": 1, "interval_seconds": N}`. The
agent reads that file on every loop tick, so a change takes effect within seconds,
and a shorter interval pulls the next scheduled check forward. Without the file
the agent's `--check-interval` applies; the scaffold passes 900 seconds.

**Check for updates** is a request, not a read. The worker writes
`state/check-request.json` with the check run's token; the agent re-checks both
images and packages immediately and acknowledges in `check-request.json.ack`, and
the next worker tick finishes the run from the fresh report. A repeat click
within 10 seconds of a finished check returns that check's result, and a click
while a check is running follows that check.

When Composer does not acknowledge within 20 seconds (a slow connection, or an
agent that is not running), the run ends and its log says so. A newer release in
the last report stays on offer, but an old report is never shown as "up to date":
the card says that Composer has not finished yet (`last_check_error_code:
"no_answer"`) and replaces that line as soon as the answer arrives.

On every tick the worker also reads the report of Composer's own scheduled
checks, so a release found there reaches the card within a minute, without a
click. It waits while an update runs, and it leaves alone a report for the other
release channel and a scheduled check that failed: the last answer stays.

DjangoLux also queues a check run of its own once `DLUX_UPDATE_CHECK_INTERVAL`
seconds (default one day) have passed since the last check; the
`dlux-update-check` schedule entry looks hourly. The check owed after a channel
change does not wait for that look.

A check that fails because the release needs a newer Composer ("DjangoLux X
requires Composer >=Y; this deployment is running Z.", or the report's
`error_code: "composer_floor"` with `error_params` `release`, `requires` and
`running`) reaches the card as `last_check_error_code` and
`last_check_error_params`, which it words in the reader's language. Once the
resident Composer reports a version that meets the floor, after
`./start.sh agent update` or the Composer row's update, the card stops showing
the error and the next hourly look queues a fresh check whatever the interval.

The card ends a check on whichever request sees the run finish: the run poll, any
state read (the 60-second background refresh, or the poll's own fallback when the
run endpoint fails), or the tab becoming visible again, which polls at once
instead of waiting for a timer a background tab may hold back for a minute.

### Release notes for the offered release

The availability report may carry the offered release's own notes. Composer reads
them from the same verified wheel that decides `inline_safe` and publishes the
manifest's `display` block (`summary`, `highlights`, `release_url`) as `display`,
or the whole manifest as `manifest`. Composer 1.9.1 or later publishes them; an
older one publishes only the version and `inline_safe`.

The check stores them as `DluxUpdateState.latest_manifest`, bounded like a
validated manifest (summary 1000 characters, 8 highlights of 160) and keeping
`release_url` only when it is that release's own GitHub page; notes naming
another version are dropped. The review dialog lists the highlights, or the
summary when there are none, above the generic "Bug fixes and improvements" line.
A report without notes clears the previous offer's, and the dialog then shows the
generic line alone. Nothing here reaches the network; the notes come off the
runtime volume like the rest of the report.

### Notes on the other rows, and skipped releases

The Updates card opens every product's notes in one window (`release_notes.js`,
`#dluxReleaseNotesModal`), each text kept in its own direction:

- **DjangoLux**: the notes button opens the installed release's own notes,
  read from its package (`active_manifest`).
- **Composer**: Composer's `agent-check` reports the running release's notes and,
  when an update is offered, that release's notes from the
  `org.dlux.composer.release-manifest` label of its image (Composer 1.13.0 or
  later reports them). The row's notes button opens the running release's notes
  while the pair still runs the version the check saw; the offered version opens
  its own. Both are bounded like DjangoLux notes, and `release_url` survives only
  as that Composer release's GitHub page.
- **ScanLink**: the card's notes button opens the notes typed when the newest
  installer was uploaded (see [ScanLink](scanlink.md#publishing-installers)).

Skipping a version also records, in `DluxUpdateState.skipped_releases`, when it
was skipped and the notes it was offered with (none when it was skipped by number
before being offered). Each skipped chip opens them; un-skipping forgets them.
`skipped_versions` stays the plain list the check reads, so a rollback to a
release without the record keeps every skip, and a skip made there shows here
with no date and no notes.

## Update handoff

After superuser approval, DjangoLux writes an update request on `dlux_runtime`.
Composer publishes its acknowledgement and the latest installable release
metadata. An absent availability document is **unknown**, never "up to date".

Release eligibility remains strict. Composer honours the release manifest's
schema, migration effect, rollback compatibility, service requirements, baked
image floor, and `install.inline` permission. An inline-forbidden release requires
a normal project-image rebuild; Composer execution does not make a
database-destructive migration safe to apply from a volume.

Update admission serializes through the DjangoLux state row. Only one inline run
is active at a time, and an image update and an inline update cannot be admitted
concurrently. When a pre-update backup is requested, DjangoLux finishes it before
the update intent is written.

An inline apply or rollback started from DjangoLux (the Options card or
`/sys/api/dlux-update/`) runs in the task worker:

1. **Space.** An apply is refused before anything else when the runtime volume has
   less than 32 MB free, the room to stage a release and still write Composer's
   status and acknowledgement. The message names the free space.
2. **Backing up.** The worker takes the backup the run asked for: `backup_mode` is
   `data` (default), `full` or `skip`; a rollback takes a data-only one. The run
   reads *Backing up* ("Creating a data-only pre-update DjangoLux backup."), the
   backup's token is stored on the run, and a failed backup fails the run, so
   Composer is never asked to swap code. The step runs in the release being
   updated *from*.
3. **Hand-off.** The worker writes `state/package-update-request.json` (the run's
   token, mode `apply` or `rollback`, target version and backup mode) and moves
   the run to *applying*. A second request is refused while Composer has not
   acknowledged the first, because two swaps of one volume would race over
   `active.json`.
4. **Composer** stages, swaps, restarts and health-gates the release, then
   acknowledges. A Composer from 1.13.1 on writes each step to
   `state/deploy-status.json`, and the card shows it in words with its own place on
   the bar (`serialize_run()["stage"]` while `web` answers, the proxy-served file
   while it does not). Older news changes nothing: neither the bar nor its words go
   back within one run. An older Composer reports no steps: the card stays at
   *Handing over to Composer*, and reads *Restarting the site* once web stops
   answering.

`./start.sh dlux update` and `./start.sh dlux rollback` go to Composer directly
and do not pass through this step; Composer takes the snapshot itself instead,
through `manage.py dlux_backup` (see the Composer docs for `--backup`).

### What finishes a handed-off run

Writing `package-update-request.json` is the end of DjangoLux's part: nothing in
the web or worker process can observe what Composer does next. The worker tick's
`tick_package_update()` reads the answer back from
`package-update-request.json.ack` (the token and the exit code), reconciles the
versions the Options card reports, and finishes the run:

| Composer's answer | The run |
| --- | --- |
| exit 0, and the check below passes | completed |
| exit 0, and the check below fails | failed, naming what is active and what runs |
| rolled back (from Composer's own result) | rolled back, with Composer's message |
| exit 3, whatever the result says | failed: the rollback was not healthy either, and the deployment needs an operator |
| any other exit | failed, with Composer's message or the exit code |

Composer's result is `state/package-update-result.json`: it names the run's token,
and holds the `message`, the log of the steps and, for a failure, the services' state
and last log lines in `detail`. No proxy route serves it. The worker adds the steps to
the run's log and keeps the detail in the run's `report` (`composer_detail`), which
only the run's own address sends, to those who may start an update. The card says
that a failed update was undone, with the reason, and offers the detail to open.

Whatever the worker writes to the two files the proxy serves (`deploy-status.json`,
`deploy-log.txt`) goes through `_public_text()`: no addresses, and nothing a database
error quotes.

A Composer before 1.13.1 leaves only its `message` in `deploy-status.json`. When that
has several lines, the first is the reason and the rest goes to `composer_detail`.
When Composer fails before that result exists (staging, the attestation check, the
hand-over to the executor), it marks the run's own record `failed` with the reason
under `error`; DjangoLux reads that reason when the record names the run's token
(`run_token` or `request_token`). Only when neither is there does the run say
"Composer could not apply the release (exit N)".

An exit 0 is checked before the run is reported complete:

1. The active release (`state/active.json`, as the supervisor serves it) must be
   the run's target for an apply, and must have moved off the source release for
   a rollback. Otherwise the run fails at once: reconcile has kept or restored
   another release, for example a newer one baked into the image, or one the
   image is too old to run.
2. The worker running the tick and `web` must both report that release. The worker
   reads its own `dlux.__version__`; `web` answers a signed request to
   `/sys/api/dlux-update/runtime-health/` at `DLUX_UPDATE_WEB_URL`
   (`http://web:8000` on a generated stack). A process still on the old release is
   waited for, tick by tick, for up to 3 minutes; then the run fails, naming it.
   When `web` cannot be asked at all (no address, or no answer), the run log says
   so and the check rests on the worker.

The run report records `active_version`, `worker_version` and `web_version`.

Reading the ack is also where the now-active release's static files are collected
(`collectstatic --noinput --clear`, with the release on `PYTHONPATH`). Composer's
swap does not collect them, and without this step the deployment would serve the
previous release's CSS and JS against the new release's templates: unstyled
controls and dead scripts, with no error anywhere. It runs after any
acknowledgement, since an apply, a rollback and a rolled-back apply all change
which release is active. A collect that fails does not fail the run (Composer
swapped and health-gated the release, so it really is active), but it is named in
the run log and recorded as `static_collected: false` in the run report. Until
`manage.py collectstatic --noinput --clear` runs on the deployment, it serves the
previous release's static files.

A worker that dies before the hand-off, during the pre-update backup, leaves a run
nobody is working on. The next worker ends it as failed, together with its unfinished
backup, says that nothing was changed, and the card can start another.

A hand-off Composer never acknowledges is failed after 30 minutes. Composer's own
work is bounded (download, swap, restart, health wait), so past that nothing is
coming, and a run left active would block every later update. When the runtime
volume is full (under 1 MB free) two minutes into the hand-off, the run is failed
then: Composer can write neither its status nor its acknowledgement, and the
message says to free space on the volume.

A run that stopped before Composer tried the release (the space check, the
pre-update backup, a worker that died before the hand-off) does not mark that release
as failed: the card's "already failed to install" warning and its acknowledgement
appear only after a hand-off to Composer failed or was rolled back. The release may
still be active in that case; check the `composer-executor` logs, and trust the
Options card for what is actually installed.

### What the card offers after an update

Neither of the fields that describe what the panel may do next is written by the
process that performs the swap: Composer is outside the container.
`reconcile()` derives them from what is actually on the volume:

- The update offer (`latest_compatible`) is stood down once the recorded latest
  release is no longer newer than the active one, so an installed release stops
  being advertised. Raising an offer stays with a check run, where the skip list
  and inline-safety are decided.
- The recorded latest release (`latest_version`) is raised to the active one
  when a release installed outside a check run, such as `./start.sh dlux update`
  on the host, is newer than what the last check recorded.
- `previous_version`, which drives the Rollback button and its admission check,
  is the newest staged release below the active one, else the release baked into
  the image: exactly how Composer picks its rollback target. A target below the
  baked version is not offered, because reconcile resets anything under that
  floor and the rollback would be undone on the next pass.
- A rollback runs older code on the newer schema, which is allowed only when the
  release being left and every release between it and the target that DjangoLux
  can read (the staged releases, and the release the worker runs) declare
  `migrations.rollback_compatible: true`. The rollback review then warns that a
  rollback changes code and static files only and never reverses migrations, so
  the pre-update backup no longer matches the database: restoring it later means
  updating back to its version first, or **Ignore database version mismatch**
  (see [Backups](backups.md)). When
  one of them declares `false`, the review names it, the Roll back button stays
  off and the request is refused: restore the backup taken before that release
  instead. The state endpoint reports this as `rollback_blocked_by` and
  `rollback_schema_warning`. Composer's `dlux rollback` applies the same rule.
- `active_manifest` and `previous_manifest`, the installed release's notes on the
  DjangoLux row and the notes in the rollback review, come from each release's own
  `dlux/release-manifest.json`: the staged release under `releases/<version>/`,
  or the image's package for the baked version (the first copy outside the runtime
  volume, so a worker running a volume release still reads the image's). Only
  `display` (or a schema-1 manifest's top-level `summary`, `highlights`,
  `release_url`) is kept, bounded like the offered release's notes, and nothing is
  kept when the manifest names another version. They follow every apply, rollback
  and image rebuild, Composer's included.

### The end of an inline update

Once Composer acknowledges, the worker reconciles the state row (versions, the
rollback target and both releases' notes), collects the active release's static
files and finishes the run. `manage.py` output joins the run log without DEBUG log
records (lines starting `DEBUG:` or `DEBUG `), so a project that turns debug
logging on, for example with `logging.basicConfig(level=logging.DEBUG)` when
`DEBUG` is set, does not fill the update dialog with them.

DjangoLux writes its own run-log lines in the site's default language. Composer's
messages and command output stay as written, and the dialog gives every line its
own direction, so an English line reads correctly in a right-to-left dialog.

Of two administrators who start an operation at the same moment, one is refused (HTTP 409, in
the language of the page), and that dialog then follows the other's run.

Success turns the dismiss button into **Finish**, and closing the dialog reloads
the page: the card's rows were rendered by the previous release (the Backup &
Restore time only server-side) and the page still runs that release's scripts.
Closing after a failure leaves the page as it is.

## Image updates

### The end of an image update

An image update has two finish lines. Composer writes `ready` to
`state/deploy-status.json` once the containers are recreated and migrated; the new
web container's DjangoLux then marks the `DluxImageUpdate` completed (the worker's
state tick runs `_finalize_image_update`) and lowers the maintenance flag. Until
then the proxy answers 503 with the maintenance page Composer publishes on the
runtime volume (`proxy/maintenance/`).

- When the update starts, DjangoLux resets both `deploy-status.json` (to
  `preparing`) and `deploy-log.txt`, so the modal never shows the previous
  update's log while the backup runs. It then takes the pre-update backup, raises
  the maintenance flag and writes `state/image-update-request.json`.
- Until that reset, `deploy-status.json` holds the end of the last update. The
  modal compares its `request_token` with the update it started and ignores
  another update's status, and a `failed` without a token: a service restart can
  write one, Composer names the request in every failure of an image update. When
  the file has not changed for 20 seconds, the modal asks the state endpoint, so
  an update that ends before Composer starts (a failed backup, a refused policy)
  shows its own reason.
- An update Composer does not acknowledge within two minutes fails, as does one
  that has not completed within an hour; either way the maintenance flag is
  lowered.
- The update modal is locked while the update runs, as it is for an inline update.
  On `ready` it polls the state endpoint until web answers and the update reads
  completed (from `state.image.last_update`, matched by token) or failed. Success
  turns the bar green and the dismiss button into **Finish**; closing the modal
  then reloads the page, because the page that starts an update runs the release
  it was loaded with. A failure unlocks the modal with the error.
- Composer can add `warnings` to `deploy-status.json`: a list of redacted
  one-line strings, repeated in every status written after the warning arose. The
  state tick copies each one, once, into the update's progress log as a
  `Composer warning: …` line, where it outlives the next deploy's status. The
  update's JSON (`image_update`, and `state.image.last_update` on the card) carries
  them as `warnings`. The modal lists them under **Composer reported** while the
  update runs and when it ends. A completed update with warnings reads
  **Image update completed with warnings**, with an amber bar and a warning toast;
  a failed one shows its error and the warnings together.
- The maintenance page treats every end state (`ready`, `completed`,
  `rolled_back`, `failed`) as a reason to probe the URL it is shown at, and reloads
  that URL once the app answers.

From stack schema 3 (Composer 1.7.0 or later) the maintenance page is not a
project file. It ships in the Composer image; `composer-agent` publishes it on
every start to `/opt/dlux-runtime/proxy/maintenance/` and the proxy serves it from
the runtime mount it already has, with its CSS and JS under `/_dlux/maintenance/`
so they load while `web` is down. The proxy sends both the page and its assets
with `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src
'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri
'none'; form-action 'none'; frame-ancestors 'self'`, so the page runs only its
own script and style files, never inline code, and talks only to this site. A project page goes in `.proxy/maintenance/`, follows
the same policy, and is published by `composer check --fix`. A stack stamped with an earlier schema
serves `.proxy/maintenance.html` from a bind mount until `composer check --fix`
(resident agent 1.7.0 or later) migrates it; a customised page is kept as the
override. See [Stack Schema Stamps](stack-schema.md).

### When the image moves backward

`state/active.json` with `source: image` means "whatever the image bakes".
DjangoLux reads it that way, but Composer reports its `version` field as the
installed release. When the baked package moves to an older version under an
image activation (an older application image, or a removed source mount),
reconcile rewrites the file with the baked version and the same generation. It is
a label correction, not a new runtime; without it Composer would call the
deployment up to date with a release it is not running, and offer no update.

### When the image needs newer stack files

An application image may need stack files newer than the deployment has: an image
baking DjangoLux 1.16 needs stack schema 5 (the `worker` service), and its updater
runs only there. What an image needs is the stack floor of the DjangoLux release
it bakes (`dlux.contracts.stack.STACK_SCHEMA_FLOORS`: DjangoLux 1.16 needs 5). Its
`org.dlux.stack-schema` label (which Composer 1.12.1 or later publishes as the
availability entry's `stack_schema`) names the schema its project files were written
for, which may be newer than the release needs, so it counts only for an image that does
not name its DjangoLux. What the
stack has is the `DLUX_STACK_SCHEMA` stamp in the app container's environment.

When the image needs more, the card lists it with its icon grey and off, and says
"This image needs stack schema N; this deployment's stack files are schema M. Run
./start.sh check --fix on the server first, then update." (`get_ui_state()`:
`image_update_blocked_code: "stack_schema"`, `image_update_blocked_params`
`required` and `deployed`), and `queue_image_update()` refuses with the same
sentence. An unstamped stack is not gated, as the doctor's `stack.schema` reads it.
Composer 1.12.1 or later refuses the same deploy in its version gate, for cards
that predate this one, unless the deploy is run with `--force`. Composer 1.13.0 or later
asks the DjangoLux inside the image, so it also knows the needs of a release that is
newer than the one drawing the card.

### When the image is below the release floor

A volume release carries only DjangoLux; everything it imports comes from the
image. Its manifest's `requires.baked_image` names the oldest baked DjangoLux it
runs on, as `>=X.Y.Z` (a bare version means the same). The supervisor reads it as
a PEP 440 specifier, so a compound one such as `>=1.17.0,<2.0` is honoured
whole, and a floor it cannot parse holds the release. When the image is older than that (an application image rolled back under
it), the supervisor does not put the release on `PYTHONPATH`: `web`, `worker` and
`manage.py` run the baked package instead, and each process prints one
`dlux runtime: …` line on stderr naming the release, its floor and the baked
version. `RuntimeStore.read_active()` reports the baked package as active, with
`held` naming the release and the reason, and reconcile marks the Updates card
degraded with that reason. The worker's health file is not written, because the
baked package is healthy.

`state/active.json` is left as it is. Deploying an image that meets the floor
serves the release again on the next start, and reconcile clears the degraded
mark; rolling the runtime back is the other way out.

This decision is made by the image's own supervisor, so it protects images that
bake DjangoLux 1.17.0 or later. An older image runs its own supervisor, which
does not check the floor; Composer 1.11.0 or later refuses that downgrade before it starts the containers,
unless the deploy is run with `--force`. On such an image the release runs anyway,
below its floor. Reconcile still marks the card degraded, and its reason, the
`dlux_reconcile` line and the doctor say that the image's supervisor predates the
floor check, so the release runs on an image below its floor. The remedy is the
same: deploy an image that meets the floor, or roll the runtime back.

### Moving to an image that bakes an older DjangoLux

The active release lives on the runtime volume and is what the supervisor puts on
`PYTHONPATH`, so an image baking an older DjangoLux does not by itself downgrade a
deployment. A gate that reads only the image's baked-version label would refuse
anything older than the active release, which is safe but stricter than the
deployment requires.

`manage.py dlux_image_gate --baked-dlux-version <label>` answers it properly, and
returns JSON:

- `adopt`: the image is at or ahead of the active release; reconcile resets to the
  baked release as it always does. Also returned when the label is missing or
  unparseable, so an unreadable label can never invent a verdict.
- `keep`: the image is older, but at or above the active release's
  `requires.baked_image` floor. The active release stays on the volume and keeps
  running on the new image.
- `abort`: the image predates a DjangoLux release that required an image rebuild,
  so the active release cannot run on it. Update the project image past that floor
  first. The floor is read from the active release's own manifest on the
  runtime volume.

Composer 1.3.13 or later asks this before recreating onto a new image: it
proceeds on `keep`, blocks on `abort` (quoting the reason), and blocks on its label
gate alone when the command is unavailable, the service is down, or the output is
unreadable. `COMPOSER_RUNTIME_GATE_SERVICE` selects the service it asks (default
`web`); `--force` still overrides without asking. An older Composer refuses any
image whose baked DjangoLux is older than the active release, and `--force` is
the only way through.

The floor is the rule that already governs inline installs: Composer unpacks a
release's wheel onto the volume without its dependencies, so only DjangoLux
itself is on the volume and everything it imports comes from the image, the project's
settings included. `requires.baked_image` records the oldest image that can carry the
release: the last one that needed a rebuild, or a later one when the release refuses
settings that older images may hold.

## Deployment operations

**Updates and maintenance** has four rows: DjangoLux, the application image, the
Composer agent, and Backup & Restore, which links to that page with the date of
the last backup. Everything a row *reports* (a version, a digest, that date, what
an update would move to) sits at the row's end; the lead group holds the controls
and the name. The DjangoLux row also offers the installed release's own notes,
which reconcile reads from that release's package (see
[What the card offers after an update](#what-the-card-offers-after-an-update)); a
release without notes offers no icon. Each row's icons carry that component's own
last check in their bubble; there is no shared "last check" line.

While the update state is degraded (`degraded` and `degraded_reason` in
`/sys/api/dlux-update/state/`), the DjangoLux row's status icon is a warning instead
of a tick, and a line under the rows reads "DjangoLux is degraded." followed by
reconcile's reason, such as an image below the release floor. The line goes away
when reconcile clears the mark.

The Composer agent row has one icon that checks, a second that appears only when
the channel publishes a newer Composer, and a tick when it does not. Updating the
agent confirms with the current password through the shared password prompt. Here and in
the tables below, the password is asked for
[once in ten minutes](security-dsrp-1.md#when-the-current-password-is-asked-for).

The release channel and the check interval are not among the rows. They are set
once and then left alone, and a slider beside the rows is easy to nudge by
accident, so they start hidden. One chevron at the end of the card's last line
reveals them, and System info's details table with them, since the two cards
stretch to a common height.

Everything else that otherwise needs a shell on the host lives in the
**Operations** panel, opened from the admin panel's actions rail. It is offered to
superusers whether or not inline updates are enabled, and its actions work once
the resident Composer agent reports its version. Day-to-day use is described in
[Operations](operations.md#deployment-operations). It holds:

* **Deployment check**: Composer's doctor for the *outside* of the stack (a
  resident pair started with a command this Composer rejects, a missing
  `org.dlux.restart` label, an obsolete service, a legacy maintenance page). Its
  findings and every entry of the preview `check --fix` would apply are shown
  inline: each entry's name and message, and its exact diff when it changes a
  file, including the maintenance-page move to stack schema 3. The entries
  without a diff say what else the apply does, such as `recreate-services` and
  `remove-services`, which name the services it recreates or removes. **Apply
  repairs** is offered when the preview has a diff, confirms with the password
  and may only apply that preview. Composer refuses if any previewed file, the
  `.proxy/` files included, changed in between.
* **Services**: every Compose service with its state and health. Services the
  stack allow-lists (`COMPOSER_AGENT_RESTART_SERVICES`, never one labelled
  `org.dlux.restart: "protected"`) offer **Restart** and **Recreate**; recreating
  runs the service's `pre_start` hooks, which on `worker` applies migrations.
  Approved auxiliary services also offer **Start** and **Stop**, following the
  `can_start` and `can_stop` flags Composer reports beside `can_restart`. All of
  them are password-confirmed; every service offers **Logs**.
* **Logs**: the last lines of the chosen service, or of every service merged in
  time order, redacted by Composer and shown as plain text.

DjangoLux gains no Docker authority from any of it. The card and the panel can
request exactly the operations named in `dlux.updater.ops.OPERATIONS`, and nothing
else exists:

| Operation | Changes the deployment | Needs |
| --- | --- | --- |
| `check` | no | Composer 1.5.2 or later |
| `agent-check` | no | Composer 1.5.2 or later |
| `check-fix-apply` | **yes** | Composer 1.5.2 or later, a check that found repairs, and the current password |
| `agent-update` | **yes** | Composer 1.5.2 or later, a check that found an update, and the current password |
| `services` | no | Composer 1.7.0 or later |
| `service-restart` | **yes** | Composer 1.7.0 or later, an allow-listed `service`, and the current password |
| `service-recreate` | **yes** | Composer 1.7.0 or later, an allow-listed `service`, and the current password |
| `service-start` | **yes** | Composer 1.8.0 or later, an approved auxiliary `service`, and the current password |
| `service-stop` | **yes** | Composer 1.8.0 or later, an approved auxiliary `service`, and the current password |
| `logs-tail` | no | Composer 1.7.0 or later, `lines` (1 to 1000, default 200), and optionally a `service`; without one, every service merged in time order |

The only arguments a request can carry are a service name (letters, digits, `_`
and `-`, at most 64 characters) and a line count. DjangoLux validates them and
stores them on the run (`DluxOpsRun.params`); Composer checks the service against
the stack again, and the executor once more. The panel's operations (every row
from `services` down) only disable their buttons with the reason on an older
Composer; they do not mark the deployment as behind.

Each operation declares the Composer it needs, and DjangoLux knows the resident
version from the agent's status file, so an operation the deployment cannot
perform is disabled with its reason rather than offered and failed on a timeout.
An unknown version gates nothing, since the run's own timeout still names the
floor. In code (and in `min_composer` in the state API) each floor names the
release's first prerelease rather than the release: PEP 440 orders a prerelease
below its release, so a floor of the release itself would refuse the beta that
introduced the operation.

Updating DjangoLux before Composer is allowed, so the card also says, under the
Composer agent row, when the resident is older than it should be: older than an
operation needs, or older than the running release's own
`requires.services.composer` floor. The notice names both versions and who can fix
it. When the card's operations are blocked it gives the host commands
(`./start.sh self update`, then `./start.sh agent update`). That form is
deliberate: it is shown to stacks whose Composer is too old, and their wrappers
and Composer do not know `update self`. Composer keeps `self update` as a
deprecated alias (see
[deprecation countdown](deprecation-countdown.md#composer-self-update)). With
Composer 1.9.1 or later (wrapper 5 or later), a plain `./start.sh update`
refreshes the deployer before the stack and the resident pair. When only the
release's floor is missed, the card can still check and update the agent itself,
and the notice says so instead of sending the administrator to a shell.

Each row keeps its own last answer: checking the Composer does not blank what the
deployment check found, and vice versa.

### How an operation reaches Composer

The handoff is the update handoff's shape. A superuser POSTs
`/sys/api/dlux-ops/run/` (audited); the run is recorded in the database because
`web` mounts the runtime volume read-only; the worker writes
`state/ops-request.json` carrying the run's token; the agent performs the
operation and publishes `state/ops-result.json` and `ops-request.json.ack` under
that same token; the next worker tick finishes the run from the result. A result
whose token does not match the run is ignored: the previous operation's document
is still on the volume, and showing it would be a lie the card could not detect.

The request names an operation and, where the operation takes them, the service
and line count above; `check-fix-apply` adds the digest of the check it applies.
It carries no command, no path and no flags, so there is nothing for a compromised
database or a tampered file to smuggle into what Composer runs. One operation runs
at a time, and `check` is read-only: it never applies `--fix`.

A check that finds problems is a successful check: its exit code reports the
deployment's health. Only a refusal or a crash, which carries an error, fails the
run.

A Composer older than the operation's floor never acknowledges. After 120 seconds
the run fails with the version it needs, rather than sitting on "running" for
ever; `agent-update` and `service-recreate` get 15 minutes.

Findings are rendered as text (level, name, message and Composer's own fix hint),
and Composer redacts and bounds them before publishing (200 findings, 2000
characters each), because they are read in a browser.

### The Composer agent row

`agent-check` reads the version published on the project's Composer channel tag
and reports it beside the resident version. The row then shows one of three
things, and never guesses between them:

* a tick: checked, and the pair runs what the channel publishes;
* the update icon, with the published version beside it; or
* nothing checked yet (the plain arrow), or a check that ran but could not read
  the registry (a warning icon, with Composer's reason in a notice under the
  row). **Unknown is not "up to date"**, and it is not an update either.

**Update the Composer agent** replaces `composer-agent` and `composer-executor`
with the channel's current image. It cannot report itself, because the update
recreates both, so the executor starts a detached helper that performs it and then
writes the run's answer to the runtime volume. It is offered only after a check
found an update: nobody is asked for a password to discover that there is nothing
to install. Composer refuses it outright if the pair already runs the channel's
version. Once the pair has been replaced, the row goes back to asking rather than
claiming, because what it runs now is something only a fresh check can say.

The update runs in the resident executor, so an executor with an older Composer can
finish it without replacing anything. When the agent's first report after the update
(it reports every minute) still names the version the check saw, the row keeps the
offer, and a notice under it names that version and the command that moves the pair:
`./start.sh agent update` on the server. The card waits for that report by itself.

The deployment check's icon is tri-state the same way: an arrow until checked,
then a tick, warning or cross by the worst finding. In the results modal, findings
with a repair offer **Apply repairs** in the footer (preview, then password);
findings without one say that no automatic repair is available.

### The application image row

Composer compares the running image's registry digest with the channel's. An
image built locally (a development overlay) has no registry digest, so the row
shows a neutral "Local build" icon instead of offering the registry image. When an
update is available its target is the project release manifest's version, else
the build's short digest; the DjangoLux version the image bakes is shown
separately as `baked dlux`, never as the application's version.

### Previewing and applying repairs

`composer check --fix` repairs what the check finds: an obsolete service, a
missing restart label, a resident pair started with a command this Composer
rejects. A repair rewrites the deployment's own Compose file, so it takes two
steps, but only one button each:

1. The check returns the findings *and* what `check --fix` would change: a unified
   diff per file, writing nothing, plus a SHA-256 digest of the files Composer
   read. The repair icon appears only if that found something.
2. **Apply repairs** asks for the administrator's current password, and the
   request carries that digest, taken from the check's own result and never from
   the browser. Composer refuses the apply when the files no longer hash to it, so
   the change that lands is the change that was shown. Applying without a check is
   refused before Composer hears of it.

A completed apply consumes the preview: what it showed is now on disk, so a second
apply needs a new check. A failed apply leaves the preview usable.

Composer's own guards still apply on top: the candidate is validated with
`docker compose config`, the originals are archived under `.xclude/`, and the write
is atomic. A transform that refuses is reported as a note on that repair rather
than failing the operation.

## Recovery and rollback

While the stored secrets are locked with `DLUX_KEY`, a rollback to a release before
1.19 is refused, on the card and by Composer, because that release could not open them.
Run `./start.sh run -m web dlux_key revert` first
([The deployment key](deployment-configuration.md#the-deployment-key)).

Rollback selects the prior code and static release; it does not reverse
migrations or restore database data. A setting that the earlier release does not know may return to
its default when somebody saves its step there. Reconcile falls back to the baked package
when an active runtime release is missing, corrupt, or not newer than the image's.

Reconcile never downloads or installs a release: Composer stages every one, and
`worker` has no internet. When `state/active.json` is missing or unreadable,
reconcile rebuilds it from the runtime volume and the release recorded on the
`DluxUpdateState` row. A pointer that is missing while `state/generation` has
moved past the generation on that row is not lost: Composer removes it on purpose
when it returns the deployment to the baked package, and reconcile accepts the
image. Otherwise:

- The recorded release is the baked one: the pointer names the image again.
- The recorded release is staged: `releases/<version>/` resolves inside
  `releases/`, is newer than the baked image, and its `dlux/release-manifest.json`
  names `<version>`, the check Composer runs before it activates a release. The
  pointer names that release again.
- Anything else: the runtime reverts to the baked package. The worker logs a
  warning naming the release that could not be served and why, and records the
  same reason on the update state (`latest_reason`). Nothing on the volume is
  removed.

A pointer that is not a JSON object (`null`, a list, a string), larger than
64 KiB, a symbolic link or a FIFO is treated exactly like a missing one: the
supervisor serves the baked package (this needs a project image built on
DjangoLux 1.17.0 or later; an older supervisor crash-loops on a non-object
pointer) and reconcile rebuilds it. On an older image, `./start.sh dlux rollback`
sets the pointer aside (kept as `state/active.json.unusable-<time>`), advances the
generation and restarts on the image's release. Reconcile reads a missing pointer
under a new generation as a return to the image: it records the baked release as
active and writes no pointer back, so `state/active.json` stays absent until the
next update.

Every state document web and worker read from the runtime volume (the pointer,
the generation, Composer's acknowledgements, status and availability, the agent
bridge's requests, the link notices, the relay's results) is read the same way:
never through a symbolic link, never blocking on a FIFO and never past its size
cap. A planted entry in `state/agent/requests/` is answered as rejected and moved
to `processed/` without being opened.

The worker's state tick checks the pointer every few seconds, so a pointer lost,
unreadable or naming a release that is not staged while the stack runs is rebuilt
without a restart. Restoring a staged release or
reverting advances `state/generation`, so `web` and `worker`, which booted on the
baked package without a readable pointer, restart onto the selected release.

Without a readable pointer the supervisor serves the baked package, so the
reconcile that runs is the image's own. This rebuild therefore needs a project
image built on DjangoLux 1.16.3 or later. On an older image the baked reconcile
marks the update state degraded ("The active release cannot be reconstructed from
verified metadata.") and the stack keeps serving the baked package until the image
is rebuilt or a release is installed again. Once a release is active again and
verifies on the volume, reconcile clears that reason. Any other degrade on a volume
release stays until an operator resolves it.

Once the runtime has converged on a healthy release (a successful restoration, or
the baked image) and no run or image update owns the maintenance flag, reconcile
lowers a flag left raised, so a recovered site does not stay behind the
maintenance page.

Keep the runtime volume: it holds the active pointer, release installations,
maintenance state, and the Composer/DjangoLux handoff records.

Use [Deployment Doctor](doctor.md) for diagnostics and
[Composer Agent Integration](composer-agent.md) for the service and network
boundary.

## Reference

### Routes

| Route | Method | Access and purpose |
| --- | --- | --- |
| `/sys/api/dlux-update/state/` | `GET` | Superuser or global staff. Read-only updater state, the latest run and the active image update; release notes as described below the table. |
| `/sys/api/dlux-update/runs/<token>/` | `GET` | Superuser. One run's durable status and bounded progress log, and `worker_stopped`. |
| `/sys/api/dlux-update/check/` | `POST` | Superuser, CSRF-protected, audited. Queues a check run; Composer re-checks PyPI. A repeat within 10 seconds returns the last result; 409 when inline updates are disabled. |
| `/sys/api/dlux-update/skip/` | `POST` | Superuser, CSRF-protected, audited. `version`, plus `unskip` to reverse it: the check never offers a skipped version. Records when it was skipped and the notes it was offered with (`skipped_releases` in the state). Works even when inline apply is disabled. |
| `/sys/api/dlux-update/channel/` | `POST` | Superuser, CSRF-protected, audited. `channel` (`stable` or `beta`), or the Options checkbox field `beta`. Installs nothing. |
| `/sys/api/dlux-update/interval/` | `POST` | Superuser, CSRF-protected, audited. `minutes`: 5, 15, 30, 60, 180, 360, 720 or 1440; published to Composer by the worker. |
| `/sys/api/dlux-update/apply/` | `POST` | Superuser and `current_password`, CSRF-protected, audited. `backup_mode`: `data` (default), `full` or `skip`. |
| `/sys/api/dlux-update/rollback/` | `POST` | Superuser and `current_password`, CSRF-protected, audited. |
| `/sys/api/dlux-update/image/` | `POST` | Superuser and `current_password`, CSRF-protected, audited. Queues an image update; `backup_mode` as for apply. |
| `/sys/api/dlux-update/runtime-health/` | signed `GET` | Active-version probe. Answers only a request whose `X-Dlux-Updater-Probe` header carries the HMAC of `SECRET_KEY`; any other request gets 404. |
| `/sys/api/dlux-ops/state/` | `GET` | Superuser. The deployment rows' state: available operations, the newest run, the last deployment check, the Composer agent's version against its channel, and `composer_behind`. |
| `/sys/api/dlux-ops/run/` | `POST` | Superuser, CSRF-protected, audited. One named operation (`operation`; `service` and `lines` where it takes them). The write operations also need `current_password`, and `check-fix-apply` may only apply what the last check showed. |
| `/sys/operations/` | `GET` | Superuser. The Operations panel, rendered into the admin-rail dynamic modal; independent of the inline-update switch. Every action goes through `/sys/api/dlux-ops/run/`. |

In the updater state, `state.latest_manifest` holds the offered release's notes
(`version`, `summary`, `highlights`, `release_url`) when Composer's availability
report carries them, else `{}`; `state.active_manifest` and
`state.previous_manifest` hold the installed release's and the rollback target's
notes in the same shape. In the operations state, `composer_behind` (`version`,
`required`, `ops_blocked`) is present when the resident Composer is older than an
operation or this release's `requires.services.composer` floor.

### Settings

[Deployment Configuration](deployment-configuration.md#application-version-and-inline-updater)
is the canonical list of `DLUX_*` settings. The ones this page relies on:

| Name | Default | Purpose |
| --- | --- | --- |
| `DLUX_INLINE_UPDATES_ENABLED` | `False` | Enables update checks and operator-approved apply and rollback. Generated `compose.yml` sets `True`; `compose.dev.yml` sets it back to `False` on `web` and `worker`, because development runs a bind-mounted checkout rather than an installed release. |
| `DLUX_UPDATE_POLICY` | `all` | Which update paths the deployment allows: `all`, `none`, or a comma list of `inline`, `image` and `composer` (see [Which updates a deployment allows](#which-updates-a-deployment-allows)). |
| `DLUX_UPDATE_CHECK_INTERVAL` | `86400` (minimum `300`) | Seconds between the check runs DjangoLux queues itself. |
| `DLUX_UPDATE_RUNTIME_ROOT` | `/opt/dlux-runtime` | Where `dlux_runtime` is mounted. |
| `DLUX_BOOT_GATE` | `on` | Entrypoint migration gate: `off`, `apply` or `on` (see [Boot and ownership](#boot-and-ownership)). |
| `DLUX_MIGRATOR_FLAGS` | empty | Flags Composer passes to the `migrator` init step. |
| `COMPOSER_AGENT_RESTART_SERVICES` | `web,worker,smtp-relay,caddy,ocr` in the scaffold | Services the Operations panel may restart and recreate. |
| `COMPOSER_RUNTIME_GATE_SERVICE` | `web` | The service Composer asks for `dlux_image_gate`. |
| `DLUX_UPDATE_WEB_URL` | `http://web:8000` on a generated stack | Where the worker asks `web` its running version before completing a run (see [What finishes a handed-off run](#what-finishes-a-handed-off-run)). |

The update index is fixed to official PyPI and is not configurable.
