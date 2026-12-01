"""A CMIS repository as a source (P105-S5, ADR 0283): the walk with versions,
ACLs and properties, content staged with checksums, runs that load from the
stage, and delta runs by change log (or by checksum without one)."""

import uuid
from datetime import UTC, datetime

from import_service import cmis_source, report, runs
from import_service.models import ImportConnection, ImportItem, ImportRun
from import_service.settings import Settings
from sqlalchemy import select
from support import FakeCmis, FakeUpstream, sha


def _repository() -> FakeCmis:
    cmis = FakeCmis()
    antrag = cmis.document(
        "/Bauamt/2019",
        "Antrag.pdf",
        [b"Antrag 1", b"Antrag 2", b"Antrag 3"],
        type_id="ba:bauantrag",
        **{"ba:aktenzeichen": "63-12/2019", "ba:schlagworte": ["Bau", "Lärm"]},
    )
    cmis.document("/Bauamt", "Vermerk.txt", [b"Vermerk"])
    cmis.document("/Andere", "Fremd.txt", [b"anderswo"])
    folder = cmis.folder("/Bauamt/2019")
    cmis.acls[folder] = [
        {"principal": "bauamt", "permissions": ["cmis:write"], "direct": True},
        {"principal": "everyone", "permissions": ["cmis:read"], "direct": False},
    ]
    cmis.acls[f"{antrag}v3"] = [
        {"principal": "mueller", "permissions": ["cmis:read"], "direct": True}
    ]
    return cmis


async def _noop():
    pass


async def test_the_walk_takes_versions_rights_and_properties(tmp_path):
    cmis = _repository()
    notes: dict = {}
    items = await cmis_source.scan(
        cmis,
        tmp_path / "stage",
        root_path="/Bauamt",
        max_file_bytes=10_000,
        heartbeat=_noop,
        base_notes=None,
        notes=notes,
    )
    by_id = {i.source_id: i for i in items}
    # Only below /Bauamt; the run's root is the target.
    assert set(by_id) == {"folder:2019", "s0", "s1"}
    folder = by_id["folder:2019"]
    assert folder.rights == [{"principal": "bauamt", "right": "cmis:write"}]
    antrag = by_id["s0"]
    assert antrag.folder == "2019" and antrag.name == "Antrag.pdf"
    assert [v.comment for v in antrag.versions] == ["Fassung 1", "Fassung 2", "Fassung 3"]
    assert [v.created_by for v in antrag.versions] == ["autor1", "autor2", "autor3"]
    assert antrag.versions[2].sha256 == sha(b"Antrag 3")
    assert antrag.versions[0].filename == "Antrag.pdf"
    staged = tmp_path / "stage" / antrag.versions[0].file[len(cmis_source.PREFIX) :]
    assert staged.read_bytes() == b"Antrag 1"
    assert antrag.created_at.startswith("2019-02-12")
    assert antrag.source_type == "ba:bauantrag"
    assert antrag.fields == {"ba:aktenzeichen": "63-12/2019", "ba:schlagworte": "Bau; Lärm"}
    assert antrag.rights == [{"principal": "mueller", "right": "cmis:read"}]
    assert antrag.extra["cmis"]["object_ids"] == ["s0v1", "s0v2", "s0v3"]
    assert by_id["s1"].folder == "" and by_id["s1"].source_type is None
    assert notes["cmis"]["mode"] == "full" and notes["cmis"]["change_log_token"]


def _settings(tmp_path) -> Settings:
    return Settings(workspace_dir=str(tmp_path / "work"))


def _runtime(session_factory, upstream, cmis, settings):
    async def publish(*args):
        pass

    async def maintenance():
        return False

    return runs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=settings,
        publish=publish,
        maintenance_active=maintenance,
        cmis_factory=lambda connection: cmis,
    )


async def _connection(session_factory) -> str:
    connection_id = str(uuid.uuid4())
    now = datetime.now(UTC)
    async with session_factory() as session:
        session.add(
            ImportConnection(
                id=connection_id,
                name=f"Altes DMS {connection_id[:6]}",
                url="http://cmis.example/browser",
                binding="browser",
                created_by="alice",
                created_at=now,
                updated_by="alice",
                updated_at=now,
            )
        )
        await session.commit()
    return connection_id


async def _run(session_factory, rt, connection_id, **extra) -> ImportRun:
    run_id = str(uuid.uuid4())
    async with session_factory() as session:
        session.add(
            ImportRun(
                id=run_id,
                name="CMIS",
                source_kind="cmis",
                source_path="/Bauamt",
                source_system="Altes DMS",
                target_folder_id="target",
                mode="production",
                state="queued",
                counts={},
                unlisted_files=[],
                created_by="alice",
                created_at=runs.utcnow(),
                connection_id=connection_id,
                mapping={"principals": {"mueller": {"type": "user", "id": "bob"}}},
                **{"notes": {}, **extra},
            )
        )
        await session.commit()
    await runs.tick(rt)
    async with session_factory() as session:
        return await session.get(ImportRun, run_id)


async def _items(session_factory, run_id) -> dict[str, ImportItem]:
    async with session_factory() as session:
        rows = await session.execute(select(ImportItem).where(ImportItem.run_id == run_id))
        return {r.source_id: r for r in rows.scalars()}


async def test_a_run_loads_from_the_stage_with_history_and_rights(session_factory, tmp_path):
    cmis = _repository()
    upstream = FakeUpstream()
    settings = _settings(tmp_path)
    rt = _runtime(session_factory, upstream, cmis, settings)
    connection_id = await _connection(session_factory)

    run = await _run(session_factory, rt, connection_id)

    errors = [r.error for r in (await _items(session_factory, run.id)).values() if r.error]
    assert run.state == "completed", (run.error, errors)
    assert cmis.closed == 1
    items = await _items(session_factory, run.id)
    antrag = upstream.documents[items["s0"].target_id]
    assert [v["provenance"]["created_by"] for v in antrag["versions"]] == [
        "autor1",
        "autor2",
        "autor3",
    ]
    assert antrag["filename"] == "Antrag.pdf"
    assert antrag["provenance"]["extra"]["cmis"]["series_id"] == "s0"
    assert items["s0"].details["checksums_match"] is True
    # cmis:read for mueller → bob reads; the folder's group is unmapped.
    assert [a["principal_id"] for a in upstream.granted] == ["bob"]
    assert run.notes["cmis"]["mode"] == "full"
    async with session_factory() as session:
        built = await report.build(session, await session.get(ImportRun, run.id))
    assert built["summary"]["checksum_mismatches"] == 0
    # The content stays in the run's stage until the run goes.
    assert runs.cmis_root_of(settings, run.id).exists()
    runs.remove_workspace(settings, run.id)
    assert not runs.cmis_root_of(settings, run.id).exists()


async def test_a_delta_reads_only_the_change_log(session_factory, tmp_path):
    cmis = _repository()
    upstream = FakeUpstream()
    rt = _runtime(session_factory, upstream, cmis, _settings(tmp_path))
    connection_id = await _connection(session_factory)
    first = await _run(session_factory, rt, connection_id)
    assert first.state == "completed"
    loaded = await _items(session_factory, first.id)

    # Since: a new version of the Vermerk, a new document, the Antrag deleted,
    # and a change outside the root.
    cmis.add_version("s1", cmis.folder("/Bauamt"), "Vermerk.txt", b"Vermerk, ergaenzt")
    cmis.document("/Bauamt/2020", "Neu.txt", [b"neu"])
    cmis.document("/Andere", "Auch fremd.txt", [b"x"])
    cmis.delete_series("s0")
    delta = await _run(session_factory, rt, connection_id, delta_of=first.id)

    assert delta.state == "completed", delta.error
    assert delta.notes["cmis"]["mode"] == "changes"
    items = await _items(session_factory, delta.id)
    # Only what changed was read (the folder of the new document included).
    assert set(items) == {"folder:2020", "s1", "s3"}
    vermerk = items["s1"]
    assert vermerk.details["delta"] == "updated"
    assert vermerk.target_id == loaded["s1"].target_id
    assert len(upstream.documents[vermerk.target_id]["versions"]) == 2
    assert items["s3"].details["delta"] == "new"
    assert delta.notes["removed_in_source"] == ["s0"]


async def test_without_a_change_log_the_delta_walks_and_compares(session_factory, tmp_path):
    cmis = _repository()
    cmis.capability_changes = "none"
    upstream = FakeUpstream()
    rt = _runtime(session_factory, upstream, cmis, _settings(tmp_path))
    connection_id = await _connection(session_factory)
    first = await _run(session_factory, rt, connection_id)
    cmis.add_version("s1", cmis.folder("/Bauamt"), "Vermerk.txt", b"Vermerk, ergaenzt")

    delta = await _run(session_factory, rt, connection_id, delta_of=first.id)

    assert delta.notes["cmis"]["mode"] == "full"
    items = await _items(session_factory, delta.id)
    assert items["s0"].state == "unchanged"
    assert items["s1"].details["delta"] == "updated"


async def test_a_missing_connection_fails_the_run(session_factory, tmp_path):
    rt = _runtime(session_factory, FakeUpstream(), _repository(), _settings(tmp_path))
    run = await _run(session_factory, rt, "weg")
    assert run.state == "failed" and "Verbindung" in run.error


async def test_a_delta_can_compare_instead_of_trusting_the_log(session_factory, tmp_path):
    """A repository whose change log doesn't record what happened (Apache
    Chemistry's InMemory server keeps a fixed sample log) would make a
    change-log delta miss changes: `cmis_delta: compare` walks the tree."""
    cmis = _repository()
    upstream = FakeUpstream()
    rt = _runtime(session_factory, upstream, cmis, _settings(tmp_path))
    connection_id = await _connection(session_factory)
    first = await _run(session_factory, rt, connection_id)
    cmis.add_version("s1", cmis.folder("/Bauamt"), "Vermerk.txt", b"Vermerk, ergaenzt")
    cmis.log.clear()  # a log that saw nothing

    trusting = await _run(session_factory, rt, connection_id, delta_of=first.id)
    assert trusting.notes["cmis"]["mode"] == "changes"
    assert await _items(session_factory, trusting.id) == {}

    comparing = await _run(
        session_factory, rt, connection_id, delta_of=first.id, notes={"cmis_delta": "compare"}
    )
    assert comparing.notes["cmis"]["mode"] == "full"
    assert (await _items(session_factory, comparing.id))["s1"].details["delta"] == "updated"
