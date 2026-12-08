"""Chart test for the graceful shutdown (P105-S64, found in the kind rehearsal
of an upgrade): every OG Doc container pauses in `preStop` before SIGTERM, so
the endpoints, the ingress and the mesh drop the pod first; 0 switches the
hook off. helm from Docker."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")


def _deployments(tmp_path: Path, values: str) -> dict[str, dict]:
    (tmp_path / "v.yaml").write_text(values)
    out = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/v:ro",
         HELM, "template", "r", "/charts/dms", "-f", "/v/v.yaml"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    return {
        d["metadata"]["name"]: d
        for d in yaml.safe_load_all(out.stdout)
        if d and d["kind"] == "Deployment"
    }


def test_every_service_pauses_before_it_stops(tmp_path):
    deployments = _deployments(tmp_path, "{}\n")
    services = {n: d for n, d in deployments.items() if n.endswith(("-service", "-connector"))}
    assert len(services) >= 25
    for name, d in services.items():
        spec = d["spec"]["template"]["spec"]
        assert spec["terminationGracePeriodSeconds"] == 30, name
        hook = spec["containers"][0]["lifecycle"]["preStop"]["exec"]["command"]
        assert hook == ["sleep", "5"], name


def test_pause_can_be_changed_or_switched_off(tmp_path):
    gateway = _deployments(tmp_path, "shutdown:\n  preStopSeconds: 12\n")["r-dms-gateway-service"]
    container = gateway["spec"]["template"]["spec"]["containers"][0]
    assert container["lifecycle"]["preStop"]["exec"]["command"] == ["sleep", "12"]
    gateway = _deployments(tmp_path, "shutdown:\n  preStopSeconds: 0\n")["r-dms-gateway-service"]
    assert "lifecycle" not in gateway["spec"]["template"]["spec"]["containers"][0]


def test_hot_path_services_run_twice_with_a_budget(tmp_path):
    """P106-S5b (ADR 0290): permission-, folder-, auth- and registry-service
    run with two replicas and a PodDisruptionBudget by default."""
    (tmp_path / "v.yaml").write_text("{}\n")
    out = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/v:ro",
         HELM, "template", "r", "/charts/dms", "-f", "/v/v.yaml"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    docs = [d for d in yaml.safe_load_all(out.stdout) if d]
    budgets = {d["metadata"]["name"] for d in docs if d["kind"] == "PodDisruptionBudget"}
    for name in ("permission-service", "folder-service", "auth-service", "registry-service"):
        deployment = next(
            d
            for d in docs
            if d["kind"] == "Deployment" and d["metadata"]["name"] == f"r-dms-{name}"
        )
        assert deployment["spec"]["replicas"] == 2, name
        assert f"r-dms-{name}" in budgets, name
