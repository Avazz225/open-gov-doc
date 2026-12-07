"""Chart test for volumes per service (P106-S3, ADR 0290): claims the chart
creates (kept on uninstall) or existing ones, raw extra volumes, and the
Recreate strategy a ReadWriteOnce claim needs. helm from Docker."""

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


def _deployment(docs: list[dict], name: str) -> dict:
    return next(d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == name)


def test_default_claims_for_ledger_workspace_and_exchange_folders(tmp_path):
    docs = _render(tmp_path, "{}\n")
    claims = {d["metadata"]["name"]: d for d in docs if d["kind"] == "PersistentVolumeClaim"}
    for name in (
        "r-dms-audit-service-deletion-ledger",
        "r-dms-import-service-workspace",
        "r-dms-integration-service-uebergabe",
        "r-dms-integration-service-fvdaten",
    ):
        assert claims[name]["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"
    audit = _deployment(docs, "r-dms-audit-service")
    assert audit["spec"]["strategy"] == {"type": "Recreate"}
    mounts = audit["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]
    assert {"name": "data-deletion-ledger", "mountPath": "/deletion-ledger"} in mounts
    volumes = audit["spec"]["template"]["spec"]["volumes"]
    assert {
        "name": "data-deletion-ledger",
        "persistentVolumeClaim": {"claimName": "r-dms-audit-service-deletion-ledger"},
    } in volumes
    # Services without volumes keep the rolling update.
    assert "strategy" not in _deployment(docs, "r-dms-gateway-service")["spec"]


def test_existing_claim_extra_volumes_and_strategy(tmp_path):
    values = """
services:
  import-service:
    persistence:
      - name: workspace
        mountPath: /var/lib/import-service/work
        existingClaim: shared-import
        accessMode: ReadWriteMany
    extraVolumes:
      - name: legacy
        nfs: {server: nas.example, path: /export/akten}
    extraVolumeMounts:
      - name: legacy
        mountPath: /srv/import
        readOnly: true
  audit-service:
    strategy: {type: RollingUpdate}
"""
    docs = _render(tmp_path, values)
    claims = [d["metadata"]["name"] for d in docs if d["kind"] == "PersistentVolumeClaim"]
    assert "r-dms-import-service-workspace" not in claims
    imp = _deployment(docs, "r-dms-import-service")
    pod = imp["spec"]["template"]["spec"]
    shared = {"name": "data-workspace", "persistentVolumeClaim": {"claimName": "shared-import"}}
    assert shared in pod["volumes"]
    assert {"name": "legacy", "nfs": {"server": "nas.example", "path": "/export/akten"}} in pod[
        "volumes"
    ]
    assert {"name": "legacy", "mountPath": "/srv/import", "readOnly": True} in pod["containers"][0][
        "volumeMounts"
    ]
    # ReadWriteMany needs no Recreate; an explicit strategy wins.
    assert "strategy" not in imp["spec"]
    assert _deployment(docs, "r-dms-audit-service")["spec"]["strategy"] == {"type": "RollingUpdate"}
