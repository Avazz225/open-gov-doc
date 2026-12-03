"""Webhook subscriptions and their deliveries (P105-S33, ADR 0287 Decision 4).

A subscription belongs to an owner principal - a Fachverfahren's service
account (a machine principal, ADR 0287 Decision 1). Every event is checked
against the owner's read permission before it is delivered, so a subscriber
never learns more than it could read through the API itself.

A delivery is one event for one subscription: its id is the `webhook-id` of
every attempt (receivers deduplicate on it), its body is fixed when it is
created so every attempt signs the same bytes. Each attempt is logged."""

import uuid
from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("integration")


def _subscription_id() -> str:
    return f"whsub_{uuid.uuid4().hex}"


def new_delivery_id() -> str:
    # Standard Webhooks' message id format.
    return f"msg_{uuid.uuid4().hex}"


class WebhookSubscription(Base):
    __tablename__ = "webhook_subscription"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=_subscription_id)
    owner_principal: Mapped[str] = mapped_column(String(128), index=True)
    description: Mapped[str] = mapped_column(String(500), default="")
    url: Mapped[str] = mapped_column(String(2000))
    event_types: Mapped[list] = mapped_column(JSON, default=list)
    # Optional scope: only events below this folder, of this object type or
    # of this case.
    scope_folder_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scope_object_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scope_case_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Set when the service paused the subscription itself (repeated failure,
    # 410 Gone); cleared when it is activated again.
    paused_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # AES-GCM (dms_common.secret_box) of the `whsec_...` secret.
    secret_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    previous_secret_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    previous_secret_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Deliveries in a row that ended `failed`; any success resets it.
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WebhookDelivery(Base):
    __tablename__ = "webhook_delivery"
    __table_args__ = (
        # One delivery per event and subscription: a redelivered NATS
        # message doesn't send twice.
        UniqueConstraint("subscription_id", "event_id"),
        Index("ix_webhook_delivery_due", "status", "next_attempt_at"),
        Index("ix_webhook_delivery_log", "subscription_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_delivery_id)
    subscription_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("integration.webhook_subscription.id", ondelete="CASCADE")
    )
    event_id: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(64))
    # The exact JSON body every attempt sends and signs.
    body: Mapped[str] = mapped_column(Text)
    # "pending" | "succeeded" | "failed"
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # A manual redelivery starts the retry schedule anew from here.
    schedule_offset: Mapped[int] = mapped_column(Integer, default=0)
    # A test delivery is tried once, without retries.
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebhookAttempt(Base):
    __tablename__ = "webhook_attempt"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    delivery_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("integration.webhook_delivery.id", ondelete="CASCADE"), index=True
    )
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    # The start of the receiver's answer, for the delivery log.
    response_excerpt: Mapped[str | None] = mapped_column(String(500), nullable=True)
