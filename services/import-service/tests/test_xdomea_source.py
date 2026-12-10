"""xdomea packages as a source (P105-S4, ADR 0283): ZIP and unpacked
packages of 3.0.0, 3.1.0 and 4.0.0, Akte/Vorgang as folders, the whole
version history, mapping of xdomea fields and types, invalid packages."""

import io
import uuid
import zipfile

from dms_xdomea.testing import PREFIX, abgabe, package_zip, sample, uid
from import_service import report, runs, sources
from import_service.models import ImportItem, ImportRun
from import_service.settings import Settings
from sqlalchemy import select
from support import FakeUpstream, sha

BESCHEID = {
    "id": 5,
    "name": "Bescheid",
    "applies_to": "document",
    "attributes": [{"name": "Aktenzeichen", "type": "string"}],
}


def _share(root):
    """Two ZIP packages (3.1.0, 4.0.0), an unpacked 3.0.0 package, a stray file."""
    root.mkdir(parents=True)
    (root / "abgabe-2019.zip").write_bytes(package_zip("3.1.0"))
    (root / "abgabe-2024.zip").write_bytes(_package("4.0.0", "Lindenweg 4", "63-4/2024"))
    unpacked = root / "alt"
    unpacked.mkdir()
    xml, files = _records("3.0.0", "Ringstraße 1", "63-1/2001")
    (unpacked / f"{PREFIX}Abgabe.Abgabe.0401.xml").write_bytes(xml)
    for name, data in files.items():
        (unpacked / name).write_bytes(data)
    (root / "liesmich.txt").write_text("kein Paket")
    return root


def _records(version, betreff, kennzeichen, *, typ="Bescheid", missing=False):
    doc_id = f"{uid()}"
    files = {PREFIX + f"{kennzeichen.replace('/', '-')}.txt": f"Bescheid {betreff}".encode()}
    name = next(iter(files))
    xml = abgabe(
        version,
        [
            {
                "kind": "Akte",
                "id": uid(),
                "betreff": betreff,
                "kennzeichen": kennzeichen,
                "children": [
                    {
                        "kind": "Vorgang",
                        "id": uid(),
                        "betreff": "Genehmigung",
                        "children": [
                            {
                                "kind": "Dokument",
                                "id": doc_id,
                                "betreff": "Baugenehmigung",
                                "kennzeichen": f"{kennzeichen}-B",
                                "typ": typ,
                                "versions": [
                                    {
                                        "nummer": "1",
                                        "file": name,
                                        "by": "a.alt",
                                        "at": "2001-02-03T10:00:00",
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
    )
    if missing:
        files = {}
    return xml, files


def _package(version, betreff, kennzeichen, **kwargs) -> bytes:
    xml, files = _records(version, betreff, kennzeichen, **kwargs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("nachricht.xml", xml)
        for name, data in files.items():
            bundle.writestr(name, data)
    return buffer.getvalue()


def test_a_share_of_packages_becomes_folders_and_documents(tmp_path):
    root = _share(tmp_path / "share")
    notes: dict = {}
    items, unlisted = sources.scan(
        root, max_file_bytes=10_000, xdomea_root=tmp_path / "x", notes=notes
    )
    assert unlisted == ["liesmich.txt"]
    assert sorted((p["package"], p["version"], p["valid"]) for p in notes["xdomea"]) == [
        ("abgabe-2019", "3.1.0", True),
        ("abgabe-2024", "4.0.0", True),
        ("alt", "3.0.0", True),
    ]
    folders = {i.folder for i in items if i.kind == "folder"}
    assert "63-12-2019 Bauvorhaben Parkstraße 12" in folders
    assert "63-12-2019 Bauvorhaben Parkstraße 12/63-12-2019-1 Bauantrag/Nachforderung" in folders
    documents = {i.name: i for i in items if i.kind == "document"}
    antrag = documents["Antrag"]
    assert antrag.folder == "63-12-2019 Bauvorhaben Parkstraße 12/63-12-2019-1 Bauantrag"
    assert [v.created_by for v in antrag.versions] == ["m.muster", "k.koch"]
    assert [v.comment for v in antrag.versions] == ["xdomea-Version 1", "xdomea-Version 2"]
    assert antrag.versions[0].file.startswith("@xdomea/")
    assert antrag.versions[1].sha256 == sha(b"%PDF-1.4 Antrag Fassung 2")
    assert antrag.created_at == "2019-03-04T09:15:00"
    assert antrag.fields["Akte.Kennzeichen"] == "63-12/2019"
    assert antrag.extra["xdomea"]["version"] == "3.1.0" and antrag.extra["xdomea"]["uuid"]
    # The unpacked package's files stay in the share; the xdomea Typ is kept
    # as the legacy type.
    ring = next(i for i in items if i.kind == "document" and i.folder.startswith("63-1-2001"))
    assert ring.versions[0].file.startswith("alt/")
    assert ring.source_type == "Bescheid" and ring.fields["Kennzeichen"] == "63-1/2001-B"
    assert documents["Einzelstück"].folder == ""
    assert not [i for i in items if i.problems]


def test_a_package_that_is_not_valid_makes_its_items_invalid(tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    xml, files = sample("4.0.0")
    broken = xml.replace(b"<xdomea:Betreff>Bauantrag</xdomea:Betreff>", b"<xdomea:Erfunden/>")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("kaputt.xml", broken)
        for name, data in files.items():
            bundle.writestr(name, data)
    (root / "kaputt.zip").write_bytes(buffer.getvalue())
    (root / "fehlt.zip").write_bytes(_package("3.1.0", "Ohne Datei", "1/1", missing=True))
    notes: dict = {}
    items, _ = sources.scan(root, max_file_bytes=10_000, xdomea_root=tmp_path / "x", notes=notes)
    by_package = {p["package"]: p for p in notes["xdomea"]}
    assert by_package["kaputt"]["valid"] is False
    documents = [i for i in items if i.kind == "document"]
    broken_docs = [d for d in documents if d.extra["xdomea"]["package"] == "kaputt"]
    assert broken_docs and all("Nicht schemagültig" in d.problems[0] for d in broken_docs)
    missing = [d for d in documents if d.extra["xdomea"]["package"] == "fehlt"]
    assert "Datei fehlt im Paket fehlt" in missing[0].problems[0]


def test_an_ordinary_zip_in_a_share_stays_a_file(tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("a.txt", "A")
    (root / "fotos.zip").write_bytes(buffer.getvalue())
    items, _ = sources.scan(root, max_file_bytes=10_000, xdomea_root=tmp_path / "x")
    assert [i.source_id for i in items] == ["fotos.zip"]


async def test_a_run_loads_packages_with_history_and_mapping(session_factory, tmp_path):
    root = _share(tmp_path / "share")
    upstream = FakeUpstream(types=[BESCHEID])
    settings = Settings(import_allowed_roots=[str(root)], workspace_dir=str(tmp_path / "work"))

    async def publish(*args):
        pass

    async def maintenance():
        return False

    rt = runs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=settings,
        publish=publish,
        maintenance_active=maintenance,
    )
    run_id = str(uuid.uuid4())
    async with session_factory() as session:
        session.add(
            ImportRun(
                id=run_id,
                name="Abgaben",
                source_kind="path",
                source_path=str(root),
                source_system="Altes DMS",
                target_folder_id="target",
                mode="production",
                state="queued",
                counts={},
                unlisted_files=[],
                created_by="alice",
                created_at=runs.utcnow(),
                notes={},
                mapping={
                    "types": [{"source": "Bescheid", "object_type": "Bescheid"}],
                    "attributes": {"Kennzeichen": {"attribute": "Aktenzeichen"}},
                },
            )
        )
        await session.commit()

    await runs.tick(rt)

    async with session_factory() as session:
        run = await session.get(ImportRun, run_id)
        listed = list(
            (await session.execute(select(ImportItem).where(ImportItem.run_id == run_id))).scalars()
        )
        rows = {r.name: r for r in listed}
        built = await report.build(session, run)
    assert run.state == "completed", (run.error, [r.error for r in listed if r.error])
    antrag = upstream.documents[rows["Antrag"].target_id]
    assert len(antrag["versions"]) == 2
    assert antrag["versions"][1]["provenance"]["created_by"] == "k.koch"
    assert antrag["provenance"]["extra"]["xdomea"]["version"] == "3.1.0"
    # Untyped: the mapped xdomea field didn't become an attribute, and the
    # document stays valid.
    assert antrag["object_type_id"] is None and antrag["attributes"] == {}
    assert run.counts["documents"] == {"loaded": 5}
    bescheide = [upstream.documents[r.target_id] for r in listed if r.name == "Baugenehmigung"]
    assert len(bescheide) == 2
    assert all(b["object_type_id"] == 5 for b in bescheide)
    assert {b["attributes"]["Aktenzeichen"] for b in bescheide} == {"63-4/2024-B", "63-1/2001-B"}
    assert len(built["packages"]) == 3
    assert built["summary"]["checksum_mismatches"] == 0
    # Deleting the run's workspace takes the unpacked packages too.
    assert runs.xdomea_root_of(settings, run_id).exists()
    runs.remove_workspace(settings, run_id)
    assert not runs.xdomea_root_of(settings, run_id).exists()


def _versions_package(version, doc_id, count) -> bytes:
    files = {PREFIX + f"v{n}.txt": f"Fassung {n}".encode() for n in range(1, count + 1)}
    xml = abgabe(
        version,
        [
            {
                "kind": "Vorgang",
                "id": "11111111-2222-4333-8444-555555555555",
                "betreff": "Laufende Sache",
                "children": [
                    {
                        "kind": "Dokument",
                        "id": doc_id,
                        "betreff": "Vermerk",
                        "versions": [
                            {"nummer": str(n), "file": PREFIX + f"v{n}.txt"}
                            for n in range(1, count + 1)
                        ],
                    }
                ],
            }
        ],
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("nachricht.xml", xml)
        for name, data in files.items():
            bundle.writestr(name, data)
    return buffer.getvalue()


async def test_a_later_abgabe_adds_the_new_version_as_a_delta(session_factory, tmp_path):
    root = tmp_path / "share"
    root.mkdir()
    doc_id = uid()
    (root / "abgabe.zip").write_bytes(_versions_package("3.1.0", doc_id, 1))
    upstream = FakeUpstream()
    settings = Settings(import_allowed_roots=[str(root)], workspace_dir=str(tmp_path / "work"))

    async def publish(*args):
        pass

    async def maintenance():
        return False

    rt = runs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=settings,
        publish=publish,
        maintenance_active=maintenance,
    )

    async def run(**extra):
        run_id = str(uuid.uuid4())
        async with session_factory() as session:
            session.add(
                ImportRun(
                    id=run_id,
                    name="Abgabe",
                    source_kind="path",
                    source_path=str(root),
                    source_system="Altes DMS",
                    target_folder_id="target",
                    mode="production",
                    state="queued",
                    counts={},
                    unlisted_files=[],
                    created_by="alice",
                    created_at=runs.utcnow(),
                    notes={},
                    **extra,
                )
            )
            await session.commit()
        await runs.tick(rt)
        async with session_factory() as session:
            return await session.get(ImportRun, run_id)

    first = await run()
    assert first.state == "completed"
    # The next Abgabe of the same Vorgang carries a second version.
    (root / "abgabe.zip").write_bytes(_versions_package("4.0.0", doc_id, 2))
    delta = await run(delta_of=first.id)
    assert delta.state == "completed"
    async with session_factory() as session:
        item = (
            await session.execute(
                select(ImportItem).where(
                    ImportItem.run_id == delta.id, ImportItem.source_id == doc_id
                )
            )
        ).scalar_one()
    assert item.details["delta"] == "updated"
    assert len(upstream.documents) == 1
    assert len(upstream.documents[item.target_id]["versions"]) == 2


async def test_contacts_of_akte_and_dokument_are_matched_and_linked(session_factory, tmp_path):
    """P108-S5b (ADR 0292): an Abgabe written by OG Doc itself (a round trip):
    the Akte's `Kontakt` goes to the folder, the document's
    `WeitererKontakt` to the document - not in a test run."""
    from dms_xdomea import messages as xm

    doc_id = uid()
    name = xm.package_filename(doc_id, 1, "text/plain")
    record = xm.Sgo(
        kind="Akte",
        uuid=uid(),
        betreff="Kontaktakte",
        kontakte=[xm.Kontakt(rolle="Beteiligter: Antragsteller", institution="Bauherr GmbH")],
        children=[
            xm.Sgo(
                kind="Dokument",
                uuid=doc_id,
                betreff="Brief",
                versions=[xm.FileVersion("1", name, content_type="text/plain")],
                kontakte=[
                    xm.Kontakt(
                        rolle="Absender",
                        vorname="Erika",
                        familienname="Mustermann",
                        erreichbarkeiten=[("01", "erika@example.org")],
                    )
                ],
            )
        ],
    )
    envelope = xm.Envelope(
        version="4.0.0",
        process_id=uid(),
        sender=xm.Party("Amt"),
        recipient=xm.Party("OG Doc"),
    )
    root = tmp_path / "share"
    root.mkdir()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("nachricht.xml", xm.abgabe(envelope, [record]))
        bundle.writestr(name, b"Brief")
    (root / "kontakte.zip").write_bytes(buffer.getvalue())
    upstream = FakeUpstream()
    settings = Settings(import_allowed_roots=[str(root)], workspace_dir=str(tmp_path / "work"))

    async def publish(*args):
        pass

    async def maintenance():
        return False

    rt = runs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=settings,
        publish=publish,
        maintenance_active=maintenance,
    )

    async def run(mode):
        run_id = str(uuid.uuid4())
        async with session_factory() as session:
            session.add(
                ImportRun(
                    id=run_id, name=f"Kontakte {mode}", source_kind="path",
                    source_path=str(root), source_system="Amt", target_folder_id="target",
                    mode=mode, state="queued", counts={}, unlisted_files=[], created_by="alice",
                    created_at=runs.utcnow(), notes={}, mapping={},
                )
            )  # fmt: skip
            await session.commit()
        await runs.tick(rt)
        async with session_factory() as session:
            assert (await session.get(ImportRun, run_id)).state == "completed"

    await run("test")
    assert upstream.contact_imports == []  # a test run leaves the address book alone
    await run("production")
    by_kind = {kind: entries for kind, _, entries, _ in upstream.contact_imports}
    assert by_kind["folder"] == [
        {"role": "participant", "role_label": "Antragsteller",
         "contact": by_kind["folder"][0]["contact"]}
    ]  # fmt: skip
    assert by_kind["folder"][0]["contact"]["organisation_name"] == "Bauherr GmbH"
    [sender] = by_kind["document"]
    assert (sender["role"], sender["contact"]["family_name"]) == ("sender", "Mustermann")
    assert sender["contact"]["channels"] == [{"kind": "email", "value": "erika@example.org"}]
    assert {actor for *_, actor in upstream.contact_imports} == {"alice"}


async def test_paper_items_come_in_as_paper_with_their_location(session_factory, tmp_path):
    """P108-S6b (ADR 0292): a Dokument with `Medium` Papier and no file becomes
    a paper item; a hybrid one becomes a paper item with its versions; the
    Akte's single `Standort` is matched against the location list by label."""
    from dms_xdomea import messages as xm

    scan_id = uid()
    name = xm.package_filename(scan_id, 1, "text/plain")
    record = xm.Sgo(
        kind="Akte",
        uuid=uid(),
        betreff="Papierakte",
        standort="Raum 1, Schrank 3",
        children=[
            xm.Sgo(kind="Dokument", uuid=uid(), betreff="Bauantrag", medium="paper"),
            xm.Sgo(
                kind="Dokument",
                uuid=scan_id,
                betreff="Plan",
                medium="hybrid",
                versions=[xm.FileVersion("1", name, content_type="text/plain")],
            ),
            xm.Sgo(kind="Dokument", uuid=uid(), betreff="Leer", medium="electronic"),
        ],
    )
    envelope = xm.Envelope(
        version="4.0.0", process_id=uid(), sender=xm.Party("Amt"), recipient=xm.Party("OG Doc")
    )
    root = tmp_path / "share"
    root.mkdir()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("nachricht.xml", xm.abgabe(envelope, [record]))
        bundle.writestr(name, b"Plan")
    (root / "papier.zip").write_bytes(buffer.getvalue())
    upstream = FakeUpstream()
    upstream.value_lists["Standorte"] = {"name": "Standorte", "entries": [
        {"key": "R1-S3", "label": "Raum 1, Schrank 3", "active": True}]}  # fmt: skip
    settings = Settings(import_allowed_roots=[str(root)], workspace_dir=str(tmp_path / "work"))

    async def publish(*args):
        pass

    async def maintenance():
        return False

    rt = runs.Runtime(
        session_factory=session_factory,
        upstream=upstream,
        settings=settings,
        publish=publish,
        maintenance_active=maintenance,
    )
    run_id = str(uuid.uuid4())
    async with session_factory() as session:
        session.add(
            ImportRun(
                id=run_id, name="Papier", source_kind="path", source_path=str(root),
                source_system="Amt", target_folder_id="target", mode="production",
                state="queued", counts={}, unlisted_files=[], created_by="alice",
                created_at=runs.utcnow(), notes={}, mapping={},
            )
        )  # fmt: skip
        await session.commit()
    await runs.tick(rt)
    by_title = {d["title"]: d for d in upstream.documents.values()}
    assert by_title["Bauantrag"]["medium"] == "paper"
    assert by_title["Bauantrag"]["location_key"] == "R1-S3"
    assert by_title["Bauantrag"]["versions"] == []
    # Hybrid: created as paper, then its version (OG Doc makes it hybrid).
    assert by_title["Plan"]["medium"] == "paper" and len(by_title["Plan"]["versions"]) == 1
    assert by_title["Plan"]["location_key"] == "R1-S3"
    # An electronic Dokument without a file is still invalid.
    assert "Leer" not in by_title
    async with session_factory() as session:
        # "Leer" (electronic, no file) is the one invalid row.
        assert (await session.get(ImportRun, run_id)).state == "completed_with_errors"
