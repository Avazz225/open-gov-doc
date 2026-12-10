"""Hand-over to Fachverfahren (P105-S35, CLI since P107-S2, ADR 0291): targets
(admin with user management) and transfers - wrapper around integration-service
`/handover`. A transfer is requested by whoever may read the object and holds a
role the target allows."""

from __future__ import annotations

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

handover_app = typer.Typer(help="Übergabe an Fachverfahren: Ziele und Übergaben.")
targets_app = typer.Typer(help="Übergabeziele (Admin mit Nutzer-/Rechteverwaltung).")
transfers_app = typer.Typer(help="Übergaben anstoßen, ansehen und wiederholen.")
handover_app.add_typer(targets_app, name="targets")
handover_app.add_typer(transfers_app, name="transfers")

SERVICE = "integration-service"
_TARGET_COLUMNS = ["id", "name", "transport", "url", "exchange_path", "active", "signed"]
_TRANSFER_COLUMNS = [
    "id",
    "target_name",
    "context_kind",
    "context_name",
    "status",
    "attempts",
    "requested_by",
    "created_at",
]


def register(app: typer.Typer) -> None:
    app.add_typer(handover_app, name="handover")


def _secret_notice(target_id: str, secret: str) -> None:
    typer.echo("")
    typer.echo(f"Ziel:   {target_id}")
    typer.echo(f"Secret: {secret}")
    typer.echo("Das Secret wird nur jetzt angezeigt - damit prüft das Fachverfahren die Signatur.")


def _restrictions(
    object_types: list[int] | None, folders: list[str] | None, roles: list[str] | None
) -> dict:
    return {
        key: value
        for key, value in (
            ("allowed_object_type_ids", object_types),
            ("allowed_folder_ids", folders),
            ("allowed_roles", roles),
        )
        if value is not None
    }


@targets_app.command("list")
def targets_list_cmd(ctx: typer.Context) -> None:
    emit(
        get_client().get(SERVICE, "handover/targets"),
        output_format=output_format(ctx),
        columns=_TARGET_COLUMNS,
    )


@targets_app.command("show")
def targets_show_cmd(ctx: typer.Context, target_id: str) -> None:
    emit(
        get_client().get(SERVICE, f"handover/targets/{target_id}"), output_format=output_format(ctx)
    )


@targets_app.command("available")
def targets_available_cmd(
    ctx: typer.Context,
    kind: str = typer.Option(..., "--kind", help="document, folder oder case."),
    object_id: str = typer.Option(..., "--id", help="Id des Objekts."),
) -> None:
    """Die Ziele, an die der Aufrufer dieses Objekt übergeben darf."""
    emit(
        get_client().get(
            SERVICE, "handover/targets/available", params={"kind": kind, "id": object_id}
        ),
        output_format=output_format(ctx),
        columns=["id", "name", "transport", "description"],
    )


@targets_app.command("create")
def targets_create_cmd(
    ctx: typer.Context,
    name: str = typer.Option(..., "--name"),
    transport: str = typer.Option(..., "--transport", help="http, folder oder xdomea."),
    url: str | None = typer.Option(None, "--url", help="Ziel-URL (nur http)."),
    exchange_path: str | None = typer.Option(
        None, "--path", help="Relativer Pfad unter dem Austauschverzeichnis (folder, xdomea)."
    ),
    description: str = typer.Option("", "--description"),
    object_types: list[int] | None = typer.Option(
        None, "--object-type", help="Nur diese Objekttypen, mehrfach angebbar."
    ),
    folders: list[str] | None = typer.Option(
        None, "--folder", help="Nur in diesen Ordnern und darunter, mehrfach angebbar."
    ),
    roles: list[str] | None = typer.Option(
        None, "--role", help="Nur Nutzer mit dieser Rolle, mehrfach angebbar."
    ),
    inactive: bool = typer.Option(False, "--inactive", help="Angelegt, aber noch nicht wählbar."),
) -> None:
    """Legt ein Ziel an. Bei HTTP erscheint das Signatur-Secret nur in dieser Antwort."""
    body: dict = {
        "name": name,
        "transport": transport,
        "url": url,
        "exchange_path": exchange_path,
        "description": description,
        "active": not inactive,
        **_restrictions(object_types or None, folders or None, roles or None),
    }
    result = get_client().post(SERVICE, "handover/targets", json_body=body)
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    secret = result.pop("secret", None)
    emit(result, output_format="table")
    if secret:
        _secret_notice(result["id"], secret)


@targets_app.command("update")
def targets_update_cmd(
    ctx: typer.Context,
    target_id: str,
    name: str | None = typer.Option(None, "--name"),
    url: str | None = typer.Option(None, "--url"),
    exchange_path: str | None = typer.Option(None, "--path"),
    description: str | None = typer.Option(None, "--description"),
    object_types: list[int] | None = typer.Option(
        None, "--object-type", help="Ersetzt die Objekttyp-Liste."
    ),
    folders: list[str] | None = typer.Option(None, "--folder", help="Ersetzt die Ordner-Liste."),
    roles: list[str] | None = typer.Option(None, "--role", help="Ersetzt die Rollen-Liste."),
    clear_restrictions: bool = typer.Option(
        False, "--clear-restrictions", help="Hebt alle Einschränkungen auf."
    ),
    active: bool | None = typer.Option(None, "--activate/--deactivate"),
) -> None:
    """Ändert ein Ziel; der Transport bleibt."""
    body: dict = (
        {"allowed_object_type_ids": [], "allowed_folder_ids": [], "allowed_roles": []}
        if clear_restrictions
        else {}
    )
    body.update(_restrictions(object_types or None, folders or None, roles or None))
    for key, value in (
        ("name", name),
        ("url", url),
        ("exchange_path", exchange_path),
        ("description", description),
        ("active", active),
    ):
        if value is not None:
            body[key] = value
    if not body:
        raise typer.BadParameter("Nichts zu ändern.")
    emit(
        get_client().patch(SERVICE, f"handover/targets/{target_id}", json_body=body),
        output_format=output_format(ctx),
    )


@targets_app.command("rotate-secret")
def targets_rotate_cmd(ctx: typer.Context, target_id: str) -> None:
    """Neues Secret für ein HTTP-Ziel; das alte gilt sofort nicht mehr. Nötig
    auch nach einem Konfigurations-Import, der das Ziel neu angelegt hat."""
    result = get_client().post(SERVICE, f"handover/targets/{target_id}/secret")
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    _secret_notice(target_id, result["secret"])


@targets_app.command("delete")
def targets_delete_cmd(
    target_id: str,
    yes: bool = typer.Option(False, "--yes", help="Ohne Rückfrage."),
) -> None:
    """Löscht das Ziel; bisherige Übergaben behalten seinen Namen."""
    if not yes and not typer.confirm(f"Übergabeziel {target_id} löschen?"):
        raise typer.Abort()
    get_client().delete(SERVICE, f"handover/targets/{target_id}")
    typer.echo(f"Übergabeziel {target_id} gelöscht.")


@transfers_app.command("list")
def transfers_list_cmd(
    ctx: typer.Context,
    document: str | None = typer.Option(None, "--document", help="Die eines Dokuments."),
    case: str | None = typer.Option(None, "--case", help="Die eines Vorgangs."),
    mine: bool = typer.Option(False, "--mine", help="Nur die eigenen."),
    status: str | None = typer.Option(
        None, "--status", help="pending, sent, acknowledged oder failed."
    ),
    target: str | None = typer.Option(None, "--target", help="Nur an dieses Ziel."),
    limit: int = typer.Option(50, "--limit"),
) -> None:
    """Übergaben, neueste zuerst; ohne Filter alle (Admin)."""
    page = get_client().get(
        SERVICE,
        "handover/transfers",
        params={
            "document_id": document,
            "case_id": case,
            "mine": "true" if mine else None,
            "status": status,
            "target_id": target,
            "limit": limit,
        },
    )
    emit(page["items"], output_format=output_format(ctx), columns=_TRANSFER_COLUMNS)


@transfers_app.command("show")
def transfers_show_cmd(ctx: typer.Context, transfer_id: str) -> None:
    """Eine Übergabe mit Dokumenten, Manifest und Quittung."""
    emit(
        get_client().get(SERVICE, f"handover/transfers/{transfer_id}"),
        output_format=output_format(ctx),
    )


@transfers_app.command("start")
def transfers_start_cmd(
    ctx: typer.Context,
    target: str = typer.Option(..., "--target", help="Id des Ziels."),
    kind: str = typer.Option(..., "--kind", help="document, folder oder case."),
    object_id: str = typer.Option(..., "--id", help="Id des Objekts."),
    pdf: bool = typer.Option(False, "--pdf", help="Auch die PDF-Fassung."),
    no_original: bool = typer.Option(False, "--no-original", help="Ohne Originaldatei."),
    no_metadata: bool = typer.Option(False, "--no-metadata", help="Ohne Metadaten."),
    note: str | None = typer.Option(
        None, "--note", help="Vermerk zur Zuständigkeit (bei einem Vorgang)."
    ),
) -> None:
    """Stößt eine Übergabe an; sie läuft im Hintergrund (`transfers show`)."""
    emit(
        get_client().post(
            SERVICE,
            "handover/transfers",
            json_body={
                "target_id": target,
                "kind": kind,
                "id": object_id,
                "include_original": not no_original,
                "include_pdf": pdf,
                "include_metadata": not no_metadata,
                "responsibility_note": note,
            },
        ),
        output_format=output_format(ctx),
    )


@transfers_app.command("retry")
def transfers_retry_cmd(ctx: typer.Context, transfer_id: str) -> None:
    """Wiederholt eine fehlgeschlagene Übergabe (Auftraggeber oder Admin)."""
    emit(
        get_client().post(SERVICE, f"handover/transfers/{transfer_id}/retry"),
        output_format=output_format(ctx),
    )
