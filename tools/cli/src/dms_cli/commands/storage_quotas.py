"""Storage quotas on filing areas (P102-S7, ADR 0278): a folder directly
below the root or a teamspace, with everything beneath. document-service;
`admin.storage` (role `domain-admin-storage`)."""

from __future__ import annotations

import re

import typer

from dms_cli.context import get_client, output_format
from dms_cli.output import emit

storage_quotas_app = typer.Typer(help="Speicherkontingente je Ablagebereich/Teamspace.")

_UNITS = {"": 1024**3, "B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
_LEVELS = {0: "in Ordnung", 1: "Warnschwelle", 2: "VOLL"}


def register(app: typer.Typer) -> None:
    app.add_typer(storage_quotas_app, name="storage-quotas")


def parse_size(text: str) -> int:
    """`10GB`, `2,5 GB`, `500MB`, a bare number means GB."""
    match = re.fullmatch(r"\s*([\d.,]+)\s*([KMGT]?B)?\s*", text, re.IGNORECASE)
    if not match:
        raise typer.BadParameter("z. B. 10GB, 500MB oder 2,5GB")
    number = float(match.group(1).replace(",", "."))
    if number <= 0:
        raise typer.BadParameter("Das Kontingent muss größer als 0 sein")
    return int(number * _UNITS[(match.group(2) or "").upper()])


def format_size(value: int) -> str:
    for unit in ("TB", "GB", "MB", "KB"):
        if value >= _UNITS[unit]:
            return f"{value / _UNITS[unit]:.1f}".replace(".", ",").removesuffix(",0") + f" {unit}"
    return f"{value} B"


def _rows(areas: list[dict]) -> list[dict]:
    rows = []
    for area in areas:
        quota = area.get("quota") or (area if "limit_bytes" in area else None)
        rows.append(
            {
                "folder_id": area["folder_id"],
                "area": area.get("name") or area.get("label"),
                "used": format_size(quota["used_bytes"]) if quota else "",
                "limit": format_size(quota["limit_bytes"]) if quota else "-",
                "percent": f"{quota['percent']:.1f}".replace(".", ",") if quota else "",
                "warn": f"{quota['warn_percent']} %" if quota else "",
                "state": _LEVELS[quota["level"]] if quota else "",
            }
        )
    return rows


_COLUMNS = ["folder_id", "area", "used", "limit", "percent", "warn", "state"]


@storage_quotas_app.command("list")
def list_cmd(
    ctx: typer.Context,
    all_: bool = typer.Option(False, "--all", help="Auch Bereiche ohne Kontingent."),
) -> None:
    """Die Kontingente mit Belegung (mit --all jeder Ablagebereich)."""
    client = get_client()
    if all_:
        areas = client.get("document-service", "storage-quotas/areas")
    else:
        areas = client.get("document-service", "storage-quotas")
    if output_format(ctx) == "json":
        emit(areas, output_format="json")
        return
    emit(_rows(areas), output_format="table", columns=_COLUMNS)


@storage_quotas_app.command("set")
def set_cmd(
    ctx: typer.Context,
    folder_id: str = typer.Argument(..., help="Der Ablagebereich (Ordner unter der Ablage)."),
    limit: str = typer.Argument(..., help="z. B. 10GB oder 500MB"),
    warn: int = typer.Option(80, "--warn", min=50, max=99, help="Warnschwelle in Prozent."),
) -> None:
    """Setzt das Kontingent eines Bereichs; die Belegung wird sofort berechnet."""
    quota = get_client().put(
        "document-service",
        f"storage-quotas/{folder_id}",
        json_body={"limit_bytes": parse_size(limit), "warn_percent": warn},
    )
    if output_format(ctx) == "json":
        emit(quota, output_format="json")
        return
    typer.echo(
        f"{quota['label']}: {format_size(quota['used_bytes'])} von "
        f"{format_size(quota['limit_bytes'])} belegt ({_LEVELS[quota['level']]}), "
        f"Warnung ab {quota['warn_percent']} %."
    )


@storage_quotas_app.command("remove")
def remove_cmd(folder_id: str) -> None:
    """Entfernt das Kontingent eines Bereichs (danach unbegrenzt)."""
    get_client().delete("document-service", f"storage-quotas/{folder_id}")
    typer.echo("Kontingent entfernt.")


@storage_quotas_app.command("refresh")
def refresh_cmd(ctx: typer.Context) -> None:
    """Berechnet die Belegung aller Kontingente jetzt neu."""
    quotas = get_client().post("document-service", "storage-quotas/refresh")
    if output_format(ctx) == "json":
        emit(quotas, output_format="json")
        return
    emit(_rows(quotas), output_format="table", columns=_COLUMNS)
