"""Materialise storage objects as local files (DuckDB, Polars and CSV readers need paths).

* Local backend: returns the real path (zero copy).
* Remote backend: downloads to ``cache_dir`` under a content-addressed name. When the caller
  knows the expected SHA-256 (from a manifest), the download is verified and a mismatch raises
  :class:`IntegrityError` — cached files are never trusted blindly.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from solarpulse.domain.exceptions import IntegrityError
from solarpulse.ingestion.checksums import sha256_bytes, sha256_file
from solarpulse.storage.interfaces import Storage, validate_key


def local_copy(
    storage: Storage, key: str, cache_dir: Path, expected_sha256: str | None = None
) -> Path:
    validate_key(key)
    direct = storage.local_path(key)
    if direct is not None:
        if expected_sha256 and sha256_file(direct) != expected_sha256:
            raise IntegrityError(f"checksum mismatch for {key}")
        return direct
    suffix = Path(key).suffix
    name = (expected_sha256 or hashlib.sha256(key.encode()).hexdigest()) + suffix
    target = cache_dir / name
    if expected_sha256 and target.exists() and sha256_file(target) == expected_sha256:
        return target  # verified cache hit
    data = storage.read_bytes(key)
    if expected_sha256 and sha256_bytes(data) != expected_sha256:
        raise IntegrityError(f"checksum mismatch for {key}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".tmp")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    Path(tmp).replace(target)
    return target
