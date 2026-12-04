"""`python -m mail_connector.migrate [--status] [--require-complete]` - the schema
migrations as a one-off command, e.g. in a Helm pre-upgrade Job (ADR 0260)."""

from dms_db_base import build_engine
from dms_db_base.migrate_cli import main
from mail_connector.migrations import build_runner
from mail_connector.settings import Settings

if __name__ == "__main__":
    main(lambda: build_runner(build_engine(Settings().postgres_dsn)))
