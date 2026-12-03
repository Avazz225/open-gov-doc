"""xdomea FVDaten intake (P105-S36, ADR 0287 Decision 7): HTTP and exchange
folder, the checks before carrying out, 0604/0605/0601/0609-0612 against a
DMS faked in memory (folder- and document-service have their own suites),
and the answers 0629/0630 validated against the schema."""

import io
import json
import os
import time
import zipfile

import pytest
from dms_xdomea import fvdaten as fv
from dms_xdomea.schema import validate
from fastapi.testclient import TestClient
from integration_service import main
from integration_service.fvdaten_service import DmsError
from integration_service.main import app
from lxml import etree

CLIENT = "sa-bauamt"
ADMIN = "admin-1"
NS = {"x": fv.NS}
FVP = fv.FvParty("Bauamt-Software")
DMS = fv.FvParty("OG Doc")


class FakeDms:
    """folder- and document-service: what the client may read and write."""

    def __init__(self):
        self.folders = {
            "akte-1": {"id": "akte-1", "name": "Bauakten", "attributes": {}, "object_type_id": None}
        }
        self.documents = {}
        self.readable = {"akte-1"}
        self.writable = {"akte-1"}
        self.calls = []
        self.counter = 0
        self.locked: set[str] = set()
        self.approval: set[str] = set()
        self.trashed: set[str] = set()

    async def close(self):
        pass

    async def object_types(self):
        return [
            {
                "id": 7,
                "name": "Bauantrag",
                "applies_to": "document",
                "attributes": [
                    {"name": "Eilig", "type": "boolean"},
                    {"name": "Aktenzeichen", "type": "string"},
                ],
            },
            {"id": 8, "name": "Bauakte", "applies_to": "folder", "attributes": []},
        ]

    def _check(self, principal, object_id, write=False):
        self.calls.append(principal)
        if object_id not in self.folders and object_id not in self.documents:
            raise DmsError(404, "unbekannt")
        if object_id not in (self.writable if write else self.readable):
            raise DmsError(403, "verboten")

    async def folder(self, principal, folder_id):
        if folder_id in self.documents:
            raise DmsError(404, "kein Ordner")
        self._check(principal, folder_id)
        return self.folders[folder_id]

    async def document(self, principal, document_id):
        if document_id in self.folders:
            raise DmsError(404, "kein Dokument")
        self._check(principal, document_id)
        return self.documents[document_id]

    def _new(self, prefix):
        self.counter += 1
        return f"{prefix}-{self.counter}"

    async def create_folder(self, principal, *, name, parent_id, object_type_id, attributes):
        self._check(principal, parent_id, write=True)
        folder_id = self._new("ordner")
        self.folders[folder_id] = {
            "id": folder_id,
            "name": name,
            "parent_id": parent_id,
            "object_type_id": object_type_id,
            "attributes": attributes or {},
        }
        self.readable.add(folder_id)
        self.writable.add(folder_id)
        return self.folders[folder_id]

    async def create_document(
        self,
        principal,
        *,
        folder_id,
        title,
        filename,
        data,
        content_type,
        object_type_id,
        attributes,
    ):
        self._check(principal, folder_id, write=True)
        doc_id = self._new("dok")
        self.documents[doc_id] = {
            "id": doc_id,
            "title": title,
            "folder_id": folder_id,
            "object_type_id": object_type_id,
            "attributes": attributes or {},
            "current_version_number": 1,
            "files": [(filename, data, content_type)],
        }
        self.readable.add(doc_id)
        self.writable.add(doc_id)
        return self.documents[doc_id]

    async def checkin(
        self, principal, document_id, *, base_version, filename, data, content_type, comment
    ):
        self._check(principal, document_id, write=True)
        document = self.documents[document_id]
        document["current_version_number"] += 1
        document["files"].append((filename, data, content_type))
        return {
            "version": {"version_number": document["current_version_number"]},
            "is_conflict": False,
        }

    async def versions(self, principal, document_id):
        self._check(principal, document_id)
        return [
            {"version_number": n}
            for n in range(1, self.documents[document_id]["current_version_number"] + 1)
        ]

    async def trash(self, principal, kind, object_id):
        self._check(principal, object_id, write=True)
        if object_id in self.locked:
            raise DmsError(409, "gesperrt")
        if object_id in self.approval:
            return {"status": "pending_approval", "approval_request_id": "apr-1"}
        self.trashed.add(object_id)
        return {"status": "trashed"}

    async def search(self, principal, terms, limit):
        self.calls.append(principal)
        words = terms.lower().split()
        return [
            {"id": d["id"], "title": d["title"]}
            for d in self.documents.values()
            if d["id"] in self.readable and all(w in d["title"].lower() for w in words)
        ][:limit]

    async def patch(self, principal, kind, object_id, body):
        self._check(principal, object_id, write=True)
        target = (self.documents if kind == "document" else self.folders)[object_id]
        for key, value in body.items():
            if key == "attributes" and value.get("Eilig") == "kaputt":
                raise DmsError(422, "Attribut 'Eilig' muss ein Boolean sein")
            target[key] = value
        return target


@pytest.fixture
def client(monkeypatch, tmp_path):
    async def is_admin(principal):
        return principal == ADMIN

    async def is_machine(principal):
        return principal.startswith("sa-")

    monkeypatch.setattr(main, "_is_admin", is_admin)
    monkeypatch.setattr(main, "_is_machine_principal", is_machine)
    with TestClient(app) as c:
        fake = FakeDms()
        app.state.fvdaten.processor.dms = fake
        events = []

        async def publish(event_type, subject, payload, actor):
            events.append((event_type, subject, payload, actor))

        async def can_write(principal, object_id, kind):
            return object_id in fake.writable

        monkeypatch.setattr(app.state.fvdaten.processor, "publish", publish)
        monkeypatch.setattr(app.state.fvdaten.processor, "can_write", can_write)
        c.events = events
        monkeypatch.setattr(app.state.fvdaten.settings, "fvdaten_exchange_root", str(tmp_path))
        monkeypatch.setattr(app.state.fvdaten.settings, "fvdaten_settle_seconds", 0)
        c.fake = fake
        c.root = tmp_path
        yield c


def _send(client, data, *, content_type="application/xml", principal=CLIENT):
    return client.post(
        "/xdomea/fvdaten",
        content=data,
        headers={"X-DMS-Principal": principal, "content-type": content_type},
    )


def _answer(response):
    root = etree.fromstring(response.content)
    assert validate(response.content) == "4.0.0"
    params = root.findall(".//x:Rueckgabeparameter", NS)
    return root, params


def _ok(param):
    return param.findtext("x:Erfolgreich", namespaces=NS) == "1"


def _zip(message, files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("nachricht.xml", message)
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_only_machine_clients_send_and_invalid_messages_get_0000008(client):
    good = fv.build_request(
        "0611", [{"dms_id": "akte-1", "fields": [fv.FvField("x")]}], sender=FVP, recipient=DMS
    )
    assert _send(client, good, principal="anna").status_code == 403
    broken = _send(client, b"<xdomea:kaputt xmlns:xdomea='urn:x'/>")
    assert broken.status_code == 400
    root, _ = _answer(broken)
    assert root.findtext(".//x:AllgemeineRueckmeldung/code", namespaces=NS) == fv.INVALID_XML


def test_create_a_folder_and_a_document_from_a_zip_then_repeat(client):
    pdf = fv.package_name("antrag.pdf")
    message = fv.build_request(
        "0604",
        [
            {
                "fv_object_id": "BA-2026-1",
                "parent": "akte-1",
                "object": fv.FvObject(
                    "Akte", betreff="Bauantrag Müller", kennzeichen="BA-1", typ="Bauakte"
                ),
            },
            {
                "fv_object_id": "D-1",
                "parent": "akte-1",
                "object": fv.FvObject(
                    "Dokument",
                    betreff="Antrag",
                    typ="Bauantrag",
                    files=[fv.FvFile("1", pdf, "018", None, original="antrag.pdf")],
                ),
            },
            {
                "fv_object_id": "D-2",
                "parent": "gibts-nicht",
                "object": fv.FvObject("Akte", betreff="X"),
            },
        ],
        sender=FVP,
        recipient=DMS,
        receipt=True,
    )
    response = _send(client, _zip(message, {pdf: b"%PDF-1.7"}), content_type="application/zip")
    assert response.status_code == 200, response.text
    root, params = _answer(response)
    assert root.tag.endswith("ImportBestaetigen.0630")
    assert [_ok(p) for p in params] == [True, True, True, False]  # the document has 2 parameters
    folder_id = params[0].findtext("x:IDSchriftgutobjektDMS", namespaces=NS)
    assert client.fake.folders[folder_id]["name"] == "BA-1 Bauantrag Müller"
    assert client.fake.folders[folder_id]["object_type_id"] == 8
    doc = client.fake.documents[params[1].findtext("x:IDSchriftgutobjektDMS", namespaces=NS)]
    assert (
        doc["title"] == "Antrag"
        and doc["files"][0][0] == "antrag.pdf"
        and doc["object_type_id"] == 7
    )
    assert params[3].findtext(".//x:SpezifischeFehlermeldung0604/code", namespaces=NS) == "0604001"
    # Carried out as the Fachverfahren's client.
    assert set(client.fake.calls) == {CLIENT}

    # The same Fachverfahren id again (a new message): the object made before.
    again = fv.build_request(
        "0604",
        [
            {
                "fv_object_id": "BA-2026-1",
                "parent": "akte-1",
                "object": fv.FvObject("Akte", betreff="Bauantrag Müller"),
            }
        ],
        sender=FVP,
        recipient=DMS,
    )
    _, params = _answer(_send(client, again))
    assert params[0].findtext("x:IDSchriftgutobjektDMS", namespaces=NS) == folder_id
    assert len(client.fake.folders) == 2
    # The very same message once more: rejected as a duplicate.
    duplicate = _send(client, again)
    assert duplicate.status_code == 409
    root, _ = _answer(duplicate)
    assert root.findtext(".//x:AllgemeineRueckmeldung/code", namespaces=NS) == fv.DUPLICATE

    log = client.get("/fvdaten/messages", headers={"X-DMS-Principal": ADMIN}).json()
    assert [m["status"] for m in log["items"]] == ["rejected", "processed", "partial"]
    assert log["items"][2]["answers"] == ["0629", "0630"] and log["items"][2]["items_ok"] == 2
    assert client.get("/fvdaten/messages", headers={"X-DMS-Principal": CLIENT}).status_code == 403


def test_file_update_and_metadata(client):
    plan = fv.package_name("plan.txt")
    created = fv.build_request(
        "0605",
        [
            {
                "fv_object_id": "P-1",
                "parent": "akte-1",
                "ablageort": "lieferung",
                "object": fv.FvObject(
                    "Dokument",
                    betreff="Plan",
                    typ="Bauantrag",
                    files=[fv.FvFile("1", plan, original="plan.txt")],
                ),
            }
        ],
        sender=FVP,
        recipient=DMS,
    )
    _, params = _answer(
        _send(client, _zip(created, {f"lieferung/{plan}": b"v1"}), content_type="application/zip")
    )
    doc_id = params[0].findtext("x:IDSchriftgutobjektDMS", namespaces=NS)
    assert client.fake.documents[doc_id]["files"][0][1] == b"v1"

    v2 = fv.package_name("plan.txt")
    update = fv.build_request(
        "0601",
        [
            {
                "dms_id": doc_id,
                "ablageort": "neu",
                "new_version": True,
                "object": fv.FvObject(
                    "Dokument", betreff="Plan (geändert)", files=[fv.FvFile("2", v2)]
                ),
            }
        ],
        sender=FVP,
        recipient=DMS,
    )
    _, params = _answer(
        _send(client, _zip(update, {f"neu/{v2}": b"v2"}), content_type="application/zip")
    )
    assert _ok(params[0]) and client.fake.documents[doc_id]["current_version_number"] == 2
    assert client.fake.documents[doc_id]["title"] == "Plan (geändert)"

    def meta(code, fields, dms_id=doc_id):
        return _answer(
            _send(
                client,
                fv.build_request(
                    code, [{"dms_id": dms_id, "fields": fields}], sender=FVP, recipient=DMS
                ),
            )
        )[1]

    assert _ok(
        meta(
            "0609", [fv.FvField("Eilig", "1", datentyp="003"), fv.FvField("Aktenzeichen", "BA-7")]
        )[0]
    )
    assert client.fake.documents[doc_id]["attributes"] == {"Eilig": True, "Aktenzeichen": "BA-7"}
    exists = meta("0609", [fv.FvField("Eilig", "0")])[0]
    assert exists.findtext(".//x:SpezifischeFehlermeldung0609/code", namespaces=NS) == "0609006"
    assert _ok(meta("0610", [fv.FvField("Aktenzeichen", "BA-8")])[0])
    missing = meta("0610", [fv.FvField("Gibts", "x")])[0]
    assert missing.findtext(".//x:SpezifischeFehlermeldung0610/code", namespaces=NS) == "0610002"
    wrong = meta("0610", [fv.FvField("Eilig", "vielleicht")])[0]
    assert wrong.findtext(".//x:SpezifischeFehlermeldung0610/code", namespaces=NS) == "0610004"
    read = meta("0611", [fv.FvField("Aktenzeichen"), fv.FvField("Eilig")])
    values = {
        p.findtext(".//x:Name", namespaces=NS): p.findtext(".//x:Wert", namespaces=NS) for p in read
    }
    assert values == {"Aktenzeichen": "BA-8", "Eilig": "true"}
    assert _ok(meta("0612", [fv.FvField("Aktenzeichen")])[0])
    assert client.fake.documents[doc_id]["attributes"] == {"Eilig": True}
    # On a folder, and on one the client can't read.
    assert _ok(meta("0609", [fv.FvField("Bereich", "Bau")], dms_id="akte-1")[0])
    client.fake.readable.discard("akte-1")
    forbidden = meta("0611", [fv.FvField("Bereich")], dms_id="akte-1")[0]
    assert forbidden.findtext(".//x:SonstigeFehlermeldung", namespaces=NS).startswith("0000004")


def test_unsupported_and_batch_problems_are_answered_without_carrying_out(client):
    message = fv.build_request(
        "0611",
        [
            {"dms_id": "akte-1", "fields": [fv.FvField("a")]},
            {"dms_id": "akte-1", "fields": [fv.FvField("b")]},
        ],
        sender=FVP,
        recipient=DMS,
        batch_length=3,
    )
    root, params = _answer(_send(client, message))
    assert (
        root.findtext(".//x:AllgemeineRueckmeldung/code", namespaces=NS) == fv.BATCH_LONGER
        and params == []
    )
    # A message of the group OG Doc doesn't carry out: answered with a free
    # text naming it, nothing is touched (0611 stands in for e.g. 0606).
    monkeypatch_supported = [c for c in fv.SUPPORTED if c != "0611"]
    import integration_service.fvdaten_intake as intake

    single = fv.build_request(
        "0611", [{"dms_id": "akte-1", "fields": [fv.FvField("a")]}], sender=FVP, recipient=DMS
    )
    original = intake.fv.SUPPORTED
    intake.fv.SUPPORTED = tuple(monkeypatch_supported)
    try:
        root, params = _answer(_send(client, single))
    finally:
        intake.fv.SUPPORTED = original
    assert "nicht ausgeführt" in root.findtext(".//x:SonstigeFehlermeldung", namespaces=NS)
    assert params == [] and client.fake.calls == []


def test_exchange_folder_answers_into_ausgang_and_moves_the_message(client):
    created = client.post(
        "/fvdaten/connections",
        json={"name": "Bauamt", "principal": CLIENT, "exchange_path": "bauamt"},
        headers={"X-DMS-Principal": ADMIN},
    )
    assert created.status_code == 201, created.text
    assert (
        client.post(
            "/fvdaten/connections",
            json={"name": "X-Name", "principal": "anna", "exchange_path": "y"},
            headers={"X-DMS-Principal": ADMIN},
        ).status_code
        == 422
    )
    base = client.root / "bauamt"
    assert {p.name for p in base.iterdir()} == {"eingang", "ausgang", "verarbeitet", "fehler"}
    doc = fv.package_name("brief.txt")
    (base / "lieferung-3").mkdir()
    (base / "lieferung-3" / doc).write_bytes(b"Brief")
    message = fv.build_request(
        "0605",
        [
            {
                "fv_object_id": "B-1",
                "parent": "akte-1",
                "ablageort": "lieferung-3",
                "object": fv.FvObject("Dokument", betreff="Brief", files=[fv.FvFile("1", doc)]),
            }
        ],
        sender=FVP,
        recipient=DMS,
        receipt=True,
        message_id="11111111-2222-3333-4444-555555555555",
    )
    (base / "eingang" / "brief.xml").write_bytes(message)
    (base / "eingang" / "notiz.txt").write_text("ignoriert")
    old = time.time() - 10
    os.utime(base / "eingang" / "brief.xml", (old, old))

    portal_result = client.portal.call(app.state.fvdaten.poll_all)
    assert portal_result == 1
    answers = sorted(p.name for p in (base / "ausgang").iterdir())
    assert answers == [
        "11111111-2222-3333-4444-555555555555_0629.xml",
        "11111111-2222-3333-4444-555555555555_0630.xml",
    ]
    answer = (base / "ausgang" / answers[1]).read_bytes()
    assert validate(answer) == "4.0.0" and b"<xdomea:Erfolgreich>1" in answer
    assert (base / "verarbeitet" / "brief.xml").exists() and not (
        base / "eingang" / "brief.xml"
    ).exists()
    assert (base / "eingang" / "notiz.txt").exists()
    log = client.get("/fvdaten/messages", headers={"X-DMS-Principal": ADMIN}).json()["items"][0]
    assert (
        log["transport"] == "folder"
        and log["file_name"] == "brief.xml"
        and log["status"] == "processed"
    )
    connections = client.get("/fvdaten/connections", headers={"X-DMS-Principal": ADMIN}).json()
    assert connections[0]["last_polled_at"] is not None
    assert json.loads(json.dumps(log["results"]))[0]["ok"] is True


def _doc(fake, title, version=1):
    doc_id = fake._new("dok")
    fake.documents[doc_id] = {
        "id": doc_id,
        "title": title,
        "folder_id": "akte-1",
        "object_type_id": None,
        "attributes": {},
        "current_version_number": version,
        "files": [],
    }
    fake.readable.add(doc_id)
    fake.writable.add(doc_id)
    return doc_id


def _request(code, items):
    return fv.build_request(code, items, sender=FVP, recipient=DMS)


def _values(param):
    return {
        p.findtext(".//x:Name", namespaces=NS): p.findtext(".//x:Wert", namespaces=NS)
        for p in param
    }


def test_view_edit_and_print_answer_with_the_direct_link(client):
    fake = client.fake
    doc = _doc(fake, "Bescheid", version=3)
    _, params = _answer(_send(client, _request("0602", [{"dms_id": doc, "version": "2"}])))
    assert _ok(params[0])
    assert _values(params) == {
        "Link": f"http://localhost:3000/?document={doc}",
        "Versionsnummer": "2",
    }
    _, params = _answer(_send(client, _request("0602", [{"dms_id": doc, "version": "9"}])))
    assert params[0].findtext(".//x:SpezifischeFehlermeldung0602/code", namespaces=NS) == "0602003"
    _, params = _answer(_send(client, _request("0602", [{"dms_id": "akte-1"}])))
    assert params[0].findtext(".//x:SpezifischeFehlermeldung0602/code", namespaces=NS) == "0602001"
    # Editing needs the write right.
    fake.writable.discard(doc)
    _, params = _answer(_send(client, _request("0603", [{"dms_id": doc}])))
    assert params[0].findtext(".//x:SonstigeFehlermeldung", namespaces=NS).startswith("0000004")
    fake.writable.add(doc)
    _, params = _answer(_send(client, _request("0603", [{"dms_id": doc}])))
    assert _ok(params[0]) and _values(params)["Versionsnummer"] == "3"
    # Printing: no server print, the link and the printer named back.
    _, params = _answer(
        _send(
            client, _request("0606", [{"dms_id": doc, "printer": "Etage 3"}, {"dms_id": "akte-1"}])
        )
    )
    first = [p for p in params if p.findtext("x:NummerImStapel", namespaces=NS) == "1"]
    assert _values(first)["Drucker"] == "Etage 3 (nicht angesteuert)"
    second = [p for p in params if p.findtext("x:NummerImStapel", namespaces=NS) == "2"]
    assert _values(second)["Link"].endswith("/?folder=akte-1")


def test_protocol_entry_search_and_deletion_mark(client):
    fake = client.fake
    doc = _doc(fake, "Bauantrag Müller")
    other = _doc(fake, "Bauantrag Schulz")
    hidden = _doc(fake, "Bauantrag Geheim")
    fake.readable.discard(hidden)

    _, params = _answer(
        _send(
            client,
            _request(
                "0607",
                [
                    {
                        "dms_id": doc,
                        "bearbeiter": "Bauamt-Software",
                        "datum": "2026-12-03",
                        "notiz": "Bescheid versandt",
                    }
                ],
            ),
        )
    )
    assert _ok(params[0])
    event = client.events[-1]
    assert (
        event[0] == "integration.fvdaten.protocol_entry" and event[1] == doc and event[3] == CLIENT
    )
    assert event[2]["notiz"] == "Bescheid versandt" and event[2]["bearbeiter"] == "Bauamt-Software"

    _, params = _answer(_send(client, _request("0608", [{"terms": "bauantrag"}])))
    found = {p.findtext("x:IDSchriftgutobjektDMS", namespaces=NS) for p in params}
    assert found == {doc, other}  # not the unreadable one
    _, params = _answer(_send(client, _request("0608", [{"terms": "gibts nicht"}])))
    assert _values(params) == {"Treffer": "0"}

    fake.locked.add(other)
    fake.approval.add("akte-1")
    _, params = _answer(
        _send(
            client,
            _request(
                "0613",
                [{"dms_id": doc}, {"dms_id": other}, {"dms_id": "akte-1"}, {"dms_id": "gibts"}],
            ),
        )
    )
    by_number = {}
    for param in params:
        by_number.setdefault(param.findtext("x:NummerImStapel", namespaces=NS), []).append(param)
    marks = {
        n: ps[0].findtext(".//x:ZumLoeschenMarkiert", namespaces=NS) for n, ps in by_number.items()
    }
    assert marks == {"1": "1", "2": "0", "3": "0", "4": "0"}
    assert doc in fake.trashed and other not in fake.trashed

    def code_of(number):
        return by_number[number][0].findtext(
            ".//x:SpezifischeFehlermeldung0613/code", namespaces=NS
        )

    assert code_of("2") == "0613002" and code_of("4") == "0613001"
    # Four-eyes requested: carried out, not yet marked, with a note.
    assert _ok(by_number["3"][0]) and _values(by_number["3"][1:]) == {
        "Freigabe": "Vier-Augen-Freigabe angefordert"
    }
