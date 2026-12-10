from dms_db_base import make_session_factory
from dms_eventbus_client import Event
from notification_service import consumer, repository
from notification_service.rate_limiter import RecipientRateLimiter


def _session_factory(engine):
    return make_session_factory(engine)


async def test_escalated_event_creates_in_app_and_email_notification(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-1",
        payload={
            "process_definition_id": 1,
            "business_key": "doc-1",
            "task_name": "Freigabe",
            "lane": "Vorgesetzte",
            "escalation_email": "supervisor@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert {n.channel for n in notifications} == {"in_app", "email"}
    in_app = next(n for n in notifications if n.channel == "in_app")
    assert in_app.recipient == "Vorgesetzte"
    email = next(n for n in notifications if n.channel == "email")
    assert email.recipient == "supervisor@example.com"
    assert {e[0] for e in published} <= {"notification.sent", "notification.failed"}
    assert len(published) == 2


async def test_escalated_event_email_includes_a_direct_link_when_configured(
    engine, settings, rate_limiter
):
    """Post-Roadmap Phase 29 (ADR 0109) - `event.subject` (the instance ID)
    becomes a reviewer-ui direct link in the email body, only when
    `reviewer_ui_public_base_url` is actually configured."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    configured = settings.model_copy(
        update={"reviewer_ui_public_base_url": "http://localhost:3005"}
    )
    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-1",
        payload={
            "process_definition_id": 1,
            "business_key": "doc-1",
            "task_name": "Freigabe",
            "lane": "Vorgesetzte",
            "escalation_email": "supervisor@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert "http://localhost:3005/?instance=instance-1" in email.body


async def test_escalated_event_email_has_no_link_when_base_url_unconfigured(
    engine, settings, rate_limiter
):
    """`settings.reviewer_ui_public_base_url` is `None` by default (see
    `test_consumer.py`'s `settings` fixture / ADR 0105) - no link is
    fabricated in that case."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-3",
        payload={
            "process_definition_id": 1,
            "business_key": "doc-1",
            "task_name": "Freigabe",
            "lane": "Vorgesetzte",
            "escalation_email": "supervisor@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert "http" not in email.body


async def test_escalated_event_without_email_creates_only_in_app_notification(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-2",
        payload={
            "process_definition_id": 1,
            "business_key": None,
            "task_name": "Freigabe",
            "lane": None,
            "escalation_email": None,
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "unassigned"
    assert len(published) == 1


async def test_escalated_event_is_dropped_when_rate_limiter_denies_the_recipient(
    engine, settings, rate_limiter
):
    """Regression test for Post-Roadmap Phase 73 Session 2 - the internal
    NATS-consumer path used to call `repository.create_and_send` without
    ever consulting the rate limiter at all (only `POST /notifications`
    did), so a misconfigured/fast-cycling event producer could flood a
    recipient without limit. `notification_rate_limit_max_per_recipient=0`
    makes `rate_limiter.allow()` return `False` on the very first call -
    `create_and_send` must then create NO row and return `None`, and
    `publish_notification_result` must skip publishing for it entirely
    (its own new `if notification is None: return` guard)."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    exhausted_settings = settings.model_copy(
        update={"notification_rate_limit_max_per_recipient": 0}
    )
    exhausted_rate_limiter = RecipientRateLimiter(exhausted_settings)
    handler = consumer.make_handler(
        _session_factory(engine), settings, fake_publish, exhausted_rate_limiter
    )
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-4",
        payload={
            "process_definition_id": 1,
            "business_key": "doc-1",
            "task_name": "Freigabe",
            "lane": "Vorgesetzte",
            "escalation_email": "supervisor@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications == []
    assert published == []


async def test_superuser_activated_event_creates_security_officer_email(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="auth.superuser.activated",
        service_name="auth-service",
        payload={"request_id": "req-1", "expires_at": "2026-01-01T00:30:00+00:00"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "email"
    assert notifications[0].recipient == settings.security_officer_email
    assert len(published) == 1


async def test_federation_inbound_received_with_notify_email_creates_in_app_and_email(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.federation.inbound_received",
        service_name="workflow-service",
        subject="instance-3",
        payload={
            "business_key": None,
            "from_installation_id": "install-abc",
            "process_type": "external-review",
            "notify_email": "reviewer@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert {n.channel for n in notifications} == {"in_app", "email"}
    in_app = next(n for n in notifications if n.channel == "in_app")
    assert in_app.recipient == "unassigned"
    email = next(n for n in notifications if n.channel == "email")
    assert email.recipient == "reviewer@example.com"
    assert "install-abc" in email.body
    assert len(published) == 2


async def test_federation_inbound_received_without_notify_email_creates_only_in_app(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.federation.inbound_received",
        service_name="workflow-service",
        subject="instance-4",
        payload={
            "business_key": None,
            "from_installation_id": "install-abc",
            "process_type": "external-review",
            "notify_email": None,
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert len(published) == 1


async def test_folder_deletion_reminder_with_notify_email_creates_in_app_and_email(
    engine, settings, rate_limiter
):
    """1:1 dasselbe Muster wie `document.deletion.reminder` (P7-S1), hier für
    `folder.deletion.reminder` (5.2a, P7-S1b)."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="folder.deletion.reminder",
        service_name="folder-service",
        subject="folder-1",
        payload={
            "name": "Projektakte",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert {n.channel for n in notifications} == {"in_app", "email"}
    email = next(n for n in notifications if n.channel == "email")
    assert email.recipient == "records@example.com"
    assert "Projektakte" in email.body
    assert len(published) == 2


async def test_deletion_reminder_with_notify_email_creates_in_app_and_email(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.deletion.reminder",
        service_name="document-service",
        subject="doc-1",
        payload={
            "title": "Vertrag.pdf",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert {n.channel for n in notifications} == {"in_app", "email"}
    email = next(n for n in notifications if n.channel == "email")
    assert email.recipient == "records@example.com"
    assert "Vertrag.pdf" in email.body
    assert len(published) == 2


async def test_deletion_reminder_email_includes_a_direct_link_when_configured(
    engine, settings, rate_limiter
):
    """Post-Roadmap Phase 29 (ADR 0109)."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="document.deletion.reminder",
        service_name="document-service",
        subject="doc-2",
        payload={
            "title": "Vertrag.pdf",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert "http://localhost:3000/?document=doc-2" in email.body


async def test_folder_deletion_reminder_email_includes_a_direct_link_when_configured(
    engine, settings, rate_limiter
):
    """Post-Roadmap Phase 29 (ADR 0109)."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="folder.deletion.reminder",
        service_name="folder-service",
        subject="folder-2",
        payload={
            "name": "Projektakte",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert "http://localhost:3000/?folder=folder-2" in email.body


async def test_deletion_reminder_without_notify_email_creates_only_in_app(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.deletion.reminder",
        service_name="document-service",
        subject="doc-2",
        payload={
            "title": "Notiz.txt",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": False,
            "notify_email": None,
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert len(published) == 1


async def test_lock_reminder_event_creates_in_app_notification_for_the_lock_holder(
    engine, settings, rate_limiter
):
    """Post-Roadmap Phase 30 Session 4 (ADR 0111) - the first notification
    hook for document-service's lock feature. Unlike the deletion
    reminders, there is no separate `notify_email` - the lock holder
    (`locked_by`) is directly the in-app recipient."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.lock.reminder",
        service_name="document-service",
        subject="doc-20",
        payload={"title": "Vertrag.pdf", "locked_by": "alice"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "alice"
    assert "Vertrag.pdf" in notifications[0].body
    assert len(published) == 1


async def test_lock_reminder_includes_a_direct_link_when_configured(engine, settings, rate_limiter):
    """Post-Roadmap Phase 29 (ADR 0109), wired up for this new use case in
    Phase 30 Session 4."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="document.lock.reminder",
        service_name="document-service",
        subject="doc-21",
        payload={"title": "Vertrag.pdf", "locked_by": "alice"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert "http://localhost:3000/?document=doc-21" in notifications[0].body


async def test_lock_reminder_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="document.lock.reminder",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] {title}",
        body_template="{title} (id={document_id}) gesperrt von {locked_by}",
    )

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.lock.reminder",
        service_name="document-service",
        subject="doc-22",
        payload={"title": "Vertrag.pdf", "locked_by": "alice"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Vertrag.pdf"
    assert notifications[0].body == "Vertrag.pdf (id=doc-22) gesperrt von alice"


async def test_virus_scan_infected_event_creates_in_app_notification_for_the_uploader(
    engine, settings, rate_limiter
):
    """Post-Roadmap Phase 44 Session 4 - `virus_scan.completed` was
    already published unconditionally by `virus-scan-service` since it
    was built; this is the first-ever consumer, closing a real,
    previously-open gap (ADR 0073's own documented "no notification of
    the uploader on a hit")."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="virus_scan.completed",
        service_name="virus-scan-service",
        subject="scan-1",
        payload={
            "document_id": None,
            "filename": "invoice.exe",
            "status": "infected",
            "threat_name": "Eicar-Test-Signature",
            "created_by": "alice",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "alice"
    assert "invoice.exe" in notifications[0].body
    assert "Eicar-Test-Signature" in notifications[0].body
    assert len(published) == 1


async def test_virus_scan_clean_event_creates_no_notification(engine, settings, rate_limiter):
    """The same subject also fires for a clean result (`virus-scan-
    service` publishes `virus_scan.completed` unconditionally) - only an
    actual hit is worth notifying anyone about."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="virus_scan.completed",
        service_name="virus-scan-service",
        subject="scan-2",
        payload={
            "document_id": "doc-30",
            "filename": "invoice.pdf",
            "status": "clean",
            "threat_name": None,
            "created_by": "alice",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications == []


async def test_virus_scan_infected_event_includes_a_direct_link_when_document_id_known(
    engine, settings, rate_limiter
):
    """`document_id` is usually `None` for an infected result (the
    document is never created for one, see `virus-scan-service`'s own
    `POST /scan` docstring) - but when it IS known (e.g. a re-scan of an
    already-registered document), the link should use `document_id`,
    NOT the event's own `subject` (the scan's own id, a different
    resource type entirely)."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="virus_scan.completed",
        service_name="virus-scan-service",
        subject="scan-3",
        payload={
            "document_id": "doc-31",
            "filename": "invoice.exe",
            "status": "infected",
            "threat_name": "Eicar-Test-Signature",
            "created_by": "alice",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert "http://localhost:3000/?document=doc-31" in notifications[0].body


async def test_task_claim_abandoned_event_creates_in_app_notification_for_the_claimant(
    engine, settings, rate_limiter
):
    """Post-Roadmap Phase 35 Session 3 (ADR 0145) - the notification half
    of the feature ADR 0121 scoped out. Same shape as the lock-reminder
    tests above: the claim's own `principal_id` (the person who most
    plausibly forgot about it) is directly the in-app recipient."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task_claim.abandoned",
        service_name="workflow-service",
        subject="instance-30",
        payload={
            "task_id": "task-1",
            "task_name": "Prüfung",
            "principal_id": "bob",
            "business_key": "case-30",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "bob"
    assert "Prüfung" in notifications[0].body
    assert len(published) == 1


async def test_instance_modified_notifies_each_affected_claimant(engine, settings, rate_limiter):
    """P93-S2 (ADR 0249 Part A c): an administrative skip / send back /
    migrate released claims - every affected claimant gets one in-app
    notice carrying the mandatory reason."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.instance.modified",
        service_name="workflow-service",
        subject="instance-93",
        payload={
            "operation": "send_back",
            "reason": "Unterlagen unvollständig",
            "business_key": "case-93",
            "affected_claimants": [
                {"principal_id": "bob", "task_id": "t1", "task_name": "Freigeben"},
                {"principal_id": "carol", "task_id": "t2", "task_name": "Gegenzeichnen"},
            ],
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert sorted(n.recipient for n in notifications) == ["bob", "carol"]
    assert all(n.channel == "in_app" for n in notifications)
    assert all("Unterlagen unvollständig" in n.body for n in notifications)
    assert all("zurückgesendet" in n.body for n in notifications)
    assert len(published) == 2


async def test_route_edit_notifies_inserted_assignees(engine, settings, rate_limiter):
    """P93-S3: a co-signer added to a circulation route hears about it; the
    link points at the case in user-ui."""
    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append(event_type)

    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="workflow.instance.modified",
        service_name="workflow-service",
        subject="instance-95",
        payload={
            "operation": "route_add",
            "reason": "Haushaltsmittel betroffen",
            "business_key": "case-95",
            "affected_claimants": [],
            "inserted_steps": [
                {
                    "kind": "mitzeichnen",
                    "assignee_type": "group",
                    "assignee": "Kasse",
                    "note": "Haushalt",
                    "current": False,
                }
            ],
            "notify_principals": ["dora", "emil"],
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert sorted(n.recipient for n in notifications) == ["dora", "emil"]
    assert all(
        n.subject.startswith("Sie wurden in einen Umlauf aufgenommen") for n in notifications
    )
    assert all("http://localhost:3000/?case=case-95" in n.body for n in notifications)
    assert all("Haushalt" in n.body for n in notifications)


def _step_closed(payload: dict, actor: str = "bert") -> Event:
    return Event(
        event_type="workflow.route.step_closed",
        service_name="workflow-service",
        subject="instance-109",
        actor=actor,
        payload={"business_key": "case-109", "votum": None, **payload},
    )


async def test_route_step_closed_tells_the_next_position(engine, settings, rate_limiter):
    """P109-S4: when a position is complete, the assignees of the next one
    learn the folder is with them."""
    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = _step_closed(
        {
            "kind": "mitzeichnen",
            "outcome": "mitgezeichnet",
            "position_complete": True,
            "returned": False,
            "completed": False,
            "initiator": "alice",
            "next_steps": [
                {"kind": "schlusszeichnen", "assignee_type": "principal", "assignee": "dora"}
            ],
            "notify_principals": ["dora"],
        }
    )
    await handler(event.to_bytes())
    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert [n.recipient for n in notifications] == ["dora"]
    assert notifications[0].subject == "Umlaufmappe liegt bei Ihnen: Schlusszeichnung"
    assert "http://localhost:3000/?case=case-109" in notifications[0].body


async def test_route_step_closed_refusal_reaches_initiator_with_votum(
    engine, settings, rate_limiter
):
    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = _step_closed(
        {
            "kind": "mitzeichnen",
            "outcome": "verweigert",
            "votum": "Haushaltsmittel fehlen",
            "position_complete": True,
            "returned": True,
            "completed": False,
            "initiator": "alice",
            "next_steps": [
                {"kind": "ruecklauf", "assignee_type": "principal", "assignee": "alice"}
            ],
            "notify_principals": ["alice"],
        }
    )
    await handler(event.to_bytes())
    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert [n.recipient for n in notifications] == ["alice"]
    assert notifications[0].subject == "Umlaufmappe zurück bei Ihnen: Mitzeichnung verweigert"
    assert "Votum: Haushaltsmittel fehlen" in notifications[0].body


async def test_route_step_closed_completion_and_open_siblings(engine, settings, rate_limiter):
    """The initiator hears of a completed circulation; a step closed beside
    others still open tells nobody."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    sibling = _step_closed(
        {"kind": "mitzeichnen", "outcome": "mitgezeichnet", "position_complete": False,
         "returned": False, "completed": False, "initiator": "alice", "next_steps": [],
         "notify_principals": []}
    )  # fmt: skip
    await handler(sibling.to_bytes())
    done = _step_closed(
        {"kind": "schlusszeichnen", "outcome": "gezeichnet", "position_complete": True,
         "returned": False, "completed": True, "initiator": "alice", "next_steps": [],
         "notify_principals": []},
        actor="dora",
    )  # fmt: skip
    await handler(done.to_bytes())
    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert [(n.recipient, n.subject) for n in notifications] == [("alice", "Umlauf abgeschlossen")]


async def test_instance_modified_without_claimants_sends_nothing(engine, settings, rate_limiter):
    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.instance.modified",
        service_name="workflow-service",
        subject="instance-94",
        payload={"operation": "skip", "reason": "erledigt", "affected_claimants": []},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        assert await repository.list_notifications(session) == []


async def test_task_claim_abandoned_includes_a_direct_link_when_configured(
    engine, settings, rate_limiter
):
    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    configured = settings.model_copy(
        update={"reviewer_ui_public_base_url": "http://localhost:3005"}
    )
    handler = consumer.make_handler(
        _session_factory(engine), configured, fake_publish, rate_limiter
    )
    event = Event(
        event_type="workflow.task_claim.abandoned",
        service_name="workflow-service",
        subject="instance-31",
        payload={
            "task_id": "task-1",
            "task_name": "Prüfung",
            "principal_id": "bob",
            "business_key": "case-31",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert "http://localhost:3005/?instance=instance-31" in notifications[0].body


async def test_task_claim_abandoned_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="workflow.task_claim.abandoned",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] {task_name}",
        body_template="{task_name} (Vorgang {instance_id}) seit längerem bei {principal_id}",
    )

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task_claim.abandoned",
        service_name="workflow-service",
        subject="instance-32",
        payload={
            "task_id": "task-1",
            "task_name": "Prüfung",
            "principal_id": "bob",
            "business_key": "case-32",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Prüfung"
    assert notifications[0].body == "Prüfung (Vorgang instance-32) seit längerem bei bob"


async def test_maintenance_mode_activated_event_creates_security_officer_email(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="permission.maintenance_mode.activated",
        service_name="permission-service",
        payload={"triggered_by": "alice", "reason": "Verdacht auf unautorisierten Zugriff"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "email"
    assert notifications[0].recipient == settings.security_officer_email
    assert "alice" in notifications[0].body
    assert len(published) == 1


async def test_license_limit_exceeded_event_creates_license_admin_email(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="license.limit_exceeded",
        service_name="license-service",
        payload={"dimension": "documents", "current": 1200, "limit": 1000},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "email"
    assert notifications[0].recipient == settings.license_admin_email
    assert "documents" in notifications[0].body
    assert len(published) == 1


async def test_license_expiring_soon_event_creates_license_admin_email(
    engine, settings, rate_limiter
):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="license.expiring_soon",
        service_name="license-service",
        payload={"days_remaining": 12},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].recipient == settings.license_admin_email
    assert "12" in notifications[0].body
    assert len(published) == 1


async def test_license_invalid_event_creates_license_admin_email(engine, settings, rate_limiter):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="license.invalid",
        service_name="license-service",
        payload={"reason": "Lizenz abgelaufen"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].recipient == settings.license_admin_email
    assert "abgelaufen" in notifications[0].body
    assert len(published) == 1


# --- Configurable email templates (post-roadmap phase 30, ADR 0111) -------
# All 9 handlers above are already exercised WITHOUT any configured
# template row (the fixture default: an empty `email_template` table) - they
# keep producing the same hardcoded text as before the P30-S3 migration,
# proving the "no row = zero behavior change" guarantee. The tests below
# cover the other half: WITH a configured row, the handler renders it
# instead.


async def _configure_template(
    engine, *, use_case, recipient_domain_pattern, subject_template, body_template
):
    session_factory = _session_factory(engine)
    async with session_factory() as session:
        await repository.upsert_email_template(
            session,
            use_case=use_case,
            recipient_domain_pattern=recipient_domain_pattern,
            subject_template=subject_template,
            body_template=body_template,
        )
        await session.commit()


async def test_task_escalated_uses_configured_template_when_present(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="workflow.task.escalated",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] {task_name}",
        body_template="Instanz {instance_id}, Business Key {business_key}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-10",
        payload={
            "process_definition_id": 1,
            "business_key": "doc-1",
            "task_name": "Freigabe",
            "lane": "Vorgesetzte",
            "escalation_email": "supervisor@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    in_app = next(n for n in notifications if n.channel == "in_app")
    email = next(n for n in notifications if n.channel == "email")
    assert in_app.subject == "[Vorlage] Freigabe"
    assert email.subject == "[Vorlage] Freigabe"
    assert email.body == "Instanz instance-10, Business Key doc-1"


async def test_federation_inbound_received_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="workflow.federation.inbound_received",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] {process_type}",
        body_template="Von {from_installation_id}, Instanz {instance_id}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.federation.inbound_received",
        service_name="workflow-service",
        subject="instance-11",
        payload={
            "business_key": None,
            "from_installation_id": "install-abc",
            "process_type": "external-review",
            "notify_email": "reviewer@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert email.subject == "[Vorlage] external-review"
    assert email.body == "Von install-abc, Instanz instance-11"


async def test_deletion_reminder_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="document.deletion.reminder",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] {title}",
        body_template="{title} (id={document_id}) - {action} am {retention_until}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.deletion.reminder",
        service_name="document-service",
        subject="doc-9",
        payload={
            "title": "Vertrag.pdf",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert email.subject == "[Vorlage] Vertrag.pdf"
    assert "physisch zwangsgelöscht" in email.body


async def test_deletion_reminder_domain_specific_template_wins_over_catchall(
    engine, settings, rate_limiter
):
    await _configure_template(
        engine,
        use_case="document.deletion.reminder",
        recipient_domain_pattern=None,
        subject_template="Catchall: {title}",
        body_template="Catchall body",
    )
    await _configure_template(
        engine,
        use_case="document.deletion.reminder",
        recipient_domain_pattern="example.com",
        subject_template="Domain: {title}",
        body_template="Domain body",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.deletion.reminder",
        service_name="document-service",
        subject="doc-12",
        payload={
            "title": "Vertrag.pdf",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    in_app = next(n for n in notifications if n.channel == "in_app")
    assert email.subject == "Domain: Vertrag.pdf"
    # "unassigned" (the in-app recipient) has no "@" - never matches a
    # domain-specific row, only the catchall.
    assert in_app.subject == "Catchall: Vertrag.pdf"


async def test_folder_deletion_reminder_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="folder.deletion.reminder",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] {name}",
        body_template="{name} (id={folder_id}) - {action} am {retention_until}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="folder.deletion.reminder",
        service_name="folder-service",
        subject="folder-9",
        payload={
            "name": "Projektakte",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert email.subject == "[Vorlage] Projektakte"


async def test_superuser_activated_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="auth.superuser.activated",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] Break-Glass",
        body_template="Läuft ab: {expires_at}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="auth.superuser.activated",
        service_name="auth-service",
        payload={"request_id": "req-1", "expires_at": "2026-01-01T00:30:00+00:00"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Break-Glass"
    assert notifications[0].body == "Läuft ab: 2026-01-01T00:30:00+00:00"


async def test_maintenance_mode_activated_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="permission.maintenance_mode.activated",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] Notfallsperre",
        body_template="Von {triggered_by}: {reason}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="permission.maintenance_mode.activated",
        service_name="permission-service",
        payload={"triggered_by": "alice", "reason": "Verdacht auf unautorisierten Zugriff"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Notfallsperre"
    assert notifications[0].body == "Von alice: Verdacht auf unautorisierten Zugriff"


async def test_license_limit_exceeded_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="license.limit_exceeded",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] Limit",
        body_template="{dimension}: {current}/{limit}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="license.limit_exceeded",
        service_name="license-service",
        payload={"dimension": "documents", "current": 1200, "limit": 1000},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Limit"
    assert notifications[0].body == "documents: 1200/1000"


async def test_license_expiring_soon_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="license.expiring_soon",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] Ablauf",
        body_template="Noch {days_remaining} Tage",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="license.expiring_soon",
        service_name="license-service",
        payload={"days_remaining": 12},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Ablauf"
    assert notifications[0].body == "Noch 12 Tage"


async def test_license_invalid_uses_configured_template(engine, settings, rate_limiter):
    await _configure_template(
        engine,
        use_case="license.invalid",
        recipient_domain_pattern=None,
        subject_template="[Vorlage] Ungültig",
        body_template="Grund: {reason}",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="license.invalid",
        service_name="license-service",
        payload={"reason": "Lizenz abgelaufen"},
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert notifications[0].subject == "[Vorlage] Ungültig"
    assert notifications[0].body == "Grund: Lizenz abgelaufen"


async def test_deletion_reminder_falls_back_when_template_has_unknown_placeholder(
    engine, settings, rate_limiter
):
    """A misconfigured template (references a placeholder that isn't in the
    catalog for this use_case, e.g. a typo) fails loudly at render time
    (`UnknownPlaceholderError`) - `_render_or_fallback` catches it and keeps
    the existing hardcoded text instead of ever sending a broken email with
    a literal unfilled placeholder in it."""
    await _configure_template(
        engine,
        use_case="document.deletion.reminder",
        recipient_domain_pattern=None,
        subject_template="{nonexistent_placeholder}",
        body_template="B",
    )
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.deletion.reminder",
        service_name="document-service",
        subject="doc-13",
        payload={
            "title": "Vertrag.pdf",
            "retention_until": "2030-01-01T00:00:00+00:00",
            "full_deletion": True,
            "notify_email": "records@example.com",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    email = next(n for n in notifications if n.channel == "email")
    assert email.subject == "Löschfrist erreicht bald: Vertrag.pdf"


# --- Force-unlock execution feedback (4.2/4.3, P71-S1) ----------------------


async def test_lock_force_released_notifies_the_original_lock_holder(
    engine, settings, rate_limiter
):
    """Closes ADR 0022's own named gap ("no execution feedback channel") -
    `document-service` has published `document.lock.force_released`
    unconditionally since P6-S4, just never consumed here before."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.lock.force_released",
        service_name="document-service",
        subject="doc-30",
        payload={
            "original_locked_by": "alice",
            "released_by": "bob",
            "reason": "Urlaub",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "alice"
    assert "bob" in notifications[0].body
    assert len(published) == 1


async def test_force_unlock_failed_notifies_the_approver(engine, settings, rate_limiter):
    """Counterpart - the approver whose already-approved request could not
    actually be executed is the one who needs to know, not the original
    lock holder (who was never affected)."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="document.force_unlock.failed",
        service_name="document-service",
        subject="doc-31",
        payload={
            "approval_request_id": "req-1",
            "released_by": "bob",
            "reason": "Sperre bereits anderweitig aufgehoben",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "bob"
    assert "anderweitig aufgehoben" in notifications[0].body


# --- Four-eyes approval lifecycle feedback (4.3, P71-S1) --------------------


async def test_approval_approved_notifies_the_initiator(engine, settings, rate_limiter):
    """The initiator of an approval request previously had no way to learn
    its outcome except by polling `GET /approval-requests/{id}` directly -
    `request_id` comes from the payload, not `event.subject`
    (`permission-service`'s own `publish_event` never sets a subject)."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="permission.approval.approved",
        service_name="permission-service",
        payload={
            "request_id": "req-2",
            "action_type": "document.classification.declassify",
            "initiated_by": "alice",
            "approved_by": "carol",
            "payload": {},
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "alice"
    assert "carol" in notifications[0].body


async def test_approval_rejected_notifies_the_initiator_with_reason(engine, settings, rate_limiter):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="permission.approval.rejected",
        service_name="permission-service",
        payload={
            "request_id": "req-3",
            "action_type": "document.classification.declassify",
            "initiated_by": "alice",
            "rejected_by": "carol",
            "reason": "Unzureichend begründet",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "in_app"
    assert notifications[0].recipient == "alice"
    assert "Unzureichend begründet" in notifications[0].body


async def test_withdrawing_ones_own_request_notifies_nobody(engine, settings, rate_limiter):
    """P98-S2: rejected_by == initiated_by is a withdrawal, not news."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="permission.approval.rejected",
        service_name="permission-service",
        payload={
            "request_id": "req-4",
            "action_type": "document.delete",
            "initiated_by": "alice",
            "rejected_by": "alice",
            "reason": "Doch nicht",
        },
    )

    await handler(event.to_bytes())

    async with _session_factory(engine)() as session:
        assert await repository.list_notifications(session) == []


# --- Storage-service alerting (3.6, P71-S1) ----------------------------------


async def test_storage_replication_failed_permanent_notifies_the_storage_admin(
    engine, settings, rate_limiter
):
    """`storage-service`'s first ever event bus connection - permanently-
    failed replication was "logged instead of alerted" before this."""
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="storage.replication.failed_permanent",
        service_name="storage-service",
        subject="documents/doc-1/abc",
        payload={
            "object_key": "documents/doc-1/abc",
            "backend_id": "s3-secondary",
            "attempts": 5,
            "error": "connection refused",
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "email"
    assert notifications[0].recipient == settings.storage_admin_email
    assert "s3-secondary" in notifications[0].body


async def test_storage_verify_mismatch_notifies_the_storage_admin(engine, settings, rate_limiter):
    published = []

    async def fake_publish(event_type, subject, payload, actor=None):
        published.append((event_type, subject, payload))

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="storage.object_verify.mismatch",
        service_name="storage-service",
        subject="documents/doc-2/def",
        payload={
            "object_key": "documents/doc-2/def",
            "backend_ids": ["local", "s3-secondary"],
        },
    )

    await handler(event.to_bytes())

    session_factory = _session_factory(engine)
    async with session_factory() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "email"
    assert notifications[0].recipient == settings.storage_admin_email
    assert "local" in notifications[0].body


# --- Replica alarms (P87-S3, ADR 0241) ---------------------------------------


async def _replica_mail(engine, settings, rate_limiter, event_type: str, payload: dict):
    async def fake_publish(event_type, subject, payload, actor=None):
        return None

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type=event_type,
        service_name="registry-service",
        subject=payload["service_type"],
        payload=payload,
    )
    await handler(event.to_bytes())
    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].channel == "email"
    assert notifications[0].recipient == settings.operations_admin_email
    return notifications[0]


async def test_replicas_under_mails_the_operations_admin(engine, settings, rate_limiter):
    mail = await _replica_mail(
        engine,
        settings,
        rate_limiter,
        "registry.replicas.under",
        {
            "service_type": "ocr-service",
            "state": "under",
            "previous_state": "ok",
            "reachable": 1,
            "min": 2,
            "max": 3,
        },
    )
    assert mail.subject == "Zu wenige Instanzen: ocr-service"
    assert "1 erreichbare Instanz(en), erwartet sind 2 bis 3" in mail.body


async def test_replicas_vanished_names_the_state(engine, settings, rate_limiter):
    mail = await _replica_mail(
        engine,
        settings,
        rate_limiter,
        "registry.replicas.under",
        {
            "service_type": "ocr-service",
            "state": "vanished",
            "previous_state": "ok",
            "reachable": 0,
            "min": 2,
            "max": None,
        },
    )
    assert "keine erreichbare Instanz" in mail.body
    assert "mindestens 2" in mail.body


async def test_replicas_over_mails_the_operations_admin(engine, settings, rate_limiter):
    over = await _replica_mail(
        engine,
        settings,
        rate_limiter,
        "registry.replicas.over",
        {"service_type": "gateway-service", "state": "over", "reachable": 4, "min": 2, "max": 2},
    )
    assert over.subject == "Zu viele Instanzen: gateway-service"
    assert "erwartet sind 2." in over.body


async def test_replicas_restored_closes_the_loop(engine, settings, rate_limiter):
    restored = await _replica_mail(
        engine,
        settings,
        rate_limiter,
        "registry.replicas.restored",
        {
            "service_type": "ocr-service",
            "state": "ok",
            "previous_state": "under",
            "reachable": 2,
            "min": 2,
            "max": 3,
        },
    )
    assert restored.subject == "Wieder in Ordnung: ocr-service"
    assert "vorher: zu wenige Instanzen" in restored.body


# --- Sensor alerts (P88-S5, ADR 0245) -----------------------------------------


async def _alert_mail(engine, settings, rate_limiter, event_type: str, payload: dict):
    async def fake_publish(event_type, subject, payload, actor=None):
        return None

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type=event_type,
        service_name="monitoring-service",
        subject=payload["rule_id"],
        payload=payload,
    )
    await handler(event.to_bytes())
    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert len(notifications) == 1
    assert notifications[0].recipient == settings.operations_admin_email
    return notifications[0]


async def test_sensor_alert_raised_names_value_level_and_thresholds(engine, settings, rate_limiter):
    mail = await _alert_mail(
        engine,
        settings,
        rate_limiter,
        "monitoring.alert.raised",
        {
            "rule_id": "r1",
            "name": "Speicher voll",
            "sensor": "storage.target.used_percent",
            "label_filter": {"target": "local"},
            "value": 96.5,
            "level": "error",
            "previous_level": "warning",
            "since": "2026-11-21T15:00:00+00:00",
            "thresholds": {"max_warning": 80, "max_error": 95},
        },
    )
    assert mail.subject == "Fehler: Speicher voll"
    assert "storage.target.used_percent (target=local) steht auf 96.50" in mail.body
    assert "Warnung über 80, Fehler über 95" in mail.body


async def test_sensor_alert_resolved_closes_the_loop(engine, settings, rate_limiter):
    mail = await _alert_mail(
        engine,
        settings,
        rate_limiter,
        "monitoring.alert.resolved",
        {
            "rule_id": "r1",
            "name": "Speicher voll",
            "sensor": "storage.target.used_percent",
            "label_filter": {},
            "value": 60,
            "level": "ok",
            "previous_level": "error",
        },
    )
    assert mail.subject == "Wieder in Ordnung: Speicher voll"
    assert "steht wieder auf 60 (vorher: Fehler)" in mail.body


async def test_reminder_due_notifies_the_owner_in_app_and_by_mail(
    engine, settings, rate_limiter, monkeypatch
):
    """P90-S1 (ADR 0246): a due follow-up reminder reaches its owner in-app,
    and by e-mail when the account has an address (resolved by user name)."""
    from notification_service.auth_client import AuthServiceClient

    async def email_for(self, username):
        return {"alice": "alice@dms.local"}.get(username)

    monkeypatch.setattr(AuthServiceClient, "email_for", email_for)
    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    handler = consumer.make_handler(
        _session_factory(engine), configured, _noop_publish, rate_limiter
    )
    for user, object_type, object_id in (("alice", "case", "case-7"), ("bob", "document", "doc-9")):
        await handler(
            Event(
                event_type="favorite.reminder.due",
                service_name="favorite-service",
                subject=f"reminder-{user}",
                payload={
                    "user_id": user,
                    "object_type": object_type,
                    "object_id": object_id,
                    "due_at": "2026-12-01T09:00:00+00:00",
                    "note": "Antwort des Bauamts prüfen",
                },
            ).to_bytes()
        )

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    by_target = {(n.channel, n.recipient): n for n in notifications}
    assert set(by_target) == {("in_app", "alice"), ("email", "alice@dms.local"), ("in_app", "bob")}
    alice_mail = by_target[("email", "alice@dms.local")]
    assert alice_mail.subject == "Wiedervorlage: Antwort des Bauamts prüfen"
    assert "Umlaufmappe" in alice_mail.body
    assert "http://localhost:3000/?case=case-7" in alice_mail.body
    assert "http://localhost:3000/?document=doc-9" in by_target[("in_app", "bob")].body


async def test_reminder_due_keeps_the_in_app_message_when_the_lookup_fails(
    engine, settings, rate_limiter, monkeypatch
):
    from notification_service.auth_client import AuthServiceClient

    async def broken(self, username):
        raise RuntimeError("auth-service nicht erreichbar")

    monkeypatch.setattr(AuthServiceClient, "email_for", broken)
    handler = consumer.make_handler(_session_factory(engine), settings, _noop_publish, rate_limiter)
    await handler(
        Event(
            event_type="favorite.reminder.due",
            service_name="favorite-service",
            subject="reminder-x",
            payload={"user_id": "alice", "object_type": "folder", "object_id": "f-1", "note": ""},
        ).to_bytes()
    )
    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert [(n.channel, n.recipient, n.subject) for n in notifications] == [
        ("in_app", "alice", "Wiedervorlage: Ordner")
    ]


async def _noop_publish(event_type, subject, payload, actor=None):
    pass


async def test_approval_requested_notifies_each_recipient_in_app_and_by_mail(
    engine, settings, rate_limiter, monkeypatch
):
    """P90-S3 (ADR 0247): the recipients permission-service resolved get an
    in-app message under their user name and a mail when they have an
    address; an id with no directory entry still gets the in-app one."""
    from notification_service.auth_client import AuthServiceClient

    async def directory_by_id(self):
        return {
            "sub-carla": {"id": "sub-carla", "username": "carla", "email": "carla@dms.local"},
            "sub-dirk": {"id": "sub-dirk", "username": "dirk", "email": None},
            "sub-alice": {"id": "sub-alice", "username": "alice", "email": "alice@dms.local"},
        }

    monkeypatch.setattr(AuthServiceClient, "directory_by_id", directory_by_id)
    configured = settings.model_copy(
        update={"reviewer_ui_public_base_url": "http://localhost:3005"}
    )
    handler = consumer.make_handler(
        _session_factory(engine), configured, _noop_publish, rate_limiter
    )
    await handler(
        Event(
            event_type="permission.approval.requested",
            service_name="permission-service",
            payload={
                "request_id": "req-1",
                "action_type": "document.force_delete",
                "initiated_by": "sub-alice",
                "recipients": ["sub-carla", "sub-dirk", "svc-unknown"],
                "recipient_source": "approval_notify",
            },
        ).to_bytes()
    )

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    targets = sorted((n.channel, n.recipient) for n in notifications)
    assert targets == [
        ("email", "carla@dms.local"),
        ("in_app", "carla"),
        ("in_app", "dirk"),
        ("in_app", "svc-unknown"),
    ]
    mail = next(n for n in notifications if n.channel == "email")
    assert mail.subject == "Freigabe erbeten: document.force_delete"
    assert "alice bittet um Freigabe" in mail.body  # initiator by name, not id
    assert "http://localhost:3005/approvals/" in mail.body


async def test_approval_requested_without_recipients_sends_nothing(engine, settings, rate_limiter):
    handler = consumer.make_handler(_session_factory(engine), settings, _noop_publish, rate_limiter)
    await handler(
        Event(
            event_type="permission.approval.requested",
            service_name="permission-service",
            payload={
                "request_id": "req-2",
                "action_type": "x.y",
                "initiated_by": "a",
                "recipients": [],
            },
        ).to_bytes()
    )
    async with _session_factory(engine)() as session:
        assert await repository.list_notifications(session) == []


async def test_watch_triggered_tells_the_watcher_with_a_link_to_what_changed(
    engine, settings, rate_limiter, monkeypatch
):
    """P90-S4 (ADR 0256): in-app plus mail; a new document in a watched folder
    links to the document, a deleted object links nowhere."""
    from notification_service.auth_client import AuthServiceClient

    async def email_for(self, username):
        return "bob@dms.local" if username == "bob" else None

    monkeypatch.setattr(AuthServiceClient, "email_for", email_for)
    configured = settings.model_copy(update={"user_ui_public_base_url": "http://localhost:3000"})
    handler = consumer.make_handler(
        _session_factory(engine), configured, _noop_publish, rate_limiter
    )
    for payload in (
        {
            "user_id": "bob",
            "object_type": "folder",
            "object_id": "f-1",
            "change": "document_added",
            "subject_type": "document",
            "subject_id": "d-9",
            "title": "Bescheid.pdf",
        },
        {
            "user_id": "dirk",
            "object_type": "document",
            "object_id": "d-1",
            "change": "deleted",
            "subject_type": "document",
            "subject_id": "d-1",
            "title": None,
        },
    ):
        await handler(
            Event(
                event_type="favorite.watch.triggered",
                service_name="favorite-service",
                subject="w-1",
                payload=payload,
            ).to_bytes()
        )

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    by_target = {(n.channel, n.recipient): n for n in notifications}
    assert set(by_target) == {("in_app", "bob"), ("email", "bob@dms.local"), ("in_app", "dirk")}
    mail = by_target[("email", "bob@dms.local")]
    assert mail.subject == "Beobachtet: Ordner – neues Dokument"
    assert "Dokument: Bescheid.pdf" in mail.body
    assert "http://localhost:3000/?document=d-9" in mail.body
    deleted = by_target[("in_app", "dirk")]
    assert deleted.subject == "Beobachtet: Dokument – endgültig gelöscht"
    assert "localhost:3000" not in deleted.body


async def test_escalation_in_a_bound_lane_notifies_each_member(engine, settings, rate_limiter):
    """P93-S1 (ADR 0249): a bound lane's members (resolved by workflow-service
    into `lane_members`) each get the in-app notice instead of the lane name."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-2",
        payload={
            "process_definition_id": 1,
            "business_key": None,
            "task_name": "Prüfen",
            "lane": "Sachbearbeitung",
            "lane_binding": {"group": "Sachbearbeitung"},
            "lane_members": ["lena", "lars"],
        },
    )

    await handler(event.to_bytes())

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert sorted(n.recipient for n in notifications if n.channel == "in_app") == ["lars", "lena"]


async def test_escalation_mails_the_members_of_the_lane_and_the_escalation_role(
    engine, settings, rate_limiter, monkeypatch
):
    """P107-S3 (ADR 0291): lane and `escalation_role` members are resolved
    through the directory - in-app under the user name, a mail to whoever has
    an address; the opaque `escalation_email` still gets one copy, and a
    person in both lists hears once."""
    from notification_service.auth_client import AuthServiceClient

    async def directory_by_id(self):
        return {
            "sub-lena": {"id": "sub-lena", "username": "lena", "email": "lena@dms.local"},
            "sub-lea": {"id": "sub-lea", "username": "lea", "email": "lea@dms.local"},
            "sub-lutz": {"id": "sub-lutz", "username": "lutz", "email": None},
        }

    monkeypatch.setattr(AuthServiceClient, "directory_by_id", directory_by_id)
    handler = consumer.make_handler(_session_factory(engine), settings, _noop_publish, rate_limiter)
    event = Event(
        event_type="workflow.task.escalated",
        service_name="workflow-service",
        subject="instance-3",
        payload={
            "process_definition_id": 1,
            "business_key": "AZ-1",
            "task_name": "Prüfen",
            "lane": "Sachbearbeitung",
            "lane_members": ["sub-lena", "sub-lea"],
            "escalation_role": "leitung",
            "escalation_role_members": ["sub-lea", "sub-lutz", "sub-technik"],
            "escalation_email": "lea@dms.local",
        },
    )
    await handler(event.to_bytes())

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    sent = sorted((n.channel, n.recipient) for n in notifications)
    assert sent == [
        ("email", "lea@dms.local"),
        ("email", "lena@dms.local"),
        ("in_app", "lea"),
        ("in_app", "lena"),
        ("in_app", "lutz"),
        ("in_app", "sub-technik"),
    ]


async def test_an_overdue_paper_item_tells_the_borrower_and_the_registry(
    engine, settings, rate_limiter, monkeypatch
):
    """P108-S6 (ADR 0292): the borrower (a principal id or a user name) and
    the registry's members; a person in both hears once."""
    from notification_service.auth_client import AuthServiceClient

    async def directory_by_id(self):
        return {
            "sub-lena": {"id": "sub-lena", "username": "lena", "email": "lena@dms.local"},
            "sub-rita": {"id": "sub-rita", "username": "rita", "email": "rita@dms.local"},
        }

    monkeypatch.setattr(AuthServiceClient, "directory_by_id", directory_by_id)
    handler = consumer.make_handler(_session_factory(engine), settings, _noop_publish, rate_limiter)
    event = Event(
        event_type="document.paper.overdue",
        service_name="document-service",
        subject="doc-paper",
        payload={
            "title": "Bauakte Hauptstraße 1",
            "lent_to": "lena",
            "due": "2026-12-01",
            "registry_role": "paper-registry",
            "registry_members": ["sub-rita", "sub-lena"],
        },
    )
    await handler(event.to_bytes())

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    sent = sorted((n.channel, n.recipient) for n in notifications)
    assert sent == [
        ("email", "lena@dms.local"),
        ("email", "rita@dms.local"),
        ("in_app", "lena"),
        ("in_app", "rita"),
    ]
    assert all(n.subject == "Ausleihe überfällig: Bauakte Hauptstraße 1" for n in notifications)
    assert "2026-12-01" in notifications[0].body


async def test_an_annotation_reply_notifies_the_root_author_only(engine, settings, rate_limiter):
    """P102-S2 (ADR 0275): a reply by someone else tells the author of the
    annotation; a new root annotation and a reply to oneself tell nobody.
    No text in the event, none in the notification."""

    async def fake_publish(event_type, subject, payload, actor=None):
        pass

    handler = consumer.make_handler(_session_factory(engine), settings, fake_publish, rate_limiter)

    def created(actor, **payload):
        return Event(
            event_type="document.annotation.created",
            service_name="document-service",
            subject="doc-anno",
            actor=actor,
            payload={"annotation_id": "a1", "page": 3, "body_length": 12, **payload},
        ).to_bytes()

    # `actor` and `root_author` are principal ids; `replier_name` is shown.
    await handler(created("id-bob"))  # a root annotation
    await handler(created("id-alice", parent_id="r1", root_author="id-alice"))  # own reply
    await handler(created("id-bob", parent_id="r1", root_author="id-alice", replier_name="bob"))

    async with _session_factory(engine)() as session:
        notifications = await repository.list_notifications(session)
    assert [(n.channel, n.recipient) for n in notifications] == [("in_app", "id-alice")]
    assert "bob" in notifications[0].body and "Seite 3" in notifications[0].body
