import time

import httpx
import jwt
from jwt import PyJWK, PyJWTError

# PyJWT since P103-S4 (ADR 0282): python-jose is unmaintained and carries
# CVE-2024-33663 without a fix (and pulls in ecdsa, CVE-2024-23342).


class InvalidTokenError(Exception):
    pass


class TokenValidator:
    """Stateless JWT validation against a JWKS (4.4) - no round trip to Keycloak
    during normal operation, just a cached JWKS refresh.

    For tests, ``jwks`` can be passed directly instead of ``jwks_url``, without
    needing a real Keycloak instance.
    """

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str | None = None,
        jwks: dict | None = None,
        cache_ttl: float = 300,
        tenant: str | None = None,
    ) -> None:
        if jwks_url is None and jwks is None:
            raise ValueError("jwks_url oder jwks muss angegeben werden")
        self._tenant = tenant
        self._issuer = issuer
        self._audience = audience
        self._jwks_url = jwks_url
        self._jwks = jwks
        self._cache_ttl = cache_ttl
        self._fetched_at = time.monotonic() if jwks is not None else 0.0

    def _get_jwks(self) -> dict:
        age = time.monotonic() - self._fetched_at
        cache_valid = self._jwks is not None and age < self._cache_ttl
        if cache_valid:
            return self._jwks  # type: ignore[return-value]
        if self._jwks_url is None:
            if self._jwks is not None:
                return self._jwks
            raise InvalidTokenError("Kein JWKS verfügbar")
        response = httpx.get(self._jwks_url, timeout=5.0)
        response.raise_for_status()
        self._jwks = response.json()
        self._fetched_at = time.monotonic()
        return self._jwks

    @property
    def issuer(self) -> str:
        return self._issuer

    def validate(self, token: str) -> dict:
        jwks = self._get_jwks()
        try:
            header = jwt.get_unverified_header(token)
        except PyJWTError as exc:
            raise InvalidTokenError("Ungültiger Token-Header") from exc

        key = next((k for k in jwks.get("keys", []) if k.get("kid") == header.get("kid")), None)
        if key is None:
            raise InvalidTokenError(f"Kein passender Schlüssel für kid={header.get('kid')}")

        try:
            # The algorithm comes from the server's JWKS, never from the token.
            claims = jwt.decode(
                token,
                PyJWK(key).key,
                algorithms=[key.get("alg", "RS256")],
                audience=self._audience,
                issuer=self._issuer,
            )
        except PyJWTError as exc:
            raise InvalidTokenError("Token-Validierung fehlgeschlagen") from exc
        if self._tenant is not None and self._tenant not in token_tenants(claims):
            # A shared Keycloak realm (P105-S43, ADR 0288): a valid token of
            # another tenant's person or machine client must not get in.
            raise InvalidTokenError("Token gehört nicht zu diesem Mandanten")
        return claims


TENANT_CLAIM = "og_tenant"


def token_tenants(claims: dict) -> list[str]:
    """The tenants a token belongs to (claim `og_tenant`, a string or a list;
    P105-S43, ADR 0288)."""
    value = claims.get(TENANT_CLAIM)
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


def token_roles(claims: dict, tenant_client: str | None = None) -> list[str]:
    """The roles a token grants in this installation. Standalone: the realm
    roles (`realm_access.roles`). On a shared realm (P105-S43, ADR 0288) a
    tenant's roles are client roles of its own client, `tenant_client`
    (`resource_access.<client>.roles`) - realm roles and other clients' roles
    belong to nobody in particular and are ignored."""
    if tenant_client:
        return list(claims.get("resource_access", {}).get(tenant_client, {}).get("roles", []))
    return list(claims.get("realm_access", {}).get("roles", []))


class MultiIssuerTokenValidator:
    """SSO/auth decoupling (post-roadmap feature, phase 18) - delegates to one of
    several `TokenValidator` instances, selected via the `iss` claim of the
    respective token. Reason: since phase 18, `auth-service` can issue tokens
    for technical accounts (superusers/domain admins) itself, in addition to
    Keycloak (own issuer, own JWKS) - downstream consumers
    (`make_current_user_dependency`) should not need to know about this, hence
    the same `.validate(token) -> dict` interface as `TokenValidator`
    itself (pure duck typing, no shared base type needed)."""

    def __init__(self, validators: list[TokenValidator]) -> None:
        if not validators:
            raise ValueError("Mindestens ein TokenValidator muss angegeben werden")
        self._by_issuer = {v.issuer: v for v in validators}

    def validate(self, token: str) -> dict:
        try:
            claims = jwt.decode(token, options={"verify_signature": False})
        except PyJWTError as exc:
            raise InvalidTokenError("Ungültiger Token-Payload") from exc

        issuer = claims.get("iss")
        validator = self._by_issuer.get(issuer)
        if validator is None:
            raise InvalidTokenError(f"Unbekannter Issuer: {issuer!r}")
        return validator.validate(token)


def keycloak_validators(
    base_url: str,
    realm: str,
    audience: str,
    public_base_url: str | None = None,
    tenant: str | None = None,
) -> list[TokenValidator]:
    """The validators for one Keycloak realm (P105-S10). A token from a
    browser redirect (SSO, SAML brokering) carries the issuer the BROWSER
    used (`public_base_url`, e.g. `http://localhost:8080`), a token fetched
    service-side the internal one (`base_url`, e.g. `http://keycloak:8080`).
    Both are the same realm with the same keys, so both are accepted, and
    the keys always come from the internal address.

    `tenant` (P105-S43, ADR 0288): on a realm shared by several tenants, only
    tokens carrying this tenant in `og_tenant` are valid."""
    internal = f"{base_url.rstrip('/')}/realms/{realm}"
    jwks_url = f"{internal}/protocol/openid-connect/certs"
    validators = [
        TokenValidator(issuer=internal, audience=audience, jwks_url=jwks_url, tenant=tenant)
    ]
    if public_base_url:
        public = f"{public_base_url.rstrip('/')}/realms/{realm}"
        if public != internal:
            validators.append(
                TokenValidator(issuer=public, audience=audience, jwks_url=jwks_url, tenant=tenant)
            )
    return validators
