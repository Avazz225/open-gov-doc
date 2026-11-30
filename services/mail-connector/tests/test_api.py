import email.message
import os
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from dms_db_base import build_engine, make_session_factory
from fastapi.testclient import TestClient
from mail_connector import repository
from mail_connector.backends.interface import RawIncomingMessage
from mail_connector.main import _ingest_message, _ingest_message_or_skip_duplicate, app, settings

OBJECT_TYPE_SERVICE_URL = os.environ.get("TEST_OBJECT_TYPE_SERVICE_URL", "http://localhost:8007")
DOCUMENT_SERVICE_URL = os.environ.get("TEST_DOCUMENT_SERVICE_URL", "http://localhost:8006")
# "mailpit" (Docker-interner Hostname) löst vom Testlaufhost aus nicht auf -
# gleiche Überschreibung wie `DMS_SMTP_HOST` in conftest.py, hier für den
# direkten Zugriff auf mailpits eigene REST-API (Nachrichten-Verifikation).
MAILPIT_URL = os.environ.get("TEST_MAILPIT_URL", "http://localhost:8025")
PERMISSION_SERVICE_URL = os.environ.get("TEST_PERMISSION_SERVICE_URL", "http://localhost:8004")

ADMIN_HEADERS = {"X-DMS-Principal": "poststelle-1", "X-DMS-Roles": "dms-poststelle"}
# Department RBAC (P32-S3, ADR 0132) - same `poststelle_role` as ADMIN_HEADERS,
# but deliberately never granted membership in the "finanzen" department group
# below, to exercise the negative (403) path.
OTHER_DEPT_HEADERS = {"X-DMS-Principal": "poststelle-2", "X-DMS-Roles": "dms-poststelle"}
# `POST /groups`/`POST /groups/{id}/members` are self-gated behind
# `admin.user_management` (P32-S1, ADR 0130) - same
# `ROLE_ADMIN_PRINCIPAL_ID`/`domain-admin-users` bootstrap precedent already
# established in webdav-connector/tests/conftest.py's
# `_grant_role_admin_permission`.
ROLE_ADMIN_PRINCIPAL_ID = "mail-connector-test-role-admin"


@pytest.fixture(scope="session", autouse=True)
def _grant_role_admin_permission():
    with httpx.Client(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as pc:
        roles = pc.get("/roles").json()
        role_id = next(r["id"] for r in roles if r["name"] == "domain-admin-users")
        existing = pc.get(
            "/role-assignments", params={"principal_id": ROLE_ADMIN_PRINCIPAL_ID}
        ).json()
        if any(a["role_id"] == role_id for a in existing):
            return
        response = pc.post(
            "/role-assignments",
            json={
                "principal_type": "user",
                "principal_id": ROLE_ADMIN_PRINCIPAL_ID,
                "role_id": role_id,
                "resource_id": "root",
            },
        )
        response.raise_for_status()


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _build_raw_message(
    *, subject: str, body: str = "Sehr geehrte Damen und Herren.", attachment: bytes | None = None
) -> bytes:
    msg = email.message.EmailMessage()
    msg["From"] = "buerger@example.com"
    msg["To"] = "posteingang@dms.local"
    msg["Subject"] = subject
    msg.set_content(body)
    if attachment is not None:
        msg.add_attachment(attachment, maintype="application", subtype="pdf", filename="anhang.pdf")
    return bytes(msg)


async def _ingest(
    session,
    *,
    uid: str,
    subject: str,
    body: str = "Hallo",
    attachment: bytes | None = None,
    mailbox_id: str = "central",
):
    raw = RawIncomingMessage(
        uid=uid, raw_bytes=_build_raw_message(subject=subject, body=body, attachment=attachment)
    )
    await _ingest_message(session, mailbox_id, raw)
    await session.commit()


def _real_document_with_kennzeichen() -> tuple[str, str]:
    """Legt einen echten Dokument-Objekttyp mit Kennzeichengenerator sowie
    ein Dokument dieses Typs an (P5e-S1) - liefert (document_id, kennzeichen)."""
    response = httpx.post(
        f"{OBJECT_TYPE_SERVICE_URL}/object-types",
        json={
            "name": f"mail-connector-test-type-{uuid.uuid4().hex[:8]}",
            "applies_to": "document",
            "kennzeichen_format": "{YYYY}-{Laufende_Nummer}",
        },
        timeout=30.0,
        # Post-Roadmap Phase 38 Session 3: `POST /object-types` now
        # requires `admin.object_config` - reuses this file's own
        # `CONFIG_ADMIN_PRINCIPAL_ID` (conftest.py, already granted
        # `domain-admin-config` for workflow-service config imports).
        headers={"X-DMS-Principal": "mail-connector-test-config-admin"},
    )
    response.raise_for_status()
    object_type_id = response.json()["id"]

    upload = httpx.post(
        f"{DOCUMENT_SERVICE_URL}/documents",
        data={
            "title": "Ausgangsdokument",
            "created_by": "alice",
            "object_type_id": str(object_type_id),
        },
        files={"file": ("dokument.txt", b"Inhalt", "text/plain")},
        timeout=30.0,
        # Post-Roadmap Phase 38 Session 4 (ADR 0149): document-service's
        # core endpoints now require a valid X-DMS-Principal.
        headers={"X-DMS-Principal": "mail-connector-tests"},
    )
    upload.raise_for_status()
    document = upload.json()

    # Der generierte Zähler startet bei jedem frisch angelegten Objekttyp
    # wieder bei 1 (P5e-S1) - über mehrere Testfälle hinweg würde das
    # wiederholt dasselbe "2026-001" liefern und eine absichtlich mehrdeutige
    # (weil objekttyp-übergreifend nicht eindeutige) Kennzeichen-Kollision
    # zwischen unabhängigen Tests erzeugen. Ein eindeutiger Testwert wird
    # stattdessen über die bereits bestehende admin-gegatete Kennzeichen-
    # Änderung gesetzt (siehe document-service's `test_update_kennzeichen_
    # with_admin_role_succeeds`).
    # Ein einzelner Bindestrich, damit der Kandidaten-Regex den gesamten Wert
    # als EIN Token erkennt - ein zusätzlicher Bindestrich würde stattdessen
    # in zwei kürzere Kandidaten zerfallen. Seit Post-Roadmap Phase 19
    # Session 11 wird das Kandidaten-Muster aus dem tatsächlich
    # konfigurierten `kennzeichen_format` abgeleitet (`{YYYY}-{Laufende_
    # Nummer}` hier) - `Laufende_Nummer` ist dabei stets rein numerisch
    # (`_render_kennzeichen`s `f"{n:03d}"`), daher rein numerische Ziffern
    # statt eines Hex-Suffixes für den Eindeutigkeits-Anteil.
    unique_kennzeichen = f"2026-{uuid.uuid4().int % 10**8:08d}"
    attributes = {**document["attributes"], "Kennzeichen": unique_kennzeichen}
    patch = httpx.patch(
        f"{DOCUMENT_SERVICE_URL}/documents/{document['id']}",
        json={"attributes": attributes},
        headers={"X-DMS-Roles": "dms-admin", "X-DMS-Principal": "mail-connector-tests"},
        timeout=30.0,
    )
    patch.raise_for_status()
    return document["id"], unique_kennzeichen


# RBAC (P19-S5, ADR 0070) - case-service verlangt seither X-DMS-Principal;
# die "everyone"-Gruppe gewährt case.read per Default, ein beliebiger
# nicht-leerer Principal genügt.
_CASE_TEST_HEADERS = {"X-DMS-Principal": "mail-connector-tests"}


async def _get_case(case_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as c:
        response = await c.get(f"http://localhost:8016/cases/{case_id}", headers=_CASE_TEST_HEADERS)
        response.raise_for_status()
        return response.json()


async def _get_case_documents(case_id: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=30.0) as c:
        response = await c.get(
            f"http://localhost:8016/cases/{case_id}/documents", headers=_CASE_TEST_HEADERS
        )
        response.raise_for_status()
        return response.json()


async def _get_document(document_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as c:
        response = await c.get(
            f"{DOCUMENT_SERVICE_URL}/documents/{document_id}",
            headers={"X-DMS-Principal": "mail-connector-tests"},
        )
        response.raise_for_status()
        return response.json()


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["service"] == "mail-connector"


def test_list_inbound_requires_principal(client):
    response = client.get("/inbound")
    assert response.status_code == 401


def test_list_inbound_requires_poststelle_role(client):
    response = client.get(
        "/inbound", headers={"X-DMS-Principal": "someone", "X-DMS-Roles": "nothing-relevant"}
    )
    assert response.status_code == 403


async def test_ingest_without_match_stays_unassigned(client, session):
    await _ingest(session, uid="uid-1", subject="Allgemeine Anfrage", body="Kein Bezug erkennbar.")

    response = client.get("/inbound", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    [message] = [m for m in response.json() if m["from_address"] == "buerger@example.com"]
    assert message["status"] == "unassigned"
    assert message["proposed_target_id"] is None
    # Multi-Postfach-Modell (14.2, Post-Roadmap Phase 31 Session 12a) -
    # `_ingest` beansprucht standardmaessig das Standard-Postfach "central".
    assert message["mailbox_id"] == "central"
    # Textkörper zählt als eigener (synthetischer) Anhang.
    assert len(message["attachments"]) == 1
    assert message["attachments"][0]["scan_status"] == "clean"


async def test_ingest_with_attachment_scans_and_stores_both_parts(client, session):
    await _ingest(session, uid="uid-2", subject="Mit Anhang", attachment=b"%PDF-1.4 Testinhalt")

    response = client.get("/inbound", headers=ADMIN_HEADERS)
    [message] = [m for m in response.json() if m["subject"] == "Mit Anhang"]
    assert len(message["attachments"]) == 2
    filenames = {a["filename"] for a in message["attachments"]}
    assert "anhang.pdf" in filenames


async def test_two_back_to_back_ingests_do_not_hit_the_cross_event_loop_error(client, session):
    """P53-S4 regression test. Two real, sequential `_ingest()` calls in one
    test - each one bypasses `TestClient`'s own request dispatch (runs on
    pytest-asyncio's event loop, not the `TestClient` portal's) - used to be
    documented in this file as reliably flaky (see
    `test_list_inbound_without_filter_excludes_inaccessible_departmental_mailbox`'s
    docstring), the actual, previously-unfixed
    `RuntimeError: ... bound to a different event loop` this whole session
    exists to close: `_ingest_message` used to read the long-lived
    `app.state.documents`/`app.state.cases`/`app.state.virus_scan`/
    `app.state.storage` clients, which bind to whichever event loop first
    uses them - a second call from a different loop than the first (or a
    concurrent touch from the background `_poll_loop` task, always running
    on the `TestClient` portal's own loop) could crash. `_ingest_message`
    now constructs its own short-lived clients per call (same pattern
    `_load_candidate_pattern` already used), so two calls no longer share
    any client object at all - this test simply proves both succeed."""
    await _ingest(session, uid="uid-2b-first", subject="Erste Nachricht")
    await _ingest(session, uid="uid-2b-second", subject="Zweite Nachricht")

    response = client.get("/inbound", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    subjects = {m["subject"] for m in response.json()}
    assert "Erste Nachricht" in subjects
    assert "Zweite Nachricht" in subjects


async def test_ingest_detects_unique_kennzeichen_match(client, session):
    document_id, kennzeichen = _real_document_with_kennzeichen()

    await _ingest(session, uid="uid-3", subject=f"Rueckmeldung zu Az: {kennzeichen}")

    response = client.get(
        "/inbound", params={"status_filter": "proposed_match"}, headers=ADMIN_HEADERS
    )
    [message] = [m for m in response.json() if m["match_value"] == kennzeichen]
    assert message["match_type"] == "kennzeichen"
    assert message["proposed_target_type"] == "document"
    assert message["proposed_target_id"] == document_id


async def test_ingest_detects_unique_vorgangsnummer_match(client, session, real_case_id):
    case = await _get_case(real_case_id)
    vorgangsnummer = case["vorgangsnummer"]
    assert vorgangsnummer is not None

    await _ingest(session, uid="uid-4", subject=f"Vorgang {vorgangsnummer}")

    response = client.get("/inbound", headers=ADMIN_HEADERS)
    [message] = [m for m in response.json() if m["match_value"] == vorgangsnummer]
    assert message["match_type"] == "vorgangsnummer"
    assert message["proposed_target_type"] == "case"
    assert message["proposed_target_id"] == real_case_id


async def test_confirm_match_creates_document_in_matched_folder(client, session):
    document_id, kennzeichen = _real_document_with_kennzeichen()
    original = await _get_document(document_id)

    await _ingest(
        session, uid="uid-5", subject=f"Az: {kennzeichen}", body="Anbei die Rueckmeldung."
    )
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["match_value"] == kennzeichen
    ]

    response = client.post(
        f"/inbound/{message['id']}/confirm-match",
        json={"title": "Rueckmeldung"},
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "confirmed"
    [attachment] = body["attachments"]
    assert attachment["resulting_document_id"] is not None

    created = await _get_document(attachment["resulting_document_id"])
    assert created["folder_id"] == original["folder_id"]
    assert created["title"] == "Rueckmeldung"

    # Ein zweites Mal bestätigen ist nicht mehr möglich (409).
    again = client.post(
        f"/inbound/{message['id']}/confirm-match", json={"title": "Nochmal"}, headers=ADMIN_HEADERS
    )
    assert again.status_code == 409


async def test_confirm_match_without_folder_id_for_case_match_returns_400(
    client, session, real_case_id
):
    case = await _get_case(real_case_id)
    vorgangsnummer = case["vorgangsnummer"]

    await _ingest(session, uid="uid-6", subject=f"Vorgang {vorgangsnummer}")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["match_value"] == vorgangsnummer
    ]

    response = client.post(
        f"/inbound/{message['id']}/confirm-match",
        json={"title": "Rueckmeldung"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 400


async def test_assign_manually_creates_document_and_adds_case_reference(
    client, session, real_case_id
):
    await _ingest(session, uid="uid-7", subject="Ohne erkennbaren Bezug")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Ohne erkennbaren Bezug"
    ]
    assert message["status"] == "unassigned"

    response = client.post(
        f"/inbound/{message['id']}/assign",
        json={"title": "Manuell zugeordnet", "folder_id": "root", "case_id": real_case_id},
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "confirmed"

    references = await _get_case_documents(real_case_id)
    assert len(references) == 1


async def test_reject_message(client, session):
    await _ingest(session, uid="uid-8", subject="Spam")
    [message] = [
        m for m in client.get("/inbound", headers=ADMIN_HEADERS).json() if m["subject"] == "Spam"
    ]

    response = client.post(
        f"/inbound/{message['id']}/reject", json={"reason": "Werbung"}, headers=ADMIN_HEADERS
    )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["rejected_reason"] == "Werbung"


async def test_ingest_rejects_oversized_message_without_parsing_it(client, session, monkeypatch):
    """ADR 0189/P61-S4: `_parse_message` previously decoded every MIME part
    fully into memory with no size cap at all - a real DoS vector against a
    service with genuine unauthenticated-adjacent external attack surface.
    `settings.max_message_size_bytes` lowered to a small value so a
    realistically-sized test message trips it, without needing an actual
    25 MiB payload in the test."""
    monkeypatch.setattr(settings, "max_message_size_bytes", 100)
    await _ingest(session, uid="uid-oversized", subject="Zu gross", body="x" * 500)

    response = client.get("/inbound", headers=ADMIN_HEADERS)
    [message] = [
        m
        for m in response.json()
        if m["subject"] == "(Nachricht überschreitet die maximal zulässige Größe)"
    ]
    assert message["status"] == "rejected"
    assert "100" in message["rejected_reason"]
    # Not parsed at all - the synthetic body-text attachment that a normal
    # ingest would have created is absent.
    assert message["attachments"] == []


async def test_ingest_or_skip_duplicate_swallows_race_against_another_replica(client, session):
    """P62-S1: `_poll_loop`'s own idempotency check (`get_by_source_uid`) is
    check-then-act, not atomic - only reachable with >1 replica polling the
    same mailbox concurrently. Simulated here by seeding a conflicting row
    directly (same `(mailbox_id, uid)`) before calling
    `_ingest_message_or_skip_duplicate` - the resulting `IntegrityError`
    from `create_inbound_message`'s own unique constraint must be swallowed,
    not raised, and must not create a second row."""
    await repository.create_inbound_message(
        session,
        mailbox_id="central",
        source_uid="uid-replica-race",
        from_address="erste-replika@example.com",
        subject="Zuerst gewonnen",
        body_text="",
        received_at=datetime.now(UTC),
        match_type=None,
        match_value=None,
        proposed_target_type=None,
        proposed_target_id=None,
        match_candidates=[],
    )
    await session.commit()

    raw = RawIncomingMessage(
        uid="uid-replica-race",
        raw_bytes=_build_raw_message(subject="Verlierer der Race"),
    )
    await _ingest_message_or_skip_duplicate(session, "central", raw)

    response = client.get("/inbound", headers=ADMIN_HEADERS)
    matching = [
        m
        for m in response.json()
        if m["from_address"] == "erste-replika@example.com" or m["subject"] == "Verlierer der Race"
    ]
    assert len(matching) == 1
    assert matching[0]["subject"] == "Zuerst gewonnen"


def test_outbound_requires_poststelle_role(client):
    response = client.post(
        "/outbound",
        json={"to_address": "extern@example.com", "subject": "Antwort", "body": "Hallo"},
        headers={"X-DMS-Principal": "someone", "X-DMS-Roles": "nothing-relevant"},
    )
    assert response.status_code == 403


def test_send_outbound_and_list(client):
    response = client.post(
        "/outbound",
        json={
            "to_address": "extern@example.com",
            "subject": "Antwort auf Ihre Anfrage",
            "body": "Vielen Dank fuer Ihre Nachricht.",
        },
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "sent"
    assert body["error_message"] is None
    # sent_by kommt aus X-DMS-Principal, nicht aus dem Body (keine
    # client-gefälschte Urheberangabe möglich).
    assert body["sent_by"] == "poststelle-1"

    listed = client.get("/outbound", headers=ADMIN_HEADERS)
    assert listed.status_code == 200
    assert any(m["to_address"] == "extern@example.com" for m in listed.json())


def _upload_test_document(*, filename: str, content_type: str, data: bytes) -> str:
    response = httpx.post(
        f"{DOCUMENT_SERVICE_URL}/documents",
        data={"title": "Anhang-Testdokument", "created_by": "alice"},
        files={"file": (filename, data, content_type)},
        timeout=30.0,
        headers={"X-DMS-Principal": "mail-connector-tests"},
    )
    response.raise_for_status()
    return response.json()["id"]


def _find_mailpit_message_by_subject(subject: str) -> dict:
    response = httpx.get(f"{MAILPIT_URL}/api/v1/search", params={"query": subject}, timeout=30.0)
    response.raise_for_status()
    [summary] = response.json()["messages"]
    detail = httpx.get(f"{MAILPIT_URL}/api/v1/message/{summary['ID']}", timeout=30.0)
    detail.raise_for_status()
    return detail.json()


def test_send_outbound_with_related_document_attaches_file(client):
    filename = f"anhang-{uuid.uuid4().hex[:8]}.txt"
    content = b"Inhalt des verknuepften Dokuments fuer den Postausgang-Anhang-Test."
    document_id = _upload_test_document(filename=filename, content_type="text/plain", data=content)
    subject = f"Antwort mit Anhang {uuid.uuid4().hex[:8]}"

    try:
        response = client.post(
            "/outbound",
            json={
                "to_address": "extern@example.com",
                "subject": subject,
                "body": "Anbei das angeforderte Dokument.",
                "related_document_id": document_id,
            },
            headers=ADMIN_HEADERS,
        )

        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "sent"
        assert body["related_document_id"] == document_id

        message = _find_mailpit_message_by_subject(subject)
        [attachment] = message["Attachments"]
        assert attachment["FileName"] == filename
        assert attachment["ContentType"] == "text/plain"
        assert attachment["Size"] == len(content)

        part = httpx.get(
            f"{MAILPIT_URL}/api/v1/message/{message['ID']}/part/{attachment['PartID']}",
            timeout=30.0,
        )
        part.raise_for_status()
        assert part.content == content
    finally:
        httpx.delete(
            f"{DOCUMENT_SERVICE_URL}/documents/{document_id}",
            timeout=30.0,
            headers={"X-DMS-Principal": "mail-connector-tests"},
        )


def test_send_outbound_with_unknown_related_document_returns_400(client):
    response = client.post(
        "/outbound",
        json={
            "to_address": "extern@example.com",
            "subject": "Sollte nicht versendet werden",
            "body": "Hallo",
            "related_document_id": "does-not-exist",
        },
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == 400
    # Kein Datensatz angelegt (Eingabefehler VOR dem Versandversuch geprüft,
    # siehe `_attach_related_document`s Aufrufstelle in `send_outbound`).
    listed = client.get("/outbound", headers=ADMIN_HEADERS)
    assert not any(m["subject"] == "Sollte nicht versendet werden" for m in listed.json())


# --- Multi-Postfach-Modell (14.2, Post-Roadmap Phase 31 Session 12a) -------


def test_list_mailboxes_requires_principal(client):
    response = client.get("/mailboxes")
    assert response.status_code == 401


def test_list_mailboxes_requires_poststelle_role(client):
    response = client.get(
        "/mailboxes", headers={"X-DMS-Principal": "someone", "X-DMS-Roles": "nothing-relevant"}
    )
    assert response.status_code == 403


def test_list_mailboxes_returns_configured_mailboxes_without_credentials(client):
    response = client.get("/mailboxes", headers=ADMIN_HEADERS)

    assert response.status_code == 200
    [mailbox] = response.json()
    assert mailbox == {
        "id": "central",
        "name": "Zentrale Poststelle",
        "kind": "central",
        "owning_group_id": None,
        "enabled": True,
        # Since P103-S1: the protocol, and a Graph mailbox's address as sender.
        "inbound_protocol": "pop3",
        "sender_address": None,
    }
    # Keine Zugangsdaten in der Antwort - since P88-S4a they live encrypted
    # in the mailbox table and never appear in any GET response.
    assert "pop3_password" not in mailbox
    assert "pop3_username" not in mailbox


async def test_list_inbound_filters_by_mailbox_id(client, session):
    await _ingest(session, uid="uid-mailbox-filter", subject="Fuer das Standard-Postfach")

    matching = client.get(
        "/inbound", params={"mailbox_id": "central"}, headers=ADMIN_HEADERS
    ).json()
    other = client.get(
        "/inbound", params={"mailbox_id": "does-not-exist"}, headers=ADMIN_HEADERS
    ).json()

    assert any(m["subject"] == "Fuer das Standard-Postfach" for m in matching)
    assert not any(m["subject"] == "Fuer das Standard-Postfach" for m in other)


# --- Weiterleitung zwischen Postfächern / "Postbuch"-Grundlage (14.2,
# Post-Roadmap Phase 31 Session 12b) ----------------------------------------


def _ensure_department_group(name: str, *, member_principal_id: str) -> str:
    """Department RBAC (P32-S3, ADR 0132) - `MailboxConfig.owning_group_id`
    is a real `permission-service` `Group.id`, a server-generated UUID
    (`permission_service.repository.create_group`), not a caller-chosen
    string - `add_group_member` 404s on a group id that was never created
    via `POST /groups` (`repository.py`'s `session.get(Group, group_id)`
    check). Finds-or-creates the group by NAME (idempotent across test
    runs against the same dev DB, same principle as this file's own
    `_grant_config_admin_permission` in conftest.py), grants
    `member_principal_id` membership, and returns the real id to use as a
    `MailboxConfig.owning_group_id`."""
    admin_headers = {"X-DMS-Principal": ROLE_ADMIN_PRINCIPAL_ID}
    with httpx.Client(base_url=PERMISSION_SERVICE_URL, timeout=10.0) as client:
        groups = client.get("/groups").json()
        group = next((g for g in groups if g["name"] == name), None)
        if group is None:
            response = client.post("/groups", json={"name": name}, headers=admin_headers)
            response.raise_for_status()
            group = response.json()
        members = client.get(f"/groups/{group['id']}/members").json()
        if not any(m["principal_id"] == member_principal_id for m in members):
            response = client.post(
                f"/groups/{group['id']}/members",
                json={"principal_id": member_principal_id},
                headers=admin_headers,
            )
            response.raise_for_status()
        return group["id"]


async def add_mailbox(**fields) -> None:
    """Writes a mailbox row directly (P88-S4a) - the tests' replacement for
    monkeypatching `settings.mailboxes`, which the runtime no longer reads."""
    from mail_connector import crypto, mailboxes

    values = {
        "kind": "departmental",
        "owning_group_id": None,
        "inbound_protocol": "pop3",
        "host": "irrelevant",
        "port": 995,
        "username": "irrelevant",
        "use_tls": True,
        "imap_mailbox": "INBOX",
        "enabled": True,
        **fields,
    }
    key = crypto.load_key(os.environ["DMS_MAILBOX_CREDENTIALS_KEY"])
    eng = build_engine(os.environ["DMS_POSTGRES_DSN"])
    async with make_session_factory(eng)() as session:
        await mailboxes.save(
            session, values, password="irrelevant", key=key, actor="tests", create=True
        )
        await session.commit()
    await eng.dispose()


@pytest.fixture
async def with_finanzen_mailbox(client):
    """Fuegt fuer die Dauer eines Tests ein zweites, konfiguriertes Postfach
    hinzu (Settings sind sonst nur mit dem Standard-Postfach "central"
    bestueckt) - echte Weiterleitung zwischen zwei Postfaechern ist ohne
    ein zweites konfiguriertes Ziel nicht sinnvoll testbar. Since P32-S3
    (ADR 0132), `owning_group_id` is enforced (department RBAC) - ADMIN_
    HEADERS' principal is granted real membership so pre-existing routing-
    mechanics tests keep passing under the new gate instead of bypassing
    it via a bogus, unenforced group id."""
    group_id = _ensure_department_group(
        "mail-connector-test-finanzen", member_principal_id=ADMIN_HEADERS["X-DMS-Principal"]
    )
    # Depends on `client`: the app's start adopts "central" into the empty
    # table first.
    await add_mailbox(id="finanzen", name="Poststelle Finanzen", owning_group_id=group_id)


def test_route_message_requires_principal(client):
    response = client.post("/inbound/does-not-exist/route", json={"target_mailbox_id": "finanzen"})
    assert response.status_code == 401


def test_route_unknown_message_returns_404(client, with_finanzen_mailbox):
    response = client.post(
        "/inbound/does-not-exist/route",
        json={"target_mailbox_id": "finanzen"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 404


async def test_route_message_to_unconfigured_mailbox_returns_422(client, session):
    await _ingest(session, uid="uid-route-1", subject="Weiterleitung Ziel unbekannt")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Weiterleitung Ziel unbekannt"
    ]

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "does-not-exist"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 422


async def test_route_message_to_same_mailbox_returns_422(client, session, with_finanzen_mailbox):
    await _ingest(session, uid="uid-route-2", subject="Weiterleitung dasselbe Postfach")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Weiterleitung dasselbe Postfach"
    ]

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "central"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 422


async def test_route_message_updates_mailbox_and_records_history(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-route-3", subject="Weiterleitung Erfolg")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Weiterleitung Erfolg"
    ]
    assert message["mailbox_id"] == "central"
    assert message["routing_log"] == []

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "finanzen", "reason": "Fachbezug Finanzen"},
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["mailbox_id"] == "finanzen"
    [entry] = body["routing_log"]
    assert entry["from_mailbox_id"] == "central"
    assert entry["to_mailbox_id"] == "finanzen"
    assert entry["routed_by"] == "poststelle-1"
    assert entry["reason"] == "Fachbezug Finanzen"

    # Erscheint jetzt beim Ziel-Postfach, nicht mehr beim Ursprungs-Postfach.
    finanzen = client.get(
        "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
    ).json()
    central = client.get("/inbound", params={"mailbox_id": "central"}, headers=ADMIN_HEADERS).json()
    assert any(m["id"] == message["id"] for m in finanzen)
    assert not any(m["id"] == message["id"] for m in central)


async def test_route_already_confirmed_message_returns_409(client, session, with_finanzen_mailbox):
    document_id, kennzeichen = _real_document_with_kennzeichen()
    await _ingest(session, uid="uid-route-4", subject=f"Az: {kennzeichen}")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["match_value"] == kennzeichen
    ]
    client.post(
        f"/inbound/{message['id']}/confirm-match",
        json={"title": "Erledigt"},
        headers=ADMIN_HEADERS,
    )

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "finanzen"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 409


async def test_route_message_to_mailbox_with_colliding_source_uid_returns_409(
    client, session, with_finanzen_mailbox
):
    """Found live during P31-S12b verification (see `DuplicateInTargetMailboxError`
    in `repository.py`): two mailboxes independently polling the same physical
    mail account can each ingest their own copy of a message sharing the same
    backend-native UID - routing must surface a clean 409, not a raw 500 from
    the composite unique constraint. The "finanzen" duplicate is created
    directly via `repository.create_inbound_message` (bypassing the virus-scan/
    event-publish pipeline `_ingest` goes through) - only the "central" message
    actually being routed needs the full pipeline, since it's the one fetched
    and posted to through `client` below."""
    await _ingest(
        session, uid="uid-route-collision", subject="Zentrale Kopie", mailbox_id="central"
    )
    await repository.create_inbound_message(
        session,
        mailbox_id="finanzen",
        source_uid="uid-route-collision",
        from_address="buerger@example.com",
        subject="Finanzen Kopie",
        body_text="Hallo",
        received_at=datetime.now(UTC),
        match_type=None,
        match_value=None,
        proposed_target_type=None,
        proposed_target_id=None,
        match_candidates=[],
    )
    await session.commit()
    central_messages = client.get(
        "/inbound", params={"mailbox_id": "central"}, headers=ADMIN_HEADERS
    ).json()
    [message] = [m for m in central_messages if m["subject"] == "Zentrale Kopie"]

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "finanzen"},
        headers=ADMIN_HEADERS,
    )

    assert response.status_code == 409
    unchanged = client.get(f"/inbound/{message['id']}", headers=ADMIN_HEADERS).json()
    assert unchanged["mailbox_id"] == "central"
    assert unchanged["routing_log"] == []


# --- Durchsuchbares "Postbuch"-Register (14.2, Post-Roadmap Phase 31 Session
# 12c) - ueber alle Nachrichten hinweg, im Unterschied zum je-Nachricht
# eingebetteten `routing_log` aus P31-S12b -------------------------------


def test_search_routing_log_requires_principal(client):
    response = client.get("/routing-log")
    assert response.status_code == 401


async def test_search_routing_log_returns_hop_with_message_context(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-postbuch-1", subject="Postbuch Testeintrag")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Postbuch Testeintrag"
    ]
    client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "finanzen", "reason": "Fachbezug"},
        headers=ADMIN_HEADERS,
    )

    response = client.get("/routing-log", headers=ADMIN_HEADERS)

    assert response.status_code == 200
    [entry] = [e for e in response.json() if e["message_id"] == message["id"]]
    assert entry["from_mailbox_id"] == "central"
    assert entry["to_mailbox_id"] == "finanzen"
    assert entry["routed_by"] == "poststelle-1"
    assert entry["reason"] == "Fachbezug"
    assert entry["message_subject"] == "Postbuch Testeintrag"
    assert entry["message_current_mailbox_id"] == "finanzen"
    assert entry["message_status"] == "unassigned"


async def test_search_routing_log_filters_by_mailbox_id_and_q(
    client, session, with_finanzen_mailbox
):
    """Seeds both messages directly via `repository.create_inbound_message`
    (bypassing the virus-scan/event-publish `_ingest` pipeline, same reason
    as `test_route_message_to_mailbox_with_colliding_source_uid_returns_409`
    - this test's own subject is `GET /routing-log`'s filtering, not
    ingestion, and two back-to-back `_ingest` calls would double this test's
    exposure to the pre-existing event-loop flakiness documented elsewhere
    in this file)."""
    alpha = await repository.create_inbound_message(
        session,
        mailbox_id="central",
        source_uid="uid-postbuch-2",
        from_address="buerger@example.com",
        subject="Postbuch Filtertest Alpha",
        body_text="Hallo",
        received_at=datetime.now(UTC),
        match_type=None,
        match_value=None,
        proposed_target_type=None,
        proposed_target_id=None,
        match_candidates=[],
    )
    beta = await repository.create_inbound_message(
        session,
        mailbox_id="central",
        source_uid="uid-postbuch-3",
        from_address="buerger@example.com",
        subject="Postbuch Filtertest Beta",
        body_text="Hallo",
        received_at=datetime.now(UTC),
        match_type=None,
        match_value=None,
        proposed_target_type=None,
        proposed_target_id=None,
        match_candidates=[],
    )
    await session.commit()
    client.post(
        f"/inbound/{alpha.id}/route",
        json={"target_mailbox_id": "finanzen"},
        headers=ADMIN_HEADERS,
    )
    client.post(
        f"/inbound/{beta.id}/route",
        json={"target_mailbox_id": "finanzen"},
        headers=ADMIN_HEADERS,
    )

    by_q = client.get("/routing-log", params={"q": "Alpha"}, headers=ADMIN_HEADERS).json()
    by_mailbox = client.get(
        "/routing-log", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
    ).json()
    by_unrelated_mailbox = client.get(
        "/routing-log", params={"mailbox_id": "does-not-exist"}, headers=ADMIN_HEADERS
    ).json()

    assert [e["message_id"] for e in by_q] == [alpha.id]
    assert {e["message_id"] for e in by_mailbox} >= {alpha.id, beta.id}
    assert by_unrelated_mailbox == []


# --- Abteilungs-RBAC ueber `owning_group_id` (P32-S3, ADR 0132) ------------


async def test_list_inbound_with_mailbox_id_filter_requires_department_membership(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-1", subject="RBAC Filter", mailbox_id="finanzen")

    response = client.get("/inbound", params={"mailbox_id": "finanzen"}, headers=OTHER_DEPT_HEADERS)

    assert response.status_code == 403


async def test_list_inbound_with_mailbox_id_filter_allows_department_member(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-2", subject="RBAC Filter Erfolg", mailbox_id="finanzen")

    response = client.get("/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS)

    assert response.status_code == 200
    assert any(m["subject"] == "RBAC Filter Erfolg" for m in response.json())


async def test_list_inbound_without_filter_excludes_inaccessible_departmental_mailbox(
    client, session, with_finanzen_mailbox
):
    """Seeds both messages directly via `repository.create_inbound_message`
    (bypassing the virus-scan/event-publish `_ingest` pipeline, same reason
    as `test_route_message_to_mailbox_with_colliding_source_uid_returns_409`
    - two back-to-back real `_ingest` calls in one test proved flaky under
    this environment's concurrent poll-loop/NATS load, this test's own
    subject is `GET /inbound`'s unfiltered scoping, not ingestion)."""
    for uid, subject, mailbox_id in (
        ("uid-rbac-3", "RBAC Central Sichtbar", "central"),
        ("uid-rbac-4", "RBAC Finanzen Unsichtbar", "finanzen"),
    ):
        await repository.create_inbound_message(
            session,
            mailbox_id=mailbox_id,
            source_uid=uid,
            from_address="buerger@example.com",
            subject=subject,
            body_text="Hallo",
            received_at=datetime.now(UTC),
            match_type=None,
            match_value=None,
            proposed_target_type=None,
            proposed_target_id=None,
            match_candidates=[],
        )
    await session.commit()

    subjects = {m["subject"] for m in client.get("/inbound", headers=OTHER_DEPT_HEADERS).json()}

    assert "RBAC Central Sichtbar" in subjects
    assert "RBAC Finanzen Unsichtbar" not in subjects


async def test_get_inbound_message_from_inaccessible_departmental_mailbox_returns_403(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-5", subject="RBAC Einzelabruf", mailbox_id="finanzen")
    [message] = [
        m
        for m in client.get(
            "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
        ).json()
        if m["subject"] == "RBAC Einzelabruf"
    ]

    response = client.get(f"/inbound/{message['id']}", headers=OTHER_DEPT_HEADERS)

    assert response.status_code == 403


async def test_route_message_requires_access_to_source_mailbox(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-6", subject="RBAC Route Quelle", mailbox_id="finanzen")
    [message] = [
        m
        for m in client.get(
            "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
        ).json()
        if m["subject"] == "RBAC Route Quelle"
    ]

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "central"},
        headers=OTHER_DEPT_HEADERS,
    )

    assert response.status_code == 403


async def test_route_message_to_departmental_target_needs_no_target_membership(
    client, session, with_finanzen_mailbox
):
    """Source-only enforcement (`_require_mailbox_access` is checked against
    `message.mailbox_id`, never `payload.target_mailbox_id`) - central
    intake staff must be able to route to a department without being a
    member of it, see `route_message`'s own docstring."""
    await _ingest(session, uid="uid-rbac-7", subject="RBAC Route Ziel", mailbox_id="central")
    [message] = [
        m
        for m in client.get("/inbound", headers=OTHER_DEPT_HEADERS).json()
        if m["subject"] == "RBAC Route Ziel"
    ]

    response = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "finanzen"},
        headers=OTHER_DEPT_HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["mailbox_id"] == "finanzen"


async def test_confirm_match_on_inaccessible_departmental_mailbox_returns_403(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-8", subject="RBAC Confirm", mailbox_id="finanzen")
    [message] = [
        m
        for m in client.get(
            "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
        ).json()
        if m["subject"] == "RBAC Confirm"
    ]

    response = client.post(
        f"/inbound/{message['id']}/confirm-match",
        json={"title": "Irrelevant"},
        headers=OTHER_DEPT_HEADERS,
    )

    assert response.status_code == 403


async def test_assign_manually_on_inaccessible_departmental_mailbox_returns_403(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-9", subject="RBAC Assign", mailbox_id="finanzen")
    [message] = [
        m
        for m in client.get(
            "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
        ).json()
        if m["subject"] == "RBAC Assign"
    ]

    response = client.post(
        f"/inbound/{message['id']}/assign",
        json={"title": "Irrelevant", "folder_id": "irrelevant"},
        headers=OTHER_DEPT_HEADERS,
    )

    assert response.status_code == 403


async def test_reject_message_on_inaccessible_departmental_mailbox_returns_403(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-10", subject="RBAC Reject", mailbox_id="finanzen")
    [message] = [
        m
        for m in client.get(
            "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
        ).json()
        if m["subject"] == "RBAC Reject"
    ]

    response = client.post(f"/inbound/{message['id']}/reject", json={}, headers=OTHER_DEPT_HEADERS)

    assert response.status_code == 403


async def test_search_routing_log_with_mailbox_id_filter_requires_department_membership(
    client, session, with_finanzen_mailbox
):
    await _ingest(session, uid="uid-rbac-11", subject="RBAC Postbuch", mailbox_id="central")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "RBAC Postbuch"
    ]
    client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "finanzen"},
        headers=ADMIN_HEADERS,
    )

    response = client.get(
        "/routing-log", params={"mailbox_id": "finanzen"}, headers=OTHER_DEPT_HEADERS
    )

    assert response.status_code == 403


async def test_search_routing_log_without_filter_excludes_hops_between_inaccessible_mailboxes(
    client, session, monkeypatch, with_finanzen_mailbox
):
    """`search_routing_log`'s either-side match means a hop touching
    "central" is visible to anyone (central is always accessible) - to
    prove the exclusion itself, this hop must touch NO mailbox the caller
    (OTHER_DEPT_HEADERS) can access on either side, so a second
    departmental mailbox ("personal") is added, and ADMIN_HEADERS (a
    "finanzen" member, so allowed to act on the source) routes a message
    from "finanzen" straight to "personal" - neither end is "central",
    and OTHER_DEPT_HEADERS belongs to neither department."""
    personal_group_id = _ensure_department_group(
        "mail-connector-test-personal", member_principal_id="mail-connector-test-personal-owner"
    )
    await add_mailbox(id="personal", name="Poststelle Personal", owning_group_id=personal_group_id)
    await _ingest(
        session, uid="uid-rbac-12", subject="RBAC Postbuch Ungefiltert", mailbox_id="finanzen"
    )
    [message] = [
        m
        for m in client.get(
            "/inbound", params={"mailbox_id": "finanzen"}, headers=ADMIN_HEADERS
        ).json()
        if m["subject"] == "RBAC Postbuch Ungefiltert"
    ]
    routed = client.post(
        f"/inbound/{message['id']}/route",
        json={"target_mailbox_id": "personal"},
        headers=ADMIN_HEADERS,
    )
    assert routed.status_code == 200

    entries = client.get("/routing-log", headers=OTHER_DEPT_HEADERS).json()

    assert not any(e["message_id"] == message["id"] for e in entries)


async def test_structure_refusal_keeps_filed_attachments_and_names_the_refused_one(
    client, session, monkeypatch
):
    """P91-S2a (ADR 0255): document-service refuses the second part. The
    body text stays filed, the refused attachment is named, and a retry
    with another folder only files what is left."""
    from mail_connector.document_client import StructureRefusedError

    await _ingest(session, uid="uid-structure", subject="Mit Anhang", attachment=b"%PDF-1.4 Anlage")
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Mit Anhang"
    ]
    documents = client.app.state.documents
    real_create = documents.create_document
    calls: list[str | None] = []

    async def create_or_refuse(**kwargs):
        calls.append(kwargs["folder_id"])
        if len(calls) == 2:
            raise StructureRefusedError(["Unter „Team“ sind keine Dokumente erlaubt"])
        return await real_create(**kwargs)

    monkeypatch.setattr(documents, "create_document", create_or_refuse)
    refused = client.post(
        f"/inbound/{message['id']}/assign",
        json={"title": "Eingang", "folder_id": "root"},
        headers=ADMIN_HEADERS,
    )
    assert refused.status_code == 422
    [error] = refused.json()["detail"]["errors"]
    assert error.startswith("Anhang „") and "keine Dokumente erlaubt" in error

    stored = client.get(f"/inbound/{message['id']}", headers=ADMIN_HEADERS).json()
    filed = [a for a in stored["attachments"] if a["resulting_document_id"]]
    assert len(filed) == 1  # the body text

    retried = client.post(
        f"/inbound/{message['id']}/assign",
        json={"title": "Eingang", "folder_id": "root"},
        headers=ADMIN_HEADERS,
    )
    assert retried.status_code == 200, retried.text
    assert len(calls) == 3  # only the refused attachment was sent again


async def test_assign_files_a_detached_signature_as_derived_from_its_file(client, session):
    """P92-S4 (ADR 0248): `bescheid.txt` + `bescheid.txt.p7s` in one message -
    the `.p7s` is filed after its file, as a detached signature of it, so
    signature-service validates the pair."""
    msg = email.message.EmailMessage()
    msg["From"] = "behoerde@example.com"
    msg["To"] = "posteingang@dms.local"
    msg["Subject"] = "Signierter Bescheid"
    msg.set_content("Anbei der Bescheid.")
    # The .p7s first: pairing must not depend on attachment order.
    msg.add_attachment(
        b"0\x80signatur",
        maintype="application",
        subtype="pkcs7-signature",
        filename="bescheid.txt.p7s",
    )
    msg.add_attachment(
        b"Bescheid-Inhalt", maintype="text", subtype="plain", filename="bescheid.txt"
    )
    await _ingest_message(
        session, "central", RawIncomingMessage(uid="uid-p7s", raw_bytes=bytes(msg))
    )
    await session.commit()
    [message] = [
        m
        for m in client.get("/inbound", headers=ADMIN_HEADERS).json()
        if m["subject"] == "Signierter Bescheid"
    ]

    response = client.post(
        f"/inbound/{message['id']}/assign",
        json={"title": "Signierter Bescheid", "folder_id": "root"},
        headers=ADMIN_HEADERS,
    )
    assert response.status_code == 200, response.text

    detail = client.get("/inbound", headers=ADMIN_HEADERS).json()
    [message] = [m for m in detail if m["id"] == message["id"]]
    ids = {a["filename"]: a["resulting_document_id"] for a in message["attachments"]}
    async with httpx.AsyncClient() as http:
        signature = (
            await http.get(
                f"{DOCUMENT_SERVICE_URL}/documents/{ids['bescheid.txt.p7s']}",
                headers={"X-DMS-Principal": "mail-connector"},
            )
        ).json()
    assert signature["derivation_type"] == "signature"
    assert signature["derived_from_document_id"] == ids["bescheid.txt"]
    assert signature["derived_from_version_number"] == 1


# --- Paging (P95-S1c) --------------------------------------------------------


def _flat_values(parameters) -> set[str]:
    if isinstance(parameters, dict):
        parameters = parameters.values()
    values: set[str] = set()
    for value in parameters or ():
        if isinstance(value, (list, tuple, set, dict)):
            values |= _flat_values(value)
        else:
            values.add(str(value))
    return values


def _count_statements(
    client, path: str, params: dict, marks: set[str] | None = None
) -> tuple[list[dict], int]:
    from sqlalchemy import event

    statements = []

    def on_execute(conn, cursor, statement, parameters, *_args):
        # Only the listing's own reads: the mailbox poll loop and the event
        # consumers run on the same engine and can slip a statement into the
        # window (P95-S2c, P99-S2). With `marks`, a statement counts only if
        # its parameters name this test's mailbox or messages.
        if not any(
            t in statement for t in ("inbound_message", "inbound_attachment", "routing_log")
        ):
            return
        if marks is not None and not (_flat_values(parameters) & marks):
            return
        statements.append(" ".join(statement.split())[:160])

    sync_engine = app.state.engine.sync_engine
    event.listen(sync_engine, "before_cursor_execute", on_execute)
    try:
        response = client.get(path, params=params, headers=ADMIN_HEADERS)
    finally:
        event.remove(sync_engine, "before_cursor_execute", on_execute)
    assert response.status_code == 200, response.text
    _count_statements.last = statements
    return response.json(), len(statements)


async def test_inbound_pages_are_disjoint_and_cost_the_same(client, session, monkeypatch):
    # No POP3 polling during the count (P99-S2): the poll loop writes to the
    # same tables on the same engine, and one of its statements in the window
    # made a page cost 4 instead of 3 in the P99 phase-close run.
    from mail_connector import main as main_module

    async def no_poll(_session_factory) -> None:
        return None

    monkeypatch.setattr(main_module, "_poll_tick", no_poll)
    tag = uuid.uuid4().hex[:6]
    # A mailbox of its own (P98-S3): the test app's POP3 poll keeps adding
    # real mails to "central", and one arriving between the pages and the
    # full read shifted every index (seen in the P98 phase-close run).
    mailbox = f"page-test-{tag}"
    for n in range(7):
        await _ingest(
            session, uid=f"uid-page-{tag}-{n}", subject=f"Seite {tag} {n}", mailbox_id=mailbox
        )
    from mail_connector.models import InboundMessage
    from sqlalchemy import select as _select

    ids = (
        (
            await session.execute(
                _select(InboundMessage.id).where(InboundMessage.mailbox_id == mailbox)
            )
        )
        .scalars()
        .all()
    )
    marks = {mailbox, *map(str, ids)}
    seen: list[str] = []
    counts = []
    texts: list[list[str]] = []
    for offset in (0, 3, 6):
        page, statements = _count_statements(
            client, "/inbound", {"limit": 3, "offset": offset, "mailbox_id": mailbox}, marks
        )
        seen += [m["id"] for m in page]
        counts.append(statements)
        texts.append(list(_count_statements.last))
    everything, all_statements = _count_statements(
        client, "/inbound", {"limit": 500, "mailbox_id": mailbox}, marks
    )
    assert len(everything) == 7
    assert seen == [m["id"] for m in everything]
    assert len(set(seen)) == len(seen)
    # Attachments and routing log come with the page in one query each, so
    # a page of 3 costs as many statements as the whole inbox.
    assert counts[0] == counts[1] == all_statements, (texts, _count_statements.last)


def test_page_limits_are_bounded(client):
    for path in ("/inbound", "/outbound", "/routing-log"):
        assert client.get(path, params={"limit": 501}, headers=ADMIN_HEADERS).status_code == 422
        assert client.get(path, params={"offset": -1}, headers=ADMIN_HEADERS).status_code == 422
        response = client.get(path, params={"limit": 1}, headers=ADMIN_HEADERS)
        assert response.status_code == 200 and len(response.json()) <= 1
