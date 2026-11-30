from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class InboundAttachmentOut(BaseModel):
    id: int
    filename: str
    content_type: str | None
    size_bytes: int
    scan_status: Literal["clean", "infected"]
    scan_id: str
    resulting_document_id: str | None

    model_config = {"from_attributes": True}


class MailboxOut(BaseModel):
    """Read-only reflection of a configured `settings.MailboxConfig` (14.2,
    Post-Roadmap Phase 31 Session 12a) - deliberately excludes every
    credential field (host/port/username/password), only what's needed to
    render a mailbox selector/label in the frontend."""

    id: str
    name: str
    kind: Literal["central", "departmental"]
    owning_group_id: str | None
    # P88-S4a: a disabled mailbox isn't polled but stays a name and a
    # routing target for its stored messages.
    enabled: bool = True
    # P103-S1: a Microsoft 365 mailbox can be the sender of an outbound mail;
    # its address is shown in the choice.
    inbound_protocol: Literal["pop3", "imap", "graph"] = "pop3"
    sender_address: str | None = None


class MailboxConfigIn(BaseModel):
    """A mailbox as the admin API writes it (P88-S4a, ADR 0244). `password`
    is write-only: omitted or empty keeps the stored secret, so the admin
    page never needs to know it. `port` defaults by protocol and TLS."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    name: str = Field(min_length=1, max_length=256)
    kind: Literal["central", "departmental"] = "central"
    owning_group_id: str | None = None
    inbound_protocol: Literal["pop3", "imap", "graph"] = "pop3"
    # POP3/IMAP: server, port, user. Microsoft 365 (P103-S1): the graph_*
    # fields instead, and `password` is the app's client secret.
    host: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = None
    password: str | None = None
    use_tls: bool = True
    imap_mailbox: str = "INBOX"
    graph_tenant_id: str | None = None
    graph_client_id: str | None = None
    graph_mailbox: str | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def _protocol_fields(self) -> "MailboxConfigIn":
        if self.inbound_protocol == "graph":
            missing = [
                label
                for label, value in (
                    ("Tenant-ID", self.graph_tenant_id),
                    ("Client-ID", self.graph_client_id),
                    ("Postfachadresse", self.graph_mailbox),
                )
                if not (value or "").strip()
            ]
            if missing:
                raise ValueError(f"Für Microsoft 365 fehlt: {', '.join(missing)}")
            if "@" not in (self.graph_mailbox or ""):
                raise ValueError("Die Postfachadresse muss eine E-Mail-Adresse sein")
        elif not (self.host or "").strip() or not (self.username or "").strip():
            raise ValueError("Server und Benutzername sind für POP3/IMAP erforderlich")
        return self

    def effective_port(self) -> int | None:
        if self.inbound_protocol == "graph":
            return None
        if self.port is not None:
            return self.port
        if self.inbound_protocol == "pop3":
            return 995 if self.use_tls else 110
        return 993 if self.use_tls else 143


class MailboxConfigOut(BaseModel):
    """What the admin page sees: everything but the password, plus whether
    one is stored and the last poll result of this replica."""

    id: str
    name: str
    kind: Literal["central", "departmental"]
    owning_group_id: str | None
    inbound_protocol: Literal["pop3", "imap", "graph"]
    host: str | None
    port: int | None
    username: str | None
    graph_tenant_id: str | None = None
    graph_client_id: str | None = None
    graph_mailbox: str | None = None
    # Microsoft 365: before the first sync, the setup time (mail received
    # from then on is fetched); after it, the last completed sync.
    graph_since: datetime | None = None
    # Microsoft 365: whether a delta sync is established (P103-S1).
    graph_synced: bool = False
    has_password: bool
    use_tls: bool
    imap_mailbox: str
    enabled: bool
    message_count: int
    updated_at: datetime
    updated_by: str | None
    last_poll_at: datetime | None = None
    last_poll_ok: bool | None = None
    last_poll_error: str | None = None


class MailboxTestIn(MailboxConfigIn):
    """A connection test of a draft; `password` omitted uses the stored one
    of the mailbox with the same id."""


class MailboxTestResult(BaseModel):
    ok: bool
    error: str | None = None


class MailRoutingLogEntryOut(BaseModel):
    id: int
    from_mailbox_id: str
    to_mailbox_id: str
    routed_by: str
    routed_at: datetime
    reason: str | None

    model_config = {"from_attributes": True}


class MailRoutingLogEntryWithMessageOut(BaseModel):
    """One row of the searchable, standalone "Postbuch" register (14.2,
    Post-Roadmap Phase 31 Session 12c) - a `MailRoutingLogEntryOut` plus
    just enough of its message's own context (subject/sender/current
    mailbox/status) to be useful without a second round trip to
    `GET /inbound/{id}`."""

    id: int
    message_id: str
    from_mailbox_id: str
    to_mailbox_id: str
    routed_by: str
    routed_at: datetime
    reason: str | None
    message_subject: str
    message_from_address: str
    message_current_mailbox_id: str
    message_status: Literal["unassigned", "proposed_match", "confirmed", "rejected"]


class InboundMessageOut(BaseModel):
    id: str
    mailbox_id: str
    from_address: str
    subject: str
    body_text: str
    received_at: datetime
    status: Literal["unassigned", "proposed_match", "confirmed", "rejected"]
    match_type: Literal["kennzeichen", "vorgangsnummer"] | None
    match_value: str | None
    proposed_target_type: Literal["document", "case"] | None
    proposed_target_id: str | None
    match_candidates: list[str]
    confirmed_by: str | None
    confirmed_at: datetime | None
    rejected_reason: str | None
    attachments: list[InboundAttachmentOut] = []
    # Routing history (14.2, Post-Roadmap Phase 31 Session 12b) - every hop
    # this message has been routed through, oldest first. Embedded the same
    # way `attachments` already is - the standalone, cross-message
    # searchable log view is P31-S12c, not this session.
    routing_log: list[MailRoutingLogEntryOut] = []

    model_config = {"from_attributes": True}


class RouteMessageRequest(BaseModel):
    target_mailbox_id: str
    reason: str | None = None


class ConfirmMatchRequest(BaseModel):
    title: str
    folder_id: str | None = None


class AssignRequest(BaseModel):
    title: str
    folder_id: str
    case_id: str | None = None


class RejectRequest(BaseModel):
    reason: str | None = None


class OutboundMessageCreate(BaseModel):
    to_address: str
    subject: str
    body: str
    related_document_id: str | None = None
    related_case_id: str | None = None
    # P103-S1: send through this Microsoft 365 mailbox, from its address;
    # None = the service's SMTP server, as before.
    from_mailbox_id: str | None = None


class OutboundMessageOut(BaseModel):
    id: str
    to_address: str
    subject: str
    body: str
    related_document_id: str | None
    related_case_id: str | None
    sent_by: str
    sent_at: datetime
    status: Literal["sent", "failed"]
    error_message: str | None
    from_mailbox_id: str | None = None
    from_address: str | None = None

    model_config = {"from_attributes": True}
