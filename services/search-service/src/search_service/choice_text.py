"""Search text of value-list and contact attributes, and of linked contacts
(P108-S3/S5, ADR 0292).

A `choice` attribute stores keys (`"001"`); people search for the label
(„Altstadt"). The index gets both: for each choice value of a document, its
key and its label go into the search vector with weight C. Lists and object
types are read from object-type-service and kept for five minutes; when it
can't be reached, the document is indexed without the labels (logged) and
gets them with its next reindex.

Since P108-S5 the same holds for contacts: the names of a `contact`
attribute's contacts and of the contacts linked to the document (sender,
recipient, Beteiligte) go in too, read from contact-service's internal
endpoints as `search-service`.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote

import httpx
from search_service.settings import Settings

logger = logging.getLogger(__name__)

TTL_SECONDS = 300.0

_client: httpx.AsyncClient | None = None
_contacts: httpx.AsyncClient | None = None
_types: dict[int, tuple[float, dict | None]] = {}
_lists: dict[str, tuple[float, dict[str, str]]] = {}


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(base_url=Settings().object_type_service_base_url, timeout=10.0)
    return _client


def _contact_http() -> httpx.AsyncClient:
    global _contacts
    if _contacts is None:
        _contacts = httpx.AsyncClient(
            base_url=Settings().contact_service_base_url,
            timeout=10.0,
            headers={"X-DMS-Principal": "search-service"},
        )
    return _contacts


async def _contact_names(ids: list[str]) -> list[str]:
    if not ids:
        return []
    response = await _contact_http().post("/internal/contacts/lookup", json={"ids": ids})
    response.raise_for_status()
    found = response.json()
    return [found[i]["display_name"] for i in ids if i in found]


async def _linked_names(document_id: str) -> list[str]:
    response = await _contact_http().post(
        "/internal/links/names", json={"target_kind": "document", "target_ids": [document_id]}
    )
    response.raise_for_status()
    return response.json().get(document_id, [])


def clear_cache() -> None:
    _types.clear()
    _lists.clear()


async def _object_type(object_type_id: int) -> dict | None:
    cached = _types.get(object_type_id)
    if cached and time.monotonic() - cached[0] < TTL_SECONDS:
        return cached[1]
    response = await _http().get(f"/object-types/{object_type_id}")
    found = None if response.status_code == 404 else response.raise_for_status().json()
    _types[object_type_id] = (time.monotonic(), found)
    return found


async def _labels(name: str) -> dict[str, str]:
    cached = _lists.get(name)
    if cached and time.monotonic() - cached[0] < TTL_SECONDS:
        return cached[1]
    response = await _http().get(f"/value-lists/{quote(name, safe='')}")
    labels: dict[str, str] = {}
    if response.status_code != 404:
        response.raise_for_status()
        labels = {e["key"]: e["label"] for e in response.json().get("entries", [])}
    _lists[name] = (time.monotonic(), labels)
    return labels


def _keys(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if v not in (None, "")]
    return [] if value in (None, "") else [str(value)]


async def attribute_text(
    object_type_id: int | None, attributes: dict, document_id: str | None = None
) -> str:
    """Keys and labels of the document's choice values, the names of its
    contact attributes' contacts and of its linked contacts, space-separated."""
    words: list[str] = []
    if document_id:
        try:
            words += await _linked_names(document_id)
        except Exception:  # noqa: BLE001 - index without them rather than not at all
            logger.warning("linked_contacts_unavailable", exc_info=True)
    return " ".join([*words, await _attribute_words(object_type_id, attributes)]).strip()


async def _attribute_words(object_type_id: int | None, attributes: dict) -> str:
    if object_type_id is None or not attributes:
        return ""
    try:
        object_type = await _object_type(object_type_id)
        if object_type is None:
            return ""
        words: list[str] = []
        contact_ids: list[str] = []
        for definition in object_type.get("attributes") or []:
            if definition.get("type") == "contact":
                contact_ids += _keys(attributes.get(definition.get("name")))
                continue
            if definition.get("type") != "choice" or not definition.get("value_list"):
                continue
            keys = _keys(attributes.get(definition.get("name")))
            if not keys:
                continue
            labels = await _labels(definition["value_list"])
            for key in keys:
                words.append(key)
                if labels.get(key):
                    words.append(labels[key])
        words += await _contact_names(contact_ids)
        return " ".join(words)
    except Exception:  # noqa: BLE001 - index without labels rather than not at all
        logger.warning("choice_labels_unavailable", exc_info=True)
        return ""


async def contact_targets(contact_id: str) -> list[dict]:
    """The objects a contact is linked to (for re-indexing after a change)."""
    response = await _contact_http().get(f"/internal/contacts/{quote(contact_id, safe='')}/targets")
    if response.status_code == 404:
        return []
    response.raise_for_status()
    return response.json()
