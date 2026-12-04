"""Shares with people of other tenants (P105-S48, ADR 0288 Decision 5).

On a shared realm a tenant can share a folder or a case with a person of
another tenant, who stays a person of their own tenant and becomes a *guest*
here:

- permission-service marks them as a guest principal: outside "everyone",
  only „Lesen" or „Bearbeiten", only on folders and cases, no groups;
- the share's right is an ordinary role assignment on the object;
- at login Keycloak signs the guest in (one realm), the tenant check refuses
  their token, and auth-service - finding an active share - issues a token
  of its own instead: local issuer, the single role `og-guest`, the claims
  `og_guest` and `og_home_tenant`. The gateway passes local tokens with
  their roles, so every service sees `X-DMS-Roles: og-guest` (document-
  service traces each view and download of a guest);
- revoking removes the role assignment, so access ends at once; the guest
  token can't be refreshed without an active share. The guest mark stays
  (otherwise a still-valid guest token would get everyone's rights); it goes
  when the person is admitted to the tenant as a member.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service.models import TenantShare

GUEST_ROLE = "og-guest"
GUEST_CLAIM = "og_guest"
HOME_TENANT_CLAIM = "og_home_tenant"


def is_guest_token(claims: dict) -> bool:
    return bool(claims.get(GUEST_CLAIM))


def guest_claims(raw_claims: dict, home_tenants: list[str]) -> dict:
    """What a guest token says about the guest besides `sub`/username."""
    return {
        GUEST_CLAIM: True,
        HOME_TENANT_CLAIM: home_tenants,
        "email": raw_claims.get("email"),
        "name": raw_claims.get("name"),
    }


def _active(guest_sub: str):
    return select(TenantShare).where(
        TenantShare.guest_sub == guest_sub, TenantShare.revoked_at.is_(None)
    )


async def has_active_share(session: AsyncSession, guest_sub: str) -> bool:
    return (await session.scalar(_active(guest_sub).limit(1))) is not None


async def active_shares(session: AsyncSession, guest_sub: str) -> list[TenantShare]:
    return list(await session.scalars(_active(guest_sub)))


async def find_active(
    session: AsyncSession, *, guest_sub: str, resource_id: str, role: str
) -> TenantShare | None:
    return await session.scalar(
        _active(guest_sub).where(TenantShare.resource_id == resource_id, TenantShare.role == role)
    )


async def list_shares(session: AsyncSession, *, include_revoked: bool) -> list[TenantShare]:
    query = select(TenantShare).order_by(TenantShare.created_at.desc())
    if not include_revoked:
        query = query.where(TenantShare.revoked_at.is_(None))
    return list(await session.scalars(query))
