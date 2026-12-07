# Is everything running?

**Example:** "Läuft alles?"
**Role:** domain-admin-monitoring (alerts, and since P106-S3 `registry status`), domain-admin-notification-read (failed notifications)

1. `dms registry status`: services and instances.
2. `dms monitoring alerts`: active alarms.
3. `dms failures list --group`: failed processing, counted by cause (see recipe d2), and
   `dms archival transfers list --status failed`.
4. Only when asked about encryption ("Sind die Dokumente verschlüsselt?"; role
   domain-admin-storage): `dms storage-encryption status` gives the current master key and, per
   storage target, how many copies are on it, on an older key or unencrypted. Unencrypted or
   older copies are brought along by the operator's background job. Don't start anything.
5. Summarise briefly: what is fine, what needs attention, and where it is handled
   (`references/cli.md`, "Admin UI areas").
