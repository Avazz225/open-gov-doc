import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from dms_db_base import make_session_factory
from permission_service import repository
from permission_service.models import ResourceNode
from permission_service.settings import ROOT_RESOURCE_ID


async def _add_child(session, resource_id, parent_id=ROOT_RESOURCE_ID, inherit=True):
    session.add(ResourceNode(resource_id=resource_id, parent_id=parent_id, inherit=inherit))
    await session.flush()


async def test_create_resource_node_is_idempotent(session):
    first = await repository.create_resource_node(session, "res-1", ROOT_RESOURCE_ID, "folder")
    second = await repository.create_resource_node(session, "res-1", "some-other-parent", "case")

    assert first.resource_id == second.resource_id == "res-1"
    # A second call never overwrites an existing node's parent_id/resource_type.
    assert second.parent_id == ROOT_RESOURCE_ID
    assert second.resource_type == "folder"


async def test_create_resource_node_falls_back_to_root_for_unregistered_parent(session, caplog):
    """Post-Roadmap Phase 39 Session 4 (ADR 0154) - found via live
    verification of document-service's new startup backfill loop against
    this project's own dev database: a real installation can have a folder
    whose own `ResourceNode` was never registered (`folder-service`'s
    registration is purely event-driven, no synchronous guarantee). Without
    this fallback, registering anything under such a `parent_id` raises an
    unhandled `ForeignKeyViolationError` that could crash the CALLING
    service's entire startup."""
    node = await repository.create_resource_node(
        session, "doc-under-orphaned-folder", "folder-that-was-never-registered", "document"
    )

    assert node.parent_id == ROOT_RESOURCE_ID
    assert "wird stattdessen unter root registriert" in caplog.text


async def test_create_resource_node_keeps_a_real_parent(session):
    await _add_child(session, "real-folder", parent_id=ROOT_RESOURCE_ID)

    node = await repository.create_resource_node(session, "doc-1", "real-folder", "document")

    assert node.parent_id == "real-folder"


async def test_create_role(session):
    role = await repository.create_role(session, "Editor", "kann bearbeiten", ["read", "write"])

    assert role.id is not None
    assert role.permissions == ["read", "write"]


async def test_update_role_invalidates_cache(session):
    """Phase 19 Session 3 (ADR 0068): `update_role` invalidierte den
    Effective-Permissions-Cache bislang nicht, anders als jede andere
    rechte-verändernde Operation - ein bereits gecachter Principal hätte eine
    per `PUT /roles/{id}` entzogene Berechtigung erst nach einer
    unabhängigen, zufälligen Cache-Leerung verloren."""
    role = await repository.create_role(session, "Viewer", "", ["read"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    before = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    assert before.permissions == ["read"]

    await repository.update_role(session, role.id, description="", permissions=[])

    after = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    assert after.permissions == []


async def test_get_effective_permissions_concurrent_cache_miss_does_not_raise(engine):
    """Found live during post-roadmap phase 31 session 4's browser
    verification (ADR 0115) - two of the new redaction-preview endpoints
    checking `document.read` on the same resource in quick succession hit a
    real, previously unexercised race: `session.merge()` (the old
    implementation) is not atomic, so two concurrent cache-miss requests for
    the same `(principal_id, resource_id)` could both compute a fresh entry
    and both attempt an INSERT, the second raising `IntegrityError` on the
    composite primary key and surfacing as a real `500` in the browser. Same
    `asyncio.gather` reproduction style as object-type-service's
    `test_generate_next_kennzeichen_concurrent_calls_are_serialized`
    (P5e-S1)."""
    factory = make_session_factory(engine)
    async with factory() as setup_session:
        await repository.ensure_root_resource(setup_session)
        role = await repository.create_role(setup_session, "Viewer", "", ["read"])
        await repository.create_role_assignment(
            setup_session,
            principal_type="user",
            principal_id="alice",
            role_id=role.id,
            resource_id=ROOT_RESOURCE_ID,
        )
        await setup_session.commit()

    async def _check_once():
        async with factory() as task_session:
            result = await repository.get_effective_permissions(
                task_session, "alice", ROOT_RESOURCE_ID
            )
            await task_session.commit()
            return result

    results = await asyncio.gather(*[_check_once() for _ in range(5)])
    assert all(r.permissions == ["read"] for r in results)


async def test_role_assignment_at_root_is_inherited_everywhere(session):
    role = await repository.create_role(session, "Viewer", "", ["read"])
    await _add_child(session, "folder-a")
    await _add_child(session, "folder-a-sub", parent_id="folder-a")

    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )

    entry = await repository.get_effective_permissions(session, "alice", "folder-a-sub")

    assert entry.permissions == ["read"]
    assert entry.roles == ["Viewer"]


async def test_assignment_deeper_in_tree_adds_to_inherited(session):
    viewer = await repository.create_role(session, "Viewer", "", ["read"])
    editor = await repository.create_role(session, "Editor", "", ["write"])
    await _add_child(session, "folder-a")

    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=viewer.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=editor.id,
        resource_id="folder-a",
    )

    entry = await repository.get_effective_permissions(session, "alice", "folder-a")

    assert set(entry.permissions) == {"read", "write"}


async def test_broken_inheritance_stops_at_that_node(session):
    role = await repository.create_role(session, "Viewer", "", ["read"])
    await _add_child(session, "folder-a", inherit=False)

    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )

    entry = await repository.get_effective_permissions(session, "alice", "folder-a")

    assert entry.permissions == []
    assert entry.roles == []


async def test_broken_inheritance_still_honors_own_assignment(session):
    role = await repository.create_role(session, "Editor", "", ["write"])
    await _add_child(session, "folder-a", inherit=False)

    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id="folder-a",
    )

    entry = await repository.get_effective_permissions(session, "alice", "folder-a")

    assert entry.permissions == ["write"]


async def test_other_principal_unaffected(session):
    role = await repository.create_role(session, "Viewer", "", ["read"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )

    entry = await repository.get_effective_permissions(session, "bob", ROOT_RESOURCE_ID)

    assert entry.permissions == []


async def test_cache_is_reused_on_second_call(session):
    role = await repository.create_role(session, "Viewer", "", ["read"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )

    first = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    second = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)

    assert first.computed_at == second.computed_at


async def test_new_assignment_invalidates_cache(session):
    viewer = await repository.create_role(session, "Viewer", "", ["read"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=viewer.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)

    editor = await repository.create_role(session, "Editor", "", ["write"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=editor.id,
        resource_id=ROOT_RESOURCE_ID,
    )

    entry = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    assert set(entry.permissions) == {"read", "write"}


async def test_delete_assignment_invalidates_cache(session):
    role = await repository.create_role(session, "Viewer", "", ["read"])
    assignment = await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)

    await repository.delete_role_assignment(session, assignment.id)

    entry = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    assert entry.permissions == []


async def test_set_resource_inherit_invalidates_cache(session):
    role = await repository.create_role(session, "Viewer", "", ["read"])
    await _add_child(session, "folder-a")
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    before = await repository.get_effective_permissions(session, "alice", "folder-a")
    assert before.permissions == ["read"]

    await repository.set_resource_inherit(session, "folder-a", inherit=False)

    after = await repository.get_effective_permissions(session, "alice", "folder-a")
    assert after.permissions == []


async def test_create_scope_lock_with_unknown_resource_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.create_scope_lock(
            session,
            resource_id="does-not-exist",
            locked_by="admin",
            reason=None,
            blocks_read=False,
            expires_at=None,
        )


async def test_scope_lock_blocks_subtree_regardless_of_inherit_flag(session):
    await _add_child(session, "folder-a", inherit=False)
    await _add_child(session, "folder-a-sub", parent_id="folder-a")
    await repository.create_scope_lock(
        session,
        resource_id="folder-a",
        locked_by="admin",
        reason="Migration",
        blocks_read=False,
        expires_at=None,
    )

    active = await repository.get_active_scope_locks_for_resource(session, "folder-a-sub")

    assert len(active) == 1
    assert active[0].reason == "Migration"


async def test_scope_lock_at_root_blocks_entire_tree(session):
    await _add_child(session, "folder-a")
    await repository.create_scope_lock(
        session,
        resource_id=ROOT_RESOURCE_ID,
        locked_by="admin",
        reason=None,
        blocks_read=False,
        expires_at=None,
    )

    active = await repository.get_active_scope_locks_for_resource(session, "folder-a")

    assert len(active) == 1


async def test_expired_scope_lock_is_not_active(session):
    await repository.create_scope_lock(
        session,
        resource_id=ROOT_RESOURCE_ID,
        locked_by="admin",
        reason=None,
        blocks_read=False,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )

    active = await repository.get_active_scope_locks_for_resource(session, ROOT_RESOURCE_ID)

    assert active == []


async def test_release_scope_lock_makes_it_inactive(session):
    lock = await repository.create_scope_lock(
        session,
        resource_id=ROOT_RESOURCE_ID,
        locked_by="admin",
        reason=None,
        blocks_read=False,
        expires_at=None,
    )

    released = await repository.release_scope_lock(session, lock.id, "admin2")

    assert released.released_by == "admin2"
    active = await repository.get_active_scope_locks_for_resource(session, ROOT_RESOURCE_ID)
    assert active == []


async def test_release_unknown_scope_lock_raises(session):
    with pytest.raises(repository.NotFoundError):
        await repository.release_scope_lock(session, 999999, "admin")


async def test_release_already_released_scope_lock_raises(session):
    lock = await repository.create_scope_lock(
        session,
        resource_id=ROOT_RESOURCE_ID,
        locked_by="admin",
        reason=None,
        blocks_read=False,
        expires_at=None,
    )
    await repository.release_scope_lock(session, lock.id, "admin")

    with pytest.raises(repository.NotFoundError):
        await repository.release_scope_lock(session, lock.id, "admin")


async def test_list_scope_locks_filters_by_resource(session):
    await _add_child(session, "folder-a")
    await repository.create_scope_lock(
        session,
        resource_id=ROOT_RESOURCE_ID,
        locked_by="admin",
        reason=None,
        blocks_read=False,
        expires_at=None,
    )
    await repository.create_scope_lock(
        session,
        resource_id="folder-a",
        locked_by="admin",
        reason=None,
        blocks_read=False,
        expires_at=None,
    )

    all_locks = await repository.list_scope_locks(session, None)
    scoped = await repository.list_scope_locks(session, "folder-a")

    assert len(all_locks) == 2
    assert len(scoped) == 1
    assert scoped[0].resource_id == "folder-a"


async def test_get_approval_config_defaults_to_false_when_unconfigured(session):
    config = await repository.get_approval_config(session, "document.force_unlock")

    assert config.requires_approval is False


async def test_set_approval_config_persists_and_is_read_back(session):
    await repository.set_approval_config(session, "document.force_unlock", requires_approval=True)

    config = await repository.get_approval_config(session, "document.force_unlock")

    assert config.requires_approval is True


async def test_set_approval_config_upsert_updates_existing_row(session):
    await repository.set_approval_config(session, "document.force_unlock", requires_approval=True)
    await repository.set_approval_config(session, "document.force_unlock", requires_approval=False)

    configs = await repository.list_approval_configs(session)

    assert len(configs) == 1
    assert configs[0].requires_approval is False


async def test_create_and_get_approval_request(session):
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={"x": 1}
    )

    fetched = await repository.get_approval_request(session, request.id)

    assert fetched.status == "pending"
    assert fetched.payload == {"x": 1}


async def test_get_unknown_approval_request_raises_not_found(session):
    with pytest.raises(repository.NotFoundError):
        await repository.get_approval_request(session, "does-not-exist")


async def test_list_approval_requests_filters_by_status_and_action_type(session):
    await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )
    approved = await repository.create_approval_request(
        session, action_type="permission.scope_lock.create", initiated_by="bob", payload={}
    )
    await repository.approve_request(session, approved.id, approved_by="carol")

    all_requests = await repository.list_approval_requests(session)
    pending_only = await repository.list_approval_requests(session, status="pending")
    by_type = await repository.list_approval_requests(
        session, action_type="permission.scope_lock.create"
    )

    assert len(all_requests) == 2
    assert {r.action_type for r in pending_only} == {"document.force_unlock"}
    assert [r.id for r in by_type] == [approved.id]


async def test_approve_request_rejects_initiator_as_approver(session):
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )

    with pytest.raises(repository.NotInitiatorAllowedError):
        await repository.approve_request(session, request.id, approved_by="alice")


async def test_approve_request_by_different_person_succeeds(session):
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )

    approved = await repository.approve_request(session, request.id, approved_by="bob")

    assert approved.status == "approved"
    assert approved.approved_by == "bob"
    assert approved.decided_at is not None


async def test_approve_already_decided_request_raises_not_pending(session):
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )
    await repository.approve_request(session, request.id, approved_by="bob")

    with pytest.raises(repository.ApprovalRequestNotPendingError):
        await repository.approve_request(session, request.id, approved_by="carol")


async def test_reject_request_allows_initiator_to_withdraw_own_request(session):
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )

    rejected = await repository.reject_request(
        session, request.id, rejected_by="alice", reason="Doch nicht nötig"
    )

    assert rejected.status == "rejected"
    assert rejected.rejected_by == "alice"
    assert rejected.reason == "Doch nicht nötig"


async def test_reject_already_decided_request_raises_not_pending(session):
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )
    await repository.reject_request(session, request.id, rejected_by="bob", reason=None)

    with pytest.raises(repository.ApprovalRequestNotPendingError):
        await repository.reject_request(session, request.id, rejected_by="carol", reason=None)


async def test_ensure_domain_admin_roles_seeds_all_expected_roles(session):
    await repository.ensure_domain_admin_roles(session)

    roles = await repository.list_roles(session)
    names = {role.name for role in roles}

    assert names == {
        name for name, _, _ in (*repository.DOMAIN_ADMIN_ROLES, *repository.ACCESS_ROLES)
    }
    reader = await repository.get_role_by_name(session, "Lesen")
    assert reader.permissions == ["folder.read", "document.read"]
    users_role = await repository.get_role_by_name(session, "domain-admin-users")
    assert users_role.permissions == ["admin.user_management"]
    breakglass_role = await repository.get_role_by_name(session, "breakglass-approver")
    assert breakglass_role.permissions == ["breakglass.approve"]
    emergency_role = await repository.get_role_by_name(session, "domain-admin-emergency")
    assert emergency_role.permissions == ["system.not_shutdown.trigger"]


async def test_ensure_domain_admin_roles_is_idempotent(session):
    await repository.ensure_domain_admin_roles(session)
    await repository.ensure_domain_admin_roles(session)

    roles = await repository.list_roles(session)

    assert len(roles) == len(repository.DOMAIN_ADMIN_ROLES) + len(repository.ACCESS_ROLES)


async def test_get_role_by_name_returns_none_when_missing(session):
    assert await repository.get_role_by_name(session, "does-not-exist") is None


async def _grant_permission(session, *, principal_id, role_name, permissions):
    role = await repository.create_role(session, role_name, "", permissions)
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id=principal_id,
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )


async def test_create_approval_request_rejects_initiator_without_required_permission(session):
    await repository.set_approval_config(
        session,
        "auth.superuser.activate",
        requires_approval=True,
        required_permission="breakglass.approve",
    )

    with pytest.raises(repository.MissingRequiredPermissionError):
        await repository.create_approval_request(
            session, action_type="auth.superuser.activate", initiated_by="alice", payload={}
        )


async def test_create_approval_request_allows_initiator_with_required_permission(session):
    await repository.set_approval_config(
        session,
        "auth.superuser.activate",
        requires_approval=True,
        required_permission="breakglass.approve",
    )
    await _grant_permission(
        session, principal_id="alice", role_name="approver", permissions=["breakglass.approve"]
    )

    request = await repository.create_approval_request(
        session, action_type="auth.superuser.activate", initiated_by="alice", payload={}
    )

    assert request.status == "pending"


async def test_approve_request_rejects_approver_without_required_permission(session):
    await repository.set_approval_config(
        session,
        "auth.superuser.activate",
        requires_approval=True,
        required_permission="breakglass.approve",
    )
    await _grant_permission(
        session, principal_id="alice", role_name="approver1", permissions=["breakglass.approve"]
    )
    request = await repository.create_approval_request(
        session, action_type="auth.superuser.activate", initiated_by="alice", payload={}
    )

    with pytest.raises(repository.MissingRequiredPermissionError):
        await repository.approve_request(session, request.id, approved_by="bob")


async def test_approve_request_allows_approver_with_required_permission(session):
    await repository.set_approval_config(
        session,
        "auth.superuser.activate",
        requires_approval=True,
        required_permission="breakglass.approve",
    )
    await _grant_permission(
        session, principal_id="alice", role_name="approver1", permissions=["breakglass.approve"]
    )
    await _grant_permission(
        session, principal_id="bob", role_name="approver2", permissions=["breakglass.approve"]
    )
    request = await repository.create_approval_request(
        session, action_type="auth.superuser.activate", initiated_by="alice", payload={}
    )

    approved = await repository.approve_request(session, request.id, approved_by="bob")

    assert approved.status == "approved"


async def test_required_permission_none_does_not_affect_existing_action_types(session):
    """Regression: `required_permission=None` (Default) darf bestehende,
    ungegatete Aktionstypen (Scope-Lock/Force-Unlock, P6-S4) nicht
    beeinträchtigen."""
    request = await repository.create_approval_request(
        session, action_type="document.force_unlock", initiated_by="alice", payload={}
    )

    approved = await repository.approve_request(session, request.id, approved_by="bob")

    assert approved.status == "approved"


async def test_require_capability_raises_when_missing(session):
    with pytest.raises(repository.MissingRequiredPermissionError):
        await repository.require_capability(session, "alice", "system.not_shutdown.trigger")


async def test_require_capability_passes_when_held(session):
    await _grant_permission(
        session,
        principal_id="alice",
        role_name="emergency",
        permissions=["system.not_shutdown.trigger"],
    )

    await repository.require_capability(session, "alice", "system.not_shutdown.trigger")


async def test_get_or_seed_maintenance_mode_defaults_to_inactive(session):
    mode = await repository.get_or_seed_maintenance_mode(session)

    assert mode.active is False
    assert mode.triggered_by is None


async def test_get_or_seed_maintenance_mode_is_idempotent(session):
    first = await repository.get_or_seed_maintenance_mode(session)
    second = await repository.get_or_seed_maintenance_mode(session)

    assert first.id == second.id == repository.MAINTENANCE_MODE_ID


async def test_activate_maintenance_mode_sets_fields(session):
    mode = await repository.activate_maintenance_mode(
        session, triggered_by="alice", reason="Verdacht auf unautorisierten Zugriff"
    )

    assert mode.active is True
    assert mode.triggered_by == "alice"
    assert mode.reason == "Verdacht auf unautorisierten Zugriff"
    assert mode.activated_at is not None
    assert mode.lifted_by is None


async def test_lift_maintenance_mode_clears_active_flag(session):
    await repository.activate_maintenance_mode(session, triggered_by="alice", reason=None)

    mode = await repository.lift_maintenance_mode(session, lifted_by="superuser-id")

    assert mode.active is False
    assert mode.lifted_by == "superuser-id"
    assert mode.lifted_at is not None


async def test_reactivating_after_lift_clears_previous_lift_fields(session):
    await repository.activate_maintenance_mode(session, triggered_by="alice", reason=None)
    await repository.lift_maintenance_mode(session, lifted_by="superuser-id")

    mode = await repository.activate_maintenance_mode(session, triggered_by="bob", reason="Erneut")

    assert mode.active is True
    assert mode.triggered_by == "bob"
    assert mode.lifted_by is None
    assert mode.lifted_at is None


# --- Stellvertretung bei Abwesenheit (4.4a, P14-S11) -------------------------


async def _create_delegation(
    session,
    *,
    delegator="alice",
    deputy="bob",
    starts_delta=timedelta(days=-1),
    ends_delta=timedelta(days=1),
    scope_object_type_ids=None,
    scope_process_definition_ids=None,
    scope_folder_resource_ids=None,
    scope_case_resource_ids=None,
):
    now = datetime.now(UTC)
    return await repository.create_delegation(
        session,
        delegator_principal_id=delegator,
        deputy_principal_id=deputy,
        starts_at=now + starts_delta,
        ends_at=now + ends_delta,
        scope_object_type_ids=scope_object_type_ids,
        scope_process_definition_ids=scope_process_definition_ids,
        scope_folder_resource_ids=scope_folder_resource_ids,
        scope_case_resource_ids=scope_case_resource_ids,
    )


async def test_create_delegation_roundtrips(session):
    delegation = await _create_delegation(session)

    fetched = await repository.get_delegation(session, delegation.id)

    assert fetched is not None
    assert fetched.delegator_principal_id == "alice"
    assert fetched.deputy_principal_id == "bob"
    assert fetched.revoked_at is None


async def test_list_delegations_filters_by_delegator_and_deputy(session):
    await _create_delegation(session, delegator="alice", deputy="bob")
    await _create_delegation(session, delegator="alice", deputy="carol")
    await _create_delegation(session, delegator="dave", deputy="bob")

    for_alice = await repository.list_delegations(session, delegator_principal_id="alice")
    assert len(for_alice) == 2

    for_bob = await repository.list_delegations(session, deputy_principal_id="bob")
    assert len(for_bob) == 2


async def test_list_delegations_active_only_excludes_revoked_and_out_of_window(session):
    active = await _create_delegation(session, delegator="alice", deputy="bob")
    await _create_delegation(
        session,
        delegator="alice",
        deputy="carol",
        starts_delta=timedelta(days=5),
        ends_delta=timedelta(days=10),
    )
    revoked = await _create_delegation(session, delegator="alice", deputy="dave")
    await repository.revoke_delegation(session, revoked.id, revoked_by="alice")

    results = await repository.list_delegations(
        session, delegator_principal_id="alice", active_only=True
    )

    assert [d.id for d in results] == [active.id]


async def test_revoke_delegation_is_idempotent_and_keeps_first_revoker(session):
    delegation = await _create_delegation(session)

    await repository.revoke_delegation(session, delegation.id, revoked_by="alice")
    twice = await repository.revoke_delegation(session, delegation.id, revoked_by="admin")

    assert twice.revoked_by == "alice"


async def test_revoke_delegation_unknown_id_raises_not_found(session):
    with pytest.raises(repository.NotFoundError):
        await repository.revoke_delegation(session, "does-not-exist", revoked_by="alice")


async def test_is_delegation_active_false_when_before_window(session):
    now = datetime.now(UTC)
    delegation = repository.Delegation(
        id="d1",
        delegator_principal_id="alice",
        deputy_principal_id="bob",
        starts_at=now + timedelta(days=1),
        ends_at=now + timedelta(days=2),
        scope_object_type_ids=None,
        scope_process_definition_ids=None,
        scope_folder_resource_ids=None,
        created_at=now,
    )
    assert repository.is_delegation_active(delegation, now) is False


async def test_is_delegation_active_false_when_after_window(session):
    now = datetime.now(UTC)
    delegation = repository.Delegation(
        id="d1",
        delegator_principal_id="alice",
        deputy_principal_id="bob",
        starts_at=now - timedelta(days=2),
        ends_at=now - timedelta(days=1),
        scope_object_type_ids=None,
        scope_process_definition_ids=None,
        scope_folder_resource_ids=None,
        created_at=now,
    )
    assert repository.is_delegation_active(delegation, now) is False


async def test_is_active_deputy_for_true_without_scope_restriction(session):
    await _create_delegation(session, delegator="alice", deputy="bob")

    assert await repository.is_active_deputy_for(
        session, deputy_principal_id="bob", delegator_principal_id="alice"
    )


async def test_is_active_deputy_for_false_without_any_delegation(session):
    assert not await repository.is_active_deputy_for(
        session, deputy_principal_id="bob", delegator_principal_id="alice"
    )


async def test_is_active_deputy_for_respects_process_definition_scope(session):
    await _create_delegation(
        session, delegator="alice", deputy="bob", scope_process_definition_ids=[7]
    )

    assert await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        process_definition_id=7,
    )
    assert not await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        process_definition_id=9,
    )
    # Ohne mitgelieferte process_definition_id gilt eine gesetzte Scope-Liste
    # als NICHT erfüllt (fail closed), siehe repository._delegation_scope_matches.
    assert not await repository.is_active_deputy_for(
        session, deputy_principal_id="bob", delegator_principal_id="alice"
    )


async def test_is_active_deputy_for_respects_folder_and_object_type_scope(session):
    await _create_delegation(
        session,
        delegator="alice",
        deputy="bob",
        scope_object_type_ids=[3],
        scope_folder_resource_ids=["folder-a"],
    )

    assert await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        object_type_id=3,
        folder_resource_id="folder-a",
    )
    assert not await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        object_type_id=3,
        folder_resource_id="folder-b",
    )


async def test_is_active_deputy_for_respects_case_resource_scope(session):
    """Post-Roadmap Phase 39 Session 4 (ADR 0154) - the fourth scope
    dimension, same fail-open/fail-closed shape as the other three."""
    await _create_delegation(
        session,
        delegator="alice",
        deputy="bob",
        scope_process_definition_ids=[7],
        scope_case_resource_ids=["case-a"],
    )

    assert await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        process_definition_id=7,
        case_resource_id="case-a",
    )
    # A different case in the SAME process-definition family is not enough -
    # both set dimensions must match, this is a strictly narrower scope.
    assert not await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        process_definition_id=7,
        case_resource_id="case-b",
    )
    # No case_resource_id supplied at all - fail closed, same as the other
    # three dimensions.
    assert not await repository.is_active_deputy_for(
        session,
        deputy_principal_id="bob",
        delegator_principal_id="alice",
        process_definition_id=7,
    )


async def test_ensure_everyone_role_seeds_role_and_root_assignment(session):
    await repository.ensure_everyone_role(session)

    role = await repository.get_role_by_name(session, repository.EVERYONE_ROLE_NAME)
    assert role is not None
    assert role.permissions == repository.EVERYONE_ROLE_PERMISSIONS
    assignments = await repository.list_role_assignments(
        session, principal_id=repository.EVERYONE_PRINCIPAL_ID, resource_id=ROOT_RESOURCE_ID
    )
    assert len(assignments) == 1
    assert assignments[0].principal_type == repository.EVERYONE_PRINCIPAL_TYPE
    assert assignments[0].role_id == role.id


async def test_ensure_everyone_role_is_idempotent(session):
    await repository.ensure_everyone_role(session)
    await repository.ensure_everyone_role(session)

    roles = await repository.list_roles(session)
    assert len([r for r in roles if r.name == repository.EVERYONE_ROLE_NAME]) == 1
    assignments = await repository.list_role_assignments(
        session, principal_id=repository.EVERYONE_PRINCIPAL_ID, resource_id=ROOT_RESOURCE_ID
    )
    assert len(assignments) == 1


async def test_everyone_assignment_applies_to_an_arbitrary_unknown_principal(session):
    await repository.ensure_everyone_role(session)

    entry = await repository.get_effective_permissions(
        session, "some-random-principal", ROOT_RESOURCE_ID
    )

    assert set(entry.permissions) == set(repository.EVERYONE_ROLE_PERMISSIONS)
    assert entry.roles == [repository.EVERYONE_ROLE_NAME]


async def test_everyone_assignment_is_inherited_like_any_root_assignment(session):
    await repository.ensure_everyone_role(session)
    await _add_child(session, "folder-a")

    entry = await repository.get_effective_permissions(session, "some-random-principal", "folder-a")

    assert set(entry.permissions) == set(repository.EVERYONE_ROLE_PERMISSIONS)


async def test_everyone_assignment_respects_broken_inheritance(session):
    await repository.ensure_everyone_role(session)
    await _add_child(session, "folder-a", inherit=False)

    entry = await repository.get_effective_permissions(session, "some-random-principal", "folder-a")

    assert entry.permissions == []
    assert entry.roles == []


async def test_everyone_assignment_combines_with_individual_assignment(session):
    await repository.ensure_everyone_role(session)
    editor = await repository.create_role(session, "Editor", "", ["document.write"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="alice",
        role_id=editor.id,
        resource_id=ROOT_RESOURCE_ID,
    )

    entry = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)

    assert set(entry.permissions) == {"document.write", *repository.EVERYONE_ROLE_PERMISSIONS}


# --- Cache-generation race (P84-S1, ADR 0239) ---------------------------------
#
# Each test forces the exact interleaving deterministically: a recompute in
# session A is paused right after it collected the roles, a permission change
# commits in session B, then A finishes and commits. Before P84-S1 the stale
# row A wrote outlived the invalidating DELETE and answered every later
# lookup; now it carries the old generation and a fresh lookup recomputes.


async def _paused_recompute(monkeypatch, factory, principal_id, gate, started):
    """Runs get_effective_permissions in its own session, pausing after the
    role collection until ``gate`` is set; commits at the end."""
    real_collect = repository._collect_effective_roles

    async def collect_then_wait(session, pid, rid):
        roles = await real_collect(session, pid, rid)
        started.set()
        await gate.wait()
        return roles

    monkeypatch.setattr(repository, "_collect_effective_roles", collect_then_wait)
    async with factory() as s:
        entry = await repository.get_effective_permissions(s, principal_id, ROOT_RESOURCE_ID)
        await s.commit()
    monkeypatch.setattr(repository, "_collect_effective_roles", real_collect)
    return entry


async def _fresh_permissions(factory, principal_id):
    async with factory() as s:
        entry = await repository.get_effective_permissions(s, principal_id, ROOT_RESOURCE_ID)
        await s.commit()
        return entry.permissions


async def test_grant_committed_during_recompute_is_not_hidden_by_stale_row(
    engine, session, monkeypatch
):
    factory = make_session_factory(engine)
    role = await repository.create_role(session, "race-grant", "", ["race.read"])
    await session.commit()
    gate, started = asyncio.Event(), asyncio.Event()

    reader = asyncio.create_task(
        _paused_recompute(monkeypatch, factory, "race-user", gate, started)
    )
    await started.wait()
    # The grant commits while the recompute holds the pre-grant role set.
    async with factory() as writer:
        await repository.create_role_assignment(
            writer,
            principal_type="user",
            principal_id="race-user",
            role_id=role.id,
            resource_id=ROOT_RESOURCE_ID,
        )
        await writer.commit()
    gate.set()
    stale = await reader

    assert "race.read" not in stale.permissions  # what the paused request saw
    assert "race.read" in await _fresh_permissions(factory, "race-user")


async def test_revoke_committed_during_recompute_is_not_undone_by_stale_row(
    engine, session, monkeypatch
):
    factory = make_session_factory(engine)
    role = await repository.create_role(session, "race-revoke", "", ["race.write"])
    assignment = await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="race-user",
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    await session.commit()
    gate, started = asyncio.Event(), asyncio.Event()

    reader = asyncio.create_task(
        _paused_recompute(monkeypatch, factory, "race-user", gate, started)
    )
    await started.wait()
    async with factory() as writer:
        await repository.delete_role_assignment(writer, assignment.id)
        await writer.commit()
    gate.set()
    stale = await reader

    assert "race.write" in stale.permissions
    # The revoked permission must not survive in the cache.
    assert "race.write" not in await _fresh_permissions(factory, "race-user")


async def test_row_inserted_before_invalidation_but_committed_after_is_ignored(engine, session):
    """The second interleaving: the recompute already INSERTed (uncommitted,
    invisible to the writer's DELETE) when the change commits; it commits
    afterwards."""
    factory = make_session_factory(engine)
    role = await repository.create_role(session, "race-late", "", ["race.late"])
    await session.commit()

    async with factory() as reader:
        before = await repository.get_effective_permissions(reader, "race-user", ROOT_RESOURCE_ID)
        async with factory() as writer:
            await repository.create_role_assignment(
                writer,
                principal_type="user",
                principal_id="race-user",
                role_id=role.id,
                resource_id=ROOT_RESOURCE_ID,
            )
            await writer.commit()
        await reader.commit()

    assert "race.late" not in before.permissions
    assert "race.late" in await _fresh_permissions(factory, "race-user")


async def test_cache_hit_within_one_generation_and_bump_on_invalidate(session):
    first = await repository.get_effective_permissions(session, "gen-user", ROOT_RESOURCE_ID)
    generation = await repository.current_cache_generation(session)
    again = await repository.get_effective_permissions(session, "gen-user", ROOT_RESOURCE_ID)
    assert again.generation == first.generation == generation

    await repository.invalidate_cache(session)
    assert await repository.current_cache_generation(session) == generation + 1


# --- P89-S4 (ADR 0254): registering a node no longer clears the cache --------


async def test_a_deny_for_an_unregistered_resource_is_not_cached(session):
    """What makes it safe to skip invalidation on registration: no cached
    answer for a resource can exist before its node does."""
    from permission_service.models import EffectivePermissionCache

    viewer = await repository.create_role(session, "Viewer", "", ["read"])
    await repository.create_role_assignment(
        session,
        principal_type="user",
        principal_id="bob",
        role_id=viewer.id,
        resource_id=ROOT_RESOURCE_ID,
    )
    before = await repository.get_effective_permissions(session, "bob", "doc-not-yet-there")
    assert before.permissions == []
    assert await session.get(EffectivePermissionCache, ("bob", "doc-not-yet-there")) is None

    generation = await repository.current_cache_generation(session)
    await repository.create_resource_node(
        session, "doc-not-yet-there", ROOT_RESOURCE_ID, "document"
    )
    # Registered: inherits root's assignment at once, without any invalidation.
    after = await repository.get_effective_permissions(session, "bob", "doc-not-yet-there")
    assert after.permissions == ["read"]
    assert await repository.current_cache_generation(session) == generation


async def test_registering_a_node_keeps_existing_cache_entries(session):
    """The load-test regression: every upload's registration used to clear
    the whole cache. A new leaf changes nobody's existing permissions."""
    await repository.get_effective_permissions(session, "carol", ROOT_RESOURCE_ID)
    generation = await repository.current_cache_generation(session)

    for i in range(3):
        await repository.create_resource_node(session, f"upload-{i}", ROOT_RESOURCE_ID, "document")

    assert await repository.current_cache_generation(session) == generation
    cached = await repository.get_effective_permissions(session, "carol", ROOT_RESOURCE_ID)
    assert cached.generation == generation  # still the same, still a hit


# --- Approval recipients (P90-S3, ADR 0247) ----------------------------------


async def _assign(session, principal_type, principal_id, role):
    await repository.create_role_assignment(
        session,
        principal_type=principal_type,
        principal_id=principal_id,
        role_id=role.id,
        resource_id=ROOT_RESOURCE_ID,
    )


async def test_recipients_follow_role_then_required_permission_then_approval_notify(session):
    notify = await repository.create_role(session, "approval-recipients", "", ["approval.notify"])
    breakglass = await repository.create_role(session, "bg", "", ["breakglass.approve"])
    custom = await repository.create_role(session, "Registratur", "", ["folder.read"])
    await _assign(session, "user", "nora", notify)
    await _assign(session, "user", "bert", breakglass)
    await _assign(session, "user", "rita", custom)

    # Nothing configured: the approval.notify holders.
    assert await repository.resolve_approval_recipients(session, "document.force_delete") == (
        "approval_notify",
        ["nora"],
        False,
    )
    # A required permission: exactly who may decide.
    await repository.set_approval_config(
        session,
        "auth.superuser.activate",
        requires_approval=True,
        required_permission="breakglass.approve",
    )
    assert await repository.resolve_approval_recipients(session, "auth.superuser.activate") == (
        "required_permission",
        ["bert"],
        False,
    )
    # A recipient role wins over both.
    await repository.set_approval_config(
        session, "auth.superuser.activate", requires_approval=True, recipient_role="Registratur"
    )
    source, recipients, _ = await repository.resolve_approval_recipients(
        session, "auth.superuser.activate"
    )
    assert (source, recipients) == ("recipient_role", ["rita"])


async def test_recipients_expand_groups_skip_everyone_services_and_the_initiator(session):
    notify = await repository.create_role(session, "approval-recipients", "", ["approval.notify"])
    group = await repository.create_group(session, "Amtsleitung", "")
    await repository.add_group_member(session, group.id, "anna")
    await repository.add_group_member(session, group.id, "otto")
    await _assign(session, "group", group.id, notify)
    await _assign(session, "group", "everyone", notify)
    await _assign(session, "service", "config-service", notify)

    source, recipients, truncated = await repository.resolve_approval_recipients(
        session, "folder.force_delete", initiated_by="otto"
    )
    assert (source, recipients, truncated) == ("approval_notify", ["anna"], False)


async def test_recipients_are_capped(session, monkeypatch):
    notify = await repository.create_role(session, "approval-recipients", "", ["approval.notify"])
    for i in range(4):
        await _assign(session, "user", f"u{i}", notify)
    monkeypatch.setattr(repository, "APPROVAL_RECIPIENT_LIMIT", 3)
    _, recipients, truncated = await repository.resolve_approval_recipients(session, "x.y")
    assert (recipients, truncated) == (["u0", "u1", "u2"], True)


async def test_approval_config_only_changes_what_is_passed(session):
    """The bug P90-S3 fixed: toggling `requires_approval` alone cleared
    `required_permission` (the config import did exactly that)."""
    await repository.create_role(session, "Registratur", "", [])
    await repository.set_approval_config(
        session, "a.b", requires_approval=True, required_permission="breakglass.approve"
    )
    await repository.set_approval_config(session, "a.b", requires_approval=False)
    config = await repository.get_approval_config(session, "a.b")
    assert (config.requires_approval, config.required_permission) == (False, "breakglass.approve")

    await repository.set_approval_config(
        session, "a.b", requires_approval=True, recipient_role="Registratur"
    )
    await repository.set_approval_config(
        session, "a.b", requires_approval=True, required_permission=None
    )
    config = await repository.get_approval_config(session, "a.b")
    assert (config.required_permission, config.recipient_role) == (None, "Registratur")
    with pytest.raises(repository.UnknownRoleError):
        await repository.set_approval_config(
            session, "a.b", requires_approval=True, recipient_role="gibt-es-nicht"
        )
