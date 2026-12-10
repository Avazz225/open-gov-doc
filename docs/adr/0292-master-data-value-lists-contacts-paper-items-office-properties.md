# 0292 — Master data: value lists, contacts, paper items, Office properties

**Status:** accepted and built (P108-S1, user decisions 2026-12-10; P108-S2 to S8, phase 108 closed)
**Context:** Phase 108. The planning round of 2026-12-07 (IMPLEMENTATION_PLAN „Phase 106+") found four
master-data gaps that the E-Akte processes of phases 109 and 110 build on:

- **Value lists:**
  - attributes are `string`, `integer`, `decimal`, `date`, `boolean` or `reference`, so a selection
    exists only as a free `string` with a pattern;
  - the same list (Gemarkung, Rechtsgrundlage, Sachgebiet) must be repeated on every type.
- **Contacts:**
  - the concept names a special area „Contacts" (2.5), and Beteiligte are a xdomea element
    (`Kontakt`, `KontaktType`);
  - OG Doc only has the small address book of a teamspace (`teamspace_contact`: name, e-mail, phone, note)
    and auth-service's user directory;
  - sender, recipient and Beteiligte of a letter or a case can't be recorded as structured data.
- **Paper items:**
  - a hybrid file - part electronic, part paper in a cabinet - can't be represented;
  - xdomea carries `Medium` (`Papier`, `Elektronisch`, `Hybrid`) on every Schriftgutobjekt and a
    `Standort` on a file, and OG Doc's export writes neither.
- **Office properties:**
  - a downloaded Word or Excel file knows nothing of its Kennzeichen, Aktenzeichen or attributes;
  - a letter template can't show the case number as a field.

An external reference confirmed the shape: single and multi-valued lists, contacts with vCard import, a
contact as an attribute type.

## Decision 1 — Value lists: central, flat catalogues

- **Where:** object-type-service, a new table `value_list` (name, description, active) with
  `value_list_entry`:
  - key, label, an optional description, sort order, active;
  - unique key per list;
  - an entry is deactivated, never deleted, so stored values stay valid and readable.
- **Attribute type `choice`:** `{type: "choice", value_list: "<name>", multiple: false|true}`.
  - The stored value is the key (a list of keys when `multiple`).
  - The constraint engine checks every key against the list's active entries. On update, a key that is
    already stored and was deactivated since passes, so old records stay saveable.
  - Expressions see a single choice as text and a multiple one as a list.
- **Flat:** no hierarchy and no dependent lists (user decision); can be added later without a break.
- **Maintenance:**
  - `admin.object_config`;
  - admin-ui „Wertelisten";
  - CLI `dms value-list …`;
  - CSV import (key, label, description; update by key, no deletion);
  - a configuration-package category `value_lists`, applied before `object_types`.
- **Forms and search:**
  - user-ui upload, detail and search forms render a selection (search: any of several keys);
  - search-service indexes the key and the label, so a search finds both;
  - import-service maps source values onto keys (by key or by label).
- **Audit:** `object_type.value_list.created|updated|entries_imported` (P107-S3's stream).

## Decision 2 — Contacts: a new contact-service, one shared address book

- **Service:** `contact-service`, its own schema `contact`, port 8039. Teamspace contacts stay as they are
  (user decision): a team's private notebook, not master data.
- **Data:**
  - a contact is a `person` or an `organisation`: names, title, an organisation link for a person,
    function/department, postal addresses (typed, after xdomea `AnschriftType`), communication entries
    (e-mail, phone, fax, De-Mail/BeBPo address);
  - a free note, an external id (for synchronisation), active.
- **Visibility:** one shared address book (user decision):
  - `contacts.read` to see (the default role „Jeder" gets it), `contacts.write` to create and change;
  - `admin.contacts` (new role `domain-admin-contacts`) to merge duplicates, delete and import in bulk.
- **vCard:** import (3.0 and 4.0, one or many cards per file, a preview with duplicates by e-mail and name)
  and export of one contact or a selection.
- **Links (user decision: role links plus an attribute type):**
  - `contact_link` holds contact, target kind (`document`, `folder`, `case`), target id and role:
    `sender`, `recipient` or `participant`, plus an optional role label (e.g. „Antragsteller");
  - a link needs write access to the target, checked through its owner service;
  - attribute type `contact` (`{type: "contact", multiple: …}`): the value is a contact id, checked to
    exist by contact-service;
  - the xdomea export writes linked contacts as `Kontakt` of the Beteiligte, and the import reads them
    (matched by external id or e-mail, else created).
- **Search:** contact-service searches its own contacts (name, organisation, e-mail, address).
  search-service indexes the names of a document's linked contacts, so a document is found by its sender.
- **Privacy:** a contact is personal data.
  - Every change is audited (`contact.created|updated|merged|deleted|linked|unlinked`).
  - A deletion on request is refused while links exist; the admin unlinks or anonymises first
    („gelöschter Kontakt" keeps the link's role).
  - A contact without links and without changes for a configurable time is listed for review.

## Decision 3 — Paper items: a document without a file

- **Model:** a document with `medium = "paper"` and no version (user decision).
  - It has a title, an object type, attributes, retention, rights and a place in the file like any
    document.
  - A scan can be added later as its first version, and the medium then becomes `hybrid`.
  - New columns on `document`: `medium` (`electronic`, `paper`, `hybrid`; default `electronic`),
    `location_key`, `lending` fields.
- **The file's medium** is derived: `Hybrid` once it holds a paper or hybrid item, `Papier` when it holds
  only those, otherwise `Elektronisch`. folder-service asks document-service, as for storage quotas.
- **Location:** a key from a value list named in the settings (`paper_location_value_list`, default
  „Standorte"), so the registry maintains rooms and shelves there (user decision).
- **Lending (user decision: with a reminder):**
  - lend to a person with a due date, and return; each step is an event
    (`document.paper.lent|returned|moved`) in the audit trail;
  - past the due date, notification-service tells the borrower and the role named in the settings
    (Registratur), then again every 7 days until the item is returned;
  - a lent item shows who has it and since when.
- **xdomea:** `Medium` on every exported document and file, `Standort` on the file; the import creates
  paper items from `Medium=Papier` without content.
- **What needs care:** every path that expects content - preview, download, rendering, OCR, virus scan,
  signatures, the hand-over - must treat a version-less document as „no content" (an explicit answer,
  not a 404 or 500). The events of a paper item carry no version, and the content consumers skip it.

## Decision 4 — Office properties: both directions, five formats

- **Formats (user decision: Word, Excel, PowerPoint and OpenDocument):**
  - `.docx`, `.xlsx`, `.pptx` through custom properties (`docProps/custom.xml`, the content type and
    relationship added when missing);
  - `.odt`, `.ods`, `.odp` through `meta:user-defined` in `meta.xml`.
- **Which fields:** per object type, a list of properties (`office_properties`) naming a DMS field and a
  property name:
  - the fields are the system fields (title, Kennzeichen, Aktenzeichen of the file, Vorgangsnummer,
    version, author, status) and the type's attributes;
  - a choice writes its label, and a contact its display name;
  - names are prefixed (`OGDoc.`) unless configured otherwise.
- **DMS → file:**
  - on download and on checkout, rendering a copy; the stored version is never changed, so checksums,
    signatures and archive copies stay as they were;
  - a signed file (PAdES, XAdES or an Office signature) and a file in an archive or under a records
    quarantine are delivered unchanged;
  - in Word the properties are usable as `DOCPROPERTY` fields, and a template shows the current
    Kennzeichen after „Felder aktualisieren".
- **File → DMS (user decision: both directions, with confirmation):**
  - on check-in, document-service reads the configured properties of the new version. Values that differ
    from the metadata become a proposal - shown in user-ui's check-in dialog and in the Office add-in;
  - the proposal is applied only when the user confirms it, validated against the object type like any
    edit. System fields are never taken from the file; only attributes are;
  - nothing is applied automatically, and a rejected proposal is not shown again for the same version.
- **Audit:** proposals applied go through the regular metadata-change event with
  `source: "office_properties"`.

## Sessions

The plan (IMPLEMENTATION_PLAN Phase 108) changes as follows. Contacts move before paper items (paper
items use value lists for their location). Office write-back gets a second session for the direction
file → DMS.

- **P108-S2/S3 — Value lists:** catalogue and type (S2); forms, search, import mapping, packages (S3).
- **P108-S4/S5/S5b — Contacts:** service, vCard, permissions, audit (S4); links, attribute type, search
  (S5); xdomea and user-ui (S5b, split off at the user's choice on 2026-12-10).
- **P108-S6/S6b — Paper items:** medium, location, lending with reminders, the file's medium, the
  content paths (S6); xdomea and user-ui (S6b, split off at the user's choice on 2026-12-10).
- **P108-S7 — Office properties, DMS → file:** five formats, per-type configuration, download and
  checkout.
- **P108-S7b — Office properties, file → DMS:** reading on check-in, proposals with confirmation in
  user-ui and the add-in.
- **P108-S8 — Live verification and phase close:** skill recipes, operator docs, full regression.

## Consequences

- Phases 109 and 110 can use value lists (Geschäftsgang verbs, classification targets) and contacts
  (OZG intake, invoice senders).
- One new service (contact-service) needs Compose, chart, gateway route, registry and backup entries.
  Contacts are data, not configuration, so no configuration-package category carries them.
- A version-less document is a new state for every content consumer. S6 lists and tests each path.
- Writing properties needs the file in memory once per download of a configured type; large files
  (> 50 MB, configurable) are delivered unchanged.
- **Not covered:**
  - hierarchical or dependent value lists;
  - personal or per-org-unit address books;
  - a cross-installation contact search over the federation (concept 2.5's optional part);
  - writing properties into PDF.

## Built in P108-S2 — value lists I

- **object-type-service:**
  - tables `value_list`/`value_list_entry` (created by the migration runner);
  - `value_lists.py`: CRUD, CSV parsing (German or English headers, `;` or `,`, UTF-8 or Windows-1252),
    import by key, the check of `choice` definitions, and the resolution for validation;
  - `/value-lists` endpoints;
  - `previous_attributes` on `/validate`;
  - four audit events on the `object_type` stream.
- **Names and keys exclude `/`:** they are URL path segments (an addition to Decision 1).
- **Constraint engine:**
  - `choice` checks a key or, with `multiple`, a list of keys (no duplicates; an empty list is missing);
  - an active key passes, and so does a deactivated one the record already holds;
  - without resolved choices, only the shape is checked;
  - expressions see a multiple choice as `ANY`.
- **document- and folder-service:** their update paths send `previous_attributes`, so an entry
  deactivated later doesn't block editing an old record.
- **Clients:** admin-ui „Wertelisten" and the editor's type „Auswahl (Werteliste)"; CLI `dms value-list`.
- **Tests:**
  - object-type-service 154 (+4);
  - constraint engine 43 (+2);
  - folder-service 229 and document-service `-k update` 33, unchanged and green;
  - CLI 497 (+3);
  - admin-ui 525 (+3, axe included).
- **Live on Compose** (object-type, document and folder images rebuilt):
  - a list was imported from a Windows-1252 CSV (3 entries) and a multiple choice type created;
  - validation passed two active keys and refused a deactivated one for a new value, but accepted it with
    `previous_attributes`;
  - deleting the list while used was refused with the type's name;
  - created, entries_imported, updated and deleted reached the audit trail;
  - type and list were deleted again.
  - The admin-ui page wasn't checked in a browser (its image wasn't rebuilt); unit and axe tests cover it.

## Built in P108-S3 — value lists II

- **user-ui:**
  - `ChoiceField` in upload, metadata panel, bulk editing and search: a select for a single choice,
    checkboxes for a multiple one and in the search;
  - a held deactivated entry stays shown and selected;
  - `useValueList` reads each list once per page load;
  - search keys go as repeated parameters.
- **search-service:**
  - keys and labels of choice values in the search vector (weight C), read from object-type-service and
    cached for five minutes; without it, indexing goes on without labels;
  - a choice filter is „any of" over repeated `attr.` parameters, matching a key or a list holding it.
- **import-service:** a source value maps to the key by key or label (case-insensitive); `;`/`|` split a
  multiple choice; deactivated entries map, and the type's check decides.
- **config-service:** category `value_lists`:
  - applied before `object_types`; lists by name, entries by key; nothing deleted; an unchanged list is
    `skipped`;
  - exported with deactivated entries;
  - the skill's table and `preview-package.sh` know it.
- **Tests:**
  - search-service 87 (+4);
  - import-service 102 (+2);
  - config-service +1 against the live stack;
  - user-ui 416 (+4, axe included);
  - CLI skill checks 310.
- **Live on Compose** (search, import and config images rebuilt):
  - a document with a multiple choice `["G01","G02"]` was found by the label „Probeneustadt";
  - `attr.Gemarkung=G02&attr.Gemarkung=G03` found it, and `G03` alone did not;
  - an upload with an unknown key was refused with the list's name;
  - the probe folder was trashed, and the type and list deleted.
  - The user-ui forms weren't checked in a browser: its image wasn't rebuilt, to keep the disk writes low.
    Unit and axe tests cover them.

## Built in P108-S4 — contacts I

- **contact-service** (new, 1.0.0; schema `contact`, role `svc_contact`, port 8039, stream `contact`):
  - persons and organisations, addresses and communication as JSON lists, a derived `display_name` and
    `search_text`;
  - search by every word; merge (the sources stay as inactive pointers); anonymise (id kept, name
    „gelöschter Kontakt"); delete with a reason; a privacy review list.
  - **vCard** (standard library): 3.0/4.0 reading with folding, escapes and both `TYPE` spellings, a
    preview with duplicates (same e-mail, or same name and kind), import that skips duplicates by
    default, export as vCard 4.0.
- **Rights:**
  - `contacts.read` for everyone, also seeded into running installations;
  - roles `contacts-editors` (`contacts.write`) and `domain-admin-contacts` (`admin.contacts`);
  - a vCard import of more than 20 cards is a bulk import and needs the admin right (an addition to
    Decision 2).
- **Audit:** audit-service consumes `contact.>`. Events carry names and changed fields, never addresses
  or communication.
- **Infrastructure:**
  - Compose service with its role password;
  - `002-service-roles.sh` (schema list);
  - `run-tests.sh` role mapping;
  - Helm: service block, schema map, `servicePasswords.contact`.
  - `run-tests.sh` now grants CONNECT as well as CREATE on the test database: PUBLIC had lost CONNECT
    there, and a role added later couldn't connect.
- **API contract** rebuilt: contact-service's BETA endpoints, and the value-list endpoints of P108-S2
  that were missing.
- **Tests:**
  - contact-service 7 (new);
  - permission-service 255, its seed test checking the new roles;
  - chart and CLI unchanged.
- **Live on Compose** (contact, permission and audit images built; the role created once with
  `002-service-roles.sh` on the running Postgres):
  - a vCard preview found an existing organisation as a duplicate, and the import created only the
    person;
  - an ordinary user found the contact by city and postal code but couldn't create one (403);
  - vCard 4.0 export, anonymising and deletion worked;
  - every step reached the audit trail;
  - the probe contacts were deleted.

## Built in P108-S5 — contacts II

The session was split at the user's choice: links, the attribute type and the search here; xdomea
`Kontakt` and the user-ui in P108-S5b.

- **contact-service:**
  - table `contact_link` (contact, object kind and id, role, label);
  - links with the object's own right (`<kind>.write` to change, `.read` to see), checked in
    permission-service, where documents, folders and cases have their nodes;
  - deletion refused while linked; a merge moves links; the review leaves linked contacts out;
  - events `contact.linked|unlinked`;
  - internal endpoints for services (lookup, names per object, targets of a contact);
    `contact-service` joined `SERVICE_PRINCIPALS`.
- **Attribute type `contact`:**
  - the engine checks the shape and the resolved activity;
  - object-type-service looks the ids up in contact-service and answers `503` when it can't;
  - a record keeps an id it held even when the contact was deleted since. Only links block a deletion,
    so a value would otherwise block every later edit (found in the live check).
- **search-service:**
  - names of attribute contacts and linked contacts in the search vector;
  - a `contact.>` consumer re-indexes documents on link changes and on a contact's rename, merge or
    anonymisation.
- **Tests:**
  - contact-service 11 (+4);
  - object-type-service 155 (+1);
  - search-service 89 (+2);
  - constraint engine 44 (+1);
  - API contract rebuilt (59 operations).
- **Live on Compose** (contact, object-type and search rebuilt; object-type once more for the deleted-id
  case):
  - an upload naming an unknown contact was refused;
  - a document was found by its attribute contact and by its linked sender;
  - deleting the linked sender was refused;
  - after renaming it, the document was found by the new name;
  - unlinked and cleaned up.


## Built in P108-S5b — contacts III

- **dms-xdomea:**
  - `Kontakt` (with `Anschrift`) in the message model, rendered in 4.0.0 only: on an Akte after
    `Akteninhalt`, on a Vorgang after its documents, on a Dokument as `WeitererKontakt` after `Typ`;
    `Erreichbarkeit` with the codelist `urn:de:xoev:codeliste:erreichbarkeit`, version 3;
  - the reader returns them on every record;
  - `contacts.py` maps between an address-book link and a `Kontakt`. The role travels in `Rolle`
    („Absender", „Empfänger", „Beteiligter: <label>"); an unknown `Rolle` comes back as a participant
    with that text as its label.
- **contact-service:** `POST /internal/links/contacts` (the whole contacts of objects, for exports) and
  `POST /internal/links/import` (match or create, then link; a repeated import links nothing twice).
- **archival-service:** the 0503 of a run carries each record's contacts (4.0.0; not the 0501 offer).
- **integration-service:** an xdomea hand-over with metadata carries each document's contacts. When
  contact-service can't answer, the transfer fails rather than going out without them.
- **import-service:** contacts of an Akte, Vorgang or Dokument are matched or created and linked in a
  production run, not in a test run; problems are noted on the row.
- **user-ui:**
  - „Kontakte" with the tabs „Adressbuch" and „Mitarbeitende";
  - the address book: search, detail, create and edit, vCard import with preview, vCard export;
  - „Beteiligte" in the metadata panel;
  - `ContactField` for `contact` attributes in upload, metadata and bulk editing.
- **Tests:**
  - dms-xdomea 48 (+2);
  - contact-service 12 (+1);
  - archival-service `aussonderung` 21 (+1);
  - integration-service `handover` 8 (the xdomea case extended);
  - import-service 103 (+1);
  - user-ui vitest 427 (+11).
- **Live on Compose** (contact, archival, integration and import rebuilt; the user-ui image was not
  rebuilt, to keep disk writes low):
  - two contacts received for a folder were created and linked;
  - read back for export, they gave a schema-valid 4.0.0 message that reads back with the same roles;
  - a user principal was refused on the internal endpoint;
  - probe data removed.

## Built in P108-S6 — paper items I

The session was split at the user's choice: model, lending, the file's medium and the content paths
here; xdomea `Medium`/`Standort` and the user-ui in P108-S6b.

- **document-service:**
  - columns `medium`, `location_key` and the lending fields (migration `document-0002`);
  - `POST /documents/paper`, `PUT …/location`, `POST …/lend`, `POST …/return`, with the events
    `document.paper.moved|lent|returned`;
  - a location must be an active key of the value list „Standorte" (setting `paper_location_value_list`);
  - the first scan turns `paper` into `hybrid`;
  - every version read of a document without a version raises `NoContentError` → `409 no_content`;
  - the overdue loop publishes `document.paper.overdue` with the borrower and the members of
    `paper-registry`, again every 7 days;
  - `POST /documents/media-by-folders` for folder-service.
- **The file's medium** (deviation, decided here): `paper` when the file holds only paper items,
  `electronic` when it holds none with paper, otherwise `hybrid`. A hybrid item carries content, so a
  file of hybrid items is hybrid, not `Papier` as the decision above literally says.
- **folder-service:** `GET /folders/{id}/medium` over the live subtree.
- **permission-service:** seeded role `paper-registry` („Registratur", `paper.notify`).
- **dms-permission-client:** `role_members(role)`.
- **notification-service:** `document.paper.overdue` to the borrower and the registry, in-app and e-mail.
- **Content consumers:**
  - rendering and OCR skip a paper item's `document.created`;
  - preservation queues nothing for a registration without a version;
  - signing answers `409`;
  - the hand-over lists the item as „Papierstück ohne Datei";
  - the connector SDK reads no version for it and raises `NoContentError`;
  - WebDAV hides it (`files_only`), CMIS shows it without a content stream;
  - migration fails visibly.
- **Open:**
  - a paper item of an `on_registration` type that is scanned later isn't queued for preservation;
  - the peer API of migration has no paper item.
- **Tests:**
  - document-service 541 (+6);
  - folder-service 230 (+1);
  - notification-service 127 (+1);
  - rendering 145 (+1), OCR 77 (+1);
  - signature 112 (+1), CMIS 46 (+1), migration 22 (+1), WebDAV 19;
  - archival `preservation` 54 (+1), integration `handover` 9 (+1), permission `seed` 10;
  - connector SDK 23 (+2), permission client 20 (+1);
  - API contract rebuilt (64 operations).
- **Live on Compose** (document, permission, notification, folder, rendering and OCR rebuilt):
  - a paper item with a location answered `409 no_content` for its content;
  - the file's medium went from `paper` to `hybrid` with an electronic document beside it;
  - a scan made the item hybrid;
  - a lending backdated past its due date produced `document.paper.overdue` and an in-app notice to the
    borrower;
  - the audit trail held `document.paper.lent|overdue`; rendering and OCR logged no error for the item;
  - probe data removed.

## Built in P108-S6b — paper items II

- **dms-xdomea:**
  - `Sgo.medium` → `Medium` (codelist 1.0: 001/002/003) in `AllgemeineMetadaten`, 3.1.0 and 4.0.0;
  - `Sgo.standort` → the Akte's `Standort` (xdomea has it on the Akte only);
  - the reader returns both; a `Dokument` without `Version` is valid;
  - new `paper.py`: a container's medium from its documents, and the Akte's `Standort` as the
    distinct locations of its paper items („; "-separated) - OG Doc keeps a location per item, xdomea
    one per file.
- **document-service:** the Aussonderung hook returns `medium` and `location_key`.
- **archival-service:** 0501 and 0503 carry `Medium` on every record and `Standort` on the Akte, by
  label from „Standorte"; no file is fetched for a paper item.
- **integration-service:** with metadata, `Medium` on every Dokument and a paper item as a Dokument
  without a file.
- **import-service:**
  - `Medium` Papier without a file → a paper item;
  - hybrid → a paper item plus its versions;
  - a single `Standort` matched against „Standorte" (key or label);
  - several places stay only a field.
- **user-ui:**
  - upload dialog: a paper item without a file, with a location;
  - `PaperSection`: location, lending, return, overdue alert;
  - a preview note for a paper item;
  - medium badges on documents and the open file.
- **Tests:**
  - dms-xdomea 51 (+3);
  - archival `aussonderung` 22 (+1), integration `handover` 10 (+1), import-service 104 (+1);
  - document-service `paper` 6 and `aussonderung` 5;
  - user-ui vitest 434 (+7).
- **Live on Compose** (document, archival, integration and import rebuilt; user-ui not rebuilt, to keep
  disk writes low):
  - a paper item created as import-service on behalf of a user, with location and provenance;
  - the Aussonderung hook returned medium and location;
  - archival's builder made a valid 0503 from it: Akte hybrid, `Standort` by the live label, the paper
    item without a version, a file only for the electronic document;
  - probe data removed.
- **Not checked live:** an import run, because no test principal holds `admin.import_management` (the
  FakeUpstream test covers the run); the user-ui in a browser.

## Built in P108-S7 — Office properties, DMS → file

- **object-type-service:** `office_properties` per document type (migration `object_type-0002`), checked
  like `metadata_mappings`; config-service exports and imports it; admin-ui edits it.
- **document-service:**
  - `office_properties.py` writes custom properties into a copy: OOXML `docProps/custom.xml`, ODF
    `meta:user-defined`; it reads them back for S7b;
  - the content endpoints use it for people, with the header `X-DMS-Office-Properties`;
  - values: system fields, choice labels, contact names (contact-service lookup);
  - the stored version never changes.
- **Who gets the stored file** (decided here, beyond the decision text):
  - every service principal;
  - every caller with `office_properties=false`, which the connector SDK sends - WebDAV/CMIS report
    size and ETag from the version, and a migration compares checksums;
  - signed packages, archived documents, documents in a records quarantine.
  - So checking out through WebDAV gives the stored file; the add-ins and the download give the copy.
- **Vorgangsnummer:** the one of the document's originating case. **Status:** Entwurf or Registriert
  (documents have no status attribute of their own).
- **Tests:**
  - document-service 549 (+8);
  - object-type-service 156 (+1), config-service 83 (+1);
  - WebDAV 19, CMIS 46, migration 22, connector SDK 23;
  - admin-ui vitest 527 (+2);
  - API contract rebuilt (64 operations, new query parameter).
- **Live on Compose** (object-type, config, document, webdav, cmis and migration rebuilt):
  - a type with six properties, including a contact attribute;
  - the real python-docx template, uploaded typed: the download carried all six, the contact by its name
    from contact-service;
  - `office_properties=false` gave the stored file byte for byte;
  - LibreOffice (rendering container) converted the downloaded file and kept the properties as
    `meta:user-defined`;
  - probe data removed.
- **Not checked:** Microsoft Word itself (no Word in the environment); WebDAV and the add-ins live.

## Built in P108-S7b — Office properties, file → DMS

- **document-service:**
  - a person's check-in reads the type's `attr:` properties of the new version; changes become an open
    proposal (`office_property_proposal`), returned with the check-in;
  - `GET …/office-proposal`, `POST …/apply` (chosen attributes, through the `PATCH` path, event
    `document.metadata.updated` with `source: office_properties`), `POST …/reject`;
  - system fields, computed and contact attributes are never taken; a value that doesn't fit is left
    out;
  - a newer check-in supersedes an open proposal;
  - services' versions (OCR layer, signature) make none.
- **user-ui:** the open proposal above the metadata form, so a check-in through WebDAV or LibreOffice is
  covered too (user-ui has no check-in dialog of its own).
- **Office add-in:** the proposal right after „In OG Doc speichern".
- **Tests:**
  - document-service 552 (+3);
  - user-ui vitest 437 (+3), Office add-in 26 (+1);
  - API contract rebuilt (67 operations).
- **Live on Compose** (document-service rebuilt):
  - a typed docx was downloaded and its properties changed as Word would (an attribute, a German date,
    the title);
  - the check-in proposed the two attributes, not the title; nothing changed before confirmation;
  - applying went through the live object-type validation, and the audit trail shows
    `document.metadata.updated` with `source: office_properties`;
  - purging the document removed the proposal;
  - probe data removed.
- **Not checked:** the panels in a browser or in Word; the LibreOffice add-in shows no proposal itself
  (user-ui does).

## Built in P108-S8 — live verification and phase close

- **Admin skill:**
  - recipes 26 (value lists), 27 (contacts), 28 (paper items), 29 (Office properties);
  - table entries and evaluation scenarios T25-T28;
  - the skill test checks every command they name.
- **CLI:**
  - `dms contact` (search, show, links, review, merge, anonymize, delete, vCard import with preview
    and export);
  - `dms paper` (lent/overdue, lend, return, move);
  - `dms object-type office-properties`, which keeps every other field of the type.
- **document-service:** `GET /paper/lent` for the registry's overview (lent items the caller may read,
  longest overdue first).
- **Operator docs:** `docs/operations/master-data.md` - roles to assign, the location list, settings, who
  gets which file, privacy, backup and upgrade.
- **Found at the close - contact-service (P108-S4) was missing in three places outside Compose:**
  - the Helm chart's copy of `002-service-roles.sh` and CloudNativePG's schema list
    (`dms.postgresAllSchemas`), so a Helm install had no database role for it;
  - fleet-management's schema list for tenant bundles;
  - the tenant port list (8039), so a second tenant would have collided on it.
  - All fixed, each with a test: `test_postgres_role_parity.py` (chart), the existing schema test
    (tenants), a new port test (tenants). Existing installations run the idempotent role script once
    (operator docs).
- **Regression** (36 services, 4,130 tests):
  - first run three red: fleet-management (the gap above), config-service (an export timed out under
    load) and folder-service (an Aussonderung hold test found no due folder under load);
  - all three green alone, fleet-management after the fix.
- **Live:** an overdue paper item appeared in `GET /paper/lent?overdue_only=true`; the earlier sessions'
  live checks covered value lists, contacts (S4-S5b), paper items (S6-S6b) and Office properties
  (S7-S7b).
- **Not checked:** the new CLI commands against a live login (covered with recorded HTTP; no test user
  password was used); the user-ui and add-in panels in a browser or in Word.

