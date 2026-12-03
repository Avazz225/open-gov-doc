"""Sending deliveries (P105-S33, ADR 0287 Decision 4).

- Every attempt re-checks the URL against the SSRF guard (DNS rebinding),
  follows no redirects and signs per Standard Webhooks with the same
  `webhook-id` as before.
- A 2xx answer is success. Anything else is retried along the schedule
  (about 24 hours), then the delivery is `failed`. `410 Gone` ends it at once
  and pauses the subscription, as Standard Webhooks recommends.
- After `pause_after` deliveries in a row ended `failed`, the subscription is
  paused; the `integration.webhooks.subscriptions_paused` sensor lets
  monitoring alert on it."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from dms_common import outbound
from sqlalchemy.ext.asyncio import AsyncSession

from integration_service import repository, signing
from integration_service.models import WebhookAttempt, WebhookDelivery, WebhookSubscription

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AttemptResult:
    status_code: int | None
    error: str | None
    duration_ms: int
    excerpt: str | None

    @property
    def ok(self) -> bool:
        return self.status_code is not None and 200 <= self.status_code < 300

    @property
    def gone(self) -> bool:
        return self.status_code == 410


@dataclass(frozen=True)
class Outcome:
    status: str  # "succeeded" | "pending" | "failed"
    paused_reason: str | None = None


async def send_once(
    delivery: WebhookDelivery,
    sub: WebhookSubscription,
    *,
    http: httpx.AsyncClient,
    key: str | None,
    allowed_networks: list[str],
    timeout_seconds: float,
) -> AttemptResult:
    started = time.monotonic()

    def took() -> int:
        return int((time.monotonic() - started) * 1000)

    try:
        await asyncio.to_thread(
            outbound.check,
            sub.url,
            allowed_networks,
            setting="DMS_INTEGRATION_ALLOWED_NETWORKS",
        )
    except outbound.OutboundRefused as exc:
        return AttemptResult(None, f"Adresse gesperrt: {exc}", took(), None)
    body = delivery.body.encode()
    try:
        secrets_ = repository.signing_secrets(sub, key, now=repository.utcnow())
    except Exception as exc:  # noqa: BLE001 - a missing key is a failed attempt, not a crash
        return AttemptResult(None, f"Secret nicht lesbar: {exc}", took(), None)
    headers = signing.headers(secrets_, delivery.id, int(time.time()), body)
    try:
        response = await http.post(
            sub.url, content=body, headers=headers, timeout=timeout_seconds, follow_redirects=False
        )
    except httpx.TimeoutException:
        return AttemptResult(None, f"Zeitüberschreitung nach {timeout_seconds:g} s", took(), None)
    except httpx.HTTPError as exc:
        return AttemptResult(None, f"Verbindung fehlgeschlagen: {exc}"[:1000], took(), None)
    excerpt = response.text[:500] if response.content else None
    error = None if 200 <= response.status_code < 300 else f"HTTP {response.status_code}"
    return AttemptResult(response.status_code, error, took(), excerpt)


async def record(
    session: AsyncSession,
    delivery_id: str,
    result: AttemptResult,
    *,
    now: datetime,
    schedule: list[float],
    pause_after: int,
) -> Outcome:
    """Logs the attempt and moves the delivery on; pauses the subscription
    when it keeps failing. The caller commits."""
    delivery = await session.get(WebhookDelivery, delivery_id, with_for_update=True)
    sub = await session.get(WebhookSubscription, delivery.subscription_id, with_for_update=True)
    session.add(
        WebhookAttempt(
            delivery_id=delivery.id,
            attempted_at=now,
            status_code=result.status_code,
            error=result.error,
            duration_ms=result.duration_ms,
            response_excerpt=result.excerpt,
        )
    )
    delivery.attempts += 1
    delivery.last_status_code = result.status_code
    delivery.last_error = result.error
    if result.ok:
        delivery.status = "succeeded"
        delivery.finished_at = now
        delivery.next_attempt_at = None
        if not delivery.is_test:
            sub.consecutive_failures = 0
        return Outcome("succeeded")
    index = delivery.attempts - delivery.schedule_offset - 1
    if not delivery.is_test and not result.gone and index < len(schedule):
        delivery.next_attempt_at = now + timedelta(seconds=schedule[index])
        return Outcome("pending")
    delivery.status = "failed"
    delivery.finished_at = now
    delivery.next_attempt_at = None
    if delivery.is_test:
        return Outcome("failed")
    sub.consecutive_failures += 1
    reason = None
    if result.gone:
        reason = "Der Empfänger meldet 410 Gone"
    elif sub.consecutive_failures >= pause_after:
        reason = f"{sub.consecutive_failures} Zustellungen nacheinander fehlgeschlagen"
    if reason and sub.active:
        sub.active = False
        sub.paused_reason = reason
        sub.paused_at = now
        sub.updated_at = now
        return Outcome("failed", paused_reason=reason)
    return Outcome("failed")
