"""„An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6): sending
documents to a Fachverfahren's hand-over target.

A user picks documents (one, a folder's or a case's), a target and what goes
along (original, PDF, metadata). The request is checked here with the user's
own rights - read on the folder or case and on each document, the
capability `integration.handover` and, if the target names roles, one of
them. Files are then read as this service (a trusted reader) and sent by the
target's transport:

- `http`: one multipart POST - a `metadata` JSON part and one part per file
  - signed like webhooks (Standard Webhooks over the whole body). A 2xx is
  `sent`; a JSON answer `{"status": "acknowledged", "reference": "..."}`
  makes it `acknowledged`.
- `folder`: a directory `<transfer id>/` below the target's exchange path,
  with the files and `manifest.json`, written under a temporary name and
  renamed when complete, so a watcher never sees half a hand-over.

- `xdomea` (P105-S37): an xdomea 4.0.0 Abgabe (`Abgabe.Abgabe.0401`) as a
  ZIP - `abgabe.xml` and the files under `dokumente/` - written as
  `<transfer id>.zip` into the target's exchange folder. FVDaten has no
  message from the DMS to a Fachverfahren (its messages ask the DMS to act),
  so the standard's hand-over message is the Abgabe, built like
  archival-service's export.

A further transport adds a name to `TRANSPORT_NAMES` and a branch in
`HandoverService._send`."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dms_common import outbound

from integration_service import signing

logger = logging.getLogger(__name__)

SELF = "integration-service"
CAPABILITY = "integration.handover"
TRANSPORT_NAMES = ("http", "folder", "xdomea")
ID_BATCH = 200


class HandoverError(Exception):
    """Refused before anything is sent; the message is for the user."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class FilePart:
    document_id: str
    kind: str  # original | pdf
    name: str
    content_type: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


@dataclass
class SendResult:
    status: str  # sent | acknowledged | failed
    error: str | None = None
    response_status: int | None = None
    acknowledgement: str | None = None


@dataclass
class Collected:
    files: list[FilePart] = field(default_factory=list)
    missing: list[dict] = field(default_factory=list)


def safe_name(name: str, fallback: str) -> str:
    """A file name without directories or control characters."""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return name[:200] or fallback


def safe_relative(path: str) -> str:
    """An exchange path below the root: relative, no `..`, no empty parts."""
    parts = [p for p in path.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or path.startswith(("/", "\\")) or ".." in parts or re.search(r"^[A-Za-z]:", path):
        raise HandoverError("Austauschpfad muss relativ sein und darf kein '..' enthalten")
    return "/".join(parts)


class Sources:
    """The services a hand-over reads from, as this service."""

    def __init__(
        self,
        *,
        document_service_base_url: str,
        folder_service_base_url: str,
        case_service_base_url: str,
        rendering_service_base_url: str,
        timeout: float = 120.0,
    ) -> None:
        self.documents = httpx.AsyncClient(base_url=document_service_base_url, timeout=timeout)
        self.folders = httpx.AsyncClient(base_url=folder_service_base_url, timeout=30.0)
        self.cases = httpx.AsyncClient(base_url=case_service_base_url, timeout=30.0)
        self.renderings = httpx.AsyncClient(base_url=rendering_service_base_url, timeout=timeout)
        self.headers = {"X-DMS-Principal": SELF}

    async def close(self) -> None:
        for client in (self.documents, self.folders, self.cases, self.renderings):
            await client.aclose()

    async def _scan(self, client: httpx.AsyncClient, tree: dict, limit: int) -> list[dict]:
        response = await client.post(
            "/odata/scan", json={"filter": tree, "limit": limit}, headers=self.headers
        )
        response.raise_for_status()
        return response.json()["rows"]

    @staticmethod
    def _eq(key: str, value: str) -> dict:
        return {
            "op": "eq",
            "args": [{"ref": key, "type": "string"}, {"lit": value, "type": "string"}],
        }

    async def folder(self, folder_id: str) -> dict | None:
        rows = await self._scan(self.folders, self._eq("id", folder_id), 1)
        return rows[0] if rows else None

    async def case(self, case_id: str) -> dict | None:
        rows = await self._scan(self.cases, self._eq("id", case_id), 1)
        return rows[0] if rows else None

    async def documents_by_ids(self, ids: list[str]) -> list[dict]:
        found: list[dict] = []
        for start in range(0, len(ids), ID_BATCH):
            batch = ids[start : start + ID_BATCH]
            tree = {
                "op": "in",
                "args": [
                    {"ref": "id", "type": "string"},
                    [{"lit": i, "type": "string"} for i in batch],
                ],
            }
            found += await self._scan(self.documents, tree, len(batch))
        order = {doc_id: index for index, doc_id in enumerate(ids)}
        return sorted(found, key=lambda d: order.get(d["id"], 0))

    async def documents_of_folder(self, folder_id: str, limit: int) -> list[dict]:
        return await self._scan(self.documents, self._eq("folder_id", folder_id), limit)

    async def case_document_ids(self, case_id: str) -> list[str]:
        response = await self.cases.get(f"/cases/{case_id}/document-ids", headers=self.headers)
        if response.status_code == 404:
            return []
        response.raise_for_status()
        return response.json()["document_ids"]

    async def current_version(self, document_id: str) -> dict | None:
        response = await self.documents.get(
            f"/documents/{document_id}/versions", headers=self.headers
        )
        if response.status_code != 200:
            return None
        versions = response.json()
        return max(versions, key=lambda v: v.get("version_number", 0)) if versions else None

    async def original(self, document_id: str) -> tuple[bytes, str] | None:
        response = await self.documents.get(
            f"/documents/{document_id}/content", headers=self.headers
        )
        if response.status_code != 200:
            return None
        return response.content, response.headers.get("content-type", "application/octet-stream")

    async def pdf(self, document_id: str, version_number: int) -> bytes | None:
        rendition_id = f"{document_id}:{version_number}:pdf_archive"
        response = await self.renderings.get(
            f"/renditions/{rendition_id}/content", headers=self.headers
        )
        return response.content if response.status_code == 200 else None


async def collect_files(
    sources: Sources,
    documents: list[dict],
    *,
    original: bool,
    pdf: bool,
    max_bytes: int,
) -> Collected:
    """The files of each document; what can't be had is listed as missing."""
    collected = Collected()
    total = 0
    for document in documents:
        doc_id = document["id"]
        if document.get("medium") == "paper":
            # A paper item (P108-S6) lies in a cabinet: listed, not an error.
            collected.missing.append(
                {"document_id": doc_id, "kind": "original", "reason": "Papierstück ohne Datei"}
            )
            continue
        version = await sources.current_version(doc_id)
        if version is None:
            collected.missing.append(
                {"document_id": doc_id, "kind": "original", "reason": "keine Version"}
            )
            continue
        filename = safe_name(version.get("filename") or document.get("title") or doc_id, doc_id)
        content = await sources.original(doc_id) if (original or pdf) else None
        if original:
            if content is None:
                collected.missing.append(
                    {"document_id": doc_id, "kind": "original", "reason": "Inhalt nicht lesbar"}
                )
            else:
                collected.files.append(
                    FilePart(doc_id, "original", filename, content[1], content[0])
                )
                total += len(content[0])
        if pdf:
            original_is_pdf = content is not None and content[1].startswith("application/pdf")
            if original and original_is_pdf:
                # The original is the PDF version; it isn't sent twice.
                continue
            data = await sources.pdf(doc_id, version.get("version_number", 0))
            if data is None and original_is_pdf:
                data = content[0]
            if data is None:
                collected.missing.append(
                    {"document_id": doc_id, "kind": "pdf", "reason": "keine PDF-Fassung vorhanden"}
                )
            else:
                stem = filename.rsplit(".", 1)[0] if "." in filename else filename
                collected.files.append(
                    FilePart(doc_id, "pdf", f"{stem}.pdf", "application/pdf", data)
                )
                total += len(data)
        if total > max_bytes:
            raise HandoverError(
                f"Übergabe größer als {max_bytes // (1024 * 1024)} MB; bitte weniger auswählen"
            )
    return collected


def build_manifest(
    *,
    transfer,
    documents: list[dict],
    collected: Collected,
    installation_id: str,
    link_base: str,
    file_ref: Callable[[int, FilePart], str],
) -> dict:
    """The JSON that travels with the files. Without `include_metadata`
    each document carries only its id and files."""
    files_by_doc: dict[str, list[dict]] = {}
    for index, part in enumerate(collected.files):
        files_by_doc.setdefault(part.document_id, []).append(
            {
                "ref": file_ref(index, part),
                "name": part.name,
                "kind": part.kind,
                "content_type": part.content_type,
                "size": len(part.data),
                "sha256": part.sha256,
            }
        )
    entries = []
    for document in documents:
        entry: dict = {"id": document["id"], "files": files_by_doc.get(document["id"], [])}
        if transfer.include_metadata:
            entry.update(
                {
                    "title": document.get("title"),
                    "folder_id": document.get("folder_id"),
                    "object_type_id": document.get("object_type_id"),
                    "version": document.get("current_version_number"),
                    "attributes": document.get("attributes") or {},
                    "created_by": document.get("created_by"),
                    "created_at": document.get("created_at"),
                    "updated_at": document.get("updated_at"),
                    "link": f"{link_base.rstrip('/')}/?document={document['id']}",
                }
            )
        entries.append(entry)
    return {
        "transfer_id": transfer.id,
        "created_at": transfer.created_at.isoformat(),
        "sender": {
            "product": "OG Doc",
            "installation": installation_id,
            "requested_by": transfer.requested_by,
        },
        "target": transfer.target_name,
        "context": {
            "kind": transfer.context_kind,
            "id": transfer.context_id,
            "name": transfer.context_name,
        },
        "responsibility_note": transfer.responsibility_note,
        "documents": entries,
        "missing": collected.missing,
    }


# --- Transports ---------------------------------------------------------------


async def send_http(
    *,
    target,
    transfer,
    manifest: dict,
    collected: Collected,
    secret: str | None,
    allowed_networks: list[str],
    timeout_seconds: float,
    http: httpx.AsyncClient,
) -> SendResult:
    try:
        await asyncio.to_thread(
            outbound.check, target.url, allowed_networks, setting="DMS_INTEGRATION_ALLOWED_NETWORKS"
        )
    except outbound.OutboundRefused as exc:
        return SendResult("failed", error=str(exc))
    files = [
        (f"file{index + 1}", (part.name, part.data, part.content_type))
        for index, part in enumerate(collected.files)
    ]
    metadata = json.dumps(manifest, ensure_ascii=False).encode("utf-8")
    request = http.build_request(
        "POST",
        target.url,
        files=[("metadata", ("metadata.json", metadata, "application/json")), *files],
    )
    body = request.read()
    timestamp = int(time.time())
    headers = {
        "content-type": request.headers["content-type"],
        "user-agent": "OG-Doc-Uebergabe/1",
        "x-og-doc-transfer": transfer.id,
    }
    if secret:
        headers.update(
            {
                "webhook-id": transfer.id,
                "webhook-timestamp": str(timestamp),
                "webhook-signature": signing.signature_header(
                    [secret], transfer.id, timestamp, body
                ),
            }
        )
    try:
        response = await http.post(
            target.url,
            content=body,
            headers=headers,
            timeout=timeout_seconds,
            follow_redirects=False,
        )
    except httpx.TimeoutException:
        return SendResult("failed", error=f"Zeitüberschreitung nach {timeout_seconds:g} s")
    except httpx.HTTPError as exc:
        return SendResult("failed", error=f"Verbindung fehlgeschlagen: {exc}"[:1000])
    if not 200 <= response.status_code < 300:
        return SendResult(
            "failed",
            error=f"HTTP {response.status_code}: {response.text[:300]}",
            response_status=response.status_code,
        )
    acknowledgement = None
    try:
        answer = response.json()
        if isinstance(answer, dict) and answer.get("status") == "acknowledged":
            acknowledgement = str(answer.get("reference") or "")[:500] or "bestätigt"
    except ValueError:
        pass
    return SendResult(
        "acknowledged" if acknowledgement else "sent",
        response_status=response.status_code,
        acknowledgement=acknowledgement,
    )


def write_folder(
    *, root: str, target, transfer, manifest: dict, collected: Collected
) -> SendResult:
    base = Path(root) / safe_relative(target.exchange_path or "")
    final = base / transfer.id
    partial = base / f".{transfer.id}.partial"
    try:
        base.mkdir(parents=True, exist_ok=True)
        if final.exists():
            shutil.rmtree(final)
        if partial.exists():
            shutil.rmtree(partial)
        partial.mkdir()
        for part, file_entry in zip(collected.files, _file_paths(collected), strict=True):
            path = partial / file_entry
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(part.data)
        (partial / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(partial, final)
    except OSError as exc:
        shutil.rmtree(partial, ignore_errors=True)
        return SendResult("failed", error=f"Austauschordner nicht beschreibbar: {exc}"[:1000])
    return SendResult("sent")


def write_xdomea(
    *,
    root: str,
    target,
    transfer,
    documents: list[dict],
    collected: Collected,
    sender_name: str,
    contacts: dict[str, list[dict]] | None = None,
) -> SendResult:
    """The Abgabe package (0401): one `Dokument` per document with the
    original (or, without it, the PDF version) as its file. With metadata,
    since P108-S5b its linked contacts as `WeitererKontakt`, since P108-S6b
    its `Medium`, and a paper item as a `Dokument` without a file."""
    import io
    import zipfile

    from dms_xdomea import messages as xm
    from dms_xdomea.contacts import to_kontakt

    by_document: dict[str, list[FilePart]] = {}
    for part in collected.files:
        by_document.setdefault(part.document_id, []).append(part)
    objects, members = [], []
    meta = transfer.include_metadata
    for document in documents:
        parts = by_document.get(document["id"])
        kontakte = (
            [to_kontakt(link) for link in (contacts or {}).get(document["id"], [])] if meta else []
        )
        if not parts:
            if meta and document.get("medium") == "paper":
                # A paper item (P108-S6b): announced with its metadata and
                # `Medium` Papier, without a Version - the paper goes by post.
                objects.append(
                    xm.Sgo(
                        kind="Dokument",
                        uuid=xm.deterministic_uuid("document", document["id"]),
                        betreff=document.get("title"),
                        kennzeichen=(document.get("attributes") or {}).get("Kennzeichen"),
                        medium="paper",
                        kontakte=kontakte,
                    )
                )
            continue
        part = next((p for p in parts if p.kind == "original"), parts[0])
        version = document.get("current_version_number") or 1
        # `text/plain; charset=utf-8` -> `text/plain`, so the file keeps its extension.
        media_type = (part.content_type or "").split(";", 1)[0].strip() or None
        dateiname = xm.package_filename(document["id"], version, media_type)
        objects.append(
            xm.Sgo(
                kind="Dokument",
                uuid=xm.deterministic_uuid("document", document["id"]),
                betreff=document.get("title") if transfer.include_metadata else None,
                kennzeichen=(document.get("attributes") or {}).get("Kennzeichen")
                if transfer.include_metadata
                else None,
                versions=[
                    xm.FileVersion(
                        nummer=str(version),
                        dateiname=dateiname,
                        original_name=part.name,
                        content_type=media_type,
                    )
                ],
                kontakte=kontakte,
                medium=(document.get("medium") or "electronic") if meta else None,
            )
        )
        members.append((f"dokumente/{dateiname}", part.data))
    if not objects:
        return SendResult("failed", error="Keine Datei für die xdomea-Abgabe")
    envelope = xm.Envelope(
        version="4.0.0",
        process_id=xm.deterministic_uuid("handover", transfer.id),
        sender=xm.Party(sender_name),
        recipient=xm.Party(target.name),
    )
    try:
        message = xm.abgabe(envelope, objects)
    except Exception as exc:  # noqa: BLE001 - a message that doesn't validate isn't sent
        return SendResult("failed", error=f"xdomea-Abgabe ungültig: {exc}"[:1000])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("abgabe.xml", message)
        for name, data in members:
            archive.writestr(name, data)
    try:
        base = Path(root) / safe_relative(target.exchange_path or "")
        base.mkdir(parents=True, exist_ok=True)
        partial = base / f".{transfer.id}.zip.partial"
        partial.write_bytes(buffer.getvalue())
        os.replace(partial, base / f"{transfer.id}.zip")
    except OSError as exc:
        return SendResult("failed", error=f"Austauschordner nicht beschreibbar: {exc}"[:1000])
    return SendResult("sent")


def _file_paths(collected: Collected) -> list[str]:
    """`<document id>/<name>`, unique within the hand-over."""
    seen: set[str] = set()
    paths = []
    for part in collected.files:
        candidate = f"{part.document_id}/{part.name}"
        counter = 2
        while candidate in seen:
            stem, dot, ext = part.name.rpartition(".")
            candidate = (
                f"{part.document_id}/{stem}-{counter}.{ext}"
                if dot
                else f"{part.document_id}/{part.name}-{counter}"
            )
            counter += 1
        seen.add(candidate)
        paths.append(candidate)
    return paths


def file_ref_for(transport: str, collected: Collected) -> Callable[[int, FilePart], str]:
    """How the manifest names each file: its multipart field or its path."""
    if transport == "folder":
        paths = _file_paths(collected)
        return lambda index, part: paths[index]
    return lambda index, part: f"file{index + 1}"


def now() -> datetime:
    return datetime.now(UTC)
