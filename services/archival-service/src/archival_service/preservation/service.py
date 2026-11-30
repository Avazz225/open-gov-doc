"""Evidence-preserving storage, the OG Doc side (P104-S1, ADR 0279).

- the connection settings (`PreservationConfig`), with the client key
  encrypted by the archive key store;
- building a document version's XAIP from document-, rendering- and
  object-type-service;
- handing it to the middleware and keeping a `PreservationRecord`.

The poll loop, object-type triggers, new versions as DXAIP and deletion
follow in P104-S2; evidence and retrieval in P104-S3."""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, date, datetime

import httpx
from lxml import etree
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service import crypto
from archival_service.keystore import KeyNotFoundError, KeyStore
from archival_service.models import PreservationConfig, PreservationRecord
from archival_service.preservation import schema, xaip
from archival_service.preservation.backend import PreservationBackend, PreservationError
from archival_service.preservation.s4 import TrEsorS4Backend, build_ssl_context

logger = logging.getLogger(__name__)

# The key store's key id for the client key; `EnvKeyStore` has one key.
KEY_ID = "preservation"
_CONFIG_ID = 1


class NotConfiguredError(Exception):
    """Preservation is off or the connection is incomplete."""


class PackageTooLargeError(Exception):
    pass


class AlreadySubmittedError(Exception):
    def __init__(self, record: PreservationRecord):
        super().__init__(
            f"Version {record.version_number} ist bereits übergeben (Zustand {record.state})"
        )
        self.record = record


# --- settings ---------------------------------------------------------------------------


async def get_config(session: AsyncSession) -> PreservationConfig:
    config = await session.get(PreservationConfig, _CONFIG_ID)
    if config is None:
        config = PreservationConfig(id=_CONFIG_ID)
        session.add(config)
        await session.flush()
    return config


def config_out(config: PreservationConfig) -> dict:
    return {
        "enabled": config.enabled,
        "endpoint_url": config.endpoint_url,
        "profile": config.profile,
        "client_id": config.client_id,
        "timeout_seconds": config.timeout_seconds,
        "verify_tls": config.verify_tls,
        "ca_cert_pem": config.ca_cert_pem,
        "client_cert_pem": config.client_cert_pem,
        "has_client_key": config.client_key_encrypted is not None,
        "max_inline_bytes": config.max_inline_bytes,
        "default_retention_years": config.default_retention_years,
        "include_pdfa": config.include_pdfa,
        "last_test_at": config.last_test_at,
        "last_test_ok": config.last_test_ok,
        "last_test_message": config.last_test_message,
        "updated_at": config.updated_at,
        "updated_by": config.updated_by,
    }


def _blank_to_none(value: str | None) -> str | None:
    return value.strip() if value and value.strip() else None


async def update_config(
    session: AsyncSession, changes: dict, *, keystore: KeyStore, principal: str
) -> PreservationConfig:
    """Applies the given fields. Raises `ValueError` when the result can't
    work (a URL that isn't http(s), a client key without a certificate,
    no key store key for the client key)."""
    config = await get_config(session)
    key_pem = changes.pop("client_key_pem", None)
    clear_key = changes.pop("clear_client_key", False)
    for name in ("endpoint_url", "profile", "ca_cert_pem", "client_cert_pem"):
        if name in changes:
            changes[name] = _blank_to_none(changes[name])
    for name, value in changes.items():
        if value is not None or name in (
            "endpoint_url",
            "profile",
            "ca_cert_pem",
            "client_cert_pem",
        ):
            setattr(config, name, value)

    if clear_key:
        config.client_key_encrypted = None
    if key_pem and key_pem.strip():
        try:
            key = keystore.get_key(KEY_ID)
        except KeyNotFoundError as exc:
            raise ValueError(
                "Kein Schlüssel im Archiv-Schlüsselspeicher (DMS_ARCHIVE_ENCRYPTION_KEY) - "
                "der Client-Schlüssel kann nicht verschlüsselt abgelegt werden"
            ) from exc
        config.client_key_encrypted = crypto.encrypt(key_pem.strip().encode(), key)

    if config.endpoint_url and not config.endpoint_url.startswith(("https://", "http://")):
        raise ValueError(
            "Die Adresse der Middleware beginnt mit https:// (http:// nur für Test-Middlewares)"
        )
    if config.client_key_encrypted is not None and not config.client_cert_pem:
        raise ValueError("Zum Client-Schlüssel gehört ein Client-Zertifikat")
    if config.enabled and not config.endpoint_url:
        raise ValueError("Ohne Adresse der Middleware lässt sich die Übergabe nicht einschalten")
    config.updated_at = datetime.now(UTC)
    config.updated_by = principal
    await session.flush()
    return config


def build_backend(
    config: PreservationConfig,
    *,
    keystore: KeyStore,
    transport: httpx.AsyncBaseTransport | None = None,
) -> TrEsorS4Backend:
    """A backend for the stored connection. `transport` replaces the network
    (tests, the mock middleware in-process)."""
    if not config.endpoint_url:
        raise NotConfiguredError("Keine Adresse der Middleware eingetragen")
    key_pem = None
    if config.client_key_encrypted is not None:
        try:
            key_pem = crypto.decrypt(config.client_key_encrypted, keystore.get_key(KEY_ID)).decode()
        except (KeyNotFoundError, crypto.DecryptionError) as exc:
            raise NotConfiguredError(f"Client-Schlüssel nicht lesbar: {exc}") from exc
    verify = (
        build_ssl_context(
            ca_pem=config.ca_cert_pem,
            client_cert_pem=config.client_cert_pem,
            client_key_pem=key_pem,
            verify=config.verify_tls,
        )
        if config.endpoint_url.startswith("https://")
        else True
    )
    return TrEsorS4Backend(
        config.endpoint_url,
        profile=config.profile,
        timeout_seconds=float(config.timeout_seconds),
        verify=verify,
        transport=transport,
    )


async def check_connection(
    session: AsyncSession,
    *,
    keystore: KeyStore,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[bool, str, list]:
    """`RetrieveInfo` against the stored connection; the outcome is kept on
    the settings row so the admin page shows the last test."""
    config = await get_config(session)
    profiles: list = []
    try:
        backend = build_backend(config, keystore=keystore, transport=transport)
        try:
            profiles = await backend.info()
        finally:
            await backend.close()
        ok = True
        message = f"Verbunden - {len(profiles)} Profil(e)"
        if config.profile and config.profile not in {p.identifier for p in profiles}:
            ok = False
            message = f"Verbunden, aber das Profil {config.profile} bietet die Middleware nicht an"
    except (NotConfiguredError, PreservationError) as exc:
        ok, message = False, str(exc)
    config.last_test_at = datetime.now(UTC)
    config.last_test_ok = ok
    config.last_test_message = message[:2048]
    await session.flush()
    return ok, message, profiles


# --- the package -------------------------------------------------------------------------


def _retention_date(document: dict, config: PreservationConfig, today: date) -> date:
    retention = document.get("retention_until")
    if retention:
        return datetime.fromisoformat(str(retention).replace("Z", "+00:00")).date()
    try:
        return today.replace(year=today.year + config.default_retention_years)
    except ValueError:  # 29 February
        return today.replace(year=today.year + config.default_retention_years, day=28)


def _parse_time(value) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


async def collect_version(
    document: dict,
    version_number: int,
    *,
    config: PreservationConfig,
    document_client,
    rendering_client,
    object_type_client,
) -> xaip.DocumentVersion:
    document_id = document["id"]
    version = await document_client.get_version(document_id, version_number)
    if (version.get("size_bytes") or 0) > config.max_inline_bytes:
        raise PackageTooLargeError(
            f"Version {version_number} ist {version['size_bytes']} Byte groß - "
            f"die Grenze für ein XAIP liegt bei {config.max_inline_bytes} Byte"
        )
    content = await document_client.download_version_content(document_id, version_number)

    pdfa = None
    if config.include_pdfa:
        rendition = await rendering_client.get_pdf_archive_rendition(
            document_id=document_id, version_number=version_number
        )
        if rendition is not None and rendition.get("status", "ready") == "ready":
            pdfa = await rendering_client.download_rendition_content(rendition["id"])
    if len(content) + len(pdfa or b"") > config.max_inline_bytes:
        raise PackageTooLargeError(
            f"Datei und PDF/A-Fassung sind zusammen größer als {config.max_inline_bytes} Byte"
        )

    type_name = None
    if document.get("object_type_id") is not None:
        try:
            object_type = await object_type_client.get_object_type(document["object_type_id"])
            type_name = object_type.get("name")
        except httpx.HTTPError:
            logger.warning("Objekttyp %s nicht lesbar", document["object_type_id"])

    return xaip.DocumentVersion(
        document_id=document_id,
        version_number=version_number,
        title=document.get("title") or version.get("filename") or document_id,
        filename=version.get("filename") or "datei",
        content_type=version.get("content_type"),
        content=content,
        created_by=document.get("created_by") or "unbekannt",
        created_at=_parse_time(document["created_at"]),
        version_created_at=_parse_time(version.get("created_at") or document["created_at"]),
        retention_until=_retention_date(document, config, datetime.now(UTC).date()),
        type_name=type_name,
        kennzeichen=document.get("kennzeichen"),
        attributes=document.get("attributes") or {},
        pdfa=pdfa,
    )


# --- submission ----------------------------------------------------------------------------


async def find_record(
    session: AsyncSession, document_id: str, version_number: int
) -> PreservationRecord | None:
    return (
        await session.execute(
            select(PreservationRecord).where(
                PreservationRecord.document_id == document_id,
                PreservationRecord.version_number == version_number,
            )
        )
    ).scalar_one_or_none()


async def list_records(
    session: AsyncSession, *, document_id: str | None = None, state: str | None = None
) -> list[PreservationRecord]:
    query = select(PreservationRecord).order_by(PreservationRecord.created_at.desc())
    if document_id:
        query = query.where(PreservationRecord.document_id == document_id)
    if state:
        query = query.where(PreservationRecord.state == state)
    return list((await session.execute(query.limit(500))).scalars())


async def submit_version(
    session: AsyncSession,
    *,
    document: dict,
    version_number: int,
    principal: str,
    config: PreservationConfig,
    backend: PreservationBackend,
    clients: dict,
    trigger: str = "manual",
) -> PreservationRecord:
    """Builds, validates and submits one version; returns its record.

    A version is submitted once: an existing `pending`/`submitted`/
    `preserved` record raises `AlreadySubmittedError`; a `failed` one is
    tried again. A package that can't be built or fails the schema is
    recorded as `failed` (not retryable) and never sent; a transport error
    is recorded as `failed` and retryable."""
    now = datetime.now(UTC)
    record = await find_record(session, document["id"], version_number)
    if record is not None and record.state not in ("failed",):
        raise AlreadySubmittedError(record)
    if record is None:
        record = PreservationRecord(
            document_id=document["id"],
            version_number=version_number,
            submitted_by=principal,
            trigger=trigger,
            attempts=0,
            created_at=now,
            updated_at=now,
        )
        session.add(record)
    record.state = "pending"
    record.submitted_by = principal
    record.error_message = None
    record.retryable = None
    record.attempts += 1
    await session.flush()

    try:
        version = await collect_version(document, version_number, config=config, **clients)
        package = xaip.build_xaip(
            version, xaip.Submitter(client_id=config.client_id, author=principal, time=now)
        )
        schema.validate(package)
    except (xaip.PackageError, schema.SchemaInvalidError, PackageTooLargeError) as exc:
        _fail(record, f"Paket nicht erstellt: {exc}", retryable=False)
        await session.flush()
        return record

    serialized = etree.tostring(package)
    record.package_sha256 = hashlib.sha256(serialized).hexdigest()
    record.package_bytes = len(serialized)
    record.file_sha256 = hashlib.sha256(version.content).hexdigest()
    record.with_pdfa = version.pdfa is not None
    try:
        result = await backend.submit(package)
    except PreservationError as exc:
        _fail(record, str(exc), retryable=exc.retryable)
        await session.flush()
        return record

    record.state = "submitted"
    record.aoid = result.aoid
    record.middleware_version_id = xaip.version_id(version_number)
    record.submitted_at = datetime.now(UTC)
    record.updated_at = record.submitted_at
    await session.flush()
    return record


def _fail(record: PreservationRecord, message: str, *, retryable: bool) -> None:
    record.state = "failed"
    record.error_message = message[:2048]
    record.retryable = retryable
    record.updated_at = datetime.now(UTC)
