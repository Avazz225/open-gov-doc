"""A small Microsoft Graph and Entra ID stand-in for the Graph backend's
tests (P103-S1): no real tenant here. It speaks the parts mail-connector
uses - the client-credentials token endpoint, the inbox delta query with
paging and delta links, raw MIME (`$value`), the inbox itself and `sendMail`
- and can throttle, expire a delta link or refuse access on request."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from urllib.parse import parse_qs, urlparse

import httpx

AUTHORITY = "https://login.mock.test"
API = "https://graph.mock.test/v1.0"
TENANT = "tenant-1"
CLIENT_ID = "client-1"
SECRET = "geheim"
MAILBOX = "poststelle@contoso.test"
PAGE_SIZE = 2


def mime(subject: str, body: str = "Hallo", sender: str = "buerger@example.org") -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = MAILBOX
    message["Subject"] = subject
    message.set_content(body)
    return message.as_bytes()


@dataclass
class _Message:
    id: str
    received: datetime
    raw: bytes


@dataclass
class GraphMock:
    messages: dict[str, _Message] = field(default_factory=dict)
    # Changes after the start, in order: ("add" | "remove", id). A delta
    # token is the number of changes it has seen.
    changes: list[tuple[str, str]] = field(default_factory=list)
    tokens_issued: int = 0
    throttle: int = 0
    expired_tokens: set[str] = field(default_factory=set)
    forbidden: bool = False
    revoke_token: bool = False
    sent: list[bytes] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)
    _counter: int = 0

    def add(self, subject: str, received: datetime | None = None) -> str:
        self._counter += 1
        message_id = f"AAMk-{self._counter}"
        self.messages[message_id] = _Message(
            message_id, received or datetime.now(UTC), mime(subject)
        )
        self.changes.append(("add", message_id))
        return message_id

    def remove(self, message_id: str) -> None:
        self.messages.pop(message_id, None)
        self.changes.append(("remove", message_id))

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self)

    # --- dispatch -----------------------------------------------------------------

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url.startswith(AUTHORITY):
            return self._token(request)
        if request.headers.get("Authorization") != f"Bearer token-{self.tokens_issued}":
            return _error(401, "InvalidAuthenticationToken", "Access token has expired")
        if self.revoke_token:
            self.revoke_token = False
            return _error(401, "InvalidAuthenticationToken", "Access token has expired")
        if self.throttle:
            self.throttle -= 1
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": {}})
        path = urlparse(url).path.removeprefix(urlparse(API).path)
        prefix = f"/users/{MAILBOX}"
        if not path.startswith(prefix):
            return _error(404, "ErrorInvalidUser", "The requested user is invalid.")
        if self.forbidden:
            return _error(403, "ErrorAccessDenied", "Access is denied.")
        rest = path.removeprefix(prefix)
        if rest == "/mailFolders/inbox/messages/delta":
            return self._delta(request)
        if rest == "/mailFolders/inbox":
            return httpx.Response(200, json={"id": "inbox", "totalItemCount": len(self.messages)})
        if rest.startswith("/messages/") and rest.endswith("/$value"):
            message = self.messages.get(rest.removeprefix("/messages/").removesuffix("/$value"))
            if message is None:
                return _error(404, "ErrorItemNotFound", "Not found")
            return httpx.Response(200, content=message.raw)
        if rest == "/sendMail" and request.method == "POST":
            self.sent.append(base64.b64decode(request.content))
            return httpx.Response(202)
        return _error(400, "BadRequest", f"unexpected {request.method} {rest}")

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        if urlparse(str(request.url)).path != f"/{TENANT}/oauth2/v2.0/token":
            return httpx.Response(
                400, json={"error": "invalid_request", "error_description": "AADSTS90002: Tenant"}
            )
        if form.get("client_id") != [CLIENT_ID] or form.get("client_secret") != [SECRET]:
            return httpx.Response(
                401,
                json={
                    "error": "invalid_client",
                    "error_description": "AADSTS7000215: Invalid client secret provided.\r\nTrace",
                },
            )
        assert form.get("grant_type") == ["client_credentials"]
        assert form.get("scope") == ["https://graph.microsoft.com/.default"]
        self.tokens_issued += 1
        return httpx.Response(
            200, json={"access_token": f"token-{self.tokens_issued}", "expires_in": 3599}
        )

    def _delta(self, request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        base = f"{API}/users/{MAILBOX}/mailFolders/inbox/messages/delta"
        if "$deltatoken" in params:
            token = params["$deltatoken"]
            if token in self.expired_tokens:
                return _error(410, "SyncStateNotFound", "The sync state is not found.")
            seen = int(token)
            items = [
                {"id": mid} if kind == "add" else {"id": mid, "@removed": {"reason": "deleted"}}
                for kind, mid in self.changes[seen:]
            ]
            return httpx.Response(
                200,
                json={
                    "value": items,
                    "@odata.deltaLink": f"{base}?$deltatoken={len(self.changes)}",
                },
            )
        if "$skiptoken" in params:
            page, since = params["$skiptoken"].split("|", 1)
            start = int(page) * PAGE_SIZE
        else:
            flt = params.get("$filter", "")
            assert flt.startswith("receivedDateTime ge "), flt
            since, start = flt.removeprefix("receivedDateTime ge "), 0
        floor = datetime.fromisoformat(since.replace("Z", "+00:00"))
        matching = sorted(
            (m for m in self.messages.values() if m.received >= floor), key=lambda m: m.received
        )
        chunk = matching[start : start + PAGE_SIZE]
        body: dict = {
            "value": [{"id": m.id, "receivedDateTime": m.received.isoformat()} for m in chunk]
        }
        if start + PAGE_SIZE < len(matching):
            body["@odata.nextLink"] = f"{base}?$skiptoken={start // PAGE_SIZE + 1}|{since}"
        else:
            body["@odata.deltaLink"] = f"{base}?$deltatoken={len(self.changes)}"
        return httpx.Response(200, json=body)


def _error(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, content=json.dumps({"error": {"code": code, "message": message}}))
