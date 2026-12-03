"""The request an owner's `POST /odata/scan` accepts (P105-S34): a resolved
tree from integration-service, never SQL. Pydantic is imported here only,
so `query`/`sql` stay free of it."""

from __future__ import annotations

from pydantic import BaseModel, Field

from dms_odata.sql import MAX_SCAN_ROWS


class ScanRequest(BaseModel):
    filter: dict | None = None
    orderby: list[dict] = Field(default_factory=list, max_length=8)
    object_type_id: int | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=500, ge=1, le=MAX_SCAN_ROWS)


class ScanResponse(BaseModel):
    rows: list[dict]
    more: bool
