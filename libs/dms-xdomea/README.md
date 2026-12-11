# dms-xdomea

xdomea for OG Doc (P105-S4, [ADR 0283](../../docs/adr/0283-third-party-migration-import-service-scoping.md)),
shared by archival-service (export, single-package import) and import-service (bulk migration).

- `schema`: the official schemas of xdomea 3.0.0, 3.1.0 and 4.0.0, vendored unmodified under
  `src/dms_xdomea/schemas/<version>/` (the Abgabe and Aussonderung families with their dependencies);
  `validate()` picks the schema from the message's namespace; XML is parsed without entities or network.
- `reader`: `read_message()` returns the record tree - Akte, Teilakte, Vorgang, Teilvorgang, Dokument
  (with `DokumentMitSchriftstueck` pages and attachments) - with metadata and every version's files.
- `package`: finds the message in a ZIP or directory and resolves a `Dateiname` (next to the message or
  in `dokumente/`).

Sources of the schemas: 4.0.0 from `schema.kdo.de` (see `schemas/4.0.0/README.md`), 3.0.0 and 3.1.0
from the KoSIT XRepository (`urn:xoev-de:xdomea:kosit:standard:xdomea_<version>`, XML-Schemata ZIP),
plus `xoev-code.xsd`.

Tests: `cd libs/dms-xdomea && uv run pytest`.

## Medium and Standort (P108-S6b, ADR 0292)

- `Sgo.medium` (`electronic`, `hybrid`, `paper`) becomes `Medium` in `AllgemeineMetadaten` (3.1.0 and
  4.0.0); `Sgo.standort` becomes the Akte's `Standort`. The reader returns `Record.medium` and
  `Record.standort` (also kept as the field `Standort`).
- A `Dokument` may carry no `Version` (a paper item).
- `dms_xdomea.paper`: `file_medium`, `apply_media` (containers' medium and the Akte's `Standort` from the
  paper items' locations), `split_standort`.

## Aktenplaneinheit (P109-S6, ADR 0293)

- `Sgo.aktenplaneinheit` `(Kennzeichen, Inhaltsangabe)` becomes `Aktenplaneinheit` in
  `AllgemeineMetadaten`, after `Medium` (3.1.0 and 4.0.0); the reader fills
  `Record.aktenplaneinheit`.
- Test: `test_the_aktenplan_unit_travels_with_the_file` (both versions, 0503 and 0401, schema-valid).

## Aktenplan 0301/0302 (P109-S6b, ADR 0293 Decision 6)

- `aktenplan.aktenplan(envelope, plan)` builds `Aktenplan.Aktenplan.0301` (nested `Einheit`s, asking
  for a receipt).
- `aktenplan.empfang_bestaetigen(envelope)` builds the receipt 0302, sharing the process id.
- `aktenplan.read_aktenplan(xml)` validates and reads a 0301: the plan, sender, process id and whether a
  receipt is wanted.
- **Mandatory fields:**
  - Aussonderungsart and retention are mandatory per unit. A unit without them takes its parent's.
  - A top unit without any goes out with B and 0 years, because `Unbefristet` is fixed at 1.
  - 0 years reads back as no retention.
- The schema family `aktenplan` covers 3.1.0 and 4.0.0, and the conformity matrix lists 0301 and 0302
  as product.
- Test: `test_aktenplan.py` (5).
