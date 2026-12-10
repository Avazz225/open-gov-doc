# import-service

**Responsibility:** migration from legacy systems (P105, ADR 0283). A **run** reads one source, maps it
into neutral items and loads them below a target folder:
- a file share mounted into the container;
- a ZIP upload;
- the files of a local directory sent by `dms import`.

Folders, documents and their versions go through the ordinary services, with virus scan and quotas.
Each record keeps where it came from as **provenance**, beside its own `created_at`/`created_by`. An
item ledger makes a run resumable, and a reconciliation report compares source and target checksums.

Since P105-S3:
- a **mapping** turns legacy principals and rights into role assignments, and legacy types and fields
  into object types and attributes; mappings can be saved and reused;
- a **test run** loads into a test folder of its own and can be **discarded** completely;
- a production start can need **four-eyes** approval;
- a **delta run** adds only what changed since an earlier production run;
- **retention** counts from the original date.

Since P105-S4: **xdomea packages** (3.0.0, 3.1.0, 4.0.0; many per run, ZIP or unpacked) as a source,
Akte and Vorgang as folders, documents with their whole version history.

Since P105-S5: a **CMIS repository** (Browser Binding or AtomPub) as a source, through saved connections
with an encrypted password, with versions, ACLs and change-log deltas.

Since P105-S6: the operator view „Importläufe" in [migration-console](migration-console.md), „Herkunft" in
user-ui's metadata pane, search filters by provenance (search-service), and an outbound guard for CMIS
addresses.

Not migration-service: that one moves trees between two paired OG Doc installations (ADR 0034).

**Concept reference:** 7.2 (migration), 8 (migration console)
**Own Postgres schema:** `import` (a reserved word, always quoted: `"import"`); tables `import_run`
and `import_item`.
**ADR:** [0283 — Migration from third-party systems](../adr/0283-third-party-migration-import-service-scoping.md)
**Version:** 1.0.0 (new in P105-S2, extended in P105-S3 before its first release)

## Runs

| State | Meaning |
|---|---|
| `created` | Set up; an upload run can still be filled (`zip`, `files`). |
| `queued` | Waiting for the run loop. |
| `running` | A worker is on it; `heartbeat_at` shows it is alive. |
| `validated` | A validate run finished. Start it with `mode=test` or `mode=production` to load. |
| `awaiting_approval` | A production start waits for its four-eyes approval (below). |
| `completed` / `completed_with_errors` | A test or production run finished; see the items. |
| `failed` | The run itself broke: the source is unreadable, not allowed or empty. |
| `discarding` | A test run's records are being removed by the run loop. |
| `discarded` | A test run whose records were removed. |

**Modes:**
- **`validate`** writes nothing. Each item becomes `valid` or `invalid`. An item is invalid for:
  - problems found while reading (missing, empty or too large file; bad date; unsafe path);
  - an unknown object type, or an attribute the type doesn't have;
  - attributes object-type-service refuses (`POST /object-types/{id}/validate`).
- **`production`** validates the same way, then loads what is valid:
  1. folders, parents first; an existing subfolder of the same name is reused;
  2. documents, each with its versions oldest first;
  3. after each item, its role assignments (below);
  4. the checksums of the versions in OG Doc compared with the source's.

  Every step is committed to the ledger before the next.
- **`test`** loads like production, but into a folder of its own below the target („Testlauf
  &lt;name&gt; &lt;date&gt;"). Its records carry `provenance.test`, so they keep no retention and are
  never handed to the archive. It needs no four-eyes approval, and it can be discarded.

A validated run can be started as `test` or `production`. A run that loaded keeps its mode: the
production run of a rehearsed migration is a new run with the same saved mapping.

**Resume:** starting a `failed` or `completed_with_errors` run again continues where it stopped:
- loaded items are skipped;
- a document with some versions loaded gets the rest;
- failed and skipped items are tried again.

A run whose worker stopped reporting for `run_stale_after_seconds` (300) is taken over by the next
loop, on any replica. Claiming uses `FOR UPDATE SKIP LOCKED`. Maintenance mode puts a running load back
into `queued`.

**Item states:** `pending`, `valid`, `invalid`, `loaded`, `failed`, `skipped`, `unchanged`. An item
is `skipped` when its parent folder wasn't created, and `unchanged` when a delta run found it loaded
before.

## Four-eyes for production

When `import.run.production` needs approval (permission-service `PUT /approval-config/…`, usually
with `required_permission: admin.import_management`):
- starting a run in production mode creates an approval request with the run's name, source, target
  and validation counts, and the run waits as `awaiting_approval`;
- the run loop looks at the request every few seconds: approved, the run is queued; rejected, it goes
  back to where it was, with the reason as its error;
- the starter can't approve their own request (permission-service);
- approval is needed once per run, so resuming an approved run needs none;
- validate and test runs never need it.

## Test runs and discarding them

`POST /runs/{id}/discard` removes everything a test run loaded: its documents, its folders and the
test folder. Nothing goes to the trash, and nothing is written to the deletion register (user decision
in P105-S1). They were a rehearsal, never records.

It is asynchronous: the request answers `202` with the run in `discarding`, and the run loop does the
work (10,000 documents take a few minutes, longer than any request timeout):
1. **One check of all records.** document-service and folder-service each check the whole set once
   and refuse the whole discard when one of them is no longer the import's alone:
   - a document not from this run, or not a test record;
   - a legal hold, on a document or a folder;
   - a document handed to the archive;
   - a version added after the import;
   - a document derived from one of them (a signature, an extract);
   - a document or folder in the test folder that the run didn't create, or a folder someone other
     than the starter created.

   Refused, the run goes back to its earlier state, with `error` and `notes.discard_blockers` naming
   each record.
2. **The documents in batches of 500,** each batch one call. A discard that stops halfway (a restart,
   maintenance mode) is taken over again; documents already gone count as `missing`.
3. **The folders,** deepest first.

The run stays as `discarded`, with the counts in `notes.discarded`, as evidence of the rehearsal, and
can then be deleted. Events: `import.run.discard_requested`, `import.run.discarded` or
`import.run.discard_refused`, and per record `document.import_discarded`/`folder.import_discarded`.

## Delta runs

`POST /runs` with `delta_of: <run id>` continues an earlier production run (`completed` or
`completed_with_errors`):
- it loads into the same target, and takes over the earlier run's mapping unless it names one;
- the source may be the same share again or a new upload;
- each document is compared with the records of the run chain (a delta of a delta continues from the
  newest state), by source id and version checksums:
  - **new:** loaded like any document;
  - **unchanged:** marked `unchanged`, nothing written;
  - **changed:** the versions after the part both have in common are added to the existing record. A
    file changed in a share becomes a new version of its document.
- documents of the earlier runs that are no longer in the source are listed (`removed_in_source`),
  never deleted;
- it can't be a test run.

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

## xdomea packages (P105-S4)

A source that holds xdomea messages (`Abgabe.Abgabe.0401`, `Aussonderung.Aussonderung.0503`) of version
3.0.0, 3.1.0 or 4.0.0 is read as packages (`xdomea_source.py`, through the shared library `dms-xdomea`).
Any other file in it is listed as unlisted. Several packages per run, mixed versions allowed:

| Package form | How |
|---|---|
| a **ZIP** anywhere in the source | One whose root holds a message is unpacked into the run's xdomea workspace (`<workspace>/<run>.xdomea/<n>/`), with the upload's ZIP checks. Its files are referenced as `@xdomea/<n>/<entry>`. A ZIP without a message stays an ordinary file. |
| an **unpacked package** | A directory with a message XML is a package with everything below it. Its files stay in the share. A ZIP upload (`POST /runs/{id}/zip`) of one package arrives like this. |

The message is the XML whose root is an xdomea message (by the specification `<uuid>_<message>.xml`; OG
Doc's own export says `abgabe.xml`). A `Dateiname` is found next to it, in `dokumente/`, or as the only file
of that name in the package.

**What becomes what:**
- `Akte`, `Teilakte`, `Vorgang`, `Teilvorgang` → folders, nested as in the package, named
  „&lt;Kennzeichen&gt; &lt;Betreff&gt;" (`/` becomes `-`). Packages naming the same Akte share its folder.
- `Dokument` → a document with **every version** that has a file, by `Nummer` (numbers, also dotted),
  oldest first:
  - per version the file of its first format (a later one is usually a rendition);
  - `Primaerdokument/Ersteller` and `DatumUhrzeit` as the version's provenance, „xdomea-Version
    &lt;Nummer&gt;" as its comment;
  - the document's original date: its first version's date, else `DatumDesSchreibens`,
    `Posteingangsdatum`, `Postausgangsdatum`. Retention counts from it.
- the pages of a `DokumentMitSchriftstueck` and a document's `Anlage` → documents in the same folder,
  titled „&lt;Dokument&gt; – &lt;Seite&gt;" / „&lt;Dokument&gt; – Anlage …".
- the source id is the record's xdomea UUID (3.x `ID`), stable across later packages, so a **delta run**
  adds the versions a later Abgabe carries.
- provenance `extra.xdomea`: package, version, message, uuid, Kennzeichen.
- **contacts (P108-S5b):** an Akte's or Vorgang's `Kontakt` and a Dokument's `WeitererKontakt` go into
  `extra.xdomea.kontakte`. A production run hands them to contact-service (`/internal/links/import`):
  matched with the address book or created as the run's actor, then linked to the folder or document in
  their role (`Rolle` „Absender"/„Empfänger"/„Beteiligter: <label>"; any other text becomes a participant
  with that text as label). A test run imports none. Problems are noted on the row (`contact_errors`),
  never fail the document.

**Mapping:** the xdomea `Typ` is a legacy type that a type rule by value can map (`{"source": "Bescheid",
"object_type": "Bescheid"}`); on its own it never becomes an object type. xdomea metadata are **fields**:
`Kennzeichen`, `Betreff`, `Bemerkung`, `Posteingangsdatum`, `DatumDesSchreibens`, `Laufzeit.Beginn`, …,
and of the enclosing containers `Akte.Kennzeichen`, `Akte.Betreff`, `Vorgang.Kennzeichen`. A field becomes
an attribute only through an attribute rule (`{"Kennzeichen": {"attribute": "Aktenzeichen"}}`), and only
on a typed document whose type has that attribute. Otherwise it is left out (reported as an unknown
attribute on a typed document), never a problem. An attribute the source gives directly wins.

**Checks:**
- every package is validated against its version's schema. One that isn't valid makes **all its documents
  invalid** with the schema's message, so validate mode shows it before anything is written;
- a missing file, or a document with no file at all (metadata only), makes that document invalid;
- the same document uuid twice is a problem of the second one.

The report (`packages`) and `notes.xdomea` list each package: name, version, message, valid, error. The
workspace's unpacked packages go when the run is deleted or discarded.

## CMIS repositories (P105-S5)

A run with `source_kind: "cmis"` reads a saved **connection** from a repository path (`source_path`,
default `/`). The client (`cmis_client.py`) is OG Doc's own, on httpx and read-only, because the
Python CMIS libraries are unmaintained (as for the connector's server, ADR 0036):

| Binding | What it reads |
|---|---|
| **Browser Binding** (CMIS 1.1, JSON, `succinct=true`) | repository info, object by id/path, children (paged by 100), `versions`, `content`, `acl` (`onlyBasicPermissions`), `contentChanges` (paged), `parents` |
| **AtomPub** (CMIS 1.0/1.1) | the service document (repository info, URI templates `objectbyid`/`objectbypath`, the changes link), the `down` feed (paged by `next`), `version-history`, `atom:content`/`edit-media`, the ACL link, the changes feed, `up` |

A feed's entry may lack the ACL or history link that the object's own entry has (seen with Apache
Chemistry's server); the client then fetches the entry. What a repository doesn't offer degrades: no
version history means the object alone, no ACL means no rights, no change log means a full walk. Dates
come as epoch milliseconds (Browser) or ISO text (AtomPub) and become ISO 8601.

**Connections** (`/connections`): name, URL, binding, repository id (default: the first), user name,
password, TLS check.
- **Where it may point** (P105-S6, `outbound.py`, the SSRF guard of ADR 0182/0229): a public address is
  allowed. A private or loopback address only when it lies in `DMS_CMIS_ALLOWED_NETWORKS` (CIDRs, or host
  names matched exactly), because a legacy repository usually lives in the internal network. Link-local
  (cloud metadata), multicast, reserved and unspecified addresses are never allowed. The host is resolved
  when the connection is saved (`422`) and again right before every test and scan (DNS rebinding). The
  client follows no redirects. Since P105-S8 the guard lives in `dms_common.outbound` (auth-service's
  LDAP directory uses it too); `outbound.py` re-exports it.
- The password is **write-only**. It is encrypted with AES-256-GCM using `DMS_IMPORT_CREDENTIALS_KEY`
  (base64 of 32 bytes; `crypto.py` over `dms_common.secret_box` since P105-S8); without the key, saving a password gives `400`. Responses say only
  `has_password`.
- On an update, a missing password stays; `clear_password` removes it.
- `POST /connections/{id}/test` reads the repository's info with the stored credentials (name, CMIS
  version, root folder, `capabilityChanges`, `capabilityACL`, the latest change-log token) or answers
  `502` with the reason.

**The walk** goes breadth first below the path:
- folders become folders;
- each document becomes a document with **every version** (`getAllVersions`), oldest first by creation
  date and label;
- every version's content is **downloaded into the run's stage** (`<workspace>/<run>.cmis/`) while
  scanning, with its SHA-256. The load reads from the stage, so a run resumes and reconciles without
  the repository. The stage needs as much disk as the content, and it is removed with the run;
- the scan sends a heartbeat every 25 objects, so a long walk isn't taken over by another replica;
- a version with a content length of 0 or none (metadata only) is skipped;
- a document without any content is invalid.

**What becomes what:**
- **source id:** `cmis:versionSeriesId` (else the object id), stable across versions;
- **version:** `cmis:creationDate` and `cmis:createdBy` as provenance; `cmis:checkinComment` (else
  „CMIS-Version &lt;label&gt;") as its comment; `cmis:contentStreamFileName` as the upload's file name;
- **type:** `cmis:objectTypeId` (other than `cmis:document`) is the legacy type for type rules (e.g.
  `{"source": "ba:bauantrag", "object_type": "Bauantrag"}`);
- **fields:** the repository's own properties (not `cmis:`) are fields for attribute rules; lists are
  joined with „; ";
- **rights:** the **direct** ACEs of the latest version (folders: their own ACL) are rights `cmis:read`,
  `cmis:write`, `cmis:all`, mapped like any right (`cmis:all` → „Vollzugriff"). Only when the repository
  reports `capabilityACL` discover/manage;
- **provenance** `extra.cmis`: series id, the versions' object ids and labels, the type.

**Delta runs** (`delta_of` a CMIS run with the same connection; connection and path are taken over):
- `cmis_delta: "changes"` (default), when the repository keeps a change log (`capabilityChanges` not
  `none`):
  - only the objects changed since the earlier run's token are read. The token is taken **before** that
    run's walk, so changes during the walk are seen again;
  - deleted objects are matched to the earlier documents by their version object ids and listed as
    removed in the source;
  - objects outside the path are ignored.
- `cmis_delta: "compare"`, or a repository without a change log: the whole tree is walked and compared
  by checksum, like any other delta. This is for repositories whose change log can't be trusted. **Apache
  Chemistry's InMemory server reports `objectidsonly` but keeps a fixed sample log**, so a log-based delta
  there sees nothing.

`run.notes.cmis` records the repository, binding, path, mode, capabilities and the token to continue
from.

## Rights in the source

Who had which right in the legacy system:
- **`rights.csv`** at the root: `path;principal;right` per row. `path` is a folder path, a document's
  source id, its path or one of its files. Rows naming nothing are listed with the unlisted files.
- **`manifest.csv`:** a column `rights` with `principal:right|principal:right`.
- **`manifest.json`:** `rights: [{principal, right}]` on a document, and `folders: [{path, rights}]`
  for folders.

Rights words: read/lesen/r, write/schreiben/ändern/bearbeiten/w, delete/löschen/d,
full/vollzugriff/voll/admin/owner, and some more.

## Mapping

A mapping is configuration of a run (ADR 0283 Decision 5). It is given with the run (`mapping`) or
saved (`/mappings`, `mapping_id`); a saved mapping is copied into the run when the run is queued, so
an edit reaches the next start.

```json
{
  "principals": {
    "mueller": {"type": "user", "name": "m.mueller"},
    "BA": {"type": "group", "name": "Bauamt"}
  },
  "pass_through_users": true,
  "rights": {"read": "Lesen", "write": "Bearbeiten", "delete": "Vollzugriff", "full": "Vollzugriff"},
  "types": [
    {"source": "BA", "object_type": "Bauantrag"},
    {"path": "Rechnungen/**", "object_type": "Eingangsrechnung"}
  ],
  "attributes": {
    "Az": {"attribute": "Aktenzeichen"},
    "Eingang": {"attribute": "Eingangsdatum", "convert": "date", "format": "%d.%m.%Y"},
    "Status": {"attribute": "Status", "convert": "code", "codes": {"1": "offen", "2": "erledigt"}},
    "Intern": {"attribute": null}
  }
}
```

- **principals:** a legacy user or group → an OG Doc user (user name or id) or group (name or id).
  - With `pass_through_users`, a principal without an entry is the OG Doc user of the same name.
  - User names become user ids through auth-service's user directory. That needs the role
    `service-user-lookup` for the principal `import-service` (a manual grant, like
    notification-service's). Without it, a user entry must give the user id, and pass-through can't
    resolve anyone.
- **rights:** legacy right → role, assigned on the folder or document. The defaults are the access
  roles permission-service seeds: „Lesen", „Bearbeiten", „Vollzugriff".
- **types:** rules, first match wins: by the legacy type's value (case-insensitive), or by a path
  pattern on the document's path (`*` within a folder, `**` across folders).
- **attributes:** legacy field → attribute; `null` drops the field. Conversions: `date` (a strptime
  format, else German or ISO), `bool` (Ja/Nein, true/false, 1/0, x), `list` (a separator, default `;`),
  `number` (German `1.234,50` too), `code` (a table; an unknown code is a problem), `text`.

**Outcomes:**
- **Unmapped:** a principal without an entry, a group or user that doesn't exist, a role that doesn't
  exist, or a right word nobody knows. The run doesn't stop: the right isn't granted, and the report
  lists it.
- **Invalid:** an unknown object type, or a field the type doesn't have. The item fails in validation,
  before anything is written.

**Granting:** after an item is loaded, its planned assignments are made through
`POST /role-assignments`, on behalf of the starter:
- the record is first registered in the permission tree (`POST /resources`, idempotent). A folder
  created a moment ago otherwise isn't known there yet, because the structure event comes later;
- an assignment the record has already (a reused folder, a delta run) is marked `existing`, not made
  twice;
- when role assignments need four-eyes (`permission.role_assignment.create`), each one is
  `pending_approval` and counted so;
- a failed assignment doesn't fail the item. A resumed run makes the ones still missing.

## Retention

document-service counts an imported record's retention from its original date
(`provenance.created_at`, else `modified_at`), not from the day of the import. A period that ran out in
the legacy system already is set to the import plus `DMS_IMPORT_EXPIRED_RETENTION_GRACE_DAYS` (90). The
records office then sees it in the ordinary deletion reminder, instead of the next poll trashing it
straight after the migration. The run marks these documents (`retention_expired`) and counts them. Test
records keep no retention.

## Provenance (document-service)

The loader sends:
- `provenance` on the document: `system` (the run's `source_system`), `source_id`, `path`, `run_id`,
  `created_at`, `created_by`, `modified_at`, and `test: true` for a test run;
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
| `POST` | `/runs` | Set up a run: `name`, `source_kind` (`path`/`upload`/`cmis`), `source_path`, `source_system` (default `Dateiablage`), `target_folder_id`, `mode` (`validate` default/`test`/`production`), `mapping_id` or `mapping`, `delta_of`; for `cmis` also `connection_id` and `cmis_delta` (`changes`/`compare`). `422` for a path outside the allowed roots, an unknown mapping, or a delta of a run that isn't a finished production run. `403`/`404` for the target. |
| `GET` | `/runs[?state=]` | Newest first. |
| `GET` | `/runs/{id}` | The run with its counts (fresh while it runs). |
| `POST` | `/runs/{id}/zip` | Multipart `file`. `413` over `max_zip_bytes`, `422` for an unsafe or broken ZIP, `409` after the start. |
| `PUT` | `/runs/{id}/files?path=` | Raw body. `413` over `max_file_bytes`, `422` for an unsafe path, `409` after the start. |
| `POST` | `/runs/{id}/start` | Body optional `{"mode": "test"|"production"}`. Queues the run, or puts a production start up for four-eyes (`awaiting_approval`). `409` for a busy run, a validate run already validated, a loading run back to validate, a mode change after loading, a delta as a test run, or a deleted saved mapping. `503` in maintenance mode. |
| `POST` | `/runs/{id}/discard` | Hands a test run to the run loop for discarding: `202`, state `discarding`. `409` for a run that isn't a test run, is busy or discarded already. The outcome is in the run (`discarded` with `notes.discarded`, or back with `notes.discard_blockers`). |
| `GET` | `/runs/{id}/items?state=&kind=&limit=&offset=` | The ledger. |
| `GET` | `/runs/{id}/report[?format=csv]` | Reconciliation report (below). |
| `DELETE` | `/runs/{id}` | Only a run that wrote nothing, or a discarded test run; with its uploaded files. `409` once anything was loaded: those records stay, and the run stays as their evidence. |
| `GET`/`POST` | `/mappings` | Saved mappings (by name); `409` for a name taken, `422` for an invalid mapping. |
| `GET`/`PUT`/`DELETE` | `/mappings/{id}` | One saved mapping. Runs that used it keep their copy. |
| `GET`/`POST` | `/connections` | CMIS connections; the password is write-only (`has_password`); `400` without `DMS_IMPORT_CREDENTIALS_KEY`, `409` for a name taken. |
| `GET`/`PUT`/`DELETE` | `/connections/{id}` | One connection; `clear_password` on `PUT`. |
| `POST` | `/connections/{id}/test` | The repository's info with the stored credentials, or `502`. |
| `GET` | `/healthz`, `/metrics` | |

**Report:**
- **JSON:**
  - `run`;
  - `summary`: counts per state, versions, bytes, `checksum_mismatches`, `unlisted_files`;
  - `folders`: documents and states per folder;
  - `unlisted_files`;
  - `items`: with `checksums_match`, both SHA-256 lists, `rights` and `details`;
  - since P105-S3:
    - in `summary`: `rights` (per status), `retention_expired`, `duration_seconds`,
      `documents_per_minute`, `delta` and `removed_in_source`;
    - `unmapped`: principals, rights words, types and attributes with their counts;
    - `removed_in_source`: the list.
- **CSV:** semicolon, UTF-8 with BOM, one row per item. `checksums_match` is `ja`/`nein`; the columns
  `rights` (`mueller (lesen) → Lesen`, `fremd (lesen): nicht zugeordnet`) and `notes` (delta outcome,
  expired retention, unknown type or fields).

## Events

- **Published** (stream `import`, audited through `import.>`):
  - `import.run.created`, `import.run.started`, `import.run.finished` (state and counts),
    `import.run.deleted`;
  - since P105-S3: `import.run.approval_requested`, `import.run.approval_decided`,
    `import.run.discard_requested`, `import.run.discarded`, `import.run.discard_refused`,
    `import.mapping.saved`, `import.mapping.deleted`, `import.connection.saved`,
    `import.connection.deleted`.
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
| `DMS_AUTH_SERVICE_BASE_URL` | | The user directory, for mapped users (needs `service-user-lookup`). |
| `DMS_IMPORT_CREDENTIALS_KEY` | – | Base64 of 32 bytes: encrypts the CMIS connections' passwords (AES-256-GCM). Compose and Helm carry a dev value; set your own. |
| `DMS_CMIS_TIMEOUT_SECONDS` | 120 | Calls to a CMIS repository. |
| `DMS_CMIS_ALLOWED_NETWORKS` | `[]` | Internal networks (CIDRs) or host names CMIS connections may reach; compose (dev) lists the private ranges. |

Host port 8035 (compose); gateway route `/api/import-service/`.

## Sensors (Concept 10.1)

The HTTP sensors only (`http_sensor_declarations`). A run's progress is in its counts and events.

## CLI

`dms import start|load|runs|show|items|report|delete`, see [cli](../tools/cli.md).

## Tests

99 tests (and 8 in `libs/dms-xdomea`):
- `test_sources.py`: directory, CSV/JSON manifests, path checks, ZIP safety;
- `test_mapping.py` (P105-S3): rights from `rights.csv` and manifests; type rules by value and path;
  attribute conversions and their problems; the resolver (users, groups, roles, pass-through, an
  unreadable directory);
- `test_runs.py`: against an in-memory upstream. Load with provenance, versions, types and attributes;
  validate then load; resume without duplicates; folder reuse; checksum mismatch; maintenance mode; a
  forbidden root; stale takeover;
- `test_runs_mapping.py` (P105-S3): mapping and rights granted, assignments waiting for four-eyes, no
  second grant on resume or a reused record, unknown types reported, a test run in its own folder,
  delta runs (changed, unchanged, removed, new; a delta of a delta; more versions in the manifest),
  approval approved and rejected, discarding in batches;
- `test_xdomea_source.py` (P105-S4): a share of ZIP and unpacked packages of all three versions (folders,
  history, provenance, fields, unlisted files); an invalid package and a missing file; an ordinary ZIP; a
  run with type and attribute rules; a later Abgabe as a delta;
- `test_cmis_client.py` (P105-S5): Browser Binding (info, 150 children over two pages, versions,
  content and its size limit, ACL, a paged change log, `notSupported` degrading, `401`, no change log,
  an unknown repository) and AtomPub (service document, a paged feed, links from the object's own
  entry, ACL, content, changes), dates;
- `test_cmis_source.py` (P105-S5): the walk (versions, rights, properties, type, stage) against an
  in-memory repository; a run loading from the stage; a change-log delta (new version, new document,
  deleted, outside the path); without a change log; `cmis_delta: compare` against a log that saw
  nothing; a missing connection;
- `test_outbound.py` (P105-S6): public, internal, listed, link-local, unresolvable, a listed host name;
- `test_api.py`: path, ZIP and CLI runs; access; report; delete; maintenance mode; saved mappings;
  the mapping copied at the start; discarding a test run (refused, then done); four-eyes for
  production but not for a test run; delta checks; an xdomea package uploaded as a ZIP; CMIS
  connections (write-only password, key missing, the test endpoint) and a CMIS run; a connection to an
  unlisted internal or a link-local address refused.

Run with `scripts/run-tests.sh import-service`.

## Throughput (measured in P105-S3)

A generated share of 10,000 text files (1–4 KB, 26 MB) in 110 folders, on the dev stack (one replica
each, virus scan on):
- **validate:** 7 s;
- **test load:** 1,007 s, about 590 documents a minute (10 a second), no checksum mismatches;
- **discard:** the check of all 10,000 records takes about 6 s; document-service removed them in
  151 s (storage objects first).

The loader works one item at a time; each document is one upload through virus scan and storage.
50,000 documents take about an hour and a half. That is enough for a migration over a weekend, and the
ledger makes a run resumable. Several items at once would be the next step if a tender asks for more.

## Value lists (P108-S3, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- A source value for a `choice` attribute is mapped to the key: an exact key, or a label
  (case-insensitive).
- For a multiple choice, a text may carry several values separated by `;` or `|`, and a list is taken
  as it is.
- Deactivated entries map too; the type's check decides about them (a new record can't use them).
- An unknown value, or a list that can't be read, is the item's problem.
- `Context.build` reads every list the document types name, once per execution
  (`Upstream.value_list`).
- **Tests:** `test_choice_mapping.py` (2).

## Open points

- ~~**Helm:** the chart has no volumes.~~ Since P106-S3 ([ADR 0290](../adr/0290-fault-tolerance-and-kubernetes-hardening.md)) ZIP and CLI uploads live on a claim
  (`persistence: workspace`, `/var/lib/import-service/work`, 10 Gi). Legacy shares are still the
  operator's, added with `extraVolumes`/`extraVolumeMounts` and listed in `DMS_IMPORT_ALLOWED_ROOTS`.
- **Folder types:** created folders are untyped. Under a typed parent with structure rules, folder
  creation can fail; the item then shows why.
- **Empty folders:** a folder whose documents are all invalid is still created.
- **Duplicate on crash:** a crash between document-service's answer and the ledger commit can create
  the document (or a version, or a role assignment) twice on resume. The window is one call.
- **Version 1's comment:** document-service takes no comment on creation, so the first version's
  „xdomea-Version 1" is only in its provenance.
- **xdomea:** `Aussonderung.Anbieteverzeichnis` and the other negotiation messages aren't read;
  attachments of attachments are not followed; `AnwendungsspezifischeErweiterung` is ignored.
- **CMIS:** no CMIS query (the walk reads the tree); secondary types and relationships aren't read;
  renditions are skipped (the first content stream is the file); the stage needs disk for the whole
  content; a repository that accepts any login (Apache Chemistry InMemory) makes the connection test
  pass with a wrong password.
- **The user directory** needs a manual grant of `service-user-lookup` to `import-service`.
- **A foreign document added during a discard,** between the check and the last batch, makes the
  folder step refuse; the run's documents are gone by then, its folders stay, and the run names the
  folder. Discarding again finishes it once the foreign document is moved.
- **Done with P105-S6:** candidate 1 of Phase 105 is closed. What stays open is listed above and in
  ADR 0283.

## Paper items from xdomea (P108-S6b, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- A `Dokument` with `Medium` Papier and no file becomes a paper item (`POST /documents/paper`) instead
  of an invalid row; a hybrid one becomes a paper item that then gets its versions, so OG Doc marks it
  hybrid. An electronic `Dokument` without a file stays invalid.
- The Akte's `Standort` is the field `Akte.Standort` of its documents. When it names exactly one place,
  it is matched (key or label, case-insensitive) against the value list `paper_location_value_list`
  (default „Standorte") and set on the Akte's paper and hybrid items; an unmatched place is noted on the
  row (`location_unmatched`). Several places can't be assigned to single items and are only kept as
  the field.
- `Item.medium` / `Item.location` are generic, so another source can set them later.
- Not checked live: no test principal holds `admin.import_management`; the live check covered the
  document-service call import-service makes.
