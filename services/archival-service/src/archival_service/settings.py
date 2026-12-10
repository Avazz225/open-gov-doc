from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "archival-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    document_service_base_url: str = "http://localhost:8006"
    rendering_service_base_url: str = "http://localhost:8011"
    storage_service_base_url: str = "http://localhost:8005"
    object_type_service_base_url: str = "http://localhost:8007"
    case_service_base_url: str = "http://localhost:8016"
    # Aussonderung to the competent archive (P105-S14, ADR 0285).
    folder_service_base_url: str = "http://localhost:8008"
    # P108-S5b (ADR 0292): the linked contacts travel in the 0503.
    contact_service_base_url: str = "http://localhost:8039"
    # Paper items (P108-S6b): the value list of their locations (as
    # document-service's setting of the same name).
    paper_location_value_list: str = "Standorte"
    # Where the run's messages (0501, 0503 packages, the archive's answers)
    # are kept; a volume in compose.
    aussonderung_work_dir: str = "/tmp/archival-aussonderung"
    # The watched exchange folder (`ausgang/`, `eingang/`), when the
    # configuration's transport is "exchange"; None = manual only.
    xdomea_exchange_dir: str | None = None
    # RBAC (Post-Roadmap Phase 19 Session 7, ADR 0072) - archival-service
    # previously had no general permission check at all (only
    # `archive_retrieval_role` below, a separate, narrower gate for
    # retrieval).
    permission_service_base_url: str = "http://localhost:8004"

    # Poll interval for due records-disposal/dehydration ticks (5.6) - the
    # same idiom as document-service's `_retention_poll_loop`/
    # reporting-service's `_report_schedule_poll_loop`.
    archival_poll_interval_seconds: int = 3600
    # P71-S4: a short delay before the loop's very FIRST tick only (every
    # subsequent tick still waits the full `archival_poll_interval_seconds`
    # as before) - closes a real, previously-documented test race
    # (`docs/services/archival-service.md`): `tests/test_api.py`'s `client`
    # fixture patches `app.state.document_client`/etc. with mocks AFTER
    # `TestClient(app)`'s lifespan has already started this loop's task, so
    # a first tick firing in that gap could hit the still-real clients. Two
    # seconds is far longer than that synchronous patching step takes, and
    # imperceptible against a background loop that otherwise waits a full
    # hour between ticks.
    archival_poll_initial_delay_seconds: int = 2

    # Retry/backoff (Post-Roadmap Phase 20 Session 2, ADR 0078) - same
    # numeric value as storage-service's already-existing
    # `max_replication_attempts`, shared here across both transfer types.
    # After exhaustion, the transfer switches to `failed_permanent`.
    max_archival_attempts: int = 5

    # Transition period (5.6) between successful archiving ("released") and
    # removal of the live storage copy ("dehydrated") - makes an accidental
    # disposal easily reversible without immediately requiring the full
    # retrieval process. Same pattern as `TrashConfig.restore_period_days`
    # in document-service.
    dehydration_delay_days: int = 30

    # Role gate for retrieval (5.6, "decryption only for authorized roles")
    # as well as - since P15-S5 - for the read-only records-disposal access
    # area (`GET /released-items`, 2.5): concept 2.5 names "a dedicated
    # archive/registry role" for this; the already-existing retrieval role
    # covers this, no second setting needed. Same pattern as
    # `storage_service.governance_bypass_role`/
    # `document_service.kennzeichen_admin_role`.
    archive_retrieval_role: str = "dms-admin"

    # Dev/test key for `EnvKeyStore` (ADR 0029: only the `KeyStore`
    # interface is shipped, no real KDBX key management). 32 bytes,
    # base64-encoded - AES-256-GCM expects exactly this length.
    archive_encryption_key: str | None = None
    # Key rotation (P107-S4, ADR 0291): further keys as {"<id>": "<base64>"}
    # inline or in a mounted file, and the id new archive copies use. The
    # single key above stays readable as id "legacy"; without a current key
    # everything is written with it exactly as before. `POST
    # /encryption/rewrap` moves stored archive copies and the TR-ESOR client
    # key onto the current key.
    archive_encryption_keys: dict[str, str] = {}
    archive_encryption_keys_file: str | None = None
    archive_encryption_current_key: str | None = None

    monitoring_service_base_url: str = "http://localhost:8026"

    # Evidence-preserving storage (P104-S2, ADR 0279).
    # Signatures and validation reports for the package's credentials.
    signature_service_base_url: str = "http://localhost:8017"
    # Zeichnungsleiste page of an archive copy (P109-S4b, ADR 0293).
    workflow_service_base_url: str = "http://localhost:8014"
    # How often the preservation queue is worked off; short, because a
    # manual or event-driven submission should not wait an hour.
    preservation_poll_interval_seconds: int = 60
    # Retryable failures are tried again with backoff (ADR 0078) this often.
    preservation_max_attempts: int = 8
    # A queued version older than this counts as overdue (sensor).
    preservation_overdue_hours: int = 24
    # Off for tests that don't run a NATS server.
    preservation_events_enabled: bool = True
