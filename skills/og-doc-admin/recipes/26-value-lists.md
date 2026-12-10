# Value lists (selection lists for attributes)

**Example:** "Leg eine Auswahlliste Gemarkungen an" / "Nimm ‚Altstadt' aus der Liste raus" / "Wir brauchen
Standorte für die Papierakten"
**Role:** Objekttyp-/Workflow-Konfiguration (`admin.object_config`) to change; reading is open.

A value list is a central catalogue: an attribute of type `choice` names it, and every type using the
list offers the same entries. An entry is never deleted while documents hold its key - it is
**deactivated**: no longer offered, still shown on the documents that have it. See ADR 0292 Decision 1.

1. `dms value-list list`; `dms value-list show <name>` shows the entries and which types use it.
2. **Plan:** the list's name, the entries (key and label). Many entries come as a CSV with the header
   `key,label[,description[,active]]`.
3. After a yes:
   - a new list: `dms value-list create <name> --description "…" --csv <file>`;
   - one entry: `dms value-list set-entry <name> <key> --label "…"`;
   - many at once: `dms value-list import <name> <file>` (keys already there are updated, none removed).
4. **Removing** an entry ("nimm X raus"): `dms value-list deactivate <name> <key>`. Say that existing
   documents keep it and that `dms value-list activate <name> <key>` brings it back.
5. **Verify:** `dms value-list show <name> --active-only`.
6. A list is used by an attribute of a type (recipe 05, attribute `{"type": "choice", "value_list":
   "<name>"}`). `dms value-list delete <name>` only works for a list no type uses; ask first.

**Paper locations:** the list „Standorte" holds the rooms and shelves of paper items (recipe 28); its
name is document-service's setting `paper_location_value_list`.
