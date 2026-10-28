"""Create the configured storage backend. Business logic never constructs storage itself."""

from __future__ import annotations

from solarpulse.config.settings import Settings, get_settings
from solarpulse.domain.exceptions import SolarPulseError
from solarpulse.storage.interfaces import Storage
from solarpulse.storage.local_storage import LocalStorage


class StorageConfigurationError(SolarPulseError):
    exit_code = 11


def create_storage(settings: Settings | None = None) -> Storage:
    s = settings or get_settings()
    if s.storage_backend == "local":
        return LocalStorage(s.data_root)
    if not s.adls_account_url or not s.adls_file_system:
        raise StorageConfigurationError(
            "storage_backend=adls requires SOLARPULSE_ADLS_ACCOUNT_URL and "
            "SOLARPULSE_ADLS_FILE_SYSTEM"
        )
    from solarpulse.storage.adls_storage import AdlsStorage  # optional dependency

    return AdlsStorage.from_default_credential(
        s.adls_account_url, s.adls_file_system, s.adls_prefix
    )
