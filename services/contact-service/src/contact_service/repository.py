"""Contacts (P108-S4, ADR 0292 Decision 2): create, change, search, merge,
anonymise, delete, and the duplicate check for imports."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from contact_service.models import Contact

ANONYMISED_NAME = "gelöschter Kontakt"
_PERSONAL_TEXT = (
    "salutation", "title", "given_name", "family_name", "department", "function", "note",
)  # fmt: skip


class ContactError(ValueError):
    """A contact that can't be saved as asked, worded for the user."""


class NotFoundError(LookupError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def display_name(contact: Contact) -> str:
    if contact.kind == "organisation":
        return contact.organisation_name.strip()
    parts = (contact.title, contact.given_name, contact.family_name)
    return " ".join(p.strip() for p in parts if p and p.strip())


def _search_text(contact: Contact) -> str:
    words = [
        contact.display_name,
        contact.given_name,
        contact.family_name,
        contact.organisation_name,
        contact.department,
    ]
    for channel in contact.channels or []:
        if channel.get("kind") in ("email", "demail", "bebpo", "phone", "mobile"):
            words.append(channel.get("value", ""))
    for address in contact.addresses or []:
        words += [
            address.get("city", ""),
            address.get("postal_code", ""),
            address.get("street", ""),
        ]
    return " ".join(w for w in words if w).lower()


async def get(session: AsyncSession, contact_id: str) -> Contact:
    contact = await session.get(Contact, contact_id)
    if contact is None:
        raise NotFoundError(f"Kontakt {contact_id!r} nicht gefunden")
    return contact


async def _check(session: AsyncSession, contact: Contact) -> None:
    if contact.kind == "person" and not (contact.given_name.strip() or contact.family_name.strip()):
        raise ContactError("Eine Person braucht einen Vor- oder Nachnamen")
    if contact.kind == "organisation":
        if not contact.organisation_name.strip():
            raise ContactError("Eine Organisation braucht einen Namen")
        if contact.organisation_id:
            raise ContactError("Eine Organisation gehört zu keiner anderen")
    if contact.organisation_id:
        organisation = await session.get(Contact, contact.organisation_id)
        if organisation is None or organisation.kind != "organisation":
            raise ContactError("organisation_id nennt keine Organisation")
        if not contact.organisation_name:
            contact.organisation_name = organisation.organisation_name
    if contact.external_id:
        clash = await session.scalar(
            select(Contact.id).where(
                Contact.external_id == contact.external_id, Contact.id != contact.id
            )
        )
        if clash:
            raise ContactError(f"Externe Kennung {contact.external_id!r} hat schon {clash}")


def _refresh(contact: Contact) -> None:
    contact.display_name = display_name(contact) or contact.display_name or "?"
    contact.search_text = _search_text(contact)


async def create(session: AsyncSession, values: dict, actor: str) -> Contact:
    now = _now()
    contact = Contact(
        id=str(uuid.uuid4()),
        **values,
        created_at=now,
        created_by=actor,
        updated_at=now,
        updated_by=actor,
    )
    _refresh(contact)
    await _check(session, contact)
    session.add(contact)
    await session.flush()
    return contact


async def update_contact(
    session: AsyncSession, contact: Contact, values: dict, actor: str
) -> list[str]:
    """Applies the given fields; returns the names of those that changed."""
    if contact.anonymized_at is not None:
        raise ContactError("Ein anonymisierter Kontakt wird nicht mehr geändert")
    changed = []
    for key, value in values.items():
        if getattr(contact, key) != value:
            setattr(contact, key, value)
            changed.append(key)
    if changed:
        _refresh(contact)
        await _check(session, contact)
        contact.updated_at = _now()
        contact.updated_by = actor
        await session.flush()
    return changed


async def search(
    session: AsyncSession,
    *,
    q: str | None,
    kind: str | None,
    organisation_id: str | None,
    include_inactive: bool,
    limit: int,
    offset: int,
) -> tuple[list[Contact], int]:
    statement = select(Contact)
    if not include_inactive:
        statement = statement.where(Contact.active.is_(True))
    if kind:
        statement = statement.where(Contact.kind == kind)
    if organisation_id:
        statement = statement.where(Contact.organisation_id == organisation_id)
    for word in (q or "").lower().split():
        statement = statement.where(Contact.search_text.contains(word, autoescape=True))
    total = await session.scalar(select(func.count()).select_from(statement.subquery()))
    rows = await session.scalars(
        statement.order_by(Contact.display_name, Contact.id).limit(limit).offset(offset)
    )
    return list(rows.all()), int(total or 0)


def _emails(values: dict) -> set[str]:
    return {
        c["value"].strip().lower()
        for c in values.get("channels") or []
        if c.get("kind") == "email" and c.get("value")
    }


async def duplicates(session: AsyncSession, values: dict) -> list[Contact]:
    """Active contacts with one of the same e-mail addresses, or the same
    display name and kind - what an import asks about."""
    name = (values.get("display_name") or "").strip().lower()
    conditions = []
    if name:
        conditions.append(
            (func.lower(Contact.display_name) == name) & (Contact.kind == values.get("kind"))
        )
    for email in _emails(values):
        conditions.append(Contact.search_text.contains(email, autoescape=True))
    if not conditions:
        return []
    rows = await session.scalars(
        select(Contact).where(Contact.active.is_(True), or_(*conditions)).limit(10)
    )
    found = []
    for contact in rows.all():
        same_email = _emails({"channels": contact.channels}) & _emails(values)
        if same_email or contact.display_name.strip().lower() == name:
            found.append(contact)
    return found


async def merge(
    session: AsyncSession, target: Contact, sources: list[Contact], actor: str
) -> list[str]:
    """Moves what the sources hold and the target lacks onto the target;
    the sources stay as inactive pointers (`merged_into_id`), and persons of
    a merged organisation follow it. Returns the source ids."""
    for source in sources:
        if source.id == target.id:
            raise ContactError("Ein Kontakt wird nicht mit sich selbst zusammengeführt")
        if source.kind != target.kind:
            raise ContactError("Nur Kontakte derselben Art werden zusammengeführt")
        if source.merged_into_id or source.anonymized_at:
            raise ContactError(f"Kontakt {source.id} ist schon zusammengeführt oder anonymisiert")
    channels = list(target.channels or [])
    addresses = list(target.addresses or [])
    for source in sources:
        for channel in source.channels or []:
            if not any(
                c.get("kind") == channel.get("kind")
                and c.get("value", "").lower() == channel.get("value", "").lower()
                for c in channels
            ):
                channels.append(channel)
        for address in source.addresses or []:
            if address not in addresses:
                addresses.append(address)
        for key in ("salutation", "title", "given_name", "family_name", "department", "function"):
            if not getattr(target, key) and getattr(source, key):
                setattr(target, key, getattr(source, key))
        if source.note and source.note not in target.note:
            target.note = (target.note + "\n" + source.note).strip()
        if not target.external_id and source.external_id:
            external, source.external_id = source.external_id, None
            await session.flush()
            target.external_id = external
        source.active = False
        source.merged_into_id = target.id
        source.search_text = ""
        source.updated_at, source.updated_by = _now(), actor
        await session.execute(
            update(Contact)
            .where(Contact.organisation_id == source.id)
            .values(organisation_id=target.id)
        )
    target.channels, target.addresses = channels, addresses
    _refresh(target)
    target.updated_at, target.updated_by = _now(), actor
    await session.flush()
    return [s.id for s in sources]


async def anonymise(session: AsyncSession, contact: Contact, actor: str) -> None:
    """Keeps the id (and, from S5 on, its links' roles); removes everything
    personal."""
    for key in _PERSONAL_TEXT:
        setattr(contact, key, "")
    if contact.kind == "organisation":
        contact.organisation_name = ""
    contact.addresses, contact.channels = [], []
    contact.external_id = None
    contact.display_name = ANONYMISED_NAME
    contact.search_text = ""
    contact.active = False
    contact.anonymized_at = _now()
    contact.updated_at, contact.updated_by = _now(), actor
    await session.flush()


async def delete(session: AsyncSession, contact: Contact) -> None:
    await session.delete(contact)
    await session.flush()


async def review(session: AsyncSession, *, older_than_days: int, limit: int) -> list[Contact]:
    """Active contacts unchanged for `older_than_days`, oldest first - for the
    privacy review (S5 adds: and without links)."""
    cutoff = _now() - timedelta(days=older_than_days)
    rows = await session.scalars(
        select(Contact)
        .where(Contact.active.is_(True), Contact.updated_at < cutoff)
        .order_by(Contact.updated_at)
        .limit(limit)
    )
    return list(rows.all())
