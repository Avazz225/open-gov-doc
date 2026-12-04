"""`dms storage-encryption …` (P105-S59, ADR 0289 Decision 3)."""

import httpx
from dms_cli.main import app

BASE = "/api/storage-service"
STATUS = {
    "enabled": True,
    "current_key": "2026-12",
    "configured_keys": ["2026-06", "2026-12"],
    "targets": [
        {"target": "primary-s3", "role": "regular", "total": 10, "current": 7, "older": 1,
         "plaintext": 2, "percent": 70.0},
        {"target": "archive", "role": "archive", "total": 4, "current": 4, "older": 0,
         "plaintext": 0, "percent": 100.0},
    ],
    "plaintext": 2,
    "to_rewrap": 1,
    "percent": 78.6,
    "missing_keys": ["2025-01"],
    "unused_keys": [],
}  # fmt: skip


def test_status_and_run(cli_home, runner, logged_in, mock_transport_factory):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path == f"{BASE}/encryption/status":
            return httpx.Response(200, json=STATUS)
        return httpx.Response(
            200,
            json={"encrypted": 2, "rewrapped": 1, "recorded": 0, "failed": 1, "seconds": 1.25,
                  "more": True, "errors": [{"backend_id": "primary-s3", "object_key": "k",
                                            "error": "plaintext copy doesn't match"}]},
        )  # fmt: skip

    mock_transport_factory(handler)
    status = runner.invoke(app, ["storage-encryption", "status"])
    assert status.exit_code == 0, status.output
    assert "Hauptschlüssel: 2026-12 - 78,6 %" in status.output
    assert "Archiv" in status.output and "70 %" in status.output
    assert "2025-01" in status.output  # missing key warned about

    run = runner.invoke(
        app, ["storage-encryption", "run", "--target", "primary-s3", "--limit", "50"]
    )
    assert run.exit_code == 1  # a copy failed
    assert "2 verschlüsselt, 1 umgeschlüsselt" in run.output and "erneut ausführen" in run.output
    assert seen[-1][2] == {"limit": "50", "max_seconds": "240", "target": "primary-s3"}
