import base64
from abc import ABC, abstractmethod

from dms_common import keyring


class KeyNotFoundError(Exception):
    pass


class KeyStore(ABC):
    """Plugin interface for archive encryption keys (5.6, ADR 0029) - the
    same pattern as `storage_service.backends.interface.StorageBackend`
    (ADR 0017). The core service only ships this interface plus a default
    implementation (`EnvKeyStore`); a real KDBX integration (`pykeepass`,
    GPL-3.0) is, per ADR 0029, deliberately a separately installable plugin
    outside the standard image.

    Since P107-S4 (ADR 0291) a key store is also a `dms_common.keyring`
    ring: `current_key_id` names the key new values get (`None`: the former
    format under the key `"default"`), `key(key_id)` returns any configured
    key. A plugin that only implements `get_key` keeps working unchanged."""

    @abstractmethod
    def get_key(self, key_id: str) -> bytes:
        """Returns the 32-byte AES-256 key for `key_id`."""

    @property
    def current_key_id(self) -> str | None:
        return None

    def key(self, key_id: str) -> bytes:
        return self.get_key("default" if key_id == keyring.LEGACY else key_id)

    def key_ids(self) -> list[str]:
        return [keyring.LEGACY]


class EnvKeyStore(KeyStore):
    """Keys from the settings: the former single key
    (`DMS_ARCHIVE_ENCRYPTION_KEY`, base64) as `"default"`/`legacy`, and since
    P107-S4 further keys with ids (`DMS_ARCHIVE_ENCRYPTION_KEYS`, `..._FILE`)
    and the current one (`DMS_ARCHIVE_ENCRYPTION_CURRENT_KEY`)."""

    def __init__(
        self,
        encoded_key: str | None,
        *,
        keys: dict[str, str] | None = None,
        keys_file: str | None = None,
        current_key_id: str | None = None,
    ) -> None:
        self._key = base64.b64decode(encoded_key) if encoded_key else None
        self._ring = keyring.KeyRing.from_settings(
            keys=keys,
            keys_file=keys_file,
            current_key_id=current_key_id,
            legacy_key=encoded_key,
            setting="DMS_ARCHIVE_ENCRYPTION_KEYS",
        )

    @property
    def current_key_id(self) -> str | None:
        return self._ring.current_key_id

    def key_ids(self) -> list[str]:
        return self._ring.key_ids()

    def key(self, key_id: str) -> bytes:
        if key_id == keyring.LEGACY:
            return self.get_key("default")
        try:
            return self._ring.key(key_id)
        except keyring.KeyRingError as exc:
            raise KeyNotFoundError(str(exc)) from exc

    def get_key(self, key_id: str) -> bytes:
        # A configured id gives its key; any other id gives the former single
        # key, as before P107-S4 (when the id was ignored).
        if key_id != keyring.LEGACY and key_id in self._ring.key_ids():
            return self._ring.key(key_id)
        # Deliberately no fallback to a randomly generated key: it would
        # change on every restart and permanently render already-encrypted
        # archive copies undecryptable.
        if self._key is None:
            raise KeyNotFoundError(
                "Kein Archiv-Verschlüsselungsschlüssel konfiguriert "
                "(DMS_ARCHIVE_ENCRYPTION_KEY) - erforderlich für Objekttypen mit "
                "archive_encryption_enabled=true"
            )
        return self._key
