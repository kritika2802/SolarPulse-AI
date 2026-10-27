"""Acquisition adapter contract.

An adapter's only job is to materialise a dataset's files into a *local staging directory*.
Landing them in storage, checksumming, manifests and lineage are handled once, centrally,
by :mod:`solarpulse.ingestion.landing` so every source gets identical guarantees.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from solarpulse.catalog.models import DatasetEntry


class AcquisitionSource(Protocol):
    name: str

    def fetch(self, entry: DatasetEntry, staging_dir: Path) -> list[Path]:
        """Place source files in ``staging_dir`` and return their paths."""
        ...
