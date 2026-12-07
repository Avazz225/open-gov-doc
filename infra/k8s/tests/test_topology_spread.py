"""Chart test for spreading over nodes (P106-S5, ADR 0290): off by default,
a soft topology spread on every Deployment when on (overridable per
service), and CloudNativePG instances preferring different nodes. helm from
Docker."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")


def _render(tmp_path: Path, values: str) -> list[dict]:
    (tmp_path / "v.yaml").write_text(values)
    out = subprocess.run(
        ["docker", "run", "--rm", "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/v:ro",
         HELM, "template", "r", "/charts/dms", "-f", "/v/v.yaml"],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def _spread(docs: list[dict], name: str):
    d = next(x for x in docs if x["kind"] == "Deployment" and x["metadata"]["name"] == name)
    return d["spec"]["template"]["spec"].get("topologySpreadConstraints")


def test_no_spread_by_default(tmp_path):
    docs = _render(tmp_path, "{}\n")
    assert _spread(docs, "r-dms-gateway-service") is None


def test_soft_spread_on_every_deployment_and_a_per_service_opt_out(tmp_path):
    values = (
        "topologySpread:\n  enabled: true\n"
        "services:\n  audit-service:\n    topologySpread:\n      enabled: false\n"
    )
    docs = _render(tmp_path, values)
    (constraint,) = _spread(docs, "r-dms-gateway-service")
    assert constraint["topologyKey"] == "kubernetes.io/hostname"
    assert constraint["whenUnsatisfiable"] == "ScheduleAnyway"
    assert constraint["nodeTaintsPolicy"] == "Honor"
    assert constraint["matchLabelKeys"] == ["pod-template-hash"]
    assert constraint["labelSelector"]["matchLabels"]["app.kubernetes.io/component"] == (
        "gateway-service"
    )
    assert _spread(docs, "r-dms-audit-service") is None


def test_database_instances_prefer_different_nodes(tmp_path):
    docs = _render(tmp_path, "postgresql:\n  mode: cloudnativepg\n")
    cluster = next(d for d in docs if d["kind"] == "Cluster")
    assert cluster["spec"]["affinity"] == {
        "enablePodAntiAffinity": True,
        "topologyKey": "kubernetes.io/hostname",
        "podAntiAffinityType": "preferred",
    }
