# Connecting Fachverfahren („Fachverfahren-Anbindungen")

For operators and administrators who connect a specialist application (Fachverfahren) to OG Doc. Background:
[ADR 0287](../adr/0287-integration-surface-for-fachverfahren-scoping.md). Vendors start from the runnable
templates in [`connectors/templates/`](../../connectors/templates/).

**What a Fachverfahren can use** — each with the rights of its own connection, never more:

| Channel | Use | Reference |
|---|---|---|
| REST API (beta/public, OpenAPI) | file, version, read, search | `GET /api/docs`, [stability rule](../api/stability.md) |
| Webhooks | be told of changes, signed | [integration-service](../services/integration-service.md) |
| CMIS 1.1 Browser Binding | standard clients, DMS connectors | [cmis-conformity](../cmis-conformity.md) |
| OData 4.0 | reports, Excel, Power BI | [odata](../api/odata.md) |
| xdomea FVDaten 4.0.0 | create, file, update, metadata, view, search, mark for deletion | [xdomea-conformity](../xdomea-conformity.md) |
| „An Fachverfahren übergeben" | people send documents, folders or cases to the Fachverfahren | [integration-service](../services/integration-service.md) |

Everything is set up in the admin UI under „Verwaltung → Fachverfahren-Anbindungen" (role „Nutzer-/
Rechteverwaltung", `admin.user_management`), or with the CLI (`dms integration-client …`, `dms webhook …`, `dms handover …` since P107-S2).

## 1. What the operator provides

| Item | Where it goes |
|---|---|
| `DMS_INTEGRATION_SECRETS_KEY` — base64 of 32 bytes (`openssl rand -base64 32`) | integration-service. Encrypts webhook and hand-over signing secrets. Changing it makes them unreadable — to change keys, add one (`DMS_INTEGRATION_SECRETS_KEYS`, `…_CURRENT_KEY`) and run `POST /secrets/rewrap` (P107-S4, see `betrieb-kubernetes.md` §3). **Never** keep the dev default |
| `DMS_INTEGRATION_ALLOWED_NETWORKS` — JSON list of CIDRs/host names | integration-service. Internal addresses webhooks, HTTP hand-over targets and FVDaten file URLs may reach. Public addresses always, link-local never |
| `DMS_FVDATEN_EXCHANGE_ROOT` and a mounted share (optional) | integration-service; compose volume `fvdaten-exchange`. One subfolder per Fachverfahren for xdomea FVDaten. The Helm chart mounts nothing: mount it yourself or use HTTP |
| `DMS_HANDOVER_EXCHANGE_ROOT` and a mounted share (optional) | integration-service; compose volume `handover-exchange`. For hand-over targets of type exchange folder or xdomea |
| `DMS_ODATA_PUBLIC_URL`, `DMS_ODATA_LINK_BASE_URL` | the gateway's and user-ui's external addresses (OData links, direct links in answers) |
| The CMIS connector's external address | for Fachverfahren using CMIS (`…/browser`) |
| Database role `svc_integration` and schema `integration` | created by `infra/postgres-init` on a fresh cluster; on an upgrade create them once (see CHANGELOG, P105-S33) |

## 2. Setting up a Fachverfahren

1. **Create the connection** („Neue Anbindung"): a name; leave the certificate empty for a secret, or give
   a PEM certificate for `private_key_jwt`. Hand the client id and secret over securely; OG Doc shows the
   secret once. Rate limit per minute as agreed with the vendor.
2. **Give it rights:** under „Nutzende & Rollen" assign a role to the connection's service account
   („Dienstkonto: …" on the connection) on the folders the Fachverfahren works in. Only there: the
   implicit „everyone" group doesn't apply to connections, so a fresh connection sees nothing.
3. **Webhooks** (optional): „Webhook-Abonnements" → connection, target URL, events, optionally a folder,
   object type or case. Hand the signing secret to the vendor. „Testen" sends a `webhook.test`.
4. **xdomea FVDaten** (optional):
   - exchange folder: „xdomea FVDaten → Neuer Austauschordner" with the connection and a relative path; OG
     Doc creates `eingang/`, `ausgang/`, `verarbeitet/`, `fehler/` below it;
   - HTTP: nothing to set up; the Fachverfahren posts to `/api/integration-service/xdomea/fvdaten` with
     its token.
5. **Hand-over targets** (optional): „Übergabeziele" → HTTP(S) (signed, secret shown once), exchange
   folder, or xdomea Abgabe (0401) into an exchange folder; restrict by object types, folders and roles.
   People need the role „An Fachverfahren übergeben" (`handover-users`), assigned to nobody by default.
   CLI: `dms handover targets create --name … --transport http|folder|xdomea --url …|--path …
   [--role …] [--object-type …] [--folder …]`; a target created by a configuration import
   (`handover_targets`) needs `dms handover targets rotate-secret <id>` before the vendor gets a secret.
6. **Tell the vendor:** gateway address, client id and secret, the folders it may use (ids), webhook
   secret, exchange folder path, CMIS and OData addresses. The templates' READMEs list what they expect.

## 3. Checking a connection

- „Fachverfahren-Anbindungen": last sign-in of each connection.
- „Webhook-Abonnements → Protokoll": every delivery with its attempts; „Erneut zustellen".
- „xdomea FVDaten → Empfangene Nachrichten": every message, its status and the answers sent.
- „Übergabeziele → Übergaben": every hand-over, its status and acknowledgement; „Erneut übergeben".
- The audit trail names the connection's service account as the actor of everything it did.

## 4. Monitoring

Alert rules on integration-service's sensors (monitoring-service, „Alarmregeln"):

| Sensor | Suggested rule |
|---|---|
| `integration.webhooks.subscriptions_paused` | `> 0` — a subscription paused after repeated failure or `410 Gone` |
| `integration.webhooks.deliveries_failed_24h` | `> 0` — deliveries that failed for good |
| `integration.webhooks.deliveries_pending` | above the usual backlog — a receiver is slow or down |
| `integration.handover.transfers_failed_24h` | `> 0` — hand-overs that failed |
| `integration.fvdaten.messages_failed_24h` | `> 0` — FVDaten messages rejected or not fully carried out |

## 5. Troubleshooting

| Symptom | Cause and remedy |
|---|---|
| The Fachverfahren gets `401` | secret wrong or rotated, connection disabled, token older than five minutes (sign in again) |
| `403` / empty results / `404` for an object that exists | no role on that folder (step 2); „everyone" doesn't count for connections |
| `429` | the connection's rate limit; raise it on the connection |
| Webhook subscription „pausiert (Fehler)" | the receiver failed three deliveries in a row or answered `410`; fix it, then „Fortsetzen" and „Erneut zustellen" the failed ones |
| A webhook or HTTP target is refused with „gesperrt" | the address is internal and not in `DMS_INTEGRATION_ALLOWED_NETWORKS` |
| FVDaten message in `fehler/` | open the answer in `ausgang/` (`<nachrichtenUUID>_0630.xml`): `0000008` invalid message, `0000009` sent twice, specific codes per object (conformity page, „FVDaten-Rückmeldungen") |
| FVDaten object fails with „0000004" | the connection lacks the right on that object |
| A hand-over stays „fehlgeschlagen" | its error names the HTTP status or folder problem; fix the target, then „Erneut übergeben" |
| Basic sign-in from Excel/Power BI refused for a person | by design; only connections, unless `DMS_BASIC_AUTH_ALLOW_PERSONS=true` at the gateway |

## 6. Test environment (development only)

`docker compose -f infra/docker-compose.yml --profile fachverfahren-sim up -d fachverfahren-sim` starts a
simulated Fachverfahren at `http://fachverfahren-sim:8080` (host port 8037): it receives webhooks
(`/webhooks`) and hand-overs (`/uebergabe`), checks their signatures, acknowledges hand-overs, shows what
arrived at `/eingang`, and carries the templates with the FVDaten exchange folder mounted.

- `scripts/connector-templates-check.py` runs the four templates against the installation;
- `scripts/fachverfahren-rehearsal.py` plays a whole building-permit case through every channel (setup,
  FVDaten exchange folder, REST, webhooks, FVDaten over HTTP, hand-over, OData, rights boundaries, audit,
  sensors) and cleans up.

Never part of a real installation.
