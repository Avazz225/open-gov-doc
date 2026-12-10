from dms_common import BaseServiceSettings
from dms_common.keyring import KeyRing
from pydantic import PrivateAttr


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
    # Key rotation (P107-S4, ADR 0291): further keys as {"<id>": "<base64>"}
    # inline or in a mounted file, and the id new secrets use. The single key
    # above stays readable as id "legacy"; without a current key, secrets
    # are written with it exactly as before. `POST /secrets/rewrap` moves the
    # stored secrets to the current key.
    integration_secrets_keys: dict[str, str] = {}
    integration_secrets_keys_file: str | None = None
    integration_secrets_current_key: str | None = None
    # P108-S5b (ADR 0292): the documents' contacts in an xdomea Abgabe.
    contact_service_base_url: str = "http://localhost:8039"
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

    # OData read endpoint (P105-S34, ADR 0287 Decision 5).
    case_service_base_url: str = "http://localhost:8016"
    object_type_service_base_url: str = "http://localhost:8007"
    # The address clients reach the endpoint at (through the gateway): the
    # base of `@odata.context` and `@odata.nextLink`.
    odata_public_url: str = "http://localhost:8009/api/integration-service/odata"
    # user-ui, for each entity's `Link` (`/?document=`, `/?folder=`, `/?case=`).
    odata_link_base_url: str = "http://localhost:3000"
    # Rows per page without `Prefer: odata.maxpagesize`, and the most allowed.
    odata_page_size: int = 500
    odata_max_page_size: int = 2000
    # Rows one request may scan at most (readable or not) before it answers
    # with a shorter page and a next link: bounds a page's cost when the
    # caller can read little of a large set.
    odata_scan_budget: int = 20000
    # `$count` checks every matching row; above this many it is refused.
    odata_count_max_rows: int = 100000
    # Documents an `$expand=Dokumente` adds per folder at most.
    odata_expand_max_per_entity: int = 1000
    # Object types (entity sets, `$metadata`) are cached this long.
    odata_metadata_cache_seconds: float = 60.0

    # „An Fachverfahren übergeben“ (P105-S35, ADR 0287 Decision 6).
    rendering_service_base_url: str = "http://localhost:8011"
    # Exchange-folder targets write below this directory (a mounted volume).
    handover_exchange_root: str = "/var/lib/og-doc/handover"
    # A folder or case hands over at most this many documents and bytes.
    handover_max_documents: int = 500
    handover_max_bytes: int = 500 * 1024 * 1024
    handover_timeout_seconds: float = 120.0
    # Hand-overs running at the same time; more wait.
    handover_concurrency: int = 4
    # A transfer still `pending` this long after a restart is marked failed
    # (it was cut off); the user retries it.
    handover_stale_minutes: float = 15.0

    # xdomea FVDaten (P105-S36, ADR 0287 Decision 7).
    # Exchange folders of the Fachverfahren: `<root>/<path>/eingang|ausgang`.
    fvdaten_exchange_root: str = "/var/lib/og-doc/fvdaten"
    fvdaten_poll_interval_seconds: float = 5.0
    # Tests drive the folder intake directly.
    fvdaten_poll_enabled: bool = True
    # A file younger than this may still be written; it waits.
    fvdaten_settle_seconds: float = 2.0
    # Size limits of a message (XML or ZIP over HTTP) and of one file.
    fvdaten_max_message_bytes: int = 200 * 1024 * 1024
    fvdaten_max_file_bytes: int = 200 * 1024 * 1024
    # SGOSuchen (0608, P105-S37): permission-filtered search.
    search_service_base_url: str = "http://localhost:8013"
    # The name OG Doc uses as author of its answers.
    fvdaten_sender_name: str = "OG Doc"

    _secrets_ring: KeyRing | None = PrivateAttr(default=None)

    def secrets_ring(self) -> KeyRing:
        """The key ring for stored secrets, built once."""
        if self._secrets_ring is None:
            self._secrets_ring = KeyRing.from_settings(
                keys=self.integration_secrets_keys,
                keys_file=self.integration_secrets_keys_file,
                current_key_id=self.integration_secrets_current_key,
                legacy_key=self.integration_secrets_key,
                setting="DMS_INTEGRATION_SECRETS_KEYS",
            )
        return self._secrets_ring
