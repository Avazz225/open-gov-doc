import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from case_service.models import (
    Case,
    CaseArchivalConfig,
    CaseDeletionRegisterEntry,
    CaseDocumentReference,
    CaseNumberConfig,
    CaseSequence,
    PseudonymizedAttribute,
)

_ARCHIVAL_CONFIG_ID = 1
_NUMBER_CONFIG_ID = 1
_VORGANGSNUMMER_PLACEHOLDERS = {"YYYY", "YY", "Laufende_Nummer"}
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_]+)\}")

# Attribute-level pseudonymization vault (5.2, Phase 58 Session 1, mirrors
# document-service's ADR 0156).
PSEUDONYMIZED_ATTRIBUTE_PLACEHOLDER = "[PSEUDONYMISIERT]"


class NotFoundError(Exception):
    pass


class AlreadyPseudonymizedError(Exception):
    """An attribute already has an active vault entry (5.2, Phase 58
    Session 1) - mirrors document-service's/folder-service's identically-
    named error."""


class InvalidFieldError(Exception):
    pass


class CaseClosedError(Exception):
    """An already-closed circulation folder no longer accepts reference
    changes (2.3: the reference structure is fixed from closure onward)."""


class CaseNotClosedError(Exception):
    """Records disposal (5.6, since P7-S3b) is only possible for already-
    closed circulation folders."""


class AlreadyRegisteredError(Exception):
    """Register attempt for a case that already has a `registered_at`
    (post-roadmap phase 31 session 2, ADR 0113) - registration is a one-way
    transition, there is no "un-register"."""


async def create_case(
    session: AsyncSession,
    *,
    case_id: str,
    name: str,
    object_type_id: int | None,
    attributes: dict,
    process_definition_id: int,
    process_instance_id: str | None,
    created_by: str,
    vorgangsnummer: str | None = None,
    draft: bool = False,
) -> Case:
    now = datetime.now(UTC)
    case = Case(
        id=case_id,
        name=name,
        object_type_id=object_type_id,
        attributes=attributes,
        status="open",
        process_definition_id=process_definition_id,
        process_instance_id=process_instance_id,
        created_by=created_by,
        created_at=now,
        vorgangsnummer=vorgangsnummer,
        # Draft / pre-registration lifecycle (post-roadmap phase 31 session
        # 2, ADR 0113): mirrors document-service's `create_document`.
        registered_at=None if draft else now,
    )
    session.add(case)
    await session.flush()
    return case


async def delete_unstarted_case(session: AsyncSession, case_id: str) -> None:
    """P68-S1 (incidental fix, see main.py's `create_case`): rollback-only
    helper for the narrow window between committing a new `Case` row and
    successfully starting its workflow instance - NOT a general "delete a
    case" capability (a case otherwise goes only through destruction or,
    since P107-S5, the admin's probe-case deletion). The row it removes was never returned to any
    caller and never externally observable as a real case, since the
    request that created it is about to fail with `400` before it returns
    anything."""
    case = await get_case(session, case_id)
    await session.delete(case)
    await session.flush()


async def list_unstarted_cases(
    session: AsyncSession, *, created_before: datetime, limit: int = 200
) -> list[Case]:
    """Open cases without a process instance, older than `created_before`
    (P95-S1c) - a start whose outcome was unknown, see
    `main._reconcile_unstarted_cases`. Locked with SKIP LOCKED so replicas
    reconciling at the same time take different cases."""
    result = await session.execute(
        select(Case)
        .where(Case.process_instance_id.is_(None))
        .where(Case.status == "open")
        .where(Case.created_at < created_before)
        .order_by(Case.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list(result.scalars().all())


async def has_document_references(session: AsyncSession, case_id: str) -> bool:
    result = await session.execute(
        select(CaseDocumentReference.id).where(CaseDocumentReference.case_id == case_id).limit(1)
    )
    return result.first() is not None


async def register_case(session: AsyncSession, case_id: str, *, vorgangsnummer: str) -> Case:
    """Draft -> registered transition (post-roadmap phase 31 session 2, ADR
    0113) - the counterpart to the at-creation-time assignment in
    `create_case` above, for a case created with `draft=True`. Unlike
    `document_service.register_document`, `vorgangsnummer` is never `None`
    here - the case-number generator (`next_vorgangsnummer`) is
    installation-wide and always configured (`CaseNumberConfig` has a
    default format, see models.py), it has no per-object-type "not
    configured" state like the document reference-number generator."""
    case = await get_case(session, case_id)
    if case.registered_at is not None:
        raise AlreadyRegisteredError(f"case_id {case_id!r} ist bereits registriert")
    case.vorgangsnummer = vorgangsnummer
    case.registered_at = datetime.now(UTC)
    await session.flush()
    return case


async def list_cases_by_vorgangsnummer(session: AsyncSession, vorgangsnummer: str) -> list[Case]:
    """For the new `mail-connector` (2.5/3.3, P15-S3), which wants to match
    incoming mail to a circulation folder based on a case number found in
    the subject/body. Returns a list instead of a single object, consistent
    with `document_service.repository.list_documents_by_kennzeichen` - even
    though the case number is globally unique by construction, this keeps
    the caller robust against a future format change."""
    result = await session.execute(select(Case).where(Case.vorgangsnummer == vorgangsnummer))
    return list(result.scalars().all())


def _render_vorgangsnummer(format_str: str, *, jahr: int, laufende_nummer: int) -> str:
    return format_str.format(
        YYYY=f"{jahr:04d}", YY=f"{jahr % 100:02d}", Laufende_Nummer=f"{laufende_nummer:03d}"
    )


async def get_case_number_config(session: AsyncSession) -> CaseNumberConfig:
    config = await session.get(CaseNumberConfig, _NUMBER_CONFIG_ID)
    if config is None:
        config = CaseNumberConfig(id=_NUMBER_CONFIG_ID, updated_at=datetime.now(UTC))
        session.add(config)
        await session.flush()
    return config


def _validate_vorgangsnummer_format(format_str: str) -> None:
    used = set(_PLACEHOLDER_RE.findall(format_str))
    unknown = sorted(used - _VORGANGSNUMMER_PLACEHOLDERS)
    if unknown:
        raise InvalidFieldError(f"format enthält unbekannte Platzhalter: {unknown}")
    if "Laufende_Nummer" not in used:
        raise InvalidFieldError("format muss den Platzhalter {Laufende_Nummer} enthalten")


async def update_case_number_format(session: AsyncSession, *, format: str) -> CaseNumberConfig:
    _validate_vorgangsnummer_format(format)
    config = await get_case_number_config(session)
    config.format = format
    config.updated_at = datetime.now(UTC)
    await session.flush()
    return config


async def _next_case_sequence_number(session: AsyncSession, jahr: int) -> int:
    """Atomic yearly counter (P15-S3) - identical idiom to
    object_type_service.repository._next_sequence_number (P5e-S1), here
    without an object-type dimension."""
    insert_stmt = (
        pg_insert(CaseSequence)
        .values(jahr=jahr, naechste_nummer=1)
        .on_conflict_do_nothing(index_elements=["jahr"])
    )
    await session.execute(insert_stmt)

    result = await session.execute(
        select(CaseSequence).where(CaseSequence.jahr == jahr).with_for_update()
    )
    row = result.scalar_one()
    assigned = row.naechste_nummer
    row.naechste_nummer = assigned + 1
    await session.flush()
    return assigned


async def next_vorgangsnummer(session: AsyncSession) -> str:
    config = await get_case_number_config(session)
    jahr = datetime.now(UTC).year
    laufende_nummer = await _next_case_sequence_number(session, jahr)
    return _render_vorgangsnummer(config.format, jahr=jahr, laufende_nummer=laufende_nummer)


async def get_case(session: AsyncSession, case_id: str) -> Case:
    case = await session.get(Case, case_id)
    if case is None:
        raise NotFoundError(f"case_id {case_id!r} unbekannt")
    return case


async def get_case_or_none(session: AsyncSession, case_id: str) -> Case | None:
    return await session.get(Case, case_id)


async def list_cases(
    session: AsyncSession,
    *,
    status: str | None = None,
    object_type_id: int | None = None,
    limit: int | None = None,
    offset: int = 0,
) -> list[Case]:
    """Without `limit` every matching case, oldest first (the internal
    callers, e.g. the startup backfill). With `limit` (P95-S1f, `GET
    /cases`) one page, newest first."""
    # A destroyed case (P89-S1) is a tombstone, not a case to work with:
    # it stays readable by id, but no longer appears in listings.
    stmt = select(Case).where(Case.destroyed_at.is_(None))
    if status is not None:
        stmt = stmt.where(Case.status == status)
    if object_type_id is not None:
        stmt = stmt.where(Case.object_type_id == object_type_id)
    if limit is None:
        stmt = stmt.order_by(Case.created_at)
    else:
        stmt = stmt.order_by(Case.created_at.desc(), Case.id).limit(limit).offset(offset)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def add_document_reference(
    session: AsyncSession, case_id: str, *, document_id: str, added_by: str
) -> CaseDocumentReference:
    case = await get_case(session, case_id)
    if case.status != "open":
        raise CaseClosedError(f"Umlaufmappe {case_id!r} ist bereits abgeschlossen")
    reference = CaseDocumentReference(
        case_id=case_id,
        document_id=document_id,
        added_by=added_by,
        added_at=datetime.now(UTC),
    )
    session.add(reference)
    await session.flush()
    return reference


async def remove_document_reference(
    session: AsyncSession, case_id: str, document_id: str, *, removed_by: str
) -> CaseDocumentReference:
    case = await get_case(session, case_id)
    if case.status != "open":
        raise CaseClosedError(f"Umlaufmappe {case_id!r} ist bereits abgeschlossen")
    result = await session.execute(
        select(CaseDocumentReference).where(
            CaseDocumentReference.case_id == case_id,
            CaseDocumentReference.document_id == document_id,
            CaseDocumentReference.removed_at.is_(None),
        )
    )
    reference = result.scalars().first()
    if reference is None:
        raise NotFoundError(f"Aktive Referenz auf {document_id!r} in {case_id!r} unbekannt")
    reference.removed_by = removed_by
    reference.removed_at = datetime.now(UTC)
    await session.flush()
    return reference


async def list_document_references(
    session: AsyncSession, case_id: str
) -> list[CaseDocumentReference]:
    await get_case(session, case_id)
    result = await session.execute(
        select(CaseDocumentReference)
        .where(CaseDocumentReference.case_id == case_id)
        .order_by(CaseDocumentReference.added_at)
    )
    return list(result.scalars().all())


async def get_active_references(session: AsyncSession, case_id: str) -> list[CaseDocumentReference]:
    result = await session.execute(
        select(CaseDocumentReference).where(
            CaseDocumentReference.case_id == case_id,
            CaseDocumentReference.removed_at.is_(None),
        )
    )
    return list(result.scalars().all())


async def list_cases_by_documents(
    session: AsyncSession, document_ids: list[str]
) -> list[tuple[Case, list[str]]]:
    """The cases with an ACTIVE reference to any of `document_ids`, each with
    those referenced documents (P105-S61, ADR 0289 Decision 7). Destroyed
    cases are left out - nothing about them can change any more."""
    if not document_ids:
        return []
    result = await session.execute(
        select(Case, CaseDocumentReference.document_id)
        .join(CaseDocumentReference, CaseDocumentReference.case_id == Case.id)
        .where(
            CaseDocumentReference.document_id.in_(set(document_ids)),
            CaseDocumentReference.removed_at.is_(None),
            Case.destroyed_at.is_(None),
        )
        .order_by(Case.id, CaseDocumentReference.document_id)
    )
    grouped: dict[str, tuple[Case, list[str]]] = {}
    for case, document_id in result.all():
        entry = grouped.setdefault(case.id, (case, []))
        if document_id not in entry[1]:
            entry[1].append(document_id)
    return list(grouped.values())


async def set_attributes(session: AsyncSession, case: Case, attributes: dict) -> Case:
    """Replaces a case's attributes. The only writer is the reorganisation
    (P105-S61, ADR 0289 Decision 7) - cases otherwise keep the attributes
    they were created with."""
    case.attributes = attributes
    await session.flush()
    return case


async def close_case(session: AsyncSession, case: Case, *, snapshots: dict[str, int]) -> Case:
    """Closure snapshot (2.3): fixes, for every active reference, the
    version current at the time of closure - later changes to the
    referenced original document no longer affect this circulation folder
    afterward. `document_id`s missing from `snapshots` (e.g. because the
    document was no longer reachable at closure) are left without a
    `snapshot_version_number` - the same "remains traceably present"
    handling as for regular read access to an open circulation folder.

    Also resolves `archive_after` at the same time (5.6, since P7-S3b) -
    unlike `Document.archive_after` (resolved on creation), only here,
    since only closed circulation folders are eligible for disposal."""
    case.status = "closed"
    case.closed_at = datetime.now(UTC)
    active = await get_active_references(session, case.id)
    for reference in active:
        if reference.document_id in snapshots:
            reference.snapshot_version_number = snapshots[reference.document_id]

    config = await get_archival_config(session)
    if config.default_archive_after_days_closed is not None:
        case.archive_after = case.closed_at + timedelta(
            days=config.default_archive_after_days_closed
        )

    await session.flush()
    return case


async def get_archival_config(session: AsyncSession) -> CaseArchivalConfig:
    config = await session.get(CaseArchivalConfig, _ARCHIVAL_CONFIG_ID)
    if config is None:
        config = CaseArchivalConfig(
            id=_ARCHIVAL_CONFIG_ID,
            default_archive_after_days_closed=None,
            archive_encryption_enabled=False,
            updated_at=datetime.now(UTC),
        )
        session.add(config)
        await session.flush()
    return config


async def update_archival_config(
    session: AsyncSession,
    *,
    default_archive_after_days_closed: int | None,
    archive_encryption_enabled: bool,
    **destruction_fields,
) -> CaseArchivalConfig:
    """`destruction_fields` (P89-S1): only the destruction settings the
    caller actually sent - `default_retention_days_after_archived`,
    `default_full_deletion` - so an older client can't reset them."""
    config = await get_archival_config(session)
    config.default_archive_after_days_closed = default_archive_after_days_closed
    config.archive_encryption_enabled = archive_encryption_enabled
    for key, value in destruction_fields.items():
        setattr(config, key, value)
    config.updated_at = datetime.now(UTC)
    await session.flush()
    return config


async def list_due_for_archival(session: AsyncSession) -> list[Case]:
    """Closed circulation folders with due records disposal (5.6, since
    P7-S3b) - `archival-service` polls this periodically (`GET /cases/due-
    for-archival`)."""
    now = datetime.now(UTC)
    result = await session.execute(
        select(Case).where(
            Case.status == "closed",
            Case.archive_after.isnot(None),
            Case.archive_after <= now,
            Case.archived_at.is_(None),
        )
    )
    return list(result.scalars().all())


async def request_archive(session: AsyncSession, case_id: str) -> Case:
    """Manual records disposal trigger (5.6, `POST /cases/{id}/archive-
    request`) - only for already-closed circulation folders, sets
    `archive_after` to now if not yet set or not yet due."""
    case = await get_case(session, case_id)
    if case.status != "closed":
        raise CaseNotClosedError(f"Umlaufmappe {case_id!r} ist noch nicht abgeschlossen")
    now = datetime.now(UTC)
    if case.archive_after is None or case.archive_after > now:
        case.archive_after = now
        await session.flush()
    return case


async def mark_archived(session: AsyncSession, case_id: str) -> Case:
    """Callback from `archival-service` once the XDOMEA package is verified
    (`PUT /cases/{id}/archived`) - the `Case` row itself remains fully
    intact (verbatim concept requirement, see models.py)."""
    case = await get_case(session, case_id)
    case.archived_at = datetime.now(UTC)
    # Destruction schedule (P89-S1, ADR 0235): resolved here, like
    # `archive_after` is at closure. A value set earlier (by hand) stays.
    config = await get_archival_config(session)
    if case.retention_until is None and config.default_retention_days_after_archived is not None:
        case.retention_until = case.archived_at + timedelta(
            days=config.default_retention_days_after_archived
        )
        case.full_deletion = config.default_full_deletion
    await session.flush()
    return case


async def list_due_for_destruction(session: AsyncSession) -> list[Case]:
    """Archived cases whose retention has run out and that still exist
    (P89-S1, ADR 0235) - polled by archival-service (P89-S2), mirroring
    `list_due_for_archival`."""
    now = datetime.now(UTC)
    result = await session.execute(
        select(Case).where(
            Case.archived_at.isnot(None),
            Case.retention_until.isnot(None),
            Case.retention_until <= now,
            Case.destroyed_at.is_(None),
        )
    )
    return list(result.scalars().all())


class CaseNotDueError(Exception):
    """Destroy refused: not archived, no retention reached, or destroyed."""


def check_due_for_destruction(case: Case, now: datetime) -> None:
    if case.destroyed_at is not None:
        raise CaseNotDueError(f"Umlaufmappe {case.id!r} ist bereits vernichtet")
    if case.archived_at is None:
        raise CaseNotDueError(f"Umlaufmappe {case.id!r} ist nicht ausgesondert")
    if case.retention_until is None or case.retention_until > now:
        raise CaseNotDueError(
            f"Aufbewahrung der Umlaufmappe {case.id!r} läuft noch "
            f"(bis {case.retention_until.isoformat() if case.retention_until else 'unbestimmt'})"
        )


async def destroy_case(
    session: AsyncSession,
    case: Case,
    *,
    now: datetime,
    triggered_by: str | None,
    trigger: str = "retention_expiry",
    reason: str | None = None,
    full: bool = False,
) -> CaseDeletionRegisterEntry:
    """Destroys a due case (P89-S1, ADR 0235): its document references and
    pseudonymized attribute values always go - they are the case's contents.
    `full_deletion=False` keeps the row as a tombstone (id, Vorgangsnummer,
    dates, `destroyed_at`; name and attributes cleared, since both can hold
    personal data), `True` deletes it. Referenced documents themselves are
    untouched: they have their own retention. Since P89-S2 writes the
    deletion-register entry in the same flush and returns it."""
    case_id, vorgangsnummer = case.id, case.vorgangsnummer
    references = await session.execute(
        select(CaseDocumentReference).where(CaseDocumentReference.case_id == case.id)
    )
    reference_rows = list(references.scalars().all())
    reference_count = len([r for r in reference_rows if r.removed_at is None])
    await session.execute(
        delete(CaseDocumentReference).where(CaseDocumentReference.case_id == case.id)
    )
    await session.execute(
        delete(PseudonymizedAttribute).where(PseudonymizedAttribute.case_id == case.id)
    )
    if case.full_deletion or full:
        await session.delete(case)
        mode = "deleted"
    else:
        case.name = ""
        case.attributes = {}
        case.destroyed_at = now
        mode = "tombstone"
    entry = CaseDeletionRegisterEntry(
        case_id=case_id,
        vorgangsnummer=vorgangsnummer,
        trigger=trigger,
        mode=mode,
        document_reference_count=reference_count,
        reason=reason,
        triggered_by=triggered_by,
        occurred_at=now,
    )
    session.add(entry)
    await session.flush()
    return entry


def check_deletable_probe(case: Case, active_references: int) -> None:
    """A probe case (P107-S5, ADR 0291) may be deleted by an admin when it
    holds no documents, was never handed to an archive and runs no process.
    Anything else is a real record and goes through retention and
    destruction."""
    if case.destroyed_at is not None:
        raise CaseNotDueError(f"Umlaufmappe {case.id!r} ist bereits vernichtet")
    if case.archived_at is not None:
        raise CaseNotDueError(f"Umlaufmappe {case.id!r} ist ausgesondert - nur Vernichtung")
    if active_references:
        raise CaseNotDueError(
            f"Umlaufmappe {case.id!r} enthält {active_references} Dokument(e) - kein Probevorgang"
        )
    if case.status == "open" and case.process_instance_id:
        raise CaseNotDueError(
            f"Umlaufmappe {case.id!r} hat einen laufenden Prozess - zuerst beenden "
            f"(POST /instances/{case.process_instance_id}/terminate)"
        )


async def list_deletion_register(
    session: AsyncSession, *, case_id: str | None = None
) -> list[CaseDeletionRegisterEntry]:
    query = select(CaseDeletionRegisterEntry)
    if case_id is not None:
        query = query.where(CaseDeletionRegisterEntry.case_id == case_id)
    result = await session.execute(query.order_by(CaseDeletionRegisterEntry.occurred_at.desc()))
    return list(result.scalars().all())


# --- Attribute-level pseudonymization vault (5.2, Phase 58 Session 1) ------


async def pseudonymize_attribute(
    session: AsyncSession,
    case_id: str,
    attribute_name: str,
    *,
    encrypted_value: bytes,
    pseudonymized_by: str,
    reason: str | None,
) -> PseudonymizedAttribute:
    """Mirrors `document_service.repository.pseudonymize_attribute`/
    `folder_service.repository.pseudonymize_attribute` exactly."""
    case = await get_case(session, case_id)
    existing = await session.execute(
        select(PseudonymizedAttribute.id).where(
            PseudonymizedAttribute.case_id == case_id,
            PseudonymizedAttribute.attribute_name == attribute_name,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise AlreadyPseudonymizedError(
            f"Attribut {attribute_name!r} von Umlaufmappe {case_id!r} ist bereits pseudonymisiert"
        )
    vault_entry = PseudonymizedAttribute(
        id=str(uuid.uuid4()),
        case_id=case_id,
        attribute_name=attribute_name,
        encrypted_value=encrypted_value,
        reason=reason,
        pseudonymized_by=pseudonymized_by,
        pseudonymized_at=datetime.now(UTC),
    )
    session.add(vault_entry)
    case.attributes = {
        **case.attributes,
        attribute_name: PSEUDONYMIZED_ATTRIBUTE_PLACEHOLDER,
    }
    await session.flush()
    return vault_entry


async def get_pseudonymized_attribute(
    session: AsyncSession, case_id: str, attribute_name: str
) -> PseudonymizedAttribute:
    result = await session.execute(
        select(PseudonymizedAttribute).where(
            PseudonymizedAttribute.case_id == case_id,
            PseudonymizedAttribute.attribute_name == attribute_name,
        )
    )
    vault_entry = result.scalar_one_or_none()
    if vault_entry is None:
        raise NotFoundError(
            f"Attribut {attribute_name!r} von Umlaufmappe {case_id!r} ist nicht pseudonymisiert"
        )
    return vault_entry


async def mark_revealed(session: AsyncSession, vault_entry_id: str, *, revealed_by: str) -> None:
    vault_entry = await session.get(PseudonymizedAttribute, vault_entry_id)
    if vault_entry is None:
        raise NotFoundError(f"Vault-Eintrag {vault_entry_id!r} unbekannt")
    vault_entry.last_revealed_by = revealed_by
    vault_entry.last_revealed_at = datetime.now(UTC)
    await session.flush()


async def list_pseudonymized_attributes(
    session: AsyncSession, case_id: str
) -> list[PseudonymizedAttribute]:
    result = await session.execute(
        select(PseudonymizedAttribute)
        .where(PseudonymizedAttribute.case_id == case_id)
        .order_by(PseudonymizedAttribute.pseudonymized_at)
    )
    return list(result.scalars().all())
