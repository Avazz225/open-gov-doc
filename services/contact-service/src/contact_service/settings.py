from dms_common import BaseServiceSettings


class Settings(BaseServiceSettings):
    service_name: str = "contact-service"

    postgres_dsn: str = "postgresql+asyncpg://dms:dms_dev_only@localhost:5432/dms"

    monitoring_service_base_url: str = "http://localhost:8026"
    permission_service_base_url: str = "http://localhost:8004"

    # Privacy review (ADR 0292 Decision 2): a contact unchanged this long is
    # listed for review (`GET /contacts/review`).
    review_after_days: int = 730
    # A vCard upload: its size and how many cards it may hold.
    vcard_max_bytes: int = 5 * 1024 * 1024
    vcard_max_cards: int = 5000
