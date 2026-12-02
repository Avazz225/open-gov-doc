# 0285 — xdomea completion: the full Aussonderung, Abgabe confirmations, a 3.1.0 profile and a conformity statement — scoping

**Status:** accepted (P105-S12, scoping only; the build is P105-S13 to P105-S16)

## Context

Phase 105, candidate 3. P103-S5's tender research named „xdomea completion with a conformity statement"
as demanded by OK-EVA, archive law and NRW/Dataport. The candidate has four parts:
- the Aussonderung 0501/0502/0504–0507, deleting only after the archive confirms;
- the Abgabe confirmations 0402/0403;
- a 3.1.0 profile beside 4.0.0;
- a published matrix of the message groups OG Doc supports.

User decisions this session:
- **Unit: folders are Akten.**
  - A folder whose retention has expired is offered as an `Akte`, its subfolders as `Vorgang`s, its
    documents as `Dokument`s. Circulation folders (cases) are offered as `Vorgang`s.
  - An object type can be marked „nicht anbietungspflichtig".
  - This matches the import (ADR 0283), which reads an `Akte` into a folder.
- **Transport: manual plus an exchange folder.**
  - Packages are downloaded and the archive's answers uploaded in admin-ui or the CLI.
  - Additionally, a watched pair of directories (a mounted share or an SFTP target) exchanges them
    automatically.
  - XTA 2 stays with candidate 12.
- **Procedure: full and simplified, deleting only after 0506.**
  - The full procedure: 0501 offer → 0502 evaluation → 0503 transfer of what the archive keeps → 0506
    import confirmation, and only then deletion.
  - Objects evaluated „vernichten" may be deleted after the evaluation.
  - The simplified procedure (0503 straight away) can be switched on per archive, and still deletes only
    after 0506.
- **Counterpart: an archive simulator.**
  - A small test archive service in a compose profile.
  - It answers 0501 with 0504 and 0502 (configurable evaluation rules), and 0503 with 0507 and 0506.
  - It confirms an Abgabe with 0403 and 0402. Every message is schema-validated.
  - Same role as the TR-ESOR mock middleware (ADR 0279).

## What exists

- **archival-service (`xdomea.py`):**
  - It builds `Aussonderung.Aussonderung.0503` (4.0.0) for closed circulation folders. The package goes
    into OG Doc's **own archive storage target** (`case_archival_transfer`); the case is destroyed later
    (ADR 0235).
  - It builds and reads `Abgabe.Abgabe.0401` (ADR 0127/0128/0142), without 0402/0403.
  - XJustiz 0005005 is not part of this candidate.
- **Documents:** at `archive_after`, a PDF/A copy goes into OG Doc's own archive storage and the live copy
  is dehydrated later. That is long-term storage inside OG Doc (Konzept 5.6), not a transfer to the
  competent archive, and stays as it is.
- **Folders:**
  - `retention_until` exists. At expiry folder-service pseudonymises, force-deletes (possibly four-eyes)
    or trashes and purges, with an entry in the deletion register.
  - **Nothing is offered to an archive first.** That is the archive-law gap (Anbietungspflicht).
- **libs/dms-xdomea (ADR 0283):**
  - the official schemas 3.0.0, 3.1.0 and 4.0.0, validation, an untrusted-XML parser and a reader for
    0401/0503 record trees;
  - both 3.1.0 and 4.0.0 define 0501–0507, 0511–0515 and 0401–0403.
- **The Aktenplan and Bewertungskatalog messages 0511–0515** belong to candidate 9 (Aktenplan import
  and Bewertungsvermerke) and are not built here.

## Decision 1 — The archive partner and its procedure

- **Configuration in archival-service:** `/aussonderung-config`, one competent archive per installation
  in this cut. Gated by `admin.deletion` (the deletion domain), four-eyes optional, audited.
  - The archive's name and identifiers for the message header: the sender authority and the recipient
    archive.
  - xdomea version **4.0.0 (default) or 3.1.0**: every outgoing message is built and validated in that
    version, and incoming messages are read in their own.
  - Procedure: full or simplified.
  - Transport: manual only, or the exchange folder (Decision 4).
  - Collection: on demand, or a schedule (e.g. monthly) that offers everything due.
- **Without an archive configured,** nothing changes: retention expiry deletes as today. Once an archive
  is configured, every retention-expiry deletion of an Akte, a case or a document goes through the
  Aussonderung, unless its type is „nicht anbietungspflichtig".

## Decision 2 — What is offered, and the hold while it runs

- **Akte:**
  - **Which folder:** the topmost folder whose `retention_until` has passed and whose ancestors aren't
    due themselves.
  - **What it contains:** its subfolders become `Vorgang`/`Teilvorgang`, its documents (latest version,
    with the version history the reader already knows) `Dokument`s, and folder references (ADR 0158
    style) are left out.
  - **Excluded:** teamspace roots (`structure_exempt`) and object types marked „nicht
    anbietungspflichtig".
- **Case:** a closed circulation folder becomes a `Vorgang` at its destruction date (`retention_until`)
  instead of being destroyed. Its internal archive copy (ADR 0235) stays as it is.
- **Document** due on its own, outside a due folder: a standalone `Dokument` in the same offer.
- **The hold:**
  - an object in a running Aussonderung gets a **system hold** („Aussonderung läuft"), using the existing
    legal-hold mechanism of folder-service, document-service and case-service, so every deletion path
    (retention loops, trash purge, forced deletion) refuses it;
  - the hold goes when the object is deleted, or when the run is cancelled;
  - the retention loops hand due objects to the Aussonderung instead of deleting them;
  - existing legal holds still win: an object under a legal hold isn't offered.
- **Metadata in 0501:** title, Kennzeichen, dates, retention, the type, and the Aussonderungsart proposal
  from the object type when set. The full proposal per Aktenplan unit comes with candidate 9.

## Decision 3 — The run as a state machine

- **Tables:** `aussonderung` (one run per offer batch) and `aussonderung_item` (one per offered object,
  with its evaluation, import result and deletion state). The same poll-loop idiom and retry/backoff as
  the existing transfers (ADR 0078).
- **Full procedure:**
  - `created` → `offered`: 0501 built and handed out;
  - → `offer_received`: 0504 from the archive;
  - → `evaluated`: 0502 read, with A/V per item; OG Doc answers 0505;
  - **V items:** go into the normal deletion path, with the deletion register noting „vom Archiv als
    nicht archivwürdig bewertet" and the archive's message id;
  - **A items:** packed into 0503 (content plus metadata, the existing package format) → `transferred`;
  - → `transfer_received`: 0507;
  - → `imported`: 0506 per item. Successful items are deleted with the register noting the archive and
    its reference. An item the archive reports as failed keeps its hold and is shown for a retry;
  - → `closed` when every item is deleted or released.
- **Simplified procedure:** `created` → `transferred` (0503 with all items) → `transfer_received` →
  `imported` → `closed`.
- **Never deleted before the archive's answer:** V after 0502, A after 0506. An item the 0502 doesn't
  mention stays on hold and is shown, never silently deleted.
- **Cancel:** an admin may cancel a run before 0503 has gone out. The holds go and the objects return to
  the retention loop's next tick, which hands them to the next run.
- **Events:** `archival.aussonderung.*` (offered, evaluated, transferred, imported, item deleted,
  cancelled) for the audit trail.
- **Matching:** incoming messages are matched by the referenced message id and the objects' xdomea
  UUIDs, which are deterministic per object. A message for an unknown run is refused and kept in a
  „nicht zuordenbar" list.

## Decision 4 — Transport

- **Manual:**
  - admin-ui and the CLI offer every outgoing message as a ZIP to download (0501, 0503 with content,
    0505), and accept the archive's messages (0504, 0502, 0507, 0506) as an upload;
  - every incoming message is validated against its version's schema; an invalid one is refused with the
    schema error.
- **Exchange folder:** `DMS_XDOMEA_EXCHANGE_DIR` with `ausgang/` and `eingang/` (a mounted share or an
  SFTP-synced directory, the operator's choice).
  - archival-service writes outgoing packages atomically, under a temp name and then renamed;
  - it polls `eingang/`, moving processed files to `eingang/verarbeitet/` and refused ones to
    `eingang/fehler/` with a reason file;
  - it follows the import's allow-list rule for server paths.
- **The same channel carries the Abgabe confirmations** (Decision 5).

## Decision 5 — Abgabe confirmations 0402/0403

- **OG Doc sending an Abgabe (0401):**
  - each export is now recorded (`abgabe` table: object, recipient, message id);
  - a 0403 (received) and 0402 (import result) from the recipient, by upload or the exchange folder,
    are matched and shown on the record;
  - nothing is deleted on a 0402. A handoff isn't a disposal; deleting after a confirmed Abgabe stays the
    admin's decision.
- **OG Doc receiving an Abgabe:**
  - after `POST /xdomea/import`, OG Doc builds a 0403 right away and a 0402 with the import result per
    object;
  - both are offered for download and written to the exchange folder when configured;
  - the DMS-to-DMS handoff (ADR 0159) returns them over its own channel.

## Decision 6 — The 3.1.0 profile

- **Builders:** every builder (0401–0403, 0501–0507) takes the version. 4.0.0 and 3.1.0 differ in places
  (header fields, some element names and types); the builders branch where the schemas differ, and every
  output is validated against its version's schema in the tests.
- **Reading:** already version-aware (ADR 0283).
- **3.0.0 isn't built:** it has expired at KoSIT. Reading it stays.

## Decision 7 — The conformity statement

- **A published matrix** (`docs/xdomea-conformity.md`, and `GET /xdomea/conformity` as JSON for buyers'
  tooling): per message (0401–0403, 0501–0507, 0503 in both procedures; XJustiz listed separately), it
  states:
  - sent / received / not supported;
  - the versions;
  - which tests cover it: schema validation of every message OG Doc builds in both versions, reading
    each message type it accepts, and the simulator round trip.
- **A self-declaration, worded as such.** xdomea has no official certification, and OG Doc doesn't claim
  one; same caution as TR-ESOR (ADR 0279). Not supported and stated so: 0511–0515 (candidate 9) and
  XTA transport (candidate 12).

## Decision 8 — The archive simulator

- **Service:** `infra/xdomea-archive-sim` (Python, the `dms-xdomea` lib), compose profile `archive`,
  sharing the exchange folder (as its mirror: OG Doc's `ausgang/` is its input). Test setup only.
- **Rules (a YAML file):**
  - per object, by type name, title pattern or Kennzeichen pattern: A or V;
  - optional failures, e.g. an item reported as not imported.
  - **Answers:** 0504 and 0502 to a 0501; 0507 and 0506 to a 0503; 0403 and 0402 to a 0401.
  - Every answer is built in the version of the message it answers and validated.
- **Archive storage:** it keeps what it received in a directory, so the live check can look inside.

## Sessions

- **P105-S13 — Messages.**
  - `dms-xdomea` builders for 0501–0507 and 0401–0403 in 4.0.0 and 3.1.0, readers for the incoming ones,
    round-trip and schema tests.
  - The Aussonderungsart/Bewertung codes checked against the codelist.
  - The conformity matrix drafted from the tests.
- **P105-S14 — The Aussonderung run.**
  - archival-service `/aussonderung-config`, the run state machine, manual download/upload and the
    exchange folder.
  - Hooks: the „nicht anbietungspflichtig" flag on object types; the system hold in folder-, document- and
    case-service; the retention loops handing due objects over.
  - Deletion after 0502 (V) and 0506 (A) with register notes.
- **P105-S15 — Simulator, Abgabe confirmations, UI.**
  - The archive simulator (profile `archive`).
  - The `abgabe` record with 0402/0403 in both directions.
  - admin-ui page „Aussonderung" (due objects, runs, items, downloads/uploads, the configuration); CLI
    `dms aussonderung …`.
- **P105-S16 — Live rehearsal and close.**
  - A full and a simplified run against the simulator in 4.0.0 and 3.1.0, an Abgabe with confirmations.
  - The conformity statement published; operator docs; skill recipe; full regression. Candidate 3 closed.

## Consequences

- **Archive-law conformity:** with an archive configured, nothing is deleted at retention expiry without
  having been offered, and nothing kept by the archive is deleted before the archive confirms the import.
  This changes the behaviour of the retention loops, but only for installations that configure an
  archive.
- **Deletion register:** it gains the archive's decision and reference as a reason.
- **Builders:** archival-service's builders move into `dms-xdomea`, as validation and reading did in
  P105-S4, so the simulator and the services build the same messages.
- **Not decided here:**
  - several archives per installation (e.g. state and municipal archive by area);
  - the Bewertungskatalog/Aktenplan exchange (candidate 9);
  - XTA (candidate 12);
  - digital signatures on packages (with candidate 11).

## Built in P105-S13 — the messages

- **`dms_xdomea.messages`** (dms-xdomea 1.1.0): one data model for both versions.
  - **The model:** `Envelope` (version, process id, sender, recipient, message id, product) and `Sgo`
    records (Akte, Teilakte, Vorgang, Teilvorgang, Dokument), with metadata, run time, retention,
    Aussonderungsart, evaluation proposal, context flag and file versions.
  - **Builders:**
    - `anbieteverzeichnis` (0501, without files) and `aussonderung` (0503, with files);
    - `bewertungsverzeichnis` (0502), `empfangsbestaetigung` (0403/0504/0505/0507), `importbestaetigung`
      (0402/0506, per object, with Archivkennung) and `abgabe` (0401);
    - each in 4.0.0 or 3.1.0, validated against its version's schema before it is returned.
  - **Shared helpers:** `context_vorgang`, deterministic ids, package file names and the dateiformat
    codelist; the last three moved from archival-service with unchanged values.
- **Reading** (`reader.py`):
  - `read_message` also reads 0501 and every message's header (`Header`: code, process id, message id,
    origin id, created, sender, recipient), and the archive metadata as `Aussonderung.*`;
  - `read_reply` reads the answers 0402/0403/0502/0504–0507: evaluations per object, outcomes per
    object with errors and Archivkennung, and the 4.0.0 overall result.
- **Schema findings, now rules of the builders:**
  - 4.0.0 has no top-level `Dokument` in 0501/0503, while 3.1.0 has one. A single due document goes into
    a context `Vorgang` for its folder (`Kontextobjekt` 1).
  - `Importbestaetigung` is fixed at 1 in 0401 and 0503 (both versions), so the import confirmation is
    always requested. Booleans are written `1`/`0`.
  - **Answers:** a 4.0.0 answer names the message it answers (`UUIDUrsprungsnachricht`, required); a 3.1.0
    answer has only the `ProzessID`, so the run is the process.
  - **Codes:** Aussonderungsart A/B/V is enumerated in both schemas (codelist 1.0). Bewertungsvorschlag
    is enumerated A/V in 3.1.0 (1.0); 4.0.0 refers to the codelist externally and requires its version,
    so 1.0 with A/V. 3.1.0's dateiformat code has no `name` element.
  - **B in a 0502** counts as „not decided" (Decision 3 holds it).
- **The conformity matrix, drafted:**
  - `dms_xdomea.conformity` holds per message the role, versions built and read, the status
    (`produkt`/`bibliothek`/`nicht_unterstuetzt`) and the session that wires it in; `as_dict()` is the
    future JSON;
  - `docs/xdomea-conformity.md` (German, a self-declaration, marked as a draft until P105-S16);
  - `tests/test_conformity.py` keeps matrix, builders and page in step.
- **Checks:**
  - dms-xdomea 37 tests: every message in both versions built, validated and read back, plus the rules
    and the matrix;
  - archival-service 216 and import-service 100 after the move;
  - inside the rebuilt archival-service image, every builder and reader in both versions.

## Built in P105-S14 — the Aussonderung run

- **archival-service** (`aussonderung/`):
  - **Tables:** `aussonderung_config`, `aussonderung` (run = xdomea `ProzessID`), `aussonderung_item` and
    `aussonderung_message` (every message with its file in `DMS_AUSSONDERUNG_WORK_DIR`).
  - **API** under `/aussonderung` (`admin.deletion`): config, due, runs (create, list, detail, advance,
    cancel, release an item), messages (list, download), inbox upload, poll the exchange folder now.
  - **Loop:** the existing archival loop pushes the hand-over switch, reads the exchange folder, offers on
    schedule and advances evaluated/imported runs. While an archive is configured, the case destruction
    tick doesn't run: due cases are offered.
- **The hand-over without a run-time dependency** (refining Decision 2's „retention loops hand due
  objects over"):
  - archival-service writes a switch into folder- and document-service's retention configuration
    (`PUT /aussonderung/mode`, on save and every tick);
  - their loops then skip offerable due objects;
  - if archival-service is down, they keep the last setting and delete nothing that must be offered.
- **The system hold: dedicated endpoints instead of the admin legal-hold API.** folder-/document-service
  `/aussonderung/hold|release` write ordinary legal-hold rows (`set_by="archival-service"`, reason
  „Aussonderung <run>") under the service capability `document.disposal_callback`, so archival-service
  needs no `admin.legal_hold`. Every existing deletion path already refuses held objects.
- **Deletion:** folder-/document-service `/aussonderung/delete` with the triggers
  `aussonderung_destroyed` (V, after 0502) and `aussonderung_archived` (A, after 0506).
  - **Reason in the register:** the archive and, for A, the Archivkennung and the confirming message.
  - **Order:** documents first, then the folders, deepest first, including trashed subfolders.
  - **Documents added after the offer** make the folder deletion refuse (409, shown on the item) rather
    than deleting anything that wasn't offered.
  - **Cases:** destroyed through case-service (its own register entry).
- **object-type-service:** `aussonderung_exempt` and `aussonderung_proposal`; config-service exports and
  imports them.
- **Not built in this session** (S15 as planned): admin-ui, CLI, the simulator, 0402/0403; also four-eyes
  on the configuration.
- **Checks:**
  - **New tests:** archival-service 7 (full run 4.0.0, simplified 3.1.0 with a failed import, unmatched
    answers, exchange folder, cancel, no archive, API); folder-service 5; document-service 5;
    object-type-service 1.
  - **Suites:** archival 223, folder 212, document 521, object-type 149, config 77.
  - **Live, through the gateway:**
    - **Full run in 4.0.0:** an Akte with a Vorgang and two documents plus a single document. The 0501
      held the Akte and a context Vorgang; holds were set on 2 folders and 3 documents.
    - **After 0504 and 0502** (A, V): the V document was deleted, register „nicht archivwürdig". The 0503
      went out with both files, plus 0505.
    - **After 0507 and 0506:** Akte, Vorgang and both documents were deleted, register „An Archiv … übergeben,
      Archivkennung StA 63/2019-12", and the run closed.
    - **Simplified run in 3.1.0 through the exchange folder:** the 0503 appeared in `ausgang/`. A 0506
      dropped into `eingang/` was read (`verarbeitet/`), a broken file went to `fehler/` with its
      reason, and the Akte was deleted.
    - **Retention loop:** a due folder stayed while the archive was on and went to the trash after it
      was switched off. The events reached the audit trail.

## Built in P105-S15 — simulator, Abgabe confirmations, UI and CLI

- **Abgabe confirmations** (archival-service `aussonderung/abgabe.py`, table `abgabe`; Decision 5):
  - **Outgoing:** every 0401 export is recorded (`X-Abgabe-Id`) and its package kept as a message. The
    recipient's 0403 and 0402 arrive through the same inbox and exchange folder as the archive's answers;
    `receive()` routes them by code before the Aussonderung matching.
  - **Matching** by process id and version, in 4.0.0 also by origin message.
  - **Refinement:** exports of one object share the deterministic process id (ADR 0127), so a 3.1.0
    answer without an origin goes to the Abgabe still waiting for it, then to the newest. The live check
    found this, when a 3.1.0 0402 landed on a newer 4.0.0 Abgabe.
  - **Nothing is deleted on a 0402.**
  - **Incoming:** after a successful import OG Doc builds the 0403 and a 0402 (one ok result per
    top-level record) in the incoming version (3.0.0 answered in 3.1.0) and records a `confirmed` Abgabe.
  - **Reading:** `GET /xdomea/abgaben` and `/messages/{id}` under `archival.read`.
- **3.1.0 export** (Decision 6): `POST /xdomea/export/documents|cases/{id}?version=3.1.0` builds the 0401
  with the shared `dms_xdomea.messages.abgabe`; 4.0.0 stays the default and keeps its own builder.
- **Exchange folder fix:** S14 wrote outgoing messages to `ausgang/` whatever the transport. Now only with
  `transport = exchange`.
- **Archive simulator** (Decision 8, `infra/xdomea-archive-sim`, profile `archive`):
  - Python on `dms-xdomea`; it reads `ausgang/` and answers into `eingang/` in the incoming version;
  - received packages are kept;
  - unreadable files go to `ausgang/abgeholt/fehler/` with their reason;
  - **Rules in JSON, not YAML** (no extra dependency in the image): regular expressions on title,
    Kennzeichen or type give A/V/B, a title pattern reports a failure. Only offered objects are
    evaluated, not the 4.0.0 context Vorgang;
  - Archivkennung `SIM-<n>`.
- **admin-ui** „Aussonderung an das Archiv" (Compliance, `admin.deletion`): configuration, due list with
  selection, runs with objects, release, next step, cancel, message downloads, answer upload, „read the
  exchange folder now", unmatched answers, Abgaben (with `archival.read`).
- **CLI:** `dms aussonderung config show|set, due, runs, show, create [--select kind:id], advance, cancel,
  release, messages, download, upload, poll`; `dms abgabe export|list|download`.
- **Not built:** four-eyes on the configuration; the header sender of the general export is still „DMS"
  in both versions (ADR 0127). Naming it after the configured authority is left for S16.
- **Checks:**
  - **New tests:** archival-service 4 (export in 3.1.0, confirmations both versions, own confirmations
    incl. 3.0.0, repeated exports); simulator 7; admin-ui 6; CLI 4.
  - **Suites:** archival 227, dms-xdomea 37, admin-ui vitest 479, CLI 392; tsc, eslint, ruff green.
  - **Live, through the gateway with the simulator:**
    - **Full run in 4.0.0:** an Akte and a folder „V: …" were offered; the simulator answered 0504/0502
      (A, V). The V folder was deleted and the 0503 went out with 0505. After 0507/0506 the Akte was
      deleted with Archivkennung SIM-1 and the run closed: 0501, 0504, 0502, 0505, 0503, 0507, 0506.
    - **Simplified run in 3.1.0:** one folder imported (SIM-2) and deleted; a folder „FEHLER: …" came back
      `import_failed` („Format nicht lesbar") and stayed on hold until released.
    - **Abgaben of one document in 3.1.0 and 4.0.0:** each got its own 0403/0402 from the simulator, both
      `imported`, after the matching refinement.
    - **Import of a 4.0.0 Abgabe:** OG Doc's own 0403/0402 were recorded.
    - No unmatched answers.
    - **The page** at 1400 and 390 px without horizontal scroll.

## Built in P105-S16 — live rehearsal, conformity statement, candidate 3 closed

- **Conformity statement final** (Decision 7):
  - `docs/xdomea-conformity.md` is no longer a draft;
  - `GET /xdomea/conformity` in archival-service returns the matrix with product and version, for any
    signed-in caller (no installation data in it); CLI `dms xdomea conformity`;
  - every message 0401–0403 and 0501–0507 is „Produkt" in both versions; 0511–0515 and XTA are stated as
    not supported. It remains a self-declaration.
- **Sender decided** (open since S15):
  - an Abgabe names the own authority from the Aussonderung configuration, else „OG Doc", in 4.0.0 and
    3.1.0;
  - the product attributes of the older builders (`xdomea.py`, the XJustiz product information) say
    „OG Doc" instead of „DMS".
  The Aussonderung messages already used the configured names.
- **Operator guide** `docs/operations/xdomea-aussonderung.md`: what the operator provides (work directory
  to back up, exchange folder), setup, a run step by step, answers that fit nothing, Abgabe,
  troubleshooting, the test archive.
- **Admin skill:** recipe 21 „Aussonderung und Abgabe", the SKILL.md row, scenario T19 (offer after a yes;
  „xdomea-zertifiziert?" answered as a self-declaration).
- **Live rehearsal**, through the gateway with the CLI as an operator, against the simulator over the
  exchange folder:
  - **Every run** held an Akte with a Vorgang and documents, and a single due document from a folder
    that wasn't due (in 4.0.0 inside a context Vorgang).
  - **Full, 4.0.0:** A, V and B.
    - V was deleted after 0502.
    - Akte and document were deleted after 0506 (SIM-1, SIM-2).
    - B stayed on hold until released, then the run closed.
  - **Full, 3.1.0:** A and V; the run closed by itself.
  - **Simplified, 4.0.0 and 3.1.0:** imported objects were deleted; „FEHLER: …" came back
    „Format nicht lesbar", stayed on hold and was released.
  - **Result:**
    - the deletion register holds the archive's decision and reference (`aussonderung_destroyed`/
      `_archived`);
    - no holds were left;
    - no answer was unmatched.
  - **Abgaben of one document in 4.0.0 and 3.1.0** (`dms abgabe export`): both were confirmed by the
    simulator's 0403/0402.
  - **Import of the 3.1.0 package:** OG Doc's own 0403/0402, with the configured authority as partner.
  - `dms xdomea conformity` showed the matrix.
  - **Not rehearsed live:** circulation folders in a run (they need a workflow-backed case; covered by
    S14's tests).
- **Checks:**
  - **New tests:** archival-service 2 (sender in both versions, conformity endpoint), CLI 1.
  - **Suites:** archival 229, CLI 393 (with the skill checks), dms-xdomea 37.
  - **Full regression:** 33 services, 3,801 tests green, ruff green; libraries and tools dms-xdomea 37, CLI 393, admin-ui vitest 479. The debris cleanup removed the usual test leftovers.
- **Candidate 3 (xdomea completion with a conformity statement) is closed.** Still open, as decided:
  several archives per installation, 0511–0515 (candidate 9), XTA (candidate 12), package signatures
  (candidate 11), four-eyes on the Aussonderung configuration.
