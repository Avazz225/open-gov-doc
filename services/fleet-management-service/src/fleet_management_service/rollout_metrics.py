"""Rollout progress as Prometheus metrics (P106-S4, ADR 0290 Decision 5).

fleet-management runs once per platform and has no sensor client of its own;
`GET /metrics` renders these on every scrape straight from its tables, so
there is nothing to keep in step:

- `fleet_rollouts{status}`: rollouts per status;
- `fleet_rollout_installations{rollout_id, status}`: per open rollout, its
  installations per status (pending, completed or one of the five error
  decisions - `retry_later` is also where a schema that hasn't converged
  holds a run);
- `fleet_rollout_progress_ratio{rollout_id}`: completed installations of an
  open rollout, 0 to 1.

Rollout ids only - names, installations and errors stay in the API.
"""

from __future__ import annotations

from collections import Counter

from prometheus_client import CollectorRegistry, Gauge, generate_latest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fleet_management_service.models import InstallationRun, Rollout

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


async def render(session: AsyncSession) -> bytes:
    registry = CollectorRegistry()
    rollouts = Gauge("fleet_rollouts", "Rollouts per status", ["status"], registry=registry)
    runs = Gauge(
        "fleet_rollout_installations",
        "Installations of an open rollout per status",
        ["rollout_id", "status"],
        registry=registry,
    )
    progress = Gauge(
        "fleet_rollout_progress_ratio",
        "Completed installations of an open rollout (0-1)",
        ["rollout_id"],
        registry=registry,
    )
    all_rollouts = list((await session.execute(select(Rollout.id, Rollout.status))).all())
    for status, count in Counter(r.status for r in all_rollouts).items():
        rollouts.labels(status=status).set(count)
    open_ids = {r.id for r in all_rollouts if r.status != "completed"}
    if open_ids:
        rows = (
            await session.execute(
                select(InstallationRun.rollout_id, InstallationRun.status).where(
                    InstallationRun.rollout_id.in_(open_ids)
                )
            )
        ).all()
        per_rollout: dict[str, Counter] = {}
        for row in rows:
            per_rollout.setdefault(row.rollout_id, Counter())[row.status] += 1
        for rollout_id, counts in per_rollout.items():
            for status, count in counts.items():
                runs.labels(rollout_id=rollout_id, status=status).set(count)
            progress.labels(rollout_id=rollout_id).set(
                counts.get("completed", 0) / sum(counts.values())
            )
    return generate_latest(registry)
