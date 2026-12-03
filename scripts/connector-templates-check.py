#!/usr/bin/env python3
"""Runs the connector templates against the running stack (P105-S38, ADR
0287 Decision 8), with the simulated Fachverfahren (compose profile
`fachverfahren-sim`) as their counterpart.

    docker compose -f infra/docker-compose.yml --profile fachverfahren-sim up -d fachverfahren-sim
    .venv/bin/python scripts/connector-templates-check.py

Sets up a probe Fachverfahren-Anbindung with read/write on a probe folder, an
FVDaten exchange folder and an HTTP hand-over target pointing at the
simulator; then:

1. 01 client: creates the Akte by reference, files a document, adds a version,
   subscribes webhooks (to the simulator); a second run finds the Akte again;
   the simulator gets the webhooks with valid signatures;
2. 02 CMIS: cmislib (in a throwaway virtualenv) lists, creates, checks in,
   queries;
3. 03 OData: the curl script and the CSV export;
4. 04 FVDaten: over HTTP (with a file) and through the exchange folder
   (run inside the simulator, which shares the folder);
5. a hand-over by users-admin to the simulator, acknowledged.

Prints one line per step, exits 1 on the first failure and removes what it
created (the probe folder goes to the trash). The hand-over's record and the
FVDaten log entries stay, as any record does."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "connectors" / "templates"
GATEWAY = os.environ.get("OGDOC_URL", "http://localhost:8009")
CMIS = os.environ.get("OGDOC_CMIS_URL", "http://localhost:8030/browser")
SIM = os.environ.get("FV_SIM_URL", "http://localhost:8037")
SIM_INTERNAL = "http://fachverfahren-sim:8080"
SIM_CONTAINER = os.environ.get("FV_SIM_CONTAINER", "dms-fachverfahren-sim-1")
ADMIN = (
    os.environ.get("OGDOC_ADMIN_USER", "users-admin"),
    os.environ.get("OGDOC_ADMIN_PASSWORD", "users-admin"),
)
PYTHON = sys.executable
TAG = uuid.uuid4().hex[:6]

cleanup: list = []


def step(label: str, ok: bool, detail: object = "") -> None:
    text = str(detail)
    if ok:  # one short line on success, everything on failure
        text = " ".join(text.split())[:100]
    print(f"{'ok  ' if ok else 'FEHL'} {label}{f': {text}' if text else ''}", flush=True)
    if not ok:
        raise SystemExit(1)


def admin_client() -> httpx.Client:
    login = httpx.post(
        f"{GATEWAY}/api/auth-service/login", json={"username": ADMIN[0], "password": ADMIN[1]}
    )
    login.raise_for_status()
    return httpx.Client(
        base_url=f"{GATEWAY}/api",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        timeout=60,
    )


def run(args: list[str], env: dict, *, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args, env={**os.environ, **env}, cwd=cwd, capture_output=True, text=True, timeout=300
    )


def wait(predicate, timeout: float = 60.0, interval: float = 2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def main() -> int:
    step("Simulator erreichbar", httpx.get(f"{SIM}/healthz").status_code == 200, SIM)
    admin = admin_client()

    created = admin.post(
        "/auth-service/integration-clients", json={"name": f"Vorlagen-Probe {TAG}"}
    )
    created.raise_for_status()
    client_id = created.json()["client"]["client_id"]
    principal = created.json()["client"]["principal_id"]
    secret = created.json()["client_secret"]
    cleanup.append(("client", client_id))
    folder = admin.post("/folder-service/folders", json={"name": f"Vorlagen-Probe {TAG}"}).json()[
        "id"
    ]
    cleanup.append(("folder", folder))
    role = admin.post(
        "/permission-service/roles",
        json={
            "name": f"vorlagen-probe-{TAG}",
            "description": "Probe",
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
            "resource_id": folder,
        },
    ).raise_for_status()
    step("Anbindung, Probe-Akte und Rechte", True, client_id)
    env = {
        "OGDOC_URL": GATEWAY,
        "OGDOC_CLIENT_ID": client_id,
        "OGDOC_CLIENT_SECRET": secret,
        "OGDOC_PARENT_FOLDER": folder,
    }

    with tempfile.TemporaryDirectory() as work:
        work_dir = Path(work)
        (work_dir / "antrag.txt").write_text("Bauantrag Vorlagenprobe, erste Fassung\n")
        (work_dir / "antrag-v2.txt").write_text("Bauantrag Vorlagenprobe, zweite Fassung\n")
        reference = f"PROBE-{TAG}"

        # 1 - REST client and webhooks
        first = run(
            [
                PYTHON,
                str(TEMPLATES / "01-fachverfahren-client" / "fachverfahren_client.py"),
                "--referenz",
                reference,
                "--titel",
                "Bauantrag Vorlagenprobe",
                "--datei",
                str(work_dir / "antrag.txt"),
                "--neue-version",
                str(work_dir / "antrag-v2.txt"),
                "--webhook-url",
                f"{SIM_INTERNAL}/webhooks",
            ],
            env,
        )
        step(
            "01 Akte anlegen, ablegen, versionieren, abonnieren",
            first.returncode == 0,
            first.stderr[-400:],
        )
        result = json.loads(first.stdout)
        cleanup.append(("subscription", result["webhook_abo"]))
        step("01 Ergebnis", result["akte_neu"] and result["version"] == 2, result["akte_id"])
        httpx.post(
            f"{SIM}/geheimnisse", json={"secret": result["webhook_secret"]}
        ).raise_for_status()
        second = run(
            [
                PYTHON,
                str(TEMPLATES / "01-fachverfahren-client" / "fachverfahren_client.py"),
                "--referenz",
                reference,
                "--titel",
                "egal",
                "--datei",
                str(work_dir / "antrag.txt"),
            ],
            env,
        )
        found = json.loads(second.stdout) if second.returncode == 0 else {}
        step(
            "01 Akte über die Referenz wiedergefunden",
            found.get("akte_id") == result["akte_id"] and found.get("akte_neu") is False,
            second.stderr[-300:],
        )

        def webhooks():
            seen = httpx.get(f"{SIM}/eingang").json()["letzte_webhooks"]
            ours = [w for w in seen if (w.get("daten") or {}).get("folder_id") == result["akte_id"]]
            return ours if any(w["typ"] == "document.created" for w in ours) else None

        ours = wait(webhooks, timeout=90)
        step(
            "01 Webhooks beim Simulator, Signatur gültig",
            bool(ours) and all(w["signatur_gueltig"] for w in ours),
            sorted({w["typ"] for w in ours or []}),
        )

        # 2 - CMIS with cmislib in a throwaway virtualenv
        venv = work_dir / "cmislib"
        subprocess.run(["uv", "venv", "-q", str(venv), "--python", "3.12"], check=True)
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "-q",
                "--python",
                str(venv / "bin" / "python"),
                "-r",
                str(TEMPLATES / "02-cmis-client" / "requirements.txt"),
            ],
            check=True,
        )
        cmis = run(
            [
                str(venv / "bin" / "python"),
                "-I",
                str(TEMPLATES / "02-cmis-client" / "cmis_client.py"),
                CMIS,
                client_id,
                secret,
                result["akte_id"],
            ],
            {},
        )
        step(
            "02 CMIS (cmislib): auflisten, anlegen, einchecken, suchen",
            cmis.returncode == 0
            and "Versionen: 2, 1" in cmis.stdout
            and "1 Treffer" in cmis.stdout,
            (cmis.stdout + cmis.stderr)[-500:],
        )

        # 3 - OData
        curl = run(["bash", str(TEMPLATES / "03-odata" / "odata.sh")], env)
        step(
            "03 OData mit curl", curl.returncode == 0 and "Akten" in curl.stdout, curl.stderr[-300:]
        )
        csv_run = run(
            [
                PYTHON,
                str(TEMPLATES / "03-odata" / "odata_export.py"),
                "Dokumente",
                f"AkteId eq '{result['akte_id']}'",
            ],
            env,
        )
        lines = csv_run.stdout.strip().splitlines()
        step(
            "03 OData-Export als CSV",
            csv_run.returncode == 0 and len(lines) == 4,
            csv_run.stderr.strip(),
        )

        # 4 - FVDaten over HTTP and through the exchange folder
        exchange = f"vorlagen-probe-{TAG}"
        connection = admin.post(
            "/integration-service/fvdaten/connections",
            json={
                "name": f"Vorlagen-Probe {TAG}",
                "principal": principal,
                "exchange_path": exchange,
            },
        )
        connection.raise_for_status()
        cleanup.append(("connection", connection.json()["id"]))
        cleanup.append(("exchange", exchange))
        http_send = run(
            [
                PYTHON,
                str(TEMPLATES / "04-fvdaten-sender" / "fvdaten_sender.py"),
                "--http",
                "--eltern",
                result["akte_id"],
                "--fv-id",
                f"{reference}-D1",
                "--betreff",
                "Lageplan",
                "--datei",
                str(work_dir / "antrag.txt"),
            ],
            env,
        )
        sent = json.loads(http_send.stdout) if http_send.stdout.strip() else {}
        step(
            "04 FVDaten über HTTP (SGOAblegen mit Datei)",
            http_send.returncode == 0 and sent.get("objekte", [{}])[0].get("dms_id"),
            http_send.stderr[-300:],
        )
        folder_send = subprocess.run(
            [
                "docker",
                "exec",
                SIM_CONTAINER,
                "python",
                "/app/templates/04-fvdaten-sender/fvdaten_sender.py",
                "--austauschordner",
                f"/srv/fvdaten/{exchange}",
                "--eltern",
                result["akte_id"],
                "--fv-id",
                f"{reference}-T1",
                "--betreff",
                "Teilakte über den Austauschordner",
                "--warten",
                "90",
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        sent = json.loads(folder_send.stdout) if folder_send.stdout.strip() else {}
        step(
            "04 FVDaten über den Austauschordner (SGOErstellen)",
            folder_send.returncode == 0 and sent.get("objekte", [{}])[0].get("dms_id"),
            (folder_send.stdout + folder_send.stderr)[-300:],
        )

    # 5 - a hand-over to the simulator
    target = admin.post(
        "/integration-service/handover/targets",
        json={"name": f"Simulator {TAG}", "transport": "http", "url": f"{SIM_INTERNAL}/uebergabe"},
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
    admin = (
        admin_client()
    )  # effective permissions are read per request; a fresh token for good measure
    transfer = admin.post(
        "/integration-service/handover/transfers",
        json={"target_id": target.json()["id"], "kind": "document", "id": result["dokument_id"]},
    )
    step("Übergabe angefordert", transfer.status_code == 202, transfer.text[-200:])
    done = wait(
        lambda: (lambda t: t if t["status"] != "pending" else None)(
            admin.get(f"/integration-service/handover/transfers/{transfer.json()['id']}").json()
        ),
        timeout=60,
    )
    step(
        "Übergabe vom Simulator bestätigt",
        bool(done)
        and done["status"] == "acknowledged"
        and (done["acknowledgement"] or "").startswith("FV-SIM-"),
        done and (done["status"], done["acknowledgement"], done["error"]),
    )
    cleanup.append(("transfers", transfer.json()["id"]))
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
    try:
        code = main()
    finally:
        clean()
    sys.exit(code if "code" in dir() else 1)
