"""`python -m storage_service.encryption_cli status|rewrap` - the envelope
encryption's operator commands (P105-S58, ADR 0289 Decision 3), run where
the service runs (e.g. `kubectl exec deploy/<release>-dms-storage-service --
/app/.venv/bin/python -m storage_service.encryption_cli rewrap`), with the
service's own configuration and master keys - like `migrate`, an operator
step next to the HTTP endpoints (`GET /encryption/status`, `POST
/encryption/rewrap` behind `admin.storage`).

    status              copies per master key, keys missing or unused
    rewrap [--batch N]  wrap every copy's data key with the current master
                        key, batch by batch until none is left

Prints JSON. Exit code 0 when done, 1 when copies failed (see `errors`), 2
without a current master key.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from dms_db_base import build_engine, make_session_factory

from storage_service import encryption, repository, rotation
from storage_service.backends import build_backends
from storage_service.settings import Settings


async def _run(command: str, batch: int) -> tuple[dict, int]:
    settings = Settings()
    provider = encryption.StaticKeyProvider.from_settings(
        settings.encryption_keys, settings.encryption_keys_file, settings.encryption_current_key
    )
    engine = build_engine(settings.postgres_dsn)
    factory = make_session_factory(engine)
    try:
        async with factory() as session:
            if command == "status":
                return await rotation.status(session, provider=provider), 0
            if not provider.current_key_id:
                return {"error": "no current master key configured"}, 2
            # Object Lock targets as the service computes them (with the
            # stored per-target overrides).
            from storage_service.main import _compute_target_state

            overrides = {o.target_id: o for o in await repository.list_target_overrides(session)}
            lock_target_ids = _compute_target_state(settings.targets, overrides)[3]
            backends = {
                target_id: encryption.EncryptingBackend(backend, provider)
                for target_id, backend in build_backends(settings).items()
            }
            total, failed, errors = 0, 0, []
            after = None
            while True:
                result = await rotation.rewrap_pending(
                    session,
                    backends=backends,
                    provider=provider,
                    lock_target_ids=lock_target_ids,
                    limit=batch,
                    after=after,
                )
                total += result["rewrapped"]
                failed += result["failed"]
                errors.extend(result["errors"])
                # Each copy once per run: a failed one stays in the list for
                # the next run, behind the cursor for this one.
                if not result["more"]:
                    break
                after = tuple(result["last"])
            report = {
                "current_key": provider.current_key_id,
                "rewrapped": total,
                "failed": failed,
                "errors": errors[:20],
                "status": await rotation.status(session, provider=provider),
            }
            return report, 1 if failed else 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m storage_service.encryption_cli")
    parser.add_argument("command", choices=["status", "rewrap"])
    parser.add_argument("--batch", type=int, default=200)
    args = parser.parse_args(argv)
    report, code = asyncio.run(_run(args.command, max(1, args.batch)))
    print(json.dumps(report, indent=2, default=str))
    sys.exit(code)


if __name__ == "__main__":
    main()
