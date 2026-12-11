"""The Aussonderung to the competent archive (P105-S14, ADR 0285): runs in the
full and the simplified procedure, in 4.0.0 and 3.1.0, the archive's answers
(built with `dms_xdomea`, as an archive would send them), the deletions
after them, the exchange folder and the API. folder-, document- and
case-service are fakes recording what they were asked."""

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import dms_xdomea
import pytest
from archival_service.aussonderung import approvals as approvals_consumer
from archival_service.aussonderung import service
from archival_service.main import app
from archival_service.models import AussonderungItem, AussonderungMessage
from dms_eventbus_client import Event
from dms_xdomea import messages as xm
from fastapi.testclient import TestClient
from sqlalchemy import select

AKTE, VORGANG = "folder-akte", "folder-vorgang"
DOC_IN_AKTE, DOC_IN_VORGANG, DOC_ALONE = "doc-a", "doc-b", "doc-alone"
CASE = "case-1"
ARCHIV = xm.Party("Stadtarchiv Musterstadt", "StA")
AMT = xm.Party("Stadt Musterstadt", "MS")


def _doc(doc_id, folder_id, title, versions=1):
    return {
        "id": doc_id,
        "title": title,
        "folder_id": folder_id,
        "object_type_id": None,
        "attributes": {},
        "created_at": "2019-03-04T09:15:00+00:00",
        "retention_until": "2024-01-01T00:00:00+00:00",
        "versions": [
            {
                "version_number": n,
                "filename": f"{title}.pdf",
                "content_type": "application/pdf",
                "created_by": "m.muster",
                "created_at": "2019-03-04T09:15:00+00:00",
            }
            for n in range(1, versions + 1)
        ],
    }


class Folders:
    def __init__(self):
        self.calls = []
        self.due = [
            {
                "id": AKTE,
                "name": "Bauakte Parkstraße 12",
                "attributes": {"Kennzeichen": "63-12/2019"},
                "retention_until": "2024-01-01T00:00:00+00:00",
            }
        ]
        self.trees = {
            AKTE: {
                "id": AKTE,
                "name": "Bauakte Parkstraße 12",
                "object_type_id": 7,
                "attributes": {"Kennzeichen": "63-12/2019"},
                "created_at": "2019-03-01T00:00:00+00:00",
                "retention_until": "2024-01-01T00:00:00+00:00",
                "children": [
                    {
                        "id": VORGANG,
                        "name": "Bauantrag",
                        "object_type_id": None,
                        "attributes": {},
                        "children": [],
                    }
                ],
            },
            "folder-ablage": {"id": "folder-ablage", "name": "Ablage Bauamt", "children": []},
        }

    async def aussonderung(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs.get("json")))
        if path == "due":
            return self.due
        if path.startswith("tree/"):
            return self.trees[path[5:]]
        return {}


class Documents:
    def __init__(self):
        self.calls = []
        self.docs = {
            DOC_IN_AKTE: _doc(DOC_IN_AKTE, AKTE, "Lageplan"),
            DOC_IN_VORGANG: _doc(DOC_IN_VORGANG, VORGANG, "Antrag", versions=2),
            DOC_ALONE: _doc(DOC_ALONE, "folder-ablage", "Einzelstück"),
        }

    async def aussonderung(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs.get("json")))
        if path == "due":
            return [self.docs[DOC_ALONE], self.docs[DOC_IN_AKTE]]  # the latter lies in the Akte
        if path == "documents":
            params = kwargs.get("params") or []
            folders = {v for k, v in params if k == "folder_id"}
            ids = {v for k, v in params if k == "document_id"}
            return [d for d in self.docs.values() if d["folder_id"] in folders or d["id"] in ids]
        return {}

    async def download_version_content(self, document_id, version_number):
        return f"%PDF {document_id} v{version_number}".encode()


class Cases:
    def __init__(self):
        self.destroyed = []

    async def list_due_for_destruction(self):
        return [
            {
                "id": CASE,
                "name": "Umlauf Haushalt",
                "vorgangsnummer": "V-7",
                "retention_until": None,
            }
        ]

    async def get_case(self, case_id):
        return {
            "id": case_id,
            "name": "Umlauf Haushalt",
            "vorgangsnummer": "V-7",
            "created_at": "2020-01-01T00:00:00+00:00",
        }

    async def list_document_references(self, case_id):
        return [{"document_id": DOC_ALONE, "snapshot_version_number": 1, "removed_at": None}]

    async def destroy_case(self, case_id):
        self.destroyed.append(case_id)
        return SimpleNamespace(status_code=200, text="")

    async def find_case(self, case_id):
        return None


class Types:
    async def get_object_type(self, type_id):
        return {"id": type_id, "name": "Bauakte", "aussonderung_proposal": "A"}

    async def value_list_labels(self, name):
        assert name == "Standorte"
        return {"R1": "Raum 1, Schrank 3"}


@pytest.fixture
def rt(session_factory, tmp_path):
    events = []

    async def publish(event_type, payload, actor=None):
        events.append(event_type)

    runtime = service.Runtime(
        session_factory=session_factory,
        folder_client=Folders(),
        document_client=Documents(),
        case_client=Cases(),
        object_type_client=Types(),
        publish=publish,
        work_dir=tmp_path / "work",
        exchange_dir=tmp_path / "austausch",
    )
    runtime.events = events
    return runtime


async def _configure(rt, **values):
    async with rt.session_factory() as session:
        config = await service.get_config(session)
        config.enabled = True
        config.archive_name = ARCHIV.name
        config.archive_short_name = ARCHIV.short_name
        config.sender_name = AMT.name
        for key, value in values.items():
            setattr(config, key, value)
        await session.commit()


async def _messages(rt, run_id, direction="out"):
    async with rt.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(AussonderungMessage)
                    .where(
                        AussonderungMessage.run_id == run_id,
                        AussonderungMessage.direction == direction,
                    )
                    .order_by(AussonderungMessage.created_at)
                )
            )
            .scalars()
            .all()
        )
        return list(rows)


async def _items(rt, run_id):
    async with rt.session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(AussonderungItem).where(AussonderungItem.run_id == run_id)
                )
            )
            .scalars()
            .all()
        )
        return {(i.kind, i.object_id): i for i in rows}


def _read(path: str) -> bytes:
    """Test helper: a stored message file (small, read synchronously)."""
    return Path(path).read_bytes()


def _answer(run, version, build):
    """An answer from the archive (sender and recipient swapped)."""
    envelope = xm.Envelope(version=version, process_id=run.id, sender=ARCHIV, recipient=AMT)
    return build(envelope)


async def _receive(rt, data, name="antwort.xml"):
    async with rt.session_factory() as session:
        result = await service.receive(rt, session, data, name)
        await session.commit()
        return result


async def _advance(rt, run_id):
    async with rt.session_factory() as session:
        run = await session.get(service.Aussonderung, run_id)
        await service.advance(rt, session, run)
        await session.commit()
        return run


async def _run(rt, run_id):
    async with rt.session_factory() as session:
        return await session.get(service.Aussonderung, run_id)


async def test_full_procedure_in_4_0_0(rt):
    await _configure(rt)
    async with rt.session_factory() as session:
        due = await service.due_candidates(rt, session)
        assert {(c["kind"], c["object_id"]) for c in due} == {
            ("folder", AKTE),
            ("document", DOC_ALONE),
            ("case", CASE),
        }  # the document inside the Akte goes with it
        run = await service.create_run(rt, session, selection=None, created_by="anna")
        await session.commit()
    assert run.state == "offered" and run.offer_message_id
    holds = [c for c in rt.folder_client.calls if c[1] == "hold"]
    assert holds[0][2] == {"folder_ids": [AKTE, VORGANG], "run_id": run.id}
    doc_holds = [c for c in rt.document_client.calls if c[1] == "hold"][0][2]
    assert sorted(doc_holds["document_ids"]) == sorted([DOC_IN_AKTE, DOC_IN_VORGANG, DOC_ALONE])

    offer = (await _messages(rt, run.id))[0]
    assert offer.code == "0501" and offer.filename.endswith(
        "_Aussonderung.Anbieteverzeichnis.0501.xml"
    )
    xml = _read(offer.path)
    assert dms_xdomea.validate(xml) == "4.0.0"
    message = dms_xdomea.read_message(xml)
    assert message.header.process_id == run.id
    akte = message.records[0]
    assert akte.kind == "akte" and akte.kennzeichen == "63-12/2019"
    assert akte.metadata["Aussonderung.Bewertungsvorschlag"] == "A"
    assert [r.kind for r in akte.walk()] == ["akte", "dokument", "vorgang", "dokument"]
    # The single document in a context Vorgang of its folder (4.0.0).
    alone = message.records[1]
    assert alone.kind == "vorgang" and alone.metadata["Kontextobjekt"] == "1"
    assert alone.betreff == "Ablage Bauamt"
    assert message.records[2].kind == "vorgang" and message.records[2].kennzeichen == "V-7"

    items = await _items(rt, run.id)
    uid = {key: item.xdomea_uuid for key, item in items.items()}
    await _receive(
        rt,
        _answer(run, "4.0.0", lambda e: xm.empfangsbestaetigung(e, "0504", run.offer_message_id)),
    )
    assert (await _run(rt, run.id)).state == "offer_received"
    evaluation = _answer(
        run,
        "4.0.0",
        lambda e: xm.bewertungsverzeichnis(
            e, run.offer_message_id, {uid[("folder", AKTE)]: "A", uid[("document", DOC_ALONE)]: "V"}
        ),
    )
    result = await _receive(rt, evaluation)
    assert result["evaluations"] == {"A": 1, "V": 1, "offen": 1}
    receipts = [m for m in await _messages(rt, run.id) if m.code == "0505"]
    assert receipts and dms_xdomea.read_reply(_read(receipts[0].path)).code == "0505"

    run = await _advance(rt, run.id)
    items = await _items(rt, run.id)
    assert items[("document", DOC_ALONE)].state == "deleted"
    destroyed = [c for c in rt.document_client.calls if c[1] == "delete"][0][2]
    assert destroyed["document_ids"] == [DOC_ALONE]
    assert destroyed["trigger"] == "aussonderung_destroyed"
    assert "nicht archivwürdig" in destroyed["reason"]
    assert items[("case", CASE)].state == "undecided"  # not evaluated: stays held
    assert items[("folder", AKTE)].state == "transferred" and run.state == "transferred"

    transfer = [m for m in await _messages(rt, run.id) if m.code == "0503"][0]
    with zipfile.ZipFile(transfer.path) as bundle:
        names = bundle.namelist()
        message_name = dms_xdomea.find_message(names, bundle.read)
        transferred = dms_xdomea.read_message(bundle.read(message_name))
        antrag = next(r for r in transferred.walk() if r.betreff == "Antrag")
        assert [v.nummer for v in antrag.history()] == ["1", "2"]
        first = antrag.history()[0].primary.dateiname
        assert bundle.read(first) == f"%PDF {DOC_IN_VORGANG} v1".encode()

    await _receive(
        rt,
        _answer(
            run, "4.0.0", lambda e: xm.empfangsbestaetigung(e, "0507", run.transfer_message_id)
        ),
    )
    imported = _answer(
        run,
        "4.0.0",
        lambda e: xm.importbestaetigung(
            e,
            "0506",
            run.transfer_message_id,
            [xm.ItemResult(uid[("folder", AKTE)], True, archivkennung="StA 12/345")],
        ),
    )
    assert (await _receive(rt, imported))["imported"] == 1
    run = await _advance(rt, run.id)
    items = await _items(rt, run.id)
    assert items[("folder", AKTE)].state == "deleted"
    assert items[("folder", AKTE)].archivkennung == "StA 12/345"
    folder_delete = [c for c in rt.folder_client.calls if c[1] == "delete"][0][2]
    assert (
        folder_delete["folder_ids"] == [AKTE]
        and folder_delete["trigger"] == "aussonderung_archived"
    )
    assert "StA 12/345" in folder_delete["reason"]
    doc_deletes = [c[2]["document_ids"] for c in rt.document_client.calls if c[1] == "delete"]
    assert sorted(doc_deletes[1]) == sorted([DOC_IN_AKTE, DOC_IN_VORGANG])
    # The undecided case keeps the run open until an admin releases it.
    assert run.state == "imported"
    async with rt.session_factory() as session:
        run = await session.get(service.Aussonderung, run.id)
        case_item = (await _items(rt, run.id))[("case", CASE)]
        case_item = await session.get(AussonderungItem, case_item.id)
        await service.release_item(rt, session, run, case_item, "anna")
        await session.commit()
    assert (await _run(rt, run.id)).state == "closed"
    assert rt.case_client.destroyed == []  # released, not destroyed
    assert "archival.aussonderung.closed" in rt.events


async def test_simplified_procedure_in_3_1_0_with_a_failed_import(rt):
    await _configure(rt, version="3.1.0", procedure="simplified")
    async with rt.session_factory() as session:
        run = await service.create_run(
            rt, session, selection=[("folder", AKTE), ("document", DOC_ALONE)], created_by="anna"
        )
        await session.commit()
    assert run.state == "transferred" and run.offer_message_id is None
    transfer = (await _messages(rt, run.id))[0]
    assert transfer.code == "0503" and transfer.filename.endswith(".zip")
    with zipfile.ZipFile(transfer.path) as bundle:
        xml = bundle.read(dms_xdomea.find_message(bundle.namelist(), bundle.read))
    assert dms_xdomea.validate(xml) == "3.1.0"
    records = dms_xdomea.read_message(xml).records
    assert [r.kind for r in records] == ["akte", "dokument"]  # 3.1.0: a Dokument on top

    items = await _items(rt, run.id)
    results = [
        xm.ItemResult(items[("folder", AKTE)].xdomea_uuid, True, archivkennung="K-1"),
        xm.ItemResult(items[("document", DOC_ALONE)].xdomea_uuid, False, ["Format nicht lesbar"]),
    ]
    # 3.1.0 answers name only the process id.
    await _receive(
        rt, _answer(run, "3.1.0", lambda e: xm.importbestaetigung(e, "0506", None, results))
    )
    run = await _advance(rt, run.id)
    items = await _items(rt, run.id)
    assert items[("folder", AKTE)].state == "deleted"
    assert items[("document", DOC_ALONE)].state == "import_failed"
    assert items[("document", DOC_ALONE)].error == "Format nicht lesbar"
    deleted_docs = [c[2]["document_ids"] for c in rt.document_client.calls if c[1] == "delete"]
    assert DOC_ALONE not in sum(deleted_docs, [])
    assert run.state == "imported"


async def test_answers_that_fit_no_run_are_kept_aside(rt):
    await _configure(rt)
    async with rt.session_factory() as session:
        run = await service.create_run(rt, session, selection=[("case", CASE)], created_by="anna")
        await session.commit()
    stranger = xm.Envelope(
        version="4.0.0",
        process_id="00000000-0000-4000-8000-000000000000",
        sender=ARCHIV,
        recipient=AMT,
    )
    with pytest.raises(service.AussonderungError, match="Kein Aussonderungslauf"):
        await _receive(
            rt, xm.empfangsbestaetigung(stranger, "0504", "11111111-1111-4111-8111-111111111111")
        )
    wrong_origin = _answer(
        run,
        "4.0.0",
        lambda e: xm.empfangsbestaetigung(e, "0504", "22222222-2222-4222-8222-222222222222"),
    )
    with pytest.raises(service.AussonderungError, match="andere Nachricht"):
        await _receive(rt, wrong_origin)
    with pytest.raises(service.AussonderungError, match="Ungültige Nachricht"):
        await _receive(rt, b"<kein/>")
    async with rt.session_factory() as session:
        unmatched = (
            (
                await session.execute(
                    select(AussonderungMessage).where(AussonderungMessage.status == "unmatched")
                )
            )
            .scalars()
            .all()
        )
    assert len(unmatched) == 2 and all(m.run_id is None for m in unmatched)


async def test_exchange_folder_out_and_in(rt):
    await _configure(rt, transport="exchange")
    async with rt.session_factory() as session:
        run = await service.create_run(rt, session, selection=[("case", CASE)], created_by="anna")
        await session.commit()
    out = list((rt.exchange_dir / "ausgang").iterdir())
    assert [p.name for p in out] == [(await _messages(rt, run.id))[0].filename]
    inbox = rt.exchange_dir / "eingang"
    inbox.mkdir(parents=True)
    (inbox / "a_0504.xml").write_bytes(
        _answer(run, "4.0.0", lambda e: xm.empfangsbestaetigung(e, "0504", run.offer_message_id))
    )
    (inbox / "kaputt.xml").write_bytes(b"<nichts/>")
    (inbox / "notiz.txt").write_text("bleibt liegen")
    assert await service.poll_exchange(rt) == 2
    assert (inbox / "verarbeitet" / "a_0504.xml").is_file()
    assert (inbox / "fehler" / "kaputt.xml").is_file()
    assert "Ungültige Nachricht" in (inbox / "fehler" / "kaputt.xml.fehler.txt").read_text()
    assert (inbox / "notiz.txt").is_file()
    assert (await _run(rt, run.id)).state == "offer_received"


async def test_cancel_before_the_transfer_only(rt):
    await _configure(rt)
    async with rt.session_factory() as session:
        run = await service.create_run(rt, session, selection=[("folder", AKTE)], created_by="anna")
        await session.commit()
        await service.cancel(rt, session, run, "anna")
        await session.commit()
    assert run.state == "cancelled"
    released = [c for c in rt.folder_client.calls if c[1] == "release"]
    assert released[0][2]["folder_ids"] == [AKTE, VORGANG]
    # The folder is due again for the next run.
    async with rt.session_factory() as session:
        assert ("folder", AKTE) in {
            (c["kind"], c["object_id"]) for c in await service.due_candidates(rt, session)
        }

    await _configure(rt, procedure="simplified")
    async with rt.session_factory() as session:
        transferred = await service.create_run(
            rt, session, selection=[("folder", AKTE)], created_by="anna"
        )
        await session.commit()
        with pytest.raises(service.AussonderungError, match="Nach der Übergabe"):
            await service.cancel(rt, session, transferred, "anna")


async def test_nothing_happens_without_an_archive(rt):
    async with rt.session_factory() as session:
        with pytest.raises(service.AussonderungError, match="Kein Archiv"):
            await service.create_run(rt, session, selection=None, created_by="anna")
    await service.run_tick(rt)
    modes = [c[2] for c in rt.folder_client.calls if c[1] == "mode"]
    assert modes == [{"active": False}]


# --- API ---------------------------------------------------------------------


@pytest.fixture
def client(rt, monkeypatch, tmp_path):
    with TestClient(app) as c:
        names = (
            "permission_client",
            "folder_client",
            "document_client",
            "case_client",
            "object_type_client",
            "approval_client",
        )
        originals = {name: getattr(app.state, name) for name in names}
        permissions = AsyncMock()
        permissions.has_permission.side_effect = lambda principal, permission: (
            principal == "loeschadmin"
        )
        app.state.permission_client = permissions
        approvals = AsyncMock()
        approvals.requires_approval.return_value = False
        app.state.approval_client = approvals
        app.state.folder_client = rt.folder_client
        app.state.document_client = rt.document_client
        app.state.case_client = rt.case_client
        app.state.object_type_client = rt.object_type_client
        app.state.aussonderung_work_dir = str(tmp_path / "api-work")
        app.state.xdomea_exchange_dir = None
        yield c
        # The real clients back for the shutdown, which closes them.
        for name, value in originals.items():
            setattr(app.state, name, value)


ADMIN = {"X-DMS-Principal": "loeschadmin"}


def test_api_config_runs_download_and_inbox(client, rt):
    assert client.get("/aussonderung/config", headers={"X-DMS-Principal": "x"}).status_code == 403
    form = {"enabled": True, "archive_name": ARCHIV.name, "sender_name": AMT.name}
    assert (
        client.put(
            "/aussonderung/config", json={**form, "archive_name": ""}, headers=ADMIN
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/aussonderung/config", json={**form, "transport": "exchange"}, headers=ADMIN
        ).status_code
        == 422
    )
    saved = client.put("/aussonderung/config", json=form, headers=ADMIN)
    assert saved.status_code == 200 and saved.json()["version"] == "4.0.0"
    assert ("PUT", "mode", {"active": True}) in rt.folder_client.calls

    due = client.get("/aussonderung/due", headers=ADMIN).json()
    assert len(due) == 3
    created = client.post(
        "/aussonderung/runs",
        json={"selection": [{"kind": "case", "object_id": CASE}]},
        headers=ADMIN,
    )
    assert created.status_code == 201, created.text
    run = created.json()
    assert run["state"] == "offered" and run["counts"] == {"offered": 1}
    message = run["messages"][0]
    download = client.get(f"/aussonderung/messages/{message['id']}", headers=ADMIN)
    assert download.status_code == 200 and dms_xdomea.validate(download.content) == "4.0.0"

    envelope = xm.Envelope(version="4.0.0", process_id=run["id"], sender=ARCHIV, recipient=AMT)
    answer = xm.empfangsbestaetigung(envelope, "0504", message["message_uuid"])
    uploaded = client.post(
        "/aussonderung/inbox",
        files={"file": ("0504.zip", _zip(answer), "application/zip")},
        headers=ADMIN,
    )
    assert uploaded.status_code == 200, uploaded.text
    assert (
        client.get(f"/aussonderung/runs/{run['id']}", headers=ADMIN).json()["state"]
        == "offer_received"
    )
    assert client.get("/aussonderung/runs", headers=ADMIN).json()[0]["id"] == run["id"]
    again = client.post(
        "/aussonderung/runs",
        json={"selection": [{"kind": "case", "object_id": CASE}]},
        headers=ADMIN,
    )
    assert again.status_code == 409  # already in a run
    cancelled = client.post(f"/aussonderung/runs/{run['id']}/cancel", headers=ADMIN)
    assert cancelled.json()["state"] == "cancelled"


def _zip(xml: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("x_Aussonderung.AnbietungEmpfangBestaetigen.0504.xml", xml)
    return buffer.getvalue()


# --- Abgabe confirmations (P105-S15) -----------------------------------------


async def test_the_recipient_confirms_an_abgabe_in_4_0_0_and_3_1_0(rt):
    from archival_service.aussonderung import abgabe

    for version in ("4.0.0", "3.1.0"):
        records = [
            xm.Sgo(
                kind="Dokument",
                uuid=xm.deterministic_uuid("document", f"d-{version}"),
                versions=[xm.FileVersion("1", xm.package_filename(f"d-{version}", 1, None))],
            )
        ]
        sent_env = xm.Envelope(
            version=version,
            process_id=xm.deterministic_uuid("p", version),
            sender=AMT,
            recipient=ARCHIV,
        )
        package = _zip_named(f"x_{xm.CODES['0401']}.xml", xm.abgabe(sent_env, records))
        async with rt.session_factory() as session:
            row = await abgabe.record_outgoing(
                rt,
                session,
                package,
                kind="document",
                object_id=f"d-{version}",
                partner="Landratsamt",
                created_by="anna",
            )
            await session.commit()
        assert row.state == "sent" and row.version == version
        origin = sent_env.message_id if version == "4.0.0" else None

        def answer_env(version=version, process_id=sent_env.process_id):
            return xm.Envelope(version=version, process_id=process_id, sender=ARCHIV, recipient=AMT)

        received = await _receive(rt, xm.empfangsbestaetigung(answer_env(), "0403", origin))
        assert received["state"] == "received"
        result = await _receive(
            rt,
            xm.importbestaetigung(
                answer_env(),
                "0402",
                origin,
                [xm.ItemResult(records[0].uuid, False, ["Typ unbekannt"])],
            ),
        )
        assert result["state"] == "import_failed"
        async with rt.session_factory() as session:
            stored = await session.get(abgabe.Abgabe, row.id)
            assert stored.outcomes[0]["errors"] == ["Typ unbekannt"]

    stray = xm.Envelope(
        version="4.0.0", process_id=xm.deterministic_uuid("unbekannt"), sender=ARCHIV, recipient=AMT
    )
    with pytest.raises(service.AussonderungError, match="keine Abgabe"):
        await _receive(
            rt, xm.empfangsbestaetigung(stray, "0403", "33333333-3333-4333-8333-333333333333")
        )


async def test_exports_of_one_object_in_both_versions_get_their_own_answers(rt):
    """Live finding P105-S15: two exports of one document share the
    deterministic process id; the 3.1.0 answers (no origin) must not go to
    the newer 4.0.0 Abgabe."""
    from archival_service.aussonderung import abgabe

    process = xm.deterministic_uuid("document", "d-both", "abgabe-prozess")
    record = xm.Sgo(
        kind="Dokument",
        uuid=xm.deterministic_uuid("document", "d-both"),
        versions=[xm.FileVersion("1", xm.package_filename("d-both", 1, None))],
    )
    rows = {}
    for version in ("3.1.0", "4.0.0", "3.1.0"):
        sent = xm.Envelope(version=version, process_id=process, sender=AMT, recipient=ARCHIV)
        package = _zip_named(f"x_{xm.CODES['0401']}.xml", xm.abgabe(sent, [record]))
        async with rt.session_factory() as session:
            row = await abgabe.record_outgoing(
                rt,
                session,
                package,
                kind="document",
                object_id="d-both",
                partner="LRA",
                created_by="anna",
            )
            await session.commit()
        rows.setdefault(version, []).append(row.id)

    def answer(version):
        return xm.Envelope(version=version, process_id=process, sender=ARCHIV, recipient=AMT)

    first = await _receive(
        rt, xm.importbestaetigung(answer("3.1.0"), "0402", None, [xm.ItemResult(record.uuid, True)])
    )
    assert first["abgabe_id"] == rows["3.1.0"][1] and first["state"] == "imported"
    second = await _receive(
        rt, xm.importbestaetigung(answer("3.1.0"), "0402", None, [xm.ItemResult(record.uuid, True)])
    )
    # The newest is done, so the second answer goes to the one still waiting.
    assert second["abgabe_id"] == rows["3.1.0"][0]
    async with rt.session_factory() as session:
        assert (await session.get(abgabe.Abgabe, rows["4.0.0"][0])).state == "sent"


async def test_an_imported_abgabe_is_confirmed_at_once(rt):
    from archival_service.aussonderung import abgabe
    from dms_xdomea import testing

    for incoming, answered in (("4.0.0", "4.0.0"), ("3.1.0", "3.1.0"), ("3.0.0", "3.1.0")):
        package = testing.package_zip(incoming)
        async with rt.session_factory() as session:
            row = await abgabe.confirm_incoming(rt, session, package, created_by="anna")
            await session.commit()
            messages = (
                (
                    await session.execute(
                        select(AussonderungMessage).where(AussonderungMessage.abgabe_id == row.id)
                    )
                )
                .scalars()
                .all()
            )
        assert row.direction == "in" and row.state == "confirmed" and row.version == answered
        assert row.partner == "Bauamt alt"
        assert sorted(m.code for m in messages) == ["0402", "0403"]
        sent = dms_xdomea.read_message(dms_xdomea.messages and _zip_message(package))
        for m in messages:
            xml = _read(m.path)
            assert dms_xdomea.validate(xml) == answered
            reply = dms_xdomea.read_reply(xml)
            assert reply.header.process_id == sent.header.process_id
            assert reply.header.recipient == "Bauamt alt"
            if answered == "4.0.0":
                assert reply.header.origin_id == sent.header.message_id
            if m.code == "0402":
                assert [o.uuid for o in reply.outcomes] == [r.uuid for r in sent.records]


def _zip_named(name: str, xml: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(name, xml)
    return buffer.getvalue()


def _zip_message(package: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(package)) as bundle:
        return bundle.read(dms_xdomea.find_message(bundle.namelist(), bundle.read))


def test_with_four_eyes_a_config_change_waits_for_approval(client, rt):
    """P107-S2 (ADR 0291): with the action type on, the change becomes an
    approval request (202) and nothing changes yet."""
    approvals = app.state.approval_client
    approvals.requires_approval.return_value = True
    approvals.create_request.return_value = {"id": "req-7"}
    form = {"enabled": True, "archive_name": ARCHIV.name, "sender_name": AMT.name}
    pending = client.put("/aussonderung/config", json=form, headers=ADMIN)
    assert pending.status_code == 202, pending.text
    body = pending.json()
    assert body["pending_approval_request_id"] == "req-7" and body["enabled"] is False
    kwargs = approvals.create_request.await_args.kwargs
    assert kwargs["action_type"] == "archival.aussonderung.config_update"
    assert kwargs["initiated_by"] == "loeschadmin" and kwargs["payload"]["config"]["enabled"]
    assert not [c for c in rt.folder_client.calls if c[1] == "mode"]


async def test_an_approved_config_change_is_applied_as_its_initiator(rt):
    handler = approvals_consumer.make_handler(lambda: rt)
    event = Event(
        event_type="permission.approval.approved",
        service_name="permission-service",
        payload={
            "request_id": "req-7",
            "action_type": "archival.aussonderung.config_update",
            "initiated_by": "loeschadmin",
            "approved_by": "leitung",
            "payload": {"config": {"enabled": True, "archive_name": ARCHIV.name,
                                   "sender_name": AMT.name, "id": 99}},
        },
    )  # fmt: skip
    await handler(event.to_bytes())
    other = Event(
        event_type="permission.approval.approved",
        service_name="permission-service",
        payload={"action_type": "folder.force_delete", "payload": {"folder_id": "x"}},
    )
    await handler(other.to_bytes())
    async with rt.session_factory() as session:
        config = await service.get_config(session)
        assert (config.enabled, config.archive_name, config.updated_by) == (
            True,
            ARCHIV.name,
            "loeschadmin",
        )
        assert config.id == 1
    assert ("PUT", "mode", {"active": True}) in rt.folder_client.calls
    assert "archival.aussonderung.config_changed" in rt.events


async def test_the_0503_carries_the_linked_contacts(rt):
    """P108-S5b (ADR 0292): the Beteiligte of folders, documents and cases
    travel as `Kontakt` / `WeitererKontakt` (4.0.0 only)."""
    calls = []

    class Contacts:
        async def linked(self, kind, ids):
            calls.append((kind, sorted(ids)))
            if kind == "folder":
                return {"f-1": [{"role": "participant", "role_label": "Antragsteller",
                                 "contact": {"kind": "organisation",
                                             "organisation_name": "Bauherr GmbH"}}]}  # fmt: skip
            return {}

    rt.contact_client = Contacts()
    builder = service._Builder(rt, "4.0.0", with_files=False)
    akte = await builder.folder({"id": "f-1", "name": "Bauakte", "children": []}, {})
    await builder.attach_contacts()
    assert [k.rolle for k in akte.kontakte] == ["Beteiligter: Antragsteller"]
    assert ("folder", ["f-1"]) in calls
    old = service._Builder(rt, "3.1.0", with_files=False)
    plain = await old.folder({"id": "f-1", "name": "Bauakte", "children": []}, {})
    await old.attach_contacts()
    assert plain.kontakte == []


async def test_the_0503_says_medium_and_standort_and_carries_a_paper_item(rt):
    """P108-S6b (ADR 0292): every record has its `Medium`; the Akte's
    `Standort` names its paper items' locations by label; a paper item is
    a Dokument without a Version and no file is fetched for it."""
    import dms_xdomea

    builder = service._Builder(rt, "4.0.0", with_files=True)
    docs = {
        "f-1": [
            {"id": "d-paper", "title": "Bauantrag (Papier)", "medium": "paper",
             "location_key": "R1", "versions": []},
            {"id": "d-file", "title": "Lageplan", "medium": "electronic", "versions": [
                {"version_number": 1, "filename": "plan.pdf",
                 "content_type": "application/pdf"}]},
        ]
    }  # fmt: skip
    akte = await builder.folder({"id": "f-1", "name": "Bauakte", "children": []}, docs)
    await builder.attach_media([akte])
    assert (akte.medium, akte.standort) == ("hybrid", "Raum 1, Schrank 3")
    assert [d.medium for d in akte.children] == ["paper", "electronic"]
    assert [doc_id for doc_id, _ in builder.files.values()] == ["d-file"]
    envelope = xm.Envelope(
        version="4.0.0",
        process_id=xm.deterministic_uuid("run", "paper"),
        sender=AMT,
        recipient=ARCHIV,
    )
    data = xm.aussonderung(envelope, [akte])
    dms_xdomea.validate(data)
    [read] = dms_xdomea.read_message(data).records
    assert (read.medium, read.standort) == ("hybrid", "Raum 1, Schrank 3")


class PlanTypes(Types):
    def __init__(self, units):
        self.units = units

    async def released_aktenplan_unit(self, unit_id):
        return self.units.get(unit_id)


@pytest.mark.parametrize("art, proposal", [("A", "A"), ("B", None), ("V", "V")])
async def test_the_offer_names_the_unit_and_its_aussonderungsart(rt, art, proposal):
    """P109-S6 (ADR 0293 Decision 5): the Akte at a unit carries
    `Aktenplaneinheit`, the Aussonderungsart of the released unit and its
    retention; A and V are the evaluation proposal, B leaves it to the
    archive. The generated Aktenzeichen goes out as Kennzeichen."""
    import dms_xdomea

    rt.object_type_client = PlanTypes(
        {"u-7": {"unit_id": "u-7", "kennzeichen": "01.2", "title": "Personal",
                 "aussonderungsart": art, "retention_years": 10}}
    )  # fmt: skip
    builder = service._Builder(rt, "4.0.0", with_files=False)
    tree = {"id": "f-u", "name": "Personalakte Muster", "children": [],
            "aktenplan_unit_id": "u-7", "aussonderungsart": "V",
            "kennzeichen": "01.2-2026/001"}  # fmt: skip
    akte = await builder.folder(tree, {})
    assert akte.aktenplaneinheit == ("01.2", "Personal")
    assert (akte.aussonderungsart, akte.bewertungsvorschlag) == (art, proposal)
    assert (akte.kennzeichen, akte.aufbewahrung_jahre) == ("01.2-2026/001", 10)
    data = xm.aussonderung(
        xm.Envelope(version="4.0.0", process_id=xm.deterministic_uuid("run", art),
                    sender=AMT, recipient=ARCHIV),
        [akte],
    )  # fmt: skip
    dms_xdomea.validate(data)


async def test_a_unit_gone_from_the_plan_falls_back_to_the_file(rt):
    rt.object_type_client = PlanTypes({})
    builder = service._Builder(rt, "4.0.0", with_files=False)
    tree = {"id": "f-g", "name": "Alt", "children": [], "aktenplan_unit_id": "u-x",
            "aussonderungsart": "B"}  # fmt: skip
    akte = await builder.folder(tree, {})
    assert akte.aktenplaneinheit is None
    assert (akte.aussonderungsart, akte.bewertungsvorschlag) == ("B", None)
