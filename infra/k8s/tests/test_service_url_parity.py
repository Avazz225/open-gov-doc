"""Chart test (P105-S56): every service URL a service gets in
infra/docker-compose.yml, it also gets from the chart. The first real install
(kind) found 14 services short of one, ocr-service crashing for want of
workflow-service, and every pod polling localhost for its sensor
configuration. helm and `docker compose config` from Docker."""

from __future__ import annotations

import collections
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
REPO = CHART_DIR.parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")

# Public browser addresses, not service URLs: they depend on the
# installation's ingress and stay optional values (`services.<name>.env`).
# The platform Keycloak of fleet-management is the operator's own (a
# different namespace or installation), set per platform the same way.
PUBLIC = {
    "DMS_ADMIN_UI_PUBLIC_BASE_URL",
    "DMS_REVIEWER_UI_PUBLIC_BASE_URL",
    "DMS_USER_UI_PUBLIC_BASE_URL",
    "DMS_PLATFORM_KEYCLOAK_URL",
    "DMS_PLATFORM_KEYCLOAK_PUBLIC_URL",
}


def _rendered_env() -> dict[str, list[str]]:
    out = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro",
         HELM, "template", "r", "/charts/dms"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    env = {}
    for doc in yaml.safe_load_all(out.stdout):
        if doc and doc["kind"] == "Deployment":
            name = doc["metadata"]["name"].removeprefix("r-dms-")
            container = doc["spec"]["template"]["spec"]["containers"][0]
            env[name] = [e["name"] for e in container.get("env", [])]
    return env


def _compose_env() -> dict[str, set[str]]:
    out = subprocess.run(
        ["docker", "compose", "-f", str(REPO / "infra" / "docker-compose.yml"),
         "config", "--format", "json"],
        capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    if out.returncode != 0:
        pytest.skip(f"docker compose config failed: {out.stderr[:200]}")
    services = json.loads(out.stdout)["services"]
    return {name: set((svc.get("environment") or {}).keys()) for name, svc in services.items()}


def test_every_compose_service_url_is_set_by_the_chart():
    chart, compose = _rendered_env(), _compose_env()
    missing = {
        name: sorted(
            k for k in keys if k.endswith("_URL") and k not in PUBLIC and k not in chart[name]
        )
        for name, keys in compose.items()
        if name in chart
    }
    assert {n: m for n, m in missing.items() if m} == {}


def test_no_env_var_is_set_twice():
    duplicates = {
        name: [k for k, c in collections.Counter(names).items() if c > 1]
        for name, names in _rendered_env().items()
    }
    assert {n: d for n, d in duplicates.items() if d} == {}


def _render(tmp_path: Path, values: str) -> subprocess.CompletedProcess:
    (tmp_path / "v.yaml").write_text(values)
    return subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/v:ro",
         HELM, "template", "r", "/charts/dms", "-f", "/v/v.yaml"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip


LOCAL_TARGET = (
    "storageService:\n  targets:\n    - {id: disk, type: local, base_path: /data/storage}\n"
)


def test_a_local_storage_target_needs_a_volume(tmp_path):
    """P105-S56: the former default wrote to the container's own filesystem."""
    refused = _render(tmp_path, LOCAL_TARGET)
    assert refused.returncode != 0 and "localVolume.existingClaim" in refused.stderr
    ok = _render(tmp_path, LOCAL_TARGET + "  localVolume:\n    existingClaim: storage-data\n")
    assert ok.returncode == 0, ok.stderr
    storage = next(
        d for d in yaml.safe_load_all(ok.stdout)
        if d and d["kind"] == "Deployment" and d["metadata"]["name"] == "r-dms-storage-service"
    )  # fmt: skip
    pod = storage["spec"]["template"]["spec"]
    assert pod["volumes"][0]["persistentVolumeClaim"]["claimName"] == "storage-data"
    assert pod["containers"][0]["volumeMounts"][0]["mountPath"] == "/data/storage"
