"""Machine clients for Fachverfahren („Fachverfahren-Anbindungen“, P105-S28,
ADR 0287 Decision 1).

A Fachverfahren is a Keycloak confidential client with a service account in
the application realm, authenticating with the client-credentials grant:
- client id `fv-<slug>`, marked with the client attribute
  `dms.integration=true`, so the list never shows OG Doc's own clients;
- an audience mapper to `dms-api`, so the gateway accepts its tokens like any
  other Keycloak token, and the token's `sub` (the service account's id) is
  the principal permission-service checks - roles are assigned to it like to
  a person;
- two hard-coded claims the gateway reads: `dms_integration_client` (the
  client id) and `dms_rate_limit` (requests per minute, its own bucket);
- authentication by secret (shown once, at creation and on rotation) or by
  `private_key_jwt` against an uploaded certificate.

The last use is the last token Keycloak issued to the client
(`CLIENT_LOGIN` events, switched on by the bootstrap). Secrets are never
stored or exported by OG Doc."""

from __future__ import annotations

import base64
import re
import unicodedata
from datetime import UTC, datetime

from keycloak import KeycloakAdmin, urls_patterns
from keycloak.exceptions import KeycloakError, KeycloakGetError, raise_error_from_response

CLIENT_ID_PREFIX = "fv-"
MARKER_ATTRIBUTE = "dms.integration"
RATE_LIMIT_CLAIM = "dms_rate_limit"
CLIENT_CLAIM = "dms_integration_client"
DEFAULT_RATE_LIMIT = 1200
# Short-lived tokens: a machine client fetches a new one when it expires.
ACCESS_TOKEN_LIFESPAN_SECONDS = 300


class IntegrationClientError(Exception):
    pass


class IntegrationClientNotFoundError(IntegrationClientError):
    pass


class IntegrationClientExistsError(IntegrationClientError):
    pass


def is_integration_client_id(value: str) -> bool:
    return value.startswith(CLIENT_ID_PREFIX)


def slug(name: str) -> str:
    """`Bauamt-Software 2` -> `bauamt-software-2`; umlauts transliterated."""
    text = name.lower()
    for umlaut, replacement in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(umlaut, replacement)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:40].rstrip("-")


def certificate_body(pem: str) -> str:
    """The base64 DER body Keycloak stores for `private_key_jwt`; accepts a
    PEM certificate with or without its armour. Raises on anything that
    isn't base64."""
    body = re.sub(r"-----(BEGIN|END) CERTIFICATE-----", "", pem)
    body = "".join(body.split())
    if not body:
        raise IntegrationClientError("Zertifikat fehlt")
    try:
        base64.b64decode(body, validate=True)
    except ValueError as exc:
        raise IntegrationClientError("Zertifikat ist kein gültiges PEM") from exc
    return body


def _mappers(client_id: str, audience: str, rate_limit: int) -> list[dict]:
    return [
        {
            "name": "audience-dms-api",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {
                "included.client.audience": audience,
                "access.token.claim": "true",
                "id.token.claim": "false",
            },
        },
        _hardcoded(CLIENT_CLAIM, client_id, "String"),
        _hardcoded(RATE_LIMIT_CLAIM, str(rate_limit), "int"),
    ]


def _hardcoded(claim: str, value: str, json_type: str) -> dict:
    return {
        "name": claim,
        "protocol": "openid-connect",
        "protocolMapper": "oidc-hardcoded-claim-mapper",
        "config": {
            "claim.name": claim,
            "claim.value": value,
            "jsonType.label": json_type,
            "access.token.claim": "true",
            "id.token.claim": "false",
            "userinfo.token.claim": "false",
        },
    }


def _find(admin: KeycloakAdmin, client_id: str) -> dict:
    if not is_integration_client_id(client_id):
        raise IntegrationClientNotFoundError(client_id)
    for client in admin.get_clients():
        if client.get("clientId") == client_id and _is_marked(client):
            return client
    raise IntegrationClientNotFoundError(client_id)


def _is_marked(client: dict) -> bool:
    return (client.get("attributes") or {}).get(MARKER_ATTRIBUTE) == "true"


def _rate_limit_of(client: dict) -> int:
    for mapper in client.get("protocolMappers") or []:
        if mapper.get("name") == RATE_LIMIT_CLAIM:
            try:
                return int(mapper["config"]["claim.value"])
            except (KeyError, ValueError):
                break
    return DEFAULT_RATE_LIMIT


def _last_used(admin: KeycloakAdmin, client_id: str) -> datetime | None:
    try:
        events = admin.get_events(query={"client": client_id, "type": "CLIENT_LOGIN", "max": 1})
    except KeycloakError:
        return None
    if not events:
        return None
    return datetime.fromtimestamp(events[0]["time"] / 1000, tz=UTC)


def _to_dict(admin: KeycloakAdmin, client: dict, *, with_last_use: bool = True) -> dict:
    principal_id = None
    try:
        principal_id = admin.get_client_service_account_user(client["id"])["id"]
    except KeycloakError:
        pass
    attributes = client.get("attributes") or {}
    return {
        "client_id": client["clientId"],
        "name": client.get("name") or client["clientId"],
        "description": client.get("description") or "",
        "enabled": bool(client.get("enabled", True)),
        "auth_method": "private_key_jwt"
        if client.get("clientAuthenticatorType") == "client-jwt"
        else "client_secret",
        "rate_limit": _rate_limit_of(client),
        "principal_id": principal_id,
        "certificate": attributes.get("jwt.credential.certificate"),
        "created_at": attributes.get("dms.created_at"),
        "last_used_at": _last_used(admin, client["clientId"]) if with_last_use else None,
    }


def list_clients(admin: KeycloakAdmin) -> list[dict]:
    clients = [c for c in admin.get_clients() if _is_marked(c)]
    return sorted((_to_dict(admin, c) for c in clients), key=lambda c: c["name"].lower())


def get_client(admin: KeycloakAdmin, client_id: str) -> dict:
    return _to_dict(admin, _find(admin, client_id))


def create_client(
    admin: KeycloakAdmin,
    *,
    name: str,
    description: str,
    rate_limit: int,
    audience: str,
    certificate: str | None = None,
    client_id: str | None = None,
    tenant: str | None = None,
) -> tuple[dict, str | None]:
    """Creates the client and its service account. Returns the client and,
    for secret authentication, the secret - the only time it is shown.

    `tenant` (P105-S43, ADR 0288): on a shared realm client ids are
    realm-wide, so a tenant's are `fv-<tenant>-<slug>`."""
    wanted = client_id or f"{CLIENT_ID_PREFIX}{slug(name)}"
    if tenant:
        from auth_service.tenancy import tenant_client_id

        wanted = tenant_client_id(wanted, tenant)
    if not is_integration_client_id(wanted) or wanted == CLIENT_ID_PREFIX:
        raise IntegrationClientError("Der Name ergibt keine gültige Client-ID")
    if any(c.get("clientId") == wanted for c in admin.get_clients()):
        raise IntegrationClientExistsError(f"Client {wanted!r} existiert bereits")
    attributes = {
        MARKER_ATTRIBUTE: "true",
        "dms.created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "access.token.lifespan": str(ACCESS_TOKEN_LIFESPAN_SECONDS),
        # Client credentials don't need refresh tokens; the client asks again.
        "client_credentials.use_refresh_token": "false",
    }
    if certificate:
        attributes["jwt.credential.certificate"] = certificate_body(certificate)
    payload = {
        "clientId": wanted,
        "name": name,
        "description": description,
        "enabled": True,
        "publicClient": False,
        "serviceAccountsEnabled": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "clientAuthenticatorType": "client-jwt" if certificate else "client-secret",
        "attributes": attributes,
        "protocolMappers": _mappers(wanted, audience, rate_limit),
    }
    internal_id = admin.create_client(payload=payload)
    created = admin.get_client(internal_id)
    secret = None
    if not certificate:
        secret = admin.generate_client_secrets(internal_id)["value"]
    return _to_dict(admin, created, with_last_use=False), secret


def rotate_secret(admin: KeycloakAdmin, client_id: str) -> str:
    client = _find(admin, client_id)
    if client.get("clientAuthenticatorType") == "client-jwt":
        raise IntegrationClientError("Der Client meldet sich per Zertifikat an, nicht per Secret")
    return admin.generate_client_secrets(client["id"])["value"]


def update_client(
    admin: KeycloakAdmin,
    client_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    enabled: bool | None = None,
    rate_limit: int | None = None,
    certificate: str | None = None,
) -> dict:
    client = _find(admin, client_id)
    changes: dict = {}
    if name is not None:
        changes["name"] = name
    if description is not None:
        changes["description"] = description
    if enabled is not None:
        changes["enabled"] = enabled
    if certificate is not None:
        attributes = dict(client.get("attributes") or {})
        attributes["jwt.credential.certificate"] = certificate_body(certificate)
        changes["attributes"] = attributes
        changes["clientAuthenticatorType"] = "client-jwt"
    if changes:
        admin.update_client(client["id"], payload={**client, **changes})
    if rate_limit is not None:
        mapper = next(
            (m for m in client.get("protocolMappers") or [] if m.get("name") == RATE_LIMIT_CLAIM),
            None,
        )
        wanted = _hardcoded(RATE_LIMIT_CLAIM, str(rate_limit), "int")
        if mapper:
            admin.update_client_mapper(client["id"], mapper["id"], {**mapper, **wanted})
        else:
            admin.add_mapper_to_client(client["id"], wanted)
    return _to_dict(admin, admin.get_client(client["id"]))


def delete_client(admin: KeycloakAdmin, client_id: str) -> str | None:
    """Deletes the client; returns its former principal id, so its role
    assignments can be revoked."""
    client = _find(admin, client_id)
    principal_id = _to_dict(admin, client, with_last_use=False)["principal_id"]
    admin.delete_client(client["id"])
    return principal_id


def ensure_client_login_events(admin: KeycloakAdmin, realm: str) -> None:
    """Keycloak stores `CLIENT_LOGIN` events, so the list can show when a
    client last obtained a token. Adds only that type; an operator's own
    event settings stay (bootstrap, P105-S28)."""
    raw = admin.connection.raw_get(
        urls_patterns.URL_ADMIN_EVENTS_CONFIG.format(**{"realm-name": realm})
    )
    config = raise_error_from_response(raw, KeycloakGetError)
    types = list(config.get("enabledEventTypes") or [])
    if config.get("eventsEnabled") and (not types or "CLIENT_LOGIN" in types):
        return  # all types stored, or this one already
    payload = dict(config)
    if not config.get("eventsEnabled"):
        types = []
        payload["eventsExpiration"] = config.get("eventsExpiration") or 90 * 24 * 3600
    payload["eventsEnabled"] = True
    payload["enabledEventTypes"] = sorted({*types, "CLIENT_LOGIN"})
    admin.set_events(payload=payload)


def import_clients(
    admin: KeycloakAdmin, entries: list[dict], *, audience: str, tenant: str | None = None
) -> dict:
    """Configuration import (P105-S28): creates missing clients and updates
    name, description, state, limit and certificate of existing ones, by
    client id. A created secret client gets a secret nobody sees; the admin
    rotates it to hand it over. Secrets are never part of an export."""
    result = {"created": 0, "updated": 0, "errors": []}
    existing = {c["clientId"] for c in admin.get_clients() if _is_marked(c)}
    for entry in entries:
        client_id = entry["client_id"]
        if tenant:
            # A template from another installation: the tenant's own ids.
            from auth_service.tenancy import tenant_client_id

            client_id = tenant_client_id(client_id, tenant)
        try:
            if client_id in existing:
                update_client(
                    admin,
                    client_id,
                    name=entry["name"],
                    description=entry.get("description", ""),
                    enabled=entry.get("enabled", True),
                    rate_limit=entry.get("rate_limit", DEFAULT_RATE_LIMIT),
                    certificate=entry.get("certificate") or None,
                )
                result["updated"] += 1
            else:
                create_client(
                    admin,
                    name=entry["name"],
                    description=entry.get("description", ""),
                    rate_limit=entry.get("rate_limit", DEFAULT_RATE_LIMIT),
                    audience=audience,
                    certificate=entry.get("certificate") or None,
                    client_id=client_id,
                    tenant=tenant,
                )
                if not entry.get("enabled", True):
                    update_client(admin, client_id, enabled=False)
                result["created"] += 1
        except (IntegrationClientError, KeycloakError) as exc:
            result["errors"].append(f"{client_id}: {exc}")
    return result
