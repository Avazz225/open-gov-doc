"""FVDaten (P105-S36, ADR 0287 Decision 7): requests read and built, the
answers 0629/0630, all against the vendored xdomea 4.0.0 schema."""

import pytest
from dms_xdomea import fvdaten as fv
from dms_xdomea.schema import validate
from lxml import etree

FV = fv.FvParty("Bauamt-Software")
DMS = fv.FvParty("OG Doc")
NS = {"x": fv.NS}


def _request(code, items, **kw):
    return fv.build_request(code, items, sender=FV, recipient=DMS, **kw)


def test_the_group_has_32_messages_and_0601_to_0613_are_carried_out():
    assert len(fv.MESSAGES) == 32 and fv.MESSAGES["0604"] == "SGOErstellen"
    assert fv.MESSAGES["0601"] == "DokumentAktualisieren"
    assert fv.MESSAGES["0630"] == "ImportBestaetigen"
    assert fv.SUPPORTED == tuple(f"06{n:02d}" for n in range(1, 14))
    # The error matrix names only codes of each message's own list.
    for code, entries in fv.ERROR_MATRIX.items():
        assert code in fv.SUPPORTED
        assert all(key.startswith(code) and len(key) == 7 for key in entries)


def test_create_and_file_requests_are_read_with_their_records_and_files():
    name = fv.package_name("antrag.pdf")
    data = _request(
        "0605",
        [
            {
                "fv_object_id": "D-1",
                "parent": "akte-1",
                "ablageort": "eingang-7",
                "object": fv.FvObject(
                    "Dokument",
                    betreff="Antrag",
                    kennzeichen="BA-1",
                    files=[fv.FvFile("1", name, "018", None, original="antrag.pdf")],
                ),
            },
            {
                "fv_object_id": "A-1",
                "parent": None,
                "object": fv.FvObject("Akte", betreff="Bauakte"),
            },
        ],
        receipt=True,
    )
    request = fv.read_request(data)
    assert request.code == "0605" and request.receipt and request.import_confirmation
    assert request.batch and request.batch_length == 2 and fv.batch_problem(request) is None
    first, second = request.items
    assert (first.nummer, first.fv_object_id, first.parent_dms_id, first.ablageort) == (
        1,
        "D-1",
        "akte-1",
        "eingang-7",
    )
    assert first.record.kind == "dokument" and first.record.betreff == "Antrag"
    version, file = fv.primary_file(first.record)
    assert version.nummer == "1" and file.dateiname == name and file.original_name == "antrag.pdf"
    assert second.record.kind == "akte" and second.parent_dms_id is None


def test_update_and_metadata_requests():
    update = fv.read_request(
        _request(
            "0601",
            [
                {
                    "dms_id": "doc-1",
                    "ablageort": "u",
                    "new_version": True,
                    "object": fv.FvObject(
                        "Dokument", files=[fv.FvFile("2", fv.package_name("a.txt"))]
                    ),
                }
            ],
        )
    ).items[0]
    assert update.dms_id == "doc-1" and update.new_version and update.ablageort == "u"
    meta = fv.read_request(
        _request(
            "0610",
            [{"dms_id": "doc-1", "fields": [fv.FvField("Eingang", "2026-12-01", datentyp="005")]}],
        )
    ).items[0]
    assert meta.dms_id == "doc-1" and meta.fields[0].name == "Eingang"
    assert meta.fields[0].datentyp_name == "date"


def test_invalid_old_and_foreign_messages_are_refused_as_invalid_xml():
    good = _request("0609", [{"dms_id": "x", "fields": [fv.FvField("A", "1")]}])
    broken = good.replace(
        b"<xdomea:Erstellerkennung>", b"<xdomea:Unbekannt/><xdomea:Erstellerkennung>"
    )
    for data in (broken, b"<kein-xml", b"<a xmlns='urn:xoev-de:xdomea:schema:3.1.0'/>"):
        with pytest.raises(fv.FvError) as caught:
            fv.read_request(data)
        assert caught.value.code == fv.INVALID_XML
    assert fv.code_of(good) == "0609"


def test_batch_length_mismatch():
    items = [{"dms_id": f"d{i}", "fields": [fv.FvField("A")]} for i in range(3)]
    assert (
        fv.batch_problem(fv.read_request(_request("0611", items, batch_length=2)))
        == fv.BATCH_SHORTER
    )
    assert (
        fv.batch_problem(fv.read_request(_request("0611", items, batch_length=5)))
        == fv.BATCH_LONGER
    )


def test_answers_are_valid_and_carry_ids_codes_and_parameters():
    request = fv.read_request(
        _request("0604", [{"fv_object_id": "A-1", "parent": "p", "object": fv.FvObject("Akte")}])
    )
    receipt = fv.build_receipt(request, sender=DMS)
    assert validate(receipt) == "4.0.0" and b"FVDaten.EmpfangBestaetigen.0629" in receipt
    answer = fv.build_import_confirmation(
        request,
        [
            fv.FvResult(
                1,
                True,
                "folder-9",
                parameters=[fv.FvField("FachverfahrenObjektID", "A-1"), fv.FvField("Ablage", "x")],
            ),
            fv.FvResult(2, False, codes=["0604001"]),
            fv.FvResult(3, False, message="Kein Leserecht"),
        ],
        sender=DMS,
    )
    root = etree.fromstring(answer)
    assert (
        root.findtext(
            ".//x:ErfolgOderMisserfolg/x:Rueckmeldung/x:AllgemeineRueckmeldung/code", namespaces=NS
        )
        == "0000000"
    )
    params = root.findall(".//x:Rueckgabeparameter", NS)
    assert len(params) == 4  # the first item's second parameter gets its own element
    assert params[0].findtext("x:IDSchriftgutobjektDMS", namespaces=NS) == "folder-9"
    assert params[2].findtext(".//x:SpezifischeFehlermeldung0604/code", namespaces=NS) == "0604001"
    assert params[3].findtext(".//x:SonstigeFehlermeldung", namespaces=NS) == "Kein Leserecht"
    general = fv.build_import_confirmation(request, [], sender=DMS, general=fv.INVALID_XML)
    assert b"0000008" in general


def test_view_edit_print_protocol_search_and_delete_requests():
    items = {
        "0602": [{"dms_id": "d1", "version": "2"}],
        "0603": [{"dms_id": "d1"}],
        "0606": [{"dms_id": "d1", "printer": "Etage 3", "metadata": True}, {"dms_id": "d2"}],
        "0607": [
            {
                "dms_id": "d1",
                "bearbeiter": "Bauamt-Software",
                "datum": "2026-12-03",
                "uhrzeit": "10:15:00",
                "notiz": "Bescheid versandt",
            }
        ],
        "0608": [{"terms": "Bauantrag Müller", "fulltext": False}],
        "0613": [{"dms_id": "d1"}, {"dms_id": "d2"}],
    }
    read = {code: fv.read_request(_request(code, value)) for code, value in items.items()}
    view = read["0602"].items[0]
    assert isinstance(view, fv.FvOpen) and (view.dms_id, view.version) == ("d1", "2")
    printing = read["0606"].items[0]
    assert printing.printer == "Etage 3" and printing.metadata and printing.primary
    protocol = read["0607"].items[0]
    assert (protocol.bearbeiter, protocol.datum, protocol.notiz) == (
        "Bauamt-Software",
        "2026-12-03",
        "Bescheid versandt",
    )
    search = read["0608"].items[0]
    assert search.terms == "Bauantrag Müller" and not search.fulltext
    assert [d.nummer for d in read["0613"].items] == [1, 2]
    answer = fv.build_import_confirmation(
        read["0613"],
        [
            fv.FvResult(1, True, "d1", deletion_marked=True),
            fv.FvResult(2, False, "d2", codes=["0613002"], deletion_marked=False),
        ],
        sender=DMS,
    )
    root = etree.fromstring(answer)
    marks = [e.text for e in root.iter(f"{{{fv.NS}}}ZumLoeschenMarkiert")]
    assert marks == ["1", "0"]
