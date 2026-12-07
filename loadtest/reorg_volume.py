"""NRW's mass re-assignment on the kind cluster (P105-S62, ADR 0289 Decision 7):
3,000 files, 9,000 cases and 10,000 documents re-assigned within 4 hours.

    .venv/bin/python loadtest/reorg_volume.py seed      # build the structure (once)
    .venv/bin/python loadtest/reorg_volume.py run [--back] [--report FILE]
    .venv/bin/python loadtest/reorg_volume.py cleanup   # trash the structure

`seed` builds, below two departments „Alt <tag>" and „Neu <tag>":
- 30 filing-plan folders below „Alt", each with 100 files (folders) - 3,000 files;
- 10,000 documents in the files (3 or 4 each), with a reference number;
- 9,000 cases, each referencing one of the documents;
all typed with the attribute „Federführung" = „Amt Alt". It talks to the
services directly (kubectl port-forward), as the starter would through
them - the gateway's rate limit would only slow the seeding down.

`run` plans and runs one reorganisation through the gateway as
`reorg-admin`: the 30 filing-plan folders move below „Neu" with
„Amt Neu" (with `--back`: back below „Alt" with „Amt Alt", to measure again
without seeding). It reports the dry run's and the run's duration and
throughput and checks samples. The state of the seed (ids, tag) is kept in
loadtest/results/reorg-volume-state.json.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import random
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "loadtest" / "results" / "reorg-volume-state.json"
NS, RELEASE = "og-doc", "og"
PLANS, FILES_PER_PLAN, DOCUMENTS, CASES = 30, 100, 10_000, 9_000
# Start -> one user task -> end: the case stays open (a closed case takes no
# documents).
BPMN = """<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL"
    id="Definitions_reorg" targetNamespace="http://bpmn.io/schema/bpmn">
  <bpmn:process id="nrw_reorg_case" isExecutable="true">
    <bpmn:startEvent id="start"><bpmn:outgoing>f1</bpmn:outgoing></bpmn:startEvent>
    <bpmn:userTask id="bearbeiten" name="Bearbeiten">
      <bpmn:incoming>f1</bpmn:incoming><bpmn:outgoing>f2</bpmn:outgoing>
    </bpmn:userTask>
    <bpmn:endEvent id="end"><bpmn:incoming>f2</bpmn:incoming></bpmn:endEvent>
    <bpmn:sequenceFlow id="f1" sourceRef="start" targetRef="bearbeiten" />
    <bpmn:sequenceFlow id="f2" sourceRef="bearbeiten" targetRef="end" />
  </bpmn:process>
</bpmn:definitions>
"""


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Forwards(dict):
    """Local ports for services of the release (`kubectl port-forward`). A
    forward that died under load is started again on the same port."""

    def __init__(self, services: tuple[str, ...]) -> None:
        super().__init__()
        self.procs: dict[str, subprocess.Popen] = {}
        self.local: dict[str, int] = {}
        for name in services:
            self.local[name] = _port()
            self[name] = f"http://127.0.0.1:{self.local[name]}"
            self._start(name)

    def _start(self, name: str) -> None:
        self.procs[name] = subprocess.Popen(
            ["kubectl", "-n", NS, "port-forward", f"svc/{RELEASE}-dms-{name}",
             f"{self.local[name]}:8000"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )  # fmt: skip
        for _ in range(60):
            try:
                httpx.get(f"{self[name]}/healthz", timeout=2)
                return
            except httpx.HTTPError:
                time.sleep(0.5)

    def revive(self, name: str) -> None:
        if self.procs[name].poll() is not None:
            self._start(name)

    def close(self) -> None:
        for proc in self.procs.values():
            proc.terminate()


@contextmanager
def forwards(*services: str):
    fw = Forwards(services)
    try:
        yield fw
    finally:
        fw.close()


def login(gateway: str, user: str) -> tuple[dict, str]:
    r = httpx.post(f"{gateway}/api/auth-service/login", json={"username": user, "password": user})
    r.raise_for_status()
    token = r.json()["access_token"]
    claims = token.split(".")[1]
    sub = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["sub"]
    return {"Authorization": f"Bearer {token}"}, sub


async def _gather(limit: int, coros) -> list:
    gate = asyncio.Semaphore(limit)

    async def one(c):
        async with gate:
            return await c

    return await asyncio.gather(*(one(c) for c in coros))


async def seed() -> None:
    tag = secrets.token_hex(3)
    with forwards("gateway-service", "folder-service", "document-service", "case-service",
                  "object-type-service", "workflow-service") as url:  # fmt: skip
        _, reorg_sub = login(url["gateway-service"], "reorg-admin")
        _, config_sub = login(url["gateway-service"], "config-admin")
        me = {"X-DMS-Principal": reorg_sub}
        cfg = {"X-DMS-Principal": config_sub}
        async with httpx.AsyncClient(timeout=120, limits=httpx.Limits(max_connections=64)) as http:
            started = time.monotonic()

            async def post(base, path, headers, **kw):
                for attempt in range(8):
                    try:
                        r = await http.post(f"{url[base]}{path}", headers=headers, **kw)
                    except httpx.TransportError:
                        # The port-forward broke under load: start it again.
                        url.revive(base)
                        await asyncio.sleep(1 + attempt)
                        continue
                    if r.status_code < 500 and r.status_code != 403:
                        break
                    await asyncio.sleep(1 + attempt)  # permission nodes arrive by event
                r.raise_for_status()
                return r.json()

            unit = {"name": "Federführung", "type": "string", "required": True}
            ftype = await post("object-type-service", "/object-types", cfg, json={
                "name": f"NRW-Akte-{tag}", "applies_to": "folder",
                "attributes": [{**unit, "required": False}]})  # fmt: skip
            dtype = await post("object-type-service", "/object-types", cfg, json={
                "name": f"NRW-Dokument-{tag}", "applies_to": "document", "attributes": [unit],
                "kennzeichen_format": "{Federführung}-{YYYY}-{Laufende_Nummer}"})  # fmt: skip
            ctype = await post("object-type-service", "/object-types", cfg, json={
                "name": f"NRW-Vorgang-{tag}", "applies_to": "document",
                "attributes": [unit]})  # fmt: skip
            process = await post(
                "workflow-service",
                "/process-definitions",
                cfg,
                data={"name": f"nrw-reorg-{tag}"},
                files={"bpmn_xml": ("p.bpmn", BPMN, "application/xml")},
            )
            folder = lambda name, parent, typed=True: post(  # noqa: E731
                "folder-service", "/folders", me,
                json={"name": name, "parent_id": parent,
                      **({"object_type_id": ftype["id"], "attributes": {"Federführung": "Amt Alt"}}
                         if typed else {})})  # fmt: skip
            old = (await folder(f"Alt {tag}", "root", typed=False))["id"]
            new = (await folder(f"Neu {tag}", "root", typed=False))["id"]
            plans = [f["id"] for f in await _gather(8, [folder(f"Aktenplan {p:02d}", old)
                                                       for p in range(PLANS)])]  # fmt: skip
            await asyncio.sleep(3)
            files = [f["id"] for f in await _gather(16, [
                folder(f"Akte {p:02d}-{i:03d}", plans[p])
                for p in range(PLANS) for i in range(FILES_PER_PLAN)])]  # fmt: skip
            print(
                f"folders: {len(plans) + len(files) + 2} in {time.monotonic() - started:.0f} s",
                flush=True,
            )
            await asyncio.sleep(5)
            homes = [files[i % len(files)] for i in range(DOCUMENTS)]
            documents = [d["id"] for d in await _gather(16, [
                post("document-service", "/documents", me,
                     data={"title": f"Schreiben {i:05d}", "folder_id": home,
                           "object_type_id": str(dtype["id"]),
                           "attributes": json.dumps({"Federführung": "Amt Alt"})},
                     files={"file": (f"s{i}.txt", f"Schreiben {i} {tag}".encode(), "text/plain")})
                for i, home in enumerate(homes)])]  # fmt: skip
            print(f"documents: {len(documents)} in {time.monotonic() - started:.0f} s", flush=True)

            async def case(i: int) -> str:
                c = await post("case-service", "/cases", me, json={
                    "name": f"Vorgang {i:05d}", "object_type_id": ctype["id"],
                    "attributes": {"Federführung": "Amt Alt"},
                    "process_definition_id": process["id"]})  # fmt: skip
                await post("case-service", f"/cases/{c['id']}/documents", me,
                           json={"document_id": documents[i]})  # fmt: skip
                return c["id"]

            cases = await _gather(16, [case(i) for i in range(CASES)])
            print(f"cases: {len(cases)} in {time.monotonic() - started:.0f} s", flush=True)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({
        "tag": tag, "old": old, "new": new, "plans": plans, "files": files,
        "documents": documents, "cases": cases, "seed_seconds": round(time.monotonic() - started),
        "types": [ftype["id"], dtype["id"], ctype["id"]],
    }))  # fmt: skip


def _rebuild(url: Forwards, me: dict, cfg: dict) -> dict:
    """The ids of the newest seed, read back from the tree and the services."""
    svc = {"X-DMS-Principal": "reorg-service"}

    def get(base: str, path: str, headers: dict = me):
        return httpx.get(f"{url[base]}{path}", headers=headers, timeout=120).json()

    def post(base: str, path: str, body: dict):
        return httpx.post(f"{url[base]}{path}", headers=svc, json=body, timeout=120).json()

    roots = [f for f in get("folder-service", "/folders/root/children")
             if f["name"].startswith(("Alt ", "Neu "))]  # fmt: skip
    tag = max(roots, key=lambda f: f.get("created_at") or "")["name"].split()[-1]
    old = next(f["id"] for f in roots if f["name"] == f"Alt {tag}")
    new = next(f["id"] for f in roots if f["name"] == f"Neu {tag}")
    plans = sorted(get("folder-service", f"/folders/{old}/children"), key=lambda f: f["name"])
    files: list[str] = []
    for plan in plans:
        children = get("folder-service", f"/folders/{plan['id']}/children")
        files += [f["id"] for f in sorted(children, key=lambda f: f["name"])]
    documents: list[str] = []
    for start in range(0, len(files), 500):
        body = {"folder_ids": files[start : start + 500], "attribute": "Federführung"}
        documents += [d["id"] for d in post("document-service", "/reorg/documents/by-folders",
                                             body)["documents"]]  # fmt: skip
    documents.sort()
    linked: dict[str, str] = {}
    for start in range(0, len(documents), 2000):
        body = {"document_ids": documents[start : start + 2000], "attribute": "Federführung"}
        for case in post("case-service", "/reorg/cases/by-documents", body)["cases"]:
            for d in case["document_ids"]:
                linked[d] = case["id"]
    types = {t["name"]: t["id"] for t in get("object-type-service", "/object-types", cfg)}
    # A process that keeps the case open (the first seed used one that ended).
    process = httpx.post(
        f"{url['workflow-service']}/process-definitions", headers=cfg,
        data={"name": f"nrw-reorg-open-{tag}"},
        files={"bpmn_xml": ("p.bpmn", BPMN, "application/xml")}, timeout=120,
    ).json()  # fmt: skip
    return {
        "tag": tag, "old": old, "new": new, "plans": [p["id"] for p in plans], "files": files,
        "documents": documents, "linked": linked, "case_type": types[f"NRW-Vorgang-{tag}"],
        "process": process["id"],
    }  # fmt: skip


async def resume() -> None:
    """Picks up a seed that stopped while creating cases: rebuilds the ids
    from the tree (the newest „Alt <tag>" department), then creates the
    cases still missing and writes the state."""
    with forwards("gateway-service", "folder-service", "document-service", "case-service",
                  "object-type-service", "workflow-service") as url:  # fmt: skip
        _, sub = login(url["gateway-service"], "reorg-admin")
        _, config_sub = login(url["gateway-service"], "config-admin")
        me = {"X-DMS-Principal": sub}
        seen = await asyncio.to_thread(_rebuild, url, me, {"X-DMS-Principal": config_sub})
        linked = seen["linked"]
        missing = [d for d in seen["documents"] if d not in linked][: max(0, CASES - len(linked))]
        print(f"tag {seen['tag']}: {len(seen['files'])} files, {len(seen['documents'])} documents, "
              f"{len(linked)} cases there, {len(missing)} to create", flush=True)  # fmt: skip
        async with httpx.AsyncClient(timeout=120, limits=httpx.Limits(max_connections=32)) as http:

            async def post(base, path, **kw):
                for attempt in range(8):
                    try:
                        r = await http.post(f"{url[base]}{path}", headers=me, **kw)
                    except httpx.TransportError:
                        url.revive(base)
                        await asyncio.sleep(1 + attempt)
                        continue
                    if r.status_code < 500 and r.status_code != 403:
                        break
                    await asyncio.sleep(1 + attempt)
                r.raise_for_status()
                return r.json()

            async def case(i: int, document_id: str) -> str:
                c = await post("case-service", "/cases", json={
                    "name": f"Vorgang R{i:05d}", "object_type_id": seen["case_type"],
                    "attributes": {"Federführung": "Amt Alt"},
                    "process_definition_id": seen["process"]})  # fmt: skip
                await post("case-service", f"/cases/{c['id']}/documents",
                           json={"document_id": document_id})  # fmt: skip
                return c["id"]

            started = time.monotonic()
            created = await _gather(8, [case(i, d) for i, d in enumerate(missing)])
            print(f"cases: {len(linked) + len(created)} ({len(created)} new in "
                  f"{time.monotonic() - started:.0f} s)", flush=True)  # fmt: skip
    state = {k: v for k, v in seen.items() if k not in ("linked", "case_type", "process")}
    state["cases"] = sorted({*linked.values(), *created})
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state))


class Gateway:
    """reorg-service through the gateway as reorg-admin; signs in again when
    the token runs out during a long run."""

    def __init__(self, url: Forwards) -> None:
        self.url = url
        self.base = f"{url['gateway-service']}/api/reorg-service"
        self._login()

    def _login(self) -> None:
        self.headers, self.sub = login(self.url["gateway-service"], "reorg-admin")

    def call(self, method: str, path: str, **kw) -> httpx.Response:
        for attempt in range(5):
            try:
                r = httpx.request(method, f"{self.base}{path}", headers=self.headers,
                                  timeout=120, **kw)  # fmt: skip
            except httpx.TransportError:
                self.url.revive("gateway-service")
                time.sleep(1 + attempt)
                continue
            if r.status_code == 401:
                self._login()
                continue
            return r
        r.raise_for_status()
        return r


def _seconds(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def run(back: bool, report_file: str | None) -> int:
    state = json.loads(STATE.read_text())
    target, value = (state["old"], "Amt Alt") if back else (state["new"], "Amt Neu")
    with forwards("gateway-service", "folder-service", "document-service", "case-service") as url:
        gw = Gateway(url)
        mapping = [{"source_folder_id": p, "target_parent_id": target, "value": value}
                   for p in state["plans"]]  # fmt: skip
        r = gw.call("POST", "/runs", json={"name": f"NRW-Volumen {state['tag']} -> {value}",
                                          "mapping": mapping})  # fmt: skip
        r.raise_for_status()
        run_id = r.json()["id"]
        print(f"run {run_id}", flush=True)
        t0 = time.monotonic()
        gw.call("POST", f"/runs/{run_id}/plan").raise_for_status()
        while (planned := gw.call("GET", f"/runs/{run_id}").json())["state"] == "planning":
            time.sleep(2)
        plan_seconds = time.monotonic() - t0
        print(
            f"dry run: {planned['state']} in {plan_seconds:.0f} s, {planned['counts']}", flush=True
        )
        if planned["state"] != "planned":
            print(planned["problems"][:5])
            return 1
        started = gw.call("POST", f"/runs/{run_id}/start").json()
        if started["state"] == "awaiting_approval":
            print("the start waits for a four-eyes approval - switch it off for the measurement")
            return 1
        return follow(url, gw, run_id, back, report_file, plan_seconds)


def follow(url: Forwards, gw: Gateway, run_id: str, back: bool, report_file: str | None,
           plan_seconds: float | None = None) -> int:  # fmt: skip
    """Watches a run to its end, then checks samples and reports. Durations
    come from the run's own timestamps."""
    state = json.loads(STATE.read_text())
    target, value = (state["old"], "Amt Alt") if back else (state["new"], "Amt Neu")
    while True:
        r = gw.call("GET", f"/runs/{run_id}")
        if r.status_code != 200:
            # e.g. a 502/503 while the database fails over: keep watching.
            print(f"  (HTTP {r.status_code} while watching, again in 15 s)", flush=True)
            time.sleep(15)
            continue
        current = r.json()
        if current["state"] not in ("queued", "running"):
            break
        print(f"  {current['progress_percent']} % ({current['counts']['done']} done, "
              f"{current.get('copies_per_minute')}/min)", flush=True)  # fmt: skip
        time.sleep(15)
    counts = current["counts"]
    run_seconds = _seconds(current["started_at"], current["finished_at"])
    if plan_seconds is None:
        plan_seconds = _seconds(current["created_at"], current["planned_at"])
    me = {"X-DMS-Principal": gw.sub}

    def get(base: str, path: str) -> dict:
        return httpx.get(f"{url[base]}{path}", headers=me, timeout=60).json()

    plans_ok = all(get("folder-service", f"/folders/{p}")["parent_id"] == target
                   for p in random.sample(state["plans"], 5))  # fmt: skip
    files_ok = all(get("folder-service", f"/folders/{f}")["attributes"].get("Federführung")
                   == value for f in random.sample(state["files"], 20))  # fmt: skip
    docs_ok = all(get("document-service", f"/documents/{d}")["attributes"].get("Federführung")
                  == value for d in random.sample(state["documents"], 20))  # fmt: skip
    cases_ok = all(get("case-service", f"/cases/{c}")["attributes"].get("Federführung")
                   == value for c in random.sample(state["cases"], 20))  # fmt: skip
    result = {
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "on": "kind (one node, CloudNativePG 3 instances, Linkerd, TLS, encrypted storage)",
        "run_id": run_id,
        "direction": "back" if back else "forward",
        "settings": _reorg_settings(),
        "items": counts,
        "dry_run_seconds": round(plan_seconds, 1) if plan_seconds else None,
        "run_seconds": round(run_seconds, 1) if run_seconds else None,
        "items_per_minute": (
            round(counts["done"] / (run_seconds / 60), 1) if run_seconds else None
        ),
        "state": current["state"],
        "within_4_hours": (plan_seconds or 0) + (run_seconds or 0) < 4 * 3600,
        "samples_ok": {"plans_moved": plans_ok, "files": files_ok, "documents": docs_ok,
                       "cases": cases_ok},
    }  # fmt: skip
    print(json.dumps(result, indent=2))
    if report_file:
        path = Path(report_file)
        runs = json.loads(path.read_text()) if path.exists() else []
        path.write_text(json.dumps([*runs, result], indent=2) + "\n")
    ok = current["state"] == "completed" and all(result["samples_ok"].values())
    return 0 if ok else 1


def report(run_id: str, back: bool, report_file: str | None) -> int:
    with forwards("gateway-service", "folder-service", "document-service", "case-service") as url:
        return follow(url, Gateway(url), run_id, back, report_file)


def _reorg_settings() -> dict:
    deploy = json.loads(subprocess.run(
        ["kubectl", "-n", NS, "get", "deploy", f"{RELEASE}-dms-reorg-service", "-o", "json"],
        capture_output=True, text=True).stdout)  # fmt: skip
    env = {
        e["name"]: e.get("value")
        for e in deploy["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    return {"batch_size": env.get("DMS_BATCH_SIZE", "200 (default)"),
            "concurrency": env.get("DMS_CONCURRENCY", "8 (default)")}  # fmt: skip


def cleanup() -> None:
    state = json.loads(STATE.read_text())
    with forwards("gateway-service", "folder-service") as url:
        _, sub = login(url["gateway-service"], "reorg-admin")
        for folder in (state["old"], state["new"]):
            r = httpx.delete(f"{url['folder-service']}/folders/{folder}",
                             headers={"X-DMS-Principal": sub}, timeout=600)  # fmt: skip
            print(folder, r.status_code)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["seed", "resume", "run", "report", "cleanup"])
    parser.add_argument("run_id", nargs="?", help="report: the run to follow")
    parser.add_argument("--back", action="store_true")
    parser.add_argument("--report", default=None)
    args = parser.parse_args()
    if args.command == "seed":
        asyncio.run(seed())
        return 0
    if args.command == "resume":
        asyncio.run(resume())
        return 0
    if args.command == "cleanup":
        cleanup()
        return 0
    if args.command == "report":
        return report(args.run_id, args.back, args.report)
    return run(args.back, args.report)


if __name__ == "__main__":
    sys.exit(main())
