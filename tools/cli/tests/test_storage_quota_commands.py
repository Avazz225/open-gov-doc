"""`dms storage-quotas …` (P102-S7, ADR 0278)."""

import json

import httpx
import pytest
import typer
from dms_cli.commands.storage_quotas import format_size, parse_size
from dms_cli.main import app

BASE = "/api/document-service"
GB = 1024**3
QUOTA = {
    "folder_id": "a1",
    "label": "Bauamt",
    "limit_bytes": 10 * GB,
    "warn_percent": 80,
    "used_bytes": int(8.5 * GB),
    "percent": 85.0,
    "level": 1,
    "computed_at": None,
    "updated_at": "2026-11-29T10:00:00Z",
}


class Recorder:
    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        key = f"{request.method} {request.url.path}"
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        status, payload = self.routes.get(key, (404, {"detail": f"no route {key}"}))
        return httpx.Response(status, json=payload) if payload is not None else httpx.Response(204)


def test_sizes():
    assert parse_size("10GB") == 10 * GB
    assert parse_size("2,5 gb") == int(2.5 * GB)
    assert parse_size("500MB") == 500 * 1024**2
    assert parse_size("3") == 3 * GB
    for bad in ("zehn", "0GB", "5 PB"):
        with pytest.raises(typer.BadParameter):
            parse_size(bad)
    assert format_size(int(8.5 * GB)) == "8,5 GB" and format_size(10 * GB) == "10 GB"


def test_list_set_remove(cli_home, runner, logged_in, mock_transport_factory):
    recorder = Recorder(
        {
            f"GET {BASE}/storage-quotas": (200, [QUOTA]),
            f"GET {BASE}/storage-quotas/areas": (
                200,
                [
                    {"folder_id": "a1", "name": "Bauamt", "quota": QUOTA},
                    {"folder_id": "a2", "name": "Recht", "quota": None},
                ],
            ),
            f"PUT {BASE}/storage-quotas/a2": (200, {**QUOTA, "folder_id": "a2", "label": "Recht"}),
            f"DELETE {BASE}/storage-quotas/a1": (204, None),
        }
    )
    mock_transport_factory(recorder)
    listed = runner.invoke(app, ["storage-quotas", "list"])
    assert listed.exit_code == 0, listed.output
    assert (
        "Bauamt" in listed.output and "8,5 GB" in listed.output and "Warnschwelle" in listed.output
    )
    every = runner.invoke(app, ["storage-quotas", "list", "--all"])
    assert "Recht" in every.output

    done = runner.invoke(app, ["storage-quotas", "set", "a2", "2,5GB", "--warn", "90"])
    assert done.exit_code == 0, done.output
    assert recorder.calls[-1][2] == {"limit_bytes": int(2.5 * GB), "warn_percent": 90}
    assert "Recht: 8,5 GB von 10 GB belegt" in done.output

    assert runner.invoke(app, ["storage-quotas", "set", "a2", "5GB", "--warn", "30"]).exit_code != 0
    assert "entfernt" in runner.invoke(app, ["storage-quotas", "remove", "a1"]).output
