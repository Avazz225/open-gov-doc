import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from folder_service.document_client import DocumentClient
from folder_service.models import (
    AuditTraceConfig,
    DeletionRegisterEntry,
    Folder,
    FolderDocumentReference,
    FolderTemplate,
    LegalHold,
    PseudonymizedAttribute,
    RetentionConfig,
    TrashConfig,
)
from folder_service.settings import INBOX_FOLDER_ID, OUTBOX_FOLDER_ID, ROOT_FOLDER_ID

_RETENTION_CONFIG_ID = 1
_TRASH_CONFIG_ID = 1

# Attribute-level pseudonymization vault (5.2, Phase 58 Session 1, mirrors
# document-service's ADR 0156).
PSEUDONYMIZED_ATTRIBUTE_PLACEHOLDER = "[PSEUDONYMISIERT]"


class NotFoundError(Exception):
    pass


class FolderNotEmptyError(Exception):
    pass


class AlreadyPseudonymizedError(Exception):
    """An attribute already has an active vault entry (5.2, Phase 58
    Session 1) - mirrors document-service's identically-named error."""


class NotDeletedError(Exception):
    """Restore attempt for a folder that is not actually in the trash
    (5.2, since P7-S1b)."""


class RestorePeriodExpiredError(Exception):
    """The configured trash restore period has already expired (5.2, since
    P7-S1b)."""


class AlreadyReleasedError(Exception):
    """A legal hold has already been released previously (5.2, since
    P7-S1b)."""


async def ensure_root_folder(session: AsyncSession) -> None:
    existing = await session.get(Folder, ROOT_FOLDER_ID)
    if existing is None:
        now = datetime.now(UTC)
        session.add(
            Folder(
                id=ROOT_FOLDER_ID,
                name="Root",
                parent_id=None,
                object_type_id=None,
                attributes={},
                created_by="system",
                created_at=now,
                updated_at=now,
            )
        )
        await session.flush()


async def ensure_special_folders(session: AsyncSession) -> None:
    """Inbox/Outbox (2.5/3.3, P15-S3) - identical idempotency pattern as
    `ensure_root_folder` (get-by-fixed-PK, insert-if-missing), attached
    directly under `root` instead of being root-level themselves, so the
    User UI's normal folder navigation can display them without a special
    case."""
    now = datetime.now(UTC)
    for folder_id, name in ((INBOX_FOLDER_ID, "Posteingang"), (OUTBOX_FOLDER_ID, "Postausgang")):
        existing = await session.get(Folder, folder_id)
        if existing is None:
            session.add(
                Folder(
                    id=folder_id,
                    name=name,
                    parent_id=ROOT_FOLDER_ID,
                    object_type_id=None,
                    attributes={},
                    created_by="system",
                    created_at=now,
                    updated_at=now,
                )
            )
    await session.flush()


async def _get_folder_row(session: AsyncSession, folder_id: str) -> Folder:
    """Raw access without a trash filter - for retention/legal-hold
    operations (5.2, since P7-S1b) that must also work on a folder already
    in the trash (`restore_folder`, among others)."""
    folder = await session.get(Folder, folder_id)
    if folder is None:
        raise NotFoundError(f"folder_id {folder_id!r} unbekannt")
    return folder


async def get_folder(session: AsyncSession, folder_id: str) -> Folder:
    """Treats a soft-deleted folder as non-existent (5.2, since P7-S1b) -
    prevents new children from being created under a folder in the trash,
    or folders being moved there."""
    folder = await _get_folder_row(session, folder_id)
    if folder.deleted_at is not None:
        raise NotFoundError(f"folder_id {folder_id!r} unbekannt")
    return folder


async def get_folder_any_state(session: AsyncSession, folder_id: str) -> Folder:
    """Public counterpart to `get_folder` WITHOUT a trash filter (2.5,
    P15-S1) - for manual deletion-administration deletion, which needs to
    address exactly a folder already in the trash. Pure naming wrapper
    around `_get_folder_row`, so `main.py` does not access a function
    marked as private."""
    return await _get_folder_row(session, folder_id)


async def folder_exists(session: AsyncSession, folder_id: str) -> bool:
    """P64-S1 (4.5): existence check for a `reference_target: "folder"`
    attribute value - deliberately WITHOUT the trash filter `get_folder`
    applies (same "a reference survives the deletion of its original,
    traceably" reasoning `document_service.repository.document_exists`
    gives for the symmetric document case)."""
    try:
        await _get_folder_row(session, folder_id)
        return True
    except NotFoundError:
        return False


async def list_children(session: AsyncSession, folder_id: str) -> list[Folder]:
    await get_folder(session, folder_id)
    result = await session.execute(
        select(Folder)
        .where(Folder.parent_id == folder_id, Folder.deleted_at.is_(None))
        .order_by(Folder.name)
    )
    return list(result.scalars().all())


async def list_active_folders(session: AsyncSession) -> list[Folder]:
    """Every folder not in the trash, root included (P91-S2b's conformity
    report and bulk retype evaluate them against the structure in memory)."""
    result = await session.execute(select(Folder).where(Folder.deleted_at.is_(None)))
    return list(result.scalars().all())


async def folder_types(session: AsyncSession, folder_ids: list[str]) -> dict[str, int | None]:
    """`{id: object_type_id}` of the active folders among `folder_ids`."""
    if not folder_ids:
        return {}
    result = await session.execute(
        select(Folder.id, Folder.object_type_id).where(
            Folder.id.in_(set(folder_ids)), Folder.deleted_at.is_(None)
        )
    )
    return {folder_id: type_id for folder_id, type_id in result.all()}


async def list_active_folders_by_ids(session: AsyncSession, folder_ids: list[str]) -> list[Folder]:
    """The active folders among `folder_ids`, in the given order (P105-S61,
    ADR 0289 Decision 7: the reorganisation's planning reads many at once)."""
    if not folder_ids:
        return []
    result = await session.execute(
        select(Folder).where(Folder.id.in_(set(folder_ids)), Folder.deleted_at.is_(None))
    )
    by_id = {folder.id: folder for folder in result.scalars().all()}
    return [by_id[folder_id] for folder_id in dict.fromkeys(folder_ids) if folder_id in by_id]


async def get_breadcrumb(session: AsyncSession, folder_id: str) -> list[Folder]:
    """Ancestor chain from `root` down to (and including) `folder_id`,
    root-first (Phase 79 Session 1, ADR 0015's own long-standing "Open
    Points" gap) - only direct children were retrievable before this,
    blocking deep-linking to an unexpanded folder in `user-ui`'s tree view
    (the tree can't know which ancestors to expand without walking up
    itself, one request per level). Walks `parent_id` one row at a time
    (mirrors `list_active_subtree_ids`'s BFS-by-frontier shape, just
    upward and single-chain instead of downward and fan-out) - a folder
    tree has no bound on depth, so this is unavoidably O(depth) round
    trips, but depth is realistically small (a handful of levels) compared
    to the O(N)-in-item-count problems this same phase's P79-S2 fixes."""
    folder = await get_folder(session, folder_id)
    chain = [folder]
    current = folder
    while current.parent_id is not None:
        current = await get_folder(session, current.parent_id)
        chain.append(current)
    chain.reverse()
    return chain


async def create_folder(
    session: AsyncSession,
    *,
    name: str,
    parent_id: str,
    object_type_id: int | None,
    attributes: dict,
    created_by: str,
) -> Folder:
    await get_folder(session, parent_id)  # 404 if parent folder is unknown/deleted

    now = datetime.now(UTC)
    folder = Folder(
        id=str(uuid.uuid4()),
        name=name,
        parent_id=parent_id,
        object_type_id=object_type_id,
        attributes=attributes,
        created_by=created_by,
        created_at=now,
        updated_at=now,
    )
    session.add(folder)
    await session.flush()
    return folder


async def update_folder(
    session: AsyncSession,
    folder_id: str,
    *,
    name: str | None,
    new_parent_id: str | None,
    attributes: dict | None,
) -> tuple[Folder, bool]:
    """Updates name/attributes and optionally the parent folder (move).
    Returns whether the parent folder actually changed, so the caller only
    publishes a ``.resource.moved`` event in that case."""
    folder = await get_folder(session, folder_id)
    moved = False

    if new_parent_id is not None and new_parent_id != folder.parent_id:
        await check_move_target(session, folder_id, new_parent_id)
        folder.parent_id = new_parent_id
        moved = True

    if name is not None:
        folder.name = name
    if attributes is not None:
        folder.attributes = attributes

    folder.updated_at = datetime.now(UTC)
    await session.flush()
    return folder, moved


async def check_move_target(session: AsyncSession, folder_id: str, new_parent_id: str) -> None:
    """Raises ``ValueError`` when ``new_parent_id`` is the folder itself or one
    of its descendants, ``NotFoundError`` when the target doesn't exist.
    Factored out of `update_folder` (P105-S61, ADR 0289 Decision 7) so the
    reorganisation's dry run checks a move by exactly the same rule without
    performing it."""
    # Bugfix (Post-Roadmap Phase 38 Session 1): the old check only caught the
    # direct self-parent case (`new_parent_id == folder_id`) - moving a folder
    # under one of its own DEEPER descendants (e.g. A -> B -> A) was not
    # rejected at all, silently creating a cycle that makes every folder in it
    # permanently undeletable (`delete_folder`'s emptiness check walks
    # `parent_id` links that now loop forever) and unreachable via any
    # root-anchored tree walk. `list_active_subtree_ids` already computes
    # `folder_id` plus every active descendant - reused here instead of a new,
    # separate ancestor-walk, since checking "is the target already inside my
    # own subtree" is equivalent and the helper already exists for the trash
    # cascade. Includes `folder_id` itself as the first element, so this one
    # check also subsumes the old self-parent case.
    if new_parent_id in await list_active_subtree_ids(session, folder_id):
        raise ValueError(
            f"Ordner {folder_id!r} kann nicht nach {new_parent_id!r} verschoben werden - "
            "das Ziel ist der Ordner selbst oder einer seiner eigenen Unterordner (Zyklus)"
        )
    await get_folder(session, new_parent_id)


async def delete_folder(session: AsyncSession, folder_id: str) -> None:
    """Immediate hard delete - remains as a fallback for already-empty
    cases that never had retention applied (see `soft_delete_folder` for
    the regular trash path, since P7-S1b). Removes dependent hand-folder
    reference rows first (14.2, post-roadmap phase 31 session 7, ADR 0118)
    - found live during this session's own verification: an active
    reference otherwise violates `folder_document_reference`'s FK on
    `folder.folder.id` (`IntegrityError`/`500`), the same class of
    dependent-row cleanup `hard_delete_folder` below already does for
    `legal_hold`."""
    folder = await get_folder(session, folder_id)
    children = await list_children(session, folder_id)
    if children:
        raise FolderNotEmptyError(f"Ordner {folder_id!r} enthält noch {len(children)} Unterordner")
    for reference in await _list_document_references_raw(session, folder_id):
        await session.delete(reference)
    await session.flush()
    await session.delete(folder)
    await session.flush()


# --- Retention/legal hold/forced deletion for folders (5.2/5.2a, since P7-S1b) ---


async def list_active_subtree_ids(session: AsyncSession, folder_id: str) -> list[str]:
    """Folder ID + all active (not already deleted) descendants across any
    number of levels - basis for the trash cascade, as well as for which
    folder IDs are queried for active documents during the not-empty check
    before a forced deletion (see `document_client.count_active`)."""
    ids = [folder_id]
    frontier = [folder_id]
    while frontier:
        result = await session.execute(
            select(Folder.id).where(Folder.parent_id.in_(frontier), Folder.deleted_at.is_(None))
        )
        children = [row[0] for row in result.all()]
        ids.extend(children)
        frontier = children
    return ids


async def list_subtree_ids_with_deleted(session: AsyncSession, folder_id: str) -> list[str]:
    """Like `list_active_subtree_ids`, but trashed folders included (P102-S7,
    ADR 0278): their documents still occupy storage until purged."""
    ids = [folder_id]
    frontier = [folder_id]
    while frontier:
        result = await session.execute(select(Folder.id).where(Folder.parent_id.in_(frontier)))
        children = [row[0] for row in result.all()]
        ids.extend(children)
        frontier = children
    return ids


async def has_any_child_folder_row(session: AsyncSession, folder_id: str) -> bool:
    """Not-empty check before forced deletion, part 2 (5.2a, since P7-S1b) -
    unlike `list_active_subtree_ids`, deliberately WITHOUT a `deleted_at`
    filter: a subfolder that is already soft-deleted (but not yet
    physically cleaned up via trash expiry) is still present as a DB row
    and references this folder via FK (`parent_id`) - physically removing
    the parent folder would otherwise fail with a `ForeignKeyViolation`
    (found live during the P7-S1b smoke test, see PROGRESS.md).
    Deliberately no automatic cascading cleanup of a subfolder already in
    the trash - it still has its own, independent restore period."""
    result = await session.execute(select(Folder.id).where(Folder.parent_id == folder_id).limit(1))
    return result.scalar_one_or_none() is not None


async def soft_delete_folder(
    session: AsyncSession, folder_id: str, *, deleted_by: str, document_client: DocumentClient
) -> Folder:
    """Trash path (5.2, since P7-S1b) - cascades over the entire active
    subtree: subfolders are soft-deleted directly here, contained documents
    via a synchronous call to `document-service` (see `document_client.py`).
    Subfolders already independently deleted remain untouched - otherwise
    their `deleted_via_folder_id` would be incorrectly overwritten and they
    would be retrieved again on a future restore of this folder, even
    though they were deleted independently."""
    folder = await get_folder(session, folder_id)
    subtree_ids = await list_active_subtree_ids(session, folder_id)
    now = datetime.now(UTC)
    for subtree_id in subtree_ids:
        node = await session.get(Folder, subtree_id)
        node.deleted_at = now
        node.deleted_by = deleted_by
        node.updated_at = now
        if subtree_id != folder_id:
            node.deleted_via_folder_id = folder_id
    await session.flush()
    await document_client.cascade_trash(subtree_ids, via_folder_id=folder_id, deleted_by=deleted_by)
    return folder


async def restore_folder(
    session: AsyncSession, folder_id: str, *, document_client: DocumentClient, restored_by: str
) -> Folder:
    """Trash restore (5.2, since P7-S1b) - restores the folder itself as
    well as all subfolders/documents that were deleted via cascade through
    it, only within the configured retention period."""
    folder = await _get_folder_row(session, folder_id)
    if folder.deleted_at is None:
        raise NotDeletedError(f"Ordner {folder_id!r} ist nicht gelöscht")
    config = await get_trash_config(session)
    deadline = folder.deleted_at + timedelta(days=config.restore_period_days)
    if datetime.now(UTC) > deadline:
        raise RestorePeriodExpiredError(
            f"Wiederherstellungsfrist ({config.restore_period_days} Tage) ist abgelaufen"
        )
    now = datetime.now(UTC)
    folder.deleted_at = None
    folder.deleted_by = None
    folder.deleted_via_folder_id = None
    folder.updated_at = now

    result = await session.execute(select(Folder).where(Folder.deleted_via_folder_id == folder_id))
    for cascaded in result.scalars().all():
        cascaded.deleted_at = None
        cascaded.deleted_by = None
        cascaded.deleted_via_folder_id = None
        cascaded.updated_at = now
    await session.flush()

    await document_client.cascade_restore(folder_id, restored_by=restored_by)
    return folder


async def list_deleted_folders(
    session: AsyncSession, *, parent_id: str | None = None, deleted_by: str | None = None
) -> list[Folder]:
    """Trash contents (5.2, since P7-S1b; extended with a `deleted_by`
    filter since P15-S1). Without `parent_id`, this returns the
    installation-wide trash (personal trash/deletion-administration view,
    2.5) instead of only that of a single folder."""
    query = select(Folder).where(Folder.deleted_at.isnot(None))
    if parent_id is not None:
        query = query.where(Folder.parent_id == parent_id)
    if deleted_by is not None:
        query = query.where(Folder.deleted_by == deleted_by)
    result = await session.execute(query.order_by(Folder.name))
    return list(result.scalars().all())


async def hard_delete_folder(session: AsyncSession, folder_id: str) -> None:
    """Complete, irrecoverable removal (5.2a, since P7-S1b) - first removes
    the legal-hold history so that the FK constraint is not violated (same
    interim-flush pattern as
    `document_service.repository.hard_delete_document`). Since post-roadmap
    phase 31 session 7 (ADR 0118), also removes hand-folder reference rows
    the same way - see `delete_folder` above for how this was found. Since
    Phase 58 Session 1, also removes the pseudonymization vault the same
    way (mirrors document-service's own ADR 0169 fix for the identical FK
    shape - no `ondelete=` clause, so a folder with vault entries would
    otherwise hit a real Postgres FK violation right here)."""
    folder = await _get_folder_row(session, folder_id)
    for hold in await list_holds(session, folder_id):
        await session.delete(hold)
    for reference in await _list_document_references_raw(session, folder_id):
        await session.delete(reference)
    for vault_entry in await list_pseudonymized_attributes(session, folder_id):
        await session.delete(vault_entry)
    await session.flush()
    await session.delete(folder)
    await session.flush()


async def set_retention(
    session: AsyncSession,
    folder_id: str,
    *,
    retention_until: datetime | None,
    full_deletion: bool,
    reason: str | None,
    notify_email: str | None = None,
    retention_pseudonymize: bool = False,
) -> Folder:
    folder = await _get_folder_row(session, folder_id)
    folder.retention_until = retention_until
    folder.full_deletion = full_deletion
    folder.retention_pseudonymize = retention_pseudonymize
    folder.pending_deletion_reason = reason
    folder.reminder_notify_email = notify_email
    folder.deletion_reminder_sent_at = None
    folder.force_delete_approval_requested_at = None
    folder.updated_at = datetime.now(UTC)
    await session.flush()
    return folder


async def mark_retention_pseudonymized(session: AsyncSession, folder_id: str) -> Folder:
    """Clears `retention_until`/`retention_pseudonymize` once the automatic
    trigger has run (5.2, Phase 58 Session 1) - mirrors
    `document_service.repository.mark_retention_pseudonymized`."""
    folder = await _get_folder_row(session, folder_id)
    folder.retention_until = None
    folder.retention_pseudonymize = False
    folder.updated_at = datetime.now(UTC)
    await session.flush()
    return folder


async def pseudonymize_attribute(
    session: AsyncSession,
    folder_id: str,
    attribute_name: str,
    *,
    encrypted_value: bytes,
    pseudonymized_by: str,
    reason: str | None,
) -> PseudonymizedAttribute:
    """Mirrors `document_service.repository.pseudonymize_attribute`
    exactly (5.2, Phase 58 Session 1)."""
    folder = await _get_folder_row(session, folder_id)
    existing = await session.execute(
        select(PseudonymizedAttribute.id).where(
            PseudonymizedAttribute.folder_id == folder_id,
            PseudonymizedAttribute.attribute_name == attribute_name,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise AlreadyPseudonymizedError(
            f"Attribut {attribute_name!r} von Ordner {folder_id!r} ist bereits pseudonymisiert"
        )
    vault_entry = PseudonymizedAttribute(
        id=str(uuid.uuid4()),
        folder_id=folder_id,
        attribute_name=attribute_name,
        encrypted_value=encrypted_value,
        reason=reason,
        pseudonymized_by=pseudonymized_by,
        pseudonymized_at=datetime.now(UTC),
    )
    session.add(vault_entry)
    folder.attributes = {
        **folder.attributes,
        attribute_name: PSEUDONYMIZED_ATTRIBUTE_PLACEHOLDER,
    }
    folder.updated_at = datetime.now(UTC)
    await session.flush()
    return vault_entry


async def get_pseudonymized_attribute(
    session: AsyncSession, folder_id: str, attribute_name: str
) -> PseudonymizedAttribute:
    result = await session.execute(
        select(PseudonymizedAttribute).where(
            PseudonymizedAttribute.folder_id == folder_id,
            PseudonymizedAttribute.attribute_name == attribute_name,
        )
    )
    vault_entry = result.scalar_one_or_none()
    if vault_entry is None:
        raise NotFoundError(
            f"Attribut {attribute_name!r} von Ordner {folder_id!r} ist nicht pseudonymisiert"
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
    session: AsyncSession, folder_id: str
) -> list[PseudonymizedAttribute]:
    result = await session.execute(
        select(PseudonymizedAttribute)
        .where(PseudonymizedAttribute.folder_id == folder_id)
        .order_by(PseudonymizedAttribute.pseudonymized_at)
    )
    return list(result.scalars().all())


async def add_document_reference(
    session: AsyncSession, folder_id: str, *, document_id: str, added_by: str
) -> FolderDocumentReference:
    """Hand folder (14.2, post-roadmap phase 31 session 7, ADR 0118) - no
    uniqueness check, same permissive precedent as case-service's
    `add_document_reference` (the same document may be referenced twice;
    harmless, and not worth a new constraint this feature didn't ask for)."""
    await get_folder(session, folder_id)
    reference = FolderDocumentReference(
        folder_id=folder_id, document_id=document_id, added_by=added_by, added_at=datetime.now(UTC)
    )
    session.add(reference)
    await session.flush()
    return reference


async def remove_document_reference(
    session: AsyncSession, folder_id: str, document_id: str, *, removed_by: str
) -> FolderDocumentReference:
    await get_folder(session, folder_id)
    result = await session.execute(
        select(FolderDocumentReference).where(
            FolderDocumentReference.folder_id == folder_id,
            FolderDocumentReference.document_id == document_id,
            FolderDocumentReference.removed_at.is_(None),
        )
    )
    reference = result.scalars().first()
    if reference is None:
        raise NotFoundError(f"Aktive Referenz auf {document_id!r} in {folder_id!r} unbekannt")
    reference.removed_by = removed_by
    reference.removed_at = datetime.now(UTC)
    await session.flush()
    return reference


async def _list_document_references_raw(
    session: AsyncSession, folder_id: str
) -> list[FolderDocumentReference]:
    """No existence check, unlike `list_document_references` below - for
    `delete_folder`/`hard_delete_folder`'s dependent-row cleanup, which must
    also work on a folder already soft-deleted (trash-filtered `get_folder`
    would otherwise raise `NotFoundError` on exactly the folders these two
    are meant to finish removing). Same no-existence-check shape as
    `list_holds` above, which this mirrors."""
    result = await session.execute(
        select(FolderDocumentReference).where(FolderDocumentReference.folder_id == folder_id)
    )
    return list(result.scalars().all())


async def list_document_references(
    session: AsyncSession, folder_id: str
) -> list[FolderDocumentReference]:
    await get_folder(session, folder_id)
    result = await session.execute(
        select(FolderDocumentReference)
        .where(FolderDocumentReference.folder_id == folder_id)
        .order_by(FolderDocumentReference.added_at)
    )
    return list(result.scalars().all())


async def create_legal_hold(
    session: AsyncSession, folder_id: str, *, set_by: str, reason: str | None
) -> LegalHold:
    await _get_folder_row(session, folder_id)
    hold = LegalHold(
        id=str(uuid.uuid4()),
        folder_id=folder_id,
        reason=reason,
        set_by=set_by,
        set_at=datetime.now(UTC),
    )
    session.add(hold)
    await session.flush()
    return hold


async def release_legal_hold(session: AsyncSession, hold_id: str, *, released_by: str) -> LegalHold:
    hold = await session.get(LegalHold, hold_id)
    if hold is None:
        raise NotFoundError(f"Legal Hold {hold_id!r} unbekannt")
    if hold.released_at is not None:
        raise AlreadyReleasedError(f"Legal Hold {hold_id!r} wurde bereits aufgehoben")
    hold.released_by = released_by
    hold.released_at = datetime.now(UTC)
    await session.flush()
    return hold


async def list_holds(
    session: AsyncSession, folder_id: str, *, active_only: bool = False
) -> list[LegalHold]:
    query = select(LegalHold).where(LegalHold.folder_id == folder_id)
    if active_only:
        query = query.where(LegalHold.released_at.is_(None))
    result = await session.execute(query.order_by(LegalHold.set_at.desc()))
    return list(result.scalars().all())


async def has_active_hold(session: AsyncSession, folder_id: str) -> bool:
    result = await session.execute(
        select(LegalHold.id)
        .where(LegalHold.folder_id == folder_id, LegalHold.released_at.is_(None))
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def create_deletion_register_entry(
    session: AsyncSession,
    folder_id: str,
    *,
    trigger: str,
    reason: str | None,
    triggered_by: str | None,
) -> DeletionRegisterEntry:
    entry = DeletionRegisterEntry(
        id=str(uuid.uuid4()),
        folder_id=folder_id,
        trigger=trigger,
        reason=reason,
        triggered_by=triggered_by,
        occurred_at=datetime.now(UTC),
    )
    session.add(entry)
    await session.flush()
    return entry


async def list_deletion_register(
    session: AsyncSession, *, folder_id: str | None = None
) -> list[DeletionRegisterEntry]:
    query = select(DeletionRegisterEntry)
    if folder_id is not None:
        query = query.where(DeletionRegisterEntry.folder_id == folder_id)
    result = await session.execute(query.order_by(DeletionRegisterEntry.occurred_at.desc()))
    return list(result.scalars().all())


async def get_retention_config(session: AsyncSession) -> RetentionConfig:
    config = await session.get(RetentionConfig, _RETENTION_CONFIG_ID)
    if config is None:
        config = RetentionConfig(
            id=_RETENTION_CONFIG_ID,
            deletion_reason_required=False,
            reminder_lead_days=None,
            deletion_reason_catalog=[],
            updated_at=datetime.now(UTC),
        )
        session.add(config)
        await session.flush()
    return config


async def update_retention_config(
    session: AsyncSession,
    *,
    deletion_reason_required: bool,
    reminder_lead_days: int | None,
    deletion_reason_catalog: list[str],
) -> RetentionConfig:
    config = await get_retention_config(session)
    config.deletion_reason_required = deletion_reason_required
    config.reminder_lead_days = reminder_lead_days
    config.deletion_reason_catalog = deletion_reason_catalog
    config.updated_at = datetime.now(UTC)
    await session.flush()
    return config


async def get_trash_config(session: AsyncSession) -> TrashConfig:
    config = await session.get(TrashConfig, _TRASH_CONFIG_ID)
    if config is None:
        config = TrashConfig(
            id=_TRASH_CONFIG_ID, restore_period_days=30, updated_at=datetime.now(UTC)
        )
        session.add(config)
        await session.flush()
    return config


async def update_trash_config(session: AsyncSession, *, restore_period_days: int) -> TrashConfig:
    config = await get_trash_config(session)
    config.restore_period_days = restore_period_days
    config.updated_at = datetime.now(UTC)
    await session.flush()
    return config


_AUDIT_TRACE_CONFIG_ID = 1


async def get_audit_trace_config(session: AsyncSession) -> AuditTraceConfig:
    """Reads the (single) `folder.viewed` logging-depth row, creating it
    with the default (on) if it was never saved before (P71-S2, same
    lazy-seed pattern as `get_trash_config` above)."""
    config = await session.get(AuditTraceConfig, _AUDIT_TRACE_CONFIG_ID)
    if config is None:
        config = AuditTraceConfig(
            id=_AUDIT_TRACE_CONFIG_ID, log_viewed=True, updated_at=datetime.now(UTC)
        )
        session.add(config)
        await session.flush()
    return config


async def update_audit_trace_config(session: AsyncSession, *, log_viewed: bool) -> AuditTraceConfig:
    config = await get_audit_trace_config(session)
    config.log_viewed = log_viewed
    config.updated_at = datetime.now(UTC)
    await session.flush()
    return config


async def list_due_for_reminder(session: AsyncSession, *, lead_days: int) -> list[Folder]:
    threshold = datetime.now(UTC) + timedelta(days=lead_days)
    result = await session.execute(
        select(Folder).where(
            Folder.retention_until.isnot(None),
            Folder.retention_until <= threshold,
            Folder.deleted_at.is_(None),
            Folder.deletion_reminder_sent_at.is_(None),
        )
    )
    candidates = list(result.scalars().all())
    return [f for f in candidates if not await has_active_hold(session, f.id)]


async def list_due_for_retention_action(session: AsyncSession) -> list[Folder]:
    now = datetime.now(UTC)
    result = await session.execute(
        select(Folder).where(
            Folder.retention_until.isnot(None),
            Folder.retention_until <= now,
            Folder.deleted_at.is_(None),
        )
    )
    candidates = list(result.scalars().all())
    return [f for f in candidates if not await has_active_hold(session, f.id)]


async def folder_depth(session: AsyncSession, folder: Folder) -> int:
    """Number of ancestors up to the root (cycle-safe)."""
    depth = 0
    seen = {folder.id}
    parent_id = folder.parent_id
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        parent = await session.get(Folder, parent_id)
        if parent is None:
            break
        depth += 1
        parent_id = parent.parent_id
    return depth


async def order_deepest_first(session: AsyncSession, folders: list[Folder]) -> list[Folder]:
    """Children before their parents (P98-S1), for bottom-up removal."""
    depths = {folder.id: await folder_depth(session, folder) for folder in folders}
    return sorted(folders, key=lambda folder: (-depths[folder.id], folder.id))


async def list_expired_trash(session: AsyncSession, *, restore_period_days: int) -> list[Folder]:
    deadline = datetime.now(UTC) - timedelta(days=restore_period_days)
    result = await session.execute(
        select(Folder).where(Folder.deleted_at.isnot(None), Folder.deleted_at <= deadline)
    )
    candidates = list(result.scalars().all())
    return [f for f in candidates if not await has_active_hold(session, f.id)]


# --- Structure templates (2.5/7.3, since P15-S6) ---


async def _build_structure_node(session: AsyncSession, folder_id: str) -> dict:
    folder = await get_folder(session, folder_id)
    children = await list_children(session, folder_id)
    return {
        "name": folder.name,
        "object_type_id": folder.object_type_id,
        "children": [await _build_structure_node(session, child.id) for child in children],
    }


async def build_template_structure(session: AsyncSession, folder_id: str) -> dict:
    """Captures the active subtree starting at `folder_id` as a nested
    structure tree (2.5/7.3, P15-S6) - only name/`object_type_id` per node,
    deliberately no attribute values (skeleton, see ADR 0056).
    `list_children` already excludes soft-deleted subfolders."""
    return await _build_structure_node(session, folder_id)


async def create_template(
    session: AsyncSession, *, name: str, description: str | None, structure: dict, created_by: str
) -> FolderTemplate:
    template = FolderTemplate(
        id=str(uuid.uuid4()),
        name=name,
        description=description,
        structure=structure,
        created_by=created_by,
        created_at=datetime.now(UTC),
    )
    session.add(template)
    await session.flush()
    return template


async def list_templates(session: AsyncSession) -> list[FolderTemplate]:
    result = await session.execute(select(FolderTemplate).order_by(FolderTemplate.name))
    return list(result.scalars().all())


async def get_template(session: AsyncSession, template_id: str) -> FolderTemplate:
    template = await session.get(FolderTemplate, template_id)
    if template is None:
        raise NotFoundError(f"folder_template_id {template_id!r} unbekannt")
    return template


async def delete_template(session: AsyncSession, template_id: str) -> None:
    template = await get_template(session, template_id)
    await session.delete(template)
    await session.flush()


async def _apply_structure_node(
    session: AsyncSession, node: dict, *, parent_id: str, created_by: str
) -> list[Folder]:
    folder = await create_folder(
        session,
        name=node["name"],
        parent_id=parent_id,
        object_type_id=node.get("object_type_id"),
        attributes={},
        created_by=created_by,
    )
    created = [folder]
    for child in node.get("children", []):
        created.extend(
            await _apply_structure_node(session, child, parent_id=folder.id, created_by=created_by)
        )
    return created


async def apply_template(
    session: AsyncSession, template: FolderTemplate, *, target_parent_id: str, created_by: str
) -> list[Folder]:
    """Applies a structure template below `target_parent_id` (2.5/7.3,
    P15-S6) - creates a real folder for each node via the regular
    `create_folder` base function, deliberately WITHOUT the object-type
    validation from `main.py`'s `_validate_against_object_type` (skeleton:
    required attributes are naturally not yet populated at application
    time, they are only checked later when filled in via PATCH - see
    ADR 0056). Returns all newly created folders, root of the applied
    subtree first."""
    await get_folder(session, target_parent_id)  # 404 if target is unknown/deleted
    return await _apply_structure_node(
        session, template.structure, parent_id=target_parent_id, created_by=created_by
    )
