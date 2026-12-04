"""Shares with people and groups of other tenants (P105-S48/S49, ADR 0288
Decision 5).

On a shared realm a tenant can share a folder or a case with a person or a
group of another tenant. The people stay people of their own tenant and
become *guests* here:

- permission-service marks a guest as a guest principal: outside
  "everyone", only „Lesen" or „Bearbeiten", only on folders and cases, no
  groups of this tenant. A group share's right sits on a *guest group*
  (`source="guest"`, the home group's path), whose members auth-service sets
  at each guest login from the groups the person has at home;
- the share's right is an ordinary role assignment on the object;
- at login Keycloak signs the guest in (one realm), the tenant check refuses
  their token, and auth-service - finding a share that applies - issues a
  token of its own instead: local issuer, the single role `og-guest`, the
  claims `og_guest`, `og_home_tenant` and `og_groups`. The gateway passes
  local tokens with their roles, so every service sees
  `X-DMS-Roles: og-guest` (document-service traces each view and download
  of a guest);
- revoking removes the role assignment, so access ends at once; the guest
  token can't be refreshed without a share that applies. The guest mark
  stays (otherwise a still-valid guest token would get everyone's rights);
  it goes when the person is admitted to the tenant as a member.

The home tenant learns of a share through the platform (P105-S49): the
sharing tenant keeps each share's notice pending (`notice_created_at`,
`notice_revoked_at`) until fleet-management has collected it
(`GET /platform/share-notices`) and delivered it to the home tenant
(`POST /platform/share-notices/inbox`), which records it as a
`ReceivedShare` - the source of „Geteilt aus Mandant X" and the home
tenant's audit of the share's receipt and end.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service.models import ReceivedShare, TenantShare

GUEST_ROLE = "og-guest"
GUEST_CLAIM = "og_guest"
HOME_TENANT_CLAIM = "og_home_tenant"
GUEST_GROUPS_CLAIM = "og_groups"
# A share with a person the sharing side can't see yet - a person of a
# tenant with a Keycloak of its own who hasn't signed in through the platform,
# or the platform's person in such a tenant (P105-S50). It waits for their
# first sign-in, bound by tenant, home username and email.
PENDING_PERSON = "pending_person"


def is_guest_token(claims: dict) -> bool:
    return bool(claims.get(GUEST_CLAIM))


def guest_claims(raw_claims: dict, home_tenants: list[str], groups: list[str]) -> dict:
    """What a guest token says about the guest besides `sub`/username:
    `og_groups` are the home groups that some share here applies to."""
    return {
        GUEST_CLAIM: True,
        HOME_TENANT_CLAIM: home_tenants,
        GUEST_GROUPS_CLAIM: groups,
        "email": raw_claims.get("email"),
        "name": raw_claims.get("name"),
    }


def _active():
    return select(TenantShare).where(TenantShare.revoked_at.is_(None))


def _applying(guest_sub: str, groups: list[str]):
    """Active shares with this person or with one of their home groups."""
    conditions = [TenantShare.guest_sub == guest_sub]
    if groups:
        conditions.append(TenantShare.guest_group.in_(groups))
    return _active().where(or_(*conditions))


async def applicable_shares(
    session: AsyncSession, guest_sub: str, groups: list[str]
) -> list[TenantShare]:
    return list(await session.scalars(_applying(guest_sub, groups).order_by(TenantShare.id)))


async def pending_for(
    session: AsyncSession, *, home_username: str, email: str | None, tenants: list[str]
) -> list[TenantShare]:
    """Shares waiting for this person's first sign-in (P105-S50)."""
    if not email:
        return []
    query = _active().where(
        TenantShare.state == PENDING_PERSON,
        TenantShare.guest_sub.is_(None),
        TenantShare.guest_group.is_(None),
        func.lower(TenantShare.guest_username) == home_username.strip().lower(),
        func.lower(TenantShare.guest_email) == email.strip().lower(),
    )
    rows = list(await session.scalars(query.order_by(TenantShare.id)))
    return [row for row in rows if set(home_tenants(row)) & set(tenants)]


async def find_pending(
    session: AsyncSession, *, resource_id: str, role: str, username: str, tenant: str
) -> TenantShare | None:
    query = _active().where(
        TenantShare.state == PENDING_PERSON,
        TenantShare.resource_id == resource_id,
        TenantShare.role == role,
        func.lower(TenantShare.guest_username) == username.strip().lower(),
        TenantShare.home_tenants == tenant,
    )
    return await session.scalar(query)


async def active_shares(session: AsyncSession, guest_sub: str) -> list[TenantShare]:
    """Active shares with this person themselves (not through a group)."""
    return list(await session.scalars(_active().where(TenantShare.guest_sub == guest_sub)))


async def active_group_shares(session: AsyncSession, group: str) -> list[TenantShare]:
    return list(await session.scalars(_active().where(TenantShare.guest_group == group)))


async def find_active(
    session: AsyncSession,
    *,
    resource_id: str,
    role: str,
    guest_sub: str | None = None,
    group: str | None = None,
) -> TenantShare | None:
    query = _active().where(TenantShare.resource_id == resource_id, TenantShare.role == role)
    if group is not None:
        query = query.where(TenantShare.guest_group == group)
    else:
        query = query.where(TenantShare.guest_sub == guest_sub)
    return await session.scalar(query)


async def list_shares(
    session: AsyncSession, *, include_revoked: bool, resource_id: str | None = None
) -> list[TenantShare]:
    query = select(TenantShare).order_by(TenantShare.created_at.desc())
    if not include_revoked:
        query = query.where(TenantShare.revoked_at.is_(None))
    if resource_id is not None:
        query = query.where(TenantShare.resource_id == resource_id)
    return list(await session.scalars(query))


def home_tenants(share: TenantShare) -> list[str]:
    return [t for t in share.home_tenants.split(",") if t]


# --- the home tenant's notice, relayed by the platform (P105-S49) ----------


def _notice(share: TenantShare, kind: str) -> dict:
    return {
        "share_id": share.id,
        "kind": kind,  # created | revoked
        "home_tenants": home_tenants(share),
        "guest_sub": share.guest_sub,
        "guest_username": share.guest_username,
        # The person's username at home (P105-S50): the home tenant finds them
        # by it, since a sharing tenant with its own Keycloak knows them by a
        # brokered account only.
        "guest_home_username": share.guest_username,
        "guest_group": share.guest_group,
        "resource_id": share.resource_id,
        "resource_type": share.resource_type,
        "label": share.label,
        "role": share.role,
        "shared_at": share.created_at.isoformat(),
        "revoked_at": share.revoked_at.isoformat() if share.revoked_at else None,
    }


async def pending_notices(session: AsyncSession, limit: int = 200) -> list[dict]:
    """Notices the home tenants haven't got yet: a share's creation, and its
    end once revoked (both for a share revoked before its first relay)."""
    query = (
        select(TenantShare)
        .where(
            or_(
                TenantShare.notice_created_at.is_(None),
                TenantShare.revoked_at.is_not(None) & TenantShare.notice_revoked_at.is_(None),
            )
        )
        .order_by(TenantShare.id)
        .limit(limit)
    )
    notices: list[dict] = []
    for share in await session.scalars(query):
        if share.notice_created_at is None:
            notices.append(_notice(share, "created"))
        if share.revoked_at is not None and share.notice_revoked_at is None:
            notices.append(_notice(share, "revoked"))
    return notices


async def acknowledge(session: AsyncSession, items: list[dict]) -> int:
    """Marks delivered notices; the number marked."""
    now, marked = datetime.now(UTC), 0
    for item in items:
        share = await session.get(TenantShare, int(item["share_id"]))
        if share is None:
            continue
        if item["kind"] == "created" and share.notice_created_at is None:
            share.notice_created_at, marked = now, marked + 1
        elif item["kind"] == "revoked" and share.notice_revoked_at is None:
            share.notice_revoked_at, marked = now, marked + 1
    return marked


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def receive(
    session: AsyncSession, from_tenant: str, notices: list[dict]
) -> list[tuple[str, ReceivedShare]]:
    """Records delivered notices at the home tenant; returns what changed
    (`received` or `ended`) for the audit trail. Delivering twice changes
    nothing."""
    changes: list[tuple[str, ReceivedShare]] = []
    for notice in notices:
        row = await session.scalar(
            select(ReceivedShare).where(
                ReceivedShare.from_tenant == from_tenant,
                ReceivedShare.share_id == int(notice["share_id"]),
            )
        )
        if row is None:
            row = ReceivedShare(
                from_tenant=from_tenant,
                share_id=int(notice["share_id"]),
                guest_sub=notice.get("guest_sub"),
                guest_username=notice.get("guest_home_username") or notice.get("guest_username"),
                guest_group=notice.get("guest_group"),
                resource_id=notice["resource_id"],
                resource_type=notice["resource_type"],
                label=notice.get("label"),
                role=notice["role"],
                shared_at=_when(notice.get("shared_at")) or datetime.now(UTC),
                received_at=datetime.now(UTC),
            )
            session.add(row)
            await session.flush()
            changes.append(("received", row))
        if notice["kind"] == "revoked" and row.ended_at is None:
            row.ended_at = _when(notice.get("revoked_at")) or datetime.now(UTC)
            changes.append(("ended", row))
    return changes


async def received_for(
    session: AsyncSession, sub: str, groups: list[str], username: str | None = None
) -> list[ReceivedShare]:
    """What other tenants currently share with this person (by account, or -
    since P105-S50 - by username, for a sharing tenant with its own Keycloak)
    or their groups."""
    conditions = [ReceivedShare.guest_sub == sub]
    if username:
        conditions.append(func.lower(ReceivedShare.guest_username) == username.lower())
    if groups:
        conditions.append(ReceivedShare.guest_group.in_(groups))
    query = (
        select(ReceivedShare)
        .where(ReceivedShare.ended_at.is_(None), or_(*conditions))
        .order_by(ReceivedShare.shared_at.desc())
    )
    return list(await session.scalars(query))
