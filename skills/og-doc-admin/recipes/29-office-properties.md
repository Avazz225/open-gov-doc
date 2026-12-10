# Office properties (Word/Excel fields from the DMS)

**Example:** "Das Aktenzeichen soll in unseren Word-Vorlagen automatisch stehen" / "Welche Felder bekommt
eine heruntergeladene Datei?" / "Warum steht im Dokument nicht das Kennzeichen?"
**Role:** Objekttyp-/Workflow-Konfiguration (`admin.object_config`).

A document type names which fields a downloaded or checked-out Word, Excel, PowerPoint or OpenDocument
file carries as custom properties. In Word they are `DOCPROPERTY` fields („Feld einfügen" →
DocProperty), and „Felder aktualisieren" shows the current values. The stored file never changes;
signed, archived and quarantined files, services and WebDAV/CMIS get it as stored. When a person checks
in a file whose properties say something else, OG Doc proposes the changed attributes, and they are
taken only on confirmation. See ADR 0292 Decision 4.

1. `dms object-type list`; `dms object-type office-properties <type-id>` shows the current list.
2. **Plan:** the fields - system fields `title`, `kennzeichen`, `aktenzeichen` (of the file),
   `vorgangsnummer`, `version`, `author`, `status`, or `attr:<attribute>` - and, if wanted, the name in
   the file (default `OGDoc.<field>`, e.g. `OGDoc.Kennzeichen`). Templates that already use a name
   need exactly that name.
3. After a yes: `dms object-type office-properties <type-id> kennzeichen aktenzeichen attr:Gemarkung=Gemarkung`
   - this sets the whole list; every other part of the type stays as it is.
   `dms object-type office-properties <type-id> --clear` removes them all (ask first).
4. **Verify:** `dms object-type office-properties <type-id>`; a test download in user-ui shows the
   values under „Datei → Informationen → Eigenschaften".

**Diagnosis** ("steht nicht drin"): the type has no such property; the file was opened through WebDAV
(gets the stored file); it is signed, archived or in quarantine; or the field has no value (e.g. no
Kennzeichen yet). Only attributes are ever taken back from a file - system fields never.
