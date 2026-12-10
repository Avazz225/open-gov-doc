"""Chart test (P108-S8): the database roles the chart creates match the
schemas its services use. contact-service (P108-S4) was added to Compose's
role script but not to the chart's copy nor to CloudNativePG's schema list, so
a Helm install would have had no role for it - found at the phase close, not
by a test."""

from __future__ import annotations

import re
from pathlib import Path

CHART_DIR = Path(__file__).resolve().parents[1]
REPO = CHART_DIR.parents[1]


def _schemas(script: Path) -> set[str]:
    match = re.search(r"SCHEMAS=\(\s*(.*?)\s*\)", script.read_text(encoding="utf-8"), re.S)
    assert match, f"no SCHEMAS list in {script}"
    return set(match.group(1).split())


def _helper_schemas() -> set[str]:
    text = (CHART_DIR / "dms" / "templates" / "_helpers.tpl").read_text(encoding="utf-8")
    block = text[text.index('define "dms.postgresServiceSchema"') :]
    block = block[: block.index("{{- end -}}")]
    return set(re.findall(r'"[a-z-]+" "([a-z_]+)"', block))


def test_the_chart_creates_a_role_for_every_service_schema():
    compose = _schemas(REPO / "infra" / "postgres-init" / "002-service-roles.sh")
    chart = _schemas(CHART_DIR / "dms" / "files" / "postgres-init" / "002-service-roles.sh")
    assert chart == compose, f"only Compose: {compose - chart}, only chart: {chart - compose}"
    missing = _helper_schemas() - chart
    assert not missing, f"services whose schema has no role in the chart: {missing}"
    # CloudNativePG's managed roles (dms.postgresAllSchemas) and the bundled
    # instance's passwords name the same schemas.
    text = (CHART_DIR / "dms" / "templates" / "_helpers.tpl").read_text(encoding="utf-8")
    block = text[text.index('define "dms.postgresAllSchemas"') :]
    cnpg = set(block[block.index("}}") + 2 : block.index("{{- end")].split())
    assert cnpg == chart, f"only CloudNativePG: {cnpg - chart}, missing there: {chart - cnpg}"
    values = (CHART_DIR / "dms" / "values.yaml").read_text(encoding="utf-8")
    passwords = values[values.index("servicePasswords:") :].split("\n\n", 1)[0]
    named = set(re.findall(r"^    ([a-z_]+): ", passwords, re.M))
    assert chart <= named, f"schemas without a password in values.yaml: {chart - named}"
