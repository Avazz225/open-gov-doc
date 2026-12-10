from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "notification-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    # Dev default points to the mailpit container (infra/docker-compose.yml) - no
    # auth required. For real SMTP operation, set smtp_username/smtp_password.
    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_from_address: str = "noreply@dms.local"
    smtp_use_tls: bool = False
    smtp_username: str | None = None
    smtp_password: str | None = None

    # Retry/backoff (Post-Roadmap Phase 20 Session 3, ADR 0079) - same numeric
    # value as archival-service's `max_archival_attempts`/storage-service's
    # `max_replication_attempts`. Once exhausted, the notification switches to
    # `failed_permanent`.
    max_notification_attempts: int = 5

    # Poll interval of the new `_notification_retry_poll_loop` (main.py) -
    # significantly shorter than e.g. archival-service's
    # `archival_poll_interval_seconds` (hours), since retrying an email/webhook
    # delivery typically makes sense within seconds to minutes, not hours.
    notification_retry_poll_interval_seconds: float = 60.0

    # Which subjects the notification service consumes (P6-S2, since P6-S5 also
    # `auth.superuser.activated`, since P6-S6 additionally
    # `permission.maintenance_mode.activated`). Targeted instead of `workflow.>`/
    # `auth.>`/`permission.>`, since only selected events carry notification
    # semantics. Future producers (force unlock, deletion-deadline advance
    # notice, license expiry, ..., all mentioned elsewhere in the concept)
    # register here once actually wired up - see "Open Points" in
    # docs/services/notification-service.md.
    subjects: list[str] = [
        "workflow.task.escalated",
        "auth.superuser.activated",
        "permission.maintenance_mode.activated",
        # Federation Hub (7.4, P6-S9): notification to the target installation
        # for an incoming federated handover, see consumer.py.
        "workflow.federation.inbound_received",
        # Deletion reminder (5.2a, P7-S1) - a dedicated "document" stream
        # subject not previously consumed by this service, see consumer.py.
        "document.deletion.reminder",
        # Locked-document reminder (4.2, post-roadmap phase 30 session 4,
        # ADR 0111) - second subject on the "document" stream, hence its own
        # durable name (see `_SHARED_STREAM_DURABLE_OVERRIDES`), same
        # reasoning as `workflow.federation.inbound_received` above.
        "document.lock.reminder",
        # Overdue paper items (P108-S6, ADR 0292): the borrower and the
        # registry. Own durable name, see `_SHARED_STREAM_DURABLE_OVERRIDES`.
        "document.paper.overdue",
        # Deletion reminder for folders (5.2a, P7-S1b) - a dedicated "folder"
        # stream subject not previously consumed by this service. The first
        # subject of this service on the "folder" stream, so no second durable
        # name is needed (unlike `workflow.federation.inbound_received`).
        "folder.deletion.reminder",
        # License status changes (9.2, since P9-S1) - the three concrete,
        # explicitly named edge events from `license-service`'s poll loop,
        # see consumer.py.
        "license.limit_exceeded",
        "license.expiring_soon",
        "license.invalid",
        # Claim-abandonment notice (14.2/8, Post-Roadmap Phase 35 Session 3,
        # ADR 0145) - third subject on the "workflow" stream, own durable
        # name (see `_SHARED_STREAM_DURABLE_OVERRIDES`), same reasoning as
        # `workflow.federation.inbound_received` above.
        "workflow.task_claim.abandoned",
        # P93-S2 (ADR 0249 Part A c): administrative instance changes
        # (skip / send back / migrate) - notice to each affected claimant.
        # Own durable name, see `_SHARED_STREAM_DURABLE_OVERRIDES`.
        "workflow.instance.modified",
        # P109-S4 (ADR 0293): closed circulation steps - who has the folder
        # now. Own durable name, see `_SHARED_STREAM_DURABLE_OVERRIDES`.
        "workflow.route.step_closed",
        # Virus-hit notification to the uploader (10.3, Post-Roadmap Phase
        # 44 Session 4) - `virus-scan-service` already published this
        # unconditionally (both "clean" and "infected") since it was
        # built; this is the first-ever consumer. First (and only)
        # subject of this service on the "virus_scan" stream, so no
        # `_SHARED_STREAM_DURABLE_OVERRIDES` entry is needed.
        "virus_scan.completed",
        # Force-unlock feedback (4.2/4.3, P71-S1) - both already published
        # unconditionally by `document-service`'s consumer since P6-S4/P66-S3
        # (execution feedback channel), just never consumed here before.
        # Third/fourth subjects on the "document" stream, own durable names
        # (see `_SHARED_STREAM_DURABLE_OVERRIDES`), same reasoning as
        # `document.lock.reminder` above.
        "document.lock.force_released",
        "document.force_unlock.failed",
        # Replies to annotations (P102-S2, ADR 0275) - only those with a
        # `parent_id` notify; the consumer drops every other creation.
        "document.annotation.created",
        # Four-eyes approval lifecycle feedback (4.3, P71-S1) - the
        # initiator of an approval request previously had no way to learn
        # its outcome except by polling `GET /approval-requests/{id}`.
        # Second/third subjects on the "permission" stream, own durable
        # names.
        "permission.approval.approved",
        "permission.approval.rejected",
        # Storage-service alerting (3.6, P71-S1) - this service's first
        # ever event bus connection (a new "storage" stream), see
        # consumer.py.
        "storage.replication.failed_permanent",
        "storage.object_verify.mismatch",
        # Replica alarms (P87-S3, ADR 0241) on the "registry" stream.
        "registry.replicas.under",
        "registry.replicas.over",
        "registry.replicas.restored",
        # Sensor alerts (P88-S5, ADR 0245) on the "monitoring" stream.
        "monitoring.alert.raised",
        "monitoring.alert.resolved",
        # Follow-up reminders (P90-S1, ADR 0246) - the first subject of this
        # service on the "favorite" stream, so no durable override.
        "favorite.reminder.due",
        # Approver notification (P90-S3, ADR 0247) - fourth subject on the
        # "permission" stream, own durable name.
        "permission.approval.requested",
        # Watch subscriptions (P90-S4, ADR 0256) - second subject on the
        # "favorite" stream, own durable name.
        "favorite.watch.triggered",
    ]

    # Recipient of the optional security notification on break-glass
    # activation (4.6, P6-S5) and emergency shutdown (4.8, P6-S6).
    security_officer_email: str = "security@dms.local"

    # Recipient of the license status notifications (9.2, since P9-S1) - hard
    # coded, same rationale as `security_officer_email` (no recipient
    # resolution mechanism needed).
    license_admin_email: str = "license-admin@dms.local"

    # Recipient of storage-service alerting (3.6, P71-S1) - permanently-
    # failed replication/fixity mismatches carry no principal identity in
    # their payload at all (an object key/backend id, not a person), same
    # fixed-address rationale as `security_officer_email`/
    # `license_admin_email` above.
    storage_admin_email: str = "storage-admin@dms.local"

    # Recipient of registry-service's replica alarms (P87-S3, ADR 0241) -
    # a service type is not a person, same fixed-address rationale.
    operations_admin_email: str = "ops-admin@dms.local"

    # Retrofit P6-S6 (call authorization): recipient existence check for
    # `POST /notifications` against real auth-service accounts, via the
    # service-to-service `GET /users/service-directory` (capability
    # `service.user_lookup`, `X-DMS-Principal: notification-service`, see
    # `AuthServiceClient`). Since Phase 50 Session 2: no longer a `users-admin`
    # login (that was a real excess-privilege exposure - see
    # `docs/services/notification-service.md` "Open Points"), so no
    # credential settings needed any more either.
    auth_service_base_url: str = "http://localhost:8003"

    monitoring_service_base_url: str = "http://localhost:8026"

    # RBAC (Post-Roadmap Phase 38 Session 2) - `POST /notifications`
    # previously checked recipient existence but not caller permission at
    # all: any authenticated principal could trigger a notification to any
    # known user (a spam/abuse vector), see
    # docs/services/notification-service.md "Open Points".
    permission_service_base_url: str = "http://localhost:8004"

    # Rate limiting (Post-Roadmap Phase 38 Session 2, same session as the
    # RBAC fix above) - defense in depth against a misconfigured/fast-
    # cycling caller repeatedly notifying the same recipient, even after
    # the RBAC fix restricts callers to `notification.write` holders.
    # In-process (not Redis-backed like gateway-service's, ADR 0097) since
    # this service runs as a single instance, same rationale as
    # gateway-service's own pre-ADR-0097 design (ADR 0005).
    notification_rate_limit_max_per_recipient: int = 20
    notification_rate_limit_window_seconds: float = 60.0

    # Direct links (post-roadmap feature, Phase 27, ADR 0105): base URLs of
    # the frontend apps reachable from the BROWSER, so notification emails
    # can embed a clickable link straight to a resource. Same rationale as
    # auth-service's `keycloak_public_base_url` - this service only ever
    # talks to other services over the internal Compose network, which
    # knows nothing about the host-mapped ports a user's browser needs.
    # `None` until an installation explicitly sets one; unresolvable
    # link-building is skipped rather than emitting a broken URL.
    user_ui_public_base_url: str | None = None
    reviewer_ui_public_base_url: str | None = None
    admin_ui_public_base_url: str | None = None

    # SSRF guard escape hatch (Phase 61 Session 1, ADR 0186) - `_validate_
    # webhook_url` rejects loopback/private/link-local targets by default.
    # This project's OWN test suite deliberately uses a loopback address
    # (`http://127.0.0.1:1/nope`) as a "syntactically valid, guaranteed
    # unreachable" webhook target across several tests (same convention
    # `migration-service`'s `allow_loopback_peers` was built for, ADR
    # 0182). `False` in production; the docker-compose dev/test stack sets
    # this `True` explicitly, documented there as a test-only relaxation.
    allow_loopback_webhooks: bool = False
