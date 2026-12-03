"""Names and mappers of tenants on a shared Keycloak realm (P105-S43/S44,
ADR 0288). Moved from auth-service in P105-S45, so fleet-management applies the
same names."""

from __future__ import annotations

TENANT_ATTRIBUTE = "og_tenant"


TENANT_CLAIM = "og_tenant"


CLIENT_TENANT_ATTRIBUTE = "dms.tenant"


# integration_clients.MARKER_ATTRIBUTE (not imported: that module imports this one).
INTEGRATION_MARKER = "dms.integration"


def group_root(tenant: str) -> str:
    return f"/{tenant}"


def directory_component_name(tenant: str) -> str:
    return f"og-doc-directory-{tenant}"


def idp_alias(tenant: str, alias: str) -> str:
    return f"{tenant}-{alias}"


def tenant_groups(groups: list[str], tenant: str) -> list[str]:
    """The tenant's group names from a token's `groups` claim (full paths on a
    shared realm): `/t2/Bauamt` -> `Bauamt`; other tenants' groups drop out."""
    prefix = f"{group_root(tenant)}/"
    return [g[len(prefix) :] for g in groups if g.startswith(prefix)]


def user_tenants(raw: dict) -> list[str]:
    return list((raw.get("attributes") or {}).get(TENANT_ATTRIBUTE, []))


def tenant_client_id(client_id: str, tenant: str) -> str:
    """`fv-bauamt` -> `fv-t2-bauamt`: Fachverfahren client ids are realm-wide,
    so each tenant's carry its id (and still start with `fv-`)."""
    prefix = f"fv-{tenant}-"
    if client_id.startswith(prefix):
        return client_id
    rest = client_id[3:] if client_id.startswith("fv-") else client_id
    return f"{prefix}{rest}"


def tenant_claim_mapper(tenant: str) -> dict:
    """A hard-coded `og_tenant` claim, for clients that act for exactly one
    tenant (its Fachverfahren clients)."""
    return {
        "name": TENANT_CLAIM,
        "protocol": "openid-connect",
        "protocolMapper": "oidc-hardcoded-claim-mapper",
        "config": {
            "claim.name": TENANT_CLAIM,
            "claim.value": tenant,
            "jsonType.label": "String",
            "access.token.claim": "true",
            "id.token.claim": "false",
            "userinfo.token.claim": "false",
        },
    }


def user_attribute_mapper() -> dict:
    """The person's `og_tenant` attribute (all values) as the token claim."""
    return {
        "name": TENANT_CLAIM,
        "protocol": "openid-connect",
        "protocolMapper": "oidc-usermodel-attribute-mapper",
        "config": {
            "user.attribute": TENANT_ATTRIBUTE,
            "claim.name": TENANT_CLAIM,
            "jsonType.label": "String",
            "multivalued": "true",
            "access.token.claim": "true",
            "id.token.claim": "true",
            "userinfo.token.claim": "true",
        },
    }
