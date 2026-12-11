"""The Abgabe (0401-0403) and the Aussonderung (0501-0507) in 3.1.0 and
4.0.0 (P105-S13, ADR 0285): every message is built, validated against its
version's schema (inside the builder) and read back."""

from datetime import date

import pytest
from dms_xdomea import ValidationError, messages, read_message, read_reply, validate
from dms_xdomea.messages import Envelope, FileVersion, ItemResult, Party, Sgo

VERSIONS = messages.BUILD_VERSIONS
PROCESS = "7d4c2c1e-5b2a-4f7e-9a51-2b0f3c6d8e10"
AMT = Party("Stadt Musterstadt, Bauamt", "BA")
ARCHIV = Party("Stadtarchiv Musterstadt", "StA")


def env(version, sender=AMT, recipient=ARCHIV, **extra):
    return Envelope(
        version=version, process_id=PROCESS, sender=sender, recipient=recipient, **extra
    )


def uid(*parts):
    return messages.deterministic_uuid(*parts)


def akte(with_files=True):
    def doc(name, versions=1):
        return Sgo(
            kind="Dokument",
            uuid=uid("doc", name),
            betreff=name,
            typ="Schreiben",
            versions=[
                FileVersion(
                    nummer=str(n),
                    dateiname=messages.package_filename(uid("doc", name), n, "application/pdf"),
                    original_name=f"{name}.pdf",
                    content_type="application/pdf",
                    created_by="m.muster",
                    created_at="2019-03-04T09:15:00",
                )
                for n in range(1, versions + 1)
            ]
            if with_files
            else [],
        )

    return Sgo(
        kind="Akte",
        uuid=uid("folder", "akte"),
        betreff="Bauvorhaben Parkstraße 12",
        kennzeichen="63-12/2019",
        typ="Bauakte",
        beginn=date(2019, 3, 1),
        ende=date(2020, 6, 30),
        aufbewahrung_jahre=10,
        aufbewahrungsende=date(2030, 12, 31),
        aussonderungsart="A",
        bewertungsvorschlag="A",
        children=[
            doc("Lageplan"),
            Sgo(
                kind="Vorgang",
                uuid=uid("folder", "vorgang"),
                betreff="Bauantrag",
                kennzeichen="63-12/2019-1",
                children=[
                    doc("Antrag", versions=2),
                    Sgo(
                        kind="Teilvorgang",
                        uuid=uid("folder", "teilvorgang"),
                        betreff="Nachforderung",
                        children=[doc("Schreiben")],
                    ),
                ],
            ),
            Sgo(kind="Teilakte", uuid=uid("folder", "teilakte"), betreff="Statik"),
        ],
    )


def single_document(version, with_files=True):
    """A document due on its own: on top in 3.1.0, in a context Vorgang in
    4.0.0."""
    document = Sgo(
        kind="Dokument",
        uuid=uid("doc", "einzel"),
        betreff="Einzelstück",
        versions=[
            FileVersion("1", messages.package_filename(uid("doc", "einzel"), 1, "text/plain"))
        ]
        if with_files
        else [],
    )
    if version == "4.0.0":
        return messages.context_vorgang(uid("folder", "ablage"), "Ablage Bauamt", [document])
    return document


def umlaufmappe():
    return Sgo(
        kind="Vorgang",
        uuid=uid("case", "1"),
        betreff="Umlauf Haushaltsplan",
        aussonderungsart="V",
        aufbewahrung_jahre=6,
    )


@pytest.mark.parametrize("version", VERSIONS)
def test_0501_offers_the_tree_without_files_and_reads_back(version):
    data = messages.anbieteverzeichnis(
        env(version), [akte(with_files=False), umlaufmappe(), single_document(version, False)]
    )
    message = read_message(data)
    assert message.message_type == "Aussonderung.Anbieteverzeichnis.0501"
    assert message.header.code == "0501" and message.header.process_id == PROCESS
    assert message.header.sender == AMT.name and message.header.recipient == ARCHIV.name
    top = message.records[0]
    assert top.kind == "akte" and top.uuid == uid("folder", "akte")
    assert top.kennzeichen == "63-12/2019"
    assert top.metadata["Aussonderung.Aussonderungsart"] == "A"
    assert top.metadata["Aussonderung.AnzahlJahre"] == "10"
    assert top.metadata["Laufzeit.Beginn"] == "2019-03-01"
    kinds = [r.kind for r in top.walk()]
    assert kinds == [
        "akte",
        "dokument",
        "vorgang",
        "dokument",
        "teilvorgang",
        "dokument",
        "teilakte",
    ]
    assert all(not r.versions for r in message.walk())
    if version == "4.0.0":
        assert message.records[2].metadata["Kontextobjekt"] == "1"
        assert message.records[0].metadata["Kontextobjekt"] == "0"
    else:
        assert message.records[2].kind == "dokument"


@pytest.mark.parametrize("version", VERSIONS)
def test_0503_transfers_the_files(version):
    data = messages.aussonderung(env(version), [akte(), single_document(version)])
    message = read_message(data)
    antrag = next(r for r in message.walk() if r.betreff == "Antrag")
    assert [v.nummer for v in antrag.history()] == ["1", "2"]
    file = antrag.history()[0].primary
    assert file.format_code == "018" and file.content_type == "application/pdf"
    assert file.dateiname.endswith(".pdf") and file.original_name == "Antrag.pdf"


@pytest.mark.parametrize("version", VERSIONS)
def test_0502_carries_an_aussonderungsart_per_object(version):
    origin = "11111111-2222-4333-8444-555555555555"
    data = messages.bewertungsverzeichnis(
        env(version, ARCHIV, AMT),
        origin,
        {uid("folder", "akte"): "A", uid("case", "1"): "V", uid("doc", "einzel"): "B"},
    )
    reply = read_reply(data)
    assert reply.code == "0502" and reply.header.process_id == PROCESS
    assert reply.evaluations == {
        uid("folder", "akte"): "A",
        uid("case", "1"): "V",
        uid("doc", "einzel"): "B",
    }
    assert reply.header.origin_id == (origin if version == "4.0.0" else None)


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("code", messages.RECEIPTS)
def test_receipts(version, code):
    origin = "22222222-3333-4444-8555-666666666666"
    data = messages.empfangsbestaetigung(env(version, ARCHIV, AMT), code, origin)
    reply = read_reply(data)
    assert reply.code == code and reply.header.process_id == PROCESS
    assert reply.header.sender == ARCHIV.name
    if version == "4.0.0":
        assert reply.header.origin_id == origin and reply.header.message_id


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("code", ["0402", "0506"])
def test_import_confirmations_per_object(version, code):
    results = [
        ItemResult(uid("folder", "akte"), True, archivkennung="StA 12/345"),
        ItemResult(uid("doc", "einzel"), False, ["Format nicht lesbar"]),
    ]
    origin = "33333333-4444-4555-8666-777777777777"
    data = messages.importbestaetigung(env(version, ARCHIV, AMT), code, origin, results)
    reply = read_reply(data)
    assert reply.code == code
    by_id = {o.uuid: o for o in reply.outcomes}
    assert by_id[uid("folder", "akte")].ok is True
    assert by_id[uid("doc", "einzel")].ok is False
    assert by_id[uid("doc", "einzel")].errors == ["Format nicht lesbar"]
    if code == "0506":
        assert by_id[uid("folder", "akte")].archivkennung == "StA 12/345"
    if version == "4.0.0":
        assert reply.overall_ok is False
    else:
        assert reply.overall_ok is None


@pytest.mark.parametrize("version", VERSIONS)
def test_0401_abgabe_with_a_document_on_top(version):
    document = Sgo(
        kind="Dokument",
        uuid=uid("doc", "abgabe"),
        betreff="Stellungnahme",
        versions=[FileVersion("1", messages.package_filename(uid("doc", "abgabe"), 1, None))],
    )
    data = messages.abgabe(env(version), [akte(), document])
    message = read_message(data)
    assert message.message_type == "Abgabe.Abgabe.0401"
    assert [r.kind for r in message.records] == ["akte", "dokument"]
    assert message.records[1].history()[0].primary.format_code == "100"


def test_4_0_0_has_no_document_on_top_of_an_aussonderung():
    lonely = Sgo(kind="Dokument", uuid=uid("doc", "x"))
    with pytest.raises(ValueError, match="context_vorgang"):
        messages.anbieteverzeichnis(env("4.0.0"), [lonely])
    # 3.1.0 allows it.
    validate(messages.anbieteverzeichnis(env("3.1.0"), [lonely]))


def test_rules_the_builders_keep():
    with pytest.raises(ValueError, match="Aussonderungsart"):
        messages.bewertungsverzeichnis(env("4.0.0", ARCHIV, AMT), "o", {"x": "Z"})
    with pytest.raises(ValueError, match="beantwortete Nachricht"):
        messages.empfangsbestaetigung(env("4.0.0", ARCHIV, AMT), "0504", None)
    with pytest.raises(ValueError, match="wird nicht erzeugt"):
        messages.anbieteverzeichnis(env("3.0.0"), [umlaufmappe()])
    with pytest.raises(ValueError, match="keine Empfangsbestätigung"):
        messages.empfangsbestaetigung(env("4.0.0"), "0506", "o")
    with pytest.raises(ValueError, match="Mindestens ein Schriftgutobjekt"):
        messages.aussonderung(env("4.0.0"), [])


def test_an_invalid_value_is_caught_by_the_schema():
    bad = Sgo(kind="Vorgang", uuid="keine-uuid", betreff="x")
    with pytest.raises(ValidationError):
        messages.anbieteverzeichnis(env("4.0.0"), [bad])


def test_deterministic_ids_and_file_names():
    assert uid("folder", "a") == uid("folder", "a") != uid("folder", "b")
    name = messages.package_filename("doc-1", 2, "application/pdf")
    assert name == messages.package_filename("doc-1", "2", "application/pdf")
    assert name.endswith(".pdf") and len(name.split(".")[0]) == 36


def test_3_0_0_answers_are_read_but_not_built():
    """Reading stays version-aware; building is 3.1.0/4.0.0 only."""
    assert "3.0.0" not in VERSIONS


def test_contacts_travel_on_akte_vorgang_and_dokument_in_4_0_0():
    """P108-S5b (ADR 0292): `Kontakt` on Akte and Vorgang, `WeitererKontakt`
    on a Dokument, schema-valid in 4.0.0 and read back; 3.1.0 leaves them out."""
    from dms_xdomea.messages import Anschrift, Kontakt

    person = Kontakt(
        rolle="Absender",
        institution="Stadt Musterstadt",
        organisationseinheit="Bauamt",
        anrede="Frau",
        titel="Dr.",
        familienname="Mustermann",
        vorname="Erika",
        taetigkeit="Sachgebietsleitung",
        anschriften=[Anschrift(strasse="Rathausplatz", hausnummer="1", postleitzahl="12345",
                               ort="Musterstadt")],
        erreichbarkeiten=[("01", "erika@musterstadt.example"), ("02", "+49 30 1234")],
    )  # fmt: skip
    record = akte()
    record.kontakte = [Kontakt(rolle="Beteiligter: Antragsteller", institution="Bauherr GmbH")]
    record.children[0].kontakte = [person]
    data = messages.abgabe(env("4.0.0"), [record])
    validate(data)
    message = read_message(data)
    [akte_record] = message.records
    assert akte_record.kontakte[0].institution == "Bauherr GmbH"
    document = next(r for r in akte_record.walk() if r.kind == "dokument")
    [read] = document.kontakte
    assert (read.vorname, read.familienname, read.titel, read.rolle) == (
        "Erika", "Mustermann", "Dr.", "Absender",
    )  # fmt: skip
    assert read.anschriften[0].ort == "Musterstadt"
    assert read.erreichbarkeiten == [("01", "erika@musterstadt.example"), ("02", "+49 30 1234")]
    assert b"Kontakt" not in messages.abgabe(env("3.1.0"), [record])


def test_contacts_round_trip_through_the_address_book_shape():
    from dms_xdomea.contacts import from_kontakt, to_kontakt

    link = {
        "role": "participant",
        "role_label": "Antragsteller",
        "contact": {
            "kind": "person", "salutation": "Frau", "title": "Dr.", "given_name": "Erika",
            "family_name": "Mustermann", "organisation_name": "Bauherr GmbH", "department": "",
            "function": "Geschäftsführerin",
            "addresses": [{"kind": "work", "street": "Hauptstraße", "house_number": "5",
                           "postal_code": "12345", "city": "Musterstadt"}],
            "channels": [{"kind": "email", "value": "e@bauherr.example"},
                         {"kind": "bebpo", "value": "safe-id"}],
        },
    }  # fmt: skip
    kontakt = to_kontakt(link)
    assert kontakt.rolle == "Beteiligter: Antragsteller"
    assert kontakt.erreichbarkeiten == [("01", "e@bauherr.example"), ("07", "safe-id")]
    role, label, contact = from_kontakt(kontakt)
    assert (role, label) == ("participant", "Antragsteller")
    assert (contact["kind"], contact["family_name"], contact["organisation_name"]) == (
        "person", "Mustermann", "Bauherr GmbH",
    )  # fmt: skip
    assert contact["channels"] == [{"kind": "email", "value": "e@bauherr.example"}]
    org = {"kind": "organisation", "organisation_name": "Landesamt"}
    sender = to_kontakt({"role": "sender", "contact": org})
    assert from_kontakt(sender)[:2] == ("sender", "")
    unknown = from_kontakt(messages.Kontakt(rolle="Gutachter", institution="Büro X"))
    assert unknown[:2] == ("participant", "Gutachter")


@pytest.mark.parametrize("version", ["3.1.0", "4.0.0"])
def test_medium_and_standort_travel_and_a_paper_document_has_no_version(version):
    """P108-S6b (ADR 0292): `Medium` on every record, `Standort` on the Akte;
    a paper item is a `Dokument` without `Version`, schema-valid in 0503 and
    in the Abgabe 0401."""
    record = akte()
    record.medium = "hybrid"
    record.standort = "Raum 1, Schrank 3"
    paper = Sgo(kind="Dokument", uuid=uid("doc", "papier"), betreff="Papierakte", medium="paper")
    record.children.append(paper)
    record.children[0].medium = "electronic"
    for build in (messages.aussonderung, messages.abgabe):
        data = build(env(version), [record])
        validate(data)
        [read] = read_message(data).records
        assert (read.medium, read.standort) == ("hybrid", "Raum 1, Schrank 3")
        by_title = {r.title: r for r in read.walk() if r.kind == "dokument"}
        assert by_title["Papierakte"].medium == "paper"
        assert by_title["Papierakte"].versions == []
        assert by_title["Lageplan"].medium == "electronic"
    with pytest.raises(ValueError, match="Medium"):
        messages.abgabe(env(version), [Sgo(kind="Akte", uuid=uid("x"), medium="digital")])


def test_a_files_medium_and_standort_come_from_its_paper_items():
    from dms_xdomea.paper import apply_media, file_medium, split_standort

    assert file_medium([]) == "electronic"
    assert file_medium(["paper", "paper"]) == "paper"
    assert file_medium(["paper", None]) == "hybrid"
    assert file_medium(["hybrid"]) == "hybrid"

    def doc(name, medium):
        return Sgo(kind="Dokument", uuid=uid("m", name), medium=medium)

    vorgang = Sgo(kind="Vorgang", uuid=uid("v"), children=[doc("a", "paper"), doc("b", "paper")])
    record = Sgo(
        kind="Akte", uuid=uid("a"), children=[doc("c", "electronic"), doc("d", "hybrid"), vorgang]
    )
    labels = {uid("m", "a"): "Raum 1", uid("m", "b"): "Raum 2", uid("m", "d"): "Raum 1"}
    apply_media(record, labels)
    assert (record.medium, vorgang.medium) == ("hybrid", "paper")
    assert record.standort == "Raum 1; Raum 2"
    assert vorgang.standort is None
    assert split_standort(record.standort) == ["Raum 1", "Raum 2"]


@pytest.mark.parametrize("version", ["3.1.0", "4.0.0"])
def test_the_aktenplan_unit_travels_with_the_file(version):
    """P109-S6 (ADR 0293): `Aktenplaneinheit` in `AllgemeineMetadaten`, after
    `Medium`; schema-valid in 0503 and the Abgabe 0401, and read back."""
    record = akte()
    record.medium = "electronic"
    record.aktenplaneinheit = ("01.2", "Personal")
    for build in (messages.aussonderung, messages.abgabe):
        data = build(env(version), [record])
        validate(data)
        [read] = read_message(data).records
        assert read.aktenplaneinheit == ("01.2", "Personal")
