import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from dms_common import configure_logging
from dms_common.api_contract import BETA, PUBLIC
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
from dms_constraint_engine import (
    ROOT_PARENT_TYPE,
    ExpressionError,
    check_definitions,
    compute,
    computed_names,
)
from dms_constraint_engine import validate as run_validation
from dms_db_base import build_engine, make_session_factory
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    http_sensor_declarations,
    metrics_payload,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from object_type_service import repository
from object_type_service.layout import generate_smart_layout
from object_type_service.models import Base, ObjectType
from object_type_service.schemas import (
    AllowedChildrenOut,
    ComputeRequest,
    ComputeResult,
    ExpressionCheckRequest,
    ExpressionCheckResult,
    KennzeichenConfigIn,
    KennzeichenConfigOut,
    KennzeichenOut,
    LayoutIn,
    LayoutOut,
    LayoutPurpose,
    NextKennzeichenRequest,
    ObjectTypeCreate,
    ObjectTypeOut,
    ObjectTypeUpdate,
    StructureCheckRequest,
    StructureCheckResult,
    StructureConfigIn,
    StructureConfigOut,
    ValidateRequest,
    ValidateResult,
)
from object_type_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    async with engine.begin() as conn:
        await conn.execute(text("CREATE SCHEMA IF NOT EXISTS object_type"))
        await conn.run_sync(Base.metadata.create_all)
        # Ad-hoc schema extension (no Alembic at this early phase, see
        # CONTRIBUTING.md): `create_all` creates missing TABLES, but doesn't
        # alter existing ones - both columns were only added in P5b-S1 (2.2a).
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS allowed_parent_types JSON"
            )
        )
        await conn.execute(
            text("ALTER TABLE object_type.object_type ADD COLUMN IF NOT EXISTS icon VARCHAR(64)")
        )
        # Reference number generator columns (P5e-S1) - `object_type_sequence`
        # is a new table and is already created by `create_all`.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS kennzeichen_format VARCHAR(256)"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS kennzeichen_display_override BOOLEAN"
            )
        )
        # Minimum signature level (3.10, P6-S7) - same ad-hoc migration pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS required_signature_level VARCHAR(8)"
            )
        )
        # Retention (5.2, P7-S1) - same ad-hoc migration pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS default_retention_days INTEGER"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS deletion_reason_required_override BOOLEAN"
            )
        )
        # Records disposal (5.6, P7-S3) - same ad-hoc migration pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS default_archive_after_days INTEGER"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS archive_encryption_enabled BOOLEAN NOT NULL DEFAULT false"
            )
        )
        # Classified-documents classification (2.5, P15-S1, multi-level since
        # P17-S2) - same ad-hoc migration pattern. `is_classified` (the
        # purely binary predecessor field up to P17-S1) is deliberately no
        # longer created here - an already-running installation keeps the
        # old column unused in the DB (no data loss, no destructive
        # migration), and a fresh stack never creates it in the first place.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS classification_level VARCHAR(32)"
            )
        )
        # Status-transition rules (4.5/7.1, Phase 45 Session 4) - same
        # ad-hoc migration pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS status_transitions JSON DEFAULT '[]'::json NOT NULL"
            )
        )
        # Embedded-metadata mapping (P90-S5, ADR 0258), same pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS metadata_mappings JSON DEFAULT '[]'::json NOT NULL"
            )
        )
        # E-invoices (P103-S2, ADR 0280), same pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS einvoice_default BOOLEAN DEFAULT false NOT NULL"
            )
        )
        # Evidence-preserving storage (P104-S2, ADR 0279), same pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS preservation VARCHAR(16) DEFAULT 'off' NOT NULL"
            )
        )
        # Aussonderung (P105-S14, ADR 0285), same pattern.
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS aussonderung_exempt BOOLEAN DEFAULT false NOT NULL"
            )
        )
        await conn.execute(
            text(
                "ALTER TABLE object_type.object_type "
                "ADD COLUMN IF NOT EXISTS aussonderung_proposal VARCHAR(1)"
            )
        )
        # Enforced filing structure, parent side (P91-S2a, ADR 0255).
        for column in (
            "allowed_child_folder_types JSON",
            "allowed_document_types JSON",
            "default_child_folder_type VARCHAR(128)",
            "default_document_type VARCHAR(128)",
            "children_from_template_only BOOLEAN NOT NULL DEFAULT false",
        ):
            await conn.execute(
                text(f"ALTER TABLE object_type.object_type ADD COLUMN IF NOT EXISTS {column}")
            )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("object-type-service"),
        sensors=http_sensor_declarations(),
    )

    startup_end = time.time()
    millis = round((startup_end - startup_start) * 1000, 3)
    logger.info("Startup completed in %s ms.", millis, exc_info=True)

    yield

    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("object-type-service"), lifespan=lifespan
)
setup_observability(app, settings)

# Sensor concept (10.1, full rollout): must run at module level, right
# after `app` is constructed - see bootstrap_http_sensors's docstring
# for why this can't move into `lifespan` (FastAPI forbids adding
# middleware once the app has started).
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with app.state.session_factory() as session:
        yield session


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": settings.service_name}


@app.get("/metrics")
def get_metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


async def _require_object_config_permission(x_dms_principal: str) -> None:
    """RBAC (Post-Roadmap Phase 38 Session 3) - creating/editing/deleting an
    object type, its layouts, and the installation-wide `kennzeichen-
    config` previously had NO permission check at all in this service.
    Reuses the EXISTING capability `admin.object_config` (role "domain-
    admin-config", "Objekttyp-/Workflow-Konfiguration") rather than
    introducing a new one - this capability has governed BPMN process/DMN
    definitions in `workflow-service` since P6-S6, and its own seeded role
    description already names "object type" configuration explicitly; it
    was simply never actually wired up here. `POST .../validate` and `POST
    .../next-kennzeichen` deliberately remain ungated - both are called
    during regular document/folder creation by any authenticated user, not
    administrative actions. `GET` endpoints (list/get object type, get
    kennzeichen-config, get layout) also remain ungated - broad read access
    is needed for creation forms/the layout designer to render at all."""
    if not x_dms_principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(x_dms_principal, "admin.object_config"):
        raise HTTPException(
            status_code=403,
            detail="Fehlende Domain-Admin-Rolle 'Objekttyp-/Workflow-Konfiguration'",
        )


@app.post("/object-types", response_model=ObjectTypeOut, status_code=status.HTTP_201_CREATED)
async def create_object_type(
    payload: ObjectTypeCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ObjectTypeOut:
    await _require_object_config_permission(x_dms_principal)
    try:
        object_type = await repository.create_object_type(session, payload)
    except repository.DuplicateNameError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except repository.InvalidFieldError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return object_type


@app.get("/object-types", openapi_extra=PUBLIC, response_model=list[ObjectTypeOut])
async def list_object_types(
    applies_to: str | None = None,
    is_classified: bool | None = None,
    einvoice_default: bool | None = None,
    preservation: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> list[ObjectTypeOut]:
    """`preservation` (P104-S2): comma-separated modes, e.g.
    `on_registration,on_close` for archival-service."""
    return await repository.list_object_types(
        session,
        applies_to=applies_to,
        is_classified=is_classified,
        einvoice_default=einvoice_default,
        preservation=[m for m in preservation.split(",") if m] if preservation else None,
    )


@app.get("/object-types/{object_type_id}", openapi_extra=PUBLIC, response_model=ObjectTypeOut)
async def get_object_type(
    object_type_id: int, session: AsyncSession = Depends(get_session)
) -> ObjectTypeOut:
    try:
        return await repository.get_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/object-types/{object_type_id}", response_model=ObjectTypeOut)
async def update_object_type(
    object_type_id: int,
    payload: ObjectTypeUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ObjectTypeOut:
    await _require_object_config_permission(x_dms_principal)
    try:
        object_type = await repository.update_object_type(session, object_type_id, payload)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InvalidFieldError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return object_type


@app.delete("/object-types/{object_type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_object_type(
    object_type_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_object_config_permission(x_dms_principal)
    try:
        await repository.delete_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()


@app.post(
    "/object-types/{object_type_id}/validate", openapi_extra=BETA, response_model=ValidateResult
)
async def validate_against_object_type(
    object_type_id: int, payload: ValidateRequest, session: AsyncSession = Depends(get_session)
) -> ValidateResult:
    try:
        object_type: ObjectType = await repository.get_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    # Resolution of placement information (2.2a): the caller only knows the
    # object_type_id of the parent folder (or that it is the root) - the name
    # is resolved here so that Object-Type Service remains the single source
    # for object type names (no extra roundtrip needed by the caller).
    if payload.parent_is_root:
        parent_type_name = ROOT_PARENT_TYPE
    elif payload.parent_object_type_id is not None:
        parent_object_type = await session.get(ObjectType, payload.parent_object_type_id)
        parent_type_name = parent_object_type.name if parent_object_type is not None else None
    else:
        parent_type_name = None

    schema = {
        "attributes": object_type.attributes,
        "namingConstraints": object_type.naming_constraints,
        "conditions": object_type.conditions,
        "allowedParentTypes": object_type.allowed_parent_types,
        "statusTransitions": object_type.status_transitions,
    }
    # Computed attributes first (P102-S4, ADR 0276): what a client sent for
    # them is replaced, and the computed values are checked like any other.
    attributes = compute(object_type.attributes, payload.attributes)
    errors = run_validation(
        schema,
        name=payload.name,
        attributes=attributes,
        parent_type_name=parent_type_name,
        from_status=payload.from_status,
        to_status=payload.to_status,
    )
    return ValidateResult(
        valid=not errors,
        errors=errors,
        attributes=attributes,
        computed=computed_names(object_type.attributes),
    )


@app.post("/object-types/{object_type_id}/compute", response_model=ComputeResult)
async def compute_attributes(
    object_type_id: int, payload: ComputeRequest, session: AsyncSession = Depends(get_session)
) -> ComputeResult:
    """Live preview for forms (P102-S4): the computed attributes for the
    values entered so far. Stores nothing; saving computes again."""
    try:
        object_type: ObjectType = await repository.get_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ComputeResult(
        attributes=compute(object_type.attributes, payload.attributes),
        computed=computed_names(object_type.attributes),
    )


@app.post("/expressions/check", response_model=ExpressionCheckResult)
async def check_expression(payload: ExpressionCheckRequest) -> ExpressionCheckResult:
    """The object-type editor's „Prüfen" (P102-S4): checks one expression
    against the attribute list being edited, as saving would, and evaluates
    it with the sample values. Reads and stores nothing."""
    target = payload.name or "__ausdruck__"
    definitions = [d for d in payload.attributes if d.get("name") != target]
    definitions.append({"name": target, "type": payload.type, "computed": payload.expression})
    try:
        check_definitions(definitions)
    except ExpressionError as exc:
        return ExpressionCheckResult(ok=False, error=str(exc).replace(f"Attribut {target!r}: ", ""))
    values = payload.values or _sample_values(definitions)
    value = compute(definitions, values).get(target)
    return ExpressionCheckResult(ok=True, value=value, values=values)


# Sample values per attribute type for the editor's check (P102-S4).
_SAMPLES = {"string": "Beispiel", "reference": "Beispiel", "integer": 100, "decimal": 100}


def _sample_values(definitions: list[dict]) -> dict:
    today = datetime.now(UTC).date().isoformat()
    values: dict = {}
    for definition in definitions:
        if definition.get("computed") is not None or not definition.get("name"):
            continue
        kind = definition.get("type", "string")
        if kind == "date":
            values[definition["name"]] = today
        elif kind == "boolean":
            values[definition["name"]] = True
        elif kind in _SAMPLES:
            values[definition["name"]] = _SAMPLES[kind]
    return values


@app.post(
    "/object-types/{object_type_id}/next-kennzeichen",
    openapi_extra=BETA,
    response_model=KennzeichenOut,
)
async def next_kennzeichen(
    object_type_id: int,
    payload: NextKennzeichenRequest = NextKennzeichenRequest(),
    session: AsyncSession = Depends(get_session),
) -> KennzeichenOut:
    try:
        kennzeichen = await repository.generate_next_kennzeichen(
            session, object_type_id, payload.attributes
        )
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.NoKennzeichenFormatError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.MissingKennzeichenAttributeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return KennzeichenOut(kennzeichen=kennzeichen)


@app.get("/kennzeichen-config", response_model=KennzeichenConfigOut)
async def get_kennzeichen_config(
    session: AsyncSession = Depends(get_session),
) -> KennzeichenConfigOut:
    config = await repository.get_kennzeichen_config(session)
    await session.commit()
    return config


@app.put("/kennzeichen-config", response_model=KennzeichenConfigOut)
async def put_kennzeichen_config(
    body: KennzeichenConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> KennzeichenConfigOut:
    await _require_object_config_permission(x_dms_principal)
    config = await repository.update_kennzeichen_config(
        session, show_before_filename=body.show_before_filename
    )
    await session.commit()
    return config


@app.get("/structure-config", response_model=StructureConfigOut)
async def get_structure_config(session: AsyncSession = Depends(get_session)) -> StructureConfigOut:
    """Filing-structure settings (P91-S2a, ADR 0255): root lists and the
    enforcement mode. Ungated like `GET /kennzeichen-config`."""
    config = await repository.get_structure_config(session)
    await session.commit()
    return config


@app.put("/structure-config", response_model=StructureConfigOut)
async def put_structure_config(
    body: StructureConfigIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> StructureConfigOut:
    await _require_object_config_permission(x_dms_principal)
    try:
        config = await repository.update_structure_config(session, body)
    except repository.InvalidFieldError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return config


@app.post("/structure/check", response_model=StructureCheckResult)
async def check_structure(
    body: StructureCheckRequest, session: AsyncSession = Depends(get_session)
) -> StructureCheckResult:
    """Called by folder-service and document-service before creating or
    moving a child (P91-S2a). Ungated like `/validate`: a read of the rules,
    not an administrative action."""
    result = await repository.check_structure(session, body)
    await session.commit()
    return StructureCheckResult(**result)


@app.get("/structure/allowed-children", response_model=AllowedChildrenOut)
async def get_allowed_children(
    parent_object_type_id: int | None = None,
    parent: str | None = None,
    session: AsyncSession = Depends(get_session),
) -> AllowedChildrenOut:
    """What may be created below a parent: `parent=root` for the top level,
    `parent_object_type_id` for a typed folder, neither for an untyped one."""
    result = await repository.list_allowed_children(
        session, parent_object_type_id, parent_is_root=parent == "root"
    )
    await session.commit()
    return AllowedChildrenOut(**result)


@app.get("/object-types/{object_type_id}/layouts/{purpose}", response_model=LayoutOut)
async def get_layout(
    object_type_id: int, purpose: LayoutPurpose, session: AsyncSession = Depends(get_session)
) -> LayoutOut:
    try:
        object_type = await repository.get_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    stored = await repository.get_layout(session, object_type_id, purpose.value)
    if stored is not None:
        return LayoutOut(**stored.layout, is_custom=True)
    generated = generate_smart_layout(object_type.attributes)
    return LayoutOut(**generated, is_custom=False)


@app.put("/object-types/{object_type_id}/layouts/{purpose}", response_model=LayoutOut)
async def put_layout(
    object_type_id: int,
    purpose: LayoutPurpose,
    payload: LayoutIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> LayoutOut:
    await _require_object_config_permission(x_dms_principal)
    try:
        layout_row = await repository.upsert_layout(session, object_type_id, purpose.value, payload)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except repository.InvalidFieldError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await session.commit()
    return LayoutOut(**layout_row.layout, is_custom=True)


@app.delete(
    "/object-types/{object_type_id}/layouts/{purpose}", status_code=status.HTTP_204_NO_CONTENT
)
async def reset_layout(
    object_type_id: int,
    purpose: LayoutPurpose,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_object_config_permission(x_dms_principal)
    try:
        await repository.get_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await repository.delete_layout(session, object_type_id, purpose.value)
    await session.commit()
