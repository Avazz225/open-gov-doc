#!/usr/bin/env python3
"""Smoke check of an OG Doc release on Kubernetes (P105-S56, ADR 0289): the
first real install on kind (scripts/k8s/kind-up.sh) and any later one.

    .venv/bin/python scripts/k8s/smoke-check.py [--namespace og-doc] [--release og] [--hardened]

Three parts (four with --hardened), each line ok/FAIL, exit code 1 on any
failure:

1. Workloads: every Deployment of the release is available, and every
   service with its own schema reports its migration state in /healthz
   (ADR 0260: last step, nothing pending).
2. API through the gateway (a `kubectl port-forward`): sign-in as the
   technical account, a folder, an upload, the download of the same bytes,
   full-text search finding it; the probe folder and document are removed.
3. NetworkPolicies, enforced (Calico on kind): probe pods outside the
   release reach neither PostgreSQL nor the gateway; one in the ingress
   namespace reaches the gateway but not PostgreSQL; one carrying the
   release's labels reaches PostgreSQL (control) but not the internet. The
   probe pods (and the probe namespaces) are removed again.
4. `--hardened` (P105-S57, a release with kind/values-hardened.yaml): every
   edge between the release's meshed pods is mutual TLS with the two
   services' own identities (`linkerd viz edges`); every service connection
   to PostgreSQL uses TLS (pg_stat_ssl), every NATS client too (/connz);
   MinIO and Keycloak answer over HTTPS with the release's CA, and their
   plain ports are closed; storage-service encrypts at rest (P105-S58): the
   probe document lies in MinIO as ciphertext with the format header, and
   its copies carry the current master key.

Needs kubectl on the PATH with the cluster as current context; the probe
pods use the release's gateway image, which is already on the node.
"""

from __future__ import annotations

import argparse
import json
import secrets
import socket
import subprocess
import sys
import time

import httpx

results: list[tuple[str, bool]] = []
# The probe document's unique word, for the encryption-at-rest check.
probe_token: dict[str, str] = {}


def check(label: str, ok: bool, detail: str = "") -> None:
    results.append((label, ok))
    print(("ok   " if ok else "FAIL ") + label + (f": {detail}" if detail else ""), flush=True)


def postgres_target(ns: str, release: str) -> tuple[str, list[str]]:
    """(service host, kubectl exec prefix for psql) - the bundled instance
    or, with postgresql.mode=cloudnativepg (P105-S60), the CloudNativePG
    cluster's primary."""
    cluster = f"{release}-dms-pg"
    primary = kubectl(
        "-n", ns, "get", "cluster.postgresql.cnpg.io", cluster, "-o",
        "jsonpath={.status.currentPrimary}", check_rc=False,
    ).strip()  # fmt: skip
    if primary:
        return f"{cluster}-rw", ["-n", ns, "exec", primary, "-c", "postgres", "--", "psql"]
    return f"{release}-dms-postgresql", [
        "-n", ns, "exec", f"deploy/{release}-dms-postgresql", "-c", "postgresql", "--", "psql",
        "-U", "dms",
    ]  # fmt: skip


def kubectl(*args: str, timeout: float = 120, check_rc: bool = True) -> str:
    out = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=timeout)
    if check_rc and out.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {out.stderr.strip()[:300]}")
    return out.stdout


# --- 1. workloads ----------------------------------------------------------------


def check_workloads(ns: str, release: str) -> str:
    deployments = json.loads(
        kubectl(
            "-n", ns, "get", "deploy", "-l", f"app.kubernetes.io/instance={release}", "-o", "json"
        )
    )["items"]
    unavailable = [
        d["metadata"]["name"]
        for d in deployments
        if (d["status"].get("availableReplicas") or 0) < (d["spec"].get("replicas") or 0)
    ]
    check(f"all {len(deployments)} Deployments available", not unavailable, ", ".join(unavailable))
    schemas, missing = {}, []
    for d in deployments:
        name = d["metadata"]["name"]
        container = d["spec"]["template"]["spec"]["containers"][0]
        if not any(p.get("containerPort") == 8000 for p in container.get("ports", [])):
            continue
        out = subprocess.run(
            ["kubectl", "-n", ns, "exec", f"deploy/{name}", "--", "/app/.venv/bin/python", "-c",
             "import urllib.request,sys;sys.stdout.write(urllib.request.urlopen("
             "'http://localhost:8000/healthz',timeout=5).read().decode())"],
            capture_output=True, text=True, timeout=60,
        )  # fmt: skip
        if out.returncode != 0:
            continue  # a UI or a third-party image: no Python service
        try:
            schema = json.loads(out.stdout).get("schema")
        except ValueError:
            continue
        if schema is None:
            missing.append(name)
        elif schema.get("last_step"):
            schemas[name] = schema
    check(
        "every service with its own schema reports its migration state",
        len(schemas) >= 25 and all(not s.get("pending_contract") for s in schemas.values()),
        f"{len(schemas)} schemas, last steps e.g. "
        + ", ".join(sorted(s["last_step"] for s in schemas.values())[:3]),
    )
    return next(
        d["spec"]["template"]["spec"]["containers"][0]["image"]
        for d in deployments
        if d["metadata"]["name"].endswith("-gateway-service")
    )


# --- 2. API ------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_api(ns: str, release: str, *, at_rest: bool = False) -> None:
    port = _free_port()
    forward = subprocess.Popen(
        ["kubectl", "-n", ns, "port-forward", f"svc/{release}-dms-gateway-service", f"{port}:8000"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip
    base = f"http://127.0.0.1:{port}/api"
    http = httpx.Client(timeout=60)
    try:
        for _ in range(30):
            try:
                http.get(f"http://127.0.0.1:{port}/healthz")
                break
            except httpx.TransportError:
                time.sleep(1)
        r = http.post(
            f"{base}/auth-service/login",
            json={"username": "users-admin", "password": "users-admin"},
        )
        check("sign-in through the gateway", r.status_code == 200, f"HTTP {r.status_code}")
        if r.status_code != 200:
            return
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        token = f"kindsmoke{secrets.token_hex(5)}"
        probe_token["value"] = token
        for _ in range(30):
            folder = http.post(
                f"{base}/folder-service/folders", headers=h, json={"name": f"Smoke {token}"}
            )
            if folder.status_code == 201:
                break
            time.sleep(2)
        check("create a folder", folder.status_code == 201, f"HTTP {folder.status_code}")
        if folder.status_code != 201:
            return
        folder_id = folder.json()["id"]
        content = f"Bescheid {token}\n".encode()
        doc = http.post(
            f"{base}/document-service/documents",
            headers=h,
            data={"title": f"Smoke {token}", "folder_id": folder_id},
            files={"file": ("smoke.txt", content, "text/plain")},
            timeout=120,
        )
        check("upload a document", doc.status_code == 201, f"HTTP {doc.status_code}")
        if doc.status_code == 201:
            doc_id = doc.json()["id"]
            got = http.get(f"{base}/document-service/documents/{doc_id}/content", headers=h)
            check(
                "download returns the same bytes (storage-service, MinIO)",
                got.status_code == 200 and got.content == content,
                f"HTTP {got.status_code}, {len(got.content)} bytes",
            )
            found = False
            for _ in range(45):
                s = http.get(f"{base}/search-service/search", headers=h, params={"q": token})
                if doc_id in s.text:
                    found = True
                    break
                time.sleep(2)
            check("full-text search finds it (NATS, search-service)", found)
            if at_rest:  # while the probe document is still there
                check_encryption_at_rest(ns, release)
            http.delete(f"{base}/document-service/documents/{doc_id}", headers=h)
        http.delete(f"{base}/folder-service/folders/{folder_id}", headers=h)
    finally:
        http.close()
        forward.terminate()


# --- 3. NetworkPolicies --------------------------------------------------------------

PROBE = (
    "import socket,sys\n"
    "for host, port in [a.split(':') for a in sys.argv[1:]]:\n"
    "    s = socket.socket(); s.settimeout(4)\n"
    "    try:\n"
    "        s.connect((host, int(port))); print(host, port, 'open')\n"
    "    except OSError as e:\n"
    "        print(host, port, 'closed', type(e).__name__)\n"
    "    finally:\n"
    "        s.close()\n"
)


def _probe(ns: str, image: str, labels: dict[str, str], targets: list[str]) -> dict[str, bool]:
    name = f"np-probe-{secrets.token_hex(3)}"
    overrides = {
        "apiVersion": "v1",
        "metadata": {"labels": {**labels, "og-doc-probe": "true"}},
        "spec": {"containers": [{
            "name": "probe", "image": image, "imagePullPolicy": "IfNotPresent",
            "command": ["/app/.venv/bin/python", "-c", PROBE, *targets],
        }], "restartPolicy": "Never"},
    }  # fmt: skip
    kubectl("-n", ns, "run", name, f"--image={image}", "--restart=Never",
            f"--overrides={json.dumps(overrides)}")  # fmt: skip
    try:
        for _ in range(90):
            phase = kubectl("-n", ns, "get", "pod", name, "-o", "jsonpath={.status.phase}")
            if phase in ("Succeeded", "Failed"):
                break
            time.sleep(1)
        log = kubectl("-n", ns, "logs", name)
    finally:
        kubectl("-n", ns, "delete", "pod", name, "--wait=false", check_rc=False)
    reached = {}
    for line in log.splitlines():
        host, port, state = line.split()[:3]
        reached[f"{host}:{port}"] = state == "open"
    return reached


def check_network_policies(ns: str, release: str, image: str) -> None:
    pg = f"{postgres_target(ns, release)[0]}.{ns}.svc.cluster.local:5432"
    gw = f"{release}-dms-gateway-service.{ns}.svc.cluster.local:8000"
    outside = "og-doc-np-probe"
    ingress = "ingress-nginx"
    created = []
    for extra in (outside, ingress):
        if kubectl("get", "namespace", extra, check_rc=False).strip() == "":
            kubectl("create", "namespace", extra)
            created.append(extra)
    try:
        r = _probe(outside, image, {}, [pg, gw])
        check("a pod in another namespace reaches neither PostgreSQL nor the gateway",
              r == {pg: False, gw: False}, str(r))  # fmt: skip
        r = _probe(ns, image, {}, [pg, gw])
        check("a pod in the namespace without the release's labels reaches neither",
              r == {pg: False, gw: False}, str(r))  # fmt: skip
        r = _probe(ingress, image, {}, [gw, pg])
        check("the ingress namespace reaches the gateway, not PostgreSQL",
              r == {gw: True, pg: False}, str(r))  # fmt: skip
        member = {"app.kubernetes.io/instance": release, "app.kubernetes.io/name": "dms"}
        r = _probe(ns, image, member, [pg, "1.1.1.1:443"])
        check("control: a pod with the release's labels reaches PostgreSQL, not the internet",
              r == {pg: True, "1.1.1.1:443": False}, str(r))  # fmt: skip
    finally:
        for extra in created:
            kubectl("delete", "namespace", extra, "--wait=false", check_rc=False)


# --- 4. mesh and TLS ------------------------------------------------------------------

# Outside the mesh, with TLS of their own (checked below); NATS bypasses the proxy.
OWN_TLS = ("postgresql", "pg-", "minio")


def check_hardened(ns: str, release: str) -> None:
    prefix = f"{release}-dms-"
    edges = json.loads(
        subprocess.run(
            ["linkerd", "viz", "edges", "deploy", "-n", ns, "-o", "json"],
            capture_output=True, text=True, timeout=60,
        ).stdout or "[]"
    )  # fmt: skip
    inner = [
        e for e in edges
        if e["src_namespace"] == ns and e["dst_namespace"] == ns
        and not e["dst"].removeprefix(prefix).startswith(OWN_TLS)
        # A pod calling itself through its Service never leaves the pod.
        and not (e["src"] == e["dst"] and e["no_tls_reason"] == "Loopback")
    ]  # fmt: skip
    plain = [f"{e['src']}->{e['dst']}" for e in inner if e["no_tls_reason"]]
    wrong_id = [
        f"{e['src']}->{e['dst']}"
        for e in inner
        if e["client_id"] != f"{e['src']}.{ns}" or e["server_id"] != f"{e['dst']}.{ns}"
    ]
    check(
        "every edge between the release's meshed pods is mTLS",
        len(inner) >= 50 and not plain,
        f"{len(inner)} edges" + (f", plain: {plain[:5]}" if plain else ""),
    )
    check(
        "each side of every edge has its own service identity",
        not wrong_id,
        f"e.g. {inner[0]['client_id']} -> {inner[0]['server_id']}" if inner else "no edges",
    )
    check(
        "gateway-service reaches Redis (no TLS of its own) over mTLS",
        any(e["dst"] == f"{prefix}redis" and not e["no_tls_reason"] for e in edges),
    )

    psql = postgres_target(ns, release)[1]
    rows = kubectl(
        *psql, "-d", "dms", "-Atc",
        "SELECT a.usename, s.ssl FROM pg_stat_ssl s JOIN pg_stat_activity a USING (pid) "
        "WHERE a.client_addr IS NOT NULL AND a.backend_type = 'client backend'",
    ).split()  # fmt: skip
    plain_pg = sorted({r.split("|")[0] for r in rows if r.endswith("|f")})
    check(
        "every network connection to PostgreSQL uses TLS",
        len(rows) >= 30 and not plain_pg,
        f"{len(rows)} connections" + (f", plain: {plain_pg}" if plain_pg else ""),
    )
    # One server, or every server of a NATS cluster (P106-S5c): the clients
    # spread over them.
    nats_pods = kubectl(
        "-n", ns, "get", "pods", "-l", "app.kubernetes.io/component=nats", "-o",
        "jsonpath={.items[*].metadata.name}",
    ).split()  # fmt: skip
    conns = []
    for pod in nats_pods:
        connz = json.loads(
            kubectl(
                "-n",
                ns,
                "exec",
                pod,
                "--",
                "wget",
                "-qO-",
                "http://localhost:8222/connz?limit=1000",
            )  # fmt: skip
        )
        conns += connz.get("connections", [])
    check(
        "every NATS client uses TLS",
        len(conns) >= 20 and all(c.get("tls_version") for c in conns),
        f"{len(conns)} connections, {sorted({c.get('tls_version') for c in conns})}",
    )

    probe = (
        "import sys,urllib.request\n"
        "def get(u):\n"
        "    try:\n"
        "        return urllib.request.urlopen(u, timeout=8).status\n"
        "    except Exception as e:\n"
        "        return type(e).__name__\n"
        "m, k = sys.argv[1], sys.argv[2]\n"
        "print(get(f'https://{m}:9000/minio/health/live'), get(f'http://{m}:9000/minio/health/live'),"
        " get(f'https://{k}:8443/realms/master'), get(f'http://{k}:8080/realms/master'))\n"
    )
    out = kubectl(
        "-n", ns, "exec", f"deploy/{prefix}storage-service", "-c", "storage-service", "--",
        "/app/.venv/bin/python", "-c", probe, f"{prefix}minio", f"{prefix}keycloak",
    ).split()  # fmt: skip
    check(
        "MinIO answers over HTTPS with the release's CA, not over HTTP",
        len(out) == 4 and out[0] == "200" and out[1] != "200",
        " ".join(out[:2]),
    )
    check(
        "Keycloak answers over HTTPS on 8443; its HTTP port is closed",
        # A request, not a TCP connect: from a meshed pod the local proxy
        # accepts any connection.
        len(out) == 4 and out[2] == "200" and out[3] != "200",
        " ".join(out[2:]),
    )


RAW_OBJECT = """
import asyncio, json, os, sys
import aioboto3

async def main():
    target = next(t for t in json.loads(os.environ["DMS_TARGETS"]) if t["type"] == "s3")
    session = aioboto3.Session()
    async with session.client(
        "s3", endpoint_url=target["endpoint_url"], aws_access_key_id=target["access_key"],
        aws_secret_access_key=target["secret_key"], region_name=target["region"],
    ) as s3:
        newest = None
        async for page in s3.get_paginator("list_objects_v2").paginate(Bucket=target["bucket"]):
            for obj in page.get("Contents", []):
                if not obj["Key"].startswith("__") and (
                    newest is None or obj["LastModified"] > newest["LastModified"]
                ):
                    newest = obj
        got = await s3.get_object(Bucket=target["bucket"], Key=newest["Key"])
        body = await got["Body"].read()
        magic = body[:8].decode("latin-1")
        print(json.dumps({"magic": magic, "token": sys.argv[1].encode() in body}))

asyncio.run(main())
"""


def check_encryption_at_rest(ns: str, release: str) -> None:
    prefix = f"{release}-dms-"
    status = json.loads(
        kubectl(
            "-n",
            ns,
            "exec",
            f"deploy/{prefix}storage-service",
            "-c",
            "storage-service",
            "--",
            "/app/.venv/bin/python",
            "-c",
            "import urllib.request,sys;sys.stdout.write(urllib.request.urlopen("
            "'http://localhost:8000/encryption/status',timeout=10).read().decode())",
        )  # fmt: skip
    )
    current = status.get("current_key")
    check(
        "storage-service encrypts new objects (envelope encryption)",
        status.get("enabled") and status["copies_per_key"].get(current, 0) >= 1
        and not status["missing_keys"],
        f"current {current}, copies {status.get('copies_per_key')}",
    )  # fmt: skip
    token = probe_token.get("value")
    if not token:
        check("the probe document lies encrypted in MinIO", False, "no probe document")
        return
    raw = json.loads(
        kubectl(
            "-n",
            ns,
            "exec",
            f"deploy/{prefix}storage-service",
            "-c",
            "storage-service",
            "--",
            "/app/.venv/bin/python",
            "-c",
            RAW_OBJECT,
            token,
        )  # fmt: skip
    )
    check(
        "the probe document lies in MinIO as ciphertext, not as plaintext",
        raw["magic"] == "OGDOCENC" and not raw["token"],
        str(raw),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--namespace", default="og-doc")
    parser.add_argument("--release", default="og")
    parser.add_argument("--skip-network", action="store_true", help="without the probe pods")
    parser.add_argument("--hardened", action="store_true", help="mesh and TLS checks (P105-S57)")
    args = parser.parse_args()
    image = check_workloads(args.namespace, args.release)
    check_api(args.namespace, args.release, at_rest=args.hardened)
    if not args.skip_network:
        check_network_policies(args.namespace, args.release, image)
    if args.hardened:
        check_hardened(args.namespace, args.release)
    failed = [label for label, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
