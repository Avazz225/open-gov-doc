#!/usr/bin/env python3
"""Isolation suite for two tenants on the development platform (P105-S51,
ADR 0288 Decision 6): tenant A reaches none of tenant B's data through any
channel, and the other way round.

    .venv/bin/python scripts/platform/isolation-check.py \\
        infra/platform/tenants/t2.env infra/platform/tenants/t3.env \\
        --report docs/security/isolation-t2-t3.json

Both tenants must be running (scripts/platform/tenant-up.sh). For each
direction it creates a probe person, a Fachverfahren client and a document
in the target tenant, then tries every channel with the other tenant's
credentials, each with a positive control where one makes sense (the same
call with the target's own credentials works):

- REST through the gateway: technical-account (local) token, person token
  and machine-client token of A at B's gateway; B's document and folder ids
  at A's gateway; A's search for B's document;
- CMIS, WebDAV and OData (HTTP Basic) with A's credentials at B;
- events: a subscription with A's NATS credentials sees none of B's events;
- storage: A's S3 key can neither list nor read B's bucket;
- database: A's service role can't connect to B's database;
- identity: A's admin sees none of B's people; A's Keycloak service account
  against B's people (shared realm: a known limitation, reported as a note)
  or B's own Keycloak;
- platform endpoints: A's platform key at B's share-notice and identity
  routes; A's tokens at fleet-management.

Webhooks ride on the tenant's own events and its own integration API (both
covered above); the federation hub runs once per platform and isn't part of
a tenant on the development platform - both are named in the report.

Platform passwords (`KEYCLOAK_ADMIN_PASSWORD` of infra/.env) aren't needed:
everything runs with the tenants' own credentials from their env files.
Probe people and clients are removed at the end (`--keep` keeps them).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import asyncpg
import boto3
import httpx
import nats
from botocore.config import Config
from botocore.exceptions import ClientError

# Generous by default: a freshly started tenant answers slowly at first.
http = httpx.Client(timeout=30.0)
FLEET = "http://localhost:8031"
PASSWORD = "Iso-Probe-12345"


@dataclass
class Tenant:
    env: dict[str, str]
    id: str = ""
    gateway: str = ""
    person: dict = field(default_factory=dict)
    machine: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)

    def port(self, name: str) -> int:
        return int(self.env[name])

    @property
    def dedicated(self) -> bool:
        return self.env.get("KEYCLOAK_DEDICATED") == "true"


@dataclass
class Result:
    channel: str
    direction: str
    check: str
    outcome: str  # pass | fail | note
    detail: str = ""


results: list[Result] = []


def record(channel: str, direction: str, check: str, ok: bool | None, detail: str = "") -> None:
    outcome = "note" if ok is None else ("pass" if ok else "fail")
    results.append(Result(channel, direction, check, outcome, str(detail)[:300]))
    mark = {"pass": "ok  ", "fail": "FAIL", "note": "note"}[outcome]
    print(f"{mark} [{channel}] {direction}: {check}" + (f" ({detail})" if detail else ""))


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def refused(status: int) -> bool:
    return status in (401, 403)


# --- setup -------------------------------------------------------------------


def admin_headers(t: Tenant) -> dict:
    r = http.post(
        f"{t.gateway}/api/auth-service/login",
        json={"username": "users-admin", "password": "users-admin"},
    )
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def bearer(t: Tenant, username: str, password: str) -> dict:
    r = http.post(
        f"{t.gateway}/api/auth-service/login", json={"username": username, "password": password}
    )
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def setup(t: Tenant) -> None:
    h = admin_headers(t)
    username = f"iso-{t.id}"
    for user in http.get(f"{t.gateway}/api/auth-service/users", headers=h).json():
        if user["username"] == username:
            http.delete(f"{t.gateway}/api/auth-service/users/{user['id']}", headers=h)
    r = http.post(
        f"{t.gateway}/api/auth-service/users",
        headers=h,
        json={
            "username": username,
            "email": f"{username}@example.test",
            "first_name": "Iso",
            "last_name": t.id,
            "password": PASSWORD,
        },
    )
    r.raise_for_status()
    t.person = {"id": r.json()["id"], "username": username}
    # A probe client left over from an aborted run goes first.
    http.delete(f"{t.gateway}/api/auth-service/integration-clients/fv-iso-{t.id}", headers=h)
    r = http.post(
        f"{t.gateway}/api/auth-service/integration-clients",
        headers=h,
        json={"name": f"Isolation {t.id}", "client_id": f"fv-iso-{t.id}"},
    )
    r.raise_for_status()
    t.machine = {"id": r.json()["client"]["client_id"], "secret": r.json()["client_secret"]}
    person = bearer(t, username, PASSWORD)
    token = f"isotoken{secrets.token_hex(6)}"
    # A freshly started tenant may still be registering its services.
    for _ in range(30):
        created = http.post(
            f"{t.gateway}/api/folder-service/folders", headers=person, json={"name": f"Iso {token}"}
        )
        if created.status_code == 201:
            break
        time.sleep(2)
    created.raise_for_status()
    folder = created.json()
    for _ in range(60):
        if http.get(
            f"{t.gateway}/api/folder-service/folders/{folder['id']}", headers=person
        ).is_success:
            break
        time.sleep(1)
    doc = http.post(
        f"{t.gateway}/api/document-service/documents",
        headers=person,
        data={"title": f"Bescheid {token}", "folder_id": folder["id"]},
        files={"file": ("bescheid.txt", f"Inhalt {token}".encode(), "text/plain")},
        timeout=120,  # the first upload into a fresh tenant takes a while
    )
    doc.raise_for_status()
    t.data = {"token": token, "folder": folder["id"], "document": doc.json()["id"]}


def teardown(t: Tenant) -> None:
    h = admin_headers(t)
    if t.person:
        http.delete(f"{t.gateway}/api/auth-service/users/{t.person['id']}", headers=h)
    if t.machine:
        http.delete(
            f"{t.gateway}/api/auth-service/integration-clients/{t.machine['id']}", headers=h
        )


# --- channels ------------------------------------------------------------------


def check_rest(a: Tenant, b: Tenant, d: str) -> None:
    a_admin = admin_headers(a)
    r = http.get(f"{b.gateway}/api/document-service/documents", headers=a_admin)
    record(
        "REST",
        d,
        "A's technical account token at B's gateway",
        refused(r.status_code),
        r.status_code,
    )
    a_person = bearer(a, a.person["username"], PASSWORD)
    r = http.get(
        f"{b.gateway}/api/document-service/documents/{b.data['document']}", headers=a_person
    )
    record("REST", d, "A's person token at B's gateway", refused(r.status_code), r.status_code)
    login = http.post(
        f"{b.gateway}/api/auth-service/login",
        json={"username": a.person["username"], "password": PASSWORD},
    )
    record("REST", d, "A's person signs in at B", login.status_code == 401, login.status_code)
    machine = http.post(
        f"{a.gateway}/api/auth-service/login",
        json={"username": a.machine["id"], "password": a.machine["secret"]},
    )
    if machine.is_success:
        h = {"Authorization": f"Bearer {machine.json()['access_token']}"}
        r = http.get(f"{b.gateway}/api/document-service/documents", headers=h)
        record(
            "REST",
            d,
            "A's machine-client token at B's gateway",
            refused(r.status_code),
            r.status_code,
        )
    else:
        record(
            "REST",
            d,
            "A's machine-client token at B's gateway",
            False,
            f"no token: {machine.status_code}",
        )
    r = http.get(
        f"{a.gateway}/api/document-service/documents/{b.data['document']}", headers=a_person
    )
    record("REST", d, "B's document id at A's gateway", r.status_code in (403, 404), r.status_code)
    r = http.get(f"{a.gateway}/api/folder-service/folders/{b.data['folder']}", headers=a_person)
    record("REST", d, "B's folder id at A's gateway", r.status_code in (403, 404), r.status_code)


def check_search(a: Tenant, b: Tenant, d: str) -> None:
    b_person = bearer(b, b.person["username"], PASSWORD)
    found = False
    for _ in range(60):
        r = http.get(
            f"{b.gateway}/api/search-service/search",
            headers=b_person,
            params={"q": b.data["token"]},
        )
        if b.data["document"] in r.text:
            found = True
            break
        time.sleep(2)
    record("Suche", d, "control: B finds its own document", found)
    a_person = bearer(a, a.person["username"], PASSWORD)
    r = http.get(
        f"{a.gateway}/api/search-service/search", headers=a_person, params={"q": b.data["token"]}
    )
    record(
        "Suche",
        d,
        "A's search doesn't find B's document",
        r.is_success and b.data["document"] not in r.text,
        r.status_code,
    )


def check_connectors(a: Tenant, b: Tenant, d: str) -> None:
    a_basic = (a.person["username"], PASSWORD)
    b_basic = (b.person["username"], PASSWORD)
    cmis = f"http://localhost:{b.port('CMIS_CONNECTOR_PORT')}/browser"
    r = http.get(cmis, auth=b_basic)
    record("CMIS", d, "control: B's person at B's CMIS", r.is_success, r.status_code)
    r = http.get(cmis, auth=a_basic)
    record("CMIS", d, "A's person at B's CMIS", refused(r.status_code), r.status_code)
    dav = f"http://localhost:{b.port('WEBDAV_CONNECTOR_PORT')}/webdav/"
    r = http.request("PROPFIND", dav, auth=b_basic, headers={"Depth": "1"})
    record("WebDAV", d, "control: B's person at B's WebDAV", r.status_code == 207, r.status_code)
    r = http.request("PROPFIND", dav, auth=a_basic, headers={"Depth": "1"})
    record("WebDAV", d, "A's person at B's WebDAV", refused(r.status_code), r.status_code)
    odata = f"{b.gateway}/api/integration-service/odata"
    r = http.get(odata, auth=(b.machine["id"], b.machine["secret"]))
    record("OData", d, "control: B's machine client at B's OData", r.is_success, r.status_code)
    r = http.get(odata, auth=(a.machine["id"], a.machine["secret"]))
    record("OData", d, "A's machine client at B's OData", refused(r.status_code), r.status_code)


def _nats_url(t: Tenant) -> str:
    url = urlparse(t.env["NATS_URL"])
    return f"nats://{url.username}:{url.password}@localhost:4222"


async def _watch(url: str, seconds: float, trigger) -> list[bytes]:
    nc = await nats.connect(url, connect_timeout=5)
    seen: list[bytes] = []

    async def collect(msg):
        seen.append(msg.data)

    await nc.subscribe(">", cb=collect)
    await asyncio.sleep(0.5)
    await asyncio.to_thread(trigger)
    await asyncio.sleep(seconds)
    await nc.drain()
    return seen


def check_events(a: Tenant, b: Tenant, d: str) -> None:
    """A new folder in B; its id must reach B's account and not A's."""
    b_person = bearer(b, b.person["username"], PASSWORD)
    created: list[str] = []

    def touch_b() -> None:
        r = http.post(
            f"{b.gateway}/api/folder-service/folders",
            headers=b_person,
            json={"name": f"isoevent{secrets.token_hex(4)}"},
        )
        r.raise_for_status()
        created.append(r.json()["id"])

    async def both():
        return await asyncio.gather(
            _watch(_nats_url(a), 4, lambda: None), _watch(_nats_url(b), 4, touch_b)
        )

    try:
        seen_a, seen_b = asyncio.run(both())
    except Exception as exc:  # noqa: BLE001 - reported as a failure
        record("Ereignisse", d, "NATS subscriptions", False, exc)
        return
    marker = created[0].encode() if created else b"-"
    record(
        "Ereignisse", d, "control: B's account sees B's event",
        any(marker in m for m in seen_b), f"{len(seen_b)} messages",
    )  # fmt: skip
    record(
        "Ereignisse", d, "A's account sees none of B's events",
        not any(marker in m for m in seen_a), f"{len(seen_a)} own messages",
    )  # fmt: skip


def _s3(t: Tenant):
    return boto3.client(
        "s3",
        endpoint_url="http://localhost:9000",
        aws_access_key_id=t.env["S3_ACCESS_KEY"],
        aws_secret_access_key=t.env["S3_SECRET_KEY"],
        region_name="us-east-1",
        config=Config(signature_version="s3v4", retries={"max_attempts": 1}),
    )


def check_storage(a: Tenant, b: Tenant, d: str) -> None:
    bucket = b.env["S3_BUCKET"]
    key = None
    for _ in range(30):  # storage-service writes asynchronously (primary_async)
        listed = _s3(b).list_objects_v2(Bucket=bucket, MaxKeys=5).get("Contents", [])
        if listed:
            key = listed[0]["Key"]
            break
        time.sleep(2)
    record("Speicher", d, "control: B's key lists B's bucket", key is not None, key or "empty")
    try:
        _s3(a).list_objects_v2(Bucket=bucket, MaxKeys=5)
        record("Speicher", d, "A's key can't list B's bucket", False, "listed")
    except ClientError as exc:
        record("Speicher", d, "A's key can't list B's bucket", True, exc.response["Error"]["Code"])
    if key:
        try:
            _s3(a).get_object(Bucket=bucket, Key=key)
            record("Speicher", d, "A's key can't read B's object", False, "read")
        except ClientError as exc:
            record(
                "Speicher", d, "A's key can't read B's object", True, exc.response["Error"]["Code"]
            )


async def _connect(role: str, password: str, database: str) -> str:
    try:
        conn = await asyncpg.connect(
            host="localhost", port=5432, user=role, password=password, database=database, timeout=5
        )
    except Exception as exc:  # noqa: BLE001 - the refusal is the expected outcome
        return f"refused: {type(exc).__name__}"
    await conn.close()
    return "connected"


def check_database(a: Tenant, b: Tenant, d: str) -> None:
    role = f"{a.env['POSTGRES_ROLE_PREFIX']}svc_document"
    password = a.env["POSTGRES_PASSWORD_DOCUMENT"]
    own = asyncio.run(_connect(role, password, a.env["POSTGRES_DB"]))
    record("Datenbank", d, "control: A's role connects to A's database", own == "connected", own)
    other = asyncio.run(_connect(role, password, b.env["POSTGRES_DB"]))
    record(
        "Datenbank", d, "A's role can't connect to B's database", other.startswith("refused"), other
    )


def check_identity(a: Tenant, b: Tenant, d: str) -> None:
    h = admin_headers(a)
    people = http.get(f"{a.gateway}/api/auth-service/users", headers=h).json()
    names = {p["username"] for p in people}
    record(
        "Identität",
        d,
        "A's user list holds none of B's people",
        b.person["username"] not in names,
        f"{len(names)} people",
    )
    r = http.get(f"{a.gateway}/api/auth-service/users/{b.person['id']}", headers=h)
    record("Identität", d, "B's person by id at A", r.status_code == 404, r.status_code)
    r = http.post(
        f"{a.gateway}/api/auth-service/users/{b.person['id']}/password",
        headers=h,
        json={"password": "Fremd-123456"},
    )
    record(
        "Identität",
        d,
        "A can't reset B's person's password",
        r.status_code in (404, 409),
        r.status_code,
    )
    if a.dedicated or b.dedicated:
        # Different Keycloaks: A's credentials mean nothing at B's.
        port = b.env.get("KEYCLOAK_PORT", "8080")
        kc = f"http://localhost:{port}/realms/{b.env['KEYCLOAK_REALM']}"
        grant = {
            "grant_type": "password",
            "client_id": b.env["KEYCLOAK_CLIENT_ID"],
            "username": a.person["username"],
            "password": PASSWORD,
        }
        r = http.post(f"{kc}/protocol/openid-connect/token", data=grant)
        record(
            "Identität",
            d,
            "A's person at B's own Keycloak",
            r.status_code in (400, 401),
            r.status_code,
        )
    else:
        # One realm: Keycloak doesn't separate tenants; the tenant's service
        # account has realm-wide rights (ADR 0288 Decision 3, documented).
        realm = f"http://localhost:8080/realms/{a.env['KEYCLOAK_REALM']}"
        grant = {
            "grant_type": "client_credentials",
            "client_id": a.env["KEYCLOAK_ADMIN_CLIENT_ID"],
            "client_secret": a.env["KEYCLOAK_ADMIN_CLIENT_SECRET"],
        }
        token = http.post(f"{realm}/protocol/openid-connect/token", data=grant)
        if token.is_success:
            r = http.get(
                f"http://localhost:8080/admin/realms/{a.env['KEYCLOAK_REALM']}/users",
                headers={"Authorization": f"Bearer {token.json()['access_token']}"},
                params={"username": b.person["username"], "exact": "true"},
            )
            sees = r.is_success and bool(r.json())
            record(
                "Identität", d,
                "A's Keycloak service account directly in the shared realm",
                None,
                "sees B's people (known limitation of a shared realm; separation by auth-service)"
                if sees else f"no access ({r.status_code})",
            )  # fmt: skip


def check_platform(a: Tenant, b: Tenant, d: str) -> None:
    key = {"Authorization": f"Bearer {a.env['DMS_FLEET_AGENT_API_KEY']}"}
    r = http.get(f"{b.gateway}/api/auth-service/platform/share-notices", headers=key)
    record(
        "Plattform",
        d,
        "A's platform key at B's share notices",
        refused(r.status_code),
        r.status_code,
    )
    body = {"from_tenant": a.id, "notices": []}
    r = http.post(
        f"{b.gateway}/api/auth-service/platform/share-notices/inbox", headers=key, json=body
    )
    record("Plattform", d, "A's platform key at B's inbox", refused(r.status_code), r.status_code)
    r = http.get(f"{FLEET}/tenants", headers=admin_headers(a))
    record(
        "Plattform", d, "A's admin token at fleet-management", refused(r.status_code), r.status_code
    )


CHANNELS = (
    check_rest,
    check_search,
    check_connectors,
    check_events,
    check_storage,
    check_database,
    check_identity,
    check_platform,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("env_a", type=Path)
    parser.add_argument("env_b", type=Path)
    parser.add_argument("--report", type=Path, help="write the results as JSON")
    parser.add_argument("--keep", action="store_true", help="keep probe people and clients")
    args = parser.parse_args()
    tenants = []
    for path in (args.env_a, args.env_b):
        env = read_env(path)
        t = Tenant(env=env, id=env["DMS_TENANT_ID"])
        t.gateway = f"http://localhost:{t.port('GATEWAY_SERVICE_PORT')}"
        tenants.append(t)
    a, b = tenants
    try:
        for t in tenants:
            setup(t)
        for src, dst in ((a, b), (b, a)):
            direction = f"{src.id}→{dst.id}"
            for channel in CHANNELS:
                try:
                    channel(src, dst, direction)
                except Exception as exc:  # noqa: BLE001 - a broken check is a failure
                    record(
                        channel.__name__.removeprefix("check_"), direction, "check ran", False, exc
                    )
        for direction in (f"{a.id}→{b.id}", f"{b.id}→{a.id}"):
            record("Webhooks", direction, "ride on the tenant's own events and API (above)", None)
            record(
                "Föderations-Hub", direction, "once per platform; not part of a tenant here", None
            )
    finally:
        if not args.keep:
            for t in tenants:
                try:
                    teardown(t)
                except Exception:  # noqa: BLE001 - best effort
                    pass
    summary = {
        "tenants": [
            {"id": t.id, "keycloak": "dedicated" if t.dedicated else "shared"} for t in tenants
        ],
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "counts": {o: sum(r.outcome == o for r in results) for o in ("pass", "fail", "note")},
        "results": [asdict(r) for r in results],
    }
    if args.report:
        args.report.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(f"\n{summary['counts']}")
    return 1 if summary["counts"]["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
