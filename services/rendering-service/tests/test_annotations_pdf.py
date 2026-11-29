"""Annotations in a PDF export (P102-S3, ADR 0275 Decision 6): native PDF
annotations with author, date and text, replies as a reply chain, placed by
percent of the page as displayed - and kept through history pages, footer and
the folder export."""

import json

import fitz
from fastapi.testclient import TestClient
from rendering_service.annotations_pdf import add_annotations
from rendering_service.main import app


def _pdf(pages: int = 2, rotate: int = 0) -> bytes:
    with fitz.open() as doc:
        for number in range(pages):
            page = doc.new_page(width=200, height=400)
            page.insert_text((20, 50), f"Seite {number + 1}")
            if rotate:
                page.set_rotation(rotate)
        return doc.tobytes()


ENTRIES = [
    {
        "page": 1,
        "kind": "highlight",
        "rects": [{"x": 10, "y": 10, "w": 30, "h": 5}],
        "body": "Frist?",
        "color": "green",
        "author": "Anna",
        "created_at": "2026-11-29T10:00:00+00:00",
        "resolved": False,
        "replies": [
            {"author": "Ben", "body": "Freitag", "created_at": "2026-11-29T11:00:00+00:00"}
        ],
    },
    {
        "page": 2,
        "kind": "area",
        "rects": [{"x": 50, "y": 50, "w": 25, "h": 25}],
        "body": "",
        "color": None,
        "author": "Anna",
        "created_at": None,
        "resolved": True,
        "replies": [],
    },
    {
        "page": 2,
        "kind": "note",
        "rects": [{"x": 5, "y": 90, "w": 2, "h": 2}],
        "body": "Unterschrift fehlt",
        "author": "Ben",
        "created_at": "2026-11-29T12:00:00+00:00",
        "replies": [],
    },
    {"page": 9, "kind": "note", "rects": [{"x": 1, "y": 1, "w": 1, "h": 1}], "body": "weg"},
]


def _annots(data: bytes) -> list[list[tuple]]:
    with fitz.open(stream=data, filetype="pdf") as doc:
        return [
            [
                (a.type[1], a.info["title"], a.info["content"], a.rect, a.irt_xref, a.xref)
                for a in page.annots()
            ]
            for page in doc
        ]


def test_annotations_become_native_pdf_annotations():
    result = _annots(add_annotations(_pdf(), ENTRIES))
    first, second = result
    highlight, reply = first
    assert highlight[:3] == ("Highlight", "Anna", "Frist?")
    # x 10-40 %, y 10-15 % of 200 x 400: centred on (50, 50); a highlight's
    # rectangle carries some padding around its quads.
    center = (highlight[3].tl + highlight[3].br) / 2
    assert abs(center.x - 50) < 1 and abs(center.y - 50) < 1
    assert reply[:3] == ("Text", "Ben", "Freitag") and reply[4] == highlight[5]
    assert reply[3].x0 > 170  # in the right margin, not over the marked text
    area, note = second
    assert area[0] == "Square" and area[2] == "(erledigt)"
    assert abs(area[3].x0 - 100) < 2 and abs(area[3].y0 - 200) < 2
    assert note[:3] == ("Text", "Ben", "Unterschrift fehlt")
    # The page content is unchanged: same text, nothing burnt in.
    with fitz.open(stream=add_annotations(_pdf(), ENTRIES), filetype="pdf") as doc:
        assert doc[0].get_text().strip() == "Seite 1"


def test_a_rotated_page_keeps_the_place_as_displayed():
    """Percent of the displayed page: on a page rotated by 90 degrees the
    displayed top left is the unrotated bottom left."""
    data = add_annotations(_pdf(pages=1, rotate=90), [ENTRIES[1] | {"page": 1}])
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[0]
        annot = next(page.annots())
        shown = annot.rect * page.rotation_matrix
        assert abs(shown.x0 - 200) < 2 and abs(shown.y0 - 100) < 2  # 50 % of 400 x 200
        assert abs(shown.x1 - 300) < 2 and abs(shown.y1 - 150) < 2


def test_without_annotations_the_pdf_is_returned_as_is():
    data = _pdf()
    assert add_annotations(data, []) is data


def test_the_export_keeps_them_through_history_footer_and_folder_export():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        exported = client.post(
            "/render/export/document",
            data={
                "title": "Akte.pdf",
                "history_position": "before",
                "history": "[]",
                "annotations": json.dumps(ENTRIES),
            },
            files={"file": ("akte.pdf", _pdf(), "application/pdf")},
        )
        assert exported.status_code == 200, exported.text
        pages = _annots(exported.content)
        # history first: the document's pages moved back by one
        assert [len(p) for p in pages] == [0, 2, 2]
        assert pages[1][0][1] == "Anna"

        folder = client.post(
            "/render/export/folder",
            data={"titles": ["Akte.pdf"]},
            files=[("files", ("a.pdf", exported.content, "application/pdf"))],
        )
        assert folder.status_code == 200
        assert sum(len(p) for p in _annots(folder.content)) == 4

        bad = client.post(
            "/render/export/document",
            data={"title": "x", "history_position": "after", "annotations": "{}"},
            files={"file": ("akte.pdf", _pdf(), "application/pdf")},
        )
        assert bad.status_code == 422
