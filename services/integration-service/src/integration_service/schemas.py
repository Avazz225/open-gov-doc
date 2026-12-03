from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SubscriptionCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    event_types: list[str] = Field(min_length=1)
    description: str = Field(default="", max_length=500)
    scope_folder_id: str | None = None
    scope_object_type_id: int | None = None
    scope_case_id: str | None = None
    active: bool = True
    # An admin creates a subscription for a Fachverfahren's service account;
    # a client creating its own leaves it empty.
    owner_principal: str | None = None


class SubscriptionUpdate(BaseModel):
    url: str | None = Field(default=None, min_length=1, max_length=2000)
    event_types: list[str] | None = Field(default=None, min_length=1)
    description: str | None = Field(default=None, max_length=500)
    scope_folder_id: str | None = None
    scope_object_type_id: int | None = None
    scope_case_id: str | None = None
    active: bool | None = None


class SubscriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    owner_principal: str
    description: str
    url: str
    event_types: list[str]
    scope_folder_id: str | None
    scope_object_type_id: int | None
    scope_case_id: str | None
    active: bool
    paused_reason: str | None
    paused_at: datetime | None
    consecutive_failures: int
    previous_secret_expires_at: datetime | None
    created_by: str
    created_at: datetime
    updated_at: datetime
    pending_deliveries: int = 0
    last_delivery_status: str | None = None
    last_delivery_at: datetime | None = None


class SubscriptionCreated(SubscriptionOut):
    # Shown once, never again.
    secret: str


class SecretOut(BaseModel):
    secret: str
    previous_secret_valid_until: datetime | None


class DeliveryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    subscription_id: str
    event_id: str
    event_type: str
    status: str
    attempts: int
    is_test: bool
    next_attempt_at: datetime | None
    last_status_code: int | None
    last_error: str | None
    created_at: datetime
    finished_at: datetime | None


class AttemptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    attempted_at: datetime
    status_code: int | None
    error: str | None
    duration_ms: int
    response_excerpt: str | None


class DeliveryDetail(DeliveryOut):
    body: str
    attempts_log: list[AttemptOut]


class DeliveryPage(BaseModel):
    items: list[DeliveryOut]
    total: int


class EventTypeOut(BaseModel):
    name: str
    label: str
    object_type: str


class SubscriptionExport(BaseModel):
    """Config export (ADR 0287 Decision 4): everything but the secret."""

    owner_principal: str
    description: str
    url: str
    event_types: list[str]
    scope_folder_id: str | None = None
    scope_object_type_id: int | None = None
    scope_case_id: str | None = None
    active: bool = True
