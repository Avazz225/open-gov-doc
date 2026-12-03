"""Webhook subscriptions (P105-S33, ADR 0287 Decision 4): a Fachverfahren
learns of changes by signed HTTP callbacks - wrapper around integration-service
`/webhooks`. A Fachverfahren client manages its own subscriptions; an admin
with user management manages all of them (`--owner` for a client)."""

from __future__ import annotations

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

webhook_app = typer.Typer(
    help="Webhook-Abonnements: signierte Benachrichtigungen an Fachverfahren (ADR 0287)."
)

SERVICE = "integration-service"
_COLUMNS = [
    "id",
    "owner_principal",
    "description",
    "url",
    "active",
    "pending_deliveries",
    "last_delivery_status",
]
_DELIVERY_COLUMNS = ["id", "event_type", "status", "attempts", "last_status_code", "created_at"]


def register(app: typer.Typer) -> None:
    app.add_typer(webhook_app, name="webhook")


def _secret_notice(subscription_id: str, secret: str) -> None:
    typer.echo("")
    typer.echo(f"Abonnement: {subscription_id}")
    typer.echo(f"Secret:     {secret}")
    typer.echo("Das Secret wird nur jetzt angezeigt - damit prüft das Fachverfahren die Signatur.")


def _scope(folder: str | None, object_type: int | None, case: str | None) -> dict:
    return {
        key: value
        for key, value in (
            ("scope_folder_id", folder),
            ("scope_object_type_id", object_type),
            ("scope_case_id", case),
        )
        if value is not None
    }


@webhook_app.command("event-types")
def event_types_cmd(ctx: typer.Context) -> None:
    """Die Ereignisse, die abonniert werden können."""
    emit(
        get_client().get(SERVICE, "webhooks/event-types"),
        output_format=output_format(ctx),
        columns=["name", "label", "object_type"],
    )


@webhook_app.command("list")
def list_cmd(
    ctx: typer.Context,
    owner: str | None = typer.Option(None, "--owner", help="Nur die einer Anbindung (Admin)."),
) -> None:
    emit(
        get_client().get(SERVICE, "webhooks/subscriptions", params={"owner_principal": owner}),
        output_format=output_format(ctx),
        columns=_COLUMNS,
    )


@webhook_app.command("show")
def show_cmd(ctx: typer.Context, subscription_id: str) -> None:
    emit(
        get_client().get(SERVICE, f"webhooks/subscriptions/{subscription_id}"),
        output_format=output_format(ctx),
    )


@webhook_app.command("create")
def create_cmd(
    ctx: typer.Context,
    url: str = typer.Option(..., "--url", help="Ziel-URL des Fachverfahrens (http/https)."),
    events: list[str] = typer.Option(
        ..., "--event", help="Ereignis, mehrfach angebbar (siehe `dms webhook event-types`)."
    ),
    description: str = typer.Option("", "--description"),
    owner: str | None = typer.Option(
        None, "--owner", help="principal_id der Anbindung (nur Admin; sonst die eigene)."
    ),
    folder: str | None = typer.Option(None, "--folder", help="Nur in diesem Ordner und darunter."),
    object_type: int | None = typer.Option(None, "--object-type", help="Nur dieser Objekttyp."),
    case: str | None = typer.Option(None, "--case", help="Nur dieser Vorgang."),
) -> None:
    """Legt das Abonnement an. Das Signatur-Secret erscheint nur in dieser Antwort."""
    body: dict = {"url": url, "event_types": events, "description": description}
    body.update(_scope(folder, object_type, case))
    if owner is not None:
        body["owner_principal"] = owner
    result = get_client().post(SERVICE, "webhooks/subscriptions", json_body=body)
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    secret = result.pop("secret")
    emit(result, output_format="table")
    _secret_notice(result["id"], secret)


@webhook_app.command("update")
def update_cmd(
    ctx: typer.Context,
    subscription_id: str,
    url: str | None = typer.Option(None, "--url"),
    events: list[str] | None = typer.Option(None, "--event", help="Ersetzt die Ereignisliste."),
    description: str | None = typer.Option(None, "--description"),
    folder: str | None = typer.Option(None, "--folder"),
    object_type: int | None = typer.Option(None, "--object-type"),
    case: str | None = typer.Option(None, "--case"),
    active: bool | None = typer.Option(
        None, "--resume/--pause", help="Fortsetzen (hebt eine Fehlerpause auf) oder anhalten."
    ),
) -> None:
    body: dict = _scope(folder, object_type, case)
    for key, value in (
        ("url", url),
        ("event_types", events or None),
        ("description", description),
        ("active", active),
    ):
        if value is not None:
            body[key] = value
    if not body:
        raise typer.BadParameter("Nichts zu ändern.")
    emit(
        get_client().patch(SERVICE, f"webhooks/subscriptions/{subscription_id}", json_body=body),
        output_format=output_format(ctx),
    )


@webhook_app.command("rotate-secret")
def rotate_cmd(ctx: typer.Context, subscription_id: str) -> None:
    """Neues Secret; das alte signiert noch 24 Stunden mit (Übergangszeit)."""
    result = get_client().post(SERVICE, f"webhooks/subscriptions/{subscription_id}/secret")
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    _secret_notice(subscription_id, result["secret"])
    typer.echo(f"Das alte Secret gilt noch bis {result['previous_secret_valid_until']}.")


@webhook_app.command("test")
def test_cmd(ctx: typer.Context, subscription_id: str) -> None:
    """Schickt ein Test-Ereignis (webhook.test) und zeigt das Ergebnis."""
    result = get_client().post(SERVICE, f"webhooks/subscriptions/{subscription_id}/test")
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    emit(
        {k: result.get(k) for k in ("id", "status", "last_status_code", "last_error")},
        output_format="table",
    )


@webhook_app.command("deliveries")
def deliveries_cmd(
    ctx: typer.Context,
    subscription_id: str,
    status: str | None = typer.Option(None, "--status", help="pending, succeeded oder failed."),
    limit: int = typer.Option(50, "--limit"),
) -> None:
    """Das Zustellprotokoll, neueste zuerst."""
    page = get_client().get(
        SERVICE,
        f"webhooks/subscriptions/{subscription_id}/deliveries",
        params={"status": status, "limit": limit},
    )
    emit(page["items"], output_format=output_format(ctx), columns=_DELIVERY_COLUMNS)


@webhook_app.command("delivery")
def delivery_cmd(ctx: typer.Context, delivery_id: str) -> None:
    """Eine Zustellung mit Nutzlast und allen Versuchen."""
    emit(
        get_client().get(SERVICE, f"webhooks/deliveries/{delivery_id}"),
        output_format=output_format(ctx),
    )


@webhook_app.command("redeliver")
def redeliver_cmd(ctx: typer.Context, delivery_id: str) -> None:
    """Stellt eine abgeschlossene Zustellung erneut zu (gleiche webhook-id)."""
    emit(
        get_client().post(SERVICE, f"webhooks/deliveries/{delivery_id}/redeliver"),
        output_format=output_format(ctx),
    )


@webhook_app.command("delete")
def delete_cmd(
    subscription_id: str,
    yes: bool = typer.Option(False, "--yes", help="Ohne Rückfrage."),
) -> None:
    """Löscht das Abonnement samt Zustellprotokoll."""
    if not yes and not typer.confirm(f"Abonnement {subscription_id} löschen?"):
        raise typer.Abort()
    get_client().delete(SERVICE, f"webhooks/subscriptions/{subscription_id}")
    typer.echo(f"Abonnement {subscription_id} gelöscht.")
