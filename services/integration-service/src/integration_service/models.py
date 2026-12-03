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


# --- „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6) -----------


def _target_id() -> str:
    return f"hot_{uuid.uuid4().hex}"


def new_transfer_id() -> str:
    return f"hov_{uuid.uuid4().hex}"


class HandoverTarget(Base):
    """Where users may hand documents over to: a Fachverfahren's HTTP(S)
    endpoint or an exchange folder. Restricted by object type and folder
    subtree, and to roles beyond the capability `integration.handover`."""

    __tablename__ = "handover_target"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=_target_id)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(1000), default="")
    transport: Mapped[str] = mapped_column(String(16))  # http | folder
    url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    # Below `handover_exchange_root`, never absolute and without `..`.
    exchange_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    allowed_object_type_ids: Mapped[list] = mapped_column(JSON, default=list)
    allowed_folder_ids: Mapped[list] = mapped_column(JSON, default=list)
    allowed_roles: Mapped[list] = mapped_column(JSON, default=list)
    # HTTP targets sign like webhooks (Standard Webhooks, a `whsec_` secret).
    secret_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class HandoverTransfer(Base):
    """One hand-over: what a user sent where, with which options, and how
    it went. Kept when the target is deleted (its name stays)."""

    __tablename__ = "handover_transfer"
    __table_args__ = (Index("ix_handover_transfer_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_transfer_id)
    target_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("integration.handover_target.id", ondelete="SET NULL"), nullable=True
    )
    target_name: Mapped[str] = mapped_column(String(200))
    transport: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[str] = mapped_column(String(128), index=True)
    context_kind: Mapped[str] = mapped_column(String(16))  # document | folder | case
    context_id: Mapped[str] = mapped_column(String(128))
    context_name: Mapped[str] = mapped_column(String(512), default="")
    include_original: Mapped[bool] = mapped_column(Boolean, default=True)
    include_pdf: Mapped[bool] = mapped_column(Boolean, default=False)
    include_metadata: Mapped[bool] = mapped_column(Boolean, default=True)
    responsibility_note: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    # pending | sent | acknowledged | failed
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # Documents of a folder or case left out: not readable, or not allowed
    # for the target. Counted, never named.
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    # Files sent per document, and what couldn't be sent (e.g. no PDF yet).
    manifest: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The receiver's reference when it acknowledged the hand-over.
    acknowledgement: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HandoverTransferDocument(Base):
    """Which documents a transfer carried, for each document's history."""

    __tablename__ = "handover_transfer_document"

    transfer_id: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("integration.handover_transfer.id", ondelete="CASCADE"),
        primary_key=True,
    )
    document_id: Mapped[str] = mapped_column(String(128), primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(512), default="")


# --- xdomea FVDaten (P105-S36, ADR 0287 Decision 7) ---------------------------


def _connection_id() -> str:
    return f"fvc_{uuid.uuid4().hex}"


def new_fv_message_id() -> str:
    return f"fvm_{uuid.uuid4().hex}"


class FvConnection(Base):
    """An exchange folder of one Fachverfahren: its messages arrive in
    `<root>/<exchange_path>/eingang/` and are carried out with the rights
    of `principal` (the Fachverfahren's machine client)."""

    __tablename__ = "fvdaten_connection"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=_connection_id)
    name: Mapped[str] = mapped_column(String(200))
    principal: Mapped[str] = mapped_column(String(128))
    exchange_path: Mapped[str] = mapped_column(String(500), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FvMessage(Base):
    """One incoming FVDaten message and how it went."""

    __tablename__ = "fvdaten_message"
    __table_args__ = (
        Index("ix_fvdaten_message_received", "received_at"),
        Index(
            "uq_fvdaten_message_uuid",
            "principal",
            "message_uuid",
            unique=True,
            postgresql_where="message_uuid IS NOT NULL",
        ),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=new_fv_message_id)
    connection_id: Mapped[str | None] = mapped_column(
        String(40),
        ForeignKey("integration.fvdaten_connection.id", ondelete="SET NULL"),
        nullable=True,
    )
    principal: Mapped[str] = mapped_column(String(128), index=True)
    transport: Mapped[str] = mapped_column(String(16))  # http | folder
    file_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    message_uuid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    process_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # processed | partial | rejected | failed
    status: Mapped[str] = mapped_column(String(16))
    general_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    items_total: Mapped[int] = mapped_column(Integer, default=0)
    items_ok: Mapped[int] = mapped_column(Integer, default=0)
    # Per item: number, ok, DMS id, codes, message.
    results: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The answers sent (0629, 0630).
    answers: Mapped[list] = mapped_column(JSON, default=list)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FvObject(Base):
    """Which DMS object a Fachverfahren's own id stands for (0604/0605), so
    a repeated SGOErstellen answers with the object made before."""

    __tablename__ = "fvdaten_object"

    principal: Mapped[str] = mapped_column(String(128), primary_key=True)
    fv_object_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    dms_id: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(16))  # folder | document
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
