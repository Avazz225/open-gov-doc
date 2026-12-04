"""`dms platform` - the tenants of a platform in fleet-management (P105-S45,
ADR 0288). Unlike every other command group this one doesn't talk to an
installation's gateway but to fleet-management, which runs once per platform,
with an operator's token:

    DMS_FLEET_URL (default http://localhost:8031)
    DMS_FLEET_OPERATOR_TOKEN (required)
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import typer

from dms_cli.client import ApiError, AuthRequiredError, _extract_detail
from dms_cli.context import output_format
from dms_cli.output import emit

platform_app = typer.Typer(help="Mandanten der Plattform (fleet-management, ADR 0288).")
tenant_app = typer.Typer(help="Mandanten anlegen, anwenden, sperren, löschen.")
platform_app.add_typer(tenant_app, name="tenant")

# Tests swap the transport (no network).
TRANSPORT: httpx.BaseTransport | None = None
COLUMNS = ["id", "display_name", "status", "installation_id", "suspended_at"]


def register(app: typer.Typer) -> None:
    app.add_typer(platform_app, name="platform")


def _call(method: str, path: str, *, json_body: dict | None = None, params=None):
    token = os.environ.get("DMS_FLEET_OPERATOR_TOKEN")
    if not token:
        raise AuthRequiredError("DMS_FLEET_OPERATOR_TOKEN fehlt (Token eines Fleet-Operators)")
    base = os.environ.get("DMS_FLEET_URL", "http://localhost:8031").rstrip("/")
    with httpx.Client(
        base_url=base,
        headers={"Authorization": f"Bearer {token}"},
        timeout=120.0,
        transport=TRANSPORT,
    ) as client:
        response = client.request(method, path, json=json_body, params=params)
    if response.is_error:
        raise ApiError(response.status_code, _extract_detail(response))
    return response.json() if response.content else None


def _components(values: list[str]) -> dict[str, str]:
    result = {}
    for value in values:
        key, _, mode = value.partition("=")
        if key not in ("postgres", "nats", "s3", "keycloak") or mode not in ("shared", "dedicated"):
            raise typer.BadParameter(f"{value!r}: <postgres|nats|s3|keycloak>=<shared|dedicated>")
        result[key] = mode
    return result


@tenant_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    emit(_call("GET", "/tenants"), output_format=output_format(ctx), columns=COLUMNS)


@tenant_app.command("show")
def show(ctx: typer.Context, tenant: str) -> None:
    emit(_call("GET", f"/tenants/{tenant}"), output_format=output_format(ctx))


@tenant_app.command("create")
def create(
    ctx: typer.Context,
    tenant: str = typer.Argument(..., help="Kennung (a-z, 0-9, -), z. B. kreis-nord."),
    name: str = typer.Option(..., "--name", help="Anzeigename."),
    gateway: str = typer.Option(..., "--gateway", help="Adresse des Gateways der Installation."),
    user_ui_url: str | None = typer.Option(
        None, "--user-ui-url", help="Adresse der Benutzeroberfläche."
    ),
    admin_ui_url: str | None = typer.Option(None, "--admin-ui-url", help="Adresse der Verwaltung."),
    component: list[str] = typer.Option(
        [], "--component", help="z. B. keycloak=dedicated (Standard: alle gemeinsam)."
    ),
    users: int | None = typer.Option(None, "--users", help="Kontingent: Personen."),
    storage_gb: int | None = typer.Option(None, "--storage-gb", help="Kontingent: Speicher (GB)."),
    template: Path | None = typer.Option(
        None, "--template", help="Konfigurationsdokument (7.3), mit dem der Mandant startet."
    ),
    compose_port_offset: int | None = typer.Option(
        None, "--compose-port-offset", help="Entwicklungsplattform: Ports + Versatz."
    ),
    keycloak_public_url: str | None = typer.Option(
        None, "--keycloak-public-url", help="Eigenes Keycloak: Adresse für Browser."
    ),
    keycloak_internal_url: str | None = typer.Option(
        None,
        "--keycloak-internal-url",
        help="Eigenes Keycloak: Adresse für das Plattform-Keycloak.",
    ),
    bundle_dir: Path = typer.Option(
        Path("."), "--bundle-dir", help="Hierhin werden die Dateien des Bündels geschrieben."
    ),
) -> None:
    """Legt den Mandanten an. Das Bündel mit seinen Kennwörtern wird nur
    jetzt ausgegeben: <id>.env (Entwicklungsplattform), <id>-values.json und
    <id>-secrets.json (Kubernetes) - wie Geheimnisse aufbewahren."""
    body = {
        "id": tenant,
        "display_name": name,
        "gateway_base_url": gateway,
        "user_ui_url": user_ui_url,
        "admin_ui_url": admin_ui_url,
        "components": _components(component),
        "quotas": {"users": users, "storage_gb": storage_gb},
        "compose_port_offset": compose_port_offset,
        "keycloak_public_url": keycloak_public_url,
        "keycloak_internal_url": keycloak_internal_url,
    }
    if template is not None:
        body["template"] = json.loads(template.read_text())
    created = _call("POST", "/tenants", json_body=body)
    bundle = created["bundle"]
    bundle_dir.mkdir(parents=True, exist_ok=True)
    written = []
    if bundle.get("compose_env"):
        path = bundle_dir / f"{tenant}.env"
        path.write_text(bundle["compose_env"])
        path.chmod(0o600)
        written.append(str(path))
    for suffix, data in (("values", bundle["helm_values"]), ("secrets", _manifests(bundle))):
        path = bundle_dir / f"{tenant}-{suffix}.json"
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        path.chmod(0o600)
        written.append(str(path))
    result = {**created["tenant"], "bundle_files": written, "steps": bundle["steps"]}
    emit(result, output_format=output_format(ctx))


def _manifests(bundle: dict) -> dict:
    """The secrets as one Kubernetes List (`kubectl apply -f`)."""
    return {
        "apiVersion": "v1",
        "kind": "List",
        "items": [
            {
                "apiVersion": "v1",
                "kind": "Secret",
                "type": "Opaque",
                "metadata": {"name": s["name"]},
                "stringData": s["stringData"],
            }
            for s in bundle["kubernetes_secrets"]
        ],
    }


@tenant_app.command("suspend")
def suspend(ctx: typer.Context, tenant: str) -> None:
    """Sperrt den Mandanten: niemand von ihm bekommt mehr ein Token."""
    emit(_call("POST", f"/tenants/{tenant}/suspend"), output_format=output_format(ctx))


@tenant_app.command("resume")
def resume(ctx: typer.Context, tenant: str) -> None:
    emit(_call("POST", f"/tenants/{tenant}/resume"), output_format=output_format(ctx))


@tenant_app.command("identity-apply")
def identity_apply(
    ctx: typer.Context,
    tenant: str,
    apply_all: bool = typer.Option(False, "--all", help="Alles, nicht nur Ausstehendes."),
) -> None:
    """Wendet Verzeichnis und SAML des Mandanten im gemeinsamen Keycloak an."""
    result = _call("POST", f"/tenants/{tenant}/identity/apply", params={"all": apply_all})
    emit(result, output_format=output_format(ctx))


@tenant_app.command("broker-apply")
def broker_apply(ctx: typer.Context, tenant: str) -> None:
    """Richtet das Brokering mit dem eigenen Keycloak des Mandanten ein: seine
    Personen melden sich bei den Mandanten der Plattform an, deren Personen
    bei ihm (P105-S50)."""
    emit(_call("POST", f"/tenants/{tenant}/brokering/apply"), output_format=output_format(ctx))


@tenant_app.command("template-apply")
def template_apply(ctx: typer.Context, tenant: str) -> None:
    """Spielt die Konfigurationsvorlage des Mandanten ein."""
    emit(_call("POST", f"/tenants/{tenant}/template/apply"), output_format=output_format(ctx))


@tenant_app.command("delete")
def delete(ctx: typer.Context, tenant: str) -> None:
    """Beantragt das Löschen; ein zweiter Operator gibt es frei."""
    emit(_call("POST", f"/tenants/{tenant}/deletion"), output_format=output_format(ctx))


@tenant_app.command("delete-approve")
def delete_approve(ctx: typer.Context, tenant: str) -> None:
    """Gibt das Löschen frei (nicht dieselbe Person wie der Antrag)."""
    emit(_call("POST", f"/tenants/{tenant}/deletion/approve"), output_format=output_format(ctx))


@tenant_app.command("delete-cancel")
def delete_cancel(ctx: typer.Context, tenant: str) -> None:
    emit(_call("POST", f"/tenants/{tenant}/deletion/cancel"), output_format=output_format(ctx))


@platform_app.command("share-relay")
def share_relay(ctx: typer.Context) -> None:
    """Stellt die Freigabe-Hinweise zwischen Mandanten jetzt zu (sonst
    regelmäßig im Hintergrund)."""
    emit(_call("POST", "/share-notices/relay"), output_format=output_format(ctx))
