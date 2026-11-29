# 0274 — Audit-trail retention: classes, signed monthly segments, restore on demand

**Status:** accepted (P101-S2 scoping; P101-S3a segments, verification, fixes; P101-S3b classes, expiry, restore, readers)
**Context:**
- **Concept:**
  - 5.1: GoBD (completeness, immutability), TR-ESOR as the reference;
  - 5.2a: deletion reasons are kept "dauerhaft" in the audit trail;
  - 5.3: hash chain, exportable for audits;
  - 5.4b: forensic trace "lückenlos", from a chosen date;
  - 5.5: session tracking has its own 7-day retention, already built separately in auth-service.
  The concept names **no** audit retention period.
- **Today:** `audit.audit_event` only grows. It has no pruning (ADR 0108 says so explicitly).
- **Dev stack, measured 2026-11-28:**
  - 1,759,958 events from 2 months take 1,081 MB, of which only about 130 MB is payload; the rest is
    row overhead and indexes.
  - By family: document 885 k, folder 273 k, workflow 224 k, virus_scan 142 k, rendering 90 k,
    permission 60 k, case 58 k, and the rest under 10 k each.
  - At least 277 k of them come from test runs (actors `alice`/`bob`/`*test*`), since tests publish into
    the shared NATS.

User decisions this session:
- three retention classes;
- **6 months** in the live table;
- older months are read by **restoring them on demand**.

## Findings that shape the design

- **All readers go through `GET /events`.** Nothing reads the `audit` schema directly; only `svc_audit`
  owns it. The readers:
  - reporting-service: forensic trace, user-activity report, scheduled reports;
  - query-service: query console, and the CLI `dms query events`;
  - document-service: export history in the PDF appendix, ADR 0108.
  So offloading needs one place to change, `GET /events`, plus a coverage notice in the readers.
- **Full history is expected** by:
  - the forensic trace without a date ("everyone who ever touched document Y");
  - the export history (every export of a document since its creation);
  - `verify` (from genesis).
- **`verify_chain` loads every row into memory at once** (1.76 M today). It needs to stream regardless
  of retention.
- **`append_event` reads the chain head without a lock.** Two consumers writing at the same time could
  fork the chain. Helm runs one replica, but nothing enforces it.
- **`subject`, `actor` and `occurred_at` have no index.** Every forensic trace and query-console request
  scans the table. ADR 0108's statement that `subject` is indexed is wrong.
- **Security:** `audit.read` is in the role "everyone". Any logged-in user can read the **entire**
  audit trail directly at `/api/audit-service/events`, bypassing the row filters that the forensic trace
  and query console apply. reporting-service and query-service forward the user's principal, and
  that is why "everyone" holds the right.
- **Bug:** document-service's audit client sends no `X-DMS-Principal`, so audit-service answers 401
  and the fail-open client returns `[]`. **Every PDF export carries an empty export history**, and its
  tests don't check the content.

## Decision 1 — Three retention classes, by event type

| Class | Default | Floor | Examples (longest prefix wins) |
|---|---|---|---|
| **permanent** | never deleted | — | `*.force_deleted`, `case.destroyed`, `*.trash_purged`, `*.deleted` with a reason, `*.legal_hold.*`, `*.retention.*`, `permission.role*`, `permission.approval.*`, `permission.maintenance_mode.*`, `auth.superuser.*`, `auth.ad_group*`, `audit.*` (the trail's own events) |
| **standard** | 10 years | 6 years | `document.*`, `folder.*`, `case.*`, `workflow.*`, `signature.*`, `archival.*`, `mail_connector.*`, `teamspace.*`, `auth.*`, `reporting.forensic_trace.*`, `query.*`, `license.*`, `monitoring.vulnerability.*`, `monitoring.dead_letter.*` |
| **operational** | 2 years | 6 months | `virus_scan.*`, `rendering.*`, `ocr.*`, `registry.*`, `monitoring.*` (others), `notification.*`, `search.*`, `favorite.*`, `orchestration.*` |

- **Configurable:** the mapping and periods are an audit-service setting (DB, admin UI/CLI, config
  export), adjustable per installation but **never below the floor**. An unknown event type falls into
  **standard**.
- **Legal hold wins:** an event whose subject is under an active legal hold isn't expired.
  audit-service derives the active holds from its own stream (`*.legal_hold.set` without a later
  `.released`).
- **Session tracking (5.5)** isn't part of this; it stays in auth-service with its own 7 days.

## Decision 2 — Closed months leave the live table as signed segments

- **When:** a month leaves once it is older than the live window (**6 months**, configurable, at least
  3). The job runs daily under an advisory lock, as in ADR 0273.
- **Segment:** one per month (by `recorded_at`, so contiguous in `id`), `jsonl.gz`, all events of the
  month in `id` order, exactly as stored (every field that enters the hash, plus `prev_hash`/`hash`).
- **Manifest:**
  - segment number, month, `id` range, count, `prev_hash` of the first event and `hash` of the last;
  - the cutover ids (actor/on_behalf_of fields), so the hashes can be recomputed;
  - SHA-256 of the file;
  - the **hash of the previous manifest** (a manifest chain: a missing segment is noticed);
  - counts per class.
- **Timestamp:** an RFC 3161 token over the manifest hash, from signature-service's internal TSA
  (or the configured external one). This needs a new service-only endpoint `POST /timestamps` (caller
  audit-service). Token renewal before algorithm expiry reuses signature-service's re-timestamping
  (TR-ESOR's evidence-record idea).
- **Storage:** through storage-service on the **archive targets** (`role=archive`), with `retain_until`
  set to the segment's longest retention and **Object Lock in governance mode** where the target
  supports it (5.1/5.2a: authorized redaction stays possible). audit-service becomes a trusted storage
  caller.
- **Order:**
  1. write segment and manifest;
  2. read both back and compare the SHA-256;
  3. timestamp;
  4. record the segment in `audit.audit_segment` (number, month, id range, anchors, keys, status);
  5. only then delete the rows, in batches.
  Postgres reuses the freed space (VACUUM). Partitioning was considered and left out: `event_id`/`hash`
  would only be unique per partition, and dropping a partition saves little at these volumes.
- **Stays live as a copy (pinned):** **permanent** events and `document.exported`. Both are low-volume
  and high-value: who changed rights or deleted what with which reason, and the export history of ADR
  0108. They go into the segment too, which stays complete, and remain in the live table.

## Decision 3 — Expiry rewrites a segment, the chain stays verifiable

When a class's period ends for events in a segment, a successor version of the segment replaces those
events with **stubs**: `id`, `event_id`, `event_type`, `occurred_at`, `prev_hash`, `hash` and
`redacted: {class, reason}`. Payload, actor and subject are gone.
- The chain stays linked: every stub still names its `prev_hash`/`hash`. What was removed, and why, is
  visible.
- The new version gets its own manifest (pointing at the previous one) and timestamp. The old version is
  then deleted (governance bypass for audit-service). The redaction is recorded as `audit.segment.redacted`
  (permanent class).
- Legal holds (Decision 1) are respected per event.

## Decision 4 — Verification that scales

- **Live:** from the anchor (the `hash` of the newest segment), streamed in batches.
  - A daily run continues from a stored checkpoint (last verified `id` and `hash`). A full live run stays
    available on demand.
  - Sensors `audit.chain.ok` (0/1) and `audit.chain.verified_age_hours`, with a default rule
    („Audit-Kette gebrochen", error).
- **Full (`verify?scope=all`, asynchronous):**
  - the manifest chain from segment 1;
  - per segment: the file hash, the timestamp and the inner chain (recomputed for full events, linkage
    only for stubs);
  - the junction of the last segment to the live table.
- **The chain head is written under a lock** (the advisory lock in `append_event`), so even several
  consumers can't fork it.

## Decision 5 — Reading offloaded months: restore on demand

- **Key index per segment:** the distinct `actor`, `on_behalf_of`, `subject` and `event_type` values per
  segment (`audit.audit_segment_key`). It is small: one row per distinct value and month, not per
  event.
- **`GET /events` returns coverage:** live since, restored months, and archived months that contain
  the filter's actor or subject (from the key index). It also includes restored rows, marked
  `archived: true`.
- **Restore:** `POST /archive/restores {month}` (`audit.archive`, asynchronous). It loads the segment,
  checks its hash, timestamp and inner chain, and fills `audit.audit_event_restored` for **30 days**
  (configurable, extendable). The restore is audited.
- **Readers:**
  - forensic trace, query console and reports show the coverage ("enthält nur … ab …; Treffer auch in
    2026-03, 2026-05 – zurückholen") and a link to the restore;
  - the export history reads the pinned `document.exported` and is always complete.

## Decision 6 — Fixed alongside (S3a)

- **`audit.read` leaves "everyone":**
  - reporting-service, query-service and document-service call audit-service with their **service
    principal** (they filter rows themselves);
  - a new role `domain-admin-audit` (`audit.read`, `audit.archive`, `audit.retention`) covers direct
    access;
  - the role seeding removes the right from "everyone" idempotently.
- **document-service sends its principal:** the export history works again, with a test that checks
  the content.
- **Indexes:** `(subject, id)`, `(actor, id)`, `(occurred_at)`.

## Consequences

- **What leaves the live table:** every event older than 6 months, except the pinned ones. The live table
  stays at about 6 months of volume plus the pinned events.
- **Not every reader can see everything at once:** for older periods a forensic trace needs one
  restore step. That is the price of the small live table (user decision); the key index says which
  months are worth it.
- **Dev data:** the first run would offload nearly everything except the last 6 months. Since the dev
  data is only 2 months old, S3 tests with a shortened window (configurable, minimum 3 months; tests use
  a setting that allows days).
- **Plan:** the build is split in two:
  - **S3a:** segments, manifest, timestamp, offloading job, streaming verify, sensors, chain-head lock,
    and the fixes of Decision 6;
  - **S3b:** classes and expiry with redaction, key index, restore, coverage in the readers, CLI and
    admin UI.

## Built in P101-S3a

- **signature-service:** `POST /timestamps` and `/timestamps/verify` (RFC 3161 over a SHA-256 from the
  internal TSA). Only `audit-service` may call them.
- **audit-service:**
  - `archive.py`: offloading under an advisory lock, resumable (`stored` → `offloaded`), at most 100,000
    rows per segment;
  - `segments.py`: `jsonl.gz` without a header timestamp, so the same rows always give the same SHA-256,
    and the manifest;
  - `retention.py`: the classes, used here only for pinning;
  - `clients.py`;
  - `verify_live` streams from the anchor or the checkpoint; `POST /verify-runs` (`all`/`live`) runs in
    the background; `GET /archive`; `POST /archive/run` (`audit.archive`);
  - sensors `audit.chain.ok`, `audit.chain.verified_age_hours`, `audit.archive.segments`;
  - a lock on the chain head; indexes on subject, actor and occurred_at.
- **Plan details settled in code:**
  - **Ids may have gaps:** a sequence skips values after a rollback. Ids only have to increase;
    completeness is proven by the hash links.
  - **Verification modes:** the incremental check is synchronous and fast. The whole live table (40 s
    for 1.7 M rows) runs in the background, since a gateway request gives up after 30 s.
- **Fixes:**
  - `audit.read` left "everyone" through a one-time seed step in permission-service (new
    `permission.seed_step`), and the new role `domain-admin-audit` holds it;
  - reporting-service and query-service call as their service, on behalf of the user;
  - document-service sends its principal, so the export history works again;
  - Helm passes audit-service its service addresses, permission-service included: until now it
    pointed at `localhost` there.
- **Live (dev stack):**
  - with the window shortened to 0 days (scratchpad override), September was offloaded: 63,263
    events, a 6.6 MB segment, with 12,087 pinned events staying live;
  - `dms audit verify` takes 0.27 s (incremental), `--live` 40 s for 1.7 M rows (memory about 200 MB),
    and `--full` 48 s, all intact;
  - one `subject` changed in the archived file was caught ("Segmentdatei verändert", "Hash stimmt
    nicht"); after restoring the file it was intact again;
  - a user without the role gets 403 at `/api/audit-service/events`, while the forensic trace still
    answers.

## Built in P101-S3b

- **Retention:**
  - `retention.py` holds the periods (standard 3650, floor 2190; operational 730, floor 183) and
    `validate`. Nothing a default rule makes permanent can be moved to a shorter class; a family prefix
    is checked through a representative type (`audit.` → `audit.x`);
  - `GET/PUT /retention` (`audit.retention`), table `audit_retention_config`, each change recorded as
    `audit.retention.changed`;
  - not part of the configuration export yet (config-service category): an open point.
- **Expiry** (`run_expiry`, in the hourly maintenance):
  - a new segment version (`….vN.jsonl.gz`) replaces expired entries with stubs;
  - the manifest carries `version`, `original_manifest_sha256`, `previous_version_sha256` and
    `redacted {total, this_version, reason}`, and is timestamped again;
  - the old version is removed only after a read-back check. storage-service got a new
    `DELETE /objects/{key}/archive-copy`, for audit-service only, with a governance bypass; every
    other archive copy stays immutable;
  - pinned live copies and restored copies of expired events go too.
  - **Legal hold:** a subject whose latest `*.legal_hold.*` event in the live table is `set` is
    protected. The trail doesn't know the folder tree, so a folder hold protects only the folder's own
    events.
  - **Verification:** a stub's links are checked (its content can't be). The full verify follows the
    next segment's manifest to version 1 and checks that the stub count matches the manifest.
- **Key index:** `audit_segment_key` (actor, on_behalf_of, subject, event_type); older segments are
  indexed on the next run.
- **Coverage:** `GET /events/coverage` gives `complete_since`, the archived months in the window
  (restored until), and `missing` (months possibly matching and not restored).
- **Restore:**
  - `POST/GET/DELETE /archive/restores`. Each segment is checked (manifest, timestamp, file hash,
    inner chain from the previous segment) before its rows go into `audit_event_restored`;
  - stubs and still-live rows are skipped; the default is 30 days, at most 365, and restoring a month
    again extends it;
  - each restore is recorded as `audit.archive.restored`;
  - `GET /events` reads both tables, marking restored events `archived: true`.
- **Readers:** reporting-service (forensic trace) and query-service (query console) pass the coverage
  through, fail-open. The admin UI shows `AuditCoverageNotice` with a link to the restore.
- **Admin UI:** page „Audit-Archiv" (Sicherheit) shows state and chain, „Alles prüfen", „Jetzt
  auslagern", segments, restores, and the retention form with floors and own assignments.
- **CLI:** `dms audit restore|restores|end-restore|retention`; `status` shows version and redacted
  counts.
- **Found live:**
  - restoring the 51,000-row September failed with "the number of query arguments cannot exceed
    32767": an `IN` list and insert blocks of 5,000 rows × 13 columns. Fixed with id-range deletes and
    blocks of 2,000, and a test checks the limits;
  - a failed restore stored the whole SQL statement as its error, so errors are now one short line;
  - the coverage notice said "no matches" when every possibly matching month was already restored.
- **Live (dev stack):**
  - the September segment was indexed after the fact (1,866 actors, 17,466 subjects);
  - a forensic trace for an actor who only appears in September found nothing live and named
    `missing: ["2026-09"]`;
  - the restore took 4.4 s for 51,176 rows (63,263 minus 12,087 pinned), after which the trace found
    the entry and the notice said "zurückgeholt";
  - expiry run as of 2029-01-01 (scratchpad override, removed again): 9,807 operational events became
    stubs in version 2, version 1 was removed, and the restored copies shrank to 41,369;
  - `dms audit verify --full` is intact across the stubs; a stub keeps only ids, times, type and hashes;
  - `end-restore` works;
  - the admin UI was checked at 1400/390 with no horizontal scroll.

