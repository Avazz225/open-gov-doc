import uuid
from datetime import UTC, datetime, timedelta

import pytest
from document_service import repository


async def _make_document(session, **overrides):
    payload = {
        "document_id": str(uuid.uuid4()),
        "title": "Vertrag",
        "filename": "vertrag.pdf",
        "content_type": "application/pdf",
        "size_bytes": 10,
        "checksum_sha256": "a" * 64,
        "storage_object_key": "documents/x/aaaa",
        "folder_id": None,
        "object_type_id": None,
        "attributes": {},
        "created_by": "alice",
    }
    payload.update(overrides)
    return await repository.create_document(session, **payload)


async def test_create_document_creates_first_version(session):
    document = await _make_document(session)

    assert document.current_version_number == 1
    versions = await repository.list_versions(session, document.id)
    assert len(versions) == 1
    assert versions[0].version_number == 1
    assert versions[0].is_conflict is False


async def test_get_document_unknown_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.get_document(session, "does-not-exist")


async def test_delete_document_sets_deleted_at(session):
    document = await _make_document(session)
    deleted = await repository.delete_document(session, document.id, deleted_by="bob")
    assert deleted.deleted_at is not None


async def test_update_document_metadata_changes_title_and_attributes(session):
    document = await _make_document(session, attributes={"a": 1})

    updated = await repository.update_document_metadata(
        session, document.id, title="Neuer Titel", attributes={"a": 2}
    )

    assert updated.title == "Neuer Titel"
    assert updated.attributes == {"a": 2}


async def test_update_document_metadata_partial_update_keeps_other_field(session):
    document = await _make_document(session, title="Original", attributes={"a": 1})

    updated = await repository.update_document_metadata(
        session, document.id, title=None, attributes={"a": 2}
    )

    assert updated.title == "Original"
    assert updated.attributes == {"a": 2}


async def test_update_document_metadata_unknown_document_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.update_document_metadata(
            session, "does-not-exist", title="x", attributes=None
        )


async def test_update_document_metadata_moves_folder_when_given(session):
    document = await _make_document(session, folder_id="root")

    updated = await repository.update_document_metadata(
        session, document.id, title=None, attributes=None, folder_id="ziel-ordner"
    )

    assert updated.folder_id == "ziel-ordner"


async def test_update_document_metadata_keeps_folder_when_not_given(session):
    document = await _make_document(session, folder_id="root")

    updated = await repository.update_document_metadata(
        session, document.id, title="Neuer Titel", attributes=None
    )

    assert updated.folder_id == "root"


async def test_create_document_without_draft_is_registered_immediately(session):
    document = await _make_document(session)
    assert document.registered_at is not None


async def test_create_document_as_draft_has_no_registered_at(session):
    document = await _make_document(session, draft=True)
    assert document.registered_at is None


async def test_register_document_sets_registered_at_and_kennzeichen(session):
    document = await _make_document(session, draft=True, attributes={"foo": "bar"})
    assert document.registered_at is None

    registered = await repository.register_document(session, document.id, kennzeichen="2026-001")

    assert registered.registered_at is not None
    assert registered.attributes == {"foo": "bar", "Kennzeichen": "2026-001"}


async def test_register_document_without_kennzeichen_still_sets_registered_at(session):
    """No generator configured for the document's object type (post-roadmap
    phase 31 session 2) - same "204/no kennzeichen at all" outcome as an
    unregistered document ever getting one at creation time."""
    document = await _make_document(session, draft=True)

    registered = await repository.register_document(session, document.id, kennzeichen=None)

    assert registered.registered_at is not None
    assert "Kennzeichen" not in registered.attributes


async def test_register_already_registered_document_raises(session):
    document = await _make_document(session)  # not a draft - already registered

    with pytest.raises(repository.AlreadyRegisteredError):
        await repository.register_document(session, document.id, kennzeichen="2026-002")


async def test_register_unknown_document_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.register_document(session, "does-not-exist", kennzeichen=None)


# --- Classification level (post-roadmap phase 31 session 3, ADR 0114) -----


async def test_create_document_with_classification_level_seeds_first_version(session):
    document = await _make_document(session, classification_level="VS-NfD")
    assert document.classification_level == "VS-NfD"

    versions = await repository.list_versions(session, document.id)
    assert versions[0].classification_level == "VS-NfD"


async def test_create_document_without_classification_level_is_unclassified(session):
    document = await _make_document(session)
    assert document.classification_level is None


async def test_set_classification_level_raises_from_unclassified(session):
    document = await _make_document(session)

    updated = await repository.set_classification_level(
        session, document.id, classification_level="VS-NfD"
    )

    assert updated.classification_level == "VS-NfD"


async def test_set_classification_level_raises_between_levels(session):
    document = await _make_document(session, classification_level="VS-NfD")

    updated = await repository.set_classification_level(
        session, document.id, classification_level="GEHEIM"
    )

    assert updated.classification_level == "GEHEIM"


async def test_set_classification_level_same_level_is_idempotent(session):
    document = await _make_document(session, classification_level="GEHEIM")

    updated = await repository.set_classification_level(
        session, document.id, classification_level="GEHEIM"
    )

    assert updated.classification_level == "GEHEIM"


async def test_set_classification_level_rejects_downgrade(session):
    document = await _make_document(session, classification_level="GEHEIM")

    with pytest.raises(repository.ClassificationDowngradeError):
        await repository.set_classification_level(
            session, document.id, classification_level="VS-NfD"
        )

    refreshed = await repository.get_document(session, document.id)
    assert refreshed.classification_level == "GEHEIM"


async def test_set_classification_level_unknown_document_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.set_classification_level(
            session, "does-not-exist", classification_level="VS-NfD"
        )


async def test_checkin_version_snapshots_current_classification_level(session):
    """A raise applied AFTER creation is reflected in the next check-in's
    snapshot - the version does not just copy the object-type seed again."""
    document = await _make_document(session, classification_level="VS-NfD")
    await repository.set_classification_level(session, document.id, classification_level="GEHEIM")

    version, _ = await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/cccc",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=20,
        checksum_sha256="c" * 64,
        created_by="alice",
    )

    assert version.classification_level == "GEHEIM"

    versions = await repository.list_versions(session, document.id)
    # Version 1's already-recorded snapshot is untouched by the later raise.
    assert versions[0].classification_level == "VS-NfD"
    assert versions[1].classification_level == "GEHEIM"


async def test_list_deleted_documents_classified_filter(session):
    classified = await _make_document(
        session, document_id="classified-doc", classification_level="VS-NfD"
    )
    unclassified = await _make_document(session, document_id="unclassified-doc")
    await repository.delete_document(session, classified.id, deleted_by="alice")
    await repository.delete_document(session, unclassified.id, deleted_by="alice")

    classified_only = await repository.list_deleted_documents(session, classified=True)
    unclassified_only = await repository.list_deleted_documents(session, classified=False)

    assert [d.id for d in classified_only] == ["classified-doc"]
    assert [d.id for d in unclassified_only] == ["unclassified-doc"]


async def test_checkin_normal_advances_current_version(session):
    document = await _make_document(session)

    version, is_conflict = await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/bbbb",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=20,
        checksum_sha256="b" * 64,
        created_by="alice",
    )

    assert is_conflict is False
    assert version.version_number == 2
    refreshed = await repository.get_document(session, document.id)
    assert refreshed.current_version_number == 2


async def test_checkin_stale_base_creates_conflict_copy(session):
    document = await _make_document(session)
    # Bob checkt normal ein, während Alice (fiktiv) noch auf Version 1 sitzt.
    await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/bbbb",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=20,
        checksum_sha256="b" * 64,
        created_by="bob",
    )

    version, is_conflict = await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/cccc",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=30,
        checksum_sha256="c" * 64,
        created_by="alice",
    )

    assert is_conflict is True
    assert version.version_number == 3
    assert "_conflict_alice_" in version.filename
    refreshed = await repository.get_document(session, document.id)
    # Konfliktkopie bewegt den Hauptversions-Zeiger nicht.
    assert refreshed.current_version_number == 2


async def test_acquire_lock_conflict(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )

    with pytest.raises(repository.LockConflictError):
        await repository.acquire_lock(
            session, document.id, locked_by="bob", session_id="s2", timeout_seconds=60
        )


async def test_same_holder_can_renew_lock(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )
    renewed = await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=120
    )
    assert renewed.locked_by == "alice"


async def test_release_lock_wrong_holder_raises(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )
    with pytest.raises(repository.LockNotHeldError):
        await repository.release_lock(session, document.id, released_by="bob")


async def test_release_lock_is_idempotent_when_no_lock(session):
    document = await _make_document(session)
    await repository.release_lock(session, document.id, released_by="alice")  # darf nicht werfen


async def test_checkin_blocked_by_other_users_lock(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )

    with pytest.raises(repository.LockConflictError):
        await repository.checkin_version(
            session,
            document.id,
            expected_base_version_number=1,
            storage_object_key="documents/x/dddd",
            filename="vertrag.pdf",
            content_type="application/pdf",
            size_bytes=20,
            checksum_sha256="d" * 64,
            created_by="bob",
        )


async def test_checkin_by_lock_holder_releases_lock(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )

    await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/eeee",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=20,
        checksum_sha256="e" * 64,
        created_by="alice",
    )

    assert await repository.get_lock(session, document.id) is None


async def test_force_release_lock_returns_original_holder(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )

    original = await repository.force_release_lock(session, document.id)

    assert original.locked_by == "alice"
    assert await repository.get_lock(session, document.id) is None


async def test_force_unlock_then_conflicting_checkin_becomes_conflict_copy(session):
    """Der zentrale Force-Unlock-Ablauf aus 4.2: Alice sperrt, Admin hebt die
    Sperre administrativ auf, Bob checkt regulär ein (wird neue Hauptversion),
    Alice versucht danach ebenfalls einzuchecken - ihr Stand basiert auf der
    inzwischen überholten Version 1 und landet als Konfliktkopie, statt Bobs
    Version stillschweigend zu überschreiben."""
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )

    await repository.force_release_lock(session, document.id)

    await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/ffff",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=20,
        checksum_sha256="f" * 64,
        created_by="bob",
    )

    version, is_conflict = await repository.checkin_version(
        session,
        document.id,
        expected_base_version_number=1,
        storage_object_key="documents/x/gggg",
        filename="vertrag.pdf",
        content_type="application/pdf",
        size_bytes=25,
        checksum_sha256="g" * 64,
        created_by="alice",
    )

    assert is_conflict is True
    assert "_conflict_alice_" in version.filename
    refreshed = await repository.get_document(session, document.id)
    assert refreshed.current_version_number == 2  # Bobs Version bleibt aktuell


async def test_get_upload_config_defaults_to_no_restriction(session):
    config = await repository.get_upload_config(session)

    assert config.allowed_content_types == []


async def test_update_upload_config_persists_values(session):
    updated = await repository.update_upload_config(
        session, allowed_content_types=["application/pdf", "text/plain"]
    )
    await session.commit()

    assert updated.allowed_content_types == ["application/pdf", "text/plain"]

    fetched = await repository.get_upload_config(session)
    assert fetched.allowed_content_types == ["application/pdf", "text/plain"]


# --- Forensik-Trace: Audit-Tiefe (5.4b, seit P7-S2c) -----------------------


async def test_get_audit_trace_config_defaults_to_logging_everything(session):
    config = await repository.get_audit_trace_config(session)

    assert config.log_viewed is True
    assert config.log_downloaded is True


async def test_update_audit_trace_config_persists_values(session):
    updated = await repository.update_audit_trace_config(
        session, log_viewed=False, log_downloaded=True
    )
    await session.commit()

    assert updated.log_viewed is False
    assert updated.log_downloaded is True

    fetched = await repository.get_audit_trace_config(session)
    assert fetched.log_viewed is False


async def test_upsert_role_override_creates_and_updates(session):
    created = await repository.upsert_role_override(
        session, "auditor", log_viewed=True, log_downloaded=None
    )
    await session.commit()
    assert created.role == "auditor"
    assert created.log_viewed is True
    assert created.log_downloaded is None

    updated = await repository.upsert_role_override(
        session, "auditor", log_viewed=False, log_downloaded=False
    )
    await session.commit()
    assert updated.log_viewed is False
    assert updated.log_downloaded is False

    overrides = await repository.list_role_overrides(session)
    assert [o.role for o in overrides] == ["auditor"]


async def test_delete_role_override_removes_row(session):
    await repository.upsert_role_override(
        session, "service-account", log_viewed=False, log_downloaded=False
    )
    await session.commit()

    await repository.delete_role_override(session, "service-account")
    await session.commit()

    assert await repository.list_role_overrides(session) == []


async def test_delete_role_override_raises_not_found_for_unknown_role(session):
    with pytest.raises(repository.NotFoundError):
        await repository.delete_role_override(session, "does-not-exist")


async def test_resolve_should_log_falls_back_to_base_without_matching_role(session):
    config = await repository.get_audit_trace_config(session)

    assert repository.resolve_should_log("viewed", {"user"}, config, []) is True


async def test_resolve_should_log_applies_single_role_override(session):
    config = await repository.update_audit_trace_config(
        session, log_viewed=True, log_downloaded=True
    )
    override = await repository.upsert_role_override(
        session, "quiet-role", log_viewed=False, log_downloaded=None
    )

    assert repository.resolve_should_log("viewed", {"quiet-role"}, config, [override]) is False
    # log_downloaded has no override on this role -> falls back to base (True).
    assert repository.resolve_should_log("downloaded", {"quiet-role"}, config, [override]) is True


async def test_resolve_should_log_logging_wins_on_role_conflict(session):
    """Sicherheits-first-Konfliktregel: hat der Aufrufer mehrere Rollen mit
    widersprüchlichen Overrides, gewinnt "protokollieren" - eine Rolle, die
    mehr Protokollierung verlangt, darf nicht durch eine andere Rolle
    desselben Nutzers stillschweigend unterlaufen werden."""
    config = await repository.update_audit_trace_config(
        session, log_viewed=False, log_downloaded=False
    )
    quiet = await repository.upsert_role_override(
        session, "quiet-role", log_viewed=False, log_downloaded=None
    )
    loud = await repository.upsert_role_override(
        session, "loud-role", log_viewed=True, log_downloaded=None
    )

    resolved = repository.resolve_should_log(
        "viewed", {"quiet-role", "loud-role"}, config, [quiet, loud]
    )
    assert resolved is True


# --- Aufbewahrung/Legal Hold/Zwangslöschung (5.2/5.2a, seit P7-S1) ---------


async def test_set_retention_persists_fields_and_resets_bookkeeping(session):
    document = await _make_document(session)
    document.deletion_reminder_sent_at = datetime.now(UTC)
    document.force_delete_approval_requested_at = datetime.now(UTC)
    await session.flush()
    retention_until = datetime.now(UTC) + timedelta(days=30)

    updated = await repository.set_retention(
        session,
        document.id,
        retention_until=retention_until,
        full_deletion=True,
        reason="Aufbewahrungsfrist abgelaufen",
        notify_email="records@example.com",
    )

    assert updated.retention_until == retention_until
    assert updated.full_deletion is True
    assert updated.pending_deletion_reason == "Aufbewahrungsfrist abgelaufen"
    assert updated.reminder_notify_email == "records@example.com"
    # Neu terminiert - alte Buchführung ist hinfällig.
    assert updated.deletion_reminder_sent_at is None
    assert updated.force_delete_approval_requested_at is None


async def test_restore_document_within_period_clears_deleted_at(session):
    document = await _make_document(session)
    await repository.delete_document(session, document.id, deleted_by="alice")

    restored = await repository.restore_document(session, document.id)

    assert restored.deleted_at is None


async def test_restore_document_not_deleted_raises(session):
    document = await _make_document(session)

    with pytest.raises(repository.NotDeletedError):
        await repository.restore_document(session, document.id)


async def test_restore_document_after_period_expired_raises(session):
    document = await _make_document(session)
    await repository.update_trash_config(session, restore_period_days=1)
    deleted = await repository.delete_document(session, document.id, deleted_by="alice")
    deleted.deleted_at = datetime.now(UTC) - timedelta(days=2)
    await session.flush()

    with pytest.raises(repository.RestorePeriodExpiredError):
        await repository.restore_document(session, document.id)


async def test_delete_document_persists_deleted_by(session):
    """P15-S0-Fund: `deleted_by` wurde bislang entgegengenommen, aber nie
    tatsächlich gespeichert - Voraussetzung für den persönlichen Papierkorb
    (2.5, P15-S1)."""
    document = await _make_document(session)
    deleted = await repository.delete_document(session, document.id, deleted_by="alice")
    assert deleted.deleted_by == "alice"


async def test_restore_document_clears_deleted_by(session):
    document = await _make_document(session)
    await repository.delete_document(session, document.id, deleted_by="alice")
    restored = await repository.restore_document(session, document.id)
    assert restored.deleted_by is None


async def test_list_deleted_documents_filters_by_deleted_by(session):
    own = await _make_document(session, folder_id="root")
    other = await _make_document(session, folder_id="root")
    await repository.delete_document(session, own.id, deleted_by="alice")
    await repository.delete_document(session, other.id, deleted_by="bob")

    result = await repository.list_deleted_documents(session, deleted_by="alice")

    ids = [d.id for d in result]
    assert own.id in ids
    assert other.id not in ids


async def test_list_deleted_documents_only_shows_soft_deleted(session):
    kept = await _make_document(session, folder_id="root")
    deleted = await _make_document(session, folder_id="root")
    await repository.delete_document(session, deleted.id, deleted_by="alice")

    result = await repository.list_deleted_documents(session, folder_id="root")

    ids = [d.id for d in result]
    assert deleted.id in ids
    assert kept.id not in ids


async def test_hard_delete_document_removes_document_and_versions(session):
    document = await _make_document(session)

    await repository.hard_delete_document(session, document.id)

    with pytest.raises(repository.NotFoundError):
        await repository.get_document(session, document.id)


async def test_hard_delete_document_removes_legal_hold_history(session):
    """Auch eine bereits aufgehobene (historische) Legal-Hold-Zeile referenziert
    das Dokument per FK - die harte Löschung muss sie mitentfernen, sonst
    verletzt sie die FK-Constraint."""
    document = await _make_document(session)
    hold = await repository.create_legal_hold(session, document.id, set_by="alice", reason=None)
    await repository.release_legal_hold(session, hold.id, released_by="alice")

    await repository.hard_delete_document(session, document.id)

    with pytest.raises(repository.NotFoundError):
        await repository.get_document(session, document.id)


async def test_hard_delete_document_removes_its_annotations(session):
    """P102-S2 (ADR 0275 Decision 5): annotations, deleted ones included,
    go physically with the document (they reference it by foreign key)."""
    from document_service.models import DocumentAnnotation
    from sqlalchemy import func, select

    document = await _make_document(session)
    now = datetime.now(UTC)
    for deleted_at in (None, now):
        session.add(
            DocumentAnnotation(
                document_id=document.id,
                version_number=1,
                page=1,
                kind="note",
                rects=[{"x": 1, "y": 1, "w": 1, "h": 1}],
                body="x",
                visibility="private",
                author="alice",
                created_at=now,
                updated_at=now,
                deleted_at=deleted_at,
            )
        )
    await session.flush()

    await repository.hard_delete_document(session, document.id)

    remaining = await session.scalar(
        select(func.count())
        .select_from(DocumentAnnotation)
        .where(DocumentAnnotation.document_id == document.id)
    )
    assert remaining == 0


async def test_create_and_release_legal_hold(session):
    document = await _make_document(session)

    hold = await repository.create_legal_hold(
        session, document.id, set_by="alice", reason="Rechtsstreit"
    )
    assert await repository.has_active_hold(session, document.id) is True

    released = await repository.release_legal_hold(session, hold.id, released_by="bob")
    assert released.released_by == "bob"
    assert await repository.has_active_hold(session, document.id) is False


async def test_release_already_released_hold_raises(session):
    document = await _make_document(session)
    hold = await repository.create_legal_hold(session, document.id, set_by="alice", reason=None)
    await repository.release_legal_hold(session, hold.id, released_by="alice")

    with pytest.raises(repository.AlreadyReleasedError):
        await repository.release_legal_hold(session, hold.id, released_by="alice")


async def test_create_legal_hold_for_unknown_document_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.create_legal_hold(session, "does-not-exist", set_by="alice", reason=None)


async def test_list_holds_active_only_filters_released(session):
    document = await _make_document(session)
    released_hold = await repository.create_legal_hold(
        session, document.id, set_by="a", reason=None
    )
    await repository.release_legal_hold(session, released_hold.id, released_by="a")
    active_hold = await repository.create_legal_hold(session, document.id, set_by="b", reason=None)

    all_holds = await repository.list_holds(session, document.id)
    active_only = await repository.list_holds(session, document.id, active_only=True)

    assert {h.id for h in all_holds} == {released_hold.id, active_hold.id}
    assert {h.id for h in active_only} == {active_hold.id}


# --- Records quarantine (post-roadmap phase 31 session 5, ADR 0116) -------


async def test_hard_delete_document_removes_records_quarantine_history(session):
    document = await _make_document(session)
    quarantine = await repository.create_records_quarantine(
        session, document.id, set_by="alice", reason=None, auto_delete_at=None
    )
    await repository.release_records_quarantine(session, quarantine.id, released_by="alice")

    await repository.hard_delete_document(session, document.id)

    with pytest.raises(repository.NotFoundError):
        await repository.get_document(session, document.id)


# --- Pseudonymization vault retention (5.2, Phase 52 Session 3, ADR 0169) -


async def test_hard_delete_document_removes_pseudonymized_attributes(session):
    """Regression test: before this fix, `PseudonymizedAttribute`'s FK to
    `Document.id` had no `ondelete=`, and this function's dependent-row
    cleanup never included it - `session.delete(document)` below would have
    hit a real Postgres FK violation for any document with a vault entry.
    Tying vault-entry lifetime to the document's own hard-delete (rather
    than a new, independent retention_until/poll loop) is this session's
    actual design decision, see ADR 0169."""
    document = await _make_document(session)
    await repository.pseudonymize_attribute(
        session,
        document.id,
        "SVNR",
        encrypted_value=b"ciphertext",
        pseudonymized_by="carol",
        reason="DSGVO-Löschanfrage",
    )

    await repository.hard_delete_document(session, document.id)

    with pytest.raises(repository.NotFoundError):
        await repository.get_document(session, document.id)
    assert await repository.list_pseudonymized_attributes(session, document.id) == []


# --- Resource backfill skip marker (5.2, Phase 53 Session 2, ADR 0154) ----


async def test_resource_backfill_not_completed_by_default(session):
    assert await repository.is_resource_backfill_completed(session) is False


async def test_mark_resource_backfill_completed_persists(session):
    assert await repository.is_resource_backfill_completed(session) is False

    await repository.mark_resource_backfill_completed(session)

    assert await repository.is_resource_backfill_completed(session) is True


async def test_mark_resource_backfill_completed_is_idempotent(session):
    """Calling it twice (e.g. two clean startups in a row, however
    unlikely once the marker is set) must not raise - same "upsert the
    singleton row" shape as the other config tables' own set functions."""
    await repository.mark_resource_backfill_completed(session)
    await repository.mark_resource_backfill_completed(session)

    assert await repository.is_resource_backfill_completed(session) is True


async def test_create_and_release_records_quarantine(session):
    document = await _make_document(session)

    quarantine = await repository.create_records_quarantine(
        session, document.id, set_by="alice", reason="Prüfung Aussonderung", auto_delete_at=None
    )
    assert await repository.has_active_quarantine(session, document.id) is True

    released = await repository.release_records_quarantine(
        session, quarantine.id, released_by="bob"
    )
    assert released.released_by == "bob"
    assert await repository.has_active_quarantine(session, document.id) is False


async def test_release_already_released_quarantine_raises(session):
    document = await _make_document(session)
    quarantine = await repository.create_records_quarantine(
        session, document.id, set_by="alice", reason=None, auto_delete_at=None
    )
    await repository.release_records_quarantine(session, quarantine.id, released_by="alice")

    with pytest.raises(repository.AlreadyReleasedError):
        await repository.release_records_quarantine(session, quarantine.id, released_by="alice")


async def test_create_records_quarantine_for_unknown_document_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.create_records_quarantine(
            session, "does-not-exist", set_by="alice", reason=None, auto_delete_at=None
        )


async def test_create_records_quarantine_while_already_active_raises(session):
    document = await _make_document(session)
    await repository.create_records_quarantine(
        session, document.id, set_by="alice", reason=None, auto_delete_at=None
    )

    with pytest.raises(repository.AlreadyQuarantinedError):
        await repository.create_records_quarantine(
            session, document.id, set_by="bob", reason=None, auto_delete_at=None
        )


async def test_list_records_quarantine_active_only_filters_released(session):
    document = await _make_document(session)
    released = await repository.create_records_quarantine(
        session, document.id, set_by="a", reason=None, auto_delete_at=None
    )
    await repository.release_records_quarantine(session, released.id, released_by="a")
    active = await repository.create_records_quarantine(
        session, document.id, set_by="b", reason=None, auto_delete_at=None
    )

    all_entries = await repository.list_records_quarantine(session, document_id=document.id)
    active_only = await repository.list_records_quarantine(
        session, document_id=document.id, active_only=True
    )

    assert {q.id for q in all_entries} == {released.id, active.id}
    assert {q.id for q in active_only} == {active.id}


async def test_list_documents_by_folder_excludes_quarantined_documents(session):
    kept = await _make_document(session, folder_id="root", title="Sichtbar")
    quarantined = await _make_document(session, folder_id="root", title="Quarantäne")
    await repository.create_records_quarantine(
        session, quarantined.id, set_by="alice", reason=None, auto_delete_at=None
    )

    result = await repository.list_documents_by_folder(session, "root")

    ids = [d.id for d in result]
    assert kept.id in ids
    assert quarantined.id not in ids


async def test_list_expired_quarantine_only_returns_due_entries(session):
    due = await _make_document(session)
    not_yet_due = await _make_document(session)
    never_scheduled = await _make_document(session)
    await repository.create_records_quarantine(
        session,
        due.id,
        set_by="alice",
        reason=None,
        auto_delete_at=datetime.now(UTC) - timedelta(days=1),
    )
    await repository.create_records_quarantine(
        session,
        not_yet_due.id,
        set_by="alice",
        reason=None,
        auto_delete_at=datetime.now(UTC) + timedelta(days=30),
    )
    await repository.create_records_quarantine(
        session, never_scheduled.id, set_by="alice", reason=None, auto_delete_at=None
    )

    expired = await repository.list_expired_quarantine(session)

    assert [q.document_id for q in expired] == [due.id]


async def test_list_expired_quarantine_excludes_documents_under_legal_hold(session):
    """A legal hold still blocks quarantine's auto-delete, exactly like it
    blocks the regular retention poll loop's forced-deletion/trash-purge
    phases (ADR 0116)."""
    document = await _make_document(session)
    await repository.create_records_quarantine(
        session,
        document.id,
        set_by="alice",
        reason=None,
        auto_delete_at=datetime.now(UTC) - timedelta(days=1),
    )
    await repository.create_legal_hold(session, document.id, set_by="alice", reason="Rechtsstreit")

    expired = await repository.list_expired_quarantine(session)

    assert expired == []


async def test_deletion_register_entry_roundtrip(session):
    entry = await repository.create_deletion_register_entry(
        session, "doc-1", trigger="forced_deletion", reason="Frist abgelaufen", triggered_by="alice"
    )

    all_entries = await repository.list_deletion_register(session)
    filtered = await repository.list_deletion_register(session, document_id="doc-1")
    other = await repository.list_deletion_register(session, document_id="doc-2")

    assert entry.id in [e.id for e in all_entries]
    assert [e.id for e in filtered] == [entry.id]
    assert other == []


async def test_retention_config_defaults_and_update(session):
    default = await repository.get_retention_config(session)
    assert default.deletion_reason_required is False
    assert default.reminder_lead_days is None
    assert default.deletion_reason_catalog == []

    updated = await repository.update_retention_config(
        session,
        deletion_reason_required=True,
        reminder_lead_days=7,
        deletion_reason_catalog=["Aufbewahrungsfrist abgelaufen", "Dublette"],
    )
    assert updated.deletion_reason_required is True
    assert updated.reminder_lead_days == 7
    assert updated.deletion_reason_catalog == ["Aufbewahrungsfrist abgelaufen", "Dublette"]


async def test_trash_config_defaults_and_update(session):
    default = await repository.get_trash_config(session)
    assert default.restore_period_days == 30

    updated = await repository.update_trash_config(session, restore_period_days=60)
    assert updated.restore_period_days == 60


async def test_share_link_config_defaults_and_update(session):
    default = await repository.get_share_link_config(session)
    assert default.enabled is True
    assert default.max_validity_days == 30

    updated = await repository.update_share_link_config(session, enabled=False, max_validity_days=7)
    assert updated.enabled is False
    assert updated.max_validity_days == 7


async def test_create_share_link_generates_an_unguessable_token(session):
    document = await _make_document(session)
    expires_at = datetime.now(UTC) + timedelta(days=1)

    link = await repository.create_share_link(
        session, document_id=document.id, created_by="alice", expires_at=expires_at
    )

    assert len(link.token) >= 32
    fetched = await repository.get_share_link(session, link.token)
    assert fetched is not None
    assert fetched.document_id == document.id


async def test_list_share_links_for_document_only_returns_its_own_links(session):
    doc_a = await _make_document(session)
    doc_b = await _make_document(session)
    expires_at = datetime.now(UTC) + timedelta(days=1)

    link_a = await repository.create_share_link(
        session, document_id=doc_a.id, created_by="alice", expires_at=expires_at
    )
    await repository.create_share_link(
        session, document_id=doc_b.id, created_by="alice", expires_at=expires_at
    )

    links = await repository.list_share_links_for_document(session, doc_a.id)
    assert [link.token for link in links] == [link_a.token]


async def test_revoke_share_link_sets_revoked_fields_and_is_idempotent(session):
    document = await _make_document(session)
    link = await repository.create_share_link(
        session,
        document_id=document.id,
        created_by="alice",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )

    revoked = await repository.revoke_share_link(session, link.token, revoked_by="bob")
    assert revoked.revoked_by == "bob"
    assert revoked.revoked_at is not None

    # Erneutes Widerrufen darf den ursprünglichen Widerrufer/Zeitpunkt nicht
    # überschreiben (idempotent, kein Fehler).
    revoked_again = await repository.revoke_share_link(session, link.token, revoked_by="carol")
    assert revoked_again.revoked_by == "bob"


async def test_revoke_share_link_unknown_token_raises_not_found(session):
    with pytest.raises(repository.NotFoundError):
        await repository.revoke_share_link(session, "unknown-token", revoked_by="bob")


def test_is_share_link_active_false_when_expired():
    now = datetime.now(UTC)
    link = repository.ShareLink(
        token="t",
        document_id="d",
        created_by="alice",
        created_at=now - timedelta(days=2),
        expires_at=now - timedelta(days=1),
        revoked_at=None,
        revoked_by=None,
    )
    assert repository.is_share_link_active(link, now) is False


def test_is_share_link_active_false_when_revoked():
    now = datetime.now(UTC)
    link = repository.ShareLink(
        token="t",
        document_id="d",
        created_by="alice",
        created_at=now - timedelta(days=1),
        expires_at=now + timedelta(days=1),
        revoked_at=now,
        revoked_by="bob",
    )
    assert repository.is_share_link_active(link, now) is False


def test_is_share_link_active_true_otherwise():
    now = datetime.now(UTC)
    link = repository.ShareLink(
        token="t",
        document_id="d",
        created_by="alice",
        created_at=now - timedelta(days=1),
        expires_at=now + timedelta(days=1),
        revoked_at=None,
        revoked_by=None,
    )
    assert repository.is_share_link_active(link, now) is True


async def test_list_due_for_reminder_respects_lead_days_and_hold(session):
    due_soon = await _make_document(session)
    due_soon.retention_until = datetime.now(UTC) + timedelta(days=2)
    await session.flush()

    too_far = await _make_document(session)
    too_far.retention_until = datetime.now(UTC) + timedelta(days=30)
    await session.flush()

    on_hold = await _make_document(session)
    on_hold.retention_until = datetime.now(UTC) + timedelta(days=2)
    await session.flush()
    await repository.create_legal_hold(session, on_hold.id, set_by="alice", reason=None)

    due = await repository.list_due_for_reminder(session, lead_days=7)

    ids = {d.id for d in due}
    assert due_soon.id in ids
    assert too_far.id not in ids
    assert on_hold.id not in ids


async def test_list_due_for_reminder_skips_already_notified(session):
    document = await _make_document(session)
    document.retention_until = datetime.now(UTC) + timedelta(days=1)
    document.deletion_reminder_sent_at = datetime.now(UTC)
    await session.flush()

    due = await repository.list_due_for_reminder(session, lead_days=7)

    assert document.id not in {d.id for d in due}


async def test_list_locks_due_for_reminder_respects_threshold(session):
    """Post-Roadmap Phase 30 Session 4 (ADR 0111) - 1:1 dasselbe Muster wie
    `list_due_for_reminder`, nur auf `DocumentLock.locked_at` statt
    `Document.retention_until`."""
    long_held = await _make_document(session)
    await repository.acquire_lock(
        session, long_held.id, locked_by="alice", session_id="s1", timeout_seconds=999999
    )
    lock = await repository.get_lock(session, long_held.id)
    lock.locked_at = datetime.now(UTC) - timedelta(hours=5)
    await session.flush()

    recently_locked = await _make_document(session)
    await repository.acquire_lock(
        session, recently_locked.id, locked_by="bob", session_id="s2", timeout_seconds=999999
    )

    due = await repository.list_locks_due_for_reminder(session, threshold_seconds=14400)

    ids = {lock.document_id for lock in due}
    assert long_held.id in ids
    assert recently_locked.id not in ids


async def test_list_locks_due_for_reminder_skips_already_notified(session):
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=999999
    )
    lock = await repository.get_lock(session, document.id)
    lock.locked_at = datetime.now(UTC) - timedelta(hours=5)
    lock.reminder_sent_at = datetime.now(UTC)
    await session.flush()

    due = await repository.list_locks_due_for_reminder(session, threshold_seconds=14400)

    assert document.id not in {lock.document_id for lock in due}


async def test_acquire_lock_resets_reminder_sent_at_on_renewal(session):
    """A renewal by the same holder restarts `locked_at`, so a
    previously sent reminder must not keep suppressing the next one
    (post-roadmap phase 30 session 4, ADR 0111)."""
    document = await _make_document(session)
    await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )
    lock = await repository.get_lock(session, document.id)
    lock.reminder_sent_at = datetime.now(UTC)
    await session.flush()

    renewed = await repository.acquire_lock(
        session, document.id, locked_by="alice", session_id="s1", timeout_seconds=60
    )

    assert renewed.reminder_sent_at is None


async def test_list_due_for_retention_action_excludes_hold_and_future(session):
    due = await _make_document(session)
    due.retention_until = datetime.now(UTC) - timedelta(days=1)
    await session.flush()

    future = await _make_document(session)
    future.retention_until = datetime.now(UTC) + timedelta(days=1)
    await session.flush()

    on_hold = await _make_document(session)
    on_hold.retention_until = datetime.now(UTC) - timedelta(days=1)
    await session.flush()
    await repository.create_legal_hold(session, on_hold.id, set_by="alice", reason=None)

    result = await repository.list_due_for_retention_action(session)

    ids = {d.id for d in result}
    assert due.id in ids
    assert future.id not in ids
    assert on_hold.id not in ids


async def test_list_expired_trash_excludes_hold_and_not_yet_expired(session):
    expired = await _make_document(session)
    await repository.delete_document(session, expired.id, deleted_by="alice")
    expired.deleted_at = datetime.now(UTC) - timedelta(days=40)
    await session.flush()

    recent = await _make_document(session)
    await repository.delete_document(session, recent.id, deleted_by="alice")

    on_hold = await _make_document(session)
    await repository.delete_document(session, on_hold.id, deleted_by="alice")
    on_hold.deleted_at = datetime.now(UTC) - timedelta(days=40)
    await session.flush()
    await repository.create_legal_hold(session, on_hold.id, set_by="alice", reason=None)

    result = await repository.list_expired_trash(session, restore_period_days=30)

    ids = {d.id for d in result}
    assert expired.id in ids
    assert recent.id not in ids
    assert on_hold.id not in ids


async def test_cascade_trash_soft_deletes_only_documents_in_given_folders(session):
    in_scope = await _make_document(session, folder_id="folder-a")
    out_of_scope = await _make_document(session, folder_id="folder-b")

    ids = await repository.cascade_trash_by_folder_ids(
        session, ["folder-a"], via_folder_id="folder-a", deleted_by="system:folder-cascade"
    )

    assert ids == [in_scope.id]
    reloaded_in_scope = await repository.get_document(session, in_scope.id)
    assert reloaded_in_scope.deleted_at is not None
    assert reloaded_in_scope.deleted_via_folder_id == "folder-a"
    reloaded_out_of_scope = await repository.get_document(session, out_of_scope.id)
    assert reloaded_out_of_scope.deleted_at is None


async def test_cascade_restore_only_restores_documents_deleted_via_that_folder(session):
    cascaded = await _make_document(session, folder_id="folder-a")
    await repository.cascade_trash_by_folder_ids(
        session, ["folder-a"], via_folder_id="folder-a", deleted_by="system:folder-cascade"
    )
    independent = await _make_document(session, folder_id="folder-a")
    await repository.delete_document(session, independent.id, deleted_by="alice")

    ids = await repository.cascade_restore_by_via_folder_id(session, "folder-a")

    assert ids == [cascaded.id]
    reloaded_cascaded = await repository.get_document(session, cascaded.id)
    assert reloaded_cascaded.deleted_at is None
    assert reloaded_cascaded.deleted_via_folder_id is None
    reloaded_independent = await repository.get_document(session, independent.id)
    assert reloaded_independent.deleted_at is not None


async def test_count_active_by_folder_ids_excludes_deleted(session):
    await _make_document(session, folder_id="folder-a")
    deleted = await _make_document(session, folder_id="folder-a")
    await repository.delete_document(session, deleted.id, deleted_by="alice")
    await _make_document(session, folder_id="folder-b")

    count = await repository.count_active_by_folder_ids(session, ["folder-a"])

    assert count == 1


async def test_count_active_total_counts_across_all_folders_excluding_deleted(session):
    """Installationsweite Dokumentenzahl (9.1, seit P9-S1) - `license-service`s
    Nutzungspruefung, kein Ordnerfilter (anders als `count_active_by_folder_ids`)."""
    await _make_document(session, folder_id="folder-a")
    await _make_document(session, folder_id="folder-b")
    deleted = await _make_document(session, folder_id="folder-a")
    await repository.delete_document(session, deleted.id, deleted_by="alice")

    count = await repository.count_active_total(session)

    assert count == 2


# --- Aussonderung (5.6, seit P7-S3) ----------------------------------------


async def test_list_due_for_archival_only_returns_fällige_undeleted_documents(session):
    past = datetime.now(UTC) - timedelta(days=1)
    future = datetime.now(UTC) + timedelta(days=1)
    due = await _make_document(session, archive_after=past)
    not_due_yet = await _make_document(session, archive_after=future)
    already_archived = await _make_document(session, archive_after=past)
    already_archived.archived_at = datetime.now(UTC)
    deleted_but_due = await _make_document(session, archive_after=past)
    await repository.delete_document(session, deleted_but_due.id, deleted_by="alice")
    await _make_document(session)  # kein archive_after gesetzt

    due_documents = await repository.list_due_for_archival(session)

    due_ids = {d.id for d in due_documents}
    assert due_ids == {due.id}
    assert not_due_yet.id not in due_ids
    assert already_archived.id not in due_ids
    assert deleted_but_due.id not in due_ids


async def test_request_archive_sets_archive_after_to_now_when_unset(session):
    document = await _make_document(session)
    assert document.archive_after is None

    updated = await repository.request_archive(session, document.id)

    assert updated.archive_after is not None
    assert updated.archive_after <= datetime.now(UTC)


async def test_request_archive_does_not_rewind_already_due_date(session):
    past = datetime.now(UTC) - timedelta(days=5)
    document = await _make_document(session, archive_after=past)

    updated = await repository.request_archive(session, document.id)

    assert updated.archive_after == past


async def test_mark_archived_sets_fields_and_keeps_document_row(session):
    document = await _make_document(session)

    updated = await repository.mark_archived(session, document.id, archive_format="pdf_a")

    assert updated.archived_at is not None
    assert updated.archive_format == "pdf_a"
    # Wörtliche Konzeptvorgabe: die Document-Zeile bleibt vollständig
    # erhalten, keine physische Löschung.
    reloaded = await repository.get_document(session, document.id)
    assert reloaded.id == document.id


async def test_mark_dehydrated_and_rehydrated_roundtrip(session):
    document = await _make_document(session)
    await repository.mark_archived(session, document.id, archive_format="pdf_a")

    dehydrated = await repository.mark_dehydrated(session, document.id)
    assert dehydrated.dehydrated_at is not None

    rehydrated = await repository.mark_rehydrated(session, document.id)
    assert rehydrated.dehydrated_at is None
