from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("workflow")


class ProcessDefinition(Base):
    """An imported BPMN 2.0 process definition (2.2/7.1, P6-S1). Imported via
    BPMN XML upload, since P6-S8 also from the standalone Process
    Designer (`apps/process-designer`). Since P6-S8, ``name`` is the
    process family key, no longer globally unique - uniqueness now
    applies to ``(name, version)``: a repeat upload under the same
    ``name`` automatically creates the next version (see
    `repository.create_process_definition`) instead of being rejected
    with 409. A process instance always binds to a concrete, immutable
    version via ``process_definition_id`` - later new versions of the
    same family never retroactively affect already-running instances."""

    __tablename__ = "process_definition"
    __table_args__ = (
        UniqueConstraint("name", "version", name="ux_process_definition_name_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256))
    version: Mapped[int] = mapped_column(Integer, default=1)
    # The internal process ID from the BPMN XML itself (`<bpmn:process id="...">"`),
    # not the display name assigned here - needed again for every
    # `spiff_adapter.parse_bpmn` call at instance start.
    bpmn_process_id: Mapped[str] = mapped_column(String(256))
    bpmn_xml: Mapped[str] = mapped_column(Text)
    # Lane name -> {"group": name} | {"role": name} (P93-S1, ADR 0249): read
    # from the BPMN at upload; a bound lane restricts who may claim and
    # complete its tasks.
    lane_bindings: Mapped[dict] = mapped_column(JSON, default=dict)
    # Contains a circulation task (P93-S3): instances need a route.
    is_circulation: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DmnDefinition(Base):
    """An imported DMN 1.3 decision table (7.1, P14-S4). Same versioning
    pattern as ``ProcessDefinition`` (ADR 0027): ``name`` is the family
    key, a repeat upload under the same name automatically creates the
    next version.

    ``decision_id`` is the internal ``<decision id="...">`` from the DMN
    XML itself (extracted via ``spiff_adapter.parse_dmn``) - this is the
    actual key that a ``bpmn:businessRuleTask``'s ``camunda:decisionRef``
    references it by, not ``name`` (see `spiff_adapter.py`). Must be
    unique among the respective NEWEST versions of all families
    (`repository.create_dmn_definition`) - for every BPMN parse,
    SpiffWorkflow always loads only the newest version of each family
    into the same parser (see `repository.list_latest_dmn_xml`); two
    families with a colliding ``decision_id`` would no longer be
    distinguishable there."""

    __tablename__ = "dmn_definition"
    __table_args__ = (UniqueConstraint("name", "version", name="ux_dmn_definition_name_version"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256))
    version: Mapped[int] = mapped_column(Integer, default=1)
    decision_id: Mapped[str] = mapped_column(String(256))
    dmn_xml: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BusinessCalendar(Base):
    """Regional business calendar for SLA deadline calculation (7.1, P14-S5) -
    a named, freely maintainable list of non-working days (holidays) that a
    timer duration in a BPMN file can reference via the new `business_days(n,
    calendar_name)` function (see `spiff_adapter.py`). Weekends (Sat/Sun)
    ALWAYS count as non-working regardless of a specific calendar -
    `non_working_dates` contains only the ADDITIONAL, calendar-specific
    days (holidays). Deliberately NO versioning pattern, unlike
    `ProcessDefinition`/`DmnDefinition`: a calendar is continuously
    maintained reference data (e.g. adding new holidays each year), not
    immutable, versioned execution logic - normal update-in-place like
    `SensorConfig`/`ApprovalConfig`.

    `is_default`: at most ONE calendar may be `True` at a time
    (`repository.py` resets all others when a new default calendar is
    set) - used by `business_days(n)` WITHOUT an explicit `calendar_name`
    argument (installation-wide default, see Concept 7.1: "assignable to
    a process/an installation" - a calendar explicitly named in the BPMN
    file itself is the process assignment, this default is the
    installation assignment)."""

    __tablename__ = "business_calendar"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256), unique=True)
    non_working_dates: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProcessInstance(Base):
    """A running or completed execution of a process definition.

    ``workflow_state`` is the complete JSON blob produced by
    ``spiff_adapter.serialize()`` (ADR 0019: no separate, normalized task
    model - SpiffWorkflow already has the correct BPMN execution
    semantics, this module treats the blob as opaque and never touches it
    directly, only through ``spiff_adapter``).

    ``business_key``, like ``folder_id``/``object_type_id`` in other
    services, is an opaque cross-service reference (a ``case_id`` for
    every circulation-folder process, a ``document_id`` for the
    office-addin/libreoffice-addin "start workflow from this document"
    feature) without FK enforcement across service boundaries - genuinely
    unvalidated at creation time (P66-S2 briefly added a validation here,
    checking it against case-service/document-service via
    ``_resolve_business_key_scope``, but this broke case-service's own
    real case-creation flow - the case row is created only AFTER this
    call, so it could never resolve - as well as case-service's own test
    suite, which runs in-process with no real, reachable case-service to
    resolve against; reverted in P68-S1, see ``main.py``'s
    ``start_instance``). ``_resolve_business_key_scope`` remains, used for
    its original P32-S2 purpose at task-completion time, once the
    referenced case/document genuinely exists. Immutable for the life of
    the instance regardless.

    ``workflow_version`` (Phase 60 Session 3, ADR 0185) is a SQLAlchemy
    optimistic-concurrency version column (``__mapper_args__``,
    ``version_id_col``) protecting every read-modify-write of
    ``workflow_state``/``status`` - `complete_task`/`retry_instance`/
    `advance_timers` all deserialize the blob, run SpiffWorkflow engine
    steps (which can include a SYNCHRONOUS, potentially slow outbound
    HTTP call via ``taskType=connector_call``, see ``main._handle_
    connector_task``), then write the result back. Named distinctly from
    ``ProcessDefinition.version`` above (an unrelated, pre-existing field:
    BPMN process FAMILY versioning, not per-row optimistic concurrency) to
    avoid any confusion between the two."""

    __tablename__ = "process_instance"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    process_definition_id: Mapped[int] = mapped_column(
        ForeignKey("workflow.process_definition.id"), index=True
    )
    business_key: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16))  # "running" | "completed"
    workflow_state: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    workflow_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Whether the engine state holds a waiting timer (P95-S1b) - the SLA poll
    # loop only deserializes instances where this is not false. `None` means
    # "not yet indexed": rows from before P95-S1b, which the startup backfill
    # (`repository.backfill_ready_task_index`) fills in.
    waits_on_timer: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    __mapper_args__ = {"version_id_col": workflow_version}


class ReadyTask(Base):
    """Index of the ready user tasks per instance (P95-S1b) - a derived copy
    of what `spiff_adapter.ready_manual_tasks` reads from the opaque
    ``workflow_state`` blob (ADR 0019 stays: the blob is the truth). Kept in
    step by `repository._save_state`, the one place every state change goes
    through, so cross-instance reads (`GET /tasks`, the claim-expiry loop) no
    longer deserialize every running instance. ``position`` is the task's
    order within its instance's ready list; ``ready_since`` survives later
    saves while the task stays ready."""

    __tablename__ = "ready_task"
    __table_args__ = (
        UniqueConstraint("instance_id", "task_id", name="uq_ready_task_instance_task"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow.process_instance.id"), index=True
    )
    task_id: Mapped[str] = mapped_column(String(128))
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    lane: Mapped[str | None] = mapped_column(Text, nullable=True)
    # `extensions["taskType"]`, as a column so federated tasks are filtered in SQL.
    task_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extensions: Mapped[dict] = mapped_column(JSON)
    data: Mapped[dict] = mapped_column(JSON)
    ready_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # The instance's `created_at`, copied so `GET /tasks`' order (newest
    # instance first) is an index scan that stops after one page.
    instance_created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Who may work on the task while it is unclaimed (P95-S1f): a circulation
    # task's current route step (`principal`/`group`), otherwise its lane's
    # binding (`principal`/`group`/`role`); both `None` = anyone. Lets
    # `GET /tasks?eligible=me` filter in SQL. Kept by `_sync_ready_tasks`
    # and, for route edits, `refresh_responsible`.
    responsible_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    responsible: Mapped[str | None] = mapped_column(String(256), nullable=True)


class TaskClaim(Base):
    """Minimal task-claim mechanism (14.2/8, Post-Roadmap Phase 31 Session
    10, ADR 0121) - workflow-service had no assignee concept at all before
    this (ADR 0019 above: a "task" is a transient dataclass derived from
    the opaque ``workflow_state`` blob on every request, never its own
    persisted row). A claim is a deliberately minimal exception: a small
    side table keyed by the same ``(instance_id, task_id)`` pair
    ``complete_task`` already uses to address a specific task, recording
    who is currently working on it. Built as the prerequisite for the
    org-hierarchy access grant below (it needs a real assignee to resolve
    a supervisor/org-unit FROM). ADR 0121 originally scoped this out as "not
    a general task-assignment feature - no reassignment, no queueing, no
    notifications" - reassignment and an abandonment notification were
    added in Post-Roadmap Phase 35 Session 3 (ADR 0145), the "future
    session" ADR 0121 itself deferred to.

    ``granted_delegation_ids``/``grant_kind`` are populated only if an
    org-hierarchy access grant (see ``permission_client.
    create_org_hierarchy_grant``) was requested for this claim, so that
    releasing the claim or completing the task can revoke exactly those
    delegations again (``main.py``'s ``_revoke_claim_grants``) - "for the
    task's duration" ends when the claim ends, not only at the grant's
    backstop ``ends_at``."""

    __tablename__ = "task_claim"
    __table_args__ = (
        UniqueConstraint("instance_id", "task_id", name="uq_task_claim_instance_task"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow.process_instance.id"), index=True
    )
    task_id: Mapped[str] = mapped_column(String(128))
    principal_id: Mapped[str] = mapped_column(String(128))
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    grant_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    granted_delegation_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # Claim-abandonment notification (Post-Roadmap Phase 35 Session 3, ADR
    # 0145) - `None` until `_task_claim_expiry_poll_loop` sends the one-time
    # notice for THIS claim (reset to `None` implicitly on reassignment,
    # since reassignment deletes the old row and inserts a fresh one - the
    # new claimant starts with a clean abandonment window). Same
    # "sent once per current deadline" dedup shape as `DocumentLock.
    # reminder_sent_at` (ADR 0111).
    expiry_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FederationIdentity(Base):
    """This installation's own federation identity (7.4, P6-S9) -
    deliberately a single row with fixed ``id=1``, same singleton pattern
    as `signature-service`'s `InternalCa`. Created on the first start with
    a configured `Settings.federation_hub_base_url` (own RSA-2048 key
    pair, see `federation_crypto.py`) and reused idempotently thereafter -
    other installations encrypt payloads for us with `public_key_pem`,
    `private_key_pem` decrypts them again. Since P13-S4 (ADR 0039), the
    same key pair additionally serves as the cryptographic identity
    towards the Hub: every own call is signed with `private_key_pem`
    (`X-Installation-Signature`) instead of - as before - sending a Hub-
    issued `api_key` as a bearer token (that field is therefore removed).
    `hub_public_key_pem` is the Hub's public key retrieved once
    (trust-on-first-use, ADR 0028), used to verify incoming deliveries
    signed by the Hub."""

    __tablename__ = "federation_identity"

    id: Mapped[int] = mapped_column(primary_key=True)
    installation_id: Mapped[str] = mapped_column(String(128))
    private_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    public_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    hub_public_key_pem: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FederationConfig(Base):
    """This installation's version compatibility declaration (7.4, P13-S3) -
    deliberately its own row exportable/importable via `config-service`/7.3
    instead of a plain `Settings` field: 7.4 literally requires that this
    range be "part of the already-versioned configuration schema (7.3)"
    and "explicitly maintained with every release, not implicitly
    assumed" - before P13-S3 it lived exclusively in
    `Settings.installation_version`/`installation_min_compatible_peer_version`
    and was thus only changeable via a container restart, never reachable
    through the regular configuration import. Singleton row (``id=1``,
    same pattern as `FederationIdentity`), seeded from the `Settings`
    defaults on first access (backward-compatible)."""

    __tablename__ = "federation_config"

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(32))
    min_compatible_peer_version: Mapped[str] = mapped_column(String(32))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FederationTask(Base):
    """Link between a local manual task/local instance and a handover
    running on the Hub (7.4, P6-S9) - prevents double-dispatching the same
    `federated`/`federated_return` task (see
    `main.py._dispatch_pending_federation_tasks`) and, for an incoming
    (`direction="inbound"`) handover, records which
    `origin_installation_id`/`handover_id` a later `federated_return` task
    must send its result back to. ``task_id`` is still ``None`` for a
    purely inbound row (the new instance itself, before it has reached a
    `federated_return` task).

    Uniqueness applies to ``(handover_id, direction)``, not `handover_id`
    alone: normally a single installation sees a given `handover_id` from
    only one direction anyway (either it created it itself, or it
    receives it) - **except** for the self-loopback smoke test used in
    this session (an installation hands over to itself), where the same
    `handover_id` appears in the same database as both an `outbound` and
    an `inbound` row.

    ``process_instance_id`` is nullable since Post-Roadmap Phase 43 Session
    1 (ADR 0147/ADR 0159): an inbound row for the reserved
    `xdomea.case_handoff` process type never starts a local BPMN instance
    at all (it triggers an automatic archival-service import instead, see
    `main.py._handle_inbound_xdomea_handoff`) - there is genuinely no
    `ProcessInstance` for such a row to reference. Every other row (the
    entire pre-existing generic federation path) still always sets a real
    one."""

    __tablename__ = "federation_task"
    __table_args__ = (
        UniqueConstraint("handover_id", "direction", name="ux_federation_task_handover_direction"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    process_instance_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow.process_instance.id"), index=True, nullable=True
    )
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handover_id: Mapped[str] = mapped_column(String(36), index=True)
    direction: Mapped[str] = mapped_column(String(16))  # "outbound" | "inbound"
    origin_installation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CirculationStep(Base):
    """One entry of a circulation route (P93-S3, ADR 0249 Part A b). The
    shipped "Umlauf" template runs its single user task once per entry; the
    route lives here, not in the BPMN, so adding, removing or reordering
    future steps is a data change. ``status``: ``done`` | ``current`` (at most
    one per instance, the step the ready task stands for) | ``pending`` |
    ``removed`` (struck before it was reached) | ``recalled`` (was current,
    taken back and redirected). Rows are never deleted - the route's history
    stays visible."""

    __tablename__ = "circulation_step"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    instance_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("workflow.process_instance.id"), index=True
    )
    # Steps with the same position run in parallel (P109-S2, ADR 0293); the
    # route goes on when every one of them is closed.
    position: Mapped[int] = mapped_column(Integer)
    # mitzeichnen | votum | kenntnis | bearbeiten | billigen | schlusszeichnen
    # (`zeichnen` of routes from before P109 means schlusszeichnen), and
    # `ruecklauf` - the step that hands a refused route back to its initiator.
    kind: Mapped[str] = mapped_column(String(32))
    assignee_type: Mapped[str] = mapped_column(String(16))  # principal | group
    # A principal id, or a group's name (names, like lane bindings).
    assignee: Mapped[str] = mapped_column(String(256))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16))
    added_by: Mapped[str] = mapped_column(String(128))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Who finished, struck or recalled the step, and when.
    closed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    close_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The outcome of a closed step (P109-S2, ADR 0293 Decision 1), its Votum,
    # and the version of every document of the circulation folder at that
    # moment (`[{document_id, version_number}]`).
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    votum: Mapped[str | None] = mapped_column(Text, nullable=True)
    versions_seen: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # A `ruecklauf` step: the refused steps it hands back.
    refers_to: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Signing authority (P109-S3, ADR 0293 Decision 2): how a Schlusszeichnung
    # or Billigung was given - `i.A.` (by a rule) or `i.V.` (as deputy of
    # `acting_for`); `None` where no rule restricts the documents' types.
    signing_basis: Mapped[str | None] = mapped_column(String(8), nullable=True)
    acting_for: Mapped[str | None] = mapped_column(String(256), nullable=True)


class RoutePreset(Base):
    """A route preset (P109-S4b, ADR 0293 Decision 3): a named route an
    initiator starts a circulation from - e.g. parallel Mitzeichnung, then the
    Schlusszeichnung. ``steps`` are route entries whose ``assignee`` may be
    left empty for the initiator to fill in. Travels in configuration
    packages by ``name``."""

    __tablename__ = "route_preset"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    steps: Mapped[list] = mapped_column(JSON, nullable=False)
    updated_by: Mapped[str] = mapped_column(String(256), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
