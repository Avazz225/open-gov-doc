from datetime import datetime

import httpx
from dms_common import SERVICE_PRINCIPALS, acting_headers

_SERVICE_PRINCIPAL = "query-service"


def _on_behalf_headers(initiated_by: str) -> dict[str, str]:
    """This service as principal, acting for ``initiated_by`` - unless the
    initiator is a service or a ``system:*`` job itself, which then simply is
    the service (ADR 0240)."""
    if not initiated_by or initiated_by in SERVICE_PRINCIPALS or initiated_by.startswith("system:"):
        return acting_headers(_SERVICE_PRINCIPAL)
    return acting_headers(_SERVICE_PRINCIPAL, on_behalf_of=initiated_by)


class AuditClient:
    """Duenner HTTP-Client gegen audit-service - nutzt die in P7-S2 gebaute
    Filter-API (`actor`/`subject`/`event_type`/`since`/`until`). audit-service
    ist bereits die autoritative Quelle (5.4b-Praezedenzfall, siehe
    reporting-service), query-service haelt kein eigenes Read-Modell."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def list_events(
        self,
        *,
        principal_id: str,
        actor: str | None = None,
        subject: str | None = None,
        event_type: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 100,
    ) -> list[dict]:
        params: dict[str, str | int] = {"limit": limit}
        if actor is not None:
            params["actor"] = actor
        if subject is not None:
            params["subject"] = subject
        if event_type is not None:
            params["event_type"] = event_type
        if since is not None:
            params["since"] = since.isoformat()
        if until is not None:
            params["until"] = until.isoformat()
        # P101-S3a (ADR 0274): as this service itself, on behalf of the caller.
        # `audit.read` left "everyone" (any user could read the whole trail
        # past this service's row filter); audit-service trusts this service,
        # whose own `admin.query_console` gate already ran in `main.py`.
        response = await self._client.get(
            "/events",
            params=params,
            headers=acting_headers("query-service", on_behalf_of=principal_id),
        )
        response.raise_for_status()
        return response.json()

    async def coverage(
        self,
        *,
        principal_id: str,
        actor: str | None = None,
        subject: str | None = None,
        event_type: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> dict | None:
        """Which archived months the same query can't see (P101-S3b, ADR
        0274). Fail-open: without it the result just carries no notice."""
        params = {
            key: value.isoformat() if isinstance(value, datetime) else value
            for key, value in (
                ("actor", actor),
                ("subject", subject),
                ("event_type", event_type),
                ("since", since),
                ("until", until),
            )
            if value is not None
        }
        try:
            response = await self._client.get(
                "/events/coverage",
                params=params,
                headers=acting_headers("query-service", on_behalf_of=principal_id),
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return None
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class DocumentClient:
    """Duenner HTTP-Client gegen document-service - wird ausschliesslich zur
    Aufloesung `document_id` -> `folder_id` gebraucht (siehe filtering.py):
    Dokumente sind selbst keine Permission-Resources, nur Ordner sind
    `ResourceNode`s (gleiche Begruendung wie in search-service)."""

    # Post-Roadmap Phase 38 Session 4: document-service's primary endpoints
    # now require a non-empty `X-DMS-Principal` header - asserts a fixed
    # service identity (background/internal caller, no real end-user
    # context available; covered by "everyone"'s grants, same reasoning as
    # `archival_service.clients.DocumentClient`), same identity string
    # `ObjectTypeClient` below already uses for object-type-service.
    _SYSTEM_PRINCIPAL_ID = "query-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=10.0,
            headers={"X-DMS-Principal": self._SYSTEM_PRINCIPAL_ID},
        )

    async def get_document(self, document_id: str) -> dict | None:
        response = await self._client.get(f"/documents/{document_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        response.raise_for_status()
        return response.json()

    async def update_document(self, document_id: str, *, attributes: dict) -> dict:
        """`PATCH /documents/{id}` ersetzt `attributes` vollstaendig, wenn
        angegeben (kein Partial-Merge) - Aufrufer muss das vollstaendige,
        bereits modifizierte Dict mitgeben (siehe manipulation.py)."""
        response = await self._client.patch(
            f"/documents/{document_id}", json={"attributes": attributes}
        )
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class ObjectTypeClient:
    """HTTP-Client gegen object-type-service - fuer die kritische
    Manipulations-Aktion `object_type.update` (6.1, "Objekttyp-/Constraint-
    Definitionen", seit P8-S2).

    Post-Roadmap Phase 38 Session 3: `PUT /object-types/{id}` now requires
    `admin.object_config` - asserts a fixed service identity (same pattern
    already established by `config_service.clients.WorkflowServiceClient`/
    the new `ObjectTypeServiceClient` there), since `execute`/`dry_run` in
    `manipulation.py` have no per-request human principal threaded through
    the generic `ManipulationAction` interface (mandatory four-eyes already
    authorizes the actual human via the approval flow, not this HTTP call)."""

    _CONFIG_ADMIN_PRINCIPAL_ID = "query-service"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=10.0,
            headers={"X-DMS-Principal": self._CONFIG_ADMIN_PRINCIPAL_ID},
        )

    async def get_object_type(self, object_type_id: int) -> dict | None:
        response = await self._client.get(f"/object-types/{object_type_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        response.raise_for_status()
        return response.json()

    async def update_object_type(self, object_type_id: int, payload: dict) -> dict:
        """`PUT /object-types/{id}` verlangt den vollstaendigen `ObjectTypeUpdate`-
        Body (kein Partial-Update) - Aufrufer baut `payload` aus dem aktuellen
        Zustand + der einen geaenderten Eigenschaft (siehe manipulation.py)."""
        response = await self._client.put(f"/object-types/{object_type_id}", json=payload)
        response.raise_for_status()
        return response.json()

    async def close(self) -> None:
        await self._client.aclose()


class PermissionServiceClient:
    """HTTP-Client gegen den Permission Service - `POST /check/batch`
    vereinigt RBAC-Rechte UND Bereichssperren (4.7) bereits in einer Antwort
    (1:1 Wiederverwendung des search-service-Musters), sowie
    `GET /effective-permissions/{principal}/root` fuer das Domain-Admin-Gate
    der Konsole selbst (1:1 Muster aus workflow-service). Seit P8-S2
    zusaetzlich die Vier-Augen-Client-Methoden (1:1 Kopie aus
    `document-service/approval_client.py`, ADR 0022) sowie das direkte
    Ansprechen der Rollenzuweisungs-API fuer die kritische Aktion
    `permission.role_assignment.delete`."""

    ROOT_RESOURCE_ID = "root"

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=30.0)

    async def has_permission(self, principal_id: str, permission: str) -> bool:
        response = await self._client.get(
            f"/effective-permissions/{principal_id}/{self.ROOT_RESOURCE_ID}"
        )
        response.raise_for_status()
        return permission in response.json()["permissions"]

    async def check_batch(
        self,
        *,
        principal_id: str,
        permission: str,
        access_type: str = "read",
        resource_ids: list[str],
    ) -> dict[str, bool]:
        if not resource_ids:
            return {}
        response = await self._client.post(
            "/check/batch",
            json={
                "principal_id": principal_id,
                "permission": permission,
                "access_type": access_type,
                "resource_ids": resource_ids,
            },
        )
        response.raise_for_status()
        return response.json()["results"]

    async def requires_approval(self, action_type: str) -> bool:
        response = await self._client.get(f"/approval-config/{action_type}")
        response.raise_for_status()
        return response.json()["requires_approval"]

    async def create_approval_request(
        self, *, action_type: str, initiated_by: str, payload: dict
    ) -> dict:
        response = await self._client.post(
            "/approval-requests",
            json={"action_type": action_type, "payload": payload},
            # P85-S2 (ADR 0240): the initiator is the acting identity - this
            # service, acting on behalf of the user who triggered the action.
            headers=_on_behalf_headers(initiated_by),
        )
        response.raise_for_status()
        return response.json()

    async def get_role_assignment(self, role_assignment_id: int) -> dict | None:
        """Kein Einzel-GET auf permission-service vorhanden - filtert die
        Liste client-seitig (nur fuer die Dry-Run-Vorschau gebraucht, kein
        Performance-kritischer Pfad)."""
        response = await self._client.get("/role-assignments")
        response.raise_for_status()
        for assignment in response.json():
            if assignment["id"] == role_assignment_id:
                return assignment
        return None

    async def get_role(self, role_id: int) -> dict | None:
        response = await self._client.get("/roles")
        response.raise_for_status()
        for role in response.json():
            if role["id"] == role_id:
                return role
        return None

    async def delete_role_assignment(self, role_assignment_id: int) -> None:
        response = await self._client.delete(f"/role-assignments/{role_assignment_id}")
        response.raise_for_status()

    async def close(self) -> None:
        await self._client.aclose()


class AuthServiceClient:
    """HTTP-Client gegen auth-service - `GET /superuser/status` ist der
    einzige Weg, "ist der aktuelle Aufrufer der aktivierte Superuser" zu
    pruefen (4.6, kein Header-Shortcut), 1:1 Muster aus permission-service."""

    def __init__(self, base_url: str) -> None:
        self._client = httpx.AsyncClient(base_url=base_url, timeout=10.0)

    async def get_active_superuser(self) -> tuple[bool, str | None]:
        response = await self._client.get("/superuser/status")
        response.raise_for_status()
        body = response.json()
        return body["active"], body.get("principal_id")

    async def close(self) -> None:
        await self._client.aclose()
