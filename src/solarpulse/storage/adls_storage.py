"""Azure Data Lake Storage Gen2 implementation of :class:`Storage`.

Security choices
----------------
* Authentication only via a ``TokenCredential`` (``DefaultAzureCredential``): managed identity
  in Azure, developer login (``az login``) locally. No account keys, SAS tokens or connection
  strings are accepted by this adapter.
* Least privilege: the identity needs the *Storage Blob Data Contributor* role scoped to the
  single file system (container) — or *Reader* for the read-only MCP server.
* Keys are validated (no ``..``, absolute paths or backslashes) before any remote call.

Atomicity: writes go to ``<key>.<random>.tmp`` and are then renamed onto the final path. With a
hierarchical namespace a rename is an atomic metadata operation, so readers never observe a
partially written object.
"""

from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import Any

from solarpulse.domain.exceptions import DataNotAvailableError, StorageReadError
from solarpulse.storage.interfaces import validate_key

logger = logging.getLogger(__name__)


class AdlsStorage:
    def __init__(self, service_client: Any, file_system: str, prefix: str = "") -> None:
        """``service_client`` is an ``azure.storage.filedatalake.DataLakeServiceClient``
        (injected so tests can use an in-memory fake)."""
        self._fs = service_client.get_file_system_client(file_system)
        self.file_system = file_system
        self.prefix = prefix.strip("/")

    @classmethod
    def from_default_credential(
        cls, account_url: str, file_system: str, prefix: str = ""
    ) -> AdlsStorage:
        try:
            from azure.identity import DefaultAzureCredential
            from azure.storage.filedatalake import DataLakeServiceClient
        except ImportError as exc:  # pragma: no cover - exercised only without the extra
            raise DataNotAvailableError(
                "Azure support is not installed: uv sync --extra azure"
            ) from exc
        client = DataLakeServiceClient(account_url=account_url, credential=DefaultAzureCredential())
        return cls(client, file_system, prefix)

    # ------------------------------------------------------------------ helpers
    def _path(self, key: str) -> str:
        validate_key(key)
        return f"{self.prefix}/{key}" if self.prefix else key

    def _strip(self, path: str) -> str:
        return path[len(self.prefix) + 1 :] if self.prefix else path

    def _not_found(self, exc: Exception) -> bool:
        try:
            from azure.core.exceptions import ResourceNotFoundError
        except ImportError:  # pragma: no cover
            return False
        return isinstance(exc, ResourceNotFoundError)

    # ------------------------------------------------------------------ Storage API
    def exists(self, key: str) -> bool:
        return bool(self._fs.get_file_client(self._path(key)).exists())

    def read_bytes(self, key: str) -> bytes:
        path = self._path(key)  # validate before any remote call (ValueError propagates)
        try:
            return bytes(self._fs.get_file_client(path).download_file().readall())
        except Exception as exc:
            if self._not_found(exc):
                raise DataNotAvailableError(f"object not found: {key}") from exc
            logger.warning("adls read failed", extra={"key": key, "error_type": type(exc).__name__})
            raise StorageReadError(f"could not read {key} from ADLS") from exc

    def write_bytes(self, key: str, data: bytes) -> None:
        final = self._path(key)
        tmp = f"{final}.{secrets.token_hex(6)}.tmp"
        client = self._fs.get_file_client(tmp)
        client.upload_data(data, overwrite=True)
        try:
            client.rename_file(f"{self.file_system}/{final}")
        except Exception:
            try:
                client.delete_file()
            finally:
                raise

    def upload_file(self, local_path: Path, key: str) -> None:
        # Files in this project are small (< 10 MB); reading once keeps the code simple.
        self.write_bytes(key, local_path.read_bytes())

    def list_keys(self, prefix: str) -> list[str]:
        base = self._path(prefix) if prefix else (self.prefix or None)
        try:
            paths = self._fs.get_paths(path=base, recursive=True)
            names = [p.name for p in paths if not p.is_directory]
        except Exception as exc:
            if self._not_found(exc):
                return []
            raise StorageReadError(f"could not list {prefix!r} in ADLS") from exc
        out = [self._strip(n) for n in names]
        return sorted(
            k for k in out if not k.rsplit("/", 1)[-1].startswith(".") and not k.endswith(".tmp")
        )

    def local_path(self, key: str) -> Path | None:
        return None  # remote: callers use storage.cache.local_copy
