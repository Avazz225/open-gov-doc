#!/usr/bin/env python3
"""OG Doc's published API contract (P105-S29, ADR 0287 Decision 2).

    uv run python scripts/api-contract.py build   # writes docs/api/og-doc-api.json
    uv run python scripts/api-contract.py check   # exit 1: stale file or a breaking change

The contract is built offline from the services' FastAPI apps: every
operation marked `openapi_extra=PUBLIC` or `BETA` (dms_common.api_contract),
merged as the gateway serves it at `GET /api/openapi.json`. Only services
that mark something are imported.

`check` fails when the committed contract differs from the code, or when a
public operation changed incompatibly against the last released contract
(`docs/api/releases/og-doc-api-<version>.json`, written by
`scripts/versions.py release`). Run in the workspace environment (`uv run`)."""

from __future__ import annotations

import importlib
import json
import logging
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "docs" / "api" / "og-doc-api.json"
RELEASES = ROOT / "docs" / "api" / "releases"
_MARK = re.compile(r"openapi_extra=(PUBLIC|BETA|deprecated\()")


def _marked_services() -> list[tuple[str, str]]:
    found = []
    for main in sorted(ROOT.glob("services/*/src/*/main.py")):
        if _MARK.search(main.read_text(encoding="utf-8")):
            found.append((main.parents[2].name, main.parent.name))
    return found


def _product_version() -> str:
    return (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def build_contract() -> dict:
    from dms_common.api_contract import merge

    # Importing a service's main module reads its settings; nothing connects
    # before the lifespan runs. Keep their startup logging quiet.
    logging.disable(logging.WARNING)
    os.environ.setdefault("DMS_LOG_LEVEL", "WARNING")
    specs = {}
    for service, package in _marked_services():
        module = importlib.import_module(f"{package}.main")
        specs[service] = module.app.openapi()
    return merge(specs, version=_product_version())


def _dump(contract: dict) -> str:
    return json.dumps(contract, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def _latest_release() -> Path | None:
    def key(path: Path) -> tuple[int, ...]:
        match = re.search(r"og-doc-api-(\d+)\.(\d+)\.(\d+)\.json$", path.name)
        return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)

    released = sorted(RELEASES.glob("og-doc-api-*.json"), key=key)
    return released[-1] if released else None


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else "check"
    contract = build_contract()
    operations = sum(len(item) for item in contract["paths"].values())
    if command == "build":
        CONTRACT.parent.mkdir(parents=True, exist_ok=True)
        CONTRACT.write_text(_dump(contract), encoding="utf-8")
        print(f"geschrieben: {CONTRACT.relative_to(ROOT)} ({operations} Operationen)")
        return 0
    if command != "check":
        print(__doc__)
        return 2
    from dms_common.api_contract import breaking_changes

    problems: list[str] = []
    if not CONTRACT.exists() or CONTRACT.read_text(encoding="utf-8") != _dump(contract):
        problems.append(
            f"{CONTRACT.relative_to(ROOT)} ist veraltet - "
            "`uv run python scripts/api-contract.py build` ausführen"
        )
    baseline = _latest_release()
    if baseline is not None:
        old = json.loads(baseline.read_text(encoding="utf-8"))
        for problem in breaking_changes(old, contract):
            problems.append(f"inkompatibel zu {baseline.name}: {problem}")
    for problem in problems:
        print(problem, file=sys.stderr)
    status = "ohne Release-Vergleich" if baseline is None else f"gegen {baseline.name}"
    print(
        f"API-Vertrag: {operations} Operationen, {status}: "
        + ("in Ordnung" if not problems else f"{len(problems)} Probleme")
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
