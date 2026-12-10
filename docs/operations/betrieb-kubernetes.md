# Running OG Doc hardened on Kubernetes

For operators who run an OG Doc installation on Kubernetes with encrypted connections, encrypted
documents and a highly available database. Background and decisions:
[ADR 0289](../adr/0289-operations-hardening-scoping.md); the chart's reference: `infra/k8s/README.md`.
Everything here was rehearsed on a one-node kind cluster (section 8): that shows behaviour, not
production capacity.

| Task | Where |
|---|---|
| Install, upgrade | `helm upgrade --install` with the chart `infra/k8s/dms` (section 1, 5) |
| Encrypted connections | `mesh.*`, `tls.*` (section 2) |
| Encrypted documents, key rotation | `storageService.encryption.*`, `dms storage-encryption status` (section 3) |
| Database with failover and point-in-time recovery | `postgresql.mode` (section 4) |
| Upgrades without downtime | `migrations.preUpgradeJob`, `migrations.contractUpTo` (section 5) |
| Reorganisation after an organisational change | admin-ui „Reorganisation", `dms reorg` (section 6) |
| Vulnerabilities and fix deadlines | admin-ui „Schwachstellen", `dms vulnerabilities findings` (section 7) |
| Checking an installation | `scripts/k8s/smoke-check.py --hardened`, `scripts/k8s/rehearsal.py` (section 8) |

## 1. What the platform provides

The chart installs OG Doc; four things come from the platform and are installed once per cluster:

- **a CNI that enforces NetworkPolicies** (Calico on kind). `networkPolicy.enabled` lets every pod reach
  only what it needs;
- **Linkerd** (or Istio, untested) for mutual TLS between the services;
- **the CloudNativePG operator** with the Barman Cloud plugin and cert-manager, when the database runs
  in the cluster;
- **S3 storage** for documents and database backups (the bundled MinIO, or the operator's own).

On kind all of it comes with `DMS_K8S_HARDENED=1 DMS_K8S_HA_DB=1 scripts/k8s/kind-up.sh`
(`scripts/k8s/mesh-up.sh` and `scripts/k8s/cnpg-up.sh` separately).

**Values files:** the chart's defaults, then your own. The kind files show a complete hardened set:
`infra/k8s/kind/values.yaml`, `values-hardened.yaml` (mesh, TLS, encryption) and `values-ha-db.yaml`
(CloudNativePG).

## 2. Encrypted connections

- **Between the services:** `mesh.enabled: true`. Every service gets its own ServiceAccount, which is
  its mTLS identity. Linkerd encrypts every call between two meshed pods and authenticates both
  sides. Check it with `linkerd viz edges deploy -n <namespace>`: every edge must show both
  identities.
- **To the shared components:** `tls.postgres|nats|minio|keycloak.enabled`.
  - The services verify the server (`verify-full` for PostgreSQL).
  - PostgreSQL then refuses network clients without TLS; MinIO and Keycloak serve HTTPS only.
- **Certificates:** `tls.certificates: generate` makes a CA and server certificates once and keeps them
  across upgrades. `existing` takes your CA (`tls.ca.existingSecret`) and server certificates.
- NATS connections bypass the proxy (NATS speaks first) and are protected by `tls.nats` instead.

## 3. Encrypted documents

- `storageService.encryption.enabled: true`: every stored copy is encrypted with its own data key,
  wrapped by a **master key** (envelope encryption). Checksums stay on the plaintext, so fixity checks
  work unchanged.
- **Master keys:** in a secret (`keys.json`). With `existingSecret` you bring the keys and name
  `currentKey`. Without it the chart creates `<release>-dms-storage-encryption` once and keeps it. **Back
  this secret up separately from the data:** without it the documents are unreadable.
- **Rotation:** set `currentKey` to a new id. The old keys stay. The CronJob
  `<release>-dms-storage-encryption` (every 10 minutes, up to 240 s) re-wraps every copy, and encrypts
  copies stored before encryption was on, batch by batch. The old key may be removed only when
  `dms storage-encryption status` shows it unused.
- **Archive and integration keys (since P107-S4, [ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md)):** archival-service (archive copies of
  encrypted object types, the TR-ESOR client key) and integration-service (webhook and hand-over signing
  secrets) rotate the same way, by environment:
  1. add the new key: `DMS_ARCHIVE_ENCRYPTION_KEYS` / `DMS_INTEGRATION_SECRETS_KEYS` as
     `{"<id>": "<base64 of 32 bytes>"}` (or `…_KEYS_FILE`), and name it in
     `DMS_ARCHIVE_ENCRYPTION_CURRENT_KEY` / `DMS_INTEGRATION_SECRETS_CURRENT_KEY`. The former single key
     (`DMS_ARCHIVE_ENCRYPTION_KEY`, `DMS_INTEGRATION_SECRETS_KEY`) stays: it reads everything from before,
     as id `legacy`;
  2. move the stored values: archival-service `POST /encryption/rewrap?limit=50` (`admin.storage`,
     repeat with `after=<last>` while `more`), integration-service `POST /secrets/rewrap`
     (`admin.user_management`, repeat while `more`). Progress: `GET /encryption/status`,
     `GET /secrets/keys` (`to_rewrap`);
  3. remove an old key only when its count is 0. Naming `legacy` as the current key and rewrapping
     goes back to the former single key.
  - Without a current key nothing changes: values are written exactly as before.
  - A rewrapped archive copy is written again under the same object key; on a versioning or Object
    Lock target the earlier version stays.
  - Both runs go to the audit trail (`archival.encryption.rewrapped`, `integration.secrets.rewrapped`).
- **Status:** `dms storage-encryption status`, or the encryption section of admin-ui „Speicher →
  Speicher-Wächter", shows copies per key and target, unencrypted ones and missing keys.

## 4. The database

`postgresql.mode`:

- `bundled`: one instance, for development and small installations;
- `cloudnativepg`: a primary and replicas, automatic failover, continuous backup with point-in-time
  recovery;
- `external`: your managed database. What it must provide is in
  [`backup-restore.md`](backup-restore.md#high-availability-of-the-database-p105-s60-adr-0289-decision-4).

**What a failover means for the users:** writes pause while the operator promotes a replica. On kind
that took about 25 s, and no acknowledged commit was lost, with or without synchronous replication.
The services reconnect on their own. Requests in the pause answer `503` with `Retry-After` (since
P106-S1; before that some were `500`), and are answered again once the new primary is reachable. Work that runs during the pause, such as a
reorganisation run, continues; what failed in the pause is retried (section 6). Switch synchronous replication on
(`postgresql.cloudnativepg.synchronous.enabled`) where losing the last commits isn't acceptable.

**After losing a node** (found in P106-S5): an instance that was primary when its node went away may
not rejoin. Its log says „requested timeline N does not contain minimum recovery point". The cluster
runs on without it. Rebuild it by deleting its claim and pod (`kubectl -n <ns> delete pvc,pod
<cluster>-<n>`); the operator clones it again from the primary.

## 5. Upgrades without downtime

An OG Doc release changes component versions; the chart deploys their images with a rolling update.

1. **Read the release notes** (`CHANGELOG.md`): security fixes name the closed ids, and a release with a
   contract step says so.
2. **Upgrade** with the migration Jobs on:

   ```bash
   helm upgrade <release> infra/k8s/dms -n <namespace> -f <your values> \
     --set migrations.preUpgradeJob.enabled=true \
     --set-json 'migrations.preUpgradeJob.services=["audit-service", …]'
   ```

   Every listed service's new image migrates its schema once, before any pod is replaced. A failing
   Job stops the upgrade, and the old release keeps running. The steps are additive (new tables and
   columns), so the old pods work with the new schema while the new ones start.
3. **Contract steps** (dropping a column, `NOT NULL`) run only up to `migrations.contractUpTo.<service>`.
   Set it in a **later** upgrade, once no pod of the previous release runs any more.
4. **Check:** `scripts/k8s/smoke-check.py --hardened`. Every service reports its last migration step in
   `/healthz`.

Rolling updates start the new pod before the old one stops. Every pod pauses 5 s before it stops
(`shutdown.preStopSeconds`), and the gateway retries a request once on another instance if the one it
picked is going away. For node maintenance, give the services two replicas and a PodDisruptionBudget
(`podDisruptionBudget.enabled`). Details: [`rolling-updates.md`](rolling-updates.md).

## 6. Reorganisation after an organisational change

When departments merge or split, a **reorganisation run** moves the files and sets the new responsible
unit (admin-ui „Reorganisation", `dms reorg`; role `domain-admin-reorganisation`):

1. a mapping (folder → new parent, new unit), then a **dry run** that changes nothing;
2. the start, under four eyes if `reorg.run.start` is configured so;
3. the run, in batches, with the starter's rights; rights follow the new place;
4. the report: per kind done, failed and skipped, and re-issued reference numbers.

A run that ends `completed_with_errors`, for example after a database failover, is started again and
then retries only the failed items. NRW's volume (3,000 files, 9,000 cases, 10,000 documents) took
about 8 minutes on kind. Details: [`docs/services/reorg-service.md`](../services/reorg-service.md).

## 7. Vulnerabilities and fix deadlines

OG Doc commits to fixing vulnerabilities in its components within 48 hours (critical), 7 days (high),
30 days (medium) and 90 days (low): [`docs/security/schwachstellen-fristen.md`](../security/schwachstellen-fristen.md).
There is no LTS line: the fix is the update to the current release (section 5).

- The installation scans itself daily. `dms vulnerabilities findings` and admin-ui „Schwachstellen"
  show each finding's deadline.
- The default rule „Überfällige Schwachstellen" alerts when a finding is overdue. That usually means a
  release with the fix exists but isn't installed yet.
- Air-gapped installations keep the vulnerability database current by importing it
  (`dms vulnerabilities database import`).

## 8. Checking and rehearsing

- **`scripts/k8s/smoke-check.py --hardened`** after every install and upgrade: workloads and migration
  state, the API through the gateway, the NetworkPolicies, mTLS on every edge, TLS to every shared
  component, documents encrypted at rest.
- **`scripts/k8s/ha-db-check.py`:** a failover (write pause and lost commits) and a point-in-time
  restore.
- **`scripts/k8s/rehearsal.py`:** everything above in one run, as in P105-S64. The smoke check runs
  before and after. In between come an upgrade to new component versions with the migration Jobs and
  every Deployment replaced once more (the API polled throughout by a meshed client), a reorganisation
  of NRW's volume with the database primary killed midway, and the encryption status. It writes the
  image tags it set to `loadtest/results/rehearsal-tags.yaml`: pass that file as the last `-f` to later
  upgrades on the same cluster.

**Rehearsed on kind, 7 December 2026** (raw data
[`rehearsal-kind-2026-12-07.json`](rehearsal-kind-2026-12-07.json)):

| Step | Result |
|---|---|
| Smoke check before and after | 20/20 each |
| Upgrade with 29 migration Jobs | 140–221 s; every Deployment on its new tag, every schema on its last step |
| API during the upgrade (a request every 0.5 s) | 311 of 311 answered (final pass) |
| Every Deployment replaced once more (33 in 52 s) | 133 of 133 answered |
| Reorganisation of NRW's volume, primary killed at 22 % | 22,018 of 22,030 at once, the 12 that failed in the write pause on the second start; samples correct; about 9 minutes |
| Encryption at rest | 20,017 copies, all on the current master key, none in plaintext |
| Fixity check after the failovers | 200 of 200 copies correct |

**Found and fixed on the way:**

- **Single failed requests in a rolling update.** In the first pass, 3 of 445 requests failed while
  30 images were replaced. The gateway cached pods that were already stopping. Since gateway 1.1.1 it
  retries once on another instance, and every pod pauses 5 s before it stops
  (`shutdown.preStopSeconds`).
- **A client holding one connection** to the gateway's ClusterIP still got a single 502 when a gateway
  pod stopped (1 of about 90 requests per gateway restart). Ingress controllers and meshed clients
  balance per endpoint and weren't affected: 4 of 4 gateway restarts without a failed request.
  **Put the ingress controller in the mesh,** or let such clients retry idempotent requests.
- **A reorganisation run through a failover** ends `completed_with_errors` with the few items that
  failed in the write pause (7–12 per pass). A second start retries only those; plan it in.

**After maintenance** (found in P106-S6): Kubernetes doesn't move pods back when a drained node
returns. After a drain, every two-replica service may sit on the remaining nodes, and losing one of them
takes both replicas. Restart the multi-replica Deployments afterwards (`kubectl -n <ns> rollout restart
deploy/<name>`, spread by `topologySpread`), or run a descheduler.

**Measured on kind, three nodes** (P106-S6, `docs/operations/multi-node-kind-2026-12-10.json`):
- a drained worker: 1787 of 1787 requests answered;
- a worker stopped hard: 959 of 959 answered, longest gap 3 s, all back 51 s after it returned;
- gone while their node was down: MinIO (uploads and downloads), import- and integration-service, one
  of three NATS servers (the quorum held).

**Several nodes** (P106-S5): spread the replicas (`topologySpread` with `DoNotSchedule`), give the
hot-path services two replicas with budgets (P106-S5b), and run Linkerd in HA mode. Outside HA mode its
injector webhook lets pods start without a proxy while the injector moves. Run NATS as a cluster
(`nats.cluster.enabled`, three servers, P106-S5c). Since P106-S5c the services also start and answer
without NATS; meanwhile events can't be published (503). Switching on starts with empty streams: do it
when no events are pending.

## 9. Limits

- **One node:** kind ran on one machine. Node failures, zones and real network latency weren't part of
  it. The numbers show behaviour, not capacity.
- **Geo-redundancy** is described (`backup-restore.md`), not built.
- **Compose stays plain:** mesh, TLS and the HA database are Kubernetes features; the Compose stack is
  for development and small single-host installations.
- **No LTS line** (ADR 0289 Decision 6); NRW's LTS requirement stays unmet.
