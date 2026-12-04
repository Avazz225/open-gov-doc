"""Chart tests for tenant releases on a shared platform (P105-S51, ADR 0288
Decision 6): the NetworkPolicies of two tenants rendered with the values
fleet-management's bundle really generates, and the rendered output checked
with kubeconform.

Runs `helm` and `kubeconform` from their Docker images (no local install
needed); skipped where Docker isn't available.

    .venv/bin/python -m pytest infra/k8s/tests
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from fleet_management_service import bundle

CHART_DIR = Path(__file__).resolve().parents[1]
HELM = "alpine/helm:3.16.4"
KUBECONFORM = "ghcr.io/yannh/kubeconform:v0.6.7"
PLATFORM = {
    "postgres_host": "postgres.platform.svc",
    "nats_host": "nats.platform.svc",
    "s3_endpoint": "http://minio.platform.svc:9000",
    "keycloak_url": "http://keycloak.platform.svc:8080",
    "namespace": "platform",
}
SHARED = {"postgres": "shared", "nats": "shared", "s3": "shared", "keycloak": "shared"}

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker")


def _render(tmp_path: Path, release: str, components: dict) -> list[dict]:
    values, _ = bundle.helm(
        release, release.upper(), bundle.generate_secrets(release), components,
        realm="mandanten", platform=PLATFORM,
    )  # fmt: skip
    values_file = tmp_path / f"{release}.json"
    values_file.write_text(json.dumps(values))
    out = subprocess.run(
        [
            "docker", "run", "--rm",
            "-v", f"{CHART_DIR}:/charts:ro", "-v", f"{tmp_path}:/values:ro",
            HELM, "template", release, "/charts/dms",
            "--namespace", "tenants", "-f", f"/values/{release}.json",
        ],
        capture_output=True, text=True, timeout=180,
    )  # fmt: skip
    assert out.returncode == 0, out.stderr
    (tmp_path / f"{release}.yaml").write_text(out.stdout)
    return [doc for doc in yaml.safe_load_all(out.stdout) if doc]


def _policies(docs: list[dict]) -> dict[str, dict]:
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == "NetworkPolicy"}


def _instance(selector: dict) -> str | None:
    return (selector.get("matchLabels") or {}).get("app.kubernetes.io/instance")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("charts")
    return {
        "t2": _render(tmp, "t2", SHARED),
        "t3": _render(tmp, "t3", SHARED),
        "t4": _render(tmp, "t4", {**SHARED, "keycloak": "dedicated"}),
        "dir": tmp,
    }


def test_a_tenant_release_talks_only_to_itself_dns_and_the_shared_components(rendered):
    default = _policies(rendered["t2"])["t2-dms-default"]
    spec = default["spec"]
    assert _instance(spec["podSelector"]) == "t2"
    assert spec["policyTypes"] == ["Ingress", "Egress"]
    # Ingress: from the release's own pods only.
    assert [_instance(rule["from"][0]["podSelector"]) for rule in spec["ingress"]] == ["t2"]
    egress = spec["egress"]
    # Every egress rule is the release itself, or has ports (DNS, shared components).
    own = [r for r in egress if "ports" not in r]
    assert [_instance(r["to"][0]["podSelector"]) for r in own] == ["t2"]
    platform = [
        r for r in egress
        if r["to"][0].get("namespaceSelector", {}).get("matchLabels")
        == {"kubernetes.io/metadata.name": "platform"}
    ]  # fmt: skip
    assert sorted(p["port"] for r in platform for p in r["ports"]) == [
        443,
        4222,
        5432,
        8080,
        8443,
        9000,
    ]
    dns = [r for r in egress if r not in own and r not in platform]
    assert len(dns) == 1 and {p["port"] for p in dns[0]["ports"]} == {53}


def test_two_tenants_in_one_namespace_dont_select_each_other(rendered):
    for mine, other in (("t2", "t3"), ("t3", "t2")):
        for policy in _policies(rendered[mine]).values():
            spec = policy["spec"]
            assert _instance(spec["podSelector"]) in (mine, None)
            for rule in spec.get("ingress", []) + spec.get("egress", []):
                for peer in rule.get("from", []) + rule.get("to", []):
                    assert _instance(peer.get("podSelector", {})) != other, policy["metadata"]


def test_internet_egress_never_reaches_private_ranges(rendered):
    internet = [
        p for name, p in _policies(rendered["t2"]).items() if name.endswith("-internet-egress")
    ]
    assert internet, "components with internet access"
    for policy in internet:
        block = policy["spec"]["egress"][0]["to"][0]["ipBlock"]
        assert block["cidr"] == "0.0.0.0/0"
        assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"} <= set(block["except"])


def test_a_dedicated_keycloak_stays_inside_the_release(rendered):
    default = _policies(rendered["t4"])["t4-dms-default"]
    platform_ports = sorted(
        p["port"]
        for r in default["spec"]["egress"]
        if r["to"][0].get("namespaceSelector", {}).get("matchLabels")
        == {"kubernetes.io/metadata.name": "platform"}
        for p in r["ports"]
    )
    assert 8080 not in platform_ports and 5432 in platform_ports
    kinds = {(d["kind"], d["metadata"]["name"]) for d in rendered["t4"]}
    assert any(kind == "StatefulSet" and "keycloak" in name for kind, name in kinds) or any(
        kind == "Deployment" and "keycloak" in name for kind, name in kinds
    )


def test_the_rendered_tenant_releases_are_valid_kubernetes(rendered):
    tmp = rendered["dir"]
    out = subprocess.run(
        [
            "docker", "run", "--rm", "-v", f"{tmp}:/work:ro", KUBECONFORM,
            "-strict", "-summary",
            "/work/t2.yaml", "/work/t4.yaml",
        ],
        capture_output=True, text=True, timeout=300,
    )  # fmt: skip
    if (
        out.returncode != 0
        and "could not find schema" not in out.stdout
        and ("dial tcp" in out.stdout + out.stderr or "no such host" in out.stdout + out.stderr)
    ):
        pytest.skip("kubeconform needs the schemas from the internet")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Invalid: 0" in out.stdout and "Errors: 0" in out.stdout, out.stdout
    assert "Skipped: 0" in out.stdout, out.stdout
