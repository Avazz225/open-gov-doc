from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ContactKind = Literal["person", "organisation"]
AddressKind = Literal["work", "home", "postal", "other"]
ChannelKind = Literal["email", "phone", "mobile", "fax", "web", "demail", "bebpo"]


class Address(BaseModel):
    """After xdomea's `AnschriftType`."""

    kind: AddressKind = "work"
    street: str = Field(default="", max_length=256)
    house_number: str = Field(default="", max_length=32)
    postal_code: str = Field(default="", max_length=16)
    city: str = Field(default="", max_length=256)
    district: str = Field(default="", max_length=256)
    post_box: str = Field(default="", max_length=64)
    country: str = Field(default="", max_length=128)
    addition: str = Field(default="", max_length=256)


class Channel(BaseModel):
    kind: ChannelKind
    value: str = Field(min_length=1, max_length=512)
    label: str = Field(default="", max_length=64)


class ContactIn(BaseModel):
    kind: ContactKind
    salutation: str = Field(default="", max_length=64)
    title: str = Field(default="", max_length=128)
    given_name: str = Field(default="", max_length=256)
    family_name: str = Field(default="", max_length=256)
    organisation_name: str = Field(default="", max_length=512)
    organisation_id: str | None = None
    department: str = Field(default="", max_length=256)
    function: str = Field(default="", max_length=256)
    addresses: list[Address] = Field(default_factory=list, max_length=20)
    channels: list[Channel] = Field(default_factory=list, max_length=50)
    note: str = Field(default="", max_length=10000)
    external_id: str | None = Field(default=None, max_length=256)


class ContactPatch(BaseModel):
    salutation: str | None = Field(default=None, max_length=64)
    title: str | None = Field(default=None, max_length=128)
    given_name: str | None = Field(default=None, max_length=256)
    family_name: str | None = Field(default=None, max_length=256)
    organisation_name: str | None = Field(default=None, max_length=512)
    organisation_id: str | None = None
    department: str | None = Field(default=None, max_length=256)
    function: str | None = Field(default=None, max_length=256)
    addresses: list[Address] | None = Field(default=None, max_length=20)
    channels: list[Channel] | None = Field(default=None, max_length=50)
    note: str | None = Field(default=None, max_length=10000)
    external_id: str | None = Field(default=None, max_length=256)
    active: bool | None = None


class ContactOut(BaseModel):
    id: str
    kind: ContactKind
    display_name: str
    salutation: str
    title: str
    given_name: str
    family_name: str
    organisation_name: str
    organisation_id: str | None
    department: str
    function: str
    addresses: list[Address]
    channels: list[Channel]
    note: str
    external_id: str | None
    active: bool
    merged_into_id: str | None
    anonymized_at: datetime | None
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str

    model_config = {"from_attributes": True}


class ContactPage(BaseModel):
    items: list[ContactOut]
    total: int


class ContactRef(BaseModel):
    id: str
    display_name: str
    kind: ContactKind


class MergeIn(BaseModel):
    source_ids: list[str] = Field(min_length=1, max_length=50)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=1024)


class VCardCardOut(BaseModel):
    number: int
    contact: ContactIn | None = None
    error: str | None = None
    duplicates: list[ContactRef] = []


class VCardPreviewOut(BaseModel):
    cards: list[VCardCardOut]


class VCardImportOut(BaseModel):
    created: int
    skipped: int
    errors: list[str]
    ids: list[str]


# --- Links (P108-S5) ---------------------------------------------------------------------

TargetKind = Literal["document", "folder", "case"]
LinkRole = Literal["sender", "recipient", "participant"]


class LinkIn(BaseModel):
    contact_id: str
    target_kind: TargetKind
    target_id: str = Field(min_length=1, max_length=128)
    role: LinkRole
    role_label: str = Field(default="", max_length=128)


class LinkOut(BaseModel):
    id: str
    contact: ContactRef
    target_kind: TargetKind
    target_id: str
    role: LinkRole
    role_label: str
    created_at: datetime
    created_by: str


class LookupIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=1000)


class LookupEntry(BaseModel):
    display_name: str
    active: bool


class TargetNamesIn(BaseModel):
    target_kind: TargetKind
    target_ids: list[str] = Field(max_length=1000)


class ImportEntry(BaseModel):
    role: LinkRole
    role_label: str = Field(default="", max_length=128)
    contact: ContactIn


class LinksImportIn(BaseModel):
    """Contacts received with a record (P108-S5b: xdomea `Kontakt`)."""

    target_kind: TargetKind
    target_id: str = Field(min_length=1, max_length=128)
    actor: str = Field(min_length=1, max_length=255)
    entries: list[ImportEntry] = Field(max_length=200)


class LinksImportOut(BaseModel):
    created: int
    matched: int
    linked: int
    errors: list[str]
