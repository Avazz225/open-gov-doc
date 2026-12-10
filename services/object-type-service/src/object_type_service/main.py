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
from dms_eventbus_client import Event, NatsEventBusClient
from dms_metrics_client import (
    SensorConfigClient,
    bootstrap_http_sensors,
    http_sensor_declarations,
    metrics_payload,
)
from dms_permission_client import PermissionServiceClient
from dms_registry_client import maybe_start_registration
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from object_type_service import contacts, migrations, repository, value_lists
from object_type_service.layout import generate_smart_layout
from object_type_service.models import ObjectType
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
    ValueListCreate,
    ValueListEntryOut,
    ValueListEntryUpdate,
    ValueListImportResult,
    ValueListOut,
    ValueListSummary,
    ValueListUpdate,
)
from object_type_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    # Schema migrations (P105-S55, ADR 0260): applied once, journaled,
    # under an advisory lock; `migrations.py` holds the steps.
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)

    # P107-S3 (ADR 0291): configuration changes go to the audit trail
    # (stream "object_type"). Starts without NATS and connects meanwhile.
    event_bus = NatsEventBusClient(settings.nats_url, stream="object_type")
    await event_bus.connect()
    app.state.event_bus = event_bus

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
    await bounded_shutdown_step("app.state.event_bus.close", app.state.event_bus.close())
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


async def publish_event(event_type: str, subject: str, payload: dict, actor: str) -> None:
    """An administrative change for the audit trail (P107-S3, ADR 0291):
    names and changed fields, not whole definitions."""
    event = Event(
        event_type=event_type,
        service_name=settings.service_name,
        subject=subject,
        payload=payload,
        actor=actor,
    )
    await app.state.event_bus.publish(event_type, event.to_bytes())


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
    await publish_event(
        "object_type.created",
        str(object_type.id),
        {"name": object_type.name, "applies_to": object_type.applies_to},
        x_dms_principal,
    )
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
    await publish_event(
        "object_type.updated",
        str(object_type_id),
        {"name": object_type.name, "changed_fields": sorted(payload.model_fields_set)},
        x_dms_principal,
    )
    return object_type


@app.delete("/object-types/{object_type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_object_type(
    object_type_id: int,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_object_config_permission(x_dms_principal)
    try:
        name = (await repository.get_object_type(session, object_type_id)).name
        await repository.delete_object_type(session, object_type_id)
    except repository.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    await session.commit()
    await publish_event("object_type.deleted", str(object_type_id), {"name": name}, x_dms_principal)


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

    # Value lists (P108-S2, ADR 0292): each `choice` attribute gets its list's
    # keys for the engine; deactivated ones the record already holds stay.
    checked_attributes = await value_lists.resolve_for_validation(
        session, object_type.attributes, payload.previous_attributes
    )
    # Contacts (P108-S5): the ids must exist in the address book.
    try:
        checked_attributes = await contacts.resolve_for_validation(
            checked_attributes, payload.attributes, payload.previous_attributes
        )
    except contacts.ContactsUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    schema = {
        "attributes": checked_attributes,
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
    await publish_event(
        "object_type.kennzeichen_config.changed",
        "kennzeichen-config",
        body.model_dump(),
        x_dms_principal,
    )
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
    await publish_event(
        "object_type.structure_config.changed",
        "structure-config",
        body.model_dump(mode="json"),
        x_dms_principal,
    )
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
    await publish_event(
        "object_type.layout.changed",
        str(object_type_id),
        {"purpose": purpose.value},
        x_dms_principal,
    )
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
    await publish_event(
        "object_type.layout.reset",
        str(object_type_id),
        {"purpose": purpose.value},
        x_dms_principal,
    )


# --- Value lists (P108-S2, ADR 0292 Decision 1) -------------------------------------------


def _value_list_error(exc: Exception) -> HTTPException:
    if isinstance(exc, value_lists.NotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, value_lists.InUseError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


async def _value_list_out(session: AsyncSession, value_list) -> ValueListOut:
    return ValueListOut(
        name=value_list.name,
        description=value_list.description,
        updated_at=value_list.updated_at,
        updated_by=value_list.updated_by,
        used_by=await value_lists.referencing_types(session, value_list.name),
        entries=[
            ValueListEntryOut.model_validate(e)
            for e in await value_lists.entries(session, value_list)
        ],
    )


@app.get("/value-lists", openapi_extra=BETA, response_model=list[ValueListSummary])
async def list_value_lists(session: AsyncSession = Depends(get_session)) -> list[ValueListSummary]:
    """Every value list with its entry counts. Ungated like `GET /object-types`:
    forms read them."""
    return [
        ValueListSummary(
            name=v.name,
            description=v.description,
            entries=total,
            active_entries=active,
            updated_at=v.updated_at,
            updated_by=v.updated_by,
        )
        for v, total, active in await value_lists.list_all(session)
    ]


@app.get("/value-lists/{name}", openapi_extra=BETA, response_model=ValueListOut)
async def get_value_list(
    name: str, active_only: bool = False, session: AsyncSession = Depends(get_session)
) -> ValueListOut:
    """A list with its entries (`active_only` for a form's selection) and the
    object types using it."""
    try:
        value_list = await value_lists.get(session, name)
    except value_lists.NotFoundError as exc:
        raise _value_list_error(exc) from exc
    out = await _value_list_out(session, value_list)
    if active_only:
        out.entries = [e for e in out.entries if e.active]
    return out


@app.post("/value-lists", response_model=ValueListOut, status_code=status.HTTP_201_CREATED)
async def create_value_list(
    payload: ValueListCreate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ValueListOut:
    await _require_object_config_permission(x_dms_principal)
    try:
        value_list = await value_lists.create(
            session,
            name=payload.name,
            description=payload.description,
            entries_in=[e.model_dump() for e in payload.entries],
            actor=x_dms_principal,
        )
    except value_lists.ValueListError as exc:
        raise _value_list_error(exc) from exc
    await session.commit()
    await publish_event(
        "object_type.value_list.created",
        value_list.name,
        {"name": value_list.name, "entries": len(payload.entries)},
        x_dms_principal,
    )
    return await _value_list_out(session, value_list)


@app.put("/value-lists/{name}", response_model=ValueListOut)
async def update_value_list(
    name: str,
    payload: ValueListUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ValueListOut:
    await _require_object_config_permission(x_dms_principal)
    try:
        value_list = await value_lists.get(session, name)
        await value_lists.update(
            session, value_list, description=payload.description, actor=x_dms_principal
        )
    except (value_lists.NotFoundError, value_lists.ValueListError) as exc:
        raise _value_list_error(exc) from exc
    await session.commit()
    await publish_event(
        "object_type.value_list.updated",
        name,
        {"name": name, "changed_fields": sorted(payload.model_fields_set)},
        x_dms_principal,
    )
    return await _value_list_out(session, value_list)


@app.put("/value-lists/{name}/entries/{key}", response_model=ValueListEntryOut)
async def put_value_list_entry(
    name: str,
    key: str,
    payload: ValueListEntryUpdate,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ValueListEntryOut:
    """Creates or changes one entry. An entry is deactivated (`active:
    false`), never deleted."""
    await _require_object_config_permission(x_dms_principal)
    try:
        value_list = await value_lists.get(session, name)
        entry, created = await value_lists.upsert_entry(
            session, value_list, key, payload.model_dump(exclude_unset=True), x_dms_principal
        )
    except (value_lists.NotFoundError, value_lists.ValueListError) as exc:
        raise _value_list_error(exc) from exc
    await session.commit()
    await publish_event(
        "object_type.value_list.updated",
        name,
        {
            "name": name,
            "entry": entry.key,
            "created": created,
            "changed_fields": sorted(payload.model_fields_set),
        },
        x_dms_principal,
    )
    return ValueListEntryOut.model_validate(entry)


@app.post("/value-lists/{name}/import", response_model=ValueListImportResult)
async def import_value_list(
    name: str,
    request: Request,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> ValueListImportResult:
    """CSV (`key,label[,description[,active]]`, a header line, `;` or `,`):
    entries are updated by key, new keys are added, nothing is deleted. A
    bad line is reported and skipped."""
    await _require_object_config_permission(x_dms_principal)
    raw = await request.body()
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Höchstens 5 MB")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    try:
        value_list = await value_lists.get(session, name)
        rows = value_lists.parse_csv(text)
        result = await value_lists.import_rows(session, value_list, rows, x_dms_principal)
    except (value_lists.NotFoundError, value_lists.ValueListError) as exc:
        raise _value_list_error(exc) from exc
    await session.commit()
    await publish_event(
        "object_type.value_list.entries_imported",
        name,
        {"name": name, **{k: result[k] for k in ("created", "updated", "unchanged")},
         "errors": len(result["errors"])},
        x_dms_principal,
    )  # fmt: skip
    return ValueListImportResult(**result)


@app.delete("/value-lists/{name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_value_list(
    name: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Only a list no object type uses (`409` naming them otherwise)."""
    await _require_object_config_permission(x_dms_principal)
    try:
        value_list = await value_lists.get(session, name)
        await value_lists.delete(session, value_list)
    except (value_lists.NotFoundError, value_lists.InUseError) as exc:
        raise _value_list_error(exc) from exc
    await session.commit()
    await publish_event("object_type.value_list.deleted", name, {"name": name}, x_dms_principal)
