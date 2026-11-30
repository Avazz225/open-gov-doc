# OG Doc capability inventory (baseline for the e-file tender gap analysis)

Scope: local research in the OG Doc repository (`/E/Workspaces/VSCode/mini-Files-Experiments/dms`), state as of
2026-11-30 (last completed session P103-S4, product version 1.0.1). All sources are repository paths, relative to
the repository root. An "external reference input" (the code/deployment knowledge graph of a mature commercial
DMS/e-file product) was consulted only to list typical capabilities OG Doc may lack; it is not named here.

**Status legend used throughout**
- **BL** = built and live-verified (live check recorded in PROGRESS.md or the ADR/service doc build notes)
- **B** = built (ADR/service doc states it is built; I did not individually re-check the live-verification record)
- **B-env** = built, but the real target environment was not available for verification (environment-blocked; mock or emulator used)
- **S** = scoped only (design ADR, no code)
- **P** = planned (scheduled in IMPLEMENTATION_PLAN.md, not built)
- **D** = explicitly declined / deliberately deferred
- **A** = absent (no evidence anywhere in the repo)
- **U** = unclear (what was checked is stated)

---

## 1. Baseline: what is OG Doc and how mature is the current state?

### Takeaway
OG Doc is a Python/FastAPI microservice DMS (32 services, 6 web apps + a LibreOffice extension) at product version
1.0.1, with 282 ADRs and phase-by-phase live verification against a Docker Compose stack; a Helm chart exists but was
never run on a real Kubernetes cluster, and there is no declared open-source licence for OG Doc itself.

### Cited Findings
- Product version is **1.0.1**; SemVer per component plus a product release were introduced in P103-S4, 1.0.0 is the baseline of 53 components — [VERSION](VERSION); [PROGRESS.md, "Last completed: P103-S4"](PROGRESS.md); [ADR 0282](docs/adr/0282-versioning-and-closing-cves.md)
- Architecture: "audit-proof, distributed DMS built as a microservice architecture (Python/FastAPI-first, Postgres with schema-per-service, event bus, plugin/connector extensibility)" — [README.md](README.md)
- Phase-close regression of the latest closed phase: 32 services, 3,356 tests green — [PROGRESS.md, P98-S3 entry](PROGRESS.md)
- Frontends: `admin-ui`, `user-ui`, `reviewer-ui`, `process-designer`, `migration-console`, `office-addin`, `libreoffice-addin` — `apps/` directory listing
- Next session in the plan is P103-S5 (this tender research), then Phase 104 (TR-ESOR) — [PROGRESS.md](PROGRESS.md); [IMPLEMENTATION_PLAN.md, Phase 104](IMPLEMENTATION_PLAN.md)
- Environment-blocked items, stated as a group: "real Office/LibreOffice hosts, real GUI WebDAV/CMIS clients, a real k8s cluster, a second installation for migration/federation, and ClamAV signature access" — [IMPLEMENTATION_PLAN.md, "Deliberately Not Included in This Plan"](IMPLEMENTATION_PLAN.md)
- Product name used in user-facing artefacts: "OG Doc" — [README.md](README.md) (hero image caption)

### Inferences
- Live verification is strong for single-installation Docker Compose operation; anything that depends on a real
  Kubernetes cluster, a real Microsoft 365 tenant, a real QTSP, real Office hosts or a second installation has only
  been verified against mocks/emulators or not at all. Tender answers should distinguish these.

### Gaps
- No production deployment / reference customer is documented anywhere in the repo (checked README, PROGRESS headings, Konzept §12).

---

## 2. Records management (file plan, Akte/Vorgang/Dokument, reference numbers, retention, deletion, legal hold, disposal)

### Takeaway
Records management is the most complete area: configurable file plan hierarchy, reference numbers with attribute
placeholders, drafts before registration, retention, legal hold, records quarantine, forced deletion with reason
catalogues and four-eyes, deletion register, xdomea 4.0.0 disposal (0503) and case destruction scheduling are built;
the full xdomea negotiation flow (0501/0502/0504–0507) is not.

### Cited Findings
- **File plan (Aktenplan) hierarchy — B.** eGov package ships object types `Abteilung` → `Aktenplan` → `Akte` (+ `Handakte`, `Arbeitsvorrat`, four VS-classified Akte variants), enforced parent-type hierarchy — [packages/egov/README.md](packages/egov/README.md); [ADR 0059](docs/adr/0059-egov-paket-aktenplan-hierarchie-und-mehrstufige-vs-einstufung.md); [ADR 0013](docs/adr/0013-object-hierarchy-parent-type-constraints.md)
- **Enforced filing structure — B** (scoped in ADR 0255, "built in P91-S2/S3"); eGov package 1.4.0 "Filing Structure" — [ADR 0255](docs/adr/0255-enforced-filing-structure.md); [packages/egov/README.md, Part 6](packages/egov/README.md)
- **Akte / Vorgang (case) / Dokument model — B.** `case-service` with circulation folders, dynamic reference + closure snapshot; per-case RBAC resource type; case browsing UI in user-ui; reviewer-ui per-instance "Vorgang" view — [ADR 0144](docs/adr/0144-case-per-case-resource-type.md); [ADR 0141](docs/adr/0141-case-browsing-ui-user-ui-list-detail.md); [ADR 0110](docs/adr/0110-vorgang-instance-detail-reviewer-ui.md); [IMPLEMENTATION_PLAN.md, P6-S3](IMPLEMENTATION_PLAN.md)
- **Reference numbers (Aktenzeichen/Kennzeichen) — B.** Generator with year-based counter reset, attribute placeholders such as `{Federführung}-{YYYY}-{Laufende_Nummer}`; format shape validated on writes; row-level RBAC on lookup by Kennzeichen — [packages/egov/README.md](packages/egov/README.md); [ADR 0192](docs/adr/0192-document-service-kennzeichen-format-shape-validation.md); [ADR 0176](docs/adr/0176-document-service-kennzeichen-lookup-row-level-rbac.md)
- **Draft / pre-registration (number assigned only on registration) — B** — [ADR 0113](docs/adr/0113-draft-registration-lifecycle.md)
- **Retention periods — B.** Per object type; eGov defaults 10 y (Akte) up to 30 y (STRENG GEHEIM), archive one year after retention — [packages/egov/README.md](packages/egov/README.md); [PROGRESS.md, "Retention & Forced Deletion (5.2/5.2a, since P7-S1)"](PROGRESS.md)
- **Forced deletion after retention, four-eyes on force delete — B** — [Konzept.md §5.2a](Konzept.md); [ADR 0060](docs/adr/0060-egov-paket-teil-2-vier-augen-luecken-und-umlaufmappen-prozessvorlagen.md)
- **Deletion reasons — BL.** Reason catalogue is a UX suggestion list, not an enforced enum; two catalogues (ADR 0233); admin password reset + catalogue alignment live-verified in P98-S3 — [ADR 0112](docs/adr/0112-deletion-reason-catalog-ux-not-enum.md); [ADR 0233](docs/adr/0233-config-service-org-unit-role-and-deletion-reason-categories.md); [ADR 0269](docs/adr/0269-password-reset-and-deletion-reason-catalogues.md); [PROGRESS.md, P98-S3](PROGRESS.md)
- **Deletion register, trash, classified-documents trash — B** — [ADR 0051](docs/adr/0051-papierkorb-familie-classification-via-object-type-scoped-global-endpoints.md); [ADR 0133](docs/adr/0133-document-service-classified-deletion-capability.md); [ADR 0268](docs/adr/0268-trash-purge-bottom-up.md)
- **Legal hold — B** (document and folder level, RBAC) — [ADR 0075](docs/adr/0075-legal-hold-rbac.md)
- **Records quarantine / retention-hold as fourth lifecycle axis — B** — [ADR 0116](docs/adr/0116-records-quarantine-destruction-scheduling.md)
- **Case destruction scheduling — B** (scoped ADR 0235, built in P89 per build addendum) — [ADR 0235](docs/adr/0235-case-service-destruction-scheduling-scoping.md); [PROGRESS.md line ~3701 "addendum Build — P89-S2"](PROGRESS.md)
- **Disposal (Aussonderung) with xdomea — B.** Custom xdomea implementation, **XDOMEA 4.0.0**, only the **0503** message; "0501/0502/0504–0507 are not implemented, since there is no responding second system" — [ADR 0029](docs/adr/0029-aussonderung-xdomea-eigenimplementierung-kdbx-plugin.md); [docs/services/archival-service.md, Open Points](docs/services/archival-service.md)
- **Disposal access area (read-only view) — B** — [ADR 0055](docs/adr/0055-aussonderungs-zugriffsbereich-hydrated-read-only-view.md)
- **Archive transfer of documents as PDF/A, encrypted packages — B**; encryption uses a single static key (`EnvKeyStore`), no rotation/KMS (**D**, "open design choice without a trigger yet") — [docs/services/archival-service.md](docs/services/archival-service.md); [IMPLEMENTATION_PLAN.md, "Deliberately Not Included in This Plan"](IMPLEMENTATION_PLAN.md)
- **WORM storage — B** via application guard + S3 Object Lock governance mode; local and Azure backends have no real WORM (Azure WORM **D**) — [ADR 0030](docs/adr/0030-storage-object-lock-governance-mode.md); [docs/services/storage-service.md, Open Points](docs/services/storage-service.md)
- **Hand folders / work trays — B** — [ADR 0118](docs/adr/0118-hand-folders-and-work-trays.md); [ADR 0146](docs/adr/0146-hand-folder-cross-index-and-work-tray-browsing.md)
- **Structure templates — B** — [ADR 0056](docs/adr/0056-struktur-vorlagen-folder-service-json-tree-no-attribute-values.md)
- **Storage quotas per filing area/teamspace — B** (P102-S7, phase closed) — [ADR 0278](docs/adr/0278-storage-quotas.md); [PROGRESS.md, P102-S7](PROGRESS.md)
- **Computed attributes — B** — [ADR 0276](docs/adr/0276-computed-attributes.md)
- **Embedded file metadata fills attributes on upload — B** — [ADR 0258](docs/adr/0258-embedded-metadata-mappings-on-upload.md)
- Known open point: closed cases have no automatic "disappears after transition period" in the disposal area — [docs/services/archival-service.md, Open Points](docs/services/archival-service.md)

### Inferences
- Tender requirements for a full xdomea Aussonderung dialogue with a state archive (offer 0501 → evaluation 0502 →
  transfer 0503 → receipt 0504 etc.) would be only partly met: OG Doc can produce the transfer message but not run the
  negotiation.

### Gaps
- Whether the file plan supports import of an existing authority file plan (e.g. a standard "Aktenplan" CSV/XML) — not found; only config package JSON import ([ADR 0058](docs/adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md)).
- No mapping to records-management standards (ISO 15489, MoReq, DOMEA/Organisationskonzept E-Akte) — grep over Konzept.md, docs/adr, docs/services returned no hits.

---

## 3. Workflow and circulation (Umlauf, Mitzeichnung, BPMN, Wiedervorlage, Vertretung)

### Takeaway
A BPMN 2.0 + DMN 1.3 engine (SpiffWorkflow, LGPLv3) with a browser process designer, eGov circulation templates,
changeable circulation routes (add/remove co-signers mid-run), four-eyes, business calendars, delegation, org-hierarchy
grants, supervisor views and follow-up reminders are built; a named "signing authority" (Zeichnungsrecht) concept was
not found.

### Cited Findings
- **BPMN 2.0 engine — B.** SpiffWorkflow accepted as LGPLv3 dependency; full-state serialization; definition versioning; several replicas with advisory-lock tick — [ADR 0018](docs/adr/0018-spiffworkflow-lgpl-license.md); [ADR 0019](docs/adr/0019-workflow-full-state-serialization.md); [ADR 0027](docs/adr/0027-workflow-process-definition-versioning.md); [ADR 0273](docs/adr/0273-workflow-service-replicas.md)
- **DMN 1.3 decision tables in the designer — B** — [PROGRESS.md, "DMN 1.3 Decision Tables in the Process Designer (Phase 14, P14-S4)"](PROGRESS.md)
- **Process designer (bpmn-js) — B**; bpmn.io watermark licence accepted — [ADR 0026](docs/adr/0026-process-designer-bpmn-js-without-spiffworkflow-addon.md); [ADR 0021](docs/adr/0021-bpmn-io-license-watermark.md)
- **BPMN import review gate via four-eyes — B** — [ADR 0087](docs/adr/0087-bpmn-import-review-gate.md)
- **Circulation folder (Umlaufmappe) templates — B:** `egov_freigabe` (approval), `egov_kenntnisnahme` (acknowledgement), `egov_aufgabe` (task) — [packages/egov/workflows/](packages/egov/workflows/); [ADR 0060](docs/adr/0060-egov-paket-teil-2-vier-augen-luecken-und-umlaufmappen-prozessvorlagen.md)
- **Changing running processes, lanes, circulation routes (add a co-signer mid-circulation, strike a step, send back to the author) — B** ("built in Phase 93") — [ADR 0249](docs/adr/0249-changing-running-processes-and-lane-semantics.md); [docs/services/user-ui.md](docs/services/user-ui.md) (line ~559)
- **SLA timers / business calendars (DE-Bund + 16 state calendars) — B** — [ADR 0020](docs/adr/0020-sla-timer-polling.md); [ADR 0042](docs/adr/0042-business-calendar-script-engine-injection.md); [packages/egov/README.md, Part 2](packages/egov/README.md)
- **Four-eyes principle, configurable per action type — B**; approver notification — [ADR 0022](docs/adr/0022-four-eyes-approval-via-events.md); [ADR 0247](docs/adr/0247-approver-notification-and-role-based-recipients.md)
- **Delegation / deputy (Vertretung) — B** — [ADR 0048](docs/adr/0048-delegation-lives-in-permission-service-no-task-assignee-retrofit.md); [ADR 0131](docs/adr/0131-delegation-scope-resolution-case-then-document.md)
- **Org hierarchy (supervisor DAG), dynamic org-hierarchy access grants, task claim, supervisor team-task view — B** — [ADR 0120](docs/adr/0120-org-hierarchy-supervisor-dag-groups-as-org-units.md); [ADR 0121](docs/adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md); [ADR 0122](docs/adr/0122-supervisor-team-task-oversight-view-read-only-composition.md); [ADR 0145](docs/adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md)
- **Follow-up reminders (Wiedervorlagen) — B**; watch subscriptions — [ADR 0246](docs/adr/0246-follow-up-reminders-in-favorite-service.md); [ADR 0256](docs/adr/0256-watch-subscriptions-in-favorite-service.md)
- **Status-transition constraint engine — B** — [ADR 0166](docs/adr/0166-status-transition-constraint-engine.md)
- **Configurable e-mail templates — B** — [ADR 0111](docs/adr/0111-configurable-email-templates.md)
- **Signature tasks in BPMN — B** — [ADR 0025](docs/adr/0025-signature-service-internal-ca-and-connector-plugin.md)
- **Signing authority (Zeichnungsrecht/Zeichnungsbefugnis) as a modelled concept — U/A.** grep for "Zeichnungsrecht|Zeichnungsbefugnis|signing authorit" over docs/adr, docs/services, packages/egov, IMPLEMENTATION_PLAN returned nothing; only "co-signer" in circulation routes (ADR 0249). Minimum signature level per object type exists (eGov table column "Min. Signature") — [packages/egov/README.md](packages/egov/README.md)

### Inferences
- Mitzeichnung is covered functionally through circulation routes with co-signers; a formal per-role signing
  authority matrix (who may sign for the authority "i.A./i.V.") would have to be built or configured via RBAC.

### Gaps
- No evidence of a graphical "Umlauf" builder for end users beyond route editing; checked ADR 0249 summary only.

---

## 4. Intake (Poststelle, mail incl. Microsoft 365, scanning, OCR, e-invoices)

### Takeaway
Mail room with multiple inboxes, Postbuch register, POP3/IMAP/Microsoft Graph backends, OCR (Tesseract), batch
scanning with separator sheets/blank pages, and XRechnung/ZUGFeRD recognition are built and live-verified on the dev
stack; real M365 tenants and real paper scanners were not tested, and there is no scanner/capture-software connection
or hot folder.

### Cited Findings
- **Inbox/outbox (Posteingang/Postausgang), mail room role `dms-poststelle` — B** — [ADR 0053](docs/adr/0053-posteingang-postausgang-pop3-loopback-connector-and-cross-service-matching.md); [packages/egov/README.md, Part 2](packages/egov/README.md)
- **Multi-inbox model, routing hop log, Postbuch register, department RBAC — B** — [ADR 0123](docs/adr/0123-multi-inbox-model-env-var-config-no-department-rbac-yet.md); [ADR 0124](docs/adr/0124-mail-routing-hop-log-orthogonal-to-matching.md); [ADR 0125](docs/adr/0125-postbuch-register-in-service-filtering-no-search-service.md); [ADR 0132](docs/adr/0132-mail-connector-department-rbac-group-membership.md)
- **Mailboxes in a table with credentials encrypted at rest — B** — [ADR 0244](docs/adr/0244-mail-connector-mailboxes-in-a-table-with-encrypted-credentials.md)
- **IMAP backend — B, tested only against mocked `imaplib`** — [ADR 0095](docs/adr/0095-imap-backend-mocked-imaplib.md)
- **Microsoft 365 via Graph (delta sync, send via `sendMail`) — B-env**: live only against a Graph mock; "Not checked: a real Microsoft 365 tenant (sign-in, consent, Application Access Policy), national clouds, certificate credentials" — [PROGRESS.md, P103-S1](PROGRESS.md); [ADR 0161](docs/adr/0161-mail-connector-graph-backend-scoping.md)
- **OCR — B.** Tesseract is the wired default; PaddleOCR **D** ("re-confirmed deferral"); word bounding boxes; searchable PDF text layer; OCR review as BPMN manual task — [ADR 0011](docs/adr/0011-ocr-tesseract-over-paddleocr.md); [ADR 0165](docs/adr/0165-ocr-review-manual-task-workflow-integration.md); [IMPLEMENTATION_PLAN.md, "Deliberately Not Included in This Plan"](IMPLEMENTATION_PLAN.md)
- **Batch scanning (split by QR/Code 128 separator sheets `OGDOC:TRENNBLATT` and blank pages; simplex/duplex/separator modes; PDF/TIFF) — BL** on generated scans (12-page duplex batch via user-ui; 99 pages/19 separators in 22.7 s via CLI). "Not checked: paper scans from a real scanner" — [ADR 0281](docs/adr/0281-batch-scanning.md); [PROGRESS.md, P103-S2b](PROGRESS.md)
- **Hot folder / scanner connection — A** (named as out of scope: "a hot folder or a scanner connection (the CLI command can serve a script)") — [ADR 0281](docs/adr/0281-batch-scanning.md)
- **E-invoices: XRechnung (UBL, CII) and ZUGFeRD/Factur-X recognized on upload, mapped to attributes, readable PDF/A view, searchable — BL.** All 66 KoSIT XRechnung test cases read; eGov package 1.5.0 type "Eingangsrechnung" (16 attributes, 8 y retention); XRechnung via mail live-verified. "Not checked: real ZUGFeRD PDFs from invoicing software; legal validation (the KoSIT validator)" — [ADR 0280](docs/adr/0280-e-invoices.md); [PROGRESS.md, P103-S2](PROGRESS.md)
- **Virus scan with synchronous upload gating and quarantine area — B** (ClamAV signature access environment-blocked) — [ADR 0010](docs/adr/0010-virus-scan-synchronous-gating.md); [ADR 0052](docs/adr/0052-quarantaene-bereich-internal-creation-endpoint-bypasses-rescan.md)
- **Validation of externally signed incoming documents (PAdES/CAdES, EU trusted lists) — B** ("built in Phase 92") — [ADR 0248](docs/adr/0248-validating-externally-signed-incoming-documents.md)
- Stale doc note: `docs/services/ocr-service.md` Open Points still say batch splitting and e-invoice extraction are "scoped, not built"; ADR 0209/0207 are marked superseded by the built ADR 0281/0280 — [docs/services/ocr-service.md](docs/services/ocr-service.md); [ADR 0209](docs/adr/0209-p72s1-batch-scan-intake-splitting-scoping.md); [ADR 0207](docs/adr/0207-p72s2-structured-e-invoice-support-scoping.md)

### Inferences
- Replacing scanning per BSI TR-RESISCAN (TR-03138) is not addressed (no hits for "RESISCAN|TR-03138"); tenders that
  require TR-RESISCAN-conformant scanning would need process documentation and possibly a capture integration.

### Gaps
- No integration with third-party capture products, no fax/De-Mail/beA/EGVP intake (only an OSCI scoping mention, see §7).

---

## 5. Signatures / eIDAS

### Takeaway
OG Doc signs PDFs as PAdES with an internal CA (SES/AES level), including an internal TSA and PAdES-B-LTA, and
validates incoming PAdES/CAdES signatures against EU trusted lists; QES, HSM/PKCS#11, OCSP and XAdES/CAdES creation
are explicitly deferred.

### Cited Findings
- **Signature service with internal CA + connector plugin principle — B** — [ADR 0025](docs/adr/0025-signature-service-internal-ca-and-connector-plugin.md)
- **Internal TSA + CRL, self-contained PAdES-B-LTA — B** — [ADR 0155](docs/adr/0155-internal-tsa-and-self-contained-pades-b-lta.md)
- **QES — A/D:** "QES completely unimplemented - neither a real QTSP connector nor a test case"; `level="qes"` fails with 400 — [docs/services/signature-service.md, Open Points](docs/services/signature-service.md); HSM/QES/OCSP and XAdES/CAdES creation listed as "Re-confirmed deferrals" — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)
- **Only PDFs can be signed; no OCSP (CRL only); no PKCS#11/HSM** — [docs/services/signature-service.md, Open Points](docs/services/signature-service.md)
- **Validation of external signatures incl. qualification assessment from the EU LOTL — B** — [ADR 0248](docs/adr/0248-validating-externally-signed-incoming-documents.md)
- Note: eGov package demands QES as minimum signature level for GEHEIM/STRENG GEHEIM object types while QES is not implemented — [packages/egov/README.md](packages/egov/README.md)

### Inferences
- For German tenders that require qualified signatures (e.g. via a QTSP or a Governikus-type service) OG Doc has a
  plugin point but no connector — this is a likely must-have gap.

### Gaps
- Seal (eIDAS qualified electronic seal) not mentioned anywhere I checked.

---

## 6. Search and collaboration

### Takeaway
Postgres full-text search with an own query language (fuzzy, proximity, wildcards), listings filtered by read
permission, teamspaces, Word and LibreOffice Writer add-ins, WebDAV direct editing, annotations, form letters, public
share links and PDF export are built; Excel/PowerPoint/Outlook add-ins and browser co-editing (Collabora/OnlyOffice/WOPI)
are absent.

### Cited Findings
- **Full-text search on Postgres FTS — B**; own query language with fuzzy/proximity (proximity limited to two words) — [ADR 0012](docs/adr/0012-search-postgres-fts.md); [ADR 0044](docs/adr/0044-search-query-language-fuzzy-proximity.md); [docs/services/search-service.md, Open Points](docs/services/search-service.md)
- **Listings show only what the caller can read — B** — [ADR 0259](docs/adr/0259-listings-show-only-what-the-caller-can-read.md)
- Known search limits: deep paging under heavy permission filtering not pagination-stable; `attr.*` filters require object type — [docs/services/search-service.md, Open Points](docs/services/search-service.md)
- **Teamspaces — B** incl. AD-group invitation, admin overview, quotas — [ADR 0043](docs/adr/0043-teamspace-service-membership-and-permission-integration.md); [ADR 0217](docs/adr/0217-teamspace-ad-group-invitation-build.md); [ADR 0090](docs/adr/0090-teamspaces-admin-overview.md)
- **Office add-in — B-env, Word only**: "Excel/PowerPoint/Outlook remain completely untouched" — [ADR 0045](docs/adr/0045-office-addin-word-only-reused-endpoints-settings-linking.md); [docs/services/office-addin.md](docs/services/office-addin.md)
- **LibreOffice/OpenOffice extension — B-env, Writer only** — [ADR 0046](docs/adr/0046-libreoffice-addin-writer-only-dialog-hub-loadcomponent.md)
- **Direct Office editing via WebDAV edit token — B** — [ADR 0061](docs/adr/0061-office-direktbearbeitung-webdav-edit-token-in-start-url.md)
- **Browser-based co-editing (Collabora/OnlyOffice/WOPI) — A** (grep: only one mention in IMPLEMENTATION_PLAN.md, no ADR/service)
- **Annotations (notes/markings on pages, never in the original; W3C-shaped export) — B** — [ADR 0275](docs/adr/0275-document-annotations.md)
- **Form letters (DOCX/ODT templates with `{{ Feld }}`) — B** — [ADR 0277](docs/adr/0277-form-letters.md)
- **Document redaction with genuine content removal — B** — [ADR 0115](docs/adr/0115-document-redaction-genuine-content-removal.md)
- **Public share link — B**; authenticated direct links — B — [ADR 0047](docs/adr/0047-public-share-link-query-param-token-and-disable-semantics.md); [ADR 0109](docs/adr/0109-direct-link-url-scheme.md)
- **PDF export with merge/bookmarks, export history, output stamping (QR/barcode) — B** — [ADR 0107](docs/adr/0107-pdf-export-two-pass-merge-subnumbering.md); [ADR 0108](docs/adr/0108-export-history-as-audit-service-query.md); [ADR 0117](docs/adr/0117-output-stamping-qr-barcode-position-export-pipeline.md)
- **Contacts directory with federated search — B** — [ADR 0054](docs/adr/0054-kontakte-directory-independent-second-federation-identity-per-installation.md)
- **Bulk metadata editing, favourites, dockable workspace — B** — [ADR 0050](docs/adr/0050-bulk-metadata-edit-frontend-loop-over-existing-patch-endpoints.md); [ADR 0057](docs/adr/0057-dockbarer-arbeitsbereich-dockview-context-not-params.md)

### Inferences
- Tenders often ask for Outlook integration (filing mails from the mail client); OG Doc only covers mail via mailbox
  polling/Graph, not an Outlook add-in.

### Gaps
- Saved searches: no hit for "saved search" in search-service/user-ui docs (U).

---

## 7. Interoperability (CMIS, WebDAV, API, xdomea, XJustiz, Federation Hub, OZG/FIM/XTA)

### Takeaway
CMIS 1.1 Browser Binding (subset), WebDAV server, a REST API behind a gateway, general xdomea 4.0.0 export/import,
XJustiz `uebermittlungSchriftgutobjekte` export/import, DMS-to-DMS package handoff and an own Federation Hub are built;
OSCI-Transport was examined and declined, and there is no XTA, FIM or OZG integration.

### Cited Findings
- **CMIS 1.1 Browser Binding, hand-implemented, "reference implementation, not a complete CMIS 1.1 server" — B** (CMIS 1.1 full scope **D**; real GUI clients environment-blocked) — [ADR 0036](docs/adr/0036-cmis-connector-from-scratch-browser-binding.md); [docs/services/cmis-connector.md](docs/services/cmis-connector.md); [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)
- **WebDAV server (wsgidav) — B**; custom attributes not representable over WebDAV — [ADR 0033](docs/adr/0033-webdav-connector-server-direction-and-wsgidav.md); [docs/services/webdav-connector.md, Open Points](docs/services/webdav-connector.md)
- **REST API via gateway (registry-based routing, rate limiting in Redis, bulkheads) — B** — [ADR 0005](docs/adr/0005-gateway-registry-routing-and-inprocess-rate-limiting.md); [ADR 0097](docs/adr/0097-gateway-rate-limiting-redis-sliding-window.md); [ADR 0262](docs/adr/0262-gateway-bulkhead-and-single-flight.md)
- **Connector SDK for new connectors — B** — [docs/extension-points.md §1](docs/extension-points.md)
- **General xdomea exchange (download/upload, not via hub): export `Abgabe.Abgabe.0401`, import into existing or new case, third-party package hardening — B** — [ADR 0126](docs/adr/0126-xdomea-general-exchange-split-download-upload-not-federation-hub.md); [ADR 0127](docs/adr/0127-general-xdomea-export-abgabe-0401-synchronous-not-disposal-pipeline.md); [ADR 0128](docs/adr/0128-xdomea-import-existing-or-new-case-required-process-definition.md); [ADR 0142](docs/adr/0142-xdomea-import-third-party-package-hardening.md)
- **XJustiz `uebermittlungSchriftgutobjekte` (one representative message type) export + import — B**; ADR 0129 mentions XJustiz 3.6.2 — [ADR 0129](docs/adr/0129-xjustiz-uebermittlungschriftgutobjekte-general-message.md); [ADR 0139](docs/adr/0139-xjustiz-import-uebermittlung-schriftgutobjekte.md); [ADR 0140](docs/adr/0140-xjustiz-frontend-export-entry-point.md)
- **DMS-to-DMS automatic xdomea handoff via Federation Hub — B-env** (built P43-S1 per archival-service Open Points; the plan also lists "DMS-to-DMS automatic xdomea handoff (ADR 0147)" under re-confirmed deferrals and "a second installation for migration/federation" as environment-blocked — conflicting signals) — [ADR 0159](docs/adr/0159-dms-to-dms-xdomea-handoff-implementation.md); [docs/services/archival-service.md](docs/services/archival-service.md); contradicted by [IMPLEMENTATION_PLAN.md, "Deliberately Not Included in This Plan"](IMPLEMENTATION_PLAN.md)
- **Federation Hub (cross-installation workflows, own trust/encryption model, request signing, certificate layer, no transport mTLS) — B** — [ADR 0028](docs/adr/0028-federation-hub-trust-and-encryption-model.md); [ADR 0039](docs/adr/0039-federation-trust-hardening-request-signing-over-mtls.md); [ADR 0085](docs/adr/0085-federation-hub-certificate-layer-not-transport-mtls.md)
- **OSCI-Transport — D** ("examined and declined in P72-S3 … Stays an accepted gap") — [ADR 0208](docs/adr/0208-p72s3-egov-transport-protocol-scoping.md); [docs/services/federation-hub-service.md, Open Points](docs/services/federation-hub-service.md)
- **XTA — A** (zero hits in docs/adr, docs/services, Konzept, plan). **OZG / FIM — A** (only named as a research topic for P103-S5 in IMPLEMENTATION_PLAN.md line ~6157)
- **ERP/SAP connectors (SAP ArchiveLink, DATEV, ERP/finance) — D/open** ("stay open, to be weighed again after the tender research") — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); [docs/extension-points.md §1](docs/extension-points.md); [Konzept.md §12.2](Konzept.md)
- **Migration service (DMS-to-DMS, lock→copy→verify→release→delete as workflow) + migration console — B-env** (second installation environment-blocked) — [docs/services/migration-service.md](docs/services/migration-service.md); [ADR 0034](docs/adr/0034-migration-service-direct-pairing-and-generic-connector-service-tasks.md); [ADR 0041](docs/adr/0041-reviewer-ui-migration-console-scope-and-cross-instance-tasks.md)
- **Migration from third-party DMS (foreign systems) — U/A**: migration-service only pairs installations of this software; xdomea import and CMIS are the only generic import paths found — [docs/services/migration-service.md](docs/services/migration-service.md)

### Inferences
- German tenders referencing OZG/FIM/XTA (e.g. receiving online-service applications into the e-file) cannot be met
  today; xdomea is the strongest interoperability asset.

### Gaps
- XDOMEA 3.x compatibility (many authorities still exchange 2.x/3.x) not confirmed — the service doc says 4.0.0 was chosen instead of 3.0.0 ([docs/services/archival-service.md](docs/services/archival-service.md)).

---

## 8. Security (RBAC, VS-NfD, encryption, audit trail, four-eyes, SSO, AD/LDAP)

### Takeaway
Security depth is high on authorisation and audit (RBAC with inheritance, per-document classification with
declassification, four-eyes, break-glass, hash-chained audit trail with signed monthly segments, forensic trace,
pseudonymisation, CVE tooling), but internal service traffic is plain HTTP, there is no SAML, no AD/LDAP user sync, and
storage encryption at rest is only partial.

### Cited Findings
- **RBAC with inheritance, scope locks, domain-separated admin roles, admin-defined groups, "everyone" group — B** — [Konzept.md §4](Konzept.md); [ADR 0088](docs/adr/0088-admin-defined-groups.md); [ADR 0067](docs/adr/0067-everyone-gruppe-permission-service.md); [ADR 0148](docs/adr/0148-admin-ui-authorization-full-alignment.md); [ADR 0154](docs/adr/0154-document-per-document-resource-case-list-filtering-org-hierarchy-case-scope.md)
- **Acting identity from verified principal everywhere; gateway strips spoofed headers — B** — [ADR 0240](docs/adr/0240-acting-identity-from-verified-principal.md); [ADR 0049](docs/adr/0049-gateway-header-spoofing-fix-strip-client-x-dms-headers.md)
- **VS classification (VS-NfD, VS-VERTRAULICH, GEHEIM, STRENG GEHEIM) per document/version — B; declassification — B** — [ADR 0114](docs/adr/0114-per-document-classification-level.md); [ADR 0204](docs/adr/0204-p70s2-declassification-build.md); [ADR 0059](docs/adr/0059-egov-paket-aktenplan-hierarchie-und-mehrstufige-vs-einstufung.md)
- **Four-eyes (configurable per action type, incl. role changes, AD mapping, config import) — B** — [ADR 0022](docs/adr/0022-four-eyes-approval-via-events.md); [ADR 0130](docs/adr/0130-approval-config-self-gated-role-creation-four-eyes.md); [ADR 0151](docs/adr/0151-role-update-four-eyes-and-access-type-validation.md)
- **Superuser break-glass, emergency shutdown, maintenance mode — B/BL** — [ADR 0023](docs/adr/0023-superuser-breakglass-and-domain-admin-accounts.md); [ADR 0024](docs/adr/0024-not-shutdown-gateway-enforced.md); [ADR 0152](docs/adr/0152-maintenance-mode-service-to-service-enforcement-scoping.md) (Category A closed, live-verified per IMPLEMENTATION_PLAN.md P56-S1 row)
- **Audit trail (event bus, hash chain), retention classes (permanent/10 y/2 y, with floors), signed monthly segments, restore on demand — B** — [ADR 0274](docs/adr/0274-audit-trail-retention-and-offloading.md); [docs/services/audit-service.md](docs/services/audit-service.md)
- **Forensic trace, reports CSV/PDF, fine-grained tracking of privileged accounts — B** — [ADR 0206](docs/adr/0206-p71s2-forensic-trace-coverage-bundle.md); [ADR 0157](docs/adr/0157-fine-grained-user-tracking-privileged-accounts.md)
- **Reversible attribute-level pseudonymisation (GDPR) — B** — [ADR 0156](docs/adr/0156-attribute-pseudonymization-reversible-vault.md); [ADR 0177](docs/adr/0177-pseudonymization-retention-trigger-and-folder-case-mirroring.md)
- **SSO: Keycloak OIDC redirect, optional Kerberos/SPNEGO — B** (Kerberos not live with a real ticket: "otherwise (the normal case in this sandbox) Keycloak itself shows its hosted form") — [ADR 0062](docs/adr/0062-sso-automatischer-login-oidc-redirect-und-optionales-kerberos.md)
- **Local technical accounts with own token issuer (decoupled from Keycloak) — B**; login with PyJWT live-verified in P103-S4 — [ADR 0063](docs/adr/0063-auth-entkopplung-lokale-technische-konten-dual-issuer-jwt.md); [PROGRESS.md, P103-S4](PROGRESS.md)
- **AD group → role mapping (1:1 + composite AND rules, default role, four-eyes) — B**; "no AD synchronization interval/no user/group synchronization — group memberships are read exclusively from the `groups` JWT claim" — [ADR 0153](docs/adr/0153-ad-group-mapping-composite-rules-default-role-four-eyes-export.md); [docs/services/auth-service.md, Open Points](docs/services/auth-service.md)
- **SAML — D** (re-confirmed deferral) — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)
- **Admin password reset — BL** — [ADR 0269](docs/adr/0269-password-reset-and-deletion-reason-catalogues.md); [PROGRESS.md, P98-S3](PROGRESS.md)
- **Transport encryption between services — A in practice:** "all internal calls run over plain HTTP within the Docker Compose network" (Konzept §10.3 asks for TLS between all services) — [ADR 0085](docs/adr/0085-federation-hub-certificate-layer-not-transport-mtls.md); [Konzept.md §10.3](Konzept.md)
- **Encryption at rest — partial:** mail credentials encrypted at rest (ADR 0244), archive packages encrypted with a single static key (archival-service); no general document-store encryption found (grep for "encryption at rest|SSE-" returned only ADR 0244) — [ADR 0244](docs/adr/0244-mail-connector-mailboxes-in-a-table-with-encrypted-credentials.md); [docs/services/archival-service.md](docs/services/archival-service.md)
- **Network hardening: backend ports bound to loopback, NetworkPolicies, per-service Postgres roles — B** — [ADR 0230](docs/adr/0230-gateway-port-perimeter-and-chunked-body-size-bypass.md); [ADR 0261](docs/adr/0261-hygiene-trusted-service-reads-network-policies-test-debris.md); [ADR 0199](docs/adr/0199-per-service-postgres-roles.md)
- **Security hardening rounds (SSRF, XXE, IDOR, DNS rebinding, upload size limits) — B** — [ADR 0183](docs/adr/0183-federation-hub-callback-ssrf-and-ocr-service-document-idor.md); [ADR 0184](docs/adr/0184-archival-service-xxe-hardening.md); [ADR 0229](docs/adr/0229-dns-rebinding-toctou-fix-migration-service-federation-hub-service.md); [ADR 0187](docs/adr/0187-shared-max-upload-size-middleware.md)
- **HTML preview external-subresource blocking — B** — [ADR 0086](docs/adr/0086-html-preview-external-subresource-blocking.md); [ADR 0134](docs/adr/0134-html-preview-hardening-srcset-poster-background-css-url.md)

### Inferences
- A BSI IT-Grundschutz-oriented tender would flag plain-HTTP internal traffic and missing at-rest encryption of the
  document store; both are cheap relative to the rest but currently undocumented as decisions.

### Gaps
- Whether S3 server-side encryption can be enabled per storage target was not found (U; checked storage-service Open Points and ADR grep).

---

## 9. Operations (Docker/Helm/Kubernetes, HA/scaling, backup/restore, monitoring, multi-tenancy, licensing, CVE/SBOM, versioning)

### Takeaway
Docker Compose is the live-verified runtime; a single Helm chart with HPA/PDB/NetworkPolicies exists but was only
linted/templated, never run on a real cluster. Rolling updates, replicas for key services, WAL-based backup/restore,
Prometheus/Grafana sensors, tracing, central logs, alerting, CycloneDX SBOMs, CVE checks (online and air-gapped),
licensing and fleet management are built. No in-instance multi-tenancy (by design: one installation per customer).

### Cited Findings
- **Helm: one chart, values-driven service map, HPA/PDB, existingSecret pattern, vanilla Ingress (no OpenShift Route) — B-env** ("Helm lint and template green"; a real k8s cluster is environment-blocked) — [ADR 0099](docs/adr/0099-helm-single-chart-values-driven-service-map.md); [ADR 0100](docs/adr/0100-helm-secrets-existing-secret-pattern.md); [ADR 0103](docs/adr/0103-helm-ingress-not-openshift-route.md); [PROGRESS.md](PROGRESS.md) (P101 entries); [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)
- **Kubernetes scheduler adapter for plugin orchestration — B** — [ADR 0094](docs/adr/0094-plugin-orchestration-kubernetes-scheduler-adapter.md)
- **Rolling updates (drain + expand/contract), canary per service — BL (Compose)** — [docs/operations/rolling-updates.md](docs/operations/rolling-updates.md); [Konzept.md §12.1 "already actually implemented/verified live"](Konzept.md)
- **HA/scaling: workflow-service replicas, permission-service replicas, event-bus queue groups, service instance replacement/expected replicas — B/BL** (permission-service + 2 replicas used live in P97-S3) — [ADR 0273](docs/adr/0273-workflow-service-replicas.md); [ADR 0265](docs/adr/0265-permission-hot-path-and-replicas.md); [ADR 0264](docs/adr/0264-event-bus-queue-groups.md); [ADR 0241](docs/adr/0241-service-instance-replacement-and-expected-replicas.md); [PROGRESS.md, P97-S3](PROGRESS.md)
- **Storage redundancy (target list, quorum, replication retry, device identity guard) — B** — [ADR 0004](docs/adr/0004-storage-redundancy-scope.md); [ADR 0017](docs/adr/0017-storage-device-identity-guard.md)
- **Backup/restore: `scripts/backup.sh`/`restore.sh`, pg_basebackup + WAL archiving (PITR), deletion reconciliation after restore, automated restore tests (against an isolated scratch environment) — B** — [docs/operations/backup-restore.md](docs/operations/backup-restore.md)
- **Monitoring: sensors, Prometheus/Grafana, alert thresholds/downtime/notification, alert rules as config — B**; CheckMK **D** — [docs/operations/monitoring.md](docs/operations/monitoring.md); [ADR 0245](docs/adr/0245-sensor-alerting-thresholds-downtime-and-notification.md); [ADR 0252](docs/adr/0252-alert-rules-as-config-category-default-package-and-grafana.md)
- **Distributed tracing, central log aggregation, central per-area log levels — B/BL** — [ADR 0250](docs/adr/0250-distributed-tracing.md); [ADR 0251](docs/adr/0251-central-log-aggregation.md); [ADR 0267](docs/adr/0267-central-log-levels.md) (live in P97-S3)
- **Event bus dead letters with replay — B** — [ADR 0270](docs/adr/0270-eventbus-dead-letters.md)
- **Resilience: retry/backoff/failed_permanent across services — B** — [ADR 0077](docs/adr/0077-dms-retry-backoff-jitter-lib.md)–[ADR 0083](docs/adr/0083-admin-ui-processing-failures-visibility.md)
- **Load testing (k6) and Playwright e2e — B** — [PROGRESS.md, Post-Roadmap entries 2026-08-16](PROGRESS.md)
- **Multi-tenancy — D by design:** "no multi-tenant architecture within a single installation"; instead isolated installations + optional fleet management — [Konzept.md §3a](Konzept.md)
- **Fleet management (central provisioning, update orchestration with external gates, per-operator auth, admin view) — B** — [ADR 0037](docs/adr/0037-fleet-management-service-agent-key-and-gateway-public-routes.md); [ADR 0038](docs/adr/0038-fleet-update-orchestration-external-gates-not-remote-control.md); [ADR 0234](docs/adr/0234-fleet-management-service-per-operator-auth-reconfirmed.md); [ADR 0242](docs/adr/0242-admin-ui-fleet-orchestration-and-rollout-lifecycle.md)
- **Licensing: JWT/RS256 licence file, dimensions (users, components, storage, documents), demo mode, key rotation, licensor tool — B** — [ADR 0032](docs/adr/0032-lizenzdatei-signaturverfahren.md); [ADR 0084](docs/adr/0084-fleet-license-key-rotation.md); [ADR 0266](docs/adr/0266-license-tool.md); [Konzept.md §9](Konzept.md)
- **SBOM: CycloneDX 1.6 file in every image, runtime report, inventory — B** — [ADR 0271](docs/adr/0271-software-components-inventory.md)
- **Vulnerability checks (OSV online or imported records for air-gapped) — B; CVE closing as a release — BL** (scan before 654 vulnerabilities/340 fixable → after 327/0 fixable; rest are Debian packages without a fix) — [ADR 0272](docs/adr/0272-vulnerability-checks.md); [ADR 0282](docs/adr/0282-versioning-and-closing-cves.md); [PROGRESS.md, P103-S4](PROGRESS.md)
- **Versioning: SemVer per component + product release, CHANGELOG (Keep a Changelog) — BL** — [ADR 0282](docs/adr/0282-versioning-and-closing-cves.md); [CHANGELOG.md](CHANGELOG.md)
- **Published images / CI pipeline — A:** "publishing images with these tags (no CI pipeline here)" listed as open — [PROGRESS.md, P103-S4 "Open"](PROGRESS.md)
- **Database schema migrations (Alembic) — S only** ("scoping, P94-S4; no code"; services use additive `create_all`) — [ADR 0260](docs/adr/0260-database-schema-migrations-scoping.md); [docs/services/federation-hub-service.md, Open Points](docs/services/federation-hub-service.md)
- **Rust for selected services — S** (Python levers first) — [ADR 0257](docs/adr/0257-rust-migration-scoping.md)
- **Configuration export/import, compare/delta between installations, configuration packages — B** — [ADR 0035](docs/adr/0035-config-service-scope-and-upsert-semantics.md); [ADR 0040](docs/adr/0040-config-compare-field-level-diff-no-cross-installation-fetch.md); [ADR 0058](docs/adr/0058-konfigurationspakete-manifest-realm-roles-and-gateway-import-route-split.md)

### Inferences
- "Kubernetes/OpenShift-ready" can be claimed only as "chart provided, not production-proven"; OpenShift Routes are
  explicitly not used. Missing schema-migration tooling is an operational risk for long-lived customer installations.

### Gaps
- No documented RTO/RPO figures or HA database setup (Postgres replication/Patroni) found (checked backup-restore.md header and ADR titles).

---

## 10. Accessibility, i18n, mobile, AI, long-term preservation, admin UI, CLI

### Takeaway
Targeted accessibility passes (contrast/iconography, gender-neutral text, tagged-PDF warning, PDF/UA tag preservation,
jest-axe harness) and German/English UIs are built, but there is no BITV 2.0/EN 301 549 test report or accessibility
statement; mobile apps and end-user AI are not built; TR-ESOR is scoped and planned (Phase 104); admin UI, CLI and an
AI admin skill are extensive.

### Cited Findings
- **Accessibility pass (badges, gender-neutral texts, tagged-PDF export warning) — B**; ADR 0119 states there was "no prior Barrierefrei/BITV/WCAG mention anywhere in this project's history" before it — [ADR 0119](docs/adr/0119-accessibility-pass-badges-gender-neutral-text-tagged-pdf-warning.md)
- **Audit of five further apps, jest-axe harness, backend gender-neutral errors, PDF/UA tag preservation and multi-document structure-tree merge — B** — [ADR 0135](docs/adr/0135-accessibility-audit-five-frontend-apps.md); [ADR 0137](docs/adr/0137-axe-core-a11y-test-harness.md); [ADR 0138](docs/adr/0138-backend-gendered-error-messages.md); [ADR 0136](docs/adr/0136-pdf-ua-tag-preservation-on-export.md); [ADR 0158](docs/adr/0158-multi-document-struct-tree-merge.md)
- **veraPDF PDF/UA conformance validation — D** ("Do not build the full veraPDF/JVM integration") — [ADR 0236](docs/adr/0236-pdf-ua-conformance-validation-scoping.md)
- **Themes incl. high-contrast; narrow-width patterns for all apps — B** — [ADR 0009](docs/adr/0009-cross-ui-theming-profile-persistence.md); [ADR 0238](docs/adr/0238-narrow-width-patterns-for-all-apps.md)
- **Formal BITV 2.0 / EN 301 549 conformance claim, WCAG level target, accessibility statement — A** (WCAG appears only as individual success-criterion references such as 1.4.1; no "Barrierefreiheitserklärung" in docs) — grep over docs/adr, docs/services
- **i18n: German and English in all six web apps — B** (`de.json`/`en.json` in each app, equal line counts, e.g. user-ui 1072/1072, admin-ui 2154/2154); runtime locale switcher pattern; office-addin follows host locale — [ADR 0007](docs/adr/0007-frontend-i18n-preparation.md) (originally "only German active"); [ADR 0167](docs/adr/0167-locale-switcher-pattern-and-office-addin-host-locale.md); `apps/*/src/i18n/`
- **Native mobile client — A / not chosen:** "a native mobile client and AI features for end users remain open (not chosen on 2026-11-27)"; mobile-specific form layouts deferred — [IMPLEMENTATION_PLAN.md, "Deliberately Not Included in This Plan"](IMPLEMENTATION_PLAN.md); extension point only — [docs/extension-points.md §2](docs/extension-points.md); responsive web down to 390 px is routinely live-checked — [PROGRESS.md, P103 entries](PROGRESS.md)
- **End-user AI features (summaries, chat, classification) — A / not chosen** — [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md); [Konzept.md §12.2](Konzept.md); [docs/extension-points.md §3](docs/extension-points.md)
- **AI-assisted administration (an AI skill `og-doc-admin` with 17 recipes + 6 diagnosis recipes, evaluated) — B** — [ADR 0253](docs/adr/0253-admin-skill-scoping.md); [skills/og-doc-admin/](skills/og-doc-admin/); [docs/guides/admin-assistent.md](docs/guides/admin-assistent.md); [PROGRESS.md, P96-S3](PROGRESS.md)
- **Long-term preservation TR-ESOR (S.4 1.3 to a certified middleware, XAIP, evidence records) — S + P** (Phase 104, three sessions, not started); "OG Doc becomes a conformant application; it doesn't get certified itself"; "No free middleware exists" — [ADR 0279](docs/adr/0279-tr-esor-preservation-scoping.md); [IMPLEMENTATION_PLAN.md, Phase 104](IMPLEMENTATION_PLAN.md); [docs/services/archival-service.md, Open Points](docs/services/archival-service.md)
- **Alternative representations / renditions (PDF/A archive copy, thumbnails, Office→PDF via LibreOffice) — B** — [docs/services/rendering-service.md](docs/services/rendering-service.md); [Konzept.md §2.4](Konzept.md)
- **Admin UI — B:** what can be operated is shown by the skill recipes: users/roles, groups, org units, config packages, object types, alert rules, downtime, four-eyes, mailboxes, retention, workflows, branding export, licence, health, log levels, form letters, storage quotas; diagnosis of permissions, failures, alerts, audit, dead letters, vulnerabilities — [skills/og-doc-admin/recipes/](skills/og-doc-admin/recipes/); [docs/services/admin-ui.md](docs/services/admin-ui.md)
- **Branding/theming config and role-dependent dashboards — B** — [ADR 0202](docs/adr/0202-p69s2-branding-config-and-role-dependent-dashboard.md)
- **CLI `dms` — B** (340 tests at P103-S4; commands include user, retention, batch-scan, mailbox, config, logging, migration, licence, plugin orchestration, deletion register) — [ADR 0198](docs/adr/0198-cli-migration-license-plugin-orchestration-deletion-register-commands.md); [skills/og-doc-admin/references/cli.md](skills/og-doc-admin/references/cli.md); [PROGRESS.md, P103-S4](PROGRESS.md)
- **Diagnostic query/trace console (pglast optional plugin) — B** — [ADR 0031](docs/adr/0031-query-konsole-pglast-plugin.md)

### Inferences
- Accessibility is a likely tender knock-out item in Germany: substantive work exists, but without an independent
  BITV/EN 301 549 test and an accessibility statement it cannot be evidenced in a bid.

### Gaps
- Languages beyond DE/EN: none found.

---

## 11. Standards compliance claims, certifications, and OG Doc's own licence

### Takeaway
OG Doc makes no certification claims (no BSI IT-Grundschutz, C5, ISO 27001, TR-ESOR or TR-RESISCAN certification);
standards it implements are xdomea 4.0.0, XJustiz (one message), XRechnung/ZUGFeRD, CMIS 1.1 (subset), WebDAV, BPMN 2.0,
DMN 1.3, PAdES, PDF/A, CycloneDX. No licence file exists for OG Doc itself; the concept says "Open source: Yes (planned)".

### Cited Findings
- **Certifications — A:** grep for "ISO 27001", "Grundschutz", "BSI C5", "TR-RESISCAN/TR-03138", "ISO 15489/MoReq" over Konzept.md, docs/adr, docs/services, docs/*.md returned no files
- TR-ESOR: OG Doc "doesn't get certified itself; the certification is the middleware product's business" — [ADR 0279](docs/adr/0279-tr-esor-preservation-scoping.md); [PROGRESS.md, P103-S3](PROGRESS.md)
- GoBD is mentioned only in Konzept.md and the audit-retention ADR; GDPR/DSGVO in Konzept, annotations and pseudonymisation ADRs — [ADR 0274](docs/adr/0274-audit-trail-retention-and-offloading.md); [ADR 0156](docs/adr/0156-attribute-pseudonymization-reversible-vault.md)
- **OG Doc licence — U/absent:** no `LICENSE` file at repo root or in services/apps (only `libs/dms-showcase/LICENSE`, MIT, for a vendored illustration library); no `license` field found in pyproject/package.json of services/apps; Konzept §12.1 comparison row "Open source: Yes (planned)" — [Konzept.md §12.1](Konzept.md); `libs/dms-showcase/LICENSE`
- Dependency licence decisions recorded: SpiffWorkflow LGPLv3 accepted, bpmn.io watermark licence accepted, pglast (GPL-3.0) kept as optional plugin, KDBX optional — [ADR 0018](docs/adr/0018-spiffworkflow-lgpl-license.md); [ADR 0021](docs/adr/0021-bpmn-io-license-watermark.md); [ADR 0031](docs/adr/0031-query-konsole-pglast-plugin.md); [ADR 0029](docs/adr/0029-aussonderung-xdomea-eigenimplementierung-kdbx-plugin.md)
- The project already ran an eGov gap analysis against a commercial eGov add-on's release notes (Phase 31); all 12 gaps found then (drafts, classification, redaction, deletion reasons, records quarantine, multi-inbox, org grants, output stamping, hand folders, supervisor view, accessibility, xdomea/XJustiz bidirectional) are now built per the ADRs cited above — [docs/egov-feature-gap-analysis.md](docs/egov-feature-gap-analysis.md)

### Inferences
- Public-sector tenders that favour or require open source (e.g. OpenCoDE publication, EUPL/AGPL) cannot be answered
  until a licence is chosen and declared; this is a decision, not engineering work.

### Gaps
- No statement found on support/SLA model, training material or hosting offering (checked README, Konzept headings).

---

## 12. Capabilities a mature commercial DMS typically has that OG Doc may lack (from external reference input)

### Takeaway
The external reference input (a commercial e-file product's container deployment and code graph) shows dedicated
components for an XTA connector, a SAP ILM/ArchiveLink connector, a rendition server, a monitoring console, a
process-automation modeler, CMIS and WebDAV connectors, an eGov installer and an XJustiz 3.3.1 model, plus code for
Outlook integration, third-party capture integration, directory-scan import and a GraphQL adapter; of these OG Doc
lacks XTA, SAP/ERP, Outlook, capture/hot-folder intake and GraphQL.

### Cited Findings
- External reference input lists container components: administrator, application layer (+ web), CMIS connector, console, eGov installer, SAP ILM connector, monitoring console, process automation modeler, rendition server, storage layer, WebDAV connector, XTA connector — external reference input (component docs)
- External reference input code graph contains modules for XTA (incl. certificate management endpoint), SAP proxy / SAP ILM, an XJustiz 3.3.1 model, MS Outlook detection, third-party capture-software detection, directory ("ArcDir") scanning import, a crawler plugin API, a GraphQL adapter, and a mobile-process class — external reference input (graph query results "e-file eGov module features xdomea XTA", "mobile app offline AI assistant", "capture scanning email archiving Outlook SAP")
- Mapping to OG Doc:
  - XTA connector → OG Doc **A** (§7)
  - SAP ILM/ArchiveLink → OG Doc **D/open** (§7)
  - Outlook integration → OG Doc **A** (Word-only add-in, §6)
  - Capture-software integration / directory-scan import → OG Doc **A** (§4, ADR 0281 out-of-scope note)
  - GraphQL API → OG Doc **A** (grep "GraphQL" in docs/services, docs/adr: no hits)
  - Mobile → OG Doc **A** (§10)
  - Rendition server, monitoring console, process modeler, CMIS, WebDAV, eGov installer (config package) → OG Doc has equivalents (rendering-service, monitoring-service + admin-ui sensors, process-designer, cmis/webdav connectors, `packages/egov`)
- Konzept §12.1/12.2 (own earlier market comparison against two named commercial products) already lists as OG Doc gaps: prebuilt ERP connectors, native mobile clients, AI functions — [Konzept.md §12.2](Konzept.md)

### Inferences
- The highest-weight structural gaps for German e-file tenders, combining this inventory with the external reference
  input, are likely: QES/QTSP connection, XTA/OSCI/FIM-OZG intake, TR-ESOR (planned), formal BITV evidence,
  certifications/operating evidence (BSI), Outlook/Excel integration, SAP/ERP connectors, mobile access, and an
  open-source licence declaration. Their actual weight must come from the tender research in the sibling notes.

### Gaps
- The external graph is code-level and very noisy (287k nodes); whether the reference product ships end-user AI
  features could not be established from it (query returned only generic nodes).
- Graph queries against the external reference input required raising the graphify size cap (graph file ~766 MB).
