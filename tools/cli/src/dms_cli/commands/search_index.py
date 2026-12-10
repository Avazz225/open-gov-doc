"""The search index's full reindex (P107-S1, ADR 0291): start one and follow
it. search-service; needs `admin.monitoring` (role `domain-admin-monitoring`)."""

from __future__ import annotations

import time

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

search_index_app = typer.Typer(help="Suchindex neu aufbauen.")

_STATES = {
    "queued": "wartet",
    "running": "läuft",
    "completed": "fertig",
    "failed": "fehlgeschlagen",
}
_PHASES = {"documents": "Dokumente", "references": "Handakten-Verweise"}


def register(app: typer.Typer) -> None:
    app.add_typer(search_index_app, name="search-index")


def _row(run: dict) -> dict:
    return {
        "id": run["id"],
        "state": _STATES.get(run["state"], run["state"]),
        "phase": _PHASES.get(run["phase"], run["phase"]),
        "documents": run["documents_done"],
        "failed": run["documents_failed"],
        "renditions": run["renditions_requested"],
        "references": run["references_done"],
        "started_by": run["started_by"],
    }


def _print(ctx: typer.Context, runs: list[dict]) -> None:
    if output_format(ctx) == "json":
        emit(runs, output_format="json")
        return
    emit(
        [_row(r) for r in runs],
        output_format="table",
        columns=[
            "id",
            "state",
            "phase",
            "documents",
            "failed",
            "renditions",
            "references",
            "started_by",
        ],  # fmt: skip
    )
    for run in runs:
        if run.get("error"):
            typer.echo(f"Fehler in {run['id']}: {run['error']}")


@search_index_app.command("status")
def status_cmd(ctx: typer.Context) -> None:
    """Die letzten Neuaufbauten des Suchindex."""
    _print(ctx, get_client().get("search-service", "reindex"))


@search_index_app.command("rebuild")
def rebuild_cmd(
    ctx: typer.Context,
    wait: bool = typer.Option(False, "--wait", help="Bis zum Ende verfolgen."),
    interval: float = typer.Option(5.0, "--interval", help="Sekunden zwischen den Abfragen."),
) -> None:
    """Suchindex neu aufbauen: alle Dokumente neu einlesen, Klartext ohne
    Suchtext nachholen, Handakten-Verweise ergänzen. Läuft im Hintergrund
    weiter, auch über Neustarts hinweg."""
    client = get_client()
    run = client.post("search-service", "reindex", json_body={})
    if wait:
        while run["state"] in ("queued", "running"):
            if output_format(ctx) != "json":
                typer.echo(
                    f"{_STATES.get(run['state'], run['state'])} - "
                    f"{_PHASES.get(run['phase'], run['phase'])}: {run['documents_done']} "
                    f"Dokumente, {run['references_done']} Verweise"
                )
            time.sleep(interval)
            runs = client.get("search-service", "reindex")
            run = next((r for r in runs if r["id"] == run["id"]), run)
    _print(ctx, [run])
    if run["state"] == "failed":
        raise typer.Exit(code=1)
