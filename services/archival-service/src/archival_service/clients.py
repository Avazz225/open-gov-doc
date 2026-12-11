import json
from urllib.parse import quote

import httpx
from dms_common import on_behalf_headers


class DocumentClient:
    """Thin HTTP client against document-service (5.6) - document-service
    remains the sole authority for document lifecycle fields; this service
    only calls the internal endpoints provided for that purpose."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=30.0)

    async def list_due_for_archival(self) -> list[dict]:
        response = await self._client.get("/documents/due-for-archival")
        response.raise_for_status()
        return response.json()

    async def get_document(self, document_id: str) -> dict:
        response = await self._client.get(
            f"/documents/{document_id}", headers={"X-DMS-Principal": "archival-service"}
        )
        response.raise_for_status()
        return response.json()

    async def get_document_as(self, document_id: str, principal: str) -> dict:
        """The document as `principal` sees it - document-service checks
        the read permission (P104-S1: who may submit or see a document's
        preservation records)."""
        response = await self._client.get(
            f"/documents/{document_id}", headers={"X-DMS-Principal": principal}
        )
        response.raise_for_status()
        return response.json()

    async def list_derived(self, document_id: str) -> list[dict]:
        """Documents derived from this one (detached signatures among them,
        P104-S2)."""
        response = await self._client.get(
            f"/documents/{document_id}/derived", headers={"X-DMS-Principal": "archival-service"}
        )
        response.raise_for_status()
        return response.json()

    async def note_deletion(self, document_id: str, note: str) -> None:
        """Notes the TR-ESOR middleware's answer on the document's deletion
        register entry (P104-S2, ADR 0279)."""
        response = await self._client.put(
            f"/deletion-register/{document_id}/preservation-note",
            json={"note": note[:1024]},
            headers={"X-DMS-Principal": "archival-service"},
        )
        response.raise_for_status()

    async def create_document(
        self,
        *,
        data: bytes,
        filename: str,
        content_type: str | None,
        title: str,
        created_by: str,
        folder_id: str,
    ) -> dict:
        """XDOMEA import (14.2, Post-Roadmap Phase 31 Session 13b) - same
        multipart shape as `mail_connector.document_client.DocumentClient.
        create_document` (this project's established pattern for creating a
        document from externally-sourced content: document-service's own
        `POST /documents` already runs the mandatory virus scan (10.3), no
        special-cased import path needed)."""
        response = await self._client.post(
            "/documents",
            data={"title": title, "folder_id": folder_id},
            files={"file": (filename, data, content_type or "application/octet-stream")},
            # P85-S4 (ADR 0240): on behalf of the importing user.
            headers=on_behalf_headers("archival-service", created_by),
        )
        response.raise_for_status()
        return response.json()

    async def get_version(self, document_id: str, version_number: int) -> dict:
        response = await self._client.get(
            f"/documents/{document_id}/versions/{version_number}",
            headers={"X-DMS-Principal": "archival-service"},
        )
        response.raise_for_status()
        return response.json()

    async def download_version_content(self, document_id: str, version_number: int) -> bytes:
        response = await self._client.get(
            f"/documents/{document_id}/versions/{version_number}/content",
            headers={"X-DMS-Principal": "archival-service"},
        )
        response.raise_for_status()
        return response.content

    # Aussonderung (P105-S14, ADR 0285) ----------------------------------------

    async def aussonderung(self, method: str, path: str, **kwargs):
        """document-service's `/aussonderung/*` endpoints, as archival-service
        (capability `document.disposal_callback`)."""
        response = await self._client.request(
            method,
            f"/aussonderung/{path}",
            headers={"X-DMS-Principal": "archival-service"},
            timeout=120.0,
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    async def has_active_hold(self, document_id: str) -> bool:
        response = await self._client.get(f"/documents/{document_id}/has-active-hold")
        response.raise_for_status()
        return response.json()["has_active_hold"]

    async def mark_archived(self, document_id: str, *, archive_format: str) -> dict:
        # Post-Roadmap Phase 38 Session 2: these three callbacks now require
        # `X-DMS-Principal` + `document.disposal_callback` (previously fully
        # ungated) - asserts a fixed service identity, granted the
        # capability via a dedicated role (deliberately NOT part of
        # "everyone", see document-service's
        # `_require_disposal_callback_permission`).
        response = await self._client.put(
            f"/documents/{document_id}/archived",
            json={"archive_format": archive_format},
            headers={"X-DMS-Principal": "archival-service"},
        )
        response.raise_for_status()
        return response.json()

    async def mark_dehydrated(self, document_id: str) -> dict:
        response = await self._client.put(
            f"/documents/{document_id}/dehydrated",
            headers={"X-DMS-Principal": "archival-service"},
        )
        response.raise_for_status()
        return response.json()

    async def mark_rehydrated(self, document_id: str) -> dict:
        response = await self._client.put(
            f"/documents/{document_id}/rehydrated",
            headers={"X-DMS-Principal": "archival-service"},
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class RenderingClient:
    """Thin HTTP client against rendering-service - reads the `pdf_archive`
    rendition already produced by the regular rendition pipeline (P7-S3
    extension of `PdfArchiveRenderer`); does not itself trigger a new
    conversion.

    RBAC (Post-Roadmap Phase 19 Session 8, ADR 0073): `GET /renditions`/
    `.../content` have since required `rendering.read` - both calls used
    here run as a pure machine-to-machine call without a human principal,
    the same `system:<Service>` pattern as `CaseClient` below."""

    _SYSTEM_PRINCIPAL_HEADERS = {"X-DMS-Principal": "system:archival-service"}

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=30.0, headers=self._SYSTEM_PRINCIPAL_HEADERS
        )

    async def get_pdf_archive_rendition(
        self, *, document_id: str, version_number: int
    ) -> dict | None:
        response = await self._client.get(
            "/renditions", params={"document_id": document_id, "version_number": version_number}
        )
        response.raise_for_status()
        renditions = response.json()
        return next((r for r in renditions if r["rendition_type"] == "pdf_archive"), None)

    async def download_rendition_content(self, rendition_id: str) -> bytes:
        response = await self._client.get(f"/renditions/{rendition_id}/content")
        response.raise_for_status()
        return response.content

    async def append_signing_strip(
        self, content: bytes, *, title: str, signatures: list[dict]
    ) -> bytes:
        """The Zeichnungsleiste as the last page of an archive copy (P109-S4b)."""
        fields = ("kind", "outcome", "votum", "closed_by", "closed_at", "signing_basis",
                  "acting_for", "version_number")  # fmt: skip
        response = await self._client.post(
            "/render/signing-strip",
            data={
                "title": title,
                "signatures": json.dumps([{k: s.get(k) for k in fields} for s in signatures]),
            },
            files={"file": ("archiv.pdf", content, "application/pdf")},
            timeout=120.0,
        )
        response.raise_for_status()
        return response.content

    async def close(self) -> None:
        await self._client.aclose()


class StorageClient:
    """Thin HTTP client against storage-service - both the regular live
    target (retrieval, `upload`) and the new archive-target endpoints
    (P7-S3)."""

    _SYSTEM_PRINCIPAL_HEADERS = {"X-DMS-Principal": "archival-service"}

    def __init__(self, base_url: str) -> None:
        """Phase 59 Session 2 (ADR 0179): storage-service's object-CRUD
        endpoints now require a known trusted-caller identity - applied via
        default headers so every request automatically carries it (unlike
        `DocumentClient` above, whose per-call headers predate this
        convention)."""
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=60.0, headers=self._SYSTEM_PRINCIPAL_HEADERS
        )

    async def upload(self, key: str, data: bytes, content_type: str) -> None:
        response = await self._client.put(
            f"/objects/{key}", content=data, headers={"Content-Type": content_type}
        )
        response.raise_for_status()

    async def upload_archive_copy(self, key: str, data: bytes, content_type: str) -> None:
        response = await self._client.put(
            f"/objects/{key}/archive-copy", content=data, headers={"Content-Type": content_type}
        )
        response.raise_for_status()

    async def verify_archive_copy(self, key: str) -> list[dict]:
        response = await self._client.get(f"/objects/{key}/archive-copy/verify")
        response.raise_for_status()
        return response.json()

    async def download_archive_copy(self, key: str) -> bytes:
        response = await self._client.get(f"/objects/{key}/archive-copy")
        response.raise_for_status()
        return response.content

    async def download_archive_copy_typed(self, key: str) -> tuple[bytes, str]:
        """The archive copy and its stored content type (P107-S4: a rewrap
        writes it back under the same type)."""
        response = await self._client.get(f"/objects/{key}/archive-copy")
        response.raise_for_status()
        return response.content, response.headers.get("content-type", "application/octet-stream")

    async def delete_live_copies(self, key: str) -> None:
        response = await self._client.delete(f"/objects/{key}/live-copies")
        response.raise_for_status()

    async def close(self) -> None:
        await self._client.aclose()


class ObjectTypeClient:
    """Thin HTTP client against object-type-service - only for looking up
    `archive_encryption_enabled` per object type."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def released_aktenplan_unit(self, unit_id: str) -> dict | None:
        """A unit of the released Aktenplan (P109-S6), `None` if it has none."""
        response = await self._client.get(f"/aktenplan/released/units/{unit_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def get_object_type(self, object_type_id: int) -> dict:
        response = await self._client.get(f"/object-types/{object_type_id}")
        response.raise_for_status()
        return response.json()

    async def value_list_labels(self, name: str) -> dict[str, str]:
        """Key → label of a value list (all entries); empty when it doesn't
        exist. For paper items' locations (P108-S6b)."""
        response = await self._client.get(f"/value-lists/{quote(name, safe='')}")
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        return {e["key"]: e["label"] or e["key"] for e in response.json()["entries"]}

    async def close(self) -> None:
        await self._client.aclose()


class CaseClient:
    """Thin HTTP client against case-service (5.6, since P7-S3b) - for the
    XDOMEA records disposal of circulation folders. case-service remains
    the sole authority for case lifecycle fields, the same principle as
    `DocumentClient` toward document-service.

    RBAC (Post-Roadmap Phase 19 Session 5, ADR 0070): since this session,
    case-service checks `case.read`/`case.write` and requires an
    `X-DMS-Principal` header for that. The read calls here (`get_case`,
    `list_document_references`, `get_archival_config`) run as a pure
    machine-to-machine call without a human principal - a synthetic
    identifier following the same "system:<Service>" pattern used elsewhere
    in the project (e.g. `actor="system:archival-service"` on published
    events). `list_due_for_archival`/`mark_archived` deliberately remain
    without the header - case-service leaves exactly these two endpoints
    ungated, unchanged (see the docstrings there)."""

    _SYSTEM_PRINCIPAL_HEADERS = {"X-DMS-Principal": "system:archival-service"}

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=30.0)

    async def list_due_for_archival(self) -> list[dict]:
        response = await self._client.get("/cases/due-for-archival")
        response.raise_for_status()
        return response.json()

    async def get_case(self, case_id: str) -> dict:
        response = await self._client.get(
            f"/cases/{case_id}", headers=self._SYSTEM_PRINCIPAL_HEADERS
        )
        response.raise_for_status()
        return response.json()

    async def list_document_references(self, case_id: str) -> list[dict]:
        response = await self._client.get(
            f"/cases/{case_id}/documents", headers=self._SYSTEM_PRINCIPAL_HEADERS
        )
        response.raise_for_status()
        return response.json()

    async def mark_archived(self, case_id: str) -> dict:
        response = await self._client.put(f"/cases/{case_id}/archived")
        response.raise_for_status()
        return response.json()

    # Destruction (P89-S2, ADR 0235) ------------------------------------------

    async def list_due_for_destruction(self) -> list[dict]:
        """Ungated in case-service, like `due-for-archival`."""
        response = await self._client.get("/cases/due-for-destruction")
        response.raise_for_status()
        return response.json()

    async def destroy_case(self, case_id: str) -> httpx.Response:
        """Gated by `document.disposal_callback`, which the `archival-service`
        principal holds (role `archival-service-callback`) - the same identity
        as the document disposal callbacks. Returns the raw response: the
        pipeline tells a quarantine refusal (409) from a technical failure."""
        return await self._client.post(
            f"/cases/{case_id}/destroy", headers={"X-DMS-Principal": "archival-service"}
        )

    async def find_case(self, case_id: str) -> dict | None:
        """`get_case`, with a fully deleted case as `None` instead of an error."""
        response = await self._client.get(
            f"/cases/{case_id}", headers=self._SYSTEM_PRINCIPAL_HEADERS
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def create_case(
        self, *, name: str, process_definition_id: int, created_by: str, attributes: dict
    ) -> dict:
        """XDOMEA import (14.2, Post-Roadmap Phase 31 Session 13b) - creating
        a NEW case always starts a real BPMN process instance
        (case-service's own `POST /cases` requirement, `process_definition_id`
        mandatory) - there is no XDOMEA-derivable value for this, the
        importer supplies it explicitly (user-chosen scope decision, see
        ADR 0128 "Decision")."""
        response = await self._client.post(
            "/cases",
            json={
                "name": name,
                "process_definition_id": process_definition_id,
                "attributes": attributes,
            },
            # P85-S4 (ADR 0240): on behalf of the importing user.
            headers=on_behalf_headers("archival-service", created_by),
        )
        response.raise_for_status()
        return response.json()

    async def add_document_reference(
        self, case_id: str, *, document_id: str, added_by: str
    ) -> None:
        """Same shape as `mail_connector.case_client.CaseClient.
        add_document_reference` - the established pattern for attaching an
        externally-sourced document to an EXISTING case."""
        response = await self._client.post(
            f"/cases/{case_id}/documents",
            json={"document_id": document_id},
            # P85-S5 (ADR 0240): on behalf of the importing user.
            headers=on_behalf_headers("archival-service", added_by),
        )
        response.raise_for_status()

    async def get_archival_config(self) -> dict:
        response = await self._client.get(
            "/case-archival-config", headers=self._SYSTEM_PRINCIPAL_HEADERS
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class SignatureClient:
    """Thin HTTP client against signature-service (P104-S2, ADR 0279): the
    signatures and validation reports that go into a TR-ESOR package's
    credentials section. signature-service checks `document.read` for
    `system:archival-service`; a document the service may not read (a
    teamspace) is packaged without them, which `service.py` notes."""

    _SYSTEM_PRINCIPAL_HEADERS = {"X-DMS-Principal": "system:archival-service"}

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=30.0, headers=self._SYSTEM_PRINCIPAL_HEADERS
        )

    async def list_signatures(self, document_id: str) -> list[dict]:
        response = await self._client.get("/signatures", params={"document_id": document_id})
        response.raise_for_status()
        return response.json()

    async def incoming_validations(self, document_id: str, version_number: int) -> list[dict]:
        response = await self._client.get(
            "/incoming-signatures",
            params={"document_id": document_id, "version_number": version_number},
        )
        response.raise_for_status()
        return response.json().get("validations") or []

    async def validation_report(self, run_id: str) -> bytes:
        response = await self._client.get(f"/incoming-signatures/reports/{run_id}")
        response.raise_for_status()
        return response.content

    async def close(self) -> None:
        await self._client.aclose()


class FolderClient:
    """folder-service's `/aussonderung/*` endpoints (P105-S14, ADR 0285), as
    archival-service (capability `document.disposal_callback`). folder-service
    stays the authority for folders; this service only offers and, after the
    archive's answer, asks it to delete."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=60.0)

    async def aussonderung(self, method: str, path: str, **kwargs):
        response = await self._client.request(
            method,
            f"/aussonderung/{path}",
            headers={"X-DMS-Principal": "archival-service"},
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class ContactClient:
    """contact-service's internal links endpoint (P108-S5b, ADR 0292): the
    contacts linked to the handed-over records, as archival-service."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=30.0, headers={"X-DMS-Principal": "archival-service"}
        )

    async def linked(self, target_kind: str, target_ids: list[str]) -> dict[str, list[dict]]:
        if not target_ids:
            return {}
        response = await self._client.post(
            "/internal/links/contacts",
            json={"target_kind": target_kind, "target_ids": target_ids},
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class WorkflowClient:
    """workflow-service: the circulation steps that saw a document, for the
    Zeichnungsleiste page of its archive copy (P109-S4b, ADR 0293). Called
    as the service itself."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=15.0, headers={"X-DMS-Principal": "archival-service"}
        )

    async def route_signatures(self, document_id: str) -> list[dict]:
        response = await self._client.get("/route-signatures", params={"document_id": document_id})
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
