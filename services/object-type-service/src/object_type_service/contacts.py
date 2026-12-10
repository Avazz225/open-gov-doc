"""The attribute type `contact` (P108-S5, ADR 0292 Decision 2): the value is
a contact id of the shared address book, checked to exist through
contact-service (`POST /internal/contacts/lookup`).

- At save time of a type: `multiple` is a boolean, and a contact can't be
  computed.
- At validation: the ids the record names (and held before) are looked up;
  the constraint engine gets the active ones, the inactive ones (merged,
  anonymised or switched off) and those of them - or of ids deleted since -
  the record already holds.
  An unreachable contact-service fails the validation (503) rather than
  letting an unchecked id through.
"""

from __future__ import annotations

import httpx

from object_type_service.settings import Settings


class ContactsUnavailableError(RuntimeError):
    pass


class DefinitionError(ValueError):
    pass


_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=Settings().contact_service_base_url,
            timeout=10.0,
            headers={"X-DMS-Principal": "object-type-service"},
        )
    return _client


def check_definitions(attributes: list[dict]) -> None:
    for attribute in attributes:
        if attribute.get("type") != "contact":
            continue
        label = attribute.get("name")
        if not isinstance(attribute.get("multiple", False), bool):
            raise DefinitionError(f"Attribut {label!r}: multiple ist true oder false")
        if attribute.get("computed"):
            raise DefinitionError(f"Attribut {label!r}: ein Kontakt kann nicht berechnet werden")


def _ids(value) -> set[str]:
    if isinstance(value, list):
        return {str(v) for v in value if v}
    return {str(value)} if value else set()


async def lookup(ids: set[str]) -> dict[str, dict]:
    if not ids:
        return {}
    try:
        response = await _http().post("/internal/contacts/lookup", json={"ids": sorted(ids)})
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ContactsUnavailableError(f"Kontakte nicht prüfbar: {exc}") from exc
    return response.json()


async def resolve_for_validation(
    attributes: list[dict], values: dict, previous: dict | None
) -> list[dict]:
    contact_attributes = [a for a in attributes if a.get("type") == "contact"]
    if not contact_attributes:
        return attributes
    wanted: set[str] = set()
    for attribute in contact_attributes:
        wanted |= _ids(values.get(attribute.get("name")))
    if not wanted:
        return attributes
    found = await lookup(wanted)
    active = sorted(i for i, entry in found.items() if entry.get("active"))
    inactive = sorted(i for i, entry in found.items() if not entry.get("active"))
    # A contact deleted since (only links block a deletion, not attribute
    # values) may stay where the record already held it.
    gone = wanted - set(found)
    resolved = []
    for attribute in attributes:
        if attribute.get("type") != "contact":
            resolved.append(attribute)
            continue
        held = _ids((previous or {}).get(attribute.get("name")))
        resolved.append(
            {
                **attribute,
                "active_contacts": active,
                "inactive_contacts": inactive,
                "kept_contacts": sorted(held & (set(inactive) | gone)),
            }
        )
    return resolved
