# Stack Schema Stamps

Every non-Python file `dlux startproject` generates for the deployment stack
records the **stack contract schema** it was written for. It is one number: the
`schema_version` of `dlux/contracts/stack.json`, which defines the services,
networks, mounts, invariants and `.env` keys of the generated stack.

The stamp is the contract schema, not the DjangoLux version. These files change
only when the contract does, so a version stamp would only say when a file was
generated. The schema number says whether it still matches the contract the
running DjangoLux expects. Generated Python files already name the DjangoLux
version that wrote them (`Generated with django-lux X.Y.Z.`).

## Where the stamp lives

| File | Stamp |
| --- | --- |
| `compose.yml` | `DLUX_STACK_SCHEMA: "N"` in the shared `x-environment` block, so it also reaches `web`, `worker` and `smtp-relay`. Since 1.15.4 the scaffold's `db` takes only `POSTGRES_DB`, `POSTGRES_USER` and `POSTGRES_PASSWORD`, so a restamp or a new `WEB_IMAGE` tag no longer recreates the database. An older stack can make the same change to its `db` service; Postgres restarts once when it does. |
| `Dockerfile` | `LABEL org.dlux.stack-schema="N"` (readable with `docker image inspect`) |
| `compose.dev.yml`, `entrypoint.sh`, `gunicorn.py`, `.secrets/.env`, `.proxy/Caddyfile`, `.proxy/default.conf.template` | `# dlux stack schema N` header comment |

Not stamped: `start.sh` / `start.ps1`, which Composer owns and versions with its
own `# composer-wrapper: N` marker, and `.gitignore`, `.dockerignore` and
`.gitattributes`, which nothing depends on.

`dlux.contracts.stack.read_stamp(text)` parses all three spellings and returns
the number or `None`; `stack_schema()` returns the running contract's number.
Both are dependency-free so Composer can read host-side files with the same rule.
`STACK_SCHEMA_ENV` and `STACK_SCHEMA_LABEL` name the environment key and label.

## What reports it

`dlux_doctor` check `stack.schema` (group `services`) reads `DLUX_STACK_SCHEMA`
from the app container's environment, which comes from `compose.yml`:

| Situation | Status |
| --- | --- |
| No `DLUX_STACK_SCHEMA` (stack generated before stamping) | `skipped`, informational |
| Matches the running contract | `ok` |
| Older than the running contract | `warning`: recreate web and worker if compose.yml is already current, otherwise apply the changes listed here |
| Newer than the running contract | `warning`: update DjangoLux |
| Not a number | `warning`, pointing here |

The value is the container's environment, fixed when the container was created.
After `composer check --fix` restamps compose.yml (the schema 3 maintenance-page
move, for one), `web` keeps reporting the old number until it is recreated —
from the Operations panel's **Recreate**, or `./start.sh` — which is why the
warning names that first. The restamp of every stamp in a file requires
Composer 1.11.0 or later. An older Composer restamps only the first stamp, so a
compose.yml that carries a `# dlux stack schema N` comment as well as
`DLUX_STACK_SCHEMA` keeps the old value; the warning says to set it by hand.

It never reports `error`. A mismatch means the stack files need the changes
below, not that the site is down. The doctor cannot read the other stamped files
because `.dockerignore` keeps them out of the image.

Composer 1.6.1b1+ reads them on the host: the `stack-schema` finding of
`composer check` compares every stamped file with compose.yml's stamp. No stamps
is `ok` (predates stamping); stamps that disagree, or stamped files beside an
unstamped compose.yml, are `warn`, naming the files per schema. It never fails.
Composer checks the files against each other, and this doctor check compares
compose.yml with the running contract; `composer check --deep` shows both.

## Bumping the schema

Bump `schema_version` in `dlux/contracts/stack.json` when a change renames a
contract field or changes what an invariant means, or when existing generated
files need editing to match the contract. Adding a service or key that old files
can simply lack does not need a bump. The scaffold test
`test_every_stack_file_is_stamped_with_the_contract_schema` keeps every template
on the current number, and each bump adds a row below.

## Changes by schema

| Schema | Since | Change to existing stacks |
| --- | --- | --- |
| 6 | 1.19.0 | The proxy sends the stored files the app has approved: the route to the app sets `X-Dlux-Send-From` and turns an `X-Accel-Redirect` answer into the file (`handle_response` in `.proxy/Caddyfile`, `location /_dlux_send/` in `.proxy/default.conf.template`). Composer 1.13.0+ `check --fix` does this for a generated proxy once DjangoLux is 1.19.0+; otherwise copy the route from a fresh scaffold, restamp, and run `./start.sh restart caddy` (or `nginx`). A schema 5 stack keeps working: the app sends the files. See [Downloads](deployment-configuration.md#downloads-sent-by-the-proxy). The same scaffold runs the app image as uid 10001 ([File permissions](deployment-configuration.md#file-permissions)) and carries the HTTPS switch, `CADDY_BIND` and `.proxy/sites/`; an older stack changes its own `Dockerfile` when it is ready, and gets the rest only when it asks ([HTTPS ended by Caddy](deployment-configuration.md#https-ended-by-caddy)), and needs none of it for schema 6. |
| 5 | 1.16.0 | DjangoLux's tasks run in a `worker` service (`python -m dlux.updater.supervisor -- python manage.py dlux_worker`, healthcheck `python manage.py dlux_worker --check`, `stop_grace_period: 30s`). It takes over the `pre_start` init containers, `DLUX_BOOT_GATE: apply`, the read-write `dlux_runtime` mount and the `worker` entry in `COMPOSER_AGENT_RESTART_SERVICES`. `celery` becomes an optional, project-only service: no `pre_start`, gated like `web`, kept read-write on the runtime volume for relay requests from project tasks; new stacks have none. DjangoLux 1.16 needs this schema (its manifest's `requires.stack_schema`), so it is not installed inline onto an older stack. With Composer 1.10.0+, put the project image on DjangoLux 1.16 (pull it, or bump the pin and rebuild), run `./start.sh check --fix`, which adds `worker` only once the image has `dlux_worker`, then recreate the stack; a development stack runs `./start.sh -d check --fix` (it reads the pinned version), then `./start.sh -d -b`. |
| 4 | 1.15.3 | Stored files become private: the proxy serves only the public `/media/` folders directly and asks `/sys/files/media-access/` before serving any other file (`forward_auth` in `.proxy/Caddyfile`, `auth_request` in `.proxy/default.conf.template`). Composer 1.9.2+ `check --fix` does this for an unmodified generated proxy once DjangoLux is 1.15.3+; otherwise copy the `/media/` blocks from a fresh scaffold, restamp, and run `./start.sh restart caddy` (or `nginx`); `./start.sh` alone doesn't reload a changed proxy file. See [Stored files](deployment-configuration.md#stored-files-media). |
| 3 | 1.13.0 | The maintenance page leaves the project: `.proxy/maintenance.html` and its proxy bind mount go, the proxy serves the page Composer publishes on `dlux_runtime` (`proxy/maintenance/`, assets under `/_dlux/maintenance/`). `composer check --fix` (Composer 1.7.0+) migrates the proxy config and compose, keeps a customised page as `.proxy/maintenance/`, and restamps a schema-2 stack to 3. |
| 2 | 1.7.0 | Each DjangoLux-owned service's command module is part of the contract; the retired `tools.smtp_relay` and `tools.dlux_runtime_supervisor` entrypoints must be replaced (`composer check --fix` does this). |
| 1 | — | Initial contract: services, networks, single ingress, Docker socket rule, `dlux_runtime` read/write split. |

Stacks generated before stamping carry no number. Their `compose.yml` is still
compared with the contract by `composer check`. To stamp one by hand, add
`DLUX_STACK_SCHEMA: "3"` to its `x-environment` block once it passes that check.
