"""Route presets and the signatures per document (P109-S4b, ADR 0293
Decision 3): named routes an initiator starts from, and every closed step
that saw a document - for the Zeichnungsleiste page of its PDF."""

import uuid

import pytest
from fastapi.testclient import TestClient
from workflow_service.main import app


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "workflow-service-tests"}) as c:
        yield c


PRESET = {
    "description": "Zwei Mitzeichnungen parallel, dann die Schlusszeichnung",
    "steps": [
        {"kind": "mitzeichnen"},
        {"kind": "mitzeichnen", "parallel": True},
        {"kind": "schlusszeichnen", "assignee_type": "group", "assignee": "Amtsleitung"},
    ],
}


def test_presets_are_saved_by_admins_and_read_by_everyone(client, admin_headers):
    assert client.put("/route-presets/Mitzeichnung", json=PRESET).status_code == 403
    saved = client.put("/route-presets/Mitzeichnung", json=PRESET, headers=admin_headers)
    assert saved.status_code == 200, saved.text
    steps = saved.json()["steps"]
    assert [(s["kind"], s["assignee"], s["parallel"]) for s in steps] == [
        ("mitzeichnen", None, False),
        ("mitzeichnen", None, True),
        ("schlusszeichnen", "Amtsleitung", False),
    ]
    # Saving again replaces it; the list is the same for an ordinary user.
    again = {**PRESET, "steps": [{"kind": "zeichnen", "assignee": "dora"}]}
    client.put("/route-presets/Mitzeichnung", json=again, headers=admin_headers)
    listed = client.get("/route-presets", headers={"X-DMS-Principal": "alice"}).json()
    assert [(p["name"], p["steps"][0]["kind"]) for p in listed] == [
        ("Mitzeichnung", "schlusszeichnen")
    ]
    assert client.delete("/route-presets/Mitzeichnung").status_code == 403
    assert client.delete("/route-presets/Mitzeichnung", headers=admin_headers).status_code == 204
    assert client.get("/route-presets").json() == []


def test_a_preset_needs_steps_and_a_valid_name(client, admin_headers):
    empty = client.put("/route-presets/Leer", json={"steps": []}, headers=admin_headers)
    assert empty.status_code == 422
    unknown = client.put(
        "/route-presets/Falsch", json={"steps": [{"kind": "ruecklauf"}]}, headers=admin_headers
    )
    assert unknown.status_code == 422


def test_signatures_per_document_only_for_services(client, monkeypatch):
    from workflow_service import main

    document_id = str(uuid.uuid4())

    async def seen(session, instance_id):
        return [{"document_id": document_id, "version_number": 2}]

    monkeypatch.setattr(main, "_versions_seen", seen)
    suffix = uuid.uuid4().hex[:6]
    bea, cora = f"bea-{suffix}", f"cora-{suffix}"
    [template] = client.get("/process-definitions", params={"name": "Umlauf"}).json()
    route = [
        {"kind": "mitzeichnen", "assignee_type": "principal", "assignee": bea},
        {"kind": "schlusszeichnen", "assignee_type": "principal", "assignee": cora},
    ]
    instance_id = client.post(
        f"/process-definitions/{template['id']}/instances",
        json={"business_key": None, "initial_data": {"dms_route": route}},
    ).json()["id"]
    for who, outcome, votum in ((bea, "mitgezeichnet_mit_anmerkung", "Frist"), (cora, None, None)):
        steps = client.get(f"/instances/{instance_id}/route").json()["steps"]
        step = next(s for s in steps if s["assignee"] == who)
        closed = client.post(
            f"/instances/{instance_id}/route/steps/{step['id']}/close",
            json={"outcome": outcome, "votum": votum},
            headers={"X-DMS-Principal": who},
        )
        assert closed.status_code == 200, closed.text

    assert client.get("/route-signatures", params={"document_id": document_id}).status_code == 403
    signatures = client.get(
        "/route-signatures",
        params={"document_id": document_id},
        headers={"X-DMS-Principal": "document-service"},
    ).json()
    assert [(s["kind"], s["outcome"], s["votum"], s["closed_by"], s["version_number"])
            for s in signatures] == [
        ("mitzeichnen", "mitgezeichnet_mit_anmerkung", "Frist", bea, 2),
        ("schlusszeichnen", "gezeichnet", None, cora, 2),
    ]  # fmt: skip
    other = client.get(
        "/route-signatures",
        params={"document_id": str(uuid.uuid4())},
        headers={"X-DMS-Principal": "document-service"},
    ).json()
    assert other == []
