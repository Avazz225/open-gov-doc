# integration-service

**Responsibility:** what OG Doc offers to other systems and that isn't a person's work. Since P105-S33:
webhook subscriptions for Fachverfahren — signed HTTP callbacks when documents, folders or cases change,
only for objects the subscribing machine client may read. Since P105-S34: the OData v4 read endpoint.
Since P105-S35: „An Fachverfahren übergeben“ (hand-over targets and transfers). The FVDaten exchange
follows here ([ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md),
Decision 4).
**Concept reference:** 3.5 (API surface), 10.1 (sensors); ADR 0287
**Own Postgres schema:** `integration` (role `svc_integration`)
**Port:** 8036 (compose host port; 8000 in the container)

## Model

- `webhook_subscription`: id `whsub_…`, owner (a machine client's principal), description, URL, event
  types, optional scope (`scope_folder_id` with its subtree, `scope_object_type_id`, `scope_case_id`),
  `active`, `paused_reason`/`paused_at`, the signing secret and, for 24 h after a rotation, the previous
  one (both encrypted with AES-256-GCM under `DMS_INTEGRATION_SECRETS_KEY`), `consecutive_failures`.
- `webhook_delivery`: id `msg_…` (= the `webhook-id` header, the same on every retry), subscription,
  event id (unique per subscription), event type, body, status `pending|succeeded|failed`, attempts,
  `next_attempt_at`, last status code or error, `is_test`.
- `webhook_attempt`: one row per HTTP attempt with status, error, duration and the first 500 characters
  of the answer.

## API (beta, `X-DMS-Principal`)

A machine client (registered in permission-service's `machine_principal`) manages its own subscriptions.
A principal with `admin.user_management` manages all of them and creates them for a client with
`owner_principal`. Everyone else gets `404` for a subscription that isn't theirs.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/webhooks/event-types` | the 21 subscribable events with label and object type |
| `GET`/`POST` | `/webhooks/subscriptions` | list (admin: all, `?owner_principal=`), create (`201` with `secret`, shown once) |
| `GET`/`PATCH`/`DELETE` | `/webhooks/subscriptions/{id}` | read, change (`active: true` also clears a pause), delete with its log |
| `POST` | `/webhooks/subscriptions/{id}/secret` | new secret; the old one signs alongside for `webhook_previous_secret_hours` (24) |
| `POST` | `/webhooks/subscriptions/{id}/test` | sends a `webhook.test` event once and returns the delivery |
| `GET` | `/webhooks/subscriptions/{id}/deliveries` | delivery log, newest first (`status`, `limit`, `offset`) |
| `GET` | `/webhooks/deliveries/{id}` | one delivery with body and all attempts |
| `POST` | `/webhooks/deliveries/{id}/redeliver` | a finished delivery again, with a fresh schedule (`409` while pending or for a test) |
| `GET`/`POST` | `/webhooks/subscriptions/export` / `/import` | config-service's category `webhook_subscriptions`, never a secret; import checks each entry like a save and reports `errors` |

Validation on save: known event types, `http`/`https`, the outbound guard (`dms_common.outbound`;
private networks only when listed in `DMS_INTEGRATION_ALLOWED_NETWORKS`), the owner a machine client.

## Delivery

1. A NATS event (`document.>`, `folder.>`, `case.>`; durable consumers `integration-service-webhooks-*`,
   `deliver_new`) is mapped to a public event type. Unmapped ones are ignored.
2. For each active subscription with that type: the scope is checked against the object's folder and
   type (document-service as the trusted reader `integration-service`; folder-service
   `/folders/{id}/meta` and `/subtree-ids`), then the owner's read right (permission-service, fail
   closed, once per owner and event).
3. A delivery row is inserted (`ON CONFLICT DO NOTHING` per subscription and event).
4. The worker claims due rows (`FOR UPDATE SKIP LOCKED`, lease `delivery_lease_seconds`) and sends:

```
POST <url>
content-type: application/json
user-agent: OG-Doc-Webhooks/1
webhook-id: msg_…
webhook-timestamp: <unix seconds>
webhook-signature: v1,<base64 HMAC-SHA256(secret, "<id>.<timestamp>.<body>")> [v1,<previous>]

{"type":"document.created","timestamp":"…","data":{"event_id":"…","object_type":"document",
 "object_id":"…","folder_id":"…","case_id":null,"object_type_id":7,"version":1}}
```

The secret is `whsec_` + base64 of 32 bytes; the HMAC key is the decoded part. Receivers verify with any
Standard Webhooks library and should reject timestamps older than 5 minutes.

- **2xx** is success. Anything else, a timeout (`webhook_timeout_seconds`, 15) or a refused target is a
  failed attempt; redirects are not followed.
- **Schedule** (`webhook_retry_schedule_seconds`): after 5 s, 5 min, 30 min, 2 h, 5 h, 10 h and 6.5 h —
  8 attempts over about 24 h, then `failed`.
- **Pause:** after `webhook_pause_after_failed_deliveries` (3) failed deliveries in a row, or at once on
  `410 Gone`. Pending deliveries of a paused subscription wait; resuming continues them.

## OData read endpoint (P105-S34)

`/odata/` (through the gateway: `/api/integration-service/odata/`), OData 4.0, read-only, JSON with
minimal metadata; the user guide is [`docs/api/odata.md`](../api/odata.md). Not in the OpenAPI contract
(`$metadata` describes it).

- **Entity sets:** `Akten`, `Dokumente`, `Vorgaenge`, and one per object type (`applies_to` document or
  folder) with its attributes as typed properties (`odata_model.py`; names as in the CMIS ids of S31).
  The object types come from object-type-service, cached `odata_metadata_cache_seconds`.
- **Query:** `$filter` and `$orderby` are parsed and type-checked with `libs/dms-odata`, resolved to the
  owner's keys (`title`, `attr:<name>`, …) and sent as a JSON tree to the owner's service-only
  `POST /odata/scan` (document-, folder-, case-service), which compiles it to SQL over its own whitelist.
  Owners show only what their listings show (not trashed, not quarantined, not destroyed, not the root).
- **Rights:** every scanned row is batch-checked for the caller (`document.read`, `folder.read`,
  `case.read` on the object; fail closed: a failed check answers `503`, never shows rows). Unreadable
  and unknown keys both answer `404`.
- **Paging:** a page is filled from scan chunks (100–2,000 rows) up to `odata_scan_budget` scanned
  rows; `@odata.nextLink` carries the scan offset reached plus the remaining `$skip`/`$top` as an
  opaque `$skiptoken`, so no readable row is lost or repeated. Page size `odata_page_size`, at most
  `odata_max_page_size` via `Prefer: odata.maxpagesize`.
- **`$count`** scans and checks every matching row, up to `odata_count_max_rows`.
- **`$expand=Dokumente`** on `Akten` (and on one Akte): readable documents per folder, at most
  `odata_expand_max_per_entity`.
- **Errors** in OData form `{"error": {"code", "message"}}`: `400` bad options, `401` no principal,
  `404`, `406` `$format` other than JSON, `501` unsupported options, `503` an owner or the permission
  check unreachable.

## „An Fachverfahren übergeben“ (P105-S35)

Users send documents — one, a folder's or a case's — to a hand-over target; the UI parts are in
user-ui (`HandoverModal`, `HandoverHistory`) and admin-ui (`HandoverTargets`).

- **Model:** `handover_target` (`hot_…`: name, description, `transport` `http`|`folder`, `url` or
  `exchange_path`, `allowed_object_type_ids`, `allowed_folder_ids` (with subfolders), `allowed_roles`,
  the encrypted signing secret of an HTTP target, `active`); `handover_transfer` (`hov_…`: target and its
  name, requester, context, options, optional `responsibility_note`, `status`
  `pending|sent|acknowledged|failed`, attempts, `skipped_count`, the files sent and what was missing,
  error, HTTP status, the receiver's acknowledgement); `handover_transfer_document` (document id and
  title per transfer, for each document's history).
- **Rights:** the capability `integration.handover` (seeded role `handover-users`) and, if the target
  names roles, one of them; `folder.read`/`case.read` on the context and `document.read` on each
  document. A single unreadable document is `404`; in a folder or case unreadable documents and those
  the target doesn't allow are left out and counted, never named. Targets are managed with
  `admin.user_management`.
- **Documents and files:** from document-service's `POST /odata/scan` (not trashed, not quarantined),
  case-service's service-only `GET /cases/{id}/document-ids`, then read as this service: the current
  version's content, the PDF version as rendering-service's `pdf_archive` rendition (a PDF original stands
  in, and isn't sent twice when the original goes along). Missing files are listed in the manifest. At
  most `handover_max_documents` (500) documents and `handover_max_bytes` (500 MB).
- **HTTP transport:** one multipart POST: part `metadata` (`metadata.json`, the manifest), parts
  `file1…n`. Signed with Standard Webhooks headers over the whole body (`webhook-id` = transfer id), plus
  `x-og-doc-transfer`; outbound guard, no redirects, `handover_timeout_seconds` (120). 2xx is `sent`; a
  JSON answer `{"status": "acknowledged", "reference": "…"}` makes it `acknowledged`.
- **Exchange-folder transport:** `<handover_exchange_root>/<exchange_path>/<transfer id>/` with
  `<document id>/<file>` and `manifest.json`, written as `.<id>.partial` and renamed when complete. The
  path is relative and without `..`. Compose mounts the volume `handover-exchange` at `/srv/uebergabe`;
  the Helm chart mounts none (mount the share yourself, or use HTTP targets).
- **Manifest:** transfer id, time, sender (product, installation, requester), target, context, the note,
  per document its files (`ref`, name, kind `original|pdf`, content type, size, SHA-256) and — with
  metadata chosen — title, folder, object type, version, attributes, creator, times and a user-ui link;
  `missing`.
- **Execution:** in the background, `handover_concurrency` (4) at a time; a transfer still `pending`
  `handover_stale_minutes` after a restart is marked failed. Retry is manual (requester or admin).
- **API:** `GET/POST /handover/targets`, `GET/PATCH/DELETE /handover/targets/{id}`,
  `POST /handover/targets/{id}/secret` (admin); `GET /handover/targets/available?kind=&id=`;
  `POST /handover/transfers` (`202`); `GET /handover/transfers?document_id=|case_id=|mine=true` (else
  admin), `GET /handover/transfers/{id}` and `POST …/retry` (requester or admin). The transport `xdomea`
  is refused until FVDaten (S37).
- **Events:** `integration.handover.target_created|updated|deleted|target_secret_rotated`,
  `integration.handover.requested|sent|acknowledged|failed|retried`, and
  `integration.handover.responsibility_changed` with the case as subject.
- **Sensor:** `integration.handover.transfers_failed_24h` (health).

## Events

- Published (stream `integration`, audited): `integration.webhook.subscription_created|updated|deleted`,
  `integration.webhook.secret_rotated`, `integration.webhook.subscription_paused`,
  `integration.webhook.delivery_failed`, `integration.webhook.redelivered`.
- Consumed: `document.>`, `folder.>`, `case.>`.

## Sensors (Concept 10.1)

| Sensor | Group | Meaning |
|---|---|---|
| `integration.webhooks.subscriptions_paused` | health | subscriptions paused by failures — alert rule: `> 0` |
| `integration.webhooks.deliveries_pending` | capacity | deliveries waiting or being retried |
| `integration.webhooks.deliveries_failed_24h` | health | deliveries that failed for good in the last 24 h |

Plus the standard HTTP sensors.

## Settings (`DMS_…`)

`INTEGRATION_SECRETS_KEY` (base64 of 32 bytes; required in production), `INTEGRATION_ALLOWED_NETWORKS` (JSON
list of CIDRs), `WEBHOOK_CONSUMER_ENABLED`, `WEBHOOK_RETRY_SCHEDULE_SECONDS`,
`WEBHOOK_PAUSE_AFTER_FAILED_DELIVERIES`, `WEBHOOK_TIMEOUT_SECONDS`, `WEBHOOK_PREVIOUS_SECRET_HOURS`,
`DELIVERY_POLL_INTERVAL_SECONDS`, `DELIVERY_BATCH_SIZE`, `DELIVERY_LEASE_SECONDS`,
`PERMISSION_SERVICE_BASE_URL`, `DOCUMENT_SERVICE_BASE_URL`, `FOLDER_SERVICE_BASE_URL`.

OData: `CASE_SERVICE_BASE_URL`, `OBJECT_TYPE_SERVICE_BASE_URL`, `ODATA_PUBLIC_URL` (the external address,
base of context and next links), `ODATA_LINK_BASE_URL` (user-ui, for `Link`), `ODATA_PAGE_SIZE` (500),
`ODATA_MAX_PAGE_SIZE` (2,000), `ODATA_SCAN_BUDGET` (20,000), `ODATA_COUNT_MAX_ROWS` (100,000),
`ODATA_EXPAND_MAX_PER_ENTITY` (1,000), `ODATA_METADATA_CACHE_SECONDS` (60).

Hand-over: `RENDERING_SERVICE_BASE_URL`, `HANDOVER_EXCHANGE_ROOT`, `HANDOVER_MAX_DOCUMENTS`,
`HANDOVER_MAX_BYTES`, `HANDOVER_TIMEOUT_SECONDS`, `HANDOVER_CONCURRENCY`, `HANDOVER_STALE_MINUTES`.

## Operations

- **Upgrade of an existing installation:** the role `svc_integration` and schema `integration` come from
  `infra/postgres-init/002-service-roles.sh`, which only runs on a fresh cluster. On an existing one,
  create them once (password from `POSTGRES_PASSWORD_INTEGRATION`):
  `CREATE ROLE svc_integration LOGIN PASSWORD '…'; GRANT CONNECT, CREATE ON DATABASE dms TO
  svc_integration; CREATE SCHEMA IF NOT EXISTS integration AUTHORIZATION svc_integration;`
- Generate the secrets key with `openssl rand -base64 32`; changing it makes stored signing secrets
  unreadable (rotate every subscription afterwards).
- Scale-out is safe: replicas share the delivery queue through row locks.
