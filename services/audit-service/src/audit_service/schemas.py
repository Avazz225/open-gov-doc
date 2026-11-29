from datetime import datetime

from pydantic import BaseModel


class AuditEventOut(BaseModel):
    id: int
    event_id: str
    event_type: str
    occurred_at: datetime
    service_name: str
    subject: str | None
    payload: dict
    actor: str | None
    on_behalf_of: str | None
    recorded_at: datetime
    prev_hash: str
    hash: str
    # P101-S3b (ADR 0274): from a restored, archived month.
    archived: bool = False

    model_config = {"from_attributes": True}


class ChainVerificationOut(BaseModel):
    ok: bool
    checked: int
    broken_at_id: int | None
    # P101-S3a: the id after which this run started (archive anchor or the
    # last checkpoint), and why it stopped.
    from_id: int = 0
    error: str | None = None
