# Aussonderung to the archive and Abgaben (xdomea)

**Example:** "Biete die fälligen Akten dem Stadtarchiv an" / "Was hat das Archiv bewertet?" / "Warum hängt
der Aussonderungslauf?" / "Gib den Bescheid XY an das Landratsamt ab" / "Welche xdomea-Nachrichten
unterstützt OG Doc?"
**Role:** domain-admin-deletion (`admin.deletion`) for the Aussonderung; archival rights for the Abgabe
export (`archival.read` for the list).

OG Doc offers records past their retention to the competent archive (xdomea 0501–0507). It deletes them
only after the archive's answer, and kept ones only after the archive's import confirmation. See ADR
0285 and the operator guide `docs/operations/xdomea-aussonderung.md`. The admin UI page is „Aussonderung
an das Archiv".

**Offering decides deletion.** Creating a run, advancing it, and switching the Aussonderung on or off are
changes. Show the plan and wait for a yes. Never release an item or cancel a run without one.

## Set it up
1. **Look:** `dms aussonderung config show`.
2. **Ask:**
   - the archive's name and short name, and the own authority's;
   - the version (4.0.0 or 3.1.0) and the procedure (full, or simplified: transfer straight away), as
     agreed with the archive;
   - the transport: download/upload, or the exchange folder (`exchange_dir` shows whether one exists);
   - optionally a schedule in days.
3. **Say plainly:** once it is on, folders and documents past their retention are no longer deleted by
   OG Doc; they wait for a run.
4. **Save** after a yes. Write a JSON with the fields of `config show` and `"enabled": true`, then
   `dms aussonderung config set FILE`.

## A run
1. **Due:** `dms aussonderung due` lists what would be offered (Akten with their content, single
   documents, circulation folders). Exempt types („nicht anbietungspflichtig") don't appear.
2. **Create** after a yes, for everything or a selection: `dms aussonderung create` or
   `dms aussonderung create --select folder:<id> --select document:<id>`. Report the run id and its
   first message (0501, or 0503 when simplified).
3. **Manual transport:** the admin sends the message themselves. Download it with
   `dms aussonderung download <message> --out FILE`; the run shows the message ids
   (`dms aussonderung show <run>`).
4. **Answers:** with the exchange folder they come by themselves. `dms aussonderung poll` reads them
   now. Otherwise the admin gives you the file: `dms aussonderung upload FILE`.
5. **Status:** `dms aussonderung show <run>`. Explain per object:
   - the evaluation: A archivwürdig, V vernichten, B noch offen;
   - `deleted` with the Archivkennung, or `import_failed` with the archive's reason.
6. **Next step now** (deletions, the transfer) after a yes: `dms aussonderung advance <run>`. Otherwise it
   runs at the next archival tick.

## "Der Lauf hängt"
- **Run still `offered`/`transferred`:** the archive hasn't answered. Check
  `dms aussonderung messages --status unmatched`: an answer there fitted no run (wrong process id or
  reference) and had no effect. The archive must resend.
- **Items `undecided` (B) or `import_failed`:** they keep the run open. The admin clarifies with the
  archive.
  - **Release** after a yes: `dms aussonderung release <run> <item>`. The object stays and becomes due
    again.
  - Or start a new run for it later.
- **Cancel** only before the transfer, after a yes: `dms aussonderung cancel <run>`.
- **An item with a deletion error:** usually a document was added after the offer. Nothing was deleted.
  Report it.

## Abgabe to another authority
1. **Export** after a yes: `dms abgabe export document <id> --to "<authority>" --out FILE`, or `case`.
   Add `--version 3.1.0` when the recipient needs it. Report the Abgabe id.
2. **Confirmations:** the recipient's 0403/0402 are uploaded with `dms aussonderung upload FILE` or come
   through the exchange folder.
3. **Check:** `dms abgabe list` shows the state (`sent`, `received`, `imported`, `import_failed`).
4. **Deleting after an Abgabe** is not part of this. OG Doc deletes nothing on a 0402; point to the
   normal deletion rules.

## "Welche xdomea-Nachrichten unterstützt OG Doc?"
Run `dms xdomea conformity` and summarise: the versions built and read, per message sent/received and
the state.
- It is a **self-declaration**. Never say OG Doc is xdomea-certified; there is no certification.
- Not supported: 0511–0515 and XTA transport.
