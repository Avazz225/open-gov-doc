# Master data: value lists, contacts, paper items, Office properties

For operators and administrators of OG Doc 1.x after Phase 108. Background and decisions:
[ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md). Day-to-day
tasks for the admin assistant: skill recipes 26–29 (`skills/og-doc-admin/recipes/`).

## What runs where

| Part | Service | Data | Rights |
|---|---|---|---|
| Value lists („Wertelisten") | object-type-service | schema `object_type` | change: `admin.object_config`; read: everyone |
| Address book („Kontakte") | **contact-service** (new; Compose port 8039) | schema `contact`, role `svc_contact`, NATS stream `contact` | read: everyone (`contacts.read`); change: role „Kontakte pflegen" (`contacts-editors`); merge, anonymise, delete, review: „Kontaktverwaltung" (`domain-admin-contacts`) |
| Links of contacts to documents, files, cases | contact-service | `contact.contact_link` | the object's own right (`document.write` / `.read` …) |
| Paper items, location, lending | document-service | columns on `document.document` | the document's right; reminders to the role „Registratur" (`paper-registry`) |
| A file's medium | folder-service (asks document-service) | – | `folder.read` |
| Office properties per type | object-type-service | `object_type.office_properties` | `admin.object_config` |
| Office properties in files, proposals on check-in | document-service | `document.office_property_proposal` | the document's right |

The audit trail records every change (`contact.>`, `document.paper.*`, `document.office_proposal.*`,
`document.metadata.updated` with `source: office_properties`).

## Before first use

1. **Roles.** Nobody holds the new roles by default. Assign „Kontakte pflegen", „Kontaktverwaltung" and
   „Registratur" where needed (admin UI or `dms role assignment create`). Without a member of
   „Registratur", an overdue lending reminds only the borrower.
2. **Locations of paper items.** Create the value list „Standorte" with the rooms and shelves
   (`dms value-list create Standorte --csv standorte.csv`). Without it, paper items can be registered
   but get no location. Another name: set `DMS_PAPER_LOCATION_VALUE_LIST` for document-, archival- and
   import-service alike.
3. **Office properties.** Per document type in the admin UI („Objekttypen" → „Office-Eigenschaften") or
   `dms object-type office-properties <id> …`. Nothing is written into files until a type names fields.

## Settings

| Service | Setting (`DMS_…`) | Default | Meaning |
|---|---|---|---|
| document-service | `PAPER_LOCATION_VALUE_LIST` | `Standorte` | value list of locations |
| document-service | `PAPER_OVERDUE_ROLE` | `paper-registry` | role told about overdue lendings |
| document-service | `PAPER_OVERDUE_REPEAT_DAYS` | `7` | repeat of the reminder |
| document-service | `PAPER_OVERDUE_POLL_INTERVAL_SECONDS` | `3600` | how often overdue lendings are checked |
| document-service | `CONTACT_SERVICE_BASE_URL` | – (Compose/Helm set it) | contact names written as Office properties |
| archival-, import-service | `PAPER_LOCATION_VALUE_LIST` | `Standorte` | location labels in xdomea `Standort` |
| archival-, integration-, import-, object-type-, search-service | `CONTACT_SERVICE_BASE_URL` | – (Compose/Helm set it) | contacts in xdomea, checks, search |

contact-service's own settings (review period, vCard limits) are in
[contact-service](../services/contact-service.md).

## Office properties: who gets what

- A person's download (user-ui) and a check-out through the Office or LibreOffice add-in get a **copy**
  with the type's properties. The stored version never changes.
- Unchanged: every service, WebDAV/CMIS/migration (they report the version's size and checksum),
  signed packages, archived documents and documents in a records quarantine.
- Diagnosis: the response header `X-DMS-Office-Properties` says `written` or `unchanged: <reason>`.
- File → DMS: a person's check-in with differing values of `attr:` properties creates a proposal. It is
  shown above the metadata (user-ui) and after saving in the Office add-in, and applied only after
  confirmation. System fields are never taken from a file.

## Privacy (contacts)

- A contact linked to records can't be deleted: anonymise it (`dms contact anonymize`) - the person's
  data go, the links stay as „gelöschter Kontakt".
- `dms contact review` lists contacts unchanged for long and linked nowhere, for the periodic review.

## Backup and upgrade

- **Backup:** the schema `contact` is part of the database backup like every other schema; there are no
  files outside the database.
- **Migrations** run on start: `document-0002` (paper columns), `object_type-0002` (Office properties);
  the tables `office_property_proposal` and contact-service's own are created; the role
  `paper-registry` is seeded.
- **Helm installations from before 1.x with Phase 108:**
  - the bundled PostgreSQL runs `002-service-roles.sh` only at its first start;
  - the chart's copy lacked `contact` until P108-S8. On such an installation, run the idempotent script
    once with the new chart's ConfigMap, before contact-service starts:
    `kubectl exec <postgres-pod> -- bash /docker-entrypoint-initdb.d/002-service-roles.sh`;
  - with CloudNativePG, the managed role `svc_contact` is added by the next `helm upgrade`.
- Compose: `docker exec dms-postgres-1 bash /docker-entrypoint-initdb.d/002-service-roles.sh` does the
  same for an existing development database.
