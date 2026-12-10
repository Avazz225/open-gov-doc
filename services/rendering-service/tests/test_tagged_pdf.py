"""Tagged PDFs for what OG Doc generates (P105-S24, ADR 0286): the history
sheet, the table of contents and the separator sheet as tagged, German PDFs
via LibreOffice, merged into exports with both structure trees, and page
numbers and stamps marked as artifacts. LibreOffice itself isn't on the test
host: a tagged stand-in replaces it here; the live check converts for real."""

from datetime import UTC, datetime
from io import BytesIO

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    NumberObject,
)
from rendering_service import tagged_pdf
from rendering_service.export_pdf import (
    ExportHistoryEntry,
    FolderExportEntry,
    SignatureEntry,
    build_document_export,
    build_folder_export,
    is_tagged_pdf,
    pdf_accessibility_issues,
)
from rendering_service.separator_sheet import separator_codes_png
from rendering_service.watermark import add_stamp
from reportlab.pdfgen import canvas


# Helpers shared with test_export_pdf.py (tests aren't importable modules here).
def _real_pdf(pages: int = 2, text: str = "Page") -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(200, 200))
    for i in range(pages):
        c.drawString(10, 100, f"{text} {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _page_text(data: bytes, index: int) -> str:
    return PdfReader(BytesIO(data)).pages[index].extract_text()


def _add_struct_tree_root(data: bytes) -> bytes:
    """Test-only helper (no `reportlab`/`pypdf` writer feature produces a
    real tagged PDF short of a full structure tree) - adds a minimal,
    otherwise-empty `/StructTreeRoot` dictionary directly onto the writer's
    document catalog. Enough for `is_tagged_pdf`'s presence check, not a
    real, navigable tag tree."""
    writer = PdfWriter(clone_from=PdfReader(BytesIO(data)))
    struct_tree_root = writer._add_object(DictionaryObject())
    writer._root_object[NameObject("/StructTreeRoot")] = struct_tree_root
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _add_real_struct_tree(data: bytes, *, tag: str = "/P") -> bytes:
    """Post-Roadmap Phase 42 Session 4: unlike `_add_struct_tree_root`
    (bare presence marker, no navigable content - sufficient for
    `is_tagged_pdf`'s own tests), this builds a REAL, minimal-but-genuine
    one-element structure tree: one `/StructElem` of type `tag` under
    `/StructTreeRoot`, linked to page 0 via a real `/ParentTree` entry keyed
    off that page's `/StructParents` - exactly the shape needed to test
    genuine cross-document structure-tree MERGING (element identity,
    `/Pg` back-references, `/ParentTree` key resolution), not just
    `/StructTreeRoot` presence. The page's content stream is deliberately
    NOT made to actually contain a matching marked-content operator for the
    declared MCID - the merge logic under test operates purely on the
    object graph (`/K`/`/Pg`/`/ParentTree`), never on content-stream bytes,
    so this simplification does not weaken what these tests verify."""
    writer = PdfWriter(clone_from=PdfReader(BytesIO(data)))
    page = writer.pages[0]

    struct_elem = DictionaryObject()
    struct_elem[NameObject("/Type")] = NameObject("/StructElem")
    struct_elem[NameObject("/S")] = NameObject(tag)
    struct_elem[NameObject("/Pg")] = page.indirect_reference
    struct_elem[NameObject("/K")] = NumberObject(0)
    struct_elem_ref = writer._add_object(struct_elem)

    struct_tree_root = DictionaryObject()
    struct_tree_root[NameObject("/Type")] = NameObject("/StructTreeRoot")
    struct_tree_root[NameObject("/K")] = ArrayObject([struct_elem_ref])
    struct_tree_root_ref = writer._add_object(struct_tree_root)
    struct_elem[NameObject("/P")] = struct_tree_root_ref

    parent_tree = DictionaryObject()
    parent_tree[NameObject("/Nums")] = ArrayObject(
        [NumberObject(0), ArrayObject([struct_elem_ref])]
    )
    parent_tree_ref = writer._add_object(parent_tree)
    struct_tree_root[NameObject("/ParentTree")] = parent_tree_ref
    struct_tree_root[NameObject("/ParentTreeNextKey")] = NumberObject(1)

    page[NameObject("/StructParents")] = NumberObject(0)
    writer._root_object[NameObject("/StructTreeRoot")] = struct_tree_root_ref

    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def _resolve_struct_tag_for_page(reader: PdfReader, page_index: int) -> str | None:
    """Test helper: follows a real reader's page `/StructParents` through
    its `/ParentTree` to the owning `/StructElem`'s `/S` tag name - the same
    resolution path a real assistive-technology consumer (or a PDF/UA
    validator) would perform, used here to verify the MERGED document's
    structure tree is not just present but actually internally consistent
    and correctly attributes each page to the right source document."""
    struct_parents = reader.pages[page_index].get("/StructParents")
    if struct_parents is None:
        return None
    struct_root = reader.trailer["/Root"]["/StructTreeRoot"]
    parent_tree = struct_root["/ParentTree"]
    nums = parent_tree["/Nums"]
    for i in range(0, len(nums), 2):
        if int(nums[i]) == int(struct_parents):
            entry = nums[i + 1].get_object()
            elem = entry[0].get_object()
            return elem.get("/S")
    return None


@pytest.fixture
def libreoffice(monkeypatch):
    """Records the HTML and returns a one-page tagged PDF (tag /H1)."""
    calls = []

    async def convert(data, *, filename, infilter=None, tagged=True, bookmarks=True, **_):
        calls.append(
            {
                "html": data.decode(),
                "filename": filename,
                "infilter": infilter,
                "tagged": tagged,
                "bookmarks": bookmarks,
            }
        )
        return _add_real_struct_tree(_real_pdf(1, "Verlauf"), tag="/H1")

    monkeypatch.setattr(tagged_pdf, "convert_via_libreoffice", convert)
    return calls


def _catalog(pdf: bytes):
    return PdfReader(BytesIO(pdf)).trailer["/Root"]


async def test_history_sheet_is_german_semantic_html_and_a_finished_tagged_pdf(libreoffice):
    entries = [ExportHistoryEntry(datetime(2026, 12, 2, 9, 30, tzinfo=UTC), "anna", "exportiert")]
    pdf = await tagged_pdf.history_pdf("Vertrag <A&B>.pdf", entries)
    html = libreoffice[0]["html"]
    assert libreoffice[0]["infilter"] == "HTML (StarWriter)" and libreoffice[0]["tagged"]
    assert libreoffice[0]["bookmarks"] is False
    assert '<html lang="de-DE">' in html
    assert "<title>Exportverlauf: Vertrag &lt;A&amp;B&gt;.pdf</title>" in html
    assert "<h1>Exportverlauf" in html
    assert '<th scope="col">Zeitpunkt</th>' in html and "<td>02.12.2026 09:30 UTC</td>" in html

    root = _catalog(pdf)
    assert root["/Lang"] == "de-DE"
    assert root["/ViewerPreferences"]["/DisplayDocTitle"] is True or bool(
        root["/ViewerPreferences"]["/DisplayDocTitle"]
    )
    assert root["/MarkInfo"]["/Marked"]
    assert PdfReader(BytesIO(pdf)).metadata.title == "Exportverlauf: Vertrag <A&B>.pdf"
    assert pdf_accessibility_issues(pdf) == []


async def test_signing_strip_section_and_page(libreoffice):
    """P109-S4b: the Zeichnungsleiste as a section of the export sheet and as
    a page of its own, a table with header cells and the i.V. person."""
    signature = SignatureEntry(
        kind="billigen", outcome="gebilligt", votum=None, closed_by="dora",
        closed_at=datetime(2026, 12, 3, 8, 0, tzinfo=UTC), signing_basis="i.V.",
        acting_for="alice", version_number=0,
    )  # fmt: skip
    await tagged_pdf.history_pdf("Vermerk.pdf", [], [signature])
    html = libreoffice[0]["html"]
    assert "<h2>Zeichnungsleiste</h2>" in html and '<th scope="col">Gesehene Fassung</th>' in html
    assert "<td>dora i.V. für alice</td>" in html and "<td>Papier</td>" in html
    pdf = await tagged_pdf.signing_strip_pdf("Vermerk.pdf", [signature])
    assert "<h1>Zeichnungsleiste: Vermerk.pdf</h1>" in libreoffice[1]["html"]
    assert (
        "<td>Billigung</td><td>dora i.V. für alice</td><td>gebilligt</td>" in libreoffice[1]["html"]
    )
    assert pdf_accessibility_issues(pdf) == []


async def test_empty_history_and_table_of_contents(libreoffice):
    await tagged_pdf.history_pdf("X.pdf", [])
    assert "Noch kein Export verzeichnet." in libreoffice[0]["html"]
    await tagged_pdf.toc_pdf([("Bescheid.pdf", 3)])
    assert "<h1>Inhaltsverzeichnis</h1>" in libreoffice[1]["html"]
    assert "<td>Bescheid.pdf</td><td>3</td>" in libreoffice[1]["html"]


async def test_separator_sheet_has_codes_as_figures_with_alternative_text(libreoffice):
    qr, bars = separator_codes_png()
    assert qr[:8] == b"\x89PNG\r\n\x1a\n" and bars[:8] == b"\x89PNG\r\n\x1a\n"
    await tagged_pdf.separator_sheet(qr, bars)
    html = libreoffice[0]["html"]
    assert "TRENNBLATT" in html and 'alt="QR-Code: Trennblatt"' in html
    assert 'alt="Strichcode: Trennblatt"' in html and "data:image/png;base64," in html


async def test_a_tagged_history_sheet_is_merged_with_the_document_tags(libreoffice):
    document = _add_real_struct_tree(_real_pdf(1, "Inhalt"), tag="/P")
    history = await tagged_pdf.history_pdf("Doc.pdf", [])
    for position, (doc_page, history_page) in {"after": (0, 1), "before": (1, 0)}.items():
        result = build_document_export(
            document_pdf=document, history_pdf=history, history_position=position
        )
        reader = PdfReader(BytesIO(result))
        assert is_tagged_pdf(result)
        assert _resolve_struct_tag_for_page(reader, doc_page) == "/P"
        assert _resolve_struct_tag_for_page(reader, history_page) == "/H1"
        assert reader.trailer["/Root"]["/Lang"] == "de-DE"
        assert "Seite 1 von 2" in reader.pages[0].extract_text()


async def test_page_numbers_and_stamps_are_artifacts(libreoffice):
    document = _add_real_struct_tree(_real_pdf(1, "Inhalt"), tag="/P")
    history = await tagged_pdf.history_pdf("Doc.pdf", [])
    result = build_document_export(
        document_pdf=document, history_pdf=history, history_position="after"
    )
    content = PdfReader(BytesIO(result)).pages[0].get_contents().get_data()
    assert b"/Artifact BMC" in content and b"EMC" in content

    stamped = add_stamp(document, stamp_type="text", value="EINGANG", position="top-right")
    stamped_content = PdfReader(BytesIO(stamped)).pages[0].get_contents().get_data()
    assert b"/Artifact BMC" in stamped_content


async def test_folder_export_uses_the_given_table_of_contents_renderer(libreoffice):
    doc = build_document_export(
        document_pdf=_add_real_struct_tree(_real_pdf(1), tag="/P"),
        history_pdf=await tagged_pdf.history_pdf("A.pdf", []),
        history_position="after",
    )
    result = await build_folder_export(
        [FolderExportEntry(title="A.pdf", export_pdf=doc)], render_toc=tagged_pdf.toc_pdf
    )
    reader = PdfReader(BytesIO(result))
    assert _resolve_struct_tag_for_page(reader, 0) == "/H1"  # the tagged TOC
    assert reader.trailer["/Root"]["/Lang"] == "de-DE"
    assert "Seite 1 von 3 (gesamt)" in reader.pages[0].extract_text()


def test_report_table_endpoint_builds_the_html_itself(libreoffice):
    """`/render/report-table` (P105-S24) takes structured data only; the cells
    are escaped into the HTML, so no caller hands LibreOffice markup."""
    from fastapi.testclient import TestClient
    from rendering_service.main import app

    with TestClient(app, headers={"X-DMS-Principal": "reporting-service"}) as client:
        response = client.post(
            "/render/report-table",
            json={
                "title": "Nutzeraktivität",
                "headers": ["Akteur", "Anzahl"],
                "rows": [['<img src="http://x/">', "3"]],
            },
        )
        assert response.status_code == 200, response.text
        assert response.content.startswith(b"%PDF")
        html = libreoffice[-1]["html"]
        assert "<h1>Nutzeraktivität</h1>" in html
        assert "&lt;img src=&quot;http://x/&quot;&gt;" in html and "<img" not in html
        bad = client.post(
            "/render/report-table", json={"title": "x", "headers": ["a"], "rows": [["1", "2"]]}
        )
        assert bad.status_code == 422
