"""The one-off migration command of a service (P105-S54, ADR 0260):

    python -m <service>.migrate            # apply what's missing
    python -m <service>.migrate --status   # only show applied/pending

A service's `migrate.py` builds its runner and hands it here:

    from dms_db_base.migrate_cli import main
    from document_service.migrations import build_runner

    if __name__ == "__main__":
        main(build_runner)

Prints a JSON report. Exit code 0 when done, 1 when a step failed, 2 when a
table lock couldn't be had (a long transaction - try again later), 3 with
`--require-complete` while contract steps are still pending.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Callable

from dms_db_base.migrations import MigrationError, MigrationLockTimeout, MigrationRunner


async def _run(build: Callable[[], MigrationRunner], status_only: bool) -> tuple[dict, int]:
    runner = build()
    try:
        if status_only:
            return await runner.status(), 0
        report = await runner.run()
        return report.as_dict(), 0
    except MigrationLockTimeout as exc:
        return {"schema": runner.schema, "error": str(exc)}, 2
    except MigrationError as exc:
        return {"schema": runner.schema, "error": str(exc)}, 1
    finally:
        await runner.engine.dispose()


def main(build: Callable[[], MigrationRunner], argv: list[str] | None = None) -> None:
    # P106-S1: a migration step may run longer than a request's statement
    # limit; the engine is built inside `build`, after this.
    os.environ["DMS_DB_COMMAND_TIMEOUT_SECONDS"] = "0"
    parser = argparse.ArgumentParser(description="Schema migrations of this service (ADR 0260)")
    parser.add_argument("--status", action="store_true", help="only show what is applied")
    parser.add_argument(
        "--require-complete",
        action="store_true",
        help="fail (exit 3) while contract steps are pending",
    )
    args = parser.parse_args(argv)
    result, code = asyncio.run(_run(build, args.status))
    print(json.dumps(result, ensure_ascii=False))
    if code == 0 and args.require_complete and result.get("pending_contract"):
        code = 3
    sys.exit(code)
