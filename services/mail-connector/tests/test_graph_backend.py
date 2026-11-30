"""Microsoft 365 mailboxes through Graph (P103-S1, ADR 0161 addendum),
against a Graph mock: client-credentials sign-in with a cached token, delta
queries starting at setup, raw MIME, throttling, an expired delta link, the
connection test and sending - then through mail-connector's own API: a Graph
mailbox set up, polled into the mail room, and used as a sender."""

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from mail_connector.backends import graph_backend
from mail_connector.backends.graph_backend import GraphBackend, GraphError
from mail_connector.main import app

# The tests run with `--import-mode=importlib`, so the folder isn't on the
# path: the Graph mock beside this file is loaded by its location.
_spec = importlib.util.spec_from_file_location(
    "graph_mock", Path(__file__).with_name("graph_mock.py")
)
_graph_mock = importlib.util.module_from_spec(_spec)
sys.modules["graph_mock"] = _graph_mock  # its dataclasses look themselves up there
_spec.loader.exec_module(_graph_mock)
API, AUTHORITY, CLIENT_ID = _graph_mock.API, _graph_mock.AUTHORITY, _graph_mock.CLIENT_ID
MAILBOX, SECRET, TENANT = _graph_mock.MAILBOX, _graph_mock.SECRET, _graph_mock.TENANT
GraphMock = _graph_mock.GraphMock

MAIL_ADMIN = {"X-DMS-Principal": "mail-connector-test-mail-admin"}
POSTSTELLE = {"X-DMS-Principal": "poststelle-1", "X-DMS-Roles": "dms-poststelle"}


@pytest.fixture(autouse=True)
def _fresh_tokens(monkeypatch):
    graph_backend._token_cache.clear()

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(graph_backend, "_sleep", no_wait)


def _backend(mock: GraphMock, **overrides) -> GraphBackend:
    values = {
        "tenant_id": TENANT,
        "client_id": CLIENT_ID,
        "client_secret": SECRET,
        "mailbox": MAILBOX,
        "authority": AUTHORITY,
        "api": API,
        "client": httpx.AsyncClient(transport=mock.transport()),
        **overrides,
    }
    return GraphBackend(**values)


def _subjects(messages) -> list[str]:
    return [message_from_bytes(m.raw_bytes)["Subject"] for m in messages]


async def test_first_sync_starts_at_setup_then_only_whats_new():
    mock = GraphMock()
    setup = datetime.now(UTC)
    mock.add("Alt, vor der Einrichtung", received=setup - timedelta(days=30))
    for n in range(3):  # over two delta pages
        mock.add(f"Neu {n}", received=setup + timedelta(seconds=n + 1))

    first = _backend(mock, since=setup)
    messages = await first.fetch_new_messages()
    assert _subjects(messages) == ["Neu 0", "Neu 1", "Neu 2"]
    assert all(m.uid.startswith("AAMk-") for m in messages)
    state = first.sync_state
    assert state["graph_delta_link"].endswith("$deltatoken=4")
    # Immutable ids, so a message moved in Outlook keeps its id.
    assert all(
        r.headers.get("Prefer") == 'IdType="ImmutableId"'
        for r in mock.requests
        if "graph" in str(r.url)
    )

    # Next tick: a new backend object (the poll loop builds one per tick),
    # the stored delta link, the cached token.
    gone = mock.add("Gleich wieder gelöscht")
    mock.add("Danach")
    mock.remove(gone)
    second = _backend(mock, since=state["graph_since"], delta_link=state["graph_delta_link"])
    assert _subjects(await second.fetch_new_messages()) == ["Danach"]
    assert mock.tokens_issued == 1
    # Nothing was changed in the mailbox: only GET requests.
    assert {r.method for r in mock.requests if "graph" in str(r.url)} == {"GET"}


async def test_throttling_a_revoked_token_and_an_expired_delta_link():
    mock = GraphMock()
    setup = datetime.now(UTC) - timedelta(minutes=5)
    mock.add("Eins", received=setup + timedelta(seconds=1))
    first = _backend(mock, since=setup)
    await first.fetch_new_messages()

    mock.add("Zwei")
    mock.throttle = 2  # 429 twice, then through
    mock.revoke_token = True
    mock.expired_tokens.add(first.sync_state["graph_delta_link"].rsplit("=", 1)[1])
    again = _backend(
        mock, since=first.sync_state["graph_since"], delta_link=first.sync_state["graph_delta_link"]
    )
    # Restarts a little before the last sync: both come again, the poll
    # loop skips the known one by id.
    assert _subjects(await again.fetch_new_messages()) == ["Eins", "Zwei"]
    assert mock.tokens_issued == 2  # signed in again after the 401


async def test_the_connection_test_names_the_problem():
    mock = GraphMock()
    await _backend(mock).check()
    with pytest.raises(GraphError, match="Anmeldung bei Microsoft fehlgeschlagen.*invalid_client"):
        await _backend(mock, client_secret="falsch").check()
    with pytest.raises(GraphError, match="Postfach in diesem Tenant"):
        await _backend(mock, mailbox="niemand@contoso.test").check()
    mock.forbidden = True
    with pytest.raises(GraphError, match="Application Access Policy"):
        await _backend(mock).check()


async def test_sending_posts_the_mime_message_as_the_mailbox():
    from email.message import EmailMessage

    mock = GraphMock()
    message = EmailMessage()
    message["From"] = MAILBOX
    message["To"] = "buerger@example.org"
    message["Subject"] = "Ihr Antrag"
    message.set_content("Guten Tag")
    await _backend(mock).send(message)
    sent = message_from_bytes(mock.sent[0])
    assert sent["Subject"] == "Ihr Antrag" and sent["From"] == MAILBOX


# --- Through mail-connector's API ----------------------------------------------------------


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _graph_mailbox(**overrides) -> dict:
    return {
        "id": "m365",
        "name": "Poststelle (Microsoft 365)",
        "kind": "central",
        "inbound_protocol": "graph",
        "graph_tenant_id": TENANT,
        "graph_client_id": CLIENT_ID,
        "graph_mailbox": MAILBOX,
        "password": SECRET,
        **overrides,
    }


class _NoMail:
    """Every other mailbox in these tests: nothing to fetch (keeps the
    development mailpit out of the tick)."""

    async def fetch_new_messages(self):
        return []

    async def check(self):
        return None


def _mock_factory(mock: GraphMock):
    def factory(config):
        if config.inbound_protocol != "graph":
            return _NoMail()
        return GraphBackend(
            tenant_id=config.graph_tenant_id,
            client_id=config.graph_client_id,
            client_secret=config.graph_client_secret,
            mailbox=config.graph_mailbox,
            delta_link=config.graph_delta_link,
            since=config.graph_since,
            authority=AUTHORITY,
            api=API,
            client=httpx.AsyncClient(transport=mock.transport()),
        )

    return factory


def test_a_graph_mailbox_is_set_up_tested_polled_and_used_as_sender(client):
    from mail_connector import main

    mock = GraphMock()
    mock.add("Vor der Einrichtung", received=datetime.now(UTC) - timedelta(days=3))
    app.state.backend_factory = _mock_factory(mock)

    incomplete = client.post(
        "/mailbox-config", json=_graph_mailbox(graph_client_id=""), headers=MAIL_ADMIN
    )
    assert incomplete.status_code == 422 and "Client-ID" in incomplete.text
    test = client.post("/mailbox-config/test", json=_graph_mailbox(), headers=MAIL_ADMIN)
    assert test.json() == {"ok": True, "error": None}
    wrong = client.post(
        "/mailbox-config/test", json=_graph_mailbox(password="falsch"), headers=MAIL_ADMIN
    )
    assert wrong.json()["ok"] is False and "invalid_client" in wrong.json()["error"]

    created = client.post("/mailbox-config", json=_graph_mailbox(), headers=MAIL_ADMIN)
    assert created.status_code == 201, created.text
    out = created.json()
    assert out["inbound_protocol"] == "graph" and out["host"] is None
    assert out["graph_mailbox"] == MAILBOX and out["has_password"] is True
    assert out["graph_since"] is not None and "graph_delta_link" not in out

    mock.add("Antrag auf Akteneinsicht")
    client.portal.call(main._poll_tick, app.state.session_factory)
    inbound = client.get("/inbound", params={"mailbox_id": "m365"}, headers=POSTSTELLE).json()
    subjects = [m["subject"] for m in inbound]
    assert subjects == ["Antrag auf Akteneinsicht"]  # nothing from before the setup
    entry = next(
        m for m in client.get("/mailbox-config", headers=MAIL_ADMIN).json() if m["id"] == "m365"
    )
    assert entry["last_poll_ok"] is True
    # After the first sync, `graph_since` is the last sync, not the setup.
    assert entry["graph_synced"] is True and out["graph_synced"] is False

    # A second tick fetches nothing again: the delta link was stored.
    client.portal.call(main._poll_tick, app.state.session_factory)
    again = client.get("/inbound", params={"mailbox_id": "m365"}, headers=POSTSTELLE).json()
    assert len(again) == 1

    sent = client.post(
        "/outbound",
        json={
            "to_address": "buerger@example.org",
            "subject": "Eingangsbestätigung",
            "body": "Ihr Antrag ist eingegangen.",
            "from_mailbox_id": "m365",
        },
        headers=POSTSTELLE,
    )
    assert sent.status_code == 201, sent.text
    assert sent.json()["status"] == "sent" and sent.json()["from_address"] == MAILBOX
    assert message_from_bytes(mock.sent[0])["From"] == MAILBOX

    not_graph = client.post(
        "/outbound",
        json={"to_address": "a@b.c", "subject": "x", "body": "y", "from_mailbox_id": "central"},
        headers=POSTSTELLE,
    )
    assert not_graph.status_code == 422


def test_changing_the_mailbox_address_restarts_the_sync(client):
    from mail_connector import main

    mock = GraphMock()
    app.state.backend_factory = _mock_factory(mock)
    client.post("/mailbox-config", json=_graph_mailbox(), headers=MAIL_ADMIN)
    client.portal.call(main._poll_tick, app.state.session_factory)

    async def delta_link():
        async with app.state.session_factory() as session:
            from mail_connector.models import Mailbox

            row = await session.get(Mailbox, "m365")
            return row.graph_delta_link, row.graph_since

    link, since = client.portal.call(delta_link)
    assert link is not None
    # A name change keeps the sync, an address change restarts it.
    client.put(
        "/mailbox-config/m365",
        json=_graph_mailbox(name="Umbenannt", password=None),
        headers=MAIL_ADMIN,
    )
    assert client.portal.call(delta_link)[0] == link
    client.put(
        "/mailbox-config/m365",
        json=_graph_mailbox(graph_mailbox="POST2@contoso.test", password=None),
        headers=MAIL_ADMIN,
    )
    link2, since2 = client.portal.call(delta_link)
    assert link2 is None and since2 > since
