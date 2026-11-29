# Who changed what?

**Example:** "Wer hat den Dokumenttyp geändert?"
**Role:** domain-admin-query-console

`dms query events list --subject <object-id>`, or `--actor <user-id> --since 2026-11-01T00:00:00Z`.
Summarise who, what and when.
- Newest first, at most 100 events per call. For "zuletzt" the first entry is the answer; narrow with
  `--since` for older questions.
- `403` names the missing role (`domain-admin-query-console`): say so and stop. The admin can look it up
  in the admin UI's „Forensik-Trace".

**Older than 6 months** (P101-S3b, ADR 0274; role `domain-admin-audit`):
- **Archived months:** months older than the live window are archived. Query console and forensic
  trace then report `coverage`: "Ausgelagert und möglicherweise mit Treffern: 2026-03".
- **Restore:** `dms audit restore 2026-03` (each segment checked, 30 days), then ask again. Say that the
  restore itself is audited.
- **Expired events:** they are stubs in the archive (no content, no person) and can't be brought back.
  That is retention, not data loss. `dms audit retention` shows the periods.
- **Chain in doubt:** `dms audit verify --full`.

