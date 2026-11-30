"""`dms preservation …` (P104-S2, ADR 0279)."""

import json

import httpx
from dms_cli.main import app

BASE = "/api/archival-service/preservation"
RECORD = {
    "id": "r1",
    "document_id": "doc-1",
    "version_number": 2,
    "state": "submitted",
    "trigger": "manual",
    "aoid": "AOID-1",
    "attempts": 1,
    "error_message": None,
}


def test_set_sends_only_the_given_fields_and_reads_the_key_from_a_file(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, json.loads(request.content or b"null")))
        return httpx.Response(200, json={"enabled": True, "has_client_key": True})

    mock_transport_factory(handler)
    key = tmp_path / "client.key"
    key.write_text("-----BEGIN PRIVATE KEY-----\nX\n-----END PRIVATE KEY-----\n", encoding="utf-8")
    result = runner.invoke(
        app,
        [
            "preservation",
            "set",
            "--enabled",
            "--endpoint",
            "https://tr-esor.test/s4",
            "--client-key",
            str(key),
            "--max-inline-mb",
            "50",
        ],
    )
    assert result.exit_code == 0, result.output
    method, path, body = calls[0]
    assert (method, path) == ("PUT", f"{BASE}/config")
    assert body == {
        "enabled": True,
        "endpoint_url": "https://tr-esor.test/s4",
        "client_key_pem": key.read_text(encoding="utf-8"),
        "max_inline_bytes": 50 * 1024 * 1024,
    }
    assert "PRIVATE" not in result.output

    nothing = runner.invoke(app, ["preservation", "set"])
    assert nothing.exit_code == 2


def test_test_reports_profiles_and_fails_on_a_bad_connection(
    cli_home, runner, logged_in, mock_transport_factory
):
    answers = iter(
        [
            {
                "ok": True,
                "message": "Verbunden - 1 Profil(e)",
                "profiles": [{"identifier": "urn:p"}],
            },
            {"ok": False, "message": "RetrieveInfo: Middleware nicht erreichbar", "profiles": []},
        ]
    )
    mock_transport_factory(lambda request: httpx.Response(200, json=next(answers)))
    ok = runner.invoke(app, ["preservation", "test"])
    assert ok.exit_code == 0 and "Profil urn:p" in ok.output
    bad = runner.invoke(app, ["preservation", "test"])
    assert bad.exit_code == 1 and "nicht erreichbar" in bad.output


def test_submit_records_and_retry(cli_home, runner, logged_in, mock_transport_factory):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/submit"):
            body = json.loads(request.content)
            failed = body.get("version_number") == 9
            return httpx.Response(
                200, json={**RECORD, "state": "failed" if failed else "submitted"}
            )
        if request.url.path.endswith("/retry"):
            return httpx.Response(200, json=RECORD)
        return httpx.Response(200, json=[RECORD])

    mock_transport_factory(handler)
    submitted = runner.invoke(app, ["preservation", "submit", "doc-1", "--version", "2"])
    assert submitted.exit_code == 0, submitted.output
    failed = runner.invoke(app, ["preservation", "submit", "doc-1", "--version", "9"])
    assert failed.exit_code == 1

    listed = runner.invoke(app, ["preservation", "records", "--state", "submitted"])
    assert listed.exit_code == 0 and "AOID-1" in listed.output
    assert calls[2][2] == {"state": "submitted"}

    retried = runner.invoke(app, ["preservation", "retry", "r1"])
    assert retried.exit_code == 0
    assert calls[3][:2] == ("POST", f"{BASE}/records/r1/retry")


def test_check_evidence_and_restore(cli_home, runner, logged_in, mock_transport_factory, tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/check"):
            ok = "r1" in path
            return httpx.Response(
                200,
                json={**RECORD, "last_verify_ok": ok, "evidence_message": "Prüfsumme weicht ab"},
            )
        if path.endswith("/evidence"):
            return httpx.Response(200, content=b"\x30\x80ers")
        return httpx.Response(
            200,
            json={
                "document_id": "doc-1",
                "version_number": 2,
                "restored_bytes": 3,
                "sha256": "ab",
                "rehydrated": False,
            },
        )

    mock_transport_factory(handler)
    good = runner.invoke(app, ["preservation", "check", "r1"])
    assert good.exit_code == 0 and good.output.startswith("gültig")
    bad = runner.invoke(app, ["preservation", "check", "r2"])
    assert bad.exit_code == 1 and "NICHT bestanden" in bad.output

    target = tmp_path / "nachweis.ers"
    saved = runner.invoke(app, ["preservation", "evidence", "r1", "--out", str(target)])
    assert saved.exit_code == 0 and target.read_bytes() == b"\x30\x80ers"

    restored = runner.invoke(app, ["preservation", "restore", "r1"])
    assert restored.exit_code == 0 and "restored_bytes" in restored.output
