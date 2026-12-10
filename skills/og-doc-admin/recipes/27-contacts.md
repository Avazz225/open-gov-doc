# Contacts (the shared address book)

**Example:** "Leg die Firma Bauherr GmbH als Kontakt an" / "Da gibt es Erika Mustermann doppelt" /
"Löschantrag von Herrn X – was machen wir mit seinen Daten?" / "Importier unsere Outlook-Kontakte"
**Role:** reading everyone; creating and the vCard import „Kontakte pflegen" (`contacts.write`); merging,
anonymising, deleting and the review „Kontaktverwaltung" (`admin.contacts`).

One address book for the installation: persons and organisations with addresses and reachability.
Documents, files and cases link contacts as sender, recipient or participant; attributes of type
`contact` name one. See ADR 0292 Decision 2.

1. **Find:** `dms contact search <words> [--kind person|organisation]`; `dms contact show <id>`;
   where it is used: `dms contact links <id>`.
2. **Import (vCard, e.g. from Outlook):** first `dms contact vcard-import <file> --dry-run` - say how
   many cards, which are already in the book (duplicates) and which can't be read. After a yes:
   `dms contact vcard-import <file>` (duplicates are skipped; `--with-duplicates` only when the admin
   wants copies). More than 20 cards at once needs „Kontaktverwaltung".
3. **Duplicates:** show both (`dms contact show`); plan which one stays. After a yes:
   `dms contact merge <stays> <goes> [<goes> …]` - the links move to the one that stays.
4. **Deletion request (GDPR Art. 17):** `dms contact links <id>` first.
   - Linked: it can't be deleted (records must stay complete). After a yes:
     `dms contact anonymize <id> --reason "Löschantrag …"` - the person's data go, the links stay as
     „gelöschter Kontakt".
   - Not linked: after a yes `dms contact delete <id> --reason "…"`.
   Both are irreversible: say so before asking.
5. **Privacy review:** `dms contact review [--older-than-days 730]` lists contacts unchanged for long
   and linked nowhere; go through them with the admin, delete or anonymise only what they confirm.
6. **Export:** `dms contact vcard-export <id> [<id> …] -o kontakte.vcf`.

Creating and editing single contacts is easiest in user-ui („Kontakte" → Adressbuch).
