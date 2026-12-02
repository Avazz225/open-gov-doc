import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from dms_common import configure_logging
from dms_common.api_contract import PUBLIC
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_db_base import build_engine, make_session_factory
from dms_eventbus_client import NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    refreshed_metrics_payload,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from search_service import metrics, repository
from search_service.consumer import (
    start_consuming_documents,
    start_consuming_folder_references,
    start_consuming_text_updates,
)
from search_service.document_client import DocumentServiceClient
from search_service.folder_client import FolderServiceClient
from search_service.models import Base
from search_service.object_type_client import ObjectTypeServiceClient
from search_service.ocr_client import OcrServiceClient
from search_service.query_language import QuerySyntaxError
from search_service.rendering_client import RenderingServiceClient
from search_service.repository import AttrFilter
from search_service.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

_SNIPPET_LENGTH = 200


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS search"))
        await conn.run_sync(Base.metadata.create_all)
        # Work-tray browsing (Post-Roadmap Phase 35 Session 4, ADR 0146) -
        # same ad-hoc migration pattern as every other service in this
        # project (`create_all` only creates brand-new tables/columns for a
        # fresh database, not columns added to an already-existing table).
        await conn.execute(
            text(
                "ALTER TABLE search.search_document "
                "ADD COLUMN IF NOT EXISTS registered_at TIMESTAMPTZ"
            )
        )
        # Records quarantine (Post-Roadmap Phase 36 Session 2, ADR 0116) -
        # same ad-hoc migration pattern.
        await conn.execute(
            text(
                "ALTER TABLE search.search_document "
                "ADD COLUMN IF NOT EXISTS records_quarantine_active BOOLEAN "
                "DEFAULT FALSE NOT NULL"
            )
        )
        # Provenance filters (P105-S6, ADR 0283) - same ad-hoc migration.
        for column in ("source_system VARCHAR(128)", "original_date TIMESTAMPTZ"):
            await conn.execute(
                text(f"ALTER TABLE search.search_document ADD COLUMN IF NOT EXISTS {column}")
            )
        # Fuzzy search (concept 3.7a, P14-S7, see ADR 0044) - pg_trgm is a
        # standard contrib module, available in the postgres:16-alpine image
        # without any further build step (already verified in ADR 0012).
        # Dedicated trigram indexes in addition to the existing GIN index on
        # `search_vector` - `word_similarity()` would not use them otherwise.
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_search_document_title_trgm "
                "ON search.search_document USING gin (title gin_trgm_ops)"
            )
        )
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_search_document_full_text_trgm "
                "ON search.search_document USING gin (full_text gin_trgm_ops)"
            )
        )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    app.state.document_client = DocumentServiceClient(settings.document_service_base_url)
    app.state.folder_client = FolderServiceClient(settings.folder_service_base_url)
    app.state.object_type_client = ObjectTypeServiceClient(settings.object_type_service_base_url)
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)
    app.state.ocr_client = OcrServiceClient(settings.ocr_service_base_url)
    app.state.rendering_client = RenderingServiceClient(settings.rendering_service_base_url)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    # Pure consumer (no own stream, no publisher) - Search Service does not
    # publish any events, same role as audit-service.
    event_bus = NatsEventBusClient(settings.nats_url, ensure_stream=False)
    await event_bus.connect()
    app.state.event_bus = event_bus

    client_kwargs = {
        "session_factory": app.state.session_factory,
        "document_client": app.state.document_client,
        "folder_client": app.state.folder_client,
        "ocr_client": app.state.ocr_client,
        "rendering_client": app.state.rendering_client,
    }
    await start_consuming_documents(event_bus, settings.document_subjects, **client_kwargs)
    await start_consuming_text_updates(
        event_bus, settings.ocr_subjects + settings.rendering_subjects, **client_kwargs
    )
    await start_consuming_folder_references(
        event_bus,
        settings.folder_subjects,
        session_factory=app.state.session_factory,
        folder_client=app.state.folder_client,
    )

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("search-service"),
        sensors=sensor_registry.declarations(),
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step(
        "app.state.document_client.close", app.state.document_client.close()
    )
    await bounded_shutdown_step("app.state.folder_client.close", app.state.folder_client.close())
    await bounded_shutdown_step(
        "app.state.object_type_client.close", app.state.object_type_client.close()
    )
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("app.state.ocr_client.close", app.state.ocr_client.close())
    await bounded_shutdown_step(
        "app.state.rendering_client.close", app.state.rendering_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("search-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)
metrics.build_sensors(sensor_registry, app)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
async def get_metrics() -> Response:
    body, content_type = await refreshed_metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


def _snippet(full_text: str) -> str:
    text_value = " ".join(full_text.split())
    if len(text_value) <= _SNIPPET_LENGTH:
        return text_value
    return text_value[:_SNIPPET_LENGTH].rsplit(" ", 1)[0] + "…"


async def _parse_attr_filters(
    request: Request, object_type_id: int | None, object_type_client: ObjectTypeServiceClient
) -> list[AttrFilter]:
    attr_params = [(k, v) for k, v in request.query_params.items() if k.startswith("attr.")]
    if not attr_params:
        return []
    if object_type_id is None:
        raise HTTPException(status_code=400, detail="Attributfilter erfordern object_type_id")
    object_type = await object_type_client.get(object_type_id)
    if object_type is None:
        raise HTTPException(status_code=400, detail=f"object_type_id {object_type_id!r} unbekannt")
    attr_types = {attr["name"]: attr.get("type", "string") for attr in object_type["attributes"]}

    filters: list[AttrFilter] = []
    for key, value in attr_params:
        rest = key.removeprefix("attr.")
        if rest.endswith(".gte"):
            name, op = rest.removesuffix(".gte"), "gte"
        elif rest.endswith(".lte"):
            name, op = rest.removesuffix(".lte"), "lte"
        else:
            name, op = rest, "eq"
        attr_type = attr_types.get(name, "string")
        filters.append(AttrFilter(name=name, op=op, value=value, attr_type=attr_type))
    return filters


@app.get("/search", openapi_extra=PUBLIC)
async def search(
    request: Request,
    q: str | None = None,
    folder_id: str | None = None,
    object_type_id: int | None = None,
    created_by: str | None = None,
    created_after: datetime | None = None,
    created_before: datetime | None = None,
    registered: bool | None = None,
    # P105-S6: imported records by legacy system and original date.
    source_system: str | None = None,
    original_after: datetime | None = None,
    original_before: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
    sort: Literal["relevance", "created_at", "updated_at"] = "relevance",
    session: AsyncSession = Depends(get_session),
) -> dict:
    principal_id = request.headers.get("x-dms-principal")
    if not principal_id:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    limit = min(limit, 100)
    attr_filters = await _parse_attr_filters(request, object_type_id, app.state.object_type_client)

    internal_limit = min(
        (limit + offset) * settings.search_result_overfetch_factor,
        settings.search_result_hard_limit,
    )
    try:
        rows = await metrics.timed_query(
            repository.search(
                session,
                query=q,
                folder_id=folder_id,
                object_type_id=object_type_id,
                created_by=created_by,
                created_after=created_after,
                created_before=created_before,
                attr_filters=attr_filters,
                limit=internal_limit,
                offset=0,
                sort=sort,
                registered=registered,
                source_system=source_system,
                original_after=original_after,
                original_before=original_before,
            )
        )
    except QuerySyntaxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Post-Roadmap Phase 39 Session 4 (ADR 0154): checked against each
    # document's own `resource_id` (`document_id`) directly - documents are
    # real `ResourceNode`s now, previously only their containing folder was,
    # so this checked `doc.folder_id or "root"` as a proxy.
    resource_ids = {doc.document_id for doc, _rank in rows}
    allowed = await app.state.permission_client.check_batch(
        principal_id=principal_id,
        permission="document.read",
        access_type="read",
        resource_ids=list(resource_ids),
    )
    readable = [(doc, rank) for doc, rank in rows if allowed.get(doc.document_id, False)]
    page = readable[offset : offset + limit]

    # Computed from `readable` (Phase 61 Session 3, ADR 0188) - previously
    # a separate, unfiltered query leaking facet information across the
    # same permission boundary `readable` above already enforces for the
    # main results. See `repository.facet_counts_from_readable`'s own
    # docstring for the accepted overfetch-cap tradeoff.
    facets = repository.facet_counts_from_readable(readable)

    return {
        "results": [
            {
                "id": doc.document_id,
                "title": doc.title,
                "folder_id": doc.folder_id,
                "folder_name": doc.folder_name,
                "object_type_id": doc.object_type_id,
                "attributes": doc.attributes,
                "current_version_number": doc.current_version_number,
                "deleted_at": None,
                "registered_at": doc.registered_at,
                "source_system": doc.source_system,
                "original_date": doc.original_date,
                "created_by": doc.created_by,
                "created_at": doc.created_at,
                "updated_at": doc.updated_at,
                "rank": float(rank) if rank is not None else 0.0,
                "snippet": _snippet(doc.full_text),
            }
            for doc, rank in page
        ],
        "total_returned": len(page),
        "facet_counts": facets,
    }


@app.get("/search/facets", openapi_extra=PUBLIC)
async def search_facets() -> dict:
    object_types = await app.state.object_type_client.list()
    return {
        "object_types": [
            {"id": ot["id"], "name": ot["name"], "attributes": ot["attributes"]}
            for ot in object_types
            if ot["applies_to"] == "document"
        ]
    }


@app.get("/folder-references")
async def folder_references(
    request: Request,
    folder_id: str | None = None,
    document_id: str | None = None,
    limit: int = 20,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Installation-wide hand-folder browse/reverse-lookup (ADR 0118/0146) -
    same permission-filtering shape as `/search` above (overfetch, batch-
    check, THEN paginate), but against `folder.read` on each result's own
    `folder_id` (never `"root"` - a hand-folder reference always has one,
    unlike a document's `folder_id`)."""
    principal_id = request.headers.get("x-dms-principal")
    if not principal_id:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")

    limit = min(limit, 100)
    internal_limit = min(
        (limit + offset) * settings.search_result_overfetch_factor,
        settings.search_result_hard_limit,
    )
    rows = await repository.list_folder_references(
        session, folder_id=folder_id, document_id=document_id, limit=internal_limit, offset=0
    )

    resource_ids = {ref.folder_id for ref, _title in rows}
    allowed = await app.state.permission_client.check_batch(
        principal_id=principal_id,
        permission="folder.read",
        access_type="read",
        resource_ids=list(resource_ids),
    )
    readable = [(ref, title) for ref, title in rows if allowed.get(ref.folder_id, False)]
    page = readable[offset : offset + limit]

    return {
        "results": [
            {
                "folder_id": ref.folder_id,
                "folder_name": ref.folder_name,
                "document_id": ref.document_id,
                "document_title": title,
                "added_by": ref.added_by,
                "added_at": ref.added_at,
            }
            for ref, title in page
        ],
        "total_returned": len(page),
    }
