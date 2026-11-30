"""Batch scanning (P103-S2b, ADR 0281): pages analyzed for separator sheets
and blank pages, grouped by mode, and the run - parts created on behalf of
the uploader, the scan to the trash, the outcome recorded."""

import io
import random

import fitz
import pytest
import zxingcpp
from ocr_service import batch_split, repository
from ocr_service.batch_split import PageInfo, analyze_page, open_scan, plan, ranges
from PIL import Image, ImageDraw, ImageFont

W, H = 1240, 1754  # A4 at 150 dpi, like a scanner's image-only page
random.seed(7)


def _specks(image: Image.Image, count: int) -> Image.Image:
    draw = ImageDraw.Draw(image)
    for _ in range(count):
        draw.point((random.randrange(W), random.randrange(H)), fill=random.randrange(60, 200))
    return image


def _text(lines: list[str]) -> Image.Image:
    image = Image.new("L", (W, H), 245)
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    for index, line in enumerate(lines):
        draw.text((150, 200 + index * 40), line, fill=20, font=font)
    return _specks(image, 60)


def _blank(dirty: bool = False) -> Image.Image:
    image = _specks(Image.new("L", (W, H), 244), 3000 if dirty else 120)
    if dirty:
        draw = ImageDraw.Draw(image)
        # Punch holes 12 mm from the edge and a page number in the footer.
        draw.ellipse((55, 500, 87, 532), fill=30)
        draw.ellipse((55, 1200, 87, 1232), fill=30)
        draw.text((600, 1690), "- 3 -", fill=30)
    return image


def _separator() -> Image.Image:
    svg = zxingcpp.write_barcode_to_svg(
        zxingcpp.create_barcode("OGDOC:TRENNBLATT", zxingcpp.BarcodeFormat.QRCode)
    )
    code = fitz.open(stream=svg.encode(), filetype="svg")[0].get_pixmap(
        dpi=300, colorspace=fitz.csGRAY
    )
    qr = Image.frombytes("L", (code.width, code.height), code.samples).resize((520, 520))
    image = Image.new("L", (W, H), 245)
    image.paste(qr, ((W - 520) // 2, 600))
    return _specks(image.rotate(1.2, fillcolor=245), 60)  # fed a little askew


def _scan(images: list[Image.Image]) -> bytes:
    doc = fitz.open()
    for image in images:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buffer.getvalue())
    return doc.tobytes()


LETTER = ["Sehr geehrte Damen und Herren,"] + ["hiermit beantragen wir die Genehmigung."] * 10


def test_pages_are_told_apart():
    scan = open_scan(
        _scan(
            [
                _text(LETTER),
                _blank(),
                _separator(),
                _text(["Seite 2"]),  # little text is still text
                _blank(dirty=True),  # punch holes and a footer don't count
            ]
        )
    )
    infos = [analyze_page(page) for page in scan]
    assert [(i.blank, i.separator) for i in infos] == [
        (False, False),
        (True, False),
        (False, True),
        (False, False),
        (True, False),
    ]


def test_a_page_with_a_text_layer_is_never_blank():
    doc = fitz.open()
    doc.new_page().insert_text((300, 400), "x", fontsize=6)
    assert analyze_page(open_scan(doc.tobytes())[0]).blank is False


def _pages(spec: str) -> list[PageInfo]:
    """'T' text, 'B' blank, 'S' separator, one letter per page."""
    return [
        PageInfo(number=n, blank=c == "B", separator=c == "S") for n, c in enumerate(spec, start=1)
    ]


@pytest.mark.parametrize(
    ("spec", "mode", "parts", "blank"),
    [
        # Simplex: a blank page separates.
        ("TTBTBT", "simplex", [[1, 2], [4], [6]], [3, 5]),
        # Duplex: blank backs only go, a blank sheet (pages 5+6) separates,
        # a separator sheet's blank back goes with it.
        ("TBTBBBTBSBTB", "duplex", [[1, 3], [7], [11]], [2, 4, 5, 6, 8, 10, 12]),
        # Separator only: blank pages go, only the sheet separates.
        ("TBTSTBT", "separator", [[1, 3], [5, 7]], [2, 6]),
        # Leading and doubled separators make no empty parts.
        ("SSTSB", "simplex", [[3]], [5]),
    ],
)
def test_parts_by_mode(spec, mode, parts, blank):
    result = plan(_pages(spec), mode)
    assert result.parts == parts and result.blank_pages == blank


def test_unknown_mode_and_ranges():
    with pytest.raises(ValueError):
        plan(_pages("T"), "irgendwie")
    assert ranges([1, 2, 3, 5, 7, 8]) == "1–3, 5, 7–8"


def test_a_multipage_tiff_is_opened_as_pdf():
    frames = [_text(LETTER).convert("1"), _blank().convert("1")]
    buffer = io.BytesIO()
    frames[0].save(buffer, format="TIFF", save_all=True, append_images=frames[1:])
    scan = open_scan(buffer.getvalue())
    assert scan.is_pdf and scan.page_count == 2


# --- the run, against the real DB with a fake document-service ---------------------


class FakeDocuments:
    def __init__(self, data: bytes, *, fail_trash: bool = False):
        self.data = data
        self.created: list[dict] = []
        self.trashed: list[tuple[str, str]] = []
        self.fail_trash = fail_trash

    async def get_version(self, document_id, version_number):
        from ocr_service.document_client import VersionMetadata

        return VersionMetadata(
            filename="stapel.pdf", content_type="application/pdf", created_by="u1"
        )

    async def get_document(self, document_id):
        return {"id": document_id, "title": "Posteingang 30.11.", "folder_id": "f-1"}

    async def download_content(self, document_id, version_number):
        return self.data

    async def create_document(self, **fields):
        self.created.append(fields)
        return {"id": f"part-{len(self.created)}", "title": fields["title"]}

    async def trash_document(self, document_id, *, on_behalf_of):
        if self.fail_trash:
            raise RuntimeError("trash refused")
        self.trashed.append((document_id, on_behalf_of))
        return {"status": "trashed"}


async def test_a_scan_is_split_once_and_goes_to_the_trash(session_factory):
    data = _scan([_text(LETTER), _separator(), _text(LETTER), _blank(), _text(["Seite 2"])])
    documents = FakeDocuments(data)
    events: list[tuple] = []

    async def publish(event_type, subject, payload):
        events.append((event_type, subject, payload))

    for _ in range(2):  # a redelivered event changes nothing
        await batch_split.process(
            "scan-1",
            mode="separator",
            actor="u1",
            session_factory=session_factory,
            document_client=documents,
            publish_event=publish,
        )

    assert [c["title"] for c in documents.created] == [
        "Posteingang 30.11. – Teil 1",
        "Posteingang 30.11. – Teil 2",
    ]
    first = documents.created[0]
    assert first["derivation_type"] == "batch_split" and first["on_behalf_of"] == "u1"
    assert first["derived_from_document_id"] == "scan-1" and first["folder_id"] == "f-1"
    assert fitz.open("pdf", documents.created[1]["data"]).page_count == 2  # the blank page went
    assert documents.trashed == [("scan-1", "u1")]
    assert len(events) == 1 and events[0][0] == "ocr.batch_split.completed"

    async with session_factory() as session:
        record = await repository.get_batch_split(session, "scan-1")
    assert record.status == "done" and record.disposition == "trashed"
    assert [p["pages"] for p in record.parts] == [[1], [3, 5]]
    assert record.separators == [2] and record.blank_pages == [4]


async def test_nothing_to_split_keeps_the_scan_and_a_failed_trash_is_recorded(session_factory):
    async def publish(*_args):
        return None

    single = FakeDocuments(_scan([_text(LETTER), _text(LETTER)]))
    await batch_split.process(
        "scan-2",
        mode="simplex",
        actor="u1",
        session_factory=session_factory,
        document_client=single,
        publish_event=publish,
    )
    stubborn = FakeDocuments(_scan([_text(LETTER), _blank(), _text(LETTER)]), fail_trash=True)
    await batch_split.process(
        "scan-3",
        mode="simplex",
        actor="u1",
        session_factory=session_factory,
        document_client=stubborn,
        publish_event=publish,
    )
    async with session_factory() as session:
        unchanged = await repository.get_batch_split(session, "scan-2")
        kept = await repository.get_batch_split(session, "scan-3")
    assert unchanged.status == "unchanged" and single.created == [] and single.trashed == []
    assert kept.status == "done" and len(kept.parts) == 2 and kept.disposition == "kept"


async def test_a_passing_outage_lets_the_event_come_again(session_factory):
    """document-service unreachable (e.g. restarting): no lasting failure is
    recorded, the error goes up so NATS redelivers, and the next try splits."""
    import httpx

    async def publish(*_args):
        return None

    class Unreachable(FakeDocuments):
        async def get_version(self, document_id, version_number):
            raise httpx.ConnectError("Temporary failure in name resolution")

    data = _scan([_text(LETTER), _blank(), _text(LETTER)])
    with pytest.raises(httpx.ConnectError):
        await batch_split.process(
            "scan-4",
            mode="simplex",
            actor="u1",
            session_factory=session_factory,
            document_client=Unreachable(data),
            publish_event=publish,
        )
    async with session_factory() as session:
        assert await repository.get_batch_split(session, "scan-4") is None

    working = FakeDocuments(data)
    await batch_split.process(
        "scan-4",
        mode="simplex",
        actor="u1",
        session_factory=session_factory,
        document_client=working,
        publish_event=publish,
    )
    assert len(working.created) == 2
