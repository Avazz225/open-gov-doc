"""The HTTP API of import-service (P105-S2, ADR 0283): access, setting up
runs from a mounted path, a ZIP or CLI files, starting, the report and
deleting."""

import asyncio
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from import_service import main, runs
from import_service.main import app
from support import FakeUpstream

ADMIN = {"X-DMS-Principal": "alice"}


class FakePermissions:
    def __init__(self) -> None:
        self.admins = {"alice"}
        self.writers = {"alice"}
        self.maintenance = False

    async def has_permission(self, principal, permission):
        return permission == "admin.import_management" and principal in self.admins

    async def check(self, *, principal_id, resource_id, permission, access_type="read"):
        return principal_id in self.writers

    async def is_maintenance_active(self):
        return self.maintenance

    async def close(self):
        pass


@pytest.fixture
def share(tmp_path, monkeypatch):
    root = tmp_path / "freigabe"
    (root / "akten").mkdir(parents=True)
    (root / "akten" / "a.txt").write_bytes(b"A")
    monkeypatch.setattr(main.settings, "import_allowed_roots", [str(root)])
    monkeypatch.setattr(main.settings, "workspace_dir", str(tmp_path / "work"))
    return root


@pytest.fixture
def client(share, monkeypatch):
    with TestClient(app) as c:
        c.permissions = FakePermissions()
        c.upstream = FakeUpstream()
        app.state.permission_client = c.permissions
        app.state.upstream = c.upstream
        c.events = []

        async def capture(event_type, subject, payload, actor=None):
            c.events.append((event_type, payload, actor))

        monkeypatch.setattr(main, "publish_event", capture)
        yield c


def _execute(run_id: str) -> None:
    """What the run loop does, once."""
    asyncio.run(_tick())


async def _tick():
    from dms_db_base import build_engine, make_session_factory

    engine = build_engine(main.settings.postgres_dsn)
    rt = main.runtime()
    rt.session_factory = make_session_factory(engine)
    try:
        await runs.tick(rt)
    finally:
        await engine.dispose()


def _create(client, **body):
    payload = {
        "name": "Altablage Bauamt",
        "source_kind": "path",
        "source_path": body.pop("source_path", None),
        "target_folder_id": "target",
        **body,
    }
    return client.post("/runs", json=payload, headers=ADMIN)


def test_a_path_run_validates_then_loads(client, share):
    created = _create(client, source_path=str(share / "akten"))
    assert created.status_code == 201, created.text
    run = created.json()
    assert run["state"] == "created" and run["mode"] == "validate"
    assert run["created_by"] == "alice"

    started = client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    assert started.status_code == 200 and started.json()["state"] == "queued"
    _execute(run["id"])
    assert client.get(f"/runs/{run['id']}", headers=ADMIN).json()["state"] == "validated"
    assert client.upstream.documents == {}

    # Validated twice makes no sense; for real it loads.
    assert client.post(f"/runs/{run['id']}/start", headers=ADMIN).status_code == 409
    started = client.post(f"/runs/{run['id']}/start", json={"mode": "production"}, headers=ADMIN)
    assert started.status_code == 200
    _execute(run["id"])
    done = client.get(f"/runs/{run['id']}", headers=ADMIN).json()
    assert done["state"] == "completed" and done["counts"]["documents"] == {"loaded": 1}

    items = client.get(f"/runs/{run['id']}/items?kind=document", headers=ADMIN).json()
    assert [i["path"] for i in items] == ["a.txt"] and items[0]["target_id"]

    report = client.get(f"/runs/{run['id']}/report", headers=ADMIN).json()
    assert report["summary"]["checksum_mismatches"] == 0
    assert report["items"][0]["checksums_match"] is True
    csv = client.get(f"/runs/{run['id']}/report?format=csv", headers=ADMIN)
    assert csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.lstrip("﻿").splitlines()
    assert lines[0].startswith("kind;source_id;path;state") and ";loaded;" in lines[1]
    assert ";ja;" in lines[1]

    # A run that loaded stays as evidence.
    assert client.delete(f"/runs/{run['id']}", headers=ADMIN).status_code == 409
    assert [e[0] for e in client.events][:1] == ["import.run.created"]


def test_a_zip_run(client):
    run = _create(client, source_kind="upload").json()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("Akten/a.txt", "A")
        bundle.writestr("Akten/b.txt", "B")
    uploaded = client.post(
        f"/runs/{run['id']}/zip",
        files={"file": ("altablage.zip", buffer.getvalue(), "application/zip")},
        headers=ADMIN,
    )
    assert uploaded.status_code == 200 and uploaded.json() == {"files": 2}
    client.post(f"/runs/{run['id']}/start", json={"mode": "production"}, headers=ADMIN)
    _execute(run["id"])
    done = client.get(f"/runs/{run['id']}", headers=ADMIN).json()
    assert done["state"] == "completed" and done["counts"]["folders"] == {"loaded": 1}


def test_cli_files_and_their_checks(client):
    run = _create(client, source_kind="upload").json()
    sent = client.put(
        f"/runs/{run['id']}/files",
        params={"path": "Akten/brief.txt"},
        content=b"Brief",
        headers=ADMIN,
    )
    assert sent.status_code == 200
    escaped = client.put(
        f"/runs/{run['id']}/files", params={"path": "../x.txt"}, content=b"x", headers=ADMIN
    )
    assert escaped.status_code == 422
    client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    # Once started, the source is closed.
    again = client.put(
        f"/runs/{run['id']}/files", params={"path": "spaet.txt"}, content=b"x", headers=ADMIN
    )
    assert again.status_code == 409


def test_a_zip_slip_is_refused(client):
    run = _create(client, source_kind="upload").json()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("../../etc/cron.d/x", "boese")
    response = client.post(
        f"/runs/{run['id']}/zip", files={"file": ("x.zip", buffer.getvalue())}, headers=ADMIN
    )
    assert response.status_code == 422 and "verlässt" in response.text


def test_an_empty_upload_run_fails(client):
    run = _create(client, source_kind="upload").json()
    client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    _execute(run["id"])
    failed = client.get(f"/runs/{run['id']}", headers=ADMIN).json()
    assert failed["state"] == "failed" and "leer" in failed["error"]
    # Nothing was written: it may go.
    assert client.delete(f"/runs/{run['id']}", headers=ADMIN).status_code == 204
    assert client.get(f"/runs/{run['id']}", headers=ADMIN).status_code == 404


def test_access(client, share):
    body = {"source_path": str(share)}
    assert client.post("/runs", json={}).status_code == 401
    client.permissions.admins = set()
    assert _create(client, **body).status_code == 403
    client.permissions.admins = {"alice"}
    client.permissions.writers = set()
    refused = _create(client, **body)
    assert refused.status_code == 403 and "folder.write" in refused.text
    client.permissions.writers = {"alice"}
    assert _create(client, **body, target_folder_id="fehlt").status_code == 404
    outside = _create(client, source_path="/etc")
    assert outside.status_code == 422 and "außerhalb" in outside.text
    assert _create(client, source_kind="path").status_code == 422


def test_maintenance_mode_blocks_the_start(client, share):
    run = _create(client, source_path=str(share)).json()
    response = client.post(
        f"/runs/{run['id']}/start", headers={**ADMIN, "X-DMS-Maintenance-Active": "true"}
    )
    assert response.status_code == 503


def test_runs_are_listed_newest_first(client, share):
    first = _create(client, source_path=str(share)).json()
    second = _create(client, source_path=str(share), name="Zweiter").json()
    listed = client.get("/runs", headers=ADMIN).json()
    assert [r["id"] for r in listed] == [second["id"], first["id"]]
    assert json.dumps(listed)


# --- P105-S3: mappings, test runs, four-eyes, delta ---------------------------

MAPPING = {
    "principals": {"mueller": {"type": "user", "id": "bob"}},
    "rights": {"read": "Lesen"},
    "types": [],
    "attributes": {"Az": {"attribute": "Aktenzeichen"}},
}


def test_saved_mappings(client):
    created = client.post("/mappings", json={"name": "Bauamt", "body": MAPPING}, headers=ADMIN)
    assert created.status_code == 201, created.text
    mapping = created.json()
    assert mapping["body"]["rights"]["full"] == "Vollzugriff"  # defaults filled in
    assert client.post("/mappings", json={"name": "Bauamt"}, headers=ADMIN).status_code == 409
    bad = client.post(
        "/mappings", json={"name": "X", "body": {"rights": {"own": "Lesen"}}}, headers=ADMIN
    )
    assert bad.status_code == 422
    changed = client.put(
        f"/mappings/{mapping['id']}",
        json={"name": "Bauamt", "body": {**MAPPING, "pass_through_users": True}},
        headers=ADMIN,
    )
    assert changed.json()["body"]["pass_through_users"] is True
    assert [m["name"] for m in client.get("/mappings", headers=ADMIN).json()] == ["Bauamt"]
    client.permissions.admins = set()
    assert client.get("/mappings", headers=ADMIN).status_code == 403
    client.permissions.admins = {"alice"}
    assert client.delete(f"/mappings/{mapping['id']}", headers=ADMIN).status_code == 204
    assert client.get(f"/mappings/{mapping['id']}", headers=ADMIN).status_code == 404


def test_a_run_copies_its_saved_mapping_when_started(client, share):
    mapping = client.post(
        "/mappings", json={"name": "Bauamt", "body": MAPPING}, headers=ADMIN
    ).json()
    run = _create(client, source_path=str(share), mapping_id=mapping["id"]).json()
    assert run["mapping_id"] == mapping["id"]
    client.put(
        f"/mappings/{mapping['id']}",
        json={"name": "Bauamt", "body": {**MAPPING, "pass_through_users": True}},
        headers=ADMIN,
    )
    client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    _execute(run["id"])
    assert _get(client, run["id"])["state"] == "validated"
    assert _create(client, source_path=str(share), mapping_id="fehlt").status_code == 422
    both = _create(client, source_path=str(share), mapping_id=mapping["id"], mapping=MAPPING)
    assert both.status_code == 422


def _get(client, run_id):
    return client.get(f"/runs/{run_id}", headers=ADMIN).json()


def test_a_test_run_is_discarded_completely(client, share):
    run = _create(client, source_path=str(share), mode="test").json()
    client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    _execute(run["id"])
    done = _get(client, run["id"])
    assert done["state"] == "completed" and done["test_folder_id"]
    assert len(client.upstream.documents) == 1
    # A test run can't become a production run once it loaded.
    switched = client.post(f"/runs/{run['id']}/start", json={"mode": "production"}, headers=ADMIN)
    assert switched.status_code == 409

    # A held record refuses the discard, naming it; the run goes back.
    document_id = next(iter(client.upstream.documents))
    client.upstream.discard_blockers[document_id] = "Aufbewahrungssperre (Legal Hold)"
    queued = client.post(f"/runs/{run['id']}/discard", headers=ADMIN)
    assert queued.status_code == 202 and queued.json()["state"] == "discarding"
    # Discarding counts as busy.
    assert client.post(f"/runs/{run['id']}/discard", headers=ADMIN).status_code == 409
    _execute(run["id"])
    refused = _get(client, run["id"])
    assert refused["state"] == "completed" and "abgelehnt" in refused["error"]
    blockers = refused["notes"]["discard_blockers"]
    assert blockers[0]["reason"] == "Aufbewahrungssperre (Legal Hold)"
    assert len(client.upstream.documents) == 1

    client.upstream.discard_blockers.clear()
    assert client.post(f"/runs/{run['id']}/discard", headers=ADMIN).status_code == 202
    _execute(run["id"])
    done = _get(client, run["id"])
    assert done["state"] == "discarded" and done["error"] is None
    assert done["notes"]["discarded"] == {"documents": 1, "folders": 2, "missing": 0}
    assert "discard_blockers" not in done["notes"]
    assert client.upstream.documents == {}
    assert set(client.upstream.folders) == {"target"}
    assert client.post(f"/runs/{run['id']}/discard", headers=ADMIN).status_code == 409
    assert client.post(f"/runs/{run['id']}/start", headers=ADMIN).status_code == 409
    kinds = [e[0] for e in client.events]
    assert "import.run.discard_requested" in kinds
    # The discarded run may go now.
    assert client.delete(f"/runs/{run['id']}", headers=ADMIN).status_code == 204


def test_only_a_test_run_is_discarded(client, share):
    run = _create(client, source_path=str(share), mode="production").json()
    assert client.post(f"/runs/{run['id']}/discard", headers=ADMIN).status_code == 409


def test_a_production_start_waits_for_four_eyes(client, share):
    client.upstream.approval_required = True
    run = _create(client, source_path=str(share)).json()
    client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    _execute(run["id"])
    # Validating needs no approval.
    assert _get(client, run["id"])["state"] == "validated"

    started = client.post(f"/runs/{run['id']}/start", json={"mode": "production"}, headers=ADMIN)
    waiting = started.json()
    assert waiting["state"] == "awaiting_approval" and waiting["approval_request_id"]
    request = client.upstream.approvals[waiting["approval_request_id"]]
    assert request["action_type"] == "import.run.production"
    assert request["initiated_by"] == "alice" and request["payload"]["run_id"] == run["id"]
    # Waiting counts as busy.
    assert client.post(f"/runs/{run['id']}/start", headers=ADMIN).status_code == 409
    assert client.delete(f"/runs/{run['id']}", headers=ADMIN).status_code == 409

    request["status"], request["approved_by"] = "approved", "bob"
    _execute(run["id"])
    done = _get(client, run["id"])
    assert done["state"] == "completed" and done["notes"]["approved_by"] == "bob"


def test_a_test_run_needs_no_four_eyes(client, share):
    client.upstream.approval_required = True
    run = _create(client, source_path=str(share), mode="test").json()
    assert client.post(f"/runs/{run['id']}/start", headers=ADMIN).json()["state"] == "queued"


def test_delta_runs_are_checked(client, share):
    first = _create(client, source_path=str(share), mode="production").json()
    early = _create(client, source_path=str(share), delta_of=first["id"])
    assert early.status_code == 422 and "abgeschlossenen" in early.text
    client.post(f"/runs/{first['id']}/start", headers=ADMIN)
    _execute(first["id"])
    assert _create(client, source_path=str(share), delta_of="fehlt").status_code == 422
    as_test = _create(client, source_path=str(share), delta_of=first["id"], mode="test")
    assert as_test.status_code == 422
    elsewhere = _create(
        client, source_path=str(share), delta_of=first["id"], target_folder_id="anders"
    )
    assert elsewhere.status_code == 422

    delta = client.post(
        "/runs",
        json={
            "name": "Nachlauf",
            "source_kind": "path",
            "source_path": str(share),
            "delta_of": first["id"],
            "mode": "production",
        },
        headers=ADMIN,
    )
    assert delta.status_code == 201, delta.text
    assert delta.json()["target_folder_id"] == "target"
    client.post(f"/runs/{delta.json()['id']}/start", headers=ADMIN)
    _execute(delta.json()["id"])
    report = client.get(f"/runs/{delta.json()['id']}/report", headers=ADMIN).json()
    assert report["summary"]["delta"] == {"unchanged": 1}
    assert len(client.upstream.documents) == 1


def test_an_xdomea_package_uploaded_as_zip(client):
    """P105-S4: a single xdomea package uploaded as a ZIP is unpacked into the
    workspace and read as an unpacked package."""
    from dms_xdomea.testing import package_zip

    run = _create(client, source_kind="upload", mode="production").json()
    uploaded = client.post(
        f"/runs/{run['id']}/zip",
        files={"file": ("abgabe.zip", package_zip("3.1.0"), "application/zip")},
        headers=ADMIN,
    )
    assert uploaded.status_code == 200
    client.post(f"/runs/{run['id']}/start", headers=ADMIN)
    _execute(run["id"])
    done = _get(client, run["id"])
    assert done["state"] == "completed", done["error"]
    assert done["counts"]["documents"] == {"loaded": 3}
    assert done["counts"]["versions_loaded"] == 4
    assert done["notes"]["xdomea"][0]["version"] == "3.1.0"
    report = client.get(f"/runs/{run['id']}/report", headers=ADMIN).json()
    assert report["packages"][0]["valid"] is True


# --- P105-S5: CMIS connections and runs -------------------------------------

KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


def _connection(client, **extra):
    main.settings.cmis_allowed_networks = ["cmis.example"]
    body = {
        "name": "Altes DMS",
        "url": "https://cmis.example/browser",
        "binding": "browser",
        "username": "migration",
        "password": "geheim",
        **extra,
    }
    return client.post("/connections", json=body, headers=ADMIN)


def test_cmis_connections_keep_the_password_write_only(client, monkeypatch):
    monkeypatch.setattr(main.settings, "import_credentials_key", None)
    refused = _connection(client)
    assert refused.status_code == 400 and "DMS_IMPORT_CREDENTIALS_KEY" in refused.text
    monkeypatch.setattr(main.settings, "import_credentials_key", KEY)
    created = _connection(client)
    assert created.status_code == 201, created.text
    connection = created.json()
    assert connection["has_password"] is True and "password" not in connection
    assert _connection(client).status_code == 409
    assert _connection(client, name="x", url="ftp://x").status_code == 422

    # Left out on an update, the password stays; it can be cleared.
    kept = client.put(
        f"/connections/{connection['id']}",
        json={"name": "Altes DMS", "url": "https://cmis.example/browser", "binding": "atompub"},
        headers=ADMIN,
    ).json()
    assert kept["has_password"] is True and kept["binding"] == "atompub"
    cleared = client.put(
        f"/connections/{connection['id']}",
        json={"name": "Altes DMS", "url": "https://cmis.example/browser", "clear_password": True},
        headers=ADMIN,
    ).json()
    assert cleared["has_password"] is False
    assert [c["name"] for c in client.get("/connections", headers=ADMIN).json()] == ["Altes DMS"]
    client.permissions.admins = set()
    assert client.get("/connections", headers=ADMIN).status_code == 403
    client.permissions.admins = {"alice"}
    assert client.delete(f"/connections/{connection['id']}", headers=ADMIN).status_code == 204


def test_the_stored_password_reaches_the_client_and_the_test(client, monkeypatch):
    from import_service import runs as run_module
    from support import FakeCmis

    monkeypatch.setattr(main.settings, "import_credentials_key", KEY)
    connection = _connection(client).json()
    seen = {}

    def factory(stored):
        seen["password"] = run_module.connect(stored, main.settings)._http.auth._auth_header
        return FakeCmis()

    app.state.cmis_factory = factory
    try:
        tested = client.post(f"/connections/{connection['id']}/test", headers=ADMIN)
        assert tested.status_code == 200, tested.text
        assert tested.json()["repository_name"] == "Altes DMS"
        assert tested.json()["capability_changes"] == "objectidsonly"
        import base64

        assert base64.b64decode(seen["password"].split()[1]) == b"migration:geheim"
    finally:
        del app.state.cmis_factory


def test_a_cmis_run_is_set_up_and_loads(client, monkeypatch):
    from support import FakeCmis

    monkeypatch.setattr(main.settings, "import_credentials_key", KEY)
    connection = _connection(client).json()
    assert _create(client, source_kind="cmis").status_code == 422
    cmis = FakeCmis()
    cmis.document("/Bauamt", "Vermerk.txt", [b"V1", b"V2"])
    app.state.cmis_factory = lambda stored: cmis
    try:
        run = _create(
            client,
            source_kind="cmis",
            connection_id=connection["id"],
            source_path="Bauamt/",
            mode="production",
        ).json()
        assert run["source_path"] == "/Bauamt" and run["connection_id"] == connection["id"]
        client.post(f"/runs/{run['id']}/start", headers=ADMIN)
        _execute(run["id"])
        done = _get(client, run["id"])
        assert done["state"] == "completed", done["error"]
        assert done["counts"]["versions_loaded"] == 2
        assert done["notes"]["cmis"]["repository"] == "fake"
    finally:
        del app.state.cmis_factory


def test_a_connection_may_not_point_anywhere(client, monkeypatch):
    monkeypatch.setattr(main.settings, "import_credentials_key", KEY)
    monkeypatch.setattr(main.settings, "cmis_allowed_networks", [])
    body = {"name": "Intern", "url": "http://127.0.0.1:8080/cmis/browser", "binding": "browser"}
    refused = client.post("/connections", json=body, headers=ADMIN)
    assert refused.status_code == 422 and "DMS_CMIS_ALLOWED_NETWORKS" in refused.text
    metadata = {**body, "url": "http://169.254.169.254/latest"}
    monkeypatch.setattr(main.settings, "cmis_allowed_networks", ["0.0.0.0/0", "127.0.0.0/8"])
    assert client.post("/connections", json=metadata, headers=ADMIN).status_code == 422
    assert client.post("/connections", json=body, headers=ADMIN).status_code == 201
