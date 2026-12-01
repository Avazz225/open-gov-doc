# 0283 — Migration from third-party systems: an import-service with one neutral item model — scoping

**Status:** accepted (P105-S1, scoping only; the build is P105-S2 to P105-S6; P105-S2 built)
**Context:** Phase 105 (tender readiness) starts with its first candidate. P103-S5's tender research
found migration from a legacy system demanded in all four state system tenders, in about seven municipal
and four of five European ones. One tender made a migration reference mandatory, and one budgeted 80
person-days for it. The user kept the report's order ("weiter mit P105-S1" without changes), so
migration comes first.

User decisions this session:
- **Original dates as provenance fields.** `created_at` stays the real time a record entered OG Doc,
  so the audit trail and the data agree. The legacy system's creation date, author, modification date,
  system and id are kept beside it, per document and per version.
- **A new `import-service`**, not a second area inside migration-service.
- **Sources:** allow-listed server paths mounted into the container, a ZIP upload for small holdings,
  and `dms import` pushing from a workstation. All three feed the same kind of run.
- **A discarded test run is removed completely.** It goes into its own test folder and is purged
  without the trash or the deletion register, because it never became records. The audit trail keeps
  the run with its counts.

## What exists

- **migration-service** (ADR 0034, 0173, 0182) moves a folder tree between two *paired OG Doc
  installations*:
  - lock, copy, verify, release, delete the source after a waiting period;
  - a BPMN process in workflow-service, four-eyes, the maintenance-mode gate, checksums in the verify
    step;
  - role assignments carried by role name.

  It has no notion of a foreign source. Its pairing API, inbound API and step endpoints assume the
  other side is OG Doc.
- **The xdomea/XJustiz import** (archival-service `general_import.py`, ADR 0128, 0139, 0142) reads one
  `Abgabe.0401` or XJustiz `0005005` package synchronously into a case:
  - only the 4.0.0 schema is vendored;
  - of several `Version` elements only the latest is taken, so the history is lost;
  - `Teilakte`/`Teilvorgang` are skipped;
  - the target is always a case with a process instance, never a folder tree;
  - no rights and no original dates are taken over.
- **cmis-connector** (ADR 0036) makes OG Doc a CMIS 1.1 *server* (Browser Binding). Nothing in OG Doc
  is a CMIS *client*.
- **Ingestion paths** that create documents one at a time: upload, mail-connector, WebDAV, the Office
  add-ins, batch scanning (ADR 0281). None takes a manifest, keeps an item ledger, resumes or reports
  reconciliation.
- **The building blocks a loader needs:**
  - folder-service (tree, object type, attributes);
  - document-service (documents, version upload, object types, virus scan, quotas);
  - permission-service (role assignments on resource nodes; `resource_type` folder or document);
  - a service acting on behalf of a user (ADR 0240, acting identity from the verified principal);
  - audit through the event bus.
- **Missing:** a generic importer, provenance fields, a principal mapping, test runs, a reconciliation
  report, xdomea 3.x and a CMIS client. P103-S5's gap table rated this "unclear/absent".

## Decision 1 — A new import-service with its own schema

`services/import-service` is service number 33, with its own Postgres schema `import`, registry
registration, gateway route `/api/import-service/`, Helm values and a compose block.
- **Why not migration-service:** the user's choice. Transfers between installations and imports from
  foreign systems share little code. A transfer's source is trusted OG Doc with its own model; an import
  must map, validate and report on data it doesn't control.
- **What it shares:** the patterns, not the code:
  - four-eyes for a production run (`action_type=import.run.start`);
  - the maintenance-mode gate (`503`);
  - the SSRF validation of outbound URLs (ADR 0182, 0229) for CMIS endpoints;
  - the item checksums of the verify step.
- **Role:** a new domain `domain-admin-import` with `admin.import_management`, following
  `domain-admin-migration`'s precedent (a new admin concern gets its own domain).
- **UI:** an „Importläufe" area in **migration-console**, the standalone console the concept names for
  migration work (Konzept 8). admin-ui gets no import page. This was not asked this session, so it can
  be revisited in P105-S6.

## Decision 2 — One neutral item model; sources are adapters

Every source becomes the same stream of items, and one loader writes them:

```
Item
  source_id, parent_source_id        stable ids in the legacy system
  kind                               folder | document
  name, path
  object_type, attributes            after mapping (Decision 5)
  versions[]                         document only, oldest first:
    file (reference into the source), sha256, size, mime
    created_at, created_by, comment  original values
  acl[]                              source principal + right
  provenance                         system, created_at, created_by, modified_at, extra
```

- **Adapters:**
  - **file share:** a directory tree, one version per file, rights from a sidecar or the manifest;
  - **CSV/JSON manifest:** paths plus metadata columns, object type, versions, rights;
  - **xdomea bulk:** many packages, 3.x and 4.0.0, history kept;
  - **CMIS pull:** a legacy DMS read over Browser Binding or AtomPub.

  Each adapter reads only. None writes to the source.
- **Loader:**
  - folders through folder-service, documents and their versions through document-service, oldest
    version first;
  - role assignments through permission-service;
  - everything on behalf of the user who started the run (ADR 0240);
  - files keep the ordinary path: virus scan, quota and type checks. An import doesn't bypass the
    scanner.
- **Why one model:** reconciliation, resume, test runs, mapping and the report are written once, not
  per source. A new source is one adapter.

## Decision 3 — Provenance beside the record, never over it

- **document-service:** a `provenance` JSON on the document and on each version, holding system,
  source id, original creation date and author, modification date and extra fields.
  - **Who may write it:** only the import-service principal. Everyone else gets `403`, so provenance
    can't be forged through an ordinary upload.
  - **Where it shows:** read-only in the user-ui metadata pane („Herkunft") and in the API. It is
    searchable as filters (source system, original date).
- **Retention:** where an object type's retention counts from the document date, an import counts from
  the original date. The exact rule is settled in P105-S3 against the retention code.
- **Audit:** each run is one entry with its counts. Each created record keeps its ordinary events,
  marked with the run id.

## Decision 4 — Runs, a ledger, resume and reconciliation

- **A run** has a source, a target folder, a mapping and a mode:
  - **validate:** read and map only, write nothing. The result lists errors per item.
  - **test:** load into a test folder below the target, marked as a test.
  - **production:** load into the target, with four-eyes when configured.
- **The ledger:** one row per item: source id, target id, checksum, state and error.
  - **Resume:** a rerun skips items already loaded with the same checksum, so a broken run continues
    where it stopped.
  - **Delta:** an item whose checksum or version count changed gets the missing versions added.
- **The reconciliation report**, per run and per folder:
  - items found, loaded, skipped and failed;
  - sizes;
  - SHA-256 of source and target per version;
  - unmapped principals, types and attributes.

  Downloadable as CSV and JSON. This is the report tenders ask for after a test migration.
- **Discarding a test run** purges its test folder completely, without the trash or the deletion
  register (user decision). It is only possible for runs in `test` mode, and only while nothing in the
  folder was registered, released or put on legal hold. Otherwise it is refused, and the refusal names
  the items.

## Decision 5 — Mapping is configuration of the run

- **Principals:** a mapping table from source user or group to an OG Doc user, group or role.
  - An unmapped principal doesn't stop the run. It is listed in the report, and its rights are not
    granted.
  - This works best once candidate 2 (LDAP/AD sync) has brought the directory into OG Doc. Until then
    the mapping can name existing users and groups only.
- **Rights:** source rights (read, write, delete, full) become role assignments on the folder or
  document. The right-to-role table is configurable, with a default.
- **Types and attributes:** source type or path pattern → object type; source field → attribute, with
  a conversion (date formats, lists, codes). Values that fail the type's validation make the item fail
  in `validate`, before anything is written.
- **Saved mappings** can be reused across runs, so a test run and the production run use the same one.

## Decision 6 — The sources in detail

- **Mounted paths:** `DMS_IMPORT_ALLOWED_ROOTS` lists the roots that may be read. A run names a path
  below one, and anything outside, including through symlinks or `..`, is refused.
- **ZIP:**
  - capped in size and entry count;
  - no absolute paths, no `..` and no symlinks (zip-slip);
  - unpacked into the service's own workspace.
- **CLI:** `dms import` walks a local directory and streams items and files to the run. Same model,
  same ledger.
- **xdomea 3.x:** the 3.x schemas are vendored beside 4.0.0.
  - Akte → folder, Vorgang → subfolder, Dokument → document with all versions; Aktenzeichen and Betreff
    as attributes.
  - Parsing moves into a shared library (`libs/dms-xdomea`) so archival-service and import-service
    read packages the same way.
  - The single-package import into a case (ADR 0128) stays as it is.
- **CMIS pull:** a read-only client of its own on httpx, like the connector's server (ADR 0036). The
  Python CMIS clients are unmaintained.
  - Browser Binding (1.1) first, AtomPub (1.0) for older systems;
  - tree walk, properties, `getAllVersions`, ACLs where the repository exposes them, the change log for
    delta runs;
  - credentials stored encrypted and write-only, like the preservation client key.

## Sessions

- **P105-S2 — Service and first sources.**
  - import-service skeleton (registry, gateway, compose, Helm, role), item model, runs and ledger.
  - Mounted path, ZIP and CSV/JSON manifest adapters.
  - Loader for folders, documents and versions; document-service provenance with the principal gate.
  - Validate mode, resume, reconciliation report; CLI `dms import`.
- **P105-S3 — Rights, mapping, test runs.**
  - Principal and right mapping into role assignments; type and attribute mapping; saved mappings.
  - Retention from the original date.
  - Test runs and discarding them; four-eyes for production; delta runs.
  - A generated file share of about 10,000 files measured live.
- **P105-S4 — xdomea bulk.** `libs/dms-xdomea` (shared with archival), 3.x schemas, full version
  history, Akte/Vorgang as folders, many packages per run.
- **P105-S5 — CMIS pull.** Browser Binding and AtomPub client, versions, ACLs, change log. Tested
  against OG Doc's own cmis-connector and a containerised open-source CMIS repository if one runs here.
- **P105-S6 — Console and phase close.**
  - „Importläufe" in migration-console: start, progress, report, discard; „Herkunft" in user-ui.
  - Skill recipe; a live rehearsal from file share to production; docs; full regression.

## Consequences

- OG Doc gets an answer to the most frequent tender requirement. The neutral model keeps the next
  source (another DMS's export format, a mail archive) to one adapter.
- A 33rd service adds deployment weight: compose, Helm, registry, monitoring defaults and the
  regression script all gain an entry.
- Provenance makes imported records honest. The audit trail shows when a record came in, and the
  provenance shows where it came from.
- Rights depend on the directory. Without candidate 2 the principal mapping covers only accounts that
  already exist. The report makes the gap visible instead of hiding it.
- **Not decided here:** throughput targets (measured in P105-S3), and whether the CMIS client also
  serves a later continuous sync. A sync is a different shape: it runs continuously and its conflicts
  must be resolved, not just reported.

## Built in P105-S2

- **import-service 1.0.0** (service 33, schema `"import"`, host port 8035):
  - runs (`created` → `queued` → `running` → `validated`/`completed`/`completed_with_errors`/`failed`)
    and an item ledger;
  - adapters for a mounted directory, a ZIP and CLI files, each with or without `manifest.csv` /
    `manifest.json`;
  - validate and production modes, resume, reconciliation report (JSON and CSV).

  The run loop claims runs with `SKIP LOCKED` and takes over runs whose heartbeat is stale. Maintenance
  mode puts a load back into the queue.
- **document-service 1.1.0:** `provenance` on documents and versions, accepted only from the
  import-service principal.
- **Also:**
  - role `domain-admin-import` (permission-service);
  - `import.>` audited (audit-service);
  - `import-service` among the service principals (dms-common 1.1.1);
  - CLI `dms import`;
  - compose (read-only `/srv/import` mount, workspace volume), Helm values, DB role in both init
    scripts, the test script (`PYTEST_ARGS` for one test file).
- **Decided in the build:**
  - **Permissions:** the run checks the starter's own `folder.write`/`document.write` on the target.
    The services' checks see the `import-service` principal, which acts on the starter's behalf.
  - **Validation:** in validate mode object-type-service's own check is asked. During the load,
    document-service checks on upload.
  - **The manifest:** German dates (`TT.MM.JJJJ [HH:MM]`) and Ja/Nein booleans are accepted.
  - **Order:** in a directory without a manifest, a directory's files come before its subdirectories.
  - **Deleting a run** is possible only while it has written nothing. Discarding test runs is P105-S3.
- **Open:**
  - the Helm chart has no volumes (shares and workspace);
  - created folders are untyped;
  - a crash between upload and ledger commit can duplicate one document;
  - the rest of the plan stays as above (S3–S6).

## Built in P105-S3

- **Mapping** (`mapping.py`), given with a run or saved (`/mappings`) and copied into the run when it is
  queued:
  - principals → OG Doc users (user name or id, resolved through auth-service's directory when
    import-service holds `service-user-lookup`) or groups (name or id); `pass_through_users` for
    systems on the same directory;
  - rights (read/write/delete/full, with German and common words) → roles; defaults are the new access
    roles „Lesen", „Bearbeiten", „Vollzugriff" (permission-service);
  - type rules by legacy value or path pattern; attribute rules with `date`, `bool`, `list`, `number`,
    `code` and `text` conversions.
- **Rights in the source:** `rights.csv` (`path;principal;right`), a `rights` column in `manifest.csv`,
  `rights`/`folders` in `manifest.json`. After each item is loaded its record is registered in the
  permission tree (`POST /resources`) and the assignments are made on the starter's behalf. Unmapped
  principals are reported, not errors.
- **Retention** (document-service): from `provenance.created_at`, else `modified_at`. A period that ran
  out already is set to the import plus 90 days (`import_expired_retention_grace_days`); test records
  keep none.
- **Test runs:** mode `test` loads into „Testlauf <name> <date>" below the target, with `provenance.test`.
  `POST /runs/{id}/discard` is asynchronous: one check of all records (document-service and
  folder-service, new `import-discard` endpoints, import-service principal only), then the documents in
  batches of 500 and the folders deepest first. No trash, no deletion register.
- **Four-eyes:** action type `import.run.production`; the run waits as `awaiting_approval`, the run loop
  polls the request. Once per run; validate and test runs need none.
- **Delta runs:** `delta_of` an earlier finished production run; documents compared by source id and
  version checksums along the run chain; unchanged, changed (the missing versions added) or new;
  removed ones listed, never deleted.
- **Report:** rights per status, unmapped principals/rights/types/attributes, expired retention, delta
  counts, removed in source, duration and documents per minute.
- **Also:** search-service drops discarded documents from the index; CLI `--mode`, `--mapping`,
  `--delta-of`, `load --test`, `discard`, `mapping …`; compose and Helm give import-service the
  auth-service URL.
- **Decided in the build:**
  - **"Registered" in Decision 4** can't mean a Kennzeichen: every non-draft upload gets
    `registered_at`. A discard is refused instead when a record is no longer the import's alone:
    legal hold, archived, a version added after the import, a document derived from it, foreign
    documents or folders in the test folder, folders created by someone else.
  - **A role assignment the record has already** (a reused folder, a delta) is marked `existing`, not
    made twice.
  - **Principals map to users and groups only.** Mapping a legacy principal to a role would leave
    nobody to hold it.
  - **Discarding is asynchronous.** The first live discard of 10,000 documents ran past the gateway's
    30 s and import-service's 120 s; document-service finished in 151 s, the folders stayed.
- **Measured:** 10,000 files (26 MB, 110 folders): validate 7 s; test load 1,007 s (≈ 590 documents a
  minute, no checksum mismatch); the discard check ≈ 6 s.
- **Open:** Helm volumes; untyped folders; a duplicate after a crash in the one-call window; the manual
  `service-user-lookup` grant; a foreign document added during a discard stops the folder step.

## Built in P105-S4

- **`libs/dms-xdomea` 1.0.0** (new):
  - the official schemas of xdomea 3.0.0 and 3.1.0 (KoSIT XRepository, Abgabe and Aussonderung families)
    beside 4.0.0 (moved from archival-service);
  - validation by the message's own namespace; the XXE-safe parser;
  - a reader for the whole record tree: Akte, Teilakte, Vorgang, Teilvorgang, Dokument with every version
    and its formats, `DokumentMitSchriftstueck` pages and `Anlage`. It hides the version differences:
    `ID`/`xdomeaUUID`, documents direct or in `DokumentOderDokumentMitSchriftstueck`, `Akteninhalt`;
  - package helpers (finding the message, resolving a `Dateiname`);
  - `dms_xdomea.testing`, a builder of valid messages for tests and live checks.
- **archival-service:** validation and reading through the library; the single-package import accepts
  3.0.0, 3.1.0 and 4.0.0. Its builders stay 4.0.0.
- **import-service:** an xdomea source (`xdomea_source.py`):
  - ZIP packages are unpacked into the run's xdomea workspace; unpacked packages are read in place;
  - Akte/Vorgang/Teilvorgang become folders („Kennzeichen Betreff"); documents keep their whole history,
    each version's author and date as provenance;
  - the xdomea `Typ` is a legacy type for type rules; metadata are fields for attribute rules;
  - an invalid package makes all its documents invalid;
  - the xdomea UUID is the source id, so a later Abgabe works as a delta.
- **Decided in the build:**
  - **Fields are optional.** The first live run made 43 untyped documents invalid: a rule mapping
    `Kennzeichen` to an attribute gave untyped documents „attributes without a type". A field now becomes
    an attribute only on a typed document whose type has it.
  - **A package's validity is strict.** Real exports that fail their schema need fixing or a later
    leniency switch, rather than loading silently.
  - **Of several formats per version, the first is the file.** A later format is usually a rendition.
- **Measured live:** 23 packages (7× 3.0.0, 8× 3.1.0, 8× 4.0.0; 22 ZIPs, one unpacked), 92 folders, 92
  documents with 170 versions: validated in 1 s; loaded in 18 s. 87 documents with 163 versions, none
  mismatched. The 5 invalid ones were the deliberately broken package and the missing file.
- **Open:** version 1's comment only in provenance; negotiation messages (0501/0502) and
  `AnwendungsspezifischeErweiterung` not read.

## Built in P105-S5

- **CMIS client** (`cmis_client.py`, httpx, read-only): Browser Binding (CMIS 1.1, succinct JSON) and
  AtomPub (1.0/1.1) behind one interface: repository info, object by id/path, paged children,
  `getAllVersions`, content stream (size-capped, hashed while streaming), ACL, change log, parents. What
  a repository lacks degrades (no history → the object, no ACL → no rights, no log → `None`).
- **Connections** (`/connections`): URL, binding, repository, user, password. The password is
  AES-256-GCM-encrypted with `DMS_IMPORT_CREDENTIALS_KEY` and write-only; a test endpoint reads the
  repository's info.
- **The CMIS source** (`cmis_source.py`):
  - a breadth-first walk below a path; documents with every version, oldest first;
  - content downloaded into the run's stage while scanning, so the load and a resume need no
    repository;
  - version series as source id; `cmis:objectTypeId` as legacy type; own properties as fields;
    direct ACEs as rights (`cmis:read/write/all`); creation date, author and check-in comment per
    version.
- **Delta:** by change log since the earlier run's token (taken before its walk), deleted objects
  matched through the versions' object ids; or `cmis_delta: compare`, a full walk compared by checksum.
- **Also:** CLI `dms import connection …`, `start --cmis [--cmis-compare]`; compose/Helm carry
  `DMS_IMPORT_CREDENTIALS_KEY`; the mapping knows the `cmis:` right words.
- **Decided in the build:**
  - **Content is staged at scan time.** Checksums exist before the load, and the load is
    deterministic and resumable without the repository. The cost is disk for the whole content.
  - **`cmis_delta: compare` exists** because a repository's change log can lie. Apache Chemistry's
    InMemory server reports `objectidsonly` but keeps a fixed sample log; a log-based delta there saw
    none of the real changes.
  - **Only direct ACEs** become rights; inherited ones come from the folder's own assignment.
- **Found in the build:**
  - the settings field must be `import_credentials_key`: `DMS_IMPORT_CREDENTIALS_KEY` didn't reach
    `credentials_key` (the same prefix trap as P105-S2's allowed roots);
  - in AtomPub feeds the ACL/history links can be missing, so the client fetches the object's entry;
    and the server refused `onlyBasicPermissions` on the ACL link;
  - version 2+ still read through the xdomea resolver: a CMIS-staged file wasn't found.
- **Tested live** against Apache Chemistry OpenCMIS InMemory 1.1.0 (Tomcat 9, Java 8, Browser Binding
  and AtomPub, both CMIS 1.1) and OG Doc's own cmis-connector (Browser Binding).
- **Open:** no CMIS query; secondary types, relationships and renditions not read; disk for the stage.

## Built in P105-S6 — candidate 1 closed

- **„Importläufe" in migration-console** (1.1.0): the run list with live progress; a form for a new run
  (server path, ZIP, CMIS; mapping; delta; the three modes explained); a run's detail with its actions
  (test or production load, resume, discard, delete, CSV report), the four-eyes wait, discard
  blockers, figures, unmapped lists, xdomea packages and findings; saved mappings as JSON; CMIS
  connections with a write-only password and a test. Gated by `admin.import_management`.
- **„Herkunft" in user-ui:** a read-only panel in the metadata pane for imported documents, with the
  legacy system's values, the xdomea/CMIS details, the run, and the versions' legacy author and date.
- **Search filters by provenance** (search-service): `source_system`, `original_after`,
  `original_before`, as Decision 3 promised.
- **Outbound guard for CMIS** (`outbound.py`), the SSRF pattern of ADR 0182/0229 that Decision 1 named
  and P105-S5 left out:
  - public addresses are allowed; private and loopback addresses only when listed in
    `DMS_CMIS_ALLOWED_NETWORKS`; link-local never;
  - checked when saving and before every use; no redirects.

  It differs from migration-service's guard, which refuses all private addresses: a legacy repository
  usually is internal.
- **permission-service:** `POST /resources` answers with the existing node instead of `500` when the
  structure consumer registered it concurrently. Found by search-service's suite during this session;
  it also hit import-service's registration of folders created a moment before.
- **Skill recipe** `skills/og-doc-admin/recipes/19-import.md` and scenario T17. The skill validates
  first, loads a test run only after a yes, and never approves a production run itself.
- **Live rehearsal** (file share `infra/import-sources/p105s3` with manifest and `rights.csv`, saved
  mapping, four-eyes on), all through the gateway:
  1. validate;
  2. test run (records marked as test, no retention) and „Herkunft" in user-ui;
  3. discard (4 documents, 5 folders, gone);
  4. a production run waiting for approval; self-approval `403`, the second person approved;
  5. loaded: the 2001 Antrag's retention at import + 90 days, as it had run out;
  6. the search filters found the four records, the original-date filter only the 2001 one.

  The console and the panel were screenshotted at 1400 and 390 px; no page scrolls sideways.
- **Found in the build:** `--dms-warn`/`--dms-warn-bg` don't exist in the shared tokens, though admin-ui
  references them. The console uses the accent surfaces instead; admin-ui's reference is an open point.
- **Candidate 1 is closed.** Open, as listed in import-service's doc:
  - Helm volumes;
  - folder types;
  - empty folders;
  - the one-call duplicate window;
  - version 1's comment;
  - the xdomea negotiation messages;
  - CMIS query, secondary types and renditions;
  - the manual `service-user-lookup` grant;
  - a folder picker and a mapping form in the console.
