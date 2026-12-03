from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "integration-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    monitoring_service_base_url: str = "http://localhost:8026"
    permission_service_base_url: str = "http://localhost:8004"
    # Object metadata for a subscription's scope (folder subtree, object type,
    # version): read as this service, a trusted reader.
    document_service_base_url: str = "http://localhost:8006"
    folder_service_base_url: str = "http://localhost:8008"

    # Webhook subscriptions (P105-S33, ADR 0287 Decision 4).
    # The streams whose events can become webhooks.
    webhook_subjects: list[str] = ["document.>", "folder.>", "case.>"]
    # Tests drive the matching directly and must not bind the shared durable
    # consumers of a running stack.
    webhook_consumer_enabled: bool = True
    # Encrypts the subscriptions' signing secrets (base64 of 32 bytes).
    integration_secrets_key: str | None = None
    # Internal networks (CIDRs or exact host names) a webhook URL may point
    # to; public addresses always, link-local never (dms_common.outbound).
    integration_allowed_networks: list[str] = []
    # Seconds to wait after each failed attempt: 5 s, 5 min, 30 min, 2 h,
    # 5 h, 10 h, 6.5 h - eight attempts over about 24 hours, then `failed`.
    webhook_retry_schedule_seconds: list[float] = [5, 300, 1800, 7200, 18000, 36000, 23400]
    # A subscription is paused after this many deliveries in a row ended
    # `failed` (each after its full retry schedule).
    webhook_pause_after_failed_deliveries: int = 3
    webhook_timeout_seconds: float = 15.0
    # How long the previous secret still signs after a rotation, so a
    # receiver can switch without losing deliveries.
    webhook_previous_secret_hours: float = 24.0
    # The delivery worker's poll and batch size.
    delivery_poll_interval_seconds: float = 1.0
    delivery_poll_initial_delay_seconds: float = 2.0
    delivery_batch_size: int = 20
    # A claimed delivery is retried by another worker if its attempt hasn't
    # finished within this lease (a crashed replica).
    delivery_lease_seconds: float = 120.0
    # Active subscriptions are cached this long for the event matching.
    subscription_cache_seconds: float = 5.0
    # Folder subtrees of scoped subscriptions, cached this long.
    subtree_cache_seconds: float = 30.0
    sensor_sample_interval_seconds: float = 30.0
