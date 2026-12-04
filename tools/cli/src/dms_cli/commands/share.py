"""`dms share` - folders and cases shared with people of other tenants
(P105-S48, ADR 0288 Decision 5). Wraps auth-service `/shares`, gated there on
`admin.user_management`."""

from __future__ import annotations

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

share_app = typer.Typer(help="Freigaben an Personen anderer Mandanten (auth-service).")
COLUMNS = [
    "id",
    "guest_username",
    "guest_group",
    "home_tenants",
    "resource_type",
    "resource_id",
    "role",
    "state",
]


def register(app: typer.Typer) -> None:
    app.add_typer(share_app, name="share")


@share_app.command("list")
def list_cmd(
    ctx: typer.Context,
    include_revoked: bool = typer.Option(False, "--all", help="Auch widerrufene Freigaben."),
    resource_id: str | None = typer.Option(None, "--resource", help="Nur die eines Objekts."),
) -> None:
    client = get_client()
    params: dict = {"include_revoked": include_revoked}
    if resource_id:
        params["resource_id"] = resource_id
    result = client.get("auth-service", "shares", params=params)
    emit(result, output_format=output_format(ctx), columns=COLUMNS)


@share_app.command("create")
def create_cmd(
    ctx: typer.Context,
    resource_id: str = typer.Argument(..., help="Kennung der Akte oder des Vorgangs."),
    username: str | None = typer.Option(None, "--username", help="Person (mit --email)."),
    email: str | None = typer.Option(None, "--email", help="Muss zur Person passen."),
    group: str | None = typer.Option(None, "--group", help="Gruppe des Mandanten (mit --tenant)."),
    tenant: str | None = typer.Option(None, "--tenant", help="Mandant der Person oder Gruppe."),
    resource_type: str = typer.Option("folder", "--type", help="folder oder case."),
    role: str = typer.Option("Lesen", "--role", help="Lesen oder Bearbeiten."),
    label: str | None = typer.Option(None, "--label", help="Anzeigename des Objekts."),
) -> None:
    """Teilt eine Akte oder einen Vorgang mit einer Person oder Gruppe eines
    anderen Mandanten; sie werden hier Gäste - ohne die Rechte von „alle".
    Erlaubt mit Vollzugriff auf das Objekt oder Nutzerverwaltung."""
    if bool(group) == bool(username or email):
        raise typer.BadParameter("--username/--email oder --group")
    if resource_type not in ("folder", "case"):
        raise typer.BadParameter("--type: folder oder case")
    if role not in ("Lesen", "Bearbeiten"):
        raise typer.BadParameter("--role: Lesen oder Bearbeiten")
    client = get_client()
    body = {
        "tenant": tenant,
        "username": username,
        "email": email,
        "group": group,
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


@share_app.command("received")
def received_cmd(ctx: typer.Context) -> None:
    """Was andere Mandanten mit mir oder meinen Gruppen teilen (P105-S49)."""
    client = get_client()
    emit(
        client.get("auth-service", "me/received-shares"),
        output_format=output_format(ctx),
        columns=["from_tenant_name", "resource_type", "label", "role", "via_group", "url"],
    )


@share_app.command("tenants")
def tenants_cmd(ctx: typer.Context) -> None:
    """Die anderen Mandanten der Plattform, mit denen geteilt werden kann."""
    client = get_client()
    emit(
        client.get("auth-service", "share-tenants"),
        output_format=output_format(ctx),
        columns=["id", "display_name", "user_ui_url"],
    )
