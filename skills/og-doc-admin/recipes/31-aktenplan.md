# Aktenplan (draft, table import, release)

**Example:** "Spiel unseren Aktenplan aus der Excel-Liste ein" / "Lege die Einheit 01.23 still" /
"Was ändert sich, wenn wir den Entwurf freigeben?"
**Role:** Aktenplan verwalten (`admin.aktenplan`); reading is open.

The installation has one Aktenplan in versions: one released, at most one draft. Every change goes into
the draft; the release replaces the released version as a whole. Units keep their id across versions. A
released unit is **stillgelegt** (no new files), never deleted. A unit without children is a
Betreffseinheit; files are created only there. See ADR 0293.

1. `dms aktenplan show` (the released tree), `dms aktenplan show --draft`.
2. No draft yet: `dms aktenplan draft --note "<why>"` (a copy of the released version).
3. **Table import (CSV/XLSX):** `dms aktenplan import <file>` guesses the columns and shows the preview
   (new, changed, unchanged, unreadable rows). Nothing is written. Correct the assignment with
   `--column kennzeichen=<column> --column title=<column>` (also `parent`, `level`, `aussonderungsart`,
   `retention_years`, `description`). Without `parent` or `level` the hierarchy comes from the
   Kennzeichen's structure („01" → „01.2" → „01.23").
4. **Plan:** name the counts, the unreadable rows and their reason. After a yes: the same command with
   `--apply`.
5. **Before releasing:** `dms aktenplan diff`, and say what changes (new, changed, stillgelegt units).
   Release only after an explicit yes: `dms aktenplan release`.
6. Single corrections (title, Aussonderungsart A/B/V, retention, stilllegen) in the admin UI „Aktenplan"
   (draft view).

**Don't:** release without the diff and a yes; delete a released unit (stilllegen instead); discard a
draft someone else is working on (`dms aktenplan discard` only when asked).

**Files at units (since P109-S6):** a folder type gets an Aktenzeichen format with
`{Aktenplankennzeichen}` (numbered per unit and year) and can require a unit (admin UI object types,
„Neue Akten verlangen eine Aktenplaneinheit"). A new file then inherits the unit's retention and
Aussonderungsart; the Aussonderung reads the unit currently released (A/V as proposal, B without).

**xdomea (since P109-S6b):**
- `dms aktenplan xdomea-import <0301.xml> --own-name "<Behörde>" --receipt 0302.xml` puts a received
  plan into the draft. Nothing is released; the receipt goes back to the sender.
- `dms aktenplan xdomea-export -o plan.xml --recipient "<Empfänger>"` writes the released version as a
  0301.
