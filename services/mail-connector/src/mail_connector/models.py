from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("mail_connector")


class InboundMessage(Base):
    """A message retrieved via the inbound mail path, not yet (or already)
    assigned (2.5/10.3). `source_uid` is the backend's own stable identifier
    (POP3 UIDL) - basis for the idempotency check, so that the same poll
    tick doesn't create an already-processed message twice. Since
    Post-Roadmap Phase 31 Session 12a, `source_uid` is only unique WITHIN a
    mailbox (`mailbox_id`, a `settings.MailboxConfig.id`, no FK enforcement
    across the config/DB boundary) - two different mailboxes could plausibly
    reuse the same backend-native UID, they are different mail accounts."""

    __tablename__ = "inbound_message"
    __table_args__ = (
        UniqueConstraint("mailbox_id", "source_uid", name="uq_inbound_message_mailbox_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    mailbox_id: Mapped[str] = mapped_column(String(128), index=True)
    source_uid: Mapped[str] = mapped_column(String(255))
    from_address: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(998))
    body_text: Mapped[str] = mapped_column(String)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # "unassigned" (no/ambiguous match) | "proposed_match" (exactly one
    # reference number/case number match, awaiting confirmation) |
    # "confirmed" (assigned, document(s) created) | "rejected" (discarded by
    # the mail room, e.g. spam).
    status: Mapped[str] = mapped_column(String(16), default="unassigned")
    match_type: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )  # "kennzeichen"|"vorgangsnummer"
    match_value: Mapped[str | None] = mapped_column(String(64), nullable=True)
    proposed_target_type: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )  # "document"|"case"
    proposed_target_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # All candidate tokens found in the subject/body (even with 0/N matches)
    # - transparency for manual assignment by the mail room, see
    # matching.py.
    match_candidates: Mapped[list] = mapped_column(JSON, default=list)
    confirmed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)


class InboundAttachment(Base):
    """An attachment of an `InboundMessage` (2.5/10.3) - already goes through
    the mandatory virus scan upon arrival (see `virus_scan_client.py`); a
    clean attachment is stored under `storage_object_key` until assignment,
    an infected one ends up exclusively in the already-existing quarantine
    (P15-S2) - no duplicate storage."""

    __tablename__ = "inbound_attachment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mail_connector.inbound_message.id"), index=True
    )
    filename: Mapped[str] = mapped_column(String(512))
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    scan_id: Mapped[str] = mapped_column(String(36))
    scan_status: Mapped[str] = mapped_column(String(16))  # "clean" | "infected"
    # Only set when scan_status="clean" - temporary storage until
    # assignment, then deleted (see repository/main.py confirm/assign).
    storage_object_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    resulting_document_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class MailRoutingLogEntry(Base):
    """One hop of an inbound message's routing history between mailboxes
    (14.2, Post-Roadmap Phase 31 Session 12b) - the "Postbuch" foundation
    P31-S12c's searchable cross-message log view will read from. Pure
    append-only audit trail, no soft-delete (a routing hop, once it
    happened, is permanent history - unlike e.g. `FolderDocumentReference`'s
    removable references, there is nothing to "undo" here, only further
    hops). `InboundMessage.mailbox_id` always reflects the CURRENT
    location; this table accumulates every past hop."""

    __tablename__ = "mail_routing_log_entry"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("mail_connector.inbound_message.id"), index=True
    )
    from_mailbox_id: Mapped[str] = mapped_column(String(128))
    to_mailbox_id: Mapped[str] = mapped_column(String(128))
    routed_by: Mapped[str] = mapped_column(String(128))
    routed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)


class OutboundMessage(Base):
    """Outbound mail (2.5) - every external correspondence sent via
    `POST /outbound`, auditable with an optional reference to the
    triggering document/circulation folder."""

    __tablename__ = "outbound_message"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    to_address: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(998))
    body: Mapped[str] = mapped_column(String)
    related_document_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    related_case_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sent_by: Mapped[str] = mapped_column(String(128))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # "sent" | "failed"
    # P103-S1: the Microsoft 365 mailbox it was sent from; None = the SMTP
    # server, as before.
    from_mailbox_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    from_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)


class Mailbox(Base):
    """A configured inbound mailbox (P88-S4a, ADR 0244) - before, the list
    came from `DMS_MAILBOXES` and changed only with a restart. One protocol
    per mailbox, so the protocol-specific `pop3_*`/`imap_*` settings of
    `settings.MailboxConfig` collapse into one host/port/username/password
    block here. The password is stored encrypted (`crypto`), never
    returned by the API (`has_password` only).

    `enabled=False` stops polling but keeps the mailbox as a name and a
    routing target for messages already stored under it - a mailbox with
    messages can't be deleted, only disabled."""

    __tablename__ = "mailbox"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(16), default="central")
    owning_group_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    inbound_protocol: Mapped[str] = mapped_column(String(8), default="pop3")
    # POP3/IMAP only; empty for a Microsoft 365 mailbox (P103-S1).
    host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    use_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    imap_mailbox: Mapped[str] = mapped_column(String(255), default="INBOX")
    # Microsoft 365 through Graph (P103-S1, ADR 0161); the client secret is
    # `password_encrypted`. Delta link and start time are sync state.
    graph_tenant_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graph_client_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graph_mailbox: Mapped[str | None] = mapped_column(String(320), nullable=True)
    graph_delta_link: Mapped[str | None] = mapped_column(Text, nullable=True)
    graph_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class MailboxAdoption(Base):
    """Single row recording that `DMS_MAILBOXES` was adopted into the
    `mailbox` table (P88-S4a). Without it, an installation whose admin
    deleted every mailbox would get the env list back on the next start."""

    __tablename__ = "mailbox_adoption"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    adopted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    adopted_ids: Mapped[list] = mapped_column(JSON, default=list)
