# 0290 — Fault tolerance and Kubernetes hardening

**Status:** accepted and built (planning round 2026-12-07; P106-S1 to P106-S6, phase 106 closed in P106-S6)
**Context:** Phase 106. The kind rehearsal of candidate 7 (P105-S64, [ADR 0289](0289-operations-hardening-scoping.md))
and the planning round after it found that transient faults reach clients as server errors, and that
the chart can't keep some services' data.

## Context

- **Faults became 500:**
  - While the CloudNativePG primary failed over, reorg-service's rights check timed out after 30 s
    and the client got `500 Internal Server Error`.
  - document-service's writes on lost connections ended the same way.
  - 96 permission-client calls in 28 services let httpx's transport errors through, and no service
    mapped a lost database connection.
  - A killed primary's connections have no peer any more, so a statement waited for the operating
    system's TCP timeout (minutes).
- **Not resilient:** the storage CronJobs retry for about 6 s, which a 25 s write pause outlasts.
  Verification commits only at the end of its 200-object sweep.
- **Data loss on Kubernetes:**
  - The chart can't mount volumes per service, so audit-service's deletion ledger is lost on every
    pod restart.
  - import-service's and integration-service's exchange folders have no mount either.
- **Unprotected read:** `GET /deletion-register` has no permission check.
- **No gate:** fleet's verify step doesn't read the schema state services report since ADR 0260.
- **Chart:** no topology spread or anti-affinity, so a multi-node run would test nothing.

## Decision

1. **Transient faults answer 503 with `Retry-After`** (P106-S1).
   - **Where:** one shared exception handler in `dms_common.faults`, registered by
     `setup_observability`, which all 35 services call.
   - **What counts as transient:** httpx transport errors and an upstream's own 502/503/504. From
     the database: a refused connection or a timeout (asyncpg raises them bare), an invalidated
     connection, and SQLSTATE class 08, 25006 (read-only: a demoted primary) and 57P01–57P03.
   - **What stays 500:** everything else.
   - **No retries in this handler:** writes aren't idempotent in general, so the caller decides.
2. **Fail fast:**
   - **Database:** asyncpg gives up on a connect after 10 s and on a statement after 60 s
     (`DMS_DB_CONNECT_TIMEOUT_SECONDS`, `DMS_DB_COMMAND_TIMEOUT_SECONDS`). The one-off `migrate`
     command lifts the statement limit, since a migration step may run longer. A step run at service
     start-up stays bounded: long steps belong in the pre-upgrade Job.
   - **Permission checks:** the permission client waits 3 s for a connection and 10 s for an answer
     (it was 30 s).
3. **The storage jobs ride out a failover** (P106-S2).
   - curl retries long enough (connection refused included) inside the jobs' deadline.
   - Verification and replication commit per object.
4. **Volumes per service** (P106-S3):
   - `extraVolumes`/`extraVolumeMounts` per service;
   - PVCs for audit-service's ledger and the exchange folders;
   - `GET /deletion-register` behind a permission. The other unprotected reads are reviewed against
     tenants on a shared platform.
5. **Fleet gate on the schema state** (P106-S4): a rollout's verify step reads `/healthz` `schema` and
   stops when a tenant doesn't converge. Rollout progress gets a `/metrics` endpoint.
6. **Several nodes** (P106-S5): optional topology spread or soft anti-affinity in the chart,
   CloudNativePG anti-affinity, a kind cluster with two workers, and a rehearsal with a drain and a lost
   node.

## Consequences

- **What callers see:** a failover is now a `503` for its duration. reorg-service retries failed
  items, curl in the CronJobs retries `5xx`, and the gateway's own retry (ADR 0289) covers refused
  connections to its upstreams.
- **Errors stay distinct:** a real bug is still a 500 with a traceback in the log. A transient fault
  logs one `transient_fault` warning with its kind and target.
- **Possible regressions:**
  - A statement over 60 s fails where it used to finish. Today no request path is known to need that.
    The setting can be raised per service through the environment.
  - A permission check slower than 10 s now fails; under the measured load checks take milliseconds.

## Built in P106-S1 — faults become 503

- **The handler:** `dms_common.faults` (`register_fault_handlers`, `is_transient_db_error`), called by
  `setup_observability`. A handler a service registers itself takes precedence (cmis-connector's for
  `HTTPStatusError`).
  - **Measured first,** against PostgreSQL and asyncpg. A refused connect arrives as a bare
    `ConnectionRefusedError`. A connect or statement timeout arrives as a bare `TimeoutError`, not
    wrapped by SQLAlchemy. A terminated backend arrives as `DBAPIError` with `connection_invalidated`.
    The handler therefore catches `ConnectionError` and `TimeoutError` as well as `DBAPIError`.
- **Fail fast:**
  - `dms_db_base.timeout_settings()`: connect 10 s, statement 60 s, both from the environment;
    `migrate_cli` sets the statement limit to 0.
  - `dms_permission_client.client.DEFAULT_TIMEOUT`: 10 s, connect 3 s.
  - Versions: dms-db-base 1.1.0, dms-permission-client 1.0.1. dms-common was already at 1.2.0 since
    release 1.0.1, and every service has been raised since then.
- **Tests:**
  - dms-common: 17 new; transient faults give 503, real errors stay 500, a later service handler wins,
    `setup_observability` registers the handlers.
  - dms-db-base: 5 new; a real statement over the limit, an unreachable server, the `migrate` command
    lifting the limit.
  - dms-permission-client: 1 new.
  - Smoke tests in reorg-service (a timed-out rights check), folder-service (lost and refused database
    connection, a refused permission check) and document-service (a database timeout).
- **Live on kind:** a meshed client polled folder-service and reorg-service through the gateway every
  0.5 s, and the primary was killed after 12 s. There was **no 500**: 20 × 503 with `Retry-After`,
  2 × 504, and 3 requests that outlasted the client's own 5 s while waiting for a connection. All
  requests were answered again after 27 s.

## Built in P106-S2 — the storage jobs survive a failover

- **storage-service:** `replication.verify_pending` and `process_pending` commit per object or copy.
  - A new test interrupts the sweep at the second object; the first stays verified.
  - The counter-check passed: without the commit, the test fails.
- **Chart:**
  - `storageCronJob.retry` (8 attempts, 5 s apart, within the first 90 s, `--retry-connrefused`) for
    the replication, verification and encryption calls;
  - verification's and encryption's `activeDeadlineSeconds` from 300 to 420 s, for one retried call;
  - chart test `test_storage_cronjob_retry.py`.
- **Live on kind:** the CloudNativePG primary was killed, and one second later a verification and a
  replication job were started from their CronJobs.
  - Both completed after 37 s, in their first pod, with no restart.
  - Replication's call got four `503`s and succeeded on the fifth attempt.
  - Verification's call waited out the switch and checked 200 objects, all correct.
  - Not exercised live: the encryption job. Its call has the same retries (chart test).

## Built in P106-S3 — volumes per service and read protection

- **Chart:**
  - `persistence` (chart-made claims kept on uninstall, or `existingClaim`), `extraVolumes`,
    `extraVolumeMounts` and `strategy` per service;
  - a ReadWriteOnce claim makes the Deployment `Recreate`;
  - default claims: audit-service `deletion-ledger`, import-service `workspace` (and
    `DMS_WORKSPACE_DIR` there, it was `/tmp`), integration-service `uebergabe` and `fvdaten`;
  - chart test `test_service_volumes.py`.
- **The deletion registers** of document-, folder- and case-service need `admin.deletion` or
  `admin.retention` (`DELETION_REGISTER_READERS`, `has_any_permission` in dms-permission-client).
  admin-ui shows the page only with one of them; `scripts/test-restore.sh` sends a reader principal.
- **The other unprotected reads, reviewed:**
  - registry-service's `GET /instances`, `/instances/{type}` and `/replicas` describe the topology
    (addresses, versions). Every signed-in user could read them through the gateway.
  - Now a request the gateway forwarded needs `admin.monitoring`. The gateway marks every forwarded
    request with `X-DMS-Client-IP` and replaces a client's own.
  - The services' own lookups come without that marker and stay ungated: the gateway's resolver, the
    registry clients, monitoring.
  - admin-ui's „Registry" page needs `admin.monitoring` too.
  - Left as they are, by documented decision: the „everyone" grants (`ocr.*`, `users.lookup`),
    `/license-components` (no topology), and `GET /cases/due-for-archival` (ids for archival-service,
    ADR 0070).
- **import-service:** the baseline's column statements moved from `models.py` (`MIGRATIONS`) into
  `migrations.py` (`_BASELINE_STATEMENTS`), next to the released step `import-0001`, so appending to
  them can't silently change it. The tests run the runner itself.
- **Found, not changed:** the service images run as root, and the chart sets no `securityContext`.
  The new volumes need no `fsGroup` therefore; running as non-root is a hardening step of its own.
- **Live on kind:**
  - the claims are bound and the three Deployments are `Recreate`;
  - a marker in `/deletion-ledger` survived an audit-service restart (removed again);
  - through the gateway, users-admin got 403 from all three deletion registers and the three registry
    reads;
  - the registry logged no other 403, so no internal reader was cut off;
  - `smoke-check.py --hardened` 20/20.

## Built in P106-S4 — fleet gate on the schema state

- **registry-service `GET /schema/summary`** (`schema_status.py`): it asks every active instance's
  health endpoint with a 3 s timeout (the stored `health_endpoint`, read at last) and sums up per type:
  the last steps, pending and waiting contract steps, and unreachable instances.
  - **Converged** means every instance answered, all on one last step, with nothing pending. Waiting
    contract steps are reported but don't hold a rollout: they belong to a later upgrade.
  - Types and step ids only. It is gated by the fleet-agent key like `/replicas/summary`, and public
    at the gateway for GET.
- **fleet-management:**
  - the status carries `schema_summary`;
  - a `verify` step answers `retry_later` naming the types that haven't converged;
  - an installation without the endpoint (older version) is checked as before.
- **`GET /metrics`** on fleet-management: `fleet_rollouts{status}`,
  `fleet_rollout_installations{rollout_id,status}` and `fleet_rollout_progress_ratio{rollout_id}`,
  rendered from the tables on every scrape. The service gets `prometheus-client`.
- **Found and fixed:** registry-service never got `DMS_FLEET_AGENT_API_KEY`, in Compose or in Helm.
  So `/replicas/summary` (P87-S3) was always closed, and the fleet overview never showed replica
  health. The same dev value as license- and config-service is now set.
- **Live on kind:**
  - without the key `403`;
  - with it, all 33 service types converged (29 with a schema), no contract steps waiting;
  - while document-service was restarted it stayed converged throughout. Old pods deregister before
    stopping, and both images share the last step, so there was no false alarm.
  - fleet-management doesn't run on kind; its gate and metrics are covered by tests (an installation
    whose schema hasn't converged held at `retry_later`, then moved on).

## Built in P106-S5 — several nodes

- **Chart:**
  - `topologySpread` (off by default; `maxSkew`, `topologyKey`, `whenUnsatisfiable`,
    `nodeTaintsPolicy: Honor`, `matchLabelKeys: [pod-template-hash]`), overridable per service;
  - CloudNativePG pod anti-affinity (`postgresql.cloudnativepg.affinity`, preferred);
  - chart test `test_topology_spread.py`.
- **kind:**
  - `cluster-multi.yaml` (control plane and two workers) and `values-multi.yaml` (hard spread,
    permission-service with two replicas and a budget);
  - `DMS_K8S_MULTI_NODE=1 scripts/k8s/kind-up.sh` checks the inotify limit first;
  - `mesh-up.sh` installs Linkerd in HA mode there.
- **`scripts/k8s/rehearsal.py --multi-node`:** spread, a drain while the API is polled, and a node
  stopped hard for a fixed window. The probe is pinned to the control plane.
- **Three runs on kind** (`docs/operations/multi-node-kind-2026-12-07.json`) found:
  1. **Services exited when the database or NATS was unreachable at start-up.** Kubernetes' growing
     restart back-off (up to 5 minutes) then kept them down long after the database was back.
     - Fixed: `MigrationRunner.run()` waits for the database (`wait_for_database`,
       `DMS_DB_STARTUP_WAIT_SECONDS`, 240).
     - The event-bus client waits for NATS (`DMS_NATS_STARTUP_WAIT_SECONDS`, 240) and then
       reconnects without a limit; nats-py's default gave up after about two minutes.
     - nats-py retries an initial connect forever while `max_reconnect_attempts` isn't positive,
       even without `allow_reconnect`. So the first attempt uses one retry, and the limit is lifted
       once connected.
  2. **The mesh was bypassed silently.** The single proxy injector sat on the drained node; Keycloak
     and Redis, recreated meanwhile, started without a proxy (webhook `failurePolicy: Ignore`) and
     talked in plaintext. The smoke check caught it.
     - Fixed: Linkerd HA mode (two controllers, `failurePolicy: Fail`).
     - linkerd-viz needs a restart after that upgrade, which `mesh-up.sh` now does.
  3. **Soft spreading didn't hold:** after a rolling restart all two-replica services sat on one
     node. Fixed: `DoNotSchedule` for several nodes, with cordoned nodes not counted.
  4. **A single-instance permission-service** on the request path left a gap of about 30 s when it
     moved. It now runs twice on kind; the general rule is P106-S5b (user request).
  5. **NATS is a single point of failure, and the services can't start without it.** On kind its
     local volume can't leave a drained node. Every pod restarting meanwhile gave up after 240 s, the
     API failed although the hot-path services were redundant, and the drain timed out. This is
     P106-S5c (user decision): starting without NATS, and NATS as a cluster.
  6. **A CloudNativePG instance that was primary when its node was lost couldn't rejoin.** It had
     timeline 1 while the cluster was on 3. It was rebuilt by deleting its claim and pod; the
     operator guide names the step.
  7. **kind's local-path storage pins every claim to its node** (NATS, MinIO, audit-service,
     integration-service, database instances). Draining such a node can't move them. With network
     storage they would move.
- **Script fixes found on the way:** waiting for a namespace still terminating; a node-loss window
  that starts counting only once the node is noticed; retries for `kubectl exec` into a pod that is
  moving; a probe without requests now fails.
- **State:** run 3 passed spread and smoke 20/20 before and after. The drain and the node loss fail
  for finding 5 (and 7 on kind).

## Built in P106-S5b — hot-path services redundant

User request (2026-12-07): services most requests pass through should run with two pods anyway.
- **`dms_db_base.exclusive(engine, name, *, wait=False)`:** a tick of a background loop runs on one
  replica at a time. It holds a PostgreSQL session-level advisory lock on a connection of its own;
  the lock is released when the tick ends, and PostgreSQL drops it with a dead replica's connection.
  `wait=True` waits for the holder instead, for start-up work.
- **Loops reviewed and locked:**
  - folder-service: retention.
  - auth-service: superuser expiry, tracking retention, directory reconcile (now
    `_directory_reconcile_tick`) and directory group mirror. Its first-start work (federation
    identity, signing key, technical accounts) runs under a waiting lock, since two replicas on a
    first start would both insert and one would crash once.
  - registry-service: the replica tick. The other replica refreshes only its gauges
    (`refresh_replica_gauges`).
  - permission-service has no such loop; it has been built for replicas since P95.
- **Chart default:** permission-, folder-, auth- and registry-service with `replicas: 2` and a
  PodDisruptionBudget (`minAvailable: 1`). The connection budget grows by about 60, to under 400 of
  500. kind's `values-multi.yaml` no longer needs its own permission override. Compose keeps one
  instance each.
- **Not:** audit- and integration-service keep one replica; their ReadWriteOnce volumes aren't shared.
- **Tests:**
  - dms-db-base: 4 new tests with two engines as two replicas — only one runs a tick, overlapping
    ticks do the work once, an error releases the lock, `wait` serialises;
  - chart test for replicas and budgets;
  - the four service suites green.
- **Live on kind** (three nodes):
  - after the upgrade each of the four services ran twice, on both workers;
  - one pod of each was deleted in turn while a meshed client polled the API: **250 of 250
    requests answered**, the longest gap 1.0 s (about 30 s with a single permission-service in S5);
  - sampling the advisory locks didn't catch a holder (the ticks take milliseconds); exclusivity is
    shown by the library tests against PostgreSQL.
- The machine had been rebooted, so `fs.inotify.max_user_instances` was back at 128 and kind-up
  refused the multi-node mode. The upgrade ran through `helm upgrade` directly; the running cluster
  stayed healthy.

## Built in P106-S5c — NATS without a single point of failure

User decision (2026-12-07), after the multi-node runs of S5.
- **Services start and answer without NATS** (dms-eventbus-client):
  - `connect()` waits up to `DMS_NATS_STARTUP_WAIT_SECONDS` (now 10 s, was 240). Without NATS it
    returns anyway, and a background task keeps connecting.
  - Subscriptions made meanwhile apply once connected.
  - Publishing and the dead-letter reads raise `EventBusUnavailableError`, a `ConnectionError`, so
    `dms_common.faults` answers 503 instead of the start failing.
- **Streams on several servers:** `ensure_stream` creates a service's stream, the DLQ and the replay
  stream with `DMS_NATS_STREAM_REPLICAS` copies. An existing stream with fewer copies is raised (a
  release moving from one NATS server to a cluster).
- **Chart `nats.cluster`:** off by default (one server, as before). On, it runs a StatefulSet of three
  servers:
  - one claim each, joined as one JetStream cluster (routes over a headless service that publishes
    addresses before readiness);
  - preferred anti-affinity, optional tolerations, a PodDisruptionBudget of `maxUnavailable: 1` (the
    quorum);
  - `DMS_NATS_STREAM_REPLICAS=3` to the services.

  Switching on starts with empty streams; pending events of the single server aren't moved. kind's
  `values-multi.yaml` switches it on, with a toleration for the control plane, so the three servers
  sit on three nodes.
- **Smoke check:** counts the NATS client connections over every server.
- **Found in the drain and fixed:** gateway-service's rate limiter answered every request with 500
  while Redis (a single instance) moved. `redis.exceptions.ConnectionError` isn't Python's
  `ConnectionError`, so the S1 handler didn't catch it. The limiter fails open now: it logs once per
  30 s and lets requests through. Keycloak's brute-force detection still guards sign-ins.
- **Tests:**
  - dms-eventbus-client 29 (+3): a start without NATS, then a deferred subscription and delivery
    once connected; dead-letter reads while away; stream replicas created and raised;
  - gateway-service 50 (+1, an unreachable Redis lets requests through);
  - chart tests 34 (+2, `test_nats_cluster.py`);
  - audit-, search- and notification-service green.
- **Live on kind** (three nodes; only the six images the check needs rebuilt, at low I/O priority and
  loaded to the two workers only — the user asked to keep the disk write load low):
  - the NATS cluster formed (meta leader, three peers);
  - the streams of the rebuilt services and REPLAY have three copies; services on older images keep
    one until their next image;
  - **a worker drained in 8 s while a meshed client polled the API: 644 of 645 requests answered,
    longest gap 4 s.** The first drain in this session still had 20 × 500 from the rate limiter
    (fixed above). In S5 run 3, 416 of 433 failed.
  - Still missing after the drain: audit- and integration-service and one NATS server. Their kind
    volumes are pinned to the drained node; NATS keeps its quorum with two of three.
- **Open (for S6):**
  - one request got 401 „Token-Validierung fehlgeschlagen" during the drain. Probably the gateway
    couldn't reach its key source while Keycloak moved; it should be a 503.
  - Redis and Keycloak still run once.

## Built in P106-S6 — live verification and phase close

- **The run on kind** (`docs/operations/multi-node-kind-2026-12-10.json`): three nodes, with
  everything of S1 to S5c in place. No images were rebuilt, to keep the disk load low (user request).
  - **Drain of a worker: 1787 of 1787 requests answered**, longest gap 0.5 s. The drain itself hit its
    600 s timeout; a pod bound to a local volume of the node couldn't be evicted. The PDBs of the
    database and of NATS were involved; it wasn't isolated further.
  - **A worker stopped hard, after rebalancing: 959 of 959 answered**, longest gap 3 s. That worker
    carried a database instance, MinIO, a NATS server and one replica of every hot-path service. All
    was back 51 s after the node returned.
  - The same node loss *before* rebalancing failed 717 of 727 requests. After the S5c drain every
    two-replica service sat on the remaining worker: Kubernetes doesn't rebalance after an uncordon.
    **Finding:** after maintenance, restart the multi-replica Deployments (`kubectl rollout
    restart`), or run a descheduler. The operator guide says so.
  - **Gone while their node is down:** import-service and integration-service (one replica,
    ReadWriteOnce), MinIO (uploads and downloads fail meanwhile) and one NATS server (the quorum
    holds). On kind their local volumes are pinned to the node.
  - Smoke checks: `--hardened` 16/16 alone and 20/20 at the end. The run's first smoke check failed
    in its network probes only: the previous test's probe namespace was still terminating.
- **Not a product fault:** S5c's single 401 during a drain was the probe's own access token running
  out (about five minutes). The probe now signs in again and repeats the request.
- **Full regression:** see PROGRESS (P106-S6).
- **Left open, beyond this phase:**
  - Redis, Keycloak and MinIO each still run once;
  - import- and integration-service keep one replica until their storage is shared;
  - no descheduler;
  - a drain with pinned local volumes doesn't finish on kind.

