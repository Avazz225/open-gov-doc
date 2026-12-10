"""Chart test for `postgresql.mode` (P105-S60, ADR 0289 Decision 4): bundled,
CloudNativePG or external, and what the CloudNativePG cluster gets - roles,
schemas, labels for the NetworkPolicies, TLS and backup. helm from Docker."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")
CNPG = "postgresql:\n  mode: cloudnativepg\n"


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


def test_the_mode_defaults_to_enabled_and_is_validated(tmp_path):
    bundled = _docs(tmp_path, "{}\n")
    assert "r-dms-postgresql" in _by(bundled, "Deployment")
    assert not _by(bundled, "Cluster")
    external = _docs(
        tmp_path,
        "postgresql:\n  enabled: false\n  external:\n    host: db.example\n"
        "    database: dms\n    username: dms\n    existingSecret: pg\n",
    )
    assert "r-dms-postgresql" not in _by(external, "Deployment")
    env = _env(_by(external, "Deployment")["r-dms-folder-service"])
    assert "@db.example:5432/dms" in env["DMS_POSTGRES_DSN"]
    refused = _render(tmp_path, "postgresql:\n  mode: galera\n")
    assert refused.returncode != 0 and "bundled, cloudnativepg or external" in refused.stderr


def test_cloudnativepg_cluster_roles_and_schemas(tmp_path):
    docs = _docs(tmp_path, CNPG)
    assert "r-dms-postgresql" not in _by(docs, "Deployment")  # no bundled instance
    cluster = _by(docs, "Cluster")["r-dms-pg"]["spec"]
    assert cluster["instances"] == 3
    assert cluster["inheritedMetadata"]["labels"]["app.kubernetes.io/instance"] == "r"
    roles = {r["name"]: r for r in cluster["managed"]["roles"]}
    # 32 since P108-S8: contact-service (P108-S4) was missing here.
    assert len(roles) == 32 and roles["svc_document"]["login"] is True
    assert roles["svc_contact"]["passwordSecret"]["name"].endswith("pg-role-contact")
    assert roles["svc_document"]["passwordSecret"]["name"] == "r-dms-pg-role-document"
    sql = cluster["bootstrap"]["initdb"]["postInitApplicationSQL"]
    assert 'CREATE SCHEMA IF NOT EXISTS "document" AUTHORIZATION "svc_document"' in sql
    assert 'REVOKE CONNECT ON DATABASE "dms" FROM PUBLIC' in sql
    assert cluster["bootstrap"]["initdb"]["secret"]["name"] == "r-dms-pg-app"
    assert "synchronous" not in cluster["postgresql"] and "plugins" not in cluster
    # Services on the primary's service, each with its role's secret.
    deployment = _by(docs, "Deployment")["r-dms-document-service"]
    assert "@r-dms-pg-rw:5432/dms" in _env(deployment)["DMS_POSTGRES_DSN"]
    secret_ref = next(
        e for e in deployment["spec"]["template"]["spec"]["containers"][0]["env"]
        if e["name"] == "DMS_POSTGRES_PASSWORD"
    )  # fmt: skip
    assert secret_ref["valueFrom"]["secretKeyRef"]["name"] == "r-dms-pg-role-document"
    secrets = _by(docs, "Secret")
    role_secret = secrets["r-dms-pg-role-document"]
    assert role_secret["type"] == "kubernetes.io/basic-auth"
    assert role_secret["stringData"]["username"] == "svc_document"
    assert role_secret["stringData"]["password"] == role_secret["stringData"]["postgres-password"]
    assert secrets["r-dms-pg-app"]["stringData"]["username"] == "dms"


def test_cloudnativepg_synchronous_tls_backup_and_policies(tmp_path):
    values = (
        CNPG + "  cloudnativepg:\n    synchronous:\n      enabled: true\n"
        "    backup:\n      enabled: true\n"
        "tls:\n  postgres: {enabled: true}\n  minio: {enabled: true}\n"
        "networkPolicy:\n  enabled: true\n"
    )
    docs = _docs(tmp_path, values)
    cluster = _by(docs, "Cluster")["r-dms-pg"]["spec"]
    assert cluster["postgresql"]["synchronous"] == {
        "method": "any", "number": 1, "dataDurability": "required",
    }  # fmt: skip
    assert cluster["postgresql"]["pg_hba"] == ["hostnossl all all all reject"]
    assert cluster["plugins"][0]["parameters"]["barmanObjectName"] == "r-dms-pg-backup"
    store = _by(docs, "ObjectStore")["r-dms-pg-backup"]["spec"]["configuration"]
    assert store["endpointURL"] == "https://r-dms-minio:9000"
    assert store["endpointCA"] == {"name": "r-dms-tls-ca", "key": "ca.crt"}
    assert _by(docs, "ScheduledBackup")["r-dms-pg-daily"]["spec"]["method"] == "plugin"
    # Clients verify against the operator's CA.
    env = _env(_by(docs, "Deployment")["r-dms-document-service"])
    assert env["PGSSLROOTCERT"] == "/og-doc-pg-ca/ca.crt"
    assert env["DMS_POSTGRES_DSN"].endswith("?ssl=verify-full")
    kc = _env(_by(docs, "Deployment")["r-dms-keycloak"])
    assert "sslrootcert=/og-doc-pg-ca/ca.crt" in kc["KC_DB_URL"]
    policy = _by(docs, "NetworkPolicy")["r-dms-pg-operator"]["spec"]
    assert policy["podSelector"]["matchLabels"] == {"cnpg.io/cluster": "r-dms-pg"}
    # The bundled database's certificate isn't generated in this mode.
    assert "r-dms-tls-postgres" not in _by(docs, "Secret")


def test_backup_to_another_store_needs_its_credentials(tmp_path):
    values = (
        CNPG + "  cloudnativepg:\n    backup:\n      enabled: true\nminio:\n  existingSecret: m\n"
    )
    refused = _render(tmp_path, values)
    assert refused.returncode != 0 and "s3ExistingSecret" in refused.stderr
