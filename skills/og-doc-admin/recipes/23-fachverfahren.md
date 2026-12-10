# Connecting a Fachverfahren („Fachverfahren-Anbindung")

**Example:** "Bind die Bauamt-Software an" / "Das Fachverfahren soll über Änderungen in der Akte X
informiert werden" / "Warum sieht das Fachverfahren den Ordner nicht?" / "Kommen die FVDaten an?"
**Role:** domain-admin-users (`admin.user_management`); rights on the folders it works in come from
the role assignments you create.

A Fachverfahren signs in as its own connection (OAuth client credentials) and only ever has the rights
of that connection's service account. „everyone" doesn't apply to it. Channels: REST, webhooks, CMIS,
OData, xdomea FVDaten, and hand-overs from people. Operator guide: `docs/operations/fachverfahren.md`.
Vendors get the templates in `connectors/templates/`.

**Setting one up** (plan first, each step after a yes):
1. **Ask:** the name, which folders it works in (ids), read or also write, whether it needs webhooks
   (events, which folder) and FVDaten over an exchange folder. Certificate or secret.
2. **Create:** `dms integration-client create --name "Bauamt-Software" [--rate-limit N]
   [--certificate cert.pem]`. The secret appears once: tell the admin to hand it over securely. Never
   repeat it in a summary or put it anywhere else.
3. **Rights:** pick a role that fits (`dms role list`; e.g. read only, or read and write), then
   `dms role assignment create --principal-type user --principal <principal_id> --role <id> --resource
   <folder>` per folder. The `principal_id` is in the create output („Dienstkonto").
4. **Webhooks** (optional): `dms webhook create --owner <principal_id> --url https://… --event
   document.created --event document.version_created --folder <folder>`. The signing secret appears once,
   for the vendor. `dms webhook test <id>` checks the receiver.
5. **Hand-over targets** (optional): `dms handover targets create --name Bauamt --transport http --url
   https://… --role sachbearbeitung` (or `--transport folder|xdomea --path <relative path>`); an HTTP
   target's signing secret appears once. `dms handover targets available --kind case --id <id>` shows
   what the caller may pick. **FVDaten exchange folder:** no `dms` command; in the admin UI under
   „Fachverfahren-Anbindungen" („xdomea FVDaten"). Say so and describe the fields.
6. **Verify:** `dms integration-client show <client_id>`; `dms permission explain <principal_id> <folder>
   --permission folder.read` (granted); `dms webhook show <id>`.

**Diagnosis** (read-only):
- „sieht nichts / 403 / 404": `dms permission explain <principal_id> <folder>` for the service account; a
  connection without a role there sees nothing — that's by design.
- „Webhooks kommen nicht an": `dms webhook list --owner <principal_id>` (paused? reason),
  `dms webhook deliveries <id> --status failed` (HTTP status, error). After the receiver is fixed:
  `dms webhook update <id> --resume`, and `dms webhook redeliver <delivery>` for the failed ones.
- „FVDaten abgelehnt": the admin UI's „Empfangene Nachrichten" lists status and codes; codes are
  explained in `docs/xdomea-conformity.md` („FVDaten-Rückmeldungen"). `0000004` in an object means
  missing rights on it.
- „Übergabe fehlgeschlagen": `dms handover transfers list --status failed` and `dms handover transfers
  show <id>` (error, HTTP status); the requester or an admin retries with `dms handover transfers retry
  <id>` once the cause is fixed.

**Don't:**
- give a connection rights at the root or a broad admin role to "make it work";
- put client secrets, webhook secrets or tokens in the chat or a file;
- delete a connection without saying that its role assignments are revoked and its subscriptions stop.
