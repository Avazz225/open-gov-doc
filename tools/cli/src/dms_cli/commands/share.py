"""`dms share` - folders and cases shared with people of other tenants
(P105-S48, ADR 0288 Decision 5). Wraps auth-service `/shares`, gated there on
`admin.user_management`."""

from __future__ import annotations

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

share_app = typer.Typer(help="Freigaben an Personen anderer Mandanten (auth-service).")
COLUMNS = ["id", "guest_username", "home_tenants", "resource_type", "resource_id", "role", "state"]


def register(app: typer.Typer) -> None:
    app.add_typer(share_app, name="share")


@share_app.command("list")
def list_cmd(
    ctx: typer.Context,
    include_revoked: bool = typer.Option(False, "--all", help="Auch widerrufene Freigaben."),
) -> None:
    client = get_client()
    result = client.get("auth-service", "shares", params={"include_revoked": include_revoked})
    emit(result, output_format=output_format(ctx), columns=COLUMNS)


@share_app.command("create")
def create_cmd(
    ctx: typer.Context,
    resource_id: str = typer.Argument(..., help="Kennung der Akte oder des Vorgangs."),
    username: str = typer.Option(..., "--username"),
    email: str = typer.Option(..., "--email", help="Muss zur Person passen."),
    resource_type: str = typer.Option("folder", "--type", help="folder oder case."),
    role: str = typer.Option("Lesen", "--role", help="Lesen oder Bearbeiten."),
    label: str | None = typer.Option(None, "--label", help="Anzeigename des Objekts."),
) -> None:
    """Teilt eine Akte oder einen Vorgang mit einer Person eines anderen
    Mandanten; sie wird hier Gast - ohne die Rechte von „alle"."""
    if resource_type not in ("folder", "case"):
        raise typer.BadParameter("--type: folder oder case")
    if role not in ("Lesen", "Bearbeiten"):
        raise typer.BadParameter("--role: Lesen oder Bearbeiten")
    client = get_client()
    body = {
        "username": username,
        "email": email,
        "resource_id": resource_id,
        "resource_type": resource_type,
        "role": role,
        "label": label,
    }
    emit(client.post("auth-service", "shares", json_body=body), output_format=output_format(ctx))


@share_app.command("revoke")
def revoke_cmd(ctx: typer.Context, share_id: int) -> None:
    """Widerruft die Freigabe; der Zugriff endet sofort."""
    client = get_client()
    emit(client.delete("auth-service", f"shares/{share_id}"), output_format=output_format(ctx))
