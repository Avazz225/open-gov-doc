#!/usr/bin/env python3
"""Rehearsal of the hardened operation on kind (P105-S64, ADR 0289): the close
of candidate 7. One run over a release brought up with
`DMS_K8S_HARDENED=1 DMS_K8S_HA_DB=1 scripts/k8s/kind-up.sh` and the NRW
structure of `loadtest/reorg_volume.py seed`:

    .venv/bin/python scripts/k8s/rehearsal.py [--namespace og-doc] [--release og]
        [--skip-upgrade] [--skip-reorg] [--report docs/operations/rehearsal-kind.json]

1. **Before:** `smoke-check.py --hardened` (workloads, API, NetworkPolicies,
   mTLS, TLS to the shared components, encryption at rest).
2. **Upgrade with migrations:** every OG Doc image is tagged with its
   component's own version (`scripts/versions.py list`, as the next product
   release would set them) and loaded into the node; then one `helm upgrade`
   with the pre-upgrade migration Jobs on for every service with a `migrate`
   module (ADR 0260). Meanwhile a pod in the ingress namespace calls the API
   through the gateway every half second (a folder read, every fourth call a
   search); reported: requests, failures and the longest gap without a good
   answer. Afterwards every Deployment must run its new tag and every schema
   must be on its last step. Then (2b) every Deployment is replaced once more
   under the same polling - an upgrade as the next one will look, with the
   gateway already retrying an instance that goes away.
3. **Reorganisation through a database failover:** the NRW volume (22,030
   objects) is moved back with `reorg_volume.py run --back`; when about a
   fifth is done, the CloudNativePG primary is killed (`--force`). The run
   must end `completed` - or, if items failed in the write pause, a second
   start retries only those and must then complete. The samples
   `reorg_volume.py` checks must hold.
4. **Encryption at rest:** `encryption_cli status` - every copy on the
   current master key, no plaintext, no missing key.
5. **After:** `smoke-check.py --hardened` again.

The tags of step 2 are written to `loadtest/results/rehearsal-tags.yaml`
(gitignored): pass it as the last `-f` to later `helm upgrade` runs, or the
release falls back to the chart's tags. Measured on one machine: behaviour,
not production capacity.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLUSTER = "og-doc"
VALUES = [
    "infra/k8s/kind/values.yaml",
    "infra/k8s/kind/values-hardened.yaml",
    "infra/k8s/kind/values-ha-db.yaml",
]
TAGS_FILE = ROOT / "loadtest/results/rehearsal-tags.yaml"
PY = str(ROOT / ".venv/bin/python")

results: list[tuple[str, bool]] = []
created_namespaces: set[str] = set()  # removed again at the end
report: dict = {"measured_at": datetime.now(UTC).isoformat(timespec="seconds")}


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, ok))
    print(("ok   " if ok else "FAIL ") + label + (f": {detail}" if detail else ""), flush=True)


def sh(*args: str, timeout: float = 600, check_rc: bool = True) -> str:
    out = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout, cwd=ROOT)
    if check_rc and out.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:4])}…: {(out.stderr or out.stdout).strip()[-400:]}")
    return out.stdout


def kubectl(*args: str, timeout: float = 120, check_rc: bool = True) -> str:
    return sh("kubectl", *args, timeout=timeout, check_rc=check_rc)


# --- 1./5. smoke check -----------------------------------------------------------------


def smoke(ns: str, release: str, when: str) -> None:
    t0 = time.monotonic()
    out = subprocess.run(
        [PY, "scripts/k8s/smoke-check.py", "--namespace", ns, "--release", release, "--hardened"],
        capture_output=True, text=True, timeout=1800, cwd=ROOT,
    )  # fmt: skip
    lines = [line for line in out.stdout.splitlines() if line.startswith(("ok", "FAIL"))]
    failed = [line for line in lines if line.startswith("FAIL")]
    check(f"smoke check --hardened {when}", out.returncode == 0 and not failed,
          f"{len(lines) - len(failed)}/{len(lines)} in {time.monotonic() - t0:.0f} s"
          + (f"; {failed}" if failed else ""))  # fmt: skip
    report[f"smoke_{when}"] = {"passed": len(lines) - len(failed), "of": len(lines),
                               "failed": failed}  # fmt: skip


# --- 2. upgrade with migrations --------------------------------------------------------

AVAILABILITY = r"""
import json, sys, time
import httpx
gw, seconds = sys.argv[1], float(sys.argv[2])
http = httpx.Client(timeout=5)
def login():
    while True:
        try:
            r = http.post(f"{gw}/api/auth-service/login",
                          json={"username": "users-admin", "password": "users-admin"})
            if r.status_code == 200:
                return {"Authorization": "Bearer " + r.json()["access_token"]}
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
h = login()
end, i = time.time() + seconds, 0
while time.time() < end:
    i += 1
    op = "search" if i % 4 == 0 else "folder"
    url = (f"{gw}/api/search-service/search?q=rehearsal" if op == "search"
           else f"{gw}/api/folder-service/folders/root/children")
    t = time.time()
    detail = None
    try:
        r = http.get(url, headers=h)
        status = r.status_code
        if status != 200:
            detail = (r.headers.get("l5d-proxy-error") or "") + " " + r.text[:200]
    except httpx.HTTPError as e:
        status = type(e).__name__
        detail = str(e)[:200]
    if status == 401:
        h = login()
    print(json.dumps({"t": round(t, 2), "op": op, "status": status, "detail": detail,
                      "ms": round((time.time() - t) * 1000)}), flush=True)
    time.sleep(max(0, 0.5 - (time.time() - t)))
"""


def component_versions() -> dict[str, str]:
    out = sh(sys.executable, "scripts/versions.py", "list")
    return {
        parts[0]: parts[2]
        for parts in (line.split() for line in out.splitlines())
        if len(parts) >= 3 and parts[1] in ("service", "frontend")
    }


def deployed_images(ns: str, release: str) -> dict[str, str]:
    prefix = f"{release}-dms-"
    deployments = json.loads(kubectl("-n", ns, "get", "deploy", "-o", "json"))["items"]
    return {
        d["metadata"]["name"].removeprefix(prefix): d["spec"]["template"]["spec"]["containers"][0][
            "image"
        ]
        for d in deployments
        if d["metadata"]["name"].startswith(prefix)
    }


def start_availability(ns: str, release: str, image: str, seconds: int, meshed: bool = True) -> str:
    probe_ns = "ingress-nginx"  # allowed to reach the gateway (NetworkPolicy)
    if not kubectl("get", "namespace", probe_ns, check_rc=False).strip():
        kubectl("create", "namespace", probe_ns)
        created_namespaces.add(probe_ns)
    name = f"availability-{secrets.token_hex(3)}"
    gw = f"http://{release}-dms-gateway-service.{ns}.svc.cluster.local:8000"
    overrides = {
        "apiVersion": "v1",
        # Meshed, as an ingress controller in the mesh is: its proxy balances
        # per endpoint and stops using a pod as soon as it is terminating. A
        # plain client keeps its TCP connection to the pod it first reached
        # through the ClusterIP (see docs/operations/betrieb-kubernetes.md).
        "metadata": {"labels": {"og-doc-probe": "true"},
                     "annotations": {"linkerd.io/inject": "enabled"} if meshed else {}},
        "spec": {"containers": [{
            "name": "probe", "image": image, "imagePullPolicy": "IfNotPresent",
            "command": ["/app/.venv/bin/python", "-c", AVAILABILITY, gw, str(seconds)],
        }], "restartPolicy": "Never"},
    }  # fmt: skip
    kubectl("-n", probe_ns, "run", name, f"--image={image}", "--restart=Never",
            f"--overrides={json.dumps(overrides)}")  # fmt: skip
    for _ in range(60):
        if kubectl("-n", probe_ns, "get", "pod", name, "-o", "jsonpath={.status.phase}") in (
            "Running", "Succeeded"
        ):  # fmt: skip
            break
        time.sleep(1)
    return name


def availability_result(name: str, upgrade_start: float, upgrade_end: float) -> dict:
    log = kubectl("-n", "ingress-nginx", "logs", name, "-c", "probe")
    kubectl("-n", "ingress-nginx", "delete", "pod", name, "--wait=false", check_rc=False)
    calls = [json.loads(line) for line in log.splitlines() if line.startswith("{")]
    during = [c for c in calls if upgrade_start - 5 <= c["t"] <= upgrade_end + 5]
    failed = [c for c in during if c["status"] != 200]
    gap, last_good = 0.0, None
    for c in during:
        if c not in failed:
            if last_good is not None:
                gap = max(gap, c["t"] - last_good)
            last_good = c["t"]
    by_status: dict[str, int] = {}
    for c in during:
        by_status[str(c["status"])] = by_status.get(str(c["status"]), 0) + 1
    return {
        "requests": len(during),
        "failed": len(failed),
        "by_status": by_status,
        "longest_gap_seconds": round(gap, 1),
        "slowest_ms": max((c["ms"] for c in during), default=0),
        "first_failures": failed[:5],
    }


def migration_states(ns: str, release: str) -> dict[str, str]:
    """service -> its schema's last step (from /healthz)."""
    states = {}
    for name in deployed_images(ns, release):
        out = subprocess.run(
            ["kubectl", "-n", ns, "exec", f"deploy/{release}-dms-{name}", "--",
             "/app/.venv/bin/python", "-c",
             "import urllib.request,sys;sys.stdout.write(urllib.request.urlopen("
             "'http://localhost:8000/healthz',timeout=5).read().decode())"],
            capture_output=True, text=True, timeout=60,
        )  # fmt: skip
        try:
            schema = json.loads(out.stdout).get("schema") if out.returncode == 0 else None
        except ValueError:
            schema = None
        if schema:
            states[name] = (
                "pending" if schema.get("pending") else (schema.get("last_step") or "none")
            )
    return states


def new_table(ns: str, release: str) -> bool:
    """Whether P105-S63's table exists - added by monitoring-service 1.0.2 and
    created by its migration Job, before any new pod starts."""
    pod = primary(ns, release)
    out = kubectl("-n", ns, "exec", pod, "-c", "postgres", "--", "psql", "-d", "dms", "-tAc",
                  "SELECT to_regclass('monitoring.vulnerability_finding') IS NOT NULL")  # fmt: skip
    return out.strip() == "t"


def upgrade(ns: str, release: str) -> None:
    table_before = new_table(ns, release)
    versions = component_versions()
    images = deployed_images(ns, release)
    ours = {n: img for n, img in images.items() if img.startswith("dms/")}
    tags = {n: versions[n] for n in ours if n in versions}
    changed = {n: t for n, t in tags.items() if ours[n] != f"dms/{n}:{t}"}
    print(f"upgrade: {len(changed)} of {len(ours)} OG Doc images get a new tag", flush=True)
    for name, tag in tags.items():
        sh("docker", "tag", f"dms-{name}:latest", f"dms/{name}:{tag}")
    if changed:
        sh("kind", "load", "docker-image", "--name", CLUSTER,
           *[f"dms/{n}:{t}" for n, t in changed.items()], timeout=1800)  # fmt: skip
    TAGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    TAGS_FILE.write_text(
        "# Generated by scripts/k8s/rehearsal.py: component versions as image tags.\nservices:\n"
        + "".join(f'  {n}:\n    image:\n      tag: "{t}"\n' for n, t in sorted(tags.items()))
    )
    with_migrate = sorted(
        n for n in tags if (ROOT / f"services/{n}/src/{n.replace('-', '_')}/migrate.py").exists()
    )
    gateway_image = ours["gateway-service"]
    probe = start_availability(ns, release, gateway_image, seconds=1800)
    time.sleep(10)  # a baseline before the upgrade
    args = ["helm", "upgrade", release, "infra/k8s/dms", "-n", ns]
    for f in [*VALUES, str(TAGS_FILE.relative_to(ROOT))]:
        args += ["-f", f]
    args += [
        "--set", "storageService.encryption.currentKey=chart-2",
        "--set", "migrations.preUpgradeJob.enabled=true",
        "--set-json", f"migrations.preUpgradeJob.services={json.dumps(with_migrate)}",
        "--wait", "--timeout", "25m",
    ]  # fmt: skip
    t0 = time.time()
    out = subprocess.run(args, capture_output=True, text=True, timeout=1800, cwd=ROOT)
    t1 = time.time()
    check("helm upgrade with the pre-upgrade migration Jobs",
          out.returncode == 0, f"{t1 - t0:.0f} s, {len(with_migrate)} Jobs"
          + ("" if out.returncode == 0 else f": {out.stderr.strip()[-300:]}"))  # fmt: skip
    time.sleep(10)  # and a little after
    avail = availability_result(probe, t0, time.time())
    check("the API stayed available during the upgrade", avail["failed"] == 0,
          f"{avail['requests']} requests, {avail['failed']} failed, longest gap "
          f"{avail['longest_gap_seconds']} s")  # fmt: skip
    now = deployed_images(ns, release)
    stale = [n for n, t in tags.items() if now.get(n) != f"dms/{n}:{t}"]
    check("every Deployment runs its new tag", not stale, ", ".join(stale))
    states = migration_states(ns, release)
    pending = [n for n, s in states.items() if s in ("pending", "none")]
    check("every schema is on its last step after the upgrade", not pending and len(states) >= 25,
          f"{len(states)} schemas" + (f", pending: {pending}" if pending else ""))  # fmt: skip
    if table_before:
        print("note: monitoring.vulnerability_finding existed before (an earlier upgrade made it)")
    else:
        check("the new table of monitoring-service 1.0.2 was created by the upgrade",
              new_table(ns, release))  # fmt: skip
    report["upgrade"] = {
        "images_retagged": len(changed),
        "images": len(ours),
        "migration_jobs": len(with_migrate),
        "helm_seconds": round(t1 - t0, 1),
        "availability": avail,
        "schemas": len(states),
    }


def rolling_restart(ns: str, release: str) -> None:
    """Every OG Doc Deployment replaced once more while the API is polled - an
    upgrade as the next one will look, with the gateway already able to
    retry (an upgrade *to* that gateway still runs on the old one while the
    services roll)."""
    images = deployed_images(ns, release)
    ours = sorted(n for n, img in images.items() if img.startswith("dms/"))
    probe = start_availability(ns, release, images["gateway-service"], seconds=1200)
    time.sleep(10)
    t0 = time.time()
    for name in ours:
        kubectl("-n", ns, "rollout", "restart", f"deploy/{release}-dms-{name}")
    for name in ours:
        kubectl("-n", ns, "rollout", "status", f"deploy/{release}-dms-{name}", "--timeout=15m",
                timeout=1000)  # fmt: skip
    t1 = time.time()
    time.sleep(10)
    avail = availability_result(probe, t0, time.time())
    check("the API stayed available while every Deployment was replaced", avail["failed"] == 0,
          f"{len(ours)} Deployments in {t1 - t0:.0f} s, {avail['requests']} requests, "
          f"{avail['failed']} failed, longest gap {avail['longest_gap_seconds']} s")  # fmt: skip
    report["rolling_restart"] = {"deployments": len(ours), "seconds": round(t1 - t0, 1),
                                 "availability": avail}  # fmt: skip


# --- 3. reorganisation through a failover ------------------------------------------------


def primary(ns: str, release: str) -> str:
    return kubectl(
        "-n", ns, "get", "cluster.postgresql.cnpg.io", f"{release}-dms-pg", "-o",
        "jsonpath={.status.currentPrimary}",
    ).strip()  # fmt: skip


def reorg_through_failover(ns: str, release: str) -> None:
    state = json.loads((ROOT / "loadtest/results/reorg-volume-state.json").read_text())
    back = state.get("last_direction", "forward") == "forward"
    tmp = ROOT / "loadtest/results/rehearsal-reorg.json"
    tmp.unlink(missing_ok=True)
    cmd = [PY, "loadtest/reorg_volume.py", "run", "--report", str(tmp)]
    cmd += ["--back"] if back else []
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)  # fmt: skip
    lines: list[str] = []
    run_id: list[str] = []
    killed: dict = {}

    def reader() -> None:
        assert proc.stdout
        for line in proc.stdout:
            print("  reorg:", line.rstrip(), flush=True)
            lines.append(line)
            if m := re.match(r"run (\S+)", line):
                run_id.append(m.group(1))
            m = re.match(r"\s+(\d+(?:\.\d+)?) % ", line)
            if m and not killed and float(m.group(1)) >= 20:
                old = primary(ns, release)
                kubectl("-n", ns, "delete", "pod", old, "--grace-period=0", "--force",
                        check_rc=False)  # fmt: skip
                killed.update(at_percent=float(m.group(1)), pod=old, at=time.time())
                print(f"  killed the primary {old} at {m.group(1)} %", flush=True)

    t = threading.Thread(target=reader)
    t.start()
    proc.wait(timeout=3600)
    t.join()
    first_rc = proc.returncode
    retried = False
    final_rc = first_rc
    if first_rc != 0 and run_id:
        # Wait for the run's end (the watcher may have stopped early), then
        # start it again if items failed in the write pause: a second start
        # retries only those.
        ended = _run_call(run_id[0], "wait")
        print(f"  first pass ended: {ended}", flush=True)
        if ended == "completed_with_errors":
            retried = True
            print("  starting it again (retries the failed items):",
                  _run_call(run_id[0], "start"), flush=True)  # fmt: skip
        follow = subprocess.run(
            [PY, "loadtest/reorg_volume.py", "report", run_id[0], "--report", str(tmp)]
            + (["--back"] if back else []),
            cwd=ROOT, capture_output=True, text=True, timeout=3600,
        )  # fmt: skip
        print(follow.stdout[-1500:], flush=True)
        final_rc = follow.returncode
    runs = json.loads(tmp.read_text()) if tmp.exists() else []
    new_primary = primary(ns, release)
    check("the CloudNativePG primary was killed during the run",
          bool(killed) and new_primary != killed.get("pod"),
          f"{killed.get('pod')} at {killed.get('at_percent')} %, now {new_primary}")  # fmt: skip
    check("the reorganisation completed with correct samples", final_rc == 0,
          ("after one retry of the failed items" if retried else "without a retry")
          + (f"; first pass {runs[0]['items']}" if runs else ""))  # fmt: skip
    if final_rc == 0:
        state["last_direction"] = "back" if back else "forward"
        (ROOT / "loadtest/results/reorg-volume-state.json").write_text(json.dumps(state))
    report["reorganisation"] = {
        "direction": "back" if back else "forward",
        "primary_killed": {"pod": killed.get("pod"), "at_percent": killed.get("at_percent")},
        "new_primary": new_primary,
        "retried": retried,
        "passes": runs,
    }


RUN_CALL = r"""
import sys, time
sys.path.insert(0, "loadtest")
import reorg_volume as rv
run_id, what = sys.argv[1], sys.argv[2]
with rv.forwards("gateway-service") as url:
    gw = rv.Gateway(url)
    if what == "start":
        print(gw.call("POST", f"/runs/{run_id}/start").json().get("state"))
    else:
        while True:
            r = gw.call("GET", f"/runs/{run_id}")
            if r.status_code == 200 and r.json()["state"] not in ("queued", "running"):
                print(r.json()["state"])
                break
            time.sleep(10)
"""


def _run_call(run_id: str, what: str) -> str:
    """`start` a run again, or `wait` for its end, through the gateway as
    reorg-admin; returns the run's state."""
    out = subprocess.run([PY, "-c", RUN_CALL, run_id, what], cwd=ROOT, capture_output=True,
                         text=True, timeout=3600)  # fmt: skip
    return (out.stdout.strip().splitlines() or [out.stderr.strip()[-200:]])[-1]


# --- 4. encryption at rest ---------------------------------------------------------------


def encryption(ns: str, release: str) -> None:
    status = json.loads(
        kubectl("-n", ns, "exec", f"deploy/{release}-dms-storage-service", "-c", "storage-service",
                "--", "/app/.venv/bin/python", "-m", "storage_service.encryption_cli", "status")
    )  # fmt: skip
    check("every stored copy is encrypted with the current master key",
          status["enabled"] and status["plaintext"] == 0 and status["to_rewrap"] == 0
          and not status["missing_keys"],
          f"{status['copies_per_key']}, plaintext {status['plaintext']}")  # fmt: skip
    report["encryption"] = {k: status[k] for k in ("current_key", "copies_per_key", "plaintext",
                                                   "to_rewrap", "missing_keys")}  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--namespace", default="og-doc")
    parser.add_argument("--release", default="og")
    parser.add_argument("--skip-upgrade", action="store_true")
    parser.add_argument("--skip-reorg", action="store_true")
    parser.add_argument("--report", default=None, help="write the result as JSON to this file")
    a = parser.parse_args()
    t0 = time.monotonic()
    print("1. before", flush=True)
    smoke(a.namespace, a.release, "before")
    if not a.skip_upgrade:
        print("2. upgrade with migrations", flush=True)
        upgrade(a.namespace, a.release)
        print("2b. every Deployment replaced once more", flush=True)
        rolling_restart(a.namespace, a.release)
    if not a.skip_reorg:
        print("3. reorganisation through a database failover", flush=True)
        reorg_through_failover(a.namespace, a.release)
    print("4. encryption at rest", flush=True)
    encryption(a.namespace, a.release)
    print("5. after", flush=True)
    smoke(a.namespace, a.release, "after")
    for namespace in created_namespaces:
        kubectl("delete", "namespace", namespace, "--wait=false", check_rc=False)
    failed = [label for label, ok in results if not ok]
    report["checks"] = [{"check": label, "ok": ok} for label, ok in results]
    report["minutes"] = round((time.monotonic() - t0) / 60, 1)
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed in "
          f"{report['minutes']} min", flush=True)  # fmt: skip
    if a.report:
        Path(a.report).write_text(json.dumps(report, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
