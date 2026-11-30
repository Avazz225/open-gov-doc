"""archival-service sensors (P88-S2b, package B): transfers in progress and
transfers that gave up, for documents and for cases - since P89-S2 also the
case destruction runs (`kind="case_destruction"`). A transient failure
keeps its phase and retries with backoff, so `failed_permanent` is the
only failed state."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dms_metrics_client import SensorRegistry, SensorSpec
from sqlalchemy import func, select

from archival_service.models import (
    ArchivalTransfer,
    CaseArchivalTransfer,
    CaseDestruction,
    PreservationRecord,
)
from archival_service.repository import (
    _ACTIVE_CASE_STATUSES,
    _ACTIVE_DESTRUCTION_STATUSES,
    _ACTIVE_STATUSES,
)

ACTIVE = SensorSpec(
    name="archival.transfers.active",
    group="capacity",
    cost=3,
    description=(
        "Laufende Aussonderungs-Transfers je Art (document, case, case_destruction; "
        "eine durch Quarantaene blockierte Vernichtung zaehlt als laufend)"
    ),
)
FAILED = SensorSpec(
    name="archival.transfers.failed",
    group="reliability",
    cost=2,
    description=(
        "Endgueltig fehlgeschlagene Aussonderungs-Transfers je Art "
        "(document, case, case_destruction)"
    ),
)

# Evidence-preserving storage (P104-S2, ADR 0279).
PRESERVATION = SensorSpec(
    name="archival.preservation.records",
    group="reliability",
    cost=2,
    description=(
        "Übergaben an die TR-ESOR-Middleware je Zustand (pending, submitted, preserved, "
        "failed, deleted, cancelled); failed_final = aufgegeben, wartet auf Hand; "
        "verify_failed = letzte Prüfung des Beweisnachweises negativ"
    ),
)
PRESERVATION_OVERDUE = SensorSpec(
    name="archival.preservation.overdue",
    group="reliability",
    cost=2,
    description=("Übergaben oder Löschungen, die länger als preservation_overdue_hours offen sind"),
)


async def _count(session, model, condition) -> float:
    return float(
        await session.scalar(select(func.count()).select_from(model).where(condition)) or 0
    )


def build_sensors(registry: SensorRegistry, app) -> None:
    async def active() -> dict[tuple[str, ...], float]:
        async with app.state.session_factory() as session:
            return {
                ("document",): await _count(
                    session, ArchivalTransfer, ArchivalTransfer.status.in_(_ACTIVE_STATUSES)
                ),
                ("case",): await _count(
                    session,
                    CaseArchivalTransfer,
                    CaseArchivalTransfer.status.in_(_ACTIVE_CASE_STATUSES),
                ),
                ("case_destruction",): await _count(
                    session,
                    CaseDestruction,
                    CaseDestruction.status.in_(_ACTIVE_DESTRUCTION_STATUSES),
                ),
            }

    async def failed() -> dict[tuple[str, ...], float]:
        async with app.state.session_factory() as session:
            return {
                ("document",): await _count(
                    session, ArchivalTransfer, ArchivalTransfer.status == "failed_permanent"
                ),
                ("case",): await _count(
                    session, CaseArchivalTransfer, CaseArchivalTransfer.status == "failed_permanent"
                ),
                ("case_destruction",): await _count(
                    session, CaseDestruction, CaseDestruction.status == "failed_permanent"
                ),
            }

    async def preservation() -> dict[tuple[str, ...], float]:
        async with app.state.session_factory() as session:
            rows = await session.execute(
                select(
                    PreservationRecord.state, PreservationRecord.retryable, func.count()
                ).group_by(PreservationRecord.state, PreservationRecord.retryable)
            )
            counts = {
                (state,): 0.0
                for state in ("pending", "submitted", "preserved", "failed", "deleted", "cancelled")
            }
            counts[("failed_final",)] = 0.0
            counts[("verify_failed",)] = await _count(
                session,
                PreservationRecord,
                PreservationRecord.last_verify_ok.is_(False)
                & PreservationRecord.state.in_(("submitted", "preserved")),
            )
            for state, retryable, count in rows:
                counts[(state,)] = counts.get((state,), 0.0) + float(count)
                if state == "failed" and not retryable:
                    counts[("failed_final",)] += float(count)
            return counts

    async def overdue() -> float:
        hours = getattr(app.state, "preservation_overdue_hours", 24)
        limit = datetime.now(UTC) - timedelta(hours=hours)
        async with app.state.session_factory() as session:
            open_submission = PreservationRecord.state.in_(("pending", "failed")) & (
                PreservationRecord.created_at < limit
            )
            open_deletion = (
                PreservationRecord.delete_requested_at.is_not(None)
                & PreservationRecord.deleted_at.is_(None)
                & (PreservationRecord.delete_requested_at < limit)
            )
            return await _count(session, PreservationRecord, open_submission | open_deletion)

    registry.on_scrape_async(registry.gauge(PRESERVATION, labelnames=("state",)), preservation)
    registry.on_scrape_async(registry.gauge(PRESERVATION_OVERDUE), overdue)
    registry.on_scrape_async(registry.gauge(ACTIVE, labelnames=("kind",)), active)
    registry.on_scrape_async(registry.gauge(FAILED, labelnames=("kind",)), failed)
