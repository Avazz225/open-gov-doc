from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class MappingRow(BaseModel):
    source_folder_id: str = Field(min_length=1, max_length=128)
    target_parent_id: str | None = Field(default=None, max_length=128)
    value: str | None = Field(default=None, max_length=512)

    @field_validator("target_parent_id", "value")
    @classmethod
    def _empty_is_none(cls, v: str | None) -> str | None:
        return v if v is None or v.strip() else None


class RunIn(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    attribute: str = Field(default="Federführung", min_length=1, max_length=128)
    renumber_on_conflict: bool = True
    mapping: list[MappingRow] = Field(min_length=1, max_length=20_000)


class RunOut(BaseModel):
    id: str
    name: str
    state: str
    attribute: str
    renumber_on_conflict: bool
    mapping: list[dict]
    problems: list[dict]
    counts: dict
    progress_percent: float
    copies_per_minute: float | None
    created_by: str
    created_at: datetime
    planned_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    approval_request_id: str | None
    error: str | None


class ItemOut(BaseModel):
    id: int
    kind: str
    object_id: str
    label: str
    source_folder_id: str
    new_parent_id: str | None
    value: str | None
    old_value: str | None
    state: str
    result: dict
    error: str | None
    updated_at: datetime


class ItemPage(BaseModel):
    total: int
    items: list[ItemOut]
