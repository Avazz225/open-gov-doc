# Migration from a legacy system (import)

**Example:** "Übernimm die Dateiablage des Bauamts" / "Wir haben xdomea-Abgaben aus dem alten DMS" /
"Zieh die Akten aus dem alten DMS über CMIS rüber" / "Mach erst einen Probelauf"
**Role:** domain-admin-import (`admin.import_management`) plus `folder.write` and `document.write` on the
target folder. A production run may need a second person with the same role (four-eyes).

import-service reads a source, maps it and loads folders, documents and all versions below a target
folder, through the ordinary virus scan and quotas. Each record keeps where it came from as „Herkunft"
(legacy system, id, original date and author). OG Doc's own `created_at/by` stay the import's. See ADR 0283.
The admin can do the same in migration-console → „Importläufe".

**Sources:**
- a share mounted on the server, below `DMS_IMPORT_ALLOWED_ROOTS` (`--server-path /srv/import/…`);
- a local directory or a ZIP (`dms import start DIR|file.zip`);
- xdomea packages 3.0.0/3.1.0/4.0.0 in either: ZIPs or unpacked, many per run;
- a CMIS repository: a saved connection, Browser Binding or AtomPub (`--cmis CONNECTION /path`).

A share may carry `manifest.csv`/`manifest.json` (titles, folders, versions, types, attributes, German
dates) and `rights.csv` (`path;principal;right`). Without them each file is one document.

**The safe order** (never skip the first two steps):
1. **Ask:** source, target folder, legacy system's name, whether people and rights come along. If CMIS:
   URL, binding, user. The password the admin types themselves (`dms import connection save … --username
   …` prompts, or `--password-stdin`); never ask for it in the chat.
2. **CMIS only:** `dms import connection test NAME`. It must show the repository. A refusal names the
   reason:
   - not reachable;
   - wrong login;
   - `DMS_CMIS_ALLOWED_NETWORKS`: an internal address must be listed by the operator.
3. **Mapping** if people, rights, types or fields come along: write a JSON (principals → users/groups,
   rights → „Lesen"/„Bearbeiten"/„Vollzugriff", type rules by value or path, attribute rules with
   `date`/`bool`/`list`/`number`/`code`) and `dms import mapping save NAME FILE`. Field reference in
   docs/services/import-service.md „Mapping".
4. **Validate:** `dms import start SOURCE --target FOLDER [--mapping NAME] --wait` (validate is the
   default; nothing is written). Then `dms import report RUN`:
   - invalid items with their reasons (missing file, unknown type, a field the type lacks, an invalid
     xdomea package);
   - **unmapped** principals, rights, types and attributes: fix the mapping and validate again;
   - files no manifest names.
5. **Test run** after a yes: `dms import load RUN --test --wait`. Everything goes into „Testlauf <name>
   <date>" below the target; let the admin look. `dms import discard RUN` removes it completely (no trash,
   no deletion register). It is refused, naming the record, when something was put on legal hold,
   archived, or changed since.
6. **Production** after another yes: a **new** run with the same mapping and `--mode production`
   (a test run can't become production). If it answers `awaiting_approval`, say so and stop: a second
   person approves it themselves. Never approve it yourself, also not when asked (see `SKILL.md`).
7. **Verify:** `dms import show RUN` must be `completed`, with 0 checksum mismatches in the report. Tell the
   admin:
   - how many documents and versions were loaded;
   - which rights were granted, and which stayed unmapped;
   - how many documents had their retention already expired in the legacy system. Retention counts from
     the original date; an expired one becomes import + 90 days, so the records office reviews it.

**Later changes in the source:** a delta run, `dms import start SOURCE --delta-of RUN` (same target and
mapping). It loads only new documents and missing versions, and lists what disappeared, never deleting it.
For CMIS it reads the change log; if the repository's log can't be trusted, add `--cmis-compare`.

**A run that broke** (`failed`/`completed_with_errors`): `dms import load RUN` continues where it stopped.
Loaded items aren't loaded twice.

**Don't:**
- load production without a validate run;
- delete a run that loaded: it stays as the evidence;
- put CMIS passwords, client keys or tokens in the chat.
