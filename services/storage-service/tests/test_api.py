import hashlib
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from storage_service.backends.local_backend import LocalFilesystemBackend
from storage_service.main import app, settings
from storage_service.settings import BackendTargetConfig

# Muss mit conftest.py::STORAGE_ADMIN_PRINCIPAL_ID übereinstimmen (dort per
# `_grant_storage_permission`-Fixture berechtigt) - kein Cross-File-Import
# von Test-Konstanten, gleiche Projektkonvention wie andernorts. Since
# Phase 59 Session 2 (ADR 0179): deliberately a real trusted-caller
# identity (`"document-service"`), see conftest.py's own comment.
STORAGE_ADMIN_PRINCIPAL_ID = "document-service"


def _extract_metric_value(exposition_text: str, metric_name: str) -> float:
    """Reads an unlabeled metric's value out of Prometheus exposition text -
    `metric_name value` on its own line, no `{...}` label suffix. Same
    helper as document-service's own test_api.py."""
    match = re.search(rf"^{re.escape(metric_name)} (\S+)$", exposition_text, re.MULTILINE)
    assert match is not None, f"{metric_name!r} not found in exposition text"
    return float(match.group(1))


@pytest.fixture
def client():
    """`permission_client` stays UNMOCKED (a real call against the running
    permission-service) - the `TestClient` therefore carries a
    `X-DMS-Principal` header by default (RBAC since Post-Roadmap Phase 38
    Session 3). Individual tests can override the header via
    `headers={"X-DMS-Principal": ""}`/a random identity to exercise the
    negative cases, same pattern as other services."""
    with TestClient(app, headers={"X-DMS-Principal": STORAGE_ADMIN_PRINCIPAL_ID}) as c:
        yield c


@pytest.fixture
def governance_client(client):
    """Schaltet das einzige konfigurierte Testziel ("local") nachträglich auf
    `object_lock_mode="governance"` um (5.1/5.2a, seit P7-S1) - der
    `LocalFilesystemBackend` kennt technisch kein echtes Object Lock, das
    genügt aber, um den reinen Anwendungsschicht-Guard (`retention_guard.py`)
    isoliert von einer echten S3-Anbindung zu testen (die läuft gegen
    MinIO in test_s3_backend.py)."""
    original = app.state.target_configs
    app.state.target_configs = [
        BackendTargetConfig(
            id=t.id, type=t.type, base_path=t.base_path, object_lock_mode="governance"
        )
        for t in original
    ]
    yield client
    app.state.target_configs = original


def _key() -> str:
    return f"test-{uuid.uuid4().hex[:8]}/file.txt"


@pytest.fixture
def archive_client(client, tmp_path):
    """Aussonderung (5.6, seit P7-S3): ergänzt nachträglich ein echtes
    zweites, mit `role="archive"` markiertes Ziel um den vollen API-Pfad zu
    testen - gleiches Nachträglich-Mutieren-Muster wie `governance_client`
    oben, da `DMS_TARGETS` global über die gesamte Testsuite fest via
    conftest.py gesetzt ist (nur ein `local`-Ziel)."""
    original_backends = app.state.backends
    original_archive_targets = app.state.archive_targets
    archive_backend = LocalFilesystemBackend(str(tmp_path / "archive"))
    app.state.backends = {**original_backends, "archive": archive_backend}
    app.state.archive_targets = ["archive"]
    yield client
    app.state.backends = original_backends
    app.state.archive_targets = original_archive_targets


@pytest.fixture
def second_target_client(client, tmp_path):
    """Decommissioning (Phase 40 Session 1) needs a real SECOND target -
    the sole test target ("local") can never be decommissioned by itself
    (would violate the "at least one regular target" check, same as
    `role="archive"`, see `test_put_target_config_rejects_leaving_zero_
    regular_targets`). Unlike `archive_client`'s pure `app.state`
    mutation, `PUT /guard-status/{id}/config` also checks `target_id`
    against `settings.targets` (the 404 gate in `put_target_config`), so
    this fixture mutates that too - otherwise every `PUT .../second/
    config` call in the tests below would 404 before ever reaching the
    decommission logic under test."""
    original_settings_targets = settings.targets
    original_backends = app.state.backends
    original_targets = app.state.targets
    original_target_configs = app.state.target_configs
    second_path = tmp_path / "second"
    second_config = BackendTargetConfig(id="second", type="local", base_path=str(second_path))
    settings.targets = [*original_settings_targets, second_config]
    app.state.backends = {**original_backends, "second": LocalFilesystemBackend(str(second_path))}
    app.state.targets = [*original_targets, "second"]
    app.state.target_configs = [*original_target_configs, second_config]
    yield client
    client.put(
        "/guard-status/second/config",
        json={"object_lock_mode": None, "role": None, "decommissioned": False},
    )
    settings.targets = original_settings_targets
    app.state.backends = original_backends
    app.state.targets = original_targets
    app.state.target_configs = original_target_configs


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["primary_target"] == "local"
    assert body["targets"] == ["local"]


def test_upload_download_roundtrip(client):
    key = _key()
    content = b"hello world"

    upload = client.put(f"/objects/{key}", content=content, headers={"content-type": "text/plain"})
    assert upload.status_code == 201
    assert upload.json()["checksum_sha256"] == hashlib.sha256(content).hexdigest()
    assert upload.json()["size_bytes"] == len(content)

    download = client.get(f"/objects/{key}")
    assert download.status_code == 200
    assert download.content == content
    assert download.headers["content-type"].startswith("text/plain")


# --- Object-CRUD caller-identity gate (Phase 59 Session 2, ADR 0179) ------


def test_upload_object_without_trusted_caller_is_403(client):
    response = client.put(
        f"/objects/{_key()}", content=b"x", headers={"X-DMS-Principal": "some-random-user"}
    )
    assert response.status_code == 403


def test_upload_object_without_principal_header_is_403(client):
    response = client.put(f"/objects/{_key()}", content=b"x", headers={"X-DMS-Principal": ""})
    assert response.status_code == 403


def test_download_object_without_trusted_caller_is_403(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"x")
    response = client.get(f"/objects/{key}", headers={"X-DMS-Principal": "some-random-user"})
    assert response.status_code == 403


def test_delete_object_without_trusted_caller_is_403(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"x")
    response = client.delete(f"/objects/{key}", headers={"X-DMS-Principal": "some-random-user"})
    assert response.status_code == 403


def test_get_object_metadata_without_trusted_caller_is_403(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"x")
    response = client.get(
        f"/object-metadata/{key}", headers={"X-DMS-Principal": "some-random-user"}
    )
    assert response.status_code == 403


def test_object_endpoints_accept_every_documented_trusted_caller(client):
    """Regression proof that the allowlist itself is correct, not just that
    SOME identity works - each of the six real internal callers this
    session wired a fixed `X-DMS-Principal` header into must independently
    pass the gate."""
    for caller in (
        "document-service",
        "archival-service",
        "rendering-service",
        "ocr-service",
        "virus-scan-service",
        "mail-connector",
    ):
        response = client.put(
            f"/objects/{_key()}", content=b"x", headers={"X-DMS-Principal": caller}
        )
        assert response.status_code == 201, f"caller {caller!r} was unexpectedly rejected"


def test_storage_usage_without_trusted_caller_is_403(client):
    # P66-S1: `GET /storage/usage` previously had no `_require_storage_caller`
    # gate at all, unlike every other endpoint in this module.
    response = client.get("/storage/usage", headers={"X-DMS-Principal": "some-random-user"})
    assert response.status_code == 403


def test_replication_process_pending_without_trusted_caller_is_403(client):
    response = client.post(
        "/replication/process-pending", headers={"X-DMS-Principal": "some-random-user"}
    )
    assert response.status_code == 403


def test_verify_pending_objects_without_trusted_caller_is_403(client):
    response = client.post(
        "/object-verify/process-pending", headers={"X-DMS-Principal": "some-random-user"}
    )
    assert response.status_code == 403


def test_new_p66s1_trusted_callers_accepted(client):
    """`reporting-service` (report-file storage, a real, pre-existing but
    previously-uncovered caller) and `system:storage-replication-cronjob`
    (the Helm chart's storage CronJob, ADR 0101) both now need to pass the
    same gate the six original object-CRUD callers already had to."""
    response = client.get("/storage/usage", headers={"X-DMS-Principal": "reporting-service"})
    assert response.status_code == 200
    response = client.post(
        "/replication/process-pending",
        headers={"X-DMS-Principal": "system:storage-replication-cronjob"},
    )
    assert response.status_code == 200


def test_license_service_accepted_as_trusted_caller(client):
    """P67-S2: `license-service`'s `StorageClient.total_bytes()` calls
    `GET /storage/usage` for the `storage_gb` license-usage dimension - a
    real, actively-used caller since P9-S0 that P66-S1's own new gate on
    this exact endpoint missed adding, a genuine regression this session
    found via `dms license status` returning a real `500` in live
    verification and fixed immediately."""
    response = client.get("/storage/usage", headers={"X-DMS-Principal": "license-service"})
    assert response.status_code == 200


def _local_usage(client) -> dict:
    body = client.get("/storage/usage").json()
    for entry in body:
        if entry["backend"] == "local":
            return entry
    return {"backend": "local", "object_count": 0, "total_size_bytes": 0}


def test_storage_usage_aggregates_by_backend(client):
    # Kein Test-Isolation-Reset zwischen den `client`-basierten API-Tests in
    # dieser Datei (siehe conftest.py - nur die `engine`/`session`-Fixtures
    # räumen auf) - deshalb Delta statt Absolutwert, robust gegen bereits
    # von anderen Tests hochgeladene Objekte.
    before = _local_usage(client)
    content_a = b"hello world"
    content_b = b"a bit more content"
    client.put(f"/objects/{_key()}", content=content_a, headers={"content-type": "text/plain"})
    client.put(f"/objects/{_key()}", content=content_b, headers={"content-type": "text/plain"})

    after = _local_usage(client)
    assert after["object_count"] == before["object_count"] + 2
    assert after["total_size_bytes"] == before["total_size_bytes"] + len(content_a) + len(content_b)


def test_upload_empty_body_returns_400(client):
    response = client.put(f"/objects/{_key()}", content=b"")
    assert response.status_code == 400


def test_download_unknown_key_returns_404(client):
    response = client.get(f"/objects/{_key()}")
    assert response.status_code == 404


def test_metadata_endpoint(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"data")

    response = client.get(f"/object-metadata/{key}")

    assert response.status_code == 200
    assert response.json()["object_key"] == key


def test_verify_matches_after_upload(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"data")

    response = client.get(f"/object-verify/{key}")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["expected"] == body["actual"]


def test_delete_removes_object_and_metadata(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"data")

    delete_response = client.delete(f"/objects/{key}")
    assert delete_response.status_code == 204

    assert client.get(f"/objects/{key}").status_code == 404
    assert client.get(f"/object-metadata/{key}").status_code == 404


def test_delete_unknown_key_returns_404(client):
    response = client.delete(f"/objects/{_key()}")
    assert response.status_code == 404


def test_delete_without_retain_until_is_unaffected_by_governance_mode(governance_client):
    """Ohne beim Schreiben gesetztes `retain_until` bleibt ein Objekt frei
    löschbar, selbst wenn das Ziel Governance-Mode aktiviert hat."""
    key = _key()
    governance_client.put(f"/objects/{key}", content=b"data")

    response = governance_client.delete(f"/objects/{key}")

    assert response.status_code == 204


def test_delete_blocked_by_governance_mode_without_bypass(governance_client):
    key = _key()
    retain_until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    governance_client.put(f"/objects/{key}", content=b"data", params={"retain_until": retain_until})

    response = governance_client.delete(f"/objects/{key}")

    assert response.status_code == 403
    assert governance_client.get(f"/objects/{key}").status_code == 200


def test_delete_blocked_by_governance_mode_with_bypass_but_wrong_role(governance_client):
    key = _key()
    retain_until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    governance_client.put(f"/objects/{key}", content=b"data", params={"retain_until": retain_until})

    response = governance_client.delete(
        f"/objects/{key}",
        params={"bypass_governance": "true"},
        headers={"x-dms-roles": "dms-user"},
    )

    assert response.status_code == 403


def test_delete_succeeds_with_bypass_and_correct_role(governance_client):
    key = _key()
    retain_until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    governance_client.put(f"/objects/{key}", content=b"data", params={"retain_until": retain_until})

    response = governance_client.delete(
        f"/objects/{key}",
        params={"bypass_governance": "true"},
        headers={"x-dms-roles": "dms-user,dms-admin"},
    )

    assert response.status_code == 204
    assert governance_client.get(f"/objects/{key}").status_code == 404


def test_expired_retain_until_does_not_block_deletion(governance_client):
    key = _key()
    retain_until = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    governance_client.put(f"/objects/{key}", content=b"data", params={"retain_until": retain_until})

    response = governance_client.delete(f"/objects/{key}")

    assert response.status_code == 204


def test_overwrite_updates_metadata(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"first")
    second = client.put(f"/objects/{key}", content=b"second-longer")

    assert second.json()["size_bytes"] == len(b"second-longer")
    download = client.get(f"/objects/{key}")
    assert download.content == b"second-longer"


def test_copies_endpoint_lists_single_primary_copy_without_redundancy(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"data")

    response = client.get(f"/objects/{key}/copies")

    assert response.status_code == 200
    copies = response.json()
    assert len(copies) == 1
    assert copies[0]["backend_id"] == "local"
    assert copies[0]["status"] == "ok"


def test_verify_all_matches_single_backend(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"data")

    response = client.get(f"/object-verify/{key}/all")

    assert response.status_code == 200
    entries = response.json()
    assert len(entries) == 1
    assert entries[0]["backend_id"] == "local"
    assert entries[0]["ok"] is True


def test_process_pending_is_noop_without_redundancy(client):
    key = _key()
    client.put(f"/objects/{key}", content=b"data")

    response = client.post("/replication/process-pending")

    assert response.status_code == 200
    assert response.json() == {
        "processed": 0,
        "succeeded": 0,
        "failed": 0,
        "permanently_failed": 0,
    }


def test_get_guard_config_returns_default(client):
    response = client.get("/guard-config")
    assert response.status_code == 200
    assert response.json()["allow_degraded_start"] is False


def test_put_guard_config_updates_and_persists(client):
    put_response = client.put("/guard-config", json={"allow_degraded_start": True})
    assert put_response.status_code == 200
    assert put_response.json()["allow_degraded_start"] is True

    get_response = client.get("/guard-config")
    assert get_response.json()["allow_degraded_start"] is True


def test_put_guard_config_without_principal_header_is_401(client):
    response = client.put(
        "/guard-config", json={"allow_degraded_start": True}, headers={"X-DMS-Principal": ""}
    )
    assert response.status_code == 401


def test_put_guard_config_without_storage_permission_is_403(client):
    response = client.put(
        "/guard-config",
        json={"allow_degraded_start": True},
        headers={"X-DMS-Principal": "some-random-authenticated-caller"},
    )
    assert response.status_code == 403


_DEFAULT_OPERATIONAL_CONFIG = {
    "write_strategy": "primary_async",
    "quorum_count": 1,
    "max_replication_attempts": 5,
}


@pytest.fixture
def operational_config_client(client):
    """`operational_config` ist wie `guard_config` eine DB-Singleton-Zeile,
    die `conftest.py`s `client`-Fixture NICHT zwischen Tests zurücksetzt
    (kein `TRUNCATE`-Fixture in diesem Service, siehe dortige Tests, die
    stattdessen auf pro-Test-eindeutige Objektschlüssel setzen). Ein
    geänderter `write_strategy`/`quorum_count` hätte das aber sichtbar
    beeinflusst (anders als `guard_config.allow_degraded_start`, das kein
    späterer Test ausliest) - diese Fixture stellt die Env-Var-Defaults nach
    jedem Test wieder her, damit ein zweiter, unabhängiger Testlauf gegen
    dieselbe Datenbank (z. B. ein erneutes `scripts/run-tests.sh`) nicht auf
    von einem früheren Lauf hinterlassene Werte trifft."""
    yield client
    client.put("/operational-config", json=_DEFAULT_OPERATIONAL_CONFIG)


def test_get_operational_config_returns_env_defaults(operational_config_client):
    """Post-Roadmap Phase 22 Session 6, ADR 0091 - vor dem ersten `PUT`
    spiegelt `GET /operational-config` die bisherigen Env-Var-Defaults, kein
    separates Seed-Skript nötig."""
    response = operational_config_client.get("/operational-config")
    assert response.status_code == 200
    body = response.json()
    assert body["write_strategy"] == "primary_async"
    assert body["quorum_count"] == 1
    assert body["max_replication_attempts"] == 5


def test_put_operational_config_updates_and_persists(operational_config_client):
    put_response = operational_config_client.put(
        "/operational-config",
        json={"write_strategy": "quorum", "quorum_count": 1, "max_replication_attempts": 3},
    )
    assert put_response.status_code == 200
    assert put_response.json()["write_strategy"] == "quorum"
    assert put_response.json()["max_replication_attempts"] == 3

    get_response = operational_config_client.get("/operational-config")
    assert get_response.json()["write_strategy"] == "quorum"
    assert get_response.json()["quorum_count"] == 1
    assert get_response.json()["max_replication_attempts"] == 3


def test_put_operational_config_rejects_unsatisfiable_quorum(operational_config_client):
    """Nur ein Ziel ist im Testaufbau konfiguriert (`DMS_TARGETS`,
    `conftest.py`) - `quorum_count=2` mit `strategy=quorum` ist damit nicht
    erfüllbar, dieselbe Prüfung wie beim Start (`_validate_settings`)."""
    response = operational_config_client.put(
        "/operational-config",
        json={"write_strategy": "quorum", "quorum_count": 2, "max_replication_attempts": 5},
    )
    assert response.status_code == 422


def test_upload_reads_operational_config_fresh_per_request(operational_config_client):
    """Kernverhalten dieser Session (Live-Reload, kein `app.state`-Cache):
    ein Upload NACH einem `PUT /operational-config` auf `strategy="quorum"`
    (mit dem einzigen Testziel, `quorum_count=1` weiterhin erfüllbar) läuft
    tatsächlich über den Quorum-Codepfad in `replication.write_with_
    redundancy`, statt weiterhin `primary_async` zu verwenden - ohne
    Service-Neustart zwischen PUT und Upload."""
    operational_config_client.put(
        "/operational-config",
        json={"write_strategy": "quorum", "quorum_count": 1, "max_replication_attempts": 5},
    )
    key = _key()
    response = operational_config_client.put(f"/objects/{key}", content=b"payload")
    assert response.status_code == 201

    copies = operational_config_client.get(f"/objects/{key}/copies").json()
    assert len(copies) == 1
    assert copies[0]["status"] == "ok"


@pytest.fixture
def target_override_client(client):
    """Wie `operational_config_client` oben - `target_override` ist ebenfalls
    eine DB-Zeile ohne zwischen-Test-Truncate (Post-Roadmap Phase 22
    Session 7, ADR 0092); setzt das einzige Testziel ("local") nach jedem
    Test wieder auf "kein Override" zurück."""
    yield client
    client.put("/guard-status/local/config", json={"object_lock_mode": None, "role": None})


def test_put_target_config_rejects_unknown_target(client):
    response = client.put(
        "/guard-status/does-not-exist/config",
        json={"object_lock_mode": "governance", "role": None},
    )
    assert response.status_code == 404


def test_put_target_config_rejects_leaving_zero_regular_targets(target_override_client):
    """Nur ein Ziel ist im Testaufbau konfiguriert (`DMS_TARGETS`,
    `conftest.py`) - `role="archive"` darauf würde die reguläre
    Upload-Replikation ohne jedes Ziel zurücklassen (sonst ein `IndexError`
    beim nächsten Upload statt eines sauberen Fehlers)."""
    response = target_override_client.put(
        "/guard-status/local/config", json={"object_lock_mode": None, "role": "archive"}
    )
    assert response.status_code == 422


def test_put_target_config_takes_effect_without_restart(target_override_client):
    """Kernverhalten dieser Session: `PUT .../config` wirkt sofort auf den
    Aufbewahrungs-Guard (`retention_guard.py`), ganz ohne Neustart - ein
    Objekt, das VOR dem Override mit `retain_until` hochgeladen wurde, ist
    danach trotzdem unter Governance-Mode-Sperre (die Sperre wird beim
    Löschversuch anhand des JETZT geltenden `object_lock_mode` ausgewertet)."""
    key = _key()
    retain_until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    target_override_client.put(
        f"/objects/{key}", content=b"payload", params={"retain_until": retain_until}
    )

    put_response = target_override_client.put(
        "/guard-status/local/config", json={"object_lock_mode": "governance", "role": None}
    )
    assert put_response.status_code == 200
    assert put_response.json()["object_lock_mode"] == "governance"

    status_response = target_override_client.get("/guard-status")
    assert status_response.json()[0]["object_lock_mode"] == "governance"

    delete_response = target_override_client.delete(f"/objects/{key}")
    assert delete_response.status_code == 403


# --- Dekommissionierung (Phase 40 Session 1) -------------------------------


def test_put_target_config_rejects_decommissioning_the_only_regular_target(
    target_override_client,
):
    """Dieselbe Prüfung wie bisher nur für `role="archive"`
    (`test_put_target_config_rejects_leaving_zero_regular_targets`), jetzt
    auch für `decommissioned=true`: nur "local" ist im Testaufbau
    konfiguriert."""
    response = target_override_client.put(
        "/guard-status/local/config",
        json={"object_lock_mode": None, "role": None, "decommissioned": True},
    )
    assert response.status_code == 422


def test_decommissioning_a_target_removes_its_pending_copy_rows(second_target_client):
    """Reproduziert den realen Vorfall genau (docs/services/storage-
    service.md, 30.410 verwaiste Zeilen): ein Upload mit zwei Zielen
    erzeugt eine `pending`-Kopie-Zeile für das sekundäre Ziel
    (`primary_async`, Standard) - Dekommissionierung muss diese jetzt
    entfernen statt sie dauerhaft verwaist zurückzulassen."""
    key = _key()
    upload = second_target_client.put(f"/objects/{key}", content=b"payload")
    assert upload.status_code == 201
    copies_before = {
        c["backend_id"]: c["status"]
        for c in second_target_client.get(f"/objects/{key}/copies").json()
    }
    assert copies_before == {"local": "ok", "second": "pending"}

    response = second_target_client.put(
        "/guard-status/second/config",
        json={"object_lock_mode": None, "role": None, "decommissioned": True},
    )
    assert response.status_code == 200
    assert response.json()["decommissioned"] is True

    copies_after = second_target_client.get(f"/objects/{key}/copies").json()
    assert all(c["backend_id"] != "second" for c in copies_after)


def test_decommissioning_rejects_when_target_holds_the_only_confirmed_copy(
    second_target_client,
):
    """Sicherheitsnetz über die reine Zeilen-Bereinigung hinaus: ein Ziel,
    das die EINZIGE bestätigte Kopie eines Objekts trägt, darf nicht
    dekommissioniert werden - das würde die Daten unerreichbar machen,
    nicht nur eine verwaiste Zeile hinterlassen."""
    key = _key()
    original_targets = app.state.targets
    app.state.targets = ["second"]
    try:
        upload = second_target_client.put(f"/objects/{key}", content=b"payload")
        assert upload.status_code == 201
    finally:
        app.state.targets = original_targets
    copies = {
        c["backend_id"]: c["status"]
        for c in second_target_client.get(f"/objects/{key}/copies").json()
    }
    assert copies == {"second": "ok"}

    response = second_target_client.put(
        "/guard-status/second/config",
        json={"object_lock_mode": None, "role": None, "decommissioned": True},
    )
    assert response.status_code == 422
    assert "bestätigte Kopie" in response.json()["detail"]

    # Aufräumen: `object_copy` wird zwischen den Tests dieser Datei nicht
    # getruncatet (kein Truncate-Fixture, siehe `operational_config_client`s
    # Docstring) - ohne diesen Löschvorgang bliebe eine Zeile mit
    # backend_id="second"/status="ok" dauerhaft in der DB stehen und würde
    # JEDEN späteren Test, der "second" erneut verwendet, fälschlich auf
    # `count_sole_ok_copies_for_backend`/einen `KeyError` in
    # `verify_all_copies` (Ziel längst wieder abgebaut) treffen lassen -
    # tatsächlich als Regression entdeckt, als genau das passierte.
    # `app.state.targets` ist an dieser Stelle bereits auf `original_targets`
    # zurückgesetzt (["local", "second"]) - `delete_from_all` räumt die
    # Kopie-Zeile unabhängig davon ab, auf welchem der beiden Ziele sie
    # tatsächlich existiert.
    delete_response = second_target_client.delete(f"/objects/{key}")
    assert delete_response.status_code == 204


def test_role_toggle_rejects_when_it_would_break_an_already_set_quorum(
    second_target_client, operational_config_client
):
    """Bisher offene Lücke (`docs/services/storage-service.md` Open
    Points): `PUT .../config` prüfte einen `role`-Wechsel nie gegen den
    bereits über `PUT /operational-config` gesetzten `quorum_count` - nur
    die "mindestens ein reguläres Ziel"-Prüfung existierte. Zwei Ziele,
    `quorum_count=2` ist damit erfüllbar; `role="archive"` auf "second"
    ließe nur noch ein reguläres Ziel übrig."""
    operational_config_client.put(
        "/operational-config",
        json={"write_strategy": "quorum", "quorum_count": 2, "max_replication_attempts": 5},
    )

    response = second_target_client.put(
        "/guard-status/second/config",
        json={"object_lock_mode": None, "role": "archive", "decommissioned": False},
    )
    assert response.status_code == 422
    assert "quorum_count" in response.json()["detail"]


def test_reactivating_a_decommissioned_target_reseeds_pending_copies(second_target_client):
    """Symmetrisch zur Bereinigung bei Dekommissionierung: ein reaktiviertes
    Ziel hat für während seiner Abschaltung entstandene Objekte keine
    Kopie - wird wie ein neu hinzugefügtes Ziel behandelt (P5c-S2s
    Rebalancing)."""
    key = _key()
    upload = second_target_client.put(f"/objects/{key}", content=b"payload")
    assert upload.status_code == 201

    decommission = second_target_client.put(
        "/guard-status/second/config",
        json={"object_lock_mode": None, "role": None, "decommissioned": True},
    )
    assert decommission.status_code == 200

    reactivate = second_target_client.put(
        "/guard-status/second/config",
        json={"object_lock_mode": None, "role": None, "decommissioned": False},
    )
    assert reactivate.status_code == 200
    assert reactivate.json()["decommissioned"] is False

    copies_after = {
        c["backend_id"]: c["status"]
        for c in second_target_client.get(f"/objects/{key}/copies").json()
    }
    assert copies_after["second"] == "pending"


# --- Bulk-Fixity-Sweep (3.6 "regelmäßige Fixity-Prüfung", Phase 40 Session 1)


def test_bulk_verify_process_pending_checks_a_never_verified_object(client):
    key = _key()
    upload = client.put(f"/objects/{key}", content=b"payload")
    assert upload.status_code == 201

    response = client.post("/object-verify/process-pending", params={"limit": 1000})

    assert response.status_code == 200
    body = response.json()
    assert body["checked"] >= 1
    assert body["ok"] >= 1
    copies = client.get(f"/objects/{key}/copies").json()
    assert copies[0]["status"] == "ok"


def test_guard_status_shows_verified_identity_after_startup(client):
    """Der Lifespan-Wächter (P5b-S6) läuft bei jedem `TestClient`-Start und
    prägt/bestätigt die Geräte-ID des einzigen konfigurierten Ziels - direkt
    nach dem Start muss `/guard-status` das bereits widerspiegeln, ganz ohne
    dass zuvor ein Objekt hoch-/heruntergeladen wurde."""
    response = client.get("/guard-status")

    assert response.status_code == 200
    entries = response.json()
    assert len(entries) == 1
    assert entries[0]["target_id"] == "local"
    assert entries[0]["device_id"] is not None
    assert entries[0]["verified_at"] is not None
    assert entries[0]["pending_copies"] == 0


def test_reidentify_unknown_target_returns_404(client):
    response = client.post("/guard-status/does-not-exist/reidentify")
    assert response.status_code == 404


def test_reidentify_writes_new_marker_when_device_is_blank(client):
    """Simuliert einen beabsichtigten Datenträger-Wechsel (3.6, P5c-S2): das
    neue Gerät ist leer - die Marker-Datei wird direkt auf dem Dateisystem
    entfernt (dasselbe `local`-Ziel, das die Testinfrastruktur konfiguriert,
    siehe conftest.py `DMS_TARGETS`), `POST .../reidentify` muss trotzdem
    eine neue Geräte-ID prägen statt zu scheitern."""
    marker_path = Path("/tmp/dms-storage-pytest") / "__dms_storage_identity__"
    old_device_id = client.get("/guard-status").json()[0]["device_id"]
    marker_path.unlink(missing_ok=True)

    response = client.post("/guard-status/local/reidentify")

    assert response.status_code == 200
    body = response.json()
    assert body["target_id"] == "local"
    assert body["device_id"] is not None
    assert body["device_id"] != old_device_id
    assert marker_path.exists()

    status_after = client.get("/guard-status").json()[0]
    assert status_after["device_id"] == body["device_id"]


def test_reidentify_resets_existing_copies_to_pending(client):
    """`reset_copies_for_backend` setzt *alle* Kopien des Ziels zurück, nicht
    nur die dieses Tests - `test_api.py` truncatet die Tabellen (anders als
    `test_repository.py`/`test_identity_guard.py`) nicht zwischen einzelnen
    Tests, daher wird hier nur das eigene, frisch hochgeladene Objekt
    geprüft statt der absoluten `pending_copies`-Gesamtzahl."""
    key = _key()
    client.put(f"/objects/{key}", content=b"payload before device swap")
    assert client.get(f"/objects/{key}/copies").json()[0]["status"] == "ok"

    response = client.post("/guard-status/local/reidentify")
    assert response.status_code == 200
    assert response.json()["pending_copies"] >= 1

    copies = client.get(f"/objects/{key}/copies").json()
    assert copies[0]["status"] == "pending"


# --- Aussonderung (5.6, seit P7-S3) ----------------------------------------


def test_upload_archive_copy_returns_503_without_archive_target(client):
    """Der Standard-Testaufbau (`conftest.py DMS_TARGETS`) hat kein Ziel mit
    `role="archive"` - der Endpunkt muss das klar melden statt still
    nichts zu tun."""
    response = client.put(f"/objects/{_key()}/archive-copy", content=b"archiv-inhalt")
    assert response.status_code == 503


def test_archive_copy_upload_download_verify_roundtrip(archive_client):
    key = _key()
    content = b"archivierter Inhalt"

    upload = archive_client.put(
        f"/objects/{key}/archive-copy", content=content, headers={"content-type": "application/pdf"}
    )
    assert upload.status_code == 201
    assert upload.json()["checksum_sha256"] == hashlib.sha256(content).hexdigest()

    download = archive_client.get(f"/objects/{key}/archive-copy")
    assert download.status_code == 200
    assert download.content == content

    verify = archive_client.get(f"/objects/{key}/archive-copy/verify")
    assert verify.status_code == 200
    entries = verify.json()
    assert len(entries) == 1
    assert entries[0]["backend_id"] == "archive"
    assert entries[0]["ok"] is True


def test_only_audit_service_removes_an_archive_copy(archive_client):
    """P101-S3b (ADR 0274): a redacted audit segment replaces its old
    version; every other archive copy stays immutable."""
    key = _key()
    archive_client.put(f"/objects/{key}/archive-copy", content=b"segment v1").raise_for_status()
    for principal in ("archival-service", "document-service", ""):
        denied = archive_client.delete(
            f"/objects/{key}/archive-copy", headers={"X-DMS-Principal": principal}
        )
        assert denied.status_code == 403
    removed = archive_client.delete(
        f"/objects/{key}/archive-copy", headers={"X-DMS-Principal": "audit-service"}
    )
    assert removed.status_code == 204
    assert archive_client.get(f"/objects/{key}/archive-copy").status_code == 404


def test_live_copies_dehydration_preserves_archive_copy(archive_client):
    """Kernverhalten des "Dehydrierens": die Live-Kopie verschwindet, die
    Archiv-Kopie bleibt unberührt erhalten und weiterhin abrufbar."""
    key = _key()
    content = b"payload"

    archive_client.put(f"/objects/{key}", content=content)
    archive_client.put(f"/objects/{key}/archive-copy", content=content)

    dehydrate = archive_client.delete(f"/objects/{key}/live-copies")
    assert dehydrate.status_code == 204

    live_download = archive_client.get(f"/objects/{key}")
    assert live_download.status_code == 404

    archive_download = archive_client.get(f"/objects/{key}/archive-copy")
    assert archive_download.status_code == 200
    assert archive_download.content == content

    copies = {c["backend_id"] for c in archive_client.get(f"/objects/{key}/copies").json()}
    assert copies == {"archive"}


def test_live_copies_dehydration_returns_404_for_unknown_key(archive_client):
    response = archive_client.delete(f"/objects/{_key()}/live-copies")
    assert response.status_code == 404


def test_metrics_endpoint_exposes_replication_backlog_sensor(client):
    """Phase 40 Session 4 - this service's first custom sensor."""
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "storage_replication_backlog" in response.text


def test_metrics_endpoint_reports_the_live_replication_backlog(
    client, second_target_client, monkeypatch
):
    """Pull-on-scrape, not a periodic background loop (see `metrics.py`'s
    module docstring for why) - a before/after delta across a real
    upload that creates exactly one new `pending` copy row (`second`,
    `primary_async` default), same before/after idiom document-service's
    own deactivated-sensor test uses (this service's DB isn't truncated
    between tests, so only a delta is reliable, not an absolute value)."""
    # The sensor config client is unreachable in tests: fail-open, all on.
    before = _extract_metric_value(
        second_target_client.get("/metrics").text, "storage_replication_backlog"
    )

    key = _key()
    upload = second_target_client.put(f"/objects/{key}", content=b"payload")
    assert upload.status_code == 201
    copies = {
        c["backend_id"]: c["status"]
        for c in second_target_client.get(f"/objects/{key}/copies").json()
    }
    assert copies == {"local": "ok", "second": "pending"}

    after = _extract_metric_value(
        second_target_client.get("/metrics").text, "storage_replication_backlog"
    )
    assert after == before + 1.0


def test_metrics_report_target_health_fill_level_and_permanent_failures(client):
    """P88-S2b: every configured local target is probed (reachable) and its
    filesystem fill level reported; the permanent-failure count is there
    even when zero."""
    body = client.get("/metrics").text
    assert 'storage_target_healthy{target="local"} 1.0' in body
    used = _extract_metric_value(body, 'storage_target_used_percent{target="local"}')
    assert 0.0 <= used <= 100.0
    assert _extract_metric_value(body, "storage_replication_failed_permanent") >= 0.0


def test_administrative_changes_are_published_for_the_audit_trail(client, monkeypatch):
    """P107-S3 (ADR 0291): guard and operational settings go to the audit
    trail with the acting admin; a refused change publishes nothing."""
    from storage_service import main

    events = []

    async def record(event_type, subject, payload, actor=None):
        events.append((event_type, subject, payload, actor))

    monkeypatch.setattr(main, "publish_event", record)
    assert client.put("/guard-config", json={"allow_degraded_start": True}).status_code == 200
    refused = client.put(
        "/operational-config",
        json={"write_strategy": "quorum", "quorum_count": 99, "max_replication_attempts": 5},
    )
    assert refused.status_code == 422
    client.put("/guard-config", json={"allow_degraded_start": False})
    assert [(e[0], e[2]) for e in events] == [
        ("storage.guard.config_changed", {"allow_degraded_start": True}),
        ("storage.guard.config_changed", {"allow_degraded_start": False}),
    ]
    assert events[0][3] and events[0][3] != "storage-service"
