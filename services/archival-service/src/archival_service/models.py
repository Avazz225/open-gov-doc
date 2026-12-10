import uuid
from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("archival")


class ArchivalTransfer(Base):
    """Resumable Zustandsmaschine fuer die Aussonderung eines einzelnen
    Dokuments (5.6): `pending -> locked -> copied -> verified -> released
    -> dehydrated` (+ `failed_permanent`). Jede Phase wird einzeln
    committet, bevor der naechste Schritt beginnt - gleiches Poll-Loop-Idiom
    wie document-service's `_retention_poll_loop`/workflow-service's
    `_sla_poll_loop` (kein echter BPMN-Prozess, siehe
    docs/services/archival-service.md). Ein Absturz mitten im Ablauf wird
    beim naechsten Tick am persistierten `status` fortgesetzt, nicht neu
    gestartet. Seit Post-Roadmap Phase 20 Session 2 (ADR 0078, `libs/
    dms-retry`): ein technischer Fehlschlag in einer Phase setzt NICHT mehr
    sofort `status="failed"` (das entfernte den Transfer dauerhaft aus dem
    aktiven Satz, ohne jede Wiederholung) - stattdessen bleibt `status` in
    seiner aktuellen Phase stehen, `attempts`/`next_retry_at` steuern per
    Full-Jitter-Backoff, wann der naechste Versuch faellig ist. Erst nach
    Erschoepfen von `max_archival_attempts` wechselt `status` auf das neue,
    echte Terminalstatus `failed_permanent`."""

    __tablename__ = "archival_transfer"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    archive_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    # P107-S4 (ADR 0291): the key the copy names; null for copies from
    # before (the former single key, `legacy`).
    encryption_key_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_object_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    copied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dehydrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rehydrated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CaseArchivalTransfer(Base):
    """Resumable Zustandsmaschine fuer die XDOMEA-Aussonderung einer
    geschlossenen Umlaufmappe (5.6, seit P7-S3b): `pending -> locked ->
    packaged -> verified -> released` (+ `failed_permanent`) - kein
    `dehydrated`-Status wie bei `ArchivalTransfer`, da ein Case keinen
    eigenen Live-Inhalt besitzt, der entfernt werden koennte (nur
    Referenzen auf Dokumente mit eigenem, unabhaengigem Lebenszyklus).
    Gleiches Poll-Loop-/Retry-Idiom wie `ArchivalTransfer` oben, siehe
    docs/services/archival-service.md und Post-Roadmap Phase 20 Session 2
    (ADR 0078)."""

    __tablename__ = "case_archival_transfer"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_id: Mapped[str] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    encrypted: Mapped[bool] = mapped_column(Boolean, default=False)
    encryption_key_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_object_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    packaged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CaseDestruction(Base):
    """Destruction of one case after its retention (P89-S2, ADR 0235): the
    pipeline polls case-service's `GET /cases/due-for-destruction` and calls
    `POST /cases/{id}/destroy`. case-service does the destruction and writes
    the deletion-register entry; this row is the pipeline's own record, so an
    admin sees what is waiting, blocked or done.

    `pending -> destroyed`, with two side states:
    - `blocked`: case-service refused because a referenced document is under
      active records quarantine (block, don't cascade). Not a failure - it
      is retried every tick without using up attempts, until the quarantine
      is lifted.
    - `cancelled`: the case is no longer due (its retention was extended or
      it is no longer archived). Terminal; it is rediscovered if it becomes
      due again.
    A technical failure (case-service unreachable, `503` from an unanswerable
    quarantine check) keeps `pending` and backs off like the transfers
    (ADR 0078) until `failed_permanent`."""

    __tablename__ = "case_destruction"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_id: Mapped[str] = mapped_column(String(128), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    vorgangsnummer: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # From case-service's answer: "tombstone" | "deleted"
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    document_reference_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    destroyed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PreservationConfig(Base):
    """The connection to a TR-ESOR middleware (P104-S1, ADR 0279): one row,
    edited in the admin settings. The client key is stored encrypted with
    the archive key store's key (AES-256-GCM, `crypto.py`) and never read
    back through the API; the certificates are public and stored as PEM."""

    __tablename__ = "preservation_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    endpoint_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # The S.4 profile to name in requests (`Profile` attribute); empty = none.
    profile: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # This installation as the middleware knows it (`submissionInfo/clientID`).
    client_id: Mapped[str] = mapped_column(String(256), default="og-doc")
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    verify_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    ca_cert_pem: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_cert_pem: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_key_encrypted: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    # Larger versions need the logical XAIP (LXAIP), a later step.
    max_inline_bytes: Mapped[int] = mapped_column(BigInteger, default=100 * 1024 * 1024)
    # `retentionPeriod` for a document without its own retention date.
    default_retention_years: Mapped[int] = mapped_column(Integer, default=30)
    include_pdfa: Mapped[bool] = mapped_column(Boolean, default=True)
    # How often evidence records are fetched and checked again (P104-S3):
    # a middleware renews them before algorithms weaken, and a check proves
    # the archived copy is still intact.
    evidence_check_days: Mapped[int] = mapped_column(Integer, default=90)

    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_test_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(256), nullable=True)


class PreservationRecord(Base):
    """One document version handed to the TR-ESOR middleware (P104-S1,
    ADR 0279, decision 3).

    `pending -> submitted -> preserved`, plus `failed`, `deleted` and
    `cancelled` (P104-S2: the document was removed before the version was
    ever sent):
    - `submitted`: the middleware accepted the XAIP and returned the AOID;
    - `preserved`: its evidence record was fetched and verified (P104-S3);
    - `failed`: the last attempt failed; `retryable` says whether trying
      again can help (P104-S2 retries automatically with ADR 0078's backoff);
    - `deleted`: the middleware deleted it after the retention (P104-S2).
    `package_sha256` is the hash of the XAIP as sent, `file_sha256` that of
    the version's file inside it."""

    __tablename__ = "preservation_record"
    __table_args__ = (UniqueConstraint("document_id", "version_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    document_id: Mapped[str] = mapped_column(String(128), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16), default="pending")
    aoid: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    middleware_version_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    package_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    package_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    with_pdfa: Mapped[bool] = mapped_column(Boolean, default=False)
    trigger: Mapped[str] = mapped_column(String(32), default="manual")
    submitted_by: Mapped[str] = mapped_column(String(256))
    error_message: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    retryable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_evidence_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_verify_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Deletion in the middleware (P104-S2): requested when OG Doc removes the
    # document for good, sent by the preservation tick.
    delete_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delete_reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    delete_requestor: Mapped[str | None] = mapped_column(String(256), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deletion_result: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # What went into the credentials section: "signatures=1, reports=2".
    credentials_summary: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # Evidence (P104-S3): when the next fetch and check is due, and what the
    # last one said ("noch kein Beweisnachweis", "Prüfsumme weicht ab", ...).
    evidence_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    evidence_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PreservationEvidence(Base):
    """An evidence record the TR-ESOR middleware returned for one preserved
    version (P104-S3, ADR 0279), with the result of checking it.

    Kept in this table rather than in storage-service: evidence records are
    a few kilobytes, belong to exactly one `PreservationRecord`, and go with
    it - a renewed record (different bytes) is a new row, so the history of
    renewals stays visible; fetching the same bytes again only updates the
    check. Removed when the middleware deletes the archive object."""

    __tablename__ = "preservation_evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    record_id: Mapped[str] = mapped_column(String(36), index=True)
    document_id: Mapped[str] = mapped_column(String(128), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    aoid: Mapped[str] = mapped_column(String(256))
    version_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # "asn1" (RFC 4998) | "xml" (RFC 6283)
    format: Mapped[str] = mapped_column(String(8))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verify_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    verify_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # The middleware's `dss:OptionalOutputs` (verification report), if any.
    verify_report: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


# --- Aussonderung to the competent archive (P105-S14, ADR 0285) -------------


class AussonderungConfig(Base):
    """The competent archive and the procedure (one row, `id=1`). Without an
    enabled row nothing changes: retention expiry deletes as before."""

    __tablename__ = "aussonderung_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    archive_name: Mapped[str] = mapped_column(String(256), default="")
    archive_short_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sender_name: Mapped[str] = mapped_column(String(256), default="")
    sender_short_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # "4.0.0" | "3.1.0"
    version: Mapped[str] = mapped_column(String(8), default="4.0.0")
    # "full" (0501 → 0502 → 0503 → 0506) | "simplified" (0503 → 0506)
    procedure: Mapped[str] = mapped_column(String(16), default="full")
    # "manual" | "exchange" (the watched folder, DMS_XDOMEA_EXCHANGE_DIR)
    transport: Mapped[str] = mapped_column(String(16), default="manual")
    # Offer everything due every N days; None = on demand only.
    schedule_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class Aussonderung(Base):
    """One run: an offer batch and what follows. `id` is the xdomea
    `ProzessID` every message of the run carries.

    `state`: created → offered → offer_received → evaluated → transferred →
    transfer_received → imported → closed (full procedure; the simplified
    one starts at transferred), or cancelled."""

    __tablename__ = "aussonderung"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    state: Mapped[str] = mapped_column(String(24), default="created")
    procedure: Mapped[str] = mapped_column(String(16))
    version: Mapped[str] = mapped_column(String(8))
    archive_name: Mapped[str] = mapped_column(String(256))
    offer_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    evaluation_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    transfer_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    import_message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AussonderungItem(Base):
    """One offered object: an Akte (folder with its subtree), a single
    document, or a circulation folder (case).

    `state`: offered → to_transfer (A) | to_destroy (V) | undecided (B or not
    evaluated) → transferred → imported | import_failed → deleted; or
    released (hold lifted, back to the retention loop)."""

    __tablename__ = "aussonderung_item"
    __table_args__ = (UniqueConstraint("run_id", "kind", "object_id", name="uq_aussonderung_item"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # folder | document | case
    object_id: Mapped[str] = mapped_column(String(128), index=True)
    xdomea_uuid: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(512), default="")
    kennzeichen: Mapped[str | None] = mapped_column(String(256), nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="offered")
    evaluation: Mapped[str | None] = mapped_column(String(1), nullable=True)
    archivkennung: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # Everything the item holds (an Akte's folders and documents).
    folder_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    document_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AussonderungMessage(Base):
    """Every xdomea message of the Aussonderung, sent or received, with its
    file in the work directory. An incoming message no run fits is kept with
    `run_id` None and `status` "unmatched"."""

    __tablename__ = "aussonderung_message"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(4))
    direction: Mapped[str] = mapped_column(String(3))  # out | in
    version: Mapped[str] = mapped_column(String(8))
    # The xdomea message id (4.0.0's nachrichtenUUID; ours for 3.1.0).
    message_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True)
    filename: Mapped[str] = mapped_column(String(256))
    path: Mapped[str] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(16), default="ok")  # ok | unmatched | refused
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # P105-S15: a message of an Abgabe (0401-0403) instead of a run.
    abgabe_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)


class Abgabe(Base):
    """An Abgabe (0401) to or from another authority, and its confirmations
    (P105-S15, ADR 0285 Decision 5).

    - `direction="out"`: OG Doc exported it. `state`: sent → received (0403)
      → imported | import_failed (0402). Nothing is deleted on a 0402.
    - `direction="in"`: OG Doc imported it and confirmed it at once (0403 and
      0402 built, `state` "confirmed")."""

    __tablename__ = "abgabe"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    direction: Mapped[str] = mapped_column(String(3))
    process_id: Mapped[str] = mapped_column(String(36), index=True)
    message_uuid: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    version: Mapped[str] = mapped_column(String(8))
    object_kind: Mapped[str] = mapped_column(String(16))  # document | case | package
    object_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    partner: Mapped[str] = mapped_column(String(256), default="")
    state: Mapped[str] = mapped_column(String(16))
    outcomes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
