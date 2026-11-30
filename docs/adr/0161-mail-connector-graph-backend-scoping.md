# 0161 — Microsoft Graph/O365 mailbox backend for `mail-connector`: scoping

**Status:** accepted (P43-S3 scoping; built in P103-S1, see the addendum at the end)
**Context:** P43-S3 (Post-Roadmap Phase 43, concludes the phase) — a **scoping-only** session, explicitly
no implementation commitment (see `IMPLEMENTATION_PLAN.md` "Phase 43"). Follows up on the corrected gap
framing (`IMPLEMENTATION_PLAN.md`/`PROGRESS.md`): the previously suspected "IMAP is only mocked" gap
does not exist (a real, production-grade `ImapBackend`, live-verified against `greenmail`, already
exists — only the unit test suite mocks at the `imaplib` boundary, ADR 0095, because `mailpit` has no
IMAP server). What genuinely remains unbuilt is a Microsoft Graph/O365 backend for organizations on
Exchange Online, which this session scopes.

## Decision

**Recommend building a `GraphBackend` as a fourth `MailboxBackend` implementation inside the existing
`mail-connector` service — not a new service, not a change to the existing interface.** ADR 0095 already
anticipated exactly this ("a new protocol only implements `MailboxBackend`, the rest of the service
remains unchanged") and that anticipation holds up under this session's own scoping: `MailboxBackend`'s
single abstract method, `fetch_new_messages() -> list[RawIncomingMessage]`, is small enough that Graph
slots into it without any interface change.

Concrete recommendations for the future build session:

1. **Auth: OAuth2 client-credentials flow with application permissions** (`Mail.Read`, Azure AD app
   registration, tenant-admin-consented once), not delegated/per-user permissions — the correct choice
   for a headless service polling a shared/departmental mailbox with no signed-in user present. An
   Application Access Policy on the Azure AD side should scope the app to only the intended mailbox(es),
   not tenant-wide mail access — an operational/runbook concern outside this codebase, but worth naming
   explicitly so a future deployment doesn't skip it.
2. **Fetch raw MIME via Graph's `$value` endpoint, not JSON reconstruction.** `GET /users/{id}/messages/
   {id}/$value` (or `/me/...` for a delegated context, not used here) returns a message's actual raw
   MIME/RFC-822 bytes directly — feeding that straight into the existing `RawIncomingMessage.raw_bytes`
   means `main.py`'s already-existing `email`-stdlib parsing pipeline (`_parse_message`, attachment
   extraction, matching, virus scan, staging) needs **zero changes**. This resolves the one real
   interface-boundary question this scoping session set out to answer: Graph's JSON-shaped API does NOT
   require a second parse path or any change to `RawIncomingMessage`, because the raw-MIME endpoint
   exists and sidesteps the JSON/MIME mismatch entirely.
3. **Change detection: `$filter=receivedDateTime gt <last_poll_timestamp>` polling, not delta queries.**
   Graph's natural "what changed" primitive is a delta query with a persisted delta token, but that would
   require a new column/concept this project's schema doesn't have anywhere yet. A plain
   `receivedDateTime`-filtered poll on the existing `poll_interval_seconds` tick, deduplicated via
   `source_uid` (Graph's message `id` is a stable string, maps cleanly, no `UIDVALIDITY`-style epoch
   problem IMAP has), stays consistent with the existing POP3/IMAP "fetch everything new since last look,
   dedupe on our side" idiom — a deliberate simplification, not a missing feature, for a reference
   implementation.
4. **Token handling stays fully encapsulated inside the new backend** — a small in-memory cache
   (acquire a client-credentials token, reuse until near-expiry, then silently re-acquire) owned by
   `GraphBackend` itself, not a change to the poll-loop idiom or the `MailboxBackend` interface. The
   ~60-90 minute token lifetime comfortably outlives the existing `poll_interval_seconds` (default 20s)
   tick, so this is pure internal backend state, exactly the same encapsulation `ImapBackend` already
   has for its own connection lifecycle.
5. **Config: extend `MailboxConfig.inbound_protocol` with a new `"graph"` literal**, plus
   `graph_tenant_id`/`graph_client_id`/`graph_client_secret`/`graph_mailbox_address` fields on the same
   model, validated by the same per-protocol `model_validator` pattern already used for `imap_*`/`pop3_*`
   fields. **Recommend a client secret over a certificate credential** for this reference
   implementation (simpler, no certificate-management infrastructure to build) — explicitly naming the
   tradeoff Microsoft itself documents (certificates are the longer-lived, more auditable option) as a
   deliberate, reference-implementation-appropriate choice, not an oversight, mirroring this project's
   own established pattern of picking the simpler credential option and documenting the tradeoff (e.g.
   `archival-service`'s single static `EnvKeyStore` key instead of full rotation/multi-tenant key
   management).
6. **Throttling: reuse the existing `libs/dms-retry` full-jitter backoff idiom** (already used by
   `federation-hub-service`'s handover retry, `rendering-service`'s rendition retry) for Graph's `429`/
   `Retry-After` responses — no new retry mechanism needed, a direct application of an already-proven
   library.
7. **No webhook/change-notification support** — Graph supports push subscriptions for near-real-time
   mail notification, but that would need a publicly reachable HTTPS callback endpoint and a renewal poll
   loop of its own for the subscription lease, a materially larger undertaking than this reference
   implementation's existing "poll on a fixed interval" model justifies. Explicitly out of scope, named
   here so it isn't silently reinvented as a requirement by a future session without this context.

## Rationale

- **Why a fourth backend, not a new service**: the entire value of `MailboxBackend`'s narrow interface
  (already proven across POP3/IMAP) is that a new protocol is a self-contained implementation detail,
  not a service boundary change — reusing that design exactly as ADR 0095 already anticipated confirms
  the interface was designed well enough to not need revisiting three protocols later.
- **Why the `$value` raw-MIME endpoint is the load-bearing finding of this scoping session**: without
  it, the natural-seeming path would be "convert Graph's JSON message shape into something the existing
  `email`-stdlib pipeline can parse" — a real, nontrivial reconstruction problem (headers, MIME
  boundaries, attachment encoding) that would have forced either a second parse path in `main.py` or
  meaningful surgery on `RawIncomingMessage`. Confirming that Graph already exposes the actual raw bytes
  directly removes that problem entirely — this is exactly the kind of premise a build session should
  not discover the hard way mid-implementation, which is why finding it now, in a scoping pass, has real
  value (consistent with this phase's own established pattern of verifying premises before committing to
  an approach — see ADR 0159's XDOMEA-export verification and this phase's two prior corrected-premise
  sessions, P42-S1/P42-S3).
- **Why application permissions over delegated permissions**: delegated permissions need a signed-in
  user's consent and refresh token, which does not exist for an unattended background poller with no
  human present at 3am — application permissions with client-credentials are the standard, documented
  pattern for exactly this "service polls a mailbox with nobody watching" shape, and Microsoft's own
  Graph documentation treats it as the expected choice for headless mail integrations.
- **Why polling over delta queries/webhooks**: both would be more "correct" in an absolute sense
  (delta queries are more efficient than repeated `$filter` scans; webhooks are lower-latency than
  polling), but both need new persisted state (a delta token; a subscription lease) this project's schema
  has never needed before, for a service that already polls on a fixed interval everywhere else. Matching
  the EXISTING idiom is the right level of ambition for a reference implementation extending an existing
  pattern, not introducing a second one alongside it.
- **Why this is flagged as a genuinely new kind of engineering for this codebase, not a routine
  extension**: confirmed by checking every existing external-trust mechanism in the project — Keycloak
  bearer tokens are internal/user-facing, `federation-hub-service`'s trust model is RSA request-signing
  (explicitly NOT bearer/OAuth2, ADR 0028/0039), and `fleet-management-service`'s agent key is a static
  shared secret. Nothing today acquires, caches, or refreshes a token issued by an external, third-party
  identity provider. A build session should budget real time for this even though the CONCEPTUAL mapping
  onto the existing `MailboxBackend` interface is clean — the novelty is in a small, self-contained piece
  (the token client/cache), not in the rest of the integration.
- **Why a client secret, explicitly, over a certificate**: this project has repeatedly chosen the
  simpler credential shape for a reference implementation while documenting the production tradeoff
  rather than building the more complex option nobody has asked for yet (the same judgment call already
  made for `archival-service`'s encryption key). A future session or a real deployment can add
  certificate support later without revisiting this scoping's other conclusions.

## Consequences

- **A future build session inherits a fully bounded starting point**: auth model decided (client
  credentials, application permissions), the interface-boundary risk resolved (raw-MIME `$value`
  endpoint, no `RawIncomingMessage`/parsing changes needed), change-detection mechanism decided (polling
  with `$filter`, not delta/webhooks), credential shape decided (secret, not certificate), and the one
  genuinely novel piece of engineering (external OAuth2 client-credentials token acquisition/caching)
  named explicitly rather than discovered mid-implementation.
- **No code diff in this session** — `mail-connector` is unchanged. `PROGRESS.md` marks this session
  explicitly as scoping-only, no feature, per Phase 43's own Definition of Done.
- **This concludes Phase 43** ("Build/Scoping Sessions for Larger Topics") — `graphify update .` now
  runs, per the standing "only at phase-end" rule.
- **The recommended Graph backend itself remains scoped, not scheduled** — no session number assigned,
  awaiting a future phase if an installation actually needs Exchange Online mailbox support (this
  project's own IMAP/POP3 backends already cover any mailbox that still permits basic auth/IMAP, which
  remains the majority case outside organizations that have specifically disabled it in favor of modern
  auth).

## Built in P103-S1 (addendum)

User decisions this session:
- the first sync fetches only mail from the setup on;
- the sender mailbox is selectable: a Graph mailbox sends through Graph, otherwise SMTP as before;
- mail stays unchanged in Microsoft 365 after fetching.

**Where the build differs from the scoping above:**
- **Delta queries instead of `$filter` polling** (the plan for P103 asked for them, and mailboxes now
  live in a table, ADR 0244, so the state has a home). The delta link is stored per mailbox
  (`graph_delta_link`), so each tick asks only for what changed.
- **Throttling** follows Graph's own `Retry-After` (at most three tries, capped at 30 s) instead of
  `dms-retry`'s jittered backoff: Graph says how long to wait.

**The backend** (`backends/graph_backend.py`, `GraphBackend`):
- **Sign-in:** OAuth client credentials (`scope=https://graph.microsoft.com/.default`) with a client
  secret. The token is cached per authority, tenant and app until two minutes before it expires, since
  the backend object is rebuilt on every tick. A `401` signs in again once (a revoked or rotated token).
- **First sync:** a delta query over the inbox with `receivedDateTime ge <setup time>` (`graph_since`,
  set when the mailbox is created). Years of existing mail don't flood the mail room.
- **Each new message:** fetched as raw MIME (`$value`), so the parsing pipeline is unchanged. Removed
  items (`@removed`) are skipped. Immutable ids (`Prefer: IdType="ImmutableId"`) keep a message's id
  when it is moved in Outlook; the id is the `source_uid`.
- **Read-only:** only GET requests while fetching; nothing is marked read or moved.
- **Delta state:** saved by the poll tick only after every fetched message is processed. A failure in
  between fetches the same messages again, and dedupe by id skips the known ones.
- **An expired delta link (`410`)** restarts from one hour before the last successful sync.
- **A changed tenant, app or mailbox address** clears the delta link and sets a new start time; a
  rename keeps them.
- **`graph_since` changes meaning after the first sync:** before it, the setup time; after it, the
  last completed sync (what a `410` restarts from). The admin API therefore also returns
  `graph_synced`, and the list says „Mails ab …" before and „Abgeglichen: …" after the first sync.
- **The connection test** signs in and reads the inbox's item count. The error names the cause:
  sign-in (`invalid_client`, wrong tenant), `404` (no such mailbox in the tenant), `403` (permission
  missing or an Application Access Policy excludes the mailbox).

**Sending:** `POST /outbound` takes an optional `from_mailbox_id`.
- **Allowed:** an enabled Graph mailbox the caller has access to (as for reading it); anything else
  is `422`.
- **How:** the message is built as before (attachment from `related_document_id` included) and sent
  with `sendMail` as raw MIME from the mailbox's address. Microsoft 365 files it under „Gesendete
  Elemente".
- **Recorded:** `outbound_message.from_mailbox_id`/`from_address`.
- **Without it:** SMTP as before.

**Data:** `mailbox` gets `graph_tenant_id`, `graph_client_id`, `graph_mailbox`, `graph_delta_link`
and `graph_since`; `host`, `port` and `username` become nullable. The client secret is stored
encrypted in the existing password column (ADR 0244) and is write-only like every password.

**Frontends and tools:**
- **admin-ui** („Postfächer"): protocol „Microsoft 365 (Graph)" with Postfachadresse, Tenant-ID
  (Verzeichnis-ID), Anwendungs-ID (Client-ID) and Geheimer Clientschlüssel, and a hint on the app
  registration. The list shows „Microsoft 365 (Graph) · address" and „Mails ab …".
- **user-ui** (Poststelle, „Neue Nachricht"): an „Absender" select appears when an enabled Graph
  mailbox is visible: „Poststelle (Standardabsender)" or „Name (address)".
- **CLI:** `dms mailbox test|create|update` take a Graph configuration file (`inbound_protocol`
  "graph", the client secret as `password`); `list` shows `graph_mailbox`.

**Operations (the tenant's admin, once):**
1. Register an app in Entra ID.
2. Grant the application permissions `Mail.Read`, and `Mail.Send` for sending; give admin consent.
3. Create a client secret and note its expiry: a new secret must be entered before it runs out.
4. Limit the app to the intended mailboxes with an Application Access Policy (Exchange Online
   PowerShell `New-ApplicationAccessPolicy`, or RBAC for Applications). Without it, the app may read
   every mailbox in the tenant.

**Tested against a Graph mock** (`tests/graph_mock.py`): token endpoint, delta paging, `$value`,
`sendMail`, throttling, revoked tokens, an expired delta link and refused access. There's no real
tenant here, so live use against Microsoft 365 is environment-blocked; the endpoints and headers
follow Microsoft's documentation.

**Live against the running stack:** the same mock served over HTTP. The container was pointed at it
through `DMS_GRAPH_AUTHORITY_BASE_URL`/`DMS_GRAPH_API_BASE_URL`; the setup, the poll loop and sending
went through the real UIs.

**Found and fixed while checking:**
- **Encoded headers:** `_parse_message` left RFC 2047 encoded words undecoded
  (`=?utf-8?q?Musterstra=C3=9Fe?=`). This affected every protocol: older POP3 mails in the mail room
  showed the same. Subject, sender and attachment names are now decoded; mails already stored stay as
  they are.
- **Error lines:** a Graph error's line no longer starts with the class name (`GraphError: …`); POP3
  and IMAP errors keep theirs.
- **Narrow screens:** the compose form ran off the right edge on narrow screens. The shared inline-form
  rule in user-ui now wraps, and a select stays within the pane.
- **Password hint:** „Leer lassen, um das gespeicherte Passwort zu behalten" showed on new mailboxes
  too; it now shows only when a secret is stored.

**Not covered:**
- certificate credentials;
- push notifications (webhooks);
- folders other than the inbox;
- national clouds (the authority and API URLs are settings, `DMS_GRAPH_AUTHORITY_BASE_URL` and
  `DMS_GRAPH_API_BASE_URL`, but untested).
