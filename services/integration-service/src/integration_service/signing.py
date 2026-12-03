"""Standard Webhooks signatures (https://www.standardwebhooks.com, P105-S33).

- The secret is `whsec_` + base64 of 32 random bytes; the HMAC key is the
  decoded bytes.
- `webhook-signature` is `v1,<base64 HMAC-SHA256 over "id.timestamp.body">`;
  during a secret rotation it carries one such entry per valid secret,
  separated by spaces, and a receiver accepts any of them.

`verify` is what a receiver does - used by the tests and documented for
Fachverfahren."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

PREFIX = "whsec_"


def new_secret() -> str:
    return PREFIX + base64.b64encode(secrets.token_bytes(32)).decode()


def _key(secret: str) -> bytes:
    return base64.b64decode(secret.removeprefix(PREFIX))


def sign(secret: str, message_id: str, timestamp: int, body: bytes) -> str:
    signed = f"{message_id}.{timestamp}.".encode() + body
    digest = hmac.new(_key(secret), signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def signature_header(secrets_: list[str], message_id: str, timestamp: int, body: bytes) -> str:
    return " ".join(sign(s, message_id, timestamp, body) for s in secrets_)


def headers(secrets_: list[str], message_id: str, timestamp: int, body: bytes) -> dict[str, str]:
    return {
        "webhook-id": message_id,
        "webhook-timestamp": str(timestamp),
        "webhook-signature": signature_header(secrets_, message_id, timestamp, body),
        "content-type": "application/json",
        "user-agent": "OG-Doc-Webhooks/1",
    }


def verify(
    secret: str,
    headers_: dict[str, str],
    body: bytes,
    *,
    now: int,
    tolerance_seconds: int = 300,
) -> bool:
    """A receiver's check: a matching signature and a timestamp within the
    tolerance (against replays)."""
    try:
        timestamp = int(headers_["webhook-timestamp"])
        message_id = headers_["webhook-id"]
        offered = headers_["webhook-signature"].split()
    except (KeyError, ValueError):
        return False
    if abs(now - timestamp) > tolerance_seconds:
        return False
    expected = sign(secret, message_id, timestamp, body)
    return any(hmac.compare_digest(expected, candidate) for candidate in offered)
