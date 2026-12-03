"""Sensors (10.1) of the webhook delivery (P105-S33): monitoring alerts on a
paused subscription or a growing backlog with an ordinary alert rule."""

from collections.abc import Awaitable, Callable

from dms_metrics_client import GuardedGauge, SensorRegistry, SensorSpec, http_sensor_declarations

from integration_service import repository

PAUSED = SensorSpec(
    name="integration.webhooks.subscriptions_paused",
    group="health",
    cost=1,
    description="Webhook-Abonnements, die wegen wiederholter Fehler pausiert sind",
)
PENDING = SensorSpec(
    name="integration.webhooks.deliveries_pending",
    group="capacity",
    cost=1,
    description="Webhook-Zustellungen, die noch ausstehen oder wiederholt werden",
)
FAILED = SensorSpec(
    name="integration.webhooks.deliveries_failed_24h",
    group="health",
    cost=1,
    description="Webhook-Zustellungen, die in den letzten 24 Stunden endgültig fehlschlugen",
)


HANDOVER_FAILED = SensorSpec(
    name="integration.handover.transfers_failed_24h",
    group="health",
    cost=1,
    description="Übergaben an Fachverfahren, die in den letzten 24 Stunden fehlschlugen",
)


FVDATEN_FAILED = SensorSpec(
    name="integration.fvdaten.messages_failed_24h",
    group="health",
    cost=1,
    description="FVDaten-Nachrichten der letzten 24 Stunden, abgewiesen oder nicht ganz ausgeführt",
)


def sensor_declarations() -> list[dict]:
    return [
        PAUSED.as_dict(),
        PENDING.as_dict(),
        FAILED.as_dict(),
        HANDOVER_FAILED.as_dict(),
        FVDATEN_FAILED.as_dict(),
        *http_sensor_declarations(),
    ]


def build_gauges(registry: SensorRegistry) -> dict[str, GuardedGauge]:
    return {
        "paused": registry.gauge(PAUSED),
        "pending": registry.gauge(PENDING),
        "failed_24h": registry.gauge(FAILED),
        "handover_failed_24h": registry.gauge(HANDOVER_FAILED),
        "fvdaten_failed_24h": registry.gauge(FVDATEN_FAILED),
    }


def build_samplers(
    gauges: dict[str, GuardedGauge], session_factory
) -> dict[str, tuple[GuardedGauge, Callable[[], Awaitable[float]]]]:
    cache: dict[str, float] = {}

    async def refresh() -> None:
        async with session_factory() as session:
            cache.update(await repository.counts_for_sensors(session))

    def sampler(key: str) -> Callable[[], Awaitable[float]]:
        async def sample() -> float:
            # Three cheap counts; each active sensor refreshes them itself, so
            # a switched-off sensor never leaves the others stale.
            await refresh()
            return cache.get(key, 0.0)

        return sample

    return {
        spec.name: (gauges[key], sampler(key))
        for key, spec in (
            ("paused", PAUSED),
            ("pending", PENDING),
            ("failed_24h", FAILED),
            ("handover_failed_24h", HANDOVER_FAILED),
            ("fvdaten_failed_24h", FVDATEN_FAILED),
        )
    }
