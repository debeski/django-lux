# Dlux Backup Viewer (`.dlb`)

A standalone, **zero-dependency** desktop viewer for the encrypted system
backups (`.dlb`) produced by [django-lux](../../). It decrypts a backup
locally, prompts for the password on entry, and lets you browse the contents —
models, rows, the migration state, the manifest, and every stored file — in your
browser.

Nothing is uploaded anywhere: the binary serves a small UI on `127.0.0.1` only,
and all decryption happens on your machine.

## Why Go

The viewer must read the exact `.dlb` container that `dlux/backup.py`
writes: a cleartext `DLB1` header followed by Fernet-encrypted ZIP chunks
(PBKDF2-SHA256 key derivation). Go's standard library covers AES, HMAC,
SHA-256, and ZIP; Fernet and PBKDF2 are implemented from those primitives in
[`dlb.go`](dlb.go). The result is a **single static binary with no third-party
modules** and trivial cross-compilation — the lightest way to ship a
cross-platform viewer that needs no runtime installed on the target machine.

## Large-model browsing

The first 1,000 records stream directly from the archive. On the first deeper
page request, the viewer lazily builds a private temporary record index for that
model; later pages seek directly to their records instead of decompressing and
parsing every earlier row again. Building the index still takes one complete
model scan.

- The cache holds the two most recently used models, each limited to 128 MiB of
  serialized records and one million rows.
- Over-budget models, or unavailable temporary storage, fall back to streaming.
  Indexed and streamed pages return the same response fields.
- Temporary indexes are removed on eviction, backup replacement, or normal viewer
  shutdown, alongside the decrypted payload. Forced termination can leave
  temporary files, as with decrypted ZIPs.
- The index is a viewer-side cache: backups stay read-only and need no special
  format.

Record/relation preparation remains visibly busy. Changing views while an older
request is still running keeps the newer selection on screen.

## Build

Requires Go 1.21+.

```sh
cd tools/dlb-viewer
go build -o dlb-viewer .
```

Cross-compile for other platforms (no CGo, so this just works):

```sh
GOOS=windows GOARCH=amd64 go build -o dlb-viewer.exe .
GOOS=darwin  GOARCH=arm64 go build -o dlb-viewer-macos .
GOOS=linux   GOARCH=amd64 go build -o dlb-viewer-linux .
```

## Run

```sh
./dlb-viewer                       # opens the UI; pick a file in the browser
./dlb-viewer path/to/system-backup.dlb
```

It starts a local server, prints the URL, and opens your default browser. Press
`Ctrl-C` to quit — temporary decrypted files are removed on exit.

## The password

Every `.dlb` header records, in cleartext, how it was encrypted. The viewer
reads that and labels the prompt accordingly:

| Backup `key_source`    | What to enter                                              |
| ---------------------- | ---------------------------------------------------------- |
| `passphrase`           | The one-off **passphrase** chosen when the backup was made |
| `django-secret-key`    | The originating project's Django **`SECRET_KEY`**          |
| `dlux-key`             | The originating project's **`DLUX_KEY`**                   |
| `none`                 | Nothing — an unencrypted backup opens straight away        |

A *portable* backup (made with "Include system data" off) carries project data
only; the unlock screen labels it, and its overview simply lists fewer models.

(A legacy `sha256-salt-seed` KDF is also accepted; it is `SECRET_KEY`-only.)

A wrong password fails immediately on the first chunk's Fernet HMAC check, with
a clear "incorrect password or corrupted backup" message.

## What you can browse

- **Overview** — counts, generation time, Dlux version, encryption params,
  superuser policy, and the **backup scope**: *Full (database + media)* or
  *Data only — media excluded* (the Quick scope), read from the `media_included`
  flag in the header/manifest. Pre-1.2.10 backups predate the flag and show
  *Unknown*. The same scope is shown on the unlock screen before you decrypt.
- **Models** — grouped by app in the sidebar: the project's own apps first,
  framework apps (`dlux`, `auth`, …) after, each with its total row count and
  collapsible (the choice is remembered). Empty models are dimmed. Each
  model's serialized rows are paginated and rendered as a table.
  (Superuser password hashes are omitted in the backup itself, by design.)
  Relation columns (foreign keys, one-to-one, many-to-many) are marked with a
  `↗`. A **"Resolve relations"** toggle in the top bar swaps them between the
  raw stored reference (a PK or natural key) and a readable name resolved from
  the related model's rows. This relies on a `schema` block the backup records
  in `manifest.json`; for a backup without it the toggle is hidden and
  references are shown as stored.
  **File-field cells** (e.g. a profile picture or an uploaded document) link
  straight to the stored file by its readable name instead of the raw random
  storage path — the name opens the file inline in a new tab, and a `↓` next to
  it downloads. In a data-only (Quick) backup the blob isn't in the container,
  so those cells stay as plain text.
- **Stored files** — the full table of captured file fields; **open** renders a
  viewable file (PDF, image, plain text) inline in a new tab, **download** saves
  it. When a backup has no stored files the view explains why — a data-only
  (Quick) backup says media was intentionally excluded, versus a full backup
  that simply had none.
- **Migration state** — the applied migrations recorded at backup time.
- **Raw manifest** — the full `manifest.json`.

### Opening files inline

"Open" serves the file with a real `Content-Type` derived from its extension, so
the browser renders it: **PDF** via the built-in PDF viewer, **images**
(`png`/`jpg`/`gif`/`webp`/`bmp`) directly, and plain-text/`csv`/`json` as text.
Unknown types — and active content like HTML/SVG/XML — are forced to download
instead of rendering, so a malicious `.dlb` can't run script in the viewer's own
origin. Responses always carry `X-Content-Type-Options: nosniff`.

## Incremental backups

An incremental `.dlb` holds only what changed since the previous backup of its
chain (changed rows, deleted keys, new files). The viewer shows it as the
complete state at that point whenever it can find the backups before it:

- **Chain ZIP** — open the ZIP from *Download chain* on the Backup & Restore
  page (drop it in, or open it by path). The newest backup inside is shown.
- **Same folder** — open an increment *by path* with the other backups of its
  chain beside it; they are matched by chain id and fingerprint, so unrelated
  `.dlb` files in the folder are ignored.

The members are decrypted with the one password you enter, merged (base, then
each increment's changes and deletions) into a temporary archive, and the
unlock screen and overview say which increment you are looking at and how many
backups were merged. Opening an increment any other way — uploaded alone, or
with a member missing — shows **changes only**: a banner says so and why, and
each model lists the primary keys deleted since the previous backup.

A member's chain identity is read from its cleartext header to find the others,
then checked against the copy inside its encrypted manifest; a backup whose
header was altered (for example to splice it onto another chain) is refused.

## Container format (reference)

```
"DLB1"                 4-byte magic
u32 (big-endian)       metadata-JSON length
metadata JSON          cleartext: kind, created_at, version, counts, encryption{}
repeated frames:
  u64 (big-endian)     Fernet-token length
  Fernet token         one <=32 MB plaintext chunk of the inner ZIP
```

With `encryption.scheme` `"none"` there are no frames: the inner ZIP follows the
metadata as-is. Archives are written as a stream, so members use ZIP data
descriptors, and already-compressed media is stored rather than deflated.

A chain member's header also carries `chain` (`id`, `sequence`, `parent`,
`root`, `parent_root`); an increment's ZIP adds `deleted/<app>/<model>.json`
(primary keys removed since its parent) and every member has `index.json`
(row digests used to compute the next increment).

The decrypted payload is a ZIP with `manifest.json`, `data/<app>/<model>.json`
(Django fixtures), and `files/<app>/<model>/<pk>/<field>/<name>`.

## Security notes

- Binds to `127.0.0.1` only. The page and every API call require the random
  per-run token in the URL the viewer prints and opens, and a local `Host`
  header (basic DNS-rebinding protection); without the token the viewer answers
  `403`, so another local user or process cannot read the decrypted backup.
- Read-only: the viewer never writes back to the backup or to any system.
- Treat the decrypted contents as sensitive — they include user records and
  settings. Run it on a trusted machine.

## Performance checks

The viewer's Go benchmarks use synthetic model records; no deployment backup or
credentials are needed. From this directory:

```sh
go test -run '^$' -bench . -benchmem
# Optional CPU/allocation profiles for one operation:
go test -run '^$' -bench BenchmarkPasswordDerivation -cpuprofile password.cpu -memprofile password.heap
go tool pprof -top password.cpu
go tool pprof -top -alloc_space password.heap
```

These component benchmarks cover password derivation, compressed model paging,
relation labels, and chain merging; they are not an end-to-end file-opening
guarantee.

- `BenchmarkLargeModel` compares the first and last 50-record pages,
  relation-label building, and ZIP inflation at 10,000 and 100,000 rows, plus
  index construction and cached deep-page access.
- `BenchmarkChainMerge` merges a 100,000-record base with 5,000 updated records
  and keeps its synthetic ZIP inputs in `.xclude/benchmark-chain/`.
- `BenchmarkChainMergeFiles` merges a base holding 40,000 stored files with a
  small increment.
- `BenchmarkPasswordDerivation` uses the format's 390,000-iteration default.

The viewer's PBKDF2-SHA256 derives the same backup keys as `dlux/backup.py` and
honours the iteration count recorded in the backup header, reusing its HMAC state
and digest buffer across iterations.
