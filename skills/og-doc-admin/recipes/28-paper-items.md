# Paper items: location, lending, overdue

**Example:** "Was ist gerade ausgeliehen?" / "Welche Akten sind überfällig?" / "Die Bauakte liegt jetzt in
Raum 2" / "Wer kriegt die Überfällig-Erinnerung?"
**Role:** the overview shows what the admin may read; lending, returning and moving need the right to
change the document.

A paper item is a document without a file (medium „Papier"); a scan checked in later makes it „Hybrid".
It lies at a location from the value list „Standorte" and can be lent to a person until a date. See ADR
0292 Decision 3.

1. **Overview:** `dms paper lent` (all lent items, the longest overdue first) or `dms paper lent --overdue`.
2. **Move:** plan the new location (a key of „Standorte": `dms value-list show Standorte --active-only`).
   After a yes: `dms paper move <document-id> --location <key>`. A location not in the list is refused:
   add it first (recipe 26).
3. **Lend / return:** after a yes `dms paper lend <document-id> --to <user> --due <YYYY-MM-DD>`;
   `dms paper return <document-id>`.
4. **Reminders:** past the due date, the borrower and the members of the role „Registratur"
   (`paper-registry`) are told, again every 7 days until the return. Who is in the role:
   `dms role list` and its assignments (recipe 01 to add someone, after a yes). Nobody is in it by
   default - say so if the admin expects reminders.
5. **Verify:** `dms paper lent` again.

Creating a paper item, its medium badges and the file's medium are in user-ui (upload dialog
„Papierstück ohne Datei erfassen"). xdomea carries the medium and the file's location (recipe 21).
