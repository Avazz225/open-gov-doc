"""audit-service sensors (P101-S3a, ADR 0274 Decision 4): the state of the
hash chain and the archive, read from the database at scrape time."""

from __future__ import annotations

from datetime import UTC, datetime

from dms_metrics_client import SensorRegistry, SensorSpec
from sqlalchemy import func, select

from audit_service.models import AuditSegment, AuditVerifyState

CHAIN_OK = SensorSpec(
    name="audit.chain.ok",
    group="security",
    cost=1,
    description="Hash-Kette des Audit-Trails bei der letzten Prüfung intakt (1) oder gebrochen (0)",
)
VERIFIED_AGE = SensorSpec(
    name="audit.chain.verified_age_hours",
    group="security",
    cost=1,
    description="Stunden seit der letzten Prüfung der Audit-Kette",
)
SEGMENTS = SensorSpec(
    name="audit.archive.segments",
    group="capacity",
    cost=1,
    description="Ausgelagerte, signierte Audit-Segmente",
)


def build_sensors(registry: SensorRegistry, session_factory_getter) -> None:
    async def state():
        async with session_factory_getter()() as session:
            return await session.get(AuditVerifyState, 1)

    async def chain_ok():
        current = await state()
        if current is None or current.last_ok is None:
            return None
        return 1 if current.last_ok else 0

    async def verified_age():
        current = await state()
        if current is None or current.last_run_at is None:
            return None
        return round((datetime.now(UTC) - current.last_run_at).total_seconds() / 3600, 2)

    async def segment_count():
        async with session_factory_getter()() as session:
            return await session.scalar(select(func.count()).select_from(AuditSegment))

    registry.on_scrape_async(registry.gauge(CHAIN_OK, optional=True), chain_ok)
    registry.on_scrape_async(registry.gauge(VERIFIED_AGE, optional=True), verified_age)
    registry.on_scrape_async(registry.gauge(SEGMENTS), segment_count)
