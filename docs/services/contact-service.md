# contact-service

**Responsibility:** the installation's shared address book (P108-S4,
[ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md) Decision 2;
concept 2.5 „Contacts"): persons and organisations with addresses after xdomea, communication entries,
vCard import and export, and since P108-S5 the links to documents, files and cases (xdomea `Kontakt` and
the user-ui follow in P108-S5b). A teamspace's own small address book stays in teamspace-service.

**Own Postgres schema:** `contact` (tables `contact`, `contact_link`), role `svc_contact`, port 8039
**Events:** stream `contact` (audit-service consumes `contact.>`)

## Rights

Checked at the root through permission-service:

| Right | Role | May |
|---|---|---|
| `contacts.read` | „Jeder" (everyone, also seeded into running installations) | search, read, export vCard |
| `contacts.write` | `contacts-editors` „Kontakte pflegen" | create, change, vCard preview and import (≤ 20 cards) |
| `admin.contacts` | `domain-admin-contacts` „Kontaktverwaltung" | merge, anonymise, delete, review, bulk vCard import |

## Data

- **Contact:** `kind` (`person` or `organisation`), salutation, title, given and family name,
  organisation name and — for a person — `organisation_id` (an organisation contact), department, function,
  note, `external_id` (unique; the vCard UID), `active`.
  - `display_name` is derived: a person's title, given and family name; an organisation's name.
  - A person needs a given or family name, and an organisation its name.
- **Addresses:** `kind` (`work`, `home`, `postal`, `other`), street, house number, postal code, city,
  district, post box, country, addition — after xdomea's `AnschriftType`.
- **Communication:** `kind` (`email`, `phone`, `mobile`, `fax`, `web`, `demail`, `bebpo`), value, label.
- **Search:** every word of `q` must occur in the lower-case `search_text` (names, organisation,
  department, e-mail and phone values, street, city, postal code).

## API

| Method | Path | Right | |
|---|---|---|---|
| `GET` | `/contacts?q=&kind=&organisation_id=&include_inactive=&limit=&offset=` | read | page `{items, total}`, sorted by name |
| `GET` | `/contacts/{id}` | read | |
| `POST` | `/contacts` | write | `201` |
| `PATCH` | `/contacts/{id}` | write | changed fields only; an anonymised contact is refused |
| `POST` | `/contacts/{id}/merge` `{source_ids}` | admin | see below |
| `POST` | `/contacts/{id}/anonymize` `{reason}` | admin | see below |
| `DELETE` | `/contacts/{id}?reason=` | admin | for good; `409` while linked |
| `GET` | `/contacts/review?older_than_days=` | admin | active contacts unchanged for `review_after_days` (730) |
| `POST` | `/contacts/vcard/preview` (body: the file) | write | cards with their duplicates; creates nothing |
| `POST` | `/contacts/vcard/import?duplicates=skip\|create` | write (admin over 20 cards) | `{created, skipped, errors, ids}` |
| `GET` | `/contacts/{id}/vcard` | read | vCard 4.0 |
| `POST` | `/contacts/vcard/export` `[ids]` | read | several cards in one file (≤ 1000) |

## Merge, anonymise, delete

- **Merge:**
  - the target takes over what the sources hold and it lacks (communication, addresses, empty name
    fields, note, external id);
  - the sources stay as inactive pointers (`merged_into_id`) and are no longer found;
  - persons of a merged organisation move to the target.
- **Anonymise** (a deletion request for a contact that must stay referenced):
  - names, addresses, communication, note and external id go, and the name becomes „gelöschter
    Kontakt";
  - the id stays, so S5's links keep their role.
- **Delete:** the row goes - refused (`409`) while documents, files or cases link the contact. A value of
  a `contact` attribute doesn't block it (the record keeps the id, see object-type-service).
- **Merge** moves the sources' links to the target; a link the target already holds in the same role is
  dropped.
- **Review:** `GET /contacts/review` lists contacts nobody changed for two years (configurable) and that
  aren't linked, for a privacy check.

## Links (P108-S5, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

- **A link:** a contact's role on a `document`, `folder` (file) or `case`: `sender`, `recipient` or
  `participant`, with an optional label („Antragsteller"). One contact holds a role once per object.
- **Rights:** the object's own right in permission-service decides — `<kind>.write` to link and unlink,
  `<kind>.read` to see the links. `contacts.read` is needed too; `contacts.write` isn't, because linking
  doesn't change the contact. A merged-away or anonymised contact isn't linked anew.
- **API:**
  - `GET /links?target_kind=&target_id=`, `POST /links`, `DELETE /links/{id}`;
  - `GET /contacts/{id}/links` (where the contact is used — only objects the caller may read).
- **Events:** `contact.linked` / `contact.unlinked` with `{link_id, target_kind, target_id, role,
  display_name}`.
- **For other services** (callers in `SERVICE_PRINCIPALS`, `403` otherwise):
  - `POST /internal/contacts/lookup {ids}` → `{id: {display_name, active}}` (object-type-service
    checks `contact` attributes);
  - `POST /internal/links/names {target_kind, target_ids}` → names per object (search-service's index);
  - `GET /internal/contacts/{id}/targets` (search-service re-indexes them after a change);
  - `POST /internal/links/contacts {target_kind, target_ids}` → per object its links with the whole
    contact (`{role, role_label, contact}`), for the xdomea exports of archival- and integration-service
    (P108-S5b);
  - `POST /internal/links/import {target_kind, target_id, actor, entries}` → `{created, matched, linked,
    errors}`: contacts received with an imported record (import-service, P108-S5b). Each is matched
    against the book like a vCard duplicate (same e-mail address, or same name and kind) or created as
    `actor`, then linked in its role; a link that exists already counts as linked. The calling service
    has checked the record's rights.

## vCard

- **Reading:** 3.0 and 4.0, one or many cards per file (UTF-8 or Windows-1252, ≤ 5 MB, ≤ 5000 cards).
  - Folded lines, escapes and both `TYPE` spellings are handled.
  - FN, N, ORG (with department), TITLE/ROLE, EMAIL, TEL (cell → mobile, fax), ADR, URL, NOTE, UID, KIND
    are read; other properties are ignored.
  - A card without a name is reported by its number.
- **Duplicates:** a contact with one of the same e-mail addresses, or the same name and kind. The import
  skips them unless `duplicates=create`.
- **Writing:** vCard 4.0 with UID `urn:uuid:<id>`, lines folded at 75 octets.

## Events

| event_type | payload |
|---|---|
| `contact.created` | `{kind, display_name}` |
| `contact.updated` | `{display_name, changed_fields}` |
| `contact.merged` | `{display_name, merged_ids}` |
| `contact.anonymized` / `contact.deleted` | `{reason}` |
| `contact.imported` | `{created, skipped, errors}` |
| `contact.linked` / `contact.unlinked` | `{link_id, target_kind, target_id, role, display_name}` (P108-S5) |

Addresses and communication never travel in an event.

## Operations

- **Compose:** port 8039.
- **A running installation** needs the new role `svc_contact`: run
  `docker exec dms-postgres-1 bash /docker-entrypoint-initdb.d/002-service-roles.sh` once (idempotent).
  The chart's secret and Postgres templates create it from `postgresql.servicePasswords.contact`.
- **Settings:** `DMS_REVIEW_AFTER_DAYS` (730), `DMS_VCARD_MAX_BYTES`, `DMS_VCARD_MAX_CARDS`.

## Tests

- `test_vcard.py` (2): reading persons, organisations and broken cards; writing and reading back.
- `test_api.py` (5): rights; search by name, e-mail, city and organisation; update, merge, anonymise and
  delete; vCard preview, import with duplicates, export, the bulk-import right; the review list.
- `test_links.py` (4, P108-S5): the object's right decides; a linked contact is anonymised, not deleted;
  a merge moves links, and the review leaves linked contacts out; the internal endpoints.
- `test_links.py` (+1, P108-S5b): export of linked contacts and import with match, create, error and a
  repeated import that links nothing twice.

## Command line (P108-S8)

`dms contact …` (search, show, links, review, merge, anonymize, delete, vCard import with `--dry-run` and
export); see `docs/tools/cli.md` and the admin skill's recipe 27.
