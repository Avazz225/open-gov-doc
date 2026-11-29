from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("audit")


class AuditEvent(Base):
    """An immutable, hash-chained audit entry (concept 5.3).

    ``hash`` = sha256(``prev_hash`` + canonical JSON of the remaining
    fields) - any subsequent modification of an entry breaks the chain
    from that point on, which ``verify_chain`` detects (tamper-resistance
    even under direct DB access, see 5.3).
    """

    __tablename__ = "audit_event"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String(255), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    service_name: Mapped[str] = mapped_column(String(128))
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    # Acting person (first-class instead of an ad-hoc payload convention,
    # since P7-S2) - see AuditMeta.actor_field_cutover_id for the cutover
    # versioning that prevents this new field from breaking the existing
    # hash chain for already-existing rows.
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Delegation during absence (4.4a, since P14-S11) - see
    # AuditMeta.on_behalf_of_field_cutover_id for the same cutover
    # versioning as the actor field above (P7-S2), for the identical
    # reason.
    on_behalf_of: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class AuditMeta(Base):
    """Singleton configuration row (``id=1``, the same pattern as
    ``KennzeichenConfig``/``RetentionConfig`` in other services) - holds the
    cutover point for the ``actor`` field introduced in P7-S2: rows with
    ``id <= actor_field_cutover_id`` were hashed BEFORE the field was
    introduced and must continue to be treated without ``actor`` in the
    canonical JSON when recomputing (``verify_chain``), otherwise the hash
    chain breaks retroactively for the entire old history.
    ``on_behalf_of_field_cutover_id`` (since P14-S11) is the same versioning
    for the new ``on_behalf_of`` field (4.4a) - an independent cutover
    value, since both fields were introduced at different points in time."""

    __tablename__ = "audit_meta"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_field_cutover_id: Mapped[int] = mapped_column()
    on_behalf_of_field_cutover_id: Mapped[int] = mapped_column(default=0)


class AuditSegment(Base):
    """An archived run of chain entries (P101-S3a, ADR 0274 Decision 2).
    `status`: `stored` (written, read back, timestamped) -> `offloaded`
    (its rows left the live table, pinned ones excepted). The newest
    segment's `last_hash` is the anchor the live table continues from."""

    __tablename__ = "audit_segment"

    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[str] = mapped_column(String(7))
    first_id: Mapped[int] = mapped_column(Integer)
    last_id: Mapped[int] = mapped_column(Integer, index=True)
    count: Mapped[int] = mapped_column(Integer)
    pinned_count: Mapped[int] = mapped_column(Integer, default=0)
    first_prev_hash: Mapped[str] = mapped_column(String(64))
    last_hash: Mapped[str] = mapped_column(String(64))
    file_key: Mapped[str] = mapped_column(String(512))
    file_sha256: Mapped[str] = mapped_column(String(64))
    file_size: Mapped[int] = mapped_column(Integer)
    manifest_key: Mapped[str] = mapped_column(String(512))
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    previous_manifest_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timestamp_token: Mapped[str] = mapped_column(Text)
    timestamp_gen_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    offloaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # P101-S3b: a redacted version replaces the segment once events in it
    # expired; the next segment's manifest still names version 1's hash.
    version: Mapped[int] = mapped_column(Integer, default=1)
    original_manifest_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    redacted_count: Mapped[int] = mapped_column(Integer, default=0)
    keys_indexed: Mapped[bool] = mapped_column(Boolean, default=False)


class AuditVerifyState(Base):
    """Where the incremental live verification stopped (`id=1`): the next
    run continues after `checkpoint_id` from `checkpoint_hash`."""

    __tablename__ = "audit_verify_state"

    id: Mapped[int] = mapped_column(primary_key=True)
    checkpoint_id: Mapped[int] = mapped_column(Integer, default=0)
    checkpoint_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    broken_at_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)


class AuditVerifyRun(Base):
    """A full verification (segments + live), run in the background."""

    __tablename__ = "audit_verify_run"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    scope: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))  # running | done | failed
    actor: Mapped[str] = mapped_column(String(255))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AuditSegmentKey(Base):
    """Which actors, subjects and event types a segment holds (P101-S3b,
    ADR 0274 Decision 5): one row per distinct value, not per event."""

    __tablename__ = "audit_segment_key"

    segment_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), primary_key=True, index=True)


class AuditRetentionConfig(Base):
    """An installation's retention periods and own event-type assignments
    (`id=1`); absent means the defaults of `retention.py`."""

    __tablename__ = "audit_retention_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    periods: Mapped[dict] = mapped_column(JSON, default=dict)
    rules: Mapped[list] = mapped_column(JSON, default=list)
    updated_by: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditRestore(Base):
    """An archived month brought back for the readers, for a limited time."""

    __tablename__ = "audit_restore"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    status: Mapped[str] = mapped_column(String(16))  # running | active | failed | ended
    requested_by: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(1000), nullable=True)


class AuditEventRestored(Base):
    """Events of a restored month, checked against their segment on load.
    Same columns as `audit_event`; readers see them with `archived=true`."""

    __tablename__ = "audit_event_restored"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restore_id: Mapped[str] = mapped_column(String(36), index=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(255), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    service_name: Mapped[str] = mapped_column(String(128))
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    on_behalf_of: Mapped[str | None] = mapped_column(String(255), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))
