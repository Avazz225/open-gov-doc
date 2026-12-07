# reorg-service

**Responsibility:** mass re-assignment after an organisational change (P105-S61,
[ADR 0289](../adr/0289-operations-hardening-scoping.md) Decision 7). A **run** is planned from a
**mapping** — per row a folder (a file with everything below it), its new place in the filing
structure and the new responsible unit — and then:

- **moves** the mapped folders to their new parent. Rights follow the new place: folder-service
  re-parents the folders' permission nodes, so inherited rights come from the new branch;
- sets the **responsible unit** (an attribute, default „Federführung") on the moved folders and the
  folders below them, on their documents and on the case-service cases those documents belong to —
  only where the object's type defines the attribute;
- issues a new **reference number** (Kennzeichen) only when a document's number **conflicts**: another
  document already carries the identical one. The old number stays in `Kennzeichen_vorher`. Otherwise
  reference numbers don't change.

**Concept reference:** 2.5 (filing structure), 4.1 (rights inheritance), ADR 0153 (four-eyes)
**Own Postgres schema:** `reorg` (tables `reorg_run`, `reorg_item`)
**Capability:** `admin.reorganisation` (role `domain-admin-reorganisation`; dev account `reorg-admin`)

## How a run works

1. **Draft:** name, attribute, „renumber only on conflict" (default on), mapping rows
   `{source_folder_id, target_parent_id?, value?}`.
2. **Dry run** (`POST /runs/{id}/plan`, in the background): reads each source folder's subtree,
   asks folder-service whether the move is allowed (filing-structure rules of ADR 0255, protected
   folders, no move into its own subtree, the starter's `folder.write` on folder and new parent), and
   writes every folder, document and case that would change to the **ledger** (`reorg_item`).
   Nothing changes yet. Blocking problems (a refused move, rows that overlap, an unreadable source, a
   row with nothing to do) make it `plan_failed`; a case linked to documents of two rows with
   different values is a warning (the first row wins).
3. **Start** (`POST /runs/{id}/start`): needs a four-eyes approval when `reorg.run.start` is
   configured so (permission-service `/approval-config`); the run loop queues the run once approved.
   Only whoever made the dry run starts it — their rights apply.
4. **Run:** the ledger is worked through in batches (`DMS_BATCH_SIZE`, 200), `DMS_CONCURRENCY` (8)
   objects at a time, the moves first. Each object is one call to its owning service **on the
   starter's behalf** (ADR 0240: `X-DMS-Principal: reorg-service`, `X-DMS-On-Behalf-Of: <starter>`), so
   the owning service checks the starter's rights and records them as the actor. Each batch's outcome
   is committed: a **paused** or stopped run (another replica takes over after
   `DMS_RUN_STALE_AFTER_SECONDS`) goes on where it stopped; starting a run that ended
   `completed_with_errors` retries only the failed items.
5. **Report:** per kind done/failed/skipped, renumbered reference numbers (before → after), errors.

States: `draft`, `planning`, `planned`, `plan_failed`, `awaiting_approval`, `queued`, `running`,
`paused`, `completed`, `completed_with_errors`, `failed`.

## API (through the gateway: `/api/reorg-service/…`, all need `admin.reorganisation`)

| Method | Path | Description |
|---|---|---|
| `GET` | `/runs` | All runs, newest first |
| `POST` | `/runs` | New run (draft): `{name, attribute?, renumber_on_conflict?, mapping}` |
| `GET` | `/runs/{id}` | A run with counts, problems, `progress_percent`, `copies_per_minute` |
| `PUT` | `/runs/{id}` | Change a run that hasn't started (draft again) |
| `POST` | `/runs/{id}/plan` | The dry run (202) |
| `POST` | `/runs/{id}/start` | Queue, or wait for the approval; also continues paused/failed runs |
| `POST` | `/runs/{id}/pause` | Stop after the current batch |
| `DELETE` | `/runs/{id}` | Not while planning, queued, running or awaiting approval |
| `GET` | `/runs/{id}/items` | The ledger, filterable by `kind` and `state`, paged |
| `GET` | `/runs/{id}/report` | What the run did |

The owning services' endpoints it uses (services only): folder-service `/reorg/folders/details`,
`/reorg/folders/{id}/check-move`, `/reorg/folders/{id}/reassign`; document-service
`/reorg/documents/by-folders`, `/reorg/documents/{id}/reassign`; case-service
`/reorg/cases/by-documents`, `/reorg/cases/{id}/reassign`; plus folder-service's
`/folders/{id}/subtree-ids`.

## Events

- Published (stream `reorg`): `reorg.run.created`, `reorg.run.planned`,
  `reorg.run.approval_requested`, `reorg.run.approval_decided`, `reorg.run.queued`,
  `reorg.run.paused`, `reorg.run.completed`. audit-service consumes `reorg.>`.
- The **audit record per object** comes from the owning services: `folder.reassigned`,
  `document.reassigned`, `case.reassigned`, each with the run id and the starter as actor.

## Measured: NRW's volume on kind (P105-S62)

NRW's tender asks for 3,000 files, 9,000 cases and 10,000 documents re-assigned within 4 hours.
`loadtest/reorg_volume.py` built that volume on the kind cluster (30 filing-plan folders with 100
files each, 3–4 documents per file, one case per document, all typed with „Federführung") and moved
the 30 filing-plan folders to another department with a new unit, and back — 22,030 objects per run
(3,030 folders, 10,000 documents, 9,000 cases). Raw data:
[`docs/operations/reorg-kind-2026-12-07.json`](../operations/reorg-kind-2026-12-07.json).

| Run | Concurrency | Dry run | Run | Objects/min | Failed |
|---|---|---|---|---|---|
| forward | 8 (default) | 4 s | 511 s | 2,588 | 0 |
| back | 16 | 6 s | 452 s | 2,923 | 0 |
| forward | 32 | 4 s | 485 s | 2,726 | 0 |

- **About 8 minutes for the whole volume** — the 4 hours are met about 28 times over. Samples (moved
  filing-plan folders, files, documents, cases) all carried the new place and unit.
- **Concurrency:** 8 → 16 gained 13 %, 32 nothing. The throughput is about the same for folders,
  documents and cases (2,000–3,200/min each), so no single owning service limits it; the limit is the
  shared path (the starter's permission checks, the database, one kind node — CPU about 6 of 24
  cores busy). The default stays 8, which leaves room for ordinary work during a run.
- **Conditions:** kind on one machine, CloudNativePG with three instances and synchronous replication
  (left on from P105-S60), Linkerd mTLS, TLS to the database, encrypted object storage — behaviour,
  not production capacity.

## Through a database failover (P105-S64)

In the kind rehearsal (`scripts/k8s/rehearsal.py`) the CloudNativePG primary was killed at about a fifth
of the NRW run, three times. The run went on by itself once the new primary took over. 7–12 of the
22,030 objects failed in the write pause (the owning service answered `500`), and the run ended
`completed_with_errors`. A second start retried only those, and the run completed with correct samples.
While its rights check to permission-service timed out in the pause, reorg-service itself answered
`500` instead of `503`. Since P106-S1 ([ADR 0290](../adr/0290-fault-tolerance-and-kubernetes-hardening.md))
it answers `503`.

## Clients

- admin-ui: „Reorganisation" (`/reorganisation/`) — runs, mapping editor, dry-run result with problems
  and the planned items, start, progress, pause, report.
- CLI: `dms reorg list|show|create|plan|start|pause|items|report|delete` (`create --mapping` takes CSV
  or JSON).

## Sensors (Concept 10.1)

The standard HTTP sensors (request count and duration).

## Limits

- Cases stay below the permission root as before (they aren't part of the folder tree): they get the
  new responsible unit, their own role assignments don't change.
- A document that lies in a folder of a mapped subtree is covered; a document only *referenced* there
  (folder-document references) is not.
- Rows are planned one after another; a mapping with thousands of rows plans proportionally longer
  (30 rows with 22,030 objects: 4-6 s).
