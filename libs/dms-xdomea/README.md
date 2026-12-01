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
