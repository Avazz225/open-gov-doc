"""Fachverfahren-Anbindungen (P105-S28, ADR 0287 Decision 1): machine clients
for Fachverfahren - wrapper around auth-service `/integration-clients`, gated
like user management (`admin.user_management`)."""

from __future__ import annotations

from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

integration_app = typer.Typer(
    help="Fachverfahren-Anbindungen: Maschinen-Clients (OAuth Client Credentials, ADR 0287)."
)

_COLUMNS = ["client_id", "name", "enabled", "auth_method", "rate_limit", "last_used_at"]


def register(app: typer.Typer) -> None:
    app.add_typer(integration_app, name="integration-client")


def _secret_notice(client_id: str, secret: str | None) -> None:
    if secret:
        typer.echo("")
        typer.echo(f"Client-ID: {client_id}")
        typer.echo(f"Secret:    {secret}")
        typer.echo("Das Secret wird nur jetzt angezeigt - sicher an das Fachverfahren übergeben.")


@integration_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    emit(
        get_client().get("auth-service", "integration-clients"),
        output_format=output_format(ctx),
        columns=_COLUMNS,
    )


@integration_app.command("show")
def show_cmd(ctx: typer.Context, client_id: str) -> None:
    emit(
        get_client().get("auth-service", f"integration-clients/{client_id}"),
        output_format=output_format(ctx),
    )


@integration_app.command("create")
def create_cmd(
    ctx: typer.Context,
    name: str = typer.Option(..., "--name", help="Anzeigename, z. B. „Bauamt-Software“."),
    description: str = typer.Option("", "--description"),
    rate_limit: int = typer.Option(1200, "--rate-limit", help="Anfragen pro Minute."),
    certificate: Path | None = typer.Option(
        None,
        "--certificate",
        exists=True,
        dir_okay=False,
        help="PEM-Zertifikat: Anmeldung per private_key_jwt statt Secret.",
    ),
) -> None:
    """Legt die Anbindung an. Das Secret erscheint nur in dieser Antwort.
    Rechte vergeben: dms role assignment create … mit der principal_id."""
    body = {"name": name, "description": description, "rate_limit": rate_limit}
    if certificate is not None:
        body["certificate"] = certificate.read_text(encoding="utf-8")
    result = get_client().post("auth-service", "integration-clients", json_body=body)
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    emit(result["client"], output_format="table")
    _secret_notice(result["client"]["client_id"], result.get("client_secret"))


@integration_app.command("set")
def set_cmd(
    ctx: typer.Context,
    client_id: str,
    name: str | None = typer.Option(None, "--name"),
    description: str | None = typer.Option(None, "--description"),
    rate_limit: int | None = typer.Option(None, "--rate-limit"),
    enabled: bool | None = typer.Option(None, "--enable/--disable"),
    certificate: Path | None = typer.Option(None, "--certificate", exists=True, dir_okay=False),
) -> None:
    body: dict = {}
    for key, value in (
        ("name", name),
        ("description", description),
        ("rate_limit", rate_limit),
        ("enabled", enabled),
    ):
        if value is not None:
            body[key] = value
    if certificate is not None:
        body["certificate"] = certificate.read_text(encoding="utf-8")
    if not body:
        raise typer.BadParameter("Nichts zu ändern.")
    emit(
        get_client().patch("auth-service", f"integration-clients/{client_id}", json_body=body),
        output_format=output_format(ctx),
    )


@integration_app.command("rotate-secret")
def rotate_cmd(ctx: typer.Context, client_id: str) -> None:
    """Neues Secret; das alte gilt sofort nicht mehr."""
    result = get_client().post("auth-service", f"integration-clients/{client_id}/secret")
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    _secret_notice(result["client_id"], result["client_secret"])


@integration_app.command("delete")
def delete_cmd(
    client_id: str,
    yes: bool = typer.Option(False, "--yes", help="Ohne Rückfrage."),
) -> None:
    """Löscht die Anbindung und entzieht ihre Rollen."""
    if not yes and not typer.confirm(f"Anbindung {client_id} löschen und Rechte entziehen?"):
        raise typer.Abort()
    get_client().delete("auth-service", f"integration-clients/{client_id}")
    typer.echo(f"Anbindung {client_id} gelöscht.")
