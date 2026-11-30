# 0279 — Evidence-preserving long-term storage (BSI TR-ESOR): OG Doc as the application, a certified middleware behind it — scoping

**Status:** accepted (P103-S3, scoping only; the build is Phase 104)
**Context:** P103-S3 was to scope one of three connectors: an ERP/finance connector, SAP ArchiveLink or
TR-ESOR.

User decisions this session:
- **TR-ESOR.** The concept names it as the reference for trustworthy long-term storage (Konzept 5.1),
  OG Doc's target is public administration, and the eGov package, XDOMEA and XJustiz already point
  there.
- **OG Doc as a TR-ESOR-conformant application** (German: *Fachanwendung*) that hands documents to a
  certified TR-ESOR middleware and keeps its evidence. Certification is the middleware product's
  business; OG Doc doesn't produce evidence records itself.

## What TR-ESOR is, and what exists

- **The guideline:** BSI TR-03125 „Beweiswerterhaltung kryptographisch signierter Dokumente", current
  version 1.3 (annexes of 2023/2024; the German text is authoritative). A middleware takes archive
  information packages, keeps their integrity provable for decades and renews the cryptography in
  time:
  - **ArchiSafe** (M.1): the entry point and its rules;
  - **crypto module** (M.2): signatures, timestamps, verification;
  - **ArchiSig** (M.3): hash trees and evidence records per RFC 4998 (ASN.1) / RFC 6283 (XML), renewed
    before algorithms weaken;
  - **storage** below it.
- **The application talks to the middleware over S.4** (annex TR-ESOR-E; SOAP, schema namespace
  `http://www.bsi.bund.de/tr-esor/api/1.3`). Version 1.3 also accepts ETSI TS 119 512 (the European
  preservation protocol) as the upper interface; the BSI publishes a transformer between the two.
- **Operations of S.4 1.3** (from the official `tr-esor-interfaces-v1.3.xsd`):

  | Operation | Purpose |
  |---|---|
  | `ArchiveSubmissionRequest` | hand over an XAIP; the answer is the archive object id (AOID) |
  | `ArchiveUpdateRequest` | add a version as a delta package (DXAIP) |
  | `ArchiveRetrievalRequest` | fetch the XAIP (all or some versions) |
  | `ArchiveEvidenceRequest` | fetch the evidence records for an AOID/versions |
  | `ArchiveDataRequest` | fetch parts of an archived package |
  | `ArchiveDeletionRequest` | delete after the retention period, with a reason |
  | `ArchiveTraceRequest`, `RetrieveInfoRequest` | log of an object; profiles and status of the middleware |
  | `Verify` | check a package, signature or evidence record |
- **The package, XAIP** (annex TR-ESOR-F, `tr-esor-xaip-v1.3.xsd`):
  - `packageHeader`: AOID, package info, version manifest;
  - `metaDataSection`: metadata, e.g. XDOMEA or PREMIS; TR-ESOR profiles XBARCH/XDOMEA/PREMIS;
  - `dataObjectsSection`: the content, inline as base64 with a checksum;
  - `credentialsSection`: signatures, certificates, revocation values, evidence records, verification
    reports.

  The logical variant LXAIP refers to content by link instead of carrying it.
- **Open material from the BSI** (GitHub `de-bund-bsi-tr-esor`, Apache 2.0):
  - the S.4/XAIP/ERS schemas of 1.3 and the ETSI TS 119 512 schemas;
  - an (L)XAIP and signature validator;
  - an evidence record verification tool (ERVerifyTool);
  - the conformance testbed TR-ESOR-C.2;
  - the ETSI transformer.

  No free middleware exists: certified products are commercial.
- **In OG Doc today:**
  - archival-service carries the long-term life of records (archive copies, XDOMEA disposal to an
    archive, XDOMEA/XJustiz exchange, a key store), with `lxml` and vendored schemas validated offline
    (ADR 0184's resolver);
  - signature-service validates signatures and keeps verification reports;
  - rendering-service makes PDF/A;
  - documents have retention, legal hold and dehydration/rehydration (archived content moved out and
    fetched back).

## Decision 1 — In archival-service, behind a backend interface

- **The home:** a `preservation` module in archival-service. It owns the long-term lifecycle,
  speaks XDOMEA (which the XAIP metadata reuses) and has the schema discipline. It is not a new
  service.
- **The interface:** `PreservationBackend` (`submit`, `update`, `retrieve`, `evidence`, `delete`,
  `verify`, `info`), like mail-connector's `MailboxBackend`:
  - `TrEsorS4Backend`: S.4 1.3 over SOAP, built with `lxml` + `httpx`, without a SOAP framework; the
    few operations don't justify `zeep`;
  - an `Etsi119512Backend` can follow if an installation needs it, though every certified middleware
    speaks S.4;
  - a mock backend for tests.
- **Transport:** HTTPS with a client certificate (mutual TLS), as middleware deployments expect. The
  endpoint, profile, certificate and timeouts come from admin settings; the secrets go into the
  existing encrypted settings pattern. `RetrieveInfo` serves as the connection test.

## Decision 2 — What is preserved, when

- **Per object type:** a setting `preservation` with the values `off` (default), `on_registration`,
  `on_close` (the type's status transition to closed) and `manual`. With it, e.g. the eGov package's
  „Akte" or P103-S2's „Eingangsrechnung" are preserved without anyone clicking. A user with the right
  `preservation.submit` can submit single documents.
- **Unit:** one XAIP per document, one version per document version. New versions are added with
  `ArchiveUpdateRequest` (DXAIP), so the middleware keeps the version chain.
- **Content of the XAIP:**
  - the version's file as a data object (with its SHA-256);
  - the PDF/A rendition as a second data object, linked by `relatedObjects`/`transformInfo`, where
    one exists;
  - the metadata (title, type, attributes, reference number, retention, creator, dates) as XDOMEA 4
    in `xmlMetaData` (reusing `xdomea.py`), plus a short PREMIS/DC record;
  - detached signatures (derived `signature` documents) and signature-service's verification reports
    in the `credentialsSection`.

  Inline XAIP up to a size limit (e.g. 100 MB); LXAIP for larger files is a later step.
- **Validated before sending:** each package is checked against the vendored 1.3 schemas, offline.
  An invalid package never goes out, and the error says which element failed.

## Decision 3 — Evidence, deletion, retrieval

- **Record:** `preservation_record` (archival-service): document, version, AOID, middleware version
  id, state (`pending`, `submitted`, `preserved`, `failed`, `deleted`), retries, last evidence and
  last check.
- **Evidence:**
  - fetched with `ArchiveEvidenceRequest` after submission and on demand;
  - stored as an object in storage-service and checked with the middleware's `Verify`;
  - shown in user-ui: „Beweiswerterhaltend archiviert seit …", AOID, check result, evidence record
    to download;
  - added to the court and XDOMEA exports as proof.
- **Deletion:** when retention ends, OG Doc's deletion path also sends `ArchiveDeletionRequest` with
  the reason from the deletion register. A legal hold blocks it, as it blocks deletion in OG Doc. The
  deletion register notes the middleware's answer.
- **Retrieval:** if OG Doc's own copy is gone (dehydrated, or a storage loss), rehydration can fetch the
  version from the middleware (`ArchiveRetrievalRequest`) and compare the checksum. By default OG Doc
  keeps its own copy. Whether a type may drop it after preservation is decided in the build (P104-S2).
- **Failures:** submissions are retried with the archival-service's existing backoff (ADR 0078). A
  monitoring sensor counts failed and overdue submissions, and the default monitoring package gets a
  rule. Events `archival.preservation.*` go into the audit trail.

## Decision 4 — How it is tested without a middleware

- **A mock S.4 server** in the tests, built on the official schemas. It validates every incoming
  request against them, keeps packages, hands out AOIDs, accepts updates and deletions, and returns
  evidence records. These are fixtures, not real hash trees: a real evidence record needs a real
  middleware with a timestamp service.
- **Real packages through the BSI's AIP validator** (Java, run as a container in the live check): an
  outside check that OG Doc's XAIPs are what TR-ESOR expects.
- **Not here:** a certified middleware. The live check of submission, evidence and renewal against a
  real product is environment-blocked; a test installation of a commercial middleware (or its
  manufacturer's test endpoint) would close it.
- **Vendored:** the official 1.3 schemas (Apache 2.0, BSI GitHub) go into
  `archival_service/tresor_schema/`, with the licence and their source noted.

## Build plan (Phase 104)

- **P104-S1 — The connection:**
  - `PreservationBackend`, `TrEsorS4Backend` (submission, retrieval, evidence, info, verify), the XAIP
    builder and the vendored schemas with offline validation;
  - `preservation_record`;
  - admin settings with mutual TLS and the connection test; manual submission of a document by API;
  - the mock S.4 server and the tests.
- **P104-S2 — The lifecycle:**
  - the object-type setting (`on_registration`, `on_close`, `manual`) and new versions by DXAIP;
  - signatures and verification reports in the package;
  - deletion with retention, legal hold and the deletion register;
  - retries, sensor, monitoring rule, events;
  - admin-ui (settings, per-type option, overview of submissions), CLI.
- **P104-S3 — The evidence:**
  - fetching, storing and verifying evidence records; the user-ui panel and download;
  - evidence in the exports; retrieval for rehydration;
  - skill recipe;
  - live check with the mock and the BSI validator container, and the documentation;
  - phase close with regression.

## Consequences

- **What OG Doc can claim:** OG Doc becomes able to work with any certified TR-ESOR middleware. It does
  not become TR-ESOR-certified itself, and the documentation must say so.
- **What a deployment needs:** a middleware and its operation (licence, storage, timestamp service);
  without them, preservation stays off.
- **Not covered:**
  - OG Doc producing its own evidence records (the user decided against it);
  - TR-ESOR conformance testing of OG Doc against TR-ESOR-C.2 (that tests middlewares);
  - SAP ArchiveLink and an ERP connector (not chosen; candidates for a later round, depending on the
    tender research in P103-S5).

## Built in P104-S1 — the connection

- **Where:** archival-service 1.1.0, module `preservation/` (see
  [archival-service.md](../services/archival-service.md), "Evidence-Preserving Storage").
- **Interface and client:** `PreservationBackend` and `TrEsorS4Backend` with all seven operations,
  following the official S.4 1.3 WSDL binding (SOAP 1.1, document/literal,
  `SOAPAction: "http://www.bsi.bund.de/tr-esor/<Operation>"`).
  - Every request is validated before sending; an invalid one never leaves OG Doc.
  - Faults and non-success results are not retryable; transport errors and 5xx are.
  - A negative Verify is an answer, not an error.
- **Schemas:** the 28 files `tr-esor-interfaces-v1.3.xsd` loads are vendored in `tresor_schema/` (BSI
  GitHub, Apache 2.0, licence and source in its README).
  - Three absolute imports in the dependencies are mapped to the vendored copies; the parser never uses
    the network.
- **The XAIP**, as decided above:
  - the file and the PDF/A view (`relatedObjects`, `transformInfo` `urn:og-doc:transform:pdfa`), each
    with its SHA-256;
  - three metadata records (`XDOMEA` 0401 message, `DC`, `OGDOC` attributes).
  - Decided in the build: a short PREMIS record gave no information beyond Dublin Core plus the XAIP
    header, so Dublin Core took its place. The attributes went into OG Doc's own record, because
    neither standard has a field for them.
  - `xdomea.py`'s document builder gained optional `Betreff`/`Kennzeichen`/`Typ`; the existing exports
    are unchanged.
- **Settings:**
  - the client key is encrypted with the archive key store's key (`DMS_ARCHIVE_ENCRYPTION_KEY`), so
    no new secret is needed;
  - an own CA replaces the system trust store;
  - the connection test also checks that the configured profile is offered.
- **Submission:** manual, by API (`preservation.submit` plus read access to the document), synchronous,
  one record per version.
  - A failed version can be submitted again on the same record; automatic retries come in P104-S2.
  - The record state stays `submitted`, because `preserved` needs a verified evidence record (P104-S3).
- **Rights:** the seeded role `domain-admin-preservation` with `admin.preservation` and
  `preservation.submit` (permission-service 1.1.0).
- **Mock middleware:** `preservation/mock_s4.py`, a FastAPI app. It validates requests and its own
  responses against the schemas, checks the `SOAPAction`, and serves fixture evidence records.
- **Verified live** through the gateway against the mock inside the archival-service container:
  - a real text document went in with its PDF/A view and came back schema-valid with matching hashes;
  - evidence was fetched and verified;
  - **mutual TLS:** without a client certificate the middleware refuses; with it the connection test
    passes; without the own CA the server certificate is rejected;
  - the client key is stored encrypted.
- **Still open:** the BSI AIP validator (P104-S3) and a real certified middleware (environment-blocked).

## Built in P104-S2 — the lifecycle

**User decisions this session:**
- **OG Doc always keeps its own copy.** No type may drop it after preservation; the middleware holds the
  evidence-preserving second copy. P104-S3's retrieval is an emergency route, not a dehydration
  target.
- **The middleware deletes automatically** when OG Doc deletes for good, without an approval step.

**How the triggers came to be:**
- **Events, not polling:** archival-service now consumes `document.>` and `case.>` (durable
  `archival-service-preservation`, `deliver_new`, so a first start does not replay history). It keeps
  only:
  - `document.registered` → `on_registration`;
  - `case.closed` → `on_close`, the snapshot versions of the case's active references;
  - `document.version.created` → the next version of a document already in preservation, whatever
    started it;
  - `document.force_deleted`/`trash_purged`/`records_quarantine.auto_deleted` → deletion.
- **`on_close`:** documents have no status of their own; the only real "closed" transition in OG Doc
  is the case's (`case.closed`). So `on_close` means "a case that references the document closes".
- **The work happens elsewhere:** events only queue records. A preservation loop (60 s, paused in
  maintenance mode) and the manual submission send them. A slow middleware never holds up the event
  consumer, and the backoff of ADR 0078 applies (8 attempts, then given up and shown).
- **While off:** submissions are not queued and are not caught up later. Deletions are always
  recorded.

**Versions and packages:**
- A document's versions go strictly in order: the first sent becomes the XAIP with the AOID, each later
  one a DXAIP (`updateSection/prevVersion`, the AOID in the header).
- A version older than one already sent is cancelled.
- `packageID` is now per version (`OGDoc-<id>-V<n>`), because it is an `xs:ID` inside each package.
- **The credentials section:**
  - detached signatures as `dss:SignatureObject/Base64Signature` (CMS);
  - signature-service's ETSI validation reports base64 in `og:validationReport`, so the package's
    validity doesn't depend on the report's own schema;
  - OG Doc's signatures as `og:signature` attributes.

  All of them are protected objects pointing at the file. They are collected best effort: a teamspace
  document that signature-service won't show to `system:archival-service` is preserved without them.

**Deletion:**
- One `ArchiveDeletionRequest` per archive object, with `ReasonOfDeletion`: the event's actor, OG Doc's
  trigger and reason.
- Legal hold needs no check of its own: it already blocks OG Doc's deletion, so no event comes.
- **The deletion register** gains `preservation_note`, written through
  `PUT /deletion-register/{id}/preservation-note` (`document.disposal_callback`). It records success
  and refusal alike.
- **A refusal** (e.g. before the retention date in the package) is not retried by itself; an admin
  decides.

**Operations:**
- **Sensors:** `archival.preservation.records{state}` (plus `failed_final`) and
  `archival.preservation.overdue` (24 h); monitoring-defaults 1.5.0 warns on both.
- **Events:** `archival.preservation.submitted|failed|deleted|config_changed`. The last carries field
  names only, never key material.
- **Surfaces:** admin-ui page „Beweiswerterhaltung", the mode in the object-type editor, and
  `dms preservation config|set|test|submit|records|retry`.

**Verified live** through the gateway against the mock in the container:
- a type with `on_registration`;
- a draft registered → V1 as XAIP by the loop (42 s);
- a check-in → V2 as DXAIP of the same AOID;
- trash and purge → `ArchiveDeletionRequest`, records `deleted`, the note in the deletion register;
- four audit events;
- sensors on `/metrics`;
- admin-ui at 1400 and 390 px; the CLI.

`on_close` is covered by tests only (a live case close needs a completed process).

## Built in P104-S3 — the evidence; Phase 104 closed

**The check:**
- **Combined check:** evidence fetch, retrieval and Verify are one check, run by the preservation tick.
  - **When:** right after a submission, then every `evidence_check_days` (default 90, admin setting).
  - **Steps:** `ArchiveEvidenceRequest` for the archive object; `ArchiveRetrievalRequest` per version, with
    the file compared to the SHA-256 recorded at submission; `Verify` of the record against that package.
  - **Outcome:** only all three passing makes a record `preserved`. "No record yet" is normal for a
    middleware that timestamps in batches and comes back in an hour. A failed check is a finding: it is
    shown, counted by the sensor (`verify_failed`), raises the monitoring rule „Beweisnachweis ungültig"
    and is checked again a day later; the state is not changed back.
- **A savepoint:** the check runs in one, so its failure never undoes submissions the middleware has
  already accepted (found when the first implementation rolled back a whole tick).

**Decided in the build:**
- **Storage:** evidence records live in archival-service's own table `preservation_evidence`, not in
  storage-service as scoped above.
  - **Why:** they are kilobytes, belong to one record, and go with it.
  - **Renewals:** a renewed record (new bytes) is a new row, so renewals are visible; the same bytes only
    update the check. The middleware's verification report is kept with it.
- **The mock retrieval:** retrieving a later version from the mock returns that version's delta as an
  XAIP, because the response schema allows only an XAIP. A real middleware returns the merged package;
  OG Doc only relies on the version's own objects.

**Surfaces:**
- **user-ui:** panel „Beweiswerterhaltung (TR-ESOR)": since when, the AOID, the last check, and the
  evidence record to download; „Jetzt prüfen" and the submission with `preservation.submit`.
- **admin-ui:** the check interval and the check results.
- **CLI:** `check`, `evidence`, `restore`.
- **Skill:** recipe 18, which never claims OG Doc is TR-ESOR-certified.
- **Exports:** XDOMEA and XJustiz exports (document and case) carry `beweiswerterhaltung/<doc>_V<n>.ers`
  and a JSON note per preserved version.

**Restoring:**
- `POST /preservation/records/{id}/restore` writes the middleware's checked copy back when OG Doc's own
  copy is missing or damaged; `409` while it is intact.
- The archive retrieval falls back to the middleware when the archive copy is unreadable.
- OG Doc keeps its own copy, so these are recovery paths.

**The BSI AIP validator:**
- **Setup:** built from source (Maven, Java 21) and run as a container against live packages.
- **Live V1 and V2:** schema-conform, every data and metadata checksum valid. The PDF/A `transformInfo` is
  "indetermined" (profiles not evaluated).
- **Packages with credentials:** structure valid. The signature check is skipped without an eCard
  verification service (environment-blocked).

**Verified live** through the gateway against the mock:
- registration → V1 submitted and checked by the loop (15 s, „gültig, Fassung unverändert");
- download (`.ers`), history, check now;
- V2 by DXAIP, preserved;
- XDOMEA and XJustiz exports with `beweiswerterhaltung/`;
- OG Doc's live copy of V2 overwritten → restore → the content matches; a second restore `409`;
- audit events `verified`/`restored`;
- user-ui panel at 1400/390 px, admin-ui.

**Phase 104 is closed.** OG Doc works as a TR-ESOR application with any certified middleware speaking S.4
1.3. Open, as listed in archival-service's Open Points:
- a real middleware;
- LXAIP;
- a backfill for types switched on later;
- `on_close` live.
