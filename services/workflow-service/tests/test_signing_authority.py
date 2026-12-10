"""Signing authority on circulation routes (P109-S3, ADR 0293 Decision 2):
the Schlusszeichnung and Billigung checked against permission-service's
rule table - „i.A." by a rule, „i.V." through a delegation -, the
Zeichnungsvorbehalt of a supervisor, and deputies seeing the delegator's
tasks. permission-service's answers are recorded stand-ins here; its rule
logic has its own tests."""

import uuid

import pytest
from fastapi.testclient import TestClient
from workflow_service.main import app


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "workflow-service-tests"}) as c:
        yield c


@pytest.fixture
def people() -> dict[str, str]:
    suffix = uuid.uuid4().hex[:6]
    return {name: f"{name}-{suffix}" for name in ("ini", "sven", "leni", "dora", "chef")}


@pytest.fixture
def rules(monkeypatch, people):
    """`authorised`: who may sign; `restricted`: whether a rule applies;
    `delegations`: deputy -> [delegators]; `supervisors`: (boss, of)."""
    state = {"authorised": {people["leni"]}, "restricted": True, "delegations": {},
             "supervisors": set(), "calls": []}  # fmt: skip
    client = app.state.permission_client

    async def signing_check(principal, kind, types):
        state["calls"].append((principal, kind, types))
        ok = principal in state["authorised"] or not state["restricted"]
        return {"allowed": ok, "restricted": state["restricted"],
                "missing": [] if ok else types, "reserved": []}  # fmt: skip

    async def delegators_of(deputy):
        return state["delegations"].get(deputy, [])

    async def check_delegation(*, deputy_principal_id, delegator_principal_id, **scope):
        return delegator_principal_id in state["delegations"].get(deputy_principal_id, [])

    async def is_supervisor_of(principal, *, of_principal_id):
        return (principal, of_principal_id) in state["supervisors"]

    monkeypatch.setattr(client, "signing_check", signing_check)
    monkeypatch.setattr(client, "delegators_of", delegators_of)
    monkeypatch.setattr(client, "check_delegation", check_delegation)
    monkeypatch.setattr(client, "is_supervisor_of", is_supervisor_of)
    return state


def _as(principal):
    return {"X-DMS-Principal": principal}


def _start(client, initiator, steps):
    [template] = client.get("/process-definitions", params={"name": "Umlauf"}).json()
    route = [{"kind": k, "assignee_type": "principal", "assignee": a} for k, a in steps]
    response = client.post(
        f"/process-definitions/{template['id']}/instances",
        json={"business_key": None, "initial_data": {"dms_route": route}},
        headers=_as(initiator),
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _route(client, instance_id):
    return client.get(
        f"/instances/{instance_id}/route", headers=_as("workflow-service-tests")
    ).json()


def _open(client, instance_id, assignee):
    return next(s for s in _route(client, instance_id)["steps"]
                if s["assignee"] == assignee and s["status"] == "current")  # fmt: skip


def _close(client, instance_id, step_id, principal, **body):
    return client.post(
        f"/instances/{instance_id}/route/steps/{step_id}/close", json=body, headers=_as(principal)
    )


def test_i_a_by_rule_refused_without_and_i_v_through_a_delegation(client, people, rules):
    p = people
    # Leni is authorised: „i.A.".
    instance_id = _start(client, p["ini"], [("schlusszeichnen", p["leni"])])
    done = _close(client, instance_id, _open(client, instance_id, p["leni"])["id"], p["leni"],
                  outcome="gezeichnet")  # fmt: skip
    assert done.status_code == 200, done.text
    assert (done.json()["steps"][0]["signing_basis"], done.json()["steps"][0]["acting_for"]) == (
        "i.A.", None,
    )  # fmt: skip
    assert rules["calls"][-1][1:] == ("schlusszeichnen", [None])  # no case: every-type rules

    # Sven isn't, and stands in for nobody: refused, the step stays open.
    instance_id = _start(client, p["ini"], [("schlusszeichnen", p["sven"])])
    step_id = _open(client, instance_id, p["sven"])["id"]
    refused = _close(client, instance_id, step_id, p["sven"], outcome="gezeichnet")
    assert refused.status_code == 403 and "Keine Befugnis zur Schlusszeichnung" in refused.text
    # Giving it back needs no authority.
    back = _close(client, instance_id, step_id, p["sven"], outcome="zurueckgegeben",
                  votum="Bitte selbst zeichnen")  # fmt: skip
    assert back.status_code == 200

    # Sven stands in for Leni: „i.V. Leni".
    rules["delegations"][p["sven"]] = [p["leni"]]
    instance_id = _start(client, p["ini"], [("billigen", p["sven"])])
    done = _close(client, instance_id, _open(client, instance_id, p["sven"])["id"], p["sven"])
    assert done.status_code == 200, done.text
    step = done.json()["steps"][0]
    assert (step["outcome"], step["signing_basis"], step["acting_for"]) == (
        "gebilligt", "i.V.", p["leni"],
    )  # fmt: skip


def test_closing_on_behalf_of_the_step_s_person(client, people, rules):
    p = people
    instance_id = _start(client, p["ini"], [("schlusszeichnen", p["leni"])])
    step_id = _open(client, instance_id, p["leni"])["id"]
    # Dora may not close Leni's step on her own account, nor on Leni's
    # behalf without a delegation.
    assert _close(client, instance_id, step_id, p["dora"]).status_code == 403
    no_delegation = _close(client, instance_id, step_id, p["dora"],
                           on_behalf_of_principal_id=p["leni"])  # fmt: skip
    assert no_delegation.status_code == 403
    rules["delegations"][p["dora"]] = [p["leni"]]
    done = _close(client, instance_id, step_id, p["dora"], on_behalf_of_principal_id=p["leni"])
    assert done.status_code == 200, done.text
    step = done.json()["steps"][0]
    assert (step["closed_by"], step["signing_basis"], step["acting_for"]) == (
        p["dora"], "i.V.", p["leni"],
    )  # fmt: skip


def test_without_a_rule_nothing_is_checked_or_recorded(client, people, rules):
    rules["restricted"] = False
    p = people
    instance_id = _start(client, p["ini"], [("schlusszeichnen", p["sven"])])
    [task] = client.get(f"/instances/{instance_id}/tasks").json()
    done = client.post(
        f"/instances/{instance_id}/tasks/{task['id']}/complete",
        json={"data": {"dms_outcome": "gezeichnet"}},
        headers=_as(p["sven"]),
    )
    assert done.status_code == 200, done.text
    step = _route(client, instance_id)["steps"][0]
    assert (step["outcome"], step["signing_basis"]) == ("gezeichnet", None)


def test_a_plain_completion_is_checked_too(client, people, rules):
    p = people
    instance_id = _start(client, p["ini"], [("schlusszeichnen", p["sven"])])
    [task] = client.get(f"/instances/{instance_id}/tasks").json()
    refused = client.post(
        f"/instances/{instance_id}/tasks/{task['id']}/complete", json={}, headers=_as(p["sven"])
    )
    assert refused.status_code == 403
    assert client.get(f"/instances/{instance_id}").json()["status"] == "running"


def test_a_supervisor_reserves_the_final_signature(client, people, rules):
    p = people
    instance_id = _start(
        client, p["ini"], [("mitzeichnen", p["dora"]), ("schlusszeichnen", p["sven"])]
    )
    version = _route(client, instance_id)["workflow_version"]
    body = {"reason": "Grundsatzfrage", "expected_version": version}
    refused = client.post(f"/instances/{instance_id}/route/reserve", json=body,
                          headers=_as(p["chef"]))  # fmt: skip
    assert refused.status_code == 403
    rules["supervisors"].add((p["chef"], p["ini"]))
    reserved = client.post(f"/instances/{instance_id}/route/reserve", json=body,
                           headers=_as(p["chef"]))  # fmt: skip
    assert reserved.status_code == 200, reserved.text
    steps = [(s["kind"], s["assignee"], s["status"]) for s in reserved.json()["steps"]]
    assert ("schlusszeichnen", p["sven"], "removed") in steps
    assert ("schlusszeichnen", p["chef"], "pending") in steps
    again = client.post(
        f"/instances/{instance_id}/route/reserve",
        json={**body, "expected_version": reserved.json()["workflow_version"]},
        headers=_as(p["chef"]),
    )
    assert again.status_code == 422


def test_deputies_see_the_delegator_s_tasks(client, people, rules):
    p = people
    instance_id = _start(client, p["ini"], [("mitzeichnen", p["leni"])])

    def mine(principal):
        return {t["instance_id"]: t for t in client.get(
            "/tasks", params={"eligible": "me"}, headers=_as(principal)).json()}  # fmt: skip

    assert instance_id not in mine(p["dora"])
    rules["delegations"][p["dora"]] = [p["leni"]]
    task = mine(p["dora"])[instance_id]
    assert task["eligible"] is True and task["deputy_for"] == p["leni"]
    assert mine(p["leni"])[instance_id]["deputy_for"] is None
