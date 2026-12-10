"""The shared address book (P108-S4/S5, ADR 0292 Decision 2): wrapper around
contact-service. Reading needs `contacts.read` (everyone); creating and the
vCard import `contacts.write` (role „Kontakte pflegen"); merging,
anonymising, deleting and the privacy review `admin.contacts` (role
„Kontaktverwaltung")."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

contact_app = typer.Typer(help="Gemeinsames Adressbuch (Kontakte).")

SERVICE = "contact-service"
_COLUMNS = ["id", "display_name", "kind", "organisation_name", "active", "updated_at"]


def register(app: typer.Typer) -> None:
    app.add_typer(contact_app, name="contact")


def _path(*parts: str) -> str:
    return "/".join(quote(p, safe="") for p in parts)


@contact_app.command("search")
def search_cmd(
    ctx: typer.Context,
    query: str = typer.Argument("", help="Wörter in Name, Organisation, E-Mail, Ort …"),
    kind: str | None = typer.Option(None, "--kind", help="person oder organisation"),
    inactive: bool = typer.Option(False, "--inactive", help="Auch deaktivierte."),
    limit: int = typer.Option(50, "--limit"),
) -> None:
    page = get_client().get(
        SERVICE,
        "contacts",
        params={"q": query or None, "kind": kind, "include_inactive": inactive or None,
                "limit": limit},
    )  # fmt: skip
    if output_format(ctx) == "json":
        emit(page, output_format="json")
        return
    emit(page["items"], output_format="table", columns=_COLUMNS)
    typer.echo(f"{len(page['items'])} von {page['total']}")


@contact_app.command("show")
def show_cmd(ctx: typer.Context, contact_id: str) -> None:
    emit(get_client().get(SERVICE, _path("contacts", contact_id)), output_format=output_format(ctx))


@contact_app.command("links")
def links_cmd(ctx: typer.Context, contact_id: str) -> None:
    """Wo der Kontakt verknüpft ist (nur, was Sie lesen dürfen)."""
    emit(
        get_client().get(SERVICE, _path("contacts", contact_id, "links")),
        output_format=output_format(ctx),
        columns=["target_kind", "target_id", "role", "role_label", "created_by"],
    )


@contact_app.command("review")
def review_cmd(
    ctx: typer.Context,
    older_than_days: int | None = typer.Option(None, "--older-than-days"),
) -> None:
    """Datenschutz-Prüfliste: lange unveränderte, nirgends verknüpfte Kontakte."""
    emit(
        get_client().get(SERVICE, "contacts/review", params={"older_than_days": older_than_days}),
        output_format=output_format(ctx),
        columns=_COLUMNS,
    )


@contact_app.command("merge")
def merge_cmd(ctx: typer.Context, target_id: str, source_ids: list[str]) -> None:
    """Führt Dubletten in TARGET_ID zusammen; ihre Verknüpfungen ziehen mit."""
    emit(
        get_client().post(
            SERVICE, _path("contacts", target_id, "merge"), json_body={"source_ids": source_ids}
        ),
        output_format=output_format(ctx),
    )


@contact_app.command("anonymize")
def anonymize_cmd(
    ctx: typer.Context,
    contact_id: str,
    reason: str = typer.Option(..., "--reason", help="z. B. Löschantrag nach Art. 17 DSGVO"),
) -> None:
    """Entfernt die Personendaten; Verknüpfungen bleiben als „gelöschter Kontakt"."""
    emit(
        get_client().post(
            SERVICE, _path("contacts", contact_id, "anonymize"), json_body={"reason": reason}
        ),
        output_format=output_format(ctx),
    )


@contact_app.command("delete")
def delete_cmd(contact_id: str, reason: str = typer.Option(..., "--reason")) -> None:
    """Löscht einen nirgends verknüpften Kontakt (sonst: anonymize)."""
    get_client().delete(SERVICE, _path("contacts", contact_id), params={"reason": reason})
    typer.echo(f"Kontakt {contact_id} gelöscht.")


@contact_app.command("vcard-import")
def vcard_import_cmd(
    ctx: typer.Context,
    file: Path = typer.Argument(..., exists=True, dir_okay=False),
    dry_run: bool = typer.Option(False, "--dry-run", help="Nur Vorschau mit Dubletten."),
    with_duplicates: bool = typer.Option(
        False, "--with-duplicates", help="Auch Karten anlegen, die es schon gibt."
    ),
) -> None:
    content = file.read_bytes()
    client = get_client()
    if dry_run:
        cards = client.request("POST", SERVICE, "contacts/vcard/preview", content=content).json()[
            "cards"
        ]
        if output_format(ctx) == "json":
            emit(cards, output_format="json")
            return
        rows = [
            {
                "card": card["number"],
                "name": " ".join(
                    filter(None, [(card.get("contact") or {}).get("given_name"),
                                  (card.get("contact") or {}).get("family_name")])
                ) or (card.get("contact") or {}).get("organisation_name", ""),
                "duplicate_of": ", ".join(d["display_name"] for d in card.get("duplicates") or []),
                "error": card.get("error") or "",
            }
            for card in cards
        ]  # fmt: skip
        emit(rows, output_format="table", columns=["card", "name", "duplicate_of", "error"])
        return
    result = client.request(
        "POST",
        SERVICE,
        "contacts/vcard/import",
        content=content,
        params={"duplicates": "create" if with_duplicates else "skip"},
    ).json()
    if output_format(ctx) == "json":
        emit(result, output_format="json")
        return
    typer.echo(f"{result['created']} angelegt, {result['skipped']} als Dublette übersprungen.")
    for error in result["errors"]:
        typer.echo(f"  {error}")


@contact_app.command("vcard-export")
def vcard_export_cmd(
    contact_ids: list[str],
    output: Path = typer.Option(..., "--output", "-o", dir_okay=False),
) -> None:
    data = (
        get_client()
        .request("POST", SERVICE, "contacts/vcard/export", json_body=contact_ids)
        .content
    )
    output.write_bytes(data)
    typer.echo(f"{len(contact_ids)} Kontakte nach {output} geschrieben.")
