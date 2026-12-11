import httpx


class ObjectTypeClient:
    """HTTP client against the Object-Type Service (2.2/4.5) - Folder
    Service calls its `/validate` endpoint instead of embedding the
    constraint-engine library itself (no import of another service's
    internals)."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def validate(
        self,
        object_type_id: int,
        *,
        name: str,
        attributes: dict,
        parent_object_type_id: int | None = None,
        parent_is_root: bool = False,
        previous_attributes: dict | None = None,
    ) -> list[str]:
        result = await self.validate_full(
            object_type_id,
            name=name,
            attributes=attributes,
            parent_object_type_id=parent_object_type_id,
            parent_is_root=parent_is_root,
            previous_attributes=previous_attributes,
        )
        return result["errors"]

    async def validate_full(
        self,
        object_type_id: int,
        *,
        name: str,
        attributes: dict,
        parent_object_type_id: int | None = None,
        parent_is_root: bool = False,
        previous_attributes: dict | None = None,
    ) -> dict:
        """`errors` plus `attributes`, the values to store: computed
        attributes set from their expressions (P102-S4, ADR 0276)."""
        response = await self._client.post(
            f"/object-types/{object_type_id}/validate",
            json={
                "name": name,
                "attributes": attributes,
                "parent_object_type_id": parent_object_type_id,
                "parent_is_root": parent_is_root,
                # P108-S2: an update keeps deactivated value-list keys the
                # record already holds.
                "previous_attributes": previous_attributes,
            },
        )
        response.raise_for_status()
        result = response.json()
        result.setdefault("attributes", attributes)
        return result

    async def get(self, object_type_id: int) -> dict | None:
        """Retention (5.2, since P7-S1b): reads `default_retention_days`/
        `deletion_reason_required_override` for the object type - `None` for
        an unknown `object_type_id` instead of an error, since the caller
        has already checked existence at this point via `validate()`.
        Identical pattern to `document_service.object_type_client` (P7-S1)."""
        response = await self._client.get(f"/object-types/{object_type_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    # Aktenplan (P109-S6, ADR 0293 Decision 5).
    async def released_aktenplan_unit(self, unit_id: str) -> dict | None:
        response = await self._client.get(f"/aktenplan/released/units/{unit_id}")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def next_kennzeichen(
        self, object_type_id: int, *, attributes: dict, aktenplan_unit_id: str | None
    ) -> str | None:
        """The type's next Aktenzeichen; `None` when the type has no format.
        A `422` (no unit, attribute missing) is raised to the caller."""
        response = await self._client.post(
            f"/object-types/{object_type_id}/next-kennzeichen",
            json={"attributes": attributes, "aktenplan_unit_id": aktenplan_unit_id},
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()["kennzeichen"]

    async def check_structure(
        self,
        *,
        parent_object_type_id: int | None,
        parent_is_root: bool,
        child_kind: str,
        child_object_type_id: int | None,
        via_template: bool = False,
    ) -> dict:
        """Parent-side filing-structure check (P91-S2a, ADR 0255):
        `{"enforcement", "errors", "default_object_type_id"}`."""
        response = await self._client.post(
            "/structure/check",
            json={
                "parent_object_type_id": parent_object_type_id,
                "parent_is_root": parent_is_root,
                "child_kind": child_kind,
                "child_object_type_id": child_object_type_id,
                "via_template": via_template,
            },
        )
        response.raise_for_status()
        return response.json()

    async def list_object_types(self) -> list[dict]:
        """All types at once, for evaluating many folders locally (P91-S2b)."""
        response = await self._client.get("/object-types")
        response.raise_for_status()
        return response.json()

    async def get_structure_config(self) -> dict:
        response = await self._client.get("/structure-config")
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()
