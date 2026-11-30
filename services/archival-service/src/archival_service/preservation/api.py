"""HTTP API of evidence-preserving storage (P104-S1, ADR 0279).

- `GET/PUT /preservation/config`, `POST /preservation/config/test`: the
  middleware connection; permission `admin.preservation`.
- `POST /preservation/documents/{id}/submit`: hand one version to the
  middleware now; permission `preservation.submit`, and the caller must be
  able to read the document.
- `GET /preservation/records`, `GET /preservation/records/{id}`: what was
  handed over. All records need `admin.preservation`; the records of one
  document (`?document_id=`) are visible to whoever can read it.

Both permissions come with the seeded role `domain-admin-preservation`."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
from dms_permission_client import PermissionServiceClient
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service.models import PreservationEvidence, PreservationRecord
from archival_service.preservation import evidence, service
from archival_service.preservation.backend import PreservationError
from archival_service.schemas import (
    PreservationConfigIn,
    PreservationConfigOut,
    PreservationEvidenceOut,
    PreservationProfileOut,
    PreservationRecordOut,
    PreservationRestoreOut,
    PreservationSubmitIn,
    PreservationTestOut,
)

ADMIN_PERMISSION = "admin.preservation"
SUBMIT_PERMISSION = "preservation.submit"

router = APIRouter(prefix="/preservation", tags=["preservation"])


async def _session(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.session_factory() as session:
        yield session


async def _has(request: Request, principal: str, permission: str) -> bool:
    client: PermissionServiceClient = request.app.state.permission_client
    return await client.has_permission(principal, permission)


async def _require(request: Request, principal: str, permission: str) -> None:
    if not principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await _has(request, principal, permission):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {permission!r}")


async def _readable_document(request: Request, document_id: str, principal: str) -> dict:
    """The document as the caller sees it: document-service checks the read
    permission, so a 403/404 there is passed on."""
    try:
        return await request.app.state.document_client.get_document_as(document_id, principal)
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status in (403, 404):
            raise HTTPException(status_code=status, detail="Dokument nicht lesbar") from exc
        raise HTTPException(status_code=502, detail="document-service antwortet nicht") from exc


def _transport(request: Request):
    return service.runtime_from_state(request.app.state).transport_factory()


@router.get("/config", response_model=PreservationConfigOut)
async def get_config(
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    await _require(request, x_dms_principal, ADMIN_PERMISSION)
    config = await service.get_config(session)
    await session.commit()
    return service.config_out(config)


@router.put("/config", response_model=PreservationConfigOut)
async def put_config(
    body: PreservationConfigIn,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    await _require(request, x_dms_principal, ADMIN_PERMISSION)
    try:
        config = await service.update_config(
            session,
            body.model_dump(exclude_unset=True),
            keystore=request.app.state.keystore,
            principal=x_dms_principal,
        )
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    changed = sorted(body.model_dump(exclude_unset=True))
    await service.runtime_from_state(request.app.state).emit(
        "archival.preservation.config_changed",
        "preservation-config",
        # Field names only; the key and certificates stay out of the trail.
        {"fields": changed, "changed_by": x_dms_principal, "enabled": config.enabled},
    )
    return service.config_out(config)


@router.post("/config/test", response_model=PreservationTestOut)
async def test_config(
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    """`RetrieveInfo` against the stored connection - also when submission
    is still switched off, so the connection can be checked first."""
    await _require(request, x_dms_principal, ADMIN_PERMISSION)
    ok, message, profiles = await service.check_connection(
        session, keystore=request.app.state.keystore, transport=_transport(request)
    )
    await session.commit()
    return {
        "ok": ok,
        "message": message,
        "profiles": [PreservationProfileOut(**vars(p)) for p in profiles],
    }


@router.post("/documents/{document_id}/submit", response_model=PreservationRecordOut)
async def submit_document(
    document_id: str,
    request: Request,
    body: PreservationSubmitIn | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> PreservationRecord:
    """Hands one version to the middleware now and waits for its answer: the
    first one as an XAIP, a later one as a DXAIP of the same archive object
    (an earlier version still open goes first). `409` when submission is off
    or the version is already handed over; a failed attempt is answered `200`
    with the record in state `failed` and the reason."""
    await _require(request, x_dms_principal, SUBMIT_PERMISSION)
    document = await _readable_document(request, document_id, x_dms_principal)
    if document.get("deleted_at"):
        raise HTTPException(status_code=409, detail="Dokument liegt im Papierkorb")
    version_number = (body.version_number if body else None) or document["current_version_number"]
    if version_number > document["current_version_number"]:
        raise HTTPException(status_code=404, detail=f"Version {version_number} gibt es nicht")

    config = await service.get_config(session)
    if not config.enabled:
        raise HTTPException(
            status_code=409, detail="Die beweiswerterhaltende Archivierung ist ausgeschaltet"
        )
    existing = await service.find_record(session, document_id, version_number)
    if existing is not None and existing.state not in ("failed", "pending"):
        raise HTTPException(
            status_code=409,
            detail=f"Version {version_number} ist bereits übergeben (Zustand {existing.state})",
        )
    try:
        record, _ = await service.enqueue(
            session, document_id, version_number, trigger="manual", principal=x_dms_principal
        )
        record.submitted_by = x_dms_principal
        if record.state == "failed":
            service.reset_for_retry(record)
        await session.commit()
    except IntegrityError as exc:
        # Two submissions of the same version at once; the other one won.
        await session.rollback()
        raise HTTPException(status_code=409, detail="Version wird gerade übergeben") from exc
    await _process_now(request, session, config, document_id)
    await session.refresh(record)
    return record


async def _process_now(request: Request, session: AsyncSession, config, document_id: str) -> None:
    runtime = service.runtime_from_state(request.app.state)
    try:
        backend = service.build_backend(
            config, keystore=runtime.keystore, transport=runtime.transport_factory()
        )
    except (service.NotConfiguredError, PreservationError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    try:
        await service.process_document(
            session, document_id, runtime, config, backend, force=True, check_evidence=False
        )
    finally:
        await backend.close()
    await session.commit()


@router.post("/records/{record_id}/retry", response_model=PreservationRecordOut)
async def retry_record(
    record_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> PreservationRecord:
    """Starts a failed submission or deletion again, with fresh attempts,
    and runs it now. `409` for a record without anything to retry."""
    await _require(request, x_dms_principal, ADMIN_PERMISSION)
    record = await session.get(PreservationRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Übergabe nicht gefunden")
    deletion_open = record.delete_requested_at is not None and record.deleted_at is None
    if record.state != "failed" and not deletion_open:
        raise HTTPException(
            status_code=409, detail=f"Nichts zu wiederholen (Zustand {record.state})"
        )
    config = await service.get_config(session)
    if not config.enabled:
        raise HTTPException(
            status_code=409, detail="Die beweiswerterhaltende Archivierung ist ausgeschaltet"
        )
    for other in await service.document_records(session, record.document_id):
        if other.id == record.id or (deletion_open and other.delete_requested_at):
            service.reset_for_retry(other)
    await session.commit()
    await _process_now(request, session, config, record.document_id)
    await session.refresh(record)
    return record


@router.get("/records", response_model=list[PreservationRecordOut])
async def list_records(
    request: Request,
    document_id: str | None = None,
    state: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[PreservationRecord]:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await _has(request, x_dms_principal, ADMIN_PERMISSION):
        if not document_id:
            raise HTTPException(
                status_code=403, detail=f"Fehlende Berechtigung {ADMIN_PERMISSION!r}"
            )
        await _readable_document(request, document_id, x_dms_principal)
    return await service.list_records(session, document_id=document_id, state=state)


@router.get("/records/{record_id}", response_model=PreservationRecordOut)
async def get_record(
    record_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> PreservationRecord:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    record = await session.get(PreservationRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Übergabe nicht gefunden")
    if not await _has(request, x_dms_principal, ADMIN_PERMISSION):
        await _readable_document(request, record.document_id, x_dms_principal)
    return record


# --- Evidence and restoring (P104-S3) -------------------------------------------------------


async def _record_for_reader(request: Request, session: AsyncSession, record_id: str, principal):
    if not principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    record = await session.get(PreservationRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Übergabe nicht gefunden")
    if not await _has(request, principal, ADMIN_PERMISSION):
        await _readable_document(request, record.document_id, principal)
    return record


@router.get("/records/{record_id}/evidence-history", response_model=list[PreservationEvidenceOut])
async def evidence_history(
    record_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> list[PreservationEvidence]:
    """Every evidence record kept for the version, newest first - a renewal
    by the middleware is a new entry."""
    await _record_for_reader(request, session, record_id, x_dms_principal)
    rows = await session.execute(
        select(PreservationEvidence)
        .where(PreservationEvidence.record_id == record_id)
        .order_by(PreservationEvidence.fetched_at.desc())
    )
    return list(rows.scalars())


@router.get("/records/{record_id}/evidence")
async def download_evidence(
    record_id: str,
    request: Request,
    evidence_id: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> Response:
    """The evidence record itself (the latest, or `evidence_id`): ASN.1 per
    RFC 4998 (`.ers`) or XML per RFC 6283 (`.xml`), as the middleware
    returned it. Who may read the document may download it."""
    record = await _record_for_reader(request, session, record_id, x_dms_principal)
    if evidence_id:
        row = await session.get(PreservationEvidence, evidence_id)
        if row is not None and row.record_id != record.id:
            row = None
    else:
        row = await evidence.latest(session, record.id)
    if row is None:
        raise HTTPException(status_code=404, detail="Noch kein Beweisnachweis")
    extension, media_type = (
        ("ers", "application/octet-stream") if row.format == "asn1" else ("xml", "application/xml")
    )
    filename = f"beweisnachweis-{record.document_id}-v{record.version_number}.{extension}"
    return Response(
        content=row.data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/records/{record_id}/check", response_model=PreservationRecordOut)
async def check_now(
    record_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> PreservationRecord:
    """Fetches and checks the version's evidence now, instead of at its next
    due date. Needs `preservation.submit` (and reading the document) or
    `admin.preservation`."""
    record = await _record_for_reader(request, session, record_id, x_dms_principal)
    if not (
        await _has(request, x_dms_principal, ADMIN_PERMISSION)
        or await _has(request, x_dms_principal, SUBMIT_PERMISSION)
    ):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {SUBMIT_PERMISSION!r}")
    if record.state not in evidence.CHECKABLE_STATES or record.delete_requested_at is not None:
        raise HTTPException(status_code=409, detail=f"Nichts zu prüfen (Zustand {record.state})")
    config = await service.get_config(session)
    if not config.enabled:
        raise HTTPException(
            status_code=409, detail="Die beweiswerterhaltende Archivierung ist ausgeschaltet"
        )
    runtime = service.runtime_from_state(request.app.state)
    backend = service.build_backend(
        config, keystore=runtime.keystore, transport=runtime.transport_factory()
    )
    try:
        await evidence.check_records(
            session, [record], backend, check_days=config.evidence_check_days, emit=runtime.emit
        )
    finally:
        await backend.close()
    await session.commit()
    await session.refresh(record)
    return record


@router.post("/records/{record_id}/restore", response_model=PreservationRestoreOut)
async def restore_from_middleware(
    record_id: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(_session),
) -> dict:
    """Writes a version's content back from the middleware into OG Doc's
    live storage, when OG Doc's own copy is gone or damaged (P104-S3). The
    middleware's file is checked against the hash recorded at submission
    first. `409` while OG Doc's own copy is intact. Same gate as the
    archive retrieval: `admin.preservation` and the archive retrieval
    role."""
    await _require(request, x_dms_principal, ADMIN_PERMISSION)
    role = request.app.state.archive_retrieval_role
    if role not in {r.strip() for r in x_dms_roles.split(",") if r.strip()}:
        raise HTTPException(status_code=403, detail=f"Rolle {role!r} erforderlich")
    record = await session.get(PreservationRecord, record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Übergabe nicht gefunden")
    config = await service.get_config(session)
    runtime = service.runtime_from_state(request.app.state)
    try:
        result = await service.restore_version(session, record, runtime, config)
    except service.RestoreNotNeededError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (service.NotConfiguredError, evidence.ContentMismatchError, PreservationError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    await session.commit()
    return result
