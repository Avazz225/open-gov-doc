"""CMIS III (P105-S32, ADR 0287 Decision 3): query, getACL, the change log.
Against the running containers; search indexes asynchronously, so the
tests wait for a new document to be found."""

import base64
import json
import os
import time
import uuid

import httpx

CMIS_CONNECTOR_URL = os.environ.get("TEST_CMIS_CONNECTOR_URL", "http://localhost:8030")
AUTH_SERVICE_URL = os.environ.get("TEST_AUTH_SERVICE_URL", "http://localhost:8003")
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
REPO = f"{CMIS_CONNECTOR_URL}/browser/default"
ROOT = f"{REPO}/root"


def _props(response: httpx.Response) -> dict:
    assert response.status_code in (200, 201), response.text
    return response.json()["succinctProperties"]


def _folder(auth, parent=None, name=None) -> str:
    return _props(
        httpx.post(
            ROOT,
            auth=auth,
            params={"objectId": parent} if parent else {},
            data={
                "cmisaction": "createFolder",
                "propertyId[0]": "cmis:name",
                "propertyValue[0]": name or f"q-{uuid.uuid4().hex[:8]}",
            },
            timeout=30.0,
        )
    )["cmis:objectId"]


def _document(auth, folder, name) -> str:
    return _props(
        httpx.post(
            ROOT,
            auth=auth,
            params={"objectId": folder},
            data={
                "cmisaction": "createDocument",
                "propertyId[0]": "cmis:name",
                "propertyValue[0]": name,
            },
            files={"content": ("x.txt", b"Inhalt", "text/plain")},
            timeout=30.0,
        )
    )["cmis:objectId"]


def _query(auth, statement, **params):
    return httpx.get(
        REPO, auth=auth, params={"cmisselector": "query", "q": statement, **params}, timeout=120.0
    )


def _wait_indexed(auth, marker: str, count: int) -> None:
    for _ in range(40):
        found = _query(
            auth, f"SELECT cmis:name FROM cmis:document WHERE cmis:name LIKE '{marker}%'"
        ).json()
        if found.get("numItems", 0) >= count:
            return
        time.sleep(0.5)
    raise AssertionError(f"search-service didn't index {marker} within 20 s")


def _sub(username, password) -> str:
    token = httpx.post(
        f"{AUTH_SERVICE_URL}/login", json={"username": username, "password": password}
    ).json()["access_token"]
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"]


def test_query_on_documents_and_folders(real_user):
    marker = f"qmark{uuid.uuid4().hex[:6]}"
    top = _folder(real_user)
    sub = _folder(real_user, parent=top, name=f"{marker}-ordner")
    first = _document(real_user, top, f"{marker}-a.txt")
    second = _document(real_user, top, f"{marker}-b.txt")
    deep = _document(real_user, sub, f"{marker}-c.txt")
    _wait_indexed(real_user, marker, 3)

    in_folder = _query(
        real_user,
        f"SELECT cmis:name FROM cmis:document WHERE IN_FOLDER('{top}') "
        f"AND cmis:name LIKE '{marker}%' ORDER BY cmis:name DESC",
    ).json()
    assert [r["succinctProperties"]["cmis:objectId"] for r in in_folder["results"]] == [
        second,
        first,
    ]
    assert set(in_folder["results"][0]["succinctProperties"]) == {
        "cmis:objectId",
        "cmis:baseTypeId",
        "cmis:objectTypeId",
        "cmis:name",
    }

    in_tree = _query(
        real_user,
        f"SELECT * FROM cmis:document WHERE IN_TREE('{top}') AND cmis:name LIKE '{marker}%'",
    ).json()
    assert {r["succinctProperties"]["cmis:objectId"] for r in in_tree["results"]} == {
        first,
        second,
        deep,
    }
    assert "cmis:contentStreamLength" in in_tree["results"][0]["succinctProperties"]

    page = _query(
        real_user,
        f"SELECT cmis:name FROM cmis:document WHERE cmis:name LIKE '{marker}%'",
        maxItems=2,
    ).json()
    assert len(page["results"]) == 2 and page["hasMoreItems"] is True and page["numItems"] == 3

    negated = _query(
        real_user,
        f"SELECT cmis:name FROM cmis:document WHERE cmis:name LIKE '{marker}%' "
        f"AND NOT cmis:name IN ('{marker}-a.txt', '{marker}-b.txt')",
    ).json()
    assert [r["succinctProperties"]["cmis:objectId"] for r in negated["results"]] == [deep]

    contains = _query(
        real_user, f"SELECT cmis:name FROM cmis:document WHERE CONTAINS('{marker}*')"
    ).json()
    assert {first, second, deep} <= {
        r["succinctProperties"]["cmis:objectId"] for r in contains["results"]
    }

    folders = _query(
        real_user, f"SELECT cmis:name FROM cmis:folder WHERE IN_FOLDER('{top}')"
    ).json()
    assert [r["succinctProperties"]["cmis:objectId"] for r in folders["results"]] == [sub]

    posted = httpx.post(
        REPO,
        auth=real_user,
        data={
            "cmisaction": "query",
            "statement": f"SELECT cmis:name FROM cmis:folder WHERE IN_FOLDER('{top}')",
        },
        timeout=120.0,
    )
    assert posted.status_code == 200 and posted.json()["numItems"] == 1

    assert _query(real_user, "SELECT ogdoc:Gibtsnicht FROM cmis:document").status_code == 400
    joined = _query(real_user, "SELECT * FROM cmis:document JOIN cmis:folder")
    assert joined.status_code == 405 and joined.json()["exception"] == "notSupported"
    assert (
        _query(real_user, "SELECT * FROM cmis:document", searchAllVersions="true").status_code
        == 400
    )


def test_acl(real_user, second_real_user):
    folder = _folder(real_user)
    role_id = next(
        r["id"]
        for r in httpx.get(f"{PERMISSION_SERVICE_URL}/roles").json()
        if r["name"] == "teamspace-member"
    )
    second = _sub(*second_real_user)
    created = httpx.post(
        f"{PERMISSION_SERVICE_URL}/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": second,
            "role_id": role_id,
            "resource_id": folder,
        },
    ).json()
    try:
        acl = httpx.get(
            ROOT, auth=real_user, params={"objectId": folder, "cmisselector": "acl"}, timeout=60.0
        )
        assert acl.status_code == 200, acl.text
        aces = {
            (a["principal"]["principalId"], a["isDirect"]): a["permissions"]
            for a in acl.json()["aces"]
        }
        assert {"cmis:read", "cmis:write"} <= set(aces[(second, True)])
        assert "cmis:read" in aces[("anyone", False)]
        assert all(p.startswith("cmis:") for ps in aces.values() for p in ps)
        extended = httpx.get(
            ROOT,
            auth=real_user,
            params={"objectId": folder, "cmisselector": "acl", "onlyBasicPermissions": "false"},
            timeout=60.0,
        ).json()
        rights = {p for a in extended["aces"] for p in a["permissions"]}
        assert "ogdoc:folder.read" in rights
        assert all(p.startswith(("cmis:", "ogdoc:folder.", "ogdoc:document.")) for p in rights)
        actions = httpx.get(
            ROOT,
            auth=real_user,
            params={"objectId": folder, "cmisselector": "allowableActions"},
            timeout=60.0,
        ).json()
        assert actions["canGetACL"] is True and actions["canApplyACL"] is False
        info = httpx.get(REPO, auth=real_user, timeout=60.0).json()
        assert info["capabilities"]["capabilityACL"] == "discover"
        assert info["principalIdAnyone"] == "anyone"
    finally:
        httpx.delete(
            f"{PERMISSION_SERVICE_URL}/role-assignments/{created['role_assignment']['id']}"
        )


def test_change_log(real_user):
    token = httpx.get(REPO, auth=real_user, timeout=60.0).json()["latestChangeLogToken"]
    folder = _folder(real_user)
    doc = _document(real_user, folder, f"change-{uuid.uuid4().hex[:6]}.txt")
    deleted = httpx.post(
        ROOT, auth=real_user, data={"cmisaction": "delete", "objectId": doc}, timeout=30.0
    )
    assert deleted.status_code == 200

    seen: dict[str, set[str]] = {}
    for _ in range(40):
        changes = httpx.get(
            REPO,
            auth=real_user,
            params={"cmisselector": "contentChanges", "changeLogToken": token, "maxItems": 1000},
            timeout=120.0,
        ).json()
        for entry in changes["objects"]:
            seen.setdefault(entry["succinctProperties"]["cmis:objectId"], set()).add(
                entry["changeEventInfo"]["changeType"]
            )
        if "deleted" in seen.get(doc, set()) and folder in seen:
            break
        time.sleep(0.5)
    assert "created" in seen.get(folder, set())
    assert "deleted" in seen.get(doc, set())
    # Tokens are inclusive: the next page starts with the last entry delivered.
    first = httpx.get(
        REPO,
        auth=real_user,
        params={"cmisselector": "contentChanges", "changeLogToken": token, "maxItems": 1},
        timeout=60.0,
    ).json()
    again = httpx.get(
        REPO,
        auth=real_user,
        params={
            "cmisselector": "contentChanges",
            "changeLogToken": first["changeLogToken"],
            "maxItems": 2,
        },
        timeout=60.0,
    ).json()
    if first["objects"] and first["hasMoreItems"]:
        assert again["objects"][0] == first["objects"][0]
    gone = httpx.get(
        ROOT, auth=real_user, params={"objectId": doc, "cmisselector": "object"}, timeout=30.0
    )
    assert gone.status_code == 404
    assert int(changes["changeLogToken"]) > int(token)
    info = httpx.get(REPO, auth=real_user, timeout=60.0).json()
    assert info["capabilities"]["capabilityChanges"] == "objectidsonly"
    bad = httpx.get(
        REPO,
        auth=real_user,
        params={"cmisselector": "contentChanges", "changeLogToken": "x"},
        timeout=60.0,
    )
    assert bad.status_code == 400


def test_property_forms(real_user):
    folder = _folder(real_user)
    full = httpx.get(
        ROOT, auth=real_user, params={"objectId": folder, "cmisselector": "object"}, timeout=30.0
    )
    body = full.json()
    assert body["properties"]["cmis:name"]["type"] == "string"
    assert body["properties"]["cmis:name"]["value"] == body["succinctProperties"]["cmis:name"]
    succinct = httpx.get(
        ROOT,
        auth=real_user,
        params={"objectId": folder, "cmisselector": "object", "succinct": "true"},
        timeout=30.0,
    ).json()
    assert "properties" not in succinct
    filtered = httpx.get(
        ROOT,
        auth=real_user,
        params={"objectId": folder, "cmisselector": "object", "filter": "cmis:name"},
        timeout=30.0,
    ).json()
    assert set(filtered["succinctProperties"]) == {
        "cmis:name",
        "cmis:objectId",
        "cmis:baseTypeId",
        "cmis:objectTypeId",
    }
    assert set(filtered["properties"]) == set(filtered["succinctProperties"])
    with_actions = httpx.get(
        ROOT,
        auth=real_user,
        params={"objectId": folder, "cmisselector": "parent", "includeAllowableActions": "true"},
        timeout=30.0,
    ).json()
    assert with_actions["allowableActions"]["canGetChildren"] is True
    props = httpx.get(
        ROOT,
        auth=real_user,
        params={"objectId": folder, "cmisselector": "properties"},
        timeout=30.0,
    ).json()
    assert (
        props["cmis:objectId"]["value"] == folder
        and props["cmis:creationDate"]["type"] == "datetime"
    )
