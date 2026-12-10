"""Value lists (P108-S2, ADR 0292 Decision 1): central catalogues for `choice`
attributes - wrapper around object-type-service `/value-lists`. Reading is
open; changes need `admin.object_config` (role „Objekttyp-/Workflow-
Konfiguration")."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

value_list_app = typer.Typer(help="Wertelisten (Auswahllisten) für Attribute vom Typ choice.")

SERVICE = "object-type-service"


def register(app: typer.Typer) -> None:
    app.add_typer(value_list_app, name="value-list")


def _path(name: str, *rest: str) -> str:
    return "/".join(["value-lists", quote(name, safe=""), *(quote(r, safe="") for r in rest)])


@value_list_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    emit(
        get_client().get(SERVICE, "value-lists"),
        output_format=output_format(ctx),
        columns=["name", "description", "entries", "active_entries", "updated_at"],
    )


@value_list_app.command("show")
def show_cmd(
    ctx: typer.Context,
    name: str,
    active_only: bool = typer.Option(False, "--active-only", help="Nur aktive Einträge."),
) -> None:
    """Die Einträge einer Liste und die Objekttypen, die sie nutzen."""
    result = get_client().get(SERVICE, _path(name), params={"active_only": active_only or None})
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    emit(result["entries"], output_format="table", columns=["key", "label", "active", "sort_order"])
    typer.echo(f"Genutzt von: {', '.join(result['used_by']) or '-'}")


@value_list_app.command("create")
def create_cmd(
    ctx: typer.Context,
    name: str,
    description: str = typer.Option("", "--description"),
    csv_file: Path | None = typer.Option(
        None, "--csv", exists=True, dir_okay=False, help="Einträge gleich aus einer CSV-Datei."
    ),
) -> None:
    """Legt eine Liste an, optional gleich mit Einträgen aus einer CSV-Datei."""
    client = get_client()
    result = client.post(
        SERVICE, "value-lists", json_body={"name": name, "description": description}
    )
    if csv_file is not None:
        imported = client.request(
            "POST", SERVICE, _path(name, "import"), content=csv_file.read_bytes()
        ).json()
        typer.echo(_import_line(imported))
        result = client.get(SERVICE, _path(name))
    emit(
        {k: result[k] for k in ("name", "description")} | {"entries": len(result["entries"])},
        output_format=output_format(ctx),
    )


@value_list_app.command("set-entry")
def set_entry_cmd(
    ctx: typer.Context,
    name: str,
    key: str,
    label: str | None = typer.Option(None, "--label"),
    description: str | None = typer.Option(None, "--description"),
    sort_order: int | None = typer.Option(None, "--sort-order"),
) -> None:
    """Legt einen Eintrag an oder ändert ihn (Schlüssel bleibt, was gespeichert ist)."""
    body = {
        k: v
        for k, v in (("label", label), ("description", description), ("sort_order", sort_order))
        if v is not None
    }
    emit(
        get_client().put(SERVICE, _path(name, "entries", key), json_body=body),
        output_format=output_format(ctx),
    )


@value_list_app.command("deactivate")
def deactivate_cmd(ctx: typer.Context, name: str, key: str) -> None:
    """Deaktiviert einen Eintrag: nicht mehr wählbar, gespeicherte Werte bleiben gültig."""
    emit(
        get_client().put(SERVICE, _path(name, "entries", key), json_body={"active": False}),
        output_format=output_format(ctx),
    )


@value_list_app.command("activate")
def activate_cmd(ctx: typer.Context, name: str, key: str) -> None:
    emit(
        get_client().put(SERVICE, _path(name, "entries", key), json_body={"active": True}),
        output_format=output_format(ctx),
    )


def _import_line(result: dict) -> str:
    line = (
        f"{result['created']} neu, {result['updated']} geändert, {result['unchanged']} unverändert"
    )
    if result["errors"]:
        line += f", {len(result['errors'])} Fehler:\n  " + "\n  ".join(result["errors"])
    return line


@value_list_app.command("import")
def import_cmd(
    ctx: typer.Context,
    name: str,
    csv_file: Path = typer.Argument(..., exists=True, dir_okay=False),
) -> None:
    """CSV mit Kopfzeile `key,label[,description[,active]]` (`;` oder `,`):
    Einträge werden über den Schlüssel aktualisiert, neue ergänzt, nichts gelöscht."""
    result = (
        get_client()
        .request("POST", SERVICE, _path(name, "import"), content=csv_file.read_bytes())
        .json()
    )
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    typer.echo(_import_line(result))
    if result["errors"]:
        raise typer.Exit(1)


@value_list_app.command("delete")
def delete_cmd(
    name: str,
    yes: bool = typer.Option(False, "--yes", help="Ohne Rückfrage."),
) -> None:
    """Löscht eine Liste, die kein Objekttyp nutzt."""
    if not yes and not typer.confirm(f"Werteliste {name!r} löschen?"):
        raise typer.Abort()
    get_client().delete(SERVICE, _path(name))
    typer.echo(f"Werteliste {name!r} gelöscht.")
