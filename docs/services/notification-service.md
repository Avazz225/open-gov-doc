# notification-service

**Responsibility:** Notification Service (Concept 7.1) - email, in-app, and webhook notifications. Consumes `workflow.task.escalated` from `workflow-service` (SLA time monitoring, P6-S2) as well as, since P6-S5, `auth.superuser.activated` (break-glass security notification, 4.6), since P6-S6 `permission.maintenance_mode.activated` (emergency shutdown security notification, 4.8), since P6-S9 `workflow.federation.inbound_received` (Federation Hub, 7.4), since **P7-S1** `document.deletion.reminder` (deletion reminder, 5.2a, from `document-service`), since **P7-S1b** additionally `folder.deletion.reminder` (the same deletion reminder for folders, from `folder-service`), since **Post-Roadmap Phase 30 Session 4** additionally `document.lock.reminder` (locked-document reminder, 4.2, from `document-service`), since **Post-Roadmap Phase 35 Session 3** additionally `workflow.task_claim.abandoned` (abandoned-claim reminder, 14.2/8, from `workflow-service`), and additionally offers a generic `POST /notifications` that any service can call directly. Since **P6-S6**, this endpoint checks recipient existence against real `auth-service` accounts and remains deliberately reachable even during system-wide maintenance mode (needed for alerting itself) — see [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md). Since **Post-Roadmap Phase 30**, all notification use cases (11 since Post-Roadmap Phase 35 Session 3) can have their subject/body overridden per use case and/or recipient domain via configurable `EmailTemplate` rows — see [ADR 0111](../adr/0111-configurable-email-templates.md).

**Concept reference:** 7.1, 4.8
**Own Postgres schema:** `notification` (table `notification`)

## API

| Method | Path | Description |
|---|---|---|
| `POST` | `/notifications` | Send (`channel`: `email`\|`in_app`\|`webhook`, `recipient`, `subject`, `body`) - persists first, then attempts synchronous delivery. **Always `201`**, the actual result is in the `status` field (`sent`\|`failed`\|`failed_permanent`), no HTTP error code on failed delivery. **Since P6-S6**: for `channel` `email`/`in_app`, `recipient` is first checked against real `auth-service` accounts (`GET /users`) — `400` for an unknown recipient; `webhook` remains unchecked for identity (the target is a URL, not an identity). **Since Post-Roadmap Phase 38 Session 2**: requires `X-DMS-Principal` + `notification.write` (401/403, see "Authorization" below), and a per-recipient rate limit (`429` beyond `notification_rate_limit_max_per_recipient` within `notification_rate_limit_window_seconds`, defaults 20/60s). **Since Phase 61 Session 1** ([ADR 0186](../adr/0186-notification-service-retry-gate-and-webhook-ssrf-guard.md)): `channel="webhook"`'s `recipient` is validated as a safe target (`422` for a loopback/private/link-local/unresolvable address), see "Authorization" below |
| `GET` | `/notifications?recipient=&channel=&status=` | Filtered list — **since Phase 59 Session 1** requires `X-DMS-Principal` + `admin.notification_read` (401/403, see "Authorization" below); previously completely ungated |
| `GET` | `/notifications/{id}` | Detail - `404`. **Since Phase 59 Session 1** requires `X-DMS-Principal` + `admin.notification_read`, same as above |
| `POST` | `/notifications/{id}/retry` | Manual restart of a `failed_permanent` notification (since **P20-S3**, [ADR 0079](../adr/0079-notification-service-retry-backoff-failed-permanent.md)) — `404` for an unknown `id`, `409` if `status != "failed_permanent"`, otherwise an immediate renewed delivery attempt. **Since Phase 61 Session 1** ([ADR 0186](../adr/0186-notification-service-retry-gate-and-webhook-ssrf-guard.md)): requires `X-DMS-Principal` + `admin.notification_read` (401/403, same capability as the two `GET` endpoints above), previously completely ungated |
| `GET` | `/email-template-use-cases` | Configurable email templates (Post-Roadmap Phase 30, [ADR 0111](../adr/0111-configurable-email-templates.md)) - fixed catalog of the use cases `consumer.py` dispatches on (11 since Post-Roadmap Phase 35 Session 3), each with its known `{placeholder}`s |
| `GET` | `/email-templates?use_case=` | List configured `EmailTemplate` rows, optionally filtered |
| `PUT` | `/email-templates/{use_case}` | Upsert the catch-all row (`recipient_domain_pattern IS NULL`) for a use case |
| `PUT` | `/email-templates/{use_case}/by-domain/{domain}` | Upsert a domain-specific override row |
| `DELETE` | `/email-templates/{id}` | Remove a configured row - `404` for an unknown `id`; the affected `(use_case, domain)` falls back to the hardcoded default again |
| `GET` | `/healthz` | Health check |

## Data Model

`notification`: `id`, `channel` (`"email"`\|`"in_app"`\|`"webhook"`), `recipient` (heterogeneous per channel: email address / lane-name-or-user-identifier / webhook URL - deliberately a single generic field instead of three channel-specific columns), `subject`, `body`, `status` (`"sent"`\|`"failed"`\|`"failed_permanent"`, since **P20-S3**), `error` (nullable), `attempts` (integer, default 0, since **P20-S3**), `next_retry_at` (nullable, since **P20-S3**), `created_at`, `sent_at` (nullable).

`email_template` (Post-Roadmap Phase 30, [ADR 0111](../adr/0111-configurable-email-templates.md)): `id`, `use_case` (from a fixed catalog, `templates.EMAIL_TEMPLATE_USE_CASES`), `recipient_domain_pattern` (nullable, `NULL` = catch-all), `subject_template`/`body_template` (`{placeholder}` syntax, `str.format()`-rendered), `updated_at`. `UniqueConstraint(use_case, recipient_domain_pattern)`.

## Channels (`src/notification_service/delivery.py`)

- **Email**: SMTP via `aiosmtplib`, verified against the installed version (5.1.2) via `inspect`. Dev standard points to the `mailpit` container (`infra/docker-compose.yml`, web UI at `MAILPIT_UI_PORT`) - no auth needed. For real SMTP operation, set `smtp_username`/`smtp_password`/`smtp_use_tls`.
- **In-app**: pure persistence, immediately `status="sent"`. No UI this session (querying only via `GET /notifications`) - Concept 7.1 names in-app as a channel, a UI display is not part of P6-S2. Never retry-capable (no real delivery step, cannot fail).
- **Webhook**: HTTP POST via `httpx` to the URL passed as `recipient`, JSON payload `{"subject": ..., "body": ...}`, timeout 5s.

The FIRST delivery attempt still happens **synchronously** when the record is created (fast response in the normal case), the result lands directly on the same record. **Since Post-Roadmap Phase 20 Session 3** ([ADR 0079](../adr/0079-notification-service-retry-backoff-failed-permanent.md)), a failure for `email`/`webhook` is no longer immediately terminal: `status` stays `"failed"` (retry-capable) with increasing `attempts` and a `next_retry_at` set via full-jitter backoff (`libs/dms-retry`), which a new, standalone `_notification_retry_poll_loop` (interval `notification_retry_poll_interval_seconds`, default 60s) works through — delivery itself remains synchronous/inline, only the RETRY runs asynchronously, so as not to block the NATS handler. Only after `max_notification_attempts` (default 5) unsuccessful attempts does `status` switch to the real terminal status `failed_permanent`, from which `POST /notifications/{id}/retry` allows an immediate manual restart.

## `workflow.task.escalated` consumer (`src/notification_service/consumer.py`)

Subscribes **specifically** to `workflow.task.escalated` (not `workflow.>` - `workflow.instance.*`/`workflow.task.completed` have no notification semantics). Per event:

1. **Always** creates an in-app notification (`recipient` = `lane` value from the event payload, otherwise `"unassigned"` - no role resolution without RBAC, see "Open Points").
2. **Additionally** creates an email notification if the payload contains an `escalation_email` value (an opaque, unvalidated process datum from `initial_data` at instance start, convention like `business_key` in `workflow-service`).

After each delivery, `notification.sent`/`notification.failed` is published.

## `auth.superuser.activated` consumer (since P6-S5, 4.6)

Second branch of the same `consumer.py` handler, dispatching on `event.event_type` instead of on payload fields (unlike the SLA branch, which needs no own `event_type` comparison since only one subject was consumed so far). Creates a **single** email notification to `settings.security_officer_email` (fixed configuration, no recipient resolution mechanism needed as with `escalation_email`) — implementation of the security notification described in 4.6 as "optional" on break-glass activation.

## `permission.maintenance_mode.activated` consumer (since P6-S6, 4.8)

Third branch of the same `consumer.py` handler, identical dispatch principle to the break-glass branch — creates a single email notification to `settings.security_officer_email` ("system-wide emergency lock triggered"). This consumer continues to run unchanged **even while system-wide maintenance mode itself is active** — the service is deliberately not part of the gateway blockade for this reason (see below), otherwise it could not deliver exactly the alerting that 4.8 requires for its own activation.

## `workflow.federation.inbound_received` consumer (since P6-S9, 7.4)

Fourth branch of the same `consumer.py` handler — notification of the target installation on an incoming federated handover via the Federation Hub (see `docs/services/workflow-service.md` "Federation"). Same `notify_email` pattern as the SLA branch: always an in-app notification (recipient `"unassigned"`, since there is no lane name for a process freshly started from outside), plus an email if the sending side supplied a `notify_email` process datum.

## `document.deletion.reminder` consumer (since P7-S1, 5.2a)

Fifth branch of the same `consumer.py` handler, own stream subject (`"document"`, see `settings.subjects`) — no collision risk with the previous `workflow.>` subjects, since this is its own stream. Same `notify_email` pattern as the federation branch: **always** an in-app notification (recipient `"unassigned"` — no role/user resolution, the same deliberate simplification pattern as everywhere else in this service), plus an email if the event contains an optional `notify_email` field (`Document.reminder_notify_email`, supplied by the caller when setting the retention, otherwise no email). Triggered by `document-service`'s `_retention_poll_loop` once a document is due for deletion within the configured lead time (`RetentionConfig.reminder_lead_days`) (see `docs/services/document-service.md` "Retention & Legal Hold").

**Real bug found and fixed**: `workflow.federation.inbound_received` shares the `"workflow"` stream with the already existing `workflow.task.escalated` (P6-S2). A durable JetStream consumer name is unique per **stream**, not per subject — a second `subscribe()` call with the same durable name `"notification-service"` but a different filter subject on the same stream fails with `"consumer is already bound to a subscription"` (reproducible on every restart/test run). Fix in `start_consuming()`: the new subject gets its own, second durable name (`"notification-service-federation"`) — the three already existing subjects keep their original name (no redelivery of their previous history).

## `folder.deletion.reminder` consumer (since P7-S1b, 5.2a)

Sixth branch of the same `consumer.py` handler, 1:1 the same pattern as `document.deletion.reminder` (see above), just `folder-service`'s `name` field instead of `title` in the payload. Own, previously unconsumed `"folder"` stream subject by this service — since this is the **first** subject of this service on this stream, (unlike `workflow.federation.inbound_received`) **no** second durable name was needed; the bug described above did not occur here in the first place.

## `license.*` consumers (since P9-S1, 9.2)

Three further branches of the same `consumer.py` handler (`license.limit_exceeded`/`license.expiring_soon`/`license.invalid`), 1:1 the same pattern as `_handle_maintenance_mode_activated` — fixed `settings.license_admin_email` address, no recipient resolution mechanism. Since all three subjects share the new `"license"` stream (unlike `document.deletion.reminder`/`folder.deletion.reminder`, which were each the **first** subject of their stream), **each** needed its own durable name (`notification-service-license-limit-exceeded`/`-expiring-soon`/`-invalid`) — the same durable name for multiple filter subjects on the same stream fails with "consumer is already bound to a subscription," the same restriction that had already required a second durable name for `workflow.federation.inbound_received`.

## Recipient existence check (`POST /notifications`, since P6-S6, 4.8 retrofit)

New, thin `auth_client.py`: `recipient_exists(recipient, channel)` — for `channel="webhook"` always `True` (the target is a URL, not an identity), otherwise `GET /users/service-directory` at the Auth Service and comparison against `username`/`email`. **Since Phase 50 Session 2**: previously authenticated as the technical account `users-admin` (`POST /login` on every call) — a real excess-privilege exposure, since `users-admin` is a full domain-admin account (user CRUD + AD-group→role mapping control) used here only for a read-only lookup. Now asserts a fixed service identity instead (`X-DMS-Principal: notification-service`, same pattern `signature-service` already used against `document-service`), gated by a new, narrow, service-only capability (`service.user_lookup`, seeded role `service-user-lookup` in `permission-service`) — no login round-trip, no credential settings, no third technical account. `POST /notifications` rejects an unknown recipient for `email`/`in_app` with `400` **before** `repository.create_and_send` is called — the `workflow.task.escalated` consumer and the two security notification consumers (`auth.superuser.activated`, `permission.maintenance_mode.activated`) continue to call `repository.create_and_send` directly, not via this HTTP endpoint, and are therefore unaffected by the check (see "Recipient resolution" in Open Points).

## Reachability during maintenance mode (4.8, since P6-S6)

`notification-service` is **deliberately not** in the gateway allow-list for maintenance mode, but is also not affected by it: the gateway lock only blocks *proxied* requests to backends from outside; `notification-service` itself receives its emergency shutdown alert via NATS (see above), not via a proxied HTTP call. `POST /notifications` called directly on the gateway would be blocked like any other endpoint during an active lock — only the internal event consumption remains functional in every case. See [ADR 0024](../adr/0024-not-shutdown-gateway-enforced.md) for the full rationale.

## Public frontend base URLs & direct links (Post-Roadmap Phase 27, ADR 0105)

Three new nullable settings — `user_ui_public_base_url`, `reviewer_ui_public_base_url`,
`admin_ui_public_base_url` (`DMS_USER_UI_PUBLIC_BASE_URL` etc.) — hold the
browser-reachable base URL of each frontend app, mirroring auth-service's
`keycloak_public_base_url` (ADR 0062). `notification_service/links.py`'s
`build_resource_link(base_url, resource_type, resource_id)` builds a direct
link into a resource per Phase 29's URL scheme (`?document=`/`?folder=`/
`?instance=`), returning `None` (link-building skipped) when the relevant
base URL isn't configured.

**Wired into three handlers (Post-Roadmap Phase 29 Session 5, [ADR 0109](../adr/0109-direct-link-url-scheme.md))** — the ones that already had a concrete, addressable resource reference at hand: `_handle_task_escalated` (`event.subject` = instance ID → `reviewer_ui_public_base_url`), `_handle_deletion_reminder` (`event.subject` = document ID → `user_ui_public_base_url`), `_handle_folder_deletion_reminder` (`event.subject` = folder ID → `user_ui_public_base_url`). Each appends `\n\n<Label>: <link>` to the email body only when the relevant base URL is configured — unconfigured installations see the exact same body as before this session. The remaining handlers (break-glass, license, maintenance mode) have no single addressable DMS resource to link to and were left unchanged. Phase 30's `{link}` email template placeholder still reuses `build_resource_link()` directly.

## `document.lock.reminder` consumer (Post-Roadmap Phase 30 Session 4, 4.2, [ADR 0111](../adr/0111-configurable-email-templates.md))

Tenth branch of the same `consumer.py` handler, second subject on the `"document"` stream (own durable name `notification-service-lock-reminder`, same reasoning as `workflow.federation.inbound_received`). Triggered by `document-service`'s new `_lock_reminder_poll_loop` once a `DocumentLock` has sat unrenewed longer than `lock_reminder_threshold_seconds` (default 4h). Unlike the deletion reminders, there is no separate `notify_email` concept here — the lock's own `locked_by` (the person who most plausibly forgot about it) is directly the in-app recipient, and (when it happens to resolve to a real email address via a configured `EmailTemplate`'s domain matching) the email target too. Payload: `{title, locked_by}` (document ID is `event.subject`).

## `workflow.task_claim.abandoned` consumer (Post-Roadmap Phase 35 Session 3, 14.2/8, [ADR 0145](../adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md))

Third subject on the `"workflow"` stream (after `workflow.task.escalated` and `workflow.federation.inbound_received`), own durable name `notification-service-task-claim-abandoned` (same reasoning as the other shared-stream overrides above). Triggered by `workflow-service`'s new `_task_claim_expiry_poll_loop` once a `TaskClaim` has sat unrenewed longer than `claim_abandonment_threshold_hours` (default 72h) — the notification half of the feature [ADR 0121](../adr/0121-dynamic-org-hierarchy-access-grants-task-claim-and-delegation-reuse.md) scoped out ("no notifications"). Same shape as the `document.lock.reminder` handler above: a single in-app nudge to the claim holder (`event.payload.principal_id`), no separate `notify_email` concept. Payload: `{task_id, task_name, principal_id, business_key}` (process instance ID is `event.subject`) — carries a direct link to the "Vorgang" detail view in `reviewer-ui` when `reviewer_ui_public_base_url` is configured (same `build_resource_link()` mechanism as `_handle_task_escalated`).

## Force-unlock, four-eyes approval lifecycle & storage alerting consumers (P71-S1)

Six new branches of the same `consumer.py` handler, closing most of the "logs only" alerting retrofit named in Open Points below:

- **`document.lock.force_released`**/**`document.force_unlock.failed`** — third/fourth subjects on the `"document"` stream (own durable names, same reasoning as `document.lock.reminder` above). Both events already existed unconditionally since P6-S4/P66-S3 (`document-service`'s own execution-feedback channel for its force-unlock consumer), just never consumed here before. `.force_released` (success) notifies `original_locked_by` (payload's `original_locked_by`/`released_by`/`reason`) — the person whose lock was pulled, not the approver who requested it. `.failed` notifies `released_by` (payload's `released_by`/`reason`) — the approver whose already-approved request could not actually be executed, closing the exact gap ADR 0022's own "Consequences" section named ("no execution feedback channel... a failed force-unlock is only logged locally"). Both in-app only.
- **`permission.approval.approved`**/**`permission.approval.rejected`** — second/third subjects on the `"permission"` stream (own durable names). `permission-service` has always published both unconditionally; the initiator of an approval request previously had no way to learn its outcome except by polling `GET /approval-requests/{id}` directly. Recipient = payload's `initiated_by`, in-app (since P98-S2 not when `rejected_by == initiated_by`, a withdrawal), payload also carries `action_type`/`approved_by`|`rejected_by`/`reason`/`request_id` (note: `request_id` comes from the payload, NOT `event.subject` — `permission-service`'s own `publish_event` never sets a subject, unlike `document-service`'s).
- **`storage.replication.failed_permanent`**/**`storage.object_verify.mismatch`** — `storage-service`'s first ever event bus connection (a new `"storage"` stream; first subject needs no durable override, second one does). Permanently-failed replication and fixity mismatches were "logged instead of alerted" before this (see `docs/services/storage-service.md`) — an already-real operational pain point (30,410 orphaned rows once needed manual SQL cleanup). Neither payload carries any principal identity (an object key/backend id, not a person) — both go to the fixed `storage_admin_email` address, same pattern as `security_officer_email`/`license_admin_email`.

## Replica alarm consumers (P87-S3, [ADR 0241](../adr/0241-service-instance-replacement-and-expected-replicas.md))

`registry.replicas.under`, `.over` and `.restored` are on the `"registry"` stream, each with its own
durable name (`notification-service-replicas-*`), because they share the stream with each other and
with `registry.instance.*`.
- **One mail per event** to the fixed `operations_admin_email` (`DMS_OPERATIONS_ADMIN_EMAIL`, default
  `ops-admin@dms.local`). A service type is not a person, the same pattern as `storage_admin_email`.
  registry-service already debounces and publishes each transition once, so there is no extra rate
  limiting here.
- **Subjects:** "Zu wenige Instanzen: <type>" (also for a vanished type, whose body then says "keine
  erreichbare Instanz"), "Zu viele Instanzen: <type>" and "Wieder in Ordnung: <type>". `restored` closes
  the loop.
- **Placeholders** for configurable templates: `service_type`, `reachable`, `expected` ("2 bis 3",
  "mindestens 2", a single number), `state`, `previous_state`.
- **Live-verified:** an expectation of 2–3 for ocr-service (1 reachable) mailed ops-admin after the
  debounce, and resetting it mailed "Wieder in Ordnung".

## Sensor alert consumers (P88-S5, [ADR 0245](../adr/0245-sensor-alerting-thresholds-downtime-and-notification.md))

`monitoring.alert.raised` and `.resolved` are on the `"monitoring"` stream, each with its own durable
(`notification-service-alert-*`), because audit-service consumes `monitoring.>` too.
- **One mail per event** to `operations_admin_email`, the same mailbox as the replica alarms.
  monitoring-service already applies repeat counts and downtime windows.
- **Subjects:** "Warnung: <rule>"/"Fehler: <rule>", and "Wieder in Ordnung: <rule>".
- **Body:** the sensor with its filter, the value, the level since when, and the thresholds in words
  ("Warnung über 80, Fehler über 95").
- **Placeholders:** `name`, `sensor`, `filter`, `value`, `level`, `since`, `thresholds`,
  `previous_level`.

## Approver notification consumer (P90-S3, [ADR 0247](../adr/0247-approver-notification-and-role-based-recipients.md))

`permission.approval.requested` (durable `notification-service-approval-requested`, fourth subject on
the `"permission"` stream) carries the recipients permission-service resolved.
- **Lookup:** each principal id is mapped through auth-service's `/users/service-directory`
  (`AuthServiceClient.directory_by_id`).
- **Delivery:** in-app under the user name and a mail to the address when there is one. An id without an
  entry (a technical account) gets the in-app message under its id; a failed lookup sends in-app only.
- **Template** `permission.approval.requested` (placeholders `action_type`, `initiated_by`, `request_id`,
  `link`, `recipient_name`).
- **Fallback text:** subject "Freigabe erbeten: <action type>", with a link to the reviewer-ui's
  `/approvals/`.

## Watch consumer (P90-S4, [ADR 0256](../adr/0256-watch-subscriptions-in-favorite-service.md))

`favorite.watch.triggered` (durable `notification-service-watch-triggered`, second subject on the
`"favorite"` stream).
- **Delivery:** in-app to the watcher and a mail when the account has an address, like follow-up
  reminders.
- **Template:** `favorite.watch.triggered` (placeholders `change`, `object_type`, `object_id`, `title`,
  `changed_by`, `link`).
- **Fallback subject:** "Beobachtet: <Objekt> – <Änderung>".
- **Link:** the new document for "neues Dokument", the watched object otherwise, none for a deletion.

## Annotation reply consumer (P102-S2, [ADR 0275](../adr/0275-document-annotations.md))

- **Subject:** `document.annotation.created` on the "document" stream, own durable name
  `notification-service-annotation-reply`.
- **Who:** only a reply (`parent_id`) by someone else notifies the author of the annotation
  (`root_author`, a principal id), in-app. A new annotation or a reply to oneself notifies nobody.
- **Template:** use case `document.annotation.reply` (`document_id`, `replier`, `page`, `link`). The
  event carries no text, so neither does the notification.

## Follow-up reminder consumer (P90-S1, [ADR 0246](../adr/0246-follow-up-reminders-in-favorite-service.md))

`favorite.reminder.due` (the first subject of this service on the `"favorite"` stream, default durable)
comes from favorite-service's due poll.
- **In-app:** a notification to the owner's user name.
- **E-mail:** sent when the account has an address. `AuthServiceClient.email_for` reads auth-service's
  `GET /users/service-directory`; a failed lookup keeps the in-app message and skips the mail.
- **Template:** use case `favorite.reminder.due`, placeholders `note`, `object_type` (German label),
  `object_id`, `due_at`, `user`, `link`.
- **Fallback text:** subject "Wiedervorlage: <note>" (or the object type), the note, and the direct link.
  `case` links (`?case=`) are new and read by the user-ui from P90-S2 on.

## Configurable email templates (Post-Roadmap Phase 30, [ADR 0111](../adr/0111-configurable-email-templates.md))

`src/notification_service/templates.py` adds `EmailTemplate`-backed subject/body overrides for **most** `consumer.py` use cases (17 since P71-S1 added six more, see above — `virus_scan.completed` remains the one dispatch branch with no registered use case, a pre-existing gap this session didn't chase). `resolve_template(session, use_case, recipient)` tries an exact `(use_case, domain-of-recipient)` row, then the `(use_case, NULL)` catch-all row, then returns `None`. `consumer.py`'s new `_render_or_fallback()` helper wraps every handler's notification-send call: `None` → the handler's original hardcoded subject/body, unchanged from before this feature (guaranteeing zero behavior change for any installation that has never configured a template); a resolved template's `render_template()` (`str.format()`-based) either substitutes cleanly or raises `UnknownPlaceholderError` on a typo'd placeholder, in which case the fallback is used and a warning logged — a misconfigured template can never cause a broken/half-rendered email to actually be sent. Resolution runs **per notification, not per event**: an event producing both an in-app and an email notification (e.g. `workflow.task.escalated`) resolves separately per channel's own recipient, so a domain-specific override can legitimately change only the email wording, not the in-app one (which almost never carries an `"@"` recipient and therefore only ever matches a catch-all row). `GET /email-template-use-cases` exposes the fixed catalog (with each use case's known placeholders) for the admin-ui form (`apps/admin-ui/src/app/email-templates/`, `EmailTemplates.tsx`) - deliberately a closed catalog rather than free text, since it mirrors `consumer.py`'s actual fixed set of dispatch branches (see ADR 0111 for the full rationale against `ApprovalActionConfig`'s open free-text `action_type`).

**Authorization (Post-Roadmap Phase 38 Session 3)**: `PUT /email-templates/{use_case}`, `PUT /email-templates/{use_case}/by-domain/{domain}`, and `DELETE /email-templates/{id}` previously had no permission check at all. All three now require `X-DMS-Principal` + the new capability `admin.notification_config` (role `domain-admin-notification`) — deliberately a SEPARATE domain from P38-S2's own `notification.write`: that one governs who may TRIGGER a single notification (a one-off action), this one governs who may change the wording every FUTURE notification of a given use case is sent with (an installation-wide configuration change). `GET /email-templates`/`GET /email-template-use-cases` remain ungated. See [ADR 0148](../adr/0148-admin-ui-authorization-full-alignment.md).

## Events

**Published** (stream `notification`, `ensure_stream=True`):

| event_type | payload |
|---|---|
| `notification.sent` | `{channel, recipient}` |
| `notification.failed` | `{channel, recipient, error}` |

**Consumed** (`durable="notification-service"`, except where noted): `workflow.task.escalated` (from `workflow-service`), since P6-S5 additionally `auth.superuser.activated` (from `auth-service`), since P6-S6 additionally `permission.maintenance_mode.activated` (from `permission-service`, see `docs/services/permission-service.md`), since P6-S9 additionally `workflow.federation.inbound_received` (from `workflow-service`, see `docs/services/workflow-service.md` "Federation"), since **P7-S1** additionally `document.deletion.reminder` (from `document-service`, own `"document"` stream subject, see above), since **P7-S1b** additionally `folder.deletion.reminder` (from `folder-service`, own `"folder"` stream subject, see above), since **P9-S1** additionally `license.limit_exceeded`/`license.expiring_soon`/`license.invalid` (from `license-service`, each with its own durable name `notification-service-license-*`, see above), since **Post-Roadmap Phase 30 Session 4** additionally `document.lock.reminder` (from `document-service`, second `"document"` stream subject, own durable name `notification-service-lock-reminder`, see above), since **Post-Roadmap Phase 35 Session 3** additionally `workflow.task_claim.abandoned` (from `workflow-service`, third `"workflow"` stream subject, own durable name `notification-service-task-claim-abandoned`, see above), since **Phase 44 Session 4** additionally `virus_scan.completed` (from `virus-scan-service`, the first — and so far only — subject on the `"virus_scan"` stream, no extra durable name needed; fires for both `"clean"` and `"infected"` results, only the latter actually creates a notification — `created_by` is the in-app recipient, `document_id` is usually `None` for a real hit since no document exists yet at that point), since **P71-S1** additionally `document.lock.force_released`/`document.force_unlock.failed` (from `document-service`, third/fourth `"document"` stream subjects, own durable names), `permission.approval.approved`/`permission.approval.rejected` (from `permission-service`, second/third `"permission"` stream subjects, own durable names), and `storage.replication.failed_permanent`/`storage.object_verify.mismatch` (from `storage-service`, its first ever event bus connection, a new `"storage"` stream — see "Force-unlock, four-eyes approval lifecycle & storage alerting consumers" above).

## Self-registration (Concept 3.2a, since P4-S1)

Registers itself with the registry on startup, identical pattern to every other service.

## Sensors (Concept 10.1)

None yet - follows in Phase 11.

## Escalation to a Bound Lane (P93-S1)

`workflow.task.escalated` with `lane_members` (a lane bound to a group or role, ADR 0249) sends the in-app
notice to each member instead of one notice addressed to the lane name; the optional `escalation_email`
is unchanged. Test: `test_escalation_in_a_bound_lane_notifies_each_member`.

**Since P107-S3** ([ADR 0291](../adr/0291-leftover-gaps-search-configuration-audit-keys.md)): the members of the lane and of the process's `escalation_role`
(`escalation_role_members`) are looked up in auth-service's directory. Each gets the in-app notice under
their user name and the e-mail at their address, once even when in both lists. An id without an entry (a
technical account) keeps the in-app notice under its id. `escalation_email` still gets one copy, unless a
member already has that address. Test: `test_escalation_mails_the_members_of_the_lane_and_the_escalation_role`.

## Administrative Instance Changes (P93-S2)

`workflow.instance.modified` (own durable `notification-service-instance-modified` on the `workflow`
stream): each entry of `affected_claimants` - people whose claim a skip, send back or migration released -
gets one in-app notice with the operation, the task and the reason (template use case
`workflow.instance.modified`). Without affected claimants nothing is sent. Tests:
`test_instance_modified_notifies_each_affected_claimant`, `.._without_claimants_sends_nothing`.

## Circulation Route Assignees (P93-S3)

The same `workflow.instance.modified` subscription: for a route edit, everyone in `notify_principals`
(a step's person or its group's members, resolved by workflow-service) gets an in-app notice - "Sie wurden
in einen Umlauf aufgenommen" for a new future step, "Umlaufmappe liegt bei Ihnen" for a redirect - with
the kind, the note, the reason and a link to the case in user-ui (`?case=`). Template use case
`workflow.circulation.assigned`. Test: `test_route_edit_notifies_inserted_assignees`.

## Closed Circulation Steps (P109-S4, [ADR 0293](../adr/0293-geschaeftsgang-verbs-signing-authority-aktenplan.md))

`workflow.route.step_closed` (own durable `notification-service-route-step-closed`): when a position is
complete, everyone in `notify_principals` gets an in-app notice - "Umlaufmappe liegt bei Ihnen: <kind>"
for the next position, "Umlaufmappe zurück bei Ihnen: <outcome>" with the Votum for a refusal handed
back to the initiator. When the circulation is complete its initiator (unless they closed the last step)
gets "Umlauf abgeschlossen". A step closed beside others still open tells nobody. Template use case
`workflow.route.step_closed` (placeholders `kind`, `closed_kind`, `outcome`, `votum`, `instance_id`,
`business_key`, `link`). Tests: `test_route_step_closed_*` (3).

## Tests

`uv run pytest services/notification-service/tests` (**100 tests since Phase 61 Session 1**, +4:
`test_retry_without_principal_header_is_401`/`.._without_read_permission_is_403`,
`test_create_webhook_notification_rejects_private_ip_target`/`.._rejects_metadata_ip_target`, see
"Authorization" above. Before that, 96 tests since Phase 59 Session 1, +4:
`test_list_notifications_without_principal_header_is_401`/`.._without_read_permission_is_403`,
`test_get_notification_without_principal_header_is_401`/`.._without_read_permission_is_403` — this
count-tracking note had drifted stale before this session, last precisely maintained at "40 tests" from
Post-Roadmap Phase 20 Session 3, [ADR 0079](../adr/0079-notification-service-retry-backoff-failed-permanent.md)) - runs against a real Postgres instance, real NATS, and (for the email paths) against the real `mailpit` container, no mocking:
- `test_delivery.py` - email real against `mailpit`, webhook against an `http.server` started locally within the test suite, each with success and failure cases (unreachable SMTP server/unreachable URL).
- `test_repository.py` - `create_and_send` incl. persistence of the failure case, filtering by `recipient`/`channel`. Since P20-S3 additionally: backoff behavior below/at exhaustion of `max_notification_attempts`, `list_due_for_retry` filtering (status AND backoff window), `retry_now`.
- `test_api.py` - all endpoints incl. `404`. Since P20-S3 additionally: new `/retry` endpoint incl. `404`/`409`/successful restart.
- `test_main.py` (new since P20-S3) - `_run_retry_tick` picks up a due notification and attempts redelivery, skips one not yet due.
- `test_consumer.py` - simulated `workflow.task.escalated` event (directly against `consumer.make_handler`, without real NATS) produces the expected in-app/email notifications, incl. the case without `escalation_email` (in-app only); since **P6-S6** additionally a simulated `permission.maintenance_mode.activated` event produces the security notification to `security_officer_email`; since **P6-S9** additionally a simulated `workflow.federation.inbound_received` event with/without `notify_email` (in-app+email or in-app only, same pattern as the SLA branch).
- Since **P6-S6** additionally: `test_api.py` uses a new `real_recipient` fixture (creates a real user via the live running `auth-service`, `users-admin` login) for the success cases, plus own tests for `400` on an unknown recipient (`email`/`in_app`) — no mocking of `auth-service`.
- Since **P7-S1** additionally: `test_consumer.py` simulated `document.deletion.reminder` event with/without `notify_email` (in-app+email or in-app only).
- Since **P7-S1b** additionally: `test_consumer.py` simulated `folder.deletion.reminder` event with `notify_email` (in-app+email).
- Since **Post-Roadmap Phase 27 Session 1** additionally: `test_links.py` (new, 6 tests) - `build_resource_link` per resource type, trailing-slash normalization, `None` base URL, resource-ID URL-encoding (see ADR 0105).
- Since **Post-Roadmap Phase 29 Session 5** additionally: `test_consumer.py` - direct-link presence/absence in the email body for `workflow.task.escalated`/`document.deletion.reminder`/`folder.deletion.reminder`, with and without the relevant public base URL configured (ADR 0109).
- Since **Post-Roadmap Phase 30** additionally: `test_templates.py` (new, 8 tests) - `render_template`/`template_placeholders`, and `resolve_template`'s three-tier resolution (exact domain > catch-all > `None`), including a non-email recipient matching only a catch-all row, never a domain-specific one. `test_repository.py` additionally covers the `EmailTemplate` CRUD functions (upsert-creates-then-updates-in-place, domain-specific as a separate row from catch-all, filter by `use_case`, delete, `NotFoundError`). `test_consumer.py` additionally covers, for **every one of the now 10 use cases**: unchanged fallback behavior with no configured row (proving zero behavior change), a configured catch-all template actually being rendered, domain-specific overriding catch-all for `document.deletion.reminder` specifically (and the in-app channel's "unassigned" recipient still only matching the catch-all, never the domain row), a misconfigured template with an unknown placeholder falling back rather than sending broken text, and the new `document.lock.reminder` handler's in-app-to-the-lock-holder behavior with/without a direct link and with/without a configured template (see ADR 0111).
- **78 tests** (previously 50).
- Since **Post-Roadmap Phase 35 Session 3** additionally: `test_consumer.py` (3 new tests, see [ADR 0145](../adr/0145-task-claim-reassignment-expiry-notice-and-unclaimed-team-work-attribution.md)) — the new `workflow.task_claim.abandoned` handler's fallback subject/body when no template is configured, a configured `EmailTemplate` override actually rendered, and the direct-link append/omission depending on whether `reviewer_ui_public_base_url` is configured.
- **81 tests since Post-Roadmap Phase 35 Session 3** (previously 78, +3, see above).
- Since **Post-Roadmap Phase 38 Session 2** additionally: `test_api.py` (3 new tests) — `401` without `X-DMS-Principal`, `403` without `notification.write` (a dedicated throwaway role temporarily un-assigned, since this capability is deliberately NOT part of "everyone"), and the new per-recipient rate limit (`429` on the 3rd call within the configured window with the limit temporarily lowered to 2).
- **84 tests since Post-Roadmap Phase 38 Session 2** (previously 81, +3, see above).
- Since **Post-Roadmap Phase 38 Session 3** additionally: `test_api.py` gained its first-ever HTTP-level coverage for the `EmailTemplate` endpoints (previously only exercised via `test_repository.py`'s direct repository calls, never through the actual API) — 5 new tests: a successful `PUT /email-templates/{use_case}` roundtrip, 401 without a principal header, and 403 without `admin.notification_config` for each of the three mutating endpoints.
- **89 tests since Post-Roadmap Phase 38 Session 3** (previously 84, +5, see above).
- Since **Phase 44 Session 4** additionally: `test_consumer.py` (4 new tests) — the new `virus_scan.completed` handler creates an in-app notification to `created_by` on an "infected" result, a "clean" result creates none, the fallback subject/body render correctly, and a direct link uses `document_id` (not the event's own `subject`, which is the scan's own id — a different resource entirely) when known.
- ~~**93 tests since Phase 44 Session 4** (previously 89, +4, see above).~~ **92 tests since Phase 50 Session 2** — a pre-existing, unexplained one-test drift against the previously documented "93" was found while confirming the `auth_client.py` rewrite's test coverage (all 92 actually-present test functions counted directly from source, all passing); not caused by this session's diff (no test file touched besides `conftest.py`, which only gained a new autouse role-grant fixture, `_grant_service_user_lookup_permission`, mirroring `document-service/tests/conftest.py`'s `_grant_disposal_callback_permission` for the new `service.user_lookup` capability) — not investigated further, out of scope.
- Since **Post-Roadmap Phase 73 Session 2** additionally: `test_consumer.py` (1 new test) — `test_escalated_event_is_dropped_when_rate_limiter_denies_the_recipient`, a regression test proving `create_and_send`'s own new rate-limiter guard also blocks a `workflow.task.escalated`-triggered send (no `Notification` row created, `publish_notification_result` not invoked for it), not only `POST /notifications`. Existing `test_repository.py`/`test_main.py`/`test_consumer.py` call sites were updated for the new required `rate_limiter` keyword argument on `repository.create_and_send`/`consumer.make_handler` (a generous per-test `RecipientRateLimiter`, new `conftest.py` fixture, none of these tests approach its default 20-hits/60s limit).
- **107 tests since Post-Roadmap Phase 73 Session 2** — found drifted again from the previously documented "100 tests since Phase 61 Session 1" while confirming this session's own coverage (106 actually present before this session's +1, all counted directly from source); same kind of stale-count drift already noted above for "92/93", not investigated further, out of scope.
- Pure backend session, no browser test needed (the corresponding admin-ui page has its own vitest suite, see `apps/admin-ui/tests/email-templates.test.tsx`, plus a live Playwright round-trip in `apps/admin-ui/e2e/email-templates.spec.ts`); the claim-abandonment notification's own UI-visible effect (in-app notification) was live-verified in `workflow-service`'s own live smoke test, see `docs/services/workflow-service.md`.

## Authorization (Post-Roadmap Phase 38 Session 2)

`POST /notifications` previously required no permission of the *caller* at all (only that the specified `recipient` was a known `auth-service` account, see below) — any authenticated principal could trigger a notification to any known user, a spam/abuse vector. Now requires `X-DMS-Principal` + the new capability `notification.write` (401/403). Deliberately **not** added to the "everyone" group, unlike `audit.read`/`virus_scan.*` in this same session — this endpoint genuinely has only one real caller today (`reporting-service`'s scheduled-report poll loop), so it was instead given its own dedicated role grant for the fixed principal `reporting-service-scheduler` (the same identity `reporting-service` already asserts for its `audit-service` calls in the same poll tick, see `docs/services/reporting-service.md`) — mirrors `virus-scan-service`'s own `admin.quarantine` precedent (ADR 0073): a capability that was never de-facto-open-to-everyone stays that way. Also added: a per-recipient in-process sliding-window rate limit (`notification_rate_limit_max_per_recipient`/`notification_rate_limit_window_seconds` settings, default 20 per 60s, `429` beyond the limit) as defense in depth on top of the RBAC fix. The RBAC check remains HTTP-only (the internal NATS consumers have no caller identity to check), but since **Post-Roadmap Phase 73 Session 2** the rate limit is no longer HTTP-only: `repository.create_and_send` itself now checks `rate_limiter.allow(recipient)` first, before creating any row, so every one of `consumer.py`'s ~18 internal event handlers (`workflow.task.escalated` etc.) is guarded by the same limiter instance the HTTP endpoint uses (`app.state.notification_rate_limiter`, threaded through `start_consuming`/`make_handler`), closing what had been a complete internal-caller bypass — see "Open Points" below. `POST /notifications` itself was simplified accordingly: it now calls `create_and_send` unconditionally and translates a `None` return (rate-limited) into `429`, instead of duplicating the check as a separate pre-check.

**`GET /notifications`/`GET /notifications/{id}` (Phase 59 Session 1, [ADR 0178](../adr/0178-notification-service-read-endpoints-rbac-gate.md))**: previously had **no permission check of any kind**, not even a required `X-DMS-Principal` header — a real, unauthenticated PII/content-disclosure bug found by this round's live-code security sweep, not a doc-mined gap. Any caller reachable through the gateway (any authenticated user, since the gateway's own auth model stops at "valid JWT") could enumerate every notification ever sent, including break-glass superuser activation emails, emergency-maintenance-mode alerts, virus-scan hits (with uploader identity), and deletion reminders. Now requires `X-DMS-Principal` + a **third**, separate capability, `admin.notification_read` (role `domain-admin-notification-read`) — deliberately not reused with `notification.write` (governs who may TRIGGER one) or `admin.notification_config` (governs template wording, see below): reading the delivery log is a different concern/risk profile from either. No per-recipient self-service scoping — investigated and declined, since the only real frontend caller (`admin-ui`'s `ProcessingFailuresView`) is an admin visibility/retry tool, not a personal-inbox view, and `recipient` isn't even a single well-defined identity across channels (username for most, an email address for `channel="email"`).

**`POST /notifications/{id}/retry` + webhook target validation (Phase 61 Session 1, [ADR 0186](../adr/0186-notification-service-retry-gate-and-webhook-ssrf-guard.md))**: `retry` previously had zero authorization — any caller could force a retry of any `failed_permanent` notification by ID (a mutating action, plus an ID/status enumeration oracle via its `404`/`409`/`200` responses even after the `GET` side was closed). Now requires the SAME `admin.notification_read` capability as the two `GET` endpoints above, not a new one — the same admin actor (`ProcessingFailuresView`) is the one real caller of all three. Separately, `channel="webhook"`'s `recipient` (the outbound POST target, previously completely unvalidated) is now checked via `_validate_webhook_url` — rejects a loopback/private/link-local/reserved/multicast/unspecified target after DNS resolution, and (unlike `federation-hub-service`'s more permissive equivalent guard, ADR 0183) also rejects an unresolvable hostname outright. `settings.allow_loopback_webhooks` (`false` by default, `true` in this dev/test compose stack) exempts ONLY loopback, needed by this project's own existing test convention (`http://127.0.0.1:1/nope`, "guaranteed unreachable").

## Open Points

- ~~**Role check since P6-S6 only as a recipient existence check**~~ — **resolved in Post-Roadmap Phase 38 Session 2**, see "Authorization" above.
- **No recipient resolution via roles** - ~~a BPMN lane is used only informatively as `recipient` for in-app notifications, not resolved against real user accounts/roles in `auth-service` (no role query for users currently exists there either).~~ A "supervisor role" could in the future be mapped to real email addresses instead of relying on the opaque `escalation_email` process datum — still not part of this session. **In-app half closed in P93-S1**: for a lane bound to a group, org unit or role, `workflow.task.escalated` carries `lane_members` and `consumer.py` sends each member the in-app notice (an unbound lane keeps the old behavior). Approval requests resolve role-based recipients since P90-S3 ([ADR 0247](../adr/0247-approver-notification-and-role-based-recipients.md)). ~~The escalation e-mail still goes only to `escalation_email`.~~ Closed in P107-S3: lane and `escalation_role` members get the e-mail at their directory address.
- ~~**Technical account `users-admin` has also served as internal service login since P6-S6**~~ — **closed in Phase 50 Session 2**: `notification-service` now asserts its own fixed identity (`X-DMS-Principal: notification-service`) against a new, narrow, service-only capability (`service.user_lookup`) instead of authenticating as the far broader `users-admin` domain-admin account — see "Recipient existence check" above.
- ~~**No retry/no dead-letter handling**~~ — **fixed in Post-Roadmap Phase 20 Session 3** ([ADR 0079](../adr/0079-notification-service-retry-backoff-failed-permanent.md)): automatic retry with full-jitter backoff up to `max_notification_attempts`, then `failed_permanent` + manual restart via `POST .../retry`. ~~Still open: an Admin UI visibility/control for this~~ — **fixed in Post-Roadmap Phase 20 Session 7** ([ADR 0083](../adr/0083-admin-ui-processing-failures-visibility.md)): `ProcessingFailuresView` (`/processing-failures/`) in `admin-ui`.
- ~~**No retrofit of existing "logs only" alerting points** - `storage-service` (and others mentioned at various points in the concept as future consumers, such as force-unlock, license expiry, report dispatch, monitoring escalation) remain **not** hooked up to the service.~~ — **mostly closed at P71-S1**: `storage-service` (permanently-failed replication + fixity mismatches — this service's first ever event bus connection, new `storage.replication.failed_permanent`/`storage.object_verify.mismatch` subjects, fixed `storage_admin_email` recipient, no principal identity in either payload), force-unlock (`document.lock.force_released` notifies the original lock holder, `document.force_unlock.failed` notifies the approver whose request could not execute — both events already existed since P6-S4/P66-S3, only the consumer side was missing), and the four-eyes approval lifecycle (`permission.approval.approved`/`.rejected`, recipient = `initiated_by`, closing the "approver-notification/execution-feedback channel" gap `permission-service`'s own approval flow never had) are now wired. `report dispatch` was fixed differently — `reporting-service` already notifies the recipient on SUCCESS via a direct HTTP call to this service (not a NATS subject), so its gap was a missing failure-path notification in `reporting-service`'s own poll tick, not something to wire up here; see `docs/services/reporting-service.md`. **`monitoring escalation` remains explicitly unwired** — verified during P71-S1 that no threshold/escalation concept exists anywhere in `monitoring-service` today (`monitoring.sensor.config_changed`, an admin toggling a sensor on/off, is its only published event) — there is no existing hook to connect, this needs its own design session (what threshold, computed from what scraped metric) before a `publish_event` call is even possible, not a mechanical wiring task like the others. Break-glass (4.6, since P6-S5), **deletion-period advance notice (5.2a, since P7-S1)**, **the locked-document reminder (4.2, since Post-Roadmap Phase 30 Session 4)**, and **virus-hit notification to the uploader (10.3, since Phase 44 Session 4 — see "Events" above)** were the exceptions before this session. Each future consumer registers its own subject in `settings.py`'s `subjects` list once it is actually connected.
- **One notification record per channel, no multi-channel fan-out from a single call** - anyone wanting to distribute an escalation across multiple channels simultaneously (e.g. email and webhook) must call `POST /notifications` multiple times. The `workflow.task.escalated` consumer itself covers exactly the case described in Concept 7.1 (always in-app, optionally additionally email).
- ~~**No rate limiting/spam protection**~~ — **resolved in Post-Roadmap Phase 38 Session 2** (per-recipient sliding-window limit, see "Authorization" above), for the HTTP endpoint. ~~A process with a very short, repeatedly firing cycle timer that calls `repository.create_and_send` directly (bypassing `POST /notifications`, not tested this session, see `docs/services/workflow-service.md` "Open Points") would still not be caught by this limiter.~~ — **closed in Post-Roadmap Phase 73 Session 2**: the rate-limiter check moved INTO `repository.create_and_send` itself (checked first, before any row is created), so it now also guards all ~18 internal NATS-consumer handlers in `consumer.py`, not just `POST /notifications` — a misconfigured/fast-cycling event producer can no longer flood a recipient without limit via that path.
- ~~**`POST /notifications/{id}/retry` remains unauthenticated**~~ — **closed in Phase 61 Session 1** ([ADR 0186](../adr/0186-notification-service-retry-gate-and-webhook-ssrf-guard.md)), see "Authorization" above.
- ~~**`channel="webhook"` in `POST /notifications` sends an outbound POST to `recipient` with zero validation**~~ — **closed in Phase 61 Session 1** ([ADR 0186](../adr/0186-notification-service-retry-gate-and-webhook-ssrf-guard.md)), see "Authorization" above.

## Overdue paper items (P108-S6, [ADR 0292](../adr/0292-master-data-value-lists-contacts-paper-items-office-properties.md))

`document.paper.overdue` (own durable `notification-service-paper-overdue`): the borrower (`lent_to`, a
principal id or user name) and the registry's members (`registry_members`, resolved by document-service)
each get an in-app notice and, with an address in the directory, an e-mail; a person named twice hears
once. Template use case `document.paper.overdue` (`title`, `document_id`, `lent_to`, `due`, `link`).
document-service repeats the event every 7 days until the item is returned.
