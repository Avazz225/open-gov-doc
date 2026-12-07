"""Chart test for the storage CronJobs' retries (P106-S2, ADR 0290): every
trigger call retries refused connections, timeouts and 5xx through a
database failover, and the deadlines leave room for one retried call.
helm from Docker."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")


def _cronjobs(tmp_path: Path, values: str) -> dict[str, dict]:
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
        if d and d["kind"] == "CronJob"
    }


def _script(job: dict) -> str:
    return job["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["command"][-1]


def test_every_trigger_call_retries_through_a_failover(tmp_path):
    jobs = _cronjobs(tmp_path, "storageService:\n  encryption:\n    enabled: true\n")
    names = {"r-dms-storage-replication", "r-dms-storage-verification", "r-dms-storage-encryption"}
    assert names <= set(jobs)
    for name in names:
        script = _script(jobs[name])
        assert "--retry 8 --retry-delay 5 --retry-max-time 90 --retry-connrefused" in script, name
    deadline = {n: jobs[n]["spec"]["jobTemplate"]["spec"]["activeDeadlineSeconds"] for n in names}
    assert deadline["r-dms-storage-verification"] == 420
    assert deadline["r-dms-storage-encryption"] == 420


def test_retries_are_configurable(tmp_path):
    values = "storageCronJob:\n  retry:\n    attempts: 3\n    delaySeconds: 2\n    maxSeconds: 30\n"
    script = _script(_cronjobs(tmp_path, values)["r-dms-storage-replication"])
    assert "--retry 3 --retry-delay 2 --retry-max-time 30 --retry-connrefused" in script
