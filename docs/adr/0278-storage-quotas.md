# 0278 — Storage quotas per filing area and teamspace

**Status:** accepted (P102-S7, built in the same session)
**Context:** the only storage limit was the licence's global one (`storage_gb`): when it is reached,
nobody can upload anywhere. Administrators asked for limits per department or team, with a warning before
the limit and a clear reason at it. The building blocks:
- **folders:** filing areas are the folders directly below the root; a teamspace's root folder is one of
  them (teamspace-service creates it with `parent_id="root"`);
- **sizes:** document-service knows the size of every stored version;
- **storage-service** knows only object keys, not folders, so the usage of an area comes from
  document-service, not from storage-service as the plan sketched;
- **alerts:** monitoring-service evaluates alert rules on sensors and notifies administrators.

User decisions this session:
- quotas on filing areas and teamspaces;
- every stored version counts, the trash included;
- users' actions are blocked, services' versions not;
- administrators hear of it through a monitoring alert, users through a notice when uploading.

## Decision 1 — A quota belongs to a filing area

- **The table:** `storage_quota` (document-service) has `folder_id`, the area's name, the limit in bytes,
  the warning threshold (50–99 %, default 80 %), the running usage and when it was last recomputed.
- **Areas only:** a quota on a deeper folder is refused (422). This keeps quotas from nesting, and no
  upload has to satisfy two quotas.
- **Lookups** (folder-service, services only):
  - `GET /folders/{id}/area` gives the area of any folder (its ancestor below the root);
  - `GET /folders/{id}/subtree-ids` gives every folder below an area, trashed ones included.

## Decision 2 — What counts: every stored version, the trash included

- **The usage** is the sum of `size_bytes` of all versions of all documents whose folder lies in the area,
  trashed ones included: they occupy storage until purged.
- **Not counted:** renditions, OCR results and archive copies. They are derived, and their own service
  stores them; counting them would need storage-service to know folders.
- **Kept current:**
  - every accepted addition raises the counter at once (upload, version, a move into the area; a move out
    lowers it);
  - a recount every 5 minutes (`storage_quota_refresh_seconds`) catches purges, folder moves and
    anything else;
  - `POST /storage-quotas/refresh` recounts on demand.

## Decision 3 — Users are blocked, services not

- **What is refused (507 Insufficient Storage):** a user's upload, new version, move of a document into
  the area, form letter, redacted copy or quarantine release that would exceed the quota. The message
  names the area and the numbers. It says either „ist voll", or „nicht genug Platz: … frei, … gebraucht"
  when the area isn't full but the file doesn't fit.
- **What goes through and counts:** versions made by services (`system:*` or a service principal: the OCR
  text layer, signatures). A running process never breaks off because of a quota; the area can go
  slightly over.
- **No overhead without quotas:** while no quota exists, no request goes to folder-service.

## Decision 4 — Administrators by alert, users by notice

- **Sensors** (document-service, one series per area, label `area`):
  - `storage.quota.used_percent`;
  - `storage.quota.level` (0 fine, 1 warning threshold reached, 2 full). The level carries each quota's
    own threshold, so one rule fits all.
- **Default rule** (monitoring package 1.4.0): „Speicherkontingent" warns at level ≥ 1 and errors at ≥ 2.
  Its notification goes to administrators through the existing path. Like the whole package it is applied
  deliberately, not automatically.
- **User notice:** `GET /storage-quotas/for-folder/{id}` (any reader of the folder) feeds the upload form.
  From the threshold it shows „Der Bereich „…" ist zu 85 % belegt."; when full, that nothing more can be
  uploaded there.

## Decision 5 — Managing quotas

- **Right:** `admin.storage` (the existing role `domain-admin-storage`).
- **Endpoints:**
  - `GET /storage-quotas`, `GET /storage-quotas/areas` (every area, with its quota if any);
  - `PUT /storage-quotas/{folder_id}` (computes the usage at once), `DELETE …`, `POST …/refresh`.
- **Audit events:** `document.storage_quota.set|removed`.
- **admin-ui:** „Speicherkontingente" in the storage group: one row per area with a usage bar, the limit in
  GB and the threshold.
- **CLI:** `dms storage-quotas list [--all] | set <folder> 10GB [--warn 85] | remove | refresh`.
- **Skill recipe:** `17-storage-quota.md`.

## Consequences

- **Not covered:**
  - quotas on deeper folders;
  - per-user quotas;
  - counting renditions and archive copies;
  - ~~a folder moved in folder-service from one area to another isn't checked against the target's quota
    (the recount shows it within 5 minutes, and further uploads are then refused).~~ Closed in P107-S2
    (ADR 0291): folder-service asks document-service before such a move and reports it after.
- **Next to the licence:** the licence's global limit stays; a quota only narrows within it.
- **Cost:** one folder-service call per user write while quotas exist, and a recount of all quotas every
  5 minutes, one sum per area.
