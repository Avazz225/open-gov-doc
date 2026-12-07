"""Reorganisation runs (P105-S61, ADR 0289 Decision 7): after an
organisational change, reorg-service moves every mapped source folder (with
its subtree) below a new parent folder and gives the moved folders, their
documents and the linked cases the new responsible unit (attribute
"Federführung" by default). A dry run ("plan") lists every change first; the
run itself is batched, resumable and four-eyes (`reorg.run.start`). Needs
`admin.reorganisation` (role `domain-admin-reorganisation`)."""

from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

reorg_app = typer.Typer(help="Reorganisation: Akten nach einer Organisationsänderung neu zuordnen.")

SERVICE = "reorg-service"
STATES = {
    "draft": "Entwurf",
    "planning": "Probelauf läuft",
    "planned": "Probelauf abgeschlossen",
    "plan_failed": "Probelauf fehlgeschlagen",
    "awaiting_approval": "wartet auf Freigabe (Vier-Augen-Prinzip)",
    "queued": "in der Warteschlange",
    "running": "läuft",
    "paused": "pausiert",
    "completed": "abgeschlossen",
    "completed_with_errors": "abgeschlossen mit Fehlern",
    "failed": "fehlgeschlagen",
}
KINDS = {"folder": "Akte/Ordner", "document": "Dokument", "case": "Vorgang"}
# States in which reorg-service is still working on the run.
_ACTIVE = {"planning", "queued", "running"}
# Final states that make the CLI exit with 1.
_FAILED = {"completed_with_errors", "failed", "plan_failed"}
_RUN_COLUMNS = ["id", "name", "state", "folders", "documents", "cases", "progress"]

# Indirection so the tests don't actually wait while polling.
_sleep = time.sleep


def register(app: typer.Typer) -> None:
    app.add_typer(reorg_app, name="reorg")


def _state(run: dict) -> str:
    return STATES.get(run["state"], run["state"])


def _percent(value: float | None) -> str:
    return f"{value or 0:.1f}".replace(".", ",").removesuffix(",0") + " %"


def _run_row(run: dict) -> dict:
    counts = run.get("counts") or {}
    return {
        "id": run["id"],
        "name": run["name"],
        "state": _state(run),
        "folders": counts.get("folders", 0),
        "documents": counts.get("documents", 0),
        "cases": counts.get("cases", 0),
        "progress": _percent(run.get("progress_percent")),
    }


def _exit_for(run: dict) -> None:
    if run["state"] in _FAILED:
        raise typer.Exit(1)


def load_mapping(path: Path) -> list[dict]:
    """CSV (columns source_folder_id,target_parent_id,value) or JSON (the list)."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise typer.BadParameter(f"Datei nicht lesbar: {exc}") from None
    if path.suffix.lower() == ".json":
        try:
            rows = json.loads(text)
        except ValueError as exc:
            raise typer.BadParameter(f"Kein gültiges JSON: {exc}") from None
        if not isinstance(rows, list):
            raise typer.BadParameter("Das JSON muss eine Liste von Zuordnungen sein.")
    else:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or "source_folder_id" not in reader.fieldnames:
            raise typer.BadParameter(
                "Die CSV braucht die Spalten source_folder_id,target_parent_id,value."
            )
        rows = list(reader)
    mapping = []
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise typer.BadParameter(f"Zeile {number}: keine Zuordnung.")
        source = (row.get("source_folder_id") or "").strip()
        if not source:
            continue
        target = (row.get("target_parent_id") or "").strip() or None
        value = (row.get("value") or "").strip() or None
        if target is None and value is None:
            raise typer.BadParameter(
                f"Zeile {number}: neuen übergeordneten Ordner oder neuen Wert angeben."
            )
        mapping.append({"source_folder_id": source, "target_parent_id": target, "value": value})
    if not mapping:
        raise typer.BadParameter("Die Zuordnung ist leer.")
    return mapping


def _progress_line(run: dict) -> str:
    counts = run.get("counts") or {}
    line = (
        f"Fortschritt: {_percent(run.get('progress_percent'))} - {counts.get('done', 0)} erledigt,"
        f" {counts.get('failed', 0)} fehlgeschlagen, {counts.get('skipped', 0)} übersprungen"
        f" von {counts.get('total', 0)}"
    )
    if run.get("copies_per_minute") is not None:
        line += f" ({run['copies_per_minute']:.0f} pro Minute)"
    return line


def _print_run(run: dict) -> None:
    counts = run.get("counts") or {}
    typer.echo(f"{run['name']} ({run['id']}): {_state(run)}")
    typer.echo(
        f"Attribut: {run.get('attribute')} · Kennzeichen nur bei Konflikt neu: "
        f"{'ja' if run.get('renumber_on_conflict') else 'nein'}"
    )
    typer.echo(
        f"Akten/Ordner: {counts.get('folders', 0)}, Dokumente: {counts.get('documents', 0)},"
        f" Vorgänge: {counts.get('cases', 0)} (gesamt {counts.get('total', 0)})"
    )
    if run["state"] not in ("draft", "planning", "planned", "plan_failed"):
        typer.echo(_progress_line(run))
    for problem in run.get("problems") or []:
        typer.echo(f"Problem: Quellordner {problem['source_folder_id']}: {problem['reason']}")
    if run["state"] == "awaiting_approval":
        typer.echo("Der Lauf wartet auf Freigabe durch eine zweite Person (Vier-Augen-Prinzip).")
    if run.get("error"):
        typer.echo(f"Fehler: {run['error']}", err=True)


def _wait(run: dict, interval: float, show_progress: bool) -> dict:
    while run["state"] in _ACTIVE:
        _sleep(interval)
        run = get_client().get(SERVICE, f"runs/{run['id']}")
        if show_progress and run["state"] in ("queued", "running"):
            typer.echo(_progress_line(run))
    return run


def _emit_run(ctx: typer.Context, run: dict) -> None:
    if output_format(ctx) == "json":
        emit(run, output_format="json")
    else:
        _print_run(run)


@reorg_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    """Alle Reorganisationsläufe."""
    runs = get_client().get(SERVICE, "runs")
    if output_format(ctx) == "json":
        emit(runs, output_format="json")
        return
    emit([_run_row(r) for r in runs], output_format="table", columns=_RUN_COLUMNS)


@reorg_app.command("show")
def show_cmd(ctx: typer.Context, run_id: str = typer.Argument(..., help="Die Lauf-ID.")) -> None:
    """Ein Lauf mit Zählern, Problemen und Fortschritt."""
    _emit_run(ctx, get_client().get(SERVICE, f"runs/{run_id}"))


@reorg_app.command("create")
def create_cmd(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Name des Laufs."),
    mapping: Path = typer.Option(
        ...,
        "--mapping",
        help="CSV (source_folder_id,target_parent_id,value) oder JSON-Liste der Zuordnungen.",
    ),
    attribute: str = typer.Option(
        "Federführung", "--attribute", help="Das Attribut für die neue Zuständigkeit."
    ),
    no_renumber: bool = typer.Option(
        False, "--no-renumber", help="Kennzeichen auch bei Konflikt nicht neu vergeben."
    ),
) -> None:
    """Legt einen Lauf im Entwurf an (danach `dms reorg plan`)."""
    body = {
        "name": name,
        "attribute": attribute,
        "renumber_on_conflict": not no_renumber,
        "mapping": load_mapping(mapping),
    }
    run = get_client().post(SERVICE, "runs", json_body=body)
    if output_format(ctx) == "json":
        emit(run, output_format="json")
        return
    typer.echo(f"Lauf angelegt: {run['id']} ({len(body['mapping'])} Zuordnung(en)).")


@reorg_app.command("plan")
def plan_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Die Lauf-ID."),
    wait: bool = typer.Option(False, "--wait", help="Warten, bis der Probelauf fertig ist."),
    interval: float = typer.Option(3.0, "--interval", min=0.0, help="Abfrageabstand in Sekunden."),
) -> None:
    """Probelauf: listet alles, was sich ändern würde - ändert nichts."""
    run = get_client().post(SERVICE, f"runs/{run_id}/plan")
    if wait:
        run = _wait(run, interval, show_progress=False)
    _emit_run(ctx, run)
    _exit_for(run)


@reorg_app.command("start")
def start_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Die Lauf-ID."),
    wait: bool = typer.Option(False, "--wait", help="Fortschritt zeigen, bis der Lauf endet."),
    interval: float = typer.Option(5.0, "--interval", min=0.0, help="Abfrageabstand in Sekunden."),
) -> None:
    """Startet den Lauf (oder wiederholt die fehlgeschlagenen Objekte);
    braucht ggf. die Freigabe einer zweiten Person."""
    run = get_client().post(SERVICE, f"runs/{run_id}/start")
    if wait:
        run = _wait(run, interval, show_progress=output_format(ctx) != "json")
    _emit_run(ctx, run)
    _exit_for(run)


@reorg_app.command("pause")
def pause_cmd(ctx: typer.Context, run_id: str = typer.Argument(..., help="Die Lauf-ID.")) -> None:
    """Pausiert den Lauf nach dem laufenden Abschnitt (fortsetzen mit `start`)."""
    _emit_run(ctx, get_client().post(SERVICE, f"runs/{run_id}/pause"))


@reorg_app.command("items")
def items_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Die Lauf-ID."),
    kind: str | None = typer.Option(None, "--kind", help="folder, document oder case."),
    state: str | None = typer.Option(None, "--state", help="planned, done, failed oder skipped."),
    limit: int = typer.Option(100, "--limit", min=1, max=1000, help="Höchstens so viele."),
    offset: int = typer.Option(0, "--offset", min=0, help="Ab diesem Eintrag."),
) -> None:
    """Die geplanten bzw. bearbeiteten Objekte eines Laufs."""
    if kind is not None and kind not in KINDS:
        raise typer.BadParameter("--kind: folder, document oder case")
    page = get_client().get(
        SERVICE,
        f"runs/{run_id}/items",
        params={"kind": kind, "state": state, "limit": limit, "offset": offset},
    )
    if output_format(ctx) == "json":
        emit(page, output_format="json")
        return
    rows = [
        {
            "kind": KINDS.get(i["kind"], i["kind"]),
            "object": i.get("label") or i["object_id"],
            "object_id": i["object_id"],
            "new_parent": i.get("new_parent_id") or "",
            "value": i.get("value") or "",
            "state": i["state"],
            "error": i.get("error") or "",
        }
        for i in page["items"]
    ]
    emit(
        rows,
        output_format="table",
        columns=["kind", "object", "object_id", "new_parent", "value", "state", "error"],
    )
    typer.echo(f"{len(rows)} von {page['total']} Einträgen (ab {offset}).")


@reorg_app.command("report")
def report_cmd(ctx: typer.Context, run_id: str = typer.Argument(..., help="Die Lauf-ID.")) -> None:
    """Bericht: Ergebnis je Art, neu vergebene Kennzeichen, Fehler."""
    report = get_client().get(SERVICE, f"runs/{run_id}/report")
    run = report["run"]
    if output_format(ctx) == "json":
        emit(report, output_format="json")
        _exit_for(run)
        return
    typer.echo(f"{run['name']} ({run['id']}): {_state(run)}")
    rows = [
        {"kind": KINDS.get(kind, kind), **counts}
        for kind, counts in (report.get("by_kind") or {}).items()
    ]
    emit(rows, output_format="table", columns=["kind", "done", "failed", "skipped", "planned"])
    if report["renumbered"]:
        typer.echo("Neu vergebene Kennzeichen:")
        for entry in report["renumbered"]:
            typer.echo(f"  {entry['document_id']}: {entry['before']} -> {entry['after']}")
    for error in report["errors"]:
        typer.echo(
            f"Fehler: {KINDS.get(error['kind'], error['kind'])} {error['object_id']}:"
            f" {error['error']}",
            err=True,
        )
    _exit_for(run)


@reorg_app.command("delete")
def delete_cmd(run_id: str = typer.Argument(..., help="Die Lauf-ID.")) -> None:
    """Löscht einen Lauf (nicht während er arbeitet oder auf Freigabe wartet)."""
    get_client().delete(SERVICE, f"runs/{run_id}")
    typer.echo("Lauf gelöscht.")
