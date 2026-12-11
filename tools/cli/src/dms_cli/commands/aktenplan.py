"""The Aktenplan (P109-S5, ADR 0293 Decisions 4 and 6) - object-type-service.
Reading is open; drafting, importing and releasing need `admin.aktenplan`
(role „Aktenplan verwalten")."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

aktenplan_app = typer.Typer(help="Aktenplan: Entwurf, Tabellen-Import, Vergleich, Freigabe.")

SERVICE = "object-type-service"
_FIELDS = ("kennzeichen", "title", "parent", "level", "aussonderungsart", "retention_years",
           "description")  # fmt: skip


def register(app: typer.Typer) -> None:
    app.add_typer(aktenplan_app, name="aktenplan")


def _unit_rows(units: list[dict]) -> list[dict]:
    depth: dict[str, int] = {}
    rows = []
    for unit in units:
        level = depth.get(unit["parent_unit_id"], -1) + 1 if unit["parent_unit_id"] else 0
        depth[unit["unit_id"]] = level
        rows.append(
            {
                "kennzeichen": "  " * level + unit["kennzeichen"],
                "title": unit["title"],
                "art": unit["aussonderungsart"] or "",
                "years": "" if unit["retention_years"] is None else unit["retention_years"],
                "leaf": "Betreff" if unit["leaf"] else "",
                "state": "stillgelegt" if unit["stillgelegt"] else "",
            }
        )
    return rows


@aktenplan_app.command("show")
def show_cmd(
    ctx: typer.Context,
    draft: bool = typer.Option(
        False, "--draft", help="Den Entwurf statt der freigegebenen Fassung"
    ),
) -> None:
    """Die Einheiten als Baum (Kennzeichen eingerückt)."""
    client = get_client()
    state = client.get(SERVICE, "aktenplan")
    version = state["draft"] if draft else state["released"]
    if version is None:
        raise typer.BadParameter("Kein Entwurf" if draft else "Noch keine freigegebene Fassung")
    units = client.get(SERVICE, f"aktenplan/versions/{version['id']}/units")
    if output_format(ctx) == "json":
        emit(units, output_format="json")
        return
    emit(_unit_rows(units), output_format="table",
         columns=["kennzeichen", "title", "art", "years", "leaf", "state"])  # fmt: skip


@aktenplan_app.command("draft")
def draft_cmd(ctx: typer.Context, note: str = typer.Option("", "--note")) -> None:
    """Einen Entwurf anlegen (eine Kopie der freigegebenen Fassung)."""
    emit(get_client().post(SERVICE, "aktenplan/draft", json_body={"note": note}),
         output_format=output_format(ctx))  # fmt: skip


@aktenplan_app.command("discard")
def discard_cmd() -> None:
    """Den Entwurf verwerfen."""
    get_client().delete(SERVICE, "aktenplan/draft")
    typer.echo("Entwurf verworfen.")


@aktenplan_app.command("import")
def import_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, help="CSV oder XLSX"),
    column: list[str] = typer.Option(
        [], "--column", help="Feld=Spalte, z. B. kennzeichen=Nummer (ohne: geraten)"
    ),
    apply: bool = typer.Option(False, "--apply", help="In den Entwurf schreiben (sonst Vorschau)"),
) -> None:
    """Eine Tabelle in den Entwurf: ohne --apply nur die Vorschau."""
    mapping: dict[str, str] = {}
    for pair in column:
        field, _, name = pair.partition("=")
        if field not in _FIELDS or not name:
            raise typer.BadParameter(f"--column Feld=Spalte, Felder: {', '.join(_FIELDS)}")
        mapping[field] = name
    client = get_client()
    params = {"filename": path.name}
    if not mapping:
        guessed = client.request("POST", SERVICE, "aktenplan/draft/import/preview",
                                 params=params, content=path.read_bytes()).json()  # fmt: skip
        mapping = guessed["mapping"]
        typer.echo(f"Spalten: {', '.join(guessed['columns'])}", err=True)
        typer.echo(f"Zuordnung (geraten): {json.dumps(mapping, ensure_ascii=False)}", err=True)
    params["mapping"] = json.dumps(mapping)
    target = "aktenplan/draft/import" if apply else "aktenplan/draft/import/preview"
    result = client.request("POST", SERVICE, target, params=params,
                            content=path.read_bytes()).json()  # fmt: skip
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    columns = ["row", "kennzeichen", "title", "status", "parent_kennzeichen", "error"]
    emit([{k: r[k] for k in columns} for r in result["rows"]], output_format="table",
         columns=columns)  # fmt: skip
    typer.echo(", ".join(f"{k}: {v}" for k, v in result["counts"].items()))


@aktenplan_app.command("diff")
def diff_cmd(ctx: typer.Context) -> None:
    """Was die Freigabe ändern würde."""
    diff = get_client().get(SERVICE, "aktenplan/draft/diff")
    if output_format(ctx) == "json":
        emit(diff, output_format="json")
        return
    rows = [
        {"change": "neu", "kennzeichen": u["kennzeichen"], "title": u["title"]} for u in diff["new"]
    ]
    rows += [
        {
            "change": "geändert: " + ", ".join(c["fields"]),
            "kennzeichen": c["unit"]["kennzeichen"],
            "title": c["unit"]["title"],
        }
        for c in diff["changed"]
    ]
    rows += [
        {"change": "stillgelegt", "kennzeichen": u["kennzeichen"], "title": u["title"]}
        for u in diff["stillgelegt"]
    ]
    rows += [{"change": "fehlt", "kennzeichen": u["kennzeichen"], "title": u["title"]}
             for u in diff["removed"]]  # fmt: skip
    emit(rows, output_format="table", columns=["change", "kennzeichen", "title"])


@aktenplan_app.command("release")
def release_cmd(ctx: typer.Context) -> None:
    """Den Entwurf als neue Fassung freigeben."""
    emit(get_client().post(SERVICE, "aktenplan/draft/release"), output_format=output_format(ctx))


@aktenplan_app.command("xdomea-import")
def xdomea_import_cmd(
    ctx: typer.Context,
    path: Path = typer.Argument(..., exists=True, dir_okay=False, help="Empfangene 0301 (XML)"),
    own_name: str = typer.Option("OG Doc", "--own-name", help="Eigene Behörde (Absender der 0302)"),
    receipt: Path | None = typer.Option(None, "--receipt", help="Die 0302 hierhin schreiben"),
) -> None:
    """Eine empfangene xdomea-0301 in den Entwurf (P109-S6b); freigeben bleibt `release`."""
    result = get_client().request(
        "POST", SERVICE, "aktenplan/xdomea/import", params={"own_name": own_name},
        content=path.read_bytes(),
    ).json()  # fmt: skip
    if receipt is not None and result.get("receipt"):
        receipt.write_text(result["receipt"], encoding="utf-8")
        typer.echo(f"Empfangsbestätigung 0302: {receipt}", err=True)
    if output_format(ctx) == "json":
        emit({k: v for k, v in result.items() if k != "receipt"}, output_format="json")
        return
    typer.echo(
        f"{result['bezeichnung']} von {result['sender'] or '–'} (xdomea {result['version']})"
    )
    typer.echo(", ".join(f"{k}: {v}" for k, v in result["counts"].items()))
    for row in result["rows"]:
        typer.echo(f"  {row['kennzeichen']}: {row['error']}")


@aktenplan_app.command("xdomea-export")
def xdomea_export_cmd(
    output: Path = typer.Option(..., "--output", "-o", help="Zieldatei (XML)"),
    version: str = typer.Option("4.0.0", "--version", help="4.0.0 oder 3.1.0"),
    recipient: str = typer.Option("Empfänger", "--recipient"),
    sender: str = typer.Option("OG Doc", "--sender"),
    bezeichnung: str = typer.Option("Aktenplan", "--name", help="Bezeichnung des Aktenplans"),
) -> None:
    """Die freigegebene Fassung als xdomea-0301 (P109-S6b)."""
    data = get_client().get_bytes(
        SERVICE, "aktenplan/xdomea/export",
        params={"version": version, "recipient": recipient, "sender": sender,
                "bezeichnung": bezeichnung},
    )  # fmt: skip
    output.write_bytes(data)
    typer.echo(f"0301 geschrieben: {output}")
