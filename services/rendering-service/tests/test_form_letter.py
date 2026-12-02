"""Form letters (P102-S5, ADR 0277): `{{ Feld }}` templates in DOCX, filled
safely, with Word's split runs, block tags for paragraphs and table rows,
headers, dates and amounts; the endpoints render PDF or DOCX."""

import io
import json
from urllib.parse import unquote

import pytest
from docx import Document
from fastapi.testclient import TestClient
from rendering_service import form_letter
from rendering_service.main import app


def _docx(build) -> bytes:
    document = Document()
    build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _text(docx: bytes) -> str:
    document = Document(io.BytesIO(docx))
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text for cell in row.cells))
    for section in document.sections:
        lines += [p.text for p in section.header.paragraphs]
    return "\n".join(lines)


def _letter(document):
    document.sections[0].header.paragraphs[0].text = "Az. {{ Aktenzeichen }}"
    # Word splits a placeholder over runs, e.g. after spell checking.
    split = document.add_paragraph("Sehr geehrte ")
    split.add_run("{{ An").bold = True
    split.add_run("rede }} {{ Na")
    split.add_run("me }},")
    document.add_paragraph("Eingang am {{ Eingang }}, Betrag {{ Betrag | betrag }} €.")
    document.add_paragraph("{%p if Dringend %}")
    document.add_paragraph("Bitte antworten Sie bis {{ Frist }}.")
    document.add_paragraph("{%p endif %}")
    document.add_paragraph("Anschrift: {{ Anschrift }}")
    document.add_paragraph("{{ Fehlt }}")
    table = document.add_table(rows=3, cols=2)
    table.cell(0, 0).text = "{%tr for p in Positionen %}"
    table.cell(1, 0).text = "{{ p.name }}"
    table.cell(1, 1).text = "{{ p.preis | betrag }}"
    table.cell(2, 0).text = "{%tr endfor %}"


VALUES = {
    "Aktenzeichen": "IT-2026/0007",
    "Anrede": "Frau",
    "Name": "Müller & Söhne <GmbH>",
    "Eingang": "2026-12-20",
    "Betrag": 1234.5,
    "Dringend": True,
    "Frist": "2027-01-03",
    "Anschrift": "Hauptstraße 12\n12345 Musterstadt",
    "Positionen": [{"name": "Miete", "preis": 2150}, {"name": "Nebenkosten", "preis": 310.5}],
}


def test_fields_lists_what_the_template_reads():
    assert form_letter.template_fields(_docx(_letter)) == [
        "Aktenzeichen",
        "Anrede",
        "Anschrift",
        "Betrag",
        "Dringend",
        "Eingang",
        "Fehlt",
        "Frist",
        "Name",
        "Positionen",
    ]


def test_render_fills_placeholders_paragraphs_rows_and_header():
    rendered = form_letter.render(_docx(_letter), VALUES)
    text = _text(rendered.docx)
    assert "Sehr geehrte Frau Müller & Söhne <GmbH>," in text  # escaped in XML, read back
    assert "Eingang am 20.12.2026, Betrag 1.234,50 €." in text
    assert "Bitte antworten Sie bis 03.01.2027." in text
    assert "{%" not in text and "{{" not in text
    assert "Miete | 2.150,00" in text and "Nebenkosten | 310,50" in text
    assert "Az. IT-2026/0007" in text
    assert rendered.missing == ["Fehlt"]
    # A line break in a value is a Word line break, not a lost newline.
    assert "Hauptstraße 12\n12345 Musterstadt" in text

    without = form_letter.render(_docx(_letter), {**VALUES, "Dringend": False})
    assert "Bitte antworten" not in _text(without.docx)


def test_template_mistakes_are_named():
    broken = _docx(lambda d: d.add_paragraph("{{ Name "))
    with pytest.raises(form_letter.FormLetterError, match="Platzhalterfehler"):
        form_letter.template_fields(_docx(lambda d: d.add_paragraph("{% if x %} offen")))
    open_block = _docx(lambda d: (d.add_paragraph("{%p if x %}"), d.add_paragraph("Text")))
    with pytest.raises(form_letter.FormLetterError):
        form_letter.render(open_block, {"x": True})
    with pytest.raises(form_letter.FormLetterError, match="keine DOCX"):
        form_letter.template_fields(b"kein zip")
    # An unclosed placeholder is named as typed, not as the XML around it.
    with pytest.raises(form_letter.FormLetterError, match="nicht geschlossen: „{{ Name“"):
        form_letter.render(broken, {})


def test_the_sandbox_keeps_templates_away_from_python():
    escape = _docx(lambda d: d.add_paragraph("{{ ''.__class__.__mro__[1].__subclasses__() }}"))
    with pytest.raises(form_letter.FormLetterError):
        form_letter.render(escape, {})


def test_typographic_quotes_in_a_marker_are_read_as_plain_quotes():
    template = _docx(lambda d: d.add_paragraph("{{ Name or „unbekannt“ }}"))
    assert "unbekannt" in _text(form_letter.render(template, {}).docx)


def test_amounts_and_dates():
    assert form_letter.format_amount(1234.5) == "1.234,50"
    assert form_letter.format_amount("12,5") == "12,50"
    assert form_letter.format_amount(-0.005) == "-0,01"
    assert form_letter.format_date("2026-12-20T10:00:00") == "20.12.2026"
    assert form_letter.format_date("20261220") == "20261220"


@pytest.fixture
def client():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as c:
        yield c


def test_the_endpoints_render_pdf_and_docx(client):
    template = _docx(_letter)
    files = {"file": ("brief.docx", template, "application/octet-stream")}
    fields = client.post("/render/form-letter/fields", files=files).json()
    assert fields["error"] is None and "Aktenzeichen" in fields["fields"]

    docx = client.post(
        "/render/form-letter",
        files=files,
        data={"values": json.dumps(VALUES), "output": "docx"},
    )
    assert docx.status_code == 200
    assert "IT-2026/0007" in _text(docx.content)
    assert [unquote(n) for n in docx.headers["X-Form-Letter-Missing"].split(",")] == ["Fehlt"]

    pdf = client.post("/render/form-letter", files=files, data={"values": json.dumps(VALUES)})
    assert pdf.status_code == 200, pdf.text
    assert pdf.content.startswith(b"%PDF")
    # P105-S24 (ADR 0286): tagged by LibreOffice, titled after the template,
    # with a language.
    from io import BytesIO

    from pypdf import PdfReader
    from rendering_service.export_pdf import is_tagged_pdf

    reader = PdfReader(BytesIO(pdf.content))
    assert is_tagged_pdf(pdf.content)
    assert reader.metadata.title == "brief"
    assert reader.trailer["/Root"]["/Lang"]

    bad = client.post(
        "/render/form-letter",
        files={"file": ("x.docx", b"kein zip", "application/octet-stream")},
        data={"values": "{}"},
    )
    assert bad.status_code == 422
