"""Signing authority (P109-S3, ADR 0293 Decision 2): who may give the
Schlusszeichnung and the Billigung on circulation routes - permission-service.
Changing the rules needs `admin.signing_authority` (role „Zeichnungsbefugnisse
verwalten"); reading and checking are open."""

from __future__ import annotations

from urllib.parse import quote

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

signing_app = typer.Typer(help="Zeichnungsbefugnisse (Schlusszeichnung, Billigung).")

SERVICE = "permission-service"
_KINDS = ("schlusszeichnen", "billigen")


def register(app: typer.Typer) -> None:
    app.add_typer(signing_app, name="signing-authority")


def _rows(rules: list[dict]) -> list[dict]:
    return [
        {
            "id": r["id"],
            "type": "alle" if r["object_type_id"] is None else r["object_type_id"],
            "kinds": ", ".join(r["kinds"]),
            "who": f"{r['principal_type']}: {r['principal_name']}",
            "reserved": "Vorbehalt" if r["reserved"] else "",
            "note": r["note"],
        }
        for r in rules
    ]


@signing_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    """Die Regeln; ein Typ ohne Regel ist frei."""
    rules = get_client().get(SERVICE, "signing-authority/rules")
    if output_format(ctx) == "json":
        emit(rules, output_format="json")
        return
    emit(_rows(rules), output_format="table",
         columns=["id", "type", "kinds", "who", "reserved", "note"])  # fmt: skip


@signing_app.command("add")
def add_cmd(
    ctx: typer.Context,
    role: str | None = typer.Option(None, "--role", help="Rollenname"),
    group: str | None = typer.Option(None, "--group", help="Organisationseinheit/Gruppe"),
    object_type_id: int | None = typer.Option(None, "--type", help="Dokumenttyp; ohne: alle"),
    kind: list[str] = typer.Option(
        ["schlusszeichnen"], "--kind", help="schlusszeichnen und/oder billigen"
    ),
    reserved: bool = typer.Option(False, "--reserved", help="Zeichnungsvorbehalt"),
    note: str = typer.Option("", "--note"),
) -> None:
    if (role is None) == (group is None):
        raise typer.BadParameter("Genau eines von --role oder --group")
    for value in kind:
        if value not in _KINDS:
            raise typer.BadParameter(f"--kind: {', '.join(_KINDS)}")
    rule = get_client().post(
        SERVICE,
        "signing-authority/rules",
        json_body={
            "object_type_id": object_type_id,
            "kinds": list(dict.fromkeys(kind)),
            "principal_type": "role" if role else "group",
            "principal_name": role or group,
            "reserved": reserved,
            "note": note,
        },
    )
    emit(rule, output_format=output_format(ctx))


@signing_app.command("remove")
def remove_cmd(rule_id: str) -> None:
    get_client().delete(SERVICE, f"signing-authority/rules/{quote(rule_id, safe='')}")
    typer.echo(f"Regel {rule_id} entfernt.")


@signing_app.command("check")
def check_cmd(
    ctx: typer.Context,
    principal_id: str,
    object_type_id: list[int] = typer.Option([], "--type", help="Dokumenttyp(en)"),
    kind: str = typer.Option("schlusszeichnen", "--kind"),
) -> None:
    """Darf die Person für Dokumente dieser Typen schlusszeichnen/billigen?"""
    params: dict = {"principal_id": principal_id, "kind": kind}
    if object_type_id:
        params["object_type_id"] = object_type_id
    result = get_client().get(SERVICE, "signing-authority/check", params=params)
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    if not result["restricted"]:
        typer.echo("Keine Regel betrifft diese Typen - frei.")
    elif result["allowed"]:
        typer.echo("Befugt (i.A.).")
    else:
        missing = ", ".join("alle" if t is None else str(t) for t in result["missing"])
        reserved = " (Zeichnungsvorbehalt)" if result["reserved"] else ""
        typer.echo(
            f"Nicht befugt für Typ {missing}{reserved} - nur in Vertretung einer befugten Person."
        )
        raise typer.Exit(1)
