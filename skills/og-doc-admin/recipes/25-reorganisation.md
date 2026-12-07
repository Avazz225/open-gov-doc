# Reorganisation: moving files after an organisational change

**Example:** "Das Bauamt wird aufgelöst, seine Akten gehen ans Amt Planen" / "Häng den Aktenplan-Ordner X
unter Y und setz die Federführung auf Amt Neu" / "Wie weit ist die Neuordnung?" / "Warum ist der
Lauf fehlgeschlagen?"
**Role:** domain-admin-reorganisation (`admin.reorganisation`), plus `folder.write` on every source
folder and new parent: a run acts with **the starter's own rights**.

Background: `docs/services/reorg-service.md`. A run moves the mapped folders with everything below
them, so rights follow the new place. It sets the responsible unit (default attribute „Federführung")
on the folders, their documents and the cases of those documents. A new Kennzeichen is issued **only**
where a document's number collides with another's; the old number stays in `Kennzeichen_vorher`.

**Planning a run** (plan first, each step after a yes):
1. **Ask:** which folders move where, and the new unit per row. The mapping is a CSV
   (`source_folder_id,target_parent_id,value`) or JSON. Resolve folder ids with the admin. Never guess
   them from names alone.
   - Ask about the attribute only if it isn't „Federführung" (`--attribute`).
   - Ask whether Kennzeichen should be renumbered on conflicts (default yes; `--no-renumber`).
2. **Create the draft:** `dms reorg create "<Name>" --mapping <file>`. Then run the **dry run**:
   `dms reorg plan <run> --wait`. It changes nothing.
3. **Show the dry run:** counts per kind and per row, and the problems.
   - `plan_failed`: name the blocking problems (a refused move, overlapping rows, a source without
     rights, a row with nothing to do). Fix the mapping with the admin and plan again.
   - Warnings (a case linked to two rows with different units, where the first row wins) need a
     decision from the admin, not from you.
   - `dms reorg items <run> --kind document --limit 20` shows samples.

**Starting** (only after a yes to exactly this dry run):
- `dms reorg start <run> --wait`.
- **„wartet auf Freigabe"** (four eyes on `reorg.run.start`): report the request id. A second person
  approves. Never approve it yourself, and never push for it.
- Say what happens: the moves are done first, then units and Kennzeichen, in batches. Ordinary work
  goes on during the run. For scale: 22,000 objects took about 8 minutes on a test cluster. Only the
  person who made the dry run can start it.

**Watching and after:**
- `dms reorg show <run>`: state, percent, objects per minute. `dms reorg pause <run>` stops after the
  current batch, and `start` resumes it.
- `dms reorg report <run>`: done, failed and skipped per kind, and Kennzeichen before → after. Summarise
  it, and **verify** with samples: `dms reorg items <run> --state done --limit 10` (each item's
  before → after). Rights at the new place: `dms permission explain <person> <folder>`.
- **`completed_with_errors`:** show the errors (`dms reorg items <run> --state failed`). A further
  `start` retries **only** the failed items. Offer it after a yes, once the cause is clear (for example
  a rights problem fixed, or a database switch-over that ended).

**Diagnosis** (read-only):
- „Lauf hängt": `dms reorg show <run>`. If it's `running` and the percent doesn't move, another
  replica takes over a stale run after a while. If it's `queued`/`awaiting_approval`, it is waiting
  for its approval.
- „Warum fehlgeschlagen?": `dms reorg items <run> --state failed` gives the error per object, and
  `dms permission explain <starter> <folder> --permission folder.write` checks rights.

**Don't:**
- start a run before the admin has seen its dry run, or start a run someone else planned;
- delete a run that is planning, queued, running or awaiting approval;
- move folders one by one around the run, or edit the database, to "speed it up";
- promise that rights *assigned directly on cases* change: cases get the new unit, their own role
  assignments stay.
