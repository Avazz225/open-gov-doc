"""Migration from legacy systems (P105-S2, ADR 0283) - import-service
`/runs/*`. Needs `admin.import_management` (role `domain-admin-import`)
and write access to the target folder.

- `start SOURCE --target FOLDER`: SOURCE is a local directory (its files
  are sent one by one), a `.zip` file, or with `--server-path` a directory
  below the server's allowed roots. Without `--production` the run only
  validates; `load` then loads the validated run.
- `runs`/`show`/`items`/`report`: what happened, the reconciliation report
  as JSON or CSV (`--csv FILE`).
- `load`: a validated run for real, or a failed/partly failed one again
  (it continues where it stopped).
- `delete`: a run that wrote nothing.

A directory or ZIP may carry `manifest.csv` or `manifest.json` at its root
(titles, folders, versions, object types, attributes, original dates); see
docs/services/import-service.md."""

from __future__ import annotations

import time
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

imports_app = typer.Typer(help="Import aus Fremdsystemen (Dateiablagen, Manifeste, ZIP).")
SERVICE = "import-service"
RUN_COLUMNS = ["id", "name", "mode", "state", "source_kind", "target_folder_id", "created_at"]
ITEM_COLUMNS = ["position", "kind", "path", "state", "target_id", "versions_loaded", "error"]
_FINAL = {"validated", "completed", "completed_with_errors", "failed"}


def register(app: typer.Typer) -> None:
    app.add_typer(imports_app, name="import")


def _local_files(directory: Path) -> list[Path]:
    return sorted(
        p
        for p in directory.rglob("*")
        if p.is_file()
        and not p.is_symlink()
        and not any(part.startswith(".") for part in p.relative_to(directory).parts)
    )


def _wait(run_id: str) -> dict:
    client = get_client()
    while True:
        run = client.get(SERVICE, f"runs/{run_id}")
        if run["state"] in _FINAL:
            return run
        time.sleep(2)


def _summary(run: dict) -> str:
    counts = run.get("counts") or {}
    documents = ", ".join(f"{k} {v}" for k, v in (counts.get("documents") or {}).items())
    folders = ", ".join(f"{k} {v}" for k, v in (counts.get("folders") or {}).items())
    line = f"{run['state']}: Dokumente {documents or '-'}; Ordner {folders or '-'}"
    if run.get("error"):
        line += f" - {run['error']}"
    return line


def _finish(ctx: typer.Context, run: dict, wait: bool) -> None:
    if wait:
        run = _wait(run["id"])
    if output_format(ctx) == "json" or not wait:
        emit(run, output_format=output_format(ctx))
    else:
        typer.echo(f"Lauf {run['id']}")
        typer.echo(_summary(run))
    if wait and run["state"] in ("failed", "completed_with_errors"):
        raise typer.Exit(code=1)


@imports_app.command("start")
def start(
    ctx: typer.Context,
    source: str = typer.Argument(..., help="Lokales Verzeichnis, ZIP-Datei oder Serverpfad."),
    target: str = typer.Option(..., "--target", help="Zielordner (ID)."),
    name: str | None = typer.Option(None, help="Name des Laufs; ohne = Name der Quelle."),
    system: str = typer.Option("Dateiablage", help="Name des Altsystems (in der Herkunft)."),
    server_path: bool = typer.Option(
        False, "--server-path", help="SOURCE ist ein freigegebener Pfad auf dem Server."
    ),
    production: bool = typer.Option(False, "--production", help="Gleich laden statt nur prüfen."),
    wait: bool = typer.Option(False, "--wait", help="Auf das Ende warten."),
) -> None:
    """Legt einen Lauf an, füllt die Quelle und startet ihn."""
    client = get_client()
    local = Path(source)
    if not server_path and not local.exists():
        typer.echo(f"{source} gibt es nicht (Serverpfad? --server-path)", err=True)
        raise typer.Exit(code=2)
    body = {
        "name": name or (source if server_path else local.name),
        "source_kind": "path" if server_path else "upload",
        "source_path": source if server_path else None,
        "source_system": system,
        "target_folder_id": target,
        "mode": "production" if production else "validate",
    }
    run = client.post(SERVICE, "runs", json_body=body)
    if not server_path:
        if local.is_dir():
            files = _local_files(local)
            for index, path in enumerate(files, start=1):
                client.put_content(
                    SERVICE,
                    f"runs/{run['id']}/files",
                    content=path.read_bytes(),
                    params={"path": path.relative_to(local).as_posix()},
                )
                if output_format(ctx) != "json" and (index % 100 == 0 or index == len(files)):
                    typer.echo(f"{index}/{len(files)} Dateien gesendet", err=True)
        else:
            with open(local, "rb") as handle:
                client.post_files(
                    SERVICE,
                    f"runs/{run['id']}/zip",
                    data={},
                    files={"file": (local.name, handle, "application/zip")},
                )
    run = client.post(SERVICE, f"runs/{run['id']}/start")
    _finish(ctx, run, wait)


@imports_app.command("load")
def load(
    ctx: typer.Context,
    run_id: str,
    wait: bool = typer.Option(False, "--wait", help="Auf das Ende warten."),
) -> None:
    """Lädt einen geprüften Lauf oder setzt einen abgebrochenen fort."""
    _finish(
        ctx,
        get_client().post(SERVICE, f"runs/{run_id}/start", json_body={"mode": "production"}),
        wait,
    )


@imports_app.command("runs")
def list_runs(
    ctx: typer.Context, state: str | None = typer.Option(None, help="Nur ein Zustand.")
) -> None:
    emit(
        get_client().get(SERVICE, "runs", params={"state": state}),
        output_format=output_format(ctx),
        columns=RUN_COLUMNS,
    )


@imports_app.command("show")
def show(ctx: typer.Context, run_id: str) -> None:
    run = get_client().get(SERVICE, f"runs/{run_id}")
    if output_format(ctx) == "json":
        emit(run, output_format="json")
    else:
        emit(run, output_format=output_format(ctx))
        typer.echo(_summary(run))


@imports_app.command("items")
def items(
    ctx: typer.Context,
    run_id: str,
    state: str | None = typer.Option(None, help="pending, valid, invalid, loaded, failed …"),
    kind: str | None = typer.Option(None, help="folder oder document."),
) -> None:
    emit(
        get_client().get(SERVICE, f"runs/{run_id}/items", params={"state": state, "kind": kind}),
        output_format=output_format(ctx),
        columns=ITEM_COLUMNS,
    )


@imports_app.command("report")
def report(
    ctx: typer.Context,
    run_id: str,
    csv: Path | None = typer.Option(None, "--csv", help="Als CSV in diese Datei."),
) -> None:
    """Der Abgleichbericht."""
    client = get_client()
    if csv is not None:
        data = client.get_bytes(SERVICE, f"runs/{run_id}/report", params={"format": "csv"})
        csv.write_bytes(data)
        typer.echo(f"{len(data)} Byte nach {csv}")
        return
    built = client.get(SERVICE, f"runs/{run_id}/report")
    if output_format(ctx) == "json":
        emit(built, output_format="json")
        return
    emit(built["summary"], output_format=output_format(ctx))
    problems = [i for i in built["items"] if i["state"] not in ("loaded", "valid")]
    if problems:
        typer.echo(f"\n{len(problems)} Einträge mit Befund:")
        emit(problems, output_format=output_format(ctx), columns=["kind", "path", "state", "error"])


@imports_app.command("delete")
def delete(run_id: str) -> None:
    """Entfernt einen Lauf, der nichts geschrieben hat."""
    get_client().delete(SERVICE, f"runs/{run_id}")
    typer.echo(f"Lauf {run_id} entfernt")
