"""The AD/LDAP directory (P105-S8, ADR 0284) - auth-service
`/directory-config`: Keycloak's LDAP federation. The bind password is
write-only; `set` keeps the stored one unless the file (or the prompt)
gives a new one. `set` merges the file into the current configuration, so a
file may hold only the fields that change."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

directory_app = typer.Typer(help="Verzeichnis (AD/LDAP) ueber Keycloaks LDAP-Foederation.")

# Fields the server reports but doesn't take back.
_READ_ONLY = ("has_bind_password", "configured", "updated_at", "updated_by")


def register(app: typer.Typer) -> None:
    app.add_typer(directory_app, name="directory")


def _merged(client, file: Path | None, password_prompt: bool) -> dict:
    current = client.get("auth-service", "directory-config")
    body = {k: v for k, v in current.items() if k not in _READ_ONLY}
    body["bind_password"] = None
    if file is not None:
        body.update(json.loads(file.read_text(encoding="utf-8")))
    if password_prompt:
        body["bind_password"] = typer.prompt("Passwort des Dienstkontos", hide_input=True)
    return body


@directory_app.command("show")
def show(ctx: typer.Context) -> None:
    """Die Konfiguration (ohne Passwort)."""
    emit(get_client().get("auth-service", "directory-config"), output_format=output_format(ctx))


@directory_app.command("set")
def set_cmd(
    ctx: typer.Context,
    file: Path = typer.Argument(..., exists=True),
    password_prompt: bool = typer.Option(
        False, "--password", help="Das Bind-Passwort abfragen statt aus der Datei."
    ),
) -> None:
    """Speichert und uebergibt an Keycloak (ggf. Vier-Augen-Freigabe)."""
    client = get_client()
    result = client.put(
        "auth-service", "directory-config", json_body=_merged(client, file, password_prompt)
    )
    if result.get("status") == "pending_approval":
        typer.echo(f"Wartet auf Freigabe: {result['approval_request_id']}")
        return
    emit(result["config"], output_format=output_format(ctx))


@directory_app.command("test")
def test(
    file: Path | None = typer.Argument(None, exists=True),
    password_prompt: bool = typer.Option(False, "--password", help="Das Bind-Passwort abfragen."),
) -> None:
    """Prueft Verbindung und Anmeldung (gespeichert oder mit den Werten der Datei)."""
    client = get_client()
    body = (
        {"config": _merged(client, file, password_prompt)}
        if file is not None or password_prompt
        else None
    )
    client.post("auth-service", "directory-config/test", json_body=body)
    typer.echo("Verbindung und Anmeldung erfolgreich.")


@directory_app.command("sync")
def sync(
    ctx: typer.Context,
    full: bool = typer.Option(False, "--full", help="Vollstaendig statt nur Aenderungen."),
) -> None:
    """Gleicht jetzt ab und sperrt, was das Verzeichnis gesperrt hat."""
    result = get_client().post(
        "auth-service", "directory-config/sync", params={"mode": "full" if full else "changed"}
    )
    emit(result, output_format=output_format(ctx))


@directory_app.command("status")
def status(ctx: typer.Context) -> None:
    """Letzter Abgleich, Sperrpruefung und gesperrte Konten."""
    emit(
        get_client().get("auth-service", "directory-config/status"),
        output_format=output_format(ctx),
    )
