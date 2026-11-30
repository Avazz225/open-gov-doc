"""Batch scanning (P103-S2b, ADR 0281): upload a scan to be split into its
documents, follow the split, print the separator sheet. Handy at a scanning
station, e.g. from a script that works off a scan folder."""

from __future__ import annotations

import time
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

batch_scan_app = typer.Typer(help="Stapelscans trennen (ocr-service).")

_MODES = ("simplex", "duplex", "separator")


def register(app: typer.Typer) -> None:
    app.add_typer(batch_scan_app, name="batch-scan")


def _content_type(path: Path) -> str:
    return "image/tiff" if path.suffix.lower() in (".tif", ".tiff") else "application/pdf"


def _show(split: dict) -> None:
    status = split["status"]
    if status == "done":
        typer.echo(
            f"In {len(split['parts'])} Dokumente getrennt ({split['page_count']} Seiten; "
            f"entfernt: {len(split['separators'])} Trennblätter, "
            f"{len(split['blank_pages'])} leere Seiten; Scan: {split['disposition']})."
        )
        for part in split["parts"]:
            pages = ", ".join(str(p) for p in part["pages"])
            typer.echo(f"  {part['document_id']}  {part['title']}  (Seiten {pages})")
    elif status == "unchanged":
        typer.echo(
            f"Nichts zu trennen ({split['page_count']} Seiten); der Scan bleibt, wie er ist."
        )
    elif status == "failed":
        typer.echo(f"Trennen fehlgeschlagen: {split['error']}", err=True)
        raise typer.Exit(code=1)
    else:
        typer.echo("Läuft noch.")


def _wait(client, document_id: str, timeout: float) -> dict | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            split = client.get("ocr-service", f"batch-splits/{document_id}")
        except Exception:  # noqa: BLE001 - 404 until ocr-service has picked it up
            split = None
        if split and split["status"] != "running":
            return split
        time.sleep(2)
    return None


@batch_scan_app.command("upload")
def upload(
    ctx: typer.Context,
    file: Path = typer.Argument(..., exists=True, help="PDF oder (mehrseitiges) TIFF."),
    folder: str = typer.Option(..., "--folder", help="Zielordner (ID); die Teile landen dort."),
    mode: str = typer.Option(
        "simplex",
        "--mode",
        help="simplex: leere Seite trennt; duplex: leeres Blatt trennt; "
        "separator: nur Trennblaetter.",
    ),
    title: str | None = typer.Option(None, "--title", help="Default: Dateiname."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Auf das Ergebnis warten."),
    timeout: float = typer.Option(180.0, "--timeout"),
) -> None:
    """Lädt einen Stapelscan hoch; ocr-service trennt ihn in einzelne Dokumente."""
    if mode not in _MODES:
        raise typer.BadParameter(f"--mode muss einer von {', '.join(_MODES)} sein")
    client = get_client()
    created = client.post_files(
        "document-service",
        "documents",
        data={"title": title or file.stem, "folder_id": folder, "batch_split": mode},
        files={"file": (file.name, file.read_bytes(), _content_type(file))},
    )
    if not wait:
        emit(created, output_format=output_format(ctx))
        return
    typer.echo(f"Hochgeladen: {created['id']} - wird getrennt ...")
    split = _wait(client, created["id"], timeout)
    if split is None:
        typer.echo(f"Noch nicht fertig; später: dms batch-scan status {created['id']}")
        return
    if output_format(ctx) == "json":
        emit(split, output_format="json")
        return
    _show(split)


@batch_scan_app.command("status")
def status(ctx: typer.Context, document_id: str) -> None:
    """Wie ein Stapelscan getrennt wurde."""
    split = get_client().get("ocr-service", f"batch-splits/{document_id}")
    if output_format(ctx) == "json":
        emit(split, output_format="json")
        return
    _show(split)


@batch_scan_app.command("separator-sheet")
def separator_sheet(
    out: Path = typer.Option(Path("trennblatt.pdf"), "--out", "-o", help="Zieldatei (PDF)."),
) -> None:
    """Speichert das Trennblatt zum Ausdrucken."""
    out.write_bytes(get_client().get_bytes("rendering-service", "render/separator-sheet"))
    typer.echo(f"Trennblatt gespeichert: {out}")
