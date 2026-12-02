"""HTTP Basic sign-in for connectors (P105-S30, ADR 0287 Decision 1).

CMIS and WebDAV clients send a username and password (or a Fachverfahren's
client id and secret) with every request. `LoginVerifier` checks them
against auth-service's `POST /login` and returns the **principal id** - the
`sub` of the token auth-service just issued - not the username. Rights,
teamspaces and the machine-client exclusion from „everyone" are all keyed by
that id; before P105-S30 the connectors passed the username, so a person's
own role assignments didn't apply and a machine client got everyone's
default-open rights through CMIS.

The token is read without verifying its signature: it comes straight from
auth-service over the internal network, in the response to this call.
Successful sign-ins are cached briefly, keyed by a hash of the credentials,
so a client's burst of requests costs one sign-in."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import threading
import time

import httpx

logger = logging.getLogger(__name__)


def principal_from_token(access_token: str) -> str | None:
    """The `sub` claim of a JWT, without verifying it (see module docstring)."""
    try:
        payload = access_token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (IndexError, ValueError):
        return None
    sub = claims.get("sub")
    return str(sub) if sub else None


class LoginVerifier:
    def __init__(self, auth_service_base_url: str, *, cache_seconds: float = 60.0) -> None:
        self._client = httpx.Client(base_url=auth_service_base_url, timeout=10.0)
        self._cache_seconds = cache_seconds
        self._cache: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _key(username: str, password: str) -> str:
        return hashlib.sha256(f"{username}\0{password}".encode()).hexdigest()

    def verify(self, username: str, password: str) -> str | None:
        """The principal id for these credentials, or None when they are
        wrong or auth-service can't be reached."""
        key = self._key(username, password)
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[1] > now:
                return hit[0]
        try:
            response = self._client.post(
                "/login", json={"username": username, "password": password}
            )
        except httpx.HTTPError:
            logger.warning("connector_auth_backend_unreachable")
            return None
        if response.status_code != 200:
            return None
        principal = principal_from_token(response.json().get("access_token", ""))
        if principal is None:
            return None
        with self._lock:
            self._cache[key] = (principal, now + self._cache_seconds)
            if len(self._cache) > 1000:
                self._cache = {k: v for k, v in self._cache.items() if v[1] > now}
        return principal
