"""SAML 2.0 identity providers through Keycloak's identity brokering
(P105-S10, ADR 0284 Decision 4) - e.g. ADFS. OG Doc configures Keycloak; the
SAML exchange itself is Keycloak's:

- an identity provider of type `saml`, its settings imported from the
  IdP's metadata (URL or XML) by Keycloak's own `import-config`;
- mappers: email and names on first login only (`IMPORT` - a directory user
  linked to the IdP is read-only and can't be written), and one group
  mapper per group the admin lets through: the assertion's groups attribute
  naming that group puts the user into the Keycloak group of that name
  (`FORCE`, so leaving works too). The token's `groups` claim carries it,
  so the AD group -> role mapping applies unchanged;
- first login: a flow of OG Doc's own that creates the user, or - with
  `link_existing` - links an existing account with the same username or
  email automatically. Linking trusts the IdP for who a user is; it's the
  admin's decision per IdP.

A user attribute for the groups would have been simpler but fails on a
directory user (Keycloak: „Federated storage is not writable") - found in
P105-S10's probe. Groups the directory brings (they carry the directory's
object id) are refused as SAML groups: the directory decides those."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime

import httpx
from dms_common import outbound
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakError
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service import tenancy
from auth_service.models import SamlIdp

ALIAS = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
FLOW_LINK = "og-doc-first-login-link"
FLOW_CREATE = "og-doc-first-login-create"
MAPPER_PREFIX = "og-doc-"
NETWORK_SETTING = "DMS_SAML_ALLOWED_NETWORKS"
NAME_ID_FORMATS = {
    "unspecified": "urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified",
    "email": "urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress",
    "persistent": "urn:oasis:names:tc:SAML:2.0:nameid-format:persistent",
    "transient": "urn:oasis:names:tc:SAML:2.0:nameid-format:transient",
}
DIRECTORY_GROUP_ATTRIBUTES = ("objectGUID", "entryUUID")
PLATFORM_PENDING = "pending"
PLATFORM_DELETE = "delete"


def _tenant(settings) -> str | None:
    """The tenant on a shared realm (P105-S44, ADR 0288), else None."""
    return getattr(settings, "keycloak_tenant", None) or None


def keycloak_alias(settings, alias: str) -> str:
    """The identity provider's alias in Keycloak: on a shared realm the
    tenant's id in front (`t2-adfs`), the tenant's admins keep `adfs`."""
    tenant = _tenant(settings)
    return tenancy.idp_alias(tenant, alias) if tenant else alias


FIELDS = (
    "display_name",
    "enabled",
    "hide_on_login",
    "metadata_url",
    "metadata_xml",
    "name_id_format",
    "principal_attribute",
    "email_attribute",
    "first_name_attribute",
    "last_name_attribute",
    "groups_attribute",
    "groups",
    "want_assertions_signed",
    "link_existing",
)


class SamlError(Exception):
    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def utcnow() -> datetime:
    return datetime.now(UTC)


def sp_info(settings, alias: str) -> dict:
    """What the IdP's administrator needs from OG Doc (e.g. for an ADFS
    relying party trust)."""
    base = (settings.keycloak_public_base_url or settings.keycloak_base_url).rstrip("/")
    realm = f"{base}/realms/{settings.keycloak_realm}"
    kc_alias = keycloak_alias(settings, alias)
    tenant = _tenant(settings)
    return {
        # On a shared realm every tenant is its own service provider: two
        # tenants trusting the same ADFS need two relying parties.
        "entity_id": f"{realm}/tenants/{tenant}" if tenant else realm,
        "acs_url": f"{realm}/broker/{kc_alias}/endpoint",
        "metadata_url": f"{realm}/broker/{kc_alias}/endpoint/descriptor",
    }


def check_metadata_url(url: str, allowed: list[str]) -> None:
    try:
        outbound.check(url, allowed, setting=NETWORK_SETTING)
    except outbound.OutboundRefused as exc:
        raise SamlError(str(exc)) from exc


# --- Keycloak (blocking; run in a thread) -----------------------------------


def import_metadata(admin: KeycloakAdmin, realm: str, idp: SamlIdp) -> dict:
    """Keycloak reads the metadata and answers with the provider settings."""
    path = f"admin/realms/{realm}/identity-provider/import-config"
    if idp.metadata_url:
        response = admin.connection.raw_post(
            path, data=json.dumps({"providerId": "saml", "fromUrl": idp.metadata_url})
        )
    elif idp.metadata_xml:
        admin.get_realm(realm)  # refreshes the admin token if needed
        response = httpx.post(
            f"{admin.connection.base_url.rstrip('/')}/{path}",
            headers={"Authorization": f"Bearer {admin.connection.token['access_token']}"},
            data={"providerId": "saml"},
            files={"file": ("metadata.xml", idp.metadata_xml.encode(), "text/xml")},
            timeout=30.0,
        )
    else:
        raise SamlError("Metadaten fehlen: URL oder XML angeben")
    if response.status_code != 200:
        raise SamlError(f"Metadaten nicht lesbar: {response.text[:300]}", 502)
    imported = response.json()
    if not imported.get("singleSignOnServiceUrl"):
        raise SamlError("Die Metadaten nennen keinen Single-Sign-On-Endpunkt")
    if idp.want_assertions_signed and not imported.get("signingCertificate"):
        raise SamlError("Die Metadaten enthalten kein Signaturzertifikat")
    return imported


def ensure_flows(admin: KeycloakAdmin) -> None:
    """OG Doc's two first-login flows: create or link, and create only."""
    existing = {flow["alias"] for flow in admin.get_authentication_flows()}
    for alias, providers in (
        (FLOW_LINK, ("idp-create-user-if-unique", "idp-auto-link")),
        (FLOW_CREATE, ("idp-create-user-if-unique",)),
    ):
        if alias in existing:
            continue
        admin.create_authentication_flow(
            {
                "alias": alias,
                "description": "OG Doc: erste Anmeldung über einen SAML-IdP",
                "providerId": "basic-flow",
                "topLevel": True,
                "builtIn": False,
            }
        )
        for provider in providers:
            admin.create_authentication_flow_execution({"provider": provider}, alias)
        requirement = "ALTERNATIVE" if len(providers) > 1 else "REQUIRED"
        for execution in admin.get_authentication_flow_executions(alias):
            execution["requirement"] = requirement
            admin.update_authentication_flow_executions(execution, alias)


def _tenant_groups(admin: KeycloakAdmin, tenant: str | None) -> list[dict]:
    if not tenant:
        return admin.get_groups(query={"briefRepresentation": "false"})
    admin.create_group({"name": tenant}, skip_exists=True)
    root = admin.get_group_by_path(tenancy.group_root(tenant))["id"]
    return admin.get_group_children(root, {"briefRepresentation": "false"})


def _directory_group_names(admin: KeycloakAdmin, tenant: str | None = None) -> set[str]:
    names = set()
    for group in _tenant_groups(admin, tenant):
        attributes = group.get("attributes") or {}
        if any(attributes.get(a) for a in DIRECTORY_GROUP_ATTRIBUTES):
            names.add(group["name"])
    return names


def idp_payload(settings, idp: SamlIdp, imported: dict) -> dict:
    config = {
        **{k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in imported.items()},
        "entityId": sp_info(settings, idp.alias)["entity_id"],
        "nameIDPolicyFormat": NAME_ID_FORMATS[idp.name_id_format],
        "principalType": "ATTRIBUTE" if idp.principal_attribute else "SUBJECT",
        "principalAttribute": idp.principal_attribute or "",
        "syncMode": "IMPORT",
        "postBindingResponse": "true",
        "wantAssertionsSigned": "true" if idp.want_assertions_signed else "false",
        "validateSignature": "true" if imported.get("signingCertificate") else "false",
        "hideOnLoginPage": "true" if idp.hide_on_login else "false",
    }
    return {
        "alias": keycloak_alias(settings, idp.alias),
        "displayName": idp.display_name,
        "providerId": "saml",
        "enabled": idp.enabled,
        # Keycloak 25 knows only `config.hideOnLoginPage` (a top-level
        # `hideOnLogin` arrives in later versions and is refused here).
        "trustEmail": True,
        "storeToken": False,
        "linkOnly": False,
        "firstBrokerLoginFlowAlias": FLOW_LINK if idp.link_existing else FLOW_CREATE,
        "config": config,
    }


def mappers(idp: SamlIdp, settings=None) -> list[dict]:
    tenant = _tenant(settings)
    kc_alias = keycloak_alias(settings, idp.alias) if settings is not None else idp.alias
    group_prefix = tenancy.group_root(tenant) if tenant else ""
    result = [
        {
            "name": f"{MAPPER_PREFIX}{user_attribute}",
            "identityProviderAlias": kc_alias,
            "identityProviderMapper": "saml-user-attribute-idp-mapper",
            "config": {
                "attribute.name": attribute,
                "user.attribute": user_attribute,
                "syncMode": "IMPORT",
            },
        }
        for attribute, user_attribute in (
            (idp.email_attribute, "email"),
            (idp.first_name_attribute, "firstName"),
            (idp.last_name_attribute, "lastName"),
        )
        if attribute
    ]
    for name in idp.groups or []:
        result.append(
            {
                "name": f"{MAPPER_PREFIX}group-{name}"[:255],
                "identityProviderAlias": kc_alias,
                "identityProviderMapper": "saml-advanced-group-idp-mapper",
                "config": {
                    "attributes": json.dumps([{"key": idp.groups_attribute, "value": name}]),
                    "are.attribute.values.regex": "false",
                    "group": f"{group_prefix}/{name}",
                    "syncMode": "FORCE",
                },
            }
        )
    if tenant:
        # A person this IdP creates belongs to the tenant (P105-S44). IMPORT:
        # set once at creation - FORCE would overwrite a person's other
        # tenants on every login.
        result.append(
            {
                "name": f"{MAPPER_PREFIX}tenant",
                "identityProviderAlias": kc_alias,
                "identityProviderMapper": "hardcoded-attribute-idp-mapper",
                "config": {
                    "attribute": tenancy.TENANT_ATTRIBUTE,
                    "attribute.value": tenant,
                    "syncMode": "IMPORT",
                },
            }
        )
    return result


def apply(admin: KeycloakAdmin, settings, idp: SamlIdp) -> None:
    """Creates or updates the Keycloak identity provider and its mappers. On
    a shared realm (P105-S44) the platform calls this with the tenant in
    `settings`: the provider is `<tenant>-<alias>`, its groups live below
    `/<tenant>`, the people it creates get the tenant."""
    realm = settings.keycloak_realm
    tenant = _tenant(settings)
    kc_alias = keycloak_alias(settings, idp.alias)
    directory_groups = _directory_group_names(admin, tenant)
    refused = sorted(set(idp.groups or []) & directory_groups)
    if refused:
        raise SamlError(
            "Diese Gruppen kommen aus dem Verzeichnis und werden dort gepflegt: "
            + ", ".join(refused)
        )
    imported = import_metadata(admin, realm, idp)
    ensure_flows(admin)
    parent = admin.get_group_by_path(tenancy.group_root(tenant))["id"] if tenant else None
    for name in idp.groups or []:
        if parent:
            admin.create_group({"name": name}, parent=parent, skip_exists=True)
        else:
            admin.create_group({"name": name}, skip_exists=True)
    payload = idp_payload(settings, idp, imported)
    if any(p["alias"] == kc_alias for p in admin.get_idps()):
        admin.update_idp(kc_alias, payload)
    else:
        admin.create_idp(payload)
    for mapper in admin.get_idp_mappers(kc_alias):
        if mapper["name"].startswith(MAPPER_PREFIX):
            admin.connection.raw_delete(
                f"admin/realms/{realm}/identity-provider/instances/{kc_alias}/mappers/{mapper['id']}"
            )
    for mapper in mappers(idp, settings):
        admin.add_mapper_to_idp(kc_alias, mapper)
    idp.idp_entity_id = imported.get("idpEntityId")
    idp.sso_url = imported.get("singleSignOnServiceUrl")
    idp.imported_at = utcnow()


def remove(admin: KeycloakAdmin, alias: str, settings=None) -> None:
    """Deletes the Keycloak identity provider. Accounts it created or linked
    stay; only their link to this IdP goes."""
    kc_alias = keycloak_alias(settings, alias) if settings is not None else alias
    if any(p["alias"] == kc_alias for p in admin.get_idps()):
        admin.delete_idp(kc_alias)


# --- The steps the API and the four-eyes consumer share ---------------------


def _keycloak_message(exc: KeycloakError) -> str:
    body = exc.error_message
    if isinstance(body, bytes):
        body = body.decode(errors="replace")
    return f"Keycloak hat abgelehnt: {str(body)[:300]}"


async def save_and_apply(
    session: AsyncSession,
    admin: KeycloakAdmin,
    settings,
    alias: str,
    values: dict,
    updated_by: str | None,
) -> SamlIdp:
    if not ALIAS.match(alias):
        raise SamlError("Kürzel: 2-63 Zeichen, Kleinbuchstaben, Ziffern und Bindestrich")
    idp = await session.get(SamlIdp, alias)
    if idp is None:
        idp = SamlIdp(alias=alias, display_name=values.get("display_name") or alias)
        session.add(idp)
    values = dict(values)
    if values.get("metadata_url") and values.get("metadata_xml"):
        raise SamlError("Entweder Metadaten-URL oder Metadaten-XML, nicht beides")
    if not values.get("metadata_url") and not values.get("metadata_xml"):
        # Neither given on an update: the stored XML stays (it isn't sent
        # back to the form).
        values.pop("metadata_xml", None)
    elif values.get("metadata_url"):
        values["metadata_xml"] = None
    for field in FIELDS:
        if field in values:
            setattr(idp, field, values[field])
    idp.groups = sorted({g.strip() for g in (idp.groups or []) if g and g.strip()})
    if idp.metadata_url:
        check_metadata_url(idp.metadata_url, settings.saml_allowed_networks)
    if _tenant(settings):
        # A shared realm (P105-S44, ADR 0288): the platform applies it.
        if not idp.metadata_url and not idp.metadata_xml:
            raise SamlError("Metadaten fehlen: URL oder XML angeben")
        idp.platform_state = PLATFORM_PENDING
        idp.platform_error = None
    else:
        try:
            await asyncio.to_thread(apply, admin, settings, idp)
        except KeycloakError as exc:
            raise SamlError(_keycloak_message(exc), 502) from exc
    idp.updated_at = utcnow()
    idp.updated_by = updated_by
    await session.flush()
    return idp


async def delete(session: AsyncSession, admin: KeycloakAdmin, alias: str, settings=None) -> SamlIdp:
    idp = await session.get(SamlIdp, alias)
    if idp is None:
        raise SamlError(f"Kein Identity Provider {alias!r}", 404)
    if _tenant(settings):
        # Off at once for the login page; the platform removes it from
        # Keycloak and then the row (P105-S44).
        idp.enabled = False
        idp.platform_state = PLATFORM_DELETE
        idp.platform_error = None
        await session.flush()
        return idp
    try:
        await asyncio.to_thread(remove, admin, alias)
    except KeycloakError as exc:
        raise SamlError(_keycloak_message(exc), 502) from exc
    await session.delete(idp)
    await session.flush()
    return idp
