# import-service

**Responsibility:** migration from legacy systems (P105, ADR 0283). A **run** reads one source, maps it
into neutral items and loads them below a target folder:
- a file share mounted into the container;
- a ZIP upload;
- the files of a local directory sent by `dms import`.

Folders, documents and their versions go through the ordinary services, with virus scan and quotas.
Each record keeps where it came from as **provenance**, beside its own `created_at`/`created_by`. An
item ledger makes a run resumable, and a reconciliation report compares source and target checksums.

Not migration-service: that one moves trees between two paired OG Doc installations (ADR 0034).

**Concept reference:** 7.2 (migration), 8 (migration console)
**Own Postgres schema:** `import` (a reserved word, always quoted: `"import"`); tables `import_run`
and `import_item`.
**ADR:** [0283 — Migration from third-party systems](../adr/0283-third-party-migration-import-service-scoping.md)
**Version:** 1.0.0 (new in P105-S2)

## Runs

| State | Meaning |
|---|---|
| `created` | Set up; an upload run can still be filled (`zip`, `files`). |
| `queued` | Waiting for the run loop. |
| `running` | A worker is on it; `heartbeat_at` shows it is alive. |
| `validated` | A validate run finished. Start it with `mode=production` to load. |
| `completed` / `completed_with_errors` | A production run finished; see the items. |
| `failed` | The run itself broke: the source is unreadable, not allowed or empty. |

**Modes:**
- **`validate`** writes nothing. Each item becomes `valid` or `invalid`. An item is invalid for:
  - problems found while reading (missing, empty or too large file; bad date; unsafe path);
  - an unknown object type, or an attribute the type doesn't have;
  - attributes object-type-service refuses (`POST /object-types/{id}/validate`).
- **`production`** validates the same way, then loads what is valid:
  1. folders, parents first; an existing subfolder of the same name is reused;
  2. documents, each with its versions oldest first;
  3. the checksums of the versions in OG Doc compared with the source's.

  Every step is committed to the ledger before the next.

**Resume:** starting a `failed` or `completed_with_errors` run again continues where it stopped:
- loaded items are skipped;
- a document with some versions loaded gets the rest;
- failed and skipped items are tried again.

A run whose worker stopped reporting for `run_stale_after_seconds` (300) is taken over by the next
loop, on any replica. Claiming uses `FOR UPDATE SKIP LOCKED`. Maintenance mode puts a running load back
into `queued`.

**Item states:** `pending`, `valid`, `invalid`, `loaded`, `failed`, `skipped`. An item is `skipped`
when its parent folder wasn't created.

## Sources and the item model

Every source becomes the same items (`items.py`):
- a **folder** with its relative path;
- a **document** with:
  - a source id, title, folder, object type and attributes;
  - versions (file, SHA-256, size, original date, author, comment);
  - document-level original dates.

| Source | How |
|---|---|
| `source_kind: "path"` | A directory below `DMS_IMPORT_ALLOWED_ROOTS`, checked after resolving symlinks. Compose mounts `infra/import-sources` (or `IMPORT_SOURCES_DIR`) read-only at `/srv/import`. |
| `source_kind: "upload"` + `POST /runs/{id}/zip` | Unpacked into the run's workspace. Refused: absolute paths, `..`, symlinks; more than `max_zip_entries`; more than `max_unpacked_bytes` (counted while writing). CP437 names are decoded. |
| `source_kind: "upload"` + `PUT /runs/{id}/files?path=` | One file per call (raw body), what `dms import start DIR` sends. |

**Without a manifest**, each file becomes a document with one version:
- its folder is the relative directory, its title the file name;
- the file's modification time goes into `provenance.modified_at`;
- left out: hidden files and directories, symlinks, `Thumbs.db`, `desktop.ini` and `.DS_Store`.

**`manifest.csv`** at the root:
- `;`, `,` or tab, UTF-8 (with or without BOM) or Windows-1252.
- Required column: `file`.
- Rows with the same `document` are the versions of one document, ordered by `version`.
- The document's fields come from its first version's row.

| Column | Meaning |
|---|---|
| `file` | Relative path of the version's file (required) |
| `document` | Source id; default the file path |
| `version` | Order of versions |
| `title` | Default: the file name |
| `folder` | Target folder path below the run's target; default: the file's directory |
| `object_type` | Name (case-insensitive) or id of a document type |
| `attr.<Name>` | An attribute. Booleans from ja/nein/true/false/1/0; dates from `TT.MM.JJJJ` or ISO. |
| `created_at`, `created_by`, `comment` | The version's original values; `TT.MM.JJJJ [HH:MM[:SS]]` or ISO |
| `document_created_at`, `document_created_by`, `modified_at` | Document level. Without them, the first version's values are used. |

**`manifest.json`:** `{"documents": [...]}` or a list. Each entry has:
- `id`, `title`, `folder`, `object_type`, `attributes` (an object);
- `created_at`, `created_by`, `modified_at`;
- `versions: [{file, created_at, created_by, comment}]`, or a single `file`.

Duplicate ids are problems. Files no manifest names are left out and listed as `unlisted_files`, at
most 1,000.

## Provenance (document-service)

The loader sends:
- `provenance` on the document: `system` (the run's `source_system`), `source_id`, `path`, `run_id`,
  `created_at`, `created_by`, `modified_at`;
- `version_provenance` / `provenance` per version: `created_at`, `created_by`, `comment`.

document-service stores them in its own `provenance` columns and accepts them only from the
`import-service` principal (see [document-service](document-service.md)). `created_at`/`created_by`
stay the time of the import and the user who started the run.

## Access

| What | Needs |
|---|---|
| Every endpoint | `admin.import_management` (role `domain-admin-import`, permission-service) |
| Setting up and starting a run | additionally the caller's own `folder.write` and `document.write` on the target folder, and the folder must be readable to them |

The loader calls folder-service and document-service as `import-service` with
`X-DMS-On-Behalf-Of: <starter>` (ADR 0240). The records are attributed to the starter. The services'
own permission checks see the service principal, which is why the run checks the starter's write
rights on the target itself. A target inside a teamspace whose root doesn't grant `import-service`
fails at the first item.

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/runs` | Set up a run: `name`, `source_kind` (`path`/`upload`), `source_path`, `source_system` (default `Dateiablage`), `target_folder_id`, `mode` (`validate` default/`production`). `422` for a path outside the allowed roots. `403`/`404` for the target. |
| `GET` | `/runs[?state=]` | Newest first. |
| `GET` | `/runs/{id}` | The run with its counts (fresh while it runs). |
| `POST` | `/runs/{id}/zip` | Multipart `file`. `413` over `max_zip_bytes`, `422` for an unsafe or broken ZIP, `409` after the start. |
| `PUT` | `/runs/{id}/files?path=` | Raw body. `413` over `max_file_bytes`, `422` for an unsafe path, `409` after the start. |
| `POST` | `/runs/{id}/start` | Body optional `{"mode": "production"}`. Queues the run. `409` for a busy run, a validate run already validated, or production → validate. `503` in maintenance mode. |
| `GET` | `/runs/{id}/items?state=&kind=&limit=&offset=` | The ledger. |
| `GET` | `/runs/{id}/report[?format=csv]` | Reconciliation report (below). |
| `DELETE` | `/runs/{id}` | Only a run that wrote nothing; with its uploaded files. `409` once anything was loaded: those records stay, and the run stays as their evidence. |
| `GET` | `/healthz`, `/metrics` | |

**Report:**
- **JSON:**
  - `run`;
  - `summary`: counts per state, versions, bytes, `checksum_mismatches`, `unlisted_files`;
  - `folders`: documents and states per folder;
  - `unlisted_files`;
  - `items`: with `checksums_match` and both SHA-256 lists.
- **CSV:** semicolon, UTF-8 with BOM, one row per item. `checksums_match` is `ja`/`nein`.

## Events

- **Published** (stream `import`, audited through `import.>`): `import.run.created`,
  `import.run.started`, `import.run.finished` (state and counts), `import.run.deleted`.
- **Consumed:** none.
- Each loaded record has its ordinary `document.created`/`document.version.created`. `document.created`
  carries the provenance.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `DMS_IMPORT_ALLOWED_ROOTS` | `[]` | Server paths runs may read (JSON list). Compose: `["/srv/import"]`. |
| `DMS_WORKSPACE_DIR` | `/var/lib/import-service/work` | ZIP and CLI uploads, one directory per run (compose volume `import-workspace`). |
| `DMS_MAX_ZIP_BYTES` / `DMS_MAX_UNPACKED_BYTES` / `DMS_MAX_ZIP_ENTRIES` | 2 GiB / 20 GiB / 100,000 | ZIP limits. |
| `DMS_MAX_FILE_BYTES` | 2 GiB | Largest single file. |
| `DMS_RUN_POLL_INTERVAL_SECONDS` | 2 | How often queued runs are looked for. |
| `DMS_RUN_STALE_AFTER_SECONDS` | 300 | When a running run without heartbeat is taken over. |
| `DMS_FOLDER_/DOCUMENT_/OBJECT_TYPE_/PERMISSION_SERVICE_BASE_URL` | | The services it writes through. |

Host port 8035 (compose); gateway route `/api/import-service/`.

## Sensors (Concept 10.1)

The HTTP sensors only (`http_sensor_declarations`). A run's progress is in its counts and events.

## CLI

`dms import start|load|runs|show|items|report|delete`, see [cli](../tools/cli.md).

## Tests

42 tests:
- `test_sources.py`: directory, CSV/JSON manifests, path checks, ZIP safety;
- `test_runs.py`: against an in-memory upstream. Load with provenance, versions, types and attributes;
  validate then load; resume without duplicates; folder reuse; checksum mismatch; maintenance mode; a
  forbidden root; stale takeover;
- `test_api.py`: path, ZIP and CLI runs; access; report; delete; maintenance mode.

Run with `scripts/run-tests.sh import-service`.

## Open points

- **Helm:** the chart has no volumes. ZIP and CLI uploads land in the container (`/tmp/import-work`),
  and mounted shares need a volume added by the operator.
- **Folder types:** created folders are untyped. Under a typed parent with structure rules, folder
  creation can fail; the item then shows why.
- **Empty folders:** a folder whose documents are all invalid is still created.
- **Duplicate on crash:** a crash between document-service's answer and the ledger commit can create
  the document twice on resume. The window is one call.
- **Planned (ADR 0283):**
  - P105-S3: principal and right mapping, saved mappings, retention from the original date, test runs
    and discarding them, four-eyes for production, delta runs;
  - P105-S4: xdomea;
  - P105-S5: CMIS;
  - P105-S6: the console.
- **Throughput** is measured in P105-S3. The loader works one item at a time.
