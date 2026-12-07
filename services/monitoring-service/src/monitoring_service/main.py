import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
from dms_common import configure_logging
from dms_common.logging import apply_log_levels
from dms_common.otel import set_sampling_ratio, setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import Event, NatsEventBusClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from monitoring_service import (
    alert_store,
    alerting,
    components_inventory,
    log_levels,
    migrations,
    repository,
    scraper,
    vulnerabilities,
    vulnerability_deadlines,
    vulnerability_scan,
    vulnerability_store,
)
from monitoring_service.clients import AuthServiceClient, PermissionServiceClient, RegistryClient
from monitoring_service.schemas import (
    AlertPreviewOut,
    AlertRuleIn,
    AlertRuleOut,
    AlertSeriesOut,
    DeadLetterAction,
    DeadLetterDetailOut,
    DeadLetterOut,
    DowntimeWindowIn,
    DowntimeWindowOut,
    GlobalSensorConfigIn,
    LogLevelIn,
    LogLevelSettingOut,
    LogLevelsOut,
    SensorConfigOut,
    SensorOut,
    SensorOverrideIn,
    TracingConfigIn,
    TracingConfigOut,
    VulnerabilityCheckIn,
    VulnerabilityScanIn,
)
from monitoring_service.settings import Settings
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest
from prometheus_client.core import GaugeMetricFamily
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)
repository.default_tracing_ratio = settings.otel_sampling_ratio


async def publish_event(
    event_type: str, subject: str | None, payload: dict, *, actor: str | None = None
) -> None:
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


async def _is_active_superuser(x_dms_principal: str) -> bool:
    """Fails safe on an unreachable auth-service (same fix as
    `permission-service`'s own `_is_active_superuser` this session) -
    previously unguarded, an auth-service outage would 500 every caller
    instead of just losing the (optional) superuser bypass."""
    try:
        active, superuser_principal_id = await app.state.auth_client.get_active_superuser()
    except Exception:
        logger.warning(
            "superuser_status_check_failed - auth-service nicht erreichbar?", exc_info=True
        )
        return False
    return active and bool(x_dms_principal) and superuser_principal_id == x_dms_principal


async def _require_monitoring_permission(x_dms_principal: str) -> None:
    """Enforces the new domain-separated admin role
    `domain-admin-monitoring` (`admin.monitoring`, P11-S1) - the activated
    superuser (4.6) is the only exception, same gate pattern as
    license-service/plugin-orchestration-service. Concept 10.1: disabling
    security-relevant sensors is itself a security-relevant,
    audited operation."""
    if await _is_active_superuser(x_dms_principal):
        return
    allowed = bool(x_dms_principal) and await app.state.permission_client.has_permission(
        x_dms_principal, settings.monitoring_permission
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Fehlende Domain-Admin-Rolle 'Monitoring-/Sensor-Konfiguration'",
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()

    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    async with app.state.session_factory() as session:
        await repository.ensure_global_default_seeded(session)
        await repository.migrate_legacy_cost_keys(session)
        await session.commit()
        # This service hands the ratio out and doesn't poll itself (P94-S1).
        set_sampling_ratio((await repository.get_tracing_config(session)).sampling_ratio)

    app.state.auth_client = AuthServiceClient(settings.auth_service_base_url)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.registry_client = RegistryClient(settings.registry_service_base_url)
    app.state.scrape_client = httpx.AsyncClient()
    app.state.component_inventory = components_inventory.Inventory(
        settings.component_inventory_cache_seconds
    )

    # Always-active, non-configurable operational counter (P11-S1
    # decision: a self-reference - monitoring-service asking itself
    # via HTTP whether this very sensor is active - would be unnecessary
    # complexity without real benefit). Own CollectorRegistry, separate
    # from the scraped domain service metrics.
    app.state.own_registry = CollectorRegistry()
    app.state.scrape_failures_counter = Counter(
        "monitoring_scrape_failures_total",
        "Anzahl fehlgeschlagener Scrape-Versuche gegen Fach-Service-/metrics-Endpunkte",
        registry=app.state.own_registry,
    )

    event_bus = NatsEventBusClient(settings.nats_url, stream="monitoring")
    await event_bus.connect()
    app.state.event_bus = event_bus

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("monitoring-service"),
    )

    # Alerting (P88-S5, ADR 0245): one evaluator per tick across replicas.
    app.state.family_types = {}
    alert_task = asyncio.create_task(_alert_loop())
    # Central log levels (P97-S1, ADR 0267): expiry and this service's own
    # levels; it hands the configuration out and doesn't poll itself.
    await run_log_level_tick()
    log_level_task = asyncio.create_task(_log_level_loop())
    # Vulnerability scans and imports (P100-S3) run in the background; the
    # scheduler scans the inventory every `vulnerability_scan_interval_hours`.
    app.state.background_tasks = set()
    vulnerability_task = asyncio.create_task(_vulnerability_loop())

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis)

    yield

    alert_task.cancel()
    await bounded_shutdown_step("task alert_task", alert_task)
    log_level_task.cancel()
    await bounded_shutdown_step("task log_level_task", log_level_task)
    vulnerability_task.cancel()
    await bounded_shutdown_step("task vulnerability_task", vulnerability_task)
    for task in list(app.state.background_tasks):
        task.cancel()
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step("app.state.scrape_client.aclose", app.state.scrape_client.aclose())
    await bounded_shutdown_step(
        "app.state.registry_client.close", app.state.registry_client.close()
    )
    await bounded_shutdown_step("app.state.auth_client.close", app.state.auth_client.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


async def _scrape_families() -> dict:
    """Scrapes and merges every instance, exactly like `GET /metrics`."""
    instances = await app.state.registry_client.list_active_instances()
    bodies = await scraper.scrape_targets(
        app.state.scrape_client,
        instances,
        timeout_seconds=settings.scrape_timeout_seconds,
        on_failure=app.state.scrape_failures_counter.inc,
    )
    service_types = {i.instance_id: i.service_type for i in instances}
    families = {
        family.name: family for family in scraper.merge_metric_families(bodies, service_types)
    }
    dead_letters = await _dead_letter_family()
    families[dead_letters.name] = dead_letters
    for family in await _vulnerability_families():
        families[family.name] = family
    return families


async def _dead_letter_family() -> GaugeMetricFamily:
    """`eventbus_dead_letters{stream,consumer}` (P99-S1, ADR 0270): events a
    consumer gave up on after every delivery attempt, waiting in the DLQ
    stream. Read from NATS on every scrape and evaluation, like
    `monitoring_alert_level` always on and outside the sensor catalog; the
    default rule „Unzustellbare Ereignisse" warns from the first one."""
    family = GaugeMetricFamily(
        "eventbus_dead_letters",
        "Unzustellbare Ereignisse je Stream und Consumer (Dead Letters)",
        labels=["stream", "consumer"],
    )
    try:
        counts = await app.state.event_bus.dead_letter_counts()
    except Exception:  # noqa: BLE001 - a scrape must not fail on NATS
        logger.warning("dead_letter_count_failed", exc_info=True)
        return family
    for (stream, consumer), count in sorted(counts.items()):
        family.add_metric([stream, consumer], count)
    if not counts:
        # An empty DLQ is a real zero, not "no data": without a series the
        # default rule would sit at `unknown` instead of `ok`.
        family.add_metric(["-", "-"], 0)
    return family


async def _vulnerability_families() -> list[GaugeMetricFamily]:
    """`vulnerabilities_known{severity,fixable}` and
    `vulnerabilities_scan_age_hours` (P100-S3, ADR 0272) from the latest
    finished scan. Always on, outside the sensor catalog, like the dead
    letters. No scan yet = no series, so the default rules stay `unknown`
    instead of claiming "nothing known"."""
    known = GaugeMetricFamily(
        "vulnerabilities_known",
        "Bekannte Schwachstellen in den installierten Komponenten (letzte Prüfung)",
        labels=["severity", "fixable"],
    )
    age = GaugeMetricFamily(
        "vulnerabilities_scan_age_hours", "Alter der letzten vollständigen Schwachstellenprüfung"
    )
    database_age = GaugeMetricFamily(
        "vulnerabilities_database_age_days",
        "Datenstand der eingespielten Schwachstellen-Datenbank je Ökosystem (Tage)",
        labels=["ecosystem"],
    )
    # P105-S63 (ADR 0289 Decision 6): findings past their fix deadline.
    overdue = GaugeMetricFamily(
        "vulnerabilities_overdue",
        "Schwachstellen über ihrer Behebungsfrist (48 h / 7 / 30 / 90 Tage)",
        labels=["severity"],
    )
    families = [known, age, database_age, overdue]
    now = datetime.now(UTC)
    try:
        async with app.state.session_factory() as session:
            latest = await vulnerability_store.latest_scan(session, done_only=True)
            imported = await vulnerability_store.databases(session)
            deadlines = await vulnerability_deadlines.all_deadlines(
                session, settings.vulnerability_fix_deadline_hours, now
            )
    except Exception:  # noqa: BLE001 - a scrape must not fail on this
        logger.warning("vulnerability_family_failed", exc_info=True)
        return families
    for db in imported:
        as_of = db.data_as_of or db.imported_at
        database_age.add_metric([db.ecosystem], round((now - as_of).total_seconds() / 86400, 1))
    if latest is None or not latest.summary:
        return families
    by_severity = latest.summary.get("by_severity") or {}
    for level in vulnerability_scan.SEVERITIES:
        counts = by_severity.get(level) or {}
        known.add_metric([level, "true"], counts.get("fixable", 0))
        known.add_metric([level, "false"], counts.get("unfixed", 0))
    finished = latest.finished_at or latest.started_at
    age.add_metric([], round((now - finished).total_seconds() / 3600, 2))
    for level in vulnerability_scan.SEVERITIES:
        overdue.add_metric(
            [level],
            sum(1 for d in deadlines if d["status"] == "overdue" and d["severity"] == level),
        )
    return families


async def run_alert_tick(families: dict | None = None) -> alert_store.TickResult | None:
    """One evaluation (Decision 4): only the replica that gets the advisory
    lock evaluates; events are published after the commit. `families` can
    be passed in (tests); otherwise every instance is scraped like `GET
    /metrics` does."""
    now = datetime.now(UTC)
    async with app.state.session_factory() as session:
        got_lock = await session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": alert_store.ALERT_LOCK_KEY}
        )
        if not got_lock:
            return None
        if families is None:
            families = await _scrape_families()
        app.state.family_types = {name: family.type for name, family in families.items()}
        result = await alert_store.tick(session, families, now=now, timezone=settings.timezone)
        await session.commit()
    for event_type, subject, payload in result.events:
        await publish_event(event_type, subject, payload, actor="system:monitoring-alerting")
    return result


async def _alert_loop() -> None:
    while True:
        await asyncio.sleep(settings.alert_evaluation_interval_seconds)
        try:
            await run_alert_tick()
        except Exception:
            logger.exception("alert_tick_failed")


async def run_log_level_tick(now: datetime | None = None) -> list[dict]:
    """Removes expired log levels (each announced once, by the replica whose
    DELETE returned it) and applies the current ones to this process."""
    now = now or datetime.now(UTC)
    async with app.state.session_factory() as session:
        expired = await log_levels.purge_expired(session, now)
        await session.commit()
        config = log_levels.distributed(await log_levels.list_active(session, now))
    for entry in expired:
        await publish_event(
            "monitoring.log_levels.expired",
            subject=entry["scope"],
            payload=entry,
            actor="system:monitoring-log-levels",
        )
    apply_log_levels(config)
    return expired


async def _log_level_loop() -> None:
    while True:
        await asyncio.sleep(settings.log_level_refresh_seconds)
        try:
            await run_log_level_tick()
        except Exception:
            logger.exception("log_level_tick_failed")


app = FastAPI(
    title=settings.service_name, version=component_version("monitoring-service"), lifespan=lifespan
)
setup_observability(app, settings)


class _StaticMetricsCollector:
    """Passes an already fully merged list of `Metric` objects
    unchanged to `generate_latest()` - `scraper.merge_metric_families`
    delivers this list freshly per request (10.1: live scrape instead
    of a cached snapshot)."""

    def __init__(self, metrics: list) -> None:
        self._metrics = metrics

    def collect(self):
        yield from self._metrics


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@app.get("/healthz")
def healthz() -> dict:
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


@app.get("/metrics")
async def get_metrics() -> Response:
    """Scrape proxy (10.1, P11-S1): the only target that Prometheus
    actually queries. Fetches the /metrics endpoints of all currently
    active, healthy instances live and in parallel (address list comes
    from `registry-service`) and merges them into a single response."""
    instances = await app.state.registry_client.list_active_instances()
    bodies = await scraper.scrape_targets(
        app.state.scrape_client,
        instances,
        timeout_seconds=settings.scrape_timeout_seconds,
        on_failure=app.state.scrape_failures_counter.inc,
    )
    service_types = {instance.instance_id: instance.service_type for instance in instances}
    merged = scraper.merge_metric_families(bodies, service_types)

    combined_registry = CollectorRegistry()
    combined_registry.register(_StaticMetricsCollector(merged))
    level_registry = CollectorRegistry()
    level_registry.register(
        _StaticMetricsCollector(
            [
                await _alert_level_family(),
                await _dead_letter_family(),
                *await _vulnerability_families(),
            ]
        )
    )
    body = (
        generate_latest(combined_registry)
        + generate_latest(app.state.own_registry)
        + generate_latest(level_registry)
    )
    return Response(content=body, media_type=CONTENT_TYPE_LATEST)


async def _alert_level_family() -> GaugeMetricFamily:
    """`monitoring_alert_level{rule,sensor}` (P88-S7, ADR 0252): each enabled
    rule's evaluated level (-1 unknown, 0 ok, 1 warning, 2 error), so Grafana
    shows the same alarm states as the admin page without a second engine.
    Read from the database on every scrape rather than cached in memory: only
    the replica holding the advisory lock evaluates (ADR 0245 Decision 4), so
    another replica's memory would lag. Always on and outside the sensor
    catalog, like `monitoring_scrape_failures_total`."""
    family = GaugeMetricFamily(
        "monitoring_alert_level",
        "Ausgewerteter Alarmzustand je Regel (-1 unbekannt, 0 ok, 1 Warnung, 2 Fehler)",
        labels=["rule", "sensor"],
    )
    async with app.state.session_factory() as session:
        states = await alert_store.states_by_rule(session)
        rules = await alert_store.list_rules(session)
    for rule in rules:
        if not rule.enabled:
            continue
        state = states.get(rule.id)
        family.add_metric(
            [rule.name, rule.sensor], alerting.level_value(state.level if state else None)
        )
    return family


@app.get("/sensors", response_model=list[SensorOut])
async def list_sensors(session: AsyncSession = Depends(get_session)) -> list[SensorOut]:
    instances = await app.state.registry_client.list_active_instances()
    return await repository.list_sensors(session, instances)


@app.get("/sensor-config", response_model=SensorConfigOut)
async def get_sensor_config(session: AsyncSession = Depends(get_session)) -> SensorConfigOut:
    """Ungated, polled by `dms_metrics_client.SensorConfigClient` -
    pure read access to information already publicly visible via
    `GET /sensors`, no role check needed."""
    return await repository.get_sensor_config(session)


@app.get("/tracing-config", response_model=TracingConfigOut)
async def get_tracing_config(session: AsyncSession = Depends(get_session)) -> TracingConfigOut:
    """The tracing sampling ratio (P94-S1, ADR 0250) - ungated like
    `GET /sensor-config`, which carries the same value to every service."""
    config = await repository.get_tracing_config(session)
    config.tracing_enabled = bool(settings.otel_exporter_endpoint)
    return config


@app.put("/tracing-config", response_model=TracingConfigOut)
async def set_tracing_config(
    payload: TracingConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> TracingConfigOut:
    """Share of new traces that are recorded, 0..1. The services pick it up
    with their next sensor-configuration poll (15 s)."""
    await _require_monitoring_permission(x_dms_principal)
    config = await repository.set_tracing_ratio(session, payload.sampling_ratio, x_dms_principal)
    await session.commit()
    set_sampling_ratio(payload.sampling_ratio)
    await publish_event(
        "monitoring.tracing.config_changed",
        subject="tracing",
        payload={"sampling_ratio": payload.sampling_ratio, "actor": x_dms_principal},
    )
    config.tracing_enabled = bool(settings.otel_exporter_endpoint)
    return config


@app.put("/sensor-config/global", response_model=SensorConfigOut)
async def set_global_sensor_config(
    payload: GlobalSensorConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SensorConfigOut:
    await _require_monitoring_permission(x_dms_principal)
    result = await repository.set_global_default(session, payload.enabled)
    await session.commit()
    await publish_event(
        "monitoring.sensor.config_changed",
        subject="__global__",
        payload={"enabled": payload.enabled, "actor": x_dms_principal},
    )
    return result


@app.put("/sensor-config/{sensor_name}", response_model=SensorConfigOut)
async def set_sensor_override(
    sensor_name: str,
    payload: SensorOverrideIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> SensorConfigOut:
    await _require_monitoring_permission(x_dms_principal)
    try:
        keys = repository.expand_override_key(sensor_name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for key in keys:
        result = await repository.set_sensor_override(session, key, payload.enabled)
    await session.commit()
    for key in keys:
        await publish_event(
            "monitoring.sensor.config_changed",
            subject=key,
            payload={"enabled": payload.enabled, "actor": x_dms_principal},
        )
    return result


# --- Software components (P100-S1, ADR 0271) -------------------------------------


async def _inventory(refresh: bool = False) -> dict:
    async def load():
        instances = await app.state.registry_client.all_active_instances()
        return await components_inventory.collect(
            app.state.scrape_client, instances, settings.frontend_component_urls
        )

    return await app.state.component_inventory.get(load, refresh=refresh)


@app.get("/components")
async def list_components(
    refresh: bool = False, x_dms_principal: str = Header(default="")
) -> list[dict]:
    """Per service: instances, component count per ecosystem, whether the
    replicas run the same set and whether it matches the image file."""
    await _require_monitoring_permission(x_dms_principal)
    return [entry.summary() for entry in (await _inventory(refresh)).values()]


@app.get("/components/search")
async def search_components(
    q: str = Query(min_length=2, max_length=200), x_dms_principal: str = Header(default="")
) -> list[dict]:
    """Which services run a package, in which version."""
    await _require_monitoring_permission(x_dms_principal)
    return components_inventory.search(await _inventory(), q)


@app.get("/components/export")
async def export_components(
    service: str | None = None, x_dms_principal: str = Header(default="")
) -> dict:
    """CycloneDX 1.6 for the installation (every component once, with the
    services that run it) or for one service."""
    await _require_monitoring_permission(x_dms_principal)
    services = await _inventory()
    if service and service not in services:
        raise HTTPException(status_code=404, detail=f"Unbekannter Dienst {service!r}")
    return components_inventory.merged_document(services, only=service)


@app.get("/components/{service}")
async def service_components(service: str, x_dms_principal: str = Header(default="")) -> dict:
    await _require_monitoring_permission(x_dms_principal)
    entry = (await _inventory()).get(service)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"Unbekannter Dienst {service!r}")
    return {
        **entry.summary(),
        "fingerprints": entry.fingerprints,
        "image_file": entry.image_file,
        "components": [
            {
                "name": c.get("name"),
                "version": c.get("version"),
                "ecosystem": components_inventory.ecosystem(c),
                "purl": c.get("purl"),
                "own": components_inventory.is_own(c),
            }
            for c in entry.components
        ],
    }


# --- Vulnerability checks (P100-S2, ADR 0272) ------------------------------------

_VULN_ID = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9:._-]+$")


@app.get("/vulnerabilities/config")
async def vulnerability_config(x_dms_principal: str = Header(default="")) -> dict:
    """Whether ids can be looked up online, and where."""
    await _require_monitoring_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        imported = await vulnerability_store.databases(session)
        imports = await vulnerability_store.recent_imports(session)
    return {
        "online": settings.vulnerability_lookup_enabled,
        "source": settings.vulnerability_lookup_url
        if settings.vulnerability_lookup_enabled
        else None,
        "scan_online": settings.vulnerability_scan_online_enabled,
        "scan_interval_hours": settings.vulnerability_scan_interval_hours,
        "databases": [
            {
                "ecosystem": db.ecosystem,
                "source_name": db.source_name,
                "record_count": db.record_count,
                "covered_count": len(db.covered or []),
                "imported_at": db.imported_at.isoformat(),
                "imported_by": db.imported_by,
                "data_as_of": db.data_as_of.isoformat() if db.data_as_of else None,
            }
            for db in imported
        ],
        "imports": [
            {
                "id": job.id,
                "status": job.status,
                "source_name": job.source_name,
                "started_at": job.started_at.isoformat(),
                "finished_at": job.finished_at.isoformat() if job.finished_at else None,
                "ecosystems": job.ecosystems,
                "error": job.error,
            }
            for job in imports
        ],
    }


@app.post("/vulnerabilities/check")
async def check_vulnerability(
    payload: VulnerabilityCheckIn, x_dms_principal: str = Header(default="")
) -> dict:
    """Is this installation affected? Matches the record(s) against what
    actually runs. Online only the id leaves the installation."""
    await _require_monitoring_permission(x_dms_principal)
    given = [x for x in (payload.id, payload.record, payload.manual) if x]
    if len(given) != 1:
        raise HTTPException(
            status_code=422, detail="Genau eines angeben: Kennung, Datensatz oder Paket mit Bereich"
        )
    if payload.id:
        vuln_id = payload.id.strip()
        if not _VULN_ID.match(vuln_id):
            raise HTTPException(status_code=422, detail=f"Ungültige Kennung {vuln_id!r}")
        if not settings.vulnerability_lookup_enabled:
            # Offline (P100-S3): the imported OSV database answers, if any.
            async with app.state.session_factory() as session:
                imported = await vulnerability_store.databases(session)
                records = await vulnerability_store.records_by_alias(session, vuln_id.upper())
            if not imported:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "Die Online-Abfrage ist ausgeschaltet (air-gapped) und es ist keine "
                        "Schwachstellen-Datenbank eingespielt. Eine OSV-Datenbank einspielen, den "
                        "Datensatz als Datei prüfen oder das betroffene Paket mit Bereich eingeben."
                    ),
                )
            return await _check_result(
                records,
                source="database",
                query=vuln_id,
                actor=x_dms_principal,
                note=None
                if records
                else (
                    f"Kein Datensatz zu {vuln_id} in der eingespielten Datenbank: Sie enthält nur "
                    "Datensätze zu den beim Import installierten Paketen. Entweder betrifft "
                    f"{vuln_id} keines davon, oder die Datenbank ist älter als die Meldung."
                ),
            )
        try:
            async with httpx.AsyncClient(
                timeout=settings.vulnerability_lookup_timeout_seconds, trust_env=True
            ) as client:
                records = await vulnerabilities.fetch_records(
                    client, settings.vulnerability_lookup_url, vuln_id
                )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Abfrage bei {settings.vulnerability_lookup_url} fehlgeschlagen: "
                    f"{type(exc).__name__}"
                ),
            ) from exc
        if not records:
            raise HTTPException(status_code=404, detail=f"Kein Datensatz zu {vuln_id}")
        source, query = settings.vulnerability_lookup_url, vuln_id
    elif payload.record:
        records = payload.record if isinstance(payload.record, list) else [payload.record]
        if not all(isinstance(r, dict) and r.get("id") for r in records):
            raise HTTPException(status_code=422, detail="Kein OSV-Datensatz (Feld 'id' fehlt)")
        source, query = "file", ", ".join(r["id"] for r in records)
    else:
        manual = payload.manual
        records = [
            vulnerabilities.manual_record(
                manual.ecosystem,
                manual.package,
                introduced=manual.introduced,
                fixed=manual.fixed,
                last_affected=manual.last_affected,
                label=manual.label,
            )
        ]
        source, query = "manual", records[0]["id"]

    return await _check_result(records, source=source, query=query, actor=x_dms_principal)


async def _check_result(
    records: list[dict], *, source: str, query: str, actor: str, note: str | None = None
) -> dict:
    services = await _inventory()
    findings = vulnerabilities.match(records, services)
    affected = [f.__dict__ for f in findings if f.affected]
    await publish_event(
        "monitoring.vulnerability.checked",
        subject=query[:200],
        payload={
            "query": query,
            "source": source,
            "affected_count": len(affected),
            "actor": actor,
        },
        actor=actor,
    )
    return {
        "query": query,
        "source": source,
        "records": [vulnerabilities.record_summary(r) for r in records],
        "affected": affected,
        "not_affected": [f.__dict__ for f in findings if not f.affected],
        "checked_services": len(services),
        "checked_at": datetime.now(UTC).isoformat(),
        "note": note,
    }


# --- Scanning the whole inventory (P100-S3, ADR 0272) ----------------------------

_SCHEDULE_ACTOR = "system:monitoring-vulnerabilities"


def _spawn(coro) -> None:
    """Background work with a strong reference (asyncio keeps only weak ones)."""
    task = asyncio.create_task(coro)
    app.state.background_tasks.add(task)
    task.add_done_callback(app.state.background_tasks.discard)


async def _scan_source(requested: str) -> str | None:
    """`online` only with its own switch; `offline` only with an imported
    database; `auto` prefers online."""
    async with app.state.session_factory() as session:
        has_database = bool(await vulnerability_store.databases(session))
    if requested == "online":
        return "online" if settings.vulnerability_scan_online_enabled else None
    if requested == "offline":
        return "offline" if has_database else None
    if settings.vulnerability_scan_online_enabled:
        return "online"
    return "offline" if has_database else None


async def _claim_scan(source: str, trigger: str, actor: str) -> str | None:
    async with app.state.session_factory() as session:
        got_lock = await session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"),
            {"key": vulnerability_store.SCAN_LOCK_KEY},
        )
        if not got_lock:
            return None
        row = await vulnerability_store.claim_scan(
            session, source=source, trigger=trigger, actor=actor
        )
        scan_id = row.id if row else None
        await session.commit()
    return scan_id


async def run_vulnerability_scan(scan_id: str, source: str, trigger: str, actor: str) -> None:
    """One scan: inventory, records (online batch or imported database),
    matching, the stored result and an event. Online only package names and
    versions leave the installation."""
    try:
        services = await _inventory(refresh=True)
        if source == "online":
            async with httpx.AsyncClient(
                timeout=settings.vulnerability_lookup_timeout_seconds, trust_env=True
            ) as client:
                ids = await vulnerability_scan.query_batch(
                    client,
                    settings.vulnerability_lookup_url,
                    vulnerability_scan.batch_queries(services),
                )
                records = await vulnerability_scan.fetch_many(
                    client,
                    settings.vulnerability_lookup_url,
                    ids,
                    settings.vulnerability_scan_concurrency,
                )
            covered = None
        else:
            async with app.state.session_factory() as session:
                records, covered = await vulnerability_store.records_for(
                    session, vulnerability_scan.wanted_packages(services)
                )
        # Grouping and matching hundreds of records is CPU work.
        entries = await asyncio.to_thread(vulnerability_scan.report, records, services)
        missing = vulnerability_scan.uncovered(services, covered)
        async with app.state.session_factory() as session:
            await vulnerability_store.finish_scan(
                session,
                scan_id,
                entries=entries,
                missing=missing,
                checked_services=len(services),
            )
            # The findings' history: the clock of each fix deadline (P105-S63).
            await vulnerability_deadlines.record(session, entries)
            await vulnerability_store.prune_scans(session, settings.vulnerability_scan_keep)
            await session.commit()
        summary = vulnerability_scan.summarise(entries)
        await publish_event(
            "monitoring.vulnerability.scanned",
            subject=scan_id,
            payload={
                "scan_id": scan_id,
                "source": source,
                "trigger": trigger,
                "vulnerabilities": summary["vulnerabilities"],
                "fixable": summary["fixable"],
                "critical": sum(summary["by_severity"]["critical"].values()),
                "uncovered": len(missing),
                "actor": actor,
            },
            actor=actor,
        )
    except Exception as exc:  # noqa: BLE001 - the result row must say what happened
        logger.exception("vulnerability_scan_failed")
        detail = f"{type(exc).__name__}: {exc}"[:500]
        if isinstance(exc, httpx.HTTPError):
            detail = f"Abfrage bei {settings.vulnerability_lookup_url} fehlgeschlagen: {detail}"
        async with app.state.session_factory() as session:
            await vulnerability_store.finish_scan(session, scan_id, error=detail)
            await session.commit()


async def run_vulnerability_schedule_tick(now: datetime | None = None) -> str | None:
    """Starts a scan when the last one is older than the interval and a source
    is available. Returns the scan id it ran, if any."""
    if settings.vulnerability_scan_interval_hours <= 0:
        return None
    now = now or datetime.now(UTC)
    async with app.state.session_factory() as session:
        latest = await vulnerability_store.latest_scan(session)
    interval = timedelta(hours=settings.vulnerability_scan_interval_hours)
    if latest is not None and latest.started_at > now - interval:
        return None
    source = await _scan_source("auto")
    if source is None:
        return None
    scan_id = await _claim_scan(source, "schedule", _SCHEDULE_ACTOR)
    if scan_id:
        await run_vulnerability_scan(scan_id, source, "schedule", _SCHEDULE_ACTOR)
    return scan_id


async def _vulnerability_loop() -> None:
    while True:
        await asyncio.sleep(settings.vulnerability_scan_check_seconds)
        try:
            await run_vulnerability_schedule_tick()
        except Exception:
            logger.exception("vulnerability_schedule_failed")


def _scan_out(row, *, full: bool) -> dict:
    out = {
        "id": row.id,
        "status": row.status,
        "source": row.source,
        "trigger": row.trigger,
        "actor": row.actor,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "error": row.error,
        "summary": row.summary,
        "checked_services": row.checked_services,
    }
    if full:
        out["vulnerabilities"] = row.vulnerabilities or []
        out["uncovered"] = row.uncovered or []
    return out


async def _with_deadlines(out: dict) -> dict:
    """A full scan with each entry's fix deadline (P105-S63)."""
    async with app.state.session_factory() as session:
        deadlines = await vulnerability_deadlines.all_deadlines(
            session, settings.vulnerability_fix_deadline_hours
        )
    out["vulnerabilities"] = vulnerability_deadlines.annotate(
        out.get("vulnerabilities") or [], deadlines
    )
    out["deadline_hours"] = settings.vulnerability_fix_deadline_hours
    out["overdue"] = sum(1 for d in deadlines if d["status"] == "overdue")
    return out


@app.post("/vulnerabilities/scan", status_code=202)
async def start_vulnerability_scan(
    payload: VulnerabilityScanIn, x_dms_principal: str = Header(default="")
) -> dict:
    """Starts a scan of the whole inventory in the background."""
    await _require_monitoring_permission(x_dms_principal)
    source = await _scan_source(payload.source)
    if source is None:
        raise HTTPException(
            status_code=409,
            detail={
                "online": "Die Online-Prüfung aller Komponenten ist ausgeschaltet "
                "(DMS_VULNERABILITY_SCAN_ONLINE_ENABLED).",
                "offline": "Es ist keine Schwachstellen-Datenbank eingespielt.",
                "auto": "Keine Quelle: Online-Prüfung ausgeschaltet und keine Datenbank "
                "eingespielt.",
            }[payload.source],
        )
    scan_id = await _claim_scan(source, "manual", x_dms_principal)
    if scan_id is None:
        raise HTTPException(status_code=409, detail="Es läuft bereits eine Prüfung.")
    _spawn(run_vulnerability_scan(scan_id, source, "manual", x_dms_principal))
    return {"id": scan_id, "source": source, "status": "running"}


@app.get("/vulnerabilities/scans")
async def list_vulnerability_scans(
    limit: int = Query(10, ge=1, le=50), x_dms_principal: str = Header(default="")
) -> list[dict]:
    await _require_monitoring_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        rows = await vulnerability_store.recent_scans(session, limit)
    return [_scan_out(row, full=False) for row in rows]


@app.get("/vulnerabilities/scans/latest")
async def latest_vulnerability_scan(x_dms_principal: str = Header(default="")) -> dict:
    """The latest finished scan with its findings (404 before the first)."""
    await _require_monitoring_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        row = await vulnerability_store.latest_scan(session, done_only=True)
    if row is None:
        raise HTTPException(status_code=404, detail="Noch keine abgeschlossene Prüfung")
    return await _with_deadlines(_scan_out(row, full=True))


@app.get("/vulnerabilities/scans/{scan_id}")
async def get_vulnerability_scan(scan_id: str, x_dms_principal: str = Header(default="")) -> dict:
    await _require_monitoring_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        row = await vulnerability_store.get_scan(session, scan_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Unbekannte Prüfung")
    return await _with_deadlines(_scan_out(row, full=True))


@app.get("/vulnerabilities/findings")
async def vulnerability_findings(
    status: str = Query("open", pattern="^(open|overdue|no_fix|resolved|all)$"),
    x_dms_principal: str = Header(default=""),
) -> dict:
    """Every flaw seen across scans with its fix deadline (P105-S63, ADR 0289
    Decision 6): `open` = not yet resolved (running or without a fix),
    `overdue`, `no_fix`, `resolved`, `all`. Overdue first, then by due date."""
    await _require_monitoring_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        deadlines = await vulnerability_deadlines.all_deadlines(
            session, settings.vulnerability_fix_deadline_hours
        )
    if status == "open":
        chosen = [d for d in deadlines if d["status"] != "resolved"]
    elif status == "all":
        chosen = deadlines
    else:
        chosen = [d for d in deadlines if d["status"] == status]
    order = {"overdue": 0, "open": 1, "no_fix": 2, "resolved": 3}
    chosen.sort(key=lambda d: (order[d["status"]], d["due_at"] or "9999", d["finding_id"]))
    counts = {k: sum(1 for d in deadlines if d["status"] == k) for k in order}
    return {"deadline_hours": settings.vulnerability_fix_deadline_hours, "counts": counts,
            "findings": chosen}  # fmt: skip


# Offline database: OSV's per-ecosystem dumps, kept only for what is installed.


@app.get("/vulnerabilities/database/wanted")
async def wanted_vulnerability_packages(x_dms_principal: str = Header(default="")) -> dict:
    """OSV ecosystem -> installed package names: what an import keeps. The CLI
    filters a dump with it before uploading (the npm dump is over 200 MB)."""
    await _require_monitoring_permission(x_dms_principal)
    wanted = vulnerability_scan.wanted_packages(await _inventory())
    return {eco: sorted(names) for eco, names in sorted(wanted.items())}


async def run_vulnerability_import(
    job_id: str, data: bytes, kind: str, source_name: str, actor: str
) -> None:
    try:
        wanted = vulnerability_scan.wanted_packages(await _inventory(refresh=True))

        def parse():
            if kind == "zip":
                return vulnerability_store.filter_dump(
                    vulnerability_scan.iter_zip_records(data), wanted
                )
            body = json.loads(data)
            if isinstance(body, list):
                body = {"records": body}
            records = [r for r in body.get("records") or [] if isinstance(r, dict) and r.get("id")]
            declared = body.get("ecosystems") or []
            if isinstance(declared, dict):
                declared = {str(k): int(v) for k, v in declared.items()}
            return vulnerability_store.filter_dump(records, wanted, declared=declared)

        kept, ecosystems = await asyncio.to_thread(parse)
        if not ecosystems:
            raise ValueError(
                "Die Datei enthält keine Datensätze für die Ökosysteme dieser Installation "
                f"({', '.join(sorted(wanted)) or 'keine'})."
            )
        async with app.state.session_factory() as session:
            counts = await vulnerability_store.replace_databases(
                session, kept, ecosystems, wanted, source_name=source_name, actor=actor
            )
            await vulnerability_store.finish_import(session, job_id, ecosystems=counts)
            await session.commit()
        await publish_event(
            "monitoring.vulnerability.database_imported",
            subject=source_name[:200],
            payload={"source_name": source_name, "ecosystems": counts, "actor": actor},
            actor=actor,
        )
    except Exception as exc:  # noqa: BLE001 - the job row must say what happened
        logger.warning("vulnerability_import_failed", exc_info=True)
        async with app.state.session_factory() as session:
            await vulnerability_store.finish_import(
                session, job_id, error=f"{type(exc).__name__}: {exc}"[:500]
            )
            await session.commit()


@app.post("/vulnerabilities/database", status_code=202)
async def import_vulnerability_database(
    request: Request,
    source_name: str = Query(..., min_length=1, max_length=512),
    x_dms_principal: str = Header(default=""),
) -> dict:
    """An OSV dump (`all.zip`) or a JSON list of records (`{"records": [...],
    "ecosystems": [...]}`, what the CLI uploads after filtering). Replaces the
    database of every ecosystem the file covers; runs in the background."""
    await _require_monitoring_permission(x_dms_principal)
    data = await request.body()
    if len(data) > settings.vulnerability_import_max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=(
                f"Größer als {settings.vulnerability_import_max_mb} MB - große Dumps (npm) mit "
                "`dms vulnerabilities database import` einspielen, die CLI filtert vorher."
            ),
        )
    kind = "zip" if data[:4] == b"PK\x03\x04" else "json"
    if kind == "json" and data.lstrip()[:1] not in (b"{", b"["):
        raise HTTPException(status_code=422, detail="Weder ZIP (OSV-Dump) noch JSON")
    async with app.state.session_factory() as session:
        job = await vulnerability_store.start_import(session, source_name, x_dms_principal)
        job_id = job.id
        await session.commit()
    _spawn(run_vulnerability_import(job_id, data, kind, source_name, x_dms_principal))
    return {"id": job_id, "status": "running"}


@app.delete("/vulnerabilities/database/{ecosystem}", status_code=204)
async def delete_vulnerability_database(
    ecosystem: str, x_dms_principal: str = Header(default="")
) -> Response:
    await _require_monitoring_permission(x_dms_principal)
    async with app.state.session_factory() as session:
        found = await vulnerability_store.delete_database(session, ecosystem)
        await session.commit()
    if not found:
        raise HTTPException(status_code=404, detail=f"Keine Datenbank für {ecosystem}")
    await publish_event(
        "monitoring.vulnerability.database_deleted",
        subject=ecosystem,
        payload={"ecosystem": ecosystem, "actor": x_dms_principal},
        actor=x_dms_principal,
    )
    return Response(status_code=204)


# --- Dead letters (P99-S2, ADR 0270) ---------------------------------------------

_PAYLOAD_LIMIT = 64 * 1024


@app.get("/dead-letters", response_model=list[DeadLetterOut])
async def list_dead_letters(
    limit: int = Query(default=200, ge=1, le=1000), x_dms_principal: str = Header(default="")
) -> list[DeadLetterOut]:
    """Events consumers gave up on, newest first. Gated: the payloads can
    hold personal data, and even the list tells what failed where."""
    await _require_monitoring_permission(x_dms_principal)
    return [
        DeadLetterOut(**letter) for letter in await app.state.event_bus.list_dead_letters(limit)
    ]


@app.get("/dead-letters/{seq}", response_model=DeadLetterDetailOut)
async def get_dead_letter(
    seq: int, x_dms_principal: str = Header(default="")
) -> DeadLetterDetailOut:
    await _require_monitoring_permission(x_dms_principal)
    found = await app.state.event_bus.get_dead_letter(seq)
    if found is None:
        raise HTTPException(status_code=404, detail=f"Kein Dead Letter {seq}")
    letter, payload = found
    return DeadLetterDetailOut(
        **letter,
        payload=payload[:_PAYLOAD_LIMIT].decode("utf-8", errors="replace"),
        payload_truncated=len(payload) > _PAYLOAD_LIMIT,
    )


@app.post("/dead-letters/{seq}/replay", response_model=DeadLetterOut, status_code=202)
async def replay_dead_letter(
    seq: int, payload: DeadLetterAction, x_dms_principal: str = Header(default="")
) -> DeadLetterOut:
    """Hands the event to exactly the consumer that gave up on it. If it
    fails again it returns as a new dead letter."""
    await _require_monitoring_permission(x_dms_principal)
    letter = await app.state.event_bus.replay_dead_letter(seq)
    if letter is None:
        raise HTTPException(status_code=404, detail=f"Kein Dead Letter {seq}")
    await publish_event(
        "monitoring.dead_letter.replayed",
        subject=f"{letter['stream']}/{letter['consumer']}",
        payload={**_audit_fields(letter), "reason": payload.reason, "actor": x_dms_principal},
        actor=x_dms_principal,
    )
    return DeadLetterOut(**letter)


@app.delete("/dead-letters/{seq}", response_model=DeadLetterOut)
async def discard_dead_letter(
    seq: int,
    reason: str = Query(min_length=3, max_length=500),
    x_dms_principal: str = Header(default=""),
) -> DeadLetterOut:
    """Drops the event for good - with a reason, audited. The original
    event stays findable in the audit trail by subject and sequence."""
    await _require_monitoring_permission(x_dms_principal)
    letter = await app.state.event_bus.discard_dead_letter(seq)
    if letter is None:
        raise HTTPException(status_code=404, detail=f"Kein Dead Letter {seq}")
    await publish_event(
        "monitoring.dead_letter.discarded",
        subject=f"{letter['stream']}/{letter['consumer']}",
        payload={**_audit_fields(letter), "reason": reason, "actor": x_dms_principal},
        actor=x_dms_principal,
    )
    return DeadLetterOut(**letter)


def _audit_fields(letter: dict) -> dict:
    return {
        key: letter[key]
        for key in ("seq", "stream", "consumer", "subject", "stream_seq", "deliveries", "error")
    }


# --- Central log levels (P97-S1, ADR 0267) ---------------------------------------


def _setting_out(row) -> LogLevelSettingOut:
    scope = log_levels.Scope.parse(row.scope)
    return LogLevelSettingOut(
        scope=row.scope,
        service=scope.service,
        logger=scope.logger,
        level=row.level,
        expires_at=row.expires_at,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


async def _logger_catalog() -> dict[str, list[str]] | None:
    try:
        return await app.state.registry_client.service_loggers()
    except Exception:
        logger.warning("logger_catalog_unavailable", exc_info=True)
        return None


async def _log_levels_view(session: AsyncSession) -> LogLevelsOut:
    rows = await log_levels.list_active(session, datetime.now(UTC))
    config = log_levels.distributed(rows)
    catalog = await _logger_catalog() or {}
    services = sorted(
        set(catalog)
        | set(config["services"])
        | {e["service"] for e in config["loggers"] if e["service"] != log_levels.ALL_SERVICES}
    )
    effective = log_levels.effective(config, services)
    try:
        instances = log_levels.compare_instances(
            await app.state.registry_client.instance_log_levels(), effective
        )
    except Exception:  # noqa: BLE001 - the view works without the registry
        logger.warning("instance_log_levels_unavailable", exc_info=True)
        instances = []
    return LogLevelsOut(
        settings=[_setting_out(row) for row in rows],
        effective=effective,
        instances=instances,
        catalog=catalog,
        labels=log_levels.labels_for(catalog),
        debug_default_minutes=settings.log_level_debug_default_minutes,
        debug_max_minutes=settings.log_level_debug_max_minutes,
    )


@app.get("/log-levels", response_model=LogLevelsOut)
async def get_log_levels(session: AsyncSession = Depends(get_session)) -> LogLevelsOut:
    """Settings, what applies per service, and the logger catalog. Ungated
    like `GET /sensor-config`, which carries the same settings."""
    return await _log_levels_view(session)


async def _require_known_service(scope: log_levels.Scope) -> None:
    """A typo in a service name would silently match nothing. Checked
    against the registered services; skipped if the registry can't answer."""
    if not scope.service or scope.service == log_levels.ALL_SERVICES:
        return
    catalog = await _logger_catalog()
    if catalog and scope.service not in catalog:
        raise HTTPException(
            status_code=422,
            detail=f"Unbekannter Dienst {scope.service!r} - registriert: {', '.join(catalog)}",
        )


async def _after_log_level_change(session: AsyncSession) -> None:
    # This service applies its own levels right away; the others follow with
    # their next poll (15 s), every replica on its own.
    apply_log_levels(
        log_levels.distributed(await log_levels.list_active(session, datetime.now(UTC)))
    )


@app.put("/log-levels", response_model=LogLevelsOut)
async def set_log_level(
    payload: LogLevelIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> LogLevelsOut:
    """Sets a level for everything, one service, or one logger. DEBUG always
    expires (default `log_level_debug_default_minutes`, at most
    `log_level_debug_max_minutes`)."""
    await _require_monitoring_permission(x_dms_principal)
    now = datetime.now(UTC)
    try:
        scope = log_levels.make_scope(payload.service, payload.logger)
        level = log_levels.normalize_level(payload.level)
        expires_at = log_levels.resolve_expiry(
            level,
            now=now,
            expires_in_minutes=payload.expires_in_minutes,
            expires_at=payload.expires_at,
            debug_default_minutes=settings.log_level_debug_default_minutes,
            debug_max_minutes=settings.log_level_debug_max_minutes,
        )
    except log_levels.LogLevelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await _require_known_service(scope)
    row, previous = await log_levels.set_level(
        session, scope, level, actor=x_dms_principal, expires_at=expires_at, now=now
    )
    await session.commit()
    await publish_event(
        "monitoring.log_levels.changed",
        subject=scope.key,
        payload={
            "scope": scope.key,
            "level": level,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "previous": previous,
            "actor": x_dms_principal,
        },
        actor=x_dms_principal,
    )
    await _after_log_level_change(session)
    return await _log_levels_view(session)


@app.delete("/log-levels", response_model=LogLevelsOut)
async def reset_log_level(
    service: str | None = None,
    logger_name: str | None = Query(default=None, alias="logger"),
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> LogLevelsOut:
    """Removes one setting; the scope falls back to the next broader one
    (in the end the service's own DMS_LOG_LEVEL)."""
    await _require_monitoring_permission(x_dms_principal)
    try:
        scope = log_levels.make_scope(service, logger_name)
    except log_levels.LogLevelError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    previous = await log_levels.remove(session, scope)
    if previous is None:
        raise HTTPException(status_code=404, detail=f"Keine Einstellung für {scope.key!r}")
    await session.commit()
    await publish_event(
        "monitoring.log_levels.changed",
        subject=scope.key,
        payload={"scope": scope.key, "level": None, "previous": previous, "actor": x_dms_principal},
        actor=x_dms_principal,
    )
    await _after_log_level_change(session)
    return await _log_levels_view(session)


# --- Alerting (P88-S5, ADR 0245) -------------------------------------------------


def _rule_out(rule, state) -> AlertRuleOut:
    fields = {key: getattr(rule, key) for key in AlertRuleIn.model_fields}
    out = AlertRuleOut(**fields, id=rule.id, updated_at=rule.updated_at, updated_by=rule.updated_by)
    if state is not None:
        out.level = state.level
        out.value = state.value
        out.since = state.since
        out.evaluated_at = state.evaluated_at
        out.notified_level = state.notified_level
        out.suppressed = state.suppressed
    return out


def _window_out(window) -> DowntimeWindowOut:
    fields = {key: getattr(window, key) for key in DowntimeWindowIn.model_fields}
    return DowntimeWindowOut(
        **fields,
        id=window.id,
        updated_at=window.updated_at,
        updated_by=window.updated_by,
        active=alerting.window_active(
            enabled=window.enabled,
            starts_at=window.starts_at,
            ends_at=window.ends_at,
            weekdays=window.weekdays,
            daily_start=window.daily_start,
            daily_end=window.daily_end,
            now=datetime.now(UTC),
            timezone=settings.timezone,
        ),
    )


@app.get("/alert-rules", response_model=list[AlertRuleOut])
async def list_alert_rules(session: AsyncSession = Depends(get_session)) -> list[AlertRuleOut]:
    """Every rule with its evaluated state. Ungated, like `GET /sensors`."""
    states = await alert_store.states_by_rule(session)
    return [_rule_out(rule, states.get(rule.id)) for rule in await alert_store.list_rules(session)]


@app.post("/alert-rules/preview", response_model=AlertPreviewOut)
async def preview_alert_rule(payload: AlertRuleIn) -> AlertPreviewOut:
    """Evaluates a draft rule against a fresh scrape (P88-S6), persisting
    nothing - the rule editor's current value and the series the filter
    matches. Ungated like `GET /metrics`, which serves the same values. A
    rate has no value on a single scrape; the editor says so."""
    families = await _scrape_families()
    series = alerting.matching_series(
        families, payload.sensor, payload.aggregation, payload.label_filter
    )
    reason = None
    value = None
    level = "unknown"
    if not series:
        reason = "no_samples"
    elif payload.aggregation == alerting.RATE_AGGREGATION:
        reason = "rate_needs_history"
    else:
        value = alerting.measure(
            [v for _, v in series],
            payload.aggregation,
            last_total=None,
            last_at=None,
            now=datetime.now(UTC),
        ).value
        thresholds = alerting.Thresholds(
            payload.min_error, payload.min_warning, payload.max_warning, payload.max_error
        )
        # Level as if the repeat counts were already met - "would alarm".
        level = alerting.next_level(
            value,
            thresholds,
            warning_repeat=1,
            error_repeat=1,
            warning_streak=0,
            error_streak=0,
        ).level
    return AlertPreviewOut(
        value=value,
        level=level,
        series=[AlertSeriesOut(labels=labels, value=v) for labels, v in series[:50]],
        reason=reason,
    )


@app.get("/alert-rules/prometheus")
async def export_alert_rules(session: AsyncSession = Depends(get_session)) -> Response:
    """The rules as a Prometheus rule file, for installations that run
    Alertmanager anyway (Decision 1) - an export, not a second engine."""
    body = alert_store.prometheus_rules(
        await alert_store.list_rules(session),
        app.state.family_types,
        settings.alert_evaluation_interval_seconds,
    )
    return Response(content=body, media_type="application/yaml")


async def _save_rule(payload: AlertRuleIn, principal: str, session, rule_id: str | None):
    await _require_monitoring_permission(principal)
    try:
        rule = await alert_store.save_rule(
            session, payload.model_dump(), actor=principal, now=datetime.now(UTC), rule_id=rule_id
        )
    except alert_store.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "monitoring.alert_rule.created" if rule_id is None else "monitoring.alert_rule.updated",
        rule.id,
        {"name": rule.name, "sensor": rule.sensor, "enabled": rule.enabled},
        actor=principal,
    )
    states = await alert_store.states_by_rule(session)
    return _rule_out(rule, states.get(rule.id))


@app.post("/alert-rules", response_model=AlertRuleOut, status_code=201)
async def create_alert_rule(
    payload: AlertRuleIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> AlertRuleOut:
    return await _save_rule(payload, x_dms_principal, session, None)


@app.put("/alert-rules/{rule_id}", response_model=AlertRuleOut)
async def update_alert_rule(
    rule_id: str,
    payload: AlertRuleIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> AlertRuleOut:
    """A changed definition restarts the streaks and the rate; the notified
    level is kept, so an ongoing alarm isn't mailed again."""
    return await _save_rule(payload, x_dms_principal, session, rule_id)


@app.delete("/alert-rules/{rule_id}", status_code=204)
async def delete_alert_rule(
    rule_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_monitoring_permission(x_dms_principal)
    try:
        await alert_store.delete_rule(session, rule_id)
    except alert_store.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event("monitoring.alert_rule.deleted", rule_id, {}, actor=x_dms_principal)


@app.get("/downtime-windows", response_model=list[DowntimeWindowOut])
async def list_downtime_windows(
    session: AsyncSession = Depends(get_session),
) -> list[DowntimeWindowOut]:
    return [_window_out(w) for w in await alert_store.list_windows(session)]


async def _save_window(payload: DowntimeWindowIn, principal: str, session, window_id: str | None):
    await _require_monitoring_permission(principal)
    try:
        window = await alert_store.save_window(
            session,
            payload.model_dump(),
            actor=principal,
            now=datetime.now(UTC),
            window_id=window_id,
        )
    except alert_store.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    await publish_event(
        "monitoring.downtime_window.saved", window.id, {"name": window.name}, actor=principal
    )
    return _window_out(window)


@app.post("/downtime-windows", response_model=DowntimeWindowOut, status_code=201)
async def create_downtime_window(
    payload: DowntimeWindowIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DowntimeWindowOut:
    return await _save_window(payload, x_dms_principal, session, None)


@app.put("/downtime-windows/{window_id}", response_model=DowntimeWindowOut)
async def update_downtime_window(
    window_id: str,
    payload: DowntimeWindowIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> DowntimeWindowOut:
    return await _save_window(payload, x_dms_principal, session, window_id)


@app.delete("/downtime-windows/{window_id}", status_code=204)
async def delete_downtime_window(
    window_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_monitoring_permission(x_dms_principal)
    try:
        await alert_store.delete_window(session, window_id)
    except alert_store.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event("monitoring.downtime_window.deleted", window_id, {}, actor=x_dms_principal)
