"""Running imports (P105-S2, ADR 0283 Decision 4): validate, load with
provenance and versions, reconcile checksums, resume, maintenance mode -
against an in-memory upstream."""

import uuid
from datetime import timedelta

import pytest
from import_service import runs
from import_service.models import ImportItem, ImportRun
from import_service.settings import Settings
from sqlalchemy import select
from support import FakeUpstream

BESCHEID = {
    "id": 7,
    "name": "Bescheid",
    "applies_to": "document",
    "attributes": [
        {"name": "Az", "type": "string", "required": True},
        {"name": "Eilig", "type": "boolean"},
        {"name": "Datum", "type": "date"},
    ],
}


def _share(root):
    (root / "Akten" / "2019").mkdir(parents=True)
    (root / "Akten" / "2019" / "a.txt").write_bytes(b"A")
    (root / "Akten" / "b.txt").write_bytes(b"B")
    (root / "c.txt").write_bytes(b"C")
    return root


def _settings(root) -> Settings:
    return Settings(import_allowed_roots=[str(root)], workspace_dir=str(root / "_work"))


async def _new_run(session_factory, root, mode="production", **extra) -> str:
    run_id = str(uuid.uuid4())
    async with session_factory() as session:
        session.add(
            ImportRun(
                id=run_id,
                name="Altablage",
                source_kind="path",
                source_path=str(root),
                source_system="Altablage",
                target_folder_id="target",
                mode=mode,
                state="queued",
                counts={},
                unlisted_files=[],
                created_by="alice",
                created_at=runs.utcnow(),
                **extra,
            )
        )
        await session.commit()
    return run_id


def _runtime(session_factory, upstream, settings, events=None, maintenance=False):
    async def publish(event_type, subject, payload, actor):
        if events is not None:
            events.append((event_type, payload))

    async def maintenance_active():
        return maintenance() if callable(maintenance) else maintenance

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


async def _state(session_factory, run_id) -> ImportRun:
    async with session_factory() as session:
        return await session.get(ImportRun, run_id)


async def test_a_share_is_loaded_with_its_folders_and_provenance(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream()
    events = []
    rt = _runtime(session_factory, upstream, _settings(tmp_path), events)
    run_id = await _new_run(session_factory, root)

    assert await runs.tick(rt) == run_id

    run = await _state(session_factory, run_id)
    assert run.state == "completed"
    assert run.counts["documents"] == {"loaded": 3} and run.counts["folders"] == {"loaded": 2}
    assert run.counts["versions_loaded"] == 3
    items = await _items(session_factory, run_id)
    # The folder tree is rebuilt below the target, documents in their folders.
    akten = upstream.folders[items["folder:Akten"].target_id]
    assert akten["parent"] == "target" and akten["name"] == "Akten"
    assert upstream.folders[items["folder:Akten/2019"].target_id]["parent"] == akten["id"]
    document = upstream.documents[items["Akten/2019/a.txt"].target_id]
    assert document["folder_id"] == items["folder:Akten/2019"].target_id
    assert document["provenance"]["system"] == "Altablage"
    assert document["provenance"]["source_id"] == "Akten/2019/a.txt"
    assert document["provenance"]["run_id"] == run_id
    assert upstream.documents[items["c.txt"].target_id]["folder_id"] == "target"
    assert items["c.txt"].target_checksums == items["c.txt"].source_checksums
    # Everything happened on alice's behalf.
    assert upstream.actors == {"alice"}
    assert [kind for kind, _ in events] == ["import.run.started", "import.run.finished"]
    assert events[-1][1]["state"] == "completed"


async def test_versions_types_and_attributes_from_a_manifest(session_factory, tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    (root / "v1.txt").write_bytes(b"eins")
    (root / "v2.txt").write_bytes(b"zwei")
    (root / "manifest.csv").write_text(
        "document;file;version;title;object_type;attr.Az;attr.Eilig;attr.Datum;created_by;comment\n"
        "B1;v1.txt;1;Bescheid;bescheid;63-1;ja;04.03.2019;m.muster;\n"
        "B1;v2.txt;2;;;;;;k.koch;Korrektur\n"
    )
    upstream = FakeUpstream(types=[BESCHEID])
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    item = (await _items(session_factory, run_id))["B1"]
    assert item.state == "loaded" and item.versions_loaded == 2
    document = upstream.documents[item.target_id]
    assert document["object_type_id"] == 7
    assert document["attributes"] == {"Az": "63-1", "Eilig": True, "Datum": "2019-03-04"}
    assert [v["provenance"] for v in document["versions"]] == [
        {"created_by": "m.muster"},
        {"created_by": "k.koch", "comment": "Korrektur"},
    ]
    assert document["versions"][1]["comment"] == "Korrektur"


async def test_validate_writes_nothing_and_a_validated_run_loads(session_factory, tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    (root / "ok.txt").write_bytes(b"ok")
    (root / "manifest.json").write_text(
        '[{"id": "1", "file": "ok.txt", "object_type": "Bescheid", "attributes": {"Az": "1"}},'
        ' {"id": "2", "file": "fehlt.txt"},'
        ' {"id": "3", "file": "ok.txt", "object_type": "Unbekannt"},'
        ' {"id": "4", "file": "ok.txt", "object_type": "Bescheid", "attributes": {"Erfunden": 1}},'
        ' {"id": "5", "file": "ok.txt", "title": "streng", "object_type": "Bescheid"}]'
    )
    upstream = FakeUpstream(types=[BESCHEID])
    upstream.validate_errors["streng"] = ["Pflichtfeld 'Az' fehlt"]
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root, mode="validate")

    await runs.tick(rt)

    assert (await _state(session_factory, run_id)).state == "validated"
    assert upstream.documents == {}
    items = await _items(session_factory, run_id)
    assert items["1"].state == "valid"
    assert items["2"].error == "Datei fehlt: fehlt.txt"
    assert items["3"].error == "Objekttyp 'Unbekannt' unbekannt"
    assert "gibt es im Typ" in items["4"].error
    assert items["5"].error == "Pflichtfeld 'Az' fehlt"

    # Started for real, the same ledger loads only what is valid.
    async with session_factory() as session:
        run = await session.get(ImportRun, run_id)
        run.mode, run.state = "production", "queued"
        await session.commit()
    await runs.tick(rt)
    run = await _state(session_factory, run_id)
    assert run.state == "completed_with_errors"
    assert run.counts["documents"] == {"loaded": 1, "invalid": 4}
    assert len(upstream.documents) == 1


async def test_a_broken_run_resumes_without_duplicates(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream()
    upstream.fail_once.add("b.txt")
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)
    run = await _state(session_factory, run_id)
    assert run.state == "completed_with_errors"
    failed = (await _items(session_factory, run_id))["Akten/b.txt"]
    assert failed.state == "failed" and "Virenscan" in failed.error
    assert len(upstream.documents) == 2

    async with session_factory() as session:
        (await session.get(ImportRun, run_id)).state = "queued"
        await session.commit()
    await runs.tick(rt)

    assert (await _state(session_factory, run_id)).state == "completed"
    assert len(upstream.documents) == 3
    assert len(upstream.folders) == 3  # the target and two, not four


async def test_an_existing_subfolder_is_reused(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream()
    upstream.folders["vorher"] = {"id": "vorher", "name": "Akten", "parent": "target"}
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    assert (await _items(session_factory, run_id))["folder:Akten"].target_id == "vorher"


async def test_a_checksum_mismatch_fails_the_item(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream()
    upstream.corrupt.add("c.txt")
    rt = _runtime(session_factory, upstream, _settings(tmp_path))
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    item = (await _items(session_factory, run_id))["c.txt"]
    assert item.state == "failed" and item.error == "Prüfsumme weicht ab: Version 1"
    assert (await _state(session_factory, run_id)).state == "completed_with_errors"


async def test_maintenance_mode_puts_the_run_back_in_the_queue(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream()
    rt = _runtime(session_factory, upstream, _settings(tmp_path), maintenance=True)
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    run = await _state(session_factory, run_id)
    assert run.state == "queued" and upstream.documents == {}


async def test_a_source_outside_the_roots_fails_the_run(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    rt = _runtime(
        session_factory, FakeUpstream(), Settings(import_allowed_roots=[str(tmp_path / "x")])
    )
    run_id = await _new_run(session_factory, root)

    await runs.tick(rt)

    run = await _state(session_factory, run_id)
    assert run.state == "failed" and "außerhalb" in run.error


async def test_a_stale_running_run_is_taken_over(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    rt = _runtime(session_factory, FakeUpstream(), _settings(tmp_path))
    run_id = await _new_run(session_factory, root)
    async with session_factory() as session:
        run = await session.get(ImportRun, run_id)
        run.state = "running"
        run.heartbeat_at = runs.utcnow()
        await session.commit()
        # A fresh heartbeat: another worker is on it.
        assert await runs.claim_next(session, rt.settings) is None
        run.heartbeat_at = runs.utcnow() - timedelta(hours=1)
        await session.commit()
        assert await runs.claim_next(session, rt.settings) == run_id


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Ja", True), ("nein", False), ("1", True), ("", False)],
)
def test_boolean_attributes_are_converted(value, expected):
    converted, problems = runs.convert_attributes(BESCHEID, {"Eilig": value})
    assert converted == {"Eilig": expected} and problems == []


def test_an_unclear_boolean_is_a_problem():
    _, problems = runs.convert_attributes(BESCHEID, {"Eilig": "vielleicht"})
    assert problems == ["Attribut 'Eilig': 'vielleicht' ist kein Ja/Nein"]
