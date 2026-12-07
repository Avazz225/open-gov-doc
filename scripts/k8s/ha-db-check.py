#!/usr/bin/env python3
"""Failover and point-in-time recovery of the CloudNativePG database, measured
(P105-S60, ADR 0289 Decision 4). Needs a release with
`postgresql.mode: cloudnativepg` and backup on (kind:
`DMS_K8S_HA_DB=1 scripts/k8s/kind-up.sh`).

    .venv/bin/python scripts/k8s/ha-db-check.py [--namespace og-doc] [--release og]
        [--skip-failover] [--skip-pitr] [--report docs/operations/ha-db-kind.json]

- **Failover:** a writer pod commits a row every 20 ms on the primary (through
  "<release>-dms-pg-rw") and logs each acknowledged commit; the primary pod is
  killed (`--force`, no shutdown). Reported: the write pause (RTO, last
  commit before the kill to the first one after), the rows acknowledged but
  missing afterwards (RPO), and when the cluster was back at full strength.
  Run once with the cluster as it is configured; switch synchronous
  replication on (`--set postgresql.cloudnativepg.synchronous.enabled=true`)
  and run again to compare.
- **Point-in-time recovery:** a row before and a row after a moment T, the
  WAL archived, then a second cluster restored from the backup to T: the
  first row must be there, the second not. Reported: how long the restore
  took. The restored cluster is removed again.

Measured on kind - one node, local disks - so the numbers show the
behaviour, not production capacity. The probe schema `ha_probe` is dropped
at the end.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

WRITER = r"""
import asyncio, json, os, sys, time
import asyncpg

RUN, SECONDS = sys.argv[1], float(sys.argv[2])

async def connect():
    return await asyncpg.connect(
        host=os.environ["PGHOST"], user=os.environ["PGUSER"], password=os.environ["PGPASSWORD"],
        database="dms", ssl="require", timeout=1, command_timeout=1,
    )

async def main():
    conn = await connect()
    await conn.execute("CREATE SCHEMA IF NOT EXISTS ha_probe")
    await conn.execute(
        "CREATE TABLE IF NOT EXISTS ha_probe.writes (run text, seq int, PRIMARY KEY (run, seq))"
    )
    seq, end = 0, time.time() + SECONDS
    while time.time() < end:
        seq += 1
        try:
            if conn is None or conn.is_closed():
                conn = await connect()
            await conn.execute("INSERT INTO ha_probe.writes VALUES ($1, $2)", RUN, seq)
            print(json.dumps({"ok": seq, "t": time.time()}), flush=True)
        except Exception as exc:
            print(json.dumps({"err": seq, "t": time.time(), "e": type(exc).__name__}), flush=True)
            try:
                if conn is not None:
                    conn.terminate()
            except Exception:
                pass
            conn = None
            await asyncio.sleep(0.1)
            continue
        await asyncio.sleep(0.02)

asyncio.run(main())
"""


def kubectl(*args: str, check: bool = True, timeout: float = 300, stdin: str | None = None) -> str:
    out = subprocess.run(
        ["kubectl", *args], capture_output=True, text=True, timeout=timeout, input=stdin
    )
    if check and out.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args[:4])}…: {out.stderr.strip()[:400]}")
    return out.stdout


class Cluster:
    def __init__(self, ns: str, release: str) -> None:
        self.ns, self.release = ns, release
        self.name = f"{release}-dms-pg"

    def get(self, name: str | None = None) -> dict:
        return json.loads(
            kubectl(
                "-n", self.ns, "get", "cluster.postgresql.cnpg.io", name or self.name, "-o", "json"
            )
        )

    def primary(self) -> str:
        return self.get()["status"]["currentPrimary"]

    def psql(self, sql: str, pod: str | None = None) -> str:
        return kubectl(
            "-n", self.ns, "exec", pod or self.primary(), "-c", "postgres", "--",
            "psql", "-d", "dms", "-Atc", sql,
        ).strip()  # fmt: skip

    def wait_healthy(self, name: str | None = None, timeout: float = 900) -> float:
        started = time.monotonic()
        while time.monotonic() - started < timeout:
            status = self.get(name).get("status", {})
            spec = self.get(name)["spec"]
            if (
                status.get("readyInstances") == spec["instances"]
                and status.get("phase") == "Cluster in healthy state"
            ):
                return time.monotonic() - started
            time.sleep(2)
        raise TimeoutError(f"{name or self.name} not healthy after {timeout} s")


def image_of(ns: str, release: str) -> str:
    deploy = json.loads(
        kubectl("-n", ns, "get", "deploy", f"{release}-dms-document-service", "-o", "json")
    )
    return deploy["spec"]["template"]["spec"]["containers"][0]["image"]


def failover(cluster: Cluster, image: str, seconds: float = 60, kill_after: float = 15) -> dict:
    run = f"f{int(time.time())}"
    pod = f"ha-writer-{run}"
    spec = cluster.get()["spec"]
    sync = bool(spec.get("postgresql", {}).get("synchronous"))
    overrides = {
        "apiVersion": "v1",
        "metadata": {"labels": {
            "app.kubernetes.io/instance": cluster.release, "app.kubernetes.io/name": "dms",
        }},
        "spec": {"restartPolicy": "Never", "containers": [{
            "name": "writer", "image": image, "imagePullPolicy": "IfNotPresent",
            "command": ["/app/.venv/bin/python", "-c", WRITER, run, str(seconds)],
            "env": [
                {"name": "PGHOST", "value": f"{cluster.name}-rw"},
                {"name": "PGUSER", "value": "dms"},
                {"name": "PGPASSWORD", "valueFrom": {"secretKeyRef": {
                    "name": f"{cluster.release}-dms-pg-app", "key": "password"}}},
            ],
        }]},
    }  # fmt: skip
    kubectl("-n", cluster.ns, "run", pod, f"--image={image}", "--restart=Never",
            f"--overrides={json.dumps(overrides)}")  # fmt: skip
    try:
        for _ in range(60):
            if (
                kubectl("-n", cluster.ns, "get", "pod", pod, "-o", "jsonpath={.status.phase}")
                == "Running"
            ):
                break
            time.sleep(1)
        time.sleep(kill_after)
        old = cluster.primary()
        killed_at = time.time()
        kubectl("-n", cluster.ns, "delete", "pod", old, "--grace-period=0", "--force", check=False)
        # The cluster's strength, polled from the kill on: when it dropped
        # below its instance count and when it was whole again.
        degraded_at = whole_at = None
        for _ in range(int(seconds) + 600):
            status = cluster.get().get("status", {})
            ready = status.get("readyInstances") == spec["instances"]
            now = time.time()
            if not ready and degraded_at is None:
                degraded_at = now
            if ready and degraded_at is not None and whole_at is None:
                whole_at = now
            phase = kubectl("-n", cluster.ns, "get", "pod", pod, "-o", "jsonpath={.status.phase}")
            if phase in ("Succeeded", "Failed") and (whole_at or degraded_at is None):
                break
            time.sleep(1)
        log = kubectl("-n", cluster.ns, "logs", pod)
    finally:
        kubectl("-n", cluster.ns, "delete", "pod", pod, "--wait=false", check=False)
    events = [json.loads(line) for line in log.splitlines() if line.startswith("{")]
    acked = [e for e in events if "ok" in e]
    # The write pause: the longest gap between two acknowledged commits (the
    # kill takes effect some seconds after `kubectl delete` returns).
    times = sorted(e["t"] for e in acked)
    gaps = [(b - a, a) for a, b in zip(times, times[1:], strict=False)]
    pause, pause_from = max(gaps) if gaps else (None, None)
    new = cluster.primary()
    cluster.wait_healthy()
    present = {
        int(x) for x in cluster.psql(f"SELECT seq FROM ha_probe.writes WHERE run = '{run}'").split()
    }
    lost = sorted(e["ok"] for e in acked if e["ok"] not in present)
    return {
        "synchronous": sync,
        "old_primary": old,
        "new_primary": new,
        "commits_acknowledged": len(acked),
        "failed_attempts": sum(1 for e in events if "err" in e),
        "write_pause_seconds": round(pause, 2) if pause is not None else None,
        "pause_began_after_kill_seconds": round(pause_from - killed_at, 2) if pause else None,
        "acknowledged_but_lost": len(lost),
        "back_to_full_strength_seconds": round(whole_at - killed_at, 1) if whole_at else None,
    }


def pitr(cluster: Cluster) -> dict:
    backups = json.loads(
        kubectl("-n", cluster.ns, "get", "backups.postgresql.cnpg.io", "-o", "json")
    )
    done = [b for b in backups["items"] if b.get("status", {}).get("phase") == "completed"]
    assert done, "no completed base backup - is postgresql.cloudnativepg.backup.enabled on?"
    cluster.psql("CREATE SCHEMA IF NOT EXISTS ha_probe")
    cluster.psql("CREATE TABLE IF NOT EXISTS ha_probe.marks (name text PRIMARY KEY)")
    cluster.psql("INSERT INTO ha_probe.marks VALUES ('before-T') ON CONFLICT DO NOTHING")
    time.sleep(3)
    target = cluster.psql(
        "SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US') || '+00'"
    )
    time.sleep(3)
    cluster.psql("INSERT INTO ha_probe.marks VALUES ('after-T') ON CONFLICT DO NOTHING")
    wal = cluster.psql("SELECT pg_walfile_name(pg_switch_wal())")
    for _ in range(120):
        archived = cluster.psql("SELECT coalesce(last_archived_wal, '') FROM pg_stat_archiver")
        if archived >= wal:
            break
        time.sleep(1)
    name = f"{cluster.name}-pitr"
    manifest = {
        "apiVersion": "postgresql.cnpg.io/v1",
        "kind": "Cluster",
        "metadata": {"name": name, "namespace": cluster.ns},
        "spec": {
            "instances": 1,
            "inheritedMetadata": {"labels": {
                "app.kubernetes.io/instance": cluster.release, "app.kubernetes.io/name": "dms",
            }},
            "storage": cluster.get()["spec"]["storage"],
            "bootstrap": {
                "recovery": {"source": "origin", "recoveryTarget": {"targetTime": target}},
            },
            "externalClusters": [{"name": "origin", "plugin": {
                "name": "barman-cloud.cloudnative-pg.io",
                "parameters": {
                    "barmanObjectName": f"{cluster.name}-backup", "serverName": cluster.name,
                },
            }}],
        },
    }  # fmt: skip
    # The chart's policy for the database pods covers its own cluster only.
    policy = json.loads(
        kubectl("-n", cluster.ns, "get", "networkpolicy", f"{cluster.name}-operator", "-o", "json",
                check=False) or "{}"
    )  # fmt: skip
    if policy:
        selector = {"matchLabels": {"cnpg.io/cluster": name}}
        policy = {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {"name": f"{name}-operator", "namespace": cluster.ns},
            "spec": {**policy["spec"], "podSelector": selector},
        }
        kubectl("apply", "-f", "-", stdin=json.dumps(policy))
    started = time.monotonic()
    kubectl("apply", "-f", "-", stdin=json.dumps(manifest))
    try:
        took = cluster.wait_healthy(name)
        pod = cluster.get(name)["status"]["currentPrimary"]
        marks = set(cluster.psql("SELECT name FROM ha_probe.marks", pod=pod).split())
        return {
            "target_time": target,
            "base_backups_available": len(done),
            "restore_seconds": round(time.monotonic() - started, 1),
            "until_healthy_seconds": round(took, 1),
            "row_before_target_present": "before-T" in marks,
            "row_after_target_absent": "after-T" not in marks,
        }
    finally:
        kubectl(
            "-n",
            cluster.ns,
            "delete",
            "cluster.postgresql.cnpg.io",
            name,
            "--wait=true",
            check=False,
        )
        kubectl("-n", cluster.ns, "delete", "pvc", "-l", f"cnpg.io/cluster={name}", check=False)
        kubectl("-n", cluster.ns, "delete", "networkpolicy", f"{name}-operator", check=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--namespace", default="og-doc")
    parser.add_argument("--release", default="og")
    parser.add_argument("--skip-failover", action="store_true")
    parser.add_argument("--skip-pitr", action="store_true")
    parser.add_argument("--report", default=None, help="append the result as JSON to this file")
    args = parser.parse_args()
    cluster = Cluster(args.namespace, args.release)
    cluster.wait_healthy(timeout=60)
    result: dict = {"measured_at": datetime.now(UTC).isoformat(timespec="seconds"), "on": "kind"}
    try:
        if not args.skip_failover:
            result["failover"] = failover(cluster, image_of(args.namespace, args.release))
        if not args.skip_pitr:
            result["pitr"] = pitr(cluster)
    finally:
        cluster.psql("DROP SCHEMA IF EXISTS ha_probe CASCADE")
    print(json.dumps(result, indent=2))
    if args.report:
        path = Path(args.report)
        runs = json.loads(path.read_text()) if path.exists() else []
        path.write_text(json.dumps([*runs, result], indent=2) + "\n")
    ok = (
        result.get("pitr", {}).get("row_before_target_present", True)
        and result.get("pitr", {}).get("row_after_target_absent", True)
        and result.get("failover", {}).get("write_pause_seconds", 0) is not None
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
