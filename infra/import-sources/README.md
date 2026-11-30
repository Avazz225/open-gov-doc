# Import sources (development)

Mounted read-only into `import-service` at `/srv/import` (P105-S2,
[ADR 0283](../../docs/adr/0283-third-party-migration-import-service-scoping.md)).
A run with `source_kind: "path"` names a directory below `/srv/import`.

Put a legacy file share (or a copy of one) into a subdirectory here, or point
`IMPORT_SOURCES_DIR` in `.env` at another directory. Nothing in this folder is
committed except this file.
