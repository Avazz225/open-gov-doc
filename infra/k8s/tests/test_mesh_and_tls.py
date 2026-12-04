"""Chart test for the operations hardening of P105-S57 (ADR 0289 Decision 2):
the mesh annotations and identities, the mesh's NetworkPolicy, and TLS to
PostgreSQL, NATS, MinIO and Keycloak - off by default, all on with
infra/k8s/kind/values-hardened.yaml. helm from Docker."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")
# kind's file on top of the chart defaults, with the NetworkPolicies on as on kind.
HARDENED = (CHART_DIR / "kind" / "values-hardened.yaml").read_text()
HARDENED += "networkPolicy:\n  enabled: true\n"


def _render(tmp_path: Path, values: str) -> subprocess.CompletedProcess:
    (tmp_path / "v.yaml").write_text(values)
    return subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/v:ro",
         HELM, "template", "r", "/charts/dms", "-n", "og", "-f", "/v/v.yaml"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip


def _docs(tmp_path: Path, values: str) -> list[dict]:
    out = _render(tmp_path, values)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def _by(docs, kind):
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == kind}


def _env(deployment) -> dict:
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    return {e["name"]: e.get("value") for e in container.get("env", [])}


def test_off_by_default(tmp_path):
    docs = _docs(tmp_path, "{}\n")
    deployments = _by(docs, "Deployment")
    for d in deployments.values():
        pod = d["spec"]["template"]
        assert "linkerd.io/inject" not in (pod["metadata"].get("annotations") or {})
        assert not pod["spec"].get("initContainers")
    env = _env(deployments["r-dms-document-service"])
    assert env["DMS_POSTGRES_DSN"].endswith("/dms") and "SSL_CERT_FILE" not in env
    assert "r-dms-mesh" not in _by(docs, "NetworkPolicy")
    assert not [s for s in _by(docs, "Secret") if "-tls-" in s]


def test_mesh_annotations_and_one_identity_per_service(tmp_path):
    docs = _docs(tmp_path, HARDENED)
    deployments = _by(docs, "Deployment")
    accounts = _by(docs, "ServiceAccount")
    for name in (
        "r-dms-document-service",
        "r-dms-gateway-service",
        "r-dms-keycloak",
        "r-dms-redis",
    ):
        pod = deployments[name]["spec"]["template"]
        assert pod["metadata"]["annotations"]["linkerd.io/inject"] == "enabled"
        assert pod["metadata"]["annotations"]["config.linkerd.io/skip-outbound-ports"] == "4222"
        assert pod["spec"]["serviceAccountName"] == name and name in accounts
    for name in ("r-dms-postgresql", "r-dms-nats", "r-dms-minio"):
        assert "annotations" not in deployments[name]["spec"]["template"]["metadata"]
    # An API token only where the Kubernetes API is used.
    assert accounts["r-dms-plugin-orchestration-service"]["automountServiceAccountToken"] is True
    assert accounts["r-dms-document-service"]["automountServiceAccountToken"] is False
    mesh = _by(docs, "NetworkPolicy")["r-dms-mesh"]["spec"]
    assert {p["port"] for p in mesh["egress"][0]["ports"]} == {8080, 8086, 8090}
    assert {p["port"] for p in mesh["ingress"][0]["ports"]} == {4190, 4191}


def test_tls_client_side(tmp_path):
    docs = _docs(tmp_path, HARDENED)
    deployments = _by(docs, "Deployment")
    env = _env(deployments["r-dms-document-service"])
    assert env["DMS_POSTGRES_DSN"].endswith("/dms?ssl=verify-full")
    assert env["DMS_NATS_URL"] == "tls://r-dms-nats:4222"
    assert env["PGSSLROOTCERT"] == "/og-doc-ca/ca.crt"
    assert env["SSL_CERT_FILE"] == env["AWS_CA_BUNDLE"] == "/og-doc-tls/ca-bundle.crt"
    init = deployments["r-dms-document-service"]["spec"]["template"]["spec"]["initContainers"][0]
    assert "/etc/ssl/certs/ca-certificates.crt /og-doc-ca/ca.crt" in init["command"][2]
    assert _env(deployments["r-dms-auth-service"])["DMS_KEYCLOAK_BASE_URL"] == (
        "https://r-dms-keycloak:8443"
    )
    secret = _by(docs, "Secret")["r-dms-storage-targets"]
    targets = json.loads(secret["stringData"]["targets"])
    assert targets[0]["endpoint_url"] == "https://r-dms-minio:9000"
    kc = _env(deployments["r-dms-keycloak"])
    assert "sslmode=verify-full&sslrootcert=/og-doc-ca/ca.crt" in kc["KC_DB_URL"]
    assert kc["KC_HTTP_ENABLED"] == "false"


def test_tls_server_side_and_generated_certificates(tmp_path):
    docs = _docs(tmp_path, HARDENED)
    deployments = _by(docs, "Deployment")
    pg = deployments["r-dms-postgresql"]["spec"]["template"]["spec"]
    assert "ssl=on" in pg["containers"][0]["args"]
    assert "hostssl all all all scram-sha-256" in pg["initContainers"][0]["command"][2]
    assert "--tls" in deployments["r-dms-nats"]["spec"]["template"]["spec"]["containers"][0]["args"]
    minio = deployments["r-dms-minio"]["spec"]["template"]["spec"]["containers"][0]
    assert (
        "--certs-dir" in minio["args"] and minio["readinessProbe"]["httpGet"]["scheme"] == "HTTPS"
    )
    secrets = _by(docs, "Secret")
    for component in ("ca", "postgres", "nats", "minio", "keycloak"):
        secret = secrets[f"r-dms-tls-{component}"]
        assert secret["metadata"]["annotations"]["helm.sh/hook"] == "pre-install,pre-upgrade"
    cert = base64.b64decode(secrets["r-dms-tls-postgres"]["data"]["tls.crt"])
    out = subprocess.run(
        ["openssl", "x509", "-noout", "-ext", "subjectAltName"], input=cert, capture_output=True
    )
    if out.returncode == 0:
        assert b"r-dms-postgresql.og.svc.cluster.local" in out.stdout


def test_existing_certificates_need_their_secrets(tmp_path):
    values = "tls:\n  certificates: existing\n  postgres: {enabled: true}\n"
    refused = _render(tmp_path, values)
    assert refused.returncode != 0 and "ExistingSecret" in refused.stderr
    ok = _docs(
        tmp_path,
        "tls:\n  certificates: existing\n  ca: {existingSecret: my-ca}\n"
        "  postgres: {enabled: true, serverExistingSecret: my-pg}\n",
    )
    assert not [s for s in _by(ok, "Secret") if "-tls-" in s]
    pg = _by(ok, "Deployment")["r-dms-postgresql"]["spec"]["template"]["spec"]
    assert {v["name"]: v for v in pg["volumes"]}["tls-src"]["secret"]["secretName"] == "my-pg"


def test_an_unknown_mesh_provider_is_refused(tmp_path):
    out = _render(tmp_path, "mesh: {enabled: true, provider: consul}\n")
    assert out.returncode != 0 and "linkerd or istio" in out.stderr


def test_envelope_encryption_keys(tmp_path):
    """P105-S58 (ADR 0289 Decision 3): off by default; on, storage-service
    reads its master keys from a mounted secret - generated once and kept, or
    the operator's own with its current key id."""
    off = _by(_docs(tmp_path, "{}\n"), "Deployment")["r-dms-storage-service"]
    assert "DMS_ENCRYPTION_KEYS_FILE" not in _env(off)
    docs = _docs(tmp_path, "storageService:\n  encryption:\n    enabled: true\n")
    storage = _by(docs, "Deployment")["r-dms-storage-service"]
    env = _env(storage)
    assert env["DMS_ENCRYPTION_KEYS_FILE"] == "/etc/og-doc/encryption/keys.json"
    assert env["DMS_ENCRYPTION_CURRENT_KEY"] == "chart-1"
    secret = _by(docs, "Secret")["r-dms-storage-encryption"]
    assert secret["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"
    keys = json.loads(base64.b64decode(secret["data"]["keys.json"]))
    assert len(base64.b64decode(keys["chart-1"])) == 32
    volumes = {v["name"]: v for v in storage["spec"]["template"]["spec"]["volumes"]}
    assert volumes["encryption-keys"]["secret"]["secretName"] == "r-dms-storage-encryption"
    # Only storage-service gets the keys.
    document = _by(docs, "Deployment")["r-dms-document-service"]
    assert "DMS_ENCRYPTION_KEYS_FILE" not in _env(document)
    refused = _render(
        tmp_path, "storageService:\n  encryption: {enabled: true, existingSecret: k}\n"
    )
    assert refused.returncode != 0 and "currentKey" in refused.stderr
    own = _docs(
        tmp_path,
        "storageService:\n  encryption: {enabled: true, existingSecret: k, currentKey: 2026-12}\n",
    )
    assert "r-dms-storage-encryption" not in _by(own, "Secret")
    assert _env(_by(own, "Deployment")["r-dms-storage-service"])["DMS_ENCRYPTION_CURRENT_KEY"] == (
        "2026-12"
    )


def test_the_encryption_cronjob(tmp_path):
    """P105-S59: only with the encryption on; time-boxed runs of the job."""
    assert "r-dms-storage-encryption" not in _by(_docs(tmp_path, "{}\n"), "CronJob")
    docs = _docs(tmp_path, "storageService:\n  encryption:\n    enabled: true\n")
    job = _by(docs, "CronJob")["r-dms-storage-encryption"]
    container = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]
    assert (
        "/encryption/process-pending?limit=${LIMIT}&max_seconds=${MAX_SECONDS}"
        in (container["command"][2])
    )
    env = {e["name"]: e["value"] for e in container["env"]}
    assert env["MAX_SECONDS"] == "240" and env["PRINCIPAL"] == "system:storage-replication-cronjob"
    assert job["spec"]["concurrencyPolicy"] == "Forbid"
