"""Runs with a mapping, test runs, delta runs and four-eyes (P105-S3, ADR
0283 Decisions 4 and 5) - against an in-memory upstream."""

import uuid
from datetime import UTC, datetime

from import_service import report, runs
from import_service.models import ImportItem, ImportRun
from import_service.settings import Settings
from sqlalchemy import select
from support import FakeUpstream

AKTE = {
    "id": 9,
    "name": "Bauakte",
    "applies_to": "document",
    "default_retention_days": 3650,
    "attributes": [{"name": "Aktenzeichen", "type": "string"}, {"name": "Eingang", "type": "date"}],
}
MAPPING = {
    "principals": {
        "mueller": {"type": "user", "id": "alice"},
        "BA": {"type": "group", "name": "Bauamt"},
    },
    "types": [{"path": "Bau/**", "object_type": "Bauakte"}],
    "attributes": {
        "Az": {"attribute": "Aktenzeichen"},
        "Datum": {"attribute": "Eingang", "convert": "date"},
    },
}


def _settings(root) -> Settings:
    return Settings(import_allowed_roots=[str(root)], workspace_dir=str(root / "_work"))


def _share(root):
    (root / "Bau").mkdir(parents=True)
    (root / "Bau" / "antrag.txt").write_bytes(b"Antrag")
    (root / "Bau" / "plan.txt").write_bytes(b"Plan")
    (root / "manifest.csv").write_text(
        "file;attr.Az;attr.Datum;document_created_at;rights\n"
        "Bau/antrag.txt;B-1;03.02.2001;03.02.2001;mueller:lesen|BA:schreiben|fremd:lesen\n"
        "Bau/plan.txt;B-2;01.01.2024;01.01.2024;\n",
        encoding="utf-8",
    )
    (root / "rights.csv").write_text("path;principal;right\nBau;BA:Leitung;voll\n")
    return root


async def _new_run(session_factory, root, mode="production", **extra) -> str:
    run_id = str(uuid.uuid4())
    values = {
        "name": "Bauamt",
        "source_kind": "path",
        "source_path": str(root),
        "source_system": "Altablage",
        "target_folder_id": "target",
        "mode": mode,
        "state": "queued",
        "counts": {},
        "unlisted_files": [],
        "created_by": "alice",
        "created_at": runs.utcnow(),
        "mapping": MAPPING,
        "notes": {},
        **extra,
    }
    async with session_factory() as session:
        session.add(ImportRun(id=run_id, **values))
        await session.commit()
    return run_id


def _runtime(session_factory, upstream, settings, events=None):
    async def publish(event_type, subject, payload, actor):
        if events is not None:
            events.append((event_type, payload))

    async def maintenance_active():
        return False

    return runs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=settings,
        publish=publish,
        maintenance_active=maintenance_active,
    )


async def _items(session_factory, run_id) -> dict[str, ImportItem]:
    async with session_factory() as session:
        rows = (
            await session.execute(select(ImportItem).where(ImportItem.run_id == run_id))
        ).scalars()
        return {row.source_id: row for row in rows}


async def _run(session_factory, run_id) -> ImportRun:
    async with session_factory() as session:
        return await session.get(ImportRun, run_id)


async def test_mapping_sets_types_attributes_and_grants_rights(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    run = await _run(session_factory, run_id)
    assert run.state == "completed"
    items = await _items(session_factory, run_id)
    antrag = upstream.documents[items["Bau/antrag.txt"].target_id]
    assert antrag["object_type_id"] == 9
    assert antrag["attributes"] == {"Aktenzeichen": "B-1", "Eingang": "2001-02-03"}
    # Rights: alice reads, the group Bauamt writes, the unknown one is noted.
    granted = {
        (a["principal_type"], a["principal_id"], a["role_id"], a["resource_id"])
        for a in upstream.granted
    }
    assert granted == {
        ("user", "alice", 1, antrag["id"]),
        ("group", "g-1", 2, antrag["id"]),
    }
    rights = items["Bau/antrag.txt"].rights_result
    assert [r["status"] for r in rights] == ["created", "created", "unmapped"]
    # The folder right names a principal no mapping knows.
    assert items["folder:Bau"].rights_result[0]["status"] == "unmapped"
    assert run.counts["rights"] == {"created": 2, "unmapped": 2}
    # Retention: 10 years from 2001 ran out in the legacy system already.
    assert items["Bau/antrag.txt"].details["retention_expired"] is True
    assert "retention_expired" not in items["Bau/plan.txt"].details
    assert run.counts["retention_expired"] == 1

    async with session_factory() as session:
        built = await report.build(session, await session.get(ImportRun, run_id))
    assert built["unmapped"]["principals"] == {
        "fremd: nicht zugeordnet": 1,
        "BA:Leitung: nicht zugeordnet": 1,
    }
    assert built["summary"]["documents_per_minute"] is not None
    text = report.to_csv(built)
    assert "mueller (lesen) → Lesen" in text
    assert "Aufbewahrung im Altsystem abgelaufen" in text


async def test_assignments_waiting_for_four_eyes_are_counted(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    upstream.assignment_status = "pending_approval"
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    assert (await _run(session_factory, run_id)).counts["rights"]["pending_approval"] == 2


async def test_a_resumed_run_does_not_grant_twice(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    upstream.fail_once.add("plan.txt")
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)
    assert (await _run(session_factory, run_id)).state == "completed_with_errors"
    assert len(upstream.granted) == 2
    async with session_factory() as session:
        (await session.get(ImportRun, run_id)).state = "queued"
        await session.commit()
    await runs.tick(rt)

    assert (await _run(session_factory, run_id)).state == "completed"
    assert len(upstream.granted) == 2


async def test_a_type_value_without_a_type_is_reported(session_factory, tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    (root / "a.txt").write_bytes(b"A")
    (root / "manifest.csv").write_text("file;object_type;attr.Feld\na.txt;Vertrag;x\n")
    upstream = FakeUpstream(types=[AKTE])
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root, mode="validate", mapping=None)

    await runs.tick(rt)

    async with session_factory() as session:
        built = await report.build(session, await session.get(ImportRun, run_id))
    assert built["unmapped"]["types"] == {"Vertrag": 1}


async def test_a_test_run_loads_into_its_own_folder_as_test_records(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root, mode="test")

    await runs.tick(rt)

    run = await _run(session_factory, run_id)
    assert run.state == "completed"
    test_folder = upstream.folders[run.test_folder_id]
    assert test_folder["parent"] == "target"
    assert test_folder["name"].startswith("Testlauf Bauamt ")
    items = await _items(session_factory, run_id)
    assert upstream.folders[items["folder:Bau"].target_id]["parent"] == run.test_folder_id
    document = upstream.documents[items["Bau/antrag.txt"].target_id]
    assert document["provenance"]["test"] is True
    # A test record keeps no retention, so nothing ran out.
    assert run.counts["retention_expired"] == 0


async def _finish(session_factory, run_id):
    async with session_factory() as session:
        run = await session.get(ImportRun, run_id)
        run.state, run.finished_at = "completed", datetime.now(UTC)
        await session.commit()


async def test_a_delta_run_adds_only_what_changed(session_factory, tmp_path):
    root = tmp_path / "share"
    (root / "Akten").mkdir(parents=True)
    for name in ("a", "b", "c"):
        (root / "Akten" / f"{name}.txt").write_bytes(name.encode())
    upstream = FakeUpstream()
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    first = await _new_run(session_factory, root, mapping=None)
    await runs.tick(rt)
    assert (await _run(session_factory, first)).state == "completed"
    loaded = await _items(session_factory, first)

    # Since: a changed, b unchanged, c removed, d new.
    (root / "Akten" / "a.txt").write_bytes(b"a, zweite Fassung")
    (root / "Akten" / "c.txt").unlink()
    (root / "Akten" / "d.txt").write_bytes(b"d")
    delta = await _new_run(session_factory, root, mapping=None, delta_of=first)
    await runs.tick(rt)

    run = await _run(session_factory, delta)
    assert run.state == "completed"
    items = await _items(session_factory, delta)
    assert items["Akten/b.txt"].state == "unchanged"
    changed = items["Akten/a.txt"]
    assert changed.state == "loaded" and changed.target_id == loaded["Akten/a.txt"].target_id
    versions = upstream.documents[changed.target_id]["versions"]
    assert len(versions) == 2 and changed.details["checksums_match"] is True
    assert items["Akten/d.txt"].details["delta"] == "new"
    assert len(upstream.documents) == 4  # a, b, c from before, d new
    assert run.notes["removed_in_source"] == ["Akten/c.txt"]
    async with session_factory() as session:
        built = await report.build(session, await session.get(ImportRun, delta))
    assert built["summary"]["delta"] == {"updated": 1, "unchanged": 1, "new": 1}
    assert built["summary"]["removed_in_source"] == 1

    # A delta of the delta continues from the newest state.
    (root / "Akten" / "a.txt").write_bytes(b"a, dritte Fassung")
    await _finish(session_factory, delta)
    third = await _new_run(session_factory, root, mapping=None, delta_of=delta)
    await runs.tick(rt)
    items = await _items(session_factory, third)
    assert items["Akten/a.txt"].details["delta"] == "updated"
    assert items["Akten/d.txt"].state == "unchanged"
    assert len(upstream.documents[changed.target_id]["versions"]) == 3


async def test_a_delta_with_more_versions_in_the_manifest(session_factory, tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    (root / "v1.txt").write_bytes(b"1")
    (root / "v2.txt").write_bytes(b"2")
    (root / "manifest.csv").write_text("document;file;version\nX;v1.txt;1\n")
    upstream = FakeUpstream()
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    first = await _new_run(session_factory, root, mapping=None)
    await runs.tick(rt)
    (root / "manifest.csv").write_text("document;file;version\nX;v1.txt;1\nX;v2.txt;2\n")
    delta = await _new_run(session_factory, root, mapping=None, delta_of=first)
    await runs.tick(rt)

    item = (await _items(session_factory, delta))["X"]
    assert item.state == "loaded" and item.details["delta_from"] == 1
    assert [v["version_number"] for v in upstream.documents[item.target_id]["versions"]] == [1, 2]


async def test_an_approved_production_start_is_queued(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    events = []
    rt = _runtime(session_factory, upstream, _settings(tmp_path), events)
    request = await upstream.request_approval(
        action_type=runs.APPROVAL_ACTION, payload={}, actor="alice"
    )
    run_id = await _new_run(
        session_factory,
        root,
        state="awaiting_approval",
        approval_request_id=request["id"],
        notes={"state_before_approval": "validated"},
    )

    # Still pending: nothing happens.
    assert await runs.tick(rt) is None
    assert (await _run(session_factory, run_id)).state == "awaiting_approval"

    request["status"], request["approved_by"] = "approved", "bob"
    assert await runs.tick(rt) == run_id
    run = await _run(session_factory, run_id)
    assert run.state == "completed" and run.notes["approved_by"] == "bob"
    assert ("import.run.approval_decided", {"name": "Bauamt", "status": "approved"}) in events


async def test_a_rejected_production_start_goes_back(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    request = await upstream.request_approval(
        action_type=runs.APPROVAL_ACTION, payload={}, actor="alice"
    )
    run_id = await _new_run(
        session_factory,
        root,
        state="awaiting_approval",
        approval_request_id=request["id"],
        notes={"state_before_approval": "validated"},
    )
    request["status"], request["reason"] = "rejected", "Zielordner falsch"

    assert await runs.tick(rt) is None

    run = await _run(session_factory, run_id)
    assert run.state == "validated"
    assert run.error == "Freigabe abgelehnt: Zielordner falsch"
    assert upstream.documents == {}


async def test_rights_on_a_reused_record_are_not_granted_twice(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    (root / "rights.csv").write_text("path;principal;right\nBau;BA;voll\n")
    upstream = FakeUpstream(types=[AKTE])
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    first = await _new_run(session_factory, root)
    await runs.tick(rt)
    granted = len(upstream.granted)
    items = await _items(session_factory, first)
    # A record with rights is registered in the permission tree below its
    # parent before they are granted.
    assert upstream.resources[items["folder:Bau"].target_id] == "target"
    antrag = items["Bau/antrag.txt"].target_id
    assert upstream.resources[antrag] == items["folder:Bau"].target_id

    # A second run into the same target reuses the folder "Bau" and its right.
    second = await _new_run(session_factory, root)
    await runs.tick(rt)
    folder = (await _items(session_factory, second))["folder:Bau"]
    assert folder.target_id == items["folder:Bau"].target_id
    assert folder.rights_result[0]["status"] == "existing"
    assert len(upstream.granted) == granted + 2  # only the new document's rights
    run = await _run(session_factory, second)
    assert run.counts["rights"] == {"existing": 1, "created": 2, "unmapped": 1}
    async with session_factory() as session:
        built = report.build(session, await session.get(ImportRun, second))
        text = report.to_csv(await built)
    assert "BA (voll) → Vollzugriff (bestand schon)" in text


async def test_a_test_run_is_discarded_in_batches(session_factory, tmp_path, monkeypatch):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[AKTE])
    events = []
    rt = _runtime(session_factory, upstream, _settings(tmp_path), events)
    run_id = await _new_run(session_factory, root, mode="test")
    await runs.tick(rt)
    # One document is gone already (a crashed earlier attempt).
    upstream.documents.pop(next(iter(upstream.documents)))
    monkeypatch.setattr(runs, "DISCARD_BATCH", 1)
    async with session_factory() as session:
        run = await session.get(ImportRun, run_id)
        run.notes = {"state_before_discard": run.state}
        run.state, run.heartbeat_at = "discarding", None
        await session.commit()

    assert await runs.tick(rt) == run_id

    run = await _run(session_factory, run_id)
    assert run.state == "discarded" and run.discarded_at is not None
    assert run.notes["discarded"] == {"documents": 1, "folders": 2, "missing": 1}
    assert upstream.documents == {} and set(upstream.folders) == {"target"}
    assert events[-1][0] == "import.run.discarded"
