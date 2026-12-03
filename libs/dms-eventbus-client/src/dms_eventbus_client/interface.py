from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

MessageHandler = Callable[[bytes], Awaitable[None]]


class SubjectNotFoundError(Exception):
    """No stream covers the subscribed subject (no producer started yet,
    see ADR 0001) - backend-independent, so callers don't have to code
    against NATS-specific exceptions."""


class EventBusClient(ABC):
    """Publish/consume interface, independent of the concrete bus (concept 3.4).

    Services know only this interface - which backend (NATS JetStream by
    default, Kafka for large installations) actually runs is purely a
    deployment decision.
    """

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def publish(self, subject: str, payload: bytes) -> None: ...

    @abstractmethod
    async def subscribe(
        self,
        subject: str,
        handler: MessageHandler,
        *,
        durable: str | None,
        deliver_new: bool = False,
        max_concurrency: int | Callable[[], Awaitable[int]] = 1,
        wait_for_stream: bool | None = None,
    ) -> None:
        """``wait_for_stream`` (P105-S42, ADR 0288): when no stream covers the
        subject yet, keep looking in the background and subscribe once one
        appears (from the stream's start), instead of raising
        ``SubjectNotFoundError``. ``None`` = ``DMS_EVENTBUS_WAIT_FOR_STREAM``
        (default on); ``False`` raises right away as before.

        ``durable=None`` (P91-S2b) creates an ephemeral consumer the server
        removes when the subscription ends - for tests and short-lived
        listeners; services keep a fixed durable name.

        ``deliver_new=True`` delivers only messages from now on, instead of the
        complete history of the stream (default) - for consumers like the audit
        service, which should catch up gaplessly even after a restart, ``False``
        remains correct; short-lived/test subscriptions set ``deliver_new=True``.

        ``max_concurrency`` (P5b-S5, ocr-service "processing batch size"):
        default ``1`` behaves exactly as before - a callback is fully processed
        (including ack) before the next one is handled. A value > 1 (or an
        async callable that re-reads the current value live, e.g. from an
        admin-UI-editable setting) allows up to that many handler calls to run
        concurrently; a failing handler is, as in the sequential case,
        **not** acknowledged (redelivery).
        """
        ...

    @abstractmethod
    async def close(self) -> None: ...
