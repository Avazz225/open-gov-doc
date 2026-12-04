"""Chart test for the pre-upgrade migration Jobs (P105-S54, ADR 0260): off by
default; when on, one Helm hook Job per listed service with the service's
image, its `migrate` module and its contract gate. helm from Docker."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")


def _jobs(tmp_path: Path, values: str) -> list[dict]:
    (tmp_path / "v.yaml").write_text(values)
    out = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/v:ro",
         HELM, "template", "r", "/charts/dms", "-f", "/v/v.yaml"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d and d["kind"] == "Job"]


def test_no_migration_jobs_by_default(tmp_path):
    assert [j for j in _jobs(tmp_path, "{}\n") if j["metadata"]["name"].endswith("-migrate")] == []


def test_one_pre_upgrade_job_per_listed_service(tmp_path):
    values = (
        "migrations:\n  preUpgradeJob:\n    enabled: true\n"
        "    services: [document-service, folder-service, no-such-service]\n"
        "  contractUpTo:\n    document-service: document-0042\n"
    )
    jobs = {j["metadata"]["name"]: j for j in _jobs(tmp_path, values)}
    assert set(jobs) == {"r-dms-document-service-migrate", "r-dms-folder-service-migrate"}
    job = jobs["r-dms-document-service-migrate"]
    assert job["metadata"]["annotations"]["helm.sh/hook"] == "pre-upgrade"
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["command"] == ["/app/.venv/bin/python", "-m", "document_service.migrate"]
    assert "document-service" in container["image"]
    env = {e["name"]: e for e in container["env"]}
    assert env["DMS_SCHEMA_CONTRACT_UP_TO"]["value"] == "document-0042"
    assert "DMS_POSTGRES_DSN" in env and "DMS_POSTGRES_PASSWORD" in env
    folder_env = {
        e["name"]: e
        for e in jobs["r-dms-folder-service-migrate"]["spec"]["template"]["spec"]["containers"][0][
            "env"
        ]
    }
    assert folder_env["DMS_SCHEMA_CONTRACT_UP_TO"]["value"] == ""
    # Within the release, so its NetworkPolicy lets it reach the database.
    labels = job["spec"]["template"]["metadata"]["labels"]
    assert labels["app.kubernetes.io/instance"] == "r"
