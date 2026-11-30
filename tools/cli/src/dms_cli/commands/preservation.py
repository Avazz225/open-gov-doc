"""Evidence-preserving storage through a TR-ESOR middleware (P104-S2, ADR
0279) - archival-service `/preservation/*`.

- `config`/`set`/`test`: the middleware connection (`admin.preservation`).
  The client key is write-only: `set --client-key FILE` replaces it,
  `--clear-client-key` removes it, and it is never shown.
- `submit`: hands a document version over now (`preservation.submit`).
- `records`/`retry`: the submissions and a fresh start of a failed one.
- `check`/`evidence`/`restore` (P104-S3): check a version's evidence now,
  save its evidence record, write a version back from the middleware when
  OG Doc's own copy is gone (`admin.preservation` and the archive retrieval
  role).

Which documents go by themselves is the object type's `preservation`
(`off`, `on_registration`, `on_close`, `manual`), set with
`dms object-type update --file` or in the admin UI."""

from __future__ import annotations

from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

preservation_app = typer.Typer(help="Beweiswerterhaltende Archivierung (TR-ESOR).")
SERVICE = "archival-service"
RECORD_COLUMNS = [
    "id",
    "document_id",
    "version_number",
    "state",
    "trigger",
    "aoid",
    "attempts",
    "error_message",
]


def register(app: typer.Typer) -> None:
    app.add_typer(preservation_app, name="preservation")


def _pem(file: Path | None) -> str | None:
    return file.read_text(encoding="utf-8") if file is not None else None


@preservation_app.command("config")
def show_config(ctx: typer.Context) -> None:
    """Die Verbindung zur Middleware (ohne Client-Schlüssel)."""
    emit(get_client().get(SERVICE, "preservation/config"), output_format=output_format(ctx))


@preservation_app.command("set")
def set_config(
    ctx: typer.Context,
    enabled: bool | None = typer.Option(None, "--enabled/--disabled", help="Übergabe an/aus."),
    endpoint: str | None = typer.Option(None, help="Adresse der S.4-Schnittstelle."),
    profile: str | None = typer.Option(None, help="S.4-Profil; leer = keins."),
    client_id: str | None = typer.Option(None, help="Kennung dieser Installation."),
    timeout: int | None = typer.Option(None, help="Zeitlimit in Sekunden."),
    verify_tls: bool | None = typer.Option(None, "--verify-tls/--no-verify-tls"),
    ca_cert: Path | None = typer.Option(None, exists=True, help="CA-Zertifikat (PEM)."),
    client_cert: Path | None = typer.Option(None, exists=True, help="Client-Zertifikat (PEM)."),
    client_key: Path | None = typer.Option(None, exists=True, help="Client-Schlüssel (PEM)."),
    clear_client_key: bool = typer.Option(False, help="Hinterlegten Schlüssel entfernen."),
    max_inline_mb: int | None = typer.Option(None, help="Größte Version in MB."),
    retention_years: int | None = typer.Option(
        None, help="Aufbewahrung ohne eigene Frist (Jahre)."
    ),
    pdfa: bool | None = typer.Option(None, "--pdfa/--no-pdfa", help="PDF/A-Fassung mitgeben."),
    evidence_check_days: int | None = typer.Option(
        None, help="Beweisnachweise prüfen alle N Tage."
    ),
) -> None:
    """Ändert nur die angegebenen Felder."""
    body = {
        "enabled": enabled,
        "endpoint_url": endpoint,
        "profile": profile,
        "client_id": client_id,
        "timeout_seconds": timeout,
        "verify_tls": verify_tls,
        "ca_cert_pem": _pem(ca_cert),
        "client_cert_pem": _pem(client_cert),
        "client_key_pem": _pem(client_key),
        "max_inline_bytes": max_inline_mb * 1024 * 1024 if max_inline_mb else None,
        "default_retention_years": retention_years,
        "include_pdfa": pdfa,
        "evidence_check_days": evidence_check_days,
    }
    body = {key: value for key, value in body.items() if value is not None}
    if clear_client_key:
        body["clear_client_key"] = True
    if not body:
        typer.echo("Nichts zu ändern - mindestens eine Option angeben.", err=True)
        raise typer.Exit(code=2)
    emit(
        get_client().put(SERVICE, "preservation/config", json_body=body),
        output_format=output_format(ctx),
    )


@preservation_app.command("test")
def test_connection(ctx: typer.Context) -> None:
    """RetrieveInfo gegen die gespeicherte Verbindung."""
    result = get_client().post(SERVICE, "preservation/config/test")
    if output_format(ctx) == "json":
        emit(result, output_format="json")
    else:
        typer.echo(("OK: " if result["ok"] else "FEHLER: ") + result["message"])
        for profile in result.get("profiles") or []:
            typer.echo(f"  Profil {profile['identifier']}")
    if not result["ok"]:
        raise typer.Exit(code=1)


@preservation_app.command("submit")
def submit(
    ctx: typer.Context,
    document_id: str,
    version: int | None = typer.Option(None, help="Version; ohne = die aktuelle."),
) -> None:
    """Übergibt eine Version jetzt und wartet auf die Antwort."""
    body = {"version_number": version} if version else {}
    record = get_client().post(
        SERVICE, f"preservation/documents/{document_id}/submit", json_body=body
    )
    emit(record, output_format=output_format(ctx))
    if record.get("state") == "failed":
        raise typer.Exit(code=1)


@preservation_app.command("records")
def records(
    ctx: typer.Context,
    state: str | None = typer.Option(None, help="pending, submitted, failed, deleted …"),
    document: str | None = typer.Option(None, help="Nur ein Dokument."),
) -> None:
    params = {key: value for key, value in (("state", state), ("document_id", document)) if value}
    emit(
        get_client().get(SERVICE, "preservation/records", params=params),
        output_format=output_format(ctx),
        columns=RECORD_COLUMNS,
    )


@preservation_app.command("retry")
def retry(ctx: typer.Context, record_id: str) -> None:
    """Startet eine fehlgeschlagene Übergabe oder Löschung neu."""
    emit(
        get_client().post(SERVICE, f"preservation/records/{record_id}/retry"),
        output_format=output_format(ctx),
    )


@preservation_app.command("check")
def check(ctx: typer.Context, record_id: str) -> None:
    """Ruft den Beweisnachweis jetzt ab und prüft ihn."""
    record = get_client().post(SERVICE, f"preservation/records/{record_id}/check")
    if output_format(ctx) == "json":
        emit(record, output_format="json")
    else:
        verdict = {True: "gültig", False: "NICHT bestanden", None: "noch nicht geprüft"}
        typer.echo(f"{verdict[record.get('last_verify_ok')]}: {record.get('evidence_message')}")
    if record.get("last_verify_ok") is False:
        raise typer.Exit(code=1)


@preservation_app.command("evidence")
def evidence(
    record_id: str,
    out: Path = typer.Option(..., "--out", "-f", help="Zieldatei (.ers oder .xml)."),
) -> None:
    """Speichert den letzten Beweisnachweis einer Version."""
    data = get_client().get_bytes(SERVICE, f"preservation/records/{record_id}/evidence")
    out.write_bytes(data)
    typer.echo(f"{len(data)} Byte nach {out}")


@preservation_app.command("restore")
def restore(ctx: typer.Context, record_id: str) -> None:
    """Schreibt eine Version aus der Middleware zurück, wenn OG Docs Kopie fehlt."""
    emit(
        get_client().post(SERVICE, f"preservation/records/{record_id}/restore"),
        output_format=output_format(ctx),
    )
