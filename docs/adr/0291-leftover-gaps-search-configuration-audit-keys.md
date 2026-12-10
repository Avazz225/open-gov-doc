# 0291 — Leftover gaps: search, configuration, audit trail, key rotation

**Status:** accepted and built (planning round 2026-12-07; P107-S1 to S5, phase 107 closed)
**Context:** Phase 107. The planning round after phase 105 (IMPLEMENTATION_PLAN „Phase 106+") collected
gaps of about one session each, found in ADRs 0270–0289 and the service docs.

## Context

- **Plain text isn't searchable.** Neither OCR nor any renderer gives a `text/plain` upload a search
  text, so a `.txt` document is found by its title and attributes only.
- **The search index has no full rebuild.** It follows events, and what it misses stays missing:
  - documents brought back by a restore, which publishes no events;
  - hand-folder references made before the cross-index existed (P35-S4 subscribed with
    `deliver_new`);
  - folder names changed after indexing.
- **Configuration:**
  - the configuration export lacks audit retention and hand-over targets, and there is no hand-over
    CLI;
  - a folder moved between filing areas isn't checked against the target's quota;
  - the Aussonderung configuration has no four-eyes option.
- **Audit trail:** storage and configuration changes publish no events.
- **Keys:** archival-service's encryption and integration-service's secret key can't be rotated.

## Decision

1. **Search (P107-S1):**
   - **Plain text:** rendering-service gives plain-text uploads (`text/plain`, CSV, Markdown, logs)
     a substitute text, their content decoded to UTF-8. A file with another extension stays out,
     even when its bytes look like text.
   - **Full reindex:** a resumable job in search-service, started by operations
     (`admin.monitoring`) from admin-ui or the CLI. It reads every document again, catches up the
     renditions of current plain-text versions without search text, and backfills the hand-folder
     references.
     - Each batch commits its cursor; one replica works at a time (`dms_db_base.exclusive`).
     - The owners get service-only listings for it: document-service's `/document-versions`
       (existing) and folder-service's `/document-references`.
2. **Configuration and placement (P107-S2):** audit retention and hand-over targets in the export, a
   hand-over CLI, a quota check on moves, four-eyes for the Aussonderung configuration.
3. **Audit trail (P107-S3):** storage and configuration changes as events; the escalation e-mail
   resolves lane and role members.
4. **Key rotation (P107-S4):** archival and integration keys get storage-service's keyring and
   rewrap pattern.
5. **Small items and phase close (P107-S5).**

## Consequences

- A `.txt`, `.csv` or `.md` document is found by its content once its rendition is done, a few
  seconds after the upload. Older ones need one reindex.
- After a restore, the operator starts a reindex. The operations guide names the step.
- A reindex of an installation reads every document once from its owner, a load proportional to its
  size. On the development stack: 1714 documents in about four minutes.

## Built in P107-S1 — search

- **rendering-service:**
  - `PlainTextRenderer` (`renderers/plain_text.py`): UTF-8 with or without BOM, else Windows-1252;
    NUL bytes removed; cut at 5 MB.
    - It recognises `.txt`, `.csv`, `.md` and `.log`, or no extension with a text content type.
    - Another extension wins over a sniffed `text/plain`: the existing tests upload broken „PDFs" of
      text bytes, and they must stay PDFs.
  - `POST /renditions/process` (service principals only): applies the rule table to one version
    now.
  - **Found and fixed:** a retry chose the *first* renderer of a type, so a failed plain-text,
    slides or spreadsheet rendition was retried by the Word renderer. Now it chooses by type and
    source format.
- **folder-service:** `GET /document-references?after_id=&limit=` (service principals only): every
  active hand-folder reference, paged.
- **search-service:**
  - `reindex_run` table and `reindex_job.py`: phases `documents` then `references`; batches of
    200, 4 documents at a time; a failing document is counted, and the run goes on;
  - a loop under `exclusive(…, "search-reindex")`;
  - `POST /reindex` (202; 409 while one runs) and `GET /reindex`, behind `admin.monitoring`.
- **Clients:**
  - CLI `dms search-index rebuild [--wait]` and `status` (exit 1 when a run failed);
  - admin-ui „Suchindex" on the „Registry" page: start it, see the latest runs, refreshed while one
    runs.
- **Tests:**
  - rendering-service 144 (+2 renderer tests, +1 endpoint, 3 expectations updated: a CSV now gets a
    substitute text);
  - search-service 83 (+3: a full run in small batches with resumed cursors, a failing document, the
    endpoints);
  - folder-service 228 (+1);
  - CLI +2; admin-ui +2.
- **Live on Compose** (only the three changed images rebuilt, at low I/O priority):
  - an uploaded `.txt` was found by a word of its content after 4 s;
  - a reindex completed in about four minutes: 1714 documents, 0 failed, renditions requested for
    1028 older plain-text versions, 55 hand-folder references backfilled;
  - a second start meanwhile got 409.
  - No development account holds `admin.monitoring`, so the reindex was started at search-service's
    internal port with the registry tests' monitoring test principal; no role was granted for it.

## Built in P107-S2 — configuration and placement

- **Configuration export** (config-service, two new categories):
  - `audit_retention` (singleton): every class's period in days and the installation's own prefix
    rules, a full replace via audit-service's `PUT /retention`. Floors and pinned event types are
    audit-service's own and don't travel; a period below its floor lands in `errors`.
    - The new role `domain-admin-audit-retention` (`audit.retention` only) lets config-service read and
      replace the retention without reading the trail. `GET /retention` now accepts `audit.read` or
      `audit.retention`.
  - `handover_targets` (by name): integration-service `GET /handover/targets/export` (no secrets) and
    `POST /handover/targets/import`.
    - Each entry is validated on its own, like an admin's save: a broken entry is that entry's error,
      not the whole import's.
    - A changed transport is an error. A new HTTP target gets a fresh secret the admin rotates to see.
    - Applied last, after the roles and object types its restrictions name.
  - The skill's category table and `preview-package.sh` know both.
- **Hand-over CLI** `dms handover`:
  - `targets list|show|available|create|update|rotate-secret|delete`, with `--role`, `--object-type`,
    `--folder` and `--clear-restrictions`;
  - `transfers list|show|start|retry`.
- **Quota check on folder moves** (closes ADR 0278's open point):
  - folder-service compares the source and target area on `PATCH /folders/{id}` and on the
    reorganisation endpoints (`_move_quota`);
  - document-service `POST /storage-quotas/folder-move` (services only) sums the subtree's versions,
    trash included, and refuses a user's move with `507` and the upload message. `reassign` answers
    `409` with the same reason;
  - after the move, the bytes leave the source quota and count on the target at once;
  - a move within one area asks nothing, and a move to the root makes an area without a quota;
  - an unreachable document-service doesn't block the move (as with uploads); the recount catches up.
- **Four-eyes for the Aussonderung configuration:**
  - the action type `archival.aussonderung.config_update`: with `requires_approval` on, a user's
    `PUT /aussonderung/config` files an approval request with the whole form. It answers `202` with
    the unchanged configuration and `pending_approval_request_id`;
  - a consumer on `permission.approval.approved` (durable `archival-service-approvals`, new messages
    only) applies the change as its initiator;
  - an unreachable permission-service refuses the save (`502`) instead of skipping the check;
  - admin-ui says the change awaits approval and keeps the requested values in the form.
- **Tests:**
  - integration-service +1 (`-k handover` 7);
  - config-service 80 (+1, against the live stack);
  - document-service storage quotas 6 (+1);
  - folder-service 229 (+1);
  - archival-service +2 (`-k aussonderung` 20);
  - audit-service +1;
  - permission-service: the seed test checks the new role;
  - CLI 494 (+3);
  - admin-ui +1.
- **Live on Compose** (only the seven changed images rebuilt, one after another at low I/O priority):
  - a folder holding a 400-byte document, moved into an area with a 100-byte quota: `507` with the
    reason;
  - after the limit was raised, the move went through, and the target counted 400 B at once;
  - the probe folders were put in the trash and the quota removed again.
  - The four-eyes path was not run live: switching it on needs an approval admin, and no role was
    granted for it. Its unit tests cover the request and the applying consumer.

## Built in P107-S3 — audit trail

- **New producers, consumed by audit-service** (`storage.>`, `object_type.>`, `config.>`). Every event
  names the acting admin and carries names, settings and counts, never whole definitions, documents or
  keys:
  - **storage-service:**
    - operational settings, the degraded-start guard, a target's settings (role, object lock,
      decommissioned) and its re-identification;
    - an admin's encryption batch (`process_pending`, `rewrap`) with its counts, not the CronJob's.
    - Storage quotas already were audited (`document.storage_quota.*`).
  - **object-type-service:**
    - created, updated (with the changed fields), deleted;
    - layout changed and reset;
    - Kennzeichen and filing-structure settings.
    - It gets its first event bus connection (stream `object_type`) and starts without NATS.
  - **config-service:**
    - `config.import.applied` after every applied import: its path (`import`, `fleet`, `approval`), the
      package's name and version, and per category the counts and the number of errors;
    - its first own stream (`config`) next to the approval consumer.
- **Escalation e-mail:**
  - workflow-service resolves the process datum `escalation_role` (a role name) to its members, like a
    bound lane's;
  - notification-service looks up lane and role members in auth-service's directory. Each gets the
    in-app notice under their user name and the e-mail at their address, once even when in both lists;
  - `escalation_email` still gets one copy, unless a member already has that address.
- **Found and fixed:** config-service's default `audit_service_base_url` named port 8012 instead of
  8002. Compose and Helm set the right address, so only a run outside the containers was affected.
- **Tests:**
  - storage-service 188 (+1);
  - object-type-service 150 (+1);
  - config-service +1, end to end: a fleet import reaches the audit trail with its counts;
  - notification-service 126 (+1);
  - workflow-service +1.
- **Live on Compose** (only the six changed images rebuilt, one after another at low I/O priority):
  - a guard-setting change and a probe object type's creation and deletion appeared in the audit trail
    within two seconds, with the acting test principal;
  - the guard kept its value (the same value set again), and the probe type is gone. Audit entries stay:
    the chain is append-only.
  - The escalation e-mail was checked by tests only: a live run would need a BPMN timer and a mail
    account in the directory.

## Built in P107-S4 — key rotation

- **dms-common `keyring`:** several keys with ids:
  - a sealed value names its key (magic `OGDOCKR1`, key id, nonce, AES-256-GCM with magic and key id as
    associated data);
  - a value without the magic is the former single-key format, id `legacy`;
  - while no current key is named, `seal` keeps writing that old format, so an installation that
    changes nothing writes byte-compatible values;
  - naming `legacy` as the current key goes back;
  - `secret_box` accepts a ring.
- **integration-service:**
  - settings `integration_secrets_keys`, `…_keys_file`, `…_current_key` next to the former key;
  - webhook and hand-over secrets are sealed by the ring;
  - `GET /secrets/keys`, `POST /secrets/rewrap` (admin with user management), event
    `integration.secrets.rewrapped`.
- **archival-service:**
  - `KeyStore` is a ring (a plugin with only `get_key` keeps the former format), `EnvKeyStore` reads
    the new settings;
  - archive copies record `encryption_key_id` (migration `archival-0002`);
  - the TR-ESOR client key is sealed by the ring;
  - `GET /encryption/status`, `POST /encryption/rewrap` (`admin.storage`, batches with a cursor, a
    failing copy is counted and skipped), event `archival.encryption.rewrapped`.
- **Compose and chart:** the new settings, empty by default.
- **Tests:**
  - dms-common 74 (+6 keyring);
  - integration-service 45 (+1: rewrap, then a hand-over still verifies with the receiver's secret);
  - archival-service 233 (+2: old and new format side by side, a batched rewrap with an unreachable
    copy and the client key).
- **Live on Compose, rotated and rotated back** (only archival- and integration-service rebuilt):
  - **integration-service:** a probe HTTP target's secret moved legacy → `live-2` → legacy, a secret
    rotation wrote under `live-2`, and the target was deleted again;
  - **archival-service:** a probe TR-ESOR client key moved legacy → `live-2` → legacy and was removed.
    The development data has no encrypted archive copy, so copies were covered by tests only;
  - **storage-service, through the HTTP endpoint** (the open point of P105-S58): with a second master key
    current, three batches of 5 moved 15 copies, the cursor carrying on and a rewrapped object read back.
    With the old key current again, one call moved the 15 back. The status shows all 4752 copies on
    `dev-only-1` again, with only that key configured. The batches went to the audit trail
    (`storage.encryption.batch_run`, P107-S3).

## Built in P107-S5 — small items and phase close

- **Debian by source version** (dms-common, monitoring-service):
  - the inventory records `dms:source_version`, the version in parentheses of a dpkg `Source:` field
    (a binNMU `+b1` or a binary versioned apart), otherwise the binary's;
  - matching and the online batch query compare it;
  - an inventory from before drops the binNMU suffix.
- **`versions.py changed`:**
  - lists components whose files, or the workspace libraries they use, changed since the release commit
    while their version is still the released one;
  - tests and documents don't count, and an add-in manifest counts only itself;
  - `check` shows it as a note, and `release` records the commit;
  - today: none (every changed component is raised).
- **npm audit (development tooling):**
  - all six frontends: vitest 5 with vite 7 and `@vitejs/plugin-react` 5, plus `npm audit fix` and
    `brace-expansion` 1.1.22;
  - 18 to 19 findings per app down to Playwright's three;
  - Playwright stays at 1.48.0, matching the cached `chromium-1140`: its finding concerns the browser
    download, and an upgrade would download new browsers. The images serve the static export and
    contain none of these tools.
- **Probe cases** (case-service): `POST /cases/{id}/delete {reason}` (`admin.deletion`):
  - only without documents, never archived, and without a running process;
  - workflow-service is asked about the instance, because a terminated process leaves its case open
    (found by the live check);
  - deletion-register entry `admin_deletion` and `case.destroyed` for the ledger; the row goes.
- **Docs:** stale open points struck (archival's four-eyes, ADR 0282's npm follow-up, case-service's
  "never deleted").
- **Found and fixed in the regression:** cmis-connector's rendition test waited for the first rendition.
  Since P107-S1 a text file's substitute text comes before its PDF, so the test now waits for the PDF.
- **Phase-close regression:**
  - 35 services, 4,069 tests passed (ocr-service 9 skipped), after the cmis-connector fix (the first
    full run had that one failure);
  - libraries 370, CLI 494, license-tool 10, `scripts/tests` 1, chart 34;
  - frontends: admin-ui 522, user-ui 412, reviewer-ui 73, process-designer 70, migration-console 31,
    office-addin 25 (tsc and eslint green);
  - ruff and the API contract green; the debris cleanup removed the run's leftovers.
- **Live on Compose:**
  - a probe case with a running process was refused with its terminate call; after the termination it
    was deleted, and `case.destroyed` reached the audit trail with trigger `admin_deletion` and the
    reason;
  - the terminated probe instance stays in workflow-service's history.

