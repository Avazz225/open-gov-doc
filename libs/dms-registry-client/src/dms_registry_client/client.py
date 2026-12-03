import asyncio
import contextlib
import logging
import socket
import uuid
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)
# httpx logs every request at INFO; quiet by default. Since P97-S1 (ADR 0267)
# this is only the default: monitoring-service's log-level settings can raise
# or lower it per service at runtime.
logging.getLogger("httpx").setLevel(logging.WARNING)

# Third-party loggers worth offering in the logger catalog (P97-S1); the
# service's own package and the dms_* libraries are always included.
_CATALOG_THIRD_PARTY = (
    "sqlalchemy",
    "sqlalchemy.engine",
    "sqlalchemy.pool",
    "httpx",
    "httpcore",
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "nats",
    "opentelemetry",
)
_CATALOG_LIMIT = 1000


def _heartbeat_body() -> dict:
    """The log levels this process runs with (P101-S4), if dms-common is
    there (every service has it; this library doesn't depend on it)."""
    try:
        from dms_common.logging import applied_log_levels
    except ImportError:
        return {}
    try:
        return {"log_levels": applied_log_levels()}
    except Exception:  # noqa: BLE001 - a heartbeat must never fail on this
        return {}


def collect_logger_names(service_type: str) -> list[str]:
    """The logger catalog of this process (P97-S1, ADR 0267): every logger
    created so far under the service's own package (`workflow-service` ->
    `workflow_service.*`) or a `dms_*` library, plus a few third-party
    loggers that matter for diagnosis. Modules log via `getLogger(__name__)`,
    so these names are the "areas" a log level can be set for."""
    own = service_type.replace("-", "_")
    names = {
        name
        for name, entry in logging.Logger.manager.loggerDict.items()
        if isinstance(entry, logging.Logger)
        and (
            name == own
            or name.startswith(f"{own}.")
            or name.startswith("dms_")
            or name in _CATALOG_THIRD_PARTY
        )
    }
    return sorted(names)[:_CATALOG_LIMIT]


class RegistryRegistration:
    """Self-registration of a service with the Registry (3.2a, since P4-S1):
    registers on startup, sends periodic heartbeats, and cleanly deregisters
    on shutdown.

    Discovery is an added benefit (the basis for gateway routing, 3.5), not a
    hard dependency for the registering service itself - errors reaching the
    Registry are logged but not re-raised.
    """

    def __init__(
        self,
        *,
        registry_base_url: str,
        service_type: str,
        version: str,
        address: str,
        health_endpoint: str = "/healthz",
        capabilities: list[str] | None = None,
        sensors: list[dict] | None = None,
        heartbeat_interval_seconds: float = 10.0,
        instance_id: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._instance_id = instance_id or f"{service_type}-{uuid.uuid4().hex[:8]}"
        self._payload = {
            "instance_id": self._instance_id,
            "service_type": service_type,
            "version": version,
            "capabilities": capabilities or [],
            # Sensor catalog (10.1, P11-S1): which sensors this instance
            # offers - `monitoring-service` reads this via the already
            # existing `GET /instances` query against the Registry, no
            # second discovery channel.
            "sensors": sensors or [],
            "health_endpoint": health_endpoint,
            "address": address,
        }
        self._heartbeat_interval = heartbeat_interval_seconds
        # Fixed system-identity header (Phase 59 Session 4, ADR 0181) - the
        # SAME literal `service_type` this instance registers itself as,
        # sent as a default header once here so it automatically covers
        # register/heartbeat/deregister for every one of this project's
        # self-registering services, with no per-service change needed.
        # registry-service checks it equals `payload.service_type`/the
        # target instance's own `service_type` - unspoofable by a real
        # gateway-routed caller, same convention as every other fixed-
        # identity gate in this project.
        self._client = client or httpx.AsyncClient(
            base_url=registry_base_url.rstrip("/"),
            timeout=5.0,
            headers={"X-DMS-Principal": service_type},
        )
        self._task: asyncio.Task | None = None

    @property
    def instance_id(self) -> str:
        return self._instance_id

    async def start(self) -> None:
        # Collected at start, not in __init__: by now the service's modules
        # are imported and their loggers exist.
        self._payload["loggers"] = collect_logger_names(self._payload["service_type"])
        try:
            await self._client.post("/instances", json=self._payload)
        except httpx.HTTPError:
            logger.warning("registry_registration_failed", extra={"instance_id": self._instance_id})
        self._task = asyncio.create_task(self._heartbeat_loop())

    async def _heartbeat_loop(self) -> None:
        # Self-healing: if the heartbeat fails with 404 (instance unknown -
        # e.g. because the very first registration ran before the Registry
        # was reachable at container startup), it re-registers fully
        # (upsert) instead of heartbeating forever against an instance that
        # never existed.
        while True:
            await asyncio.sleep(self._heartbeat_interval)
            try:
                response = await self._client.post(
                    f"/instances/{self._instance_id}/heartbeat", json=_heartbeat_body()
                )
                if response.status_code == 404:
                    await self._client.post("/instances", json=self._payload)
            except httpx.HTTPError:
                logger.warning(
                    "registry_heartbeat_failed", extra={"instance_id": self._instance_id}
                )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        try:
            await self._client.delete(f"/instances/{self._instance_id}")
        except httpx.HTTPError:
            logger.warning(
                "registry_deregistration_failed", extra={"instance_id": self._instance_id}
            )
        await self._client.aclose()


def resolve_self_address(self_address: str, toward: str | None = None) -> str:
    """`{ip}` in the address becomes this instance's own IP (P95-S2b): with
    several replicas behind one service name, each must register where it
    itself is reachable - otherwise monitoring scrapes (and the gateway
    routes to) whichever replica the shared name resolves to, and every
    replica's sensors look like one instance's.

    `toward` (P105-S42, ADR 0288): the registry's URL. A container on two
    networks (a tenant installation's service also on the platform network)
    has two IPs, and the hostname may resolve to the one the rest of the
    installation can't reach. The IP this instance uses to reach the registry
    is on the installation's own network, so that one is taken."""
    if "{ip}" not in self_address:
        return self_address
    ip = _source_ip_toward(toward) or socket.gethostbyname(socket.gethostname())
    return self_address.replace("{ip}", ip)


def _source_ip_toward(url: str | None) -> str | None:
    """The local address the route to `url`'s host leaves from. A UDP
    `connect` only selects the route; no packet is sent."""
    if not url:
        return None
    parts = urlsplit(url)
    if not parts.hostname:
        return None
    try:
        target = socket.gethostbyname(parts.hostname)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((target, parts.port or 80))
            return probe.getsockname()[0]
    except OSError:
        return None


async def maybe_start_registration(
    *,
    registry_service_base_url: str | None,
    self_address: str | None,
    service_type: str,
    version: str,
    health_endpoint: str = "/healthz",
    capabilities: list[str] | None = None,
    sensors: list[dict] | None = None,
    heartbeat_interval_seconds: float = 10.0,
) -> RegistryRegistration | None:
    """Builds and starts a `RegistryRegistration`, provided both the
    Registry URL and the service's own reachable address are configured
    (see `BaseServiceSettings.registry_service_base_url`/`self_address`).
    Otherwise `None` - the service runs unchanged, without discovery.
    """
    if not registry_service_base_url or not self_address:
        return None
    registration = RegistryRegistration(
        registry_base_url=registry_service_base_url,
        service_type=service_type,
        version=version,
        address=resolve_self_address(self_address, toward=registry_service_base_url),
        health_endpoint=health_endpoint,
        capabilities=capabilities,
        sensors=sensors,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
    )
    await registration.start()
    return registration
