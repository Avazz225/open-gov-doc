"""SAML 2.0 identity providers (P105-S10, ADR 0284) - auth-service
`/saml-idps`: Keycloak's identity brokering, e.g. for ADFS. `set` takes a
JSON file with the provider's settings (`metadata_url` or `metadata_xml`);
`--metadata-file` reads the XML from a file instead."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

saml_app = typer.Typer(help="Anmeldung ueber SAML 2.0 (Keycloak-Identity-Brokering).")


def register(app: typer.Typer) -> None:
    app.add_typer(saml_app, name="saml")


@saml_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    emit(
        get_client().get("auth-service", "saml-idps"),
        output_format=output_format(ctx),
        columns=["alias", "display_name", "enabled", "idp_entity_id", "groups", "link_existing"],
    )


@saml_app.command("set")
def set_cmd(
    ctx: typer.Context,
    alias: str,
    file: Path = typer.Argument(..., exists=True),
    metadata_file: Path | None = typer.Option(
        None, "--metadata-file", exists=True, help="Metadaten-XML aus dieser Datei."
    ),
) -> None:
    """Legt an oder aendert und uebergibt an Keycloak (ggf. Vier-Augen-Freigabe)."""
    body = json.loads(file.read_text(encoding="utf-8"))
    if metadata_file is not None:
        body["metadata_xml"] = metadata_file.read_text(encoding="utf-8")
        body["metadata_url"] = None
    result = get_client().put("auth-service", f"saml-idps/{alias}", json_body=body)
    if result.get("status") == "pending_approval":
        typer.echo(f"Wartet auf Freigabe: {result['approval_request_id']}")
        return
    emit(result["idp"], output_format=output_format(ctx))


@saml_app.command("delete")
def delete(alias: str) -> None:
    """Entfernt den Anmeldedienst; angelegte oder verknuepfte Konten bleiben."""
    get_client().delete("auth-service", f"saml-idps/{alias}")
    typer.echo(f"Anmeldedienst {alias} entfernt.")
