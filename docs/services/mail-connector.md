# mail-connector

**Responsibility:** Technical receipt/sending of external correspondence for the inbox/outbox special area (Concept 2.5), review/assignment by a dedicated mail room role, automatic assignment suggestion based on a reference number found in the subject/body (document-service) or a case number (case-service). Since Post-Roadmap Phase 31 Session 12a (14.2), any number of independently-polled named mailboxes instead of one fixed mailbox per installation; since Session 12b, messages can be routed/handed off between them with a permanent hop log; since Session 12c, that log is also exposed as a standalone, searchable cross-message register (the "Postbuch").
**Concept reference:** 2.5/3.3 (connector principle)/7.1 (assignment workflow, here directly instead of via BPMN)/14.2 (multi-inbox model + routing + Postbuch register, Post-Roadmap Phase 31 Sessions 12a/12b/12c)
**Own Postgres schema:** `mail_connector` (`inbound_message`, `inbound_attachment`, `outbound_message`, `mail_routing_log_entry`)

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/mailboxes` | Configured mailbox list (Post-Roadmap Phase 31 Session 12a, [ADR 0123](../adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md)) — `id`/`name`/`kind`/`owning_group_id` only, credential fields deliberately excluded. Same role gate as everything else here |
| `GET` | `/inbound?status_filter=...&mailbox_id=...` | List of received messages incl. attachments, optionally filtered by `status` and, since Post-Roadmap Phase 31 Session 12a, by `mailbox_id`. Role-gated (`poststelle_role`, default `dms-poststelle`) |
| `GET` | `/inbound/{id}` | Single message — 404 if unknown |
| `POST` | `/inbound/{id}/confirm-match` | Confirms a proposed match (`status="proposed_match"`, otherwise 409) — creates a document in the folder of the assigned document (or `folder_id`, if specified) for each clean attachment (including the body text, see below); for case-number matches, `folder_id` is mandatory (400 without it) |
| `POST` | `/inbound/{id}/assign` | Manual assignment — mandatory fields `title`/`folder_id`, optional `case_id` (adds a document reference to the circulation folder on success) |
| `POST` | `/inbound/{id}/reject` | Discards a message (e.g. spam) — `status="rejected"`, optional reason |
| `POST` | `/inbound/{id}/route` | Hands a message off to a different mailbox (Post-Roadmap Phase 31 Session 12b, [ADR 0124](../adr/0124-mail-routing-hop-log-orthogonal-to-matching.md)) — `target_mailbox_id`, optional `reason`. `404` unknown message, `409` if already `confirmed`/`rejected`, `422` for an unconfigured or unchanged target. Orthogonal to matching — only `mailbox_id` changes plus a permanent routing-log hop, see "Routing Between Mailboxes" below |
| `GET` | `/routing-log?mailbox_id=...&routed_by=...&since=...&until=...&q=...&limit=...` | Searchable, standalone cross-message "Postbuch" register (Post-Roadmap Phase 31 Session 12c, [ADR 0125](../adr/0125-postbuch-register-in-service-filtering-no-search-service.md)) — every routing hop across every message, newest first, each row embedding its message's subject/sender/current mailbox/status. `mailbox_id` matches either side of a hop; `q` is a subject substring match. See "Routing Between Mailboxes" below |
| `POST` | `/outbound` | Outbox — sends an external email (SMTP, or since P103-S1 through Microsoft Graph when `from_mailbox_id` names an enabled Graph mailbox the caller may use, else 422), logs success/failure; `sent_by` comes from `X-DMS-Principal`, not from the body. If `related_document_id` is set, the current content of the referenced document is attached as a file (400 for an unknown `related_document_id`, checked BEFORE the send attempt) |
| `GET` | `/outbound` | List of sent messages |
| `GET` | `/mailbox-config` | **Since P88-S4a** ([ADR 0244](../adr/0244-mail-connector-mailboxes-in-a-table-with-encrypted-credentials.md)): every mailbox with connection settings, `has_password` (never the password), `message_count` and this replica's last poll result. Gated by `admin.mail_config` (`domain-admin-mail`), not the mail room role |
| `POST` | `/mailbox-config` | Creates a mailbox (`409` duplicate id, `422` incomplete/contradictory, `503` without a credentials key) |
| `PUT` | `/mailbox-config/{id}` | Replaces every non-secret field; the password only when one is given (write-only). The id is immutable. Effective on the next poll tick |
| `DELETE` | `/mailbox-config/{id}` | Only without stored messages (`409` otherwise: disable instead) |
| `POST` | `/mailbox-config/test` | Logs in with a draft (falling back to the stored password of the same id), reading no message — `{ok, error}` |
| `GET` | `/healthz` | Health check |

All endpoints except `/healthz` and `/mailbox-config*` require `X-DMS-Principal` (401 without it) and the configured mail room role (403 without it); `/mailbox-config*` requires `admin.mail_config` instead. Since Post-Roadmap Phase 32 Session 3 ([ADR 0132](../adr/0132-mail-connector-department-rbac-group-membership.md)), acting on a `departmental` mailbox's content additionally requires `permission-service` group membership in that mailbox's `owning_group_id` — see "Department RBAC" below.

## Mailboxes in a Table (P88-S4a, [ADR 0244](../adr/0244-mail-connector-mailboxes-in-a-table-with-encrypted-credentials.md))

**What replaced the env list.** The mailbox list moved from `DMS_MAILBOXES` into
`mail_connector.mailbox`; the env-var-only part of the section below is historical.
- **One connection block per mailbox:** `host`/`port`/`username`/`password_encrypted`/`use_tls`, plus
  `imap_mailbox`. `mailboxes.to_config` turns a row back into a `MailboxConfig` for the backends and
  RBAC.
- **Passwords:** AES-256-GCM with `DMS_MAILBOX_CREDENTIALS_KEY`, write-only in the API.
- **Read on every tick:** the poll loop, the department RBAC and `GET /mailboxes` read the table, so
  changes take effect without a restart.
- **`enabled=false`** stops polling but keeps the mailbox for its messages; deleting is only possible
  without messages.

**Migration.** On the first start after the upgrade, `DMS_MAILBOXES` (or the dev default) is adopted
once into the empty table, recorded in `mailbox_adoption`. After that the env is ignored, with a
warning while it is set.
- **Live on the dev stack:** `central` (mailpit) was adopted and polling continued: a test mail sent
  via SMTP was ingested from the table-driven loop.
- **Admin API:** the connection test passed with the stored password and failed with `-ERR invalid
  password` for a wrong one. Create and delete reached the audit trail with the admin as actor.

**Admin page (P88-S4b):** admin-ui `/mailboxes/` ("Postfächer"), see `docs/services/admin-ui.md`
"Mailboxes".

## Multi-Inbox Model (14.2, Post-Roadmap Phase 31 Session 12a, [ADR 0123](../adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md))

`Settings.mailboxes: list[MailboxConfig]` replaces the previous single, service-wide `inbound_protocol`/
`pop3_*`/`imap_*` block — any number of named mailboxes, each with its own retrieval protocol/credentials,
configured via `DMS_MAILBOXES` (a JSON list, `infra/docker-compose.yml`'s comment there shows the exact
shape). First of a three-part split of the original "central + decentralized inbox model with a
cross-inbox routing registry ('Postbuch')" ask (P31-S12a config/plumbing → P31-S12b routing/hand-off →
P31-S12c searchable log), both the gap analysis and the plan itself having flagged the combined ask as too
large for one session.

- **`MailboxConfig`**: `id`, `name`, `kind` (`"central"`|`"departmental"`), `owning_group_id` (a
  `permission-service` `Group.id` by convention, no FK enforcement across the config/service boundary —
  required iff `kind="departmental"`, forbidden for `"central"`) — reuses P31-S9's `Group` rather than
  inventing a second, competing org-unit concept (user-chosen, same reasoning P31-S10 already applied for
  org-hierarchy grants' `org_unit` target). Deliberately env-var/restart-only, not a DB-backed CRUD table
  — the same choice [ADR 0091](../adr/0091-connector-operational-config-live-editable.md) already made for
  `storage-service`/`signature-service` connector credentials: making them live-editable would need new
  encryption/masking infrastructure, out of scope here too.
- **One poll loop, N mailboxes**: `_poll_loop` iterates every configured mailbox each tick (one
  `MailboxBackend` instance per mailbox, built once at startup, `app.state.backends: dict[mailbox_id,
  MailboxBackend]`) — not N concurrent poll tasks. Each mailbox's fetch/ingest runs in its own `try`/
  `except` within the tick, so one mailbox's transient failure doesn't block the others. Since
  **Phase 44 Session 3** ([ADR 0164](../adr/0164-maintenance-mode-poll-loop-coverage.md)), the whole
  tick is skipped while system-wide maintenance mode (4.8) is active — the maintenance check itself has
  its own try/except (fail-open on error), since this loop has no single enclosing `try` for the check
  to piggyback on. **Found and fixed in P68-S2**: `infra/docker-compose.yml`'s `mail-connector` block
  was missing `DMS_PERMISSION_SERVICE_BASE_URL` entirely since ADR 0164 shipped it - the container
  silently fell back to its local-dev default (`localhost:8004`, meaningless inside the container
  network), so this exact check failed (fail-open, logged) on every single tick since Phase 44 Session
  3. Mail processing itself was never blocked (fail-open), but the maintenance-mode gate was a
  permanent no-op in every Docker Compose deployment until this fix.
- **`source_uid` uniqueness is scoped per mailbox** (`UNIQUE(mailbox_id, source_uid)`, was globally unique
  before this session) — a POP3/IMAP UID is only guaranteed stable within one mail account (RFC 1939), two
  different mailboxes could plausibly reuse the same native UID.
- **`GET /mailboxes`** exposes the configured list without credentials — the basis for the mailbox
  filter/routing-target selector `PoststellePane.tsx` gained in Session 12b, see "Routing Between
  Mailboxes" below.
- **Ad hoc migration** (no Alembic, see CONTRIBUTING.md): `mailbox_id` added, backfilled to `"central"`
  (the fixed id of the single default mailbox this session's `Settings.mailboxes` default reproduces —
  every message that ever arrived did so through what is now named the "central" mailbox), then the old
  single-column unique constraint on `source_uid` alone is replaced with the composite one — guarded via
  `information_schema` checks so a fresh install (where `create_all` already creates the composite
  constraint directly) does no-ops on every startup.
- **Deliberately unchanged in this session**: outbound/SMTP (stays one global config; the plan's own
  wording is about *inbox* multiplicity). RBAC narrowing by department was deliberately deferred here —
  `poststelle_role` stayed one single, global role with every holder seeing every mailbox — and was
  picked up later in Post-Roadmap Phase 32 Session 3, see "Department RBAC" below.

## Department RBAC (14.2, Post-Roadmap Phase 32 Session 3, [ADR 0132](../adr/0132-mail-connector-department-rbac-group-membership.md))

`owning_group_id` (above) went from pure configuration metadata to an actually enforced gate: reading,
routing (source side only), confirming, manually assigning, or rejecting a message in a `departmental`
mailbox now additionally requires the caller to be a member of that mailbox's `owning_group_id` group in
`permission-service`. A `central` mailbox stays open to every `poststelle_role` holder, unchanged.

- **New `PermissionServiceClient.is_group_member(group_id, principal_id)`**: fetches `GET
  /groups/{group_id}/members` and filters client-side — no dedicated "is X a member of Y" endpoint exists
  at permission-service, and the first group-membership-as-RBAC-gate pattern in this codebase (every other
  `PermissionServiceClient` elsewhere only wraps capability/permission checks).
- **`_require_mailbox_access(mailbox_id, principal_id)`**: the single-mailbox gate, used by
  `GET /inbound/{id}`, `POST /inbound/{id}/route` (source mailbox only — the target stays unrestricted, so
  central intake can still route to any department), `confirm-match`, `assign`, and `reject`. An
  unconfigured `mailbox_id` is let through unchecked (same lenient behavior these endpoints already had for
  an unknown id before this session).
- **`_accessible_mailbox_ids(principal_id)`**: every `central` mailbox plus every `departmental` mailbox
  the caller is a member of — used to scope `GET /inbound`/`GET /routing-log` when called **without** an
  explicit `mailbox_id` (an explicit, inaccessible `mailbox_id` gets a hard `403` instead of being silently
  dropped from an unfiltered list).
- **`GET /mailboxes` stays deliberately unfiltered** — it backs the routing-target selector, which needs
  every mailbox's name visible so central intake can route to a department its own staff aren't members
  of; only mailbox *content* is now scoped, not the mailbox list itself.
- **`GET /routing-log`'s existing either-side hop matching still applies** — a hop touching an accessible
  mailbox on either end (most commonly `central`, always accessible) stays visible even to a non-member of
  the *other* end; true exclusion only happens for a hop touching no accessible mailbox on either side.

## Routing Between Mailboxes (14.2, Post-Roadmap Phase 31 Session 12b, [ADR 0124](../adr/0124-mail-routing-hop-log-orthogonal-to-matching.md))

`POST /inbound/{id}/route` hands a message off to a different configured mailbox — e.g. central intake
routing a message to the right department. The literal beginning of the "Postbuch" the plan asks for
(P31-S12a built the multi-inbox foundation, this session adds the actual hand-off + a permanent hop log);
the standalone, searchable cross-message register view is Session 12c, see "Postbuch Register" below.

- **Orthogonal to matching/assignment**: `status`/`match_type`/`match_value`/`proposed_target_type`/
  `proposed_target_id` are left completely untouched by a route action — only `mailbox_id` changes, plus a
  new `MailRoutingLogEntry` row. A document/case reference candidate found in the message text doesn't
  become invalid just because a different mailbox now administers the message.
- **`MailRoutingLogEntry`**: `message_id` (FK), `from_mailbox_id`, `to_mailbox_id`, `routed_by`,
  `routed_at`, `reason` (optional) — pure append-only audit trail, no soft-delete (unlike
  `FolderDocumentReference`/`CaseDocumentReference`'s removable references, a routing hop has nothing to
  "undo," only further hops). `InboundMessage.mailbox_id` always reflects the current location; the log
  accumulates every past transition. Embedded per-message as `routing_log` on `GET /inbound`/
  `GET /inbound/{id}` (same pattern `attachments` already uses).
- **Validation**: `404` unknown message; `409` if the message is already `confirmed`/`rejected` (same
  inline status-check pattern `confirm_match`/`assign_manually`/`reject_message` already use in `main.py` —
  routing a terminally-resolved message would be meaningless, there's no longer an open item to review
  anywhere); `422` if the target isn't a currently configured mailbox, or equals the message's current
  mailbox (a caller mistake, not treated as an idempotent no-op); `409` (`DuplicateInTargetMailboxError`)
  if the target mailbox already holds a message with the same `source_uid` — `repository.route_message`
  pre-checks this BEFORE mutating `mailbox_id`, rather than letting the composite unique constraint
  (`uq_inbound_message_mailbox_source`, P31-S12a) surface as a raw `IntegrityError`/`500`. **Found live
  during this session's own verification**: two mailboxes independently polling the same physical mail
  account can each ingest their own copy of a message sharing the same backend-native UID.
- **No topology restriction** — any configured mailbox may route to any other. Since P32-S3 ([ADR
  0132](../adr/0132-mail-connector-department-rbac-group-membership.md)), acting on the message's current
  (source) mailbox requires department-group membership if it's `departmental`; the *target* mailbox stays
  unrestricted either way, so central intake can still route to any department without needing membership
  there — see "Department RBAC" below.
- **`user-ui` integration**: `PoststellePane.tsx` fetches `GET /mailboxes` once on mount (independent of
  the inbox/outbox tab reload cycle). A mailbox filter dropdown and the "Weiterleiten" (route) action only
  render once more than one mailbox is configured (`mailboxes.length > 1`) — hidden entirely for the
  still-default single-mailbox dev stack, since a filter with one option or a route action with no valid
  target could never do anything useful. Mailbox IDs are resolved to display names client-side from the
  fetched list (no separate resolution call needed, `GET /mailboxes` is already small and complete). Per-
  message routing history renders as a small list below the attachments, when non-empty.

## Postbuch Register (14.2, Post-Roadmap Phase 31 Session 12c, [ADR 0125](../adr/0125-postbuch-register-in-service-filtering-no-search-service.md))

`GET /routing-log` is the standalone, searchable cross-message register the concept's "Postbuch" asks
for — unlike `InboundMessageOut.routing_log` (P31-S12b, scoped to one message), this joins
`MailRoutingLogEntry` with `InboundMessage` across every message so a mail-room principal can find "what
happened to this piece of correspondence" without already knowing its `message_id`.

- **Filters**: `mailbox_id` (matches a hop touching that mailbox on EITHER side — routed FROM or TO it,
  a department wants to see both directions of its own traffic), `routed_by` (exact match), `since`/`until`
  (a `routed_at` date range), `q` (case-insensitive substring match against the message's subject —
  `ilike`, no new search infrastructure, `search-service` indexes `document-service`/`case-service`
  content, not raw inbound mail), `limit` (default 200). Ordered newest-first, same convention as
  `audit-service`'s `GET /events` — the closest existing precedent for a filtered, capped register view.
- **Each row embeds enough message context to be useful without a second round trip**:
  `message_subject`/`message_from_address`/`message_current_mailbox_id`/`message_status`, alongside the
  routing hop's own `from_mailbox_id`/`to_mailbox_id`/`routed_by`/`routed_at`/`reason`.
- **`user-ui` integration**: `PoststellePane.tsx` gained a third tab, "Postbuch", gated on
  `mailboxes.length > 1` (same reasoning as the mailbox filter/routing action — with a single mailbox,
  routing and thus a routing register can never have happened). A mailbox filter `<select>` reloads
  immediately on change; a subject search box uses an explicit submit (`<form onSubmit>`, not
  live-as-you-type — same pattern as `AussonderungPane`'s search) via a `reload(queryOverride?)` parameter
  deliberately excluded from the memoized reload callback's own dependency array.

## Retrieval protocol (3.3, connector principle)

`backends/interface.py`'s `MailboxBackend` is pluggable like the storage backends/virus scan engines (`DMS_INBOUND_PROTOCOL`, `"pop3"` (default) and, since P24-S3, `"imap"` implemented). `Pop3Backend` (`backends/pop3_backend.py`) uses Python's standard library `poplib` — no additional package needed. `poplib` is synchronous; every call runs via `asyncio.to_thread`. Since Post-Roadmap Phase 31 Session 12a, `build_backend()` takes one `MailboxConfig` (not the whole `Settings`) — one backend instance per configured mailbox, see "Multi-Inbox Model" above.

**Development standard (POP3)**: `mailpit` (already present as the dev SMTP test server) serves as a self-loopback source — since v1.15 it ships its own POP3 server, enabled via `--pop3-auth-file`. The same mail delivered via SMTP can thus be read back over a real standard protocol without needing an external mail server (same principle as the federation hub self-loopback, P6-S9). Credentials (`infra/mailpit-pop3-auth`, dev-only) must match the default `"central"` mailbox entry's `pop3_username`/`pop3_password` in `DMS_MAILBOXES` (see "Multi-Inbox Model" above — previously the standalone `DMS_POP3_USERNAME`/`DMS_POP3_PASSWORD` env vars, now folded into the mailbox config).

**IMAP (`backends/imap_backend.py`, `ImapBackend`)**: also uses only the standard library (`imaplib`), same `asyncio.to_thread` pattern. Fetches via the UID-based command set (`UID SEARCH`/`UID FETCH` with `BODY.PEEK[]`, RFC 3501 §6.4.8) instead of the volatile sequence numbers — analogous to POP3's `UIDL`. Since a bare IMAP UID is only stable within the same `UIDVALIDITY` epoch, the `source_uid` passed on to `repository.get_by_source_uid` is composite: `f"{uidvalidity}:{uid}"`. `select` runs with `readonly=True`, and the fetch uses `BODY.PEEK[]` instead of `RFC822`/`BODY[]` — both prevent server-side `\Seen` side effects, the same restraint as POP3's deliberate omission of `client.dele()`. IMAP-specific settings live per mailbox since Post-Roadmap Phase 31 Session 12a (`imap_host`/`imap_port`/`imap_username`/`imap_password`/`imap_use_tls`/`imap_mailbox` on a `MailboxConfig` entry in `DMS_MAILBOXES` — previously standalone top-level `DMS_IMAP_*` env vars, default `imap_mailbox` still `INBOX`, IMAP folders are configurable — POP3 has no named folders).

**No development-standard self-loopback for IMAP**: `mailpit` (as of `v1.30.6`) has, unlike the POP3 case, no built-in IMAP server (`docker run axllent/mailpit:v1.30.6 --help` lists no `--imap*` flag). `ImapBackend`'s tests (`tests/test_imap_backend.py`) therefore mock at the `imaplib` boundary instead of running against a real server — see [ADR 0095](../adr/0095-imap-backend-mocked-imaplib.md) for the full rationale and the live verification performed instead against a temporary `greenmail` container.

A new protocol only implements `MailboxBackend`; the rest of the service remains unchanged — Microsoft Graph did exactly that in P103-S1, see below.

## Microsoft 365 mailboxes through Graph (P103-S1, [ADR 0161](../adr/0161-mail-connector-graph-backend-scoping.md) addendum)

- **Backend:** `backends/graph_backend.py`, `GraphBackend`, `inbound_protocol: "graph"`.
  - **Sign-in:** OAuth client credentials with a client secret (stored in the encrypted password column);
    the token is cached per authority/tenant/app (module-level `_token_cache`), since the backend is
    rebuilt each tick. One re-sign-in on `401`.
  - **Fetching:** a delta query over the inbox. The first sync starts at `graph_since` (the setup time),
    later ticks use the stored `graph_delta_link`. Each message is fetched as raw MIME (`$value`) with
    immutable ids, which become the `source_uid`.
  - **Read-only:** nothing is marked or moved.
  - **State:** the poll tick saves `backend.sync_state` (`mailboxes.save_sync_state`) after every fetched
    message is processed, then closes the backend. A `410` restarts from `graph_since` − 1 h.
  - **Throttling:** `429`/`503` wait per `Retry-After` (three tries, at most 30 s each; `_sleep` is the
    indirection tests replace).
  - **Identity change:** a new tenant, app or mailbox address clears the delta link and sets a new
    `graph_since` (`mailboxes.GRAPH_IDENTITY`).
- **Settings:** `DMS_GRAPH_AUTHORITY_BASE_URL` (default `https://login.microsoftonline.com`),
  `DMS_GRAPH_API_BASE_URL` (default `https://graph.microsoft.com/v1.0`); `app.state.backend_factory` is
  `build_backend` with both bound.
- **Columns:** `mailbox.graph_tenant_id|graph_client_id|graph_mailbox|graph_delta_link|graph_since`;
  `host`/`port`/`username` nullable; `outbound_message.from_mailbox_id|from_address`. All added by the
  startup `ALTER … IF NOT EXISTS`.
- **Validation:** `MailboxConfigIn` requires the tenant, client id, address and (on create) the secret
  for Graph: „Für Microsoft 365 fehlt: …".
- **`GET /mailboxes`** now also returns `inbound_protocol` and `sender_address` (the Graph address), so
  user-ui can offer the sender.
- **`GET /mailbox-config`:** returns `graph_since` (before the first sync the setup time, after it the
  last completed sync) and `graph_synced` (a delta link is stored).
- **Error lines** on the admin page: a `GraphError` is shown as is, other errors with their class name
  (`_error_text`).
- **Sending:** `from_mailbox_id` → `sendMail` with base64 MIME from the mailbox's address.
- **Tests:** `tests/test_graph_backend.py` against `tests/graph_mock.py` (an `httpx.MockTransport`
  standing in for Entra ID and Graph; loaded by path because of `--import-mode=importlib`). No real
  tenant here: live use against Microsoft 365 is environment-blocked.

## Ingestion pipeline (`_ingest_message`, main.py)

**Header decoding (since P103-S1):** `_parse_message` decodes RFC 2047 encoded words in `From`,
`Subject` and attachment file names (`_decode_header`, `email.header.make_header`). Before, they arrived
as `=?utf-8?q?…?=` for every protocol, because `message_from_bytes`'s default policy leaves them
encoded. Mails stored before stay as they are. Test: `tests/test_parse_message.py`.

1. Poll loop (`_poll_loop`, every `poll_interval_seconds`, default 20s) calls `MailboxBackend.fetch_new_messages()`.
2. Idempotency: every message carries a backend-specific, stable `source_uid` (POP3 UIDL) — already processed UIDs are skipped (`repository.get_by_source_uid`, scoped per mailbox since Post-Roadmap Phase 31 Session 12a — see "Multi-Inbox Model" above). **Since P62-S1**: this check is check-then-act, not atomic — only reachable with >1 replica polling the same mailbox concurrently (this service currently runs single-replica, so this is a defensive guard, not a currently-observed failure mode). `_ingest_message_or_skip_duplicate` (extracted from `_poll_loop` for testability) catches the resulting `IntegrityError` from `create_inbound_message`'s own `(mailbox_id, source_uid)` unique constraint and logs a benign no-op instead of letting it surface as an uncaught-looking stack trace. Investigated whether a losing replica could leave an orphaned storage object — it can't with this function's actual statement order: `create_inbound_message`'s `INSERT` is flushed, and its unique-constraint conflict raised, BEFORE any virus-scan/storage-upload call.
3. `_parse_message` breaks down the raw RFC-822 message (`email` standard library) into sender/subject/body/attachments. **Since P61-S4** ([ADR 0189](../adr/0189-webdav-edit-token-scope-and-mail-connector-size-limit.md)): `_ingest_message` checks `raw.raw_bytes`' length against `settings.max_message_size_bytes` (25 MiB default) BEFORE calling `_parse_message` at all — a message over the cap is never parsed (no MIME structure/base64 decode cost at all, previously unbounded and a real DoS vector against a service with genuine unauthenticated-adjacent external attack surface, any sender able to reach a configured mailbox); a minimal `InboundMessage` row is still created and immediately marked `status="rejected"` (`repository.mark_rejected`) so the mailbox's own idempotency check does not retry it every poll tick.
4. **Matching** (`matching.py`): a regex candidate extractor finds `X-Y`-style tokens (e.g. `2026-001`) in subject+body, checks each candidate against `GET /documents/by-kennzeichen` AND `GET /cases/by-vorgangsnummer`. Exactly one match across both reference types → `status="proposed_match"`; no match or an ambiguous one → `status="unassigned"` (all candidates remain visible for manual assignment, `match_candidates`). **Since Post-Roadmap Phase 19 Session 11** ([ADR 0076](../adr/0076-root-folder-mail-regex-dehydration-409.md)), the pattern is no longer hardcoded but freshly derived per incoming message from the actually configured `kennzeichen_format`/`case_number_config.format` values from `object-type-service`/`case-service` (`build_candidate_pattern`) — fallback to the old generic pattern only if one of the two cross-service calls fails.
5. **The body text itself counts as the first (synthetic) attachment** (`{subject}.txt`) — the correspondence itself is just as worth archiving as its attachments.
6. Every part (body text + real attachments) goes through the mandatory virus scan (10.3) via `virus-scan-service`'s `POST /scan` — a clean part is staged under a `posteingang/{message_id}/...` storage key until assignment, an infected one lands exclusively in the already existing quarantine (P15-S2) — no duplicate storage, no special handling here.

**Since P53-S4**: `_ingest_message` constructs its own short-lived `DocumentClient`/`CaseClient`/`VirusScanClient`/`StorageClient` and its own short-lived `NatsEventBusClient` (for the `mail_connector.message.received` publish), closing each in a `finally`, instead of reading the long-lived `app.state.documents`/`app.state.cases`/`app.state.virus_scan`/`app.state.storage`/`app.state.event_bus` instances — the same pattern `_load_candidate_pattern` already used for its own two clients (see that function's own docstring). This is the root-cause fix for this service's long-standing test flakiness (see "Tests" and "Open Points" below): `_ingest_message` is the one call site reached both from the background `_poll_loop` task (always on the lifespan/portal event loop) and directly from tests bypassing `TestClient`'s own request dispatch (a different event loop) — an `app.state.*` client is bound to whichever loop first uses it, so reusing one across both call paths intermittently broke, either as an httpx `RuntimeError: ... bound to a different event loop` or, for the NATS event bus specifically, an unexplained `nats.errors.TimeoutError` (a reply `Future` awaited from a different loop than the one whose background read-loop task resolves it never wakes up, so the wait just times out rather than raising immediately — found live while writing this session's own regression test). Every other endpoint in this file keeps reading `app.state.*` directly — they're only ever reached via one real HTTP request, always on the loop lifespan started on, so they don't have this problem.

## Assignment (`confirm-match`/`assign`)

On confirmation, for each clean, not-yet-assigned attachment, the staged content is read from the Storage Service and created as a new document via the regular `document-service` path (`POST /documents`) — **deliberately not** via the internal quarantine release path from P15-S2 (`POST /documents/from-quarantine-release`): the attachment has already been classified as "clean," a second scan would reproduce the same (positive) result, no structural blocker as with a quarantine release. After successful creation, the staged copy is deleted from the Storage Service. For a case-number match (or manual `case_id` specification), `case-service`'s already existing `POST /cases/{id}/documents` endpoint is additionally called (document reference, 2.3) — no new case-service extension needed. **Since P19-S5** (case-service RBAC, [ADR 0070](../adr/0070-case-service-rbac.md)), `CaseClient` sends a synthetic `X-DMS-Principal: system:mail-connector` header for this as well as for `lookup_by_vorgangsnummer`/`get` (case-service has since checked `case.read`/`case.write`; no human principal exists for this automated assignment path).

**Filing structure (P91-S2a, [ADR 0255](../adr/0255-enforced-filing-structure.md)).** If document-service refuses an attachment because the target
folder's structure doesn't allow it (`422`):
- what was already filed is kept;
- `assign`/`confirm-match` answers `422` with "Anhang „…“: <reason>";
- a retry with another folder sends only the attachments still unfiled (filed ones have no staging key
  any more).

## Outbox attachment (`related_document_id`, P24-S3)

Since P24-S3, `POST /outbound` supports an optional file attachment when `related_document_id`
is set — the attachment-side counterpart to the ingestion pipeline (there: incoming attachment → new
document; here: existing document → outgoing attachment). `main.py`'s `_attach_related_document`:

1. Resolves the file metadata of the CURRENT version via `DocumentClient.get_current_version(document_id)`
   — `DocumentOut` itself carries no file metadata (that lives on `DocumentVersionOut` per version in
   document-service, see its `schemas.py`), hence two internal calls: `GET /documents/{id}`
   for `current_version_number`, then `GET /documents/{id}/versions/{version_number}` for
   `filename`/`content_type`/`storage_object_key`. Unknown `related_document_id` → `400`, checked BEFORE
   the SMTP send attempt (same principle as `assign_manually`'s upfront check of an unknown
   `case_id`) — no `OutboundMessage` record is created for a call that is invalid from the outset.
2. Loads the content via the already existing `StorageClient.download(storage_object_key)` — `404` if
   the content is no longer present in the Storage Service (e.g. already disposed of/dehydrated).
3. Attaches it via `EmailMessage.add_attachment(...)` (`maintype`/`subtype` split from the
   `content_type` stored on the document, fallback `application/octet-stream` for a missing/not
   splittable value).

No limit on attachment size beyond what `aiosmtplib`/the configured SMTP server enforces anyway
(no new, mail-connector-specific limit introduced).

**Since Post-Roadmap Phase 38 Session 4** ([ADR 0149](../adr/0149-teamspace-permission-anchoring-broad-rbac-retrofit.md)): `document_client.py`'s calls (`create_document`, `get`, `get_current_version`) send a fixed `X-DMS-Principal: mail-connector` header — `POST /documents`/`GET /documents/{id}`/`.../versions/{n}` previously had no permission check at all.

## Connection to the backend

- **Storage Service** (3.6): staging of clean attachments/body texts until assignment; downloading the content of a `related_document_id` attachment in the outbox.
- **Virus Scan Service** (10.3): every part of an incoming message is scanned. **Since Post-Roadmap Phase 38 Session 3**: `virus_scan_client.py`'s `POST /scan` call asserts a fixed `X-DMS-Principal: mail-connector` identity — `virus-scan-service`'s `/scan` endpoint started requiring `X-DMS-Principal` + `virus_scan.write` in Post-Roadmap Phase 38 Session 2 (added to the "everyone" group), but this caller was missed in that session and only found via this session's full-suite live run (a genuine, if brief, regression: every inbound mail attachment scan silently failed and was retried on the next poll tick until this fix).
- **Document Service**: reference-number lookup (`GET /documents/by-kennzeichen`, new, P15-S3) as well as regular document creation on assignment; since P24-S3 additionally `GET /documents/{id}`/`GET /documents/{id}/versions/{version_number}` for the outbox attachment.
- **Case Service**: case-number lookup (`GET /cases/by-vorgangsnummer`, new) as well as document reference creation (`POST /cases/{id}/documents`, already existing).
- Deliberately **no** `depends_on` on `document-service`/`case-service`/`virus-scan-service` in the reverse direction needed (no cycle, unlike `virus-scan-service`↔`document-service`, P15-S2) — none of these services calls `mail-connector` in turn.

## Events

| Event | Payload |
|---|---|
| `mail_connector.message.received` | `{from_address, subject, status, match_type}` |
| `mail_connector.message.confirmed` | `{confirmed_by, folder_id, manual?}` |
| `mail_connector.message.sent` / `.send_failed` | `{to_address, sent_by}` |
| `mail_connector.mailbox.created` / `.updated` / `.deleted` | P88-S4a: `{kind, inbound_protocol, host}` / `{enabled, password_changed}` / `{}`, actor = the admin; never a secret |

Fall under a new `mail_connector.>` wildcard subject — `audit-service` must add this to its `subjects` (see `docs/services/audit-service.md`).

## Self-registration (Concept 3.2a)

Registers itself with the registry on startup via `dms-registry-client`, same pattern as `virus-scan-service`/`notification-service`.

## Tests

- `uv run pytest services/mail-connector/tests` (**80 tests since P62-S1** — +1: `test_ingest_or_skip_duplicate_swallows_race_against_another_replica` (seeds a conflicting row directly, then confirms `_ingest_message_or_skip_duplicate` swallows the resulting `IntegrityError` instead of raising). Before that, 79 tests since P61-S4 — +1: `test_ingest_rejects_oversized_message_without_parsing_it` (`settings.max_message_size_bytes` monkeypatched low, asserts the message lands `status="rejected"` with no attachments, i.e. `_parse_message` was never called), see [ADR 0189](../adr/0189-webdav-edit-token-scope-and-mail-connector-size-limit.md). Before that, 78 tests since P53-S4 — +1: `test_two_back_to_back_ingests_do_not_hit_the_cross_event_loop_error`, the regression proof for the event-loop fix above, two real sequential `_ingest()` calls in one test that reliably reproduced the bug before the fix (5/5 in isolation) and passes reliably after it; the full suite's own run time additionally dropped from ~153s to a consistent ~20s, suggesting some of the intermittent slowness/hangs noted below in "Open Points" were this same root cause manifesting as delay rather than an outright failure, not only as the documented `RuntimeError`. Before P53-S4, 77 tests, previously 65 — since **Post-Roadmap Phase 32 Session 3** ([ADR 0132](../adr/0132-mail-connector-department-rbac-group-membership.md)): `test_api.py` (12 new: `GET /inbound`/`GET /inbound/{id}`/`POST /inbound/{id}/route` (source side)/`confirm-match`/`assign`/`reject`/`GET /routing-log` each 403 for a `poststelle_role` holder without department-group membership, the matching positive-membership success cases, an unfiltered `GET /inbound` correctly excluding an inaccessible departmental mailbox's messages while still showing `central`, routing to an inaccessible *target* department succeeding regardless (source-only enforcement), and a dedicated two-departmental-mailbox hop proving true either-side-inaccessible exclusion on `GET /routing-log`'s unfiltered listing, distinct from a hop merely touching the always-accessible `central` mailbox) — `with_finanzen_mailbox` extended to grant its test principal real `permission-service` group membership (via a new `_ensure_department_group` helper, find-or-create by name) instead of relying on the placeholder group id `"group-finanzen"`, which the newly enforced gate would otherwise reject outright — before that, 65 tests, previously 58 — since **Post-Roadmap Phase 31 Session 12c** ([ADR 0125](../adr/0125-postbuch-register-in-service-filtering-no-search-service.md)): `test_repository.py` (5 new: `search_routing_log` returns hops across messages newest-first, filters by `mailbox_id` on either side, filters by `routed_by`, filters by subject substring `q`, filters by `since`/`until` date range), `test_api.py` (2 new: auth gate on `GET /routing-log`, a hop returned with its message context incl. subject/current mailbox/status, `mailbox_id`/`q` filtering — the latter seeds its two messages directly via `repository.create_inbound_message` rather than two `_ingest` calls, same event-loop-flakiness-avoidance reasoning as the P31-S12b duplicate-collision test below) — before that, 58 tests, previously 47 — since **Post-Roadmap Phase 31 Session 12b** ([ADR 0124](../adr/0124-mail-routing-hop-log-orthogonal-to-matching.md)): `test_repository.py` (4 new: routing updates `mailbox_id` and logs the hop, multiple hops are each logged in order, an empty log for a never-routed message, `DuplicateInTargetMailboxError` when the target mailbox already holds the same `source_uid` — mailbox_id/routing log stay unchanged), `test_api.py` (7 new, via a `with_finanzen_mailbox` fixture monkeypatching `settings.mailboxes` with a second test mailbox: auth/role gate, `404` unknown message, `422` unconfigured target, `422` same-mailbox target, a full success round trip incl. the returned `routing_log` entry and the message disappearing from the origin mailbox's filtered listing, `409` on an already-confirmed message, `409` — not a raw `500` — when the target mailbox already has a colliding `source_uid`, found live during this session's own verification, see "Routing Between Mailboxes" above) — before that, 47 tests, previously 41 — since **Post-Roadmap Phase 31 Session 12a** ([ADR 0123](../adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md)): `test_repository.py` (2 new: `source_uid` scoped per mailbox — two different mailboxes may reuse the same UID without colliding; `list_messages` filters by `mailbox_id`), `test_api.py` (4 new: `GET /mailboxes` requires principal/role, returns the configured default mailbox with no credential fields present, `GET /inbound?mailbox_id=` filters correctly), plus the existing ingestion test extended with a `mailbox_id` assertion; `test_imap_backend.py`'s dedup-contract test updated for the new per-mailbox `get_by_source_uid` signature) — before that, 41 tests, previously 30: `matching.py` (candidate extraction, unambiguous/ambiguous/missing match via fake clients), repository (CRUD for inbound/outbound messages), API (role gate, full ingestion via `_ingest_message` directly instead of via a real POP3 connection — faster/more deterministic, candidate matching against real `document-service`/`case-service` incl. case fixture via the real `workflow-service`, confirm/assign/reject incl. 400/409, outbound send against real `mailpit` incl. file attachment from `related_document_id` — verified via mailpit's own REST API, filename/content-type/bytes of a real uploaded test document), IMAP backend (`test_imap_backend.py`, mocked at the `imaplib` boundary instead of running against a real server — see [ADR 0095](../adr/0095-imap-backend-mocked-imaplib.md) for the rationale: stable composite UID, no repeated deletion/marking on a repeated poll tick, real dedup contract via `repository.get_by_source_uid`, TLS/plain class selection) — the remaining part continues to run against real Postgres AND the real running sibling services, no mocks (same rationale as throughout the project).
- Live verified: real SMTP→POP3 roundtrip against `mailpit` within the running compose stack (see PROGRESS.md); **since P53-S4** additionally: a real email sent via SMTP to the running `mailpit` container was picked up by the real, rebuilt container's poll loop, scanned (`scan_status: "clean"`), staged, and appeared correctly in `GET /inbound` — confirming the refactored `_ingest_message` still works end-to-end in production's single-event-loop case (unaffected by this session's change, as expected, since production only ever calls it from the poll loop's own loop); since P24-S3 additionally a real SMTP→IMAP roundtrip against a temporary `greenmail` container as well as a real outbox attachment send (see PROGRESS.md). Since **Post-Roadmap Phase 31 Session 12a**: the ad-hoc migration verified live against the real dev stack's 653 pre-existing messages (all correctly backfilled to `mailbox_id="central"`, the old single-column unique constraint correctly replaced with the composite one), plus a genuine end-to-end SMTP→POP3 roundtrip through the real, rebuilt poll loop confirming a newly arriving message is correctly tagged with `mailbox_id` (see PROGRESS.md). Since **Post-Roadmap Phase 31 Session 12b**: a temporary second `finanzen` mailbox (same physical `mailpit` account as `central`, deliberately, to reproduce the collision) confirmed `DuplicateInTargetMailboxError` surfaces as a clean `409` against the real, rebuilt container rather than a raw `500` (see PROGRESS.md). Since **Post-Roadmap Phase 31 Session 12c**: a temporary second `finanzen` mailbox with a deliberately unreachable POP3 host (avoiding P31-S12b's shared-account duplication artifact entirely) confirmed a genuine successful routing hop against the real, rebuilt container, and `GET /routing-log` correctly surfaced it with working `mailbox_id`/`q` filters (see PROGRESS.md). Since **Post-Roadmap Phase 32 Session 3**: a real `permission-service` group and membership were created against the running stack, and `GET /mailboxes`/`GET /inbound`/`GET /routing-log`/`/healthz` confirmed no regression against this installation's current single-mailbox (`central`-only) live configuration — the departmental gate itself has no live department to exercise yet in this installation (`DMS_MAILBOXES` still configures only `central`), so its enforcement is otherwise covered by the test suite's own real-`permission-service` calls (see PROGRESS.md).

## Open Points

- **Batch-scan intake splitting (barcode/separator-sheet/blank-page document-boundary detection) does
  NOT belong here** — **scoped in P72-S1** ([ADR 0209](../adr/0209-p72s1-batch-scan-intake-splitting-scoping.md)):
  the Poststelle role this service owns handles e-mail intake only, with no concept of physical bulk
  scanning at all; the future build recommendation is a new stage inside `ocr-service` instead, not an
  extension of this service, despite the plan's own initial framing associating the feature with the
  Poststelle role. Noted here so a future reader doesn't look for it in the wrong service.
- **`max_message_size_bytes` (P61-S4, [ADR 0189](../adr/0189-webdav-edit-token-scope-and-mail-connector-size-limit.md)) does not reduce the IMAP/POP3 fetch cost itself** — `MailboxBackend.fetch_new_messages()` already retrieves a message's full raw bytes over the wire before `_ingest_message` gets a chance to check its length; the fix prevents the subsequent, materially larger MIME-parsing/base64-decode/virus-scan/storage-upload cost, not the initial protocol-level fetch. Avoiding that too would need per-message size-aware fetching (e.g. `IMAP FETCH BODY.PEEK[]<0.N>` partial fetches) - a materially larger change for a narrower residual, not attempted here (same "accepted, honestly documented tradeoff" shape as `dms_common.MaxBodySizeMiddleware`'s own no-`Content-Length` gap, [ADR 0187](../adr/0187-shared-max-upload-size-middleware.md)).
- ~~**Candidate regex is generic, not derived from the actually configured `kennzeichen_format`/`case_number_config.format` values**~~ — **fixed in Post-Roadmap Phase 19 Session 11** ([ADR 0076](../adr/0076-root-folder-mail-regex-dehydration-409.md)).
- **No bulk rescan of already received, unconfirmed messages on a subsequent format change** — the new format-derived pattern is only applied on the INITIAL ingestion of a message; older messages already sitting as `unassigned` are not retroactively re-checked on a later format change.
- ~~**Some subset of the tests that call `_ingest()` directly (bypassing `client.post`) intermittently fail on a full-suite run** with `RuntimeError: ... bound to a different event loop`, traced to `app.state.virus_scan`'s long-lived async client being reused across pytest-asyncio test functions that don't share an event loop~~ — **fixed at the root in P53-S4**: `_ingest_message` now constructs every client it uses (`DocumentClient`/`CaseClient`/`VirusScanClient`/`StorageClient`, plus its own `NatsEventBusClient` for the completion event) fresh per call instead of reading the long-lived `app.state.*` instances, closing them in a `finally` — see "Ingestion pipeline" above. This was re-confirmed three times without a root fix (Post-Roadmap Phase 31 Session 12, Phase 38 Session 4, Phase 44 Session 3, each time noted as "would need restructuring `app.state.virus_scan`'s client lifecycle, out of scope for that session"); this session was explicitly that restructuring. Diagnosing it precisely also surfaced a second, previously-unknown instance of the identical root cause on `app.state.event_bus` (NATS) — manifesting not as a `RuntimeError` but as an unexplained `nats.errors.TimeoutError` (a reply `Future` awaited from a different loop than the one whose background read-loop task resolves it never wakes up, so the wait just times out) — found live while writing this session's own regression test (`test_two_back_to_back_ingests_do_not_hit_the_cross_event_loop_error`, two real, sequential `_ingest()` calls in one test, previously documented elsewhere in this file as reliably flaky and deliberately avoided).
- ~~**Only POP3 implemented**~~ — **IMAP built since P24-S3**; **Microsoft Graph built in P103-S1** (see above; the scoping notes below are history — the build uses delta queries and `Retry-After`) (`backends/imap_backend.py`, `ImapBackend`). **Microsoft Graph (Exchange/O365) remains deliberately open, now with a concrete build recommendation from Post-Roadmap Phase 43 Session 3** ([ADR 0161](../adr/0161-mail-connector-graph-backend-scoping.md), scoping only, no code changed): a fourth `MailboxBackend` implementation, same interface, no structural change — OAuth2 client-credentials with application permissions (not delegated, no signed-in user for a headless poller), fetching raw MIME directly via Graph's `GET /messages/{id}/$value` endpoint (sidesteps any JSON-to-MIME reconstruction, so `main.py`'s existing parsing pipeline needs zero changes), `$filter=receivedDateTime gt ...` polling on the existing tick interval rather than delta queries/webhooks (avoids new persisted state this schema has never needed), a client secret rather than a certificate credential (simpler, reference-implementation-appropriate, same judgment call as `archival-service`'s single static encryption key), and the existing `libs/dms-retry` backoff idiom for Graph's own rate limiting. Flagged as this project's first-ever external OAuth2 client-credentials integration (no existing precedent to reuse — Keycloak tokens are internal, `federation-hub-service`'s trust model is RSA signing, not bearer tokens) — the one genuinely novel piece of engineering a build session should budget real time for, even though it slots cleanly into the existing backend interface otherwise. `backends/interface.py`'s `MailboxBackend` interface itself needed no changes to support this scoping's recommendations - confirming ADR 0095's own original anticipation held up three sessions later.
- ~~**Outbox without attachment support**~~ — **fixed in P24-S3**: `POST /outbound` attaches the current content of the referenced document when `related_document_id` is set (see "Outbox attachment" above).
- ~~**Only one mailbox per installation**~~ — **fixed in Post-Roadmap Phase 31 Session 12a**: any number of named mailboxes (see "Multi-Inbox Model" above). ~~**No frontend mailbox selector**~~ — **fixed in Post-Roadmap Phase 31 Session 12b**: `PoststellePane.tsx` gained a filter + routing UI (see "Routing Between Mailboxes" above), shown once more than one mailbox is configured. ~~**No searchable, standalone cross-mailbox "Postbuch" register view**~~ — **fixed in Post-Roadmap Phase 31 Session 12c**: `GET /routing-log` + a third `PoststellePane.tsx` tab (see "Postbuch Register" above). ~~**No per-mailbox/department RBAC**~~ — **fixed in Post-Roadmap Phase 32 Session 3** ([ADR 0132](../adr/0132-mail-connector-department-rbac-group-membership.md)): departmental mailboxes now require real `permission-service` group membership (see "Department RBAC" above); `poststelle_role` still gates the service as a whole. ~~**Still open: admin-UI mailbox management**~~ — **backend in P88-S4a** ([ADR 0244](../adr/0244-mail-connector-mailboxes-in-a-table-with-encrypted-credentials.md), table + encrypted credentials + admin API), the page came in P88-S4b (admin-ui `/mailboxes/`). **Still open:** cursor-based pagination for the Postbuch register beyond its `limit` cap (ADR 0125 "Consequences").

## Detached Signatures in Messages (P92-S4, [ADR 0248](../adr/0248-validating-externally-signed-incoming-documents.md))

When a message is filed, `signature_pairing.pair_detached_signatures` pairs each `.p7s` attachment with
the file it signs: `name.ext` + `name.ext.p7s` (case-insensitive) first, else exactly one remaining file
plus exactly one remaining `.p7s`; the body text never takes part. Files are filed first, then each
paired `.p7s` as derived from its file's first version (`derivation_type="signature"`), so
signature-service validates the pair and shows the result on the file. An unpaired `.p7s` is filed as a
plain document. Tests: `test_signature_pairing.py` (pure), and a filed message with
`bescheid.txt` + `bescheid.txt.p7s` in `test_api.py`.

## Paging (P95-S1c)

- **Paged endpoints:** `GET /inbound`, `GET /outbound` and `GET /routing-log` take `limit` (default 100,
  at most 500, more is `422`) and `offset`. They return newest first, with a stable tie-breaker on the id.
  `/routing-log` had a cap of 200 before but no offset.
- **Batched loading:** the attachments and routing log of an inbox page come in one query each
  (`attachments_by_message`, `routing_log_by_message`). Before, the whole inbox came back with two
  follow-up queries per message: 1,641 messages and 343 ms CPU per request in P95-S1. Now a page takes
  10–25 ms.
- **user-ui Poststelle:** loads 100 entries per tab; after a full page, "Weitere laden" appends the next
  one.

## One session per request (P94-S3)

`_mailbox_rows`, `_mailbox_by_id`, `_accessible_mailbox_ids` and `_require_mailbox_access` take the
request's session; seven handlers (`list_inbound`, `get_inbound`, `route_message`, `search_routing_log`,
`confirm_match`, `assign_manually`, `reject_message`) pass it down. Before, each opened a second
`session_factory()` session while the request's held a connection - the pattern that deadlocked
auth-service's login with the small pool of ADR 0254. `GET /mailboxes` has no request session and still
opens its own.
