"""`dms batch-scan …` (P103-S2b, ADR 0281)."""

import httpx
from dms_cli.main import app

SPLIT = {
    "document_id": "scan-1",
    "mode": "duplex",
    "status": "done",
    "page_count": 9,
    "parts": [
        {"document_id": "p1", "title": "Stapel – Teil 1", "pages": [1, 3]},
        {"document_id": "p2", "title": "Stapel – Teil 2", "pages": [7, 8, 9]},
    ],
    "separators": [5],
    "blank_pages": [2, 4, 6],
    "disposition": "trashed",
    "error": None,
    "created_at": "2026-11-30T10:00:00Z",
    "updated_at": "2026-11-30T10:00:05Z",
}


def test_upload_waits_for_the_split_and_the_sheet_is_saved(
    cli_home, runner, logged_in, mock_transport_factory, tmp_path
):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path == "/api/document-service/documents":
            return httpx.Response(201, json={"id": "scan-1", "title": "Stapel"})
        if path == "/api/ocr-service/batch-splits/scan-1":
            return httpx.Response(200, json=SPLIT)
        if path == "/api/rendering-service/render/separator-sheet":
            return httpx.Response(200, content=b"%PDF-1.4 sheet")
        return httpx.Response(404, json={"detail": path})

    mock_transport_factory(handler)
    scan = tmp_path / "Stapel.pdf"
    scan.write_bytes(b"%PDF-1.4")

    result = runner.invoke(
        app, ["batch-scan", "upload", str(scan), "--folder", "f-1", "--mode", "duplex"]
    )
    assert result.exit_code == 0, result.output
    body = seen[0].content
    assert b'name="batch_split"' in body and b"duplex" in body and b'name="folder_id"' in body
    assert "In 2 Dokumente getrennt (9 Seiten" in result.output
    assert "Stapel – Teil 2  (Seiten 7, 8, 9)" in result.output

    assert (
        runner.invoke(
            app, ["batch-scan", "upload", str(scan), "--folder", "f", "--mode", "x"]
        ).exit_code
        != 0
    )

    out = tmp_path / "trennblatt.pdf"
    saved = runner.invoke(app, ["batch-scan", "separator-sheet", "-o", str(out)])
    assert saved.exit_code == 0 and out.read_bytes() == b"%PDF-1.4 sheet"
