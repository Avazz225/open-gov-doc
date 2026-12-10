"""Paper items (P108-S6/S8, ADR 0292 Decision 3): where the paper lies, who
has it lent, what is overdue - document-service. Lending, returning and
moving need the right to change the document."""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

paper_app = typer.Typer(help="Papierstücke: Standort, Ausleihe, Überfälliges.")

SERVICE = "document-service"


def register(app: typer.Typer) -> None:
    app.add_typer(paper_app, name="paper")


def _doc(document_id: str, action: str) -> str:
    return f"documents/{quote(document_id, safe='')}/{action}"


@paper_app.command("lent")
def lent_cmd(
    ctx: typer.Context,
    overdue: bool = typer.Option(False, "--overdue", help="Nur überfällige."),
) -> None:
    """Ausgeliehene Papierstücke, die am längsten überfälligen zuerst."""
    rows = get_client().get(SERVICE, "paper/lent", params={"overdue_only": overdue or None})
    if output_format(ctx) == "json":
        emit(rows, output_format="json")
        return
    today = date.today().isoformat()
    emit(
        [
            {
                "id": r["id"],
                "title": r["title"],
                "lent_to": r["lent_to"],
                "lent_due": r["lent_due"],
                "overdue": "ÜBERFÄLLIG" if (r.get("lent_due") or "9999") < today else "",
                "location": r.get("location_key") or "",
            }
            for r in rows
        ],
        output_format="table",
        columns=["id", "title", "lent_to", "lent_due", "overdue", "location"],
    )


@paper_app.command("lend")
def lend_cmd(
    ctx: typer.Context,
    document_id: str,
    to: str = typer.Option(..., "--to", help="Benutzername oder Name"),
    due: str = typer.Option(..., "--due", help="Rückgabe bis, JJJJ-MM-TT"),
) -> None:
    emit(
        get_client().post(
            SERVICE, _doc(document_id, "lend"), json_body={"lent_to": to, "due": due}
        ),
        output_format=output_format(ctx),
    )


@paper_app.command("return")
def return_cmd(ctx: typer.Context, document_id: str) -> None:
    emit(get_client().post(SERVICE, _doc(document_id, "return")), output_format=output_format(ctx))


@paper_app.command("move")
def move_cmd(
    ctx: typer.Context,
    document_id: str,
    location: str = typer.Option("", "--location", help="Schlüssel aus „Standorte“; leer = keiner"),
) -> None:
    emit(
        get_client().put(
            SERVICE, _doc(document_id, "location"), json_body={"location_key": location or None}
        ),
        output_format=output_format(ctx),
    )
