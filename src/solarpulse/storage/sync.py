"""Copy objects between storage backends (e.g. local data root -> ADLS Gen2), idempotently.

Keys are copied unchanged, so manifests, lineage and run partitions stay valid on the target.
An object is skipped when the target already holds identical bytes (SHA-256), and every copy is
read back and verified unless ``verify=False``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from solarpulse.domain.exceptions import DataNotAvailableError, IntegrityError
from solarpulse.ingestion.checksums import sha256_bytes
from solarpulse.storage.interfaces import Storage

DEFAULT_PREFIXES = ("bronze", "silver", "gold", "_metadata")


@dataclass
class SyncReport:
    copied: list[str] = field(default_factory=list)
    skipped_identical: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)
    bytes_copied: int = 0


def sync(
    source: Storage,
    target: Storage,
    prefixes: tuple[str, ...] = DEFAULT_PREFIXES,
    dry_run: bool = True,
    verify: bool = True,
) -> SyncReport:
    report = SyncReport()
    for prefix in prefixes:
        for key in source.list_keys(prefix):
            data = source.read_bytes(key)
            digest = sha256_bytes(data)
            try:
                if target.exists(key) and sha256_bytes(target.read_bytes(key)) == digest:
                    report.skipped_identical.append(key)
                    continue
            except DataNotAvailableError:
                pass
            if dry_run:
                report.planned.append(key)
                continue
            target.write_bytes(key, data)
            if verify and sha256_bytes(target.read_bytes(key)) != digest:
                raise IntegrityError(f"verification failed after copying {key}")
            report.copied.append(key)
            report.bytes_copied += len(data)
    return report
