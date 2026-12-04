"""`python -m fleet_management_service.migrate [--status] [--require-complete]` - the schema
migrations as a one-off command, e.g. in a Helm pre-upgrade Job (ADR 0260)."""

from dms_db_base import build_engine
from dms_db_base.migrate_cli import main

from fleet_management_service.migrations import build_runner
from fleet_management_service.settings import Settings

if __name__ == "__main__":
    main(lambda: build_runner(build_engine(Settings().postgres_dsn)))
