"""CMIS I (P105-S30, ADR 0287 Decision 3): the principal id, navigation
(paging, descendants, folderTree, parents), the version series, check-in
with properties or without content, the checked-out list, allowable actions
and renditions. Against the running containers, like test_cmis.py."""

import base64
import json
import os
import time
import uuid

import httpx

CMIS_CONNECTOR_URL = os.environ.get("TEST_CMIS_CONNECTOR_URL", "http://localhost:8030")
AUTH_SERVICE_URL = os.environ.get("TEST_AUTH_SERVICE_URL", "http://localhost:8003")
REPO = f"{CMIS_CONNECTOR_URL}/browser/default"
ROOT = f"{REPO}/root"


def _get(auth, **params) -> httpx.Response:
    return httpx.get(ROOT, auth=auth, params=params, timeout=30.0)


def _post(auth, files=None, params=None, **data) -> httpx.Response:
    return httpx.post(ROOT, auth=auth, params=params or {}, data=data, files=files, timeout=30.0)


def _props(response: httpx.Response) -> dict:
    assert response.status_code in (200, 201), response.text
    return response.json()["succinctProperties"]


def _folder(auth, parent: str | None = None, name: str | None = None) -> dict:
    return _props(
        _post(
            auth,
            params={"objectId": parent} if parent else None,
            cmisaction="createFolder",
            **{
                "propertyId[0]": "cmis:name",
                "propertyValue[0]": name or f"f-{uuid.uuid4().hex[:8]}",
            },
        )
    )


def _document(auth, folder: str, content: bytes = b"Version 1", name: str | None = None) -> dict:
    return _props(
        _post(
            auth,
            params={"objectId": folder},
            files={"content": ("d.txt", content, "text/plain")},
            cmisaction="createDocument",
            **{
                "propertyId[0]": "cmis:name",
                "propertyValue[0]": name or f"d-{uuid.uuid4().hex[:8]}.txt",
            },
        )
    )


def _sub(username: str, password: str) -> str:
    token = httpx.post(
        f"{AUTH_SERVICE_URL}/login", json={"username": username, "password": password}
    ).json()["access_token"]
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"]


def test_the_actor_is_the_principal_id_not_the_username(real_user):
    folder = _folder(real_user)
    assert folder["cmis:createdBy"] == _sub(*real_user)
    assert folder["cmis:createdBy"] != real_user[0]


def test_children_paging_and_path_segments(real_user):
    folder = _folder(real_user)["cmis:objectId"]
    names = sorted(f"p{i}-{uuid.uuid4().hex[:4]}.txt" for i in range(3))
    for name in names:
        _document(real_user, folder, name=name)
    first = _get(real_user, objectId=folder, cmisselector="children", maxItems=2).json()
    assert first["numItems"] == 3 and first["hasMoreItems"] is True and len(first["objects"]) == 2
    rest = _get(real_user, objectId=folder, cmisselector="children", maxItems=2, skipCount=2).json()
    assert rest["hasMoreItems"] is False and len(rest["objects"]) == 1
    segments = {o["pathSegment"] for o in first["objects"] + rest["objects"]}
    assert segments == set(names)


def test_descendants_folder_tree_and_parents(real_user):
    top = _folder(real_user)
    sub = _folder(real_user, parent=top["cmis:objectId"], name="Unterordner")
    doc = _document(real_user, sub["cmis:objectId"], name="tief.txt")

    tree = _get(
        real_user, objectId=top["cmis:objectId"], cmisselector="descendants", depth=-1
    ).json()
    assert len(tree) == 1
    node = tree[0]
    assert node["object"]["pathSegment"] == "Unterordner"
    assert node["children"][0]["object"]["object"]["succinctProperties"]["cmis:name"] == "tief.txt"

    shallow = _get(
        real_user, objectId=top["cmis:objectId"], cmisselector="descendants", depth=1
    ).json()
    assert shallow[0]["children"] == []

    _document(real_user, top["cmis:objectId"], name="oben.txt")
    folders_only = _get(real_user, objectId=top["cmis:objectId"], cmisselector="foldertree").json()
    assert [n["object"]["pathSegment"] for n in folders_only] == ["Unterordner"]

    parents = _get(real_user, objectId=doc["cmis:objectId"], cmisselector="parents").json()
    assert parents[0]["relativePathSegment"] == "tief.txt"
    assert parents[0]["object"]["succinctProperties"]["cmis:objectId"] == sub["cmis:objectId"]
    parent = _get(real_user, objectId=sub["cmis:objectId"], cmisselector="parent").json()
    assert parent["succinctProperties"]["cmis:objectId"] == top["cmis:objectId"]
    root_parent = _get(real_user, cmisselector="parent")
    assert root_parent.status_code == 400
    assert (
        _get(
            real_user, objectId=top["cmis:objectId"], cmisselector="descendants", depth=0
        ).status_code
        == 400
    )


def test_version_series(real_user):
    folder = _folder(real_user)["cmis:objectId"]
    doc = _document(real_user, folder, content=b"Version 1")
    doc_id = doc["cmis:objectId"]
    for text in (b"Version 2", b"Version 3"):
        _props(
            _post(
                real_user,
                files={"content": ("d.txt", text, "text/plain")},
                cmisaction="setContent",
                objectId=doc_id,
            )
        )

    versions = _get(real_user, objectId=doc_id, cmisselector="versions").json()
    labels = [v["succinctProperties"]["cmis:versionLabel"] for v in versions]
    assert labels == ["3", "2", "1"]
    assert versions[0]["succinctProperties"]["cmis:objectId"] == doc_id
    assert versions[0]["succinctProperties"]["cmis:isLatestVersion"] is True
    first_id = versions[2]["succinctProperties"]["cmis:objectId"]
    assert first_id == f"{doc_id};1"
    assert {v["succinctProperties"]["cmis:versionSeriesId"] for v in versions} == {doc_id}

    old = _props(_get(real_user, objectId=first_id, cmisselector="object"))
    assert old["cmis:isLatestVersion"] is False and old["cmis:isImmutable"] is True
    assert _get(real_user, objectId=first_id, cmisselector="content").content == b"Version 1"
    assert _get(real_user, objectId=doc_id).content == b"Version 3"
    latest = _props(
        _get(real_user, objectId=first_id, cmisselector="object", returnVersion="latest")
    )
    assert latest["cmis:objectId"] == doc_id

    refused = _post(
        real_user,
        cmisaction="update",
        objectId=first_id,
        **{"propertyId[0]": "cmis:name", "propertyValue[0]": "neu.txt"},
    )
    assert refused.status_code == 409 and refused.json()["exception"] == "versioning"
    assert _get(real_user, objectId=f"{doc_id};99", cmisselector="object").status_code == 404


def test_contentless_check_in_with_properties_and_checked_out_list(real_user):
    folder = _folder(real_user)["cmis:objectId"]
    doc = _document(real_user, folder, content=b"bleibt")
    doc_id = doc["cmis:objectId"]

    assert _post(real_user, cmisaction="checkOut", objectId=doc_id).status_code == 201
    listed = httpx.get(REPO, auth=real_user, params={"cmisselector": "checkedout"}, timeout=30.0)
    ids = [o["succinctProperties"]["cmis:objectId"] for o in listed.json()["objects"]]
    assert doc_id in ids
    in_folder = _get(real_user, objectId=folder, cmisselector="checkedout").json()
    assert [o["succinctProperties"]["cmis:objectId"] for o in in_folder["objects"]] == [doc_id]

    actions = _get(real_user, objectId=doc_id, cmisselector="allowableActions").json()
    assert actions["canCheckIn"] is True and actions["canCheckOut"] is False

    checked_in = _props(
        _post(
            real_user,
            cmisaction="checkIn",
            objectId=doc_id,
            checkinComment="nur umbenannt",
            **{"propertyId[0]": "cmis:name", "propertyValue[0]": "umbenannt.txt"},
        )
    )
    assert checked_in["cmis:name"] == "umbenannt.txt"
    assert checked_in["cmis:versionLabel"] == "2"
    assert checked_in["cmis:isVersionSeriesCheckedOut"] is False
    assert _get(real_user, objectId=doc_id).content == b"bleibt"
    versions = _get(real_user, objectId=doc_id, cmisselector="versions").json()
    assert versions[0]["succinctProperties"]["cmis:checkinComment"] == "nur umbenannt"

    listed = httpx.get(REPO, auth=real_user, params={"cmisselector": "checkedout"}, timeout=30.0)
    ids = [o["succinctProperties"]["cmis:objectId"] for o in listed.json()["objects"]]
    assert doc_id not in ids


def test_allowable_actions(real_user):
    folder = _folder(real_user)
    doc = _document(real_user, folder["cmis:objectId"])
    actions = _get(real_user, objectId=doc["cmis:objectId"], cmisselector="allowableActions").json()
    assert actions["canGetContentStream"] is True
    assert actions["canCheckOut"] is True and actions["canCheckIn"] is False
    assert actions["canApplyACL"] is False

    children = _get(
        real_user,
        objectId=folder["cmis:objectId"],
        cmisselector="children",
        includeAllowableActions="true",
    ).json()
    assert children["objects"][0]["object"]["allowableActions"]["canGetProperties"] is True

    root = _get(real_user, cmisselector="allowableActions").json()
    assert root["canGetFolderParent"] is False and root["canGetChildren"] is True

    info = httpx.get(REPO, auth=real_user, timeout=30.0).json()
    assert info["capabilities"]["capabilityGetDescendants"] is True
    assert info["capabilities"]["capabilityRenditions"] == "read"


def test_renditions_list_and_stream(real_user):
    folder = _folder(real_user)["cmis:objectId"]
    doc = _document(real_user, folder, content=b"Ein Text, der als PDF gerendert wird.")
    renditions: list = []
    for _ in range(40):
        renditions = _get(
            real_user, objectId=doc["cmis:objectId"], cmisselector="renditions"
        ).json()
        # Since P107-S1 a text file also gets its substitute text, which is
        # ready before the PDF view: wait for the PDF.
        if any(r["mimetype"] == "application/pdf" for r in renditions):
            break
        time.sleep(1)
    assert renditions, "rendering-service made no rendition within 40 s"
    pdf = next(r for r in renditions if r["mimetype"] == "application/pdf")
    stream = _get(
        real_user, objectId=doc["cmis:objectId"], cmisselector="content", streamId=pdf["streamId"]
    )
    assert stream.status_code == 200 and stream.content.startswith(b"%PDF")
    unknown = _get(
        real_user, objectId=doc["cmis:objectId"], cmisselector="content", streamId="nope"
    )
    assert unknown.status_code == 404


def test_a_refusal_behind_is_a_cmis_error_not_a_500(real_user, second_real_user):
    """Rights apply through CMIS (the principal id is passed since P105-S30);
    a refused call answers with a CMIS error."""
    folder = _folder(real_user)["cmis:objectId"]
    unknown = _get(real_user, objectId=str(uuid.uuid4()), cmisselector="object")
    assert unknown.status_code == 404 and unknown.json()["exception"] == "objectNotFound"
    assert _get(second_real_user, objectId=folder, cmisselector="children").status_code == 200
