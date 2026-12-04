"""auth-service on a Keycloak realm shared by several tenants (P105-S43,
ADR 0288 Decision 3).

With `DMS_KEYCLOAK_TENANT` set, the application realm belongs to several
tenant installations. A person belongs to a tenant through the user
attribute `og_tenant` (several values for a person in several tenants;
declared admin-only, so nobody changes their own tenant), which the
tenant's client puts into the token as the claim `og_tenant`. A tenant's
roles are client roles of its own client (`<tenant>-dms-api`), not realm
roles: they are namespaced per tenant by nature, and managing them needs no
realm-wide rights. Its Fachverfahren clients carry the client attribute
`dms.tenant` and the claim `og_tenant`.

`TenantKeycloakAdmin` wraps the admin client so the rest of auth-service
keeps calling the same python-keycloak methods: users of other tenants don't
exist (404), new users get the tenant, the realm-role calls go to the
tenant's client roles, other tenants' clients aren't listed. What auth-service
doesn't reach through it is outside this tenant's administration.

Keycloak itself doesn't separate the tenants of one realm: the tenant's
service account can manage users and clients realm-wide. The separation is
this module's; a tenant that needs Keycloak-level separation gets a dedicated
Keycloak (ADR 0288 Decision 2)."""

from __future__ import annotations

from typing import Any

from dms_tenant_identity.broker import BROKER_ALIAS, HOME_USERNAME, KEYCLOAK_MODE
from dms_tenant_identity.naming import (  # noqa: F401 - moved there in P105-S45
    CLIENT_TENANT_ATTRIBUTE,
    INTEGRATION_MARKER,
    TENANT_ATTRIBUTE,
    TENANT_CLAIM,
    directory_component_name,
    group_root,
    idp_alias,
    tenant_claim_mapper,
    tenant_client_id,
    tenant_groups,
    user_attribute_mapper,
    user_tenants,
)
from keycloak import KeycloakAdmin
from keycloak.exceptions import KeycloakDeleteError, KeycloakGetError, KeycloakPutError


class SharedPersonError(Exception):
    """A change that would affect the person in another tenant too (their
    password is the realm's, not the tenant's)."""


# --- Names in the shared realm (P105-S44) -------------------------------------
#
# What a tenant has in the realm carries its id: its directory component, its
# SAML identity providers and its groups (below the group `/<tenant>`). The
# tenant's own database keeps the short names its admins see.


def _not_found(kind: type[Exception], what: str) -> Exception:
    return kind(error_message=f"{what} not found", response_code=404)


class TenantKeycloakAdmin:
    """The admin client as one tenant sees the shared realm (see the module
    docstring). Everything not overridden here is passed through."""

    def __init__(self, admin: KeycloakAdmin, *, tenant: str, client_id: str) -> None:
        self._admin = admin
        self.tenant = tenant
        self.client_id = client_id
        self._client_uuid: str | None = None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._admin, name)

    # --- the tenant's own client -------------------------------------------

    @property
    def client_uuid(self) -> str:
        if self._client_uuid is None:
            self._client_uuid = self._admin.get_client_id(self.client_id)
        return self._client_uuid

    # --- people -------------------------------------------------------------

    def _belongs(self, raw: dict) -> bool:
        return self.tenant in user_tenants(raw)

    def _member(self, user_id: str, error: type[Exception] = KeycloakGetError) -> dict:
        try:
            raw = self._admin.get_user(user_id)
        except KeycloakGetError as exc:
            # An id unknown to the whole realm answers like another tenant's
            # person, in the error type the caller handles (found by the
            # isolation suite, P105-S51: a password reset gave 500).
            raise _not_found(error, "User") from exc
        if not self._belongs(raw):
            raise _not_found(error, "User")
        return raw

    def get_users(self, query: dict | None = None) -> list[dict]:
        query = dict(query or {})
        condition = f"{TENANT_ATTRIBUTE}:{self.tenant}"
        query["q"] = f"{query['q']} {condition}" if query.get("q") else condition
        # Keycloak's `q` matches the attribute; checked again, to be sure.
        return [raw for raw in self._admin.get_users(query) if self._belongs(raw)]

    def users_count(self, query: dict | None = None) -> int:
        return len(self.get_users(query))

    def get_user(self, user_id: str, *args: Any, **kwargs: Any) -> dict:
        raw = self._admin.get_user(user_id, *args, **kwargs)
        if not self._belongs(raw):
            raise _not_found(KeycloakGetError, "User")
        return raw

    def create_user(self, payload: dict, exist_ok: bool = False) -> str:
        payload = dict(payload)
        attributes = dict(payload.get("attributes") or {})
        attributes[TENANT_ATTRIBUTE] = [self.tenant]
        payload["attributes"] = attributes
        return self._admin.create_user(payload=payload, exist_ok=exist_ok)

    def update_user(self, user_id: str, payload: dict) -> Any:
        raw = self._member(user_id, KeycloakPutError)
        payload = dict(payload)
        if "attributes" in payload:
            # The tenant attribute is the platform's, never a tenant's to edit.
            attributes = dict(payload["attributes"] or {})
            attributes[TENANT_ATTRIBUTE] = user_tenants(raw)
            payload["attributes"] = attributes
        return self._admin.update_user(user_id, payload=payload)

    def set_user_password(self, user_id: str, password: str, temporary: bool = True) -> Any:
        raw = self._member(user_id, KeycloakPutError)
        if len(user_tenants(raw)) > 1:
            raise SharedPersonError(
                "Die Person gehört auch zu einem anderen Mandanten; ihr Kennwort gilt dort ebenso"
            )
        return self._admin.set_user_password(user_id, password, temporary=temporary)

    def delete_user(self, user_id: str) -> Any:
        """Removes the person from this tenant; deletes the account only when
        it belongs to no other tenant."""
        raw = self._member(user_id, KeycloakDeleteError)
        remaining = [t for t in user_tenants(raw) if t != self.tenant]
        if not remaining:
            return self._admin.delete_user(user_id)
        attributes = dict(raw.get("attributes") or {})
        attributes[TENANT_ATTRIBUTE] = remaining
        representation = {
            key: raw[key]
            for key in ("username", "email", "firstName", "lastName", "enabled", "emailVerified")
            if key in raw
        }
        representation["attributes"] = attributes
        self._admin.update_user(user_id, payload=representation)
        # The tenant's own role assignments go with the membership.
        roles = self._admin.get_client_roles_of_user(user_id, self.client_uuid)
        if roles:
            self._admin.delete_client_roles_of_user(user_id, self.client_uuid, roles)
        return None

    def join_user(self, username: str, email: str) -> dict | None:
        """Admits a person of another tenant to this one (P105-S47): the
        username and the email must both match an account of the realm, so
        an admin can't take in someone by guessing a name. Returns the
        account, or None when nothing matches or the person is already in
        this tenant (the caller answers the same either way). The password
        stays the person's own."""
        matches = self._admin.get_users({"username": username, "exact": True})
        raw = matches[0] if matches else None
        if raw is None or (raw.get("email") or "").lower() != email.strip().lower():
            return None
        tenants = user_tenants(raw)
        if self.tenant in tenants:
            return None
        attributes = dict(raw.get("attributes") or {})
        attributes[TENANT_ATTRIBUTE] = [*tenants, self.tenant]
        representation = {
            key: raw[key]
            for key in ("username", "email", "firstName", "lastName", "enabled", "emailVerified")
            if key in raw
        }
        representation["attributes"] = attributes
        self._admin.update_user(raw["id"], payload=representation)
        return {**raw, "attributes": attributes}

    def find_guest(self, username: str, email: str) -> dict | None:
        """A person of another tenant to share with (P105-S48): username and
        email must both match, like admitting. None when nothing matches,
        when the account is disabled or belongs to no tenant. A person of
        this tenant is returned too - the caller tells the two apart."""
        matches = self._admin.get_users({"username": username, "exact": True})
        raw = matches[0] if matches else None
        if raw is None or (raw.get("email") or "").lower() != email.strip().lower():
            return None
        if not raw.get("enabled", True) or not user_tenants(raw):
            return None
        return raw

    def guest_profile(self, user_id: str) -> dict | None:
        """A guest's account as their home tenant has it - tenants and group
        paths (P105-S49: group shares) - or None when it's gone, disabled or
        in no tenant. Read past the tenant's own view at every guest login
        and refresh, since a guest is by definition not a person of this
        tenant."""
        try:
            raw = self._admin.get_user(user_id)
        except KeycloakGetError:
            return None
        tenants = user_tenants(raw)
        if not raw.get("enabled", True) or not tenants:
            return None
        groups = [g.get("path", "") for g in self._admin.get_user_groups(user_id) or []]
        attributes = raw.get("attributes") or {}
        return {
            "username": raw.get("username", ""),
            # A person brokered from a dedicated tenant (P105-S50) is named
            # `<username>@<tenant>` here; shares name them by their own.
            "home_username": (attributes.get(HOME_USERNAME) or [raw.get("username", "")])[0],
            "email": raw.get("email"),
            "tenants": tenants,
            "groups": [g for g in groups if g],
        }

    def platform_tenants(self) -> list[dict]:
        """The platform's other tenants, to share with (P105-S49): every
        top-level group of the realm is a tenant's root (P105-S44), named by
        its directory entry."""
        roots = [g.get("name", "") for g in self._admin.get_groups({"max": 500}) or []]
        others = sorted(name for name in roots if name and name != self.tenant)
        return [
            {k: v for k, v in entry.items() if k != "current"}
            for entry in self.directory_entries(others)
        ]

    def _root_attributes(self, tenant: str) -> dict:
        try:
            group = self._admin.get_group_by_path(group_root(tenant))
        except KeycloakGetError:
            return {}
        return (group or {}).get("attributes") or {}

    def tenant_is_dedicated(self, tenant: str) -> bool:
        """A tenant with a Keycloak of its own (P105-S50): its root group
        here says so, written by the platform's brokering step."""
        return (self._root_attributes(tenant).get(KEYCLOAK_MODE) or [""])[0] == "dedicated"

    def tenant_is_suspended(self, tenant: str) -> bool:
        """Suspended by the platform (P105-S52): its people aren't admitted
        as guests here."""
        return (self._root_attributes(tenant).get("og_suspended") or [""])[0] == "true"

    def broker_logins(self) -> list[dict]:
        """The dedicated tenants whose people can sign in here through the
        platform's brokering (P105-S50), for the login page."""
        result = []
        for group in self._admin.get_groups({"max": 500, "briefRepresentation": False}) or []:
            name = group.get("name", "")
            attributes = group.get("attributes") or {}
            if not name or name == self.tenant:
                continue
            alias = (attributes.get(BROKER_ALIAS) or [None])[0]
            if alias and (attributes.get(KEYCLOAK_MODE) or [""])[0] == "dedicated":
                display = (attributes.get("og_display_name") or [name])[0]
                result.append({"tenant": name, "display_name": display, "alias": alias})
        return sorted(result, key=lambda e: e["display_name"])

    def find_brokered_guest(self, tenant: str, username: str, email: str) -> dict | None:
        """A dedicated tenant's person who has signed in here before (their
        account is `<username>@<tenant>`, with their own username kept in
        `og_home_username`), or None - the share then waits for the first
        sign-in."""
        query = {"q": f"{HOME_USERNAME}:{username.strip()} {TENANT_ATTRIBUTE}:{tenant}"}
        for raw in self._admin.get_users(query) or []:
            attributes = raw.get("attributes") or {}
            home = (attributes.get(HOME_USERNAME) or [""])[0]
            if (
                home.lower() == username.strip().lower()
                and (raw.get("email") or "").lower() == email.strip().lower()
                and tenant in user_tenants(raw)
                and raw.get("enabled", True)
            ):
                return raw
        return None

    def tenant_group_exists(self, tenant: str, name: str) -> str | None:
        """The full path of another tenant's group (`/t3/Bauamt`), or None."""
        path = f"{group_root(tenant)}/{name.strip().strip('/')}"
        try:
            group = self._admin.get_group_by_path(path)
        except KeycloakGetError:
            return None
        return (group.get("path") or path) if group else None

    def directory_entries(self, tenants: list[str]) -> list[dict]:
        """Name and addresses of the given tenants, which fleet-management
        keeps on each tenant's root group (`og_display_name`,
        `og_user_ui_url`, `og_admin_ui_url`). Read directly, past the
        tenant's own view: they are the platform's public facts about a
        tenant, and a person sees only the tenants their token names."""
        entries = []
        for tenant in tenants:
            try:
                group = self._admin.get_group_by_path(group_root(tenant))
            except KeycloakGetError:
                group = {}
            attributes = group.get("attributes") or {}

            def first(key: str, attributes: dict = attributes) -> str | None:
                return (attributes.get(key) or [None])[0]

            entries.append(
                {
                    "id": tenant,
                    "display_name": first("og_display_name") or tenant,
                    "user_ui_url": first("og_user_ui_url"),
                    "admin_ui_url": first("og_admin_ui_url"),
                    "current": tenant == self.tenant,
                }
            )
        return entries

    def user_logout(self, user_id: str) -> Any:
        self._member(user_id)
        return self._admin.user_logout(user_id)

    def get_group_members(self, group_id: str, query: dict | None = None) -> list[dict]:
        self._own_group(group_id)
        members = self._admin.get_group_members(group_id, query or {})
        return [raw for raw in members if self._belongs(raw)]

    # --- groups: the tenant's live below `/<tenant>` (P105-S44) ------------

    def tenant_root_id(self) -> str:
        """The group `/<tenant>`, created when missing."""
        try:
            return self._admin.get_group_by_path(group_root(self.tenant))["id"]
        except KeycloakGetError as exc:
            if exc.response_code != 404:
                raise
        self._admin.create_group({"name": self.tenant}, skip_exists=True)
        return self._admin.get_group_by_path(group_root(self.tenant))["id"]

    def get_groups(self, query: dict | None = None, full_hierarchy: bool = False) -> list[dict]:
        return self._admin.get_group_children(self.tenant_root_id(), query or {})

    def get_group_by_path(self, path: str) -> dict:
        return self._admin.get_group_by_path(f"{group_root(self.tenant)}/{path.lstrip('/')}")

    def _own_group(self, group_id: str) -> dict:
        group = self._admin.get_group(group_id)
        if not (group.get("path") or "").startswith(f"{group_root(self.tenant)}/"):
            raise _not_found(KeycloakGetError, "Group")
        return group

    def get_group(self, group_id: str, full_hierarchy: bool = False) -> dict:
        return self._own_group(group_id)

    def get_client_sessions_stats(self) -> list[dict]:
        return [
            entry
            for entry in self._admin.get_client_sessions_stats()
            if entry.get("clientId") == self.client_id
        ]

    # --- roles: the tenant's client roles stand in for realm roles ----------

    def get_realm_roles(self, *args: Any, **kwargs: Any) -> list[dict]:
        return self._admin.get_client_roles(self.client_uuid)

    def get_realm_role(self, role_name: str) -> dict:
        return self._admin.get_client_role(self.client_uuid, role_name)

    def create_realm_role(self, payload: dict, skip_exists: bool = False) -> Any:
        return self._admin.create_client_role(self.client_uuid, payload, skip_exists=skip_exists)

    def delete_realm_role(self, role_name: str) -> Any:
        return self._admin.delete_client_role(self.client_uuid, role_name)

    def assign_realm_roles(self, user_id: str, roles: list[dict]) -> Any:
        self._member(user_id)
        return self._admin.assign_client_role(user_id, self.client_uuid, roles)

    def delete_realm_roles_of_user(self, user_id: str, roles: list[dict]) -> Any:
        self._member(user_id)
        return self._admin.delete_client_roles_of_user(user_id, self.client_uuid, roles)

    def get_realm_role_members(self, role_name: str, query: dict | None = None) -> list[dict]:
        members = self._admin.get_client_role_members(self.client_uuid, role_name)
        return [raw for raw in members if self._belongs(raw)]

    # --- clients: only the tenant's own -------------------------------------

    def get_clients(self) -> list[dict]:
        return [
            client
            for client in self._admin.get_clients()
            if client.get("clientId") == self.client_id
            or (client.get("attributes") or {}).get(CLIENT_TENANT_ATTRIBUTE) == self.tenant
        ]

    def create_client(self, payload: dict, skip_exists: bool = False) -> str:
        """Clients this tenant creates belong to it (`dms.tenant`). A
        Fachverfahren client acts for exactly this tenant, so its token gets
        the tenant as a fixed claim. Any other client (the tenant's own API
        client) keeps its mappers: there the claim comes from the person's
        attribute - a fixed claim would make every person of the realm a
        member of this tenant."""
        payload = dict(payload)
        attributes = dict(payload.get("attributes") or {})
        attributes[CLIENT_TENANT_ATTRIBUTE] = self.tenant
        payload["attributes"] = attributes
        if attributes.get(INTEGRATION_MARKER) == "true":
            mappers = [
                m for m in payload.get("protocolMappers") or [] if m.get("name") != TENANT_CLAIM
            ]
            payload["protocolMappers"] = [*mappers, tenant_claim_mapper(self.tenant)]
        return self._admin.create_client(payload=payload, skip_exists=skip_exists)

    def _own_client(self, client_uuid: str, error: type[Exception]) -> dict:
        client = self._admin.get_client(client_uuid)
        if (
            client.get("clientId") != self.client_id
            and (client.get("attributes") or {}).get(CLIENT_TENANT_ATTRIBUTE) != self.tenant
        ):
            raise _not_found(error, "Client")
        return client

    def get_client(self, client_uuid: str) -> dict:
        return self._own_client(client_uuid, KeycloakGetError)

    def update_client(self, client_uuid: str, payload: dict) -> Any:
        self._own_client(client_uuid, KeycloakPutError)
        return self._admin.update_client(client_uuid, payload)

    def delete_client(self, client_uuid: str) -> Any:
        self._own_client(client_uuid, KeycloakDeleteError)
        return self._admin.delete_client(client_uuid)


def build_tenant_admin(settings: Any) -> TenantKeycloakAdmin:
    """The tenant's admin client: its own service account in the application
    realm (`<tenant>-auth-admin`, set up by scripts/platform/tenant-keycloak.py),
    never the master realm's admin."""
    admin = KeycloakAdmin(
        server_url=settings.keycloak_base_url,
        realm_name=settings.keycloak_realm,
        client_id=settings.keycloak_admin_client_id,
        client_secret_key=settings.keycloak_admin_client_secret,
    )
    return TenantKeycloakAdmin(
        admin, tenant=settings.keycloak_tenant, client_id=settings.keycloak_client_id
    )
