# 0293 — Geschäftsgang verbs, signing authority, Aktenplan

**Status:** accepted and built (P109-S1, user decisions 2026-12-10; P109-S2 to S7, phase 109 closed)
**Context:** Phase 109. A German E-Akte follows the Geschäftsgang of the E-Akte Bund conventions, and its
files are filed by an Aktenplan. OG Doc has the beginnings of both, but not the parts an authority works
with every day:

- **Circulation routes** (ADR 0249, workflow-service):
  - a route of steps of the kinds `mitzeichnen`, `zeichnen`, `kenntnis`, `bearbeiten`, editable while it
    runs;
  - strictly sequential: one step is current at a time;
  - a step records only that it is done and by whom - no outcome, no Votum, no document version;
  - `zeichnen` is a label: nobody checks who may sign, and i.A./i.V. exist nowhere;
  - the documents of a circulation folder are fixed only when the folder closes, so nobody can tell
    which version a co-signer saw.
- **No Zeichnungsleiste:** neither in user-ui nor on an exported or archived document.
- **Delegations** (ADR 0048/0131) let a deputy complete tasks; they are not a signing authority, and a
  deputy's „Meine Aufgaben" doesn't yet show the delegator's lane tasks (open point of ADR 0249).
- **Aktenplan:**
  - only a single folder class „Aktenplan" in the eGov package (ADR 0059);
  - retention, evaluation and the Kennzeichen format belong to the object type (the class), and ADR
    0255 rules out rules per instance - a real Aktenplan has hundreds of units, each with its own
    Aktenplankennzeichen, Aussonderungsart and retention;
  - folders have no Kennzeichen generator; a file's Aktenzeichen is a free attribute;
  - the evaluation proposal knows A and V only, not B;
  - no import of a plan; xdomea's `Aktenplan.Aktenplan.0301` and `Aktenplan.EmpfangBestaetigen.0302` are
    not supported, and their schemas aren't vendored.

An external reference confirmed the Aktenplan's shape: grouping levels and leaf units, a plan prepared
as a draft and released as a whole, an import that maps a table's columns to the unit fields.

## Decision 1 — The Geschäftsgang verbs extend the circulation routes (user decision)

The circulation route stays the place of the Geschäftsgang: data, changeable while it runs (ADR 0249).
Free BPMN processes stay as they are.

- **Parallel steps:** a step gets a position; steps with the same position run in parallel, and the
  route goes on when every one of them is closed. Sequential is one step per position, as today.
- **Kinds:**
  - `mitzeichnen` - Mitzeichnung by another unit;
  - `votum` - a recorded opinion, nothing more;
  - `kenntnis` - Kenntnisnahme;
  - `bearbeiten` - working on it;
  - `billigen` - Billigung by a superior, without signing;
  - `schlusszeichnen` - the Schlusszeichnung, the final sign-off;
  - `zeichnen` stays readable for existing routes and means `schlusszeichnen` from now on.
- **Outcomes:** closing a step records an outcome:
  - `mitzeichnen`: mitgezeichnet, mitgezeichnet mit Anmerkung, verweigert;
  - `billigen`: gebilligt, nicht gebilligt;
  - `schlusszeichnen`: gezeichnet, zurückgegeben;
  - `votum`, `kenntnis`, `bearbeiten`: done;
  - a Votum text: required for verweigert, nicht gebilligt, zurückgegeben and mit Anmerkung, optional
    otherwise.
- **The version seen:** each outcome records the version of every document of the circulation folder at
  that moment.
- **Refusal (user decision):** verweigert, nicht gebilligt or zurückgegeben stops the route and hands it
  back to the initiator:
  - co-signers of the same position still running may finish;
  - the initiator revises and restarts the step, or ends the route.
- Every outcome is an event (`workflow.route.step_closed`) in the audit trail, with the versions.

## Decision 2 — Signing authority: a rule table and Vertretung (user decision)

- **Rule table** (permission-service, new permission `admin.signing_authority`, role
  „Zeichnungsbefugnisse verwalten"): who may give the Schlusszeichnung and the Billigung, per document
  object type (or every type):
  - by role or by org unit;
  - optionally reserved to a role - the **Zeichnungsvorbehalt** (e.g. „Amtsleitung" for a type).
- **The check** runs when `schlusszeichnen` or `billigen` is closed, for every document of the
  circulation folder:
  - **i.A.** - the person is authorised by a rule;
  - **i.V.** - the person isn't, but acts for an authorised person through an active delegation that
    covers the circulation folder or its process (ADR 0131). The outcome records whom they stand in for;
  - neither: the step can't be closed as gezeichnet/gebilligt, and the reason is named.
- **Zeichnungsvorbehalt on a running route:** a supervisor of the initiator (ADR 0120) may reserve the
  Schlusszeichnung for themselves; the final step then goes to them.
- **Deputies see the delegator's tasks:** „Meine Aufgaben" includes the lane and route tasks of whoever
  they stand in for (the open point of ADR 0249).
- An electronic signature stays a separate step: an object type's `required_signature_level` and the
  signature task work as before. The Schlusszeichnung doesn't need one.

## Decision 3 — The Zeichnungsleiste in user-ui and the PDF rendition (user decision)

- **Content:** per step: kind, person (with i.A./i.V. and for whom), outcome, Votum, date, the version
  seen.
- **user-ui:** on the circulation folder and on each of its documents.
- **PDF:** a page in the PDF export and the archive rendition of the documents (rendering-service, like
  the export history pages of ADR 0107). The stored version is never changed.
- **eGov package:** route presets for the usual procedures (parallel Mitzeichnung then Schlusszeichnung;
  Billigung; Kenntnisnahme) as data the initiator starts from.

## Decision 4 — The Aktenplan: an entity of its own, drafted and released (user decision)

- **Model** (object-type-service, the home of master data; new permission `admin.aktenplan`, role
  „Aktenplan verwalten"):
  - an Aktenplan has versions: one `released`, at most one `draft`, older ones `superseded`;
  - a version has **units** in a tree:
    - grouping levels and leaf units („Betreffseinheiten");
    - files are created only at a leaf unit;
  - a unit carries:
    - its Aktenplankennzeichen and title;
    - an optional description;
    - the Aussonderungsart A, B or V;
    - the retention in years;
    - an optional default folder type;
    - `stillgelegt`: no new files.
  - A unit keeps a stable id across versions, so files stay attached when a new version is released.
- **Release:** an admin changes the draft, sees what changes against the released version (new,
  changed, stillgelegt units), and releases it as a whole. A unit that files reference is never deleted,
  only stillgelegt.
- One Aktenplan per installation; a tenant installation has its own.

## Decision 5 — Files at a unit: Aktenzeichen, retention, Aussonderungsart (user decisions)

- A folder (an Akte) can reference a leaf unit (`aktenplan_unit_id`); a folder type can require one.
- **Aktenzeichen:**
  - folder types get a Kennzeichen format like document types have;
  - a new placeholder `{Aktenplankennzeichen}` - e.g. „012.34-{YYYY}/{Laufende_Nummer}" gives
    „012.34-2026/0007", numbered per unit and year;
  - existing files keep theirs.
- **Inherited by a new file:**
  - the unit's retention replaces the type's default;
  - its Aussonderungsart becomes the file's.
  - A later change of the unit doesn't rewrite existing files; the Aussonderung reads the unit
    currently released.
- **Aussonderung (ADR 0285):**
  - the offer carries the file's `Aktenplaneinheit` and its Aussonderungsart;
  - A and V go out as the evaluation proposal;
  - B means „to be evaluated" by the archive (no proposal).
  - The archive's evaluation of a whole plan (xdomea 0511-0515) stays deferred.

## Decision 6 — Import: CSV/XLSX with a column mapping, and xdomea 0301/0302 (user decision)

- **Table import** into the draft:
  - a CSV or XLSX of a municipal Aktenplan or an Einheitsaktenplan;
  - the admin assigns columns to the unit fields (Kennzeichen, title, level or parent, Aussonderungsart,
    retention, description);
  - a preview lists new, changed and unreadable rows before anything is written;
  - the hierarchy comes from a parent column or from the Kennzeichen's structure („01" → „01.2" →
    „01.23").
- **xdomea:**
  - `Aktenplan.Aktenplan.0301` received fills the draft;
  - OG Doc confirms receipt with `Aktenplan.EmpfangBestaetigen.0302`;
  - the released plan can be sent as a 0301;
  - the Aktenplan message schemas (3.1.0, 4.0.0) are fetched and vendored with the others in
    dms-xdomea.
- Hand-editing of single units in the admin UI (a tree editor) is part of the model, for corrections;
  bulk changes go through the import.

## Sessions

The plan (IMPLEMENTATION_PLAN Phase 109) is detailed as follows:

- **P109-S2 — Routes I:**
  - positions with parallel steps;
  - the new kinds;
  - outcomes with Votum and the versions seen;
  - refusal hands back to the initiator;
  - events and API.
- **P109-S3 — Signing authority:**
  - the rule table;
  - the check with i.A./i.V.;
  - the Zeichnungsvorbehalt;
  - deputies' tasks;
  - admin UI and CLI.
- **P109-S4 — Routes II:**
  - user-ui route editor with positions and outcomes;
  - the Zeichnungsleiste in user-ui and as a PDF page;
  - eGov route presets;
  - notifications.
- **P109-S5 — Aktenplan I:**
  - the entity with versions, units, draft and release;
  - API, rights, configuration export;
  - the admin UI tree;
  - the CSV/XLSX import with mapping and preview.
- **P109-S6 — Aktenplan II:**
  - files at units;
  - folder Kennzeichen with `{Aktenplankennzeichen}`;
  - inheritance;
  - the Aussonderung using units;
  - xdomea 0301/0302.
- **P109-S7 — Live verification and phase close.**

## Consequences

- The route model grows; running routes from before keep working (one step per position, `zeichnen`
  read as `schlusszeichnen`, no outcomes recorded for steps already closed).
- The signing check adds a permission-service call per final step; the rule table is configuration and
  travels in configuration packages.
- Folders gain a unit reference and a Kennzeichen generator; ADR 0255's class rules stay, and the
  Aktenplan adds per-unit data beside them rather than per-instance rules.
- Retention moves from „per type" to „per unit, else per type" for files at a unit.
- **Not covered:**
  - xdomea 0511-0515 (the archive evaluating a whole plan);
  - several Aktenplans per installation;
  - BPMN templates for the verbs (the routes carry them);
  - a qualified electronic signature for the Schlusszeichnung (Phase 111's QTSP connector).

## Built in P109-S2 — routes I

- **workflow-service:**
  - positions with parallel steps (`"parallel": true` at the start; `parallel` and `with_current` when
    adding; groups when reordering; `step_id` when recalling with several open);
  - the engine task stands for a position and is completed when its last open step is closed;
  - the new kinds; `zeichnen` stored as `schlusszeichnen`;
  - outcomes and Votum per step (`POST …/route/steps/{id}/close`), the versions seen (case-service
    document ids, document-service current versions, 0 for a paper item);
  - a refusal adds a `ruecklauf` step for the initiator, who lays the refused steps before again or ends
    the route;
  - event `workflow.route.step_closed`; migration `workflow-0002`;
  - „Meine Aufgaben" in SQL matches every open step of a circulation.
- A plain task completion keeps working for a single open step (`dms_outcome`, `dms_votum`), so the
  existing user-ui and reviewer-ui keep working; they show the new kinds' labels. The editor with
  positions and outcomes is S4.
- **Tests:** workflow-service 295 (+6, `test_route_verbs.py`); the existing circulation tests unchanged
  and green; user-ui 437 and reviewer-ui 73 (labels).
- **Live on Compose** (workflow- and notification-service rebuilt):
  - an Umlaufmappe from case-service with a document and two parallel co-signers;
  - one refused with a Votum, the other co-signed, both with the document's version 1;
  - the Rücklauf went to the initiator, the refused step was laid before again and co-signed, the final
    signature closed the process and the Umlaufmappe;
  - the audit trail held the five step outcomes.
- **Left in the dev stack:** the closed probe Umlaufmappe „Probe P109-S2 Umlauf" (its document purged).
  The probe-case deletion refuses a folder with documents, and a closed folder's documents can't be
  removed - both on purpose. Probes of later sessions attach no document or delete the folder before it
  closes.

## Built in P109-S3 — signing authority

- **permission-service:**
  - table `signing_authority_rule`, CRUD (`admin.signing_authority`, role „Zeichnungsbefugnisse
    verwalten") and `GET /signing-authority/check`;
  - a type no rule names is unrestricted (decided here, so installations without rules work as before);
    reserved rules of a type replace its others.
- **workflow-service:**
  - the check on `gezeichnet`/`gebilligt` with i.A./i.V. (by rule, on behalf, or through a delegation the
    actor holds), recorded on the step (`workflow-0003`);
  - closing a step on behalf of its person;
  - `POST …/route/reserve` for a supervisor of the initiator;
  - deputies see the delegator's tasks with `deputy_for`.
- **admin-ui** „Zeichnungsbefugnisse"; **CLI** `dms signing-authority`; **skill** recipe 30.
- **Deferred to S4:** the rules as a configuration-package category (with the eGov route presets).
- **Tests:**
  - permission-service 256 (+1);
  - workflow-service 301 (+6);
  - admin-ui 530 (+3);
  - CLI test (+1), skill test 364.
- **Live on Compose** (permission- and workflow-service rebuilt):
  - no rules: the check answers „free", and creating a rule without the right is `403`;
  - a self-service delegation alice → deputy: the deputy saw alice's Schlusszeichnung in „Meine
    Aufgaben" (`deputy_for`), couldn't close it on their own account, and closed it on alice's behalf
    as `gezeichnet`, `i.V. alice`;
  - the delegation was revoked afterwards.
- **Not checked live:** a restricting rule. Nobody holds the new role, and the probe doesn't grant itself
  an admin role; covered by the permission-service test against the real database.

## Built in P109-S4 — routes II

- **Split (user decision):** S4 is the user-ui route editor, the Zeichnungsleiste in user-ui and the
  notifications. S4b gets the Zeichnungsleiste as a PDF page, the eGov route presets, and the signing
  rules and presets as configuration-package categories.
- **workflow-service:**
  - `GET …/route` names the open steps the caller may close (`closable`): their own, their groups', or
    one of a person they stand in for (`on_behalf_of`, an active delegation). It is best effort, and
    closing still checks on its own;
  - `workflow.route.step_closed` also carries `next_steps`, `notify_principals` (the people of the steps
    open now, groups resolved, without the actor), `completed` and `initiator`;
  - a step closed by a plain task completion publishes the event too.
- **notification-service:** consumes `workflow.route.step_closed` (own durable name, template use case
  `workflow.route.step_closed`):
  - „Umlaufmappe liegt bei Ihnen" goes to the next position;
  - „Umlaufmappe zurück bei Ihnen" goes to the initiator, with the Votum;
  - „Umlauf abgeschlossen" goes to the initiator;
  - a step closed beside open siblings tells nobody.
- **user-ui:**
  - **Route editor:** the new kinds; parallel positions as one numbered entry, and moving acts on whole
    positions. A step can be added next or at the end, also in parallel, or beside the current step. With
    several open steps each one is recalled on its own.
  - **Closing:** „Abschließen …" (also „für X" as deputy, „Rücklauf entscheiden …") with the outcomes of
    the kind and a Votum where one is required.
  - **Zeichnungsleiste** (`SigningStrip.tsx`) on the folder and per document. For each signature it shows
    the kind, the person with „i.A."/„i.V. für", outcome, Votum, date and the version seen, and flags a
    document changed since.
- **Tests:**
  - workflow-service 302 (+1);
  - notification-service 130 (+3);
  - user-ui 441 vitest, of which `circulation-route.test.tsx` has 11 (+4, two with axe).
- **Live on Compose** (workflow- and notification-service rebuilt with `ionice`). A circulation without a
  case ran two parallel co-signers, then a Schlusszeichnung:
  - `closable` named only the caller's own step;
  - a refusal with a Votum went back to the initiator, who laid it before again, and it then completed;
  - four in-app notices arrived: Rücklauf, the repeated co-signature, the Schlusszeichnung, the
    completion.
- **Not checked live:** the user-ui in the browser (the image was not rebuilt, to keep disk writes low).
  Covered by vitest with axe.

## Built in P109-S4b — routes III

- **Zeichnungsleiste as a PDF page:**
  - **Source:** workflow-service `GET /route-signatures?document_id=` (services only) lists every closed
    step whose `versions_seen` names the document, with the version seen.
  - **Export:** document-service passes the steps to rendering-service, and the export sheet gets a
    section „Zeichnungsleiste" (step, person with „i.A."/„i.V. für", outcome, Votum, time, version).
    Best effort: without workflow-service the export works as before.
  - **Archive copy:** archival-service has rendering-service append the Zeichnungsleiste as the last page
    (`POST /render/signing-strip`, PDF/A-1b, tagged, no page footer) before checksum and encryption.
    While workflow-service is unreachable the transfer waits, so no copy is archived without its
    signatures. The stored version and its `pdf_archive` rendition stay unchanged (Decision 3).
- **Route presets:** workflow-service table `route_preset`, `GET /route-presets` (`workflow.write`) and
  `PUT|DELETE /route-presets/{name}` (`admin.object_config`). A step's person or group may stay open.
  user-ui „Neue Umlaufmappe" offers them and asks for the open people before the start.
- **Configuration-package categories:**
  - `route_presets` (by name);
  - `signing_authority_rules`, with the document type by name. An unknown type is an error, never a
    rule for every type. A rule is identified by type, principal type and name, and a changed rule is
    replaced. config-service bootstraps `domain-admin-signing-authority` for this.
- **eGov package 1.6.0:** three presets („Mitzeichnung und Schlusszeichnung", „Votum und Billigung",
  „Kenntnisnahme"), people left open.
  - **Decided here:** the package ships **no signing rules**. A rule restricts its types as soon as it
    exists, so who may sign stays the installation's decision.
- **Tests:**
  - workflow-service 305 (+3);
  - rendering-service 148 (+3);
  - archival-service 239 (+3);
  - config-service 86 (+3, incl. package tests). The full export's test timeout went to 60 s: the dev
    stack's 3,143 leftover test object types make a full export take about 30 s;
  - document-service export test (+1);
  - user-ui 442 (+1, axe);
  - skill and CLI tests 350; chart tests 35.
- **Live on Compose** (five images rebuilt one after another with `ionice`):
  - the eGov presets were imported by fleet import and listed for alice;
  - a probe Umlaufmappe with a PDF was co-signed with an Anmerkung. `route-signatures` answered the
    services (`403` for alice), and document- and archival-service reached it from their containers;
  - rendering-service built the export sheet with the real signature, and the archive page as a
    tagged, German page;
  - the probe was removed again (instance ended, folder deleted, document purged).
- **Not checked live:** the export through document-service itself, since no test principal holds
  `document.export.read` and the probe grants none (covered by the service test); a real archival
  transfer (covered by the pipeline tests); user-ui in the browser.

## Built in P109-S5 — Aktenplan I

- **Model** (object-type-service):
  - tables `aktenplan_version` (number, `draft|released|superseded`, note, who and when) and
    `aktenplan_unit`;
  - a unit has a stable `unit_id`, a parent, Kennzeichen, title, description, Aussonderungsart,
    retention, default folder type and `stillgelegt`;
  - a leaf unit is one without children, and is marked as such.
- **Rules:**
  - Kennzeichen unique, parents present, no cycle;
  - a draft is a copy of the released version, so unit ids stay;
  - a released unit is stilllegt, not deleted (`409`);
  - a release needs every released unit in the draft and supersedes the old version as a whole.
- **Rights:** role „Aktenplan verwalten" (`admin.aktenplan`, permission-service seed). Reading is open,
  like object types.
- **Table import:**
  - CSV (`;`/`,`/tab, UTF-8 or Windows-1252) or XLSX (first sheet, read with the standard library: no new
    dependency);
  - columns guessed from the header and corrected by the admin;
  - a preview per row (new, changed with the fields, unchanged, invalid with the reason) before anything
    is written;
  - hierarchy from a parent column, a level column or the Kennzeichen's structure;
  - „archivieren/bewerten/vernichten" and „10 Jahre" are understood.
- **Configuration export (decided here):**
  - the category `aktenplan` exports the **released** plan, by Kennzeichen, with the folder type by name;
  - an import writes into the **draft** and **never releases**: a package can't change the live plan
    without the admin's comparison and release.
- **admin-ui** „Aktenplan": versions, tree (released or draft), unit editor, comparison and release,
  table import with column assignment and preview.
- **CLI** `dms aktenplan show|draft|discard|import|diff|release`; skill recipe 31, scenario T30.
- **Tests:**
  - object-type-service 161 (+5);
  - config-service 88 (+2);
  - permission-service seed test;
  - admin-ui 533 (+3, two with axe);
  - CLI 543 (+1), skill test 357.
- **Live on Compose** (permission-, object-type- and config-service rebuilt with `ionice`):
  - a Windows-1252 CSV with 8 rows: the guess assigned all four columns, and the preview showed 7 new
    and 1 unreadable row (no Kennzeichen) with the hierarchy from the Kennzeichen;
  - after the import and the release (`403` for alice), version 1 had 7 units with A/B/V, retentions and
    leaf units;
  - a second draft: deleting a released unit gave `409`; stilllegen, renaming and adding a unit showed up
    in the comparison as 1 new, 1 changed, 1 stillgelegt;
  - the config export carried the released units with their parents;
  - the second draft was discarded.
- **Not checked live:** the admin UI in the browser (image not rebuilt).
- **Left in the dev stack:** the probe plan as released version 1. A released version can't be deleted,
  and the object-type-service tests empty the tables anyway.

## Built in P109-S6 — Aktenplan II

- **Split (user decision):** S6 builds files at units, the Aktenzeichen, inheritance and the
  Aussonderung. S6b builds xdomea 0301/0302 with the vendored Aktenplan schemas.
- **object-type-service:**
  - folder types take a `kennzeichen_format` (the Aktenzeichen). The placeholder
    `{Aktenplankennzeichen}` is for folder types only; with it the running number counts per unit and
    year (`aktenplan_sequence`);
  - `next-kennzeichen` takes `aktenplan_unit_id` and needs a leaf unit of the released plan that isn't
    stillgelegt;
  - `requires_aktenplan_unit` on folder types (`object_type-0003`);
  - `GET /aktenplan/released/units/{id}` (open, BETA).
- **folder-service** (`folder-0002`):
  - `aktenplan_unit_id`, `kennzeichen` and `aussonderungsart` on folders;
  - `POST /folders` accepts only a leaf unit that isn't stillgelegt, and a requiring type refuses a file
    without one;
  - a new file takes the unit's retention (replacing the type's default) and its Aussonderungsart, and
    gets its Aktenzeichen;
  - later unit changes don't rewrite files.
- **Aussonderung** (archival-service, dms-xdomea):
  - the Akte carries `Aktenplaneinheit` (Kennzeichen, Inhaltsangabe; 3.1.0 and 4.0.0, also read back),
    the Aktenzeichen as `Kennzeichen` and the unit's retention;
  - the Aussonderungsart comes from the unit **currently released**, with the file's copy as a fallback;
  - A and V are the evaluation proposal; B means the archive evaluates, so no proposal.
- **UIs:**
  - admin-ui object-type editor: „Aktenzeichen-Format" and „Neue Akten verlangen eine Aktenplaneinheit"
    for folder types;
  - user-ui „Neuer Ordner": the unit selection (leaf units, not stillgelegt; required when the class
    requires one), and the Aktenzeichen before a folder's name;
  - config-service carries `requires_aktenplan_unit`.
- **Tests:**
  - object-type-service 162 (+1; two older tests rewritten, since folder types now take a format);
  - folder-service 232 (+2);
  - archival-service 243 (+4);
  - config-service 88;
  - dms-xdomea 53 (+2);
  - admin-ui 534 (+1), user-ui 443 (+1);
  - skill 357, chart tests 35;
  - API contract rebuilt (72 operations).
- **Live on Compose:**
  - a probe plan was imported and released, and a folder type „Probe-Sachakte" created;
  - two files at a leaf unit got `P6.1-2026/001` and `/002`, inherited B and 6 years;
  - creation was refused without a unit, at a group and at a stillgelegt unit;
  - from the archival container, the 0503 for the file carried the Aktenzeichen, `Aktenplaneinheit`,
    B without a proposal and 6 years, and was schema-valid;
  - the probe files were moved to the trash and the type deleted.
- **Not checked live:** user-ui and admin-ui in the browser; a complete Aussonderung run with the
  archive.
- **Left in the dev stack:** the probe units P6, P6.1 and P6.9 in the released plan (version 8).

## Built in P109-S6b — Aktenplan III (xdomea 0301/0302)

- **Schemas:** `xdomea-Nachrichten-AktenplanAustauschen.xsd` for 3.1.0 (KoSIT XRepository ZIP) and
  4.0.0 (`schema.kdo.de`), unmodified. Each needs only the Baukasten already vendored; byte-identical
  to the source's, checked when added.
- **dms-xdomea `aktenplan.py`:**
  - builds the 0301 (nested units with Kennzeichen, title as `Inhaltsangabe`, Aussonderungsart,
    `Stillgelegt`, retention, asking for a receipt) and the 0302;
  - reads a 0301 (plan, sender, process id, whether a receipt is wanted);
  - schema family `aktenplan`; 0301 and 0302 as product in the conformity matrix.
- **Decided here:**
  - **Mandatory per unit:** Aussonderungsart and retention are mandatory per unit in the message.
    OG Doc sends a missing value as the parent's; a top unit without any goes out with B and 0 years,
    because `Unbefristet` is fixed at 1 and „unknown" can't be said otherwise. 0 years reads back as
    no retention.
  - **Not carried:** a unit's description and default folder type have no place in the message and
    don't travel.
- **object-type-service** (now uses dms-xdomea):
  - `POST /aktenplan/xdomea/import`: a received 0301 goes into the draft by Kennzeichen and is never
    released; the receipt 0302 comes back when the sender wants one;
  - `GET /aktenplan/xdomea/export` gives the released plan as a 0301;
  - both need `admin.aktenplan`.
- **admin-ui:** „Austausch über xdomea" on the Aktenplan page. **CLI:** `dms aktenplan
  xdomea-import|xdomea-export`. **Skill:** recipe 31.
- **Tests:**
  - dms-xdomea 58 (+5);
  - object-type-service 164 (+2, 3.1.0 and 4.0.0 round trip);
  - archival-service 243 (shared library);
  - admin-ui 535 (+1, axe);
  - CLI 551 (+1).
- **Live on Compose** (object-type-service rebuilt):
  - a neighbouring authority's 0301 in 3.1.0 gave 3 units in the draft; the group came with B, the
    leaves with A/30 and V/10 years;
  - the receipt 0302 was schema-valid;
  - the released plan (28 units) went out as a 4.0.0 0301 and read back;
  - the draft was discarded.
- **Not checked live:** the admin UI in the browser.
- **Fixed after the live check:** a truth test on an XML element in the reader; it only showed as a
  warning. The fix isn't in the running image yet (rebuild at the phase close).

## Built in P109-S7 — live verification and phase close

- **Full regression:**
  - 36 services and 4,176 tests passed on the first run (ocr-service 9 skipped);
  - ruff and the API contract (72 operations) green;
  - the cleanup removed the run's leftovers.
- **Libraries, tools and frontends:**
  - 13 libraries, 388 tests. dms-eventbus-client needs the platform installation's NATS user from
    `infra/.env`, as `run-tests.sh` passes it; without it, it hangs;
  - CLI 553 (1 skipped), license-tool 10, scripts 1, chart 35;
  - admin-ui 535, user-ui 443, reviewer-ui 73, process-designer 70, migration-console 31, office-addin
    26; tsc and eslint green (user-ui's three known `<img>` warnings).
- **Live through the phase:** one chain on Compose.
  - A CSV Aktenplan was imported and released, and a folder type created that requires a unit.
  - A file at the leaf unit got `Z7.1-2026/001`, A and 30 years.
  - In a circulation with parallel co-signers, the Schlusszeichnung was then closable only by alice,
    who got the notice „Umlaufmappe liegt bei Ihnen".
  - A Votum added beside the open step recorded version 1 of the folder's document. The Zeichnungsleiste
    on the export sheet named it.
  - Everything was removed again: document out of the folder, instance ended, folder deleted, document
    purged, file trashed, type deleted, probe notices deleted.
- **Fixed:** case-service answered an empty `document_id` with `500`, because it asked document-service
  for its list. It is a `422` now, with a test.
- **Operator docs:** `docs/operations/e-akte-processes.md` covers what runs where, roles to assign, the
  settings, behaviour, backup and upgrade.
- **Not checked:** the UIs in a browser (images not rebuilt during the phase, to keep disk writes low);
  a complete Aussonderung run with an archive.
- **Left in the dev stack:** probe units in the released Aktenplan (P6…, Z7…). A released version can't
  be deleted, and the object-type tests empty the tables.
