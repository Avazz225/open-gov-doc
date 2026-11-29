"""Document annotations (P102-S2, ADR 0275): visibility, rights, replies,
resolve, takeover with re-anchoring, lifecycle, W3C output and page images
of any version. Against the running permission-service (the role
"everyone" grants `document.annotate` since this session's seed step)."""

import os
import uuid
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from document_service import annotations
from document_service.main import app
from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")
ROLE_ADMIN_PRINCIPAL_ID = "document-service-test-role-admin"


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "document-service-tests"}) as c:
        yield c


def _pdf(text: str = "Vertrag") -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(200, 200))
    c.drawString(10, 100, text)
    c.showPage()
    c.drawString(10, 100, "Seite zwei")
    c.showPage()
    c.save()
    return buf.getvalue()


def _png() -> bytes:
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, format="PNG")
    return buf.getvalue()


def _upload(client, content=None, filename="akte.pdf", content_type="application/pdf"):
    response = client.post(
        "/documents",
        data={"title": "Anmerkungen", "created_by": "alice"},
        files={"file": (filename, content or _pdf(), content_type)},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _as(user: str) -> dict:
    return {"X-DMS-Principal": user, "X-DMS-Username": user}


def _note(client, document_id, user, **overrides):
    body = {
        "page": 1,
        "kind": "note",
        "rects": [{"x": 10, "y": 10, "w": 2, "h": 2}],
        "body": "Bitte prüfen",
        **overrides,
    }
    return client.post(f"/documents/{document_id}/annotations", json=body, headers=_as(user))


def _user() -> str:
    return f"anno-{uuid.uuid4().hex[:8]}"


def _group_with(member: str) -> str:
    admin = {"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID}
    group = httpx.post(
        f"{PERMISSION_SERVICE_URL}/groups",
        json={"name": f"anno-group-{uuid.uuid4().hex[:6]}", "description": ""},
        headers=admin,
        timeout=30,
    )
    group.raise_for_status()
    httpx.post(
        f"{PERMISSION_SERVICE_URL}/groups/{group.json()['id']}/members",
        json={"principal_id": member},
        headers=admin,
        timeout=30,
    ).raise_for_status()
    return group.json()["id"]


def _grant_role(principal: str, role_name: str) -> None:
    roles = httpx.get(f"{PERMISSION_SERVICE_URL}/roles", timeout=30).json()
    role_id = next(r["id"] for r in roles if r["name"] == role_name)
    httpx.post(
        f"{PERMISSION_SERVICE_URL}/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": principal,
            "role_id": role_id,
            "resource_id": "root",
        },
        timeout=30,
    ).raise_for_status()


def _list(client, document_id, user, **params):
    response = client.get(f"/documents/{document_id}/annotations", params=params, headers=_as(user))
    assert response.status_code == 200, response.text
    return response.json()


# --- Pure helpers -------------------------------------------------------------------


def test_checks_reject_what_cannot_be_stored():
    with pytest.raises(annotations.AnnotationError):
        annotations.check_rects([{"x": 90, "y": 0, "w": 20, "h": 5}])
    with pytest.raises(annotations.AnnotationError):
        annotations.check_rects([{"x": 1, "y": 1, "w": 1, "h": 1}] * 51)
    rect = [{"x": 1, "y": 1, "w": 1, "h": 1}]
    for bad in (
        {"kind": "note", "rects": rect, "body": " "},
        {"kind": "note", "rects": rect * 2, "body": "x"},
        {"kind": "highlight", "rects": [], "body": ""},
        {"kind": "area", "rects": rect, "body": "", "visibility": "group"},
        {"kind": "area", "rects": rect, "body": "", "color": "black"},
    ):
        values = {"color": None, "visibility": "private", "group_id": None, **bad}
        with pytest.raises(annotations.AnnotationError):
            annotations.check_new(**values)


def test_a_quote_is_found_on_the_same_page_first_then_the_neighbours():
    def page(number, words):
        return {
            "page_number": number,
            "width": 1000,
            "height": 2000,
            "words": [
                {"text": t, "left": 100 * i, "top": 200, "width": 90, "height": 40}
                for i, t in enumerate(words)
            ],
        }

    pages = [
        page(1, ["Die", "Frist", "endet"]),
        page(2, ["Andere", "Seite"]),
        page(3, ["Ende:", "die", "FRIST,", "endet"]),
    ]
    assert annotations.reanchor("Frist endet", 1, pages)[0] == 1
    # Page 1 is as near as page 3 and searched first; case and punctuation
    # don't count.
    number, rects = annotations.reanchor("ende die frist", 2, pages)
    assert number == 3
    assert rects[1] == {"x": 10.0, "y": 10.0, "w": 9.0, "h": 2.0}
    assert annotations.reanchor("gibt es nicht", 1, pages) is None


def test_the_w3c_form_carries_page_rectangle_quote_and_text():
    now = datetime.now(UTC)
    row = SimpleNamespace(
        id="a1",
        document_id="d1",
        version_number=2,
        page=3,
        kind="highlight",
        rects=[{"x": 1.5, "y": 2, "w": 30, "h": 4}],
        quote="Frist endet",
        body="Wirklich?",
        author="alice",
        parent_id=None,
        created_at=now,
        updated_at=now,
    )
    w3c = annotations.to_w3c(row)
    assert w3c["motivation"] == "highlighting"
    assert w3c["target"]["source"] == "urn:og-doc:document:d1:v2"
    fragment, quote = w3c["target"]["selector"]
    assert fragment["value"] == "page=3&xywh=percent:1.5,2,30,4"
    assert quote == {"type": "TextQuoteSelector", "exact": "Frist endet"}
    assert w3c["body"]["value"] == "Wirklich?"


# --- Visibility and rights ------------------------------------------------------------


def test_visibility_private_group_and_all(client):
    alice, bob, carla = _user(), _user(), _user()
    group = _group_with(bob)
    document_id = _upload(client)
    # Sharing with a group needs membership.
    assert _note(client, document_id, alice, visibility="group", group_id=group).status_code == 403

    private = _note(client, document_id, alice, body="nur ich").json()
    shared = _note(client, document_id, alice, body="alle", visibility="all").json()
    team = _note(client, document_id, bob, body="Team", visibility="group", group_id=group)
    assert team.status_code == 201, team.text
    assert shared["can_edit"] and shared["can_reply"]

    seen = {
        who: {a["body"] for a in _list(client, document_id, who)["items"]}
        for who in (alice, bob, carla)
    }
    assert seen[alice] == {"nur ich", "alle"}
    assert seen[bob] == {"alle", "Team"}
    assert seen[carla] == {"alle"}
    # An unseen note doesn't exist for others.
    response = client.patch(
        f"/documents/{document_id}/annotations/{private['id']}",
        json={"body": "x"},
        headers=_as(bob),
    )
    assert response.status_code == 404


def test_sharing_needs_document_annotate_private_does_not(client, monkeypatch):
    user = _user()
    document_id = _upload(client)
    permission_client = app.state.permission_client
    original = permission_client.check

    async def without_annotate(**kwargs):
        if kwargs["permission"] == "document.annotate":
            return False
        return await original(**kwargs)

    monkeypatch.setattr(permission_client, "check", without_annotate)
    assert _note(client, document_id, user, visibility="all").status_code == 403
    private = _note(client, document_id, user)
    assert private.status_code == 201
    listing = _list(client, document_id, user)
    assert listing["can_share"] is False
    # Replying to one's own private note needs no right of its own.
    reply = client.post(
        f"/documents/{document_id}/annotations/{private.json()['id']}/replies",
        json={"body": "Nachtrag"},
        headers=_as(user),
    )
    assert reply.status_code == 201


def test_only_the_author_changes_a_moderator_may_delete_a_shared_one(client):
    alice, bob, moderator = _user(), _user(), _user()
    _grant_role(moderator, "domain-admin-annotations")
    document_id = _upload(client)
    shared = _note(client, document_id, alice, visibility="all").json()
    private = _note(client, document_id, moderator).json()
    url = f"/documents/{document_id}/annotations/{shared['id']}"

    assert client.patch(url, json={"body": "fremd"}, headers=_as(bob)).status_code == 403
    assert client.delete(url, headers=_as(bob)).status_code == 403
    changed = client.patch(url, json={"body": "neu", "color": "green"}, headers=_as(alice))
    assert changed.status_code == 200 and changed.json()["color"] == "green"
    as_moderator = {a["id"]: a for a in _list(client, document_id, moderator)["items"]}
    assert as_moderator[shared["id"]]["can_delete"] and not as_moderator[shared["id"]]["can_edit"]
    assert client.delete(url, headers=_as(moderator)).status_code == 204
    assert [a["id"] for a in _list(client, document_id, alice)["items"]] == []
    assert private["id"] in as_moderator


# --- Replies, resolve, W3C ---------------------------------------------------------------


def test_replies_one_level_resolve_reopen_and_w3c(client):
    alice, bob = _user(), _user()
    document_id = _upload(client)
    root = _note(client, document_id, alice, visibility="all").json()
    replies_url = f"/documents/{document_id}/annotations/{root['id']}/replies"
    reply = client.post(replies_url, json={"body": "Erledigt?"}, headers=_as(bob)).json()
    assert reply["parent_id"] == root["id"] and reply["visibility"] == "all"
    # A reply to a reply lands on the root.
    deeper = client.post(
        f"/documents/{document_id}/annotations/{reply['id']}/replies",
        json={"body": "Ja"},
        headers=_as(alice),
    ).json()
    assert deeper["parent_id"] == root["id"]

    resolve = f"/documents/{document_id}/annotations/{root['id']}/resolve"
    resolved = client.post(resolve, headers=_as(bob))
    assert resolved.status_code == 200 and resolved.json()["resolved_by"] == bob
    assert len(resolved.json()["replies"]) == 2
    assert client.post(resolve, headers=_as(bob)).status_code == 409
    assert _list(client, document_id, alice, state="open")["items"] == []
    assert len(_list(client, document_id, alice, state="resolved")["items"]) == 1
    assert len(_list(client, document_id, alice, q="erledigt")["items"]) == 1  # found in a reply
    reopen = client.post(
        f"/documents/{document_id}/annotations/{root['id']}/reopen", headers=_as(alice)
    )
    assert reopen.json()["resolved_at"] is None

    w3c = _list(client, document_id, alice, format="w3c")
    assert w3c["type"] == "AnnotationCollection" and w3c["total"] == 3
    assert w3c["items"][1]["motivation"] == "replying"
    assert w3c["items"][1]["target"] == f"urn:og-doc:annotation:{root['id']}"

    # Deleting the root takes the replies along.
    client.delete(f"/documents/{document_id}/annotations/{root['id']}", headers=_as(alice))
    assert _list(client, document_id, bob)["items"] == []


# --- Versions -------------------------------------------------------------------------


def _new_version(client, document_id):
    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1},
        files={"file": ("akte.pdf", _pdf("Neu"), "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201, response.text


def test_annotations_stay_with_their_version_until_taken_over(client, monkeypatch):
    alice = _user()
    document_id = _upload(client)
    area = _note(
        client, document_id, alice, kind="area", body="", rects=[{"x": 5, "y": 5, "w": 20, "h": 10}]
    ).json()
    mark = _note(
        client,
        document_id,
        alice,
        kind="highlight",
        body="",
        rects=[{"x": 1, "y": 1, "w": 5, "h": 1}],
        quote="Die Frist",
    ).json()
    lost = _note(
        client,
        document_id,
        alice,
        kind="highlight",
        body="",
        rects=[{"x": 1, "y": 3, "w": 5, "h": 1}],
        quote="gibt es nicht mehr",
    ).json()
    _new_version(client, document_id)
    assert _list(client, document_id, alice, version=2)["items"] == []
    assert len(_list(client, document_id, alice, version=1)["items"]) == 3

    async def ocr_pages(**kwargs):
        assert kwargs["version_number"] == 2
        return [
            {
                "page_number": 2,
                "width": 100,
                "height": 100,
                "words": [
                    {"text": "Die", "left": 10, "top": 50, "width": 8, "height": 3},
                    {"text": "Frist", "left": 20, "top": 50, "width": 12, "height": 3},
                ],
            }
        ]

    monkeypatch.setattr(app.state.ocr_client, "pages", ocr_pages)

    def take_over(annotation):
        return client.post(
            f"/documents/{document_id}/annotations/{annotation['id']}/take-over",
            json={},
            headers=_as(alice),
        )

    kept = take_over(area).json()
    assert kept["version_number"] == 2 and kept["anchor_status"] == "kept"
    assert kept["rects"] == area["rects"] and kept["copied_from_id"] == area["id"]
    assert kept["created_at"] == area["created_at"]  # written then, taken over now
    found = take_over(mark).json()
    assert found["anchor_status"] == "found" and found["page"] == 2
    assert found["rects"][1] == {"x": 20.0, "y": 50.0, "w": 12.0, "h": 3.0}
    not_found = take_over(lost).json()
    assert not_found["anchor_status"] == "not_found" and not_found["rects"] == lost["rects"]
    assert take_over(area).status_code == 409  # once per version

    # Placed again by hand: no longer flagged.
    placed = client.patch(
        f"/documents/{document_id}/annotations/{not_found['id']}",
        json={"rects": [{"x": 2, "y": 2, "w": 5, "h": 1}], "quote": "neue Stelle"},
        headers=_as(alice),
    ).json()
    assert placed["anchor_status"] == "kept" and placed["quote"] == "neue Stelle"
    assert len(_list(client, document_id, alice, version=1)["items"]) == 3  # originals stay


# --- Lifecycle --------------------------------------------------------------------------


def test_a_trashed_document_hides_its_annotations_and_restores_them(client):
    alice = _user()
    document_id = _upload(client)
    _note(client, document_id, alice)
    trash = client.post(
        f"/documents/{document_id}/trash", json={}, headers={"X-DMS-Principal": "alice"}
    )
    assert trash.status_code == 200, trash.text
    hidden = client.get(f"/documents/{document_id}/annotations", headers=_as(alice))
    assert hidden.status_code == 404
    assert _note(client, document_id, alice).status_code == 404
    restored = client.post(
        f"/documents/{document_id}/restore", json={}, headers={"X-DMS-Principal": "alice"}
    )
    assert restored.status_code == 200, restored.text
    assert len(_list(client, document_id, alice)["items"]) == 1


def test_the_limit_per_version(client, monkeypatch):
    alice = _user()
    document_id = _upload(client)
    monkeypatch.setattr(annotations, "MAX_PER_VERSION", 2)
    assert _note(client, document_id, alice).status_code == 201
    assert _note(client, document_id, alice).status_code == 201
    response = _note(client, document_id, alice)
    assert response.status_code == 422 and "Höchstens 2" in response.json()["detail"]


# --- Page images ------------------------------------------------------------------------


def test_page_images_of_a_pdf_and_of_an_image(client):
    alice = _user()
    pdf_id = _upload(client)
    pages = client.get(f"/documents/{pdf_id}/versions/1/pages", headers=_as(alice))
    assert pages.json() == {"page_count": 2, "source": "original"}
    image = client.get(f"/documents/{pdf_id}/versions/1/pages/2/image", headers=_as(alice))
    assert image.status_code == 200 and image.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert "max-age" in image.headers["cache-control"]

    png_id = _upload(client, content=_png(), filename="scan.png", content_type="image/png")
    assert client.get(f"/documents/{png_id}/versions/1/pages", headers=_as(alice)).json() == {
        "page_count": 1,
        "source": "image",
    }
    assert (
        client.get(f"/documents/{png_id}/versions/1/pages/2/image", headers=_as(alice)).status_code
        == 404
    )
    assert (
        client.get(f"/documents/{pdf_id}/versions/9/pages", headers=_as(alice)).status_code == 404
    )


# --- Events -------------------------------------------------------------------------------


def test_events_carry_no_text_and_the_principal_as_actor(client, monkeypatch):
    """Decision 7: private notes are personal, the audit trail is read by
    many. A reply names the root's author for the notification."""
    import document_service.main as main

    events = []

    async def capture(event_type, subject, payload, actor=None, on_behalf_of=None):
        events.append((event_type, subject, payload, actor))

    alice, bob = _user(), _user()
    document_id = _upload(client)
    monkeypatch.setattr(main, "publish_event", capture)
    root = _note(client, document_id, alice, body="Streng vertraulich", visibility="all").json()
    client.post(
        f"/documents/{document_id}/annotations/{root['id']}/replies",
        json={"body": "Geheime Antwort"},
        headers={"X-DMS-Principal": bob, "X-DMS-Username": "Bob B."},
    )
    client.delete(f"/documents/{document_id}/annotations/{root['id']}", headers=_as(alice))

    assert [e[0] for e in events] == [
        "document.annotation.created",
        "document.annotation.created",
        "document.annotation.deleted",
    ]
    assert all(e[1] == document_id for e in events)
    assert [e[3] for e in events] == [alice, bob, alice]
    assert "Streng" not in repr(events) and "Geheime" not in repr(events)
    assert events[0][2]["body_length"] == len("Streng vertraulich")
    reply = events[1][2]
    assert reply["root_author"] == alice and reply["replier_name"] == "Bob B."
    assert events[2][2]["deleted"] == 2


# --- Same pages, author name, export (P102-S3) ------------------------------------------


def test_page_groups_follow_ocr_text_layer_versions():
    def version(number, created_by="alice", based_on=None):
        return SimpleNamespace(
            version_number=number, created_by=created_by, based_on_version_number=based_on
        )

    groups = annotations.page_groups(
        [
            version(1),
            version(2, annotations.OCR_TEXT_LAYER_ACTOR, based_on=1),
            version(3),
            version(4, annotations.OCR_TEXT_LAYER_ACTOR, based_on=3),
            version(5, annotations.OCR_TEXT_LAYER_ACTOR),  # based on 4, so on 3
        ]
    )
    assert groups == {1: 1, 2: 1, 3: 3, 4: 3, 5: 3}


def test_an_ocr_text_layer_version_shows_the_annotations_of_its_original(client):
    alice = _user()
    document_id = _upload(client)
    note = _note(client, document_id, alice).json()
    # ocr-service checks in the searchable copy as itself.
    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 1, "comment": "OCR: Textlayer"},
        files={"file": ("akte.pdf", _pdf(), "application/pdf")},
        headers={"X-DMS-Principal": annotations.OCR_TEXT_LAYER_ACTOR},
    )
    assert response.status_code == 201, response.text
    listing = _list(client, document_id, alice, version=2)
    assert [a["id"] for a in listing["items"]] == [note["id"]]
    assert listing["page_groups"] == {"1": 1, "2": 1}
    taken = client.post(
        f"/documents/{document_id}/annotations/{note['id']}/take-over",
        json={},
        headers=_as(alice),
    )
    assert taken.status_code == 422 and "dieselben Seiten" in taken.json()["detail"]

    response = client.post(
        f"/documents/{document_id}/versions",
        data={"expected_base_version_number": 2},
        files={"file": ("akte.pdf", _pdf("Neu"), "application/pdf")},
        headers={"X-DMS-Principal": "alice"},
    )
    assert response.status_code == 201
    assert _list(client, document_id, alice, version=3)["items"] == []


def test_the_author_name_is_kept_for_display(client):
    alice = _user()
    document_id = _upload(client)
    created = client.post(
        f"/documents/{document_id}/annotations",
        json={"page": 1, "kind": "note", "rects": [{"x": 1, "y": 1, "w": 2, "h": 2}], "body": "x"},
        headers={"X-DMS-Principal": alice, "X-DMS-Username": "anna.alt"},
    ).json()
    assert created["author"] == alice and created["author_name"] == "anna.alt"


def _grant_export(principal: str) -> None:
    role = httpx.post(
        f"{PERMISSION_SERVICE_URL}/roles",
        json={
            "name": f"anno-export-{uuid.uuid4().hex[:8]}",
            "permissions": ["document.export.read"],
        },
        headers={"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID},
        timeout=30,
    )
    role.raise_for_status()
    httpx.post(
        f"{PERMISSION_SERVICE_URL}/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": principal,
            "role_id": role.json()["role"]["id"],
            "resource_id": "root",
        },
        timeout=30,
    ).raise_for_status()


def test_the_export_writes_only_what_the_exporter_may_see_and_only_on_request(client, monkeypatch):
    import document_service.main as main

    alice, bob = _user(), _user()
    _grant_export(bob)
    document_id = _upload(client)
    _note(client, document_id, alice, body="privat von alice")
    shared = _note(client, document_id, alice, body="für alle", visibility="all").json()
    client.post(
        f"/documents/{document_id}/annotations/{shared['id']}/replies",
        json={"body": "gesehen"},
        headers={"X-DMS-Principal": bob, "X-DMS-Username": "ben"},
    )
    _note(client, document_id, bob, body="privat von bob")

    calls, events = [], []
    original = app.state.rendering_client.export_document

    async def capture(**kwargs):
        calls.append(kwargs.get("annotations"))
        return await original(**kwargs)

    async def capture_event(event_type, subject, payload, actor=None, on_behalf_of=None):
        events.append((event_type, payload))

    monkeypatch.setattr(app.state.rendering_client, "export_document", capture)
    monkeypatch.setattr(main, "publish_event", capture_event)

    plain = client.post(f"/documents/{document_id}/export", headers=_as(bob))
    assert plain.status_code == 200, plain.text
    with_notes = client.post(
        f"/documents/{document_id}/export", params={"annotations": "visible"}, headers=_as(bob)
    )
    assert with_notes.status_code == 200, with_notes.text

    assert calls[0] is None
    assert sorted(e["body"] for e in calls[1]) == ["für alle", "privat von bob"]
    replies = next(e for e in calls[1] if e["body"] == "für alle")["replies"]
    assert replies == [{"author": "ben", "body": "gesehen", "created_at": replies[0]["created_at"]}]
    exported = [p for t, p in events if t == "document.exported"]
    assert [(p["annotations"], p["annotation_count"]) for p in exported] == [
        ("none", 0),
        ("visible", 2),
    ]
    # Native PDF annotations in the delivered file.
    from pypdf import PdfReader

    pages = PdfReader(BytesIO(with_notes.content)).pages
    subtypes = [a.get_object()["/Subtype"] for page in pages for a in page.get("/Annots") or []]
    # 2 notes + 1 reply; each text note also brings its popup window
    assert sorted(t for t in subtypes if t != "/Popup") == ["/Text", "/Text", "/Text"]
