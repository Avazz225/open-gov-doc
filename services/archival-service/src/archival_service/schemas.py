from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ArchivalTransferOut(BaseModel):
    id: str
    document_id: str
    status: str
    archive_format: str | None
    encrypted: bool
    storage_object_key: str | None
    checksum_sha256: str | None
    error_message: str | None
    attempts: int
    next_retry_at: datetime | None
    locked_at: datetime | None
    copied_at: datetime | None
    verified_at: datetime | None
    released_at: datetime | None
    dehydrated_at: datetime | None
    rehydrated_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ReleasedItemOut(BaseModel):
    """Aussonderungs-Zugriffsbereich (2.5/5.6, P15-S5) - hydratisierte Sicht
    auf `released`-Transfers, siehe `browse.build_released_items`."""

    transfer_id: str
    kind: Literal["document", "case"]
    subject_id: str
    title: str
    identifier: str | None
    released_at: datetime | None
    purge_at: datetime | None


class XdomeaImportResultOut(BaseModel):
    """Result of `POST /xdomea/import` (14.2, Post-Roadmap Phase 31 Session
    13b, ADR 0128; `skipped_document_count` added Post-Roadmap Phase 34
    Session 4, ADR 0142; `skipped_schriftstueck_count` added Post-Roadmap
    Phase 42 Session 1)."""

    # P105-S15: the Abgabe record holding the 0403/0402 for the sender.
    abgabe_id: str | None = None

    case_id: str | None
    case_created: bool
    vorgang_betreff: str | None
    document_ids: list[str]
    skipped_document_count: int = 0
    skipped_schriftstueck_count: int = 0


class XJustizImportResultOut(BaseModel):
    """Result of `POST /xjustiz/import` (14.2, Post-Roadmap Phase 34
    Session 1, ADR 0139) - the XJustiz counterpart to `XdomeaImportResultOut`,
    `akte_anzeigename` instead of `vorgang_betreff` (XJustiz's own Akte
    concept, not XDOMEA's Vorgang)."""

    case_id: str | None
    case_created: bool
    akte_anzeigename: str | None
    document_ids: list[str]


class CaseArchivalTransferOut(BaseModel):
    id: str
    case_id: str
    status: str
    encrypted: bool
    storage_object_key: str | None
    checksum_sha256: str | None
    error_message: str | None
    attempts: int
    next_retry_at: datetime | None
    locked_at: datetime | None
    packaged_at: datetime | None
    verified_at: datetime | None
    released_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CaseDestructionOut(BaseModel):
    """P89-S2: one run of the case destruction pipeline."""

    id: str
    case_id: str
    status: str
    vorgangsnummer: str | None
    mode: str | None
    document_reference_count: int | None
    error_message: str | None
    attempts: int
    next_retry_at: datetime | None
    destroyed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- Evidence-preserving storage, TR-ESOR (P104-S1, ADR 0279) -----------------------


class PreservationConfigOut(BaseModel):
    """The middleware connection without its secret: the client key is
    write-only, `has_client_key` says whether one is stored."""

    enabled: bool
    endpoint_url: str | None
    profile: str | None
    client_id: str
    timeout_seconds: int
    verify_tls: bool
    ca_cert_pem: str | None
    client_cert_pem: str | None
    has_client_key: bool
    max_inline_bytes: int
    default_retention_years: int
    include_pdfa: bool
    evidence_check_days: int = 90
    last_test_at: datetime | None
    last_test_ok: bool | None
    last_test_message: str | None
    updated_at: datetime | None
    updated_by: str | None


class PreservationConfigIn(BaseModel):
    """Every field optional: what is left out stays as it is. The client key
    is replaced when given and removed with `clear_client_key`."""

    enabled: bool | None = None
    endpoint_url: str | None = Field(default=None, max_length=1024)
    profile: str | None = Field(default=None, max_length=512)
    client_id: str | None = Field(default=None, min_length=1, max_length=256)
    timeout_seconds: int | None = Field(default=None, ge=5, le=3600)
    verify_tls: bool | None = None
    ca_cert_pem: str | None = Field(default=None, max_length=65536)
    client_cert_pem: str | None = Field(default=None, max_length=65536)
    client_key_pem: str | None = Field(default=None, max_length=65536)
    clear_client_key: bool = False
    max_inline_bytes: int | None = Field(default=None, ge=1024, le=2 * 1024 * 1024 * 1024)
    default_retention_years: int | None = Field(default=None, ge=1, le=500)
    include_pdfa: bool | None = None
    evidence_check_days: int | None = Field(default=None, ge=1, le=3650)


class PreservationProfileOut(BaseModel):
    identifier: str
    operations: list[str]
    preservation_goals: list[str]
    evidence_formats: list[str]


class PreservationTestOut(BaseModel):
    ok: bool
    message: str
    profiles: list[PreservationProfileOut]


class PreservationSubmitIn(BaseModel):
    # Empty = the document's current version.
    version_number: int | None = Field(default=None, ge=1)


class PreservationRecordOut(BaseModel):
    id: str
    document_id: str
    version_number: int
    state: str
    aoid: str | None
    middleware_version_id: str | None
    package_sha256: str | None
    package_bytes: int | None
    file_sha256: str | None
    with_pdfa: bool
    trigger: str
    submitted_by: str
    error_message: str | None
    retryable: bool | None
    attempts: int
    submitted_at: datetime | None
    last_evidence_at: datetime | None
    last_verified_at: datetime | None
    last_verify_ok: bool | None
    next_retry_at: datetime | None = None
    credentials_summary: str | None = None
    evidence_due_at: datetime | None = None
    evidence_message: str | None = None
    delete_requested_at: datetime | None = None
    delete_reason: str | None = None
    deleted_at: datetime | None = None
    deletion_result: str | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class PreservationEvidenceOut(BaseModel):
    """One evidence record of a preserved version (P104-S3); the bytes are
    downloaded separately."""

    id: str
    version_id: str | None
    format: str
    sha256: str
    fetched_at: datetime
    verified_at: datetime | None
    verify_ok: bool | None
    verify_message: str | None

    model_config = {"from_attributes": True}


class PreservationRestoreOut(BaseModel):
    document_id: str
    version_number: int
    restored_bytes: int
    sha256: str
    rehydrated: bool
