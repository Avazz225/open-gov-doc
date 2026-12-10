# integration-service

**Responsibility:** what OG Doc offers to other systems and that isn't a person's work. Since P105-S33:
webhook subscriptions for Fachverfahren — signed HTTP callbacks when documents, folders or cases change,
only for objects the subscribing machine client may read. Since P105-S34: the OData v4 read endpoint.
Since P105-S35: „An Fachverfahren übergeben“ (hand-over targets and transfers). Since P105-S36: the
xdomea FVDaten exchange (DMS side) ([ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md),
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
- **xdomea transport (P105-S37):** an xdomea 4.0.0 Abgabe (`Abgabe.Abgabe.0401`) as
  `<transfer id>.zip` (`abgabe.xml`, files under `dokumente/`) written into the target's exchange path,
  built with `dms_xdomea.messages.abgabe` like archival-service's export: one `Dokument` per document
  with the original (or the PDF version), title and Kennzeichen when metadata go along. FVDaten has no
  message from the DMS to a Fachverfahren, hence the Abgabe. With metadata each `Dokument` also carries
  its linked contacts as `WeitererKontakt` (P108-S5b, read from contact-service); when contact-service
  can't answer, the transfer fails with „Kontakte nicht lesbar" rather than going out without them.
- **HTTP transport:** one multipart POST: part `metadata` (`metadata.json`, the manifest), parts
  `file1…n`. Signed with Standard Webhooks headers over the whole body (`webhook-id` = transfer id), plus
  `x-og-doc-transfer`; outbound guard, no redirects, `handover_timeout_seconds` (120). 2xx is `sent`; a
  JSON answer `{"status": "acknowledged", "reference": "…"}` makes it `acknowledged`.
- **Exchange-folder transport:** `<handover_exchange_root>/<exchange_path>/<transfer id>/` with
  `<document id>/<file>` and `manifest.json`, written as `.<id>.partial` and renamed when complete. The
  path is relative and without `..`. Compose mounts the volume `handover-exchange` at `/srv/uebergabe`;
  the Helm chart, since P106-S3, a claim at `/srv/uebergabe` and one at `/srv/fvdaten` (`persistence`).
  To share them with a Fachverfahren, point `existingClaim` at the shared claim, or use HTTP targets.
- **Manifest:** transfer id, time, sender (product, installation, requester), target, context, the note,
  per document its files (`ref`, name, kind `original|pdf`, content type, size, SHA-256) and — with
  metadata chosen — title, folder, object type, version, attributes, creator, times and a user-ui link;
  `missing`.
- **Execution:** in the background, `handover_concurrency` (4) at a time; a transfer still `pending`
  `handover_stale_minutes` after a restart is marked failed. Retry is manual (requester or admin).
- **API:** `GET/POST /handover/targets`, `GET/PATCH/DELETE /handover/targets/{id}`,
  `POST /handover/targets/{id}/secret` (admin); `GET /handover/targets/available?kind=&id=`;
  `GET /handover/targets/export` and `POST /handover/targets/import` (admin, by name, no secrets: a new
  HTTP target gets a fresh one the admin rotates to see; a changed transport is an error; P107-S2);
  `POST /handover/transfers` (`202`); `GET /handover/transfers?document_id=|case_id=|mine=true` (else
  admin), `GET /handover/transfers/{id}` and `POST …/retry` (requester or admin).
- **Events:** `integration.handover.target_created|updated|deleted|target_secret_rotated|targets_imported`,
  `integration.handover.requested|sent|acknowledged|failed|retried`, and
  `integration.handover.responsibility_changed` with the case as subject.
- **Sensor:** `integration.handover.transfers_failed_24h` (health).

## xdomea FVDaten (P105-S36)

OG Doc is the DMS side of „Fachverfahrensdaten austauschen“ (xdomea 4.0.0, `libs/dms-xdomea` `fvdaten`).
The group has 32 messages (0601–0632, codelist nachrichtentyp 3.0); the conformity page
`docs/xdomea-conformity.md` lists each.

- **Carried out:** 0601–0613 (`fvdaten_service.FvProcessor`; 0601/0604/0605/0609–0612 since P105-S36,
  0602/0603/0606/0607/0608/0613 since P105-S37).
  - With the Fachverfahren's own machine client: folder-, document- and search-service are called with
    its principal (the cmis-connector pattern), so its role assignments decide and the audit names it.
  - Akte/Vorgang (also Teil-) → a folder „<Kennzeichen> <Betreff>“; Dokument → a document with the
    newest version's primary file; parent `IDUebergeordnetesSchriftgutobjektDMS`; an xdomea `Typ`
    naming an OG Doc object type sets it (otherwise a `Hinweis` parameter).
  - 0604 with a known `FachverfahrenObjektID` answers with the object made before (`fvdaten_object`);
    0605 always files anew.
  - 0601: a file becomes a new version (never an overwrite, also without `NeueVersionErstellen`), a
    `Betreff` the title.
  - 0609–0612 work on a document's or folder's attributes, converted to the object type's attribute
    types (or the `Datentyp`); `Kennzeichen` is refused; 0611 returns the values as return parameters.
  - 0602 SGOAnsehen / 0603 SGOBearbeiten: OG Doc opens nothing on a client screen; the answer carries the
    direct link (ADR 0109, `odata_link_base_url/?document=`) and the version; editing needs the
    client's `document.write` (permission-service); an unknown version is `0602003`/`0603003`.
  - 0606 SGODrucken: no server print; the answer carries the direct link (document or folder) and
    names the printer back as not used (`Druck`, `Drucker` parameters).
  - 0607 ProtokolleintragErstellen: an audit event `integration.fvdaten.protocol_entry` on the object
    (Bearbeiter, Datum, Uhrzeit, Notiz, message id), actor the client; empty or too long → `0607002`.
  - 0608 SGOSuchen: search-service as the client (permission-filtered, title, metadata and full text,
    at most 100 hits); one return parameter per hit with `Titel` and `Link`, `Treffer = 0` without.
  - 0613 SGOLoeschenMarkieren: the object goes to OG Doc's trash as the client — restorable, purged by
    the normal deletion path, four-eyes when `document.delete`/`folder.delete` require approval
    (then `Freigabe` noted, `ZumLoeschenMarkiert = 0`); locks, holds and retention → `0613002`.
  - The specific codes per message are `dms_xdomea.fvdaten.ERROR_MATRIX`, published in
    `docs/xdomea-conformity.md` („FVDaten-Rückmeldungen“).
- **Files:** `Ablageort` + `Primaerdokument/Dateiname`: a directory below the connection's folder, a path
  inside a ZIP sent over HTTP (or the file name anywhere in it), or an http(s) URL (outbound guard, size
  limit `fvdaten_max_file_bytes`).
- **Checks before carrying out** (each answered with a code of allgemeinerueckmeldung 1.1): valid 4.0.0
  FVDaten (`0000008`), `nachrichtenUUID` not seen from this client (`0000009`), batch length
  (`0000010`/`0000011`). Messages of the group not carried out get a free text naming them; incoming
  0629/0630 are logged, not answered.
- **Answers:** `0629` when `Empfangsbestaetigung`, `0630` when `Importbestaetigung` (always for 0611)
  with, per item, `NummerImStapel`, the DMS id, `Erfolgreich`, the specific codes
  (spezifischefehlermeldung06xx) and return parameters (`FachverfahrenObjektID`, `Version`, metadata
  values). An item can carry only specific codes, so missing rights go as a free text
  „0000004: …“. `FVSessionID` (required) carries the request's DMS session id or process id.
- **HTTP:** `POST /xdomea/fvdaten` (beta) for machine clients only; XML or ZIP; the response body is the
  0630 (else 0629, else `202`); `400` invalid, `409` duplicate.
- **Exchange folders:** `fvdaten_connection` (name, machine principal, `exchange_path` below
  `fvdaten_exchange_root`); every `fvdaten_poll_interval_seconds` the settled `*.xml`/`*.zip` in
  `<path>/eingang/` are taken, answers written to `<path>/ausgang/<nachrichtenUUID>_<code>.xml`, the
  message moved to `verarbeitet/` or `fehler/`. Compose mounts `fvdaten-exchange` at `/srv/fvdaten`;
  the Helm chart mounts none.
- **Log:** `fvdaten_message` (transport, code, uuid, status `processed|partial|rejected|failed`,
  general code, per-item results, answers sent).
- **API (admin):** `GET/POST /fvdaten/connections`, `PATCH/DELETE /fvdaten/connections/{id}`,
  `GET /fvdaten/messages`. admin-ui section „xdomea FVDaten“.
- **Events:** `integration.fvdaten.message_processed` (code, status, counts, DMS ids),
  `integration.fvdaten.connection_created|updated|deleted`. **Sensor:**
  `integration.fvdaten.messages_failed_24h`.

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

FVDaten: `SEARCH_SERVICE_BASE_URL` (0608), `FVDATEN_EXCHANGE_ROOT`, `FVDATEN_POLL_ENABLED`, `FVDATEN_POLL_INTERVAL_SECONDS` (5),
`FVDATEN_SETTLE_SECONDS` (2), `FVDATEN_MAX_MESSAGE_BYTES`, `FVDATEN_MAX_FILE_BYTES` (200 MB each),
`FVDATEN_SENDER_NAME` („OG Doc“).

## Operations

- **Operator guide** for setting up, checking and monitoring a Fachverfahren connection:
  [operations/fachverfahren.md](../operations/fachverfahren.md).
- **Upgrade of an existing installation:** the role `svc_integration` and schema `integration` come from
  `infra/postgres-init/002-service-roles.sh`, which only runs on a fresh cluster. On an existing one,
  create them once (password from `POSTGRES_PASSWORD_INTEGRATION`):
  `CREATE ROLE svc_integration LOGIN PASSWORD '…'; GRANT CONNECT, CREATE ON DATABASE dms TO
  svc_integration; CREATE SCHEMA IF NOT EXISTS integration AUTHORIZATION svc_integration;`
- Generate the secrets key with `openssl rand -base64 32`; changing it makes stored signing secrets
  unreadable (rotate every subscription afterwards).
- Scale-out is safe: replicas share the delivery queue through row locks.

## Key rotation (P107-S4, [ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md))

- The signing secrets (webhook current and previous, hand-over targets) are sealed by a key ring
  (`dms_common.keyring`, through `secret_box`): `DMS_INTEGRATION_SECRETS_KEY` is id `legacy`; further keys
  `DMS_INTEGRATION_SECRETS_KEYS` / `…_KEYS_FILE`, the current one `DMS_INTEGRATION_SECRETS_CURRENT_KEY`.
  Without a current key the secrets are written exactly as before.
- `GET /secrets/keys` and `POST /secrets/rewrap?limit=` (admin with user management; `409` without a
  current key). The secrets themselves don't change, so receivers notice nothing.
- Event `integration.secrets.rewrapped` (counts).

## Paper items in a hand-over (P108-S6, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

A paper item has no file: the manifest lists it under `missing` with the reason „Papierstück ohne Datei",
without asking document-service for content.

## Medium in the xdomea hand-over (P108-S6b, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

With metadata, every `Dokument` of the Abgabe carries its `Medium`, and a paper item travels as a
`Dokument` without `Version` (the paper goes by post). Without metadata a paper item stays out, since
there is nothing to send; the manifest lists it as „Papierstück ohne Datei" either way.
