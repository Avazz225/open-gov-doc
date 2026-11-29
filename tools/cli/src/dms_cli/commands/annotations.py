"""Notes and markings on document pages (P102-S2, ADR 0275). document-service;
private notes need read access, shared ones `document.annotate`, deleting
someone else's shared one `annotation.moderate`."""

from __future__ import annotations

import json

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

annotations_app = typer.Typer(help="Anmerkungen an Dokumentseiten.")


def register(app: typer.Typer) -> None:
    app.add_typer(annotations_app, name="annotations")


def _path(document_id: str, annotation_id: str | None = None, suffix: str = "") -> str:
    path = f"documents/{document_id}/annotations"
    if annotation_id:
        path += f"/{annotation_id}"
    return path + suffix


def _flatten(items: list[dict]) -> list[dict]:
    rows = []
    for root in items:
        rows.append(root)
        rows += [{**r, "kind": "↳ reply"} for r in root.get("replies") or []]
    for row in rows:
        row["state"] = "erledigt" if row.get("resolved_at") else ""
        text = (row.get("body") or row.get("quote") or "").replace("\n", " ")
        row["text"] = text[:60] + ("…" if len(text) > 60 else "")
    return rows


@annotations_app.command("list")
def list_cmd(
    ctx: typer.Context,
    document_id: str,
    version: int | None = typer.Option(None, "--version", help="Nur diese Version."),
    state: str | None = typer.Option(None, "--state", help="open oder resolved."),
    search: str | None = typer.Option(None, "--search", help="In Text, Zitat und Antworten."),
    author: str | None = typer.Option(None, "--author"),
    w3c: bool = typer.Option(False, "--w3c", help="Als W3C Web Annotations (JSON)."),
) -> None:
    """Die Anmerkungen, die Sie sehen dürfen, mit ihren Antworten."""
    params = {
        k: v
        for k, v in {"version": version, "state": state, "q": search, "author": author}.items()
        if v is not None
    }
    if w3c:
        params["format"] = "w3c"
        typer.echo(
            json.dumps(
                get_client().get("document-service", _path(document_id), params=params),
                indent=2,
                ensure_ascii=False,
            )
        )
        return
    result = get_client().get("document-service", _path(document_id), params=params)
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    emit(
        _flatten(result["items"]),
        output_format="table",
        columns=["id", "version_number", "page", "kind", "visibility", "author", "state", "text"],
    )


@annotations_app.command("add")
def add_cmd(
    ctx: typer.Context,
    document_id: str,
    text: str = typer.Argument(..., help="Der Text der Notiz."),
    page: int = typer.Option(1, "--page"),
    x: float = typer.Option(5.0, "--x", help="Position in Prozent der Seitenbreite."),
    y: float = typer.Option(5.0, "--y", help="Position in Prozent der Seitenhöhe."),
    version: int | None = typer.Option(None, "--version", help="Standard: aktuelle Version."),
    visibility: str = typer.Option("private", "--visibility", help="private, group oder all."),
    group: str | None = typer.Option(None, "--group", help="Gruppen-ID für 'group'."),
    color: str | None = typer.Option(None, "--color"),
) -> None:
    """Setzt eine Notiz an eine Stelle der Seite (Markierungen setzt die
    Oberfläche, sie brauchen die OCR-Wörter)."""
    body = {
        "page": page,
        "kind": "note",
        "rects": [{"x": x, "y": y, "w": 2, "h": 2}],
        "body": text,
        "visibility": visibility,
        "group_id": group,
        "color": color,
        "version_number": version,
    }
    created = get_client().post("document-service", _path(document_id), json_body=body)
    if output_format(ctx) == "json":
        emit(created, output_format="json")
        return
    typer.echo(f"Notiz {created['id']} auf Seite {page}, Version {created['version_number']}.")


@annotations_app.command("reply")
def reply_cmd(document_id: str, annotation_id: str, text: str) -> None:
    """Antwortet auf eine Anmerkung."""
    created = get_client().post(
        "document-service", _path(document_id, annotation_id, "/replies"), json_body={"body": text}
    )
    typer.echo(f"Antwort {created['id']}.")


@annotations_app.command("resolve")
def resolve_cmd(document_id: str, annotation_id: str) -> None:
    """Markiert eine Anmerkung als erledigt."""
    get_client().post("document-service", _path(document_id, annotation_id, "/resolve"))
    typer.echo("Erledigt.")


@annotations_app.command("reopen")
def reopen_cmd(document_id: str, annotation_id: str) -> None:
    """Öffnet eine erledigte Anmerkung wieder."""
    get_client().post("document-service", _path(document_id, annotation_id, "/reopen"))
    typer.echo("Wieder offen.")


@annotations_app.command("delete")
def delete_cmd(document_id: str, annotation_id: str) -> None:
    """Löscht eine Anmerkung samt Antworten."""
    get_client().delete("document-service", _path(document_id, annotation_id))
    typer.echo("Gelöscht.")


@annotations_app.command("take-over")
def take_over_cmd(
    document_id: str,
    annotation_id: str,
    version: int | None = typer.Option(None, "--version", help="Standard: aktuelle Version."),
) -> None:
    """Übernimmt eine Anmerkung in eine neuere Version; eine Textmarkierung
    wird über ihr Zitat neu verankert."""
    created = get_client().post(
        "document-service",
        _path(document_id, annotation_id, "/take-over"),
        json_body={"version_number": version},
    )
    status = {
        "kept": "Position übernommen",
        "found": f"Stelle wiedergefunden (Seite {created['page']})",
        "not_found": "Stelle nicht gefunden - bitte neu setzen",
    }[created["anchor_status"]]
    typer.echo(f"Übernommen nach Version {created['version_number']}: {status} ({created['id']}).")
