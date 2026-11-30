"""Microsoft 365 mailboxes through Microsoft Graph (P103-S1, ADR 0161 and its
addendum): the fourth `MailboxBackend`, next to POP3 and IMAP.

- **Auth:** OAuth2 client credentials with application permissions
  (`Mail.Read`, and `Mail.Send` for sending): an app registration in the
  tenant, consented once by its admin. An Application Access Policy should
  limit the app to the intended mailboxes (an operations step, see the ADR).
  The token is cached per tenant and app until shortly before it expires; the
  backend object itself is rebuilt on every poll tick.
- **Fetching:** a delta query over the inbox (`/mailFolders/inbox/messages/
  delta`) returns only what is new since the last sync. The first sync starts
  at the time the mailbox was set up (`receivedDateTime ge …`), so years of
  existing mail don't flood the mail room. Each new message is fetched as raw
  MIME (`$value`), so the existing parsing pipeline handles it unchanged.
  Immutable ids (`Prefer: IdType="ImmutableId"`) keep a message's id stable
  when it is moved in Outlook.
- **Read-only:** nothing is marked or moved, as with POP3/IMAP.
- **Delta state:** `sync_state` holds the new delta link after a fetch; the
  poll loop stores it once every message is processed, so a failure in
  between fetches the same messages again (dedupe by id) instead of losing
  them. An expired delta link (410) restarts from the last successful sync.
- **Throttling:** 429/503 are retried after `Retry-After` (at most three
  tries).
- **Sending:** `sendMail` with the raw MIME message, as the mailbox's own
  address; Graph files it under "Gesendete Elemente".
"""

from __future__ import annotations

import asyncio
import base64
import time
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from urllib.parse import quote

import httpx
from mail_connector.backends.interface import MailboxBackend, RawIncomingMessage

DEFAULT_AUTHORITY = "https://login.microsoftonline.com"
DEFAULT_API = "https://graph.microsoft.com/v1.0"
_SCOPE = "https://graph.microsoft.com/.default"
_TOKEN_MARGIN_SECONDS = 120
_MAX_TRIES = 3
_MAX_RETRY_AFTER = 30.0
_MAX_PAGES = 200
_IMMUTABLE_IDS = {"Prefer": 'IdType="ImmutableId"'}

# How a throttled call waits; tests replace it (not `asyncio.sleep` itself).
_sleep = asyncio.sleep

# (authority, tenant, client id) -> (access token, expires at monotonic).
_token_cache: dict[tuple[str, str, str], tuple[str, float]] = {}


class GraphError(RuntimeError):
    """A Graph or sign-in failure, worded for the admin page."""


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300] or f"HTTP {response.status_code}"
    error = body.get("error")
    if isinstance(error, dict):  # Graph
        return f"{error.get('code', '')}: {error.get('message', '')}".strip(": ")
    if isinstance(error, str):  # Entra ID token endpoint
        description = (body.get("error_description") or "").split("\r\n")[0]
        return f"{error}: {description}" if description else error
    return f"HTTP {response.status_code}"


class GraphBackend(MailboxBackend):
    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        mailbox: str,
        delta_link: str | None = None,
        since: datetime | None = None,
        authority: str = DEFAULT_AUTHORITY,
        api: str = DEFAULT_API,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._tenant = tenant_id
        self._client_id = client_id
        self._secret = client_secret
        self._mailbox = mailbox
        self._delta_link = delta_link
        self._since = since
        self._authority = authority.rstrip("/")
        self._api = api.rstrip("/")
        self._client = client
        # After a fetch: what the poll loop stores once the messages are in.
        self.sync_state: dict | None = None

    # --- HTTP -------------------------------------------------------------------

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
        return self._client

    async def _token(self, *, fresh: bool = False) -> str:
        key = (self._authority, self._tenant, self._client_id)
        cached = _token_cache.get(key)
        if cached and not fresh and cached[1] > time.monotonic():
            return cached[0]
        client = await self._http()
        response = await client.post(
            f"{self._authority}/{quote(self._tenant)}/oauth2/v2.0/token",
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._secret,
                "scope": _SCOPE,
            },
        )
        if response.status_code != 200:
            raise GraphError(f"Anmeldung bei Microsoft fehlgeschlagen ({_error_text(response)})")
        body = response.json()
        token = body["access_token"]
        lifetime = float(body.get("expires_in", 3599))
        _token_cache[key] = (token, time.monotonic() + max(lifetime - _TOKEN_MARGIN_SECONDS, 30))
        return token

    async def _request(
        self, method: str, url: str, *, headers: dict | None = None, **kwargs
    ) -> httpx.Response:
        """One Graph call: bearer token, one re-sign-in on 401, waiting out
        429/503 per `Retry-After`."""
        client = await self._http()
        fresh = False
        signed_in_again = False
        throttled = 0
        while True:
            token = await self._token(fresh=fresh)
            fresh = False
            response = await client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {token}", **(headers or {})},
                **kwargs,
            )
            if response.status_code == 401 and not signed_in_again:
                # A revoked or rotated token: sign in again, once.
                fresh = signed_in_again = True
                continue
            if response.status_code in (429, 503) and throttled < _MAX_TRIES - 1:
                throttled += 1
                try:
                    wait = float(response.headers.get("Retry-After", "2"))
                except ValueError:
                    wait = 2.0
                await _sleep(min(max(wait, 0.0), _MAX_RETRY_AFTER))
                continue
            return response
        return response

    def _user(self) -> str:
        return f"{self._api}/users/{quote(self._mailbox, safe='@')}"

    def _raise_for(self, response: httpx.Response, what: str) -> None:
        if response.status_code < 400:
            return
        hint = {
            403: " - fehlt der App die Berechtigung (Mail.Read/Mail.Send) oder schließt eine "
            "Application Access Policy dieses Postfach aus?",
            404: " - gibt es das Postfach in diesem Tenant?",
        }.get(response.status_code, "")
        raise GraphError(f"{what}: {_error_text(response)}{hint}")

    # --- MailboxBackend ---------------------------------------------------------------

    def _start_url(self, since: datetime) -> str:
        stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return (
            f"{self._user()}/mailFolders/inbox/messages/delta"
            f"?$select=id,receivedDateTime&$filter=receivedDateTime+ge+{stamp}"
        )

    async def fetch_new_messages(self) -> list[RawIncomingMessage]:
        started = datetime.now(UTC)
        since = self._since or started
        url = self._delta_link or self._start_url(since)
        ids: list[str] = []
        delta_link: str | None = None
        for _ in range(_MAX_PAGES):
            response = await self._request("GET", url, headers=_IMMUTABLE_IDS)
            if response.status_code == 410 and self._delta_link:
                # The delta link expired: start again a little before the
                # last successful sync; known messages are skipped by id.
                url = self._start_url(since - timedelta(hours=1))
                self._delta_link = None
                continue
            self._raise_for(response, "Posteingang nicht lesbar")
            body = response.json()
            for item in body.get("value", []):
                if "@removed" in item or not item.get("id"):
                    continue  # deleted or moved away: nothing to fetch
                ids.append(item["id"])
            if body.get("@odata.nextLink"):
                url = body["@odata.nextLink"]
                continue
            delta_link = body.get("@odata.deltaLink")
            break
        else:
            raise GraphError("Zu viele Seiten in der Delta-Abfrage - beim nächsten Abruf weiter")

        messages = []
        for message_id in dict.fromkeys(ids):
            response = await self._request(
                "GET", f"{self._user()}/messages/{quote(message_id)}/$value", headers=_IMMUTABLE_IDS
            )
            if response.status_code == 404:
                continue  # deleted since the delta query
            self._raise_for(response, "Nachricht nicht lesbar")
            messages.append(RawIncomingMessage(uid=message_id, raw_bytes=response.content))
        self.sync_state = {"graph_delta_link": delta_link, "graph_since": started}
        return messages

    async def check(self) -> None:
        """Signs in and reads the inbox's message count, nothing else."""
        await self._token(fresh=True)
        response = await self._request(
            "GET", f"{self._user()}/mailFolders/inbox?$select=id,totalItemCount"
        )
        self._raise_for(response, "Posteingang nicht erreichbar")

    async def send(self, message: EmailMessage) -> None:
        """Sends a MIME message as this mailbox; Graph saves it to "Gesendete
        Elemente"."""
        response = await self._request(
            "POST",
            f"{self._user()}/sendMail",
            headers={"Content-Type": "text/plain"},
            content=base64.b64encode(message.as_bytes()),
        )
        self._raise_for(response, "Versand über Microsoft 365 fehlgeschlagen")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
