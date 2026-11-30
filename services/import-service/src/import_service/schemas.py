from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class RunCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    # "path": a mounted share below DMS_IMPORT_ALLOWED_ROOTS; "upload": a ZIP
    # or files sent afterwards (`POST .../zip`, `PUT .../files`).
    source_kind: Literal["path", "upload"]
    source_path: str | None = None
    source_system: str = Field(default="Dateiablage", min_length=1, max_length=128)
    target_folder_id: str = Field(min_length=1, max_length=128)
    mode: Literal["validate", "production"] = "validate"


class RunStart(BaseModel):
    # Starting a validated run for real switches it to "production".
    mode: Literal["validate", "production"] | None = None


class RunOut(BaseModel):
    id: str
    name: str
    source_kind: str
    source_path: str | None
    source_system: str
    target_folder_id: str
    mode: str
    state: str
    counts: dict
    unlisted_files: list[str]
    error: str | None
    created_by: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class ItemOut(BaseModel):
    id: int
    position: int
    kind: str
    source_id: str
    parent_source_id: str | None
    path: str
    name: str
    state: str
    target_id: str | None
    versions_total: int
    versions_loaded: int
    size_bytes: int
    error: str | None
    updated_at: datetime

    model_config = {"from_attributes": True}


class UploadOut(BaseModel):
    files: int
