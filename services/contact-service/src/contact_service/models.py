"""Contacts (P108-S4, ADR 0292 Decision 2): persons and organisations of the
installation's shared address book."""

import uuid
from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("contact")


class Contact(Base):
    """A person or an organisation.

    - `addresses`: `[{kind, street, house_number, postal_code, city,
      district, post_box, country, addition}]` (after xdomea's
      `AnschriftType`); `kind` is `work`, `home`, `postal` or `other`.
    - `channels`: `[{kind, value, label}]`; `kind` is `email`, `phone`,
      `mobile`, `fax`, `web`, `demail` or `bebpo`.
    - `search_text`: lower-case names, organisation, e-mail addresses, cities
      and postal codes, kept by the repository for the search.
    - A merged contact stays as a pointer (`merged_into_id`, inactive); an
      anonymised one keeps its id and its role in links (S5), nothing else.
    """

    __tablename__ = "contact"
    __table_args__ = (Index("ix_contact_search_text", "search_text"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    kind: Mapped[str] = mapped_column(String(16))  # person | organisation
    display_name: Mapped[str] = mapped_column(String(512))
    salutation: Mapped[str] = mapped_column(String(64), default="")
    title: Mapped[str] = mapped_column(String(128), default="")
    given_name: Mapped[str] = mapped_column(String(256), default="")
    family_name: Mapped[str] = mapped_column(String(256), default="")
    organisation_name: Mapped[str] = mapped_column(String(512), default="")
    organisation_id: Mapped[str | None] = mapped_column(
        ForeignKey("contact.contact.id", ondelete="SET NULL"), nullable=True, index=True
    )
    department: Mapped[str] = mapped_column(String(256), default="")
    function: Mapped[str] = mapped_column(String(256), default="")
    addresses: Mapped[list] = mapped_column(JSON, default=list)
    channels: Mapped[list] = mapped_column(JSON, default=list)
    note: Mapped[str] = mapped_column(Text, default="")
    external_id: Mapped[str | None] = mapped_column(String(256), nullable=True, unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    merged_into_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    anonymized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    search_text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str] = mapped_column(String(255))


class ContactLink(Base):
    """A contact's role on a document, folder (file) or case (P108-S5, ADR
    0292 Decision 2): `sender`, `recipient` or `participant`, with an optional
    label („Antragsteller"). A linked contact can't be deleted (anonymise it
    instead); a merge moves the links."""

    __tablename__ = "contact_link"
    __table_args__ = (
        UniqueConstraint("contact_id", "target_kind", "target_id", "role"),
        Index("ix_contact_link_target", "target_kind", "target_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    contact_id: Mapped[str] = mapped_column(
        ForeignKey("contact.contact.id", ondelete="RESTRICT"), index=True
    )
    target_kind: Mapped[str] = mapped_column(String(16))  # document | folder | case
    target_id: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))  # sender | recipient | participant
    role_label: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str] = mapped_column(String(255))
