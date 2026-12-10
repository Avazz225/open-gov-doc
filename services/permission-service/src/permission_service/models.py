from datetime import datetime

from dms_db_base import make_declarative_base
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

Base = make_declarative_base("permission")


class ResourceNode(Base):
    """Generic node of a resource hierarchy (currently: folders).

    Not created by this service itself (with the exception of the root
    node), but kept in sync via structure events from the respective owner
    service (Folder Service, P3-S3) - see ``structure_consumer.py``.
    """

    __tablename__ = "resource_node"

    resource_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # `ondelete="CASCADE"` (Phase 51 Session 1) - a resource with descendants
    # (e.g. a folder whose still-trashed document has its own per-document
    # `ResourceNode` since ADR 0154/P39-S4) previously failed a plain
    # `session.delete()` in `structure_consumer.py` with an unhandled
    # `ForeignKeyViolationError`, leaving the parent's node dangling FOREVER
    # (JetStream redelivers the same failing event indefinitely, but the
    # underlying FK violation never resolves itself) - see that module's
    # docstring for the live-verified consequence this caused.
    parent_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("permission.resource_node.resource_id", ondelete="CASCADE"),
        nullable=True,
    )
    resource_type: Mapped[str] = mapped_column(String(64), default="folder")
    # Inheritance on/off (4.1) - False breaks the inheritance chain at this node.
    inherit: Mapped[bool] = mapped_column(Boolean, default=True)


class Role(Base):
    __tablename__ = "role"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    description: Mapped[str] = mapped_column(String(512), default="")
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)


class RoleAssignment(Base):
    __tablename__ = "role_assignment"
    __table_args__ = (
        UniqueConstraint(
            "principal_type", "principal_id", "role_id", "resource_id", name="uq_assignment"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    principal_type: Mapped[str] = mapped_column(String(16))  # "user" | "group"
    principal_id: Mapped[str] = mapped_column(String(128), index=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("permission.role.id"))
    resource_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("permission.resource_node.resource_id"), index=True
    )


class ScopeLock(Base):
    """Scope lock (4.7): temporarily locks a resource subtree for regular
    users, independent of the otherwise applicable RBAC rights - a standalone
    construct that overlays RBAC rather than modifying it. Never hard
    deleted (``released_at``/``released_by`` document the release), so the
    history remains auditable (5.3)."""

    __tablename__ = "scope_lock"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    resource_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("permission.resource_node.resource_id"), index=True
    )
    locked_by: Mapped[str] = mapped_column(String(128))
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # False (default) blocks only write access, True also blocks read access.
    blocks_read: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    released_by: Mapped[str | None] = mapped_column(String(128), nullable=True)


class ApprovalActionConfig(Base):
    """Four-eyes configuration per action type (4.3): "configurable per
    action type, not globally enforced" - if a row is missing for an action
    type, ``requires_approval=False`` applies implicitly (see
    ``repository.get_approval_config``)."""

    __tablename__ = "approval_action_config"

    action_type: Mapped[str] = mapped_column(String(128), primary_key=True)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    # Optional tightening of 4.3 into 4.6 (break-glass): if set, both the
    # initiator and the approver must hold this capability at the root
    # resource (in addition to the initiator != approver rule) - without
    # this, "any second person" (4.3) would be too weak for "two different
    # members of a permission group" (4.6).
    required_permission: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # P90-S3 (ADR 0247): the role whose holders are notified of a new request
    # of this type. Optional; without it, the holders of `required_permission`
    # are notified, and without that the holders of `approval.notify`. It
    # only decides who is told, not who may decide.
    recipient_role: Mapped[str | None] = mapped_column(String(128), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ApprovalRequest(Base):
    """Generic approval request (4.3): an action with the four-eyes flag
    active creates a row here instead of being executed immediately. After
    approval, this service does NOT execute the actual action itself, but
    publishes ``permission.approval.approved`` - the initiating service (or
    this service itself as a consumer of its own event, see
    ``approval_consumer.py``) executes the action based on ``payload``."""

    __tablename__ = "approval_request"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    action_type: Mapped[str] = mapped_column(String(128), index=True)
    initiated_by: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    approved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    rejected_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EffectivePermissionCache(Base):
    """Materialized cache (4.1). Since P95-S1d (ADR 0263) invalidated per
    principal where a change can only affect certain principals (role
    assignments to users or groups, group membership - see
    repository.invalidate_principals). Since P101-S4 a role's definition
    invalidates only its holders, and structure changes (move, delete,
    `inherit`) only their subtree (repository.invalidate_subtree, under the
    structure lock). Only the "everyone" group still clears everything
    (repository.invalidate_cache).

    ``generation`` (P84-S1, ADR 0239): the cache generation the entry was
    computed under. An entry only counts as a hit while it equals the
    current ``PermissionCacheGeneration.generation``. That closes the race
    where a recompute that started before a permission change commits its
    (now stale) row after the invalidating DELETE ran - the row survives,
    but carries an old generation and is ignored.
    """

    __tablename__ = "effective_permission_cache"

    principal_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    resource_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    roles: Mapped[list[str]] = mapped_column(JSON)
    permissions: Mapped[list[str]] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    generation: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # P95-S1d (ADR 0263): the principal's own generation the entry was
    # computed under, see `PrincipalCacheGeneration`. A hit needs both to
    # match.
    principal_generation: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


class PermissionCacheGeneration(Base):
    """Single-row counter (P84-S1, ADR 0239), bumped by every cache
    invalidation in the same transaction as the permission change itself.
    Readers take no lock: they read the current value before computing and
    stamp their cache row with it, see ``EffectivePermissionCache``."""

    __tablename__ = "permission_cache_generation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    generation: Mapped[int] = mapped_column(BigInteger, default=0)


class PrincipalCacheGeneration(Base):
    """Per-principal counter (P95-S1d, ADR 0263) next to the global one: a
    change that can only affect certain principals - a role assignment to a
    user, a group's assignments or members - bumps theirs instead of the
    global generation, so every other principal's cache stays warm. Same
    race argument as the global counter (ADR 0239): a reader reads both
    before computing, a cache entry counts only while both still match.
    No row means generation 0."""

    __tablename__ = "principal_cache_generation"

    principal_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    generation: Mapped[int] = mapped_column(BigInteger, default=0)


class Delegation(Base):
    """Delegation during absence (4.4a, P14-S11) - time-limited,
    scope-limited transfer of task handling from an absent person
    (``delegator_principal_id``) to a deputy (``deputy_principal_id``).
    Deliberately NOT an identity switch: the deputy continues to act under
    their own account - this record is only the basis for the permission
    check (``GET /delegations/check``, called by workflow-service when
    completing a task) and the "on behalf of" audit note (5.3), not a login
    mechanism. Never hard deleted (``revoked_at``/``revoked_by`` document the
    early termination), same pattern as ``ScopeLock`` above and
    document-service's ``ShareLink`` (P14-S10)."""

    __tablename__ = "delegation"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    delegator_principal_id: Mapped[str] = mapped_column(String(128), index=True)
    deputy_principal_id: Mapped[str] = mapped_column(String(128), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # None = no restriction on this dimension - if all three are None, the
    # "full takeover of all open tasks" (4.4a) applies. `scope_process_
    # definition_ids` is the only one of the concept-wording dimensions that
    # can actually be checked by today's consumer (workflow-service) without
    # an additional cross-service detour (process instances already carry
    # `process_definition_id` directly) - the other two fields are still
    # stored (concept wording "object types ... folder areas"), even though
    # they are not currently evaluated by any endpoint (see ADR 0048, "Open
    # Points").
    scope_object_type_ids: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    scope_process_definition_ids: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    scope_folder_resource_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # Post-Roadmap Phase 39 Session 4 (ADR 0154) - the fourth scope
    # dimension, closing the gap ADR 0121 itself named: an org-hierarchy
    # grant previously scoped only by `scope_process_definition_ids`
    # (the whole process-definition family, e.g. every "Bauantrag" case),
    # even though ADR 0144 gave cases their own real `ResourceNode` -
    # narrowing to the SPECIFIC case's own `resource_id` (its `id`, which
    # IS its `ResourceNode.resource_id`) is a strictly tighter scope than
    # the process-definition family alone. Exposed on `POST /delegations`
    # too (self-service), for the same reason `scope_folder_resource_ids`
    # already is - the underlying matching/storage is shared.
    scope_case_resource_ids: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # `None` for a self-service delegation (ADR 0048); one of "supervisor"/
    # "supervisor_chain"/"org_unit" for a row auto-created by
    # `create_org_hierarchy_grant` (ADR 0121) - added in Post-Roadmap Phase
    # 35 Session 1 (ADR 0143) so an admin can actually tell the two apart
    # (previously indistinguishable except by inspecting `scope_*_ids`'
    # shape, see ADR 0121's own "Consequences").
    grant_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Group(Base):
    """Admin-creatable groups (Post-Roadmap Phase 22 Session 2) - complement
    the hard-coded "everyone" group that has existed since Phase 19 Session 2
    (see ``repository.EVERYONE_*``) with real, admin-managed groups with
    explicit membership (``GroupMembership``). A role assignment to one of
    these groups (``RoleAssignment.principal_type="group"``,
    ``principal_id=<group.id>``) applies to every enrolled member, without
    having to assign the role to each individually - unlike "everyone"
    (implicit membership, no own row), every real group needs explicit
    ``GroupMembership`` rows, see ``repository._collect_effective_roles``.
    """

    __tablename__ = "group"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    description: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Post-Roadmap Phase 35 Session 1 (ADR 0143) - replaces the previous,
    # explicitly acknowledged (ADR 0120/0121) pragmatic stand-in for "the
    # organizational unit a principal belongs to" ("every group the
    # principal is in, unioned") with a real, admin-settable marker.
    # Default `False`: an existing installation's groups are all
    # general-purpose until an admin deliberately flags one, not implicitly
    # promoted.
    is_org_unit: Mapped[bool] = mapped_column(Boolean, default=False)
    # Directory groups (P105-S9, ADR 0284 Decision 3): `source="directory"`
    # for a group auth-service mirrors from the AD/LDAP directory, with the
    # directory's object GUID as `external_id`. Such a group is read-only
    # here (no manual members, no delete); its members follow the directory.
    # `in_directory=False`: gone from the directory (or the allow-list),
    # members removed, kept only because role assignments still point at it.
    source: Mapped[str] = mapped_column(String(16), default="local")
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    in_directory: Mapped[bool] = mapped_column(Boolean, default=True)


class MachinePrincipal(Base):
    """A Fachverfahren's service account (P105-S28, ADR 0287 Decision 1). It
    is not a member of the implicit "everyone" group: a machine client holds
    only the roles assigned to it, never the default-open rights people get.
    auth-service registers it when it creates the client and removes it on
    deletion."""

    __tablename__ = "machine_principal"

    principal_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    label: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GroupMembership(Base):
    __tablename__ = "group_membership"
    __table_args__ = (UniqueConstraint("group_id", "principal_id", name="uq_group_membership"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("permission.group.id"), index=True
    )
    principal_id: Mapped[str] = mapped_column(String(128), index=True)


class SupervisorAssignment(Base):
    """Org-hierarchy foundation (14.2, Post-Roadmap Phase 31 Session 9) - a
    principal's direct supervisor(s), prerequisite for P31-S10 (dynamic
    org-hierarchy-based access grants) and P31-S11 (supervisor/team task
    oversight view). Deliberately a DAG, not a tree: unlike
    ``ResourceNode``'s single-parent hierarchy, ``principal_id`` may have
    more than one ``supervisor_principal_id`` row (dotted-line/matrix
    reporting) - real org charts aren't always a strict tree. Cycle
    prevention happens in ``repository.create_supervisor_assignment`` (a
    cycle would make a principal its own indirect supervisor, corrupting
    ``get_supervisor_chain``'s upward union). Org units themselves are
    deliberately NOT a new concept here - P31-S10 resolves "the assignee's/
    creator's org unit" via the existing ``Group``/``GroupMembership``
    (Post-Roadmap Phase 22 Session 2) rather than a second, competing
    grouping mechanism."""

    __tablename__ = "supervisor_assignment"
    __table_args__ = (
        UniqueConstraint(
            "principal_id", "supervisor_principal_id", name="uq_supervisor_assignment"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    principal_id: Mapped[str] = mapped_column(String(128), index=True)
    supervisor_principal_id: Mapped[str] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SystemMaintenanceMode(Base):
    """System-wide emergency lock & maintenance mode (4.8, P6-S6) - singleton
    (fixed ``id=1``, same pattern as ``OcrConfig``/``GuardConfig`` in other
    services). Never deleted, only toggled - ``triggered_by``/``lifted_by``
    remain in place as an audit trail even after being lifted, until the
    next activation."""

    __tablename__ = "system_maintenance_mode"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    triggered_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lifted_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SeedStep(Base):
    """A one-time change to seeded data (P101-S3a): applied once and recorded,
    so an admin's later, deliberate change isn't undone on the next start.
    The project has no migration framework; this covers the rare case where a
    shipped default must change on running installations, e.g. a right that
    must leave the "everyone" role for security reasons."""

    __tablename__ = "seed_step"

    name: Mapped[str] = mapped_column(String(128), primary_key=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GuestPrincipal(Base):
    """A person of another tenant of the platform's shared realm holding a
    share here (P105-S48, ADR 0288 Decision 5). Like a machine client not a
    member of "everyone"; on top, it may only hold „Lesen" or „Bearbeiten" on
    folders and cases (never the root, never an admin role) and joins no
    group. auth-service registers it with the first share and removes it with
    the last."""

    __tablename__ = "guest_principal"

    principal_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    home_tenant: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SigningAuthorityRule(Base):
    """Who may give the Schlusszeichnung or the Billigung (P109-S3, ADR 0293
    Decision 2): per document object type (`None`: every type), the members
    of a role or an org unit/group by name. `reserved` marks a
    Zeichnungsvorbehalt: where a type has reserved rules, only they count.
    A type no rule names stays unrestricted."""

    __tablename__ = "signing_authority_rule"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    object_type_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # ["schlusszeichnen", "billigen"] or one of them.
    kinds: Mapped[list] = mapped_column(JSON)
    principal_type: Mapped[str] = mapped_column(String(16))  # role | group
    principal_name: Mapped[str] = mapped_column(String(256))
    reserved: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(1024), default="")
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
