from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from solarpulse.catalog.models import DatasetEntry
from solarpulse.domain.exceptions import DataNotAvailableError, IntegrityError
from solarpulse.ingestion.checksums import sha256_file
from solarpulse.ingestion.landing import (
    download_dataset,
    ingest_to_bronze,
    latest_bronze_files,
    list_ingestion_runs,
)
from solarpulse.ingestion.manifests import RunStatus
from solarpulse.ingestion.sources.kaggle_source import LocalDirectorySource
from solarpulse.storage.local_storage import LocalStorage


def test_download_lands_files_with_checksums(
    storage: LocalStorage, synthetic_entry: DatasetEntry, synthetic_dir: Path
) -> None:
    m = download_dataset(synthetic_entry, LocalDirectorySource(synthetic_dir), storage)
    assert m.status is RunStatus.SUCCEEDED
    assert len(m.files) == 4 and not m.missing_expected_files
    for rec in m.files:
        assert rec.sha256 == sha256_file(synthetic_dir / rec.file_name)
        assert rec.row_count and rec.row_count > 0
    assert storage.exists(
        f"raw/{synthetic_entry.dataset_id}/{m.download_id}/_download_manifest.json"
    )
    assert storage.exists(f"_metadata/downloads/{synthetic_entry.dataset_id}/{m.download_id}.json")


def test_missing_expected_file_fails_and_is_recorded(
    storage: LocalStorage, synthetic_entry: DatasetEntry, synthetic_dir: Path, tmp_path: Path
) -> None:
    partial = tmp_path / "partial"
    partial.mkdir()
    shutil.copy(synthetic_dir / "Plant_1_Generation_Data.csv", partial)
    with pytest.raises(IntegrityError, match="expected files missing"):
        download_dataset(synthetic_entry, LocalDirectorySource(partial), storage)
    keys = storage.list_keys(f"_metadata/downloads/{synthetic_entry.dataset_id}")
    record = json.loads(storage.read_bytes(keys[0]))
    assert record["status"] == "failed" and record["error_category"] == "IntegrityError"
    # No completeness marker => nothing promoted as a usable download.
    assert not [k for k in storage.list_keys("raw") if k.endswith("_download_manifest.json")]


def test_ingest_is_idempotent_and_byte_identical(
    storage: LocalStorage, synthetic_entry: DatasetEntry, synthetic_dir: Path
) -> None:
    download_dataset(synthetic_entry, LocalDirectorySource(synthetic_dir), storage)
    first = ingest_to_bronze(synthetic_entry, storage)
    assert first.status is RunStatus.SUCCEEDED
    second = ingest_to_bronze(synthetic_entry, storage)
    assert second.status is RunStatus.SKIPPED_IDENTICAL
    assert second.identical_to_run_id == first.ingestion_run_id
    # Re-downloading identical content is still deduplicated by fingerprint.
    download_dataset(synthetic_entry, LocalDirectorySource(synthetic_dir), storage)
    third = ingest_to_bronze(synthetic_entry, storage)
    assert third.status is RunStatus.SKIPPED_IDENTICAL
    bronze_copies = [k for k in storage.list_keys("bronze") if k.endswith(".csv")]
    assert len(bronze_copies) == 4
    _run, keys = latest_bronze_files(storage, synthetic_entry.dataset_id)
    for name, key in keys.items():
        p = storage.local_path(key)
        assert p is not None and sha256_file(p) == sha256_file(synthetic_dir / name)
    assert len(list_ingestion_runs(storage, synthetic_entry.dataset_id)) == 3


def test_tampered_raw_file_detected(
    storage: LocalStorage, synthetic_entry: DatasetEntry, synthetic_dir: Path
) -> None:
    m = download_dataset(synthetic_entry, LocalDirectorySource(synthetic_dir), storage)
    p = storage.local_path(
        f"raw/{synthetic_entry.dataset_id}/{m.download_id}/{m.files[0].file_name}"
    )
    assert p is not None
    p.write_text("tampered")
    with pytest.raises(IntegrityError, match="checksum mismatch"):
        ingest_to_bronze(synthetic_entry, storage)
    runs = list_ingestion_runs(storage, synthetic_entry.dataset_id)
    assert runs[-1].status is RunStatus.FAILED


def test_ingest_without_download(storage: LocalStorage, synthetic_entry: DatasetEntry) -> None:
    with pytest.raises(DataNotAvailableError, match="datasets download"):
        ingest_to_bronze(synthetic_entry, storage)
    with pytest.raises(DataNotAvailableError):
        latest_bronze_files(storage, synthetic_entry.dataset_id)
