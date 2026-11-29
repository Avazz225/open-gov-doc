"""Form letters (P102-S6, ADR 0277): templates (registered DOCX/ODT
documents) and letters filled from a document, folder or case - single, or a
series per folder object, CSV row or teamspace contact. document-service;
registering templates needs `form_letter.manage` (role
`domain-admin-form-letters`)."""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import unquote

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

form_letters_app = typer.Typer(help="Serienbriefe: Vorlagen und Briefe.")


def register(app: typer.Typer) -> None:
    app.add_typer(form_letters_app, name="form-letters")


def _context(value: str) -> dict:
    kind, _, identifier = value.partition(":")
    if kind not in ("document", "folder", "case") or not identifier:
        raise typer.BadParameter("Form: document:<id>, folder:<id> oder case:<id>")
    return {"kind": kind, "id": identifier}


def _request(
    template: str,
    context: str,
    *,
    csv: Path | None,
    folder_items: str | None,
    folder: str | None,
    contacts: str | None,
    target: str | None,
    docx: bool,
) -> dict:
    chosen = [x for x in (csv, folder_items, contacts) if x]
    if len(chosen) > 1:
        raise typer.BadParameter("Nur eine Serienquelle: --csv, --each oder --contacts")
    if csv:
        source: dict = {"kind": "csv", "csv": csv.read_text(encoding="utf-8")}
    elif folder_items:
        source = {"kind": "folder", "items": folder_items}
        if folder:
            source["folder_id"] = folder
    elif contacts:
        source = {"kind": "contacts", "teamspace_id": contacts}
    else:
        source = {"kind": "single"}
    body: dict = {"template_id": template, "context": _context(context), "source": source}
    if target:
        body["target_folder_id"] = target
    if docx:
        body["output"] = "docx"
    return body


_CSV = typer.Option(None, "--csv", help="Ein Brief je Zeile dieser CSV-Datei.", exists=True)
_EACH = typer.Option(None, "--each", help="Ein Brief je 'documents' oder 'folders' des Ordners.")
_FOLDER = typer.Option(None, "--folder", help="Ordner für --each (Standard: der Kontext).")
_CONTACTS = typer.Option(None, "--contacts", help="Ein Brief je Kontakt dieses Teamspaces.")


@form_letters_app.command("templates")
def templates_cmd(
    ctx: typer.Context,
    scope: str | None = typer.Option(None, "--scope", help="document, folder oder case."),
    all_: bool = typer.Option(False, "--all", help="Auch inaktive (form_letter.manage)."),
) -> None:
    """Die Vorlagen, die Sie benutzen können."""
    params: dict = {}
    if scope:
        params["scope"] = scope
    if all_:
        params["include_inactive"] = "true"
    rows = get_client().get("document-service", "form-letter-templates", params=params)
    if output_format(ctx) != "json":
        for row in rows:
            row["scopes"] = ",".join(row["scopes"])
    emit(
        rows,
        output_format=output_format(ctx),
        columns=["id", "name", "template_title", "scopes", "output_default", "active"],
    )


@form_letters_app.command("register")
def register_cmd(
    ctx: typer.Context,
    name: str,
    document_id: str = typer.Option(..., "--document", help="Das DOCX/ODT-Vorlagendokument."),
    scopes: str = typer.Option("document,folder", "--scopes", help="document,folder,case"),
    title: str = typer.Option("", "--title", help="Titel der Briefe, z. B. 'Brief {{ Name }}'."),
    docx: bool = typer.Option(False, "--docx", help="Standardformat DOCX statt PDF."),
    description: str = typer.Option("", "--description"),
) -> None:
    """Registriert ein Dokument als Briefvorlage (form_letter.manage)."""
    created = get_client().post(
        "document-service",
        "form-letter-templates",
        json_body={
            "name": name,
            "description": description,
            "template_document_id": document_id,
            "scopes": [s.strip() for s in scopes.split(",") if s.strip()],
            "title_pattern": title,
            "output_default": "docx" if docx else "pdf",
        },
    )
    if output_format(ctx) == "json":
        emit(created, output_format="json")
        return
    typer.echo(f"Vorlage {created['name']!r} registriert ({created['id']}).")


@form_letters_app.command("fields")
def fields_cmd(template: str) -> None:
    """Die Felder, die eine Vorlage liest - oder warum sie nicht nutzbar ist."""
    result = get_client().get("document-service", f"form-letter-templates/{template}/fields")
    if result.get("error"):
        typer.secho(result["error"], fg=typer.colors.RED)
        raise typer.Exit(1)
    typer.echo(", ".join(result["fields"]) or "(keine Felder)")


@form_letters_app.command("preview")
def preview_cmd(
    template: str,
    context: str = typer.Option(..., "--context", help="document:<id>, folder:<id>, case:<id>"),
    out: Path = typer.Option(Path("vorschau.pdf"), "--out", "-o"),
    index: int = typer.Option(0, "--index", help="Welcher Brief einer Serie (0 = erster)."),
    csv: Path | None = _CSV,
    each: str | None = _EACH,
    folder: str | None = _FOLDER,
    contacts: str | None = _CONTACTS,
) -> None:
    """Speichert einen Brief als PDF, ohne etwas abzulegen."""
    body = _request(
        template,
        context,
        csv=csv,
        folder_items=each,
        folder=folder,
        contacts=contacts,
        target=None,
        docx=False,
    )
    response = get_client().request(
        "POST", "document-service", "form-letters/preview", json_body={**body, "index": index}
    )
    out.write_bytes(response.content)
    count = response.headers.get("X-Form-Letter-Count", "1")
    missing = [
        unquote(n) for n in response.headers.get("X-Form-Letter-Missing", "").split(",") if n
    ]
    typer.echo(f"Brief {index + 1} von {count} gespeichert: {out}")
    if missing:
        typer.secho(f"Ohne Wert: {', '.join(missing)}", fg=typer.colors.YELLOW)


@form_letters_app.command("create")
def create_cmd(
    ctx: typer.Context,
    template: str,
    context: str = typer.Option(..., "--context", help="document:<id>, folder:<id>, case:<id>"),
    target: str | None = typer.Option(None, "--target", help="Ablageordner (bei case: nötig)."),
    docx: bool = typer.Option(False, "--docx", help="DOCX statt PDF."),
    csv: Path | None = _CSV,
    each: str | None = _EACH,
    folder: str | None = _FOLDER,
    contacts: str | None = _CONTACTS,
    wait: bool = typer.Option(
        True, "--wait/--no-wait", help="Bei einer Serie auf das Ende warten."
    ),
    timeout: int = typer.Option(1800, "--timeout"),
) -> None:
    """Erstellt einen Brief oder eine Serie und legt sie ab."""
    body = _request(
        template,
        context,
        csv=csv,
        folder_items=each,
        folder=folder,
        contacts=contacts,
        target=target,
        docx=docx,
    )
    client = get_client()
    job = client.post("document-service", "form-letters", json_body=body)
    deadline = time.monotonic() + timeout
    while wait and job["status"] in ("pending", "processing") and time.monotonic() < deadline:
        time.sleep(2)
        job = client.get("document-service", f"form-letter-jobs/{job['id']}")
    _report(ctx, job)


@form_letters_app.command("job")
def job_cmd(ctx: typer.Context, job_id: str) -> None:
    """Stand eines Serienbrief-Auftrags."""
    _report(ctx, get_client().get("document-service", f"form-letter-jobs/{job_id}"))


def _report(ctx: typer.Context, job: dict) -> None:
    if output_format(ctx) == "json":
        emit(job, output_format="json")
        return
    if job["status"] in ("pending", "processing"):
        typer.echo(f"Läuft: {job['done']} von {job['total']} (Auftrag {job['id']}).")
        return
    typer.echo(
        f"{len(job['document_ids'])} von {job['total']} Briefen abgelegt "
        f"in {job['target_folder_id']} (Auftrag {job['id']})."
    )
    for document_id in job["document_ids"][:20]:
        typer.echo(f"  {document_id}")
    for error in job["errors"]:
        title = f"{error.get('title')}: " if error.get("title") else ""
        typer.secho(f"  nicht erstellt: {title}{error['error']}", fg=typer.colors.RED)
    if job["status"] == "failed":
        raise typer.Exit(1)
