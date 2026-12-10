"""„An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6): targets,
rights, the HTTP and exchange-folder transports, the record, retry. The
services the files come from and the permission checks are faked; the
database, the transports and a loopback receiver are real."""

import email
import email.policy
import json
import time

import pytest
from fastapi.testclient import TestClient
from integration_service import main, signing
from integration_service.main import app

ADMIN = "admin-1"
USER = "anna"
HEADERS_ADMIN = {"X-DMS-Principal": ADMIN}
HEADERS_USER = {"X-DMS-Principal": USER}


def _doc(doc_id, folder="akte-1", object_type_id=7, title=None):
    return {
        "id": doc_id,
        "title": title or f"Dokument {doc_id}",
        "folder_id": folder,
        "object_type_id": object_type_id,
        "current_version_number": 1,
        "attributes": {"Aktenzeichen": "BA-1"},
        "created_by": "anna",
        "created_at": "2026-12-01T08:00:00+00:00",
        "updated_at": "2026-12-01T08:00:00+00:00",
    }


class FakeSources:
    def __init__(self):
        self.docs = {
            "d-1": _doc("d-1", title="Antrag"),
            "d-2": _doc("d-2", object_type_id=8),
            "d-3": _doc("d-3"),
            "d-pdf": _doc("d-pdf"),
        }
        self.files = {
            "d-1": (b"%DOCX-Inhalt", "application/vnd.openxmlformats", "antrag.docx"),
            "d-2": (b"zwei", "text/plain", "zwei.txt"),
            "d-3": (b"drei", "text/plain", "drei.txt"),
            "d-pdf": (b"%PDF-1.7 original", "application/pdf", "plan.pdf"),
        }
        self.pdfs = {"d-1": b"%PDF-1.7 rendition"}

    async def close(self):
        pass

    async def documents_by_ids(self, ids):
        return [self.docs[i] for i in ids if i in self.docs]

    async def folder(self, folder_id):
        return {"id": folder_id, "name": "Bauakte"} if folder_id.startswith("akte") else None

    async def case(self, case_id):
        return {"id": case_id, "name": "Baugenehmigung"} if case_id == "case-1" else None

    async def documents_of_folder(self, folder_id, limit):
        return [d for d in self.docs.values() if d["folder_id"] == folder_id][:limit]

    async def case_document_ids(self, case_id):
        return ["d-1", "d-3"]

    async def current_version(self, doc_id):
        return {"version_number": 1, "filename": self.files[doc_id][2]}

    async def original(self, doc_id):
        data, content_type, _ = self.files[doc_id]
        return data, content_type

    async def pdf(self, doc_id, version):
        return self.pdfs.get(doc_id)


@pytest.fixture
def client(monkeypatch, tmp_path):
    async def is_admin(principal):
        return principal == ADMIN

    monkeypatch.setattr(main, "_is_admin", is_admin)
    with TestClient(app) as c:
        service = app.state.handover
        service.sources = FakeSources()
        state = {
            "capable": {USER, ADMIN},
            "roles": {USER: {"sachbearbeitung"}},
            "unreadable": {"d-3"},
        }

        async def capable(principal):
            return principal in state["capable"]

        async def roles_of(principal):
            return state["roles"].get(principal, set())

        async def readable(principal, kind, ids):
            return {i: i not in state["unreadable"] for i in ids}

        async def in_subtree(folder_id, scope):
            return folder_id == scope

        monkeypatch.setattr(service, "capable", capable)
        monkeypatch.setattr(service, "roles_of", roles_of)
        monkeypatch.setattr(service, "readable", readable)
        monkeypatch.setattr(service.lookup, "in_subtree", in_subtree)
        monkeypatch.setattr(service.settings, "handover_exchange_root", str(tmp_path))
        c.state = state
        c.events = []
        original_publish = app.state.publish_event

        async def publish(event_type, subject, payload, actor):
            c.events.append((event_type, subject, payload, actor))
            await original_publish(event_type, subject, payload, actor)

        monkeypatch.setattr(service, "publish", publish)
        yield c


def _target(client, **fields):
    body = {"name": "Bauamt", "transport": "folder", "exchange_path": "bauamt/eingang", **fields}
    response = client.post("/handover/targets", json=body, headers=HEADERS_ADMIN)
    assert response.status_code == 201, response.text
    return response.json()


def _wait(client, transfer_id, headers=HEADERS_USER):
    for _ in range(100):
        body = client.get(f"/handover/transfers/{transfer_id}", headers=headers).json()
        if body["status"] != "pending":
            return body
        time.sleep(0.05)
    raise AssertionError("transfer still pending")


def test_target_management_and_validation(client, receiver):
    assert client.get("/handover/targets", headers=HEADERS_USER).status_code == 403
    http = _target(client, transport="http", url=receiver.url, exchange_path=None)
    assert http["secret"].startswith("whsec_") and http["signed"] is True
    folder = _target(client, name="Austausch")
    assert folder["exchange_path"] == "bauamt/eingang" and folder["secret"] is None

    for bad, text in [
        ({"transport": "xdomea", "exchange_path": "../x"}, ".."),
        ({"transport": "ftp"}, "Transport"),
        ({"transport": "http", "url": "http://169.254.169.254/x"}, "gesperrt"),
        ({"transport": "folder", "exchange_path": "../etc"}, ".."),
        ({"transport": "folder", "exchange_path": "/abs"}, "relativ"),
    ]:
        response = client.post(
            "/handover/targets", json={"name": "X-Ziel", **bad}, headers=HEADERS_ADMIN
        )
        assert response.status_code == 422 and text in response.json()["detail"], response.text

    updated = client.patch(
        f"/handover/targets/{folder['id']}",
        json={"allowed_roles": ["leitung"]},
        headers=HEADERS_ADMIN,
    ).json()
    assert updated["allowed_roles"] == ["leitung"]
    rotated = client.post(f"/handover/targets/{http['id']}/secret", headers=HEADERS_ADMIN).json()
    assert rotated["secret"] != http["secret"]
    assert (
        client.post(f"/handover/targets/{folder['id']}/secret", headers=HEADERS_ADMIN).status_code
        == 409
    )
    assert (
        client.delete(f"/handover/targets/{folder['id']}", headers=HEADERS_ADMIN).status_code == 204
    )
    assert [t["name"] for t in client.get("/handover/targets", headers=HEADERS_ADMIN).json()] == [
        "Bauamt"
    ]


def test_target_export_and_import_by_name(client, receiver):
    """P107-S2: config-service moves targets by name, never their secrets."""
    _target(client, transport="http", url=receiver.url, exchange_path=None)
    _target(client, name="Austausch", allowed_roles=["leitung"])
    assert client.get("/handover/targets/export", headers=HEADERS_USER).status_code == 403
    exported = client.get("/handover/targets/export", headers=HEADERS_ADMIN).json()
    assert [t["name"] for t in exported] == ["Austausch", "Bauamt"]
    assert all("secret" not in str(key) and "id" != key for t in exported for key in t)

    exported[0]["allowed_roles"] = ["sachbearbeitung"]
    exported[1]["transport"] = "folder"  # a changed transport is refused
    new = {"name": "Archiv", "transport": "http", "url": receiver.url}
    bad = {"name": "Kaputt", "transport": "folder", "exchange_path": "../x"}
    short = {"name": "K", "transport": "folder", "exchange_path": "k"}
    result = client.post(
        "/handover/targets/import", json=[*exported, new, bad, short], headers=HEADERS_ADMIN
    ).json()
    assert (result["created"], result["updated"]) == (1, 1)
    assert [e.split(":")[0] for e in result["errors"]] == ["Bauamt", "Kaputt", "K"]
    targets = {t["name"]: t for t in client.get("/handover/targets", headers=HEADERS_ADMIN).json()}
    assert targets["Austausch"]["allowed_roles"] == ["sachbearbeitung"]
    assert targets["Archiv"]["signed"] is True and targets["Bauamt"]["transport"] == "http"
    assert client.post("/handover/targets/import", json=[], headers=HEADERS_USER).status_code == 403


def test_available_targets_follow_capability_roles_and_restrictions(client):
    open_target = _target(client, name="Offen")
    _target(client, name="Nur Leitung", allowed_roles=["leitung"])
    _target(client, name="Nur Typ 8", allowed_object_type_ids=[8])
    _target(client, name="Andere Akte", allowed_folder_ids=["akte-9"])
    _target(client, name="Aus", active=False)

    def names(kind, object_id, headers=HEADERS_USER):
        response = client.get(
            "/handover/targets/available", params={"kind": kind, "id": object_id}, headers=headers
        )
        return [t["name"] for t in response.json()]

    assert names("document", "d-1") == ["Offen"]
    assert names("document", "d-2") == ["Nur Typ 8", "Offen"]
    assert names("folder", "akte-1") == ["Andere Akte", "Nur Typ 8", "Offen"]
    client.state["roles"][USER] = {"leitung"}
    assert "Nur Leitung" in names("document", "d-1")
    client.state["capable"] = {ADMIN}
    assert names("document", "d-1") == []
    refused = client.post(
        "/handover/transfers",
        json={"target_id": open_target["id"], "kind": "document", "id": "d-1"},
        headers=HEADERS_USER,
    )
    assert refused.status_code == 404


def test_http_handover_is_signed_multipart_and_recorded(client, receiver):
    target = _target(client, transport="http", url=receiver.url, exchange_path=None)
    receiver.answer = json.dumps({"status": "acknowledged", "reference": "FV-2026-77"}).encode()
    response = client.post(
        "/handover/transfers",
        json={"target_id": target["id"], "kind": "document", "id": "d-1", "include_pdf": True},
        headers=HEADERS_USER,
    )
    assert response.status_code == 202, response.text
    done = _wait(client, response.json()["id"])
    assert done["status"] == "acknowledged" and done["acknowledgement"] == "FV-2026-77"
    assert done["documents"] == [{"document_id": "d-1", "title": "Antrag"}]
    assert [f["kind"] for f in done["manifest"]["documents"][0]["files"]] == ["original", "pdf"]

    request = receiver.requests[-1]
    headers = request["headers"]
    assert headers["webhook-id"] == done["id"] and headers["x-og-doc-transfer"] == done["id"]
    assert signing.verify(
        target["secret"], headers, request["body"], now=int(headers["webhook-timestamp"])
    )
    message = email.message_from_bytes(
        b"content-type: " + headers["content-type"].encode() + b"\r\n\r\n" + request["body"],
        policy=email.policy.HTTP,
    )
    parts = {p.get_param("name", header="content-disposition"): p for p in message.iter_parts()}
    manifest = json.loads(parts["metadata"].get_content())
    assert manifest["documents"][0]["title"] == "Antrag"
    assert manifest["documents"][0]["attributes"] == {"Aktenzeichen": "BA-1"}
    assert manifest["documents"][0]["link"].endswith("/?document=d-1")
    assert parts["file1"].get_filename() == "antrag.docx"
    assert parts["file2"].get_content() == b"%PDF-1.7 rendition"

    history = client.get(
        "/handover/transfers", params={"document_id": "d-1"}, headers=HEADERS_USER
    ).json()
    assert history["total"] == 1 and history["items"][0]["target_name"] == "Bauamt"
    # Someone else neither sees the transfer by id nor a document they can't read.
    assert (
        client.get(
            f"/handover/transfers/{done['id']}", headers={"X-DMS-Principal": "bob"}
        ).status_code
        == 404
    )
    assert (
        client.get(
            "/handover/transfers", params={"document_id": "d-3"}, headers=HEADERS_USER
        ).status_code
        == 404
    )
    # A PDF original with "original + PDF" goes once.
    pdf_only = client.post(
        "/handover/transfers",
        json={"target_id": target["id"], "kind": "document", "id": "d-pdf", "include_pdf": True},
        headers=HEADERS_USER,
    )
    files = _wait(client, pdf_only.json()["id"])["manifest"]["documents"][0]["files"]
    assert [(f["name"], f["kind"]) for f in files] == [("plan.pdf", "original")]
    client.events = client.events[:2]
    assert [e[0] for e in client.events] == [
        "integration.handover.requested",
        "integration.handover.acknowledged",
    ]


def test_folder_handover_skips_unreadable_and_records_missing_pdf(client, tmp_path):
    target = _target(client)
    response = client.post(
        "/handover/transfers",
        json={
            "target_id": target["id"],
            "kind": "folder",
            "id": "akte-1",
            "include_original": False,
            "include_pdf": True,
            "include_metadata": False,
        },
        headers=HEADERS_USER,
    )
    assert response.status_code == 202, response.text
    done = _wait(client, response.json()["id"])
    assert done["status"] == "sent" and done["skipped_count"] == 1  # d-3 unreadable
    folder = tmp_path / "bauamt" / "eingang" / done["id"]
    manifest = json.loads((folder / "manifest.json").read_text())
    assert "title" not in manifest["documents"][0]  # without metadata
    assert (folder / "d-1" / "antrag.pdf").read_bytes() == b"%PDF-1.7 rendition"
    # The original of a PDF stands in for the rendition; no PDF of a text file.
    assert (folder / "d-pdf" / "plan.pdf").read_bytes() == b"%PDF-1.7 original"
    assert {
        "document_id": "d-2",
        "kind": "pdf",
        "reason": "keine PDF-Fassung vorhanden",
    } in manifest["missing"]
    assert not list((tmp_path / "bauamt" / "eingang").glob(".*partial"))


def test_case_handover_with_responsibility_note_failure_and_retry(client, receiver):
    target = _target(client, transport="http", url=receiver.url, exchange_path=None)
    receiver.statuses = [503, 200]
    response = client.post(
        "/handover/transfers",
        json={
            "target_id": target["id"],
            "kind": "case",
            "id": "case-1",
            "responsibility_note": "Zuständig ab heute: Bauamt Nord",
        },
        headers=HEADERS_USER,
    )
    assert response.status_code == 202, response.text
    failed = _wait(client, response.json()["id"])
    assert failed["status"] == "failed" and failed["response_status"] == 503
    assert failed["skipped_count"] == 1 and failed["responsibility_note"].startswith("Zuständig")
    assert ("integration.handover.responsibility_changed", "case-1") in [
        (e[0], e[1]) for e in client.events
    ]
    by_case = client.get(
        "/handover/transfers", params={"case_id": "case-1"}, headers=HEADERS_USER
    ).json()
    assert by_case["total"] == 1

    retried = client.post(f"/handover/transfers/{failed['id']}/retry", headers=HEADERS_USER)
    assert retried.status_code == 202
    done = _wait(client, failed["id"])
    assert done["status"] == "sent" and done["attempts"] == 2
    assert (
        client.post(f"/handover/transfers/{failed['id']}/retry", headers=HEADERS_USER).status_code
        == 409
    )

    # A note only goes with a case; nothing chosen is refused.
    for body, text in [
        ({"kind": "document", "id": "d-1", "responsibility_note": "x"}, "Vorgang"),
        (
            {"kind": "document", "id": "d-1", "include_original": False, "include_metadata": False},
            "wählen",
        ),
        ({"kind": "document", "id": "d-3"}, "nicht gefunden"),
    ]:
        refused = client.post(
            "/handover/transfers", json={"target_id": target["id"], **body}, headers=HEADERS_USER
        )
        assert text in refused.json()["detail"], refused.text
    all_transfers = client.get("/handover/transfers", headers=HEADERS_ADMIN).json()
    assert all_transfers["total"] == 1
    assert client.get("/handover/transfers", headers=HEADERS_USER).status_code == 403
    assert (
        client.get("/handover/transfers", params={"mine": "true"}, headers=HEADERS_USER).json()[
            "total"
        ]
        == 1
    )


def test_xdomea_target_writes_an_abgabe_package(client, tmp_path, monkeypatch):
    """P105-S37: the xdomea transport hands over as an Abgabe (0401), valid
    against the schema, with the files under `dokumente/`; since P108-S5b
    with the document's linked contacts as `WeitererKontakt`."""
    import io
    import zipfile

    from dms_xdomea import reader, schema

    async def linked_contacts(document_ids):
        assert document_ids == ["d-1"]
        person = {
            "kind": "person",
            "given_name": "Erika",
            "family_name": "Mustermann",
            "channels": [{"kind": "email", "value": "e@x.example"}],
        }
        return {"d-1": [{"role": "sender", "role_label": "", "contact": person}]}

    monkeypatch.setattr(app.state.handover, "linked_contacts", linked_contacts)

    target = _target(client, name="Bauamt xdomea", transport="xdomea", exchange_path="xd/ein")
    assert target["transport"] == "xdomea"
    response = client.post(
        "/handover/transfers",
        json={"target_id": target["id"], "kind": "document", "id": "d-1"},
        headers=HEADERS_USER,
    )
    done = _wait(client, response.json()["id"])
    assert done["status"] == "sent", done
    package = tmp_path / "xd" / "ein" / f"{done['id']}.zip"
    with zipfile.ZipFile(io.BytesIO(package.read_bytes())) as archive:
        names = archive.namelist()
        message = archive.read("abgabe.xml")
        assert schema.validate(message) == "4.0.0"
        read = reader.read_message(message)
        assert read.message_type == "Abgabe.Abgabe.0401"
        record = next(r for r in read.walk() if r.kind == "dokument")
        assert record.betreff == "Antrag"
        file_ref = record.versions[0].primary
        assert f"dokumente/{file_ref.dateiname}" in names
        assert file_ref.original_name == "antrag.docx"
        assert archive.read(f"dokumente/{file_ref.dateiname}") == b"%DOCX-Inhalt"
        [kontakt] = record.kontakte
        assert (kontakt.rolle, kontakt.familienname) == ("Absender", "Mustermann")
        assert kontakt.erreichbarkeiten == [("01", "e@x.example")]


def test_stored_secrets_move_to_a_new_key(client, receiver, monkeypatch):
    """P107-S4 (ADR 0291): with a new current key, `POST /secrets/rewrap`
    moves the stored secrets onto it; the secrets themselves stay, and a
    hand-over still verifies with the one the receiver knows."""
    import os

    from dms_common.keyring import KeyRing
    from integration_service import handover_routes
    from integration_service import main as integration_main

    created = _target(client, transport="http", url=receiver.url, exchange_path=None)
    old_ring = integration_main.settings.secrets_ring()
    status = client.get("/secrets/keys", headers=HEADERS_ADMIN).json()
    assert status["current_key"] is None and status["values_per_key"].get("legacy", 0) >= 1
    assert client.post("/secrets/rewrap", headers=HEADERS_ADMIN).status_code == 409

    new_ring = KeyRing({"legacy": old_ring.key("legacy"), "k2": os.urandom(32)}, "k2", "TEST")
    for owner in (integration_main.settings, handover_routes.settings, app.state.handover.settings):
        monkeypatch.setattr(owner, "_secrets_ring", new_ring)
    assert client.get("/secrets/keys", headers=HEADERS_USER).status_code == 403
    assert client.get("/secrets/keys", headers=HEADERS_ADMIN).json()["to_rewrap"] >= 1

    batch = client.post("/secrets/rewrap", params={"limit": 1}, headers=HEADERS_ADMIN).json()
    assert batch["rewrapped"] == 1 and batch["failed"] == 0
    while batch["more"]:
        batch = client.post("/secrets/rewrap", headers=HEADERS_ADMIN).json()
    after = client.get("/secrets/keys", headers=HEADERS_ADMIN).json()
    assert after["to_rewrap"] == 0 and after["values_per_key"].get("k2", 0) >= 1

    receiver.answer = json.dumps({"status": "acknowledged", "reference": "FV-1"}).encode()
    transfer = client.post(
        "/handover/transfers",
        json={"target_id": created["id"], "kind": "document", "id": "d-1"},
        headers=HEADERS_USER,
    )
    assert transfer.status_code == 202, transfer.text
    assert _wait(client, transfer.json()["id"])["status"] == "acknowledged"
    request = receiver.requests[-1]
    headers = request["headers"]
    assert signing.verify(
        created["secret"], headers, request["body"], now=int(headers["webhook-timestamp"])
    )


async def test_a_paper_item_is_listed_as_paper_not_fetched():
    """P108-S6 (ADR 0292): a paper item has no file; the hand-over lists it
    with its own reason and doesn't ask document-service for content."""
    from integration_service import handover

    sources = FakeSources()
    paper = {**_doc("d-paper"), "medium": "paper"}
    collected = await handover.collect_files(
        sources, [paper, sources.docs["d-2"]], original=True, pdf=False, max_bytes=10**6
    )
    assert collected.missing == [
        {"document_id": "d-paper", "kind": "original", "reason": "Papierstück ohne Datei"}
    ]
    assert [f.document_id for f in collected.files] == ["d-2"]


def test_an_xdomea_abgabe_announces_a_paper_item_with_its_medium(tmp_path):
    """P108-S6b (ADR 0292): with metadata, every Dokument says its `Medium`;
    a paper item travels as a Dokument without a Version. Without metadata
    it stays out (there is nothing to send)."""
    import io
    import zipfile
    from types import SimpleNamespace

    from dms_xdomea import reader, schema
    from integration_service import handover

    paper = {**_doc("d-paper", title="Bauakte (Papier)"), "medium": "paper"}
    scanned = {**_doc("d-scan", title="Scan"), "medium": "hybrid"}
    collected = handover.Collected()
    collected.files.append(handover.FilePart("d-scan", "original", "scan.pdf", "application/pdf",
                                             b"%PDF-1.7"))  # fmt: skip
    target = SimpleNamespace(name="Bauamt", exchange_path="xd")

    def send(include_metadata):
        transfer = SimpleNamespace(id=f"t-{include_metadata}", include_metadata=include_metadata)
        result = handover.write_xdomea(
            root=str(tmp_path), target=target, transfer=transfer,
            documents=[paper, scanned], collected=collected, sender_name="OG Doc",
        )  # fmt: skip
        assert result.status == "sent", result
        package = tmp_path / "xd" / f"{transfer.id}.zip"
        with zipfile.ZipFile(io.BytesIO(package.read_bytes())) as archive:
            message = archive.read("abgabe.xml")
        assert schema.validate(message) == "4.0.0"
        return {r.title: r for r in reader.read_message(message).walk() if r.kind == "dokument"}

    with_meta = send(True)
    assert (with_meta["Bauakte (Papier)"].medium, with_meta["Bauakte (Papier)"].versions) == (
        "paper", [],
    )  # fmt: skip
    assert with_meta["Scan"].medium == "hybrid"
    without = send(False)
    assert list(without) and all(r.medium is None for r in without.values())
    assert len(without) == 1
