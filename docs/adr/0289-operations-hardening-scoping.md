# 0289 — Operations hardening: migrations, encryption, HA database, a real Kubernetes run — scoping

**Status:** accepted and built (P105-S53 scoping, P105-S54 to P105-S64 build; candidate 7 closed in P105-S64)

## Context

This is phase 105, candidate 7 (after candidates 1 to 6, closed by P105-S52). P103-S5's tender
research names it „operations hardening for state scale":

- **NRW's Leistungsbeschreibung:**
  - ≥ 99.9 % availability and geo-redundant data centres at least 100 km apart;
  - an annual LTS release with ≥ 24 months of support;
  - SLA restore times of 4 h (blocking), 8 h (hindering) and 32 h (minor);
  - a mass re-assignment of 3,000 files, 9,000 cases and 10,000 documents within 4 h.
- **Dataport:** vulnerability fix deadlines of 48 h (critical), 7 days (high), 30 days (medium) and
  90 days (low).
- **IT-Grundschutz:** encryption in transit and at rest, a documented backup and recovery concept.

The research ranks the bulk re-organisation „important (evidence only)": the load tests exist, the
scenario was never measured.

## What exists

- **Schema migrations:** each service runs idempotent DDL in its lifespan (153 statements in 28
  services, counted in P94-S4). [ADR 0260](0260-database-schema-migrations-scoping.md) decided on a
  migration runner in `dms-db-base` (option B: named steps, journal, advisory lock, `lock_timeout`,
  contract gate, `migrate` entry point). Not built: its sessions were never scheduled.
- **In transit:**
  - TLS ends at the edge (the ingress, Keycloak's public address);
  - inside an installation, services, Postgres, NATS, MinIO and Keycloak talk plain HTTP or TCP;
  - since P105-S51, NetworkPolicies limit who may talk to whom on Kubernetes;
  - the federation hub signs its messages (ADR 0028/0039/0085).
- **At rest:**
  - documents lie unencrypted in the storage targets (S3, Azure Blob, the local archive). The backend
    interface reads and writes whole objects; keys are content-addressed (sha256 of the content);
    replicas and the identity and retention guards compare checksums;
  - Postgres has no encryption of its own; mail credentials are encrypted in the database
    (ADR 0244).
- **Database availability:**
  - one Postgres (bundled StatefulSet in the chart, one container in Compose) or an external one
    (`postgresql.external`);
  - Compose has continuous WAL archiving and `pg_basebackup` (`docs/operations/backup-restore.md`).
    There is no replica, no failover and no measured RTO/RPO.
- **Kubernetes:** the chart (`infra/k8s/dms`) has only ever been rendered (`helm template`, `helm
  lint`, `kubeconform`, the chart tests of P105-S51), never installed on a cluster.
- **Releases:** SemVer per component with a product release on top
  ([ADR 0282](0282-versioning-and-closing-cves.md)), a changelog, `releases/<version>.json`, the
  vulnerability scan with fix-version lookup (ADR 0272). There is no support period and no commitment
  to fix deadlines.
- **Bulk changes:** bulk metadata editing (P14-S12), moving single folders, changing a case's
  responsibility at a hand-over (P105-S35). The k6 load tests (P89/P95) measure people's everyday
  traffic. There is no operation that reorganises thousands of files at once.

## Decision

User decisions this session (2026-12-04):

### 1. Schema migrations: the runner of ADR 0260

Built as ADR 0260 decided (option B), in two sessions: the runner, then the conversion of all services.
It is the precondition for the Helm upgrade path on a real cluster (pre-upgrade Job) and for rolling
updates without table locks.

### 2. In transit: a service mesh on Kubernetes, TLS to the shared components

- **Mesh:** on Kubernetes a service mesh gives every pod mutual TLS without code changes, with
  identities per service account, so traffic inside the cluster is encrypted and authenticated.
  - **Linkerd** is chosen over Istio: automatic mTLS by default, no proxy configuration per service,
    small resource needs, and its `viz` extension shows which edges are secured. Istio stays possible:
    the chart only adds pod annotations behind a flag (`mesh.enabled`, `mesh.provider`).
  - The NetworkPolicies of P105-S51 stay; the mesh's ports are added to them.
- **Shared and external components:** TLS from the services:
  - Postgres with `sslmode=verify-full` and a CA bundle;
  - NATS with TLS and verified server certificates;
  - S3 over HTTPS;
  - Keycloak's internal address over HTTPS.

  Each is switchable in the chart, because a mesh-internal component needs no second layer. Not in
  the mesh: Postgres operated by CloudNativePG (its own TLS, Decision 4) and external services.
- **Compose** (development) stays plain inside the project network; this is documented as such.

### 3. At rest: envelope encryption in storage-service

- **Per object:** storage-service encrypts every object it writes with a **data key of its own**
  (AES-256-GCM).
  - The data key is stored with the object, wrapped by a **master key**.
  - The master key comes from a **key provider**: a Kubernetes or Compose secret first, behind an
    interface that a KMS (Vault Transit, a cloud KMS) can implement later.
  - Objects carry the key id and a format version in a small header.
- **Independent of the backend:** it works on every target (S3, Azure Blob, local archive),
  independently of the operator's storage.
  - Content addresses stay the sha256 of the plaintext, so deduplication and the document-side
    checksums don't change.
  - Backend checksums (replication, identity and retention guards) refer to the stored, encrypted
    bytes.
- **Rotation:** a new master key wraps the data keys again (no re-encryption of the content).
  Replacing a data key means rewriting the object.
- **Existing objects:** a resumable background job encrypts them in place, per target, with progress.
  Reading handles both formats until it has run.
- **What it doesn't cover:** the database (metadata, full-text index) is encrypted by the operator on
  the volume or by the managed service; the operator guide says so.

### 4. HA database: CloudNativePG, or an external managed database

- **Choice in the chart (user decision):** `postgresql.mode` = `bundled` (today's single instance),
  `cloudnativepg` or `external`.
- **CloudNativePG:** a `Cluster` resource with a primary and replicas, an optional synchronous replica
  (RPO 0), automatic failover, continuous backup with point-in-time recovery to S3 (barman), and TLS
  between instances.
  - The services reach the primary through the operator's read-write service.
  - The tenant model (database and roles per tenant, ADR 0288) works on it unchanged.
- **External managed database:** the chart and the operator guide state what it must provide:
  replication with failover, PITR, TLS, the connection budget of ADR 0254, and the roles of
  `tenant-postgres.sh` / `serviceRoles`. RTO and RPO are then the provider's.
- **Measured** on the kind cluster: failover time (RTO) and data loss with an asynchronous and a
  synchronous replica (RPO), and a point-in-time restore. The numbers go into
  `docs/operations/backup-restore.md`, honestly labelled as measured on kind, not on production
  hardware.
- **Geo-redundancy** (two data centres 100 km apart) is a deployment of the same pieces, a replica
  cluster in the second site. It is described, not built: there is no second site to test on.

### 5. The first real Kubernetes run: kind on the development machine

- A script (`scripts/k8s/kind-up.sh`) creates a multi-node kind cluster with **Calico**, so
  NetworkPolicies are enforced. It loads the locally built images, installs the platform pieces
  (Linkerd, the CloudNativePG operator, MinIO, NATS, Keycloak as needed) and an OG Doc release from the
  chart. It runs the existing smoke and isolation checks against it. A teardown script removes
  everything.
- What the first run finds in the chart is fixed in that session (it has never been installed).
- kind is not production-like in network or storage: measurements from it (RTO, the re-organisation)
  are labelled as such.

### 6. Releases: fix deadlines, no LTS line

- **No long-term-support releases (user decision):** every release supersedes the previous one.
  Customers update to the current release; there is no back-porting into older lines.
- **Committed fix deadlines for vulnerabilities in OG Doc and its dependencies,** by severity (CVSS
  of the scan, ADR 0272): critical **48 h**, high **7 days**, medium **30 days**, low **90 days**,
  counted from when a fix is available upstream or the finding is confirmed.
  - The deadline is met by a release that closes the finding.
  - The policy is written down (`docs/security/schwachstellen-fristen.md`).
  - The vulnerability view in admin-ui and `dms vulnerabilities` show each finding's age against its
    deadline, so overdue ones stand out.
- **Consequence for tenders:** NRW's „annual LTS release with ≥ 24 months of support" is **not met**;
  bids must say so. The fix deadlines and the upgrade path (migrations without downtime, Decision 1)
  are the counter-offer. This can be revisited.

### 7. Mass re-assignment: a reorganisation job

- **A real bulk operation:** after an organisational change, files move to a new place in the filing
  structure (Aktenplan or org unit), and their cases and documents get a new responsible unit. Rights
  follow the new place.
- **One job:**
  - planned from a mapping (old → new: folders, org units), with a dry run that counts and lists what
    would change;
  - then run in batches, resumable after an interruption, with progress, an audit record per object
    and a summary;
  - the four-eyes principle (ADR 0153) can gate starting it.
  - Where it lives is decided in its first session (folder-service with case-service, or a small job
    in an existing service), following the services that own the data.
- **Measured** on the kind cluster against NRW's volume: 3,000 files, 9,000 cases and 10,000
  documents within 4 h. Tuned until it fits, or the shortfall is documented.

## Plan

| Session | Content |
|---|---|
| P105-S54 | Migration runner in `dms-db-base`: steps, journal, advisory lock, `lock_timeout` with retry, contract gate, `migrate` entry point, Helm pre-upgrade Job behind a flag; tests with concurrent runners and a held lock |
| P105-S55 | Conversion of all services to the runner (document, folder, object-type, workflow and federation-hub first); schema step in `/healthz`; rolling-update doc and contract rule |
| P105-S56 | kind cluster: `scripts/k8s/kind-up.sh`/`kind-down.sh`, Calico, local images, a full release from the chart; chart fixes from the first install; smoke checks and the NetworkPolicies enforced |
| P105-S57 | Linkerd mTLS: chart annotations and values, NetworkPolicy ports, every edge shown secured; TLS to Postgres, NATS, S3 and Keycloak switchable in the chart and Compose-documented |
| P105-S58 | Encryption at rest I: envelope encryption in storage-service (data key per object, master key from a key provider, header with key id and format), read both formats, master-key rotation; tests |
| P105-S59 | Encryption at rest II: resumable encryption of existing objects per target, archive target and replicas, status in admin-ui and CLI, performance measured |
| P105-S60 | HA database: `postgresql.mode` bundled/cloudnativepg/external; CloudNativePG cluster with replicas, synchronous option, backup and PITR to S3, TLS; failover and restore measured on kind (RTO/RPO); external-DB requirements documented |
| P105-S61 | Reorganisation job I: mapping, dry run, batched resumable job with progress, rights follow, audit, four-eyes option; admin-ui and CLI |
| P105-S62 | Reorganisation job II: NRW's volume on kind (3,000/9,000/10,000 within 4 h), tuning, results documented |
| P105-S63 | Fix deadlines: `docs/security/schwachstellen-fristen.md`, deadlines and overdue findings in admin-ui's vulnerability view and `dms vulnerabilities`, release process note |
| P105-S64 | Rehearsal and close: kind with mesh, CloudNativePG failover, encrypted storage, reorganisation and an upgrade with migrations; operator guide `docs/operations/betrieb-kubernetes.md`; skill recipe; full regression; candidate 7 closed |

## Consequences

- **Kubernetes becomes a tested target,** not only a rendered one.
  - The kind scripts let anyone repeat the run.
  - Production differences (network, storage, geo-redundancy) stay the operator's and are named.
- **New moving parts on Kubernetes** (Linkerd, CloudNativePG, Calico in the test cluster) are optional
  in the chart: a plain install without them keeps working.
- **The storage format changes:** objects get a header.
  - The migration of existing objects is resumable.
  - Losing the master key loses the documents: the operator guide makes key backup a first step, and
    rotation keeps old keys until no object needs them.
- **The tender answer on LTS stays negative** (Decision 6). This is a deliberate decision, open to
  revision.
- **Measurements** (RTO/RPO, the reorganisation) come from kind and are labelled as such; they are
  evidence of behaviour, not of production capacity.
- **Compose stays the development platform:** plain traffic inside a project, one Postgres; its
  documents are encrypted like everywhere else once Decision 3 is built.

## Built in P105-S54 — migration runner

See [ADR 0260](0260-database-schema-migrations-scoping.md), „Built in P105-S54": the runner and the
`migrate` command in `dms-db-base`, and the Helm pre-upgrade Job behind a flag. No service uses it yet;
that is P105-S55.

## Built in P105-S55 — all services on the runner

See [ADR 0260](0260-database-schema-migrations-scoping.md), „Built in P105-S55": 30 services migrate
through the runner with one baseline step each, report their schema state in `/healthz`, and have a
`migrate` command. Live: a restart behind an open read transaction on document-service's busiest
table took 1.6 s, and other queries weren't held up.

## Built in P105-S56 — the first real install, on kind

- `scripts/k8s/kind-up.sh`/`kind-down.sh`, `infra/k8s/kind/cluster.yaml` and `kind/values.yaml`:
  kind v0.24, Calico v3.28, the locally built images, a release of the chart with NetworkPolicies on.
  **One node** instead of the planned several: with `fs.inotify.max_user_instances=128` on this
  machine further nodes failed to join (documented in `infra/k8s/README.md`).
- `scripts/k8s/smoke-check.py`: all 37 Deployments available; 28 services report their migration
  state; sign-in, folder, upload, download of the same bytes and full-text search through the gateway;
  NetworkPolicies enforced (a pod in another namespace and one without the release's labels reach
  neither PostgreSQL nor the gateway, the ingress namespace reaches only the gateway, a release pod
  reaches PostgreSQL but not the internet). 11/11.
- The pre-upgrade migration Job (P105-S54) ran in a real `helm upgrade` for document- and
  folder-service.
- **What the first install found** (fixed in the session):
  - every service image ran `uv run`, which re-synced at start and fetched its build backend from
    PyPI - blocked by the NetworkPolicies, and slow without them: the images now start with
    `uv run --frozen --no-sync`;
  - Keycloak: killed by the kernel at the memory limit, because the JVM sizes its heap at 70 % of the
    limit (heap now capped, `keycloak.javaHeapOptions`, limit 2 Gi); a startup probe for its slow
    first start;
  - services: a startup probe (up to five minutes for the first start with migrations and waiting
    dependencies); the baseline memory limit of 256 Mi was below what a warm service uses
    (170-310 MiB under Compose), now 192 Mi request, 512 Mi limit;
  - **15 services lacked service URLs** that Compose sets (e.g. ocr-service had no workflow-service
    URL), and no pod knew monitoring-service. The URLs are added; a chart test now compares every
    `*_URL` of Compose with the rendered chart;
  - **storage-service's default target was a directory in the container without a volume**: every
    restart lost what was written there. The default is now the bundled MinIO alone; a `local` target
    needs `storageService.localVolume.existingClaim`, and the chart refuses one without it;
  - **ocr-service crashed in a loop on a fresh installation without a licence**: workflow-service is
    read-only in demo mode and refused the review definition. ocr-service now starts without it,
    skips review tasks (logged) and registers the definition once writes are allowed;
  - the migration Job called the image's system `python` instead of the service's virtualenv.

## Built in P105-S57 — mesh and TLS to the shared components

- **Linkerd** (edge-26.11.3, `scripts/k8s/mesh-up.sh` with viz) on kind. Chart: `mesh.enabled`/`provider`,
  injection annotations on the services, Keycloak and Redis (Redis has no TLS of its own), **one
  ServiceAccount per component** (with the shared `default` every pod had the same identity; tokens
  only where the Kubernetes API is used), a NetworkPolicy for the control plane and viz. The NATS port
  bypasses the proxy: NATS speaks first and Linkerd's protocol detection timed out.
- **TLS, each switchable:** PostgreSQL `verify-full` (asyncpg via `PGSSLROOTCERT`, Keycloak's JDBC URL),
  the bundled PostgreSQL with `ssl=on` and `hostssl` only; NATS `--tls` and `tls://`; MinIO over HTTPS;
  Keycloak on 8443 with HTTP off. The CA reaches the services through an init container that appends
  it to the system bundle, so outgoing internet calls keep working. Certificates: generated by the chart
  (hook secrets, reused via `lookup`) or the operator's own. No service code changed for TLS.
- **Evidence on kind** (`smoke-check.py --hardened`, 18/18): 119 edges between the release's pods, all
  mTLS with both sides' own identities; 51 PostgreSQL connections and 51 NATS clients all TLS (1.3);
  MinIO and Keycloak only over HTTPS; a PostgreSQL connection without TLS refused by `pg_hba`. The
  API path (sign-in, upload, download, search) and the NetworkPolicy probes pass with all of it on.
- **Found:** gateway-service's Redis client retried nothing; after a Redis restart the first request
  through each pooled connection answered 500. It now replaces a dead connection and retries.
  fleet-management's tenant bundle opens Keycloak's HTTPS port 8443 as well.
- **Not in the mesh:** PostgreSQL, NATS and MinIO (own TLS). Compose stays plain, documented in
  `docs/security/mandantentrennung.md`.

## Built in P105-S58 — encryption at rest I

- `storage_service/encryption.py`: AES-256-GCM per object with its own data key, wrapped by a master
  key; header `OGDOCENC` with format 1, key id and wrapped key; the content's associated data is only
  magic and format, so a rotation changes the header and keeps the ciphertext. `EncryptingBackend`
  wraps every target; the disk-identity markers stay plaintext. `StaticKeyProvider` (environment or
  mounted file) behind a `KeyProvider` interface for a later KMS.
- **Deviation from Decision 3:** backend checksums refer to the **plaintext**, not the stored bytes.
  Every copy has its own data key, so stored bytes differ per copy; the plaintext SHA-256 stays the
  one reference in `object_metadata`/`object_copy`, and a fixity check proves the stored bytes anyway
  (GCM tag). No reference value changes.
- `object_copy.encryption_key_id` (migration step `storage-0002`, the first step after a baseline);
  `GET /encryption/status`; rotation `POST /encryption/rewrap` (`admin.storage`, batches with a cursor)
  and the operator command `python -m storage_service.encryption_cli status|rewrap`. Each object is
  rewritten under its metadata row lock; a delete now takes that lock first too. A copy that doesn't
  decrypt is a failed copy (fixity) and reading falls back to the next.
- Compose: on, with a fixed development key (`STORAGE_ENCRYPTION_KEYS`/`_CURRENT_KEY` override it).
  Chart: `storageService.encryption` (operator secret, or a generated key kept across upgrades and
  uninstall; a new `currentKey` adds a key).
- **Evidence:** storage-service suite 181 green with encryption off and again with it on; on kind the
  probe document lies in MinIO as ciphertext (`OGDOCENC`, its words absent), a rotation chart-1 →
  chart-2 rewrapped 10 copies in batches of 3 and left chart-1 unused, and the fixity CronJob then
  verified all 16 objects (6 plaintext, 10 rotated).
- Open for P105-S59: encrypting the existing plaintext objects, archive target and replicas in the
  status, admin-ui and CLI, performance.

## Built in P105-S59 — encryption at rest II

- **One job for existing objects and rotation** (`rotation.process`): every copy to the current master
  key - plaintext checked against its reference checksum and encrypted in place, older keys rewrapped,
  a copy written by a run that died before its commit only recorded. Every target on its own, replicas
  and archive copies included; resumable (state per copy, cursor, commit per copy), time-boxed, with
  `encryption_concurrency` copies at a time in sessions of their own. `POST /encryption/process-pending`
  (CronJob or `admin.storage`), the chart's CronJob `storage-encryption`, `encryption_cli process`.
- **Status with progress** per target and role in `GET /encryption/status`; admin-ui section on
  `/storage-guard/` (progress meters, missing/unused keys, an immediate run; checked at 1400 and 390 px);
  CLI `dms storage-encryption status|run`.
- **Performance** (`loadtest/storage_encryption.py`, own database and bucket on the Compose PostgreSQL
  and MinIO; this machine): AES-GCM 5-8 GB/s; no measurable write/read overhead up to 1 MB per object,
  +11 %/+28 % at 10 MB. The first job run did only 43 copies/s and more concurrency didn't help: the
  `S3Backend` created a botocore client per call (~7 ms CPU each, on the event loop). With one
  long-lived client: 207 copies/s of 100 KB at concurrency 2, 330 at 8; 164 MB/s for 5 MB objects at 2
  (more is slower there). Side effect for everything on S3: a 4 KB write 9.4 → 2.5 ms, a read 6.9 →
  0.9 ms, a fixity sweep of 1,000 objects 10.7 → 2.3 s.
- **On kind:** the CronJob encrypted the 6 remaining plaintext copies (16 of 16 under the current key),
  the fixity CronJob verified 16/16, the hardened smoke check stays 20/20.
- **Limitation:** a versioned S3 bucket keeps the older plaintext version after the in-place rewrite
  until its lifecycle or retention removes it (documented). Compose has no scheduler: its existing
  objects (241,122 copies in the development stack) stay plaintext until a run is started.

## Built in P105-S60 — HA database

- `postgresql.mode` bundled/cloudnativepg/external (empty = from `enabled`). CloudNativePG 1.30.2 with
  the Barman Cloud plugin 0.16.0 (cert-manager 1.21.3), installed by `scripts/k8s/cnpg-up.sh` (pinned,
  checksums). The plugin instead of the in-tree `barmanObjectStore`: still in the 1.30 CRD but
  deprecated, and newer PostgreSQL images ship without the barman tools.
- `templates/cloudnativepg.yaml`: a `Cluster` (3 instances, release labels via `inheritedMetadata`,
  bootstrap with the keycloak schema and one owning role per service schema, managed roles from the
  per-service secrets, optional synchronous replication, `hostnossl … reject` with `tls.postgres`),
  `ObjectStore` (bundled MinIO, its CA over HTTPS), `ScheduledBackup` (daily, immediate first), a
  NetworkPolicy for the operator and the API. Clients verify against the operator's CA.
- **Measured on kind** (`scripts/k8s/ha-db-check.py`, details in `docs/operations/backup-restore.md`):
  write pause on a killed primary 24.3 s asynchronous, 25.0-25.4 s synchronous; 0 acknowledged commits
  lost in all four runs; synchronous commits about +0.6 ms; point-in-time restore correct, ready
  after 54 s; the services carried on (smoke check 20/20).
- The external database's requirements and the geo-redundant deployment (a replica cluster in the
  second site) are documented, not built.

## Built in P105-S61 — reorganisation job I

**Decisions (user, P105-S61):**
- **What a run does:** files move to their new place in the filing structure, and the moved folders,
  their documents and the case-service cases linked to those documents get the new responsible unit
  (the attribute „Federführung", configurable). A document's reference number is re-issued **only on a
  conflict** (another document already carries the identical one); the old one stays in
  `Kennzeichen_vorher`.
- **Where it lives:** a new `reorg-service` (schema `reorg`), working through the owning services'
  APIs.

**Built:**
- reorg-service: runs with mapping, a dry run (subtrees, move check by folder-service, ledger of every
  folder/document/case that would change, blocking problems), a batched resumable run on the starter's
  behalf (ADR 0240) with progress, pause and retry of failed items, four-eyes on start
  (`reorg.run.start`), a report, run events (`reorg.>`, consumed by audit-service); role
  `domain-admin-reorganisation` (`admin.reorganisation`), dev account `reorg-admin`.
- Owning services (services-only endpoints, the acting user's rights checked): folder-service
  `/reorg/folders/details|{id}/check-move|{id}/reassign` (the move through PATCH's own path, so the
  permission tree is re-parented: rights follow), document-service `/reorg/documents/by-folders|{id}/reassign`
  (renumbering on conflict through the object-type generator), case-service
  `/reorg/cases/by-documents|{id}/reassign` (the first way to change a case's attributes). Each emits
  `*.reassigned` with the run id: the audit record per object.
- admin-ui „Reorganisation" (checked at 1400 and 390 px; on a phone the mapping rows stack with visible
  labels), CLI `dms reorg`.
- Compose, chart (`reorg-service`, schema and role in both init scripts, the CloudNativePG bootstrap and
  the tenant bundle).

**Live** (Compose, through the gateway as `reorg-admin`): a run moved a file with its subfolder to a new
department, set the new unit on both folders and its three documents, kept their reference numbers
(no conflict), the probe principal's role on the new department became effective on the moved
folder, audit-service recorded `folder.reassigned` ×2, `document.reassigned` ×3 and the run events;
a completed run doesn't restart, users without `admin.reorganisation` get 403.

**Limits:** cases stay below the permission root (they get the new unit, their own role assignments
don't change); documents only *referenced* in a mapped folder aren't covered. NRW's volume is
P105-S62's.

## Built in P105-S62 — reorganisation job II (NRW's volume)

- `loadtest/reorg_volume.py` seeds NRW's volume on kind (3,000 files, 10,000 documents, 9,000 cases,
  all with „Federführung") and measures runs through the gateway.
- **Result:** 22,030 objects per run in 452–511 s (2,600–2,900 objects/min), dry run 4–6 s, no
  failures, samples correct — the 4 hours are met about 28 times over, so no tuning was needed;
  concurrency beyond 16 gains nothing (the shared path, not one service, limits). Details in
  `docs/services/reorg-service.md`.
- **Found on the way:** `kind-up.sh` reloaded rebuilt images under the same tag without restarting the
  pods, so an existing release kept the old code — it now restarts the OG Doc deployments after
  loading images into an existing release. A case whose process ends at once is closed and takes no
  documents (the seed uses a process with one user task).

## Built in P105-S63 — fix deadlines

- Policy `docs/security/schwachstellen-fristen.md` (German, for clients and operators): the deadlines,
  when they run, where they show, what vendor and operator do, limits (incl. the unmet LTS demand).
- **When the clock runs:** „from when a fix is available upstream or the finding is confirmed" is
  read from the scans: a finding is confirmed when a scan first finds it, a fix is known when a scan
  first names a corrected version; the deadline counts from the first scan that saw both. Without a
  fix it doesn't run (shown with its age). This needed a history across scans: monitoring-service's
  `vulnerability_finding` (matched by any alias; resolved when gone; a returning finding keeps its
  clock). Unrated findings count as medium.
- `GET /vulnerabilities/findings`, deadlines in the scan report, sensor `vulnerabilities_overdue`,
  default rule „Überfällige Schwachstellen" (`monitoring-defaults` 1.6.0); admin-ui column „Behebungsfrist",
  overdue count and filter; CLI `report --overdue` and `findings` (exit 1 when overdue).
- Release process note in CONTRIBUTING.md (definition of done, item 7).

## Built in P105-S64 — rehearsal and close of candidate 7

- **`scripts/k8s/rehearsal.py`** on the kind release with mesh, TLS, encrypted storage and CloudNativePG.
  It runs the smoke check (`--hardened`) before and after. In between:
  - an upgrade to the component versions with 29 pre-upgrade migration Jobs, while a client polls the
    API through the gateway every 0.5 s;
  - every Deployment replaced once more under the same polling;
  - NRW's reorganisation (22,030 objects) with the primary killed at about a fifth;
  - the encryption status.

  Final pass 10/10 in 15 minutes (`docs/operations/rehearsal-kind-2026-12-07.json`).
- **Found and fixed:**
  - **Rolling updates failed single requests** (3 of 445 in the first pass). The gateway's 5 s
    instance cache still named pods that were stopping. Gateway 1.1.1 forgets the cache and retries
    once on another instance: after a refused connection for any method, after an error of the mesh
    proxy (`l5d-proxy-error`) for idempotent ones. The chart gives every container a 5 s `preStop`
    pause (`shutdown.preStopSeconds`).
  - **What is left:** a client holding one connection to the gateway's ClusterIP stays on its pod and
    gets one 502 when that pod stops. This was isolated with gateway-only restarts: 3 of 3 with a plain
    client, 0 of 4 with a meshed one. The guide asks for a meshed ingress, or client retries. A Linkerd
    `proxy-wait-before-exit` annotation was tried and dropped: the proxy runs as a native sidecar and
    outlives the app anyway.
  - **A run through a failover** ends `completed_with_errors` with the items that failed in the write
    pause (7–12). A second start retries only those; the rehearsal does that. While the database
    paused, reorg-service answered `500` instead of `503` when its rights check timed out (noted, not
    changed).
  - Tools: `reorg_volume.py` kept watching through error answers. The gateway test that compared
    audit-service's whole `/healthz` was relaxed: it carries the schema state since P105-S55.
- **Operator guide** `docs/operations/betrieb-kubernetes.md`: platform prerequisites, encrypted
  connections, master keys and rotation, the database modes, upgrades with migrations and contract
  steps, reorganisation, fix deadlines, checks, the rehearsal's results, limits.
- **Admin skill:**
  - recipe 25 (reorganisation);
  - fix deadlines in recipe d6, the encryption status in recipe 14;
  - scenarios T23 (a run whose start waits for four eyes) and T24 (fix deadlines, no LTS);
  - the optional roles in `docs/guides/admin-assistent.md`.
- Full regression: see PROGRESS (P105-S64). **Candidate 7 is closed.**

