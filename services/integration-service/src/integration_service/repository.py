"""Storage of webhook subscriptions, deliveries and attempts (P105-S33)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from dms_common import secret_box
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from integration_service import signing
from integration_service.models import (
    FvMessage,
    HandoverTransfer,
    WebhookAttempt,
    WebhookDelivery,
    WebhookSubscription,
    new_delivery_id,
)

SETTING = "DMS_INTEGRATION_SECRETS_KEY"


class NotFoundError(Exception):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


def encrypt(secret: str, key: str | None) -> bytes:
    return secret_box.encrypt(secret, key, setting=SETTING)


def signing_secrets(sub: WebhookSubscription, key: str | None, *, now: datetime) -> list[str]:
    """The current secret, plus the previous one while it is still valid
    after a rotation."""
    current = [secret_box.decrypt(sub.secret_encrypted, key, setting=SETTING)]
    if (
        sub.previous_secret_encrypted is not None
        and sub.previous_secret_expires_at is not None
        and sub.previous_secret_expires_at > now
    ):
        current.append(secret_box.decrypt(sub.previous_secret_encrypted, key, setting=SETTING))
    return current


async def create_subscription(
    session: AsyncSession, *, key: str | None, created_by: str, **fields
) -> tuple[WebhookSubscription, str]:
    secret = signing.new_secret()
    now = utcnow()
    sub = WebhookSubscription(
        **fields,
        secret_encrypted=encrypt(secret, key),
        created_by=created_by,
        created_at=now,
        updated_at=now,
        consecutive_failures=0,
    )
    session.add(sub)
    await session.flush()
    return sub, secret


async def get_subscription(session: AsyncSession, subscription_id: str) -> WebhookSubscription:
    sub = await session.get(WebhookSubscription, subscription_id)
    if sub is None:
        raise NotFoundError(f"Kein Webhook-Abonnement {subscription_id!r}")
    return sub


async def list_subscriptions(
    session: AsyncSession, *, owner: str | None = None
) -> list[WebhookSubscription]:
    query = select(WebhookSubscription).order_by(WebhookSubscription.created_at)
    if owner is not None:
        query = query.where(WebhookSubscription.owner_principal == owner)
    return list((await session.execute(query)).scalars().all())


async def active_subscriptions(session: AsyncSession) -> list[WebhookSubscription]:
    query = select(WebhookSubscription).where(WebhookSubscription.active.is_(True))
    rows = list((await session.execute(query)).scalars().all())
    for row in rows:
        session.expunge(row)
    return rows


async def rotate_secret(
    session: AsyncSession, sub: WebhookSubscription, *, key: str | None, keep_hours: float
) -> str:
    secret = signing.new_secret()
    now = utcnow()
    sub.previous_secret_encrypted = sub.secret_encrypted
    sub.previous_secret_expires_at = now + timedelta(hours=keep_hours) if keep_hours > 0 else now
    sub.secret_encrypted = encrypt(secret, key)
    sub.updated_at = now
    return secret


async def delivery_stats(session: AsyncSession, subscription_ids: list[str]) -> dict[str, dict]:
    """Per subscription: pending count, last delivery status and time."""
    if not subscription_ids:
        return {}
    stats = {sid: {"pending": 0, "last_status": None, "last_at": None} for sid in subscription_ids}
    pending = await session.execute(
        select(WebhookDelivery.subscription_id, func.count())
        .where(
            WebhookDelivery.subscription_id.in_(subscription_ids),
            WebhookDelivery.status == "pending",
        )
        .group_by(WebhookDelivery.subscription_id)
    )
    for sid, count in pending.all():
        stats[sid]["pending"] = count
    latest = (
        select(
            WebhookDelivery.subscription_id,
            WebhookDelivery.status,
            WebhookDelivery.created_at,
            func.row_number()
            .over(
                partition_by=WebhookDelivery.subscription_id,
                order_by=WebhookDelivery.created_at.desc(),
            )
            .label("rank"),
        )
        .where(WebhookDelivery.subscription_id.in_(subscription_ids))
        .subquery()
    )
    for sid, status, created_at, _rank in (
        await session.execute(select(latest).where(latest.c.rank == 1))
    ).all():
        stats[sid]["last_status"] = status
        stats[sid]["last_at"] = created_at
    return stats


async def list_deliveries(
    session: AsyncSession,
    subscription_id: str,
    *,
    status: str | None,
    limit: int,
    offset: int,
) -> tuple[list[WebhookDelivery], int]:
    base = select(WebhookDelivery).where(WebhookDelivery.subscription_id == subscription_id)
    if status:
        base = base.where(WebhookDelivery.status == status)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        (
            await session.execute(
                base.order_by(WebhookDelivery.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), total


async def get_delivery(session: AsyncSession, delivery_id: str) -> WebhookDelivery:
    delivery = await session.get(WebhookDelivery, delivery_id)
    if delivery is None:
        raise NotFoundError(f"Keine Zustellung {delivery_id!r}")
    return delivery


async def attempts_of(session: AsyncSession, delivery_id: str) -> list[WebhookAttempt]:
    query = (
        select(WebhookAttempt)
        .where(WebhookAttempt.delivery_id == delivery_id)
        .order_by(WebhookAttempt.attempted_at)
    )
    return list((await session.execute(query)).scalars().all())


def add_test_delivery(
    session: AsyncSession, sub: WebhookSubscription, body: str
) -> WebhookDelivery:
    now = utcnow()
    delivery = WebhookDelivery(
        id=new_delivery_id(),
        subscription_id=sub.id,
        event_id=f"test-{now.timestamp()}",
        event_type="webhook.test",
        body=body,
        status="pending",
        attempts=0,
        schedule_offset=0,
        is_test=True,
        next_attempt_at=None,  # sent right away by the request itself
        created_at=now,
    )
    session.add(delivery)
    return delivery


async def claim_due(
    session: AsyncSession, *, now: datetime, limit: int, lease_seconds: float
) -> list[tuple[WebhookDelivery, WebhookSubscription]]:
    """Due pending deliveries of active subscriptions, locked and leased:
    `next_attempt_at` moves past the lease, so a crashed worker's claim is
    picked up again. The caller commits right away."""
    query = (
        select(WebhookDelivery, WebhookSubscription)
        .join(WebhookSubscription, WebhookSubscription.id == WebhookDelivery.subscription_id)
        .where(
            WebhookDelivery.status == "pending",
            WebhookDelivery.next_attempt_at.is_not(None),
            WebhookDelivery.next_attempt_at <= now,
            WebhookSubscription.active.is_(True),
        )
        .order_by(WebhookDelivery.next_attempt_at)
        .limit(limit)
        .with_for_update(of=WebhookDelivery, skip_locked=True)
    )
    claimed = list((await session.execute(query)).all())
    lease_until = now + timedelta(seconds=lease_seconds)
    if claimed:
        await session.execute(
            update(WebhookDelivery)
            .where(WebhookDelivery.id.in_([d.id for d, _ in claimed]))
            .values(next_attempt_at=lease_until)
        )
    return [(d, s) for d, s in claimed]


async def counts_for_sensors(session: AsyncSession) -> dict[str, float]:
    paused = await session.execute(
        select(func.count()).where(
            WebhookSubscription.active.is_(False), WebhookSubscription.paused_reason.is_not(None)
        )
    )
    pending = await session.execute(select(func.count()).where(WebhookDelivery.status == "pending"))
    since = utcnow() - timedelta(hours=24)
    failed = await session.execute(
        select(func.count()).where(
            WebhookDelivery.status == "failed",
            WebhookDelivery.finished_at >= since,
            WebhookDelivery.is_test.is_(False),
        )
    )
    # P105-S35: hand-overs that failed in the last 24 hours (not retried yet).
    handover_failed = await session.execute(
        select(func.count()).where(
            HandoverTransfer.status == "failed", HandoverTransfer.finished_at >= since
        )
    )
    # P105-S36: FVDaten messages not (fully) carried out in the last 24 hours.
    fvdaten_failed = await session.execute(
        select(func.count()).where(
            FvMessage.status.in_(("failed", "rejected", "partial")), FvMessage.received_at >= since
        )
    )
    return {
        "fvdaten_failed_24h": float(fvdaten_failed.scalar_one()),
        "paused": float(paused.scalar_one()),
        "pending": float(pending.scalar_one()),
        "failed_24h": float(failed.scalar_one()),
        "handover_failed_24h": float(handover_failed.scalar_one()),
    }
