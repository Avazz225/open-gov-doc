"""Source adapters (P105-S2, ADR 0283): directory, CSV/JSON manifest, ZIP,
and the path checks around them."""

import io
import json
import os
import stat
import zipfile

import pytest
from import_service import sources
from import_service.sources import SourceError
from support import sha


def _write(root, relative, data=b"Inhalt"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_a_directory_becomes_folders_and_documents(tmp_path):
    _write(tmp_path, "Akten/2019/bescheid.txt", b"Bescheid")
    _write(tmp_path, "Akten/vermerk.txt", b"Vermerk")
    _write(tmp_path, "Akten/Thumbs.db")
    _write(tmp_path, ".versteckt/x.txt")
    os.symlink("/etc/passwd", tmp_path / "Akten" / "link.txt")

    items, unlisted = sources.scan(tmp_path, max_file_bytes=1000)

    assert [(i.kind, i.source_id) for i in items] == [
        ("folder", "folder:Akten"),
        ("folder", "folder:Akten/2019"),
        # A directory's own files first, then its subdirectories.
        ("document", "Akten/vermerk.txt"),
        ("document", "Akten/2019/bescheid.txt"),
    ]
    assert unlisted == []
    bescheid = items[3]
    assert bescheid.parent_source_id == "folder:Akten/2019"
    assert bescheid.versions[0].sha256 == sha(b"Bescheid")
    assert bescheid.modified_at and not bescheid.problems
    assert items[1].parent_source_id == "folder:Akten"


def test_a_csv_manifest_groups_versions_and_reads_german_dates(tmp_path):
    _write(tmp_path, "a/v1.txt", b"eins")
    _write(tmp_path, "a/v2.txt", b"zwei")
    _write(tmp_path, "nicht-genannt.txt")
    manifest = (
        "document;file;version;title;folder;object_type;created_at;created_by;comment;attr.Az\n"
        "B-17;a/v2.txt;2;;;;10.01.2020 12:30;m.muster;Korrektur;\n"
        "B-17;a/v1.txt;1;Bescheid Parkstraße;Bau/2019;Bescheid;04.03.2019;m.muster;;63-17\n"
    )
    (tmp_path / "manifest.csv").write_text(manifest, encoding="utf-8-sig")

    items, unlisted = sources.scan(tmp_path, max_file_bytes=1000)

    documents = [i for i in items if i.kind == "document"]
    assert len(documents) == 1
    document = documents[0]
    # The first row by version number carries the document fields.
    assert document.source_id == "B-17" and document.name == "Bescheid Parkstraße"
    assert document.folder == "Bau/2019" and document.object_type == "Bescheid"
    assert document.attributes == {"Az": "63-17"}
    assert [v.file for v in document.versions] == ["a/v1.txt", "a/v2.txt"]
    assert document.versions[0].created_at == "2019-03-04T00:00:00"
    assert document.versions[1].created_at == "2020-01-10T12:30:00"
    assert document.versions[1].comment == "Korrektur"
    # Document dates fall back to the first version's.
    assert document.created_at == "2019-03-04T00:00:00" and document.created_by == "m.muster"
    assert [i.source_id for i in items if i.kind == "folder"] == ["folder:Bau", "folder:Bau/2019"]
    assert unlisted == ["nicht-genannt.txt"]


def test_a_json_manifest_and_its_problems(tmp_path):
    _write(tmp_path, "x.pdf", b"%PDF")
    manifest = {
        "documents": [
            {
                "id": "1",
                "title": "Gut",
                "versions": [{"file": "x.pdf", "created_at": "2018-05-01"}],
            },
            {"id": "2", "file": "fehlt.pdf"},
            {"id": "3", "versions": [{"file": "../ausbruch.txt"}]},
            {"id": "1", "file": "x.pdf", "created_at": "irgendwann"},
        ]
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))

    items, _ = sources.scan(tmp_path, max_file_bytes=1000)

    by_id = {}
    for item in items:
        by_id.setdefault(item.source_id, []).append(item)
    assert by_id["1"][0].problems == []
    assert by_id["1"][0].versions[0].created_at == "2018-05-01T00:00:00"
    assert by_id["2"][0].problems == ["Datei fehlt: fehlt.pdf"]
    assert "verlässt die Quelle" in by_id["3"][0].problems[0]
    duplicate = by_id["1"][1]
    assert any("mehrfach" in p for p in duplicate.problems)
    assert any("kein Datum" in p for p in duplicate.problems)


def test_a_manifest_needs_a_file_column(tmp_path):
    (tmp_path / "manifest.csv").write_text("titel;pfad\nA;b\n")
    with pytest.raises(SourceError, match="Spalte 'file'"):
        sources.scan(tmp_path, max_file_bytes=1000)


def test_big_and_empty_files_are_problems(tmp_path):
    _write(tmp_path, "gross.bin", b"x" * 50)
    _write(tmp_path, "leer.txt", b"")
    items, _ = sources.scan(tmp_path, max_file_bytes=10)
    problems = {i.source_id: i.problems for i in items}
    assert problems["gross.bin"] == ["Datei größer als erlaubt: gross.bin"]
    assert problems["leer.txt"] == ["Leere Datei: leer.txt"]


@pytest.mark.parametrize("name", ["/etc/passwd", "../x", "a/../../x", "C:/Windows", "", "a\x00b"])
def test_unsafe_relative_paths_are_refused(name):
    with pytest.raises(SourceError):
        sources.safe_relative(name)


def test_safe_relative_normalizes():
    assert sources.safe_relative("a\\b/./c.txt") == "a/b/c.txt"


def test_mounted_paths_must_lie_below_an_allowed_root(tmp_path):
    allowed = tmp_path / "freigabe"
    (allowed / "akten").mkdir(parents=True)
    outside = tmp_path / "geheim"
    outside.mkdir()
    os.symlink(outside, allowed / "abkuerzung")

    assert sources.resolve_mounted(str(allowed / "akten"), [str(allowed)]) == allowed / "akten"
    with pytest.raises(SourceError, match="außerhalb"):
        sources.resolve_mounted(str(outside), [str(allowed)])
    # A symlink inside the root that leads out is refused too.
    with pytest.raises(SourceError, match="außerhalb"):
        sources.resolve_mounted(str(allowed / "abkuerzung"), [str(allowed)])
    with pytest.raises(SourceError, match="Keine Serverpfade"):
        sources.resolve_mounted(str(allowed), [])


def _zip(entries: dict[str, bytes], symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            bundle.writestr(info, "/etc/passwd")
    return buffer.getvalue()


def test_a_zip_is_unpacked(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip({"Akten/a.txt": b"a", "Akten/b/c.txt": b"c"}))
    target = tmp_path / "out"
    assert sources.unpack_zip(archive, target, max_unpacked=100, max_entries=10) == 2
    assert (target / "Akten/b/c.txt").read_bytes() == b"c"


@pytest.mark.parametrize(
    ("entries", "symlink", "limits", "message"),
    [
        ({"../ausbruch.txt": b"x"}, None, (100, 10), "verlässt"),
        ({"/abs.txt": b"x"}, None, (100, 10), "Absoluter Pfad"),
        ({"a.txt": b"x"}, "link", (100, 10), "Symbolische"),
        ({"a.txt": b"x" * 200}, None, (100, 10), "größer als erlaubt"),
        ({"a.txt": b"x", "b.txt": b"y"}, None, (100, 1), "mehr als 1"),
    ],
)
def test_unsafe_zips_are_refused(tmp_path, entries, symlink, limits, message):
    archive = tmp_path / "a.zip"
    archive.write_bytes(_zip(entries, symlink))
    with pytest.raises(SourceError, match=message):
        sources.unpack_zip(archive, tmp_path / "out", max_unpacked=limits[0], max_entries=limits[1])


def test_not_a_zip(tmp_path):
    archive = tmp_path / "a.zip"
    archive.write_bytes(b"kein zip")
    with pytest.raises(SourceError, match="Keine gültige ZIP"):
        sources.unpack_zip(archive, tmp_path / "out", max_unpacked=100, max_entries=10)
