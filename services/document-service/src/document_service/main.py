import asyncio
import base64
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote

import httpx
from dms_common import (
    SERVICE_PRINCIPALS,
    ActingIdentity,
    configure_logging,
    require_acting_identity,
)
from dms_common.api_contract import BETA, PUBLIC
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_constraint_engine import compute as compute_attributes
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import Event, NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    refreshed_metrics_payload,
    run_gauge_sampler_loop,
)
from dms_odata import FilterError
from dms_odata.scan_api import ScanRequest, ScanResponse
from dms_odata.sql import scan as odata_scan
from dms_permission_client import DELETION_REGISTER_READERS, PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from document_service import (
    annotations,
    aussonderung,
    crypto,
    einvoices,
    form_letters,
    import_discard,
    metrics,
    migrations,
    office_properties,
    quotas,
    repository,
    retention_actions,
    structure_report,
)
from document_service import provenance as provenance_fields
from document_service.approval_client import ApprovalClient
from document_service.audit_client import AuditServiceClient
from document_service.auth_client import AuthServiceClient
from document_service.case_client import CaseServiceClient
from document_service.consumer import start_consuming
from document_service.contact_client import ContactClient
from document_service.content_type_sniffer import sniff_content_type
from document_service.embedded_metadata import apply_mappings as apply_metadata_mappings
from document_service.embedded_metadata import extract as extract_embedded_metadata
from document_service.folder_client import FolderAccessDeniedError, FolderClient
from document_service.html_preview_guard import rewrite_external_references
from document_service.license_client import LicenseLimitClient
from document_service.models import (
    Document,
    DocumentAnnotation,
    DocumentVersion,
    FolderExportJob,
    FormLetterJob,
    FormLetterTemplate,
    OfficePropertyProposal,
    RecordsQuarantine,
    StorageQuota,
)
from document_service.object_type_client import MissingKennzeichenAttributeError, ObjectTypeClient
from document_service.ocr_client import OcrClient
from document_service.rendering_client import (
    FormLetterTemplateError,
    RenderingClient,
    RenderingUnavailableError,
)
from document_service.schemas import (
    AccessibilityCheckOut,
    AnnotationCreate,
    AnnotationListOut,
    AnnotationOut,
    AnnotationReplyCreate,
    AnnotationTakeOver,
    AnnotationUpdate,
    ArchiveStatusOut,
    AuditTraceConfigIn,
    AuditTraceConfigOut,
    AuditTraceRoleOverrideIn,
    AuditTraceRoleOverrideOut,
    CascadeRestoreRequest,
    CascadeResult,
    CascadeTrashRequest,
    CheckinResult,
    ClassificationLevelUpdate,
    CountActiveRequest,
    CountActiveResult,
    DeclassifyRequest,
    DeclassifyResult,
    DeletionRegisterEntryOut,
    DocumentOut,
    DocumentPromoteRequest,
    DocumentRegisterRequest,
    DocumentRetypeFailure,
    DocumentRetypeRequest,
    DocumentRetypeResult,
    DocumentUpdate,
    DocumentVersionOut,
    DocumentVersionsBatchRequest,
    DocumentVersionsBatchResult,
    EinvoiceOut,
    ExportConfigIn,
    ExportConfigOut,
    FolderExportJobOut,
    FolderMoveQuotaIn,
    FolderMoveQuotaOut,
    ForceReleaseResult,
    FormLetterCandidateOut,
    FormLetterFieldsOut,
    FormLetterJobOut,
    FormLetterPreviewRequest,
    FormLetterRequest,
    FormLetterScope,
    FormLetterTemplateIn,
    FormLetterTemplateOut,
    HasActiveHoldOut,
    HasActiveQuarantineOut,
    ImportDiscardRequest,
    ImportDiscardResult,
    LegalHoldCreate,
    LegalHoldOut,
    LegalHoldReleaseRequest,
    LockAcquireRequest,
    LockForceReleaseRequest,
    LockOut,
    LockReleaseRequest,
    MarkArchivedRequest,
    MediaByFoldersIn,
    MediaByFoldersOut,
    OfficeProposalApplyIn,
    OfficeProposalOut,
    PaperDocumentIn,
    PaperLendIn,
    PaperLocationIn,
    PreservationNoteIn,
    PseudonymizeAttributeRequest,
    PseudonymizedAttributeOut,
    PublicShareLinkOut,
    ReconcileRestoreDeletionRequest,
    RecordsQuarantineCreate,
    RecordsQuarantineOut,
    RecordsQuarantineReleaseRequest,
    RedactionRequest,
    ReorgDocumentEntry,
    ReorgDocumentReassignRequest,
    ReorgDocumentReassignResult,
    ReorgDocumentsByFoldersRequest,
    ReorgDocumentsByFoldersResult,
    RestoreAttributeRequest,
    RestoredAttributeOut,
    RetentionConfigIn,
    RetentionConfigOut,
    RetentionUpdate,
    RevealAttributeRequest,
    RevealedAttributeOut,
    ShareLinkConfigIn,
    ShareLinkConfigOut,
    ShareLinkCreate,
    ShareLinkOut,
    StorageAreaOut,
    StorageQuotaIn,
    StorageQuotaOut,
    TrashConfigIn,
    TrashConfigOut,
    TrashRequest,
    TrashResult,
    UploadConfigIn,
    UploadConfigOut,
    VersionListingOut,
    WebdavEditTokenOut,
    WebdavEditTokenResolveOut,
    WebdavEditTokenSummary,
)
from document_service.settings import Settings
from document_service.storage_client import (
    ObjectNotFoundError,
    StorageClient,
    compute_checksum,
)
from document_service.teamspace_client import TeamspaceServiceClient
from document_service.virus_scan_client import (
    ScanRejectedError,
    ScanUnavailableError,
    VirusScanClient,
)
from document_service.workflow_client import WorkflowServiceClient

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


# Reserved attribute key for the reference number generator (2.2, P5e-S2) -
# a value sent by the client is discarded on creation; assignment happens
# exclusively server-side via the Object-Type Service.
KENNZEICHEN_ATTRIBUTE = "Kennzeichen"


def _has_kennzeichen_admin_role(x_dms_roles: str) -> bool:
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    return settings.kennzeichen_admin_role in roles


# Kennzeichen format-shape validation (P63-S3) - `update_document` previously
# only role-gated a manual `Kennzeichen` change, never checked that the new
# value actually matches the object type's configured `kennzeichen_format`
# shape, so a `dms-admin` could write an arbitrary string that breaks the
# reference-number contract other services rely on (mail-connector's
# candidate matching, migration-service). Deliberately duplicated here
# rather than calling out to object-type-service for this (same "duplicate
# on purpose" convention this project already uses elsewhere, e.g. ADR
# 0006) - this is a small, self-contained piece of logic, not worth a new
# cross-service round trip for every attribute write.
_KENNZEICHEN_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
# Mirrors `object_type_service.repository._render_kennzeichen`'s own
# rendering rules for the five fixed date/counter placeholders - YYYY/YY/
# MM/DD are always fixed-width digit groups, Laufende_Nummer is AT LEAST 3
# digits (Python's `f"{n:03d}"` format spec is a minimum width, not a
# truncation - the counter keeps growing past 999).
_KENNZEICHEN_FIXED_PLACEHOLDER_PATTERNS = {
    "YYYY": r"\d{4}",
    "YY": r"\d{2}",
    "MM": r"\d{2}",
    "DD": r"\d{2}",
    "Laufende_Nummer": r"\d{3,}",
}


def _kennzeichen_format_to_pattern(kennzeichen_format: str) -> re.Pattern:
    """Converts a `kennzeichen_format` template (e.g.
    `"{YYYY}-{Laufende_Nummer}"`) into a regex a manually-written
    `Kennzeichen` value must match. Any placeholder OTHER than the five
    fixed date/counter ones is assumed to reference an attribute of the
    object type (P17-S2, 14.2, e.g. `{Federführung}`) - its actual value
    shape is unconstrained here (a free-form attribute could legitimately
    hold arbitrary text) and matched permissively (`.*?`) rather than
    rejecting a genuinely valid value this function simply can't model."""
    pattern_parts = ["^"]
    last_end = 0
    for match in _KENNZEICHEN_PLACEHOLDER_RE.finditer(kennzeichen_format):
        pattern_parts.append(re.escape(kennzeichen_format[last_end : match.start()]))
        pattern_parts.append(_KENNZEICHEN_FIXED_PLACEHOLDER_PATTERNS.get(match.group(1), r".*?"))
        last_end = match.end()
    pattern_parts.append(re.escape(kennzeichen_format[last_end:]))
    pattern_parts.append("$")
    return re.compile("".join(pattern_parts))


def _has_quarantine_release_role(x_dms_roles: str) -> bool:
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    return settings.quarantine_release_admin_role in roles


def _is_html_content_type(content_type: str | None) -> bool:
    """Post-roadmap Phase 21 Session 3 (ADR 0086) - decides whether
    `rewrite_external_references` must apply before delivery.
    Parameter suffixes (``; charset=...``) are stripped; `python-magic`
    usually doesn't include them anyway, but this is done as a safety
    measure regardless."""
    if not content_type:
        return False
    return content_type.split(";", 1)[0].strip().lower() == "text/html"


# Role of a guest token minted by auth-service for a person of another
# tenant (P105-S48); mirrors `auth_service.shares.GUEST_ROLE`.
GUEST_ROLE = "og-guest"


async def _should_log_document_access(
    session: AsyncSession, category: str, x_dms_roles: str
) -> bool:
    """Forensic trace (5.4b, since P7-S2c): decides whether a `document.
    viewed`/`document.downloaded` action should be logged for the current
    caller - base configuration + role overrides from the gateway-injected
    `X-DMS-Roles` header, see repository.resolve_should_log."""
    config = await repository.get_audit_trace_config(session)
    overrides = await repository.list_role_overrides(session)
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    if GUEST_ROLE in roles:
        # A guest of another tenant (P105-S48, ADR 0288): every view and
        # download is traced, whatever the trace configuration says - the
        # sharing tenant must be able to show what left it.
        return True
    return repository.resolve_should_log(category, roles, config, overrides)


def _object_key(document_id: str, checksum_sha256: str) -> str:
    # Content-addressed instead of version-number-based (2.1a): avoids the
    # chicken-and-egg ordering "upload needs a version number, version number
    # needs a completed DB write" and automatically deduplicates identical
    # content within the same document.
    return f"documents/{document_id}/{checksum_sha256}"


async def _execute_or_defer_forced_deletion(session: AsyncSession, document: Document) -> None:
    """Physical forced deletion (5.2a) - optionally gated by the four-eyes
    principle (4.3, same pattern as `force_release_lock`): if
    `document.force_delete` is configured to require approval, this tick
    creates an approval request only ONCE (`force_delete_approval_
    requested_at` prevents repeated requests on every subsequent tick while
    approval is pending) - the actual execution is then handled by
    `consumer.py` once `permission.approval.approved` arrives."""
    document_id = document.id
    reason = document.pending_deletion_reason
    if await app.state.approval_client.requires_approval("document.force_delete"):
        if document.force_delete_approval_requested_at is not None:
            return
        await app.state.approval_client.create_request(
            action_type="document.force_delete",
            initiated_by="system:retention-poll",
            payload={
                "document_id": document_id,
                "reason": reason,
                "triggered_by": "system:retention-poll",
            },
        )
        document.force_delete_approval_requested_at = datetime.now(UTC)
        await session.commit()
        return

    await retention_actions.execute_forced_deletion(
        session,
        app.state.storage,
        document_id,
        reason=reason,
        triggered_by="system:retention-poll",
        governance_bypass_role=settings.governance_bypass_role,
    )
    await session.commit()
    await publish_event(
        "document.force_deleted",
        document_id,
        {"reason": reason, "triggered_by": "system:retention-poll"},
        actor="system:retention-poll",
    )
    await publish_event("document.resource.deleted", document_id, {"resource_id": document_id})


async def _retention_poll_loop(session_factory) -> None:
    """Retention/legal hold/forced deletion (5.2/5.2a, since P7-S1) - poll
    loop instead of a real BPMN process (workflow-service has no generic
    "callback after N days" mechanism outside of actual process instances
    with timer/boundary events, see ADR 0030) - same idiom as
    workflow-service's `_sla_poll_loop` (ADR 0020, P6-S2). An error in one
    tick doesn't abort the loop, so a single broken document doesn't stop
    retention monitoring for all others. Four independent phases per pass:
    deletion reminder, due retention period (soft delete or forced
    deletion), expired trash deadlines, and - since post-roadmap phase 31
    session 5 (ADR 0116) - due records-quarantine auto-delete schedules.
    The new phase deliberately reuses this SAME loop rather than starting a
    second one: exactly the same "poll instead of a real BPMN process"
    rationale applies, and legal hold's own gating (`has_active_hold`)
    already lives as a filter inside the query helpers, not as a separate
    loop, which the new phase mirrors (`list_expired_quarantine`). Since
    Post-Roadmap Phase 44 Session 3 (4.8, ADR 0164): skips the whole tick
    while maintenance mode is active - forced deletion/quarantine
    auto-delete are exactly the kind of write an emergency lockdown
    exists to stop, and this loop has zero gateway involvement (ADR
    0152's "Category B"). The check itself lives INSIDE the existing
    `try` (not before it, same precedent `workflow-service`'s own
    `_sla_poll_loop` already established) - unwrapped, a transient
    `permission-service` error would kill this tick's exception
    isolation instead of just skipping gracefully like any other error."""
    while True:
        try:
            if await app.state.permission_client.is_maintenance_active():
                await asyncio.sleep(settings.retention_poll_interval_seconds)
                continue
            async with session_factory() as session:
                config = await repository.get_retention_config(session)
                if config.reminder_lead_days is not None:
                    for document in await repository.list_due_for_reminder(
                        session, lead_days=config.reminder_lead_days
                    ):
                        document.deletion_reminder_sent_at = datetime.now(UTC)
                        await session.flush()
                        await session.commit()
                        await publish_event(
                            "document.deletion.reminder",
                            document.id,
                            {
                                "title": document.title,
                                "retention_until": document.retention_until.isoformat()
                                if document.retention_until
                                else None,
                                "full_deletion": document.full_deletion,
                                "notify_email": document.reminder_notify_email,
                            },
                            actor="system:retention-poll",
                        )

            async with session_factory() as session:
                # Aussonderung (P105-S14, ADR 0285): with an archive
                # configured, an offerable due document waits for archival-
                # service instead of being deleted here.
                config = await repository.get_retention_config(session)
                handing_over = bool(config.aussonderung_active)
                exempt_cache: dict[int, bool] = {}
                for document in await repository.list_due_for_retention_action(session):
                    if handing_over and await aussonderung.offerable(
                        document, app.state.object_type_client, exempt_cache
                    ):
                        continue
                    if document.retention_pseudonymize:
                        pseudonymized_names = await _pseudonymize_eligible_attributes(
                            session,
                            document,
                            app.state.object_type_client,
                            triggered_by="system:retention-poll",
                            reason="Automatische Pseudonymisierung bei Fristablauf (5.2)",
                        )
                        await repository.mark_retention_pseudonymized(session, document.id)
                        await session.commit()
                        if pseudonymized_names:
                            await publish_event(
                                "document.retention.pseudonymized",
                                document.id,
                                {"attribute_names": pseudonymized_names},
                                actor="system:retention-poll",
                            )
                        continue
                    if document.full_deletion:
                        await _execute_or_defer_forced_deletion(session, document)
                        continue
                    document_id = document.id
                    await repository.delete_document(
                        session, document_id, deleted_by="system:retention-poll"
                    )
                    await session.commit()
                    await publish_event(
                        "document.deleted",
                        document_id,
                        {"deleted_by": "system:retention-poll"},
                        actor="system:retention-poll",
                    )

            async with session_factory() as session:
                trash_config = await repository.get_trash_config(session)
                for document in await repository.list_expired_trash(
                    session, restore_period_days=trash_config.restore_period_days
                ):
                    document_id = document.id
                    purged = await retention_actions.purge_expired_trash_entry(
                        session, app.state.storage, document_id
                    )
                    if purged:
                        await session.commit()
                        await publish_event(
                            "document.trash_purged",
                            document_id,
                            {"trigger": "trash_expiry"},
                            actor="system:retention-poll",
                        )
                        await publish_event(
                            "document.resource.deleted",
                            document_id,
                            {"resource_id": document_id},
                        )
                    else:
                        await session.rollback()

            async with session_factory() as session:
                for quarantine in await repository.list_expired_quarantine(session):
                    document_id = quarantine.document_id
                    deleted = await retention_actions.execute_quarantine_auto_delete(
                        session,
                        app.state.storage,
                        document_id,
                        reason=quarantine.reason,
                        triggered_by="system:retention-poll",
                    )
                    if deleted:
                        await session.commit()
                        await publish_event(
                            "document.records_quarantine.auto_deleted",
                            document_id,
                            {"quarantine_id": quarantine.id},
                            actor="system:retention-poll",
                        )
                        await publish_event(
                            "document.resource.deleted",
                            document_id,
                            {"resource_id": document_id},
                        )
                    else:
                        await session.rollback()
        except Exception:
            logger.exception(
                "Retention-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.retention_poll_interval_seconds)


async def _lock_reminder_poll_loop(session_factory) -> None:
    """Locked-document reminder (4.2, post-roadmap phase 30 session 4, ADR
    0111) - the first notification hook this lock feature has ever had
    (ADR 0002 deliberately kept it otherwise minimal). Same
    error-isolation idiom as `_retention_poll_loop`: a single broken lock
    row doesn't stop the loop for all others. Same maintenance-mode skip
    since Phase 44 Session 3 (ADR 0164), for consistency with the other
    poll loops in this module even though a reminder notification is
    lower-stakes than a forced deletion. Same "check lives inside the
    existing try" fix as `_retention_poll_loop` above."""
    while True:
        try:
            if await app.state.permission_client.is_maintenance_active():
                await asyncio.sleep(settings.lock_reminder_poll_interval_seconds)
                continue
            async with session_factory() as session:
                for lock in await repository.list_locks_due_for_reminder(
                    session, threshold_seconds=settings.lock_reminder_threshold_seconds
                ):
                    document = await repository.get_document(session, lock.document_id)
                    lock.reminder_sent_at = datetime.now(UTC)
                    await session.flush()
                    await session.commit()
                    await publish_event(
                        "document.lock.reminder",
                        lock.document_id,
                        {"title": document.title, "locked_by": lock.locked_by},
                        actor="system:lock-reminder-poll",
                    )
        except Exception:
            logger.exception(
                "Lock-Reminder-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.lock_reminder_poll_interval_seconds)


def _resolve_stamp_value(template: str, *, document_id: str, kennzeichen: str) -> str:
    """Output stamping (post-roadmap phase 31 session 6, ADR 0117) - the two
    identifiers actually useful for paper-trail reconciliation, same
    `str.format()` templating mechanism as object-type-service's
    `kennzeichen_format` placeholders. Raw values in, not a `Document` -
    also used by `update_export_config` to validate the template with
    throwaway values before it's ever saved."""
    return template.format(document_id=document_id, kennzeichen=kennzeichen)


async def _route_signatures(document_id: str) -> list[dict]:
    """The circulation steps that saw the document, for the Zeichnungsleiste
    on its export sheet (P109-S4b, ADR 0293). Best effort: an export never
    fails because workflow-service is unreachable - the sheet then has no
    Zeichnungsleiste, and the warning says so."""
    client = getattr(app.state, "workflow_client", None)
    if client is None:
        return []
    try:
        return await client.route_signatures(document_id)
    except Exception:  # noqa: BLE001 - see docstring
        logger.warning("route_signatures_unavailable", exc_info=True)
        return []


async def _build_document_export_pdf(
    document: Document,
    version: DocumentVersion,
    *,
    x_dms_principal: str,
    history_position: str,
    stamp_enabled: bool,
    stamp_type: str,
    stamp_value_template: str,
    stamp_position: str,
    storage: StorageClient,
    rendering_client: RenderingClient,
    audit_client: AuditServiceClient,
    annotations: list[dict] | None = None,
) -> bytes:
    """Pass A for one document (post-roadmap phase 28, ADR 0107) - shared by
    the synchronous single-document export endpoint and the folder-export
    job processor below. Fetches the current content + export history
    (audit-service query, no dedicated storage of its own) and hands both to
    rendering-service, which owns the actual PDF conversion/merge/stamping
    logic (see `rendering_service/export_pdf.py`). Clients are passed in
    explicitly rather than read from `app.state` (unlike most poll loops in
    this service) - same dependency-injection shape as archival-service's
    `pipeline.run_active_transfers_tick`, needed here because httpx clients
    constructed on one asyncio event loop cannot be reused from another
    (relevant for tests that drive a tick directly, outside `TestClient`'s
    own loop).

    `stamp_*` (post-roadmap phase 31 session 6, ADR 0117): an optional
    additional overlay pass on TOP of the already-composed Pass-A PDF
    (document + history + local page footer), applied per document rather
    than once on a combined folder export - so a stray printed page from a
    folder export still carries its own document's identity, not just the
    folder's. Reuses `rendering_client.stamp()` (the same generic primitive
    `POST /render/watermark` exposes on demand), no export-specific stamping
    logic duplicated here."""
    data = await storage.download(version.storage_object_key)
    history = await audit_client.list_export_history(document.id)
    signatures = await _route_signatures(document.id)
    export_pdf = await rendering_client.export_document(
        data=data,
        filename=document.title,
        content_type=version.content_type,
        title=document.title,
        history_position=history_position,
        history=history,
        x_dms_principal=x_dms_principal,
        annotations=annotations,
        signatures=signatures,
    )
    if not stamp_enabled:
        return export_pdf
    return await rendering_client.stamp(
        data=export_pdf,
        stamp_type=stamp_type,
        value=_resolve_stamp_value(
            stamp_value_template,
            document_id=document.id,
            kennzeichen=document.attributes.get("Kennzeichen") or "",
        ),
        position=stamp_position,
        x_dms_principal=x_dms_principal,
    )


async def _run_folder_export_tick(
    session_factory,
    *,
    storage: StorageClient,
    rendering_client: RenderingClient,
    audit_client: AuditServiceClient,
    permission_client: PermissionServiceClient | None = None,
) -> None:
    """A single pass over due `FolderExportJob`s (post-roadmap phase 28,
    ADR 0107) - factored out of `_folder_export_poll_loop` so a tick is
    independently testable, same shape as rendering-service's
    `_run_retry_tick`."""
    async with session_factory() as session:
        due = await repository.list_due_folder_export_jobs(session)
    for stale in due:
        async with session_factory() as session:
            job = await session.get(FolderExportJob, stale.id)
            if job is None or job.status not in ("pending", "processing"):
                continue  # completed/reset differently in the meantime
            await repository.mark_folder_export_processing(session, job)
            await session.commit()
            folder_id = job.folder_id
            history_position = job.history_position
            stamp_enabled = job.stamp_enabled
            stamp_type = job.stamp_type
            stamp_value_template = job.stamp_value_template
            stamp_position = job.stamp_position
            with_annotations = job.annotations == "visible"
            created_by = job.created_by
            job_id = job.id

        try:
            async with session_factory() as session:
                documents = [
                    # A paper item has nothing to print (P108-S6).
                    d
                    for d in await repository.list_documents_for_folder_export(session, folder_id)
                    if d.current_version_number > 0
                ]
                if not documents:
                    raise ValueError(f"Ordner {folder_id!r} enthält keine Dokumente mit Inhalt")
                entries: list[tuple[str, bytes]] = []
                member_of = (
                    await (permission_client or app.state.permission_client).group_ids(created_by)
                    if with_annotations
                    else set()
                )
                for document in documents:
                    version = await repository.get_current_version(session, document.id)
                    export_pdf = await _build_document_export_pdf(
                        document,
                        version,
                        x_dms_principal=created_by,
                        annotations=(
                            await _export_annotations(
                                session, document, version, created_by, member_of
                            )
                            if with_annotations
                            else None
                        ),
                        history_position=history_position,
                        stamp_enabled=stamp_enabled,
                        stamp_type=stamp_type,
                        stamp_value_template=stamp_value_template,
                        stamp_position=stamp_position,
                        storage=storage,
                        rendering_client=rendering_client,
                        audit_client=audit_client,
                    )
                    entries.append((document.title, export_pdf))

            combined = await rendering_client.export_folder(
                entries=entries, x_dms_principal=created_by
            )
            storage_object_key = f"folder-exports/{job_id}.pdf"
            await storage.upload(storage_object_key, combined, "application/pdf")

            async with session_factory() as session:
                job = await repository.get_folder_export_job(session, job_id)
                await repository.mark_folder_export_completed(
                    session, job, storage_object_key=storage_object_key
                )
                await session.commit()
            for document in documents:
                await publish_event(
                    "document.exported",
                    document.id,
                    {
                        "via": "folder_export",
                        "folder_export_job_id": job_id,
                        "annotations": "visible" if with_annotations else "none",
                    },
                    actor=created_by,
                )
        except Exception as exc:
            async with session_factory() as session:
                job = await repository.get_folder_export_job(session, job_id)
                await repository.mark_folder_export_failed(
                    session,
                    job,
                    error_message=str(exc),
                    max_attempts=settings.max_folder_export_attempts,
                )
                await session.commit()


async def _folder_export_poll_loop(session_factory) -> None:
    """Combined folder export (post-roadmap phase 28, ADR 0107) - same
    active-transfer poll loop idiom as archival-service's
    `_archival_poll_loop`/rendering-service's `_rendition_retry_poll_loop`.
    A fourth Category B loop in this service, beyond the two ADR 0152
    itself enumerated - found while rolling out that ADR's recommendation
    in Phase 44 Session 3 (ADR 0164), same maintenance-mode skip applied
    here too for the same reason. Check lives inside the existing `try`,
    same fix as the other two loops in this module."""
    while True:
        try:
            if await app.state.permission_client.is_maintenance_active():
                await asyncio.sleep(settings.folder_export_poll_interval_seconds)
                continue
            await _run_folder_export_tick(
                session_factory,
                storage=app.state.storage,
                rendering_client=app.state.rendering_client,
                audit_client=app.state.audit_client,
                permission_client=app.state.permission_client,
            )
        except Exception:
            logger.exception(
                "Ordner-Export-Poll-Tick fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.folder_export_poll_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    # Create singleton configs once, before the first request/poll tick
    # (5.2/5.2a, since P7-S1) - without this, the access firing immediately on
    # the first `_retention_poll_loop` pass and a concurrent API call (e.g.
    # `GET /trash-config`) could both see the row missing and try to create it
    # at the same time (`get_or_create` race, `UniqueViolationError`) - unlike
    # the rarely concurrently accessed configs of other services, the poll
    # loop newly added here makes this a real risk.
    async with app.state.session_factory() as session:
        await repository.get_retention_config(session)
        await repository.get_trash_config(session)
        await session.commit()

    app.state.storage = StorageClient(settings.storage_service_base_url)
    app.state.folder_client = FolderClient(settings.folder_service_base_url)
    app.state.object_type_client = ObjectTypeClient(settings.object_type_service_base_url)
    app.state.virus_scan_client = VirusScanClient(settings.virus_scan_service_base_url)
    app.state.approval_client = ApprovalClient(settings.permission_service_base_url)
    # P68-S2: timeout=10.0 explicitly, not the shared client's own 30.0
    # default - this service's own local client always used 10.0, and this
    # migration is behavior-preserving, not an opportunity to also change
    # timeout tuning.
    app.state.permission_client = PermissionServiceClient(
        settings.permission_service_base_url, timeout=10.0
    )
    app.state.auth_client = AuthServiceClient(settings.auth_service_base_url)

    # Backfill (Post-Roadmap Phase 39 Session 4, ADR 0154): every document
    # created BEFORE this session has no `ResourceNode` in permission-service
    # at all - an unregistered resource_id makes permission-service's
    # ancestor walk deny everything outright rather than fall back to root,
    # so a pre-existing document would otherwise become permanently
    # inaccessible the moment this session's `resource_id=document_id`
    # checks went live. Same self-healing/idempotent reasoning as
    # `case-service`'s own backfill loop (ADR 0144), but BOUNDED-CONCURRENT
    # rather than sequential - found via live verification against this
    # project's own dev database (42,699 real documents) that a plain
    # sequential loop made startup take minutes; unbounded `asyncio.gather`
    # was rejected too (would risk exhausting permission-service's own
    # connection pool, see `docs/services/reporting-service.md`'s own
    # documented incident of the identical failure mode for a different
    # fan-out).
    # Fault-tolerant per document (not `asyncio.gather`'s default fail-fast):
    # found via live verification that a single transient connection error
    # against permission-service (e.g. it restarting around the same time)
    # would otherwise abort the ENTIRE startup on account of one row, not
    # just leave that one row to be caught by the next restart's rerun -
    # this loop already runs on every startup specifically so a missed row
    # self-heals next time, so failing this hard for one bad row is a much
    # worse outcome than logging and moving on.
    #
    # Skip marker (Phase 53 Session 2): the ~109s cost ADR 0154 itself
    # flagged is the FAN-OUT of one HTTP+DB round trip per document, almost
    # all of which resolve to a no-op existence check on permission-service's
    # side (see `repository.is_resource_backfill_completed`'s docstring) -
    # once an installation has had one fully clean pass (zero failures), the
    # entire scan+fan-out is skipped on every subsequent startup instead of
    # repeating it. A run with ANY failure does NOT set the marker, so the
    # self-healing retry-next-restart property is unchanged for an
    # installation that hasn't yet fully caught up.
    async with app.state.session_factory() as backfill_check_session:
        already_completed = await repository.is_resource_backfill_completed(backfill_check_session)
    if already_completed:
        logger.info(
            "ResourceNode-Backfill bereits abgeschlossen (Marker gesetzt) - wird übersprungen."
        )
    else:
        backfill_semaphore = asyncio.Semaphore(settings.document_resource_backfill_concurrency)
        backfill_had_failure = False

        async def _backfill_one(document_id: str, folder_id: str | None) -> None:
            nonlocal backfill_had_failure
            async with backfill_semaphore:
                try:
                    await app.state.permission_client.create_resource_node(
                        resource_id=document_id,
                        parent_id=folder_id or "root",
                        resource_type="document",
                    )
                except Exception:
                    backfill_had_failure = True
                    logger.exception(
                        "ResourceNode-Backfill für document_id=%r fehlgeschlagen - wird beim "
                        "nächsten Neustart erneut versucht.",
                        document_id,
                    )

        async with app.state.session_factory() as backfill_session:
            documents = await repository.list_all_documents(backfill_session)
        await asyncio.gather(*(_backfill_one(d.id, d.folder_id) for d in documents))

        if not backfill_had_failure:
            async with app.state.session_factory() as mark_session:
                await repository.mark_resource_backfill_completed(mark_session)
                await mark_session.commit()

    app.state.license_limit_client = LicenseLimitClient(
        settings.license_service_base_url, settings.license_limit_cache_ttl_seconds
    )
    app.state.rendering_client = RenderingClient(settings.rendering_service_base_url)
    app.state.ocr_client = OcrClient(settings.ocr_service_base_url)
    app.state.case_client = CaseServiceClient(settings.case_service_base_url)
    app.state.workflow_client = WorkflowServiceClient(settings.workflow_service_base_url)
    app.state.contact_client = ContactClient(settings.contact_service_base_url)
    app.state.teamspace_client = TeamspaceServiceClient(settings.teamspace_service_base_url)
    app.state.audit_client = AuditServiceClient(settings.audit_service_base_url)

    # Sensor concept (10.1): document-service was one of the original two
    # pilots (P11-S1), now covered by the full rollout's generic http.*
    # sensors too (`sensor_registry`/`upload_duration_sensor`/
    # `active_documents_gauge`/`sensor_config_proxy` are module-level names,
    # built by `bootstrap_http_sensors` right after `app = FastAPI(...)`).
    # A fresh `SensorConfigClient` per startup, bound into the module-level
    # proxy, not a module-level client itself (`SensorConfigProxy`'s
    # docstring: its httpx client can't outlive the event loop it was first
    # used on - fatal across independent lifespans, e.g. `TestClient` runs).
    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry
    app.state.upload_duration_sensor = upload_duration_sensor
    samplers = metrics.build_samplers(active_documents_gauge, app.state.session_factory)
    sensor_sampler_task = asyncio.create_task(
        run_gauge_sampler_loop(samplers, interval_seconds=settings.sensor_sample_interval_seconds)
    )

    event_bus = NatsEventBusClient(settings.nats_url, stream="document")
    await event_bus.connect()
    app.state.event_bus = event_bus

    # First consumer of this service at all (P6-S4, 4.3): separate client
    # (ensure_stream=False), since document-service doesn't own the
    # "permission" stream itself - same two-client principle as
    # notification-service/case-service.
    consumer_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await consumer_bus.connect()
    app.state.consumer_bus = consumer_bus
    await start_consuming(
        consumer_bus,
        settings.subjects,
        app.state.session_factory,
        app.state.storage,
        settings.governance_bypass_role,
        publish_event,
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("document-service"),
        sensors=sensor_registry.declarations(),
    )

    # Retention/legal hold/forced deletion (5.2/5.2a, since P7-S1) - same
    # poll loop idiom as workflow-service's SLA time monitoring (ADR 0020).
    retention_poll_task = asyncio.create_task(_retention_poll_loop(app.state.session_factory))
    # Combined folder export (post-roadmap phase 28, ADR 0107) - same
    # active-transfer poll loop idiom as archival-service's
    # `_archival_poll_loop` (ADR 0078).
    folder_export_poll_task = asyncio.create_task(
        _folder_export_poll_loop(app.state.session_factory)
    )
    # Locked-document reminder (4.2, post-roadmap phase 30 session 4, ADR
    # 0111) - same poll loop idiom as `_retention_poll_loop` above.
    lock_reminder_poll_task = asyncio.create_task(
        _lock_reminder_poll_loop(app.state.session_factory)
    )
    # Form-letter series (P102-S5, ADR 0277).
    form_letter_poll_task = asyncio.create_task(_form_letter_poll_loop(app.state.session_factory))
    paper_overdue_poll_task = asyncio.create_task(
        _paper_overdue_poll_loop(app.state.session_factory)
    )
    # Storage quotas (P102-S7, ADR 0278).
    storage_quota_poll_task = asyncio.create_task(
        _storage_quota_poll_loop(app.state.session_factory)
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    # Every shutdown step is bounded (P91-S4, ADR 0259): the test suite hung
    # intermittently inside this shutdown (seen in P90-S5, P91-S2b, P91-S4,
    # not reproducible on demand). A step that doesn't finish in time is
    # logged by name and skipped, so a pod's shutdown - and a test client's
    # teardown - can't hang on it, and the log names the culprit.
    for task in (
        retention_poll_task,
        folder_export_poll_task,
        lock_reminder_poll_task,
        form_letter_poll_task,
        storage_quota_poll_task,
        paper_overdue_poll_task,
        sensor_sampler_task,
    ):
        task.cancel()
        await bounded_shutdown_step(f"task {task.get_coro().__qualname__}", task)
    sensor_config_proxy.unbind()
    await bounded_shutdown_step("sensor_config_client.stop", app.state.sensor_config_client.stop())
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("consumer_bus.close", consumer_bus.close())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    for name in (
        "storage",
        "folder_client",
        "object_type_client",
        "virus_scan_client",
        "approval_client",
        "permission_client",
        "auth_client",
        "license_limit_client",
        "rendering_client",
        "ocr_client",
        "case_client",
        "contact_client",
        "teamspace_client",
        "audit_client",
        "workflow_client",
    ):
        await bounded_shutdown_step(f"{name}.close", getattr(app.state, name).close())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("document-service"), lifespan=lifespan
)
# Aussonderung hooks for archival-service (P105-S14, ADR 0285).
app.include_router(aussonderung.router)
setup_observability(app, settings)


@app.exception_handler(repository.NoContentError)
async def _no_content(request, exc: repository.NoContentError):
    """A paper item has no file (P108-S6): every content path says so
    explicitly instead of a 404 or 500."""
    return JSONResponse(
        status_code=409,
        content={"detail": repository.NoContentError.MESSAGE, "error": "no_content"},
    )


@app.exception_handler(FolderAccessDeniedError)
async def _folder_access_denied(request, exc: FolderAccessDeniedError):
    """Filing into or moving to a folder the caller may not read: 403 like
    folder-service's own answer, not an unhandled 500 (P105-S48)."""
    return JSONResponse(status_code=403, content={"detail": "Kein Zugriff auf den Zielordner"})


# Trusted service reads (P94-S3, user decision 2026-11-24): a service that
# reads as itself - an indexer, an event handler, a migration - may read any
# document, so it can't be locked out by a narrowed resource (a teamspace
# folder doesn't inherit "everyone") and fail forever in a redelivery loop.
# A service acting for a user (`X-DMS-On-Behalf-Of`) is checked as before;
# writes are never trusted. The gateway strips client-sent `X-DMS-*` headers
# and sets the principal from the token, so a user can't claim a service
# name.
_on_behalf_of: ContextVar[str] = ContextVar("dms_on_behalf_of", default="")
# Extra fields of a `document.metadata.updated` event when the change came
# from elsewhere than the form (P108-S7b: `{"source": "office_properties"}`).
_metadata_source: ContextVar[dict | None] = ContextVar("dms_metadata_source", default=None)


class _OnBehalfOfMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        value = ""
        for name, raw in scope.get("headers", []):
            if name == b"x-dms-on-behalf-of":
                value = raw.decode("latin-1").strip()
                break
        token = _on_behalf_of.set(value)
        try:
            await self.app(scope, receive, send)
        finally:
            _on_behalf_of.reset(token)


app.add_middleware(_OnBehalfOfMiddleware)


def _is_trusted_service_reader(x_dms_principal: str) -> bool:
    return x_dms_principal in SERVICE_PRINCIPALS and not _on_behalf_of.get()


async def _readable_documents(x_dms_principal: str, document_ids: list[str]) -> dict[str, bool]:
    """`document.read` for many documents in one call - all of them for a
    service reading as itself (see above)."""
    if _is_trusted_service_reader(x_dms_principal):
        return dict.fromkeys(document_ids, True)
    return await app.state.permission_client.check_batch(
        principal_id=x_dms_principal,
        resource_ids=document_ids,
        permission="document.read",
        access_type="read",
    )


# Sensor concept (10.1): must run at module level, right after `app` is
# constructed - see `bootstrap_http_sensors`'s docstring for why this can't
# move into `lifespan` (FastAPI forbids adding middleware once the app has
# started). Returns a `SensorConfigProxy`, not a connected client - the
# actual `SensorConfigClient` is still constructed fresh inside `lifespan`
# on every startup (`SensorConfigProxy`'s docstring: its httpx client can't
# outlive the event loop it was first used on). `sensor_registry` is shared
# with document-service's own pre-existing pilot sensors below (one
# registry per service).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
upload_duration_sensor, active_documents_gauge = metrics.build_sensor_registry(sensor_registry)
metrics.build_scrape_sensors(sensor_registry, app)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


async def publish_event(
    event_type: str,
    subject: str,
    payload: dict,
    actor: str | None = None,
    on_behalf_of: str | None = None,
) -> None:
    """`on_behalf_of` (P85-S2, ADR 0240): set when a service acted for a user -
    then `actor` is the service, the same meaning the field has for
    delegations (who acted, for whom)."""
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
        on_behalf_of=on_behalf_of,
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


async def _resolve_content_type(session: AsyncSession, data: bytes) -> str:
    """Sniffing instead of an unchecked client header (P5d-S1) + comparison
    against the admin-editable format whitelist. Called before the virus
    scan - a format rejected outright doesn't need to bother the scan
    service first."""
    content_type = sniff_content_type(data)
    config = await repository.get_upload_config(session)
    if config.allowed_content_types and content_type not in config.allowed_content_types:
        raise HTTPException(
            status_code=400,
            detail=f"Content-Type {content_type!r} ist nicht in der erlaubten Formatliste",
        )
    return content_type


async def _resolve_deletion_reason_required(
    session: AsyncSession, object_type_id: int | None
) -> bool:
    """Deletion reason requirement (5.2a): installation-wide default from
    `RetentionConfig`, overridable per object type via
    `deletion_reason_required_override` (tri-state, same pattern as
    `kennzeichen_display_override`)."""
    config = await repository.get_retention_config(session)
    if object_type_id is not None:
        object_type = await app.state.object_type_client.get(object_type_id)
        if (
            object_type is not None
            and object_type.get("deletion_reason_required_override") is not None
        ):
            return object_type["deletion_reason_required_override"]
    return config.deletion_reason_required


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


@app.get("/metrics")
async def get_metrics() -> Response:
    """Prometheus exposition of the two in-house sensors (10.1, P11-S1) -
    scraped by `monitoring-service`, not directly by Prometheus."""
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


@app.get("/upload-config", response_model=UploadConfigOut)
async def get_upload_config(session: AsyncSession = Depends(get_session)) -> UploadConfigOut:
    config = await repository.get_upload_config(session)
    await session.commit()
    return config


async def _require_document_config_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 3) - this service's own settings
    pages (`upload-config`/`export-config`/`audit-trace-config`/`audit-
    trace-role-overrides`/`share-link-config`) previously had NO permission
    check of any kind - anyone with network access to the gateway could
    change them. One shared capability `admin.document_config` (role
    "domain-admin-document-config") covers all of them, rather than one
    capability per settings page - these are all installation-wide
    configuration knobs owned by this one service, the same "one capability
    per owning service/domain, not per page" principle already established
    by `admin.object_config` (workflow-service's process definitions AND,
    since this same session, object-type-service's own object types/
    layouts/kennzeichen-config, see `docs/services/object-type-service.md`).
    Deliberately a NEW, separate domain from `admin.retention` (see
    `_require_retention_permission` below) - retention/disposal policy is a
    materially different, more legally significant concern than upload/
    export/audit-trace/share-link technical settings, matching this
    project's own precedent for splitting rather than lumping domains
    (e.g. `admin.legal_hold` vs. `admin.deletion` vs. `admin.records_
    quarantine`, all separately gated)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.document_config"
    ):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Dokumentendienst-Konfiguration'",
        )


@app.put("/upload-config", response_model=UploadConfigOut)
async def put_upload_config(
    body: UploadConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> UploadConfigOut:
    await _require_document_config_permission(x_dms_principal)
    config = await repository.update_upload_config(
        session, allowed_content_types=body.allowed_content_types
    )
    await session.commit()
    return config


@app.get("/audit-trace-config", response_model=AuditTraceConfigOut)
async def get_audit_trace_config(
    session: AsyncSession = Depends(get_session),
) -> AuditTraceConfigOut:
    config = await repository.get_audit_trace_config(session)
    await session.commit()
    return config


@app.put("/audit-trace-config", response_model=AuditTraceConfigOut)
async def put_audit_trace_config(
    body: AuditTraceConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> AuditTraceConfigOut:
    await _require_document_config_permission(x_dms_principal)
    config = await repository.update_audit_trace_config(
        session, log_viewed=body.log_viewed, log_downloaded=body.log_downloaded
    )
    await session.commit()
    return config


@app.get("/audit-trace-role-overrides", response_model=list[AuditTraceRoleOverrideOut])
async def list_audit_trace_role_overrides(
    session: AsyncSession = Depends(get_session),
) -> list[AuditTraceRoleOverrideOut]:
    overrides = await repository.list_role_overrides(session)
    await session.commit()
    return overrides


@app.put("/audit-trace-role-overrides/{role}", response_model=AuditTraceRoleOverrideOut)
async def put_audit_trace_role_override(
    role: str,
    body: AuditTraceRoleOverrideIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> AuditTraceRoleOverrideOut:
    await _require_document_config_permission(x_dms_principal)
    # P66-S1: previously accepted any free-text role name with no existence
    # check at all - closes the gap this service's own docs already named
    # ("the same existing gap as for every other role name in the system").
    if not await app.state.auth_client.realm_role_exists(role):
        raise HTTPException(
            status_code=422, detail=f"Rolle {role!r} existiert nicht als Keycloak-Realm-Rolle"
        )
    override = await repository.upsert_role_override(
        session, role, log_viewed=body.log_viewed, log_downloaded=body.log_downloaded
    )
    await session.commit()
    return override


@app.delete("/audit-trace-role-overrides/{role}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_audit_trace_role_override(
    role: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_document_config_permission(x_dms_principal)
    try:
        await repository.delete_role_override(session, role)
        await session.commit()
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/documents/due-for-archival", response_model=list[DocumentOut])
async def list_documents_due_for_archival(
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    """Internal call from `archival-service` (5.6, since P7-S3) - candidates
    for the next poll tick."""
    return await repository.list_due_for_archival(session)


@app.post("/documents/{document_id}/archive-request", response_model=DocumentOut)
async def request_document_archive(
    document_id: str, session: AsyncSession = Depends(get_session)
) -> DocumentOut:
    """Manual records disposal trigger (5.6) - sets `archive_after` to now,
    if not already due."""
    try:
        document = await repository.request_archive(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    return document


@app.get("/documents/{document_id}/archive-status", response_model=ArchiveStatusOut)
async def get_document_archive_status(
    document_id: str, session: AsyncSession = Depends(get_session)
) -> ArchiveStatusOut:
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ArchiveStatusOut(
        document_id=document.id,
        archive_after=document.archive_after,
        archived_at=document.archived_at,
        archive_format=document.archive_format,
        dehydrated_at=document.dehydrated_at,
    )


@app.get("/documents/{document_id}/has-active-hold", response_model=HasActiveHoldOut)
async def get_document_has_active_hold(
    document_id: str, session: AsyncSession = Depends(get_session)
) -> HasActiveHoldOut:
    """Internal call from `archival-service` (5.6) - an active legal hold
    (5.2) blocks the dehydration step, not the creation of the archive copy
    itself."""
    return HasActiveHoldOut(has_active_hold=await repository.has_active_hold(session, document_id))


@app.get("/documents/{document_id}/has-active-quarantine", response_model=HasActiveQuarantineOut)
async def get_document_has_active_quarantine(
    document_id: str, session: AsyncSession = Depends(get_session)
) -> HasActiveQuarantineOut:
    """Records quarantine (14.2, post-roadmap phase 31 session 5, ADR 0116) -
    deliberately ungated, same rationale as `has-active-hold` above: a
    document's own quarantine status is not itself restricted-visibility
    content, only the ABILITY TO SEE/LIST quarantined documents in bulk is
    (see `GET /records-quarantine`)."""
    return HasActiveQuarantineOut(
        has_active_quarantine=await repository.has_active_quarantine(session, document_id)
    )


async def _require_disposal_callback_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 2) - the three disposal callbacks
    below previously had NO caller check at all, relying purely on network
    topology (only `archival-service` is expected to reach them). Checks the
    new capability `document.disposal_callback` (role "domain-archival-
    service") - deliberately NOT in the "everyone" group, same rationale as
    `_require_legal_hold_permission` above: this is a machine-to-machine
    callback with exactly one legitimate caller, not a regular business
    action. `archival-service` asserts a fixed service identity
    (`X-DMS-Principal: archival-service`, see `DocumentClient` there) since
    these calls have no natural per-request human principal, same pattern
    already used for `notification-service`'s `reporting-service-scheduler`
    and `virus-scan-service`'s `document-service` identity in this same
    session. NOTE: `case-service`'s analogous `PUT /cases/{id}/archived`
    callback was examined against this same finding and deliberately left
    ungated - it already has its own explicit architecture decision (ADR
    0070) with the identical "pure machine-to-machine, network topology is
    the trust boundary" rationale this session is otherwise moving away
    from; revisiting that decision is a separate scope question, not
    silently folded into this fix."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "document.disposal_callback"
    ):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Berechtigung 'Aussonderungs-Callback'",
        )


@app.put("/documents/{document_id}/archived", response_model=DocumentOut)
async def mark_document_archived(
    document_id: str,
    payload: MarkArchivedRequest,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Callback from `archival-service` once the archive copy has been
    verified (5.6). Gated since Post-Roadmap Phase 38 Session 2, see
    `_require_disposal_callback_permission`."""
    await _require_disposal_callback_permission(x_dms_principal)
    try:
        document = await repository.mark_archived(
            session, document_id, archive_format=payload.archive_format
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.archived",
        document_id,
        {"archive_format": payload.archive_format},
        actor="system:archival-service",
    )
    return document


@app.put("/documents/{document_id}/dehydrated", response_model=DocumentOut)
async def mark_document_dehydrated(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Callback from `archival-service` after the live storage copy was
    removed once the transition period expired (5.6). Gated since
    Post-Roadmap Phase 38 Session 2, see
    `_require_disposal_callback_permission`."""
    await _require_disposal_callback_permission(x_dms_principal)
    try:
        document = await repository.mark_dehydrated(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event("document.dehydrated", document_id, {}, actor="system:archival-service")
    return document


@app.put("/documents/{document_id}/rehydrated", response_model=DocumentOut)
async def mark_document_rehydrated(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Callback from `archival-service` after successful retrieval (5.6).
    Gated since Post-Roadmap Phase 38 Session 2, see
    `_require_disposal_callback_permission`."""
    await _require_disposal_callback_permission(x_dms_principal)
    try:
        document = await repository.mark_rehydrated(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event("document.rehydrated", document_id, {}, actor="system:archival-service")
    return document


async def _check_reference_attributes(
    session: AsyncSession,
    object_type: dict | None,
    attributes: dict,
    *,
    x_dms_principal: str = "",
) -> list[str]:
    """P64-S1 (4.5): existence check for `type: "reference"` attributes
    that also declare `reference_target` (`"document"`/`"folder"`, see
    `object_type_service.repository._validate_reference_targets`). The
    value's own SHAPE (non-empty string) is already checked by
    `object_type_client.validate()` via `dms_constraint_engine`, which
    stays a pure, stateless library with no DB/HTTP access (ADR 0003) and
    therefore cannot check existence itself - this is the caller-side half
    of that split, same division of labor `allowed_parent_types`/
    `kennzeichen_format` already have between object-type-service
    (shape/config) and the calling service (instance data). An attribute
    with no `reference_target` declared is left entirely unchecked, the
    same pre-existing, still-supported behavior as before P64-S1."""
    if not object_type:
        return []
    errors: list[str] = []
    for attribute in object_type.get("attributes") or []:
        if attribute.get("type") != "reference" or attribute.get("reference_target") is None:
            continue
        name = attribute.get("name")
        value = attributes.get(name)
        if not value:
            continue
        target = attribute["reference_target"]
        if target == "document":
            exists = await repository.document_exists(session, value)
        else:
            exists = (
                await app.state.folder_client.get(value, x_dms_principal=x_dms_principal)
                is not None
            )
        if not exists:
            errors.append(f"Attribut {name!r} referenziert {target} {value!r}, das nicht existiert")
    return errors


# Restores put existing data back; a structure rule changed since must not
# make that impossible (ADR 0255, Decision 3).
_STRUCTURE_EXEMPT_PRINCIPALS = frozenset({"archival-service"})


async def _check_document_structure(
    *,
    parent_folder: dict | None,
    folder_id: str | None,
    object_type_id: int | None,
    context: str,
) -> int | None:
    """Parent-side filing-structure check for one new or moved document
    (P91-S2a, ADR 0255): "enforce" refuses with 422, "report" logs and lets it
    through. Returns the folder class's default document type when the
    document is untyped and the default applies."""
    result = await app.state.object_type_client.check_structure(
        parent_object_type_id=parent_folder["object_type_id"] if parent_folder else None,
        parent_is_root=folder_id is None or folder_id == "root",
        child_object_type_id=object_type_id,
    )
    errors = result["errors"]
    if errors:
        mode = result["enforcement"]
        if mode == "enforce":
            raise HTTPException(status_code=422, detail={"errors": errors})
        logger.warning("structure_violation (%s, %s mode): %s", context, mode, "; ".join(errors))
        return None
    return result.get("default_object_type_id")


async def _type_fits(
    parent_folder: dict | None, folder_id: str | None, object_type_id: int
) -> bool:
    """Whether a document of this type may go into this folder without any
    structure objection (whatever the enforcement mode)."""
    result = await app.state.object_type_client.check_structure(
        parent_object_type_id=parent_folder["object_type_id"] if parent_folder else None,
        parent_is_root=folder_id is None or folder_id == "root",
        child_object_type_id=object_type_id,
    )
    return not result["errors"]


async def _einvoice_type_id() -> int | None:
    """The type marked for e-invoices; a failing lookup means none (an
    upload never fails because of it)."""
    try:
        object_type = await app.state.object_type_client.einvoice_type()
    except Exception:  # noqa: BLE001 - a convenience, never a reason to fail
        logger.warning("e-invoice type lookup failed", exc_info=True)
        return None
    return object_type["id"] if object_type else None


async def _record_einvoice(
    session: AsyncSession, document_id: str, version_number: int, invoice
) -> None:
    """Stores what was read from an invoice; a failure is logged, the upload
    stands."""
    try:
        await einvoices.save(session, document_id, version_number, invoice)
        await session.commit()
    except Exception:  # noqa: BLE001
        await session.rollback()
        logger.warning(
            "e-invoice of %s v%s not recorded", document_id, version_number, exc_info=True
        )


_REPORT_ITEM_LIMIT = 500


async def _require_object_config_permission(x_dms_principal: str) -> None:
    """The filing structure is object-type configuration (ADR 0255): its
    report and bulk retyping need the capability that edits the types."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.object_config"):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Objekttyp-/Workflow-Konfiguration'",
        )


async def _load_structure_inputs(documents: list[dict]) -> tuple[dict, dict, dict]:
    types = await app.state.object_type_client.list_object_types()
    config = await app.state.object_type_client.get_structure_config()
    folder_ids = sorted({d["folder_id"] for d in documents if d["folder_id"] not in (None, "root")})
    folder_types = await app.state.folder_client.folder_types(folder_ids)
    return {t["id"]: t for t in types}, config, folder_types


@app.get("/structure/conformity")
async def get_structure_conformity(
    x_dms_principal: str = Header(default=""),
    limit: int = _REPORT_ITEM_LIMIT,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Every document outside the trash measured against its folder's class
    (P91-S2b), independent of the enforcement mode. folder-service has the
    folders' half."""
    await _require_object_config_permission(x_dms_principal)
    documents = await repository.list_active_documents_for_structure(session)
    types_by_id, config, folder_types = await _load_structure_inputs(documents)
    report = structure_report.document_report(
        documents, folder_types, types_by_id, config, limit=max(1, min(limit, 5000))
    )
    return {"enforcement": config["enforcement"], **report}


@app.post("/documents/retype", response_model=DocumentRetypeResult)
async def retype_documents(
    payload: DocumentRetypeRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentRetypeResult:
    """Bulk retype (P91-S2b, ADR 0255 Decision 4) - documents could not change
    type at all before. A document gets the type if, with it, it fits its
    folder on both sides, whatever the enforcement mode. Required attributes
    aren't demanded (the report lists them); retention, archival and
    classification defaults of the new type are not applied retroactively,
    and no reference number is assigned."""
    await _require_object_config_permission(x_dms_principal)
    ids = list(dict.fromkeys(payload.document_ids))
    rows = {
        d["id"]: d
        for d in await repository.list_active_documents_for_structure(session)
        if d["id"] in set(ids)
    }
    types_by_id, config, folder_types = await _load_structure_inputs(list(rows.values()))
    new_type = types_by_id.get(payload.object_type_id) if payload.object_type_id else None
    if payload.object_type_id is not None and (
        new_type is None or new_type["applies_to"] != "document"
    ):
        raise HTTPException(status_code=422, detail="object_type_id ist kein Dokumenttyp")
    updated: list[str] = []
    failed: list[DocumentRetypeFailure] = []
    for document_id in ids:
        row = rows.get(document_id)
        if row is None:
            failed.append(DocumentRetypeFailure(id=document_id, errors=["Dokument unbekannt"]))
            continue
        problems = structure_report.evaluate_document(
            row, folder_types, types_by_id, config, object_type_id=payload.object_type_id
        )
        placement = [m for p in problems if p["kind"] == "placement" for m in p["messages"]]
        if placement:
            failed.append(DocumentRetypeFailure(id=document_id, errors=placement))
            continue
        try:
            await _require_document_permission(x_dms_principal, document_id, access_type="write")
        except HTTPException:
            failed.append(DocumentRetypeFailure(id=document_id, errors=["Keine Schreibrechte"]))
            continue
        document = await repository.get_document(session, document_id)
        document.object_type_id = payload.object_type_id
        if new_type is not None:
            # The new type's computed attributes (P102-S4, ADR 0276).
            document.attributes = compute_attributes(
                new_type.get("attributes") or [], document.attributes or {}
            )
        updated.append(document_id)
    await session.commit()
    for document_id in updated:
        await publish_event(
            "document.metadata.updated",
            subject=document_id,
            payload={"title": rows[document_id]["title"], "changed_fields": ["object_type_id"]},
            actor=identity.actor,
        )
    return DocumentRetypeResult(updated=updated, failed=failed)


def _retention_from(provenance: dict | None, days: int) -> datetime | None:
    """The type's retention period as a date (5.2). An imported record counts
    from its original date (P105-S3, ADR 0283 Decision 3), not from the day
    of the import. A period that ran out already in the legacy system is set
    to the import plus `import_expired_retention_grace_days`: the records
    office reviews it through the ordinary deletion reminder instead of the
    next poll trashing it straight after the migration. A test run's records
    keep no retention at all, so discarding them is never blocked by it."""
    now = datetime.now(UTC)
    if provenance_fields.is_test(provenance):
        return None
    original = provenance_fields.original_date(provenance)
    if original is None:
        return now + timedelta(days=days)
    due = original + timedelta(days=days)
    if due <= now:
        return now + timedelta(days=settings.import_expired_retention_grace_days)
    return due


async def _prepare_document_fields(
    session: AsyncSession,
    *,
    title: str,
    folder_id: str | None,
    object_type_id: int | None,
    attributes: str | None,
    derived_from_document_id: str | None,
    derived_from_version_number: int | None,
    x_dms_principal: str = "",
    draft: bool = False,
    embedded_metadata: dict[str, str] | None = None,
    check_structure: bool = False,
    einvoice_type_id: int | None = None,
    provenance: dict | None = None,
) -> tuple[dict, datetime | None, datetime | None, str | None, int | None]:
    """Shared validation/derivation for every document creation path -
    identical for `POST /documents` and `POST /documents/
    from-quarantine-release` (2.5, P15-S2), which differ only in the scan
    step. `draft` (post-roadmap phase 31 session 2, ADR 0113) skips the
    reference-number assignment below entirely - the document instead
    stays unregistered until `POST /documents/{id}/register` is called."""
    try:
        parsed_attributes = json.loads(attributes) if attributes else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="attributes ist kein gültiges JSON") from exc
    parsed_attributes.pop(KENNZEICHEN_ATTRIBUTE, None)

    if derived_from_document_id is not None:
        if derived_from_version_number is None:
            raise HTTPException(
                status_code=400,
                detail="derived_from_version_number ist Pflicht, wenn "
                "derived_from_document_id gesetzt ist",
            )
        try:
            await repository.get_version(
                session, derived_from_document_id, derived_from_version_number
            )
        except repository.NotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    parent_folder = None
    if folder_id is not None:
        parent_folder = await app.state.folder_client.get(
            folder_id, x_dms_principal=x_dms_principal
        )
        if parent_folder is None:
            raise HTTPException(status_code=400, detail=f"folder_id {folder_id!r} unbekannt")

    # Filing structure (P91-S2a, ADR 0255): only `POST /documents` asks;
    # quarantine release and redaction copies derive from existing documents
    # and stay exempt. A defaulted document skips the attribute checks, like
    # a template-applied folder: its required attributes come later.
    defaulted = False
    # E-invoices (P103-S2, ADR 0280): a recognized invoice uploaded without a
    # type gets the e-invoice type - only where the filing structure has no
    # objection at all, so a default never creates a violation. Like a folder
    # default, its required attributes may come later.
    if (
        check_structure
        and object_type_id is None
        and einvoice_type_id is not None
        and await _type_fits(parent_folder, folder_id, einvoice_type_id)
    ):
        object_type_id = einvoice_type_id
        defaulted = True
    if check_structure:
        default_type_id = await _check_document_structure(
            parent_folder=parent_folder,
            folder_id=folder_id,
            object_type_id=object_type_id,
            context=f"upload {title!r}",
        )
        if object_type_id is None and default_type_id is not None:
            object_type_id = default_type_id
            defaulted = True

    retention_until: datetime | None = None
    archive_after: datetime | None = None
    classification_level: str | None = None
    if object_type_id is not None:
        object_type = await app.state.object_type_client.get(object_type_id)

        async def _validate(candidate: dict) -> list:
            return await app.state.object_type_client.validate(
                object_type_id,
                name=title,
                attributes=candidate,
                parent_object_type_id=parent_folder["object_type_id"] if parent_folder else None,
                parent_is_root=folder_id is None or folder_id == "root",
            )

        # Embedded metadata (P90-S5, ADR 0258): the file's own properties fill
        # attributes per the type's mappings. If the merged values break the
        # type's rules (a pattern, a length, an allowed value), the upload goes
        # ahead with what the uploader sent instead: a file property is a
        # suggestion, never a reason to reject an upload. Since P103-S2 the
        # test is "adds no error": a required attribute no mapping fills
        # (allowed to stay empty on a defaulted e-invoice) no longer throws
        # away the values that were mapped.
        mappings = (object_type or {}).get("metadata_mappings") or []
        if embedded_metadata and mappings:
            merged, applied = apply_metadata_mappings(
                parsed_attributes, embedded_metadata, mappings
            )
            if applied:
                merged.pop(KENNZEICHEN_ATTRIBUTE, None)
                merged_errors = await _validate(merged)
                if not merged_errors or set(merged_errors) <= set(
                    await _validate(parsed_attributes)
                ):
                    parsed_attributes = merged
                else:
                    logger.info(
                        "embedded metadata for %s not applied: fails validation",
                        ", ".join(applied),
                    )

        # Computed attributes (P102-S4, ADR 0276): `/validate` sets them from
        # their expressions; what the uploader sent for them is replaced.
        checked = await app.state.object_type_client.validate_full(
            object_type_id,
            name=title,
            attributes=parsed_attributes,
            parent_object_type_id=parent_folder["object_type_id"] if parent_folder else None,
            parent_is_root=folder_id is None or folder_id == "root",
        )
        parsed_attributes = checked["attributes"]
        errors = [] if defaulted else checked["errors"]
        if errors:
            raise HTTPException(status_code=400, detail={"errors": errors})

        if not draft:
            try:
                kennzeichen = await app.state.object_type_client.next_kennzeichen(
                    object_type_id, parsed_attributes
                )
            except MissingKennzeichenAttributeError as exc:
                if not defaulted:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                # A defaulted document gets its number once the attributes the
                # format needs are filled in (the existing registration path).
                kennzeichen = None
            if kennzeichen is not None:
                parsed_attributes[KENNZEICHEN_ATTRIBUTE] = kennzeichen

        # Retention (5.2, since P7-S1): type default translated once into a
        # concrete date, no manual entry needed at creation time (can be
        # overridden at any time afterwards via PUT .../retention).
        reference_errors = await _check_reference_attributes(
            session, object_type, parsed_attributes, x_dms_principal=x_dms_principal
        )
        if reference_errors:
            raise HTTPException(status_code=422, detail={"errors": reference_errors})
        if object_type and object_type.get("default_retention_days") is not None:
            retention_until = _retention_from(provenance, object_type["default_retention_days"])
        # Records disposal (5.6, since P7-S3): independent of retention_until,
        # complementary to the regular retention period (see docstring above).
        # A test import's records are never handed to the archive (P105-S3).
        if (
            object_type
            and object_type.get("default_archive_after_days") is not None
            and not provenance_fields.is_test(provenance)
        ):
            archive_after = datetime.now(UTC) + timedelta(
                days=object_type["default_archive_after_days"]
            )
        # Classification level (14.2, post-roadmap phase 31 session 3, ADR
        # 0114): a seed/default copied once, exactly like retention/archive
        # above - not an ongoing constraint. The object type's own field
        # (and its `applies_to=="document"`-only validation) is unchanged.
        if object_type:
            classification_level = object_type.get("classification_level")

    return parsed_attributes, retention_until, archive_after, classification_level, object_type_id


async def _persist_new_document(
    session: AsyncSession,
    *,
    data: bytes,
    filename: str,
    content_type: str | None,
    title: str,
    created_by: str,
    folder_id: str | None,
    object_type_id: int | None,
    attributes: dict,
    derived_from_document_id: str | None,
    derived_from_version_number: int | None,
    originating_case_id: str | None,
    retention_until: datetime | None,
    archive_after: datetime | None,
    event_type: str = "document.created",
    extra_event_payload: dict | None = None,
    draft: bool = False,
    classification_level: str | None = None,
    derivation_type: str | None = None,
    provenance: dict | None = None,
    version_provenance: dict | None = None,
) -> Document:
    # License limit block (concept 9.3, Post-Roadmap Phase 42 Session 2) -
    # unlike the "documents" dimension (only checked at the two genuine
    # new-upload endpoints, deliberately not here since redaction/quarantine-
    # release routes both funnel through this same helper), "storage_gb"
    # measures bytes, not document rows - every caller of this helper adds a
    # brand-new object to storage, so the check belongs here once rather than
    # duplicated at each of the three call sites (and automatically covers
    # any future caller too).
    if await app.state.license_limit_client.is_exceeded("storage_gb"):
        raise HTTPException(status_code=403, detail="Speicherlimit der Lizenz überschritten")
    # Storage quota of the filing area (P102-S7, ADR 0278).
    quota = await _enforce_quota(session, folder_id, len(data), created_by)

    checksum = compute_checksum(data)
    document_id = str(uuid.uuid4())
    key = _object_key(document_id, checksum)
    await app.state.storage.upload(key, data, content_type, retain_until=retention_until)

    document = await repository.create_document(
        session,
        document_id=document_id,
        title=title,
        filename=filename,
        content_type=content_type,
        size_bytes=len(data),
        checksum_sha256=checksum,
        storage_object_key=key,
        folder_id=folder_id,
        object_type_id=object_type_id,
        attributes=attributes,
        created_by=created_by,
        derived_from_document_id=derived_from_document_id,
        derived_from_version_number=derived_from_version_number,
        originating_case_id=originating_case_id,
        retention_until=retention_until,
        archive_after=archive_after,
        draft=draft,
        classification_level=classification_level,
        derivation_type=derivation_type,
        provenance=provenance,
        version_provenance=version_provenance,
    )
    await session.commit()

    # Real per-document RBAC resource (Post-Roadmap Phase 39 Session 4, ADR
    # 0154), mirroring `case-service`'s identical pattern for cases (ADR
    # 0144). `parent_id=folder_id or "root"` so the document's node inherits
    # its containing folder's (or root's) existing role assignments by
    # default - preserving today's de-facto behavior - while still letting
    # an admin narrow a SPECIFIC document's own `RoleAssignment`s afterward
    # via the already-generic `POST /role-assignments`. The SYNCHRONOUS
    # `POST /resources` call (not just the event below) is deliberate: the
    # caller may immediately act on `document_id` (every permission check
    # below now checks `resource_id=document_id`, and an unregistered
    # resource_id denies everyone outright) - a purely event-driven
    # registration would leave exactly that race window open, the same
    # reasoning ADR 0144 gave for cases. `permission-service` is already a
    # hard synchronous dependency of every request via `_require_document_
    # permission`, so this adds no new failure mode.
    await app.state.permission_client.create_resource_node(
        resource_id=document_id, parent_id=folder_id or "root", resource_type="document"
    )
    await _count_quota(session, quota, len(data))
    # Also published for symmetry with `folder-service`/`case-service`'s own
    # structure-event contract and as a self-healing mechanism (see the
    # startup backfill loop in `lifespan`) - a harmless no-op here since the
    # row already exists (`structure_consumer.py`'s handler is idempotent).
    await publish_event(
        "document.resource.created",
        subject=document_id,
        payload={
            "resource_id": document_id,
            "parent_id": folder_id or "root",
            "resource_type": "document",
        },
        actor=created_by,
    )

    event_payload = {
        "title": title,
        "created_by": created_by,
        "folder_id": folder_id,
        "draft": draft,
        # P92-S1 (ADR 0248): lets consumers that only care about some formats
        # (signature-service's incoming-signature check) skip a download.
        "version_number": document.current_version_number,
        "content_type": content_type,
        "filename": filename,
    }
    if derived_from_document_id is not None:
        event_payload["derived_from_document_id"] = derived_from_document_id
    if provenance is not None:
        # Imported (P105-S2): audit shows where the record came from.
        event_payload["provenance"] = provenance
    if extra_event_payload:
        event_payload.update(extra_event_payload)
    await publish_event(event_type, subject=document_id, payload=event_payload, actor=created_by)
    return document


async def _reject_during_maintenance(x_dms_maintenance_active: str) -> None:
    """Maintenance mode (4.8), Category A request-triggered cascading writes
    (Phase 51 Session 4, ADR 0152) - same helper shape and message as
    `workflow-service`'s own `_reject_during_maintenance` (P6-S6), reading
    the header the gateway already forwards on the inbound request rather
    than an extra `permission-service` round trip. Guards the few endpoints
    here that cascade into another service's write path (`create_document`/
    `checkin_version` into virus-scan-service/storage-service,
    `redact_document` into rendering-service) - the primary CRUD paths'
    OWN local-only writes are not separately gated here, matching ADR
    0152's own scoping (system-wide write prevention beyond the gateway is
    explicitly out of scope, only cross-service cascades are)."""
    if x_dms_maintenance_active.lower() == "true":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Systemweite Notfallsperre aktiv - Wartungsmodus",
        )


async def _require_document_permission(
    x_dms_principal: str, resource_id: str, *, access_type: str
) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 4, ADR 0149) - unlike the
    handful of "sensitive" endpoints already gated by the shared
    `PermissionServiceClient.check` below (share links, WebDAV edit
    tokens, redaction, exports), the PRIMARY document paths (`POST
    /documents`, `GET /documents/{id}`, `.../content`, `PATCH`, check-in,
    trash/restore, listing) previously had NO permission check at all.
    Checks the same generic `document.read`/`document.write` capabilities
    against the same resource tree, now granted to "everyone" (preserving
    default openness for ordinary, non-teamspace documents) while a
    teamspace's root folder deliberately does NOT inherit that grant
    (`inherit=False`) - only its own members' existing per-member role
    assignment (ADR 0043) applies there. See `docs/adr/0149-teamspace-
    permission-anchoring-broad-rbac-retrofit.md`. `401` without a
    principal header, `403` without the permission; callers resolve `404`
    (unknown resource) themselves first, same ordering already
    established by those other `check()` call sites. Since Post-Roadmap
    Phase 39 Session 4 (ADR 0154), most callers pass an EXISTING document's own
    `resource_id` (`document.id`) rather than its containing folder's -
    only `POST /documents` (no document exists yet) and a move's
    destination-folder check still pass a folder `resource_id`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if access_type == "read" and _is_trusted_service_reader(x_dms_principal):
        return
    allowed = (
        await app.state.permission_client.check(
            principal_id=x_dms_principal,
            resource_id=resource_id,
            permission="document.read",
            access_type="read",
        )
        if access_type == "read"
        else await app.state.permission_client.check(
            principal_id=x_dms_principal,
            resource_id=resource_id,
            permission="document.write",
            access_type="write",
        )
    )
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Fehlende Berechtigung 'document.{access_type}' auf {resource_id!r}",
        )


# Derivation reasons a client may name on upload (P92-S4, ADR 0248 Decision 2):
# a detached signature (`.p7s`) stored next to the document it signs, and the
# content extracted from an enveloping signature (`.p7m`). "redaction" stays
# internal to the redaction endpoint.
CLIENT_DERIVATION_TYPES = frozenset({"signature", "signed_content", "batch_split"})
# Batch scanning (P103-S2b, ADR 0281): how blank pages act; ocr-service
# splits the scan after the upload. Only for formats it can page through.
BATCH_SPLIT_MODES = frozenset({"simplex", "duplex", "separator"})
BATCH_SPLIT_CONTENT_TYPES = frozenset({"application/pdf", "image/tiff"})


@app.post(
    "/documents",
    openapi_extra=PUBLIC,
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    folder_id: str | None = Form(None),
    object_type_id: int | None = Form(None),
    attributes: str | None = Form(None),
    derived_from_document_id: str | None = Form(None),
    derived_from_version_number: int | None = Form(None),
    originating_case_id: str | None = Form(None),
    draft: bool = Form(False),
    derivation_type: str | None = Form(None),
    batch_split: str | None = Form(None),
    provenance: str | None = Form(None),
    version_provenance: str | None = Form(None),
    x_dms_principal: str = Header(default=""),
    x_dms_maintenance_active: str = Header(default="false"),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    actor_created_by = identity.actor
    # Provenance of an imported record (P105-S2, ADR 0283): import-service only.
    document_provenance = provenance_fields.parse(provenance, identity.principal)
    first_version_provenance = provenance_fields.parse(
        version_provenance, identity.principal, field="version_provenance"
    )
    if batch_split is not None:
        if batch_split not in BATCH_SPLIT_MODES:
            raise HTTPException(
                status_code=422,
                detail=f"batch_split muss einer von {sorted(BATCH_SPLIT_MODES)} sein",
            )
        if derived_from_document_id is not None:
            raise HTTPException(
                status_code=422, detail="Ein abgeleitetes Dokument ist kein Stapelscan"
            )
    if derivation_type is not None:
        if derivation_type not in CLIENT_DERIVATION_TYPES:
            raise HTTPException(
                status_code=422,
                detail=f"derivation_type muss einer von {sorted(CLIENT_DERIVATION_TYPES)} sein",
            )
        if derived_from_document_id is None:
            raise HTTPException(
                status_code=422, detail="derivation_type verlangt derived_from_document_id"
            )
    # Sensor "document.upload.duration" (10.1, P11-S1): start time is only
    # captured if the sensor is currently active - when disabled, even this
    # minimal overhead is avoided entirely.
    upload_sensor = app.state.upload_duration_sensor
    upload_started_at = time.monotonic() if upload_sensor.is_active() else None

    # RBAC (Post-Roadmap Phase 38 Session 4, ADR 0149) - `create_document`
    # previously had NO permission check of the CALLER at all (`created_by`
    # is a client-supplied body field, not an authenticated identity - a
    # separate, deliberately out-of-scope gap noted throughout P38-S2/S3,
    # now closed as part of this session's broad retrofit). Checks
    # `document.write` on the target folder (or "root") - but only the
    # fast `401`-without-a-principal fail here; the full permission check
    # runs AFTER `_prepare_document_fields` below (existence before
    # permission, same ordering convention as everywhere else this
    # session) so an unknown `folder_id` still resolves its pre-existing
    # `400` instead of being pre-empted by a `403` from an unregistered
    # `ResourceNode`.
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    # Maintenance mode (4.8), Category A (Phase 51 Session 4, ADR 0152):
    # this request-triggered path cascades into virus-scan-service (`.scan`
    # below) and storage-service (`_persist_new_document`) - exactly the
    # kind of write an emergency lockdown exists to stop, previously
    # unchecked here. Reads the already-forwarded gateway header instead of
    # an extra `permission-service` round trip (`is_maintenance_active()`
    # remains for Category B poll loops, which have no inbound request to
    # read a header off) - same pattern `workflow-service` established at
    # P6-S6 (`_reject_during_maintenance`).
    await _reject_during_maintenance(x_dms_maintenance_active)

    # License limit block (concept 9.3, P9-S2): only genuine new creations,
    # not versioning/restoration of existing documents - "doesn't
    # retroactively block existing data, but prevents new creations".
    if await app.state.license_limit_client.is_exceeded("documents"):
        raise HTTPException(status_code=403, detail="Dokumentenlimit der Lizenz überschritten")

    # Read before the field preparation so embedded properties can fill
    # mapped attributes (P90-S5, ADR 0258). Extraction is pure and never
    # raises; the format whitelist below still runs at its usual place.
    data = await file.read()
    sniffed_type = sniff_content_type(data)
    # E-invoices (P103-S2, ADR 0280): read once here; its values join the
    # embedded-metadata sources, and an untyped one may get the e-invoice type.
    invoice = einvoices.read(data, sniffed_type, file.filename)
    einvoice_type_id = (
        await _einvoice_type_id()
        if invoice is not None and object_type_id is None and derived_from_document_id is None
        else None
    )
    embedded = (
        {**extract_embedded_metadata(data, sniffed_type), **einvoices.mapping_values(invoice)}
        if object_type_id is not None or einvoice_type_id is not None
        else None
    )

    (
        parsed_attributes,
        retention_until,
        archive_after,
        classification_level,
        object_type_id,
    ) = await _prepare_document_fields(
        session,
        title=title,
        folder_id=folder_id,
        object_type_id=object_type_id,
        attributes=attributes,
        derived_from_document_id=derived_from_document_id,
        derived_from_version_number=derived_from_version_number,
        x_dms_principal=x_dms_principal,
        draft=draft,
        embedded_metadata=embedded,
        check_structure=identity.principal not in _STRUCTURE_EXEMPT_PRINCIPALS,
        einvoice_type_id=einvoice_type_id,
        provenance=document_provenance,
    )
    await _require_document_permission(x_dms_principal, folder_id or "root", access_type="write")
    if derivation_type is not None:
        # Attaching a signature to, or extracting from, a document needs read
        # access to that document.
        await _require_document_permission(
            x_dms_principal, derived_from_document_id, access_type="read"
        )

    content_type = await _resolve_content_type(session, data)
    if batch_split is not None and content_type not in BATCH_SPLIT_CONTENT_TYPES:
        raise HTTPException(
            status_code=422,
            detail="Nur ein PDF oder TIFF kann als Stapelscan getrennt werden",
        )

    try:
        await app.state.virus_scan_client.scan(
            data=data,
            filename=file.filename or title,
            content_type=content_type,
            document_id=None,
            created_by=actor_created_by,
        )
    except ScanRejectedError as exc:
        raise HTTPException(
            status_code=422, detail={"error": "virus_detected", "threat_name": exc.threat_name}
        ) from exc
    except ScanUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Virenscan-Dienst nicht erreichbar - Upload abgelehnt"
        ) from exc

    document = await _persist_new_document(
        session,
        data=data,
        filename=file.filename or title,
        content_type=content_type,
        title=title,
        created_by=actor_created_by,
        folder_id=folder_id,
        object_type_id=object_type_id,
        attributes=parsed_attributes,
        derived_from_document_id=derived_from_document_id,
        derived_from_version_number=derived_from_version_number,
        originating_case_id=originating_case_id,
        retention_until=retention_until,
        archive_after=archive_after,
        draft=draft,
        classification_level=classification_level,
        derivation_type=derivation_type,
        provenance=document_provenance,
        version_provenance=first_version_provenance,
        extra_event_payload={
            **(
                {
                    "derivation_type": derivation_type,
                    "derived_from_version_number": derived_from_version_number,
                }
                if derivation_type
                else {}
            ),
            # Batch scanning (P103-S2b): ocr-service splits instead of OCR.
            **({"batch_split": batch_split} if batch_split else {}),
        }
        or None,
    )
    if invoice is not None:
        await _record_einvoice(session, document.id, 1, invoice)
    if upload_started_at is not None:
        upload_sensor.observe(time.monotonic() - upload_started_at)
    return document


# --- Paper items (P108-S6, ADR 0292 Decision 3) --------------------------------------------


async def _check_location(location_key: str | None) -> None:
    """A location is a key of the active entries of the value list named by
    `paper_location_value_list`; `None` clears it."""
    if location_key is None:
        return
    entries = await app.state.object_type_client.value_list_entries(
        settings.paper_location_value_list
    )
    if entries is None:
        raise HTTPException(
            status_code=422,
            detail=f"Die Werteliste {settings.paper_location_value_list!r} für Standorte fehlt",
        )
    entry = entries.get(location_key)
    if entry is None or not entry["active"]:
        raise HTTPException(
            status_code=422, detail=f"Standort {location_key!r} ist kein aktiver Eintrag"
        )


@app.post(
    "/documents/paper",
    openapi_extra=BETA,
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_paper_document(
    payload: PaperDocumentIn,
    x_dms_principal: str = Header(default=""),
    x_dms_maintenance_active: str = Header(default="false"),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Registers a paper item: a document without a file, with a title, type,
    attributes and a place in a file like any other. Its content paths
    answer `409` until a scan is checked in as its first version."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    await _reject_during_maintenance(x_dms_maintenance_active)
    if await app.state.license_limit_client.is_exceeded("documents"):
        raise HTTPException(status_code=403, detail="Dokumentenlimit der Lizenz überschritten")
    document_provenance = provenance_fields.parse(
        json.dumps(payload.provenance) if payload.provenance is not None else None,
        identity.principal,
    )
    (
        parsed_attributes,
        retention_until,
        archive_after,
        classification_level,
        object_type_id,
    ) = await _prepare_document_fields(
        session,
        title=payload.title,
        folder_id=payload.folder_id,
        object_type_id=payload.object_type_id,
        attributes=json.dumps(payload.attributes),
        derived_from_document_id=None,
        derived_from_version_number=None,
        x_dms_principal=x_dms_principal,
        draft=payload.draft,
        check_structure=identity.principal not in _STRUCTURE_EXEMPT_PRINCIPALS,
        provenance=document_provenance,
    )
    await _require_document_permission(
        x_dms_principal, payload.folder_id or "root", access_type="write"
    )
    await _check_location(payload.location_key)

    document_id = str(uuid.uuid4())
    document = await repository.create_paper_document(
        session,
        document_id=document_id,
        title=payload.title,
        folder_id=payload.folder_id,
        object_type_id=object_type_id,
        attributes=parsed_attributes,
        created_by=identity.actor,
        location_key=payload.location_key,
        retention_until=retention_until,
        archive_after=archive_after,
        draft=payload.draft,
        classification_level=classification_level,
        provenance=document_provenance,
    )
    await session.commit()
    await app.state.permission_client.create_resource_node(
        resource_id=document_id, parent_id=payload.folder_id or "root", resource_type="document"
    )
    await publish_event(
        "document.resource.created",
        subject=document_id,
        payload={
            "resource_id": document_id,
            "parent_id": payload.folder_id or "root",
            "resource_type": "document",
        },
        actor=identity.actor,
    )
    # No version, content type or file name: the content consumers
    # (rendering, OCR, signatures) skip a paper item.
    event_payload = {
        "title": payload.title,
        "created_by": identity.actor,
        "folder_id": payload.folder_id,
        "draft": payload.draft,
        "medium": "paper",
        "location_key": payload.location_key,
    }
    if document_provenance is not None:
        event_payload["provenance"] = document_provenance
    await publish_event(
        "document.created", subject=document_id, payload=event_payload, actor=identity.actor
    )
    return document


async def _paper_document(session: AsyncSession, document_id: str, principal: str) -> Document:
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(principal, document.id, access_type="write")
    return document


def _paper_error(exc: repository.PaperError) -> HTTPException:
    return HTTPException(status_code=409, detail=str(exc))


@app.put("/documents/{document_id}/location", openapi_extra=BETA, response_model=DocumentOut)
async def move_paper_document(
    document_id: str,
    payload: PaperLocationIn,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Where the paper lies now (`document.paper.moved`)."""
    await _paper_document(session, document_id, x_dms_principal)
    await _check_location(payload.location_key)
    try:
        document, previous = await repository.move_paper(
            session, document_id, location_key=payload.location_key
        )
    except repository.PaperError as exc:
        raise _paper_error(exc) from exc
    await session.commit()
    await publish_event(
        "document.paper.moved",
        subject=document_id,
        payload={"title": document.title, "from": previous, "to": payload.location_key},
        actor=identity.actor,
    )
    return document


@app.post("/documents/{document_id}/lend", openapi_extra=BETA, response_model=DocumentOut)
async def lend_paper_document(
    document_id: str,
    payload: PaperLendIn,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Lends the paper to a person until `due` (`document.paper.lent`).
    Past that date the borrower and the registry are reminded."""
    await _paper_document(session, document_id, x_dms_principal)
    try:
        document = await repository.lend_paper(
            session,
            document_id,
            lent_to=payload.lent_to.strip(),
            lent_by=identity.actor,
            due=payload.due,
        )
    except repository.PaperError as exc:
        raise _paper_error(exc) from exc
    await session.commit()
    await publish_event(
        "document.paper.lent",
        subject=document_id,
        payload={
            "title": document.title,
            "lent_to": document.lent_to,
            "due": payload.due.isoformat(),
            "location_key": document.location_key,
        },
        actor=identity.actor,
    )
    return document


@app.post("/documents/{document_id}/return", openapi_extra=BETA, response_model=DocumentOut)
async def return_paper_document(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """The paper is back (`document.paper.returned`)."""
    await _paper_document(session, document_id, x_dms_principal)
    try:
        document, ended = await repository.return_paper(session, document_id)
    except repository.PaperError as exc:
        raise _paper_error(exc) from exc
    await session.commit()
    await publish_event(
        "document.paper.returned",
        subject=document_id,
        payload={"title": document.title, **ended},
        actor=identity.actor,
    )
    return document


@app.get("/paper/lent", openapi_extra=BETA, response_model=list[DocumentOut])
async def list_lent_paper(
    overdue_only: bool = False,
    limit: int = Query(default=200, ge=1, le=1000),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[Document]:
    """The lent paper items the caller may read, the longest overdue first -
    the registry's overview (P108-S8)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    rows = await repository.list_lent(
        session, overdue_only=overdue_only, today=datetime.now(UTC).date(), limit=limit
    )
    readable = await _readable_documents(x_dms_principal, [d.id for d in rows]) if rows else {}
    return [d for d in rows if readable.get(d.id)]


@app.post("/documents/media-by-folders", response_model=MediaByFoldersOut)
async def media_by_folders(
    payload: MediaByFoldersIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> MediaByFoldersOut:
    """For folder-service: how many documents of each medium lie in a
    file's folders, and the file's medium (P108-S6). Services only."""
    if x_dms_principal not in SERVICE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für Dienste")
    counts = await repository.media_by_folders(session, list(dict.fromkeys(payload.folder_ids)))
    return MediaByFoldersOut(counts=counts, medium=repository.file_medium(counts))


async def _paper_overdue_tick(session_factory, permission_client) -> int:
    """One pass of the overdue reminder: each lent item past its due date,
    not reminded within `paper_overdue_repeat_days`, gets one
    `document.paper.overdue` event naming the borrower and the members of
    `paper_overdue_role`. Returns how many were reminded."""
    try:
        registry = await permission_client.role_members(settings.paper_overdue_role)
    except Exception:  # noqa: BLE001 - the borrower is still reminded
        logger.warning("paper_overdue_role_lookup_failed", exc_info=True)
        registry = []
    reminded = 0
    async with session_factory() as session:
        for document in await repository.list_overdue_lendings(
            session,
            today=datetime.now(UTC).date(),
            repeat_after=timedelta(days=settings.paper_overdue_repeat_days),
        ):
            document.lending_reminded_at = datetime.now(UTC)
            await session.commit()
            await publish_event(
                "document.paper.overdue",
                document.id,
                {
                    "title": document.title,
                    "lent_to": document.lent_to,
                    "lent_at": document.lent_at.isoformat() if document.lent_at else None,
                    "due": document.lent_due.isoformat() if document.lent_due else None,
                    "location_key": document.location_key,
                    "registry_role": settings.paper_overdue_role,
                    "registry_members": registry,
                },
                actor="system:paper-overdue-poll",
            )
            reminded += 1
    return reminded


async def _paper_overdue_poll_loop(session_factory) -> None:
    """Same idiom as `_lock_reminder_poll_loop`."""
    while True:
        try:
            if not await app.state.permission_client.is_maintenance_active():
                await _paper_overdue_tick(session_factory, app.state.permission_client)
        except Exception:
            logger.exception(
                "Ausleih-Erinnerung fehlgeschlagen - wird beim nächsten Tick erneut versucht."
            )
        await asyncio.sleep(settings.paper_overdue_poll_interval_seconds)


@app.post(
    "/documents/from-quarantine-release",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_document_from_quarantine_release(
    file: UploadFile = File(...),
    title: str = Form(...),
    folder_id: str | None = Form(None),
    object_type_id: int | None = Form(None),
    attributes: str | None = Form(None),
    source_scan_id: str = Form(...),
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Internal creation path exclusively for virus-scan-service when
    releasing a quarantine case that has been cleared as a false positive
    (2.5/10.3, P15-S2). Deliberately does NOT trigger another scan via
    `virus_scan_client` (unlike `POST /documents`): the file has already
    been scanned, and precisely this scan (now classified as a false
    positive) is the reason for the release - a repeat scan would reproduce
    the same finding and make the release structurally impossible (see ADR
    0052). Has its own role gate (`quarantine_release_admin_role`) as a
    second instance alongside the role check in virus-scan-service itself,
    which forwards the roles of the original caller - no endpoint that
    bypasses the mandatory virus scan should depend on a single check
    alone."""
    actor_created_by = identity.actor
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="X-DMS-Principal fehlt")
    if not _has_quarantine_release_role(x_dms_roles):
        raise HTTPException(
            status_code=403,
            detail=f"Nur die Rolle {settings.quarantine_release_admin_role!r} darf einen "
            "Quarantäne-Fall freigeben",
        )
    if await app.state.license_limit_client.is_exceeded("documents"):
        raise HTTPException(status_code=403, detail="Dokumentenlimit der Lizenz überschritten")

    (
        parsed_attributes,
        retention_until,
        archive_after,
        classification_level,
        _,
    ) = await _prepare_document_fields(
        session,
        title=title,
        folder_id=folder_id,
        object_type_id=object_type_id,
        attributes=attributes,
        derived_from_document_id=None,
        derived_from_version_number=None,
        x_dms_principal=x_dms_principal,
    )

    data = await file.read()
    content_type = await _resolve_content_type(session, data)

    return await _persist_new_document(
        session,
        data=data,
        filename=file.filename or title,
        content_type=content_type,
        title=title,
        created_by=actor_created_by,
        folder_id=folder_id,
        object_type_id=object_type_id,
        attributes=parsed_attributes,
        derived_from_document_id=None,
        derived_from_version_number=None,
        originating_case_id=None,
        retention_until=retention_until,
        archive_after=archive_after,
        event_type="document.created_from_quarantine_release",
        extra_event_payload={"source_scan_id": source_scan_id},
        classification_level=classification_level,
    )


# OData scans (P105-S34, ADR 0287 Decision 5): the keys integration-service may
# filter and sort on, and the attribute column for `attr:<name>`.
_ODATA_COLUMNS = {
    "id": Document.id,
    "title": Document.title,
    "folder_id": Document.folder_id,
    "object_type_id": Document.object_type_id,
    "current_version_number": Document.current_version_number,
    "created_by": Document.created_by,
    "created_at": Document.created_at,
    "updated_at": Document.updated_at,
    "registered_at": Document.registered_at,
    "classification_level": Document.classification_level,
}


@app.post("/odata/scan", response_model=ScanResponse)
async def odata_scan_documents(
    payload: ScanRequest,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ScanResponse:
    """Documents for integration-service's OData endpoint: filtered and sorted
    here, without a permission check - integration-service checks each row
    for its caller. Only what a folder listing shows: not trashed, not under
    an active records quarantine. Services only."""
    if x_dms_principal not in SERVICE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für Dienste")
    quarantined = select(RecordsQuarantine.id).where(
        RecordsQuarantine.document_id == Document.id, RecordsQuarantine.released_at.is_(None)
    )
    statement = select(Document).where(Document.deleted_at.is_(None), ~quarantined.exists())
    if payload.object_type_id is not None:
        statement = statement.where(Document.object_type_id == payload.object_type_id)
    try:
        statement = odata_scan(
            statement,
            tree=payload.filter,
            orderby=payload.orderby,
            columns=_ODATA_COLUMNS,
            attributes=Document.attributes,
            tiebreak=Document.id,
            offset=payload.offset,
            limit=payload.limit,
        )
    except (FilterError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=f"Ungültige Abfrage: {exc}") from exc
    try:
        documents = list((await session.execute(statement)).scalars().all())
    except DBAPIError as exc:
        raise HTTPException(status_code=422, detail="Abfrage nicht ausführbar") from exc
    rows = [
        {
            **{key: getattr(document, key) for key in _ODATA_COLUMNS},
            "attributes": document.attributes or {},
        }
        for document in documents[: payload.limit]
    ]
    return ScanResponse(rows=rows, more=len(documents) > payload.limit)


@app.get("/documents", openapi_extra=PUBLIC, response_model=list[DocumentOut])
async def list_documents(
    folder_id: str,
    response: Response,
    registered: bool | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    """`registered` (post-roadmap phase 31 session 7, ADR 0118): optional
    filter on `registered_at IS (NOT) NULL` - `None` (default) is
    unfiltered, unchanged behavior. The first reader of this field as a
    distinct query dimension (ADR 0113 explicitly left this undone) - basis
    for a "work tray" view showing only a folder's still-unregistered
    drafts. Gated by `document.read` on `folder_id` since Post-Roadmap
    Phase 38 Session 4 (previously ungated) - but ONLY once `folder_id`
    is confirmed to exist: this endpoint's pre-existing, unchanged
    contract returns an empty list (not an error) for an unknown
    `folder_id` (there is nothing to protect for a folder that isn't
    real), so checking permission against an unregistered `resource_id`
    first would incorrectly 403 instead of preserving that behavior (an
    unregistered resource always denies in permission-service's ancestor
    walk)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        folder = await app.state.folder_client.get(folder_id, x_dms_principal=x_dms_principal)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 403:
            raise HTTPException(
                status_code=403, detail=f"Fehlende Berechtigung 'folder.read' auf {folder_id!r}"
            ) from exc
        raise
    if folder is None:
        return []
    await _require_document_permission(x_dms_principal, folder_id, access_type="read")
    documents = await repository.list_documents_by_folder(session, folder_id, registered=registered)
    # Only what the caller may read (P91-S4, ADR 0259): every document has
    # its own resource node since P39-S4, so one can be closed inside a
    # readable folder. One batch check per listing; a service principal
    # gets the hidden count (a migration must not skip silently).
    if not documents:
        return documents
    allowed = await _readable_documents(x_dms_principal, [document.id for document in documents])
    visible = [document for document in documents if allowed.get(document.id, False)]
    if x_dms_principal in SERVICE_PRINCIPALS:
        response.headers["X-DMS-Hidden-Count"] = str(len(documents) - len(visible))
    return visible


@app.get("/document-versions", response_model=list[VersionListingOut])
async def list_document_versions(
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    folder_id: str | None = None,
    content_type: str | None = None,
    after_id: int = 0,
    limit: int = Query(default=1000, ge=1, le=5000),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[VersionListingOut]:
    """Versions across documents, for service-side batch jobs only (P92-S2,
    ADR 0248: signature-service's backfill by time range or folder). No
    end user may call it - it ignores per-document permissions - so only
    service principals pass. Deleted documents are left out. Page with
    `after_id` (the last `id` seen); `folder_id` means the folder's own
    documents, not its subfolders."""
    if x_dms_principal not in SERVICE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für interne Dienste")
    rows = await repository.list_versions_for_batch(
        session,
        created_from=created_from,
        created_to=created_to,
        folder_id=folder_id,
        content_type=content_type,
        after_id=after_id,
        limit=limit,
    )
    return [
        VersionListingOut(
            id=version.id,
            document_id=version.document_id,
            version_number=version.version_number,
            content_type=version.content_type,
            filename=version.filename,
            size_bytes=version.size_bytes,
            created_at=version.created_at,
        )
        for version in rows
    ]


@app.get("/documents/checked-out", response_model=list[DocumentOut])
async def list_checked_out_documents(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    """The caller's own checked-out (locked) documents (P105-S30, CMIS
    getCheckedOutDocs), still filtered by read right. Registered before
    `/documents/{document_id}` like `/documents/by-kennzeichen`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="X-DMS-Principal fehlt")
    candidates = await repository.list_locked_by(session, x_dms_principal)
    if not candidates:
        return []
    allowed = await _readable_documents(x_dms_principal, [document.id for document in candidates])
    return [document for document in candidates if allowed.get(document.id, False)]


@app.get("/documents/by-kennzeichen", openapi_extra=PUBLIC, response_model=list[DocumentOut])
async def list_documents_by_kennzeichen(
    value: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    """Cross-object-type reference number search (2.5/3.3, P15-S3) - route
    MUST be registered before `/documents/{document_id}`, otherwise FastAPI
    would incorrectly interpret `"by-kennzeichen"` as `document_id` (same
    pattern as `/documents/deleted`). Returns a list instead of a single
    match - `Kennzeichen` is not globally unique (see
    `repository.list_documents_by_kennzeichen`), the caller (e.g.
    `mail-connector`) must check for 0/1/N matches itself.

    **Since P56-S2** (ADR 0176): row-level RBAC filtering - this is a
    cross-FOLDER search (unlike `list_documents_by_folder` above, which is
    already scoped to one already-permission-checked folder), so without
    this a caller could enumerate the existence and metadata of documents
    they have no read access to at all (e.g. a teamspace-isolated document,
    `inherit=False`) simply by guessing/brute-forcing Kennzeichen values -
    "everyone"'s baseline `document.read` grant covers the vast majority of
    documents, but not those. `401` without a principal header, matching
    `_require_document_permission`'s own convention."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="X-DMS-Principal fehlt")
    candidates = await repository.list_documents_by_kennzeichen(session, value)
    if not candidates:
        return []
    allowed = await _readable_documents(x_dms_principal, [document.id for document in candidates])
    return [document for document in candidates if allowed.get(document.id, False)]


async def _require_classified_deletion_permission(x_dms_principal: str) -> None:
    """RBAC (post-roadmap phase 32 session 4, ADR 0133) - replaces the
    legacy `classified_trash_hard_delete_admin_role` `X-DMS-Roles`
    string-equality gate with the newer `has_permission` pattern, same as
    ADR 0073's `admin.quarantine` migration: this was from the start only a
    placeholder mechanism (a plain string comparison against an unverified
    header), not a standalone, conceptually anchored second gate, so it is
    REPLACED rather than supplemented. New capability `admin.deletion_
    classified` (role "domain-admin-deletion-vs") had been seeded at
    permission-service since P31-S3/ADR 0114 but never actually called
    anywhere until this session. The REGULAR (non-classified) trash gate
    now uses the analogous `_require_deletion_permission` below (Post-
    Roadmap Phase 39 Session 1, ADR 0150) - previously deliberately left on
    the legacy string-role check, since ADR 0133 itself explicitly scoped
    that migration to classified documents only."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.deletion_classified"
    ):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Löschadministration (Verschlusssachen)'",
        )


async def _require_deletion_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 39 Session 1, ADR 0150) - regular
    (non-classified) trash/purge admin gate, migrated off the legacy
    `trash_hard_delete_admin_role` `X-DMS-Roles` string-equality check onto
    the real `admin.deletion` capability (role `domain-admin-deletion`),
    exactly mirroring `_require_classified_deletion_permission`/ADR 0133's
    own migration of the classified-documents counterpart. `admin.deletion`
    had been seeded at permission-service since this project's earliest
    domain-admin-role sessions but never actually called anywhere until
    now - explicitly deferred by ADR 0133 itself ("a separate, larger
    migration... left for a future session"). REPLACED, not supplemented -
    same reasoning as ADR 0133/ADR 0073: a plain string comparison against
    an unverified header is not a standalone, conceptually anchored second
    gate worth defending indefinitely alongside a real one."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.deletion"):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Löschadministration'"
        )


@app.get("/documents/deleted", response_model=list[DocumentOut])
async def list_deleted_documents(
    folder_id: str | None = None,
    scope: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    """Trash content of a folder (5.2, since P7-S1) - route MUST be
    registered before `/documents/{document_id}`, otherwise FastAPI would
    incorrectly interpret "deleted" as `document_id`. Without `scope`,
    behavior is unchanged (no auth check, `folder_id` required) - all
    existing callers/tests remain unaffected. Since P15-S1 (2.5), three
    additional installation-wide views explicitly requested via `scope`:
    `personal` (only your own deletion markers, personal trash), `admin`
    (complete but non-classified trash, regular deletion administration -
    since Post-Roadmap Phase 39 Session 1, ADR 0150, gated by
    `_require_deletion_permission` instead of the legacy `X-DMS-Roles`
    string check), and `admin_classified` (structurally separate classified
    documents trash) - `folder_id` remains additionally usable as an
    optional filter in all three."""
    if scope is None:
        if folder_id is None:
            raise HTTPException(
                status_code=422, detail="folder_id ist ohne scope-Parameter erforderlich"
            )
        return await repository.list_deleted_documents(session, folder_id=folder_id)

    if scope == "personal":
        if not x_dms_principal:
            raise HTTPException(status_code=401, detail="X-DMS-Principal fehlt")
        return await repository.list_deleted_documents(
            session, folder_id=folder_id, deleted_by=x_dms_principal
        )

    if scope == "admin":
        await _require_deletion_permission(x_dms_principal)
        return await repository.list_deleted_documents(
            session, folder_id=folder_id, classified=False
        )

    if scope == "admin_classified":
        await _require_classified_deletion_permission(x_dms_principal)
        return await repository.list_deleted_documents(
            session, folder_id=folder_id, classified=True
        )

    raise HTTPException(status_code=422, detail=f"Unbekannter scope {scope!r}")


@app.post("/documents/{document_id}/purge", status_code=status.HTTP_204_NO_CONTENT)
async def purge_document(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Manual, immediate permanent deletion from trash (2.5, P15-S1) -
    requires deletion administration (regular or classified documents,
    depending on `Document.classification_level`, post-roadmap phase 31
    session 3 - previously derived from `ObjectType.classification_level`
    via a live object-type-service call, see ADR 0114), independent of the
    automatic `_retention_poll_loop` (which calls the same
    `retention_actions.purge_expired_trash_entry` with
    `trigger="trash_expiry"` once `TrashConfig.restore_period_days` has
    elapsed - here `trigger="manual_purge"` with the real principal as
    `triggered_by`). Since post-roadmap phase 32 session 4 (ADR 0133), the
    classified branch checks `admin.deletion_classified` via
    `_require_classified_deletion_permission`; since Post-Roadmap Phase 39
    Session 1 (ADR 0150), the regular branch checks `admin.deletion` via
    `_require_deletion_permission` the same way - both branches now use the
    same kind of gate, neither relies on the legacy `X-DMS-Roles` string
    check anymore."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="X-DMS-Principal fehlt")
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if document.deleted_at is None:
        raise HTTPException(status_code=409, detail="Dokument befindet sich nicht im Papierkorb")

    # Any level being set (regardless of which one) triggers the same gate
    # as the purely binary `is_classified` used up to P17-S1 (P17-S2, 14.2).
    is_classified = document.classification_level is not None
    if is_classified:
        await _require_classified_deletion_permission(x_dms_principal)
    else:
        await _require_deletion_permission(x_dms_principal)

    purged = await retention_actions.purge_expired_trash_entry(
        session,
        app.state.storage,
        document_id,
        trigger="manual_purge",
        triggered_by=x_dms_principal,
    )
    if not purged:
        raise HTTPException(
            status_code=409,
            detail="Löschung durch eine aktive Governance-Mode-Sperre blockiert",
        )
    await session.commit()
    await publish_event(
        "document.trash_purged",
        document_id,
        {"trigger": "manual_purge", "triggered_by": x_dms_principal},
        actor=x_dms_principal,
    )
    await publish_event(
        "document.resource.deleted",
        document_id,
        {"resource_id": document_id},
        actor=x_dms_principal,
    )


@app.post("/documents/cascade-trash", response_model=CascadeResult)
async def cascade_trash(
    payload: CascadeTrashRequest,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> CascadeResult:
    """Internal service-to-service call from `folder-service` (5.2, since
    P7-S1b): soft-deletes all active documents in the given folders when
    their folder (including subtree) is moved to trash - synchronous
    instead of event-based, so an immediate `GET /documents/deleted`
    afterwards is already consistent. No own role check, same trust
    relationship as the existing `FolderClient` call in the reverse
    direction."""
    actor_deleted_by = identity.actor
    document_ids = await repository.cascade_trash_by_folder_ids(
        session,
        payload.folder_ids,
        via_folder_id=payload.via_folder_id,
        deleted_by=actor_deleted_by,
    )
    await session.commit()
    for document_id in document_ids:
        await publish_event(
            "document.deleted",
            subject=document_id,
            payload={"deleted_by": actor_deleted_by},
            actor=identity.principal,
            on_behalf_of=identity.on_behalf_of,
        )
    return CascadeResult(document_ids=document_ids)


@app.post("/documents/cascade-restore", response_model=CascadeResult)
async def cascade_restore(
    payload: CascadeRestoreRequest,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> CascadeResult:
    """Counterpart to `cascade_trash` - when restoring a folder, restores
    only the documents that were cascade-deleted as a result."""
    document_ids = await repository.cascade_restore_by_via_folder_id(session, payload.via_folder_id)
    await session.commit()
    for document_id in document_ids:
        await publish_event(
            "document.restored",
            subject=document_id,
            payload={},
            actor=identity.principal,
            on_behalf_of=identity.on_behalf_of,
        )
    return CascadeResult(document_ids=document_ids)


@app.post("/documents/count-active", response_model=CountActiveResult)
async def count_active(
    payload: CountActiveRequest, session: AsyncSession = Depends(get_session)
) -> CountActiveResult:
    """Non-empty check before forced folder deletion (5.2a, since P7-S1b) -
    `folder-service` checks before physically removing a folder whether its
    subtree still contains active documents."""
    count = await repository.count_active_by_folder_ids(session, payload.folder_ids)
    return CountActiveResult(count=count)


@app.post("/documents/import-discard", response_model=ImportDiscardResult)
async def discard_import_test_run(
    payload: ImportDiscardRequest,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ImportDiscardResult:
    """Removes an import test run's records completely (P105-S3, ADR 0283
    Decision 4): no trash, no deletion-register entry. Only import-service
    may call it, and only for documents that carry this run's id and the
    test flag in their provenance. Refused as a whole (`409`, naming the
    records) when any of them is held, archived, changed after the import,
    the source of a derived document, or when a foreign document sits in
    one of the run's folders. `dry_run` returns the blockers only."""
    if identity.principal not in provenance_fields.PROVENANCE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für den Import")
    checked = await import_discard.check(
        session,
        run_id=payload.run_id,
        documents=payload.documents,
        folder_ids=payload.folder_ids,
    )
    blockers = [b.to_json() for b in checked.blockers]
    if payload.dry_run or blockers:
        if blockers and not payload.dry_run:
            raise HTTPException(
                status_code=409, detail={"error": "discard_blocked", "blockers": blockers}
            )
        return ImportDiscardResult(blockers=blockers, discarded=[], missing=checked.missing)
    removed = await import_discard.discard(
        session, app.state.storage, checked.found, bypass_role=settings.governance_bypass_role
    )
    await session.commit()
    for document_id in removed:
        await publish_event(
            "document.import_discarded",
            document_id,
            {"run_id": payload.run_id},
            actor=identity.principal,
            on_behalf_of=identity.on_behalf_of,
        )
        await publish_event(
            "document.resource.deleted",
            document_id,
            {"resource_id": document_id},
            actor=identity.principal,
            on_behalf_of=identity.on_behalf_of,
        )
    return ImportDiscardResult(blockers=[], discarded=removed, missing=checked.missing)


@app.post("/documents/folders-in-use")
async def folders_in_use(
    payload: CountActiveRequest,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """The folders of the list that any document still points at, deleted
    and held ones included (P101-S4). folder-service asks before purging an
    expired trash folder: ADR 0268 kept a folder for a held subfolder, but
    not for a held document, which then pointed at a folder that was gone."""
    if x_dms_principal != "folder-service":
        raise HTTPException(status_code=403, detail="Nur für folder-service")
    return {"folder_ids": await repository.folders_with_documents(session, payload.folder_ids)}


@app.get("/documents/count-active-total", response_model=CountActiveResult)
async def count_active_total(session: AsyncSession = Depends(get_session)) -> CountActiveResult:
    """Installation-wide document count (9.1, since P9-S1) - ungated for
    `license-service`'s internal usage check, no folder filter."""
    count = await repository.count_active_total(session)
    return CountActiveResult(count=count)


@app.get("/documents/{document_id}", openapi_extra=PUBLIC, response_model=DocumentOut)
async def get_document(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    # integration-service reads every changed document to match webhook
    # scopes (P105-S33) - a machine lookup, not a view worth a trace.
    if x_dms_principal != "integration-service" and await _should_log_document_access(
        session, "viewed", x_dms_roles
    ):
        await publish_event("document.viewed", document_id, {}, actor=x_dms_username or None)
    await session.commit()
    return document


@app.patch("/documents/{document_id}", openapi_extra=PUBLIC, response_model=DocumentOut)
async def update_document(
    document_id: str,
    payload: DocumentUpdate,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="write")

    if payload.attributes is not None:
        old_kennzeichen = document.attributes.get(KENNZEICHEN_ATTRIBUTE)
        new_kennzeichen = payload.attributes.get(KENNZEICHEN_ATTRIBUTE)
        if new_kennzeichen != old_kennzeichen and not _has_kennzeichen_admin_role(x_dms_roles):
            raise HTTPException(
                status_code=403,
                detail=f"Nur die Rolle {settings.kennzeichen_admin_role!r} darf das "
                f"Attribut {KENNZEICHEN_ATTRIBUTE!r} ändern",
            )
        # Format-shape validation (P63-S3, ADR 0192) - only for an actual
        # change to a non-empty value (clearing the field is a legitimate
        # admin action with nothing to validate against) and only when the
        # object type actually has a `kennzeichen_format` configured (no
        # format means no shape contract to enforce, same precondition
        # `next_kennzeichen`'s own generation path already has).
        if (
            new_kennzeichen
            and new_kennzeichen != old_kennzeichen
            and document.object_type_id is not None
        ):
            object_type = await app.state.object_type_client.get(document.object_type_id)
            kennzeichen_format = (object_type or {}).get("kennzeichen_format")
            if kennzeichen_format and not _kennzeichen_format_to_pattern(kennzeichen_format).match(
                new_kennzeichen
            ):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"Attribut {KENNZEICHEN_ATTRIBUTE!r} entspricht nicht dem konfigurierten "
                        f"Format {kennzeichen_format!r} des Objekttyps"
                    ),
                )

    # Move (P12-S1, WebDAV connector user request): only if the folder
    # actually changes - existence/placement constraint check analogous to
    # the existing creation path (`app.state.folder_client.get(...)`, see
    # `create_document` above) instead of a new, second implementation.
    is_move = payload.folder_id is not None and payload.folder_id != document.folder_id
    target_parent_folder = None
    if is_move:
        target_parent_folder = await app.state.folder_client.get(
            payload.folder_id, x_dms_principal=x_dms_principal
        )
        if target_parent_folder is None:
            raise HTTPException(
                status_code=400, detail=f"folder_id {payload.folder_id!r} unbekannt"
            )
        await _require_document_permission(
            x_dms_principal, payload.folder_id or "root", access_type="write"
        )
        # Storage quota (P102-S7, ADR 0278): a move into another area brings
        # all its versions along.
        source_quota = await _area_quota(session, document.folder_id)
        target_quota = await _area_quota(session, payload.folder_id)
        moved_bytes = 0
        source_area = source_quota.folder_id if source_quota else None
        target_area = target_quota.folder_id if target_quota else None
        if source_area != target_area:
            # Leaving one quota or entering another: its versions move along.
            moved_bytes = await quotas.document_bytes(session, document.id)
            if target_quota is not None:
                await _enforce_quota(session, payload.folder_id, moved_bytes, x_dms_principal)
        # Filing structure (P91-S2a): the moved document against its new
        # folder. A move never applies a default type.
        await _check_document_structure(
            parent_folder=target_parent_folder,
            folder_id=payload.folder_id,
            object_type_id=document.object_type_id,
            context=f"move {document_id}",
        )

    if document.object_type_id is not None:
        placement_kwargs = (
            {
                "parent_object_type_id": target_parent_folder["object_type_id"],
                "parent_is_root": payload.folder_id == "root",
            }
            if is_move
            else {}
        )
        effective_attributes = (
            payload.attributes if payload.attributes is not None else document.attributes
        )
        checked = await app.state.object_type_client.validate_full(
            document.object_type_id,
            name=payload.title if payload.title is not None else document.title,
            attributes=effective_attributes,
            previous_attributes=document.attributes,
            **placement_kwargs,
        )
        if checked["errors"]:
            raise HTTPException(status_code=400, detail={"errors": checked["errors"]})
        if payload.attributes is not None:
            # Computed attributes as the server computed them (P102-S4).
            effective_attributes = checked["attributes"]
            payload.attributes = effective_attributes

        # Reference-existence check (P64-S1, 4.5): only when attribute
        # VALUES are actually being supplied - not on a pure move
        # (`is_move` re-validates the SAME already-accepted `document.
        # attributes` against the new parent's placement rules only,
        # nothing there could have newly gone stale).
        if payload.attributes is not None:
            object_type = await app.state.object_type_client.get(document.object_type_id)
            reference_errors = await _check_reference_attributes(
                session, object_type, effective_attributes, x_dms_principal=x_dms_principal
            )
            if reference_errors:
                raise HTTPException(status_code=422, detail={"errors": reference_errors})

    updated = await repository.update_document_metadata(
        session,
        document_id,
        title=payload.title,
        attributes=payload.attributes,
        folder_id=payload.folder_id if is_move else None,
    )
    await session.commit()
    if is_move and moved_bytes:
        await _count_quota(session, target_quota, moved_bytes)
        await _count_quota(session, source_quota, -moved_bytes)
    await publish_event(
        "document.metadata.updated",
        subject=document_id,
        payload={"title": updated.title, **(_metadata_source.get() or {})},
        actor=x_dms_principal,
    )
    if is_move:
        # Re-parents the document's own `ResourceNode` (Post-Roadmap Phase
        # 39 Session 4, ADR 0154) - mirrors `folder-service`'s identical
        # `folder.resource.moved` on its own `PATCH /folders/{id}`, consumed
        # generically by `structure_consumer.py`.
        await publish_event(
            "document.resource.moved",
            subject=document_id,
            payload={"resource_id": document_id, "new_parent_id": payload.folder_id or "root"},
        )
    return updated


@app.post("/documents/{document_id}/register", response_model=DocumentOut)
async def register_document(
    document_id: str,
    payload: DocumentRegisterRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Draft -> registered transition (post-roadmap phase 31 session 2, ADR
    0113) - assigns the reference number, if the object type has a
    generator configured, at this point instead of at creation time (see
    `draft` on `POST /documents`). No `kennzeichen_admin_role` gate here
    (unlike the PATCH check above): registering a still-unregistered
    document once is the intended lifecycle transition, not an override of
    an already-assigned value. Gated by `document.write` since Post-Roadmap
    Phase 38 Session 4 (previously ungated) - checked against the
    document's own `resource_id` since Post-Roadmap Phase 39 Session 4
    (ADR 0154), previously its containing folder's."""
    actor_registered_by = identity.actor
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="write")

    kennzeichen: str | None = None
    if document.object_type_id is not None:
        try:
            kennzeichen = await app.state.object_type_client.next_kennzeichen(
                document.object_type_id, document.attributes
            )
        except MissingKennzeichenAttributeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        registered = await repository.register_document(
            session, document_id, kennzeichen=kennzeichen
        )
    except repository.AlreadyRegisteredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.registered",
        subject=document_id,
        payload={"kennzeichen": kennzeichen},
        actor=actor_registered_by,
    )
    return registered


@app.post("/documents/{document_id}/promote", response_model=DocumentOut)
async def promote_document(
    document_id: str,
    payload: DocumentPromoteRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Work tray promotion (14.2, post-roadmap phase 31 session 7, ADR
    0118) - "promotable to a real record": combines the draft->registered
    transition above with an optional move to a real destination folder
    into ONE atomic action/event, instead of a frontend having to
    orchestrate `register` then `PATCH .../folder_id` as two independently-
    committed calls (register succeeding while the move fails would leave
    an inconsistent intermediate state, and two generic events instead of
    one dedicated `document.promoted` entry). `target_folder_id` omitted or
    unchanged is exactly `register_document` above (a work tray promotion
    doesn't have to move anything - only reference-number assignment is
    ever mandatory). Gated by `document.write` since Post-Roadmap Phase 38
    Session 4, same as `register`/the PATCH move branch it replaces (this
    docstring previously argued the opposite - "deliberately ungated, like
    register/the PATCH move branch" - now stale since this session gates
    all three consistently)."""
    actor_promoted_by = identity.actor
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="write")

    target_folder_id = payload.target_folder_id
    is_move = target_folder_id is not None and target_folder_id != document.folder_id
    if is_move:
        target_parent_folder = await app.state.folder_client.get(
            target_folder_id, x_dms_principal=x_dms_principal
        )
        if target_parent_folder is None:
            raise HTTPException(status_code=400, detail=f"folder_id {target_folder_id!r} unbekannt")
        await _require_document_permission(
            x_dms_principal, target_folder_id or "root", access_type="write"
        )
        await _check_document_structure(
            parent_folder=target_parent_folder,
            folder_id=target_folder_id,
            object_type_id=document.object_type_id,
            context=f"promote {document_id}",
        )
        if document.object_type_id is not None:
            errors = await app.state.object_type_client.validate(
                document.object_type_id,
                name=document.title,
                attributes=document.attributes,
                parent_object_type_id=target_parent_folder["object_type_id"],
                parent_is_root=target_folder_id == "root",
                previous_attributes=document.attributes,
            )
            if errors:
                raise HTTPException(status_code=400, detail={"errors": errors})

    kennzeichen: str | None = None
    if document.object_type_id is not None:
        try:
            kennzeichen = await app.state.object_type_client.next_kennzeichen(
                document.object_type_id, document.attributes
            )
        except MissingKennzeichenAttributeError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        promoted = await repository.register_document(session, document_id, kennzeichen=kennzeichen)
    except repository.AlreadyRegisteredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    if is_move:
        promoted = await repository.update_document_metadata(
            session, document_id, title=None, attributes=None, folder_id=target_folder_id
        )

    await session.commit()
    await publish_event(
        "document.promoted",
        subject=document_id,
        payload={"kennzeichen": kennzeichen, "target_folder_id": target_folder_id},
        actor=actor_promoted_by,
    )
    if is_move:
        # Re-parents the document's own `ResourceNode` (Post-Roadmap Phase
        # 39 Session 4, ADR 0154) - same reasoning as `update_document`'s
        # identical PATCH move branch above.
        await publish_event(
            "document.resource.moved",
            subject=document_id,
            payload={"resource_id": document_id, "new_parent_id": target_folder_id or "root"},
        )
    return promoted


async def _require_classification_permission(x_dms_principal: str) -> None:
    """RBAC (post-roadmap phase 31 session 3, ADR 0114) - deliberately a
    NEW domain-admin capability (`admin.classification`, role
    "domain-admin-classification"), separate from `admin.object_config`
    (which still governs the object type's own classification_level
    default/seed value): setting or raising a specific document's actual
    classification is a materially different, more sensitive action than
    editing object-type schemas in general - same rationale as
    `_require_legal_hold_permission` above, which this mirrors."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.classification"
    ):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Einstufungsverwaltung'"
        )


@app.put("/documents/{document_id}/classification-level", response_model=DocumentOut)
async def set_document_classification_level(
    document_id: str,
    payload: ClassificationLevelUpdate,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Set or raise a document's classification level (14.2, post-roadmap
    phase 31 session 3, ADR 0114) - see `repository.set_classification_level`
    for the rank-ordering rule (only ever raises, `409` on an attempted
    downgrade). Deliberately no way to clear/lower via this endpoint at
    all - declassification is a separate, heavier process this session does
    not build."""
    actor_changed_by = identity.actor
    await _require_classification_permission(x_dms_principal)
    try:
        updated = await repository.set_classification_level(
            session, document_id, classification_level=payload.classification_level
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.ClassificationDowngradeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.classification.changed",
        subject=document_id,
        payload={"classification_level": payload.classification_level, "direction": "raised"},
        actor=actor_changed_by,
    )
    return updated


async def _require_declassification_permission(x_dms_principal: str) -> None:
    """RBAC (14.2, P70-S2, ADR 0204) - deliberately a NEW domain-admin
    capability (`admin.declassification`, role
    "domain-admin-declassification"), separate from `admin.classification`
    (which only ever RAISES a classification) and from
    `admin.deletion_classified` (which governs PURGING an already-
    classified document, a materially different sensitive action) - same
    "two distinct sensitive actions, two distinct domains" rationale ADR
    0114 itself already used. Checked here as a defense-in-depth,
    initiator-side gate before even attempting to create the approval
    request - `permission-service`'s own `_require_permission_if_configured`
    independently re-checks the SAME `admin.declassification` capability
    on the initiator at request-creation time AND again on whoever
    approves it (there is no separate "approver-only" capability
    mechanism in this codebase, same shape as break-glass's single
    `breakglass.approve`) - the "two distinct people" guarantee comes from
    `permission-service`'s unconditional `approved_by == initiated_by`
    rejection, not from two different capabilities."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.declassification"
    ):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Deklassifizierungsverwaltung'"
        )


@app.post(
    "/documents/{document_id}/classification-level/declassify", response_model=DeclassifyResult
)
async def declassify_document_classification_level(
    document_id: str,
    payload: DeclassifyRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DeclassifyResult:
    """Lower a document's classification by exactly one rank (14.2, P70-S2,
    ADR 0204) - deliberately, UNCONDITIONALLY deferred under the four-eyes
    principle, with NO synchronous execution path in this endpoint at all
    (unlike `trash_document`'s OPTIONAL `approval_client.requires_approval`
    check above): mirrors `auth.superuser.activate`'s mandatory shape (ADR
    0023), not the ordinary per-installation-configurable four-eyes toggle
    every other action type in this service uses. The actual field change
    happens exclusively in `consumer.py`'s `permission.approval.approved`
    handler once a second, distinct person (never the initiator, enforced
    by `permission-service` itself) approves the request."""
    actor_changed_by = identity.actor
    await _require_declassification_permission(x_dms_principal)
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    try:
        target_level = repository.next_lower_classification_level(document.classification_level)
    except repository.ClassificationDowngradeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    request = await app.state.approval_client.create_request(
        action_type="document.classification.declassify",
        # `x_dms_principal`, NOT `actor_changed_by` - `changed_by` is an
        # opaque attribution/audit-only field (same pattern as
        # `ClassificationLevelUpdate.changed_by` above), but
        # `permission-service`'s `required_permission` check is applied to
        # whoever is passed as `initiated_by`, which must be the ACTUAL
        # authenticated principal already verified above to hold
        # `admin.declassification` - passing `changed_by` here (an earlier
        # version of this endpoint's own bug, caught by this session's own
        # tests) would let that check silently apply to the wrong,
        # caller-supplied string instead.
        initiated_by=x_dms_principal,
        payload={
            "document_id": document_id,
            "target_classification_level": target_level,
            "changed_by": actor_changed_by,
            "reason": payload.reason,
        },
    )
    return DeclassifyResult(status="pending_approval", approval_request_id=request["id"])


@app.get("/documents/{document_id}/derived", response_model=list[DocumentOut])
async def list_derived_documents(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentOut]:
    """First actual reader of `derived_from_document_id` (post-roadmap phase
    31 session 4, ADR 0115) - see `repository.list_derived_documents`.
    Gated by `document.read` since Post-Roadmap Phase 38 Session 4
    (previously ungated) - on the base document's own `resource_id` since
    Post-Roadmap Phase 39 Session 4 (ADR 0154), previously its folder's."""
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    return await repository.list_derived_documents(session, document_id)


def _get_pseudonymization_key() -> bytes:
    """Deliberately no fallback to a randomly generated key (5.2, Post-
    Roadmap Phase 41 Session 2, ADR 0156) - same rationale as
    `archival_service.keystore.EnvKeyStore`: a random fallback would
    change on every restart and permanently render already-pseudonymized
    attributes unrecoverable. Raised as a `503` (not `500`) - this is a
    missing installation-time configuration, not an unexpected server
    error."""
    if not settings.attribute_pseudonymization_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "Kein Verschlüsselungsschlüssel für Attribut-Pseudonymisierung "
                "konfiguriert (DMS_ATTRIBUTE_PSEUDONYMIZATION_KEY)"
            ),
        )
    return base64.b64decode(settings.attribute_pseudonymization_key)


async def _require_pseudonymization_permission(x_dms_principal: str) -> None:
    """RBAC (5.2, Post-Roadmap Phase 41 Session 2, ADR 0156) - deliberately
    a NEW domain-admin capability (`admin.attribute_pseudonymization`, role
    "domain-admin-pseudonymization"), split from the reveal capability
    below the same way `admin.legal_hold`/`admin.deletion` are split
    (ADR 0075): pseudonymizing an attribute REDUCES exposure of personal
    data (comparatively low-risk), revealing the original value back
    EXPOSES it again (materially higher-risk) - an installation may want
    different people responsible for each."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.attribute_pseudonymization"
    ):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Attribut-Pseudonymisierung'",
        )


async def _require_reveal_permission(x_dms_principal: str) -> None:
    """See `_require_pseudonymization_permission` above for why this is a
    separate capability (`admin.attribute_reveal`, role "domain-admin-pii-
    reveal") rather than the same one."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.attribute_reveal"
    ):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Pseudonymisierte Attribute aufdecken'",
        )


@app.post(
    "/documents/{document_id}/attributes/{attribute_name}/pseudonymize",
    response_model=PseudonymizedAttributeOut,
    status_code=status.HTTP_201_CREATED,
)
async def pseudonymize_document_attribute(
    document_id: str,
    attribute_name: str,
    payload: PseudonymizeAttributeRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> PseudonymizedAttributeOut:
    """Concept 5.2's GDPR-tension fix (Post-Roadmap Phase 41 Session 2,
    ADR 0156): pseudonymize one personal-data attribute instead of hard-
    deleting the whole document. Eligibility requires BOTH the attribute
    to actually have a value AND its object-type schema entry to carry
    `personal_data: true` (see `docs/services/object-type-service.md`) -
    an object type without this flag makes every one of its attributes
    ineligible, on purpose (default-deny, not default-allow, for a
    compliance-relevant action)."""
    actor_pseudonymized_by = identity.actor
    await _require_pseudonymization_permission(x_dms_principal)
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if document.object_type_id is None:
        raise HTTPException(
            status_code=400,
            detail="Dokument hat keinen Objekttyp - kein Attributschema bekannt",
        )
    object_type = await app.state.object_type_client.get(document.object_type_id)
    if object_type is None:
        raise HTTPException(status_code=400, detail="Objekttyp des Dokuments nicht gefunden")
    attribute_definition = next(
        (a for a in object_type["attributes"] if a.get("name") == attribute_name), None
    )
    if attribute_definition is None or not attribute_definition.get("personal_data"):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Attribut {attribute_name!r} ist im Objekttyp nicht als "
                "personenbezogen markiert (personal_data)"
            ),
        )

    value = document.attributes.get(attribute_name)
    if value is None or value == "":
        raise HTTPException(status_code=400, detail=f"Attribut {attribute_name!r} hat keinen Wert")

    key = _get_pseudonymization_key()
    encrypted_value = crypto.encrypt(json.dumps(value).encode("utf-8"), key)

    try:
        vault_entry = await repository.pseudonymize_attribute(
            session,
            document_id,
            attribute_name,
            encrypted_value=encrypted_value,
            pseudonymized_by=actor_pseudonymized_by,
            reason=payload.reason,
        )
    except repository.AlreadyPseudonymizedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.attribute.pseudonymized",
        subject=document_id,
        payload={"attribute_name": attribute_name},
        actor=actor_pseudonymized_by,
    )
    return vault_entry


async def _pseudonymize_eligible_attributes(
    session: AsyncSession,
    document: Document,
    object_type_client: ObjectTypeClient,
    *,
    triggered_by: str,
    reason: str,
) -> list[str]:
    """Automatic retention-expiry trigger (5.2, ADR 0156's own named Open
    Point, closed in Phase 58 Session 1) - pseudonymizes every attribute
    marked `personal_data: true` in the document's object-type schema that
    still carries a live value, reusing exactly the same crypto/vault
    primitives as the manual `pseudonymize_document_attribute` endpoint
    above. Already-pseudonymized attributes and attributes with no value
    are silently skipped, not an error - this runs unattended from the poll
    loop, so a document that's only partially eligible must not block the
    attributes that are. Returns the attribute names actually pseudonymized
    this call, for the caller's event payload. `object_type_client` is
    deliberately an explicit parameter rather than reaching into
    `app.state` (same convention as `retention_actions.py`'s functions
    taking `storage` explicitly) - lets a test bind its own client to its
    own event loop instead of reusing the `TestClient` lifespan's, which a
    plain `async def` test function does not share (a real, hit-during-
    this-session `RuntimeError: ... bound to a different event loop`)."""
    if document.object_type_id is None:
        return []
    object_type = await object_type_client.get(document.object_type_id)
    if object_type is None:
        return []
    key = _get_pseudonymization_key()
    pseudonymized: list[str] = []
    for attribute_definition in object_type["attributes"]:
        if not attribute_definition.get("personal_data"):
            continue
        attribute_name = attribute_definition["name"]
        value = document.attributes.get(attribute_name)
        if value is None or value == "" or value == repository.PSEUDONYMIZED_ATTRIBUTE_PLACEHOLDER:
            continue
        encrypted_value = crypto.encrypt(json.dumps(value).encode("utf-8"), key)
        try:
            await repository.pseudonymize_attribute(
                session,
                document.id,
                attribute_name,
                encrypted_value=encrypted_value,
                pseudonymized_by=triggered_by,
                reason=reason,
            )
        except repository.AlreadyPseudonymizedError:
            continue
        pseudonymized.append(attribute_name)
    return pseudonymized


@app.post(
    "/documents/{document_id}/attributes/{attribute_name}/reveal",
    response_model=RevealedAttributeOut,
)
async def reveal_document_attribute(
    document_id: str,
    attribute_name: str,
    payload: RevealAttributeRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> RevealedAttributeOut:
    """Decrypts and returns the original value of a pseudonymized
    attribute (5.2, Post-Roadmap Phase 41 Session 2, ADR 0156) -
    transiently, in this response only: the live `Document.attributes`
    value stays the placeholder, nothing is restored in place (see
    docs/services/document-service.md "Open Points"). Always published as
    `document.attribute.revealed`, unconditionally (unlike
    `_should_log_document_access`'s configurable viewed/downloaded
    logging) - re-exposing personal data is inherently security-relevant
    every single time, not an optionally-quiet business-as-usual read."""
    actor_revealed_by = identity.actor
    await _require_reveal_permission(x_dms_principal)
    try:
        vault_entry = await repository.get_pseudonymized_attribute(
            session, document_id, attribute_name
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    key = _get_pseudonymization_key()
    try:
        original_value = json.loads(crypto.decrypt(vault_entry.encrypted_value, key))
    except crypto.DecryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    await repository.mark_revealed(session, vault_entry.id, revealed_by=actor_revealed_by)
    await session.commit()
    await publish_event(
        "document.attribute.revealed",
        subject=document_id,
        payload={"attribute_name": attribute_name},
        actor=actor_revealed_by,
    )
    return RevealedAttributeOut(
        document_id=document_id,
        attribute_name=attribute_name,
        value=original_value,
        reason=vault_entry.reason,
        pseudonymized_by=vault_entry.pseudonymized_by,
        pseudonymized_at=vault_entry.pseudonymized_at,
    )


@app.post(
    "/documents/{document_id}/attributes/{attribute_name}/restore",
    response_model=RestoredAttributeOut,
)
async def restore_document_attribute(
    document_id: str,
    attribute_name: str,
    payload: RestoreAttributeRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> RestoredAttributeOut:
    """Un-pseudonymizes an attribute (P62-S2) - ADR 0156's own named,
    deliberately-deferred follow-up ("restoring the live value into
    `Document.attributes` would be a small, mechanically obvious
    follow-up... not built here"). Unlike `reveal` above (transient,
    response-only), this permanently writes the decrypted value back into
    `Document.attributes` in place and deletes the vault entry - the
    attribute is genuinely no longer pseudonymized afterward. Same
    capability as `reveal` (`admin.attribute_reveal`), not
    `admin.attribute_pseudonymization` - permanently re-exposing the value
    is at least as sensitive as a transient reveal, arguably more so (the
    value stays exposed going forward, not just in this one response)."""
    actor_restored_by = identity.actor
    await _require_reveal_permission(x_dms_principal)
    try:
        vault_entry = await repository.get_pseudonymized_attribute(
            session, document_id, attribute_name
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    key = _get_pseudonymization_key()
    try:
        original_value = json.loads(crypto.decrypt(vault_entry.encrypted_value, key))
    except crypto.DecryptionError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    await repository.restore_pseudonymized_attribute(
        session, vault_entry, original_value=original_value
    )
    await session.commit()
    await publish_event(
        "document.attribute.restored",
        subject=document_id,
        payload={"attribute_name": attribute_name},
        actor=actor_restored_by,
    )
    return RestoredAttributeOut(
        document_id=document_id,
        attribute_name=attribute_name,
        value=original_value,
        restored_by=actor_restored_by,
        restored_at=datetime.now(UTC),
    )


@app.get(
    "/documents/{document_id}/attributes/pseudonymized",
    response_model=list[PseudonymizedAttributeOut],
)
async def list_pseudonymized_document_attributes(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[PseudonymizedAttributeOut]:
    """Which attributes are currently pseudonymized (no plaintext, no
    `encrypted_value` exposed) - gated like any other regular document
    read (`document.read`), NOT the admin-only reveal capability, mirroring
    `list_derived_documents` above."""
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    return await repository.list_pseudonymized_attributes(session, document_id)


@app.get("/documents/{document_id}/redaction-preview/page-count")
async def get_redaction_preview_page_count(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Document redaction (14.2, post-roadmap phase 31 session 4, ADR 0115) -
    proxies to rendering-service so the browser never talks to
    rendering-service/storage-service directly (consistent with this
    project's architecture). `document.read` gate mirrors the PDF export
    feature's endpoint (P28, ADR 0107) - both read the document's actual
    content."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_version(
            session, document_id, document.current_version_number
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.redaction.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")
    if version.content_type != "application/pdf":
        raise HTTPException(status_code=422, detail="Nur PDF-Dokumente haben Seiten zum Schwärzen")
    data = await app.state.storage.download(version.storage_object_key)
    try:
        page_count = await app.state.rendering_client.pdf_page_count(
            data=data, x_dms_principal="system:redaction-preview"
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    return {"page_count": page_count}


@app.get("/documents/{document_id}/redaction-preview/page-image")
async def get_redaction_preview_page_image(
    document_id: str,
    page_number: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_version(
            session, document_id, document.current_version_number
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.redaction.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")
    if version.content_type != "application/pdf":
        raise HTTPException(status_code=422, detail="Nur PDF-Dokumente haben Seiten zum Schwärzen")
    data = await app.state.storage.download(version.storage_object_key)
    try:
        image = await app.state.rendering_client.pdf_page_image(
            data=data, page_number=page_number, x_dms_principal="system:redaction-preview"
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    return Response(content=image, media_type="image/png")


@app.post(
    "/documents/{document_id}/redact",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def redact_document(
    document_id: str,
    payload: RedactionRequest,
    x_dms_principal: str = Header(default=""),
    x_dms_maintenance_active: str = Header(default="false"),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Document redaction workflow (14.2, post-roadmap phase 31 session 4,
    ADR 0115). Burns `payload.regions` into a genuinely new, independent PDF
    document, linked back via the P6-S3 provenance fields
    (`derived_from_document_id`/`derived_from_version_number`) plus the new
    `derivation_type="redaction"` discriminator (see models.py) - the "typed
    cross-reference" the plan calls for. Deliberately reuses the normal
    document-creation pipeline (`_prepare_document_fields`/
    `_persist_new_document`) rather than a bespoke creation path: the
    redacted copy gets its own freshly-assigned Kennzeichen (if the object
    type has a generator), goes through the same virus-scan-free path as
    `POST /documents/from-quarantine-release` (the bytes are server-derived
    from an already-scanned source, not newly uploaded by an external
    client), and is picked up by the exact same downstream OCR/rendering/
    search-indexing pipeline as any other document - which is precisely what
    lets the redacted content structurally disappear from the full-text
    index with no separate exclusion mechanism (see ADR 0115: PyMuPDF's
    `apply_redactions()` genuinely removes the covered content, not just
    covers it visually). `document.read` gate on the original mirrors the
    PDF export feature's endpoint (P28, ADR 0107) - creating the redacted
    copy itself is deliberately left as ungated as `POST /documents` already
    is (a pre-existing, documented gap this session doesn't newly introduce)."""
    actor_created_by = identity.actor
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    # Maintenance mode (4.8), Category A (Phase 51 Session 4, ADR 0152): this
    # path cascades into rendering-service (`.redact` below) and persists
    # the result as a new document.
    await _reject_during_maintenance(x_dms_maintenance_active)
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_version(
            session, document_id, document.current_version_number
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.redaction.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")
    if version.content_type != "application/pdf":
        raise HTTPException(status_code=422, detail="Schwärzung ist nur für PDF-Dokumente möglich")

    source_data = await app.state.storage.download(version.storage_object_key)
    try:
        redacted_data = await app.state.rendering_client.redact(
            data=source_data,
            regions=[region.model_dump() for region in payload.regions],
            x_dms_principal=actor_created_by,
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Rendering-Dienst nicht erreichbar - Schwärzung abgebrochen: {exc}",
        ) from exc

    title = f"{document.title} (geschwärzt)"
    parsed_attributes, retention_until, archive_after, _, _ = await _prepare_document_fields(
        session,
        title=title,
        folder_id=document.folder_id,
        object_type_id=document.object_type_id,
        attributes=json.dumps(document.attributes),
        derived_from_document_id=None,
        derived_from_version_number=None,
        x_dms_principal=x_dms_principal,
    )

    redacted_document = await _persist_new_document(
        session,
        data=redacted_data,
        filename=f"{document.title}-geschwaerzt.pdf",
        content_type="application/pdf",
        title=title,
        created_by=actor_created_by,
        folder_id=document.folder_id,
        object_type_id=document.object_type_id,
        attributes=parsed_attributes,
        derived_from_document_id=document.id,
        derived_from_version_number=document.current_version_number,
        originating_case_id=None,
        retention_until=retention_until,
        archive_after=archive_after,
        # Deliberately the DEFAULT event_type ("document.created"), NOT a
        # custom "document.redacted" - rendering-service's consumer
        # (`consumer.py`) dispatches on an EXACT match against
        # "document.created"/"document.version.created" only, everything
        # else is silently ignored (`else: return`). A custom event type
        # here would mean the redacted copy never gets a rendition, is
        # never picked up by OCR, and therefore never reaches search-
        # service's index at all - found live during this session's
        # verification (the redacted copy simply never appeared in search,
        # not even for its still-present, non-redacted text). The
        # redaction-specific context instead travels in the payload below,
        # which audit-service records regardless of event_type via its
        # existing `document.>` wildcard subscription.
        extra_event_payload={
            "derivation_type": "redaction",
            "source_document_id": document.id,
            "region_count": len(payload.regions),
        },
        # The redacted copy inherits the ORIGINAL's CURRENT classification
        # level (not just the object type's static default computed by
        # `_prepare_document_fields` above, discarded here) - redaction must
        # never silently declassify a document. Since classification can
        # only ever be raised (ADR 0114), the original's current level is
        # always at least as high as what the object type would seed for a
        # brand-new document of the same type.
        classification_level=document.classification_level,
        derivation_type="redaction",
    )
    return redacted_document


@app.delete("/documents/{document_id}", response_model=DocumentOut)
async def delete_document(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    actor_deleted_by = identity.actor
    try:
        existing = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, existing.id, access_type="write")
    try:
        document = await repository.delete_document(
            session, document_id, deleted_by=actor_deleted_by
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.deleted",
        subject=document_id,
        payload={"deleted_by": actor_deleted_by},
        actor=actor_deleted_by,
    )
    return document


@app.post("/documents/{document_id}/trash", openapi_extra=PUBLIC, response_model=TrashResult)
async def trash_document(
    document_id: str,
    payload: TrashRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> TrashResult:
    """Deletion request workflow for regular users (5.2, since P7-S1c) -
    optionally gated by the generic four-eyes mechanism (4.3, action type
    `document.delete`, independent of the already existing
    retention-triggered `document.force_delete`): if `document.delete` is
    configured to require approval, it is NOT deleted immediately, but an
    approval request is created instead - the actual execution then follows
    via `consumer.py` once `permission.approval.approved` arrives. By
    default (no configuration), behavior is unchanged: immediate execution,
    the exact same pattern as `force_release_lock` (4.2, P6-S4). Since
    Post-Roadmap Phase 38 Session 4, additionally requires `document.write`
    on the document's own folder (previously ungated, unlike `DELETE
    /documents/{id}` above)."""
    actor_deleted_by = identity.actor
    try:
        existing = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, existing.id, access_type="write")
    if await app.state.approval_client.requires_approval("document.delete"):
        request = await app.state.approval_client.create_request(
            action_type="document.delete",
            initiated_by=actor_deleted_by,
            payload={"document_id": document_id, "deleted_by": actor_deleted_by},
        )
        return TrashResult(status="pending_approval", approval_request_id=request["id"])

    try:
        document = await repository.delete_document(
            session, document_id, deleted_by=actor_deleted_by
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.deleted",
        subject=document_id,
        payload={"deleted_by": actor_deleted_by},
        actor=actor_deleted_by,
    )
    return TrashResult(status="trashed", document=document)


@app.post("/documents/{document_id}/restore", openapi_extra=PUBLIC, response_model=DocumentOut)
async def restore_document(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Trash restoration (5.2, since P7-S1) - only possible within the
    configured deadline (`GET/PUT /trash-config`)."""
    try:
        existing = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, existing.id, access_type="write")
    try:
        document = await repository.restore_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.NotDeletedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.RestorePeriodExpiredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event("document.restored", subject=document_id, payload={}, actor=x_dms_principal)
    return document


async def _require_retention_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 3) - scheduling/changing a
    document's retention deadline or forced-deletion flag previously had NO
    permission check of any kind, a real, currently-open gap distinct from
    (and adjacent to) legal hold: `user-ui`'s `RetentionPanel` already
    gated the LEGAL HOLD set/release buttons on `admin.legal_hold` since
    ADR 0075 (P19-S10) - the plan's original premise that this was still
    missing was stale - but the SAME component's "Save" button for
    `retention_until`/`full_deletion`/reason called this endpoint with no
    gate at all, client or server side. New capability `admin.retention`
    (role "domain-admin-retention") also covers the installation-wide
    `PUT /retention-config`/`PUT /trash-config` below - a deliberately
    separate domain from `admin.legal_hold` (a hold PREVENTS deletion,
    retention administration SCHEDULES it - conceptually opposite actions,
    same reasoning ADR 0075 itself already used to justify not reusing
    `admin.deletion` for legal hold)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.retention"):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Aufbewahrungsverwaltung'",
        )


@app.put("/documents/{document_id}/retention", response_model=DocumentOut)
async def put_retention(
    document_id: str,
    payload: RetentionUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Schedule retention/forced deletion (5.2/5.2a, since P7-S1) - the
    actual enforcement happens asynchronously via `_retention_poll_loop`,
    once `retention_until` is reached (see main.py). Gated by
    `admin.retention` since Post-Roadmap Phase 38 Session 3, see
    `_require_retention_permission`."""
    await _require_retention_permission(x_dms_principal)
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if payload.full_deletion and payload.retention_pseudonymize:
        raise HTTPException(
            status_code=422,
            detail=(
                "full_deletion und retention_pseudonymize schließen sich gegenseitig aus - "
                "nur eine Aktion kann bei Fristablauf ausgelöst werden"
            ),
        )
    if payload.full_deletion:
        reason_required = await _resolve_deletion_reason_required(session, document.object_type_id)
        if reason_required and not payload.reason:
            raise HTTPException(
                status_code=422,
                detail="Ein Löschgrund ist für diesen Objekttyp/diese Installation Pflicht",
            )

    updated = await repository.set_retention(
        session,
        document_id,
        retention_until=payload.retention_until,
        full_deletion=payload.full_deletion,
        reason=payload.reason,
        notify_email=payload.notify_email,
        retention_pseudonymize=payload.retention_pseudonymize,
    )
    await session.commit()
    await publish_event(
        "document.retention.updated",
        subject=document_id,
        payload={
            "retention_until": payload.retention_until.isoformat()
            if payload.retention_until
            else None,
            "full_deletion": payload.full_deletion,
            "retention_pseudonymize": payload.retention_pseudonymize,
        },
        actor=x_dms_principal,
    )
    return updated


async def _require_document_lock_permission(x_dms_principal: str) -> None:
    """Force-releasing someone else's lock (4.2) had NO permission check at
    all until P85-S2 (ADR 0240) - any authenticated principal could do it.
    Now gated by its own domain admin capability `admin.document_lock`
    (role "domain-admin-document-locks"), same "own domain per admin
    concern" precedent as `admin.legal_hold` below."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.document_lock"):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Dokumentsperren-Verwaltung'"
        )


async def _require_legal_hold_permission(x_dms_principal: str) -> None:
    """RBAC (post-roadmap Phase 19 Session 10, ADR 0075) - setting/releasing
    a legal hold previously had NO permission check at all. Checks the new
    domain admin capability `admin.legal_hold` (role "domain-admin-legal-
    hold") - deliberately NOT in the "everyone" group, a legal hold is a
    legally significant, administrative action (5.2), not regular business
    use. `GET /legal-holds` remains deliberately ungated - any user viewing
    a document must be able to see whether/why it is held."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.legal_hold"):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Legal-Hold-Verwaltung'"
        )


@app.post("/legal-holds", response_model=LegalHoldOut, status_code=status.HTTP_201_CREATED)
async def create_legal_hold(
    payload: LegalHoldCreate,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> LegalHoldOut:
    """Set a legal hold (5.2, since P7-S1) - overrides any due action in
    the poll loop until it is released again. Gated by `admin.legal_hold`
    since P19-S10, see `_require_legal_hold_permission`."""
    actor_set_by = identity.actor
    await _require_legal_hold_permission(x_dms_principal)
    try:
        hold = await repository.create_legal_hold(
            session, payload.document_id, set_by=actor_set_by, reason=payload.reason
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.legal_hold.set",
        subject=payload.document_id,
        payload={"set_by": actor_set_by, "reason": payload.reason},
        actor=actor_set_by,
    )
    return hold


@app.post("/legal-holds/{hold_id}/release", response_model=LegalHoldOut)
async def release_legal_hold(
    hold_id: str,
    payload: LegalHoldReleaseRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> LegalHoldOut:
    actor_released_by = identity.actor
    await _require_legal_hold_permission(x_dms_principal)
    try:
        hold = await repository.release_legal_hold(session, hold_id, released_by=actor_released_by)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.AlreadyReleasedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.legal_hold.released",
        subject=hold.document_id,
        payload={"released_by": actor_released_by},
        actor=actor_released_by,
    )
    return hold


@app.get("/legal-holds", response_model=list[LegalHoldOut])
async def list_legal_holds(
    document_id: str,
    active_only: bool = False,
    session: AsyncSession = Depends(get_session),
) -> list[LegalHoldOut]:
    return await repository.list_holds(session, document_id, active_only=active_only)


async def _require_records_quarantine_permission(x_dms_principal: str) -> None:
    """RBAC (post-roadmap phase 31 session 5, ADR 0116) - reuses the
    `_require_legal_hold_permission` PATTERN (a dedicated domain-admin
    capability via `has_permission`, deliberately not in the "everyone"
    group), with a NEW capability `admin.records_quarantine` (role
    "domain-admin-records-quarantine") rather than literally reusing
    `admin.legal_hold` - setting/releasing a records quarantine is a
    materially different, separately-grantable administrative action from
    legal hold (one schedules destruction, the other prevents it), same
    separation-of-duties rationale ADR 0075 itself gives for why legal hold
    got its own domain instead of reusing `domain-admin-deletion`.
    Unlike legal hold's `GET /legal-holds` (deliberately ungated, a hold's
    status is not itself hidden content), `GET /records-quarantine` below
    IS gated by this same capability - it reveals which documents are
    currently hidden by quarantine, which is exactly the restricted-
    visibility content quarantine exists to protect."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(
        x_dms_principal, "admin.records_quarantine"
    ):
        raise HTTPException(
            status_code=403, detail="Fehlende Domain-Admin-Rolle 'Schriftgutquarantäne-Verwaltung'"
        )


@app.post(
    "/records-quarantine", response_model=RecordsQuarantineOut, status_code=status.HTTP_201_CREATED
)
async def create_records_quarantine(
    payload: RecordsQuarantineCreate,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> RecordsQuarantineOut:
    """Move a document into records quarantine (14.2, post-roadmap phase 31
    session 5, ADR 0116) - hides it from `GET /documents?folder_id=...`
    (`repository.list_documents_by_folder`) and, if `auto_delete_at` is
    set, schedules its permanent deletion (see `_retention_poll_loop`'s new
    phase below) unless an active legal hold blocks it."""
    actor_set_by = identity.actor
    await _require_records_quarantine_permission(x_dms_principal)
    try:
        quarantine = await repository.create_records_quarantine(
            session,
            payload.document_id,
            set_by=actor_set_by,
            reason=payload.reason,
            auto_delete_at=payload.auto_delete_at,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.AlreadyQuarantinedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.records_quarantine.set",
        subject=payload.document_id,
        payload={
            "set_by": actor_set_by,
            "reason": payload.reason,
            "auto_delete_at": payload.auto_delete_at.isoformat()
            if payload.auto_delete_at
            else None,
        },
        actor=actor_set_by,
    )
    return quarantine


@app.post("/records-quarantine/{quarantine_id}/release", response_model=RecordsQuarantineOut)
async def release_records_quarantine(
    quarantine_id: str,
    payload: RecordsQuarantineReleaseRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> RecordsQuarantineOut:
    actor_released_by = identity.actor
    await _require_records_quarantine_permission(x_dms_principal)
    try:
        quarantine = await repository.release_records_quarantine(
            session, quarantine_id, released_by=actor_released_by
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.AlreadyReleasedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.records_quarantine.released",
        subject=quarantine.document_id,
        payload={"released_by": actor_released_by},
        actor=actor_released_by,
    )
    return quarantine


@app.get("/records-quarantine", response_model=list[RecordsQuarantineOut])
async def list_records_quarantine(
    document_id: str | None = None,
    active_only: bool = False,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[RecordsQuarantineOut]:
    """Gated (unlike `GET /legal-holds`) - see `_require_records_quarantine_
    permission`'s docstring for why."""
    await _require_records_quarantine_permission(x_dms_principal)
    return await repository.list_records_quarantine(
        session, document_id=document_id, active_only=active_only
    )


async def _require_deletion_register_reader(x_dms_principal: str) -> None:
    """The deletion register (P106-S3, ADR 0290) was readable by anyone who
    reached the service; deletion and retention administration may read it
    now (`DELETION_REGISTER_READERS`)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_any_permission(
        x_dms_principal, DELETION_REGISTER_READERS
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "Fehlende Domain-Admin-Rolle 'Löschadministration' oder 'Aufbewahrungsverwaltung'"
            ),
        )


@app.get("/deletion-register", response_model=list[DeletionRegisterEntryOut])
async def get_deletion_register(
    document_id: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DeletionRegisterEntryOut]:
    """Deletion register (5.2a, since P7-S1) - see docs/services/document-service.md
    regarding the deliberately still-missing separate backup policy (Phase 11)."""
    await _require_deletion_register_reader(x_dms_principal)
    return await repository.list_deletion_register(session, document_id=document_id)


@app.put(
    "/deletion-register/{document_id}/preservation-note",
    response_model=DeletionRegisterEntryOut,
)
async def put_deletion_preservation_note(
    document_id: str,
    payload: PreservationNoteIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DeletionRegisterEntryOut:
    """archival-service notes the TR-ESOR middleware's answer to deleting the
    preserved copy on the document's latest register entry (P104-S2, ADR
    0279). Same caller check as the disposal callbacks."""
    await _require_disposal_callback_permission(x_dms_principal)
    entries = await repository.list_deletion_register(session, document_id=document_id)
    if not entries:
        raise HTTPException(status_code=404, detail="Kein Löschregister-Eintrag zum Dokument")
    entries[0].preservation_note = payload.note
    await session.commit()
    return entries[0]


@app.post(
    "/documents/{document_id}/reconcile-restore-deletion",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reconcile_restore_deletion(
    document_id: str,
    payload: ReconcileRestoreDeletionRequest,
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Deletion reconciliation after restore (10.4, P11-S4): a restore to a
    point in time BEFORE this already-executed forced deletion would
    unintentionally bring the document back to life - this endpoint
    executes "the same mechanism as for the original forced deletion" (10.4
    verbatim) again, instead of maintaining a second, potentially divergent
    implementation. Gated the same way as the reference number field
    (P5e-S2) - no new PermissionServiceClient for such a rare, purely
    operational endpoint."""
    if not _has_kennzeichen_admin_role(x_dms_roles):
        raise HTTPException(
            status_code=403,
            detail=f"Nur die Rolle {settings.kennzeichen_admin_role!r} darf einen "
            "Löschabgleich nach Restore auslösen",
        )
    try:
        # Check existence first: execute_forced_deletion creates the
        # DeletionRegisterEntry BEFORE it removes the document row -
        # without this upfront check, an unknown document_id would leave
        # behind an orphaned register entry before the 404 kicks in.
        await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    await retention_actions.execute_forced_deletion(
        session,
        app.state.storage,
        document_id,
        reason=payload.reason,
        triggered_by="system:restore-reconciliation",
        governance_bypass_role=settings.governance_bypass_role,
    )
    await session.commit()
    await publish_event(
        "document.force_deleted",
        document_id,
        {
            "reason": payload.reason,
            "triggered_by": "system:restore-reconciliation",
            "reconciliation_of_entry_id": payload.original_entry_id,
        },
        actor="system:restore-reconciliation",
    )
    await publish_event(
        "document.resource.deleted",
        document_id,
        {"resource_id": document_id},
        actor="system:restore-reconciliation",
    )


@app.get("/retention-config", response_model=RetentionConfigOut)
async def get_retention_config(session: AsyncSession = Depends(get_session)) -> RetentionConfigOut:
    config = await repository.get_retention_config(session)
    await session.commit()
    return config


@app.put("/retention-config", response_model=RetentionConfigOut)
async def put_retention_config(
    body: RetentionConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> RetentionConfigOut:
    await _require_retention_permission(x_dms_principal)
    config = await repository.update_retention_config(
        session,
        deletion_reason_required=body.deletion_reason_required,
        reminder_lead_days=body.reminder_lead_days,
        deletion_reason_catalog=body.deletion_reason_catalog,
    )
    await session.commit()
    return config


@app.get("/trash-config", response_model=TrashConfigOut)
async def get_trash_config(session: AsyncSession = Depends(get_session)) -> TrashConfigOut:
    config = await repository.get_trash_config(session)
    await session.commit()
    return config


@app.put("/trash-config", response_model=TrashConfigOut)
async def put_trash_config(
    body: TrashConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> TrashConfigOut:
    await _require_retention_permission(x_dms_principal)
    config = await repository.update_trash_config(
        session, restore_period_days=body.restore_period_days
    )
    await session.commit()
    return config


def _has_share_link_admin_role(x_dms_roles: str) -> bool:
    roles = {role.strip() for role in x_dms_roles.split(",") if role.strip()}
    return settings.share_link_revoke_admin_role in roles


@app.get("/share-link-config", response_model=ShareLinkConfigOut)
async def get_share_link_config(session: AsyncSession = Depends(get_session)) -> ShareLinkConfigOut:
    config = await repository.get_share_link_config(session)
    await session.commit()
    return config


@app.put("/share-link-config", response_model=ShareLinkConfigOut)
async def put_share_link_config(
    body: ShareLinkConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ShareLinkConfigOut:
    await _require_document_config_permission(x_dms_principal)
    config = await repository.update_share_link_config(
        session, enabled=body.enabled, max_validity_days=body.max_validity_days
    )
    await session.commit()
    return config


@app.post("/documents/{document_id}/share-links", response_model=ShareLinkOut, status_code=201)
async def create_share_link(
    document_id: str,
    body: ShareLinkCreate,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> ShareLinkOut:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    config = await repository.get_share_link_config(session)
    if not config.enabled:
        # Concept 4.2a: when disabled, "no API route reachable" - implemented
        # here as `404` instead of `403` (a FastAPI route cannot be
        # unregistered at runtime without a restart), see ADR 0047.
        raise HTTPException(status_code=404, detail="Not Found")

    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    now = datetime.now(UTC)
    if body.expires_at <= now:
        raise HTTPException(status_code=400, detail="expires_at muss in der Zukunft liegen")
    if body.expires_at > now + timedelta(days=config.max_validity_days):
        raise HTTPException(
            status_code=400,
            detail=(
                f"expires_at darf höchstens {config.max_validity_days} Tage in der Zukunft liegen"
            ),
        )

    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.share_link.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")

    link = await repository.create_share_link(
        session, document_id=document_id, created_by=x_dms_principal, expires_at=body.expires_at
    )
    await session.commit()
    await publish_event(
        "document.share_link.created",
        document_id,
        {"token": link.token, "expires_at": link.expires_at.isoformat()},
        actor=x_dms_username or x_dms_principal,
    )
    return link


@app.get("/documents/{document_id}/share-links", response_model=list[ShareLinkOut])
async def list_share_links(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[ShareLinkOut]:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    config = await repository.get_share_link_config(session)
    if not config.enabled:
        raise HTTPException(status_code=404, detail="Not Found")

    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.share_link.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")

    links = await repository.list_share_links_for_document(session, document_id)
    await session.commit()
    return links


@app.delete("/share-links/{token}", status_code=204)
async def revoke_share_link_endpoint(
    token: str,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    link = await repository.get_share_link(session, token)
    if link is None:
        raise HTTPException(status_code=404, detail=f"Freigabelink {token!r} unbekannt")
    if link.created_by != x_dms_principal and not _has_share_link_admin_role(x_dms_roles):
        raise HTTPException(
            status_code=403,
            detail="Nur die erzeugende Person oder eine Admin-Rolle darf diesen Link widerrufen",
        )

    await repository.revoke_share_link(session, token, revoked_by=x_dms_principal)
    await session.commit()
    await publish_event(
        "document.share_link.revoked", link.document_id, {"token": token}, actor=x_dms_principal
    )


# --- Office direct editing (post-roadmap feature, WebDAV edit token) -------
# `ms-word:ofe|u|<url>`/`ms-excel:ofe|u|<url>`/`ms-powerpoint:ofe|u|<url>`
# against `webdav-connector` - structurally modeled on the share link block
# above, but NOT purely read-only (`access_type="write"` instead of
# `"read"`) and with a significantly more generous validity duration
# (see settings.py).


@app.post(
    "/documents/{document_id}/webdav-edit-tokens",
    response_model=WebdavEditTokenOut,
    status_code=201,
)
async def create_webdav_edit_token(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> WebdavEditTokenOut:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    # Write permission, not just read permission - this token grants actual
    # editing capability (check-in via WebDAV PUT), unlike a share link.
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.webdav_edit.write",
        access_type="write",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Schreibrecht auf dieses Dokument")

    expires_at = datetime.now(UTC) + timedelta(hours=settings.webdav_edit_token_ttl_hours)
    edit_token = await repository.create_webdav_edit_token(
        session, document_id=document_id, principal_id=x_dms_principal, expires_at=expires_at
    )
    await session.commit()
    await publish_event(
        "document.webdav_edit_token.created",
        document_id,
        {"token": edit_token.token, "expires_at": edit_token.expires_at.isoformat()},
        actor=x_dms_principal,
    )
    return edit_token


@app.get("/documents/{document_id}/webdav-edit-tokens", response_model=list[WebdavEditTokenSummary])
async def list_webdav_edit_tokens(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[WebdavEditTokenSummary]:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.webdav_edit.write",
        access_type="write",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Schreibrecht auf dieses Dokument")

    tokens = await repository.list_webdav_edit_tokens_for_document(session, document_id)
    await session.commit()
    return tokens


@app.delete("/webdav-edit-tokens/{token}", status_code=204)
async def revoke_webdav_edit_token_endpoint(
    token: str,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    edit_token = await repository.get_webdav_edit_token(session, token)
    if edit_token is None:
        raise HTTPException(status_code=404, detail=f"WebDAV-Edit-Token {token!r} unbekannt")
    if edit_token.principal_id != x_dms_principal and not _has_share_link_admin_role(x_dms_roles):
        raise HTTPException(
            status_code=403,
            detail="Nur die anfordernde Person oder eine Admin-Rolle darf dieses Token widerrufen",
        )

    await repository.revoke_webdav_edit_token(session, token, revoked_by=x_dms_principal)
    await session.commit()
    await publish_event(
        "document.webdav_edit_token.revoked",
        edit_token.document_id,
        {"token": token},
        actor=x_dms_principal,
    )


@app.get(
    "/internal/webdav-edit-tokens/{token}",
    response_model=WebdavEditTokenResolveOut,
)
async def resolve_webdav_edit_token(
    token: str, session: AsyncSession = Depends(get_session)
) -> WebdavEditTokenResolveOut:
    """Purely east-west: called directly by `webdav-connector`'s
    `DmsAuthDomainController` against `document_service_base_url` (no
    gateway, no `X-DMS-Principal` - the token itself IS the authentication
    here). A repeat permission check is deliberately not needed (only
    checked at issuance, see ADR) - only expiry/revocation and the
    document's continued existence are checked here."""
    edit_token = await repository.get_webdav_edit_token(session, token)
    if edit_token is None:
        raise HTTPException(status_code=404, detail="WebDAV-Edit-Token unbekannt")
    if not repository.is_webdav_edit_token_active(edit_token, datetime.now(UTC)):
        detail = (
            "WebDAV-Edit-Token widerrufen"
            if edit_token.revoked_at
            else "WebDAV-Edit-Token abgelaufen"
        )
        raise HTTPException(status_code=410, detail=detail)
    try:
        await repository.get_document(session, edit_token.document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Dokument nicht mehr vorhanden") from exc
    return WebdavEditTokenResolveOut(
        document_id=edit_token.document_id, principal_id=edit_token.principal_id
    )


# --- Public, unauthenticated endpoints (4.2a) --------------------------------
# Reachable via the gateway's `public_routes` exception list (no
# X-DMS-Principal, since anonymous) - see docs/services/gateway-service.md.


async def _resolve_active_share_link(session: AsyncSession, token: str):
    config = await repository.get_share_link_config(session)
    if not config.enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    link = await repository.get_share_link(session, token)
    if link is None:
        raise HTTPException(status_code=404, detail="Freigabelink unbekannt")
    if not repository.is_share_link_active(link, datetime.now(UTC)):
        detail = "Freigabelink widerrufen" if link.revoked_at else "Freigabelink abgelaufen"
        raise HTTPException(status_code=410, detail=detail)
    try:
        document = await repository.get_document(session, link.document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail="Dokument nicht mehr vorhanden") from exc
    return link, document


@app.get("/public/share-links", response_model=PublicShareLinkOut)
async def get_public_share_link(
    token: str, session: AsyncSession = Depends(get_session)
) -> PublicShareLinkOut:
    link, document = await _resolve_active_share_link(session, token)
    version = await repository.get_current_version(session, document.id)
    await publish_event("document.share_link.viewed", document.id, {"token": token})
    await session.commit()
    return PublicShareLinkOut(
        title=document.title,
        content_type=version.content_type,
        size_bytes=version.size_bytes,
        expires_at=link.expires_at,
    )


@app.get("/public/share-links/content")
async def get_public_share_link_content(
    token: str, session: AsyncSession = Depends(get_session)
) -> Response:
    link, document = await _resolve_active_share_link(session, token)
    version = await repository.get_current_version(session, document.id)
    try:
        data = await app.state.storage.download(version.storage_object_key)
    except ObjectNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Inhalt im Storage Service nicht (mehr) vorhanden"
        ) from exc
    await publish_event("document.share_link.accessed", document.id, {"token": token})
    await session.commit()
    return Response(content=data, media_type=version.content_type or "application/octet-stream")


@app.get(
    "/documents/{document_id}/versions",
    openapi_extra=PUBLIC,
    response_model=list[DocumentVersionOut],
)
async def list_versions(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[DocumentVersionOut]:
    try:
        document = await repository.get_document(session, document_id)
        versions = await repository.list_versions(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    return versions


@app.get(
    "/documents/{document_id}/versions/{version_number}",
    openapi_extra=PUBLIC,
    response_model=DocumentVersionOut,
)
async def get_version(
    document_id: str,
    version_number: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentVersionOut:
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_version(session, document_id, version_number)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    return version


@app.get("/documents/{document_id}/versions/{version_number}/einvoice", response_model=EinvoiceOut)
async def get_version_einvoice(
    document_id: str,
    version_number: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> EinvoiceOut:
    """What was read from a version that is an e-invoice (P103-S2, ADR 0280);
    404 if it isn't one."""
    try:
        document = await repository.get_document(session, document_id)
        await repository.get_version(session, document_id, version_number)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    record = await einvoices.get(session, document_id, version_number)
    if record is None:
        raise HTTPException(status_code=404, detail="Diese Version ist keine E-Rechnung")
    return EinvoiceOut(
        document_id=record.document_id,
        version_number=record.version_number,
        format_name=record.format_name,
        kind=record.kind,
        number=record.number,
        invoice=record.data,
    )


@app.post("/documents/versions/current/batch", response_model=DocumentVersionsBatchResult)
async def get_current_versions_batch(
    payload: DocumentVersionsBatchRequest,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DocumentVersionsBatchResult:
    """Batch form of `GET /documents/{id}/versions/{version_number}`, always
    the CURRENT version (Phase 50 Session 4) - `webdav-connector`'s root
    `PROPFIND` used to make one call to this per document in a folder
    listing (a genuine N+1, `DmsTreeClient._fetch_current_version`), the
    exact gap this endpoint closes; `cmis-connector` shares the same SDK
    and the same N+1, so it benefits too. Per-document `document.read`
    checked the same way the single-item endpoint above already does (one
    `POST /check/batch` round trip instead of one `/check` per document,
    see `PermissionServiceClient.check_batch`) - a document that
    doesn't exist, has no current version, or the caller can't read is
    simply OMITTED from the result, not an error, so one stale/inaccessible
    id in a large folder listing doesn't fail the whole batch."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    document_ids = list(dict.fromkeys(payload.document_ids))
    if not document_ids:
        return DocumentVersionsBatchResult(versions={})
    allowed = await _readable_documents(x_dms_principal, document_ids)
    versions: dict[str, DocumentVersionOut] = {}
    for document_id in document_ids:
        if not allowed.get(document_id):
            continue
        try:
            versions[document_id] = await repository.get_current_version(session, document_id)
        except (repository.NotFoundError, repository.NoContentError):
            continue
    return DocumentVersionsBatchResult(versions=versions)


# --- Office properties DMS → file (P108-S7, ADR 0292 Decision 4) --------------------------

OFFICE_PROPERTIES_HEADER = "X-DMS-Office-Properties"


async def _aktenzeichen(folder_id: str | None, principal: str) -> str:
    """The Kennzeichen of the document's folder, else of the nearest folder
    above it that has one."""
    for _ in range(10):
        if not folder_id:
            return ""
        folder = await app.state.folder_client.get(folder_id, x_dms_principal=principal)
        if folder is None:
            return ""
        kennzeichen = (folder.get("attributes") or {}).get(KENNZEICHEN_ATTRIBUTE)
        if kennzeichen:
            return str(kennzeichen)
        folder_id = folder.get("parent_id")
    return ""


async def _attribute_text(definition: dict, value) -> str:
    """An attribute as text: a choice by its label, a contact by its name, a
    list joined with „; ", a boolean as Ja/Nein."""
    values = value if isinstance(value, list) else [value]
    kind = definition.get("type")
    if kind == "choice" and definition.get("value_list"):
        entries = await app.state.object_type_client.value_list_entries(definition["value_list"])
        values = [(entries or {}).get(str(v), {}).get("label") or v for v in values]
    elif kind == "contact":
        names = await app.state.contact_client.names([str(v) for v in values])
        values = [names.get(str(v), v) for v in values]
    elif kind == "boolean":
        values = ["Ja" if v is True else "Nein" if v is False else v for v in values]
    return "; ".join(str(v) for v in values if v not in (None, ""))


async def _office_values(
    document: Document,
    version: DocumentVersion,
    config: list[dict],
    attributes: list[dict],
    principal: str,
) -> dict[str, str]:
    """The configured properties' values; one that can't be read (a service
    unreachable) is left empty rather than failing the download."""
    definitions = {a.get("name"): a for a in attributes}
    values: dict[str, str] = {}
    for entry in office_properties.entries(config):
        field = entry.field
        try:
            if field == "title":
                text = document.title
            elif field == "kennzeichen":
                text = (document.attributes or {}).get(KENNZEICHEN_ATTRIBUTE) or ""
            elif field == "aktenzeichen":
                text = await _aktenzeichen(document.folder_id, principal)
            elif field == "vorgangsnummer":
                case = (
                    await app.state.case_client.get(
                        document.originating_case_id, x_dms_principal=principal
                    )
                    if document.originating_case_id
                    else None
                )
                text = (case or {}).get("vorgangsnummer") or ""
            elif field == "version":
                text = str(version.version_number)
            elif field == "author":
                text = document.created_by
            elif field == "status":
                text = "Entwurf" if document.registered_at is None else "Registriert"
            elif field.startswith(office_properties.ATTRIBUTE_PREFIX):
                name = field[len(office_properties.ATTRIBUTE_PREFIX) :]
                raw = (document.attributes or {}).get(name)
                text = (
                    await _attribute_text(definitions.get(name) or {}, raw)
                    if raw not in (None, "", [])
                    else ""
                )
            else:
                continue
        except (httpx.HTTPError, FolderAccessDeniedError):
            logger.warning("office_property_value_unreadable", extra={"field": field})
            text = ""
        values[entry.name] = office_properties.clean(text)
    return values


def _header_safe(text: str) -> str:
    """A header value is Latin-1; the reasons are German."""
    return text.encode("latin-1", "replace").decode("latin-1")


async def _office_copy(
    session: AsyncSession,
    document: Document,
    version: DocumentVersion,
    data: bytes,
    *,
    principal: str,
    wanted: bool,
) -> tuple[bytes, str]:
    """The file a person downloads or checks out: with the type's Office
    properties written into a copy (`written`), or as stored with the
    reason. Services always get the stored file - they archive, render,
    sign or compare checksums - and so do WebDAV/CMIS (`wanted=False`),
    whose sizes and ETags come from the version."""
    if not wanted or principal in SERVICE_PRINCIPALS:
        return data, "unchanged: nicht angefordert"
    if office_properties.detect(data, version.content_type) is None:
        return data, "unchanged: kein Office-Format"
    if document.object_type_id is None:
        return data, "unchanged: kein Objekttyp"
    if document.archived_at is not None:
        return data, "unchanged: archiviert"
    if await repository.has_active_quarantine(session, document.id):
        return data, "unchanged: Schriftgutquarantäne"
    try:
        object_type = await app.state.object_type_client.get(document.object_type_id)
    except httpx.HTTPError:
        return data, "unchanged: Objekttyp nicht lesbar"
    config = (object_type or {}).get("office_properties") or []
    if not config:
        return data, "unchanged: keine Eigenschaften konfiguriert"
    values = await _office_values(
        document, version, config, (object_type or {}).get("attributes") or [], principal
    )
    try:
        return office_properties.write(data, version.content_type, values), "written"
    except office_properties.Unchanged as exc:
        return data, f"unchanged: {exc}"


# --- Office properties file → DMS (P108-S7b, ADR 0292 Decision 4) ------------------------


async def _office_proposal_for_checkin(
    session: AsyncSession,
    document_id: str,
    version: DocumentVersion,
    data: bytes,
    *,
    principal: str,
    actor: str,
    x_dms_principal: str,
) -> OfficePropertyProposal | None:
    """Reads the type's configured properties from a person's new version;
    the attributes they say differently become an open proposal (an older
    open one is superseded). Never applied here, and never a reason for the
    check-in to fail."""
    if principal in SERVICE_PRINCIPALS:
        return None
    try:
        document = await repository.get_document(session, document_id)
        if document.object_type_id is None:
            return None
        if office_properties.detect(data, version.content_type) is None:
            return None
        object_type = await app.state.object_type_client.get(document.object_type_id) or {}
        config = [
            e
            for e in object_type.get("office_properties") or []
            if str(e.get("field", "")).startswith(office_properties.ATTRIBUTE_PREFIX)
        ]
        if not config:
            return None
        file_values = office_properties.read(data, version.content_type)
        if not file_values:
            return None
        attributes = object_type.get("attributes") or []
        labels: dict[str, dict[str, str]] = {}
        for definition in attributes:
            if definition.get("type") == "choice" and definition.get("value_list"):
                entries = await app.state.object_type_client.value_list_entries(
                    definition["value_list"]
                )
                labels[definition["value_list"]] = {
                    key: entry["label"] for key, entry in (entries or {}).items()
                }
        definitions = {a.get("name"): a for a in attributes}
        texts = {}
        for name, value in (document.attributes or {}).items():
            if name in definitions and value not in (None, "", []):
                texts[name] = await _attribute_text(definitions[name], value)
        changes = office_properties.proposal(
            config, attributes, document.attributes or {}, file_values, labels, texts
        )
        if not changes:
            return None
        await session.execute(
            update(OfficePropertyProposal)
            .where(OfficePropertyProposal.document_id == document_id)
            .where(OfficePropertyProposal.state == "open")
            .values(state="superseded")
        )
        proposal = OfficePropertyProposal(
            document_id=document_id,
            version_number=version.version_number,
            changes=changes,
            state="open",
            created_by=actor,
            created_at=datetime.now(UTC),
        )
        session.add(proposal)
        await session.commit()
    except Exception:  # noqa: BLE001 - the version is checked in either way
        logger.warning("office_proposal_failed", exc_info=True)
        await session.rollback()
        return None
    await publish_event(
        "document.office_proposal.created",
        subject=document_id,
        payload={
            "proposal_id": proposal.id,
            "version_number": proposal.version_number,
            "attributes": [c["attribute"] for c in changes],
        },
        actor=actor,
    )
    return proposal


async def _open_proposal(
    session: AsyncSession, document_id: str, proposal_id: str | None = None
) -> OfficePropertyProposal | None:
    query = (
        select(OfficePropertyProposal)
        .where(OfficePropertyProposal.document_id == document_id)
        .where(OfficePropertyProposal.state == "open")
    )
    if proposal_id is not None:
        query = query.where(OfficePropertyProposal.id == proposal_id)
    return (
        (await session.execute(query.order_by(OfficePropertyProposal.created_at.desc())))
        .scalars()
        .first()
    )


@app.get(
    "/documents/{document_id}/office-proposal",
    openapi_extra=BETA,
    response_model=OfficeProposalOut | None,
)
async def get_office_proposal(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> OfficePropertyProposal | None:
    """The open proposal of the current version, or null."""
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    proposal = await _open_proposal(session, document_id)
    if proposal is None or proposal.version_number != document.current_version_number:
        return None
    return proposal


async def _decidable(
    session: AsyncSession, document_id: str, proposal_id: str, principal: str
) -> OfficePropertyProposal:
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(principal, document.id, access_type="write")
    proposal = await _open_proposal(session, document_id, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=409, detail="Kein offener Vorschlag mit dieser Id")
    return proposal


@app.post(
    "/documents/{document_id}/office-proposal/{proposal_id}/apply",
    openapi_extra=BETA,
    response_model=DocumentOut,
)
async def apply_office_proposal(
    document_id: str,
    proposal_id: str,
    payload: OfficeProposalApplyIn,
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> DocumentOut:
    """Takes the confirmed changes into the metadata - checked against the
    object type like any edit (the same path as `PATCH`), audited as
    `document.metadata.updated` with `source: office_properties`."""
    proposal = await _decidable(session, document_id, proposal_id, x_dms_principal)
    chosen = [
        c
        for c in proposal.changes
        if payload.attributes is None or c["attribute"] in payload.attributes
    ]
    if not chosen:
        raise HTTPException(status_code=422, detail="Keine Änderung ausgewählt")
    document = await repository.get_document(session, document_id)
    merged = {**(document.attributes or {}), **{c["attribute"]: c["proposed"] for c in chosen}}
    token = _metadata_source.set(
        {
            "source": "office_properties",
            "proposal_id": proposal.id,
            "attributes": [c["attribute"] for c in chosen],
        }
    )
    try:
        updated = await update_document(
            document_id,
            DocumentUpdate(attributes=merged),
            x_dms_principal=x_dms_principal,
            x_dms_roles=x_dms_roles,
            session=session,
        )
    finally:
        _metadata_source.reset(token)
    proposal = await session.get(OfficePropertyProposal, proposal_id)
    proposal.state = "applied"
    proposal.decided_by = identity.actor
    proposal.decided_at = datetime.now(UTC)
    await session.commit()
    return updated


@app.post(
    "/documents/{document_id}/office-proposal/{proposal_id}/reject",
    openapi_extra=BETA,
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reject_office_proposal(
    document_id: str,
    proposal_id: str,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    """The proposal isn't shown again for this version."""
    proposal = await _decidable(session, document_id, proposal_id, x_dms_principal)
    proposal.state = "rejected"
    proposal.decided_by = identity.actor
    proposal.decided_at = datetime.now(UTC)
    await session.commit()
    await publish_event(
        "document.office_proposal.rejected",
        subject=document_id,
        payload={"proposal_id": proposal_id, "version_number": proposal.version_number},
        actor=identity.actor,
    )


@app.get("/documents/{document_id}/content", openapi_extra=PUBLIC)
async def download_current_content(
    document_id: str,
    wants_properties: bool = Query(default=True, alias="office_properties"),
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_current_version(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    if document.dehydrated_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Dokumentinhalt wurde ausgesondert und muss erst zurückgeholt werden",
        )
    try:
        data = await app.state.storage.download(version.storage_object_key)
    except ObjectNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Inhalt im Storage Service nicht (mehr) vorhanden"
        ) from exc
    if _is_html_content_type(version.content_type):
        data = rewrite_external_references(data)
    if await _should_log_document_access(session, "downloaded", x_dms_roles):
        await publish_event(
            "document.downloaded",
            document_id,
            {"version_number": version.version_number},
            actor=x_dms_username or None,
        )
    # Office properties into a copy (P108-S7); the stored version stays.
    data, outcome = await _office_copy(
        session, document, version, data, principal=x_dms_principal, wanted=wants_properties
    )
    await session.commit()
    return Response(
        content=data,
        media_type=version.content_type or "application/octet-stream",
        headers={OFFICE_PROPERTIES_HEADER: _header_safe(outcome)},
    )


@app.get("/documents/{document_id}/versions/{version_number}/content", openapi_extra=PUBLIC)
async def download_version_content(
    document_id: str,
    version_number: int,
    wants_properties: bool = Query(default=True, alias="office_properties"),
    x_dms_principal: str = Header(default=""),
    x_dms_roles: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_version(session, document_id, version_number)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    if document.dehydrated_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Dokumentinhalt wurde ausgesondert und muss erst zurückgeholt werden",
        )
    try:
        data = await app.state.storage.download(version.storage_object_key)
    except ObjectNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Inhalt im Storage Service nicht (mehr) vorhanden"
        ) from exc
    if _is_html_content_type(version.content_type):
        data = rewrite_external_references(data)
    if await _should_log_document_access(session, "downloaded", x_dms_roles):
        await publish_event(
            "document.downloaded",
            document_id,
            {"version_number": version_number},
            actor=x_dms_username or None,
        )
    data, outcome = await _office_copy(
        session, document, version, data, principal=x_dms_principal, wanted=wants_properties
    )
    await session.commit()
    return Response(
        content=data,
        media_type=version.content_type or "application/octet-stream",
        headers={OFFICE_PROPERTIES_HEADER: _header_safe(outcome)},
    )


@app.post(
    "/documents/{document_id}/versions",
    openapi_extra=PUBLIC,
    response_model=CheckinResult,
    status_code=201,
)
async def checkin_version(
    document_id: str,
    file: UploadFile = File(...),
    expected_base_version_number: int = Form(...),
    comment: str | None = Form(None),
    provenance: str | None = Form(None),
    x_dms_principal: str = Header(default=""),
    x_dms_maintenance_active: str = Header(default="false"),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> CheckinResult:
    actor_created_by = identity.actor
    # Original date/author of an imported version (P105-S2, ADR 0283).
    version_provenance = provenance_fields.parse(provenance, identity.principal)
    # RBAC (Post-Roadmap Phase 38 Session 4, ADR 0149) - checked before the
    # virus scan/anything else, same "fail fast on auth" convention as
    # `create_document` above. An unknown `document_id` is deliberately let
    # through here unchecked (no folder to check against) - `repository.
    # checkin_version` raises its own `404` further down, unchanged.
    try:
        target_document = await repository.get_document(session, document_id)
    except repository.NotFoundError:
        target_document = None
    if target_document is not None:
        await _require_document_permission(x_dms_principal, target_document.id, access_type="write")

    # Maintenance mode (4.8), Category A (Phase 51 Session 4, ADR 0152): same
    # reasoning as `create_document` above - this path cascades into
    # virus-scan-service and storage-service.
    await _reject_during_maintenance(x_dms_maintenance_active)

    # License limit block (concept 9.3, Post-Roadmap Phase 42 Session 2) - a
    # new version is excluded from the "documents" dimension (no new document
    # row, see `create_document`'s comment) but genuinely adds a new object to
    # storage, so it is checked against "storage_gb" here.
    if await app.state.license_limit_client.is_exceeded("storage_gb"):
        raise HTTPException(status_code=403, detail="Speicherlimit der Lizenz überschritten")

    # P66-S3: previously the virus scan AND the full storage-service upload
    # both ran unconditionally before this precondition was ever checked
    # (only inside `repository.checkin_version` further down) - wasting
    # both on a request that was always going to 409 anyway. Neither the
    # lock-conflict check nor the underlying document's existence depends
    # on file content, so both are checked here first; `checkin_version`
    # below still re-checks the lock internally, unchanged (cheap,
    # defense-in-depth).
    try:
        await repository.check_lock_for_checkin(session, document_id, actor_created_by)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.LockConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    data = await file.read()
    content_type = await _resolve_content_type(session, data)

    try:
        await app.state.virus_scan_client.scan(
            data=data,
            filename=file.filename or f"version-{expected_base_version_number + 1}",
            content_type=content_type,
            document_id=document_id,
            created_by=actor_created_by,
        )
    except ScanRejectedError as exc:
        raise HTTPException(
            status_code=422, detail={"error": "virus_detected", "threat_name": exc.threat_name}
        ) from exc
    except ScanUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Virenscan-Dienst nicht erreichbar - Upload abgelehnt"
        ) from exc

    # Retention (5.1/5.2a, since P7-S1): if the document already carries a
    # deadline, this new version also gets the same storage-level lock
    # (only possible at write time, see storage_client.upload docstring) -
    # an unknown document leaves `retention_until=None`. Reuses the lookup
    # from the permission check above instead of a second round trip.
    retention_until = target_document.retention_until if target_document is not None else None

    # Storage quota (P102-S7, ADR 0278): a user's new version is refused in a
    # full area; one a service makes (OCR text layer, signature) counts.
    quota = await _enforce_quota(
        session,
        target_document.folder_id if target_document is not None else None,
        len(data),
        identity.principal,
    )

    checksum = compute_checksum(data)
    key = _object_key(document_id, checksum)
    await app.state.storage.upload(key, data, content_type, retain_until=retention_until)

    try:
        version, is_conflict = await repository.checkin_version(
            session,
            document_id,
            expected_base_version_number=expected_base_version_number,
            storage_object_key=key,
            filename=file.filename or f"version-{expected_base_version_number + 1}",
            content_type=content_type,
            size_bytes=len(data),
            checksum_sha256=checksum,
            created_by=actor_created_by,
            comment=comment,
            provenance=version_provenance,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.LockConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    await session.commit()
    await _count_quota(session, quota, len(data))
    # A new version that is an e-invoice is recorded too (P103-S2); its
    # attributes stay as they are - mappings apply on upload only.
    version_invoice = einvoices.read(data, content_type, version.filename)
    if version_invoice is not None:
        await _record_einvoice(session, document_id, version.version_number, version_invoice)
    await publish_event(
        "document.version.created",
        subject=document_id,
        payload={
            "version_number": version.version_number,
            "is_conflict": is_conflict,
            "created_by": actor_created_by,
            # P92-S1 (ADR 0248), as on document.created.
            "content_type": content_type,
            "filename": version.filename,
        },
        actor=actor_created_by,
    )
    proposal = None
    if not is_conflict:
        proposal = await _office_proposal_for_checkin(
            session,
            document_id,
            version,
            data,
            principal=identity.principal,
            actor=actor_created_by,
            x_dms_principal=x_dms_principal,
        )
    return CheckinResult(version=version, is_conflict=is_conflict, office_proposal=proposal)


async def _require_document_exists(session: AsyncSession, document_id: str) -> None:
    """Shared existence check for the lock endpoints below, whose
    repository functions take a bare `document_id` with no document object
    of their own to check first - `404` before the `_require_document_
    permission` call that follows (same "existence before permission"
    ordering convention as everywhere else in this service). Originally
    `_resolve_folder_id_or_root` (Post-Roadmap Phase 38 Session 4), which
    resolved the document's containing folder as the resource to check -
    since Post-Roadmap Phase 39 Session 4 (ADR 0154) documents check their
    OWN `resource_id` (`document_id` itself) directly, so this helper no
    longer needs to resolve or return anything beyond the existence
    check."""
    try:
        await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/documents/{document_id}/lock", openapi_extra=PUBLIC, response_model=LockOut | None)
async def get_lock(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> LockOut | None:
    await _require_document_exists(session, document_id)
    await _require_document_permission(x_dms_principal, document_id, access_type="read")
    return await repository.get_lock(session, document_id)


@app.post(
    "/documents/{document_id}/lock", openapi_extra=PUBLIC, response_model=LockOut, status_code=201
)
async def acquire_lock(
    document_id: str,
    payload: LockAcquireRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> LockOut:
    actor_locked_by = identity.actor
    await _require_document_exists(session, document_id)
    await _require_document_permission(x_dms_principal, document_id, access_type="write")
    try:
        lock = await repository.acquire_lock(
            session,
            document_id,
            locked_by=actor_locked_by,
            session_id=payload.session_id,
            timeout_seconds=payload.timeout_seconds or settings.default_lock_timeout_seconds,
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.LockConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await session.commit()
    return lock


@app.delete("/documents/{document_id}/lock", openapi_extra=PUBLIC, status_code=204)
async def release_lock(
    document_id: str,
    payload: LockReleaseRequest,
    x_dms_principal: str = Header(default=""),
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> None:
    actor_released_by = identity.actor
    await _require_document_exists(session, document_id)
    await _require_document_permission(x_dms_principal, document_id, access_type="write")
    try:
        await repository.release_lock(session, document_id, released_by=actor_released_by)
    except repository.LockNotHeldError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    await session.commit()


@app.post("/documents/{document_id}/lock/force-release", response_model=ForceReleaseResult)
async def force_release_lock(
    document_id: str,
    payload: LockForceReleaseRequest,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ForceReleaseResult:
    """Administrative force unlock (4.2) - a particularly sensitive audit
    case. Since P6-S4 optionally gated by the generic four-eyes mechanism
    (4.3): if `document.force_unlock` is configured in permission-service to
    require approval, the lock is NOT released immediately, but an approval
    request is created instead - the actual execution then follows via
    `consumer.py` once the `permission.approval.approved` event arrives. By
    default (no configuration), behavior is unchanged: immediate
    execution."""
    actor_released_by = identity.actor
    await _require_document_lock_permission(identity.principal)
    if await app.state.approval_client.requires_approval("document.force_unlock"):
        request = await app.state.approval_client.create_request(
            action_type="document.force_unlock",
            initiated_by=actor_released_by,
            payload={
                "document_id": document_id,
                "released_by": actor_released_by,
                "reason": payload.reason,
            },
        )
        return ForceReleaseResult(status="pending_approval", approval_request_id=request["id"])

    try:
        original_lock = await repository.force_release_lock(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "document.lock.force_released",
        subject=document_id,
        payload={
            "original_locked_by": original_lock.locked_by,
            "released_by": actor_released_by,
            "reason": payload.reason,
        },
        actor=actor_released_by,
    )
    return ForceReleaseResult(status="released", lock=original_lock)


# --- PDF export with export history & combined folder export
# (post-roadmap phase 28, ADR 0107) ----------------------------------


@app.get("/export-config", response_model=ExportConfigOut)
async def get_export_config(session: AsyncSession = Depends(get_session)) -> ExportConfigOut:
    return await repository.get_export_config(session)


@app.put("/export-config", response_model=ExportConfigOut)
async def update_export_config(
    body: ExportConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ExportConfigOut:
    """`stamp_*` (post-roadmap phase 31 session 6, ADR 0117): validated once
    here at config-write time (`stamp_type`/`stamp_position` are already
    `Literal`-typed by the schema; the cross-field "diagonal-center only for
    text" rule and the template's placeholder names aren't expressible as a
    single field's type, so both are checked explicitly), not re-checked on
    every export. Gated by `admin.document_config` since Post-Roadmap Phase
    38 Session 3 (previously deliberately ungated, see `docs/services/
    document-service.md` "Open Points" pre-this-session)."""
    await _require_document_config_permission(x_dms_principal)
    if body.stamp_type != "text" and body.stamp_position == "diagonal-center":
        raise HTTPException(
            status_code=422,
            detail="stamp_position 'diagonal-center' ist nur für stamp_type='text' verfügbar",
        )
    try:
        _resolve_stamp_value(body.stamp_value_template, document_id="x", kennzeichen="y")
    except (KeyError, IndexError) as exc:
        raise HTTPException(
            status_code=422, detail=f"stamp_value_template ungültig: unbekannter Platzhalter {exc}"
        ) from exc
    config = await repository.update_export_config(
        session,
        history_position=body.history_position,
        stamp_enabled=body.stamp_enabled,
        stamp_type=body.stamp_type,
        stamp_value_template=body.stamp_value_template,
        stamp_position=body.stamp_position,
    )
    await session.commit()
    return config


@app.get(
    "/documents/{document_id}/export/accessibility-check", response_model=AccessibilityCheckOut
)
async def get_document_export_accessibility_check(
    document_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> AccessibilityCheckOut:
    """Accessibility pass (14.2, post-roadmap phase 31 session 8) - "explicit
    warning in the Phase 28 export flow when the source document isn't
    tagged/accessible-PDF", queried by `user-ui`'s `PreviewPane` before/next
    to the "Exportieren" button. Same `document.read` gate as the export
    action itself (`export_document` below) - this reveals nothing more
    sensitive than the export already would. Shortcuts on `version.
    content_type` first: only an already-PDF source can possibly carry a
    `/StructTreeRoot` at all (the export pipeline's LibreOffice/Pillow
    conversion never produces one for anything else, see ADR
    0107/`PdfArchiveRenderer`) - avoids a storage download and a
    rendering-service round trip for the common non-PDF case."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_current_version(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if document.dehydrated_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Dokumentinhalt wurde ausgesondert und muss erst zurückgeholt werden",
        )
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.export.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")

    is_pdf = version.content_type == "application/pdf"
    is_tagged, issues = False, []
    if is_pdf:
        data = await app.state.storage.download(version.storage_object_key)
        try:
            is_tagged, issues = await app.state.rendering_client.check_tagged_pdf(
                data=data, x_dms_principal=x_dms_principal
            )
        except RenderingUnavailableError as exc:
            raise HTTPException(
                status_code=502, detail=f"Barrierefreiheits-Prüfung nicht möglich: {exc}"
            ) from exc
    return AccessibilityCheckOut(is_pdf=is_pdf, is_tagged=is_tagged, issues=issues)


@app.post("/documents/{document_id}/export", openapi_extra=BETA)
async def export_document(
    document_id: str,
    history_position: str | None = None,
    annotations: Literal["none", "visible"] = "none",
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Single-document PDF export (post-roadmap phase 28, ADR 0107) -
    "Export" next to "Download" (`GET .../content`): the document's current
    version plus its export history in a configurable order. `history_position`
    overrides `ExportConfig`'s installation-wide default for this call only."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if history_position is not None and history_position not in ("before", "after"):
        raise HTTPException(
            status_code=422, detail="history_position muss 'before' oder 'after' sein"
        )
    try:
        document = await repository.get_document(session, document_id)
        version = await repository.get_current_version(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if document.dehydrated_at is not None:
        raise HTTPException(
            status_code=409,
            detail="Dokumentinhalt wurde ausgesondert und muss erst zurückgeholt werden",
        )
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.export.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf dieses Dokument")

    config = await repository.get_export_config(session)
    effective_position = (
        history_position if history_position is not None else config.history_position
    )

    # P102-S3 (ADR 0275 Decision 6): only on request, only what the exporter
    # may see.
    export_annotations = (
        await _export_annotations(
            session,
            document,
            version,
            x_dms_principal,
            await app.state.permission_client.group_ids(x_dms_principal),
        )
        if annotations == "visible"
        else None
    )
    try:
        export_pdf = await _build_document_export_pdf(
            document,
            version,
            x_dms_principal=x_dms_principal,
            annotations=export_annotations,
            history_position=effective_position,
            stamp_enabled=config.stamp_enabled,
            stamp_type=config.stamp_type,
            stamp_value_template=config.stamp_value_template,
            stamp_position=config.stamp_position,
            storage=app.state.storage,
            rendering_client=app.state.rendering_client,
            audit_client=app.state.audit_client,
        )
    except ObjectNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Inhalt im Storage Service nicht (mehr) vorhanden"
        ) from exc
    except RenderingUnavailableError as exc:
        raise HTTPException(status_code=502, detail=f"PDF-Export nicht erzeugbar: {exc}") from exc

    await publish_event(
        "document.exported",
        document_id,
        {
            "version_number": version.version_number,
            "history_position": effective_position,
            # The export history notes the option (Decision 6).
            "annotations": annotations,
            "annotation_count": len(export_annotations or []),
        },
        actor=x_dms_username or x_dms_principal,
    )
    await session.commit()
    return Response(content=export_pdf, media_type="application/pdf")


@app.post("/folders/{folder_id}/export", response_model=FolderExportJobOut, status_code=202)
async def start_folder_export(
    folder_id: str,
    history_position: str | None = None,
    annotations: Literal["none", "visible"] = "none",
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FolderExportJobOut:
    """Combined folder export (post-roadmap phase 28, ADR 0107) - creates a
    background job instead of blocking the request (LibreOffice conversion
    per contained document plus the merge can take long for many
    documents); poll `GET /folder-exports/{id}` for completion, then
    `GET /folder-exports/{id}/content`."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if history_position is not None and history_position not in ("before", "after"):
        raise HTTPException(
            status_code=422, detail="history_position muss 'before' oder 'after' sein"
        )
    allowed = await app.state.permission_client.check(
        principal_id=x_dms_principal,
        resource_id=folder_id,
        permission="document.export.read",
        access_type="read",
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Kein Leserecht auf diesen Ordner")

    config = await repository.get_export_config(session)
    effective_position = (
        history_position if history_position is not None else config.history_position
    )

    job = await repository.create_folder_export_job(
        session,
        folder_id=folder_id,
        history_position=effective_position,
        stamp_enabled=config.stamp_enabled,
        stamp_type=config.stamp_type,
        stamp_value_template=config.stamp_value_template,
        stamp_position=config.stamp_position,
        created_by=x_dms_principal,
        annotations=annotations,
    )
    await session.commit()
    return job


@app.get("/folder-exports/{job_id}", response_model=FolderExportJobOut)
async def get_folder_export(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> FolderExportJobOut:
    try:
        return await repository.get_folder_export_job(session, job_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/folder-exports/{job_id}/content")
async def get_folder_export_content(
    job_id: str, session: AsyncSession = Depends(get_session)
) -> Response:
    try:
        job = await repository.get_folder_export_job(session, job_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if job.status != "completed" or job.storage_object_key is None:
        raise HTTPException(status_code=409, detail=f"Ordner-Export hat Status {job.status!r}")
    try:
        data = await app.state.storage.download(job.storage_object_key)
    except ObjectNotFoundError as exc:
        raise HTTPException(
            status_code=404, detail="Inhalt im Storage Service nicht (mehr) vorhanden"
        ) from exc
    return Response(content=data, media_type="application/pdf")


# --- Annotations (P102-S2, ADR 0275) -------------------------------------------------
#
# Notes and markings on the pages of a version, never in its content. Seeing
# needs `document.read` plus the annotation's visibility; sharing (`group`/
# `all`) needs `document.annotate`; changing is the author's; deleting a
# shared one also `annotation.moderate`. Events never carry the text.

# Image formats a browser shows as they are: one page, the image itself.
ANNOTATABLE_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})


@dataclass
class _AnnotationCaller:
    principal: str
    # The display name (username) - only for the reply notification; the
    # event's `actor` is the principal id, as for every document event.
    name: str
    groups: set[str]
    can_share: bool
    can_moderate: bool


async def _annotation_document(
    session: AsyncSession, document_id: str, x_dms_principal: str
) -> Document:
    """The document, readable by the caller, neither trashed nor in quarantine
    (its annotations are trashed and hidden with it, Decision 5)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await _require_document_permission(x_dms_principal, document.id, access_type="read")
    if document.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Das Dokument liegt im Papierkorb")
    if await repository.has_active_quarantine(session, document_id):
        raise HTTPException(status_code=404, detail="Das Dokument ist in Quarantäne")
    return document


async def _annotation_caller(
    document: Document, x_dms_principal: str, x_dms_username: str | None
) -> _AnnotationCaller:
    client = app.state.permission_client
    can_share = await client.check(
        principal_id=x_dms_principal,
        resource_id=document.id,
        permission="document.annotate",
        access_type="write",
    )
    return _AnnotationCaller(
        principal=x_dms_principal,
        name=x_dms_username or x_dms_principal,
        groups=await client.group_ids(x_dms_principal),
        can_share=can_share,
        can_moderate=await client.has_permission(x_dms_principal, "annotation.moderate"),
    )


def _require_share_right(caller: _AnnotationCaller, visibility: str, group_id: str | None) -> None:
    if visibility == "private":
        return
    if not caller.can_share:
        raise HTTPException(
            status_code=403,
            detail="Geteilte Anmerkungen brauchen das Recht 'document.annotate'",
        )
    if visibility == "group" and group_id not in caller.groups:
        raise HTTPException(status_code=403, detail="Nur für eine eigene Gruppe")


def _annotation_out(row, caller: _AnnotationCaller, root=None, replies=()) -> AnnotationOut:
    root = root or row
    own = row.author == caller.principal
    out = AnnotationOut.model_validate(row)
    out.can_edit = own
    out.can_delete = own or (caller.can_moderate and root.visibility != "private")
    out.can_reply = root.parent_id is None and (root.visibility == "private" or caller.can_share)
    out.replies = [_annotation_out(r, caller, root=row) for r in replies]
    return out


async def _annotation_event(event_type: str, row, caller: _AnnotationCaller, **extra) -> None:
    """Without the text (Decision 7): private notes are personal, and the
    audit trail is read by many."""
    payload = {
        "annotation_id": row.id,
        "version_number": row.version_number,
        "page": row.page,
        "kind": row.kind,
        "visibility": row.visibility,
        "group_id": row.group_id,
        "parent_id": row.parent_id,
        "body_length": len(row.body or ""),
        **extra,
    }
    await publish_event(event_type, row.document_id, payload, actor=caller.principal)


async def _load_annotation(session: AsyncSession, document_id: str, annotation_id: str, caller):
    """The annotation and its root, if the caller may see it (else 404 - an
    unseen note doesn't exist for them)."""
    try:
        row = await annotations.get(session, document_id, annotation_id)
        root = await annotations.get(session, document_id, row.parent_id) if row.parent_id else row
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Anmerkung nicht gefunden") from exc
    if not annotations.can_see(root, caller.principal, caller.groups):
        raise HTTPException(status_code=404, detail="Anmerkung nicht gefunden")
    return row, root


async def _page_groups(session: AsyncSession, document_id: str) -> dict[int, int]:
    versions = await session.scalars(
        select(DocumentVersion).where(DocumentVersion.document_id == document_id)
    )
    return annotations.page_groups(versions.all())


async def _export_annotations(
    session: AsyncSession, document: Document, version, principal: str, groups: set[str]
) -> list[dict]:
    """What `annotations=visible` writes into an export (ADR 0275 Decision
    6): the annotations of the exported version's page view that `principal`
    may see."""
    listing = await annotations.list_visible(
        session, document.id, principal=principal, groups=groups
    )
    page_groups = await _page_groups(session, document.id)
    return annotations.export_entries(
        listing.roots,
        listing.replies,
        group=page_groups.get(version.version_number, version.version_number),
        groups=page_groups,
    )


async def _version_or_404(session: AsyncSession, document: Document, number: int | None):
    try:
        return await repository.get_version(
            session, document.id, number or document.current_version_number
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/documents/{document_id}/annotations")
async def list_annotations(
    document_id: str,
    version: int | None = None,
    q: str | None = None,
    author: str | None = None,
    state: Literal["open", "resolved"] | None = None,
    format: Literal["json", "w3c"] = "json",
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    """The annotations the caller may see, roots with their replies, all
    versions unless `version` is given. `format=w3c`: W3C Web Annotations."""
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    listing = await annotations.list_visible(
        session,
        document_id,
        principal=caller.principal,
        groups=caller.groups,
        q=q,
        author=author,
        state=state,
    )
    groups = await _page_groups(session, document_id)
    if version is not None:
        # The page view of that version: an OCR text-layer version shows the
        # annotations of the version it was made from too (P102-S3).
        group = groups.get(version, version)
        listing.roots = [r for r in listing.roots if groups.get(r.version_number) == group]
    if format == "w3c":
        items = []
        for root in listing.roots:
            items.append(annotations.to_w3c(root))
            items += [annotations.to_w3c(r) for r in listing.replies.get(root.id, [])]
        return {
            "@context": "http://www.w3.org/ns/anno.jsonld",
            "type": "AnnotationCollection",
            "total": len(items),
            "items": items,
        }
    return AnnotationListOut(
        items=[
            _annotation_out(root, caller, replies=listing.replies.get(root.id, []))
            for root in listing.roots
        ],
        can_share=caller.can_share,
        page_groups=groups,
    )


@app.post(
    "/documents/{document_id}/annotations",
    response_model=AnnotationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_annotation(
    document_id: str,
    payload: AnnotationCreate,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> AnnotationOut:
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    version = await _version_or_404(session, document, payload.version_number)
    rects = [r.model_dump() for r in payload.rects]
    try:
        annotations.check_new(
            kind=payload.kind,
            rects=rects,
            body=payload.body,
            color=payload.color,
            visibility=payload.visibility,
            group_id=payload.group_id,
        )
        rects = annotations.check_rects(rects)
    except annotations.AnnotationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _require_share_right(caller, payload.visibility, payload.group_id)
    if (
        await annotations.count_for_version(session, document_id, version.version_number)
        >= annotations.MAX_PER_VERSION
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Höchstens {annotations.MAX_PER_VERSION} Anmerkungen je Version",
        )
    now = datetime.now(UTC)
    row = DocumentAnnotation(
        document_id=document_id,
        version_number=version.version_number,
        page=payload.page,
        kind=payload.kind,
        rects=rects,
        quote=(payload.quote or None) if payload.kind == "highlight" else None,
        body=payload.body,
        color=payload.color,
        visibility=payload.visibility,
        group_id=payload.group_id if payload.visibility == "group" else None,
        author=caller.principal,
        author_name=caller.name,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    await _annotation_event("document.annotation.created", row, caller)
    await session.commit()
    return _annotation_out(row, caller)


@app.post(
    "/documents/{document_id}/annotations/{annotation_id}/replies",
    response_model=AnnotationOut,
    status_code=status.HTTP_201_CREATED,
)
async def reply_to_annotation(
    document_id: str,
    annotation_id: str,
    payload: AnnotationReplyCreate,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> AnnotationOut:
    """One level: a reply to a reply is a reply to its root."""
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    _, root = await _load_annotation(session, document_id, annotation_id, caller)
    _require_share_right(caller, root.visibility, root.group_id)
    if len(payload.body) > annotations.MAX_BODY:
        raise HTTPException(status_code=422, detail=f"Höchstens {annotations.MAX_BODY} Zeichen")
    now = datetime.now(UTC)
    row = DocumentAnnotation(
        document_id=document_id,
        version_number=root.version_number,
        page=root.page,
        kind="reply",
        rects=[],
        body=payload.body,
        visibility=root.visibility,
        group_id=root.group_id,
        author=caller.principal,
        author_name=caller.name,
        parent_id=root.id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    # `root_author` lets notification-service tell the root's author (and
    # nobody else) - an id, no text.
    await _annotation_event(
        "document.annotation.created",
        row,
        caller,
        root_author=root.author,
        replier_name=caller.name,
    )
    await session.commit()
    return _annotation_out(row, caller, root=root)


@app.patch("/documents/{document_id}/annotations/{annotation_id}", response_model=AnnotationOut)
async def update_annotation(
    document_id: str,
    annotation_id: str,
    payload: AnnotationUpdate,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> AnnotationOut:
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    row, root = await _load_annotation(session, document_id, annotation_id, caller)
    if row.author != caller.principal:
        raise HTTPException(status_code=403, detail="Nur die Verfasserin oder der Verfasser")
    fields = payload.model_fields_set
    try:
        if "body" in fields and payload.body is not None:
            if len(payload.body) > annotations.MAX_BODY:
                raise annotations.AnnotationError(f"Höchstens {annotations.MAX_BODY} Zeichen")
            if row.kind == "note" or row.kind == "reply":
                if not payload.body.strip():
                    raise annotations.AnnotationError("Der Text darf nicht leer sein")
            row.body = payload.body
        if row.parent_id is None:
            if "color" in fields:
                if payload.color is not None and payload.color not in annotations.COLORS:
                    raise annotations.AnnotationError(f"Unbekannte Farbe {payload.color!r}")
                row.color = payload.color
            if "rects" in fields and payload.rects is not None:
                rects = annotations.check_rects([r.model_dump() for r in payload.rects])
                if not rects or (row.kind == "note" and len(rects) != 1):
                    raise annotations.AnnotationError("Ungültige Position")
                row.rects = rects
                if row.kind == "highlight" and "quote" in fields and payload.quote:
                    row.quote = payload.quote
                # Placed again by hand: no longer "not found".
                if row.anchor_status == "not_found":
                    row.anchor_status = "kept"
            if "visibility" in fields and payload.visibility is not None:
                group_id = payload.group_id if payload.visibility == "group" else None
                if payload.visibility == "group" and not group_id:
                    raise annotations.AnnotationError("Für 'group' wird eine Gruppe gebraucht")
                _require_share_right(caller, payload.visibility, group_id)
                row.visibility, row.group_id = payload.visibility, group_id
                # Replies inherit it.
                await session.execute(
                    update(DocumentAnnotation)
                    .where(DocumentAnnotation.parent_id == row.id)
                    .values(visibility=row.visibility, group_id=row.group_id)
                )
    except annotations.AnnotationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row.updated_at = datetime.now(UTC)
    await _annotation_event("document.annotation.updated", row, caller)
    await session.commit()
    return _annotation_out(row, caller, root=root)


@app.delete(
    "/documents/{document_id}/annotations/{annotation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_annotation(
    document_id: str,
    annotation_id: str,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """The author, or for a shared one `annotation.moderate`. A root takes its
    replies with it."""
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    row, root = await _load_annotation(session, document_id, annotation_id, caller)
    moderated = row.author != caller.principal
    if moderated and not (caller.can_moderate and root.visibility != "private"):
        raise HTTPException(status_code=403, detail="Nur die Verfasserin oder der Verfasser")
    count = await annotations.soft_delete(session, row)
    await _annotation_event(
        "document.annotation.deleted", row, caller, deleted=count, moderated=moderated
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _set_resolved(
    session, document_id, annotation_id, x_dms_principal, x_dms_username, resolved: bool
) -> AnnotationOut:
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    row, root = await _load_annotation(session, document_id, annotation_id, caller)
    if row.parent_id is not None:
        raise HTTPException(status_code=422, detail="Nur eine Anmerkung, keine Antwort")
    _require_share_right(caller, row.visibility, row.group_id)
    if (row.resolved_at is not None) == resolved:
        raise HTTPException(
            status_code=409, detail="Schon erledigt" if resolved else "Ist nicht erledigt"
        )
    now = datetime.now(UTC)
    row.resolved_at, row.resolved_by = (now, caller.principal) if resolved else (None, None)
    row.updated_at = now
    await _annotation_event(
        "document.annotation.resolved" if resolved else "document.annotation.reopened",
        row,
        caller,
    )
    await session.commit()
    replies = await annotations.list_visible(
        session, document_id, principal=caller.principal, groups=caller.groups
    )
    return _annotation_out(row, caller, replies=replies.replies.get(row.id, []))


@app.post(
    "/documents/{document_id}/annotations/{annotation_id}/resolve",
    response_model=AnnotationOut,
)
async def resolve_annotation(
    document_id: str,
    annotation_id: str,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> AnnotationOut:
    return await _set_resolved(
        session, document_id, annotation_id, x_dms_principal, x_dms_username, True
    )


@app.post(
    "/documents/{document_id}/annotations/{annotation_id}/reopen",
    response_model=AnnotationOut,
)
async def reopen_annotation(
    document_id: str,
    annotation_id: str,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> AnnotationOut:
    return await _set_resolved(
        session, document_id, annotation_id, x_dms_principal, x_dms_username, False
    )


@app.post(
    "/documents/{document_id}/annotations/{annotation_id}/take-over",
    response_model=AnnotationOut,
    status_code=status.HTTP_201_CREATED,
)
async def take_over_annotation(
    document_id: str,
    annotation_id: str,
    payload: AnnotationTakeOver,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> AnnotationOut:
    """Copies an annotation (with its replies) to a newer version (Decision
    4). A text marking is re-anchored by its quote in the OCR words of the
    same page, then the neighbouring ones; an area or note keeps its
    position. Not found: same place, flagged `not_found`."""
    document = await _annotation_document(session, document_id, x_dms_principal)
    caller = await _annotation_caller(document, x_dms_principal, x_dms_username)
    source, _ = await _load_annotation(session, document_id, annotation_id, caller)
    if source.parent_id is not None:
        raise HTTPException(status_code=422, detail="Nur eine Anmerkung, keine Antwort")
    if source.author != caller.principal:
        # Someone else's: keeps its author, so only who may share at all.
        _require_share_right(caller, source.visibility, source.group_id)
    target = await _version_or_404(session, document, payload.version_number)
    if target.version_number <= source.version_number:
        raise HTTPException(status_code=422, detail="Nur zu einer neueren Version")
    groups = await _page_groups(session, document_id)
    if groups.get(target.version_number) == groups.get(source.version_number):
        raise HTTPException(
            status_code=422,
            detail="Diese Version hat dieselben Seiten - die Anmerkung erscheint dort schon",
        )
    already = await session.scalar(
        select(DocumentAnnotation.id).where(
            DocumentAnnotation.copied_from_id == source.id,
            DocumentAnnotation.version_number == target.version_number,
            DocumentAnnotation.deleted_at.is_(None),
        )
    )
    if already:
        raise HTTPException(status_code=409, detail="Schon zu dieser Version übernommen")
    if (
        await annotations.count_for_version(session, document_id, target.version_number)
        >= annotations.MAX_PER_VERSION
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Höchstens {annotations.MAX_PER_VERSION} Anmerkungen je Version",
        )
    page, rects, anchor = source.page, list(source.rects or []), "kept"
    if source.kind == "highlight" and source.quote:
        anchor = "not_found"
        try:
            pages = await app.state.ocr_client.pages(
                document_id=document_id,
                version_number=target.version_number,
                x_dms_principal=x_dms_principal,
            )
        except httpx.HTTPError:
            pages = None
        found = annotations.reanchor(source.quote, source.page or 1, pages or [])
        if found:
            page, rects = found
            anchor = "found"
    now = datetime.now(UTC)

    def copy(row, **overrides) -> DocumentAnnotation:
        values = {
            c: getattr(row, c)
            for c in (
                "document_id",
                "page",
                "kind",
                "rects",
                "quote",
                "body",
                "color",
                "visibility",
                "group_id",
                "author",
                "author_name",
                "resolved_at",
                "resolved_by",
            )
        }
        values.update(
            version_number=target.version_number,
            copied_from_id=row.id,
            # The copy keeps when it was written (P102-S3); `updated_at`
            # says when it was taken over.
            created_at=row.created_at,
            updated_at=now,
            **overrides,
        )
        return DocumentAnnotation(**values)

    new_root = copy(source, page=page, rects=rects, anchor_status=anchor)
    session.add(new_root)
    await session.flush()
    replies = (
        await annotations.list_visible(
            session, document_id, principal=caller.principal, groups=caller.groups
        )
    ).replies.get(source.id, [])
    new_replies = [copy(r, page=page, parent_id=new_root.id) for r in replies]
    session.add_all(new_replies)
    await session.flush()
    await _annotation_event(
        "document.annotation.created",
        new_root,
        caller,
        copied_from_id=source.id,
        anchor_status=anchor,
    )
    await session.commit()
    return _annotation_out(new_root, caller, replies=new_replies)


# --- Page images of any version (ADR 0275 Decision 2) ---------------------------------


async def _pdf_form(document: Document, version, x_dms_principal: str) -> bytes:
    """The PDF itself, or its `pdf_archive` rendition (422 if there is none
    - the UI says the format can't be annotated yet)."""
    if version.content_type == "application/pdf":
        return await app.state.storage.download(version.storage_object_key)
    try:
        data = await app.state.rendering_client.pdf_rendition(
            document_id=document.id,
            version_number=version.version_number,
            x_dms_principal=x_dms_principal,
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    if data is None:
        raise HTTPException(
            status_code=422,
            detail="Für diese Version gibt es (noch) keine PDF-Fassung zum Anmerken",
        )
    return data


@app.get("/documents/{document_id}/versions/{version_number}/pages")
async def get_version_pages(
    document_id: str,
    version_number: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """How many pages a version has for annotating, and from where: `original`
    (a PDF), `image` (one page, the image itself) or `rendition`."""
    document = await _annotation_document(session, document_id, x_dms_principal)
    version = await _version_or_404(session, document, version_number)
    if version.content_type in ANNOTATABLE_IMAGE_TYPES:
        return {"page_count": 1, "source": "image"}
    data = await _pdf_form(document, version, x_dms_principal)
    try:
        count = await app.state.rendering_client.pdf_page_count(
            data=data, x_dms_principal="system:annotation-pages"
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    source = "original" if version.content_type == "application/pdf" else "rendition"
    return {"page_count": count, "source": source}


@app.get("/documents/{document_id}/versions/{version_number}/pages/{page}/image")
async def get_version_page_image(
    document_id: str,
    version_number: int,
    page: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    document = await _annotation_document(session, document_id, x_dms_principal)
    version = await _version_or_404(session, document, version_number)
    if page < 1:
        raise HTTPException(status_code=422, detail="Seiten zählen ab 1")
    if version.content_type in ANNOTATABLE_IMAGE_TYPES:
        if page != 1:
            raise HTTPException(status_code=404, detail="Ein Bild hat eine Seite")
        data = await app.state.storage.download(version.storage_object_key)
        return Response(
            content=data,
            media_type=version.content_type,
            headers={"Cache-Control": "private, max-age=3600"},
        )
    data = await _pdf_form(document, version, x_dms_principal)
    try:
        image = await app.state.rendering_client.pdf_page_image(
            data=data, page_number=page, x_dms_principal="system:annotation-pages"
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    # A version never changes: the browser may keep the image.
    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


# --- Form letters (P102-S5, ADR 0277) --------------------------------------------------
#
# Templates are ordinary DOCX/ODT documents, registered here; a letter is
# rendered by rendering-service and filed as a new document whose origin is
# the template version. A single letter is made in the request; a series
# becomes a job for the background loop. Records are resolved when the job is
# created, with the caller's rights.

FORM_LETTER_MANAGE = "form_letter.manage"


async def _require_form_letter_manage(x_dms_principal: str) -> None:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, FORM_LETTER_MANAGE):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {FORM_LETTER_MANAGE!r}")


async def _template_document(session: AsyncSession, document_id: str) -> Document:
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=422, detail="Das Vorlagendokument gibt es nicht") from exc
    if document.deleted_at is not None:
        raise HTTPException(status_code=422, detail="Das Vorlagendokument liegt im Papierkorb")
    version = await repository.get_current_version(session, document.id)
    if form_letters.template_kind(version.content_type, version.filename) is None:
        raise HTTPException(
            status_code=422, detail="Eine Vorlage muss eine DOCX- oder ODT-Datei sein"
        )
    return document


def _template_out(template: FormLetterTemplate, title: str | None) -> FormLetterTemplateOut:
    out = FormLetterTemplateOut.model_validate(template)
    out.template_title = title
    return out


@app.get("/form-letter-templates", response_model=list[FormLetterTemplateOut])
async def list_form_letter_templates(
    scope: FormLetterScope | None = None,
    include_inactive: bool = False,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[FormLetterTemplateOut]:
    """The templates the caller can use: active ones whose template document
    they may read (`include_inactive` for administrators)."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if include_inactive:
        await _require_form_letter_manage(x_dms_principal)
    rows = list(
        (await session.scalars(select(FormLetterTemplate).order_by(FormLetterTemplate.name))).all()
    )
    rows = [
        r
        for r in rows
        if (include_inactive or r.active) and (scope is None or scope in (r.scopes or []))
    ]
    readable = await _readable_documents(
        x_dms_principal, list({r.template_document_id for r in rows})
    )
    titles = {
        d.id: d.title
        for d in (
            await session.scalars(
                select(Document).where(Document.id.in_([r.template_document_id for r in rows]))
            )
        ).all()
    }
    return [
        _template_out(r, titles.get(r.template_document_id))
        for r in rows
        if include_inactive or readable.get(r.template_document_id, False)
    ]


@app.get("/form-letter-templates/candidates", response_model=list[FormLetterCandidateOut])
async def form_letter_template_candidates(
    document_id: str | None = None,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[FormLetterCandidateOut]:
    """For the admin UI's template form (P102-S6): the DOCX/ODT documents in
    the root folder „Vorlagen" (`form_letter_template_folder_name`), or the
    one `document_id` if it can be a template. Only what the caller may read."""
    await _require_form_letter_manage(x_dms_principal)
    documents: list[Document] = []
    folder_names: dict[str, str] = {}
    if document_id:
        try:
            documents = [await repository.get_document(session, document_id)]
        except repository.NotFoundError:
            documents = []
    else:
        try:
            roots = await app.state.folder_client.children("root", x_dms_principal=x_dms_principal)
        except httpx.HTTPError:
            roots = []
        for folder in roots:
            if folder.get("name") == settings.form_letter_template_folder_name:
                folder_names[folder["id"]] = folder["name"]
                documents += await repository.list_documents_by_folder(session, folder["id"])
    documents = [d for d in documents if d.deleted_at is None]
    readable = await _readable_documents(x_dms_principal, [d.id for d in documents])
    result = []
    for document in documents:
        if not readable.get(document.id, False):
            continue
        version = await repository.get_current_version(session, document.id)
        if form_letters.template_kind(version.content_type, version.filename) is None:
            continue
        result.append(
            FormLetterCandidateOut(
                id=document.id,
                title=document.title,
                filename=version.filename,
                folder_id=document.folder_id,
                folder_name=folder_names.get(document.folder_id or ""),
            )
        )
    return sorted(result, key=lambda c: c.title.lower())


async def _save_template(
    session: AsyncSession, template: FormLetterTemplate, payload: FormLetterTemplateIn
) -> None:
    document = await _template_document(session, payload.template_document_id)
    clash = await session.scalar(
        select(FormLetterTemplate.id).where(
            FormLetterTemplate.name == payload.name, FormLetterTemplate.id != template.id
        )
    )
    if clash:
        raise HTTPException(status_code=409, detail=f"Eine Vorlage {payload.name!r} gibt es schon")
    if payload.result_object_type_id is not None:
        object_type = await app.state.object_type_client.get(payload.result_object_type_id)
        if object_type is None or object_type.get("applies_to") != "document":
            raise HTTPException(
                status_code=422, detail="Der Ergebnis-Objekttyp ist kein Dokumenttyp"
            )
    for field_name, value in payload.model_dump().items():
        setattr(template, field_name, value)
    template.scopes = list(dict.fromkeys(payload.scopes))
    template.template_document_id = document.id
    template.updated_at = datetime.now(UTC)


@app.post(
    "/form-letter-templates",
    response_model=FormLetterTemplateOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_form_letter_template(
    payload: FormLetterTemplateIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FormLetterTemplateOut:
    await _require_form_letter_manage(x_dms_principal)
    now = datetime.now(UTC)
    template = FormLetterTemplate(created_by=x_dms_principal, created_at=now, updated_at=now)
    await _save_template(session, template, payload)
    session.add(template)
    await session.flush()
    await publish_event(
        "document.form_letter.template.created",
        template.id,
        {"name": template.name, "template_document_id": template.template_document_id},
        actor=x_dms_principal,
    )
    await session.commit()
    document = await repository.get_document(session, template.template_document_id)
    return _template_out(template, document.title)


@app.put("/form-letter-templates/{template_id}", response_model=FormLetterTemplateOut)
async def update_form_letter_template(
    template_id: str,
    payload: FormLetterTemplateIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FormLetterTemplateOut:
    await _require_form_letter_manage(x_dms_principal)
    template = await session.get(FormLetterTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Vorlage nicht gefunden")
    await _save_template(session, template, payload)
    await publish_event(
        "document.form_letter.template.updated",
        template.id,
        {"name": template.name},
        actor=x_dms_principal,
    )
    await session.commit()
    document = await repository.get_document(session, template.template_document_id)
    return _template_out(template, document.title)


@app.delete("/form-letter-templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_form_letter_template(
    template_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Removes the registration; the template document and the letters made
    from it stay."""
    await _require_form_letter_manage(x_dms_principal)
    template = await session.get(FormLetterTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Vorlage nicht gefunden")
    await session.delete(template)
    await publish_event(
        "document.form_letter.template.deleted",
        template_id,
        {"name": template.name},
        actor=x_dms_principal,
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _template_bytes(session: AsyncSession, document_id: str, version_number: int):
    version = await repository.get_version(session, document_id, version_number)
    data = await app.state.storage.download(version.storage_object_key)
    return data, version.filename, version.content_type


@app.get("/form-letter-templates/{template_id}/fields", response_model=FormLetterFieldsOut)
async def form_letter_template_fields(
    template_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FormLetterFieldsOut:
    """The fields the template's current version reads, or why it can't be
    used (an unclosed placeholder, not a DOCX/ODT)."""
    template = await session.get(FormLetterTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Vorlage nicht gefunden")
    await _require_document_permission(
        x_dms_principal, template.template_document_id, access_type="read"
    )
    document = await repository.get_document(session, template.template_document_id)
    data, filename, content_type = await _template_bytes(
        session, document.id, document.current_version_number
    )
    try:
        result = await app.state.rendering_client.form_letter_fields(
            data=data, filename=filename, content_type=content_type, x_dms_principal=x_dms_principal
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    return FormLetterFieldsOut(**result)


@dataclass
class _ResolvedLetters:
    template: FormLetterTemplate
    template_version: int
    context_kind: str
    context_id: str
    case_id: str | None
    base: dict
    records: list[dict]
    target_folder_id: str | None
    output: str


async def _folder_or_error(folder_id: str, x_dms_principal: str) -> dict:
    try:
        folder = await app.state.folder_client.get(folder_id, x_dms_principal=x_dms_principal)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code, detail=f"Kein Zugriff auf Ordner {folder_id!r}"
        ) from exc
    if folder is None:
        raise HTTPException(status_code=404, detail=f"Ordner {folder_id!r} nicht gefunden")
    return folder


async def _resolve_letters(
    session: AsyncSession,
    payload: FormLetterRequest,
    x_dms_principal: str,
    creator_name: str,
    *,
    need_target: bool,
) -> _ResolvedLetters:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    template = await session.get(FormLetterTemplate, payload.template_id)
    if template is None or not template.active:
        raise HTTPException(status_code=404, detail="Vorlage nicht gefunden")
    if payload.context.kind not in (template.scopes or []):
        raise HTTPException(
            status_code=422, detail=f"Die Vorlage {template.name!r} ist dafür nicht vorgesehen"
        )
    template_document = await _template_document(session, template.template_document_id)
    await _require_document_permission(x_dms_principal, template_document.id, access_type="read")

    kind, context_id = payload.context.kind, payload.context.id
    case_id: str | None = None
    default_target: str | None = None
    if kind == "document":
        try:
            document = await repository.get_document(session, context_id)
        except repository.NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        await _require_document_permission(x_dms_principal, document.id, access_type="read")
        context = form_letters.context_from_document(document)
        default_target = document.folder_id
    elif kind == "folder":
        folder = await _folder_or_error(context_id, x_dms_principal)
        context = form_letters.context_from_folder(folder)
        default_target = folder["id"]
    else:
        try:
            case = await app.state.case_client.get(context_id, x_dms_principal=x_dms_principal)
        except httpx.HTTPStatusError as exc:
            raise HTTPException(
                status_code=exc.response.status_code, detail="Kein Zugriff auf den Vorgang"
            ) from exc
        if case is None:
            raise HTTPException(status_code=404, detail="Vorgang nicht gefunden")
        context = form_letters.context_from_case(case)
        case_id = case["id"]

    source = payload.source
    try:
        if source.kind == "single":
            records: list[dict] = [{}]
        elif source.kind == "folder":
            folder_id = source.folder_id or (context_id if kind == "folder" else None)
            if folder_id is None:
                raise form_letters.FormLetterError(
                    "Für eine Serie je Ordnerobjekt fehlt der Ordner"
                )
            await _folder_or_error(folder_id, x_dms_principal)
            if source.items == "documents":
                documents = await repository.list_documents_by_folder(session, folder_id)
                readable = await _readable_documents(x_dms_principal, [d.id for d in documents])
                records = [
                    form_letters.record_from_document(d)
                    for d in documents
                    if readable.get(d.id, False)
                ]
            else:
                children = await app.state.folder_client.children(
                    folder_id, x_dms_principal=x_dms_principal
                )
                records = [form_letters.record_from_folder(f) for f in children]
        elif source.kind == "csv":
            records = form_letters.parse_csv(source.csv or "")
        else:
            if not source.teamspace_id:
                raise form_letters.FormLetterError("Für eine Serie je Kontakt fehlt der Teamspace")
            try:
                contacts = await app.state.teamspace_client.contacts(
                    source.teamspace_id, x_dms_principal=x_dms_principal
                )
            except httpx.HTTPStatusError as exc:
                raise HTTPException(
                    status_code=exc.response.status_code, detail="Kein Zugriff auf den Teamspace"
                ) from exc
            records = [form_letters.record_from_contact(c) for c in contacts]
        form_letters.check_count(len(records))
    except form_letters.FormLetterError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    target = payload.target_folder_id or default_target
    if need_target:
        if target is None:
            raise HTTPException(status_code=422, detail="Bitte einen Ablageordner wählen")
        if target != "root":
            await _folder_or_error(target, x_dms_principal)
        await _require_document_permission(x_dms_principal, target, access_type="write")
    return _ResolvedLetters(
        template=template,
        template_version=template_document.current_version_number,
        context_kind=kind,
        context_id=context_id,
        case_id=case_id,
        base=form_letters.base_values(context, creator_name=creator_name),
        records=records,
        target_folder_id=target,
        output=payload.output or template.output_default,
    )


@app.post("/form-letters/preview")
async def preview_form_letter(
    payload: FormLetterPreviewRequest,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """One letter as PDF, filed nowhere: `index` picks the record of a
    series. `X-Form-Letter-Count` says how many letters the series has,
    `X-Form-Letter-Missing` which fields had no value."""
    resolved = await _resolve_letters(
        session, payload, x_dms_principal, x_dms_username or x_dms_principal, need_target=False
    )
    if payload.index >= len(resolved.records):
        raise HTTPException(status_code=422, detail="So viele Briefe hat die Serie nicht")
    data, filename, content_type = await _template_bytes(
        session, resolved.template.template_document_id, resolved.template_version
    )
    values = form_letters.letter_values(resolved.base, resolved.records[payload.index] or None)
    try:
        pdf, missing = await app.state.rendering_client.render_form_letter(
            data=data,
            filename=filename,
            content_type=content_type,
            values=values,
            output="pdf",
            x_dms_principal=x_dms_principal,
        )
    except FormLetterTemplateError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    headers = {
        "X-Form-Letter-Count": str(len(resolved.records)),
        "X-Form-Letter-Missing": ",".join(quote(name) for name in missing),
    }
    if payload.page is None:
        return Response(content=pdf, media_type="application/pdf", headers=headers)
    try:
        pages = await app.state.rendering_client.pdf_page_count(
            data=pdf, x_dms_principal="system:form-letter-preview"
        )
        if payload.page > pages:
            raise HTTPException(status_code=422, detail=f"Der Brief hat {pages} Seite(n)")
        image = await app.state.rendering_client.pdf_page_image(
            data=pdf, page_number=payload.page, x_dms_principal="system:form-letter-preview"
        )
    except RenderingUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail=f"Rendering-Dienst nicht erreichbar: {exc}"
        ) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={**headers, "X-Form-Letter-Pages": str(pages)},
    )


@app.post("/form-letters", response_model=FormLetterJobOut)
async def create_form_letters(
    payload: FormLetterRequest,
    response: Response,
    x_dms_principal: str = Header(default=""),
    x_dms_username: str | None = Header(default=None),
    x_dms_maintenance_active: str = Header(default="false"),
    session: AsyncSession = Depends(get_session),
) -> FormLetterJobOut:
    """A single letter is made right away (201, the job completed). A series
    becomes a job (202) the background loop works off; poll
    `GET /form-letter-jobs/{id}`."""
    await _reject_during_maintenance(x_dms_maintenance_active)
    resolved = await _resolve_letters(
        session, payload, x_dms_principal, x_dms_username or x_dms_principal, need_target=True
    )
    now = datetime.now(UTC)
    job = FormLetterJob(
        template_id=resolved.template.id,
        template_document_id=resolved.template.template_document_id,
        template_version=resolved.template_version,
        context_kind=resolved.context_kind,
        context_id=resolved.context_id,
        source=payload.source.kind,
        target_folder_id=resolved.target_folder_id,
        output=resolved.output,
        base_values=resolved.base,
        records=resolved.records,
        status="pending",
        total=len(resolved.records),
        done=0,
        document_ids=[],
        errors=[],
        created_by=x_dms_principal,
        created_by_name=x_dms_username,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    await session.commit()
    if payload.source.kind == "single":
        await _process_form_letter_job(app.state.session_factory, job.id)
        await session.refresh(job)
        response.status_code = status.HTTP_201_CREATED
    else:
        response.status_code = status.HTTP_202_ACCEPTED
    return FormLetterJobOut.model_validate(job)


@app.get("/form-letter-jobs/{job_id}", response_model=FormLetterJobOut)
async def get_form_letter_job(
    job_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FormLetterJobOut:
    job = await session.get(FormLetterJob, job_id)
    if job is None or (
        job.created_by != x_dms_principal
        and not await app.state.permission_client.has_permission(
            x_dms_principal, FORM_LETTER_MANAGE
        )
    ):
        raise HTTPException(status_code=404, detail="Auftrag nicht gefunden")
    return FormLetterJobOut.model_validate(job)


@app.get("/form-letter-jobs", response_model=list[FormLetterJobOut])
async def list_my_form_letter_jobs(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[FormLetterJobOut]:
    """The caller's own recent runs, newest first."""
    rows = await session.scalars(
        select(FormLetterJob)
        .where(FormLetterJob.created_by == x_dms_principal)
        .order_by(FormLetterJob.created_at.desc())
        .limit(20)
    )
    return [FormLetterJobOut.model_validate(r) for r in rows.all()]


async def _process_form_letter_job(session_factory, job_id: str) -> None:
    """Renders and files the letters still open, one commit each so the
    progress is visible; a failed letter is noted and the next one made."""
    async with session_factory() as session:
        job = await session.get(FormLetterJob, job_id)
        if job is None or job.status not in ("pending", "processing"):
            return
        template = await session.get(FormLetterTemplate, job.template_id)
        job.status = "processing"
        await session.commit()
        try:
            data, filename, content_type = await _template_bytes(
                session, job.template_document_id, job.template_version
            )
        except Exception as exc:  # noqa: BLE001 - the job fails with the reason
            job.status = "failed"
            job.errors = [*job.errors, {"index": None, "error": f"Vorlage nicht lesbar: {exc}"}]
            job.updated_at = datetime.now(UTC)
            await session.commit()
            return
        name = template.name if template else "Brief"
        title_pattern = template.title_pattern if template else ""
        result_type = template.result_object_type_id if template else None
        case_id = job.context_id if job.context_kind == "case" else None
        extension = "pdf" if job.output == "pdf" else "docx"
        media_type = (
            "application/pdf"
            if job.output == "pdf"
            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        records = list(job.records or [])
        for index in range(job.done, len(records)):
            values = form_letters.letter_values(job.base_values, records[index] or None)
            title = form_letters.render_title(title_pattern, values, fallback=name)
            try:
                letter, _missing = await app.state.rendering_client.render_form_letter(
                    data=data,
                    filename=filename,
                    content_type=content_type,
                    values=values,
                    output=job.output,
                    x_dms_principal=job.created_by,
                )
                (
                    attributes,
                    retention_until,
                    archive_after,
                    classification_level,
                    type_id,
                ) = await _prepare_document_fields(
                    session,
                    title=title,
                    folder_id=None if job.target_folder_id == "root" else job.target_folder_id,
                    object_type_id=result_type,
                    attributes="{}",
                    derived_from_document_id=None,
                    derived_from_version_number=None,
                    x_dms_principal=job.created_by,
                    check_structure=True,
                )
                document = await _persist_new_document(
                    session,
                    data=letter,
                    filename=f"{re.sub(r'[\\\\/:*?\"<>|]+', '_', title)[:200]}.{extension}",
                    content_type=media_type,
                    title=title,
                    created_by=job.created_by,
                    folder_id=None if job.target_folder_id == "root" else job.target_folder_id,
                    object_type_id=type_id,
                    attributes=attributes,
                    derived_from_document_id=job.template_document_id,
                    derived_from_version_number=job.template_version,
                    originating_case_id=case_id,
                    retention_until=retention_until,
                    archive_after=archive_after,
                    classification_level=classification_level,
                    derivation_type=form_letters.DERIVATION_TYPE,
                    extra_event_payload={
                        "derivation_type": form_letters.DERIVATION_TYPE,
                        "form_letter_template_id": job.template_id,
                        "form_letter_job_id": job.id,
                        "derived_from_version_number": job.template_version,
                    },
                )
                if case_id:
                    try:
                        await app.state.case_client.add_document(
                            case_id, document.id, x_dms_principal=job.created_by
                        )
                    except httpx.HTTPError as exc:
                        job.errors = [
                            *job.errors,
                            {"index": index, "error": f"Nicht mit dem Vorgang verknüpft: {exc}"},
                        ]
                job.document_ids = [*job.document_ids, document.id]
            except HTTPException as exc:
                job.errors = [*job.errors, {"index": index, "title": title, "error": _detail(exc)}]
            except (FormLetterTemplateError, RenderingUnavailableError) as exc:
                job.errors = [*job.errors, {"index": index, "title": title, "error": str(exc)}]
            job.done = index + 1
            job.updated_at = datetime.now(UTC)
            await session.commit()
        job.status = "failed" if not job.document_ids else "completed"
        job.updated_at = datetime.now(UTC)
        await session.commit()
        await publish_event(
            "document.form_letter.job.completed",
            job.id,
            {
                "template_id": job.template_id,
                "context_kind": job.context_kind,
                "context_id": job.context_id,
                "source": job.source,
                "created": len(job.document_ids),
                "failed": len([e for e in job.errors if e.get("index") is not None]),
            },
            actor=job.created_by,
        )


def _detail(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict) and isinstance(detail.get("errors"), list):
        return "; ".join(str(e) for e in detail["errors"])
    return str(detail)


async def _form_letter_poll_loop(session_factory) -> None:
    """Works off pending series, oldest first. Claiming a job is a
    conditional update, so two replicas never take the same one."""
    while True:
        try:
            if not await app.state.permission_client.is_maintenance_active():
                async with session_factory() as session:
                    pending = (
                        await session.scalars(
                            select(FormLetterJob.id)
                            .where(FormLetterJob.status == "pending")
                            .order_by(FormLetterJob.created_at)
                            .limit(5)
                        )
                    ).all()
                for job_id in pending:
                    async with session_factory() as session:
                        claimed = await session.execute(
                            update(FormLetterJob)
                            .where(FormLetterJob.id == job_id, FormLetterJob.status == "pending")
                            .values(status="processing")
                        )
                        await session.commit()
                    if claimed.rowcount:
                        await _process_form_letter_job(session_factory, job_id)
        except Exception:
            logger.exception(
                "Serienbrief-Tick fehlgeschlagen - nächster Versuch beim nächsten Tick."
            )
        await asyncio.sleep(settings.form_letter_poll_interval_seconds)


# --- Storage quotas (P102-S7, ADR 0278) ------------------------------------------------
#
# A quota on a filing area (a folder directly below the root; a teamspace root
# is one too). User actions that add bytes - upload, new version, a move into
# the area, a form letter - are refused (507) when they would exceed it;
# versions made by services (OCR text layer, signatures) go through and count.
# `admin.storage` manages quotas.

QUOTA_ADMIN = "admin.storage"


def _is_system_principal(principal: str | None) -> bool:
    return not principal or principal in SERVICE_PRINCIPALS or principal.startswith("system:")


def _quota_out(quota: StorageQuota) -> StorageQuotaOut:
    return StorageQuotaOut(
        folder_id=quota.folder_id,
        label=quota.label,
        limit_bytes=quota.limit_bytes,
        warn_percent=quota.warn_percent,
        used_bytes=quota.used_bytes,
        percent=quotas.percent(quota.used_bytes, quota.limit_bytes),
        level=quotas.level(quota.used_bytes, quota.limit_bytes, quota.warn_percent),
        computed_at=quota.computed_at,
        updated_at=quota.updated_at,
    )


async def _area_quota(session: AsyncSession, folder_id: str | None) -> StorageQuota | None:
    """The quota of the area a folder belongs to; no request to folder-service
    while no quota exists at all."""
    if not folder_id or folder_id == "root":
        return None
    if not await session.scalar(select(func.count()).select_from(StorageQuota)):
        return None
    try:
        area = await app.state.folder_client.area(folder_id)
    except httpx.HTTPError:
        logger.warning("storage quota: area of %s unknown", folder_id, exc_info=True)
        return None
    if not area or not area.get("area_id"):
        return None
    return await session.get(StorageQuota, area["area_id"])


async def _enforce_quota(
    session: AsyncSession, folder_id: str | None, added: int, principal: str | None
) -> StorageQuota | None:
    """Refuses (507) a user action that would exceed its area's quota.
    Returns the quota to count the bytes on afterwards."""
    quota = await _area_quota(session, folder_id)
    if quota is None:
        return None
    if not _is_system_principal(principal) and quota.used_bytes + added > quota.limit_bytes:
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=quotas.full_message(quota.label, quota.used_bytes, quota.limit_bytes, added),
        )
    return quota


async def _count_quota(session: AsyncSession, quota: StorageQuota | None, added: int) -> None:
    if quota is None or added == 0:
        return
    await session.execute(
        update(StorageQuota)
        .where(StorageQuota.folder_id == quota.folder_id)
        .values(used_bytes=StorageQuota.used_bytes + added)
    )
    await session.commit()


async def _recompute_quota(session: AsyncSession, quota: StorageQuota) -> None:
    ids = await app.state.folder_client.subtree_ids(quota.folder_id)
    if ids is None:
        return
    area = await app.state.folder_client.area(quota.folder_id)
    if area and area.get("area_name"):
        quota.label = area["area_name"]
    quota.used_bytes = await quotas.usage(session, ids)
    quota.computed_at = datetime.now(UTC)


async def _require_quota_admin(x_dms_principal: str) -> None:
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, QUOTA_ADMIN):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {QUOTA_ADMIN!r}")


@app.get("/storage-quotas", response_model=list[StorageQuotaOut])
async def list_storage_quotas(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[StorageQuotaOut]:
    await _require_quota_admin(x_dms_principal)
    rows = await session.scalars(select(StorageQuota).order_by(StorageQuota.label))
    return [_quota_out(q) for q in rows.all()]


@app.get("/storage-quotas/areas", response_model=list[StorageAreaOut])
async def list_storage_areas(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[StorageAreaOut]:
    """Every filing area (the root's folders, teamspace roots included) with
    its quota, if any - what the admin UI offers."""
    await _require_quota_admin(x_dms_principal)
    folders = await app.state.folder_client.children("root", x_dms_principal="document-service")
    by_id = {q.folder_id: q for q in (await session.scalars(select(StorageQuota))).all()}
    return [
        StorageAreaOut(
            folder_id=f["id"],
            name=f.get("name") or f["id"],
            quota=_quota_out(by_id[f["id"]]) if f["id"] in by_id else None,
        )
        for f in sorted(folders, key=lambda f: (f.get("name") or "").lower())
        if not f.get("deleted_at")
    ]


@app.put("/storage-quotas/{folder_id}", response_model=StorageQuotaOut)
async def set_storage_quota(
    folder_id: str,
    payload: StorageQuotaIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> StorageQuotaOut:
    """Sets the quota of a filing area and computes its usage right away."""
    await _require_quota_admin(x_dms_principal)
    area = await app.state.folder_client.area(folder_id)
    if area is None:
        raise HTTPException(status_code=404, detail=f"Ordner {folder_id!r} nicht gefunden")
    if area.get("area_id") != folder_id:
        raise HTTPException(
            status_code=422,
            detail="Ein Kontingent gilt für einen Ablagebereich: einen Ordner direkt unter der "
            "Ablage oder einen Teamspace",
        )
    now = datetime.now(UTC)
    quota = await session.get(StorageQuota, folder_id)
    if quota is None:
        quota = StorageQuota(folder_id=folder_id, created_by=x_dms_principal, created_at=now)
        session.add(quota)
    quota.limit_bytes = payload.limit_bytes
    quota.warn_percent = payload.warn_percent
    quota.label = area.get("area_name") or folder_id
    quota.updated_at = now
    await _recompute_quota(session, quota)
    await publish_event(
        "document.storage_quota.set",
        folder_id,
        {
            "label": quota.label,
            "limit_bytes": quota.limit_bytes,
            "warn_percent": quota.warn_percent,
            "used_bytes": quota.used_bytes,
        },
        actor=x_dms_principal,
    )
    await session.commit()
    return _quota_out(quota)


@app.delete("/storage-quotas/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_storage_quota(
    folder_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await _require_quota_admin(x_dms_principal)
    quota = await session.get(StorageQuota, folder_id)
    if quota is None:
        raise HTTPException(status_code=404, detail="Kein Kontingent für diesen Bereich")
    await session.delete(quota)
    await publish_event(
        "document.storage_quota.removed", folder_id, {"label": quota.label}, actor=x_dms_principal
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/storage-quotas/refresh", response_model=list[StorageQuotaOut])
async def refresh_storage_quotas(
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[StorageQuotaOut]:
    """Recomputes every quota now instead of at the next regular pass."""
    await _require_quota_admin(x_dms_principal)
    rows = list((await session.scalars(select(StorageQuota).order_by(StorageQuota.label))).all())
    for quota in rows:
        await _recompute_quota(session, quota)
    await session.commit()
    return [_quota_out(q) for q in rows]


@app.post("/storage-quotas/folder-move", response_model=FolderMoveQuotaOut)
async def storage_quota_folder_move(
    payload: FolderMoveQuotaIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> FolderMoveQuotaOut:
    """A folder moving to another filing area (P107-S2, ADR 0291) takes every
    version below it along. Before the move (`apply=false`) a user's move
    that would exceed the target's quota is refused (507, the same message as
    an upload); after it (`apply=true`) the bytes leave the source quota and
    count on the target's at once instead of at the next recount. Services
    only: folder-service names the area ids and the acting user."""
    if x_dms_principal not in SERVICE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für Dienste")
    if payload.source_area_id == payload.target_area_id:
        return FolderMoveQuotaOut(moved_bytes=0)
    area_ids = [a for a in (payload.source_area_id, payload.target_area_id) if a]
    found = (
        await session.scalars(select(StorageQuota).where(StorageQuota.folder_id.in_(area_ids)))
    ).all()
    if not found:
        return FolderMoveQuotaOut(moved_bytes=0)
    quota_of = {q.folder_id: q for q in found}
    moved = await quotas.usage(session, payload.folder_ids)
    target = quota_of.get(payload.target_area_id or "")
    if not payload.apply:
        if (
            target is not None
            and not _is_system_principal(payload.actor)
            and target.used_bytes + moved > target.limit_bytes
        ):
            raise HTTPException(
                status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
                detail=quotas.full_message(
                    target.label, target.used_bytes, target.limit_bytes, moved
                ),
            )
        return FolderMoveQuotaOut(moved_bytes=moved)
    for quota, delta in (
        (quota_of.get(payload.source_area_id or ""), -moved),
        (target, moved),
    ):
        if quota is not None and moved:
            await session.execute(
                update(StorageQuota)
                .where(StorageQuota.folder_id == quota.folder_id)
                .values(used_bytes=func.greatest(StorageQuota.used_bytes + delta, 0))
            )
    await session.commit()
    return FolderMoveQuotaOut(moved_bytes=moved)


@app.get("/storage-quotas/for-folder/{folder_id}", response_model=StorageQuotaOut | None)
async def storage_quota_for_folder(
    folder_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> StorageQuotaOut | None:
    """The quota of the area a folder lies in, for the upload form's notice
    (any reader of the folder); null without one."""
    if folder_id != "root":
        await _require_document_permission(x_dms_principal, folder_id, access_type="read")
    quota = await _area_quota(session, folder_id)
    return _quota_out(quota) if quota else None


async def _storage_quota_poll_loop(session_factory) -> None:
    """Recomputes every quota regularly: what was deleted, purged or moved out
    frees space again; what services added is counted."""
    while True:
        await asyncio.sleep(settings.storage_quota_refresh_seconds)
        try:
            async with session_factory() as session:
                for quota in (await session.scalars(select(StorageQuota))).all():
                    await _recompute_quota(session, quota)
                await session.commit()
        except Exception:
            logger.exception("Kontingent-Neuberechnung fehlgeschlagen - nächster Versuch später.")


# --- Reorganisation (P105-S61, ADR 0289 Decision 7) ---
# reorg-service gives the documents of re-assigned files their new
# responsible unit, on its run's starter's behalf (ADR 0240): the starter's
# own `document.write` decides, never the service's.

# Where a re-issued Kennzeichen keeps the number it replaced.
KENNZEICHEN_BEFORE_ATTRIBUTE = "Kennzeichen_vorher"


def _require_reorg_caller(identity: ActingIdentity) -> str:
    """Services only (`403` for a user principal). Returns the acting user
    (`X-DMS-On-Behalf-Of`); without that header the service itself, which
    holds no document rights of its own."""
    if not identity.is_service:
        raise HTTPException(status_code=403, detail="Nur für Dienste")
    return identity.actor


@app.post("/reorg/documents/by-folders", response_model=ReorgDocumentsByFoldersResult)
async def reorg_documents_by_folders(
    payload: ReorgDocumentsByFoldersRequest,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ReorgDocumentsByFoldersResult:
    """The non-deleted documents directly in the given folders, with the
    attribute's current value and their Kennzeichen - the reorganisation's
    planning view (P105-S61, ADR 0289 Decision 7). Services only."""
    _require_reorg_caller(identity)
    documents = await repository.list_active_documents_in_folders(session, payload.folder_ids)
    return ReorgDocumentsByFoldersResult(
        documents=[
            ReorgDocumentEntry(
                id=d.id,
                folder_id=d.folder_id,
                object_type_id=d.object_type_id,
                value=(d.attributes or {}).get(payload.attribute),
                kennzeichen=(d.attributes or {}).get(KENNZEICHEN_ATTRIBUTE),
            )
            for d in documents
        ]
    )


@app.post("/reorg/documents/{document_id}/reassign", response_model=ReorgDocumentReassignResult)
async def reorg_reassign_document(
    document_id: str,
    payload: ReorgDocumentReassignRequest,
    identity: ActingIdentity = Depends(require_acting_identity),
    session: AsyncSession = Depends(get_session),
) -> ReorgDocumentReassignResult:
    """Sets a document's responsible unit (P105-S61, ADR 0289 Decision 7) -
    only when its object type defines the attribute (else
    `skipped="attribute_not_defined"`, no renumbering either). The
    Kennzeichen is re-issued only on a conflict: another non-deleted
    document carries the identical one. The new number comes from
    object-type-service's generator with the new attribute values, the old
    one is kept in `Kennzeichen_vorher`. This is a system renumbering like
    registration, so the manual-change role gate of `PATCH` doesn't apply.
    Idempotent: a second call finds nothing to do and publishes nothing.
    `403` without the starter's `document.write`, `404` unknown or deleted,
    `400` when the object type rejects the new values."""
    actor = _require_reorg_caller(identity)
    try:
        document = await repository.get_document(session, document_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if document.deleted_at is not None:
        raise HTTPException(status_code=404, detail=f"document_id {document_id!r} unbekannt")
    await _require_document_permission(actor, document.id, access_type="write")

    attributes = dict(document.attributes or {})
    old_value = attributes.get(payload.attribute)
    kennzeichen_before = attributes.get(KENNZEICHEN_ATTRIBUTE)
    result = ReorgDocumentReassignResult(
        id=document.id,
        changed=False,
        old_value=old_value,
        new_value=old_value,
        kennzeichen_before=kennzeichen_before,
        kennzeichen_after=kennzeichen_before,
        renumbered=False,
    )
    object_type = (
        await app.state.object_type_client.get(document.object_type_id)
        if document.object_type_id is not None
        else None
    )
    defined = {a.get("name") for a in (object_type or {}).get("attributes") or []}
    if payload.attribute not in defined:
        result.skipped = "attribute_not_defined"
        return result

    attributes[payload.attribute] = payload.value
    if payload.renumber_on_conflict and kennzeichen_before:
        others = await repository.list_documents_by_kennzeichen(session, kennzeichen_before)
        if any(other.id != document.id for other in others):
            try:
                renumbered = await app.state.object_type_client.next_kennzeichen(
                    document.object_type_id, attributes
                )
            except MissingKennzeichenAttributeError:
                renumbered = None
                result.renumber_skipped = "missing_attribute"
            else:
                if renumbered is None:
                    result.renumber_skipped = "no_generator"
            if renumbered is not None:
                attributes[KENNZEICHEN_ATTRIBUTE] = renumbered
                attributes[KENNZEICHEN_BEFORE_ATTRIBUTE] = kennzeichen_before
                result.renumbered = True
                result.kennzeichen_after = renumbered

    if attributes == (document.attributes or {}):
        return result
    checked = await app.state.object_type_client.validate_full(
        document.object_type_id,
        name=document.title,
        attributes=attributes,
        previous_attributes=document.attributes,
    )
    if checked["errors"]:
        raise HTTPException(status_code=400, detail={"errors": checked["errors"]})
    attributes = checked["attributes"]
    await repository.update_document_metadata(
        session, document_id, title=None, attributes=attributes
    )
    await session.commit()
    result.changed = attributes.get(payload.attribute) != old_value
    result.new_value = attributes.get(payload.attribute)
    await publish_event(
        "document.reassigned",
        subject=document_id,
        payload={
            "run_id": payload.run_id,
            "attribute": payload.attribute,
            "old_value": old_value,
            "new_value": result.new_value,
            "kennzeichen_before": kennzeichen_before,
            "kennzeichen_after": result.kennzeichen_after,
            "renumbered": result.renumbered,
        },
        actor=identity.principal,
        on_behalf_of=identity.on_behalf_of,
    )
    return result
