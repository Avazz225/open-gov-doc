"""Connector sign-in returns the principal id (P105-S30)."""

import base64
import json

import httpx
from dms_connector_sdk.login import LoginVerifier, principal_from_token


def _token(sub: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"sub": sub}).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{payload}.sig"


def test_principal_from_token():
    assert principal_from_token(_token("abc-123")) == "abc-123"
    assert principal_from_token("not a token") is None


def test_verify_returns_sub_and_caches_success_only():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["username"])
        if body["password"] == "richtig":
            return httpx.Response(200, json={"access_token": _token("sub-of-" + body["username"])})
        return httpx.Response(401, json={"detail": "nein"})

    verifier = LoginVerifier("http://auth")
    verifier._client = httpx.Client(base_url="http://auth", transport=httpx.MockTransport(handler))
    assert verifier.verify("anna", "richtig") == "sub-of-anna"
    assert verifier.verify("anna", "richtig") == "sub-of-anna"
    assert calls == ["anna"]  # cached
    assert verifier.verify("anna", "falsch") is None
    assert verifier.verify("anna", "falsch") is None
    assert calls == ["anna", "anna", "anna"]  # failures aren't cached
