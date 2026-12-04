"""auth-service in a platform tenant with a Keycloak of its own (P105-S50,
ADR 0288 Decisions 2, 3 and 5).

Such a tenant (`DMS_PLATFORM_TENANT` set, `DMS_KEYCLOAK_TENANT` empty) has
its own realm, whose people are its own - except those who came through the
platform's identity provider `platform` (brokering, set up by
`POST /platform/broker` when fleet-management applies it). Those accounts are
marked external (`og_external`) and carry their home username, tenants and
groups; they get in only as guests, with a share.

It can't read the platform's other tenants from the shared realm, so
fleet-management delivers them (`POST /platform/tenant-directory`), stored in
`platform_tenant`.
"""

from __future__ import annotations

from datetime import UTC, datetime

from dms_tenant_identity import broker
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakGetError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service.models import PlatformBroker, PlatformTenant


def _first(attributes: dict, name: str) -> str:
    return (attributes.get(name) or [""])[0]


def is_external(claims_or_attributes: dict) -> bool:
    """A token's claim or an account's attribute `og_external`."""
    value = claims_or_attributes.get(broker.EXTERNAL)
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value).lower() == "true"


def guest_profile(admin: KeycloakAdmin, user_id: str) -> dict | None:
    """A brokered person's home facts from this realm's account, or None
    when it's gone, disabled or not brokered from the platform."""
    try:
        raw = admin.get_user(user_id)
    except KeycloakGetError:
        return None
    attributes = raw.get("attributes") or {}
    if not raw.get("enabled", True) or not is_external(attributes):
        return None
    tenants = [t for t in attributes.get(broker.HOME_TENANT) or [] if t]
    if not tenants:
        return None
    return {
        "username": raw.get("username", ""),
        "home_username": _first(attributes, broker.HOME_USERNAME) or raw.get("username", ""),
        "email": raw.get("email"),
        "tenants": tenants,
        "groups": [g for g in attributes.get(broker.HOME_GROUPS) or [] if g],
    }


def find_brokered_guest(
    admin: KeycloakAdmin, tenant: str, username: str, email: str
) -> dict | None:
    """A person of another tenant who has signed in here through the platform
    before, or None - the share then waits for the first sign-in."""
    query = {"q": f"{broker.HOME_USERNAME}:{username.strip()} {broker.HOME_TENANT}:{tenant}"}
    for raw in admin.get_users(query) or []:
        attributes = raw.get("attributes") or {}
        if (
            is_external(attributes)
            and _first(attributes, broker.HOME_USERNAME).lower() == username.strip().lower()
            and (raw.get("email") or "").lower() == email.strip().lower()
            and tenant in (attributes.get(broker.HOME_TENANT) or [])
            and raw.get("enabled", True)
        ):
            return raw
    return None


def apply_broker(admin: KeycloakAdmin, *, client_id: str, payload: dict) -> dict:
    """This realm's side of the brokering: the identity provider `platform`
    (signing the platform's people in through the shared realm), the client
    `platform-broker` the shared realm signs this realm's people in with, and
    the guest marks in the tokens of this installation's own client. Returns
    the client for the platform."""
    endpoints = broker.realm_endpoints(
        payload["platform_public_url"], payload["platform_internal_url"], payload["platform_realm"]
    )
    broker.apply_platform_idp(
        admin,
        display_name=payload.get("display_name") or "Plattform-Konto",
        endpoints=endpoints,
        client_id=payload["client_id"],
        client_secret=payload["client_secret"],
    )
    secret = broker.ensure_platform_broker_client(admin, payload["redirect_uri"])
    broker.ensure_guest_claims(admin, client_id)
    return {"client_id": broker.PLATFORM_BROKER_CLIENT, "client_secret": secret}


# --- the platform's tenants, as delivered -----------------------------------


async def store_directory(session: AsyncSession, tenants: list[dict]) -> int:
    """Replaces the stored directory with the platform's current one."""
    now = datetime.now(UTC)
    await session.execute(delete(PlatformTenant))
    for entry in tenants:
        session.add(
            PlatformTenant(
                id=entry["id"],
                display_name=entry.get("display_name") or entry["id"],
                user_ui_url=entry.get("user_ui_url"),
                admin_ui_url=entry.get("admin_ui_url"),
                keycloak=entry.get("keycloak") or "shared",
                suspended=bool(entry.get("suspended")),
                updated_at=now,
            )
        )
    return len(tenants)


async def directory_entries(
    session: AsyncSession, tenants: list[str], current: str | None
) -> list[dict]:
    query = select(PlatformTenant).where(PlatformTenant.id.in_(tenants))
    rows = {row.id: row for row in await session.scalars(query)}
    result = []
    for tenant in tenants:
        row = rows.get(tenant)
        result.append(
            {
                "id": tenant,
                "display_name": row.display_name if row else tenant,
                "user_ui_url": row.user_ui_url if row else None,
                "admin_ui_url": row.admin_ui_url if row else None,
                "current": tenant == current,
            }
        )
    return result


async def other_tenants(session: AsyncSession, current: str | None) -> list[dict]:
    rows = await session.scalars(select(PlatformTenant).order_by(PlatformTenant.display_name))
    return [
        {
            "id": row.id,
            "display_name": row.display_name,
            "user_ui_url": row.user_ui_url,
            "admin_ui_url": row.admin_ui_url,
        }
        for row in rows
        if row.id != current
    ]


async def is_platform_tenant(session: AsyncSession, tenant: str) -> bool:
    return await session.get(PlatformTenant, tenant) is not None


async def broker_applied(session: AsyncSession) -> PlatformBroker | None:
    return await session.get(PlatformBroker, 1)


async def record_broker(session: AsyncSession, display_name: str) -> None:
    row = await session.get(PlatformBroker, 1)
    if row is None:
        session.add(PlatformBroker(id=1, display_name=display_name, applied_at=datetime.now(UTC)))
    else:
        row.display_name, row.applied_at = display_name, datetime.now(UTC)


async def suspended_tenants(session: AsyncSession, tenants: list[str]) -> set[str]:
    rows = await session.scalars(
        select(PlatformTenant.id).where(
            PlatformTenant.id.in_(tenants), PlatformTenant.suspended.is_(True)
        )
    )
    return set(rows)
