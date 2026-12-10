"""Objekttypen/Constraints (2.2) - duenne Wrapper um object-type-service.
`create`/`update` nehmen eine JSON-Datei (`ObjectTypeCreate`/`ObjectTypeUpdate`-
Body) statt einzelner Flags, da das Schema zu viele optionale, teils
verschachtelte Felder hat (attributes/naming_constraints/conditions/...) fuer
eine sinnvolle Flag-Oberflaeche."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

object_type_app = typer.Typer(help="Objekttypen/Constraints (2.2).")


def register(app: typer.Typer) -> None:
    app.add_typer(object_type_app, name="object-type")


@object_type_app.command("list")
def list_cmd(ctx: typer.Context) -> None:
    client = get_client()
    result = client.get("object-type-service", "object-types")
    emit(result, output_format=output_format(ctx), columns=["id", "name", "applies_to"])


@object_type_app.command("get")
def get_cmd(ctx: typer.Context, object_type_id: int) -> None:
    client = get_client()
    result = client.get("object-type-service", f"object-types/{object_type_id}")
    emit(result, output_format=output_format(ctx))


@object_type_app.command("create")
def create_cmd(
    ctx: typer.Context,
    file: Path = typer.Option(
        ..., "--file", "-f", exists=True, help="JSON-Datei mit ObjectTypeCreate-Body."
    ),
) -> None:
    client = get_client()
    payload = json.loads(file.read_text(encoding="utf-8"))
    result = client.post("object-type-service", "object-types", json_body=payload)
    emit(result, output_format=output_format(ctx))


@object_type_app.command("update")
def update_cmd(
    ctx: typer.Context,
    object_type_id: int,
    file: Path = typer.Option(
        ..., "--file", "-f", exists=True, help="JSON-Datei mit ObjectTypeUpdate-Body."
    ),
) -> None:
    client = get_client()
    payload = json.loads(file.read_text(encoding="utf-8"))
    result = client.put("object-type-service", f"object-types/{object_type_id}", json_body=payload)
    emit(result, output_format=output_format(ctx))


@object_type_app.command("delete")
def delete_cmd(ctx: typer.Context, object_type_id: int) -> None:
    client = get_client()
    client.delete("object-type-service", f"object-types/{object_type_id}")
    typer.echo(f"Objekttyp {object_type_id} geloescht.")


# --- Office properties (P108-S7/S8, ADR 0292 Decision 4) ---------------------------------

# The fields of `ObjectTypeUpdate`: an update replaces every one it carries,
# so changing the Office properties sends the type's current values along.
_UPDATE_FIELDS = (
    "attributes", "naming_constraints", "conditions", "allowed_parent_types",
    "status_transitions", "icon", "kennzeichen_format", "kennzeichen_display_override",
    "required_signature_level", "default_retention_days", "deletion_reason_required_override",
    "default_archive_after_days", "archive_encryption_enabled", "classification_level",
    "metadata_mappings", "einvoice_default", "preservation", "aussonderung_exempt",
    "aussonderung_proposal", "allowed_child_folder_types", "allowed_document_types",
    "default_child_folder_type", "default_document_type", "children_from_template_only",
)  # fmt: skip
_SYSTEM_FIELDS = (
    "title", "kennzeichen", "aktenzeichen", "vorgangsnummer", "version", "author", "status",
)  # fmt: skip


def parse_office_entry(text: str) -> dict:
    """`kennzeichen`, `attr:Gemarkung`, `title=Dokumenttitel` (field=property)."""
    field, _, name = text.partition("=")
    field = field.strip()
    if field not in _SYSTEM_FIELDS and not (field.startswith("attr:") and len(field) > 5):
        raise typer.BadParameter(
            f"{field!r}: erlaubt sind {', '.join(_SYSTEM_FIELDS)} oder attr:<Attribut>"
        )
    return {"field": field, "property": name.strip()} if name.strip() else {"field": field}


@object_type_app.command("office-properties")
def office_properties_cmd(
    ctx: typer.Context,
    object_type_id: int,
    entries: list[str] = typer.Argument(
        None,
        help="Neue Liste: Feld oder Feld=Name, z. B. kennzeichen attr:Gemarkung title=Titel",
    ),
    clear: bool = typer.Option(False, "--clear", help="Alle Office-Eigenschaften entfernen."),
) -> None:
    """Zeigt oder setzt die Office-Eigenschaften eines Dokumenttyps. Ohne
    Einträge: anzeigen. Alle anderen Felder des Typs bleiben, wie sie sind."""
    client = get_client()
    path = f"object-types/{object_type_id}"
    current = client.get("object-type-service", path)
    if not entries and not clear:
        rows = [
            {"field": e["field"], "property": e.get("property") or "(Standard OGDoc.…)"}
            for e in current.get("office_properties") or []
        ]
        emit(rows, output_format=output_format(ctx), columns=["field", "property"])
        return
    new = [] if clear else [parse_office_entry(e) for e in entries]
    payload = {field: current.get(field) for field in _UPDATE_FIELDS if field in current}
    payload["office_properties"] = new
    result = client.put("object-type-service", path, json_body=payload)
    emit(result.get("office_properties") or [], output_format=output_format(ctx),
         columns=["field", "property"])  # fmt: skip
