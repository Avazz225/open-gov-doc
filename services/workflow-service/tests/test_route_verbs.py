"""Geschäftsgang verbs on circulation routes (P109-S2, ADR 0293 Decision 1):
parallel steps sharing a position, outcomes with a Votum and the document
versions seen, a refusal handing the route back to its initiator."""

import uuid

import pytest
from dms_eventbus_client import Event
from fastapi.testclient import TestClient
from workflow_service.main import app


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "workflow-service-tests"}) as c:
        yield c


@pytest.fixture
def events(monkeypatch):
    published: list[Event] = []

    async def fake_publish(subject: str, data: bytes) -> None:
        published.append(Event.from_bytes(data))

    monkeypatch.setattr(app.state.event_bus, "publish", fake_publish)
    return published


@pytest.fixture
def people() -> dict[str, str]:
    suffix = uuid.uuid4().hex[:6]
    return {name: f"{name}-{suffix}" for name in ("ini", "bea", "ben", "cora", "dirk")}


def _as(principal: str) -> dict[str, str]:
    return {"X-DMS-Principal": principal}


def _step(kind, assignee, parallel=False, note=None):
    return {"kind": kind, "assignee_type": "principal", "assignee": assignee,
            "parallel": parallel, "note": note}  # fmt: skip


def _start(client, initiator, route, business_key=None) -> str:
    [template] = client.get("/process-definitions", params={"name": "Umlauf"}).json()
    response = client.post(
        f"/process-definitions/{template['id']}/instances",
        json={"business_key": business_key, "initial_data": {"dms_route": route}},
        headers=_as(initiator),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _route(client, instance_id, principal):
    return client.get(f"/instances/{instance_id}/route", headers=_as(principal)).json()


def _step_of(route, assignee, status="current"):
    return next(s for s in route["steps"] if s["assignee"] == assignee and s["status"] == status)


def _close(client, instance_id, step_id, principal, outcome=None, votum=None):
    return client.post(
        f"/instances/{instance_id}/route/steps/{step_id}/close",
        json={"outcome": outcome, "votum": votum},
        headers=_as(principal),
    )


def _mine(client, principal):
    return [t["instance_id"] for t in client.get(
        "/tasks", params={"eligible": "me"}, headers=_as(principal)).json()]  # fmt: skip


def test_parallel_co_signers_then_the_final_signature(client, people, events):
    p = people
    instance_id = _start(
        client,
        p["ini"],
        [
            _step("mitzeichnen", p["bea"]),
            _step("mitzeichnen", p["ben"], parallel=True),
            _step("schlusszeichnen", p["cora"]),
        ],
    )
    route = _route(client, instance_id, p["ini"])
    assert [(s["assignee"], s["position"], s["status"]) for s in route["steps"]] == [
        (p["bea"], 0, "current"),
        (p["ben"], 0, "current"),
        (p["cora"], 1, "pending"),
    ]
    # Both co-signers have it in "Meine Aufgaben"; the final signer not yet.
    assert instance_id in _mine(client, p["bea"]) and instance_id in _mine(client, p["ben"])
    assert instance_id not in _mine(client, p["cora"])
    [task] = client.get(f"/instances/{instance_id}/tasks").json()
    info = task["circulation_step"]
    assert (info["position"], info["total"]) == (1, 2) and len(info["open_steps"]) == 2

    # Nobody else closes Bea's step, and a plain task completion is refused
    # while two steps are open.
    bea_step = _step_of(route, p["bea"])
    assert _close(client, instance_id, bea_step["id"], p["ben"]).status_code == 403
    completing = client.post(
        f"/instances/{instance_id}/tasks/{task['id']}/complete", json={}, headers=_as(p["bea"])
    )
    assert completing.status_code == 422

    closed = _close(client, instance_id, bea_step["id"], p["bea"], "mitgezeichnet")
    assert closed.status_code == 200, closed.text
    # The position is still open: the engine task waits for Ben.
    assert _step_of(closed.json(), p["cora"], "pending")
    assert instance_id not in _mine(client, p["bea"])

    ben_step = _step_of(closed.json(), p["ben"])
    note = _close(client, instance_id, ben_step["id"], p["ben"], "mitgezeichnet_mit_anmerkung")
    assert note.status_code == 422 and "Votum" in note.json()["detail"]
    _close(client, instance_id, ben_step["id"], p["ben"], "mitgezeichnet_mit_anmerkung",
           "Bitte Frist in Absatz 2 prüfen.")  # fmt: skip
    route = _route(client, instance_id, p["ini"])
    cora_step = _step_of(route, p["cora"])
    assert instance_id in _mine(client, p["cora"])
    wrong = _close(client, instance_id, cora_step["id"], p["cora"], "mitgezeichnet")
    assert wrong.status_code == 422
    done = _close(client, instance_id, cora_step["id"], p["cora"], "gezeichnet")
    assert done.status_code == 200
    assert client.get(f"/instances/{instance_id}").json()["status"] == "completed"
    outcomes = [(s["assignee"], s["outcome"], s["votum"]) for s in done.json()["steps"]]
    assert outcomes == [
        (p["bea"], "mitgezeichnet", None),
        (p["ben"], "mitgezeichnet_mit_anmerkung", "Bitte Frist in Absatz 2 prüfen."),
        (p["cora"], "gezeichnet", None),
    ]
    closed_events = [e for e in events if e.event_type == "workflow.route.step_closed"]
    assert [e.payload["outcome"] for e in closed_events] == [
        "mitgezeichnet", "mitgezeichnet_mit_anmerkung", "gezeichnet",
    ]  # fmt: skip
    assert [e.payload["position_complete"] for e in closed_events] == [False, True, True]
    assert any(e.event_type == "workflow.instance.completed" for e in events)


def test_a_refusal_hands_the_route_back_and_can_be_laid_before_again(client, people):
    p = people
    instance_id = _start(
        client,
        p["ini"],
        [
            _step("mitzeichnen", p["bea"]),
            _step("mitzeichnen", p["ben"], parallel=True),
            _step("schlusszeichnen", p["cora"]),
        ],
    )
    route = _route(client, instance_id, p["ini"])
    refused = _close(client, instance_id, _step_of(route, p["bea"])["id"], p["bea"], "verweigert")
    assert refused.status_code == 422  # a refusal needs its Votum
    _close(client, instance_id, _step_of(route, p["bea"])["id"], p["bea"], "verweigert",
           "Rechtsgrundlage fehlt.")  # fmt: skip
    # Ben may still finish his co-signing before the route goes back.
    route = _route(client, instance_id, p["ini"])
    assert _step_of(route, p["ben"])["status"] == "current"
    after = _close(client, instance_id, _step_of(route, p["ben"])["id"], p["ben"], "mitgezeichnet")
    back = _step_of(after.json(), p["ini"])
    assert back["kind"] == "ruecklauf" and "Rechtsgrundlage fehlt." in back["note"]
    assert back["refers_to"] == [_step_of(after.json(), p["bea"], "done")["id"]]
    assert instance_id in _mine(client, p["ini"])
    assert _step_of(after.json(), p["cora"], "pending")

    # Revised: Bea's step comes back, then the final signature.
    again = _close(client, instance_id, back["id"], p["ini"], "erneut_vorlegen")
    assert again.status_code == 200, again.text
    second = [s for s in again.json()["steps"] if s["assignee"] == p["bea"]]
    assert [s["status"] for s in second] == ["done", "current"]
    _close(client, instance_id, second[1]["id"], p["bea"], "mitgezeichnet")
    route = _route(client, instance_id, p["ini"])
    _close(client, instance_id, _step_of(route, p["cora"])["id"], p["cora"], "gezeichnet")
    assert client.get(f"/instances/{instance_id}").json()["status"] == "completed"


def test_a_returned_route_can_be_ended(client, people):
    p = people
    instance_id = _start(
        client, p["ini"], [_step("billigen", p["dirk"]), _step("kenntnis", p["bea"])]
    )
    route = _route(client, instance_id, p["ini"])
    _close(client, instance_id, _step_of(route, p["dirk"])["id"], p["dirk"], "nicht_gebilligt",
           "Nicht so.")  # fmt: skip
    back = _step_of(_route(client, instance_id, p["ini"]), p["ini"])
    ended = _close(client, instance_id, back["id"], p["ini"], "beenden")
    assert ended.status_code == 200
    removed = next(s for s in ended.json()["steps"] if s["assignee"] == p["bea"])
    assert removed["status"] == "removed"
    assert client.get(f"/instances/{instance_id}").json()["status"] == "completed"


def test_the_versions_seen_are_recorded(client, people, monkeypatch):
    p = people

    async def document_ids(case_id):
        return ["d1", "paper"] if case_id == "case-v" else None

    async def current_versions(ids):
        return {"d1": 3}  # the paper item has none

    monkeypatch.setattr(app.state.case_client, "document_ids", document_ids)
    monkeypatch.setattr(app.state.document_client, "current_versions", current_versions)
    instance_id = _start(client, p["ini"], [_step("votum", p["bea"])], business_key="case-v")
    route = _route(client, instance_id, p["ini"])
    step = _step_of(route, p["bea"])
    assert _close(client, instance_id, step["id"], p["bea"]).status_code == 422  # Votum required
    done = _close(client, instance_id, step["id"], p["bea"], votum="Keine Bedenken.")
    [closed] = done.json()["steps"]
    assert closed["versions_seen"] == [
        {"document_id": "d1", "version_number": 3},
        {"document_id": "paper", "version_number": 0},
    ]
    assert closed["outcome"] == "erledigt"


def test_a_plain_completion_still_works_and_zeichnen_means_schlusszeichnen(client, people):
    p = people
    instance_id = _start(client, p["ini"], [_step("zeichnen", p["cora"])])
    route = _route(client, instance_id, p["ini"])
    assert route["steps"][0]["kind"] == "schlusszeichnen"
    [task] = client.get(f"/instances/{instance_id}/tasks").json()
    done = client.post(
        f"/instances/{instance_id}/tasks/{task['id']}/complete",
        json={"data": {"dms_outcome": "gezeichnet"}},
        headers=_as(p["cora"]),
    )
    assert done.status_code == 200, done.text
    assert _route(client, instance_id, p["ini"])["steps"][0]["outcome"] == "gezeichnet"


def test_editing_positions(client, people):
    p = people
    instance_id = _start(
        client, p["ini"], [_step("mitzeichnen", p["bea"]), _step("schlusszeichnen", p["cora"])]
    )

    def edit(path, body):
        route = _route(client, instance_id, p["ini"])
        response = client.request(
            "PUT" if path == "order" else "POST",
            f"/instances/{instance_id}/route/{path}",
            json={"reason": "Ergänzung", "expected_version": route["workflow_version"], **body},
            headers=_as(p["ini"]),
        )
        assert response.status_code == 200, response.text
        return response.json()

    # Ben beside Bea now; Dirk beside Cora later.
    route = edit("steps", {"step": _step("mitzeichnen", p["ben"]), "with_current": True})
    assert _step_of(route, p["ben"])["position"] == _step_of(route, p["bea"])["position"]
    route = edit("steps", {"step": _step("billigen", p["dirk"]), "parallel": True})
    pending = [(s["assignee"], s["position"]) for s in route["steps"] if s["status"] == "pending"]
    assert pending == [(p["cora"], 1), (p["dirk"], 1)]
    # Reorder: Dirk first, then Cora.
    ids = {s["assignee"]: s["id"] for s in route["steps"]}
    route = edit("order", {"groups": [[ids[p["dirk"]]], [ids[p["cora"]]]]})
    pending = [(s["assignee"], s["position"]) for s in route["steps"] if s["status"] == "pending"]
    assert pending == [(p["dirk"], 1), (p["cora"], 2)]
    # Recall needs the step when two are open.
    recall = client.post(
        f"/instances/{instance_id}/route/recall",
        json={"reason": "Urlaub", "expected_version": route["workflow_version"],
              "redirect": _step("mitzeichnen", p["ini"])},
        headers=_as(p["ini"]),
    )  # fmt: skip
    assert recall.status_code == 422 and "angeben" in recall.json()["detail"]
    route = edit("recall", {"redirect": _step("mitzeichnen", p["ini"]),
                            "step_id": ids[p["ben"]]})  # fmt: skip
    current = sorted(s["assignee"] for s in route["steps"] if s["status"] == "current")
    assert current == sorted([p["bea"], p["ini"]])


def test_closable_steps_and_who_hears_of_a_close(client, people, events):
    """P109-S4: the route tells each caller which open steps they may close,
    and `workflow.route.step_closed` names who has the folder now."""
    p = people
    instance_id = _start(
        client,
        p["ini"],
        [
            _step("mitzeichnen", p["bea"]),
            _step("mitzeichnen", p["ben"], parallel=True),
            _step("schlusszeichnen", p["cora"]),
        ],
    )
    route = _route(client, instance_id, p["bea"])
    bea_step = _step_of(route, p["bea"])
    assert route["closable"] == [{"step_id": bea_step["id"], "on_behalf_of": None}]
    assert _route(client, instance_id, p["cora"])["closable"] == []

    _close(client, instance_id, bea_step["id"], p["bea"])
    ben_step = _step_of(_route(client, instance_id, p["ben"]), p["ben"])
    _close(client, instance_id, ben_step["id"], p["ben"], "verweigert", "Zu teuer.")
    closed = [e.payload for e in events if e.event_type == "workflow.route.step_closed"]
    # Bea's close left Ben open: nobody to tell.
    assert closed[0]["notify_principals"] == [] and closed[0]["next_steps"] == []
    # Ben's refusal hands the folder back to the initiator.
    assert closed[1]["returned"] and closed[1]["notify_principals"] == [p["ini"]]
    assert closed[1]["next_steps"][0]["kind"] == "ruecklauf"
    assert closed[1]["initiator"] == p["ini"] and not closed[1]["completed"]

    # Laid before again through a plain task completion: the event is
    # published too, and names Ben for the repeated co-signature.
    [task] = client.get(f"/instances/{instance_id}/tasks").json()
    response = client.post(
        f"/instances/{instance_id}/tasks/{task['id']}/complete",
        json={"data": {"dms_outcome": "erneut_vorlegen"}},
        headers=_as(p["ini"]),
    )
    assert response.status_code == 200, response.text
    closed = [e.payload for e in events if e.event_type == "workflow.route.step_closed"]
    assert closed[2]["outcome"] == "erneut_vorlegen"
    assert closed[2]["notify_principals"] == [p["ben"]]
