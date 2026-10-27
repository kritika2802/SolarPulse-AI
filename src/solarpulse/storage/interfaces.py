"""Storage abstraction.

Business logic addresses data with *logical* POSIX-style keys such as
``bronze/solar_power_generation/v=20261027T120000Z/Plant_1_Generation_Data.csv``.
A local filesystem and ADLS Gen2 (later) both implement this protocol, so switching backends
does not change pipeline code. Kept intentionally small: only what the pipeline needs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class Storage(Protocol):
    def exists(self, key: str) -> bool: ...

    def read_bytes(self, key: str) -> bytes: ...

    def write_bytes(self, key: str, data: bytes) -> None:
        """Write atomically: readers see either the old object or the complete new one."""
        ...

    def upload_file(self, local_path: Path, key: str) -> None:
        """Copy a local file into storage atomically (streamed, not loaded into memory)."""
        ...

    def list_keys(self, prefix: str) -> list[str]: ...

    def local_path(self, key: str) -> Path | None:
        """Return a local filesystem path when the backend has one (enables zero-copy reads)."""
        ...


def validate_key(key: str) -> str:
    """Reject keys that could escape the storage root (path traversal)."""
    if not key or key.startswith("/") or "\\" in key:
        raise ValueError(f"invalid storage key: {key!r}")
    parts = key.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"invalid storage key: {key!r}")
    return key
