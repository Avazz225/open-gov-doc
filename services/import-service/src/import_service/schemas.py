from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from import_service.mapping import MappingBody


class RunCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    # "path": a mounted share below DMS_IMPORT_ALLOWED_ROOTS; "upload": a ZIP
    # or files sent afterwards (`POST .../zip`, `PUT .../files`).
    source_kind: Literal["path", "upload", "cmis"]
    source_path: str | None = None
    source_system: str = Field(default="Dateiablage", min_length=1, max_length=128)
    # Optional for a delta run: the earlier run's target is used.
    target_folder_id: str | None = Field(default=None, min_length=1, max_length=128)
    mode: Literal["validate", "test", "production"] = "validate"
    # P105-S3: a saved mapping, or one given with the run (not both).
    mapping_id: str | None = None
    mapping: MappingBody | None = None
    # A delta run: the earlier production run whose records it continues.
    delta_of: str | None = None
    # P105-S5: a CMIS run's saved connection (`source_path` is then the
    # repository path, default "/"), and how a CMIS delta finds what changed:
    # the repository's change log, or a full walk compared by checksum (for
    # a repository whose change log can't be trusted).
    connection_id: str | None = None
    cmis_delta: Literal["changes", "compare"] = "changes"


class RunStart(BaseModel):
    # Starting a validated run for real switches it to "test" or
    # "production".
    mode: Literal["validate", "test", "production"] | None = None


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
    mapping_id: str | None = None
    test_folder_id: str | None = None
    delta_of: str | None = None
    approval_request_id: str | None = None
    notes: dict | None = None
    discarded_at: datetime | None = None
    connection_id: str | None = None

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
    rights_result: list | None = None
    details: dict | None = None
    updated_at: datetime

    model_config = {"from_attributes": True}


class UploadOut(BaseModel):
    files: int


class MappingIn(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4000)
    body: MappingBody = Field(default_factory=MappingBody)


class MappingOut(BaseModel):
    id: str
    name: str
    description: str | None
    body: dict
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime

    model_config = {"from_attributes": True}


class ConnectionIn(BaseModel):
    """A CMIS connection (P105-S5). `password` is write-only: left out on an
    update it stays, `clear_password` removes it."""

    name: str = Field(min_length=1, max_length=256)
    url: str = Field(min_length=1, max_length=2048, pattern="^https?://")
    binding: Literal["browser", "atompub"] = "browser"
    repository_id: str | None = Field(default=None, max_length=256)
    username: str | None = Field(default=None, max_length=256)
    password: str | None = Field(default=None, max_length=4096)
    clear_password: bool = False
    verify_tls: bool = True


class ConnectionOut(BaseModel):
    id: str
    name: str
    url: str
    binding: str
    repository_id: str | None
    username: str | None
    has_password: bool
    verify_tls: bool
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime
