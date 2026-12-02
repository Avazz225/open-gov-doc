from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("registry")


class ServiceInstance(Base):
    """A registered service instance (3.2a).

    ``instance_id`` is assigned by the registering service itself (e.g. a
    UUID per process lifetime) - a restart registers as a new instance, the
    old one becomes stale via ``last_heartbeat_at`` and disappears from the
    active routing table without requiring a separate cleanup process.
    """

    __tablename__ = "service_instance"

    instance_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    service_type: Mapped[str] = mapped_column(String(128), index=True)
    version: Mapped[str] = mapped_column(String(64))
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    health_endpoint: Mapped[str] = mapped_column(String(512))
    address: Mapped[str] = mapped_column(String(512))
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Drain mechanism (10.5/3.8, P10-S2): "active" accepts new requests,
    # "draining" no longer does (see gateway_service.upstream.InstanceResolver),
    # but keeps running untouched until the instance deregisters normally.
    # Set exclusively via POST /instances/{id}/drain - neither registration
    # (except for an actual new row) nor heartbeat change it.
    status: Mapped[str] = mapped_column(String(16), default="active")
    # Sensor catalog (10.1, P11-S1): purely a passed-through self-declaration
    # ("which sensors do I offer") - registry-service itself does not run
    # any sensor configuration/aggregation, that's done by `monitoring-service`
    # via GET /instances (which simply reads this field along with the rest).
    sensors: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # Logger catalog (P97-S1, ADR 0267), passed through like `sensors`.
    loggers: Mapped[list[str]] = mapped_column(JSON, default=list)
    # What the instance runs with (P101-S4), sent with every heartbeat:
    # `{"root": "INFO", "loggers": {...}}`. `None` until the first one.
    log_levels: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class BrandingConfig(Base):
    """Installation-level branding (7.3/8, P69-S2, ADR 0201) - product-name
    override, accent color, logo URL, all optional/nullable (unset means
    "use this build's static default"). Singleton row (``id=1``, same
    pattern as `workflow_service.models.FederationConfig`), seeded lazily
    on first access rather than at migration time. Deliberately its own DB
    row (not a `Settings` field) for the same reason `FederationConfig`
    is: it must be exportable/importable via `config-service`/7.3 and
    changeable without a container restart. Lives in `registry-service`
    (not a new service) because it co-locates naturally with the existing
    `GET /installation` identity endpoint - both describe "what is this
    installation," one machine-readable, one now also human-facing."""

    __tablename__ = "branding_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    accent_color: Mapped[str | None] = mapped_column(String(16), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AccessibilityConfig(Base):
    """What an installation's accessibility statement names (P105-S25,
    ADR 0286 Decision 5): the publishing body, the feedback contact (e-mail
    and/or URL, required by BITV 2.0 § 7 and the EU model statement), the
    conciliation body, and the date the operator last reviewed the
    statement. Singleton row like `BrandingConfig`, readable before login
    (every app's „Barrierefreiheit" page is linked from its login page)."""

    __tablename__ = "accessibility_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    publisher: Mapped[str | None] = mapped_column(String(300), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    contact_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    conciliation_body: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    conciliation_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    reviewed_on: Mapped[str | None] = mapped_column(String(10), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)


class ExpectedReplicas(Base):
    """Admin override of the expected replica range of one service type
    (P87-S2, ADR 0241 Decision 3). It wins over the Helm default from
    `Settings.expected_replicas_defaults`; deleting the row restores that
    default. `max_replicas` NULL means "no upper limit"."""

    __tablename__ = "expected_replicas"

    service_type: Mapped[str] = mapped_column(String(128), primary_key=True)
    min_replicas: Mapped[int] = mapped_column(Integer)
    max_replicas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(256))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReplicaAlarmState(Base):
    """The committed replica state of one service type plus a pending one
    that becomes committed after `replica_alarm_after_seconds` (P87-S2, ADR
    0241 Decision 4). Persisted, so a registry restart doesn't re-fire open
    alarms; the commit is a conditional UPDATE, so with several registry
    replicas only one publishes the transition."""

    __tablename__ = "replica_alarm_state"

    service_type: Mapped[str] = mapped_column(String(128), primary_key=True)
    state: Mapped[str] = mapped_column(String(16))
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    pending_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pending_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
