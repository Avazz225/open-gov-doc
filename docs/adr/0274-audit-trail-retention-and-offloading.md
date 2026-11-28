# 0274 — Audit-trail retention: classes, signed monthly segments, restore on demand

**Status:** accepted (P101-S2, scoping; built in P101-S3a/S3b)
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
