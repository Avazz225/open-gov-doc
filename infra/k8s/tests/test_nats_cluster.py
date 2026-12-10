"""Chart test for NATS without a single point of failure (P106-S5c, ADR 0290):
one server by default; with `nats.cluster.enabled` a StatefulSet of three
joined servers, a budget for the quorum, and the services told to keep each
stream on three. helm from Docker."""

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


def _env(docs: list[dict], deployment: str) -> dict:
    d = next(x for x in docs if x["kind"] == "Deployment" and x["metadata"]["name"] == deployment)
    return {
        e["name"]: e.get("value") for e in d["spec"]["template"]["spec"]["containers"][0]["env"]
    }


def test_one_server_by_default(tmp_path):
    docs = _render(tmp_path, "{}\n")
    nats = [d for d in docs if d["metadata"]["name"].startswith("r-dms-nats")]
    assert {d["kind"] for d in nats} == {"Deployment", "PersistentVolumeClaim", "Service"}
    assert "DMS_NATS_STREAM_REPLICAS" not in _env(docs, "r-dms-document-service")


def test_a_cluster_of_three_with_a_quorum_budget(tmp_path):
    docs = _render(tmp_path, "nats:\n  cluster:\n    enabled: true\n")
    sts = next(d for d in docs if d["kind"] == "StatefulSet")
    assert sts["metadata"]["name"] == "r-dms-nats" and sts["spec"]["replicas"] == 3
    assert sts["spec"]["podManagementPolicy"] == "Parallel"
    args = sts["spec"]["template"]["spec"]["containers"][0]["args"]
    routes = args[args.index("--routes") + 1].split(",")
    assert routes == [f"nats://r-dms-nats-{i}.r-dms-nats-cluster:6222" for i in range(3)]
    assert "--cluster_name" in args and "-js" in args
    headless = next(
        d for d in docs if d["kind"] == "Service" and d["metadata"]["name"] == "r-dms-nats-cluster"
    )
    assert headless["spec"]["clusterIP"] == "None"
    assert headless["spec"]["publishNotReadyAddresses"] is True
    budget = next(
        d
        for d in docs
        if d["kind"] == "PodDisruptionBudget" and d["metadata"]["name"] == "r-dms-nats"
    )
    assert budget["spec"]["maxUnavailable"] == 1
    assert not [
        d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "r-dms-nats"
    ]
    assert _env(docs, "r-dms-document-service")["DMS_NATS_STREAM_REPLICAS"] == "3"
