"""Envelope encryption of the stored documents (P105-S58/S59, ADR 0289
Decision 3): progress per target, and a run that encrypts existing objects
and rotates copies under an older master key. storage-service; running
needs `admin.storage` (role `domain-admin-storage`)."""

from __future__ import annotations

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

storage_encryption_app = typer.Typer(help="Verschlüsselung der gespeicherten Dokumente.")

_ROLES = {"regular": "Ablage/Replikat", "archive": "Archiv"}


def register(app: typer.Typer) -> None:
    app.add_typer(storage_encryption_app, name="storage-encryption")


def _percent(value: float) -> str:
    return f"{value:.1f}".replace(".", ",").removesuffix(",0") + " %"


@storage_encryption_app.command("status")
def status_cmd(ctx: typer.Context) -> None:
    """Aktueller Hauptschlüssel und Fortschritt je Speicherziel."""
    status = get_client().get("storage-service", "encryption/status")
    if output_format(ctx) == "json":
        emit(status, output_format="json")
        return
    if not status["enabled"]:
        typer.echo("Verschlüsselung aus: neue Dokumente werden unverschlüsselt gespeichert.")
    else:
        typer.echo(
            f"Hauptschlüssel: {status['current_key']} - {_percent(status['percent'])} aller Kopien"
            f" damit geschützt ({status['plaintext']} unverschlüsselt, {status['to_rewrap']} mit"
            " älterem Schlüssel)."
        )
    rows = [
        {
            "target": t["target"],
            "role": _ROLES.get(t["role"], t["role"]),
            "copies": t["total"],
            "current": t["current"],
            "older": t["older"],
            "plaintext": t["plaintext"],
            "done": _percent(t["percent"]),
        }
        for t in status["targets"]
    ]
    emit(
        rows,
        output_format="table",
        columns=["target", "role", "copies", "current", "older", "plaintext", "done"],
    )
    if status["missing_keys"]:
        typer.echo(
            "ACHTUNG: Kopien brauchen nicht konfigurierte Schlüssel: "
            + ", ".join(status["missing_keys"]),
            err=True,
        )
    if status["unused_keys"]:
        typer.echo("Nicht mehr benötigt (entfernbar): " + ", ".join(status["unused_keys"]))


@storage_encryption_app.command("run")
def run_cmd(
    ctx: typer.Context,
    target: str | None = typer.Option(None, "--target", help="Nur dieses Speicherziel."),
    limit: int = typer.Option(200, "--limit", min=1, max=1000, help="Kopien je Durchgang."),
    seconds: int = typer.Option(240, "--seconds", min=1, max=3600, help="Höchstdauer."),
) -> None:
    """Verschlüsselt Bestandsdokumente und stellt ältere Schlüssel um - bis
    alles erledigt oder die Höchstdauer erreicht ist (fortsetzbar)."""
    params: dict = {"limit": limit, "max_seconds": seconds}
    if target:
        params["target"] = target
    result = get_client().post("storage-service", "encryption/process-pending", params=params)
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    typer.echo(
        f"{result['encrypted']} verschlüsselt, {result['rewrapped']} umgeschlüsselt,"
        f" {result['recorded']} nachgetragen, {result['failed']} fehlgeschlagen"
        f" in {result['seconds']:.1f} s".replace(".", ",")
    )
    for error in result["errors"]:
        typer.echo(f"  {error['backend_id']}: {error['object_key']}: {error['error']}", err=True)
    if result["more"]:
        typer.echo("Es bleibt mehr zu tun - erneut ausführen (oder den CronJob arbeiten lassen).")
    if result["failed"]:
        raise typer.Exit(1)
