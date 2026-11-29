"""Narrower cache invalidation (P101-S4): a role's definition reaches only its
holders, a structure change only its subtree. The two locks that keep it
race-free are checked directly (a waiting statement times out)."""

import uuid

import pytest
from dms_db_base import make_session_factory
from dms_eventbus_client import Event
from permission_service import repository
from permission_service.models import EffectivePermissionCache
from permission_service.settings import ROOT_RESOURCE_ID
from permission_service.structure_consumer import make_handler
from sqlalchemy import text


async def _is_hit(session, principal_id, resource_id=ROOT_RESOURCE_ID) -> bool:
    row = await session.get(
        EffectivePermissionCache, (principal_id, resource_id), populate_existing=True
    )
    if row is None:
        return False
    generation, principal_generation = await repository._cache_generations(session, principal_id)
    return row.generation == generation and row.principal_generation == principal_generation


async def _grant(session, principal_type, principal_id, role, resource_id=ROOT_RESOURCE_ID):
    return await repository.create_role_assignment(
        session,
        principal_type=principal_type,
        principal_id=principal_id,
        role_id=role.id,
        resource_id=resource_id,
    )


async def test_a_role_change_reaches_only_its_holders(session):
    editor = await repository.create_role(session, "Editor-n", "", ["write"])
    viewer = await repository.create_role(session, "Viewer-n", "", ["read"])
    group = await repository.create_group(session, "Redaktion-n", "")
    await repository.add_group_member(session, group.id, "gina")
    await _grant(session, "user", "alice", editor)
    await _grant(session, "group", group.id, editor)
    await _grant(session, "user", "bob", viewer)
    for principal in ("alice", "bob", "gina"):
        await repository.get_effective_permissions(session, principal, ROOT_RESOURCE_ID)
    global_before = await repository.current_cache_generation(session)

    # A new role: nobody holds it, nothing is invalidated.
    await repository.create_role(session, "Neu-n", "", ["x"])
    await repository.update_role(session, editor.id, description="", permissions=["write", "sign"])

    assert await repository.current_cache_generation(session) == global_before
    assert await _is_hit(session, "bob")
    assert not await _is_hit(session, "alice") and not await _is_hit(session, "gina")
    gina = await repository.get_effective_permissions(session, "gina", ROOT_RESOURCE_ID)
    assert set(gina.permissions) == {"write", "sign"}

    await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    await repository.delete_role(session, editor.id)
    assert await _is_hit(session, "bob")
    alice = await repository.get_effective_permissions(session, "alice", ROOT_RESOURCE_ID)
    assert alice.permissions == []
    assert await repository.current_cache_generation(session) == global_before


async def _publish(factory, event_type, **payload):
    handler = make_handler(factory)
    await handler(
        Event(event_type=event_type, service_name="folder-service", payload=payload).to_bytes()
    )


async def test_a_move_invalidates_only_the_moved_subtree(engine):
    factory = make_session_factory(engine)
    a, a1, a1x, b = (f"n-{uuid.uuid4().hex[:8]}" for _ in range(4))
    async with factory() as session:
        await repository.ensure_root_resource(session)
        await repository.create_resource_node(session, a, ROOT_RESOURCE_ID)
        await repository.create_resource_node(session, a1, a)
        await repository.create_resource_node(session, a1x, a1)
        await repository.create_resource_node(session, b, ROOT_RESOURCE_ID)
        role = await repository.create_role(session, "Akte-n", "", ["read"])
        await _grant(session, "user", "carla", role, resource_id=a)
        for resource in (a, a1, a1x, b):
            await repository.get_effective_permissions(session, "carla", resource)
        global_before = await repository.current_cache_generation(session)
        await session.commit()

    await _publish(factory, "folder.resource.moved", resource_id=a1, new_parent_id=b)

    async with factory() as session:
        assert await repository.current_cache_generation(session) == global_before
        assert await _is_hit(session, "carla", a) and await _is_hit(session, "carla", b)
        assert not await _is_hit(session, "carla", a1)
        assert not await _is_hit(session, "carla", a1x)  # descendants too
        moved = await repository.get_effective_permissions(session, "carla", a1x)
        assert moved.permissions == []  # no longer below A
        await session.commit()

    await _publish(factory, "folder.resource.deleted", resource_id=b)
    async with factory() as session:
        assert await _is_hit(session, "carla", a)
        assert not await _is_hit(session, "carla", a1x)


async def test_an_inherit_change_invalidates_only_below(session):
    top, child, other = (f"n-{uuid.uuid4().hex[:8]}" for _ in range(3))
    await repository.create_resource_node(session, top, ROOT_RESOURCE_ID)
    await repository.create_resource_node(session, child, top)
    await repository.create_resource_node(session, other, ROOT_RESOURCE_ID)
    role = await repository.create_role(session, "Erbe-n", "", ["read"])
    await _grant(session, "user", "dora", role)
    for resource in (top, child, other):
        assert (await repository.get_effective_permissions(session, "dora", resource)).permissions
    await repository.set_resource_inherit(session, top, False)
    assert await _is_hit(session, "dora", other)
    assert not await _is_hit(session, "dora", child)
    assert (await repository.get_effective_permissions(session, "dora", child)).permissions == []


async def test_a_computation_in_progress_holds_off_a_structure_change(engine):
    """The structure lock: while a cache miss computes (shared), a move
    (exclusive) waits - so the miss's row is written before the move deletes
    it, never after."""
    factory = make_session_factory(engine)
    node = f"n-{uuid.uuid4().hex[:8]}"
    async with factory() as setup:
        await repository.ensure_root_resource(setup)
        await repository.create_resource_node(setup, node, ROOT_RESOURCE_ID)
        await setup.commit()
    async with factory() as reader:
        await repository.get_effective_permissions(reader, "erik", node)  # holds shared
        async with factory() as mover:
            await mover.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(Exception, match="lock timeout"):
                await repository.invalidate_subtree(mover, node)
            await mover.rollback()
        await reader.commit()
    async with factory() as mover:
        await repository.invalidate_subtree(mover, node)
        await mover.commit()


async def test_a_role_change_waits_for_a_new_assignment_of_that_role(engine):
    """An assignment being created holds the role row (foreign key); the
    role change locks it FOR UPDATE and so waits - the new holder is then
    seen and invalidated."""
    factory = make_session_factory(engine)
    async with factory() as setup:
        await repository.ensure_root_resource(setup)
        role = await repository.create_role(setup, f"Wartet-{uuid.uuid4().hex[:6]}", "", ["r"])
        await setup.commit()
    async with factory() as admin:
        await _grant(admin, "user", "fritz", role)  # uncommitted
        async with factory() as other:
            await other.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(Exception, match="lock timeout"):
                await repository.update_role(other, role.id, description="", permissions=["r", "w"])
            await other.rollback()
        await admin.commit()
