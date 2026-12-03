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
import re

from dms_common import outbound
from dms_tenant_identity.saml import (  # noqa: F401 - moved there in P105-S45
    DIRECTORY_GROUP_ATTRIBUTES,
    FLOW_CREATE,
    FLOW_LINK,
    MAPPER_PREFIX,
    NAME_ID_FORMATS,
    SamlError,
    _directory_group_names,
    _tenant,
    _tenant_groups,
    apply,
    ensure_flows,
    idp_payload,
    import_metadata,
    keycloak_alias,
    mappers,
    remove,
    sp_info,
    utcnow,
)
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakError
from sqlalchemy.ext.asyncio import AsyncSession

from auth_service.models import SamlIdp

ALIAS = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
NETWORK_SETTING = "DMS_SAML_ALLOWED_NETWORKS"
PLATFORM_PENDING = "pending"
PLATFORM_DELETE = "delete"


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


def check_metadata_url(url: str, allowed: list[str]) -> None:
    try:
        outbound.check(url, allowed, setting=NETWORK_SETTING)
    except outbound.OutboundRefused as exc:
        raise SamlError(str(exc)) from exc


# --- Keycloak (blocking; run in a thread) -----------------------------------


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
