import json
import os
import uuid
from io import BytesIO

import httpx
from fastapi.testclient import TestClient
from pypdf import PdfReader
from rendering_service import repository
from rendering_service.main import app
from reportlab.pdfgen import canvas

PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")


def _ensure_document_resource(document_id: str) -> None:
    """Phase 50 Session 3: `/renditions/*` now checks `document.read`/
    `.write` against `document_id`'s own `ResourceNode` (see
    `_require_rendition_document_permission`) - a document created for real
    via `document-service` already has one (ADR 0154), but several tests
    here deliberately use a synthetic `document_id` (direct DB fixture via
    `repository.record_failure`, no real document-service round trip - see
    the docstring on the "gone" document test below for why). Creates a
    bare node under `root` with default `inherit=True`, matching a real,
    non-isolated document's default shape exactly - `POST /resources` is
    idempotent and ungated (same endpoint `case-service`/`document-service`
    themselves call on creation)."""
    response = httpx.post(
        f"{PERMISSION_SERVICE_URL}/resources",
        json={"resource_id": document_id, "parent_id": "root", "resource_type": "document"},
        timeout=10.0,
    )
    response.raise_for_status()


def _real_pdf(pages: int = 2) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(200, 200))
    for i in range(pages):
        c.drawString(10, 100, f"Seite {i + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def test_healthz():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "rendering-service"


def test_list_renditions_empty_for_a_document_with_no_renditions():
    document_id = f"doc-{uuid.uuid4().hex[:8]}"
    _ensure_document_resource(document_id)
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.get("/renditions", params={"document_id": document_id})
    assert response.status_code == 200
    assert response.json() == []


def test_list_renditions_returns_403_for_a_document_without_a_resource_node():
    """Phase 50 Session 3: a `document_id` with no `ResourceNode` at all
    (never created, or already purged) now fails closed instead of silently
    returning an empty list - proves the new per-document check actually
    denies rather than merely being present but toothless."""
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.get("/renditions", params={"document_id": "unbekannt"})
    assert response.status_code == 403


def test_a_service_reads_renditions_as_itself():
    """P105-S35: integration-service sends a PDF rendition after checking the
    user's read right itself - a service reading as itself is trusted, as in
    document-service; a person without a right on the document is not."""
    with TestClient(app) as client:
        service = client.get(
            "/renditions",
            params={"document_id": "no-resource-node-doc"},
            headers={"X-DMS-Principal": "integration-service"},
        )
        person = client.get(
            "/renditions",
            params={"document_id": "no-resource-node-doc"},
            headers={"X-DMS-Principal": "rendering-service-tests"},
        )
    assert service.status_code == 200 and service.json() == []
    assert person.status_code == 403


def test_list_renditions_without_document_id_is_accepted():
    """Post-Roadmap Phase 20 Session 7: `document_id` ist jetzt optional -
    zuvor lieferte ein Aufruf ohne ihn `422` (Pflichtparameter)."""
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.get("/renditions", params={"status": "failed_permanent"})
    assert response.status_code == 200


def test_get_rendition_404():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.get("/renditions/unbekannt:1:thumbnail")
    assert response.status_code == 404


def test_download_rendition_content_404():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.get("/renditions/unbekannt:1:thumbnail/content")
    assert response.status_code == 404


def test_retry_returns_404_for_unknown_rendition():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post("/renditions/unbekannt:1:thumbnail/retry")
    assert response.status_code == 404


async def test_retry_returns_409_for_a_still_retryable_rendition(session):
    document_id = f"doc-{uuid.uuid4().hex[:8]}"
    _ensure_document_resource(document_id)
    await repository.record_failure(
        session,
        document_id=document_id,
        version_number=1,
        rendition_type="pdf_archive",
        source_filename="a.pdf",
        source_content_type="application/pdf",
        error="e",
        max_attempts=5,
    )
    await session.commit()

    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(f"/renditions/{document_id}:1:pdf_archive/retry")

    assert response.status_code == 409


async def test_retry_for_a_permanently_missing_document_resets_attempts_but_stays_failed_permanent(
    session,
):
    """Post-Roadmap Phase 20 Session 4 (ADR 0080): der Endpunkt setzt
    `attempts` IMMER zuerst zurück (`repository.reset_for_retry`), bevor er
    `retry_rendition` erneut aufruft - sonst würde `record_failure` von der
    bereits erschöpften `attempts`-Zahl weiterzählen und eine
    `failed_permanent`-Rendition könnte nie wieder herauskommen (bei der
    Live-Verifikation dieser Session als echter Bug in ocr-service gefunden
    und hier vorsorglich gleich mitbehoben). Ein `document_id`, das gar
    nicht (mehr) existiert, lässt `retry_rendition` danach still mit
    `DocumentNotFoundError` abbrechen - `status` bleibt deshalb bei
    `failed_permanent` stehen, aber `attempts` ist bereits zurückgesetzt.
    Bewusst kein Test mit einem echten hochgeladenen Dokument: dessen
    `document.created`-Event würde vom in `TestClient(app)` startenden
    echten NATS-Konsumenten unabhängig verarbeitet und mit diesem Testaufruf
    um die `attempts`-Buchführung konkurrieren (nicht deterministisch)."""
    document_id = f"gone-{uuid.uuid4().hex[:8]}"
    _ensure_document_resource(document_id)
    await repository.record_failure(
        session,
        document_id=document_id,
        version_number=1,
        rendition_type="pdf_archive",
        source_filename="a.pdf",
        source_content_type="application/pdf",
        error="e",
        max_attempts=1,
    )
    await session.commit()

    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(f"/renditions/{document_id}:1:pdf_archive/retry")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed_permanent"
    assert body["attempts"] == 0
    assert body["error_message"] is None


async def test_isolating_a_document_blocks_its_renditions_until_explicitly_granted(session):
    """Phase 50 Session 3, the actual point of this session: a document's
    own `ResourceNode` (ADR 0144/0154) lets a role be assigned scoped to
    just THAT document - proven the same way `document-service`'s own
    `test_per_document_rbac.py` proves it for documents themselves, applied
    here to that document's renditions instead. Before this session, NONE
    of this mattered - every rendition was reachable via the coarse,
    default-open `rendering.read`/`.write` on root regardless of whether the
    underlying document itself had been isolated."""
    document_id = f"doc-{uuid.uuid4().hex[:8]}"
    _ensure_document_resource(document_id)
    rendition = await repository.record_failure(
        session,
        document_id=document_id,
        version_number=1,
        rendition_type="pdf_archive",
        source_filename="a.pdf",
        source_content_type="application/pdf",
        error="e",
        max_attempts=5,
    )
    await session.commit()

    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as pc:
        patch_response = await pc.patch(f"/resources/{document_id}", json={"inherit": False})
        patch_response.raise_for_status()

    scoped_principal = "rendering-service-tests-scoped-reader"
    with TestClient(app, headers={"X-DMS-Principal": scoped_principal}) as client:
        denied_get = client.get(f"/renditions/{rendition.id}")
        assert denied_get.status_code == 403
        denied_list = client.get("/renditions", params={"document_id": document_id})
        assert denied_list.status_code == 403
        denied_retry = client.post(f"/renditions/{rendition.id}/retry")
        assert denied_retry.status_code == 403

    async with httpx.AsyncClient(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as pc:
        role_response = await pc.post(
            "/roles",
            json={"name": f"document-reader-{document_id}", "permissions": ["document.read"]},
            headers={"X-DMS-Principal": "rendering-service-test-role-admin"},
        )
        role_response.raise_for_status()
        role = role_response.json()["role"]
        assignment_response = await pc.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": scoped_principal,
                "role_id": role["id"],
                "resource_id": document_id,
            },
        )
    assignment_response.raise_for_status()
    assert assignment_response.json()["status"] == "created"

    with TestClient(app, headers={"X-DMS-Principal": scoped_principal}) as client:
        now_allowed_get = client.get(f"/renditions/{rendition.id}")
        assert now_allowed_get.status_code == 200
        now_allowed_list = client.get("/renditions", params={"document_id": document_id})
        assert now_allowed_list.status_code == 200


def test_render_watermark_returns_stamped_pdf():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "VERTRAULICH"},
            files={"file": ("akte.pdf", _real_pdf(pages=2), "application/pdf")},
        )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 2


def test_render_watermark_rejects_garbage():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "VERTRAULICH"},
            files={"file": ("kaputt.pdf", b"kein pdf", "application/pdf")},
        )
    assert response.status_code == 400


def test_render_watermark_qr_at_corner_position():
    """Post-Roadmap Phase 31 Session 6 (ADR 0117): stamp_type=qr/barcode
    positioned at a page corner, not the text-only diagonal default."""
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "DOC-123", "stamp_type": "qr", "position": "bottom-right"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 200
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 1


def test_render_watermark_barcode_at_corner_position():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "DOC-123", "stamp_type": "barcode", "position": "top-left"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 200
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 1


def test_render_watermark_rejects_unknown_stamp_type():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "x", "stamp_type": "hologram"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 422


def test_render_watermark_rejects_unknown_position():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "x", "position": "middle"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 422


def test_render_watermark_rejects_diagonal_center_for_qr():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/watermark",
            data={"value": "DOC-123", "stamp_type": "qr", "position": "diagonal-center"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 422


def test_render_convert_to_pdf_passes_through_an_already_pdf_file():
    """Post-Roadmap Phase 28 (ADR 0107): the export feature's on-demand
    conversion endpoint, reusing PdfArchiveRenderer's dispatch."""
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/convert-to-pdf",
            files={"file": ("akte.pdf", _real_pdf(pages=2), "application/pdf")},
        )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 2


def test_render_convert_to_pdf_converts_a_text_file():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/convert-to-pdf",
            files={"file": ("notiz.txt", b"Hello world", "text/plain")},
        )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")


def test_render_convert_to_pdf_rejects_unsupported_format():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/convert-to-pdf",
            files={"file": ("archiv.zip", b"PK\x03\x04", "application/zip")},
        )
    assert response.status_code == 422


# --- Document redaction (14.2, post-roadmap phase 31 session 4, ADR 0115) --


def test_render_pdf_page_count():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/pdf-page-count",
            files={"file": ("akte.pdf", _real_pdf(pages=3), "application/pdf")},
        )
    assert response.status_code == 200
    assert response.json() == {"page_count": 3}


def test_render_pdf_page_image_returns_png():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/pdf-page-image",
            data={"page_number": "1"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")


# --- Accessibility pass (14.2, post-roadmap phase 31 session 8) ----------


def test_render_pdf_tag_check_untagged():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/pdf-tag-check",
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 200
    assert response.json() == {"is_tagged": False, "issues": []}


def test_render_pdf_tag_check_rejects_garbage_as_untagged_not_error():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/pdf-tag-check",
            files={"file": ("kaputt.pdf", b"kein pdf", "application/pdf")},
        )
    assert response.status_code == 200
    assert response.json() == {"is_tagged": False, "issues": []}


def test_render_pdf_tag_check_reports_pdf_ua_issues_of_a_tagged_pdf():
    """P89-S3 (ADR 0236 item 1): a structure tree alone isn't enough."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DictionaryObject, NameObject

    writer = PdfWriter(clone_from=PdfReader(BytesIO(_real_pdf(pages=1))))
    writer._root_object[NameObject("/StructTreeRoot")] = writer._add_object(DictionaryObject())
    out = BytesIO()
    writer.write(out)
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/pdf-tag-check",
            files={"file": ("akte.pdf", out.getvalue(), "application/pdf")},
        )
    assert response.json() == {"is_tagged": True, "issues": ["not_marked", "no_lang"]}


def test_render_pdf_page_image_rejects_out_of_range_page():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/pdf-page-image",
            data={"page_number": "99"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 422


def test_render_redact_returns_pdf_with_content_removed():
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(200, 200))
    c.drawString(10, 10, "GEHEIM")
    c.showPage()
    c.save()
    source = buf.getvalue()

    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/redact",
            data={
                "regions": json.dumps(
                    [{"page_number": 1, "x": 0.0, "y": 0.8, "width": 1.0, "height": 0.2}]
                )
            },
            files={"file": ("akte.pdf", source, "application/pdf")},
        )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    reader = PdfReader(BytesIO(response.content))
    assert "GEHEIM" not in reader.pages[0].extract_text()


def test_render_redact_rejects_empty_regions():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/redact",
            data={"regions": "[]"},
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 400


def test_render_redact_rejects_out_of_range_page():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/redact",
            data={
                "regions": json.dumps(
                    [{"page_number": 5, "x": 0.0, "y": 0.0, "width": 1.0, "height": 0.2}]
                )
            },
            files={"file": ("akte.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 422


def test_render_export_document_merges_document_and_history():
    """Post-Roadmap Phase 28 (ADR 0107)."""
    history = json.dumps(
        [{"happened_at": "2026-01-02T00:00:00Z", "actor": "alice", "action": "exported"}]
    )
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/export/document",
            data={"title": "Contract.pdf", "history_position": "after", "history": history},
            files={"file": ("contract.pdf", _real_pdf(pages=2), "application/pdf")},
        )
    assert response.status_code == 200
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 3  # 2 document pages + 1 history page
    assert "alice" in reader.pages[2].extract_text()
    assert "Seite 1 von 3" in reader.pages[0].extract_text()


_SIGNATURES = json.dumps(
    [
        {"kind": "mitzeichnen", "outcome": "mitgezeichnet_mit_anmerkung", "votum": "Frist prüfen",
         "closed_by": "bea", "closed_at": "2026-12-01T09:00:00Z", "version_number": 2},
        {"kind": "schlusszeichnen", "outcome": "gezeichnet", "closed_by": "dora",
         "closed_at": "2026-12-02T09:00:00Z", "signing_basis": "i.V.", "acting_for": "alice",
         "version_number": 3},
    ]
)  # fmt: skip


def test_render_export_document_adds_the_signing_strip():
    """P109-S4b (ADR 0293): the circulations that saw the document, on its
    export sheet."""
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/export/document",
            data={
                "title": "Vermerk.pdf",
                "history_position": "after",
                "history": "[]",
                "signatures": _SIGNATURES,
            },  # fmt: skip
            files={"file": ("vermerk.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 200
    reader = PdfReader(BytesIO(response.content))
    sheet = " ".join(page.extract_text() for page in reader.pages[1:])
    assert "Zeichnungsleiste" in sheet
    assert "i.V. für alice" in sheet and "Frist prüfen" in sheet and "Version 3" in sheet


def test_render_signing_strip_appends_a_page_or_returns_the_pdf():
    original = _real_pdf(pages=2)
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/signing-strip",
            data={"title": "Vermerk", "signatures": _SIGNATURES},
            files={"file": ("vermerk.pdf", original, "application/pdf")},
        )
        unchanged = client.post(
            "/render/signing-strip",
            data={"title": "Vermerk", "signatures": "[]"},
            files={"file": ("vermerk.pdf", original, "application/pdf")},
        )
        invalid = client.post(
            "/render/signing-strip",
            data={"title": "Vermerk", "signatures": '[{"outcome": "gezeichnet"}]'},
            files={"file": ("vermerk.pdf", original, "application/pdf")},
        )
    assert response.status_code == 200
    reader = PdfReader(BytesIO(response.content))
    assert len(reader.pages) == 3
    last = reader.pages[2].extract_text()
    assert "Zeichnungsleiste: Vermerk" in last and "Schlusszeichnung" in last
    assert "Seite" not in last  # no page footer on an archive copy
    assert unchanged.content == original
    assert invalid.status_code == 422


def test_render_export_document_rejects_invalid_history_position():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/export/document",
            data={"title": "Contract.pdf", "history_position": "sideways", "history": "[]"},
            files={"file": ("contract.pdf", _real_pdf(pages=1), "application/pdf")},
        )
    assert response.status_code == 422


def test_render_export_folder_combines_documents_with_toc_and_bookmarks():
    """Post-Roadmap Phase 28 (ADR 0107)."""
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        doc_a = client.post(
            "/render/export/document",
            data={"title": "A.pdf", "history_position": "after", "history": "[]"},
            files={"file": ("a.pdf", _real_pdf(pages=1), "application/pdf")},
        ).content
        doc_b = client.post(
            "/render/export/document",
            data={"title": "B.pdf", "history_position": "after", "history": "[]"},
            files={"file": ("b.pdf", _real_pdf(pages=1), "application/pdf")},
        ).content

        response = client.post(
            "/render/export/folder",
            data={"titles": ["A.pdf", "B.pdf"]},
            files=[
                ("files", ("a.pdf", doc_a, "application/pdf")),
                ("files", ("b.pdf", doc_b, "application/pdf")),
            ],
        )
    assert response.status_code == 200
    reader = PdfReader(BytesIO(response.content))
    # 1 TOC page + (1 doc + 1 history) for A + (1 doc + 1 history) for B.
    assert len(reader.pages) == 5
    assert len(reader.outline) == 2


def test_render_export_folder_rejects_mismatched_titles_and_files():
    with TestClient(app, headers={"X-DMS-Principal": "rendering-service-tests"}) as client:
        response = client.post(
            "/render/export/folder",
            data={"titles": ["A.pdf", "B.pdf"]},
            files=[("files", ("a.pdf", _real_pdf(pages=1), "application/pdf"))],
        )
    assert response.status_code == 422
