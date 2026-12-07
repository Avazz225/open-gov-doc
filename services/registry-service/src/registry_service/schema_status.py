"""The installation's schema state, collected for fleet-management's rollouts
(P106-S4, ADR 0290 Decision 5).

Every service with its own schema reports its migration state in `/healthz`
(ADR 0260): the last applied step, the steps still pending and the contract
steps waiting for a later upgrade. The registry knows every active
instance's address, so it asks each one and sums the answers up per service
type. A type has **converged** when every active instance answered, all of
them on the same last step and none with a pending step - after an upgrade,
the moment old and new pods no longer disagree. Contract steps still waiting
don't hold a rollout up: they run in a later upgrade by design.

Instance addresses stay inside the installation: the summary carries types,
step ids and counts only, like `GET /replicas/summary`.
"""

from __future__ import annotations

import asyncio

import httpx

from registry_service.schemas import InstanceOut

HEALTHZ_TIMEOUT_SECONDS = 3.0


async def _schema_of(client: httpx.AsyncClient, instance: InstanceOut) -> dict | None | Exception:
    """The instance's `schema` block, `None` for a service without its own
    schema, or the error when it didn't answer."""
    path = (instance.health_endpoint or "/healthz").lstrip("/")
    try:
        response = await client.get(
            f"{instance.address.rstrip('/')}/{path}", timeout=HEALTHZ_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        return response.json().get("schema")
    except (httpx.HTTPError, ValueError) as exc:
        return exc


async def collect(instances: list[InstanceOut], client: httpx.AsyncClient) -> dict:
    active = [i for i in instances if i.healthy and (i.status or "active") == "active"]
    answers = await asyncio.gather(*(_schema_of(client, i) for i in active))
    by_type: dict[str, dict] = {}
    for instance, answer in zip(active, answers, strict=True):
        row = by_type.setdefault(
            instance.service_type,
            {
                "service_type": instance.service_type,
                "instances": 0,
                "unreachable": 0,
                "has_schema": False,
                "last_steps": set(),
                "pending": set(),
                "pending_contract": set(),
            },
        )
        row["instances"] += 1
        if isinstance(answer, Exception):
            row["unreachable"] += 1
            continue
        if answer is None:
            continue
        row["has_schema"] = True
        row["last_steps"].add(answer.get("last_step") or "")
        row["pending"].update(answer.get("pending") or [])
        row["pending_contract"].update(answer.get("pending_contract") or [])
    services = []
    for row in sorted(by_type.values(), key=lambda r: r["service_type"]):
        converged = row["unreachable"] == 0 and (
            not row["has_schema"] or (len(row["last_steps"]) == 1 and not row["pending"])
        )
        services.append(
            {
                **row,
                "last_steps": sorted(row["last_steps"]),
                "pending": sorted(row["pending"]),
                "pending_contract": sorted(row["pending_contract"]),
                "converged": converged,
            }
        )
    not_converged = [s["service_type"] for s in services if not s["converged"]]
    return {
        "converged": not not_converged,
        "not_converged": not_converged,
        "pending_contract": sorted({s["service_type"] for s in services if s["pending_contract"]}),
        "services": services,
    }
