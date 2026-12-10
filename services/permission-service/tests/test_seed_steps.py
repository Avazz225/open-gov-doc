"""One-time changes to seeded data (P101-S3a, ADR 0274): `audit.read` leaves
"everyone" once; an admin who grants it again later keeps it."""

from permission_service import repository


async def test_audit_read_leaves_everyone_once(session):
    # An installation from before P101-S3a: "everyone" still holds audit.read.
    await repository.create_role(
        session,
        repository.EVERYONE_ROLE_NAME,
        repository.EVERYONE_ROLE_DESCRIPTION,
        [*repository.EVERYONE_ROLE_PERMISSIONS, "audit.read"],
    )
    applied = await repository.apply_seed_steps(session)
    await session.commit()
    assert "p101-s3a-audit-read-out-of-everyone" in applied
    role = await repository.get_role_by_name(session, repository.EVERYONE_ROLE_NAME)
    assert "audit.read" not in role.permissions
    assert "case.read" in role.permissions  # nothing else touched

    # An admin deliberately grants it again: the next start leaves it alone.
    await repository.update_role(
        session,
        role.id,
        description=role.description,
        permissions=[*role.permissions, "audit.read"],
    )
    assert await repository.apply_seed_steps(session) == []
    role = await repository.get_role_by_name(session, repository.EVERYONE_ROLE_NAME)
    assert "audit.read" in role.permissions


async def test_new_installations_and_the_audit_role(session):
    await repository.ensure_domain_admin_roles(session)
    await repository.ensure_everyone_role(session)
    await repository.apply_seed_steps(session)
    everyone = await repository.get_role_by_name(session, repository.EVERYONE_ROLE_NAME)
    assert "audit.read" not in everyone.permissions
    audit = await repository.get_role_by_name(session, "domain-admin-audit")
    assert set(audit.permissions) == {"audit.read", "audit.archive", "audit.retention"}
    # P107-S2: retention alone, for config-service's `audit_retention` category.
    retention = await repository.get_role_by_name(session, "domain-admin-audit-retention")
    assert retention.permissions == ["audit.retention"]
    assert "document.annotate" in everyone.permissions
    moderation = await repository.get_role_by_name(session, "domain-admin-annotations")
    assert moderation.permissions == ["annotation.moderate"]
    # P108-S4 (ADR 0292): everyone reads the address book; two roles change it.
    assert "contacts.read" in everyone.permissions
    editors = await repository.get_role_by_name(session, "contacts-editors")
    assert set(editors.permissions) == {"contacts.read", "contacts.write"}
    contacts_admin = await repository.get_role_by_name(session, "domain-admin-contacts")
    assert "admin.contacts" in contacts_admin.permissions
    # P108-S6 (ADR 0292): the registry is told about overdue paper items.
    registry = await repository.get_role_by_name(session, "paper-registry")
    assert registry.permissions == ["paper.notify"]
    # P109-S3 (ADR 0293): who keeps the signing-authority rules.
    signing = await repository.get_role_by_name(session, "domain-admin-signing-authority")
    assert signing.permissions == ["admin.signing_authority"]
    # P109-S5 (ADR 0293): who drafts and releases the Aktenplan.
    aktenplan = await repository.get_role_by_name(session, "domain-admin-aktenplan")
    assert aktenplan.permissions == ["admin.aktenplan"]


async def test_document_annotate_is_added_to_everyone_once(session):
    """P102-S2 (ADR 0275): an installation from before gets the right once;
    an admin who removes it later keeps it removed."""
    base = [p for p in repository.EVERYONE_ROLE_PERMISSIONS if p != "document.annotate"]
    await repository.create_role(
        session, repository.EVERYONE_ROLE_NAME, repository.EVERYONE_ROLE_DESCRIPTION, base
    )
    applied = await repository.apply_seed_steps(session)
    assert "p102-s2-document-annotate-for-everyone" in applied
    role = await repository.get_role_by_name(session, repository.EVERYONE_ROLE_NAME)
    assert "document.annotate" in role.permissions
    await repository.update_role(
        session,
        role.id,
        description=role.description,
        permissions=[p for p in role.permissions if p != "document.annotate"],
    )
    assert await repository.apply_seed_steps(session) == []
    role = await repository.get_role_by_name(session, repository.EVERYONE_ROLE_NAME)
    assert "document.annotate" not in role.permissions
