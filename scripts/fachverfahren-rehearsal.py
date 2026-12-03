#!/usr/bin/env python3
"""End-to-end rehearsal of the Fachverfahren integration (P105-S39, ADR 0287):
one building-permit case through every channel, with the simulated
Fachverfahren (compose profile `fachverfahren-sim`) as the counterpart.

    docker compose -f infra/docker-compose.yml --profile fachverfahren-sim up -d fachverfahren-sim
    .venv/bin/python scripts/fachverfahren-rehearsal.py

The story:

1. **Setup (operator):** a Fachverfahren-Anbindung „Bauamt-Software“ with read
   and write on a „Bauaufsicht“ area; a webhook subscription for it to the
   simulator; an FVDaten exchange folder; an HTTP hand-over target to the
   simulator; the clerk (users-admin) may hand over.
2. **The Fachverfahren opens the case (FVDaten, exchange folder):** SGOErstellen
   creates the Akte „BA-<n> Bauantrag Musterweg 1“.
3. **It files (REST):** the application with a new version.
4. **It hears back (webhooks):** the simulator receives the document events
   for the Akte with valid signatures.
5. **It works on the record (FVDaten over HTTP):** MetadatenAnlegen,
   ProtokolleintragErstellen, SGOSuchen finds the document, SGOAnsehen gives
   the link.
6. **The clerk hands the Akte over** with PDF version and metadata; the
   simulator acknowledges it; the record shows in the document's history.
7. **It reports (OData):** the Akte's documents and their count.
8. **Boundaries:** the client can't see a folder outside its area (OData,
   FVDaten), the audit trail names it as the actor, the sensors report no
   failures.

Prints a table of steps, exits 1 on the first failure and removes what it
created (the probe area goes to the trash)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "connectors" / "templates" / "01-fachverfahren-client"))
sys.path.insert(0, str(ROOT / "connectors" / "templates" / "04-fvdaten-sender"))
from fachverfahren_client import OgDoc  # noqa: E402
from fvdaten_sender import read_answer  # noqa: E402

GATEWAY = os.environ.get("OGDOC_URL", "http://localhost:8009")
SIM = os.environ.get("FV_SIM_URL", "http://localhost:8037")
SIM_INTERNAL = "http://fachverfahren-sim:8080"
SIM_CONTAINER = os.environ.get("FV_SIM_CONTAINER", "dms-fachverfahren-sim-1")
INTEGRATION_METRICS = os.environ.get("INTEGRATION_METRICS_URL", "http://localhost:8036/metrics")
ADMIN = ("users-admin", "users-admin")
TAG = uuid.uuid4().hex[:6]
RESULTS: list[tuple[str, str, str]] = []
cleanup: list[tuple[str, str]] = []


def step(phase: str, label: str, ok: bool, detail: object = "") -> None:
    text = " ".join(str(detail).split())
    RESULTS.append((phase, label, "ok" if ok else "FEHL"))
    shown = text[: 110 if ok else 600]
    print(
        f"{'ok  ' if ok else 'FEHL'} [{phase}] {label}{f': {shown}' if shown else ''}", flush=True
    )
    if not ok:
        raise SystemExit(1)


def admin_client() -> httpx.Client:
    login = httpx.post(
        f"{GATEWAY}/api/auth-service/login", json={"username": ADMIN[0], "password": ADMIN[1]}
    )
    login.raise_for_status()
    return httpx.Client(
        base_url=f"{GATEWAY}/api",
        timeout=60,
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )


def wait(predicate, timeout: float = 60.0, interval: float = 2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def fvdaten_http(client: OgDoc, xml: bytes) -> dict:
    response = client.http.post(
        client.api("integration-service", "xdomea/fvdaten"),
        content=xml,
        headers={"content-type": "application/xml"},
    )
    return read_answer(response.content)


def fv_message(code: str, items: list[dict]) -> bytes:
    """Requests the template doesn't build (metadata, protocol, search, view)
    come from OG Doc's library, as the simulator's later scenarios would."""
    sys.path.insert(0, str(ROOT / "libs" / "dms-xdomea" / "src"))
    from dms_xdomea import fvdaten as fv

    return fv.build_request(
        code, items, sender=fv.FvParty("Bauamt-Software"), recipient=fv.FvParty("OG Doc")
    )


def fv_field(name: str, value: str | None = None):
    """A metadata field for fv_message (value None asks for the field)."""
    from dms_xdomea import fvdaten as fv

    return fv.FvField(name, value) if value is not None else fv.FvField(name)


def main() -> int:
    step("Vorbereitung", "Simulator erreichbar", httpx.get(f"{SIM}/healthz").status_code == 200)
    admin = admin_client()

    # 1 - setup by the operator
    area = admin.post(
        "/folder-service/folders", json={"name": f"Bauaufsicht (Generalprobe {TAG})"}
    ).json()["id"]
    cleanup.append(("folder", area))
    outside = admin.post(
        "/folder-service/folders", json={"name": f"Ordnungsamt (Generalprobe {TAG})"}
    ).json()["id"]
    cleanup.append(("folder", outside))
    created = admin.post(
        "/auth-service/integration-clients", json={"name": f"Bauamt-Software {TAG}"}
    ).json()
    client_id, principal, secret = (
        created["client"]["client_id"],
        created["client"]["principal_id"],
        created["client_secret"],
    )
    cleanup.append(("client", client_id))
    role = admin.post(
        "/permission-service/roles",
        json={
            "name": f"bauamt-software-{TAG}",
            "description": "Generalprobe",
            "permissions": ["folder.read", "folder.write", "document.read", "document.write"],
        },
    ).json()["role"]["id"]
    cleanup.append(("role", role))
    admin.post(
        "/permission-service/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": principal,
            "role_id": role,
            "resource_id": area,
        },
    ).raise_for_status()
    subscription = admin.post(
        "/integration-service/webhooks/subscriptions",
        json={
            "owner_principal": principal,
            "url": f"{SIM_INTERNAL}/webhooks",
            "description": "Generalprobe",
            "event_types": [
                "document.created",
                "document.version_created",
                "document.updated",
                "folder.created",
            ],
            "scope_folder_id": area,
        },
    )
    subscription.raise_for_status()
    cleanup.append(("subscription", subscription.json()["id"]))
    httpx.post(
        f"{SIM}/geheimnisse", json={"secret": subscription.json()["secret"]}
    ).raise_for_status()
    exchange = f"generalprobe-{TAG}"
    connection = admin.post(
        "/integration-service/fvdaten/connections",
        json={"name": f"Bauamt-Software {TAG}", "principal": principal, "exchange_path": exchange},
    )
    connection.raise_for_status()
    cleanup.append(("connection", connection.json()["id"]))
    cleanup.append(("exchange", exchange))
    target = admin.post(
        "/integration-service/handover/targets",
        json={
            "name": f"Bauamt-Software {TAG}",
            "transport": "http",
            "url": f"{SIM_INTERNAL}/uebergabe",
            "allowed_folder_ids": [area],
        },
    )
    target.raise_for_status()
    cleanup.append(("target", target.json()["id"]))
    httpx.post(f"{SIM}/geheimnisse", json={"secret": target.json()["secret"]}).raise_for_status()
    handover_role = next(
        r["id"]
        for r in admin.get("/permission-service/roles").json()
        if r["name"] == "handover-users"
    )
    me = admin.get("/auth-service/me").json()["sub"]
    assignment = admin.post(
        "/permission-service/role-assignments",
        json={
            "principal_type": "user",
            "principal_id": me,
            "role_id": handover_role,
            "resource_id": "root",
        },
    )
    assignment.raise_for_status()
    cleanup.append(("assignment", assignment.json()["role_assignment"]["id"]))
    step(
        "Vorbereitung",
        "Anbindung, Rechte, Webhook-Abo, Austauschordner, Übergabeziel",
        True,
        client_id,
    )

    # 2 - the Fachverfahren opens the case through its exchange folder
    reference = f"BA-{TAG}"
    opened = subprocess.run(
        [
            "docker",
            "exec",
            SIM_CONTAINER,
            "python",
            "/app/templates/04-fvdaten-sender/fvdaten_sender.py",
            "--austauschordner",
            f"/srv/fvdaten/{exchange}",
            "--eltern",
            area,
            "--fv-id",
            reference,
            "--betreff",
            "Bauantrag Musterweg 1",
            "--kennzeichen",
            reference,
            "--warten",
            "90",
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    answer = json.loads(opened.stdout) if opened.stdout.strip() else {}
    akte = (answer.get("objekte") or [{}])[0].get("dms_id")
    step(
        "FVDaten",
        "SGOErstellen über den Austauschordner legt die Akte an",
        opened.returncode == 0 and bool(akte),
        akte or opened.stderr[-300:],
    )

    # 3 - it files through REST
    client = OgDoc(GATEWAY, client_id, secret)
    found = client.find_akte(area, reference)
    step(
        "REST",
        "Akte über das Aktenzeichen gefunden (OData)",
        bool(found) and found["Id"] == akte,
        found,
    )
    work = Path(os.environ.get("TMPDIR", "/tmp")) / f"generalprobe-{TAG}"
    work.mkdir(parents=True, exist_ok=True)
    (work / "bauantrag.txt").write_text("Bauantrag Musterweg 1\nAntragsteller: Probe\n")
    (work / "bauantrag-v2.txt").write_text(
        "Bauantrag Musterweg 1\nAntragsteller: Probe\nmit Lageplan\n"
    )
    document = client.file_document(akte, work / "bauantrag.txt", f"Bauantrag {TAG}", {})
    version = client.new_version(document["id"], work / "bauantrag-v2.txt", "Lageplan ergänzt")
    step("REST", "Antrag abgelegt und versioniert", version["version_number"] == 2, document["id"])

    # 4 - webhooks
    def events():
        seen = httpx.get(f"{SIM}/eingang").json()["letzte_webhooks"]
        ours = [w for w in seen if (w.get("daten") or {}).get("object_id") == document["id"]]
        kinds = {w["typ"] for w in ours}
        return ours if {"document.created", "document.version_created"} <= kinds else None

    ours = wait(events, timeout=120)
    step(
        "Webhooks",
        "Anlage und neue Version beim Fachverfahren, Signatur gültig",
        bool(ours) and all(w["signatur_gueltig"] for w in ours),
        sorted({w["typ"] for w in ours or []}),
    )

    # 5 - work through FVDaten over HTTP
    meta = fvdaten_http(
        client,
        fv_message(
            "0609",
            [
                {
                    "dms_id": document["id"],
                    "fields": [fv_field("Antragsteller", "Probe")],
                }
            ],
        ),
    )
    step(
        "FVDaten",
        "MetadatenAnlegen",
        meta["objekte"][0]["erfolgreich"],
        meta["objekte"][0]["parameter"],
    )
    protocol = fvdaten_http(
        client,
        fv_message(
            "0607",
            [
                {
                    "dms_id": document["id"],
                    "bearbeiter": "Bauamt-Software",
                    "datum": time.strftime("%Y-%m-%d"),
                    "notiz": "Eingangsbestätigung versandt",
                }
            ],
        ),
    )
    step("FVDaten", "ProtokolleintragErstellen", protocol["objekte"][0]["erfolgreich"])
    search = wait(
        lambda: (lambda r: r if any(o["dms_id"] == document["id"] for o in r["objekte"]) else None)(
            fvdaten_http(client, fv_message("0608", [{"terms": f"Bauantrag {TAG}"}]))
        ),
        timeout=60,
        interval=3,
    )
    step(
        "FVDaten",
        "SGOSuchen findet den Antrag",
        bool(search),
        len(search["objekte"]) if search else 0,
    )
    view = fvdaten_http(client, fv_message("0602", [{"dms_id": document["id"]}]))
    link = view["objekte"][0]["parameter"].get("Link", "")
    step(
        "FVDaten",
        "SGOAnsehen liefert den Direktlink",
        link.endswith(f"?document={document['id']}"),
        link,
    )

    # 6 - the clerk hands the Akte over
    admin = admin_client()
    transfer = admin.post(
        "/integration-service/handover/transfers",
        json={
            "target_id": target.json()["id"],
            "kind": "folder",
            "id": akte,
            "include_pdf": True,
            "include_metadata": True,
        },
    )
    step(
        "Übergabe",
        "Sachbearbeitung übergibt die Akte",
        transfer.status_code == 202,
        transfer.text[-200:],
    )
    done = wait(
        lambda: (lambda t: t if t["status"] != "pending" else None)(
            admin.get(f"/integration-service/handover/transfers/{transfer.json()['id']}").json()
        ),
        timeout=90,
    )
    step(
        "Übergabe",
        "vom Fachverfahren bestätigt",
        bool(done) and done["status"] == "acknowledged",
        done and (done["acknowledgement"], done["error"]),
    )
    received = httpx.get(f"{SIM}/eingang").json()["letzte_uebergaben"][-1]
    step(
        "Übergabe",
        "beim Fachverfahren: Dokument und Dateien",
        document["id"] in received["dokumente"]
        and received["signatur_gueltig"]
        and received["dateien"],
        [f["datei"] for f in received["dateien"]],
    )
    history = admin.get(
        "/integration-service/handover/transfers", params={"document_id": document["id"]}
    ).json()
    step(
        "Übergabe",
        "in der Historie des Dokuments",
        history["total"] >= 1,
        history["items"][0]["target_name"],
    )

    # 7 - OData report
    odata = client.http.get(
        client.api("integration-service", "odata/Dokumente"),
        params={"$filter": f"AkteId eq '{akte}'", "$select": "Titel,Version,Link"},
    ).json()
    step(
        "OData",
        "Dokumente der Akte",
        [v["Titel"] for v in odata["value"]] == [f"Bauantrag {TAG}"]
        and odata["value"][0]["Version"] == 2,
        odata["value"],
    )

    # 8 - boundaries, audit, sensors
    hidden = client.http.get(client.api("integration-service", f"odata/Akten('{outside}')"))
    step("Grenzen", "fremder Ordner per OData unsichtbar", hidden.status_code == 404)
    probe = fvdaten_http(
        client,
        fv_message(
            "0611",
            [
                {
                    "dms_id": outside,
                    "fields": [fv_field("Bereich")],
                }
            ],
        ),
    )
    step(
        "Grenzen",
        "fremder Ordner per FVDaten abgelehnt",
        not probe["objekte"][0]["erfolgreich"],
        probe["objekte"][0]["hinweis"] or probe["objekte"][0]["codes"],
    )
    audit = subprocess.run(
        [
            "docker",
            "exec",
            "dms-postgres-1",
            "psql",
            "-U",
            "dms",
            "-d",
            "dms",
            "-tAc",
            "select distinct event_type from audit.audit_event"
            f" where actor='{principal}' order by 1",
        ],
        capture_output=True,
        text=True,
    ).stdout.split()
    wanted = {
        "document.created",
        "document.version.created",
        "integration.fvdaten.protocol_entry",
        "integration.fvdaten.message_processed",
        "folder.resource.created",
    }
    step(
        "Grenzen",
        "Audit nennt die Anbindung als Handelnde",
        wanted <= set(audit),
        sorted(wanted & set(audit)),
    )
    metrics = httpx.get(INTEGRATION_METRICS).text
    failed = [
        line
        for line in metrics.splitlines()
        if line.startswith(
            (
                "integration_handover_transfers_failed_24h",
                "integration_webhooks_subscriptions_paused",
            )
        )
    ]
    step("Grenzen", "Sensoren ohne Fehler", all(line.endswith(" 0.0") for line in failed), failed)
    return 0


def clean() -> None:
    try:
        admin = admin_client()
    except Exception as exc:  # noqa: BLE001
        print("Aufräumen nicht möglich:", exc)
        return
    for kind, ident in reversed(cleanup):
        try:
            if kind == "client":
                admin.delete(f"/auth-service/integration-clients/{ident}")
            elif kind == "role":
                admin.delete(f"/permission-service/roles/{ident}")
            elif kind == "assignment":
                admin.delete(f"/permission-service/role-assignments/{ident}")
            elif kind == "subscription":
                admin.delete(f"/integration-service/webhooks/subscriptions/{ident}")
            elif kind == "connection":
                admin.delete(f"/integration-service/fvdaten/connections/{ident}")
            elif kind == "target":
                admin.delete(f"/integration-service/handover/targets/{ident}")
            elif kind == "folder":
                admin.post(f"/folder-service/folders/{ident}/trash", json={})
            elif kind == "exchange":
                subprocess.run(
                    ["docker", "exec", SIM_CONTAINER, "rm", "-rf", f"/srv/fvdaten/{ident}"],
                    check=False,
                )
        except Exception as exc:  # noqa: BLE001 - clean as much as possible
            print(f"Aufräumen {kind} {ident}: {exc}")
    print("aufgeräumt")


if __name__ == "__main__":
    status = 1
    try:
        status = main()
    finally:
        clean()
        print()
        print("| Abschnitt | Schritt | Ergebnis |")
        print("|---|---|---|")
        for phase, label, outcome in RESULTS:
            print(f"| {phase} | {label} | {outcome} |")
    sys.exit(status)
