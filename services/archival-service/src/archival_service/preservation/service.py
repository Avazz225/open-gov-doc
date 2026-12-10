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
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx
from dms_retry import compute_backoff_seconds
from lxml import etree
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from archival_service import crypto
from archival_service.keystore import KeyNotFoundError, KeyStore
from archival_service.models import PreservationConfig, PreservationRecord
from archival_service.preservation import evidence, schema, xaip
from archival_service.preservation.backend import PreservationBackend, PreservationError
from archival_service.preservation.s4 import TrEsorS4Backend, build_ssl_context

logger = logging.getLogger(__name__)

_CONFIG_ID = 1


class NotConfiguredError(Exception):
    """Preservation is off or the connection is incomplete."""


class PackageTooLargeError(Exception):
    pass


class RestoreNotNeededError(Exception):
    """OG Doc's own copy of the version is intact."""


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
        "evidence_check_days": config.evidence_check_days,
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
            # P107-S4: sealed under the current key (headerless while none).
            config.client_key_encrypted, _ = crypto.seal(key_pem.strip().encode(), keystore)
        except KeyNotFoundError as exc:
            raise ValueError(
                "Kein Schlüssel im Archiv-Schlüsselspeicher (DMS_ARCHIVE_ENCRYPTION_KEY) - "
                "der Client-Schlüssel kann nicht verschlüsselt abgelegt werden"
            ) from exc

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
            key_pem = crypto.open_(config.client_key_encrypted, keystore).decode()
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
    signature_client=None,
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
        credentials=await collect_credentials(
            document_id,
            version_number,
            document_client=document_client,
            signature_client=signature_client,
        ),
    )


async def collect_credentials(
    document_id: str, version_number: int, *, document_client, signature_client
) -> list[xaip.Credential]:
    """The credentials of one version (P104-S2), best effort: what can't be
    read (signature-service down, a teamspace document it won't show to
    `system:archival-service`) is left out and logged - the version itself
    is still preserved."""
    credentials: list[xaip.Credential] = []
    try:
        for derived in await document_client.list_derived(document_id):
            if derived.get("derivation_type") != "signature" or derived.get("deleted_at"):
                continue
            if derived.get("derived_from_version_number") not in (None, version_number):
                continue
            data = await document_client.download_version_content(
                derived["id"], derived["current_version_number"]
            )
            credentials.append(xaip.Credential("signature", data))
    except httpx.HTTPError:
        logger.warning("Abgesetzte Signaturen zu %s nicht lesbar", document_id)
    if signature_client is None:
        return credentials
    try:
        for validation in await signature_client.incoming_validations(document_id, version_number):
            if not validation.get("report_available"):
                continue
            report = await signature_client.validation_report(validation["run_id"])
            credentials.append(
                xaip.Credential(
                    "report",
                    report,
                    {
                        "runId": validation["run_id"],
                        "indication": validation.get("indication"),
                        "signer": validation.get("signer_subject"),
                    },
                )
            )
    except httpx.HTTPError:
        logger.warning("Prüfberichte zu %s nicht lesbar", document_id)
    try:
        for signature in await signature_client.list_signatures(document_id):
            if signature.get("version_number") != version_number:
                continue
            credentials.append(
                xaip.Credential(
                    "signature_info",
                    attributes={
                        "level": signature.get("level"),
                        "signer": signature.get("signer_display_name"),
                        "certificateSubject": signature.get("certificate_subject"),
                        "certificateSerial": signature.get("certificate_serial"),
                        "signedAt": signature.get("signed_at"),
                        "sourceVersion": signature.get("source_version_number"),
                    },
                )
            )
    except httpx.HTTPError:
        logger.warning("Signaturen zu %s nicht lesbar", document_id)
    return credentials


def _credentials_summary(credentials: list[xaip.Credential]) -> str | None:
    if not credentials:
        return None
    counts: dict[str, int] = {}
    for credential in credentials:
        counts[credential.kind] = counts.get(credential.kind, 0) + 1
    names = {
        "signature": "Signaturen",
        "report": "Prüfberichte",
        "signature_info": "OG-Doc-Signaturen",
    }
    return ", ".join(f"{names[k]} {v}" for k, v in sorted(counts.items()))


# --- the queue ----------------------------------------------------------------------------
#
# Events and the API only put versions into the queue (`enqueue`); the
# preservation tick and the manual submission send them (`process_document`).
# A document's versions go in version order: the first one sent as an XAIP
# gets the AOID, every later one is a DXAIP that names its predecessor, so a
# version waits while an earlier one of the same document is still open.

# States in which a record still has work to do.
OPEN_STATES = ("pending", "failed")
DELETION_EVENT_TYPES = (
    "document.force_deleted",
    "document.trash_purged",
    "document.records_quarantine.auto_deleted",
)

Publish = Callable[[str, str, dict], Awaitable[None]]


@dataclass
class Runtime:
    """What the queue needs; built once in `main.py` from `app.state`."""

    session_factory: Callable
    keystore: KeyStore
    document_client: object
    rendering_client: object
    object_type_client: object
    signature_client: object | None = None
    case_client: object | None = None
    storage_client: object | None = None
    publish: Publish | None = None
    transport_factory: Callable[[], httpx.AsyncBaseTransport | None] = lambda: None
    max_attempts: int = 8
    batch_size: int = 25

    @property
    def clients(self) -> dict:
        return {
            "document_client": self.document_client,
            "rendering_client": self.rendering_client,
            "object_type_client": self.object_type_client,
            "signature_client": self.signature_client,
        }

    async def emit(self, event_type: str, subject: str, payload: dict) -> None:
        if self.publish is None:
            return
        try:
            await self.publish(event_type, subject, payload)
        except Exception:  # noqa: BLE001 - an audit event must not undo the work
            logger.exception("Ereignis %s nicht veröffentlicht", event_type)


def runtime_from_state(state) -> Runtime:
    """A `Runtime` reading the app's current clients - built per use, so
    tests that swap a client after startup are seen. Tests and the live
    check put the mock middleware into `state.preservation_transport`."""
    return Runtime(
        session_factory=state.session_factory,
        keystore=state.keystore,
        document_client=state.document_client,
        rendering_client=state.rendering_client,
        object_type_client=state.object_type_client,
        signature_client=getattr(state, "signature_client", None),
        case_client=getattr(state, "case_client", None),
        storage_client=getattr(state, "storage_client", None),
        publish=getattr(state, "publish_event", None),
        transport_factory=lambda: getattr(state, "preservation_transport", None),
        max_attempts=getattr(state, "preservation_max_attempts", 8),
    )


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


async def document_records(session: AsyncSession, document_id: str) -> list[PreservationRecord]:
    return list(
        (
            await session.execute(
                select(PreservationRecord)
                .where(PreservationRecord.document_id == document_id)
                .order_by(PreservationRecord.version_number)
            )
        ).scalars()
    )


async def list_records(
    session: AsyncSession, *, document_id: str | None = None, state: str | None = None
) -> list[PreservationRecord]:
    query = select(PreservationRecord).order_by(PreservationRecord.created_at.desc())
    if document_id:
        query = query.where(PreservationRecord.document_id == document_id)
    if state:
        query = query.where(PreservationRecord.state == state)
    return list((await session.execute(query.limit(500))).scalars())


async def enqueue(
    session: AsyncSession, document_id: str, version_number: int, *, trigger: str, principal: str
) -> tuple[PreservationRecord, bool]:
    """Puts one version into the queue; returns the record and whether it is
    new. An existing record is left as it is (a version is handed over
    once)."""
    record = await find_record(session, document_id, version_number)
    if record is not None:
        return record, False
    now = datetime.now(UTC)
    record = PreservationRecord(
        document_id=document_id,
        version_number=version_number,
        state="pending",
        trigger=trigger,
        submitted_by=principal,
        attempts=0,
        created_at=now,
        updated_at=now,
    )
    session.add(record)
    await session.flush()
    return record, True


def reset_for_retry(record: PreservationRecord) -> None:
    """A manual retry: the attempts start again."""
    record.attempts = 0
    record.next_retry_at = None
    record.error_message = None
    record.retryable = None
    if record.state == "failed":
        record.state = "pending"
    record.updated_at = datetime.now(UTC)


async def request_deletion(
    session: AsyncSession, document_id: str, *, reason: str, requestor: str
) -> int:
    """OG Doc removed the document for good: every record of it is marked for
    deletion in the middleware. Returns how many records were marked."""
    now = datetime.now(UTC)
    marked = 0
    for record in await document_records(session, document_id):
        if record.state in ("deleted", "cancelled") or record.delete_requested_at is not None:
            continue
        record.delete_requested_at = now
        record.delete_reason = reason[:1024]
        record.delete_requestor = requestor[:256]
        record.attempts = 0
        record.next_retry_at = None
        record.retryable = None
        record.updated_at = now
        marked += 1
    await session.flush()
    return marked


def _due(now: datetime):
    retry_due = or_(
        PreservationRecord.next_retry_at.is_(None), PreservationRecord.next_retry_at <= now
    )
    return or_(
        PreservationRecord.state == "pending",
        and_(
            PreservationRecord.state == "failed",
            PreservationRecord.retryable.is_(True),
            retry_due,
        ),
        # P104-S3: an evidence check is due.
        and_(
            PreservationRecord.state.in_(evidence.CHECKABLE_STATES),
            PreservationRecord.aoid.is_not(None),
            PreservationRecord.delete_requested_at.is_(None),
            or_(
                PreservationRecord.evidence_due_at.is_(None),
                PreservationRecord.evidence_due_at <= now,
            ),
        ),
        and_(
            PreservationRecord.delete_requested_at.is_not(None),
            PreservationRecord.deleted_at.is_(None),
            PreservationRecord.state.not_in(("deleted", "cancelled")),
            or_(PreservationRecord.retryable.is_(None), PreservationRecord.retryable.is_(True)),
            retry_due,
        ),
    )


async def due_documents(session: AsyncSession, limit: int) -> list[str]:
    rows = await session.execute(
        select(PreservationRecord.document_id)
        .where(_due(datetime.now(UTC)))
        .group_by(PreservationRecord.document_id)
        .order_by(func.min(PreservationRecord.created_at))
        .limit(limit)
    )
    return [row[0] for row in rows]


def _fail(
    record: PreservationRecord, message: str, *, retryable: bool, max_attempts: int | None = None
) -> None:
    """A failed attempt. A retryable failure is tried again with backoff
    (ADR 0078) until `max_attempts`; then, or for a failure that can't
    improve, `retryable` is false and only a manual retry sends it again."""
    now = datetime.now(UTC)
    if record.delete_requested_at is None:
        record.state = "failed"
    if retryable and max_attempts is not None and record.attempts >= max_attempts:
        retryable = False
        message = f"{message} (nach {record.attempts} Versuchen aufgegeben)"
    record.error_message = message[:2048]
    record.retryable = retryable
    record.next_retry_at = (
        now + timedelta(seconds=compute_backoff_seconds(max(record.attempts - 1, 0)))
        if retryable
        else None
    )
    record.updated_at = now


async def process_document(
    session: AsyncSession,
    document_id: str,
    runtime: Runtime,
    config: PreservationConfig,
    backend: PreservationBackend,
    *,
    force: bool = False,
    check_evidence: bool = True,
) -> list[PreservationRecord]:
    """Does what is open for one document: its deletion if one was
    requested; otherwise its open versions in order, then the evidence
    checks that are due (P104-S3). `force` (a manual submission or retry)
    ignores the backoff wait; a manual submission skips the evidence check,
    which the next tick does."""
    records = await document_records(session, document_id)
    if any(r.delete_requested_at and not r.deleted_at for r in records):
        await _process_deletion(session, document_id, records, runtime, backend)
        return records

    await _send_open(session, document_id, records, runtime, config, backend, force=force)
    if check_evidence:
        now = datetime.now(UTC)
        due_records = [r for r in records if evidence.due(r, now)]
        if due_records:
            # A broken check must not undo the submissions above, which the
            # middleware has already accepted.
            try:
                async with session.begin_nested():
                    await evidence.check_records(
                        session,
                        due_records,
                        backend,
                        check_days=config.evidence_check_days,
                        emit=runtime.emit,
                    )
            except Exception:
                logger.exception("Beweisnachweis-Prüfung für %s fehlgeschlagen", document_id)
    return records


async def _send_open(
    session: AsyncSession,
    document_id: str,
    records: list[PreservationRecord],
    runtime: Runtime,
    config: PreservationConfig,
    backend: PreservationBackend,
    *,
    force: bool,
) -> None:
    now = datetime.now(UTC)
    sent = [r for r in records if r.state in ("submitted", "preserved") and r.aoid]
    aoid = sent[0].aoid if sent else None
    last_version = max((r.version_number for r in sent), default=0)
    open_records = [
        r
        for r in records
        if r.state == "pending"
        or (
            r.state == "failed"
            and (force or (r.retryable and (r.next_retry_at is None or r.next_retry_at <= now)))
        )
    ]
    if not open_records:
        return
    try:
        document = await runtime.document_client.get_document(document_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            for record in open_records:
                _cancel(record, "Dokument gibt es nicht mehr")
            await session.flush()
            return
        for record in open_records:
            record.attempts += 1
            _fail(
                record,
                f"document-service: {exc}",
                retryable=True,
                max_attempts=runtime.max_attempts,
            )
        await session.flush()
        return

    for record in open_records:
        if record.version_number <= last_version:
            _cancel(
                record, f"Version {last_version} ist bereits archiviert; ältere folgen nicht nach"
            )
            continue
        record.attempts += 1
        record.state = "pending"
        submitter = xaip.Submitter(
            client_id=config.client_id, author=record.submitted_by, time=datetime.now(UTC)
        )
        try:
            version = await collect_version(
                document, record.version_number, config=config, **runtime.clients
            )
            if aoid is None:
                package = xaip.build_xaip(version, submitter)
            else:
                package = xaip.build_dxaip(
                    version, submitter, aoid=aoid, previous_version_id=xaip.version_id(last_version)
                )
            schema.validate(package)
        except (xaip.PackageError, schema.SchemaInvalidError, PackageTooLargeError) as exc:
            _fail(record, f"Paket nicht erstellt: {exc}", retryable=False)
            await runtime.emit("archival.preservation.failed", document_id, _failed_payload(record))
            break
        except httpx.HTTPError as exc:
            _fail(
                record,
                f"Inhalt nicht lesbar: {exc}",
                retryable=True,
                max_attempts=runtime.max_attempts,
            )
            break

        serialized = etree.tostring(package)
        record.package_sha256 = hashlib.sha256(serialized).hexdigest()
        record.package_bytes = len(serialized)
        record.file_sha256 = hashlib.sha256(version.content).hexdigest()
        record.with_pdfa = version.pdfa is not None
        record.credentials_summary = _credentials_summary(version.credentials)
        try:
            if aoid is None:
                result = await backend.submit(package)
                aoid = result.aoid
                middleware_version = xaip.version_id(record.version_number)
            else:
                middleware_version = await backend.update(package) or xaip.version_id(
                    record.version_number
                )
        except PreservationError as exc:
            _fail(record, str(exc), retryable=exc.retryable, max_attempts=runtime.max_attempts)
            await runtime.emit("archival.preservation.failed", document_id, _failed_payload(record))
            break

        record.state = "submitted"
        record.aoid = aoid
        record.middleware_version_id = middleware_version
        record.error_message = None
        record.retryable = None
        record.next_retry_at = None
        record.submitted_at = datetime.now(UTC)
        record.updated_at = record.submitted_at
        record.evidence_due_at = None  # check at the next tick
        last_version = record.version_number
        await runtime.emit(
            "archival.preservation.submitted",
            document_id,
            {
                "version_number": record.version_number,
                "aoid": aoid,
                "middleware_version_id": middleware_version,
                "trigger": record.trigger,
                "package_sha256": record.package_sha256,
            },
        )
    await session.flush()


def _failed_payload(record: PreservationRecord) -> dict:
    return {
        "version_number": record.version_number,
        "error": record.error_message,
        "retryable": record.retryable,
        "attempts": record.attempts,
    }


def _cancel(record: PreservationRecord, message: str) -> None:
    record.state = "cancelled"
    record.error_message = message
    record.retryable = None
    record.next_retry_at = None
    record.updated_at = datetime.now(UTC)


async def _process_deletion(
    session: AsyncSession,
    document_id: str,
    records: list[PreservationRecord],
    runtime: Runtime,
    backend: PreservationBackend,
) -> None:
    requested = [r for r in records if r.delete_requested_at and not r.deleted_at]
    first = requested[0]
    aoid = next((r.aoid for r in records if r.aoid), None)
    now = datetime.now(UTC)
    if aoid is None:
        # Nothing ever reached the middleware.
        for record in requested:
            record.deleted_at = now
            _cancel(record, "Dokument gelöscht, bevor die Version übergeben war")
        await session.flush()
        return

    for record in requested:
        record.attempts += 1
    try:
        result = await backend.delete(
            aoid, requestor=first.delete_requestor or "OG Doc", reason=first.delete_reason or ""
        )
    except PreservationError as exc:
        for record in requested:
            _fail(
                record,
                f"Löschung: {exc}",
                retryable=exc.retryable,
                max_attempts=runtime.max_attempts,
            )
        if not exc.retryable or not first.retryable:
            note = f"TR-ESOR-Löschung von {aoid} abgelehnt: {exc}"
            for record in requested:
                record.deletion_result = note[:1024]
            await _note(runtime, document_id, note)
        await session.flush()
        return

    note = f"TR-ESOR-Archivobjekt {aoid} gelöscht ({result.major})"
    for record in requested:
        record.deleted_at = now
        record.deletion_result = note[:1024]
        if record.state in ("submitted", "preserved"):
            record.state = "deleted"
        else:
            _cancel(record, "Dokument gelöscht")
            record.deleted_at = now
        record.error_message = None
        record.retryable = None
        record.next_retry_at = None
        record.updated_at = now
    await evidence.remove_for_document(session, document_id)
    await session.flush()
    await _note(runtime, document_id, note)
    await runtime.emit(
        "archival.preservation.deleted",
        document_id,
        {"aoid": aoid, "reason": first.delete_reason, "result": result.major},
    )


async def _note(runtime: Runtime, document_id: str, note: str) -> None:
    try:
        await runtime.document_client.note_deletion(document_id, note)
    except httpx.HTTPError:
        logger.warning("Löschregister-Vermerk für %s nicht geschrieben", document_id)


# --- the tick and the events ------------------------------------------------------------------


async def run_tick(runtime: Runtime) -> int:
    """One pass of the preservation loop: the open documents, a batch at a
    time. Does nothing while preservation is off - queued work waits.
    Returns how many documents were worked on."""
    async with runtime.session_factory() as session:
        config = await get_config(session)
        await session.commit()
        if not config.enabled or not config.endpoint_url:
            return 0
        documents = await due_documents(session, runtime.batch_size)
    if not documents:
        return 0
    backend = build_backend(
        config, keystore=runtime.keystore, transport=runtime.transport_factory()
    )
    try:
        for document_id in documents:
            async with runtime.session_factory() as session:
                try:
                    await process_document(session, document_id, runtime, config, backend)
                    await session.commit()
                except Exception:
                    await session.rollback()
                    logger.exception("Beweiswerterhaltung für %s fehlgeschlagen", document_id)
    finally:
        await backend.close()
    return len(documents)


async def _type_mode(runtime: Runtime, object_type_id) -> str:
    if object_type_id is None:
        return "off"
    try:
        object_type = await runtime.object_type_client.get_object_type(object_type_id)
    except httpx.HTTPError:
        logger.warning("Objekttyp %s nicht lesbar", object_type_id)
        return "off"
    return object_type.get("preservation") or "off"


async def handle_event(runtime: Runtime, event_type: str, subject: str, payload: dict, actor):
    """Turns an event into queue entries (P104-S2). Submissions are queued
    only while preservation is switched on (events from a time it was off
    are not caught up); deletions are always noted, so a preserved copy is
    deleted once the connection works again."""
    async with runtime.session_factory() as session:
        if event_type in DELETION_EVENT_TYPES:
            trigger = payload.get("trigger") or event_type.rsplit(".", 1)[-1]
            reason = payload.get("reason")
            text = f"Endgültig gelöscht in OG Doc ({trigger})" + (f": {reason}" if reason else "")
            if await request_deletion(session, subject, reason=text, requestor=actor or "OG Doc"):
                await session.commit()
            return

        config = await get_config(session)
        await session.commit()
        if not config.enabled:
            return

        if event_type == "document.registered":
            document = await runtime.document_client.get_document(subject)
            # A paper item without a scan has nothing to preserve (P108-S6);
            # its first scan is a version like any other.
            if document.get("current_version_number", 0) < 1:
                return
            if await _type_mode(runtime, document.get("object_type_id")) == "on_registration":
                await enqueue(
                    session,
                    subject,
                    document["current_version_number"],
                    trigger="on_registration",
                    principal=actor or "system:archival-service",
                )
        elif event_type == "document.version.created":
            records = await document_records(session, subject)
            # A document in preservation keeps its version chain complete,
            # whatever started it.
            if any(r.state in ("pending", "submitted", "preserved") for r in records):
                await enqueue(
                    session,
                    subject,
                    int(payload["version_number"]),
                    trigger="new_version",
                    principal=actor or "system:archival-service",
                )
        elif event_type == "case.closed" and runtime.case_client is not None:
            for reference in await runtime.case_client.list_document_references(subject):
                version = reference.get("snapshot_version_number")
                if reference.get("removed_at") or not version:
                    continue
                try:
                    document = await runtime.document_client.get_document(reference["document_id"])
                except httpx.HTTPStatusError:
                    continue
                if await _type_mode(runtime, document.get("object_type_id")) == "on_close":
                    await enqueue(
                        session,
                        reference["document_id"],
                        int(version),
                        trigger="on_close",
                        principal=actor or "system:archival-service",
                    )
        await session.commit()


# --- restoring from the middleware (P104-S3) ---------------------------------------------------


async def preserved_record(
    session: AsyncSession, document_id: str, version_number: int
) -> PreservationRecord | None:
    record = await find_record(session, document_id, version_number)
    if record is None or record.state not in evidence.CHECKABLE_STATES or not record.aoid:
        return None
    return record


async def middleware_content(
    record: PreservationRecord, runtime: Runtime, config: PreservationConfig
) -> bytes:
    """The version's file from the middleware, checked against the hash
    recorded at submission. Raises `NotConfiguredError`,
    `PreservationError` or `evidence.ContentMismatchError`."""
    backend = build_backend(
        config, keystore=runtime.keystore, transport=runtime.transport_factory()
    )
    try:
        return await evidence.content_from_middleware(record, backend)
    finally:
        await backend.close()


async def restore_version(
    session: AsyncSession, record: PreservationRecord, runtime: Runtime, config: PreservationConfig
) -> dict:
    """Writes the middleware's copy of a version back into OG Doc's live
    storage - only when OG Doc's own copy is missing or no longer matches
    the hash recorded at submission. A dehydrated document whose current
    version this is counts as rehydrated afterwards."""
    if record.state not in evidence.CHECKABLE_STATES or not record.aoid:
        raise RestoreNotNeededError(f"Version nicht in der Middleware (Zustand {record.state})")
    document = await runtime.document_client.get_document(record.document_id)
    version = await runtime.document_client.get_version(record.document_id, record.version_number)
    try:
        own = await runtime.document_client.download_version_content(
            record.document_id, record.version_number
        )
    except httpx.HTTPError:
        own = None
    if own is not None and hashlib.sha256(own).hexdigest() == record.file_sha256:
        raise RestoreNotNeededError("OG Docs eigene Kopie ist intakt - nichts wiederherzustellen")

    data = await middleware_content(record, runtime, config)
    await runtime.storage_client.upload(
        version["storage_object_key"],
        data,
        version.get("content_type") or "application/octet-stream",
    )
    rehydrated = False
    if (
        document.get("dehydrated_at")
        and document.get("current_version_number") == record.version_number
    ):
        await runtime.document_client.mark_rehydrated(record.document_id)
        rehydrated = True
    digest = hashlib.sha256(data).hexdigest()
    await runtime.emit(
        "archival.preservation.restored",
        record.document_id,
        {
            "version_number": record.version_number,
            "aoid": record.aoid,
            "sha256": digest,
            "rehydrated": rehydrated,
            "own_copy": "damaged" if own is not None else "missing",
        },
    )
    return {
        "document_id": record.document_id,
        "version_number": record.version_number,
        "restored_bytes": len(data),
        "sha256": digest,
        "rehydrated": rehydrated,
    }


async def evidence_files(
    session: AsyncSession, document_id: str, version_number: int
) -> list[tuple[str, bytes]]:
    """The TR-ESOR evidence of one version for an export package (P104-S3):
    the latest evidence record as the middleware returned it, and a short
    JSON note saying what it proves (archive object, version, file hash,
    the last check). Nothing for a version that isn't preserved."""
    record = await preserved_record(session, document_id, version_number)
    if record is None:
        return []
    row = await evidence.latest(session, record.id)
    base = f"beweiswerterhaltung/{document_id}_V{version_number}"
    note = {
        "standard": "BSI TR-03125 (TR-ESOR) 1.3",
        "document_id": document_id,
        "version_number": version_number,
        "aoid": record.aoid,
        "middleware_version_id": record.middleware_version_id,
        "file_sha256": record.file_sha256,
        "submitted_at": record.submitted_at.isoformat() if record.submitted_at else None,
        "evidence_record": None,
    }
    files: list[tuple[str, bytes]] = []
    if row is not None:
        name = f"{base}.{'ers' if row.format == 'asn1' else 'xml'}"
        files.append((name, row.data))
        note["evidence_record"] = {
            "file": name.rsplit("/", 1)[-1],
            "format": "RFC 4998 (ASN.1)" if row.format == "asn1" else "RFC 6283 (XML)",
            "sha256": row.sha256,
            "fetched_at": row.fetched_at.isoformat(),
            "verified_at": row.verified_at.isoformat() if row.verified_at else None,
            "verify_ok": row.verify_ok,
            "verify_message": row.verify_message,
        }
    files.append((f"{base}.json", json.dumps(note, ensure_ascii=False, indent=2).encode()))
    return files
