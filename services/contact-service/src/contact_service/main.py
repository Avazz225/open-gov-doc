"""contact-service (P108-S4, ADR 0292 Decision 2): the installation's shared
address book - persons and organisations, addresses after xdomea,
communication, vCard import and export.

Rights (permission-service, at the root):
- `contacts.read` to see (the default role „Jeder" carries it);
- `contacts.write` to create and change (role „Kontakte pflegen");
- `admin.contacts` to merge, anonymise, delete and review (role
  „Kontaktverwaltung").

Every change is an event on the stream `contact` for the audit trail; names
of contacts travel in the payload only where they identify the change
(never addresses or communication). Links to documents, files and cases
follow in P108-S5.
"""

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from dms_common import SERVICE_PRINCIPALS, configure_logging
from dms_common.api_contract import BETA
from dms_common.otel import setup_observability
from dms_common.shutdown import bounded_shutdown_step
from dms_common.version import component_version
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
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from contact_service import migrations, repository, vcard
from contact_service.models import Contact, ContactLink
from contact_service.schemas import (
    ContactIn,
    ContactOut,
    ContactPage,
    ContactPatch,
    ContactRef,
    LinkIn,
    LinkOut,
    LinksImportIn,
    LinksImportOut,
    LookupEntry,
    LookupIn,
    MergeIn,
    ReasonIn,
    TargetNamesIn,
    VCardCardOut,
    VCardImportOut,
    VCardPreviewOut,
)
from contact_service.settings import Settings

settings = Settings()
configure_logging(settings)
logger = logging.getLogger(__name__)

READ, WRITE, ADMIN = "contacts.read", "contacts.write", "admin.contacts"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    startup_start = time.time()
    engine = build_engine(settings.postgres_dsn)
    app.state.schema = (await migrations.build_runner(engine).run()).as_dict()
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    sensor_config_client = SensorConfigClient(settings.monitoring_service_base_url)
    await sensor_config_client.start()
    sensor_config_proxy.bind(sensor_config_client)
    app.state.sensor_config_client = sensor_config_client
    app.state.sensor_registry = sensor_registry

    event_bus = NatsEventBusClient(settings.nats_url, stream="contact")
    await event_bus.connect()
    app.state.event_bus = event_bus
    app.state.permission_client = PermissionServiceClient(settings.permission_service_base_url)

    registration = await maybe_start_registration(
        registry_service_base_url=settings.registry_service_base_url,
        self_address=settings.self_address,
        service_type=settings.service_name,
        version=component_version("contact-service"),
        sensors=http_sensor_declarations(),
    )
    logger.info("Startup completed in %s ms.", round((time.time() - startup_start) * 1000, 3))
    yield

    sensor_config_proxy.unbind()
    await bounded_shutdown_step(
        "app.state.sensor_config_client.stop", app.state.sensor_config_client.stop()
    )
    if registration:
        await bounded_shutdown_step("registration.stop", registration.stop())
    await bounded_shutdown_step("event_bus.close", event_bus.close())
    await bounded_shutdown_step(
        "app.state.permission_client.close", app.state.permission_client.close()
    )
    await bounded_shutdown_step("engine.dispose", engine.dispose())


app = FastAPI(
    title=settings.service_name, version=component_version("contact-service"), lifespan=lifespan
)
setup_observability(app, settings)
sensor_config_proxy, sensor_registry, _http_requests_sensor, _http_duration_sensor = (
    bootstrap_http_sensors(app, settings.service_name)
)


async def publish_event(event_type: str, subject: str, payload: dict, actor: str) -> None:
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
def healthz():
    return {
        "status": "ok",
        "service": settings.service_name,
        "schema": getattr(app.state, "schema", None),
    }


@app.get("/metrics")
def metrics() -> Response:
    body, content_type = metrics_payload(app.state.sensor_registry)
    return Response(content=body, media_type=content_type)


# --- access -----------------------------------------------------------------------------


async def _require(principal: str, permission: str) -> str:
    if not principal:
        raise HTTPException(status_code=401, detail="Fehlender X-DMS-Principal-Header")
    if not await app.state.permission_client.has_permission(principal, permission):
        raise HTTPException(status_code=403, detail=f"Fehlende Berechtigung {permission!r}")
    return principal


async def reader(x_dms_principal: str = Header(default="")) -> str:
    return await _require(x_dms_principal, READ)


async def writer(x_dms_principal: str = Header(default="")) -> str:
    return await _require(x_dms_principal, WRITE)


async def admin(x_dms_principal: str = Header(default="")) -> str:
    return await _require(x_dms_principal, ADMIN)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, repository.NotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


def _ref(contact: Contact) -> ContactRef:
    return ContactRef(id=contact.id, display_name=contact.display_name, kind=contact.kind)


# --- contacts ---------------------------------------------------------------------------


@app.get("/contacts", openapi_extra=BETA, response_model=ContactPage)
async def list_contacts(
    q: str | None = Query(default=None, max_length=200),
    kind: str | None = Query(default=None, pattern=r"^(person|organisation)$"),
    organisation_id: str | None = None,
    include_inactive: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> ContactPage:
    """Every word of `q` must occur in a name, organisation, e-mail address,
    phone number, street, city or postal code (case-insensitive)."""
    items, total = await repository.search(
        session,
        q=q,
        kind=kind,
        organisation_id=organisation_id,
        include_inactive=include_inactive,
        limit=limit,
        offset=offset,
    )
    return ContactPage(items=[ContactOut.model_validate(c) for c in items], total=total)


@app.get("/contacts/review", response_model=list[ContactOut])
async def review_contacts(
    older_than_days: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=1000),
    _principal: str = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> list[ContactOut]:
    """For the privacy review: active contacts unchanged for
    `older_than_days` (default `review_after_days`)."""
    rows = await repository.review(
        session, older_than_days=older_than_days or settings.review_after_days, limit=limit
    )
    return [ContactOut.model_validate(c) for c in rows]


@app.get("/contacts/{contact_id}", openapi_extra=BETA, response_model=ContactOut)
async def get_contact(
    contact_id: str,
    _principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> ContactOut:
    try:
        return ContactOut.model_validate(await repository.get(session, contact_id))
    except repository.NotFoundError as exc:
        raise _error(exc) from exc


@app.post(
    "/contacts", openapi_extra=BETA, response_model=ContactOut, status_code=status.HTTP_201_CREATED
)
async def create_contact(
    payload: ContactIn,
    principal: str = Depends(writer),
    session: AsyncSession = Depends(get_session),
) -> ContactOut:
    try:
        contact = await repository.create(session, payload.model_dump(), principal)
    except repository.ContactError as exc:
        raise _error(exc) from exc
    await session.commit()
    await publish_event(
        "contact.created",
        contact.id,
        {"kind": contact.kind, "display_name": contact.display_name},
        principal,
    )
    return ContactOut.model_validate(contact)


@app.patch("/contacts/{contact_id}", openapi_extra=BETA, response_model=ContactOut)
async def update_contact(
    contact_id: str,
    payload: ContactPatch,
    principal: str = Depends(writer),
    session: AsyncSession = Depends(get_session),
) -> ContactOut:
    values = payload.model_dump(exclude_unset=True)
    for key in ("addresses", "channels"):
        if key in values and values[key] is None:
            values[key] = []
    try:
        contact = await repository.get(session, contact_id)
        changed = await repository.update_contact(session, contact, values, principal)
    except (repository.NotFoundError, repository.ContactError) as exc:
        raise _error(exc) from exc
    await session.commit()
    if changed:
        await publish_event(
            "contact.updated",
            contact.id,
            {"display_name": contact.display_name, "changed_fields": sorted(changed)},
            principal,
        )
    return ContactOut.model_validate(contact)


@app.post("/contacts/{contact_id}/merge", response_model=ContactOut)
async def merge_contacts(
    contact_id: str,
    payload: MergeIn,
    principal: str = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ContactOut:
    """Merges duplicates into this contact: what they hold and it lacks is
    taken over; they stay as inactive pointers (`merged_into_id`)."""
    try:
        target = await repository.get(session, contact_id)
        sources = [await repository.get(session, i) for i in dict.fromkeys(payload.source_ids)]
        merged = await repository.merge(session, target, sources, principal)
        # P108-S5: their links go along.
        moved = await repository.move_links(session, merged, target.id)
    except (repository.NotFoundError, repository.ContactError) as exc:
        raise _error(exc) from exc
    await session.commit()
    await publish_event(
        "contact.merged",
        target.id,
        {"display_name": target.display_name, "merged_ids": merged, "links_moved": moved},
        principal,
    )
    return ContactOut.model_validate(target)


@app.post("/contacts/{contact_id}/anonymize", response_model=ContactOut)
async def anonymize_contact(
    contact_id: str,
    payload: ReasonIn,
    principal: str = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> ContactOut:
    """A deletion request for a contact that must stay referenced: its
    personal data goes, its id stays (as „gelöschter Kontakt")."""
    try:
        contact = await repository.get(session, contact_id)
        if contact.anonymized_at is not None:
            raise repository.ContactError("Der Kontakt ist schon anonymisiert")
        await repository.anonymise(session, contact, principal)
    except (repository.NotFoundError, repository.ContactError) as exc:
        raise _error(exc) from exc
    await session.commit()
    await publish_event(
        "contact.anonymized", contact.id, {"reason": payload.reason.strip()}, principal
    )
    return ContactOut.model_validate(contact)


@app.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_contact(
    contact_id: str,
    reason: str = Query(min_length=3, max_length=1024),
    principal: str = Depends(admin),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Deletes the contact for good. Refused (`409`) while documents, files or
    cases link it (P108-S5): anonymise it instead, or remove the links."""
    try:
        contact = await repository.get(session, contact_id)
    except repository.NotFoundError as exc:
        raise _error(exc) from exc
    links = await repository.link_count(session, contact_id)
    if links:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Der Kontakt ist {links}-mal verknüpft - anonymisieren oder die "
                "Verknüpfungen zuerst lösen"
            ),
        )
    await repository.delete(session, contact)
    await session.commit()
    await publish_event("contact.deleted", contact_id, {"reason": reason.strip()}, principal)


# --- vCard ------------------------------------------------------------------------------


async def _vcard_text(request: Request) -> str:
    raw = await request.body()
    if len(raw) > settings.vcard_max_bytes:
        raise HTTPException(status_code=413, detail="Die vCard-Datei ist zu groß")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _parse(text: str) -> list[vcard.ParsedCard]:
    try:
        return vcard.parse(text, max_cards=settings.vcard_max_cards)
    except vcard.VCardError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _contact_in(card: vcard.ParsedCard) -> ContactIn:
    values = {k: v for k, v in card.values.items() if k != "display_name"}
    return ContactIn.model_validate(values)


@app.post("/contacts/vcard/preview", response_model=VCardPreviewOut)
async def preview_vcard(
    request: Request,
    _principal: str = Depends(writer),
    session: AsyncSession = Depends(get_session),
) -> VCardPreviewOut:
    """What an import would create, with the duplicates already in the book
    (same e-mail address, or same name and kind). Changes nothing."""
    cards = []
    for card in _parse(await _vcard_text(request)):
        if card.error:
            cards.append(VCardCardOut(number=card.number, error=card.error))
            continue
        try:
            contact_in = _contact_in(card)
        except ValueError as exc:
            cards.append(VCardCardOut(number=card.number, error=str(exc)))
            continue
        found = await repository.duplicates(session, card.values)
        cards.append(
            VCardCardOut(
                number=card.number, contact=contact_in, duplicates=[_ref(c) for c in found]
            )
        )
    return VCardPreviewOut(cards=cards)


@app.post("/contacts/vcard/import", response_model=VCardImportOut)
async def import_vcard(
    request: Request,
    duplicates: str = Query(default="skip", pattern=r"^(skip|create)$"),
    principal: str = Depends(writer),
    session: AsyncSession = Depends(get_session),
) -> VCardImportOut:
    """Creates the cards' contacts. `duplicates=skip` (default) leaves out a
    card that matches a contact already in the book. More than 20 cards at
    once is a bulk import and needs `admin.contacts`."""
    cards = _parse(await _vcard_text(request))
    if len(cards) > 20:
        await _require(principal, ADMIN)
    created_ids: list[str] = []
    skipped = 0
    errors: list[str] = []
    for card in cards:
        if card.error:
            errors.append(f"Karte {card.number}: {card.error}")
            continue
        try:
            contact_in = _contact_in(card)
            if duplicates == "skip" and await repository.duplicates(session, card.values):
                skipped += 1
                continue
            values = contact_in.model_dump()
            if values.get("external_id") and await repository.duplicates(session, card.values):
                values["external_id"] = None  # a second copy can't share the UID
            contact = await repository.create(session, values, principal)
            await session.commit()
            created_ids.append(contact.id)
        except (ValueError, repository.ContactError) as exc:
            await session.rollback()
            errors.append(f"Karte {card.number}: {exc}")
    if created_ids or errors:
        await publish_event(
            "contact.imported",
            "vcard",
            {"created": len(created_ids), "skipped": skipped, "errors": len(errors)},
            principal,
        )
    return VCardImportOut(created=len(created_ids), skipped=skipped, errors=errors, ids=created_ids)


@app.get("/contacts/{contact_id}/vcard")
async def export_vcard(
    contact_id: str,
    _principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        contact = await repository.get(session, contact_id)
    except repository.NotFoundError as exc:
        raise _error(exc) from exc
    return Response(
        content=vcard.render(contact),
        media_type="text/vcard; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{contact.id}.vcf"'},
    )


@app.post("/contacts/vcard/export")
async def export_vcards(
    ids: list[str],
    _principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Several contacts as one vCard file (at most 1000)."""
    if not ids or len(ids) > 1000:
        raise HTTPException(status_code=422, detail="1 bis 1000 Kontakte")
    text = ""
    for contact_id in dict.fromkeys(ids):
        contact = await session.get(Contact, contact_id)
        if contact is not None:
            text += vcard.render(contact)
    return Response(content=text, media_type="text/vcard; charset=utf-8")


# --- Links (P108-S5, ADR 0292 Decision 2) -------------------------------------------------


async def _require_target(principal: str, kind: str, target_id: str, access: str) -> None:
    """The owner's right on the object itself: `document.write`,
    `folder.write` or `case.write` (`.read` to see its links) at its node in
    permission-service, where documents, folders and cases are registered."""
    allowed = await app.state.permission_client.check(
        principal_id=principal,
        resource_id=target_id,
        permission=f"{kind}.{access}",
        access_type=access,
    )
    if not allowed:
        raise HTTPException(
            status_code=403,
            detail=f"Kein {'Schreib' if access == 'write' else 'Lese'}recht am Objekt",
        )


def _link_out(link: ContactLink, contact: Contact) -> LinkOut:
    return LinkOut(
        id=link.id,
        contact=_ref(contact),
        target_kind=link.target_kind,
        target_id=link.target_id,
        role=link.role,
        role_label=link.role_label,
        created_at=link.created_at,
        created_by=link.created_by,
    )


async def _link_event(event_type: str, link: ContactLink, contact: Contact, actor: str) -> None:
    await publish_event(
        event_type,
        link.contact_id,
        {
            "link_id": link.id,
            "target_kind": link.target_kind,
            "target_id": link.target_id,
            "role": link.role,
            "display_name": contact.display_name,
        },
        actor,
    )


@app.get("/links", openapi_extra=BETA, response_model=list[LinkOut])
async def list_links(
    target_kind: str = Query(pattern=r"^(document|folder|case)$"),
    target_id: str = Query(min_length=1, max_length=128),
    principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> list[LinkOut]:
    """The contacts of a document, file or case, for whoever may read it."""
    await _require_target(principal, target_kind, target_id, "read")
    rows = await repository.links_of_target(session, target_kind, [target_id])
    return [_link_out(link, contact) for link, contact in rows]


@app.post("/links", openapi_extra=BETA, response_model=LinkOut, status_code=status.HTTP_201_CREATED)
async def create_link(
    payload: LinkIn,
    principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> LinkOut:
    """Links a contact in a role. Needs the right to change the object
    (`<kind>.write`), not `contacts.write`: linking doesn't change the
    contact."""
    await _require_target(principal, payload.target_kind, payload.target_id, "write")
    try:
        link = await repository.add_link(
            session, payload.model_dump() | {"role_label": payload.role_label.strip()}, principal
        )
        contact = await repository.get(session, link.contact_id)
    except (repository.NotFoundError, repository.ContactError) as exc:
        raise _error(exc) from exc
    await session.commit()
    await _link_event("contact.linked", link, contact, principal)
    return _link_out(link, contact)


@app.delete("/links/{link_id}", openapi_extra=BETA, status_code=status.HTTP_204_NO_CONTENT)
async def delete_link(
    link_id: str,
    principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> None:
    try:
        link = await repository.get_link(session, link_id)
        contact = await repository.get(session, link.contact_id)
    except repository.NotFoundError as exc:
        raise _error(exc) from exc
    await _require_target(principal, link.target_kind, link.target_id, "write")
    await session.delete(link)
    await session.commit()
    await _link_event("contact.unlinked", link, contact, principal)


@app.get("/contacts/{contact_id}/links", response_model=list[LinkOut])
async def contact_links(
    contact_id: str,
    principal: str = Depends(reader),
    session: AsyncSession = Depends(get_session),
) -> list[LinkOut]:
    """Where a contact is used - only the objects the caller may read."""
    try:
        contact = await repository.get(session, contact_id)
    except repository.NotFoundError as exc:
        raise _error(exc) from exc
    links = await repository.links_of_contact(session, contact_id)
    visible: list[LinkOut] = []
    for kind in ("document", "folder", "case"):
        of_kind = [link for link in links if link.target_kind == kind]
        if not of_kind:
            continue
        allowed = await app.state.permission_client.check_batch(
            principal_id=principal,
            permission=f"{kind}.read",
            access_type="read",
            resource_ids=[link.target_id for link in of_kind],
        )
        visible += [_link_out(link, contact) for link in of_kind if allowed.get(link.target_id)]
    return visible


# --- For other services (P108-S5): contact attributes and the search ---------------------


def _require_service(principal: str) -> None:
    if principal not in SERVICE_PRINCIPALS:
        raise HTTPException(status_code=403, detail="Nur für Dienste")


@app.post("/internal/contacts/lookup", response_model=dict[str, LookupEntry])
async def lookup_contacts(
    payload: LookupIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict[str, LookupEntry]:
    """Which of these ids exist, with name and whether active: object-type-
    service checks `contact` attributes with it, search-service indexes the
    names. Unknown ids are left out."""
    _require_service(x_dms_principal)
    found = await repository.lookup(session, payload.ids)
    return {
        contact_id: LookupEntry(display_name=c.display_name, active=c.active)
        for contact_id, c in found.items()
    }


@app.post("/internal/links/names", response_model=dict[str, list[str]])
async def linked_names(
    payload: TargetNamesIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict[str, list[str]]:
    """Target id → the names of its linked contacts, for the search index."""
    _require_service(x_dms_principal)
    names: dict[str, list[str]] = {}
    for link, contact in await repository.links_of_target(
        session, payload.target_kind, payload.target_ids
    ):
        names.setdefault(link.target_id, []).append(contact.display_name)
    return names


@app.get("/internal/contacts/{contact_id}/targets", response_model=list[dict])
async def contact_targets(
    contact_id: str,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    """The objects a contact is linked to - search-service re-indexes them
    when the contact changes. Merged-away contacts' links already moved."""
    _require_service(x_dms_principal)
    return [
        {"target_kind": link.target_kind, "target_id": link.target_id}
        for link in await repository.links_of_contact(session, contact_id)
    ]


@app.post("/internal/links/contacts")
async def linked_contacts(
    payload: TargetNamesIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> dict[str, list[dict]]:
    """Target id → its links with the whole contact, for an export
    (P108-S5b: xdomea `Kontakt` in the Aussonderung and the hand-over)."""
    _require_service(x_dms_principal)
    result: dict[str, list[dict]] = {}
    for link, contact in await repository.links_of_target(
        session, payload.target_kind, payload.target_ids
    ):
        result.setdefault(link.target_id, []).append(
            {
                "role": link.role,
                "role_label": link.role_label,
                "contact": ContactOut.model_validate(contact).model_dump(mode="json"),
            }
        )
    return result


@app.post("/internal/links/import", response_model=LinksImportOut)
async def import_links(
    payload: LinksImportIn,
    x_dms_principal: str = Header(default=""),
    session: AsyncSession = Depends(get_session),
) -> LinksImportOut:
    """Contacts received with an imported record (P108-S5b): each is matched
    against the book (same e-mail address, or same name and kind) or created
    as `actor`, then linked in its role. A link that exists already counts
    as linked. The calling service has checked the record's rights."""
    _require_service(x_dms_principal)
    created = matched = linked = 0
    errors: list[str] = []
    for number, entry in enumerate(payload.entries, start=1):
        values = entry.contact.model_dump()
        probe = {**values, "display_name": ""}
        try:
            candidate = Contact(**values)
            probe["display_name"] = repository.display_name(candidate)
            found = await repository.duplicates(session, probe)
            if found:
                contact = found[0]
                matched += 1
            else:
                contact = await repository.create(session, values, payload.actor)
                created += 1
            try:
                link = await repository.add_link(
                    session,
                    {
                        "contact_id": contact.id,
                        "target_kind": payload.target_kind,
                        "target_id": payload.target_id,
                        "role": entry.role,
                        "role_label": entry.role_label.strip(),
                    },
                    payload.actor,
                )
                await session.commit()
                await _link_event("contact.linked", link, contact, payload.actor)
            except repository.ContactError:
                await session.rollback()  # linked in this role already
            linked += 1
        except (repository.ContactError, ValueError) as exc:
            await session.rollback()
            errors.append(f"Kontakt {number}: {exc}")
    return LinksImportOut(created=created, matched=matched, linked=linked, errors=errors)
