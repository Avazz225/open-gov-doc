"""Hand-over requests and their execution (P105-S35, ADR 0287 Decision 6).

`prepare` checks a request with the user's rights and records the transfer;
`execute` runs it in the background (a bounded number at a time) and records
the outcome; `retry` runs a failed one again. Events (audited, stream
`integration`): `integration.handover.requested|sent|acknowledged|failed|
retried`, and `integration.handover.responsibility_changed` with the case as
subject when the user records a change of responsibility."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

import httpx
from dms_common import secret_box
from dms_permission_client import PermissionServiceClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from integration_service import handover
from integration_service.handover import HandoverError, Sources
from integration_service.lookup import Lookup
from integration_service.models import (
    HandoverTarget,
    HandoverTransfer,
    HandoverTransferDocument,
    new_transfer_id,
)
from integration_service.repository import SETTING

logger = logging.getLogger(__name__)

Publish = Callable[[str, str, dict, str | None], Awaitable[None]]
READ = {"document": "document.read", "folder": "folder.read", "case": "case.read"}


class HandoverService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        sources: Sources,
        lookup: Lookup,
        permission_client: PermissionServiceClient,
        permissions_http: httpx.AsyncClient,
        publish: Publish,
        settings,
    ) -> None:
        self.session_factory = session_factory
        self.sources = sources
        self.lookup = lookup
        self.permissions = permission_client
        self.permissions_http = permissions_http
        self.publish = publish
        self.settings = settings
        self.http = httpx.AsyncClient(follow_redirects=False)
        self.semaphore = asyncio.Semaphore(max(1, settings.handover_concurrency))
        self.tasks: set[asyncio.Task] = set()

    async def close(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        await self.http.aclose()

    # --- Rights ----------------------------------------------------------------

    async def roles_of(self, principal: str) -> set[str]:
        try:
            response = await self.permissions_http.get(
                f"/principals/{principal}/memberships",
                headers={"X-DMS-Principal": handover.SELF},
            )
            response.raise_for_status()
            return set(response.json().get("roles", []))
        except httpx.HTTPError:
            logger.warning("handover_roles_lookup_failed", exc_info=True)
            return set()

    async def capable(self, principal: str) -> bool:
        try:
            return await self.permissions.has_permission(principal, handover.CAPABILITY)
        except Exception:  # noqa: BLE001 - fail closed
            logger.warning("handover_capability_check_failed", exc_info=True)
            return False

    async def usable_targets(
        self, principal: str, targets: list[HandoverTarget]
    ) -> list[HandoverTarget]:
        """Active targets the user may use: the capability, and one of a
        target's roles where it names any."""
        active = [t for t in targets if t.active]
        if not active or not await self.capable(principal):
            return []
        roles = await self.roles_of(principal) if any(t.allowed_roles for t in active) else set()
        return [t for t in active if not t.allowed_roles or roles & set(t.allowed_roles)]

    async def readable(self, principal: str, kind: str, ids: list[str]) -> dict[str, bool]:
        if not ids:
            return {}
        try:
            return await self.permissions.check_batch(
                principal_id=principal, permission=READ[kind], resource_ids=ids
            )
        except Exception as exc:  # noqa: BLE001 - fail closed
            logger.warning("handover_read_check_failed", exc_info=True)
            raise HandoverError("Rechteprüfung nicht möglich", status=503) from exc

    async def allowed_by_target(self, target: HandoverTarget, document: dict) -> bool:
        if target.allowed_object_type_ids and document.get("object_type_id") not in set(
            target.allowed_object_type_ids
        ):
            return False
        if target.allowed_folder_ids:
            folder_id = document.get("folder_id")
            if not folder_id:
                return False
            for scope in target.allowed_folder_ids:
                if await self.lookup.in_subtree(folder_id, scope):
                    return True
            return False
        return True

    # --- Request ---------------------------------------------------------------

    async def resolve(self, principal: str, kind: str, object_id: str) -> tuple[str, list[dict]]:
        """The context's name and its documents, after the read check on the
        folder or case itself. A single unreadable document is `404`."""
        if kind == "document":
            documents = await self.sources.documents_by_ids([object_id])
            if not documents or not (await self.readable(principal, "document", [object_id])).get(
                object_id
            ):
                raise HandoverError("Dokument nicht gefunden", status=404)
            return documents[0].get("title") or object_id, documents
        if kind == "folder":
            folder = await self.sources.folder(object_id)
            if folder is None or not (await self.readable(principal, "folder", [object_id])).get(
                object_id
            ):
                raise HandoverError("Akte nicht gefunden", status=404)
            documents = await self.sources.documents_of_folder(
                object_id, self.settings.handover_max_documents + 1
            )
            return folder.get("name") or object_id, documents
        if kind == "case":
            case = await self.sources.case(object_id)
            if case is None or not (await self.readable(principal, "case", [object_id])).get(
                object_id
            ):
                raise HandoverError("Vorgang nicht gefunden", status=404)
            ids = await self.sources.case_document_ids(object_id)
            documents = await self.sources.documents_by_ids(
                ids[: self.settings.handover_max_documents + 1]
            )
            return case.get("name") or object_id, documents
        raise HandoverError("Unbekannte Art: document, folder oder case")

    async def prepare(
        self,
        *,
        principal: str,
        target_id: str,
        kind: str,
        object_id: str,
        include_original: bool,
        include_pdf: bool,
        include_metadata: bool,
        responsibility_note: str | None,
    ) -> HandoverTransfer:
        if not (include_original or include_pdf or include_metadata):
            raise HandoverError("Bitte Original, PDF oder Metadaten wählen")
        if responsibility_note and kind != "case":
            raise HandoverError("Ein Zuständigkeitswechsel gehört zu einem Vorgang")
        async with self.session_factory() as session:
            target = await session.get(HandoverTarget, target_id)
        if target is None or not await self.usable_targets(principal, [target]):
            raise HandoverError("Übergabeziel nicht verfügbar", status=404)
        name, documents = await self.resolve(principal, kind, object_id)
        if len(documents) > self.settings.handover_max_documents:
            raise HandoverError(
                f"Mehr als {self.settings.handover_max_documents} Dokumente; bitte kleiner wählen"
            )
        readable = await self.readable(principal, "document", [d["id"] for d in documents])
        chosen = [
            d
            for d in documents
            if readable.get(d["id"], False) and await self.allowed_by_target(target, d)
        ]
        if kind == "document" and not chosen:
            raise HandoverError("Dieses Dokument ist für das Übergabeziel nicht zugelassen")
        if not chosen:
            raise HandoverError("Keine übergebbaren Dokumente")
        now = handover.now()
        transfer = HandoverTransfer(
            id=new_transfer_id(),
            target_id=target.id,
            target_name=target.name,
            transport=target.transport,
            requested_by=principal,
            context_kind=kind,
            context_id=object_id,
            context_name=name[:512],
            include_original=include_original,
            include_pdf=include_pdf,
            include_metadata=include_metadata,
            responsibility_note=(responsibility_note or None),
            status="pending",
            attempts=0,
            skipped_count=len(documents) - len(chosen),
            created_at=now,
        )
        async with self.session_factory() as session:
            session.add(transfer)
            await session.flush()
            for document in chosen:
                session.add(
                    HandoverTransferDocument(
                        transfer_id=transfer.id,
                        document_id=document["id"],
                        title=(document.get("title") or "")[:512],
                    )
                )
            await session.commit()
            await session.refresh(transfer)
        await self.publish(
            "integration.handover.requested",
            transfer.id,
            {
                "target_id": target.id,
                "target": target.name,
                "context_kind": kind,
                "context_id": object_id,
                "document_ids": [d["id"] for d in chosen],
                "skipped": transfer.skipped_count,
                "original": include_original,
                "pdf": include_pdf,
                "metadata": include_metadata,
            },
            principal,
        )
        if responsibility_note and kind == "case":
            await self.publish(
                "integration.handover.responsibility_changed",
                object_id,
                {"transfer_id": transfer.id, "target": target.name, "note": responsibility_note},
                principal,
            )
        return transfer

    # --- Execution -------------------------------------------------------------

    def start(self, transfer_id: str) -> None:
        task = asyncio.create_task(self.execute(transfer_id))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def execute(self, transfer_id: str) -> str:
        async with self.semaphore:
            try:
                return await self._execute(transfer_id)
            except Exception as exc:  # noqa: BLE001 - recorded, never lost
                logger.exception("handover_failed_unexpectedly")
                await self._finish(
                    transfer_id,
                    handover.SendResult("failed", error=f"Interner Fehler: {exc}"[:1000]),
                )
                return "failed"

    async def _execute(self, transfer_id: str) -> str:
        async with self.session_factory() as session:
            transfer = await session.get(HandoverTransfer, transfer_id)
            if transfer is None:
                return "missing"
            target = (
                await session.get(HandoverTarget, transfer.target_id)
                if transfer.target_id
                else None
            )
            rows = (
                await session.execute(
                    select(HandoverTransferDocument.document_id).where(
                        HandoverTransferDocument.transfer_id == transfer_id
                    )
                )
            ).scalars()
            document_ids = list(rows)
            session.expunge_all()
        if target is None or not target.active:
            result = handover.SendResult("failed", error="Übergabeziel gelöscht oder deaktiviert")
            await self._finish(transfer_id, result)
            return result.status
        documents = await self.sources.documents_by_ids(document_ids)
        try:
            collected = await handover.collect_files(
                self.sources,
                documents,
                original=transfer.include_original,
                pdf=transfer.include_pdf,
                max_bytes=self.settings.handover_max_bytes,
            )
        except HandoverError as exc:
            result = handover.SendResult("failed", error=str(exc))
            await self._finish(transfer_id, result)
            return result.status
        gone = set(document_ids) - {d["id"] for d in documents}
        collected.missing += [
            {"document_id": doc_id, "kind": "document", "reason": "nicht mehr vorhanden"}
            for doc_id in sorted(gone)
        ]
        manifest = handover.build_manifest(
            transfer=transfer,
            documents=documents,
            collected=collected,
            installation_id=self.settings.installation_id,
            link_base=self.settings.odata_link_base_url,
            file_ref=handover.file_ref_for(target.transport, collected),
        )
        result = await self._send(target, transfer, manifest, collected, documents)
        await self._finish(transfer_id, result, manifest=manifest)
        return result.status

    async def _send(
        self, target, transfer, manifest, collected, documents=()
    ) -> handover.SendResult:
        if target.transport == "http":
            secret = (
                secret_box.decrypt(
                    target.secret_encrypted, self.settings.secrets_ring(), setting=SETTING
                )
                if target.secret_encrypted
                else None
            )
            return await handover.send_http(
                target=target,
                transfer=transfer,
                manifest=manifest,
                collected=collected,
                secret=secret,
                allowed_networks=self.settings.integration_allowed_networks,
                timeout_seconds=self.settings.handover_timeout_seconds,
                http=self.http,
            )
        if target.transport == "folder":
            return await asyncio.to_thread(
                handover.write_folder,
                root=self.settings.handover_exchange_root,
                target=target,
                transfer=transfer,
                manifest=manifest,
                collected=collected,
            )
        if target.transport == "xdomea":
            contacts: dict[str, list[dict]] = {}
            if transfer.include_metadata:
                try:
                    contacts = await self.linked_contacts([d["id"] for d in documents])
                except httpx.HTTPError as exc:
                    return handover.SendResult(
                        "failed", error=f"Kontakte nicht lesbar: {exc}"[:1000]
                    )
            return await asyncio.to_thread(
                handover.write_xdomea,
                root=self.settings.handover_exchange_root,
                target=target,
                transfer=transfer,
                documents=documents,
                collected=collected,
                sender_name=self.settings.fvdaten_sender_name,
                contacts=contacts,
            )
        return handover.SendResult("failed", error=f"Unbekannter Transport {target.transport}")

    async def linked_contacts(self, document_ids: list[str]) -> dict[str, list[dict]]:
        """The documents' contacts from contact-service (P108-S5b)."""
        if not document_ids:
            return {}
        response = await self.http.post(
            f"{self.settings.contact_service_base_url.rstrip('/')}/internal/links/contacts",
            json={"target_kind": "document", "target_ids": document_ids},
            headers={"X-DMS-Principal": "integration-service"},
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()

    async def _finish(
        self, transfer_id: str, result: handover.SendResult, *, manifest=None
    ) -> None:
        async with self.session_factory() as session:
            transfer = await session.get(HandoverTransfer, transfer_id)
            if transfer is None:
                return
            transfer.status = result.status
            transfer.attempts = (transfer.attempts or 0) + 1
            transfer.error = result.error
            transfer.response_status = result.response_status
            transfer.acknowledgement = result.acknowledgement
            transfer.finished_at = handover.now()
            if manifest is not None:
                transfer.manifest = {
                    "documents": [
                        {"id": d["id"], "files": d["files"]} for d in manifest["documents"]
                    ],
                    "missing": manifest["missing"],
                }
            requested_by = transfer.requested_by
            target_name = transfer.target_name
            await session.commit()
        payload = {"target": target_name, "attempt": transfer.attempts}
        if result.error:
            payload["error"] = result.error[:500]
        if result.acknowledgement:
            payload["reference"] = result.acknowledgement
        await self.publish(
            f"integration.handover.{result.status}", transfer_id, payload, requested_by
        )

    async def retry(self, transfer_id: str, principal: str) -> HandoverTransfer:
        async with self.session_factory() as session:
            transfer = await session.get(HandoverTransfer, transfer_id)
            if transfer is None:
                raise HandoverError("Übergabe nicht gefunden", status=404)
            if transfer.status != "failed":
                raise HandoverError("Nur fehlgeschlagene Übergaben werden wiederholt", status=409)
            transfer.status = "pending"
            transfer.error = None
            transfer.finished_at = None
            await session.commit()
            await session.refresh(transfer)
        await self.publish(
            "integration.handover.retried", transfer_id, {"target": transfer.target_name}, principal
        )
        return transfer

    async def mark_stale(self) -> int:
        """Transfers cut off by a restart: failed, for the user to retry."""
        cutoff = handover.now() - timedelta(minutes=self.settings.handover_stale_minutes)
        async with self.session_factory() as session:
            result = await session.execute(
                update(HandoverTransfer)
                .where(HandoverTransfer.status == "pending", HandoverTransfer.created_at < cutoff)
                .values(
                    status="failed",
                    error="Abgebrochen (Dienst neu gestartet)",
                    finished_at=handover.now(),
                )
            )
            await session.commit()
            return result.rowcount or 0
