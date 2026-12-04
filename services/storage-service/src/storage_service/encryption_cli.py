"""`python -m storage_service.encryption_cli status|process|rewrap` - the envelope
encryption's operator commands (P105-S58, ADR 0289 Decision 3), run where
the service runs (e.g. `kubectl exec deploy/<release>-dms-storage-service --
/app/.venv/bin/python -m storage_service.encryption_cli rewrap`), with the
service's own configuration and master keys - like `migrate`, an operator
step next to the HTTP endpoints (`GET /encryption/status`, `POST
/encryption/rewrap` behind `admin.storage`).

    status                 copies per master key and target, keys missing
                           or unused, progress
    process [--target ID]  bring every copy to the current master key:
                           encrypt plaintext copies (stored before
                           encryption was on, P105-S59) and rotate the rest
    rewrap                 the rotation alone (no plaintext)
    [--batch N]            copies per batch (default 200)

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


async def _run(command: str, batch: int, target: str | None = None) -> tuple[dict, int]:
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
            # Without a time budget: until nothing is left behind the cursor.
            report = await rotation.process(
                session,
                backends=backends,
                provider=provider,
                lock_target_ids=lock_target_ids,
                batch=batch,
                max_seconds=float("inf"),
                target=target,
                include_plaintext=command == "process",
                session_factory=factory,
                concurrency=settings.encryption_concurrency,
            )
            report["status"] = await rotation.status(session, provider=provider)
            failed = report["failed"]
            return report, 1 if failed else 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m storage_service.encryption_cli")
    parser.add_argument("command", choices=["status", "process", "rewrap"])
    parser.add_argument("--batch", type=int, default=200)
    parser.add_argument("--target", default=None, help="only this target")
    args = parser.parse_args(argv)
    report, code = asyncio.run(_run(args.command, max(1, args.batch), args.target))
    print(json.dumps(report, indent=2, default=str))
    sys.exit(code)


if __name__ == "__main__":
    main()
