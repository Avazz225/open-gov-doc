from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "document-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    # Post-Roadmap Phase 39 Session 4 (ADR 0154) - the startup `ResourceNode`
    # backfill loop makes one HTTP round trip per document; a real
    # installation can have tens of thousands of rows (42,699 found live in
    # this project's own dev database), so a purely sequential loop was
    # measured to make startup take minutes. Bounded concurrency instead of
    # unbounded `asyncio.gather` (which would itself risk exhausting
    # permission-service's own connection pool, the same class of bug ADR
    # 0154 closed for query-service/reporting-service's unrelated fan-out).
    document_resource_backfill_concurrency: int = 50

    # Document Service does not hold any file content itself, but
    # instead exclusively talks to the Storage Service's HTTP API (3.6) - no
    # import of its internals, pure service-to-service communication.
    storage_service_base_url: str = "http://localhost:8005"

    # Since P3-S3: existence check of the folder (2.1) and/or
    # constraint validation of the attributes against the object type
    # (2.2/4.5) - both optional, only when `folder_id`/`object_type_id` are
    # set during creation.
    folder_service_base_url: str = "http://localhost:8008"
    # Form letters (P102-S5, ADR 0277): a case as context, contacts as a series.
    case_service_base_url: str = "http://localhost:8016"
    # Office properties (P108-S7): display names of `contact` attributes.
    contact_service_base_url: str = "http://localhost:8039"
    # Zeichnungsleiste on the export sheet (P109-S4b, ADR 0293).
    workflow_service_base_url: str = "http://localhost:8014"
    teamspace_service_base_url: str = "http://localhost:8032"
    form_letter_poll_interval_seconds: float = 3.0
    # Where the admin UI looks for template documents first (P102-S6) - the
    # same root folder the Office add-in's template library uses.
    form_letter_template_folder_name: str = "Vorlagen"
    # Storage quotas (P102-S7, ADR 0278): the regular recount.
    storage_quota_refresh_seconds: float = 300.0
    object_type_service_base_url: str = "http://localhost:8007"

    # Mandatory virus scan before an upload is released (10.3, ADR
    # 0010) - called synchronously before content/metadata are persisted.
    virus_scan_service_base_url: str = "http://localhost:8010"

    # P66-S1: `PUT /audit-trace-role-overrides/{role}` existence-checks the
    # role name against Keycloak realm roles before this session had no
    # such check at all (any free-text string was accepted).
    auth_service_base_url: str = "http://localhost:8003"

    # Timeout without activity after which an editing lock is
    # automatically considered expired (4.2) - no background sweep needed,
    # see repository.py.
    default_lock_timeout_seconds: float = 1800.0

    # Locked-document reminder (4.2, post-roadmap phase 30 session 4, ADR
    # 0111) - the first background sweep this lock feature has ever had
    # (see the comment above: expiry itself is still checked lazily, not
    # swept). `lock_reminder_threshold_seconds` deliberately sits far above
    # `default_lock_timeout_seconds`: a normal edit session renews the lock
    # well within its timeout, so only a lock nobody has touched for hours
    # is worth flagging as plausibly forgotten. Poll interval follows the
    # same coarse-is-fine idiom as `retention_poll_interval_seconds`.
    lock_reminder_threshold_seconds: float = 14400.0
    lock_reminder_poll_interval_seconds: float = 900.0

    # Paper items (P108-S6, ADR 0292 Decision 3): the value list whose keys
    # are the places a paper item can lie; the role told about an overdue
    # lending besides the borrower (the registry); how often the overdue
    # check runs and after how many days the reminder is repeated.
    paper_location_value_list: str = "Standorte"
    paper_overdue_role: str = "paper-registry"
    paper_overdue_poll_interval_seconds: float = 3600.0
    paper_overdue_repeat_days: int = 7

    # First genuine role check in the entire system (P5e-S2): only
    # principals whose `X-DMS-Roles` header injected by the gateway contains
    # this role may subsequently change an already assigned reference number
    # (attributes["Kennzeichen"]) - for everyone else it is read-only.
    kennzeichen_admin_role: str = "dms-admin"

    # Generic four-eyes-principle approval mechanism (4.3, P6-S4) -
    # force-unlock checks here whether approval is required, and creates an
    # approval request if needed instead of executing immediately.
    permission_service_base_url: str = "http://localhost:8004"

    # Which subjects document-service consumes (P6-S4) - the first
    # consumer of this service at all, previously a pure producer.
    # Force-unlock AND (since P7-S1) forced deletion react here to approved
    # approval requests, see consumer.py.
    subjects: list[str] = ["permission.approval.approved"]

    # Retention/legal hold/forced deletion (5.2/5.2a, since P7-S1) -
    # poll interval of `_retention_poll_loop` (main.py), same idiom as
    # workflow-service's `sla_poll_interval_seconds` (ADR 0020). Date-based
    # deadlines don't need minute-level resolution, default is coarse
    # accordingly.
    retention_poll_interval_seconds: float = 3600.0
    # Imported records whose retention ran out in the legacy system already
    # (P105-S3, ADR 0283): retention is set to the import plus this many days,
    # so they are reviewed instead of trashed by the next poll.
    import_expired_retention_grace_days: int = 90

    # Role with which document-service identifies itself to the
    # Storage Service when it deliberately bypasses an active governance-mode
    # lock in the course of a sanctioned forced deletion (5.1/5.2a) - must
    # match `storage-service`'s `governance_bypass_role` (default `dms-admin`
    # on both sides, independently configurable like `kennzeichen_admin_role`).
    governance_bypass_role: str = "dms-admin"

    # License limit block on new creations (concept 9.3, P9-S2):
    # "prevents new items until the limit is met again or the license is
    # extended" - existing documents/versions/restoration remain unaffected
    # (check only in `POST /documents`). Fail-open (TTL cache) if
    # license-service is unreachable, same convention as every other
    # cross-service cache in the project.
    license_service_base_url: str = "http://localhost:8023"
    license_limit_cache_ttl_seconds: float = 30.0

    # Sensor concept (10.1, P11-S1): document-service is one of the
    # two pilots (no full retrofit, see P11-S0 finding). Activation status
    # comes from `monitoring-service`.
    monitoring_service_base_url: str = "http://localhost:8026"
    sensor_sample_interval_seconds: float = 15.0

    # Public share link (4.2a, P14-S10): who may revoke a link
    # early without being its creator - same independently configurable
    # role-setting pattern as `kennzeichen_admin_role`/`governance_bypass_role`,
    # even though the default is identical.
    share_link_revoke_admin_role: str = "dms-admin"

    # Direct Office editing (post-roadmap feature, WebDAV edit
    # token): deliberately sized more generously than a share link (hours
    # instead of minutes) - an Office editing session makes WebDAV requests
    # (lock/read/cache/unlock) throughout the entire duration it is open,
    # not just once at the start.
    webdav_edit_token_ttl_hours: float = 8.0

    # Quarantine area (2.5/10.3, P15-S2): second, independent role
    # gate for `POST /documents/from-quarantine-release` (internal creation
    # path that deliberately does not trigger another virus scan) - the
    # virus-scan-service already checks the same release permission itself
    # (`quarantine_admin_role`), independently configurable like every other
    # role-setting pair in this project.
    quarantine_release_admin_role: str = "dms-admin"

    # PDF export with export history & combined folder export (post-roadmap
    # phase 28, ADR 0107): rendering-service builds the actual PDFs
    # (conversion/merge/TOC/bookmarks), audit-service is queried for a
    # document's `document.exported` history.
    rendering_service_base_url: str = "http://localhost:8011"
    # Re-anchoring annotations by their quote (P102-S2, ADR 0275).
    ocr_service_base_url: str = "http://localhost:8012"
    audit_service_base_url: str = "http://localhost:8002"

    # Same numeric value/rationale as archival-service's
    # `max_archival_attempts` (ADR 0078) - full-jitter backoff between
    # attempts, `failed_permanent` once exhausted.
    max_folder_export_attempts: int = 5
    folder_export_poll_interval_seconds: float = 30.0

    # Attribute-level pseudonymization vault (5.2, Post-Roadmap Phase 41
    # Session 2, ADR 0156) - a single AES-256 key (base64-encoded), same
    # "no fallback to a randomly generated key" principle as archival-
    # service's `archive_encryption_key` (ADR 0029): a random fallback
    # would change on every restart and permanently render already-
    # pseudonymized attributes unrecoverable.
    attribute_pseudonymization_key: str | None = None
