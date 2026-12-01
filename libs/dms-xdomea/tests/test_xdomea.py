"""dms-xdomea (P105-S4): the three schema versions, the reader's tree, the
package helpers and the XXE guard."""

import pytest
from dms_xdomea import (
    UnsupportedMessageError,
    ValidationError,
    find_message,
    is_message,
    read_message,
    resolve_file,
    validate,
)
from dms_xdomea.testing import PREFIX, abgabe, sample, uid


@pytest.mark.parametrize("version", ["3.0.0", "3.1.0", "4.0.0"])
def test_every_version_validates_and_reads_alike(version):
    xml, files = sample(version)
    assert validate(xml) == version
    message = read_message(xml)
    assert (message.version, message.message_type, message.family) == (
        version,
        "Abgabe.Abgabe.0401",
        "abgabe",
    )
    kinds = [(r.kind, r.title) for r in message.walk()]
    assert kinds == [
        ("akte", "Bauvorhaben Parkstraße 12"),
        ("vorgang", "Bauantrag"),
        ("dokument", "Antrag"),
        ("teilvorgang", "Nachforderung"),
        ("dokument", "Schreiben"),
        ("dokument", "Einzelstück"),
    ]
    akte = message.records[0]
    assert akte.kennzeichen == "63-12/2019" and akte.uuid
    antrag = akte.children[0].children[0]
    history = antrag.history()
    assert [v.nummer for v in history] == ["1", "2"]
    first = history[0].primary
    assert first.dateiname == PREFIX + "antrag_v1.pdf"
    assert first.original_name == "Antrag.pdf"
    assert first.content_type == "application/pdf"
    assert (first.created_by, first.created_at) == ("m.muster", "2019-03-04T09:15:00")
    assert {f.dateiname for r in message.walk() for v in r.versions for f in v.files} == set(files)


def test_versions_are_ordered_by_their_number():
    xml = abgabe(
        "3.1.0",
        [
            {
                "kind": "Dokument",
                "id": uid(),
                "versions": [
                    {"nummer": "10", "file": PREFIX + "c"},
                    {"nummer": "2", "file": PREFIX + "b"},
                    {"nummer": "1", "file": PREFIX + "a"},
                ],
            }
        ],
    )
    document = read_message(xml).records[0]
    assert [v.nummer for v in document.history()] == ["1", "2", "10"]
    # The type follows from the file name when the format names none.
    assert document.history()[0].primary.content_type is None


def test_pages_of_a_document_with_schriftstuecke():
    xml = abgabe(
        "4.0.0",
        [
            {
                "kind": "Vorgang",
                "id": uid(),
                "betreff": "Akte in Papier",
                "children": [
                    {
                        "kind": "Dokument",
                        "id": uid(),
                        "betreff": "Gescannte Akte",
                        "pages": [
                            {
                                "kind": "Dokument",
                                "id": uid(),
                                "betreff": "Seite 1",
                                "versions": [{"nummer": "1", "file": PREFIX + "s1.tif"}],
                            },
                            {"kind": "Dokument", "id": uid(), "betreff": "Seite 2"},
                        ],
                    }
                ],
            }
        ],
    )
    validate(xml)
    document = read_message(xml).records[0].children[0]
    assert document.with_pages and document.versions == []
    assert [(p.kind, p.title, len(p.history())) for p in document.children] == [
        ("schriftstueck", "Seite 1", 1),
        ("schriftstueck", "Seite 2", 0),
    ]


def test_invalid_and_foreign_messages():
    xml, _ = sample("3.1.0")
    broken = xml.replace(b"<xdomea:Betreff>Bauantrag</xdomea:Betreff>", b"<xdomea:Erfunden/>")
    with pytest.raises(ValidationError):
        validate(broken)
    with pytest.raises(ValidationError, match="Erwartet xdomea 4.0.0"):
        validate(xml, version="4.0.0")
    other = b'<?xml version="1.0"?><a xmlns="urn:xoev-de:xdomea:schema:2.4.0"/>'
    with pytest.raises(UnsupportedMessageError, match="2.4.0"):
        read_message(other)
    assert not is_message(b"<nachricht/>")
    assert not is_message(b"kein xml")
    assert is_message(xml)


def test_entities_are_not_resolved(tmp_path):
    secret = tmp_path / "geheim.txt"
    secret.write_text("GEHEIM")
    xml, _ = sample("3.1.0")
    text = xml.decode()
    evil = text.replace(
        "<?xml version='1.0' encoding='UTF-8'?>",
        f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY s SYSTEM "file://{secret}">]>',
    ).replace("Bauantrag</", "&s;</")
    message = read_message(evil.encode())
    assert all("GEHEIM" not in (r.betreff or "") for r in message.walk())


def test_package_helpers():
    xml, files = sample("4.0.0")
    entries = {
        "Abgabe/readme.xml": b"<readme/>",
        "Abgabe/abc_Abgabe.Abgabe.0401.xml": xml,
        **{f"Abgabe/{name}": data for name, data in files.items()},
        "anderes/" + PREFIX + "einzel.txt": b"doppelt",
    }
    found = find_message(entries, entries.__getitem__)
    assert found == "Abgabe/abc_Abgabe.Abgabe.0401.xml"
    names = set(entries)
    assert (
        resolve_file(names, found, PREFIX + "antrag_v1.pdf") == "Abgabe/" + PREFIX + "antrag_v1.pdf"
    )
    # OG Doc's own export puts the files into dokumente/.
    own = {"abgabe.xml", "dokumente/" + PREFIX + "x.pdf"}
    assert resolve_file(own, "abgabe.xml", PREFIX + "x.pdf") == "dokumente/" + PREFIX + "x.pdf"
    assert resolve_file(names, found, "fehlt.pdf") is None
    assert find_message({"a.txt": b""}, lambda n: b"") is None
