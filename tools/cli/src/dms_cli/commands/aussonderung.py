"""Aussonderung to the competent archive, Abgaben and the xdomea conformity
matrix (P105-S15/S16, ADR 0285) -
archival-service `/aussonderung/*` (role `domain-admin-deletion`) and
`/xdomea/abgaben`, `/xdomea/export/*` (archival rights).

`dms aussonderung config set FILE` takes the configuration as JSON (the shape
of `config show`). `create` offers everything due, or only the objects given
with `--select kind:id` (kind folder, document or case)."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

SERVICE = "archival-service"

aussonderung_app = typer.Typer(help="Aussonderung an das zustaendige Archiv (xdomea 0501-0507).")
config_app = typer.Typer(help="Archiv, Version, Verfahren, Uebermittlung.")
aussonderung_app.add_typer(config_app, name="config")
abgabe_app = typer.Typer(help="Abgaben an andere Behoerden (xdomea 0401-0403).")
xdomea_app = typer.Typer(help="xdomea-Konformitaet von OG Doc (Selbsterklaerung).")

RUN_COLUMNS = ["id", "state", "procedure", "version", "archive_name", "created_at", "counts"]
ITEM_COLUMNS = ["id", "kind", "title", "state", "evaluation", "archivkennung", "error"]
MESSAGE_COLUMNS = ["id", "code", "direction", "version", "status", "filename", "created_at"]


def register(app: typer.Typer) -> None:
    app.add_typer(aussonderung_app, name="aussonderung")
    app.add_typer(abgabe_app, name="abgabe")
    app.add_typer(xdomea_app, name="xdomea")


def _show_run(ctx: typer.Context, run: dict) -> None:
    fmt = output_format(ctx)
    if fmt == "json":
        emit(run, output_format=fmt)
        return
    emit({k: v for k, v in run.items() if k not in ("items", "messages")}, output_format=fmt)
    typer.echo("")
    emit(run.get("items", []), output_format=fmt, columns=ITEM_COLUMNS)
    typer.echo("")
    emit(run.get("messages", []), output_format=fmt, columns=MESSAGE_COLUMNS)


def _write(out: Path, content: bytes) -> None:
    out.write_bytes(content)
    typer.echo(f"{out} geschrieben ({len(content)} Bytes).")


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    emit(get_client().get(SERVICE, "aussonderung/config"), output_format=output_format(ctx))


@config_app.command("set")
def config_set(ctx: typer.Context, file: Path = typer.Argument(..., exists=True)) -> None:
    """Speichert die Konfiguration (JSON wie bei 'config show')."""
    body = json.loads(file.read_text(encoding="utf-8"))
    for key in ("exchange_dir", "last_collected_at", "updated_at", "updated_by"):
        body.pop(key, None)
    emit(
        get_client().put(SERVICE, "aussonderung/config", json_body=body),
        output_format=output_format(ctx),
    )


@aussonderung_app.command("due")
def due(ctx: typer.Context) -> None:
    """Was jetzt angeboten wuerde."""
    emit(
        get_client().get(SERVICE, "aussonderung/due"),
        output_format=output_format(ctx),
        columns=["kind", "object_id", "title", "kennzeichen", "due_since"],
    )


@aussonderung_app.command("runs")
def runs(
    ctx: typer.Context, state: str | None = typer.Option(None, "--state", help="Nur dieser Stand.")
) -> None:
    emit(
        get_client().get(SERVICE, "aussonderung/runs", params={"state": state}),
        output_format=output_format(ctx),
        columns=RUN_COLUMNS,
    )


@aussonderung_app.command("show")
def show(ctx: typer.Context, run_id: str) -> None:
    """Ein Lauf mit seinen Objekten und Nachrichten."""
    _show_run(ctx, get_client().get(SERVICE, f"aussonderung/runs/{run_id}"))


@aussonderung_app.command("create")
def create(
    ctx: typer.Context,
    select: list[str] = typer.Option(
        [], "--select", help="kind:id (folder, document, case); mehrfach. Ohne: alles Faellige."
    ),
) -> None:
    """Legt einen Lauf an und bietet an (bzw. uebergibt im vereinfachten Verfahren)."""
    selection = None
    if select:
        selection = []
        for entry in select:
            kind, _, object_id = entry.partition(":")
            if kind not in ("folder", "document", "case") or not object_id:
                raise typer.BadParameter(f"{entry!r}: erwartet kind:id", param_hint="--select")
            selection.append({"kind": kind, "object_id": object_id})
    _show_run(
        ctx, get_client().post(SERVICE, "aussonderung/runs", json_body={"selection": selection})
    )


@aussonderung_app.command("advance")
def advance(ctx: typer.Context, run_id: str) -> None:
    """Fuehrt den naechsten Schritt sofort aus."""
    _show_run(ctx, get_client().post(SERVICE, f"aussonderung/runs/{run_id}/advance"))


@aussonderung_app.command("cancel")
def cancel(ctx: typer.Context, run_id: str) -> None:
    """Bricht den Lauf ab; noch nicht geloeschte Objekte werden freigegeben."""
    _show_run(ctx, get_client().post(SERVICE, f"aussonderung/runs/{run_id}/cancel"))


@aussonderung_app.command("release")
def release(ctx: typer.Context, run_id: str, item_id: int) -> None:
    """Gibt ein Objekt aus dem Lauf frei; es bleibt erhalten."""
    _show_run(
        ctx, get_client().post(SERVICE, f"aussonderung/runs/{run_id}/items/{item_id}/release")
    )


@aussonderung_app.command("messages")
def messages(
    ctx: typer.Context,
    status: str | None = typer.Option(None, "--status", help="z. B. unmatched"),
) -> None:
    emit(
        get_client().get(SERVICE, "aussonderung/messages", params={"status": status}),
        output_format=output_format(ctx),
        columns=MESSAGE_COLUMNS,
    )


@aussonderung_app.command("download")
def download(
    message_id: str,
    out: Path = typer.Option(..., "--out", help="Zielpfad der Nachricht (XML oder ZIP)."),
) -> None:
    _write(out, get_client().get_bytes(SERVICE, f"aussonderung/messages/{message_id}"))


@aussonderung_app.command("upload")
def upload(ctx: typer.Context, file: Path = typer.Argument(..., exists=True)) -> None:
    """Eine Antwort des Archivs (0504, 0502, 0507, 0506) oder einer Abgabe (0403, 0402)."""
    result = get_client().post_files(
        SERVICE,
        "aussonderung/inbox",
        data={},
        files={"file": (file.name, file.read_bytes(), "application/octet-stream")},
    )
    emit(result, output_format=output_format(ctx))


@aussonderung_app.command("poll")
def poll() -> None:
    """Liest den Austauschordner sofort."""
    result = get_client().post(SERVICE, "aussonderung/exchange/poll")
    typer.echo(f"{result['handled']} Antwort(en) verarbeitet.")


@abgabe_app.command("list")
def abgabe_list(ctx: typer.Context) -> None:
    rows = get_client().get(SERVICE, "xdomea/abgaben")
    fmt = output_format(ctx)
    if fmt != "json":
        for row in rows:
            row["messages"] = " ".join(f"{m['code']}:{m['id']}" for m in row["messages"])
    emit(
        rows,
        output_format=fmt,
        columns=[
            "id",
            "direction",
            "version",
            "object_kind",
            "object_id",
            "partner",
            "state",
            "created_at",
            "messages",
        ],
    )


@abgabe_app.command("export")
def abgabe_export(
    kind: str = typer.Argument(..., help="document oder case"),
    object_id: str = typer.Argument(...),
    to: str = typer.Option(..., "--to", help="Empfangende Behoerde."),
    out: Path = typer.Option(..., "--out", help="Zielpfad des ZIP-Pakets."),
    version: str = typer.Option("4.0.0", "--version", help="4.0.0 oder 3.1.0"),
) -> None:
    """Erzeugt eine Abgabe (0401) und vermerkt sie fuer die Bestaetigungen."""
    if kind not in ("document", "case"):
        raise typer.BadParameter("document oder case", param_hint="KIND")
    path = f"xdomea/export/{'documents' if kind == 'document' else 'cases'}/{object_id}"
    response = get_client().request(
        "POST", SERVICE, path, params={"leser_name": to, "version": version}
    )
    _write(out, response.content)
    typer.echo(f"Abgabe {response.headers.get('X-Abgabe-Id', '?')} vermerkt.")


@abgabe_app.command("download")
def abgabe_download(
    message_id: str,
    out: Path = typer.Option(..., "--out", help="Zielpfad der Nachricht."),
) -> None:
    _write(out, get_client().get_bytes(SERVICE, f"xdomea/abgaben/messages/{message_id}"))


@xdomea_app.command("conformity")
def conformity(ctx: typer.Context) -> None:
    """Welche Nachrichten OG Doc sendet und empfaengt, in welchen Versionen (P105-S16)."""
    data = get_client().get(SERVICE, "xdomea/conformity")
    fmt = output_format(ctx)
    if fmt == "json":
        emit(data, output_format=fmt)
        return
    typer.echo(
        f"{data['product']} {data['product_version']}: erzeugt "
        f"{', '.join(data['built_versions'])}; gelesen {', '.join(data['read_versions'])}"
    )
    rows = [
        {**m, "built": ", ".join(m["built"]) or "-", "read": ", ".join(m["read"]) or "-"}
        for m in data["messages"]
    ]
    emit(rows, output_format=fmt, columns=["code", "message", "role", "built", "read", "status"])
    for note in data["notes"]:
        typer.echo(f"- {note}")
