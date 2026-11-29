# Storage quota for a filing area or teamspace

**Example:** "Begrenz den Teamspace Recht auf 50 GB" / "Warum kann im Bauamt keiner mehr hochladen?"
**Role:** domain-admin-storage (`admin.storage`)

A quota applies to a folder directly below the root (a teamspace root is one too), with everything beneath.
Every stored version counts, the trash included. A full area refuses users' uploads, new versions and moves
into it; versions made automatically (OCR text layer, signatures) go on and count. See ADR 0278.

1. `dms storage-quotas list --all`: the areas, their usage and existing quotas.
2. **Plan:** the area (its folder id from the list), the limit (e.g. `50GB`), the warning threshold
   (default 80 %). Say how full it is already: a limit below the usage blocks uploads at once.
3. After a yes: `dms storage-quotas set <folder-id> 50GB --warn 85`.
4. **Verify:** the answer shows usage, limit and state; `dms storage-quotas list` again.
5. Alerts come from the rule „Speicherkontingent" of the monitoring default package (≥ 1.4.0): warning at
   the threshold, error when full. If it is missing, offer the package (recipe 04), don't create rules
   by hand.

**Diagnosis** ("keiner kann hochladen"): `dms storage-quotas list` shows `VOLL`. Freeing space means
purging the trash or old versions (not the skill's job: point to the admin UI), or raising the limit
after the admin agrees. `dms storage-quotas refresh` recounts at once after a cleanup (otherwise every
5 minutes). Removing a quota (`dms storage-quotas remove <id>`) makes the area unlimited: ask first.
