import json
from urllib.parse import unquote

import httpx


class FormLetterTemplateError(ValueError):
    """rendering-service refused a form-letter template (P102-S5)."""


class RenderingUnavailableError(Exception):
    """rendering-service was unreachable, or returned an error response, for
    an export request (post-roadmap phase 28, ADR 0107)."""


class RenderingClient:
    """HTTP client for the parts of rendering-service's API used by the PDF
    export feature (post-roadmap phase 28, ADR 0107) - document-service
    fetches document content/export history itself and hands them to
    rendering-service, which owns all PDF conversion/merge/bookmark logic
    (see rendering_service/export_pdf.py)."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=90.0)

    async def export_document(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str | None,
        title: str,
        history_position: str,
        history: list[dict],
        x_dms_principal: str,
        annotations: list[dict] | None = None,
        signatures: list[dict] | None = None,
    ) -> bytes:
        files = {"file": (filename, data, content_type or "application/octet-stream")}
        form = {
            "title": title,
            "history_position": history_position,
            "history": json.dumps(history),
        }
        if signatures:
            # P109-S4b (ADR 0293): the Zeichnungsleiste on the export sheet.
            form["signatures"] = json.dumps(
                [
                    {key: s.get(key) for key in (
                        "kind", "outcome", "votum", "closed_by", "closed_at",
                        "signing_basis", "acting_for", "version_number",
                    )}
                    for s in signatures
                ]
            )  # fmt: skip
        if annotations:
            # P102-S3 (ADR 0275 Decision 6): written as native PDF annotations.
            form["annotations"] = json.dumps(annotations)
        try:
            response = await self._client.post(
                "/render/export/document",
                data=form,
                files=files,
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.content

    async def export_folder(
        self, *, entries: list[tuple[str, bytes]], x_dms_principal: str
    ) -> bytes:
        """`entries` are `(title, export_pdf)` pairs, each `export_pdf`
        already the output of `export_document` (Pass A applied) for that
        document. `data` as a dict-of-list rather than a list-of-tuples -
        the latter combined with a list-valued `files` makes httpx build a
        request whose body stream isn't recognized as async-native,
        raising "Attempted to send an sync request with an AsyncClient
        instance" at send time."""
        form = {"titles": [title for title, _ in entries]}
        files = [
            ("files", (f"{index}.pdf", export_pdf, "application/pdf"))
            for index, (_, export_pdf) in enumerate(entries)
        ]
        try:
            response = await self._client.post(
                "/render/export/folder",
                data=form,
                files=files,
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.content

    async def form_letter_fields(
        self, *, data: bytes, filename: str, content_type: str | None, x_dms_principal: str
    ) -> dict:
        """The fields a template reads, or why it can't be used (P102-S5)."""
        try:
            response = await self._client.post(
                "/render/form-letter/fields",
                files={"file": (filename, data, content_type or "application/octet-stream")},
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.json()

    async def render_form_letter(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str | None,
        values: dict,
        output: str,
        x_dms_principal: str,
    ) -> tuple[bytes, list[str]]:
        """One letter (P102-S5): its bytes and the fields without a value. A
        template mistake raises `FormLetterTemplateError` with the reason."""
        try:
            response = await self._client.post(
                "/render/form-letter",
                files={"file": (filename, data, content_type or "application/octet-stream")},
                data={"values": json.dumps(values, default=str), "output": output},
                headers={"X-DMS-Principal": x_dms_principal},
            )
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        if response.status_code == 422:
            raise FormLetterTemplateError(response.json().get("detail") or "Vorlage unbrauchbar")
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        missing = [
            unquote(name)
            for name in response.headers.get("X-Form-Letter-Missing", "").split(",")
            if name
        ]
        return response.content, missing

    async def pdf_page_count(self, *, data: bytes, x_dms_principal: str) -> int:
        """Document redaction (14.2, post-roadmap phase 31 session 4, ADR
        0115) - proxied through document-service so the browser never talks
        to rendering-service (or storage-service) directly, consistent with
        this project's architecture."""
        try:
            response = await self._client.post(
                "/render/pdf-page-count",
                files={"file": ("document.pdf", data, "application/pdf")},
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.json()["page_count"]

    async def pdf_rendition(
        self, *, document_id: str, version_number: int, x_dms_principal: str
    ) -> bytes | None:
        """The ready `pdf_archive` rendition of a version (P102-S2, ADR 0275):
        the PDF form of an image or Office document for annotating. None if
        there is none (yet)."""
        try:
            response = await self._client.get(
                "/renditions",
                params={
                    "document_id": document_id,
                    "version_number": version_number,
                    "status": "ready",
                },
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
            rendition = next(
                (r for r in response.json() if r.get("rendition_type") == "pdf_archive"), None
            )
            if rendition is None:
                return None
            content = await self._client.get(
                f"/renditions/{rendition['id']}/content",
                headers={"X-DMS-Principal": x_dms_principal},
            )
            content.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return content.content

    async def pdf_page_image(self, *, data: bytes, page_number: int, x_dms_principal: str) -> bytes:
        try:
            response = await self._client.post(
                "/render/pdf-page-image",
                data={"page_number": str(page_number)},
                files={"file": ("document.pdf", data, "application/pdf")},
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.content

    async def check_tagged_pdf(
        self, *, data: bytes, x_dms_principal: str
    ) -> tuple[bool, list[str]]:
        """Accessibility pass (14.2, post-roadmap phase 31 session 8) -
        proxies to rendering-service's `/render/pdf-tag-check`. Only ever
        called for an already-PDF source, see `get_document_export_
        accessibility_check` in main.py. Returns (tagged, PDF/UA issues);
        the issues exist since P89-S3 (ADR 0236) - an older rendering-service
        without them yields none."""
        try:
            response = await self._client.post(
                "/render/pdf-tag-check",
                files={"file": ("document.pdf", data, "application/pdf")},
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        body = response.json()
        return bool(body["is_tagged"]), list(body.get("issues", []))

    async def stamp(
        self, *, data: bytes, stamp_type: str, value: str, position: str, x_dms_principal: str
    ) -> bytes:
        """Output stamping (post-roadmap phase 31 session 6, ADR 0117) -
        thin proxy to rendering-service's generic `POST /render/watermark`,
        reused as-is for the export pipeline's optional automatic stamping
        step rather than duplicating stamp logic here."""
        try:
            response = await self._client.post(
                "/render/watermark",
                data={"value": value, "stamp_type": stamp_type, "position": position},
                files={"file": ("document.pdf", data, "application/pdf")},
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.content

    async def redact(self, *, data: bytes, regions: list[dict], x_dms_principal: str) -> bytes:
        try:
            response = await self._client.post(
                "/render/redact",
                data={"regions": json.dumps(regions)},
                files={"file": ("document.pdf", data, "application/pdf")},
                headers={"X-DMS-Principal": x_dms_principal},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise RenderingUnavailableError(str(exc)) from exc
        return response.content

    async def close(self) -> None:
        await self._client.aclose()
