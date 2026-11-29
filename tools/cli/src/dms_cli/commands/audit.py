"""The audit trail's archive, verification, restore and retention (P101-S3a/
S3b, ADR 0274). audit-service; role `domain-admin-audit` (`audit.read`,
`audit.archive`, `audit.retention`)."""

from __future__ import annotations

import time

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

audit_app = typer.Typer(help="Audit-Trail: Archiv und Prüfung der Hash-Kette.")


def register(app: typer.Typer) -> None:
    app.add_typer(audit_app, name="audit")


@audit_app.command("status")
def status_cmd(ctx: typer.Context) -> None:
    """Live-Fenster, ausgelagerte Segmente und Stand der Kettenprüfung."""
    status = get_client().get("audit-service", "archive")
    if output_format(ctx) == "json":
        emit(status, output_format="json")
        return
    window = (
        f"{status['live_window_days']} Tage (Testbetrieb)"
        if status["live_window_days"] is not None
        else f"{status['live_months']} Monate"
    )
    verification = status["verification"]
    typer.echo(
        f"Live-Fenster: {window} · ausgelagert wird vor {status['boundary'][:10]} · "
        f"live: {status['live_rows']} Einträge, ältester {(status['oldest_live'] or '–')[:10]}"
    )
    state = {True: "intakt", False: "GEBROCHEN", None: "noch nicht geprüft"}[verification["ok"]]
    typer.echo(f"Kette: {state} (zuletzt {(verification['last_run_at'] or '–')[:19]})")
    if verification["ok"] is False:
        typer.secho(
            f"  bei id {verification['broken_at_id']}: {verification['error']}",
            fg=typer.colors.RED,
        )
    if status["segments"]:
        typer.echo("")
        emit(
            status["segments"],
            output_format="table",
            columns=[
                "number",
                "month",
                "count",
                "pinned",
                "redacted",
                "version",
                "status",
                "timestamp",
            ],
        )


@audit_app.command("verify")
def verify_cmd(
    ctx: typer.Context,
    full: bool = typer.Option(
        False, "--full", help="Auch alle Segmente: Manifest-Kette, Dateien, Zeitstempel."
    ),
    live: bool = typer.Option(False, "--live", help="Die ganze Live-Tabelle neu prüfen."),
    timeout: int = typer.Option(1800, "--timeout"),
) -> None:
    """Prüft die Hash-Kette: ohne Option ab der letzten erfolgreichen Prüfung,
    `--live` die ganze Live-Tabelle, `--full` zusätzlich alle Segmente."""
    client = get_client()
    if not full and not live:
        result = client.get("audit-service", "events/verify", params={"scope": "incremental"})
        if output_format(ctx) == "json":
            emit(result, output_format="json")
            return
        if result["ok"]:
            typer.secho(
                f"Live-Tabelle intakt: {result['checked']} Einträge ab id {result['from_id']}.",
                fg=typer.colors.GREEN,
            )
        else:
            typer.secho(
                f"GEBROCHEN bei id {result['broken_at_id']}: {result['error']}", fg=typer.colors.RED
            )
            raise typer.Exit(1)
        return
    run = client.post(
        "audit-service", "verify-runs", json_body={"scope": "all" if full else "live"}
    )
    deadline = time.monotonic() + timeout
    while run["status"] == "running" and time.monotonic() < deadline:
        time.sleep(2)
        run = client.get("audit-service", f"verify-runs/{run['id']}")
    if output_format(ctx) == "json":
        emit(run, output_format="json")
        return
    if run["status"] == "running":
        typer.echo(f"Läuft noch: Prüfung {run['id']}")
        return
    result = run["result"] or {}
    if result.get("ok"):
        archived = (
            f"{result['segments']} Segmente mit {result['archived_events']} Einträgen, "
            if result.get("segments") is not None
            else ""
        )
        typer.secho(
            f"Intakt: {archived}{result['live_events']} Einträge live.", fg=typer.colors.GREEN
        )
        return
    typer.secho("NICHT INTAKT:", fg=typer.colors.RED)
    for problem in result.get("problems") or [{"segment": None, "error": result.get("error")}]:
        where = f"Segment {problem['segment']}" if problem.get("segment") else "Live"
        typer.echo(f"  {where}: {problem['error']}")
    raise typer.Exit(1)


@audit_app.command("archive-run")
def archive_run_cmd() -> None:
    """Lagert fällige Monate jetzt aus statt bei der nächsten stündlichen Prüfung."""
    get_client().post("audit-service", "archive/run")
    typer.echo("Auslagerung gestartet - Stand mit `dms audit status`.")


@audit_app.command("restore")
def restore_cmd(
    month: str = typer.Argument(..., help="JJJJ-MM, z. B. 2026-09"),
    days: int | None = typer.Option(None, "--days", help="Wie lange (Standard 30 Tage)."),
    wait: bool = typer.Option(True, "--wait/--no-wait"),
) -> None:
    """Holt einen ausgelagerten Monat für Forensik-Trace, Query-Konsole und
    Berichte zurück - jedes Segment wird vorher geprüft. Ein bereits
    zurückgeholter Monat wird verlängert."""
    client = get_client()
    body: dict = {"month": month}
    if days is not None:
        body["days"] = days
    restore = client.post("audit-service", "archive/restores", json_body=body)
    while wait and restore["status"] == "running":
        time.sleep(1)
        restore = next(
            r for r in client.get("audit-service", "archive/restores") if r["id"] == restore["id"]
        )
    if restore["status"] == "failed":
        typer.secho(f"Fehlgeschlagen: {restore['error']}", fg=typer.colors.RED)
        raise typer.Exit(1)
    typer.echo(
        f"{month}: {restore['status']}, {restore['rows']} Einträge, "
        f"bis {restore['expires_at'][:10]} (Rückholung {restore['id']})"
    )


@audit_app.command("restores")
def restores_cmd(ctx: typer.Context) -> None:
    """Zurückgeholte Monate."""
    restores = get_client().get("audit-service", "archive/restores")
    if output_format(ctx) != "json":
        for r in restores:
            error = (r.get("error") or "").splitlines()[0] if r.get("error") else ""
            r["error"] = error[:80] + ("…" if len(error) > 80 else "")
    emit(
        restores,
        output_format=output_format(ctx),
        columns=["id", "month", "status", "rows", "expires_at", "requested_by", "error"],
    )


@audit_app.command("end-restore")
def end_restore_cmd(restore_id: str) -> None:
    """Beendet eine Rückholung vorzeitig."""
    get_client().delete("audit-service", f"archive/restores/{restore_id}")
    typer.echo("Rückholung beendet.")


@audit_app.command("retention")
def retention_cmd(
    ctx: typer.Context,
    period: list[str] = typer.Option(
        None, "--period", help="klasse=tage, z. B. operational=1095 (nie unter der Mindestfrist)."
    ),
    rule: list[str] = typer.Option(
        None, "--rule", help="präfix=klasse, z. B. document.viewed=operational."
    ),
) -> None:
    """Zeigt die Aufbewahrungsfristen; mit `--period`/`--rule` werden sie geändert
    (die eigenen Zuordnungen werden dabei vollständig ersetzt)."""
    client = get_client()
    if period or rule:
        current = client.get("audit-service", "retention")
        periods = {
            c["name"]: c["days"]
            for c in current["classes"]
            if c["name"] != "permanent" and c["days"] != c["default_days"]
        }
        for item in period or []:
            name, _, days = item.partition("=")
            periods[name.strip()] = int(days)
        rules = current["rules"] if rule is None else []
        for item in rule or []:
            prefix, _, cls = item.partition("=")
            rules.append({"prefix": prefix.strip(), "class": cls.strip()})
        result = client.put(
            "audit-service", "retention", json_body={"periods": periods, "rules": rules}
        )
    else:
        result = client.get("audit-service", "retention")
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    for c in result["classes"]:
        days = "dauerhaft" if c["days"] is None else f"{c['days']} Tage"
        floor = f" (mindestens {c['floor_days']})" if c["floor_days"] else ""
        typer.echo(f"{c['name']:<12} {days}{floor}")
    if result["rules"]:
        typer.echo(
            "Eigene Zuordnungen: "
            + ", ".join(f"{r['prefix']}={r['class']}" for r in result["rules"])
        )
    typer.echo("Live gehalten: dauerhafte Ereignisse und " + ", ".join(result["pinned_types"]))
