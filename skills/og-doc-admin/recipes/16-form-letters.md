# Form-letter template

**Example:** "Richte die Eingangsbestätigung als Briefvorlage ein" / "Warum geht die Vorlage ‚Mahnung' nicht?"
**Role:** domain-admin-form-letters (registering); using a template needs only read access to its document

A template is an ordinary DOCX/ODT document, usually in the root folder „Vorlagen". Registering it says
where it may be used (document, folder, case), how its letters are titled and in which format they are
filed. Placeholders are `{{ Feld }}` in the text, see `references/form-letters.md`.

1. `dms form-letters templates --all`: is it registered already? Then this is a change, not a new one.
2. Find the document: its id from the user, or the „Vorlagen" folder (the admin UI lists the DOCX/ODT
   documents there). A PDF or another format can't be a template.
3. **Plan:** name, document, uses (`--scopes document,folder,case`), title of the letters (e.g.
   `Eingangsbestätigung {{ Aktenzeichen }} {{ Name }}`), PDF or DOCX.
4. After a yes: `dms form-letters register "<Name>" --document <id> --scopes document,folder --title "…"`.
5. **Verify:** `dms form-letters fields <template-id>` lists the fields the template reads. An error names
   the broken placeholder („nicht geschlossen: „{{ Name“"); the template has to be fixed in Word and
   uploaded as a new version, then checked again.
6. Offer a test letter that files nothing: `dms form-letters preview <template-id> --context document:<id>
   -o vorschau.pdf` (says which fields had no value).

**Note:** only create letters (`dms form-letters create …`) when the admin asks: they are filed as real
documents. A series of up to 1,000 letters runs in the background; `dms form-letters job <id>` shows its
progress.
