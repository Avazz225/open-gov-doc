"""vCard reading and writing (P108-S4, ADR 0292)."""

from types import SimpleNamespace

import pytest
from contact_service import vcard

CARDS = (
    "BEGIN:VCARD\r\nVERSION:3.0\r\n"
    "N:Mustermann;Erika;;Dr.;\r\nFN:Dr. Erika Mustermann\r\n"
    "ORG:Stadt Musterstadt;Bauamt\r\nTITLE:Sachgebietsleitung\r\n"
    "EMAIL;TYPE=INTERNET,WORK:erika.mustermann@musterstadt.example\r\n"
    "TEL;TYPE=WORK;TYPE=VOICE:+49 30 1234\r\nTEL;TYPE=CELL:+49 170 5555\r\n"
    "ADR;TYPE=WORK:;Zimmer 3\\, Haus B;Rathausplatz 1;Musterstadt;;12345;Deutschland\r\n"
    "NOTE:Erste Zeile\\nzweite Zeile mit sehr langem Text, der über die Zeilenlänge hinaus \r\n"
    " weiterläuft\r\nUID:urn:uuid:4711\r\nEND:VCARD\r\n"
    "BEGIN:VCARD\nVERSION:4.0\nKIND:org\nFN:Landesamt für Bau\nORG:Landesamt für Bau\n"
    "EMAIL:poststelle@lab.example\nEND:VCARD\n"
    "BEGIN:VCARD\nVERSION:4.0\nNOTE:ohne Namen\nEND:VCARD\n"
)


def test_reads_persons_organisations_and_broken_cards():
    person, organisation, broken = vcard.parse(CARDS, max_cards=10)
    values = person.values
    assert values["kind"] == "person"
    assert (values["given_name"], values["family_name"], values["title"]) == (
        "Erika",
        "Mustermann",
        "Dr.",
    )
    assert (values["organisation_name"], values["department"]) == ("Stadt Musterstadt", "Bauamt")
    assert values["function"] == "Sachgebietsleitung"
    assert {
        "kind": "email",
        "value": "erika.mustermann@musterstadt.example",
        "label": "work",
    } in values["channels"]
    assert {"kind": "mobile", "value": "+49 170 5555", "label": ""} in values["channels"]
    [address] = values["addresses"]
    assert (address["street"], address["postal_code"], address["addition"]) == (
        "Rathausplatz 1",
        "12345",
        "Zimmer 3, Haus B",
    )
    assert (
        values["note"].startswith("Erste Zeile\nzweite Zeile") and "weiterläuft" in values["note"]
    )
    assert values["external_id"] == "urn:uuid:4711"
    assert organisation.values["kind"] == "organisation"
    assert organisation.values["organisation_name"] == "Landesamt für Bau"
    assert broken.error and "ohne Namen" in broken.error
    with pytest.raises(vcard.VCardError, match="Keine vCard"):
        vcard.parse("hallo", max_cards=10)
    with pytest.raises(vcard.VCardError, match="Mehr als 1"):
        vcard.parse(CARDS, max_cards=1)


def test_writes_vcard_4_and_reads_it_back():
    contact = SimpleNamespace(
        id="c-1", kind="person", display_name="Dr. Erika Mustermann", family_name="Mustermann",
        given_name="Erika", title="Dr.", organisation_name="Stadt; Musterstadt",
        department="Bauamt",
        function="Leitung", note="Zeile 1\nZeile 2, mit Komma " + "ä" * 60,
        channels=[{"kind": "email", "value": "e@x.example", "label": "work"},
                  {"kind": "mobile", "value": "+49 170 1", "label": ""}],
        addresses=[{"kind": "work", "street": "Rathausplatz", "house_number": "1",
                    "postal_code": "12345", "city": "Musterstadt", "country": "Deutschland"}],
    )  # fmt: skip
    text = vcard.render(contact)
    assert text.startswith("BEGIN:VCARD\r\nVERSION:4.0\r\nUID:urn:uuid:c-1\r\n")
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    [again] = vcard.parse(text, max_cards=1)
    assert again.values["organisation_name"] == "Stadt; Musterstadt"
    assert again.values["note"] == contact.note
    assert {"kind": "mobile", "value": "+49 170 1", "label": ""} in again.values["channels"]
    assert again.values["addresses"][0]["street"] == "Rathausplatz 1"
