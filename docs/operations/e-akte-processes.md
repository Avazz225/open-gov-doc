# E-Akte processes: Geschäftsgang, signing authority, Aktenplan

For operators and administrators of OG Doc 1.x after Phase 109. Background and decisions:
[ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md). Day-to-day tasks for the
admin assistant: skill recipes 30 (signing authority) and 31 (Aktenplan) in
`skills/og-doc-admin/recipes/`.

## What runs where

| Part | Service | Data | Rights |
|---|---|---|---|
| Routes of Umlaufmappen: parallel positions, outcomes, Votum, Rücklauf | workflow-service | `workflow.circulation_step` | starting and closing: `workflow.write` (everyone); closing a step: its person, a member of its group, or their deputy |
| Route presets | workflow-service | `workflow.route_preset` | read: everyone who may start a circulation; change: `admin.object_config` |
| Signing authority (Schlusszeichnung, Billigung; i.A./i.V.) | permission-service | `permission.signing_authority_rule` | read and check: everyone; change: „Zeichnungsbefugnisse verwalten" (`admin.signing_authority`) |
| Notifications of closed steps | notification-service | in-app notices | – |
| Zeichnungsleiste in the PDF export and the archive copy | document-, archival-, rendering-service (asking workflow-service) | none of its own | the document's export right; the archive copy is archival-service's |
| Aktenplan: versions, units, draft, release, import, xdomea 0301/0302 | object-type-service | `object_type.aktenplan_version`, `aktenplan_unit`, `aktenplan_sequence` | read: everyone; change: „Aktenplan verwalten" (`admin.aktenplan`) |
| Files at units, Aktenzeichen, inherited retention and Aussonderungsart | folder-service (asking object-type-service) | columns on `folder.folder` | creating a file: the parent folder's write right |

The audit trail records the changes: `workflow.route.*`, `workflow.route_preset.*`,
`permission.signing_rule.*` and `object_type.aktenplan.*`.

## Before first use

1. **Roles.** Nobody holds „Zeichnungsbefugnisse verwalten" or „Aktenplan verwalten" by default. Assign
   them in the admin UI or with `dms role assignment create`.
2. **Signing rules.** None by default, so every Schlusszeichnung and Billigung is free.
   - The first rule for a document type restricts it for everyone else.
   - Plan the rules before you create them (`dms signing-authority list|add|check`).
   - The eGov package deliberately ships none.
3. **Route presets.** The eGov package (1.6.0) brings three presets with the people left open. Import
   them with `dms config import packages/egov/config.json --category route_presets`, or save your own
   presets through the API.
4. **Aktenplan.** Import the plan as a table (admin UI „Aktenplan", `dms aktenplan import`) or as a
   received xdomea 0301. Compare it and release it.
   - Folder types then get an Aktenzeichen format with `{Aktenplankennzeichen}`.
   - A folder type can also require a unit (admin UI „Objekttypen").
   - Existing files keep their data.

## Settings

| Service | Setting (`DMS_…`) | Default | Meaning |
|---|---|---|---|
| document-service | `WORKFLOW_SERVICE_BASE_URL` | – (Compose/Helm set it) | Zeichnungsleiste on the export sheet; without it the export works without that section |
| archival-service | `WORKFLOW_SERVICE_BASE_URL` | – (Compose/Helm set it) | Zeichnungsleiste page of the archive copy; while unreachable, transfers wait |

notification-service consumes `workflow.route.step_closed` with its own durable name. The template use
case `workflow.route.step_closed` changes the wording.

## How things behave

- **Routes.** Several open steps of one position are closed each on their own.
  - A refusal (Mitzeichnung verweigert, nicht gebilligt, zurückgegeben) stops the route and hands it
    back to the initiator as a Rücklauf, with the Votum. The initiator lays it before again or ends it.
  - Routes from before Phase 109 keep working: a `zeichnen` step reads as Schlusszeichnung.
- **Signing authority.** A Schlusszeichnung or Billigung is checked against the rules for the folder's
  document types.
  - An authorised person signs „i.A.".
  - A deputy of an authorised person (an active self-service delegation) signs „i.V. für …".
  - A supervisor of the initiator can reserve the Schlusszeichnung of a running route.
- **Zeichnungsleiste.** It lists every closed step that saw a document: who, outcome, Votum, time and the
  version seen.
  - It appears in user-ui on the folder and per document, with „seitdem geändert" when a newer version
    exists.
  - It is a section of the PDF export sheet, and the last page of the archive copy. The stored version
    and its rendition stay unchanged.
- **Aktenplan.**
  - One released version and at most one draft. A release replaces the released version as a whole.
  - A released unit is stillgelegt, never deleted, and unit ids stay across versions.
  - A configuration package or a received 0301 fills only the draft.
- **Files at units.**
  - Files are created only at a leaf unit that isn't stillgelegt.
  - The Aktenzeichen counts per unit and year, and the unit's retention replaces the type's default.
  - The Aussonderung reads the unit currently released: A and V are the evaluation proposal, B leaves it
    to the archive.

## Backup and upgrade

- **Backup.** Everything lives in the existing schemas (`workflow`, `permission`, `object_type`,
  `folder`); there are no files outside the database.
- **Migrations** run on start:
  - `workflow-0002` (outcomes, parallel positions) and `workflow-0003` (signing basis);
  - `object_type-0003` (folder types requiring a unit) and `folder-0002` (files at units);
  - the new tables (route presets, signing rules, Aktenplan) are created;
  - the roles `domain-admin-signing-authority` and `domain-admin-aktenplan` are seeded.
- **config-service** assigns itself the two new roles at start, for the categories
  `signing_authority_rules` and `aktenplan`. Restart it once after the upgrade if it started before
  permission-service had seeded them.
- **Helm.** document- and archival-service list `workflow-service` in `dependsOnServices`, which sets
  their `DMS_WORKFLOW_SERVICE_BASE_URL`. No new database roles or schemas.
- **Running circulations** carry on unchanged. Steps closed before the upgrade have no outcome, so they
  show without one in the Zeichnungsleiste.
