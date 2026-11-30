# Evidence-preserving storage (TR-ESOR)

**Example:** "Bind unsere TR-ESOR-Middleware an" / "Akten sollen bei der Registrierung beweiswerterhaltend
archiviert werden" / "Ist der Bescheid XY beweiswerterhaltend archiviert?"
**Role:** domain-admin-preservation (`admin.preservation`, `preservation.submit`); restoring a version
also needs the archive retrieval role (default `dms-admin`).

OG Doc hands documents to a certified TR-ESOR middleware over S.4 and keeps its own copy. The middleware
keeps the evidence (hash trees, timestamps, renewal). OG Doc is **not** TR-ESOR-certified itself: never say
it is. See ADR 0279.

**Connect** (once):
1. `dms preservation config`: what is set; `has_client_key` says whether a key is stored. Never print or
   ask for the key in the chat: the admin passes it as a file.
2. **Plan:** the S.4 address (https), the profile if the operator names one, the installation's
   identifier, and the CA, client certificate and key files.
3. After a yes: `dms preservation set --endpoint … --ca-cert ca.pem --client-cert client.pem --client-key
   client.key [--profile …]`. Submission stays off.
4. `dms preservation test`: it must say `OK` and list the profile. If it fails, report the message (TLS,
   unreachable, profile not offered) and stop.
5. Only then, after another yes: `dms preservation set --enabled`.

**Which documents go:** the object type's `preservation`:
- `off`;
- `on_registration`;
- `on_close` (a case referencing the document closes);
- `manual`.

Change it with recipe 05 (`object-type update --file`, field `preservation`). Once a document is in
preservation, its new versions follow by themselves. Documents registered **before** a type was switched
on are not caught up: say so.

**One document by hand:** `dms preservation submit <document-id> [--version N]`. Exit 1 means the record
is `failed`, and its `error_message` says why.

**Status and evidence:**
- `dms preservation records [--document <id>] [--state …]`:
  - `submitted`: handed over;
  - `preserved`: the evidence record was fetched and checked against the middleware's copy;
  - `failed` with `retryable` true: retried by itself; false: given up.
- `dms preservation check <record-id>`: fetch and check now. Exit 1 means the check failed: a changed copy
  in the middleware is serious; report it, don't retry it away.
- `dms preservation evidence <record-id> --out nachweis.ers`: the evidence record (RFC 4998) for an
  auditor or a court. XDOMEA and XJustiz exports carry it under `beweiswerterhaltung/`.

**Repair:**
- `dms preservation retry <record-id>`: a failed submission, or a deletion the middleware refused. A refused
  deletion usually means the retention in the package hasn't ended. Explain this before retrying.
- `dms preservation restore <record-id>`: writes the middleware's copy back when OG Doc's own copy is
  missing or damaged. The API refuses with 409 while OG Doc's copy is intact. Irreversible for the live
  file: ask first.

**Alerts** come from monitoring-defaults ≥ 1.5.0: „Beweiswerterhaltung aufgegeben", „… überfällig",
„Beweisnachweis ungültig". If they are missing, offer the package (recipe 04).
