"""Migration from legacy systems (P105-S2/S3, ADR 0283) - import-service
`/runs/*` and `/mappings/*`. Needs `admin.import_management` (role
`domain-admin-import`) and write access to the target folder.

- `start SOURCE --target FOLDER`: SOURCE is a local directory (its files
  are sent one by one), a `.zip` file, or with `--server-path` a directory
  below the server's allowed roots. `--mode` validate (default), test (into
  a discardable test folder) or production; `--mapping` a saved mapping
  (id or name) or a JSON file; `--delta-of RUN` continues an earlier
  production run with what changed.
- `runs`/`show`/`items`/`report`: what happened, the reconciliation report
  as JSON or CSV (`--csv FILE`).
- `load`: a validated run as a test or for real, or a failed/partly failed
  one again (it continues where it stopped). A production start may wait
  for its four-eyes approval.
- `discard`: removes everything a test run loaded, completely.
- `delete`: a run that wrote nothing, or a discarded one.
- `mapping list|show|save|delete`: saved mappings.
- `connection list|save|test|delete` (P105-S5): saved CMIS connections; the
  password is read from a prompt or `--password-stdin`, never shown again.
  `start --cmis CONNECTION [REPOSITORY_PATH]` reads a CMIS repository.

A directory or ZIP may carry `manifest.csv` or `manifest.json` at its root
(titles, folders, versions, object types, attributes, original dates); see
docs/services/import-service.md."""

from __future__ import annotations

import json
import time
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

imports_app = typer.Typer(help="Import aus Fremdsystemen (Dateiablagen, Manifeste, ZIP).")
SERVICE = "import-service"
RUN_COLUMNS = ["id", "name", "mode", "state", "source_kind", "target_folder_id", "created_at"]
ITEM_COLUMNS = ["position", "kind", "path", "state", "target_id", "versions_loaded", "error"]
_FINAL = {
    "validated",
    "completed",
    "completed_with_errors",
    "failed",
    "awaiting_approval",
    "discarded",
}
mapping_app = typer.Typer(help="Gespeicherte Zuordnungen (Principals, Rechte, Typen, Felder).")
imports_app.add_typer(mapping_app, name="mapping")
connection_app = typer.Typer(help="CMIS-Verbindungen zu Fremdsystemen.")
imports_app.add_typer(connection_app, name="connection")
CONNECTION_COLUMNS = ["id", "name", "binding", "url", "username", "has_password", "updated_at"]
MAPPING_COLUMNS = ["id", "name", "description", "updated_by", "updated_at"]


def register(app: typer.Typer) -> None:
    app.add_typer(imports_app, name="import")


def _mapping_reference(value: str) -> dict:
    """`--mapping`: a JSON file becomes an inline mapping, anything else names
    a saved one (by id or name)."""
    path = Path(value)
    if path.suffix.lower() == ".json" and path.is_file():
        return {"mapping": json.loads(path.read_text(encoding="utf-8"))}
    for saved in get_client().get(SERVICE, "mappings"):
        if value in (saved["id"], saved["name"]):
            return {"mapping_id": saved["id"]}
    typer.echo(f"Keine gespeicherte Zuordnung {value!r} und keine JSON-Datei", err=True)
    raise typer.Exit(code=2)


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
    rights = ", ".join(f"{k} {v}" for k, v in (counts.get("rights") or {}).items())
    if rights:
        line += f"; Rechte {rights}"
    if counts.get("retention_expired"):
        line += f"; Aufbewahrung abgelaufen {counts['retention_expired']}"
    if run["state"] == "awaiting_approval":
        line += f" - wartet auf Freigabe {run.get('approval_request_id')}"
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
    source: str = typer.Argument(
        ..., help="Lokales Verzeichnis, ZIP-Datei, Serverpfad oder (mit --cmis) Repository-Pfad."
    ),
    target: str | None = typer.Option(
        None, "--target", help="Zielordner (ID); bei --delta-of der des Bezugslaufs."
    ),
    name: str | None = typer.Option(None, help="Name des Laufs; ohne = Name der Quelle."),
    system: str = typer.Option("Dateiablage", help="Name des Altsystems (in der Herkunft)."),
    server_path: bool = typer.Option(
        False, "--server-path", help="SOURCE ist ein freigegebener Pfad auf dem Server."
    ),
    production: bool = typer.Option(False, "--production", help="Kurz für --mode production."),
    mode: str | None = typer.Option(
        None, "--mode", help="validate (Standard), test oder production."
    ),
    mapping: str | None = typer.Option(
        None, "--mapping", help="Gespeicherte Zuordnung (ID/Name) oder JSON-Datei."
    ),
    delta_of: str | None = typer.Option(
        None, "--delta-of", help="Setzt diesen echten Lauf mit den Änderungen fort."
    ),
    cmis: str | None = typer.Option(
        None, "--cmis", help="CMIS-Verbindung (ID oder Name); SOURCE ist der Repository-Pfad."
    ),
    cmis_compare: bool = typer.Option(
        False,
        "--cmis-compare",
        help="CMIS-Delta über den ganzen Baum statt das Änderungsprotokoll.",
    ),
    wait: bool = typer.Option(False, "--wait", help="Auf das Ende warten."),
) -> None:
    """Legt einen Lauf an, füllt die Quelle und startet ihn."""
    client = get_client()
    local = Path(source)
    if cmis is not None:
        _start_cmis(
            ctx,
            client,
            cmis,
            source,
            target,
            name,
            system,
            mode,
            production,
            mapping,
            delta_of,
            wait,
            compare=cmis_compare,
        )
        return
    if not server_path and not local.exists():
        typer.echo(f"{source} gibt es nicht (Serverpfad? --server-path)", err=True)
        raise typer.Exit(code=2)
    if target is None and delta_of is None:
        typer.echo("--target fehlt", err=True)
        raise typer.Exit(code=2)
    chosen = mode or ("production" if production else "validate")
    if chosen not in ("validate", "test", "production"):
        typer.echo("--mode: validate, test oder production", err=True)
        raise typer.Exit(code=2)
    body = {
        "name": name or (source if server_path else local.name),
        "source_kind": "path" if server_path else "upload",
        "source_path": source if server_path else None,
        "source_system": system,
        "target_folder_id": target,
        "mode": chosen,
    }
    if mapping:
        body.update(_mapping_reference(mapping))
    if delta_of:
        body["delta_of"] = delta_of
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


def _connection_id(client, value: str) -> str:
    for saved in client.get(SERVICE, "connections"):
        if value in (saved["id"], saved["name"]):
            return saved["id"]
    typer.echo(f"Keine CMIS-Verbindung {value!r}", err=True)
    raise typer.Exit(code=2)


def _start_cmis(
    ctx,
    client,
    cmis,
    path,
    target,
    name,
    system,
    mode,
    production,
    mapping,
    delta_of,
    wait,
    *,
    compare: bool = False,
) -> None:
    if target is None and delta_of is None:
        typer.echo("--target fehlt", err=True)
        raise typer.Exit(code=2)
    body = {
        "name": name or f"CMIS {path}",
        "source_kind": "cmis",
        "source_path": path,
        "source_system": system,
        "target_folder_id": target,
        "mode": mode or ("production" if production else "validate"),
        "connection_id": _connection_id(client, cmis),
        "cmis_delta": "compare" if compare else "changes",
    }
    if mapping:
        body.update(_mapping_reference(mapping))
    if delta_of:
        body["delta_of"] = delta_of
    run = client.post(SERVICE, "runs", json_body=body)
    _finish(ctx, client.post(SERVICE, f"runs/{run['id']}/start"), wait)


@imports_app.command("load")
def load(
    ctx: typer.Context,
    run_id: str,
    test: bool = typer.Option(False, "--test", help="In einen Testordner statt ins Ziel."),
    wait: bool = typer.Option(False, "--wait", help="Auf das Ende warten."),
) -> None:
    """Lädt einen geprüften Lauf oder setzt einen abgebrochenen fort."""
    client = get_client()
    run = client.get(SERVICE, f"runs/{run_id}")
    mode = "test" if test else ("production" if run["mode"] == "validate" else run["mode"])
    _finish(ctx, client.post(SERVICE, f"runs/{run_id}/start", json_body={"mode": mode}), wait)


@imports_app.command("discard")
def discard(run_id: str) -> None:
    """Entfernt alles, was ein Testlauf geladen hat, restlos."""
    result = get_client().post(SERVICE, f"runs/{run_id}/discard")
    typer.echo(
        f"Testlauf {run_id} verworfen: {result['documents']} Dokumente, "
        f"{result['folders']} Ordner entfernt"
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
    """Entfernt einen Lauf, der nichts geschrieben hat, oder einen verworfenen."""
    get_client().delete(SERVICE, f"runs/{run_id}")
    typer.echo(f"Lauf {run_id} entfernt")


@mapping_app.command("list")
def mapping_list(ctx: typer.Context) -> None:
    emit(
        get_client().get(SERVICE, "mappings"),
        output_format=output_format(ctx),
        columns=MAPPING_COLUMNS,
    )


@mapping_app.command("show")
def mapping_show(ctx: typer.Context, mapping_id: str) -> None:
    emit(get_client().get(SERVICE, f"mappings/{mapping_id}"), output_format="json")


@mapping_app.command("save")
def mapping_save(
    name: str,
    file: Path = typer.Argument(..., help="JSON: principals, rights, types, attributes."),
    description: str | None = typer.Option(None, help="Beschreibung."),
) -> None:
    """Speichert eine Zuordnung unter NAME (legt an oder ersetzt)."""
    client = get_client()
    body = {
        "name": name,
        "description": description,
        "body": json.loads(file.read_text(encoding="utf-8")),
    }
    existing = next((m for m in client.get(SERVICE, "mappings") if m["name"] == name), None)
    if existing is None:
        saved = client.post(SERVICE, "mappings", json_body=body)
    else:
        saved = client.put(SERVICE, f"mappings/{existing['id']}", json_body=body)
    typer.echo(f"Zuordnung {saved['name']} gespeichert ({saved['id']})")


@mapping_app.command("delete")
def mapping_delete(mapping_id: str) -> None:
    get_client().delete(SERVICE, f"mappings/{mapping_id}")
    typer.echo(f"Zuordnung {mapping_id} entfernt")


@connection_app.command("list")
def connection_list(ctx: typer.Context) -> None:
    emit(
        get_client().get(SERVICE, "connections"),
        output_format=output_format(ctx),
        columns=CONNECTION_COLUMNS,
    )


@connection_app.command("save")
def connection_save(
    name: str,
    url: str,
    binding: str = typer.Option("browser", help="browser oder atompub."),
    repository: str | None = typer.Option(None, help="Repository-ID; ohne = das erste."),
    username: str | None = typer.Option(None, "--username", help="Benutzer am Fremdsystem."),
    password_stdin: bool = typer.Option(
        False, "--password-stdin", help="Passwort von der Standardeingabe."
    ),
    no_password: bool = typer.Option(False, "--no-password", help="Ohne Passwort speichern."),
    insecure: bool = typer.Option(False, "--insecure", help="TLS-Zertifikat nicht prüfen."),
) -> None:
    """Speichert eine CMIS-Verbindung (legt an oder ersetzt). Das Passwort wird
    verschlüsselt abgelegt und nie wieder angezeigt."""
    import sys

    client = get_client()
    password = None
    if password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    elif username and not no_password:
        password = typer.prompt("Passwort", hide_input=True, default="", show_default=False)
    body = {
        "name": name,
        "url": url,
        "binding": binding,
        "repository_id": repository,
        "username": username,
        "password": password or None,
        "verify_tls": not insecure,
    }
    existing = next((c for c in client.get(SERVICE, "connections") if c["name"] == name), None)
    if existing is None:
        saved = client.post(SERVICE, "connections", json_body=body)
    else:
        saved = client.put(SERVICE, f"connections/{existing['id']}", json_body=body)
    typer.echo(f"Verbindung {saved['name']} gespeichert ({saved['id']})")


@connection_app.command("test")
def connection_test(ctx: typer.Context, connection: str) -> None:
    """Liest die Angaben des Repositorys mit den gespeicherten Zugangsdaten."""
    client = get_client()
    emit(
        client.post(SERVICE, f"connections/{_connection_id(client, connection)}/test"),
        output_format=output_format(ctx),
    )


@connection_app.command("delete")
def connection_delete(connection: str) -> None:
    client = get_client()
    connection_id = _connection_id(client, connection)
    client.delete(SERVICE, f"connections/{connection_id}")
    typer.echo(f"Verbindung {connection_id} entfernt")
