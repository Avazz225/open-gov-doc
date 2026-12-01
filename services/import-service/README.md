# import-service

Migration from legacy systems (P105, [ADR 0283](../../docs/adr/0283-third-party-migration-import-service-scoping.md)):
file shares, ZIPs and local directories, with or without a `manifest.csv`/`manifest.json`, loaded below a
target folder with provenance, an item ledger (resume) and a reconciliation report. Since P105-S3:
saved mappings (principals, rights, types, attributes), discardable test runs, four-eyes for production
and delta runs.

- Documentation: [docs/services/import-service.md](../../docs/services/import-service.md)
- Tests: `scripts/run-tests.sh import-service` (never a bare `uv run pytest`: it would use the live
  database)
- CLI: `dms import …`
